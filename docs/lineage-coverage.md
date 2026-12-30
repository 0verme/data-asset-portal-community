# 解析覆盖 · 接入契约与 ADR

2026-12-02。「血缘分析」中的「解析覆盖」展示一次观察中各阶段的程序数和产出。模块就绪度衡量资产目录的接入情况，使用自己的分母。来源与实现见 [DAP #735](https://github.com/0verme/data-asset-portal-community/issues/735) 和 [Toolkit 导出适配](https://github.com/0verme/lakehouse-toolkit/pull/172)。

## 观察集合和公式

以 environment、source_profile、program_name 组成的 Toolkit ProgramIdentity 去重。作用域限定到一个输入批次和一个来源。程序名仅在 Toolkit 内存中参与集合运算。

| coverage_scope | 形成条件 | 分母 |
| --- | --- | --- |
| ALL_PROGRAMS | provider 扫描完整，收到 DAG 的身份集合与 provider 输入集合相等 | 该集合的 parsed_programs |
| REBUILT_PROGRAMS | provider 扫描完整，实际重建身份为输入集合的真子集 | 该次重建的 parsed_programs |
| UNVERIFIED | provider 输入截断、缺少可核实的分母或仅有旧版混合口径报告 | 不计算覆盖率 |

覆盖率 = programs_with_lineage_edges ÷ parsed_programs。每个形成至少一条正式边的观察程序贡献一个分子。API 返回 0 到 1 的数值，前端按语言格式化。分母为零时返回 null；分母非零且没有正式边时返回 0。没有“适用程序”分母或多批累加算法。一个程序出现正式边仅说明该程序有可信产出，不能据此断言全部语句均可解析。

## 权威字段矩阵

旧 JSON 的 total_programs、程序命名计数面向 provider；增量 parsed_programs 与 DAG 计数面向 rebuild；lineage_edge_count 可能包含 retained edges。已有主任务的分子和分母不能直接配对。可选的 scoped_coverage.observe_run 在一次正常增量物化的回调中按重建身份调用原有累计器，成功发布后取得批次。转换 CLI 再读聚合 JSON，无需访问源程序。

| 观察或阶段 | 程序字段 | 产出字段及单位 |
| --- | --- | --- |
| Provider | source_program_count（本次提供的不同程序） | 输入规模，增量时另列 |
| ProgramSource | scoped profiles[].total_programs 与 parsed_programs 必须相等 | 实际观察程序 |
| SQL Candidate | programs_with_sql_candidates | sql_candidate_count，静态候选 |
| SQL Step | programs_with_sql_steps | sql_step_count，步骤 |
| Write Target | programs_with_write_target | write_target_count，有目标的步骤次数；相同目标可多次出现 |
| Physical DAG | programs_with_physical_nodes、programs_with_physical_edges | physical_node_count、physical_edge_count，按 DAG 累计的节点和边 |
| Business Lineage | programs_with_lineage_edges | lineage_edge_count，属于观察程序的正式关系 |
| 合法技术边界 | programs_with_business_boundary_only | 有物理边、无正式边、无审计问题且满足 Toolkit 边界定义的程序 |
| Program name | target_resolved、target_unresolved；step_resolved、step_missing、step_invalid；custom_suffix | 程序；前两组各自划分观察集合，自定义后缀可重叠 |
| 多步命名 | multi_step_target_count、non_contiguous_step_groups | 拥有多个不同序号、序号有间断的逻辑目标数 |
| 单目标最多步骤 | max_steps_per_target | 同一逻辑目标下不同命名步骤序号的最大个数 |

字段来自 Toolkit 的 ProfileCoverage，新增证据包括 observation_version、执行 batch_id、pipeline_version、observed_at、generated_at、complete 和 source_program_count。观察阶段复用已建 DAG；命名与多步计数随观察程序集合过滤。各阶段分别计量。实际全量样例有 3 个程序具有写入目标、4 个程序形成物理节点，适合阶段矩阵。

## 原因与交叠

failure_reasons 仅在没有物理边的 DAG 上按 primary_failure_reason 选取一个主因。lineage_failure_reasons.NO_LINEAGE_EDGE 仅计已有物理边、没有正式关系且不满足合法边界条件的程序。两组在一个完整观察中互斥；同一程序还可以有命名诊断或多个审计事实。图表只展示原始程序数。主因缺乏足够信息判断责任归属时保留原码，元数据缺失、业务上是否需要加工等更细分类须有额外权威事实。

| 固定 code | 中文含义 | English |
| --- | --- | --- |
| EMPTY_SCRIPT | 程序内容为空 | Empty script |
| PYTHON_PARSE_FAILED | Python 结构无法解析 | Python parse failed |
| PYTHON_PARSE_RECOVERED | Python 结构恢复后仍无物理关系 | Recovered Python parse without a physical edge |
| NO_SQL_CANDIDATE | 未发现静态 SQL 候选 | No SQL candidate found |
| SQL_CALL_NOT_RECOGNIZED | 未识别的调用形式 | Unrecognized SQL call |
| SQL_ARGUMENT_DYNAMIC | 参数或写入目标无法静态确定 | Dynamic SQL argument or write target |
| SQL_ARGUMENT_MISSING | 调用缺少 SQL 参数 | Missing SQL argument |
| SQL_ARGUMENT_NOT_SQL | 参数未识别为 SQL | Argument not recognized as SQL |
| SQL_RETURN_DYNAMIC | 返回的 SQL 无法静态确定 | Dynamic SQL return value |
| SQL_RETURN_NOT_SQL | 返回值未识别为 SQL | Return value not recognized as SQL |
| NO_SQL_STEP | 候选未形成步骤 | No SQL step extracted |
| READ_ONLY_SQL | 只读，无写入关系 | Read-only SQL |
| WRITE_TARGET_NOT_FOUND | 未识别写入目标 | Write target not found |
| TARGET_WITHOUT_SOURCE | 已有目标，未找到来源 | Target without a source |
| UNSUPPORTED_STATEMENT | 语句类型暂不支持 | Unsupported statement |
| NO_PHYSICAL_EDGE | 解析步骤未形成物理关系 | No physical edge |
| NO_LINEAGE_EDGE | 非边界的物理关系未产出正式边 | No formal edge after excluding boundary-only programs |

只读、无候选与合法技术边界可对应正常的非加工程序。一个动态目标可以与同一程序的其他静态语句共存；主因表覆盖零物理边程序，语句级问题应查看独立审计报告。当前枚举没有独立的 MISSING_SCHEMA 原因。

## 发布、权限与读取

1. 在有明确来源范围的观察任务中使用 Toolkit scoped_coverage.observe_run，传入显式 store、来源范围、批次、带时区的时间及扫描完整性。它执行该次正常物化。样例使用临时 SQLite store。
2. 执行 `python -m tools.integrations.export_dap_coverage --report observation.json --environment DEMO --source-profile coverage-fixture --publication fixture-all --output coverage.json`。
3. 由具有 metadata:write 权限的管理员把 JSON POST 到 `/api/metadata/coverage/ingestions`。请求体包含 package、package_sha256 和 catalog_visible。默认私有；显式公开表示批准整个聚合包里的来源标签、批次标识、时间和计数对有血缘和表目录访问权限的读者可见。只接受发布可见的标识符，不传 SQL、程序名或自由文本。
4. `GET /api/lineage/coverage/current` 返回当前授权观察的摘要、stages、reasons、diagnostics、source 和独立的 DAP business_snapshot_id。environment 和 source_profile 成对筛选，batch 可锁定预期发布。批次在读取时变化或令牌失效返回 409。匿名严格目录拒绝该读数，未接入或来源受限返回 not_connected。
5. 在「血缘分析 → 解析覆盖」查看报告。点击「选择观察来源」按环境和来源定位，点击「问题清单」返回「血缘审计」。表中空缺指标显示不可用。页面标明 Toolkit 观察批次与 DAP 当前业务快照，两者由各自的生产者分配。此版本不提供跨批次趋势或快照同一性证明。

## 持久化决策

每份聚合只有一个环境、一个 profile 和固定的计数集合。迁移 0021 在 0020_lineage_audit 后创建独立的 p_lineage_coverage 表；一次 Core 事务插入经过校验的完整发布。通过来源哈希、标准 UTC 生成时间和批次键索引选取当前报告。相同生成时间用批次键决序。公开读数仅取每个来源的最新发布；该来源改为私有后，旧公开报告随即退出可见集合。审计、对账、业务图和模块就绪度拥有各自的查询与生命周期。

package_sha256 为 package 以 UTF-8、键排序、紧凑 JSON 序列化后的 SHA-256。发布身份为 [collector, publication_id] 的哈希；内容哈希覆盖管理员的可见性决策。重放返回 already_applied，同一身份不同内容返回 409，事务失败保留上一可用记录。原始 HTTP 请求体上限为部署限制与 64 KiB 的较小者。计数为 0 至 2147483647 的严格整数，字段与 reason code 使用 V1 白名单。完整报告必须满足分母、阶段单位、命名分区和主因分区的核验。

可直接核对[原始报告与导入包](../examples/metadata_ingestion/coverage)及[隔离验收记录](lineage-coverage-acceptance.md)。在 DAP 根目录执行 `PYTHONPATH=/path/to/lakehouse-toolkit python demo/export_lineage_coverage.py` 可重新生成样例。运行 DAP 仅需导出的 JSON。
