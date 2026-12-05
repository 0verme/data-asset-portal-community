# 模块清单

> 本文描述当前已实现模块的页面、职责、接口入口与数据表。完整端点及请求 / 响应契约见唯一 API 主文档 [api-contract.md](./api-contract.md)。

## 总览

当前共有 12 个一级功能模块：门户首页以及下表 11 个业务导航模块。菜单是否启用、展示顺序以及位于主导航或“更多”区域，均由系统菜单配置决定。下表把 **Source / Runtime / Schema / Demo** 分开：源码模块默认 route、repository-module capability contract、schema、seed、search 和统计 contract 一致；外部执行能力和实例菜单可见性另行表达。

| 菜单 | Source / 前端视图 | Current remote API | Schema / seed / Demo 状态 |
| --- | --- | --- | --- |
| 上游卸数 | `UpstreamView.tsx` | `/api/upstreams/*` | canonical baseline/migration + demo seed；实际连接需要外部上游配置 |
| 数据仓库 | `AssetView.tsx` | `/api/assets/*` | `backend/schema` baseline；Community seed；remote 与 mock 均可展示 |
| 字段映射 | `FieldMappingPage.tsx` | `/api/field-mappings/*` | mapping core 表在 baseline；变更日志 DDL 为补充；Community seed |
| 血缘分析 | `LineagePage.tsx` | `/api/lineage/*` | canonical `p_lineage_*` baseline/migration + demo snapshot；Remote 始终使用 `ASSET_DB_PROFILE`，无 ACTIVE 快照时为空状态 |
| 词根管理 | `RootView.tsx` | `/api/roots/*` | `backend/schema` baseline；Community seed；remote 与 mock 均可展示 |
| 指标维护 | `IndicatorView.tsx` | `/api/indicators/*`、`GET /api/indicator-path/tree` | indicator item/path baseline；Community seed |
| 报表资产 | `ReportView.tsx` | `/api/reports/*` | canonical baseline/migration + demo seed；外部数据集不是本模块 route 前置条件 |
| API 资产 | `ApiAssetView.tsx` | `/api/api-assets/*` | `backend/schema` baseline；Community seed；remote 与 mock 均可展示 |
| 下游推送 | `PushView.tsx` | `/api/push/*` | canonical baseline/migration + demo metadata；实际推送执行不在当前职责内 |
| 码值表维护 | `ManualCodeTablePage.tsx` | `/api/manual-code-tables/*` | canonical baseline/migration + demo seed；当前只维护元数据 |
| 系统管理 | `SystemView.tsx` | `/api/system/*`、`/api/operation-logs/*` | system/operation-log core 表在 baseline；Community seed；按角色控制菜单 |

所有 12 个仓库模块均由 backend manifest、FastAPI composition root、frontend registry 和 canonical schema/seed 覆盖。`/api/capabilities` 是保留的兼容 endpoint，只描述 source-backed open module set；它不读取数据库/外部依赖 readiness，也不包含 Edition 产品锁。管理员仍可通过 `p_menu.status` 配置实例菜单可见性，但菜单隐藏不会删除 route 或撤销 RBAC。

门户首页和统一搜索是进入各业务模块的聚合入口，不作为独立主导航模块：

- 门户统计：`/api/portal/stats`
- 统一搜索：`/api/search`
- 可选 RAG 相关资产推荐：`/api/search/recommendations`（默认关闭）
- 可选单轮 AI 资产问答：`/api/ai/status`、`/api/ai/ask`、`/api/ai/ask/progress`、`/api/ai/ask/stream`（默认关闭）
- Repository module capability contract（兼容 endpoint）：`/api/capabilities`

基础能力：

- 认证：`/api/auth/*`
- 历史通用码值：`/api/common-codes/*`（WAIT_DB，不在 Community native route surface；前端不得调用）
- 参数字典管理：`/api/system/param-dicts*`（系统管理权限）；业务下拉项优先来自对应已注册领域 API 或集中本地选项
- 操作日志：`/api/operation-logs/*`

## 1. 上游卸数

**页面**：系统列表（卡片 / 表格视图）、系统详情、新增系统、编辑系统。

**数据表**：`p_upstream_system`、`p_upstream_unload_time`、`p_upstream_change_log`。

**说明**：登记上游源系统、连接元数据、负责人和多个卸数时间点，支持筛选、启停及删除；数据库类型和部门选项从当前上游数据及集中默认选项建立，状态使用共享二态契约。

## 2. 数据仓库

**页面**：资产列表（列表 / 卡片 / 分组视图）、详情页（字段 / DDL 视图）、新增表、编辑表。

**数据表**：`p_asset_domain`、`p_asset_layer`、`p_asset_table`、`p_asset_field`、`p_asset_change_log`。

**说明**：展示全部已配置数据层级的表资产，支持按层级、主题域和关键字组合筛选。层级等浏览状态写入 URL，支持刷新、分享及浏览器前进后退恢复；新增 / 编辑表单保存实际选择的数据层级。

## 3. 字段映射

**页面**：字段维度视图、表维度视图、统计卡片。

**数据表**：`p_data_source`、`p_upstream_system`、`p_field_mapping_table`、`p_field_mapping_field`；`p_field_mapping_table.upstream_system_id` 外键关联 `p_upstream_system.system_pk`，`p_data_source` 仅保留为兼容的公共数据源关系。旧 `p_field_mapping_change_log` DDL 仅作为 docs-only reference 保留，当前没有对应 runtime service，不参与 canonical availability contract。

**说明**：展示源系统、源表及字段到目标表字段的映射关系，支持查询、统计和 CSV 导出；外部 Collector 可通过受保护的 `POST /api/field-mappings/import` 批量幂等写入，当前没有前端编辑入口。

## 4. 血缘分析

**页面**：血缘节点查询、任务—表有限子图、节点详情与关系证据。

**数据表**：`p_lineage_snapshot`、`p_lineage_node`、`p_lineage_edge`。

**说明**：基于当前可用的血缘快照查询表或任务节点，可选择上游、下游或双向关系及 1～5 层深度；图中展示节点、关系、证据和置信度。Remote 模式始终使用 `ASSET_DB_PROFILE` 指向的参数库持久化快照；没有 ACTIVE 快照时展示空状态，不回退演示图。前端显式 mock 开发模式仍可使用受控演示图。

影响分析在同一工作台按授权目录查询可信加工路径与消费登记。模块就绪度继续衡量快照对目录表的覆盖，事实完整性由单次查询单独报告。[下游影响分析](lineage-impact.md)

## 5. 词根管理

**页面**：词根列表、新增词根、编辑词根、批量导入。

**数据表**：`p_root_category`、`p_root_item`、`p_root_change_log`。

**说明**：按分类维护词根及中英文信息，支持新增、编辑、删除和批量导入；批量导入先在前端预览，再混合提交新增与更新记录。

## 6. 指标维护

**页面**：指标列表（列表 / 卡片 / 分组视图）、指标详情、新增指标、编辑指标。

**数据表**：`p_indicator_item`、`p_indicator_path_config`、`p_indicator_change_log`。

**说明**：维护指标标识、业务口径、分层路径以及通过 `asset_id` / `field_id` 的稳定来源资产和结果字段引用；旧表名/字段名保留为兼容快照。支持路径 / 维度筛选、状态筛选、启停及删除，聚合契约与 `candidate` / `certified` / `deprecated` 语义生命周期独立于 `enabled` / `disabled` 状态；指标路径级联选项由独立配置表驱动。

**维度目录**：指标维度不是前端写死的固定清单，也不是后端内置的业务枚举，而是由 `GET /api/indicators/dimensions` 从 `p_indicator_item` 的真实数据（`GROUP BY lower(dimension_code)`）自动发现，并与指标列表共用同一套删除标记与权限前台，因此各维度计数之和恒等于指标总数。维度名称解析优先级为：参数字典 `INDICATOR_DIMENSION` 分类（运维可直接在参数字典维护）→ `p_indicator_path_config` 一级路径名称 → 维度码本身（大写展示）；系统不内置任何行业维度中文名。任何符合存储格式（`^[A-Za-z][A-Za-z0-9_]{0,15}$`）的新维度码（金融、零售、制造或完全自定义）都会自动出现在目录、筛选项、徽标与分组视图中，无需改代码；徽标回退显示真实码值；`dimension_code` 为空串的指标归入「未标注维度」桶，不丢总数。写入校验只做通用格式、长度与必要性检查（`dimension` 必填，或可从路径首段推导），不依赖维度是否已在路径配置或任何内置清单中。

## 7. 报表资产

**页面**：报表列表（列表 / 卡片 / 分组视图）、详情抽屉、新增报表、编辑报表。

**数据表**：`p_report_asset`。

**说明**：维护报表元数据台账、归属信息、时效信息、关联表引用和关联指标引用；前端采用列表、详情抽屉和编辑器组合。

## 8. API 资产

**页面**：API 列表（列表 / 卡片 / 分组视图）、详情抽屉、新增 API、编辑 API。

**数据表**：`p_api_asset`、`p_api_param`、`p_api_response_field`、`p_api_relation`。

**说明**：维护 API 基本信息、请求参数、响应字段及关联资产，支持按下游系统和状态筛选、启停及删除。

## 9. 下游推送

**页面**：系统列表（卡片 / 表格视图）、作业列表、作业详情、新增 / 编辑系统、新增 / 编辑作业。

**数据表**：`p_push_system`、`p_push_job`、`p_push_job_field`、`p_push_change_log`。

**说明**：登记下游系统连接信息、联系人、推送作业、源 / 目标路径与文件名及作业字段。协议、认证方式、分隔符、编码和推送频率等选项从当前推送数据及集中默认选项建立；本模块管理推送元数据，不执行实际推送任务。

## 10. 码值表维护

**页面**：码值表列表、详情、新增码值表、编辑码值表。

**数据表**：`p_manual_code_table`。

**说明**：登记湖仓手工码值表的表编码、名称、样式、负责人、状态和说明，支持关键字 / 样式 / 状态筛选、新增、编辑、启用、禁用、删除及 CSV 导出。状态契约固定为 `enabled / disabled`（展示为“启用 / 禁用”）；当前只维护表级元数据，不维护表内码值条目。

## 11. 系统管理

**页面**：用户管理、菜单管理、参数字典管理、操作日志。

**数据表**：用户 `p_admin_user`；菜单 `p_menu`；参数字典 `p_code_category`、`p_code_item`；每日 AI 问答全站共享计数 `p_ai_llm_daily_usage`；操作日志 `p_operation_log`。

**说明**：用户状态为 `enabled` / `disabled`，每个用户当前绑定一个角色；角色通过 Role-Permission 映射获得权限。后端使用 permission code 强制保护用户、菜单、参数字典、业务模块和操作日志，前端菜单/按钮隐藏只是 UX。内置 `admin`、`maintainer` 仍提供默认映射，菜单管理支持启停、排序、主导航 / “更多”区域布局和管理员可见性配置。

**页脚设置**：在「系统管理 → 站点品牌配置 → 页脚设置」中关闭「显示 GitHub 与版本跳转链接」并保存，全站页脚即隐藏 GitHub 入口，版本号改为普通文本。重新开启并保存会恢复两条外链，「恢复全部默认」也会将开关恢复为开启。持久化修改需要 Remote 模式和品牌写权限。[品牌配置说明](configuration.md#site-branding-and-persistent-uploads)

## 12. 门户首页与统一搜索

**页面**：门户统计卡片、模块入口、统一搜索结果分组。

**数据表**：没有独立业务表；统计和搜索聚合各业务模块数据。

**说明**：门户首页根据实例菜单状态展示模块入口和资产统计；统一搜索按资产、上游系统、字段、词根、指标、报表、API、下游推送和码值表分组返回结果，并可跳转到对应模块。搜索/统计实体由 `backend/app/services/providers` 注册，菜单状态只影响实例可见性，缺少数据库/外部依赖时使用已有 degradation/error contract。

资产范围（`scope=asset`）是独立 chip，URL 中的 `?scope=asset` 可分享、刷新和前进/后退；资产分组支持按字段（`p_asset_field` 字段名 / 中文字段名 / 描述）召回，`matchedFields` 说明命中字段；分组 `count` 是实际命中总数，`hasMore` 为 true 时显示“查看全部”，资产组跳转数据仓库资产列表并保留同一关键字（详情语义见 [api-contract.md](./api-contract.md) 统一搜索章节）。

搜索页保留单一关键词入口：确定性资产搜索结果在前，可选的“相关资产推荐”独立成组并以 canonical asset/field ID 导航；两者按资产身份去重。RAG 默认关闭且通过独立 HTTP Service 调用，失败不影响关键词搜索；不展示检索分数。DAP 后端每次按当前目录 profile 复核远端 ID 与父子关系，并仅使用 DAP 权威公开元数据。DAP 不加载 RAG 模型/索引；与 dap-rag-lab #14 的最终契约和真实联调尚未验收。

结果区使用两个 Tab：「搜索结果」与「AI 问答」。传统搜索（Enter /「搜索」）永不自动调用模型；「问 AI」是显式动作，走 `POST /api/ai/ask/stream`（SSE 阶段进度 + 完整最终答案，不逐 token 流式输出），`POST /api/ai/ask` 与 `POST /api/ai/ask/progress` 作为兼容接口保留。AI 默认关闭。部署应急停用、有效主开关关闭、LLM 或当前检索模式配置不可用时，`GET /api/ai/status` 返回 `{"enabled": false}`，前端隐藏入口。全站每日默认共享 50 次 AI 问答额度，按北京时间重置；每个问答最多计一次，与内部模型 HTTP 调用次数无关。回答状态、证据校验与统计意图详见 [单轮 AI 数据资产问答](./ai-ask-mvp.md) 与 [权威资产目录统计](./ai-metadata-count.md)；公网静态 Demo 的问答是前端演示适配器，不调用 RAG 或 LLM。

## 13. 认证

**数据表**：`p_admin_user`。

**说明**：remote 模式由后端使用数据库用户表完成登录、会话恢复和登出，仅启用用户可以登录；`/auth/me` 返回当前角色及有效 `permissions[]`，后端按 `PUBLIC_PERMISSION_CODES ∪ role_permissions` 实时聚合授权。mock 模式使用前端演示登录，不能代表生产凭据或生产授权。

## 14. 参数字典与历史通用码值

**数据表**：`p_code_category`、`p_code_item`。

**当前管理入口**：`/api/system/param-dicts*`，由系统管理权限保护；该入口不是 `/api/common-codes/*` 的兼容别名。

**说明**：参数字典页面维护系统级分类及条目，并折叠展示受管理员权限保护的可选 RAG 搜索配置与全站每日 AI 问答额度。RAG URL/策略等非敏感配置及每日上限使用保持停用、从通用参数字典和公共码值 API 隐藏的保留行；服务 Bearer Token 只从后端部署 Secret `RAG_SEARCH_SERVICE_TOKEN` 读取，浏览器仅获得是否配置的布尔值。额度默认每日共享 50 次 AI 问答，按 Asia/Shanghai 自然日原子计数；同一问答中的规划、生成、重试共享一次额度，不代表模型 HTTP 调用数。读写使用现有 `system:param:read/write` 权限，更新写入操作审计。Mock、纯目录统计、普通搜索和 RAG 推荐不消耗额度。功能默认关闭，不增加 RAG/模型/索引依赖。报表类型、上游/推送候选项和二态状态在公共业务页面分别复用当前领域 API、集中本地选项和共享 `enabled` / `disabled` 状态契约；历史 Common Code HTTP route 保持 WAIT_DB，前端不再调用。

## 15. 操作日志

**页面**：操作日志列表（分页、筛选）、日志详情。

**数据表**：`p_operation_log`。

**说明**：记录全站写操作审计，只读；支持按模块、操作类型、结果、时间范围和关键字筛选。管理员从系统管理进入完整管理界面，维护员登录后可直接进入操作日志页面。

## 16. 数据源对照

### 前端 mock 数据

`VITE_API_MODE=mock` 和 `remote` 默认依据 `frontend/src/modules/moduleRegistry.ts` 暴露全部 module registry；数据来源、部署 readiness 和线上 bundle revision 可以不同，但不会因为 mode 或产品名称隐藏仓库模块。

`VITE_API_MODE=mock` 时，业务 API 使用 `frontend/src/data/` 中的演示数据或对应 API 文件内的受控演示数据。当前数据文件包括：

`apiAssets.ts`、`commonCodes.ts`、`fieldMappings.ts`、`indicatorPathOptions.ts`、`indicators.ts`、`manualCodeTables.ts`、`menus.ts`、`operationLogs.ts`、`paramDicts.ts`、`pushSystems.ts`、`reports.ts`、`roots.ts`、`systemUsers.ts`、`tables.ts`、`upstreamSystems.ts`。其中 `commonCodes.ts` 仅保留为本地演示选项目录，不对应远程 `/api/common-codes` 请求。

门户统计、统一搜索和血缘分析的 mock 数据分别由对应前端 API 模块聚合或内置，不使用独立数据文件。

### 后端数据

`VITE_API_MODE=remote` 时，前端统一访问后端 `/api`。后端业务模块始终通过 Database Provider 和 database profile 读写数据，不使用本地 JSON mock；route 默认可达，数据库/驱动/凭据/外部集成 readiness 通过服务错误契约表达。前端 capability loader 的 `loadStatus` / `loadError` 只表示 capability HTTP 请求状态，不改变 registry module set。

Community/local 隔离运行支持 SQLite（`type: sqlite`），其基线由 `backend/schema` + Alembic + seed 流程维护；Community 正式部署推荐 PostgreSQL（`type: postgres`），MySQL 8.0 由独立 profile/driver 支持。部署可使用 PostgreSQL、MySQL、GaussDB/DWS，并按 `docs/pg/`、`docs/dws/` 的方言参考准备对应 profile 与外部依赖。Cloudflare D1 不在支持范围内。

静态 SQL 与调度配置的对账使用独立发布包，在血缘工作台查看授权摘要、目标上游和差异证据。[依赖对账指南](lineage-reconciliation.md)

## 血缘审计

血缘分析的「血缘审计」消费独立 p_audit_batch、p_audit_fact，按同一授权范围展示风险、处置和证据。[契约与使用说明](lineage-audit.md)
