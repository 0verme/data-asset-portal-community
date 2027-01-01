# 📸 界面截图画廊

中英文 README 使用下列在线演示截图。画廊也保留了早期版本的界面和本地 AI 示例。所有场景均使用合成数据。

## 本轮 Remote 取图说明

在 [在线演示](https://data.overme.cn/)（v1.0.1）以访客身份访问，使用简体中文和浅色主题。首页和上游卸数的浏览器视口为 1728 × 972，其余在线截图为 1728 × 1080，设备像素比均为 2。目录内容更新后，统计和搜索结果可能变化。

| 页面 | 操作 |
| --- | --- |
| [首页](#资产门户总览)与[上游卸数](#上游卸数) | 查看资产概览，再从左侧导航打开上游系统卡片。 |
| [统一搜索](#统一搜索) | 输入「销售额」，点击「搜索」，查看分类和匹配理由。 |
| [指标维护](#指标维护) | 在交易维度查看销售额（`ORD00001`），将详情滚动到口径信息。 |
| [表资产详情](#表资产详情) | 打开全渠道销售汇总日表（`DWS_TRADE_SALES_STAT_1D`），将指针移到 `gross_sales_amount`。 |
| [血缘分析](#血缘分析) | 在快照 `demo-lineage-20261202-001` 中查看同一张表的作业详图。切换到表级简图，选上游三层，刷新并适应全部。 |
| [API 资产](#api-资产) | 打开订单详情查询 API（`ORDER_QUERY`），查看关联表和指标。 |

### 历史 AI 示例

下方的 AI 问答和指标研发图保留自隔离的 Remote 实例。该实例通过 HTTP 接入本地模型替身，使用 FastAPI 和 SQLite，检索、权限和引用核验由 DAP 执行。问答引用表 ID 22 的 `gross_sales_amount`（字段 ID 180）。研发示例使用独立合成的借阅指标 `MIV6279` 和底层登记 `LNX4107`、`BRW9502`、`RAL8530`，比较按日与按周去重读者数的两个分母。

### 复现指标研发图

在独立 checkout 按 [Community Demo](community-demo.md#init-only) 初始化全新的 Demo SQLite。启动[截图重放工具](../scripts/retail_eval/capture_metric_development.py)，它向该副本补入四条合成指标，并提供固定的规划与比较响应。

```bash
python -m scripts.retail_eval.capture_metric_development --database .demo/community-demo/community.sqlite
```

用[开发指南](../DEVELOPMENT.md#前端联调后端接口remote)启动 Remote 前端和该库的后端，以 Demo 管理员在 AI 管理录入仅供本地测试的合成密钥，保存工具打印的 Base URL、模型名 `dap-gallery-fixture`，启用问答和指标研发，并使用 Local 检索。以访客打开首页的「自定义研发目标」，输入工具打印的问题并点击「问 AI」。结果应显示 `MIV6279`、`a/b` 与 `a/c` 两个方案，以及日口径和分母为零的要求。

## 资产门户总览

首页聚合全部数据资产类型与统计，是进入平台的第一屏。

![资产门户总览](./images/readme/portal-home.png)

## 数据资产（主题表）

这张历史截图中的 30 张主题表按 DWD / DWM / DWS 分层，覆盖 8 个主题域，含中文名、负责人与字段数。

![数据资产列表](./images/demo-data-assets.png)

## 表资产详情

查看表基本信息、字段元数据（中文名 / 类型 / 主键 / 分区 / 枚举说明）与资产风险。

![表资产详情及命中的销售总额字段](./images/readme/table-fields.png)

## 表 DDL

自动生成建表语句与字段注释（PostgreSQL 方言），支持一键复制。

![表 DDL](./images/demo-table-ddl.png)

## 统一搜索

一个关键词可跨 **资产 / 字段 / 词根 / 指标 / API** 统一发现，并标注命中位置。

![销售额的跨资产搜索结果](./images/readme/asset-search.png)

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

![销售额指标的来源字段、计算口径和 SQL](./images/readme/indicator-detail.png)

## 上游卸数

9 个源系统中有 8 个已启用。卡片展示数据库类型、卸数计划和负责团队。

![上游卸数系统卡片](./images/readme/upstream.png)

## 血缘分析

以全渠道销售汇总日表为根，在同一 ACTIVE 快照浏览源表、明细表和中间表之间的表级血缘。

![全渠道销售汇总日表的三层表级血缘](./images/readme/lineage-table.png)

同一销售根切换到作业详图后，可以查看上游加工程序及下游消费。作业卡显示业务名称，技术键可在节点详情查看。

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
