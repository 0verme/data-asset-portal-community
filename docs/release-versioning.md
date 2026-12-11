# 产品版本与构建追溯

DAP 的正式产品版本取自 GitHub 已发布的稳定 Release，格式为 `vX.Y.Z`。普通 main、PR 和演示站更新沿用最近正式版本。页脚默认链接到该 Release，同一版本下的不同构建用 SHA 区分。[正式 Release](https://github.com/0verme/data-asset-portal-community/releases/latest)

在站点品牌配置中关闭页脚外链后，版本号继续取自同一份构建元数据并显示为普通文本。保存设置即可切换链接展示，无需重新构建。[品牌配置说明](configuration.md#site-branding-and-persistent-uploads)

| 标识 | 来源与用途 |
| --- | --- |
| 产品版本 `productVersion` | 稳定 Release 标签。发布后自动同步到 `frontend/package.json` 及 lockfile 的两个根版本字段，npm 格式省略 `v`。 |
| 接口契约版本 `apiContractVersion` | `backend/app/build_info.py` 的 `API_CONTRACT_VERSION` 供 FastAPI `info.version` 和版本接口共用。由 API 维护者在决定变更契约版本时更新。OpenAPI 文档顶层的 `openapi` 另行标识规范版本。 |
| 构建提交 `buildSha` | 构建或源码进程启动时的 Git HEAD。可以显式传入完整小写提交 SHA（`DAP_BUILD_SHA`）。只记录源码提交；归档缺少可验证输入时为 `null`。 |
| 数据库迁移版本 | 各数据库 `alembic_version` 的实际 revision。用 `schema_migrate.py status` 查看部署库的当前位置，`verify` 核验结构。 |
| 演示数据版本 | `demo/manifest.json` 的 `version` 标识种子数据集。已加载到实例的数据以实际导入或重置记录为准。 |

## 构建和发布

1. 普通构建和 Vite 开发服务沿用 #615 / #617 的解析器，读取最新稳定 Release 并校验 npm 快照。GitHub API 不可用、标签无效或快照不一致会报错。正式 `release.published` 事件校验载荷及 tag ref，直接采用本次发布标签。
2. 发布后的 `Sync Frontend Release Version` 工作流基于 main 的最新提交生成同步 PR。合并并部署后，官网构建标记和 npm 快照反映本次同步。等待期间，官网保留上一次构建标记，页脚的稳定发行版链接始终指向 GitHub `releases/latest`。
3. Vite 将标签和 Release 链接嵌入页脚，同时在 `dist/build-info.json` 中写入 `productVersion`、`buildSha`。浏览器在 Mock 和 Remote 模式下均从自身构建显示版本。更新或回滚时应整体替换 `dist/`。
4. GitHub 的发布标签可以早于 main 上的同步提交。例如 `v0.2.7` 标签内的 npm 快照为 `0.2.6`。重建**某个正式标签或其源码压缩包**时，从该 Release 确认标签和提交，给构建与源码后端设置同一个 `DAP_RELEASE_TAG`；归档没有 `.git` 时可补充 `DAP_BUILD_SHA` 用于诊断，未提供时 SHA 为 `null`。显式 tag 会检查格式，并跳过在线查验及 npm 比较；它本身不会发布版本。

## 维护同步 PR

- 每次发布稳定 Release 或在 Actions → Sync Frontend Release Version → Run workflow 选择 main 重试时，工作流都从 GitHub `releases/latest` 读取当前正式标签。队列串行且允许合并待处理事件。历史发布或旧运行重试只能同步执行时的最新稳定版。Draft、Prerelease 不触发写入。
- 机器人专用分支 `automation/release-version-sync` 基于 main 重新生成。相同 main 基线和文件树沿用原提交和检查，新版本更新同一 PR。分支使用显式租约更新，请将人工修改放在其他分支。官网生成器按已发布路由输出每页及 404；教程和演示快照使用各自的固定证据。
- 作业使用内置短期 `GITHUB_TOKEN` 的 `contents: write` 和 `pull-requests: write`。维护者可在 Settings → Actions → General → Workflow permissions 开启 **Allow GitHub Actions to create and approve pull requests**。工作流只创建或更新 PR。维持该选项关闭也可使用：打开失败运行 Summary 的 compare 链接，维护者从已经生成的分支提交 PR。若已存在 PR，后续运行会复用它。
- GitHub 对机器人打开、更新或重新打开的 PR 要求写权限用户在合并框点 **Approve workflows to run**。等待当前提交的全部必需检查、Review 及对话解决，按正常流程合并。检查未出现时，维护者核对 Actions 权限和运行状态，必要时以本人身份重新打开同一 PR 并确认检查归属。合并前比对最新 Release 与 PR 包版本；新 Release 到达时等待同步更新和新一轮 CI。同步期间其他分支也可能因最新 Release 校验失败，合并同步 PR 后需更新基线。
- 工作流失败会显示 GitHub Actions 错误注解及 Summary 的重试入口。维护者可在 GitHub 通知设置启用 Actions 失败通知，并在仓库 Actions 中核对每次运行结果。修复权限或网络后，从 main 手动运行，无需发布新版本。核对 PR 检查、Pages 生产提交、按[官网页面与语言注册表](../scripts/website/routes.json)生成的正式域中英六个内容页及 404 的版本，以及演示站的两个版本接口，分别记录。[GitHub Token 触发规则](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs)

## 在构建机选择版本来源

| 构建或交付方式 | 版本身份与依赖 |
| --- | --- |
| 联网源码 | 默认 Remote。查询最新稳定 Release，并校验 package.json 和 lockfile 两个根版本。限流时可在构建机注入 `DAP_RELEASE_TOKEN`。 |
| 内网源码 | 入网前从正式 Release 核验标签与提交，随交付清单带入 `DAP_RELEASE_TAG`。内网 npm 镜像须具备当前锁文件、平台和架构所需的全部包。完整缓存可使用 `npm ci --offline --include=dev`。版本覆盖与依赖准备是两个独立步骤。 |
| 已发布标签 | 可信 `release.published` 事件校验 ref 和 payload。其他环境重建该标签时使用交付清单中的标签。 |
| 无 Git 的源码归档 | 同样核验 Release 身份。无法提取提交时 `buildSha=null`；可用清单中的完整提交补齐。 |
| 已构建 dist | 整体交付，查验 `build-info.json` 与可信交付记录。运行时无需 npm、构建变量或访问 GitHub。 |

## 部署核对

| 部署方式 | 如何取得实际版本 |
| --- | --- |
| 完整源码 checkout | 后端在启动时读取显式 `DAP_RELEASE_TAG` 或随该 checkout 保存的 npm 快照，提交取 `DAP_BUILD_SHA` 或该 checkout 的 HEAD。服务无需 Node、GitHub API 或数据库来解析产品版本。检查 `GET /api/version`。 |
| 仓库 Docker Compose | [本地源码构建](../DEPLOYMENT.md#docker-compose)校验三处 npm 快照，两端使用同一 stamp，不读取 latest，不推断已发布标签；请另记 Git HEAD 与镜像 ID。 |
| 自建 Docker / 后端分发包 | 在构建阶段，从**该后端源码**生成 `backend/build-info.json` 并打入产物。它优先于运行时环境和源码快照。同源码同批次的前后端可共用 Vite 输出的文件。独立构建的后端须生成自己的记录。 |
| Remote / 真实后端演示站 | 通过静态站点的 `/build-info.json` 核对前端，通过 `/api/version` 核对后端。同批交付时两端的产品版本、SHA 应一致；滚动发布或独立回滚时可分别识别。演示站的主机更新任务负责构建、部署、重启；每日数据重置只改变实例数据。 |
| 本地 Mock / 静态 Mock | 页脚使用构建标签，静态产物提供 `build-info.json`，可独立发布或回滚，无需版本 API。 |

后端单独打包时，可在完整源码的构建阶段执行以下命令（仅用 Node 内置模块，无需安装前端依赖）。`$staging` 为该版本的分发暂存目录，包含 `backend/`。先成功生成再移入暂存包，避免失败构建留下空的元数据文件。

```sh
node frontend/scripts/build-info.mjs > "$staging/backend/build-info.json.tmp" &&
  mv "$staging/backend/build-info.json.tmp" "$staging/backend/build-info.json"
```

Docker 多阶段构建也可在同一源码 revision 下使用 `COPY --from=build /src/frontend/dist/build-info.json /app/backend/build-info.json`，路径按自建镜像调整。仓库提供源码部署和 Compose 构建示例，镜像发布由部署方管理。记录构建文件时使用最终打包目录，避免旧记录遮盖源码 checkout 的后续更新。

旧后端没有版本接口，可回查其部署记录；旧静态包可查看页脚及原始构建记录。只拷贝 Python 后端且未携带版本文件、快照或显式标签的安装仍可启动，未知字段为 `null`。携带格式错误或不完整的构建文件会在启动时报告错误。新接口出现未知值时，补带本次构建的身份信息再重新部署。
