# P3 依赖对账隔离验收

DAP 立项基线 f5a15e7，Toolkit 基线 b0805c1，Viewer 基线 10a0dfd。DAP 仅同步 Viewer e67d3df 的通用 CSS part 和边签名，保留在库 1.1.0 工作区包与原事件处理。生产者为 Toolkit 694915e，使用既有 reconciliation、suppression 和正式 Web view model。

## 数据库与契约

同一合成离线包在 SQLite、PostgreSQL 18、MySQL 8.0 的真实 FastAPI 管理员路由发布并重放，每库通过 6 页读取及 40 次证据查询逐字段比对。三库得到 4/25/1 条正式 MATCH/SQL_ONLY/SCHEDULE_ONLY，9 条抑制与 1 条自关联。三库均从空库执行迁移，另从 0018 实例升级到 0019 并重复 apply/verify。DWS/GaussDB 已跑 DWS 增量适配器及四方言离线验证，真实引擎 **NOT RUN**。没有生产数据、内网日批或调度日志验收。

在三种实际数据库的 0018 库中预置不兼容的同名表，0019 在执行 DDL 前拒绝，ledger 仍为 0018，原 11 条菜单及哨兵行保留。清除本次隔离实验的冲突后，两次 apply/verify 均通过。MySQL 的 DDL 使用兼容对象复用及重试机制。

真实 SQLite 触发器中止行写入后，批次与目标记录一起回滚。冲突 ID 返回 409，同内容重放保持原结果，新发布可声明快照不可用，旧令牌查询返回 409。游客投影只计显式公开行，单条证据同范围；严格匿名访问和隐藏表菜单被拒绝。Toolkit 测试包含 scope、显式 legacy namespace、TMP 业务资产、双侧 batch 与 classifier 不匹配和自关联优先级。

## 工作台

浏览器连接真实 SQLite、FastAPI 与 Remote 生产构建，DPR 为 1。四档使用 Purple/Green、明暗和中英文。29 秒录屏依次展示摘要、目标搜索、仅调度筛选、目标清单、点击真实曲线、双侧快照、抑制与自关联证据，以及对应目录资产。也已实测从血缘节点「统一订单明细」携带 RETAIL_DEMO 环境及 retail-fixture SQL profile 进入该目标的两条正式关系。 [完整录屏](images/lineage-reconciliation/walkthrough.webm) · [实际浏览器记录](images/lineage-reconciliation/browser.json)

| 视口 | 清单 | 差异叠加图 |
| --- | --- | --- |
| 1920×1080 | [清单](images/lineage-reconciliation/list-1920.png) | [叠加图](images/lineage-reconciliation/overlay-1920.png) |
| 2560×1440 | [清单](images/lineage-reconciliation/list-2560.png) | [叠加图](images/lineage-reconciliation/overlay-2560.png) |
| 1440×1024 | [清单](images/lineage-reconciliation/list-1440.png) | [叠加图](images/lineage-reconciliation/overlay-1440.png) |
| 390×844 | [清单](images/lineage-reconciliation/list-390.png) | [叠加图](images/lineage-reconciliation/overlay-390.png) |

## 合成规模

一次本机 SQLite 测量，64 个目标各有 64 个上游，Toolkit 生成 4,096 条去重关系。发布持久化耗时 715 ms，约 5,729 行/秒。完整授权摘要 10.31 ms。差异列表第七页返回 25/1,024 行，9.54 ms。按目标返回 25/64 行，10.97 ms。叠加图读取 50/64 行，11.87 ms。Core 返回到服务层的行数分别为 16、39、40、65，包含权限、批次和聚合结果。SQLite 目标查询计划使用覆盖索引 idx_p_recon_target。以上耗时不含生产采集或网络传输。

## 回归及异常状态

真实 Remote 再次走通 P2 四档视口和资产路由。DWD_TRADE_ORDER 的正式加工下游为直接 2 表、间接 4 表，跨资产结果为 23 节点、22 个证据步骤。原始零售快照保留 38 条业务事实。Chromium 与 WebKit 六个真实 SVG 用例验证相邻曲线、同对不同程序、拖动和高扇出有界读取。P3 行写入从未触及 p_lineage_edge。

独立 SQLite 环境验证[无发布](images/lineage-reconciliation/states/no-data.png)、[缺调度快照](images/lineage-reconciliation/states/missing-side.png)、[当前批次切换](images/lineage-reconciliation/states/changed.png)、[严格目录受限](images/lineage-reconciliation/states/strict.png)和[浏览器断网](images/lineage-reconciliation/states/network.png)。真实网络延迟下连续切换目标搜索，旧请求触发 ERR_ABORTED，列表保留最新目标。[状态记录](images/lineage-reconciliation/states/states.json)

P3 的 Remote Chromium 和 WebKit 回归也已加入既有关系线 CI 通道，检查上游筛选后只返回同一条授权关系，键盘可打开同一证据且访客看不到高级来源。两引擎合计八项通过。
