# 授权元数据只读快照契约与受信交付

Refs #478 / #683 / #467 / #465 / #444。`contractVersion=1.0`，
`projectionVersion=catalog-business-v1`。

默认表示仍只包含 table/field。指标批量导出是独立、显式启用的 [`typed-indicator/1`](../examples/typed_indicator_v1/README.md) 表示；本监听不提供指标搜索或索引发布。

## 边界与默认状态

这是现有资产读取的 batch/snapshot representation，不是新 Metadata 存储、
Ingestion、增量 feed、RAG 服务或索引发布器。原有列表、详情、CRUD、
`/api/search`、RBAC、Public Data Guard 和游客政策保持原义。

Community 门户默认关闭快照服务。门户上的历史 GET 匿名返回 401，已登录返回
503/SNAPSHOT_DISABLED。搜索、目录、AI 和公开健康接口沿用原有装配。文件型 SQLite 和已登记的
PostgreSQL 主库可另行启动 DAP 的专用 mTLS 监听进程，所有租约、签发和读取均归属于该进程。
启动参数、证书准备和停止步骤见[部署说明](../DEPLOYMENT.md#可选的目录快照监听)。

## workload 身份与受信交付

1. 运维在服务端登记一个工作负载客户端叶证书、受信客户端 CA、稳定的 catalogId、
   workloadId 和投影方式。workloadId 对应本目录中的同名 DAP 账号。客户端验证 DAP
   服务端证书链和主机名。每次 TLS 握手验证客户端证书链，应用再核对该连接的叶证书
   SHA-256 指纹，逐请求检查证书到期时间。单靠同一 CA 下的另一张证书也会被拒绝。
2. 对专用 origin 发送空的 `POST /api/assets/snapshots/grants`。成功为 **201**、
   `Cache-Control: no-store` 和 JSON `{binding, expiresAt, proof}`。请求体、query、
   浏览器 Origin、Cookie 和签发请求中的 Authorization 均被拒绝。签发时无需发送
   workloadId。证书注册决定账号，服务端以当前数据库授权验证 `metadata:read`。
3. 部署侧 `--projection workload` 对同一账号检查 `asset:read` 并导出普通登录目录；
   `--projection public` 依当前匿名 profile 和 `PUBLIC_CATALOG_EXPORT_ENABLED` 决定能否导出。
   账号、角色、profile、允许的 ID、TTL 和页大小均无法由调用方选择。角色直接取自 RBAC 库。
4. 收到 201 后固定本次完整 binding，在同一 origin 以同一证书读取下述两个 GET。
   两者仍要求 `Authorization: Bearer <proof>` 和 `X-DAP-Workload: <binding.workloadId>`。
   证书独立认证 workload，proof 限制可读的具体租约。每次新的 POST 都创建独立短租约；
   响应丢失的租约随 TTL 失效。消费者只将 proof 保存在受保护的进程内存中，禁用重定向、
   HTTP 调试与请求/响应记录，原样保留游标，最后在线确认清单。
5. 单 worker、单副本。签发响应头 `X-DAP-Snapshot-Instance` 是本进程的随机实例标识，
   消费者可在每个 GET 原样回传；错实例或重启时返回 409/SNAPSHOT_INSTANCE_MISMATCH。
   忽略此可选头的现有读取客户端按原协议收到 410/SNAPSHOT_EXPIRED。
   两种情况都需要丢弃 staging，从签发重新开始。

**版本与样例。** 新增 POST 交付信封和可选实例头。既有 GET 的 URL、请求头、页与
manifest 的 JSON、`contractVersion=1.0`、`catalog-business-v1` 和哈希算法沿用 #467。
部署端的新传输条件是 mTLS。仅支持普通 HTTPS 或仅能装载 lease 的客户端还需配置
客户端证书和私钥。合成样例包含签发响应、两页及最终确认；测试在固定时刻重算全部
摘要，并与相同数据经真实 mTLS 读取的文档比较。样例中的 proof、snapshotId、cursor 和
时间已固定，不能用于真实请求。[机器可读 wire 样例](../examples/catalog_snapshot/wire-v1.json)

## 进程内服务与授权

受信装配复用 `CatalogSnapshotService`、`SnapshotLease` 和原有读取路由。
`create_fastapi_app(catalog_snapshot_service_instance=...)` 仍是显式注入 seam。
生产专用入口直接装配当前参数库的授权与资产服务，监听上只注册签发与两个 GET。

- 使用当前状态 `AuthorizationService`；拒绝仅相信 Identity 的兼容 repository。
  生产组合层必须使用现有 `DatabaseAuthorizationRepository` 或等价的权威当前状态实现。
- `issue(issuer=..., identity=..., workload_id=..., page_size=100, ttl_seconds=300)`
  不是面向浏览器或工作负载的公开请求模型。issuer 须当前持有既有 `metadata:read`。
- `identity` 是 DAP 独立解析的投影主体：有效登录主体使用 ordinary `internal`，
  `None` 使用当前匿名 profile，且继续要求 `PUBLIC_CATALOG_EXPORT_ENABLED=true`。
  `disabled` 拒绝匿名；无效/禁用身份不能降级成游客。
- 受信调用者从 DAP 已验证上下文取得身份，**不能从客户端 JSON、profile、角色字符串、
  allowedIds 或外部服务声明构造身份**。
- `SnapshotLease.proof` 是独立 CSPRNG 产生的 256-bit 短期 bearer secret，
  只交付给指定构建工作负载的安全 secret channel；不是 Cookie，也不使用 APP_SECRET_KEY。
  服务只保存 proof 的 SHA-256；对象 repr 不包含 proof。
- grant 绑定 catalog/scope/snapshot、工作负载、用途 `snapshot-read`、projection/policy/data
  版本与期限。它不能认证 DAP CRUD、管理、普通搜索或未来的用户查询。
  工作负载名称本身不是凭据；每次读取必须同时证明 possession of bearer secret。
- 构建身份、投影主体与未来查询用户身份不同。快照 grant **不是** 查询用户授权，
  不能用于证明用户可检索或展示旧索引内容。

受信组合层调用现有服务：

```python
lease = exporter.issue(
    issuer=current_verified_issuer,
    identity=current_projection_identity,  # None only for an authorized guest cohort
    workload_id="catalog-builder",
    page_size=100,
    ttl_seconds=300,
)
# Deliver lease.binding and lease.proof to ONLY this workload over a trusted channel.
# Do not log/print the proof, copy a browser cookie, or expose it via public config.
```

每次 capture 前后、每页前后、最终 manifest 确认都会重新读取 issuer 和投影主体的
用户/角色/权限及当前 policy。没有跨请求认证缓存；任一授权事实/策略/配置变化即
拒绝旧 grant，一经观察到失效即销毁该 lease，恢复角色或配置也不会复活它。
权威读取失败为 unavailable，不返回旧数据。最终当前授权检查是本次读取的线性化点；
不宣称获得了跨服务永久授权或更强的并发撤权 fence。

## 只读 HTTP 资源

```http
GET /api/assets/snapshots/{catalogId}/{scopeId}/{snapshotId}
GET /api/assets/snapshots/{catalogId}/{scopeId}/{snapshotId}/manifest
Authorization: Bearer <short-lived proof>
X-DAP-Workload: <bound workload>
```

专用入口直接终止 TLS，关闭代理头解析，从真实 TLS socket 取得对端证书。转发头不能证明身份。proof 仅放在 Authorization 头。
Cookie 不是该资源的认证 fallback；内部 grant 在匿名目录 disabled 时仍须验证其
原始有效登录投影授权，而不是借浏览器身份放行。

页请求仅接受 `cursor`、`pageSize`，重复参数或其它参数（如 profile/allowedIds）拒绝。
首请求省略 cursor；重试同一 cursor 幂等。pageSize 在签发时固定为 1–200，
翻页不得切换。cursor 为绑定完整快照上下文、位置、页大小与期限的 opaque MAC，
不携带名称/明文 offset，也不是增量游标。跨实例、scope、snapshot 或篡改都不能继续。

返回 JSON 的 `SnapshotPage` 形状：

```text
binding: {
  contractVersion, catalogId, scopeId, snapshotId, projectionVersion,
  policyRevision, dataRevision, workloadId, purpose
}
capturedAt, expiresAt
pageNumber: 0-based
pageSize: fixed
items: IndexDocument[]
nextCursor: opaque string | null
final: boolean
manifestHash, documentCount: present ONLY on final page
```

final 页必须 nextCursor=null、manifestHash=dataRevision，并有真实的 scoped
`documentCount`。空目录为第 0 页 `items=[]/final=true/documentCount=0`。
非 final 页须满页，不能用空页伪装部分失败。`/manifest` 返回 binding、capture/expiry、
manifestHash/count，并执行当前 grant/policy 确认；它不是未经授权的全库统计接口。
这些计数只在受保护构建资源中出现，不改变 ordinary catalog 的 `fieldCount` policy。

所有成功与受控失败均 `Cache-Control: no-store`，不提供 metadata 写操作。
安全错误只含有限 code 和通用 message，不回显 proof、身份、元数据、SQL 或异常原文：

| HTTP | code / 行为 |
|---|---|
| 401 | SNAPSHOT_AUTH_REQUIRED：proof 或原授权身份无效 |
| 403 | SNAPSHOT_FORBIDDEN：用途/工作负载/作用域/传输或当前权限不允许 |
| 409 | SNAPSHOT_POLICY_CHANGED / SNAPSHOT_CURSOR_INVALID / SNAPSHOT_INSTANCE_MISMATCH |
| 410 | SNAPSHOT_EXPIRED：过期、撤销、丢失进程状态或不存在；不能拼接新快照 |
| 413 | SNAPSHOT_LIMIT：不能安全完成，不提供被截断的清单 |
| 422 | SNAPSHOT_INPUT_INVALID / SNAPSHOT_CONTENT_REJECTED |
| 429 | SNAPSHOT_BUSY：签发并发或容量上限，不能返回半成品 |
| 503 | SNAPSHOT_DISABLED / SNAPSHOT_UNAVAILABLE / CAPTURE_UNSUPPORTED |
| 504 | CAPTURE_TIMEOUT |

## 授权投影与稳定身份

`EntityRef` 使用 `(catalogId, entityType, assetId, fieldId)`：正整数 assetId；
table 禁止 fieldId，field 必须带自己的 fieldId 和父 assetId。不从表/字段名、
大小写、位置或 mock ID 生成持久身份。跨部署 numeric ID 不可脱离 catalogId 使用。

仅导出白名单业务元数据，并经过现有 public field policy：name、displayName、
独立 description、domain、layer/真实层级名称、grain/cycle、字段 dataType/flags/
枚举说明。字段带授权后的父表名称/显示名/说明/分类上下文与 parentProjectionHash。
不选连接配置、人员账号、source key、管理员字段、审计主体或业务行数据；不制造 schema、
分类、字段类型、更新时间或 source provenance。sourceUpdatedAt 未知时不输出采集时间代替。

- description 的缺失 key = 未暴露/未知；null = 已知存储为空；空串/实际文字保持不同。
  hash 包含 key presence，不将 cn 假补到 description。底层已丢失的历史 input presence
  不会凭空重建；SQL NULL 表示当前持久化值为空，不宣称恢复原始采集请求的历史。
- 原字段读取 additive `description=field_desc`，旧 `cn` fallback 原义不变。
  现有 summary `fields=[]` 仍仅是摘要占位，不代表字段为空。
- `fieldSetState=catalog-complete` 只表示这次读取完整枚举了 **DAP 已持久化的活跃字段**；
  `sourceFieldSetState=unknown` 明示没有证据证明源物理 schema 完整。
  当前存储未保存 source fields collection 的完整 presence 历史，不能把空集解释成
  “真实源表无字段”。数据库读取失败/未知状态直接失败，绝不转为权威空集。
- 保留已有生命周期：case-only 修改保留 fieldId；真正 rename 为软删+新 fieldId；
  字段删除后同名再出现不复活旧 ID；同 source 表恢复保留 assetId、字段重新分配 ID；
  多 source 同名不合并。没有新增实体 enabled/disabled 或增量语义。

approved 业务文本内发现凭据/连接 URI、路径或类似敏感内容时，保守拒绝整次 capture。
不把脱敏后的半成品当完整快照。合成恶意文本有回归，但正则 **不是任意自由文本零泄漏证明**；
真实元数据导出仍需要数据范围/内容审查，不允许把行级样本塞入描述或枚举。

## 一致性、资源与数据库支持

SQLite 使用现有 Provider/CoreAccess/连接：显式 `BEGIN`，第一条 catalog SELECT
建立读 view，`query_only=ON`、read_uncommitted 必须关闭；表/分类及活跃字段在同一
连接/事务内读取。capture 后 rollback 释放 view，恢复连接局部设置、清理 progress handler；
不是普通 `database_transaction`、OFFSET 翻页、双扫描或 updated_at 比较的推断。
WAL 测试在两条 SELECT 之间真实 commit 增删改，结果仍为同一旧 view；回滚日志测试
证明 writer commit 等待读 view 释放，没有表/字段撕裂。代码不修改默认 journal/连接设置。

PostgreSQL 的 v1 表字段捕获要求 `catalog_snapshot_pin`。服务端验证当前连接为直连
单主配置、非恢复状态、UTF-8，核对后端 PID、数据库、schema、账号以及运维固定的实例
指纹。指纹包含系统标识、启动时间、地址和端口、库和 schema 的 OID，以及表字段、
分类与 RBAC 八张表的 OID 和物理文件编号。仅接受普通持久表，不支持继承子表、
分区或行级安全策略。身份读取失败、实例重启、关系重建、切库、连入备库或身份不符时
停止交付。代理与自动切换不在支持范围，须由部署侧保证网络路径可信且唯一。

每次读取在同一连接的 `REPEATABLE READ, READ ONLY` 事务中完成。先对所需表取得
`ACCESS SHARE` 锁，阻止读视图期间发生 TRUNCATE 或表重写，仍允许普通行更新。
UTF-8 文本使用 `octet_length` 预检字节数，PostgreSQL 文本类型本身拒绝嵌入 NUL。
`SET LOCAL statement_timeout` 取配置与事务剩余预算的较小值，结束时回滚释放连接。
完成后仍核对总耗时，超时丢弃结果。每轮权限核验使用独立的新读视图并核对同一指纹。
在专用隔离 PostgreSQL 配置下设置 `TEST_DATABASE_PROFILE` 和 `TEST_DATABASE_CONFIG_PATH`，
运行 `python -m unittest backend.tests.test_postgres_catalog_capture`。测试创建并回收独立 schema。

签发后，v1 按 `(assetId, table-before-field, fieldId)` 交付批次内的固定内容。
新增资产或修改说明、分类不影响原批次，下一批反映这些变更。每页和最终确认在返回前
用短只读事务分批检查原批全部表 ID、字段 ID 和父表归属，随后复核当前授权。
此步骤只读身份列，不重新生成投影，不跨请求占用数据库连接。

- 任一原身份已删除或字段已换父表时，监听进程撤销包含该身份的所有旧批次，包括已读完末页的批次。
  新的完整采集发现身份消失时同样撤销。此后恢复原记录也不能复用旧凭据。
  收到 `410/SNAPSHOT_EXPIRED` 时丢弃整批并重新申请。授权按签发账号和投影账号分别核对。
  账号失效会撤销其相关批次，显示名和不同的投影方式不会隔离这项检查。
  同一监听同时提供表字段和指标时，共享该工作负载的账号和权限变更观察。任一表示
  观察到撤权后，另一表示的旧凭据也失效。已交付的指标引用或依赖的表字段身份消失时，
  两种表示中依赖该身份的旧批次都停止交付。指标属性审批、普通命名变更和匿名导出策略
  仍各自独立。
- 无法核实身份时拒绝交付。同一实例两种表示的签发、分页、清单确认和当前投影检查共用单个采集名额，繁忙时返回 `429/SNAPSHOT_BUSY`。
  保持原有期限，重试不得跨批拼接。
- 安全边界是本次身份读取和授权检查。两次观察间完成的删除又恢复无法靠读取当前状态发现。
  已交付的数据不会从外部进程自动收回。部署方对在用索引另行停用或在线核验，变更前要求
  立即停止检索时应先停用相关索引。回退旧版前停用交付并清理在途批次，重新核实后才恢复服务。

默认上限：10000 documents、所有 retained documents 合计 32 MiB、4 个快照、
单次 issuance 并发 1、DB capture 10 秒、TTL 最多 300 秒、单字符串 16384 字符。
受信构造参数只能在代码允许的硬上限内设置。SQL 对行数和文本使用 limit+1 哨兵，
在同一 read view 内先作行数/原始字节预算检查和嵌入 NUL 检测，再传输 payload；避免 SQLite
`substr`/`length` 对 NUL 后缀的静默截断。投影时逐文档计费，
父上下文扩散也不能先生成超量清单再检查。预算查询不是一致性推断算法。
命中上限失败，不静默截断。SQLite progress handler/busy timeout 限制数据库工作，
有界投影完成后也检查总预算；不是已测的吞吐/P95 或硬实时调度保证。

| Provider | 本契约 capture | 证据 / 限制 |
|---|---|---|
| 文件型 SQLite | 支持 | 真实隔离 DB、WAL/rollback journal 并发、生命周期与安全回归 |
| SQLite :memory: | 不支持 | 共享连接/内存模式未证明本 capture 隔离边界 |
| PostgreSQL | v1 表字段，显式登记的直连主库 | PostgreSQL 16 隔离测试覆盖并发提交、预算、权限失效与相同内容换表，指标快照仍关闭 |
| MySQL | 不支持；实际 capture NOT RUN | 尚无独立一致性实现和验证 |
| GaussDB / DWS | 不支持；实际 capture NOT RUN | 同上，无目标环境，不连接内网或生产 |

进程内清单只是一份有界短期 export，不是第二套权威元数据存储。过期访问立即拒绝，
后续签发会清理过期清单；重启销毁全部状态。没有无人访问时的物理清理 SLA。
专用入口固定为一个 Uvicorn worker。每个部署只启动一个监听进程，读写请求直达同一实例。

## hash / 接收完整性

规范 JSON 为 UTF-8、sort_keys、无空白分隔、禁止 NaN；不 trim/casefold/Unicode
归一化文本。`projectionHash=SHA256({projectionVersion, document})`，document 去掉
projectionHash 本身，其余仅含授权后值（包括 null/缺失与父表上下文）。隐藏原值不能
进入公共 digest。分类/中文名/枚举/源描述等任何已投影变化都会改变相应 hash。

manifest 为按上述稳定顺序排列的 `{ref,projectionHash}` 列表，加 catalogId、scopeId、
projectionVersion、policyRevision 后作同一规范 SHA-256；即 dataRevision。
它是 authorized manifest revision，不是 DB row version 或 CDC cursor。

`SnapshotReceiver` 是可选的有界接收验证 helper，不存储索引、不提供 publish API：

1. 使用受信拿到的完整 binding；按 pageNumber 和请求 cursor 链顺序接收。
2. 验证每页 binding、capture/expiry/pageSize、不重复 cursor；拒绝中断、过期、
   漏页、重复页、乱序、非 canonical 结尾和预算超限。
3. 收齐后校验 ID 唯一/顺序、field-parent/父上下文、每文档 hash、总 count、manifest。
4. `finish(confirm=...)` 的 callback **必须实际调用带 proof 的 DAP `/manifest`**，
   不能返回缓存 manifest；比较当前确认与收到的完整清单，回调后再次检查 expiry。
   任一失败，该 receiver 永久失败，不暴露部分 documents。
5. 仅返回成功验证的 documents，由调用者自行原子发布 staging。失败时丢弃本次 staging，
   不触发 mark-and-sweep、不推导删除，不能把新旧快照的页拼起来。索引发布器不在本 PR。

## 可选的 typed 指标生产者

仅文件型 SQLite 的专用 mTLS 监听支持。下文的手工登记说明适用于原有独立部署。获准的[公开合成演示目录](../deploy/demo/README.md#合成演示初始化)由受管流程生成同结构的 `projection.json`，按发布包逐项核对，使用独立的指标导出证书。

需要已完成现有指标 UUID enrollment，并在同一
DB profile 中设置 `metric_identity_dir`；监听的 `--catalog-id` 必须与 enrollment 一致。
在已有监听参数上增加 `--typed-indicator-policy /path/to/reviewed.json`；typed 使用证书登记的
工作负载身份，页大小最多 100。既有 `--projection` 和 v1 的页大小不变。省略该参数时不启用
实例的 typed 表示；已有机器读凭据和普通目录权限都不会授予批量导出资格。普通门户不装配此服务，不依赖
RAG 进程、库或凭据。

`reviewed.json` 是本地运维审批文件，不是公共协议、HTTP 入参或开放 API 的 token policy。
文件及其父目录必须由监听的 OS 用户所有且不可被组或其他用户访问（通常为 `0600` / `0700`）。
使用原子替换更新；删除文件禁用该工作负载的 typed 导出。文件根对象必须包含：

- `catalogId`、`workloadId`：与专用监听登记值一致，证书绑定的 DAP 账号须当前有效且拥有
  `metadata:read` 及现有 `indicator:read`、`asset:read` 读取权限。
- `scopeKey`：为这个审批投影独立生成的 32 字节随机值（64 位小写十六进制），不得公开或跨范围复用。
  `revision` 是正整数，审批变更时递增；服务端也将完整审批和当前授权事实绑定到策略摘要，
  不是只比较运维填写的数字。
- `metrics`：范围的明确、**完整**清单（最多 10,000 个稳定 `metricId`）。复用现有 `MetricGrant` 的
  `attributes` / `sources` 结构。每项需审批 `code`、`name`，可逐值审批 `meaning`、`formula`、
  `caliber`，分别映射到 `definition`、`formula`、`businessScope`。审批值的 `digest` 是登记原文
  UTF-8 的 SHA-256；`dependencies` 必须列出原文所依赖的已审批表/字段。业务口径和公式按原文
  导出，不导出执行 SQL，不推断来源关系。未经审批的可选文本始终为 null。运维须同时审查文本
  不含内部位置、人员、真实数据、SQL 或未审批依赖；内容过滤不是自由文本的完备分类器。
- `tables`：复用现有 `TableGrant`，提供依赖和 `sources` 的完整表/字段 ID 与登记名称，用于在线
  可见端点核对。端点本身不出现在 typed 响应里。未登记指标不被扫描，不影响摘要、coverage 或计数。
  `tables` / `metrics` 可以是空数组；明确审批的空 `metrics` 和不可解析的非空清单不是同一状态。

### 授权与容量

专用 typed 注册文件上限为 8 MiB。整份清单最多 128 张表、512 个字段、256 条指标来源关系、
16,384 条属性依赖，每个属性最多 32 条依赖。各项上限同时生效，长文本、密集来源和依赖可能先达到
其他上限。任何超限均不得截断、拼接不同的授权或当作空投影。Open Catalog 的机器账号仍限 64 个指标。

- 单次采集默认 10 秒，一次只允许一个采集操作。一个快照最多 10,000 个实体，每页最多 100 条。
  默认最多同时保留 4 份，所有未过期快照保留的文档共用 32 MiB。读取最后一页或确认 manifest
  不会提前释放预算。超出总字节数时新请求返回 413，容量已满或采集忙时返回 429。
- 同一读视图中仅对审批属性完全相同的指标分批读取，每批不超过 128 个 UUID。每次授权、读页和
  确认都会重新打开私有文件并核验权限和内容，只有本次操作内完全相同的字节可复用解析结果。
  每一页仍重查当前主体、权限、所有已登记实体、来源、依赖、退役状态与摘要。
- 建议优先用每页 100 条进行隔离容量验证。租约上限为 300 秒，须计入最后的在线确认和接收方
  完整性检查。导出成功不授权建立可查询索引，也不证明慢构建期间授权连续。切勿延长 proof、
  跳过过期检查或将历史快照用作发布许可。回退代码前先停用较大的注册或恢复旧版可接受的审批文件。

隔离验证时，在相同审批范围内分别测量授权、每页完整复核、在线确认以及接收方完成校验后的租约余量。
按实际正文长度和关系密度记录每次采集耗时、保留字节与进程峰值内存，并区分独立监听进程与多个仍有效的
快照共存两种情形。单独测量查询前后的 DAP 复核与真实候选服务耗时。保留过期、超额、撤权和部分失败样本。

### 按序接收

三个操作都显式发送 `Accept: application/vnd.dap.typed-indicator-v1+json`，成功响应
`Content-Type` 原样一致。POST 仍为空体；GET 沿用上文路径、proof、游标和 workload/instance 头。
使用公共 Schema 的 `grant/page/manifest` 信封，不提交角色、scope、实体范围或策略等请求参数。
未启用或请求不支持的 typed 版本返回 406，不能将 v1 响应当 typed 使用。

typed 按完整 ref 排序；按顺序请求页 0 和每个返回的 cursor，末页以 `nextCursor=null` 标识。
漏页、重放或混租约游标会拒绝；页丢失则重新签发，从头 staging。只在服务端已处理末页后确认
manifest；这不证明客户端下载成功。消费者仍须按冻结规范验证完整 binding、页链、授权实体数和
重算摘要，收到末页后在线确认，并在发布前再次在线确认。仅 `complete` 和 `empty` 可发布：缺少
稳定绑定产生 `unknown`；端点失效、已退役或批准内容无法安全投影产生 `partial`。若这样的不完整
投影没有任何可安全交付实体，则签发失败（503 或 422），绝不发送合法空页。计数只含实际导出的实体。

每页及每次确认重新读取已登记范围和获准内容，在同一个已登记 SQLite 读视图内核对 RBAC；
拒绝配置路径或文件身份变化。策略或投影漂移返回 409/SNAPSHOT_POLICY_CHANGED；授权丢失、
租约过期和实例不匹配沿用 v1 状态。一经观察到策略或内容失效，同一失效策略或投影下尚存的
租约全部销毁，恢复原配置或内容不会复活旧 proof。这里确认的是本次观察，不授予或延长查询权限。仅使用旧版 typed 导出的实例可在停用对应流量后移除启用参数并重启监听。已经接入标准授权的实例须按[部署和回退流程](../DEPLOYMENT.md#启用受信指标候选)处理。普通门户及旧 table/field v1 不使用 typed 的租约、Schema 或摘要。

## 指标标准授权协议

[议题 #1093](https://github.com/0verme/data-asset-portal-community/issues/1093) 的 `indicator-admission/1` 是受信服务间的可选扩展。按[合成演示决策](adr/004-standard-demo-indicators.md)或保留的原独立评审流程完成[部署核验](../DEPLOYMENT.md#启用受信指标候选)。默认关闭。保留冻结的 `typed-indicator/1` 请求体、快照格式、计算规则及最长 300 秒导出租约，不改变表字段接口。以下四种凭据和记录各有用途。

| 项目 | 生效范围 |
| --- | --- |
| 管理员的业务授权 | 绑定已审目标、目录、构建身份、范围、业务账号和用途。可收窄、可撤销。[管理 API](api-contract.md#指标标准授权与引用)不接收发布回执。 |
| 导出租约及 proof | 仅构建工作负载可用，绑定快照、签发实例和当前授权版本。仅供本次读取、确认与提交。 |
| 发布回执 | 每次实际构建后提交。DAP 对照仍有效的快照和当前授权独立核验，接受后记录对应代次。 |
| 查询准入 | 每个请求绑定实际会话主体、用途、授权版本、已发布代次和原始请求体。逐阶段回查，不延长导出租约。 |

### 导出与发布

标准演示模式使用三张不同的叶证书。表字段导出、指标构建和查询回查权限互斥。指标构建使用 typed 媒体类型，发布和验证仍使用 JSON。监听器对当前登记和启动时的绑定做比对，失配时拒绝受影响的请求，切换绑定需受管重启。原独立评审流程保留原有认证边界。

演示范围内每项至少一个登记来源，合计沿用 256 条来源关系预算。授权验证最多读取 1 MiB 的完整投影，每次捕获最多 5 秒。另受[投影预算](#授权与容量)和每页 100 项限制。超限返回容量错误或拒绝准入，不发布不完整清单。原通用 typed 注册容量和计算规则不变。

1. 在专用 mTLS 监听上沿用 `POST /api/assets/snapshots/grants` 的 typed 媒体类型。标准授权下必须再发送唯一的 `X-DAP-Indicator-Protocol: indicator-admission/1`。签发成功的 201 响应回显协议。缺失、重复或版本不匹配时拒绝，客户端未收到准确回显不得继续取页。未配置扩展的客户端继续使用原有端点和媒体类型，不能凭旧授权进入已登记的标准分区。
2. 构建端在原租约内按本节之前的规则读取、确认并验证快照。标准演示范围要求非空、`complete` 和[固定模拟投影](configuration.md#受信指标检索)。核验模型、完整覆盖、实际分块和索引产物，重开验证后再次在线确认，按冻结格式产生真实 `publication`。不得以预测数量、模拟结果或旧清单替代。
3. 下表中的操作均为专用监听上的 POST。使用 `Content-Type: application/json`、`Accept: application/json` 及唯一的 `Content-Length`。请求体为 1 至 32768 字节的严格 JSON，不附查询串、Cookie、Origin 或分块传输。成功返回 200、JSON 和 `Cache-Control: no-store`。不跟随重定向，不在日志中记录凭据或完整请求体。

| 路径 | 身份与请求体 | 成功响应 |
| --- | --- | --- |
| `/api/assets/snapshots/indicator-publications` | 仅构建证书。沿用当前 `X-DAP-Workload`、`X-DAP-Snapshot-Instance` 和 Bearer proof。对象仅含 `protocol` 和原始 `publication`。 | 三个绑定字段 `protocol`、`indexGeneration`、`authorizationRevision`。后两项均为 64 位小写十六进制值。 |
| `/api/assets/snapshots/indicator-publications/verify` | 构建证书带工作负载头，或查询证书无工作负载头。请求体为已接受的三个绑定字段。 | 完全相同的绑定。查询证书走只读核验。 |
| `/api/assets/snapshots/indicator-admission` | 仅查询证书。三个绑定字段加 `ticket`、`requestDigest` 和 `phase`。 | 完整回显本次核验对象。 |

发布时 DAP 核对授权序列、租约、投影、所有受众、模型版本、实体数、分块数、数据修订和当前 manifest，并防止重复接受已发布代次。验证及逐阶段回查禁止附带导出 proof 或快照实例头。两种叶证书分别固定且必须不同。资格不符或请求不合法时拒绝，记录缺失或代次冲突可返回 409，无法核验可返回 503。所有非成功响应、异常或内容不匹配均不得开放候选。发布结果不明时先核对双方记录，保留恢复点。

### 在线查询与撤销

门户向受信服务发送 `POST /api/v2/search`，保留独立服务认证和 `If-Index-Generation`，增加 `X-DAP-Indicator-Protocol: indicator-admission/1`。成功响应必须回显协议和相同的 `Index-Generation`。两种请求不能混用。

- 探测使用 `X-DAP-Indicator-Probe: 1` 和空正文，不附票据。当前发布、在线核验及服务均就绪才返回空的 204。探测不召回候选，也不证明某个业务问题有答案。
- 实际查询使用 `X-DAP-Indicator-Admission` 传递单次票据。门户绑定实际发送的请求体字节，`requestDigest` 为这些字节的 SHA-256 小写十六进制摘要。票据与摘要均为 64 位小写十六进制值。票据有效期 30 秒，依次在召回前核验 `recall`、融合排序前核验 `rank`、排序后交付前核验 `deliver`。每次核对账号、当前权限、用途、完整投影、授权版本和代次。拒绝乱序、超时和重复消费。交付核验成功后票据失效。

导出租约到期后，原 proof 不能再用。当前授权、登记来源、完整投影、发布和在线核验全部有效时，同一代次仍可接受新查询。无需按租期重建或重新人工审批。临时断连时拒绝当次查询，恢复后发起新检查。撤权或来源变化时停止受影响的访问，不得恢复旧值重放。授权范围不变且仍满足登记条件的内容更新，须提交新快照和新回执。目标或受信范围变化时暂停使用并重新核准。

## DAP 侧 typed 指标候选与权威回查

`TypedIndicatorSearch.discover` 是后端内部能力，不是新的门户 HTTP 接口。由受信代码装配同一文件型
SQLite profile、指标身份登记、审批策略、服务认证以及经受信发布流程交付的 `publication`。
摘要仅用于核对字节，还须核实授权与回执来源。没有已核验的回执时不发请求。不能依据检索响应、浏览器参数或快照 proof 推断回执、目录或权限。账号和 profile 必须来自当前已认证的 DAP 上下文。

- 查询侧采用与 typed 导出相同的指标数量上限及 32 MiB 投影上限。每个查询实例最多并发 4 次，
  容量不足时拒绝。分别测量请求前的 DAP 校验、远程候选请求和返回前的 DAP 回查。
- 策略摘要绑定构建主体。旧回执路径仍要求登录账号与登记工作负载一致。标准授权要求另行核实获准账号对整份投影的读取资格。相同角色、历史会话角色、
  其他 profile、匿名访问或 RAG 服务 token 都不能证明等价。DAP 每次在发请求前以及返回候选前重新核对
  RBAC、scope、策略、完整投影摘要、coverage、实体数及块数；构建租约不参与查询授权。检查当前 External 配置；
  关闭或切到 Local 后不发查询，更换受信服务地址或身份账本位置须重新审批。鉴权回查与 HTTP 共享同一次有界请求。
- 只调用 `POST /api/v2/search`，带服务认证和固定的 `If-Index-Generation`。完整校验返回信封、代次、
  排名约束、实体身份、来源版本和匹配块定位符；不使用远端文本、分数或排名作为事实。不混用 v1。
- 权威视图仅返回审批过且仍有效的指标登记、公式和口径，以及仍登记、具备授权且归属正确的来源表/字段。
  匹配块不是关系；公式依赖不等于来源。不同稳定身份不合并；同名检查覆盖整个已授权投影，即使其他同名项
  未进入 Top-K。调用方可以提交要求核对的原文口径、公式或登记来源，必须检查 `requirements_match`
  以及 `same_name_ambiguous`，不能把高排名当作消歧或直接复用公式的理由。
- `ok` 可带零个候选，`truncated` 表示服务声明截断；两者都不能用来证明指标不存在。
  `partial` 表示已知投影不完整，不带候选；`unsupported` 与 `unavailable` 分开。代次漂移、
  响应畸形、权限变化或无法核验时，不出具旧候选，不静默回退 Local。实例一经观察到策略/内容失效或
  代次冲突即封禁该收据。没有持久查询缓存。重新打开实例须复核当前授权和发布记录，重启不能恢复已撤销的授权。

原生应用按[受信指标配置](configuration.md#受信指标检索)为[普通问答](ai-ask-mvp.md)和[指标研发](ai-indicator-development.md#可选的受信指标检索)分别核对用途。External 缺少有效授权时拒绝指标请求，Local 和旧 table/field v1 的协议保持不变。自组装应用仍可显式提供独立工厂。
权威回查测试使用真实 DAP SQLite 目录和生产者，RAG 端只回放公共合成契约，不代表真实 RAG R2 联调。

## 验证、回滚与后续门禁

```bash
# 在验证环境按冻结规范安装 jsonschema[format]==4.25.1 后：
python examples/typed_indicator_v1/verify.py
python -m unittest backend.tests.test_typed_indicator_snapshot backend.tests.test_typed_indicator_search -v
python -m unittest backend.tests.test_catalog_snapshot backend.tests.test_snapshot_listener \
  backend.tests.test_rag_search_contract backend.tests.test_rag_search_service -v
python -m unittest backend.tests.test_assets_core_crud backend.tests.test_asset_identity \
  backend.tests.test_field_identity backend.tests.test_asset_sync_lifecycle \
  backend.tests.test_public_catalog_profiles backend.tests.test_public_catalog_search_policy
python -m unittest discover -s backend/tests
python demo/validate_demo_data.py --strict
# Existing offline schema checks, not a proof of live snapshot isolation:
python backend/scripts/schema_migrate.py verify --offline --dialect sqlite
python backend/scripts/schema_migrate.py verify --offline --dialect postgresql
python backend/scripts/schema_migrate.py verify --offline --dialect mysql
python backend/scripts/schema_migrate.py verify --offline --dialect dws
git diff --check
```

停止专用进程即可关停签发并销毁进程内全部 lease。撤销账号、角色或权限后，
下次读取或最终确认重新查库；一次观察到的授权失效会销毁该 lease。证书泄露时先停止监听，
更新登记的证书和信任配置，再重新启动。应用无数据库迁移。消费方丢弃未完成的 staging。

真实验证范围为临时 CA、独立 DAP 进程、回环 mTLS、隔离文件 SQLite，以及 v1 接收器。
隔离 SQLite、临时 PKI、真实 RAG 服务和离线 BGE 的联调步骤见[External 运行索引核验](../DEPLOYMENT.md#external-运行索引核验与旧配置迁移)。
门户按当前请求主体使用同一个 capture 和摘要算法，独立读取运行索引状态。快照监听负责签发和读取，归属各自进程的 lease 只用于构建工作负载。

## 业务资产单批交付

[业务协议草案](../examples/typed_business_v1/README.md)由独立 mTLS 监听器实现。每个实例只授予一个工作负载的业务投影，不在该实例提供表字段和指标快照。服务端以证书指纹、当前账号、当前角色、权限、逐值审批和稳定身份为准。门户、浏览器和普通机器令牌不能签发批次。仅文件型 SQLite 可显式登记报表、API、词根和手工码值表头。PostgreSQL 当前的表字段能力不变。

同一批次最多 100 条，保留的仅为绑定与到期时间。每个监听实例最多同时持有 4 个未确认绑定。交付和最终确认各自通过一次有界只读视图核对获准记录。不锁定整个构建或问答。最终确认后至下一次授权观察前仍可能发生变化。计划撤销应先停用服务分区。删除、撤权或用途撤销被观测后，旧政策与在途批次失效。修复数据后也须审批新版本。不能通过恢复旧配置或清理停用标记来继续使用旧代。

`POST /api/v2/knowledge/report` 使用空体获取完整批次，201 含 `projection`。构建完成后在同一实例携带最初的 `X-DAP-Snapshot-Instance` 和 `X-DAP-Grant` 发送空体 `POST /api/v2/knowledge/report/confirm`，200 返回 `confirmation`。拒绝参数、Cookie、Origin 和 Bearer。单次确认，不可重放。错误时检查 HTTP 状态并放弃该次发布。实例或代次不一致、过期以及失效返回 409，授权不足返回 403，容量不足返回 429，无法核实返回 503。禁止日志记录证书私钥、授权材料或批次正文。

[登记与审批](configuration.md#业务投影审批) · [部署和停用](../DEPLOYMENT.md#隔离业务投影)

当 `DAP_BUSINESS_SEARCH_DIR` 指向相同审批根目录时，问答端按[独立回执](configuration.md#业务问答审批)绑定类型、服务和当前索引。获准登录主体仍须具备目录和对应资产读权限。请求前、候选返回后、选证发布前及每次[引用跳转](api-contract.md#单轮-ai-问答)复核受限登记集。每次检查是短时读取，期间不持有数据库事务。普通元数据变化可重新查询。撤回授权应先停用消费端，不能依赖用户再次打开引用触发停用。


### API 类型的归属与交付

由 `--business-type api` 选中的专用实例只提供 `POST /api/v2/knowledge/api` 与 `POST /api/v2/knowledge/api/confirm`。请求、响应和失败语义沿用[单批交付](#业务资产单批交付)。仅为 API 和所属系统均启用且未删除、当前关联和两个审批身份相符的记录交付。系统引用不带描述。换父级、停用、删除和重用编号均无法通过旧回执校验。应用收到候选后逐项检查其系统引用及来源证明，只有一条唯一匹配的已返回登记才可进入模型选证。

### 词根交付

设置 `--business-type root` 后，独立监听器只接受 `POST /api/v2/knowledge/root` 和 `POST /api/v2/knowledge/root/confirm`。沿用[单批交付](#业务资产单批交付)的消息、时限与状态码。只交付未删除、缩写符合规范且逐值获准的词根，父级为空。改名后保留实体身份并重新审批内容，删除后重用缩写也不能继承旧身份。分类仅按名称登记，缺少稳定的父级身份。独立业务术语没有对应的权威登记，未开放该类型。

### 手工码值表头交付

独立监听器指定 `--business-type code_table`，仅提供 `POST /api/v2/knowledge/code_table` 和 `POST /api/v2/knowledge/code_table/confirm`。沿用[单批交付](#业务资产单批交付)的消息、时限与状态码。按当前已启用的表头及归属唯一性核验授权，由编码与名称构造一个主块。无父级、摘要及明细。重新编码后仍需审核内容。删除及重建时旧身份永久失效。停用或分组冲突被发现后，重新启用或排除冲突也必须重新审批和发布。
