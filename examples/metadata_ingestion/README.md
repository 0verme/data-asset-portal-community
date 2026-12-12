# Metadata API 最小资产导入 Demo

这是一条**文件 → HTTP API** 的最小导入路径。它假设你已经从现有数据治理平台、
`lakehouse-toolkit`、ETL 平台或自定义程序得到整理好的资产 JSON；Demo 不连接任何源
数据库，也不负责发现、筛选或解析资产。

如果你手头是运行中的 PostgreSQL 或 MySQL，而不是现成 JSON，请走 [Lakehouse Toolkit 的数据库采集路径](https://github.com/0verme/lakehouse-toolkit/blob/2d4e83a5cea7dbc947febd09acd940ad71dfa1d6/docs/dev/dap_catalog.md)：填连接配置、依次执行 `check`、`preview`、`sync`，然后在门户搜索表名或字段注释。

首次导入验证通过后，可以按[定时同步示例](systemd/README.md)在采集机上重复运行，并核对源库变更、人工口径和索引状态。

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

> `DAP = metadata consumer / asset portal`，不是 database crawler、lineage parser 或
> ingestion platform。DAP 不主动扫描数据库、不解析 SQL、不计算血缘，也不承担数据生产或
> 离线计算能力。

如需让内网模型或 Coding Agent 从 DDL、数据字典或 ETL 配置生成载荷，使用
[Agent Ingestion Kit](AGENT-INGESTION.md) 中的 Schema、提示词和预演流程。

## 1. 当前 Contract 与示例数据

本 Demo 严格使用仓库现有的 `contractVersion: "1.0"`，canonical Contract 文档是：

- [Metadata Ingestion Contract](../../docs/metadata-ingestion.md)
- [ADR-001](../../docs/adr/001-metadata-ingestion-contract.md)
- [API Contract §13](../../docs/api-contract.md#13-metadata-ingestion-contract)

示例文件为 [`assets.example.json`](./assets.example.json)，包含 1 个 source、3 张表和
12 个字段：

- `customer_info`：客户基础信息主题表；
- `account_info`：账户基础信息主题表；
- `customer_asset_summary`：客户资产汇总主题表。

资产自然键使用 `source identity + assetType + externalId`。请为自己的资产提供稳定的
`externalId`；同一 source 下重复导入相同内容会得到 `unchanged`，内容变化会得到
`update`，首次导入会得到 `create`。

Contract 的顶层数据形状是：

```json
{
  "contractVersion": "1.0",
  "source": {"type": "...", "name": "..."},
  "collector": {"name": "...", "version": "..."},
  "assets": [
    {
      "externalId": "...",
      "qualifiedName": "...",
      "assetType": "table",
      "schema": "...",
      "name": "...",
      "description": "...",
      "fields": [
        {
          "name": "...",
          "dataType": "...",
          "nullable": true,
          "primaryKey": false,
          "ordinalPosition": 1,
          "description": "..."
        }
      ]
    }
  ]
}
```

`collector` 是现有 Contract 中“产生这份 payload 的程序”字段，不代表 DAP 提供
Collector framework。字段语义、可选字段、大小限制和错误模型以 canonical 文档为准；
Demo 的本地检查只是尽早发现明显输入错误，DAP API 仍是最终校验方。

## 2. 准备输入

从仓库根目录在同一 shell 中运行。默认使用仓库样例。若已按 [Agent 模板](AGENT-INGESTION.md#从模型结果到导入) 完成 strict 转换，下面的变量会保留已校验的输出文件路径。也可以直接指定自己的 canonical 文件。

```bash
KIT=examples/metadata_ingestion
ASSETS_FILE="${ASSETS_FILE:-$KIT/assets.example.json}"
LINEAGE_FILE="${LINEAGE_FILE:-$KIT/sample-lineage.json}"
```

## 3. 离线 preview

```bash
python3 "$KIT/ingest_assets.py" --file "$ASSETS_FILE" preview
```

`preview` 只读取资产 JSON、做基本 Contract 检查并打印脱敏结果。无须 DAP 地址或凭据。完整 Draft 2020-12 校验需要安装 [Kit 校验依赖](AGENT-INGESTION.md)，血缘还会检查端点是否在本次快照中。

```bash
python3 "$KIT/agent_payload.py" assets "$ASSETS_FILE"
python3 "$KIT/agent_payload.py" lineage "$LINEAGE_FILE"
```

## 4. 服务端预演、正式导入与重放

以下示例用于独立的本地 Community Demo。需要具有 `metadata:write` 的会话，Demo 的本地账号是 `admin / 123456`。其他部署请通过环境变量提供目标和凭据，下面的 `DAP_URL` 取 DAP 根地址。资产 CLI 的 `sync` 必须显式传 `--dap-url`，可以传根地址或完整资产接入 URL。它优先读取 `DAP_SESSION`（或 `DAP_SESSION_COOKIE`），也可用 `DAP_USERNAME`、`DAP_PASSWORD` 登录。

```bash
export DAP_URL="${DAP_URL:-http://127.0.0.1:15099}"
export DAP_USERNAME="${DAP_USERNAME:-admin}"
export DAP_PASSWORD="${DAP_PASSWORD:-123456}"
COOKIE_JAR=$(mktemp)
trap 'rm -f "$COOKIE_JAR"' EXIT
python3 -c 'import json, os; print(json.dumps({"username": os.environ["DAP_USERNAME"], "password": os.environ["DAP_PASSWORD"]}))' |
  curl --fail-with-body -sS -c "$COOKIE_JAR" -H 'Content-Type: application/json' \
    --data-binary @- "$DAP_URL/api/auth/login"
```

先对两个文件分别预演。成功时为 HTTP 200，预期动作见 `summary` 和 `items`。若返回 422 或 conflict，请核对具体项、修改输入并重新预演。预演不写业务数据或接入批次审计。

```bash
curl --fail-with-body -sS -b "$COOKIE_JAR" -H 'Content-Type: application/json' \
  --data-binary "@$ASSETS_FILE" "$DAP_URL/api/metadata/assets/ingestions?dryRun=true"
curl --fail-with-body -sS -b "$COOKIE_JAR" -H 'Content-Type: application/json' \
  --data-binary "@$LINEAGE_FILE" "$DAP_URL/api/metadata/lineage/ingestions?dryRun=true"
```

确认预演差异并授权后，使用相同文件正式提交。血缘 `replace` 的范围是该 source 的完整活动快照。保存响应中的 `ingestionId`、`snapshotId`（血缘）及汇总。

```bash
python3 "$KIT/ingest_assets.py" --file "$ASSETS_FILE" --dap-url "$DAP_URL" sync
curl --fail-with-body -sS -b "$COOKIE_JAR" -H 'Content-Type: application/json' \
  --data-binary "@$LINEAGE_FILE" "$DAP_URL/api/metadata/lineage/ingestions"
```

在同一 Demo 原样重放，资产首次新增的条目应全部变为 `unchanged`；同一血缘快照应返回 `already_applied`，且 `unchanged=1`。这里用 curl 展示与资产 CLI 等价的 HTTP 请求。

```bash
curl --fail-with-body -sS -b "$COOKIE_JAR" -H 'Content-Type: application/json' \
  --data-binary "@$ASSETS_FILE" "$DAP_URL/api/metadata/assets/ingestions"
curl --fail-with-body -sS -b "$COOKIE_JAR" -H 'Content-Type: application/json' \
  --data-binary "@$LINEAGE_FILE" "$DAP_URL/api/metadata/lineage/ingestions"
```

## 5. 成功后查看与排错

1. 打开本地演示前端 `http://127.0.0.1:5173/data-warehouse`（自定义端口或部署请使用实际前端地址）。后端默认端口为 `15099`，可按当前目录访问策略请求 `GET http://127.0.0.1:15099/api/assets/tables` 核对 JSON。回到前端，按当前输入的表名搜索，例如仓库资产样例中的 `customer_info` 或 strict 样例中的 `orders`；
2. API 响应中的 `summary` 会区分 `create`、`update`、`unchanged`、`conflict`、
   `invalid` 和 `deleteCandidate`；
3. 正式 ingestion 返回 `ingestionId`，可用有权限的请求查询：

   ```text
   GET /api/metadata/ingestions/{ingestionId}
   ```

常见问题：

| 现象 | 含义 |
| --- | --- |
| `JSON 解析失败` | 输入文件不是合法 JSON；修复文件后重新 preview |
| `Contract 校验失败` | 缺少当前 Contract 所需的字段或字段类型不对；以服务端 `422` 为准 |
| `401` / `403` | 未登录、session 失效或没有 `metadata:write` 权限 |
| `413` | 超过当前 API 的 body / bulk 限制 |
| `409` | 当前语义冲突（例如重复的自然键或其他 Contract 冲突） |
| `5xx` 或“不可达” | DAP 服务、网络或部署依赖异常；脚本不会重试或改写输入 |

同一请求中出现重复 natural key 会被 DAP 拒绝；正式写入由 DAP 在一个事务中处理。重复
提交同一份已成功 payload 不会重复创建资产。

## 6. 接入自己的程序

你的程序只需要完成：

1. 自行采集、筛选、识别并整理资产；
2. 按 [Metadata Ingestion Contract](../../docs/metadata-ingestion.md) 生成 JSON；
3. 为 source 和资产使用稳定 identity；
4. 使用现有登录/session 认证；
5. POST 到 `/api/metadata/assets/ingestions`；
6. 根据 `summary`、`items` 和 `errors` 记录结果。

DAP 不要求你的程序使用 Python，也不要求它依赖本仓库。lakehouse-toolkit、内部治理
平台、ETL/调度平台或人工整理脚本都可以成为外部生产者；DAP API 保持通用，不与其中
任何一个系统绑定。

## 7. 明确不做

本 Demo 和 DAP Metadata API 不提供：

- PostgreSQL / MySQL / Hive / Doris / Oracle / DWS 数据库连接或扫描；
- 自动发现 schema、table、column；
- `pg_catalog`、`information_schema`、JDBC、`psycopg` 或 `pymysql` 采集；
- SQL parser、DAG parser、lineage parser 或血缘计算；
- scheduler、Airflow、Celery、Kafka；
- profiling、数据质量扫描、数据生产或离线计算；
- Collector / Connector Plugin Framework；
- 对 lakehouse-toolkit 的 import、submodule 或跨仓库运行依赖。

仓库中早期的 PostgreSQL reference script 仍是历史兼容参考，不是 DAP Core 的自动扫描
能力；本 Demo 不调用它，后续集成应直接提交已经整理好的通用 Contract payload。
