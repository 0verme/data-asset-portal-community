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

    def test_source_uses_release_sync_snapshot_and_explicit_offline_inputs(self):
        package = self.root / "frontend/package.json"
        package.write_text('{"version":"1.2.3"}', encoding="utf-8")
        source = load_product_version(self.root)
        self.assertEqual("v1.2.3", source.productVersion)
        self.assertIsNone(source.buildSha)
        with patch.dict(os.environ, DAP_RELEASE_TAG="v1.2.4", DAP_BUILD_SHA="a" * 40):
            pinned = load_product_version(self.root)
            self.assertEqual("v1.2.4", pinned.productVersion)
            self.assertEqual("a" * 40, pinned.buildSha)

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
        with patch.dict(os.environ, DAP_RELEASE_TAG="v1.2.3", DAP_BUILD_SHA="b" * 40):
            app = create_fastapi_app(openapi_enabled=False)
        client = TestClient(app)
        self.assertEqual({
            "productVersion": "v1.2.3", "buildSha": "b" * 40,
            "apiContractVersion": app.openapi()["info"]["version"],
        }, client.get("/api/version").json())
        self.assertEqual(API_CONTRACT_VERSION, app.version)
        self.assertEqual(404, client.get("/openapi.json").status_code)
