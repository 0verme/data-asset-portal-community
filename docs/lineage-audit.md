# 血缘审计工作台与 Audit V1 契约

## 使用工作台

打开血缘分析，选择「血缘审计」。默认打开最近发布的来源，可在「切换审计来源」同时指定 environment 与 source_profile。摘要、筛选后的分页清单、证据和定位均使用当前用户被授权的事实集合。刷新会重新选择当前批次。证据含每条事实的规则、策略版本及可核验批次。管理端可以看到经白名单检查的物理定位符。程序与表在当前可信图谱存在显式绑定时，可从证据返回该节点。目录详情使用已核对的本地 asset_id。搜索匹配原始作业标识或目标表，不按展示名检索。零售演示作业的原始标识可在证据详情查看。

![零售样例审计工作台](images/lineage-audit/list-1920.png)

## 领域与来源

Toolkit 的 `ProgramLineageAuditor.detect_facts()` 从 Physical DAG 产生 AuditFact。AuditPolicy 和 AuditPolicyResult 在同一事实身份上附加风险等级、策略版本及处置。持久化 LineageIssue 后，DAP 读取的是已核验 ACTIVE 批次的 `lineage_issue` 投影。confidence 描述 detector 的证据充分性。HIGH 数量只统计权威风险字段值 HIGH。处置沿用 OPEN、ACCEPTED、FALSE_POSITIVE、RESOLVED，四种均可保留事实。生命周期 NEW、PERSISTING、RESOLVED 属于跨快照演进；该包声明 NOT_PROVIDED。界面里的已解决只统计当前 ACTIVE 记录的业务处置。数据接入及工作台全程只读消费处置。

| 类型 | 中文 / English | 业务含义 | 权威证据 | 可关联目标与限制 |
| --- | --- | --- | --- | --- |
| `ORPHAN_BRANCH` | 孤立分支 / Orphan branch | 已写入预期目标，另一个终止分支无法到达该目标。 | Physical DAG 逆向可达性、branch_sink | 预期目标 |
| `MULTI_SINK_CANDIDATE` | 多个结果候选 / Multiple sink candidates | 检测到多个终止写入候选，需结合程序用途核验。 | 物理终点与业务边界分类 | 有预期目标时 |
| `TARGET_NOT_FOUND` | 未找到预期目标 / Expected target missing | 预期目标未写入，缺少明确的替代业务终点。 | 预期目标与实际写入集 | 预期目标 |
| `TARGET_MISMATCH` | 目标不匹配 / Target mismatch | 预期目标未写入，检测到其他明确业务终点。 | 预期目标、实际业务终点与写入目标数 | 预期目标 |
| `CYCLE_DETECTED` | 循环依赖 / Dependency cycle | 物理 DAG 存在多节点强连通分量。 | Physical DAG 强连通分量及节点数 | 无单一目标 |
| `SELF_REFERENCE` | 自引用 / Self-reference | 检测到同一物理节点读取并写回自身。 | 同一 source/target 的 PhysicalEdge | 限定名自引用表 |
| `LINEAGE_BRANCH_BROKEN` | 历史分支断裂 / Previously connected branch broken | 历史演进记录表明先前可达预期目标的分支已中断。 | evolution 的历史分支转换记录 | 有预期目标时 |
| `STATIC_EMPTY_QUERY` | 静态恒空查询 / Statically empty query | 静态证据证明该查询块恒空，业务意图需单独核验。 | 查询块静态判定及语句、查询块序号 | 该语句的限定名目标 |
| `UNCLASSIFIED_FORMAL_SOURCE` | 未分类正式来源 / Unclassified formal source | 通向业务资产的源节点缺少正式边界分类。 | 节点角色、入度及出度 | 未分类，保留未绑定 |
| `UNCLASSIFIED_FORMAL_SINK` | 未分类正式终点 / Unclassified formal sink | 业务资产可达的终点缺少正式边界分类。 | 节点角色、入度及出度 | 未分类，保留未绑定 |
| `DYNAMIC_WRITE_TARGET_UNRESOLVED` | 动态写入目标未确认 / Unresolved dynamic write target | 静态分析无法确定该语句的动态写入目标。 | 动态目标诊断及语句序号 | 目标未知 |

所有类型均携带程序身份。表只取结构化的 target_table、expected_target 或 target 中的合规限定名。物理环成员、临时节点、恒空查询块和动态目标只能提供定位证据。每一类型均可通过已绑定程序定位；仅在表有明确绑定时还可通过表定位。V1 的图谱按钮要求绑定节点已经出现在当前子图，保持按需查询预算。即使目标表未写入，预期目标也可以作为调查入口。检测并未声称该程序与目标之间存在新的加工边。

## 离线包、发布与权限

`POST /api/metadata/audit/ingestions` 使用管理员会话及 `metadata:write`。可重放请求见[合成发布包](../examples/metadata_ingestion/retail-audit.json)，生产者实现见 [Toolkit 导出](https://github.com/0verme/lakehouse-toolkit/pull/173)。

| 字段组 | 内容 |
| --- | --- |
| package | contract_version 为 1，collector 为 lakehouse-toolkit，publication_id、environment、source_profile、generated_at，覆盖完整来源或 program_scope |
| 快照与可用性 | ACTIVE、lineage batch_id、observed_at 带时区。error 为 null 或明确诊断，history 和 lifecycle 为 NOT_PROVIDED |
| rows | 稳定 key、类型、程序、confidence、rule_version、severity、policy_version、disposition、目标、类型定位和安全证据计数 |
| manifest | 依 stable_key 排序后用 UTF-8 紧凑、键排序 JSON 计算 rows_sha256；验证行数、唯一性和身份 |
| 公开与目录 | catalog_visible 默认 false，public_facts 明确批准可公开的整条程序、目标、规则与证据摘要。catalog_bindings 显式关联目标表 ID |
| 图谱 | graph_snapshot 与 graph_bindings 同时提供；table:限定名或 task:程序身份指向确切 node_id。读取时核对 ACTIVE、来源、节点类型、身份和图谱快照 |
| 预算 | 生产者 50,000 行、24 MiB，DAP 同一行数限额、32 MiB HTTP 上限及已配置的更低全局限额。SCC 成员最多 512 个，定位内容总长最多 32 KiB |

程序身份最长 512 字符，支持 Toolkit 规范化的 Subversion 仓库相对 Python 文件名。私有工作区根路径、盘符、URL 和父目录跳转均被拒绝，管理员应逐条审核相对程序身份的公开范围。程序文本搜索在发布和查询时使用同一 Unicode casefold 规则。精确筛选、返回结果与稳定键均使用原始身份。

事实键复算沿用 Toolkit 的 program/branch/node/cycle 规范 JSON。基础部分是 environment、source_profile、program_name、issue_type 和 scope。branch 使用 branch_sink，node 使用 node_key，cycle 使用去重排序的 cycle_nodes。时间、批次、策略、处置、消息和证据均独立于身份。发布键将 collector、来源范围和 publication_id 绑定，内容哈希还包含公开和绑定决策。相同发布重放返回 already_applied，内容或授权变更返回 409。新的授权决策需要新发布。每个来源独立按 generated_at UTC 及批次键选取最新。分页及详情固定批次，在同来源发生切换时返回 409。

目录访问沿用 P3 的权限投影。普通读者只获得获准行的计数和结构化证据摘要，无法通过详情枚举隐藏事实。匿名 strict/disabled 和缺少权限的请求受现有目录策略控制。私有发布返回 403。公开范围空结果使用「当前授权范围内无可见问题」。完整来源无问题、单程序范围无问题分别说明范围。原始 message、源码、SQL、谓词、操作人、连接信息和任意 evidence JSON 均在导出和接入边界剔除或拒绝。

## 查询接口

| GET 路径 | 参数及结果 |
| --- | --- |
| /api/lineage/audit/current | 可选 environment + source_profile。返回 not_connected、unverified、failed 或 ready，已核验时返回授权摘要与 manifest 元数据 |
| /api/lineage/audit/issues | batch 必填；search、issue_type、severity、confidence、disposition、schema、program、target_table、lifecycle；V1 唯一支持的 lifecycle 筛选是 NOT_PROVIDED |
| /api/lineage/audit/issues/{stable_key} | batch 必填。返回同一可见事实及权限投影、规则策略、目录和绑定节点。记录不可见时 404 |

列表单页最多 100 条，可翻阅前 5,000 条；超过时显式返回 truncated、accessible 与当前授权范围的 total。无 ACTIVE、范围无法核验、读取期间切换和采集失败使用不同原因码。写入校验失败返回 422，容量失败 413，冲突 409，存储失败 503。失败写入不会替换上次成功快照。网络或服务失败显示请求错误，保留重试入口。

## ADR 与数据库迁移

沿用 P3 的离线发布、Core 事务、请求体限制、RBAC 及可重试 DDL 校验。在 main 的 `0019_reconciliation` 后追加 `0020_lineage_audit`。独立的 p_audit_batch 和 p_audit_fact 分别持久化不可变 manifest 及权威事实，按来源/时间、批次/公开/类型、目标、程序建立索引。P1 业务表、P2 遍历和 P3 对账继续读取各自模型。多行写入和批次头在同一事务提交。MySQL 中断后可对兼容的已建表/索引继续升级。DWS/GaussDB 通过离线基线和独立适配器检查。平台采用前向迁移，应用回退到旧版本后可保留独立表。如需恢复旧数据库结构，从升级前备份恢复。解析覆盖由后续 `0021_lineage_coverage` 提供，组合验证见[解析覆盖验收](lineage-coverage-acceptance.md)。当前部署目标以[迁移 CLI](../backend/schema/README.md#初始化与增量执行)为准。

## 复跑

在 DAP 的 Python 环境安装后端依赖，将 Toolkit 源码加入 PYTHONPATH，再用下列命令生成独立测试数据和验证审计模块。前端使用 Remote 模式。

```sh
PYTHONPATH=.:../toolkit python -m demo.export_retail_audit /tmp/retail-audit.json
python -m unittest backend.tests.test_lineage_audit
```

也可以在隔离 SQLite 上用 `demo/seed_sqlite.py --with-governance` 装载仓库已有的零售演示和 `retail-audit.json`，启动 FastAPI 和 Remote 门户。设置隔离管理员的 `DAP_TEST_USER` 和 `DAP_TEST_PASSWORD_FILE`，运行 `node frontend/scripts/verify-audit-remote.mjs <Remote门户地址> <仓外输出目录>`。脚本通过「搜索原始作业标识或目标表」或「Search original job identifier or target table」查询订单作业，核对清单上的业务名、标题提示中的原始标识及详情中的稳定事实身份。

[隔离验收、四档截图及完整录屏](lineage-audit-acceptance.md)
