# DAP 产品概览

简体中文 · [English](overview.en.md) · [在线演示](https://data.overme.cn/?lang=zh-CN) · [文档中心](README.md)

数据资产门户（Data Asset Portal，DAP）是面向数仓团队的开源、自托管数据目录。它把表和字段的含义、指标的计算口径、报表引用和加工血缘放在一起。分析师可以从报表追到字段，研发人员也能从一张待改的表查到需要复核的报表。

**同一份目录也为 AI 提供依据。** 当 AI 建议复用一个指标时，使用者可以打开它引用的登记记录，核对公式、适用条件和来源，再决定能不能用。

## 从一份零售日报看 DAP

> 为什么用日报里的销售额除以有效订单数，算不出报表上的平均客单价？

打开演示目录的[全渠道零售经营日报](https://data.overme.cn/report-assets/RPT_RETAIL_DAILY?lang=zh-CN)。这份报表按优惠前金额统计销售额，按实付金额计算客单价。假设当天有 100 笔有效订单，优惠前合计 10,000 元，优惠合计 1,000 元。用销售额除以订单数得到 100 元，按实付金额算出的客单价是 **90 元**。

下面三步可以在演示目录中手动核对，无需启用 AI。金额和笔数仅用于说明算法，演示目录保存的是资产定义。

### 1. 问字段，先分清两种销售额

打开[全渠道销售汇总日表](https://data.overme.cn/data-warehouse/DWS_TRADE_SALES_STAT_1D?assetId=22&fieldId=180&lang=zh-CN)，对照两个相邻字段。

| 字段 | 在这份日报中的含义 | 用途 |
| --- | --- | --- |
| `gross_sales_amount` | 有效订单优惠前的应付总额 | [销售额（GMV）](https://data.overme.cn/indicator-maintenance/ORD00001?lang=zh-CN) |
| `sales_amount` | 扣除优惠后的实付净销售额 | 核对平均客单价的分子 |

这一区别来自零售演示目录的约定。接入自己的数仓时，先请业务负责人确认优惠、退款和取消订单各按什么规则处理。

### 2. 建指标，判断已有口径能否复用

打开[平均客单价 ORD00004](https://data.overme.cn/indicator-maintenance/ORD00004?lang=zh-CN)。这个指标只统计有效订单，用实付金额合计除以去重订单数。登记公式为 `SUM(paid_amount) / NULLIF(COUNT(DISTINCT order_id), 0)`。对于同一批有效订单，订单明细表 `DWS_TRADE_ORDER_DETAIL_DI` 中的 `paid_amount` 合计值与销售汇总表中的 `sales_amount` 合计值一致。

如果运营想看的是「每笔订单优惠前的平均金额」，现有指标的分子就不符合要求。启用[指标研发](ai-indicator-development.md#首页使用与权限)后，可以把这条需求交给 AI，分别比对分子、分母和过滤条件。页面会分开展示候选公式和已登记口径，业务负责人据此决定复用还是另行定义。

### 3. 追血缘，找出变更前要复核的报表

假设研发准备调整订单支付状态的处理规则。打开[统一订单明细的下游血缘](https://data.overme.cn/lineage?rootId=DWD_TRADE_ORDER&direction=downstream&depth=2&lang=zh-CN)，从根表 `DWD_TRADE_ORDER` 选择「下游影响分析」，筛选报表并定位 `RPT_RETAIL_DAILY`。

在血缘图中，订单经过中间表 `DWM_TRADE_ORDER_DETAIL_DI`，分别进入销售汇总表和订单明细表。日报登记了对这两张表的引用。因此上线前要同时复核销售额、有效订单数和客单价，尤其要检查分子与分母是否仍然覆盖同一批订单。

[影响分析](lineage-impact.md)区分表之间的加工关系和报表登记的引用关系。它能帮助团队圈定复核范围。某个字段的改动是否真的改变报表数值，还要检查加工逻辑并验证结果。快照覆盖不全时，空清单也不能证明没有下游影响。

## DAP 在现有数据平台中的位置

```mermaid
flowchart TB
    source["外部采集器与解析工具<br/>表结构 · 字段 · 加工血缘"] --> catalog
    owners["业务与数仓团队<br/>指标口径 · 报表引用"] --> catalog
    catalog["DAP 资产目录<br/>按访问权限提供定义与关联"]
    catalog --> portal["门户检索与血缘分析<br/>查找字段 · 评估影响"]
    catalog --> ai["可选 AI 辅助<br/>核对引用 · 比对指标"]
    catalog --> agent["本地 MCP 试点<br/>供 Agent 只读访问"]
    classDef core fill:#4938a8,stroke:#4938a8,color:#ffffff
    class catalog core
```

**数据平台负责生产数据。** 数仓和调度平台继续运行作业，BI 系统负责查询和展示业务数值。外部工具将表结构、字段和血缘等元数据提交给 DAP。门户不存储或查询业务明细，也不执行 ETL 或生产 SQL。

**团队共同维护目录。** 平台团队可以用 [Lakehouse Toolkit 或已有采集程序](metadata-ingestion.md)同步元数据。导入前可预演变化，重复同步时按字段归属保护人工维护的业务说明。目录检索和血缘浏览都可以独立于 AI 使用。

**AI 按当前权限引用资产。** 问答需要配置模型服务，可以使用本地目录检索，也可以选接外部 RAG。遇到同名字段或证据不足时，回答会提示需要补充的条件或仅给出可核实的部分。[本地 MCP 适配器](../adapters/mcp/README.md)另供专用 Linux 实例上的单个工作负载试点，可按授权搜索表、读取表结构、指标定义和表级血缘。

## 如何判断是否适合你的团队

先选一张经常被追问口径的报表做试点。[导入来源表的元数据](../DEPLOYMENT.md#从空目录到首次同步)，登记一个关键指标及报表引用，再接入相关的加工血缘。请分析师和数仓工程师各自验证一个问题。

- **分析师**能否独立解释报表上的一个数字怎么算、条件是什么、该找谁确认？
- **数仓工程师**能否从计划变更的表找到这份报表，并说清哪些依赖已经核实、哪些仍需补查？

如果两人能沿同一组记录交叉核对，再用相同的问题评估 AI 回答，检查每条引用能否打开、口径是否一致、缺失的证据是否说清楚。

[运行本地零售演示](community-demo.md) · [接入自己的元数据](metadata-ingestion.md) · [检查目录访问权限](rbac/README.md) · [查看技术架构](architecture.md)
