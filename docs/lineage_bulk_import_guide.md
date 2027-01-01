# 血缘快照采集与发布指南

## 数据模型

血缘模块读取以下三张受控快照表：

| 表 | 用途 |
| --- | --- |
| `dap.p_lineage_snapshot` | 快照元数据、发布批次与 ACTIVE 状态 |
| `dap.p_lineage_node` | 表、作业等节点 |
| `dap.p_lineage_edge` | 数据流关系、证据与诊断 |

表级简图和表—作业详图使用同一份快照，不新增表级物化表。表级关系来自生产者发布的显式正式直边，作业详图保留实际读写及调度依赖。见[离线业务事实 ADR](lineage-business-facts-adr.md)。

> 本指南中的 `dap.p_lineage_*` 使用平台默认物理 schema `dap`；应用 runtime 使用最终有效 Profile schema。
> `dwp.p_job` / `p_program` 表示部署方调度源表，其外部 source schema 由部署环境决定，不是应用写目标。
> `docs/dws/lineage-snapshot-rollback.sql` 固定写入 DWS `dap`，不支持其他 Profile schema。

> 调度元数据表（下方泛化为 `p_job` / `p_program`）是部署环境的数据库契约：
> 表名与列名由各环境的数据仓库调度平台决定，本仓库不维护其 DDL，
> 采集器按部署环境的实际表结构读取。

## 采集来源与规则

`backend/scripts/collect_lineage_snapshot.py` 是正式采集入口：

- 从 `dwp.p_job.c` 读取当前作业，从 `ab` 解析 `<类型>:<前置作业>` 依赖。
- 通过 `p_job.e = p_program.b` 关联程序，并移除 `p_program.k` 的前四个字符得到结果表。
- 名称统一去除首尾空白、反引号和双引号，并转为大写。
- 生成 `作业 → 结果表` 与 `上游结果表 → 下游作业`；无结果表映射时保留作业依赖和诊断。
- 节点 ID 和边 ID 由规范化业务键确定，不使用随机 UUID。
- 无效依赖片段、缺失作业、无表映射和作业依赖环写入快照诊断。

旧的作业—作业 SQL 导入方式已删除，由采集 CLI 完整取代；新的正式快照只能通过采集入口生成。

## 首次运行

先根据数据库类型核验血缘 DDL，并确保数据库配置中存在 `ASSET_DB_PROFILE` 对应的参数库。
血缘 API 不支持独立的数据库 Profile；以下 CLI 的 `--profile` 只用于显式核对采集写入目标，
必须与当前 `ASSET_DB_PROFILE` 一致。采集源表和血缘三表当前要求位于同一个 profile：

```bash
python backend/scripts/collect_lineage_snapshot.py --profile <profile> --dry-run
python backend/scripts/collect_lineage_snapshot.py --profile <profile>
```

`--dry-run` 只读取、解析和校验，不写数据库。成功发布会输出快照 ID、节点数、边数和诊断数。
血缘页面自动读取 `ASSET_DB_PROFILE` 指向的参数库；`LINEAGE_DB_PROFILE`、`LINEAGE_STORAGE_MODE` 已不再参与运行时选择，请从现有部署变量中移除。没有 ACTIVE 快照时页面显示空状态，不会生成演示数据。

## 原子发布与失败回退

采集器先写入 INACTIVE 快照，再写节点和边，最后在同一事务内切换 ACTIVE。任意校验或写入失败
都会回滚，新快照不可见，页面继续读取原 ACTIVE 快照。

发布后至少检查：

```sql
SELECT snapshot_id, generated_at, generated_at_utc, generator_name, status_code
FROM dap.p_lineage_snapshot
ORDER BY COALESCE(generated_at_utc, generated_at) DESC, snapshot_id DESC;

SELECT kind_code, count(*)
FROM dap.p_lineage_node
WHERE snapshot_id = '<new_snapshot_id>'
GROUP BY kind_code;

SELECT kind_code, count(*)
FROM dap.p_lineage_edge
WHERE snapshot_id = '<new_snapshot_id>'
GROUP BY kind_code;
```

手工回退 SQL `docs/dws/lineage-snapshot-rollback.sql` 仅适用于最终有效 Profile schema 为 `dap`
且执行会话 `current_schema()` 等于 `dap` 的 GaussDB/DWS 目标。脚本在锁表和应用表 DML 前检查会话 schema；不匹配会因 NOT NULL guard 失败。**非 `dap` Profile 不得执行此文件**；它没有通用 schema 替换参数，也不是动态 Profile renderer。

执行前须从目标数据库确认并审阅实际历史 `snapshot_id`，再将文件中的 `__SNAPSHOT_ID__` 替换为该值；还要独立确认隔离/授权目标和执行会话。此文档 SQL 未在真实 DWS 部署实例验证；运行 Recording/Fake 或静态检查不能替代部署验收。历史 INACTIVE 快照应按本地保留策略清理，不要在采集事务中删除当前 ACTIVE 快照。

## 定时执行

门户不承担调度编排。建议在调度元数据表更新完成后，由现有调度平台、
cron 或 Windows Task Scheduler 每日调用一次采集 CLI，并监控非零退出码。

Linux cron 示例：

```cron
30 2 * * * cd /opt/data-asset-portal && /opt/data-asset-portal/.venv/bin/python backend/scripts/collect_lineage_snapshot.py --profile prod >> /var/log/data-asset-portal/lineage-collector.log 2>&1
```

Windows 任务计划程序可将程序设置为 Python 解释器，参数设置为：

```text
/opt/data-asset-portal/backend/scripts/collect_lineage_snapshot.py --profile prod
```

## 容量与 persistent 查询

lineage replace 默认上限为 30000 nodes、75000 edges、96 MiB body；通过 `METADATA_MAX_LINEAGE_NODES`、`METADATA_MAX_LINEAGE_EDGES`、`METADATA_MAX_BODY_MB` 在有限 hard ceiling 内调整。全局 ASGI body cap（`APP_MAX_CONTENT_LENGTH_MB`，默认 128 MiB）及部署反向代理也必须允许目标 body 大小。导入在单个原子事务中写入一个完整 snapshot；数据库批次仅是同一事务内的执行分批，不是 multipart/chunk snapshot。

Remote 的 bootstrap/count、search 与 subgraph 均直接在 ACTIVE 快照中缩小数据库读取范围。Subgraph 逐层批量读取当前 frontier 的 adjacency，再由应用执行有界 BFS；表图在数据库侧按显式正式边类型筛选。请求最多读取有限的 adjacency rows；若触及该安全上限或 `maxNodes` 截断，响应 `truncated` 为 true。本地静态演示的图由显式选择的前端 Mock 提供。

## 查询语义

- `view=table`：默认表级简图。
- `view=detail`：表—作业详图。
- `depth` 在两种视图中均按表跳数计算，作业节点不额外消耗层级。
- 上游追溯遇到 `DWF.*` 或 `DWS_DWF.*` 后停止；下游不应用该截止规则。
- 作业名称搜索会进入详图；表名称搜索沿用当前视图。
