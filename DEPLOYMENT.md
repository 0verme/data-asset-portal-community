# 部署说明 · Deployment

本说明面向 Linux 内网单机部署，覆盖前端构建、Python 环境、数据库迁移、管理员初始化、FastAPI/Uvicorn、systemd、Nginx、HTTP Demo、HTTPS Production 和部署验收。

| 目标 | 建议入口 |
| --- | --- |
| 想先体验 | 运行 [`./scripts/demo.sh`](./scripts/demo.sh)，参见 [Community Demo 指南](docs/community-demo.md)。 |
| 内网单机生产部署 | 从[第 1 节](#1-部署架构)起顺序阅读。 |
| 升级 | 查看[第 12 节：升级](#12-升级)。 |
| 部署后验证 | 查看[第 10 节：Verification](#10-verification)。 |
| 遇到问题 | 查看[第 13 节：Troubleshooting](#13-troubleshooting)。 |

本地开发请参见 [DEVELOPMENT.md](./DEVELOPMENT.md)。

> 文中的 `/opt/data-asset-portal`、`dataasset`、`data-asset.example` 和证书路径均为示例，请按实际服务器替换。不要把真实密码、`APP_SECRET_KEY`、证书或 TLS private key 提交到仓库。

## 1. 部署架构

推荐的正式拓扑如下：

```text
浏览器
  │ HTTP Demo: :80 / HTTPS Production: :443
  ▼
Nginx ──────────────── frontend/dist（静态文件）
  │ /api/ ──────────── 127.0.0.1:15099
  ▼
FastAPI Native / Uvicorn（backend.asgi:app）
  │
  ▼
Database Provider → PostgreSQL / MySQL / GaussDB-DWS / SQLite
```

生产部署契约：

| 部件 | 生产部署契约 |
| --- | --- |
| 前端源码 / 构建器 | React + Vite；`npm ci` 安装官方 Viewer，`npm run build` 执行 Vite build |
| 前端产物 | `frontend/dist/`，入口文件为 `frontend/dist/index.html` |
| 后端 | FastAPI Native |
| ASGI entrypoint | `backend.asgi:app` |
| 进程运行时 | Uvicorn |
| 后端监听 | `127.0.0.1:15099`，只允许本机 Nginx 访问 |
| Nginx API 入口 | `/api/` → `http://127.0.0.1:15099/api/` |
| 版本核对 | 前端 `/build-info.json` 和后端 `/api/version` 的 `productVersion`、`buildSha` |
| 健康检查 | 后端本机 `http://127.0.0.1:15099/healthz` |

`backend/run.py`、Waitress、Flask/WSGI fallback 和旧 runtime switch 不是当前生产运行方式。不要为了部署重新引入它们。

示例 Nginx 与 systemd 文件：

- [`deploy/systemd/data-asset-portal.service.example`](./deploy/systemd/data-asset-portal.service.example)
- [`deploy/nginx/data-asset-portal.conf.example`](./deploy/nginx/data-asset-portal.conf.example)

## 2. Prerequisites

### 2.1 服务器组件

- Linux、systemd 和 Nginx。
- Python 3.11 或更高版本。
- PostgreSQL、MySQL 8.0、GaussDB/DWS 或受支持的 SQLite 数据库；正式内网部署通常使用 PostgreSQL、MySQL 或 GaussDB/DWS。
- Node.js **22.13+** 和 npm **10+**，仅在服务器构建前端时需要。版本要求来自 `frontend/package.json` 的 `engines.node`。
- 一个专用的服务账号，例如示例中的 `dataasset`；请按组织账号规范替换。

将防火墙或安全组配置为只暴露 Nginx 的 80/443（按部署模式选择）；后端固定监听 loopback，不要将 `15099` 作为外部入口暴露。

### 2.2 获取固定版本

正式部署建议从固定 release、tag 或 commit 获取源码，而不是依赖某次未记录的工作树状态：

```bash
git fetch --tags origin
git checkout <release-tag-or-commit>
```

`<release-tag-or-commit>` 是示例占位符。升级时也应记录实际版本，详见[升级](#12-升级)。

## 3. Runtime Configuration

### 3.1 准备本地配置文件

从仓库模板复制配置；两个目标文件都被 `.gitignore` 排除，不要提交：

```bash
cd /opt/data-asset-portal
cp backend/.env.example backend/.env.local
cp backend/configs/database.example.yaml backend/configs/database.yaml
```

普通联网源码构建运行 `npm ci && npm run build`，缺省产物使用 Remote。后端最小环境为：

```env
APP_SECRET_KEY=<strong-random-secret>
ASSET_DB_PROFILE=primary
```

如选 SQLite，将 YAML 中整个 `profiles.primary` 替换为下例，选择服务账号有写权限的持久目录。初始化数据库、创建管理员，然后通过 HTTPS 访问门户。默认 `APP_ENV=production` 使用 Secure 会话 Cookie，生产开启 debug 会拒绝启动。公网 Demo 应显式选择 `PUBLIC_CATALOG_PROFILE=strict` 或 `disabled`，并按公开数据范围审核匿名导出。仅在可信反向代理拓扑中显式启用 `ASSET_TRUST_PROXY_HEADERS`。

```yaml
profiles:
  primary:
    type: sqlite
    database: /var/lib/data-asset-portal/portal.sqlite
```

采用服务型数据库时，按对应 provider 的示例填写 `primary` profile 中的地址、库名、schema 与认证信息。`change_me` 等模板值不是生产凭据；真实值应由受控文件或 secret store 提供。GaussDB/DWS 还需要自行获取 JDBC 驱动（仓库不分发商业驱动）：profile 推荐使用相对于 `backend/` 的 `jar_path: resources/jars/gaussdb200.jar`；也可通过 `ASSET_DB_JAR_PATH` 提供环境特定绝对路径，该变量优先于 YAML 配置。

`APP_SECRET_KEY` 是必填的 signed-session 密钥。请使用密码管理器、部署平台 secret store 或受控终端生成并保存强随机值；不要把真实值写进 Git、日志或命令历史。若使用 secret store 将它注入进程环境，请从 `backend/.env.local` 删除对应的占位行，保持 Secret 的来源清晰；若使用受控 `.env.local` 保存，则将占位符替换为真实值并限制文件权限。

使用外置 `/srv/dap/configs/profiles.yaml` 时，相对 JAR 路径从 `/srv/dap/` 解析。通过环境文件或 systemd 指定同一 YAML 时，解析结果相同。

PostgreSQL 选用 `dsn` 时，非空部署 Secret `ASSET_DB_PASSWORD` 优先于 DSN 密码，YAML 分项密码仅用于分项连接。连接和语句超时按 Worker、profile、YAML defaults、驱动适配器默认值的顺序取值。DSN 中更短的正连接超时仍生效。应用用 profile schema 和有效语句超时设置 libpq 的 `options`，覆盖 DSN 中的 `options`。运维验证可查询 `SHOW search_path` 与 `SHOW statement_timeout`，请勿输出连接串或凭据。

### 3.2 配置加载与环境变量优先级

`backend/asgi.py`、`backend/scripts/schema_migrate.py` 和 `backend/scripts/create_admin.py` 在启动时采用 **进程环境变量优先、环境文件补充缺省值** 的策略。当进程环境未注入某变量时，按以下文件顺序加载，后加载文件覆盖先加载文件：

1. 仓库根目录 `.env`
2. 仓库根目录 `.env.local`
3. `backend/.env`
4. `backend/.env.local`

ASGI 在创建数据库、AI 准入控制器及业务服务之前完成加载。新生成的 AI Worker 继承有效环境。

systemd 示例因此**没有**另设 `EnvironmentFile`，避免 systemd 和应用各维护一套可能冲突的配置。请确保 `backend/.env.local` 对 service `User` 可读，并将其权限限制为只有部署账号/服务账号可读，例如：

```bash
# dataasset 是 systemd 示例中的 User；若改用其他账号，请替换它
sudo chown dataasset:dataasset backend/.env.local backend/configs/database.yaml
sudo chmod 600 backend/.env.local backend/configs/database.yaml
```

如果系统环境、Secret Store 或 systemd `Environment=` 已注入同名变量（如 `APP_SECRET_KEY`、`ASSET_DB_PASSWORD`），进程环境变量优先于上述 `.env*` 文件；仍建议从 `backend/.env.local` 中移除未使用的模板占位行以保持配置清晰。`PYTHONUNBUFFERED=1` 这类只由 unit 使用、且不在应用配置文件中的变量可以保留在 systemd 中。

应用所有业务模块、登录认证与权限校验统一使用 `ASSET_DB_PROFILE` 指定的数据库 profile；已废弃的 `ASSET_AUTH_DB_PROFILE` 不会选择独立认证数据库，请勿在部署环境中配置。

### 3.3 生产安全配置

- `APP_ENV` 未设置时也采用生产安全行为；正式环境保持 `production`。
- `APP_DEBUG=false`。生产环境开启 debug 会导致应用启动失败。
- Session Cookie 保持 `HttpOnly=True`、`SameSite=Lax`、`Secure=True`。
- 同源 Nginx 部署不需要 `APP_CORS_ORIGINS`。只有前后端确实跨来源时，才配置精确的来源 allowlist，不要使用 `*` 配合 Cookie。
- `ASSET_TRUST_PROXY_HEADERS=true` 只适用于后端保持 loopback、外部请求只能经过可信 Nginx 的拓扑；如果 `15099` 可被不可信客户端直接访问，应保持 `false`。
- 应用只读取 `APP_*` 安全配置名称；旧 `FLASK_*` 名称不会作为 runtime 配置读取。升级既有部署时迁移变量名称，并保留原 `APP_SECRET_KEY`，避免已有 signed session 无法迁移。
- `APP_MAX_CONTENT_LENGTH_MB` 默认限制为 128 MiB；metadata ingestion 另有默认 96 MiB 的 `METADATA_MAX_BODY_MB` 上限。若调整请求体上限，应同时检查 Nginx 的 `client_max_body_size`（示例配置为 128m）及任何外部网关。应用同时返回 `nosniff`、`SAMEORIGIN` 和严格来源策略等安全响应头。
- `APP_ENV=production` 或未设置时不会注册 `/docs`、`/redoc`、`/openapi.json`；只有显式 `development` 才启用它们。关闭 HTTP interactive docs 不是业务 API 的 authentication/authorization 替代。

### 3.4 匿名目录公开策略

通过 `PUBLIC_CATALOG_PROFILE` 控制匿名业务目录投影，通过 `PUBLIC_CATALOG_EXPORT_ENABLED` 独立控制匿名批量导出：

```env
PUBLIC_CATALOG_PROFILE=internal
PUBLIC_CATALOG_EXPORT_ENABLED=false
```

| Profile | 匿名访问策略 | 推荐场景 |
| --- | --- | --- |
| `internal`（默认） | 可浏览并搜索业务目录与安全连接定位元数据（host、port、database、schema、去除凭据的 JDBC endpoint），允许负责人、维护人和业务联系人姓名；仍隐藏账号、密码、token、secret、credential 等凭据 | 企业内网部署 |
| `strict` | 隐藏连接定位元数据以及负责人、维护人、联系人和审计人员身份；保留部门、团队、数据域等组织信息；隐藏字段同时不参与匿名搜索与 `matchedFields` | 公网 Demo 或较高安全场景 |
| `disabled` | 后端拒绝匿名业务目录 API 与匿名搜索，匿名菜单为空；登录和健康检查不受影响 | 完全禁止匿名目录访问 |

建议：内网使用 `PUBLIC_CATALOG_PROFILE=internal`，公网 Demo 使用 `strict`，完全关闭匿名目录使用 `disabled`。非法 profile 会阻止应用启动，不会默默回退到更宽松策略。

Public Catalog 的“可搜索字段”和“可展示字段”采用同一 profile 策略：`/api/search`、`/api/upstreams/systems?keyword=` 与 `matchedFields` 都先按 profile 过滤字段再执行匹配，避免“字段不可见但可被搜索命中”的搜索侧信道。JDBC/连接串会去除 `user`、`password`、`token`、`secret` 等凭据类 query 参数。

匿名批量导出默认关闭（`PUBLIC_CATALOG_EXPORT_ENABLED=false`）。开启后手工码值表与字段映射 CSV endpoint 均在后端执行该开关，并复用页面相同的 public projection；`disabled` profile 仍禁止匿名业务读取与导出。永久敏感字段（password、token、secret、credential、数据库账号、内部路径/诊断等）不会因 profile 或导出开关而公开。受保护的 `admin-detail`、写操作、系统管理和操作日志边界不随该配置放宽。

### 3.5 Optional RAG Search Service (DAP HTTP client)

RAG 相关资产推荐**默认关闭**。DAP 仅作为受认证的服务端 HTTP Client，不导入 `dap-rag-lab`，不安装/加载 BGE 或 PyTorch，不读取 LanceDB，也不启动 RAG CLI。DAP 不会自动部署或修改 RAG 服务。

匿名搜索继续受 `PUBLIC_CATALOG_PROFILE` 约束：`internal` 和 `strict` 按各自现有公共目录投影允许匿名查询；`disabled` 继续由现有公共目录路由拒绝匿名访问。本轮不新增游客共享目录审批、用户级 ACL，也不放宽系统管理、写操作或凭据管理边界。RAG 服务若有其既有的全局索引准入启动保护，仍由部署方按 RAG 服务契约配置；它不是每位访客的登录或审批前置。

显式启用前，在受保护的系统管理配置页设置服务 URL，并通过部署 Secret 向 DAP 后端注入 `RAG_SEARCH_SERVICE_TOKEN`。Token 不写入参数表、不传给浏览器，也不由配置/诊断接口返回。不要将真实值写入 Git、日志、命令历史或部署示例。没有后端 Secret 时，系统拒绝启用。

- 同机部署使用 loopback 地址，例如 `http://127.0.0.1:<port>`；RAG 服务仍须校验 Bearer Token。
- 跨机部署使用有效 TLS 的 `https://<RAG_SERVICE_HOST>`；禁止远端明文 HTTP、URL userinfo、query string 和 URL 内嵌凭据。
- HTTP Search Service v1 请求为 `POST /api/v1/search`，请求体仅包含 `query`、`topK`。检索策略由 RAG 服务端 `DAP_RAG_SEARCH_MODE` 决定；HTTP v1 不支持按请求切换策略。DAP 参数表中为兼容保留的 `strategy` 不会改变实际检索行为，管理界面已明确说明。
- 响应解析包括 `status`、`indexGeneration`、`retrieval`、`results`，以及每个结果的稳定 ID、检索渠道、评分和结构化 evidence。远端名称、描述、评分和 evidence 不作为 DAP 前端权威数据；DAP 依据 `assetId`/`fieldId` 回查当前资产，并按当前 profile 投影。目录读取失败、未知/失效 ID、父表不匹配均不展示推荐。
- 管理诊断仅由受保护配置页加载或管理员主动触发时访问 `/healthz` 和 `/readyz`；普通搜索不请求诊断。RAG 调用有界超时，超时、鉴权失败、索引未就绪或服务异常都只降级相关资产推荐，不阻塞普通关键词搜索。

DAP 侧的 RAG 配置使用既有参数字典存储，不新增数据库表。本次**不操作内网数据库**；当前内网部署仍须先完成并验证 migration `0012`–`0014`（包括 RAG 配置 seed）后，才能持久化/启用该功能。迁移未完成时保持 RAG 关闭，不要通过跳过迁移或改动内网数据库来绕过前置条件。自动化 HTTP Mock 测试不等于真实服务联调；真实内网 HTTP、BGE/索引 readiness 与部署验收需另行执行并如实记录。本次不修改或部署 `dap-rag-lab`。

### 3.6 Optional single-turn AI asset Q&A

AI asset Q&A is an opt-in metadata-only capability. It does not change the
ordinary search API, execute SQL, access business values, persist conversation
history, or load RAG indexes/models inside DAP. Verify the model provider in an isolated environment before enabling Ask AI. Local retrieval reads the DAP catalog. Verify the external RAG service when using External or Hybrid retrieval.

| Ask AI setting | Fresh database default | Owner |
| --- | --- | --- |
| DB `enabled` | `false` | System management → AI management |

- Configure the model URL, name, timeout and token limit in **System management → AI management**. Inject `AI_LLM_API_KEY` through the deployment Secret store. Enable Ask AI only in an authorized deployment.
- Use **Enable Indicator Development Assistant** below the Ask AI switch and save. Both switches and a usable Provider are required. Availability follows `indicator:read` and the caller's effective catalog scope. Turning off Ask AI preserves the child setting. API processes and workers read saved changes from the shared database without restarting.
- For an existing deployment with legacy AI environment preferences, [migrate the settings before starting this version](./docs/configuration.md#upgrade-from-legacy-ai-environment-settings). An explicitly saved boolean, including `false`, is preserved. If configuration storage or authorization cannot be verified, development requests are denied.
- DAP calls only its server-side OpenAI-compatible adapter. The browser calls
  DAP `/api/ai/ask/stream` (the transport used by the current search page);
  `/api/ai/ask/progress` and `/api/ai/ask` remain available as compatibility
  endpoints. The browser never calls the LLM provider directly. Configure RAG
  independently using the existing administrator RAG configuration and
  `RAG_SEARCH_SERVICE_TOKEN` Secret.
- The search page exposes two result tabs:「搜索结果」(deterministic
  `GET /api/search`) and「AI 问答」(the explicit AI action). Ordinary search never
  invokes the model; zero-result guidance to ask the AI only appears when
  `GET /api/ai/status` reports `enabled=true`.
- SSE carries real backend stages plus one complete validated answer. Model
  tokens are never streamed, and no conversation history is persisted.
- The database settings default to `maxTokens=3072`, `timeoutMs=30000`
  per Provider HTTP call and `disableThinking=false`. The deployment resource
  defaults are `AI_LLM_MAX_CONCURRENCY=2`, `AI_ASK_MAX_CONCURRENCY=2`,
  `AI_ASK_MAX_QUEUE=4` and `AI_ASK_QUEUE_WAIT_MS=5000`.
- The 105-second multi-stage deadline and 115-second default worker deadline
  bound cumulative model/RAG/verification work. The browser AI request timeout
  is at least 125 seconds to include admission wait and worker cleanup. If a
  deployment raises `AI_ASK_WORKER_TIMEOUT_SECONDS`, configure frontend
  `VITE_API_TIMEOUT` to a sufficiently larger value as well. Keep proxies
  configured to allow the SSE response/heartbeats for the chosen deadline.
- The shared daily limit is 50 AI questions (not 50 model HTTP calls): an ask
  that starts one or more real LLM HTTP calls consumes at most one global
  slot; database-only statistics and requests that never start a model call
  consume none. All users and app instances share it; there is no user/IP
  counter. The existing `AI_LLM_DAILY_LIMIT` parameter code and table remain;
  no schema migration is required for the admin label change.
- Before the first Beijing midnight after upgrading, the existing
  `p_ai_llm_daily_usage.used_count` still reflects the old per-HTTP-call
  accounting. The new code conservatively treats that value as used question
  slots for the remainder of that business day, then naturally resets it at
  midnight. Do not manually zero the row during rollout.
- Verify current GitHub `dap-rag-lab` HTTP Search Service status before enabling;
  external issue #14 is not evidence of a completed/live deployment. DAP
  Client Mock tests do not prove a real HTTP service exists.
- For an emergency stop, set `AI_LLM_FORCE_DISABLED=true` in every API and worker
  deployment. Replace or drain processes with the old environment and confirm
  `/api/ai/status` reports `enabled=false` on every replica. New dispatches stop;
  calls already sent may finish. Remove the override and reload those processes
  to restore the administrator's saved choices. Malformed saved configuration or unreadable storage stops
  calls and reports an error in AI management. Traditional search stays available.

Detailed request/response states, synthetic tests, inter-service verification,
known unverified work, and rollback notes are in
[`docs/ai-ask-mvp.md`](./docs/ai-ask-mvp.md). No real RAG, DeepSeek, GaussDB,
production database, or production service access is part of this change.

### 3.7 API authentication boundary

Community Edition 使用 `Public Catalog + Authenticated Management`：普通业务目录 GET 可以匿名浏览并按规则脱敏；写操作、管理 API、操作日志、Metadata ingestion、上/下游 `admin-detail`、用户/角色/参数和连接/凭据字段仍由后端 authentication 与 permission-based RBAC 保护。不要用 Nginx、隐藏菜单或关闭 OpenAPI 代替后端授权。完整 route inventory 见 [`docs/rbac/authenticated-read-model.md`](./docs/rbac/authenticated-read-model.md)。

## 4. Backend Installation

从仓库根目录创建虚拟环境并安装固定依赖：

```bash
cd /opt/data-asset-portal
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
```

GaussDB/DWS 还需要安装与 JVM 版本匹配的可选 JDBC 依赖。Java 8 使用
`backend/requirements-gaussdb-java8.txt`；Java 11+ 使用默认的
`backend/requirements-gaussdb.txt`。从仓库根目录、用服务虚拟环境执行，例如：

```bash
# 二选一：Java 8
backend/.venv/bin/python -m pip install -r backend/requirements-gaussdb-java8.txt

# 二选一：Java 11+
backend/.venv/bin/python -m pip install -r backend/requirements-gaussdb.txt
```

不要在 Java 8 上照默认示例安装 JPype1 1.7.1，也不要把所有环境统一降级到
JPype1 1.5.2。完整兼容矩阵、上游依据和部署前自检命令见
[GaussDB/DWS JDBC compatibility by Java version](./backend/README.md#gaussdbdws-jdbc-compatibility-by-java-version)。

交互式 shell 可以使用 `source backend/.venv/bin/activate`，但 systemd 不依赖 shell activate，而是直接调用虚拟环境中的绝对路径。

手动前台启动（用于首次验证，不是最终托管方式）：

```bash
backend/.venv/bin/uvicorn \
  backend.asgi:app \
  --host 127.0.0.1 \
  --port 15099
```

### 可选的 SQLite 目录快照监听

常规门户沿用上面的启动命令。需要向外部构建工作负载交付目录时，在相同 DAP 版本、
参数库及策略配置下，另启一个由 DAP 管理的进程。只支持已初始化的文件型 SQLite。
内存 SQLite、PostgreSQL、MySQL、GaussDB/DWS 的快照装配会以 `CAPTURE_UNSUPPORTED`
退出。快照进程只注册签发、分页及 manifest，不需要浏览器会话密钥或外部 RAG 服务。

1. 由运维 PKI 签发服务器证书（SAN 匹配固定 origin）和专用 workload 客户端证书。
   向 DAP 提供服务器证书链及受限访问的服务器私钥、客户端 CA 和登记的客户端叶证书
   PEM。消费者保管对应客户端私钥，并信任服务器 CA。两侧分别控制各自私钥。
2. 在 DAP RBAC 中建立专用账号并授予 `metadata:read`。将其用户名登记为
   `--workload-id`；`--projection workload` 同时要求当前 `asset:read`。
   公共目录构建可显式选 `--projection public`，此时还受公开目录导出开关约束。
   `--catalog-id` 是此目录的稳定命名空间，另一个独立目录需使用自己的 ID。
3. 在仓库根目录运行以下命令。示例路径指向运维提供的文件。默认绑定回环，
   跨主机使用指定的受控接口，或使用 TLS 透传到该监听。客户端必须直达该 TLS 终点。
   切勿在 HTTP 反向代理、浏览器或调试代理中终止此次 mTLS。

```bash
backend/.venv/bin/python -m backend.asgi \
  --host 127.0.0.1 --port 15443 \
  --server-cert /run/dap-pki/server-chain.pem --server-key /run/dap-pki/server.key \
  --client-ca /run/dap-pki/client-ca.pem --workload-cert /run/dap-pki/builder.pem \
  --workload-id catalog-builder --catalog-id community-catalog --projection workload
```

每个 catalog 仅运行一个专用 worker/副本；门户可以独立扩缩容。部署侧 `--page-size`
取 1–200（默认 100），`--ttl-seconds` 取 1–300（默认 300）。TLS 私钥、Authorization、
响应 body 均不得进入代理、日志或追踪。监听禁用 access log、代理头、文档 UI。
若部署缺少可信客户端证书、私钥或服务器证书验证条件，快照交付为 **BLOCKED**，维持默认关闭。

停止监听即可回滚，已有 proof 随进程退出全部失效。更换或撤销叶证书/CA、切换数据库、
调整环境变量中的公开投影策略时，先停快照进程，再以与门户一致的新配置启动。RBAC
用户/角色/权限变更在每次读取和最终确认时直接查库。消费者调用和错 worker 恢复步骤见
[快照契约](./docs/catalog-snapshot.md)。

### 启用 Hybrid 运行索引核验

1. 门户、快照监听使用同一文件型 SQLite、公开目录策略和部署命名空间。在门户设置 `DAP_SNAPSHOT_CATALOG_ID`、`DAP_SNAPSHOT_WORKLOAD_ID`，分别与监听的 `--catalog-id`、`--workload-id` 一致。重置为另一独立目录时分配新的 catalog ID。替换数据库文件前排空并停止相关进程，再以一致的配置启动。
2. 使用支持 `index-manifest-v2` 的 RAG Lab 从 mTLS 监听取得授权快照，完成 init/rebuild、启动单 worker、publish 和 verify。首期接受 Lab 默认 BGE 小模型标识 `BAAI/bge-small-zh-v1.5`、512 维及 SHA-256 指纹。合成验证也支持 Lab 的 `hashing-feature-v1`。模型与向量的实际匹配由 Lab 重开并校验。发布、恢复、回滚命令见 [RAG Lab 运行手册](https://github.com/0verme/dap-rag-lab/blob/0e4ae7cf1b35dfacf4f38ef971ba9840b944e529/docs/catalog-publication.md)。
3. 门户的 `RAG_SEARCH_SERVICE_TOKEN` 与 RAG 服务的 `DAP_RAG_SERVICE_TOKEN` 由部署 Secret 配对。在「系统管理 → AI 管理」保存外部服务根 URL、启用外部服务并显式选择 Hybrid。跨主机使用受信 HTTPS。管理页可检查进程健康、ready、当前管理主体的一致性、运行代次、模型及覆盖数。
4. 门户对每题固定同一 `indexGeneration`。在 `rag-index-status/v1` 中要求 ready、published、consistent、完整覆盖（含真正的空集）。DAP 比较当前 catalog、workload、scope、projection、policyRevision、dataRevision、manifestHash 和分类型数量。使用 `If-Index-Generation` 搜索，并复核响应代次与当前目录。问答沿用现有调用预算、RRF、类型化身份与父表回查。

**读取与并发边界。** 一次 capture 最多 2,048 个表和字段文档合计、4 MiB 投影数据、1.5 秒预算。每个执行进程最多并行两个核验 capture。计划、每个实际外部查询发出前及收到响应后各比较一次。当前查询预算最多四次物理检索且按 Local/External 配对，所以每题最多五次有界 capture。超限、过载、数据库不受支持或读取失败都会关闭外部分支。没有跨题或定时授权缓存。SQLite 事务提供一次一致读，capture 前后检查当前权限和数据库文件身份。即使重置文件保留了相同内容，在途问答也须放弃旧判断。比较的效力以当次读取为界，并发提交在后续核验生效，已经发出的网络请求无法撤回。授权范围变化也会在向模型提供证据和返回答案前检查。

**排障。** 内容过期时从新快照 verify，必要时按 Lab 流程离线重建并重新发布。作用域或策略不匹配时核对两个部署标识、监听投影和当前账号授权。部分覆盖需要完整发布；同数量本身无法证明内容一致。来源未知时核对运行服务是否含 #22，以及服务实际加载的索引。代次冲突时本次丢弃相应结果，下一题重新取状态。管理页仅提供读取诊断。切回 Local 即可停止问答外部调用。

**跨仓复现。** 需要两个仓库、各自的 Python 环境、OpenSSL、离线 BGE 权重和可用回环端口。在 DAP 根目录指定 `LAB_TEST_SOURCE`（Lab checkout）、`LAB_TEST_PYTHON`（已安装 Lab models 和 HTTP 依赖）及 `LAB_TEST_BGE_MODEL`（权重目录），运行：

```bash
python -m unittest backend.tests.test_rag_index_verification backend.tests.test_ai_ask_hybrid
python -m unittest backend.tests.test_hybrid_cross_repo
```

第一组使用真实 SQLite 和 HTTP 契约替身。第二组建立临时 PKI，运行 DAP mTLS 监听、Lab BGE 构建及发布、真实 HTTP 查询与 DAP 双路检索，默认答案生成使用替身。已获模型调用授权的隔离环境可配置既有 AI LLM 变量并设置 `LAB_TEST_REAL_LLM=1` 执行一次真实合成问答。CI 默认跳过需要本地模型权重的跨仓测试。

## 5. Database Migration

应用启动**不会自动执行 schema migration**。必须先完成配置、依赖安装和 migration，再创建管理员、启动服务。

参数字典职责隔离随前后端版本切换，无额外数据库 revision。部署前在隔离副本核对历史共享分类和原值摘要，切换时停止旧应用的写入口。见[对账与回退](./docs/parameter-dictionary.md#验证升级与回退)。

首页推荐的数据版本 `0022_portal_examples` 复用 `p_search_hot_keyword`，为缺少整组示例的实例初始化问答和研发内容。SQLite、PostgreSQL、MySQL 与 DWS 使用同一补缺规则。常规安装、Demo 重置和升级沿用下方的 apply 流程。应用读取配置时不会重新插入已删除的示例。新数据与旧首页程序配套回滚时，先在新后台停用研发推荐，避免旧客户端按热门词展示。


### 5.1 Fresh database

`schema_migrate.py apply` 使用对应数据库 profile 的 canonical baseline，应用 Alembic head，并依次初始化仓库要求的 RBAC 数据与 11 项默认系统菜单。生产 PostgreSQL 示例：

```bash
cd /opt/data-asset-portal

# 可选：只检查仓库内 PostgreSQL baseline，不连接数据库
backend/.venv/bin/python backend/scripts/schema_migrate.py \
  verify --offline --dialect postgresql

# primary 必须是 database.yaml 中真实存在的 profile 名称
backend/.venv/bin/python backend/scripts/schema_migrate.py \
  apply \
  --profile primary \
  --config /opt/data-asset-portal/backend/configs/database.yaml

backend/.venv/bin/python backend/scripts/schema_migrate.py \
  status \
  --profile primary \
  --config /opt/data-asset-portal/backend/configs/database.yaml

backend/.venv/bin/python backend/scripts/schema_migrate.py \
  verify \
  --profile primary \
  --config /opt/data-asset-portal/backend/configs/database.yaml
```

如果使用 MySQL 8.0，先安装可选依赖 `backend/requirements-mysql.txt`，再将 `--profile` 替换为实际 MySQL profile；GaussDB/DWS 使用与 JVM 版本匹配的 requirements、对应 profile 和 JDBC 驱动（见[兼容矩阵](./backend/README.md#gaussdbdws-jdbc-compatibility-by-java-version)）。不要编造 profile，也不要把数据库密码放进命令行参数。

GaussDB/DWS profile 必须显式设置安全的 `schema`。执行 `apply` 前，由 DBA / 部署方预先创建该 schema，并确认它专属于本次 DAP 部署；migration 会检查目标 schema 是否存在，只在该 schema 内创建应用对象，不会创建 schema，也不会回退到 `dwp`。

`demo/seed_sqlite.py`、`demo/seed_postgres.py` 只用于受控 Community Demo 数据。正式数据库是否导入虚构 Demo 数据应由部署方明确决定，不要把 Demo seed 当作生产业务数据初始化。

如果是 Community/local 隔离运行，可显式指定仓库提供的 `backend/configs/database.community.yaml` 与 Community profile：

```bash
backend/.venv/bin/python backend/scripts/schema_migrate.py apply \
  --profile community_sqlite \
  --config /opt/data-asset-portal/backend/configs/database.community.yaml
backend/.venv/bin/python demo/seed_sqlite.py --database /opt/data-asset-portal/instance/community.db

# 或使用隔离的 Community PostgreSQL 数据库
backend/.venv/bin/python backend/scripts/schema_migrate.py apply \
  --profile community_postgres \
  --config /opt/data-asset-portal/backend/configs/database.community.yaml
backend/.venv/bin/python demo/seed_postgres.py --dialect postgres --schema dap
```

`docs/pg/`、`docs/dws/` 中的方言 SQL 和 external integration 说明是补充参考，不是 `backend/schema` + Alembic 的替代。需要 vendor-specific DDL 时先确认目标 profile、依赖和对象归属，不要无条件执行全部 SQL。

## Community Demo 默认管理员

Community Demo 初始化过程中会自动创建演示管理员：

| 项目 | 默认值 |
| --- | --- |
| 用户名 | `admin` |
| 密码 | `123456` |
| 角色 | 管理员 |

- 仅用于 Community Demo / 本地测试
- 不应作为生产环境凭据
- 正式部署请使用 `backend/scripts/create_admin.py` 交互创建管理员；生产 bootstrap 不提供默认密码

血缘 API 与其他 DAP 元数据模块使用同一个 `ASSET_DB_PROFILE`，不需要单独设置 `LINEAGE_DB_PROFILE` 或 `LINEAGE_STORAGE_MODE`。先确认该参数库的血缘三表和有效快照；如需首次采集，请按 [`血缘快照采集与发布指南`](./docs/lineage_bulk_import_guide.md) 使用同一个 Profile 执行 `collect_lineage_snapshot.py --dry-run`，确认后再单独授权正式发布。无 ACTIVE 快照会显示空状态，采集失败应保留原 ACTIVE 快照。

### 5.2 Existing database

既有数据库先备份，再检查当前 ledger 和 schema：

```bash
backend/.venv/bin/python backend/scripts/schema_migrate.py status \
  --profile primary \
  --config /opt/data-asset-portal/backend/configs/database.yaml

backend/.venv/bin/python backend/scripts/schema_migrate.py verify \
  --profile primary \
  --config /opt/data-asset-portal/backend/configs/database.yaml
```

如果 schema 已存在但没有 Alembic ledger，只有在备份完成且 `verify` 已确认 baseline 一致时，才使用以下安全流程：

```bash
backend/.venv/bin/python backend/scripts/schema_migrate.py baseline \
  --profile primary \
  --config /opt/data-asset-portal/backend/configs/database.yaml \
  --dry-run

# 确认 dry-run 成功、备份可恢复且对象属于本次部署后，再执行实际 stamp
backend/.venv/bin/python backend/scripts/schema_migrate.py baseline \
  --profile primary \
  --config /opt/data-asset-portal/backend/configs/database.yaml

backend/.venv/bin/python backend/scripts/schema_migrate.py apply \
  --profile primary \
  --config /opt/data-asset-portal/backend/configs/database.yaml
```

不要用初始化 SQL 覆盖已有数据库，也不要对生产库执行未经确认的 destructive downgrade 或 reset。后续结构变更只通过新的 Alembic forward revision 管理。

#### 历史 `dwp` 到 `dap` 的部署迁移边界

平台新安装的默认管理 Schema 为 `dap`，但**修改默认配置不等于数据库物理迁移**：

- 应用启动与运行时**绝不会**自动改名 Schema、搬迁已有表或覆盖业务数仓的 `dwp` Schema。
- 仍在使用 `dwp` 存放平台元数据的存量实例，在未执行独立物理搬迁前，必须继续在 Profile 中显式配置 `schema: dwp`（GaussDB/DWS 需同步保持 `currentSchema=dwp`）。
- 若存量实例计划将平台元数据从 `dwp` 迁入专用的 `dap` Schema，必须由 DBA 在停写窗口内按以下独立步骤显式执行：
  1. **迁前检查**：停止应用写入，对旧 Profile 执行 `schema_migrate.py status` 与 `schema_migrate.py verify`，盘点 `42` 张平台表与 `alembic_version`，明确区分平台元数据表与同 Schema 下的业务数仓表。
  2. **独立备份**：对原 `dwp` 中的平台元数据表做可恢复备份，并确认目标 `dap` Schema 为空且专属于 DAP 平台元数据。
  3. **显式初始化与数据搬迁**：使用指向 `schema: dap` 的新 Profile 执行 `schema_migrate.py apply` 初始化目标表结构，再通过受控脚本（如 `backend/scripts/db_to_init_sql.py --profile <old_dwp_profile> --target-schema dap` 审阅后回放）或 DBA 审核的按表复制迁移平台元数据；**严禁**批量改写 `p_asset_table.schema_name` 等业务资产归属字段。
  4. **比对与只读验收**：对新 `dap` Profile 执行 `schema_migrate.py status` 与 `schema_migrate.py verify`，逐表核对 `dwp` 与 `dap` 的行数及关键主键一致后，再切换 `ASSET_DB_PROFILE`。
  5. **回滚边界**：观察期内保留原 `dwp` 中的平台表不做 `DROP`/`TRUNCATE`；若验收异常，直接将 `ASSET_DB_PROFILE` 切回显式 `schema: dwp` 的旧 Profile 并恢复服务。

## 6. Admin Initialization

migration 成功后，使用交互式 CLI 创建第一个管理员：

```bash
cd /opt/data-asset-portal
backend/.venv/bin/python backend/scripts/create_admin.py
```

CLI 会提示用户名、显示名、密码和密码确认；密码不会作为命令行参数或环境变量传入。脚本会读取当前 runtime 配置，不支持通过 `ADMIN_USERNAME` / `ADMIN_PASSWORD` 自动创建管理员，也没有弱默认密码。若数据库 schema 尚未初始化，先回到[migration](#5-database-migration)。

## 7. Frontend Build

### 7.1 在服务器构建

只有选择服务器构建模式时，才需要在生产服务器安装 Node.js。前端当前的 build contract 必须从 `frontend` 目录执行完整 `npm run build`：

```bash
cd /opt/data-asset-portal/frontend
npm ci

# 离线或重建已发布标签时，先 export DAP_RELEASE_TAG 为已核实的正式标签。
# 源码归档或自建镜像的构建上下文缺少 .git 时，可同时 export DAP_BUILD_SHA 为完整提交。
npm run build

test -f dist/index.html
cat dist/build-info.json
```

三个 Viewer 依赖统一使用 npm 官方 1.4.0 发布产物，项目锁文件记录下载地址和 SHA-512。内网可通过 npm 镜像代理公共 Registry，配置默认源及 `@lineage-viewer` 的源，让无 scope 核心与两个封装均可获取。认证信息由构建环境注入。镜像须保留原 tarball 字节。

离线交付时，在相同操作系统、CPU 架构和 Node/npm 环境运行 `npm ci --include=dev --cache /path/to/dap-cache`。随源码交付完整缓存、锁文件和经核验的 DAP Release 标签。在离线机运行 `npm ci --offline --include=dev --cache /path/to/dap-cache`，设置该 `DAP_RELEASE_TAG` 后执行 `npm run build`。构建模式默认为 Remote。[版本与离线构建约定](docs/release-versioning.md)

最终产物包括

```text
/opt/data-asset-portal/frontend/dist/index.html
/opt/data-asset-portal/frontend/dist/assets/...
```

`VITE_API_BASE_URL=/api` 让 production bundle 使用同源 `/api`。`VITE_BACKEND_URL` 只用于 Vite development server 的 proxy target，不参与 production bundle；同源生产构建不需要设置它。生产构建不需要把后端 loopback 地址暴露到浏览器。

源码后端使用同一组版本输入。在自建 Docker 或只分发后端的部署中，将同一修订生成的构建记录随 Python 代码打包。具体命令与 Remote、Mock、演示站的核对规则见[产品版本与构建追溯](./docs/release-versioning.md)。

### 7.2 在构建机或 CI 构建

更推荐在构建机/CI 使用相同 Node/npm contract 执行：

```text
构建机或 CI
  └─ npm ci + npm run build
       └─ frontend/dist/
            └─ 以版本化 artifact 部署到生产服务器
```

服务器只托管已经构建的 `frontend/dist` 时，不需要长期安装 Node.js 或 npm。无论哪种模式，都要确认 `frontend/dist/index.html` 与静态资源属于同一个版本，不要跨 worktree 复制旧的 `dist`。

### 7.3 Windows 内网 npm 镜像构建与部署（Issue #468）

本节只适用于**已正常运行后端、仅需更新前端**的 Windows 环境。沿用现场已有的 5173 静态服务与 `/api` 反向代理配置；5173 是此次内网案例的服务端口，**并非本仓库要求的统一生产端口**。如采用其他端口或服务管理器，按现有配置替换。不要因为前端安装失败重新执行 seed、数据库迁移、覆盖 `.env`，也不要重启健康的后端。

#### 安装前检查（PowerShell）

从仓库 `frontend` 目录执行：

```powershell
Set-Location .\frontend
node --version
npm --version
npm config get registry
npm config get proxy
npm config get omit
$env:NODE_ENV
```

Node.js 必须满足 `frontend/package.json` 的 `engines`（当前要求 Node.js 22.13+）；npm 建议 10+。历史内网成功案例为 Node.js 22.20.0 / npm 10.9.3，不代表固定只能用这两个版本。

- `npm config get registry` 是依赖包仓库地址；`npm config get proxy` 是 npm 的 HTTP 代理配置，两者**不是一回事**。内网通过 Nexus Registry 拉包，不等于配置了公网代理；输出 `null` 的 proxy 不必视为异常。
- 使用环境专属的 Nexus npm **完整 Registry URL** 替换下文 `<INTERNAL_NPM_REGISTRY>`；只能在部署环境中输入，**不得**把实际地址、内部 IP、账号、Token 或私有 `.npmrc` 提交到公开仓库。必要时在部署机器的用户级 npm 配置或受控凭据存储中设置认证。
- 在允许访问镜像的机器上先执行 `npm ping --registry="<INTERNAL_NPM_REGISTRY>"`。某些 Nexus 仓库可能不支持 ping endpoint；此时请使用 `npm view vite version --registry="<INTERNAL_NPM_REGISTRY>"` 检查包元数据，并在安装时核验 tarball 下载是否成功。元数据成功**不能**证明所有 tarball 都已镜像。
- 检查 `frontend/package-lock.json` 中的 `resolved` 地址：即使 `.npmrc` 指定了 Nexus，锁文件仍可能指向 `https://registry.npmjs.org/`；不要以修改锁文件为首选修复策略。

#### 干净安装及当前源码构建

```powershell
# 在 frontend 目录。占位符须由部署人员替换，不能原样运行。
npm ci --include=dev --registry="<INTERNAL_NPM_REGISTRY>" --replace-registry-host=always
if ($LASTEXITCODE -ne 0) { throw "npm ci 失败：停止部署，保留原 dist" }

# PowerShell 当前进程内设置，避免残留的 mock 配置影响生产构建
$env:VITE_API_MODE = "remote"
$env:VITE_API_BASE_URL = "/api"
npm run build
if ($LASTEXITCODE -ne 0) { throw "构建失败：停止部署，保留原 dist" }
if (-not (Test-Path .\dist\index.html)) { throw "缺少 dist/index.html：停止部署" }
```

- `--include=dev` 强制安装 Vite、TypeScript、Rolldown 等构建阶段依赖，避免 `NODE_ENV=production` 或用户级 `omit=dev` 导致缺包。此操作发生在**构建机**，不意味着线上静态服务要安装 devDependencies。
- `--replace-registry-host=always` 要求 npm 把锁文件中可替换的 Registry host 改为本次指定镜像来拉取包，适用于公网 `resolved` 与企业镜像不一致的情况；不能保证所有自定义下载 URL 都被重写，也无法补全镜像缺失的包。
- 保留锁文件及完整性校验。若 Nexus 缺少特定 tarball、返回 401/403/404、完整性校验失败或证书不可信，**停止**安装并联系镜像管理员核查上游同步、权限、证书与缓存；不得关闭 `strict-ssl`、绕过证书验证或擅自替换锁文件中的 integrity。
- 若只是暂时性的 5xx、超时或连接断开，先检查镜像连通性、代理环境与 npm 日志；排障后最多手动重试 **2 次**，仍失败即停止并保留旧版。禁止无限循环重试或自动切回公网 Registry。
- `npm ci` 会重建 `node_modules`，必须在**当前源码与匹配锁文件**的目录执行；不要把上一次的 `dist` 当作本次构建成功的证据。

#### 备份、替换、验收与回滚

**先备份正在对外提供服务的旧版 `dist`，再构建新版本。** 若源码目录里的 `dist` 本身就是现网服务目录，必须先把旧版复制到**服务目录之外**，再运行 `npm run build`；否则构建器可能覆盖现网文件。建议将构建与服务目录分离，并采用版本化目录切换，避免用户在替换过程中请求到不同版本的静态资源。

```powershell
# 示例路径均为占位符：按现场服务程序配置实际路径，不能直接照搬
$LiveDir   = "<CURRENT_SERVED_DIST_DIRECTORY>"
$NewDir    = "<NEW_BUILT_DIST_DIRECTORY>"
$BackupDir = "<BACKUP_DIRECTORY_OUTSIDE_LIVE_DIST>"

# 备份必须在 npm run build 之前完成；如 LiveDir 与 frontend/dist 相同，
# 应在上一节构建命令之前先执行本段备份
if (-not (Test-Path "$LiveDir\index.html")) { throw "找不到当前现网 dist" }
if (Test-Path $BackupDir) { throw "备份目录已存在：换一个唯一目录，禁止覆盖" }
Copy-Item -LiteralPath $LiveDir -Destination $BackupDir -Recurse
if (-not (Test-Path "$BackupDir\index.html")) { throw "备份失败，停止部署" }
```

构建完成后先检查 `$NewDir\index.html`、`$NewDir\assets` 和生成的 JS/CSS 文件。记录目标 Git commit（如 `git rev-parse HEAD`，zip 导入则记录 zip 版本/哈希），以及构建时间和新 `dist` 文件清单或哈希；特别核对新产物与此次源码对应，不能只看 `index.html` 是否存在。然后按**已有的 Windows 服务管理方式**停止或切换 5173 静态服务，替换成完整的新 `dist` 并启动/重载；不得臆造 Windows 服务名、直接覆盖运行中的文件或更改既有 `/api` 路由。服务目录不得指向旧的源码 worktree。保留原 `/api` → 现有后端（案例为 15099）反代，不能让 SPA fallback 吞掉 API 请求。

验收检查表（HTTP 地址、端口、API 路径按现场实际配置）：

1. `npm ci` 退出码为 **0**，`npm run build` 退出码为 **0**，Vite 生产构建成功；记录源码 commit/zip 标识、构建时刻及 `dist` 清单/哈希，与部署后的静态资源核对。
2. 打开 `http://127.0.0.1:5173/`（或实际入口），SPA 返回 200；直接访问一个前端路由并刷新，确保 SPA fallback 正常。
3. 从实际返回的 `index.html` 提取引用的 JS/CSS URL，逐个检查 HTTP **200**、Content-Type 合理、内容不是 HTML fallback；必要时与新 `dist` 的文件名/哈希对比，避免命中浏览器或服务端旧缓存。
4. 用实际存在的 API 端点验证 `/api` 被反代到既有后端且返回预期 JSON，而不是 `index.html`；同时直接检查 `http://127.0.0.1:15099/healthz`（如现场后端端口不同则替换）。`healthz` 只表明进程健康，不能单独证明业务 API 正常。
5. 验收失败时按原服务管理方式停用新版本、恢复 `$BackupDir` 的完整静态目录并重新启动/切换，**再次验证** SPA、JS/CSS 和 `/api`。保留构建与访问日志以便排障。

**判定原则：HTTP 200 ≠ 新版已上线。** 必须同时有构建成功的退出码、可追溯的源码版本、新旧产物差异、在线 JS/CSS 与 API 代理验收结果。以上是操作模板，不宣称这些 PowerShell 命令已在本次 PR 对真实内网机器执行。

### 7.4 Linux Python 静态文件与 API 代理入口（Issue #538）

仓库正式维护 [`frontend/serve-dist-linux.py`](./frontend/serve-dist-linux.py)：使用 Python 标准库托管已构建的 `frontend/dist/`，并将同源 API 请求代理到 FastAPI。它是可选的 Linux 静态文件/API 入口，不替换后端、API 契约或现有 Nginx 部署；使用 Nginx 时仍优先按本手册既有 Nginx 配置运行。

从仓库根目录构建前端后，可在**启动进程时**配置入口。下例绑定 loopback，适用于本机验收或同机可信反向代理；需要让局域网客户端直连时，应显式选择受控监听地址、配置防火墙，并由可信 HTTPS 入口承担 TLS，不能把此脚本当作身份认证层：

```bash
npm --prefix frontend run build
DAP_BACKEND_URL=http://127.0.0.1:15099 \
DAP_HOST=127.0.0.1 \
DAP_PORT=15198 \
python3 frontend/serve-dist-linux.py
```

启动后可在服务机本地检查 `http://127.0.0.1:15198/`；绑定 loopback 时，远端用户需经同机反向代理访问。

环境变量契约：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DAP_FRONTEND_DIST` | `dist/`（相对脚本所在目录） | 静态构建目录。未设置或为空时默认路径不受启动 cwd 影响；显式相对路径按进程启动 cwd 解析。 |
| `DAP_BACKEND_URL` | `http://127.0.0.1:15099` | 后端 HTTP(S) origin；不接受 URL 凭据、路径、query 或 fragment。按现场后端监听配置显式设置。 |
| `DAP_HOST` | `0.0.0.0` | 监听地址。建议只让可信入口访问；经 Nginx 暴露时可绑定 loopback。 |
| `DAP_PORT` | `15198` | 监听 TCP 端口，必须为 1–65535。 |

Python 入口按固定的 `/api` 前缀转发业务请求。若前端使用自定义 API 前缀，需要在外层入口配置相应的路由重写。使用后台上传的品牌图片时，将 `/static/branding/` 单独路由到后端，参见仓库的 Nginx 示例。

内置品牌随前端构建发布。前端路由沿用根路径。Vite `--base` 可指定内置品牌等静态资源的挂载前缀；使用子路径发布静态资源时，按该前缀提供 `brand/` 与其他静态文件。上传的自定义品牌沿用同源 `/static/branding/` 后端路由。若 Vite 配置完整静态资源 URL，应用源站仍需提供 `/brand/manifest.webmanifest` 与清单引用的 PNG，以便快捷方式正确启动根路由。

本代理对 `text/event-stream` 使用 HTTP/1.1 chunked 转发并逐段 flush；若前面还有 Nginx/负载均衡器，应单独确认该层也关闭 SSE 响应缓冲。代理不提供 TLS、身份认证或授权，不应被当作后端安全边界；需要登录/session 的正式环境应继续使用 HTTPS 与受控入口。它会拒绝 chunked 请求体（避免误读），保留 JSON/API 状态与 Cookie 透传，并忽略客户端伪造的 forwarded headers。

响应语义（PR #541 修复后）：

| 场景 | 行为 |
| --- | --- |
| SSE `text/event-stream` | chunked 逐段转发并 flush；事件一旦可读即转发，不等待上游后续写入，也不受上游是否关闭连接影响；`Cache-Control` 固定为 `no-cache, no-transform` 并附加 `X-Accel-Buffering: no` |
| 普通 API | 透传上游状态码、`Cache-Control`（含 `no-store`）、`Set-Cookie`、`Content-Type`/`ETag`/`Vary` 等响应头；上游为 chunked 且无 `Content-Length` 时，按实际长度重新封装 |
| 静态文件与目录索引 | 目录请求会先解析出实际要返回的索引文件，再与普通文件走同一套 realpath containment 校验；指向 dist 之外的符号链接一律拒绝；支持 `If-Modified-Since` 返回 304，`GET`/`HEAD` 的 `Content-Length` 一致 |
| 客户端断连 | 由独立看门狗线程检测下游断开并取消上游读取，避免空闲 SSE 连接长期占用后端 |

以上行为已由 `frontend/tests/test_serve_dist_linux.py` 的真实 Socket 集成测试覆盖（含事件到达时间断言），但**测试环境通过不等于内网部署成功**。内网仍需逐项确认：真实反代/网关是否缓冲 SSE、后端 `no-store` 接口在真实浏览器中的缓存表现、真实 dist 目录是否存在越界符号链接、以及升级回滚路径。

**升级既有 Linux 部署时不得盲目覆盖运行文件。** 仓库中的脚本是后续正式维护的版本，但不宣称与既有内网文件逐字相同。操作人员应先记录现有服务命令、owner/mode、环境变量及 backend 监听配置，在服务目录外备份旧脚本；对比本仓库版本与现场版本，保留现场明确需要的配置，通过 `DAP_*` 环境变量迁移配置；先在隔离/预发布实例验证静态资源、JSON API、Cookie、SSE 中间事件和回滚路径，再由维护者按既有服务管理方式人工切换。不要把现场真实地址、凭据、绝对路径写入仓库，也不要在本 PR 中部署或重启。

## 8. systemd

仓库示例 [`deploy/systemd/data-asset-portal.service.example`](./deploy/systemd/data-asset-portal.service.example) 使用当前唯一的 FastAPI/Uvicorn runtime：

```ini
WorkingDirectory=/opt/data-asset-portal
ExecStart=/opt/data-asset-portal/backend/.venv/bin/uvicorn backend.asgi:app --host 127.0.0.1 --port 15099
```

复制并编辑 unit：

```bash
cd /opt/data-asset-portal
sudo cp deploy/systemd/data-asset-portal.service.example \
  /etc/systemd/system/data-asset-portal.service
sudoedit /etc/systemd/system/data-asset-portal.service
```

至少确认并按实际环境修改：

- `User` / `Group`：示例是 `dataasset`，不是仓库强制名称；
- `WorkingDirectory`：实际 checkout 根目录；
- `ExecStart`：实际 `.venv/bin/uvicorn` 绝对路径、`backend.asgi:app`、`127.0.0.1:15099`；
- service 账号对仓库、`backend/.env.local`、数据库配置和所需本地 snapshot 有读取权限。

示例 unit 不使用 `source backend/.venv/bin/activate`，也不加入未经验证的 `ProtectSystem`、`ProtectHome`、`ReadWritePaths` 等 sandbox 参数，避免遮断 SQLite、配置、snapshot 或其他项目运行所需访问。

加载、开机自启和常用生命周期操作：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now data-asset-portal

sudo systemctl status data-asset-portal
sudo systemctl restart data-asset-portal
sudo systemctl stop data-asset-portal

journalctl -u data-asset-portal -f
journalctl -u data-asset-portal -n 200 --no-pager
```

## 9. Nginx

### 9.1 HTTP Demo

示例 [`deploy/nginx/data-asset-portal.conf.example`](./deploy/nginx/data-asset-portal.conf.example) 的第一个 server block 是 HTTP Demo 配置。安装前替换 `server_name` 和 `root`：

```bash
sudo cp deploy/nginx/data-asset-portal.conf.example \
  /etc/nginx/sites-available/data-asset-portal.conf
sudoedit /etc/nginx/sites-available/data-asset-portal.conf

# Debian/Ubuntu 常见布局；如果系统没有 sites-enabled，放入已被 nginx.conf include 的 conf.d 目录
sudo ln -s /etc/nginx/sites-available/data-asset-portal.conf \
  /etc/nginx/sites-enabled/data-asset-portal.conf

sudo nginx -t
sudo systemctl reload nginx
```

如果目标系统使用 `/etc/nginx/conf.d/`，将最终 `.conf` 文件放入该目录，不要同时加载两份相同 server 配置。关键路径必须保持如下语义：

```nginx
location / {
    try_files $uri $uri/ /index.html;
}

location /api/ {
    proxy_pass http://127.0.0.1:15099/api/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

`location /api/` 与带 `/api/` 的 `proxy_pass` 会把 `/api/assets/tables` 原样转发为 FastAPI 的 `/api/assets/tables`；不要删除 `proxy_pass` 末尾的 `/api/`，也不要再拼接一层 `/api`。`try_files` 保证直接刷新 `/assets`、`/indicators`、`/reports`、`/system/...` 等 React client-side route 时回到 `index.html` 而不是 404。

示例 Nginx 的 `client_max_body_size` 为 `128m`，全局 ASGI 默认 128 MiB。metadata ingestion 默认 96 MiB，有效请求体上限取外部网关、Nginx、ASGI 和 metadata 限制中的最小值。

### 9.2 HTTPS Production

正式需要登录/session 的内网部署应使用 HTTPS。可以使用企业 CA、内网 CA 或现有可信内网网关签发的证书；不要假设公网 Let's Encrypt 一定能验证内网域名，也不要关闭浏览器 TLS 校验。证书和 private key 只放在服务器受控路径，绝不提交仓库。

示例文件中已提供一组注释掉的 HTTPS server blocks。启用正式配置时：

1. 准备证书和 key，例如示例中的 `/etc/nginx/ssl/data-asset-portal.crt` 与 `/etc/nginx/ssl/data-asset-portal.key`；
2. 修改 `server_name`、静态 root 和证书路径；
3. 用 HTTP → HTTPS redirect block 和 443 block 替换/注释 HTTP Demo block，避免同一 hostname 同时运行两个互相冲突的 HTTP server；
4. 保留相同的 SPA fallback、`/api/` proxy 和 `X-Forwarded-Proto`；
5. 执行 `nginx -t` 后再 reload。

HTTPS Production 保持：

```env
APP_ENV=production
ASSET_TRUST_PROXY_HEADERS=true
```

当 Nginx 终止 TLS 并将请求转给 loopback backend 时，浏览器通过 HTTPS 访问，Production 的 `Secure` Cookie 才会随后续请求发送。普通 HTTP 不会发送 `Secure` Cookie，因此 HTTP Demo 可以用于静态页面、通过 loopback 执行的 `/healthz` 和 `/api` 连通性检查，但不适合验证需要登录/session 的管理操作。不要用 `APP_ENV=development` 绕过正式内网 HTTP 的 Cookie 行为；`development` 只用于本地 HTTP 开发联调，正式部署应改用 HTTPS。

本示例没有将 `/healthz` 暴露为 Nginx 外部路径；请按下一节使用后端 loopback 地址检查它，不要把 `https://data-asset.example/healthz` 当作既有契约。

## 10. Verification

### 10.1 后端进程

```bash
sudo systemctl status data-asset-portal
curl --fail --silent --show-error http://127.0.0.1:15099/healthz
```

预期 JSON 至少包含：

```json
{"status":"ok","runtime":"fastapi","fastapiPrimary":true}
```

`/healthz` 只报告进程和 native runtime 状态，不执行数据库查询；数据库可用性还要通过 migration 和业务 API 验收。

核对后端实际构建可执行 `curl --fail http://127.0.0.1:15099/api/version`，再对照已部署静态目录中的 `build-info.json`。若两端分别回滚，分别记录其产品版本和提交。

### 10.2 Nginx

```bash
sudo nginx -t
sudo systemctl status nginx
```

### 10.3 外部入口与 SPA

将 `data-asset.example` 替换为实际 DNS/hosts 中可解析的内网 hostname：

```bash
# 首页应返回 frontend/dist/index.html
curl --fail --silent --show-error -I http://data-asset.example/

# 业务 API 应返回 JSON，而不是 Nginx/SPA HTML
curl --fail --silent --show-error \
  -H 'Accept: application/json' \
  http://data-asset.example/api/assets/tables

# client-side route 直接访问/刷新不能返回 404
curl --fail --silent --show-error http://data-asset.example/assets > /dev/null
curl --fail --silent --show-error http://data-asset.example/indicators > /dev/null
curl --fail --silent --show-error http://data-asset.example/reports > /dev/null
```

HTTPS Production 将上述 `http://` 替换为 `https://`。最终至少确认：

```text
/                 → 前端 index
/api/assets/tables → FastAPI JSON
127.0.0.1:15099/healthz → fastapi runtime health JSON
```

然后在浏览器通过 HTTPS 登录，确认 session 在页面刷新和后续管理请求中保持。HTTP Demo 下不要把 Secure Cookie 登录失败误判为后端进程故障。

## 11. Recommended Deployment Sequence

全新单机部署按以下顺序执行：

1. 获取固定 release/tag/commit，准备安装目录、服务账号、Nginx 和数据库。
2. 复制并填写 `backend/.env.local` 与 `backend/configs/database.yaml`；生成 `APP_SECRET_KEY`。
3. 创建 `backend/.venv` 并安装 `backend/requirements.txt`；MySQL 按需安装可选依赖，GaussDB/DWS 按运行时 Java 版本选择对应 JDBC requirements（见[兼容矩阵](./backend/README.md#gaussdbdws-jdbc-compatibility-by-java-version)），并由部署方提供 JDBC 驱动。
4. 执行 `schema_migrate.py apply`，再执行 `status`/`verify`。
5. 执行 `create_admin.py` 创建管理员。
6. 通过服务器或构建机执行 `cd frontend && npm ci && npm run build`，确认 `frontend/dist/index.html`；或部署已验证的 `frontend/dist` artifact。
7. 安装并启用 systemd unit，确认 backend 监听 `127.0.0.1:15099`。
8. 安装 Nginx HTTP Demo 或 HTTPS Production 配置，执行 `nginx -t` 并 reload。
9. 按[验收命令](#10-verification)检查 systemd、`/healthz`、Nginx、首页、`/api` 和 SPA refresh。

## 12. 升级

正式升级使用固定 release/tag/commit，并保留数据库备份和回滚路径；不要把 `git pull main` 作为唯一生产升级契约：

```bash
cd /opt/data-asset-portal
git fetch --tags origin
git checkout <new-release-tag-or-commit>

sudo systemctl stop data-asset-portal
backend/.venv/bin/python -m pip install -r backend/requirements.txt
backend/.venv/bin/python backend/scripts/schema_migrate.py apply \
  --profile primary \
  --config /opt/data-asset-portal/backend/configs/database.yaml

cd frontend
npm ci
npm run build
test -f dist/index.html
cd ..

sudo systemctl start data-asset-portal
sudo nginx -t
sudo systemctl reload nginx
curl --fail --silent --show-error http://127.0.0.1:15099/healthz
```

如果前端由 CI/build machine 构建，则在停止服务前将该版本的 `frontend/dist` artifact 部署到服务器。升级后重新执行 API JSON、SPA refresh 和 HTTPS 登录验收。

## 13. Troubleshooting

### systemd 启动失败

```bash
sudo systemctl status data-asset-portal
journalctl -u data-asset-portal -n 200 --no-pager
```

优先检查 `.venv/bin/uvicorn` 是否存在、`WorkingDirectory`/`ExecStart` 是否为实际绝对路径、service 账号是否可读配置，以及 `APP_SECRET_KEY` 是否非空。不要把 `source .../activate` 写进 `ExecStart`。

### API 返回 502 或 HTML

先检查 loopback runtime：

```bash
curl --fail http://127.0.0.1:15099/healthz
```

然后检查 Nginx `location /api/` 与 `proxy_pass http://127.0.0.1:15099/api/;` 是否同时保留 `/api/`，并执行 `nginx -t`。前端收到 HTML 而不是 JSON 通常表示 `/api` 没有正确代理到 backend。

### SPA 刷新返回 404

确认 Nginx 的前端 location 包含：

```nginx
try_files $uri $uri/ /index.html;
```

同时确认 `root` 指向当前版本的 `frontend/dist`，且 `dist/index.html` 存在并可被 Nginx 读取。

### 登录后刷新丢失 session

如果入口是 HTTP，Production `Secure` Cookie 不会被浏览器发送。为正式内网部署配置企业 CA、内网 CA 或可信网关 HTTPS，并保持 `APP_ENV=production`；不要改成 `APP_ENV=development`。

### migration 或管理员初始化失败

确认 `ASSET_DB_CONFIG_PATH`、`ASSET_DB_PROFILE` 与 YAML 中 profile 名称一致，数据库 schema 已准备且 service/部署账号可访问。先执行 `status`/`verify`，不要跳过 baseline 一致性检查，也不要把真实密码写进命令行或日志。

## P1a 机器读取试点

仅适用于经批准的内网单主机或隔离测试环境。部署前核对 `ASSET_DB_PROFILE` 指向现存的文件 SQLite 目录，私有状态目录唯一、可锁，审计文件可持久写入。按[机器入口配置](docs/configuration.md#机器只读入口)启动专用 loopback 监听器并由部署管理员重新发行当前进程凭据。调用方限受信本机工作负载，或部署方另行批准的内网 TLS 终止代理。代理只转发两条授权路径，必须关闭 URL 查询串、Authorization 和正文的日志；公网 Demo 不配置该入口。目录锁只能检测共享该目录的第二个进程，部署方必须排除不同状态目录、容器、主机和副本同时服务同一 catalog 的拓扑。部署检查未通过时不启动。

回滚时先停止入口并排空请求，撤下私网转发，保留必要审计，销毁旧工作负载凭据。主 Web 入口无需迁移或数据库回退。数据库备份恢复、克隆、进程重启均须先停止旧进程；复核资产 ID 与字段归属，必要时更换 catalogId，重发凭据并激活。运行中替换 SQLite 文件、共享内存镜像或保留并行旧实例均不在支持范围。
