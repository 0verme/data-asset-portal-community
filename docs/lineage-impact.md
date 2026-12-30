# 下游影响分析

在「血缘分析」中，从根表或节点详情选择「下游影响分析」。清单里的每一项都能追溯到根表，点击「在图中定位路径」可单独查看这条路径。具有当前目录身份的资产可直接打开详情。探索图的方向、已加载范围和边数均不参与影响计算。

## 查询与统计

`GET /api/lineage/impact?rootId=…&snapshotId=…&depth=3&maxNodes=100` 返回 `{data: …}`。根必须属于当前 ACTIVE 快照。可选的 `snapshotId` 是一致性前提，工作台始终传入。每次请求在同一 DAP 参数库事务内选定快照，在返回前复核 ACTIVE。目录登记反映查询时点，见 `catalogObservedAt`。

| 参数或字段 | 含义 |
| --- | --- |
| depth | 0–5，默认 3。根为第 0 层，仅限制加工跳数。已发现表还可连接一跳消费登记，再经指标连接报表。 |
| maxNodes | 1–300，默认 100。根、加工表、消费资产共用预算，优先保留加工表。逐层读取正式事实，最多物化 `16 × maxNodes` 条事实及边界探针。 |
| assetType | 可选 table / indicator / report / push / api，仅筛选返回的 items ID。assets / paths 保留重建证据链所需的已授权上下文。 |
| snapshot / root / visibility | 快照 ID、生成时间、可披露的来源作用域、起始表和当前权限投影。 |
| coverage | snapshot 表示已配对 Toolkit adapter v2 所发布的作用域。local 仅表示本根发现了正式边。unverified 表示没有可验证的下游加工事实。后两种均不能证明快照全量。 |
| summary | direct 为最短加工距离 1 的唯一表数，indirect 为距离 ≥2 的唯一表数，maxDepth 为已验证的最远加工距离。layers 按显式数仓分层分布，空键为未登记。根表不计数。 |
| consumers | 每类单列去重数量、接入或可见状态。每个数量只描述登记的关联。指标登记读取不全时，依赖指标的报表同时标为 partial，已核实的直接报表仍保留。加工遍历截断或节点预算丢弃某类证据路径时，相应的已登记数量仅为发现数。partial 且尚未发现时返回 null，权限受限和未绑定来源也返回 null。 |
| paths / assets / items | 每个已发现资产保留一个前驱；沿 target → source 可复核到根。按层遍历，菱形、多路径和环按稳定 ID 去重。同一保留加工跳的多程序事实独立列出，保留每个事实 ID、程序与原 confidence。清单在最多 299 个结果内筛选、分页。 |
| truncated / reasons | depth、maxNodes、edgeBudget、catalogBudget 分开报告。边界探测仅发现已访问表时视为自然终点。读取预算不足以继续证明时提前停止。 |
| tableCountsComplete | 只有获得快照覆盖证明且加工遍历穷尽时为 true。此时零张下游表才可解释为该快照内没有下游加工影响。 |

未验证时加工统计为 null。界面仅在 `coverage=snapshot` 且 `tableCountsComplete=true` 时展示加工统计的零值；局部范围或截断不能确认的零值显示「未知」，无可核验事实显示「未验证」，深度为 0 且无完整结论时显示「不适用」。已发现的正数仍展示，并标明范围。Public Demo 销售汇总的消费关系不能证明没有下游加工表。没有 ACTIVE 为 404 NO_ACTIVE_SNAPSHOT，根缺失为 404 LINEAGE_NOT_FOUND，快照不匹配为 409 LINEAGE_SNAPSHOT_CHANGED，访问范围不允许为 401/403，来源故障为 503，非法查询为 422。页面会取消失效请求，切回窗口或保持可见满一分钟会按原快照复核。

## 权威关系与目录身份

| 传播方向 | 接受的证据和绑定 |
| --- | --- |
| 表 → 表 | 同快照 business_fact_v1、business_fact_program、表端点和 task 归因。根、目标表、程序匹配 environment / sourceProfile。仅沿原始 source → target 传播。 |
| 血缘表 → 目录表 | 显式本地 assetId 或同来源 source_key + table 类型 + external_id，再核对物理名和 schema。另可用同作用域的显式指标登记与该指标的目录来源相互核验，要求唯一目录 ID、精确 schema 与稳定表码。 |
| 表 → 指标 | 当前 p_indicator_source.source_asset_id；若有字段，核验字段仍属于该表。没有有效多源登记时采用指标自身的旧版稳定来源 ID。也接受同作用域 indicator 边及当前存在的 indicatorId。 |
| 表 → 报表 | 当前报表的 relatedTables 中显式 assetId。 |
| 指标 → 报表 | 当前报表的 relatedIndicators 中显式 indicatorId，且前驱指标可见可达。与直接表引用重复时保留较短路径。 |
| 表 → 推送 | 当前快照的显式 push 边指向同作用域 push_job，jobCode 与可选 systemCode 须唯一解析到当前作业和所属系统。返回作业字段详情的稳定路由。`assets[].name` 展示已唯一解析的作业编码，原 `assets[].id` 和路径引用不变。没有显式登记时，推送覆盖未知。 |
| 表 → API | p_api_relation 明确登记 relation_type=table，target_code 在有效目录中唯一且与已绑定源表精确对应。含义为 API 台账中的表关联；该模型没有 SQL 调用或运行流量证据。 |

迁移 0018 新增有序非唯一索引 `(snapshot_id, kind_code, source_node_id, edge_id)`。旧版应用可继续读取同库，不需重导事实。

报表 JSON 没有可跨方言复用的反向索引，每次按主键有界读取登记记录。各类目录读取上限为 `min(1200, max(64, 4 × maxNodes))` 加一条探针；截断结果保留来源说明。相似名称、字段同名、标签、主题域、JOB 两侧读写半边及非正式表边均不产生加工路径。

沿用 Public Catalog、当前有效 RBAC 权限和菜单可见性。在读取各类登记之前裁剪模块，隐藏的指标不能作为进入可见报表的中间节点。推送仅使用公共作业目录字段。严格投影使用不含物理身份的路径和证据引用，省略来源作用域和程序名。保持单 ACTIVE 快照；没有来源绑定的目录表不通过名称自动匹配。

## 验证

```sh
python -m unittest backend.tests.test_lineage_impact backend.tests.test_lineage_impact_scale
node frontend/scripts/verify-lineage-impact-remote.mjs http://127.0.0.1:PORT /tmp/impact-evidence
```

浏览器脚本需要已启动的 Remote 前端和临时 FastAPI 数据库。默认从 DWD_TRADE_ORDER 进入，并跟随 RPT_RETAIL_DAILY 的目录详情。可通过第三、第四个参数指定合成根表名和报表码。规模测试在临时 SQLite 中加入 4,000 扇出和 4,000 跳链，记录实际返回给 reader 的 SQL 行数、SQLite VM 指令抽样与服务调用耗时。四种视口的图谱、摘要、证据、完整操作录屏及数据库实测见[验收记录](lineage-impact-acceptance.md)。
