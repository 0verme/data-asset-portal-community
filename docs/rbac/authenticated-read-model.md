# Public Catalog + Authenticated Management

> Issue #180 changes the ordinary business-read boundary introduced by Issue
> #140. The backend remains the source of enforcement truth.

## Security model

The API separates anonymous catalog browsing from authenticated management:

```text
Anonymous
  → public business/catalog reads with necessary redaction, unless the `disabled` profile is selected
Authenticated user
  → public reads plus the user's existing capabilities
Registered RBAC permission
  → mutations, administration, and sensitive reads
Admin
  → existing full administration capabilities
```

`GET /api/auth/me` remains an authentication probe. A missing session returns
`401`; the frontend treats that result as the anonymous state and continues the
public catalog bootstrap. Authentication is not granted merely because a route
is public, and public read access never grants a write permission.

## Public permission contract (#185)

The authorization registry is the single backend source of truth for public
permissions:

- `asset:read`
- `root:read`
- `indicator:read`
- `report:read`
- `api_asset:read`
- `code_table:read`
- `field_mapping:read`
- `lineage:read`

These codes correspond to the public catalog families and their existing
redacted/read-only projections. They are not a blanket `*:read` rule:
`upstream:read`, `push:read`, `metadata:read`, `operation_log:read`, and all
`system:*:read` codes remain protected because they cover admin detail,
ingestion, audit, or system-management data.

The effective permission snapshot is:

```text
anonymous (internal/strict) = public permissions
anonymous (disabled)        = no public catalog permissions
valid authenticated         = public permissions ∪ role permissions
admin                       = existing full registered permission set
```

The role UI requests `/api/system/permissions?assignableOnly=true`, while the
unfiltered endpoint continues to expose the complete permission registry. A
role payload and role response contain only role-assignable incremental codes;
legacy public mappings are ignored on normalization and hidden from counts.

Indicator Development uses the existing `indicator:read` grant. That permission is inherited by enabled accounts and by guests when the public catalog is open. Losing the session's active user or role state invalidates work in flight. Removing an explicit role mapping for an inherited public permission does not revoke public reads. The Worker pins the admission scope and guest responses use the deployment's public projection. AI management still requires the existing system parameter permissions.

## Explicit anonymous contract

The following routes intentionally accept anonymous requests:

| Route family | Anonymous behavior |
| --- | --- |
| `GET /healthz` | `200`; native runtime health only |
| `GET /api/capabilities` | `200`; bounded source-backed module metadata |
| `GET /api/portal/stats` | `200`; public catalog-level counts |
| `GET /api/search` | `200`; public search result projection |
| `GET /api/search/hot-keywords` | `200`; profile-projected recommendations; legacy clients receive popular searches and ordinary AI examples. Development goals require `includeDevelopment=true` and the same catalog grant and switches as the stream |
| `GET /api/search/recommendations` | `200`; shares the `/api/search` public-catalog gate and per-request profile. Returns `status=disabled` with an empty list when RAG is not enabled; never bypasses `PUBLIC_CATALOG_PROFILE` |
| `GET /api/ai/status` | `200`. The browser receives effective readiness for the model and selected retrieval mode. Emergency stop or unreadable model settings returns `{"enabled": false}`. Eligible guests and signed-in users receive `indicatorDevelopment: true` and a non-identifying `indicatorDevelopmentScope` when indicator development is enabled |
| `POST /api/ai/ask`, `POST /api/ai/ask/progress`, `POST /api/ai/ask/stream` | Same public-catalog gate and per-request profile as `/api/search`. Single-turn metadata Q&A and optional read-only indicator development on the stream. Both default to off. The server validates citations against the caller’s catalog and rechecks the development grant before publication. Neither flow executes SQL or accesses business values |
| `GET /api/system/menus` | `200`; enabled, non-management navigation entries only; `disabled` returns an empty list |
| `GET /api/assets/*` | `200`; tables, fields, DDL, facets, and summaries |
| `GET /api/field-mappings/*` | `200`; field/table mapping metadata and statistics |
| `GET /api/field-mappings/export` | `401` for guests by default; `PUBLIC_CATALOG_EXPORT_ENABLED=true` opts into profile-projected anonymous CSV export |
| `GET /api/lineage/*` | `200`; public graph metadata with sensitive nested values redacted |
| `GET /api/roots/*` | `200`; root dictionary metadata |
| `GET /api/indicators/*` | `200` for indicator metadata, including paged summaries and the explicit `/{indicator_id}/detail` route |
| `GET /api/indicator-path/tree` | `200`; enabled indicator path tree, profile-projected |
| `GET /api/reports/*` | `200` for report lists, paged summaries and details (including `/{report_code}/detail`) without audit actors. Editor options and suggestions require the permission below |
| `GET /api/reports/options`, `GET /api/reports/references/values` | `401` for guests. Reading editor dictionaries, people, and free-text history requires `report:write` |
| `GET /api/api-assets/*` | `200`; API catalog metadata without examples/credentials/audit actors |
| `GET /api/manual-code-tables` and `GET /api/manual-code-tables/{table_id}` | `200`; table-level code metadata without audit actors |
| `GET /api/manual-code-tables/export` | `401` for guests by default; `PUBLIC_CATALOG_EXPORT_ENABLED=true` opts into profile-projected anonymous CSV export |
| `GET /api/upstreams/systems` and `GET /api/upstreams/systems/{system_id}` | `200`; public system metadata; safe connection locator metadata (host/db/schema) and business contacts under `internal`, hidden under `strict` |
| `GET /api/push/systems` and `GET /api/push/systems/{system_id}` | `200`; public system/job metadata; connection fields are always excluded; people fields depend on profile |
| `POST /api/auth/login` | Authentication lifecycle; no existing session required |
| `GET /api/auth/me` | `401` without a valid identity; never returns business data |
| `POST /api/auth/logout` | Idempotent authentication lifecycle cleanup |

Set `PUBLIC_CATALOG_PROFILE` to `internal` (default), `strict`, or `disabled`.

- `internal` is the enterprise intranet catalog: anonymous visitors may read
  and search safe connection locator metadata (host, port, database, schema,
  sanitized JDBC endpoint) and business owner/contact names.
- `strict` hides connection locator metadata and person identity from display
  *and* from anonymous search: a hidden field is excluded from `/api/search`,
  `/api/upstreams/systems?keyword=`, and `matchedFields`, so it cannot be used
  as a search side channel. The [warehouse list](../api-contract.md#23-查询参数)
  applies this rule to literal and expanded keywords. Explicit filters on
  hidden owner or schema values match no assets. Sorting by a hidden column
  uses the default layer, table name and asset ID order.
- `disabled` returns `401` for anonymous business reads (including anonymous
  search) and returns no anonymous menus.

Display fields and searchable fields use the same profile policy. Credentials
(account, username, password, token, secret, credential, private key, access
key, cookie, authorization/authentication) are permanently hidden in every
profile, and JDBC/connection strings are sanitized so credential query
parameters never leak even in `internal`. This applies to URLs embedded
in free text, including nested addresses and query parameters in hash
routes. A fragment without a query keeps its ordinary text. A literal
question mark inside a query parameter does not start a new query.
All nine built-in keyword search groups apply the same policy before counting matches,
selecting synonyms and loading evidence for the current page. A match
on visible text still counts when the same field also contains hidden text.

Authentication, health checks, and the non-secret `/api/public-catalog/config`
policy endpoint remain available. Invalid profile values fail application
startup. The `admin-detail` upstream/push routes are not part of the public
family and retain their existing read permissions.

## Public business route inventory

The ordinary catalog GET routes are public by explicit router registration,
not by deleting every authentication check from the application. The public
families are:

- `/api/portal/stats` and `/api/search`;
- `/api/assets/*`;
- `/api/field-mappings/*`;
- `/api/lineage/*`;
- `/api/roots/*`;
- `/api/indicators/*`;
- report lists and details under `/api/reports`, excluding the two editor routes above.
- `/api/api-assets/*`;
- `/api/manual-code-tables/*`;
- `/api/upstreams/systems` and `/api/upstreams/systems/{system_id}`;
- `/api/push/systems` and `/api/push/systems/{system_id}`;
- `/api/system/menus`.

A route outside this inventory is not public by default. Sensitive reads,
management reads, metadata-ingestion lookups, and operation logs continue to
require authentication and/or a registered RBAC permission.

## Necessary redaction

The public projection is implemented at the FastAPI response boundary in
`backend/app/fastapi/public_catalog.py`. Ordinary catalog responses are
redacted for every caller. Guest requests use the deployed public catalog
profile. Requests with a valid signed-in identity use the `internal` projection
for ordinary catalog data reads, including on deployments with a `strict` guest
profile. Protected routes still enforce their permissions. Menu responses have
a separate rule: signed-in clients receive the service menu list, including
status and `adminOnly` presentation metadata.

- credentials, account names, internal paths and diagnostics are removed from
  ordinary catalog responses; sensitive administrative reads use explicit
  `admin-detail` routes;
- upstream catalog responses expose safe connection locators and business
  contacts under `internal`. Guests under `strict` see neither. Push catalog
  responses omit connection fields for all callers and expose business contacts
  under `internal`;
- API catalog responses omit audit actors and arbitrary parameter/response
  examples, and drop credential-like parameters;
- manual code-table and report responses omit audit actor fields;
- lineage responses remove connection-like keys, source record identifiers,
  diagnostics, and connection-string/URL values while preserving graph shape;
- guest menus contain only enabled, non-`adminOnly` business entries.

The service layer still owns data access and write behavior. Redaction is not a
replacement for backend authorization: management endpoints and all mutation
routes retain `require_permission(...)`.

## Protected and administrative routes

The following permissions are not weakened:

- `asset:write`, `root:write`, `indicator:write`, `report:write`,
  `api_asset:write`, `code_table:write`, `upstream:write`, and `push:write`
  for mutations;
- `upstream:read` and `push:read` for admin detail;
- `metadata:read` and `metadata:write` for ingestion lookup/submission;
- `operation_log:read` for audit log reads;
- `system:user:*`, `system:role:*`, and `system:param:*` for system management;
- `system:menu:write` for menu mutations.

Ordinary public catalog routes are explicitly registered without an
authentication dependency. Their matching public read codes are nevertheless
part of the effective permission contract, so a valid login can never lose a
catalog capability merely because its role omits that code.

## Frontend compatibility

Remote mode loads `/api/public-catalog/config` and hydrates identity through
`/api/auth/me` before business requests. The outcomes are:

```text
/auth/me 200 + any profile
  → authenticated user + current permissions
/auth/me 401 + internal/strict
  → anonymous user + public menus/stats/search/catalog
/auth/me 401 + disabled
  → no business data requests; show sign-in prompt
```

The shared HTTP client continues to dispatch the normal unauthorized event for
unexpected protected `401` responses, while the `/auth/me` probe suppresses the
login prompt. Public catalog requests do not depend on a successful identity.
The UI uses current write permissions to hide mutation buttons, keeps
system-management navigation out of the anonymous menu, and hides anonymous
CSV exports unless explicitly enabled. The manual-code-table and field-mapping
CSV endpoints both enforce the setting server-side and apply the public
projection before producing output. These UI controls are UX layers, not
substitutes for backend profile and RBAC enforcement.

The field-mapping export uses one projection for the entire file. It closes
the data cursor before checking access again, independently of the initial
request authentication. A changed guest profile, a disabled guest export,
or a revoked account, session or permission prevents delivery, including
the CSV header. An invalidated signed identity cannot switch to guest access
during the export.

## Regression coverage

Tests cover anonymous public reads and detail redaction, anonymous protected
reads and all mutation methods, authenticated catalog compatibility,
administrator access, public menu filtering, and the frontend anonymous
bootstrap. PostgreSQL/MySQL live validation remains CI-owned unless an isolated
local instance is configured; unexecuted live validation is reported as
`NOT RUN`, never inferred as PASS.
