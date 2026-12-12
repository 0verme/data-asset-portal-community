"""Offline Repository Guard checks. No PR code, credentials or network required."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
import unittest

from scripts import issue_delivery as gate
from scripts import replay_issue_delivery as history


class FrozenDeliveryTests(unittest.TestCase):
    def test_stacked_squashes_and_closed_patch_carrier(self):
        facts = history.frozen_facts()
        pulls = history.frozen_pulls()
        for n in ("564", "565", "566", "567"):
            self.assertEqual(facts["pulls"][n]["head_tree"], facts["pulls"][n]["merge_tree"])
        self.assertEqual(facts["pulls"]["785"]["delta"], facts["pulls"]["787"]["delta"])
        self.assertEqual(set(pulls), {564, 565, 566, 567, 785, 787})
        self.assertEqual([pulls[n]["merge_commit_sha"][:8] for n in range(564, 568)],
                         ["62639cf9", "780aacf8", "7f458cc1", "e4371b21"])
        for number, pr in pulls.items():
            gate.verify_pr(history.pin(pr), pr)
            self.assertTrue(gate.commit(pr["base"]["sha"]) and gate.commit(pr["head"]["sha"]))
            if 565 <= number <= 567:
                self.assertEqual(pr["base"]["sha"], pulls[number - 1]["head"]["sha"])
                self.assertEqual(pr["base"]["ref"], f"feat/issue-562-i18n-phase{number - 565}")
                self.assertFalse(history.eligible(pr, {pr["merge_commit_sha"]}))
        # Frozen first-parent membership; use scripts/replay_issue_delivery.py
        # to recompute from the full Git objects outside shallow CI checkouts.
        for snapshot in history.SNAPSHOTS:
            with self.subTest(snapshot=snapshot):
                commits = set(facts["snapshots"][snapshot])
                self.assertEqual([n for n in range(564, 568) if pulls[n]["merge_commit_sha"] in commits], [564])
                self.assertEqual([n for n in range(564, 568) if history.eligible(pulls[n], commits)], [564])
        commits = {pulls[n]["merge_commit_sha"] for n in (785, 787)}
        self.assertFalse(history.eligible(pulls[787], commits))
        self.assertTrue(history.eligible(pulls[785], commits))


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.command("init", "--template=", "--initial-branch=main", "--object-format=sha1")
        self.command("config", "user.name", "Fixture")
        self.command("config", "user.email", "fixture@demo.invalid")
        (self.root / "scripts").mkdir()
        (self.root / "scripts/issue_delivery.py").write_bytes(Path(gate.__file__).read_bytes())
        (self.root / "app").mkdir()
        self.file = self.root / "app" / "a.bin"
        self.file.write_bytes(b"\0base")
        self.base = self.save()
        self.command("switch", "-c", "topic")
        self.file.write_bytes(b"\0new")
        self.head = self.save()
        self.command("switch", "main")
        self.command("merge", "--no-ff", "--no-edit", "topic")
        self.merge = self.command("rev-parse", "HEAD")
        self.pr = {
            "number": 10, "state": "closed", "merged_at": "2026-01-01T01:02:03Z", "merged": True,
            "merge_commit_sha": self.merge,
            "base": {"ref": "main", "sha": self.base, "repo": {"full_name": gate.REPO}},
            "head": {"sha": self.head, "repo": {"full_name": gate.REPO}},
        }
        self.item = dict(id="delivery", capability="Render the example", source=history.pin(self.pr),
                         carrier=history.pin(self.pr), proof="direct", paths=["app/"], changes=[],
                         tests=[{"job": "UI suite", "step": "Render test"}])
        self.manifest = dict(issue=12, main_sha=self.merge, approver="maintainer", run_id=40,
                             attempt=2, items=[self.item])
        self.run_info = {
            "id": 40, "event": "push", "head_branch": "main", "head_sha": self.merge, "run_attempt": 2,
            "repository": {"full_name": gate.REPO}, "head_repository": {"full_name": gate.REPO},
            "workflow_id": gate.CI_ID, "path": gate.CI_PATH, "name": "CI", "status": "completed",
            "conclusion": "success",
        }
        self.jobs = [
            dict(id=100 + i, name=name, run_id=40, run_attempt=2, head_sha=self.merge, head_branch="main",
                 workflow_name="CI", status="completed", conclusion="success", steps=[
                     dict(name="Render test", number=2, status="completed", conclusion="success")])
            for i, name in enumerate((*gate.REQUIRED, "UI suite"))
        ]
        self.role = "maintain"
        self.main_reads = 0

    def command(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(["git", *args], cwd=self.root, env=env,
                                       stderr=subprocess.PIPE, text=True).strip()

    def save(self, message="change"):
        self.command("add", "-A")
        self.command("commit", "-m", message)
        return self.command("rev-parse", "HEAD")

    def move(self, sha):
        self.manifest["main_sha"] = self.run_info["head_sha"] = sha
        for job in self.jobs:
            job["head_sha"] = sha

    def api(self, path):
        if path == "user":
            return {"login": "maintainer"}
        prefix = f"repos/{gate.REPO}/"
        self.assertTrue(path.startswith(prefix))
        suffix = path[len(prefix):]
        if suffix == "git/ref/heads/main":
            self.main_reads += 1
            return {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.manifest["main_sha"]}}
        if suffix == "issues/12":
            return {"number": 12, "repository_url": "https://api.github.com/repos/" + gate.REPO}
        if suffix == "collaborators/maintainer/permission":
            return {"role_name": self.role, "user": {"login": "maintainer"}}
        if suffix == "actions/runs/40":
            return self.run_info
        if suffix == "actions/runs/40/attempts/2/jobs?per_page=100&page=1":
            return {"jobs": self.jobs, "total_count": len(self.jobs)}
        if suffix == "pulls/10":
            return self.pr
        if suffix == "pulls/11":
            return self.other
        self.fail(f"unexpected API request {path}")

    def verify(self, approved=True, get=None):
        return gate.verify(self.manifest, approved, get or self.api, lambda *args: gate.git(*args, repo=self.root))

    def test_exact_receipt_and_read_only_preview(self):
        self.assertEqual(self.verify(False)["decision"], "NO-GO")
        receipt = self.verify()
        self.assertEqual(receipt["decision"], "GO")
        self.assertEqual(len(receipt["checks"]), 7)
        self.assertEqual(receipt["items"][0]["tests"][0]["tested_sha"], self.merge)
        self.assertEqual(self.main_reads, 4)

    def test_late_main_drift_and_unreadable_api(self):
        def drift(path):
            data = self.api(path)
            if path.endswith("heads/main") and self.main_reads == 2:
                data["object"]["sha"] = self.base
            return data

        with self.assertRaisesRegex(ValueError, "main drift"):
            self.verify(get=drift)
        with self.assertRaises(OSError):
            self.verify(get=lambda path: (_ for _ in ()).throw(OSError("offline")))

    def test_reject_pr_only_wrong_repo_run_attempt_or_missing_required_checks(self):
        for key, value in (("event", "pull_request"), ("head_sha", self.head), ("head_branch", "test"),
                           ("path", "other"), ("workflow_id", 1), ("run_attempt", 1),
                           ("conclusion", "failure"), ("repository", {"full_name": "fake/fork"}),
                           ("head_repository", {"full_name": "fake/fork"})):
            old = self.run_info[key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "invalid CI"):
                self.run_info[key] = value
                self.verify()
            self.run_info[key] = old
        for key, value in (("run_id", 41), ("head_sha", self.head), ("run_attempt", 1), ("conclusion", "skipped")):
            old = self.jobs[0][key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.jobs[0][key] = value
                self.verify()
            self.jobs[0][key] = old
        self.jobs.pop(0)
        with self.assertRaisesRegex(ValueError, "Repository Guard"):
            self.verify()

    def test_no_unknown_fields_duplicate_ids_missing_receipts_or_scripts(self):
        for field, value in (("paths", ["../outside"]), ("source", {}), ("carrier", None),
                             ("proof", "merged"), ("tests", []), ("command", "false")):
            case = copy.deepcopy(self.manifest)
            case["items"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                gate.validate(case)
        with self.assertRaises(ValueError):
            gate.validate(self.manifest | {"items": [self.item, self.item]})
        with self.assertRaisesRegex(ValueError, "duplicate JSON"):
            json.loads('{"issue":1,"issue":2}', object_pairs_hook=gate.unique_keys)

    def test_bad_manifest_cli_is_fail_closed(self):
        plan = self.root / "delivery.json"
        plan.write_text('{"issue": 12}', encoding="utf-8")
        result = subprocess.run([sys.executable, gate.__file__, str(plan)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["decision"], "NO-GO")

    def test_renamed_path_needs_a_new_carrier(self):
        self.file.rename(self.file.with_name("relocated.bin"))
        self.move(self.save("reorganize"))
        self.assertEqual(self.verify()["items"][0]["status"], "reverted")

    def test_reviewed_base_can_precede_actual_integration_on_first_parent_only(self):
        self.command("switch", "-c", "advanced", self.base)
        (self.root / "unrelated").write_text("independent main change", encoding="utf-8")
        actual_parent = self.save()
        self.command("merge", "--no-ff", "--no-edit", "topic")
        merge = self.command("rev-parse", "HEAD")
        self.pr["merge_commit_sha"] = merge
        self.move(merge)
        receipt = self.verify()
        self.assertEqual(receipt["decision"], "GO")
        self.assertEqual(receipt["items"][0]["integration_parent"], actual_parent)
        self.assertEqual(receipt["items"][0]["paths"], ["app/a.bin"])
        for invalid in (self.head, merge):
            with self.subTest(base=invalid):
                self.pr["base"]["sha"] = invalid
                self.item.update(source=history.pin(self.pr), carrier=history.pin(self.pr))
                denied = self.verify()
                self.assertEqual(denied["decision"], "NO-GO")
                self.assertIn("carrier base", denied["items"][0]["reason"])

    def test_unreachable_merge_or_wrong_origin_is_rejected(self):
        self.pr["merge_commit_sha"] = self.head
        self.assertEqual(self.verify()["decision"], "NO-GO")
        self.pr["merge_commit_sha"] = self.merge
        self.pr["base"]["repo"]["full_name"] = "another/project"
        self.assertEqual(self.verify()["decision"], "NO-GO")

    def test_incomplete_or_duplicate_job_api_response(self):
        def missing(path):
            data = self.api(path)
            if "total_count" in data:
                data["total_count"] += 1
            return data

        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.verify(get=missing)
        self.jobs.append(self.jobs[0])
        with self.assertRaisesRegex(ValueError, "invalid job"):
            self.verify()

    def test_wrong_carrier_pin_or_scope_is_no_go(self):
        self.item["carrier"]["head_sha"] = self.base
        self.assertEqual(self.verify()["decision"], "NO-GO")
        self.item["carrier"]["head_sha"] = self.head
        self.item["paths"] = ["app/a.bin", "app/missing"]
        result = self.verify()
        self.assertEqual(result["decision"], "NO-GO")
        self.assertEqual(result["items"][0]["status"], "partial")

    def test_equivalent_closed_patch_and_binary_mismatch(self):
        self.other = copy.deepcopy(self.pr)
        self.other.update(number=11, merged=False, merged_at=None)
        self.item.update(source=history.pin(self.other), carrier=history.pin(self.other), proof="patch")
        self.assertEqual(self.verify()["decision"], "NO-GO")
        self.item["carrier"] = history.pin(self.pr)
        self.assertEqual(self.verify()["decision"], "GO")
        self.command("switch", "-c", "other", self.base)
        self.file.write_bytes(b"\0different")
        self.other["head"]["sha"] = self.save()
        self.item["source"] = history.pin(self.other)
        self.command("switch", "main")
        self.assertEqual(self.verify()["items"][0]["status"], "partial")
        self.item["proof"] = "replacement"
        self.assertEqual(self.verify(False)["decision"], "NO-GO")
        self.assertEqual(self.verify()["decision"], "GO")
        self.jobs[-1]["steps"][0]["conclusion"] = "skipped"
        self.assertEqual(self.verify()["decision"], "NO-GO")
        self.role = "write"
        with self.assertRaisesRegex(ValueError, "maintainer"):
            self.verify()

    def test_every_item_requires_current_domain_evidence(self):
        second = copy.deepcopy(self.item)
        second.update(id="missing", tests=[{"job": "UI suite", "step": "Missing"}])
        self.manifest["items"].append(second)
        receipt = self.verify()
        self.assertEqual(receipt["decision"], "NO-GO")
        self.assertEqual([i["status"] for i in receipt["items"]], ["delivered", "unverified"])

    def test_explicit_revert_and_restoration_must_be_acknowledged(self):
        self.command("revert", "--no-edit", "-m", "1", self.merge)
        revert = self.command("rev-parse", "HEAD")
        self.move(revert)
        self.assertEqual(self.verify()["items"][0]["status"], "reverted")
        self.command("revert", "--no-edit", revert)
        restore = self.command("rev-parse", "HEAD")
        self.move(restore)
        self.assertEqual(self.verify()["decision"], "NO-GO")
        self.item["changes"] = [restore, revert]
        self.assertEqual(self.verify()["decision"], "GO")

    def test_subsequent_merge_recorded_and_silent_revert_blocks(self):
        self.command("switch", "-c", "edit")
        self.file.write_bytes(b"\0improved")
        self.save()
        self.command("switch", "main")
        self.command("merge", "--no-ff", "--no-edit", "edit")
        merge = self.command("rev-parse", "HEAD")
        self.move(merge)
        self.assertEqual(self.verify()["items"][0]["changes"], [merge])
        self.item["changes"] = [merge]
        self.assertEqual(self.verify()["decision"], "GO")
        self.file.write_bytes(b"\0base")
        self.move(self.save("unrelated cleanup"))
        self.assertEqual(self.verify()["items"][0]["status"], "reverted")
