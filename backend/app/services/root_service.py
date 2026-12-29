# Copyright 2025 Jearhe
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import json
import os
import re
from copy import deepcopy
from uuid import uuid4

from sqlalchemy import and_, case, func, insert, or_, select, update

from ..application import AuditActorMixin, actor_aware
from ..db.service import CoreAccess
from ..db.tables import root_category, root_change_log, root_item
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from ..utils.pagination import resolve_paging
from .write_conflicts import ConcurrentWriteError, key_write, resolve_write_conflicts
from .operation_log_service import (
    OPERATION_TYPE_CREATE,
    OPERATION_TYPE_DELETE,
    OPERATION_TYPE_IMPORT,
    OPERATION_TYPE_UPDATE,
    operation_log_service,
)


ROOT_ABBR_RE = re.compile(r"^[a-z0-9]+$")


class RootNotFoundError(Exception):
    def __init__(self, abbr):
        self.abbr = abbr
        super().__init__(f"Root not found: {abbr}")

    def to_dict(self):
        return {"code": "ROOT_NOT_FOUND", "message": f"Root not found: {self.abbr}"}


class RootAlreadyExistsError(Exception):
    def __init__(self, abbr):
        self.abbr = abbr
        message = f"Root already exists: {abbr}" if abbr else "A root abbreviation is already in use."
        super().__init__(message)

    @classmethod
    def in_batch(cls, stored, requested):
        # A collation-only match may contain a hidden historical spelling.
        # Only echo a submitted key when we can identify it unambiguously.
        if stored in requested:
            return cls(stored)
        return cls(requested[0] if len(requested) == 1 else None)

    def to_dict(self):
        return {"code": "ROOT_ALREADY_EXISTS", "message": str(self)}


class RootValidationError(Exception):
    def __init__(self, details):
        self.details = details
        super().__init__("Root validation failed")

    def to_dict(self):
        return {"code": "ROOT_VALIDATION_FAILED", "message": "Root validation failed", "details": self.details}


class RootDataSourceError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)

    def to_dict(self):
        return {"code": "ROOT_DATA_SOURCE_ERROR", "message": self.message}


class RootService(AuditActorMixin):
    def __init__(self):
        self._db_profile = os.getenv("ASSET_DB_PROFILE", "").strip()
        self._db = CoreAccess(
            profile_getter=lambda: self._db_profile,
            error_factory=RootDataSourceError,
        )

    def _fetch_rows(self, statement):
        return self._db.fetch_rows(statement)

    def _execute(self, statements):
        return self._db.execute_statements(statements)

    def _next_id(self, table, column):
        return self._db.next_pk(table, column)

    @staticmethod
    def _row_int(rows, key):
        try:
            return int(rows[0][key])
        except (IndexError, KeyError, TypeError, ValueError) as error:
            raise RootDataSourceError("数据库查询失败") from error

    @staticmethod
    def _columns():
        return (
            root_item.c.root_id,
            root_item.c.root_abbr,
            root_item.c.root_en_name,
            root_item.c.root_cn_name,
            root_item.c.category_name,
            root_item.c.root_desc,
            root_item.c.root_example,
        )

    @staticmethod
    def _row_to_item(row):
        return {
            "abbr": row["root_abbr"],
            "en": row.get("root_en_name") or "",
            "cn": row["root_cn_name"],
            "cat": row["category_name"],
            "desc": row.get("root_desc") or "",
            "example": row.get("root_example") or "",
        }

    @staticmethod
    def _build_item_filters(keyword=None, cat=None):
        clauses = [root_item.c.is_deleted == "N"]
        if cat:
            clauses.append(root_item.c.category_name == str(cat).strip())
        if keyword:
            escaped = escape_like_keyword(str(keyword).strip().lower())
            pattern = f"%{escaped}%"
            searchable = (
                root_item.c.root_abbr,
                root_item.c.root_en_name,
                root_item.c.root_cn_name,
                root_item.c.root_desc,
                root_item.c.root_example,
            )
            clauses.append(
                or_(
                    *(
                        func.lower(func.coalesce(column, "")).like(
                            pattern, escape=LIKE_ESCAPE_CHAR
                        )
                        for column in searchable
                    )
                )
            )
        return clauses

    def _normalize_payload(self, payload):
        details = []
        if not isinstance(payload, dict):
            raise RootValidationError([{"field": "body", "message": "Request body must be a JSON object"}])

        abbr = str(payload.get("abbr") or "").strip()
        en = str(payload.get("en") or "").strip()
        cn = str(payload.get("cn") or "").strip()
        cat = str(payload.get("cat") or "").strip()
        desc = str(payload.get("desc") or "").strip()
        example = str(payload.get("example") or "").strip()

        if not abbr:
            details.append({"field": "abbr", "message": "abbr is required"})
        elif not ROOT_ABBR_RE.fullmatch(abbr):
            details.append({"field": "abbr", "message": "abbr must contain only lowercase letters and numbers; underscore is not allowed"})
        elif len(abbr) > 64:
            details.append({"field": "abbr", "message": "abbr cannot exceed 64 characters"})
        if len(en) > 256:
            details.append({"field": "en", "message": "英文全称不能超过 256 个字符"})
        if not cn:
            details.append({"field": "cn", "message": "cn is required"})
        elif len(cn) > 256:
            details.append({"field": "cn", "message": "中文含义不能超过 256 个字符"})
        if not cat:
            details.append({"field": "cat", "message": "cat is required"})
        elif len(cat) > 64:
            details.append({"field": "cat", "message": "分类不能超过 64 个字符"})
        if len(desc) > 2000:
            details.append({"field": "desc", "message": "用途说明不能超过 2000 个字符"})
        if len(example) > 2000:
            details.append({"field": "example", "message": "示例字段名不能超过 2000 个字符"})

        if details:
            raise RootValidationError(details)

        return {
            "abbr": abbr,
            "en": en,
            "cn": cn,
            "cat": cat,
            "desc": desc,
            "example": example,
        }

    def _normalize_items(self, items):
        if not isinstance(items, list) or not items:
            raise RootValidationError([{"field": "items", "message": "items must contain at least one record"}])
        return [self._normalize_payload(item) for item in items]

    def _db_categories(self):
        item_counts = (
            select(
                root_item.c.category_name,
                func.count(root_item.c.root_id).label("item_count"),
            )
            .where(root_item.c.is_deleted == "N")
            .group_by(root_item.c.category_name)
            .subquery()
        )
        statement = (
            select(
                root_category.c.category_name,
                func.coalesce(item_counts.c.item_count, 0).label("item_count"),
            )
            .outerjoin(item_counts, root_category.c.category_name == item_counts.c.category_name)
            .where(root_category.c.is_deleted == "N")
            .order_by(root_category.c.display_order, root_category.c.category_name)
        )
        return [
            {"name": row["category_name"], "count": int(row["item_count"] or 0)}
            for row in self._fetch_rows(statement)
        ]

    def _db_items(self, keyword=None, cat=None):
        statement = (
            select(*self._columns())
            .where(*self._build_item_filters(keyword=keyword, cat=cat))
            .order_by(root_item.c.root_abbr)
        )
        return [self._row_to_item(row) for row in self._fetch_rows(statement)]

    def get_roots(self, keyword=None, cat=None):
        return self._db_items(keyword=keyword, cat=cat)

    def get_roots_page(self, keyword=None, cat=None, page=None, page_size=None):
        page, page_size = resolve_paging(page, page_size)
        clauses = self._build_item_filters(keyword=keyword, cat=cat)
        count_rows = self._fetch_rows(
            select(func.count().label("total")).select_from(root_item).where(*clauses)
        )
        total = int(count_rows[0].get("total") or 0) if count_rows else 0
        last_page = max(1, (total + page_size - 1) // page_size)
        page = min(page, last_page)
        statement = (
            select(*self._columns())
            .where(*clauses)
            .order_by(root_item.c.root_abbr)
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        items = [self._row_to_item(row) for row in self._fetch_rows(statement)]
        global_total = total
        if keyword or cat:
            total_rows = self._fetch_rows(
                select(func.count().label("total"))
                .select_from(root_item)
                .where(root_item.c.is_deleted == "N")
            )
            global_total = int(total_rows[0].get("total") or 0) if total_rows else 0
        return {
            "items": items,
            "total": total,
            "page": page,
            "pageSize": page_size,
            "stats": {"total": global_total},
        }

    def lookup_roots(self, abbreviations):
        if not abbreviations or len(abbreviations) > 100 or any(
            not isinstance(value, str) or len(value) > 64 or not ROOT_ABBR_RE.fullmatch(value)
            for value in abbreviations
        ):
            raise RootValidationError([{
                "field": "abbr", "message": "Supply 1 to 100 root abbreviations of 1 to 64 lowercase letters or digits"
            }])
        requested = set(abbreviations)
        rows = self._fetch_rows(
            select(*self._columns())
            .where(root_item.c.root_abbr.in_(requested), root_item.c.is_deleted == "N")
            .order_by(root_item.c.root_abbr)
        )
        # A legacy spelling can compare equal under a case-insensitive collation.
        # Never use its contents to fill omitted fields for another abbreviation.
        return [self._row_to_item(row) for row in rows if row["root_abbr"] in requested]

    def get_root_abbreviations(self):
        rows = self._fetch_rows(
            select(root_item.c.root_abbr)
            .where(root_item.c.is_deleted == "N")
            .order_by(root_item.c.root_abbr)
        )
        return [str(row["root_abbr"]) for row in rows]

    def get_root_categories(self):
        return self._db_categories()

    def get_root_detail(self, abbr):
        statement = select(*self._columns()).where(
            and_(root_item.c.root_abbr == abbr, root_item.c.is_deleted == "N")
        )
        rows = self._fetch_rows(statement)
        if not rows:
            raise RootNotFoundError(abbr)
        return deepcopy(self._row_to_item(rows[0]))

    @staticmethod
    def _batches(rows):
        # Keep IN lists below SQLite and JDBC bind limits, even on older installations.
        for start in range(0, len(rows), 400):
            yield rows[start:start + 400]

    def _ensure_available(self, abbr, *, exclude=None):
        # The UNIQUE key covers deleted rows too. Use the column's own collation.
        statement = select(root_item.c.root_id).where(root_item.c.root_abbr == abbr)
        if exclude is not None:
            statement = statement.where(root_item.c.root_id != exclude)
        if self._fetch_rows(statement):
            raise RootAlreadyExistsError(abbr)

    def _lock_root(self, abbr):
        statement = select(*self._columns()).where(
            root_item.c.root_abbr == abbr, root_item.c.is_deleted == "N",
        )
        rows = self._fetch_rows(self._db.for_update(statement))
        if not rows:
            raise RootNotFoundError(abbr)
        return self._row_int(rows, "root_id"), self._row_to_item(rows[0])

    def _item_values(self, item, root_id, *, new=False):
        values = dict(
            root_id=root_id,
            root_abbr=item["abbr"],
            root_en_name=item["en"],
            root_cn_name=item["cn"],
            category_name=item["cat"],
            root_desc=item["desc"],
            root_example=item["example"],
            updated_by=self._default_operator,
        )
        if new:
            values.update(created_by=self._default_operator, is_deleted="N")
        return values

    def _change_values(self, *, change_id, root_id, root_abbr, change_type, before=None, after=None):
        return dict(
            change_id=change_id,
            root_id=root_id,
            root_abbr=root_abbr,
            change_type=change_type,
            change_summary={
                "CREATE_ROOT": "create root",
                "UPDATE_ROOT": "update root",
                "DELETE_ROOT": "delete root",
            }[change_type],
            before_json=json.dumps(before, ensure_ascii=False) if before is not None else None,
            after_json=json.dumps(after, ensure_ascii=False) if after is not None else None,
            operator_name=self._default_operator,
        )

    @actor_aware
    def create_root(self, payload):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="词根管理",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=str((payload or {}).get("abbr") or "") if isinstance(payload, dict) else "",
            operation_desc="新增词根",
        ) as audit:
            item = self._create_root(payload)
            audit.operation_object = item["abbr"]
            audit.after = item
            return item

    def _create_root(self, payload):
        item = self._normalize_payload(payload)
        self._ensure_available(item["abbr"])
        root_id = self._next_id(root_item, root_item.c.root_id)
        change = self._change_values(
            change_id=self._next_id(root_change_log, root_change_log.c.change_id),
            root_id=root_id, root_abbr=item["abbr"], change_type="CREATE_ROOT", after=item,
        )
        with key_write(lambda: self._ensure_available(item["abbr"])):
            self._execute([
                insert(root_item).values(self._item_values(item, root_id, new=True)),
                insert(root_change_log).values(change),
            ])
        return item

    @actor_aware
    def update_root(self, abbr, payload):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="词根管理",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=abbr,
            operation_desc="编辑词根",
        ) as audit:
            current, item = self._update_root(abbr, payload)
            audit.operation_object = item["abbr"]
            audit.before = current
            audit.after = item
            return item

    def _update_root(self, abbr, payload):
        item = self._normalize_payload(payload)
        root_id, current = self._lock_root(abbr)
        renamed = item["abbr"] != current["abbr"]

        def check_name():
            if renamed:
                self._ensure_available(item["abbr"], exclude=root_id)

        check_name()
        change = self._change_values(
            change_id=self._next_id(root_change_log, root_change_log.c.change_id),
            root_id=root_id, root_abbr=item["abbr"], change_type="UPDATE_ROOT", before=current, after=item,
        )
        values = self._item_values(item, root_id)
        del values["root_id"]
        with key_write(check_name):
            self._execute([
                update(root_item).where(root_item.c.root_id == root_id)
                .values(**values, updated_at=func.current_timestamp()),
                insert(root_change_log).values(change),
            ])
        return current, item

    @actor_aware
    def delete_root(self, abbr):
        with resolve_write_conflicts(), operation_log_service.audit(
            module_name="词根管理",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=abbr,
            operation_desc="删除词根",
        ) as audit:
            audit.before = self._delete_root(abbr)

    def _delete_root(self, abbr):
        root_id, current = self._lock_root(abbr)
        change = self._change_values(
            change_id=self._next_id(root_change_log, root_change_log.c.change_id),
            root_id=root_id, root_abbr=abbr, change_type="DELETE_ROOT", before=current,
        )
        with key_write():
            self._execute([
                update(root_item).where(root_item.c.root_id == root_id).values(
                    is_deleted="Y", updated_by=self._default_operator, updated_at=func.current_timestamp(),
                ),
                insert(root_change_log).values(change),
            ])
        return current

    def _import_targets(self, items):
        # Discover the input keys first. Lock only existing PKs in a stable order,
        # avoiding gap locks on missing codes. Never turn a lost INSERT into an UPDATE.
        codes = list(dict.fromkeys(item["abbr"] for item in items))
        targets = {}
        for batch in self._batches(codes):
            rows = self._fetch_rows(select(
                root_item.c.root_id, root_item.c.root_abbr,
                case((root_item.c.is_deleted == "N", 1), else_=0).label("active_flag"),
            ).where(root_item.c.root_abbr.in_(batch)))
            requested = set(batch)
            for row in rows:
                # A historical spelling matched only by the database collation
                # still occupies the key but cannot be silently overwritten.
                code = row["root_abbr"]
                if int(row["active_flag"]) != 1 or code not in requested:
                    raise RootAlreadyExistsError.in_batch(code, batch)
                # Across multiple reads the same ID may have moved to a later
                # batch. Retain the first observation instead of losing its key.
                if targets.setdefault(row["root_id"], code) != code:
                    raise ConcurrentWriteError()

        current = {}
        for batch in self._batches(sorted(targets)):
            statement = select(*self._columns()).where(
                root_item.c.root_id.in_(batch), root_item.c.is_deleted == "N",
            ).order_by(root_item.c.root_id)
            rows = self._fetch_rows(self._db.for_update(statement))
            if len(rows) != len(batch):
                raise ConcurrentWriteError()
            for row in rows:
                if targets[row["root_id"]] != row["root_abbr"]:
                    raise ConcurrentWriteError()
                current[row["root_abbr"]] = (row["root_id"], self._row_to_item(row))
        return current

    def _import_roots(self, items):
        current = self._import_targets(items)
        new_codes = set()
        for item in items:
            code = item["abbr"]
            if code in new_codes:
                raise RootAlreadyExistsError(code)
            if code not in current:
                new_codes.add(code)

        start = self._next_id(root_item, root_item.c.root_id) if new_codes else None
        change_id = self._next_id(root_change_log, root_change_log.c.change_id)
        creates, updates, changes = [], [], []
        for offset, item in enumerate(items):
            code = item["abbr"]
            if code in new_codes:
                root_id, before = start + len(creates), None
                creates.append(self._item_values(item, root_id, new=True))
            else:
                root_id, before = current[code]
                updates.append(self._item_values(item, root_id))
                # Repeated edits to a pre-existing code chain in input order.
                current[code] = (root_id, item)
            changes.append(self._change_values(
                change_id=change_id + offset, root_id=root_id, root_abbr=code,
                change_type="CREATE_ROOT" if before is None else "UPDATE_ROOT", before=before, after=item,
            ))

        def recheck_new_codes():
            for batch in self._batches(sorted(new_codes)):
                occupied = self._fetch_rows(
                    select(root_item.c.root_abbr).where(root_item.c.root_abbr.in_(batch)).limit(1)
                )
                if occupied:
                    raise RootAlreadyExistsError.in_batch(occupied[0]["root_abbr"], batch)

        with key_write(recheck_new_codes):
            for batch in self._batches(creates):
                self._db.insert_rows(root_item, batch)
            for batch in self._batches(updates):
                self._db.update_rows(root_item, batch, timestamp=root_item.c.updated_at)
            for batch in self._batches(changes):
                self._db.insert_rows(root_change_log, batch)
        return len(creates), len(updates)

    @actor_aware
    def import_roots(self, payload, *, summary=False):
        items = self._normalize_items(payload.get("items") if isinstance(payload, dict) else None)
        batch_id = uuid4().hex
        with resolve_write_conflicts(), operation_log_service.batch_audit(
            batch_id=batch_id,
            resource_type="root",
            operation=OPERATION_TYPE_IMPORT,
            total_count=len(items),
            summary="root import",
        ) as audit:
            inserted, updated = self._import_roots(items)
            audit.success_count = inserted + updated
            audit.created_count = inserted
            audit.updated_count = updated
            result = {"inserted": inserted, "updated": updated}
            if not summary:
                result["items"] = self.get_roots()
            return result


root_service = RootService()
