<div align="center">

<img src="./docs/images/readme/nebula-logo.svg" alt="DAP Nebula" width="88" height="88">

# 数据资产门户 · Data Asset Portal

为数仓团队提供一个查表、查字段、核对指标口径和追踪血缘的入口。<br>
A data asset portal for warehouse teams to discover metadata and trace lineage.

[在线演示](https://data.overme.cn/) · [官网](https://dap.overme.cn/) · [文档](./docs/README.md) · [快速开始](#-快速开始) · [Releases](https://github.com/0verme/data-asset-portal-community/releases)

[![CI](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)

</div>

![零售演示门户首页，含跨资产搜索、问 AI 入口、推荐问题和资产统计](./docs/images/readme/portal-home.png)

## 核心能力

| 在 DAP 中可以做什么 | 从哪里入手 |
| --- | --- |
| 找到资产和负责人 | 按数仓分层、主题域浏览表，查看字段字典、DDL 与字段映射；从指标、报表和 API 台账查找已登记的关联资产。[模块清单](./docs/modules.md) |
| 用自然语言查目录 | 询问业务术语对应的表或字段。启用 AI 后，回答附上当前用户可见的目录证据，可从引用卡打开资产。[单轮资产问答](./docs/ai-ask-mvp.md) |
| 接入已有元数据 | 外部采集器或 ETL 提交版本化 JSON，DAP 校验、预演并幂等导入。用批次编号回查审计，再到目录核对结果。[首次导入示例](./examples/metadata_ingestion/README.md) · [接入契约](./docs/metadata-ingestion.md) |
| 追踪血缘与核查影响 | 沿表和作业浏览上下游，从根表核对有证据的下游影响。工作台还可对账 SQL 与调度依赖，查看已导入的审计发现和解析覆盖率。[影响分析](./docs/lineage-impact.md) · [依赖对账](./docs/lineage-reconciliation.md) · [血缘审计](./docs/lineage-audit.md) |
| 管理公开范围与写权限 | 部署方可开放脱敏只读目录或关闭匿名访问。后端按权限控制写入、导入与系统管理，管理员可维护用户、角色、菜单并查询操作日志。[公开目录与权限](./docs/rbac/authenticated-read-model.md) |
| 配置站点品牌 | 管理员可设置中英文品牌，并通过页脚设置隐藏 GitHub 与 Release 外链，保留品牌名称和版本号。[品牌配置](./docs/configuration.md#site-branding-and-persistent-uploads) |

## 产品截图

**AI 问答 · 履约准时率在哪些表的哪个字段体现？** 演示库有两个同名字段。回答列出两张表的 `on_time_rate` 和目录释义，并提示需进一步确认所属表。点引用卡可定位到对应字段。

![AI 问答的部分回答和两张已核实的字段引用卡](./docs/images/readme/ai-ask.png)

**血缘分析 · 从线上订单和门店小票追到全渠道销售。** 作业详图展示两路输入如何经过明细和汇总加工，再支撑销售指标、经营报表和看板推送。截图来自隔离 Remote 演示环境。DAP 接入 Lineage Viewer 1.4.0，支持小地图、语义缩放、喜鹊路径追踪和 SVG / PNG 导出。[画布操作](./docs/lineage-workbench.md)

![全渠道销售汇总作业详图，含源表、加工任务、指标、报表和看板推送](./docs/images/readme/lineage-sales-showcase.png)

<details>
<summary>查看订单商品明细表的字段字典</summary>

订单商品明细页并列给出表的粒度、负责人和更新周期。字段列表可核对主键、中文注释、数据类型与可空性。

![订单商品明细的元数据、字段列表及查看 DDL 入口](./docs/images/readme/table-fields.png)

</details>

<details>
<summary>查看订单详情查询 API 及其关联资产</summary>

API 台账记录请求方法、路径、调用系统和业务归属；详情页列出已登记的表与指标。

![订单详情查询 API 的请求信息、关联表和关联指标](./docs/images/readme/api-asset.png)

</details>

## 🚀 快速开始

**在线体验。** [公网演示](https://data.overme.cn/)使用真实 DAP 后端和 Remote API，可匿名浏览全渠道零售数仓。演示数据每天北京时间 04:00 重建。

**本地体验。** 克隆仓库，在根目录运行对应脚本。需要 Python 3.10+、Node.js 22.13+ 和 npm 10+，脚本会初始化 SQLite 演示库并启动前后端。

```bash
# Linux / macOS
./scripts/demo.sh
```

```powershell
# Windows PowerShell
.\scripts\demo.ps1
```

按终端给出的地址访问。本地演示管理员为 `admin` / `123456`；自建部署请自行创建管理员。[Community Demo 指南](./docs/community-demo.md)

## 部署与集成边界

- **内网部署**使用 React + Vite 前端、FastAPI 后端和关系型数据库。Nginx 托管静态资源并反代 API。SQLite 用于本地和演示，PostgreSQL 和 MySQL 8 有实例回归，GaussDB / DWS 仅有静态方言校验。[部署说明](./DEPLOYMENT.md) · [数据库支持矩阵](./docs/database-support.md) · [架构图](./docs/architecture.md) · [参数字典与历史码值](./docs/parameter-dictionary.md)
- **数据采集与血缘解析**由外部工具完成。DAP 接收已整理的资产、快照和治理证据，区分加工依赖与指标、报表、API 等目录登记关系。字段映射用于记录字段来源和加工规则。[接入指南](https://dap.overme.cn/metadata-ingestion/) · [血缘快照发布指南](./docs/lineage_bulk_import_guide.md)
- **纯前端 Mock**适合预览界面。在前端设置 `VITE_API_MODE=mock` 后使用本地演示数据，问答不调用任何 RAG 服务或 LLM。[Mock 使用说明](./docs/ai-ask-static-mock.md)

<details>
<summary>在线演示站使用真实 AI 问答吗？自建部署需要哪些依赖？</summary>

首页提供三个平级分组。问 AI 示例提交普通问题，指标研发为有指标目录访问权限的登录用户和游客提供研发示例与自定义入口，热门搜索直接在所选范围查找资产。管理员可在「系统管理 → 首页推荐配置」维护内容、排序与启停。[配置及接口说明](./docs/api-contract.md#首页推荐配置--homepage-recommendations)

公网演示已验收真实问答，可用性取决于站点配置与额度。自建时 AI 问答默认关闭 `false`，由系统管理保存启用状态。关键词搜索（`GET /api/search`）不依赖 RAG，也不依赖 LLM；相关资产推荐（`GET /api/search/recommendations`）可选接入外部 RAG。

单轮问答使用 OpenAI-compatible 模型。Local 模式从 DAP 目录检索，External 和 Hybrid 按配置使用外部检索服务。DAP 不内置模型推理或 NL2SQL 执行引擎。界面通过 `GET /api/ai/status` 读取状态，通过 `POST /api/ai/ask/stream` 接收 SSE 进度及回答；`POST /api/ai/ask` 和 `POST /api/ai/ask/progress` 为兼容接口。[检索模式与降级条件](./docs/configuration.md#ai-ask-retrieval-modes)

</details>

## 贡献与许可

查看[正式发布记录](https://github.com/0verme/data-asset-portal-community/releases)和[待办事项](./docs/todo.md)，参与开发请阅读[首次贡献指南](./docs/first-contribution.md)和[贡献约定](./CONTRIBUTING.md)。安全问题请按[安全报告流程](./SECURITY.md)私下提交。

Copyright 2025 Jearhe · [Apache License 2.0](./LICENSE) · [第三方声明（NOTICE）](./NOTICE)
