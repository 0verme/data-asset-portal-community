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
