# 后端说明

> 说明：本文件保留为后端补充说明。项目主文档请优先查看根目录 `README.md`，开发与部署请优先查看根目录 `DEVELOPMENT.md`、`DEPLOYMENT.md`。

后端唯一通过 `uvicorn backend.asgi:app` 运行 FastAPI Native；所有仓库模块 route 与 infrastructure routes 由 FastAPI 处理，外部 database/credential/storage readiness 通过 Service error contract 表达。Flask compatibility runtime 与 `backend/run.py` 已退休，当前没有 Flask/WSGI fallback。认证与数据统一使用 database profile，演示用的 mock 数据位于前端（`VITE_API_MODE=mock`）。外部元数据通过 [Metadata Ingestion Contract](../docs/metadata-ingestion.md) 的 `/api/metadata` 接入，Collector 不直接依赖 DAP 内部 schema。

普通 SQLite Remote 部署的后端环境只需填写 `APP_SECRET_KEY`、`ASSET_DB_PROFILE=primary`。前端 `npm run build` 缺省使用 Remote。部署前还需配置数据库 YAML、初始化 schema、创建管理员并启用 HTTPS。[部署步骤](../DEPLOYMENT.md) · [配置台账及场景矩阵](../docs/configuration-inventory.md)

## 安装

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Optional RAG recommendation HTTP adapter

RAG recommendations are disabled by default. DAP is only an authenticated HTTP client; it does not import `dap-rag-lab`, install/load BGE or PyTorch, read LanceDB, download a model, or execute a RAG CLI. The optional backend configuration uses the existing protected system-parameter routes and remains hidden from public parameter APIs.

Configure the service URL in the admin panel. Supply `RAG_SEARCH_SERVICE_TOKEN` to the DAP backend through deployment Secret storage; the token is not persisted in the parameter table and is never returned to the browser. Same-host deployments may use a loopback HTTP URL; cross-host deployments must use HTTPS. Diagnostics call `/healthz` and `/readyz` only from the protected admin configuration page or its explicit check action. DAP sends only `query` and `topK` to HTTP Search Service v1; retrieval mode is controlled by the RAG service's `DAP_RAG_SEARCH_MODE`. The legacy DAP `strategy` configuration remains for compatibility and is not sent or applied per request. Responses include structured retrieval metadata and evidence, but every stable ID is revalidated against DAP's current public-catalog projection before display; remote names, descriptions, scores, and evidence are not authoritative.

Anonymous access continues to follow `PUBLIC_CATALOG_PROFILE`: `internal` and `strict` use their existing public projections, while `disabled` continues to block anonymous directory routes. DAP adds no guest shared-catalog approval, login requirement, user-level ACL, or management permission. Any existing global index-approval guard belongs to the RAG service's own deployment configuration, not per-visitor DAP access. Remote timeout, authentication failure, service unavailability, index-not-ready, model mismatch, or catalog mismatch suppresses recommendations and never blocks deterministic keyword search. This configuration uses the existing parameter dictionary; it adds no database table. Do not enable RAG in the internal deployment until migrations `0012`–`0014` (including the RAG config seed) are applied and verified. No internal database operation or real in-network HTTP/BGE readiness test is performed by this code change.

### AI Ask execution limits and JDBC isolation

The native AI endpoints use a process-local active-request limit plus a bounded FIFO admission queue. Requests rejected because the active limit and queue are full (or the queue wait expires) return the existing `generation_unavailable`/`llm_busy` response; they do not submit hidden work to an unbounded executor queue. Defaults are `AI_ASK_MAX_CONCURRENCY=2`, `AI_ASK_MAX_QUEUE=4`, and `AI_ASK_QUEUE_WAIT_MS=5000`; explicit deployment values remain effective. Each ASGI worker process owns an independent limit; size these values with the configured Uvicorn/Gunicorn worker count in mind.

Production AI asks execute in a separate, recyclable OS process. The LLM Provider defaults are `AI_LLM_MAX_TOKENS=3072` and `AI_LLM_TIMEOUT_MS=30000` per HTTP call; configured environment values override these defaults. The multi-stage execution deadline is 105 seconds and `AI_ASK_WORKER_TIMEOUT_SECONDS` defaults to 115 seconds, so bounded planning + answer calls fit below the worker hard stop. The AI browser request timeout is at least 125 seconds to include the default 5-second admission wait and bounded worker cleanup. The child process receives tighter `ASSET_DB_CONNECT_TIMEOUT_SECONDS`, `ASSET_DB_SOCKET_TIMEOUT_SECONDS`, and `ASSET_DB_STATEMENT_TIMEOUT_MS` values from `AI_ASK_DB_TIMEOUT_SECONDS` (default 10 seconds). GaussDB JDBC URLs apply finite `loginTimeout`, `connectTimeout`, and `socketTimeout`; a JDBC connection also sets the server-side `statement_timeout`. If cancellation or a driver/result-read timeout is ignored, the parent terminates and reaps the worker process; it does not claim a Python thread timeout stopped JDBC. Ordinary FastAPI requests remain in the parent process.

Client disconnects do not leak that capacity. `StreamingResponse` finalizers run inside an already-cancelled AnyIO scope, where every `await` re-raises `CancelledError`, so teardown is performed by a bounded cleanup task that terminates/reaps the child and releases the admission lease exactly once; it never awaits inside the cancelled request scope and every wait is bounded. A child that exits normally after queueing its `result`/`__end__` records still returns the real answer instead of `llm_unavailable`: process exit is only treated as a failure after the remaining queue records are drained.

RAG candidates are rebuilt from current DAP active asset rows and only the referenced active field IDs, in a bounded batch (at most 20 remote candidates); neither the RAG index nor historical snapshot metadata is authoritative. The current public-catalog projection and visibility profile are still applied. See [AI Ask GaussDB/JDBC isolated validation checklist](AI_ASK_GAUSSDB_VALIDATION.md) for the independent in-network checks required before deployment sign-off.

## GaussDB/DWS JDBC compatibility by Java version

本节是 GaussDB/DWS JDBC 依赖与 JVM 版本的 canonical 安装契约。先确认运行后端的 Java 版本，再选择对应 requirements；不要按 GaussDB/DWS 数据库版本推断 Java 版本。

| JVM runtime | 安装入口 | JayDeBeApi | JPype1 |
| --- | --- | --- | --- |
| Java 8（legacy） | `backend/requirements-gaussdb-java8.txt` | `1.2.3` | `1.5.2` |
| Java 11+（当前依赖的受支持基线） | `backend/requirements-gaussdb.txt` | `1.2.3` | `1.7.1` |

从仓库根目录执行，并使用部署时运行后端的同一个 Python 环境：

```powershell
# Java 8 legacy JVM
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements-gaussdb-java8.txt

# Java 11+
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements-gaussdb.txt
```

以上两条是**二选一**，不要同时安装。Java 8 环境不要使用默认的 `requirements-gaussdb.txt`；Java 11+ 环境继续使用默认入口，不需要降级到 JPype1 1.5.2。

### 兼容策略依据与边界

- JPype 1.5.2 的[上游安装文档](https://github.com/jpype-project/jpype/blob/v1.5.2/doc/install.rst)写明该版本测试过 Java 1.8–13。
- JPype 1.6.0 的[发布说明](https://github.com/jpype-project/jpype/releases/tag/v1.6.0)与 1.7.1 的[发布说明](https://github.com/jpype-project/jpype/releases/tag/v1.7.1)都没有声明最低 JVM 版本；但 v1.6.0 [安装文档](https://github.com/jpype-project/jpype/blob/v1.6.0/doc/install.rst)和 v1.7.1 [安装文档](https://github.com/jpype-project/jpype/blob/v1.7.1/doc/install.rst)仍保留“测试 Java 1.8–13”的文字。JPype 的 [Java 8 兼容讨论](https://github.com/jpype-project/jpype/issues/1312#issuecomment-3113987535)则建议 Java 8 用户 pin 到 1.5.2，后续说明把 Java 11+ 作为持续兼容基线，并指出 Java 9/10 虽可构建但不在构建云验证范围（[上游说明](https://github.com/jpype-project/jpype/issues/1312#issuecomment-3114333732)）。因此上游文档与维护者讨论并不完全一致。
- 为避免把“可构建”误当作持续支持，本项目对 JPype1 1.7.1 采用保守的 Java 11+ 部署基线，并为 Java 8 保留 JPype1 1.5.2 legacy profile。该矩阵是本项目的安装策略，不表示已在本机验证 Java 8/JVM 启动或 GaussDB 连接。
- 这是 **JVM ↔ JPype** 兼容性问题，不是 GaussDB SQL 方言或数据库 schema 问题。JVM/JPype、JayDeBeApi Python DB-API bridge、部署方提供的 vendor JDBC JAR、GaussDB/DWS 数据库版本是不同层次；Java 版本与数据库版本不能相互推断。
- 不使用 Python environment marker 自动选择 JPype：pip marker 不能可靠判定机器上的 JVM 版本。选择 requirements 后，仍需单独验证实际 JVM、vendor JDBC driver 和目标数据库。

### 部署前自检

Windows PowerShell（从仓库根目录执行；确保虚拟环境与服务使用同一解释器）：

```powershell
java -version
.\backend\.venv\Scripts\python.exe -m pip show JayDeBeApi
.\backend\.venv\Scripts\python.exe -m pip show JPype1
```

Linux：

```bash
java -version
backend/.venv/bin/python -m pip show JayDeBeApi
backend/.venv/bin/python -m pip show JPype1
```

`pip show` 的 `Version` 字段用于核对已安装发行包；不要依赖 `jaydebeapi.__version__`。这些命令只检查 Java 命令和 Python 包信息，不等于 JVM startup、JDBC driver loading 或真实 GaussDB/DWS 连接验证。

### Python temporal bind 语义（GaussDB/JDBC）

JayDeBeApi 将绑定值原样交给 vendor JDBC driver；GaussDB driver 没有 `setObject(int, datetime)` overload，因此 raw JDBC cursor 的 temporal 参数必须先转换为 JDBC 对象：

| Python 值 | JDBC 对象 | 转换规则 |
| --- | --- | --- |
| aware `datetime` | `java.sql.Timestamp` | 先转 UTC，再移除 tzinfo，保留 microseconds |
| naive `datetime` | `java.sql.Timestamp` | 保持 wall-clock，不附加任何时区 |
| `date` | `java.sql.Date` | 保持日期 |
| `time` | `java.sql.Time` | 秒级精度；aware 值先转 UTC |

DAP DWS physical schema 使用 `TIMESTAMP WITHOUT TIME ZONE`，aware 值明确按 **UTC wall-clock** 写入，不依赖 JVM / 操作系统本地时区。非 temporal 参数（`None`、`str`、`int`、`float`、`bool` 等）原样透传；SQLite / PostgreSQL / MySQL provider 不经过该转换。

## 启动

从仓库根目录以前台方式启动默认 runtime：

```bash
python -m uvicorn backend.asgi:app --host 127.0.0.1 --port 15099
```

生产与本地联调均使用同一条 FastAPI/Uvicorn entrypoint；不再提供 Flask compatibility mode 或 direct Flask runtime。应用配置只读取 `APP_*` 名称；旧 `FLASK_*` 名称已移除。

后台启动并写日志：

```powershell
cd backend
powershell -ExecutionPolicy Bypass -File .\scripts\dev-backend.ps1
```

日志输出位置：

- 标准输出：`logs/backend/backend.out.log`
- 标准错误：`logs/backend/backend.err.log`
- 应用日志：`logs/backend/app.log`

## 环境变量

进程已注入的环境变量优先；未在进程环境中设置的变量按以下顺序读取环境文件，后者覆盖前者：

1. 根目录 `.env`
2. 根目录 `.env.local`
3. `backend/.env`
4. `backend/.env.local`

数据库配置查找顺序：

1. `ASSET_DB_CONFIG_PATH`
2. `backend/configs/database.yaml`

关键变量：

| 变量 | 说明 | 常见值 |
| --- | --- | --- |
| `ASSET_DB_PROFILE` | 应用与登录鉴权统一使用的数据库 profile | `primary` |
| `ASSET_DB_CONFIG_PATH` | 数据库配置文件路径 | `backend/configs/database.yaml` |
| `ASSET_DB_PASSWORD` | 数据库密码覆盖（推荐通过 Secret 注入，避免明文写进 YAML） | `<deployment-db-password>` |
| `ASSET_DB_JAR_PATH` | GaussDB JDBC jar 的环境特定绝对路径（驱动需自行从官方渠道获取；优先于 profile 的 `jar_path`） | `<absolute path to vendor JDBC jar>` |
| `APP_DEBUG` | Native FastAPI 的 debug 配置（默认关闭；仅 `1`/`true`/`yes`/`on` 为真） | `false` |
| `APP_SECRET_KEY` | 必填的 application-owned signed-session 密钥（缺失或空白即启动失败） | `<generate-a-strong-random-value>` |
| `RAG_SEARCH_SERVICE_TOKEN` | 可选的后端到 RAG Search Service Bearer Token；通过部署 Secret 注入，不写入参数表或浏览器 | `<deployment-secret>` |
| `APP_ENV` | Cookie/security contract 的运行环境（默认安全生产行为；开发必须显式设置） | `production`、`development` |
| `APP_CORS_ORIGINS` | Native FastAPI 使用的精确跨域来源 allowlist，逗号分隔 | `https://portal.example.com` |

Session Cookie 始终使用 `HttpOnly=True` 和 `SameSite=Lax`。默认/生产环境使用 `Secure=True`；只有显式 `APP_ENV=development` 才为本地 HTTP 联调关闭 Secure。新登录写入 application-owned HMAC-SHA256 cookie；旧 cookie 在有限窗口内只读并成功请求后迁移。Nginx 或 Vite 的 `/api` 同源代理不需要 CORS；跨域部署才设置 `APP_CORS_ORIGINS`，不设置就不返回 CORS 允许头，禁止使用 `*`。不要将真实 `APP_SECRET_KEY` 写入仓库、日志或命令历史；可在受控终端本地执行 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 生成后交由 secret store 保存。

### 业务 API authentication boundary

Community Edition 采用 `Public Catalog + Authenticated Management`：资产、字段/DDL、指标、搜索、映射、血缘、菜单、报表、API 资产、码值表、上/下游目录和门户统计等普通业务 GET 支持匿名读取。公开响应在 FastAPI adapter 边界按 [public catalog contract](../docs/rbac/authenticated-read-model.md) 执行必要脱敏；这不是“全部 GET 无脑公开”。

写操作、管理 API 和敏感读取继续使用 `require_permission(...)`：匿名请求返回 `401`，已有身份但缺少授权返回 `403`。系统用户/角色/参数、操作日志、Metadata ingestion、上/下游 `admin-detail` 和连接/凭据字段继续受保护。

`/api/auth/me` 未登录仍返回 `401`，前端将其视为 anonymous 并继续加载公开菜单、统计、搜索和业务模块。详见 [Public Catalog + Authenticated Management](../docs/rbac/authenticated-read-model.md)。

内网数据库链路较慢时，可在 `backend/configs/database.yaml` 的 `defaults` 或对应 profile 中调整 `connect_timeout`（默认 `30` 秒）与 `statement_timeout_ms`（默认 `120000` 毫秒）。

## 数据库配置示例

参考 [configs/database.example.yaml](./configs/database.example.yaml)。

PostgreSQL 示例：

```yaml
defaults:
  connect_timeout: 30
  statement_timeout_ms: 120000

profiles:
  primary:
    type: postgres
    host: 127.0.0.1
    port: 5432
    database: asset_portal
    schema: dap
    user: change_me
    password: change_me
```

MySQL 8.0 示例（PyMySQL 为可选依赖，使用 `pip install -r backend/requirements-mysql.txt` 安装）：

```yaml
profiles:
  mysql_primary:
    type: mysql
    host: 127.0.0.1
    port: 3306
    database: asset_portal
    user: change_me
    password: change_me
    charset: utf8mb4
    collation: utf8mb4_unicode_ci
```

GaussDB 示例（JDBC 驱动不随仓库分发，需自行获取并指定路径，见 `resources/jars/README.md`）：

```yaml
profiles:
  gauss_primary:
    type: gaussdb
    driver: com.huawei.gauss200.jdbc.Driver
    # Relative to backend/; ASSET_DB_JAR_PATH can provide an environment-specific absolute path.
    jar_path: resources/jars/gaussdb200.jar
    jdbc_url: jdbc:gaussdb://127.0.0.1:25308/asset_portal?currentSchema=dap
    schema: dap
    user: change_me
    password: change_me
    socket_timeout: 120
```

完整版正式部署支持 `postgres`、`mysql` 与 `gaussdb`；Community/local 隔离 profile 还可使用 `sqlite`（定位决策见 [工程历史归档 · SQLite Decision](../docs/archive/engineering-history/SQLITE_DECISION.md)）。各数据库的验证等级见 [数据库支持矩阵](../docs/database-support.md)。Cloudflare D1 不受支持。非法 `type`、缺失连接信息或未安装可选驱动会 fail fast，不会静默回退到其他数据库。

## 初始化数据库

**Community 的唯一官方初始化路径 = 完整 baseline + Alembic + demo seed**（部署契约由
`backend/schema` 四方言 versioned baseline 与 `backend/alembic` immutable forward revisions 共同组成；runtime `tables.py` 不是完整 physical schema，详见 [ADR-002](../docs/adr/002-schema-canonical-source.md)）：

```bash
python backend/scripts/schema_migrate.py apply --profile community_sqlite --config backend/configs/database.community.yaml
python demo/seed_sqlite.py --database <绝对路径>/community.db
```

MySQL 8.0 使用独立可选驱动和 profile：

```bash
pip install -r backend/requirements-mysql.txt
python backend/scripts/schema_migrate.py apply --profile community_mysql --config backend/configs/database.community.yaml
```

`community_mysql` 必须指向隔离的 MySQL 8.0 数据库；密码通过安全配置或环境变量注入，
不得写入仓库。

Full/module-specific/external-dependency 部署可手动逐个执行模块 DDL，没有一键脚本，后端启动也不会自动初始化：
按数据库类型选 `docs/pg/*-app-pg-ddl.sql`（PostgreSQL）或 `docs/dws/*-app-dws-ddl.sql`（DWS / GaussDB），
用对应客户端（`psql -f` / `gsql -f`）逐个执行。它们是补充 DDL，不是 Community/local 的默认入口；后者必须走 `backend/schema` + `schema_migrate.py` + seed。具体边界见
[根目录部署说明](../DEPLOYMENT.md#5-database-migration)。

> 🚫 仓库不再包含整库快照（`app-*-init-data.sql` 与 `docs/*/sample/*.sql` 已从公开树移除）；
> 需要 SQL 形式演示数据时用 `python demo/generate_demo_sql.py` 从安全演示源生成。
> 初始化真实环境的管理员使用 CLI：`python backend/scripts/create_admin.py --help`。不要在文档、命令行历史或仓库中写入真实密码。

## PostgreSQL migration 验证 checklist

本 checklist 针对 Community 的 `backend/scripts/schema_migrate.py`、Alembic baseline 和 `demo/seed_postgres.py`。CLI 的 `apply` 已包含 baseline 初始化以及 Alembic `head` upgrade；仓库没有另一个独立的 `upgrade` 子命令。所有验证都必须使用一次性、可丢弃的 PostgreSQL 数据库或专用测试库，不要使用生产库。

以下命令中的 `DAP38_PG_CONFIG`、`DAP38_PG_PROFILE`、`DAP38_PG_DSN` 和 `DAP38_PG_SCHEMA` 只代表本地未跟踪配置 / secret-store 变量；不能把真实密码、Token 或完整连接串写入仓库、Issue、PR 或日志。`DAP38_PG_SCHEMA` 是非敏感标识符，必须手工设为按现有 Profile/config/env 优先级解析后的最终 `schema`（PostgreSQL 未引用标识符按规则折为小写）。seed 不从 DSN、search_path 或数据库权限推断目标，也不验证下游 psql 连接；执行者须确认 DSN 属于同一隔离 Profile。

### 1. 准备隔离环境

- 创建带备份/恢复方案的隔离 PostgreSQL 数据库，例如 `dap_38_postgresql` 对应的专用测试对象；不要复用归属不明的共享库。
- 准备一个不在 Git 中的 profile YAML，`type` 必须是 `postgres`，并指向该隔离数据库；将 profile 名称放入 `DAP38_PG_PROFILE`，文件路径放入 `DAP38_PG_CONFIG`。
- 为执行 `psql` 的终端准备同一个测试库的 `DAP38_PG_DSN`，密码通过 `.pgpass` 或 secret store 提供，避免出现在命令历史中。
- 启动应用前将 `ASSET_DB_CONFIG_PATH` 指向 `$DAP38_PG_CONFIG`、`ASSET_DB_PROFILE` 指向同一个 `DAP38_PG_PROFILE`，并设置非空的本地 `APP_SECRET_KEY`。环境变量和安全边界详见 [首次贡献指南](../docs/first-contribution.md) 与 [开发指南](../DEVELOPMENT.md)。

### 2. 离线 baseline 检查

从仓库根目录执行；这两条命令只读取 `backend/schema/`，不连接数据库：

```bash
python backend/scripts/schema_migrate.py verify --offline --dialect postgresql
python backend/scripts/schema_migrate.py plan --offline --dialect postgresql
```

预期：`verify` 输出 `verify=ok`，`plan` 输出 `0001_baseline` 和 `postgresql.sql`。如果这一步失败，先修复 baseline 或 schema contract，不要继续连接测试库。

### 3. Fresh DB：apply → verify → seed → repeat apply

确认隔离数据库为空后执行：

```bash
python backend/scripts/schema_migrate.py apply \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"

python backend/scripts/schema_migrate.py status \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"

python backend/scripts/schema_migrate.py verify \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"
```

- 首次 `apply` 应报告 `applied=0001_baseline`，并把 Alembic ledger 推进到当前 head。
- `status` 应显示已管理的 revision；`verify` 应成功完成 schema reflection/contract 对照。
- `schema_migrate.py` 不负责写入演示数据。按当前 seed 脚本生成 SQL，并通过隔离库的 `psql` 执行：

```bash
python demo/seed_postgres.py --dialect postgres --schema "$DAP38_PG_SCHEMA" \
  | psql --dbname "$DAP38_PG_DSN" --set=ON_ERROR_STOP=1
```

- 记录 seed 前后的代表性表/行数，并确认只创建 Community 数据；该 seed 使用 `ON CONFLICT DO NOTHING`，可在同一隔离库重复执行一次验证幂等性。
- 再次运行完全相同的 `apply` 命令，输出必须包含 `applied=-`，证明重复 apply 是 no-op；不要用 `downgrade` 代替该验证。

### 4. Existing DB：baseline verify → safe stamp → apply

仅对**预期 schema 已存在但没有 Alembic ledger**的数据库使用以下流程：

```bash
python backend/scripts/schema_migrate.py status \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"

python backend/scripts/schema_migrate.py baseline \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG" \
  --dry-run
```

`baseline --dry-run` 会先反射并对照 PostgreSQL baseline，预期输出 `baseline=0001_baseline dry_run=true`。只有 dry-run 成功、已完成备份且确认对象属于本次测试时，才执行实际 stamp：

```bash
python backend/scripts/schema_migrate.py baseline \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"

python backend/scripts/schema_migrate.py apply \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"

python backend/scripts/schema_migrate.py status \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"

python backend/scripts/schema_migrate.py verify \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"
```

实际 `baseline` 会写入 `alembic_version`，因此不应对已经在当前 head 上的数据库重复执行；先看 `status`，已管理数据库直接 `verify`，不要把 ledger 重置回 `0001_baseline`。

### 5. Drift rejection

在隔离数据库中使用测试库的 `psql` 人为增加一个仅用于验证的 schema 差异：

```bash
psql --dbname "$DAP38_PG_DSN" --set=ON_ERROR_STOP=1 \
  --command "ALTER TABLE ${DAP38_PG_SCHEMA}.p_asset_table ADD COLUMN dap38_drift_marker TEXT;"

python backend/scripts/schema_migrate.py verify \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"
```

第二条命令必须以非零状态失败，并输出可定位的 schema mismatch；不要因为失败而执行 stamp 或 apply。验证后只清理本次创建的测试列，再重复 `verify` 确认恢复：

```bash
psql --dbname "$DAP38_PG_DSN" --set=ON_ERROR_STOP=1 \
  --command "ALTER TABLE ${DAP38_PG_SCHEMA}.p_asset_table DROP COLUMN dap38_drift_marker;"

python backend/scripts/schema_migrate.py verify \
  --profile "$DAP38_PG_PROFILE" \
  --config "$DAP38_PG_CONFIG"
```

### 6. 应用与 CI 验证

在新终端使用同一个隔离 profile 启动后端并保持进程运行（端口约定见 [开发指南](../DEVELOPMENT.md)），再验证健康检查和一个只读资产请求：

```bash
python -m uvicorn backend.asgi:app --host 127.0.0.1 --port 15099
curl --fail http://127.0.0.1:15099/healthz
curl --fail --get http://127.0.0.1:15099/api/assets/tables \
  --data-urlencode "keyword=DWM_MEMBER_ACTIVITY_STAT_1D"
```

提交 PR 前检查：

- 本地至少执行 `python backend/scripts/schema_migrate.py verify --offline --dialect postgresql` 和 `python -m unittest discover -s backend/tests`。
- GitHub Actions 的 `PostgreSQL Integration` 必须完成 fresh migration、seed、schema contract、代表性集成测试和 repeat apply no-op。
- 同时确认 `Backend / Python 3.11`、`Backend / Python 3.13`、`Community Migration (SQLite)` 与 `Repository Guard` 为绿色；这些 CI 结果不能用未执行的本地 PostgreSQL 验证替代。

### 7. 安全边界与回滚

- 不连接生产库，不把测试配置、密码、Token、cookie 或 DSN 提交到 Git。
- 不执行生产 `DROP`、实例级 reset 或 destructive downgrade；迁移回滚以隔离库备份恢复或直接销毁本次创建的测试库为准。
- Drift 验证、seed 验证和测试日志完成后，清理本次创建的列、对象和临时文件；保留脱敏的命令输出即可。
- 发现 profile、schema 归属或备份状态不明确时停止，不要猜测或扩大操作范围。
