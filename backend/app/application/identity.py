"""Framework-neutral authenticated identity value object."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


ADMIN_ROLE = "admin"
MAINTAINER_ROLE = "maintainer"
MAINTENANCE_ROLES = frozenset({ADMIN_ROLE, MAINTAINER_ROLE})


@dataclass(frozen=True, slots=True)
class Identity:
    """The minimum identity shared by HTTP adapters and application code."""

    role: str
    user: str | None = None
    name: str | None = None
    # Only trusted in-process subjects (workers and service accounts) lack
    # a browser session. Never expose this binding in the user profile.
    session_version: int | None = field(default=None, repr=False)

    def as_dict(self) -> dict[str, str | None]:
        return {"role": self.role, "user": self.user, "name": self.name}

    @property
    def is_admin(self) -> bool:
        return self.role == ADMIN_ROLE


def identity_from_mapping(value: Mapping[str, Any] | None) -> Identity | None:
    """Parse any non-empty role code without depending on a web framework."""
    if not isinstance(value, Mapping):
        return None
    role = str(value.get("role") or "").strip().lower()
    if not role:
        return None
    user = value.get("user") or None
    name = value.get("name") or user
    return Identity(role=role, user=user, name=name)


def identity_for_session(value: Mapping[str, Any] | None) -> Identity:
    """Normalize a successful login result without upgrading unknown roles."""
    if not isinstance(value, Mapping):
        value = {}
    role = str(value.get("role") or "").strip().lower()
    user = value.get("user") or None
    return Identity(role=role, user=user, name=value.get("name") or user)
