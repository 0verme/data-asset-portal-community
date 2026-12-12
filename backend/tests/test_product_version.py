"""Public build identity, including offline source and image deployments."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.build_info import API_CONTRACT_VERSION, load_product_version
from backend.app.fastapi_app import create_fastapi_app


class ProductVersionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "backend").mkdir()
        (self.root / "frontend").mkdir()
        pins = patch.dict(os.environ, DAP_RELEASE_TAG="", DAP_BUILD_SHA="")
        pins.start()
        self.addCleanup(pins.stop)

    def _install_metadata(self):
        frontend = self.root / "frontend"
        (frontend / "release.json").write_text('{"productVersion":"v1.2.3","websiteVersion":"v1.2.2"}')
        (frontend / "package.json").write_text('{"version":"1.2.3"}')
        (frontend / "package-lock.json").write_text('{"version":"1.2.3","packages":{"":{"version":"1.2.3"}}}')

    def test_source_requires_a_matching_pin_and_npm_snapshots(self):
        self._install_metadata()
        source = load_product_version(self.root)
        self.assertEqual("v1.2.3", source.productVersion)
        self.assertIsNone(source.buildSha)
        with patch.dict(os.environ, DAP_RELEASE_TAG="v1.2.3", DAP_BUILD_SHA="a" * 40):
            self.assertEqual("a" * 40, load_product_version(self.root).buildSha)
        with patch.dict(os.environ, DAP_RELEASE_TAG="v1.2.4"), self.assertRaisesRegex(ValueError, "checkout"):
            load_product_version(self.root)
        (self.root / "frontend/package-lock.json").write_text('{"version":"1.2.3","packages":{"":{"version":"1.2.2"}}}')
        with self.assertRaisesRegex(ValueError, "npm snapshots"):
            load_product_version(self.root)
        (self.root / "frontend/release.json").unlink()
        with self.assertRaisesRegex(ValueError, "metadata"):
            load_product_version(self.root)

    @patch("backend.app.build_info._checkout_sha", return_value="b" * 40)
    def test_checkout_rejects_conflicting_source_and_baked_versions(self, _head):
        self._install_metadata()
        with patch.dict(os.environ, DAP_BUILD_SHA="a" * 40), self.assertRaisesRegex(ValueError, "checkout"):
            load_product_version(self.root)
        for tag, sha in (("v1.2.3", "a" * 40), ("v1.2.3", None), ("v1.2.4", "b" * 40)):
            stamp = {"productVersion": tag, "buildSha": sha}
            (self.root / "backend/build-info.json").write_text(json.dumps(stamp))
            with self.assertRaisesRegex(ValueError, "checkout"):
                load_product_version(self.root)

    def test_image_preserves_baked_identity_after_a_later_release(self):
        stamp = {"productVersion": "v1.2.3", "buildSha": "b" * 40}
        (self.root / "backend/build-info.json").write_text(json.dumps(stamp), encoding="utf-8")
        with patch.dict(os.environ, DAP_RELEASE_TAG="v1.2.4", DAP_BUILD_SHA="a" * 40):
            self.assertEqual(
                {**stamp, "apiContractVersion": API_CONTRACT_VERSION},
                load_product_version(self.root).model_dump(),
            )

    def test_unstamped_partial_deployment_has_unknown_identity(self):
        info = load_product_version(self.root)
        self.assertIsNone(info.productVersion)
        self.assertIsNone(info.buildSha)

    def test_rejects_invalid_pins_and_incomplete_stamp(self):
        for pins in ({"DAP_RELEASE_TAG": "v1.0.0-rc1"}, {"DAP_BUILD_SHA": "main"}):
            with self.subTest(pins=pins), patch.dict(os.environ, pins), self.assertRaises(ValueError):
                load_product_version(self.root)
        (self.root / "backend/build-info.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "backend/build-info.json"):
            load_product_version(self.root)

    def test_endpoint_freezes_identity_and_openapi_keeps_its_contract_version(self):
        expected = load_product_version()
        app = create_fastapi_app(openapi_enabled=False)
        client = TestClient(app)
        with patch.dict(os.environ, DAP_RELEASE_TAG="v9.9.9", DAP_BUILD_SHA="b" * 40):
            self.assertEqual(expected.model_dump(), client.get("/api/version").json())
        self.assertEqual(expected.apiContractVersion, app.openapi()["info"]["version"])
        self.assertEqual(API_CONTRACT_VERSION, app.version)
        self.assertEqual(404, client.get("/openapi.json").status_code)
