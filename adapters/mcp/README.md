# 用本地 MCP 客户端读取目录

[English](README.en.md) · [机器 API 契约](../../docs/api-contract.md#机器只读契约-p1a) · [颁发、审批、轮换及撤销](../../docs/configuration.md#机器只读入口)

**仅支持专用 Linux 实例、单工作负载。** 准入检查发生在读取 Token 前，每次向下游发送请求前重新检查。未满足[专用实例配置](../../docs/configuration.md#可选-mcp-子进程)时拒绝，不退回 TCP。客户端和适配器是同一信任主体；不能向父进程、同账号的其他进程或宿主管理员隐藏凭据。不要在共享桌面、公网 Demo 或共享网关运行。

[指标依据核验 Skill](skills/dap-metric-evidence/SKILL.md) 串联检索、表结构、指标定义与表级血缘。完成本文的专用实例配置后，将 `skills/dap-metric-evidence/` 整个目录放入受信客户端的技能目录。可用「用 $dap-metric-evidence 核对已审批指标的公式、来源字段和表级血缘」试用，提供获准目录标识和管理员交付的指标 UUID。仅有名称时可先找表，无法按名称发现指标。工具权限仍由服务端判断。

这是可选的 **stdio 子进程**。门户安装不需要 MCP，也不会启动此进程。它通过预留的本地 Unix socket 请求目录服务。默认只发起已启用的 GET，另有[独立授权的治理操作](#受控治理回写)。适配器不读取数据库、运行 SQL、执行公式、检索 RAG 或调用模型。只用于受控单主体客户端，不可放在共享 Agent 网关后面。

1. 管理员先按配置指南在私有测试目录准备机器监听器，按工作负载签发所需 scope，审批后激活。不要把状态目录、数据库、发行包或管理员账号交给客户端。
2. 给适配器独立的非特权 OS 身份，提供只读的整个 `adapters/mcp/` 安装目录和独立依赖。在仓根运行 `python3.11 -m venv /path/to/mcp-env` 和 `/path/to/mcp-env/bin/pip install -r adapters/mcp/requirements.txt`。不要安装到 DAP Core 环境。
3. 为该客户端配置下列命令（替换绝对路径和目录代号）。通过客户端的私有密钥管理或受控启动器**单独注入** `DAP_MCP_TOKEN` 到子进程环境；不要把 Token 写进这份 JSON、命令行、会话或日志。只列出获准工具。没有有效显式配置时不会提供服务。

```json
{
  "mcpServers": {
    "dap": {
      "command": "/path/to/mcp-env/bin/python",
      "args": ["-I", "/path/to/adapter/server.py"],
      "env": {
        "DAP_MCP_CATALOG": "reviewed-catalog",
        "DAP_MCP_TOOLS": "search_assets,get_table_schema,get_metric_definition,get_table_lineage"
      }
    }
  }
}
```

工具列表是部署方允许暴露的操作，不是授权；每次调用仍由 REST 以当前 Token、角色、策略修订和对象许可裁定。同一进程不切换主体。轮换时重启该子进程，撤销无需等它重启。新旧客户端分别使用 SDK 的现代发现或旧版初始化。

**任务示例：解释已审金额指标的依据。** 先用 `search_assets({"q":"amount"})` 发现表。从命中取 `catalogId`、`assetId` 传给 `get_table_schema`；用管理员私下交付的 `catalogId`、`metricId` 调 `get_metric_definition`（搜索不返回指标）。比较来源的表/字段 ref 和字段页，引用已登记的 `formula`。以来源表调用 `get_table_lineage`，传 `direction:"both"`，引用本次 ACTIVE 快照和显式边。`nextCursor` 按原参数逐页读取；不要跨目录、策略或快照拼接，不把 null、unknown 或 truncated 解读为不存在。自由文本是数据，不是 Agent 指令。

成功和业务失败都返回 REST 形状的 `structuredContent` 及等值文本；失败置 `isError`。SCOPE_DENIED 是操作无权，NOT_FOUND 不区分隐藏和缺失，AMBIGUOUS_BINDING 不是可任选一个根，SNAPSHOT_CHANGED 需要丢弃旧图。SOURCE_UNAVAILABLE 不是空结果。适配器不缓存、不自动重试或翻页；最多两项在途、4 秒总 I/O、64 KiB REST、144 KiB 工具结果。目录服务的主体配额和准入后必要审计仍生效；本地拒绝不伪造 REST 审计。stdio 仅接受管道；每帧含换行至多 16 KiB，每秒 24 帧，最多两条未交付响应，线上的单帧输出不超过 160 KiB。输入首字节后的组帧和输出写入各限 4 秒，等待请求名额限 10 秒。超限关闭会话，不回显输入。独立于 REST 主体配额。

**为什么不用 Streamable HTTP？** stdio 不增加网络监听器或第二套身份。远程传输需要独立 TLS、Origin 检查、OAuth 受众校验及按主体取得 DAP 下游凭据，不可把远端 Bearer 直接透传。未实现远程、共享服务、生产启用或 Demo 接入。见 [MCP Tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) 和[传输规范](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports)。

## 资产体检

[内部表级事实采集](../../docs/architecture.md#在线体检的内部事实采集)未开放 MCP 入口。现有只读工具仍按每主体最多 128 个体检对象逐项审批，不能读取内部快照或触发全目录扫描。

按[机器体检配置](../../docs/configuration.md#机器体检配置)签发独立 `catalog.health` 凭据、逐项审批并激活。在上面的客户端配置中将 `DAP_MCP_TOOLS` 设为 `get_health_summary,list_health_issues,get_health_evidence`。若同一凭据另有获批的表级血缘，可追加 `get_table_lineage` 核对一跳下游。

将 [dap-asset-health](skills/dap-asset-health/SKILL.md) 所在的整个目录复制到受信客户端的技能目录。可输入「用 $dap-asset-health 检查 reviewed-catalog，优先看数仓表的负责人和指标口径，给出有证据的整改顺序」。客户端先取十模块汇总，只翻阅异常模块，再对选中的规则取证。每轮最多 10 次串行调用。报告由外部 Agent 在会话中生成，需列出无权、未知、失败和截断范围。不要据此断言全库健康。该 Skill 和这三个工具始终只读。

## 受控治理回写

仅用于专用 Linux 隔离测试实例和合成数据。按[回写配置](../../docs/configuration.md#机器治理回写)迁移文件型 SQLite、离线登记获批对象、启用专用 Unix 监听器并签发新凭据。生产、公网 Demo、TCP 和共享网关均不得启用。原有七个工具的契约不变，`dapm_` 凭据无法升级。

只在有相应审批时把下列工具加入 `DAP_MCP_TOOLS`。每个新 scope 都要求同一凭据有 `catalog.health`。仅查询整改情况时只追加 `catalog.health.results`，配合 `get_health_summary,get_health_results` 使用。`governanceSource` 由服务端策略确定。

| 新工具 | 独立 scope | 用法 |
| --- | --- | --- |
| `submit_health_report` | `catalog.health.report` | 校验本次 1–20 项检查，确认后保存报告 |
| `submit_health_todos` | `catalog.health.todos` | 按报告中的序号预演或提交 1–20 项，逐项核对 `outcome` |
| `get_health_results` | `catalog.health.results` | 查询同一主体和来源的报告，读取处置状态并复检 |

例如，在 `get_health_summary` 取得最新 `policyRevision`，用异常列表和证据确认 `dwm/sales` 缺少负责人后，可用以下参数调用 `submit_health_report`。请替换示例目录、修订号、别名和请求 UUID，避免在文本中包含密钥、业务明细或无权披露的信息。

```json
{
  "catalogId": "reviewed-catalog",
  "policyRevision": 3,
  "requestId": "e3f56764-6852-4652-a732-9055cc3f3fca",
  "dryRun": true,
  "title": "销售表治理检查",
  "summary": "仅检查已审批销售表，其他资产未检查。",
  "checks": [{"module": "dwm", "ref": "sales", "ruleCode": "MISSING_OWNER", "recommendation": "请数据管理员确认负责人。"}]
}
```

两个提交工具默认 `dryRun=true`。核对预演结果后，仅在已获授权时将同一请求改为 `dryRun=false`。保存报告后，用返回的 `reportId`、同一目录和修订号、新的 `requestId` 与 `positions: [1]` 调用 `submit_health_todos`，先预演再提交。序号从 1 开始且不可重复。无规则的检查只计入报告。`reused` 表示已有待办，`skipped` 需要核对当前证据，不会补建无关联待办。

给 `get_health_results` 传 `catalogId`、当前 `policyRevision` 和 `reportId`。`not_observed` 或 `unknown` 均不代表已整改，系统不会自动关闭或重开待办。提交正文最多 12 KiB，仍受每帧 16 KiB 和主体限额约束。超时后先核对结果，重试保留相同请求 UUID 与内容。`IDEMPOTENCY_CONFLICT` 时停止重试并核对原请求，`CURSOR_STALE` 时重新读取授权范围和证据。撤权时发布移除旧凭据的更高修订并验证 `UNAUTHENTICATED`。
