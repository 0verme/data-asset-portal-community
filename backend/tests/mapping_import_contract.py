"""Mapping import SQL budgets on real SQLite, PostgreSQL and MySQL connections."""

from contextlib import contextmanager
from secrets import randbits
from unittest.mock import patch

from sqlalchemy import select

from backend.app.db.facade import database_transaction
from backend.app.db.tables import data_source, mapping_field, mapping_table, upstream_system
from backend.app.services.field_mapping_service import FieldMappingService
from backend.app.services.upstream_service import UpstreamService, UpstreamSystemReferencedError
from backend.tests.test_system_list_pagination_integration import _RecordingCursor


class _Rollback(Exception):
    pass


def _item(name, size=1, **options):
    return dict(
        sourceTable=name, targetTable="dst", loadMode="full",
        fields=[
            dict(sourceField=f"col{i}", targetField=f"out{i}", fieldOrder=i + 1)
            for i in range(size)
        ],
        **options,
    )


class MappingImportContract:
    @contextmanager
    def _import_fixture(self):
        service = FieldMappingService()
        owner = 2**54 + randbits(51) * 256
        with self.assertRaises(_Rollback), database_transaction() as tx:
            # Keep all rows including the required audit in the test transaction.
            # Dedicated SQLite tests separately exercise item commits and rollbacks.
            service._db.execute(data_source.insert().values(
                source_id=owner, source_code=self.prefix, source_name=self.prefix, source_type="demo",
            ))
            service._db.insert_rows(upstream_system, [
                self._import_owner(owner, 0, "enabled")
            ])
            with patch(
                "backend.app.services.field_mapping_service.database_transaction",
                lambda: database_transaction(existing=tx),
            ):
                yield service, owner
            raise _Rollback()

    def _import_owner(self, owner, offset, status):
        return dict(
            system_pk=owner + offset, data_source_id=owner, system_id=self.prefix + str(offset),
            system_abbr=self.prefix + str(offset), system_name=self.prefix + str(offset), db_type="demo",
            host_name="fixture.invalid", status_code=status, is_deleted="N",
        )

    @contextmanager
    def _import_reads(self, service):
        read = service._db.fetch_rows
        observed = {}

        def record(statement):
            rows = read(statement)
            table = statement.get_final_froms()[0].name
            observed.setdefault(table, []).append((len(rows), set(statement.selected_columns.keys())))
            return rows

        self.executed_sql.clear()
        with patch.object(service._db, "fetch_rows", side_effect=record):
            yield observed

    def test_mapping_import_bounds_namesakes_and_excludes_only_the_requested_key(self):
        with self._import_fixture() as (service, owner):
            # The same upstream/table pair may legally have many destinations.
            for start, end in ((0, 3), (3, 57)):
                service._db.insert_rows(mapping_table, [
                    dict(
                        table_pk=owner + i, upstream_system_id=owner, source_table_name="ORDERS",
                        target_table_name=f"dst{i}", target_layer_code="DWF", load_mode="full",
                        table_desc="w" * 1400,
                    ) for i in range(start, end)
                ])
                for pk in (None, owner + 1):
                    item = _item("orders", sourceSystemId=owner, tablePk=pk)
                    item["targetTable"] = "dst1"
                    with self._import_reads(service) as reads:
                        result = service.import_mappings(dict(dryRun=True, items=[item]))["items"][0]
                    self.assertEqual(owner + 1, result["identity"]["tablePk"])
                    headers = reads[mapping_table.name]
                    self.assertEqual([1] if pk is None else [1, 0], [n for n, _ in headers])
                    self.assertEqual(1, sum("table_desc" in cols for _, cols in headers))
                    self.assertNotIn("created_at", reads[mapping_field.name][0][1])
                    self.assertLessEqual(len(self.executed_sql), 5)

            # Exclude the current row only after merging the stored layer/mode.
            service._db.execute(mapping_table.update().where(
                mapping_table.c.table_pk == owner + 2
            ).values(is_deleted="Y"))
            item["targetTable"] = "dst2"
            del item["loadMode"]
            result = service.import_mappings(dict(items=[item]))["items"][0]
            self.assertEqual("DUPLICATE_MAPPING_IDENTITY", result["error"]["code"])
            self.assertIn(str([owner + 2]), result["error"]["message"])

    def test_mapping_import_counts_only_eligible_owners_before_limiting(self):
        with self._import_fixture() as (service, owner):
            db = service._db
            db.execute(upstream_system.update().where(upstream_system.c.system_pk == owner).values(
                status_code="disabled"
            ))
            db.insert_rows(upstream_system, [
                self._import_owner(owner, i, "YÉS" if i % 2 else "OFF") for i in range(1, 42)
            ])
            db.insert_rows(upstream_system, [self._import_owner(owner, 42, "　yEſ\t")])
            item = _item("table", dataSourceId=owner)
            for n in (1, 2):
                with self._import_reads(service) as reads:
                    result = service.import_mappings(dict(dryRun=True, items=[item]))["items"][0]
                self.assertEqual([(n, {"system_pk", "data_source_id", "is_deleted", "status_code"})],
                                 reads[upstream_system.name])
                if n == 1:
                    self.assertEqual(owner + 42, result["identity"]["sourceSystemId"])
                    db.insert_rows(upstream_system, [
                        self._import_owner(owner, i, " Actıve ") for i in range(43, 56)
                    ])
                else:
                    self.assertEqual("UPSTREAM_SYSTEM_AMBIGUOUS", result["error"]["code"])

    def test_mapping_import_batches_changed_fields_and_preserves_audit(self):
        with self._import_fixture() as (service, owner):
            batches = []
            real = _RecordingCursor.executemany

            def record(cursor, sql, params):
                if mapping_field.name in sql:
                    batches.append(len(params))
                return real(cursor, sql, params)

            for size in (2, 101):
                item = _item(f"src{size}", size, sourceSystemId=owner)
                for action in ("created", "updated", "unchanged"):
                    batches.clear()
                    if action == "updated":
                        for field in item["fields"]:
                            field["sourceComment"] = "changed"
                    self.executed_sql.clear()
                    audit = service._operation_logs.record_required_audit
                    with patch.object(_RecordingCursor, "executemany", record), patch.object(
                        service._operation_logs, "record_required_audit", wraps=audit
                    ) as log:
                        result = service.import_mappings(dict(items=[item]))["items"][0]
                    self.assertEqual(action, result["action"])
                    self.assertEqual([] if action == "unchanged" else ([2] if size == 2 else [100, 1]), batches)
                    self.assertEqual(int(action != "unchanged"), log.call_count)
                    if action == "updated":
                        self.assertEqual(size, len(log.call_args.kwargs["before"]["fields"]))
                    self.assertFalse(any(
                        mapping_field.name in sql and sql.lstrip().upper().startswith(("INSERT", "UPDATE"))
                        for sql, _, _ in self.executed_sql
                    ))
                    # A per-field lookup is also a regression, even with batched writes.
                    self.assertLessEqual(sum(mapping_field.name in sql for sql, _, _ in self.executed_sql), 2)
                    item["tablePk"] = result["identity"]["tablePk"]
                rows = service._db.fetch_rows(select(
                    mapping_field.c.field_pk, mapping_field.c.field_order, mapping_field.c.source_field_comment,
                    mapping_field.c.created_at, mapping_field.c.updated_at,
                ).where(mapping_field.c.table_pk == item["tablePk"]).order_by(mapping_field.c.field_pk))
                self.assertEqual(list(range(1, size + 1)), [row["field_order"] for row in rows])
                self.assertTrue(all(row["created_at"] and row["updated_at"] and
                                    row["source_field_comment"] == "changed" for row in rows))

    def test_mapping_import_lock_order_for_both_aliases_and_owner_deletion(self):
        with self._import_fixture() as (service, owner):
            db = service._db
            for option in ({"dataSourceId": owner}, {"sourceSystemId": owner},
                           {"dataSourceId": owner, "sourceSystemId": owner}):
                item = _item("ordered", **option)
                with patch.object(db, "for_update", wraps=db.for_update) as reserve:
                    self.executed_sql.clear()
                    service.import_mappings(dict(dryRun=True, items=[item]))
                    reserve.assert_not_called()
                    self.executed_sql.clear()
                    reply = service.import_mappings(dict(items=[item]))["items"][0]
                self.assertIn(reply["action"], ("created", "unchanged"))
                self.assertEqual(
                    [upstream_system.name, data_source.name],
                    [c.args[0].get_final_froms()[0].name for c in reserve.call_args_list],
                )
                if self.provider != "sqlite":
                    business = [s for s, _, _ in self.executed_sql if "p_" in s and " FROM " in " ".join(s.split())]
                    if self.provider == "mysql" and "sourceSystemId" not in option:
                        probe = business.pop(0)
                        self.assertIn(upstream_system.name, probe)
                        self.assertNotIn("FOR UPDATE", probe)
                        self.assertIn("system_pk =", business[0])
                    if "sourceSystemId" not in option:
                        self.assertIn(upstream_system.name, business[2])
                        self.assertNotIn("FOR UPDATE", business[2])
                    self.assertIn(upstream_system.name, business[0])
                    self.assertIn(data_source.name, business[1])
                    self.assertTrue(all("FOR UPDATE" in s for s in business[:2]))
            self._check_alias_revalidated_after_lock(service, owner)
            if self.provider == "mysql":
                self._check_alias_revalidated_after_probe(service, owner)
            upstream = UpstreamService()
            with patch.object(upstream._db, "for_update", wraps=upstream._db.for_update) as reserve:
                with self.assertRaises(UpstreamSystemReferencedError):
                    upstream._delete_system(self.prefix + "0")
                self.assertEqual(upstream_system.name, reserve.call_args.args[0].get_final_froms()[0].name)

    def _check_alias_revalidated_after_lock(self, service, owner):
        db = service._db
        db.insert_rows(upstream_system, [self._import_owner(owner, 2, "disabled")])
        source = data_source.update().where(data_source.c.source_id == owner)
        other = upstream_system.update().where(upstream_system.c.system_pk == owner + 2)
        db.execute(source.values(status_code="disabled"))
        load = service._load_import_data_source

        def activate_before_source_lock(*args, **kwargs):
            # Reproduce the state visible after waiting for an upstream
            # activation that also re-enabled its shared data source.
            db.execute(other.values(status_code="enabled"))
            db.execute(source.values(status_code="enabled"))
            load(*args, **kwargs)

        with patch.object(service, "_load_import_data_source", side_effect=activate_before_source_lock):
            reply = service.import_mappings(dict(items=[_item("activation", dataSourceId=owner)]))
        self.assertEqual("failed", reply["items"][0]["action"])
        self.assertEqual("UPSTREAM_SYSTEM_AMBIGUOUS", reply["items"][0]["error"]["code"])
        db.execute(other.values(status_code="disabled"))

    def _check_alias_revalidated_after_probe(self, service, owner):
        db = service._db
        hint = service._import_owner_hint
        db.insert_rows(upstream_system, [self._import_owner(owner, 1, "disabled")])

        def change_after_probe(item):
            pk = hint(item)
            db.execute(upstream_system.update().where(
                upstream_system.c.system_pk == owner + 1
            ).values(status_code="enabled"))
            return pk

        with patch.object(service, "_import_owner_hint", side_effect=change_after_probe):
            reply = service.import_mappings(dict(items=[_item("conflict", dataSourceId=owner)]))
        self.assertEqual("UPSTREAM_SYSTEM_AMBIGUOUS", reply["items"][0]["error"]["code"])

        # Simulate an alias that moved to another valid owner before locking.
        def move_after_probe(item):
            pk = hint(item)
            db.execute(upstream_system.update().where(
                upstream_system.c.system_pk == owner
            ).values(status_code="disabled"))
            return pk

        with patch.object(service, "_import_owner_hint", side_effect=move_after_probe):
            reply = service.import_mappings(dict(items=[_item("moved", dataSourceId=owner)]))
        self.assertEqual("UPSTREAM_SYSTEM_NOT_AVAILABLE", reply["items"][0]["error"]["code"])

    def test_mapping_import_unicode_identity_uses_exact_spelling_and_all_conflict_ids(self):
        with self._import_fixture() as (service, owner):
            db = service._db
            row = dict(
                upstream_system_id=owner, source_table_name="　Straße𐐀\t", target_table_name="café ",
                target_layer_code=" ", load_mode="\t",
            )
            db.insert_rows(mapping_table, [dict(row, table_pk=owner)])
            item = _item("STRASSE𐐨", sourceSystemId=owner)
            item.update(loadMode=None, targetTable="CAFÉ")
            result = service.import_mappings(dict(items=[item], dryRun=True))["items"][0]
            self.assertEqual(owner, result["identity"].get("tablePk"))
            self.assertEqual("DWF", result["identity"]["targetLayer"])
            result = service.import_mappings(dict(items=[item]))["items"][0]
            self.assertEqual("updated", result["action"])
            self.assertEqual("DWF", result["identity"]["targetLayer"])
            stored = db.fetch_rows(select(mapping_table.c.target_layer_code).where(
                mapping_table.c.table_pk == owner
            ))
            self.assertEqual("DWF", stored[0]["target_layer_code"])
            for replay in (item, dict(item, targetLayer="DWF")):
                result = service.import_mappings(dict(items=[replay]))["items"][0]
                self.assertEqual("unchanged", result["action"])
            other = dict(item, targetTable="CAFE")
            result = service.import_mappings(dict(items=[other], dryRun=True))["items"][0]
            self.assertEqual("created", result["action"])
            wrong = dict(item, sourceTable="STRASSÉ𐐨", tablePk=owner)
            result = service.import_mappings(dict(items=[wrong]))["items"][0]
            self.assertEqual("TABLE_MAPPING_NOT_FOUND", result["error"]["code"])
            db.insert_rows(mapping_table, [
                dict(row, table_pk=owner + i, is_deleted="Y") for i in (3, 1, 2)
            ])
            result = service.import_mappings(dict(items=[item]))["items"][0]
            self.assertEqual("DUPLICATE_MAPPING_IDENTITY", result["error"]["code"])
            self.assertIn(str(list(range(owner, owner + 4))), result["error"]["message"])

            # Uppercasing dotless i changes its casefold identity. Keep the
            # two existing layers distinct, including updates by primary key.
            db.insert_rows(mapping_table, [
                dict(row, table_pk=owner + i, target_layer_code=layer)
                for i, layer in ((4, "ı"), (5, "I"))
            ])
            for explicit in (dict(item, targetLayer="ı"), dict(item, tablePk=owner + 4)):
                result = service.import_mappings(dict(items=[explicit]))["items"][0]
                self.assertEqual(owner + 4, result["identity"].get("tablePk"))
                self.assertEqual("ı", result["identity"]["targetLayer"])
            regular = dict(item, targetLayer="i")
            result = service.import_mappings(dict(items=[regular]))["items"][0]
            self.assertEqual(owner + 5, result["identity"].get("tablePk"))
            self.assertEqual("I", result["identity"]["targetLayer"])

            expanded = dict(item, targetLayer="ß" * 32, loadMode="ß" * 32)
            for expected in ("created", "unchanged"):
                result = service.import_mappings(dict(items=[expanded]))["items"][0]
                self.assertEqual(expected, result["action"])
                self.assertEqual("ß" * 32, result["identity"]["targetLayer"])
                self.assertEqual("ß" * 32, result["identity"]["loadMode"])
