#!/usr/bin/env python3
"""Preview or explicitly publish a reviewed public_demo operational baseline."""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

from personal_overrides import encode, load_deployment, publish, report_error, snapshot


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorized-database", type=Path, required=True)
    parser.add_argument("--write", type=Path, help="Atomically replace this baseline, retaining a backup")
    parser.add_argument("--reviewed-sha256", help="Digest displayed by the preview")
    args = parser.parse_args()
    if bool(args.write) != bool(args.reviewed_sha256):
        parser.error("--write and --reviewed-sha256 must be supplied together")
    path = args.write.absolute() if args.write else None
    try:
        load_deployment(args.authorized_database)
        encoded = encode(snapshot())
        if path is None:
            sys.stdout.buffer.write(encoded)
            print(f"Preview SHA-256: {hashlib.sha256(encoded).hexdigest()}", file=sys.stderr)
        else:
            publish(path, encoded, args.reviewed_sha256)
            print("Reviewed baseline published")
    except Exception as error:
        return report_error("export", error)
    return 0


if __name__ == "__main__":
    sys.exit(main())
