# 产品版本与构建追溯

DAP 以已发布的稳定 GitHub Release（`vX.Y.Z`）标记正式产品版本。每个提交固定构建用的版本，同版的后续构建用完整 SHA 区分。准备中的版本可在本地和 PR 里预览，页脚指向的同名 Release 在正式发布前可能尚不存在。[正式 Release](https://github.com/0verme/data-asset-portal-community/releases/latest)

在站点品牌配置中关闭页脚外链后，版本号继续取自同一份构建元数据并显示为普通文本。保存设置即可切换链接展示，无需重新构建。[品牌配置说明](configuration.md#site-branding-and-persistent-uploads)

| 标识 | 来源与用途 |
| --- | --- |
| 产品版本 `productVersion` | `frontend/release.json` 中的固定标签。必须与 package.json 和 lockfile 的两个根版本一致，npm 格式省略 `v`。 |
| 接口契约版本 `apiContractVersion` | `backend/app/build_info.py` 的 `API_CONTRACT_VERSION` 供 FastAPI `info.version` 和版本接口共用。由 API 维护者在决定变更契约版本时更新。OpenAPI 文档顶层的 `openapi` 另行标识规范版本。 |
| 构建提交 `buildSha` | 构建或源码进程启动时的 Git HEAD。显式的 `DAP_BUILD_SHA` 与构建平台的 `GITHUB_SHA` 必须与实际 HEAD 相同。归档无输入时为 `null`。 |
| 数据库迁移版本 | 各数据库 `alembic_version` 的实际 revision。用 `schema_migrate.py status` 查看部署库的当前位置，`verify` 核验结构。 |
| 演示数据版本 | `demo/manifest.json` 的 `version` 标识种子数据集。已加载到实例的数据以实际导入或重置记录为准。 |

## 构建和发布

1. 普通 PR、main、Vite 开发服务和离线构建读取提交中的 `frontend/release.json`。缺少版本来源、三处 npm 快照有任一不一致、显式 `DAP_RELEASE_TAG` 与固定版本不符、SHA 格式或 HEAD 不符均中止。普通构建不访问 GitHub。Vite 在 `dist/build-info.json` 写入版本和 SHA，后端独立生成同一身份。
2. 在版本准备分支执行 `node frontend/scripts/sync-release-version.mjs --prepare vX.Y.Z`，将示例换成更高的稳定版本。提交固定产品版本和三处 npm 快照。官网继续使用 `websiteVersion`，可执行 `node website/build.mjs --candidate-preview` 在临时目录预览候选文案。务必保留已提交的官网正式版本。普通构建产物不能直接上站。
3. 准备 PR 通过检查与评审、合入后，等待该 **main 提交本身** 的 CI 全部成功，记录构建作业 Summary 中的 SHA、run、attempt 与清单摘要。由发布负责人在这一提交创建准确的 tag 和正式 Release。正式事件构建核验 published 载荷、稳定状态、tag ref、解析出的标签提交和 checkout HEAD。不要移动既有标签。
4. 发布后核对同步 PR。官网由 main 自动发布，版本变化须先通过 Repository Guard 的正式发布校验，包括已发布标签、准备提交、main 上的成功检查和历史关系。仅当产物来自受保护 main 且通过[单独的交付准入](../deploy/demo/README.md#release-admission)时，演示站才能部署同版的标签提交或后续提交。新版本准备、创建 Release、官网推广、演示站更新可分开暂停。
5. 旧标签可能早于 npm 同步。优先离线复用有可信记录的原产物，核验标签提交、构建提交、三处快照、两端身份与文件摘要。确需重建时在隔离目录使用留存的同一工具链与依赖，按原可信记录逐字节复核。缺失证明、摘要变化、历史标签与快照不符时停止自动流程。历史例外需另行批准精确的提交、快照和有效期，本流程不提供跳过开关。

## 维护同步 PR

- 每次发布稳定 Release 或在 Actions → Sync Frontend Release Version → Run workflow 选择 main 重试时，工作流都从 GitHub `releases/latest` 读取当前正式标签。队列串行且允许合并待处理事件。历史发布或旧运行重试只能同步执行时的最新稳定版。Draft、Prerelease 不触发写入。遇到领先于最新正式版的候选时只报告，保留候选版本和正式官网。
- 机器人专用分支 `automation/release-version-sync` 基于 main 重新生成。相同 main 基线和文件树沿用原提交和检查，新版本更新同一 PR。分支使用显式租约更新，请将人工修改放在其他分支。官网生成器按已发布路由输出每页及 404；教程和演示快照使用各自的固定证据。
- 作业使用内置短期 `GITHUB_TOKEN` 的 `contents: write` 和 `pull-requests: write`。维护者可在 Settings → Actions → General → Workflow permissions 开启 **Allow GitHub Actions to create and approve pull requests**。工作流只创建或更新 PR。维持该选项关闭也可使用：打开失败运行 Summary 的 compare 链接，维护者从已经生成的分支提交 PR。若已存在 PR，后续运行会复用它。
- GitHub 对机器人打开、更新或重新打开的 PR 要求写权限用户在合并框点 **Approve workflows to run**。等待当前提交的全部必需检查、Review 及对话解决，按正常流程合并。检查未出现时，维护者核对 Actions 权限和运行状态，必要时以本人身份重新打开同一 PR 并确认检查归属。合并前比对最新 Release 与 PR 包版本；新 Release 到达时等待同步更新和新一轮 CI。其他分支继续按各自的固定版本构建。
- 工作流失败会显示 GitHub Actions 错误注解及 Summary 的重试入口。维护者可在 GitHub 通知设置启用 Actions 失败通知，并在仓库 Actions 中核对每次运行结果。修复权限或网络后，从 main 手动运行，无需发布新版本。核对 PR 检查、Pages 生产提交、按[官网页面与语言注册表](../scripts/website/routes.json)生成的正式域中英六个内容页及 404 的版本，以及演示站的两个版本接口，分别记录。[GitHub Token 触发规则](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs)

## 在构建机选择版本来源

| 构建或交付方式 | 版本身份与依赖 |
| --- | --- |
| 联网源码 | 默认 Remote。构建与离线源码相同。`DAP_RELEASE_TOKEN` 仅用于同步巡检。 |
| 内网源码 | 入网前核验正式标签、构建提交和固定版本。内网 npm 镜像须具备当前锁文件、平台和架构所需的全部包。完整缓存可使用 `npm ci --offline --include=dev`。 |
| 已发布标签 | 可信 `release.published` 事件校验 ref 和 payload。另查标签在 Git 中解析到的真实提交与 HEAD。 |
| 无 Git 的源码归档 | 可传完整提交补充诊断信息。缺少可交叉核验的 HEAD，不能据此签发交付证明。 |
| 已构建 dist | 整体交付，查验 `build-info.json` 与可信交付记录。运行时无需 npm、构建变量或访问 GitHub。 |

## 部署核对

| 部署方式 | 如何取得实际版本 |
| --- | --- |
| 完整源码 checkout | 后端启动时核验固定版本、npm 快照和实际 HEAD。显式参数或随包身份与源码冲突时拒绝启动。服务无需 Node、GitHub API 或数据库来解析产品版本。检查 `GET /api/version`。 |
| 仓库 Docker Compose | [本地源码构建](../DEPLOYMENT.md#docker-compose)校验三处 npm 快照，两端使用同一 stamp，不读取 latest，不推断已发布标签；请另记 Git HEAD 与镜像 ID。 |
| 自建 Docker / 后端分发包 | 在构建阶段，从**该后端源码**生成 `backend/build-info.json` 并打入产物。镜像中的记录优先于运行时环境，若同时携带源码则须相互一致。同源码同批次的前后端可共用 Vite 输出的文件。独立构建的后端须生成自己的记录。 |
| Remote / 真实后端演示站 | 通过静态站点的 `/build-info.json` 核对前端，通过 `/api/version` 核对后端。同批交付时两端的产品版本、SHA 应一致；滚动发布或独立回滚时可分别识别。演示站的主机更新任务核验已批准的交付物、部署、重启；每日数据重置只改变实例数据。 |
| 本地 Mock / 静态 Mock | 页脚使用构建标签，静态产物提供 `build-info.json`，可独立发布或回滚，无需版本 API。 |

后端单独打包时，可在完整源码的构建阶段执行以下命令（仅用 Node 内置模块，无需安装前端依赖）。`$staging` 为该版本的分发暂存目录，包含 `backend/`。先成功生成再移入暂存包，避免失败构建留下空的元数据文件。

```sh
node frontend/scripts/build-info.mjs > "$staging/backend/build-info.json.tmp" &&
  mv "$staging/backend/build-info.json.tmp" "$staging/backend/build-info.json"
```

Docker 多阶段构建也可在同一源码 revision 下使用 `COPY --from=build /src/frontend/dist/build-info.json /app/backend/build-info.json`，路径按自建镜像调整。仓库提供源码部署和 Compose 构建示例，镜像发布由部署方管理。记录构建文件时使用最终打包目录，避免旧记录遮盖源码 checkout 的后续更新。

旧后端没有版本接口，可回查其部署记录；旧静态包可查看页脚及原始构建记录。只拷贝 Python 后端且未携带版本文件、快照或显式标签的安装仍可启动，未知字段为 `null`。携带格式错误或不完整的构建文件会在启动时报告错误。新接口出现未知值时，补带本次构建的身份信息再重新部署。
