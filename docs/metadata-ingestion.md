# Metadata Ingestion Contract

Data Asset Portal 的外部元数据边界是：

```text
External System
      ↓
curated metadata
      ↓
DAP Metadata Contract
      ↓
Metadata API
      ↓
DAP
```

DAP 是元数据消费者和资产目录：它接收外部系统已经整理好的资产数据，校验、归一化、幂等比较、持久化、审计并展示。DAP 不主动发现数据、不扫描数据库、不解析 SQL、不计算血缘，也不承担数据生产或离线计算能力。

`p_asset_table`、`p_asset_field`、`p_lineage_snapshot`、`p_lineage_node`、`p_lineage_edge`、内部 asset ID、物理 schema 和 migration 都是 DAP implementation detail。外部生产者只依赖 versioned JSON/HTTP Contract，不应 import 或直接写这些表。

## DAP 与外部生产者的职责

DAP Core 负责：

```text
Receive → Validate → Normalize → Idempotency → Persist → Audit → Expose
```

外部系统（例如治理平台、lakehouse-toolkit、ETL 平台或自定义程序）负责自行采集、筛选、识别并整理元数据，然后提交 HTTP。它们可以自行决定如何连接 source、解析 SQL/血缘、调度和重试；这些能力不属于 DAP Core。

DAP 不提供数据库 connector、扫描 runtime、统一调度器、SQL/Python/Shell parser、血缘计算引擎或通用 plugin framework。内部 migration、seed、repair、maintenance 和 tests 仍可在明确内部边界内直接操作数据库。

接入运行中的 PostgreSQL / MySQL，使用 [Lakehouse Toolkit 外部采集器](https://github.com/0verme/lakehouse-toolkit/blob/2d4e83a5cea7dbc947febd09acd940ad71dfa1d6/docs/dev/dap_catalog.md)，无需手工生成 JSON。已有文件时见 [Metadata API 最小资产导入 Demo](../examples/metadata_ingestion/README.md)。两条路径共用同一 API 和 `metadata:write` 权限。导入真实目录前，请核对 [PUBLIC_CATALOG_PROFILE](configuration.md) 是否符合名称、字段和注释的访问策略。

持续更新 PostgreSQL / MySQL 目录可参考[重复同步命令和 systemd 定时示例](../examples/metadata_ingestion/systemd/README.md)。每次明确采集范围，区分本批未出现的表与已提交完整字段清单中移除的字段。源端权限不足或结果不完整时，先停止提交。

## Versioning

当前 API resource family 为 `/api/metadata`，当前 public contract 为 `contractVersion=1.0`。`contractVersion` 是 payload schema major/minor；API path family 是 HTTP resource version。新增 optional 字段保持 additive；服务忽略未知字段。breaking field rename/remove/type change 使用新的 contract major，并在未来使用新的 API path version，例如 `/api/v2/metadata`。服务不会自动执行 schema registry migration。

## Source identity 与 Asset key

```json
{
  "source": {
    "type": "postgresql",
    "name": "warehouse-prod",
    "namespace": "finance",
    "instance": "dw-prod"
  },
  "collector": {
    "name": "postgresql-reference",
    "version": "0.1.0"
  }
}
```

- `source` 是真实被描述的系统。
- `collector` 是产生 payload 的程序；升级 collector 不会新建资产。
- `namespace` 是 source 内可选的逻辑作用域。
- Asset natural key 是 `(source, assetType, externalId)`。
- 没有 `externalId` 时使用 `qualifiedName`。
- 同一 source 的 stable `externalId` 更名会产生 update；没有 stable ID 时不会猜测 rename。
- 不同 source 的 `public.orders` 相互隔离。
- payload 默认不是 authoritative snapshot；缺失对象不会删除。`authoritative=true` 只返回 `deleteCandidate`，V1 不执行 destructive delete。

### Identity Map：写入身份与读取身份

同一份资产在写路径与读路径必须使用同一套身份。DAP 的身份定义如下：

| 场景 | 身份 | source-scoped | 读路径 |
| --- | --- | --- | --- |
| ingestion 写入 / compare / update | `(source_key, asset_type, external_id)`（缺 `externalId` 时用 `qualifiedName`） | 是 | — |
| 资产 canonical read identity | `asset_id` | 是（内部稳定主键） | `GET /api/assets/{assetId}`、`/fields`、`/ddl`、`PUT`、`DELETE` |
| 兼容查找 | `table_name` | 否（仅展示 / 旧书签） | `GET /api/assets/tables/{tableName}`：0 匹配 → `404`，1 匹配 → `200`，>1 匹配 → `409 ASSET_AMBIGUOUS` |
| 字段 historical identity | `field_id` | 是 | `fieldId` 出现在资产字段响应 |
| 指标语义引用 | `asset_id` + `field_id` | 是 | `p_indicator_item.source_asset_id` / `result_field_id` |
| 字段映射 | `(upstream_system_id, source_table)` + 字段名 | 是 | 字段映射模块 |
| 血缘 snapshot | `(source_key, importId)` + node externalId | 是 | 血缘模块 |

规则：

- 任何能写入的资产身份都必须能被读路径精确寻址；禁止用 `WHERE table_name = ? LIMIT 1` 作为跨 source 的定位方式。
- ingestion item result 只暴露 contract 身份（`index` / `externalKey` / `status` / `action` / `code` / `message` / `field`），**不返回内部 `assetId`**；由写路径创建的资产必须经读路径（列表 / 详情）反解 canonical `assetId`，不得把内部主键写进外部 Contract。
- `409 ASSET_AMBIGUOUS` 的 `error.details[]` 列出候选 `assetId`，调用方据此改用 `assetId` 精确定位。
- `source_key IS NULL` 的 legacy / portal-only 行不会被 ingestion claim；同表名的 source 资产是独立一行。

## Asset ingestion

Canonical endpoint：

```http
POST /api/metadata/assets/ingestions?dryRun=false
```

兼容 alias：`POST /api/metadata/assets:bulk-upsert`。

写入和预览使用相同的权限门禁，见 [API 契约的接入章节](api-contract.md#13-metadata-ingestion-contract)与 [RBAC 权限指南](rbac/README.md)。请求是 bulk payload，不是逐字段 HTTP：asset 默认最多 1000 条、每个 asset 1000 fields、总计 10000 fields；完整 lineage replace snapshot 默认最多 30000 nodes / 75000 edges。metadata body 默认上限 96 MiB，并同时受 `APP_MAX_CONTENT_LENGTH_MB`（默认 128 MiB）约束。可通过 `METADATA_MAX_*` 环境变量调整 lineage/body 限制；lineage nodes/edges 与 body 均有有限 hard ceiling。反向代理的请求体上限配置见[部署手册](../DEPLOYMENT.md#9-nginx)。

请求示例：

```json
{
  "contractVersion": "1.0",
  "source": {"type": "postgresql", "name": "warehouse-prod", "namespace": "finance"},
  "collector": {"name": "postgresql-reference", "version": "0.1.0"},
  "assets": [
    {
      "externalId": "public.orders",
      "qualifiedName": "public.orders",
      "assetType": "table",
      "catalog": "warehouse",
      "database": "analytics",
      "schema": "public",
      "name": "orders",
      "description": "订单表",
      "fields": [
        {
          "name": "order_id",
          "dataType": "integer",
          "nullable": false,
          "primaryKey": true,
          "ordinalPosition": 1,
          "description": "订单编号"
        }
      ]
    }
  ]
}
```

重复提交返回 `unchanged`，内容变化返回 `update`，首次提交返回 `create`。同一请求中的 duplicate natural key 是 conflict；语义校验在写库前完成，出现 invalid/conflict 时整批不写入。正式 ingestion 使用一个 transaction；持久化失败 rollback 整批。`dryRun=true` 或 `mode=preview` 只返回比较结果，不写业务数据，也不写 audit。

## Asset ownership 与 merge policy

`p_asset_table` 的列按资产类别划分 owner。资产类别由 `source_key` 决定：

- `source-bound`（`source_key IS NOT NULL`）：由 ingestion 依据 `(source_key, assetType, externalId)` 创建 / 更新，source 是技术元数据的 system of record；
- `portal-only`（`source_key IS NULL`）：人工创建、legacy 行或 demo seed；没有 source，因此没有 source-owned 列。

| 列 | Owner | ingestion create | ingestion update | manual source-bound | manual portal-only |
| --- | --- | --- | --- | --- | --- |
| `asset_id` | system | `next_pk` | 不变 | 只读 | 只读 |
| `source_key` | system | 写入 | identity，不参与 merge | 只读 | 保持 NULL |
| `asset_type` / `external_id` / `qualified_name` | source | 写入 | identity / rename | 只读 | 不适用 |
| `table_name` | source | 写入 | 更新（source rename） | 只读 | 可写 |
| `schema_name` | source | 写入（absent 时按 `qualifiedName` 派生） | 更新（派生值） | 只读 | 可写（absent 时按 layer 派生） |
| `catalog_name` / `database_name` | source | 写入（absent → NULL） | 三态 | 不适用 | 不适用 |
| `table_desc` | source | 写入（absent → NULL） | 三态 | 只读 | 可写 |
| `table_cn_name` | portal | fallback = `description` or `name` | **永不写** | 可写 | 可写 |
| `layer_code` / `domain_code` / `owner_name` / `grain_desc` / `cycle_desc` | portal | NULL | **永不写** | 可写 | 可写 |
| `field_count` | system | 实际 field 行数 | merge 后实际行数 | 写后重算 | 写后重算 |
| `is_deleted` | system | 默认 `N` | 不写 | 不写 | 不写 |
| `created_by` / `created_at` | system | actor / now | 不变 | 不变 | 不变 |
| `updated_by` / `updated_at` | system | actor / now | 仅在真实写入时更新 | actor | actor |

`source_key` / `asset_type` / `external_id` 是 identity 键，不是 merge 对象；`externalId` 变化 = 新 key = 新资产。`table_cn_name` 的 create fallback 之后只属于 portal：source description 的后续变化只反映在 `table_desc`。

### Merge 与 compare 规则

- ingestion 的 `unchanged` 判定只使用 source-owned projection（`assetType` / `qualifiedName` / `catalog` / `database` / `schema` / `name` / `description` 与字段级 source-owned 投影）；portal-owned 列与读模型 display fallback（`table.cn = table_cn_name or table_name`、`field.cn = field_cn_name or field_desc or field_name`）不参与比较。
- 人工只修改 portal-owned 属性后提交相同 source payload 必须返回 `unchanged`，并且**零写入**：asset / field 行不 UPDATE，`updated_at` / `updated_by` 不变，`p_asset_change_log` 不新增。
- ingestion update 只写 source-owned 列；`table_cn_name` / `layer_code` / `domain_code` / `owner_name` / `grain_desc` / `cycle_desc` 在 update 分支一律 preserve，不会因为上游修改任意技术元数据而被清空或覆盖。
- create 是唯一写入 portal-owned 列的 ingestion 分支：`table_cn_name = description or name`，其余 governance 列为 NULL。
- `p_asset_change_log` 的 before / after JSON 记录完整 source-owned projection（不保存原始 payload），使 source-owned 变化可审计。

### source-owned 标量三态

`description` / `catalog` / `database` 采用同一 presence 规则：

| wire 状态 | 语义 |
| --- | --- |
| key absent | update 保留现值；create 写 NULL |
| explicit `null` | 显式清空为 NULL |
| 空字符串 / 纯空白 | 显式清空为 NULL |
| 非空值 | strip 后写入 |

实现使用 Pydantic v2 `model_fields_set` 判定 presence，不修改 JSON wire shape；空值统一存 NULL，读 API 继续把 NULL 渲染为 `""`。

### 人工编辑 ownership enforcement

- `source-bound` 资产：`name` / `schema` / `desc` 属于 source-owned，人工修改返回确定性 `422 SOURCE_OWNED_ATTRIBUTE`，`error.details[]` 给出具体列；整请求原子失败，不写入任何列。
- `portal-only` 资产：全部非 system 列可编辑，`PUT /api/assets/{assetId}` 保持原语义（含 rename）。
- 只回传当前值（normalize 后相等）不视为修改，不触发拒绝；字段级约束见 [Field identity 与增量 merge](#field-identity-与增量-merge)。

### 空库首次人工编辑前配置分类

全新门户可以直接接入、检索和查看表。首次人工保存表信息时，`domain` 必须是已有的**主题域名称**，`layer` 必须是已有的**分层代码**。字典为空或值不匹配时，`PUT /api/assets/{assetId}` 返回 `422`，即使只想补负责人也需要这两项。

由站点运维确认分类后，在门户 PostgreSQL 库执行以下事务。把四个示例值换成本站批准的代码与名称，按实际配置替换 schema `dap`。示例采用大写字母开头的字母、数字或下划线代码。使用有权维护这两张表的账号，在已配置连接的环境中将脚本保存为 `classification.sql`，运行 `psql -X -v ON_ERROR_STOP=1 -f classification.sql`。

```sql
BEGIN;
SET LOCAL lock_timeout = '5s';
LOCK TABLE dap.p_asset_domain, dap.p_asset_layer IN SHARE ROW EXCLUSIVE MODE;
DO $classification$
DECLARE
  dc text NOT NULL := 'TRADE';
  dn text NOT NULL := '交易';
  lc text NOT NULL := 'DWD';
  ln text NOT NULL := '明细层';
BEGIN
  IF dc !~ '^[A-Z][A-Z0-9_]{0,63}$' OR lc !~ '^[A-Z][A-Z0-9_]{0,31}$'
     OR length(dn) NOT BETWEEN 1 AND 256 OR length(ln) NOT BETWEEN 1 AND 128
     OR dn ~ '^[[:space:]]|[[:space:]]$' OR ln ~ '^[[:space:]]|[[:space:]]$' THEN
    RAISE EXCEPTION '分类代码或名称无效';
  END IF;
  IF EXISTS (
    SELECT 1 FROM dap.p_asset_domain
    WHERE (upper(trim(domain_code)) = dc OR lower(trim(domain_name)) = lower(dn))
      AND (domain_code, domain_name, is_active, is_deleted) <> (dc, dn, 'Y', 'N')
  ) THEN
    RAISE EXCEPTION '主题域代码、名称或状态冲突';
  END IF;
  INSERT INTO dap.p_asset_domain (domain_code, domain_name)
    VALUES (dc, dn) ON CONFLICT (domain_code) DO NOTHING;
  IF EXISTS (
    SELECT 1 FROM dap.p_asset_layer
    WHERE (upper(trim(layer_code)) = lc OR lower(trim(layer_name)) = lower(ln))
      AND (layer_code, layer_name, is_active, is_deleted) <> (lc, ln, 'Y', 'N')
  ) THEN
    RAISE EXCEPTION '分层代码、名称或状态冲突';
  END IF;
  INSERT INTO dap.p_asset_layer (layer_code, layer_name)
    VALUES (lc, ln) ON CONFLICT (layer_code) DO NOTHING;
END;
$classification$;
COMMIT;
```

相同且启用的条目可重复执行，已有排序保持不变。同码异名、同名异码、停用或已删除的条目会触发整笔回滚，请核对字典后再试。脚本只补字典，不加载演示数据，也不给资产分配分类。刷新编辑页后，为每张表选择实际适用的主题域和分层再保存。

## Field identity 与增量 merge

`p_asset_field.field_id` 是字段的 historical identity，也是 `p_indicator_item.result_field_id` 的稳定引用。Ingestion 与人工编辑都不再 `DELETE ALL + recreate`，而是按稳定键增量 merge。

### Active matching key

```text
(asset_id, normalized_field_name)
WHERE is_deleted = 'N'

normalized_field_name = field_name.casefold()
```

- 同一 asset 最多一个 active field 命中同一 normalized name。
- 已删除（`is_deleted = 'Y'`）的历史行不参与匹配，也不会被重新激活。
- V1 不支持同一资产中仅大小写不同的字段名：payload 出现 `Foo` / `foo` 时 deterministic reject（`INVALID_DUPLICATE_FIELD`），不依赖数据库 collation，也不新增 DB unique constraint。

### field_id 生命周期

| 事件 | 行为 |
| --- | --- |
| 字段未变化 re-import | 不改 `field_id`，不产生字段 UPDATE，不刷新 `updated_at` |
| 字段 source-owned 技术属性变化 | 更新该字段行，`field_id` 不变 |
| 新字段 | 分配新的、单调递增的 `field_id` |
| 字段从权威集合消失 | 软删除：`is_deleted = 'Y'`，保留 `field_id` 与全部历史列 |
| rename（如 `customer_no` → `customer_id`） | 老字段软删除 + 新字段插入；`field_id` 不复用、不猜测 |
| 删除后同名字段再次出现 | 分配新的 `field_id`，绝不重新激活旧 ID |

没有 upstream 字段级 stable external key，因此禁止 Levenshtein / 相似度 / `field_order` / datatype / position 猜测 rename，也禁止 AI / embedding 判断。`field_id` 单调分配、不回收。

### fields collection 三态语义

| payload | 行为 |
| --- | --- |
| `fields` key 不存在 | NOOP：不新增、不更新、不删除、不重排，也不改写 `field_count` / `updated_at` |
| `fields: []` | 权威空集合：该资产全部 active field 软删除 |
| `fields: [...]` | 权威集合：命中字段增量更新，新字段插入，未列出的 active 字段软删除 |

### Ownership 与 presence

- source-owned：`field_name` / `data_type` / `nullable` / `primaryKey` / `partitionKey` / `ordinalPosition` / `description`（`field_desc`）。
- portal-owned：`field_cn_name` / `enum_desc`。Ingestion update 永不写这两列；只有新字段插入时写 display fallback（`field_cn_name = description or name`）。
- `description` 三态：absent → update 保留现值 / insert 写 NULL；`null` 或空字符串（含纯空白）→ 显式清空为 NULL；非空 → strip 后写入。merge / compare 不再使用 `field_desc or field_cn_name or field_name`。
- `ordinalPosition`：existing field present → 更新 `field_order`；absent → 保留；new field present → 使用提供值；absent → deterministic append（排在当前最大 order 之后）。仅数组顺序变化不会重排 existing fields。
- `unchanged` 判定只使用 source-owned projection；人工只修改 `field_cn_name` / `enum_desc` 后 re-import 必须为 `unchanged` 且零写入。
- `field_count` 永远表示 active field（`is_deleted = 'N'`）数量。

### Manual edit 路径

人工编辑走同一套 merge：

- `portal-only` 资产（`source_key IS NULL`）：字段可增删改，未变化字段保留 `field_id`，新字段新 ID，删除字段软删除；
- `source-bound` 资产：`field_cn_name` / `enum_desc` 可编辑；新增 / 删除 / rename / 修改 `dataType` / `nullable` / `primaryKey` / `partitionKey` 等技术属性返回确定性的 `422 SOURCE_OWNED_ATTRIBUTE`，整请求不落库。

### Asset identity 生命周期

`p_asset_table.asset_id` 是资产的 lifetime identity；`(source_key, asset_type, external_id)` 标识同一个 source-scoped logical asset。删除不能让已分配的 identity 回到可分配集合：

- 整表删除将资产行标记为 `is_deleted = 'Y'`，并将该资产全部 active 字段软删除；两类 tombstone 都保留原 numeric ID；
- 常规资产列表、详情、字段、DDL、名称兼容查询和目录计数只暴露 `is_deleted = 'N'` 的资产；
- 指标引用继续保留原 `source_asset_id` / `result_field_id`。验证会读取 tombstone 并确定性拒绝已删除资产/字段，不允许 fallback 到别的对象；
- 相同 source-scoped logical asset 再次导入时恢复原 asset row / `asset_id`；此前被删除的字段不会复活，按 field identity contract 分配新 `field_id`；
- 无关资产与字段只会取得新的 ID。这里复用既有 tombstone 列，不改变全局 `next_pk()`，也不需要 schema / migration 变更。

### Indicator 引用

`p_indicator_item.source_asset_id` / `result_field_id` 分别引用原 `asset_id` / `field_id`：

- 资产与字段仍存活：无关 re-import 后引用仍可解析；
- 字段被 source 删除或资产整表删除：identity tombstone 保留，semantic validation 返回现有的 `result field is deleted: <id>` / `asset is deleted: <id>` 错误，不会自动迁移到未来新对象；
- indicator read 保留持久化 stable IDs；引用落到 tombstone 时仍解析原 tombstone，不会借由其他对象补位；create/update 沿用现有 `422` semantic validation 契约；
- 不新增外键，不自动 repair indicator。

## Invariants 与 E2E 验收

Epic #257 把身份与同步语义固化为六条长期 invariant。它们不是设计口号：每一条都由 `backend/tests/test_asset_sync_lifecycle.py`（跨模块生命周期验收，真实 HTTP / DB / service）逐项执行。

| Invariant | 内容 | 验收测试 |
| --- | --- | --- |
| I1 Asset identity 稳定 | 同一 `(source, assetType, externalId)` 重复导入或从 tombstone 恢复时映射到同一 `asset_id`；删除不释放 ID 给其他逻辑资产 | `test_golden_path_import_govern_indicator_reimport_and_validate`、`test_reimport_targets_only_the_named_source_and_keeps_lookup_contract`、`test_same_source_reimport_restores_asset_but_not_deleted_field_id` |
| I2 Field identity 稳定 | 未变化字段重复同步后 `field_id` 不变；新字段新 ID；rename = delete + add；ID 不复用 | `test_field_lifecycle_add_remove_rename_and_recreate_by_http_ingestion` |
| I3 Ownership 分离 | source-owned 由同步更新，portal-owned 只能人工写入且同步永不覆盖 / 清空，system-owned 不由任何写入方手工设置 | `test_golden_path_import_govern_indicator_reimport_and_validate`、`test_source_bound_asset_manual_technical_edit_is_rejected_atomically` |
| I4 读写身份一致 | 写入的资产必须能被读路径精确寻址；同名多 source 不使用 first match | `test_golden_path_import_govern_indicator_reimport_and_validate`、`test_reimport_targets_only_the_named_source_and_keeps_lookup_contract` |
| I5 幂等可重放 | 相同 payload 重复提交不产生新行、不改变任何 ID、不改变 portal-owned 属性、不产生业务 UPDATE | `test_repeat_import_is_unchanged_without_business_write_but_keeps_audit_log`、`test_asset_source_owned_scalar_presence_during_lifecycle` |
| I6 引用安全优先 | 资产/字段删除与字段 rename 不产生静默错绑；引用要么保持原 identity，要么返回确定性 validation failure，不允许重用 ID 或自动迁移 | `test_removed_field_breaks_indicator_reference_without_migration`、`test_deleted_ids_stay_reserved_and_old_indicator_never_rebinds` |

补充边界：

- 「零写入」特指业务表与 `p_asset_change_log`；`p_operation_log` 仍在每次正式 ingestion 记录 audit（见 [Audit and status](#audit-and-status)），两者语义不同，不能相互推导。
- portal-only 资产（含 API 创建与 legacy 行）不参与 I1 的 claim 判定：出现同表名的 source 资产时两者独立共存，各自通过 `assetId` 精确访问。

## Lineage snapshot ingestion

Canonical endpoint：

```http
POST /api/metadata/lineage/ingestions?dryRun=false
```

兼容 alias：`POST /api/metadata/lineage:snapshots`。

V1 只支持 `snapshot.mode=replace`。Snapshot 必须 self-contained：edge 的 `sourceId` / `targetId` 必须在当前 `nodes[]` 中。完全重复 node/edge 会 deterministic deduplicate；相同 identity 的不同内容返回 conflict。table node 可以附带可选 `schema`（也接受 `schemaName` / `schema_name`）；该值是显式 Schema 元数据，持久化到既有 `attributes_json` 并在 lineage API 中以 `schema` 返回，不需要数据库 Migration。通用 `namespace` 仍保留原语义，可能表示 source 或 processing layer，**不会自动转换成 Schema**；旧快照缺少显式 Schema 时保持未分类。

```json
{
  "contractVersion": "1.0",
  "source": {"type": "postgresql", "name": "warehouse-prod", "namespace": "finance"},
  "collector": {"name": "lineage-reference", "version": "0.1.0"},
  "snapshot": {
    "externalSnapshotId": "run-2026-08-22-001",
    "generatedAt": "2026-08-22T10:00:00Z",
    "mode": "replace"
  },
  "nodes": [
    {"externalId": "table:public.orders", "type": "table", "name": "public.orders", "namespace": "public", "schema": "public"},
    {"externalId": "table:public.orders_daily", "type": "table", "name": "public.orders_daily", "namespace": "public", "schema": "public"}
  ],
  "edges": [
    {
      "sourceId": "table:public.orders",
      "targetId": "table:public.orders_daily",
      "type": "table_lineage",
      "evidence": {"type": "sql", "sourceRecordId": "query-1", "description": "controlled evidence"},
      "confidence": "high",
      "diagnostics": []
    }
  ]
}
```

Snapshot identity 是 `(source, importId/externalSnapshotId)`。相同 import 和相同 content hash 返回 `already_applied`；同一 import 使用不同内容返回 `409 conflict`。发布顺序为：validate → persist INACTIVE snapshot/nodes/edges → deactivate old ACTIVE → activate new → commit。nodes/edges 使用有限批次写入，但都处于同一个事务和同一个 snapshot；失败时旧 ACTIVE 仍保持 ACTIVE。V1 不实现 append/merge 或多段 snapshot。

新血缘发布按请求的显式偏移换算到 UTC，保留微秒。与对账包配对时使用快照本身的时刻，图上的边使用各自的时刻。重复导入同一批次不会重写时间或激活已退役的快照。已有批次缺少精确时刻时沿用原值，无法配对时应核对来源和批次，不能通过放宽时间精度消除差异。先完成[血缘结构升级](../backend/schema/README.md#血缘发布时刻与活动快照)。

## 大规模快照与 persistent 查询

默认 lineage capacity 以已观测的约 17514 nodes / 45407 semantic edges 为基准，并分别设置 30000 nodes、75000 edges 与 96 MiB request body 的有限上限，为快照波动留出余量。`METADATA_MAX_LINEAGE_NODES` / `METADATA_MAX_LINEAGE_EDGES` 可在 hard ceiling 内按部署调节；`METADATA_MAX_BODY_MB` 最高 128，实际值还受 `APP_MAX_CONTENT_LENGTH_MB` 与反向代理限制。示例 Nginx 配置为 128m。超限在发布前返回 413，不会先停用现有 ACTIVE snapshot。

persistent lineage bootstrap 从 ACTIVE snapshot 读取元数据、node/edge 计数和 deterministic root；search 在数据库侧限定 ACTIVE snapshot、table/task kind、名称和有限结果数；subgraph 使用 bounded frontier adjacency reads + application BFS，只 materialize 所选子图所需的节点和关系。表级视图只读取显式正式直边。程序归因、旧 V1 兼容与发布顺序见[离线业务事实 ADR](lineage-business-facts-adr.md)。development/test POC fixture 继续使用 in-memory 路径。

## Result and error model

成功响应包含稳定的 `ingestionId`、`correlationId`、`status`、`summary` 和 item results：

```json
{
  "ingestionId": "6c9f...",
  "correlationId": "request-123",
  "status": "completed",
  "contractVersion": "1.0",
  "dryRun": false,
  "durationMs": 12,
  "summary": {
    "received": 1,
    "valid": 1,
    "create": 1,
    "update": 0,
    "unchanged": 0,
    "conflict": 0,
    "invalid": 0,
    "failed": 0,
    "deleteCandidate": 0
  },
  "items": [{"index": 0, "externalKey": "public.orders", "status": "create", "action": "create"}]
}
```

item-level错误包含 `index`、`externalKey`、`code`、`message` 和可选 `field`；不返回 stack trace。请求体/批量上限返回 `413`，语义校验返回 `422`，重复 lineage import 内容冲突返回 `409`。带有 `ingestionId` 的 rejected response 同时保留统一 `error` envelope 和顶层 result summary，便于 Collector 直接读取 `status/items/errors`。未知 contract major 返回明确的 `UNSUPPORTED_CONTRACT_MAJOR`。

## Audit and status

正式 Asset / Lineage ingestion 复用 `OperationLogService.batch_audit`。Audit 只记录 source、collector、ingestion ID、snapshot ID、counts、duration、result 和错误摘要；不会保存完整 metadata payload、SQL evidence 或 diagnostics。使用：

```http
GET /api/metadata/ingestions/{ingestionId}
```

查询返回同一结果 envelope 的 summary 视图，并带有 audit 记录的 `durationMs`。Dry-run 不创建 audit record，因此没有可查询的持久状态。

## Database / migration

`#116` 已将 `p_lineage_snapshot`、`p_lineage_node`、`p_lineage_edge` 纳入四方言 canonical baseline、Alembic `0003_open_repository_modules` 和 Provider contract，满足 `LINEAGE_STORAGE_READY`。`#114` 的 `0004_metadata_ingestion_identity` 增加：

- `p_asset_table` 的 source-scoped identity、qualified name、catalog/database metadata；
- source/assetType/externalId unique constraint；
- `p_lineage_snapshot` 的 source key、content hash、ingestion ID；
- 从旧 `table_name UNIQUE` 到 source-scoped identity 的 forward migration。

现有 legacy rows 的新增列保持 nullable。资产读路径的 canonical identity 是 `asset_id`（#258）；`/api/assets/tables/{tableName}` 等兼容入口在唯一匹配时保持原行为，同名多匹配时返回确定的 `409 ASSET_AMBIGUOUS`，不再 first match。`source_key IS NULL` 的 legacy 行不会被 ingestion 自动 claim，仍可通过自身 `asset_id` 访问。升级前按仓库数据库备份策略保留 backup；仓库不提供 destructive automatic downgrade。

## Reference implementations

### 当前推荐：准备好的资产 JSON 导入

[examples/metadata_ingestion/README.md](../examples/metadata_ingestion/README.md) 和
[ingest_assets.py](../examples/metadata_ingestion/ingest_assets.py) 提供最小的通用 HTTP 导入 Demo。
它只读取外部系统已经整理好的 JSON，复用当前 Asset Contract，并调用
`POST /api/metadata/assets/ingestions`；不连接或扫描任何数据库。

仓库中早期的 [postgresql_collector.py](../examples/metadata_ingestion/postgresql_collector.py)
仍作为历史 reference script 保留，但不代表 DAP Core 自动支持 PostgreSQL，也不在本方向
继续扩展。数据库采集、资产识别和血缘解析应由独立的外部系统完成。

### Lineage JSON producer

- [sample-lineage.json](../examples/metadata_ingestion/sample-lineage.json)
- [publish_lineage.py](../examples/metadata_ingestion/publish_lineage.py)

Producer 只加载公共 JSON Contract 并通过 HTTP 调用 API，不 import DAP DB schema、Provider 或内部 Service。DAP 只接收和展示已经生成的 self-contained lineage snapshot，不负责解析或计算血缘。

静态 SQL 与调度配置的对账使用独立发布包，在血缘工作台查看授权摘要、目标上游和差异证据。[依赖对账指南](lineage-reconciliation.md)

## 血缘审计

管理员可通过 POST /api/metadata/audit/ingestions 接入经核验的 Toolkit ACTIVE 审计包。[契约与使用说明](lineage-audit.md)

血缘解析覆盖聚合通过独立的管理员入口发布。观察范围、内容哈希、读取权限和样例见[解析覆盖 V1 契约](lineage-coverage.md)。
