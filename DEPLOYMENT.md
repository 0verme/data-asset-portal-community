# 部署说明 · Deployment

本说明覆盖 Docker Compose 快速部署及 Linux 内网单机的非容器部署（FastAPI/Uvicorn、systemd、Nginx）。

| 目标 | 建议入口 |
| --- | --- |
| 自建空目录（容器） | [Docker Compose](#docker-compose)：生产构建前端、FastAPI 和持久化 PostgreSQL，不需要 RAG。 |
| 想先体验 | 运行 [`./scripts/demo.sh`](./scripts/demo.sh)，参见 [Community Demo 指南](docs/community-demo.md)。 |
| 内网单机生产部署 | 从[第 1 节](#1-部署架构)起顺序阅读。 |
| 升级 | 查看[第 12 节：升级](#12-升级)。 |
| 部署后验证 | 查看[第 10 节：Verification](#10-verification)。 |
| 遇到问题 | 查看[第 13 节：Troubleshooting](#13-troubleshooting)。 |

本地开发请参见 [DEVELOPMENT.md](./DEVELOPMENT.md)。

> 文中的 `/opt/data-asset-portal`、`dataasset`、`data-asset.example` 和证书路径均为示例，请按实际服务器替换。不要把真实密码、`APP_SECRET_KEY`、证书或 TLS private key 提交到仓库。

本文维护安装、升级和验证步骤。参阅[文档中心](./docs/README.md)、[配置指南](./docs/configuration.md)、[RBAC 权限指南](./docs/rbac/README.md)及 [API 契约](./docs/api-contract.md)。

## Docker Compose

在 Linux 或 macOS 使用 Docker Engine 28+、Docker Compose v2.24+ 和 OpenSSL。从包含 Compose 文件的固定 tag 或 commit 开始，在专用 checkout 根目录执行：

```bash
sh deploy/compose/init-secrets.sh
docker compose up -d --wait
docker compose exec backend dap-backend python -m backend.scripts.create_admin
```

打开 [http://127.0.0.1:8080](http://127.0.0.1:8080)；用 CLI 中创建的管理员登录，打开「数据仓库」查看表目录。请选择密码管理器生成的强密码。首次联网下载镜像和依赖；后续 `docker compose up -d` 不需要重建镜像。无演示账号或业务种子；普通目录和关键词搜索不需要 RAG 或模型服务。

- 使用 Docker 能访问的 checkout 路径（Docker Desktop/虚拟机需要共享该目录）。仅首次生成 `.env`（权限 `0600`）；它承载三个独立随机密钥。保管并安全备份，不要提交、打印或重复生成。Compose 将密钥注入为容器文件；不要分享 `docker compose config --environment` 的输出。已有 `.env` 时请使用专用 checkout，不要覆盖它。管理员密码仅在交互提示处输入。
- 仅 Web 发布到回环；如端口冲突，在 `.env` 中设 `DAP_HTTP_PORT=8081`。不要把本地 HTTP 配置暴露到网络。远程服务应通过同主机受控 HTTPS 网关转发至此端口，在 `.env` 设置 `DAP_APP_ENV=production` 以启用 Secure Cookie 和关闭交互式 OpenAPI 文档；仍禁止匿名目录访问。
- `docker compose ps` 检查三个服务是否 healthy；`curl -fsS http://127.0.0.1:8080/healthz` 检查同源 API。迁移失败查看 `docker compose logs backend`；DB 未就绪查看 `docker compose logs db`。后端启动前自动执行现有 `schema_migrate apply` 和 `verify`；同一数据库只运行一套部署，不并发迁移。
- `docker compose down` 停止但保留 PostgreSQL 和上传文件卷；**不要加 `-v`**。重新 `up` 应继续使用相同 Compose 项目名、同一组密钥和同一卷。

### 从空目录到首次同步

1. 在外部采集机按 [Lakehouse Toolkit 指南](https://github.com/0verme/lakehouse-toolkit/blob/2d4e83a5cea7dbc947febd09acd940ad71dfa1d6/docs/dev/dap_catalog.md) 配置 PostgreSQL 或 MySQL 源库的只读账号和授权范围。为每个来源准备独立配置，使用有 `metadata:write` 的门户账号。在本机采集时，`dap.url` 填 Web 根地址（默认 `http://127.0.0.1:8080`，不带 `/api`）。异机采集用受控的 HTTPS 地址。
2. 按[手工同步步骤](./examples/metadata_ingestion/systemd/README.md#先手工运行)依次运行 `check`、`preview`、`sync`。登录门户，按源表名搜索并打开详情，核对字段、类型与注释。源库无变化时再同步一次，确认没有新增或更新。
3. 仅在首次人工编辑表信息前，按[分类配置](./docs/metadata-ingestion.md#空库首次人工编辑前配置分类)准备本站的 `classification.sql`。标准 Compose 可在仓库根目录用以下命令执行，无需发布数据库端口。

   ```sh
   docker compose exec -T db sh -c 'PGPASSWORD="$(cat /run/secrets/dap_db_password)" exec psql -X -w -h db -U dap -d dap -v ON_ERROR_STOP=1 -f -' < classification.sql
   ```

4. **可选 AI**。快速启动后端固定 `AI_LLM_FORCE_DISABLED=true`。需要问答时，由运维在隔离网络中配置同版本、同门户库、同权限和公开目录策略的 AI 服务，由管理员在 AI 管理中录入模型密钥并按[配置指南](./docs/configuration.md)启用。不要暴露内部端口或并发执行迁移。外部检索另需获准的独立服务、[目录快照监听](#可选的目录快照监听)和 [运行索引核验](#external-运行索引核验与旧配置迁移)。同一目录使用同一 catalog ID。单主 PostgreSQL 的 v1 快照只含表和字段，暂不支持外部指标索引。Local 使用门户目录核实指标。文件型 SQLite 的 External 指标检索须分别完成普通问答和研发用途的审批。
5. 核对结果后再[配置定时同步](./examples/metadata_ingestion/systemd/README.md#交给-systemd)。定时器只更新目录。启用外部检索时，确认每轮同步完整后再取新快照、重建并核验索引。采集异常或权限变化时按[同步后核对](./examples/metadata_ingestion/systemd/README.md#同步后核对)处理。

### Compose 客户端地址与验证

Web 容器用连接来源覆盖传入的 `X-Forwarded-For` 和 `X-Real-IP`。后端仅在隔离的 Compose 网络接收请求，登录限流和操作审计使用 Web 传递的地址。不要发布后端端口或将不受信的容器接入本项目网络。

前置 HTTPS 网关必须覆盖客户端传来的地址头（例如在直接对外的 Nginx 使用 `proxy_set_header X-Real-IP $remote_addr;`）。仅当 Web 能独立识别这个网关的连接地址时，才在 Web 容器的 `/etc/nginx/conf.d/gateway.conf` 只读挂载以下配置，将示例地址替换为实际网关单个地址：

```text
set_real_ip_from 192.0.2.10;
real_ip_header X-Real-IP;
```

重建 Web 容器后，用两个不同的客户端验证登录审计中的来源并测试伪造请求头。若 Docker 转发把网关和其他客户端合并到同一来源，请先将网关接入专用隔离网络并限制入口，再启用上述配置。不要信任整段网段。缺少网关配置时记录的是直接连接方，多个用户可能共享限流。

可在独立测试机从源码根目录运行 `python3 deploy/compose/smoke.py`（Python 3.11+）。脚本使用随机项目名、临时凭据和回环端口，验证首次启动、审计、重建后持久性及错误密钥拒绝。结束时删除本次测试专用的容器、卷和构建镜像，不使用已有部署的环境文件。

### Compose 升级与回滚

以下适用于同一主机、同一项目名、同一 PostgreSQL 主版本；PostgreSQL 主版本升级另行迁移。先读目标版本说明，在隔离环境演练。记录当前 checkout 的 `git rev-parse HEAD`、`docker compose images`、`/build-info.json` 和 `/api/version`，保留旧 checkout 和旧镜像（不要清理或覆盖旧标签）。Compose 是本地源码构建：两端的 `productVersion` 表示 checkout 内三处一致的 npm 版本快照，不证明该提交已发布或等于 checkout 的 Git 标签；版本同步合并前，两者可能不同。构建不访问 `releases/latest`，也不接受环境覆盖版本。上下文不包含 Git，`buildSha` 为 `null`；请以实际 checkout SHA 和镜像 ID 核对升级及恢复目标。正式发行构建另见[版本说明](docs/release-versioning.md#构建和发布)。

1. 在新 checkout 准备目标 tag/commit，安全复制原 `.env`（如 `cp -p .env ../dap-next/.env`）。用原项目名（见 `docker compose ls`）设置 `COMPOSE_PROJECT_NAME`。在新 checkout 的 `.env` 中只更新非密钥配置，将 `DAP_BACKEND_IMAGE` 和 `DAP_WEB_IMAGE` 设为此项目和目标 commit 专用的两个新镜像标签，运行 `docker compose build backend web`。构建失败不影响原服务。
2. 阻止用户和自动化写入。在原 checkout 运行 `docker compose stop web backend`，确认写入停止。以相同项目名执行以下命令；备份路径须在源码之外的私有目录。任何命令失败都不要继续切换：

   ```bash
   umask 077
   backup=$(mktemp -d "$HOME/dap-backup.XXXXXXXX")
   docker compose exec -T db pg_dump -U postgres -Fc -d dap > "$backup/dap.dump"
   docker compose exec -T db pg_restore -l < "$backup/dap.dump" >/dev/null
   docker compose cp backend:/app/uploads "$backup/uploads"
   docker compose exec -T db psql -X -U postgres -d dap -c 'SELECT * FROM dap.alembic_version;'
   ```

3. 在新 checkout 用原项目名运行 `docker compose up -d --no-build --wait`。核对实际镜像与记录、前后端版本及迁移日志；登录后只读核对目录和数据。确认后才解除写入冻结。
4. 若切换失败，保持冻结并停止新 `web`、`backend`。库未变化时，在旧 checkout 用原配置和原镜像 `docker compose up -d --no-build --wait`。若库已变化，不要用旧代码处理新 ledger，也不要只换镜像。先保留失败态库，再从升级前快照恢复（下例假定 `dap_failed` 不存在；仍使用同一项目和 DB 服务）：

   ```bash
   docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d postgres \
     -c 'ALTER DATABASE dap RENAME TO dap_failed;' -c 'CREATE DATABASE dap OWNER dap;'
   docker compose exec -T db pg_restore -U postgres -d dap --single-transaction < "$backup/dap.dump"
   ```

   恢复成功后核对 ledger，再从旧 checkout 启动旧镜像，检查上传文件、健康、版本、登录和目录。若已恢复写入或上传目录有变化，先保存失败态文件及数据库并核对差异；不要未经核对就覆盖升级后的数据。恢复或验证失败则继续冻结。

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

按[数据库支持矩阵](./docs/database-support.md)选择方言，再填写 `primary` profile。使用文件型 SQLite 做隔离验证时，将 YAML 中的 `profiles.primary` 替换为[文件型 SQLite 示例](./docs/configuration.md#minimum-sqlite-remote-deployment)，并选服务账号可写的持久目录。服务型数据库按模板填地址、库名、schema 与认证信息。通过受控文件或 Secret 存储注入真实凭据。配置示例、DSN 和 JDBC 路径解析见[数据库配置](./docs/configuration.md#database-files-and-precedence)。

### 3.2 配置加载与环境变量优先级

ASGI、迁移和管理员创建 CLI 使用同一[环境加载顺序](./docs/configuration.md#环境文件加载顺序)。systemd 示例由应用读取环境文件，无需再配置 `EnvironmentFile`。限制配置文件访问权限并确认 service `User` 可读，例如：

```bash
# dataasset 是 systemd 示例中的 User；若改用其他账号，请替换它
sudo chown dataasset:dataasset backend/.env.local backend/configs/database.yaml
sudo chmod 600 backend/.env.local backend/configs/database.yaml
```

核对运行进程、迁移 CLI 与管理员创建 CLI 使用同一[数据库 profile](./docs/configuration.md#database-files-and-precedence)。

### 3.3 生产安全配置

正式部署使用 HTTPS 和生产安全设置。启动前核对[应用配置契约](./docs/configuration.md#application-configuration-contract)、[会话 Cookie](./docs/configuration.md#signed-session-contract)及 [OpenAPI 暴露策略](./docs/configuration.md#openapi-and-interactive-docs-exposure)。同源反代沿用 [Nginx 示例](#9-nginx)，并按[可信代理头条件](./docs/configuration.md#可信代理头)决定是否启用转发头信任；调整上传上限时同时核对应用、接入接口、Nginx 及外部网关。

### 3.4 匿名目录公开策略

部署前选择[公开目录策略](./docs/configuration.md#compatibility-inventory-145)。公网 Demo 应显式设为 `strict` 或 `disabled`，并按实际公开数据范围核验搜索、`matchedFields` 和导出。具体访问及脱敏规则见[公开目录契约](./docs/rbac/authenticated-read-model.md#explicit-anonymous-contract)。

### 3.5 Optional RAG Search Service (DAP HTTP client)

启用相关资产推荐或问答外部检索前，按[检索配置](./docs/configuration.md#ai-ask-retrieval-modes)核对服务地址与部署 Secret。在隔离环境检查 RAG 的健康、就绪状态及结果投影；外部 RAG 故障时还应验证普通关键词搜索可用。旧 Hybrid 配置迁移和回退见[运行索引核验](#external-运行索引核验与旧配置迁移)。

### 3.6 Optional single-turn AI asset Q&A

| Ask AI setting | Fresh database default | Owner |
| --- | --- | --- |
| DB `enabled` | `false` | System management → AI management |

先在隔离环境核验模型服务，再按[配置指南](./docs/configuration.md#optional-single-turn-ai-asset-qa)在 AI 管理保存参数和密钥。由旧版本升级时，执行[兼容迁移](./docs/configuration.md#upgrade-from-legacy-ai-environment-settings)。验证搜索、问答及所选检索模式；用[运行期限配置](./docs/configuration.md#effective-model-settings-and-emergency-stop)核对浏览器与反代的 SSE 超时。传输方式和兼容入口见 [API 契约](./docs/api-contract.md#统一搜索)。

### 3.7 API authentication boundary

按 [RBAC 权限指南](./docs/rbac/README.md)验收匿名目录和受保护操作。应用负责授权判断，反向代理负责传输与访问入口。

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

### 可选的目录快照监听

常规门户沿用上面的启动命令。需要向外部构建工作负载交付目录时，在相同 DAP 版本、
参数库及策略配置下，另启一个由 DAP 管理的进程。表字段快照支持已初始化的文件型 SQLite
和下述显式登记的 PostgreSQL 主库。内存 SQLite、MySQL、GaussDB/DWS 和未登记的
PostgreSQL 均拒绝装配。指标快照仍限文件型 SQLite。快照进程只注册签发、分页及
manifest，不需要浏览器会话密钥或外部 RAG 服务。

**PostgreSQL 准备。** 门户与监听进程必须直接连接同一受信单主实例。使用 UTF-8，
在相同 Profile 明确配置 `host`、`port`、`database`、`schema`、`user`，密码继续从
Secret 注入。定时采集示例中的 PostgreSQL / MySQL 指被采集的源库。
这里只配置存放门户目录的 PostgreSQL。不要使用 DSN、地址列表、代理、读写分离或故障转移入口。先完成迁移，
在已核实目标主库的运行环境中用门户账号读取当前实例指纹。显式注入当前的
`ASSET_DB_PROFILE`、`ASSET_DB_CONFIG_PATH` 和所需密码，使用相同网络路径，
在仓库根目录运行以下命令。

```sh
backend/.venv/bin/python -c 'from backend.app.db.catalog_capture import inspect_postgres_pin; from backend.app.db.facade import resolve_db_profile_name; print(inspect_postgres_pin(resolve_db_profile_name()))'
```

将核实过的 64 位十六进制输出作为带引号的 `catalog_snapshot_pin` 放入现有
`profiles.<当前名称>` 下，用同一份私有配置启动门户与监听。指纹只用于检测实例变化，
连接来源和传输可信性由部署方保证。普通门户无需此配置。检查失败时保持快照关闭，
不要自动重写指纹或扩大数据库权限。主库重启、迁移或重建表后，先停止监听并排空在途问答，
重新核实主库及权限，确认新指纹后再启动，重新验证索引。更换独立目录须换 catalog ID。
具体限制见[数据库支持](./docs/catalog-snapshot.md#一致性资源与数据库支持)。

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

### 启用受信指标候选

使用 `public_demo` 前先核对[重置与升级流程](deploy/demo/README.md#sqlite-指标身份保护)。指标登记绑定 SQLite 文件身份。普通全量重置和升级失败后的换库回退都会改变 inode。配置了 `metric_identity_dir` 或检测到指标登记对象时，演示部署脚本拒绝通用换库流程。须先安排[身份核验与恢复](docs/configuration.md#指标身份登记和恢复)，不能移除配置、触发器或控制目录来继续自动重置。

**启用边界**　[标准授权协议](docs/catalog-snapshot.md#指标标准授权协议)默认关闭，适用范围仅限已核验的固定模拟目录。采用[合成演示决策](docs/adr/004-standard-demo-indicators.md)时，维护者明确限定部署目标、目录、账号和用途，按[受管流程](deploy/demo/README.md#合成演示初始化)核对本次发布内容。原独立评审材料仅用于已按该流程登记的版本，不得从测试夹具或旧回执生成。旧部署的表字段认证不能用于指标检索。未满足条件时保持该集成关闭。

**兼容迁移顺序**

1. 盘点原 External 客户端、快照生产者及消费者、工作负载、已装回执和旧版退役记录。核对当前表字段服务、代次、迁移修订和恢复点。串行安排维护，排空指标流量，一致性备份原库、配置、控制目录和发布记录。不得将旧授权直接转换为新授权。
2. 先部署通过主干验证、支持新旧协议的应用和服务，暂不启用扩展。保持普通门户搜索、Local、表字段 v1 和旧 typed 兼容接口。原应用数据库无新增迁移。已有登记的演示库还须同步[在册维护脚本](deploy/demo/README.md#已登记的固定演示库)，只允许已验证的原位维护及同一数据库修订的代码更新。
3. 按[配置指南](docs/configuration.md#受信指标检索)准备受限的 `DAP_INDICATOR_SEARCH_DIR`。单机各进程共享持久目录，核对权限、容量、文件锁和重启后可读写性。不要放入站点、仓库或静态资源中。多主机间的撤销传播未经验证，不据此开放多实例服务。核对 `metric_identity_dir`、完整投影、模型版本和独立服务凭据。
4. 维护窗口内协调更新门户、专用快照监听与查询服务，为表字段导出、指标构建和查询回查分别登记叶证书。核对构建身份、固定目标、协议头协商和回调链路。版本不兼容时停止指标请求，不向旧版本降级重试。后台显式选择 External，在[指标授权与索引](docs/ai-indicator-development.md#确认标准授权)按真实业务账号和用途确认。使用独立的指标索引，按授权取得新快照并核实实际发布回执。
5. 核对 `GET /api/ai/status`、管理页、实际运行代次及授权版本。分别用获准账号执行普通指标问答和研发，检查来源、登记公式、引用跳转和完整 SSE。隔离验证未授权用途、同角色不同账号、游客、回调中断、撤权和错误代次。保留原始 `expiresAt`，真实跨过导出租约后再测两个用途，重启后再次核验。期间不重建、不重发、不延长租约。另做表字段回归。业务验收通过后才开放对应流量。

**失败和回退**

- 短暂断连时暂停受影响的请求，恢复在线核验后再试。发布失败或结果不明时保留双方记录与候选产物，先比对当前授权版本、代次、模型和回执。已停用的代次不能靠恢复旧值或重启重新开放。仍在有效范围内时可以重新构建并提交新回执。
- 撤回集成前先停用指标流量、在门户撤销业务授权，再撤销专用认证和停用受影响的服务。回退代码前验证目标版本支持同一授权协议及撤销历史，不能证明兼容时保持指标关闭。不要删除评审资料、标记或回放旧控制目录。恢复时重新核对身份、授权、两端版本与实际查询。
- 对数据库身份变化、授权记录不连续或写入失败保留现场，按[专用恢复说明](docs/configuration.md#指标身份登记和恢复)处理。禁止换库后沿用旧身份或把原始导出租约当作查询凭据。指标维护无需重建健康的表字段索引。External 检索失败不会静默回退 Local。

<a id="启用-hybrid-运行索引核验"></a>

### External 运行索引核验与旧配置迁移

**升级前**，盘点问答入口、客户端、离线基线与仍在处理请求的旧进程。受控保存部署版本和 `RAG_SEARCH_CONFIG / DEFAULT` 非活动行的原始 `ext_json`，保留原来缺省的字段。管理 GET 会归一化模式并隐藏已退役 Hybrid 解析为 Local 时的地址，不能替代原行备份。不得把备份、地址或凭据放入日志或仓库。

**切换时**，先排空旧 API 和 Worker，再整体升级后端和管理前端。新页面遇到仍返回 Hybrid 的旧服务只允许查看。旧客户端显式提交 Hybrid 会收到 422 和升级提示。GET 不改库，省略模式的更新保留原值。已明确的模式不变，缺省模式按开关推导。

- 旧 Hybrid 未启用时使用 Local。已启用时先检查原服务地址、页面凭据、当前账号授权和目录归属，按下列步骤核验运行索引。核验通过后可使用 External，失败或信息不足时管理页显示原因，问答不检索。管理员可修复后重试或主动选择 Local。普通门户可选推荐单独控制。
- 管理员确认保存时，启用的 External 需要再次核验。迁移到任一模式均保存 `requireIndexProof: true`。管理诊断不替代各提问人的逐次权限核验。
- 受控离线恢复工具按开关转换旧 Hybrid 基线并保留证明要求。覆盖仍为旧行的已启用配置时会保留旧标记，需在管理页完成在线核验和保存。

**启用核验**，以下步骤适用于启用的旧 Hybrid、已迁移的 External 和由管理员显式要求 `requireIndexProof: true` 的 External。普通 External 的原有配置不自动增加核验或取得额外授权。Local 独立部署不需要以下外部资源。

1. 门户、快照监听使用同一文件型 SQLite 或已登记的 PostgreSQL 主库、相同的公开目录策略和部署命名空间。在门户设置 `DAP_SNAPSHOT_CATALOG_ID`、`DAP_SNAPSHOT_WORKLOAD_ID`，分别与监听的 `--catalog-id`、`--workload-id` 一致。重置为另一独立目录时分配新的 catalog ID。替换数据库文件前排空并停止相关进程，再以一致的配置启动。
2. 由支持 `index-manifest-v2` 的检索服务从 mTLS 监听取得授权快照，构建、发布并核验运行索引。核对模型标识 `BAAI/bge-small-zh-v1.5`、512 维及 SHA-256 指纹。合成验证也支持 `hashing-feature-v1`。服务端须重开并校验模型与向量的实际匹配。
3. 在门户的 AI 管理中填写与 RAG 服务 `DAP_RAG_SERVICE_TOKEN` 配对的认证 Token。在「系统管理 → AI 管理」保存外部服务根 URL、启用外部服务并显式选择 External。跨主机使用受信 HTTPS。管理页可检查进程健康、ready、当前管理主体的一致性、运行代次、模型及覆盖数。
4. 门户对每题固定同一 `indexGeneration`。在 `rag-index-status/v1` 中要求 ready、published、consistent、完整覆盖（含真正的空集）。DAP 比较当前 catalog、workload、scope、projection、policyRevision、dataRevision、manifestHash 和分类型数量。使用 `If-Index-Generation` 搜索，并复核响应代次与当前目录。问答按返回顺序去重并核验类型化身份与父表。

**读取与并发边界。** 一次 capture 最多 2,048 个表和字段文档合计、4 MiB 投影数据、1.5 秒预算。每个执行进程最多并行两个核验 capture。计划、每个实际外部查询发出前及收到响应后各比较一次。普通表字段每题至多一次原问搜索，沿用原有来源证明上限，最多三次有界 capture。超限、过载、数据库不受支持或读取失败均会阻止该次外部检索。没有跨题或定时授权缓存。每次 capture 使用一致读，前后检查当前权限和数据库身份。SQLite 文件被替换或 PostgreSQL 实例指纹变化时，即使内容相同也会中止在途问答的外部检索。比较的效力以当次读取为界，并发提交在后续核验生效，已经发出的网络请求无法撤回。授权范围变化也会在向模型提供证据和返回答案前检查。

**排障。** 内容过期时从新快照 verify，必要时由服务端离线重建并重新发布。作用域或策略不匹配时核对两个部署标识、监听投影和当前账号授权。部分覆盖需要完整发布；同数量本身无法证明内容一致。来源未知时核对运行服务支持的证明版本及实际加载的索引。代次冲突时本次丢弃相应结果，下一题重新取状态。管理页仅提供读取诊断。切回 Local 即可停止问答外部调用。

**验收和回退。** 分别验证旧值读取、无管理员权限、旧客户端省略模式、明确选择两种模式、过期与代次冲突。确认无外部检索时没有问答搜索 POST。若只需停止外部问答，选 Local，另行确认推荐开关。回滚服务版本时，先停止流量、排空所有进程、核对期间配置更新，受控恢复原始行和原版本基线后再共同回滚后端与前端。旧版本可能拒绝新字段。不得只删除模式键或核验标志。按原版本复验目录、索引证明、权限与引用后再引流。数据库无新增列。

**跨仓复现。** 需要两个仓库、各自的 Python 环境、OpenSSL、离线 BGE 权重和可用回环端口。在 DAP 根目录指定 `LAB_TEST_SOURCE`（Lab checkout）、`LAB_TEST_PYTHON`（已安装 Lab models 和 HTTP 依赖）及 `LAB_TEST_BGE_MODEL`（权重目录），运行：

```bash
python -m unittest backend.tests.test_rag_index_verification backend.tests.test_ai_ask_hybrid
python -m unittest backend.tests.test_hybrid_cross_repo
```

第一组使用真实 SQLite 和 HTTP 契约替身。第二组建立临时 PKI，运行 DAP mTLS 监听、Lab BGE 构建及发布、真实 HTTP 查询与 DAP 单路 External 检索，默认答案生成使用替身。已获模型调用授权的隔离环境可配置既有 AI LLM 变量并设置 `LAB_TEST_REAL_LLM=1` 执行一次真实合成问答。CI 默认跳过需要本地模型权重的跨仓测试。

## 5. Database Migration

应用启动**不会自动执行 schema migration**。必须先完成配置、依赖安装和 migration，再创建管理员、启动服务。

参数字典职责隔离随前后端版本切换，无额外数据库 revision。部署前在隔离副本核对历史共享分类和原值摘要，切换时停止旧应用的写入口。见[对账与回退](./docs/parameter-dictionary.md#验证升级与回退)。

以本次部署的源码或发行包为准。用 `schema_migrate.py head` 查看包内目标 revision，用 `status`、`plan` 和 `verify` 核对目标库。历史 revision 及方言执行机制见 [Schema 与增量迁移](./backend/schema/README.md#初始化与增量执行)。

启用静态来源候选试点前，确认目标库已到含 `0024_reference_candidates` 的版本并通过验证，再由授权管理员[配置作用域](./docs/reference-candidates.md#启用试点)。回退应用时保留新增治理表与历史。DWS 的[目标环境验证条件](./docs/database-support.md#静态来源候选试点)也适用于此试点。

从 0024 升级到 0025 时，现有迁移命令增设字段映射辅助引用表。应用回退期间暂停辅助引用与物理资产解绑操作并保留增量表。[手工码表管理及回退](docs/manual-code-governance.md#字段映射引用与加工血缘)

从 0025 升级到 `0026_asset_field_lookup` 时，先在隔离副本核对现有字段索引和磁盘余量。维护窗口内执行迁移，复核同名冲突、重复应用和分页查询。回退应用保留新增索引。详见[资产字段查询索引](backend/schema/README.md#资产字段查询索引)。

升级到 `0027_governance_todos` 前，先在隔离库验证完整备份可以还原。执行 `apply` 和 `verify` 后检查「资产治理 → 治理待办」与[内置角色授权](docs/rbac/persistence-contract.md#seed-and-bootstrap)。原有自定义角色需要单独授权。已登记的菜单设置会保留。如已有自定义菜单使用 `governanceTodos`，请在升级前核对路径和用途，避免名称冲突。

回退应用时，先停止待办写入、记录并停用该菜单，再同时切回原版前后端。保留三张新增表、角色映射与迁移记录。旧版不识别新权限，回退期间暂停编辑相关角色，避免丢失映射。恢复新版时用新版 CLI 核验结构，复核权限与历史记录后恢复菜单设置。如需回退整个数据库，先核对备份时间点后的变更并在隔离库演练恢复。`db_to_init_sql.py` 的导出范围不含治理待办，不能用于完整恢复。

升级到 `0028_indicator_source_field` 前，检查 `p_indicator_source` 的[现有索引与复用条件](backend/schema/README.md#指标来源字段反查索引)、磁盘空间、锁等待风险和可恢复备份。先在隔离副本演练，维护窗口内执行迁移及核验，复查表详情中的失效字段引用。回退应用时保留索引与迁移记录。需回退整个数据库时，停写后使用已验证的备份，并核对备份之后的业务变更。

升级到 `0029_push_audit_capacity` 前，先用与原库版本匹配的 CLI 核验。旧 MySQL 未登记库先用原包执行 `baseline --dry-run`、确认匹配后登记，再用新包升级。新版 `verify` 会对照新版基线，迁移前报告的旧列容量差异须逐项核实。按[下游审计容量](backend/schema/README.md#下游审计容量)在恢复副本确认历史值、日志表重建空间、锁等待和包大小。MySQL 在维护窗口扩宽三列，重复执行迁移和核验后先发后端再发前端。验证只改系统名称时作业不变，旧整批保存仍保留全部作业、字段及审计。回退依次还原前端、后端，保留扩宽列与迁移记录。

升级到 `0030_catalog_write_capacity` 前，按[报表引用和指标写入容量](backend/schema/README.md#报表引用和指标写入容量)检查 MySQL 8 三张表和 PostgreSQL 早期增量建成的报表引用列。在恢复副本上验证数据、剩余空间和锁等待。升级后重复执行迁移与核验，抽查变更前后快照和操作日志。

只有应用可独立切换、启动不调用旧版迁移工具且副本读写验证通过时，才可保留宽列与账本单独回退应用。Compose 的 [backend 启动脚本](deploy/compose/backend.sh)会执行 `apply` 和 `verify`，仅支持到 `0029` 的旧镜像无法识别 `0030`，不可直接换回。按[Compose 升级与回滚](#compose-升级与回滚)核对升级后写入、演练整库恢复和配套版本切换。

升级到 `0031_health_reports` 前，停止写入并验证完整备份。按顺序运行 `status`、`plan`、`apply` 和 `verify`，再执行一次 `apply` 确认无待执行增量。检查原有待办和历史仍可读取。此迁移只增加[报告与跟踪结构](backend/schema/README.md#初始化与增量执行)，不授予机器写权限。生产与公网 Demo 保持机器写入关闭。

从 `0031` 回退时先停止服务，撤销机器写权限，单独保留当前数据库与相关授权、身份记录以备核对。旧版缺少新的资产绑定可见性检查，禁止让旧版应用连接已有机器待办的数据库。核对备份时间点后的更改，先在隔离库还原升级前的完整备份，使用原版 CLI 核验版本、结构、原有待办历史和角色授权，再让原版前后端连接经验证的副本。保留新版副本，不自动删除报告、待办或审计记录。

启用页面凭据前，先在隔离副本备份并验证数据库，按现有流程执行迁移至 `0033_ai_credentials`。旧的模型和 RAG 环境凭据不会被读取或自动导入。升级保留已存参数和开关，建议先关停服务，在 AI 管理中录入新凭据，保存、测试，再打开开关。对原本开着的服务，补齐凭据即可恢复调用。禁止新旧后端同时提供 AI 服务。所有进程须共享持久的 `APP_SECRET_KEY`，并确保根密钥与数据库分开保管，生产入口使用 HTTPS，代理不得记录配置请求体。回退应用前先停用两项服务，保留密文表，按旧版管理方式单独恢复密钥。详见[模型与检索凭据](docs/configuration.md#模型与检索凭据)。

升级到 `0032_account_activity` 前，先用原包核验现有库和可恢复备份。未登记的旧库先按原包的基线核对并登记。停写后按[账号活动与会话版本](backend/schema/README.md#账号活动与会话版本)用新版工具执行 `apply`、`verify`，确认 `p_account_activity` 和 `p_admin_user.session_version` 已就绪。切换所有后端实例后再恢复访问。旧实例不会检查会话版本，升级期间避免新旧实例同时处理请求。在隔离副本验证账号间收藏和通知互不可见、修改密码后旧会话失效、再次迁移后保留账号活动。

批量重置密码前须完成 `0032_account_activity` 升级。默认运行 `backend/scripts/reset_all_user_passwords.py` 仅预览账号数量，密码和会话保持不变。使用 `--apply` 确认重置后，所有受影响账号的旧会话都会失效。该脚本会将密码设为各自的用户名，仅适用于隔离测试环境。

从 `0032` 回退时保留个人记录与会话版本。回退到不识别会话版本的旧应用前，须在所有实例统一轮换 `APP_SECRET_KEY`，使旧签名会话失效，并要求重新登录。整库恢复时核对备份后发生的密码变更，避免重新启用已失效的密码。仅支持到 `0031` 的旧镜像无法识别 `0032` 账本，不可直接换回。若跨越 `0031` 回退，同时遵守上述机器待办与体检报告恢复要求。

升级到 `0034_upstream_interval` 前，停写并用原版工具在隔离副本核验可恢复的备份。未登记的旧库先用原版核对并登记基线。使用新版 CLI 按 `status`、`plan`、`apply`、`verify` 顺序执行，再次 `apply` 确认无待应用变更。核对[上游卸数计划](backend/schema/README.md#上游卸数计划)的历史时点与权限，然后配套切换前后端。所有后端都升级后再录入间隔规则。

回退到 0033 应用前先停止新版写入并保留完整升级后副本。旧后端无法识别间隔，写入可能重建固定时点。仅在不自动运行旧迁移工具、能暂停上游写入并已用副本验证时，才可保留新列和账本临时回退应用。此时旧界面看不到间隔时点。恢复旧版可写前须用新版明确将间隔转为已确认的固定时点，或对账后还原升级前的完整备份。Compose 等启动时执行迁移的旧版本必须走备份恢复路径，使用原包复核版本、时点和权限。切回新版时再次执行 `verify`。不要手工删列或回写版本号。

升级到 `0035_log_filters` 前，先在可恢复的隔离副本上用旧版核对数据、迁移账本和现有[日志索引](backend/schema/README.md#操作日志检索)。未登记的旧库按原版流程核验和登记。实测建索引耗时、临时与持久空间、锁等待和日志写入成本。MySQL 8 需核对该表的 InnoDB 页大小、行格式和字符集，确保两个 VARCHAR(512) 单列键均能完整建索引。utf8mb4 下每个键最长 2048 字节。在副本上插入满长多字节数据并确认可精确查找，容量不足应先解决存储限制，禁止截取前缀或缩短业务数据。DWS 按[目标库预检](backend/alembic/REAL_DWS_VALIDATION.md#0035_log_filters-preflight)验收。

安排停写窗口，用新版 CLI 依次运行 `status`、`plan`、`apply`、`verify`，再次 `apply` 确认无变更。中断后先检查已提交的 DDL 和账本，排除冲突再重跑。核对记录数和个人、全站的筛选与翻页，先升级后端再切换前端。回退应用时配套恢复前端和后端。可在验证旧应用兼容且不启动旧迁移器的前提下保留索引与新版账本。仅识别 0034 的旧迁移工具不能处理新版账本，启动时自动迁移的旧镜像要先停写、核对新增记录并恢复经验证的完整备份，用原版核验。不要手改账本或删除被采纳的已有索引。

升级到 `0036_lineage_clock` 前，暂停血缘发布并备份数据和账本。在隔离副本先用匹配的旧版核验。无账本旧库按原版完成基线登记。再用新工具依次运行 `status`、`plan`、`apply`、`verify`，复跑 `apply` 确认无待办。核对[状态索引与两处时间列](backend/schema/README.md#血缘发布时刻与活动快照)、索引空间、DDL 锁、既有快照和带微秒的证据配对。MySQL DDL 可能单独提交，失败时先查冲突和已落库对象。登记演示库沿用[独立维护流程](deploy/demo/README.md#已登记的固定演示库)。

结构到位后再切换应用、采集器和种子工具。回退应用前停止发布，保留新增对象和账本，避免旧版自动执行迁移。旧程序只读取原时间，核对会话时区及证据配对后再恢复写入。需要回退数据库时，在隔离副本验证备份恢复并对账升级后的写入。

在册演示库的日常更新继续要求同修订。从 0036 到 0039 的单次维护须先完成独立复审、隔离迁移和恢复演练，满足[在册库原位升级条件](deploy/demo/README.md#一次性核验已登记演示库从-0036-原位升级到-0039)后才可执行。

升级到 `0039_ref_source_page` 前，暂停新旧实例的写入和对账发布，用旧版工具核对可恢复备份、迁移账本和已确认记录。无账本旧库先按旧版登记。在隔离副本按 `status`、`plan`、`apply`、`verify` 顺序验证[配对索引与目录回填](backend/schema/README.md#静态来源目录和配对索引)。核对排序、冲突、已消失来源的历史和页外证据，检查首次回填耗时、存储空间和锁。MySQL 8 的三列配对键在 utf8mb4 下最长 2,560 字节，需确认 InnoDB 页大小和行格式支持完整键。DWS 先做[目标库验证](backend/alembic/REAL_DWS_VALIDATION.md#0037-to-0039-preflight)。确认重复执行无待办后再切换所有后端。

回退应用时先停写，保留新增对象、准入记录、审核历史和账本，避免旧版自动迁移。旧应用可能继续接收对账包。恢复新版前即使账本已最新，也要停写并重跑 `apply`、`verify` 以核对和恢复候选目录。回退整库或 Compose 部署遵循上述备份恢复流程，先对账升级后的写入和审核历史。

### 5.1 Fresh database

`schema_migrate.py apply` 按对应 profile 初始化 Schema，执行该方言的增量路径至当前 head，再初始化平台 RBAC 与默认菜单。生产 PostgreSQL 示例：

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

本地演示管理员由 Community Demo seed 创建，见[演示账号](./docs/community-demo.md#demo-account)。正式部署使用[管理员初始化](#6-admin-initialization)。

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

# 固定版本和三处 npm 快照须一致。可选 DAP_RELEASE_TAG 只能传入相同版本。
# 源码归档或自建镜像的构建上下文缺少 .git 时，可同时 export DAP_BUILD_SHA 为完整提交。
npm run build

test -f dist/index.html
cat dist/build-info.json
```

三个 Viewer 依赖统一使用 npm 官方 1.6.0 发布产物，项目锁文件记录下载地址和 SHA-512。内网可通过 npm 镜像代理公共 Registry，配置默认源及 `@lineage-viewer` 的源，让无 scope 核心与两个封装均可获取。认证信息由构建环境注入。镜像须保留原 tarball 字节。

离线交付时，在相同操作系统、CPU 架构和 Node/npm 环境运行 `npm ci --include=dev --cache /path/to/dap-cache`。随源码交付完整缓存、锁文件、frontend/release.json 和经核验的交付记录。在离线机运行 `npm ci --offline --include=dev --cache /path/to/dap-cache`，再执行 `npm run build`。构建模式默认为 Remote。[版本与离线构建约定](docs/release-versioning.md)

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

示例 [`deploy/nginx/data-asset-portal.conf.example`](./deploy/nginx/data-asset-portal.conf.example) 的第一个 server block 是 HTTP Demo 配置。按以下命令复制，在 `sudoedit` 步骤替换 `server_name` 和 `root`。Nginx 直接接收客户端请求时，同时将复制文件中各代理位置的 `X-Forwarded-For` 改为下方写法，再运行 `nginx -t` 与 reload。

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
    proxy_set_header X-Forwarded-For $remote_addr;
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
4. 保留相同的 SPA fallback、`/api/` proxy 和 `X-Forwarded-Proto`。若 Nginx 直接接收客户端请求，在复制的配置中将每个代理位置的 `X-Forwarded-For` 改为 `proxy_set_header X-Forwarded-For $remote_addr;`，使其覆盖客户端传入的值；
5. 执行 `nginx -t` 后再 reload。

HTTPS Production 保持 `APP_ENV=production`。以下示例假定 Nginx 与后端同机、客户端无法绕过 Nginx，且已按上一步覆盖转发地址。其他拓扑按[可信代理头条件](./docs/configuration.md#可信代理头)配置。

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

### 首页推荐兼容回滚

若保留已应用 `0022_portal_examples` 的数据库，又要回滚到尚未区分研发推荐分组的旧首页版本，先用当前后台的首页推荐配置停用指标研发推荐。旧首页可能把仍启用的研发示例显示为普通热门词。回滚后检查首页展示与问答入口。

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

接口与浏览器 API 使用独立入口。操作与响应见[机器只读契约](./docs/api-contract.md#机器只读契约-p1a)。仅适用于经批准的内网单主机或隔离测试环境。部署前核对 `ASSET_DB_PROFILE` 指向现存的文件 SQLite 目录，私有状态目录唯一、可锁，审计文件可持久写入。按[机器入口配置](docs/configuration.md#机器只读入口)启动专用 loopback 监听器并由部署管理员重新发行当前进程凭据。调用方限受信本机工作负载，或部署方另行批准的内网 TLS 终止代理。代理只转发经过部署审批的机器路径，必须关闭 URL 查询串、Authorization 和正文的日志；公网 Demo 不配置该入口。目录锁只能检测共享该目录的第二个进程，部署方必须排除不同状态目录、容器、主机和副本同时服务同一 catalog 的拓扑。部署检查未通过时不启动。

上述 loopback 配置只适用于直接 REST 客户端。升级可选 MCP 适配器时，先退出旧客户端并移除 `DAP_MCP_PORT`；按[专用实例准入](docs/configuration.md#可选-mcp-子进程)由受信管理器预留本地 Unix socket、传递监听 FD，并在独立工作负载身份下启动 stdio 客户端。不能把原 TCP 监听器当作 MCP 的备用地址。

回滚时先停止入口并排空请求，撤下私网转发，保留必要审计，销毁旧工作负载凭据。主 Web 入口无需迁移或数据库回退。数据库备份恢复、克隆、进程重启均须先停止旧进程；复核资产 ID 与字段归属，必要时更换 catalogId，重发凭据并激活。运行中替换 SQLite 文件、共享内存镜像或保留并行旧实例均不在支持范围。


文件 SQLite 的机器指标身份登记与恢复使用独立控制目录。启用前完成目录迁移，恢复前停止写入并核对身份连续性。 [指标身份登记和恢复](docs/configuration.md#指标身份登记和恢复)

文件 SQLite 的机器表级血缘需要预先安装 ACTIVE 索引并审核快照、根和正式事实。 [表级血缘审批](docs/configuration.md#表级血缘审批)

### 隔离业务投影

仅用于批准后的隔离验证，默认关闭。先备份数据库和独立控制目录，确认文件型 SQLite 已按[机器只读入口](docs/configuration.md#机器只读入口)完成稳定身份登记。停止写入，在所选配置上运行 `python -m backend.app.db.business_identity --catalog-id "$CATALOG_ID" --type report`。这一步仅为报表建立 UUID 对应表和写入触发器，不授权任何资产。普通门户无需运行此命令。

根据[业务投影审批](docs/configuration.md#业务投影审批)核准范围。另起专用 `python -m backend.asgi` 实例，沿用[证书及账号参数](docs/catalog-snapshot.md)，指定 `--projection workload --business-directory "$BUSINESS_DIRECTORY"`，不混用指标策略或原有证书。确认专属端口、禁止代理转发、有效期至多 300 秒，核对新实例不签发表字段 grant。发布前重开隔离索引并在线确认。

停用时先封禁消费端，再停此监听器、撤回凭据和回执。保留身份账本、写入触发器和退役记录。写入端继续使用带身份控制目录的 DAP SQLite 适配器。不能证明历史连续性的数据库恢复需隔离停用，切换至新目录身份并重新审批。不得以旧投影或旧目录覆盖当前记录。

如需在门户独立试用，请先核准[业务问答审批](docs/configuration.md#业务问答审批)。将 `DAP_BUSINESS_SEARCH_DIR` 设为与交付端相同的私有持久目录，开启已审批的 External 与问答服务。用登记主体检查引用，另以未授权主体验证拒绝。停用时先关闭该服务分区，再移除环境变量并重启问答进程。每次点击要求当前有效回执，停用后不可用。已退役的回执不能重新启用。若重新发布时投影审批、授权范围、身份和内容均未变化，旧链接可在新回执下重新核验同一条登记。


#### API 分区

按相同前提停写备份，在文件型 SQLite 配置上执行 `python -m backend.app.db.business_identity --catalog-id "$CATALOG_ID" --type api`。该命令在同一事务中登记 API 和所属业务系统的稳定身份。未登记的普通门户不需要执行。依据[逐值审批](docs/configuration.md#业务投影审批)核准双方身份，在另一独立端口与专用证书的监听进程显式设置 `--business-directory "$BUSINESS_DIRECTORY" --business-type api`。只给出目录时保留报表类型。单一监听器不能交付其他类型。

验收先确认父系统启用、跨类型请求被拒和原实例在线确认成功，再核准独立索引及问答回执。若需回退，先封禁 API 分区并停用其凭据和回执，再停监听器。报表与表字段仍使用各自原入口。保留两套身份账本、触发器与停用记录，维护进程须能使用已登记的 SQLite 写入适配器。

### 词根分区

按[隔离业务投影](#隔离业务投影)的前提停写备份后，在同一文件型 SQLite 实例执行 `python -m backend.app.db.business_identity --catalog-id "$CATALOG_ID" --type root`。核对[词根审批](docs/configuration.md#业务投影审批)后，使用独立的端口、证书和工作负载配置启动监听器，指定 `--business-directory "$BUSINESS_DIRECTORY" --business-type root`。仅此实例交付词根。

用经批准的缩写和中文含义测试。未批准释义时不应得到释义引用。撤回前先停用词根检索分区，再撤下监听器和问答回执。回退前保留身份及退役记录，其他类型的凭据不可替代词根审批。

### 手工码值表分区

按[隔离业务投影](#隔离业务投影)要求停写备份，再执行 `python -m backend.app.db.business_identity --catalog-id "$CATALOG_ID" --type code_table`。在私有目录逐项[审批表头](docs/configuration.md#业务投影审批)，设置独立证书、端口和 `--business-directory "$BUSINESS_DIRECTORY" --business-type code_table`。未启用的普通门户、PostgreSQL 和匿名用户不具备该能力。

验收时按名称和编码定位，另查具体码值以确认无回答依据。回退先停用分区，再撤下问答回执、凭据和投影监听器，保留身份及退役账本。表头采用物理删除，旧编码与主键即使同时重用也须按新 UUID 重新审批。
