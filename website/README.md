# DAP 官网

Cloudflare Pages 直接发布已提交的 `website/`。构建命令留空，生产分支为 `main`，PR 分支有独立预览。页面在构建时生成，正文、导航和案例支持禁用 JavaScript 浏览。中文与英文首页、数据资产目录和元数据接入指南共用页面注册表及正文模板。

## 构建、预览与验收

`node website/build.mjs` 同时从 `frontend/public/brand/` 同步官网使用的标识母版、Favicon 和社交分享 PNG；`--check` 核对发布资源的字节。

从仓库根目录运行。Node 使用仓库 CI 的 22 或 24，HTTP 检查使用 Python 3 标准库。

```sh
node website/build.mjs
node website/build.mjs --check
node --test website/scripts/readiness.test.mjs
python3 scripts/website/check.py
python3 scripts/website/serve.py --port 8080
```

在浏览器打开 `http://127.0.0.1:8080/` 或 `http://127.0.0.1:8080/en/`，用页头的语言导航在同一内容页的两种语言之间切换。本地服务器会在未命中时以 404 返回品牌错误页。下面两条命令分别验收本地、Cloudflare 提供的**本次提交**预览。合并发布后用部署对应的源码对生产域运行相同检查，省略 `--preview`。

```sh
curl -i http://127.0.0.1:8080/a-missing/path/
python3 scripts/website/check.py --base "https://${PAGES_PREVIEW_HOST}" --preview --json /tmp/dap-http.json
```

CI 会比对提交的 HTML、robots、sitemap 和重定向文件，并启动临时 HTTP 服务逐页校验状态码、内容类型、分享元数据、锚点和静态资源。预览检查还会校验真实的重定向、目录和随机 404、页面及媒体响应正文，以及 Pages 原生的 `X-Robots-Tag: noindex`。在 Pages 预览通过后由维护者决定何时合并。正式域的 robots 另有 Cloudflare 的爬虫策略前缀，变更策略需要维护者审核。

## 新增产品页和语言

1. 在[页面注册表](../scripts/website/routes.json)新增一项。`id` 对应正文模板名，`slug` 填以斜杠结尾的目录（例如 `data-catalog/`）。注册表中的每页都会生成所有已启用语言的版本，审校完成后再登记。
2. 将正文放在 `scripts/website/templates/<id>.html`，包含一个 `<main id="main">` 和一个 H1。公共 head、跳过导航、页头、主导航和页脚均由同目录的 `page.template.html` 提供。模板放在发布根目录外，线上只暴露生成后的页面。样式沿用 `styles.css` 的 token 和组件。必要的页面专用样式通过注册表的 `stylesheet` 按页加载。
3. 通用导航、页脚和共用媒体文案在 `locales/<locale>.json`，每页的 `copy` 对应 `locales/<locale>.<copy>.json`。使用已有的 `{{key}}` 文本或经维护者审阅的带标记文案，HTML 属性用 `{{@key}}` 转义。资源用 `{{@site.assetPrefix}}`，本语言首页用 `{{@site.home}}`。使用 `{{@site.<id>}}` 链接同语言的已发布页面。
4. 每页写独立的 `seo.title`、`seo.description` 和 `seo.ogImageAlt`。在注册表填真实分享图 `image`，可选填首屏图片 `preload`。canonical 和 OG URL 由正式域、语言前缀、页面路径生成。含可见面包屑时，`breadcrumb` 指向当前页名称，构建生成与之相符的 BreadcrumbList。首页未声明软件富结果所需的价格或评价，未输出 SoftwareApplication 富结果标记。
5. 运行构建和检查，一起提交生成文件。每个已发布页面自动生成规范目录及 sitemap 条目；没有可靠的逐页修改日期时省略 lastmod。撤回页面时移除注册并删除原生成 HTML，检查会报告多余文件。根级 `404.html` 禁用 Pages 的 SPA 回退，错误页使用根相对资源地址，在任意深度都能显示。
6. 中文位于根目录，英文位于 `/en/`。每个页面 ID 自动生成自引用及互返的 `zh-CN`、`en` hreflang 和指向同一主机的语言切换链接。站点没有自动语言分发或中立选择页，因此省略 `x-default`。sitemap 仅列正式域的规范 URL。增加语言时，在注册表填写前缀、语言标签及 OG locale，补齐所有文案及首页就绪度快照中的定义翻译，再运行上述检查。定义原文变化时，构建会指出需要重新审校的词条。专业用语见[官网术语表](../scripts/website/GLOSSARY.md)。

稳定发行标签沿用 Release 工作流同步的 `frontend/package.json` 和 `{releaseTag}`，工作流同时更新页面和 404。演示实例的版本与采样时间取自各自的证据记录。

## 更新资产就绪度

```sh
node website/scripts/refresh-readiness.mjs && node website/build.mjs
```

脚本通过匿名 GET 读取 [统一统计](https://data.overme.cn/api/portal/readiness)、[前端构建](https://data.overme.cn/build-info.json) 和 [后端构建](https://data.overme.cn/api/version)，验证后原子替换 [公开快照](evidence/readiness.json)。更新失败时命令以非零退出，页面继续显示标有采样时间的最近有效快照。构建和页面浏览均使用已提交的文件。

接口提供模块标识、状态、定义、分子、分母、排除的停用记录数、百分比和源端更新时间。`sampledAt` 表示采集时刻；本次接口的 `updatedAt` 为空。分母范围取自 [统计实现](../backend/app/services/portal_service.py)，侧栏契约见 [产品端模块定义](../frontend/src/components/sidebar/common/moduleReadiness.ts)。血缘一项表示激活快照对数仓表的覆盖。系统管理不适用，字段释义完整率目前没有独立指标。统计契约、模块或演示版本变化后，复核这些说明和快照。

## 案例与录制来源

- 销售额和包裹状态截图于 2026-12-02 在公开演示 v0.2.8（前后端 `eef31ab`）取证。销售额图展示展开抽屉内的公式，包裹图保留源字段、目标字段与转换规则各列。按名称搜索「销售额」与「履约包裹」，检查 ORD00001 的来源字段和 PACKAGE_INFO 的映射行，核对技术名、中文名和页面焦点后再更新书签与截图。源数据变化时可保留搜索入口并更新操作指引。
- [AI 回答摘录](evidence/ask-field.json) 与 `assets/media/ask-field.webp` 对应北京时间 2026-12-02 01:24 的同一次公开问答。录制时页脚为 v0.2.7，精确构建未知。回答原文中的「订单总额」沿用当时的目录注释。
- 两段历史操作录屏与原始 JPG 来自 [录屏素材提交](https://github.com/0verme/data-asset-portal-community/commit/17501e84ff4339ad2ae464d5506c6fedd8fca7b7)。该提交标识素材来源，录屏中运行的产品构建未记录。首屏 WebP 海报由原 JPG 缩放生成。原分享图 URL 继续可用。

- 目录页的真实表清单截图、日报引用和金额字段对照附有[取证快照](evidence/catalog.json)。更新时以匿名访客打开记录中的公开页面，并 GET 对应的只读接口，逐个核对 ID、类型、口径、映射和报表关联。记录采样时间与前后端版本，再替换原图与首屏缩略图。


## 更新元数据接入示例和生态关系

[接入页取证记录](evidence/ingestion.json) 固定了示例来源提交、文件 SHA-256、契约版本、实测构建与四次响应摘要。正文命令从同一提交启动独立 Community 实例。要更新，先在新的本地 SQLite 演示库中使用 [Kit](../examples/metadata_ingestion/AGENT-INGESTION.md) 校验原文件和 strict fixture，再按[资产导入 Demo](../examples/metadata_ingestion/README.md) 预演、正式提交、重放、修改一个 source-owned 描述并回查三次批次。分别检查预演前后业务记录和审计，验证非法输入与未登录请求；在真实数据仓库界面按表名和字段名核对结果。从同一次运行替换截图、缩略图和证据，复核公开文件只有合成技术元数据。

示例里的 `contractVersion`、后端报告的 API 版本、Kit 所在 Git 提交和页脚稳定 Release 各自有独立含义。v0.2.8 标签附带基础 Schema。v0.2.9 标签指向本次验收的 50009cd，其中包含 strict 转换与完整离线校验；取证时本地包元数据仍显示 v0.2.8。稳定版继续由现有 Release 同步流程生成，演示版通过既有就绪度快照记录，网站构建只读取本地文件。

复核生态文案时，检查 Toolkit 的[血缘导出范围](https://github.com/0verme/lakehouse-toolkit/blob/main/docs/dev/dap_lineage_projection.md)、[Viewer 宿主接口](https://github.com/0verme/lineage-viewer/blob/main/docs/production-integration.md)及官方 npm Registry 的三个包，并对照 DAP 前端 package-lock.json 锁定版本。只有实际可复跑的接入路径才标为已支持，进行中的跨仓功能链接到 [#705](https://github.com/0verme/data-asset-portal-community/issues/705)。
