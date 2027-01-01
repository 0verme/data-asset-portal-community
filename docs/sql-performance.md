# 门户 SQL 回归与合成基准

从仓库根目录运行，先按[开发指南](../DEVELOPMENT.md)安装后端依赖。使用[合成基准脚本](../backend/scripts/benchmark_portal_sql.py)单独启动一个进程。脚本在指定目录下创建临时 SQLite 库，初始化当前结构，装入固定分布的数据，运行 ANALYZE，然后用 FastAPI TestClient 发起请求。测试进程使用临时数据库配置、模拟身份和权限，不需要部署库连接。进程正常退出时清理临时目录。管道中的 JSON 使用 ASCII 转义，解析后保留原始文字。把输出保存在仓库外。

## 日常检查

```sh
python -m unittest -v backend.tests.test_portal_sql
```

[后端测试](../backend/tests/test_portal_sql.py)随现有 CI 在两个规模上运行。每个场景检查首个请求和预热后的请求。数据增长后查询条数不能增加。即使条数不变，也要限制数据库交给应用的行数。仓库列表另按表数和本页字段量限制 SQLite 虚拟机工作量，防止相关子查询反复扫描整张字段表。反例覆盖拉完全部记录再切页、重复计数和撤掉查找索引。

| 场景 | 校验内容 |
| --- | --- |
| 资产摘要首页和末页 | 每页 20 张，核对总数、顺序和字段数，摘要不带字段明细 |
| 字段映射 | 独立核对统计和覆盖率，保留旧装载码 `FULL` 的未配置语义。表视图和字段视图分别取首页、末页，每页 50 条 |
| 操作日志 | 以完整日志兼容响应验证全范围和个人权限的首页、末页，每页最多 20 条。同一秒多条记录按 ID 稳定排序，个人仅见自己的数据 |
| 九类关键词 | 各组上限 5，核对有序 ID，并分别验证不足、恰好达到、超出、零命中和扩词去重。即使结果为空，`partial` 为真或 `failedGroups` 非空也会失败。八类各 12 项，映射字段 9 项，扩词合计 105 项 |

这里的查询预算包含接口读取的可见范围。只统计各分组检索时要另行区分。涉及权限、写入查重、血缘快照、候选证据、导出或前端请求时，还要运行对应的服务、数据库或浏览器测试。完整统计可以遍历匹配集合，导出与快照需要验证完整性。不要给这些路径统一套用列表页的行数上限。

## 按需运行

```sh
# 使用有足够空间的临时目录，可用环境变量 TMPDIR 指定位置
work=$(mktemp -d)
python -m backend.scripts.benchmark_portal_sql --scratch-dir "$work" --scale smoke --samples 1 --steps
python -m backend.scripts.benchmark_portal_sql --scratch-dir "$work" --scale audit --samples 20 --memory > "$work/audit.json"
python -m backend.scripts.benchmark_portal_sql --scratch-dir "$work" --scale large --samples 20 --memory > "$work/large.json"
```

| scale | 资产表 | 字段 | 映射表 | 映射明细 | 操作日志 |
| --- | ---: | ---: | ---: | ---: | ---: |
| smoke | 60 | 480 | 100 | 1,000 | 1,000 |
| check | 240 | 2,880 | 400 | 8,000 | 10,000 |
| audit | 2,000 | 80,000 | 4,000 | 200,000 | 100,000 |
| large | 10,000 | 1,000,000 | 20,000 | 1,000,000 | 1,000,000 |

后两档仅按需运行。比较不同版本时，固定生成器、规模、查询条件、Python、SQLite 和主机资源。为每次执行记录 Git 提交、命令与输出。先对齐实体种类、总数、分页内容和顺序，再解释性能变化。响应摘要发生变化时，检查具体差异以及相应契约。

## 如何读结果

- `counts` 记录实际校验的数据规模。每项请求的 `correct` 检查业务预期及重复请求的响应摘要是否一致，`rows` 表示返回项数，搜索按组计。`bytes` 和 `sha256` 对应未压缩响应体。
- `work` 首项是预热请求。每项记录查询数和游标交付行数，包含按批取数和迭代。`sql_count`、`sql_rows` 及 `last_sample` 对应最后一次计时请求，附 SQL 和 EXPLAIN QUERY PLAN。建库、初始化、PRAGMA 和另取计划不计入请求预算。
- `--steps` 每约 100 条 SQLite 虚拟机指令记录一次进度。关闭时 `vm_steps` 为 0。它能发现额外计算，不能代替实际访问行数或循环次数。要核实物理访问，另用开启 scanstatus 的 SQLite 或在隔离数据库中查看实际执行计划，并区分主表、索引和中间结果。
- `sql_ms` 累计驱动执行和取数时间，`http_ms` 为进程内请求耗时，包含应用逻辑和序列化。预热请求不计入中位数。样本至少 20 次才给出 P95。计时比较时关闭 `--steps`，避免进度回调扰动。CI 不按毫秒数判定。
- `--memory` 为每个场景额外执行一次请求，`peak_python_bytes` 记录 tracemalloc 观察到的 Python 分配峰值，不含数据库进程或全部原生内存。

脚本只覆盖合成工作负载。各数据库的初始化、升级、核验与回退见[数据库基线说明](../backend/schema/README.md)。接口及权限范围见 [API 契约](api-contract.md)。涉及索引的变更，还应对照相同数据量下的空间和写入代价。
