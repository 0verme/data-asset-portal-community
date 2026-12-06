<div align="center">

<img src="./docs/images/readme/nebula-logo.svg" alt="DAP" width="84" height="84">

# 数据资产门户 · Data Asset Portal

面向数仓与分析团队的开源元数据目录、血缘治理与 AI 问答门户

简体中文 · [English](./README.en.md)

[在线演示](https://data.overme.cn/) · [产品官网](https://dap.overme.cn/) · [文档中心](./docs/README.md) · [快速开始](#快速开始) · [正式发布](https://github.com/0verme/data-asset-portal-community/releases)

[![CI](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/0verme/data-asset-portal-community/actions/workflows/ci.yml) [![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](./LICENSE)

</div>

![DAP 首页的资产检索、AI 问答、指标研发与资产概览](./docs/images/readme/portal-home.png)

## 能用 DAP 做什么

改一张数仓表之前，研发人员可以沿加工依赖找到下游任务，分析师可以核对受影响的指标和报表。DAP 把表字典、指标口径、API 台账与导入的血缘证据放在同一个可自托管的目录中。

- **查找资产与负责人。** 在表和字段字典中查看粒度、DDL、字段映射和负责人，也可检索指标、报表、API、码表、词根及上下游系统。[模块清单](./docs/modules.md)
- **追踪血缘与影响。** 在表级业务事实图和作业详图间切换，沿已登记的依赖追踪下游，查看 SQL 与调度依赖的对账结果、审计发现和解析覆盖率。画布支持小地图、路径追踪与 SVG / PNG 导出。[血缘工作台](./docs/lineage-workbench.md)
- **基于目录证据问答与研发指标。** 问答在当前会话可见的目录中回查候选资产，引用可定位到表、字段或指标。遇到同名资产、部分命中或证据不足时，会说明缺口。指标研发辅助拆解公式、比对已有指标并提示待确认的复用条件。[AI 问答](./docs/ai-ask-mvp.md)
- **接入元数据与管理权限。** 外部采集器按版本化 JSON 契约预演、幂等导入资产与血缘，保留门户维护的治理属性。部署方可选择公开目录的可见范围与脱敏策略，后端按权限码控制导入、写操作及系统管理。[接入示例](./examples/metadata_ingestion/README.md) · [公开目录与权限](./docs/rbac/authenticated-read-model.md)

**范围外** · 内置向量引擎、面向业务明细的 NL2SQL、作业调度。元数据采集、SQL 解析与调度由外部工具负责。

## 产品界面

**从线上订单和门店小票追到销售指标。** 作业详图展示两路输入经过明细和汇总加工的过程，并区分物理加工边与指标、报表或推送目标的目录引用。

![全渠道销售血缘图中的源表、任务、汇总表与下游资产](./docs/images/readme/lineage-sales-showcase.png)

**履约准时率在哪张表？** 示例中两张表均登记了同名字段。回答给出两张已核验的引用卡，读者可打开字段详情确认口径。

![AI 目录问答中的部分回答及字段引用卡](./docs/images/readme/ai-ask.png)

<details>
<summary>查看字段字典与 API 台账</summary>

![订单明细表的字段名、类型、释义与 DDL 入口](./docs/images/readme/table-fields.png)

![API 台账中的调用方、关联系统、表与指标](./docs/images/readme/api-asset.png)

</details>

## 快速开始

[公网演示](https://data.overme.cn/)开放全渠道零售演示目录，每天北京时间 04:00 重建。在线问答的可用性取决于站点配置、权限与剩余额度。

在本地准备 Python 3.10+、Node.js 22.13+ 和 npm 10+，克隆仓库后从根目录执行启动脚本。

```bash
# Linux / macOS
./scripts/demo.sh
```

```powershell
# Windows PowerShell
.\scripts\demo.ps1
```

脚本初始化隔离的 SQLite 演示库并启动前后端。按终端输出的前端地址访问，本地演示账号为 `admin` / `123456`。自建部署请自行初始化管理员。[Community Demo 指南](./docs/community-demo.md)

## 部署与集成

| 使用场景 | 数据来源 | RAG 服务 | LLM 服务 |
| --- | --- | --- | --- |
| 关键词搜索 | 关系数据库 | 无需 | 无需 |
| [公网演示](https://data.overme.cn/) · `remote` | DAP 后端 | 可选 | 在线问答 |
| 静态预览 · `VITE_API_MODE=mock` | 前端内置数据 | 不调用 | 不调用 |

- **自托管。** React + TypeScript + Vite 前端可由 Nginx 托管，后端由 FastAPI 提供。SQLite 用于本地和演示。PostgreSQL 16 和 MySQL 8.0 有实库回归，GaussDB/DWS 的仓库验证覆盖离线方言契约。[部署手册](./DEPLOYMENT.md) · [数据库支持矩阵](./docs/database-support.md)
- **启用 AI。** 新部署的数据库开关默认为 `enabled=false`。管理员在「系统管理 → AI 管理」配置兼容模型并开启问答，API Key 通过服务端 Secret 注入。Local 使用本地目录检索，外部 RAG 可选。指标研发还有独立开关，访问受指标读取权限约束。[配置指南](./docs/configuration.md#optional-single-turn-ai-asset-qa)
- **静态预览。** 开发时可用 Mock 模式体验界面。构建独立的静态演示包还需显式授权构建，操作见 [Mock 说明](./docs/ai-ask-static-mock.md)。

## 文档、贡献与许可

[文档索引](./docs/README.md) · [开发指南](./DEVELOPMENT.md) · [贡献指南](./CONTRIBUTING.md) · [社区支持](./SUPPORT.md)

安全问题请按[安全报告流程](./SECURITY.md)私下提交。Copyright 2025 Jearhe · [Apache License 2.0](./LICENSE) · [第三方声明](./NOTICE)
