# PostgreSQL / MySQL 目录定时同步

在外部采集机运行 [Lakehouse Toolkit](https://github.com/0verme/lakehouse-toolkit/blob/2d4e83a5cea7dbc947febd09acd940ad71dfa1d6/docs/dev/dap_catalog.md)。每个实例只绑定一个来源、一组明确授权的 schema 和一个门户。使用有 `metadata:write` 的专用 DAP 账号及仅有目录读取权限的源库账号。先在隔离环境验证可见范围、注释披露和字段完整性。

## 先手工运行

从 Toolkit 根目录按上游指南建立 `.venv`，安装 `requirements-dap-catalog.txt`，复制对应数据库的示例 YAML。下例配置名为 `sales`。在当前终端通过密钥管理器提供配置引用的环境变量。勿在命令行中写入口令。

```sh
.venv/bin/python -B -m tools.integrations.sync_dap_catalog --config /etc/dap-catalog/sales.yaml check &&
.venv/bin/python -B -m tools.integrations.sync_dap_catalog --config /etc/dap-catalog/sales.yaml preview
```

`check` 实际扫描并检查登录，`preview` 还会检查提交权限。确认范围及计划后运行下列命令。无变更时再次执行应看到 `create=0 update=0`，以及本批已存在的 `unchanged` 数量。每次命令都会重新读取源库，预演不会锁定下一次提交。

```sh
.venv/bin/python -B -m tools.integrations.sync_dap_catalog --config /etc/dap-catalog/sales.yaml sync
```

## 交给 systemd

在使用 systemd 的 Linux 采集机上，将 Toolkit 及虚拟环境放在 `/opt/lakehouse-toolkit`。让专用低权限用户 `dap-sync` 能读取程序、CA 及配置，不允许它修改程序。默认模板禁用家目录访问。配置放在 `/etc/dap-catalog/sales.yaml`，密钥由部署工具写到仅 root 可读的 `/etc/dap-catalog/sales.env`，按 systemd EnvironmentFile 格式每行一个赋值。默认模板用 `DAP_USERNAME`、`DAP_PASSWORD` 以及当前源库对应的 `DAP_SOURCE_PG_PASSWORD` 或 `DAP_SOURCE_MY_PASSWORD`。不要将凭据提交到仓库。

在本目录安装 [service](dap-catalog-sync@.service) 和 [timer](dap-catalog-sync@.timer)。路径不同请同步调整服务单元。先单次启动，检查返回码、数量和门户详情，再启用定时器。

```sh
sudo install -m 0644 dap-catalog-sync@.service dap-catalog-sync@.timer /etc/systemd/system/
sudo systemctl daemon-reload
unit=dap-catalog-sync@sales
sudo systemctl start "${unit}.service"
sudo journalctl -u "${unit}.service" -n 20 --no-pager
```

```sh
unit=dap-catalog-sync@sales
sudo systemctl enable --now "${unit}.timer"
systemctl list-timers "${unit}.timer"
```

首次在启用约 5 分钟后运行，以后每次结束约 1 小时再运行。同一实例由 systemd 串行执行。不要给同一来源设置多个写入实例，也不要在运行期间另开命令行同步。第二个来源使用独立的实例名、配置和凭据，保持 `source.type/name/namespace/instance` 稳定。在同一终端暂停后续任务用 `sudo systemctl disable --now "${unit}.timer"`，已启动的服务需单独核对状态。

## 同步后核对

- 对照 [元数据契约](../../../docs/metadata-ingestion.md)，使用返回的 `assetId` 和字段 ID 复查。重复同步或修改源注释不会重建未改名字段的身份，门户维护的中文名和业务口径应保留。重命名字段会产生新 ID，须复核旧指标引用。
- 提交某张表的 `fields` 表示完整清单。缺失字段会软删除，空数组会清空全部有效字段。权限裁剪、采集不全时停止发布，不要把 partial 补成空数组。源库整表消失时，本次扫描不会自动删除门户里的表。先核实来源、权限、完整范围及实际删除记录，再由有权限的维护者核对稳定 ID 和依赖并单独处理。未处置前旧表仍可被目录查询和索引。
- 监控服务退出状态和采集数。服务失败不会立即自动重试，定时器仍会安排下一轮。遇到异常缩量、超时、401/403、部分结果或不确定的提交状态，先暂停定时器，核对门户当前数据和权限，再重新预演。未确认前不要发布新索引。
- 可选的 RAG 由独立受信发布任务管理。只在同步成功并核对覆盖后，用新授权快照执行 [External 核验、重建与发布](../../../DEPLOYMENT.md#external-运行索引核验与旧配置迁移)，确认当前权限、实际代次及清单一致。失败、撤权或内容过期时暂停外部召回；不得用旧候选替代当前事实。上面的单元仅同步门户目录，不持有索引发布凭据。本例的 PostgreSQL / MySQL 是被采集的源库。门户的 v1 表字段快照支持文件型 SQLite 和显式登记的直连 PostgreSQL 主库，指标快照仍限文件型 SQLite。主库重启或迁移后先重新核实实例指纹和授权。详见[快照契约](../../../docs/catalog-snapshot.md#一致性资源与数据库支持)。
