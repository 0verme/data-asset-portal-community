# 业务资产候选交换草案 `typed-business/1`

**专项评审稿，默认关闭。** 分区类型为报表、API、词根和手工码值表。新增类型需要分别审查字段、父级、权限、删除和引用。既有表字段 v1 和[指标协议](../typed_indicator_v1/README.md)的消息、凭据和索引保持原样。当前草案不提供生产准入。

[Schema](schema.json) 规定闭合消息结构，[报表样例](report.json) 和[不含用途的最小样例](report-minimal.json)、[带系统归属的 API 样例](api.json)、[词根](root.json)、[无释义词根](root-minimal.json)和[码值表头](code_table.json)仅含合成数据，时间已过期。用途未获准时只能有 main 块，不能以 null 值构造第二个块。模型与制品摘要是占位值。使用 Python 3.11 以上和 `jsonschema[format]` 在本目录运行 `python verify.py` 校验样例和故障用例。跨仓消费方固定完整提交及 [SHA256SUMS](SHA256SUMS) 的 SHA-256，核验原始字节，拒绝额外规范来源。

## 身份与内容

- 每个分区只服务一个目录、一个已登记的工作负载、一个授权范围和一个类型。稳定键为 `(catalogId, entityType, entityId)`，ID 是 DAP 账本登记且不可复用的 UUIDv4。改名保留身份。删除、主键重用和无法证明连续性的恢复都不能复用旧身份。业务编码和数据库主键不能代替该键。初始候选只接入已登记身份的文件型 SQLite，其他数据源显式不支持。
- `report` 是独立实体，`parentRef` 为 null。获准属性仅限编码、名称和可选的用途说明，逐条逐值审批。说明未获准时明确为 null。仅活动、未删除且在有效期内的报表可交付。查询者须为获准工作负载本人，同时具备当前 `metadata:read` 和 `report:read`。匿名、角色相同的其他主体和浏览权限均不构成授权。
- `api` 是独立实体，获准字段为接口编码、业务名称和可选业务描述。只接受启用、未删除且归属有效的 API。账号须具备当前 `metadata:read`、`api_asset:read` 和 `asset:read`。单独审批归属身份，`parentRef` 仅含同目录 `system` 的稳定 UUID 引用。DAP 同时核验当前主数据系统、关联和双方的批准身份。拒绝缺失、停用、删除或被重用的系统及仅有旧下游系统标识的登记。换父级必须重新审批。父级纳入来源版本和命中证明，不构造系统块或提供系统检索。接口地址、路径、请求参数、返回结构和样例均不交付。
- `root` 仅表示已审批且未删除的词根，`parentRef` 为 null。须具备当前 `metadata:read`、`root:read` 与已批准的工作负载身份。编码为 1–64 个小写 ASCII 字母或数字的登记缩写，名称为中文含义。获批的简短业务释义才可进入 summary。英文全称、示例、分类、变更历史均不交付。分类名无法证明稳定归属。没有独立权威登记的业务术语只作为词根属性，不能推断字段关系或单独发放身份。重用缩写不能重用身份，引用不得依赖缩写路由。
- `code_table` 仅为已启用且逐值批准的手工码值表头。需要当前 `metadata:read` 与 `code_table:read`，业务编码为 2–64 位大写 ASCII 字母、数字或下划线，首位为字母。名称沿用 96 字符上限，超限不截断。无父级、无摘要，`parentRef` 与 `summary` 均为 null。每个表头只有一个 main 块。禁用、删除和撤回后停止交付。硬删重建不得继承原 UUID。排除预留参数、门户参数、历史共享组、与参数分类重码或有歧义的登记。禁止码值、明细、备注、人员及管理属性。表头不证明码值含义、字段映射或血缘。
- 禁止原始数据、SQL、过滤与特殊规则、凭据、地址、参数、人员、备注、示例和关联 JSON。报表和指标或表之间的关系由 DAP 单独核对登记与两端权限。任一已批目标、依赖或属性无法验证时整批拒绝，不能删掉失败项后宣称完整。
- 内容不折叠、不改写，拒绝空白、前后空格、控制字符、非法 Unicode、重复键、非有限数和浮点形式的整数。摘要 `H` 沿用指标的 UTF-8 规范 JSON 与小写 SHA-256。每条 `sourceVersion = H(移除 sourceVersion 后的实体)`。按完整键升序且不重复。范围 `scopeId` 和获准策略及权限摘要 `policyRevision` 由 DAP 生成。`dataRevision = H([protocol, entityType, catalogId, scopeId, policyRevision, coverageByType, 依次排列的 sourceVersion 数组])`。

## 授权交付与发布

API 在独立分区使用 `POST /api/v2/knowledge/api` 和 `POST /api/v2/knowledge/api/confirm`。词根在独立分区使用 `POST /api/v2/knowledge/root` 和 `POST /api/v2/knowledge/root/confirm`。手工码值表在独立分区使用 `POST /api/v2/knowledge/code_table` 和 `POST /api/v2/knowledge/code_table/confirm`。下文的报表流程及限制逐项适用。旧报表客户端无须改变报文。回退先封禁所选新分区，再回收专用回执和凭据。

1. 独立 mTLS 监听沿用[证书绑定与实例检查](../../docs/catalog-snapshot.md)。构建端空体 `POST /api/v2/knowledge/report`，201 返回 `projection`、`X-DAP-Snapshot-Instance` 和禁止缓存头。一个已审批分区最多 100 条、1 MiB，单批完整交付，不分页、不截取前 100 条。完整非空标记 complete，已证为空标记 empty。只接收 JSON。拒绝重定向、实例漂移、过期和跨范围。
2. `grantId` 是单批随机标识。UTC 秒级签发，最长 300 秒，禁止续期。隔离重建、重开验证向量与来源、指定代次检索冒烟后，使用同一 mTLS 身份、原实例头及 `X-DAP-Grant: <grantId>` 空体 `POST /api/v2/knowledge/report/confirm`。原实例重新检查授权及投影，200 返回同一 binding、数量和覆盖的 `confirmation`。确认仅使用一次。失败、删除、撤权、漂移、过期或实例重启时丢弃待发代。错误响应不携带部分内容。
3. 每资产一个 main 块，文本是 code 与 name 组成的规范 JSON 对象。获准 summary 另成一块，原样保留。两种块的 ordinal 都为 0。`chunkId = H(["business-chunk/1", ref, chunkType, 0])`，`contentHash = H([chunkId, sourceVersion, 块文本])`。一块一个向量。按指标协议的文件清单算法生成模型和制品摘要，排除发布回执。`indexGeneration = H(移除 indexGeneration 后的 publication)`。所有数量、版本、来源与原批一致才可原子切换，当前代必须符合预期。仅向 DAP 管理端交付受信回执。
4. 读端只使用已发布且未过期的同一代。删除和撤权在控制面观测到或期限届满时停止服务。计划变更先停用分区再写入。观测前存在短暂滞后，DAP 每次仍须做授权与引用核验。失效不能通过重启、恢复原值、重放确认或回退旧索引解除。恢复需要重新审批、申请新批次并重建。普通元数据允许短暂滞后，用户可重新发起查询，不锁定问答期间的元数据。

## 检索、引用与升级

- 沿用 `POST /api/v2/search`，每类型使用独立的服务凭据，严格检查一次 `If-Index-Generation` 和返回的 `Index-Generation`。仅一个 entityTypes 元素。拒绝额外参数、未知协议和跨类型请求。检索层融合后按每实体最佳块分数降序，完整键升序破平，实体不重复，rank 从 1 连续。只传候选定位、版本、匹配块证明、分数和通道。结果数不超过 topK。预算截断须置 truncated。即使 200 空也不能断言目录没有该资产。
- HTTP 错误码沿用[指标查询错误表](../typed_indicator_v1/README.md#查询与错误)，业务消息的 protocol 必须为 `typed-business/1`。旧端点的 404、406 或不认识的表示均不得当作健康零命中。客户端须在出站前确认当前主体对完整分区的授权，选证前和发布前核对真实身份、版本、块、属性和权限。模型不能增加候选或生成引用键。引用跳转也需按稳定身份重新验证，历史编码不可用于替换失效身份。
- 升级先核对协议及样例，再准备获准的独立分区、身份账本、mTLS 交付和专属凭据。验证旧客户端与新服务、新客户端与旧服务的拒绝路径。离线重建、在线确认和实查通过后才由管理员按类型激活。故障时停用新分区和授权，撤下回执，保留身份及停用账本，回到兼容服务。旧表字段和指标路径独立保留。禁止跨类型替代、静默改用 Local 或拉长 TTL。
