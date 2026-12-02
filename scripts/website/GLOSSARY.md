# 官网中英文术语

维护官网英文文案时使用下列产品名称、技术词和事实边界。表中英文为词条形式；在正文中按句子大小写和单复数使用。涉及公开演示的搜索词、界面标签和历史证据时，保留可复现的中文原文并附英文说明。

| 中文 | 英文 | 在 DAP 中指什么 |
| --- | --- | --- |
| 数据资产门户 | Data Asset Portal (DAP) | 产品全称。 |
| 数据资产目录 | Data Catalog | 检索表、字段、指标，查看已登记关系的目录。 |
| 数据资产 | Data Asset | 可定位的一项资产，例如有来源引用的表、指标或报表。 |
| 数据仓库 | Data Warehouse | 业务数据所在的仓库；官网中的 DAP 维护其元数据。 |
| 字段 | Column；Field | 表结构和 SQL 语境用 column；界面模块 Field Mapping，以及合同字段名和 Field 180 等证据编号用 field。 |
| 字段映射 | Field Mapping | 源字段、目标字段及登记的转换规则。 |
| 数据血缘 | Data Lineage | 由上游生产者提交的节点、边及证据。 |
| 血缘快照 | Lineage Snapshot | 在一次导入的范围内查询的图。技术演示按快照与查询范围描述。 |
| 下游影响分析 | Downstream Impact Analysis | 基于可信加工路径和已登记消费关系的专项能力。说明源码或部署版本、覆盖和截断范围。 |
| 指标管理 | Metric Management | 管理指标标识、口径、来源引用、认证状态等。正文中的业务指标使用 business metrics。 |
| 指标口径 | Metric Definition | 业务含义、纳入或排除规则，以及登记的公式和来源。金额单位、时间粒度和引用列写在实际定义中。 |
| 业务术语 | Business Terms | 团队交流使用的业务名称，如「销售额」。查找案例可写 business term 并保留原搜索词。 |
| 词根 | Naming Roots | 表和字段命名所用的缩写与全称。词根记录有缩写、英文全称、中文名、分类、说明和示例。它不同于自由检索的业务术语，或跨系统执行指标定义的语义层。 |
| 标准码表 | Reference Code List | 已登记的码值及含义；例如字段状态枚举可解释履约状态。 |
| 资产就绪度 | Asset Readiness | 每个模块的文档覆盖指标。报告分子、适用分母、状态和采样时间。 |
| 元数据接入 | Metadata Ingestion | 接收和校验技术元数据，预演、提交、回查结果。采集与调度由外部工具完成。 |
| 接入契约 | Metadata Ingestion Contract；Ingestion Contract | 已版本化的 JSON/HTTP 契约；技术规格中的 product label 可写 Metadata Contract v1.0。 |
| 元数据模式校验 | Metadata Schema Validation | 用 canonical JSON Schema 对载荷作离线结构校验。服务端另校验契约语义和权限。 |
| 预演 | Dry Run | 使用 `dryRun=true` 比较当前记录与待提交载荷；业务表与审计均不写入。 |
| 幂等接入 | Idempotent Ingestion | 重放未修改的有效载荷，已存在且相同的资产返回 `unchanged`。 |
| 稳定资产身份 | Stable Asset Identity | 外部自然键为 `(source, assetType, externalId)`；未给 externalId 时使用 qualifiedName。返回目录时使用实际分配的 assetId、fieldId。 |
| 接入审计 | Ingestion Audit | 通过提交返回的 ingestionId 回查实际导入批次与各项结果。 |
| 接入工具包 | Agent Ingestion Kit | 离线 Schema、提示词及输出转换脚本。调度和提交由接入方控制。 |
| 问 AI | Ask AI | 针对目录元数据问答，附来源引用。涉及业务金额时说明应到有权限的报表或仓库取数。 |

更新词条时一并核对[模块定义](../../docs/modules.md)、[元数据接入契约](../../docs/metadata-ingestion.md)、[统计定义](../../frontend/src/components/sidebar/common/moduleReadiness.ts)、[影响分析语义](../../docs/lineage-impact.md)与[官网的取证快照](../../website/evidence/)。
