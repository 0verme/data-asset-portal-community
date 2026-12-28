# Built-in AI retrieval design (Issue #568)

> Phase-by-phase engineering record. See the [configuration guide](configuration.md#ai-ask-retrieval-modes) for the current retrieval modes and the [API contract](api-contract.md#单轮-ai-问答) for the current HTTP behavior.

## Scope and current-main audit

This document records the Phase 0 audit on `origin/main` `62639cf96749eca922a717decf24b5582635efb6` (2026-11-14). It describes only the Community retrieval boundary and its compatibility behavior.

The existing semantic-answer path is already split into four responsibilities:

1. `AIAskExecutionService` performs bounded query planning, multi-query execution, reciprocal-rank fusion, candidate authority checks, progress reporting, cancellation, and overall deadlines.
2. `RagSearchService` calls the configured External Search Service through `RagSearchHttpClient`, then rebuilds table/field recommendations from current DAP metadata. The HTTP v1 request/response contract remains table/field-only.
3. `AssetsService.get_rag_candidate_catalog()` provides bounded authoritative table/field reads; `ReportService`, `IndicatorService`, and `ApiAssetService` expose existing authoritative detail reads for the other supported catalog types.
4. `AIAskService` sends only verified candidate identities to the configured OpenAI-compatible LLM, validates the returned claims against those identities, and creates the response/citations. The same executor and API/SSE routes own admission, quota, cancellation, and timeout behavior.

Deterministic count questions are classified before semantic retrieval and use the existing authoritative COUNT services; retrieval Top-K is not a count. That ordering and its no-answer-generation behavior are preserved.

The existing `SearchProvider.search()` is the single Community keyword-search implementation. It applies the configured database profile, registered entity queries, menu visibility, public-field visibility, bounded per-group limits, and partial-group errors. Its table group already returns stable `assetId`; matched field display values do not currently include the stable `fieldId`. Report, indicator, and API groups expose their existing canonical codes in `ref`, but the current AI response contract accepts only table/field candidates. These are the two smallest compatibility gaps to address. No second search SQL or catalog scan is needed.

The relevant RAG configuration is stored in the existing `RAG_SEARCH_CONFIG/DEFAULT` parameter-dictionary row (`ext_json`); AI/LLM enablement and provider credentials are deployment configuration. There is no need for a new table, migration, or independent service. Existing public catalog profiles and per-request profile calculation remain authoritative; Local search must receive the same profile and use the current detail services before any metadata enters an LLM prompt.

## Retrieval boundary

Use one small mode-aware provider boundary in front of the existing executor:

- `local`: call `SearchProvider.search()` in-process (never loop back through `/api/search`), normalize only supported catalog hits, and resolve all IDs through current DAP detail services.
- `external`: retain `RagSearchService` and its HTTP client, token, timeouts, response parsing, table/field authorization, and failure behavior.

The internal candidate identity is typed: a table is `(table, assetId)`, a field is `(field, assetId, fieldId)`, and reports/indicators/API assets use `(type, canonical code)`. Asset type is part of identity so equal raw IDs across tables cannot collide. Search match text/source/truncation/failure metadata is diagnostic evidence only; names and descriptions included in a prompt must come from authoritative detail reads. An invalid, deleted, inaccessible, or mismatched detail is discarded. A partial search or a result cap is surfaced as degraded/truncated, not as a complete catalog listing.

For Local field recall, add an opt-in internal field-ID projection to the existing SearchProvider call and its current `p_asset_field` query. Ordinary `GET /api/search` keeps its existing output shape. The service still owns SQL construction, profile/scope, and the keyword matching algorithm.

## Mode and upgrade decision table

`retrievalMode` is an optional field in the existing `RAG_SEARCH_CONFIG/DEFAULT` JSON parameter. No startup migration writes or overwrites it.

| Stored state | Effective mode | Behavior |
|---|---|---|
| New install/default config; no mode and RAG disabled | `local` | Local keyword search; no RAG URL/token or HTTP health is required. |
| Existing deployment; no mode and its RAG config is enabled | `external` | Preserve the old retrieval path, even if its token/service is currently unavailable; do not silently switch to Local. |
| Existing deployment; no mode and RAG is disabled | `local` | Deterministic default, matching the new-install default. |
| Explicit `retrievalMode=local` | `local` | Takes precedence over legacy RAG enabled/configuration; no External request. |
| Explicit `retrievalMode=external` | `external` | External only; a disabled/missing/unhealthy External setup fails closed and never falls back to Local. |
| Missing or legacy JSON `null` mode | Apply legacy inference above | No stored value is rewritten just to select a default. |
| Empty, wrong-type, or unknown mode | Invalid configuration; fail closed | Do not infer another mode or start an LLM request. |
| AI explicitly disabled or LLM configuration incomplete | AI unavailable | Do not start a semantic LLM request, regardless of retrieval mode. |

The system parameter is the only mode source; no competing mode environment variable is added. Model generation follows the effective LLM settings, including the deployment emergency stop. See [configuration precedence](./configuration.md#effective-model-settings-and-emergency-stop). The deterministic COUNT branch remains before semantic generation and is not changed into an LLM request.

Rollback requires no schema downgrade. Older code ignores the optional JSON key and retains its former RAG configuration. If an older version is restored while RAG was previously enabled, that version will continue its former External behavior; operators who do not want that behavior must disable the existing RAG configuration before rollback.

## Compatibility and regression baseline

The implementation must leave unchanged:

- External Search Service v1 HTTP payload, authentication, timeout/error handling, and no-fallback semantics.
- Existing JSON/progress/SSE response contracts except strictly additive typed candidate metadata; same routes, LLM provider, quota, admission, cancellation, and worker lifecycle.
- `GET /api/search` default projection, ordinary search visibility and per-group failure behavior.
- Current public catalog profile and menu visibility behavior.
- Existing table/report COUNT services; candidate counts are never presented as full totals.
- Remote/Mock isolation and the existing AI Tab/source-card entry point.

Phase 0 baseline on the exact synchronized main, using the isolated Python dependency path, passed **157 tests** (`Ran 157 tests in 23.833s`, exit 0). Command:

```bash
PYTHONPATH="<isolated-python-site-packages>:$PWD" python3 -m unittest \
  backend.tests.test_ai_ask_service \
  backend.tests.test_ai_ask_execution_service \
  backend.tests.test_ai_ask_api \
  backend.tests.test_ai_ask_contract \
  backend.tests.test_ai_ask_sse_contract \
  backend.tests.test_ai_ask_resource_lifecycle \
  backend.tests.test_rag_search_service \
  backend.tests.test_rag_search_contract \
  backend.tests.test_rag_search_config_storage \
  backend.tests.test_rag_search_config_seed \
  backend.tests.test_search_provider_registry \
  backend.tests.test_search_partial_failure \
  backend.tests.test_search_visibility \
  backend.tests.test_public_catalog_search_policy
```

The raw command output is retained as local task evidence outside the repository. The tests intentionally log mocked timeouts, search failures, and visibility errors; the final suite summary was `OK`.

## Phase 1 implementation notes

The Local table/field provider now calls the registered `SearchProvider.search()` directly with the per-request public-catalog profile. Stable field IDs are opt-in in the existing asset-field query, leaving ordinary `/api/search` output unchanged. The result is only a recall hint: table names, field names, descriptions, domain/layer, and parent relationships are rebuilt from `AssetsService.get_rag_candidate_catalog()` before AI prompting; malformed, missing, duplicate, or mismatched identities are discarded and reported as degraded. Search match evidence is retained for bounded response diagnostics but omitted from the LLM payload. Search errors fail closed, and caps/partial asset-group failures are surfaced rather than described as complete results.

`retrievalMode` is resolved without writing defaults. Legacy enabled External configuration remains External; disabled/no-mode defaults to Local; explicit mode wins; invalid configuration fails closed. Local mode does not require or use the External URL/token, hides the legacy URL from the browser-safe view, and never calls the External HTTP adapter. External mode still uses the existing adapter and never falls back to Local. Admin config updates preserve omitted legacy mode and other omitted settings; enabling Local requires neither an External URL nor token. No new parameter row/table/migration was added. The existing AI executor and outer SSE event lifecycle remain in place; additive candidate retrieval-source/match-evidence fields are accepted by the browser parser.

Phase 1 regression evidence is in the isolated local log `dap-568-test/logs/phase1-ai-retrieval-regression.log`; it includes the baseline AI/RAG/search/visibility modules and Local mode/identity/config tests. The frontend parser and frozen SSE sample are updated for the additive candidate metadata.

## Risks to verify in Phases 1–3

- A Local result must not turn a display match into a `fieldId`; only a real field ID returned by the existing active-field query and confirmed by the authoritative catalog read is referenceable.
- Search group totals and `hasMore` describe bounded keyword matches, not a complete AI answer. Preserve truncation and partial-failure information.
- Legacy External mode is inferred from the existing enabled flag only when no explicit mode is stored. An explicit invalid mode must fail closed rather than select a different provider.
- Local mode must not touch the External HTTP client or require its token/URL. Explicit External must not call Local as recovery.
- Report/indicator/API links and metadata require current service detail reads plus the same public projection/redaction used by their read routes; no new detail pages or database profile are introduced.
- A live production database or external LLM is not part of local validation. Mocked/SQLite and CI-provider coverage must be reported separately from any integration that was not run.

## Phase 2 implementation notes — typed catalog assets

The Local provider now consumes the existing `report`, `indicator`, and `api` search groups in addition to `asset`. Each `ref` is only a typed hint: Local reads the current report, indicator, or API detail through its existing service, applies the same public-catalog projection/redaction as the detail route, and accepts the result only when the authoritative stable code matches. Secret-like API parameters and sample/example values are excluded before candidate construction. The executor re-reads typed details before exposing candidates to the model; stale, missing, malformed, or mismatched IDs cannot become selectable citations. Model claims must match those re-verified typed identities, and the response contract binds citations exactly to the selected candidates. External mode remains on its original table/field v1 contract and does not gain new search endpoints or fallback behavior.

Candidate, model-claim, citation, SSE, and browser identities now include `assetType`; reports, indicators, and APIs use stable string codes while tables and fields use numeric `assetId` plus `fieldId` for fields. This prevents equal codes across types from merging. The browser displays type-aware source cards and opens the existing report, indicator, API, or table detail route; no route or detail page was added. Exact table/report COUNT questions still short-circuit semantic retrieval and use their existing authoritative COUNT services. Mixed/unsupported count scope fails closed, and Top-K/retrieval candidate totals are never presented as exact counts.

Phase 2 regression evidence includes mixed typed-ID collisions, invalid/mismatched references, public projection, final detail refresh, typed claims/citations, frontend parser/source selection and route contracts, and existing exact/ambiguous COUNT tests. The combined AI/RAG/search/visibility/backend regression run passed **178 tests**; the frontend run passed **501 unit tests plus 2 API-mode contract tests**. Full frontend typecheck, ESLint, and the `VITE_API_MODE=remote npm run build` production build passed. Live database and external LLM integration are not implied by these local tests.

## Phase 3 admin configuration

The existing Remote-only, permission-gated System Parameters panel now exposes `retrievalMode` as a Local/External selector and sends it through the existing `RAG_SEARCH_CONFIG/DEFAULT` endpoint. The selected mode is separate from the optional search-page recommendation toggle. Local mode requires no External URL/token; External mode requires the existing service to be enabled/configured and has no Local fallback. The Local browser-safe view hides the stored External URL; blank URLs are omitted from updates so unrelated saves do not erase a hidden legacy endpoint. The admin is prompted to re-enter the URL if switching from Local to External while the field is blank. The selector stays read-only in Mock mode and is disabled when `canEdit` is false. No new endpoint, parameter row, schema, or migration is introduced. Existing route RBAC remains `system:param:write` for updates.

## Phase 3 acceptance

Before preparing the reviewable PR, rerun the agreed AI/RAG/search/backend and frontend gates on the final Phase 3 diff; inspect the complete change set; verify no database/schema/migration/service expansion, secret, private-edition route, or remote repository-setting change; and record any build advisories and live integrations not run. Phase 3 does not authorize push, merge, or deployment.

## Phase 3 frontend acceptance

AI Ask Remote-fixture browser regressions passed **42/42** across Chromium and WebKit, including new typed report/indicator/API citation-card route tests (**6/6**) and existing table/field source navigation, SSE/progress, cancellation, error, and exact/ambiguous COUNT scenarios. Static Mock AI E2E passed **4/4** and made no remote AI request. These browser tests use fixtures; they do not establish live backend, database, External RAG, or LLM integration. One invocation initially omitted `VITE_API_MODE=remote` and therefore exercised Mock instead of the intended intercepted Remote fixture; the explicit Remote rerun passed all 42 tests. A first rerun also caught that the new source-card accessible label used a display name instead of the pre-existing stable table/field name; the label now preserves the stable identity. A typed-route assertion was corrected to permit the intentionally preserved search query while checking the route pathname and asset code.

## Phase 3 final local verification

- Backend AI/RAG/search/config/typed-detail regression selection: **233 tests PASS**. This includes the existing admin config API round-trip updated with `retrievalMode`, config persistence/legacy inference, and route RBAC. Community boundary plus FastAPI residual-boundary tests: **6 PASS**; Repository Public Data Guard scanner tests: **18 PASS**.
- Frontend unit/API-mode: **501 + 2 PASS**; ESLint, full typecheck, and `VITE_API_MODE=remote npm run build`: **PASS**. Build retains the non-blocking `%VITE_DEFAULT_ACCENT%` missing-value warning and >500 kB bundle advisory. No dependency manifest changed.
- `demo/validate_demo_data.py --strict`: **PASS**, 394 files scanned, BLOCKER=0 and SUSPICIOUS=0. `git diff --check`: **PASS**.
- Live database, production data, External RAG Service, and LLM integrations: **NOT RUN**. No schema/migration, new service, private route, remote repository-setting change, push, PR creation, merge, or deployment is part of this local verification.

## #776 P1–P2 · Indicator evidence

This section records the original P1–P2 behavior. For the current two modes, indicator approvals and migration of saved Hybrid settings, see [retrieval configuration](configuration.md#ai-ask-retrieval-modes).

DAP owns indicator identity, authorization, registration and bindings. The External search service discovers and ranks candidates within its approved table/field index. The internal Ask identity continues to be `(assetType, assetId, fieldId)` within one catalog projection. For fields, `assetId` is the parent. An indicator has its canonical string code and no field parent. Its source and result field are registered relationships, verified against current projected targets.

| DAP mode | Table and field candidates | Explicit indicator code or name |
| --- | --- | --- |
| Local | Existing in-process catalog search | Bounded exact lookup using the existing indicator service and menu/profile policy. Exact code takes priority. Multiple visible exact names require a code. |
| External | Existing HTTP v1, followed by DAP authority checks | Unsupported by v1. The response can preserve verified location leads, and states the missing registration evidence. External failure remains a retrieval failure. |
| Hybrid | External v1 when the existing source, scope and generation gates permit it, combined with Local | The existing Local branch provides the exact lookup and registration. The exact indicator and its verified endpoints take priority within the existing candidate caps. |

The HTTP v1 request and response, index schema, Embedding model and release protocol are preserved. Old table/field indexes continue through the existing External configuration. Hybrid continues to require its existing authorization and index provenance proof. This increment adds no typed wire endpoint, exported indicator document, configuration key or schema migration.

The `indicator-evidence` execution diagnostic uses the existing step format. `available` denotes verified requested registration evidence. `unsupported` identifies the v1 type boundary. `degraded` covers ambiguity, incomplete details or missing evidence obligations. `unavailable` indicates that the applicable authority lookup could not complete. These diagnostics report type and evidence coverage independently of `answer` and `done`, with no asset counts or unverified identities in the diagnostic payload.

### Indicator answer obligations

An explicit formula request requires a verified target and a projected, complete registered formula. A source request requires the current registered source table and its verified identity. The result-field obligation additionally requires the verified field bound to that table. Definitions and statistical scope each use their own registration value. An unknown applicability condition is reported as a gap. Registered values remain available as evidence of the catalog definition.

The selector still returns only allowed candidate keys. DAP renders the registered facts it can cite and tracks exactly which requested roles appear in the bounded answer. Missing, ambiguous, clipped or unverifiable facts cannot cause an `answered` result. Bare code/name identification needs only the verified identity. A formula-only ask does not depend on the source binding. Questions about all input fields remain partial until those inputs are individually verified. The historical trace/comparison rules remain in place for existing report and table-field questions.

Regression entry points include `backend.tests.test_indicator_answer_contract`, the existing `test_answer_evidence` and `test_ai_ask_r4_completeness`, and the Ask AI browser suite. See [#776](https://github.com/0verme/data-asset-portal-community/issues/776) for the recorded three-mode replay and the P2 review gate.
