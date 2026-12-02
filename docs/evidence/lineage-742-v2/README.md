# #742 V2 宿主接入与验收

基线 dae763a574d774491642b69512cacd56f5e8e8df，含 #752 和 #753。核心、React、domain-adapter 均精确锁定 1.4.0。沿用 [V0/V1 差异、npm 分发及三浏览器记录](../lineage-742/README.md)。上游 tag 对应 4faf0690d31645193341670ee2e155b43ca2729f。

## 公共契约

| 能力 | 发布入口与默认行为 | DAP 的职责与边界 |
|---|---|---|
| 小地图 | 核心子路径 lineage-viewer/minimap 导出 mountMiniMap(container, viewer, options)。React ref 的 getElement() 提供实例。宽屏默认展开，≤760px 收起，方向键平移、加减缩放、Home 适配、Esc 收起。 | 右下角宿主、语言与颜色 token。每次挂载对应 destroy()，场景和视口同步由上游处理。 |
| 喜鹊追踪 | getElement().setOptions({flowAnimation:"selection", flowAnimationStyle:"flight"}) 在当前选择上启动，默认 off。stopFlowAnimation()、replayFlowAnimation() 和 lineage-flow-status 公开。 | 用户从节点启动，沿当前方向，切换时取消。保留上游 reduced-motion、几何与资源预算降级。仅表达当前加载范围。 |
| 语义缩放 | Wrapper options.semanticZoom，默认 false。默认 far 0.32、near 0.75、滞回 0.05，直接消费相机比例。 | 启用后远景收起副标题、图标和关系标签，中景收起关系标签，近景恢复。表和作业均有标题，无需字段。 |
| 导出 | getElement().exportSvg / exportPng 返回 Blob。viewport 为默认，scene 为当前加载投影，local 依赖局部分析。PNG 默认 1 倍，可选 2/3 倍，getExportSize 提供预算。每边 ≤8192、总像素 ≤16777216。 | 产品入口导出已加载 scene，保留选择和边样式，当前主题，PNG 1 倍。文件标识资产、模式、范围和时间。导出期间快照归属调用时的实例，下载 URL 用后释放。 |

核心 exports 另含根入口、define 和 package.json，两个封装均发布根入口和 package.json。React ref 管理元素创建和销毁。参见上游[生产集成](https://github.com/0verme/lineage-viewer/blob/v1.4.0/docs/production-integration.md)、[公共 API](https://github.com/0verme/lineage-viewer/blob/v1.4.0/docs/public-api.md)、[导出契约](https://github.com/0verme/lineage-viewer/blob/v1.4.0/docs/export.md)及[生产宿主示例](https://github.com/0verme/lineage-viewer/tree/v1.4.0/examples/production-host-min)。

## 模式适用范围

| 模式 | 小地图 | 喜鹊 | 语义缩放 | SVG / PNG |
|---|---|---|---|---|
| 表级、作业详图 | 有 | 有，从所选节点沿查询方向 | 有 | 已加载图 |
| 高扇出 | 有 | 同上，受上游预算限制 | 有，沿用低倍率 fit | 已加载图，PNG 受像素限制 |
| P2 影响图 / 见证路径 | 有 | 隐藏，权威结果包含目录登记与见证关系 | 有 | 当前影响图或路径 |
| P3 对账 | 有 | 隐藏，区分 SQL_ONLY、SCHEDULE_ONLY、MATCH、SUPPRESSED | 有 | 当前对账图 |
| P2 清单、P4a 审计、P4b 覆盖率、移动清单 | 无画布 | 无 | 无 | 无 |

现有画布上方已有缩放、定位、适配，新增追踪和下载复用该行。详情与全屏仍在卡片标题处，移动端仍可使用资产清单。字段折叠和 Viewer 局部分析进入 Backlog。DAP 负责事实、权限、查询与证据，上游提供相机、渲染、动效及图片编码。

## Seed V5 与浏览器结果

独立 SQLite 由正式迁移链建立至 0021，执行 #753 的 seed_sqlite.py --with-governance，再连接 FastAPI 与 Remote 生产构建。快照 demo-lineage-20261202-001 共 97 个节点、147 条边，其中有 30 个加工任务及 38 条 business_fact_v1。P2 订单表直接影响 2、间接影响 4；P3 的零售对账包有 29 条 SQL 实际依赖，MATCH 4、SQL_ONLY 25、SCHEDULE_ONLY 1，另有 SUPPRESSED 9、SELF_REFERENCE 1；P4a 的 8 条审计事实中 2 条已接受；P4b 的正式发布包结果为 28.57%。另在此隔离实例回放不同观察分母、缺失分母、网络失败与恢复。P2/P3/P4 查询契约、授权入口及数据表未改动。[四视口业务读数](governance.json)

| 实测组合 | 环境与结果 |
|---|---|
| [Chromium](remote.json)、[WebKit](webkit.json)、[Firefox](firefox.json) | 每个引擎实际运行 390×844、1440×1024、1920×1080、2560×1440。检查主题、语言及品牌的生效属性、图谱加载、键盘定位、追踪及两类下载，四档均无页面水平溢出。Chromium/WebKit 使用 macOS，Firefox 使用 Linux Playwright 服务。 |
| [1440 改造前](V1-1440.png) · [改造后](V2-1440.png) | 英文，浅色蓝色主题。 |
| [390 改造前](V1-390.png) · [改造后](V2-390.png) | 中文，深色橙色主题。由默认资产清单切至画布，小地图收起。 |
| [小地图与喜鹊实录](minimap-flight.webm) | 1920 中文深色页面，追踪中可继续缩放并适配图谱。 |
| [实际 SVG](lineage-DWD_TRADE_ORDER-table-loaded-2026-12-02T15-17-44.393Z.svg) · [实际 PNG](lineage-DWD_TRADE_ORDER-table-loaded-2026-12-02T15-17-44.505Z.png) | 真实订单表已加载的下游子图。SVG 以有向路径和节点标签表示图谱；不序列化原始证据元数据。 |
| [同页双实例及语义缩放](isolation.json) | 同一页挂载两个 DAP 画布，操作第二个小地图，首实例相机保持一致；卸载第二个后保留一份小地图。0.11 与 1.32 倍之间节点副标题切换，节点几何和选择 ID 一致。两次下载期间附加 API 请求为 0。作业详图实际进入播放状态。 |

使用独立的持久化边界夹具补测平行边、100 节点上限及低于 0.1 倍的 fit、方向和证据，以及四种 P3 类别的 SVG/PNG。逐项将带箭头的 SVG 路径与对应屏幕曲线、颜色和虚线比较；将实际 PNG 解码成 RGBA 后与同一 SVG 的栅格结果逐通道比较。确认公开关系证据的 provenance 为空。自动化入口见 [pointer](../../../frontend/e2e/lineage-pointer.spec.ts) 和 [reconciliation](../../../frontend/e2e/lineage-reconciliation.spec.ts)。

## V1 / V2 性能

同一 FastAPI、SQLite、7 节点 6 边订单图，两份生产构建。首次可用时间从页面导航起点至第一个 lineage-ready，包括窄屏切换到图谱。每个组合各测一次；缩放取 20 次缩放后等待一帧的中间值。下载耗时含菜单点击和浏览器下载事件。Firefox 远程文件传输计入下载时间。[Chromium 原始测量](remote.json)

| 视口 | V1 / V2 首次可用 ms | V1 / V2 fit | V1 / V2 缩放帧 ms | V2 SVG / PNG 下载 ms |
|---|---:|---:|---:|---:|
| 1440 | 217.8 / 135.7 | 1.101 / 1.101 | 16.9 / 16.7 | 67 / 86 |
| 1920 | 140.0 / 147.0 | 1.522 / 1.522 | 16.9 / 17.0 | 66 / 90 |
| 2560 | 125.7 / 120.4 | 2.235 / 2.235 | 17.0 / 16.7 | 61 / 86 |
| 390 | 219.4 / 169.3 | 0.320 / 0.320 | 17.0 / 17.1 | 59 / 85 |

1440 视口下，连续拖动画布 12 步的每步输入与相机读取中位耗时 V1 16.4 ms、V2 16.7 ms。小地图从按下到四步拖动并读回相机为 73.8 ms。视口框与真实相机偏移、缩放、画布尺寸匹配；全屏后的 Home 与退出经过实测。两版各切换清单、画布八轮，Chromium GC 后均仅剩 1 个 Viewer 实例，均连接至文档。直接调用上游 SVG / PNG 的耗时为 V1 8.7 / 10.1 ms、V2 3.4 / 13.1 ms。[输入、导出及实例测量](performance.json)

另用独立合成高扇出根运行 5 组冷浏览器上下文，100 个节点 / 99 条边的首次可用时间中位数为 V1 182.8 ms、V2 189.1 ms，两版 fit 同为 0.060612。V2 导出 99 条 SVG 有向曲线，文件标记 truncated。664×10336 的 PNG 在分配前被预算拒绝，动效降级为静态高亮。缺少独立业务名称的表或作业以物理名称作为主标题，远景保留节点识别；重复副标题收起。[边界夹具原始测量](bounded.json)

Vite 报告的血缘延迟加载 JS 从 145.81 kB 增至 154.75 kB，gzip 从 43.35 增至 46.31 kB。主 JS gzip 从 429.36 增至 429.67 kB。数值限于上述设备、图谱及样本。

生产数据库、生产 DWS、生产采集、日批及公网重置后的状态继续由独立验收处理。软著可描述 DAP 工作台的范围控制、授权证据、业务模式及宿主操作，并注明通用渲染与导出来自上游。字段级生产血缘、字段折叠及局部分析继续延期。
