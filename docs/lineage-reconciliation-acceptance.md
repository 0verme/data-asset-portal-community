# P3 依赖对账隔离验收

DAP 立项基线 f5a15e7，Toolkit 基线 b0805c1，Viewer 基线 10a0dfd。DAP 仅同步 Viewer e67d3df 的通用 CSS part 和边签名，保留在库 1.1.0 工作区包与原事件处理。生产者为 Toolkit 478c792，使用既有 reconciliation、suppression 和正式 Web view model。

## 数据库与契约

同一合成离线包在 SQLite、PostgreSQL 18、MySQL 8.0 的真实 FastAPI 管理员路由发布并重放，每库通过 6 页读取及 40 次证据查询逐字段比对。三库得到 4/25/1 条正式 MATCH/SQL_ONLY/SCHEDULE_ONLY，9 条抑制与 1 条自关联。三库均从空库执行迁移，另从 0018 实例升级到 0019 并重复 apply/verify。DWS/GaussDB 已跑 DWS 增量适配器及四方言离线验证，真实引擎 **NOT RUN**。没有生产数据、内网日批或调度日志验收。

真实 SQLite 触发器中止行写入后，批次与目标记录一起回滚。冲突 ID 返回 409，同内容重放保持原结果，新发布可声明快照不可用，旧令牌查询返回 409。游客投影只计显式公开行，单条证据同范围；严格匿名访问和隐藏表菜单被拒绝。Toolkit 测试包含 scope、显式 legacy namespace、TMP 业务资产、双侧 batch 与 classifier 不匹配和自关联优先级。

## 工作台

浏览器连接真实 SQLite、FastAPI 与 Remote 生产构建，DPR 为 1。四档使用 Purple/Green、明暗和中英文。操作涉及搜索、按目标选入清单、点击真实曲线、展开快照、抑制与自关联、进入同一目录资产。 [完整录屏](images/lineage-reconciliation/walkthrough.webm) · [实际浏览器记录](images/lineage-reconciliation/browser.json)

| 视口 | 清单 | 差异叠加图 |
| --- | --- | --- |
| 1920×1080 | [清单](images/lineage-reconciliation/list-1920.png) | [叠加图](images/lineage-reconciliation/overlay-1920.png) |
| 2560×1440 | [清单](images/lineage-reconciliation/list-2560.png) | [叠加图](images/lineage-reconciliation/overlay-2560.png) |
| 1440×1024 | [清单](images/lineage-reconciliation/list-1440.png) | [叠加图](images/lineage-reconciliation/overlay-1440.png) |
| 390×844 | [清单](images/lineage-reconciliation/list-390.png) | [叠加图](images/lineage-reconciliation/overlay-390.png) |

## 合成规模

一次本机 SQLite 测量，64 个目标各有 64 个上游，Toolkit 生成 4,096 条去重关系。发布持久化耗时 715 ms，约 5,729 行/秒。完整授权摘要 10.31 ms。差异列表第七页返回 25/1,024 行，9.54 ms。按目标返回 25/64 行，10.97 ms。叠加图读取 50/64 行，11.87 ms。Core 返回到服务层的行数分别为 16、39、40、65，包含权限、批次和聚合结果。SQLite 目标查询计划使用覆盖索引 idx_p_recon_target。以上耗时不含生产采集或网络传输。
