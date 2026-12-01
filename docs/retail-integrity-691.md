# #683 Phase 2 零售种子复验

基线是 #683 的真实候选 `0d9ca26`（manifest v3、retail-v1）。修复基于远端 main `89dc88f`。复验在新建 SQLite 上依次执行迁移、verify、两次种子装载，启动只监听本机回环随机端口的 Uvicorn。121 个 HTTP GET 返回 200，逐项检查 30 张表详情、10 个 API、16 个指标、8 份报表、映射目录及血缘子图。公开 API 的业务路径是资产契约，实测入口为 DAP 的目录详情。[逐项 HTTP 实测记录](../examples/retail_integrity/http-evidence.json)

| 检查对象 | 修复前 | 修复后 |
|---|---:|---:|
| 数仓表 / 字段 | 30 / 251 | 30 / 265 |
| API 有入参且有响应 | 0 / 10 | 10 / 10 |
| API 入参 / 响应字段 / 关联 | 0 / 0 / 20 | 21 / 43 / 24 |
| 映射目标按 schema、表、字段解析 | 20 / 48 | 48 / 48 |
| 指标 SQL 能在目录结构上绑定 | 12 / 16 | 16 / 16 |
| 指标来源关系 | 16 | 18 |
| 报表 / 表关系 / 指标关系 | 8 / 16 / 18 | 8 / 16 / 18 |
| 血缘节点 / 边 / 悬空边 | 67 / 66 / 0 | 67 / 79 / 0 |

## API 与字段映射

GET 的路径占位符均有同名必填参数。商品搜索按日、类目、状态及关键词筛选；库存按 SKU 和日期返回仓店快照；退货申请通过 POST 提交订单、SKU、件数及原因；停用的评价接口保留契约和停用状态。新增的四条表关系分别提供会员近 30 日复购的订单明细、订单优惠金额、门店平均小票金额及包裹承运商与承诺送达时间。43 个返回字段逐项声明其来源列，聚合字段可绑定多列。公开种子仅包含合成元数据。

映射明细保留 1–48 的身份。证据的 `mappings` 数组按 ID 记录源系统、源表、源列、旧目标及其原验收 ID、新目标及实际父表与字段 ID、转换规则。原记录中 28 个空 ID 均已闭合。复核也覆盖了原先可以解析的行，例如字符串 SKU 编码与数仓整型代理键之间需要查维表，金额从分到元必须保留单位转换。

| 新字段 ID | 表 | 新字段 | 增加原因 |
|---:|---|---|---|
| 252 | DWD_PRODUCT_SKU | updated_at | 源主档更新时间与分区日期含义不同 |
| 253 | DWD_MEMBER_PROFILE | city_level | 只保留城市归类后的层级 |
| 254 | DWD_MEMBER_PROFILE | consent_flag | 承载营销授权布尔值 |
| 255 | DWD_STORE_POS_ORDER | member_id | 会员小票需关联统一会员，散客可空 |
| 256 | DWD_STORE_POS_ORDER | cashier_shift | 保留班次，收银员编号是另一维度 |
| 257 | DWD_INVENTORY_STOCK | location_code | 源地点涵盖仓和门店，两者共用地点编码 |
| 258 | DWD_INVENTORY_STOCK | in_transit_qty | 在途量与锁定量、可售量分别记录 |
| 259 | DWD_MARKETING_INTERACTION | touchpoint | 渠道内具体展示位比渠道粒度更细 |
| 260 | DWD_FULFILLMENT_PACKAGE | warehouse_code | 履约源单明确发货仓 |
| 261 | DWD_FULFILLMENT_PACKAGE | promised_at | 保留承诺时刻，供轨迹及准时口径使用 |
| 262 | DWS_PRODUCT_SKU_DETAIL_DI | listing_status | 商品检索、动销分子需要单个 SKU 的日终上架状态 |
| 263 | DWS_INVENTORY_STOCK_SNAP_DD | listing_status | 排除已下架商品的零库存 |
| 264 | DWS_FULFILLMENT_DELIVERY_STAT_1D | delivered_package_count | 已签收量作为准时率分母；原 package_count 是揽收量 |
| 265 | DWS_SERVICE_REVIEW_DI | valid_review | 标明顾客主动提交且未作废的有效评价 |

其他映射复用已有业务列。例如 PIM 商品名落到该 SKU 的 sku_name，小票终端落到 pos_no，订单实付落到 payment_amount，退货原因码落到 reason_code。源联系信息只输出固定掩码到 phone_masked。

## 指标、报表与血缘

| 指标 | 复核结果 |
|---|---|
| PRD00001 | 原快照已按类目与状态聚合，缺少 sku_id。按日终在售状态累加各末级类目的 on_sale_count，无在售商品时取 0。 |
| FUL00002 | 准时送达数 on_time_count 除以按签收日汇总的 delivered_package_count。 |
| MKT00003 | 活动归因订单取 order_count，加总后除以同期有效点击数。 |
| STR00002 | 使用 actual_amount 和 target_amount，按总实际额与总目标额求比。 |
| PRD00002 | 当日有效销量大于零且仍在售的 SKU 去重，分母与 PRD00001 的同日快照一致；旧 SQL 以价格判断动销。 |
| SVC00002 | 用已通过或已退款的件数除以同期已售件数；修复只返回分子以及枚举中不存在的 COMPLETED。 |
| INV00002 / FUL00004 / SVC00005 | 分别补上在售限定、按布尔值判断异常、排除作废及系统默认评价。 |
| ORD00001 / ORD00003 / ORD00004 | 有效订单的优惠前 GMV 汇总 gross_sales_amount，实付汇总列为 sales_amount；客单价使用订单明细 paid_amount，已支付进入售后的有效订单计入。售后退款另记在退货明细 return_amount。有效订单数取汇总表 order_count。 |
| MEM00001 / MEM00002 / MEM00003 / INV00001 | 分别核对同日入会去重人数、当日各等级活跃人数、复购人数与活跃人数之比、仓店日终可售量。新增会员公式按 dt 与 SQL 对齐。 |

16 条 SQL 均使用从 HTTP 表详情重建的空目录执行 SQLite EXPLAIN QUERY PLAN。此步骤验证表列绑定；遇到未支持的方言时，校验器给出指标 ID 并报告需人工复核。单元测试另以少量人工构造的事实行区分揽收与签收、优惠前与实付、退货分子与分母等口径。生产数仓 SQL 方言、真实业务金额及模型问答本轮均未实测。

新增两条指标来源分别是动销率的在售商品数分母和退货率的销量分母。报表详情中的 18 条指标关系逐项与指标来源对照。血缘新增对应分母的两条边、两条 SKU 状态输入、一条包裹签收输入，以及八条报表已声明的指标依赖。另纠正退货明细、评价流水两条原有输入。79 条边均在实际 detail 子图中出现，两端节点可解析。日报可从 RPT_RETAIL_DAILY 经 ORD00001 定位到表 22 的字段 180；同表实付列仍为字段 179。

## 金标与兼容

- manifest 从 v3 升至 v4。13 个数据文件按文件名、解析后的 JSON 内容计算规范化 SHA-256，结果为 `5ec528a2989fc96f8a098f59daf4d4f426e404fb39dab66c4e8d163b58dc3564`。
- 新版 retail-v2 的种子投影摘要为 `b720ab1a9abecf104b602bd99ccfb3185b69a5c8f2646453eb81596d0f61443d`，金标内容摘要为 `48e681277aab0a1c4b9b43665ee4e4ff1187b725148ab93a52108b074d82105e`。目录字段数从 251 改为 265，原 251 组字段 ID、名称及父表均保留，30 个表 ID 保留。
- v1 文件和历史报告仍可用于对照，14 个用例、28 个问法、引用身份、必答点、禁止项与统计期望逐项相同。原验收问答成绩为 17/28，GMV 和日报追溯的两个问法各自均失败；此次数据核验不能据此推断新的问答通过率。
- 新种子用于全新隔离库。已有旧版数据库继续受装载器的冲突保护；覆盖旧种子和操作员数据需要单独的数据迁移决策。

可在仓库根目录执行 `python demo/validate_demo_data.py --strict`、`python -m unittest backend.tests.test_demo_seed backend.tests.test_retail_integrity backend.tests.test_demo_sql_generation backend.tests.test_retail_eval` 和 `python -m scripts.retail_eval audit` 复核种子、金标和业务回归。
