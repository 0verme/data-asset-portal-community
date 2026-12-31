"""Real SQL regression checks shared by the three catalog integration suites."""
from __future__ import annotations

from unittest.mock import patch

from sqlalchemy import BigInteger, and_, insert, literal, literal_column, select, update

from backend.app.db.catalog_labels import catalog_like, public_catalog_label
from backend.app.db.core import execute_statements_core, fetch_all_core, next_pk
from backend.app.db.facade import database_transaction
from backend.app.db.tables import (
    asset_field, data_source, indicator_item, indicator_source, mapping_field, report_asset,
)
from backend.app.security.public_field_policy import redact_public_text
from backend.app.services.search_provider import KeywordSearchProvider, SearchDataSourceError
from backend.app.services.search_synonyms import SearchExpansion


class KeywordSearchContract:
    def _keyword(self, query, scope="all", limit=5, *, terms=(), fail_asset=False, **options):
        provider = KeywordSearchProvider()
        modules = {entity["module"] for entity in provider.ENTITY_CONFIGS}
        expansion = SearchExpansion(query, "synonym", terms) if terms else None
        reads = []
        fetch = provider._fetch_rows_with_conn

        def record(connection, sql, params=None):
            if fail_asset and "p_asset_table t " in sql and provider._like_pattern(terms[0]) in params:
                # A real failed SELECT leaves PostgreSQL aborted until rollback.
                sql = sql.replace("p_asset_table t ", "missing_search_fixture t ")
            rows = fetch(connection, sql, params=params)
            # A fused page can still re-scan the same field relation once
            # per term. Check the actual statement as well as rows and calls.
            if scope == "asset":
                self.assertLessEqual(sql.lower().count("p_asset_field"), 1)
            reads.append(len(rows))
            return rows

        with (
            patch.object(provider, "_enabled_menu_codes", return_value=modules),
            patch.object(provider, "_fetch_rows_with_conn", side_effect=record),
            patch("backend.app.services.search_provider.expand_search_query", return_value=expansion),
        ):
            try:
                result = provider.search(query, scope, limit, **options)
            except SearchDataSourceError as error:
                self.fail(f"keyword search failed on {self.provider}: {error}")
        if not fail_asset:
            self.assertFalse(result.get("partial"), result.get("failedGroups"))
        self.assertEqual(result["total"], result["estimatedTotal"])
        self.assertEqual(result["total"], sum(group["count"] for group in result["groups"]))
        self.assertEqual(result["hasMore"], any(group["hasMore"] for group in result["groups"]))
        for group in result["groups"]:
            self.assertNotIn("used_terms", group)
            self.assertEqual(len(group["items"]), min(group["count"], limit))
            self.assertEqual(group["hasMore"], group["count"] > limit)
        return result, reads

    def test_keyword_search_custom_entity_retains_correlated_field_predicate(self):
        original = next(item for item in KeywordSearchProvider().ENTITY_CONFIGS if item["type"] == "asset")
        spec = dict(original["field_match"])
        spec.pop("parent_key", None)
        spec["asset_ref"] = "f.asset_id = t.asset_id AND t.is_deleted = 'N'"
        custom = {**original, "type": "custom", "field_match": spec}
        term = self.prefix + "live_field"
        with patch("backend.app.services.search_provider.list_search_entities", return_value=[custom]):
            for query in (term, self.prefix + "absent"):
                with self.subTest(query=query):
                    result, reads = self._keyword(query, "custom", terms=(term, self.prefix + "absent2"))
                    self.assertEqual(result["total"], 1)
                    self.assertEqual(result["groups"][0]["items"][0]["assetId"], self.asset_ids[0])
                    evidence = result["groups"][0]["items"][0]["matchedFields"]
                    self.assertEqual(
                        [x["value"] for x in evidence if x["label"] == "字段"],
                        [f"{term}_{i}" for i in range(3)],
                    )
                    self.assertEqual(reads, [1, 1] if query == term else [0, 1, 1])
            # Copying a built-in and tightening its predicate must not
            # silently re-enable a key-only aggregate for excluded rows.
            spec.update(parent_key="t.asset_id", asset_ref="f.asset_id = t.asset_id AND t.is_deleted = 'Y'")
            blocked, _ = self._keyword(self.prefix + "absent", "custom", terms=(term,))
            self.assertEqual(blocked["total"], 0)

    def test_keyword_search_field_evidence_enforces_custom_correlation(self):
        original = next(item for item in KeywordSearchProvider().ENTITY_CONFIGS if item["type"] == "asset")
        term = self.prefix + "live_field"
        spec = {**original["field_match"], "asset_ref": "f.asset_id = t.asset_id AND f.field_order = 2"}
        custom = {**original, "type": "custom", "field_match": spec}
        with patch("backend.app.services.search_provider.list_search_entities", return_value=[custom]):
            for query in (term, self.prefix + "absent"):
                with self.subTest(query=query):
                    result, reads = self._keyword(query, "custom", terms=(term,), include_field_ids=True)
                    self.assertEqual(result["total"], 1)
                    fields = result["groups"][0]["items"][0]["matchedFields"]
                    self.assertEqual([f["fieldId"] for f in fields if "fieldId" in f], [self.field_ids[1]])
                    self.assertEqual(reads, [1, 1] if query == term else [0, 1, 1])

    def test_keyword_search_unqualified_columns_keep_child_scope(self):
        original = next(item for item in KeywordSearchProvider().ENTITY_CONFIGS if item["type"] == "asset")
        # Both parent and child have created_by. During recall the
        # unqualified column binds to the child, even with a joined parent.
        with database_transaction():
            execute_statements_core(self.profile, [
                update(asset_field).where(asset_field.c.field_id == self.field_ids[1])
                .values(created_by="allowed"),
            ])
        term = self.prefix + "live_field"
        spec = dict(original["field_match"])
        spec["asset_ref"] = "f.asset_id = t.asset_id AND created_by = 'allowed' AND is_deleted = 'N'"
        custom = {**original, "type": "custom", "field_match": spec}
        with patch("backend.app.services.search_provider.list_search_entities", return_value=[custom]):
            for with_id in (True, False):
                if not with_id:
                    for name in ("field_id", "parent_key"):
                        spec.pop(name, None)
                for query in (term, self.prefix + "absent"):
                    with self.subTest(query=query, with_id=with_id):
                        result, reads = self._keyword(query, "custom", terms=(term,), include_field_ids=True)
                        self.assertEqual(result["total"], 1)
                        fields = result["groups"][0]["items"][0]["matchedFields"]
                        expected = {"label": "字段", "value": term + "_1"}
                        if with_id:
                            expected["fieldId"] = self.field_ids[1]
                        labels = [] if query == term else [{"label": "同义词扩展", "value": f"{query} → {term}"}]
                        self.assertEqual(fields, [*labels, expected])
                        self.assertEqual(reads, [1, 1] if query == term else [0, 1, 1])
    def test_keyword_search_keyless_custom_evidence_preserves_distinct_rows(self):
        original = next(item for item in KeywordSearchProvider().ENTITY_CONFIGS if item["type"] == "asset")
        spec = dict(original["field_match"])
        for name in ("field_id", "parent_key"):
            spec.pop(name, None)
        spec["asset_ref"] = "f.asset_id = t.asset_id AND created_by = 'allowed'"
        custom = {**original, "type": "custom", "field_match": spec}
        term = self.prefix + "duplicate"
        with database_transaction():
            execute_statements_core(self.profile, [
                update(asset_field).where(asset_field.c.field_id == pk)
                .values(field_name=term + suffix, created_by=actor)
                for pk, suffix, actor in zip(self.field_ids[:3], ("", "", "_last"), ("deny", "allowed", "allowed"))
            ])
        with patch("backend.app.services.search_provider.list_search_entities", return_value=[custom]):
            for query in (term, self.prefix + "absent"):
                with self.subTest(query=query):
                    result, reads = self._keyword(query, "custom", terms=(term,))
                    self.assertEqual(result["total"], 1)
                    fields = result["groups"][0]["items"][0]["matchedFields"]
                    self.assertEqual([f["value"] for f in fields if f["label"] == "字段"], [term, term + "_last"])
                    self.assertEqual(reads, [1, 1] if query == term else [0, 1, 1])
    def test_keyword_search_one_page_per_visible_group_even_for_six_empty_terms(self):
        query = self.prefix + "absent"
        terms = tuple(f"{query}_{i}" for i in range(6))
        for options, statements in (({}, 9), ({"terms": terms}, 18), ({"terms": terms, "expand_terms": False}, 9)):
            with self.subTest(options=options):
                result, reads = self._keyword(query, **options)
                self.assertEqual(result["groups"], [])
                self.assertNotIn("expandedFrom", result)
                self.assertEqual(reads, [0] * statements)

    def test_keyword_search_union_counts_same_names_and_off_page_terms(self):
        self._mapping_fixture()
        # Five active parents share both table and field display names. Each
        # contributes one literal wildcard hit and one remaining field.
        first = self.prefix + "_%~hit"
        extra = self.prefix + "other"
        terms = (first, self.prefix + "same", extra)
        for limit in (1, 5, 10, 50):
            with self.subTest(limit=limit):
                result, reads = self._keyword(self.prefix + "absent", "field", limit, terms=terms)
                self.assertEqual(result["total"], 10)
                self.assertEqual(result["expandedTerms"], list(terms))
                items = result["groups"][0]["items"]
                self.assertEqual([item["title"] for item in items], ([first] * 5 + [extra] * 5)[:limit])
                self.assertEqual(
                    [item["matchedFields"][0]["value"].split(" → ")[-1] for item in items],
                    ([first] * 5 + [terms[1]] * 5)[:limit],
                )
                self.assertEqual(reads, [0, min(10, limit)])
        exact, reads = self._keyword(first, "field", 2, terms=terms)
        self.assertEqual(exact["total"], 5)
        self.assertNotIn("expandedTerms", exact)
        self.assertEqual(reads, [2])

    def test_keyword_search_evidence_bounded_by_page_and_winning_term(self):
        first = self.prefix + "live_field"
        query = self.prefix + "absent"
        terms = (first, self.live_name)
        before, reads = self._keyword(first, "asset")
        self.assertEqual(before["total"], 1)
        self.assertEqual(reads, [1, 3])
        start = next_pk(self.profile, asset_field, asset_field.c.field_id)
        keys = list(range(start, start + 64))
        self.field_ids.extend(keys)
        with database_transaction():
            execute_statements_core(self.profile, [
                insert(asset_field).values(
                    field_id=pk, asset_id=self.asset_ids[0], field_name=f"{first}_extra{index}",
                    field_order=index + 4, nullable_flag="Y", pk_flag="N", partition_flag="N",
                    is_deleted="N", created_by="dap464", updated_by="dap464",
                ) for index, pk in enumerate(keys)
            ])
        for limit in (1, 2, 5):
            with self.subTest(limit=limit):
                result, reads = self._keyword(query, "asset", limit, terms=terms, include_field_ids=True)
                self.assertEqual(result["total"], 2)
                self.assertEqual(result["expandedTerms"], list(terms))
                items = result["groups"][0]["items"]
                self.assertEqual([item["assetId"] for item in items], self.asset_ids[:limit])
                evidence = items[0]["matchedFields"]
                self.assertEqual(evidence[0], {"label": "同义词扩展", "value": f"{query} → {first}"})
                self.assertEqual([e["fieldId"] for e in evidence[1:]], self.field_ids[:3])
                if limit > 1:
                    self.assertEqual(items[1]["matchedFields"][1], {"label": "资产表", "value": self.live_name})
                self.assertEqual(reads, [0, min(limit, 2), 3])
        after, reads = self._keyword(first, "asset")
        self.assertEqual(before, after)
        self.assertEqual(reads, [1, 3])

    def test_keyword_search_indicator_evidence_uses_each_parents_term(self):
        with database_transaction():
            execute_statements_core(self.profile, [
                update(indicator_source).where(indicator_source.c.indicator_pk == self.indicator_ids[i])
                .values(source_field_id=self.field_ids[i]) for i in (1, 2)
            ])
        query = self.prefix + "absent"
        terms = tuple(self.prefix + f"live_field_{i}" for i in (2, 1, 0))
        result, reads = self._keyword(query, "indicator", 5, terms=terms, include_field_ids=True)
        self.assertEqual(result["total"], 7)
        self.assertEqual(result["expandedTerms"], list(terms))
        items = result["groups"][0]["items"]
        order = (2, 1, 0, 3, 4)
        self.assertEqual([item["id"] for item in items], [self.indicator_codes[i] for i in order])
        for item, index in zip(items, (2, 1, 0, 0, 0)):
            term = self.prefix + f"live_field_{index}"
            self.assertEqual(item["matchedFields"], [
                {"label": "同义词扩展", "value": f"{query} → {term}"},
                {"label": "来源表/字段", "value": term, "fieldId": self.field_ids[index]},
            ])
        self.assertEqual(reads, [0, 5, 5])

        # A custom join must keep the same evidence and chosen terms,
        # even when another source refers to the same field.
        start = next_pk(self.profile, indicator_source, indicator_source.c.source_pk)
        with database_transaction():
            execute_statements_core(self.profile, [
                insert(indicator_source).values(
                    source_pk=start, indicator_pk=self.indicator_ids[0],
                    source_asset_id=self.asset_ids[0], source_field_id=self.field_ids[0],
                    source_order=1, is_deleted="N", created_by="dap464", updated_by="dap464",
                ),
            ])
        original = next(x for x in KeywordSearchProvider().ENTITY_CONFIGS if x["type"] == "indicator")
        spec = dict(original["field_match"])
        spec["asset_ref"] += " AND s.source_order = 0"
        with patch("backend.app.services.search_provider.list_search_entities", return_value=[
            {**original, "field_match": spec},
        ]):
            custom, calls = self._keyword(query, "indicator", 5, terms=terms, include_field_ids=True)
        self.assertEqual(custom, result)
        self.assertEqual(calls, reads)

    def test_keyword_search_skips_blank_source_evidence_before_ranking(self):
        start = next_pk(self.profile, indicator_source, indicator_source.c.source_pk)
        with database_transaction():
            execute_statements_core(self.profile, [
                update(indicator_source).where(indicator_source.c.indicator_pk == self.indicator_ids[0]).values(source_order=9),
                *(insert(indicator_source).values(
                    source_pk=start + i, indicator_pk=self.indicator_ids[0],
                    source_asset_id=self.asset_ids[0], source_field_id=None, source_order=i,
                    is_deleted="N", created_by="dap464", updated_by="dap464",
                ) for i in range(4)),
            ])
        for limit in (1, 5):
            result, reads = self._keyword(self.live_name, "metric", limit)
            self.assertEqual(result["total"], 7)
            items = result["groups"][0]["items"]
            self.assertEqual([item["id"] for item in items], self.indicator_codes[:limit])
            for item in items:
                self.assertEqual(item["matchedFields"], [
                    {"label": "来源表/字段", "value": self.prefix + "live_field_0"},
                ])
            self.assertEqual(reads, [limit, limit])

            # Legacy source extensions have neither a fast-path key nor a
            # blank-filter hint. A later readable source must still surface.
            original = next(x for x in KeywordSearchProvider().ENTITY_CONFIGS if x["type"] == "indicator")
            spec = dict(original["field_match"])
            for name in ("parent_key", "postgres_evidence", "require_display", "field_id"):
                spec.pop(name, None)
            spec["display"] = ("f.field_name AS field_name", "f.field_cn_name", "f.field_desc")
            with patch("backend.app.services.search_provider.list_search_entities", return_value=[
                {**original, "field_match": spec},
            ]):
                legacy, calls = self._keyword(self.live_name, "metric", limit)
                expanded, extra = self._keyword(
                    self.prefix + "absent", "metric", limit, terms=(self.live_name,),
                )
            with self.subTest(limit=limit):
                self.assertEqual(legacy, result)
                self.assertEqual(calls, reads)
                self.assertEqual(extra, [0, *reads])
                for item in expanded["groups"][0]["items"]:
                    self.assertEqual(item["matchedFields"][1:], items[0]["matchedFields"])

    def test_keyword_search_expansion_failure_is_partial_and_cannot_authorize_source_reads(self):
        query = self.prefix + "absent"
        terms = (self.live_name, self.indicator_codes[0])
        result, _ = self._keyword(query, terms=terms, fail_asset=True, include_field_ids=True)
        self.assertTrue(result.get("partial"))
        self.assertEqual(result["failedGroups"], ["asset"])
        self.assertFalse(result["canReadSourceAssets"])
        self.assertTrue(result["canReadIndicators"])
        self.assertEqual([group["type"] for group in result["groups"]], ["indicator"])
        self.assertEqual(result["expandedTerms"], list(terms))
        self.assertEqual(result["total"], 7)

    def test_keyword_search_strict_visibility_excludes_hidden_only_terms(self):
        query = self.prefix + "absent"
        terms = (self.prefix + "person-", self.indicator_codes[2])
        result, reads = self._keyword(query, "indicator", terms=terms, profile="strict")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["expandedTerms"], [terms[1]])
        self.assertNotIn("person-", str(result))
        self.assertEqual(reads, [0, 1, 0])
        internal, _ = self._keyword(query, "indicator", terms=terms, profile="internal")
        self.assertEqual(internal["total"], 7)
        self.assertEqual(internal["expandedTerms"], list(terms))

    def test_keyword_search_projected_indicator_counts_and_source_evidence(self):
        secret = self.prefix + "hidden"
        host = self.prefix + "local"
        visible = self.prefix + "visible"
        query = self.prefix + "unknown"
        with database_transaction():
            execute_statements_core(self.profile, [
                update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[0])
                .values(meaning_desc=f"path={secret}"),
                update(asset_field).where(asset_field.c.field_id == self.field_ids[0])
                .values(field_desc=f"host={host} user={secret} {visible}"),
            ])
        for profile, hidden in (("strict", (secret, host)), ("internal", (secret,))):
            for term in hidden:
                with self.subTest(profile=profile, term=term):
                    result, reads = self._keyword(term, "indicator", profile=profile)
                    self.assertEqual((result["total"], reads), (0, [0]))
            # A hidden source cannot win an earlier slot, displace the
            # parent match, or appear as an off-page expansion hit.
            terms = (self.indicator_codes[2], visible)
            result, reads = self._keyword(
                query, "indicator", 2, terms=hidden + terms, profile=profile, include_field_ids=True,
            )
            self.assertEqual((result["total"], reads), (7, [0, 2, 1]))
            self.assertEqual(result["expandedTerms"], list(terms))
            first, second = result["groups"][0]["items"]
            self.assertEqual([first["id"], second["id"]], [self.indicator_codes[2], self.indicator_codes[0]])
            self.assertEqual(second["matchedFields"][1]["fieldId"], self.field_ids[0])
            self.assertNotIn(secret, str(result))
        internal, reads = self._keyword(host, "indicator", 2, profile="internal")
        self.assertEqual((internal["total"], reads), (7, [2, 2]))

    def test_keyword_search_projected_free_text_with_nested_and_long_values(self):
        hidden = self.prefix + "password_value"
        shown = self.prefix + "public_value"
        query = self.prefix + "unknown"
        with database_transaction():
            execute_statements_core(self.profile, [
                update(report_asset).where(report_asset.c.report_pk == self.report_ids[0]).values(
                    purpose_desc=(
                        f"https://demo.invalid/?next=https://inner.invalid/?loginName={hidden}&mode={shown} "
                        f"https://demo.invalid/?user=demo&?&pwd={hidden} "
                        f"https://demo.invalid/?next=https://inner.invalid/#/profile?user=demo&pwd={hidden}"
                    ),
                ),
                update(indicator_item).where(indicator_item.c.indicator_pk == self.indicator_ids[0]).values(
                    caliber_sql="https://demo.invalid/" + "🦊" * 18500 + f"?pwd={hidden}&mode={shown}",
                ),
            ])
        for scope in ("indicator", "report"):
            for profile in ("internal", "strict"):
                with self.subTest(scope=scope, profile=profile):
                    hidden_only, _ = self._keyword(hidden, scope, profile=profile)
                    self.assertEqual(hidden_only["total"], 0)
                    result, reads = self._keyword(query, scope, terms=(hidden, shown), profile=profile)
                    self.assertNotIn(hidden, str(result["groups"]))
                    if profile == "internal":
                        self.assertEqual(result["expandedTerms"], [shown])
                        self.assertEqual(result["total"], 1)
                        self.assertEqual(reads, [0, 1, 0] if scope == "indicator" else [0, 1])
                    else:
                        self.assertEqual((result["total"], reads), (0, [0, 0]))

    def test_keyword_search_projected_mapping_parent_and_child_hits(self):
        _, tables, source, _ = self._mapping_fixture()
        hidden = self.prefix + "private"
        parent = self.prefix + "shared"
        child = self.prefix + "literal%_!\\"
        with database_transaction():
            execute_statements_core(self.profile, [
                update(data_source).where(data_source.c.source_id == literal(source, BigInteger()))
                .values(source_name=f"path={hidden} {parent}"),
                update(mapping_field).where(
                    mapping_field.c.table_pk == literal(tables[1], BigInteger()), mapping_field.c.field_order == 1,
                ).values(source_field_comment=f"password={hidden} {child}"),
            ])
        for term, count in ((hidden, 0), (parent, 10), (child, 1)):
            with self.subTest(term=term):
                result, reads = self._keyword(term, "field", 2, profile="strict")
                self.assertEqual((result["total"], reads), (count, [min(count, 2)]))
                self.assertNotIn(hidden, str(result["groups"]))
        result, reads = self._keyword(
            self.prefix + "absent", "field", 2, terms=(hidden, child, parent), profile="strict",
        )
        self.assertEqual((result["total"], reads), (10, [0, 2]))
        self.assertEqual(result["expandedTerms"], [child, parent])
        self.assertIn(child, result["groups"][0]["items"][0]["subtitle"])

        # A provider copied from the built-in may add a stricter scope.
        # Its total must apply that restriction before grouping by table.
        field = next(e for e in KeywordSearchProvider().ENTITY_CONFIGS if e["type"] == "field")
        narrower = dict(field, base_where=field["base_where"] + " AND f.field_order = 1")
        with patch("backend.app.services.search_provider.list_search_entities", return_value=[narrower]):
            result, reads = self._keyword(parent, "field", 2, profile="strict")
            self.assertEqual((result["total"], reads), (5, [2]))

        # Even a parent label may have a per-field predicate. A copied
        # provider must keep the whole join available to that callback.
        def first_field(column, profile, patterns, dialect):
            return and_(
                literal_column("f.field_order") == 1,
                catalog_like(column, profile, patterns, dialect),
            )

        restricted = dict(
            field, match_predicate=first_field,
            matchers=[{"expr": "s.source_name", "label": "自定义"}],
        )
        with patch("backend.app.services.search_provider.list_search_entities", return_value=[restricted]):
            result, reads = self._keyword(parent, "field", 2, profile="strict")
            self.assertEqual((result["total"], reads), (5, [2]))

        # The label can change while its source is still a table column.
        # Other providers can register new expressions or numeric columns.
        for expr, term in (("s.source_name", parent), ("LOWER(s.source_name)", parent),
                           ("f.field_pk", str(tables[0] + 4))):
            custom = dict(field, matchers=[{"expr": expr, "label": "自定义"}])
            with (
                self.subTest(expr=expr),
                patch("backend.app.services.search_provider.list_search_entities", return_value=[custom]),
            ):
                result, reads = self._keyword(term, "field", 2, profile="strict")
                expected = 10 if term == parent else 1
                self.assertEqual((result["total"], reads), (expected, [min(expected, 2)]))

    def test_keyword_search_projected_sql_matches_display_for_each_policy_family(self):
        names = (
            "authorization authentication cookie password passphrase secret token credential signature "
            "apiKey api-key api_key accessKey privateKey account accountName user username database_user "
            "db-user db_user dbUser path directory dir filePath source_dir target-directory configPath "
            "logDir workDirectory schema host hostname port endpoint dsn url uri database db"
        )
        protocols = "http https ftp postgres postgresql mysql mariadb oracle sqlserver mongodb mongodb+srv redis amqp kafka"
        samples = [
            *(f"before {key}\u3000: private after" for key in names.split()),
            *(f"{scheme}://owner:private@demo.invalid/?pwd=private&keep=visible" for scheme in protocols.split()),
            "jdbc:postgresql://demo.invalid/db?auth=private&mode=visible",
            "poſtgreſ://demo:private@demo.invalid/db",
            "https://a/p?next=https://b/p?token=https://inner.invalid/private&mode=visible",
            "https://a/p?next=https://b/p&pwd=private&mode=visible",
            "https://a/p?next=https://b?pwd=demo@private&mode=visible",
            "https://a?mail=sample@demo.invalid",
            "https://a?user=demo&?&pwd=private",
            "https://a?x=1#https://b/path",
            "https://a?next=https://b#/profile?user=demo&pwd=private",
            "https://a?next=https://b#view?token=private&pwd=private&mode=visible",
            "https://a?# text https://b?x=1#",
            "https://a?x=1#next=https://b?token=test&next=https://c&pwd=private",
            "https://a/path&?x=1&auth=demo&?&loginName=private&mode=visible",
            "https://a?https://b?auth=private",
            "https://a/p?next=https://b?x=1&https://c/p?auth=private",
            "https://a/p?next=https://b/p?x=1&pwd=private&mode=visible",
            "https://a/p?next=https://b/p?next=https://c/p&auth=private&mode=visible",
            "Notes? 100%_! A & B # C? https://a/p?mode=visible#section&auth=visible",
        ]
        if self.provider == "mysql":
            for word in ("password", "host", "db", "dsn", "port", "https://", "http://h "):
                samples.append(word * (65000 // len(word)) + "=?")
            samples.append("=" + "a" * 64500 + " https://demo.invalid/path?pwd=private&ssl=1")
            for word in ("https://a/?x=", "https://", "x=ok&", "a&", "&"):
                samples.append("https://x/p?next=" + word * (19500 // len(word)) + "&pwd=private&mode=visible")
            samples.append("https://a?x=" * 5000 + "visible")
            samples.append("https://a?x=" * 5000 + "&pwd=private")
            for word in ("x=ok&", "pass", "https://b/p?next=", "pwd=&?&", "?pwd=x#", "?#", "#?a&"):
                samples.append("https://x/p?next=" + word * (64000 // len(word)) + "&pwd=private&mode=visible")
        for raw in samples:
            source = select(literal(raw).label("description")).subquery()
            for profile in ("strict", "internal"):
                with self.subTest(provider=self.provider, profile=profile, prefix=raw[:26]):
                    label = public_catalog_label(source.c.description, profile)
                    _, rows = fetch_all_core(self.profile, select(label.label("visible")))
                    self.assertEqual(rows, [(redact_public_text(raw, profile),)])
