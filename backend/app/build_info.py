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
            ["git", "rev-parse", "--verify", "HEAD^{commit}"],
            cwd=root, text=True, stderr=subprocess.DEVNULL, timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Cannot verify checkout HEAD") from exc


def _source_tag(root: Path, checkout: bool) -> str | None:
    frontend = root / "frontend"
    pin = frontend / "release.json"
    package = frontend / "package.json"
    if not checkout and not pin.exists() and not package.exists():
        return None  # backend-only image or unstamped partial deployment
    try:
        tag = json.loads(pin.read_text(encoding="utf-8"))["productVersion"]
        manifest = json.loads(package.read_text(encoding="utf-8"))
        lock = json.loads((frontend / "package-lock.json").read_text(encoding="utf-8"))
        versions = (manifest["version"], lock["version"], lock["packages"][""]["version"])
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("Missing or malformed frontend version metadata") from exc
    if not all(isinstance(value, str) and f"v{value}" == tag for value in versions):
        raise ValueError("Product version does not match npm snapshots")
    return tag


def load_product_version(root: Path = ROOT) -> ProductVersion:
    head = _checkout_sha(root)
    source = _source_tag(root, head is not None)
    stamp = root / "backend/build-info.json"
    if stamp.is_file():
        # The immutable image stamp wins over runtime environment variables.
        info = json.loads(stamp.read_text(encoding="utf-8"))
        if not isinstance(info, dict) or info.get("productVersion") is None or "buildSha" not in info:
            raise ValueError("backend/build-info.json must contain productVersion and buildSha")
        tag, sha = info["productVersion"], info["buildSha"]
    else:
        tag = os.environ.get("DAP_RELEASE_TAG", "").strip() or source
        sha = os.environ.get("DAP_BUILD_SHA", "").strip() or head
    if (source and source != tag) or (head and head != sha):
        raise ValueError("Backend version does not match the checkout")
    return ProductVersion(productVersion=tag, buildSha=sha)
