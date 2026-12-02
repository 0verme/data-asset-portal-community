# #715 目标证据完整性复验

R4 固定基线为 `b9d4c62dc4533af0025503c0c1741e8f8dc44bb0`。独立工作树从 `eef31abaaad37789bef054c60b7b4b4e59ed9352` 建立。两问的原始模型输出、检索截断、融合顺序、权威身份与正文已提取为[回归夹具](../../../backend/tests/fixtures/ai_ask_r4_completeness.json)。使用种子 SQLite 和真实 Local 管线，三个入口均比对相同的权威身份、引用和正文。运行 `python -m unittest backend.tests.test_ai_ask_r4_completeness backend.tests.test_answer_coverage backend.tests.test_answer_evidence backend.tests.test_ai_ask_hybrid` 可离线复现。

| R4 原问法 | 回查与选证 | 修复前 | 确定性回放 / 真实冒烟 |
| --- | --- | --- | --- |
| 按渠道和省份看每日销售总额与客单价，应该找哪张汇总表？ | 3 次检索，“渠道”截断。RRF 留下 20 项，详情读取 6 张父表中的 5 张，漏表 3、字段 3/20。“客单价”完整分支的表 13 与 22 均已回查，仅 22 的描述同时包含所问维度、日粒度、销售总额和客单价。首次选择 e3 | partial_answer | answered / answered，引用 table/22 |
| 销售额指标按打折前应付还是顾客实付汇总？取消的订单算吗？ | 3 次检索均完整，融合 17 项，详情读取 7 张父表中的 5 张，漏表 23、22 和字段 23/191、22/179。三个指标均已回查，唯一命名目标 ORD00001 的含义、登记口径、聚合公式和排除条件齐备。首次选择 e1 | partial_answer | answered / answered，引用 indicator/ORD00001 |

两问均保留 `verification.truncated=true`、`resultsTruncated=true`、`retrievalStatus=degraded`，生成阶段记录 `coverageReason=target_verified`。正文分别给出按渠道和省份汇总当日 GMV 与客单价，以及按优惠前应付求和、排除已取消订单、实付与售后退款另计。

## 双评分与待确认的金标提案

| 证据 | 原冻结规则 | 仅技术对比问法允许辅助引用 22/179 |
| --- | ---: | ---: |
| 历史 R1 / R2 / R3 | 17 / 17 / 16（各 28 问） | 保留历史记录 |
| 历史 R4 | 25/28 | 26/28 |
| 修复后，在 R4 数据库副本回放 28 问的原始模型输出 | 27/28 | 28/28 |

两次评分使用同一批 SSE、目录详情与冻结评分函数。提案仅适用于“ORD00001 如何汇总 gross_sales_amount？和 sales_amount 有什么区别？”，允许已核实属于表 22 的 179 作为辅助引用。自然语言 GMV 问法及其他问法维持原规则，179 始终是该提案的可选项。维护者确认后方可生成独立修订版本。本 PR 保留原金标与 R1–R4 成绩。

## 真实模型小样本

在独立 R4 SQLite 副本上，经 DAP 的 FastAPI SSE 入口、Local 目录和真实 DeepSeek HTTPS 接口串行执行。deepseek-flash、温度 0、thinking 关闭、max_tokens 3072、单次超时 60 秒、topK 10。此窗口使用 4/4 个 DAP POST、6/12 个真实供应商请求，6 次 HTTP 200，修正 0 次，供应商合计 3,607 tokens，DAP 额度消耗 3。

| 场景 | 供应商 HTTP | 权威候选 / 融合候选 | 终态与引用 |
| --- | --- | ---: | --- |
| 销售汇总表定位 | 200、200 | 18/20 | answered，table/22 |
| GMV 自然口径 | 200、200 | 13/17 | answered，indicator/ORD00001 |
| 从 RPT_RETAIL_DAILY 的 ORD00001 追溯到来源表和结果字段 | 200、200 | 4/4 | answered，报表、指标、表 22、字段 22/180，正文给出登记方向 |
| LUNAR_CRATER_ALBEDO | 0 次 | 0/0 | insufficient_evidence，零引用 |

## R5 冻结条件

另开获授权的冻结窗口，固定合并后的 SHA、金标版本、隔离数据库与服务配置。真实 28 问核对核心业务 12/12、精确统计 10/10、负例 6/6，以及正文要点、引用身份、SSE 终态和浏览器落点。继续核验同名、登记关系、权限与撤权、接入闭环。历史九问权威身份须保持 15/15。若采用原金标，单列技术 GMV 对比字段的裁决。External / Hybrid 的真实质量验收按其单独授权与范围记录。
