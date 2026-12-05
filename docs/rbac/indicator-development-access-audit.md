# 指标研发开放与同类权限审计

对应 #768。初始基线为远端 `main` 的 `fe11058`，交付同步至 `38a45e7`。审计覆盖 `backend/app`、后端运行入口和脚本、`frontend/src` 及页面路由。检索管理员常量和比较、`require_admin`、`admin_only` / `adminOnly`、登录门禁和权限依赖，并逐项区分业务读取、写入、导航与数据发布。

## 根因与权限矩阵

研发最初用于管理员验收。通用能力判断同时要求当前角色为 `admin` 和角色映射中显式存在 `indicator:read`。首页状态、推荐和流式接口复用了该判断。Worker 重建会话时沿用同一判断，导致游客即使通过入口也无法执行。

现在统一读取现有目录授权及双开关，在准入时固定主体和投影。有效登录态按当前用户和角色状态解析，游客以无主体的公开授权执行。Worker 调模型、核验详情时以及 API 发送答案前复核当前授权。角色停用、账号撤销、主体改变或投影改变会丢弃受影响的结果。后台配置仍使用现有系统参数权限。

| 场景 | 变更前 | 变更后 |
| --- | --- | --- |
| 双开关开启，游客可访问公开目录 | 隐藏研发，显式请求 403 | 显示研发，可查询公开指标，使用部署的公开投影 |
| 双开关开启，普通账号和角色有效 | 隐藏研发，显式请求 403 | 显示研发，可查询该会话能读取的指标 |
| 双开关开启，有显式指标读取映射的有效管理员 | 显示研发，可使用 | 使用现有指标读取授权，可使用 |
| 任一开关关闭或 Ask AI 未就绪 | 隐藏入口 | 隐藏入口和研发示例，显式请求 403 |
| 游客且公开目录关闭 | 公共路由门禁拒绝 | 公共路由门禁返回 401 |
| 签名会话的用户或角色失效、授权存储故障 | 研发拒绝 | 准入拒绝，已开始的请求停止发布 |
| 撤销某条指标的有效目录登记 | 该证据回查失败 | 该证据、引用和复用建议撤下，受影响项标记无法核验 |
| AI 配置读写 | `system:param:read/write` | 同一套配置权限 |

`indicator:read` 属于现有的继承公开权限，合法账号无需单独配置角色映射。删除冗余的显式映射不会撤销该公开权限。匿名配置名 `internal` 表示内网公开目录投影，仍是无会话主体的公开访问。严格投影隐藏受限字段，后台原始证据有独立授权。

## 同类场景

| 类型 | 模块与文件位置 | 当前规则与原因 | 建议 |
| --- | --- | --- | --- |
| 1 · 管理配置 | [system.py](../../backend/app/fastapi/routers/system.py) 的用户、角色、菜单管理、参数、品牌、AI/额度、RAG、首页推荐路由。前端 [SystemView](../../frontend/src/components/views/SystemView.tsx) 与 [useAuthSession](../../frontend/src/hooks/useAuthSession.ts) | 系统读写按各自 `system:*` 权限，涵盖账号与角色安全、部署配置和全站内容发布 | 保留管理授权 |
| 1 · RBAC 引导与账号保护 | [permissions.py](../../backend/app/authorization/permissions.py)、[persistence.py](../../backend/app/authorization/persistence.py)、[dependencies.py](../../backend/app/fastapi/dependencies.py)、[system_management_service.py](../../backend/app/services/system_management_service.py) 的管理员初始化、角色和最后有效管理员保护 | 明确内置角色默认映射，解析当前数据库身份，防止失去系统管理入口 | 保留服务端保护。前端 [systemUsers.ts](../../frontend/src/api/systemUsers.ts) 的 Mock 自定义角色回退标签会显示为管理员，可另行改为角色名或代码 |
| 1 · 运营日志、会话 | [operation_logs.py](../../backend/app/fastapi/routers/operation_logs.py)、[auth.py](../../backend/app/fastapi/routers/auth.py)、[SystemView](../../frontend/src/components/views/SystemView.tsx) | 登录态读取本人资料。操作日志按本人和全站读权限区分，具有审计主体与操作详情 | 保留 |
| 1 · 业务写入与批量导出 | [资产、词根、指标、报表、API、码值、字段映射、上下游路由](../../backend/app/fastapi/routers)、[ModuleContent](../../frontend/src/components/app/ModuleContent.tsx)、[业务 hooks](../../frontend/src/hooks) | 编辑、启停、导入等使用业务 `*:write`，页面按钮相应受控。批量导出还受公开目录导出策略约束 | 保留 |
| 1 · 受保护目录数据 | [upstreams.py](../../backend/app/fastapi/routers/upstream.py)、[push.py](../../backend/app/fastapi/routers/push.py) 的管理详情，[metadata.py](../../backend/app/fastapi/routers/metadata.py)、[catalog_snapshots.py](../../backend/app/fastapi/routers/catalog_snapshots.py) 及 [catalog_snapshot_service.py](../../backend/app/services/catalog_snapshot_service.py) | 管理详情需要受限读取权限，导入/预览需要 Metadata 授权，快照读取校验专用发行主体、导出策略与授权租约。这些接口包含管理元数据或可批量取得数据 | 保留 |
| 1 · 血缘审计、覆盖率、对账导入 | [lineage_audit.py](../../backend/app/fastapi/routers/lineage_audit.py)、[lineage_coverage.py](../../backend/app/fastapi/routers/lineage_coverage.py)、[reconciliation.py](../../backend/app/fastapi/routers/reconciliation.py) 的发布/导入路由 | 要求当前管理员和 `metadata:write`，涉及发布离线证据、替换可见批次和导入 | 保留 |
| 2 · 首页指标研发 | [indicator_development_execution.py](../../backend/app/services/indicator_development_execution.py)、[ai_ask.py](../../backend/app/fastapi/routers/ai_ask.py)、[infrastructure.py](../../backend/app/fastapi/routers/infrastructure.py)、[SearchPortalPage](../../frontend/src/components/SearchPortalPage.tsx) | 基线存在管理员门禁，研发只查询可见目录并生成分析建议 | 本 PR 复用现有目录权限。其余普通目录浏览和查询的扫描中未确认额外的无条件管理员门禁 |
| 3 · 菜单和常规公开目录 | [system.py](../../backend/app/fastapi/routers/system.py) 的菜单列表，[public_catalog.py](../../backend/app/fastapi/public_catalog.py)、[navigationMenus.ts](../../frontend/src/routing/navigationMenus.ts)、[App.tsx](../../frontend/src/App.tsx)、[lineage_impact_catalog.py](../../backend/app/services/lineage_impact_catalog.py) | 菜单启停与 `adminOnly` 控制导航和部分血缘资产类型。严格公开投影、匿名目录关闭和编辑路由保护按原有配置运行 | 保留。涉及导航与血缘资产类型差异时先核对该实例菜单配置 |
| 3 · 血缘公开结果与原始证据 | [lineage.py](../../backend/app/fastapi/routers/lineage.py) 的影响分析访问解析及 [审计](../../backend/app/services/lineage_audit.py)、[覆盖率](../../backend/app/services/lineage_coverage.py)、[对账](../../backend/app/services/reconciliation.py) 服务 | 普通请求受目录读取权限、菜单可见类型、公开投影、`catalog_visible` 和公开行集合约束。管理员细节含未公开批次或完整原始证据 | 保留现有发布约束和原始证据访问保护 |

前端 Mock 登录使用内置演示角色，菜单和用户表单中的角色字面量用于测试数据、界面展示或表单默认值。Remote 的写入和敏感读取仍由 FastAPI 依赖与服务复核。
