# 单轮 AI 数据资产问答 MVP（Issue #513）

本文保留 #513 及后续问答演进的设计、验收和历史改动。现行 HTTP 和事件语义见 [API 契约](api-contract.md#单轮-ai-问答)，启停、密钥、检索模式与升级见[配置指南](configuration.md#optional-single-turn-ai-asset-qa)，用户行为见[模块清单](modules.md#12-门户首页与统一搜索)。

## 当前状态（`origin/main` 基线 `f7a8450`）

本节标题保留最初的版本锚点。历史审计和验证以下方各节所记提交为准。当前公网 Demo 使用 Remote，静态问答 Mock 是独立运行面。[Demo 运行边界](community-demo.md#三个-demo-运行面) · [零售问答复跑](ai-ask-retail-eval.md)

## External 普通问答的指标检索（#771、#776 P4）

此路径仅供已独立审批的后端应用装配。向 `create_fastapi_app` 传入 `ask_typed_indicator_search_factory`，在每次适用的请求内创建一个 [TypedIndicatorSearch](../backend/app/services/typed_indicator_search.py)。隔离 Worker 需要可由 spawn 加载的顶层工厂。应用负责在执行进程读取当前审批和认证并管理客户端生命周期。不要向子进程传递连接或明文凭据。撤下参数并重启即可回到原路径。研发入口的 [单独工厂](ai-indicator-development.md) 不会开启普通问答。两者均不引入浏览器参数或持久化开关。

- 首页 `POST /api/ai/ask/stream` 在 External 模式下只为明确点名指标且已登录的登记主体启用。需当前 SQLite 目录、稳定身份账本、独立审核的投影、发布回执、代次、认证和权限全部有效。匿名、失效身份、同角色其他账户、未提供工厂或未匹配登记主体仍走原有问答。Local、Hybrid、COUNT、JSON 和旧进度接口保持原路径。
- 触发条件沿用服务端对明确指标问题的判定。例如“销售额怎么算？口径是什么，从哪张表出？”可直接用原问题中的目标名发起一次类型化检索。未指定指标的推荐、报表追溯及表内字段定位不走此分支。召回后，DAP 在整个获准投影内核实唯一名称或编码、稳定身份、内容摘要和登记事实。未命中、仅相关或同名歧义返回证据不足。索引覆盖不完整、不支持、撤权或服务故障时不切换到 Local。搜索阶段按实际派发记录请求次数。
- 可引用经批准的登记定义、公式、口径和已登记的单一来源表。表名和关系只在 DAP 侧核验。仅有来源关系不能证明结果字段或参与计算的字段。
- 明确问到计算字段时，若完整登记公式是对单个列名的直接聚合（`SUM`、`AVG`、`MIN`、`MAX`、`COUNT`），DAP 还会核对公式单独批准的唯一依赖与唯一来源字段。两者的表、字段身份必须一致，列名须与公式中的标识符逐字相同。例如，`SUM(amount)` 只有通过这些检查才可引用该表的 `amount`。复合公式、多个来源、仅有表级审批或缺少依赖时，计算字段保持未核实。此规则不执行 SQL，也不将输入当成结果字段。
- 缺失角色保持部分回答。模型只选证据键。指标、表或字段各自需要独立引用，缺选在一次修复后仍然拒绝。DAP 在送模、修复重试和发布前复核授权及登记版本。Top-K 截断时检索标为 `degraded`，仅在完整获准投影内已核实唯一目标与全部必选事实时允许 `answered`。不能据此推断全目录的存在性或唯一性。
- 这项接线不为匿名用户复用工作负载，也不自动开启公网功能。若需要向访客提供指标，需另行批准与匿名目录等价的独立投影、用户绑定和实时撤权方案。

本地回归使用合成 SQLite、实际 mTLS 导出、HTTP 测试替身和确定性模型选择，运行 `python -m unittest backend.tests.test_ai_ask_typed_indicator backend.tests.test_typed_indicator_search`。真实向量检索、真实模型和生产准入分别验收。

## Phase 0：基线审计与契约

审计基线：GitHub `main` / `origin/main` `3993e2bfc7a81c5770629401b802e0800c740af5`（2026-11-03 UTC）。相关事实：

| 范围 | 审计基线已实现 | #513 增量 |
|---|---|---|
| 普通搜索 | `GET /api/search` 保持确定性搜索、分类、部分失败 `partial/failedGroups` 和稳定资产导航；最近 #512 合并了搜索模块事务故障隔离。 | 保留原接口和 Enter 默认行为，不将关键词搜索自动交给模型。 |
| 搜索 UI / RAG | #503 的中文 PR #505 已合并（`e70eaa38141f72aedf2212a2380a647a3093b8c4`）：单搜索框、普通资产搜索、默认关闭的 `GET /api/search/recommendations` 和可选 RAG 分组。#508 已合并（`450ddeeb13cbdef05babb061169611c4cc83a97e`）：DAP HTTP Search Service v1 客户端/契约与匿名目录投影。 | 在原页面旁增加显式“问 AI”入口、无精确匹配引导和同页单轮回答区域；RAG 建议与 AI 问答继续分离。 |
| 权威身份与可信边界 | `RagSearchService` 调用后端 RAG HTTP v1，并根据每个请求的 catalog profile，从当前 DAP 资产目录回查 table `assetId`、field `fieldId` 及字段父表；只从 DAP 元数据构造浏览器响应，不信任远端返回的名称/分数。 | 复用现有 RAG HTTP Client 与目录校验。LLM 只能选择本次允许的候选键；候选卡片由 DAP 结构化数据生成。 |
| Provider / 配置 | 存在受保护的管理员 RAG 搜索配置及后端 `RAG_SEARCH_SERVICE_TOKEN`，不存在通用 LLM Provider、DeepSeek/OpenAI Client 或问答 API。 | 新增服务端可选 OpenAI-compatible provider 与 `AI_ASK_*` 环境配置，不向浏览器返回 URL、模型名或密钥。 |
| 详情导航 / 布局 | 搜索结果通过已有 `module=dwm` 与 stable `assetId` 进入 DAP 资产详情；结果区域上限 1200px，现有 860px / 600px 响应式规则。 | 字段来源卡使用父表 `assetId` 和字段 `fieldId` 定位字段行，表来源卡按 `assetId` 打开表详情；压缩搜索后的 Hero，增加字段/证据卡布局。 |
| 外部 RAG / 内网版本 | DAP #508 提供 HTTP v1 客户端契约；当时未执行目标环境的外部服务联调。 | 以 GitHub main 为唯一代码基线；未访问内网机器/服务，不把内网临时改动、DeepSeek Flash 部署或未合并 dap-rag-lab 工作假定为正式能力。 |

### 重叠与验收边界

- #513 与 #503 已合并的搜索 UI/RAG 推荐工作相邻，但不重建 `/api/search`、索引、Embedding 或 BGE；在保持单轮 `/api/ai/ask` 兼容的前提下，增加传输真实阶段状态和完整最终结果（不流式传 Token）的 `/api/ai/ask/progress` SSE 入口。
- #465 现有合并内容提供稳定目录/只读快照基础；#444 仍是架构 Roadmap；#414 管理显式降级；#511/#512 已修复搜索事务错误扩散。本 PR 不关闭这些关联 Issue，也不扩大到它们的范围。
- 外网自动化使用合成目录候选、Mock RAG HTTP 和 Mock LLM；不需要真实 DeepSeek、GaussDB、LanceDB 或业务数据。浏览器 E2E 只证明浏览器交互与 Mock API 契约，不代替内网链路或视觉人工验收。

## 架构

```text
DAP Search Portal
  ├─ Enter / “搜索” ── GET /api/search（原有确定性搜索）
  ├─ 可选 RAG 推荐 ─── GET /api/search/recommendations（原有 HTTP RAG adapter）
  └─ 显式“问 AI” ─── POST /api/ai/ask/stream（当前 UI 使用：SSE 真实阶段 + 完整最终结果）
                           ├─ POST /api/ai/ask/progress（兼容：SSE progress + result）
                           ├─ POST /api/ai/ask（兼容：单次 JSON）
                           │
                           ├─ 当前请求的 public-catalog profile
                           ├─ Local 目录检索，按配置接入外部 HTTP Search v1
                           ├─ DAP 当前目录 authority check / stable-ID 检查
                           ├─ 最小证据上下文（不可信文本按数据处理）
                           ├─ OpenAI-compatible LLM Provider（后端配置、有限并发/超时）
                           └─ 严格 JSON 与引用 ID 校验 → 仅返回 DAP 候选/引用
```

DAP 不加载 embedding、BGE、向量库或 dap-rag-lab 包，不执行工具调用、SQL 或业务数值查询。每个请求独立，无会话/历史/持久化；三个 SSE / JSON 入口都不流式传输 LLM token。

## 回答质量修复（起始基线 `b245fd38e52756e802857b1a4bb19fe31598c65b`；冲突整合后包含最新 main `3dc668b42c7dcb7a4d4b46a6089ae11cfd7fdbef`）

Phase 0 复核 PR #514 合入后的实现，确认根因是回答策略和证据契约过度保守，而不是 RAG 没有返回候选：旧 System Prompt 明确禁止模型复述候选表名/字段名；API 仅有 `answered` 与 `insufficient_evidence` 两种证据结果；服务把空 citations 一律变成拒答，没有二次核验证据遗漏；前端把所有已校验 RAG 候选都标为相关候选，既不能筛除无关字段，也无法表达部分回答。问答请求最多 topK 10，列表问题没有不完整标记。

后续实现调整为：

- System Prompt 定义企业数据资产助手，保留不可信元数据、Prompt Injection、禁止 SQL/越权/秘密泄露规则；模型只能返回 `questionType` 与按请求内候选键选择的结构化 `claims`，不得产生自由文本答案。
- DAP 服务逐一校验 claim 的 `candidateKey`、问题范围及必需角色，将键映射到权威资产身份，只保留 `direct` / `related`；`context_only` 不进入回答。表名、字段名、中文名与描述全部由 DAP 使用当前校验后的目录元数据组成，避免“一个有效 citation 为整段自由文本背书”。候选卡与 citations 一一对应。
- 有候选但模型未选择时，执行最多一次更严格的结构化证据复核。复核后仍无相关 claim 才返回 `insufficient_evidence`；Provider/JSON/身份校验错误返回明确 `generation_unavailable`，不显示未筛选候选为回答。
- 新增 `partial_answer`：列表问题使用既有 RAG HTTP Search v1 topK 上限扩到最多 20（仍受管理员 topK 上限约束；只对列表问题且请求 topK 为 10 时启用），非列表请求保持原 topK。RAG 不提供完整清单保证，因此列表回答始终明确为本次有界检索的部分结果；降级检索和仅有间接线索也不冒充完整直接回答。
- 用简短字段标签提问时，若已核实的多个父表都有对应字段且没有明确目标，先提示补充父表或完整字段名。追问采用哪种具体属性时，直接证据自身须提及该属性。只有父表说明或检索提示时不返回未经支持的引用。此检查限于当前可见的已核实候选，不保证覆盖目录中的所有同名项。
- 列表答案按表归组、对稳定 ID 去重，并把直接证据与相关线索分开；UI 仅显示答案引用的已校验表/字段、标明相关性并复用现有 DAP 详情导航。完整目录枚举若需要超出 RAG v1 有界搜索的改造，不在本 PR 范围内。

真实目录、RAG HTTP、DeepSeek 的准确性仍须在授权隔离环境验证；Mock 只证明结构化选取、身份校验、回退和 UI 契约，不代表真实模型效果。

### External 子查询和必选证据

纯 External 模式在同一轮内按计划顺序逐个发出子查询。Hybrid 的两个分支可同时执行，各自按计划顺序处理，后续外部子查询不能抢在原始问题之前出站。Local 可在外部请求返回前继续处理下一项。所有子查询共用原有的轮次时限，排队不重置时限。超时或取消后丢弃尚未开始的任务。独立问题仍可能收到上游繁忙或限流响应。不会为此重试或自动切换到 Local。检索次数上限、授权与证据范围保持不变。

普通问答须引用多项证据时，选择与修复示例按当前必选键展示多条直接引用。系统示例只包含服务端生成的编号。遗漏、重复、越界和失权证据仍由服务端拒绝。同名字段的父表只能证明目录位置，不能据此推断指标公式、口径或计算输入。

## API 契约

<a name="get-apiaistatus"></a>
<a name="post-apiaiask"></a>
<a name="post-apiaiaskprogress兼容的状态传输"></a>
<a name="post-apiaiaskstream当前-ui-使用的执行流"></a>

当前请求、响应模型、兼容传输及事件语义见 [API 契约](api-contract.md#单轮-ai-问答)。[治理前的示例与记录](https://github.com/0verme/data-asset-portal-community/blob/dd3dc4d8f9f7e364e2d6ffbed99bfb275e2ab49d/docs/ai-ask-mvp.md#api-契约)可用于历史对照。

## 前端 Tab 与实际状态

问答失败后，输入框仍是原问题时，可点「重试」再次提交原问。修改或清空输入后，失败提示中的「重试」会隐藏，以免旧问题覆盖草稿。提交修改后的问题请点「问 AI」。这一行为也适用于指标研发。

搜索页结果区（`frontend/src/components/SearchPortalPage.tsx`）使用两个 `role="tab"` 项：

| Tab | 状态文案 | 触发方式 |
|---|---|---|
| 搜索结果 | 搜索中 / 搜索失败 / 已搜索 / 未搜索 | Enter 或「搜索」；只调用 `GET /api/search` |
| AI 问答 | 问答中（指标研发显示为「研发中」） / 执行失败 / 进度中断 / 已取消 / 已完成 / 未提问；AI 未启用时显示「暂不可用」 | 显式点击「问 AI」或零结果时的「问 AI 找资产」；调用 `/api/ai/status` 与 `/api/ai/ask/stream` |

首页定期确认 AI 能力，回到页面时重新检查。状态请求超时、失败或响应无效时，门户停用 AI 功能并提供「重新检查 AI 状态」入口。重试只读取状态，不会重发问题。明确停用或无权使用时隐藏相关操作，普通目录搜索仍按原授权工作。

Tab 支持 `ArrowLeft` / `ArrowRight` / `Home` / `End` 键盘导航；两个面板通过 `aria-controls` / `aria-labelledby` 关联。传统搜索永不自动切到 AI Tab，模型异常也不清空搜索结果。

面板在完整流通过 `answer → done` 校验后提交结果。服务端取消可只返回 `done(cancelled)`。中断、终态冲突或缺少 `done` 的流不发布答案，也不写入历史。历史回放沿用同一校验。

普通问答引用指标的登记事实时，保留名称、定义、公式和统计口径中的乘号、反引号和括号等符号。例如，`单价*数量*折扣率` 中的两个乘号都会显示。如果用户同时询问公式，而目录只在口径中写了算式，回答仍会提示“尚未核实：登记公式”。

按资产分组的摘要也会保留已核实引用中的这些符号。例如，`[普通账户](含补录)` 会完整显示。摘要将多行说明整理成一行。引用中若有 `A  01` 和 `A 01` 这样的编码，摘要和展开的引用详情都会保留同行中的连续空格。

普通问答的完整回答和部分回答都须有正文，检索状态为可用或降级。引用中的表和字段 ID 须为浏览器能精确表示的正安全整数，最大为 `9007199254740991`。指标、报表和 API 的字符串编码按原文处理。校验失败时，页面提示进度中断，不展示回答和引用，也不会自动重新提问。将指针停在提示上可查看原始解析错误。

登录用户在首页查看或执行普通问答时，页面聚焦、重新显示和每 15 秒的能力检查会同时核对当前登录身份、角色与权限。身份失效或权限集合变化时，页面取消旧请求并清除当前问答及该条浏览器历史中的回答。身份和权限一致时，查看引用后返回可恢复原回答，不会重新提问。索引重新发布或外部检索审批变化不等同于登录权限变化，新请求仍须重新核验检索授权。

在首页退出登录或状态检查明确拒绝当前登录用户访问（HTTP 401、403）时，页面取消尚未完成的普通问答，清除当前历史记录里的回答，并移除问答写入地址栏的问题。重新登录不会自动恢复这条回答。切换到搜索标签不会提交问题。主动按回车发起的关键词搜索仍按普通搜索链接处理。取消退出或退出请求因网络故障失败时，当前回答保持不变。

当前页暂时无法检查 AI 状态时，已完成的回答仍保存在本条历史中。如果会话在别处结束，刷新或后退打开的 `?q=` 链接仍可用于普通搜索。公开目录关闭时，重新打开页面若无法确认登录身份，页面只显示登录提示，清除该条历史中的旧回答。登录前不会执行搜索。

| 问答结果 | 执行状态 | 阶段摘要 |
|---|---|---|
| 完整回答、部分回答 | 已完成 | 依据真实步骤展示 |
| 证据不足，`generationStatus=not_run` | 已完成 | 生成回答已跳过 |
| 证据不足，`generationStatus=completed` | 已完成 | 生成阶段已执行，未得到足以回答的证据 |
| 权威目录计数 | 已完成 | 核实明细完成，检索和生成已跳过 |
| 检索、核验或生成失败 | 执行失败 | 已发生的错误保留，未进入的阶段已跳过 |
| 用户或服务端取消 | 已取消 | 未闭合的活动步骤已取消 |
| 传输中断或事件契约错误 | 进度中断 | 未闭合的活动步骤未完成 |

阶段摘要和步骤的展示状态是客户端派生值。检索摘要只在合并结果提供候选数量时显示数量，缺少数量时保留阶段名和状态。实际通道和请求次数以过程详情为准。过程详情保留实际步骤与原始诊断，完成步数仅统计收到完成事件的步骤。兼容 JSON 结果只能根据终态字段证明结果，不提供逐步执行记录。

展开“查看命中资产”可按类型区分数据表、字段、报表、指标和 API。未识别的类型统称“资产”。核实明细通常列出读取的表数和核实的字段数。如果两项均为零，但 DAP 权威核实完成时明确返回了正数，摘要会显示核实的资产数量。例如，单独核实一份报表时显示“已核实 1 项资产”。检索命中、核实明细和回答引用各有自己的统计范围，数量可能不同。

指标检索完成但只返回部分候选时，检索详情会提示范围受限。是否足以回答问题仍取决于 DAP 核实的登记证据。检索失败或目录权限校验失败时，步骤中保留失败原因。

普通问答失败时，结果区按本次终态说明原因。检索命中后仍可能无法核实 DAP 权威资产明细，此时跳过生成。模型返回的结构化回答无效或选取的证据未通过引用校验时，结果区和对应步骤使用相同说明，不展示未经核实的答案或引用。可展开执行过程查看失败发生在哪一步，再决定是否重新提问。

检索过程中已开始的目录核验（`catalog-*`）若因本轮超时或服务异常未返回结果，服务端在该轮任务退出后对原步骤发送一次 `step_error`。已完成或已报错的核验不会重复结束，未开始的核验不会补造步骤。用户主动取消仍按取消终态处理。

普通问答和清单中识别出的资产编码须能在本次可见的目录名称、展示名或字段所属表中核实。指定了父表时，同名字段须属于该表。仅在索引、检索提示或资产说明中出现编码，不能据此确认资产。编码无法核实，或同时点名的展示名有歧义时，跳过生成并提示证据不足。这不代表全目录不存在该资产。可以核对编码、补充所属表后重新提问。

列举多张表的字段时，相邻表名可共用一个字段清单请求。另行点名的表仍可独立引用。核实明细后，清单判定会忽略已核实编码的长度，避免将长表名下的有界结果标为完整回答。原始问题、检索范围和候选上限保持不变。清单只展示本次已核实并被选中的部分资产。字段和另行点名的父表共用 20 条引用上限。普通问答的必选目标超限时，系统提示拆分问题并跳过生成。

涉及来源表时，可复用同一授权投影内随字段明细一起核实的父表。业务口径使用已核实的指标登记及其绑定关系。仅能确认表或字段位置时，回答保留缺口，并按部分证据处理。Local 可在现有计划预算内按明确的指标名称进行目录检索。External 的表字段传输协议维持原范围。

普通问答解释或比较资产时，如果单项详情或正文因长度限制缩短了直接引用的目录说明，或正文省略了整条直接证据，JSON、进度流与执行流均返回 `partial_answer`。即使通过 `表名.字段名` 指定了字段，询问其含义时也遵循这一规则。只查字段位置时，附带说明缩短不影响定位结果。已核实的候选和引用仍可查看。仅说明或摘要缩短时，`resultsTruncated` 保持 `false`。

部分回答会说明引用能支持的范围。检索结果受限时，页面优先提示可能遗漏资产。结果未截断时，只要有直接引用，页面就提示其余内容仍待确认。只有全部引用都是间接线索时，才提示“仅找到相关线索”。例如，已核实登记公式和来源表时，仍可能缺少参与计算的字段。

## LLM Provider 配置

| 配置 | 默认 | 来源 |
|---|---|---|
| DB `enabled` | `false` | 系统管理 → AI 管理 |

来源优先级、设置范围、部署 Secret 和检索模式见[配置指南](configuration.md#optional-single-turn-ai-asset-qa)。

## 搜索与 AI 共存交互

- 首次进入保留 Hero 和原搜索；Enter 与「搜索」继续执行普通确定性搜索。
- 「问 AI」是显式动作，独立请求 `/api/ai/ask/stream`（当前 UI）；兼容的 `/api/ai/ask/progress` 与 JSON `/api/ai/ask` 仍供既有客户端使用。常规搜索、热词、范围变化不会自动调用 LLM。
- 普通搜索成功但没有命中时，页面显示「没有找到精确匹配的资产」。指定分类时仍显示分类名和零计数。「清空搜索」保留分类，将焦点移回输入框。其他目录资产仅供浏览，目录核验不能证明它们匹配原问题。
- 启用 AI 后，可以在零结果区点击「问 AI 找资产」沿用原问题。分类只限制普通搜索，普通问答可以在当前权限内跨分类检索。修改输入后，原问题的提问按钮会隐藏，恢复原文后重新显示。要提交新问题，请点击输入框旁的「问 AI」。
- 部分搜索失败或接口失败时，页面提示故障，不显示零结果提问入口。
- 搜索结果和 AI 答案可在原页面共存；资产搜索、RAG 推荐、AI 候选按 stable ID 区分/去重。模型异常不清空普通搜索结果。
- 从「已核实引用来源」打开详情时，资产列表不会用原问题筛选。使用浏览器返回首页，可以继续查看已保存的问答。从普通搜索结果或「查看全部」进入数据仓库时，列表仍按搜索关键词筛选。
- 点击字段引用会打开所属表的「字段信息」，自动滚动并高亮对应行。复制详情地址或刷新可再次定位。字段失效、与父表不匹配或当前不可见时，页面会提示无法定位。
- 同一回答里有同类型、同名的引用时，字段会显示 `表名.字段名`，其他资产显示表名或资产编码。名称和编码仍相同时，引用会附上稳定 ID。读屏用户可通过资产类型和这些标识区分同名的「引用详情」按钮。
- AI 执行面板在请求期间默认展开并呈现后端实际阶段、状态、命中表/字段数和耗时；结束后折叠，可重新展开。失败/超时/取消均明确呈现；取消后可重新提交，旧响应不能覆盖新请求。模型生成期间不逐 token 输出，最终回答一次性返回。
- 检索失败、生成失败、无证据、部分回答与 RAG 降级分别呈现；AI 关闭或状态接口失败时隐藏 AI 按钮。
- 模型使用本次请求的候选键表达选择和相关性；回答文字、候选卡、表/字段名、中文名、描述和来源由 DAP 使用当前校验后的元数据生成，候选与 citations 一一对应。

## Mock 测试与合成样例

后端测试通过 `httpx.MockTransport` 替代 RAG HTTP 和 OpenAI-compatible LLM，验证授权头/JSON 请求、异常/超时/并发上限、慢速分块响应的绝对 deadline 与超时后并发 slot 释放、prompt 注入文本隔离、选择型 JSON Contract、稳定 ID/父表校验、空选择有界复核、直接/间接相关性及无证据降级。Mock Secret 只存在测试进程内，不能在日志/响应泄露。

样例使用合成元数据覆盖字段定位、字段解释、多个余额相关字段、主题域、未登记字段和相近但不同的命名；没有将贷款/银行词汇写成 DAP 全局硬编码规则。浏览器 E2E 模拟 `/api/ai/status` 和 `/api/ai/ask/stream` SSE，不直连真实模型。

## 内网 DeepSeek 联调（待外部环境执行）

1. 在隔离测试部署中同步本 PR 的 DAP 后端/前端代码；确认 `dap-rag-lab` 的 HTTP Search Service v1 已实现、可用、且与 DAP #508 客户端契约匹配（按目标服务的实际版本核验）。
2. 使用测试元数据和明确批准的目录访问 profile 配置现有 RAG Search；服务端注入 RAG Token，验证 `/api/search/recommendations` 本身能返回 DAP 回查后的真实 synthetic test assetId/fieldId。
3. 在 DAP 后端 Secret 中配置 LLM API Key，在 AI 管理保存 HTTPS Base URL、模型名、超时和 token 上限，按部署资源配置并发。串测准备阶段保持 `AI_LLM_FORCE_DISABLED=true`。
4. 在隔离部署准备就绪后，解除应急停用并更新测试进程。用测试账户启用后台模型开关及 RAG，然后验证 `GET /api/ai/status` 返回 `{enabled:true}`；通过 UI 显式提问，检查浏览器只访问 DAP `/api/ai/*`，不会请求 Provider URL，响应卡片 ID 与 DAP 详情接口一致。
5. 依次对正常候选、空检索、错误/失效 ID、含 prompt-injection 的合成描述、RAG 超时、LLM 超时/错误注入验证拒答与显式降级；确认 GET `/api/search` 在上述故障下仍可用。
6. 保存脱敏日志、精确 SHA、RAG/LLM 版本和实际检查结果；任何没有实际运行的项记 `NOT RUN`。本 PR 的外网 Mock CI 不替代这些证据。

原验证未使用现场凭据。该次真实 RAG HTTP、DeepSeek、GaussDB/LanceDB、内网浏览器和生产检查记为 `NOT RUN`。

## 部署、功能关闭与回滚（Issue #513 初版配置边界）

本节对应 #513 的初版部署记录。现行启停、安全回滚与配置保留规则见[模型应急停用](configuration.md#effective-model-settings-and-emergency-stop)和[旧配置迁移](configuration.md#upgrade-from-legacy-ai-environment-settings)。

## 本地验证结果（历史记录 · Issue #513 当次 PR）

> 以下数字与结论对应当时那次 PR 的本地运行，不是当前 `main` 的 CI 结果，也不代表外部服务已联调。当前状态的权威来源是 GitHub Actions 与 `main` 上的实际代码/测试。

| 检查 | 结果 |
|---|---|
| 后端全量 `python3 -m unittest discover -s backend/tests` | **PASS**：1176 tests，29 skipped（Python 3.11.2 + task-local dependencies；260.606s）。AI Ask files 36/36、LLM Provider 10/10、RAG service 13/13、RBAC route enforcement 5/5 focused tests 均通过。 |
| 前端 `npm test` | **PASS**：405 个 source tests + 2 个 API-mode tests；完整 typecheck、ESLint、Lineage build/package verify、`VITE_API_MODE=remote npm run build:frontend` 均 PASS。 |
| Browser E2E | **PASS**：`e2e/ai-ask.spec.ts` Chromium/WebKit **12/12**（合成 DAP API + SSE fixture），覆盖普通搜索隔离、部分清单、零证据、禁用、超时、重试、取消/旧响应隔离及 1440/1280/860/600px 布局检查。 |
| Community boundary / hygiene | **PASS**：Public Data Guard 扫描 374 files，BLOCKER=0、SUSPICIOUS=0；`compileall` 与 staged/working-tree `git diff --check` PASS。 |
| npm audit | **PASS**：`npm audit --audit-level=high` exit 0，0 vulnerabilities；未修改依赖或 lockfile。 |
| Migration / database | **NOT APPLICABLE**：本 PR 无 Schema/Migration/Seed/数据库依赖改动；真实数据库验证保持 **NOT RUN**。 |
| 未筛选全部 Playwright specs | **NOT RUN**：本地只运行本 Issue 的 AI Q&A E2E；其他浏览器 specs 未运行。 |

本地 Mock / synthetic 测试结果不代替 GitHub CI；PR 创建后须以远端 exact-HEAD workflow 结果为准。

## 未完成与未验证项

在 #513 当次验证中，真实 GaussDB、生产部署、目标环境的模型与 RAG 联调、业务元数据及模型性能均未执行。后续其他验收按各自的环境和提交记录，见[证据索引](evidence/README.md)。

## Issue #521：权威资产目录统计

单轮问答现在可在 RAG/LLM 之外识别受控的表数意图，使用同一资产列表过滤与精确 COUNT，并通过 `metadataCount` 证据契约返回结果；SSE 进度附带 `intent=metadata_count` 与普通问答区分，不复用 RAG 候选计数步骤。审计口径、歧义/失败状态、筛选链接和与 #520 的前端集成边界见 [`ai-metadata-count.md`](ai-metadata-count.md)。统计结果不属于 RAG citation，不标记模型生成成功。

普通问答识别到单独询问字段总数时，检索和目录核验可能已经执行。单个字段和父表说明均不能证明总数，证据不足时返回 `insufficient_evidence`，跳过生成（`generationStatus=not_run`），不返回统计值或引用。询问已登记的同名字段及其含义时仍按资产证据核验。

## Issue #549：全站每日 AI 问答次数额度

该阶段引入共享计数表和额度参数。当前额度、计数口径与失败返回维护在 [API 契约](api-contract.md#全站每日-ai-问答次数额度issue-549-后续语义修正)。旧计数升级见[配置指南](configuration.md#upgrade-from-legacy-ai-environment-settings)。
