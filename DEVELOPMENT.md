# 开发指南 · Development

面向本地开发与联调的说明。生产部署请参见 [DEPLOYMENT.md](./DEPLOYMENT.md)。

## 环境要求

- **Node.js** 22.13+ —— 前端 Vite 开发与构建（`lineage-viewer` workspace 要求 `>=22.13.0`，推荐 Node 24）
- **npm** 10+ —— 安装前端依赖（npm workspaces 需要）
- **Python** 3.10+ —— 运行 FastAPI Native runtime
- **PostgreSQL** 或 **GaussDB / DWS** —— Community/完整部署的 remote 联调按 profile 选择
- **MySQL 8.0** —— 通过独立 PyMySQL 依赖和 profile 进行数据库契约验证
- **SQLite** —— Community/local 隔离运行与一键 Demo，Python 标准库已提供驱动

前端依赖定义在 `frontend/package.json`（`lineage-viewer`、`@lineage-viewer/react`、
`@lineage-viewer/domain-adapter` 为仓库内 npm workspaces，源码在 `frontend/packages/`，
不依赖公共 npm registry 上的同名包），后端依赖定义在 `backend/requirements.txt`。

## 安装依赖

### 前端

```bash
cd frontend
npm ci
```

> 三个 lineage package 是仓库内置的 npm workspace（`frontend/packages/`），
> `npm ci` 会从本地源码链接它们，无需也不可能从 npm registry 安装。

#### Lineage workspace source / artifact policy

三个 workspace 的 `src/`、配置、文档和示例是 Git source of truth；`dist/` 是由 package
build 生成的 runtime/type/release output，不是 checkout 的输入。为避免 source/artifact drift，
三个 `dist/` 目录不提交，由显式、按依赖顺序的脚本重建：

```bash
cd frontend
npm run build:lineage       # lineage-viewer -> domain-adapter -> react
npm run typecheck:lineage
npm test
npm run build  # build:lineage + root frontend production build
npm run verify:lineage-packages
```

生产构建缺省使用 Remote，开发服务器缺省使用 Mock。显式静态 Mock 构建同时需要 `VITE_API_MODE=mock` 和 `DAP_STATIC_MOCK_BUILD=1`。生产构建拒绝空值和未知模式。
PowerShell 同样可直接执行 `npm run build`。
本地演示继续使用 `VITE_API_MODE=mock` 的开发服务器，不生成 Mock 发布包。

前端版本在 Vite 启动/构建时从 GitHub 最新稳定 Release 解析，API 不可用时会明确报错而不回退到固定版本。需要模拟版本时，可显式设置 `DAP_RELEASE_TAG=v0.2.6`；该覆盖仅用于本次本地验证，不会修改 npm 包版本。实际提交可在生产包的 `build-info.json` 及后端 `/api/version` 核对。完整规则见[产品版本与构建追溯](./docs/release-versioning.md)。

| Artifact | Repository policy | Producer / consumer |
|---|---|---|
| `src/`、TypeScript/TSX source、配置、docs/examples | `KEEP` | 人工维护；workspace build、typecheck 和 frontend 消费 |
| `dist/*.js`、`dist/*.d.ts`、Vite hashed bundles | `IGNORE` | package build 生成；root frontend 和 npm pack 在 build 后消费 |
| `dist/*.map` | `IGNORE` | Vite/TypeScript 生成；不进入 Git，随 `files: ["dist"]` 作为 release 调试 artifact 保留在 npm package |
| npm `.tgz` tarball | `RELEASE ONLY` | `npm pack` / `npm publish` 临时生成；不提交、不部署到 frontend repository |

`package.json` 的 `main`、`module`、`types`、`exports` 继续指向 `dist/`，`files` 继续把
`dist/` 放入 npm package。因此 `npm ci` 后必须先运行 Lineage build，不能把 workspace
symlink 的存在误认为 runtime output 已经存在。当前仓库没有 npm publish 自动化；发布前从
干净 checkout 执行上述 build、typecheck、verify，再在各 package 目录运行
`npm pack --dry-run` 或按发布流程 `npm publish`。生产 frontend 的 source-map 配置不因本策略改变。

旧 checkout 若依赖已提交的 `dist/`，迁移方式为：

```text
npm ci -> npm run build:lineage -> npm run build / npm run verify:lineage-packages
```

回滚不需要数据迁移：revert 本策略 commit 即可恢复原先的 tracked `dist/`，或在隔离分支
重新生成并恢复需要的 release artifact。

### 后端

```bash
python -m venv backend/.venv
# Windows PowerShell: .\backend\.venv\Scripts\Activate.ps1
source backend/.venv/bin/activate
pip install -r backend/requirements.txt
```

## 本地启动

### 分开启动

从仓库根目录运行：

```bash
# 前端（Vite 开发服务器）
npm --prefix frontend run dev

# 后端（FastAPI Native）
python -m uvicorn backend.asgi:app --host 127.0.0.1 --port 15099
```

`backend/asgi.py` 是唯一开发与生产共用的 FastAPI Native ASGI entrypoint。`python backend/run.py` 已退休，不再提供 Flask development/WSGI runtime。

> **端口约定**：后端固定使用 **15099** 端口，绝不自动切换到 5001/5002。
> 下面的写日志脚本会在启动前自动检测 15099 是否被占用，若被占用则找出 PID 并结束该进程，
> 再以 15099 端口启动。直接启动 Uvicorn 不会自动清理端口，请优先使用脚本启动。

### 写日志启动（自动清理 15099 端口）

前后端均提供后台运行并写日志到 `logs/` 的脚本：

```powershell
# Windows（PowerShell）
# 前端
powershell -ExecutionPolicy Bypass -File .\frontend\scripts\dev-frontend.ps1
# 后端（启动前自动结束占用 15099 端口的进程）
powershell -ExecutionPolicy Bypass -File .\backend\scripts\dev-backend.ps1
```

```bash
# Mac / Linux
# 后端（启动前自动结束占用 15099 端口的进程）
bash backend/scripts/dev-backend.sh
```

也可通过 npm 脚本启动后端：

```bash
# Windows
npm --prefix frontend run dev:backend
# Mac / Linux
npm --prefix frontend run dev:backend:sh
```

#### 端口清理实现说明

- **Windows**：`Get-NetTCPConnection -LocalPort 15099 -State Listen` 取得占用进程 PID，
  `Stop-Process -Force` 结束（旧系统回退 `netstat -ano`）。
- **Mac / Linux**：`lsof -nP -iTCP:15099 -sTCP:LISTEN -t` 取得 PID，`kill -9` 结束
  （无 `lsof` 时回退 `fuser 15099/tcp`）。

### 统一启动（Windows）

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\dev-all.ps1
```

## Mock / Remote 切换

前端数据来源与认证方式只有一个开关 `VITE_API_MODE`；后端始终由唯一的 FastAPI/Uvicorn runtime 连接数据库。

### 只看前端页面（mock）

适合 UI 调整或无后端场景：前端读内置 mock 数据 + 演示登录（公开凭据 `admin` / `123456`，仅 mock 模式生效）。

```env
# frontend/.env.local
VITE_API_MODE=mock
```

### 前端联调后端接口（remote）

前端调后端真实数据 + 真实登录；后端需配好 `backend/configs/database.yaml` 的 profile。

```env
# frontend/.env.local
VITE_API_MODE=remote
VITE_API_BASE_URL=/api
# 后端固定 15099，请勿改成 5001/5002
VITE_BACKEND_URL=http://localhost:15099
```

```env
# backend/.env.local
ASSET_DB_PROFILE=primary
APP_SECRET_KEY=<generate-a-strong-random-value>
# Explicit local-development setting: permits HTTP session cookies locally.
APP_ENV=development
PUBLIC_CATALOG_PROFILE=internal
PUBLIC_CATALOG_EXPORT_ENABLED=false
# Vite uses a same-origin /api proxy by default, so normally leave this unset.
# APP_CORS_ORIGINS=http://localhost:5173
```

### 后端安全运行时配置

- `APP_DEBUG` 默认关闭；仅 `1`、`true`、`yes`、`on`（忽略大小写和首尾空格）会启用它。不要在共享或生产环境设置它。
- `APP_SECRET_KEY` 在所有环境均为必填项；缺失、空字符串或纯空白会使应用在启动时失败。用密码管理器或部署平台的 secret store 保存它，不要提交到仓库、写入日志，或把真实值粘贴进命令历史。可在受控终端本地生成候选值：`python -c "import secrets; print(secrets.token_urlsafe(32))"`，然后直接保存到 secret store / `.env.local`。
- `POST /api/auth/login` 将无效凭据与认证数据源故障分开处理：无效凭据返回 `401/INVALID_CREDENTIALS`；数据库配置、连接、查询或最后登录时间写入故障返回 `503` 及对应 `AUTH_*` 错误码。非生产排查可显式设置 `APP_ENV=development` 与 `APP_DEBUG=true` 获取受控的故障分类和排查提示；生产响应不会返回 SQL、DSN、密码或 traceback，服务端日志记录脱敏原因。
- `APP_ENV` 默认为安全的生产行为：Cookie 使用 `Secure=True`。本地 HTTP 联调必须显式设置 `APP_ENV=development`，此时 `Secure=False`；`HttpOnly=True` 与 `SameSite=Lax` 始终保留。
- `backend/asgi.py` 运行纯 FastAPI Native backend；Auth 使用 application-owned signed-session cookie，新格式写入、旧格式在有限窗口内只读迁移，仓库已有模块 routes 默认注册，数据库/驱动/外部依赖 readiness 通过 error contract 表达。应用配置只读取 `APP_*` 名称；旧 `FLASK_*` 名称已移除。
- Nginx + Vite 的 `/api` 反代是同源部署，不需要 CORS。只有前端和 API 确实处于不同来源时，才设置 `APP_CORS_ORIGINS`，使用逗号分隔的完整来源，例如 `https://portal.example.com,https://admin.example.com`；空项会忽略，未配置时不发送跨域允许头，绝不使用 `*`。

### Public Catalog + Authenticated Management

Remote API 的普通业务目录 GET 支持匿名浏览：资产、字段/DDL、映射、血缘、词根、指标、报表、API 资产、码值表、上/下游目录、菜单、门户统计和统一搜索返回 `200`，并在需要时执行公开响应脱敏。普通登录用户继续获得现有业务能力，不因本模型自动新增写权限。

写操作、管理 API 和敏感读取继续使用现有 RBAC `require_permission(...)`；匿名访问这些接口返回 `401`，已有身份但缺少授权返回 `403`。系统用户/角色/参数、操作日志、Metadata ingestion、上/下游 `admin-detail` 以及连接/凭据字段不属于公开目录。

`/api/auth/me` 未登录仍返回 `401`，这是正常的身份探测结果。前端将其转换为 anonymous 状态，然后继续加载公开菜单、统计、搜索和业务模块，而不是停止应用数据加载。完整清单见 [Public Catalog + Authenticated Management](./docs/rbac/authenticated-read-model.md)。

匿名目录策略由后端统一配置：`PUBLIC_CATALOG_PROFILE=internal`（默认）面向企业内网，允许匿名查看和搜索安全的连接定位元数据（host、port、database、schema 及去除凭据后的 JDBC endpoint）与业务负责人/维护人姓名；`strict` 适合公网 Demo，隐藏连接定位元数据与人员身份，且这些字段不参与匿名搜索；`disabled` 由后端拒绝匿名业务目录 API 与匿名搜索并隐藏匿名菜单。可展示字段与可搜索字段（含 `/api/search`、`/api/upstreams/systems?keyword=` 和 `matchedFields`）共用同一 profile 策略，避免搜索侧信道。`PUBLIC_CATALOG_EXPORT_ENABLED=false` 默认关闭匿名批量导出。永久敏感字段（凭据、数据库账号、token/secret/credential、内部路径和诊断信息等）不会因为 profile 改变而公开。非法 profile 会明确阻止应用启动。

### FastAPI 开发文档

本地后端显式设置 `APP_ENV=development` 后，FastAPI 的开发文档端点可用：

- Swagger UI：`http://127.0.0.1:15099/docs`
- ReDoc：`http://127.0.0.1:15099/redoc`
- OpenAPI JSON：`http://127.0.0.1:15099/openapi.json`

`APP_ENV` 未设置或不是 `development` 时，这些 HTTP 端点默认关闭；这不影响应用内部通过 `app.openapi()` 生成 schema。

## 环境文件加载顺序

进程已注入的环境变量优先；对于进程环境中未设置的变量，后端依次加载以下文件（后者覆盖前者）：

1. 根目录 `.env`
2. 根目录 `.env.local`
3. `backend/.env`
4. `backend/.env.local`

> 复制 `frontend/.env.example` 为 `frontend/.env.local` 作为起点；不要提交本地 `.env.local`。

## 数据库配置

配置文件查找优先级：

1. `ASSET_DB_CONFIG_PATH`（环境变量指向的路径）
2. `backend/configs/database.yaml`

相关文件：

- `backend/configs/database.yaml`
- `backend/configs/database.example.yaml`
- `backend/configs/database.community.yaml`（Community/local 示例）

完整版开发使用 `postgres`、`mysql` 或 `gaussdb` profile。Community/local 隔离运行可通过 `ASSET_DB_CONFIG_PATH=backend/configs/database.community.yaml`（或 CLI `--config backend/configs/database.community.yaml`）配合 `ASSET_DB_PROFILE=community_sqlite`（或 `community_postgres`、`community_mysql`）使用。Cloudflare D1 不在支持范围内。

## 数据库初始化

**Community/local 的唯一官方初始化路径 = baseline + Alembic + demo seed**（部署契约由
`backend/schema` 四方言 versioned baseline 与 `backend/alembic` immutable forward revisions 共同组成；runtime `tables.py` 不是完整 physical schema，详见 [ADR-002](./docs/adr/002-schema-canonical-source.md)）：

```bash
# SQLite 本地 / Community Demo
python backend/scripts/schema_migrate.py apply --profile community_sqlite --config backend/configs/database.community.yaml
python demo/seed_sqlite.py --database <absolute-local-path>/community.db

# PostgreSQL Community 部署
python backend/scripts/schema_migrate.py apply --profile community_postgres --config backend/configs/database.community.yaml
python demo/seed_postgres.py --dialect postgres --schema dap
```

MySQL 8.0 先执行 `pip install -r backend/requirements-mysql.txt`，再使用 `community_mysql` profile 执行 `schema_migrate.py apply`；真实 CRUD、分页、唯一约束、中文/emoji、NULL 和 rollback 由 CI MySQL 8 integration job 验证。既有数据库先 `verify`，只有与 baseline 契约一致时才允许 `baseline` stamp；后续结构变更只走 Alembic forward revision。

GaussDB / DWS 只有 `backend/schema/dws.sql` 方言 baseline 与离线结构校验
（`schema_migrate.py verify --offline --dialect dws`），**没有在线 CI 实例与端到端回归**，
因此其公开等级是 `Compatible` 而不是 `Verified`。部署前请按目标环境自行完成验证，
详见 [数据库支持矩阵](./docs/database-support.md)。

### 方言参考 / external dependency 路径

`docs/pg/` 与 `docs/dws/` 是 PostgreSQL、GaussDB/DWS 的方言参考、历史兼容 DDL 和 external integration 说明，不是隐藏仓库模块的产品边界，也不是 local 新库的默认入口。需要 vendor-specific DDL 或 external storage/collector 时，确认 profile、依赖和目标数据库后再按 SQL 文件说明执行。

所有仓库模块的 runtime/schema/seed 默认 contract 已统一；血缘与其他 DAP 元数据共用同一个 `ASSET_DB_PROFILE`（含其物理 Schema），不再有 `LINEAGE_DB_PROFILE`、`LINEAGE_STORAGE_MODE` 或开发/测试环境的受控 POC 回退。配置缺失/无效返回 `LINEAGE_CONFIGURATION_ERROR`，库不可达或缺表返回 `LINEAGE_DATA_SOURCE_ERROR`，没有 ACTIVE 快照则返回 `no_active_snapshot` 空状态。实例菜单可见性仍由 `p_menu.status` 管理。

> 🚫 仓库不再包含整库快照（`app-*-init-data.sql` 与 `docs/*/sample/*.sql` 已从公开树移除）。
> 需要 SQL 形式演示数据时用 `python demo/generate_demo_sql.py` 从安全演示源生成。
> Community seed 会创建 `admin` 演示管理员；手动 full/extension 建库时需按目标部署自行准备管理员数据。

## 测试与质量检查

### 本地发布检查（与 CI 同一套命令）

仓库提供与 CI 对齐的本地检查脚本，提交 / 发版前建议运行：

```bash
# 快速检查：Public Data Guard + 后端单元测试 + migration offline verify + packaging + 前端 lint/typecheck/测试
python scripts/release_check.py fast

# 完整检查：fast + SQLite fresh 迁移/seed/重复 apply + 前端 npm ci/lint/build/audit
# 如需 PostgreSQL 集成（16 个 integration 测试）再设置：
#   TEST_DATABASE_PROFILE=<profile> TEST_DATABASE_CONFIG_PATH=<config>
python scripts/release_check.py full
```

> 注意：本地机器若全局设置了 `NODE_ENV=production`，`release_check.py` 会自动净化 npm 环境；
> 手动跑 `npm ci` 时请自行确认没有 `NODE_ENV=production` 污染（否则 devDependencies 会被跳过）。

### Runtime 与 Adapter focused tests

以下命令使用仓库中已有测试，不改变 API 行为：

```bash
python -m unittest backend.tests.test_p5_runtime
python -m unittest backend.tests.test_api_contracts
python -m unittest discover -s backend/tests
```

`test_p5_runtime.py` 覆盖 FastAPI Native startup、scope gate、session migration、CORS、security headers 与 `/healthz`；native contract tests 覆盖 API wire format 与 authorization。`test_api_contracts.py` 验证框架中立的 Pydantic API Contract。

### CI（GitHub Actions）

`.github/workflows/ci.yml` 在 `pull_request` 与 `main` 推送时运行：

1. **Repository Guard** —— `python demo/validate_demo_data.py --strict`（BLOCKER / SUSPICIOUS 必须为 0；INFO 是通用行业词汇提示，不阻断）、二进制 / dump / 环境文件检查、workflow YAML 自检；
2. **Backend / Python 3.11 + 3.13** —— `python -m unittest discover -s backend/tests` + baseline offline verify（sqlite / postgresql / mysql / dws）+ packaging contract tests；
3. **PostgreSQL Integration（PG 16 service）** —— fresh migration → seed → integration tests（16 个不再 skip）→ repeat apply no-op → 当前 Community 表物理边界检查；
4. **MySQL 8 Integration** —— fresh baseline → verify → SQLAlchemy Core CRUD / pagination / uniqueness / Unicode / NULL / rollback → repeat apply no-op；
5. **Frontend / Node 22 + 24** —— `npm ci` → `npm run lint` → `npm test` → `npm run build` → `npm audit --audit-level=high`；
6. **Community Migration（SQLite）** —— fresh apply → verify → plan → seed → repeat apply no-op → 当前 Community 表物理边界检查。

CI 权限为只读、仅用 GitHub 官方 Actions、无生产连接。

### 数据库集成测试

PostgreSQL integration 测试（16 个）通过 `TEST_DATABASE_PROFILE` + `TEST_DATABASE_CONFIG_PATH`
环境变量启用（详见 `backend/tests/db_test_support.py`），指向**专用隔离测试库**，
绝不使用默认 `database.yaml` 或生产库。未设置时这些测试自动 skip。

## 开发期常用脚本

| 脚本 | 作用 |
| --- | --- |
| `scripts/dev-all.ps1` | 统一启动前后端 |
| `frontend/scripts/dev-frontend.ps1` | 前端后台运行并写日志 |
| `backend/scripts/dev-backend.ps1` | 后端后台运行并写日志（Windows，启动前清理 15099 端口） |
| `backend/scripts/dev-backend.sh` | 后端后台运行并写日志（Mac/Linux，启动前清理 15099 端口） |
| `backend/scripts/db_to_init_sql.py` | 从 PostgreSQL / GaussDB(DWS) / MySQL Profile 导出整库快照 SQL；必须提供 `--target-schema <最终有效目标 schema>`；默认输出到 git-ignored `tmp/db-init-sql/`，写仓库需显式 `--allow-repository-output` |

该脚本的 `--profile` 只选择**只读导出源**；`--target-schema` 必须由调用者按现有配置优先级提供回放目标的最终有效 Profile schema，例如：

```bash
python backend/scripts/db_to_init_sql.py --profile <source-profile> --dialect pg --target-schema <effective-target-schema>
```

导出器按源 Profile 明确限定 SELECT，并按 `--target-schema` 限定每条 DELETE/INSERT；`--dialect both` 将同一 schema 名按 PG/DWS 方言规则分别渲染（需两个目标配置不同则分开生成）。它不连接或验证回放目标的数据库、会话、权限或数据状态。生成文件会先 DELETE 当前清单中各表的全部行，再 INSERT 导出数据；执行前必须独立核对目标数据库和会话、审阅文件，并只在获授权的隔离目标执行。不要把导出成功当作部署验收。

## 代码组织约定

### 前端（`frontend/src/`）

- `api/` —— 按模块拆分的数据访问层，公共 HTTP 封装在 `api/http.ts`
- `components/views/` —— 各模块主视图
- `components/sidebar/` —— 各模块侧边栏
- `components/common/` —— 公共组件（确认弹窗、toast、弹窗、状态卡片）
- `components/system/`、`components/OperationLog/` —— 系统管理与操作日志子模块
- `hooks/` —— 领域业务 hook（数据加载、状态、主题、会话等）
- `data/` —— mock 数据（仅 `VITE_API_MODE=mock` 时使用）
- `routing/`、`utils/`、`config/`、`styles/` —— 路由解析、工具、默认配置与样式

### 前端渐进 TypeScript 采用

**当前状态：主应用已完成 P5 Strict Hardening 与 JavaScript 清零。**
仓库里三个区域的 TypeScript 成熟度并不相同，描述时应分别说明：

| 区域 | 当前状态 |
| --- | --- |
| `frontend/src/`（主应用） | 业务模块、顶层容器与测试全部采用 TypeScript/TSX；业务 JS/JSX 为 0，`allowJs: false`，并启用完整 strict 规则 |
| `frontend/packages/lineage-viewer*` | 完整 TypeScript（三个 npm workspace） |

主应用 `frontend/src/` 已进入 **全量 TypeScript** 状态，不再保留 JavaScript fallback。`frontend/tsconfig.app.json` 覆盖主应用与 Node 测试的 TypeScript 文件；主应用边界和既有 lineage workspace 可以分别检查，也可以用统一命令检查：

```bash
cd frontend
npm run typecheck:app      # main-app TypeScript boundary only
npm run typecheck          # app boundary + lineage workspaces
```

| 区域 | 默认策略 |
| --- | --- |
| 新增 routing / serialization / shared contract | TypeScript required |
| 新增或维护 API / auth / domain adapter boundary | TypeScript required |
| `frontend/src/` 既有 hooks、components、views 与 tests | 仅使用 TypeScript/TSX；不再新增或保留 JS/JSX fallback |
| `frontend` 配置与 Node tooling（`*.config.js`、`scripts/`） | 按各自 runtime contract 维护，不计入 `frontend/src` 业务 JS 清零 |
| `src/App.tsx`、`src/main.tsx` 与 `src/components/app/*` | P4C 已迁移；P5 已完成测试 TypeScript 化、兼容入口移除与 strict 收口 |
| `packages/lineage-viewer*` | 继续遵循现有 workspace TypeScript policy |

新增代码不应仅为更换扩展名制造 churn；迁移应当带来边界类型价值。边界可以用靠近 legacy JS 配置的 `.d.ts` 描述文件接入，但不复制完整后端 schema。已有 URL、API/auth wire contract 和模块代码保持不变。Node 22+ 的原生 type stripping 用于加载 `frontend/src/` 下的 TypeScript Node tests，不引入 `ts-node`、`tsx` 或新的测试运行时。

### 后端（`backend/app/`）

- `asgi.py` / `fastapi_app.py` / `fastapi/` —— ASGI runtime 与 FastAPI HTTP adapter；`fastapi_app.py` 保留薄 import facade，历史 Flask bootstrap/routes 已由 F7 清理
- `services/` —— 业务与数据读写，供 FastAPI adapter 与框架中立 Application boundary 复用
- `contracts/` —— FastAPI/Application 复用的框架中立 API Contract
- `db/` —— 数据库连接与 profile 解析

## 代码风格约定

- 与周边既有代码保持一致的命名、缩进与注释密度
- 前端按页面和领域拆分，不引入额外状态管理框架
- 模式切换逻辑保留在 API 层与 service 层，不在页面里散落判断
- 写操作交互统一使用公共 `ConfirmDialog` / toast，禁用原生 `alert` / `confirm`
- 文档与配置应明确区分"默认值"和"本地联调值"

## 相关文档

- [架构说明](./docs/architecture.md)
- [数据库支持矩阵](./docs/database-support.md)
- [模块清单](./docs/modules.md)
- [API 契约](./docs/api-contract.md)
- [工程历史归档](./docs/archive/engineering-history/README.md)
- [部署说明](./DEPLOYMENT.md)
