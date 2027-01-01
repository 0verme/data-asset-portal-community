# 数据库 Schema 与增量迁移

`backend/schema/` 是新库初始化的唯一结构基线，四份 SQL 是一个 versioned schema artifact set：必须保持相同的逻辑 table/column/primary-key/unique/relationship/index contract，同时保留各方言的物理语法和部署约束。SQLite、PostgreSQL、MySQL 保持完整且相同的 physical foreign-key inventory；GaussDB(DWS) 当前不支持 `FOREIGN KEY ... REFERENCES` constraint，因此仅保留 logical relationship，不创建 physical FK。该数据库能力差异不代表业务 schema 或 Community feature 分叉。所有仓库已有模块均进入 baseline：

- `sqlite.sql`
- `postgresql.sql`
- `dws.sql`
- `mysql.sql`（MySQL 8.0、InnoDB、`utf8mb4_0900_ai_ci`）

基线包含 shared/system、RBAC、目录、映射、词根、指标、API 资产、上下游、报表、码表、治理待办、资产体检报告、血缘、搜索和 AI 问答用量等平台表。完整对象随上方四份 SQL 维护。`p_search_hot_keyword` 由 search 模块拥有，保存只读公开的推荐词配置；`p_ai_llm_daily_usage` 保存全站共享的每日 AI 问答次数（每个实际发起模型 HTTP 调用的问答最多计一次）。`p_indicator_source` 以稳定指标、资产与字段 ID 保存多来源关系，旧单来源列继续兼容。新库默认推荐包含订单、会员、库存、销售额、商品及普通问答、研发两组示例。0022 仅初始化缺少的示例分组，管理员可在首页推荐配置中维护。`backend/app/db/tables.py` 是 runtime SQLAlchemy Core 查询子集，不是完整 physical schema；职责详见 [ADR-002](../../docs/adr/002-schema-canonical-source.md)。

PostgreSQL 与 GaussDB(DWS) fresh initialization 均要求显式 Profile `schema`。canonical `postgresql.sql` 与 `dws.sql` 使用平台默认管理 schema `dap`（同时兼容历史 `dwp` / `__app__` 逻辑占位符输入）；受控 renderer 仅将 schema identifier tokens（PostgreSQL 含 `CREATE SCHEMA IF NOT EXISTS` 的目标）映射到 Profile schema，不改写业务列默认值（如 `p_asset_table.schema_name DEFAULT 'dwp'`）、字符串或注释。ledger lookup/stamp、user-table preflight、reflection 与 DDL 使用同一目标，缺失 schema 时在查询/DDL 前拒绝。该机制不修改历史 Alembic revisions；真实目标环境部署仍需独立验收。

## 初始化与增量执行

应用启动不执行迁移。[部署手册](../../DEPLOYMENT.md#5-database-migration)维护操作顺序。迁移 CLI 按部署的源码或发行包取目标 revision，运行 `python backend/scripts/schema_migrate.py head` 获取该值。正式 [v1.0.0](https://github.com/0verme/data-asset-portal-community/releases/tag/v1.0.0) 截至 `0021_lineage_coverage`。截至 #807 合并时，源码目标为 `0024_reference_candidates`，接在 `0023_manual_governance` 之后，增加五张静态来源候选治理表。现行基线表归属见[表归属说明](../../docs/TABLE_OWNERSHIP.md)。

| 入口 | 实际行为 |
| --- | --- |
| 空库 `apply` | 按 profile 执行方言基线并记录 `0001_baseline`，随后走对应方言的增量路径。 |
| 有 ledger 的库 `apply` | SQLite、PostgreSQL、MySQL 通过 Alembic 向目标 head 前进。DWS 使用 JDBC 和 [DWS revision 执行器](../app/migrations/dws_revisions.py)，最终核验目标结构。 |
| 无 ledger 的既有库 `baseline` | 在备份且核对物理结构、目标 profile 后，先用 `--dry-run` 检验，再显式写入基线 ledger。该命令不重放 DDL。 |
| 平台初始化 | `apply` 完成增量后补齐 RBAC 与 [默认菜单](../../config/default-menus.json)。虚构业务数据和本地演示账号由独立 Demo seed 提供，正式管理员由部署者单独创建。 |

`0027_governance_todos` 在 `0026_asset_field_lookup` 后增加三张表。待办主表按删除标志和更新时间、负责人、状态及截止日期建索引。关联表以待办、资产类型和资产主键去重，保留已移除关联的授权依据。历史表以待办和行版本标识一次变更。MySQL 的 `changes_json` 用 `MEDIUMTEXT` 保存多字节文本的前后值，其他方言用 `TEXT`。业务数据只由显式 Demo seed 或人工操作产生。

迁移可补齐缺失的表和普通索引。遇到同名索引定义冲突时先排查差异，保留原表和迁移记录。按[部署手册](../../DEPLOYMENT.md#5-database-migration)执行升级与应用回退。DWS 另见[增量兼容说明](../alembic/DWS_MIGRATION_COMPATIBILITY.md#0027_governance_todos)。

`0031_health_reports` 在 `0030_catalog_write_capacity` 后增设五张表。资产身份绑定使用独立标识，报告与发现明细保留检查时的证据。明细的 `checked_at` 与报告在同一事务内写入相同的检查时间。按问题键查询最新发现时，`idx_health_finding(finding_key, checked_at, report_id)` 支持按检查时间和报告 ID 倒序取首条，避免扫描该问题的全部历史。问题跟踪表以问题键为主键，对已有待办 ID 施加唯一约束。回执以请求键为主键，保存载荷摘要和结果。MySQL 回执使用 `MEDIUMTEXT`，五张表沿用原待办表的 InnoDB 和字符集设置。SQLite、PostgreSQL 和 MySQL 对新增的六条外键关系限制物理删除。DWS 采用[逻辑关系约束](../alembic/DWS_MIGRATION_COMPATIBILITY.md#0031_health_reports)。

升级不会改写原有待办、登记资产身份或开启机器写权限。机器写入仅供显式配置的隔离 SQLite 环境验证。身份保护触发器由单独的登记步骤安装。恢复旧版本前按[部署手册](../../DEPLOYMENT.md#5-database-migration)核对备份和可见范围。

在已有环境中用 `status` 确认 ledger，用 `plan` 查看待执行步骤，用 `verify` 验证结构。看到已记录 revision 后仍要把它与本包的 `head` 比对。以下操作使用部署方确认的 profile：

```bash
python backend/scripts/schema_migrate.py apply --profile <profile>
python backend/scripts/schema_migrate.py verify --profile <profile>
python backend/scripts/schema_migrate.py baseline --profile <profile> --dry-run
python backend/scripts/schema_migrate.py baseline --profile <profile>
```

文件型 SQLite 的在线 `verify` 在同一读事务中检查修订、表和索引。仅当数据库已到本包 head、profile 配有绝对路径 `metric_identity_dir` 且已完成[身份登记](../../docs/configuration.md#指标身份登记和恢复)时，允许与登记定义完全匹配的附加身份表。配置该目录时，数据库必须为单硬链接的普通文件，避免同一文件的不同路径读到不同的 WAL。核验按只读模式附加数据库，读取已提交的 WAL，不在退出时将其写回主库。仍会按需打开或创建共享锁文件，SQLite 也可能使用共享内存文件。核对实际附加文件和控制目录、共享写入锁、指标代次与发布标记，以及指标和已安装业务组的表、索引和触发器。API 与系统身份必须成对安装。当前版本配置了该目录时，只要存在治理绑定或保护触发器，就须完整匹配保护定义，即使尚未登记指标也要检查。不会遍历身份历史、授予业务权限或替代独立准入审核。

未配置控制目录的普通库，以及只预备目录、尚未安装任何登记或治理对象的库，沿用原有基线。未知应用表、复制库的旧登记、缺失或已退役的代次、残缺安装均会使核验失败。不要删除身份对象、伪造发布标记或重新盖章来消除此错误。`baseline`（含 `--dry-run`）、非当前修订的严格检查和下述 0017 的结构条件保持不变。指标登记会增加来源索引，因此同时保留 0017 历史声明的库不满足该例外。回退代码时保留原文件和控制目录，旧版核验可能仍报额外表，须按[在册库维护说明](../../deploy/demo/README.md#已登记的固定演示库)停下核对。

SQLite 早期库由 `0017_indicator_source_lineage` 创建 `p_indicator_source` 时保留五处历史列声明。`is_deleted` 的 `VARCHAR(1)`、两个审计人列的 `VARCHAR(64)` 和基线的 `TEXT` 均为 TEXT affinity。两个审计时间列的 `DATETIME` 与基线的 `TIMESTAMP` 均为 NUMERIC affinity。数据库已到包内 head、除一个已校验通过的 0028 来源字段索引外，源表及原索引的定义与 0017 完全相同、结构校验只发现这五处已知差异时，在线 `verify` 输出 `verify=ok` 和 `compatibility=sqlite_0017_indicator_source_types`。这行提示表示数据库仍保留历史声明。基线采纳的 `baseline --dry-run` 和 `baseline` 对这五处差异继续报错。升级前先备份并验证可还原性，再在恢复副本上验收。参见 [#809](https://github.com/0verme/data-asset-portal-community/issues/809)。

离线检查四类基线：

```bash
python backend/scripts/schema_migrate.py verify --offline --dialect sqlite
python backend/scripts/schema_migrate.py verify --offline --dialect postgresql
python backend/scripts/schema_migrate.py verify --offline --dialect mysql
python backend/scripts/schema_migrate.py verify --offline --dialect dws
```

DWS logical relationship inventory 由测试层的显式 contract 守护：逐项检查 child/parent table、列、类型和 parent PK/UNIQUE candidate key，并对 HASH child 检查 distribution compatibility；DWS baseline physical FK 必须为 0。该 baseline 调整只影响 fresh initialization，不会自动修改已有数据库。

### 资产字段查询索引

`0026_asset_field_lookup` 接在 `0025_mapping_reference` 之后。四份初始化脚本和增量路径为 `p_asset_field(asset_id, is_deleted)` 声明非唯一索引 `idx_p_asset_field_active`。摘要按表统计有效字段，完整详情仍按字段顺序和字段名排序。包含匹配可以检查全部有效字段，普通索引无法消除这部分工作。

- 升级前核对目标 schema、现有索引、磁盘余量与备份可恢复性。在隔离副本执行 `plan`、`apply`、`verify`，再次 `apply` 应无新增 DDL。建索引可能阻塞写入，需安排维护窗口。无 ledger 的旧库先按原版本完成结构核验和基线采纳。
- 同名对象须与非唯一索引的列和顺序一致。异名普通非唯一 B-tree 的前两列相同即可复用，包括后接 `field_order` 的索引。部分、表达式、不可见或不可用的索引不能替代完整查找。历史 PG 和 DWS 独立脚本中的 `(asset_id, field_name)`、`(asset_id, field_order)` 保留原用途，均缺少删除标记。
- 遇到同名冲突时停止升级并核对定义，不覆盖现存对象。即使存在异名可用索引，也检查同名索引所属表（MySQL 按表区分索引名）及唯一性。DWS 走 JDBC 检查、创建或采纳并复核。上线前在目标实例验证系统目录查询和实际执行计划。
- 回退应用时保留索引和 ledger。若需恢复原物理结构，在停写后按升级前的备份恢复并核对版本。不要删除复用的自有索引或手工改写 ledger。

### 指标来源字段反查索引

`0028_indicator_source_field` 接在 `0027_governance_todos` 之后，在四种基线和增量路径增加非唯一索引 `idx_p_indicator_source_field`，键为 `p_indicator_source(source_asset_id, source_field_id)`。详情诊断按表和已删除字段逐对判断是否仍被启用的指标引用。同一张表可能有大量来源，仅用表 ID 无法缩小到目标字段。原有 `idx_p_indicator_source_lookup` 按指标读取有序来源，继续保留。

沿用[资产字段查询索引](#资产字段查询索引)的备份、维护窗口、同名冲突、异名前缀复用与回退步骤。已有索引须以这两列依次开头，可含额外尾列。规范名称只接受精确的非唯一双列定义。重复执行应无新增 DDL。检查新增索引的写入成本，并用同一字段同时作为结果和来源的样例确认只计一次。SQLite 历史 0017 的兼容范围仍严格限定，额外索引或触发器会阻断该例外。DWS 见[增量兼容说明](../alembic/DWS_MIGRATION_COMPATIBILITY.md#0028_indicator_source_field)。

### 下游审计容量

`0029_push_audit_capacity` 接在 `0028_indicator_source_field` 之后。旧系统整批 PUT 需写入整份变更前后值，操作日志还会保存脱敏后的双份快照。MySQL 8 的 `TEXT` 最多保存 65,535 字节，多字节字段会更早超限。新库和增量都将 `p_push_change_log.before_json`、`after_json` 及 `p_operation_log.request_params` 设为可空 `LONGTEXT`，保留完整审计记录。仍须核对客户端和服务端的 `max_allowed_packet`、请求大小及可用空间。门户只改系统信息时使用 `/metadata`，审计不含未改动的作业集合。

- 升级前在恢复副本验证数据和备份。MySQL 会隐式提交 DDL，变更可能重建大日志表并等待锁，须预留磁盘和维护窗口。先检查两表三列，再按表合并修改，保留字符集与排序规则。接受无默认值、注释和额外属性的可空 `TEXT`、`MEDIUMTEXT`、`LONGTEXT`。遇到缺列或不兼容定义会停止，人工核实差异后重试。兼容的部分完成状态只扩宽剩余各列。
- SQLite、PostgreSQL 无物理变更。DWS 通过 [JDBC 适配器](../alembic/DWS_MIGRATION_COMPATIBILITY.md#0029_push_audit_capacity)核验原有可空 `TEXT`。执行 `apply`、`verify`，再重复执行，核对原有内容与新增多字节快照。回退应用保留扩宽列和迁移记录，禁止直接缩列导致审计丢失。如必须恢复数据库，用已验证的备份并先处理期间新增的审计记录。

### 报表引用和指标写入容量

`0030_catalog_write_capacity` 接在 `0029_push_audit_capacity` 之后。报表保存完整的表和指标引用，指标保存计算口径以及变更前后的来源快照。按字符校验通过的内容在多字节编码下可能超过旧列的字节上限。升级不改变接口校验、权限或审计范围。

| 数据库 | 预期结构和处理 |
| --- | --- |
| MySQL 8 | 将 `p_report_asset.related_tables_json`、`related_indicators_json` 扩为非空 `LONGTEXT`，将 `p_indicator_item.caliber_sql`、`p_indicator_change_log.before_json`、`after_json` 扩为可空 `LONGTEXT`。沿用各列字符集和排序规则。 |
| PostgreSQL | 新装和常规基线已是 `TEXT`。只有早期增量 `0003` 建表产生的两列报表引用需要从 `VARCHAR(4000)` 扩为 `TEXT`。保留 `NOT NULL` 和空数组默认值。主键序列和编号生成方式不变。 |
| SQLite | 沿用 `TEXT`，无需物理变更。 |
| GaussDB/DWS | [适配器](../alembic/DWS_MIGRATION_COMPATIBILITY.md#0030_catalog_write_capacity)核对五列的类型、可空性和默认值。 |

1. 备份并在恢复副本核对 `status`、`plan` 和物理结构。先用原版本核验已登记库，另查历史增量生成的非预期差异，例如主键的序列默认值。区分上述两处旧列宽与其他偏差，逐项核实后再部署。不要为消除核验差异直接删除序列、改写账本或强行登记。
2. 预留维护窗口、锁等待时间和重建大表的空间。MySQL 会隐式提交 DDL，执行前会检查三表所有目标列，按表合并修改。如列缺失，或类型、可空性、默认值、注释或额外属性与预期不符，先处理冲突。这五列可以混用 `TEXT`、`MEDIUMTEXT`、`LONGTEXT`，重试将跳过已完成列。相邻的 `caliber_formula` 必须保持可空 `TEXT`，预检只检查它，不修改。PostgreSQL 只转换匹配历史定义的列，使用显式非默认排序规则或自定义域的旧列需单独核实。
3. 执行 `apply`、`verify` 并重复执行。逐项比较迁移前后的报表、指标和历史记录，在副本上验证大批量引用和多字节口径的新增、编辑与审计。MySQL 传输仍受 `max_allowed_packet` 及部署请求大小约束。
4. 若能独立回退应用进程，须先在副本验证旧代码读写大记录及审计均兼容，确认启动时不会调用旧版迁移工具。保留宽列和迁移记录，用新版 CLI 核验。只认识 `0029` 的 CLI 会拒绝 `0030` 账本。[Compose 升级与回滚](../../DEPLOYMENT.md#compose-升级与回滚)需将镜像和数据库一起考虑。如需恢复旧库，先核对备份后新增数据并演练恢复。禁止直接缩窄、截断或回写旧版本号。

### 账号活动与会话版本

`0032_account_activity` 在 `0031_health_reports` 后增加 `p_account_activity` 和 `p_admin_user.session_version INTEGER NOT NULL DEFAULT 0`。已有账号的初始版本为 0，以兼容升级前的签名会话。账号密码发生变更后，旧版本会话失效。不要把版本重置为 0。迁移不修改用户名、密码散列、角色或权限，不导入浏览器记录。

个人记录的主键为 `(user_id, category, resource, resource_id)`。账号使用内部 ID。各记录的含义如下。

| category | resource | resource_id | sequence_no |
| --- | --- | --- | --- |
| `recent`、`saved` | `dwm`、`indicator`、`report`、`apiAsset` | 资产内部主键的十进制文本 | 账号内相应列表的排序值。最近访问最多 30 项 |
| `notice` | `password` | 最近一次改密通知的标识 | 通知时间，毫秒 |
| `seen` | `todo`、`password` | 待办 ID 或改密通知键 | 用户已读的版本。待办更新后再次成为未读 |

在隔离恢复副本执行 `apply` 和 `verify`，再重复一次。已有表和会话列必须与目标定义匹配，中断后可补齐缺少的一项。DWS 分布和升级验证见[适配说明](../alembic/DWS_MIGRATION_COMPATIBILITY.md#0032_account_activity)。回退时保留个人记录和会话版本，按[部署手册](../../DEPLOYMENT.md#5-database-migration)处理旧代码的会话识别差异。

### AI 服务凭据

`0033_ai_credentials` 在 `0032_account_activity` 之后新增独立表 `p_ai_credential`。`kind VARCHAR(16)` 为主键，`llm` 和 `rag` 分别标识模型服务与外部检索服务。`ciphertext TEXT NOT NULL` 只存后端加密后的凭据。两类凭据不进入参数字典、目录快照或初始化数据导出。

迁移只创建空表，不读取或导入旧部署中的服务密钥。升级后由管理员在「系统管理 → AI 管理」分别配置需要的凭据。备份时保护数据库副本，单独保管解密所需的密钥材料。测试恢复时用隔离的模拟接口确认凭据可用，避免将内容写入验收记录。

在恢复副本上执行 `apply`、`verify`，重复执行后确认账号活动和已配置凭据保留。已有同名表的列或主键不兼容时停止升级。DWS 见[凭据表适配说明](../alembic/DWS_MIGRATION_COMPATIBILITY.md#0033_ai_credentials)。回退时保留该表，按[部署手册](../../DEPLOYMENT.md#5-database-migration)在隔离副本验证旧版本所需配置。

### GaussDB(DWS) 8.1.3 fresh-baseline compatibility

当前明确的 DWS fresh-install DDL compatibility 目标为 GaussDB(DWS) 8.1.3，不代表对所有 GaussDB/DWS 8.x 版本作兼容保证。维护者提供的修复前真实 preflight 为 61 条语句中 56 PASS / 5 FAIL；本次针对全部五个实测失败点修复。相关 physical DDL decisions：当次基线中的 42 张表显式声明 `DISTRIBUTE BY REPLICATION/HASH`；不创建 physical `FOREIGN KEY`；不使用 8.1.3 不支持的 `CREATE INDEX IF NOT EXISTS`；`p_operation_log.id` 使用 `BIGSERIAL PRIMARY KEY`，逻辑 schema parser 将其视为 `BIGINT PRIMARY KEY` 并在 DWS reflection 中规范化 sequence-generated default。修复后的完整 DWS preflight 仍需在真实目标环境由维护者执行确认。

执行真实 baseline 前可运行 `python backend/scripts/dws_schema_preflight.py --profile <gaussdb-profile>`。该 runner 仅接受 GaussDB profile，拒绝已含用户表的目标 schema，逐条执行 profile-rendered DDL、收集全部失败并最终 rollback；它不写 `alembic_version`，也不执行 migration 或 seed。

GaussDB(DWS) 8.1.3 的 catalog reflection 查询直接返回 `pg_constraint.conkey/confkey`、`pg_index.indkey` 原始向量及 relation id，再由 Python 借助 `pg_attribute(attrelid, attnum)` 映射按原顺序展开，保留复合键、FK 配对和多列索引顺序。此路径不依赖 `LATERAL`、`WITH ORDINALITY`、或 FROM 子句中的 correlated set-returning function；PostgreSQL 仍保留原有 `LATERAL unnest(... WITH ORDINALITY)` 实现。DWS 8.1.3 的反射兼容性仍需维护者在真实目标环境验收，离线测试不代表在线验证通过。

对已经初始化的 DWS schema，可先运行 `python backend/scripts/dws_verify_metadata_preflight.py --profile <gaussdb-profile>`。此 runner 分两阶段复用正式 reflection 路径：先探测 columns、attributes、constraints、referential constraints、indexes 和 relation names 六组只读 metadata SQL 的 execute/fetch，再调用正式 `reflect_schema()` 归一化 catalog values 并构建非空 `SchemaModel`。只有 SQL 与 semantic reflection 两阶段均 PASS，才表示 preflight 完整通过；SQL fetch 成功不能替代 catalog value normalization。此 runner 不比较完整 schema contract，也不执行 DDL/DML、migration、seed 或 apply，不要求重新初始化数据库。随后应运行 `schema_migrate.py status` 与只读 `plan`，逐 revision 审核，不要仅凭 preflight 自动 apply。

后续结构变更只新增 `backend/alembic/versions/` revision，不修改已发布 revision，不提供自动 downgrade。`0002_portable_asset_filter`、`0003_open_repository_modules`、`0004_metadata_ingestion_identity`、`0005_rbac_persistence`、`0006_field_mapping_upstream_id`、`0007_binary_status_contract`、`0008_indicator_semantic_contract`、`0009_upstream_option_contract`、`0010_field_mapping_identity`、`0011_push_job_freq_desc_capacity`、`0012_search_hot_keywords`、`0013_field_filter_index`、`0014_rag_search_config`、`0015_ai_llm_daily_quota`、`0016_root_example` 和 `0017_indicator_source_lineage`、`0018_lineage_impact_index` 是增量示例；`0004` 为 Asset source-scoped identity、Lineage import/content bookkeeping 提供 forward migration，并移除 legacy `table_name` global unique 约束；`0006` 将字段映射已有的 `upstream_system_id` 收口为 `p_upstream_system.system_pk` 外键，并对历史数据执行不猜测的 backfill；`0007` 将码值表可用状态从 legacy `active/draft/disabled` 收口为 `enabled/disabled`，并将历史 `active` / `draft` 分别迁移为 `enabled` / `disabled`；`0008` 为指标增加稳定 asset/field ID、聚合和语义生命周期字段，只对唯一精确的非删除资产/字段执行 backfill，歧义值保持 NULL，并保留原字符串快照；`0009` 仅补齐平台级 `UPSTREAM_DB_TYPE` 技术码值，不自动播种零售 `UPSTREAM_DEPT` Demo 业务值，也不改写已有字典或业务记录；零售部门样例仅由显式 Community Demo seed 提供；`0010` 移除字段映射旧的 source-only 唯一索引，并创建完整五元身份的普通查询索引，不改写映射数据；`0011` 将 `p_push_job.freq_desc` 从旧 `VARCHAR(200)` 扩为 `VARCHAR(1000)`（旧 DWP 契约，容纳真实中文频率描述），只扩宽、不截断、不改写数据，SQLite 保持无长度限制 `TEXT`；`0012` 新增 `p_search_hot_keyword`，并以 add-only 方式补入中性默认推荐词，不覆盖既有自定义内容；`0013` 为 `p_field_mapping_field(table_pk, is_deleted)` 创建非唯一复合索引，支持按表和源系统筛选字段映射，不改写数据；`0015` 新增 `p_ai_llm_daily_usage` 全局每日计数表，并在现有系统参数字典中 add-only seed 隐藏、inactive 的 `AI_LLM_DAILY_LIMIT`（默认 50）；已有有效配置和计数保持不变，DWS 提供显式 adapter；`0016_root_example` 仅增加 nullable `p_root_item.root_example` 并保留已有词根字段；`0017_indicator_source_lineage` 增加可空的公式/SQL 文档列和 `p_indicator_source` 稳定多来源关系，保留旧 ID 列与来源文本，只回填已存在的稳定 ID，不推导业务公式或清理关系。SQLite、PostgreSQL 与 MySQL 的 fresh/upgrade 路径都会从 baseline 升级到同一 head。DWS 保留离线基线与静态兼容验证，并提供 rollback-only `dws_schema_preflight.py` 对配置的 GaussDB 实例逐条探测 baseline DDL；其 JDBC/provider 路径不宣称 online Alembic parity。

业务服务使用 `__app__.` 逻辑 schema 或 SQLAlchemy Core；物理 schema、参数风格和连接池由 `backend/app/db/` Provider 统一处理。禁止在服务层写 `dwp.`、数据库类型分支或手工替换占位符。

0019 增加独立对账发布、目标和明细表，保持旧业务快照。参见[发布与兼容策略](../../docs/lineage-reconciliation.md)。

## 上游卸数计划

`0034_upstream_interval` 在 `0033_ai_credentials` 之后向 `p_upstream_system` 增加三个允许为空、无默认值的列。`unload_interval_minutes` 是 BIGINT，`unload_start_time` 和 `unload_end_time` 是 VARCHAR(5)。SQLite 分别使用 INTEGER 和 TEXT。迁移先检查已有列定义，冲突时停止，只补齐缺失的列。新装使用同一结构。

- 历史行的三列均为 NULL。固定时点只存 `p_upstream_unload_time`，不分析时点间距。
- 间隔分钟非空时，每天从首个时刻开始，结束为空表示次日零点。系统不保存固定明细。服务在同一事务更新规则、清除另一模式的配置并记录变更。`unload_count` 记录每日计划次数，不能用来推断模式或实际执行量。
- 列表随系统行读取间隔规则，仅批量读取固定系统的时点。按[接口契约](../../docs/api-contract.md#7-上游卸数模块-upstreams)核对切换、回读和旧客户端请求。

在隔离库对比升级前后的固定行数与具体时刻，验证重复 `apply` 无操作。回退应保留列和迁移账本或恢复已验证的完整备份，详见[部署手册](../../DEPLOYMENT.md#5-database-migration)和 [DWS 适配说明](../alembic/DWS_MIGRATION_COMPATIBILITY.md#0034_upstream_interval)。

## 操作日志检索

`0035_log_filters` 在 `0034_upstream_interval` 之后为 `p_operation_log` 补齐四个非唯一 B-tree 索引。新库基线与运行时元数据使用相同列顺序。表数据、主键和 DWS 分布方式保持原样。

| 索引 | 键列 | 用途 |
| --- | --- | --- |
| `idx_p_operation_log_time` | `created_at, id` | 全站按时间、编号倒序翻页与时间范围检索 |
| `idx_p_operation_log_user_time` | `user_id, created_at, id` | 在账号等值范围内取页，保留账号精确比较 |
| `idx_p_operation_log_object` | `operation_object` | 按对象或批次编号等值查找 |
| `idx_p_operation_log_remark` | `remark` | 按治理操作请求标识等值检查重放 |

迁移和在线核验使用相同的判等逻辑。预检全部保留名称，遇到定义冲突时停止。已存在的异名索引需要是可用的非唯一普通索引，且完整前导键符合查询要求。按时间查找时，时间和编号要同向，账号等值键方向不限。PostgreSQL 和 DWS 同时核对默认空值次序。SQLite 行号或 InnoDB 二级索引末尾的单列主键只有在能证明等价时才能补足隐含的 `id`。保留名称必须有完整显式列，不能靠隐含列或额外尾列满足。

SQLite 基线的日志键使用默认 BINARY 排序规则。对于自行修改列定义的旧库，在隔离副本核对建表语句中的列排序规则与实际索引，并用查询计划确认对象、备注和账号等值查询及时间排序能用到索引。单独检查索引的 BINARY 标志无法排除列声明为 NOCASE 等差异。不要在迁移中直接更改列排序规则或历史值。

旧版仅按时间、模块或状态建的索引可能仍对本地业务有用，迁移保留这些索引。精确总数、大偏移及跨多列的任意子串匹配仍可能扫描大量记录。升级前复核查询计划、建索引所需空间、锁等待和日志写入开销。按[部署手册](../../DEPLOYMENT.md#5-database-migration)在隔离副本演练升级、重复执行与回退。

## 静态来源目录和配对索引

| 增量 | 写入和查询边界 |
| --- | --- |
| `0037_lineage_pair` | `idx_p_lineage_edge_pair (snapshot_id, source_node_id, target_node_id)` 用两个端点配对程序事实。单端索引在一个来源指向许多目标时会反复检查同一批边。保留原索引供上下游遍历使用。 |
| `0038_ref_directory` | `p_ref_directory` 保存作用域、格式、发布数、精确来源数和关系数、最近诊断。`p_ref_source` 保存候选及排序序号。`p_ref_pair` 以候选键和序号定位关系，保留发布、绑定、冲突及事实配对键。DWS 复制小型目录头，另两表按候选键分布。 |
| `0039_ref_source_page` | `idx_ref_source_page (scope_key, position_no)` 支持限定试点后按连续序号取页。 |

两个索引均为非唯一的有序查找索引。增量会检查同名冲突，复用符合条件的完整前导列。MySQL 的配对查询带规范索引名的优化提示，实际使用异名等效索引时需核实计划。MySQL 的目录表使用 InnoDB、utf8mb4 和 utf8mb4_0900_ai_ci。关联历史对账包、作用域和血缘表时，仅将驱动侧的摘要、配对快照 ID 和经过 URL 编码或摘要化的端点 ID 转为 ASCII，保留被查表的索引列。快照及端点仍按原始字节复核，兼容旧表与目录使用不同排序规则的情况。增加索引会占用空间并增加血缘导入的写入量。评估大批次时还要计入目录重建的事务时长、临时内存与日志量。

升级前备份元数据库，按[部署手册](../../DEPLOYMENT.md#5-database-migration)核对目标并暂停旧写入端。在同一 profile 上依次执行 `plan`、`apply` 和 `verify`。结构就绪后，`apply` 还会在试点锁内补建缺失或过期的目录。发布准入记录只追加，补录旧批次也会改变发布数。只读 `verify` 检查格式、准入数及实际来源和关系行数，不能替代逐条内容审计。没有试点或尚无已准入发布时可以没有目录头。

DDL 或回填中断时先查账本、物理对象和错误信息。核清冲突后重跑 `apply` 和 `verify`，即使账本已到目标版本也要验证目录。应用回退保留结构、准入和决策记录。旧写入端可能继续准入发布，恢复新版本前需再次停止旧写入并执行这两个命令。不要回拨账本或手工清空表。[试点使用和证据范围](../../docs/reference-candidates.md)

## 血缘发布时刻与活动快照

`0036_lineage_clock` 在 `0035_log_filters` 后为 `p_lineage_snapshot` 添加非唯一索引 `idx_p_lineage_status (status_code)`。入口先限定 ACTIVE，再按有效生成时间和快照编号降序选一条。常规发布只有一个活动快照，索引无需维护长时间键或编号。多个活动行仍需比较排序。历史很多但活动行很少时，核对实际扫描行数、发布切换开销和索引空间。已有适用的非唯一、完整前导键可复用，按来源开头的机器接口索引不覆盖全局查询。规范名称已被占用或定义冲突时停止。SQLite 的索引必须沿用状态列的排序规则。核对物理表和列的完整名称，带额外空格的列或独立的同名大小写变体不能代替目标列。PostgreSQL 的时间列须为原生类型，带约束的域可能拒绝写入微秒值。

快照和 `p_lineage_edge` 各增加可空的 `generated_at_utc`，无默认值。MySQL 8 使用 `DATETIME(6)`，其余使用 `TIMESTAMP`，均保存无时区的 UTC 值。新发布同时保留原 `generated_at`。读取每条记录时优先用自己的精确值，缺失才读原列。SQLite 比较不同 ISO 分隔符和显式偏移时保留微秒。旧值丢失的精度和时区无从确认，不自动回填。重放旧批次也不改时间。

按[部署手册](../../DEPLOYMENT.md#5-database-migration)先升级结构，再切换读写程序。迁移在首次 DDL 前核对两列和索引，重复应用时只补缺项。已提交部分 DDL 时保留数据和账本，核清现状再继续。MySQL 的原列可能因会话时区不同显示不同值，旧程序也可能舍入微秒。混用版本前复核时区、精度和历史配对。应用回退时保留新列、索引及账本。
