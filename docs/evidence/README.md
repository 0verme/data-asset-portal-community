# 验收证据索引

这里的记录按各自写明的版本、数据集和环境解读。当前产品行为查[文档中心](../README.md)，每次变更的实际验收查对应 PR 和 CI。新增验收材料按[贡献规范](../../CONTRIBUTING.md#文档与验收产物)留存。

## 机器消费入口

| 材料 | 消费者与用途 |
| --- | --- |
| [#701 召回重放基线](../../scripts/retail_eval/fixtures/r2-local-recall-baseline.json) | [零售问答重放](../../scripts/retail_eval/answer_replay.py)读取逐题证据，夹具与历史原件逐字节相同；执行方式见[零售问答评测](../ai-ask-retail-eval.md)。 |
| [官网就绪度快照](../../website/evidence/readiness.json) | [官网构建](../../website/build.mjs)通过[就绪度加载器](../../website/scripts/readiness.mjs)验证并生成首页读数。[快照维护方式](../../website/README.md#更新资产就绪度) |
| [问答契约和指标研发夹具](../../backend/tests/fixtures/) | [后端 SSE 契约测试](../../backend/tests/test_ai_ask_sse_contract.py)、[前端契约测试](../../frontend/src/api/aiAskExecutionContract.test.ts)和[指标研发测试](../../backend/tests/test_indicator_development_execution.py)。[浏览器夹具](../../frontend/e2e/fixtures/)供 Playwright 使用。 |
| [元数据接入样例](../../examples/metadata_ingestion/)与[快照 wire 样例](../../examples/catalog_snapshot/wire-v1.json) | 对账、覆盖、审计、Toolkit 事实和机器候选回归读取对应的合成输入；部分材料也供 [Demo 治理种子](../../demo/seed_governance.py)与[浏览器 Remote 夹具](../../frontend/e2e/fixtures/lineage_remote.py)使用。 |

## 保留与复跑

#701 重放输入随消费者放在 `scripts/retail_eval/fixtures/`。原 [#701 历史路径](https://github.com/0verme/data-asset-portal-community/blob/d4b557f9c3217d20e360613f8905f1571d2d8803/docs/evidence/701-local-recall/replay.json) 固定在 A3 合并树。官网就绪度与案例媒体按原绑定取证；测试、Demo seed、历史页和外部链接依赖的其他材料沿用既有路径。新的产品截图独立用于画廊和 README。

## 历史验证

| 主题 | 记录 |
| --- | --- |
| 问答召回、选证和完整性 | [#701](701-local-recall/README.md) · [#704](704-answer-selection/README.md) · [#715](715-answer-completeness/README.md) |
| 工作区、品牌与推荐 | [#709](709-workspace-shell/README.md) · [DAP Nebula](dap-nebula/README.md) · [#716 研发开关](716-admin-switch/)与[首页](716-home/) · [#763 推荐](763-recommendations/README.md) · [#777 推荐分组](777-home-recommendation-groups.webp) |
| 血缘浏览与性能 | [#720](lineage-720/README.md) · [#742](lineage-742/README.md)及 [v2](lineage-742-v2/README.md) · [血缘工作台](../lineage-workbench.md) · [下游影响](../lineage-impact-acceptance.md) |
| 血缘接入与治理 | [依赖对账](../lineage-reconciliation-acceptance.md) · [解析覆盖](../lineage-coverage-acceptance.md) · [血缘审计](../lineage-audit-acceptance.md) · [静态来源候选 #805](https://github.com/0verme/data-asset-portal-community/issues/805#issuecomment-7470624737) |
| 字段映射、零售与交付 | [字段映射测量](../field-mapping-measurement.md) · [零售完整性](../retail-integrity-691.md) · [串行交付记录](../serial-closure-2026-10-17.md) |
| 界面对照 | [AI 字段引用](../ui-evidence/ai-field-citation/) · [品牌设置](../ui-evidence/header-brand-space/) · [血缘示例](../ui-evidence/lineage-showcase/) · [数据仓库](../ui-evidence/p2-data-warehouse/) · [公共界面基础](../ui-evidence/shared-foundation/) · [公共工作区侧栏](../ui-evidence/shared-workspace-sidebar/) |
| 官网案例取证 | [问答案例](../../website/evidence/ask-field.json) · [目录案例](../../website/evidence/catalog.json) · [接入案例](../../website/evidence/ingestion.json)。记录的证据版本随案例取样。 |

面向用户的产品图见[界面截图](../screenshots.md)。
