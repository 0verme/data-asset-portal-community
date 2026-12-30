"""Live field and table pages and independent statistics on all pagination providers."""

import os
from contextlib import closing, contextmanager
from secrets import randbits
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, delete, event, literal, select
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import Exists, Subquery

from backend.app.db.core import _compile_for_jdbc
from backend.app.db.facade import database_transaction, get_engine
from backend.app.db.tables import data_source, mapping_field, mapping_table, upstream_system
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.field_mapping_service import FieldMappingService
from backend.app.services.upstream_service import UpstreamService


class MappingReadContract:
    def _mapping_fixture(self, *, negative=False):
        service = FieldMappingService()
        db = service._db
        # Keys are unique to this transaction, including in shared provider tests.
        base = 2**54 + randbits(53) * 256
        tables = [base + i for i in range(8)]
        source = base + 31
        system = -(base + 41) if negative else base + 41
        # Seed the physical BIGINT columns independently of the service's
        # inferred bind types, so a 32-bit read regression reaches the query.
        source_pk = literal(source, BigInteger())
        system_pk = literal(system, BigInteger())
        with database_transaction():
            db.execute(data_source.insert().values(
                source_id=source_pk, source_code=self.prefix, source_name=self.prefix + "catalog", source_type="demo",
            ))
            db.execute(upstream_system.insert().values(
                system_pk=system_pk, data_source_id=source_pk, system_id=self.prefix + "legacy-system",
                system_abbr=self.prefix, system_name=self.prefix + "system", db_type="mysql", host_name="fixture.invalid",
            ))
            for i, pk in enumerate(tables):
                db.execute(mapping_table.insert().values(
                    table_pk=pk, upstream_system_id=system_pk, data_source_id=source_pk if i else None,
                    source_table_name=self.prefix + "same", target_table_name="target",
                    load_mode=("full", "FULL", "full ", "incr", "incr_zip", "full_zip", "full", "full")[i],
                    is_deleted="Y" if i == 6 else "N",
                ))
            db.insert_rows(mapping_field, [
                dict(field_pk=base + i * 3 + j, table_pk=pk, field_order=j,
                     source_field_name=self.prefix + ("_%~hit" if j == 1 else "other"),
                     source_field_comment=" " if j == 1 else "present",
                     target_field_name="value" if j == 1 else "  ",
                     is_deleted="Y" if j == 2 or i == 7 else "N")
                for i, pk in enumerate(tables) for j in range(3)
            ])

        def cleanup():
            with database_transaction():
                db.execute(delete(mapping_field).where(mapping_field.c.table_pk.in_(tables)))
                db.execute(delete(mapping_table).where(mapping_table.c.table_pk.in_(tables)))
                db.execute(delete(upstream_system).where(upstream_system.c.system_pk == system_pk))
                db.execute(delete(data_source).where(data_source.c.source_id == source_pk))

        self.addCleanup(cleanup)
        return service, tables[:6], source, system

    @contextmanager
    def _mapping_query(self, service, row_limit, *, invalid_pk=False):
        reads = []
        fetch = service._db.fetch_rows

        def observe(statement):
            rows = fetch(statement)
            reads.append((statement, len(rows)))
            return rows

        self.executed_sql.clear()
        with patch.object(service._db, "fetch_rows", side_effect=observe):
            yield reads
        sql = [s for s, _, _ in self.executed_sql if s.lstrip().lower().startswith(("select", "with"))]
        self.assertEqual(1, len(sql), sql)
        self.assertEqual(1, len(reads))
        statement, rows = reads[0]
        self.assertLessEqual(rows, row_limit)
        if self.provider == "sqlite":
            jdbc, params, _ = _compile_for_jdbc(
                "offline", statement, config={"type": "gaussdb", "schema": "dap"},
            )
            if invalid_pk:
                self.assertIn("FROM dap.p_upstream_system", jdbc)
                self.assertIn("WHERE false", jdbc)
            else:
                self.assertIn("dap.p_field_mapping", jdbc)
            self.assertNotIn("POSTCOMPILE", jdbc)
            self.assertNotIn(self.prefix, jdbc)
            self.assertEqual(jdbc.count("?"), len(params))

    def test_mapping_navigation_one_option_per_upstream(self):
        service, tables, _, system = self._mapping_fixture()
        app = create_fastapi_app(identity_resolver=lambda _: None, field_mapping_service_instance=service)
        url = "/api/field-mappings/source-systems"
        params = {"view": "options", "pageSize": 1, "keyword": "SYSTEM " + self.prefix.lower()}
        with TestClient(app) as client:
            with self._mapping_query(service, 1) as reads:
                response = client.get(url, params=params)
                self.assertEqual(200, response.status_code, response.text)
            self.assertEqual({
                "items": [{"id": system, "sourceSystemId": system, "name": self.prefix + "system",
                           "systemCode": self.prefix}],
                "page": 1, "pageSize": 1, "total": 1,
            }, response.json())
            statement = reads[0][0]
            self.assertEqual(1, statement._limit_clause.value)
            self.assertFalse(any(node is data_source for node in visitors.iterate(statement)))
            self.assertFalse(len(statement._group_by_clauses))
            self.assertEqual(2, sum(isinstance(node, Exists) for node in visitors.iterate(statement)))

            with database_transaction():
                service._db.insert_rows(mapping_field, [
                    dict(field_pk=tables[0] + 100 + i, table_pk=tables[0], field_order=100 + i,
                         source_field_name=f"extra_{i}") for i in range(100)
                ])
            for query in (
                {"upstreamSystemId": self.prefix + "legacy-system"}, {"sourceSystemId": str(system)},
                {"source_system_id": str(system), "sourceSystemId": " "},
            ):
                with self._mapping_query(service, 1):
                    self.assertEqual(response.json(), client.get(url, params=dict(params, **query)).json())
            for page in (2, 2**63):
                with self._mapping_query(service, 1):
                    empty = client.get(url, params=dict(params, page=page)).json()
                self.assertEqual(dict(response.json(), page=page, items=[]), empty)

            with database_transaction():
                service._db.execute(mapping_table.update().where(
                    mapping_table.c.table_pk.in_(tables),
                ).values(is_deleted="Y"))
            with self._mapping_query(service, 0):
                deleted = client.get(url, params=params).json()
            self.assertEqual(dict(response.json(), items=[], total=0), deleted)

    def test_mapping_navigation_visible_keyword_second_page_and_soft_deletes(self):
        service, tables, _, system = self._mapping_fixture()
        with patch.object(self, "prefix", self.prefix + "B"):
            _, _, _, other = self._mapping_fixture()
        with database_transaction():
            for key, name in (
                (system, "A İSTANBUL ẞKÅΩǅ AΣ AΣB ΟΣ'Α ΟΣ. token=hidden1055"),
                (other, "B Second"),
            ):
                service._db.execute(upstream_system.update().where(
                    upstream_system.c.system_pk == literal(key, BigInteger()),
                ).values(system_name=name))

        app = create_fastapi_app(identity_resolver=lambda _: None, field_mapping_service_instance=service)
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}), TestClient(app) as client:
            def options(keyword=self.prefix, **params):
                response = client.get("/api/field-mappings/source-systems", params=dict(
                    view="options", pageSize=1, keyword=keyword, **params,
                ))
                self.assertEqual(200, response.status_code, response.text)
                self.assertNotIn("hidden1055", response.text)
                return response.json()

            with self._mapping_query(service, 1):
                second = options(page=2)
            self.assertEqual((2, 2, other), (second["total"], second["page"], second["items"][0]["id"]))
            for term, expected in (
                ("i\u0307st", 1), ("ßkåωǆ", 1), ("aς a", 1), ("aσb", 1), ("οσ'α", 1),
                ("ος.", 1), ("aσ a", 0), ("hidden1055", 0),
            ):
                with self.subTest(term=term), self._mapping_query(service, expected):
                    self.assertEqual(expected, options(term, sourceSystemId=system)["total"])

            with database_transaction():
                service._db.execute(mapping_field.update().where(mapping_field.c.table_pk.in_(tables)).values(
                    is_deleted="Y",
                ))
            with self._mapping_query(service, 1):
                first = options()
            self.assertEqual((1, other), (first["total"], first["items"][0]["id"]))
            with database_transaction():
                service._db.execute(upstream_system.update().where(
                    upstream_system.c.system_pk == literal(other, BigInteger()),
                ).values(is_deleted="Y"))
            with self._mapping_query(service, 0):
                self.assertEqual(0, options()["total"])

    def test_mapping_navigation_signed_key_and_legacy_identifier_are_distinct(self):
        service, _, _, system = self._mapping_fixture(negative=True)
        with patch.object(self, "prefix", self.prefix + "B"):
            _, _, _, other = self._mapping_fixture()
        with database_transaction():
            service._db.execute(upstream_system.update().where(
                upstream_system.c.system_pk == literal(other, BigInteger()),
            ).values(system_id=str(system)))

        app = create_fastapi_app(identity_resolver=lambda _: None, field_mapping_service_instance=service)
        with TestClient(app) as client:
            def get(endpoint, query):
                result = client.get("/api/field-mappings/" + endpoint, params=query)
                self.assertEqual(200, result.status_code, result.text)
                return result.json()

            with self._mapping_query(service, 2):
                choices = get("source-systems", dict(view="options", keyword=self.prefix))
                self.assertEqual({system, other}, {item["id"] for item in choices["items"]})
            for query, expected in (
                ({"sourceSystemPk": str(system)}, system),
                ({"sourceSystemId": str(system)}, other),
                ({"sourceSystemPk": str(other), "sourceSystemId": str(system)}, other),
                ({"sourceSystemPk": str(-(2**63) - 1)}, None),
                ({"sourceSystemPk": "invalid", "sourceSystemId": str(system)}, None),
            ):
                with self.subTest(query=query):
                    keys = set() if expected is None else {expected}
                    with self._mapping_query(service, len(keys), invalid_pk=expected is None):
                        exact = get("source-systems", dict(query, view="options"))
                    self.assertEqual(keys, {item["id"] for item in exact["items"]})
                    for endpoint in ("fields", "tables"):
                        items = get(endpoint, query)["items"]
                        self.assertEqual(keys, {item["sourceSystemId"] for item in items})
                    stats = get("stats", dict(query, includeReadiness=1))
                    self.assertNotIn("readiness", stats)
                    self.assertEqual(12 * len(keys), stats["data"]["fieldCount"])
                    for export in (service.iter_field_mapping_export_batches, service.iter_table_mapping_export_batches):
                        self.assertEqual(keys, {item["sourceSystemId"] for batch in export(query) for item in batch})

    def test_mapping_navigation_only_global_stats_include_readiness(self):
        service, tables, _, _ = self._mapping_fixture()
        app = create_fastapi_app(identity_resolver=lambda _: None, field_mapping_service_instance=service)
        url = "/api/field-mappings/stats"
        with TestClient(app) as client:
            with self._mapping_query(service, 1) as reads:
                response = client.get(url, params={"includeReadiness": 1}).json()
            self.assertFalse(any(node is data_source for node in visitors.iterate(reads[0][0])))
            self.assertIn("readiness", response)
            self.assertEqual(response["readiness"], client.get("/api/portal/readiness?module=mapping").json()["data"])
            self.assertEqual({"data": response["data"]}, client.get(url).json())
            with self._mapping_query(service, 1):
                filtered = client.get(url, params={"includeReadiness": 1, "tablePk": tables[0]}).json()
            self.assertEqual({"data"}, set(filtered))
            self.assertEqual(2, filtered["data"]["fieldCount"])

    def test_mapping_read_export_streams_one_ordered_select(self):
        service, tables, _, system = self._mapping_fixture()
        engine = get_engine(service._profile())
        fields = [tables[0] + i * 3 + j for j in (0, 1) for i in range(6)]
        observed = []

        def observe(_connection, cursor, _sql, _parameters, context, _many):
            observed.append((context.compiled.statement, context.execution_options, cursor))

        event.listen(engine, "after_cursor_execute", observe)
        self.addCleanup(event.remove, engine, "after_cursor_execute", observe)
        for view, export, key, expected in (
            ("field", service.iter_field_mapping_export_batches, "fieldPk", fields),
            ("table", service.iter_table_mapping_export_batches, "tablePk", tables),
        ):
            # Cover an exact multiple, a short tail, and a zero-row result.
            for size, term in ((3, self.prefix), (5, self.prefix), (3, self.prefix + "absent")):
                with self.subTest(view=view, size=size, term=term):
                    params = dict(sourceSystemId=str(system), srcTable=term, page=3, pageSize=1, limit=1)
                    observed.clear()
                    self.executed_sql.clear()
                    with patch("backend.app.services.field_mapping_service.FIELD_MAPPING_EXPORT_BATCH_SIZE", size):
                        batches = list(export(params))
                    wanted = expected if term == self.prefix else []
                    self.assertEqual(
                        [wanted[i:i + size] for i in range(0, len(wanted), size)],
                        [[item[key] for item in batch] for batch in batches],
                    )
                    self.assertEqual(1, len(self.executed_sql))
                    self.assertEqual(1, len(observed))
                    statement, options, cursor = observed[0]
                    self.assertEqual(size, options["yield_per"])
                    self.assertIsNone(statement._limit_clause)
                    self.assertIsNone(statement._offset_clause)
                    if self.provider == "postgres":
                        self.assertTrue(cursor.name)
                    if self.provider == "mysql":
                        self.assertEqual("SSCursor", type(cursor).__name__)
                    if self.provider == "sqlite":
                        sql, binds, _ = _compile_for_jdbc(
                            "offline", statement, config={"type": "gaussdb", "schema": "dap"},
                        )
                        self.assertIn("dap.p_field_mapping", sql)
                        self.assertNotIn(term, sql)
                        self.assertEqual(sql.count("?"), len(binds))

    def test_mapping_read_export_first_batch_and_owned_connection_release(self):
        service, _, _, system = self._mapping_fixture()
        engine = get_engine(service._profile())
        reads = []
        returned = []

        def observe(_connection, cursor, _sql, _parameters, context, _many):
            # Observe the actual driver cursor, before SQLAlchemy buffers rows.
            probe = Mock(wraps=cursor)
            probe.description = cursor.description

            def fetch(size):
                rows = cursor.fetchmany(size)
                reads.append(len(rows))
                return rows

            probe.fetchmany.side_effect = fetch
            probe.fetchall.side_effect = AssertionError("unbounded export fetch")
            context.cursor = probe

        def checkin(*_args):
            returned.append(True)

        for target, event_name, listener in (
            (engine, "after_cursor_execute", observe), (engine.pool, "checkin", checkin),
        ):
            event.listen(target, event_name, listener)
            self.addCleanup(event.remove, target, event_name, listener)

        for export in (service.iter_field_mapping_export_batches, service.iter_table_mapping_export_batches):
            with self.subTest(export=export.__name__), patch(
                "backend.app.services.field_mapping_service.FIELD_MAPPING_EXPORT_BATCH_SIZE", 2
            ):
                reads.clear()
                returned.clear()
                with closing(export({"sourceSystemId": str(system)})) as batches:
                    self.assertEqual(2, len(next(batches)))
                    self.assertEqual(2, sum(reads))
                    self.assertEqual([], returned)
                self.assertEqual([True], returned)

    def test_mapping_read_export_reuses_transaction_and_closes_early(self):
        service, tables, _, system = self._mapping_fixture()
        params = {"sourceSystemId": str(system)}
        with self.assertRaisesRegex(RuntimeError, "cancel edit"):
            with database_transaction():
                service._db.execute(delete(mapping_field).where(mapping_field.c.table_pk == tables[0]))
                with patch("backend.app.services.field_mapping_service.FIELD_MAPPING_EXPORT_BATCH_SIZE", 2):
                    with closing(service.iter_table_mapping_export_batches(params)) as batches:
                        self.assertEqual(tables[1:3], [item["tablePk"] for item in next(batches)])
                # A new query must work immediately, with the change still pending.
                rows = service._db.fetch_rows(select(mapping_field.c.field_pk).where(
                    mapping_field.c.table_pk == tables[0]
                ))
                self.assertEqual([], rows)
                raise RuntimeError("cancel edit")
        self.assertEqual(12, service.get_field_mappings(params)["total"])

    def test_mapping_read_field_pages_interleave_same_sources(self):
        service, tables, _, _ = self._mapping_fixture()
        # Six tables tied on source. A page boundary falls inside each
        # field ordinal, including the transition between the two ordinals.
        expected = [tables[0] + i * 3 + j for j in (0, 1) for i in range(6)]
        for filters, wanted in (
            ({"srcTable": self.prefix}, expected),
            ({"keyword": self.prefix + "same", "sortKey": "srcComment"}, expected),
            ({"keyword": self.prefix + "_%~hit"}, expected[6:]),
            ({"srcTable": self.prefix, "emptyComment": "yes", "sortKey": "targetLayer"}, expected[6:]),
            ({"keyword": self.prefix + "absent"}, []),
        ):
            for page in (1, 2, 3, 4, 2**63):
                with self.subTest(filters=filters, page=page):
                    with self._mapping_query(service, 5) as reads:
                        result = service.get_field_mappings(dict(filters, page=page, pageSize=5))
                    self.assertEqual((len(wanted), page, 5), (result["total"], result["page"], result["pageSize"]))
                    self.assertEqual(wanted[5 * page - 5:5 * page], [r["fieldPk"] for r in result["items"]])
                    # Wide comments and rules must only be fetched after the page of keys.
                    pages = {q.element for q in visitors.iterate(reads[0][0])
                             if isinstance(q, Subquery) and q.element._limit_clause is not None}
                    self.assertEqual(1, len(pages))
                    keys = pages.pop()
                    self.assertEqual(5, keys._limit_clause.value)
                    self.assertEqual({"field_pk", "table_pk"}, set(keys.selected_columns.keys()) - {"pos"})
                    if filters.get("sortKey") != "srcComment":
                        self.assertIsNone(keys._offset_clause)

    def test_mapping_read_field_page_spans_multiple_sources(self):
        service, tables, _, system = self._mapping_fixture()
        with database_transaction():
            service._db.execute(mapping_table.update().where(mapping_table.c.table_pk == tables[-1]).values(
                source_table_name=self.prefix + "zzz",
            ))
        params = {"sourceSystemId": str(system), "pageSize": 4, "page": 3}
        with self._mapping_query(service, 4):
            before = service.get_field_mappings(params)
        self.assertEqual(12, before["total"])
        self.assertEqual([tables[0] + i for i in (10, 13, 15, 16)], [r["fieldPk"] for r in before["items"]])
        with database_transaction():
            service._db.insert_rows(mapping_field, [
                dict(field_pk=tables[0] + 100 + i, table_pk=tables[-1],
                     source_field_name=f"extra_{i}", field_order=10 + i)
                for i in range(100)
            ])
        with self._mapping_query(service, 4):
            self.assertEqual(dict(before, total=112), service.get_field_mappings(params))

        # MySQL can compare a combining accent equal to the empty string.
        # The nonblank name must still be ordered before all blank names.
        with database_transaction():
            for table, name in ((tables[-2], "\u0301"), (tables[-1], "")):
                service._db.execute(mapping_table.update().where(mapping_table.c.table_pk == table).values(
                    source_table_name=name,
                ))
        with self._mapping_query(service, 10):
            blank = service.get_field_mappings(dict(params, page=2, pageSize=10))
        self.assertEqual(112, blank["total"])
        self.assertEqual([tables[0] + i for i in (15, 16)], [r["fieldPk"] for r in blank["items"][:2]])

    def test_mapping_read_keys_before_aggregation(self):
        service, tables, _, _ = self._mapping_fixture()
        for extra, count in (({}, 2), ({"srcField": "_%~hit"}, 1), ({"keyword": "_%~hit"}, 1)):
            for page in (1, 2, 3, 4, 2**31, 2**63, 10**80):
                with self.subTest(filters=extra, page=page):
                    params = dict(extra, srcTable=self.prefix, page=page, pageSize=2)
                    with self._mapping_query(service, 2) as reads:
                        result = service.get_table_mappings(params)
                    self.assertEqual((6, page, 2), (result["total"], result["page"], result["pageSize"]))
                    self.assertEqual(tables[2 * page - 2:2 * page], [r["tablePk"] for r in result["items"]])
                    for row in result["items"]:
                        self.assertEqual((count, 1, 1), (row["fieldCount"], row["mappedCount"], row["emptyCommentCount"]))
                    # The selected page must contain only table keys and the full count.
                    narrow = {q.element for q in visitors.iterate(reads[0][0])
                              if isinstance(q, Subquery) and q.element._limit_clause is not None}
                    self.assertEqual(1, len(narrow))
                    keys = narrow.pop()
                    self.assertEqual(["table_pk", "total"], list(keys.selected_columns.keys()))
                    self.assertEqual(2, keys._limit_clause.value)

    def test_mapping_read_keyword_and_stats_stay_independent(self):
        service, tables, _, _ = self._mapping_fixture()
        for term, count, configured in (
            ("same", 12, 4), ("_%~hit", 6, 4), ("catalog", 10, 3), ("not_in_fixture", 0, 0),
        ):
            with self.subTest(term=term):
                query = {"keyword": self.prefix + term}
                with self._mapping_query(service, 1) as reads:
                    stats = service.get_stats(query)
                self.assertEqual((count, configured), (stats["fieldCount"], stats["configuredTableCount"]))
                self.assertEqual(1 if count else 0, stats["sourceSystemCount"])
                self.assertEqual(6 if term == "_%~hit" else count // 2, stats["mappedFieldCount"])
                grouped = {q.element for q in visitors.iterate(reads[0][0]) if isinstance(q, Subquery)
                           and len(q.element._group_by_clauses)}
                self.assertEqual(1, len(grouped))
                self.assertEqual([mapping_field.c.table_pk], list(grouped.pop()._group_by_clauses))
                with self._mapping_query(service, 2):
                    page = service.get_table_mappings(dict(query, pageSize=2))
                self.assertEqual(stats["sourceTableCount"], page["total"])
                self.assertEqual(5 if term == "catalog" else (6 if count else 0), page["total"])
                wanted = tables[1:3] if term == "catalog" else tables[:2] if count else []
                self.assertEqual(wanted, [row["tablePk"] for row in page["items"]])

    def test_mapping_read_cost_is_independent_of_off_page_fields(self):
        service, tables, _, _ = self._mapping_fixture()
        params = {"srcTable": self.prefix, "pageSize": 2}
        with self._mapping_query(service, 2):
            before = service.get_table_mappings(params)
        self.assertEqual(6, before["total"])
        with database_transaction():
            service._db.insert_rows(mapping_field, [
                dict(field_pk=tables[0] + 100 + i, table_pk=tables[-1],
                     source_field_name=f"extra_{i}", field_order=10 + i)
                for i in range(100)
            ])
        with self._mapping_query(service, 1):
            self.assertEqual(112, service.get_stats(params)["fieldCount"])
        with self._mapping_query(service, 2):
            self.assertEqual(before, service.get_table_mappings(params))
        with self._mapping_query(service, 2):
            last = service.get_table_mappings(dict(params, page=3))
        self.assertEqual([2, 102], [row["fieldCount"] for row in last["items"]])

    def test_mapping_read_wide_scope_and_empty_pages(self):
        service, tables, source, system = self._mapping_fixture()
        wide = str(system)
        for query, size in (
            ({"sourceSystemId": wide}, 6), ({"upstreamSystemId": wide}, 6),
            ({"source_system_id": wide, "sourceSystemId": "  "}, 6),
            ({"sourceSystemId": self.prefix + "legacy-system"}, 6),
            ({"dataSourceId": str(source)}, 5), ({"tablePk": str(tables[0])}, 1),
            ({"sourceSystemId": wide, "tablePk": "²"}, 0),
            ({"dataSourceId": "damaged"}, 0), ({"sourceSystemId": str(2**63)}, 0),
            ({"tablePk": "4" * 4500}, 0),
        ):
            with self.subTest(keys=list(query), size=size):
                params = dict(query, srcTable=self.prefix)
                self.assertEqual(size, service.get_stats(params)["sourceTableCount"])
                self.assertEqual(size, service.get_table_mappings(params)["total"])
                with self._mapping_query(service, 1):
                    fields = service.get_field_mappings(dict(params, page=2**63))
                self.assertEqual((size * 2, []), (fields["total"], fields["items"]))
        item = UpstreamService().get_system_detail(self.prefix + "legacy-system")
        self.assertEqual(system, item["upstreamSystemId"])
