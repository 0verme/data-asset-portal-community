#!/usr/bin/env python3
"""Check frozen issue history. Never issue a live acceptance receipt."""
import json
import sys

if __package__:
    from . import issue_delivery as gate
else:
    import issue_delivery as gate

SNAPSHOTS = (
    "3bf5b76338a67564c70788f5df466902f9aeba3e",
    "06613062b77966506015f5e7efa9e3be5098ba95",
)
FIXTURE = gate.ROOT / "backend/tests/fixtures/issue_delivery_history.json"


def frozen_facts():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"), object_pairs_hook=gate.unique_keys)
    gate.fields(data, "snapshots pulls")
    gate.require(set(data["snapshots"]) == set(SNAPSHOTS), "snapshot inventory changed")
    return data


def frozen_pulls():
    data = frozen_facts()["pulls"]
    pulls = {}
    for number, row in data.items():
        extra = "head_tree merge_tree" if int(number) <= 567 else "delta"
        gate.fields(row, "merged_at merge_commit_sha base_ref base_sha head_sha " + extra)
        repo = {"full_name": gate.REPO}
        pulls[int(number)] = {
            "number": int(number), "state": "closed", "merged": row["merged_at"] is not None,
            "merged_at": row["merged_at"], "merge_commit_sha": row["merge_commit_sha"],
            "base": {"ref": row["base_ref"], "sha": row["base_sha"], "repo": repo},
            "head": {"sha": row["head_sha"], "repo": repo},
        }
    return pulls


def pin(pr):
    return dict(number=pr["number"], base_ref=pr["base"]["ref"], base_sha=pr["base"]["sha"],
                head_sha=pr["head"]["sha"])


def eligible(pr, first_parent):
    try:
        gate.carrier_merge(pr, first_parent)
    except ValueError:
        return False
    return True


def replay():
    pulls = frozen_pulls()
    facts = frozen_facts()
    for snapshot in SNAPSHOTS:
        history = set(gate.git("rev-list", "--first-parent", snapshot).split())
        ancestors = set(gate.git("rev-list", snapshot).split())
        observed = {pr["merge_commit_sha"] for pr in pulls.values() if pr["merge_commit_sha"] in ancestors}
        gate.require(observed == set(facts["snapshots"][snapshot]), "frozen membership differs from Git")
        reachable = [n for n in range(564, 568) if pulls[n]["merge_commit_sha"] in ancestors]
        gate.require(reachable == [564], f"{snapshot}: unexpected #562 topology")
        print(f"{snapshot}: #562 NO-GO, reachable {reachable}")
    for n in range(564, 568):
        pr = pulls[n]
        actual = pr["merge_commit_sha"]
        gate.require(gate.git("show", "-s", "--format=%P", actual).strip() == pr["base"]["sha"],
                     f"#{n}: wrong squash parent")
        record = facts["pulls"][str(n)]
        gate.require(gate.git("rev-parse", actual + "^{tree}").strip() == record["merge_tree"] ==
                     record["head_tree"] == gate.git("rev-parse", pr["head"]["sha"] + "^{tree}").strip(),
                     f"#{n}: wrong tree")
    for n in (785, 787):
        pr = pulls[n]
        after = pr["head"]["sha"] if n == 787 else pr["merge_commit_sha"]
        changes = gate.delta(gate.git, pr["base"]["sha"], after)
        delta = changes["backend/tests/test_rag_search_service.py"]
        gate.require(list(map(list, delta)) == facts["pulls"][str(n)]["delta"], f"#{n}: wrong file")
    gate.require(pulls[564]["head"]["sha"] not in ancestors,
                 "expected unreachable squash head")
    gate.require(not eligible(pulls[787], history), "#787 closed PR unexpectedly accepted")
    for source, carrier, paths, sha in (
        (564, 564, ["frontend/", ".github/"], pulls[564]["merge_commit_sha"]),
        (787, 785, ["backend/tests/test_rag_search_service.py"], snapshot),
    ):
        item = dict(source=pin(pulls[source]), carrier=pin(pulls[carrier]), proof="patch", paths=paths, changes=[])
        result = gate.topology(item, pulls[source], pulls[carrier], sha, history)
        gate.require(result["status"] == "delivered", f"#{source}: {result}")
        print(f"#{source} via #{carrier}: MATCH, {len(result['paths'])} path(s)")
    print("Topology only. No CI or maintainer attestation.")


if __name__ == "__main__":
    try:
        replay()
    except (ValueError, OSError, KeyError) as exc:
        sys.exit(f"Replay failed: {exc}")
