# Public Demo reset on the showcase host

The host-local 04:00 reset and 05:00 update remain the entry points. Both use
the existing exclusive lock on the same file. Keep that file in place during
operation so both jobs continue to lock the same inode.

## SQLite 指标身份保护

在共用部署锁下同步更新 `reset-sqlite.py`、`update-rollback.sh`、`update-sqlite.py`、`registered_sqlite.py` 和 `sqlite_maintenance.py`，包括仓库外固定的辅助脚本副本。已有普通演示库无需迁移。**未登记的普通库**在 04:00 全量重置与 05:00 升级的自动回退中都可能更换数据库文件。停服前核对 `metric_identity_dir` 和 SQLite 中的指标身份对象，停服后复核备份，换库前还要检查当前库。即使移除了配置、登记只在 WAL 中或仅剩部分登记对象，仍会拒绝操作。`NO_UPDATE` 保留原调度及退出分支。已登记的固定演示库在退出前还须检查部署版本与身份。

遇到 `inode-bound metric catalogs` 时按以下步骤处理。

1. 暂停两项任务，保留现场数据库、备份、控制目录及部署标记。禁止按下文普通演示库的手工换库方法恢复。若在回退时触发保护，保持停止写入，核对失败阶段和服务状态。
2. 按[指标身份登记和恢复](../../docs/configuration.md#指标身份登记和恢复)核实文件、账本、资产历史及治理绑定。仅在满足恢复条件时执行同代原位恢复。保留所有退役记录，禁止回放控制目录。
3. 若要全量重新生成演示数据，使用隔离文件和新的目录身份，重新登记并审批投影、主体、用途及发布回执。重新核验索引来源、权限和实际查询后才开放对应服务。已登记的库继续使用专用维护流程，切勿恢复普通换库任务。

### 合成演示初始化

仅用于[维护者已确认的公开合成目录](../../docs/adr/004-standard-demo-indicators.md)。真实数据、其他数据库及原独立评审登记不使用此命令。维护入口在原部署锁内运行，复用原服务用户、Python 环境、profile 与已保存的 External 设置。先确认既有快照客户端、受信目标、服务版本、恢复点和空闲维护窗口。

1. 在隔离副本核对当前发布种子、登记来源、[属性依赖](../../demo/indicator-dependencies.json)及目标账号的有效权限。先运行下列 `plan`。检查输出实体数与授权意图，已有目录不得以新身份覆盖。计划只读，不授予权限。
2. 确保在册维护脚本及回退辅助程序已部署。排空写入，停服务，保留数据库、配置及凭据的受保护恢复点。准备两个不同的持久私有目录，分别配置 `metric_identity_dir` 和 `DAP_INDICATOR_SEARCH_DIR`。按[私有文件规范](../../docs/configuration.md#受信指标检索)安全提供独立的 `service.token` 和三种证书。使用原来的表字段证书和账号。指标导出和在线回查各用专用客户端叶证书，私钥不得交付给门户。
3. 首次执行 `setup`。程序校验并原位登记稳定身份，生成投影，仅在授权历史为空且初次登记仍未完成时按受管输入授权。审计主体为 `deployment/<决定编号>`。中断后用相同输入重试，不改标记。若文件身份、证据或序号不连续，停止并核实现场。授权已撤销时从管理界面核对和决定，重复初始化不会重新授予。
4. 让专用监听的 `--typed-indicator-policy` 指向登记目录下的 `projection.json`，启动兼容服务。使用[标准流程](../../docs/catalog-snapshot.md#导出与发布)构建、验证、提交和加载首代，核对授权版本、活动代次、数量、真实业务引用与普通问答。初始化命令本身只负责门户侧登记，成功不代表远端已发布。
5. 需要时执行 `refresh`，配合服务端按需更新。仅登记内容改变且身份、来源、依赖和授权范围一致时更新投影版本。发生实质范围变化时拒绝自动扩权。门户侧 `NO_CHANGE` 还需验证远端服务所用代次及模型。两端均一致则不重建、不重启。保留仍合法的已发布版本。撤权或无法核实旧代时拒绝检索。日常定时任务不调用构建命令。

受管调用从标准输入读取一个最多 16 KiB 的 JSON 对象。根字段为 `deployment`（[演示登记字段](../../docs/configuration.md#受信指标检索)）、`users`（1 至 32 个已确认的登录账号）及 `purposes`（`ask` 与 `development` 的非空子集）。三个命令分别用于预检、首次安装和后续同步。输入由运维入口从受信配置与实际证书、模型清单生成，不携带密钥或回执。

```sh
python -m deploy.demo.indicator_setup plan --database "$DATABASE" < "$DECISION_FILE"
python -m deploy.demo.indicator_setup setup --database "$DATABASE" < "$DECISION_FILE"
python -m deploy.demo.indicator_setup refresh --database "$DATABASE" < "$DECISION_FILE"
```

成功输出状态与核验结果。退出码 3 表示条件不满足。数据或来源变化时先核对发布包及实际目录。身份不一致时遵循上方身份保护流程。目标或授权异常时检查服务绑定和当前授权历史，保留现场。

### 已登记的固定演示库

保留现有定时入口和锁，在隔离环境先演练。适用范围仅为使用当前仓库固定样例的 `public_demo` 文件型 SQLite。普通库、企业部署及其他方言均不使用此流程。下文涉及全量换库、从备份文件替换原库、重建账户和重写配置的步骤仅适用于未登记的普通演示库。

核验时使用与库修订匹配的包和既有 profile 执行[在线结构核验](../../backend/schema/README.md)。`verify` 识别当前版本已发布的完整身份登记，只验证结构与登记锚点。相应模式的部署授权、投影复核、同版本限制和原位保护仍须单独满足。若旧包在预检时报告额外身份表，保持停止，按在册库维护流程核对受审版本。不得跳过旧版预检、移除登记或改用普通换库流程。

1. 核实上述演示登记或原独立评审流程的 `reviewed-admission.json`，二者互斥。核实同目录下的 `projection.json`。调度脚本不生成评审记录，不授予业务权限。按[身份登记说明](../../docs/configuration.md#指标身份登记和恢复)核实 `metric_identity_dir`、原文件及私有控制目录。不得从另一个库复制标记或重签原 UUID。
2. 停服前及重置事务内复核私有文件属主和权限、登记目录、设备和 inode、指标代次与 DDL、存续 UUID、退役标记、构建主体和真实读取权限。逐项比对固定种子的编码、名称、定义、登记公式、口径、登记来源和已核准依赖的归属。表字段不得借此获得独立搜索授权。撤权、复用主键、改变来源、缺少凭据或残缺登记均应先查明原因。身份检查不会签发快照、构建向量或重发索引。
3. 04:00 停服后通过 SQLite Backup API 保留可独立核验的副本。以 `--check` 核对运维基线，不回放旧设置或重建用户。用原库写锁和单个事务重置账号活动、词根、报表、API、下游推送及上游映射样例。整组保留具有登记触发器、治理关联或映射引用的数据。保留所有目录表字段、指标及其来源、账号和权限、加密设置、计费、日志、登记、退役和治理历史。保持主机根密钥不变。冒烟失败后仅在本轮写入的数据仍完全一致时用已核实备份撤销相应行，其他表和控制目录不回滚。若发现并发修改，保持停服并核对现场与备份。恢复成功后原作业仍报告失败。
4. 05:00 沿用外部固定的辅助脚本及受审运行环境。在册库只接受新旧 Alembic 版本相同的代码升级。保持写入门禁，停服后备份，在候选启动和放开写入前分别核验登记证明与物理文件状态。失败后只在原库未变时退回原代码、运行环境和前端。若发现物理变化、权限漂移或回执异常，保留数据库和检查点，暂停发布并核对原因。跨版本迁移需单独评审并演练原位迁移与恢复，不允许改用普通换库流程。
5. 核对实际版本、登录身份、权限、索引来源、代次及服务状态。单独记录未执行的远端核验。`NO_UPDATE`、本地身份复核或恢复服务成功都不能证明指标检索和问答可用。若身份连续性无法证明，停用受影响的索引并保留退役记录，在隔离副本确认后按新目录办理登记和授权。

### 一次性核验已登记演示库从 0036 原位升级到 0039

[迁移核验工具](registered-0039.py)只用于已批准的单次停写窗口。适用条件为标准合成演示模式、已有有效发布、SQLite 使用 DELETE 日志、静态来源对账尚无记录。它不选择版本、不运行 DDL、不签发审批或改写登记。日常更新继续要求同一修订。不要把此工具接入定时任务、添加跳过版本检查的开关或更改旧检查点。

1. 分别固定已部署和待部署的完整提交、构建来源、审阅结果和可用恢复点。先在隔离库用相同版本演练[迁移与兼容恢复](../../DEPLOYMENT.md#5-database-migration)及中断续接。将核验工具与同版 `update-sqlite.py`、`sqlite_maintenance.py`、`registered_sqlite.py` 一起在可变检出目录外保管。仅由受信任的维护进程调用。
2. 取得原有独占锁并将文件描述符 9 传给子进程。核验旧应用、前端、发布身份、配置、数据库和 `0036_lineage_clock`。排空请求和其他写入者，留存独立的受限备份。沿用现有检查点、`pending` 互锁、停服、`capture` 和 `freeze` 过程。核验原库绑定，禁止将备份登记为活动数据库。
3. 保持停写，按原入口校验候选代码、依赖、前端构建与配置。使用候选版本的工作目录、解释器和明确的 `public_demo` 配置。每步单独确认成功。以下变量由受管进程传入，分别指向可信核验工具、共享锁、在册原库、本次专用检查点与原运维目录。每一步都从候选工作目录和运维目录重新计算当前生效的数据库配置路径与内容、登记证明、`backend/.env.local` 和 `personal-overrides.json` 的指纹，与停写时的完整记录逐字节比对。任一变化均须保持门禁并检查现场。

```bash
"$PY" "$WITNESS" prepare --lock "$LOCK_FILE" --database "$DB_FILE" --state "$DEMO_STATE" --ops-dir "$OPS_DIR"
```

4. `prepare` 绑定原始备份、配置指纹、登记、门禁及互锁，要求 `status` 为 0036 且 `plan` 依次为 0037、0038、0039。此后按部署手册使用现有迁移 CLI 在原文件执行 `apply`、`verify`，再执行 `apply`、`verify` 和 `plan`，确认没有待办。通过后在服务启动前封存迁移后的独立文件指纹。

```bash
"$PY" "$WITNESS" seal --lock "$LOCK_FILE" --database "$DB_FILE" --state "$DEMO_STATE" --ops-dir "$OPS_DIR"
```

5. `seal` 要求通过 0039 结构核验，只允许新增三个空目录表和两个索引。除迁移账本外，原有记录含行号、配置、权限、身份和审核历史均须与原备份一致。保持写入门禁，启动候选服务，检查冻结响应、前端、实际版本和静态资源，再执行只读复验。

```bash
"$PY" "$WITNESS" check --lock "$LOCK_FILE" --database "$DB_FILE" --state "$DEMO_STATE" --ops-dir "$OPS_DIR"
```

6. 所有核验通过后，受管进程才可执行以下提交操作。`clear` 复查原始及候选两份证明，然后解除本次写入门禁。按原流程完成作业互锁，再复核真实检索、权限、引用及无变化路径。

```bash
"$PY" "$WITNESS" clear --lock "$LOCK_FILE" --database "$DB_FILE" --state "$DEMO_STATE" --ops-dir "$OPS_DIR"
```

**中断与回退**　任何一步失败都停止切换。迁移前只有旧库、配置和登记未变且原检查通过时，才可按原流程恢复原代码与前端。开始执行 DDL 后禁止自动降级、换库或重新捕获基线。保留门禁、检查点、原运行环境和互锁，在相同锁下对照原始备份、实际对象和迁移账本。仅在确认已提交的 0037 或 0038 与预演相符且无额外写入时，按原目标的剩余计划向前续接。已封存时只用 `check` 复核，修复候选应用后重试启动及发布，不覆盖证明。若解除门禁后的持久化结果不明，按已有写入处理，保留互锁并人工对账。任何身份、授权或内容漂移都须另行核实。后续修订不能沿用此操作。

## Prepare the host-local scripts

Use a reviewed checkout containing #600 and this change. Record the current
checkout revision, service state and script/helper versions. Save copies of the
host-local scripts and helper for rollback. Keep paths, config and output from
these checks on the host.

1. Confirm that the service's effective `ASSET_DB_PROFILE` is `public_demo`
   and its actual provider and database file agree with the reset job's
   effective config. Use the daemon's runtime settings and DAP's database
   resolver. The file must be the independently verified canonical absolute
   Demo database and a regular, singly linked file. Keep the database, config,
   helper and backup directories writable only by trusted deployment users.
   The reset assumes the stopped Demo service is the database writer.
2. Confirm the existing backup directory is writable by the Cron user and has
   space for the snapshot and rebuild. Confirm that user can preserve the
   database ownership and mode on a replacement file and can stop/start the
   service using the existing passwordless systemctl commands.
3. Keep the override file beside the existing host-local helper, or pass its
   absolute path explicitly. The tracked restore command still accepts an
   unversioned RAG-only file. Stage the 05:00 invocation changes below before
   linking the host-local helper to this release.
4. In the host-local 04:00 script, move the existing local/public probes,
   read-only endpoint checks and login smoke into a `smoke_checks` function.
   Remove the old preflight, backup/prune, database removal, migration, seed,
   service control and rollback blocks. Keep the existing lock acquisition
   and log destination. Dispatch the smoke case before opening the lock.
   The existing `DB_FILE` supplies the explicit authorization below. Keep it
   independently configured from the runtime database YAML.

   ```bash
   if [ "${1:-}" = "--smoke" ]; then
     smoke_checks
     exit
   fi

   # Existing exec 9 and flock block goes here.
   exec "$PY" "$REPO/deploy/demo/reset-sqlite.py" \
     --authorized-database "$DB_FILE" \
     --backup-dir "$BACKUP_DIR" \
     --overrides "$OPS_DIR/personal-overrides.json" \
     --prepare-security "$OPS_DIR/prepare-demo-security.sh" \
     -- "$0" --smoke >>"$LOG_FILE" 2>&1
   ```

   The helper requires the inherited lock on descriptor 9. It validates the
   target before stopping the service and again before replacing it, migrating,
   seeding and applying the operational baseline. It stops writes, takes a standalone
   SQLite Backup API snapshot, verifies integrity and rebuilds at the existing
   path with its original ownership and mode. The latest seven backups keep
   the existing database basename and
   timestamp naming convention. If a rebuild or probe fails, the helper
   stops the service before restoring the verified snapshot and clearing
   sidecars belonging to the failed rebuild. The job still reports failure
   after a successful recovery.

5. Move the existing trusted account/RBAC provisioning into a host-local
   executable such as `prepare-demo-security.sh` and pass it as shown above.
   Test it against the rebuilt database with the service stopped. The launcher
   passes the same `ASSET_DB_PROFILE` and `ASSET_DB_CONFIG_PATH` used for seed.
   The standard business seed runs without its local Community administrator.
   The hook must complete before the service starts. A failed hook rolls back
   the reset. Keep required account secrets with the deployment and verify the
   existing public-account permissions and denied weak login in the smoke step.
6. Keep the 05:00 shared lock, Git/deploy flow and health checks. Remove
   `restore_personal_overrides` calls from the update, `NO_UPDATE` and code
   rollback branches. Code upgrades and rollbacks that retain the database
   retain its current configuration. A missing or broken database is an
   initialization/recovery event, with its own backup and explicit restore.

   In `restart_and_verify`, retain the existing stage and success logs. Make
   the restart command and all three service/health conditions fail immediately.

   ```bash
   sudo -n /usr/bin/systemctl restart "$SERVICE" || return 1
   # Keep the existing startup wait and service-state log.
   [ "$active" = "active" ] || return 1
   # Keep the existing stage updates and success logs for each probe.
   probe_json "$HEALTH_LOCAL" || return 1
   probe_json "$HEALTH_PUBLIC" || return 1
   ```

## Release admission

Ordinary builds read the [checkout pin](../../docs/release-versioning.md). A
successful PR build is sufficient for preview. For a Demo promotion use the
Remote candidate from the protected **main push** CI run. Before the 30-day
artifact expiry archive its files, the independent digest from the run
summary, run ID/attempt, exact prepared tag commit and the relevant reviews.
A successful CI job before the workflow finishes cannot authorize deployment.

On a trusted connected release workstation verify the approved full build SHA,
the digest from the selected successful main run and the prepared tag commit
independently of the download. Use a full Git clone with both commits and a
reviewed offline wheelhouse for the target Linux/Python architecture, including
transitive dependencies. In the following example `$bundle` is the unpacked
candidate directory. Run the trusted copy of the tool from the repository root.

```bash
python3 "$tools/delivery.py" admit "$bundle" "$sha" \
  --digest "$ci_digest" --tag-commit "$prepared_commit" \
  --wheels "$wheelhouse" --record "$approvals/$sha.json"
```

This checks the public stable release, tag target, exact-main results, recorded
CI run/attempt, Git history, npm versions, locks, migration head and artifact
digests. Release lookup failure stops admission. Later same-version builds may
descend from the tag. The generated record is an operator approval, with the
CI manifest embedded. It has **no standalone signature**. Transfer it over a
separately controlled channel. Protect its directory, helper and all parent
directories against modification by the download, checkout and service users.
Never derive the trusted digest from the downloaded candidate or accept a
record alongside an untrusted upload.

Install the following outside the checkout under the existing private
`OPS_DIR`, for both the known good and proposed identities.

- `approvals/<full SHA>.json` holds the independently installed, read-only
  approval. The deploy process must not be able to grant its own approvals.
- `deliveries/<full SHA>/` contains `candidate.json`, `backend/build-info.json`
  and the entire Remote `dist/`. Keep the current verified release directory
  too. The offline recovery check can verify that directory directly.
- `wheels/<full SHA>/` contains the approved wheels. Provision Python 3.11+
  with venv and pip support before rehearsal.

Offline verification recomputes the source and artifact digests against that
record. An existing deployment without verifiable provenance needs a separately
reviewed bootstrap. The updater stops before touching it. Do not synthesize a
record for an old tag, override a snapshot mismatch or substitute a newer
build for a missing historical artifact. Reuse the original verified files or
reproduce the recorded digest with the original checkout and toolchain in an
isolated directory first. Leave scheduling and host promotion unchanged until
the bootstrap and isolated rehearsal are approved.

## SQLite checkpoint for the host update

Keep the 05:00 entry point, lock acquisition, branch/clean/fast-forward
preflight, and `NO_UPDATE` exit unchanged. Install the reviewed
`update-rollback.sh`, `update-sqlite.py`, `registered_sqlite.py`, `delivery.py` and `sqlite_maintenance.py` together
in a private, versioned directory **outside** the mutable checkout. An
operator installs them from the reviewed commit under the existing lock;
the rollback helper must remain available even if Git returns to a revision
that predates it. The system Python for checkpoint and restore must be
Python 3.11+. The existing venv is used for runtime config, registered catalog verification and schema checks.

In the host updater, load and check the helper after resolving the two SHAs
under the shared lock but **before** the existing `NO_UPDATE` branch:

```bash
# These paths are independently confirmed on the host, as for reset.
DEMO_HELPERS=...          # The private, reviewed helper directory.
DEMO_CHECKPOINT_DIR=...   # Existing private/writable directory outside the checkout.
DB_FILE=...               # Explicit canonical authorized public_demo SQLite file.
source "$DEMO_HELPERS/update-rollback.sh" || return $?
demo_update_guard || return $?
# Existing NO_UPDATE branch here. Replace the deployment body after it:
demo_update_with_rollback # Last command of main; propagate its exit status.
```

In the host-local reset wrapper, add the following **after** its existing
flock and **before** it executes `reset-sqlite.py`, using the same helper and
checkpoint directories as the update wrapper. This check cannot depend on
files in the mutable checkout, because a rollback can restore old code.

```bash
source "$DEMO_HELPERS/update-rollback.sh" || exit $?
demo_jobs_unblocked || exit $?
```

Keep the `run_migration` and `restart_and_verify` hooks. Remove dependencies
on a mutable checkout dist, a live npm build and network package installation
from these hooks. The helper stages and publishes verified assets itself.
The hooks must return
nonzero immediately when a required operation fails (including an actual
failed restart). The helper uses the existing `REPO`, `PY`, `LOCK_FILE`,
`SERVICE`, `DB_PROFILE`, `OPS_DIR`, `HEALTH_LOCAL`, `PUBLIC_BASE`,
`WEB_RELEASES`, `CURRENT_RELEASE`, `OLD_SHA` and `NEW_SHA` values and the
inherited descriptor 9. Confirm disk space for a SQLite snapshot and a venv
copy, check `bash -n`, and rehearse the assembled wrapper on an isolated
service/DB before switching the existing launcher atomically. No dotenv,
Nginx, systemd or cron command changes are needed for this integration.

Before any stop, the updater validates the old checkout, active frontend
hashes and three served versions. It verifies the candidate from Git objects,
stages a separate source tree, checks both stamps, builds an isolated runtime
from local wheels and checks the schema head. It then rechecks the active
identity, config and schema under the same lock. A failed preflight reports
`UNCHANGED`, returns nonzero and leaves the live service, checkout, venv,
static pointer and DB alone. At cutover, install the verified wheel set in a
fresh final venv and compare its packages with the rehearsal. Keep enough
space for the private staging tree, both runtimes and both DB snapshots.

Normal update stops the sole application DB writer before taking a verified
standalone SQLite snapshot. The candidate runs with a `.deploying` marker
beside the authorized DB. Only the read-only capabilities and version probes
are admitted by the Public Demo ASGI entry point until cutover validation
passes. Do not run other DB or config writers in this interval (including
operators, external jobs, and alternate app instances). The existing trusted
service start-pre account check remains in place. No attempted deployment
reapplies the captured operational baseline; its fingerprint, the dotenv
and the effective DB profile fingerprint must still match.

After any migration attempt, even one that did not advance the ledger,
rollback verifies the owned write gate and saved snapshot, preserves a
standalone copy of the failed state, then restores atomically **before**
starting old code. If data or schema changed after the candidate started,
rollback refuses to overwrite it and retains both states for reconciliation.
The original venv and verified frontend release are reused without a build
or package install during recovery. On the first rollout, for an old app
that predates the HTTP fence, finish and validate the local data, runtime and
asset restore before removing the marker and starting it. If its network
checks fail, stop it and preserve the now-authoritative live DB; never replay
the pre-update snapshot after starting an unfenced service.
After a verified rollback, retain the pre-update and failed-state DB copies
in the logged private `incident.update.*` directory for reconciliation. Apply
the host's restricted retention policy and never upload these files to CI.
`ROLLBACK_SUCCEEDED` keeps the original
nonzero deployment exit; `ROLLBACK_FAILED` retains the checkpoint and
returns 3. If marker removal is not durably confirmed, report
`COMMIT_UNCERTAIN`, keep the checkpoint and do not auto-restore over a
potentially writable DB. A durable `pending` (or `finishing` during
cleanup) interlock in the private checkpoint directory blocks both host
jobs even if the HTTP marker is gone.
Do not remove either interlock until the service, snapshot and ledger have
been reconciled. Reset also refuses to run while `.deploying` exists. Keep both jobs paused at initial cutover until
a manual update through the existing entry point and the failure rehearsal
are accepted.

## Release and rollback

Apply host changes only after approval. Use the existing shared lock for the
script/helper switch. Check both scripts with `bash -n`, verify the inherited
lock, helper target and runtime database, then let the scheduled jobs run.
Check the 04:00 log for the current seed version in `demo/manifest.json`, a verified backup, restored service and
`RESET_END: PASS`. After 05:00, check the update outcome, helper target and
service health. The trusted local baseline supplies approved operational settings during the reset.

If the scheduled reset fails before replacement, the current database stays
in place. If it fails after replacement, check `ROLLBACK` and
`SERVICE_RECOVERY` before taking further action. For manual recovery after a
failed rollback or forced termination, hold the shared lock, confirm the
authorized database path and stop the service. Select a verified standalone
snapshot from the backup directory. Validate a staged copy with SQLite
`PRAGMA integrity_check`, remove the failed database's matching WAL, SHM and
rollback journal while the service is stopped, then atomically replace the
database with the staged copy. Restore its ownership and permissions and
verify service startup and the existing probes. To roll back the script
release, restore the saved host-local scripts and helper together under the
same lock. Keep 04:00 reset disabled if the fallback is the old destructive
script. Keep the 05:00 job paused while restoring a wrapper revision that still invokes configuration restore unconditionally.

## Showcase host cutover and rollback

Run this in an approved maintenance window after the pull request, GitHub CI
and review have been accepted. Operate as the existing `dataasset` user. Use
the Python executable already configured by the deployed wrappers.

1. Pause just the two related cron entries for the first cutover. Confirm
   the current revision, verified SQLite backup and restore procedure. Back
   up the two wrappers, the current restore helper and the old baseline
   privately. Keep the existing lock file inode and the branding upload
   files. Record permissions and ownership locally.
2. Acquire the existing lock with `exec 9>>/var/lock/data-asset-portal.lock`
   followed by `flock -x 9`. Use the approved release SHA, migrate the
   non-sensitive AI preferences into the existing database before removing the
   legacy ENV values. After applying `0033_ai_credentials`, enter the required
   model and RAG credentials in System management → AI management and verify
   each endpoint before publishing the reviewed baseline. The migration never
   reads legacy service keys. A new model configuration stays disabled until
   a matching key has been saved and an administrator enables it. Under an already
   held lock, run the Python commands below directly. Exit the shell to
   release the lock before asking cron or a wrapper to acquire it again.

   ```bash
   cd /opt/data-asset-portal
   REVIEWED_SHA=REPLACE_WITH_APPROVED_COMMIT_SHA
   git fetch origin main
   git merge --ff-only "$REVIEWED_SHA"
   "$PY" backend/scripts/migrate_ai_llm_env.py --profile public_demo
   "$PY" backend/scripts/migrate_ai_llm_env.py --profile public_demo --apply
   "$PY" backend/scripts/migrate_ai_llm_env.py --profile public_demo --verify
   ```

   Use the normal stop/drain and migration sequence from the
   [upgrade instructions](../../docs/configuration.md#upgrade-from-legacy-ai-environment-settings).
   Manage `backend/.env.local` using the
   [sanitized host template](backend.env.local.example) and retain any verified
   deployment-only options required by the host. Remove legacy values
   from every injection layer after verification. Use the export commands in
   the next section without a nested `flock` during this locked cutover.
3. Stage both host wrapper edits and the account/RBAC hook in a private
   directory. Check each with `bash -n`. Review the existing normal update,
   no-update, rollback and reset paths. In the existing update function,
   keep the no-update branch equivalent to the following and keep normal
   deployment and its health checks directly below it.

   ```bash
   if [ "$current_sha" = "$target_sha" ]; then
     log "NO_UPDATE"
     exit 0
   fi
   ```

   Match the two variable names to the existing script. Switch the staged
   wrappers together. Verify the reset authorization, security hook and
   existing smoke behavior on a private copy. Restart with the existing
   service command only after maintenance approval and verify health on
   the existing loopback and HTTPS probes. Resume the two cron entries and
   inspect the first logs at 04:00 and 05:00.
4. For code rollback, pause both jobs and acquire the same lock. Restore the
   previous wrappers and helper, checkout the recorded prior SHA and restore
   the old ENV and RAG-only baseline if that version requires them. Keep
   the new JSON and saved database configuration for a later retry. Restore
   the old database file only for a failed DB recovery, following the
   standalone snapshot procedure above and reconciling current-day usage.
   Verify service health, login and permissions before resuming jobs. Keep
   the legacy destructive reset paused if its security and baseline behavior
   have not been verified.

## Operational baseline

| Event | Configuration action |
| --- | --- |
| First initialization | Apply migrations and standard business seed. Provision the reviewed security setup and explicitly restore a reviewed baseline before exposure. |
| 04:00 full reset | Back up and verify SQLite, rebuild, carry forward the current Shanghai business-day global AI usage and encrypted provider credentials, restore the JSON baseline, provision security and run smoke checks. |
| Regular code update | Apply ordinary deployment and compatible migrations to the current DB. |
| 05:00 NO_UPDATE | Release the shared lock after the normal check. |
| Explicit restore | A trusted operator runs the restore command under the existing shared lock. |

For the showcase host, run the following from the existing deployment shell
as its operations user after maintenance approval. `PY` is the interpreter
in the systemd unit and cron launcher. Confirm both launchers use the same
environment as the unit before continuing. Set shell variables locally
from the deployed paths, and keep preview output in a private directory.

```bash
cd /opt/data-asset-portal
OPS_DIR=/opt/data-asset-portal-ops
DB_FILE=/opt/data-asset-portal/instance/data-overme.sqlite
LOCK_FILE=/var/lock/data-asset-portal.lock
BASELINE="$OPS_DIR/personal-overrides.json"
umask 077
preview=$(mktemp "$OPS_DIR/.overrides-preview.XXXXXX")
flock -x "$LOCK_FILE" "$PY" deploy/demo/export-personal-overrides.py \
  --authorized-database "$DB_FILE" >"$preview"
```

The JSON baseline cannot supply, replace or remove service credentials.
The reset copies encrypted values directly from the verified backup of this
same database. They work only for their original endpoint with the same
`APP_SECRET_KEY`. Keep this application secret stable across API, worker and
maintenance processes. To use a new endpoint or switch to a new application
secret, enter the matching provider credentials in AI management and verify
the baseline again before resuming scheduled resets. A missing credential
blocks the restore of an enabled service that needs it.

Review the complete preview locally against the intended settings. The JSON
includes public text and endpoint addresses. Review URLs and free-text fields
for embedded credentials. The CLI excludes the actual secret fields, AI
usage, provider status, role assignments and operation logs. Confirm
uploaded branding files are present, back up `uploads/branding/` separately
from SQLite and keep it across code deployments. This directory is relative
to the systemd working directory.

```bash
reviewed=$(sha256sum "$preview" | awk '{print $1}')
flock -x "$LOCK_FILE" "$PY" deploy/demo/export-personal-overrides.py \
  --authorized-database "$DB_FILE" --write "$BASELINE" --reviewed-sha256 "$reviewed"
flock -x "$LOCK_FILE" "$PY" deploy/demo/restore-personal-overrides.py \
  --authorized-database "$DB_FILE" --overrides "$BASELINE" --check
rm -f -- "$preview"
```

If the actual configuration changed after review, the publish command refuses
the digest. Preview and review again. After an approved write the prior file
is retained next to the baseline as a timestamped `.bak`. A new file starts
with mode 0600. Existing owner, group and restricted permissions are retained.
To explicitly apply the baseline, run the same restore command without
`--check`. Plan for a maintenance window if other administrators are editing
the same settings. Reapplying matching settings creates no additional
configuration rows or successful write audit entries.

[Sanitized schema v1 template](personal-overrides.example.json). Omitted groups
and object fields preserve current values. A supplied `homepage.items` array
is the complete recommendation collection, including disabled entries and
their order. An empty array clears that collection. A supplied `homepage.groups`
array sets the order and visibility of all three groups. Include these settings
when exporting and reviewing a baseline that should reproduce the homepage.
Schema v1 baselines with only `homepage.items` remain valid. Omitted fields retain
their current value when applying in place, or their default when rebuilding
the demo database. Ordinary releases and `NO_UPDATE` keep the database settings.
Brand text and image references
use the management contract. Choose `local` or `external` for new retrieval
settings. An older `hybrid` baseline requires index proof and targets Local
when disabled or External when enabled. Complete the online verification in
the management console before saving an enabled legacy row as External.
See the [migration and rollback guide](../../DEPLOYMENT.md#external-运行索引核验与旧配置迁移).
AI `dailyLimit: null` follows the management no-op
contract. Omit optional values to leave them alone. For recovery from an
incompatible baseline, retain the failing file for private diagnosis and
replace it under the lock with the verified previous baseline. If rolling
back to the old helper, use its separate RAG-only file and keep the extended
baseline for the next upgrade.

### Retail lineage and governance

The public reset and Community SQLite launcher publish the V5 snapshot and the
reviewed reconciliation, audit, and ALL_PROGRAMS coverage packages together.
The coverage fixture observes seven programs independently of the retail graph.
The other coverage examples describe separate test situations in the same scope.

For an existing public Demo, hold the reset/update lock, verify the live profile
and canonical database path, and take a verified SQLite backup. Rehearse on a
private copy with a separate profile configuration. Use the deployment Python,
the verified ASSET_DB_CONFIG_PATH, and ASSET_DB_PROFILE=public_demo to run
`python demo/seed_sqlite.py --upgrade-lineage --database <canonical-path>`.
This checks retail asset identities and the current snapshot, completes missing V5 fields only on matching unbound retail tables, then publishes
the graph and governance packages. A conflict rolls back the entire transaction.
After upgrading the catalog compare the LanceDB documents with the live table and
field metadata. Rebuild through dap-rag only when the indexed catalog differs,
retain the previous generation and verify readiness after restarting the service. A full seed also validates indicator definitions and may refuse
older definitions. Preserve those settings during a lineage-only upgrade.

## Isolated acceptance record

The P4 checkout started at `e09fdbc2882e23cacff3ad60ff284506b1d17a9e`.
An isolated Remote Vite browser and real FastAPI on loopback used migrated
SQLite with Community V5 data. The operator used the management forms to
save both AI switches, model and quota, the RAG mode and limits, bilingual
branding, home and login text, both brand assets, the theme and footer policy,
and two recommendations. The protected RAG API set the compatibility
strategy field displayed read-only in the current admin panel.

The CLI published a reviewed snapshot and retained the previous file with
mode 0640. The reset driver was run twice. A local service shim stopped
and restarted actual Uvicorn while the migration, seed, restore, identity
provisioning and smoke commands ran normally. SQLite integrity, standard
business data, unique config records, login, RBAC, current-day AI quota,
both uploaded image references and the post-restart public UI were verified.
An unreviewed recommendation change and temporary business test data did
not survive the reset. The rollback path was exercised by a failing smoke
and by configuration-validation failures. Script unit coverage includes
WAL snapshots, lock contention, restart recovery and legacy RAG compatibility.

The legacy CLI previewed and imported all seven fields into a second
isolated SQLite database, then verified a repeat run as up to date.
A fresh two-worker API start after removing the legacy assignments kept
the DB settings. Restart with and without emergency override verified
both dispatch policies. Independent spawn, hot saves, damaged configuration
and saved false are covered by the AI backend tests. The live test used
a loopback placeholder Provider address. It made no paid model calls.

The host-specific cron wrappers, systemd identity hook, public HTTPS and
production deployment remain unverified until the maintenance cutover.
