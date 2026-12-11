"""Database provider availability is independent of repository modules."""

from __future__ import annotations

import subprocess
import sys
import textwrap
import unittest
from pathlib import Path


class DatabaseProviderAvailabilityTests(unittest.TestCase):
    def test_sqlite_facade_loads_without_jdbc_dependencies(self):
        probe = textwrap.dedent('''
            import builtins

            real_import = builtins.__import__

            def guarded_import(name, *args, **kwargs):
                if name.split(".", 1)[0].lower() in {"jaydebeapi", "jpype", "jpype1"}:
                    raise AssertionError(f"unexpected JDBC dependency import: {name}")
                return real_import(name, *args, **kwargs)

            builtins.__import__ = guarded_import
            from backend.app.db.facade import get_provider
            from backend.app.db.registry import available_adapter_names

            assert "sqlite" in available_adapter_names()
            assert get_provider("sqlite").name == "sqlite"
        ''')
        result = subprocess.run(
            [sys.executable, "-c", probe], cwd=Path(__file__).resolve().parents[2],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stderr)

    def test_adapter_registry_lists_all_provider_types(self):
        from backend.app.db.registry import available_adapter_names

        self.assertEqual(("gaussdb", "mysql", "postgres", "sqlite"), available_adapter_names())


if __name__ == "__main__":
    unittest.main()
