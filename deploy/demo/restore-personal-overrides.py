#!/usr/bin/env python3
"""Restore a reviewed server-local baseline into the public_demo database."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from personal_overrides import load_deployment, read_baseline, reconcile, report_error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--overrides", type=Path,
        default=Path(__file__).absolute().with_name("personal-overrides.json"),
    )
    parser.add_argument("--authorized-database", type=Path)
    parser.add_argument("--check", action="store_true", help="Compare without changing the database")
    args = parser.parse_args()
    try:
        groups = read_baseline(args.overrides.absolute())
        load_deployment(args.authorized_database)
        reconcile(groups, apply=not args.check)
    except Exception as error:
        return report_error("verify" if args.check else "restore", error)
    print("Server-local operational configuration verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
