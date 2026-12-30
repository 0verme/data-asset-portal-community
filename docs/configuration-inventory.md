# 配置资产与部署矩阵

由 `config/configuration-inventory.json` 生成。修改登记后执行 `python3 scripts/configuration_inventory.py --write`，提交 JSON 与本文。

共 252 项资产，192 个环境变量名称。已知有效环境名称 129 个（含工具、测试、平台和仓外契约）。各场景手填数仅计算所选部署路径。

| 类型 | 数量 |
| --- | ---: |
| YAML | 23 |
| 后台字段 | 34 |
| 平台绑定 | 2 |
| 环境 | 192 |
| 运维文件 | 1 |

| 生命周期 | 全部资产 | 环境名称 |
| --- | ---: | ---: |
| BUILD_ONLY | 7 | 7 |
| CONDITIONAL | 21 | 7 |
| DEFAULTED | 76 | 33 |
| DEPRECATED_ACTIVE | 1 | 1 |
| DEV_ONLY | 1 | 1 |
| OPS_ONLY | 12 | 11 |
| PLATFORM | 37 | 35 |
| REMOVED | 61 | 61 |
| REQUIRED | 2 | 2 |
| TEST_CI_ONLY | 32 | 32 |
| UNKNOWN | 2 | 2 |

普通后端必填 2 项。门户部署与构建按场景条件必填 10 项，含独立数据库密码及显式静态 Mock。生命周期 CONDITIONAL 是 P0 分类，另有构建项在特定场景才需手填。专项工具、测试和平台遵循各自的使用条件。

## 12 个部署场景

计数包括源码构建和所列服务的手填 ENV；YAML、账号初始化、管理员设置和 TLS 另列。独立密码 Secret 每个数据库场景按需加一。

| 场景 | P0 | 当前 | 构建 | 后端 | 其他前提 |
| --- | ---: | ---: | --- | --- | --- |
| 纯前端静态 Mock | 2 | 2 | VITE_API_MODE, DAP_STATIC_MOCK_BUILD | — | 静态演示需要显式 mock 和保护位 1；联网取得正式 Release。 |
| SQLite Community Demo | 0 | 0 | — | — | 引导生成专用 SQLite、Secret 和 Remote 环境。公开站点另行设置 strict/disabled 与 HTTPS。 |
| SQLite 正式 Remote | 3 | 2 | — | APP_SECRET_KEY, ASSET_DB_PROFILE | 准备 primary SQLite YAML、迁移、创建管理员并配置 HTTPS。 |
| PostgreSQL 正式 Remote | 3 | 2 | — | APP_SECRET_KEY, ASSET_DB_PROFILE | 准备 PG profile、schema 和认证；独立密码 Secret +1。 |
| MySQL 正式 Remote | 3 | 2 | — | APP_SECRET_KEY, ASSET_DB_PROFILE | 准备 MySQL profile 和认证；独立密码 Secret +1。 |
| GaussDB/DWS 内网正式部署 | 4 | 2 | — | APP_SECRET_KEY, ASSET_DB_PROFILE | 隔离构建依赖、经核验的交付记录、可读厂商 JAR 和 JDBC profile。独立密码 Secret +1。 |
| Local AI 问答 | 4 | 2 | — | APP_SECRET_KEY, ASSET_DB_PROFILE | 后台配置模型地址、模型名和 API Key，再启用问答。历史非敏感参数可按迁移手册导入。 |
| External RAG 独立检索 | 4 | 2 | — | APP_SECRET_KEY, ASSET_DB_PROFILE | 后台配置检索地址和 RAG 凭据，启用外部服务。使用问答生成还需配置模型和 API Key。 |
| External 问答，核验来源与运行代次 | 7 | 4 | — | APP_SECRET_KEY, ASSET_DB_PROFILE, DAP_SNAPSHOT_CATALOG_ID, DAP_SNAPSHOT_WORKLOAD_ID | 后台配置 External、索引证明、模型和两类凭据。外部服务需匹配目录和 workload 身份，证书须受信。匿名快照导出按策略另加开关。 |
| 指标研发辅助（首页与 Ask AI 流式入口） | 5 | 2 | — | APP_SECRET_KEY, ASSET_DB_PROFILE | 后台配置模型和 API Key，启用问答及指标研发子开关。使用者须有现有指标目录访问权限。 |
| 无公网的门户源码构建 | 2 | 0 | — | — | 交付完整源码、固定版本和匹配本机的全部构建依赖。无 Git 的归档可另给完整 SHA 供诊断。 |
| Python 静态代理 + SQLite Remote | 3 | 2 | — | APP_SECRET_KEY, ASSET_DB_PROFILE | 搭配已初始化的 SQLite 与管理员。代理使用默认路径、端口、后端上游；生产 HTTPS 由受信入口终止。 自定义 API 前缀需外层重写，上传品牌资源需单独路由到后端。 |

| 场景 | 回归入口 | 验收边界 |
| --- | --- | --- |
| 纯前端静态 Mock | [api-mode.test.mjs](../frontend/scripts/api-mode.test.mjs) | 显式双开关产物可在后端不可用时演示登录；静态站点发布由部署方验收。 |
| SQLite Community Demo | [test_community_demo_bootstrap.py](../backend/tests/test_community_demo_bootstrap.py) | 引导环境、隔离 SQLite 和 Remote 模式；公网数据范围与 HTTPS 在现场验收。 |
| SQLite 正式 Remote | [test_startup_profile_contract.py](../backend/tests/test_startup_profile_contract.py) | 默认 YAML、迁移、管理员、真实 ASGI 与浏览器登录使用隔离 SQLite。 |
| PostgreSQL 正式 Remote | [test_postgres_dsn_contract.py](../backend/tests/test_postgres_dsn_contract.py) | 隔离 PostgreSQL 认证、DSN 覆盖与迁移；生产数据库 NOT VERIFIED。 |
| MySQL 正式 Remote | [test_mysql_integration.py](../backend/tests/test_mysql_integration.py) | CI 使用 MySQL 8 服务执行初始化和读写；生产数据库 NOT VERIFIED。 |
| GaussDB/DWS 内网正式部署 | [test_startup_profile_contract.py](../backend/tests/test_startup_profile_contract.py) | 自定义 YAML 与占位驱动路径、离线构建。真实厂商驱动、JVM 连接与内网 DWS NOT VERIFIED。 |
| Local AI 问答 | [test_ai_ask_execution_service.py](../backend/tests/test_ai_ask_execution_service.py) | 本地检索和合成 Provider 验证授权、配额及错误处理；真实付费模型 NOT VERIFIED。 |
| External RAG 独立检索 | [test_retrieval_provider.py](../backend/tests/test_retrieval_provider.py) | 合成 HTTP/检索响应和故障路径；现场检索服务、索引、证书 NOT VERIFIED。 |
| External 问答，核验来源与运行代次 | [test_ai_ask_hybrid.py](../backend/tests/test_ai_ask_hybrid.py) | 合成授权、来源核验、旧配置迁移与阻断。离线 BGE 和 mTLS 需另跑跨仓用例，生产索引 NOT VERIFIED。 |
| 指标研发辅助（首页与 Ask AI 流式入口） | [test_indicator_development_execution.py](../backend/tests/test_indicator_development_execution.py) | 验证登录及游客目录授权、公开投影、后台子开关与应急停用。 |
| 无公网的门户源码构建 | [release-metadata.test.mjs](../frontend/scripts/release-metadata.test.mjs) | 普通构建不查询 latest。正式推广另需验证发布与交付记录。企业镜像完整性由部署方验收。 |
| Python 静态代理 + SQLite Remote | [test_serve_dist_linux.py](../frontend/tests/test_serve_dist_linux.py) | 回环代理、预构建 dist、SQLite 登录与 SSE；生产 TLS、外层重写和上传品牌链路 NOT VERIFIED。 |

## 后台运营配置归属与重置策略

运行时以 DB 为准，缺省按本表。本地基线只恢复非敏感设置。服务凭据由管理员在页面单独配置，后端加密保存。后台入口、请求消费者、存储与热更新条件见逐项登记。用户、权限、菜单、日志和业务字典的边界详见[配置手册](configuration.md#配置归属与演示站重置)。

| 字段 | 类型 | 管理入口 | 数据库存储 | 缺省 | 运行时优先级 | 需重启 | 重置策略 | 依赖 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ai.llm.baseUrl | 字符串 | 系统管理 → AI 管理；PUT /api/system/ai-llm-daily-quota | p_code_item.ext_json / AI_LLM_QUOTA_CONFIG / AI_LLM_DAILY_LIMIT | 空 | DB 已保存设置 > 后端配置契约默认值 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的模型凭据和可用的模型服务 |
| ai.llm.credential | 敏感字符串 | 系统管理 → AI 管理 · PUT /api/system/ai-llm-daily-quota | p_ai_credential.ciphertext / llm | 未配置 | 仅使用页面保存且与服务地址绑定的密文 | 无需重启 | 排除在 JSON 基线之外，同库 Demo 重置保留地址绑定的密文 | 各实例共享并妥善保护 APP_SECRET_KEY |
| ai.llm.dailyLimit | 正整数 | 系统管理 → AI 管理；PUT /api/system/ai-llm-daily-quota | p_code_item.item_value / AI_LLM_QUOTA_CONFIG / AI_LLM_DAILY_LIMIT | 50 | 专用管理 API → 保留参数行 → 请求读取 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| ai.llm.disableThinking | 布尔 | 系统管理 → AI 管理；PUT /api/system/ai-llm-daily-quota | p_code_item.ext_json / AI_LLM_QUOTA_CONFIG / AI_LLM_DAILY_LIMIT | false | DB 已保存设置 > 后端配置契约默认值 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的模型凭据和可用的模型服务 |
| ai.llm.enabled | 布尔 | 系统管理 → AI 管理；PUT /api/system/ai-llm-daily-quota | p_code_item.ext_json / AI_LLM_QUOTA_CONFIG / AI_LLM_DAILY_LIMIT | false | AI_LLM_FORCE_DISABLED 应急停用 > DB 主开关 > false | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的模型凭据和可用的模型服务 |
| ai.llm.indicatorDevelopmentEnabled | 布尔 | 系统管理 → AI 管理 → 指标研发辅助 | p_code_item.ext_json / AI_LLM_QUOTA_CONFIG / AI_LLM_DAILY_LIMIT | false | DB 子开关 > false。还需主开关、部署应急策略、Ask AI 就绪及现有 indicator:read 授权（含公开目录授权）。 | 保存后下次读取生效 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的模型凭据和可用的模型服务 |
| ai.llm.maxTokens | 整数 | 系统管理 → AI 管理；PUT /api/system/ai-llm-daily-quota | p_code_item.ext_json / AI_LLM_QUOTA_CONFIG / AI_LLM_DAILY_LIMIT | 3072 | DB 已保存设置 > 后端配置契约默认值 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的模型凭据和可用的模型服务 |
| ai.llm.model | 字符串 | 系统管理 → AI 管理；PUT /api/system/ai-llm-daily-quota | p_code_item.ext_json / AI_LLM_QUOTA_CONFIG / AI_LLM_DAILY_LIMIT | 空 | DB 已保存设置 > 后端配置契约默认值 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的模型凭据和可用的模型服务 |
| ai.llm.timeoutMs | 整数（毫秒） | 系统管理 → AI 管理；PUT /api/system/ai-llm-daily-quota | p_code_item.ext_json / AI_LLM_QUOTA_CONFIG / AI_LLM_DAILY_LIMIT | 30000 | DB 已保存设置 > 后端配置契约默认值 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的模型凭据和可用的模型服务 |
| branding.hero.search_placeholder | zh-CN / en-US 双语字符串对象 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | 随版本内置中英文搜索提示 | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| branding.hero.subtitle | zh-CN / en-US 双语字符串对象 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | 随版本内置中英文副标题 | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| branding.hero.title | zh-CN / en-US 双语字符串对象 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | 数据资产门户 / Data Asset Portal | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| branding.login.hint | zh-CN / en-US 双语字符串对象 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | 随版本内置中英文登录提示 | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| branding.site.announcement | zh-CN / en-US 双语字符串对象 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | 双语空串 | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| branding.site.default_accent | 枚举字符串 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | purple | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| branding.site.display_name | zh-CN / en-US 双语字符串对象 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | 数据资产门户 / Data Asset Portal | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| branding.site.favicon_url | 站内 URL 字符串 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | /brand/favicon.ico | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 默认打包资源或 uploads/branding/ 内通过摘要校验的文件 |
| branding.site.logo_url | 站内 URL 字符串 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | /brand/logo.svg | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 默认打包资源或 uploads/branding/ 内通过摘要校验的文件 |
| branding.site.show_footer_external_links | 布尔 | 系统管理 → 站点品牌配置 → 页脚设置；system:param:read 读取，system:param:write 保存与恢复，公共品牌接口允许匿名读取 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | true | Remote 已保存布尔值优先，缺省及 Mock 使用内置默认 | 无需重启或重新构建；保存后当前页重新读取，其他打开页面按 60 秒周期重新验证 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| branding.site.title | zh-CN / en-US 双语字符串对象 | 系统管理 → 站点品牌 | p_code_item.ext_json / SITE_BRANDING_CONFIG / CONFIG | 数据资产门户 / Data Asset Portal | 保留 SITE_BRANDING_CONFIG/CONFIG；浏览器个人配色优先于站点默认 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| homepage.category | 枚举字符串 | 系统管理 → 首页推荐配置；/api/system/search-hot-keywords | p_search_hot_keyword | all | 实时 DB 集合；迁移与标准 Seed 提供初始项 | 否，后续请求读取 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| homepage.enabled | Y / N | 系统管理 → 首页推荐配置；/api/system/search-hot-keywords | p_search_hot_keyword | Y | 实时 DB 集合；迁移与标准 Seed 提供初始项 | 否，后续请求读取 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| homepage.groups | 有序数组 | 系统管理 → 首页推荐配置；/api/system/search-hot-keywords/groups | p_code_item.ext_json / HOME_RECOMMENDATION_GROUPS / DEFAULT | 问 AI 示例 10、指标研发 20、热门搜索 30；全部显示 | 实时数据库行优先；首次修改时写入 | 否，后续请求读取 | 从经审核的 homepage.groups 恢复；缺省使用新库默认值 | 无 |
| homepage.items | 有序数组 | 系统管理 → 首页推荐配置；/api/system/search-hot-keywords | p_search_hot_keyword | 三类标准推荐 Seed | 实时 DB 集合；迁移与标准 Seed 提供初始项 | 否，后续请求读取 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| homepage.keyword | 字符串 | 系统管理 → 首页推荐配置；/api/system/search-hot-keywords | p_search_hot_keyword | 新增时必填 | 实时 DB 集合；迁移与标准 Seed 提供初始项 | 否，后续请求读取 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| homepage.sortOrder | 整数 | 系统管理 → 首页推荐配置；/api/system/search-hot-keywords | p_search_hot_keyword | 10（服务默认） | 实时 DB 集合；迁移与标准 Seed 提供初始项 | 否，后续请求读取 | 新库重置为默认/Seed，恢复已确认基线字段 | 无 |
| rag.credential | 敏感字符串 | 系统管理 → AI 管理 · PUT /api/system/rag-search-config | p_ai_credential.ciphertext / rag | 未配置 | 仅使用页面保存且与服务地址绑定的密文 | 无需重启 | 排除在 JSON 基线之外，同库 Demo 重置保留地址绑定的密文 | 各实例共享并妥善保护 APP_SECRET_KEY |
| rag.enabled | 布尔 | 系统管理 → AI 管理 → 检索配置 | p_code_item.ext_json / RAG_SEARCH_CONFIG / DEFAULT | false | 专用管理 API → 保留参数行 → 请求读取 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的 RAG 凭据和可用的外部检索服务 |
| rag.requireIndexProof | 布尔 | 系统管理 → AI 管理（只读提示），管理 API 或受控基线 | p_code_item.ext_json / RAG_SEARCH_CONFIG / DEFAULT | 未设置，旧 hybrid 迁移时固定为 true | 旧 Hybrid 要求或已保存的核验要求优先 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的 RAG 凭据和可用的外部检索服务 |
| rag.retrievalMode | 枚举或历史缺省 | 系统管理 → AI 管理 → 检索配置 | p_code_item.ext_json / RAG_SEARCH_CONFIG / DEFAULT | 无字段：enabled 为真推导 external，否则 local | 专用管理 API → 保留参数行 → 请求读取 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的 RAG 凭据和可用的外部检索服务 |
| rag.serviceUrl | 字符串 | 系统管理 → AI 管理 → 检索配置 | p_code_item.ext_json / RAG_SEARCH_CONFIG / DEFAULT | 空 | 专用管理 API → 保留参数行 → 请求读取 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的 RAG 凭据和可用的外部检索服务 |
| rag.strategy | 枚举 | 系统管理 → AI 管理 → 检索配置 | p_code_item.ext_json / RAG_SEARCH_CONFIG / DEFAULT | auto | 专用管理 API → 保留参数行 → 请求读取 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的 RAG 凭据和可用的外部检索服务 |
| rag.timeoutMs | 整数（毫秒） | 系统管理 → AI 管理 → 检索配置 | p_code_item.ext_json / RAG_SEARCH_CONFIG / DEFAULT | 2000 | 专用管理 API → 保留参数行 → 请求读取 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的 RAG 凭据和可用的外部检索服务 |
| rag.topK | 整数 | 系统管理 → AI 管理 → 检索配置 | p_code_item.ext_json / RAG_SEARCH_CONFIG / DEFAULT | 5 | 专用管理 API → 保留参数行 → 请求读取 | 保存提交后供后续读取；客户端需重新取得配置 | 新库重置为默认/Seed，恢复已确认基线字段 | 页面配置的 RAG 凭据和可用的外部检索服务 |

## 检查范围与例外

- Python 检查 os.getenv、os.environ 及 settings 包装函数的字面量和模块常量。facade.resolve_db_profile_name 的默认选择器为 ASSET_DB_PROFILE；自定义 CLI 参数需人工复核。
- 七项历史 AI 参数只允许一次性迁移命令读取。两项已退役的服务凭据环境变量禁止读取。动态字符串拼接、第三方库、外部启动器、CI 注入值和环境字典遍历需代码审查。
- 前端检查命名 env 属性及字面量下标；Shell/PowerShell 检查应用前缀变量展开。测试、Demo 环境清理、文档迁移引用和平台自动变量不作为正式消费者。
- ASSET_AUTH_DB_PROFILE 只允许 facade 的旧名一致性检查；两项 UNKNOWN 只在既有日志 handler 内读取。

## Docker Compose（7）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `DAP_APP_ENV` | DEFAULTED | development | 启用 HTTPS 安全会话时设为 production |
| `DAP_BACKEND_IMAGE` | DEFAULTED | <Compose 项目名>-backend:local | 切换版本时指定候选后端镜像，保留旧标签 |
| `DAP_DB_PASSWORD` | CONDITIONAL | 无 | Compose 应用数据库认证 |
| `DAP_HTTP_PORT` | DEFAULTED | 8080 | 仅端口冲突时覆盖 |
| `DAP_POSTGRES_PASSWORD` | CONDITIONAL | 无 | Compose PostgreSQL 初始化 |
| `DAP_SESSION_KEY` | CONDITIONAL | 无 | Compose 会话签名 |
| `DAP_WEB_IMAGE` | DEFAULTED | <Compose 项目名>-web:local | 切换版本时指定候选 Web 镜像，保留旧标签 |

## Python 静态代理（4）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `DAP_BACKEND_URL` | DEFAULTED | http://127.0.0.1:15099 | 可省略 |
| `DAP_FRONTEND_DIST` | DEFAULTED | 脚本旁 dist | 可省略 |
| `DAP_HOST` | DEFAULTED | 0.0.0.0 | 可省略 |
| `DAP_PORT` | DEFAULTED | 15198 | 可省略 |

## Release（3）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `DAP_BUILD_SHA` | DEFAULTED | 本 checkout HEAD；无 Git 时 null | 可省略 |
| `DAP_RELEASE_TAG` | DEFAULTED | frontend/release.json 的 productVersion | 可省略 |
| `DAP_RELEASE_TOKEN` | BUILD_ONLY | GITHUB_TOKEN 或匿名请求 | 可选，仅用于发布后对账 |

## 专项运维（12）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `DAP_API_BASE_URL` | OPS_ONLY | 空 | DWS 导入且未提供 --api-base-url |
| `DAP_MEASURE_TOKEN` | OPS_ONLY | 无 | 需要认证的本地测量 |
| `DAP_PASSWORD` | OPS_ONLY | 空 | 无可用 session 的接入工具登录 |
| `DAP_SESSION` | OPS_ONLY | 空 | 接入工具 session 认证路径 |
| `DAP_SESSION_COOKIE` | OPS_ONLY | 空 | 元数据接入或受保护导入；专用接入工具兼容名，DWS 脚本仍直接支持 |
| `DAP_USERNAME` | OPS_ONLY | 空 | 无可用 session 的接入工具登录 |
| `DWS_SCRIPT_DIR` | OPS_ONLY | /opt/data-asset-portal/dws-scripts | DWS 导入目录不同于默认且未传 --directory |
| `LINEAGE_JOB_TABLE` | OPS_ONLY | p_job | 非默认调度表名才填写 |
| `LINEAGE_PROGRAM_TABLE` | OPS_ONLY | p_program | 非默认调度表名才填写 |
| `SYNC_PG_DSN` | OPS_ONLY | 无 | 运行 sync_from_pg.py |
| `SYNC_PG_SCHEMA` | OPS_ONLY | dap | 自定义导出 schema |
| `demo.personal-overrides.json` | OPS_ONLY | 无站点私有基线；仓库提供脱敏模板 | 启用公网演示全量重置的受控部署 |

## 前端（7）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `DAP_STATIC_MOCK_BUILD` | BUILD_ONLY | 未开启 | 仅显式静态 Mock 产物 |
| `VITE_API_BASE_URL` | BUILD_ONLY | /api | 可省略 |
| `VITE_API_MODE` | BUILD_ONLY | build: remote；serve: mock | 静态 Mock 构建时显式指定 mock，另需保护开关 |
| `VITE_API_TIMEOUT` | BUILD_ONLY | 60000 ms | 可省略 |
| `VITE_APPEARANCE_SCOPE` | BUILD_ONLY | Vite BASE_URL | 可省略 |
| `VITE_BACKEND_URL` | DEV_ONLY | http://127.0.0.1:15099 | 可省略 |
| `VITE_DEFAULT_ACCENT` | BUILD_ONLY | purple | 可省略 |

## 历史接口（61）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `AI_ASK_ENABLED` | REMOVED | 无运行时默认值 | 使用 migrate_ai_llm_env.py 迁移到 ai.llm.enabled，验证后移除旧赋值。 |
| `AI_INDICATOR_DEVELOPMENT_ENABLED` | REMOVED | 无运行时默认值 | 使用 migrate_ai_llm_env.py 迁移到 ai.llm.indicatorDevelopmentEnabled，验证后移除旧赋值。 |
| `AI_LLM_API_KEY` | REMOVED | 无 | 在「系统管理 → AI 管理」重新填写模型 API Key，移除旧部署赋值。旧环境变量不再生效。 |
| `AI_LLM_BASE_URL` | REMOVED | 无运行时默认值 | 使用 migrate_ai_llm_env.py 迁移到 ai.llm.baseUrl，验证后移除旧赋值。 |
| `AI_LLM_DISABLE_THINKING` | REMOVED | 无运行时默认值 | 使用 migrate_ai_llm_env.py 迁移到 ai.llm.disableThinking，验证后移除旧赋值。 |
| `AI_LLM_MAX_TOKENS` | REMOVED | 无运行时默认值 | 使用 migrate_ai_llm_env.py 迁移到 ai.llm.maxTokens，验证后移除旧赋值。 |
| `AI_LLM_MODEL` | REMOVED | 无运行时默认值 | 使用 migrate_ai_llm_env.py 迁移到 ai.llm.model，验证后移除旧赋值。 |
| `AI_LLM_TIMEOUT_MS` | REMOVED | 无运行时默认值 | 使用 migrate_ai_llm_env.py 迁移到 ai.llm.timeoutMs，验证后移除旧赋值。 |
| `APP_PAGE_SIZE_DEFAULT` | REMOVED | 无生效默认 | 服务自身的默认每页数量 + PAGE_SIZE_MAX=200 |
| `APP_PAGE_SIZE_MAX` | REMOVED | 无生效默认 | 服务自身的默认每页数量 + PAGE_SIZE_MAX=200 |
| `APP_SLOW_SERVICE_SECONDS` | REMOVED | 无生效默认 | 时长阈值代码常量 |
| `ASSET_ADMIN_DISPLAY_NAME` | REMOVED | 无生效默认 | 交互式 create_admin.py；无默认管理员凭据 |
| `ASSET_ADMIN_PASSWORD` | REMOVED | 无生效默认 | 交互式 create_admin.py；无默认管理员凭据 |
| `ASSET_ADMIN_USER` | REMOVED | 无生效默认 | 交互式 create_admin.py；无默认管理员凭据 |
| `ASSET_DATA_SOURCE` | REMOVED | 无生效默认 | 数据和认证模式绑定 VITE_API_MODE；后端数据库授权 |
| `ASSET_DB_CONNECT_TIMEOUT_SECONDS` | REMOVED | 无生效默认 | database.yaml 选定 profile.connect_timeout |
| `ASSET_DB_DATABASE` | REMOVED | 无生效默认 | database.yaml 选定 profile.database |
| `ASSET_DB_DSN` | REMOVED | 无生效默认 | database.yaml 选定 profile.dsn |
| `ASSET_DB_HOST` | REMOVED | 无生效默认 | database.yaml 选定 profile.host |
| `ASSET_DB_JDBC_URL` | REMOVED | 无生效默认 | database.yaml 选定 profile.jdbc_url |
| `ASSET_DB_PORT` | REMOVED | 无生效默认 | database.yaml 选定 profile.port |
| `ASSET_DB_SOCKET_TIMEOUT_SECONDS` | REMOVED | 无生效默认 | database.yaml 选定 profile.socket_timeout |
| `ASSET_DB_STATEMENT_TIMEOUT_MS` | REMOVED | 无生效默认 | database.yaml 选定 profile.statement_timeout_ms |
| `ASSET_DB_TYPE` | REMOVED | 无生效默认 | database.yaml 选定 profile.type |
| `ASSET_DB_USER` | REMOVED | 无生效默认 | database.yaml 选定 profile.user |
| `ASSET_DISABLED_MODULES` | REMOVED | 无生效默认 | Community 固定 capabilities / 路由集合 |
| `ASSET_EDITION` | REMOVED | 无生效默认 | Community 固定 capabilities / 路由集合 |
| `ASSET_ENABLED_MODULES` | REMOVED | 无生效默认 | Community 固定 capabilities / 路由集合 |
| `ASSET_MODULE_STRICT` | REMOVED | 无生效默认 | Community 固定 capabilities / 路由集合 |
| `ASSET_OPERATOR` | REMOVED | 无生效默认 | 受信请求身份或固定系统主体 system |
| `ASSET_RUNTIME_PROFILE` | REMOVED | 无生效默认 | 显式 profile + YAML；旧 community.yaml 选择器已退出 |
| `AUTH_MODE` | REMOVED | 无生效默认 | 数据和认证模式绑定 VITE_API_MODE；后端数据库授权 |
| `BACKEND_RUNTIME` | REMOVED | 无生效默认 | 唯一 FastAPI ASGI 入口 |
| `COMMON_CODE_CACHE_TTL_SECONDS` | REMOVED | 无生效默认 | CommonCodeService 固定缓存 TTL |
| `COMMUNITY_DEMO_BOOTSTRAP` | REMOVED | 无生效默认 | Demo 生成隔离 YAML、密钥与子进程环境；进程优先 |
| `FIELD_MAPPING_STATS_CACHE_TTL_SECONDS` | REMOVED | 无生效默认 | 字段映射统计实现/缓存策略由代码维护 |
| `FLASK_CORS_ORIGINS` | REMOVED | 无生效默认 | APP_CORS_ORIGINS |
| `FLASK_DEBUG` | REMOVED | 无生效默认 | APP_DEBUG |
| `FLASK_ENV` | REMOVED | 无生效默认 | APP_ENV |
| `FLASK_HOST` | REMOVED | 无生效默认 | Uvicorn --host / --port |
| `FLASK_MAX_CONTENT_LENGTH_MB` | REMOVED | 无生效默认 | APP_MAX_CONTENT_LENGTH_MB |
| `FLASK_PORT` | REMOVED | 无生效默认 | Uvicorn --host / --port |
| `FLASK_SECRET_KEY` | REMOVED | 无生效默认 | APP_SECRET_KEY |
| `LINEAGE_DB_PROFILE` | REMOVED | 无生效默认 | 统一 ASSET_DB_PROFILE；已有 ACTIVE 快照状态决定结果 |
| `LINEAGE_STORAGE_MODE` | REMOVED | 无生效默认 | 统一 ASSET_DB_PROFILE；已有 ACTIVE 快照状态决定结果 |
| `METADATA_MAX_ASSETS_PER_REQUEST` | REMOVED | 无生效默认 | 元数据批次/字段容量代码常量；与仍有效的血缘上限分开 |
| `METADATA_MAX_FIELDS_PER_ASSET` | REMOVED | 无生效默认 | 元数据批次/字段容量代码常量；与仍有效的血缘上限分开 |
| `METADATA_MAX_TOTAL_FIELDS` | REMOVED | 无生效默认 | 元数据批次/字段容量代码常量；与仍有效的血缘上限分开 |
| `PORTAL_STATS_CACHE_TTL_SECONDS` | REMOVED | 无生效默认 | PortalService 固定缓存 TTL |
| `RAG_SEARCH_SERVICE_TOKEN` | REMOVED | 无 | 在「系统管理 → AI 管理」重新填写 RAG 服务 Token，移除旧部署赋值。旧环境变量不再生效。 |
| `SEARCH_DEFAULT_LIMIT` | REMOVED | 无生效默认 | SearchService 中的搜索上限与默认值 |
| `SEARCH_MAX_LIMIT` | REMOVED | 无生效默认 | SearchService 中的搜索上限与默认值 |
| `SEARCH_MODULE_LIMIT` | REMOVED | 无生效默认 | SearchService 中的搜索上限与默认值 |
| `TARO_APP_API_BASE_URL` | REMOVED | 无生效默认 | 历史小程序模板已移出当前工作树 |
| `TARO_APP_ID` | REMOVED | 无生效默认 | 历史小程序模板已移出当前工作树 |
| `VITE_AUTH_MODE` | REMOVED | 无生效默认 | 数据和认证模式绑定 VITE_API_MODE；后端数据库授权 |
| `VITE_ENABLED_MODULES` | REMOVED | 无生效默认 | Community 固定 capabilities / 路由集合 |
| `VITE_MOCK_AUTH_NAME` | REMOVED | 无生效默认 | 显式 Mock 的固定演示身份逻辑 |
| `VITE_MOCK_AUTH_PASSWORD` | REMOVED | 无生效默认 | 显式 Mock 的固定演示身份逻辑 |
| `VITE_MOCK_AUTH_ROLE` | REMOVED | 无生效默认 | 显式 Mock 的固定演示身份逻辑 |
| `VITE_MOCK_AUTH_USER` | REMOVED | 无生效默认 | 显式 Mock 的固定演示身份逻辑 |

## 后台参数（34）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `ai.llm.baseUrl` | CONDITIONAL | 空 | 启用问答前填写服务地址、模型和凭据 |
| `ai.llm.credential` | CONDITIONAL | 未配置 | 启用模型调用 |
| `ai.llm.dailyLimit` | DEFAULTED | 50 | 可省略 |
| `ai.llm.disableThinking` | DEFAULTED | false | 可省略 |
| `ai.llm.enabled` | CONDITIONAL | false | 启用问答前填写服务地址、模型和凭据 |
| `ai.llm.indicatorDevelopmentEnabled` | DEFAULTED | false | 可省略 |
| `ai.llm.maxTokens` | DEFAULTED | 3072 | 可省略 |
| `ai.llm.model` | CONDITIONAL | 空 | 启用问答前填写服务地址、模型和凭据 |
| `ai.llm.timeoutMs` | DEFAULTED | 30000 | 可省略 |
| `branding.hero.search_placeholder` | DEFAULTED | 随版本内置中英文搜索提示 | 可省，公共接口可返回内置品牌 |
| `branding.hero.subtitle` | DEFAULTED | 随版本内置中英文副标题 | 可省，公共接口可返回内置品牌 |
| `branding.hero.title` | DEFAULTED | 数据资产门户 / Data Asset Portal | 可省，公共接口可返回内置品牌 |
| `branding.login.hint` | DEFAULTED | 随版本内置中英文登录提示 | 可省，公共接口可返回内置品牌 |
| `branding.site.announcement` | DEFAULTED | 双语空串 | 可省，公共接口可返回内置品牌 |
| `branding.site.default_accent` | DEFAULTED | purple | 可省，公共接口可返回内置品牌 |
| `branding.site.display_name` | DEFAULTED | 数据资产门户 / Data Asset Portal | 可省，公共接口可返回内置品牌 |
| `branding.site.favicon_url` | DEFAULTED | /brand/favicon.ico | 可省，公共接口可返回内置品牌 |
| `branding.site.logo_url` | DEFAULTED | /brand/logo.svg | 可省，公共接口可返回内置品牌 |
| `branding.site.show_footer_external_links` | DEFAULTED | true | 可省，缺省及恢复默认时开启 |
| `branding.site.title` | DEFAULTED | 数据资产门户 / Data Asset Portal | 可省，公共接口可返回内置品牌 |
| `homepage.category` | DEFAULTED | all | 后台可维护 |
| `homepage.enabled` | DEFAULTED | Y | 后台可维护 |
| `homepage.groups` | DEFAULTED | 问 AI 示例 10、指标研发 20、热门搜索 30；全部显示 | 后台可维护 |
| `homepage.items` | DEFAULTED | 三类标准推荐 Seed | 后台可维护 |
| `homepage.keyword` | DEFAULTED | 新增时必填 | 后台可维护 |
| `homepage.sortOrder` | DEFAULTED | 10（服务默认） | 后台可维护 |
| `rag.credential` | CONDITIONAL | 未配置 | 启用外部检索 |
| `rag.enabled` | CONDITIONAL | false | 外部检索需 true |
| `rag.requireIndexProof` | CONDITIONAL | 未设置，旧 hybrid 迁移时固定为 true | 显式旧 Hybrid、已迁移的配置或管理员显式要求核验 |
| `rag.retrievalMode` | CONDITIONAL | 无字段：enabled 为真推导 external，否则 local | 新写入只能选择 Local 或 External |
| `rag.serviceUrl` | CONDITIONAL | 空 | 启用外部检索或相关资产推荐 |
| `rag.strategy` | DEFAULTED | auto | 旧配置兼容字段 |
| `rag.timeoutMs` | DEFAULTED | 2000 | 可省 |
| `rag.topK` | DEFAULTED | 5 | 可省 |

## 后端门户（32）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `AI_ASK_DB_TIMEOUT_SECONDS` | DEFAULTED | 10 | 可省略 |
| `AI_ASK_MAX_CONCURRENCY` | DEFAULTED | 2 | 可省略 |
| `AI_ASK_MAX_QUEUE` | DEFAULTED | 4 | 可省略 |
| `AI_ASK_QUEUE_WAIT_MS` | DEFAULTED | 5000 | 可省略 |
| `AI_ASK_WORKER_TIMEOUT_SECONDS` | DEFAULTED | 115 | 可省略 |
| `AI_LLM_FORCE_DISABLED` | DEFAULTED | 未设置 | 可省略 |
| `AI_LLM_MAX_CONCURRENCY` | DEFAULTED | 2 | 可省略 |
| `APP_CORS_ORIGINS` | DEFAULTED | [] | 可省略 |
| `APP_DEBUG` | DEFAULTED | false | 可省略 |
| `APP_ENV` | DEFAULTED | production | 可省略 |
| `APP_LOG_BACKUP_COUNT` | UNKNOWN | 5 | 可省略 |
| `APP_LOG_LEVEL` | DEFAULTED | INFO | 可省略 |
| `APP_LOG_MAX_BYTES` | UNKNOWN | 2097152 | 可省略 |
| `APP_MAX_CONTENT_LENGTH_MB` | DEFAULTED | 128 | 可省略 |
| `APP_SECRET_KEY` | REQUIRED | 无 | 门户会话与 AI 服务凭据保护 |
| `ASSET_AUTH_DB_PROFILE` | DEPRECATED_ACTIVE | 无 | 先固定 ASSET_DB_PROFILE 并验证认证及 RBAC，再从全部注入层移除旧名。维护者确认受支持升级路径无依赖且完成至少一个正式版本的弃用通知后移除一致性校验。 |
| `ASSET_DB_CONFIG_PATH` | DEFAULTED | backend/configs/database.yaml | 可省略 |
| `ASSET_DB_JAR_PATH` | DEFAULTED | GaussDB profile.jar_path → backend/resources/jars/gaussdb-jdbc.jar | 可省略 |
| `ASSET_DB_PASSWORD` | DEFAULTED | 所选 profile 的 password / DSN 鉴权 | 使用无内嵌密码的远端参数式 profile 时需注入 |
| `ASSET_DB_PROFILE` | REQUIRED | 无 | 正常数据库业务可用；单纯创建 ASGI 或 healthz 不等于业务可用 |
| `ASSET_SCHEMA_PREFIX` | DEFAULTED | 空字符串 | 可省略 |
| `ASSET_TRUST_PROXY_HEADERS` | DEFAULTED | false | 可省略 |
| `AUTH_SESSION_DAYS` | DEFAULTED | 14 | 可省略 |
| `DAP_BUSINESS_SEARCH_DIR` | CONDITIONAL | 无 | External 已获准的报表、API、词根或手工码值表头问答与引用 |
| `DAP_INDICATOR_SEARCH_DIR` | CONDITIONAL | 无 | External 受信指标问答或研发 |
| `DAP_SNAPSHOT_CATALOG_ID` | CONDITIONAL | 无 | External 要求来源与代次核验 |
| `DAP_SNAPSHOT_WORKLOAD_ID` | CONDITIONAL | 无 | External 要求来源与代次核验 |
| `METADATA_MAX_BODY_MB` | DEFAULTED | 96 | 可省略 |
| `METADATA_MAX_LINEAGE_EDGES` | DEFAULTED | 75000 | 可省略 |
| `METADATA_MAX_LINEAGE_NODES` | DEFAULTED | 30000 | 可省略 |
| `PUBLIC_CATALOG_EXPORT_ENABLED` | DEFAULTED | false | 可省略 |
| `PUBLIC_CATALOG_PROFILE` | DEFAULTED | internal | 可省略 |

## 外部 RAG 服务（8）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `DAP_RAG_INDEX_PATH` | PLATFORM | DAP 不拥有外部默认 | 外部 Lab 服务/工具按其版本契约配置 |
| `DAP_RAG_MODEL_PATH` | PLATFORM | DAP 不拥有外部默认 | 外部 Lab 服务/工具按其版本契约配置 |
| `DAP_RAG_PORT` | PLATFORM | DAP 不拥有外部默认 | 外部 Lab 服务/工具按其版本契约配置 |
| `DAP_RAG_SEARCH_MODE` | PLATFORM | DAP 不拥有外部默认 | 外部 Lab 服务/工具按其版本契约配置 |
| `DAP_RAG_SERVICE_TOKEN` | PLATFORM | DAP 不拥有外部默认 | 外部 Lab 服务/工具按其版本契约配置 |
| `DAP_SNAPSHOT_CA` | PLATFORM | DAP 不拥有外部默认 | 外部 Lab 服务/工具按其版本契约配置 |
| `DAP_SNAPSHOT_CERT` | PLATFORM | DAP 不拥有外部默认 | 外部 Lab 服务/工具按其版本契约配置 |
| `DAP_SNAPSHOT_KEY` | PLATFORM | DAP 不拥有外部默认 | 外部 Lab 服务/工具按其版本契约配置 |

## 数据库 YAML（23）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `database.profile.charset` | DEFAULTED | utf8mb4 | MySQL 可选 |
| `database.profile.collation` | DEFAULTED | utf8mb4_unicode_ci | MySQL 可选 |
| `database.profile.connect_timeout` | DEFAULTED | 30 秒（入口 provider） | PG/MySQL/DWS |
| `database.profile.database` | CONDITIONAL | 无 | SQLite 文件；PG 无 DSN；MySQL 必填 |
| `database.profile.dbname` | DEFAULTED | 无 | PG 的 database 替代拼写 |
| `database.profile.driver` | DEFAULTED | com.huawei.gauss200.jdbc.Driver（DWS）；MySQL 使用 PyMySQL | DWS 可换厂商类名 |
| `database.profile.dsn` | DEFAULTED | 无 | 可代替 PG 分项连接 |
| `database.profile.host` | DEFAULTED | 127.0.0.1 | PG/MySQL 参数式连接偏离默认时 |
| `database.profile.jar_path` | DEFAULTED | backend/resources/jars/gaussdb-jdbc.jar | DWS 驱动不在缺省位置时 |
| `database.profile.jdbc_url` | CONDITIONAL | 无 | DWS/GaussDB |
| `database.profile.max_overflow` | DEFAULTED | 10 | PG/MySQL |
| `database.profile.password` | CONDITIONAL | 无，可由 ASSET_DB_PASSWORD 注入 | MySQL、DWS、PG 无 DSN |
| `database.profile.pool_recycle` | DEFAULTED | 1800 | PG/MySQL |
| `database.profile.pool_size` | DEFAULTED | 5 | PG/MySQL |
| `database.profile.pool_timeout` | DEFAULTED | 30 | PG/MySQL |
| `database.profile.port` | DEFAULTED | PG 5432 / MySQL 3306 | 非标准端口 |
| `database.profile.read_timeout` | DEFAULTED | 120 秒（常规 MySQL provider） | MySQL |
| `database.profile.schema` | CONDITIONAL | 无 | PG 和 DWS 必填；SQLite 逻辑 dwp，MySQL 随库 |
| `database.profile.socket_timeout` | DEFAULTED | 默认 statement 基准 120 秒 | DWS |
| `database.profile.statement_timeout_ms` | DEFAULTED | 120000 | PG/DWS |
| `database.profile.type` | DEFAULTED | gaussdb | 所有 profile，建议明确指定 |
| `database.profile.user` | CONDITIONAL | 无 | MySQL、DWS、PG 无 DSN 必填 |
| `database.profile.write_timeout` | DEFAULTED | 120 秒（常规 MySQL provider） | MySQL |

## 测试与CI（32）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `AI_ASK_SSE_FIXTURE_UPDATE` | TEST_CI_ONLY | 关闭 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `BROWSER_RESULT` | TEST_CI_ONLY | 空 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `CORE_RESULT` | TEST_CI_ONLY | 空 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_403_TEST_ROOT` | TEST_CI_ONLY | 系统临时目录 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_521_TEST_DIR` | TEST_CI_ONLY | 系统临时目录 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_CATALOG_LIVE_API_E2E` | TEST_CI_ONLY | 关闭 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_EVAL_SESSION` | TEST_CI_ONLY | 无，匿名 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_KUMO_BASE_URL` | TEST_CI_ONLY | http://127.0.0.1:4178 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_KUMO_TEST_OUTPUT` | TEST_CI_ONLY | RUNNER_TEMP | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_LINEAGE_REMOTE_E2E` | TEST_CI_ONLY | 关闭 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_LINEAGE_TEST_PORT` | TEST_CI_ONLY | 18726 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_PORTAL_CAPTURE` | TEST_CI_ONLY | 关闭 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_PORTAL_REMOTE_E2E` | TEST_CI_ONLY | 关闭 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_TEST_PASSWORD_FILE` | TEST_CI_ONLY | 无 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DAP_TEST_USER` | TEST_CI_ONLY | 无 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DENY_CREATE` | TEST_CI_ONLY | 未设置 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `DOCS_ONLY` | TEST_CI_ONLY | false | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `EVENT_NAME` | TEST_CI_ONLY | 空 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `GITHUB_BASE_SHA` | TEST_CI_ONLY | 空 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `GITHUB_HEAD_SHA` | TEST_CI_ONLY | 空 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `GUARD_RESULT` | TEST_CI_ONLY | 空 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `LAB_TEST_BGE_MODEL` | TEST_CI_ONLY | 跨仓测试默认跳过 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `LAB_TEST_PYTHON` | TEST_CI_ONLY | 跨仓测试默认跳过 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `LAB_TEST_REAL_LLM` | TEST_CI_ONLY | 关闭 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `LAB_TEST_SOURCE` | TEST_CI_ONLY | 跨仓测试默认跳过 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `PR_FIXTURE` | TEST_CI_ONLY | 测试脚本注入临时路径 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `RELEASE_TAG` | TEST_CI_ONLY | 无 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `SERVE_DIST_SCRIPT` | TEST_CI_ONLY | frontend/serve-dist-linux.py | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `TEST_DATABASE_CONFIG_PATH` | TEST_CI_ONLY | 无 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `TEST_DATABASE_PROFILE` | TEST_CI_ONLY | 无 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `TEST_MYSQL_DATABASE_CONFIG_PATH` | TEST_CI_ONLY | 无 | 仅对应 fixture、回归或工作流使用；见读取位置 |
| `TEST_MYSQL_DATABASE_PROFILE` | TEST_CI_ONLY | 无 | 仅对应 fixture、回归或工作流使用；见读取位置 |

## 运行平台（29）

| 名称 | 生命周期 | 默认值 | 适用条件 / 迁移 |
| --- | --- | --- | --- |
| `BASE_URL` | PLATFORM | Vite base，通常 / | 可省略 |
| `CI` | PLATFORM | 本地未设 | 可省略 |
| `DEV` | PLATFORM | Vite 按命令生成 | 可省略 |
| `GH_TOKEN` | PLATFORM | Actions github.token | 可省略 |
| `GITHUB_EVENT_NAME` | PLATFORM | 普通非发布事件 | 可省略 |
| `GITHUB_EVENT_PATH` | PLATFORM | 无 | 可省略 |
| `GITHUB_OUTPUT` | PLATFORM | 无 | 可省略 |
| `GITHUB_REF` | PLATFORM | 无 | 可省略 |
| `GITHUB_REPOSITORY` | PLATFORM | 0verme/data-asset-portal-community | 可省略 |
| `GITHUB_SHA` | PLATFORM | 工作流 HEAD | 可省略 |
| `GITHUB_STEP_SUMMARY` | PLATFORM | 无 | 可省略 |
| `GITHUB_TOKEN` | PLATFORM | 匿名或 Actions 注入 | 可省略 |
| `HOME` | PLATFORM | 测试分配临时目录 | 可省略 |
| `MYSQL_DATABASE` | PLATFORM | CI service 配置 asset_portal_test | 可省略 |
| `MYSQL_ROOT_PASSWORD` | PLATFORM | CI 合成值 | 可省略 |
| `NODE_ENV` | PLATFORM | Demo/发布自检显式 development | 可省略 |
| `NPM_CONFIG_OMIT` | PLATFORM | npm 默认 | 可省略 |
| `NPM_CONFIG_PRODUCTION` | PLATFORM | npm 默认 | 可省略 |
| `PATH` | PLATFORM | 平台设置 | 可省略 |
| `POSTGRES_DB` | PLATFORM | CI service 配置 test | 可省略 |
| `POSTGRES_PASSWORD` | PLATFORM | CI 合成值 | 可省略 |
| `POSTGRES_USER` | PLATFORM | CI service 配置 postgres | 可省略 |
| `PYTHONDONTWRITEBYTECODE` | PLATFORM | 跨仓子进程注入 1 | 可省略 |
| `PYTHONPATH` | PLATFORM | Lab checkout 的 src | 可省略 |
| `PYTHONUNBUFFERED` | PLATFORM | systemd 示例设置 1 | 可省略 |
| `RUNNER_TEMP` | PLATFORM | runner 分配 | 可省略 |
| `npm_config_include` | PLATFORM | npm 默认 | 可省略 |
| `npm_config_omit` | PLATFORM | npm 默认 | 可省略 |
| `npm_config_production` | PLATFORM | npm 默认 | 可省略 |

逐项的消费文件、覆盖顺序、空值及非法值处理、重启要求、Secret 边界、测试与验证限制均见[机器注册表](../config/configuration-inventory.json)。
