# 血缘探索工作台验收

## Public Demo 首次进入

Public Demo 使用 Seed V5 的 ACTIVE 快照 `demo-lineage-20261202-001`。用户从主导航或无血缘参数的 `/lineage` 首次进入时，显示全渠道销售汇总日表的作业详图，方向为上下游，查询三层。选定后，URL 记录实际根表、视图、方向及层级。切换推荐资产使用当前已应用的查询条件。显式血缘参数、普通数据库 profile 和缺失推荐根均按常规血缘查询规则处理。

前端在首次进入时通过 `GET /api/lineage/initial-view?useShowcaseDefault=true` 请求演示默认值。后端在已有 `public_demo` profile 下，从同一 ACTIVE 快照核对推荐表并返回 `bootstrap.recommendedAssets`。应用推荐默认时，响应同时返回实际层级 `appliedDepth`。旧客户端省略此参数时仍能沿用常规默认根。推荐资产详图使用 Viewer 1.4.0 的纵向布局，以便在桌面首屏同时阅读上游输入、下游报表和小地图。

| 场景 | 入口 | 查询结果（节点 / 关系） |
| --- | --- | --- |
| 综合 | `DWS_TRADE_SALES_STAT_1D` 全渠道销售汇总日表 | 作业详图、上下游三层 · 16 / 17 |
| 多源加工 | `DWS_MARKETING_CONVERSION_STAT_1D` 营销转化统计日表 | 作业详图、上下游三层 · 18 / 18 |
| 会员 | `DWS_MEMBER_ACTIVITY_STAT_1D` 会员活跃统计日表 | 作业详图、上下游三层 · 15 / 15 |
| 基础 | `DWM_FULFILLMENT_DELIVERY_1D` 履约时效日统计表 | 表级简图、上下游两层 · 4 / 3 |
| 门店 | `DWS_STORE_TARGET_PROGRESS_1D` 门店目标达成进度日表 | 作业详图、上下游三层 · 9 / 8 |
| 库存 | 搜索 `DWS_INVENTORY_STOCK_SNAP_DD` 仓店库存快照日表 | 表级简图、上游两层 · 5 / 4 |
| 治理 | 从销售根进入下游影响分析，从工作台进入依赖对账、血缘审计和解析覆盖 | 同一演示数据库中的目录登记和已发布治理快照 |

[隔离 Remote 首屏实图](images/readme/lineage-jobs.png) · [公网发布与回滚流程](../deploy/demo/README.md)

零售演示作业卡和图像导出使用[合成种子中的业务名称](../demo/datasets/lineage.json)及英文展示名，不在副标题重复内部作业键。同图重名的作业以数仓层次区分，没有业务名称的作业保留技术名称。Remote 查询仍使用节点详情中的原始作业键，例如 `FIXTURE_BUILD_DWS_TRADE_SALES_STAT_1D`。审计清单也显示已知演示作业的业务名；原始标识保留在证据详情及来源范围，搜索参数、处置状态和快照标识不变。

## 工作台原版验收

基线 `b6a8842`，Chromium / Chrome，DPR 1。两个版本使用同一隔离 SQLite、Remote API、访客身份和默认双向两层查询。测量 CSS 像素和所有节点表面是否完全落在 Viewer 内；面积按取整前的 DOMRect 计算。宽屏使用紫色浅色中文，1440 使用绿色深色英文，手机使用紫色浅色中文，默认显示可读资产清单，点「查看图谱」后测量画布。

|视口|工作区宽（前 → 后）|画布（前 → 后）|面积 px²（前 → 后）|可见节点（前 → 后）|详情展开后画布|实测截图|
|---|---:|---|---:|---|---|---|
|1920×1080|1320 → 1676|890×670 → 1602×730|595938 → 1169460|3/4 → 4/4|1201×730，4/4|[前](images/lineage-708/before-1920.png) · [后](images/lineage-708/after-1920.png) · [展开](images/lineage-708/inspector.png)|
|2560×1440|1320 → 2316|890×720 → 2242×1090|640800 → 2443780|3/4 → 4/4|1810×1090，4/4|[前](images/lineage-708/before-2560.png) · [后](images/lineage-708/after-2560.png)|
|1440×1024|1196 → 1196|766×635 → 1122×674|486314 → 756228|3/4 → 4/4|818×674，4/4|[前](images/lineage-708/before-1440.png) · [后](images/lineage-708/after-1440.png)|
|390×844|390 → 390|364×439 → 364×439|159751 → 159751|3/4 → 4/4|364×439，面板在下方|[前](images/lineage-708/before-390.png) · [默认清单](images/lineage-708/after-mobile-list.png) · [图谱](images/lineage-708/after-390.png)|

## Remote 核验

使用新的 SQLite profile 执行仓库 schema migration 和 demo/seed_sqlite.py，启动 FastAPI 和 VITE_API_MODE=remote 前端。沿用新版零售种子。游客读取、演示管理员登录及登录后详图均通过；目录和就绪度均来自同一数据库。

|读取入口|隔离环境返回值|
|---|---|
|快照记录 / initial-view.bootstrap|ACTIVE，demo-lineage-20261125-001，67 节点、79 关系|
|initial-view 默认子图|DWM_FULFILLMENT_DELIVERY_1D，4 节点、3 关系；履约时效日统计表，Schema dwm，分层 DWM|
|assets/tables 分页 / 当前根详情|目录共 30 张数仓表，根表资产 ID 16；浏览器通过目录按钮进入该表详情|
|portal/readiness?module=lineage|lineage_snapshot_coverage，30 / 30，100%|
|销售汇总根，detail，both，depth=3，maxNodes=100|12 节点、13 关系；含销售额 ORD00001、零售经营日报 RPT_RETAIL_DAILY、推送 JOB_BI_01。销售额证据可展开查看|
|浏览器操作|中文侧栏搜索、图树选中、缩放与适配、全屏进退、展开关系证据、Escape 关闭并返回焦点|

![销售汇总表与关联证据](images/demo-lineage.png)

## 与 P0 和其他工作项的衔接

- 实际操作 P0 的节点面板、缩放、方向、深度、程序视图。P0 检查脚本在程序关系线点击时超时，生产入口通过关系列表查看。Viewer #11 已由上游 PR #13 修复（1cf9adf）；上游交接指定后续独立消费 PR，本次保留可操作清单。
- 保留正式服务选出的默认根及现有有界资产树。原型默认销售汇总根、程序 fixture、统计数字及后续治理入口只用于设计验证。技术标识折叠，窄屏默认显示可切换的资产清单，使用顺排详情和子图资产选择器，以便读全长名称。
- 静态节点卡片、字段排版、主题取自 Viewer #9 对应合并提交 13425d1537e216d977de15de56111b1ee03efd9a。保留 DAP 已内置的 1.1.0 workspace、视口控制和 React 生命周期，按上游签名调整 NodeRenderer 调用和渲染缓存。没有新增 SVG 事件逻辑。未发布包。
- #707 继续负责身份、置信度、持久化与表级事实配对。此处只呈现查询返回的关系，旧快照及共享程序的事实准确性需随后跨仓联调。当前零售快照没有程序节点，程序视图控件另用显式 Mock 回归。
- 390 为浏览器模拟视口。移动真机与人工读屏未测。

#707 的实现位于 DAP PR #711 和 Toolkit PR #170。与 DAP dec5ec7 进行临时合并树检查，在组合后的实际浏览器页面，旧包默认表图为 1 节点、0 关系，显示 unverified 提示及无法验证的直接上下游数；详图可查看 7 节点、6 条关系。中英文提示和原 confidence、viaJobs 展示路径均保留。合并 #711 后，旧包表图需切换详图核对记录，本页表格描述的是上述固定基线。

快速切换使用真实 Remote 响应延迟复现：切换至销售汇总根后，在响应返回前浏览器后退至履约根。页面使旧请求失效，响应结束后 URL、根节点和统计均保持履约查询。此路径加入 Chromium / WebKit 回归。Remote 销售根详图 depth=5、maxNodes=2 返回 2 节点、1 关系和 truncated=true。

## P1c 零售 Seed 与 Remote 复核

运行 Community Demo 后，启动日志中的 **Retail lineage** 链接打开 `/lineage?rootId=DWM_TRADE_ORDER_DETAIL_DI`。从「零售订单明细中间表」可看到统一订单、订单商品行两个直接上游，以及销售汇总、订单明细集市和营销转化三个下游。已有书签继续使用原表编码。无参数入口由通用查询服务选择「履约时效日统计表」。

### 快照与查询边界

隔离环境使用基线 `8ef90b6` 的 FastAPI、SQLite 及 Remote 前端。从旧 Seed 实际装载并升级，两次读取均为访客、上下游、两层、最多 100 个节点。

| 统计范围 | 旧 Seed | 新 Seed |
| --- | --- | --- |
| manifest / 快照 | 4 / `demo-lineage-20261125-001` | 5 / `demo-lineage-20261202-001` |
| 生成时间 | 2026-11-25T02:30:00+08:00 | 2026-12-02T02:30:00+08:00 |
| 全量节点 | 67，含 38 表、16 指标、8 报表、5 推送 | 97，原有节点加 30 个合成加工程序 |
| 全量关系 | 79，含 38 条旧 table、18 指标、18 报表、5 推送 | 147，含 38 条正式事实、38 条读、30 条写、18 指标、18 报表、5 推送 |
| 无参数表图 | 1 节点 / 0 边，unverified | 4 / 3，explicit |
| 同一履约根详图 | 7 / 6 | 10 / 9 |
| 订单演示根表图 | 1 / 0，unverified | 8 / 8，explicit |
| 订单演示根详图 | — | 23 / 26 |

新快照的 38 张表均有中文显示名、Schema 和分层，其中 30 张数仓表与目录逐条核对，另外 8 张为来源表。`portal/readiness?module=lineage` 返回 30 / 30，100%。P0 在另一部署版本读取的 7 月快照仅作为历史记录。

### 归因与消费关系

[零售关系源](../demo/datasets/lineage.json)逐行维护原有加工说明、两端表编码和虚构程序。一个程序可接收多个输入。事实键由环境 `RETAIL_DEMO`、来源 `retail-fixture`、关系类型、源表、程序 ID 和目标表计算 SHA-256。程序和事实键独立于批次和显示名。每条事实的 `evidence.type` 为 `business_fact_program`，`evidence.sourceRecordId` 指向同快照 task。归因来自手工编写的合成 fixture，所有关系均为 `unknown` 置信度。表图逐源查询得到的 38 个三元组与输入相等。详图的读写半边直接取自这些三元组，重复读写去重。

| 目录对象 | 核验结果 |
| --- | --- |
| 指标 | 16 项，18 对来源表与指标引用均与含字段 ID 的目录来源匹配。 |
| 报表 | 8 份，18 对指标消费与详图一致。另有 16 对报表关联表记录保留在目录。 |
| API | 10 项、24 对有类型引用（15 表、9 指标），均可解析到目录。 |
| 推送 | 6 个目录作业，5 条已声明消费边与作业源路径匹配。暂停作业保留原状态。 |
| 字段映射 | 8 个映射目标均有相应来源表事实，48 条映射均绑定到目录目标字段并保留原规则。 |

### Seed 与重置

SQLite seeder 和 PostgreSQL / DWS 渲染器共享 DTO 与 Metadata Ingestion 的语义预检。两种装载都在事务内发布，首次发布保留两份已知旧版本中实际存在的零售历史快照。重复装载相同内容保持原状态，尝试覆盖同身份异内容或首次替换其他来源的 ACTIVE 会中止。本地 SQLite 已核对旧版升级、重复 Seed、注入失败回滚及两次重建。PostgreSQL 18 已实际执行渲染 SQL 并重放，通过 FastAPI 核对。MySQL 8 沿用 Metadata Ingestion，已对同一零售契约实际执行预检、导入、重放和读取；仓库的整库零售 Seed 提供 SQLite 和 PostgreSQL / DWS 入口。DWS 本轮验证为 SQL 渲染。

自然重置使用执行当时的 checkout。若已包含本 PR，重建后的 ACTIVE 预期为上述 manifest 5 快照，随后匿名 API 可见 97 节点、147 关系及显式表图。公网实际切换时间与结果应在该次自然重置后读取确认。

### 实际浏览器截图

Chrome，DPR 1，本地 FastAPI + SQLite + Remote 构建，访客。订单表图为两层，详图为一层，展开订单加工程序以显示证据及其两读一写。无参数入口另见[履约表图](images/lineage-719/default-1920.png)。

| CSS 视口 | 订单业务表图 | 表—程序详图 |
| --- | --- | --- |
| 1920 × 1080 | [8 节点 / 8 边](images/lineage-719/table-1920.png) | [10 节点 / 9 边](images/lineage-719/detail-1920.png) |
| 2560 × 1440 | [展开业务事实证据](images/lineage-719/table-2560.png) | [展开程序归因](images/lineage-719/detail-2560.png) |
| 1440 × 1024 | [表图](images/lineage-719/table-1440.png) | [详图](images/lineage-719/detail-1440.png) |

根表和节点详情可进入[下游影响分析](lineage-impact.md)，其查询预算、路径和统计独立于当前探索子图。

静态 SQL 与调度配置的对账使用独立发布包，在血缘工作台查看授权摘要、目标上游和差异证据。[依赖对账指南](lineage-reconciliation.md)

## 血缘审计

通过血缘工作模式切换进入审计清单。可筛选程序、目标和风险，核验策略与批次，并定位已绑定节点。[契约与使用说明](lineage-audit.md)

### 小地图、路径追踪和图片导出

画布右下角的小地图可以点击或拖动定位。聚焦小地图后，方向键平移、加减键缩放、Home 适配画布，Esc 收起。手机默认收起。

在表级事实图或作业详图中选择节点，点击「追踪路径」沿当前查询方向逐跳查看已加载关系。可停止或重播。系统减少动态效果或图谱超过动效预算时沿用静态高亮。缩小时自动收起副标题和关系标签，放大后恢复。

「导出」保存已加载图谱的 SVG 或 1 倍 PNG，包括画布外的已加载节点、关系样式与当前选择。文件名中的 truncated 表示查询已截断。PNG 超出尺寸限制时可选择 SVG。影响图及对账图支持下载，其中目录登记、SQL 和调度差异仍按各自业务口径解释。
