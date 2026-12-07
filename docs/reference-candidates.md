# 静态来源候选

在手工码表管理打开「静态来源候选」。列表按同一试点内的来源表聚合。详情逐个目标显示资产、原始关系、发布范围、双侧观察和加工程序。维护者核对资产用途后，可以确认手工码表、静态参考表、外部输入或其他辅助资产，并填写理由。需要建立手工码表登记时，在手工码表管理中另行登记。

`NO_INTERNAL_PROGRAM` 表示 Toolkit 在记录的作用域内未观察到来源表的内部加工程序。该状态仅用于提示待核对的关系。程序计数、JOIN 和多任务引用也仅作为取证信息。

## 启用试点

每个 DAP 元数据库配置一套试点。登记前由维护者核对现场实例、发布周期以及允许审核的 schema。在普通资产目录 API 查询物理表的 `sourceKey`，填写完整的 namespace。以下为合成示例。

```json
{
  "environment": "DEMO",
  "sqlProfile": "fixture",
  "scheduleProfile": "schedule-fixture",
  "sourceKey": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "catalog": null,
  "database": "fixture_db",
  "schemas": ["DEMO"],
  "maxAgeHours": 48
}
```

1. 以管理员会话调用 `PUT /api/reference-candidates/scope`。填写目录采集记录的 catalog 和 database，只有该组成部分在目录中为空时才使用 `null`。schema 使用 Toolkit V1 的大写标识。可重放配置，相同内容返回同一作用域，变更需要单独评审。
2. 导入 Toolkit 的比较包到既有的 reconciliation V1 入口。P4 在同一事务记录匹配试点的已验发布及 DAP wrapper 的端点绑定。配置前已导入的包使用原请求等值重放完成登记。原包无法取得时，由发布方重新导出同一试点的新包。异 scope 包继续用于原对账工作台。
3. 导入相同 SQL 批次的 Toolkit adapter v2 完整业务血缘包，沿用已批准的 Lineage Ingestion V1。P4 可读取已有的 ACTIVE 或保留的 INACTIVE 精确批次。审核前核查两个快照都在保鲜期内。

物理绑定限定为试点 `source_key + catalog + database + schema + table` 中唯一的活动目录表，并核对显式资产 ID（若有）。跨实例、跨 schema 或不属于试点的资产 ID 无法借由同名绑定。同一命名空间内折叠到同一 V1 标识的目录项显示歧义。缺失、停用、显式映射不符或证据缺失时停止该关系的确认。

## 有效覆盖和留证

| 条件 | 行为 |
| --- | --- |
| 双侧观察 | 以归一到 UTC 的 SQL 和 Schedule 观察时间比较。两侧均不倒退且至少一侧更新才支配旧观测。相同时间的对应批次必须相同。 |
| FULL | 对已知目标形成全量覆盖，包括本次缺席的目标。 |
| TARGETS | 仅覆盖包中声明的目标，包括显式零行目标。 |
| 冲突 | 不可比较的最大观测、等时间异批次、同观察同目标的关系或显式绑定不一致均暂停该目标的确认。不同目标仍各自选择覆盖。 |
| 重放和迟到 | 原 V1 仍以发布 ID 和内容摘要确认重放。等价观测合并展示。对账生成时间用于选择等价代表和展示最新诊断，旧观测无法凭更晚的生成时间覆盖新观测。 |
| 失效 | 最新同作用域诊断包暂停确认并保留先前提示。诊断不推进成功观察水位。两侧都必须在配置窗口内，未来时间也暂停确认。空的成功覆盖可以移除当前证据。 |
| 程序配对 | 使用 Toolkit adapter v2 已有的确定性导出身份，在 DAP 查找同环境、SQL profile、SQL 批次和观察时间的 V1 血缘快照。使用直接的 `business_fact_v1` 和 `business_fact_program`，按精确表对核对程序数和事实数。缺失或数量不一致显示「同批次程序证据不全」。 |

当前候选以试点及来源标识为键，发现是只读操作。有效证据须满足 `SQL_ONLY → SUPPRESSED`、classifier v2 及 `NO_INTERNAL_PROGRAM`。自关联留在对账工作台。存在多目标时，确认关联所有当时有效的逐关系证据。证据摘要或当前版本变更返回 409。已确认的证据失效或变化会显示「待复核」，已经保存的决策继续保留。撤销记录理由和原证据版本。

确认和撤销写入治理决策、逐事实引用及现有操作日志，共用数据库事务。历史引用包含 P4 作用域、目录资产 ID 和物理身份摘要、不可变发布批次、关系 ID、业务快照及程序/事实 ID。可以在新发布或目录变化后复核原始决策。原始发布、发布哈希、血缘快照和 P3 登记由各自入口维护。

## 权限

| 操作 | 要求 |
| --- | --- |
| 候选和证据 | 已登录的管理员，同时具有 `code_table:read`、`asset:read`、`lineage:read`。私有作用域及端点检查在服务端执行。 |
| 配置试点 | 候选读取权限及 `metadata:write`。 |
| 确认、复核、撤销 | 候选读取权限及 `code_table:write`。 |
| 治理历史及原始证据 | 候选读取权限及 `operation_log:all:read`，或凭 `operation_log:read` 查看本人操作与本人确认的历史证据。 |
| 发布原始对账与血缘 | 既有元数据导入授权。 |

## 数据库和回退

`0024_reference_candidates` 在 `0023_manual_governance` 后只增加作用域、发布准入、显式绑定、决策和证据引用表。空库使用四方言 canonical SQL，存量走现有增量链。SQLite、PostgreSQL 和 MySQL 8 使用现有 Core 和事务。DWS 支持离线校验和 JDBC 迁移适配器，启用试点前需在目标版本验证在线迁移、行锁和事务回滚。#790 管理基线收敛方案和历史链决策。

应用回退保留新增表及其中的历史。恢复新应用后可查回原决策。正式升级前备份应用元数据库并使用现有 `schema_migrate.py verify` 核对目标引擎。
