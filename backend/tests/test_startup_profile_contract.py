"""Fresh ASGI and spawn processes, independent of the test runner's imports."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


def read_instances():
    from backend.app.db.facade import get_db_profile
    from backend.app.services.ai_ask_admission import ai_ask_admission
    from backend.app.services.assets_service import assets_service

    return [ai_ask_admission.max_concurrent, ai_ask_admission.max_queued,
            ai_ask_admission.queue_wait_ms, assets_service._default_schema_prefix,
            get_db_profile("dw")["jar_path"]]


def spawned_check(queue):
    queue.put(read_instances())


def probe():
    import multiprocessing
    from backend.app import settings
    from fastapi.testclient import TestClient
    from uvicorn.importer import import_from_string

    fixture = Path(sys.argv[1])
    settings._ENV_FILES = tuple(fixture / str(index) for index in range(4))
    app = import_from_string("backend.asgi:app")
    with TestClient(app) as client:
        assert client.get("/healthz").json()["status"] == "ok"
    ctx = multiprocessing.get_context("spawn")
    queue = ctx.Queue()
    child = ctx.Process(target=spawned_check, args=(queue,))
    child.start()
    try:
        state = queue.get(timeout=20)
    finally:
        child.join(5)
        if child.is_alive():
            child.kill()
            child.join()
        queue.close()
    assert child.exitcode == 0
    print(json.dumps([read_instances(), state]))


class StartupProfileContractTests(unittest.TestCase):
    def test_four_file_layers_and_process_produce_identical_instances(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            configs = root / "external" / "configs"
            configs.mkdir(parents=True)
            jar = configs.parent / "synthetic.jar"
            jar.touch()
            profile = configs / "profiles.yaml"
            template = ROOT / "backend/configs/database.example.yaml"
            fixture = yaml.safe_load(template.read_text(encoding="utf-8"))["profiles"]["gauss_primary"]
            fixture["jar_path"] = jar.name
            profile.write_text(yaml.safe_dump({"profiles": {"dw": fixture}}))
            values = {"AI_ASK_MAX_CONCURRENCY": "7", "AI_ASK_MAX_QUEUE": "3",
                      "AI_ASK_QUEUE_WAIT_MS": "4800", "ASSET_SCHEMA_PREFIX": "test_",
                      "ASSET_DB_CONFIG_PATH": str(profile)}
            env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT") if key in os.environ}
            env.update(PYTHONPATH=str(ROOT), APP_SECRET_KEY="isolated-test-secret")
            for source in ("files", "process"):
                with self.subTest(source=source):
                    for index in range(4):
                        (root / str(index)).write_text("AI_ASK_MAX_CONCURRENCY=1\n")
                    if source == "files":
                        (root / "3").write_text("".join(f"{k}={v}\n" for k, v in values.items()))
                    else:
                        env.update(values)
                    out = subprocess.check_output([sys.executable, __file__, name],
                                                  cwd=root, env=env, text=True, timeout=45)
                    expected = [7, 3, 4800, "test_", str(jar)]
                    self.assertEqual(json.loads(out), [expected, expected])


if __name__ == "__main__":
    probe()
