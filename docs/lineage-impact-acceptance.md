# P2 下游影响分析验收记录

验收日期为 2026-12-02。任务见 [#721](https://github.com/0verme/data-asset-portal-community/issues/721)，总控见 [#705](https://github.com/0verme/data-asset-portal-community/issues/705)。[领域语义、关系来源、统计口径和权限契约](lineage-impact.md)。

## Review 修复复验

复验基线为主分支的 `3d7fbbb`（#722）。本地合并树同时包含 #725 的产品提交 `033b72c`、#723 的 `df35a50` 和 #724 的 `efc8a7b`。取证时 #723 和 #724 仍开放。

| 条件 | 真实接口和页面观测 |
| --- | --- |
| 65 个来源指标，目录预算 64，唯一报表只引用第 65 个指标 | 报表返回 `partial / null`，页面显示部分登记及横线。[截图](images/lineage-impact/review/partial-report.png) |
| 同一数据另外登记根表直接消费报表 | 报表返回 `partial / 1`，保留 `table/3 → report/RPT_RETAIL_DAILY` 和关系证据。[截图](images/lineage-impact/review/partial-direct.png) |
| 提高预算、隐藏指标、隐藏报表 | 读取完整时可列出第 65 个指标连接的报表。隐藏指标时仍显示已登记的直接报表；隐藏报表后其计数为 null。[浏览器实测响应](images/lineage-impact/review/review-remote.json) |
| 表节点预算用尽 | 真实 API 回归验证：已登记但未保留见证路径的消费资产标为 partial；通过已省略指标才能到达的报表计数保留未知。 |

重新生成的零售 Seed 有 38 条正式加工事实。Remote 默认表图为 explicit；浏览器在真实 SVG 曲线上点击后核验事实 ID 和程序，选中根表节点后从 Inspector 发起分析。四种视口均走通报表详情，另外验证了五类目录跳转和同页快速切根真实取消旧请求。Chromium 和 WebKit 对同一表对的多个程序事实、曲线点击与有界大图的 6 项检查均通过。

SQLite、PostgreSQL 18、MySQL 8.0 分别从最新主分支安装至 0017，再升级至 0018；在各自独立空库从零安装至 0018。两条路径均重复 apply / verify 成功。PostgreSQL、MySQL 的正式演示响应与 SQLite 一致。四方言离线基线和 88 项 DWS / GaussDB 相关迁移与安全测试通过，真实 DWS **NOT RUN**。组合树后端发现 1,546 项、通过并按环境跳过 30 项；前端类型检查、lint、601 项单测及 Remote 构建通过。

## 三项改动的集成范围

在独立工作树实合并 P2 功能、[P1c 演示事实 df35a50](https://github.com/0verme/data-asset-portal-community/pull/723) 和 [P1d Viewer efc8a7b](https://github.com/0verme/data-asset-portal-community/pull/724)。以合并后的演示 Seed 初始化临时 SQLite，启动 FastAPI 并提供 Remote 生产构建。下列图片、录屏和统计均来自运行中的组合版本。取证时 P1c 和 P1d 均尚待合并到 GitHub 主分支。P2 的独立分支不携带两项上游改动。

| 实际修改 | 接入位置 |
| --- | --- |
| 查询和授权 | `lineage_impact.py`、`lineage_impact_catalog.py`、typed DTO、现有 lineage router 和 persistent reader |
| 数据库 | 0018 增量迁移、SQLAlchemy 元数据、四方言 DDL 和 DWS 增量适配 |
| 工作台 | 独立 impact API client、hook、分析面板、局部样式及中英文。血缘页面只负责传入选中的表、快照并切换视图 |
| 文档与就绪度 | README、模块说明、工作台指南、API/RBAC 契约、官网功能描述 |
| 验证 | 真实导入与 HTTP 契约测试、有界读规模测试、浏览器验收脚本、截图和录屏 |

## 真实业务流程

在血缘工作台选择 `DWD_TRADE_ORDER`，发起分析，翻页并筛选报表，选择 `RPT_RETAIL_DAILY`，展开关系证据，定位传播路径并打开报表详情。浏览器核对了网络响应、图谱节点数和详情页实际呈现的报表编码。[四组原始结果](images/lineage-impact/remote.json) · [完整操作录屏，13.28 秒](images/lineage-impact/walkthrough.webm)。

快照 `demo-lineage-20261202-001` 中发现 **2 张直接表、4 张间接表，最远 2 跳**。分层为 DWM 2 张、DWS 4 张。消费登记分别发现 6 个指标、4 张报表、3 个推送作业、3 个 API。查询返回含根的 23 个节点及 22 个前驱步骤。这个演示快照证明局部加工事实；指标、报表和 API 仍有未绑定的目录来源，推送只采用显式登记。各数均描述本次可见、已发现结果。

| 视口 / 语言 / 外观 | 摘要及资产清单 | 影响图谱 | 选中路径 | 关系证据 |
| --- | --- | --- | --- | --- |
| 1920×1080 中文 / 浅色 Purple | [清单](images/lineage-impact/summary-1920.png) | [图谱](images/lineage-impact/graph-1920.png) | [路径](images/lineage-impact/path-1920.png) | [证据](images/lineage-impact/evidence-1920.png) |
| 2560×1440 English / 浅色 Green | [清单](images/lineage-impact/summary-2560.png) | [图谱](images/lineage-impact/graph-2560.png) | [路径](images/lineage-impact/path-2560.png) | [证据](images/lineage-impact/evidence-2560.png) |
| 1440×1024 English / 深色 Green | [清单](images/lineage-impact/summary-1440.png) | [图谱](images/lineage-impact/graph-1440.png) | [路径](images/lineage-impact/path-1440.png) | [证据](images/lineage-impact/evidence-1440.png) |
| 390×844 中文 / 深色 Purple | [清单](images/lineage-impact/summary-390.png) | [图谱](images/lineage-impact/graph-390.png) | [路径](images/lineage-impact/path-390.png) | [证据](images/lineage-impact/evidence-390.png) |

## 状态与事实回归

另一台隔离的 FastAPI + SQLite Remote 实例使用三组快照，分别是旧版关系、Toolkit 已配对 golden、独立合成业务事实。在该临时库切换 ACTIVE、调整菜单可见性和临时制造一次数据源异常，验证页面能随状态和重试更新。加载与旧请求失效测试仅延迟真实 HTTP 返回。[状态记录](images/lineage-impact/states/states.json)。

| 页面状态 | 实际证据 |
| --- | --- |
| 尚无可信下游事实 / 已验证终点 | [未验证](images/lineage-impact/states/unverified.png) · [已验证无下游](images/lineage-impact/states/no-downstream.png) |
| 正在读取 / 深度截断 | [加载](images/lineage-impact/states/loading.png) · [部分结果](images/lineage-impact/states/truncated.png) |
| 菜单权限受限 / 数据源故障 | [权限](images/lineage-impact/states/permission.png) · [查询失败](images/lineage-impact/states/service-error.png) |
| 快照变更 / 无 ACTIVE | [变更失效](images/lineage-impact/states/snapshot-changed.png) · [无快照](images/lineage-impact/states/no-active.png) |

[接口回归](../backend/tests/test_lineage_impact.py)覆盖共享 JOB 的 A→X、B→Y、菱形与多路径去重、最短距离、多程序、环、自引用、同名异 schema、环境和来源隔离、unknown 置信度、已验证终点、旧 V1、根缺失、权限裁剪及并发发布。消费关系使用真实登记 ID，包含直接和经指标的报表引用、重复引用、来源缺失、名称相似和隐藏中间资产。

## 规模与实际读取

SQLite 的 ACTIVE 快照含 8,009 个节点和 8,008 条边，包含 4,000 扇出和独立的 4,000 跳长链。执行 ANALYZE 后每根运行五次，depth=2、maxNodes=10。SQL 次数与返回行按 reader 调用记录，另对同一批 SQL 启用 SQLite CLI `.scanstats on` 检查索引实际访问量。耗时为本机领域服务调用，含目录消费查询。[可重跑的规模测试](../backend/tests/test_lineage_impact_scale.py)。

| 根及形状 | 返回图节点（含根） | SQL 次数 | SQL 返回行 / 其中正式边 | 中位 / 最大耗时 |
| --- | ---: | ---: | ---: | ---: |
| 3，含环、菱形、消费登记 | 10 | 16 | 38 / 7 | 12.17 / 15.02 ms |
| T0，星形 | 10 | 8 | 174 / 161 | 6.03 / 7.75 ms |
| T4001，长链 | 3 | 10 | 16 / 3 | 7.50 / 10.30 ms |

星形读取 160 条边及 1 条边界探针，报告 edgeBudget 和 maxNodes。新增 `idx_p_lineage_impact_source` 后，正式事实索引扫描访问 161 项，两次缺少匹配登记的指标、推送查询各访问 0 项；旧索引下后两项各访问 4,000 项。长链准确报告深度截断。工作台在服务端限定的结果内分页，录屏实际操作了下一页、筛选、路径和详情跳转。

## 数据库与持续集成

| 环境 | 验证范围 |
| --- | --- |
| SQLite | 真实迁移、正式事实发布、HTTP 契约、演示 Seed、Remote UI、查询计划及实际读取 |
| PostgreSQL 18、MySQL 8.0 | 隔离实例完成迁移、0017 → 0018 增量升级及结构核对；同一合成根均返回直接 2、间接 1、最远 2 跳，指标 2、报表 3、推送 1、API 2 |
| DWS / GaussDB 兼容 | 离线基线、JDBC 占位符 SQL 编译、增量 revision 及迁移安全测试通过。真实 DWS 实例 **NOT RUN** |
| 前端与浏览器 | 类型检查、lint、单元测试、生产构建；既有 Chromium/WebKit Remote UX 34 项通过，三方集成树的 Viewer 指针交互 6 项通过 |
| 后端与仓库门禁 | 完整后端发现测试；Python、数据库、迁移、前端、浏览器和仓库规则的逐项结果见 [PR #725 Checks](https://github.com/0verme/data-asset-portal-community/pull/725/checks) |
