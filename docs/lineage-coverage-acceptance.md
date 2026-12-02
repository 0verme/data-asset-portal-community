# 解析覆盖隔离验收

公开合成输入来自 Toolkit 的 phase8_coverage_profiles 与 phase5_materialization_programs。演示复用真实 provider 程序数据结构、增量计划、解析器、Physical DAG、审计、物化、coverage 回调和 SQLite 发布。保存回调结果后进行纯 JSON 转换。除缺失分母反例删除一个已知字段外，样例计数均来自实际运行。[可复跑生成器](../demo/export_lineage_coverage.py) · [Toolkit PR](https://github.com/0verme/lakehouse-toolkit/pull/172)

## 原始观察与三库 FastAPI

同一组原始报告在 SQLite、PostgreSQL 18 与 MySQL 8.0 上通过管理员会话发布并幂等重放。校验程序逐项比较六行阶段矩阵、十个诊断和十七个固定原因码，并核对来源规模、分子、分母、批次及覆盖率。完整回归断言见[后端测试](../backend/tests/test_lineage_coverage.py)。

| 观察 | 来源输入 | 实际分母 | 有正式关系的程序 | FastAPI 覆盖率 | 解释 |
| --- | ---: | ---: | ---: | --- | --- |
| 全量 | 7 | 7 | 2 | 2/7（28.57%） | 5 条正式关系，来自 2 个程序 |
| 增量 | 7 | 1 | 0 | 0% | 仅重建动态 SQL 程序，已沿用的正式边未进入分子 |
| 空集合 | 0 | 0 | 0 | null | EMPTY_SCOPE |
| 部分扫描 | 2 | 2 | 1 | null | INCOMPLETE_OBSERVATION |
| 缺失分母 | 7 | 缺失 | 2 | null | MISSING_DENOMINATOR |

全量报告的程序/产出依次为 SQL 候选 5/8、步骤 4/7、目标 3/6、物理节点 4/13、物理边 3/9、正式关系 2/5。1 个程序仅形成合法技术边界。EMPTY_SCRIPT、SQL_CALL_NOT_RECOGNIZED、SQL_ARGUMENT_DYNAMIC、READ_ONLY_SQL 各有 1 个主因程序。命名识别与主因统计可重叠。4 个物理节点程序多于 3 个写入程序，页面按单位展示矩阵。[原始报告](../examples/metadata_ingestion/coverage/all.report.json) · [发布包](../examples/metadata_ingestion/coverage/all.publication.json) · [三库对账](images/lineage-coverage/api-reconciliation.json)

## 发布、权限及迁移

同身份同内容重放返回 already_applied；内容或授权改变返回 409。SQLite 真实触发器拒绝新写入后，上一条发布仍可读。三库均验证了真实 INSERT 之后、事务提交之前注入故障的路径：FastAPI 返回 503，失败键落库 0 行，上一发布仍为当前。限制性新批次替换公开包、不同环境/来源的精确隔离、严格游客、表目录权限不足、陈旧令牌、读取中业务快照变化和 64 KiB 入口限制均有独立断言。业务图谱使用独立快照 ID，报告批次与其同时可见。未按程序身份关联两者的指标。

三库执行空库 apply/verify 及重复 apply，并从 P4a 的真实 0020 基线升级至 0021_lineage_coverage 后重复校验。四方言离线 baseline 均为 48 张表。DWS/GaussDB 使用既有离线 catalog 与增量迁移模拟器。真实 DWS/GaussDB **NOT RUN**。生产日批尚未接入，历史混合口径的报表只能发布为不可验证。

## Remote 工作台

生产构建连接本地 FastAPI 和 SQLite。先发布审计结果，再独立发布五个覆盖包。每档从血缘审计问题清单切到解析覆盖，返回后审计批次保持一致。检查了真实网络中断与恢复，全量和增量场景中分子与分母均直接读取服务端。接口与公共菜单遵循 P4a 的授权约束。

| 视口 | 外观 | 截图 |
| --- | --- | --- |
| 1920×1080 | 中文、浅色、Purple | [全量](images/lineage-coverage/all-1920.png) |
| 2560×1440 | English、浅色、Green | [全量](images/lineage-coverage/all-2560.png) |
| 1440×1024 | English、深色、Purple | [全量](images/lineage-coverage/all-1440.png) |
| 390×844 | 中文、深色、Green | [全量](images/lineage-coverage/all-390.png) |

[未接入](images/lineage-coverage/not-connected.png) · [增量](images/lineage-coverage/rebuilt.png) · [零分母](images/lineage-coverage/empty.png) · [部分扫描](images/lineage-coverage/partial.png) · [缺失分母](images/lineage-coverage/missing.png) · [网络错误](images/lineage-coverage/network.png) · [来源及高级诊断](images/lineage-coverage/source-and-diagnostics.png) · [浏览器记录](images/lineage-coverage/browser.json)

P1–P3 回归包括真实图谱点击、并行关系和有界高扇出查询，P2 四档浏览器的影响图、证据及资产跳转，P3 的按上游过滤与关系证据。在零售样例上 P2 仍为直接下游 2、间接下游 4。Chromium 与 WebKit 的审计、解析覆盖、关系线及对账组合用例共 12 项通过。DAP 稳定 Release v0.2.9、前端 package 和 lockfile 版本一致。

最终集成以 P4a 合并后的 main 为基线，重放 0020 → 0021、Remote 页签与 CI。两个 PR 均由维护者决定后续合并。
