# Table Ownership

每张业务表都有单一归属模块。归属决定谁维护 schema、seed、查询和写入契约；它不决定产品 Edition。仓库中已经存在的模块和表默认属于同一 open repository contract。

## Canonical baseline

以下是当前四方言基线中的平台表归属。目标 revision 与执行方式见[初始化与增量执行](../backend/schema/README.md#初始化与增量执行)。

| Owner | Tables |
| --- | --- |
| shared/core | `p_system`, `p_data_source` |
| system | `p_admin_user`, `p_account_activity`, `p_menu`, `p_code_category`, `p_code_item`, `p_operation_log`, `p_ai_llm_daily_usage` |
| rbac | `p_role`, `p_permission`, `p_role_permission` |
| dwm | `p_asset_domain`, `p_asset_layer`, `p_asset_table`, `p_asset_field`, `p_asset_change_log` |
| mapping | `p_field_mapping_table`, `p_field_mapping_field` |
| root | `p_root_category`, `p_root_item`, `p_root_change_log` |
| indicator | `p_indicator_item`, `p_indicator_source`, `p_indicator_path_config`, `p_indicator_change_log` |
| apiAsset | `p_api_asset`, `p_api_param`, `p_api_response_field`, `p_api_relation` |
| upstream | `p_upstream_system`, `p_upstream_unload_time`, `p_upstream_change_log` |
| push | `p_push_system`, `p_push_job`, `p_push_job_field`, `p_push_change_log` |
| report | `p_report_asset` |
| governanceTodos | `p_governance_todo`, `p_governance_todo_asset`, `p_governance_todo_event` |
| 资产体检报告 | `p_health_binding`, `p_health_report`, `p_health_finding`, `p_health_tracking`, `p_health_receipt` |
| 手工码表登记 | `p_manual_code_table`, `p_manual_code_registration`, `p_manual_code_table_standard` |
| 静态来源候选 | `p_ref_candidate_scope`, `p_ref_candidate_release`, `p_ref_candidate_binding`, `p_ref_candidate_decision`, `p_ref_candidate_evidence`, `p_ref_directory`, `p_ref_source`, `p_ref_pair` |
| lineage | `p_lineage_snapshot`, `p_lineage_node`, `p_lineage_edge` |
| 依赖对账 | `p_recon_batch`, `p_recon_target`, `p_recon_row` |
| 血缘审计 | `p_audit_batch`, `p_audit_fact` |
| 解析覆盖 | `p_lineage_coverage` |
| search | `p_search_hot_keyword` |

四方言保持相同的 table/column/primary-key/unique/logical relationship/index contract；SQLite、PostgreSQL、MySQL 保持相同的 physical FK inventory，DWS 因目标版本不支持 FOREIGN KEY constraint 而仅保留 logical relationship。类型使用各数据库的等价表示。`p_asset_table` 的 source-scoped identity columns 与 `uq_p_asset_ingestion_identity` unique constraint 由 #114 contract mapping 使用，不能作为外部 Collector 的 wire shape。`p_push_system.master_system_id` 关联 shared `p_system`，用于复用现有 Push Service 的 master-system contract。

## Lineage storage boundary

`lineage` 模块、持久化 storage 和外部 collector 是三个不同概念：

- `p_lineage_snapshot`、`p_lineage_node`、`p_lineage_edge` 是仓库自身的 canonical storage，由 baseline 和 forward migration 创建；其 source/content/ingestion bookkeeping 由 `0004_metadata_ingestion_identity` 维护；
- `ASSET_DB_PROFILE` 同时为资产元数据与血缘选择 DAP 参数库（含其物理 Schema），不另设 lineage profile；
- `LINEAGE_DB_PROFILE`、`LINEAGE_STORAGE_MODE` 已废弃并被忽略，任何环境都不再有受控 POC snapshot 回退；
- 没有 ACTIVE 快照是正常空状态（`no_active_snapshot`），配置缺失/无效与库不可达分别报 `LINEAGE_CONFIGURATION_ERROR` 和 `LINEAGE_DATA_SOURCE_ERROR`；
- `backend/app/services/lineage_collector.py` 只有在外部 scheduler/source profile 可用时才执行采集，不影响 lineage route 和模块存在性。

缺少 storage/profile/collector 时，API 返回现有 `LINEAGE_CONFIGURATION_ERROR` 或 `LINEAGE_DATA_SOURCE_ERROR`，不使用 Edition 名义返回 404。

## Cross-module relationships

- `p_account_activity.user_id` 关联 `p_admin_user.id`。账号重命名保留收藏、最近访问与已读状态，删除账号时在同一事务中清理个人记录。资产通过类型和稳定主键定位，治理通知通过待办 ID 定位，读取时重新核对权限和当前对象，不复制资产标题、字段、待办正文或密码。表结构与升级说明见[账号活动与会话版本](../backend/schema/README.md#账号活动与会话版本)。
- 治理待办使用 `todo_id` 关联资产和历史，两个子表都限制硬删除父记录。DWS 通过服务事务维持同一约束。关联表的 `asset_type` 与 `asset_pk` 共同定位数仓表、指标、报表或 API 的内部主键，跨类型关系由服务层校验。移除关联只把 `active` 设为 `N`，后续读取仍检查历史涉及的资产。负责人和操作人使用用户名，保留既有处理记录。
- `p_field_mapping_table.upstream_system_id` 是字段映射的系统身份，逻辑关联 `p_upstream_system.system_pk`（RESTRICT）；`data_source_id` 仅保留为可空的 shared `p_data_source` 兼容关系，不能用于系统身份筛选。单条表映射由 `table_pk` 持久化定位，应用层业务身份为 `(upstream_system_id, source_table_name, target_layer_code, target_table_name, load_mode)`；对应索引不设 UNIQUE，避免 nullable 目标字段在不同数据库中的唯一语义差异，导入服务负责阻止完全相同身份冲突。导入和硬删除上游系统都先锁定相同的上游记录，再检查映射。按数据源解析的导入沿用相同锁序，先上游、后数据源。SQLite 在读取归属前预留写事务。导入预览不持有写锁。
- `p_upstream_system.data_source_id` 逻辑关联 shared `p_data_source`（RESTRICT）；upstream 的连接信息仍是 deployment metadata，不代表实际连接已经可用。
- 字段映射查询、统计、表/字段维度和导出链路统一按 `upstream_system_id` 关联；系统名称只用于阅读，`system_abbr` 作为用户侧消歧编码。
- `p_push_system.master_system_id` 逻辑关联 `p_system`；`p_push_job` / `p_push_job_field` 保留 CASCADE 关系语义，hard-delete 服务在同一事务中显式按 child → parent 顺序删除。
- `p_indicator_item.source_asset_id` 与 `p_indicator_item.result_field_id` 分别引用 `p_asset_table.asset_id` 与 `p_asset_field.field_id` 的稳定身份；字段归属由 Indicator Service deterministic 校验，兼容快照字段不承担唯一关联职责。
- `p_asset_table.asset_id` 与 `p_asset_field.field_id` 都是 lifetime identity：整表删除保留资产与字段 tombstone（`is_deleted = 'Y'`），已分配 ID 永不代表另一个逻辑对象；同一 source-scoped asset re-import 恢复原 `asset_id`，已删除字段仍按字段生命周期分配新 ID。
- `p_asset_field.field_id` 是字段 historical identity：字段从 source 集合消失时以 `is_deleted = 'Y'` 软删除并保留 ID，ID 单调分配、不复用；active 匹配键为 `(asset_id, casefold(field_name))`，读路径只返回 `is_deleted = 'N'` 的字段。
- lineage child tables 通过 `snapshot_id` 逻辑关联 lineage snapshot，关系契约保留 CASCADE 语义；当前 snapshot 通过 ACTIVE/INACTIVE 状态切换，没有 hard-delete 路径。
- DWS 不物理执行上述 relationship contract；RESTRICT 所保护的 `p_system`、`p_data_source` 等 parent 当前没有 hard-delete 路径。上游系统 hard-delete 在同一事务内拒绝仍被字段映射（包含软删除映射）引用的系统，并先删除 unload-time children；RBAC role 删除先删 role-permission rows；Push hard-delete 按 field → job → system 顺序显式清理，字段映射只软删除，lineage snapshot 不 hard-delete。`p_api_asset` 和 `p_push_system` 对 `p_system` 的关系同样保留 RESTRICT 语义。
- API Asset、Mapping、Report 等服务继续使用现有 SQLAlchemy Core / Provider contract，不新增数据库访问层。

## p_asset_table / p_asset_field ownership

`p_asset_table` 与 `p_asset_field` 的列按资产类别划分写入方：

- `source_key IS NOT NULL`（source-bound）：`table_name` / `schema_name` / `catalog_name` / `database_name` / `table_desc` 及字段技术列（`field_name` / `data_type` / flags / `field_order` / `field_desc`）由 metadata ingestion 独占；`table_cn_name` / `layer_code` / `domain_code` / `owner_name` / `grain_desc` / `cycle_desc` 与字段 `field_cn_name` / `enum_desc` 属于 portal，ingestion update 永不写入。
- `source_key IS NULL`（portal-only）：全部非 system 列由人工编辑维护。
- source-bound 资产的人工编辑只允许 portal-owned 列；修改 source-owned 列返回 `422 SOURCE_OWNED_ATTRIBUTE`，整请求不落库。
- ingestion `unchanged` 判定只使用 source-owned projection：人工修改 portal-owned 列后重复同步不会触发写入。
- 长期 invariant：portal-owned 列不得被 metadata 同步静默清空或覆盖；`asset_id` 是 canonical read identity，`table_name` 只承担 0 / 1 / N 兼容查找；资产与字段删除都保留 tombstone，stable ID 永不被其他逻辑对象复用，deleted-reference validation 必须确定性失败。完整 Identity Map 与 I1–I6 见 [metadata-ingestion.md](./metadata-ingestion.md)，逐条验收由 `backend/tests/test_asset_sync_lifecycle.py` 守护。

完整列级矩阵与 merge / presence 语义见 [metadata-ingestion.md](./metadata-ingestion.md)。

## Supplementary DDL

`docs/pg/` 和 `docs/dws/` 保留为方言说明、历史迁移参考和部署 catalog。PostgreSQL supplementary DDL 保留 physical FK；DWS supplementary DDL 不创建 physical FK，并依赖 logical relationship contract 与 application-level delete behavior。它们不能再被解释为某个仓库模块的产品锁或 baseline 排除清单。

`p_field_mapping_change_log` 的旧 DDL 目前没有对应 runtime service/SQLAlchemy declaration，也不在 canonical 41-table inventory；它作为 docs-only historical/reference artifact 保留，待实际 runtime 使用时再按正常 migration 流程纳入，不得作为当前 module availability 判据。

## Instance state versus module availability

- `p_menu.is_active` / menu `status`：管理员可以配置实例菜单是否展示；这是 instance visibility。
- `p_*.*status_code`、`enabled_flag`、`is_deleted`：业务记录状态；这是 data/business state。
- database profile、driver、credential、external API、storage profile 和 dangerous write readiness：deployment/runtime selection and diagnostics；它们不是 module availability 或 license gate。
- source/runtime module set：由仓库 manifest 和 route composition 固定为 open by default。

新增表时先确定 owner，再更新四份方言 schema 的逻辑契约、适用的 physical FK、Alembic revision、reflection/verify、seed 和相关 contract tests。禁止通过缺表、静默跳过 provider 或 route 404 制造产品 Edition 边界。
