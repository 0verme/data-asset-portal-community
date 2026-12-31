"""ID-based, manually documented mapping inputs. Catalogue and fact reads are projections."""

import hashlib
import json

from sqlalchemy import and_, insert, select, update

from ..application import actor_aware
from ..db.facade import database_read_snapshot, database_transaction
from ..db.manual_governance import registration, standard
from ..db.mapping_reference import reference
from ..db.tables import (
    asset_field, asset_table, lineage_node, manual_code_table, mapping_field, mapping_table, upstream_system,
)
from .catalog_page import MAX_ROWS
from .lineage_impact_catalog import ImpactReader
from .lineage_impact import _scope
from .lineage_service import _database_node, _decode_json
from .manual_governance import GovernanceError, ManualGovernanceService
from .operation_log_service import OPERATION_TYPE_CREATE, OPERATION_TYPE_UPDATE, operation_log_service


def _snapshot(row):
    return {
        "tablePk": row["table_pk"], "sourceSystemId": row["upstream_system_id"],
        "sourceTable": row["source_table_name"], "sourceField": row["source_field_name"],
        "targetLayer": row["target_layer_code"], "targetTable": row["target_table_name"],
        "targetField": row["target_field_name"], "rule": row["mapping_rule"],
    }


def _revision(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


_MAPPING = mapping_field.join(mapping_table, mapping_field.c.table_pk == mapping_table.c.table_pk).join(
    upstream_system, upstream_system.c.system_pk == mapping_table.c.upstream_system_id
)
_MAPPING_COLUMNS = (
    mapping_table.c.table_pk, mapping_table.c.upstream_system_id, mapping_table.c.source_table_name,
    mapping_table.c.target_layer_code, mapping_table.c.target_table_name,
    mapping_field.c.source_field_name, mapping_field.c.target_field_name, mapping_field.c.mapping_rule,
)
_LIVE_MAPPING = (
    mapping_table.c.is_deleted == "N", mapping_field.c.is_deleted == "N", upstream_system.c.is_deleted == "N",
)


class MappingReferenceService(ManualGovernanceService):
    def mapping(self, field_pk):
        rows = self._fetch_rows(select(*_MAPPING_COLUMNS).select_from(_MAPPING).where(
            mapping_field.c.field_pk == field_pk, *_LIVE_MAPPING,
        ))
        if not rows:
            raise GovernanceError(404, "MAPPING_UNAVAILABLE", "映射行已不可用")
        return _snapshot(rows[0])

    def items(self, *conditions, page, size):
        r, f, a, m = reference.c, asset_field.c, asset_table.c, mapping_field.c
        offset = (page - 1) * size
        if offset >= MAX_ROWS:
            return {"items": [], "hasMore": False}
        # Every filter belongs to the reference itself. Page its primary keys
        # first, then read long notes and optional (possibly deleted) relations.
        keys = (select(r.reference_id).where(*conditions).order_by(r.reference_id)
                .limit(size + 1).offset(offset).subquery())
        source = (keys.join(reference, r.reference_id == keys.c.reference_id)
                  .outerjoin(mapping_field, r.field_pk == m.field_pk)
                  .outerjoin(mapping_table, mapping_table.c.table_pk == m.table_pk)
                  .outerjoin(upstream_system, upstream_system.c.system_pk == mapping_table.c.upstream_system_id)
                  .outerjoin(registration, registration.c.table_id == r.table_id)
                  .outerjoin(manual_code_table, manual_code_table.c.table_id == r.table_id)
                  .outerjoin(asset_table, r.asset_id == a.asset_id)
                  .outerjoin(asset_field, and_(r.asset_id == f.asset_id, r.field_id == f.field_id))
                  .outerjoin(standard, and_(standard.c.table_id == r.table_id,
                                            standard.c.standard_version_id == r.standard_version_id)))
        rows = self._fetch_rows(select(
            reference, *_MAPPING_COLUMNS, a.table_name, a.schema_name, a.source_key, f.field_name,
            registration.c.asset_id.label("bound"), manual_code_table.c.status_code,
            a.is_deleted.label("asset_deleted"), f.is_deleted.label("field_deleted"),
            m.is_deleted.label("mapping_deleted"), mapping_table.c.is_deleted.label("table_deleted"),
            upstream_system.c.is_deleted.label("system_deleted"), standard.c.edition, standard.c.status.label("edition_status"),
        ).select_from(source).order_by(keys.c.reference_id))
        return {"items": [self._item(row) for row in rows[:size]], "hasMore": len(rows) > size}

    @staticmethod
    def _item(row):
        original = json.loads(row["mapping_snapshot"])
        mapping_live = all(row[k] == "N" for k in ("mapping_deleted", "table_deleted", "system_deleted"))
        asset_live = row["asset_deleted"] == "N"
        field_live = row["field_id"] is None or row["field_deleted"] == "N"
        status = row["status"]
        if status == "ACTIVE":
            if row["bound"] != row["asset_id"] or row["status_code"] != "enabled" or not (asset_live and field_live):
                status = "UNAVAILABLE"
            elif not mapping_live or original != _snapshot(row):
                status = "REVIEW"
        return {
            "id": row["reference_id"], "fieldPk": row["field_pk"], "mapping": original,
            "mappingAvailable": mapping_live, "tableId": row["table_id"], "assetId": row["asset_id"],
            "assetName": row["table_name"], "sourceKey": row["source_key"], "schema": row["schema_name"],
            "assetAvailable": asset_live and field_live, "fieldId": row["field_id"], "fieldName": row["field_name"],
            "standardVersionId": row["standard_version_id"], "edition": row["edition"],
            "editionStatus": row["edition_status"], "status": status,
            "sourceRole": row["source_role"], "joinCondition": row["join_condition"], "processingNote": row["processing_note"],
        }

    @actor_aware
    def attach(self, field_pk, ident, body):
        values = dict(
            field_pk=field_pk, table_id=body.tableId, asset_id=body.assetId, field_id=body.fieldId,
            standard_version_id=body.standardVersionId, source_role=body.sourceRole,
            join_condition=body.joinCondition, processing_note=body.processingNote,
        )
        with database_transaction() as transaction:
            # The header is the same serialization point used by P3 unbind and edition retirement.
            self._execute([update(manual_code_table).where(manual_code_table.c.table_id == body.tableId)
                           .values(table_code=manual_code_table.c.table_code)])
            prior = self._fetch_rows(select(reference).where(reference.c.reference_id == ident))
            if prior:
                if (any(prior[0][k] != v for k, v in values.items())
                        or _revision(json.loads(prior[0]["mapping_snapshot"])) != body.mappingRevision):
                    raise GovernanceError(409, "REFERENCE_CONFLICT", "引用 ID 已用于其他内容")
                return ident
            item = self.detail(body.tableId)
            if (item["version"] != body.registrationVersion or item["assetId"] != body.assetId
                    or item["bindingState"] != "BOUND" or item["status"] != "enabled"):
                raise GovernanceError(409, "REGISTRATION_CHANGED", "登记已变化，请重新核对资产")
            if body.fieldId is not None and not self._fetch_rows(select(asset_field.c.field_id).where(
                asset_field.c.asset_id == body.assetId, asset_field.c.field_id == body.fieldId,
                asset_field.c.is_deleted == "N",
            )):
                raise GovernanceError(422, "INVALID_FIELD", "请选择该资产的在用字段")
            if body.standardVersionId is not None and not self._fetch_rows(select(standard.c.standard_version_id).where(
                standard.c.table_id == body.tableId, standard.c.standard_version_id == body.standardVersionId,
                standard.c.status == "active",
            )):
                raise GovernanceError(422, "INVALID_EDITION", "请选择该登记的在用标准版次")
            snapshot = self.mapping(field_pk)
            if _revision(snapshot) != body.mappingRevision:
                raise GovernanceError(409, "MAPPING_CHANGED", "字段映射已变化，请刷新后核对")
            duplicate = self._fetch_rows(select(reference.c.reference_id).where(
                *(reference.c[k] == v for k, v in values.items() if k not in ("join_condition", "processing_note")),
                reference.c.status == "ACTIVE",
            ).limit(1))
            if duplicate:
                raise GovernanceError(409, "REFERENCE_EXISTS", "同一字段、角色和版次已有引用，请先撤销原登记")
            with operation_log_service.audit(module_name="字段映射", operation_type=OPERATION_TYPE_CREATE,
                    operation_desc="登记辅助引用", transaction=transaction) as audit:
                self._execute([insert(reference).values(**values, reference_id=ident, status="ACTIVE",
                                                        mapping_snapshot=json.dumps(snapshot, ensure_ascii=False))])
                audit.operation_object = ident
                audit.after = {"fieldPk": field_pk, "tableId": body.tableId, "assetId": body.assetId}
        return ident

    @actor_aware
    def revoke(self, field_pk, ident):
        where = (reference.c.field_pk == field_pk, reference.c.reference_id == ident)
        with database_transaction() as transaction:
            self._execute([update(reference).where(*where).values(status=reference.c.status)])
            rows = self._fetch_rows(select(reference.c.status).where(*where))
            if not rows:
                raise GovernanceError(404, "REFERENCE_NOT_FOUND", "找不到引用")
            if rows[0]["status"] == "ACTIVE":
                with operation_log_service.audit(module_name="字段映射", operation_type=OPERATION_TYPE_UPDATE,
                        operation_desc="撤销辅助引用", transaction=transaction) as audit:
                    self._execute([update(reference).where(*where).values(status="REVOKED")])
                    audit.operation_object = ident

    def lineage(self, table_id):
        with database_read_snapshot():
            item = self.detail(table_id)
            if item["bindingState"] != "BOUND":
                return {"items": []}
            reader = ImpactReader(self._db)
            active = reader.active_snapshot()
            if not active:
                return {"items": []}
            asset = item["identity"]
            if asset["sourceKey"] != active["source_key"]:
                return {"items": []}
            # Names only bound the candidate scan. table_bindings verifies explicit identity and scope.
            n = lineage_node.c
            rows = self._fetch_rows(select(lineage_node).where(
                n.snapshot_id == active["snapshot_id"], n.kind_code == "table",
                n.node_name.in_([asset["tableName"], f'{asset["schema"]}.{asset["tableName"]}']),
            ).limit(101))
            if len(rows) > 100:
                return {"items": [], "hasMore": True}
            nodes = [_database_node(row) for row in rows]
            bindings = reader.table_bindings(nodes, active["source_key"])
            scopes = {n["id"]: _scope(n["attributes"]) for n in nodes
                      if bindings.get(n["id"], {}).get("asset_id") == asset["assetId"]}
            facts = reader.adjacent(active["snapshot_id"], list(scopes), "downstream", 101, view="impact")
            items = []
            for fact in facts[:100]:
                root = fact["edge_source_node_id"]
                scope = scopes[root]
                target = _database_node(fact, joined=True)
                program = _decode_json(fact["program_attributes_json"], {})
                if all(scope) and _scope(target["attributes"]) == scope and _scope(program) == scope:
                    items.append({"rootId": root, "snapshotId": active["snapshot_id"], "factId": fact["edge_edge_id"],
                                  "programId": fact["program_id"], "program": fact["program_name"], "target": target["name"]})
            return {"items": items, "hasMore": len(facts) > 100}

    @database_read_snapshot()
    def forward(self, field_pk, page, size):
        snapshot = self.mapping(field_pk)
        return {**self.items(reference.c.field_pk == field_pk, page=page, size=size),
                "mapping": snapshot, "mappingRevision": _revision(snapshot)}
