"""Create a CI candidate, authorize an exact release online, and recheck it offline.

The digest used for admission comes from the successful protected main run.
Only the separate, read-only operations record authorizes an offline switch.
"""

from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import io
import json
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

REPOSITORY = "0verme/data-asset-portal-community"
SHA = r"[0-9a-f]{40}"
TAG = r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def files(root):
    require(root.is_dir() and not root.is_symlink(), "missing or linked directory")
    result = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), "symlink in delivery")
        if not path.is_dir():
            require(path.is_file(), "unexpected file type")
            result[path.relative_to(root).as_posix()] = digest(path.read_bytes())
    require(result, "empty delivery")
    return digest(encode(result))


def package(repo, sha):
    require(re.fullmatch(SHA, sha), "invalid commit")
    def read(name):
        return json.loads(git(repo, "show", f"{sha}:frontend/{name}"))
    pin = read("release.json")
    lock = read("package-lock.json")
    versions = [read("package.json")["version"], lock["version"], lock["packages"][""]["version"]]
    tag = pin["productVersion"]
    require(re.fullmatch(TAG, tag) and versions == [tag[1:]] * 3, "invalid npm versions")
    require(re.fullmatch(TAG, pin["websiteVersion"]), "invalid website version")
    return pin, versions


def schema_head(sources):
    parents = {}
    for source in sources:
        values = {node.targets[0].id: ast.literal_eval(node.value)
                  for node in ast.parse(source).body if isinstance(node, ast.Assign)
                  and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ("revision", "down_revision")}
        revision = values["revision"]
        require(revision not in parents, "duplicate revision")
        parents[revision] = values["down_revision"]
    heads = parents.keys() - set(parents.values())
    require(len(heads) == 1, "expected one migration head")
    current = head = heads.pop()
    while current is not None:
        require(current in parents, "broken migration chain")
        current = parents.pop(current)
    require(not parents, "disconnected migration chain")
    return head


def source(repo, sha):
    pin, versions = package(repo, sha)
    archive = git(repo, "archive", "--format=tar", sha, "backend")
    hashes, migrations = {}, []
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for item in tar:
            if item.isdir():
                continue
            require(item.isfile(), "unexpected backend file")
            data = tar.extractfile(item).read()
            hashes[item.name] = digest(data)
            if re.fullmatch(r"backend/alembic/versions/[^/]+\.py", item.name):
                migrations.append(data)
    return {
        "schema": 1, "repository": REPOSITORY, "target": "public_demo",
        "productVersion": pin["productVersion"], "buildSha": sha, "npmVersions": versions,
        "frontendLockSha256": digest(git(repo, "show", f"{sha}:frontend/package-lock.json")),
        "requirementsSha256": hashes["backend/requirements.txt"], "backendSha256": digest(encode(hashes)),
        "revision": schema_head(migrations), "build": {"mode": "remote", "apiBase": "/api"},
    }


def stamps(root, info, dist):
    for stamp in (dist / "build-info.json", root / "backend/build-info.json"):
        require(not stamp.is_symlink() and stamp.is_file(), "missing stamp")
        require(json.loads(stamp.read_bytes()) == {k: info[k] for k in ("buildSha", "productVersion")},
                "artifact identity mismatch")
    require((dist / "index.html").is_file(), "missing entry")
    return {"distSha256": files(dist), "backendStampSha256": files(root / "backend")}


def checkout(repo, sha):
    require(git(repo, "rev-parse", "HEAD").decode().strip() == sha, "unexpected HEAD")
    require(not git(repo, "status", "--porcelain", "--untracked-files=normal"), "dirty checkout")


def bundle(repo, root, sha, run, attempt, stamp):
    checkout(repo, sha)
    info = source(repo, sha)
    require(run > 0 and attempt > 0, "invalid CI run")
    root.mkdir()
    (root / "backend").mkdir()
    shutil.copyfile(stamp, root / "backend/build-info.json")
    shutil.copytree(repo / "frontend/dist", root / "dist", symlinks=True)
    info.update(stamps(root, info, root / "dist"))
    info["ci"] = {"run": run, "attempt": attempt}
    info["tools"] = {"node": subprocess.check_output(["node", "-v"], text=True).strip(),
                     "npm": subprocess.check_output(["npm", "-v"], text=True).strip(),
                     "python": platform.python_version(), "platform": platform.system(), "arch": platform.machine()}
    raw = encode(info)
    (root / "candidate.json").write_bytes(raw)
    return digest(raw)


def candidate(repo, root, sha, expected, dist=None):
    require(not root.is_symlink() and not (root / "candidate.json").is_symlink(), "linked delivery")
    raw = (root / "candidate.json").read_bytes()
    require(digest(raw) == expected, "untrusted candidate digest")
    info = json.loads(raw)
    actual = source(repo, sha)
    actual.update(stamps(root, actual, dist or root / "dist"))
    require(all(info[key] == value for key, value in actual.items()), "candidate content mismatch")
    return info


def github(path):
    url = f"https://api.github.com/repos/{REPOSITORY}/{path}"
    with urllib.request.urlopen(url, timeout=15) as response:
        require(response.status == 200 and response.url == url, "unexpected release response")
        return json.load(response)


def published(tag):
    require(re.fullmatch(TAG, tag), "invalid tag")
    release = github(f"releases/tags/{tag}")
    require(release["tag_name"] == tag and release["draft"] is False and release["prerelease"] is False
            and release["published_at"], "release not published")
    ref = github(f"git/ref/tags/{tag}")["object"]
    if ref["type"] == "tag":
        require(re.fullmatch(SHA, ref["sha"]), "invalid annotated tag")
        ref = github(f"git/tags/{ref['sha']}")["object"]
    require(ref["type"] == "commit", "tag does not resolve to a commit")
    sha = ref["sha"]
    require(re.fullmatch(SHA, sha), "invalid tag commit")
    runs = github(f"actions/workflows/ci.yml/runs?branch=main&event=push&head_sha={sha}&status=success")
    require(any(r["head_sha"] == sha and r["conclusion"] == "success" and r["head_branch"] == "main"
                and r["event"] == "push" for r in runs["workflow_runs"]), "missing successful exact-main CI")
    return sha


def website(repo, base):
    require(re.fullmatch(SHA, base), "invalid website baseline")
    sha = git(repo, "rev-parse", "HEAD").decode().strip()
    pin, _ = package(repo, sha)
    if git(repo, "ls-tree", base, "frontend/release.json"):
        previous = package(repo, base)[0]["websiteVersion"]
    else:  # One-time bootstrap from the previously rendered website.
        previous = "v" + json.loads(git(repo, "show", f"{base}:frontend/package.json"))["version"]
    tag = pin["websiteVersion"]
    if tag != previous:
        require(tag == pin["productVersion"], "website and release mismatch")
        commit = published(tag)
        require(github(f"compare/{commit}...{base}")["status"] in ("ahead", "identical"),
                "release is outside main history")
        file = github(f"contents/frontend/release.json?ref={commit}")
        require(file["encoding"] == "base64" and json.loads(base64.b64decode(file["content"]))["productVersion"]
                == tag, "unprepared release")


def admit(repo, root, sha, expected, tag_sha, wheels, record):
    info = candidate(repo, root, sha, expected)
    ci = info["ci"]
    require(all(type(value) is int and value > 0 for value in (ci["run"], ci["attempt"])), "invalid CI identity")
    run = github(f"actions/runs/{ci['run']}/attempts/{ci['attempt']}")
    require(run["event"] == "push" and run["head_branch"] == "main" and run["head_sha"] == sha
            and run["conclusion"] == "success" and run["path"] == ".github/workflows/ci.yml"
            and run["id"] == ci["run"] and run["run_attempt"] == ci["attempt"], "unapproved CI run")
    tag = info["productVersion"]
    require(published(tag) == tag_sha, "wrong release commit")
    require(package(repo, tag_sha)[0]["productVersion"] == tag, "unprepared release")
    git(repo, "merge-base", "--is-ancestor", tag_sha, sha)
    approval = {"delivery": info, "tagCommit": tag_sha, "candidateSha256": expected,
                "wheelhouseSha256": files(wheels)}
    with record.open("xb") as handle:
        handle.write(encode(approval))


def verify(repo, root, sha, record, wheels=None, dist=None):
    require(record.is_file() and not record.is_symlink() and not record.stat().st_mode & 0o022,
            "missing or writable approval")
    proof = json.loads(record.read_bytes())
    info = candidate(repo, root, sha, proof["candidateSha256"], dist)
    require(info == proof["delivery"], "delivery differs from approval")
    tag_sha = proof["tagCommit"]
    require(re.fullmatch(SHA, tag_sha), "missing tag commit")
    git(repo, "merge-base", "--is-ancestor", tag_sha, sha)
    if wheels:
        require(proof["wheelhouseSha256"] == files(wheels), "offline dependency mismatch")
    return info["revision"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("website").add_argument("base")
    for name in ("bundle", "admit", "verify"):
        cmd = commands.add_parser(name)
        cmd.add_argument("root", type=Path)
        cmd.add_argument("sha")
        if name == "bundle":
            cmd.add_argument("--run", type=int, required=True)
            cmd.add_argument("--attempt", type=int, required=True)
            cmd.add_argument("--stamp", type=Path, required=True)
        else:
            cmd.add_argument("--record", type=Path, required=True)
            cmd.add_argument("--wheels", type=Path, required=name == "admit")
            if name == "admit":
                cmd.add_argument("--digest", required=True)
                cmd.add_argument("--tag-commit", required=True)
            else:
                cmd.add_argument("--dist", type=Path)
                cmd.add_argument("--checkout", action="store_true")
    args = parser.parse_args()
    repo = Path.cwd()
    if args.action == "website":
        website(repo, args.base)
    elif args.action == "bundle":
        print(bundle(repo, args.root, args.sha, args.run, args.attempt, args.stamp))
    elif args.action == "admit":
        admit(repo, args.root, args.sha, args.digest, args.tag_commit, args.wheels, args.record)
    else:
        if args.checkout:
            checkout(repo, args.sha)
        print(verify(repo, args.root, args.sha, args.record, args.wheels, args.dist))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Delivery refused: {error}")
