# DAP 全站设计语言 · Design System V2.0

本文为 DAP 新增及改造 UI 的设计依据。它描述当前产品方向和现有实现边界，不代表所有业务页面已经迁移完成。模块改造默认以一个 Issue 约定范围、一个 PR 完成交付。共享组件改造可在一个 PR 中覆盖多个消费者。保留成熟业务交互、权限和数据行为，避免为追求外观一致而重写业务逻辑。

## 1. 产品定位与页面类型

产品定位统一为 **数据资产门户 / Data Asset Portal**。全站主要有两类页面：

| 页面类型 | 主要目标 | 布局原则 |
|---|---|---|
| Portal（门户首页） | 搜索发现与资产概览 | 搜索优先，内容聚焦，层次清楚，适当留白，品牌装饰可以更突出；内容宽度受约束 |
| Workspace（业务工作台） | 查找、维护和理解业务数据 | 操作效率优先，保留适当信息密度；按任务组合表格、卡片、筛选、详情和编辑，不照搬首页 Hero 或大面积留白 |

两类页面共享同一套颜色、文字、Surface、边框、状态、焦点和主题规则，也共享应用顶栏及通用反馈语言。它们可以采用不同的信息排序、内容密度和页面节奏。首页的球体、居中搜索、统计网格和局部留白属于 Portal 构成，不是业务模块模板。

首页搜索框及范围按钮下按「问 AI 示例、指标研发、热门搜索」排列。推荐区域与统计面板共用居中宽度，搜索框保留现有宽度，三行共享左侧标题列、14px 图标和右侧可换行的胶囊列。窄屏允许标题与长文本换行，内容续行保持在同一列。问答示例直接发起普通问答，研发示例直接提交研发目标；「自定义研发目标」用按下状态表示当前输入模式，再次点击退出。研发模式下，范围按钮只选择下一次关键词搜索的范围，不提交输入或中断研发。热门搜索沿用已选范围。无配置内容的行收起，获准研发的用户仍可自定义目标。


### 1.1 三层架构

| 层次 | 负责的设计决策 | 实施入口 |
|---|---|---|
| Design System | 颜色 Token、字体层级、Surface、圆角、阴影、间距、Accent 与业务语义色；Focus / Hover / Disabled；明暗模式与密度偏好 | 优先采用第 2、3 节的现有 Token 和外观机制，局部间距沿用所属组件 |
| Application Shell | 品牌 Logo 与名称、主导航与更多菜单、全局搜索入口、语言与外观设置、用户操作、移动导航、全站 Footer、内容滚动与页面框架 | 直接复用共享 Shell，布局与回归要求见第 4 节 |
| Workspace Pattern | 页面标题与工具栏、侧栏、卡片与表格、分页、详情与表单分组、加载与错误反馈、弹窗、Toast 和业务操作按钮 | 第 5 节区分已导出的组件、模块内组合和候选模式。模块负责数据、权限与操作行为 |

## 2. 主题与外观偏好

### 2.1 当前支持和默认来源

外观偏好由 [AppearanceProvider](src/appearance/AppearanceProvider.tsx) 和 [preferences](src/appearance/preferences.ts) 管理，应用启动时由 [appearance bootstrap](appearance-bootstrap.js) 提前应用，主题 Token 在 [app.css](src/styles/app.css) 与 [kumo-theme.css](src/styles/kumo-theme.css) 中定义和桥接。

- 主题模式支持 **System / Light / Dark**。新偏好默认是 System；System 根据操作系统的 prefers-color-scheme 解析成 Light 或 Dark。
- 用户已保存的偏好优先于部署默认值。新偏好使用部署配置 VITE_DEFAULT_ACCENT；未配置或配置值无效时回落到 Purple。仓库[示例配置](.env.example)目前填写 Purple，但它不是所有部署和用户的强制默认主题。
- Accent 支持 **Green / Blue / Purple / Orange / Custom**。Blue、Orange 和自定义色会由当前主题的调色逻辑生成可读的 Accent Token；Green、Purple 的预设值在样式中定义。
- 当前[index.html](index.html)中的 Light / Purple 是启动前的初始属性。运行时偏好会在应用渲染前读取并应用，不能据此将 Light 或 Purple 描述为所有用户的默认选择。
- Compact / Comfortable 是可保存的密度偏好。Comfortable 为新偏好默认值；Compact 只在已有明确覆盖的区域改变间距，目前覆盖门户及部分目录表格、筛选栏和表单。它不是所有业务组件的全局缩放开关。见 [appearance-settings.css](src/appearance/appearance-settings.css) 与 [search.css](src/styles/search.css)。

### 2.2 Accent、品牌、语义和装饰

在设计或改造页面时区分以下含义：

1. **主题偏好**：System / Light / Dark、Accent、密度和动效偏好，是用户或部署的展示设置。
2. **品牌视觉**：由 Accent Token 表达。按钮、选中态、强调边框或 Kumo 品牌组件只有在使用对应 Token 时才随 Accent 改变。
3. **业务语义色**：success、warning、danger、info 表达结果或状态，使用各自语义 Token。Accent 切换不得把失败、警告或成功含义改成品牌色，也不得只靠颜色传达状态。
4. **页面装饰色**：背景渐变、Portal 光球和图形装饰服务于页面氛围，不代替品牌状态或业务语义。

Purple 是受支持的用户 Accent 之一；某张截图或测试选择 Purple 不表示所有用户默认使用 Purple。不要硬编码“全站默认绿色”，也不要将业务状态色接到 Accent 色族。

侧栏选中行、左侧强调线、选中数量徽标和普通占比进度条随当前 Accent 一起切换。参考稿中的具体色相由用户主题决定。例如，紫色主题下的启用比例条使用紫色，而表示“已启用”的状态点仍使用业务成功色。

## 3. Token 使用规则

### 3.1 现有全局设计 Token

全局颜色 Token 定义于 [app.css](src/styles/app.css)，Kumo 映射见 [kumo-theme.css](src/styles/kumo-theme.css)。

| 语义 | 现有 Token |
|---|---|
| 画布、背景和表面层级 | --bg、--bg-grad-1、--bg-grad-2、--surface、--surface-2、--surface-3、--panel |
| 文字 | --ink、--ink-2、--ink-3 |
| 边框与分隔 | --line、--line-2、--line-strong |
| 品牌强调 | --accent、--accent-strong、--accent-soft、--accent-soft-color、--accent-line、--on-accent、--chip |
| 业务状态 | --success / --success-soft / --success-line；--warn / --warn-soft / --warn-line；--danger / --danger-soft / --danger-line；--info / --info-soft / --info-line |
| 代码和技术内容 | --code-bg、--code-surface、--code-border、--code-text、--code-keyword、--code-field、--code-type、--code-comment |
| 字体 | --sans、--mono |
| 圆角和阴影 | --radius、--radius-sm；--shadow-sm、--shadow-md、--shadow-lg |

Kumo 桥接还定义 --dap-* 语义映射，并把它们映射到 Kumo 的颜色、字体和字号变量。--dap-* 是组件桥接层；--color-kumo-* 和其他 Kumo 变量是第三方组件契约。一般页面优先引用 DAP 全局 Token 或 Adapter，不应把 Kumo 内部变量当作新的全站设计 Token。详见 [UI Adapter README](src/ui/README.md)。

现有正文基线为 14px / 1.5；桥接字号包含 12、13、14、16px。具体标题和表格尺寸由页面及成熟业务组件承担，不把旧文档中的固定字号表当成全站 API。字体使用现有本地系统字体栈，不引入网络字体。

### 3.2 全局、组件和局部变量的边界

- **全局设计 Token** 跨页面共享，由现有 Appearance 与主题样式维护。新增全局 Token 前先说明现有 Token 为什么不能表达该语义；同一语义不得再建一份全局变量。
- **组件语义变量** 服务于 Kumo Adapter 或业务共享组件，应映射到全局 Token，并限制在对应组件或桥接层。
- **局部布局变量** 可以存在，用于一个页面或组件的布局计算。例如 [search.css](src/styles/search.css) 中作用于 Portal 的 --sp-*。定义必须有清楚的选择器作用域，不得把它宣传成全站公共设计 Token。

编写样式时优先复用现有 Token。页面不能随意硬编码主题颜色；状态、悬停和强调色均需适配 Light、Dark 和 Accent。局部尺寸和布局值可以由组件样式定义。公共工作区的尺寸 Token 及其作用域见第 4.3 节。

### 3.3 交互状态

- **Focus**：保留键盘可见焦点；优先使用 Adapter 和 Kumo 组件现有焦点表现。当前没有独立的全局 Focus Token，不要另造同义的全局颜色变量。
- **Hover**：使用对应控件已有的 Surface 或品牌强调状态；避免为单组件添加全局覆盖。主要操作不能只在 Hover 时才可发现。
- **Disabled / read-only**：保持不可操作、只读和业务状态的区别。使用控件语义与既有弱化文字 Token，不以降低透明度作为唯一说明。
- 成功、警告、危险等状态应同时有文本、图标或形状等可辨识线索，颜色只作为辅助。

## 4. Application Shell

### 4.1 Header 与主导航

门户首页、11 个业务工作台和 404 页面统一挂载 [AppHeader.tsx](src/components/app/AppHeader.tsx)，由 [App.tsx](src/App.tsx) 在 [AppShell.tsx](src/components/app/AppShell.tsx) 内提供会话、权限菜单、路由与搜索回调。业务模块不得另建 Header、主导航或复制 `.mainnav`，也不得在模块样式文件中覆盖 `.topbar`、`.brand`、`.mainnav` 或顶栏操作区按钮样式。公共 Header 的视觉规则统一归属 [app.css](src/styles/app.css) 与 [appearance-settings.css](src/appearance/appearance-settings.css)。

#### 宽屏工作空间

可视宽度达到 1200px 后，门户、业务模块和系统管理的共享 Header 启用 [WorkspaceRail](src/components/app/WorkspaceRail.tsx)。导航与账号仍由同一个 Header 渲染。菜单读取当前会话的可见项，保留「全部功能」、品牌、主题、语言与账号操作。侧栏展开宽度为 188px，达到 1400px 后为 206px，折叠宽度为 68px。顶栏高 64px。导航与布局使用 [workspace.css](src/styles/workspace.css)，目录与筛选组件使用 [catalog.css](src/styles/catalog.css)。

- 首页使用动态球体、波纹和权限过滤后的统计与快捷入口。结果页保留输入框与搜索范围，分组内继续使用原资产跳转逻辑。
- 数仓详情把原来的分层与主题域筛选移至顶栏抽屉。字段筛选仅作用于当前表，DDL、风险和修改操作沿用原有接口和权限。
- 资产目录将模块导航、业务筛选分开折叠。宽表保留列宽、固定操作列及局部滚动。分组视图可单独收起任一组。折叠操作保留当前数据、过滤条件与分页。
- 指标研发是门户的子视图。引导字段仅用于补充用户输入，多方案结果支持并排核对。指标维护使用当前可见的登记记录作口径比较，编辑预览不自动保存。
- 血缘页把业务筛选放入顶栏抽屉。DAP 负责根节点与视图选择、授权数据加载和证据展示。图谱由 Lineage Viewer 1.6.0 的 React 封装渲染，宿主仅通过公开接口设置主题、布局和交互。
- 系统管理把子导航放在内容上方。检索服务配置与模型额度分别拥有独立的保存和重试操作。窄屏采用单列。
- 低于 1200px 时恢复常规 Header。跨断点只调整导航和内容布局，不重建业务模块或清空草稿。紧凑宽度下的水平导航沿用下述规范。

#### 共有 Header 视觉不变量（以首页 V2.2 为统一基准）

同一视口、同一主题、同一语言与角色下，采用常规布局的路由共享以下 Header 样式和尺寸。

- **顶栏外框（`.topbar`）**：桌面端（`>= 769px`）采用 `width: min(1360px, calc(100% - 44px))`、`margin: 0 auto`、`min-height: 68px`、`padding: 0`、`gap: 13px`，透明背景、无底边框；移动端（`< 769px`）采用 `width: 100%`、`min-height: 58px`、`padding: 0 12px`、`gap: 6px`。
- **品牌区（`.topbar-brand` / `.brand`）**：桌面端 Logo（`.brand-mark`）为 `35px × 35px`、`border-radius: 10px`，品牌名（`.brand-name`）为 `17px`、`font-weight: 600`、`letter-spacing: -0.02em`（`<= 860px` 收敛为 `14px`），英文副标题（`small`）为 `11px`，随品牌槽的实际空间显示或收起；移动端 Logo 为 `32px × 32px`、`border-radius: var(--radius-sm)`，品牌名为 `13px` 并由 `mobile-brand` 容器查询在极窄可用宽度下自动收起。
- **主导航胶囊（`.mainnav`）**：`min-height: 44px`、`padding: 4px 8px`、`border-radius: 999px`、`1px solid var(--line)`、半透明 Surface 背景与 `--shadow-sm` 阴影，内部主导航按钮高 `34px`、`border-radius: 999px`、`12px` 字号；Hover 加深文字为 `--ink`，当前主导航项或含当前页的“更多”按钮采用标准分段胶囊选中态（`--accent-soft` 浅色胶囊背景、`--accent` 主题文字色与 `600` 字重，无底边内阴影）；保留 Adapter 的键盘可见焦点和禁用语义（如菜单加载提示）。
- **共同操作区（`.topbar-actions`）**：桌面端间距 `gap: 9px`，语言切换器 `12px` 字号，主题切换（`.theme-toggle`）、风格设置（`.appearance-trigger`）、登录按钮（`.login-cta`）、用户胶囊（`.user-chip`）及退出按钮（`.logout-btn`）统一使用 `height: 39px`、`border-radius: 999px` 与半透明 Surface 背景（图标按钮宽 `39px`）；移动端（`< 769px`）所有顶栏可点击控件（含 Hamburger、移动搜索开关、语言、主题、风格设置、登录/退出）统一为 `44px × 44px` 触控尺寸。
- **访客登录**在手机顶栏只显示登录图标，保留与当前语言一致的按钮名称，点击或按 Enter 均可打开登录框。宽度达到 769px 后，图标与登录文字同时显示。

#### 允许的页面功能差异

- **搜索槽与导航定位**：首页保留页面中央大搜索，不在顶栏渲染全局搜索，顶栏通过 `--portal-header-side` 为中央胶囊两侧预留对称空间；11 个业务工作台在顶栏右侧操作区容纳全局搜索（`>= 1200px` 默认为 `160px` 紧凑全圆角胶囊并在聚焦或有值时自动撑大为 `270px`，`769px..1199px` 为 `36px` 折叠按钮并在聚焦或有值时展开为 `196px`，`< 769px` 为 `44px` 搜索按钮触发下拉搜索栏），导航胶囊利用品牌区与操作区之间的实测可用宽度；404 页面无顶栏搜索、无侧栏与 Hamburger，直接继承同一公共 Header 外观并提供返首页入口。
- **三个区域的空间边界**：首页按默认侧宽、完整品牌自然宽度与操作区实宽三者的最大值预留对称列，扣除两处安全间距，并给导航保留至少能操作“更多”的空间。工作台在独立操作列中容纳搜索和会话控件，导航居中于剩余槽内。用户名沿用单行省略；登录、退出及搜索展开后，品牌按钮都须留在品牌列内。
- **长名称的展示顺序**：优先将放不下的菜单按原顺序移入“更多”。品牌列已达上限时先收起副标题，再单行省略自定义名称，并通过品牌按钮的提示和无障碍名称提供全称。Logo 保持固定尺寸与比例。按容器和内容实宽判断，包括语言、权限菜单、品牌、字体和缩放变化；自然宽度测量须独立于当前截断状态。移动端继续使用共享抽屉；当缩放后的可用宽度连 Logo、抽屉和操作按钮都容不下时，操作区整组换行，保留触控尺寸。
- **动态测量与收纳**：`AppHeader` 按权限取得可见菜单，通过 `ResizeObserver` 实测导航槽、菜单项及“更多”按钮宽度，动态计算主导航可见数量，其余可见项进入“更多”下拉菜单；禁止写死可见菜单数，或让导航与品牌、搜索、用户区重叠。
- “更多”菜单以视口为基准定位。打开菜单时不得增加页面滚动条、挤压主导航或触发抽屉断点。在 960px 切换英文后，仍须能用方向键访问收纳项，用 Esc 关闭菜单。
- **响应式抽屉与语言入口**：门户在 `< 769px` 启用 Hamburger 与移动模块导航抽屉；11 个业务工作台在 `< 960px` 将桌面侧栏切换为 Hamburger 抽屉（含模块导航与业务筛选），且移动搜索与抽屉互斥。工作台在 `769px..1024px` 及 `<= 22rem`（`352px`）将语言切换器收纳至侧栏/抽屉顶部，为顶栏导航与搜索留出空间。

### 4.2 Footer 与主内容滚动

全站 Footer 由 [App.tsx](src/App.tsx) 的共享 `footer` JSX 提供一个 `contentinfo` 区域。首页产品名取 `branding.site.display_name`，其他页面取 `branding.site.title`。版本文本、Release 链接和 GitHub 项目入口分别读取 `APP_RELEASE_METADATA.version`、`releaseUrl` 和 `repositoryUrl`；保留现有构建元数据来源和新窗口链接语义，禁止在业务页硬编码版本。见 [Release 元数据](src/config/releaseMetadata.ts)

「系统管理 → 站点品牌配置 → 页脚设置」通过共享 Kumo Switch 和 Field 维护 `site.show_footer_external_links`。默认开启，同时显示 Release 版本链接和 GitHub 入口。关闭后版本显示为普通文本，品牌与版本继续居中。Remote 首次读取公共品牌配置期间先显示品牌和版本文字，切换语言时沿用最近确认的外链设置。关闭状态下检查页脚没有可聚焦链接、外链图标或额外占位。

| 页面 | DOM 与滚动归属 | 回归观察点 |
|---|---|---|
| Portal 首页 | Footer 在 `main.portal-home-main` 内，位于 `.main-inner` 之后 | 短内容随布局靠底；内容较长时随主区滚动，在统计面板之后可见 |
| Workspace | Footer 在 `.body` 之后，与其同属应用外壳；主区独立滚动 | 短页页脚与外壳底部对齐；长页滚到底仍可见最后一行、分页或保存按钮，Footer 不覆盖内容 |

两处沿用同一组样式：继承应用字体，小号次级文字（`--ink-2`），内容居中、紧凑排列；透明背景，以留白与正文分隔。链接 Hover 使用 `--ink`，键盘焦点使用 `--accent-line` 轮廓。保留底部安全区间距；移动端允许产品名与链接合理换行，检查两条链接均在可视宽度内且可操作。每个模块 PR 必须回归 Footer；符合契约时直接复用。

### 4.3 公共 Workspace Grid

[模式注册表](src/config/workspaceLayout.ts) 为每个路由模块声明布局。[App](src/App.tsx) 将模式写入现有 `.body` 的 `data-workspace-layout`。新增业务模块需显式选择模式，详情、表单和子路由继承所属模块。首页及 404 不设置该属性。

| 模式 | 使用模块 | 桌面宽度 |
|---|---|---|
| Standard | 上游卸数、数据仓库、词根管理、指标维护、手工码值表、下游推送、报表管理、API 资产、系统管理 | 两侧安全留白之间的可用宽度，上限 1656px |
| Wide | 字段映射、血缘分析 | 两侧安全留白之间的全部可用宽度 |

从 960px 起，[公共样式](src/styles/app.css) 将 `.body` 居中。唯一的 Grid 行和右列均为 `minmax(0, 1fr)`，左列承载 `aside.sidebar > .sidebar-panel`，右列承载 `main.main > .main-inner`。标题、工具栏、列表和分页使用同一内容边界，各模块禁止单独居中整个主体或覆盖 Shell 的列宽、间距、上限和外边距。业务内部的树、详情面板、阅读行宽和卡片网格可以按内容布局。

| Shell 局部 Token | 取值及用途 |
|---|---|
| `--workspace-max` | Standard 1656px，Wide 100% |
| `--workspace-rail` | 230px，可见侧栏面板宽度 |
| `--workspace-gap` | 24px，从面板右缘量到业务内容左缘 |
| `--workspace-edge` | 960–1199px 两侧各至少 16px，从 1200px 起各至少 24px |
| `--workspace-paint` | 主区滚动盒两侧各扩 8px 并以等量内边距抵消，为焦点环和阴影保留绘制空间 |

在 2560px 视口下，Standard 外侧各留 452px、主体宽 1402px，上游保持三列。Wide 外侧各留 24px、主体宽 2258px。两种模式与第 4.1 节的 1360px 顶栏共享水平中轴。主区独立纵向滚动，宽表在表容器内横向滚动，吸附滚条跟随表容器边界。侧栏业务内容与底部摘要的滚动约定见第 5.3 节。

指标和报表列表在视口宽度达到 1100px 时将操作列固定在表格右侧。无需先横向滚动即可用键盘或指针访问行操作，横向滚至末端可读取登记日期和关联引用。较窄屏幕沿用可滚动表格和移动卡片。

指标和报表编辑页在字段获得焦点时留出滚动空间，避免当前控件被顶栏、页脚或保存栏遮住。视口高度大于 460px 时，操作栏吸附在主区底部。高度不超过 460px 时，操作栏随表单滚动，键盘切换到取消或保存按钮时在上方为失败提示留出空间。

表单通知优先显示在操作栏上方。滚动后若顶栏与操作栏之间放不下完整提示，且下方空间更大，通知移至操作栏下方。共享 ToastHost 在消息加入通知区时即按实际高度定位，避免提示从操作栏上淡入。后续滚动和尺寸变化仍按帧更新，保留关闭按钮和原有表单操作。

报表编辑页为关联表和指标的候选列表预留高度，列表内独立滚动。加载提示、空结果和候选项共用这块空间。候选加载完成或失败时，正在按下或通过键盘聚焦的取消、保存按钮保持在原位。

Remote 模式下，报表字典中的选项返回后即可使用。已有报表也会补充候选值，页面在两路加载结束后才提示哪些选项为空。字典加载失败时保留错误说明和重试入口。

系统菜单表格的说明列随主区可用宽度伸缩，为纵向滚动条留出空间。桌面表格保留至少 300px 的说明列。空间不足时仍可横向滚动，移动端沿用卡片布局。

有菜单读取权的用户可查看全部七个数据列和翻页。新增、排序、编辑、状态变更及编辑表单中的删除操作使用 `system:menu:write`。持有该权限时，桌面表格右侧保留 240px 的操作列。只读视图保留排序值，隐藏写入口。菜单维护与业务资产编辑权限相互独立，实际授权由服务端逐次核验。

在编辑框中输入菜单编码确认删除。取消或删除失败时保留草稿。删除成功后移除对应行，只关闭该菜单的编辑框，不影响已切换到的其他草稿。若列表刷新失败，页面会提示删除已完成，请重新加载以更新列表和总数。

低于 960px 时工作台采用单列主区与原有固定抽屉，取消双栏轨道、列距和桌面外边距；主内容沿用窄屏内边距（390px 时两侧各 12px）。抽屉的键盘焦点、遮罩和滚动规则见第 5.3 节。

## 5. Workspace Pattern 与组件选型

### 5.1 组件选择顺序

默认按以下顺序评估：

1. 已有 DAP UI Adapter（见 [Adapter API](src/ui/README.md)）。
2. 已有 DAP 业务共享组件（见 [common exports](src/components/common/index.ts) 和 [sidebar exports](src/components/sidebar/index.ts)）。
3. 已有成熟业务专用组件。
4. 具备正确语义和可访问名称的原生 HTML。
5. 在确认现有能力不足后，才新增共享组件或引入依赖。

对于高度专用的编辑器、数据表格、字段映射和血缘画布，维持成熟业务组件可以优先于新建通用抽象。禁止为了视觉统一而重写成熟业务逻辑或改变筛选、分页、编辑、保存和权限行为。业务页面禁止直接依赖 Kumo 深层组件路径；Kumo 深层导入限于 Adapter 实现与仓库明确的测试、Fixture 或兼容性探针。

### 5.2 已有组件与模式建议

| 页面区域 | 当前可用能力 | 使用边界 |
|---|---|---|
| PageHeader | [PageHeader](src/components/common/FormPageParts.tsx) | 现有业务共享标题、返回/面包屑、标题、副标题和状态；不含通用工具栏插槽。列表页当前也有自己的标题组合 |
| PageToolbar | 尚无通用共享 API | 作为页面模式建议：将搜索、筛选、排序、视图切换和主要操作放在清楚的工具区域；在窄屏允许换行或调整位置 |
| FilterSidebar | [sidebar/common](src/components/sidebar/common/SidebarFilterGroup.tsx) 中的 SidebarFilterGroup、StatusFilterGroup、SidebarActionGroup | 已有筛选栏和状态/操作分组；各模块保留自己的筛选值与权限语义。说明面板或模块导航侧栏不要强行套用 |
| CardGrid | [CardGridView](src/components/common/CardGridView.tsx)、GroupView 和 ViewModeSwitcher | CardGridView 是业务卡片列表模式；Kumo Adapter 的 Grid 是布局网格，不是资产卡片或表格 |
| DataTable | 没有通用 DAP DataTable Adapter | 复用现有模块表格。让列、状态、行操作适配真实任务密度；不要因“全站统一”重写专用表格 |
| Pagination | [TablePagination](src/ui/TablePagination.tsx) | 受控分页表现层；页面继续拥有请求、筛选与分页状态 |
| DetailSection | 没有通用共享 DetailSection API；有 [MetaItem](src/components/common/MetaItem.tsx) | 用清晰的小节标题组织详情字段；需要时组合 MetaItem，不要假定存在全局 Section 组件 |
| FormSection | [FormSection](src/components/common/FormSection.tsx) | 仅负责表单区块标题和内容，不管理值、校验或提交状态 |
| Modal / Dialog | [Dialog、FormModal、ConfirmDialog](src/ui/index.ts)；另有历史业务共享弹窗路径 | 新建通用交互优先评估 Adapter。表单错误和保存状态由调用页负责。common 中同名 FormModal 是不同实现/API，必须确认导入路径；现有业务弹窗可在迁移 Issue 中单独评估 |
| Loading / Empty / Error | Adapter 有 LoadingState、EmptyState、ErrorState 和 Banner；[common/StateCards.tsx](src/components/common/StateCards.tsx) 也提供同名业务状态组件 | 两套 API 并存，先沿用页面已依赖的稳定组件；新增公共控件时明确导入来源，不声称已全站迁移 |
| Toast | [UI Adapter](src/ui/index.ts) 统一导出 toast 与 ToastHost | 应用入口已经挂载 ToastHost；页面调用 toast，不重复挂载 Host |

### 5.3 工作台的一致表达

Workspace 页面使用统一的标题层级、工具区域、Surface、表格分隔、表单字段、状态和反馈语言。保持列表信息可扫描、操作可预测、详情分组清楚；使用实际任务需要的列、摘要、筛选和行操作。卡片只用于适合比较或浏览的内容，不能为了低密度而把可读表格强制改为卡片。

移动列表卡片的 `td::before` 占标签列，多段值应共用一个容器。数仓粒度与说明跟随业务名称，指标路径跟随口径，报表引用计数与分隔符都在右侧值列排版。

Form 编辑流程应让标题、字段分组、校验、未保存状态和保存/取消操作清楚。继续保留页面既有确认、权限和错误语义。状态只读展示与状态编辑控件分开；不得用可交互 Switch 冒充只读状态标签。

#### Workspace 参考矩阵

上游卸数是已落地的视觉参考。标题与工具栏、卡片表面、表格分隔、页面间距、操作层级及信息密度可以复用；字段、DOM 和流程由本模块任务决定。数据仓库保留专用表编辑器，字段映射保留宽表与字段编辑，血缘分析保留画布，下游推送保留任务管理流程。

| 设计区域 | 当前参考实现 | 复用原则 |
|---|---|---|
| Header / Footer | [AppHeader](src/components/app/AppHeader.tsx)、[App.tsx](src/App.tsx) | 直接复用唯一公共组件，按第 4 节回归 |
| 工作台标题、工具栏与表格 | [UpstreamList](src/components/upstream/UpstreamList.tsx) | 参考标题、视图切换、主次操作与行信息层级 |
| 筛选侧栏 | [UpstreamSidebar](src/components/sidebar/UpstreamSidebar.tsx) | 共享外框由 Shell 提供，筛选维度和操作由模块提供 |
| 卡片 | [CardGridView](src/components/common/CardGridView.tsx) | 已有卡片视图优先复用，摘要由模块提供 |
| 分页 | [UpstreamView](src/components/views/UpstreamView.tsx) 使用 TablePagination | 复用 Adapter，页码、筛选与取数仍归业务页 |
| 详情 | [UpstreamDetail](src/components/upstream/UpstreamDetail.tsx) | 参考字段分组、状态与操作位置 |
| 新增与编辑 | [UpstreamEditor](src/components/upstream/UpstreamEditor.tsx) | 参考控件、分组、校验和保存反馈 |

#### 侧栏类型与筛选交互

先确定侧栏用途。筛选型组织维度、计数与重置；导航型标识当前位置与可到达的入口；资产树 / Schema 树保留父子层级、展开与节点选择；复杂编辑器专用侧栏保留其上下文、编辑与定位行为。后三类沿用公共文字、选中、焦点及滚动规则，各自决定内容结构。

筛选型侧栏按维度命名分组，数量徽标对应同一统计口径。适用时提供清空筛选入口，恢复该模块默认条件；默认条件下应禁用清空。维护入口沿用权限判断。业务统计摘要按需展示，上游的系统覆盖统计仅适用于有对应全量数据的任务，禁止为填充侧栏推算缺失指标。

桌面 Workspace 侧栏复用 [App.tsx](src/App.tsx) 的透明轨道及单一毛玻璃主容器。Shell 负责宽度、圆角、边框、阴影、断点和抽屉；毛玻璃使用主题 Surface、半透明背景和模糊，缺少模糊支持时回落到不透明 Surface。各模块在同一主容器内组织 Section，以标题、留白和轻分隔线区分。专用树可以保留列表滚动、缩进和层级。维护操作和摘要沿用外框表面。

同级数量靠右对齐，选中项同时具有可见标记和适用的读屏语义。Accent 用于选中、焦点和进度，业务状态保留语义色。适配 Light / Dark 与全部 Accent。

移动端复用同一主容器和 Shell 抽屉。数据仓库、指标与报表的列表页在同一抽屉按钮内显示“筛选”提示，保留原有移动导航入口和焦点返回。门户在 769px 切回桌面导航，工作台在 960px 切回桌面侧栏。关闭的抽屉退出 Tab 顺序。保留 Escape、焦点返回、滚动、移动搜索互斥和安全区；提交筛选、导航或选择节点的控件按既有行为收起抽屉，搜索和展开等就地操作保留抽屉。门户抽屉提供主导航，工作台抽屉同时提供本模块内容和可达的进度区域。

**侧栏底部进度区域**由 [ModuleSidebar](src/components/app/ModuleSidebar.tsx) 统一提供。常规高度下业务区独立滚动，底部区域常驻；短屏允许面板整体滚动，保证末项、维护操作和读屏状态可达。已有真实业务进度的模块在底部展示原指标，例如上游卸数的「系统覆盖摘要」和系统启用比例。其他模块通过 [getModuleReadinessSkeleton](src/components/sidebar/common/moduleReadiness.ts) 与 [ModuleReadiness](src/components/sidebar/common/ModuleReadiness.tsx) 展示「模块就绪度」状态、已确认口径说明和空轨道。每个模块的底部区域只展示对应的一项进度。

后续对接 dap.overme.cn 时，DAP 与官网应消费同一就绪度指标 ID、定义和权威计算结果。各模块统一基于模块主表（或既有预聚合统计）计算，不下钻扫描深层明细子表，带启停状态的模块分母仅计入已启用（`enabled`）资产：

| 模块 (`moduleId`) | 指标 ID (`metricId`) | 统计主表 | 分母（有效总量） | 分子（计入就绪条件） | 侧栏口径说明 (`definition`) |
|---|---|---|---|---|---|
| `upstream` | —（系统覆盖摘要） | `p_upstream_system` | 上游系统总数 | 已启用上游系统数 | `已启用 X 个上游系统`（附类型覆盖） |
| `data-warehouse` (`dwm`) | `table_readiness` | `p_asset_table` | `is_deleted = 'N'` 的数仓表总数 | 已填 `owner_name` 且已填 `table_desc` | `计入：有负责人和表说明` |
| `mapping` | `field_mapping_coverage` | `p_field_mapping_field` | 有效源字段总数 | 已配置目标字段与映射规则 | `计入：已完成目标字段映射` |
| `root` | `root_definition_readiness` | `p_root_item` | `is_deleted = 'N'` 的词根总数 | 已填 `root_en_name` 且已填 `root_desc` | `计入：有英文全称和词根说明` |
| `indicator` | `metric_definition` | `p_indicator_item` | `is_deleted = 'N'` 且 `status_code = 'enabled'` | 已填 `caliber_desc` 且已绑定出数表（`source_asset_id` 或 `result_table_name`） | `计入：有口径文本和出数表` |
| `codeTable` | `code_table_readiness` | `p_manual_code_table` | `status_code = 'enabled'` 的已启用码表总数 | 已填 `owner_name` 且已填 `remark` | `计入：有负责人和码表说明` |
| `report` | `report_asset_link` | `p_report_asset` | `is_deleted = 'N'` 且 `status_code = 'enabled'` | `related_tables_json` 或 `related_indicators_json` 非空 | `计入：已关联具体表或指标资产` |
| `apiAsset` | `api_asset_link` | `p_api_asset` | `is_deleted = 'N'` 且 `status_code = 'enabled'` | `p_api_relation` 存在至少 1 条关联资产 | `计入：已关联具体表或指标资产` |
| `push` | `push_job_readiness` | `p_push_job` | 已启用系统下 `is_deleted = 'N'` 且 `enabled_flag = 'Y'` 的推送作业数 | 已填 `source_path`、`target_path` 和 `job_desc` | `计入：已填写源/目标路径和作业说明` |
| `lineage` | `lineage_snapshot_coverage` | `p_asset_table` | `is_deleted = 'N'` 的数仓表总数 | 当前激活血缘快照已覆盖的数仓表数 | `计入：已导入快照的表占比` |
| `system` | `null` (`not_applicable`) | — | — | — | `此模块不适用该指标。`（侧栏默认隐藏不展示） |

展示契约包含模块 ID、指标 ID、展示标题、口径说明、可空的分子、分母、百分比和更新时间。已确认口径且可信全量计数与正分母齐备时，展示生产方给出的百分比。业务指标、当前页数量、查询结果和官网示意比例均不得用作就绪度依据。

可计算的结果使用带标签的确定进度；等待已接入的数据时使用不定进度。口径待确认、待接入、统计暂不可用和不适用时，使用状态文字和空轨道。空轨道没有数值或进度条语义。业务摘要标明统计范围并沿用权威数据源；分母为零时保留实际数量和空轨道。


### 5.4 状态、行操作和表单文字

- 业务状态优先复用 [common/StateCards.tsx](src/components/common/StateCards.tsx) 导出的 StatusBadge 与业务映射；通用语义提示使用 UI Adapter 的 Badge / Status。列表中的只读状态不做成开关，Switch 只用于实际可编辑的表单值。
- RowActions 是现有的业务共享行操作组合。适用时保留其查看、编辑、启停、附加动作顺序以及既有确认流程；不为统一样式绕开确认或把删除直接塞入普通行操作。删除使用页面已有的明确危险操作与确认流程。
- 表单示例值采用“例如：示例”的全角冒号格式；请输入、请选择、搜索等指令型提示直接说明操作，不加示例前缀。可编辑数据表格中的单元格提示应保持简短。该规则是后续改造的文案基准，不表示既有页面都已扫描或完成迁移。
- 标识符、表名、字段名和代码适合时沿用等宽字体；需要对齐比较的数值列使用等宽数字。不要为了套用固定样式影响可读性或业务数据本身。

### 5.5 AI 问答结果

- 使用公共 `Surface` 建立统一主卡片，与结果 Tab 区域等宽。卡片采用语义表面背景、`--line` 轻量边框和 `--radius` 圆角，桌面内边距 24px，600px 及以下为 16px。标题、状态、正文、检索提示、已核实引用和执行过程共享卡片内边距。正文可限制行宽，功能区按同一内容边界对齐，以留白和细线分区。
- 标题与执行状态之后展示回答正文和核心结论，其后是已核实引用、检索与核实过程。研发排查入口放在过程内的完整步骤中，沿用诊断脱敏和现有访问条件。问题上下文以已提交内容为准，输入框内容变化后可在结果中识别原问题。
- 正文以 `--ink`、16px 和 1.75 行高为基准，设置合理的阅读宽度、段落间距和列表缩进。辅助文字和引用元信息使用 `--ink-2`，配合字号、间距和 `--line` 区分层级。必要的状态用文字表达。浅色和深色模式沿用相同语义 Token，正文字色与实际背景的对比度至少达到 4.5:1。
- 尊重回答原文的 Markdown 语义。加粗沿用原始标记，技术标识和代码块使用 `--mono`。回答内标题从三级开始，列表保留项目符号或序号。宽表和代码块只在自身区域横向滚动，并支持键盘操作。纯文本保留换行。模型输出的 HTML、链接和图片以文本呈现，资产入口来自已验证的目录引用。
- 引用默认显示紧凑的资产名称、类型与证据关系，并在区块标题汇总数量和核实状态。直接相关证据与相关线索分别标明。类型和名称都相同时，在跳转按钮中补充可换行的来源标识。同名引用的展开按钮也要有可区分的读屏名称。目录信息、范围与证据依据按条展开，资产跳转和展开分别操作。
- 执行中就地展示实时阶段及取消入口。命中列表按返回的资产类型标注。结束后默认折叠过程，保留已知的表和字段数量及来源可追溯摘要。仅核实报表、指标或 API 时，使用权威核实完成时报告的资产数量。完成态保持同一回答容器和阅读位置。中英文与窄屏允许辅助标签换行，资产跳转和详情操作均可触达。

## 6. 响应式与信息密度

- **Desktop**：Portal 保持搜索主次和内容宽度约束；Workspace 把空间给真实表格列、筛选和详情，同时控制表单及长文本宽度。
- **2K / 高分辨率**：可以展示更多有用列或并排信息，但不要无限拉伸首页、表单或单段文字。Portal 已有局部宽度变量与高视口间距规则，业务页面不应复制这些变量。
- **Tablet**：工具栏、筛选和操作可换行、折叠或调整顺序；主要操作和当前筛选仍须可发现。
- **Mobile**：先确保关键操作、字段和状态可访问。宽表允许受控横向滚动；可用 [WideTableScroll](src/components/common/WideTableScroll.tsx) 和模块现有窄屏模式。不能隐藏唯一操作，也不要只靠 Hover 展示操作。
- **Compact / Comfortable**：Comfortable 是偏好默认值。Compact 仅按当前代码的显式覆盖生效，不能假定它影响所有业务页面。密度调整不得破坏可读性、键盘焦点或移动端触控操作。

页面窄屏适配应保留原有权限、筛选、分页、编辑和保存行为。具体断点和像素值由实际布局和页面证据决定，不在此文档中臆造为全站规范。

## 7. CSS 与主题桥接约束

### 7.1 加载与 @layer

[应用入口](src/main.tsx) 和[独立浏览器测试入口](e2e/fixtures/ui/main.tsx) 共用[全局样式顺序](src/styles/global.ts)，先加载 Kumo standalone、app.css 和各模块样式，最后加载 kumo-theme.css。Kumo 主题桥接依赖在 Kumo 和 DAP 全局/模块样式之后加载，并负责 Token 映射。

app.css 的盒模型和间距 Reset 有意将间距重置放在 @layer base 中，以保留 Kumo 控件的间距规则。新增或调整 CSS 时维持现有层级和入口顺序；不要增加未评估的全局 reset。Kumo Select 的原生 select 样式冲突已有局部处理：Adapter 会移除旧的 sel 类，样式中 .sel 继续服务原生控件。回归用例在 [select-reset.spec.ts](e2e/select-reset.spec.ts)。

### 7.2 样式归属

- app.css 承载全局 Token、应用 Shell 和仍未迁移的共享旧样式。
- 各业务模块样式文件承载对应模块规则；规则应以模块根类或明确组件类为作用域。
- src/ui 下的 ui.css、overlays.css、feedback.css、formErrors.css、TablePagination.css 归 Adapter 组件所有。
- kumo-theme.css 只桥接主题 Token，并包含少量明确针对 Kumo 控件的修正；不要把它当成普通业务页面覆盖文件。
- 避免宽泛的标签选择器或全局类覆盖来修复单一组件。优先修复组件自身的 class 和作用域。
- 避免不必要的 !important。桥接文件内已有针对 Kumo 品牌按钮内部变量的定点覆盖属于现有第三方适配；新增覆盖须有明确组件和回归依据。

### 7.3 修改前盘点与回归范围

| 修改位置 | 提交前必须确定 | 改动后必须验证 |
|---|---|---|
| 模块 CSS | 以模块根类限定规则；确认选择器实际命中哪些视图 | 本模块相关列表、详情、表单、状态与断点 |
| 共享组件及样式 | 搜索导入、重导出、调用点及同名 CSS 类，列出所有直接消费者 | 每个直接受影响模块的对应视图和交互 |
| 全局 app.css | 列出受影响选择器、页面和状态；单页问题先在模块作用域解决 | 对照影响清单回归，涉及 Shell 时同时覆盖首页与工作台 |
| Kumo Adapter / 主题桥接 | 组件兼容问题优先在 Adapter 定位，区分原生控件与 Kumo 控件 | 运行对应 Adapter 用例并检查真实调用页 |

涉及 Reset、主题桥接、全局按钮、通用表格、Header / Footer 或全局弹窗层级时，PR 必须列出影响范围与回归证据。单个业务页的偶发样式问题应在所属页面处理。

## 8. 业务模块完整交付

默认一个模块使用一个 Issue 和一个 PR，可在同一任务内分步开发。除非 Issue 明确列出缩小的范围及原因，PR 必须覆盖所有实际存在的主要视图；仅修改列表页只能作为局部交付。共享 Shell 或组件改造按实际影响范围定义交付矩阵，覆盖全部直接消费者的相关视图及交互。

### 8.1 在 Issue 中填写交付矩阵

逐行填写实际入口、用户角色、适用要求和验收路径。功能不存在时记录“不适用”及依据，不为凑齐矩阵新增卡片模式、详情抽屉或统计。应验收而缺少证据的项目标为 `UNVERIFIED`。

| 页面或状态 | 范围与验收动作 |
|---|---|
| 模块入口 | 必查。由实际导航进入，核对标题、当前模块和初始视图 |
| 列表、卡片 | 分别盘点；存在则必须改造，保留原有视图切换、字段和行操作 |
| 详情 | 存在则必须改造，核对分组、返回和有权限的操作 |
| 新增、编辑 | 分别走通已有入口，改造现有表单并核对校验、保存、取消与反馈 |
| 筛选 | 存在则必须改造，核对选中、组合、清空与结果计数 |
| 排序与分页 | 存在则必须验收，检查变更条件后数据、页码与总数一致 |
| 弹窗与抽屉 | 存在则必须验收打开、确认或取消、关闭与焦点返回 |
| Loading、Empty、Error | 分别验收等待、真实空数据、加载失败及已有恢复路径；记录缺失的状态表达 |
| 权限不足 | 按实际菜单、直达入口及操作权限验收拒绝或只读表现 |
| Header、Footer | 分别回归第 4 节契约，复查短页、长页及页末操作 |
| 移动端 | 必须实际操作导航、筛选、详情与已有编辑入口，检查滚动和遮挡 |

### 8.2 一个模块从盘点到交付

1. **A · 开发前盘点**。阅读最新本文和 [UI Adapter README](src/ui/README.md)。从路由、组件和权限判断填写矩阵，记录共享组件消费者、CSS 依赖、既有业务流程、视觉参考与完整实施范围。
2. **B · 完整实施**。依矩阵完成主要视图，保留原有功能、权限和数据行为。优先复用共享能力，隔离模块样式，仅在现有能力不足时引入抽象。
3. **C · 双重验收**。按第 9 节执行技术检查与视觉对照，覆盖 Shell 和所有直接受影响的共享组件消费者。
4. **D · PR 交付**。关联 Issue，填写范围与实际改造页面、共享组件变更、CSS 影响范围、测试结果、截图或可靠视觉证据、未验证项、已知风险、CI 状态和视觉验收结论。技术检查全部通过且用户确认视觉效果后才建议合并；不得自动合并。

## 9. 技术与视觉验收

**技术验收**记录 TypeScript、ESLint、单元测试、构建、相关 Playwright E2E、业务回归及 CI 的实际结果。业务回归按矩阵走通权限、筛选、分页、编辑与保存等已有路径。

**视觉验收**单独给出结论。用实际截图对照第 4、5 节，检查标题与工具栏的主次、侧栏选中、卡片与表格密度、按钮与状态、Header / Footer、长文本、主题和页面滚动。Workspace UI PR 至少选取一个已有 Workspace，在相同视口和外观下对照侧栏轨道、主容器和 Section，检查桌面侧栏等高、底部进度区域的位置与读屏状态、H1 字号与行距、重复背景，以及各自业务操作和响应式行为。即使 CI 全绿，仍须审阅截图并实际操作。移动端除检查文档宽度外，还须点开菜单、抽屉与弹窗，操作关键控件，滚至末项并检查关闭、焦点和底部按钮可达性。

### 9.1 代表性覆盖矩阵

| 维度 | 如何取样与记录 |
|---|---|
| 视口 | 推荐基线为 1920 × 1080、2560 × 1440、1440 × 900、768 × 1024、390 × 844。桌面检查 Shell 与主内容同屏，平板检查收纳或换行，手机实际展开抽屉并滚动长列表 |
| 语言 | 切换中文与英文，重点看 Header、工具栏、按钮、表头、筛选项、字段标签和弹窗。用较长文本检查截断、换行及操作区重叠；现有翻译缺口单列 |
| 主题 | 覆盖 Light、Dark、System（核对跟随系统），以及 Green / Blue / Purple / Orange 和合法 Custom（如 `#307B86`）。在同页切换绿、紫核对选中项、徽标及已有进度条同步响应；成功、失败和警告仍可辨认 |
| 密度 | 切换 Comfortable / Compact，在有显式覆盖的目录行、筛选或表单等处比较间距，注明实际生效区域 |
| 权限 | 覆盖游客、管理员及模块实际支持的其他受限角色。核对菜单数量、直达入口、可见操作与权限不足反馈 |
| 交互与数据 | 分别触发 Loading / Empty / Error、Disabled / Hover / Focus；有写入流程时验证 Saving、Success / Failure、错误后恢复与重复提交保护的实际表现 |

每个完整模块 PR 必须提供主要业务视图的桌面实图，并包括代表性移动端、深色模式截图。图片标注页面、视口、语言、主题 / Accent、密度、角色和关键状态，可由一张图覆盖多个维度。按风险分配组合，无需全量笛卡尔积；记录实际样本，未实际验证的项标为 `UNVERIFIED`。可复用与提交匹配的 Playwright 截图或 CI Artifact，在 PR 中关联证据；长期规范引用测试源码。

### 9.2 既有证据与覆盖边界

| 现有回归入口 | 已覆盖的代表性行为 |
|---|---|
| [Workspace Grid](e2e/workspace-layout.spec.ts) | 11 个模块、四档桌面与 390px 抽屉的可见边界、两种模式、宽表与画布回归 |
| [共享 Shell](e2e/shared-shell-visual.spec.ts)、[Footer](e2e/app-footer.spec.ts) | 首页、上游、数据仓库的胶囊与页脚样式对照；首页页脚随内容滚动、工作台短页靠底和长页不遮挡、链接目标与主题可读性 |
| [Header 导航](e2e/header-navigation.spec.ts)、[移动侧栏](e2e/sidebar-shell.spec.ts) | 导航槽几何、更多菜单、游客与管理员入口、移动搜索、抽屉关闭和焦点返回 |
| [上游工作台](e2e/upstream-visual.spec.ts) | 列表与卡片、详情、新增与编辑、筛选重置、访客维护入口、侧栏滚动与摘要、代表性外观组合 |
| [外观设置](e2e/appearance-settings.spec.ts)、[Select Reset](e2e/select-reset.spec.ts) | 预设与自定义 Accent、目录行密度，以及分页和业务筛选 Select 的间距与点击 |

此表标明测试断言的范围。通过结果应追溯到对应提交的运行记录；新模块的具体页面、角色、双语文本与异常状态仍须在该模块 PR 中取证，不能继承上游的验收结论。

### 血缘探索工作区

血缘模块在第 4.3 节的公共注册表中使用 Wide 模式。页头、业务侧栏、移动抽屉、模块就绪度和页脚仍由 Shell 管理。血缘模块在槽内排列有界查询、当前子图、视口工具和可收起的证据面板。桌面展开面板时画布让出一列，手机默认使用可切换至图谱的子图资产清单。窄屏面板顺排在工作区下方，关闭后焦点回到详情按钮。

首次载入及画布尺寸变更时适配查询结果。「定位」单独聚焦根邻域。资产树列出当前子图的表，可按显式 Schema、业务名称或物理名称检索；无 Schema 的表归入未分类。快照总数在快照信息中查看，已覆盖的数仓表占比由共享就绪度接口维护。

节点卡片复用上游 lineage-viewer PR #10 的结构化渲染及主题。业务名、物理名、显式 Schema 与分层来自节点元数据。卡片省略的长名称可在详情读取，键盘可在面板选择子图资产并展开关系证据。缺少目标模块访问权或可核对的目录身份时，隐藏对应的资产跳转。

[正式页面与隔离 Remote 实测](../docs/lineage-workbench.md)

## 10. 品牌标识 DAP Nebula

- **名称与寓意**。DAP Nebula（数据星云）是标识设计名称。星云表示汇聚的数据资产，分支表示可追踪的数据血缘，标签表示分类与治理。产品名称为数据资产门户（Data Asset Portal），简称 DAP。
- **资源位置**。[brand/](./public/brand/) 中的 [logo.svg](./public/brand/logo.svg) 是唯一视觉母版。官网使用 SVG，应用的导航、登录和系统设置小图使用确认包中的 96 px PNG；浏览器使用多尺寸 `favicon.ico`；移动端快捷方式使用 `logo-192.png`，Web App Manifest 使用 192 与 512 px PNG；README 使用透明底 `logo-512.png`，高清展示使用 `logo-1024.png`。
- **主题与比例**。浅色、深色、跟随系统以及官网现有配色使用同一透明图案。保持正方形与母版留白，禁止重绘、改色、裁切图案、嵌入位图仿造 SVG、添加圆环或在各模块维护独立品牌母版。
- **尺寸与安全间距**。应用桌面与移动导航保持原有 35 和 32 px 图标框，认证弹窗图标框桌面为 40 px，移动端为 32 px。应用桌面与官网顶部的图标与标名字间距保持 11 px，应用移动端沿用 Shell 的移动间距。官网顶部为 36 px，页脚在原有标识框中居中显示 24 px。README 以 112 px 正方形展示，并复用标题区块的留白。
- **小尺寸**。使用确认包中的 16、24、32、48 px PNG 或 ICO 原生帧检查轮廓与辨识度。标签内部线条可随缩小自然弱化，保留构图和色彩。App Manifest 使用 `purpose: any`，快捷方式从根路由启动。
- **默认与自定义**。应用优先使用管理员上传的内容寻址图片和独立维护的中英文名称。缺失或无效配置使用内置默认 Logo 和 Favicon，无法加载的自定义 Logo 回退到内置 SVG。保留值中的旧默认路径按字段映射到 Nebula 默认值，读取时不写入数据库。内置图片视 Vite base 解析，上传图片沿用同源 `/static/branding/`。
- **发布与同步**。更新时从同一份已确认的品牌包整体替换应用目录的母版和受管理衍生文件，保留原始字节。运行 `node website/build.mjs` 将 SVG、ICO 和社交分享 PNG 同步到官网发布目录并生成页面，再运行 `node website/build.mjs --check` 检查页面与复制资源。核对 PNG 的透明度、各尺寸和 ICO 帧，并在真实浏览器中检查浅色、深色和小尺寸渲染。
