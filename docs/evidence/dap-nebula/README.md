# DAP Nebula 品牌资产盘点与视觉对照

基线为 `origin/main` 的 `dae763a574d7`。盘点覆盖 1,504 个 Git 跟踪文件。结合图像、HTML、组件、配置、构建、文档和测试的引用，区分运行时标识与拍摄时保存在截图中的图案。

| 现有文件或引用 | 场景 | 替换或保留依据 |
| --- | --- | --- |
| `frontend/public/brand-icon.svg`、`BrandLogo`、`AppHeader`、`AuthControls` | 首页和业务工作台共用导航，含移动端；管理员登录弹窗；加载失败回退 | 删除旧 SVG。复用现有组件和图标框，统一加载 `frontend/public/brand/logo.svg`。移动抽屉使用同一个头部。 |
| `frontend/public/favicon.ico`、`favicon-16.png`、`favicon-32.png`、`apple-touch-icon.png`、`frontend/index.html`、`App.tsx` | 浏览器标签、移动快捷方式 | 使用新多帧 ICO 与 192 px PNG。补充 Web App Manifest 及 192/512 px 图标声明。 |
| `branding_service.py`、`api/branding.ts`、`BrandingConfigPanel.tsx`、配置清单 | 新部署和旧部署默认值、后台预览、恢复默认、上传优先级 | 固定旧路径按字段映射为当前默认值。保留内容哈希上传路径、自定义名称及其余设置。读操作不写库。 |
| `scripts/website/templates/page.template.html`、`website/styles.css`、`website/assets/favicon.svg` | 共用顶部标识、页脚 DAP 图块、Favicon；中英文首页、数据资产目录、元数据接入页及 404 | 由构建把应用资源复制到 `website/assets/brand/`，经共享模板渲染。首页素材使用同一布局。 |
| `scripts/website/routes.json`、六份页面翻译、`metadata.html` | Open Graph / Twitter 图片和替代文字 | 三张原社交预览截图均含拍摄时的旧应用标识。以确认的 512 px PNG 替代社交图片；原截图和正文引用保留。SEO 标题、描述、canonical、hreflang 和站点路由沿用现有值。 |
| 根 `README.md`、其余 README、`frontend/DESIGN.md`、部署/开发/配置文档 | 仓库展示与维护说明 | 根 README 已同时覆盖中英文，原来无独立产品图标，新增 112 px 相对链接。其余 README 中的技术徽章、文档插图与历史截图保留。补充设计规范、官网构建和部署说明。 |
| `demo/manifest.json`、`deploy/`、Vite、Python 静态代理 | Demo、Mock、Remote、离线、反向代理 | Demo manifest 是数据种子清单。三个应用模式共用前端资源。新 manifest 属于前端目录。内置资源通过 Vite base 访问，用户上传由现有代理转发。应用业务路由沿用根路径。 |
| `frontend/e2e`、后端品牌测试 | 默认、旧默认、自定义及错误回退 Fixture | 更新默认期望；旧路径留作迁移测试；上传 Fixture 仍用独立测试图。 |
| `docs/evidence/`、`docs/images/`、`docs/ui-evidence/`、官网案例媒体、CHANGELOG 与归档 | 历史证据、发布记录、业务截图 | 保留采集时的证据，无历史回填。 |
| `docs/images/system-architecture.svg`、门户搜索反馈组件 DataOrb、导航和功能 SVG、数据表、血缘、指标、标签及 AI 图标 | 架构或业务功能 | 保留。这些元素承载架构与应用交互语义。 |

## 资源与引用

`frontend/public/brand/` 管理原始 SVG、ICO、16/24/32/48/192/512/1024 px PNG 和 Web App Manifest。Vite 将目录原样复制到应用构建。官网构建复制 SVG、ICO 和 512 px PNG 到发布目录。运行 `node website/build.mjs --check` 可逐字节核对生成物。品牌包中的 64/96/256 px PNG 目前无独立使用场景，浏览器按需从 ICO 选择内置帧。

旧默认地址只用于配置兼容、回归测试及文档说明。所有当前应用和官网头部均引用 Nebula。历史截图含拍摄时的标识。

## 浏览器证据

[应用、登录、移动菜单和中英文官网前后对照](./before-after.webp) · [16、24、32、48 px 实际渲染对照](./icon-comparison.png)

截图使用 Chromium 和 DPR 1，取自基线与分支实际页面。对照图裁取品牌相关区域。完整页面验收涵盖 1920×1080、2560×1440、1440×1024、1280×800 和 390×844。
