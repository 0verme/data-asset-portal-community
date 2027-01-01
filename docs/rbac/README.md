# RBAC 权限指南

本文是 DAP 当前授权文档入口。公开目录与登录管理的实际授权、投影及回归矩阵见[公开目录与登录管理](authenticated-read-model.md)。HTTP 请求及响应由 [API 契约](../api-contract.md)维护，公开策略的环境键及默认值由[配置指南](../configuration.md#compatibility-inventory-145)维护。

| 主题 | 当前事实来源 |
| --- | --- |
| 权限代码、匿名读取及可授予权限 | [服务端权限注册表](../../backend/app/authorization/permissions.py) |
| 登录身份、角色和授权检查 | [FastAPI 依赖](../../backend/app/fastapi/dependencies.py)、[授权核心](../../backend/app/authorization/core.py)及各[业务路由](../../backend/app/fastapi/routers/) |
| 匿名字段投影、搜索和导出 | [公开目录契约](authenticated-read-model.md#explicit-anonymous-contract)、[字段策略](../../backend/app/security/public_field_policy.py)及[搜索授权测试](../../backend/tests/test_public_catalog_search_policy.py) |
| 菜单与前端操作 | [前端权限判断](../../frontend/src/auth/permissions.ts)依据会话能力决定展示。对接口的授权由服务端执行。 |
| 静态来源候选工作台 | [试点授权矩阵](../reference-candidates.md#权限)区分管理员入口、配置、决策与历史记录权限。 |
| 机器主体及其独立凭据 | [P1a 契约](../api-contract.md#机器只读契约-p1a)与[机器入口配置](../configuration.md#机器只读入口)。后台角色仍需显式 `metadata:read`，资产授权由后端逐次复核。 |

字段映射辅助引用及登记反查要求登录并同时具有 `field_mapping:read`、`code_table:read`、`asset:read`。登记和撤销另需 `field_mapping:write`。实际加工证据另需 `lineage:read`。上述读取代码属于门户公共读权限，私有引用接口额外校验有效登录身份。撤销写授权立即阻止下一次写入，禁用用户或角色后拒绝私有读取。静态候选审核继续沿用管理员及候选服务的权限检查。

[业务资产问答及引用](../configuration.md#业务问答审批)要求启用的登录用户和角色、当前目录授权及登记的同一账号、主键和角色。报表须同时具备 `asset:read`、`metadata:read` 和 `report:read`，审批逐项限制编码、名称和可选用途。API 要求当前 `asset:read`、`metadata:read` 和 `api_asset:read`，还须核对接口、父系统和每个交付值的许可。词根要求当前 `asset:read`、`metadata:read` 和 `root:read`，逐项核对缩写、含义及可选释义。手工码值表头要求 `asset:read`、`metadata:read` 和 `code_table:read`。普通目录读权限沿用继承规则。撤销角色的 `metadata:read`、停用任一端或撤回审批均会停止交付。公开读、普通模块权限或持有旧链接均不能单独获得这些内容。

## 个人工作空间

AI 管理按 `system:param:read` 展示配置与凭据状态。保存、替换、移除、获取模型和测试连接都要求 `system:param:write`。只读和写入权限都不能取回已保存的密钥原文。外部检索的服务凭据不改变目录权限或指标审批要求。

收藏、最近访问、通知和自助改密要求启用的账号和有效登录态。用户只可读写自己的记录，无需用户管理写权限。账号标识取自服务端当前用户。删除用户在同一事务清理其个人记录。改名后记录随内部用户 ID 保留。

- 资产记录只按当前账号仍有读取权限、菜单可见且未删除的资产返回。未登录用户不产生个人记录。收藏不授予资产访问权。
- 治理通知要求菜单开启和 `governance_todo:read`，只展示分配给当前账号的未删除任务，复用治理任务的关联资产权限检查。标为已读只影响个人阅读状态，不要求任务写权限。账号安全提醒不依赖治理权限。
- 自助改密要求核对当前密码，沿用登录限流和密码散列机制。自助改密、管理员重置密码或更改用户名会更新会话版本，原浏览器会话失效。旧签名会话按初始版本 0 兼容。升级与回退见[部署手册](../../DEPLOYMENT.md#5-database-migration)。

## 治理待办

以下权限均为角色增量授权。所有操作都要求当前有效的登录会话及 `governance_todo:read`。管理员默认具备全部五项，维护者默认具备查看和维护两项。菜单开关只控制导航。公众目录开关、匿名导出配置和机器凭据均不能授予待办访问权限。

| 权限 | 授权范围 |
| --- | --- |
| `governance_todo:read` | 查看授权范围内的清单、详情、历史、计数和选择器。负责人选择器仅显示具有读取权限的启用用户的用户名和姓名。 |
| `governance_todo:write` | 创建、编辑、处理与复核，允许维护所有可见事项。负责人用于协作筛选，不代表独占编辑权。 |
| `governance_todo:delete:write` | 软删除、查看回收站、恢复。无此权限时回收站计数为零，已删除的详情及历史不可见。 |
| `governance_todo:batch:write` | 与维护权限同时持有时，允许批量调整优先级或负责人。 |
| `governance_todo:export:read` | 导出当前筛选范围内的可见待办。导出回收站还需要删除权限。 |

数仓表、指标、报表和 API 分别核对 `asset:read`、`indicator:read`、`report:read` 和 `api_asset:read`。这些目录权限目前由有效账号继承。服务端按当前权限和未删除的资产主键检查全部关联，包括已解除的历史关联，再执行搜索、统计、分页、读取、写入和导出。任一关联不可见时，整项不返回。无关联待办由具有待办读取权限的用户共享，录入自由文本时请遵守组织的数据分级要求。

账号更名时同步更新负责人，删除账号时将其待办改为未分配，包括回收站内的记录。每项更新版本并保留历史操作时的用户名，避免新建同名用户继承旧待办。变更、版本历史和必需的操作审计在同一事务中提交。通用操作日志只记录操作元数据，不保存待办正文、原因或关联资产。详细差异仅通过[待办历史](../api-contract.md#治理待办)读取。

### 体检报告和机器来源待办

门户还要求 `metadata:read`、`asset:read` 及[各模块读取权限](#机器资产体检)。报告中的每个对象都须有当前有效的绑定，任一对象不可见时整份报告从查询、计数、关联和历史中隐藏。机器来源待办始终检查自身绑定，关联报告不可见时不提供报告 ID 和正文。单项待办不复制跨资产摘要和建议。已删除事项仍遵守回收站权限。门户没有代理机器提交的接口。

[隔离机器入口](../configuration.md#机器治理回写)要求独立的工作负载身份。签发新凭据时，除 `catalog.health` 外仅选择必要的下列 scope。机器账号还须指定来源并通过角色、对象、父级、字段或指标来源的实时核验。门户登录和机器 Bearer 不能互换。

| 操作 | 增量 scope | 额外角色要求 |
| --- | --- | --- |
| 报告提交和预演 | `catalog.health.report` | `governance_todo:read` 和 `governance_todo:write` |
| 批量建单和预演 | `catalog.health.todos` | 上述两项和 `governance_todo:batch:write` |
| 复检和状态查询 | `catalog.health.results` | `governance_todo:read` |

每个 scope 单独核验。复检和建单仅接受当前目录、主体和来源自己的报告，再次核对整份报告的对象授权。结果只含请求范围内的序号、处理结果、复检结论和可见待办标识与状态，不能获取负责人、备注或完整处置记录。已失效的凭据、绑定、角色和审批不得用于重放。

## 设计和实现记录

- [权限设计起点](permission-contract.md) · [持久化](persistence-contract.md) · [授权核心](authorization-core.md)
- [登录契约演进](auth-contract.md) · [角色管理](role-management.md) · [后端路由](route-enforcement.md) · [前端运行方式](frontend-runtime.md)
- [安全回归](security-regression.md) · [指标研发权限审计](indicator-development-access-audit.md)


### 机器指标定义

`catalog.metric.definition` 只由新凭据显式申请。读取要求有效机器角色、当前 `metadata:read` 与 `indicator:read` 和同目录指标 UUID 许可。来源另需 `asset:read`、来源关系元组及其表、字段当前许可。各属性逐值审核，并复核其披露依赖。公共目录和浏览器会话不授予机器权限。旧策略中的指标许可缺省为空，既有凭据的 scope 只能通过重新发行改变。 [机器 HTTP 契约](../api-contract.md#指标定义-p1b1)


### DAP typed 指标候选核验

[Typed 指标候选与权威回查](../catalog-snapshot.md#dap-侧-typed-指标候选与权威回查)要求当前已认证的 DAP 主体与
已发布审批投影等价，并在查询前后验证目录、授权和登记来源。相同角色、机器读 scope、快照 proof 或 RAG 服务 token
均不能代替主体授权；未获准的候选及端点不会通过权威回查。

[受信指标装配](../configuration.md#受信指标检索)限定已登录的 internal 请求和同一数据库 profile，逐次验证用户、角色启用状态及 `metadata:read`、`indicator:read`、`asset:read`。[合成演示模式](../adr/004-standard-demo-indicators.md)由维护者明确限定部署范围。受管初始化仅可在首次登记时为明确列出的账号和用途记入决定，重试不恢复撤销项。已有独立评审记录继续按原边界核验。使用既有权限，不新增角色或登录捷径。

| 操作 | 额外约束 |
| --- | --- |
| 查看[授权范围](../api-contract.md#指标标准授权与引用) | 同时具备上述三项读取权限与 `system:param:read`。 |
| 确认、收窄或撤销 | 同时满足查看条件与 `system:param:write`。管理员也须另获业务授权才能使用索引。 |
| 执行问答或研发 | 当前账号须列入授权且用途分别命中 `ask` 或 `development`。当前权限、账号绑定和整份投影逐项复核。读取部分指标不能换取整份索引的访问权。 |
| 发布与回查 | 构建工作负载使用专用证书和短期租约。查询身份仅可验证发布和逐阶段回查。两者不能替代登录账号。旧回执兼容路径仍绑定原工作负载账号。 |
| 查看引用 | 登录会话、用途、授权版本和代次均需匹配。入口可见、同名账号、相同角色或旧链接都不能代替校验。 |

在标准授权部署中，经系统管理变更账号角色、启用状态，或变更角色权限、启用状态时，受影响账号的会话版本随之变化。重新登录后仍须核验当前授权。撤权或投影失效时拒绝相关访问，不能通过恢复旧值、回退代码或重启恢复旧授权。

### 机器资产体检

[只读体检](../api-contract.md#只读资产体检)要求新凭据显式包含 `catalog.health`、当前启用角色具备 `metadata:read` 和 `asset:read`，并命中[逐项审批](../configuration.md#机器体检配置)。每次在授权核心复核以下模块读取权限。无模块权限或未审批时汇总标记无权，不返回计数，明细与取证拒绝访问。

| 模块 | 当前读取权限 |
| --- | --- |
| dwm、indicator、report、apiAsset | 依次为 `asset:read`、`indicator:read`、`report:read`、`api_asset:read` |
| upstream、mapping、push | 依次为 `upstream:read`、`field_mapping:read`、`push:read` |
| root、codeTable、lineage | 依次为 `root:read`、`code_table:read`、`lineage:read` |

公开审计事实限指定批次与目标的汇总。图影响要求同一凭据另有 `catalog.lineage` 并满足[机器表级血缘](#机器表级血缘)审批。只读体检与门户会话、业务投影、治理待办授权相互独立。旧凭据和普通门户部署不自动取得体检权限。

[内部表级事实采集](../architecture.md#在线体检的内部事实采集)没有对外授权入口。它要求独立核准的来源及对象范围，复用当前角色与权限判断。现有机器凭据、体检别名和门户会话均不能直接调用，原有每主体 128 项体检审批上限保持不变。

### 机器表级血缘

`catalog.lineage` 由新凭据显式申请。当前角色须通过 `metadata:read`、`lineage:read` 和 `asset:read`。另须命中主体的根和快照许可。每条事实边要求同快照的两端节点、边本身和程序证据均获准。未满足的事实不能进入遍历、计数、排序或预算。已签发的 P1a 和 P1b.1 凭据保持各自作用域。 [机器血缘契约](../api-contract.md#表级血缘-p1b2)

### 业务资产候选交付

[独立 mTLS 监听器](../catalog-snapshot.md#业务资产单批交付)只接受登记工作负载。报表必须同时满足当前有效账号主键、用户名、角色、`metadata:read`、`report:read` 和逐条逐值审批。公开的 `report:read` 不能单独授权索引。匿名、同角色其他主体和普通工作负载快照证书没有隐含授权。API 交付要求 `metadata:read`、`asset:read` 和 `api_asset:read`，并单独批准父系统身份。词根交付要求 `metadata:read` 和 `root:read`。手工码值表头交付要求 `metadata:read` 和 `code_table:read`，不含明细或登记关系。各监听器分别校验登记的同一工作负载、主体与获准字段，缺失或失效时不交付部分批次。停用后重新签发须有新策略和新发布。
