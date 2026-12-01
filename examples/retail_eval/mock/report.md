# DAP 零售问答评测 · mock

结果 **FAIL (sample_failed)** · 真实模型执行状态 **NOT RUN**

- 数据集 retail-v1 · SHA-256 `83f027ca942b10b09d8529927021b21024afd750e615e938c2390bd248143ea8`
- 基线 {'table': 30, 'field': 251, 'indicator': 16, 'report': 8, 'api': 10} · 目录实测 {'table': 30, 'report': 8, 'indicator': 16, 'api': 10, 'field': 251}
- 种子摘要 `8700c9c9bb03373585da539ddc175c95888b980047fb05a1835fab915032f2cd` · 预检 PASS
- DAP v0.2.8 · 构建 0b384b2025cae873d861a2f30e04eacca3b0a8b7
- 目标模式 local · 实测配置 local
- 模型标识 deterministic-first-candidate · 索引代次（操作者声明） NOT RUN
- 问答预算 5 · 已发起 5 次

| 指标 | 值 | 分母 / 样本量 |
|---|---:|---:|
| recall@10 | 1.0 | 3 |
| citationPrecision | 0.6667 | 3 |
| requiredPointCoverage | 0.75 | 8 |
| exactCountAccuracy | 1.0 | 2 |
| sseTerminalIntegrity | 1.0 | 5 |
| timeoutRate | 0.0 | 5 |
| p50LatencyMs | 24.26 | 5 |
| p95LatencyMs | 32.71 | 5 |

## sales-table · 第 1 次

DWS_TRADE_SALES_STAT_1D

- 预期 answered · 引用 table/22
- 实际 answered · 引用 table/22
- SSE completed · 32.71 ms · PASS
- ✓ DWS_TRADE_SALES_STAT_1D
- ✓ 全渠道销售汇总日表
- `/data-warehouse/DWS_TRADE_SALES_STAT_1D?assetId=22` · 入口 HTTP NOT RUN · 详情身份 True · 浏览器 NOT RUN

## gross-field · 第 1 次

gross_sales_amount

- 预期 answered · 引用 field/22/180
- 实际 answered · 引用 table/22
- SSE completed · 26.39 ms · citation_mismatch, missing_point
- × gross_sales_amount
- ✓ DWS_TRADE_SALES_STAT_1D
- × 优惠前 / 折扣前 / 折前
- `/data-warehouse/DWS_TRADE_SALES_STAT_1D?assetId=22` · 入口 HTTP NOT RUN · 详情身份 True · 浏览器 NOT RUN

## order-api · 第 1 次

ORDER_QUERY

- 预期 answered · 引用 api/ORDER_QUERY
- 实际 answered · 引用 api/ORDER_QUERY
- SSE completed · 24.26 ms · PASS
- ✓ 订单详情查询 / ORDER_QUERY
- ✓ GET
- ✓ /demo/orders/{orderId}
- `/api-assets/ORDER_QUERY` · 入口 HTTP NOT RUN · 详情身份 True · 浏览器 NOT RUN

## table-count · 第 1 次

数据表总数是多少？

- 预期 metadata_count_answered · 引用 —
- 实际 metadata_count_answered · 引用 —
- SSE completed · 6.47 ms · PASS
- 统计预期 `{'metric': 'table_count', 'value': 30, 'filters': {}}` · 实际 `{'metric': 'table_count', 'value': 30, 'filters': {}}`

## report-count · 第 1 次

报表资产总数是多少？

- 预期 metadata_count_answered · 引用 —
- 实际 metadata_count_answered · 引用 —
- SSE completed · 1.77 ms · PASS
- 统计预期 `{'metric': 'report_count', 'value': 8, 'filters': {}}` · 实际 `{'metric': 'report_count', 'value': 8, 'filters': {}}`
