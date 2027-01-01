# Real GaussDB/DWS 8.1.3 validation record

**Status: NOT RUN.** The Agent has not connected to a maintainer DWS instance. Do not treat this checklist as evidence of a successful live migration. This is a separate Issue #313 acceptance gate and must be completed by the maintainer against the finalized PR candidate before merge/closure, using an authorized disposable schema or an approved backup/recovery window.

Record only profile names and results here; never add credentials, JDBC URLs, hostnames, user names, or production data.

## Preconditions

- Confirm GaussDB/DWS version is 8.1.3 and the configured profile points to the intended physical schema.
- Confirm maintenance window, application quiescence, backup/snapshot, restore procedure, available disk, and that no Agent is using this database.
- Confirm schema metadata preflight passes both stages: all six metadata SQL queries execute/fetch, and semantic reflection normalizes catalog values and builds a non-empty `SchemaModel`:

  ```sh
  python backend/scripts/dws_verify_metadata_preflight.py --profile <profile>
  ```

  A SQL-only PASS is insufficient. Before any write-capable migration command, capture the read-only `status` and `plan` output and stop for maintainer review of each revision action.

- For an empty schema only, also run the DWS baseline preflight. It refuses non-empty schemas and rolls back its probes:

  ```sh
  python backend/scripts/dws_schema_preflight.py --profile <profile>
  ```

- Do not run fresh-install preflight against an existing deployment. Do not create/drop schemas as part of this checklist unless the maintainer has explicitly designated an isolated disposable target.
- The runner uses the same read-only metadata queries as the preflight plus a check-constraint query used by revisions `0007` and `0012`:

  ```sql
  SELECT c.conname, pg_get_constraintdef(c.oid)
  FROM pg_constraint c
  JOIN pg_class t ON t.oid = c.conrelid
  JOIN pg_namespace n ON n.oid = t.relnamespace
  WHERE n.nspname = ? AND t.relname = ? AND c.contype = 'c'
  ORDER BY c.conname
  ```

  Confirm this query executes on 8.1.3 for both `p_manual_code_table` (`0007`) and `p_search_hot_keyword` (`0012`). If it does not, the corresponding revision must fail closed and its adapter needs a DWS-specific check-constraint reflection before the runner is accepted.

## Legacy `0001_baseline` note

`revision = 0001_baseline` does not mean the schema is old. Released `dws.sql` baselines form a prefix of the revision chain, so the runner inspects the physical schema and adopts every satisfied revision before executing anything. When preparing a controlled legacy snapshot, construct it from a known released baseline (for example, the 0001-era schema) and record which structures it contains; do not assume the ledger value alone describes it. See `DWS_MIGRATION_COMPATIBILITY.md` for the per-revision post-conditions.

## `0013` large-table index preflight

When `0013_field_filter_index` must build its non-unique index on a populated `p_field_mapping_field`, treat it as a potentially high-impact operation: index construction reads the table and can consume significant I/O, storage/temporary space and elapsed time. GaussDB 8.1.3 lock duration and write availability have **NOT RUN** in this validation; do not assume online or concurrent index-build semantics.

Before approving the `0013` action, record the table row count/size, available storage, write workload, backup/snapshot and recovery plan, and the approved maintenance window. The maintainer must confirm the unverified lock/write impact is acceptable. If not, stop; do not run the revision or try to drop/replace an existing index. In an authorized isolated validation copy, record build duration, observed lock/write impact, resource use, resulting index definition and ledger before/after.

## `0026_asset_field_lookup` preflight

On a disposable copy, confirm the metadata preflight includes `relation names`. Check that the catalog reports index validity, readiness, access method and the ordered key vector. Allow for disk space and possible write blocking during construction. Verify the recovery plan and maintenance window before applying changes.

Test an absent index, a valid non-unique B-tree with the same leading keys under another name, and a conflicting canonical name separately. The first case should build `idx_p_asset_field_active`, the second should reuse the existing index and the third should stop before advancing the ledger. Compare active field counts and the plan for a deep summary page. Repeat the apply and confirm no additional DDL.

## `0028_indicator_source_field` preflight

Repeat the preceding metadata, backup, locking and adoption checks for `idx_p_indicator_source_field` on `p_indicator_source(source_asset_id, source_field_id)`. Test upgrading from 0027 and an older database without the source table. Confirm the source order index survives. Compare the plan and counts for deleted fields when many source rows share an asset. Check that multiple references to a single field produce one diagnostic count. Measure per-node index space and write cost. Record the server build, transaction results and repeat application before deployment.

## `0029_push_audit_capacity` preflight

On a restored copy, verify that both JSON columns of `p_push_change_log` and `p_operation_log.request_params` are nullable `TEXT`. Require adoption without physical DDL and a clean repeat. Confirm a multibyte push replacement larger than 64 KiB retains complete changes and a redacted operation audit. Verify that a failed batch rolls back both data and audit changes.

## `0030_catalog_write_capacity` preflight

On a restored copy, confirm both report reference columns are non-null `TEXT` with an empty array default. Check `p_indicator_item.caliber_sql` and both JSON columns in `p_indicator_change_log` are nullable `TEXT` without defaults. Require adoption with no physical DDL. Compare existing values, rerun apply and verify, then test a multi-source update and read both history snapshots. A missing or incompatible column must stop adoption before the ledger advances.

## `0032_account_activity` preflight

Upgrade a restored 0031 instance. Confirm health reports and task links survive the upgrade. Confirm existing users start at session version zero and the activity table distributes by `user_id`. Exercise two accounts saving the same asset, concurrent visits to the same account, and a notification becoming unread on a task update. Confirm password change and password notice commit together and invalidate the old session. Reapply and verify without resetting session versions or read receipts. On a disposable copy, confirm that an incompatible column or primary key blocks the ledger advance.

## `0033_ai_credentials` preflight

Upgrade a restored 0032 instance with no provider credentials. Confirm the new table uses replication, a `kind` primary key and a non-null `TEXT` ciphertext column. Verify the empty table before configuring synthetic LLM and RAG credentials against isolated fixtures. Reapply and verify. Confirm both connections still work without logging stored values. On a separate disposable copy, confirm that an incompatible column or primary key stops the upgrade at 0032.

## `0034_upstream_interval` preflight

Use an isolated 0033 restore with fixed times. Capture their count and values. Review `plan`, then run `apply`, `verify` and a second `apply`. Verify the second apply makes no changes, the three optional columns are NULL and all original times remain intact. Switch a test system to 08:00–22:00 every 10 minutes. Confirm 84 planned times and no stored child times. Test legacy PUT, search, concurrent edits and an explicit return to fixed times. On separate copies check partial DDL recovery and rejection of an incompatible interval column. Rehearse restoration with the 0033 tools before rollout.

## `0035_log_filters` preflight

Use a disposable 0034 restore and the target DWS JDBC driver. Run the six metadata checks. Verify that the first key and collation use slot zero and that `indoption` identifies the order of both time and ID. Test ascending and descending keys, mixed directions, an incompatible collation, a covering alias, a partially installed set and a conflicting reserved name. A conflict must stop before any new index or ledger change.

Review `plan`, apply the migration, run `verify` and repeat `apply`. Verify the original data and hash distribution. Exercise inserts with both 512-character keys filled with four-byte characters. Check query plans, lock time, storage, insert cost and driver bindings for time bounds. Compare exact totals and page IDs for site and personal scopes, including tied timestamps, empty pages and a sparse keyword. Check object and replay lookups. Rehearse backup restoration before rollout.

## `0036_lineage_clock` preflight

On an isolated 0035 restore, run all six catalog checks with the target DWS driver. Verify timestamp precision, the lookup key and collation, replicated snapshots and hash-distributed edges. Compare the plan for a single active row in a large inactive history before and after upgrading. Record index space, switch costs and DDL lock time.

Exercise fresh installation, a partial upgrade, a compatible covering index and conflicting definitions on separate copies. Check the ledger, repeat apply and confirm that legacy rows remain unchanged. Publish timestamps with an offset and one microsecond apart. Check independent edge times, evidence pairing and an application rollback with the extra objects retained.

## 0037 to 0039 preflight

Use an isolated 0036 restore with synthetic admissions and decisions. Check all six catalog queries and schema normalization with the target driver. Compare the plans for a single pair under a high fan-out source and for the first and last candidate pages. Record data redistribution, index space, lock duration, directory rebuild time and write costs. Verify replication of the directory header and hash distribution by candidate key for both detail tables.

Exercise a fresh install, an interrupted apply, an equivalent index and a conflicting name on separate copies. Check the ledger, repeat apply and verify the directory counts. Test a concurrent review and release under repeatable read, including a forced serialization abort. Compare evidence revisions, scope, conflicts and prior decisions before and after migration. Retain the new objects during an application rollback, admit a late release on the older writer and exercise recovery with apply and verify.

## GaussDB timestamp default normalization check

1. Use a restorable non-production validation copy with a valid DWS baseline and ledger. Confirm the profile's physical schema is the intended `dap` schema; do not probe other business schemas.
2. Run `dws_verify_metadata_preflight.py --profile <profile>` and require all six catalog queries plus `SchemaModel normalization` to pass.
3. Run `schema_migrate.py verify --profile <profile>` and require `verify=ok`. Confirm catalog defaults reported as `pg_systimestamp()` for timestamp columns compare equal to canonical `CURRENT_TIMESTAMP`; the check must not suppress unrelated missing or different defaults.
4. On a separate disposable copy only, remove the default from `p_system.system_abbr` using the DBA-approved GaussDB procedure. Run `verify` and require a non-zero result identifying `default.system_abbr` as drift. Restore that copy and confirm `verify=ok` again. Never alter the real validation schema for this negative control.
5. Record the repository SHA, profile name (not connection details), DWS version, schema name only if approved for internal notes, command exit status and redacted mismatch summary.

## Scenario 1 — fresh install (isolated empty schema)

1. Confirm the target schema exists and contains no application tables; capture the preflight report.
2. Run `schema_migrate.py status --profile <profile>` and confirm the result is unmanaged (and prints the repository head).
3. Run `schema_migrate.py plan --profile <profile>` and review the baseline + `after-baseline` actions.
4. Run `schema_migrate.py apply --profile <profile>`. The CLI executes the canonical baseline, verifies it, records `0001_baseline`, then adopts satisfied structural revisions, applies additive data seeds (`0009`, `0012`, `0014`, `0015`), adds the nullable `p_root_item.root_example` column in `0016_root_example`, and applies `0017_indicator_source_lineage` formula/SQL columns plus stable-ID source backfill until the ledger reaches the dynamically discovered repository head. `0014` stores only a reserved, inactive RAG settings row in existing parameter tables; `0015` seeds the inactive quota setting and a `GLOBAL` usage row without overwriting existing valid values. Retail `UPSTREAM_DEPT` values are excluded from ordinary migration and require the separate explicit Community Demo seed.
5. Run `schema_migrate.py status --profile <profile>` and confirm it reports the repository's current logical head, not `0001_baseline`.
6. Run `schema_migrate.py verify --profile <profile>`; require `verify=ok`. This checks the physical baseline, exact ledger head, and every registered revision post-condition (including data-only seeds and check constraints).
7. Confirm ordinary migration initialized RBAC/default menus and the platform `UPSTREAM_DB_TYPE` options; a fresh schema migration must not create retail `UPSTREAM_DEPT` Demo rows. If validating Community Demo, apply its separate explicit seed as an opt-in and verify the complete fictional retail department set. Repeat ordinary `apply` and verify it is a no-op for the ledger and adds no duplicate technical seed rows.
8. Record DWS version (not host/user), profile schema name only if approved for internal notes, repository SHA, command exit status, logical revision, and row/table-count evidence.

## Scenario 2 — existing legacy `0001_baseline` upgrade (controlled snapshot)

1. Use a restorable copy or a disposable schema created from a released legacy baseline. Do not use a production schema without an approved backup/recovery window.
2. Capture `status` (likely `0001_baseline`) and the read-only DWS metadata preflight.
3. Run `plan`; review every action. A nearly-head instance must show `adopt` for satisfied revisions, `apply` for `0002_portable_asset_filter` / `0013_field_filter_index` / `0026_asset_field_lookup` when the corresponding index is absent and no permitted equivalent exists, and `apply` for `0009`, `0012`, `0014` or `0015` only when their additive rows/table are missing; `0016_root_example` applies only when its nullable example column is absent, while `0017_indicator_source_lineage` applies only when its nullable documentation columns, source table, or lookup index are absent.
4. Capture representative business-row counts and stable primary keys for field mappings, indicators, assets/fields, manual code values, upstream systems and upstream options. Protect or anonymize data in retained evidence.
5. Run `apply` once. Require each revision to be reflected in the ledger only after its post-condition is confirmed. On any error, stop; capture the failed revision/step and current ledger, and do not blindly rerun or repair the schema. A `CONFLICT` message lists the revision, observed state, why it is unsafe and the possible repairs.
6. Run `status` and `verify`; require repository head and `verify=ok`.
7. Recheck representative row counts, primary keys, backfilled `upstream_system_id`/`source_asset_id`/`result_field_id` values, new fields, indexes/constraints, RBAC and menus. Confirm business rows and existing historical `UPSTREAM_DEPT` values were preserved; `0009` adds only missing platform `UPSTREAM_DB_TYPE` values, `0012` does not duplicate or overwrite customized search-hot-keyword rows, `0014` leaves exactly one inactive reserved RAG config category/item, and `0015` preserves a valid quota setting/count and ensures one `GLOBAL` usage row. If `p_recv_ops_mapping` exists, confirm its records are unchanged and no migration DDL/DML targets it; other unknown application tables must still make head verification fail closed. No historical department rows may be deleted as part of this audit fix.
8. Confirm the physical metadata that the runner relies on:
   * columns: `p_asset_table` identity columns, `p_lineage_snapshot` ingestion columns, `p_indicator_item` semantic columns, `p_push_job.freq_desc` at `VARCHAR(1000)` (revision `0011`), and `p_search_hot_keyword` with its category-scoped uniqueness (revision `0012`);
   * indexes: `idx_p_asset_table_filter`, `idx_p_indicator_semantic_ref`, `idx_p_field_mapping_table_identity`, and the absence of `idx_p_field_mapping_table_uk_01`;
   * constraints: `UNIQUE(source_key, asset_type, external_id)` on `p_asset_table`, no `UNIQUE(table_name)`, the `status_code IN ('enabled','disabled')` check on `p_manual_code_table`, and `UNIQUE(keyword, category)` on `p_search_hot_keyword`;
   * logical relationships: `p_field_mapping_table.upstream_system_id` references an existing `p_upstream_system.system_pk` (no physical FK on DWS);
   * parameter settings: one `RAG_SEARCH_CONFIG/DEFAULT` row with category and item both inactive (`N`), absent from generic parameter-list and public common-code responses; one inactive AI quota setting and one valid `GLOBAL` usage row;
   * ledger: exactly one row, equal to the repository head.
9. Run `apply` a second time, then `status` and `verify`; require no revision changes and no duplicate data (Scenario 5).

## Scenario 3 — existing revision `0005_rbac_persistence` upgrade

1. Restore a disposable copy captured at a known logical `0005_rbac_persistence` state; do not manufacture it by deleting tables from a real instance. Confirm `status` reports `0005_rbac_persistence` and review the read-only plan from `0006` onward.
2. Capture counts and stable primary keys for field mappings, assets, indicators, manual code rows, upstream systems/options, and RBAC rows. Include at least one unambiguous field mapping suitable for the `0006` backfill.
3. Apply once. Require strict order `0006` → ... → the dynamically discovered current repository head; record each result. Stop on any conflict/error.
4. Verify head and schema. Confirm old PKs/business values remain, `upstream_system_id` backfill matches its upstream system, old status values are normalized without row loss, and the additive `0009` / `0012` seeds appear once. Existing indicators are backfilled only when their exact unique match exists; this one-time backfill is not a permanent requirement for future indicator writes to populate nullable references.
5. Repeat `apply`; require no duplicate codes/recommendations and unchanged business rows.

## Scenario 4 — existing revision `0009_upstream_option_contract` upgrade

1. Restore a disposable copy captured at `0009`; confirm `status` reports that exact revision and review the plan through the dynamically discovered current head.
2. Record field-mapping IDs/rows, the `freq_desc` declared type and representative multibyte values, existing search recommendations including custom/disabled rows, and code option rows.
3. Apply; require ordered revisions from `0010` through the current head, removal of the obsolete unique index, creation of the five-column identity index, `freq_desc` capacity ≥1000, and only missing search/configuration/quota defaults added.
4. Compare old values, IDs, and counts. Repeat apply and require no new rows or other mutations.

## Scenario 5 — repeat apply at head

1. Run `schema_migrate.py apply --profile <profile>` again.
2. Require `applied=-`, no revision change, no revision DDL/DML and no duplicate seed rows; `status` must report head and `verify` must remain `ok`.

## Scenario 6 — metadata and ledger confirmation

1. Re-run the read-only metadata preflight; all six metadata SQL queries and semantic `SchemaModel` normalization must pass. Also run the `pg_constraint` check query above for both `0007` and `0012`.
2. Compare reflected columns/indexes/constraints and revision-specific post-conditions against `schema_migrate.py verify`; require `verify=ok`. The command checks every adapter, including data-only seeds and the `0007`/`0012` check constraints.
3. Confirm the `alembic_version` table contains exactly one row equal to the repository head.
4. Record the DWS DDL/transaction observations: whether a failed `ALTER TABLE`/`CREATE INDEX` auto-committed, and whether the ledger stayed at the previous revision (the runner design assumes DDL may auto-commit).

## Scenario 7 — unknown revision and failure/recovery (disposable copy only)

Never inject a failure into production or an instance with unbacked business data. Use a restorable copy and a JDBC test harness that injects failures at the client boundary; do not change production grants, create speculative triggers, or manually drop application objects.

### Unknown revision

- On a disposable copy, preserve a backup, replace its ledger value with a sentinel such as `9999_unknown`, then run `status`, `plan`, `apply`, and `verify`.
- Require every command to fail closed before schema/data mutation; preserve the unknown ledger value and compare schema/data snapshots.
- Discard/restore only the explicitly disposable copy after capturing evidence.

### Partial revision execution

- Inject failure during an explicitly selected adapter step on a disposable copy (for example, `0008` after its additive columns/index but during the NULL-only backfill).
- Record the prior ledger, durable DDL/DML observed after reconnect, failed statement, transaction/autocommit behavior, row counts and PKs.
- Require ledger to remain at the last fully completed revision. Retry only if the adapter classifies the observed state as safely completable; otherwise require its conflict message and documented manual repair. Never expect generic rollback to undo DWS DDL.

### Ledger write failure after verified DDL

- Intercept and fail one revision-ledger `UPDATE` after an adapter's DDL has succeeded and its postcondition has been reflected; do not break the separate disposable schema's DDL or alter its grants.
- Require the command to stop before the next revision and retain the previous ledger value. Reconnect and inspect the ledger and physical object. Retry `apply`; it must adopt the already-completed revision rather than replay its DDL, then continue in order.
- Separately test fresh-baseline ledger `INSERT` failure. If the canonical baseline is complete, retry may recover only after full physical verification; if a column/table is missing, retry must fail closed and not stamp `0001`.

### Transaction observations and completion

- Record whether DDL was transactionally rolled back, auto-committed, or left partial; whether DML rollback/savepoints work for the tested statements; and whether a failed commit acknowledgement leaves the old or target ledger on a fresh connection. Do not infer PostgreSQL behavior.
- Restore the disposable copy and run the normal upgrade from its known starting revision. Verify head, repeat-apply no-op, old data/PK preservation, and no duplicate seeds.

## Scenario 8 — `0011` upgrade with valid unlinked indicator references

1. Use an authorized disposable/restorable schema recorded at `0011_push_job_freq_desc_capacity`, with the `0008` structure and one-time migration already complete.
2. Through the supported application path, create an indicator whose legacy table/field names resolve uniquely, while leaving `source_asset_id` and `result_field_id` NULL. Do not change column nullability or weaken the schema contract.
3. Capture the indicator row and ledger, run read-only `plan`, then `apply` from `0011` to the exact candidate repository head.
4. Require head `verify=ok`; confirm the row's two references remain NULL, `semantic_state` remains valid, no other row/seed is duplicated, and the ledger reaches head only after all later revisions pass.
5. Repeat `apply` and `verify`; require no DDL/DML replay and the same nullable references. Record the repository SHA and all outputs with sensitive data redacted.

## Evidence

| Scenario | Repository SHA | DWS 8.1.3 confirmed | `status` before → after | `plan` | `apply` | `verify` | Repeat | Data preservation | Result / notes |
|---|---|---|---|---|---|---|---|---|---|
| Scenario 1 fresh install | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | Pending maintainer validation |
| Scenario 2 legacy `0001_baseline` upgrade | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | Pending maintainer validation |
| Scenario 3 legacy `0005` upgrade | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | Pending maintainer validation |
| Scenario 4 legacy `0009` upgrade | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | Pending maintainer validation |
| Scenario 5 repeat apply at head | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | Pending maintainer validation |
| Scenario 6 metadata + `0007`/`0012` check queries | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | Pending maintainer validation |
| Scenario 7 unknown revision / partial revision / ledger write failure | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | Pending isolated fault-injection validation |
| Scenario 8 `0011` upgrade with valid unlinked references | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | Pending maintainer validation on isolated DWS 8.1.3 |
