# 架构说明

面向维护者与贡献者的技术实现说明。产品定位与能力边界见 [README](../README.md)，
数据库验证等级见 [数据库支持矩阵](./database-support.md)。

## 高层系统架构

![数据资产门户高层架构及请求路径](./images/system-architecture.svg)

[Archify 交互完整版](./diagrams/architecture.html) · [可编辑图源](./diagrams/architecture.json) · [维护与校验说明](./diagrams/README.md)

GitHub 不直接运行仓库中的 HTML；下载交互完整版后用浏览器打开，可查看卡片、组件源码证据、搜索、缩放及导出。
图描述仓库支持的生产 `remote` 拓扑，不代表本机已经部署了图中的进程。

### 主请求路径

`GET /api/assets/tables?summary=1` 从 Web 门户经 Nginx 进入 FastAPI，调用
`AssetsService.get_asset_table_page`，通过 `CoreAccess`、SQLAlchemy Core 与 Provider 查询元数据。
路由校验响应契约后返回 JSON；图中省略反向响应线。

### 边界与支持性依赖

| 组件 / 边界 | 职责与约束 |
| --- | --- |
| 浏览器与外部 Collector | 输入不可信；Collector 属于外部采集团队。 |
| Nginx / 后端进程 | Nginx 托管静态产物并反代 `/api`；生产后端监听 loopback `127.0.0.1:15099`。Vite 属于构建/开发阶段。 |
| 会话与 RBAC | 签名 Cookie 解析、数据库角色权限校验位于应用内；写入、管理与敏感读取按接口授权。匿名目录由 `PUBLIC_CATALOG_PROFILE` 的 `internal` / `strict` / `disabled` 策略控制，可展示字段与可搜索字段共用同一策略以避免搜索侧信道；批量导出另有开关与权限限制。 |
| 目录业务服务 | 聚合资产、指标、映射、词根、码值、上下游、报表、API 台账、门户统计与搜索；这些是同进程逻辑模块。 |
| 元数据接入服务 | 接入要求登录及 `metadata:write`；负责校验、归一化、持久化、审计与快照发布，支持 `dryRun`。采集连接、解析、调度和重试由外部 Collector 负责。 |
| 数据库访问与存储 | SQLAlchemy Core / Provider 隔离方言差异；各数据库为部署选项，不要求同时部署。权限、日志与接入服务也复用存储能力，图中不重复画线。 |
| 血缘与外部系统 | 血缘展示已导入快照；快照与资产元数据同属 `ASSET_DB_PROFILE` 指向的 DAP 参数库，不单独选择数据源。被登记的上下游、报表与 API 系统不等于门户实际调用或执行的服务。 |

组件卡片和源码证据位于交互版。README 的紧凑 SVG 是同一拓扑的静态排版，保留 9 个组件和一条主路径。

### AI 问答的单路检索

JSON、进度流及执行流都通过 `ModeAwareRetrievalProvider` 确定本题唯一的检索服务。入口以一次认证决定固定授权主体和目录 profile，worker 在规划前读取一次模式和服务配置。精确表数与报表数先分流到目录 COUNT，其余问题沿用问答准入、进程隔离、总时限与每题模型额度。

外部分支只执行一次原问题。Local 只接受原文字面键，至多三个目录查询。多个 Local 字面键共享本轮时限，最多两个并发任务，不补搜。检索服务决定各自返回顺序。DAP 按派发顺序接收列表，以 `(assetType, assetId, fieldId)` 去重，同一身份只取首次命中。后续重复命中不会提升排名。最多保留 20 项，明确点名指标的查询需要截断时先预留各类型首项，按原序填充并输出。最终核验重读当前 DAP 目录，检查字段所属表及类型化详情，引用统一为 `dap_catalog`。

旧 Hybrid 未启用时使用 Local，已启用时只允许经当前授权、来源、覆盖与代次核验的 External。迁移后仍保留证明要求。External 需要证明但核验未通过时不会发出搜索。健康空结果返回 `insufficient_evidence`，检索不可用返回 `retrieval_unavailable`。问答不会把故障交给另一种模式补查。每题独立取消，清理完成后释放准入资源。远端的混合检索策略、普通门户的关键词搜索和相关推荐保持独立。参见[检索配置](./configuration.md#ai-ask-retrieval-modes)及[部署验证](../DEPLOYMENT.md#external-运行索引核验与旧配置迁移)。

## 运行时

当前后端是纯 FastAPI ASGI 运行时：

```text
Uvicorn
  ↓
backend/asgi.py
  ↓
FastAPI Native
  ↓
Application / Service
  ↓
Database Provider
```

生产和默认开发入口均为：

```bash
uvicorn backend.asgi:app --host 127.0.0.1 --port 15099
```

`backend/run.py`、Waitress、WSGI fallback 和 runtime switch 均已退休；当前没有第二套 Flask runtime。`GET /healthz` 只报告进程状态，固定返回 `runtime=fastapi` 和 `fastapiPrimary=true`，不执行数据库查询。

## 请求分发

```mermaid
flowchart LR
  U["Browser"] --> F["React + Vite"]
  F -->|"/api"| R["Uvicorn / backend/asgi.py"]
  R -->|"native routes"| A["FastAPI Native"]
  A --> S["Application / Service"]
  S --> P["Database Provider"]
  P --> D[("SQLite / PostgreSQL / MySQL / GaussDB-DWS")]
  F -.->|"mock"| M["Controlled demo data"]
```

`backend/app/fastapi/app.py` 统一注册仓库 native routers；`backend/asgi.py` 只负责 FastAPI composition、CORS/security headers 和 healthz。数据库、驱动、凭据、storage 或 external integration readiness 不改变已存在 route 的注册状态。

## Terminology and responsibility boundaries

以下矩阵把「仓库里有什么」「实例显示什么」「用户能做什么」「部署如何运行」和「依赖是否可用」拆成正交维度，
backend、frontend、API 和文档共用同一套定义：

| 概念 | 职责 / Source of truth | 可以影响 | 明确不能影响 |
| --- | --- | --- | --- |
| **Module** | 仓库/产品领域身份；backend `app/core/modules.py`、frontend `src/modules/moduleRegistry.ts` 及静态 composition/provider registry | module code、名称、路径、route/provider/search/stat identity | RBAC、菜单可见性、license/Edition、数据库连接或外部 readiness |
| **Capability** | 现有 `/api/capabilities` 的兼容性公开表示；当前实际是 source-backed open module contract，由 module manifest 生成 | capability payload 及前端加载诊断；`modules[].enabled` / `reason` 是兼容字段 | license/Edition entitlement、菜单 status、RBAC、runtime profile、route registration 或依赖 readiness |
| **Readiness / Diagnostics** | 运行时依赖和集成的实际状态：database connectivity、driver、storage、credentials、external service 等，由 provider/service error contract 表达 | 请求级成功、降级或可诊断错误 | Module identity、源码/route 存在性、菜单、RBAC、Edition |
| **Menu Status** | 实例导航配置，事实源是 `p_menu.status` 及菜单排序/位置字段 | 导航展示，以及门户/搜索/统计的实例可见性过滤 | 删除源码模块、取消 route、后端授权、license、数据库可用性 |
| **RBAC Permission** | 当前用户授权，事实源是 permission registry 与 role → permission mapping；后端 `require_permission` 是 enforcement | 受保护 API 的读写/管理操作；前端隐藏按钮仅是 UX | Module 是否存在、菜单实例配置、deployment readiness、runtime profile |
| **Runtime / DB Profile** | 连接、provider 和部署选择，事实源是 `ASSET_DB_PROFILE`、`ASSET_DB_CONFIG_PATH` 与 profile config | 数据库/provider、连接参数、部署默认值和集成选择 | Module identity、license、菜单、用户 permission |

由此得到几条实现约束，新增模块或诊断逻辑时必须遵守：

- 模块存在性由源码 manifest 决定，**不是** license / Edition gate；
- 菜单隐藏只是实例导航配置，不等于删除 route 或禁止 API；
- RBAC 授权不等于模块存在性；
- runtime / DB profile 只是部署选择，不是 feature flag；
- readiness 失败只产生可诊断错误，不会移除仓库 route。

数据库层的 `BackendCapability` / `BackendCapabilities` 是 provider adapter 的基础设施支持矩阵（例如 transaction、JDBC 或 connection pool），虽然复用了 capability 这个英文词，也不属于 `/api/capabilities` module payload，更不是 license 或模块隐藏开关。

前端 `frontend/src/capabilities/capabilities.ts` 中的 `loadStatus` / `loadError` 只表示 `/api/capabilities` HTTP 请求的加载结果（`ready` 或 `error`），不是 deployment readiness。请求失败时保留全部 registry module codes；具体模块若依赖数据库或外部集成，会在自己的 service/API contract 中报告诊断状态。

### FastAPI current route surface

当前 FastAPI adapter 负责下列 native routes；所有仓库模块默认注册，实例菜单可见性与外部 readiness 在更上层/Service contract 中单独表达：

- Indicator：`/api/indicators`
- Assets / DWM：`/api/assets`
- Field Mapping：`/api/field-mappings`
- Root：`/api/roots`
- Manual Code Table：`/api/manual-code-tables`
- Report：`/api/reports`
- API Asset：`/api/api-assets`
- Lineage：`/api/lineage`
- Metadata Ingestion：`/api/metadata`（versioned external Asset / Lineage Contract）
- Auth：`/api/auth`（native signed-session adapter）
- Capabilities：`/api/capabilities`（native infrastructure adapter）
- Portal Stats：`/api/portal/stats`（native infrastructure adapter）
- Unified Search：`/api/search`（native infrastructure adapter）
- Governance To-Dos（受保护的独立清单）：`/api/governance-todos`
- System Management：`/api/system`
- Operation Log：`/api/operation-logs`
- Upstream：`/api/upstreams`
- Push：`/api/push`

模块级 parity 与历史 migration 状态见
[工程历史归档 · FastAPI P4 Migration Matrix](./archive/engineering-history/fastapi-p4-migration-matrix.md)。

### Scope exclusions

以下路径不属于当前 native module route contract：

- Common Code：`/api/common-codes/*`（WAIT_DB，保留为后续基础设施边界）
- Indicator Path：当前没有独立 native route
- 任何真正不存在的请求返回 FastAPI `NOT_FOUND` envelope；外部依赖缺失的已注册模块使用 service error contract。

仓库模块不会因为 runtime profile 名称而意外隐藏；实例菜单 status 仍可控制导航可见性。

## Application Boundary

HTTP adapter 只负责请求解析、公开目录响应投影、认证依赖、contract validation、response envelope 和 adapter-specific error mapping。普通业务 catalog GET 按显式 Public Catalog 路由接受匿名请求；mutation、admin 或 sensitive read 继续叠加 `require_permission(...)`，因此 Authentication 不等于 Authorization：

```text
FastAPI adapter ── Application / Service Layer ── Database Provider ── Database
```

`backend/app/contracts/` 是框架中立的 API Contract，由 FastAPI native adapter 复用；Service、Contract 和 Database Layer 不因 runtime retirement 复制业务逻辑。

- `backend/asgi.py` 负责纯 FastAPI composition、CORS/security headers、native signed-session identity resolver 和 healthz。
- `backend/app/fastapi_app.py` 是保留历史 import path 的 thin compatibility facade。
- `backend/app/fastapi/app.py` 负责 FastAPI app bootstrap、explicit Service injection、capability payload 与静态 Router registration；capability、menu、profile 或 readiness 状态都不作为 route gate。`dependencies.py`、`errors.py` 和 `routers/` 承载共享 adapter seam 与模块边界。native router 的 module-level 约定与历史 inventory 见 [工程历史归档 · FastAPI Router Convention](./archive/engineering-history/fastapi-router-convention.md)。
- `backend/app/__init__.py` 仅保留 production composition 说明；历史 Flask factory/blueprint 已删除，native package import 不加载 Flask。
- `backend/app/services/` 和 `backend/app/db/` 是 FastAPI native 复用的业务与数据库边界。

## Metadata Integration Boundary

外部元数据不直接写业务表，而是通过版本化 Contract 进入 FastAPI：

```text
External Collector / Adapter
          ↓
Versioned Metadata Contract
          ↓
/api/metadata/assets/ingestions
/api/metadata/lineage/ingestions
          ↓
MetadataIngestionService
          ↓
SQLAlchemy Core / Database Provider
          ↓
Canonical asset / lineage storage
```

`backend/app/contracts/metadata_ingestion.py` 是 framework-neutral public DTO；`backend/app/services/metadata_ingestion_service.py` 负责 source identity、normalize、natural key、idempotency、dry-run、bulk limits、transaction、snapshot activation 和 audit summary；`backend/app/fastapi/routers/metadata.py` 只负责 auth、request parsing、HTTP status mapping。Collector 不需要知道 `p_asset_*`、`p_lineage_*`、内部 PK、Provider 或 migration。完整字段与语义见 [metadata-ingestion.md](./metadata-ingestion.md) 和 [ADR-001](./adr/001-metadata-ingestion-contract.md)。

V1 lineage 只支持 self-contained `replace` snapshot：新 snapshot 先以 `INACTIVE` 写入，节点/边校验成功后在同一 transaction 内切换 `ACTIVE`。`append`、`merge`、source-specific parser、scheduler 和 connector framework 不属于 DAP Core。

## Rollback

应用回滚通过部署上一版已验证的 Git commit / image 完成；不回滚数据库 schema、migration、Service 或 API Contract。
`uvicorn backend.asgi:app` 是唯一推荐入口，没有 runtime rollback switch。

## 已知保留项

- `Werkzeug` 保留用于 AuthService 的 password hashing，`itsdangerous` 保留用于 native signed session。
- `backend/app/fastapi_app.py` 是保留历史 import path 的薄兼容性 facade。
- 旧格式 signed cookie 在有限生命周期内只读迁移为 HMAC-SHA256 native cookie。

历史迁移过程记录见 [工程历史归档](./archive/engineering-history/README.md)。

## 前端与数据层

- `frontend/src/App.tsx` 负责应用编排、登录态和模块路由；`frontend/src/components/app/` 负责容器边界，`frontend/src/api/` 统一访问 `/api`。
- `VITE_API_MODE=mock` 使用受控前端演示数据；`remote` 访问真实后端数据库。两种模式默认使用同一仓库模块集合，数据和外部执行能力可以不同。
- Schema deployment contract 是 `backend/schema` 下四份 versioned dialect baseline 加 `backend/alembic` immutable forward revisions；baseline 是 fresh-install/offline physical artifact set，Alembic 负责 existing-database/head upgrade，二者不是同一个来源。`backend/app/db/tables.py` 只承载 runtime SQLAlchemy Core 查询子集，`demo/seed_*.py` 负责完整仓库模块的虚构演示数据。完整职责与编辑顺序见 [ADR-002](./adr/002-schema-canonical-source.md)。
- 前端业务与测试位于 `frontend/src/`，采用严格 TypeScript。DAP 负责血缘事实、API、权限与脱敏、业务适配、证据面板和主题。通用图渲染和交互只从官方 npm 获取，核心、React 封装及领域适配器统一锁定 1.5.0。宿主使用 `edge.id` 连接权威事实和证据，`edgeKey` 仅供渲染器标识图元。[开发与依赖说明](../DEVELOPMENT.md)
- `backend/app/db/` 隔离 SQLite、PostgreSQL、MySQL 和 GaussDB/DWS 的 Provider 差异；数据库 profile 只表达部署连接能力。`docs/pg/`、`docs/dws/` 是方言参考和部署说明，不再作为隐藏模块的 schema 边界。
- 正式部署由 Nginx 托管前端静态资源，并将 `/api` 代理到 ASGI runtime；详细环境变量、health check 与 Nginx 配置见 [DEPLOYMENT.md](../DEPLOYMENT.md)。

## Schema ownership boundary

门户参数字典与手工码表复用已有存储。门户分类登记实际消费者，手工明细仅写入独占组，历史共享记录保留兼容查询。写入门禁由两端服务执行，专属配置继续走原服务。[参数字典与历史码值](./parameter-dictionary.md)

四方言 baseline 必须保持共同的 logical table/column/constraint/index inventory，但 SQLite attached schema、PostgreSQL identity、MySQL storage/row-size rules 和 DWS distribution/JDBC clauses 属于 physical deployment contract，不能被 generic PostgreSQL/SQLAlchemy compiler 默认抹平。`0001_baseline` 只是 ledger marker；fresh install 先执行 selected baseline，再按 provider capability 应用 forward head。详见 [ADR-002](./adr/002-schema-canonical-source.md)。

## 当前边界与后续 Issue

仓库已有模块均默认进入统一的 route、repository-module capability contract、schema、seed、search 和 portal statistics contract。`backend/configs/database.community.yaml` 提供本地演示的数据库 profile 示例；`p_menu.status` 仍是实例级可见性配置。WAIT_DB 或外部存储/驱动未配置时，模块 route 仍存在，由现有 Service error contract 返回可诊断状态。

血缘工作台由 DAP 查询有界且授权的子图，维护稳定业务 ID、对账分类、证据与页面导航。React 封装管理 Viewer 实例。Viewer 原生节点卡片展示资产类型、名称和根节点标记，圆形端口连接上下游。DAP 通过公开元素接口提供主动路径追踪及已加载图谱下载，在实例旁挂载小地图。语义缩放、路径计算、绘图和图片编码由 npm lineage-viewer 1.5.0 提供。[历史接口与模式矩阵](evidence/lineage-742-v2/README.md)

## 版本化机器读取

P1a 的事实路径为专用 HTTP 入口 → 机器主体及 DAP AuthorizationService → AssetsService 的授权检索和字段页 → DAP 目录。查询将已审的对象与字段集合连接到活动元数据，再执行匹配、排序与 limit，返回类型化引用。读取前与审计完成后的新读视图均检查角色、活动对象及获准属性。两次投影不一致时拒绝输出，响应发出前再次检查凭据和策略版本。单独绑定 loopback 的入口进程可独立锁定并控制日志、配额、撤销及超时；主 Web 进程保持原组合方式。两者共享资产领域查询与元数据表，机器凭据的用途仅限 /open/v1。数据库适配边界当前仅认证 SQLite，可移植的授权查询使用 SQLAlchemy Core。协议与限制见 [API 契约](api-contract.md#机器只读契约-p1a)。

## 在线体检的内部事实采集

[表级采集服务](../backend/app/services/health_capture.py)只向受信调用方返回观察起止时间、检查数和按表标识归组的规则码。它没有 HTTP、MCP、门户或定时入口，不创建报告和待办。现有[机器资产体检](rbac/README.md#机器资产体检)继续按原审批清单实时检查。

### 一致性和授权

采集仅接收已核准、按主键严格递增的表清单，最多 100,000 项。每项都要匹配表 ID、表名和限定名。内部表 ID 支持有符号 `BIGINT` 的全部正值，既有机器接口仍限于 JavaScript 安全整数。每批至多 64 项，先按主键限定，再做精确身份及活动状态判断。只投影缺少负责人、表说明、来源表分层和域这四项标记，与实时体检共用空白字符判断。未检查字段或其他模块，零命中不能推断整张表健康。

一次采集独占至多两条专用连接。事实连接在单个只读事务里分批检查，门户可同时提交普通写入。授权连接在各批之间重新开启短事务，直接复核当前启用角色、显式 `metadata:read` 和 `asset:read`。事实事务在审计前结束，审计成功后再核验全部成员，并用新事务复核角色。任何错误都丢弃整轮结果。

受信调用方必须把源身份、主体、角色、审批版本、期限和完整成员范围绑定在一起。它负责提供可中断的实时有效性检查与持久审计，二者均须显式确认。成员退役、归属变化及同一主键被重用时，调用方必须能识别旧授权失效。数据库来源指纹和一次身份重查都无法单独证明连续性。未经这一证明及交付时的再次鉴权，内部事实不得对外发布。

### 资源和数据库边界

同一采集进程对同一来源指纹只允许一轮。总预算至多 30 秒，数据查询按剩余预算限时，单条最多 2 秒。取消或超限后放弃结果并释放连接。连接、锁等待、驱动取消和调用方审计各自需要有界。采集不改变门户连接池、库级设置或日志模式。

采集须在门户进程外运行。受信调用方通过 [PortalLoad](../backend/app/db/health_capture_budget.py) 提供同负载下无体检时的固定写入 P95 和前台监测器的最新样本。两项延迟使用整数纳秒，样本时间使用同一主机的单调时钟。启动前、分批读取和身份复核期间、审计前后及返回前检查。监测失败、样本缺失或超过 2 秒、出现新增写超时、当前 P95 高于基线 10% 时放弃整轮。禁止把缺失的读数补为零、重复刷新旧样本时间或在批次内请求门户。

该接口仅消费本地信号。监测器须使用可比的业务流量和统计窗口，样本不足时报告未知。调用方须显式传入每轮独立的 `CaptureBudget`，与监测器共享取消事件。出现压力时设置该事件，直到本轮退出都不得清除，避免遗漏语句执行期间的短时告警。不得为了取样生成线上写操作。当前未部署监测器或采集入口，尚不能保证生产延迟上限。

| 来源 | 在线读取条件 |
| --- | --- |
| SQLite | 只接受已启用 WAL 的本地文件，通过只读连接和显式事务固定读视图。核对配置路径、设备、文件节点和四张表的结构。WAL 大于 64 MiB 或可用空间低于 256 MiB 时退出，不主动执行 checkpoint。 |
| PostgreSQL | 直连主库，使用只读可重复读事务、固定表集的 ACCESS SHARE NOWAIT 和语句限时。管理端校验实例及关系指纹，读取账号需四表 SELECT、对应模式 USAGE 及获准执行 pg_control_system()。原有目录采集指纹仍单独校验。 |
| MySQL 8 | 直连主库的 InnoDB 基表，以只读可重复读一致性快照读取。检查事务标志、警告、锁等待、服务器、账号和关系结构。逻辑结构指纹不能识别所有同结构重建或恢复。 |
| DWS | 未通过独立的分布式读视图、身份及取消验证，入口拒绝采集。 |

受信端分别核准数据库来源指纹。内部参数 `health_snapshot_pin` 与目录采集的 `catalog_snapshot_pin` 独立，不会由服务自行注册。四张表为 `p_asset_table`、`p_role`、`p_permission` 和 `p_role_permission`。在回退或压力上升时取消采集，原有资产和治理记录不需要迁移。
