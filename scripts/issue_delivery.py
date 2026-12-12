#!/usr/bin/env python3
"""Read-only issue delivery check. See docs/issue-delivery.md for the receipt format."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = "0verme/data-asset-portal-community"
CI_PATH = ".github/workflows/ci.yml"
CI_ID = 335422493
REQUIRED = (
    "Repository Guard", "Backend / Python 3.11", "Backend / Python 3.13",
    "PostgreSQL Integration", "Frontend / Node 22", "Frontend / Node 24",
    "Community Migration (SQLite)",
)
SHA = re.compile("[0-9a-f]{40}")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def fields(value, keys):
    require(isinstance(value, dict) and set(value) == set(keys.split()), f"expected fields: {keys}")


def positive(number):
    return type(number) is int and number > 0


def string(value):
    return isinstance(value, str) and value.strip() == value and bool(value)


def commit(value):
    return string(value) and SHA.fullmatch(value) and value != "0" * 40


def validate(manifest):
    """Only data is accepted, including for domain tests. No commands or URLs."""
    fields(manifest, "issue main_sha run_id attempt approver items")
    for key in ("issue", "run_id", "attempt"):
        require(positive(manifest[key]), f"invalid {key}")
    require(commit(manifest["main_sha"]), "expected full main_sha")
    require(string(manifest["approver"]), "missing approver")
    items = manifest["items"]
    require(isinstance(items, list) and items, "missing delivery items")
    ids = set()
    for item in items:
        fields(item, "id capability source carrier proof paths changes tests")
        name = item["id"]
        require(string(name) and name not in ids and string(item["capability"]), "invalid or duplicate item")
        ids.add(name)
        for pr in (item["source"], item["carrier"]):
            fields(pr, "number base_ref base_sha head_sha")
            require(positive(pr["number"]) and string(pr["base_ref"]) and
                    commit(pr["base_sha"]) and commit(pr["head_sha"]), f"{name}: incomplete PR pin")
        require(item["proof"] in ("direct", "patch", "replacement"), f"{name}: unknown proof")
        paths = item["paths"]
        require(isinstance(paths, list) and paths and all(
            string(path) and "\0" not in path and not {"", ".", ".."}.intersection(path.rstrip("/").split("/"))
            for path in paths
        ) and len(paths) == len(set(paths)), f"{name}: invalid scope")
        changes = item["changes"]
        require(isinstance(changes, list) and all(commit(sha) for sha in changes), f"{name}: invalid changes")
        tests = item["tests"]
        require(isinstance(tests, list) and tests, f"{name}: missing domain tests")
        for test in tests:
            fields(test, "job step")
            require(string(test["job"]) and string(test["step"]), f"{name}: missing test step")
            require(not test["step"].startswith(("Set up ", "Install ", "Run actions/", "Post ", "Upload "))
                    and test["step"] != "Complete job", f"{name}: expected domain test, not setup or cleanup")


def api(endpoint):
    # Never follow a URL from the manifest or a PR. No mutation fields, cache or shell.
    response = subprocess.run(
        ["gh", "api", "--hostname", "github.com", "--method", "GET", endpoint],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=45,
    )
    require(response.returncode == 0, f"GitHub GET failed: {endpoint}")
    return json.loads(response.stdout, object_pairs_hook=unique_keys)


def git(*args, repo=ROOT):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    result = subprocess.run(
        ["git", "--literal-pathspecs", *args], cwd=repo, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90,
    )
    require(result.returncode == 0, f"git {args[0]} failed; verify full history and all pinned PR objects")
    return result.stdout.decode("utf-8")


def delta(run, before, after):
    """Exact blob and mode changes, including deletions, binary data and both sides of moves."""
    records = run("diff-tree", "--no-commit-id", "-r", "--raw", "--no-abbrev", "--no-renames",
                  "--no-ext-diff", "--no-textconv", "--ignore-submodules=none", "-z", before, after, "--")
    chunks = records.split("\0")[:-1]
    result = {}
    for meta, path in zip(chunks[::2], chunks[1::2], strict=True):
        old_mode, new_mode, old_id, new_id, _ = meta[1:].split()
        result[path] = ((old_mode, old_id), (new_mode, new_id))
    return result


def verify_pr(pin, pr):
    number = pin["number"]
    require((pr["merged"] is False and pr["merged_at"] is None)
            or (pr["merged"] is True and string(pr["merged_at"]) and commit(pr["merge_commit_sha"])),
            f"#{number}: invalid merge metadata")
    require(pr["number"] == number and pr["base"]["repo"]["full_name"] == REPO
            and pr["head"]["repo"]["full_name"] == REPO, f"#{number}: repository or number mismatch")
    require((pr["base"]["ref"], pr["base"]["sha"], pr["head"]["sha"]) ==
            (pin["base_ref"], pin["base_sha"], pin["head_sha"]), f"#{number}: PR pin mismatch")


def carrier_merge(pr, first_parent):
    number = pr["number"]
    merge = pr["merge_commit_sha"]
    require(pr["merged"] is True and pr["state"] == "closed" and string(pr["merged_at"])
            and pr["base"]["ref"] == "main", f"#{number}: not merged into main")
    require(commit(merge) and merge in first_parent, f"#{number}: integration not on first-parent main")
    return merge


def topology(item, source, carrier, main, first_parent, run=git):
    verify_pr(item["source"], source)
    verify_pr(item["carrier"], carrier)
    merge = carrier_merge(carrier, first_parent)
    parents = run("show", "-s", "--format=%P", merge).split()
    # The API can retain the reviewed base even when main advanced during
    # review (#869, #875). Only an earlier first-parent base is acceptable.
    frozen = carrier["base"]["sha"]
    require(parents and (parents[0] == frozen or (
        frozen in first_parent and run("merge-base", "--all", frozen, parents[0]).split() == [frozen]
    )), "carrier base is not on main at or before integration")
    proof = item["proof"]
    head = source["head"]["sha"]
    base = run("merge-base", "--all", source["base"]["sha"], head).split()
    require(len(base) == 1, "ambiguous source merge base")
    wanted = delta(run, base[0], head)
    landed = delta(run, parents[0], merge)
    scope = item["paths"]
    covered = {path for path in landed if any(path == s or path.startswith(s.rstrip("/") + "/") for s in scope)}
    result = {
        "merge_sha": merge, "integration_parent": parents[0],
        "merged_at": carrier["merged_at"], "source_base": base[0],
        "source_merged_at": source["merged_at"], "source_merge_sha": source["merge_commit_sha"],
    }
    if proof == "direct":
        require(parents[1:] == [carrier["head"]["sha"]] and
                run("merge-base", head, parents[1]).strip() == head, "terminal head not in carrier merge")
    if proof != "replacement":
        # A stack may land through another PR. Every changed source blob is
        # mandatory, even when the maintainer supplied a narrower path list.
        missing = sorted(path for path in wanted if path not in covered or landed[path] != wanted[path])
        if not wanted or missing:
            return result | {"status": "partial", "reason": "source delta incomplete", "missing": missing}
    if not covered or any(not any(p == s or p.startswith(s.rstrip("/") + "/") for p in covered) for s in scope):
        return result | {"status": "partial", "reason": "unmapped delivery path"}
    # Enumerate changes even when later commits cancel each other out. Compare
    # against the actual integration parent to catch silent and partial reverts.
    changes = run("log", "--first-parent", "--diff-merges=first-parent", "--no-patch", "--format=%H",
                  f"{merge}..{main}", "--", *scope).split()
    current = delta(run, parents[0], main) if changes else landed
    restored = sorted(path for path in covered if path not in current or
                      (landed[path][1][0] == "000000") != (current[path][1][0] == "000000"))
    result.update(changes=changes, paths=sorted(covered))
    if restored:
        return result | {"status": "reverted" if len(restored) == len(covered) else "partial",
                         "reason": "delivery path restored, removed or moved", "restored": restored}
    if changes != item["changes"]:
        return result | {"status": "unverified", "reason": "review subsequent first-parent changes"}
    return result | {"status": "delivered"}


def ci_evidence(manifest, get):
    run_id, attempt, sha = manifest["run_id"], manifest["attempt"], manifest["main_sha"]
    endpoint = f"repos/{REPO}/actions/runs/{run_id}"
    run = get(endpoint)
    for field, expected in {
        "id": run_id, "run_attempt": attempt, "event": "push", "head_branch": "main", "head_sha": sha,
        "workflow_id": CI_ID, "path": CI_PATH, "name": "CI", "status": "completed", "conclusion": "success",
    }.items():
        require(run[field] == expected, f"invalid CI run {field}")
    for key in ("repository", "head_repository"):
        require(run[key]["full_name"] == REPO, f"invalid CI {key}")
    jobs = {}
    # Bind every check to this exact attempt. Partial retries with absent
    # required jobs need a complete re-run, never a splice of earlier checks.
    page = 1
    while True:
        data = get(f"{endpoint}/attempts/{attempt}/jobs?per_page=100&page={page}")
        for job in data["jobs"]:
            name = job["name"]
            require(name not in jobs and positive(job["id"]) and job["run_id"] == run_id
                    and job["run_attempt"] == attempt and job["head_sha"] == sha
                    and job["head_branch"] == "main" and job["workflow_name"] == "CI", f"invalid job: {name}")
            jobs[name] = job
        if len(jobs) == data["total_count"]:
            break
        require(len(data["jobs"]) == 100 and len(jobs) < data["total_count"], "incomplete CI jobs")
        page += 1
    for name in REQUIRED:
        require(name in jobs and success(jobs[name]), f"required check missing or unsuccessful: {name}")
    return jobs


def success(record):
    return record["status"] == "completed" and record["conclusion"] == "success"


def verify(manifest, approved, get=api, run=git):
    validate(manifest)
    sha = manifest["main_sha"]
    ref = f"repos/{REPO}/git/ref/heads/main"

    def check_main():
        info = get(ref)
        require(info["ref"] == "refs/heads/main" and info["object"]["type"] == "commit"
                and info["object"]["sha"] == sha, "main drift or wrong ref")

    check_main()
    require(run("rev-parse", "--is-shallow-repository").strip() == "false", "full history required")
    require(run("rev-parse", "HEAD").strip() == sha, "checkout is not exact main")
    require(run("show", f"{sha}:scripts/issue_delivery.py") == Path(__file__).read_text(encoding="utf-8"),
            "checker differs from trusted main")
    issue = get(f"repos/{REPO}/issues/{manifest['issue']}")
    require(issue["number"] == manifest["issue"] and "pull_request" not in issue
            and issue["repository_url"] == f"https://api.github.com/repos/{REPO}", "wrong issue")
    login = get("user")["login"]
    require(login == manifest["approver"] and re.fullmatch("[a-zA-Z0-9-]+", login), "wrong approver")
    permission = get(f"repos/{REPO}/collaborators/{login}/permission")
    require(permission["user"]["login"] == login and permission["role_name"] in ("admin", "maintain"),
            "maintainer permission required")
    jobs = ci_evidence(manifest, get)
    receipt = {
        "repository": REPO, "issue": manifest["issue"], "main_sha": sha, "approver": login,
        "workflow_id": CI_ID, "workflow": CI_PATH, "run_id": manifest["run_id"], "attempt": manifest["attempt"],
        "checks": {name: jobs[name]["id"] for name in REQUIRED}, "items": [],
    }
    first_parent = set(run("rev-list", "--first-parent", sha).split())
    prs = {}

    def pull(pin):
        number = pin["number"]
        if number not in prs:
            prs[number] = get(f"repos/{REPO}/pulls/{number}")
        return prs[number]

    for item in manifest["items"]:
        evidence = {"declaration": item, "id": item["id"]}
        try:
            source, carrier = pull(item["source"]), pull(item["carrier"])
            evidence.update(topology(item, source, carrier, sha, first_parent, run))
            if evidence["status"] == "delivered":
                results = []
                for test in item["tests"]:
                    job = jobs.get(test["job"])
                    require(job and success(job), f"missing or failed domain job: {test['job']}")
                    steps = [step for step in job["steps"] if step["name"] == test["step"]]
                    require(len(steps) == 1 and success(steps[0]), f"missing or failed domain step: {test['step']}")
                    results.append(test | {"job_id": job["id"], "step_number": steps[0]["number"], "tested_sha": sha})
                evidence["tests"] = results
                require(approved, "read-only preview; maintainer confirmation required")
        except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            evidence.update(status="unverified", reason=str(exc))
        receipt["items"].append(evidence)
    check_main()
    receipt["decision"] = "GO" if all(i["status"] == "delivered" for i in receipt["items"]) else "NO-GO"
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--approve", metavar="SHA256", help="confirm the complete reviewed manifest digest")
    args = parser.parse_args()
    try:
        data = args.manifest.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        manifest = json.loads(data, object_pairs_hook=unique_keys)
        receipt = verify(manifest, args.approve == digest)
        receipt["manifest_sha256"] = digest
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as exc:
        receipt = {"decision": "NO-GO", "reason": str(exc)}
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0 if receipt["decision"] == "GO" else 1


if __name__ == "__main__":
    sys.exit(main())
