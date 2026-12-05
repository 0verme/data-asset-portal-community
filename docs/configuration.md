# Backend configuration

`backend/.env.example` is the first-deployment template, not an inventory of every
runtime knob. Advanced settings remain supported in code and are listed here for
operators who need them.

## Minimum SQLite Remote deployment

```env
APP_SECRET_KEY=<strong-random-secret>
ASSET_DB_PROFILE=primary
```

Prepare the SQLite `primary` profile in `backend/configs/database.yaml`, migrate it, create an administrator and serve over HTTPS. Production builds default to Remote. Development servers default to Mock. An explicit Mock build requires both `VITE_API_MODE=mock` and `DAP_STATIC_MOCK_BUILD=1`. An explicit empty or unknown build mode fails.

See the [configuration inventory and deployment matrix](configuration-inventory.md) for conditional inputs, including database passwords, AI credentials and the offline Release tag.

## Application configuration contract

The native runtime reads only `APP_SECRET_KEY`, `APP_ENV`, `APP_DEBUG`,
`APP_CORS_ORIGINS`, and `APP_MAX_CONTENT_LENGTH_MB` for application security,
session, CORS, and the finite global request-size setting. Metadata ingestion also
uses the narrower `METADATA_MAX_BODY_MB` limit. `APP_*` is the only supported
configuration namespace after Issue #145; the old names are ignored rather than
silently falling back.

This is the documented breaking cleanup after the published v0.1.1 migration
window. Migrate deployments before upgrading:

| Legacy name | Native name | Policy |
|---|---|---|
| `FLASK_SECRET_KEY` | `APP_SECRET_KEY` | Removed; copy the existing secret value to preserve sessions |
| `FLASK_ENV` | `APP_ENV` | Removed; default is the secure production behavior |
| `FLASK_DEBUG` | `APP_DEBUG` | Removed; default is disabled |
| `FLASK_CORS_ORIGINS` | `APP_CORS_ORIGINS` | Removed; use the exact comma-separated allowlist |
| `FLASK_MAX_CONTENT_LENGTH_MB` | `APP_MAX_CONTENT_LENGTH_MB` | Removed; default is 128 MiB |

The secret is required and must come from a secret manager or equivalent secure
store. Debug must remain disabled in production. An old `FLASK_*` value does not
satisfy a missing `APP_*` setting and is never logged or echoed by the runtime.

## Site branding and persistent uploads

Site branding is stored as JSON in the existing `p_code_category` and
`p_code_item.ext_json` parameter tables under the reserved inactive category
`SITE_BRANDING_CONFIG`. No new database, schema migration, or environment
variable is required. Defaults are applied when no saved value exists. The
administrator page uses the existing `system:param:read` and
`system:param:write` permissions; changes are audited.

`GET /api/system/public-config?lang=zh-CN|en-US` is anonymous and returns only
the title, display name, announcement, logo/Favicon URLs, default accent,
footer link switch, home title/subtitle/search hint, sign-in hint, a disabled
quick-demo flag, and a revision. It does
not serialize the parameter table. Public responses revalidate in the browser;
the frontend also refreshes after an administrator save and every 60 seconds.
English and Chinese copy are independent administrator fields and are never
machine translated.

A fresh install uses **数据资产门户** for the Chinese browser/site title,
product display name, and home title, and **Data Asset Portal** for all three
English fields. Restoring all defaults returns these names and the bundled
DAP Nebula assets at `/brand/logo.svg` and `/brand/favicon.ico`. The service
recognizes the exact stored defaults `/brand-icon.svg` and `/favicon.ico`
for their respective fields and resolves them to the current bundled assets
on read. Uploaded content-addressed URLs and custom titles and display names
remain authoritative. Reads do not write database values. When saving settings,
the frontend sends the legacy aliases for bundled defaults so frontend-only
upgrades can keep saving against the previous backend.

In **System management → Site branding → Footer settings**, **Show GitHub and
release links** controls the GitHub repository and release links in the shared
portal footer. The `site.show_footer_external_links` JSON boolean defaults to
`true` when omitted by older saved settings. Turning it off keeps the brand
name and the release version as text. The change applies after saving, and
restoring all defaults turns the links back on. Other open pages revalidate
within the existing 60-second refresh interval. Mock shows the read-only defaults.
During a frontend-only upgrade, the switch is read-only until the backend
supports it, while existing branding settings can still be saved. If public
branding cannot be read, the footer keeps its last confirmed link setting or
shows plain text on a fresh page until the next successful read. A successful
save or reset confirms the setting for the current page before the public refresh.

Logo and Favicon uploads accept PNG and a strict static SVG subset under 200 KB.
Files are content-addressed in `uploads/branding/` relative to the backend's
working directory and are served from `/static/branding/`. Mount this directory
on persistent writable storage in container deployments and include it in
instance backups; the database stores URLs, not file bytes. The example systemd
unit uses `/opt/data-asset-portal` as `WorkingDirectory`, so persist
`/opt/data-asset-portal/uploads/branding/`. Nginx deployments must proxy
`/static/branding/` to the backend as shown in
[`deploy/nginx/data-asset-portal.conf.example`](../deploy/nginx/data-asset-portal.conf.example).
Do not place uploads in `frontend/dist`, which is replaced during frontend
releases. Restoring defaults switches back to repository assets and leaves
uploaded files untouched.

The #575 Demo Profile can provide different branding through this same
administrator interface. Branding support alone does not implement or claim a
daily demo database/data reset.

## Optional catalog snapshot composition

The authorized read-only catalog snapshot exporter is **not enabled by default**.
It introduces no environment variable, required secret, startup probe, database
change, or model dependency. A trusted DAP composition may explicitly inject
`catalog_snapshot_service_instance` into `create_fastapi_app`; issuance is a
trusted Python operation, not an HTTP mint endpoint. Its short-lived workload
proof is generated independently of `APP_SECRET_KEY` and browser cookies.

Only file-backed SQLite capture is currently supported. Other providers fail
closed; no live PostgreSQL/MySQL/GaussDB-DWS snapshot support is implied by
existing CRUD CI. Deployment TLS, secret delivery and worker affinity require
separate verification. Limits, expiry, authorization rechecks, disabled behavior,
rollback and remaining integration gates are documented in
[the catalog snapshot contract](./catalog-snapshot.md).

## Optional single-turn AI asset Q&A

The AI Q&A feature is **disabled by default** and is separate from deterministic
`GET /api/search` and optional RAG recommendations. It only accepts a single
metadata question and uses the existing server-side RAG HTTP adapter plus an
OpenAI-compatible LLM Provider. DAP does not load an embedding model/vector
index or let the browser access the LLM endpoint.

| Setting | Default / bounds | Purpose |
|---|---|---|
| `AI_ASK_ENABLED` | `false` | Initial Ask AI switch before LLM settings have been saved. |
| `AI_LLM_FORCE_DISABLED` | unset | Deployment emergency stop for all model dispatch. Unset or explicit `false/0/no/off` permits normal resolution. Any other explicit value (including blank or invalid) stops dispatch. |
| `AI_INDICATOR_DEVELOPMENT_ENABLED` | `false` | Legacy fallback when the stored LLM settings omit `indicatorDevelopmentEnabled`. A saved `false` overrides an environment value of `true`. |
| `AI_LLM_BASE_URL` | required when enabled | OpenAI-compatible API base URL. HTTPS is required except HTTP loopback; URL credentials, query strings and fragments are rejected. |
| `AI_LLM_MODEL` | required when enabled | Server-side provider model identifier. |
| `AI_LLM_API_KEY` | required when enabled | Provider secret, injected from deployment Secret storage only; never stored in DAP parameter rows or returned to the browser. |
| `AI_LLM_TIMEOUT_MS` | `30000` (250–60000) | Absolute Provider request/response deadline, including streaming-body delivery (not only per-read inactivity). |
| `AI_LLM_MAX_TOKENS` | `3072` (64–4096) | Output token ceiling; raised to reduce truncated structured answers. |
| `AI_LLM_MAX_CONCURRENCY` | `2` (1–16) | Non-blocking Provider concurrency bound. |
| `AI_LLM_DISABLE_THINKING` | `false` | Optional explicit Provider-specific `thinking: {"type": "disabled"}` parameter; omitted unless set to true. |
| `AI_ASK_MAX_CONCURRENCY` | `2` (1–16) | Active AI questions per ASGI worker process. |
| `AI_ASK_MAX_QUEUE` | `4` (0–128) | Bounded waiting questions per ASGI worker process. |
| `AI_ASK_QUEUE_WAIT_MS` | `5000` (0–10000) | Maximum admission queue wait before returning `llm_busy`. |
| `AI_ASK_WORKER_TIMEOUT_SECONDS` | `115` (1–600) | Hard deadline for the isolated worker process. |
| `AI_ASK_DB_TIMEOUT_SECONDS` | `10` (1–60) | Database connect/socket/statement timeout passed into the isolated worker. |

Use **System management → AI management** to save both switches and the non-secret model settings. These changes take effect on the next request across API and worker processes. The Indicator Development Assistant requires enabled Ask AI, a configured Provider, and an administrator with an explicit `indicator:read` grant. Disabling Ask AI preserves the child setting. The administrative switch does not grant production release approval.

### Effective model settings and emergency stop

The protected management endpoint returns the saved switches, a configuration source
and effective model availability. An absent row (`absent`) and the historical
quota-only seed with SQL NULL (`quota_only`) use the deployment defaults. A valid
older object (`legacy`) uses its saved LLM settings and inherits only the missing
indicator switch. A saved indicator switch (`stored`) wins even when false.
Empty text, JSON null, arrays, empty objects, malformed JSON, invalid field
types and unreadable storage deny model calls. The admin endpoint reports a
safe error for damaged or unreadable storage. A missing key or invalid shared
concurrency also denies calls. Model secrets remain exclusively in backend Secret storage.

To stop model calls on every replica, apply `AI_LLM_FORCE_DISABLED=true` to all
API and worker process environments and replace or drain processes still running the
old environment. Confirm `/api/ai/status` reports disabled. A process consults its
own environment before each dispatch. Calls already sent can finish under their existing
deadline and quota. A reserved attempt stopped before dispatch uses the normal refund.
Removing the override and replacing the affected processes restores the saved switches.
No row update or schema migration is required.

For numeric settings sourced from the environment, the listed defaults apply when the variable is unset or blank. `AI_LLM_DISABLE_THINKING`
remains opt-in and the defaults do not depend on a Provider accepting that
unverified parameter. Reasoning tokens may consume the output-token budget, so
3072 reduces (but cannot eliminate) `invalid_model_output` truncation.

The 30-second deadline applies to each individual Provider HTTP call. The
multi-stage execution allows up to 105 seconds overall and the default worker
hard-stops at 115 seconds; with default settings, the normal planning + answer
calls fit inside both bounds. Explicitly raised per-call timeouts remain honored
but may be cut short by the overall execution deadline, so coordinate those
overrides with the multi-stage budget. Browser AI requests allow at least 125 seconds, covering
the 5-second admission wait, worker deadline, and bounded cleanup. If a
deployment explicitly raises the worker timeout, also raise the frontend
`VITE_API_TIMEOUT` accordingly; the ordinary search timeout is unchanged.

### AI Ask retrieval modes

In **System management → AI management**, save the desired Ask mode. Configuration uses the existing `RAG_SEARCH_CONFIG/DEFAULT` JSON row. An update that omits `retrievalMode` preserves its stored value. For legacy rows without this key, `enabled=false` selects Local and `enabled=true` selects External. Hybrid requires an explicit selection. Before rolling back to a build that only accepts Local and External, save one of those two modes.

| DAP mode | Eligible retrieval sources | External prerequisites |
| --- | --- | --- |
| Local | Built-in table, field, indicator, report and API search | None |
| External | External table and field search only | Enabled HTTP v1 endpoint and deployment token. Errors stay on this path. |
| Hybrid | Authorized Local recall plus eligible external table and field recall | File-backed SQLite, full table/field coverage, current subject authorization and a matching published RAG Lab generation. A failed check leaves the authorized Local branch available. |

The external-service toggle also controls independent search-page recommendations. The saved external `strategy` is a compatibility field. HTTP v1 sends only the question and top K. The external service selects and reports its own requested/effective strategy. Its `hybrid` value is independent of the DAP Ask mode.

`GET /api/ai/status` reports Ask configuration availability. Admin diagnostics show the saved DAP mode, eligible branches, configured external strategy and external service health. Actual per-question branch counts and search IDs are available in execution details and copied diagnostics. Token presence, ready probes and an index generation string cannot establish provenance or user authorization.

Set `DAP_SNAPSHOT_CATALOG_ID` and `DAP_SNAPSHOT_WORKLOAD_ID` on the portal to the deployment identities registered on the snapshot listener. Each Hybrid question reads authenticated `GET /api/v1/index-status` once, then pins its generation across all searches, including supplemental queries. DAP recomputes the authorized `catalog-business-v1` manifest using the same SQLite capture and projection as the issuer. A new snapshot ID with the same authorized content is eligible. A changed description at the same ID invalidates the proof. Each external POST rechecks before dispatch and after receipt. HTTP 409 or a missing/different response generation discards that search. Legacy External questions send their original HTTP request without a status probe or generation precondition. Local questions and Local-mode diagnostics make zero RAG HTTP requests.

Admin diagnostics require `system:param:read` and use the signed-in subject. Health, readiness, source coverage and DAP verification are separate observations. The last successful admin timestamp is display-only. It is scoped to the same account, origin and generation, and may be empty after a restart. For the SQLite limits, model support and remediation steps, see the [deployment guide](../DEPLOYMENT.md#启用-hybrid-运行索引核验).

![AI management showing complete coverage and both branches in a browser contract fixture](./images/ai-hybrid-index-consistency.png)

Three request transports share one service and one evidence contract:

| Transport | Shape | Consumer |
|---|---|---|
| `POST /api/ai/ask/stream` | SSE `step_start` / `step_complete` / `step_error` / `answer` / `done` / `keep_alive` | Current frontend UI (`frontend/src/api/aiAskExecution.ts`) |
| `POST /api/ai/ask/progress` | SSE `progress` + single `result` | Compatibility client |
| `POST /api/ai/ask` | Single JSON `AiAskResponse` | Compatibility client |

None of them streams model tokens; the answer is delivered as one validated
payload. The shared default quota is 50 AI questions per Beijing natural day,
not 50 internal model HTTP calls: each legal question that initiates one or
more real Provider HTTP calls consumes at most one slot; database-only counts
and requests that initiate no model HTTP call consume none. See the quota API
contract in [the AI Q&A guide](./ai-ask-mvp.md). The search page exposes these as two result tabs —「搜索结果」(deterministic
`GET /api/search`) and「AI 问答」(the explicit AI action). Ordinary search never
invokes the model.

## Signed-session contract

The application now writes an application-owned signed `session` cookie using
`itsdangerous`, an application-owned salt, and HMAC-SHA256. This is a native
browser-session security primitive, not a Flask compatibility layer. The cookie
still contains only the minimum identity mapping and retains `HttpOnly`,
`SameSite=Lax`, production `Secure`, tamper detection, and bounded expiration.

For rolling migration, the runtime reads the pre-#145 `cookie-session`/HMAC-SHA1
wire format only when the native codec fails, and reissues a verified identity
with the native codec after a successful response. The reader is bounded by the
configured `AUTH_SESSION_DAYS` max age and is read-only; future cleanup may
remove it after one complete maximum legacy-cookie lifetime. Keep the existing
secret value when changing the configuration name. Rotating the secret at the
same time intentionally invalidates both cookie formats. If an emergency
rollback is needed before the legacy lifetime ends, roll back through a bridge
that reads both formats; a direct pre-#145 binary can read legacy cookies but
cannot read cookies already reissued in the native format.

## Compatibility inventory (#145)

| Surface | Decision | Current result |
|---|---|---|
| `FLASK_*` runtime names | REMOVE | `APP_*` only; migration table above |
| Native signed-session codec | KEEP — signed browser session is a native requirement | HMAC-SHA256; writes only native format |
| Legacy session reader | DEPRECATE UNTIL all pre-#145 cookies expire | Read-only rolling migration; no forced logout when the secret is preserved |
| `flaskFallback` health field | REMOVE | `/healthz` reports only the native runtime contract |
| `backend/app/fastapi_app.py` | KEEP — stable internal import path | Thin facade with no framework compatibility logic |
| Werkzeug | KEEP — password hashing | Used directly by `AuthService`; not a Flask runtime dependency |

The Community Edition route inventory remains static, but anonymous catalog
visibility is configurable independently from route registration:

| Setting | Default | Values / behavior |
|---|---|---|
| `PUBLIC_CATALOG_PROFILE` | `internal` | `internal` publishes and searches safe connection locator metadata (host, port, database, schema, sanitized JDBC endpoint) plus business contacts; `strict` hides connection locators and person identity, and excludes them from anonymous search; `disabled` rejects anonymous business reads and hides guest menus. Invalid values fail startup. |
| `PUBLIC_CATALOG_EXPORT_ENABLED` | `false` | Enables anonymous batch export only; an enabled export still uses the selected public projection, and `disabled` always blocks guest export. |

Public Catalog display fields and searchable fields use the same profile
policy, so a field hidden from a profile is also excluded from anonymous
search, upstream keyword matching, and `matchedFields` — avoiding a search
side channel. Credentials, database accounts, authentication material,
internal paths, and diagnostics are always removed from ordinary catalog
responses in every profile. Connection strings and JDBC endpoints are
sanitized so credential query parameters (`user`, `password`, `token`, ...)
never leak even in `internal`. Health checks, authentication, and the
non-secret catalog policy endpoint remain available. Mutations,
administration, sensitive reads, and audit data continue to use their
existing backend authentication/RBAC rules.

See the [deployment guide](../DEPLOYMENT.md) and [Public Catalog contract](./rbac/authenticated-read-model.md).

## OpenAPI and interactive docs exposure

`APP_ENV` also defines the default HTTP exposure policy for the FastAPI-generated
OpenAPI schema and interactive documentation:

| Normalized environment | `/docs` | `/redoc` | `/openapi.json` |
|---|---:|---:|---:|
| `development` | enabled | enabled | enabled |
| unset (defaults to production) | disabled | disabled | disabled |
| `production` or any other value | disabled | disabled | disabled |

Only the exact normalized value `development` enables these endpoints. The
runtime reads `APP_ENV` only; no separate OpenAPI deployment variable is
required. Production can still generate its schema internally with
`app.openapi()`; the policy only prevents registering the HTTP documentation
endpoints. The app factory's optional `openapi_enabled` seam is for tests or
embedded composition only; its default `None` follows this policy and it is not
a deployment environment variable.

## Advanced runtime settings

Change these only when the deployment has a concrete operational requirement.
Defaults are shown for orientation and are implemented by the runtime.

| Variable | Purpose | Default / scope |
|---|---|---|
| `ASSET_SCHEMA_PREFIX` | logical schema prefix for asset services | unset; optional |
| `APP_LOG_MAX_BYTES`, `APP_LOG_BACKUP_COUNT` | optional file-handler rotation | Handler defaults are `2097152` and `5`. Both names are UNKNOWN for deployment: the standard ASGI path does not initialize this handler, and external launchers require separate verification. |
| `ASSET_DB_PASSWORD` | database password secret override for the selected YAML profile | YAML `password`; secret manager |
| `ASSET_DB_JAR_PATH` | GaussDB JDBC driver path | profile/default; GaussDB only |
| `METADATA_MAX_BODY_MB` | finite metadata-ingestion body cap; effective cap is the minimum of this and `APP_MAX_CONTENT_LENGTH_MB` | `96`; hard max `128` MiB |
| `METADATA_MAX_LINEAGE_NODES` | maximum nodes in one complete replace snapshot | `30000`; hard max `200000` |
| `METADATA_MAX_LINEAGE_EDGES` | maximum edges in one complete replace snapshot | `75000`; hard max `1000000` |

For the large-lineage defaults, the example Nginx configuration uses
`client_max_body_size 128m`; deployments with another reverse proxy must set its
body limit at least as high as the effective metadata cap. The application does
not control an external proxy or load balancer.

Database connection parameters (`type`, `host`, `port`, `database`, `user`,
`dsn`, `jdbc_url`, `connect_timeout`, `socket_timeout`, `statement_timeout_ms`)
are configured in `backend/configs/database.yaml` as the single source of
truth. `ASSET_DB_PASSWORD` is supported as an environment secret override so
passwords do not need to be stored in YAML files. Explicitly declared
system/background audit actors always use the fixed canonical identity `system`.

## Lineage storage: same DAP metadata database (#536)

The lineage API always uses the configured `ASSET_DB_PROFILE` and its effective
physical schema to read the persisted `p_lineage_snapshot`, `p_lineage_node`,
and `p_lineage_edge` tables. It does **not** select a separate database through
`LINEAGE_DB_PROFILE`, nor does `LINEAGE_STORAGE_MODE` enable POC data. Both
legacy lineage-specific variables are ignored and should be removed from
existing deployment environments. This applies to development, test and
production backend runtimes; synthetic lineage is only suitable for isolated
test fixtures or an explicitly separated frontend Mock build.

An absent/invalid `ASSET_DB_PROFILE` causes a configuration error; missing
lineage tables or database access failures are reported as data-source errors.
A configured database without an ACTIVE snapshot returns the existing
`no_active_snapshot` empty-state contract, never an in-memory demo graph.
Do not interpret switching to the shared DB as having collected lineage: a
real ACTIVE snapshot still needs to be created and published separately.

## Database files and precedence

The repository does not include `backend/configs/database.yaml`. For a normal
deployment, copy `backend/configs/database.example.yaml` to
`backend/configs/database.yaml` and edit the selected profile. Leave
`ASSET_DB_CONFIG_PATH` unset so the runtime uses that default path (resolved
from the backend package, not process cwd). Set `ASSET_DB_CONFIG_PATH` only when
you need an absolute, environment-specific YAML (such as
`backend/configs/database.community.yaml` for isolated Community/local runs).
`ASSET_DB_PROFILE` is the single database profile selector for all modules,
including authentication, RBAC authorization, and lineage; the legacy
`ASSET_AUTH_DB_PROFILE` variable is deprecated, cannot select a separate
database, and should be removed from deployment environments. Its lifecycle is `DEPRECATED_ACTIVE`. A matching legacy name is accepted with a warning; a conflicting or unknown name, or a legacy selector alone, stops selection. Check the intended profile and authentication tables, set `ASSET_DB_PROFILE`, then remove the legacy assignment from the service and all four environment files. Verify authentication against the intended database after restarting. Removal of the compatibility check is deferred until supported upgrade paths have migrated and a deprecation window with conflict regression tests has completed.

Resolution is:

1. `ASSET_DB_PROFILE` selects the active profile from the resolved YAML file.
2. YAML `defaults` are merged with the selected profile.
3. Non-empty `ASSET_DB_PASSWORD` replaces the profile's `password` field (and
   isolated AI ask worker processes apply bounded in-process timeout overrides).
   The lineage, authentication, and authorization modules always consume the
   final `ASSET_DB_PROFILE` configuration; they have no independent profile
   override.
4. `ASSET_DB_JAR_PATH` overrides a GaussDB `jar_path`.
5. Resolve a relative JAR against the **parent of the directory containing the
   selected YAML**. For example, both the default `backend/configs/database.yaml`
   and an external `/srv/dap/configs/profiles.yaml` resolve `resources/jars/driver.jar`
   under their respective `backend/` and `/srv/dap/` directories. Absolute JAR paths
   work as supplied. The existing fallback is the packaged default JAR location
   when present. Supply the licensed driver separately.
6. PostgreSQL DSN mode gets its address, user and credentials from libpq.
   A nonblank `ASSET_DB_PASSWORD` overrides its password. The separate YAML
   `password` applies only in field mode. Worker timeout settings take precedence
   over the profile, YAML defaults and provider defaults (30 s connect, 120000 ms
   statement). A positive, shorter DSN `connect_timeout` further limits the
   connection. A DSN value of zero cannot disable the limit. DAP supplies
   libpq `options` from the profile schema and effective statement timeout,
   replacing any DSN `options`. Other DSN connection parameters pass through.
   SQLAlchemy connections, online migrations and raw driver calls share the adapter.

ASGI loads the four deployment files before composing application services.
Explicit process values, including empty strings, take precedence. Spawned AI
workers inherit the resulting environment and install their own database limits.

### GaussDB/DWS JDBC Java compatibility

GaussDB/DWS JDBC dependencies are selected for the JVM used by the backend, not
for the database release. Choose the Java 8 legacy profile or the Java 11+
current profile before installing optional dependencies; the compatibility
matrix, install commands, upstream evidence, and preflight checks are maintained
in the [canonical GaussDB/DWS JDBC compatibility section](../backend/README.md#gaussdbdws-jdbc-compatibility-by-java-version).

The profile/provider abstraction remains the supported path for SQLite,
PostgreSQL, MySQL, and GaussDB/DWS, including SQLAlchemy, DBAPI, and JDBC
providers. `TEST_DATABASE_PROFILE` and `TEST_DATABASE_CONFIG_PATH` are test/CI
inputs only; they are intentionally absent from the deployment template.

## One-time administrator bootstrap

After applying the database schema migration, run:

```bash
python backend/scripts/create_admin.py
```

The command prompts for username, display name, password, and confirmation.
Passwords are hidden and never written to environment files or logs. It refuses
to overwrite an existing username and reports that migration is required when
the schema is not initialized. There is no default administrator password.
