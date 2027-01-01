# Backend configuration

`backend/.env.example` is the first-deployment template, not an inventory of every
runtime knob. Advanced settings remain supported in code and are listed here for
operators who need them.

## Minimum SQLite Remote deployment

```env
APP_SECRET_KEY=<strong-random-secret>
ASSET_DB_PROFILE=primary
```

For an isolated SQLite Remote deployment, set `primary` in
`backend/configs/database.yaml` to a persistent path writable by the service account.

```yaml
profiles:
  primary:
    type: sqlite
    database: /var/lib/data-asset-portal/portal.sqlite
```

Follow the [deployment sequence](../DEPLOYMENT.md#11-recommended-deployment-sequence) to migrate the schema, create an administrator and serve over HTTPS. Production builds default to Remote. Development servers default to Mock. An explicit Mock build requires both `VITE_API_MODE=mock` and `DAP_STATIC_MOCK_BUILD=1`. An explicit empty or unknown build mode fails.

See the [configuration inventory and deployment matrix](configuration-inventory.md) for conditional inputs, including database passwords, AI credentials and the offline Release tag.

## 环境文件加载顺序

ASGI、`schema_migrate.py` 和 `create_admin.py` 使用同一加载器。进程已注入的值优先，包括显式空值；未注入的项依次从仓库根目录 `.env`、根目录 `.env.local`、`backend/.env`、`backend/.env.local` 补齐，后者覆盖前者。AI worker 继承有效进程环境。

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

### 可信代理头

`ASSET_TRUST_PROXY_HEADERS` 默认为 `false`。只有 FastAPI 监听受保护的 loopback、所有外部请求都经过受信代理且客户端无法绕过该代理时，才启用此设置。应用使用 `X-Forwarded-For` 的第一项作为审计地址。启用前由受信入口丢弃客户端提供的转发地址，并写入代理核实的地址；单级 Nginx 按[部署手册](../DEPLOYMENT.md#92-https-production)覆盖该头。可绕过代理或未经核验的多级拓扑保持默认值。

Uvicorn 也可先根据受信代理的转发头改写请求的对端地址和协议。应用开关只控制 DAP 自己读取该头的行为。如果部署需要完全忽略转发头，在保持应用开关关闭的同时，给 Uvicorn 加上 `--no-proxy-headers`，再重启服务。保留 Uvicorn 的转发处理时，限制其受信代理地址并验证代理覆盖了客户端提供的头。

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

## 配置归属与演示站重置

| 配置职责 | 权威来源 | 生效阶段 |
| --- | --- | --- |
| 运行环境、Secret、基础设施限流、部署熔断 | 进程 ENV 和后端 dotenv | 启动、进程初始化或调用前。更换 ENV 后替换进程。 |
| 数据库连接参数 | Database YAML 与必要部署 Secret | 已选 profile 合并 defaults。独立密码、驱动路径和有限 Worker 超时的覆盖见后文。 |
| 后台运营配置 | 数据库专用配置与安全缺省 | API 与 Worker 每次使用当前配置。浏览器在读取或刷新相关配置后生效。 |
| 演示站运营基线 | 服务器本地审核过的 `personal-overrides.json` | 初始化、全量重置或运维显式恢复时，通过服务写入 DB。 |
| 标准演示数据、菜单默认与内置权限种子 | 仓库 Seed 和权限契约 | 初始化或全量重置。 |
| 构建及专项工具配置 | 对应专项契约 | 构建、代理、采集、运维或测试阶段。 |
| 内部固定参数 | 代码常量 | 随版本发布。 |

逐项字段类型、默认值、存储、消费者、热更新与依赖使用既有注册表维护。
按[字段矩阵](configuration-inventory.md#后台运营配置归属与重置策略)核对基线。
后台入口及源选择如下。

| 系统管理入口和 API | 字段组与有效值 |
| --- | --- |
| AI 管理 / `GET, PUT /api/system/ai-llm-daily-quota` | 每日上限为 `item_value` 正整数，模型与两项开关等字段在 `ext_json`。优先执行部署应急停用，模型可用性还依赖 Key 和并发配置。 |
| AI 管理 / `GET, PUT /api/system/rag-search-config` | 从保留 DB 配置读取。旧记录缺少模式时按现有规则推导。当前页面将外部 `strategy` 作为只读状态展示，兼容 API 可写该保留字段，外部检索的实际算法由外部服务决定。 |
| AI 管理 / `GET, PUT /api/system/indicator-authorization` | 查看已审范围，按登录账号和用途确认、收窄或撤销。决定与回执在[受信指标目录](#受信指标检索)中单独持久化，默认未授权。 |
| 站点品牌 / `GET, PUT /api/system/branding-config`、`POST …/reset`、`POST …/assets/{kind}` | 共用 DB 中的双语站点、首页、登录和外观字段；访客经 `GET /api/system/public-config` 读取。页脚仅支持外链显示开关。固定关闭的快速登录没有可运营开关。 |
| 首页推荐 / `GET, POST /api/system/search-hot-keywords`、`PUT, DELETE …/{id}`、`PATCH …/{id}/status`、`POST …/restore-defaults` | DB 中的关键字、分类、排序和启用状态。ID 和时间戳由存储生成。公开接口仍应用分类、鉴权和启用过滤。门户只对与内置默认项的分类、文案完全相同的条目显示双语标签；公开接口不区分同文同类条目的来源。管理页和点击提交仍使用原文，其余推荐内容原样展示。 |
| 首页推荐分组 / `GET, PUT /api/system/search-hot-keywords/groups` | 保留参数 `p_code_item.ext_json` 的 `HOME_RECOMMENDATION_GROUPS/DEFAULT` 行。默认问 AI 示例、指标研发、热门搜索依次为 10、20、30，默认显示。首次更改时写入，旧库读取缺省值。普通启动、升级及 NO_UPDATE 保留保存值，主动演示重置读取经审核的 `homepage.groups`。 |

### 运营基线之外的后台数据

| 后台/API 与存储 | 字段、类型和缺省 | 生命周期与敏感性 |
| --- | --- | --- |
| 菜单 / `/api/system/menus`；`p_menu` | `code`、`name`、`icon`、`path`、`desc` 为字符串，`order` 为整数，`navPlacement` 为 `primary/more`，`adminOnly` 为布尔，`status` 为启停枚举。新增默认图标 `grid`、位置 `more`、非管理员专用、启用，省略排序时追加。 | DB 可热更新。演示重置回标准菜单。路径、导航可见性和匿名菜单能力与经审核部署共同确认，排除通用运营基线。 |
| 参数字典 / `/api/system/param-dicts` 及 `…/categories`；`p_code_category`、`p_code_item` | 分类和条目的编码、名称、值、说明等字符串，展示顺序整数，启停枚举，外部扩展由相应业务契约解读。各项默认来自分类和业务 Seed。三类保留配置通过专用 API 管理。 | 后台写入后按字典缓存契约失效。业务参考数据回标准 Seed，排除整表和自由扩展，可能涉及内部业务值。 |
| 用户 / `/api/system/users`、角色 / `/api/system/roles`、权限 / `/api/system/permissions`；`p_admin_user`、`p_role`、`p_role_permission`、`p_permission` | 账号、名称、角色为字符串，状态/角色启用受契约校验，角色授权为注册权限编码集合；内置角色与公开授权由代码定义。密码散列和最近登录属于身份与安全状态。 | 请求复核身份和授权。由可信 host-local 安全准备步骤重建审批过的账号和权限。默认 Community 管理员不进入公网 Seed。排除 JSON 导出。 |
| 当日 AI 用量 / AI 管理只读显示；`p_ai_llm_daily_usage` | 全站 `GLOBAL`、上海业务日、非负已用计数。 | 正常按日滚动。演示重置停写后从已验证的备份续接当前业务日，避免额外放量。排除 JSON 导出。 |
| 审计、会话和其它业务管理数据 | 操作日志含身份、时间和变更信息。会话及普通 CRUD 数据各使用既有模型。 | 审计留在受保护备份或现场审计体系，在线重置库从新周期开始。业务数据恢复 Seed，游客临时变更清除。排除 JSON 导出。 |

### Remaining configuration sources

- `ASSET_AUTH_DB_PROFILE` 仅在数据库 facade 复核旧部署的一致性。移除前须验证受支持升级来源已经固定 `ASSET_DB_PROFILE`，并完成至少一个正式版本的弃用通知。上线前核对服务及脚本层是否还有旧赋值。
- `VITE_DEFAULT_ACCENT` 是构建与首屏引导参数。运行时品牌色读 DB 或 Mock 缺省，用户已保存的外观优先。刷新过程中可能有不同阶段的颜色。首页主题色无需为站点运营变更重新构建。
- `APP_LOG_MAX_BYTES` 和 `APP_LOG_BACKUP_COUNT` 只在文件 handler 中有读点。标准 ASGI、仓库 systemd 和 Community launcher 无该初始化调用。仓外启动器仍为 UNKNOWN。获授权确认后决定登记为专项入口或清理该 handler。
- ENV 的 DB profile、密码和驱动路径选择与数据库 YAML 分层。启动顺序和 DSN 优先级沿用现有启动器及数据库契约。没有其它后台配置 ENV 回退。复杂部署诊断、首屏色优化、复杂扫描以及独立 Viewer 升级继续单独跟踪。

## Optional single-turn AI asset Q&A

The AI Q&A feature is **disabled by default** and is separate from deterministic
`GET /api/search` and optional RAG recommendations. It only accepts a single
metadata question and uses the existing server-side RAG HTTP adapter plus an
OpenAI-compatible LLM Provider. DAP does not load an embedding model/vector
index or let the browser access the LLM endpoint.

| Setting | Default / bounds | Purpose |
|---|---|---|
| DB `enabled` | `false` | Saved Ask AI switch. |
| `AI_LLM_FORCE_DISABLED` | unset | Deployment emergency stop for all model dispatch. Unset or explicit `false/0/no/off` permits normal resolution. Any other explicit value (including blank or invalid) stops dispatch. |
| DB `indicatorDevelopmentEnabled` | `false` | Saved child switch. Requires the Ask AI switch and the existing indicator authorization. |
| DB `baseUrl` | required when enabled | OpenAI-compatible API base URL. HTTPS is required except HTTP loopback; URL credentials, query strings and fragments are rejected. |
| DB `model` | required when enabled | Server-side provider model identifier. |
| 模型 API Key | 启用前须填写 | 在 AI 管理录入，后端按服务地址加密存储，管理接口仅返回配置状态。 |
| DB `timeoutMs` | `30000` (250–60000) | Absolute Provider request/response deadline, including streaming-body delivery (not only per-read inactivity). |
| DB `maxTokens` | `3072` (64–4096) | Output token ceiling; raised to reduce truncated structured answers. |
| `AI_LLM_MAX_CONCURRENCY` | `2` (1–16) | Non-blocking Provider concurrency bound. |
| DB `disableThinking` | `false` | Optional explicit Provider-specific `thinking: {"type": "disabled"}` parameter; omitted unless set to true. |
| `AI_ASK_MAX_CONCURRENCY` | `2` (1–16) | Active AI questions per ASGI worker process. |
| `AI_ASK_MAX_QUEUE` | `4` (0–128) | Bounded waiting questions per ASGI worker process. |
| `AI_ASK_QUEUE_WAIT_MS` | `5000` (0–10000) | Maximum admission queue wait before returning `llm_busy`. |
| `AI_ASK_WORKER_TIMEOUT_SECONDS` | `115` (1–600) | Hard deadline for the isolated worker process. |
| `AI_ASK_DB_TIMEOUT_SECONDS` | `10` (1–60) | Database connect/socket/statement timeout passed into the isolated worker. |

Use **System management → AI management** to save both switches and the non-secret model settings. These changes take effect on the next request across API and worker processes. Indicator Development is available when both switches are on, Ask AI is ready, and the caller has the existing `indicator:read` grant. Guests can use it within their public catalog scope. Disabling Ask AI preserves the child setting.

### AI Ask retrieval modes

在「系统管理 → AI 管理」配置 RAG。该配置与问答总开关、模型凭据分别保存。新库的 RAG 外部服务开关为关闭，未显式保存模式的旧配置按开关映射到 Local（关）或 External（开）。

| 模式 | 问答检索 |
| --- | --- |
| Local | 读取当前授权的 DAP 目录。 |
| External | 使用启用的外部 RAG 服务，并以当前目录复核返回的表、字段及父表。 |

#### 迁移已保存的 Hybrid

问答只派发 Local 或 External。已明确选择的模式不变。未填写模式仍按开关推导。显式旧值 `hybrid` 受额外的核验约束，不能用删键代替迁移。读取不改库，历史回答仍按原事件回放。

| 旧 Hybrid 状态 | 问答行为与迁移 |
| --- | --- |
| RAG 未启用 | 使用 Local，管理员可保存 Local。 |
| RAG 已启用且核验通过 | 以当前主体核验服务配置、授权、索引来源、完整覆盖与运行代次后才可走 External。管理保存时按当前管理员重新核验，每题仍按实际提问人核验。 |
| RAG 已启用但核验失败或条件不明 | 管理页提示原因。问答不发送搜索，也不切到 Local。管理员可修复后重新检查，或主动选择 Local。 |

普通门户的关键词检索和可选的相关推荐独立运行。选择 Local 不会关闭已经启用的外部推荐。

- 管理员可保存 Local，或准备好授权服务、URL 和页面 Token 后显式保存 External。旧客户端仅修改条数等其他字段时保留原模式。拒绝新写入 `hybrid` 或显式 `null`。
- 从旧值迁移到任一模式时，后端在原配置 JSON 内写入 `requireIndexProof: true`。此后切到 External 必须验证运行索引及代次。管理更新不能取消这项约束。来源错误、过期或证明缺失时不发送搜索请求，也不回退到 Local。现有普通 External 未启用该约束时沿用原有准入条件。
- 这项设置不授予指标、目录或其他用途的访问权限。完整备份、验证、混合版本和回退步骤见[运行索引核验](../DEPLOYMENT.md#external-运行索引核验与旧配置迁移)。

启用 External 前在 AI 管理填写服务根 URL 和认证 Token。同机可用回环 HTTP，跨主机使用 HTTPS。根 URL 不带路径、凭据、查询串或片段。Token 经后端加密保存在独立凭据表，浏览器不持久化该值。兼容字段 `strategy` 不选择远端执行策略。普通关键词搜索独立于 RAG 推荐及 AI 问答。[HTTP 契约](api-contract.md#统一搜索)

### 受信指标检索

后端原生启动入口在 External 模式下为普通流式问答及指标研发使用同一套配置。两个用途分别审批，默认均未授权。先满足 External 的服务根地址与表字段服务认证要求，以及问答总开关和模型配置。研发还要求研发子开关。服务根地址必须与指标审批完全相符，指标 Token 必须独立。

在后端配置 `DAP_INDICATOR_SEARCH_DIR`，使用规范绝对路径。仅使用由后端账户独占的持久目录（0700）、普通文件（0600）和支持持久化写入的本机文件系统。仅支持具备 `metric_identity_dir` 和[稳定身份登记](#指标身份登记和恢复)的文件型 SQLite。PostgreSQL 的表字段投影继续可用，指标类型返回不支持。

**标准授权的先决条件**　[服务间协议](catalog-snapshot.md#指标标准授权协议)默认关闭。[合成演示模式](adr/004-standard-demo-indicators.md)仅适用于维护者指定、使用随版本交付的公开合成数据的 `public_demo`。受管流程核对每个指标的稳定身份、编码、名称、含义、登记公式、业务口径、来源及[逐属性依赖](../demo/indicator-dependencies.json)。清单长度由当前种子和[容量预算](catalog-snapshot.md#授权与容量)共同决定。禁止自动纳入新增范围、任意敏感值或未知依赖。依赖不授予独立表字段搜索权。实际使用者须具备整个登记范围的读取权限。真实数据及其他环境不能使用此例外。

| 文件 | 来源与校验 |
| --- | --- |
| `projection.json` | 受信流程核实的完整投影清单。专用快照监听的 `--typed-indicator-policy` 必须指向同一文件。 |
| `service.token` | 指标服务独立 Secret，1 至 4096 个可打印、非空格 ASCII 字符。不可与表字段服务 Token 共用。 |
| `demo-admission.json` | 标准演示登记，最多 4096 字节。维护者的部署决定及自动核验结果，不能与旧评审记录并存。 |
| `setup.lock`、`setup.pending`、`setup.completed` | 互斥及初次登记的连续性标记。中断后以完全相同的输入重试。保留标记，已完成的初始化不重授权限。 |
| `reviewed-admission.json` | 仅兼容原独立批准流程，最大 4096 字节。仅允许下述七个字段。不得由业务授权界面或维护任务生成。 |
| `admission.sqlite3` 与 `admission-<序号>` | DAP 在应用库之外持久化授权、撤销、发布记录及独立的顺序校验标记。保留全部历史，禁止编辑、删除或用备份覆盖。 |

两种登记只选一种。演示登记含 `mode=public-demo/1`、`decisionRef`（可追溯的维护者决定编号）、`serviceUrl`（已保存的 External 根地址）、`buildCertificate`（指标构建叶证书指纹）和下述六个公共字段，不接收 `review`。构建、查询与表字段叶证书必须互异。更换证书、服务或模型须按部署变更处理，禁止修改旧材料冒充原绑定。

旧评审记录中的 `protocol` 固定为 `indicator-admission/1`，`profile` 固定为 `public_demo`。`catalogId` 和 `workloadId` 必须与目录及受信构建主体一致。`review` 是可追溯的评审材料摘要，`queryCertificate` 是查询叶证书 DER 字节的 SHA-256 摘要，`modelRevision` 是已核验的目标模型修订。三个摘要均为 64 位小写十六进制值。记录仅用于校验已批准的绑定。测试材料、代码复审或摘要本身不能替代独立安全批准。

**授权与诊断**　维护者明确指定演示账号和用途后可[首次登记](../deploy/demo/README.md#合成演示初始化)，管理员在[指标授权与索引](ai-indicator-development.md#确认标准授权)中确认受众及用途。使用者不需要手工计算摘要或搬运回执。每次真实发布由服务提交回执，门户核验后记录代次和授权版本。同范围的正常发布、兼容升级或重启无需逐次人工签收。标准授权的能力检查会对符合条件的用途执行在线探测，实际查询另行核验。问答总开关、研发子开关、表字段健康状态、指标发布状态和当前账号两个用途的可用性须分别检查。

**现有部署兼容**　尚未登记标准授权的旧实例继续识别 `approval.json`，其中包含 `profile`、`serviceUrl`、`purposes` 和独立核实的 [`publication`](../examples/typed_indicator_v1/README.md)。旧实例的 `last-approval.json` 与 `retired-<代次摘要>` 必须保留。旧配置本地预检继续绑定同一工作负载账号。发现演示登记、初始化标记、评审文件、标准授权数据库或顺序标记后不得退回旧回执。配置损坏、停用历史不连续或凭据缺失时保持拒绝，按[部署手册](../DEPLOYMENT.md#启用受信指标候选)处理。

每个隔离进程按题复核。凭据、证书、完整回执和票据不传给浏览器或模型。已选 External 时，指标未配置、服务失败或授权失效均不会转为本地检索。保留 Local 的基础目录能力。已启用的旧 Hybrid 行在管理员完成迁移前不能启动类型化指标检索。显式保存 External 后仍需按用途授权。本设置不改变普通门户搜索、COUNT 或匿名权限。

### 模型与检索凭据

凭据只通过「系统管理 → AI 管理」设置。管理员可先保存合法参数，再录入密钥。密钥用密码框输入，保存后只能更换或移除。测试使用未保存的输入，未填写凭据时仅可复用已绑定同一地址的密钥。服务开关单独生效。凭据变更不要求重启，也不会退出登录。已发出的请求可按原设置完成。

- 模型测试用固定短消息请求 `/chat/completions`，不发送目录内容。发出后消耗一次站内额度并可能产生供应商费用。获取模型调用 `/models`，不支持该接口时可手动填写模型名。
- RAG 测试检查 `/healthz` 和 `/readyz`。结果只说明健康与就绪，不能代替授权、索引或召回检查。获取模型和 RAG 测试不扣问答额度。
- 使用迁移 [0033](../backend/schema/README.md#ai-服务凭据)。服务端以既有强随机 `APP_SECRET_KEY` 为根，用 HKDF-SHA256 加独立随机盐，按用途派生 AES-256-GCM 密钥。每次保存使用新随机数，绑定服务类别和地址。根密钥不入库。所有 API 与 worker 须使用一致、持久的根密钥。切勿把演示账号和真实密钥放在公开实例中。
- 备份数据库时另行保护根密钥。轮换根密钥会使原有会话和密文失效，先停用相关服务，准备好供应商凭据，轮换后重新登录、录入和测试。仅更换供应商凭据不改变根密钥。换地址后需要重新录入凭据。

### Effective model settings and emergency stop

The protected management endpoint returns the saved switches, a configuration source
and effective model availability. An absent row (`absent`) and the historical
quota-only seed with SQL NULL (`quota_only`) use the community defaults.
A valid older object (`legacy`) uses its saved settings with defaults for absent
fields. A saved indicator switch (`stored`) has priority over the default.
Empty text, JSON null, arrays, empty objects, malformed JSON, invalid field
types and unreadable storage deny model calls. The admin endpoint reports a
safe error for damaged or unreadable storage. A missing key or invalid shared
concurrency also denies calls. Saved credentials are encrypted in `p_ai_credential` and bound to the exact service address.

To stop model calls on every replica, apply `AI_LLM_FORCE_DISABLED=true` to all
API and worker process environments and replace or drain processes still running the
old environment. Confirm `/api/ai/status` reports disabled. A process consults its
own environment before each dispatch. Calls already sent can finish under their existing
deadline and quota. A reserved attempt stopped before dispatch uses the normal refund.
Removing the override and replacing the affected processes restores the saved switches.
No row update or schema migration is required.

The multi-stage Ask AI execution budget is 105 seconds. SSE proxies and the browser must allow the worker deadline plus admission and cleanup time. The browser uses an AI timeout of at least 125 seconds with the
default worker deadline. If you raise the worker timeout, check the frontend
`VITE_API_TIMEOUT` and proxy timeout together.

The Provider timeout and token ceiling are database settings. Deployment
capacity values use their documented defaults when unset. The optional
`disableThinking` setting controls the Provider-specific thinking parameter.

### Upgrade from legacy AI environment settings

API processes, management and Workers load saved AI preferences from the active
database. The seven legacy variables are inputs to the one-time compatibility
CLI. Their production runtime consumers have been retired.

| Historical input | Saved AI setting |
| --- | --- |
| `AI_ASK_ENABLED` | `enabled` |
| `AI_INDICATOR_DEVELOPMENT_ENABLED` | `indicatorDevelopmentEnabled` |
| `AI_LLM_BASE_URL` | `baseUrl` |
| `AI_LLM_MODEL` | `model` |
| `AI_LLM_TIMEOUT_MS` | `timeoutMs` |
| `AI_LLM_MAX_TOKENS` | `maxTokens` |
| `AI_LLM_DISABLE_THINKING` | `disableThinking` |

1. **Existing deployment.** Back up the database and the previous environment
   privately. Keep the seven legacy inputs available to the migration command.
   Use the candidate release's Python and the same process environment and
   profile as the service. Drain and stop old API and worker processes for
   the cutover. Apply/verify schema migrations normally before migrating
   preferences. Set `AI_LLM_FORCE_DISABLED=true` for the cutover if the
   provider should remain unavailable during checks.
2. Preview field names, commit the plan, then confirm no work remains. None
   of these commands print values or contact the model provider.

   ```bash
   "$PY" backend/scripts/migrate_ai_llm_env.py --profile "$ASSET_DB_PROFILE"
   "$PY" backend/scripts/migrate_ai_llm_env.py --profile "$ASSET_DB_PROFILE" --apply
   "$PY" backend/scripts/migrate_ai_llm_env.py --profile "$ASSET_DB_PROFILE" --verify
   ```

   If the deployment sets its profile in the dotenv file, pass the explicit
   profile name in place of the shell expression. A missing preferences
   record or historical SQL NULL accepts the old inputs. An existing saved
   object can be supplemented only with the missing historical child switch.
   Bad storage, malformed settings or missing deployment prerequisites stop
   the migration. Resolve the issue and repeat the preview. An explicit
   saved `false` and the daily limit and usage are preserved.
3. Remove the seven old assignments from the process environment, dotenv
   layers and launchers. Remove `AI_LLM_API_KEY` and `RAG_SEARCH_SERVICE_TOKEN`
   as well. They are not read or imported. Enter credentials in AI management.
   A fresh import without a saved key starts with AI disabled. Backfilling
   only the missing child switch preserves the saved parent switch. No model
   request can be sent until a key is bound to the saved URL. Keep the
   emergency stop and runtime capacity controls as required. Start the candidate release
   and verify the expected settings and availability through AI management
   and `GET /api/ai/status`. Release the emergency override after acceptance.
4. **New deployment.** Apply schema migrations and keep the default AI
   settings or save approved values in AI management. Migration is only
   required when importing legacy inputs.
5. **Public Demo.** Under the shared operations lock, complete steps 1–2
   before exporting the reviewed baseline from the existing database. Verify
   the export and install the reset/update wrappers before enabling scheduled
   jobs. Remove the legacy assignments after the isolated reset and staged
   service checks pass. Use the [Demo runbook](../deploy/demo/README.md).

升级自按 Provider HTTP 请求次数计量的版本时，保留当天已有用量。升级后新增请求立即按问答计次，多次 Provider 调用仍共用一次问答额度。北京时间午夜重置当日累计值。当前计数口径见 [API 契约](api-contract.md#全站每日-ai-问答次数额度issue-549-后续语义修正)。

If a release must be rolled back, keep the verified DB setting when the
previous release understands it. Restore the saved process environment for
older releases that require it. Restore the pre-upgrade DB backup only when
the DB itself needs rollback and account for writes and quota usage since
the backup. Reapply the emergency stop before investigating unexpected model
availability. During an emergency stop, verify that the rollback target honors
the deployment override. For a version that predates the override, disable Ask
AI using the saved settings or environment inputs that the target version
actually reads. Verify `GET /api/ai/status` reports `enabled=false` on every
target replica before reopening traffic. The legacy import CLI remains available
for direct upgrades from releases that used these variables.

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

See the [environment file order](#环境文件加载顺序) for how CLI tools, ASGI and workers obtain effective environment values.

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


## 门户参数字典

门户运行选项使用[参数字典](./parameter-dictionary.md)。专属配置由 AI、检索、品牌和首页推荐各自的后台入口管理，继续使用本页和配置注册表描述的来源优先级及故障行为。

## 静态来源候选试点

合并 #807 后，静态来源候选使用应用元数据库内的一条试点配置。启用时由授权管理员通过管理 API 保存物理目录身份、观察作用域及保鲜窗口。该功能沿用 `ASSET_DB_PROFILE`，没有新增 ENV、YAML 键或系统参数字典项。[启用流程](reference-candidates.md#启用试点) · [HTTP 契约](api-contract.md#静态来源候选)

## 机器只读入口

P1a 通过显式启动 `python -m backend.open_catalog --state-dir <私有目录> serve --catalog <catalogId>` 启用。Web ASGI、普通部署和公网 Demo 默认不运行此监听器。可使用 `--port` 调整默认 15101。只绑定 IPv4 loopback，关闭代理头信任和 Uvicorn 访问日志。专用入口必须使用同一主机的本地 POSIX 文件系统、文件型 SQLite 和单进程；共享文件系统、其他 Provider、热迁移/进程内存恢复尚无认证。

部署管理员创建仓外 0700 目录及空 0600 普通文件 `audit.jsonl`；目录及文件归监听器的受信 OS 用户所有。使用者不得取得该本地账号或写权限。目录路径和父目录须由部署方控制，支持 Unix socket、文件锁与 fsync。每个目录/数据库仅允许一个受控入口。目录维护者提交允许的表 ID/名称、字段 ID/名称及属性；部署管理员审核后按以下顺序装配。

1. 启动后从 `epoch` 读取此次进程的挑战值。`issue --scope catalog.search --scope catalog.table.schema --days 30 --output-fd FD`（全局 `--state-dir` 放在子命令前）生成一次性交付包。调用方用 `os.pipe()` 创建私密管道，以 `subprocess.Popen(..., pass_fds=(write_fd,))` 传入 ≥3 的写端 FD，关闭自己的写端并从读端解析一次 JSON。把 `token` 交给指定工作负载，只将 `credential` 写入策略。不得把发行包存到磁盘、终端记录、命令参数或 HTTP 日志。
2. 在该目录原子替换 `policy.json`，权限 0600。顶层字段为 epoch、catalogId、revision（递增正整数）和 accounts。每个账号有 subject、role、tables、tokens；subject 使用非个人标识，运行时命名空间为 machine/。role 必须是现存启用角色，包含显式 metadata:read 授权；授权核心还检查 asset:read。每个 Token 各自列出 scopes、keyId、issuedAt、expiresAt 和绑定当前 epoch 的 digest。期限为 UTC Unix 秒，最长 30 天。
3. tables 每个元素形如 `{"assetId":10,"name":"orders","searchable":true,"domain":"sales","fields":[{"fieldId":7,"name":"amount","searchable":true,"dataType":"INTEGER"}]}`。qualifiedName、domain、dataType 均可省略；searchable 默认 false。表名与字段名必须和登记值精确相符。每主体最多 128 张表、合计 512 个字段、8 枚 Token；每策略最多 32 个主体、1 MiB。维护者须在恢复、覆盖或重新同步导致 ID 语义变化时重新核准。
4. 执行 `activate`，收到 `active <revision>` 才视为发布完成。尚未激活、策略文件不可读、权限不安全或磁盘内容与已批准摘要不符时关闭受保护读取。可以同时登记两枚新旧凭据平滑轮换；下一版移除旧 Token，或移除整个主体后激活以撤销。在同一进程中已退役的摘要不可重新纳入。
5. 每次冷启动生成新的 256 位随机挑战与独立的游标签名密钥，起始状态为零授权。所有旧 Token 验证器和 cursor 失效，即使还原了旧磁盘文件也是如此。管理员必须针对新挑战重新发行、审核并激活。Token 撤销使用冷启动换钥，指标退役另由目录身份账本持久保存。进程内存镜像会复制活的挑战和签名密钥，禁止从这种镜像恢复服务。

限额按主体共享，30 次/滚动分钟、burst 5、并发 2，入口全局并发 8。启动时桶为空，每 2 秒补 1。SQL 预算 2 秒，请求准许输出预算 3 秒；请求目标 4 KiB，REST 响应正文 64 KiB。请求取消或超时后，进行中的 I/O 仍计入并发，直至实际结束。同步审计适用于通过身份验证及配额准入的请求。审计只写时间、随机请求 ID、能力名、主体代号、非秘密 keyId、策略修订、耗时、决策和字节数，`release_check` 记录已进入最终授权检查的响应；任何必要审计失败均拒绝数据。审计文件需要可用空间和保留/轮转策略。


### 可选 MCP 子进程

适配器不属于 Web 服务。仅支持专用 Linux 实例：客户端和适配器使用同一专属非 root UID/GID，无附加组、无有效/允许/继承/ambient capabilities，启用 `NoNewPrivileges`，使用仅含 `lo` 的独立网络命名空间。监听器使用另一服务账号。宿主、管理员、客户端和安装目录必须可信，不能靠进程自报证明整台物理机的租户清单。

1. 由受信管理器创建 `/run/dap-mcp`，属主 root、属组为工作负载组、权限 0750。路径各级不能为符号链接，不可由非 root 写入。在其中创建 root 所有、0644 的 `instance.json`，只包含五项：工作负载的数值 `uid`、`gid`、`catalog` 目录代号、`boot`（当前 `/proc/sys/kernel/random/boot_id`）及数值 `netns`（管理器选定的工作负载网络命名空间 inode）。从受管实例取值，不采信调用方提交的 PID 或路径；重启或替换命名空间后重新装配。
2. 管理器绑定并保持监听 `/run/dap-mcp/catalog.sock`（Unix stream，root:工作负载组，0660）。只将此 FD 交给受信的专用机器监听器；不要将目录写权限交给监听器或客户端。使用 systemd 时，在 `.socket` 中配置 `ListenStream=/run/dap-mcp/catalog.sock`、`SocketUser=root`、对应 `SocketGroup` 和 `SocketMode=0660`；配对的 service 单独以监听器身份运行 `python -m backend.open_catalog --state-dir <私有目录> serve --catalog <目录代号> --mcp-listen-fd 3`，只传一个监听 FD。该实例仅继承此本地端点，不另行绑定 TCP。普通 P1 TCP 启动方式不变，但 MCP 不再接入 TCP。
3. 在工作负载身份下启动可信客户端，通过私有环境为子进程注入 `DAP_MCP_TOKEN`，显式设置 `DAP_MCP_CATALOG` 和 `DAP_MCP_TOOLS`。旧 `DAP_MCP_PORT` 配置会导致启动被拒绝，没有兼容回退。启动检查身份和独占目录锁；发送每个请求前复查授权实例和 socket 身份、所有权、模式。不得在运行中替换实例；换证时重启子进程，服务端撤销立即生效。见[客户端配置](../adapters/mcp/README.md)。

### 指标身份登记和恢复

专用 SQLite profile 可增加绝对路径 `metric_identity_dir`，指向与机器入口 `--state-dir` 相同的本机私有控制目录。保持目录属主与 Web 写入服务、维护命令和机器监听器一致。数据库备份只包含目录数据库。独立保管控制目录，禁止随数据库回放、克隆或回滚控制目录，尤其是 `retired-*` 和 `closed-*`。

1. 在文件 SQLite 完成当前 Alembic 迁移后，停止同目录的监听器及写入任务。显式执行 `python -m backend.open_catalog --state-dir <私有目录> metric-enroll --catalog <catalogId>`。它在同一个 SQLite 事务中安装身份账本和写入约束，并回填已有指标。官方多方言 Alembic head 沿用原版本；这次附加登记只用于已选定的文件 SQLite 目录。运行同一命令复核既有身份。仅在私下审核后使用 `metric-ref --catalog <catalogId> --indicator-pk <目录内部主键>` 交付结构化 ref。
2. 逐主体审核 policy.json 的 metrics。每项含 metricId、attributes 与 sources。attributes 的键是契约定义的七个属性名，值含原始 UTF-8 登记值的 SHA-256 digest 与 dependencies（获准表字段元组）。只有确认文本无需引用其他对象时才提交空 dependencies。自由文本审批须人工检查对象名、凭据与连接信息。sources 和 dependencies 中每个 assetId/fieldId 须已在同主体 tables 中批准。每主体上限是 64 个指标、256 个来源元组，每属性 32 个依赖。指标请求另行发行 `--scope catalog.metric.definition`；保留旧 Token 的原作用域。
3. 登记后使用 DAP 的 SQLite 适配器写入。指标改码保留 UUID，软删或硬删先持久化外部退役标记。重试相同的新建会按唯一性失败，更新同一存续记录使用 UPDATE。导入须先写指标，再写来源。SQLite REPLACE、原地复活与编辑指标 PK 会被拒绝。通用导出、整库同步和管理工具的原始写连接不具备机器身份注册回调。全量导入或镜像重建后使用新目录代际。如果事务在写入外部退役标记后回滚，以退役处理为准，避免恢复旧 UUID。
4. 保存快照使用 SQLite backup API。恢复前停止监听器、Web 和外部写入任务，保留当前数据库与控制目录。运行 `metric-restore --catalog <catalogId> --backup <SQLite 备份文件>`。只有同代际、现有文件身份有效、双方指标账本及表字段身份一致时才原地恢复。机器凭据在重启后重新签发和激活。如果原库已丢失、身份历史不一致或连续性无法验证，在恢复好的隔离文件上执行 `metric-rotate`，它返回新的 catalogId 并重新发行 UUID。以新 catalogId 审批全部引用，重签全部 Token。把旧目录和控制目录一起回滚超出恢复协议。

   原库或备份中只要一方已安装 `health_*` 触发器或存在治理绑定，就不允许使用仅验证指标历史的 `metric-restore` 覆盖原库。此命令会替换整个文件，可能回滚已退役的绑定、已提交的回执和人工处置。停机后使用隔离副本核验完整备份和后续变更，保留原库及控制目录，按[迁移回退说明](../backend/schema/README.md)处理。不得让旧门户连接含机器待办的新库。

   仅在确认无法证明目录连续性且需要新目录时才执行 `metric-rotate`。此命令会在轮换事务内退役该库所有有效治理绑定，原报告和机器待办随之隐藏。请在新目录重新核准身份，不能沿用旧登记。


### 表级血缘审批

在获准的文件 SQLite 目录上，先停止专用监听器，执行 `python -m backend.open_catalog --state-dir <私有目录> lineage-prepare`。该命令只在已有快照表上安装按来源和状态查找 ACTIVE 的索引，可以重复执行。它不启动监听器。该索引属于文件 SQLite 机器入口的可选准备，通用 Alembic 版本保持原链。

为核准主体签发独立 `--scope catalog.lineage`。控制策略增加以下审核记录，旧策略缺省为空：

| 策略位置 | 审核内容 |
|---|---|
| lineageAliasKey | 目录私有的 32 字节随机密钥，以 64 个十六进制字符表示。进程重启后继续使用同一值以保留别名。别名由密钥和受审记录生成，响应仅返回别名。 |
| accounts[].lineageRoots | 明确允许用作根的 assetId 和对应 ingestion sourceKey。表必须已在主体的 tables 中批准。 |
| accounts[].lineageSnapshots | recordId、sourceKey、完整 source 身份和 contentHash 取自已核实的导入记录。generatedAt 和 generator 可单独审批。generatedAt 用 UTC ISO 8601 表达，运行时按精确值比较。 |
| 快照的 nodes、programs、edges | nodes 每项含图记录 recordId、目录 assetId、目录登记的 assetExternalId 或 null、DWF 边界许可 dwfBoundary。programs 逐项批准程序 recordId。edges 每项含 recordId、原始 source、target 和 program。关系须关联本快照内明确审批的两端及程序。 |

根和邻居必须结合导入范围与活动目录记录证明身份。对连接器拥有的资产核对已审外部身份。显式本地 PK 必须一致；没有显式 PK 时只接受同源且记录键与外部身份完全匹配的绑定。已导入节点同时声明外部资产身份时，两条线索必须一致。相互竞争的根须在发布前处理，审批报文不得按主体为同一公开节点换绑另一张表。

每主体最多 128 项根许可、16 个快照，所有快照合计最多 128 个节点、256 条关系和 256 项程序证据。仍受整份策略 1 MiB 上限限制。发布新的 ACTIVE 快照后，维护者须审核其节点、边及证据，再激活新策略。人工码表登记、静态候选和 P5 映射引用不作为正式血缘的审批数据源。

### 机器体检配置

仅在上述隔离环境为指定主体发行含 `--scope catalog.health` 的新凭据。旧凭据不扩权。审批人按对象核对身份和可公开的别名，在 `accounts[]` 增加 `health` 数组（省略即空）。同模块内 `ref` 和 `recordId` 各自唯一，别名为 1–64 位 ASCII 字母、数字、下划线或连字符，禁止包含人员或敏感业务信息。每主体全部模块合计至多 128 项。以下仅示意合成账号的两个字段。

```json
{
  "tables": [{"assetId": 10, "name": "orders", "fields": [{"fieldId": 7, "name": "amount"}]}],
  "health": [
    {"module": "dwm", "recordId": 10, "key": "orders", "ref": "sales"},
    {"module": "report", "recordId": 73, "key": "DAILY", "ref": "daily"}
  ]
}
```

| module | recordId 与 key 的精确对应 | 额外审批 |
| --- | --- | --- |
| dwm | asset_id、table_name | 同主体 tables，字段只核验已审项，已批 qualifiedName 时同样精确匹配 |
| lineage | asset_id、table_name | 同主体 tables 必含 qualifiedName，另填 auditBatch 为已审最新批次的 64 位小写十六进制 batch_key |
| indicator | indicator_pk、已登记的指标 UUID | 同主体 metrics，来源元组和依赖的表与字段须获准 |
| report | report_pk、report_code | 关联只检查登记状况 |
| apiAsset | api_pk、api_code | 不披露系统或关联详情 |
| upstream | system_pk、system_id | 另需上游读取权限 |
| mapping | table_pk、source_table_name | parentId 与 parentKey 对应上游的 system_pk、system_id |
| root | root_id、root_abbr | 只检查词根自身 |
| push | job_id、job_code | parentId 与 parentKey 对应推送系统的 system_id、system_code |
| codeTable | table_id、table_code | 仅手工码表 |

发布递增 revision 后，按[适配器指南](../adapters/mcp/README.md#资产体检)明确列出获准工具。需要核实一跳影响时再单独申请 `catalog.lineage` 和根、快照、图证据许可。体检别名仅在审批上下文内定位问题，恢复、重建或重新使用业务键前应撤销并重新核准。不得自动枚举目录生成审批。体检不提供业务检索、指标原文、浏览器待办权限或任何写入能力。

回退时先撤销含体检授权的凭据，移除 health 字段并按更高 revision 重新激活，客户端移除体检工具并重启。旧版监听器不识别新策略字段，回退程序后按新 epoch 重新签发原有只读凭据。沿用原有私有状态及指标退役记录，无需回退数据库。

### 机器治理回写

**默认关闭。** 仅限专用 Linux 隔离测试实例和合成数据，禁止在生产、公网 Demo、共享网关或 TCP 入口启用。原有七个 GET、MCP 工具以及 `dapm_` 凭据保持原能力。新增的两个提交接口和整改查询接口均须启用专用监听器，`contract --enable-governance-writes` 可离线查看扩展契约。

1. 按[机器只读入口](#机器只读入口)和[专用实例要求](#可选-mcp-子进程)分离监听器、工作负载与私有状态目录。监听器和维护命令显式设置 `APP_ENV=test`（隔离开发环境也可用 `development`）、`PUBLIC_CATALOG_PROFILE=internal`、`ASSET_DB_PROFILE=community_sqlite` 和私有 `ASSET_DB_CONFIG_PATH`。`STATE` 是仓外私有目录，`CATALOG` 是稳定目录代号。先完成文件型 SQLite 迁移，按需完成指标登记或血缘准备。客户端不接触数据库文件、监听器账号和私有状态。
2. 停止监听器和目录写入，人工核准[体检对象](#机器体检配置)。将 `health` 数组本身写入 `$STATE/health-approvals.json`（0600 普通文件，至多 1 MiB）。每批 1–128 个不同对象，首次登记和重新核准均省略 `bindingId`。使用监听器身份在仓根离线执行下列命令。

   ```sh
   python backend/scripts/schema_migrate.py apply --profile community_sqlite --config "$ASSET_DB_CONFIG_PATH"
   python -m backend.app.db.health_identity --state-dir "$STATE" --catalog "$CATALOG"
   ```

   按输出的 `module`、`ref` 逐一核对，将 `bindingId` 补入对应的 `accounts[].health[]`，保留其余登记字段。`ref` 仅用于本次审批。命令为已登记的资产身份安装 SQLite 触发器，重复登记同一有效身份会复用绑定。删除、替换、关键身份变化或恢复备份后须核查连续性，无法证明时停止使用旧绑定。切勿手工重建触发器来沿用历史绑定。缺失、失效或越权的绑定会阻止请求，不会创建无关联待办。
3. 由管理器将唯一的 `/run/dap-mcp/catalog.sock` 监听 FD 传给服务。以下为 FD 3 的示例，须由已配置好上述环境的受信管理器启动。

   ```ini
   ExecStart=/path/to/core-env/bin/python -m backend.open_catalog --state-dir /private/dap-test/state serve --catalog reviewed-catalog --mcp-listen-fd 3 --enable-governance-writes
   ```

4. 在工作负载账号上指定 `governanceSource` 为 `ai` 或 `system`。保留 `metadata:read`、相关模块读取权限和每主体共 128 个体检对象的上限，另需 `governance_todo:read`。每个新 scope 都须在同一枚新凭据中同时签发 `catalog.health`，仅选择已审批操作。预演和实际提交使用相同授权。

| scope | 工具 | 额外角色权限 |
| --- | --- | --- |
| `catalog.health.report` | `submit_health_report` | `governance_todo:write` |
| `catalog.health.todos` | `submit_health_todos` | `governance_todo:write`、`governance_todo:batch:write` |
| `catalog.health.results` | `get_health_results` | 无需写权限 |

例如，仅需复检时，用[私有管道交付流程](../adapters/mcp/README.en.md#3-approve-the-policy-and-issue-privately)执行 `python -m backend.open_catalog --state-dir "$STATE" issue --scope catalog.health --scope catalog.health.results --days 1 --output-fd FD`。`FD` 替换为私有管道写端编号。新 `dapw_` 凭据绑定签发时核准的治理操作，将旧凭据改写为新 scope 无效。将返回的 `credential` 写入对应账号，原子替换策略并执行 `python -m backend.open_catalog --state-dir "$STATE" activate`。收到 `active <revision>` 后向子进程私下注入新 Token，按[操作示例](../adapters/mcp/README.md#受控治理回写)明确列出 `DAP_MCP_TOOLS`。

- 先读取当前 `policyRevision` 和证据。提交默认预演，持久化需显式 `dryRun=false`。POST 仅限 `/open/v1/health/reports` 和 `/open/v1/health/todos`，要求 `application/json` 和固定 `Content-Length`，最多 12 KiB、每批 1–20 项。禁止重复键、压缩、分块和查询参数。复检通过 `GET /open/v1/health/results`。原有每主体每分钟 30 次、并发 2 和 SQL 预算继续生效。
- 同一监听实例对同一 SQLite 目录的治理写入一次只打开一个写事务。等待也计入原有 2 秒 SQL 预算，取消或耗尽预算时停止等待。预演和复检走独立只读连接。其他进程占用写锁时仍可能返回 `SOURCE_UNAVAILABLE`。
- `commit_check` 为提交前同步审计，实际结果还须核对事务内的操作记录和幂等回执。审计失败、撤权或策略漂移阻止提交。超时可能发生在提交之后，重试须保留原请求 UUID 和内容。冲突时停止重试，过期时重新核对授权和证据。异常消失或覆盖未知均无权自动关闭待办。
- 撤权时从策略删除凭据，递增修订并激活，核实旧 Token 返回 `UNAUTHENTICATED`。先前已经进入提交临界区的事务可在撤权生效前结束。未收到激活确认时应停用监听器和 socket 自动拉起，核对审计后再恢复。整体停用时移除治理凭据、工具、策略中的 `governanceSource` 和 `bindingId` 以及监听器开关，重启并按新 epoch 重签只读凭据。保留历史报告、绑定和审计。

### 业务投影审批

仅限获准的隔离实例。通过 `--business-directory` 指定受保护根目录。在其中为每类建立后端用户独占且可持久写入的子目录（`report/`、`api/`、`root/` 或 `code_table/`），权限 0700。使用 0600 普通文件及绝对规范路径。默认不启用。每类型的 `projection.json` 须逐值人工审批，字段如下。

| 字段 | 值 |
| --- | --- |
| catalogId、entityType | 当前身份账本目录名与所选类型 `report`、`api`、`root` 或 `code_table` |
| workloadId、workloadPk、roleCode | 指定 DAP 账号、当前正整数用户主键与当前角色。用户主键仅用于 DAP 内部校验 |
| scopeKey、revision | 单独保管的 32 字节随机值的小写十六进制表示及原子更新的正整数审批版号 |
| grants | 至多 100 个不重复 UUID 的显式许可，空数组表示获准空目录 |

报表的每个许可仅含 `entityId`、`codeHash`、`nameHash`、`summaryHash`。维护者按 `p_machine_report_id.source_pk = p_report_asset.report_pk` 核对真实 UUID、编码、名称和用途。取[规范 JSON](../examples/typed_business_v1/README.md#身份与内容) 字符串的 SHA-256 小写十六进制值。未允许用途时 summaryHash 必须为 null。禁止从全部业务行自动生成审批。用途来自 `purpose_desc`。有效期按东八区自然日核对。只允许人工审核、无敏感信息的规范短文本。编码和名称变动需按原 UUID 重新审核。

API 每个许可在上述四项之外必须提供 `parentId`，即单独获批的所属业务系统 UUID。按 `p_machine_api_id.source_pk = p_api_asset.api_pk` 和 `p_machine_system_id.source_pk = p_api_asset.system_id` 核对。哈希针对 `api_code`、`api_name` 与获准的 `description_text`，描述未批时 summaryHash 为 null。系统只交付身份，不交付名称或其他字段。禁止接口路径、地址、请求及响应结构、参数、人员、备注与样例。仅登记旧下游系统编号的历史记录不能导出。改归属须更新审批版号并重新登记父级。

词根与报表的许可字段相同。按 `p_machine_root_id.source_pk = p_root_item.root_id` 核对实体。分别审批 `root_abbr` 缩写、`root_cn_name` 中文含义及可选 `root_desc` 释义的哈希，未批释义设置 summaryHash 为 null。禁止父级、英文全称、分类、示例和历史记录。仅批准词根本身，不能从名称或示例推断字段与词根的关系。

手工码值表只批准已启用的表头。按 `p_machine_code_table_id.source_pk = p_manual_code_table.table_id` 核对 UUID。许可字段与报表相同，哈希分别针对 `table_code` 和 `table_name`，`summaryHash` 必须为 null。名称超过 96 字符时不要审批。排除门户参数、保留及历史共享组、与参数分类或另一表头重码的登记。不能从备注、人员、码值明细或字段关系提取其他内容。审批前核对范围，禁止自动批准同编码的新表。

运行时自动保留 `observed-*` 和 `withdrawn-*`。审批与监听、问答实例必须使用同一持久化控制目录和支持文件锁的本机文件系统。修改策略前先停用对应分区，再递增版号并原子替换。恢复、回退均不得删除或回放这些文件。

### 业务问答审批

`DAP_BUSINESS_SEARCH_DIR` 默认未设置。在已获批准的文件型 SQLite 实例上，指向[业务投影审批](#业务投影审批)的同一私有根目录。问答实例与机器监听器必须共享当前审批和退役记录。每个已启用类型在自己的 0700 子目录中额外设置以下两个 0600 文件。

- `approval.json` 仅含当前 DAP 数据源名称 `profile`、与启用中的 External 地址完全一致的 `serviceUrl`、在原实例最终确认后得到并独立核准的完整 `publication` 对象。对应的工作负载须为获准登录用户本人。不能以页面传参覆盖任何字段。
- `service.token` 保存该服务分区独立的 32–512 字节可见 ASCII 凭据。由部署端安全置入，不与表字段、指标、浏览器凭据或投影密钥共用。

指定父表定位字段时，即使表名以业务类型开头，也只检索表字段。例如，“报表 明细表中，哪个字段表示报表编码？”不会发送到报表分区。

可以把类型标记置于问题开头，与完整名称或编码之间使用空格，也可将名称放在引号中。字段名含有类型字样时仍按字段问题处理。用“报表 月面观测日报 的用途是什么？”、“API 轨道计划查询 的描述是什么？”、“词根 月球 的释义是什么？”或“码值表 月相分类 的编码是什么？”验证对应类型。问答先处理确定性统计，首轮向获准分区只发送原问题。用户选定登记后，只向对应分区发送该登记的已批准编码。两次请求各自核验当前权限，均不发送会话或问答历史。仅当外部结果、当前登记及模型选证指向同一唯一对象时才发布引用。无权、过期、不可用或无法判定时均不切换到 Local。

报表和 API 也可把类型放在名称或编码之后，例如“月面观测日报的用途是什么？”和“轨道计划查询接口的描述是什么？”。未给出全名时，可问“该看哪份报表？”或“哪个接口能查轨道计划？”。只有门户用户主动确认才会再次检索。
