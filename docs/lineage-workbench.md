# 血缘探索工作台验收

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

根表和节点详情可进入[下游影响分析](lineage-impact.md)，其查询预算、路径和统计独立于当前探索子图。
