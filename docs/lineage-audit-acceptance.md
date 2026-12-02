# P4a 隔离验收

六段合成零售程序通过 Toolkit 的 Physical DAG、detector、policy、materialize_batch、SQLite 正式发布与 ACTIVE read_issues，再由 Audit V1、DAP 发布、FastAPI 和 Remote 浏览器消费。导出 8 条事实，分别为孤立分支 2、自引用 1、循环依赖 1、目标不匹配 1、多结果候选 1、静态恒空查询 1、动态写入目标未确认 1。OPEN 5、ACCEPTED 2、FALSE_POSITIVE 1、RESOLVED 0，HIGH 风险 3。原零售演示仍有 38 条正式业务事实。

| 验收 | 实测结果 |
| --- | --- |
| SQLite、PostgreSQL 18、MySQL 8.0 | 各运行空库安装、0019 增量升级和 verify 到 0020。经管理员 FastAPI 发布并重放，两条一页取回全部 8 条，逐条核对 stable_key、风险、置信度、处置、规则、策略与安全证据。另用含中文目录及重音字符的 203 字符程序名验证六条安装与升级路径，大小写搜索、字面通配符和原始身份均通过 |
| 原子性 | 三库均在事实批量 INSERT 中注入重复主键，事务回滚后批次及行数与原值相同，重试后恰好增加一个批次和八条事实 |
| 访问 | 授权单条行时摘要为 1，管理员为 8。高级定位仅管理员可见。精确目标、程序、Schema、处置及置信度筛选，错误绑定及失活图谱均有回归断言 |
| 规模 | SQLite 单次本机实测。5,100 个程序经真实 detector 和物化导出。校验 54.36 ms，发布 891.36 ms，摘要 3.99 ms，第 50 页（100 行）2.96 ms，单条证据 2.10 ms。第 51 页返回空页并声明超出 5,000 行预算 |
| DWS / GaussDB | 方言离线校验、DWS 增量适配器测试。真实 DWS/GaussDB **NOT RUN** |
| 生产验收 | 生产采集、内网日批、真实误报率与完整历史未验收 |

## Remote 浏览器证据

同一真实 FastAPI 工作台完成进入模式、程序搜索、自引用证据、图谱定位、已接受筛选及资产详情跳转。[完整操作录屏](images/lineage-audit/walkthrough.webm) · [浏览器实测记录](images/lineage-audit/browser.json) · [可复跑脚本](../frontend/scripts/verify-audit-remote.mjs)

| 视口 | 语言及主题 | 清单 | 证据 |
| --- | --- | --- | --- |
| 1920 × 1080 | 中文、浅色紫色 | [清单](images/lineage-audit/list-1920.png) | [证据](images/lineage-audit/evidence-1920.png) |
| 2560 × 1440 | 英文、浅色绿色 | [清单](images/lineage-audit/list-2560.png) | [证据](images/lineage-audit/evidence-2560.png) |
| 1440 × 1024 | 英文、深色绿色 | [清单](images/lineage-audit/list-1440.png) | [证据](images/lineage-audit/evidence-1440.png) |
| 390 × 844 | 中文、深色紫色 | [清单](images/lineage-audit/list-390.png) | [证据](images/lineage-audit/evidence-390.png) |

重复采集证据时，用隔离管理员的 DAP_TEST_USER 和 DAP_TEST_PASSWORD_FILE 运行 `node frontend/scripts/verify-audit-remote.mjs <Remote门户地址> <输出目录>`。演示前先发布仓库中的 retail-audit.json。
