<div align="center">

<img src="./docs/images/readme/nebula-logo.svg" alt="DAP Logo" width="84" height="84">

# 数据资产门户 · Data Asset Portal (DAP)

面向数仓团队的开源数据资产门户，集资产目录、血缘治理、AI 问答与指标研发于一体。

简体中文 · [English](./README.en.md)

[在线演示](https://data.overme.cn/) · [产品概览](./docs/overview.md) · [产品官网](https://dap.overme.cn/) · [文档中心](./docs/README.md) · [快速开始](#-在线演示与本地快速启动) · [Releases](https://github.com/0verme/data-asset-portal-community/releases)

[![CI](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)

</div>

![DAP 门户首页：统一跨资产检索、AI 目录问答、指标研发入口与资产概览](./docs/images/readme/portal-home.png)

## 为什么使用 DAP

当数仓规模增长后，表结构说明、指标计算口径、报表与 API 清单以及任务上下游依赖往往分散在建表脚本、调度系统与多人维护的文档中。DAP 为团队提供一个轻量、可自托管的统一门户，用来查清资产归属、核对业务口径、评估变更影响，并结合真实目录证据开展 AI 问答与指标研发复用评估。

适用场景：

- **数仓与数据研发**：集中维护物理表字典、字段级加工映射与上下游系统契约，在模型改造前核查血缘影响、调度对账与解析覆盖率。
- **数据分析与业务运营**：在一个入口检索表、字段、指标、报表与服务 API，快速确认指标计算公式、认证状态与数据负责人。
- **数据平台与治理团队**：通过版本化契约自动化同步外部元数据，配置细粒度角色权限与脱敏公开目录，沉淀可追溯的操作记录。

DAP 专注于**元数据目录、血缘关系治理与基于目录证据的智能协同**；它不存储或查询业务明细数据，不内置推理、向量检索、作业调度或 ETL 执行引擎，也不生成直接连接生产数仓执行的黑盒 SQL（NL2SQL）。

## 核心能力

- **统一数据资产目录**：集中管理数据表与字段字典（含数仓分层、主题域、DDL 与字段加工映射）、业务指标与层级路径、经营报表、API 服务台账、手工码表（物理资产登记、标准版次、字段映射引用及加工血缘反查）、标准词根以及上下游系统档案。门户参数字典与手工码表按各自的归属和权限管理。[参数字典与历史码值](./docs/parameter-dictionary.md) · [静态来源候选](./docs/reference-candidates.md)
- **数据血缘分析与治理工作台**：提供表级业务事实简图与作业级详图双视图，支持小地图导航、路径高亮与 SVG / PNG 导出；内置有证据的下游影响分析，并支持导入展示 SQL 与调度依赖对账、血缘质量审计与脚本解析覆盖率。
- **[治理待办](./docs/modules.md#治理待办)**　登录后从「资产治理 → 治理待办」登记问题。可以先记录疑问，也可以关联多张表、指标、报表或 API，随后分配负责人、提交复核并查看处理记录。关闭 AI、RAG 和 MCP 仍可使用。
- **[MCP 只读资产体检](./adapters/mcp/README.md#资产体检)**　在隔离测试实例中授权外部 Agent 汇总模块问题、分页核对异常并按需取证。可安装[体检 Skill](./adapters/mcp/skills/dap-asset-health/SKILL.md)在会话中生成报告。默认关闭。
- **[体检报告与治理待办](./adapters/mcp/README.md#受控治理回写)**　在「治理待办 → 体检报告」核对检查范围和证据，按资产或待办查阅历史。隔离测试实例可为外部 Agent 单独授权提交报告和批量建单。重复检查保留人工处理结果，默认关闭回写。
- **AI 目录问答与指标研发**：支持按自然语言在当前可见目录内查找表、字段、指标口径与资产统计；指标研发模式可将需求拆解为候选公式与分子/分母操作数，回查已登记指标并比对复用条件。返回的资产引用均需经过当前可见目录核验；当存在同名资产、统计范围或口径条件待确认、或目录证据不足时，系统会明确返回消歧提示、部分回答或证据不足说明。
- **中英文界面**：切换语言可更新门户首页统计、搜索状态、AI 问答和指标研发进度、血缘审计等固定界面文案。首页默认推荐标签随语言切换，点击仍使用原始搜索词或问题；管理员自定义文案、目录元数据、未保存的编辑内容、DDL 和 AI 回答保持原样。
- **标准元数据接入与分级管控**：外部采集器或解析工具可通过版本化 JSON 契约执行预演（`dryRun`）与幂等导入，自动保护门户侧人工维护的业务属性不被上游覆盖；支持基于权限码的 RBAC、多级公开目录脱敏（`disabled` / `internal` / `strict`）与中英文站点品牌定制。
- **个人工作空间**　登录后可跨设备查看收藏和最近访问，从通知中心跟进治理任务，也可核对当前密码后自助改密。[使用说明](docs/modules.md#12-门户首页与统一搜索)

## 产品界面预览

截图来自隔离的 Remote 实例。AI 截图使用本地模型替身和合成数据。[取图环境与案例](./docs/screenshots.md#本轮-remote-取图说明)

**端到端数据血缘与下游影响追踪** — 从源系统表追踪加工任务至汇总表、核心指标、经营报表与下游推送目标，清晰区分物理加工链路与目录登记引用关系。

![全渠道销售汇总日表的表级血缘：从订单数据源经明细层和中间层汇入汇总表](./docs/images/readme/lineage-table.png)

**基于目录核验的 AI 问答** — 结合当前可见目录核验候选表、字段与指标口径；遇到同名字段或条件待确认时返回部分回答与消歧提示，点击引用卡片可直接打开对应资产详情。

![AI 目录问答界面：回答销售总额对应字段，并展示经目录核验的引用卡片](./docs/images/readme/ai-ask.png)

<details>
<summary>展开查看：指标研发、数据表字段字典与 API 关联台账</summary>

**指标研发** — 对比公式分支，核对已登记指标和适用条件。

![指标研发结果展示两种分母、已登记指标和复用条件](./docs/images/readme/indicator-development.png)

**数据表资产与字段字典** — 并列呈现业务粒度、更新周期、负责人、字段主键/类型/释义及 DDL 视图。

![数据表详情页：表级元数据、字段字典与查看 DDL 入口](./docs/images/readme/table-fields.png)

**API 资产与跨模块关联** — 记录接口路径、调用方与参数契约，并关联底层支撑表与业务指标。

![API 台账详情页：接口契约信息、关联数据表与关联指标](./docs/images/readme/api-asset.png)

</details>

## 🚀 在线演示与本地快速启动

### 在线体验

直接访问 **[在线演示环境](https://data.overme.cn/)**浏览全渠道零售演示目录。在线问答和指标研发取决于站点开关、当前会话权限和剩余额度。演示数据重建的例行维护时间为每日北京时间 `04:00`，实际执行由站点运维安排。

### Docker Compose（自建空目录）

在仓库根目录运行（Docker Engine 28+、Docker Compose v2.24+、OpenSSL）：

```bash
sh deploy/compose/init-secrets.sh     # 仅首次：生成本地密钥
docker compose up -d --wait
docker compose exec backend dap-backend python -m backend.scripts.create_admin
```

打开 [http://127.0.0.1:8080](http://127.0.0.1:8080)，用刚创建的管理员登录，再打开数据表目录。使用持久化 PostgreSQL，无需 RAG，无默认账号。接着[导入自己的第一张表](./DEPLOYMENT.md#从空目录到首次同步)。[部署、升级与回滚](./DEPLOYMENT.md#docker-compose)

### 本地 SQLite 演示（非 Docker）

环境要求：**Python 3.11+**、**Node.js 22.13+**、**npm 10+**。克隆仓库后在项目根目录运行启动脚本：

```bash
# Linux / macOS
git clone https://github.com/0verme/data-asset-portal-community.git
cd data-asset-portal-community
./scripts/demo.sh
```

```powershell
# Windows PowerShell
git clone https://github.com/0verme/data-asset-portal-community.git
cd data-asset-portal-community
.\scripts\demo.ps1
```

脚本会自动初始化隔离的本地 SQLite 演示库、装载零售数仓与血缘治理示例数据并启动前后端服务。按终端输出的地址访问即可：

- 本地演示默认管理员账号：`admin` / `123456`（仅用于本地演示环境；自建正式部署请使用初始化脚本自行创建管理员）。

## 部署与集成边界

| 使用场景 | 数据来源 | RAG 服务 | LLM 服务 |
| --- | --- | --- | --- |
| 关键词搜索 | 关系数据库 | 无需 | 无需 |
| [公网演示](https://data.overme.cn/) · `remote` | DAP 后端 | 可选 | 在线问答 |
| 静态预览 · `VITE_API_MODE=mock` | 前端内置数据（不调用后端） | 不调用 | 不调用 |

- **生产部署与数据库支持**：前端为 React + TypeScript + Vite 单页应用，后端为 FastAPI 服务，支持 Nginx + `systemd` 单机部署。SQLite 适用于本地开发与轻量演示；PostgreSQL 与 MySQL 8.0 具备真实数据库实例回归验证；GaussDB / DWS 当前提供方言兼容与离线静态校验，未经公开 CI 真实集群实例验证。[数据库支持矩阵](./docs/database-support.md) · [架构图](./docs/architecture.md)
- **导入 PostgreSQL / MySQL 元数据**：使用 [Lakehouse Toolkit 采集指南](https://github.com/0verme/lakehouse-toolkit/blob/2d4e83a5cea7dbc947febd09acd940ad71dfa1d6/docs/dev/dap_catalog.md)填写连接配置，再运行 `check`、`preview`、`sync`。采集器只读源库目录，通过版本化 API 写入 DAP，无需手写 JSON。
- **导入已有文件**：资产和血缘 JSON 见[文件导入示例](./examples/metadata_ingestion/README.md)；治理包使用各自的[血缘审计](./docs/lineage-audit.md)和[血缘对账](./docs/lineage-reconciliation.md)接口。
- **静态预览**：独立构建纯前端演示包还需设置 `DAP_STATIC_MOCK_BUILD=1`。[构建说明](./docs/ai-ask-static-mock.md)

### 自建 AI 配置

快速启动的 Compose 后端强制关闭 AI，管理开关无法覆盖。以下设置适用于[单独配置的 AI 环境](./DEPLOYMENT.md#从空目录到首次同步)。

| 设置 | 配置入口 | 默认值或来源 |
| --- | --- | --- |
| 启用问答 | 管理员 · 系统管理 → AI 管理 | 数据库 · `enabled=false` |
| 模型参数 | 管理员 · 系统管理 → AI 管理 | OpenAI 兼容模型 |
| 模型访问密钥 | 管理员 · 系统管理 → AI 管理 | 后端加密存储 |
| 外部 RAG Token | 管理员 · 系统管理 → AI 管理 | 后端加密存储 |

可先保存模型参数，随后录入密钥、测试连接并单独打开问答开关。启用后可使用本地目录检索，也可选接入外部 RAG。在「系统管理 → AI 管理」中可分别核对表、字段和指标的发布状态、最近更新时间，以及当前账号的问答与研发权限。指标研发还需独立开关及指标读取权限。外部指标检索需完成授权与发布。仅固定合成演示目录可按[标准演示流程](./deploy/demo/README.md#合成演示初始化)初始化。[配置指南](./docs/configuration.md)

## 文档、贡献与开源许可

- **文档入口**：[文档中心总览](./docs/README.md) · [生产部署手册](./DEPLOYMENT.md) · [API 契约](./docs/api-contract.md) · [本地开发指南](./DEVELOPMENT.md)
- **社区与支持**：参与开发请阅读 [CONTRIBUTING.md](./CONTRIBUTING.md)，使用与部署交流请前往 [GitHub Discussions](https://github.com/0verme/data-asset-portal-community/discussions)（详见 [SUPPORT.md](./SUPPORT.md)）。
- **安全报告**：发现潜在安全问题请勿在公开 Issue 披露，请按 [SECURITY.md](./SECURITY.md) 私密提交。
- **开源许可**：Copyright 2025 Jearhe · 基于 [Apache License 2.0](./LICENSE) 开源，第三方组件声明见 [NOTICE](./NOTICE)。
