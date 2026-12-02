# 指标资产匹配与研发建议

PR2 为内部验收提供单轮的指标拆解、目录检索和复用建议。调用方使用 PR1 的 `IndicatorDevelopmentRequest` 和 `IndicatorDevelopmentResult`。首页展示和用户放行由 PR3 验收。

## 结果如何解读

每个公式分支有自己的目标匹配、表达式、操作数结果和零分母策略。已有目标登记的分支优先。表达式只支持有界的变量、数字、括号和四则运算。操作数的规划名称可由 AI 推断；同时保留用户原问摘录及其字符偏移。

| 资产状态 | 含义 |
| --- | --- |
| REGISTERED | 此角色至少有一项已回查的可见相关登记。即使还有候选未能核验，也保留成功回查的资产及覆盖状态。 |
| NOT_FOUND | 可见目录和该角色的核验均完整，未找到独立匹配。可建议评估新增。 |
| UNKNOWN | 目录或该角色的检索、截断、回查、身份或匹配证据不足。 |

每项候选包含两个对象。`registration` 保存 DAP 指标引用、真实登记口径、公式、含义、聚合、启停状态、认证状态和回查时间。`advice` 保存 AI 建议类别、待比较的需求和经过核验的登记摘录。认证和启用属于登记事实。业务开发人员负责决定本次需求是否适用。

`formula_reference` 隶属具体操作数。每条引用含父指标登记、公式位置、完整片段，以及口径摘录和偏移。仅在同一登记可定位公式两侧、用户操作数和同侧文字时发布。无法解析的复杂公式可以保留在目标登记详情中。父公式引用单独展示，计数时只统计各操作数的独立候选。零分母策略区分不适用、用户明示、已有登记、冲突和待确认；登记策略带有父指标引用。

## 调用边界

1. 使用只见过原问的规划创建请求级 `DevelopmentReview`，传入当前 `RequestContext` 和应用的 `AuthorizationService`。
2. 检索方在当前主体及投影下形成各操作数和各目标分支的 `RoleLookup`，调用该实例的 `lookup` 绑定到本次请求。`candidate_ids` 是已筛选的相关独立候选，`formula_parent_ids` 是可作操作数来源的父指标。原始 Top-K 不能证明某项完整。目录穷尽、逐项评估完成、详情和范围稳定后才可提供双层 `complete`。默认覆盖为不完整。
3. 比较阶段仅提交 `Comparison` 中的建议与证据，不接收来自模型的覆盖、登记事实、自由文本结论或跳转地址。`publish` 只回读服务端范围内的编码，核对详情身份，应用公共字段投影，并再次核验当前权限。任一详情失败按角色降级。主体或投影变化时撤回本次所有目录证据。
4. 序列化 `IndicatorDevelopmentResult.model_dump(by_alias=True)`。前端可沿用指标引用的 `assetType`、`assetId` 与 `source`。各分支的完整操作数可独立渲染。跨分支统计独立资产时按引用身份去重。

## PR1 回归依据

运行 `python -m unittest backend.tests.test_indicator_development`。测试使用仓库 Demo seed 创建隔离 SQLite，复用 Final Gate 的 Demo 01、V03 及边界控制。fixture 保留历史输入、建议、原始失败信息和来源文件 SHA-256。正反注入覆盖后置否定、真实文字错配、撤权、身份错位、截断与部分成功。以上均属工程测试。PR2 的执行入口与复跑方式见下文。

## PR2 内部调用与 SSE

管理员在隔离部署中设置 `AI_INDICATOR_DEVELOPMENT_ENABLED=true`，并使用现有 Ask AI Provider 配置。开关默认关闭。内部请求沿用会话身份。服务端在准入前检查指标准入权限和当前数据库角色，在模型调度、结果核验和发送时复核。未授权的显式请求返回 HTTP 403。

```http
POST /api/ai/ask/stream
Content-Type: application/json

{"intent":"indicator_development","query":"日均存款余额增长率需要哪些底层指标？"}
```

只有显式携带内部意图才启用分流。先识别现有精确计数，再按拆解、基础指标、公式选择、研发或复用等表达识别研发意图。普通定位、已有指标查询、字段和口径解释沿用原执行器。普通首页请求无需传新字段。

成功请求按现有 SSE 协议发送 `step_start`、`step_complete` 或 `step_error`，随后发送一个 `answer` 与一个 `done`。阶段事件只含执行状态。PR3 可在内部请求的 `answer.data.response.development` 读取 `IndicatorDevelopmentResult`。外层 `DevelopmentAnswer.status` 为 `answered` 或 `partial_answer`，可含 `reasonCode`。规划或准入失败，以及内部入口转交给普通问答的结果，使用原有 `AiAskResponse`。`done.data.status` 仍为 `completed`、`failed` 或 `cancelled`。前端现有普通答案解析器继续执行 selection-only 校验。PR3 的专用消费者应按本次请求类型与响应结构选择解析器，处理 HTTP 拒绝、部分成功和断开连接。

## 两次模型调用之间的目录核验

1. `development_plan` 仅接收原问。模型给出原文目标、检索名称、操作数及原文位置、并列公式和待确认的范围、粒度、单位或业务规则。后端限制每题 8 个操作数、8 个公式、每个角色 3 个附加检索词。公式只用有界四则运算。模型提供的资产编码不能直接生成引用。
2. 服务读取当前可见的指标目录页，先查目标并回读详情，再按操作数检索。相同查询共享一次关键词分页读取。目录页最多 100 条，角色候选最多 8 条，先排精确名称和编码，再排关键词命中与相近名称。目录内还以登记含义和口径中的词排序，英文缩写保持完整，连续中文双字按目录中的出现频率加权。相近词只扩充待比较集合。Local 与 Remote 共用 DAP 的指标分页服务和投影，向量索引无需参与。
3. 第二次调用 `development_compare` 一次取得各角色可见候选范围、独立覆盖状态及去重的投影详情，包括登记含义、公式、SQL、聚合、认证、启停与来源元数据。文本字段限长。模型只返回逐角色建议、登记摘录和公式引用提议。原始模型正文不会作为答案。无可读候选时跳过比较。
4. 组装时复查目录稳定性，回读角色候选与父指标，检查身份、权限、口径、引用及零分母策略。详情在两次读取间改变或无法读取时撤下该项，保留其他已验证的候选。无法定位到同一侧的公式片段和口径摘录直接丢弃。

## 如何解释一次未命中

每个分支的 `target.search` 和每个操作数的 `match.search` 单独记录当前可见指标目录范围、目录覆盖、角色覆盖、候选截断、查询故障及详情回查情况。一个角色完整不能覆盖另一个角色的故障。已命中角色也可能携带不完整覆盖。

`NOT_FOUND` 只适用于此次可见范围和经检索的口径。目录未穷尽、候选截断、目录发生变化、无权读取、近似候选仍待判别、仅由模型推断的未命中术语等，均不能据此建议新增。无独立登记时仍可返回经绑定的父级计算依据。确认适用性时分别阅读登记事实、建议类别、证据摘录和用户要求。

## 额度、故障与复跑

一次研发请求沿用一个 Ask AI 准入租约、一个 Worker 和一个每日问题额度作用域。Provider 在首次实际派发时占用一次日额度，同题比较及格式修复共用该额度。每阶段最多一次格式修复，每次派发独立记录 Provider attempt、模型、HTTP 状态和阶段。计数路径模型调用为零。规划失败输出固定安全错误，比较失败可降级为已核验登记与待确认建议。请求取消、数据库阶段超时、总超时和资源释放由现有 Ask AI 生命周期处理。

```sh
python -m unittest backend.tests.test_indicator_development backend.tests.test_indicator_development_execution
python -m unittest discover -s backend/tests -p 'test_ai_*.py'
python -m unittest discover -s backend/tests
(cd frontend && node --experimental-strip-types --test src/api/aiAsk*.test.ts src/mock/aiAsk.test.ts src/components/aiAsk*.test.ts)
```

测试对隔离 Demo SQLite 使用实际 FastAPI、指标目录、RBAC 和每日额度，在 Provider HTTP 边界重放结构化响应。冻结 Demo 01、V03 与 Final Gate 对照保留原始记录。另有显式的截断、查询失败、详情拒读、撤权、超时、无效 JSON、伪造编码、分母错绑与合成银行口径用例。普通 Ask AI 的第 35 题报表目录计数另见 #728。

PR2 真实 `deepseek-flash` 冒烟的第一次规划请求返回 HTTP 402，供应商未提供 token 使用量，流以失败终态结束。新模型实测状态为 **BLOCKED**。PR3 放行前仍需重跑真实模型并完成首页应用浏览器端到端验收，包括中英文、主题及移动布局。
