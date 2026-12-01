# ADR · 离线快照保留表、程序和目标表的完整配对

**决策**　Toolkit 的 FULL 业务物化行是权威来源。DAP 在 Contract 1.0 内保留逐事实直边和独立的程序拓扑，复用现有节点、边、证据列及原子 replace 事务。无需 DDL 或历史回填。Viewer 接收已授权的有界子图。

旧适配器把 A→JOB→X、B→JOB→Y 拆成四条读写半边，交换 X/Y 后导出相同。旧 reader 又组合共享作业的两侧，得到四种配对，并对每个结果写入 high。P0 的直边叠加对照产生六条结果。当前表图读取两条事实，详图读取四条读写边。

## V1 语义约定

| 关系 | 存储及消费 |
| --- | --- |
| business_fact_v1 | externalId 为生产者稳定事实键。sourceId / targetId 指向 table，evidence.type 为 business_fact_program，sourceRecordId 指向同快照 task。三者 attributes.environment / sourceProfile 匹配 source.namespace / name。同一三元组仅允许一个事实 ID。 |
| table_to_task / task_to_table | 作业的输入或输出。详图独立呈现每条关系。 |
| 调度依赖 | 保留生产者显式类型及方向，进入详图。 |
| 资产消费及引用 | 保留引用类型与端点，进入详图。 |

Toolkit 的 business_edge_key 已包含 environment、source_profile、源表、ProgramIdentity 和目标表。batch_id 属于快照。两个程序处理同一对表时，API 返回两个各有 programId 的事实。每个 viaJobs 只含该程序的显示名。table 节点同时发送 schema。Toolkit 业务行没有评分，发送 unknown。API 沿用 Public Catalog 鉴权及证据过滤，programId 只从已解析的程序节点取得，sourceRecordId 和 diagnostics 留在持久化层。

数据库按 snapshotId、方向、边类型过滤后再执行行数限制。表图只遍历 business_fact_v1，详图遍历其他关系。保留 DWF 上游截止、节点预算、边预算以及 truncated。业务事实集合完整的 Toolkit adapter v2，或有明确事实返回的局部查询，其表图带 businessFactStatus=explicit。其他表图返回 unverified。此状态与截断、无 ACTIVE、根缺失及权限错误分别处理。

## 接入、兼容及回退

| 生产者 → 消费者 | 运维结果 |
| --- | --- |
| 旧 V1 → 新 DAP | 原始作业、调度和引用在详图可查；缺少可验证归因的表图提示切换详图。历史显式自定义边也可在详图检查。 |
| 新 Toolkit → 新 DAP | 先 dry-run，再导入一份完整快照。相同来源、导入身份和内容重放返回 already_applied；同身份异内容冲突。 |
| 新 Toolkit → 旧 DAP | 旧 reader 会生成虚假配对。必须先升级消费者。 |

1. 保存现有完整快照和参数库备份，升级 DAP，先核对旧 V1 的详图和 unverified 提示。
2. 升级 Toolkit，在目标环境及 source profile 重新导出完整 ACTIVE FULL。adapter v2 的快照 ID 与 v1 分离，允许同一 Toolkit 批次重新发布。先比较源事实数、边数、字节数，再做 DAP dry-run；授权发布后检查两种视图。
3. 回退时保留新 reader，使用已留存的上一份完整包，以新的导入身份重新 dry-run / replace。重复原 importId 只会返回 already_applied，不会重新激活。若必须回退 DAP 版本，先恢复旧包并停用正式表图消费，旧 reader 的虚假配对风险随版本回退恢复。

当前数据库只保留一个全局 ACTIVE。不同作用域依次发布会替换可见快照；并行保留多个环境/来源需要复合作用域 ACTIVE、读 API 的 scope 参数、迁移与并发发布设计，留待维护者确认。此 ADR 不授权生产重导、部署或 P2 上线。

## 可复跑证据

公共 fixture 为 examples/metadata_ingestion/toolkit-business-facts.golden.json。安装两个仓库的测试依赖后，在 DAP 根目录运行：

```sh
python -m examples.metadata_ingestion.verify_toolkit_facts /path/to/lakehouse-toolkit
python -m unittest backend.tests.test_metadata_ingestion backend.tests.test_lineage_persistent_read backend.tests.test_lineage_core_queries
```

回放从合成 DWSBusinessEdgeRow 调用实际 exporter，逐字节校验 golden，经过 DTO、dry-run、事务写入、临时 SQLite、FastAPI 路由和证据过滤。真实 DWS 环境需独立验收。
