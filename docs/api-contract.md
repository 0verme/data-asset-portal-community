# 数据资产门户 API 契约

> 本文是 `data-asset-portal` 的**唯一 API 主文档**，描述当前源码的 FastAPI 接口统一约定与端点。端点维护与核对以路由及应用生成的 OpenAPI 为准。授权语义见 [RBAC 权限指南](rbac/README.md)，生产者负载及合并语义见[元数据接入契约](metadata-ingestion.md)。
> 模块的 Source / Runtime / Schema / Demo 对照见 [modules.md](./modules.md)；routers 由 `backend/app/fastapi/routers/` 实现并由 `backend/app/fastapi/app.py` 装配，`backend/app/fastapi_app.py` 仅保留薄 import facade。历史 Flask migration 文档不代表当前 API runtime。

## 模块总览

门户 FastAPI 路由复用 `backend/app/contracts/` 的框架中立 Contract。下表列出门户的主要路由；所有仓库已有模块默认注册，外部 database/credential/storage readiness 通过 Service error contract 表达，不通过 Edition 隐藏 route：

| 模块 | 前端 API | Base Path | Community 当前状态 | 说明 |
| --- | --- | --- | --- | --- |
| 门户 / Repository Module Contract / 搜索 | `api/portal.ts`、`api/search.ts`、`api/hotKeywords.ts` | `/api/portal`、`/api/capabilities`、`/api/search`、`/api/search/hot-keywords` | 已注册 | 门户统计、兼容的仓库模块 capability contract、统一搜索 |
| 认证 | `api/auth.ts`、`api/changePassword.ts` | `/api/auth` | 已注册 | 登录、登出、获取当前用户、自助改密 |
| 个人工作空间 | `api/accountLibrary.ts`、`api/notifications.ts` | `/api/account` | 已注册 | 收藏、最近访问、通知与已读状态 |
| 上游卸数 | `api/upstream.ts` | `/api/upstreams` | 已注册 | 管理上游源系统与卸数计划 |
| 数据仓库 | `api/assets.ts` | `/api/assets` | 已注册 | 管理已配置层级的表资产、字段、DDL |
| 字段映射 | `api/fieldMapping.ts` | `/api/field-mappings` | 已注册 | 查询源字段到目标字段映射关系 |
| 血缘分析 | `api/lineage.ts` | `/api/lineage` | 已注册 | 同一元数据库中的 ACTIVE 快照查询 |
| 指标维护 | `api/indicator.ts` | `/api/indicators` | 已注册 | 管理口径指标、维度、启停状态 |
| 报表资产 | `api/report.ts` | `/api/reports` | 已注册 | 管理报表台账、归属信息与关联引用 |
| 词根管理 | `api/root.ts` | `/api/roots` | 已注册 | 管理命名词根字典 |
| 下游推送 | `api/push.ts` | `/api/push` | 已注册 | 管理下游系统、推送作业与字段元数据 |
| API 资产 | `api/apiAssets.ts` | `/api/api-assets` | 已注册 | 管理 API 元数据、参数、响应字段与关系 |
| 手工码表管理 | `api/manualCodeTables.ts` | `/api/manual-code-tables` | 已注册 | 治理物理参考资产、认领旧表头和读取历史明细 |
| 系统管理 | `api/systemUsers.ts`、`api/paramDicts.ts`、`api/menus.ts` | `/api/system` | 已注册 | 用户、菜单、参数字典与角色边界 |
| 治理待办 | `api/governanceTodos.ts` | `/api/governance-todos` | 已注册 | 受保护的治理待办、操作历史和体检报告 |
| 操作日志 | `api/operationLogs.ts` | `/api/operation-logs` | 已注册（随 system） | 按本人或全站权限查询操作日志 |
| 通用码值（历史） | — | `/api/common-codes` | WAIT_DB，当前未注册 | 历史数据模型；前端运行时不得调用，参数字典管理见 `/api/system/param-dicts*` |

仓库已有 module codes 默认进入同一 open runtime contract；菜单 `status`、外部依赖、database driver、credential 和 persistent lineage storage readiness 是实例/部署状态，不是 Edition feature gate。Module availability is not a licensing gate；menu visibility is not authorization，RBAC authorization is not module availability，runtime/DB profile is not feature gating。

## 1. 总体约定

### 1.1 Base URL

- 门户 API 使用 `/api` 前缀。独立监听器的机器 API 见 [P1a 契约](#机器只读契约-p1a)。
- 前端使用相对路径访问，例如 `/api/assets/tables`、`/api/field-mappings/stats`、`/api/roots`
- 本地 development / Community Demo 的后端默认监听 `http://127.0.0.1:15099`

### 1.2 Health 与版本语义

`GET /healthz` 不查询数据库，只报告当前 native runtime 状态：

```json
{
  "status": "ok",
  "runtime": "fastapi",
  "fastapiPrimary": true
}
```

`GET /api/version` 公开返回当前后端启动时确定的 `productVersion`（稳定 Release 标签）、`buildSha`（完整 Git 提交）及 `apiContractVersion`（FastAPI `info.version`）。缺少产品版本或提交证据时，对应字段为 `null`。生产环境可以单独查询版本接口。`/openapi.json` 沿用原有的开发环境暴露策略。

接口契约版本原值为 `0.2.0`，按 API 契约决策维护。Remote 页脚显示前端自身的构建标签；静态 Mock 使用同样的注入方式。前端产物与后端版本的配对规则见[产品版本与构建追溯](./release-versioning.md)。

本文描述 current main contract；历史 migration 文档中的旧 adapter/status 只作为历史证据。

### 1.3 Content-Type

```http
Content-Type: application/json; charset=utf-8
Accept: application/json
```

### 1.4 统一返回格式

| 场景 | 返回体 |
| --- | --- |
| 列表 | `{ "items": [] }` |
| 详情 | `{ "data": {} }` |
| 新增 / 更新 | `{ "message": "ok", "data": {} }` |
| 删除 | `{ "message": "deleted" }` |

分页列表在 `items` 外附带 `total`，部分接口还返回 `page`、`pageSize`。具体字段以各模块的契约为准。

### 1.5 统一错误格式

```json
{
  "error": {
    "code": "VALIDATION_FAILED",
    "message": "请求参数校验失败",
    "details": [
      { "field": "name", "message": "字段不能为空" }
    ]
  }
}
```

`details` 可选；无字段级错误时可省略。

### 1.6 建议状态码

- `200 OK`：查询、更新、删除成功
- `201 Created`：新增成功
- `400 Bad Request`：请求格式错误
- `401 Unauthorized`：未登录或登录失效
- `403 Forbidden`：已登录但无权限
- `404 Not Found`：资源不存在
- `409 Conflict`：唯一键冲突。词根、报表和指标的业务写入若被数据库明确判定为死锁并中止，返回 `CONCURRENT_WRITE_CONFLICT`。请刷新并核对内容后重试。普通锁等待超时、审计失败和提交失败不按重码处理。
- `422 Unprocessable Entity`：业务校验失败
- `500 Internal Server Error`：未预期的服务端异常
- `503 Service Unavailable`：依赖的数据源或认证配置暂不可用。公网 Demo 部署停写期间，已到达停写门控的请求除 GET/HEAD 版本与能力探针外，返回 `error.code=DEMO_DEPLOYMENT_IN_PROGRESS` 和 `Cache-Control: no-store`。更外层的 CORS 预检与请求体长度限制继续按原契约响应。

### Binary availability status

凡表示资源当前是否可用、是否生效或是否启用的 `status` 字段，接口值统一为 `enabled` / `disabled`，展示文案统一为“启用 / 禁用”。码值表的创建、更新、筛选和状态变更接口不接受 `active`、`draft` 或其它 legacy 启停值；历史数据由 forward migration 收口。

### 1.7 前端运行模式

前端通过 `VITE_API_MODE` 切换数据来源：`mock` 走前端内置数据并使用演示登录；`remote` 统一走 `/api` 调后端真实数据库。后端唯一由 `uvicorn backend.asgi:app` 运行 FastAPI Native；真正的 WAIT_DB / 外部 storage readiness 通过可诊断的 Service error 表达，不把仓库已有源码模块伪装成不存在。

```env
VITE_API_MODE=remote
```

### 1.8 权限

系统使用 permission-based RBAC。`/auth/me` 返回当前有效的 `permissions[]`；后端路由通过 `require_permission("resource:action")` 强制授权，前端 `can(permission)` 仅用于界面 UX，不能替代后端检查。有效权限统一为 `PUBLIC_PERMISSION_CODES ∪ role_permissions`；匿名和有效登录用户继承公共目录读取能力，角色只配置增量权限。角色管理接口包括 `GET/POST /api/system/roles`、`PUT/DELETE /api/system/roles/{role_code}`、`GET /api/system/permissions` 以及 `GET /api/system/permissions?assignableOnly=true`，用户绑定单个角色；禁用用户、禁用角色或撤销权限会在下一次授权决策中立即生效。

现阶段仍保留 `admin`、`maintainer` 等内置角色及兼容 helper，但授权事实以当前角色—权限映射与公共权限策略为准。未实现多角色绑定、ABAC/ACL、数据范围授权或外部 IAM。

### 1.9 Repository module capability contract

`GET /api/capabilities` 是历史上已经公开的兼容 endpoint。它的名称保留为 **capability**，但当前实现的唯一职责是表示仓库中 source-backed 的 open module contract；它不是通用 deployment readiness API，也不是 feature flag、license/Edition entitlement、菜单配置、RBAC 或 database profile API。

当前响应保持以下字段形状：

```json
{
  "modules": [
    { "code": "dwm", "enabled": true, "reason": null }
  ]
}
```

- `modules[].code` 与 backend module manifest、frontend module registry、menu/search/stat module keys 共用稳定 code；module codes 不是权限码。
- `modules[].enabled` 是保留的兼容字段。在当前 open repository contract 中，source-backed modules 为 `true`；它不表示 license entitlement、Community/Private Edition、`p_menu.status`、当前用户 RBAC permission、数据库连接或外部依赖可用性。
- `modules[].reason` 是保留的兼容字段；当前模块 contract 对 source-backed modules 返回 `null`。数据库/驱动/存储/外部服务未就绪时，使用各业务 service 的诊断/error contract，不通过 capability payload 隐藏模块。
- endpoint 不返回 Edition，也不根据 capability 状态取消 FastAPI router registration。模块清单沿用现有 capabilities 接口。

前端 `frontend/src/capabilities/capabilities.ts` 继续请求该 endpoint，但返回对象的 `loadStatus` / `loadError` 只表示 HTTP loader 状态（请求成功或失败）。网络失败保留完整的 repository module registry；它不能被解释为模块不存在或假 404。后端的 `resolve_capabilities()` 同样只描述仓库模块，不是就绪检查或授权门禁。

### 1.10 Authentication boundary

Authentication and authorization are separate contracts:

- ordinary business catalog GET routes are explicitly public and use the
  necessary public response projection;
- mutations, administration, and sensitive reads keep their existing
  `require_permission("resource:action")` RBAC checks;
- frontend menu visibility, route guards, and OpenAPI exposure are not security
  boundaries;
- `/api/auth/me` remains a `401` probe for anonymous sessions; the frontend
  translates that result to anonymous and continues public bootstrap;
- there is no deployment feature flag: Community Edition uses the fixed
  `Public Catalog + Authenticated Management` model.

See [Public Catalog + Authenticated Management](./rbac/authenticated-read-model.md)
for the complete route classification, redaction boundary and direct API matrix.

### 就绪度下钻

`GET /api/assets/tables`、`GET /api/indicators`、`GET /api/reports` 以及 `GET /api/api-assets` 与 `GET /api/api-assets/page` 接受可选查询参数 `readiness=incomplete`。省略时维持原有行为。该筛选只对已登录、菜单启用且具备模块读取权限的用户开放。匿名目录即使可读也不能用它推断具体记录的治理情况。编辑仍需原写权限。

- 仅传此筛选时，列表总数等于同一时刻、同一身份的 `GET /api/portal/readiness` 对应模块的 `denominator - numerator`。其他列表筛选取交集，先筛选再分页，原有摘要、分面及返回结构不变。
- 就绪度、表风险和机器体检对文本统一按 Python `str.strip()` 的空白集合判断。NULL、空串、仅含全角空格、制表符或换行等空白均视为缺失，含正文的值不会因两端空白被排除。报表空关联数组允许括号内外有 JSON 合法空白。已存关联 JSON 只含空白时仍属于损坏数据，机器体检标为未知。
- 表检查负责人和表说明，指标检查口径和来源表或结果表，报表检查关联表或指标，API 检查关联记录。各模块排除已删除记录，后三者只计启用项。
- 下钻会清空当前的其他筛选条件并回到第一页。列表刷新可还原筛选，从编辑或详情通过页面控件返回仍保留来源列表的筛选，清除后回到普通列表。保存表时空白负责人和表说明保留为空，避免将显示占位文字作为达标依据。表详情的可选风险项覆盖更多问题，其数量与列表未达标数不一一对应。

### 编辑器引用候选

引用编辑器用下列轻量接口搜索或回显。各接口只返回有效记录。停用但未删除的指标仍可见。目录访问策略、文本脱敏和权限判定沿用对应资源，报表写入选项需要单独授权。

| GET 路径 | 选项与作用域 | 稳定顺序 |
| --- | --- | --- |
| `/api/assets/references/tables` | `assetId`、`tableName`、`tableCn`、`domain`、`layer`。可见时另有 `schemaName` 和 `qualifiedName`。不访问字段明细 | 表名、资产 ID |
| `/api/assets/references/fields` | 单表分页必须给 `assetId`。跨表回显仅给字段 `ids`。返回 `assetId`、`fieldId`、`name`、`cn`，同时校验所属表和字段均未删除 | 表 ID、字段顺序、字段 ID |
| `/api/indicators/references/items` | `indicatorId`、`indicatorName`、`dimension`、`path`。不加载口径 SQL、来源表和来源字段 | 指标编码、指标主键 |
| `/api/reports/references/values` | 需要 `report:write`。必传 `kind=people`、`kind=statCalibers` 或 `kind=dataDelays`，返回字符串选项 | 去重后按值排序 |

- 分页模式接受 `page`、`pageSize` 和 `keyword`。页码从 1 开始，默认每页 20 项，最大 200 项。关键词在候选的可见名称、编码和辅助标签中按字面子串匹配，`%`、`_`、`~` 视作普通字符。隐藏的 schema 和全名不参与匹配。引用标签中嵌入的连接 URI 整段隐藏，凭据、路径和受限的连接定位信息在搜索、去重和计数前按相同规则脱敏。返回 `{items, page, pageSize, total}`，`total` 为完整筛选结果条数，越界页返回空数组并保留总数。
- 表、字段和指标支持批量回显。重复传递 `ids` 参数，每次最多 100 个，例如 `GET /api/assets/references/fields?ids=12&ids=37`。只提交选中的 ID，空集合跳过请求。指标编码按原始拼写精确回显，大小写、重音和首尾空白不同的编码不能互相替代。全空白编码返回 422。回显模式不与分页、搜索或 `assetId` 混用，`page=1`，`pageSize` 为去重后的请求 ID 数，`total` 为命中数。缺失的旧引用保留原标识和快照，不能用同名条目替换。跨 schema 同名表按 `assetId` 分开，原本只存表名的消费者保持其名称契约。
- 报表人员取自所有未删除报表的负责人、维护人和未删除表的负责人。统计口径与时效优先使用自定义文字，再取结构化编码，最后沿用报表详情的旧字段推导。旧描述中有重叠口径时优先匹配长词，例如“上一自然周”优先于“自然周”。自由文本候选按需翻页，不需要读取报表正文或关联 JSON。
- `GET /api/reports/options` 同样需要 `report:write`，独立返回 `options` 中的报表类型、周期、统计口径、时效和部门字典。类型、部门、周期合并相应历史值，周期同时保留旧频率和详情展示值，读取和保存使用相同的首尾空白处理。需要脱敏的字典值或脱敏占位符不会作为写入选项返回。字典失败或候选失败时分别提示并允许重试，不能用演示值替代。
- 非法作用域、空 ID 或超出批量上限返回 422，数据源故障返回 503。先部署提供这些增量接口的服务，再升级编辑器。回退时先还原编辑器。原有完整列表、详情和导出接口保留原契约。

## 2. 数据仓库模块 `assets`

Base Path: `/api/assets`

### 2.1 核心模型

#### AssetField

```json
{
  "fieldId": 1001,
  "assetId": 101,
  "name": "trans_status",
  "cn": "交易状态",
  "description": "源系统字段说明（独立于中文名称）",
  "type": "string",
  "nullable": false,
  "pk": false,
  "part": false,
  "enum": "INIT-初始化 / SUCCESS-成功 / FAIL-失败"
}
```

`description` 是 additive 只读字段，直接映射当前 `field_desc`；旧 `cn` 显示 fallback 不变。
缺失 key 表示未暴露/未知，显式 null 表示当前存储为空，空串/实际文字保持原值；不能用 cn 代替 description。

#### AssetTable

```json
{
  "assetId": 101,
  "name": "dwm_trade_order_detail_di",
  "cn": "零售订单明细中间表",
  "domain": "交易",
  "layer": "DWM",
  "owner": "林晓",
  "grain": "一笔零售订单",
  "cycle": "每日增量 T+1",
  "desc": "零售订单明细表",
  "fields": []
}
```

### 2.2 接口

[编辑器引用候选](#编辑器引用候选)支持表和字段的搜索分页及批量回显。

- `GET /api/assets/references/tables`
- `GET /api/assets/references/fields`

血缘、手工登记和字段映射可独立读取单表目录。沿用资产读取权限、匿名目录策略和公开字段脱敏。先部署服务端，再升级前端。回退时先回退前端，完整详情和原字段接口保持兼容。

- `GET /api/assets/{asset_id}/catalog` 默认返回 `assetId`、`name`、可见时的 `schema` 和血缘面板的 `fieldCount`。只统计未删除且字段名去掉首尾空白后非空的字段。摘要不接受分页或搜索。
- `GET /api/assets/tables/{table_name}/catalog` 只供缺少 ID 的旧链接核对摘要。没有有效表时返回 404，同名表超过一张返回 409，不展示歧义对象的模式名。核对名称和模式后，按返回的 ID 读取字段。
- 按 ID 读取时传 `view=manual`、`view=mapping` 或 `view=lineage`，返回表身份和 `items`、`page`、`pageSize`、精确的 `total`。页码从 1 开始，页大小沿用门户分页设置和上限。排序依次为字段顺序、字段名和字段 ID。只查该表的有效字段，不读取枚举正文、DDL 或风险项。
- 每条字段含 `assetId`、`fieldId`、`name`、`cn`。登记结构还返回 `type`、`nullable`、`pk`、`part`，辅助映射仅用基础列。这两种视图保留历史空白字段名。血缘视图返回 `type` 和 `description`，排除空白字段名。
- 可用 `keyword` 搜索显示文本。`%` 和 `_` 按字面匹配。映射检索字段名和中文名，登记结构还检索规范化类型。血缘检索字段名、规范化类型和面板显示的合并说明。总数按所有符合条件的字段计算，包括请求页越界的情况。

可选工作负载只读快照（默认 exporter 不启用，无 HTTP mint）：

- `GET /api/assets/snapshots/{catalogId}/{scopeId}/{snapshotId}`
- `GET /api/assets/snapshots/{catalogId}/{scopeId}/{snapshotId}/manifest`

该资源仅接受独立短期 grant + HTTPS，不复用浏览器 Cookie，不改变下面的列表/详情契约。
v1 分页和清单确认发现原表、字段或父表归属失效时返回 `410/SNAPSHOT_EXPIRED`，须丢弃原批。
授权、文件型 SQLite 与 PostgreSQL 的捕获条件、版本、分页、完整性和回滚见
[授权元数据快照契约](./catalog-snapshot.md)。

门户应用不注册业务资产投影和确认接口。独立工作负载实例通过 mTLS 认证，具体路径、请求头和状态码见[业务资产单批交付](catalog-snapshot.md#业务资产单批交付)。

Canonical（以 `assetId` 定位资产）：

- `GET /api/assets/{assetId}`
- `GET /api/assets/{assetId}/fields`
- `GET /api/assets/{assetId}/ddl`
- `PUT /api/assets/{assetId}`
- `PUT /api/assets/{assetId}/fields`
- `DELETE /api/assets/{assetId}`

Compatibility（按表名读取，保留给旧书签 / 旧客户端）：

- `GET /api/assets/tables`
- `GET /api/assets/tables/{tableName}`
- `GET /api/assets/tables/{tableName}/fields`
- `GET /api/assets/tables/{tableName}/ddl`
- `GET /api/assets/domains`
- `GET /api/assets/layers`
- `POST /api/assets/tables`
- `PUT /api/assets/tables/{tableName}`
- `PUT /api/assets/tables/{tableName}/fields`
- `DELETE /api/assets/tables/{tableName}`

写路径（Metadata Ingestion）使用 source-scoped `(source_key, asset_type, external_id)`；Portal internal read identity 是 `asset_id`；`table_name` 只承担展示与兼容查找，不再作为跨 source 的唯一身份。

### 2.3 查询参数

`GET /api/assets/tables`

- `summary=true` 返回 `items`、`page`、`pageSize` 和精确 `total`。筛选和稳定排序先于分页，越界页保留总数。每项 `fieldCount` 统计该表未删除的字段，零字段表返回 0，`fields` 为空数组。
- 省略 `summary` 时保留完整字段契约。若同时省略 `page` 和 `pageSize`，返回匹配的全部表及其有效字段，适用于需要全集的兼容调用。列表应显式请求分页摘要。
- `keyword` 默认按字面子串匹配可见的表元数据和有效字段的名称、中文名及描述。`%`、`_` 和转义符按普通字符处理。多个字段命中同一张表仍只计一张表。
- `keywordMode=expanded` 用于门户的扩词结果。传入原始 `keyword`，服务端按统一搜索词表匹配同义词或别名的并集，排除原词，按资产 ID 去重后统计并分页。例如 `GET /api/assets/tables?keyword=用户&keywordMode=expanded&summary=true&page=1&pageSize=20`。省略模式、模式未知或词表没有对应项时沿用字面查询。空关键词不触发扩词。
- 公开目录按当前请求的可见范围匹配。资产文本先按公开策略脱敏，再计算关键词和扩展词的命中、计数及字段证据。`owner` 或 `schema` 对应的列被隐藏时，指定该列的非空精确筛选返回空集。按隐藏列排序时回退到层级编码、表名、资产 ID 升序。
- `domain`：按主题域过滤
- `layer`：按数据层级过滤；省略时返回全部已配置层级，取值以 `GET /api/assets/layers` 的当前 response 为准。这里不绑定 GitHub release 或 Demo footer 版本。

前端数据仓库首页默认不传 `layer`，展示全部层级；DWM 是推荐筛选项。首页侧边栏提供“全部层级”和各已配置层级入口，筛选状态通过 URL 的 `layer` 参数保留并可分享、刷新及前进后退恢复。mock 与 remote 模式遵循相同的筛选语义。

### 2.4 DDL 返回

门户只在打开建表语句时请求 `GET /api/assets/{assetId}/ddl`。旧引用缺少 ID 时可按表名读取，同名歧义仍按统一规则报错。失败可单独重试。详情响应的 `fieldCount` 与完整的有效字段数组一致。字段说明缺失检查复用本次读取的原始中文名与说明，展示名称的回填不影响检查结果。

资产列表/详情与字段响应会以 `assetId` / `fieldId` 暴露已有稳定身份；这些 ID 只用于程序引用，展示层仍使用资产中文名、表名和字段中文名。

`GET /api/assets/tables/{tableName}/ddl`

```json
{
  "data": {
    "ddl": "CREATE TABLE IF NOT EXISTS dws_dwm.dwm_trade_order_detail_di (...)",
    "ddlDialect": "postgresql",
    "ddlDialectLabel": "PostgreSQL SQL"
  }
}
```

### 2.5 可复制的详情请求

资产详情端点属于 Public Catalog reads，无需先建立登录态。下面的示例使用仓库 Demo 中的虚构表名；本地默认服务地址为 `http://127.0.0.1:15099`，如使用其他 profile 请替换为实际服务地址。

```bash
curl --get "http://127.0.0.1:15099/api/assets/tables/DWM_MEMBER_ACTIVITY_STAT_1D" \
  --header "Accept: application/json"
```

成功响应（`200 OK`）：

```json
{
  "data": {
    "assetId": 101,
    "name": "DWM_MEMBER_ACTIVITY_STAT_1D",
    "cn": "会员活跃统计日表",
    "domain": "会员",
    "layer": "DWM",
    "owner": "林晓",
    "grain": "会员与日期",
    "cycle": "每日增量 T+1",
    "desc": "会员当日活跃、登录与消费行为日统计",
    "schema": "DWS_DWM",
    "fieldCount": 1,
    "fields": [
      {
        "name": "stat_date",
        "cn": "统计日期",
        "type": "DATE",
        "nullable": false,
        "pk": true,
        "part": false,
        "enum": null
      }
    ],
    "assetRisks": []
  }
}
```

按表名与按 ID 读取详情时，`assetRisks` 可含当前用户可见的[表治理检查及审计摘要](./asset-risk-integration-design.md)。每项提供 `risk_id`、`rule_code`、`risk_source`、`severity`、`asset_name`，汇总项额外提供 `count`，公开审计项提供 `issue_type`。客户端按规则码本地化。空数组也可能表示未授权、未知或检查暂不可用，不能据此断言无风险。

不存在的表返回统一错误格式（`404 Not Found`）：

```json
{
  "error": {
    "code": "ASSET_NOT_FOUND",
    "message": "未找到数据表: missing_table"
  }
}
```

### 2.6 资产身份与兼容查找

- 列表 / 详情 / 字段响应中的 `assetId` 是程序使用的 canonical read identity；`table_name` 只用于展示与兼容查找。
- 前端路由与小程序详情页在已知身份时通过 `assetId` 访问；旧 URL（如 `/data-warehouse/{tableName}`）继续可用。
- `GET /api/assets/tables/{tableName}` 及对应的 fields / ddl / PUT / DELETE 兼容入口按确定规则处理：

| 匹配数量 | 行为 |
| --- | --- |
| 0 | `404` `ASSET_NOT_FOUND` |
| 1 | 正常返回 |
| >1 | `409` `ASSET_AMBIGUOUS`，`error.details[]` 列出候选资产的 `assetId`、`tableName`、`schema`、`sourceKey` |

禁止 first match；同名资产必须通过 `assetId` 精确访问。`source_key IS NULL` 的 legacy 资产不会被 metadata ingestion 自动 claim，仍可通过自身 `assetId` 访问。

### 2.7 资产 ownership 与人工编辑

`PUT /api/assets/{assetId}` 与兼容入口 `PUT /api/assets/tables/{tableName}` 的列级行为由资产类别决定：

| 资产类别 | 可人工编辑 | 拒绝 |
| --- | --- | --- |
| `source_key IS NOT NULL`（source-bound） | portal-owned 列：`cn` / `layer` / `domain` / `owner` / `grain` / `cycle` 及字段 `cn` / `enum` | asset 级 `name` / `schema` / `desc` 与字段级新增 / 删除 / rename / 技术属性 → `422 SOURCE_OWNED_ATTRIBUTE`，整请求不落库 |
| `source_key IS NULL`（portal-only） | 全部非 system 列（含 `name` / `schema` / `desc` / rename / 字段增删改） | — |

- 只回传当前值（strip / normalize 后相等）不视为修改；可选 `desc` 的 `null` 与 `""` 等价。
- 拒绝响应沿用统一 error envelope：`error.code = "SOURCE_OWNED_ATTRIBUTE"`，`error.details[]` 列出具体列或字段。
- `PUT /api/assets/{assetId}/fields` 只写字段与 `field_count`；source-bound 资产的字段级约束同上。完整 ownership / merge 矩阵见 [metadata-ingestion.md](./metadata-ingestion.md)。

## 统一搜索

Base Path: `/api/search`

统一搜索沿用[公开目录与登录管理策略](rbac/authenticated-read-model.md#explicit-anonymous-contract)。游客使用部署配置，`disabled` 时请求返回 401。有效登录会话沿用内部目录投影。搜索和返回字段共用投影，`matchedFields` 隐去该范围不可见的字段；结果始终过滤连接凭据和管理审计数据。

九类内置关键词搜索都按当前请求可见的文字计算命中、分组精确总数和同义词扩展。说明、注释、指标口径及来源字段中的隐藏片段不参与匹配，也不会改变扩词顺序或占用字段证据名额。例如，只有内部目录可见的连接地址仅在内部目录中可检索，连接凭据在两种目录中均不可检索。同一条记录中其余可见的文字仍可命中。

| 方法与路径 | 用途 | 调用方 |
| --- | --- | --- |
| `GET /api/search` | 关系库关键词检索 | UI |
| `GET /api/search/recommendations` | 可选的相关资产推荐 | UI |
| `GET /api/ai/status` | 当前会话可用能力及研发作用域 | UI |
| `POST /api/ai/ask/stream` | 单轮问答与指标研发，实时阶段事件 | UI · SSE |
| `POST /api/ai/ask` | 单轮问答 | 兼容 |
| `POST /api/ai/ask/progress` | 带执行进度的单轮问答 | 兼容 |
| `GET /api/ai/business-evidence/{kind}/{locator}` | 已授权的业务资产问答引用 | UI · 登录 |
| `GET /api/ai/indicator-evidence/{purpose}/{locator}` | 指标引用跳转前的权限与来源复核 | UI · 登录 |
| `GET /api/system/indicator-authorization` | 查看标准授权范围及发布状态 | AI 管理 |
| `PUT /api/system/indicator-authorization` | 确认、收窄或撤销当前标准授权 | AI 管理 |

### 单轮 AI 问答

`GET /api/ai/status` 返回当前问答的 `enabled`。满足研发授权时增加[研发能力和作用域字段](#指标研发能力与流式请求)。配置未就绪时停用问答，状态检查不调用大模型。启用指标标准授权后，可对已获准的用途发起不含检索文本的在线核验。启用条件见[配置指南](configuration.md#optional-single-turn-ai-asset-qa)。

普通问答请求使用 [AiAskRequest](../backend/app/contracts/ai_ask.py)。`query` 最多 500 字符且去除首尾空白后不能为空，`scope` 为 `all`，`topK` 默认 10、范围 1–10。研发分支仅由执行流接收显式 intent。三个入口沿用当前请求的公开目录或登录授权。

门户提交普通问答和指标研发问题时先去除首尾空白，再按 Unicode 码点检查 500 字上限。例如“𠮷安”计为两个字符。普通问答的回答正文 `AiAskResponse.answer` 最多 2,000 个码点。每个候选的 `matchEvidence` 最多包含 8 条检索依据，每条最多 256 个码点。首次展示和历史恢复使用相同的上限。执行流的 `message` 最多 300 个码点。复制排查信息时，`queryLength` 使用相同的计数方式，不包含问题原文。

普通 JSON 入口返回 `AiAskResponse`。兼容进度流发送 `progress` 与最终 `result`。当前 UI 的执行流发送实际阶段 `step_start`、`step_complete` 或 `step_error`，通过至多一个 `answer` 发送完整的结果对象（含可用的失败结果），并以 `done` 结束。执行流事件携带 `request_id`，等待期间可发送 SSE 注释 `: keep-alive`。

`answer` 与 `done` 共同确定流的终态。普通问答和指标研发的 `answered`、`partial_answer` 均对应 `done.data.status=completed`，普通问答的 `insufficient_evidence`、`metadata_count_answered` 也对应 `completed`。失败回答对应 `failed`，取消使用无 `answer` 的 `cancelled`。当前服务端将回答中的非空 `reasonCode` 原样带入 `done.data.reasonCode`。客户端校验已提供的终态原因码与回答一致，并兼容历史帧省略该字段。

普通回答的 `answered` 和 `partial_answer` 使用 DAP 核验后的候选与一一对应的引用。`resultsTruncated` 表示候选范围受限；`insufficient_evidence`、`retrieval_unavailable` 和 `generation_unavailable` 区分当前证据不足、未能检索和未能生成。目录统计见[统计结果语义](ai-metadata-count.md)，研发结果见[指标研发契约](ai-indicator-development.md#api-调用与-sse)。JSON 模型以 [Pydantic 契约](../backend/app/contracts/ai_ask.py)与运行时 OpenAPI 为准，执行流细节由 [SSE 回归样本](../backend/tests/fixtures/ai_ask_stream_contract.json)覆盖。SSE 传输阶段与完整结果，模型 token 留在服务端。

Local 执行流的 `planning.queries` 展示实际安排的查询，包含用户明确指定的各对象或原文关键词。不会按模型改写词和门户同义词补搜。客户端应按实际阶段接收事件，不假定检索次数或固定事件数。详见[本地目录查询](ai-ask-mvp.md#local-目录查询)。

有候选的普通问答在 `merge` 中报告 `fusionMethod: "stable_deduplication"`，表示按目录身份保留首次出现顺序。历史记录中的 `reciprocal_rank_fusion` 表示当时使用了排名融合。客户端遇到缺失或未知值时只展示已报告的计数，不推断排序方式。

普通表字段 External 执行流直接查询原文，`planningMode` 可为 `original_query` 或 `exact_identifier`。每题只有一轮，对外至多一次检索。要求运行索引核验时，证明缺失会报告 `external-gate`、零搜索请求和 `retrieval_unavailable`。旧多轮及 `dapMode: "hybrid"` 记录仍可回放。远端 `requestedMode`、`effectiveMode` 与 `strategy` 仍可为 `hybrid`。仓库分别保留[当前服务样本](../backend/tests/fixtures/ai_ask_stream_contract.json)和[旧版多轮样本](../backend/tests/fixtures/ai_ask_stream_legacy.json)。

启用[业务问答审批](configuration.md#业务问答审批)后，三个普通问答入口均可处理明确指名的报表名称、编码及用途问题、API 名称、编码及获准业务描述问题、词根缩写、中文含义及获准释义问题。手工码值表只支持获准的表编码和名称，不回答码值、说明、映射或血缘问题。API 的父系统只用于核验归属，不能据此回答参数或调用方式。词根的“缩写”和“中文含义”分别对应登记的编码和名称，仅在命中后选择要回答的属性。词根仅在业务问答的外部候选及相应引用中使用 `root`。缩写为 `categories` 时同样通过稳定引用核验，不打开分类列表。引用使用 `assetType=report`、`assetType=api`、`assetType=root` 或 `assetType=code_table` 与 `assetId=b1.<UUID>.<摘要>`，不能以可复用的编码打开。门户的 `/?evidence=<assetType>.<assetId>` 在进入、刷新和前进后退时向当前后端核验。读取成功返回已核准的单个 `AiAskCandidate`，匿名访问返回 401，登录后已撤回或无可用引用时返回 404，无法执行核验时返回 503。浏览器不将含此类引用的答案写入问答历史，离开页面时同步清理此类回答和未结束的问答，浏览器整页缓存恢复时不能沿用旧答案。三个入口的显式业务问答和登录后查询引用的答复均禁止缓存。引用接口只提供已批准的展示属性，不提供工作负载、原始行或审批内容。

普通 SSE 客户端可发送 `Prefer: ask-choices` 请求登记选项。门户默认使用同源请求。独立跨源测试服务须在预检时允许该请求头。问题含地址、凭据等不适合外发的内容时，业务入口可在检索前结束，检索和生成均为 `not_run`。External 中明确问“哪份报表”或“哪个接口”且有已核验候选时，`step_complete` 的 `step_id=business-evidence`，`data.status=clarification`。数组 `data.choices` 按返回顺序仅含 `kind`、`code`、`name` 和稳定定位符 `locator`。本轮以 `insufficient_evidence`、`generationStatus=not_run` 和空引用结束。选项不进入问答历史。

确认时再次向同一 SSE 入口提交原问题及 `target`。裸编码只需指定 `kind` 为 `indicator`、`report` 或 `api`。从选项中确认报表或 API 时还须传回 `locator`。DAP 按当前身份重新核验分区与有效登记，用已核准编码在所选分区请求一次。定位符不授予权限，也不发往外部。确认登记不能证明问题中的其它业务条件，回答相应标明缺口。此交互不改变 JSON、进度轮询或指标研发请求结构。

通过[对应部署模式的登记与授权](configuration.md#受信指标检索)后，[External 普通问答指标检索](ai-ask-mvp.md) 只在 `/api/ai/ask/stream` 接受已登记登录主体的明确指标问题，沿用相同请求与引用契约。指标引用使用 `assetType=indicator` 与指标编码，来源表引用使用稳定数字 ID。明确询问计算输入时，直接聚合的唯一依赖与来源字段经 DAP 一致核验后，可返回 `assetType=field`、父表 `assetId` 和 `fieldId`。未经核实的来源字段不会自动成为结果字段或计算输入。浏览器无权指定投影、工作负载、服务或代次。

### 首页推荐配置 / Homepage Recommendations

`GET /api/search/hot-keywords` 按 `sort_order, id` 返回已启用的非空记录。旧客户端省略参数时继续获得原有两类内容；新版在支持研发时传入 `includeDevelopment=true`，服务端复核 Ask AI 就绪状态、指标研发开关及当前 `indicator:read`（含公开目录授权）后才返回研发示例。公共响应沿用 `{items: [{id, keyword, category, sortOrder}]}`。普通问答和研发目标各自用专属 category，传统搜索保留历史搜索分类，按当前可见模块过滤；三组各自按内容去重。

| 首页分组 | 管理端 itemType | 存储 category | 点击行为 |
| --- | --- | --- | --- |
| 问 AI 示例 / Ask AI Examples | `ai_example` | `ai_example` | 普通 Ask AI，示例参与输入框轮播 |
| 指标研发 / Metric Development | `indicator_development` | `indicator_development` | 共享流接口，显式发送研发 intent，另有自定义输入 |
| 热门搜索 / Popular Searches | `hot_keyword` | `all` 或历史搜索范围，如 `asset`、`metric` | 在当前范围搜索，更新 URL |

系统管理的「首页推荐配置」左侧可选择类型筛选，拖动手柄或使用上移、下移调整首页顺序。「全部推荐」仅用于筛选。开启或关闭「首页显示」后，重新进入或刷新首页即可读取已保存的设置。表格默认按分组顺序、组内排序值、ID 升序排列。在「排序」或「推荐类型」表头连续点击可切换升序、降序和默认排序。筛选、排序应用于完整列表，再分页。

`GET /api/search/hot-keywords?includeGroups=true` 在原有 `items` 旁返回 `groups`，按配置顺序排列。省略参数沿用原响应。每组包含 `itemType`、`sortOrder` 和 `visible`。显隐仅作用于首页推荐区域，输入框轮播、问 AI 按钮、普通搜索和能力准入各自沿用原有配置。功能可用且分组开启时，指标研发即使没有启用的示例也显示「自定义研发目标」。

`GET /api/system/search-hot-keywords/groups` 需要 `system:param:read`，`PUT` 需要 `system:param:write` 并记录操作审计。写入体为 `{"groups":[...]}`，三个真实类型各出现一次，排序值为互异的 0–99999 整数，显示状态为 JSON 布尔值。一次提交保存整组设置。「恢复默认推荐」接受 `scope`（任一 itemType 或 `all`），在该范围补齐缺失的默认推荐项，同时恢复三个分组的默认顺序和显示状态，保留现有推荐项的排序与启停。

静态 Mock 在当前浏览器标签页的 sessionStorage 中模拟三类配置、排序、恢复和审计，使用与后端一致的默认数据。Mock 只提供本地普通问答，研发需要服务端授权。

In **System Administration → Homepage Recommendations**, select a group to filter the table. Drag its handle or use the move buttons to change homepage order, and use **Show on home** to set its visibility. Click **Order** or **Recommendation type** to cycle through ascending, descending and default ordering for the filtered table. After saving, reopen or refresh the homepage. **Restore defaults** resets all group settings and adds missing default items for the selected filter. Existing item order and status are preserved. AI Management and catalog permissions still control AI and metric development access.

### 指标研发能力与流式请求

工作空间调用 `GET /api/ai/status` 时发送 `Prefer: indicator-development-state`。响应头包含 `Vary: Prefer`，原客户端可以继续省略该请求头。扩展响应区分以下状态。

| indicatorDevelopmentState | indicatorDevelopmentVisible | 行为 |
| --- | --- | --- |
| disabled | false | 总开关、子开关或部署控制已关闭功能 |
| denied | false | 入口权限未获确认，省略投影和作用域 |
| pending | true | 尚缺必要配置、用途授权或已核验的发布记录 |
| unavailable | true | 索引失效或暂时无法核验，可重新检查 |
| ready | true | 本次预检通过，执行仍须独立准入 |

`indicatorDevelopmentEnabled` 表示当前会话可确认功能已开启。权限无法确认时也返回 false，客户端根据状态展示通用提示。仅可见的入口带有 `indicatorDevelopmentScope`。缺少模型配置时，即使普通问答 `enabled` 为 false，获准的用户仍能看到待配置提示。只有同时满足 `ready`、两个开关、可见性和 `indicatorDevelopment: true` 才能提交。工作空间不使用首页分组判断权限。外部执行预检失败在分配工作进程前返回 403（授权）或 503（尚未就绪），不会转交普通问答。

扩展响应中，受管普通问答的有效授权单独返回可选 `indicatorAskScope`，即使研发关闭也独立核验。该会话标记仅用于清除旧答案和引用。切换账号、变更授权或更换发布代次时标记变化；撤销或无法核验时省略。不能把标记提交给检索服务当作准入凭据。

原生入口的已登录 External 会话可在 `GET /api/ai/status` 收到可选 `indicatorRetrieval`。键 `ask` 和 `development` 分别表示普通问答和研发，未开放的研发用途可省略。值 `configured` 表示本次用途预检通过。标准授权还要求当前发布与服务的在线探针通过，旧配置仅核验本地准入。其他值为 `not_configured`、`unauthorized`、`unsupported`、`unavailable`、`stale` 或 `partial`。不返回审批路径、回执、工作负载名或认证信息。仅研发用途获准时普通问答不能借用该审批。原生 External 不向访客开放指标研发。

指标检索阶段沿用 `indicator-evidence` 的 `data.status`。除上述失败状态外，实际检索区分 `available`、`empty`（健康零候选）、`insufficient_evidence`（未核实唯一登记）与 `partial`，普通登记核验还可报告 `degraded`。健康空结果与证据不足均不能证明不存在。全角色检索均失败时返回 `retrieval_unavailable` 和失败终态。部分故障保留独立角色的未核实状态。配置和处置见[受信指标检索](configuration.md#受信指标检索)。

- `GET /api/ai/status` 沿用 Ask AI 的公开目录门禁，响应禁止缓存。Ask AI 就绪、研发子开关开启、当前主体具有 `indicator:read` 且所选路径通过准入时，附带 `indicatorDevelopment: true` 和 `indicatorDevelopmentScope`（登录态使用 `signed_in:<服务器生成的不可逆会话标记>`，游客使用 `strict` 或 `internal`）。未请求扩展状态时，其余响应省略这两个字段。投影变化时首页撤回上一范围的研发内容。
- `POST /api/ai/ask/stream` 接受 `{"intent":"indicator_development","query":"…"}`。关闭公开目录时游客返回 HTTP 401。已到研发准入但任一开关关闭、Ask AI 不可用或目录授权失败时返回 HTTP 403。省略研发意图时沿用普通问答。
- 允许访客使用研发的目录路径按当前公开投影读取。Worker 和答案发送端对照准入时的身份与投影复核。运行中失效时流返回失败终态和安全错误。结果、引用与字段规则见[指标研发契约](./ai-indicator-development.md#api-调用与-sse)。

### 指标标准授权与引用

仅适用于已按[合成演示决策](adr/004-standard-demo-indicators.md)或原独立评审流程完成[标准授权部署](../DEPLOYMENT.md#启用受信指标候选)的 External 指标服务。门户管理路由使用会话权限，快照导出、发布回执和逐阶段回查仅在[专用监听](catalog-snapshot.md#指标标准授权协议)开放。

**管理诊断**　新增字段向后兼容。缺失表示未核验。问答诊断不会发送模型请求或占用额度。

- `GET /api/system/rag-search-config/diagnostics` 的 `modelStatus` 区分问答模型配置、停用、配置不全和不可用。`catalogAsk` 给出当前账号的目录问答预检结果。表字段的 `indexConsistency` 可返回 `published`、`modelVerified` 和服务报告的 `builtAt`。后者是构建时间，`verifiedAt` 仅表示核验时间。
- 指标授权响应的 `accountListed` 表示当前账号在授权名单中。`purposeStatus.ask` 和 `purposeStatus.development` 分别给出 `configured`、`disabled`、`unauthorized`、`not_published`、`not_configured`、`stale`、`unsupported`、`unavailable` 或 `model_unavailable`。具备发布及用途授权时还要在线核对服务。发布记录可附 `entityCount`、`chunkCount` 和历史中该代真实的 `publishedAt`。失效代次不报告为已发布，可返回 `indexReason=stale`。最终权限仍逐请求判定。

**查看范围**　`GET /api/system/indicator-authorization` 要求 `system:param:read`、`indicator:read`、`metadata:read` 和 `asset:read`。成功返回 200，响应位于 `data`，禁止共享缓存。基础字段为 `status`、`users`、`purposes`、`metrics`、`tables`。可核实时还返回 `preview`、`serviceUrl` 和 `catalogId`。指标仅列 `code`、`name` 与允许使用的 `attributes` 名称。依赖只列获准的表名及 `fields` 字段名。

| `status` | 含义与可用操作 |
| --- | --- |
| `unconfigured` / `review_required` | 未配置目录或尚未登记。由运维核对部署条件。 |
| `pending` | 已有可核实范围，等待管理员确认账号和用途。 |
| `authorized` | 已授权，须完成发布才能检索。 |
| `published` | 已有接收回执。另含 `indexGeneration` 及 `availability.ask`、`availability.development`。两个布尔值针对查看者的当前能力，不推断其他用户的权限。 |
| `unavailable` | 范围或目标暂时无法核验。若仍返回已有授权与 `preview`，可撤销全部授权，不能用该预览新增授权。 |

**变更范围**　`PUT /api/system/indicator-authorization` 还要求 `system:param:write`。JSON 对象只接受以下三个字段，成功返回与读取相同的结构。

- `preview` 原样回传本次查看获得的 64 位小写十六进制标记。服务端核对授权序列与当前范围，浏览器无权指定目标地址、凭据、模型、指标值、依赖或发布代次。
- `users` 为去重后的完整登录账号数组，最多 32 个。每项非空、首尾无空白，最长 128 个字符，均须满足[主体及完整投影检查](rbac/README.md#dap-typed-指标候选核验)。
- `purposes` 为 `ask`、`development` 中一个或两个不同的值，适用于列表中的所有账号。一次提交替换整个授权范围。收窄时只提交仍允许的账号和用途，全部撤销时两个数组同时传空。

需要登录时返回 401，管理权限或目录读取权限不足返回 403。预览过期或绑定冲突返回 409，刷新后重新确认。账号、用途或请求体不合格返回 422。无法核实状态时可返回 503。若提交中断，先重新查看已保存的决定和当前发布。禁止依据旧预览自动重放。

**指标引用**　标准授权下，SSE 最终 `answer` 内通过复核的目录指标引用可含 `indicatorReference`。使用本次意图对应的 `ask` 或 `development` 作为 `purpose`，原样将该标记作为 `locator` 请求 `GET /api/ai/indicator-evidence/{purpose}/{locator}`。登录后再次核对开关、账号、会话、用途、权限、完整投影、授权版本和代次。通过后返回 303 跳转至指标维护详情。未登录返回 401，已登录但标记错误、过期、撤权或无法复核时统一返回 404。引用响应禁止缓存和转发来源页。不得将旧标记带到其他会话，或在核验失败后用指标编码拼接链接。

### 可选 RAG 相关资产推荐

- `GET /api/search/recommendations?q=...` 与 `/api/search` 共用 Public Catalog 路由门禁和本次请求的有效目录投影；匿名目录关闭时不得通过推荐接口绕过门禁。普通 `/api/search` 是主路径，RAG 请求独立执行并有超时，失败不改变关键词结果。
- 关键词检索完整且无结果时，门户将独立返回的推荐列为“浏览其他目录资产”，仅说明目录校验状态。目录可见性不能证明资产与关键词相关。该展示不改变 API、检索顺序或普通搜索计数。
- 此能力默认 `disabled`。关闭时不向 RAG Service 发 HTTP 请求；模拟模式不制造推荐结果。DAP 只作为 HTTP Client Adapter，不导入 `dap-rag-lab`，不加载 BGE/PyTorch、不读 LanceDB，也不执行 RAG CLI。
- `GET /api/system/rag-search-config` 与 `GET /api/system/ai-llm-daily-quota` 通过 `credentialEditable: true` 标记写入能力，实际编辑仍需 `system:param:write`。两个 PUT 接受可选的只写 `credential`。省略保留，字符串替换，`null` 移除。新增和替换时必须同时提供 `serviceUrl` 或 `baseUrl`。密钥限 1–4096 个无空白可打印 ASCII 字符，拒绝用空串表示清除。更换地址须显式替换或移除原凭据。服务启用所需凭据不可直接删除。配置、密文与变更审计一起提交，读取和错误均不返回凭据。
- `POST /api/system/ai-llm-daily-quota/test` 需 `system:param:write`。请求含 `baseUrl`，可选 `credential`。`action=test` 另需 `model`，可传 `disableThinking`。`action=models` 返回候选模型名。`POST /api/system/rag-search-config/test` 权限相同，接收 `serviceUrl` 和可选 `credential`。省略凭据仅复用匹配地址的已存值。成功返回 `data.ok`、`data.latencyMs`，列举时附 `data.models`。供应商错误统一返回 422 和安全的 `code`、`error`，不改变门户登录态。测试不修改配置，只有实际模型调用计一次额度。
- `GET /api/system/rag-search-config` 和 `PUT /api/system/rag-search-config` 分别要求 `system:param:read` 和 `system:param:write`；`GET /api/system/rag-search-config/diagnostics` 要求 `system:param:read`。管理读取返回 `enabled`、`retrievalMode`、`serviceUrl`、`strategy`、`topK`、`timeoutMs` 和 `tokenConfigured`。设置语义见[检索配置](configuration.md#ai-ask-retrieval-modes)。
- 读取旧 Hybrid 行时，管理 GET 按启用状态返回目标 `retrievalMode`，未启用为 `local`，已启用为 `external`。旧 Hybrid 解析为 Local 时不回显旧地址，普通 Local 配置仅返回符合服务根地址校验的值。`legacyHybrid: true` 表示仍是旧行，`requireIndexProof: true` 表示必须核验。目标模式不代表当前主体已获准搜索。诊断会给出未通过的原因。GET 不改库，客户端不得回传 `legacyHybrid`、`tokenConfigured`。完整备份须单独保存原配置。
- 管理 PUT 仅写入 `local` 或 `external`，省略时保留存储值。显式 `hybrid`、`null`、取消已有核验要求或非法值返回 422。旧客户端写回 Hybrid 时须升级。旧行改存已启用的 External 前按当前管理员核验服务、授权、来源、覆盖和代次，核验失败返回 422 并保持原行。每次问答仍按实际用户核验。可显式要求 `requireIndexProof: true`。从旧 Hybrid 改存任一模式会自动保留此要求，后续更新不可移除。该字段不改变检索服务的请求体。一次 PUT 读取与写回之间，如其他请求已更改该行，服务返回 409（`RAG_CONFIG_CONFLICT`），客户端应重新读取并确认修改。诊断的 `eligibleBranches` 最多一项，检查未通过可为空。管理诊断仅代表当前管理主体，实际派发以单题事件为准。
- DAP 通过服务端 Bearer 认证调用 HTTP Search Service v1 的 `POST /api/v1/search`，请求体为 `query` 与 `topK`。服务端检索模式由 RAG 服务决定。健康与就绪诊断读取 `/healthz`、`/readyz`。客户端丢弃远端错误正文，返回归一化的失败状态。
- DAP 不信任远端名称、描述、URL、检索证据或分数。每个远端 `assetId` / `fieldId` 均按当前请求的公共目录重新回查，核验实体类型与父子关系，只从 DAP 权威公开投影生成展示字段；未知或陈旧 ID 会被拒绝。目录不可用时 fail closed。公开响应不含远端分数、索引代次或 LLM 文本。
- DAP 推荐响应包含 `query`、`status`（`disabled` / `available` / `degraded` / `unavailable`）、`recommendations`、`count`、`elapsedMs` 和安全原因码 `reasonCode`。`available` 且 `count=0` 表示检索成功但没有命中；它与 `disabled`、`unavailable` 有明确区别。字段项返回 DAP 规范 `assetId`、`fieldId` 与同一 `assetId` 的 `relatedTable`；UI 以 canonical ID 打开既有资产详情。
- RAG 接入仅使用基础后端 HTTPX 依赖；不增加 LanceDB、BGE、PyTorch 等依赖。超时、认证失败、服务不可用或目录验证失败只隐藏/降级推荐，不影响确定性搜索。推荐接口不调用 LLM、不提供“智能解答”，也不写入或修改资产目录；单轮 AI 问答是另一个独立的默认关闭入口（`POST /api/ai/ask`、`/api/ai/ask/progress`、`/api/ai/ask/stream`，当前 UI 使用 `/api/ai/ask/stream`），其契约见[单轮 AI 问答](#单轮-ai-问答)。

### 全站每日 AI 问答次数额度（Issue #549 后续语义修正）

- `GET /api/system/ai-llm-daily-quota` 要求 `system:param:read`，响应 envelope 的 `data` 包含 `parameterCode`、`dailyLimit`、`used`、`remaining`、`businessDate`、`timezone` 以及 `enabled`、`indicatorDevelopmentEnabled`、`baseUrl`、`model`、`timeoutMs`、`maxTokens`、`disableThinking`、`apiKeyConfigured`。管理响应同时返回 `configurationSource`（`absent / quota_only / legacy / stored`）与模型 `availability`（`disabled / enabled / forced_off / invalid_deployment`）。损坏 JSON、无效字段或读库失败返回带安全错误说明的 500。子开关返回数据库保存值或缺项默认值，总开关关闭时仍保留该值。首页按会话读取 `GET /api/ai/status` 的有效能力。
- `used` / `remaining` 的单位是问答次数，不是 LLM HTTP 请求次数。
- `PUT /api/system/ai-llm-daily-quota` 要求 `system:param:write`，支持部分更新，如 `{"indicatorDevelopmentEnabled": false}` 或 `{"dailyLimit": 50}`。开关使用 JSON 布尔值，遗漏字段保留原配置及回退行为。额度为 1–2,147,483,647 的整数，保存在 `p_code_item.item_value`。非敏感 LLM 配置保存在同一行的 `ext_json`，更新与 `p_operation_log` 审计使用同一事务。API Key 单独加密保存。参数编码 `AI_LLM_DAILY_LIMIT` 不变，管理员界面名称为「每日 AI 问答上限」。
- 默认上限 50 次，按 Asia/Shanghai 自然日，全站及跨应用实例共享。`/api/ai/ask`、`/api/ai/ask/progress`、`/api/ai/ask/stream` 每个实际发起至少一次真实 Provider HTTP 调用的合法问答最多计一次；内部规划、生成和重试的模型 HTTP 调用次数与配额解耦。没有发起 LLM HTTP 请求的纯目录统计等请求不扣减；已发起调用后失败/超时/取消仍计一次。普通搜索、RAG 推荐、前端 Mock 演示不消耗额度。
- 既有 `0015_ai_llm_daily_quota` 表结构继续复用，不增加 Migration；计数通过共享用量行的原子条件 UPDATE 实现并发安全和自然日重置。GaussDB/DWS 有既有 adapter。额度耗尽以 `llm_daily_quota_exceeded` 返回；配额数据库或配置无效时 fail closed 并返回 `llm_quota_unavailable`。升级与回滚见[历史配置迁移](configuration.md#upgrade-from-legacy-ai-environment-settings)。

### 接口与查询参数

- `GET /api/search`
- `q`：搜索关键字；服务端会去除首尾空白
- `scope`：搜索范围，默认 `all`；当前别名包括 `metric` → `indicator`、`apiAsset` → `api`；`scope=asset` 只返回资产组（结果为稳定排序，URL 可分享、可刷新、可重复）
- `limit`：每个结果分组返回的 item 上限，默认 `5`，超过上限 `50` 时截断；`limit` 不影响 `count`

### 返回格式

成功响应包含 `query`、归一化后的 `scope`、`groups`、`total`、`estimatedTotal` 和 `hasMore`。每个分组包含 `type`、`label`、`module`、`count`、`hasMore` 和 `items`；结果项包含 `id`、`title`、`subtitle`、`meta`、`module`、`ref`、`type`、`category` 和 `matchedFields`。资产类型结果额外包含 `assetId`，作为导航与后续读取的 canonical identity；`id` / `ref` 仍为表名，只用于展示。

### 分组计数语义（mock 与 remote 一致）

| 字段 | 语义 |
| --- | --- |
| `groups[].count` | 该分组**实际命中总数**（不受 `limit` 截断影响） |
| `groups[].items` | 当前响应返回的分组条目（最多 `limit` 条） |
| `groups[].hasMore` | `count > len(items)`，即当前分组被截断 |
| `total` | 各分组 `count` 之和 |
| `estimatedTotal` | 兼容字段，与 `total` 同值 |
| `hasMore`（顶层） | 任一分组 `hasMore` 为 true |

每个可见实体在一次查询内同时取回首页和精确总数。未命中时总数为 0。资产和指标各自仅为本页条目批量读取字段说明，每条最多 3 项。`scope=all` 只显示有命中的分组。指定单个范围时，成功但无命中的分组仍返回空列表。

### 原词和同义词

- 先按原词匹配。所有可见分组均成功且总数为 0 时，才会按内置同义词或别名搜索一次。菜单范围、公开字段策略与原词相同，`%`、`_` 按字面匹配。独立的 RAG 推荐不参与计数。
- 扩展有命中时，`expandedFrom` 为原词，`expandedTerms` 按词表顺序列出所有命中词，包括只命中预览范围以外记录的词。每组按目录记录计数，多词命中同一记录只计一次。同名资产、同名映射字段分别计数。
- 扩展结果按第一个命中词、原分组顺序排列，排序值相同时以记录主键稳定排序。`matchedFields` 首项说明原词与首个命中词，其余证据只取自该词。浏览器按原始整数精度保留 `assetId`，用于资产跳转和推荐去重。
- 部分分组失败时，`partial=true`、`failedGroups` 列出失败范围，合计只含成功分组。原词阶段有失败时不触发扩展。全部分组失败时返回搜索数据源错误。

### 资产匹配范围（`matchedFields`）

资产实体（`type: "asset"`）的命中范围：

1. 表级元数据：`table_name` / `table_cn_name` / 主题域名称与编码 / `schema_name` / `layer_code` / 负责人 / 粒度 / 周期 / `table_desc`；
2. 资产字段（`p_asset_field`，仅 `is_deleted = 'N'`）：`field_name` / `field_cn_name` / `field_desc`。

字段命中时：

- 资产只返回一次（同一资产多个字段命中不会重复）；
- `matchedFields` 追加轻量解释项：`{ "label": "字段", "value": "<field_name> <field_cn_name|field_desc>" }`，最多 3 条，不返回字段类型、可空等完整字段定义；
- 表级元数据命中仍使用原有 `label`（例如 `资产中文名`、`描述`），可同时出现。

`GET /api/assets/tables?keyword=`（数据仓库资产列表）与统一搜索共享同一份资产匹配契约（字段列由 `backend/app/services/asset_field_match.py` 单点声明）。资产组的“查看全部”沿用原关键字。如果结果含 `expandedFrom`，数据仓库 URL 保留原词 `q` 和 `keywordMode=expanded`，列表请求将 `q` 作为 `keyword` 传给服务端。分页、切换层级或主题域、刷新和从详情返回会保留模式。手动编辑或清空搜索框会退出扩词模式，并保留已打开的新增或编辑草稿。带有效资产 ID 的单项仍直接打开详情，返回列表时保留对应查询。扩词结果缺少有效 ID 时按当前响应的规范原词进入列表。

### 可复制的搜索请求

```bash
curl --get "http://127.0.0.1:15099/api/search" \
  --header "Accept: application/json" \
  --data-urlencode "q=包裹数" \
  --data-urlencode "scope=asset" \
  --data-urlencode "limit=5"
```

成功响应（`200 OK`，只存在于字段中的业务词）：

```json
{
  "query": "包裹数",
  "scope": "asset",
  "groups": [
    {
      "type": "asset",
      "label": "资产",
      "module": "dwm",
      "count": 2,
      "hasMore": false,
      "items": [
        {
          "id": "DWM_FULFILLMENT_DELIVERY_1D",
          "title": "DWM_FULFILLMENT_DELIVERY_1D",
          "subtitle": "履约配送日汇总",
          "meta": "履约 / DWM / 林晓",
          "module": "dwm",
          "assetId": 101,
          "ref": "DWM_FULFILLMENT_DELIVERY_1D",
          "type": "asset",
          "category": "资产",
          "matchedFields": [
            { "label": "字段", "value": "package_count 包裹数" },
            { "label": "字段", "value": "on_time_count 准时包裹数" }
          ]
        }
      ]
    }
  ],
  "total": 2,
  "estimatedTotal": 2,
  "hasMore": false
}
```

分组被 `limit` 截断时（例如命中 10 条、`limit=5`）：

```json
{
  "type": "asset",
  "label": "资产",
  "module": "dwm",
  "count": 10,
  "hasMore": true,
  "items": [{ "...": "最多 limit 条" }]
}
```

门户对 `hasMore` 为 true 的分组展示“查看全部 N 条”，点击后跳转到对应模块（资产组进入数据仓库资产列表）并携带同一关键字。资产分组按上述规则传递扩词模式。门户不提供第二套搜索结果详情页。

## 3. 字段映射模块 `field-mappings`

Base Path: `/api/field-mappings`

### 3.1 核心模型

#### FieldMappingRow

`tablePk` 是所属表映射的持久化主键；`sourceSystemId` 是上游卸数系统主键（对应 `p_upstream_system.system_pk`），用于程序关联和筛选；`srcSystem` / `systemName` 只承载展示名称，`systemCode` 是用户侧消歧编码。

```json
{
  "tablePk": 201,
  "sourceSystemId": 1,
  "systemCode": "MEM",
  "systemName": "会员中心",
  "srcSystem": "会员中心",
  "srcTable": "MEMBER_PROFILE",
  "srcTableCn": "会员档案表",
  "srcField": "MEMBER_CODE",
  "srcType": "VARCHAR(40)",
  "srcComment": "会员编码",
  "targetLayer": "DWD",
  "targetTable": "DWD_MEMBER_PROFILE",
  "loadMode": "incr_zip",
  "targetField": "member_id",
  "mappingRule": "直接映射",
  "updatedAt": "2026-06-05"
}
```

#### FieldMappingStats

`sourceTableCount` 按持久化的 `tablePk` 计数。同一系统的同名来源表可以有多条独立映射。统计和列表可单独请求。统计覆盖所有匹配的有效字段，以及至少有一个匹配字段的有效表和上游系统。没有公共数据源关联的映射仍可通过上游系统访问。

关键字命中表名或系统等上层属性时，该表所有满足其他条件的字段都计入。仅命中部分字段时，表行中的字段数、已映射数和空注释数也只统计这些字段。`loadMode` 按原值精确匹配，大小写或尾空格不同的旧码值不会计为配置完整。

```json
{
  "sourceSystemCount": 1,
  "sourceTableCount": 2,
  "fieldCount": 12,
  "mappedFieldCount": 10,
  "unmappedFieldCount": 2,
  "emptyCommentCount": 1,
  "coverage": 83
}
```

#### TableMappingRow

`GET /api/field-mappings/tables` 按持久化映射实体 `tablePk` 返回表维度聚合行；同一上游系统和源表映射到不同目标表或入仓方式时分别返回。`loadMode` 的受支持码值为 `full`（全量）/ `incr`（增量）/ `incr_zip`（增量拉链）/ `full_zip`（全量拉链）。导入增量映射时请使用 `incr`；`incremental` 不是兼容别名。读取旧记录时，未知码值仍保留，不计入入仓配置完整率的分子；未设置的入仓方式也不计入。

```json
{
  "tablePk": 201,
  "sourceSystemId": 1,
  "systemCode": "MEM",
  "systemName": "会员中心",
  "srcSystem": "会员中心",
  "srcTable": "MEMBER_PROFILE",
  "srcTableCn": "会员档案表",
  "targetLayer": "DWD",
  "targetTable": "DWD_MEMBER_PROFILE",
  "loadMode": "incr_zip",
  "mappedCount": 6,
  "coverage": 100,
  "updatedAt": "2026-06-05"
}
```

### 3.2 接口

源系统名称和简称用于显示，`id` 和 `sourceSystemId` 只供程序定位。常规界面显示 `name · systemCode`。

- `GET /api/field-mappings/source-systems`
- `GET /api/field-mappings/stats`
- `GET /api/field-mappings/fields`
- `GET /api/field-mappings/tables`
- `GET /api/field-mappings/export`
- `POST /api/field-mappings/import`（需要 `field_mapping:write`）

### 3.3 查询参数

#### 源系统导航

`GET /api/field-mappings/source-systems` 保留原有无参契约。它按上游和关联的数据源分组，返回全部分组以及每组的字段数 `count`。同一个上游可以出现在多个分组中。需要完整分组计数的调用方仍可使用该形式。

侧栏使用 `GET /api/field-mappings/source-systems?view=options&page=1&pageSize=20`。存在未删除的映射表且该表有未删除明细的上游系统各占一项。已删除的上游不参与，停用但保留映射的上游仍可浏览。按名称、简称、上游主键依次排序。

- 返回 `items`、`page`、`pageSize` 和匹配的上游总数 `total`。页码从 1 开始，默认每页 50 项，最多 200 项。越界时保留精确总数，返回空数组。
- 每项只含 `id`、`sourceSystemId`、`name` 和 `systemCode`。两个编号均为上游主键。该视图省略 `count` 和 `dataSourceId`。
- `keyword` 在当前访问者可见的名称和简称上做不区分大小写的子串匹配。两段各去掉首尾空白，之间以一个空格连接。`%` 和 `_` 按字面匹配。可使用下述上游标识参数之一精确定位。
- 切换侧栏来源会清除链接中的表主键，保留筛选表单里已应用的表名等条件。已选来源在翻页和搜索后仍然显示。直达链接若没有可用的列表行，按上游标识查询一项来补充名称。没有匹配项时只显示通用提示，定位失败可单独重试。选项页加载失败可重试或退回上一页，不影响主列表。
- 新旧版本分批部署时先升级服务端，回退时先回退前端。旧服务端不支持选项分页。前端会将缺少分页信息、错页或条目格式错误的响应显示为可重试的局部错误。

#### 列表和统计

`GET /api/field-mappings/stats` 默认保持原有的 `data` 响应。指定 `includeReadiness=1` 且没有非空的业务筛选值时，额外返回顶层 `readiness`，与 `GET /api/portal/readiness?module=mapping` 的 `data` 口径一致。它用同一次查询的已映射字段数和字段总数计算，保留一位小数。原 `data.coverage` 仍取整数百分比。带筛选的统计只描述当前结果，侧栏在本次访问中独立显示全局覆盖率。

首屏全局统计未完成时切换来源，侧栏仍使用该请求的全局覆盖率，统计卡只接收当前筛选的结果。带筛选直达、未返回覆盖率或统计请求失败时，侧栏可独立查询和重试。

下列参数由 `stats`、`fields`、`tables` 共用：

- `keyword`：全局关键字
- `sourceSystemPk` 只接受有符号 BIGINT 十进制主键。历史库存在负数主键时，导航、直达链接、列表、统计、选项和导出用此参数与同名技术标识区分。该参数需要新版服务端和前端，旧版不识别。无参接口和原有链接继续使用原契约。
- `sourceSystemId` 为规范的上游系统主键筛选，对应 `p_upstream_system.system_pk`。选择“全部”时省略该参数。兼容拼写为 `source_system_id`
- `upstreamSystemId`：兼容别名，内部同样按上游系统主键（或既有唯一技术标识）解析
- `srcSystem`：deprecated 的展示名称筛选，仅按名称匹配，不承担唯一系统身份；同名系统会同时返回
- `dataSourceId`：deprecated 的公共数据源兼容筛选，不会被当作上游系统主键
- `srcTable`：源表名，模糊匹配
- `srcField`：源字段名，模糊匹配
- `emptyComment`：`yes` / `no`
- `targetTable`：目标表名，模糊匹配
- `targetField`：目标字段名，模糊匹配
- `tablePk` 为字段所属表映射的持久化主键，用于精确定位一条表映射及其字段

优先使用非空白的 `sourceSystemPk`。超出 -9223372036854775808 到 9223372036854775807 范围或格式不合法时返回空集合。未指定时依次取 `sourceSystemId`、`source_system_id`、`upstreamSystemId` 中首个非空白值。旧链接携带的非数字系统技术标识仍可查询。四者均为空白或缺省时才使用 `dataSourceId`。`tablePk` 与上述范围取交集。除 `sourceSystemPk` 外，数字键支持十进制 0 到 9223372036854775807。非法表号、非法数据源号或超出范围的数字键返回空集合，导出仅返回表头。请以原始十进制编号构造查询，避免大整数舍入。

`GET /api/field-mappings/fields` 和 `GET /api/field-mappings/tables` 均支持以下分页参数。

- `page` 从 `1` 开始，默认 `1`。越界时返回空 `items` 及匹配范围的精确 `total`。
- `pageSize` 默认为 `50`，上限为 `200`。字段列表也接受原有的 `limit` 参数，二者同时提供时优先使用 `pageSize`。

表列表按上游系统名称、简称、系统主键、来源表名、目标表名和 `tablePk` 稳定排序。每次表列表请求在同一条 SQL 中取得总数和本页聚合。两次独立的 HTTP 请求之间如有写入，统计和列表都能看到各自查询时已提交的数据。

`GET /api/field-mappings/fields` 还支持以下排序参数。

- `sortKey`：排序字段，允许 `srcSystem` / `srcTable` / `srcField` / `srcType` / `srcComment` / `targetTable` / `targetField` / `mappingRule`
- `sortDirection`：`asc` / `desc`

字段列表的精确总数和本页明细来自同一条 SQL。默认按上游系统名称、简称、系统主键和来源表名排序。同一系统下来源表名相同时，先按字段顺序和来源字段名排列，再按目标表名、目标字段名、`tablePk` 和 `fieldPk` 排列。因此不同映射表的字段可能交错出现在同一页。指定有效的排序字段时先按该列排序，同值再按默认顺序排列。文本列中的空值、空串和仅含普通空格的值排在其他值之后。未知排序字段沿用默认顺序。

侧栏翻页与主列表翻页相互独立。远程字段视图的目标层、入仓方式只在当前页排序，保留原有全局顺序和页码，CSV 使用全局顺序。表视图的列排序只调整当前页，导出沿用下述表视图导出契约。

### 3.4 字段分页返回

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "pageSize": 20
}
```

#### 导出完整筛选结果

`GET /api/field-mappings/export` 默认使用 `view=field` 导出字段，`view=table` 导出表。其他视图返回 `400`。导出沿用上述筛选，忽略 `page`、`pageSize` 和 `limit`。字段视图沿用字段排序。表视图支持按 `srcSystem`、`srcTable`、`srcTableCn`、`targetLayer`、`targetTable`、`loadMode`、`mappedCount` 或 `emptyCommentRate` 升降序排列，同值时沿用表列表顺序。聚合值基于全部匹配字段。

每份文件用一条映射查询按顺序分批读取，每批最多 200 行。并发提交不会改变已打开查询的后续批次。导出需要处理全部命中项，排序和生成大文件仍有时间与临时磁盘成本。服务端生成完成后再发送带 BOM 的 UTF-8 CSV，空结果保留表头。入仓方式按原码值精确识别，缺失或空白显示“未设置”，其他非标准值显示“未知（原值）”，保留原有大小写和尾空格。

登录用户需要 `field_mapping:read`。匿名导出默认关闭，须同时满足[公开目录和导出策略](rbac/authenticated-read-model.md)。所有批次使用同一字段投影。发送文件前重新核对账号、角色、权限或匿名访问策略。校验失败时丢弃文件，返回 `401` 或 `403`。

### 3.5 批量导入

`POST /api/field-mappings/import` 使用正式 Pydantic Contract，一次请求可提交多张表。当前只支持 `mode: "upsert"`：

```json
{
  "mode": "upsert",
  "dryRun": false,
  "items": [
    {
      "sourceSystemId": 103,
      "sourceTable": "ODS_CORE_ACCOUNT",
      "sourceTableCn": "账户信息",
      "targetLayer": "DWF",
      "targetTable": "DWF_ACCOUNT",
      "loadMode": "incr",
      "tableDesc": "账户加工",
      "fields": [
        {
          "sourceField": "ACCOUNT_NO",
          "sourceType": "VARCHAR(64)",
          "sourceComment": "账号",
          "targetField": "ACCOUNT_NO",
          "mappingRule": "直接映射",
          "fieldOrder": 1
        }
      ]
    }
  ]
}
```

表映射业务身份为 `sourceSystemId + sourceTable + targetLayer + targetTable + loadMode`。其中 `sourceSystemId` 对应 `p_upstream_system.system_pk`。同一上游系统和源表可以合法映射到多个目标表。`dataSourceId` 仅作为兼容输入，单独传入时必须能唯一解析到一个有效上游系统。同时提供两种编号时，两者必须指向同一归属。仅按数据源写入时先锁定候选上游，再锁定数据源并复核唯一归属。MySQL 在进入事务前按数据源预查候选主键，预查结果只用于定位锁。期间关联若已转到另一上游，则拒绝该项，请核对最新关系后重试。历史关联即使编号为零也要校验其可用性，响应中的可选 `dataSourceId` 只返回正数。

- 更新已有映射优先传 `tablePk`。服务检查它所属的上游系统和源表，按已存值补足省略的目标和入仓方式，再排除自身检查冲突。省略 `loadMode` 会保留历史原文。省略 `targetLayer` 会保留已有层码的大小写，历史空白层按 `DWF` 返回并在更新时写回。显式传入时去除首尾空白并规范大小写，例如显式传入 `full` 可纠正历史值 `FULL` 或带尾空格的 `full`。
- 不传 `tablePk` 时按完整五元组定位。比较名称和入仓方式时去除首尾空白并按 Unicode 大小写折叠，保留内部空格和重音差异。请求省略目标层时按 `DWF` 匹配，显式空白层不合法。显式层码转大写，入仓方式按大小写折叠保存。转换改变折叠后的身份或超过 32 个字符时保留去除首尾空白后的原文。`targetTable` 和 `loadMode` 可空，省略或空值按 NULL 参与业务身份。若要更新已有目标值，须提供完整身份或 `tablePk`。
- 数据库使用普通查询索引，应用检查完整身份。软删除记录也参与查重。发现多条相同身份或更新后将与其他记录冲突时，该项返回 `DUPLICATE_MAPPING_IDENTITY` 和冲突表号。字段映射身份按所属表的 `sourceField + targetField` 解析，遗漏的旧字段继续保留。

每个请求最多 500 项，每项 1 至 1,000 个字段。真实导入在每项事务中先锁定上游，再校验关联数据源，按所属表读取用于合并和审计的字段。新增和修改的字段分别按每批最多 100 行提交给驱动，表、字段和审计一起提交。某项失败会回滚整项，其余项继续处理。不同上游的并发写入仍可能遇到主键冲突，收到 `IMPORT_FAILED` 时请先核对该项和服务日志。

成功项返回 `created`、`updated` 或 `unchanged` 及实际使用的 `tablePk`。失败项包含 `failed`、`index`、`identity` 和错误码。`unchanged` 不写修改审计。统计直接读取已提交的数据。`dryRun: true` 只做校验和 action 预判，既不锁定写入也不写业务表或审计，新建预览不生成主键。

接口返回直接的导入响应：

```json
{
  "mode": "upsert",
  "dryRun": true,
  "summary": {
    "received": 1,
    "created": 1,
    "updated": 0,
    "unchanged": 0,
    "failed": 0,
    "fieldCount": 1,
    "createdFieldCount": 1,
    "updatedFieldCount": 0,
    "unchangedFieldCount": 0
  },
  "items": [
    {
      "index": 0,
      "identity": {
        "sourceSystemId": 103,
        "dataSourceId": 12,
        "sourceTable": "ODS_CORE_ACCOUNT",
        "targetLayer": "DWF",
        "targetTable": "DWF_ACCOUNT",
        "loadMode": "incr"
      },
      "action": "created",
      "fieldCount": 1,
      "createdFieldCount": 1,
      "updatedFieldCount": 0,
      "unchangedFieldCount": 0
    }
  ]
}
```

DWS 解析脚本保留源端只读 metadata 查询，但不再连接或写入 Portal 的 mapping business tables。脚本通过现有 signed session cookie 认证，不引入第二套 token 管理；凭据只通过安全运行时变量注入。例如：

```powershell
$env:DAP_SESSION_COOKIE = 'session=<signed-cookie-value>'
python backend/scripts/imp_dws_comments.py `
  --directory 'D:\dws-scripts' `
  --api-base-url 'http://127.0.0.1:15099' `
  --batch-size 100 `
  --dry-run
```

### 字段映射的人工辅助引用

登录且具备 `field_mapping:read`、`asset:read`、`code_table:read` 的用户可按精确 ID 查询。映射字段列表返回 `fieldPk`，导入及 CSV 沿用原协议。

| 方法与路径（前缀 /api） | 内容 |
| --- | --- |
| GET /field-mappings/fields/{fieldPk}/references | 返回映射摘要、mappingRevision、items、hasMore；page 从 1 开始，pageSize 默认 20、最大 100。 |
| PUT /field-mappings/fields/{fieldPk}/references/{uuid} | 提交 mappingRevision、tableId、registrationVersion、assetId、可选 fieldId/standardVersionId、sourceRole、joinCondition（可省略）和 processingNote。角色为 PRIMARY_INPUT、AUX_LOOKUP、ADDITIONAL_INPUT；UTF-8 条件最多 8 KiB，说明最多 16 KiB。相同 ID 重放保留原记录。 |
| DELETE /field-mappings/fields/{fieldPk}/references/{uuid} | 撤销引用并保留内容，再次撤销幂等。写操作另需 field_mapping:write。 |
| GET /manual-code-tables/registrations/{tableId}/mapping-references | 按登记反查，可按 fieldId、standardVersionId 过滤，分页同上。含历史状态、原映射端点和绑定的版次。 |
| GET /manual-code-tables/registrations/{tableId}/lineage-links | 另需 lineage:read。返回当前快照已核实的下游事实、程序、快照和图根 ID。 |

正向和反向查询均按引用 ID 升序分页，越界返回空列表且 `hasMore=false`。正向查询仍验证映射可用性并返回同次快照的映射摘要及修订号。历史引用可按原编号反查。

辅助引用的 `tableId`、`assetId`、`fieldId` 和 `standardVersionId` 遵循[手工码表登记的编号规则](#手工码表登记)。`registrationVersion` 仍为正整数。陈旧的映射摘要、登记版本、重复引用或已使用的请求 ID 返回 409。错资产字段、错登记版次返回 422。源表和字段文字只供说明。候选确认与正式血缘的写入接口各自独立。

## 4. 指标维护模块 `indicators`

Base Path: `/api/indicators`

### 4.1 核心模型

#### IndicatorItem

```json
{
  "id": "CUST00001",
  "name": "个体工商户标识",
  "meaning": "客户是否为个体工商户",
  "sourceAssetId": 101,
  "sourceAssetName": "DWS_CUSTOMER_PROFILE",
  "sourceAssetQualifiedName": "dws.DWS_CUSTOMER_PROFILE",
  "resultFieldId": 1001,
  "resultTableName": "DWS_CUSTOMER_PROFILE",
  "resultFieldName": "customer_type_flag",
  "aggregation": "NONE",
  "semanticState": "candidate",
  "dimension": "cus",
  "caliber": "涉农信息表口径",
  "path": "CUS > 客户基础 > 涉农标签",
  "status": "enabled",
  "registrar": "叶丽芳",
  "registeredAt": "2025-06-04"
}
```

### 4.2 接口

- `GET /api/indicators`
- `GET /api/indicators/dimensions`（维度目录）
- `GET /api/indicators/references/items`（[编辑器引用候选](#编辑器引用候选)）
- `GET /api/indicators/{indicatorId}`
- `GET /api/indicators/{indicatorId}/detail`（编码与 `dimensions` 同名时使用）
- `POST /api/indicators`
- `PUT /api/indicators/{indicatorId}`
- `PATCH /api/indicators/{indicatorId}/status`
- `DELETE /api/indicators/{indicatorId}`

### 4.3 查询参数

`GET /api/indicators`

- `summary=true` 直接启用分页，省略页码时从第一页开始。列表项只含 `id`、`name`、`meaning`、`dimension`、`caliber`、`caliberFormula`、`aggregation`、`path`、`status`、`registrar`、`registeredAt` 中可见的字段。公式和聚合方式用于比较，来源与口径 SQL 按需从详情读取。默认 `summary=false` 保留原有字段。
- `includeDimensions=true` 同样启用分页，并用本次请求的全局分面生成 `dimensions`。各项的 `code`、`label` 和 `count`、排序和权限沿用维度目录。首次进入和成功新增、修改、删除后可随列表取回目录，后续翻页与筛选只更新分面。省略此参数时响应不含 `dimensions`。
- 页面地址省略 `dimension` 表示全部，`dimension=` 表示未标注并向 API 传 `dimensionUnassigned=true`，`dimension=all` 匹配实际业务码 `all`。有显式维度时以该值为准，缺少维度字段的旧记录才从路径推导。切换筛选保留搜索词和待完善范围。
- `keyword` 按调用者可见的编码、名称、含义、口径、公式、SQL、路径和登记人做字面子串检索，同时搜索当前来源可见的表名、限定名、字段名及字段中文名。严格公开模式下不按隐藏的限定名检索。没有活动来源关系时，沿用单来源表头可解析的现表名、限定名和字段名。父表失效后，保留原有快照并标记未知，不用残留字段覆盖快照。
- 省略分页参数和两个开关时保留完整集合及历史表名、字段名的快照检索。传入 `page`、`pageSize`、`limit`、`summary=true` 或 `includeDimensions=true` 后按当前关系检索。`total` 是筛选后的精确总数，越界保留页码并返回空数组。`facets` 和 `stats.indicatorCount` 始终覆盖全部未删除指标。
- `dimension`：维度码，大小写不敏感。取值完全由数据决定 —— 系统不内置任何合法业务维度清单，任何符合存储格式的码（`^[A-Za-z][A-Za-z0-9_]{0,15}$`）都可直接筛选；格式非法的值不命中任何行（不会回退成「未标注」桶）
- `status`：`enabled` / `disabled`

`sourceAssetId` 与 `resultFieldId` 是稳定的机器引用；`resultTableName` / `resultFieldName` 保留为展示和兼容快照。两者同时存在时，服务会校验字段属于来源资产；只提交非空的 `resultFieldId` 时，服务会根据字段归属推导来源资产，编辑时也可以跨表替换。读取仅记录字段编号的历史来源时，也按有效字段找到当前有效表。显式表编号与字段归属冲突时保留未解析状态。只提交新的 `sourceAssetId` 会改为表级引用，提交与原来相同的表编号则保留原字段。仅将 `resultFieldId` 设为 `null` 会保留表并清空字段。历史指标无法唯一精确匹配时这些 ID 可以为 `null`，不会按名称猜测。`aggregation` 只接受 `SUM`、`COUNT`、`COUNT_DISTINCT`、`AVG`、`MIN`、`MAX`、`NONE` 或 `null`；`semanticState` 与 `status` 分离，取 `candidate`、`certified`、`deprecated`，而 `status` 继续只表示 `enabled` / `disabled`。

#### 指标保存与来源

- 新建、编辑时，编码去除首尾空白后须以英文字母开头，只含英文字母、数字和下划线，最多 64 个字符。新建或改码时保存为大写。修改其他字段并沿用原编码时保留历史拼写，改码成功后原编码可复用。已停用或软删除的记录仍占用编码。重码返回 HTTP 409 和 `INDICATOR_ALREADY_EXISTS`。
- `sources` 按提交顺序保存。每项由 `assetId` 和可空的 `fieldId` 指定。只给字段时，根据该字段的实际归属补全表。表级引用和字段级引用分别保留，重复的同一对编号仅保留第一次。第一项同时回填旧的单来源字段和名称快照。不能把不存在、已删除或归属不符的表和字段当作有效来源保存。列表和详情仍可展示历史快照及不可解析的来源。旧数据中无法无损表示为整数的表或字段编号会令该对引用标为未知，两个编号均返回 `null`，不推断归属或降为表级来源。库内全角数字等无法与整型主键相等的文本也按此规则处理。指标和报表只有首项原始编号对与旧单来源一致时才沿用其快照。其他项只展示自身可核实的名称。重新提交前需要修正或移除该项。
- 编辑时省略来源数组及两个单来源编号会沿用当前来源。提供空数组会清空来源。仅提交旧的单来源编号时按单来源处理。响应里的编号仍为 JSON 整数。表和字段编号是正整数，上限为 `9223372036854775807`。不能无损处理大整数的客户端应保留数字原文，写入时可传十进制字符串。布尔值、分数、超出安全整数范围的浮点数和越界编号返回 HTTP 422。
- 按去重后的来源编号分批校验，不按来源个数逐项查库。更改内容、修改状态和删除均在同一事务内锁定当前指标，再读取旧值。发生并发唯一键冲突时整笔回滚。确认编码已被占用时按重码处理，其他写入键冲突返回 HTTP 409 和 `CONCURRENT_WRITE_CONFLICT`，请刷新后重试。未成功的请求不留下部分来源、变更历史或成功操作日志。

### 4.4 维度目录

`GET /api/indicators/dimensions`

返回配置驱动的维度目录，由真实指标数据自动发现（不依赖前端静态清单）：

```json
{
  "items": [
    { "code": "cus", "label": "客户维度", "count": 61 },
    { "code": "emp", "label": "员工维度", "count": 24 },
    { "code": "org", "label": "机构维度", "count": 2 }
  ]
}
```

- `count` 与 `GET /api/indicators` 使用完全相同的删除标记（`is_deleted = 'N'`）、权限投影与筛选条件，因此各维度 `count` 之和恒等于未筛选的指标总数。
- `label` 解析顺序：参数字典 `INDICATOR_DIMENSION` 分类 → `p_indicator_path_config` 一级路径名称 → 维度码本身（大写展示）。系统不内置任何行业维度中文名，未配置名称时直接展示原始编码。
- 目录标签也按调用者身份隐藏凭据及受限的连接信息。数据中出现的任意新维度码都会自动出现在目录里，并在前端侧边栏与分组视图中生效，无需改代码。
- 写入侧只校验通用格式、长度与必要性（`dimension` 必填，或可从路径首段推导）：维度是用户数据，不是程序枚举，写入不依赖该码是否已存在于 `p_indicator_path_config` 或其他任何清单。
- 目录、侧栏及列表都按去除首尾空白、校验格式并转为小写的维度码计数。未填、全空白和历史格式不合法的记录合并到 `code = ""`，用 `dimensionUnassigned=true` 选择「未标注维度」。省略维度条件时返回全部维度。

### 4.5 状态变更

`PATCH /api/indicators/{indicatorId}/status`

```json
{ "status": "disabled" }
```

## 5. 报表资产模块 `reports`

Base Path: `/api/reports`

### 5.1 核心模型

#### ReportItem

```json
{
  "code": "RPT_SALES_DAILY",
  "name": "零售销售日报",
  "alias": "零售日结报表",
  "type": "经营分析",
  "domain": "交易",
  "freq": "日报",
  "status": "enabled",
  "effectiveDate": "2026-06-01",
  "expireDate": "",
  "purpose": "面向经营分析部门跟踪全渠道零售订单规模、成交率与异常波动。",
  "statObject": "全渠道零售订单",
  "statScope": "线上商城、小程序、门店 POS 及外卖平台渠道",
  "timeCaliber": "订单完成时间 T-1 自然日 00:00 至 23:59",
  "filterCondition": "订单状态=已完成；剔除测试门店与取消订单。",
  "specialRule": "退款订单单独列示，不冲减成交订单数。",
  "ownerDept": "经营分析部",
  "ownerName": "周婷",
  "maintainerName": "吴迪",
  "relatedTables": [
    {
      "assetId": 101,
      "tableName": "dwm_trade_order_detail_di",
      "tableCn": "零售订单明细中间表",
      "domain": "交易",
      "layer": "DWM"
    }
  ],
  "relatedIndicators": [
    {
      "indicatorId": "CUST00001",
      "indicatorName": "个体工商户标识",
      "dimension": "cus",
      "path": "CUS > 客户基础 > 涉农标签"
    }
  ],
  "remark": "异常峰值需与支付网关监控联动复核。",
  "updatedBy": "system",
  "updatedAt": "2026-06-29 10:00:00"
}
```

### 5.2 接口

- `GET /api/reports`
- `GET /api/reports/options`（报表写入字典）
- `GET /api/reports/references/values`（[编辑器引用候选](#编辑器引用候选)）
- `GET /api/reports/{reportCode}`
- `GET /api/reports/{reportCode}/detail`（编码与 `options` 同名时使用）
- `POST /api/reports`
- `PUT /api/reports/{reportCode}`
- `DELETE /api/reports/{reportCode}`

### 5.3 查询参数

`GET /api/reports`

- `summary=true` 直接启用分页，列表项包含 `code`、`name`、`type`、`purpose`、`ownerDept`、`status` 和两类关联的有效数、未知数及状态，沿用完整详情的去重和有效性判断。具体字段为 `relatedTableCount`、`relatedTableUnknownCount`、`relatedTablesStatus`、`relatedIndicatorCount`、`relatedIndicatorUnknownCount`、`relatedIndicatorsStatus`。默认 `summary=false` 保留原有字段。
- `keyword`：模糊匹配 `code`、`name`、`alias`、`ownerName`、`ownerDept`、`domain`、`purpose`
- `type`：按报表类型过滤
- `domain`：按主题域过滤
- `status`：如 `enabled` / `disabled`
- `ownerDept` 按归属部门过滤

报表和指标均按调用者可见的文本检索，隐藏的人员和凭据不参与匹配。关键词含空字符（U+0000）时返回零匹配，避免数据库截断后扩大结果范围。报表类型、主题域、状态、归属部门以及指标状态按可见值精确匹配，区分大小写、重音和尾部空格。不同原值投影为同一个名称时合并侧栏计数。

报表详情、修改和删除先按路径原码定位。历史导入的大小写不同编码可以分别读取和维护。仅当原码不存在（包括没有该原码的软删除记录）时，才兼容去除首尾空白、转为大写的旧链接。已有原码被软删除时返回 404。新增或改码仍统一为大写，原码不变的编辑保留历史拼写。

报表关联指标在读取和保存时都优先使用原始编码，保留历史大小写与首尾空白。仅当原码没有对应记录时，兼容去除首尾空白后转大写的旧引用。已软删除的原码仍显示为未知，不能借此改绑同名大写指标。按实际命中的编码去重、统计并归集来源。

门户中 `/report-assets/new` 与 `/indicator-maintenance/new` 进入新建页。历史报表或指标的编码恰为小写 `new` 时，目录、引用及血缘影响分析生成的详情链接使用 `%6Eew`，解码一次后按原码查询。其余编码仍按普通路径段转义。

门户编辑和删除使用详情返回的实际编码，在 PUT 和 DELETE 上显式传入 `exactCode=true`。此时锁定的有效记录必须与路径编码逐字相同，包括大小写以及首尾空格。若其他窗口已改码，原码已不存在，返回 404，避免误写同名大写记录。省略该参数时保留旧链接的兼容定位规则。编码可以复用，此参数仅校验当前编码，不能检测同一编码被重新分配或同一行的其他字段已被修改。

报表省略分页参数及摘要开关时仍返回完整集合。传入 `page`、`pageSize`、`limit` 或 `summary=true` 时，`total` 是筛选后的精确总数，越界保留页码并返回空数组。`facets` 和 `stats.reportCount` 始终覆盖全部未删除报表。报表与指标的同一次分页请求在同一读快照中获取分组、页内记录及关联信息。另一次请求能看到已提交的更新。

报表和指标的摘要与完整分页共用可见范围、筛选、排序、全局统计和页长上限。查看和编辑时按编码另取完整详情。详情末尾可加 `/detail`，其公开策略、脱敏及 404 行为与原入口相同。原有 `GET /api/reports/options` 仍要求 `report:write`，`GET /api/indicators/dimensions` 仍返回维度目录。写入沿用原路径。客户端遇到错误对象、摘要或格式损坏的详情时须重新加载，避免把缺少的关联保存为空。

升级时先部署服务端，再更新前端。旧客户端仍可请求完整分页。回退时先恢复旧前端，再回退服务端。

### 5.4 写接口约束

- `code` 必填，格式为 `^[A-Z][A-Z0-9_-]{2,63}$`
- `name`、`type`、`status`、`ownerDept`、`ownerName` 必填
- `effectiveDate`、`expireDate` 如传入必须为 `yyyy-mm-dd`
- `expireDate` 不得早于 `effectiveDate`
- 新增时必须提供 `relatedTables` 和 `relatedIndicators` 数组。编辑时省略某一项会沿用原引用，传空数组会清空。新选的表和指标必须存在且未删除。已保存在这份报表中的失效引用可继续保留，返回 `availability: "unknown"`。
- 关联表优先按 `assetId` 验证。只有未提供编号或编号为空时才按 `tableName` 精确匹配。跨 schema 同名时返回 422，需选择稳定编号。布尔值、含小数部分的数值和非整数字符串会返回 422。无效编号不会改按表名匹配。失效引用缺少有效表名时，返回的表名为空字符串。旧快照中无法解析的编号会显示为未知，编辑时须重新选择稳定编号或移除该引用。按引用分批验证和回显，保留原有顺序和完整集合。
- 关联表和来源字段的编号仍以 JSON 整数返回。门户对超出 JavaScript 安全整数范围的编号保留十进制原文，编辑报表时用十进制字符串提交这类 `assetId`。其他客户端也需用无损方式读取和回传。门户也兼容不提供 JSON 原始数字的浏览器。其他入口只拿到已丢失精度的数字时，不会用它跳转到相邻表或字段。
- 新增或改码时，已有编码（包括软删除报表）返回 409（`REPORT_ALREADY_EXISTS`）。保留自己的编码可正常编辑。更新、删除按当前有效编码定位。该编码已无有效报表时返回 404。改码后其他报表可使用原编码。并发争用内部编号时可能返回 409（`CONCURRENT_WRITE_CONFLICT`），请重新读取目标并核对内容后提交。
- 写操作需要 `report:write`。

## 6. 词根管理模块 `roots`

Base Path: `/api/roots`

### 6.1 核心模型

#### RootItem

```json
{
  "abbr": "trans",
  "en": "transaction",
  "cn": "交易流水",
  "cat": "业务对象",
  "desc": "支付、清结算、账务场景通用词根"
}
```

- `abbr` 必填，格式为 `^[a-z0-9]+$`；下划线仅作为多个词根的连接符，不允许出现在单个词根缩写中

### 6.2 接口

- `GET /api/roots`
- `GET /api/roots/_page`
- `GET /api/roots/_abbreviations`
- `GET /api/roots/_lookup`
- `GET /api/roots/categories`
- `GET /api/roots/{abbr}`
- `POST /api/roots`
- `PUT /api/roots/{abbr}`
- `DELETE /api/roots/{abbr}`
- `POST /api/roots/import`

### 6.3 查询参数

`GET /api/roots`

- `keyword`：模糊匹配 `abbr`、`en`、`cn`、`desc`
- `cat`：按分类过滤

`GET /api/roots/_page` 接受相同筛选和 `page`、`pageSize`。返回 `items`、`page`、`pageSize`、筛选后的 `total` 和全部有效词根数 `stats.total`。未筛选时复用同一次精确计数，页码超出范围时回到末页。

`GET /api/roots/_lookup?abbr=acct&abbr=amt` 只查询给定缩写。每次传 1 至 100 个 `abbr`，每个为 1 至 64 位小写字母或数字。先校验数量再去重，非法请求返回 422。响应的 `items` 按缩写排序，每个有效匹配只出现一次。未匹配和已删除的词根省略，全部未命中时返回空数组。沿用词根目录访问策略和字段投影。兼容入口 `GET /api/roots` 和 `GET /api/roots/_abbreviations` 仍返回完整匹配集合和完整有效缩写列表。

新增或改缩写时，已使用的缩写返回 HTTP 409（`ROOT_ALREADY_EXISTS`）。唯一约束覆盖软删除的词根。编辑时可保留自己的缩写，修改或删除不存在的有效词根返回 404。并发争用内部编号或导入目标在加锁前被更名或删除时可能返回 409（`CONCURRENT_WRITE_CONFLICT`）。请刷新后核对目标再提交，避免直接重放导入。

### 6.4 批量导入

`POST /api/roots/import`

```json
{
  "items": [
    { "abbr": "acct", "en": "account", "cn": "账户", "cat": "业务对象", "desc": "账户主体词根" }
  ]
}
```

需要 `root:write` 权限。默认响应中的 `data` 包含 `inserted`、`updated` 及导入后的完整有效词根列表 `items`。门户传入 `?summary=true` 只请求新增和更新计数，跳过响应阶段的整表回读。服务按本批缩写查找目标，按主键锁定已有记录，逐批绑定写入。同一个已有缩写可按输入顺序多次更新，每条保留独立的变更记录。批内重复创建同一新缩写返回 409。数据库排序规则判等而原文不同的历史缩写不会被导入覆盖，冲突提示也不会返回未提交的旧拼写。业务行、变更记录和成功审计在同一事务内提交，任一失败整批回滚。

```json
{ "message": "词根导入成功", "data": { "inserted": 1, "updated": 0 } }
```

先部署后端再更新门户。旧客户端可继续使用原有接口。回退摘要接口时先恢复旧前端。批量写入优化可单独回退后端，无需改库，旧版本对并发冲突及复用已删除缩写可能返回 500。

## 7. 上游卸数模块 `upstreams`

Base Path: `/api/upstreams`

### 7.1 核心模型

#### UpstreamSystem（公开目录响应）

```json
{
  "id": "up_member",
  "abbr": "MEMBER",
  "name": "会员中心",
  "dbType": "Oracle",
  "unloadTimes": ["00:30", "06:00", "12:00", "18:00"],
  "unloadInterval": null,
  "status": "enabled",
  "owner": "陈默",
  "dept": "会员运营部",
  "desc": "会员档案数据按固定时点卸数至 ODS"
}
```

公开目录遵循 `PUBLIC_CATALOG_PROFILE`：`internal` 可返回安全的 `host`、`db`、`schema` 与人员展示字段，`strict` 删除这些字段，凭据始终隐藏。受 `upstream:read` 保护的 `GET /api/upstreams/systems/{systemId}/admin-detail` 用于维护详情；分页不改变这些投影或权限。

### 7.2 新增 / 编辑字段契约

`POST /api/upstreams/systems` 与 `PUT /api/upstreams/systems/{systemId}` 使用同一请求体字段。`dbType` 与 `dept` 都来自共享码值目录：请求提交 `value`，界面显示 `name`，`code` 仅作为稳定的程序标识。

当前 Community 前端目录的 `dbType` 值为 `PostgreSQL`、`MySQL`、`Oracle`、`SQL Server`、`MongoDB`、`Kafka`、`Object Storage`、`其他`；`dept` 值为 `商品运营部`、`会员运营部`、`交易运营部`、`门店运营部`、`供应链部`、`市场营销部`、`履约运营部`、`客户服务部`。后端从 `UPSTREAM_DB_TYPE` / `UPSTREAM_DEPT` 读取同一目录，并对 `code`、`name`、`value` 做不区分大小写的兼容归一化。旧安装中已经存在的 `DB2` 或旧部门条目不被迁移删除，作为历史值继续保留。

```json
{
  "id": "up_inventory",
  "abbr": "IMS",
  "name": "库存中心",
  "dbType": "PostgreSQL",
  "host": "inventory.demo.invalid",
  "db": "INVENTORY",
  "schema": "PUBLIC",
  "unloadTimes": ["02:00"],
  "status": "enabled",
  "owner": "演示数据维护组",
  "dept": "供应链部",
  "desc": "库存数据按固定时点卸数至 ODS"
}
```

新增时不在目录中的新值会返回字段级 `422`；编辑历史记录时，已有历史值允许原样保存，详情和编辑页会保留并提示该值未在码值中维护，不执行破坏性数据迁移。成功响应使用同一 `data` 字段返回规范化后的系统对象。

#### 卸数计划读写

分页和全量列表、公开详情、维护详情及写入响应中的系统对象共用以下表示。计划属于业务元数据，读取沿用目录投影。新增、编辑和启停沿用 `upstream:write`。维护详情仍需 `upstream:read`。

| 计划 | `unloadTimes` | `unloadInterval` |
| --- | --- | --- |
| 固定时点 | `["00:15", "00:30", "00:45"]` | `null` |
| 全天或自定义首个时点 | `[]` | `{"minutes":5,"startTime":"00:03","endTime":null}` |
| 指定时段 | `[]` | `{"minutes":10,"startTime":"08:00","endTime":"22:00"}` |

- 固定计划写入至少一个 `HH:mm` 时点，自动排序去重。历史空计划可读取为 `[]` 和 `null`，编辑保存时须配置有效计划。旧版仅传 `unloadTimes` 的新增和固定计划更新仍受支持，间距不会改变其含义。
- 间隔计划必须给出 `minutes` 和 `startTime`。分钟为 JSON 正整数，上限为 JavaScript 安全整数 `9007199254740991`。时间为 24 小时制 `00:00` 至 `23:59`，`endTime` 省略或为 `null` 时截止于次日零点，否则必须晚于同日的 `startTime`。不得附加未知规则字段。`unloadTimes` 必须省略或传 `[]`。
- 每日从起点（含）按间隔累加，截止时刻（不含）前的时点才有效。以日内分钟计算，次数等于时段长度除以间隔后向上取整。浏览器使用本地时区，服务端按相同钟面时间校验和计数，不换算 UTC。当前分钟已到点，下一次严格晚于当前分钟。启停不改规则。没有执行结果、到仓状态或触发调度的含义。
- 从间隔切回固定必须在 PUT 中**显式传 `"unloadInterval": null`** 和非空固定数组。已有间隔时，旧 PUT 省略 `unloadInterval`、并省略 `unloadTimes` 或传 `[]`，原规则保留。若同时传非空数组，服务端拒绝覆盖。客户端序列化时应区分缺省和显式清空。
- 计划冲突、非法时间、无效间隔或空计划返回 HTTP 422。业务校验错误码为 `UPSTREAM_VALIDATION_FAILED`，按 `details[].field` 定位，例如 `unloadTimes[0]`、`unloadInterval.minutes`、`unloadInterval.startTime` 或 `unloadInterval.endTime`。请求体类型错误由接口层校验。

### 7.3 接口

- `GET /api/upstreams/systems`
- `GET /api/upstreams/systems/{systemId}`
- `POST /api/upstreams/systems`
- `PUT /api/upstreams/systems/{systemId}`
- `PATCH /api/upstreams/systems/{systemId}/status`
- `DELETE /api/upstreams/systems/{systemId}`

### 7.4 查询参数

`GET /api/upstreams/systems`

- `keyword`：按 `PUBLIC_CATALOG_PROFILE` 过滤后模糊匹配。`internal` 匹配 `id`、`abbr`、`name`、负责人、部门、说明、固定时点或间隔规则里的分钟数和起止时刻，以及 host、db、schema 等连接定位元数据；`strict` 排除连接定位元数据与人员身份字段，因此这些字段不会命中。可搜索字段始终是可展示字段的子集。间隔不会展开成每日时点参与匹配。门户统一搜索仍按系统元数据检索。
- `status`：如 `enabled` / `disabled`
- `dbType`：如 `Oracle`、`MySQL`、`PostgreSQL`，兼容目录 code 与展示 value。
- `page`、`pageSize` / 旧 `limit`：只有显式传入任一分页参数才启用数据库分页；缺省页码为 1、页大小为 20，使用现有配置上限。`pageSize` 存在时优先于 `limit`；非法输入按既有规范归一化，非正整数钳制为 1。
- `sortKey`：分页时支持 `abbr`（默认）、`id`、`name`、`dbType`、`status`；`sortDirection` 为 `asc`（默认）/ `desc`，随后以唯一系统标识和主键确定同值次序。

**显式分页响应：** `items,total,page,pageSize,facets,options,stats`。所有筛选先在数据库执行，COUNT 与取页使用同一筛选规则；越界页返回空 `items` 并保留实际 `total`。分页搜索将 `%` / `_` 等当作字面字符，与页面原有包含匹配一致。

- `facets.status/dbType/dept` 是未软删系统的**全局**计数，不随当前页或当前筛选缩小；字典有无两种情况下都与行的展示值保持一致。
- `options.dbTypes/depts` 是全局完整候选，`stats.systemCount` 为全局系统数。每次分页读取一批数据库类型与部门字典，筛选、行和分面共用该批数据。类型字典缺失时保留历史筛选别名。已配置但没有启用项的字典不补默认值。
- 上下游清单都按部门和其他维度分别聚合。无筛选时复用全局总数，精确筛选在聚合时同步计数。关键词检索在匹配系统上使用窗口计数，越界且无行可取时单独核对总数。MySQL 8 分组保留大小写、重音和尾部空格有别的原始标签，展示时按原规则归并字典别名。筛选条件沿用列的排序规则，可能同时匹配多个展示值。
- **兼容性：** 不传分页参数仍返回原 `{items}` 全量响应，保持原关键词通配符行为，不能把分页页内数据用于完整选项消费者。单系统详情仍按唯一标识直接查询。

### 7.5 状态变更

`PATCH /api/upstreams/systems/{systemId}/status`

```json
{ "status": "disabled" }
```

## 8. 下游推送模块 `push`

Base Path: `/api/push`

### 8.1 核心模型

#### PushSystem（公开目录响应）

```json
{
  "id": "member_push",
  "name": "会员运营工作台",
  "abbr": "DEMO_CDP",
  "protocol": "SFTP",
  "dept": "会员运营部",
  "desc": "会员运营下游推送",
  "status": "enabled",
  "jobs": []
}
```

`host`、`port`、`account`、`auth` 等连接维护配置只在受 `push:read` 保护的 `admin-detail` 中使用。公开响应的安全联系人展示字段遵循公共目录投影（`strict` 隐藏）；分页不扩大公开字段集合。

#### PushJob（公开目录响应）

```json
{
  "id": "job_member_profile",
  "cn": "会员档案推送",
  "sourceFileName": "member_profile_source_${yyyyMMdd}.csv",
  "targetFileName": "member_profile_${yyyyMMdd}.csv",
  "freqType": "T+1",
  "enabled": true,
  "desc": "会员档案推送作业"
}
```

来源/目标路径、分隔符、编码和行数等维护配置只由受保护详情返回。无分页旧接口与单系统公共详情继续提供原有作业及安全字段元数据；显式分页系统列表不加载整批作业/字段对象，详情不依赖列表当前页。

> **推送频率（`freqType` + `freq`）**：`freqType` 为类型，`freq` 为对应参数（落库分别对应 `freq_type` / `freq_desc`）。
>
> - `T+1` / `T+0`：日批，`freq` 为空（出数时间取决于上游，不维护时点）。
> - `准实时`：`freq` 为间隔分钟，取 `"5"` / `"30"` / `"60"`。
> - `每周`：`freq` 为星期,`"1"`（周一）… `"7"`（周日）。
> - `每月`：`freq` 为 `"1"`–`"28"`（每月某日）或 `"LAST"`（月末，按当月实际天数解析）。

### 8.2 接口

- `GET /api/push/systems`
- `GET /api/push/system-id?systemId={systemId}`
- `GET /api/push/systems/{systemId}`
- `POST /api/push/systems`
- `PUT /api/push/systems/{systemId}`
- `DELETE /api/push/systems/{systemId}`
- `POST /api/push/systems/{systemId}/jobs`
- `PUT /api/push/systems/{systemId}/jobs/{jobId}`
- `DELETE /api/push/systems/{systemId}/jobs/{jobId}`

### 8.3 查询参数

`GET /api/push/systems`

- `keyword`：匹配系统标识、名称、缩写、部门、说明，或作业标识、名称、来源/目标文件名、说明；作业匹配采用 EXISTS，不因多个作业命中放大系统 COUNT。分页搜索按字面包含匹配，无分页旧通配符行为不变。
- `status`：如 `enabled` / `disabled`
- `protocol`：如 `SFTP` / `FTP` / `HTTP`
- `dept`：按归属部门过滤
- `importanceLevel`：`important` / `normal`，在数据库筛选后 COUNT/取页。
- `page`、`pageSize` / 旧 `limit`：与上游模块相同的显式分页、默认值、上限、归一化和优先级。
- `sortKey`：分页支持 `importanceLevel`（默认重要优先）、`id`、`name`、`protocol`、`dept`；`sortDirection` 为 `asc`（默认）/ `desc`，同值以 `system_code,system_id` 稳定排序。

**显式分页响应：** `items,total,page,pageSize,facets,options,stats`。`items` 中每个系统包含真实未软删作业数 `jobCount`，`jobs` 为空数组（不是零作业），页面必须使用 `jobCount`；不加载完整 jobs/fields。COUNT 与取页的筛选集合相同，越界保留 `total` 并返回空页。

- `facets.status/protocol/dept/importanceLevel` 是全局未软删系统计数，不从当前页推导。
- 默认保持 `options.systemIds/protocols/depts/freqTypes` 完整。门户显式传 `includeSystemIds=false`，此时跳过编号目录查询并返回 `options.systemIds=[]`。协议、部门和频率仍为全局候选。频率按未软删系统的未软删作业聚合。
- 系统先按上述顺序取页，再计算本页每个系统的有效作业数，外层沿用相同排序。
- `stats.systemCount/jobCount` 为全局系统/作业数，不以可能陈旧的存储计数或当前页作业推算。
- 不传分页参数仍返回原全量 `{items}`，包含原有嵌套 jobs/fields；单系统公共详情直接按唯一 code 查询并加载该系统的完整公共作业/字段，管理员详情及所有写权限不变。
- 匿名列表不包含下游服务器地址、端口、账号、认证方式或内部路径，其他业务字段仍按公共目录投影。无需 Schema、Seed 或 Migration 变更。

### 8.4 下游系统编号查重

`GET /api/push/system-id?systemId=PUSH_42&excludeId=PUSH_17` 需要 `push:write`。必填的 `systemId` 使用与保存相同的字母、数字和下划线规则。修改时可传原编号 `excludeId`。只探测未软删系统，返回 `{"exists":true}` 或 `{"exists":false}`，不返回系统详情。

新建或变更编号时，编辑器在保存前查重。检查失败时保留草稿，重新保存会重试。用户改动草稿或退出编辑会使尚未完成的检查失效。写接口仍独立执行权限、唯一性与归属校验。先发布后端再更新前端，回退按相反顺序。无需迁移。

### 8.5 下游作业分页与按需详情

直达详情或编辑时，侧栏使用 `GET /api/push/systems?view=navigation`。只返回全局 `facets.status/protocol/importanceLevel` 和 `stats.systemCount`，不读取系统列表、部门、作业或字段。此视图不接受列表筛选，进入已加载系统的详情可直接沿用列表中的全局分面。

`GET /api/push/systems/{systemId}` 可显式选择下列视图。响应的 `data` 含系统信息、全系统未软删作业数 `jobCount` 和 `jobs`。不传 `view` 保留原完整响应。公共视图沿用访问者可见范围。显式视图和下述 `metadata` 写入精确校验系统编号的大小写。每次分页或单作业查询均一次读取系统、计数和相应数据，避免并发删除重建时混入其他系统的字段。

- 作业列表使用 `view=jobs&page=1&pageSize=20`。分页参数按系统列表规则归一化。按创建时间倒序、作业编号升序，返回 `page,pageSize,total` 和本页作业摘要。可选 `keyword` 在可见的作业名称、来源和目标文件名中按字面包含匹配。筛选后精确总数为 `total`，越界仍返回总数。系统内搜索框初始沿用全局关键词，按回车或点击搜索只查询当前系统。清除后返回该系统全部有效作业的第一页。摘要的 `desc` 为空串、`fields` 为空数组，不能据此判断字段数。
- 系统信息和作业新建页使用 `view=summary`，不加载作业，`jobs=[]`。作业查看与编辑使用 `view=job&jobId=JOB_42`，只返回这个系统下对应作业和它的所有字段，作业缺失或已删除返回 404。缺少必填作业编号或视图不受支持返回 422。
- `GET /api/push/systems/{systemId}/admin-detail` 需要 `push:read`，支持 `summary` 和 `job` 两种视图，也保留无参数完整管理详情。管理员不用再并行读取公共详情。
- 修改系统基本信息使用 `PUT /api/push/systems/{systemId}/metadata`，需要 `push:write`。沿用系统校验和审计，仅提交系统属性，禁止携带 `jobs`。返回系统信息，不回读作业和字段。不会覆盖其他人同时编辑的作业。旧系统 PUT 仍按原契约整批替换作业与字段。批量写入共用事务，任意一批失败整体回滚。
- 先按[下游审计容量](../backend/schema/README.md#下游审计容量)完成升级与核验，再依次更新后端、前端。回退先还原前端，确认没有新客户端依赖上述视图和写接口后再还原后端，保留已扩宽的审计列。

## 9. 系统管理模块 `system`

Base Path: `/api/system`

包含后台用户管理与参数字典管理两组接口。写操作均需管理员登录态（`require_admin`）。

### 9.1 核心模型

#### SystemUser

```json
{
  "username": "linxiao",
  "name": "林晓",
  "role": "admin",
  "status": "enabled",
  "createdAt": "2026-06-01"
}
```

`status` 取值：`enabled` / `disabled`。

#### ParamDict

```json
{
  "id": "PUSH_PROTOCOL_SFTP",
  "categoryCode": "PUSH_PROTOCOL",
  "code": "SFTP",
  "name": "SFTP",
  "value": "SFTP",
  "status": "enabled",
  "order": 10
}
```

### 9.2 用户接口

- `GET /api/system/users`
- `GET /api/system/users/page`（用户管理列表，支持 `keyword`、`page`、`pageSize`）
- `POST /api/system/users`
- `PUT /api/system/users/{username}`
- `PATCH /api/system/users/{username}/role`
- `PATCH /api/system/users/{username}/status`
- `POST /api/system/users/{username}/reset-password`
- `DELETE /api/system/users/{username}`

`PATCH /api/system/users/{username}/status`

```json
{ "status": "disabled" }
```

修改用户资料、角色或状态时按账号查询变更前记录，修改后按同一记录编号和新用户名回读，供响应与审计共用。重置密码只读取编号和用户名。账号必须与存储的用户名精确一致，即使数据库的默认排序规则忽略大小写。仅大小写或重音近似的账号按不存在处理。重名判断仍遵循数据库唯一约束，保留末位管理员保护。用户编号沿用现有 BIGINT 列和 SQLite 的 INTEGER 主键，无需改表。

#### 账号角色候选

用户列表不读取角色和权限。具备 `system:role:read` 的编辑者打开用户表单后，请求 `GET /api/system/roles/options?page=1&pageSize=20&keyword=ops&roleCode=maintainer`。仅有用户读写权限不能访问这个接口，表单保留内置角色和原账号的角色编码。提交仍由服务端检查用户写权限和可指派的角色。

- `items` 仅含启用且可用规范编码指派的角色。编码去除首尾空白、转小写后须符合角色编码规则，且能按当前数据库的主键比较规则查回该角色。筛选在计数和分页之前完成。每项只返回 `roleCode`、`name` 和 `enabled`。按内置标记降序、角色编码升序排列。可选 `keyword` 在编码、名称中做不区分大小写的字面子串匹配，保留空格，`%` 和 `_` 无通配含义。
- `total` 是筛选后的准确总数。`page`、`pageSize` 使用系统通用分页规则，越界返回空列表。
- 可选 `roleCode` 用于回显已有选择。`selected` 独立于过滤、启用状态和当前页，未传或找不到时为 `null`。停用角色只可回显，不加入可选列表。回显优先匹配规范编码。旧库角色编码若含大写或首尾空白，仅在去空白、转小写后唯一匹配时回显，歧义返回 `null`。选项没有成员数、描述或权限集合。
- 角色管理继续使用 `GET /api/system/roles/page` 和 `GET /api/system/permissions?assignableOnly=true`。完整的 `GET /api/system/roles`、`GET /api/system/users` 仍保留原响应和权限。先升级后端再切换门户，回退时先恢复旧门户。

### 9.3 参数字典接口

- `GET /api/system/param-dicts/categories`
- `PATCH /api/system/param-dicts/categories/{categoryCode}/status`
- `GET /api/system/param-dicts`（支持 `categoryCode` 过滤）
- `GET /api/system/param-dicts/page`（支持 `categoryCode`、`keyword`、`page`、`pageSize`）
- `POST /api/system/param-dicts`
- `PUT /api/system/param-dicts/{dictId}`
- `PATCH /api/system/param-dicts/{dictId}/status`
- `DELETE /api/system/param-dicts/{dictId}`

三个 GET 由 `system:param:read` 保护。常规页面使用 `portalOnly=true` 获取门户分类和条目，分类附 `usage`、`configured`、`readOnlyReason`。省略该参数继续使用原授权历史读视图。专属配置通过各自接口读取。

写入口由 `system:param:write` 保护，并验证记录源分类及目标分类。手工码表明细写入还须满足其表头的独占归属。拒绝越界或历史冲突使用 `422` 及现有验证错误信封。首次创建缺失门户分类的条目时与分类一起提交。见[消费者与读写边界](./parameter-dictionary.md)。

条目 `id` 使用十进制字符串，客户端在回显和构造路径时应保留原值。无效或不存在的条目编号返回 404。同分类内新增或改码与其他条目重复时返回 409（`PARAM_DICT_ALREADY_EXISTS`），包括停用条目。编辑可保留原编码。迁组按目标分类校验，删除成功后可复用该编码。

参数、站点品牌、首页推荐分组共享分类与条目主键。首次写入争用内部编号、同时初始化同一分类、保存期间品牌配置已被其他请求改写时，未提交的一方可收到 409（`CONCURRENT_WRITE_CONFLICT`）。请重新读取并核对目标，再决定是否提交。审计失败、普通连接错误和提交失败沿用原错误处理。

### 9.4 菜单管理接口

- `GET /api/system/menus`（匿名只返回启用的非管理业务菜单；管理员登录后返回完整菜单管理数据）
- `POST /api/system/menus`
- `PUT /api/system/menus/{menuId}`
- `PATCH /api/system/menus/{menuId}/status`
- `PATCH /api/system/menus/{menuId}/move`
- `DELETE /api/system/menus/{menuId}`

`PATCH /api/system/menus/{menuId}/move`

```json
{ "direction": "up" }
```

菜单对象字段：`id`、`code`、`name`、`icon`、`path`、`order`、`adminOnly`、`status`（`enabled`/`disabled`）、`desc`。按角色分配菜单权限为后续预留能力。

### 9.5 数据结构

- 用户：`p_admin_user`
- 菜单：`p_menu`
- 参数字典：`p_code_category`、`p_code_item`

## 10. 操作日志模块 `operation-logs`

Base Path: `/api/operation-logs`

操作日志只读，不属于 Public Catalog。拥有 `operation_log:all:read` 的角色（默认仅 `admin`）可查看全站用户和系统的操作日志。仅拥有 `operation_log:read` 的角色（如默认 `maintainer`）只能查看本人操作。列表、总数和详情按相同的账号标识精确匹配，其他用户的详情返回 `404`。

已有会话通过权限校验后也按当前登记的用户名写入业务审计。不同拼写的历史记录分别保留。

### 10.1 核心模型

#### OperationLog

以下为常用字段示例。日志编号是整数，详情路径使用对应的十进制编号。门户读取列表和详情时，对超出 JavaScript 安全整数范围的编号保留原始十进制文本，避免误选相邻记录。编号无法解析、超出有符号 64 位整数范围或记录不存在时返回 `404`。

```json
{
  "id": 123,
  "moduleName": "system",
  "operationType": "编辑",
  "resultStatus": "success",
  "userId": "example",
  "operationDesc": "更新用户状态",
  "createdAt": "2026-06-18 10:21:33"
}
```

### 10.2 接口

- `GET /api/operation-logs`
- `GET /api/operation-logs/{logId}`

### 10.3 查询参数

`GET /api/operation-logs`

- `keyword` 在用户名、模块、操作对象和操作描述中匹配子串。百分号与下划线按字面匹配。
- `module`、`operationType` 按原值过滤，`result` 支持 `success`、`failure`。
- `startTime`、`endTime` 均包含边界，按日志的本地日期时间比较。支持 `YYYY-MM-DD`、`YYYY-MM-DD HH:MM` 和带秒的格式，日期与时间可用 `T` 分隔，秒后可带 1 至 6 位小数。缺省时分秒按零补齐，不接受时区后缀。日期或格式无效时返回 `422`。门户按分钟筛选，结束分钟传到 `:59.999999`。
- `page` 从 1 开始，`pageSize` 受服务端配置上限约束。
- `summary=true` 只返回列表所需的 `id`、`userName`、`deptName`、`moduleName`、`operationType`、`operationObject`、`operationDesc`、`resultStatus`、`ipAddress`、`costTimeMs`、`createdAt`。省略或传 `false` 时仍返回完整日志。门户点开详情时才按编号读取完整记录，服务端重新检查读取权限。

### 10.4 分页返回

列表按 `createdAt` 降序，同一时间按 `id` 降序。同一条查询在可见范围内统计并选取当前页编号，只读取该页需要的字段。越界时返回空列表，`total` 仍为符合条件的准确条数。不同请求之间新写入的日志可能改变页内记录。

```json
{
  "items": [],
  "total": 0
}
```

## 11. 通用码值（历史/WAIT_DB）

`/api/common-codes/*` 是早期 Flask 的 Legacy Contract。FastAPI Native 迁移记录将 Common Code 保留为 `WAIT_DB`，当前没有注册 router，也不出现在 OpenAPI；前端运行时不得调用这些路径。

当前替代关系如下：

- 系统参数字典的管理契约是 `/api/system/param-dicts*`，由系统管理权限保护，数据表为 `p_code_category` / `p_code_item`。
- 报表类型是 `p_report_asset.report_type` 的领域值；报表页面从当前 `/api/reports` 列表建立 facet/编辑选项。
- Remote 编辑器通过 `GET /api/upstreams/options`（`upstream:write`）和 `GET /api/push/options`（`push:write`）分别读取上游和推送的[参数字典选项](./parameter-dictionary.md)。Mock 编辑器使用本地演示选项。
- `enabled` / `disabled` 的公共展示使用共享二态状态契约“启用 / 禁用”。

Common Code service 仍可作为后端领域校验的内部数据访问实现，但这不代表恢复了一个公共 HTTP endpoint，也不构成第二套前端 API 契约。

## 12. 认证模块 `auth`

Base Path: `/api/auth`

### 12.1 核心模型

每个账号绑定一个角色，支持内置角色与管理员配置的角色。登录与会话探测返回有效的 `permissions[]`；具体操作按服务器的[授权策略](rbac/README.md)判断。游客是无登录身份的访问者。

#### AuthUser

登录成功后，返回的 `user` 和会话使用账号登记的用户名。若数据库允许以不同大小写登录，仍以登记的拼写为准。

升级前已经签发的会话可在原授权范围内以相同的 `Idempotency-Key` 重试手工登记和来源治理请求。仅重试时核对该会话原拼写对应的回执。若旧库只保存了前 64 个字符，仍须用完整的原登录拼写匹配请求键，并核实回执中的操作人和请求内容。新请求按登记用户名保存，其他账号的历史和证据仍不可见。

```json
{ "role": "admin", "user": "linxiao", "name": "林晓" }
```

### 12.2 接口

- `POST /api/auth/login`
- `GET /api/auth/me`
- `POST /api/auth/logout`
- `POST /api/auth/change-password`

### 12.3 登录请求

`POST /api/auth/login`

```json
{ "username": "linxiao", "password": "******", "remember": true }
```

成功返回：

```json
{ "data": { "role": "admin", "user": "linxiao", "name": "林晓" } }
```

### 登录失败与认证数据源错误

- 用户名或密码错误、账号不存在或账号被禁用：`401`，错误码为
  `INVALID_CREDENTIALS`；这些情况对外保持相同提示，不暴露账号是否存在。
- 数据库配置异常：`503`，错误码为 `AUTH_CONFIGURATION_ERROR`。
- 认证数据源连接不可用：`503`，错误码为 `AUTH_DATA_SOURCE_ERROR`。
- 认证查询失败：`503`，错误码为 `AUTH_DATA_SOURCE_QUERY_ERROR`。
- 登录成功后的最后登录时间写入失败：`503`，错误码为
  `AUTH_DATA_SOURCE_EXECUTION_ERROR`。

这些响应只返回业务级安全提示，不包含密码、SQL、DSN、完整连接串或 traceback。
在显式的非生产 `APP_DEBUG=true` 场景，错误 `details` 仅增加受控的故障分类、
异常类型名和排查提示；生产环境不会返回这些诊断字段。服务端会记录分类、操作阶段
和脱敏后的原因，便于定位配置、连接、查询或写入问题。

### 自助修改密码

`POST /api/auth/change-password` 要求有效登录和 `application/json` 请求。请求体仅包含 `currentPassword` 和 `newPassword`，均为字符串。按原样验证当前密码。新密码为 8 到 128 个 Unicode 字符，不能全为空白，也不能与当前密码相同。确认密码只在界面核对。公共演示部署 `public_demo` 禁用此操作。

成功返回 200 和 `message`，清除当前会话 Cookie。服务在同一事务更新密码散列、会话版本、最近一次改密提醒和审计。该账号所有设备均需重新登录。字段错误和重复密码返回 400，旧密码不符或公共演示限制返回 403，并发变更返回 409，请求过频返回 429 和 `Retry-After`。登录及改密共用失败次数保护。不要把请求体写入日志。

### 个人工作空间接口

以下接口均要求当前启用账号的已签名会话。服务端从会话确定账号，客户端不能指定目标用户。门户随这些请求和改密请求发送可选的 `X-DAP-Account`，值为经 `encodeURIComponent` 编码的当前用户名。该值只用于识别标签页间的账号切换。不符、未登录或会话已失效时返回 401。成功响应禁止缓存。

| 接口 | 参数和结果 |
| --- | --- |
| `GET /api/account/library` | 返回 `recent` 和 `saved` 数组，各按最新操作在前排列。每项包含 `kind`、`code`、`title`，数据仓库表额外包含十进制字符串 `assetId` |
| `POST /api/account/library/visit` | 请求体为 `kind` 和字符串 `key`。同一资产去重置顶，每个账号保留 30 项 |
| `POST /api/account/library/favorite` | 在上述请求体增加布尔值 `saved`，明确收藏或取消收藏 |
| `DELETE /api/account/library/recent` | 清空本账号最近访问，保留收藏。三个变更操作均返回最新的个人工作空间列表 |
| `GET /api/account/notifications` | 查询参数 `page` 默认 1，`pageSize` 默认 20、最大 100，`unreadOnly` 默认 false。返回 `items`、`total`、`unread`、`page`、`pageSize` |
| `POST /api/account/notifications/read` | 请求体为 `{"id":"password","version":3}` 形式的单条标识和版本，或 `{"all":true}`。返回最新 `unread`。版本不符返回 409，需刷新后核对 |

`kind` 取 `dwm`、`indicator`、`report` 或 `apiAsset`。表的 `key` 是正整数 ID 的十进制字符串，其他类型使用当前指标编号、报表编码或 API 编码。后端按原目录授权和菜单可见性重新解析，并保存内部主键。客户端不提交标题。资产不存在、不可见或无法唯一定位时返回 404。

通知项包含 `id`、`version`、`kind`、`title`、`updatedAt` 和 `read`。最近一次自助改密提醒的 `kind` 为 `password`，固定排在前面。随后是当前分配给本账号且仍可见的治理任务，按更新时间倒序。每个任务展示最新状态，`kind` 为 `todo`，额外返回 `status` 和 `dueDate`，可用 `id` 进入原详情。任务版本变化后重新未读。标为已读不修改任务状态。查看与标记均遵守[个人工作空间权限](rbac/README.md#个人工作空间)。

## API 资产模块 `api-assets`

Base Path: `/api/api-assets`

API 记录以 `code` 标识，包含 `name`、`method`、`path`、`version`、`type`、`status`（`enabled` / `disabled`）、业务系统 `systemId`、`ownerDept`、`ownerName`、`maintainerName`、`description`、`remark`、`params`、`responseFields`、`relations` 等字段。

- `GET /api/api-assets` 返回完整集合。支持 `keyword`、`status`、`method`、`downstreamSystemId` 和前述有权限要求的 `readiness=incomplete`。系统筛选按业务系统主数据 ID 匹配，历史引用的系统即使已停用或软删除，仍可据其 ID 查到未删除的 API。
- `GET /api/api-assets/page` 支持相同筛选和 `page`、`pageSize`，按 API 编码排序，越界返回最后一页，空结果返回第 1 页。默认包含本页完整明细。列表、卡片与分组用 `view=summary`，省略明细读取，描述、备注为空字符串，参数、返回字段与关联为空数组。仍按完整检索条件返回精确 `total`。指定 `includeSystemFacets=false` 可省去全部系统分组，`facets.downstreamSystemId` 返回空对象。
- 直达详情或编辑页时，侧栏用 `GET /api/api-assets/page?view=navigation` 只读全局 `facets.status`、`facets.method` 和 `stats.total`，`total` 为全局数，`items` 与系统分组为空。导航不应用列表筛选，权限检查仍生效。
- `GET /api/api-assets/systems` 和 `GET /api/api-assets/downstream-systems` 均读取业务系统主数据。无参或仅有 `keyword` 时保留完整 `items`。指定 `page`、`pageSize`、`selectedId` 或 `usedOnly=true` 时，按名称、ID 排序，返回 `items`、`total`、`page`、`pageSize` 和 `selected`。越界页为空，页码不变。按可见名称、简称进行不区分大小写的字面子串匹配，保留输入的空格。已选项独立于关键字和当前页，缺失或软删除时为 `null`。
- 侧栏通过 `usedOnly=true` 分页查看有未删除 API 的系统，每项的 `count` 为全局关联数，已选项使用同一范围。编辑页按名称或简称检索、翻页，已停用系统可以回显，保存需选择已启用的系统。
- `GET /api/api-assets/{apiCode}` 默认返回完整记录。只读详情用 `view=reader` 保留元数据和关联，将参数与返回字段置为空数组。编辑使用 `view=editor` 获取完整明细，导出沿用默认完整接口。不能将摘要或只读对象用于替换写入。
- 分页系统候选、`summary`、`reader` 与 `editor` 视图中，业务系统 ID 超出 JavaScript 安全整数范围时使用十进制字符串，编辑应原样回传。默认完整接口的数值类型不变。
- 各视图沿用原目录访问策略和字段投影。配套发布时先升级后端，再升级门户。回退时先恢复使用完整接口的门户，再恢复后端，无需更改数据库。
- `POST /api/api-assets`
- `PUT /api/api-assets/{apiCode}`
- `PATCH /api/api-assets/{apiCode}/status`，请求体示例为 `{ "status": "disabled" }`
- `DELETE /api/api-assets/{apiCode}`
- `PUT /api/api-assets/{apiCode}/params`，请求体：`{ "items": [] }`
- `PUT /api/api-assets/{apiCode}/response-fields`，请求体：`{ "items": [] }`
- `PUT /api/api-assets/{apiCode}/relations`，请求体：`{ "items": [] }`

写接口均需要登录及 `api_asset:write`。`code` 必须符合 `^[A-Z][A-Z0-9_-]{2,63}$`；`method`、`path`、`status`、归属部门和负责人为必填或受限字段。参数、响应字段与关联关系均为数组，服务端拒绝无效项并去重。

## 血缘分析模块 `lineage`

Base Path: `/api/lineage`

- `GET /api/lineage/bootstrap`：返回当前快照状态、默认根节点和节点/边数量。
- `GET /api/lineage/initial-view`：一次读取当前快照并返回初始化状态与有限血缘子图，供页面首次进入、刷新和筛选使用。
- `GET /api/lineage/assets?name=...`：按名称模糊搜索表或作业节点；从 ACTIVE 快照返回最多 100 条，采用有界读取。
- `GET /api/lineage/impact` 按 ACTIVE 快照、有界下游事实和当前可见目录返回路径、统计与覆盖状态。[完整契约](lineage-impact.md)
- `GET /api/lineage/subgraph`：返回有限血缘子图。

血缘首页、子图和影响分析按活动快照的有效生成时刻、快照编号依次降序选择。新发布的 `snapshotAt` 和 `generatedAt` 使用带 `+00:00` 偏移的 UTC 时间，保留微秒。边的时刻可与快照不同。历史记录缺少精确时间时仍返回原有时间，调用方不能假定无偏移的历史值属于某个时区。

只有 `initial-view` 接受可选的 `bootstrapVersion`。省略时沿用原有响应。需要连续换根时，首次发送 `bootstrapVersion=initial`，保留本次完整响应中可选的 `data.bootstrapVersion` 和对应的 `bootstrap`。该版本只用于判断当前页面显示的初始化信息能否复用，不能用于授权或指定历史快照。

再次请求时，同时传入该版本和明确的 `rootId`。服务仍会验证当前访问范围，并从同一数据库快照读取发布记录和子图。仅当发布身份、读取范围和推荐信息一致，且请求的根在指定视图中有效时，响应才可省略 `bootstrap`，返回 `bootstrapUnchanged: true`、相同的 `bootstrapVersion`、`graph` 和 `noticeCode`。收到精简响应时须核对版本、根和快照编号。

正式元数据导入及调度采集器原子发布的作业快照可以使用版本。没有版本、发布变动、无有效根或无法确认发布身份时返回完整响应。演示种子可在同一编号下补录关系，因此每次仍按实际数据计算统计和默认根。收到完整响应时丢弃旧版本。切换账号或离开页面后也不再使用旧版本。

`initial-view` 与 `subgraph` 参数：

| 参数 | 取值 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `rootId` | 当前快照中的节点 ID | 当前默认表节点 | 表级视图只接受表节点 |
| `view` | `table` / `detail` | `table` | 表级投影或表—作业详图 |
| `direction` | `upstream` / `downstream` / `both` | `both` | 追溯方向 |
| `depth` | 0–5 | 2 | 表跳数；作业节点不额外计层 |
| `maxNodes` | 1–300 | 100 | 返回节点上限 |

响应 `data` 包含 `snapshot`、`rootId`、`view`、`nodes`、`edges`、`truncated` 。表图包含 `businessFactStatus`，每条显式事实携带 `programId` 与 `viaJobs`；公共读模型过滤内部诊断。上游遍历遇到
`DWF` 或 `DWS_DWF` 表后停止该分支；下游遍历不应用此截止规则。

默认情况下，`initial-view` 响应 `data` 包含 `bootstrap`、`graph` 和 `noticeCode`。`bootstrap` 与
`bootstrap` 接口字段一致；快照可用时 `graph` 与 `subgraph` 响应一致，不可用或为空时
为 `null`。URL 中的根节点已失效或作业节点误用于表级视图时，接口在同一次快照读取内
回退到默认表节点，并分别返回 `ROOT_NOT_IN_SNAPSHOT` 或
`TABLE_VIEW_REQUIRES_TABLE_ROOT`。

## 13. Metadata Ingestion Contract

外部 Collector 只依赖 versioned JSON Contract，不依赖 DAP 内部表名、内部主键、Provider 或 migration。完整 ADR、字段语义和 reference examples 见 [metadata-ingestion.md](./metadata-ingestion.md) 与 [ADR-001](./adr/001-metadata-ingestion-contract.md)。

### 13.1 Asset ingestion

- `POST /api/metadata/assets/ingestions`：bulk upsert Asset Contract；兼容 alias `POST /api/metadata/assets:bulk-upsert`。
- query `dryRun=true` 或 `mode=preview`：只校验、normalize、compare，不修改业务数据或 audit。
- 请求包含 `contractVersion`、`source`、`collector`、`assets[]`；natural key 是 source identity + assetType + externalId，缺少 externalId 时使用 qualifiedName。
- 响应包含 `ingestionId`、`correlationId`、`status`、`summary` 和 item results；summary 区分 create/update/unchanged/conflict/invalid/deleteCandidate。item result 只暴露 contract 身份（`index` / `externalKey` / `status` / `action` / `code` / `message` / `field`），不返回内部 `assetId`；调用方经 `GET /api/assets/tables/{tableName}`（唯一匹配）或列表反解 canonical `assetId`，多个同名匹配返回 `409 ASSET_AMBIGUOUS`。
- ownership：ingestion update 永不写 portal-owned 列（`table_cn_name` / `layer_code` / `domain_code` / `owner_name` / `grain_desc` / `cycle_desc` 及字段 `field_cn_name` / `enum_desc`）；`unchanged` 只由 source-owned projection 决定；`description` / `catalog` / `database` 按 absent / `null` / `""` 三态处理。完整矩阵见 [metadata-ingestion.md](./metadata-ingestion.md)。

### 13.2 Lineage snapshot ingestion

- `POST /api/metadata/lineage/ingestions`：发布 self-contained lineage snapshot；兼容 alias `POST /api/metadata/lineage:snapshots`。
- V1 只支持 `snapshot.mode=replace`；edge source/target 必须引用当前 nodes。
- 相同 source + importId + content 返回 `already_applied`；同一 import 使用不同内容返回 `409 conflict`。
- `GET /api/metadata/ingestions/{ingestionId}`：查询正式 ingestion 的 audit summary；dry-run 不创建持久状态。

资产和血缘写入及预览要求 `metadata:write`，读取接入审计要求 `metadata:read`。默认 bulk limits 为 1000 assets、1000 fields/asset、10000 total fields；lineage replace snapshot 为 30000 nodes / 75000 edges、96 MiB body（同时受 128 MiB 默认 global ASGI limit、部署配置及反向代理限制）。Collector responsibilities、bounded read path、error model、transaction/rollback、四方言 migration 和非目标见 [metadata-ingestion.md](./metadata-ingestion.md)。

## 14. 实施建议

- 后端返回结构尽量严格遵循本文，不要模块间各自定义一套包装格式。
- 新增 HTTP 入口补入本文对应模块；接入对象模型、领域不变量及独立快照协议由上方链接的专项文档维护。
- 模块的页面与数据表对照请维护在 [modules.md](./modules.md)，避免与本文重复描述同一套接口。

管理员通过 `POST /api/metadata/reconciliation/ingestions` 发布离线包。查询入口为 `GET /api/lineage/reconciliation/current`。[查询参数、授权和发布契约](lineage-reconciliation.md)

## 血缘审计

/api/lineage/audit 下提供当前发布、分页问题及授权证据三个 GET 接口。离线发布需要管理员和 metadata:write。[契约与使用说明](lineage-audit.md)

## 手工码表登记

前缀为 `/api/manual-code-tables/registrations`。各端点要求有效登录身份以及 `code_table:read` 和 `asset:read`。所有变更还要求 `code_table:write`。分类、表结构、历史读和审核原文分别沿用各自的权限边界。

| 操作 | 契约 |
| --- | --- |
| GET 根路径、`/page`、`/assets` | 登记列表支持 q、governanceKind、bindingState、status 及分页。工作台 page 返回治理摘要及侧栏计数。assets 按关键字分页查找已接入且身份完整的物理资产。 |
| GET `/export` | 导出当前治理筛选的全部登记为 CSV。keyword、style（治理分类或 LEGACY）和 status 与工作台 page 一致。旧 CSV 路径继续使用历史样式。 |
| POST 根路径 | 显式提交 assetId、governanceKind、purpose、maintenanceSourceKind、maintainer、reason，可选 maintenanceRef 和 status。成功返回 201 及登记。 |
| GET、PATCH `/{tableId}` | 读治理详情，或更新整组治理属性。状态取 enabled、disabled。绑定状态取 BOUND、UNAVAILABLE、UNBOUND。 |
| POST `/{tableId}/bind`、`/{tableId}/unbind` | 认领时提交与登记相同的输入；解除绑定提交 reason。暂停使用或软删原资产会保留绑定，重新接入后按同一 assetId 恢复。 |
| GET、POST `/{tableId}/standards` | 按 ID 读取及追加标准版次。输入为 authority、standardCode、scheme、edition、evidenceRef、reason，可选 effectiveFrom。POST 到 `/{tableId}/standards/{editionId}/retire` 退役该条版次。 |
| GET `/{tableId}/history` | 以 page、pageSize 分页读取治理操作摘要。完整操作日志沿用已有审计权限。 |
| GET `/api/assets/{assetId}/fields` | 通过既有目录端点按原 fieldId 读取字段。实际数仓行数据依赖另行授权的数据来源。 |

登记候选按登记编号降序排列，越界时保留请求页码和精确总数。工作台按更新时间、登记编号依次降序排列，越界回到最后一页，空结果返回第 1 页。分类与状态各自排除自身筛选条件，仍计入其他过滤条件。`stats.styleCount` 是分类侧栏的非空分组数，其余全局统计不随筛选变化，已绑定数包括暂时不可用的绑定。统计与同次返回的记录使用同一读快照。

标准版次按版次 ID 降序排列。无参 GET 保留原有完整的 `items`。提供 `page`、`pageSize`、`status` 或指定 `summary=true` 时返回 `{items, page, pageSize, hasMore}`。页码从 1 开始，默认每页 20 条，请求上限 100 条。实际页长受全局上限约束，翻页请使用响应中的页长与 `hasMore`。越界返回空页。可按 `active` 或 `retired` 筛选后分页，摘要只含 `id`、`authority`、`standardCode`、`scheme`、`edition` 和 `status`，完整条目另含 `evidenceRef` 和 `effectiveFrom`。登记不存在时返回 404。

登记、认领和辅助引用写入的资产等业务编号使用正整数。对于 `9007199254740992` 至 `9223372036854775807` 的编号，也可提交相同数值的十进制字符串，仅含 ASCII 数字且无前导零。较小的编号仍须提交 JSON 整数。响应沿用原有类型，消费端须在解析 JSON 时保留原始精度。URL 中的登记编号和辅助引用的映射字段编号保留历史零号等有符号 BIGINT 值。超出范围时返回 422。

修改已有登记携带 `If-Match: "版本号"`，历史表头首次认领使用 `"0"`。写端点接受 `Idempotency-Key`，同一主体和目标的相同请求在审计记录留存期间返回首次成功结果。同键异载、版本过期或重复资产返回 409。身份无效返回 401，缺少权限返回 403，缺失或不可用于绑定的资产返回 404，输入无效返回 422。

手工码表的分页、完整集合和 CSV 按相同的可见字段检索。分页的状态分组排除自身状态条件，样式分组排除自身样式条件，两者均应用关键词。全局统计不随过滤改变。表头和明细分页越界均回到末页，空结果返回第 1 页。

样式和状态的枚举按列的比较规则筛选、分组和返回。MySQL 使用不区分大小写和重音的排序规则时，历史值 `ENUM`、`énum` 和 `enum` 同属 `enum`，返回规范枚举。该规则不改变表编码或码值的归属校验。

旧明细分页的 `total` 是当前筛选的总行数，`stats.total` 是整组行数。两者在同一次聚合中计算，归属、计数和明细读取共用一个读快照。历史启用标记转为大写后等于 `Y` 的归入启用，其余归入停用。修改表头编码前检查原组有无条目和目标组归属，停用条目仍占用编码。删除前也检查组内是否有条目。空表改名时，目标编码已有条目返回 422，仅有同编码表头返回 409。新增明细或修改明细与其他条目同编码时返回 409，其他唯一键竞争返回 `409 CONCURRENT_WRITE_CONFLICT`，请刷新后核对再提交。登记内部编码与历史组冲突时返回 `409 REGISTRATION_CONFLICT`。

旧分页、详情、CSV 和明细 GET 保留原有授权及形状。原表头 POST 返回 422 并指向物理登记入口。已认领的码表通过版本化写入口维护。P2 共享条目和专属配置的写限制继续生效。[治理模型与回退](./manual-code-governance.md)

## 静态来源候选

前缀为 `/api/reference-candidates`。所有端点要求管理员登录，以及 `code_table:read`、`asset:read` 和 `lineage:read`。分页使用 `page` 和 `size`（默认 1 / 25，上限 50,000 / 100）。

| 方法与路径 | 契约 |
| --- | --- |
| PUT `/scope` | 另需 `metadata:write`。提交 environment、sqlProfile、scheduleProfile、sourceKey、catalog、database、schemas、maxAgeHours。相同配置可重放，第二套作用域返回 409。 |
| GET 根路径 | 返回试点 scope、连接状态、最近的诊断及候选摘要。候选包含 sourceTable、sourceAssetId、relationCount、reviewState、version 和 evidenceRevision。 |
| GET `/{key}` | 返回同一候选摘要及分页关系证据。每项包含源/目标资产、targetTable、状态、发布批次及内容摘要、relationId、coverage、双侧快照、SQL 程序及事实标识。 |
| PUT `/{key}/decision` | 另需 `code_table:write` 和 `Idempotency-Key`。confirm 提交 classification、expectedVersion、evidenceRevision、reason。revoke 提交 expectedVersion、reason。重复同键同载返回原决策，同键异载、版本过期、证据变化及重复决策返回 409。 |
| GET `/{key}/history` 和 `/{key}/history/{version}/evidence` | 按操作日志权限分页返回决策与历史关系、程序和事实引用。权限不足返回 403，当前主体无法读取的历史项返回 404。 |

列表的 `total` 包含本试点已决策且已失去关系的来源，按 `sourceTable` 升序。详情的 `relationCount`、`canConfirm` 和 `evidenceRevision` 覆盖整个来源，翻页不改变计算范围。每次读取使用一个快照。目录与准入记录失配时，列表、详情和新确认返回 `503`，需[恢复目录](reference-candidates.md#数据库和回退)。

未登录返回 401。输入不符返回 422。现有 reconciliation V1 导入端点支持按原内容和权限等值重放，匹配已配置试点的发布进入 P4 选择范围。 [试点配置、权限及覆盖规则](reference-candidates.md)

## 治理待办

路径前缀为 `/api/governance-todos`。全部端点要求已登录且具备 `governance_todo:read`。下表的附加权限省略 `governance_todo:` 前缀。[完整 RBAC 规则](rbac/README.md#治理待办)和[输入模型](../backend/app/contracts/governance_todos.py)适用于所有模式。仅使用门户会话，未提供机器读写接口。

| 方法和路径 | 附加权限 | 行为 |
| --- | --- | --- |
| `GET /api/governance-todos` | 回收站需 `delete:write` | 分页返回待办和各视图计数 `counts` |
| `GET /api/governance-todos/reports` | `metadata:read` 及所有相关资产的读权限 | 按检查时间倒序分页，可用 `q` 搜索标题、摘要，或按 `todoId`、`bindingId` 过滤历史 |
| `GET /api/governance-todos/reports/{report_id}` | 同上 | 返回 `{data}`。整份报告不可见或不存在时均为 404 |
| `GET /api/governance-todos/{todo_id}` | 同上 | 返回 `{data}`，包括关联资产和整数版本 `version` |
| `GET /api/governance-todos/{todo_id}/history` | 同上 | 按版本倒序分页，包含 `version, actor, action, reason, createdAt, changes`，差异按字段给出 `before/after` |
| `GET /api/governance-todos/assets` | 对应资产读权限 | 必填 `assetType`，按 `q` 分页返回 `assetType, assetId, name` |
| `GET /api/governance-todos/assignees` | 无 | 按 `q` 分页返回 `user, name` |
| `POST /api/governance-todos` | `write` | 新增，返回 201 和 `{data}` |
| `PUT /api/governance-todos/{todo_id}` | `write` | 提交全部可编辑字段和当前 `version`，返回 `{data}` |
| `POST /api/governance-todos/{todo_id}/actions` | 删除和恢复需 `delete:write`，其余需 `write` | 提交 `version, action, reason`，处理动作另可提交 `note, resolution`，返回 `{data}` |
| `POST /api/governance-todos/batch` | `write` 和 `batch:write` | `items` 含 1–100 个互异的 `{id, version}`，同时提交 `assignee` 或 `priority`，可附 `reason`。全部成功返回 `{updated}`，任一失败则全部回滚。 |
| `GET /api/governance-todos/export` | `export:read` | 沿用列表过滤和排序，忽略分页。CSV 为带 BOM 的 UTF-8，防护公式前缀，超过 2,000 行返回 422 `EXPORT_LIMIT`。 |

分页参数为 `page`（1–100000）和 `pageSize`（1–100，默认 20），返回 `items, total, page, pageSize`。清单的 `view` 可用 `all`（默认）、`mine`、`overdue`、`review`、`completed`、`deleted`。视图计数包含其他筛选条件。关键字 `q` 最多 200 字符，按字面搜索标题、描述、处理备注和整改说明。可按 `status, priority, assignee, assetType` 筛选，`unassigned=true` 只查未分配，优先于 `assignee`。排序 `sort` 支持 `updatedAt, createdAt, dueDate, priority, title`，`order` 支持 `asc, desc`，默认按更新时间倒序，以 ID 消除并列。到期日为空时排在最后。

以下为创建请求体，只有标题必填。更新时需传齐以下字段并增加 `version`。两者均可附带最多 1,000 字符的 `reason`。

```json
{
  "title": "核对两个指标的统计范围",
  "description": "确认是否包含临时下架商品",
  "priority": "high",
  "assignee": null,
  "dueDate": null,
  "note": "",
  "resolution": "",
  "assets": [
    {"assetType": "indicator", "assetId": "PRD00001"},
    {"assetType": "indicator", "assetId": "PRD00002"}
  ]
}
```

标题最多 200 字符，描述与整改说明各 4,000 字符，备注 2,000 字符。优先级由低到高为 `low, medium, high, urgent`，默认 `medium`。负责人使用用户名，置空传 `null`。截止日期为 `YYYY-MM-DD` 或 `null`。资产最多 30 个，`table, indicator, report, api` 的字符串标识依次为表 ID、指标 ID、报表编码和 API 编码。表 ID 限 1 至 9007199254740991。服务端解析并保存稳定主键，返回关联时补充当前名称。响应还包括 `id, version, status, source, createdBy, createdAt, updatedBy, updatedAt, deleted, overdue`。手工创建的来源固定为 `manual`，不接受客户端覆盖。服务端按本地自然日判断逾期，仅截止日已过且处于前三种未结状态的未删除事项可逾期。

`pending` 经 `start` 进入 `in_progress`，经 `submit` 进入 `review`，复核者用 `return` 退回处理中或用 `complete` 确认为 `completed`。三个未结状态均可用 `ignore` 转为 `ignored`。已完成、已忽略可用 `reopen` 回到待处理。`delete` 与 `restore` 只切换软删除状态。退回、忽略、重开和删除要求填写原因。无权访问接口返回 401 或 403，不存在和不可见对象统一返回 404，版本冲突或非法流转返回 409，无效输入返回 422。

### 体检报告的门户视图

列表每项包含 `id, catalogId, source, title, summary, checkedAt, policyRevision, severity, issueCount, checkedCount`。检查时间为 UTC。详情另有 `coverage`（十模块）与 `findings`（本次检查项）。每项含 `position, asset, ruleCode, severity, count, missingFields, evidenceKind, impact, recommendation, todo`。待办不可见或未建立时 `todo` 为 null。报告中的证据是当时的快照，资产名称、跳转标识和待办状态以查询时为准。

机器待办的 `source` 由审批策略指定为 `ai` 或 `system`。详情和列表附加 `health`，含 `asset, ruleCode, reportId, lastSeenAt`。其中 `asset` 含 `bindingId, module, assetId, name`。无权查看最新报告时 `reportId` 为 null。原生四类资产链接仍走 `assets`；其他类型靠必需的 `health.asset` 关联，CSV 关联列展示模块和当前编号。编辑必须保留原生关联，客户端不可写入 `source` 或 `health`。

## 机器只读契约 P1a

专用监听器接受机器 Bearer 凭据；发行、撤销及启用条件见[配置指南](configuration.md#机器只读入口)。可离线运行 `python -m backend.open_catalog contract` 导出已注册的机器操作及其 Pydantic OpenAPI 模型。七项操作的 `x-required-scope` 均标注运行时所需作用域；Bearer 声明并不替代当前角色、对象与属性审批。为兼容已能从 `main` 导出契约并生成客户端的使用者，v1 血缘保留 `getTableLineage` / `machineBearer`，其余六项使用 `MachineBearer`。两个方案名均表示同一种机器 HTTP Bearer 认证，并不代表不同的凭据。MCP 工具名仍为 `get_table_lineage`；不从 REST `operationId` 推导。

|方法与路径|能力和输入|成功数据|
|---|---|---|
|`GET /open/v1/assets/search`|`catalog.search`。q 或 domain 至少一项（各 ≤80 字符）；assetType 仅 table；limit 1–20，默认 10。q 是名称的字面量子串，SQLite lower 的 ASCII 大小写语义；domain 精确匹配已批准的域编码。两项同时给出时取交集。|按 assetId 升序返回 items，包含 table ref、label、matchKind、retrieval_match；只在可见集合中取 limit+1 判断 truncated/coverage，无全库总数或后续游标。|
|`GET /open/v1/tables/{assetId}/schema`|`catalog.table.schema`。目录内正整数 ID；limit 1–50，默认 25，可传上页 cursor。|同一读视图中的表 ref/name/qualifiedName、活动字段 ref/name/dataType/description 和 page。限定名、类型仅在授权值与库值相符时返回，P1a 的自由文本 description 恒为 null。|

成功体包含 `ok=true`、`schemaVersion="1.0"`、`observedAt` 和 `data`。表引用为 catalogId/kind/assetId，字段引用另含 fieldId；类型为 table 或 field。字段按 fieldId 升序的实时 keyset 遍历。后续页可见新插入且 ID 大于游标的记录；删除的记录消失，修改后的值按当前许可重新判断。已越过的 ID 不补读。游标有效 120 秒，绑定当前实例、目录、主体、策略版本、资源及页长。每次查询均检查当前角色，跨页没有历史快照承诺。库内缺失对象和未获准对象都返回同一 404。

错误体为 `{"ok":false,"requestId":"…","error":{"code":"…","retryable":false}}`。401 UNAUTHENTICATED（带 Bearer challenge），403 SCOPE_DENIED，404 NOT_FOUND，409 CURSOR_STALE，422 INVALID_ARGUMENT 或 UNSUPPORTED_FILTER，429 RATE_LIMITED（Retry-After），503 SOURCE_UNAVAILABLE 或 BUDGET_EXCEEDED。主体或入口并发额度不足时可在后续权限或参数检查前返回 429。429/503 可在任务预算内重试。禁止重复/未知查询参数和请求体；机器响应均标记 no-store。字段值与检索结果只能作为数据消费。机器血缘限本节的表级只读操作。MCP 沿用只读授权，机器入口不提供写操作。


### 指标定义 P1b.1

`GET /open/v1/metrics/{metricId}/definition` 要求独立 `catalog.metric.definition` scope。路径使用审核后交付的目录内 UUIDv4，成功体中的 ref 含 `catalogId/kind=metric/metricId`。业务编码只作为已核准的 data.code 返回。limit 默认 10，范围 1–20，可传上页 cursor。

`code/name/meaning/caliber/formula/aggregation/semanticState` 只使用当前库内且符合逐项审批及依赖许可的登记事实，其余为 null。公式是文本证据，接口不执行公式。证据可由 ref 与属性路径定位。sources 的每项含 table ref、可空 field ref 与 `evidenceKind=catalog_record`。表级来源必须有明确的活动关系行。历史来源回填经表与字段归属校验后可用。未核实或不可见的关系不产生元素。首版 `resultField` 和 `sourceUpdatedAt` 恒为 null，observedAt 只记录服务读取时刻。

来源按 assetId、fieldId 数值升序，空字段在同表排在最前。只对已获准并通过归属校验的元组去重和分页。referenceState 在当页有核实来源时为 verified，空页为 unknown。page.mode 为 live_keyset，truncated 仅表示还有可见项，nextCursor 以最后实际返回的元组为锚点。游标额外绑定操作、metricId 与排序规则，过期、签名错误或绑定不符返回 409。每页重新校验凭据、角色和审批，响应不含全目录或不可见计数。

凭据、请求预算、必要审计、错误包沿用上文。旧 Token 缺少 scope 时返回 403，指标未获准、已退役或不可读时统一 404，目录代际无法确认时拒绝释放已授权指标数据。指标身份登记及恢复步骤见[配置指南](configuration.md#指标身份登记和恢复)。

### 表级血缘 P1b.2

`GET /open/v1/tables/{assetId}/lineage` 要求 `catalog.lineage`。资产 ID 使用目录内正整数。direction 可为 upstream、downstream 或 both，默认 upstream。depth 为 0–2，默认 1，0 只取根。maxNodes 为 1–25，默认 15，根计入上限。每次最多 50 条边。level 默认 table，field 返回 422 UNSUPPORTED_LEVEL。snapshotId 可选，只接受此前响应的公开快照别名。字段 ID 和未知查询参数一律拒绝。

成功体的 data 包含 root、snapshot、direction、depth、nodes、edges、factState、coverage、boundaries、truncated 和 evidenceKind。root 和节点中的 asset 沿用 P1a 表引用。snapshot 包含 id、generatedAt 和 generator。时间和采集器仅在当前值与审批一致时返回。nodeId、edgeId 及证据 programId 都是只在 catalogId 和 snapshot.id 下有效的别名。边使用 from、to 表示原始方向，relation 固定为 business_fact_v1，evidence.kind 固定为 business_fact_program。

在同一 ACTIVE 快照内核对唯一显式表根。节点、两端、边及其程序证据授权全部成立后，才进入遍历和限额。逐层以公开的 (from, to, edgeId) 按字节升序接纳边，节点按最短距离和公开 nodeId 排序。隐藏的中间节点不能传递可达性，关联登记不产生边。输出不含全图或隐藏计数。

| 状态 | 含义 |
|---|---|
| unknown / unknown | 当前无获准的可发布 ACTIVE 根，snapshot 为 null，nodes 与 edges 为空。 |
| unverified / unknown | 根已核实，本次没有返回已核实事实边。根图不表示上游或下游为空。 |
| explicit / within_visible_boundary | 已返回正式事实，完整度限本次请求的获准范围。 |
| unverified 或 explicit / bounded | 遇到超出当前可见节点或边预算的首条合格候选，truncated=true。 |

requested_depth 和 dwf_boundary 是结果边界，分别表示达到请求深度及停止向上扩展已审 DWF 节点。两者不代表截断。额外可见候选超过预算时才给 visible_budget。固定的别名、字段与元素上限使最坏合法表级图小于 64 KiB 正文上限。

根缺权或不存在返回统一 404。两个均获准且相互竞争的有效根返回 409 AMBIGUOUS_BINDING。快照固定读过期、未知或当前无可发布根时返回 409 SNAPSHOT_CHANGED，调用方可弃用旧图并从无 snapshotId 的根重新读取。多个 ACTIVE 同源记录、必需索引缺失或存储故障统一关闭数据输出。既有请求预算、撤销、响应前复核和必要审计适用。 [文件 SQLite 准备与审批](configuration.md#表级血缘审批)

### 只读资产体检

三个 GET 共用独立的 `catalog.health`。仅专用机器监听器注册，审批按[机器体检配置](configuration.md#机器体检配置)与[模块权限](rbac/README.md#机器资产体检)取交集。每次读取返回当前 `observedAt`，成功的 `data` 含 `catalogId`、`policyRevision` 和固定的 `coverage=reviewed_only`。MCP 要求额外提供匹配实例的 `catalogId`，REST 使用监听器的目录。请求不接受 SQL、自由筛选器、对象列表或写操作。

| GET 路径 | MCP 工具 | 查询与结果 |
| --- | --- | --- |
| `/open/v1/health/summary` | `get_health_summary` | 无参数。按下表的十个模块返回 `modules[]`，无需枚举目录。 |
| `/open/v1/health/issues` | `list_health_issues` | 必填 `module`，可选 `limit` 1–20（默认 10）、`cursor`。返回 `moduleStatus`、`items[]`、`page`。 |
| `/open/v1/health/evidence` | `get_health_evidence` | 原样传入明细的 `module`、`ref`、`ruleCode`。返回 `moduleStatus`、当前 `issue`、`evidenceKind`、`missingFields`、同对象的 `relatedRuleCodes` 与 `impact`。 |

模块的 `checked` 计已执行检查的对象，`affected` 计其中有问题的对象，`issues` 计不同对象与规则组合，`excluded` 计停用对象，`unknown` 计无法完整核验的对象（可与 checked 重叠）。`status` 为 `unauthorized` 时五项均为 null，明细和证据拒绝访问（403）。没有可检查对象时为 `unknown`，有检查但存在未核验项时为 `partial`，其余为 `checked`。只有 checked 状态、检查数为正且异常与未知均为零，才可说本次批准范围内未发现异常。未审批部分不参加统计，禁止推断全库健康率。

| module | 规则与范围 |
| --- | --- |
| dwm | `MISSING_OWNER`、`MISSING_DESCRIPTION`，有采集来源时检查 `MISSING_LAYER`、`MISSING_DOMAIN`。仅对获批活动字段检查中文名或说明缺失 `FIELD_DESCRIPTION_GAPS`。 |
| indicator | `METRIC_DEFINITION_GAPS` 核对口径和结果表登记。`DELETED_FIELD_REFERENCE` 只计仍由活动来源引用、身份相符且获准的已删除字段。退役、失效绑定或无法核实的身份保留未知。 |
| report | `REPORT_LINK_MISSING` 表示缺少表和指标关联登记。异常登记按未知处理，存在登记不证明目标有效。 |
| apiAsset | `API_LINK_MISSING` 表示缺少关联登记，不返回调用参数、路径或样例。 |
| upstream | `MISSING_OWNER`、`MISSING_DESCRIPTION`，仅核对启用的上游系统。 |
| mapping | `MAPPING_FIELDS_MISSING` 表示未登记活动字段，`FIELD_MAPPING_GAPS` 统计缺少目标名的字段。 |
| root | `ROOT_DEFINITION_GAPS` 检查英文名与释义。 |
| push | `PUSH_JOB_GAPS` 检查启用系统中启用任务的源路径、目标路径和说明。 |
| codeTable | `CODE_TABLE_GAPS` 按人工码表登记及其兼容字段检查维护主体和用途。 |
| lineage | `AUDIT_OPEN_<类型>` 只计最新、已批准、可发布且快照状态为 ACTIVE 的无错误批次内，目标与资产 ID 同时匹配的公开 OPEN 事实。无可见事实按未知处理。 |

明细按 `(ref, ruleCode)` 升序，含 `module`、审批别名 `ref`、`ruleCode`、`severity`、触发次数 `count` 和可空的 `assetId`（只对 dwm、lineage 返回）。已删除字段引用和 HIGH 审计事实为 error，其余为 warning。实时分页 `page.mode=live_keyset`，仅在 `truncated=true` 时使用 `nextCursor`。游标另绑定凭据、模块、页长和可见统计及明细的摘要。超时或绑定变化返回 409 CURSOR_STALE，重新汇总，不拼接旧页。

证据类型分为目录登记 `catalog_record`、已审字段 `approved_fields` 与公开审计 `public_audit`。缺项数组只有固定字段码，聚合类证据可能为空。隐藏、已消失或不匹配的问题统一返回 404。接口不返回自由文本、原始审计详情或审批键。仅获独立表级血缘授权时按已审根的一跳可见图计算 `impact.downstreamCount`，去重且不含根。可凭 `snapshotId` 调用表级血缘核对。影响的 `coverage` 为 `within_visible_boundary` 时只代表可见范围，`bounded` 或 `truncated=true` 表示下界，`unknown`、`unauthorized` 的计数为 null。

每主体至多 128 项检查许可，按模块批量读取。映射字段和每类报表关联各限 256 项，超限记未知。一次批准范围内超过 256 条匹配审计事实返回 503 BUDGET_EXCEEDED。查询、审计或最终授权复核失败不发布原结果。遵守机器入口的时间、字节和频率限制。用[体检 Skill](../adapters/mcp/skills/dap-asset-health/SKILL.md)在外部生成报告，保留检查失败、截断与未取证项。

## 机器体检报告与待办

仅在[隔离测试配置](configuration.md#机器治理回写)中显式启用。原有七项只读操作保留契约，旧凭据不能新增治理 scope。可用 `python -m backend.open_catalog contract --enable-governance-writes` 离线查看扩展契约。每个 MCP 调用都传递 `catalogId`，适配器核准目录后移除该参数。REST 使用专用 Unix 监听器，权限见[机器来源待办](rbac/README.md#体检报告和机器来源待办)。

| 操作 | 工具 | 独立 scope | 参数 |
| --- | --- | --- | --- |
| `POST /open/v1/health/reports` | `submit_health_report` | `catalog.health.report` | 非空标题 `title` 最多 160 字符，非空摘要 `summary` 最多 1200 字符，`checks` 1–20 项 |
| `POST /open/v1/health/todos` | `submit_health_todos` | `catalog.health.todos` | `reportId` 和 1–20 个不同的 `positions`，按报告中的序号 1–20 选择 |
| `GET /open/v1/health/results` | `get_health_results` | `catalog.health.results` | 通过查询参数 `reportId` 读取当前状态并实时复检，不产生业务写入 |

三项都要求同一凭据具有 `catalog.health` 和传入当前 `policyRevision`。POST 使用固定长度 UTF-8 JSON，最多 12 KiB，无查询参数、重复键或额外字段。每次新操作传入新的小写 UUID `requestId`。默认为 `dryRun=true`，用只读连接预演，不预留编号或写入回执。实际提交必须显式指定 `false`，重新核验权限和证据。参见[请求示例](../adapters/mcp/README.md#受控治理回写)。

- 每个检查项的 `module, ref, ruleCode` 组合唯一，可附 500 字符内的 `recommendation`。省略规则只记录覆盖情况。指定的规则必须由服务端当场观察到。无法绑定、无权、规则无效或核验失败时整份报告拒绝。服务端计算检查时间、覆盖、异常数、风险和证据。未选模块为 `not_checked`，计数为 null。最多核对一个获批表根的一跳下游影响，未核对、无权或截断的影响不表示没有下游。
- 响应的 `data` 含 `catalogId, policyRevision, source, reportId, dryRun, items`。报告预演的 ID 为 null。各项按 `position` 标识，`outcome` 为报告的 `verified/recorded`，建单的 `would_create/created/reused`，复检的 `tracked/untracked`，或 `skipped`。序号不存在、无规则、已删除或不再有证据时可以跳过该项，其他有效项可提交。整批授权、存储或审计失败则回滚。仅可见事项返回 `todoId`，仅复检返回人工处置 `status`。
- `recheck` 分为 `observed`、`not_observed`、`unknown`。字段或指标来源的核准范围改变后，不能据旧范围推断问题消失。所有结论均不自动处置待办。去重按目录、模块、登记身份和规则计算，审批别名和报告 ID 不参与。多次体检追加快照，更新最新证据和发现时间，不改人工字段、状态或版本。
- 重试沿用目录、主体、操作、请求 UUID 和业务内容。响应沿用原效果并重新核实可见性与复检结果。同键不同内容返回 409 `IDEMPOTENCY_CONFLICT`。策略过期返回 409 `CURSOR_STALE`。限额和故障沿用只读入口的 429 和 503。若应答丢失，先核实状态再用原键重试。对已跳过的项目重新核实后可用新键提交子集。
