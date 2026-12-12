# 贡献指南 · Contributing

感谢你对数据资产门户的关注！欢迎通过 Issue 与 Pull Request 参与共建。

第一次贡献请先阅读 [首次贡献指南](./docs/first-contribution.md)，它提供从 Fork 到 PR 的最短 walkthrough；本文件保留仓库约定、Issue/PR 规则和标签语义。

## 提交 Issue

在提交前请先搜索是否已有相同 Issue 或 Discussion。提交时请尽量说明：

- **Bug 报告**：复现步骤、期望行为、实际行为、版本/commit、运行模式（`mock` / `remote`）、相关日志（`logs/`）和环境信息
- **功能建议**：实际使用场景、当前问题、期望能力和可能的替代方案；涉及 API、数据库、认证或运行时边界时，请先讨论设计
- **安全漏洞**：不要创建公开 Issue。请按 [SECURITY.md](./SECURITY.md) 使用 GitHub Private Vulnerability Reporting

Issue 模板位于 [`.github/ISSUE_TEMPLATE/`](./.github/ISSUE_TEMPLATE/)。日志、截图和示例中不得包含密码、Token、连接串、内部地址或真实业务数据。

## 提交 Pull Request

1. Fork 仓库，并从最新 `main` 创建特性分支（如 `feat/xxx`、`fix/xxx`、`docs/xxx`）
2. 保持改动聚焦单一主题，不要把架构重写和无关清理混入同一个 PR
3. 本地自测通过后提交 PR，在描述中说明动机、影响范围和准确的测试命令
4. 涉及接口或数据库结构变更时，同步更新 `docs/`，并在 PR 中说明兼容性、迁移和重复应用验证
5. 填写 [PR template](./.github/pull_request_template.md)，逐项完成敏感数据与 Community boundary 自查

仓库提供与 CI 对齐的本地发布检查：

```bash
python scripts/release_check.py fast
```

CI（`.github/workflows/ci.yml`）会运行 Public Data Guard、后端测试、PostgreSQL 集成、前端 lint/typecheck/测试/构建和 Community migration contract。

## 文档与验收产物

功能、接口、配置或权限发生变化时，以运行时代码和契约为准，在同一 PR 更新对应的权威文档和契约测试。HTTP 接口与兼容入口写入 [API 契约](./docs/api-contract.md)，授权边界更新到 [RBAC 文档](./docs/rbac/README.md)对应章节，配置来源、默认值与迁移说明写入[配置指南](./docs/configuration.md)，安装和升级流程写入[部署手册](./DEPLOYMENT.md)。产品入口变动时核对两种语言的 README。

根级 README 提供中英文独立入口。`DEPLOYMENT.md` 和 `docs/` 正式文档以自然简体中文和当前时态描述产品行为，保留必要的英文术语、代码标识符与历史 ADR 原文。

界面改动按原有要求执行真实浏览器验收。单次 PR 或阶段的验收回执放入 PR 描述；多视口截图、录屏、DOM 采样 CSV/JSON、运行日志与临时审计产物存放在仓外 `acceptance/`、CI Artifacts 或经脱敏的 PR 附件。需要长期引用的产品图和回归夹具须说明用途、来源和复验方式。

### Issue 结项

合并后按[交付核验指南](./docs/issue-delivery.md)逐项确认主干上的实际交付、后续变更和同一提交的测试结果。Repository Guard 离线运行清单校验与历史场景测试。获得完整验收收据后由维护者确认是否关闭 Issue。

### 文档门禁本地检查

审阅链接、锚点和新增产物时，先暂存要检查的文件，让扫描器读取 Git 已跟踪的路径。以当前分支与目标分支的共同祖先作为本地新增产物的比较基准。

```bash
npm ci --prefix scripts/docs --ignore-scripts
npm test --prefix scripts/docs
npm run check --prefix scripts/docs -- "$(git merge-base HEAD origin/main)"
```

检查覆盖 Markdown 和独立 HTML 文档中的 `href`、`src`、同页锚点，以及官网指向本仓库 `main` 的链接。外站 URL 和固定历史提交由维护者在变更时核对。新的文档产物需符合本文的存放规则。新增或替换的 `docs/images/` 产品图应由正式文档引用。既有验收原件按已跟踪的内容保留，可继续更新证据索引。后续验收材料随对应 PR 留存。既有历史证据及机器夹具的消费者见[证据索引](docs/evidence/README.md)。

Repository Guard 先执行 AI 检索架构检查和前端国际化检查，再判定文档快路径。Markdown-only PR 仍需检查运行时 OpenAPI、配置注册表、元数据接入 Schema 及正反例。带代码、工作流或二进制产物的 PR 走完整 CI。运行时事实的文档位置见[文档中心](docs/README.md)。

### AI 检索架构检查

Repository Guard 在文档快路径分流前检查 Python 依赖、已知智能召回 AST 形态和现有调用边。提交前可运行 `python scripts/architecture_guard.py --base origin/main --tree index` 检查已暂存的树。已有债务记录在 [架构基线](./scripts/architecture_baseline.json)，批准删除后才移除对应记录。普通门户搜索、授权后精确定位、证据核验与确定性去重继续由 DAP 维护。

新增或变更候选发现、排序、动态装载、跨仓依赖、授权范围与证据义务时，在 PR 中提交维护者专项评审并附调用链和最小正反例。变更检查器、基线、受保护测试或工作流也需要专项评审。现阶段 CI 使用目标分支已有检查器比较 Git 树；检查器变更还应在本地用候选版本复跑，合并权限和可信审批由独立治理阶段处理。

共享 shortlist cutoff 的绑定与融合消费单独比较，不占用额外的基线条目。退役算法时仅减少对应基线记录；识别签名仍保留在检查器中，历史回放不读取现行基线来决定识别哪些形态。动态装载只跟踪可归属的静态名称、简单别名和字面参数；反射、可变全局、无法证明的绑定或运行时参数须人工确认，不能把没有机械发现当成合规。

#### 冻结历史回放

运行 [`scripts/replay_architecture_history.py`](scripts/replay_architecture_history.py) 只读 Git 对象，不运行历史源码，不启动 DAP。需要 Python 3.11+、Git 2.42+、`jq`。从当前源码仓根目录运行（`main` SHA 可替换成要核对的完整审计提交）：

```bash
objects=$(mktemp -d)
fixture=backend/tests/fixtures/architecture_history.json
url=https://github.com/0verme/data-asset-portal-community.git
git init --bare "$objects"
git -C "$objects" fetch --no-tags "$url" refs/heads/main:refs/history/main
for pr in $(jq -r '.[].pr' "$fixture"); do
  head=$(jq -r --argjson pr "$pr" '.[] | select(.pr == $pr) | .head' "$fixture")
  if ! git -C "$objects" fetch --no-tags "$url" "refs/pull/$pr/head:refs/history/pr/$pr" ||
     [ "$(git -C "$objects" rev-parse "refs/history/pr/$pr")" != "$head" ]; then
    # 公开 PR ref 若已移动，按完整对象 ID 获取原提交并固定本地引用。
    git -C "$objects" fetch --no-tags "$url" "$head" || exit 1
    git -C "$objects" update-ref "refs/history/pr/$pr" "$head" || exit 1
  fi
done
python scripts/replay_architecture_history.py --repo "$objects" \
  --main 2312537d809adfbb452a59f299334238cec6c9a5 &&
python -m unittest backend.tests.test_architecture_guard backend.tests.test_replay_architecture_history
```

冻结 base 是 GitHub 比较使用的 merge base，须可从冻结 head 和审计 main 到达；不使用旧开发分支名，也不要用 `--depth` 或 `--filter`。如果 GitHub 不再提供所需对象，从保有这些固定引用的完整公共 Git bundle 恢复；两者都不可用时，完整回放必须标记为失败，不能用当前 PR ref 或合成 fixture 冒充历史。单元测试中的合成数据可离线验证判定逻辑。

[回放清单](backend/tests/fixtures/architecture_history.json)记录完整 base/head、GitHub diff 的 SHA-256 和 stable patch ID，以及固定 diff 参数生成的完整对象 ID patch 和 NUL 分隔文件差异摘要。两种 patch ID 分开记录：例如 #689 的 GitHub 二进制 diff 使用短对象 ID，stable patch ID 与完整 ID 版本不同。如需重验原始 GitHub diff，使用 `gh pr diff <PR> > <目录>/<PR>.diff` 获取各条证据，再传入 `--github-diffs <目录>`。回放的 `MATCH` 是复现结论，不是批准合并；#781 的召回变化仍需专项评审。#784 展示两条原始观察及精准的父级证据分类，生产 Ratchet 仍保留原始调用指纹。

### 前端国际化门禁

Repository Guard 在文档快路径分流前检查 `frontend/src/i18n/locales/` 中两份语言资源和静态展示文案债务。每个命名空间必须同时存在并注册。Repository Guard 静态核对注册文件，前端单测核对 i18next 的实际注册和回退。译文用稳定键，复数按语言必需的类别配套，普通文案与复数的 `_other` 保持插值参数和转义方式一致。仅基数的单数或零值专用文案可以省略数字本身。业务数据、SQL、公式、配置值、日志和模型回答仍按原值显示。

```bash
git fetch origin main
npm ci --prefix frontend --ignore-scripts --no-audit --no-fund
node --experimental-strip-types frontend/scripts/i18n-guard.mjs --base "$(git rev-parse origin/main)"
```

静态检查在 JSX 子元素、文字属性及已知确认、提示等展示入口查找常量，覆盖中文和英文。源码中的普通字符串、传入的业务字段及 `<code>`、`<pre>`、`<kbd>`、`<samp>` 的技术内容不作为待译文案。这些元素的可访问名称仍受检查。动态响应、任意函数返回值和数据流语义需要交互测试或人工审阅。遇到误报，附最小测试和数据来源说明，评审后限定例外。不要改用通用忽略注释、复制路径白名单或把产品文案移到测试文件。

[历史静态文案基线](./frontend/scripts/i18n-debt.json) 按文件、声明、展示位置与原始文案记录可重复出现的条目，行号偏移无需更新。React key 和选项 value 等标识用于区分展示位置，未标识的同形控件增删时按源码顺序核对存留文案。结构与文字都无法区分的位置由评审核对。清除一处后，在检查命令追加 `--update-debt` 重新生成。历史条目不能平移至另一个文件、重命名的声明或不同展示位置。移除的条目不能换成其它新债务。CI 在目标提交已含检查器时使用基线里的检查器。调整扫描规则时，CI 先用旧规则检查新增欠账，再用新规则重扫同一目标源码来验证候选基线。此类 PR 用 `--rescan-base --update-debt` 生成基线，提供正反例并交维护者专项评审。资源规则若要放宽，先变更并评审规则，再引入按新规则的新资源。

## 贡献标签语义

标签分为**问题类型/区域**、**协作状态**和**优先级**三类。标签用于帮助分诊，不替代 Issue 正文中的 scope 和验收标准。

### 协作与优先级标签

| 标签 | 语义 |
|------|------|
| `good first issue` | 严格面向第一次贡献者：有明确 scope、无需架构决策、小到中等文件面、已知起始文件、清晰验收标准、可复现测试方法，并且方向已获 maintainer 认可。 |
| `help wanted` | 欢迎社区协助；可以需要数据库、CI、无障碍等领域知识，但问题必须有边界、可 review。 |
| `maintainer` | 需要维护者确认、执行或跟进的 Issue/PR；不是贡献者身份认证。 |
| `priority:P0` | 当前必须优先处理的阻塞、安全或发布问题。 |
| `priority:P1` | 近期重要但不立即阻塞发布的工作。 |
| `priority:P2` | 有价值的常规改进或待排期工作。 |
| `blocked` | 因外部依赖、设计决策或其他 Issue 暂时无法推进；正文必须写明阻塞原因。 |
| `needs-design` | 需要先讨论方案或确认架构边界，尚不适合直接实现。 |

`good first issue` 可以与 `help wanted` 同时使用，但 `help wanted` 单独出现不表示适合新手。大型数据库 abstraction redesign、FastAPI migration、认证架构、migration strategy 和跨模块重构不得仅为增加数量而标为 `good first issue`。

### 现有区域标签

仓库已保留并由 `.github/labeler.yml` 自动应用以下区域标签：

- `area/backend`：后端 API 与 service
- `area/frontend`：前端 UI 与 client code
- `area/database`：schema、migration 与 database adapter
- `area/docs`：文档
- `area/ci`：CI 与仓库自动化
- `area/demo`：演示数据与 seed/tooling

同时继续保留既有通用标签，例如 `bug`、`enhancement`、`documentation`、`question`、`accessibility`、`dependencies`、`breaking-change`、`needs-triage` 和 `needs-reproduction`；不因本 taxonomy 删除或重命名活动标签。

### 社区元数据工作流的事件策略

Community Metadata 使用 `issues` 欢迎首次提交 Issue 的贡献者，使用 `pull_request_target` 在目标仓库为首次提交 PR 的贡献者留言，并根据 PR 的文件路径打标签。工作流只使用固定提交版本的 `actions/first-interaction` 和 `actions/labeler`，只读取 PR 元数据，不检出或执行 PR 代码。公开仓库的默认事件策略会在创建作业前拦截 `pull_request_target`。

[事件策略定义](./.github/actions-policies/community-metadata.json)仅匹配 `.github/workflows/community-metadata.yml`，允许该文件的两个现有事件。维护者审批后，在仓库的 **Settings → Actions → Policies** 创建对应的活动策略，或通过 [Actions policies API](https://docs.github.com/en/rest/actions/policies#create-a-repository-actions-policy) 提交该定义。策略在 GitHub 仓库设置中生效，合并策略定义只更新仓库里的审批记录。

复验时打开一条改动 `.github/` 的真实 PR，确认新运行的两个作业均成功，且 GitHub Actions 实际添加 `area/ci` 标签。首次贡献者应收到欢迎留言。使用已有 Issue 和 PR 记录的作者复验时，欢迎作业应成功完成，日志显示无需留言。

## 本地开发

请参考 [快速开始](./README.md#-在线演示与本地快速启动)、[首次贡献指南](./docs/first-contribution.md) 与 [开发指南](./DEVELOPMENT.md)。

- 前端：React 19 + Vite 8，视图在 `frontend/src/components/views/`，业务逻辑在 `frontend/src/hooks/`，API 层按模块拆分于 `frontend/src/api/`
- 后端：FastAPI Native + Uvicorn，入口为 `backend/asgi.py`；service 位于 `backend/app/services/`，native routers 位于 `backend/app/fastapi/routers/`
- 推荐先用 `VITE_API_MODE=mock` 快速验证前端改动
- `frontend/src/` 主应用与测试已完成 TypeScript 收口；新增或维护 routing、serialization、API/auth、domain contract、components 与 hooks 时使用 TypeScript/TSX
- 不要通过 `checkJs` 或其他例外绕过严格类型检查；`frontend/src/` 不应重新引入 JS/JSX fallback。仓库配置与 Node tooling 的 JavaScript 文件按各自 runtime contract 维护

最小验证命令：

```bash
# 修改 frontend/
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build

# 修改 backend/
python -m unittest discover -s backend/tests

# 修改文档或 demo 公开数据（BLOCKER / SUSPICIOUS 必须为 0，INFO 仅提示）
python demo/validate_demo_data.py --strict
git diff --check
```

Migration / database 改动还要按 [首次贡献指南](./docs/first-contribution.md#migration--database-changes) 运行受影响方言的 offline verify 和隔离数据库验证。

## 代码风格与安全

- 与周边既有代码保持一致的命名、缩进与注释密度
- 前端遵循项目现有组件与 API 组织方式；写操作统一使用公共 `ConfirmDialog` / toast，禁用原生 `alert` / `confirm`
- 不提交本地环境文件（`.env.local`）、日志（`logs/`）与调试产物
- 不提交凭据、Token、私钥、真实连接串、内部地址或真实业务数据；不在公开 Issue/PR 中粘贴安全漏洞细节

## 许可证

提交贡献即表示你同意以 [Apache License 2.0](./LICENSE) 授权你的代码。

### 重构与兼容性

请按[仓库协作约定](AGENTS.md#兼容层与退役)说明保留的消费者、契约和退出条件，并附退役 Issue。合并前比较新旧入口的调用范围、用户行为、有效测试和回退方式。内部薄封装随最后一个消费者迁移时一起移除。独立测试页放在 `frontend/e2e/fixtures/`，让生产入口只加载应用。已发布契约的退役须经过单独评审，保留历史数据和升级验证。
