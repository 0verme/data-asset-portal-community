"""Offline identity of this backend artifact. Resolved once at app creation."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
API_CONTRACT_VERSION = "0.2.0"


class ProductVersion(BaseModel):
    productVersion: Annotated[
        str, Field(pattern=r"^v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}$")
    ] | None
    buildSha: Annotated[str, Field(pattern=r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")] | None
    apiContractVersion: str = API_CONTRACT_VERSION


def _checkout_sha(root: Path) -> str | None:
    if not (root / ".git").exists():  # avoid picking up an enclosing project's HEAD
        return None
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=root, text=True, stderr=subprocess.DEVNULL, timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def load_product_version(root: Path = ROOT) -> ProductVersion:
    stamp = root / "backend/build-info.json"
    if stamp.is_file():
        # Image builders copy this file from the build of the same revision.
        info = json.loads(stamp.read_text(encoding="utf-8"))
        if not isinstance(info, dict) or info.get("productVersion") is None or "buildSha" not in info:
            raise ValueError("backend/build-info.json must contain productVersion and buildSha")
        tag, sha = info["productVersion"], info["buildSha"]
    else:
        tag = os.environ.get("DAP_RELEASE_TAG", "").strip() or None
        package = root / "frontend/package.json"
        if tag is None and package.is_file():
            # The existing post-publication sync owns this source snapshot.
            version = json.loads(package.read_text(encoding="utf-8"))["version"]
            tag = f"v{version}"
        sha = os.environ.get("DAP_BUILD_SHA", "").strip() or _checkout_sha(root)

    return ProductVersion(productVersion=tag, buildSha=sha)
