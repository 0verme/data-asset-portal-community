# GaussDB/DWS revision compatibility contract

> Scope: repository revisions `0002`–`0017` and the JDBC-backed DWS upgrade runner. This matrix is a source audit, not a claim of live GaussDB/DWS 8.1.3 validation. DWS transaction/DDL behavior remains **NOT RUN** until the maintainer executes `REAL_DWS_VALIDATION.md` on the target release.

| Revision | DDL change | DML / backfill | Reflection / Inspector | DWS syntax / adapter finding | Transaction / recovery risk | Reuse and test strategy |
|---|---|---|---|---|---|---|
| `0002_portable_asset_filter` | Add non-unique `(layer_code, domain_code)` index on `p_asset_table` | None | Inspector `get_indexes` validates an existing index and rejects a mismatched definition | Schema-qualified `CREATE INDEX`; use configured physical schema. Audit found all baselines omitted the revision index; this Issue adds it to each canonical baseline and makes the revision idempotent so fresh baseline installs can safely stamp 0001 then upgrade. | One DDL statement; a failed create must leave the ledger unchanged. Existing same-name/wrong-definition index is a hard failure. | Alembic operation can be reused with DWS `get_indexes` reflection and DWS index syntax. Test baseline parity, schema-qualified SQL, idempotent baseline upgrade, and mismatched index rejection. |
| `0003_open_repository_modules` | Create 12 module tables and their indexes when all are absent | None | `Inspector.has_table` for each table; aborts on partial table set | Current fresh DWS baseline contains these tables already. Existing installs missing them need the DWS baseline's distribution/constraint conventions; generic FK DDL is not acceptable because DWS physical FKs are intentionally omitted. DWS table-creation adapter required. | Many DDL statements; partial creation is possible if DDL is not transactional. Existing migration explicitly rejects a partial table set; adapter must preserve that fail-closed behavior and safe retry semantics. | DWS adapter sourced from the canonical DWS table definitions; recording/fault-injection tests for no-op, all-absent, partial and mid-sequence failure. |
| `0004_metadata_ingestion_identity` | Add six nullable identity columns to `p_asset_table`, add three nullable lineage columns, drop `UNIQUE(table_name)`, add `UNIQUE(source_key, asset_type, external_id)` | No row rewrite/backfill; existing rows and PKs remain unchanged | `get_columns`, `get_unique_constraints`, `get_indexes`; SQLite-only table rebuild/copy | SQLite batch rebuild is not applicable. DWS uses schema-qualified `ALTER TABLE`, explicit legacy unique-constraint-name reflection and `ADD CONSTRAINT`; no PostgreSQL inspector is used. | Multi-statement DDL may partially persist. Missing lineage columns are individually detectable/additive; ambiguous asset-side identity or unique state is conflict. | DWS adapter reads actual DWS metadata; tests cover legacy/new shapes, partial lineage columns, key preservation and retry. |
| `0005_rbac_persistence` | Create `p_role`, `p_permission`, `p_role_permission` and non-unique `idx_p_role_permission_permission`; no column defaults are rewritten | None | `has_table`, `get_columns`, `get_indexes` | Current baseline already has these objects. Older DWS installs create tables from canonical DWS DDL (including `DISTRIBUTE BY REPLICATION`); physical foreign keys are intentionally omitted. | Multi-table DDL can leave a partial set; all absent is applicable, all valid is adoptable, partial tables or missing required columns fail closed. | Tests cover all-absent creation, canonical adoption, partial state, indexes and retained RBAC rows. |
| `0006_field_mapping_upstream_id` | `upstream_system_id NOT NULL`, `data_source_id NULL`, logical upstream relation (no physical FK), unique `(upstream_system_id, source_table_name)` index | Pure plan resolves only a unique upstream candidate; missing/ambiguous/mismatched rows and duplicate keys abort before any backfill write | SQLAlchemy row reflection + Inspector nullability/FK/index metadata; DWS uses JDBC queries and catalog reflection | Uses `?` JDBC binds and schema-qualified DML/DDL. DWS deliberately has no physical FK; uniqueness is enforced by a unique index. | A mid-backfill or later DDL failure may leave NULL-only-safe updates and/or non-transactional DDL persisted. Reinspect, validate remaining mappings/duplicates, resume only when safe; otherwise conflict. Ledger remains at 0005 until confirmed. | Shared pure backfill planner; tests preserve `table_pk`/mapping values, reject ambiguity before writes, and retry safely after injected DML/DDL failure. |
| `0007_binary_status_contract` | Set `status_code` default to `'enabled'`; replace status check with `status_code IN ('enabled','disabled')`; no index change. SQLite alone rebuilds the table and preserves its filter index. | Normalize `active` → `enabled`, `draft` → `disabled`; unknown values conflict; PKs/other row values remain | Inspector check constraints + table existence; DWS queries `pg_constraint`/`pg_get_constraintdef` for the configured schema | DWS uses schema-qualified `ALTER COLUMN SET DEFAULT`, `DROP/ADD CONSTRAINT` and fixed updates; SQLite table rebuild is never run on DWS. The catalog query and check syntax require live 8.1.3 confirmation. | DML/check/default DDL may persist independently. Updates are value-idempotent; retries inspect default, check and row values; unknown values or unrecognized constraints stop before ledger advance. | Tests cover legacy/canonical constraints, statuses, unchanged row IDs/data and partial failure; real metadata query is in the live checklist. |
| `0008_indicator_semantic_contract` | Add nullable `source_asset_id`, `result_field_id`, `aggregation_code`; add `semantic_state VARCHAR(32) NOT NULL DEFAULT 'candidate'`; create non-unique `(source_asset_id,result_field_id)` index | One-time exact-match backfill fills stable references when unique non-deleted asset/field matches exist; ambiguous/unresolved names and valid post-migration NULL references remain allowed; legacy strings are retained | `has_table`, `get_columns`, `get_indexes`, reflected rows; DWS uses shared pure matcher plus JDBC reads/writes | Current DWS baseline already includes structure. DWS creates schema-qualified columns/index with bound DML; SQLAlchemy inspector is not used. | Partial column set or columns without index is a conflict; incomplete initial backfill may resume while the ledger remains before 0008. Once applied, nullable reference values are not a head invariant; permanent schema and `semantic_state` invariants remain verified. | Tests assert old IDs/strings/data survive, exact matching/backfill and no rewrite on repeat; injected index/backfill failures exercise conflict or safe retry, and head verification/reapply/0011 upgrade preserve legitimate NULL references. |
| `0009_upstream_option_contract` | No DDL/default/index/constraint changes | Add only missing platform `UPSTREAM_DB_TYPE` category/items; never add retail Demo `UPSTREAM_DEPT`; existing/customized/history rows are retained | `has_table` + SELECT of category/item stable keys and IDs; shared pure seed planner | JDBC `?` binds and schema-qualified `INSERT`; no PostgreSQL-only SQL. IDs use current max+1 after reading both tables. | Each additive row is detectable by stable code; partial seed insertion re-plans only missing rows. Do not assume a multi-row transaction across DWS; retries must not duplicate codes. | Tests cover customized rows, historical department rows, partial/repeated seed, and exact counts; real DWS transaction semantics remain NOT RUN. |
| `0010_field_mapping_identity` | Drop obsolete unique `(upstream_system_id,source_table_name)` index; create non-unique five-column identity index `(upstream_system_id,source_table_name,target_layer_code,target_table_name,load_mode)` | None; mapping rows and PKs are not rewritten | `has_table`, `get_indexes`, `get_unique_constraints` | Current DWS baseline has the final index. DWS uses plain schema-qualified `DROP INDEX`/`CREATE INDEX`; unknown alternate source-only unique constraints conflict. | Drop then create is non-atomic-risk: obsolete-only is retryable, both/neither or unexpected uniqueness conflicts. Ledger remains at 0009 until the exact postcondition is reflected. | Tests cover old/final/both/neither/alternate unique states and preserve every mapping row. |
| `0011_push_job_freq_desc_capacity` | Widen only `p_push_job.freq_desc` to `VARCHAR(1000)`; no default/index/constraint changes | No data rewrite requested; widening must preserve existing values, including multibyte text | DWS column type reflection recognizes `VARCHAR(n)`, `CHARACTER VARYING(n)` and unbounded text | Uses schema-qualified `ALTER TABLE ... ALTER COLUMN freq_desc TYPE VARCHAR(1000)`; capacity ≥1000 adopts; smaller recognized text widens; unknown types conflict | Single DDL may auto-commit; the type is re-reflected before stamping. Retry widens only if still below 1000, never shrinks/truncates. | Fake DWS tests cover 200→1000 and unknown-type conflict; PG/MySQL integration and SQLite cover their own adapters. Live DWS NOT RUN. |
| `0012_search_hot_keywords` | Create `p_search_hot_keyword` from the canonical DWS baseline if absent; validate columns, PK/unique key, defaults and `CHECK(keyword <> '')` | Add only missing neutral recommendations; preserve existing rows and customizations | table/column/default/PK/unique reflection, `pg_constraint` check query and row query | absence or missing seed rows is pending; a partial or mismatched table/check/default is a conflict. Uses canonical schema-qualified DWS DDL, including `DISTRIBUTE BY REPLICATION`. | DDL may survive failure; re-inspect before retry. Seed insertion is additive and checked before each write. | DWS adapter tests cover table creation, missing defaults, preserved disabled/custom rows, retry and fail-closed shape mismatch. Real DWS execution remains NOT RUN. |
| `0013_field_filter_index` | Add non-unique `idx_p_field_mapping_field_table_deleted(table_pk, is_deleted)` | None; preserves all mapping rows | DWS schema reflection via `get_indexes` | The current DWS baseline already contains the index; older schemas create it with schema-qualified table DDL and plain `CREATE INDEX` (no `IF NOT EXISTS`). A missing field table or same-name index with different columns/uniqueness is a conflict. Generic Alembic skips an absent table to preserve legacy partial-schema upgrades, while DWS requires the table under its canonical baseline contract. | One DDL statement; index construction reads the target table and may consume substantial I/O, temporary space and elapsed time. Lock/write impact and DDL transaction behavior on GaussDB 8.1.3 are NOT RUN; do not assume an online/concurrent build. Keep the ledger unchanged on failure and re-inspect before retry. | Adapter tests cover fresh-baseline adoption, absent-index creation and mismatched-index rejection. Live DWS execution remains NOT RUN. |
| `0014_rag_search_config` | None; reuse existing `p_code_category` / `p_code_item.ext_json` | Add one reserved RAG configuration category/item only when absent; both remain inactive (`N`); never overwrite existing values | Existing-row reads detect duplicates, wrong names or activation | Schema-qualified `SELECT`/`INSERT` with JDBC `?` parameters; missing parameter tables or an active/conflicting reserved row is a conflict. The reserved row is explicitly hidden from generic parameter/common-code APIs. | Additive seed only; no DDL. Re-inspect before retry; never activate, delete or reset a pre-existing row. | Pure seed-plan, Alembic SQLite and DWS fake-connection tests. Real DWS execution remains NOT RUN. |
| `0015_ai_llm_daily_quota` | Add `p_ai_llm_daily_usage` from canonical DWS baseline if absent; reuse existing parameter tables | Add inactive quota setting and one `GLOBAL` usage row only when absent; preserve a valid customized limit/count | Physical table/column/PK/type/nullability reflection and row query | Schema-qualified canonical DDL with `DISTRIBUTE BY REPLICATION`; JDBC `?` inserts; malformed/duplicate configuration or usage is a conflict. Generic parameter APIs keep reserved rows hidden. | Additive DDL/seed only; do not overwrite a valid setting or usage count. Re-inspect before retry and retain ledger on failure. | DWS fake-connection tests cover fresh baseline, additive seed, preservation and conflicts. Real GaussDB/DWS execution remains NOT RUN. |
| `0016_root_example` | Add nullable `p_root_item.root_example VARCHAR(2000)` | None; existing root IDs and other columns are preserved | Reflected column type and nullability | Schema-qualified additive `ALTER TABLE ... ADD COLUMN`; a missing root table or incompatible column is a conflict | Additive only; retry only after re-inspection; existing root values are untouched | DWS fake-connection tests cover apply, adoption, data preservation and incompatible shape. Real DWS execution remains NOT RUN. |
| `0017_indicator_source_lineage` | Add nullable `caliber_formula` / `caliber_sql` text columns; add `p_indicator_source` and lookup index from canonical DWS DDL | Copy existing stable singular table/field IDs to source rows; preserve legacy columns and all IDs | Reflected columns, table PK/columns and lookup index | Schema-qualified additive ALTER/CREATE; JDBC `?` backfill; no physical foreign keys; conflicting partial shapes fail closed | Additive only; no existing association is deleted or renamed. Inspect and safely complete missing objects after partial DDL; app rollback retains the schema and migrated rows to avoid data loss. Real DWS execution remains NOT RUN. | Tests cover fresh/adopt/partial/conflicting schema, stable ID backfill and repeat inspection. |
| `0018_lineage_impact_index` | Inspect the ordered, non-unique index on `p_lineage_edge(snapshot_id, kind_code, source_node_id, edge_id)`. | yes | Create if absent. A conflicting definition stops migration. | Existing facts stay intact. |

## Online execution comparison by dialect

| Dialect | Online execution path | Revision-specific compatibility | Transaction/recovery boundary |
|---|---|---|---|
| SQLite | SQLAlchemy/Alembic online runner | `0004` and `0007` use SQLite table rebuild/copy paths; `0006`/`0008`/`0009` call shared pure data logic; `0011` is a no-op for unlimited `TEXT`. | SQLite supports transactional schema changes; local migration tests exercise fresh, repeat and incremental paths. The DWS JDBC runner is not used. |
| PostgreSQL | SQLAlchemy/Alembic online runner | Normal schema-qualified ALTER/constraint/index operations; `0007` checks constraints via Inspector; `0011` widens bounded text; shared data logic for `0006`/`0008`/`0009`. | PostgreSQL DDL runs within transaction blocks; repository CI integration covers online migrations. These semantics are not transferred to DWS. |
| MySQL 8 | SQLAlchemy/Alembic online runner | MySQL-specific reflected defaults/types; `0004`/`0007` use regular DDL (no SQLite rebuild); `0011` widens existing bounded text; shared data logic for data revisions. | MySQL DDL may implicitly commit even with atomic InnoDB DDL; do not infer all revision statements roll back together. CI MySQL integration is separate evidence from DWS. |
| GaussDB/DWS | `connect_with_profile` JDBC connection + explicit ordered adapter registry; no online Alembic engine | Schema-aware catalog reflection, `?` binds, canonical DWS table DDL/distribution, no physical FKs, explicit adapters for every revision `0002`–head. SQLite batch operations and PostgreSQL Inspector/transaction assumptions are not used. | DDL autocommit/rollback/savepoint behavior on 8.1.3 is **NOT RUN**. Design retains the old revision on failure, re-inspects actual physical state, and either safely adopts/retries or fails closed. |

The PostgreSQL/MySQL statements above describe their repository-supported Alembic drivers and CI integration, not a claim that DWS implements the same transaction model. Local live PG/MySQL/DWS availability is recorded separately in the PR/test report; CI evidence is not described as local execution.


## `0013` large-table index operational risk

`0013_field_filter_index` issues a plain `CREATE INDEX` for `(table_pk, is_deleted)` when that index is absent. On a large `p_field_mapping_field`, construction can take significant time and consume I/O and storage (including temporary build space). The lock level and whether writes remain available depend on GaussDB 8.1.3 behavior; this has not been measured here. The migration does not use or claim `CREATE INDEX CONCURRENTLY`/online semantics.

Before applying `0013` to a populated instance, the maintainer must review table size/row count, free space, write load, replication/maintenance constraints and a recovery window. Run only in an approved maintenance window after a restorable backup or snapshot is confirmed. If the target cannot tolerate the unverified lock/write impact, stop rather than attempting the revision. Record observed build duration, lock/write impact, resource use, resulting index definition and ledger state in the isolated validation record. Do not drop/rebuild an existing same-name index to make the migration proceed.

## Ledger and authoring rules

1. The ledger must contain exactly one known Alembic revision on the repository's single head. Unknown, empty (except the narrowly verified DWS `apply` recovery below), or multi-row values fail closed; they are never guessed as fresh.
2. Fresh DWS executes the complete canonical `dws.sql`, verifies its schema, and then advances through the revision runner to the *dynamically discovered repository head*. Structural revisions are adopted from the verified baseline; additive seed revisions (`0009`, `0012`, `0014` and `0015`) still execute because the schema baseline does not represent their rows. It does not replay changes already represented by that baseline.
3. Existing DWS executes every missing revision in order. A revision value is persisted only after that revision's post-condition is confirmed. A failed or partially applied revision is never stamped complete.
4. DWS may use a JDBC-specific dialect/runner and per-revision adapter. Each adapter must declare the physical schema, DWS syntax/constraint/distribution policy, retry/partial-state checks, and tests; do not silently skip a revision or maintain the fresh baseline alone. A test asserts that every Alembic revision except `0001_baseline` has a registered DWS adapter.
5. DDL rollback guarantees for DWS 8.1.3 are unverified. Until live validation establishes otherwise, assume DDL may survive rollback: make steps idempotent only when safe, detect partial state, retain the previous ledger, report the revision/error and require explicit repair for conflicts.
6. Revision ledger stamps use a single-row `UPDATE` (or first-row `INSERT`) and read back the resulting value; they do not delete the last known-good row before replacement. If a revision's physical postcondition is verified but ledger update/commit fails, stop before the next revision. A retry re-inspects the schema and adopts the revision if its postcondition is present; it never blindly replays DDL/DML. If the commit acknowledgement is uncertain, the runner proceeds only if a post-rollback read confirms the target revision; otherwise it fails closed.
7. An empty DWS ledger may be recovered by `apply` only when the full current canonical physical schema verifies. This covers a fresh baseline whose DDL committed but initial ledger insert failed. Partial schema, multiple ledger rows and unknown revision strings remain blocked. Other dialects keep their explicit existing-database baseline/stamp flow.
8. Downgrades remain unsupported. Tests use isolated disposable SQLite databases, recording JDBC connections or clearly identified disposable integration schemas. The Agent must not connect to or alter a maintainer production database.

## `status` / `plan` / `apply` / `verify` contract and fault recovery

- `status` is read-only and reports the recorded revision plus the dynamically discovered repository head. Unknown or malformed ledgers fail before any write.
- `plan` is read-only; it inspects each missing revision in order. Once a predecessor is pending, later states that cannot yet be proven are shown as `pending`, not treated as conflicts or as safe to skip.
- `apply` validates the revision path before any stamp, executes only the missing ordered steps, re-reflects each physical postcondition, and stamps that revision before starting the next. Head apply is a no-op for revision DDL/DML, then checks the complete head contract. Revision seeds are keyed by stable natural codes and only missing values are inserted.
- Online DWS `verify` requires the ledger to equal the repository's current head, the canonical physical schema to match, and every registered revision adapter's persistent post-condition to be `APPLIED`. Revision `0008` keeps its exact-match reference backfill as a one-time migration action, separate from its permanent schema/`semantic_state` invariants, because `source_asset_id` and `result_field_id` are nullable by contract. Verification still catches data-only seed drift and constraints not represented by the generic schema parser. A schema that looks current but still records `0005` (or any earlier revision) is not accepted as verified.
- Stamps preserve the existing ledger row using one conditional `UPDATE`; the old row is never deleted before its replacement. The runner reads back the stamp before continuing. A write/commit failure stops immediately: if the old ledger is intact, retry re-inspects the revision and adopts a completed physical postcondition; if the ledger reads as the target after rollback, that exact value is accepted; any empty/unknown/multi-row state fails closed.
- If the initial fresh DWS baseline is physically complete but its first ledger insert failed, `apply` may recover by verifying the complete canonical baseline and stamping `0001_baseline` before replaying the inspection/adoption path. It does not recover a partial baseline or silently stamp an unknown schema. The empty-ledger recovery path is DWS-only.
- DWS 8.1.3 DDL transaction/autocommit, savepoint and rollback semantics have not been measured. Tests model persisted DDL on failure and validate the inspection-based recovery policy; they are not evidence of live server behavior.

## Legacy `0001_baseline` ambiguity audit

### Why `revision = 0001_baseline` is ambiguous

GaussDB/DWS fresh installs always executed the *current* canonical `dws.sql` and stamped only `0001_baseline`. Because `dws.sql` kept absorbing new feature structures, two instances with the same ledger value can have different physical schemas:

```text
instance A: revision=0001_baseline, physical schema ~ early baseline
instance B: revision=0001_baseline, physical schema ~ complete current baseline
```

Git history confirms the released baselines form a *prefix* of the revision chain: each structural revision's `dws.sql` change landed in the same commit that introduced the revision.

| Baseline commit | Release | Baseline change |
|---|---|---|
| `43d6548` | baseline | 24 tables; no RBAC/open-module tables; `p_asset_table.table_name` unique; no indicator semantic columns |
| `7a438a4` | #118 | + `0003` open repository module tables |
| `47f4bf6` | #119 | + `0004` metadata ingestion identity columns/unique |
| `9ac81d4` | #123 | + `0005` RBAC tables |
| `f090887` | #196 | + `0006` field mapping upstream identity |
| `a76521f` | #200 | + `0007` binary status contract |
| `71a8921` | #210 | + `0008` indicator semantic columns/index |
| `2ee912f` | #235 | `0009` is data-only; **no** baseline change; current released semantics were narrowed by #488 to platform-only `UPSTREAM_DB_TYPE` values, with retail Demo rows owned by explicit Demo seed |
| `d37c8b4` | #301 | + `0010` field mapping identity index |
| this Issue | #313 | + `0002` portable filter index in every canonical baseline |
| `973c709` | #317 | + `0011` `p_push_job.freq_desc` widened to `VARCHAR(1000)` in every canonical baseline |
| this Issue | #321 | + `0012` search recommendation table and minimal neutral defaults in every canonical baseline |
| this Issue | #403 | + `0013` non-unique field-mapping `(table_pk, is_deleted)` lookup index in every canonical baseline |
| this Issue | #503 | + `0014` inactive reserved RAG search configuration seed using existing parameter tables; no vector schema or mandatory dependency |
| this Issue | #549 | + `0015` shared LLM usage table in every canonical baseline; migration seeds the inactive default limit and one `GLOBAL` counter row additively |

Consequences:

* `revision == 0001_baseline` never means "replay every later revision"; it means "inspect the physical schema and adopt every revision whose post-condition already holds".
* `0002` is missing from every released baseline, so even a nearly-head legacy instance still needs that one index.
* `0009` is a data-only revision that no schema baseline can represent, so fresh installs and existing upgrades execute its additive platform `UPSTREAM_DB_TYPE` seed; current main's #488 contract excludes retail `UPSTREAM_DEPT` Demo values, which remain the responsibility of an explicit Community Demo seed.
* `0012` represents both a new table and its defaults: canonical current baselines already contain the table, but the adapter still inserts only missing defaults; older instances create the table from canonical DWS DDL before seeding.
* `0014` is a data-only reserved option seed. Both category and item remain inactive (`N`) so generic parameter/common-code paths cannot publish the local index/model configuration; the dedicated admin endpoint is the only supported writer.
* `0015` adds `p_ai_llm_daily_usage` to the canonical baselines and additively seeds the inactive default quota parameter plus a `GLOBAL` usage row. Existing valid limits and counts are preserved; the dedicated audited admin endpoint is the only supported writer for the limit.

### Resolution contract

The runner combines the ledger with physical post-condition inspection:

```text
ledger revision
  + schema post-condition inspection
  -> per-revision action
```

Every adapter returns exactly one of three states:

| State | Meaning | Runner action |
|---|---|---|
| `APPLIED` | the complete post-condition already exists | adopt; normalize the ledger only |
| `NOT_APPLIED` | the revision did not run, or only its documented, provably idempotent and non-destructive completion is missing | execute the adapter |
| `CONFLICT` | the observed state is neither the pre-condition nor the post-condition | fail closed; never guess, delete or rebuild |

After `NOT_APPLIED` execution the adapter is inspected again; the ledger advances only after the post-condition is confirmed. If a revision fails, the ledger stays at the last fully confirmed revision and the next run re-inspects the physical state.

### Revision state matrix

| Revision | Expected post-condition | Detectable? | Safe to skip when satisfied? | Partial state possible? | Repair strategy |
|---|---|---|---|---|---|
| `0002_portable_asset_filter` | non-unique `(layer_code, domain_code)` index on `p_asset_table` | yes: index reflection | yes | only a same-name/wrong-definition index, which is a conflict | create/drop the index explicitly so it matches the definition |
| `0003_open_repository_modules` | all 12 open-module tables exist | yes: table reflection | yes | yes (interrupted create) | complete or drop the partial table set explicitly; never auto-rebuild |
| `0004_metadata_ingestion_identity` | 6 asset identity columns + `UNIQUE(source_key, asset_type, external_id)` + 3 lineage columns; `UNIQUE(table_name)` gone | yes: column/unique reflection | yes | yes, but only two documented safely-completable shapes: (a) legacy asset side with new lineage columns from the canonical `0003` adapter; (b) new asset side with additive lineage columns pending | any other mix is a conflict; complete/revert the asset identity contract explicitly |
| `0005_rbac_persistence` | 3 RBAC tables with expected columns + `idx_p_role_permission_permission` | yes: table/column/index reflection | yes | yes (partial table set or missing index) | complete or drop the partial RBAC table set explicitly |
| `0006_field_mapping_upstream_id` | `upstream_system_id` NOT NULL, backfilled rows, unique `(upstream_system_id, source_table_name)` (or its `0010` successor index) | yes: column/nullability/index reflection + pure backfill plan | yes | backfill is planned before any write; ambiguous/duplicate data is a conflict, never a guess | fix `p_upstream_system`/`upstream_system_id` explicitly, or resolve duplicate mapping keys |
| `0007_binary_status_contract` | default `enabled`, canonical `status_code IN ('enabled','disabled')` check, no `active`/`draft` rows | yes: column default + check catalog + row scan | yes | convergent: rows are normalized and non-canonical status checks replaced; unknown status values are a conflict | normalize unsupported status values explicitly |
| `0008_indicator_semantic_contract` | 4 semantic columns + `idx_p_indicator_semantic_ref`; initial exact-match reference backfill is one-time | yes: column/index reflection and separate migration-data plan | yes | partial columns/index are a conflict; initial NULL-only reference backfill is resumable while pending, but nullable references may legitimately remain NULL after migration | complete the schema/index or explicitly repair the pending initial migration; never treat later NULL references as drift |
| `0009_upstream_option_contract` | platform `UPSTREAM_DB_TYPE` category and all required technical items exist | yes: data query by stable code | yes | additive by construction: missing platform rows are safe to complete; retail Demo `UPSTREAM_DEPT` rows are outside this revision | none required; existing/customized technical rows and all pre-existing department/history rows are never overwritten or deleted |
| `0010_field_mapping_identity` | obsolete `idx_p_field_mapping_table_uk_01` gone, five-column non-unique `idx_p_field_mapping_table_identity` present, no other source-only unique key | yes: index/unique reflection | yes | obsolete + identity together, or neither, is a conflict | remove the obsolete source-only unique index explicitly before retrying |
| `0011_push_job_freq_desc_capacity` | `p_push_job.freq_desc` is text with capacity >= 1000 (or unlimited) | yes: column type reflection | yes | only a recognized text type < 1000 is pending; an unrecognized type is a conflict | widen `freq_desc` to `VARCHAR(1000)`; never truncate or rewrite data |
| `0012_search_hot_keywords` | canonical `p_search_hot_keyword` columns/types/nullability/defaults, PK, `UNIQUE(keyword,category)`, non-empty keyword check and all neutral defaults | yes: table/column/default/PK/unique reflection + `pg_constraint` check query + seed query | yes | absent table or missing default subset is additive; mismatched shape, check or default is a conflict | create the table from canonical DWS baseline DDL if absent, then insert only missing `(keyword, category)` defaults |
| `0013_field_filter_index` | non-unique `(table_pk, is_deleted)` index on `p_field_mapping_field` | yes: index reflection | yes | absent index is pending; same-name index with different columns or uniqueness is a conflict | create the index explicitly after verifying the table exists; never drop or replace an existing index |
| `0014_rag_search_config` | reserved RAG config category/item exist and both are inactive | yes: category/item row query | yes | missing rows are additive; duplicate, active or mismatched-name rows are a conflict | insert only missing reserved rows; never rewrite customized config or expose/activate it through generic parameter APIs |
| `0015_ai_llm_daily_quota` | canonical usage table exists; inactive quota category/item and one valid `GLOBAL` usage row exist | yes: schema reflection + config/usage row queries | yes | missing table/seed rows are additive; wrong table shape, duplicate/invalid config or noncanonical usage is a conflict | create only from canonical DWS DDL and insert only missing reserved rows; preserve valid configured limits and counts; do not expose through generic parameter APIs |
| `0016_root_example` | nullable `VARCHAR(2000)` `p_root_item.root_example` column | yes: column type/nullability reflection | yes | absent column is additive; absent root table or incompatible type/nullability is a conflict | add the nullable column only; preserve all existing root values |
| `0017_indicator_source_lineage` | caliber text columns and source table/index match the canonical schema | yes: legacy stable IDs are copied idempotently when no active pair exists | yes | missing objects are additive; an incompatible existing column/table/index is a conflict | preserve legacy values and append source rows only; rollback application code while retaining schema and relation rows |
| `0018_lineage_impact_index` | Inspect the ordered, non-unique index on `p_lineage_edge(snapshot_id, kind_code, source_node_id, edge_id)`. | yes | Create if absent. A conflicting definition stops migration. | Existing facts stay intact. |

### DWS-specific constraints encoded by the adapters

* **Timestamp default reflection is dialect- and type-specific.** For GaussDB timestamp columns only, catalog `pg_systimestamp()` normalizes to the canonical `CURRENT_TIMESTAMP`. Missing defaults and non-equivalent expressions remain drift; in particular, `p_system.system_abbr` is not exempted. Regression tests cover every timestamp default in the current DWS baseline and strict missing-default detection.
* **Preserve-only external table.** DWS deployments may contain the noncanonical `p_recv_ops_mapping` history table. It is excluded only from the extra-table drift check, never from the canonical baseline; revisions do not read/write/drop it. Other unknown `p_` tables remain drift and prevent head verification.
* **No physical foreign keys.** DWS does not support them; `0006` records the upstream relation as a logical `upstream_system_id` column + unique index only, matching the canonical `dws.sql` policy from #303.
* **No `CREATE INDEX IF NOT EXISTS`.** The adapters inspect the index first and then emit plain `CREATE INDEX` (GaussDB 8.1.3 rejects `IF NOT EXISTS`, see #304).
* **Distribution clauses are preserved** by creating missing `0003`/`0005` tables from the canonical baseline statements instead of duplicating historical DDL.
* **`0009` seeds only missing platform `UPSTREAM_DB_TYPE` codes**; it never inserts retail Demo department rows and never overwrites/deletes existing customized or historical codes. The explicit Demo seed owns the complete retail department sample.
* **`0012` creates from canonical DWS DDL and seeds only missing `(keyword, category)` rows**; existing keywords, enabled state, sort order, IDs, and custom rows are never overwritten.
* **`0013` adds only a non-unique field lookup index**; existing mapping rows are untouched, and an unexpected same-name index is rejected rather than replaced.
* **`0014` adds only an inactive reserved parameter seed**; it does not create a vector table, enable RAG, expose local paths via common codes, or change search behavior. Both rows must stay inactive; configuration is writable only through the permission-protected system endpoint.
* **`0015` adds the shared daily LLM usage table and inactive quota setting additively**; it preserves valid custom limits and usage values, rejects malformed/duplicate state, and exposes writes only through the audited, permission-protected system endpoint. No live GaussDB/DWS execution has been performed for this revision.
* **`0016_root_example` adds one nullable word-root example column; `0017_indicator_source_lineage` adds formula/SQL documentation and multi-source identity rows additively**; the one-time lineage copy retains legacy stable IDs, does not invent formulas, and does not remove existing associations. Rollback is forward-only so application rollback cannot erase source rows written after upgrade. No live GaussDB/DWS execution has been performed for these revisions.
* **Check-constraint detection for `0007` and `0012`** uses `pg_constraint` + `pg_get_constraintdef`; both target-table queries are part of the maintainer's real-DWS validation checklist.
* **DDL transactionality is assumed unsafe.** The runner commits each revision only after its post-condition is confirmed; if DWS auto-commits DDL, an interrupted revision is re-inspected and either safely resumed or reported as a conflict.

## 血缘审计

0020_lineage_audit 在 0019 后新增两张独立表及授权范围、来源和实体索引。DWS 已做离线检查，真实服务 NOT RUN。[契约与使用说明](../../docs/lineage-audit.md)

## 手工码表治理

`0023_manual_governance` 使用复制分布的治理登记和标准版次表，按 baseline 反射主键、可空列、唯一约束和查找索引。适配器仅补齐缺失对象，既有约束冲突会停止升级。离线验证与模拟适配器覆盖新装、增量和重复应用。真实 DWS JDBC 实例仍需按维护者矩阵核验唯一约束、行锁及并发写入。

## `0024_reference_candidates`

此增量由 JDBC 适配器从 canonical DWS SQL 创建五张治理表。配置表采用复制分布，发布和绑定按批次键分布，决策和证据按候选键分布。适配器核对列、主键和索引后采纳。试点运行时使用配置行的更新锁协调对账准入、确认及撤销。离线和 Fake JDBC 支持迁移结构及重试验证，目标 DWS 的锁、审计原子性和运行时权威数据回放需在实际实例验证。

## `0025_mapping_reference`

JDBC 增量适配复用治理表的结构与索引检查，按 reference_id 分布。离线 canonical SQL 和 Fake JDBC 覆盖结构契约，实际 DWS 的事务和并发由目标环境验收。

## `0026_asset_field_lookup`

JDBC 适配器检查 `p_asset_field(asset_id, is_deleted)` 的有序键、非唯一性、访问方法及索引状态。可复用异名普通 B-tree 的相同前缀。规范名被其他表的索引、非索引对象或不兼容定义占用时停止升级。建索引后复核，再推进版本。真实实例上的目录查询、写入阻塞和执行计划仍为 **NOT RUN**，验证步骤见 [DWS 核验清单](REAL_DWS_VALIDATION.md)。

## `0027_governance_todos`

治理待办、资产关联和历史表均按 `todo_id` 做 HASH 分布。两张子表与待办的关系由服务维护，适配器不创建物理外键。JDBC 增量检查列、主键、唯一约束和索引，补齐缺少的表和普通索引。遇到结构冲突会停止，迁移记录保留在上一个已确认版本。

离线检查和模拟 JDBC 测试覆盖安装、重试和冲突。在目标 DWS 验收时，另行核对同一待办并发提交只成功一次、写审计失败时事务回滚，以及资产删除后的分页和导出过滤。回退应用保留新增表。参见[部署步骤](../../DEPLOYMENT.md#5-database-migration)。

## `0028_indicator_source_field`

JDBC 适配器核对 `p_indicator_source(source_asset_id, source_field_id)`，复用 0026 的普通非唯一 B-tree 前缀和同名冲突规则。早期增量在缺表时仅安装当时的来源顺序索引，新增查找索引由 0028 独立核验、创建或采纳。保留原有分布键和按指标排序的索引。回退应用保留新增索引。离线与模拟 JDBC 已覆盖，真实 DWS **NOT RUN**。实例验证见[核验清单](REAL_DWS_VALIDATION.md#0028_indicator_source_field-preflight)。

## `0029_push_audit_capacity`

此版本仅 MySQL 变更物理容量。DWS 适配器逐一核对 `p_push_change_log.before_json`、`after_json` 与 `p_operation_log.request_params` 均为可空 `TEXT`。满足即采纳，不执行变更列的 DDL。缺列、类型或可空性不同会阻断迁移。完成全库核验后再推进到目标版本，应用回退保留原列和记录。

## `0030_catalog_write_capacity`

DWS 基线已经使用 `TEXT`。`p_report_asset.related_tables_json`、`related_indicators_json` 要求非空且默认值为空数组。`p_indicator_item.caliber_sql` 与 `p_indicator_change_log.before_json`、`after_json` 要求可空且无默认值。五列均匹配才采纳，缺表、缺列或定义不符时报告冲突。适配器不执行扩容 DDL。按[真库预检](REAL_DWS_VALIDATION.md#0030_catalog_write_capacity-preflight)核对实际环境。

## `0031_health_reports`

资产绑定和体检报告分别按 `binding_id` 和 `report_id` 做 HASH 分布。发现明细同时关联这两类对象，跟踪表同时约束问题键与待办，回执按请求去重并关联报告。这三张表使用复制分布。明细保留与报告一致的检查时间，按 `(finding_key, checked_at, report_id)` 建索引以查询最近一次发现。六条新增关系由应用维护，见[逻辑关系检查](../../docs/dws/app-dws-healthcheck.sql)。JDBC 增量检查列、主键、唯一约束和索引。缺失表或普通索引可重试补齐，冲突则阻止版本推进。

离线基线和模拟 JDBC 测试覆盖新装、增量、部分安装、冲突与重复执行。真实 DWS 仍需核对唯一约束、复制开销、索引计划和事务一致性。迁移不启用机器写入。回退按[部署手册](../../DEPLOYMENT.md#5-database-migration)在隔离副本恢复并验证。

## `0032_account_activity`

`p_account_activity` 按账号 ID 做 `DISTRIBUTE BY HASH (user_id)`，复合主键包含分布键。用户表沿用复制分布，新增 `session_version INTEGER NOT NULL DEFAULT 0`。JDBC 适配器先核对活动表的列、主键、唯一约束和账号版本列，缺哪一项就补哪一项。缺少原用户表或已有定义冲突会中止，保留原迁移记录。原有用户和已写入的会话版本不会被覆盖。

离线验证及模拟 JDBC 测试覆盖补齐、采纳、冲突与重复应用。目标 DWS 上的 DDL、账号写入并发和事务仍需按[实际环境验证](REAL_DWS_VALIDATION.md#0032_account_activity-preflight)执行。

## `0033_ai_credentials`

`p_ai_credential` 使用 `DISTRIBUTE BY REPLICATION`。按 `kind` 主键保存每类服务的一条密文，迁移不写入数据。模拟 JDBC 测试覆盖新建空表、采纳已有结构、冲突中止及重复执行。在目标 DWS 上按[实际环境验证](REAL_DWS_VALIDATION.md#0033_ai_credentials-preflight)核验部署权限和事务。保留凭据表，避免在诊断日志或导出中包含字段值。

## `0034_upstream_interval`

保留 `p_upstream_system` 的分布方式。JDBC 适配器按 DWS 基线检查可空的 `unload_interval_minutes BIGINT` 和两个 `VARCHAR(5)` 时刻列 `unload_start_time`、`unload_end_time`。已有结构完全一致时直接采纳，部分缺失时仅补列，定义冲突时停止。不修改原有固定时点。离线和模拟 JDBC 校验之外，目标库按[实际环境验证](REAL_DWS_VALIDATION.md#0034_upstream_interval-preflight)核对。

## `0035_log_filters`

沿用 `p_operation_log` 的 `HASH (id)` 分布，检查[四个日志索引](../schema/README.md#操作日志检索)后只创建缺失项。适配器对首列比对 `pg_index.indcollation[0]` 和 `pg_attribute.attcollation`，按 `indkey` 顺序解析 JDBC 返回的 `indoption`。时间与编号的标志同时为 0 或同时为 3 才采纳已有时序索引。缺少顺序证据时不能据此跳过建索引。同名冲突会阻止写入迁移版本。

上线前在目标版本隔离库执行[实际环境验证](REAL_DWS_VALIDATION.md#0035_log_filters-preflight)，核对系统目录、键长、按账号查询、精确计数与跨节点排序。离线检查、模拟数据库与 PostgreSQL JDBC 对照均不能代替 DWS 实机验证。

## `0036_lineage_clock`

保留快照表的复制分布和边表的 `HASH (snapshot_id)` 分布。适配器先检查[两个发布时刻列及状态索引](../schema/README.md#血缘发布时刻与活动快照)。两表都要求可空、无默认值、微秒精度的无时区时间戳。已有列的类型或精度无法确认时停止。兼容前导键可复用，缺项按表补齐，完成后重新反射再登记。旧行保持原值。

在目标版本执行[原生验证](REAL_DWS_VALIDATION.md#0036_lineage_clock-preflight)，关注复制表索引、DDL 锁、驱动微秒绑定和跨节点时间排序。回退应用保留新增对象和迁移记录。
