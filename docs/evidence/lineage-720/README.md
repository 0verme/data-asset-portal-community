# DAP 内置 Viewer 同步与 Remote 验收

DAP 基线为 `8ef90b6ca1c9ac419ca9121a06bc69195e954771`，上游固定为 [3fa12180f99f03c6cf2695cf11f99dff34d60c40](https://github.com/0verme/lineage-viewer/tree/3fa12180f99f03c6cf2695cf11f99dff34d60c40)。三个包继续用 lockfile 中的本地 workspace 链接和兼容版本 1.1.0。来源版本以此 SHA 及下表为准。

| 层 | 原基线已有 | 本次同步或保留的差异 |
| --- | --- | --- |
| `lineage-viewer` | #712 已取 #10 的卡片、图标、字段排版、长名称、主题样式。公共 Graph Schema 1.0 的源码与固定 SHA 一致 | 取 #13 的独立命中层、实线优先、指针捕获、累计拖动阈值。补齐触控全名、箭头、关系与标签高亮、#14 的视口 getter 和事件。保留 DAP 的窄屏 fit 与小于 0.1 的大图缩放。DAP 增加按稳定 ID 同步高亮，以及同端点多事实的独立连线位置 |
| `@lineage-viewer/react` | 源码与上游逐文件相同。已有节点、字段、边回调及销毁清理 | 使用现有 `onEdgeSelect` 与 `getElement()`。宿主移除重复的 resize/fit，内核在初次布局时适配，手动平移缩放后按同一图中心调整 |
| `@lineage-viewer/domain-adapter` | 源码与上游逐文件相同。已传递端点、关系 ID、类型及证据元数据 | DAP 局部适配使用真实事实 ID 作图形 label。Schema 1.0 将 label 纳入边去重键，能保留同一对表的不同程序。画布默认隐藏边标签，证据面板显示 API 的原始 kind 与 ID |
| DAP 宿主 | #710/#712 全宽工作台、方向/深度、搜索、根邻域、全屏、节点详情、目录鉴权和主题 | 参考 #14 的端点跳转与节点/关系切换。SVG 和键盘入口共用当前有界结果中的证据。程序、摘要和置信度均从同一条 API 记录读取，沿查询方向高亮节点；全局 Green/Purple 和 Light/Dark token 继续驱动画布 |
| 上游站点与可选动效 | 上游 #8 提供逐跳动画，#14 的 Workbench 提供本地图统计、字段检索及 Playground | DAP 使用自己的有界搜索、权限及资产路由。此构建只取静态渲染和交互代码，没有打包 flight/particle 控制器、官网统计或 Demo 数据源 |

三个包都保留 Apache-2.0 LICENSE 和 NOTICE。核心包保留固定提交的完整 NOTICE，含既有样式涉及的 Magpie MIT 版权与授权文本。React 和 domain-adapter 的 runtime 源码未变。上游标明静态卡片和图标为原创，Magpie 路由界面为视觉参考。

## 零售快照与真实指针

基线和改造后均连接按仓库迁移并初始化的独立 SQLite 与 FastAPI，使用游客身份、相同零售快照 `demo-lineage-20261125-001`。销售汇总根的详图取双向两层，返回 10 个节点与 10 条边。页面实际请求包含 `maxNodes=100`。基线对第一条曲线的真实点击发出 0 个关系事件，面板保持收起。改造后，同一条线的点击打开订单头到订单明细中间表的公开证据。

在 1920 × 1080 的页面点击 (634, 599)，该像素同时位于关系 15 的实线与关系 16 的透明命中区。原生点击仅发出一次关系 15 的事件，详情稳定 ID、源端及目标端均与 API 相符。[实际坐标与事件记录](retail-pointer.json)

| 视口 | 展开详情的画布宽度 | 浅紫、深紫、浅绿、深绿 | 实际页面 |
| --- | ---: | --- | --- |
| 1920 × 1080 | 1212 px | 4/4 | [改造前](../../images/lineage-720/before.png) · [改造后](../../images/lineage-720/after-1920.png) |
| 2560 × 1440 | 1824 px | 4/4 | [中文、深紫](../../images/lineage-720/after-2560.png) |
| 1440 × 1024 | 832 px | 4/4 | [英文、深绿](../../images/lineage-720/after-1440.png) |
| 390 × 844 | 364 px | 4/4 | [手机图谱与详情](../../images/lineage-720/after-390.png) |

矩阵用 Chromium、DPR 1 运行 Remote 生产构建。每项均检查页面与详情横向溢出、SVG 明暗模式、选中边实际颜色、单次事件、端点及证据摘要。手机以浏览器视口模拟，从默认资产清单切换到图谱。

## 自动回归与复跑

CI 浏览器 Lane B 启动独占临时数据库与本地 DAP 后端，导入 #711 的合成 golden，并附加另一条同端点程序事实和独立的高扇出根。Playwright 通过页面真实指针检查两条事实、透明区域、24 px/32 步慢拖、缩放平移后的点击、视口事件、键盘取证和端点跳转。高扇出根验证 100 节点上限与截断提示。字段目前仅在同一安装包的独立组件实例中验证，使用交叉字段线覆盖相邻透明区域、字段与节点事件隔离。[Chromium 与 WebKit 的实际平行边事件](parallel-facts.json)

在安装了 backend/requirements.txt 的 Python 环境中，从 frontend 目录运行以下命令。

```sh
npm ci
npm run build:lineage
npm run verify:lineage-packages
npm run typecheck
npm run lint
npm test
VITE_API_MODE=remote npm run build:frontend
npx playwright install chromium webkit
DAP_LINEAGE_REMOTE_E2E=1 DAP_KUMO_TEST_OUTPUT="$(mktemp -d)" npm run test:browser -- e2e/lineage-pointer.spec.ts
```

后端另跑 `test_lineage_persistent_read` 的 20,000 节点 / 50,000 边数据库读取预算，以及 `examples.metadata_ingestion.verify_toolkit_facts` 的 #711 稳定身份、配对、多程序与置信度回放。并行分工见 [P2 文件归属](https://github.com/0verme/data-asset-portal-community/issues/721#issuecomment-7331984967)。

## 下一次同步

1. 将待评审的上游 SHA 检出到独立目录。分别比较其 src、packages/react/src、packages/domain-adapter/src 与本仓对应目录，单独核对 src/schema、公共类型、LICENSE、NOTICE 和 npm pack 的入口。
2. 对照上表移植通用改动。复核 DAP 的事实 label、平行端口、`inspectEdgeById`、极小缩放、实际主题 token 及后端证据来源；上游新增事件优先使用已有 React 生命周期与公共入口。
3. 保留 workspace 的精确版本和本地解析，重新构建后运行上述测试及工作台既有回归。用同一快照对照新旧页面与事件，更新本表的固定 SHA、差异和验收记录。
