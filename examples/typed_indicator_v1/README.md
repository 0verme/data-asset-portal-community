# 指标候选公共契约 `typed-indicator/1`

这是生产者与消费者共同实现的协议，不是已上线能力。此目录为唯一规范；消费者固定 DAP 完整提交和文件摘要，不另行维护 Schema。形状以 [Schema](schema.json) 为准，跨消息不变量以本文为准。新增实体、变更身份、投影、摘要、分段或失败语义必须协商新版本，不在旧枚举中扩展。数据全部合成。[交换样例](exchange.json) 的 proof、时间和发布摘要不能用于服务；[反例](cases.json) 包含结构错误和结构正确但上下文不合法的消息。

## 投影与授权

- 首期仅 `indicator`。键为 `(catalogId,entityType,entityId)`；`entityId` 是 DAP 已登记、稳定且不复用的 metricId（字符串），不是内部自增号、名称或业务编码。指标没有结构父级，`parentRef` 必须为 null。分类路径、公式操作数及来源表都不是父级。旧 field 的父级仍按 v1 处理。关联端点不在首期投影中，不从文本生成边。
- 使用预先登记的目录/范围/策略与当前授权，限可证明稳定绑定、有效且可完整导出的子目录；不得运行时缩小授权范围来伪造 complete。`name/code/definition/formula/businessScope` 只允许明确登记并获准的文字；null 表示该属性确无获准登记值，不可用来遮盖无法确认的授权或身份。不可安全投影的整条不导出，范围内缺口令 coverage 为 partial 或 unknown，不暴露隐藏项及计数。没有稳定 ID 的记录不能临时造 ID。禁 SQL、人员、原始数据、内网位置和任意 metadata 扩展。
- DAP 签发 binding，`scopeId` 是投影等价类的不透明标识，不是角色或 token；`policyRevision` 覆盖策略及可见性，`dataRevision` 覆盖获准内容。`workloadId/purpose` 只用于构建。所有范围、身份与版本由服务端派生；用户请求不能自选 scope。当前主体对**完整投影**的等价性无法证明时，不发远端查询，不依赖排序后过滤。DAP 发布答案前重新按当前权限、实体身份、sourceVersion 及来源选择器回查，验证限定语、登记关系或公式原文；候选分数和文本不是权威证据。两道检查之间或最后一次观察之后不承诺永久授权。撤权、删除、失效或内容漂移封禁旧代和缓存，重新获准前连名称、分数和计数也不返回。

## 快照与发布

DAP 专用监听沿用 [v1 的 mTLS 签发、proof、分页与在线确认](../../docs/catalog-snapshot.md)，不改 v1 JSON。要 typed 表示，三个操作都显式发送 `Accept: application/vnd.dap.typed-indicator-v1+json`；成功 Content-Type 必须相同。POST grants 仍为空体、201；page/manifest GET 仍是相同模板、游标和身份头、200。未协商返回 406 或旧服务返回旧表示时，客户端拒绝，不消费 v1 字节为 typed。使用 schema 中 `grant/page/manifest` 独立信封，页从 0 连续递增、最多 100 项；非末页非空，`nextCursor` 是不重复的不透明 continuation，末页为 null，仅空目录允许页 0 为空。绑定、观察时刻、期限全程不变；每页及最终确认时租约须有效，拒绝断页、重放、跨页重复身份或混批。收到末页后必须在线读取 manifest，核对全批重算的摘要和总数，发布前再在线确认；失败丢弃 staging。传输鉴权/租约/实例错误沿用 v1 HTTP 状态，不能重用旧 proof。构建租约到期不授予或延长查询授权。

**摘要算法。** `H(x)` = SHA-256(UTF-8 canonical JSON(x)) 的小写 hex。对象按键排序，无空白、无 ASCII 转义、无 Unicode 归一化；控制字符按 JSON 短转义或小写 `\u00xx`。拒绝重复键、非 Unicode 标量和非有限数。所哈希的输入无浮点数。`sourceVersion=H(entity 去掉 sourceVersion)`。按完整 ref 的三个 ASCII 分量字节升序排列实体后，`dataRevision=H([catalogId,scopeId,policyRevision,projectionVersion,coverageByType,有序 sourceVersion 数组])`。manifest 的 entityCount 必须是已导出唯一实体数；`complete` 要求范围已证完整且非空，`empty` 是已证完整且为零；`partial/unknown/unsupported` 不准发布或提供 typed 查询，不公布未授权项数量。

**物化模板 `indicator-chunk/1`。** 一实体恰一 main。main 文本为上述 canonical JSON 对象，必含 code/name，仅对非 null 且长度 ≤256 Unicode 标量的 definition/formula/businessScope 加入对应键。不改写原文。更长的 definition/businessScope 各自按原序每 256 标量一段；长 formula 单独一整段，不拆式。角色内 ordinal 从 0 起，main 为 0。`chunkId=H([templateVersion,ref,chunkType,ordinal])`，`contentHash=H([chunkId,sourceVersion,文本])`。来源定位符是 `(ref,sourceVersion,chunkType,ordinal)`，main 指向获准主投影而非某条业务关系。无主块、版本不一、重复/缺段/摘要不符整实体拒收。改段全实体重建；文本相同、身份不同不能合并。

**发布与请求绑定。** 只做隔离全量重建。`publication` 是经受信发布流程交给 DAP 的索引收据，不新增 discovery 或管理 HTTP 路由。`modelRevision` 是使用的模型文件清单摘要，`artifactDigest` 是封存索引文件清单摘要：两者分别为 `H([[相对 POSIX 路径,原始文件 SHA-256],…])`，按路径 UTF-8 字节序；排除收据本身，不含绝对路径或时间。`indexGeneration=H(publication 去掉 indexGeneration)`；核对当前授权、全部绑定、coverage、实体/块/向量计数（每块一个向量），重开隔离索引，通过固定代次冒烟与预期旧代比较后原子切换。模型、索引完整性或当前投影不可证明时不服务；回滚也须重验当前授权和内容，不覆盖唯一可用代次。例中模型/文件摘要是合成占位值，不是模型运行证据。

## 查询与错误

仅 `POST /api/v2/search`，JSON request/response，必须认证服务身份，固定单一部署绑定与 `If-Index-Generation: <64 hex>`，缺头/非法 400；不接受 query/body 传入用户权限、scope 或自选目录。DAP 仅用已验证的 publication 解析 generation，并于每次请求前匹配当前目录、投影、策略、数据与主体。服务在排序前核对代次及投影分区，返回前再次核对代次；全流程只用同一 reader。未知版本/类型不推断为 field。仅 token 等服务认证不等于用户授权。

检索实现沿用既有 Exact/BM25/Vector/Hybrid；同一查询融合后以每实体最高匹配块分数为实体分，按分降序、完整 ref 升序破平。再取实体 Top-K，rank 从 1 连续、实体不重复；每实体保留分数最高的至多 3 个不同匹配块（平分按 chunkId 升序），channels 是该候选贡献通道的去重集合。命中从块只定位父实体。`truncated=true` 表示仍有合格候选或受检索预算截断，不能根据返回条数猜目录穷尽；即使 complete + 200 空也不是目录不存在。空目录只能返回空集且不截断。请求 topK 1–20，返回数不得超过请求值。

| HTTP | typed search 结果或 error.code |
|---|---|
| 200 | result；coverage 只描述授权投影，不是单次查询的召回率 |
| 400 / 401 / 403 | invalid_request / unauthorized / forbidden，不泄漏实体存在性 |
| 406 / 422 | unsupported_version / unsupported_type |
| 409 | generation_conflict 或 stale（内容/策略过时） |
| 503 | missing、unverified、incomplete 或 unavailable；不返回部分命中 |
| 429 / 504 | busy / timeout；客户端传输超时也归 timeout |

错误体无 results、计数或内部诊断。认证/授权优先于泄漏分区或代次信息。畸形/未知响应一律不可用，不降级为健康空。External 不静默借 Local；Hybrid 只能显式报告分支故障，不改变默认模式。

| 客户端 / 请求 | v1-only 服务或旧代次 | typed 服务和经确认的新代次 |
|---|---|---|
| v1 table/field | 原 `1.0/catalog-business-v1` 和 `POST /api/v1/search`，原身份及父表语义 | 仍走隔离的 v1 代次，原协议原排序；不用指标代次模拟 v1 |
| typed indicator | 不支持（路由不存在、406 或错误表示均拒绝），不以 v1 同名实体替代 | 仅版本、授权与 generation 全匹配才 200 |
| 未知版本/类型、混代 | 拒绝 | 拒绝，不做隐式转换 |

**Guard 边界。** 现有允许面不变。消费者实施 typed 服务时，唯一新增的允许项是精确 `(POST, /api/v2/search)`；只在路由实施 PR 同时加入该项及允许/拒绝用例。不放行 `/api/v2/*`、管理、索引发布、答案或其他 method；本包不修改 Guard。DAP v1 表示和现有 RAG 四条允许路由不因本文改变。

## 核验与实施

在独立验证环境安装 `jsonschema[format]==4.25.1`，在本目录运行 `python verify.py`。此命令只核对公开字节、结构与跨消息示例，不运行检索。冻结的[验收口径与预算提案](benchmark-policy.md)不是成绩。DAP 负责当前绑定、投影、分页/确认及发布前权威回查；消费者负责校验、物化、隔离索引、代次与候选排序。两方从同一包生成各自的契约测试；任何不兼容变更先回到公共契约，不靠两边私自修补。