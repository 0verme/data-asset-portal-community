"""Bounded diagnostics for a single authorized table. No raw audit evidence on this surface."""

import json
import logging
from typing import get_args

from sqlalchemy import and_, func, or_, select

from ..application.errors import PermissionDeniedError
from ..contracts.lineage_audit import IssueType
from ..db.facade import database_transaction
from ..db.lineage_audit_v1 import fact
from ..db.tables import asset_field, indicator_item, indicator_source, menu_table
from . import lineage_audit
from .readiness import present

LOGGER = logging.getLogger(__name__)
MAX_PUBLIC_FACTS = 5


def metadata_state(row, key, *, permitted=True):
    # Only a known, applicable and absent value can become a remediation item.
    if not permitted:
        return "unauthorized"
    if key not in row:
        return "unknown"
    if key in {"domain_code", "layer_code"}:
        if "source_key" not in row:
            return "unknown"
        if not str(row["source_key"] or "").strip():
            return "not_applicable"
    return "present" if str(row[key] or "").strip() else "missing"


def _risk(row, code, *, severity="warning", count=None):
    result = {
        "risk_id": f"{row['asset_id']}-{code}",
        "rule_code": code,
        "severity": severity,
        "risk_source": "portal",
        "asset_name": row["table_name"],
    }
    if count is not None:
        result["count"] = int(count)
    return result


def _field_gaps(db, asset_id):
    c = asset_field.c
    return db.fetch_rows(
        select(func.count().label("n")).select_from(asset_field).where(
            c.asset_id == asset_id, c.is_deleted == "N",
            or_(~present(c.field_cn_name), ~present(c.field_desc)),
        )
    )[0]["n"]


def _invalid_references(db, asset_id):
    f, i, s = asset_field.c, indicator_item.c, indicator_source.c
    live = and_(i.status_code == "enabled", i.is_deleted == "N")
    result = select(1).where(
        live, i.source_asset_id == asset_id, i.result_field_id == f.field_id
    ).exists()
    source = (
        select(1)
        .select_from(indicator_item.join(indicator_source, s.indicator_pk == i.indicator_pk))
        .where(live, s.is_deleted == "N", s.source_asset_id == asset_id, s.source_field_id == f.field_id)
        .exists()
    )
    # Count each referenced field once, including when it is both a result and a source.
    return db.fetch_rows(
        select(func.count().label("n")).select_from(asset_field).where(
            f.asset_id == asset_id, f.is_deleted == "Y", or_(result, source),
        )
    )[0]["n"]


def _open_facts(row, viewer):
    if "lineage:read" not in viewer.permissions or not row.get("schema_name"):
        return []
    target = f"{row['schema_name']}.{row['table_name']}".upper()
    with lineage_audit.reading(viewer) as current:
        # No fallback to a superseded publication. This surface is catalog-only even for admins.
        if not current or current["catalog_visible"] != "Y":
            return []
        header = json.loads(current["header_json"])
        if header.get("error") or (header.get("snapshot") or {}).get("state") != "ACTIVE":
            return []
        c = fact.c
        items = lineage_audit.db.fetch_rows(
            select(c.stable_key, c.issue_type, c.severity, c.detail_json, c.target_table)
            .where(c.batch_key == current["batch_key"], c.is_public == "Y", c.disposition == "OPEN",
                   c.target_table == target)
            .order_by(c.stable_key)
            .limit(MAX_PUBLIC_FACTS)
        )
        risks = []
        for item in items:
            bound = json.loads(item["detail_json"]).get("asset_id")
            if (type(bound) is not int or bound != row["asset_id"] or item["target_table"] != target
                    or item["issue_type"] not in get_args(IssueType)):
                continue
            risk = _risk(row, "AUDIT_OPEN", severity="error" if item["severity"] == "HIGH" else "warning")
            risk.update(risk_source="code_audit", risk_id=item["stable_key"], issue_type=item["issue_type"])
            risks.append(risk)
        return risks


def asset_risks(row, db, viewer):
    if viewer is None or viewer.profile != "internal" or "asset:read" not in viewer.permissions:
        return []
    try:
        with database_transaction():
            m = menu_table.c
            statement = select(m.menu_code).where(m.is_active == "Y", m.menu_code.in_(("dwm", "indicator")))
            if not viewer.admin:
                statement = statement.where(m.admin_only == "N")
            menus = {item["menu_code"] for item in db.fetch_rows(statement)}
            if "dwm" not in menus:
                return []
            risks = [
                _risk(row, rule) for key, rule in (
                    ("owner_name", "MISSING_OWNER"), ("table_desc", "MISSING_DESCRIPTION"),
                    ("layer_code", "MISSING_LAYER"), ("domain_code", "MISSING_DOMAIN"),
                ) if metadata_state(row, key) == "missing"
            ]
            if gaps := _field_gaps(db, row["asset_id"]):
                risks.append(_risk(row, "FIELD_DESCRIPTION_GAPS", count=gaps))
            if "indicator" in menus and "indicator:read" in viewer.permissions:
                if broken := _invalid_references(db, row["asset_id"]):
                    risks.append(_risk(row, "DELETED_FIELD_REFERENCE", severity="error", count=broken))
    except Exception:
        LOGGER.warning("Optional table health unavailable")
        return []
    try:
        risks.extend(_open_facts(row, viewer))
    except PermissionDeniedError:
        pass
    except Exception:
        # An optional or concurrently replaced audit publication cannot break table reads.
        LOGGER.warning("Optional audit health unavailable")
    return risks
