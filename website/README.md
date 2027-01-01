# DAP 官网

Cloudflare Pages直接发布已提交的 `website/`，构建命令留空，生产分支为 `main`，PR分支使用现有独立预览机制。不要在本地验收或PR阶段发布到生产域。版本准备 PR 可运行 `node website/build.mjs --candidate-preview`，使用打印出的临时目录预览产品候选版本。正式快照仅在发布后经[版本校验和同步 PR](../docs/release-versioning.md#构建和发布)更新。

中英文首页、数据资产目录、元数据接入指南、入门文档共用原有路由注册表、本地化JSON、Node静态生成与页面模板。正文在HTML中可索引；禁用JavaScript仍可阅读全部产品任务与文档。不调用产品API，不包含应用后台、RAG运行时或第三方页面框架。

## 构建、预览与验收

从仓库根目录运行。Node使用CI的22或24，HTTP检查使用Python 3标准库，不需要为官网安装新依赖。

```sh
node website/build.mjs
node website/build.mjs --check
node --test website/scripts/*.test.mjs
python3 scripts/website/check.py
python3 scripts/website/serve.py --port 8080
```

本地入口 `http://127.0.0.1:8080/`。页头切换语言时保留同内容页及锚点；404 切换到另一语言的首页。主题偏好仅写入官网自己的 `dap-website-theme`，不与产品应用共享配置。

### 首页的零售订单示例

中英文首页主标题下的三个链接分别指向同页示例。每个示例下方的链接在新标签页打开在线演示中的对应资产。官网本身不发起模型调用，也不修改资产。

| 首页入口 | 在演示中核对的内容 |
| --- | --- |
| [问字段](./index.html#ask-field) | 全渠道销售汇总日表的字段 180 `gross_sales_amount` 表示优惠前销售总额，字段 179 `sales_amount` 表示扣除优惠后的净销售额。 |
| [建指标](./index.html#build-metric) | 查看平均客单价 ORD00004，用净销售额和有效订单数 ORD00003 核对口径。AI 生成的是待确认的候选公式。 |
| [追血缘](./index.html#trace-lineage) | 从统一订单明细 `DWD_TRADE_ORDER` 向下游展开两层，在图中点「追踪路径」播放飞鸟动画。官网插图仅摘取订单分支，启用减少动态效果时保留静态示意。 |

维护文案时核对 [指标定义](../demo/datasets/indicators.json)、[字段](../demo/datasets/fields.json)和[血缘关系](../demo/datasets/lineage.json)。问答和指标研发需要分别启用，受工作台权限限制。

### 演示语言入口

[官网链接生成器](../scripts/website/demo-links.mjs)为所有演示入口增加 `lang=zh-CN` 或 `lang=en-US`，保留原有路径、搜索词和资产参数。工作台复用现有 i18next 初始化和语言切换：

1. 单个、精确匹配的 `lang` 优先，仅应用于当前标签页，不改写用户的 `dap-language` 偏好。应用启动用 `replaceState` 消费参数，不新增历史条目；其它参数和锚点不变。空值、未知值或重复值不生效。
2. 无有效参数时，依次使用同源标签页的临时入口语言、用户已保存的语言、默认中文。临时值通过 `sessionStorage` 跨 SPA 导航与刷新保留。返回官网时没有跨站写入；浏览器后退/前进若恢复缓存中的页面，页面保持其原有状态，重新加载才走初始化。官网的跨标签链接不传递 opener。
3. 用户主动切换时清除临时入口语言，沿用原 `dap-language` 持久化。禁用存储时仍可在当前页面使用链接指定的语言及主动切换，但重载后可能回到默认值。不同部署按自身 origin 隔离。旧版工作台不会消费 `lang`；发布官网前需单独确认演示工作台已支持此契约。

验收真实的Cloudflare提交预览：

```sh
python3 scripts/website/check.py --base "https://${PAGES_PREVIEW_HOST}" --preview --json /tmp/dap-http.json
```

检查包括逐页HTTP、重定向、分享资源、弹窗原图、目录/随机404、canonical、双向hreflang、sitemap、robots、结构化数据、内部锚点和Release标签。预览必须有Pages原生 `X-Robots-Tag: noindex`；正常生产页面不得携带原型noindex。品牌404保留noindex。合并发布后由维护者使用对应源码验收生产域，省略 `--preview`。

## 新增产品页和语言

- [页面注册表](../scripts/website/routes.json)：中文根路径与英文 `/en/` 前缀；已发布页面保持原URL。
- `scripts/website/templates/`：公共HTML壳、SEO元数据和正文入口；目录/接入页保留各自原有正文模板。
- `scripts/website/components.mjs`：构建期生成已确认的Hero、任务切换、产品章节及入门文档，不发送到浏览器。
- `scripts/website/document-components.mjs`：文档导航/目录、公共交互外壳和历史首页锚点兼容。
- `locales/<locale>.json`：已有通用与Release文案；`<locale>.home/catalog/ingestion/docs.json`：逐页SEO及目录/接入正文；`<locale>.v2.json`：共享视觉组件和入门指南的双语内容。
- `styles.css`：DAP紫色13个语义角色、浅深主题、响应式、产品及文档布局；`catalog.css`仅适配保留的目录/接入文章。
- `scripts/website/hero-background/` + `hero-background.css`：A数据关系星图，固定坐标、独立手机构图、静态SVG/CSS。只是抽象装饰，不代表真实血缘。
- `theme.js`：首屏主题；`app.js`：菜单、键盘任务切换、原图dialog、复制、页内目录。没有自动轮播、远程字体、追踪或运行时依赖。

新增页面在注册表登记 `id/slug/copy/image`，补两份语言资源及模板。每页填写独立 `seo.title`、`seo.description`、`seo.ogImageAlt`，分享图使用真实品牌资源。构建自动生成canonical、OG/Twitter、互返hreflang、目录规范化及sitemap；无中立语言分发页，因此不添加x-default。含可见面包屑的原页面继续生成对应BreadcrumbList。

首页与文档组件需同时维护两种语言，类型/数组结构由测试比对。英文界面截图应来自实际工作台；业务名称、技术标识、公式与模型输出保留原文。历史中文素材以英文解释并明确标注其出处。专业术语见[术语表](../scripts/website/GLOSSARY.md)。

### 已发布URL与SEO契约

Pages 按最近目录的 `404.html` 提供真正的 HTTP 404：`/en/` 下使用 `en/404.html`，其它地址使用根 404。两份错误页都保留 `noindex`，不加入 sitemap，也不声明 canonical 或 hreflang 页面等价关系。

[兼容夹具](../scripts/website/fixtures/seo-baseline.json)记录V2前六个正式页面的Title、Description、canonical、hreflang、OG/Twitter、结构化数据及锚点。HTTP门禁要求旧集合仍是新集合的子集，元数据不漂移。新增 `/docs/` 与 `/en/docs/`，不删除或重命名旧页面。历史首页片段转到对应V2章节，原就绪度统计不再作为首页营销数字展示。

有意调整旧URL或SEO时，应单独说明影响、重定向与审核依据，再更新契约；不能为了使测试通过直接接受丢失。页脚稳定版本由`frontend/release.json` 的 `websiteVersion` 和 `{releaseTag}` 驱动；品牌母版继续从 `frontend/public/brand/` 按字节同步。

## 案例与录制来源

| 展示 | 来源与使用方式 | 边界 |
|---|---|---|
| 指标、目录、字段映射 | `indicator.webp`、`catalog.webp`、`package-mapping.webp`，对应 [catalog.json](evidence/catalog.json) 的2026-12-02公开站v0.2.8 / `eef31ab` | 历史截图，不标为当前Release截图；当前公开Seed仍保留相关指标、字段和映射事实 |
| 指标关键区域 | `indicator-focus.png`，原图x822/y249/w594/h480 | 精确裁切，不改公式或结果 |
| 目录关键区域 | `catalog-detail.png`，原图x278/y179/w842/h548 | 原图入口保留 |
| 映射关键区域 | `package-mapping-detail.png`，原图x775/y862/w1478/h410 | 原图实际字节为JPEG，历史扩展名保留，浏览器已验证；不篡改字段 |
| AI回答 | `ask-field.webp`与 [ask-field.json](evidence/ask-field.json)，2026-12-01公开站v0.2.7，精确构建未知；局部图 `ask-field-detail.png` | 检索/模型配置未记录，不能证明当前外部RAG质量，也不能与次日目录拼成一次执行 |
| 表级血缘 | `lineage-table.png`，来自[当时的产品图](https://github.com/0verme/data-asset-portal-community/blob/8b88818916087408ba0642b8fc913af53ffe6647/docs/images/readme/lineage-table.png)及[截图说明](https://github.com/0verme/data-asset-portal-community/blob/8b88818916087408ba0642b8fc913af53ffe6647/docs/screenshots.md) | 隔离Remote/SQLite、虚构零售、ACTIVE快照 `demo-lineage-20261202-001`，不是实时生产血缘 |
| 元数据接入 | 原始截图及 [ingestion.json](evidence/ingestion.json) | 保留固定提交 `50009cd` 的三表例子、dryRun/写入/重放/变更记录，不冒充新运行 |
| 历史搜索录屏 | 仅目录文章保留 `01-asset-search.mp4` 和WebP海报，来源 [17501e84](https://github.com/0verme/data-asset-portal-community/commit/17501e84ff4339ad2ae464d5506c6fedd8fca7b7) | 当时产品构建未记录；折叠立即暂停，展开不自动续播。首页不再有视频卡片，也不作为RAG验收 |

历史已发布的 `01-asset-search.jpg`、`02-ai-rag.jpg` 分享URL按兼容契约保留并检查HTTP可达，不由当前页面加载，也不代表新增验收。其余无消费者的旧AI录屏、任务小缩略图和旧官网营销截图已移除。

金额口径必须区分 `gross_sales_amount`（字段180、GMV）与 `sales_amount`（字段179、净销售额）。`ORD00001` 的登记公式是 `SUM(gross_sales_amount)`，不是在门户中执行SQL。包裹映射为 `PACKAGE_INFO.PACKAGE_STATUS` → `DWD_FULFILLMENT_PACKAGE.package_status`，登记“状态字典转换”。测试直接核对当前公开Seed中的这些事实。

英文官网的指标、目录与表级血缘图片来自 **v1.0.1 / `605205823e298dc2748fc63160bddfb2e016f026`** 的隔离 Community Demo：在该提交启动 `DAP_RELEASE_TAG=v1.0.1 ./scripts/demo.sh`，使用默认虚构零售 SQLite 种子、匿名只读、浅色主题，关闭 AI 与 RAG，使用工作台语言开关选择英文。原图保留英文 UI 中的中文业务元数据，不翻译数据，不重绘控件。

| 新素材 | 工作台入口和取图方式 |
|---|---|
| `indicator-en.png`、`indicator-detail-en.png` | 1440×1024；`/indicator-maintenance/ORD00001`，在详情抽屉滚至登记公式；局部图从原图 `(814, 242, 618, 700)` 裁切。 |
| `catalog-en.png`、`catalog-detail-en.png` | 2548×1322；`/data-warehouse` 默认列表；局部图从原图 `(441, 77, 1668, 860)` 裁切。英文目录文章与入门文档复用此素材。 |
| `lineage-table-en.png` | 2548×1322；`/lineage?rootId=DWS_TRADE_SALES_STAT_1D&direction=both&depth=3`，表级概览，当前合成快照 `demo-lineage-20261202-001`。不作为新增正式案例或生产覆盖证据。 |

字段映射使用 v0.2.8 中文归档图。图中展示的是登记的字段关系，不代表执行过转换。AI 问答使用 v0.2.7 中文归档图；没有同次执行的英文截图或已记录的检索配置。不得用重放或新模型输出替代历史回答。

接入文章的英文图 `ingested-field-en.png` 来自固定的 v0.2.8 / `50009cd411ef8180828bad834e1c46979aa6a104`。按文章启动隔离演示并导入原始 `assets.example.json`，在访客工作台选择英文，打开 `/data-warehouse/customer_info?assetId=31&fieldId=266`。1440×900 原图包含已定位的 `customer_id`；`ingested-field-preview-en.png` 从 `(278, 104, 1128, 685)` 裁切。该截图是独立复现实验，不是原审计批次；中文图与原始 JSON 均保留。

更新素材时，在隔离环境使用公开合成数据记录实际版本、构建SHA、身份/权限、配置、步骤及同次取证。截图内容应真实，主题切换不重新着色产品原图。不要使用Mock或模型替身运行证明真实外部RAG已验收；临时验收截图/日志放仓外acceptance、CI artifacts或PR附件。

## AI与RAG说明

普通关键词搜索独立可用。管理员在产品的「系统管理 → AI 管理」分别配置模型和检索服务的地址与凭据。后端加密保存，官网不接收凭据。DAP 验证候选 ID、父表和当前可见目录，不承载模型、Embedding 或向量库。未配置或不可用时应明确提示。问答检索可选择 Local 或 External。旧 Hybrid 配置迁移到 External 时保留索引核验要求。

问答的外部模型总开关、指标研发的独立开关和检索配置分别管理。指标研发只展示登记事实、建议与待确认项，不执行SQL或创建指标；展示新业务场景仍需对应准入。以[配置指南](../docs/configuration.md)、[AI问答边界](../docs/ai-ask-mvp.md)、[指标研发](../docs/ai-indicator-development.md)及运行代码为准，不把规划当成交付。

## 更新资产就绪度

```sh
node website/scripts/refresh-readiness.mjs && node website/build.mjs
```

既有只读采集器与 [readiness.json](evidence/readiness.json) 保留，构建仍校验来源/比率/版本，但不在V2首页展示这些历史数值。采集器匿名GET统一统计、前端build-info及后端version；失败不覆盖最近有效快照。构建和页面浏览只读已提交文件。

## 更新元数据接入示例和生态关系

接入案例按 [Metadata Kit](../examples/metadata_ingestion/AGENT-INGESTION.md) 和[导入Demo](../examples/metadata_ingestion/README.md)复核校验、预演、提交、重放和审计。数据库采集、ETL、调度和生产数据处理属于上游系统；DAP接收元数据及快照。保留示例契约版本、构建版本与页脚Release各自的含义。
