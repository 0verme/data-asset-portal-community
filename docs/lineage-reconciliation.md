# SQL / Schedule 依赖对账 ADR

决策日期为 2026-12-02，关联 #731 与 #705。采用混合架构 C 的离线结果包。Toolkit 的 CLI JSON 包含计时与核心目标汇总，缺少稳定记录 ID、发布批次、展示分类和按 NORMAL 重算的目标摘要。新增独立导出适配器。已有采集和日批继续使用既有接口。

Toolkit 拥有静态 SQL 加工依赖、调度配置、Program Inventory 和 suppression 决策。比较键为环境及完整源、目标物理身份。两个 profile 是独立读取作用域。程序数、事实数和调度任务数仅作为证据。NO_INTERNAL_PROGRAM 表示在指定范围及验证条件下未观察到内部程序。对账无法证明作业执行情况或表的业务类型。

DAP 独立存储不可变发布记录及行，在一个数据库事务中切换当前发布。整包校验双侧 ACTIVE 观察时间、唯一身份、字段白名单、容量和目标摘要。缺失快照可发布带原因的不可用记录，清单不读取旧批。相同批次同内容重放不改变当前指针，冲突拒绝；查询可固定批次，遇到切换返回 409。P3 单独维护一个当前发布，限定一个环境和一对 profile。FULL 与 TARGETS 表示声明的读取范围。展示不设时间超限规则。

关系 ID 为紧凑 UTF-8 JSON 数组 [environment, source_table, target_table] 的 SHA-256。发布 ID 由生产者为一次不可变导出指定，跨批保留关系 ID。仅 NORMAL 进入正式计数；SELF_REFERENCE 优先于 SUPPRESSED 展示，保留最终状态与原始状态。验证空结果没有一致率。图谱从同一授权分页查询按需取数，有界叠加与正式 BFS 独立。

管理员发布和查看完整证据。普通目录用户仅能读取发布者显式授权公开的关系，且须同时具备表目录、血缘权限和菜单。严格匿名投影隐藏整个治理结果。目录摘要基于同一授权集合；公开投影仅有有界关系及状态，不提供内部批次、profile 或程序标识。发布应使用合成或经过审查的可公开身份。详情绑定由发布管理员显式映射并在查询时核验目录物理身份。

## 使用工作台

打开「血缘分析」，选择「依赖对账」。已带环境及 SQL 来源的表节点也可从详情直接进入。默认列表仅展示可见 NORMAL 差异。点击目标表切换到该表的正式上游。按目标、上游、目标 Schema 或状态筛选，点击关系证据查看原始、最终状态及目录详情。在目标范围打开差异叠加图，点击实际连线或使用键盘操作同页关系列表。图例同时使用文字、颜色和线型。双侧快照详情显示各自的 ACTIVE 批次、profile、观察时间与对账生成时间。

SQL Actual 来自静态解析；SQL_ONLY 可用于复核调度遗漏，SCHEDULE_ONLY 可用于复核额外配置。已抑制及自关联各有一个展开入口。关系摘要基于全批授权范围，列表总数对应当前筛选，分页和图谱的返回数另计。目标状态沿用 Toolkit 正式视图，指定范围内仅有排除证据的目标其正式差异数为零。工作台不计算运行健康度。

## 契约与查询

管理员使用带 `metadata:write` 的会话 POST 到 `/api/metadata/reconciliation/ingestions`。请求包含 Toolkit 的 `package`，可选 `catalog_visible`、经审查的 `public_relations` ID 数组和 `catalog_bindings` 物理名到 DAP 目录 ID 的映射。默认私有。游客和非管理员共享显式公开行，需目录与血缘读取权限，严格匿名目录返回 403，关闭公共目录时要求登录。仅管理员取得双侧批次、profile、classifier 及 provenance 数量。禁止把敏感资产的端点列入公开集合。

| GET 路径（前缀 /api/lineage/reconciliation） | 返回与边界 |
| --- | --- |
| /current | 当前批次令牌、覆盖、授权范围及正式摘要。可传 environment 和 sql_profile 约束节点来源。私有或无发布对目录用户返回 not_connected。 |
| /rows | 必传 batch。target_search/source_search 是字面子串，schema 为目标 Schema，target_table 为精确物理名。status 默认 DIFFERENCES，NORMAL、ALL 和五种展示分组均有独立含义。page 从 1 开始，size 最大 100。 |
| /overlay | 必传 batch 和 target_table，默认 NORMAL，最多 50 行，返回总量及截断标志。 |
| /relations/{relation_id} | 必传 batch。使用完全相同的授权集合，受限及不存在的关系均返回 404。 |

版本 1 验证生产者、UTC 可换算的显式时区、两个独立 profile、两侧 ACTIVE 观察、严格字段集、关系身份、全行数量与 SHA-256、目标覆盖和 NORMAL 摘要。完整行摘要按 relation_id 排序后以紧凑、键有序的 UTF-8 JSON 序列化。上限 50,000 行，Toolkit 紧凑包限 24 MiB，DAP 流式请求上限取部署限制和 32 MiB 的较小者。支持 FULL 和列出目标名的 TARGETS。导出在读取完成后再核对两侧 ACTIVE 的批次、时间及作用域。SQL 侧要求 complete FULL；Schedule 完整性限于已登记的 ACTIVE 配置读取范围。诊断包保留缺失侧错误码、SQL_SNAPSHOT_INCOMPLETE 或 RECONCILIATION_SNAPSHOT_CHANGED，不提供摘要。失败重试保留上次成功事务。

0019 在 0018 后创建 p_recon_batch、p_recon_target、p_recon_row。当前记录按 UTC generated_at、批次键降序确定，迟到的历史发布不会覆盖较新的观察。批次键是 collector 和 publication_id 的 JSON 数组哈希，发布内容哈希包含权限及绑定。已发布结果不可编辑，操作方需用新 ID 和新的生成时间发布更正。原业务快照、Metadata Ingestion V1 和 P2 遍历继续使用既有表。SQLite、PostgreSQL、MySQL 使用现有 Core 事务及 Alembic，DWS 使用独立增量适配器。

## 复现

离线生成需要 Toolkit；DAP 运行时无需安装 Toolkit。以下命令从 DAP 仓库根执行。

```sh
PYTHONPATH="/path/to/lakehouse-toolkit:." python -m demo.export_retail_reconciliation /tmp/retail-reconciliation.json
PYTHONPATH="/path/to/lakehouse-toolkit:." python -m demo.export_retail_reconciliation /tmp/missing.json --missing-side schedule
python -m unittest backend.tests.test_reconciliation
```

将生成文件原样作为 JSON POST 至管理员导入入口。仓库带有[可直接发布的零售离线包](../examples/metadata_ingestion/retail-reconciliation.json)。治理 SQL fixture 复用 38 条事实与 30 个原程序，单独添加一个重复表对的加工程序和一个自读程序。独立 Schedule fixture 有 6 条任务依赖，使用当前 SQL 批次的 005 Program Inventory 生成 suppression。当前实际生成 40 条唯一表对，正式摘要为 SQL 29、Schedule 5、MATCH 4、SQL_ONLY 25、SCHEDULE_ONLY 1；另有 SUPPRESSED 9、SELF_REFERENCE 1。30 个目标中 10 个一致、20 个存在差异。

[跨仓生产者](https://github.com/0verme/lakehouse-toolkit/pull/171) · [Viewer 通用 CSS part](https://github.com/0verme/lineage-viewer/pull/22) · [浏览器取证与隔离验收](lineage-reconciliation-acceptance.md)
