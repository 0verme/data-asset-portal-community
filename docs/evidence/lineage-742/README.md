# Viewer 1.4.0 宿主迁移验收

DAP 基线为 `87293a630cc41ae2fbcb225a0d1c39b9d7ab0f04`。#738、#739、#740、#748、#749、#750 已合并。P4a、P4b 的 PR HEAD 分别为 `d7bf96dd48e653b1405726d822b17a657888ea32`、`17334be15f62f8b88a5a7d72db88f9b33127b0e0`。从该基线分别建立旧版和迁移 worktree，取证仅使用公开 Demo 夹具。[基线 CI](https://github.com/0verme/data-asset-portal-community/actions/runs/46883803564)

## V0 差异审计

逐文件对比覆盖三个 workspace 的全部 97 个受控文件。核心对照上游仓库根，封装分别对照 `packages/react`、`packages/domain-adapter`。同时回看 #724 使用的 `3fa12180f99f03c6cf2695cf11f99dff34d60c40`，区分本地修改和上游后续演进。1.4.0 带注释标签对象为 `68be945fc9756b29e1182f4a8b4bf87c4f2700e1`，发布提交为 `4faf0690d31645193341670ee2e155b43ca2729f`。三份官方 tarball 的 134 + 4 + 4 个 dist 文件与本地上游构建逐字节一致，构建 checkout 与发布提交的三包源码及构建配置一致。三个 LICENSE、NOTICE 分别比对发布源码。[逐文件处置](workspace-audit.tsv) · [上游历史同步依据](../lineage-720/README.md) · [正式集成指南](https://github.com/0verme/lineage-viewer/blob/v1.4.0/docs/production-integration.md)

| 处置 | 本地内容及去向 |
| --- | --- |
| 上游已覆盖 | core 的节点卡片、长名、箭头、字段/节点事件、SVG 命中层、拖动阈值、viewport 事件，继续通过发布包消费。#26 提供稳定 ID 检查、清除和定位，#27 在端点、类型和标签全相同的情况下保留多条事实及独立端口，#28 保留小于 0.1 的 fit 和后续增量缩放。#22 已在 1.3.1 提供样式 part 和导出保真。 |
| 上游已覆盖 | React ref 与事件生命周期由官方封装负责。domain-adapter 的源码与正式版相同，元数据、边 ID 和邻域计算直接复用。#29 的 MiniMap 子路径在独立安装中可导入。 |
| DAP 宿主保留 | lineageAdapter 负责 table/task/push_job 映射、schema、layer 和双语卡片文本。LineageCanvas 负责工具栏、根邻域、选中和主题，证据只接受业务 edge.id。LineagePage、API/DTO、权限与脱敏、工作台、P2、P3、P4a、P4b、业务 fixtures 及 Remote 专项均保留。 |
| 待上游修复 | 此次产品场景未发现仍需维护本地通用补丁的问题。 |
| 退役 | 本地包脚本、示例、Worker 与 ASSETS 绑定、workspace 软链、源码编译/类型检查/私有入口验证、CI 重建和 Demo 启动前构建。用正式 fit、zoom、pan 和 100 节点 Remote 测试承接原私有数学模块的宿主契约。Vite 未设置 Viewer 源码别名，其配置和 demo 目录白名单仍有宿主用途。 |
| 退役 | 为防去重而把事实 ID 写进 label 的兼容措施。宿主现在传业务种类作为 label。程序详情、图线点击和键盘证据选择继续使用事实 ID。 |

## V1 分发

三个直接依赖精确为 1.4.0。干净 checkout 在 macOS arm64、Node 24.22.3、npm 11.19.1 上以空缓存执行官方 Registry 的 npm ci，逐包检查实际 manifest、resolved、SHA-512、真实路径与文件类型。从两个封装分别解析 core，均指向根 node_modules 的同一文件。官方 core manifest 自带的上游 workspaces 元数据不会产生宿主工作区。随后仅使用这份缓存运行 npm ci --offline --include=dev 和默认 Remote 构建，离线提供已核验的 DAP_RELEASE_TAG=v0.2.9。React 19.3.1、TypeScript 6.0.3、Vite 8.4.0。[安装树](npm-ls.txt) · [发布地址、完整性、exports、peers 和解析路径](registry.json) · [内网交付](../../../DEPLOYMENT.md)

## 宿主回归

| 场景 | 基线与 1.4.0 实测 |
| --- | --- |
| 独立 Remote 数据 | 每轮从空 SQLite 走正式迁移至 0021，启动真实 FastAPI。零售生产构建和并行事实专用夹具分别回放。业务库中 38 条 business_fact_v1 及传播边在治理场景前后逐行一致。 |
| 表、作业与程序 | 四档视口的表视图均为 9 个节点，程序详情均为 8 个，真实节点点击选中对应 task；全屏进入/退出与窄屏清单切换通过。 |
| 平行事实、节点与相机 | Chromium、Firefox、WebKit 各自回放 API 返回的两个程序事实。点击线身和命中区后，原始 ID、端点、程序和证据一致，拖动不触发选边，键盘打开和恢复焦点通过。迁移后两事实具有相同 label，公开 focusEdgeById 保持比例并移动镜头，inspectEdgeById 不移动镜头、不派发点击事件。 |
| 100 节点 | API 请求上限 100，渲染数与响应一致，显示截断提示。新包通过宿主工具栏复验低于 0.1 倍的 fit、连续缩放及复位。 |
| P2 | 四档视口均回放权威影响清单、图、过滤、见证路径和资产下钻。两版实测直接 2、间接 4。 |
| P3 | MATCH 实线、SQL_ONLY 8/3 虚线、SCHEDULE_ONLY 2/3 短虚线、SUPPRESSED 8/3/2/3 点划线。逐类核对计算颜色与图例、SVG 实际点击、证据请求 ID、公开证据裁剪；管理员另验批次和高级证据。 |
| P4a / P4b | 审计 8 条、已接受 2 条；覆盖 28.57% 及增量重建 0% 等不同分母、空结果、缺少报告及失败原因。对账、审计与就绪度读数保持一致。 |
| 外观与可访问性 | 390、1440、1920、2560；中文和英文，浅色/深色，紫、蓝、橙、绿四种主色。四档通过页面溢出、当前主题与程序选中检查。 |
| SVG / PNG | 1.4.0 在 DAP 对账图调用公开导出 API，三引擎逐边核对 SVG 颜色与虚线，12 组场景中 PNG 与同一 SVG 解码后的像素差均为 0。产品页面未增加下载入口。 |
| 工程契约 | 前端 unit 573 + 24，通过 TypeScript、ESLint、默认 Remote 与显式静态 Mock 构建、Release 版本和配置注册表校验。 |

三浏览器原有专项基线为 21/21；基线另验 12 个分类点击。迁移后常规专项 33/33，附加稳定 ID 定位探针 3/3。Chromium/WebKit 使用 macOS，Firefox 在 Linux 使用 Playwright 对应版本。四视口矩阵使用 Chromium 生产包。迁移前后各轮独立运行。[点击与定位记录](events.json) · [Remote 功能观测](remote-matrix.json) · [导出记录](exports.json)

| 场景 | 迁移前 | 迁移后 |
| --- | --- | --- |
| 英文表级图，1440 px | [基线截图](before-table-1440.png) | [1.4.0 截图](after-table-1440.png) |
| 中文深色对账图，390 px | [基线截图](before-overlay-390.png) | [1.4.0 截图](after-overlay-390.png) |

## V2 候选

下表为宿主接入和验收的粗估人日。冻结前可优先评估大图导航，其余可独立排期。

| 能力 | 人日 | 需要维护者决定的事项与风险 |
| --- | ---: | --- |
| MiniMap | 1–2 | 通过公共 mount/destroy 接入，设计窄屏收起、键盘焦点和中英文标签。 |
| 喜鹊逐跳动画 | 1–2 | 评估是否帮助读路径，处理 reduced-motion、停止和大图开销。 |
| 字段折叠 | 2–3 | 先核验字段事实与权限来源；缺少生产字段契约时保持关闭。 |
| 语义缩放 | 1–2 | 评估密集图可读性、命中与用户已有缩放习惯。 |
| SVG/PNG 入口 | 2–3 | 确定授权范围、水印/命名、截断提示与 PNG 像素预算。 |
| 局部子图分析 | 3–5 | 明示仅针对已加载的有界子图，隔离 P2 权威分析、截断与导航历史。 |

真实 DWS、生产采集和生产日批均为 **NOT VERIFIED**。V1 的结论限于 Viewer 迁移，v0.3.0 总体冻结由维护者结合 #683、#705 的独立门槛决定。
