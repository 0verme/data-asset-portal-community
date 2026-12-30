# 模块清单

> 本文描述当前已实现模块的页面、职责、接口入口与数据表。完整端点及请求 / 响应契约见唯一 API 主文档 [api-contract.md](./api-contract.md)。

## 总览

门户首页和下表 12 个业务导航模块构成 13 个一级功能模块。菜单是否启用、展示顺序以及位于主导航或“更多”区域，均由系统菜单配置决定。下表把 **Source / Runtime / Schema / Demo** 分开：源码模块默认 route、repository-module capability contract、schema、seed、search 和统计 contract 一致；外部执行能力和实例菜单可见性另行表达。

| 菜单 | Source / 前端视图 | Current remote API | Schema / seed / Demo 状态 |
| --- | --- | --- | --- |
| 上游卸数 | `UpstreamView.tsx` | `/api/upstreams/*` | canonical baseline/migration + demo seed；实际连接需要外部上游配置 |
| 数据仓库 | `AssetView.tsx` | `/api/assets/*` | `backend/schema` baseline；Community seed；remote 与 mock 均可展示 |
| 字段映射 | `FieldMappingPage.tsx` | `/api/field-mappings/*` | mapping core 表在 baseline；变更日志 DDL 为补充；Community seed |
| 血缘分析 | `LineagePage.tsx` | `/api/lineage/*` | canonical `p_lineage_*` baseline/migration + demo snapshot；Remote 始终使用 `ASSET_DB_PROFILE`，无 ACTIVE 快照时为空状态 |
| 词根管理 | `RootView.tsx` | `/api/roots/*` | `backend/schema` baseline；Community seed；remote 与 mock 均可展示 |
| 指标维护 | `IndicatorView.tsx` | `/api/indicators/*`、`GET /api/indicator-path/tree`、`GET /api/assets/references/tables`、`GET /api/assets/references/fields` | indicator item/path baseline；Community seed |
| 报表资产 | `ReportView.tsx` | `/api/reports/*` | canonical baseline/migration + demo seed；外部数据集不是本模块 route 前置条件 |
| API 资产 | `ApiAssetView.tsx` | `/api/api-assets/*` | `backend/schema` baseline；Community seed；remote 与 mock 均可展示 |
| 下游推送 | `PushView.tsx` | `/api/push/*` | canonical baseline/migration + demo metadata；实际推送执行不在当前职责内 |
| 手工码表管理 | `ManualCodeTablePage.tsx` | `/api/manual-code-tables/*`、`/api/reference-candidates` | 登记已有数仓参考资产，保留历史码表兼容读；已配置的 Remote 试点提供私有候选工作台 |
| [资产治理](#治理待办) | `GovernanceTodosView.tsx` | `/api/governance-todos` | 待办、关联与处理历史，须登录并具备专门授权。SQLite 本地 Demo 与 Mock 提供示例。 |
| 系统管理 | `SystemView.tsx` | `/api/system/*`、`/api/operation-logs/*` | system/operation-log core 表在 baseline；Community seed；按角色控制菜单 |

所有 13 个仓库模块均由 backend manifest、FastAPI composition root、frontend registry 和 canonical schema/seed 覆盖。`/api/capabilities` 是保留的兼容 endpoint，只描述 source-backed open module set；它不读取数据库/外部依赖 readiness，也不包含 Edition 产品锁。管理员仍可通过 `p_menu.status` 配置实例菜单可见性，但菜单隐藏不会删除 route 或撤销 RBAC。

门户首页和统一搜索是进入各业务模块的聚合入口，不作为独立主导航模块：

- 门户统计：`/api/portal/stats`
- 统一搜索：`/api/search`
- 可选 RAG 相关资产推荐：`/api/search/recommendations`（默认关闭）
- 可选单轮 AI 资产问答：`/api/ai/status`、`/api/ai/ask`、`/api/ai/ask/progress`、`/api/ai/ask/stream`（默认关闭）
- Repository module capability contract（兼容 endpoint）：`/api/capabilities`

基础能力：

- 认证通过 `/api/auth/*` 完成。打开登录框时，焦点落在账号框。按 Tab 进入密码框后，焦点不会自动跳回账号框。Tab 和 Shift+Tab 在登录框内循环，屏幕较矮时登录框会滚动以显示当前控件。「记住登录」的方框出现焦点轮廓时，按空格键可切换选中状态。只有选中时才显示勾。按 Escape、选择「暂不登录」、点击关闭按钮或遮罩取消登录后，焦点回到仍可用的原入口。登录框中的账号、密码校验、尝试过于频繁和会话失效提示随界面语言切换。切换语言不会重复提交登录请求，服务端返回的自定义诊断和字段详情保留原文。
- 历史通用码值：`/api/common-codes/*`（WAIT_DB，不在 Community native route surface；前端不得调用）
- 参数字典管理：`/api/system/param-dicts*`（系统管理权限）；业务下拉项优先来自对应已注册领域 API 或集中本地选项
- 操作日志：`/api/operation-logs/*`

## 1. 上游卸数

**页面**：系统列表（卡片 / 表格视图）、系统详情、新增系统、编辑系统。

**数据表**：`p_upstream_system`、`p_upstream_unload_time`、`p_upstream_change_log`。

**说明**：登记上游源系统、连接元数据、负责人和多个卸数时间点，支持筛选、启停及删除；数据库类型和部门选项从当前上游数据及集中默认选项建立，状态使用共享二态契约。切换界面语言不会重置筛选或编辑草稿，也不改变数据库类型、连接配置、卸数时间和服务端原始诊断。

## 2. 数据仓库

**页面**：资产列表（列表 / 卡片 / 分组视图）、详情页（字段 / DDL 视图）、新增表、编辑表。

在列表、卡片、分组和表详情中，较长的主题域名称会自动换行。手机上可以直接查看完整名称以及相邻的数据分层或分组表数，桌面宽表仍可横向滚动。

表详情默认显示字段。打开「建表语句」时才读取 DDL，在同一次详情中来回切换可以直接查看已加载的语句。加载失败时，可在该页签重试，字段信息和风险提示仍可查看。切换表、用户或保存后重新进入详情会重新读取。通过旧版表名链接进入编辑器时，一旦解析出表 ID，保存和删除就沿用该 ID。若保存响应中的 ID 与编辑目标冲突，页面会提示刷新核对。

在表详情的「字段信息」中，如果屏幕放不下所有列，可以左右滑动字段表。使用键盘时，从字段筛选框按 Tab 移入表格，再按左右方向键查看其他列。在 Mac 上使用 Safari 时，可根据[键盘导航设置](https://support.apple.com/zh-cn/guide/safari/cpsh003/mac)改用 Option+Tab。

**数据表**：`p_asset_domain`、`p_asset_layer`、`p_asset_table`、`p_asset_field`、`p_asset_change_log`。

**说明**：展示全部已配置数据层级的表资产，支持按层级、主题域和关键字组合筛选。层级等浏览状态写入 URL，支持刷新、分享及浏览器前进后退恢复；新增 / 编辑表单保存实际选择的数据层级。

## 3. 字段映射

**页面**：字段维度视图、表维度视图、统计卡片。

七项统计常驻页面顶部，展开「查看统计口径」可查字段映射覆盖率和入仓配置完整率的计算范围。手机上查询条件默认收起。展开后可编辑条件，点击「查询」应用。收起面板仍可看到已应用的条件，尚未应用的修改会单独提示，重新展开即可继续编辑。

点击列名可以排序。也可以按 `Tab` 移到结果区的「排序」，按 `Enter` 展开菜单，用方向键选择列，再按 `Enter` 确认。重复选择同一列会依次升序、降序、恢复默认顺序。按 `Esc` 关闭菜单，保留原顺序。

更改排序会回到第一页。菜单中标有「仅本页」的列只对每页内的记录排序，包括表维度的所有排序列，以及 Remote 模式下字段维度的「目标层」和「入仓方式」。字段维度的其他列先[排序再分页](./api-contract.md#33-查询参数)。

在表维度和字段维度中，按 `Tab` 或 `Shift+Tab` 移到「查看字段映射」或有权访问的「辅助引用」时，表格会按需滚动，避免固定列或表头遮住按钮。按 `Enter` 打开当前行的映射或引用。

登记辅助引用时，先选择已登记的物理表，再搜索或翻页选择字段。每次请求 20 个候选。翻页和检索保留已选字段，切换表后需重新选择。整表引用无需选择字段。

**数据表**：`p_data_source`、`p_upstream_system`、`p_field_mapping_table`、`p_field_mapping_field`；`p_field_mapping_table.upstream_system_id` 外键关联 `p_upstream_system.system_pk`，`p_data_source` 仅保留为兼容的公共数据源关系。旧 `p_field_mapping_change_log` DDL 仅作为 docs-only reference 保留，当前没有对应 runtime service，不参与 canonical availability contract。

**说明**：展示源系统、源表及字段到目标表字段的映射关系，支持查询、统计和 CSV 导出；外部 Collector 可通过受保护的 `POST /api/field-mappings/import` 批量幂等写入，当前没有前端编辑入口。切换界面语言时，表头和筛选控件随之切换，筛选条件、物理表名、字段名和映射表达式保持原值；导出的 CSV 使用原有列契约。映射页面、侧栏和引用面板中的请求超时提示，以及接口返回 HTML 页面的提示，随界面语言即时更新；服务端错误保留原文。

## 4. 血缘分析

**页面**：血缘节点查询、任务—表有限子图、节点详情与关系证据。

节点详情先核对表身份和字段总数。展开目录时按 25 个一批读取字段，点击加载更多可继续查看。搜索会匹配整张表中可见的字段名、规范化类型和合并说明，未展开的字段也可命中。

窄屏打开血缘页时默认显示资产清单。点按「查看图谱」切换到图谱，再点按「资产清单」可以返回列表。卡片宽度不足时，标题、节点和关系数量、操作按钮会分行显示。无需横向滚动即可查看节点详情或在支持全屏的浏览器中切换全屏。

**数据表**：`p_lineage_snapshot`、`p_lineage_node`、`p_lineage_edge`。

**说明**：基于当前可用的血缘快照查询表或任务节点，可选择上游、下游或双向关系及 1～5 层深度；图中展示节点、关系、证据和置信度。Remote 模式始终使用 `ASSET_DB_PROFILE` 指向的参数库持久化快照；没有 ACTIVE 快照时展示空状态，不回退演示图。前端显式 mock 开发模式仍可使用受控演示图。

血缘快照的诊断标签和依赖对账中的调度标签支持中英文切换。已有诊断代码、原始消息、批次标识和 `ACTIVE` 状态值保持不变。

影响分析在同一工作台按授权目录查询可信加工路径与消费登记。模块就绪度继续衡量快照对目录表的覆盖，事实完整性由单次查询单独报告。[下游影响分析](lineage-impact.md)

## 5. 词根管理

**页面**：词根列表、详情、新增词根、编辑词根、批量导入。

展开「分类统计」可查看全部词根总数和各分类的数量。选择分类可筛选列表，再次选择可取消筛选。收起统计后仍可在列表上方查看和清除当前分类。

新增词根或更改缩写时，保存前会核对缩写。导入预览只核对输入中格式有效的缩写，每次最多 100 个。已有词根会沿用导入文件中省略的列。核对失败时可重试，已输入的内容和查到的记录保留，全部核对完成后才能确认导入。

**数据表**：`p_root_category`、`p_root_item`、`p_root_change_log`。

**说明**：按分类维护词根及中英文信息，支持新增、编辑、删除和批量导入；批量导入先在前端预览，再混合提交新增与更新记录。中英文切换只影响界面提示，不会翻译词根编码、分类、释义或已输入的草稿，也不改变导入文件的表头规则。请求超时或接口返回 HTML 页面时，切换语言即可更新提示，无需重新请求。

## 6. 指标维护

指标目录、报表资产和 API 资产的静态界面支持从全站语言开关切换简体中文和英文。切换语言不改变目录数据、筛选参数或编辑草稿；业务名称、标识、公式、SQL、录入内容及服务端原始诊断仍按原值显示。

**页面**：指标列表（列表 / 卡片 / 分组视图）、指标详情、新增指标、编辑指标。

在指标列表选择名称或「查看」打开只读详情抽屉。焦点先落在顶部的关闭按钮。按 Tab 进入正文，再用方向键或 Page Down 滚动查看基本信息、维度与状态、业务口径和来源。Tab 和 Shift+Tab 在抽屉内循环。按 Escape 或点击关闭按钮返回列表，原入口仍可用时焦点回到该入口。详情加载失败时，可手动重试或后退。返回列表后，如果同一指标的原按钮仍可用，焦点也会回到该按钮。

编辑指标时只补齐已选表和缺少显示信息的字段。选择「添加来源表」或展开已选来源的下拉框后，可在下方按名称检索和翻页，再从下拉框选择。字段候选限于当前表，切换表会清空上一张表的字段。无需指定字段时可选择整表。已失效的旧引用保留原 ID 和快照，不能用同名表自动替换。候选加载失败后可单独重试，草稿不丢失。

**数据表**：`p_indicator_item`、`p_indicator_path_config`、`p_indicator_change_log`。

**说明**：维护指标标识、业务口径、分层路径以及通过 `asset_id` / `field_id` 的稳定来源资产和结果字段引用；旧表名/字段名保留为兼容快照。支持路径 / 维度筛选、状态筛选、启停及删除，聚合契约与 `candidate` / `certified` / `deprecated` 语义生命周期独立于 `enabled` / `disabled` 状态；指标路径级联选项由独立配置表驱动。

**维度目录**：指标维度不是前端写死的固定清单，也不是后端内置的业务枚举，而是由 `GET /api/indicators/dimensions` 从 `p_indicator_item` 的真实数据（`GROUP BY lower(dimension_code)`）自动发现，并与指标列表共用同一套删除标记与权限前台，因此各维度计数之和恒等于指标总数。维度名称解析优先级为：参数字典 `INDICATOR_DIMENSION` 分类（运维可直接在参数字典维护）→ `p_indicator_path_config` 一级路径名称 → 维度码本身（大写展示）；系统不内置任何行业维度中文名。任何符合存储格式（`^[A-Za-z][A-Za-z0-9_]{0,15}$`）的新维度码（金融、零售、制造或完全自定义）都会自动出现在目录、筛选项、徽标与分组视图中，无需改代码；徽标回退显示真实码值；`dimension_code` 为空串的指标归入「未标注维度」桶，不丢总数。写入校验只做通用格式、长度与必要性检查（`dimension` 必填，或可从路径首段推导），不依赖维度是否已在路径配置或任何内置清单中。

## 7. 报表资产

**页面**：报表列表（列表 / 卡片 / 分组视图）、详情抽屉、新增报表、编辑报表。

在列表选择报表编码、名称或「查看」打开详情。按 Tab 可从关闭按钮进入正文、访问关联表和指标链接，再回到抽屉内的操作按钮。按 Escape 关闭详情并返回仍可用的原入口。有删除权限时，若已打开删除确认框，第一次按 Escape 只取消确认，焦点回到详情中的「删除」按钮。若详情加载失败，手动重试成功后关闭详情，或直接后退，焦点会回到列表中同一报表仍可用的原按钮。

**数据表**：`p_report_asset`。

**说明**：维护报表元数据台账、归属信息、时效信息、关联表引用和关联指标引用；前端采用列表、详情抽屉和编辑器组合。

新增和编辑报表时，关联表、指标各自按页加载。可按名称或限定名查找表、按编码或名称查找指标，翻页和重试保留已选项。跨 schema 同名表通过资产 ID 区分，旧引用仍按原值显示。负责人和维护人共享人员候选，统计口径和数据延迟保留字典选项。点击「浏览」可检索历史值并逐页选择。直接输入的新值只在保存时提交，不会自动用作搜索词。服务端候选暂时不可用时，可在对应字段旁重试。

## 8. API 资产

**页面**：API 列表（列表 / 卡片 / 分组视图）、详情抽屉、新增 API、编辑 API。

**数据表**：`p_api_asset`、`p_api_param`、`p_api_response_field`、`p_api_relation`。

**说明**：维护 API 基本信息、请求参数、响应字段及关联资产，支持按下游系统和状态筛选、启停及删除。

只读详情直接展示保存的表名、指标编码和名称快照。新增和编辑时，表与指标分别通过[引用候选接口](api-contract.md#编辑器引用候选)搜索、翻页和重试，默认每页 20 条。切换页码、修改搜索条件或加载失败都会保留已选项，包括目录中已找不到的历史引用。

表候选按资产 ID 区分，按可见范围显示限定名。API 关联仍以表名保存，同名表只能关联一次。如需更换同名表的展示名称，请移除原关联后重新选择。候选标识含脱敏占位符 `[已隐藏]` 时仍可查看该行，但无法据此新建关联。仅说明文字脱敏不影响选择。

## 9. 下游推送

**页面**：系统列表（卡片 / 表格视图）、作业列表、作业详情、新增 / 编辑系统、新增 / 编辑作业。

**数据表**：`p_push_system`、`p_push_job`、`p_push_job_field`、`p_push_change_log`。

**说明**：登记下游系统连接信息、联系人、推送作业、源 / 目标路径与文件名及作业字段。本模块管理推送元数据，不执行实际推送任务。系统、作业和字段的界面文案支持中英文；路径、文件名、SQL、配置和提交的时间或频率不随语言改变。

Remote 模式下，新增下游系统前需在[参数字典](./parameter-dictionary.md)中配置可用的连接协议（`PUSH_PROTOCOL`）和认证方式（`PUSH_AUTH_TYPE`）。Mock 模式使用演示选项。

新增或编辑系统时，切换语言会保留已输入的系统名称、连接信息和最晚出数时间。若有未保存的改动，点击表单底部的“取消”后可选择继续填写或放弃修改。

## 10. 手工码表管理

登记已有数仓参考表，查看物理身份、字段结构、维护来源、负责人、标准版次和治理历史。旧表头保留原 ID，可从详情读取历史明细或人工认领。解除绑定保留原物理资产和加工血缘。[使用与数据模型](./manual-code-governance.md) 手工码表的界面文案支持中英文，业务码值、物理标识和输入内容保持原样。

绑定后的物理字段结构按 20 个字段请求一页。治理历史单独翻页，查看较早记录不会重置字段页或重新读取标准版次。

授权管理员可以在 Remote 的同一模块打开[静态来源候选](reference-candidates.md)，核对已配置试点的来源表、逐目标证据与程序配对，然后确认、复核或撤销分类。候选审核和手工码表登记是独立操作。

## 11. 系统管理

**页面**：用户管理、角色与权限管理、菜单管理、参数字典、站点品牌配置、首页推荐配置、AI 管理和操作日志。可用入口由当前账号的权限决定。

**数据表**：用户 `p_admin_user`；菜单 `p_menu`；参数字典 `p_code_category`、`p_code_item`；每日 AI 问答全站共享计数 `p_ai_llm_daily_usage`；操作日志 `p_operation_log`。

**说明**：用户状态为 `enabled` / `disabled`，每个用户当前绑定一个角色；角色通过 Role-Permission 映射获得权限。后端使用 permission code 强制保护用户、菜单、参数字典、业务模块和操作日志，前端菜单/按钮隐藏只是 UX。内置 `admin`、`maintainer` 仍提供默认映射，菜单管理支持启停、排序、主导航 / “更多”区域布局和管理员可见性配置。

系统管理的表单标签、固定状态、校验和操作提示随全站界面语言切换。已打开的用户、角色、菜单、参数和门户推荐操作确认框也会更新提示，并保留已输入的确认关键字。切换语言不会更改权限、当前页面或未保存的编辑内容。角色编码、参数分类和字典值、配置文本以及原始服务端诊断仍按原值显示。

**页脚设置**：在「系统管理 → 站点品牌配置 → 页脚设置」中关闭「显示 GitHub 与版本跳转链接」并保存，全站页脚即隐藏 GitHub 入口，版本号改为普通文本。重新开启并保存会恢复两条外链，「恢复全部默认」也会将开关恢复为开启。持久化修改需要 Remote 模式和品牌写权限。[品牌配置说明](configuration.md#site-branding-and-persistent-uploads)

## 12. 门户首页与统一搜索

**页面**：门户统计卡片、模块入口、统一搜索结果分组。

首页在提交查询前缩小顶部球体，为搜索、示例和资产统计留出空间。统计卡按权限展示，窄屏可向下滚动查看其余卡片。提交搜索或问答后，结果页沿用原有布局。

**数据表**：没有独立业务表；统计和搜索聚合各业务模块数据。

**说明**：门户首页根据实例菜单状态展示模块入口和资产统计；统一搜索按资产、上游系统、字段、词根、指标、报表、API、下游推送和码值表分组返回结果，并可跳转到对应模块。搜索/统计实体由 `backend/app/services/providers` 注册，菜单状态只影响实例可见性，缺少数据库/外部依赖时使用已有 degradation/error contract。

资产范围（`scope=asset`）是独立 chip，URL 中的 `?scope=asset` 可分享、刷新和前进/后退；资产分组支持按字段（`p_asset_field` 字段名 / 中文字段名 / 描述）召回，`matchedFields` 说明命中字段；分组 `count` 是实际命中总数，`hasMore` 为 true 时显示“查看全部”，资产组跳转数据仓库资产列表并保留同一关键字（详情语义见 [api-contract.md](./api-contract.md) 统一搜索章节）。

搜索页的关键词检索和可选相关资产推荐按稳定资产身份去重。点击「问 AI」或直接选择首页的「问 AI 示例」都会立即发起问答；普通关键词搜索不会发起问答。搜索结果与问答结果可以并存。公网 Demo 使用真实 Remote 后端，静态 Mock 演示在前端本地提供合成答案。[搜索与问答接口](api-contract.md#统一搜索) · [启用配置](configuration.md#optional-single-turn-ai-asset-qa) · [Demo 运行面](community-demo.md#三个-demo-运行面)

## 13. 认证

**数据表**：`p_admin_user`。

**说明**：remote 模式由后端使用数据库用户表完成登录、会话恢复和登出，仅启用用户可以登录；`/auth/me` 返回当前角色及有效 `permissions[]`，后端按 `PUBLIC_PERMISSION_CODES ∪ role_permissions` 实时聚合授权。mock 模式使用前端演示登录，不能代表生产凭据或生产授权。

## 14. 参数字典与历史通用码值

**数据表**：`p_code_category`、`p_code_item`。

**当前管理入口**：`/api/system/param-dicts*`，由系统管理权限保护；该入口不是 `/api/common-codes/*` 的兼容别名。

**说明**：参数字典维护门户的运行选项。RAG、AI 模型与问答额度由专用的 AI 管理入口维护。页面归属、读写规则和历史兼容见[参数字典指南](parameter-dictionary.md)，运行配置和 Secret 见[配置指南](configuration.md#配置归属与演示站重置)。

## 15. 操作日志

**页面**：操作日志列表（分页、筛选）、日志详情。

**数据表**：`p_operation_log`。

**说明**：记录全站写操作审计，只读；支持按模块、操作类型、结果、时间范围和关键字筛选。管理员从系统管理进入完整管理界面，维护员登录后可直接进入操作日志页面。筛选控件、表头、详情标签和已知分类的显示标签随界面语言切换；日志正文、原始详情和未识别值不做翻译。

## 治理待办

登录后打开「更多 → 资产治理 → 治理待办」。管理员可以在菜单管理中调整位置。侧栏可进入数仓表、指标、报表和 API 的未达标列表。风险提示和就绪度随目录实时变化，手工登记的问题和处理记录单独保存。

1. 选择「新增待办」，输入标题。暂时无法定位资产时可以直接保存。要核对两个指标的统计范围，可在「查找资产」中选择指标，按名称或标识查找并依次添加。也可切换类型继续添加，最多关联 30 项。点击详情中的资产可打开原模块。
2. 指定负责人、优先级和截止日期。「我的」显示分配给自己的事项。「已逾期」只统计截止日期早于服务端当天、仍待处理、处理中或待复核的事项。列表支持关键字、状态、优先级、负责人和资产类型筛选。勾选本页记录可批量改派或调整优先级。导出包含当前筛选下的全部可见页，超过 2,000 项时需缩小范围。
3. 选择「开始处理」，在编辑页记录处理备注和整改说明，再提交复核。复核者可以退回并写明原因，或确认完成。未结事项可忽略。完成或忽略后可以重新打开。删除移入回收站，恢复保留原状态。退回、忽略、重开和删除都要填写原因。
4. 详情中的操作记录可以展开查看变更前后的内容。多人同时编辑时，版本过期的提交会被拒绝。先复制需要保留的草稿，关闭后刷新并核对最新内容。若任一当前或历史关联资产被删除或失去读取权限，整条待办会从可见范围移除，避免旧描述或历史记录泄露信息。

### 体检报告和复检

有读取权限的用户可在治理待办中打开「体检报告」。按标题或摘要搜索，点击报告核对检查时间、来源、风险等级和十个模块的覆盖情况。异常总数包括未选取证的规则，详情只列出本次提交的检查项。先确认哪些对象未检查、被排除或无法判断，再看证据、影响范围和建议。摘要和建议来自提交方，按普通文本展示，不能作为执行指令。

从异常进入对应待办，或从待办查看同一问题、同一资产的历史报告。数仓、血缘、指标、报表、API 和字段映射可跳转到现有详情或筛选页。上游、推送、词根和码值表保留名称、编号和历史查询。授权变化时，部分历史报告可能不再可见。

人工、系统与 AI 事项共用清单。系统和 AI 来源的待办必须绑定已核准的资产，编辑时不能移除或更换。复检可补充新证据，不改变人工分派、优先级、日期、处理记录或状态。未再观察到问题时仍需人工复核。机器入口仅限[独立授权的隔离环境](configuration.md#机器治理回写)，日常处理和查阅已保存的报告无需启用 MCP。

Remote 使用 `p_governance_todo`、`p_governance_todo_asset` 和 `p_governance_todo_event` 持久化。Mock 在当前页面会话内演示，刷新后还原合成数据。权限见[角色与待办](rbac/README.md#治理待办)，端点与限制见[接口契约](api-contract.md#治理待办)。

## 16. 数据源对照

### 前端 mock 数据

`VITE_API_MODE=mock` 和 `remote` 默认依据 `frontend/src/modules/moduleRegistry.ts` 暴露全部 module registry；数据来源、部署 readiness 和线上 bundle revision 可以不同，但不会因为 mode 或产品名称隐藏仓库模块。

`VITE_API_MODE=mock` 时，业务 API 使用 `frontend/src/data/` 中的演示数据或对应 API 文件内的受控演示数据。当前数据文件包括：

`apiAssets.ts`、`commonCodes.ts`、`fieldMappings.ts`、`indicatorPathOptions.ts`、`indicators.ts`、`manualCodeTables.ts`、`menus.ts`、`operationLogs.ts`、`paramDicts.ts`、`pushSystems.ts`、`reports.ts`、`roots.ts`、`systemUsers.ts`、`tables.ts`、`upstreamSystems.ts`。其中 `commonCodes.ts` 仅保留为本地演示选项目录，不对应远程 `/api/common-codes` 请求。

门户统计、统一搜索和血缘分析的 mock 数据分别由对应前端 API 模块聚合或内置，不使用独立数据文件。

### 后端数据

`VITE_API_MODE=remote` 时，前端统一访问后端 `/api`。后端业务模块始终通过 Database Provider 和 database profile 读写数据，不使用本地 JSON mock；route 默认可达，数据库/驱动/凭据/外部集成 readiness 通过服务错误契约表达。前端 capability loader 的 `loadStatus` / `loadError` 只表示 capability HTTP 请求状态，不改变 registry module set。

Community/local 隔离运行支持 SQLite（`type: sqlite`），其基线由 `backend/schema` + Alembic + seed 流程维护；Community 正式部署推荐 PostgreSQL（`type: postgres`），MySQL 8.0 由独立 profile/driver 支持。部署可使用 PostgreSQL、MySQL、GaussDB/DWS，并按 `docs/pg/`、`docs/dws/` 的方言参考准备对应 profile 与外部依赖。Cloudflare D1 不在支持范围内。

静态 SQL 与调度配置的对账使用独立发布包，在血缘工作台查看授权摘要、目标上游和差异证据。[依赖对账指南](lineage-reconciliation.md)

## 血缘审计

血缘分析的「血缘审计」消费独立 p_audit_batch、p_audit_fact，按同一授权范围展示风险、处置和证据。[契约与使用说明](lineage-audit.md)
