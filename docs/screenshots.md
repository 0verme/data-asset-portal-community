# 📸 界面截图画廊

本页展示当前 Remote 产品图，也保留其他模块的历史界面对照。所有数据均为合成演示数据。

## 本轮 Remote 取图说明

本轮产品图来自隔离 Remote 实例的生产前端、FastAPI 与 SQLite，使用虚构零售 Demo 数据、简体中文、浅色和访客 `strict` 投影。问答为 1440 × 1000，其余为 2560 × 1334，DPR 均为 1。

| 页面 | 验证场景 |
| --- | --- |
| 首页 | 加载零售目录统计和三个推荐入口。 |
| 血缘 | 在 ACTIVE 快照 `demo-lineage-20261202-001`，查看全渠道销售汇总日表的三层表级简图。作业详图待 [#791](https://github.com/0verme/data-asset-portal-community/issues/791) 核准并验收展示名后补拍。 |
| AI 问答 | 走真实 FastAPI、Local 元数据检索、后端引用核验和 SSE，引用表 ID 22 的 `gross_sales_amount`（字段 ID 180）。 |
| 表详情与 API | 表详情读取已核验字段及 DDL 入口。API 详情读取合成 `ORDER_QUERY` 的请求和关联表、指标。 |
| 指标研发 | 使用独立合成的借阅指标 `MIV6279` 和底层登记 `LNX4107`、`BRW9502`、`RAL8530`，比较按日与按周去重读者数的两个分母。结果显示登记口径、复用评估及分母为零时的条件。 |

问答与研发通过 HTTP 接入本地模型替身。检索、权限、公式证据校验和浏览器交互由 DAP 实际执行。

### 复现指标研发图

在独立 checkout 按 [Community Demo](community-demo.md#init-only) 初始化全新的 Demo SQLite。启动[截图重放工具](../scripts/retail_eval/capture_metric_development.py)，它向该副本补入四条合成指标，并提供固定的规划与比较响应。

```bash
python -m scripts.retail_eval.capture_metric_development --database .demo/community-demo/community.sqlite
```

用[开发指南](../DEVELOPMENT.md#前端联调后端接口remote)启动 Remote 前端和该库的后端，为后端注入本地测试用的 `AI_LLM_API_KEY`。以 Demo 管理员在 AI 管理保存工具打印的 Base URL、模型名 `dap-gallery-fixture`，启用问答和指标研发，并使用 Local 检索。以访客打开首页的「自定义研发目标」，输入工具打印的问题并点击「问 AI」。结果应显示 `MIV6279`、`a/b` 与 `a/c` 两个方案，以及日口径和分母为零的要求。

## 资产门户总览

首页聚合全部数据资产类型与统计，是进入平台的第一屏。

![资产门户总览](./images/readme/portal-home.png)

## 数据资产（主题表）

30 张主题表按 DWD / DWM / DWS 分层，覆盖 8 个主题域，含中文名、负责人与字段数。

![数据资产列表](./images/demo-data-assets.png)

## 表资产详情

表基本信息、字段元数据（中文名 / 类型 / 主键 / 分区 / 枚举说明）与资产风险一目了然。

![表资产详情及命中的销售总额字段](./images/readme/table-fields.png)

## 表 DDL

自动生成建表语句与字段注释（PostgreSQL 方言），支持一键复制。

![表 DDL](./images/demo-table-ddl.png)

## 统一搜索

一个关键词可跨 **资产 / 字段 / 词根 / 指标 / API** 统一发现，并标注命中位置。

![统一搜索](./images/demo-global-search.png)

## AI 问答

输入业务问题，问 AI 给出执行过程、命中资产与已核实来源，直接定位到表和字段。

![AI 问答返回经核验的销售总额字段引用](./images/readme/ai-ask.png)

## 指标研发

![指标研发对比公式分支、已登记指标与复用条件](./images/readme/indicator-development.png)

## 字段映射

源系统表 → DWD 目标表的字段映射，8 个源系统、48 个字段 100% 覆盖。

![字段映射](./images/demo-field-metadata.png)

## 数据标准（词根）

40 个零售标准词根，用于拼装表名与字段名。

![数据标准词根](./images/demo-data-standard.png)

## 指标维护

16 个口径指标，覆盖商品 / 会员 / 交易 / 门店 / 库存 / 营销 / 履约 / 售后八大零售维度，
每个指标均关联结果表与指标路径。

维度目录不是前端静态清单：侧边栏由 `GET /api/indicators/dimensions` 从真实指标数据自动发现，
所以同一套页面在内网接入客户 / 员工 / 借据 / 合同 / 机构等真实业务维度时无需改代码。

![指标维护](./images/demo-indicators.png)

## 上游卸数

8 个源系统接入卡片，含连接状态、卸数周期与最近运行结果。

![上游卸数](./images/demo-source-ingestion.png)

## 血缘分析

以全渠道销售汇总日表为根，在同一 ACTIVE 快照浏览源表、明细表和中间表之间的表级血缘。

![全渠道销售汇总日表的三层表级血缘](./images/readme/lineage-table.png)

同一销售根切换到作业详图后，可以查看上游加工程序及下游消费。此图来自隔离 SQLite 的 Public Demo 合成种子、生产前端 Remote 和未登录浏览器。作业卡显示业务名称，技术键可在节点详情查看。

![全渠道销售汇总日表的作业详图，显示加工程序的业务名称](./images/readme/lineage-jobs.png)

## 报表资产

8 张报表资产，含所属部门、负责人、用途与血缘表数。

![报表资产](./images/demo-report-assets.png)

## API 资产

10 个数据服务 API，含方法、路径、归属系统与负责人。

![订单详情查询 API 的请求元数据、表与指标关联](./images/readme/api-asset.png)

## 下游推送

6 个下游系统与 6 个推送文件，含协议、频率与最近状态。

![下游推送](./images/demo-downstream-push.png)

## 手工码表管理

使用公开合成元数据的 Remote 工作台。已绑定登记按物理资产展示，历史表头可从详情认领。复验时接入区划、国家或业务映射表示例，再使用有权角色打开手工码表管理。[登记流程](./manual-code-governance.md)

![手工码表管理](./images/demo-code-tables.png)

## 系统管理 · 参数字典

11 类参数字典、49 项字典值统一维护（需以 Community Demo 演示账号登录）。

![参数字典](./images/demo-param-dictionaries.png)

---

## 历史界面对照

其余图保留 2026-11-27 线上演示 v0.2.7 的取图状态和暮光紫主题。参数字典以演示管理员界面拍摄。手工码表保留相应隔离验收截图。历史的[首页](images/demo-portal-overview.png)、[表详情](images/demo-table-detail.png)、[问答](images/demo-ai-qa.png)、[API 列表](images/demo-api-assets.png)与[作业详图](images/readme/lineage-sales-showcase.png)可用于版本对照。更早的产品图可从 [A3 合并树](https://github.com/0verme/data-asset-portal-community/tree/d4b557f9c3217d20e360613f8905f1571d2d8803/docs/images/readme)查看。验收证据与机器消费材料另见[证据索引](evidence/README.md)。
