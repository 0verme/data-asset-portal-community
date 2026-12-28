# 零售问答评测

维护者可以用同一份金标比较不同构建、检索模式和模型。入口位于仓库根目录，使用 Python 3.11+ 和现有后端依赖。CI 的 backend unittest 自动发现评测回归，所有网络传输都在测试内隔离。真实验收由隔离门户的维护者显式运行。

## 本地复现

```sh
python -m pip install -r backend/requirements.txt
python -m scripts.retail_eval audit
python -m scripts.retail_eval mock
python -m scripts.retail_eval faults
python -m unittest backend.tests.test_retail_eval
```

- `audit` 将金标和当前 `community_seed_plan()` 对账，独立复算五类数量及过滤统计。
- `mock` 初始化临时 SQLite，加载后端零售种子，通过 FastAPI、Local 检索和问答 SSE 运行。规划夹具复用原问题，生成夹具选首个候选。默认跑表数和报表数的四个问法，其他用例用 `--case` 指定。Mock 没有浏览器入口。
- `faults` 直接运行仓库的错引、错父表/字段失效、匿名目录权限、超时终态、取消后再次请求、断连回收及跨端 SSE 契约测试。每项独立记录 PASS、FAIL 或 NOT RUN。
- 每个子命令在 `--out` 下的同名子目录写入 `report.json` 和 `report.md`。默认输出到已忽略的 `tmp/retail-eval`。长期保存时给每批次不同的输出目录。退出码 0 表示所选检查通过，1 表示预检或样本失败，2 表示命令参数无效。

历史示例来自 retail-v1 种子上的一次五问 Mock。字段问题的候选命中了目标字段，首选夹具最终只引用父表，报告保留了失败原因。这条命令预期退出 1。[示例 Markdown](../examples/retail_eval/mock/report.md) · [示例 JSON](../examples/retail_eval/mock/report.json)

```sh
python -m scripts.retail_eval mock --variant technical --budget 5 \
  --case sales-table --case gross-field --case order-api --case table-count --case report-count
```

## 隔离 Remote

在同一 origin 下提供门户详情页和 `/api`。维护者通过隔离环境的受控渠道注入短期会话值 `DAP_EVAL_SESSION`，该身份需要目录读取和 `system:param:read` 来核验配置。目录预检、问答与引用回查共用此身份。准备冻结构建的完整 SHA 和可公开的模型标识，可从部署记录取得。工具只使用显式目标和专用会话，不登录、不写配置、不调用索引管理接口。远端需要 HTTPS，本机回环测试支持 HTTP。

```sh
# RETAIL_ORIGIN / RELEASE_SHA / MODEL_ID 由隔离环境维护者指定
python -m scripts.retail_eval preflight --target "$RETAIL_ORIGIN" \
  --expect-sha "$RELEASE_SHA" --mode local

python -m scripts.retail_eval live --allow-real --target "$RETAIL_ORIGIN" \
  --expect-sha "$RELEASE_SHA" --model "$MODEL_ID" --mode local \
  --case gmv-caliber --case gross-field --repeat 2 --budget 8 --concurrency 1 \
  --timeout 60 --top-k 10 --out tmp/retail-acceptance
```

真实入口在每批问答前重新预检。它读取 `/api/version`、问答可用性、实际检索配置、资产集合及金标详情。它逐项核对全部表/字段身份、父表、名称、分层、主题域与描述，指标/报表/API 的身份和名称，以及关键指标口径、结果字段、报表周期及关联、API 方法和路径。字段错绑、同数量替换、详情或构建漂移都会阻断问答。报告只包含本地金标、有限状态码、合成目录 ID、观测计数与摘要。新出现的字符串 ID 取哈希；会话、目标地址、原始异常、完整回答与 SSE 自由文本不落盘。

`--case` 可重复指定，`--variant technical|natural|all` 选择问法。省略两者时，live 执行全部 14 例、28 问。预算单位是发往 DAP 的问答 POST 次数，包含统计和失败请求。整批超预算时发送零问，工具不重试。单问内部的规划、生成或修复可能触发多次 Provider 请求，供应商费用上限需在隔离实例另设。并发默认 1，上限 8。超时是每问 SSE 的墙钟上限，详情核验另用同一时限，失败后保留已接收的完整事件。报告的 P50/P95 只计问答往返。

`--mode external` 核验实例已配置的问答检索模式。`--index-generation` 记录操作者从外部索引发布记录核实的代次；当前 Remote 公共协议没有提供自动代次证明。模型标识同样由操作者声明。检索服务内部的 hybrid 排序策略仍受支持。DAP 的历史 Hybrid 记录仅用于对照。未支持所选模式的实例会在预检失败。

## 复核跨资产登记

运行 `python -m unittest backend.tests.test_retail_registered_trace`，在临时 SQLite 种子库中单独核对 `daily-gmv-lineage`。固定同一组候选，按当前目录投影复核报表的有效指标关联、指标的有效来源和同一父表下的结果字段。来源列表为空时还要检查兼容的单来源稳定 ID。名称、公式输入和外部排名均不能代替这些登记。测试覆盖两种问法、缺少可见节点、同名异码、仅登记表和撤销绑定。

此检查只验证 DAP 已有登记。External 必须另外核对各项审批及引用范围。报表用途不能证明所用指标，获准的指标公式输入不能证明结果字段。真实联合验收仍需执行下述完整金标，并分别记录候选缺失、登记缺失及授权缺口。

## 金标与签收

| 用例 | 核对内容 |
|---|---|
| sales-table、gross-field | 全渠道销售汇总日表 22、其优惠前总额字段 180 和父表。仅给出父表不能满足字段问题 |
| gmv-caliber | ORD00001 汇总有效订单的优惠前金额，排除已取消订单，并区分实付额 |
| daily-report、order-api | RPT_RETAIL_DAILY 的自然日及 T-1 口径，ORDER_QUERY 的方法和资源路径 |
| daily-gmv-lineage | 日报 → 销售额指标 → 来源表 → 结果字段，四个最终引用均需命中 |
| table-count、report-count | 40 张数据表与 8 个报表资产 |
| layer-count、domain-count、domain-layer-count | DWS 13 张、交易主题域 8 张、两者交集 2 张 |
| unknown-scope、ambiguous-scope、no-evidence | 未知域、相互冲突的统计对象、健康检索无证据。核对拒答状态和澄清要点 |

[当前零售金标 retail-v4](../scripts/retail_eval/retail-v4.json) 锁定了 300 个字段、16 个指标和 10 个 API。新增八张参考表只更新目录数量及摘要，不改既有问答证据和口径。若种子发生有意变更，核对目录身份、口径、数量与相关问题后增加数据集版本并记录新摘要。历史报告保留原金标和内容 SHA-256。

| 指标 | 计算与复核方式 |
|---|---|
| Recall@K | 每个带已核对目录身份的非空排名 hits 的 search 完成事件分别计算所需身份在前 K 名内的命中数，跨检索以所需身份数加权。JSON 保留 rank、类型、资产/字段 ID。分母为各检索所需身份数之和，同时记录检索样本量。去重截断后的最终召回不在此指标内 |
| 最终引用准确率 | 类型、ID、父表与金标匹配且通过详情回查的最终引用数 / 实际引用数。支持性父表不能替代必需字段。缺失必需引用另行判整问失败 |
| 必答要点覆盖率 | 最终回答中命中的要点组数 / 有回答样本的要点组数。每组允许多个同义表达；错误口径短语单列失败。语义规则与命中词保留在数据集/JSON，签收时逐问复核 |
| 精确统计准确性 | 核对结构化 metric、value、filters、complete、来源、列表路由与可见回答数字，再与已预检目录的同范围数值对账 |
| SSE 终态完整性 | 每次实际请求检查单一 request_id、唯一 answer → done、stepCount 及原因一致。服务端取消可只有 done/cancelled；执行结果仍记失败。缺帧、重复、越序或客户端超时均可在报告定位 |
| 延迟与超时 | P50/P95 使用最近秩，包括失败及超时样本，单位毫秒。超时率分母为已发起问答数。没有观测值的指标在 JSON 中为 null、n=0，在 Markdown 中显示 NOT RUN |

详情记录包括门户路由 HTTP 可达性和同一身份的目录详情实读校验。SPA 返回 HTML 只能证明入口可达。实际签收还需从结果页逐一点击五类引用，对照记录的路径、资产身份、字段高亮和父表；#684 合并并更新隔离实例后执行字段落点验收。CI 复用现有 Remote Playwright 引用跳转用例。

真实验收逐条核对 28 个问法及重复样本，检查错误引用、越权、错父表、统计偏差、有效检索无证据与取消后的请求独立性。任一样本失败即整批失败。局部选例的 PASS 仅适用于该批样本。Local 和 External 各自归档 JSON、Markdown 和浏览器落点记录。当前仓库示例的真实模型验收状态为 **NOT RUN**。


## #704 答案选证与语义重放

`python -m scripts.retail_eval.answer_replay --out /tmp/answers.json` 逐题经过真实 Local、权威详情和 SSE，规划与选证使用离线替身。可通过 `--catalog` 传入对应版本的只读 SQLite 副本。历史 30 表和 32 表目录需分别指定 `--gold-version retail-v2` 和 `--gold-version retail-v3`；默认使用当前 `retail-v4`。`scripts.retail_eval.local_recall` 的离线候选回放接受同样的版本参数。输出保留冻结评分的失败原因，同时记录原始命中、去重批次、权威身份、选证、最终引用、口径与登记边。当前回放使用 `beforeDedup`、`batch`、`batchHits`；旧报告的 `preRrf`、`rrf`、`rrfHits` 表示当时的排名融合过程。模型提示中的候选正文只来自当前授权投影。

在 Local 字面检索候选上，默认 R2 规划记录仍按原始金标计分。`python -m scripts.retail_eval.local_recall --out /tmp/local.json` 的 25 项中，23 项通过。`sales-table-2` 和 `gross-field-2` 没有召回目标。答案回放中这两题均为证据不足且无引用。它们和另外两题的选证输入集合与旧实现有差异，原命令仍会报告差异并以非零状态退出。两项原有 GMV 评分差异也保留。

`backend.tests.recorded_local_handoff` 只在独立测试中提供历史查询词和模块范围，再用实际目录核验候选、选证和引用。这个对照回答的是给定原输入能否保持证据义务，不计入新 Local 的召回率。新路径另有不提供历史关键词的端到端离线断言。两组离线检查都不代表真实模型联调。

保留检索原序后，固定历史输入的 `order-api-2` 有一项差异。旧范围召回三个 API，首项变成营销活动接口，单凭“订单”不能确认是哪一个。该对照从符合原金标变为拒答、无引用。当前路径以“零售订单”查询，仍只引用 `ORDER_QUERY`。

R4 另保留两道原始问题及三种传输的回放。销售表问题在当前 Local 下拒答，GMV 仅引用原指标并说明缺少适用性。在固定旧查询范围的对照中，多条件核验使表 22 成为唯一可选表，旧临时键 `e3` 失效。重复该键须失败，单独的修正回放选取本次候选 `e1` 后才核对原表与正文。

常规报告的 `businessQuestionCoverage@K` 以全部业务正例为分母，每题合并各次搜索的前 K 个权威命中，全部必需身份命中计一次。历史 `recall@K` 继续按含有效 hits 的搜索统计。原始 SQL 命中、去重、权威回查的逐层数据来自离线执行器插桩，浏览器落点需要实际点击核对。

[冻结评分、独立语义评分和浏览器实测](evidence/704-answer-selection/README.md)

### #713 真实模型 JSON Mode 冒烟

R3 基线 `d9df730` 直录的 5 次规划返回 200，9 次选证均返回 400。#706 的 `4ae4ff6f` 在候选键提示里给出了带枚举占位符的对象，首次选证和修正都缺少 `json` 字样。Provider 原样发送提示，同时指定 `response_format=json_object`。R3 前八个业务问法保留了失败 SSE，其供应商状态仅能从重建推断。

Provider 现在在最终 system 消息中明确要求一个 json 对象，并按阶段追加可直接解析的示例。规划包含 queryType、keyConcepts、queries 和可空的 supplementalQuery。选证与修正共用 questionType、claims[].candidateKey 和 relevance 的样例。max_tokens 取部署配置，thinking 仅在配置要求时关闭。业务解析、候选身份映射和授权回查沿用原路径。[DeepSeek JSON Output 规范](https://api-docs.deepseek.com/zh-cn/guides/json_mode/)

用 `python -m unittest backend.tests.test_ai_json_mode backend.tests.test_ai_ask_hybrid backend.tests.test_answer_evidence backend.tests.test_local_query_plan` 运行离线门禁。HTTP 替身检查实际序列化消息与样例，非法候选键触发一次修正。供应商的请求契约错误、一般 400、认证、限流、超时、空白内容和长度截断分别记录。按 request_id 关联 stage、http、provider_attempt 和 category，再核对解析错误或最终失败阶段。provider_attempt 从每问的第一次实际派发开始计数。供应商 400 当次结束；空内容、截断或不合法选证最多修正一次。

2026-12-01 在回环候选后端 `2bae181`、R3 Remote 前端构建和 R3 SQLite 独立副本上，用 Chrome 主动提交以下五问。Local 对接真实 deepseek-flash，沿用 R3 配置。每次供应商 HTTP 均为 200，五问均得到 answered、answer → done(completed)，浏览器显示回答并逐卡点击核对详情身份。

| 问法 | DAP request_id | 实际供应商阶段 | 已点击引用 |
|---|---|---|---|
| 精确表 | 782fc217e85949299a22ca846ebef8d6 | selection | 表 22 |
| 精确字段 | d30584fbbc04403c9beb3b4cc02ad7f5 | selection | 字段 22/180 |
| GMV 技术口径 | 87dc95edbd7e456b964c380bb3f287c6 | planning → selection | ORD00001、字段 22/180 与 22/179 |
| 同表双字段 | ba69fc5a34724f4a99493a186abb754b | planning → selection | 字段 22/180 与 22/179 |
| 日报跨资产追溯 | 68ae04765a9f49e9a5fb1f2ff7856f3f | planning → selection | RPT_RETAIL_DAILY、ORD00001、表 22、字段 22/180 |

5 次 DAP POST、8 次供应商请求、额度 17 → 22、11 次引用落点匹配。真实修正触发 0 次。GMV 技术变体引用实付对照字段 22/179，仍与冻结引用集合存在差异。原两处自然问法部分回答、同名重问稳定性及导入后问答留待 R4。离线冻结回放维持 25/28，其中精确统计 10/10、负例 6/6；原九问的必需权威身份覆盖 15/15。

R4 需固定候选提交、零售种子与原金标，使用新数据库副本和独立调用预算。先跑 Local 的完整问答、引用点击、同名重问与导入后问答，再按 #683 的 Local 门禁和索引证明安排 External 真实对照。
