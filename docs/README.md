<a name="文档索引"></a>

# 文档中心

简体中文 · [English index](README.en.md)

## 产品入口

- [产品概览](overview.md) · 从一份零售日报看 DAP 如何帮助团队核对指标口径、追踪变更影响，以及如何接入现有数仓。
- [中文 README](../README.md) · [英文 README](../README.en.md) · [中英文官网](https://dap.overme.cn/) · [在线演示](https://data.overme.cn/)
- [正式 Releases](https://github.com/0verme/data-asset-portal-community/releases) · [更新日志](../CHANGELOG.md) · [获取支持](../SUPPORT.md)

<a name="开始使用"></a>

## 用户指南

- [Community Demo](community-demo.md) 区分公网 Remote、本地一键 Demo 和静态 Mock。[界面截图](screenshots.md) 展示各模块页面。
- [模块清单](modules.md) 对照页面职责、代码、数据表和 Demo 状态。
- [血缘探索与字段核对](lineage-workbench.md) · [下游影响分析](lineage-impact.md) · [依赖对账工作台](lineage-reconciliation.md#使用工作台) · [血缘审计工作台](lineage-audit.md#使用工作台)
- [核对搜索结果与问答引用](check-search-results.md) · 用父表和字段说明区分相近口径，判断何时需要重新查询。
- [AI 指标研发](ai-indicator-development.md#首页使用与权限) · [指标标准授权](ai-indicator-development.md#确认标准授权) · [手工码表管理](manual-code-governance.md) · [静态来源候选](reference-candidates.md) · [参数字典](parameter-dictionary.md)

<a name="部署与运维"></a>

## 部署运维

- [部署手册](../DEPLOYMENT.md) 是安装、初始化、反向代理、升级、回退和部署验收的权威流程。应用配置含义与默认值见[配置指南](configuration.md)。
- [数据库支持矩阵](database-support.md) 维护方言支持与验证声明。[Schema 与增量迁移](../backend/schema/README.md) 解释四方言基线和运行机制。[DWS 就绪清单](dws-deployment-readiness.md) 记录待目标环境验证的条件。
- [版本与构建追溯](release-versioning.md) · [公网 Demo 运维](../deploy/demo/README.md) · [血缘快照采集与发布](lineage_bulk_import_guide.md) · [P1a 机器读取部署](../DEPLOYMENT.md#p1a-机器读取试点)

<a name="参考"></a>

## API 与元数据接入契约

- [API 契约](api-contract.md) 统一维护 HTTP 入口、兼容路由和传输格式。门户操作以 FastAPI 应用生成的 OpenAPI 与路由实现核对。
- [元数据接入契约](metadata-ingestion.md) 维护生产者身份、负载、字段归属、合并和发布语义。[接入样例](../examples/metadata_ingestion/README.md) 提供可执行流程。
- [只读目录快照](catalog-snapshot.md) 维护受信工作负载的批量快照协议。[P1a 机器只读 API](api-contract.md#机器只读契约-p1a) 使用专用入口，可独立导出 OpenAPI。外部客户端可使用[可选 stdio MCP 适配器](../adapters/mcp/README.md)。
- [依赖对账](lineage-reconciliation.md#契约与查询) · [解析覆盖](lineage-coverage.md) · [血缘审计接入](lineage-audit.md#离线包发布与权限) · [静态来源候选 API](api-contract.md#静态来源候选)

## 配置与权限

- [配置指南](configuration.md) 维护配置来源、优先级、默认值、Secret 与兼容迁移。[生成的配置清单](configuration-inventory.md) 按[机器可读资产登记](../config/configuration-inventory.json)列出键及生命周期。
- [RBAC 权限指南](rbac/README.md) 是权限入口，链接服务器权限注册表、实际路由门禁及公开目录投影。[安全报告](../SECURITY.md) 说明漏洞报告渠道。

<a name="开发与贡献"></a>

## 开发者指南

- [开发指南](../DEVELOPMENT.md) · [贡献规范](../CONTRIBUTING.md) · [首次贡献](first-contribution.md) · [候选任务](good-first-issues.md)
- [门户 SQL 回归与合成基准](sql-performance.md) · 查询预算、反例和按需大样本。
- [如何评估 CI 等待时间](ci-performance.md)：分开比较全量验证、日常提交到绿灯和 runner 占用。
- [运行时架构](architecture.md) · [表与数据归属](TABLE_OWNERSHIP.md) · [架构图维护](diagrams/README.md) · [运行时交互图](system-architecture.html)
- [官网构建与验证](../website/README.md) · [静态 AI Mock](ai-ask-static-mock.md) · [零售问答评测复跑](ai-ask-retail-eval.md)

<a name="架构与设计"></a>

## ADR 与历史资料

- [ADR 目录](adr/) · [血缘事实建模 ADR](lineage-business-facts-adr.md) · [工程历史归档](archive/engineering-history/README.md) · [框架迁移边界审计](framework-neutral-boundaries.md)
- [AI 问答 MVP](ai-ask-mvp.md) · [目录计数决策](ai-metadata-count.md) · [内置检索设计](ai-local-retrieval-design.md) · [语义推荐路线](semantic-recommendation-roadmap.md)
- [资产风险联动设计](asset-risk-integration-design.md) · [待决策事项](todo.md) · [PostgreSQL 补充 SQL](pg/) · [DWS 补充 SQL](dws/)。数据库初始化与运维按上方部署资料执行。

## 验收证据

- [验收证据索引](evidence/README.md)列出历史记录、官网快照及由构建、测试和重放工具消费的材料。新验收材料按[贡献规范](../CONTRIBUTING.md#文档与验收产物)留存。
