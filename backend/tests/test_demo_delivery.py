"""Real disposable Git histories and local CI bundles. No GitHub or host writes."""

import base64
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deploy.demo import delivery


class DemoDeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.bundle = self.root / "bundle"
        self.record = self.root / "trusted.json"
        self.wheels = self.root / "wheels"
        self.wheels.mkdir()
        (self.wheels / "dependency.whl").write_bytes(b"fixture")
        self.git("init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text("frontend/dist/\n")
        self.front = self.repo / "frontend"
        self.front.mkdir()
        self.pin = {"productVersion": "v1.2.3", "websiteVersion": "v1.2.2"}
        self.write("release.json", self.pin)
        self.write("package.json", {"version": "1.2.3"})
        self.write("package-lock.json", {"version": "1.2.3", "packages": {"": {"version": "1.2.3"}}})
        migrations = self.repo / "backend/alembic/versions"
        migrations.mkdir(parents=True)
        (self.repo / "backend/requirements.txt").write_text("fixture==1\n")
        (migrations / "base.py").write_text('revision = "base"\ndown_revision = None\n')
        (migrations / "add.py").write_text('revision = "added"\ndown_revision = "base"\n')
        self.tag_sha = self.commit()
        self.git("tag", "v1.2.3")
        (self.repo / "backend/asgi.py").write_text("# a later build of the same version\n")
        self.sha = self.commit()
        (self.front / "dist").mkdir()
        (self.front / "dist/index.html").write_text("entry")
        self.stamp = {"buildSha": self.sha, "productVersion": "v1.2.3"}
        self.write("dist/build-info.json", self.stamp)
        self.backend = self.root / "stamp"
        self.backend.write_text(json.dumps(self.stamp))
        # Backend CI also runs on hosts without Node.
        original = subprocess.check_output
        def versions(argv, **kwargs):
            return "22.0.0" if argv[0] in ("node", "npm") else original(argv, **kwargs)
        with patch("subprocess.check_output", side_effect=versions):
            self.expected = delivery.bundle(self.repo, self.bundle, self.sha, 42, 2, self.backend)
        self.run_info = dict(event="push", head_branch="main", head_sha=self.sha, conclusion="success",
                             path=".github/workflows/ci.yml", id=42, run_attempt=2)
        self.release = dict(tag_name="v1.2.3", draft=False, prerelease=False, published_at="fixture")

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@demo.invalid",
                                        "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                                       cwd=self.repo, text=True).strip()

    def write(self, path, value):
        (self.front / path).write_text(json.dumps(value))

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def api(self, path):
        fixture = {
            "actions/runs/42/attempts/2": self.run_info,
            "releases/tags/v1.2.3": self.release,
            "git/ref/tags/v1.2.3": {"object": {"type": "tag", "sha": "c" * 40}},
            "git/tags/" + "c" * 40: {"object": {"type": "commit", "sha": self.tag_sha}},
            f"actions/workflows/ci.yml/runs?branch=main&event=push&head_sha={self.tag_sha}&status=success":
                {"workflow_runs": [{**self.run_info, "head_sha": self.tag_sha}]},
            f"compare/{self.tag_sha}...{self.sha}": {"status": "ahead"},
            f"contents/frontend/release.json?ref={self.tag_sha}": {
                "encoding": "base64", "content": base64.b64encode(json.dumps(self.pin).encode()).decode()},
        }
        return fixture[path]

    def admit(self):
        with patch.object(delivery, "github", side_effect=self.api):
            delivery.admit(self.repo, self.bundle, self.sha, self.expected, self.tag_sha, self.wheels, self.record)

    def verify(self, **options):
        return delivery.verify(self.repo, self.bundle, self.sha, self.record, **options)

    def test_approval_is_separate_from_build_and_offline_reuse_never_consults_latest(self):
        with self.assertRaisesRegex(ValueError, "approval"):
            self.verify()
        self.admit()
        approval = json.loads(self.record.read_text())
        self.assertEqual(self.tag_sha, approval["tagCommit"])
        self.assertEqual(self.sha, approval["delivery"]["buildSha"])
        self.assertEqual(["1.2.3"] * 3, approval["delivery"]["npmVersions"])
        with patch.object(delivery, "github", side_effect=OSError("offline")):
            self.assertEqual("added", self.verify(wheels=self.wheels))
            old = self.root / "verified-release"
            shutil.copytree(self.bundle / "dist", old)
            shutil.rmtree(self.bundle / "dist")
            self.assertEqual("added", self.verify(dist=old))
            (old / "index.html").write_text("tampered")
            with self.assertRaisesRegex(ValueError, "content"):
                self.verify(dist=old)
            (old / "index.html").unlink()
            (old / "index.html").symlink_to(self.front / "dist/index.html")
            with self.assertRaisesRegex(ValueError, "symlink"):
                self.verify(dist=old)

    def test_admission_requires_external_digest_exact_release_and_protected_success(self):
        with patch.object(delivery, "github", side_effect=OSError("offline")), self.assertRaises(OSError):
            delivery.admit(self.repo, self.bundle, self.sha, self.expected, self.tag_sha, self.wheels, self.record)
        for change in ({"head_sha": self.tag_sha}, {"head_branch": "topic"}, {"event": "pull_request"},
                       {"conclusion": "failure"}, {"run_attempt": 1}, {"path": "other"}):
            with self.subTest(change), patch.dict(self.run_info, change), self.assertRaisesRegex(ValueError, "CI"):
                self.admit()
        for change in ({"draft": True}, {"prerelease": True}, {"published_at": None}, {"tag_name": "v1.2.4"}):
            with self.subTest(change), patch.dict(self.release, change), self.assertRaisesRegex(ValueError, "published"):
                self.admit()
        with patch.object(delivery, "github", side_effect=self.api), self.assertRaisesRegex(ValueError, "commit"):
            delivery.admit(self.repo, self.bundle, self.sha, self.expected, self.sha, self.wheels, self.record)
        with self.assertRaisesRegex(ValueError, "digest"):
            delivery.admit(self.repo, self.bundle, self.sha, "a" * 64, self.tag_sha, self.wheels, self.record)
        self.assertFalse(self.record.exists())

    def test_rejects_mutated_stamps_dependencies_and_rewritten_candidate(self):
        self.admit()
        for file in ("dist/build-info.json", "backend/build-info.json"):
            stamp = self.bundle / file
            saved = stamp.read_bytes()
            for change in ({"productVersion": "v1.2.4"}, {"buildSha": self.tag_sha}):
                stamp.write_text(json.dumps({**self.stamp, **change}))
                with self.assertRaisesRegex(ValueError, "identity"):
                    self.verify()
            stamp.write_bytes(saved)
        (self.wheels / "dependency.whl").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "dependency"):
            self.verify(wheels=self.wheels)
        (self.bundle / "candidate.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.verify()

    def test_candidate_cannot_change_public_website_until_exact_release(self):
        with patch.object(delivery, "github", side_effect=AssertionError("unexpected network")):
            delivery.website(self.repo, self.tag_sha)
        self.write("release.json", {**self.pin, "websiteVersion": "v1.2.3"})
        self.commit()
        with patch.object(delivery, "github", side_effect=self.api):
            with patch.dict(self.release, draft=True), self.assertRaisesRegex(ValueError, "published"):
                delivery.website(self.repo, self.sha)
            delivery.website(self.repo, self.sha)
        with self.assertRaisesRegex(ValueError, "HEAD"):
            delivery.checkout(self.repo, self.sha)
        self.write("package.json", {"version": "1.2.2"})
        with self.assertRaisesRegex(ValueError, "dirty"):
            delivery.checkout(self.repo, self.git("rev-parse", "HEAD"))
        with self.assertRaisesRegex(ValueError, "npm"):
            delivery.package(self.repo, self.commit())
