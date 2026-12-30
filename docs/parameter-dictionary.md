# 参数字典与历史码值

参数字典维护 DAP 门户自身的下拉框、筛选、标签覆盖与写入校验。分类由实际消费者决定。[#760 的产品裁决](https://github.com/0verme/data-asset-portal-community/issues/760#issuecomment-7449623057) · [P2 #783](https://github.com/0verme/data-asset-portal-community/issues/783)

## 消费者与归属

平台新库初始化 `UPSTREAM_DB_TYPE`。演示种子另外提供 `UPSTREAM_DEPT`。其余注册的门户分类在没有安装记录时以空组显示。管理员提交第一条参数时才在同一事务内创建分类，既有默认值、空组选项和历史值回退仍由相应业务服务处理。

| 分类 | 使用位置与权威来源 |
| --- | --- |
| `UPSTREAM_DB_TYPE` | 上游卸数的数据库类型编辑、筛选、别名及校验。部署数据库连接另由数据库 profile 管理。[UpstreamService](../backend/app/services/upstream_service.py) |
| `UPSTREAM_DEPT` | 上游卸数、下游推送、报表管理的归属部门选项。报表也读取已登记的部门值。业务资产已有归属仍存于各自的表。[上游](../backend/app/services/upstream_service.py) · [推送](../backend/app/services/push_service.py) · [报表](../backend/app/services/report_service.py) |
| `PUSH_PROTOCOL`、`PUSH_AUTH_TYPE` | 下游推送系统的协议与认证方式选项及写校验。凭据由原推送服务管理。[PushService](../backend/app/services/push_service.py) |
| `PUSH_DELIMITER`、`FILE_ENCODING`、`FREQ_TYPE` | 下游推送作业的分隔符、文件编码和频率选项及写校验。缺组沿用原回退及转义契约。[PushService](../backend/app/services/push_service.py) |
| `SYSTEM_STATUS` | 上游、推送、报表和指标写入的二态状态校验。新填值为 `enabled` 或 `disabled`。页面的二态控件独立于该分类。[上游](../backend/app/services/upstream_service.py) · [推送](../backend/app/services/push_service.py) · [报表](../backend/app/services/report_service.py) · [指标](../backend/app/services/indicator_service.py) |
| `REPORT_TYPE`、`REPORT_STAT_PERIOD` | 报表类型和统计周期，现有字段值参与候选合并。[ReportService](../backend/app/services/report_service.py) |
| `REPORT_DATE_CALIBER`、`REPORT_DATA_TIMELINESS` | 报表统计口径和数据延迟的配置候选，由 `reports/options` 投影。[ReportService](../backend/app/services/report_service.py) |
| `INDICATOR_DIMENSION` | 指标维度标签覆盖。维度集合由指标及路径目录形成，缺组继续使用路径标签及原始维度编码。[IndicatorService](../backend/app/services/indicator_service.py) |
| `ORDER_STATUS`、`CHANNEL_CODE`、`MEMBER_LEVEL`、`PRODUCT_STATUS`、`RETURN_REASON`、`PAYMENT_METHOD` | 旧演示业务参考值。源码未见门户运行消费者。共享的订单状态保留只读，`CHANNEL_TYPE` 是独立的手工表编码。[演示数据](../demo/datasets/common_codes.json) · [演示表头](../demo/seed_loader.py) |
| `DATA_LAYER` | 数据分层的权威来源是目录 `p_asset_layer` 和 `assets/layers`。旧字典记录只读。[AssetsService](../backend/app/services/assets_service.py) |
| `INDICATOR_STATUS`、`SYSTEM_TYPE`、`USER_STATUS` | 未见定向的门户字典消费者。指标使用 `SYSTEM_STATUS`，系统资产读目录字段，用户管理使用自己的状态契约。保留已有记录和读权限。[指标](../backend/app/services/indicator_service.py) · [目录](../backend/app/services/assets_service.py) · [用户](../backend/app/services/system_management_service.py) |
| 自定义、孤儿、编码冲突 | 由部署方对照已有调用、实际同组表头及同步任务核实。无明确归属时限制写入。原本可见的数据仍通过原授权读入口返回。[写入检查](../backend/app/services/system_management_service.py) · [码值边界](../backend/app/services/manual_code_table_service.py) |
| `RAG_SEARCH_CONFIG`、`AI_LLM_QUOTA_CONFIG`、`SITE_BRANDING_CONFIG`、`HOME_RECOMMENDATION_GROUPS` | 专属配置由原服务和现有权限管理。配置来源优先级、故障降级、公开投影和审计沿用各自契约。[配置注册表](../config/configuration-inventory.json) · [系统路由](../backend/app/fastapi/routers/system.py) |

## 读写边界

| 存量情况 | 写入责任 | 读取 |
| --- | --- | --- |
| 注册门户分类，且没有同码手工表头、历史别名或待核孤儿 | 具有 `system:param:write` 的门户字典调用可改条目与分类状态，也可在已配置的门户分类间移动条目。 | 门户字典与原业务 options 服务 |
| 规范编码对应唯一手工表头，且无参数分类、保留编码或冲突别名 | 具有 `code_table:write` 的手工码表调用可维护明细。 | 手工码表 |
| 字典与手工码表共享分类，或归属待核 | 两端限制明细写入。门户分类状态冻结。历史码表的表头描述、负责人和启停属于表头本身。 | 两端原有授权兼容读取与原业务选项 |
| 专属配置 | 各专属服务拥有写入责任。 | 原授权配置入口和受限公开投影 |

系统字典新页面使用 `portalOnly=true`。原管理 GET 保持历史兼容，对未获授权的调用延续拒绝。手工码表按既有表头和 ID 读取旧明细。直接修改两端不拥有的记录、迁入受保护分类或认领已存在的孤儿均会失败。原来没有应用读取入口的孤儿仍可通过部署方的数据库对账保留。部署方的直接 SQL 及导入账号须沿用其独立的权限和运维责任。

门禁和现有写入审计在同一事务内。合法门户写入提交后才失效对应分类的当前进程缓存，移动涉及两组。已有多进程缓存仍采用每进程 TTL，切换时重启所有旧进程。手工独占写入只涉及无参数分类的明细。

## 分类统计与并发写入

门户列表按注册顺序显示所有门户分类。条目数沿用原分类表头与条目的等值连接条件，包含停用条目。历史表头和条目列的排序规则可能不同，计数与原文判异分别处理。未配置的分类显示为零。若旧表头去除首尾空白并转换为大写后与门户分类重合，或同一组存在不同原文的历史编码，请先核对归属。即使数据库把两个拼写视为相同，页面仍会提示只读。业务选项仍按数据库原等值条件和启用状态读取，结果归入调用方请求的分类。

新增和改码按分类与条目编码查重。编辑、启停、删除先锁定目标行，确认归属后按分类和编号读取审计前值。分类启停只统计本组一次，响应和审计共用操作时读取的数量。此后并发提交的条目变化会在刷新后显示。登记分类和新增首条参数在同一事务内完成。写入冲突时先回滚，再区分已占用的业务编码和内部编号竞争。收到 409 时先刷新，检查当前组、目标组和原值，避免覆盖另一笔成功修改。

## 验证升级与回退

P2 使用既有 `p_code_category`、`p_code_item`、`p_manual_code_table`，无需新增 revision 或数据回填。应用启用新边界时保留原始主键、编码、名称、取值、扩展字段、状态、排序、审计和时间列。首次由管理员配置缺失分类是运行时新增操作。

从停写的隔离副本捕获两次快照。以下命令在切换前和切换后各执行一次，并比较 JSON。脚本只读取数据库，输出主键和整行 SHA-256，适合在同一方言下逐项对账。

```sh
python backend/scripts/parameter_dictionary_snapshot.py --profile isolated --config /path/to/isolated.yaml
```

切换前检查外部任务是否仍写共享分类。先停止旧应用及写任务，再启动成对的新前后端。需要回退时，在隔离库用原版本验证旧 GET 和逐行摘要。正式回退保留切换后的有效写入，并限制旧版两端的共享写入口。无需降级 schema 或恢复旧快照覆盖运行数据。方言验证范围见[数据库支持矩阵](./database-support.md)。

## 真实 Remote 页面

用同一批合成 SQLite 数据分别运行主线和 P2 的 FastAPI / Remote 前端。主线常规页面显示订单状态的六条业务值。P2 页面显示已注册门户参数，并在归属部门分类显示三个实际消费者。

[切换前](./images/parameter-dictionary-p2-before.png) · [切换后](./images/parameter-dictionary-p2-after.png)
