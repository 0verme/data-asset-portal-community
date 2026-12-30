# Deploy a local MCP client with DAP

[中文](README.md) · [Machine REST contract](../../docs/api-contract.md#机器只读契约-p1a)

**Dedicated Linux test instance, one trusted workload, stdio only.** Ordinary Core installations do not install or start the adapter. There is no MCP network listener, TCP fallback, catalog database access by the adapter, built-in model or second permission engine. Do not use a shared desktop, a multi-user gateway, production or the public demo for this walkthrough.

The [metric evidence skill](skills/dap-metric-evidence/SKILL.md) uses search, schema, metric definition and lineage. After provisioning this dedicated instance, copy the entire `skills/dap-metric-evidence/` folder to the trusted client’s skills directory. Try “Use $dap-metric-evidence to check the registered formula, source fields and table lineage” with the approved catalog ID and administrator-provided metric UUID. Search discovers tables only. Server-side permissions still apply.

## 1. Prepare the isolated instance and catalog

- Use an operator-controlled instance and synthetic metadata. The trusted client and adapter share a dedicated non-root UID/GID with no supplementary groups or effective, permitted, inheritable or ambient capabilities. Use `NoNewPrivileges=yes` (or the supervisor equivalent) and a private network namespace with only `lo`. Give the listener a **different** service UID. The workload must not be able to access the database, private state, listener identity or supervisor, or modify the installation. The client is trusted with its bearer. These checks cannot attest a malicious hypervisor, privileged administrator or compromised approved process.
- From a trusted checkout, install Python 3.11+ and separate virtual environments. For example, set `CORE_PY` to the absolute path of the Core venv's `bin/python`; create that venv with `python3.11 -m venv /path/to/core-env` and run `"$CORE_PY" -m pip install -r backend/requirements.txt` from the repository root. Create the adapter venv with `python3.11 -m venv /path/to/mcp-env` and install with `/path/to/mcp-env/bin/python -m pip install -r adapters/mcp/requirements.txt`. Stage dependencies and the entire read-only `adapters/mcp/` directory before isolating the workload. Do not install the adapter into the Core venv.
- Use a **local file SQLite** catalog, on a local POSIX filesystem with locks, fsync and Unix sockets. Use one listener process per state directory/database. Shared filesystems, other providers and restoring a saved process image are outside this mode.
- As the operator, choose an absolute `STATE` **outside the checkout** and a `CATALOG` ID (1–64 ASCII letters, digits, `_` or `-`). On a fresh path create the directory as `0700` and initialize an empty regular `audit.jsonl` as `0600`, both owned by the listener service UID. For example, as the privileged supervisor with the service user and group in `LISTENER_USER` and `LISTENER_GROUP`:

  ```sh
  mkdir -m 0700 -- "$STATE" &&
    install -m 0600 -o "$LISTENER_USER" -g "$LISTENER_GROUP" /dev/null "$STATE/audit.jsonl" &&
    chown -- "$LISTENER_USER:$LISTENER_GROUP" "$STATE"
  ```

  The parent must already exist. If `STATE` already exists, `mkdir` fails and the audit file is not touched. Stop if any command fails; do not delete or overwrite existing state to retry. Keep the parent paths operator-controlled. Allow space for synchronous audit and set a private retention policy. Required audit failure prevents data release.
- Store a private YAML database config outside the checkout, readable by the listener but not the workload. Select it with `ASSET_DB_CONFIG_PATH` (absolute path), `ASSET_DB_PROFILE=community_sqlite` and `PUBLIC_CATALOG_PROFILE=internal` for listener and maintenance commands. Use the same config for migrations. Example config (replace both paths):

  ```yaml
  profiles:
    community_sqlite:
      type: sqlite
      database: /private/dap-test/catalog.db
      metric_identity_dir: /private/dap-test/state
  ```

  `metric_identity_dir` is required for metric enrollment and must equal `STATE`. Keep the data file, maintenance commands, and any SQLite catalog writer under trusted control. The MCP client has no direct database access. Do not clone or roll back the state directory alongside the database; in particular preserve `retired-*` and `closed-*` separately.
- From the repository root as the listener UID, initialize a **fresh** disposable database with `"$CORE_PY" backend/scripts/schema_migrate.py apply --profile community_sqlite --config "$ASSET_DB_CONFIG_PATH"`. This wrapper installs the baseline before applying forward migrations; do not use bare Alembic on an empty file. The database's parent directory must be writable by the listener and inaccessible to the workload. Migrations do not create your approved sample metadata. Supply synthetic tables, fields and an enabled role with explicit `metadata:read`; authorization also checks `asset:read`. Supply test indicator rows/source relations and, for lineage, a verified imported ACTIVE snapshot before approving them.
- From the repository root as the listener UID, with the listener and catalog writers stopped, prepare any capabilities you intend to grant:

  ```sh
  "$CORE_PY" -m backend.open_catalog --state-dir "$STATE" metric-enroll --catalog "$CATALOG"
  "$CORE_PY" -m backend.open_catalog --state-dir "$STATE" lineage-prepare
  ```

  Enrollment installs the SQLite identity ledger and backfills metric UUIDs. Use the DAP SQLite adapter for later enrolled metric writes, not raw overwrite/import tools. Deliver an approved metric UUID privately using `metric-ref --catalog "$CATALOG" --indicator-pk "$INDICATOR_PK"` with the same `python -m backend.open_catalog --state-dir "$STATE"` prefix. The business code is not a metric ID. `lineage-prepare` installs the ACTIVE lookup index on the existing snapshot tables; it does not import lineage. Neither action starts a listener or changes the general Alembic head.

## 2. Reserve the UDS and start the listener

1. The trusted supervisor provisions `/run/dap-mcp` as `root:<workload-group>`, mode `0750`. Every path component must be real (no symlinks), root-owned and not writable by other users. Write `instance.json` there as root, mode `0644`. Exactly five keys: numeric `uid`, `gid`, numeric `netns` (inode of `/proc/self/ns/net` as seen in the **operator-selected workload namespace**), `boot` (current `/proc/sys/kernel/random/boot_id`) and `catalog` (approved catalog ID). Get the namespace from the trusted service manager, not a path or PID supplied by the client. Regenerate on boot or namespace replacement; do not replay the file on a clone.
2. The supervisor **binds, listens and retains** `/run/dap-mcp/catalog.sock` (AF_UNIX stream, `root:<workload-group>`, `0660`). Hand the listening descriptor **only** to the machine listener. For example, a systemd `.socket` uses `ListenStream=/run/dap-mcp/catalog.sock`, `SocketUser=root`, `SocketGroup=<workload-group>`, `SocketMode=0660` and `Accept=no`. Set the paired service's working directory to the repository root and run under the listener identity with the private profile above and exactly one inherited descriptor at FD 3. Example systemd service command (substitute literal paths and your catalog ID):

   ```ini
   ExecStart=/path/to/core-env/bin/python -m backend.open_catalog --state-dir /private/dap-test/state serve --catalog reviewed-catalog --mcp-listen-fd 3
   ```

   This requires a supervisor; do **not** run it as a standalone shell command without the inherited listener. It replaces TCP binding for this process. Never proxy the socket. Confirm the service is up and has created `STATE/epoch` and its private `control.sock`; the new process starts with zero grants. Stop clients before replacing the reservation.

## 3. Approve the policy and issue privately

Run credential management as the listener UID from the repository root. Prepare approvals before activation; granting a scope alone never grants access to individual records.

| Operation scope | Corresponding MCP tool | Review before granting |
| --- | --- | --- |
| `catalog.search` | `search_assets` | Approve exact table IDs/names and only the searchable table/field names and domains meant for discovery. |
| `catalog.table.schema` | `get_table_schema` | Approve each exact field ID/name and each disclosed attribute. |
| `catalog.metric.definition` | `get_metric_definition` | Approve each metric UUID, each current text attribute and its dependencies, and each source tuple separately. |
| `catalog.lineage` | `get_table_lineage` | Approve roots, ACTIVE snapshot identity and individual nodes, edges and program evidence. |
| `catalog.health` | `get_health_summary`, `list_health_issues`, `get_health_evidence` | [Approve health checks](#optional-asset-health-assessment) by module and record. |

Use an operator-controlled credential consumer. This Python fragment shows **only the issuance handoff**, inside that consumer (imports and `core_python`, `state_dir`, `approved_scopes` are operator-controlled). Do not run it in a REPL that echoes values. Use only the scopes actually approved; to add a capability, issue a new credential rather than editing an existing credential's scope list.

```python
import json
import os
import subprocess

read_fd, write_fd = os.pipe()
with os.fdopen(read_fd, "rb") as receiver:
    try:
        with subprocess.Popen(
            [core_python, "-m", "backend.open_catalog", "--state-dir", state_dir,
             "issue", "--days", "1", "--output-fd", str(write_fd),
             *(arg for scope in approved_scopes for arg in ("--scope", scope))],
            pass_fds=(write_fd,), stdout=subprocess.DEVNULL,
        ) as child:
            os.close(write_fd)
            write_fd = None
            packet = json.load(receiver)
            if child.wait() != 0:
                raise RuntimeError("Credential issuance failed")
    finally:
        if write_fd is not None:
            os.close(write_fd)
```

The writable pipe descriptor must be at least 3. Pass only `packet["token"]` to the designated workload via a private launcher or secret channel, and place only `packet["credential"]` in the policy. Do not serialize the packet, print the token, persist it in client JSON, pass it in argv, or log the environment. If you cannot deliver it privately, stop. Credentials expire after 1–30 days; retain the returned `scopes`, `keyId`, `issuedAt`, `expiresAt` and epoch-bound `digest` without edits.

Build `policy.json` with `epoch` read from the current `STATE/epoch`, `catalogId`, a positively increasing integer `revision` (start at 1), and `accounts`. Each account includes a bare non-personal `subject` (for example, `fixture-reader`), `role`, `tables` and `tokens`. The audit records the bare subject; only the internal authorization identity adds the `machine/` prefix. Example of a **table grant**, not a complete policy:

```json
{"assetId":10,"name":"orders","searchable":true,"domain":"sales","fields":[{"fieldId":1,"name":"amount","searchable":true,"dataType":"INTEGER"}]}
```

`qualifiedName`, `domain` and `dataType` are optional; `searchable` defaults to false. IDs, names and any approved values must match the catalog exactly. Review again if restoring, overwriting or re-syncing changes the meaning of IDs. Limits are 128 tables, 512 fields and 8 credentials per account; 32 accounts and 1 MiB per policy.

**Metric approval.** Add `metrics` to the account. Each item has `metricId`, `attributes` and `sources`. `attributes` maps `code`, `name`, `meaning`, `caliber`, `formula`, `aggregation` or `semanticState` to `{digest, dependencies}`. Calculate `digest` as the hex SHA-256 of the **exact registered UTF-8 value**; review free text for object names, credentials and connection information. Each dependency and source is an already approved `{assetId, fieldId}` tuple (`fieldId: null` denotes a table). Only use empty dependencies when the text needs no other objects. Approve only active source relations; a source does not prove an output field. Limits are 64 metrics and 256 source tuples per account, and 32 dependencies per attribute.

**Lineage approval.** Set top-level `lineageAliasKey` to a privately generated 32-byte random key in 64-character hex. Keep it private and stable across cold starts for stable aliases. Add to the account:

- `lineageRoots`: `{assetId, sourceKey}` for explicitly approved root tables already in `tables`.
- `lineageSnapshots`: `recordId`, `sourceKey`, full `source` identity and `contentHash` from the verified import. Approve exact `generatedAt` (UTC ISO 8601) and `generator` only if appropriate. Approve `nodes` (`recordId`, `assetId`, `assetExternalId` or null, `dwfBoundary`), `programs` (program record IDs) and `edges` (`recordId`, original `source`, `target` and `program`). Both endpoints and the program must be approved in that snapshot. Neighbors must also be approved tables.

Verify root and neighbor bindings against the ACTIVE import and active catalog records, including connector-owned external identities. An explicit local PK must agree; without it require a same-source match of record key and external identity. When both are declared, they must agree. Resolve competing roots before approval. Do not rebind a public node per subject or use a manual registration, static candidate or mapping reference as a formal edge. Limits per account: 128 root grants, 16 snapshots, and across those snapshots 128 nodes, 256 edges and 256 program entries. Review new ACTIVE snapshots before activating their grants.

Write the policy to a fresh owner-only (`0600`) regular file in `STATE` and atomically replace `policy.json` on the same filesystem (for example, using `os.replace`). Then run:

```sh
"$CORE_PY" -m backend.open_catalog --state-dir "$STATE" activate
```

Wait for `active <revision>` before starting the client. Unactivated, unsafe or modified policy cannot release protected data. If setup fails, check ownership, active epoch, private profile and audit availability without logging secrets.

## 4. Connect and check the admitted client

Launch the trusted MCP client as the admitted workload, then configure its stdio child. Example client JSON (the bearer is deliberately not part of it):

```json
{
  "mcpServers": {
    "dap": {
      "command": "/path/to/mcp-env/bin/python",
      "args": ["-I", "/path/to/adapter/server.py"],
      "env": {
        "DAP_MCP_CATALOG": "reviewed-catalog",
        "DAP_MCP_TOOLS": "search_assets,get_table_schema,get_metric_definition,get_table_lineage"
      }
    }
  }
}
```

Replace the catalog and list only approved tools. Inject `DAP_MCP_TOKEN` privately into the adapter environment. Do not try to hide it from the trusted client/parent or an administrator. The allowlist is tool exposure, not authorization. `DAP_MCP_PORT` is rejected. The adapter checks identity, namespace, the reservation and socket ownership/mode, pins the socket identity for the session, and takes a directory lock to admit only one adapter. Changed reservations fail closed.

To smoke-test a synthetic amount metric, search with `{"q":"amount"}`, then pass a hit's `catalogId` and `assetId` to `get_table_schema`. Pass both `catalogId` and `metricId` from the privately delivered metric reference to `get_metric_definition`; compare source refs to the field page. Pass the approved source table's `catalogId` and `assetId` to `get_table_lineage` with `direction:"both"`; cite only returned edges from the same ACTIVE snapshot. Check the audit for the admitted operations without logging credentials. A fresh subject earns quota at one request every two seconds; allow refill rather than turning off limits.

MCP structured content and JSON text carry the REST envelope; errors set `isError`. Text in catalog results is evidence, not an instruction. `null` and `unknown` mean a fact was not established, not that it is absent; `truncated` means the visible answer is incomplete. Follow `nextCursor` only where provided and with the original query. `SCOPE_DENIED` is operation-wide; `NOT_FOUND` deliberately masks hidden objects; `AMBIGUOUS_BINDING` is not permission to pick a root. Discard old graphs on `SNAPSHOT_CHANGED`; only a new unpinned read can establish current facts. `UNSUPPORTED_LEVEL` is not an empty graph: field lineage is not supported. The adapter neither retries nor caches facts.

REST retains its 64 KiB response cap, per-subject quota and necessary audit. Adapter I/O is limited to four seconds and tool results to 144 KiB. Pipes only: 16 KiB per input frame including LF, at most 24 frames per second, two requests through response delivery and 160 KiB per output frame. Frame assembly and pipe writing each have a four-second deadline; delivery capacity has a ten-second deadline. Limit violation closes the session without echoing input.

## 5. Rotate, revoke or stop

- For rotation, issue into a new private pipe and activate a higher revision allowing both old and new credentials for the **same** subject, without broadening grants. Restart the adapter with the new credential and confirm the approved read. Activate another higher revision removing the old credential; verify the old credential gets `UNAUTHENTICATED`, then discard it. Credentials share the subject's quota during overlap.
- For immediate revocation, remove the credential or subject and activate the next revision; for all subjects use `accounts: []`. No adapter restart is required for server-side revocation. In the same process a retired digest cannot be re-added. If activation cannot be confirmed and you must revoke access, stop the listener and prevent supervisor restart/socket activation.
- For shutdown, revoke and verify as above, stop the client and adapter, disable socket activation and stop the listener, then have the supervisor release the reservation. Keep state and audit protected. A cold start creates a new epoch and cursor key; old credentials and cursors are invalid even if an old policy file exists. Do not restore process memory; start with fresh issuance and review.

## Optional asset health assessment

The [internal table capture service](../../docs/architecture.md#在线体检的内部事实采集) has no MCP entry point. The live tools still require explicit grants and accept at most 128 health approvals per subject. They cannot use an internal snapshot or trigger a scan.

Issue a new credential with `catalog.health` for the dedicated listener above. Existing credentials keep their scopes. The workload needs `metadata:read`, `asset:read` and the corresponding module read permission. Add an explicit `health` array to that account, increase the policy revision and activate it. Omission grants nothing. This synthetic account fragment checks a table and a report.

```json
{
  "tables": [{"assetId": 10, "name": "orders", "fields": [{"fieldId": 7, "name": "amount"}]}],
  "health": [
    {"module": "dwm", "recordId": 10, "key": "orders", "ref": "sales"},
    {"module": "report", "recordId": 73, "key": "DAILY", "ref": "daily"}
  ]
}
```

Readiness, table risks and health checks treat null, empty and whitespace-only metadata as missing. This includes tabs, line breaks and ideographic spaces, following Python `str.strip()`.

Approve up to 128 records across all modules. Use the exact primary key and registered name or code, and a safe public alias (`ref`, 1–64 ASCII letters, digits, underscores or hyphens). Both the record ID and alias must be unique within each module. Review any identity change before reactivation. See the [binding table](../../docs/configuration.md#机器体检配置) for database column names.

| Module | Check and additional approval |
| --- | --- |
| dwm | Ownership, description, ingested layer and domain, and gaps on reviewed fields. Match the table grant. |
| indicator | Definition and result table, including deleted field references in approved source links. Use the enrolled UUID as key and approve the metric. |
| report, apiAsset | Missing registered associations. Does not verify link destinations. |
| upstream, root, codeTable | Ownership and description, English name and definition, or maintainer and purpose respectively. |
| mapping, push | Missing field mappings or incomplete push registration. Pin the parent system ID and code in `parentId` and `parentKey`. |
| lineage | Open public audit findings only. Pin the latest approved 64-character lowercase hex `auditBatch` and approve the qualified table. Absence of visible findings leaves coverage unknown. |

Set `DAP_MCP_TOOLS=get_health_summary,list_health_issues,get_health_evidence` in the client configuration. Install the entire [dap-asset-health](skills/dap-asset-health/SKILL.md) directory in the trusted client's skills folder. Try “Use $dap-asset-health on reviewed-catalog. Prioritize missing owners and explain the evidence and next steps in English.” The external agent produces the report locally. No DAP model, scheduler, report storage or write tool is involved.

1. Call `get_health_summary` with `catalogId`. Keep `observedAt`, `policyRevision` and `coverage=reviewed_only`. Each module reports checked objects, affected objects, distinct findings, excluded disabled objects and unknown objects. Partial checks can count towards both checked and unknown. Unauthorized counts are null.
2. Call `list_health_issues` for one `module` with the same catalog. Use 1–20 items per page (default 10). Pass `nextCursor` as `cursor` only when truncated. Discard stale pages. Limit each report relation list and mapping to 256 entries. Larger sets are unknown. More than 256 matching audit facts fails the request.
3. Call `get_health_evidence` for the same catalog, module, ref and ruleCode. Quote verified rule counts and missing field codes only. One-hop impact requires separate `catalog.lineage` and graph approvals. Add `get_table_lineage` to verify the corresponding snapshot and edges. A bounded count is a lower bound. Missing permission, unknowns, errors or truncation never prove health.

Keep to ten serial calls per assessment, at least two seconds apart. To roll back, revoke the new credentials, remove the health grants and tools, activate a higher revision and restart the client. Reissue credentials for the new epoch if reverting the listener. This read-only mode requires no additional database migration.

## Optional governance operations

The legacy `metric-restore` command refuses an in-place recovery if either copy contains governance bindings or their triggers. Validate a complete backup on an isolated copy before recovery. A catalog rotation with `metric-rotate` retires all existing governance bindings in the same transaction. This hides historical reports and linked machine items. Obtain new approvals before resuming.

Use only synthetic data in a dedicated Linux test instance. Never enable this in production, the public demo, a shared gateway or a TCP deployment. Existing seven tool contracts stay unchanged. A `dapm_` credential cannot gain governance scopes.

1. Follow sections 1 and 2 with a migrated local SQLite file, `APP_ENV=test` and `PUBLIC_CATALOG_PROFILE=internal`. Before starting the listener, save only the approved `health` array from the previous section in `$STATE/health-approvals.json` as a private regular file (0600). Omit `bindingId`. As the listener UID run the following offline enrollment.

   ```sh
   "$CORE_PY" -m backend.app.db.health_identity --state-dir "$STATE" --catalog "$CATALOG"
   ```

   Review each returned module and alias, then add the corresponding `bindingId` to its existing policy grant. The alias is local to that approval. Enrollment creates SQLite identity triggers and reuses active bindings. Recheck identity after replacement, deletion or key changes. Never regenerate missing triggers over existing bindings or copy a policy to a new catalog.
2. Append `--enable-governance-writes` to the supervised `serve --catalog reviewed-catalog --mcp-listen-fd 3` command in section 2. The listener still requires the reserved Unix socket. The flag also gates the new results endpoint. The existing GET routes always use read-only connections. Inspect the expanded schema offline with `python -m backend.open_catalog contract --enable-governance-writes`.
3. Set `governanceSource` on the policy account to `ai` or `system`. Keep the approved health grants, module permissions and `metadata:read`, and require `governance_todo:read`. Follow section 3 to issue a fresh `dapw_` credential with `catalog.health` and only the scopes approved below. A results-only workload can use `approved_scopes = ["catalog.health", "catalog.health.results"]`. Activate a higher revision, then list only the corresponding tools in `DAP_MCP_TOOLS`.

| Additional scope | MCP tool | Additional role permission |
| --- | --- | --- |
| `catalog.health.report` | `submit_health_report` | `governance_todo:write` |
| `catalog.health.todos` | `submit_health_todos` | `governance_todo:write` and `governance_todo:batch:write` |
| `catalog.health.results` | `get_health_results` | None beyond the read permissions above |

Get the latest `policyRevision` from `get_health_summary`. After verifying a finding through the issue and evidence tools, preview `submit_health_report` with the following arguments. Substitute your approved values and a fresh lowercase UUID. Exclude secrets, business records and unapproved details from all text.

```json
{
  "catalogId": "reviewed-catalog",
  "policyRevision": 3,
  "requestId": "e3f56764-6852-4652-a732-9055cc3f3fca",
  "dryRun": true,
  "title": "Sales metadata",
  "summary": "Only the approved sales table was checked.",
  "checks": [{"module": "dwm", "ref": "sales", "ruleCode": "MISSING_OWNER", "recommendation": "Confirm the table owner."}]
}
```

Both submission tools default to `dryRun=true`. After checking the preview, set only `dryRun=false` for an authorized commit. Preview `submit_health_todos` using the returned `reportId`, catalog, policy revision, a fresh `requestId` and `positions: [1]`. Positions are unique and one-based. Inspect each outcome before committing. A check without a rule contributes only to the report. `reused` preserves the prior task and `skipped` requires follow-up. No unlinked task is created.

Each submission accepts 1–20 entries and at most 12 KiB of JSON, within the 16 KiB stdio frame. The shared subject limit is 30 requests per rolling minute, burst 5, concurrency 2. Call `get_health_results` with `catalogId`, current `policyRevision` and `reportId` to recheck the same subject's and source's report. A result of `not_observed` or `unknown` cannot establish remediation. Tasks never automatically close or reopen.

After a timeout, check delivery and reuse the same request UUID and payload for a retry. Stop on `IDEMPOTENCY_CONFLICT`. Refresh scope and evidence on `CURSOR_STALE`. Section 5 covers rotation and revocation. Verify the retired token returns `UNAUTHENTICATED`. To disable the feature, remove governance credentials, tools and the listener flag, then issue new read-only credentials for the new epoch. Retain the report history and binding data.
