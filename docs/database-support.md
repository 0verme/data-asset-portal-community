# 数据库支持矩阵 · Database Support

本文是 DAP 公开数据库能力声明的**唯一权威来源**。README、DEVELOPMENT 和 DEPLOYMENT 中的
数据库描述必须与本文一致；不一致时以本文为准。

## 能力标签定义

DAP 用标签而不是笼统的「支持」来描述数据库状态，避免把不同验证强度混为一谈：

| 标签 | 含义 | 判定依据 |
| --- | --- | --- |
| **Verified** | 有可复现的自动化测试或 CI job 覆盖 | `backend/tests/` 中有对应测试，或 `.github/workflows/ci.yml` 中有对应 job |
| **Compatible** | 代码与 DDL 层面提供适配，但只有静态 / 离线验证 | 有 adapter / dialect baseline，但没有在线实例回归 |
| **Not supported** | 仓库中没有 adapter，也没有支持计划 | 不提供 adapter、baseline 或验证路径 |

判定原则：

> **没有真实执行的验证，不会被写成 Verified。**
> 静态 DDL 校验不等于运行时验证，离线 verify 不等于在线回归。

## 支持矩阵

| 数据库 | Runtime | Migration | CI 验证 | 生产建议 |
| --- | --- | --- | --- | --- |
| SQLite | Verified | Verified | Verified | 仅用于 Community 本地开发、一键 Demo 与部分 CI，**不是生产目标** |
| PostgreSQL | Verified | Verified | Verified（真实 PG 16 实例） | 推荐，Community 与完整部署的默认选择 |
| MySQL 8.0 | Verified | Verified | Verified（真实 MySQL 8 实例） | 可用，需要安装独立可选驱动 |
| GaussDB / DWS | Compatible | Compatible（offline/static DDL） | **Offline / adapter tests** | 可用于支持该方言的内网环境，但需自行完成部署前验证 |
| Cloudflare D1 | Not supported | — | — | 无 adapter，无计划 |

## 各数据库的验证边界

### SQLite — Verified

- **Runtime / Migration**：`backend/schema/sqlite.sql` 四方言 baseline 之一 + Alembic forward revision。
- **测试覆盖**：`backend/tests/` 中大量单元与契约测试运行在 SQLite 上，包括
  `test_community_boundary.py`、`test_migrations.py`、`test_migration_schema_parity.py` 等。
- **CI**：`migration-community` job 执行 Community Demo 的 fresh 初始化，并重复执行一次验证幂等性。
- **边界**：SQLite 是 Community 本地 / Demo / CI 数据库，**不是生产目标**。
  定位决策见 [工程历史归档](./archive/engineering-history/SQLITE_DECISION.md)。

报表引用与指标历史的大容量写入遵循 [0030 升级和回退步骤](../backend/schema/README.md#报表引用和指标写入容量)。MySQL 8 适配器对 `MEDIUMTEXT`、`LONGTEXT` 保留实际方言类型，同时向既有增量迁移提供通用的 `Text` 类型信息。

### PostgreSQL — Verified

- **Runtime / Migration**：`backend/schema/postgresql.sql` + Alembic。
- **CI**：`postgres` job 使用真实 `postgres:16` service 实例，执行：
  1. fresh migration `apply`
  2. `verify`
  3. Alembic head 状态断言
  4. `demo/seed_postgres.py` 写入虚构演示数据
  5. repeat `apply` 必须为 no-op
  6. canonical repository schema 物理边界检查
  7. 启用集成测试后的**全量后端测试**（集成测试不 skip）
- **Profile target**：fresh baseline 要求显式 Profile `schema`；canonical `postgresql.sql` 默认声明 `dap`，受控 renderer 仅将 schema identifier tokens（含 `CREATE SCHEMA IF NOT EXISTS` 目标，兼容历史 `dwp` / `__app__` 模板输入）渲染到该目标，并保持 `CREATE SCHEMA IF NOT EXISTS` 行为。ledger lookup/stamp、user-table preflight、reflection 与 DDL 使用同一 Profile schema；缺失目标在 catalog query/DDL 前拒绝。
- **边界**：CI 使用隔离的一次性 schema（`dap`），并断言新安装/正常运行无需 `dwp` 存在、不连接任何生产库。自定义 schema 与显式兼容 `dwp` 的 rendering/ledger/reflection 由 Recording/offline tests 覆盖，未在真实生产部署数据库验证。

### MySQL 8.0 — Verified

- **Runtime / Migration**：`backend/schema/mysql.sql` + Alembic；需要额外的 PyMySQL 依赖
  （`pip install -r backend/requirements-mysql.txt`）。
- **CI**：`mysql` job 使用真实 `mysql:8.0` service 实例，执行：
  1. fresh baseline `apply` + `verify`
  2. `test_mysql_integration`：SQLAlchemy Core 的 CRUD、分页、唯一约束、Unicode / emoji、NULL 与 rollback 契约
  3. repeat `apply` 必须为 no-op
- **边界**：MySQL job **不执行** demo seed，也**不运行** PostgreSQL 集成测试套件；
  它的 Verified 范围就是上面列出的 baseline + Core CRUD/事务契约。

### GaussDB / DWS — Compatible

GaussDB / DWS 的准确边界是：

- 提供 `backend/schema/dws.sql` 方言 baseline，并参与 Alembic revision 的方言 parity；
- 提供 `backend/app/db/gaussdb*.py` adapter、JDBC 部署路径与 [DWS 增量执行器](../backend/app/migrations/dws_revisions.py)；
- `docs/dws/` 保留补充 DDL 与部署参考；
- CI 运行 `schema_migrate.py verify --offline --dialect dws` 及含 [DWS 模拟数据库](../backend/tests/dws_fake_database.py)的[增量迁移测试](../backend/tests/test_dws_incremental_migrations.py)；
- CI 未提供在线 GaussDB/DWS 实例、在线 CRUD 或在线 seed 回归；
- 商业 JDBC 驱动（如 `gaussdb200.jar`）不包含在仓库中，由部署方自行提供。
- 在线 `apply` 必须在 GaussDB profile 中显式配置安全的 `schema`，并由部署方预先创建该 schema；migration 会先检查它存在，不会创建 schema，也不会回退到 `dwp`。
- DWS canonical baseline 默认使用 `dap` 作为逻辑管理 schema（兼容历史 `dwp` / `__app__` 模板输入）；运行时只将 schema-qualified identifiers 映射到 profile 的物理 schema。在线 GaussDB 仍需部署方自行验收。
- `demo/seed_postgres.py --dialect dws` 也必须显式提供 `--schema`；它只生成 SQL，须由调用者传入最终有效 Profile schema 并核对执行会话。没有在线 DWS seed CI，SQL 生成不代表 DWS 部署验证。

因此它只能被描述为 **Compatible**，不能被描述为「已验证支持」或与 PostgreSQL / MySQL 同级。

### SQL snapshot export and replay

`backend/scripts/db_to_init_sql.py` treats `--profile` as the read-only source Profile and requires an explicit `--target-schema` for generated replay DML. Source SELECTs are schema/database-qualified; generated DELETE/INSERT statements are qualified with the caller-supplied final effective destination Profile schema. The exporter does not connect to or verify the replay destination database/session, permissions, or data state. The artifact deletes all rows from its listed tables before replay; review it and independently verify/authorize the isolated target before any execution. Exporting is not deployment validation.

### Cloudflare D1 — Not supported

仓库中没有 D1 adapter、没有 baseline、也没有验证路径。当前没有支持计划。

## 静态来源候选试点

使用静态来源目录的版本在 `0036_lineage_clock` 后新增三个增量，覆盖精确端点查找、候选目录和来源分页。已有试点在 `apply` 时回填。应用回退后需再次执行 `apply` 和 `verify`。DWS 的在线执行计划、事务隔离和回填仍需在目标版本核验。[目录升级说明](../backend/schema/README.md#静态来源目录和配对索引)

包含 #807 的版本需要应用 `0024_reference_candidates` 才能配置试点、保存决策和读取历史证据。该变更在 SQLite、PostgreSQL 与 MySQL 8 上验证了空库、从 0023 升级、重复 apply 和应用回退。DWS 的离线校验与 Fake JDBC 适配器覆盖相关增量，启用试点仍需核验目标版本的在线迁移、行锁和事务回滚。[试点文档](reference-candidates.md#数据库和回退) · [#805 验收结果](https://github.com/0verme/data-asset-portal-community/issues/805#issuecomment-7470624737)

## 参数字典职责隔离

P2 无 schema 变更。新装沿用平台 baseline/seed，既有实例通过应用切换并逐行对账。SQLite、PostgreSQL 和 MySQL 可通过隔离实例验证 API 门禁及回退。GaussDB / DWS 的 P2 验证限于离线 schema 和 adapter 合约。[对账命令与回退](./parameter-dictionary.md#验证升级与回退)

## 本地可复现的验证命令

```bash
# 四方言离线结构校验（不需要连接数据库）
python backend/scripts/schema_migrate.py verify --offline --dialect sqlite
python backend/scripts/schema_migrate.py verify --offline --dialect postgresql
python backend/scripts/schema_migrate.py verify --offline --dialect mysql
python backend/scripts/schema_migrate.py verify --offline --dialect dws

# SQLite Community 初始化
python backend/scripts/schema_migrate.py apply --profile community_sqlite
python demo/seed_sqlite.py --database <absolute-local-path>/community.db

# PostgreSQL Community 初始化（需要隔离的一次性数据库）
python backend/scripts/schema_migrate.py apply --profile community_postgres
python demo/seed_postgres.py --dialect postgres --schema dap

# MySQL 8.0（先安装可选驱动）
pip install -r backend/requirements-mysql.txt
python backend/scripts/schema_migrate.py apply --profile community_mysql
```

启用 PostgreSQL / MySQL 集成测试需要显式提供隔离测试库配置，见 [开发指南](../DEVELOPMENT.md) 的
「数据库集成测试」一节。未配置时这些测试自动 skip，不能把 skip 结果当作 PASS。

## 相关文档

- [开发指南 · 数据库配置与初始化](../DEVELOPMENT.md)
- [部署说明](../DEPLOYMENT.md)
- [数据库迁移（backend/schema）](../backend/schema/README.md)
- [ADR-002 Schema Canonical Source](./adr/002-schema-canonical-source.md)
