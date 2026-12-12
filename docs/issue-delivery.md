# Issue 交付核验

维护者用 [issue_delivery.py](../scripts/issue_delivery.py) 核对每个交付项的来源和当前行为。工具只读取本地 Git 对象和 GitHub 公共 API，输出 JSON，不运行清单中的命令、不检出 PR 代码、不采纳评论中的审批，也不会修改 Issue、分支或工作流。退出码 0 且 `decision` 为 `GO` 时，维护者可按下方流程关闭 Issue。

## 准备清单

使用 Python 3.11+、Git 2.42+、已登录 github.com 的 GitHub CLI 和本仓完整克隆。维护者使用具有 `maintain` 或 `admin` 角色的个人账号。验收前只在干净、可信的主干工作目录中操作。将清单、预览和收据保存在仓外。

```bash
git fetch --no-tags origin main
git switch --detach origin/main
git rev-parse HEAD
gh api user --jq .login
gh run list --repo 0verme/data-asset-portal-community --workflow ci.yml --event push --branch main --commit "$(git rev-parse HEAD)"
```

下例用历史 PR 演示字段。示例中的主干已经过期，账号为占位符，不能签发当前收据。实际使用时核对 Issue 的原始承诺和补充讨论，按能力逐项列出所有交付，替换为当前验收提交、对应的成功运行、尝试轮次和登录账号。工具无法从自由文本判断遗漏的承诺，清单完整性由签署人核对。

```json
{
  "issue": 840,
  "main_sha": "1f3d29875daccbebfcbcced8b754d72d67dc110d",
  "run_id": 48783755976,
  "attempt": 1,
  "approver": "example-maintainer",
  "items": [{
    "id": "portal",
    "capability": "切换语言时保留门户的搜索状态",
    "source": {
      "number": 891,
      "base_ref": "main",
      "base_sha": "bfbcccb8ba0064a6c45893b3e083a7eeb9d68856",
      "head_sha": "ebf200155444d5f73d2a0b4a8c6c516c5c418829"
    },
    "carrier": {
      "number": 891,
      "base_ref": "main",
      "base_sha": "bfbcccb8ba0064a6c45893b3e083a7eeb9d68856",
      "head_sha": "ebf200155444d5f73d2a0b4a8c6c516c5c418829"
    },
    "proof": "direct",
    "paths": ["README.md", "README.en.md", "docs/", "frontend/"],
    "changes": [],
    "tests": [{
      "job": "Frontend Browser / Lane b",
      "step": "Internationalization language switching and state preservation (Chromium and WebKit)"
    }]
  }]
}
```

每项的 `id` 必须唯一。所有字段必填，拒绝额外字段和重复 JSON 键。整数使用正整数，提交使用完整小写 SHA。用下列只读命令取得 PR 冻结信息、真实集成提交和成功的领域测试步骤。

```bash
repo=0verme/data-asset-portal-community
gh api "repos/$repo/pulls/891" --jq '{number, base_ref:.base.ref, base_sha:.base.sha, head_sha:.head.sha, merged_at, merge_commit_sha}'
gh api "repos/$repo/actions/runs/48783755976/attempts/1/jobs?per_page=100" --paginate --jq '.jobs[] | {name,steps:[.steps[] | select(.conclusion=="success") | .name]}'
```

- `source` 固定原始 PR 的目标分支、基线和承诺交付的末端提交。每层堆叠均单独登记。当前版本支持本仓分支。已删除分支的对象若不在本地，可用 `git fetch --no-tags --no-write-fetch-head origin refs/pull/891/head` 获取对应 PR head 并核对 SHA。
- `carrier` 固定最终承载该能力的 PR。它必须真正合入本仓 main，实际集成点在验收提交的第一父历史上。评审期间主干可能前进（例如 #869、#875），GitHub 记录的冻结 base 必须等于集成第一父提交，或在同一第一父链上更早。收据另记真实的 `integration_parent`，所有集成差异都以它为准。仅关闭或合入父分支的原始 PR 可作为来源，不能作为最终交付。
- `paths` 为集成时实际变更的仓内路径，目录包含其全部下级，按字面值解释。建议精确列出文件，目录范围越大，需要复查的变更越多。
- `direct` 要求来源末端是最终合并第二父提交或其祖先。`patch` 适用于 squash、cherry-pick 或由另一个 PR 携带的等价改动。两者都从来源 PR 的唯一 merge base 计算完整变更，逐文件比较集成第一父提交前后的 Git Blob ID 和文件模式，覆盖二进制、增删和移动。不会仅凭 patch-id 放行。上下文不同、同文件合并其他修改或重写时，转人工复核。
- `replacement` 用于已复核的替代实现。分别记录原始和替代 PR，列出替代实现实际修改的路径及验证对应能力的步骤。一个能力由多次交付实现时拆成多项。维护者通过清单摘要逐项确认行为等价，工具不推断代码语义。
- `changes` 列出从集成之后至验收提交、触及范围的每个第一父提交 SHA，按新到旧排列。初始可填空数组，在预览中读取实际列表并逐条复核。静默撤销、改名或移动导致路径恢复至集成前时，改用新承载 PR 和能力证据。撤销后重新应用也必须记录两次变更。
- `tests` 对应同一次 main push CI 中实际执行成功的任务和步骤。每项至少一个，逐项确认测试覆盖与结果。不要填写安装、上传或跳过的步骤。只支持当前 `CI` 工作流中可定位的验收步骤。仅在本地验证的能力暂不放行。

## 复核和签署

```bash
python scripts/issue_delivery.py ../delivery.json > ../preview.json
cat ../preview.json
```

预览返回非零。先处理 `unverified`（无法核实）、`partial`（覆盖不全）和 `reverted`（已撤销）。各项仅剩待确认时，逐项审阅声明、路径、变更、测试及其对应能力，确认预览里的 `manifest_sha256` 与审阅的文件一致。将刚审阅的摘要作为参数再次执行。不要将未审阅清单的摘要自动送入批准命令。

```bash
python scripts/issue_delivery.py ../delivery.json --approve '<已审阅的完整 SHA-256>' > ../receipt.json
```

批准绑定整份清单的原始字节。摘要用于避免审阅后替换清单，身份来自当前 GitHub CLI 账号的 API 复核。JSON 是可复查的记录，离线文件本身不具有签名效力。核验会重新读取主干和 PR。CI 必须为本仓 `.github/workflows/ci.yml`（工作流 ID 335422493）对精确 SHA 的 main push，最新尝试必须成功，且同一轮完整包含以下七项成功检查。

- Repository Guard
- Backend / Python 3.11
- Backend / Python 3.13
- PostgreSQL Integration
- Frontend / Node 22
- Frontend / Node 24
- Community Migration (SQLite)

只重跑失败作业而缺少完整检查时，需要完整重跑。API 不可读、身份不符、主干漂移和缺失记录均阻断结项。仅当所有项均为 `delivered` 且最后一次读取 main 未变化，才输出 `GO`。保存清单和收据，关闭前再次执行验证，核对主干未前进，记录可复查的主干 SHA、运行、步骤和交付结论。若 main 已变，按新提交复验。

## 回放

Repository Guard 通过现有 `scripts/ci_docs_only.py check-docs` 在文档及完整路径运行离线测试。浅克隆使用冻结的 PR 事实和临时 Git 仓库，不依赖网络或凭据。完整历史回放还要使用真实 Git 对象，在具有完整 main 的克隆中执行下列命令。

```bash
python -m unittest backend.tests.test_issue_delivery
git fetch --no-tags --no-write-fetch-head origin \
  refs/heads/feat/issue-562-i18n-phase0 refs/heads/feat/issue-562-i18n-phase1 \
  refs/heads/feat/issue-562-i18n-phase2 refs/pull/567/head refs/pull/787/head
python scripts/replay_issue_delivery.py
```

[历史夹具](../backend/tests/fixtures/issue_delivery_history.json) 固定了 PR 的基线、head、合并时间和集成 SHA。若引用已移动或删除，使用包含这些 SHA 的完整 Git 对象备份。回放检查 #562 两个主干快照、#564 的 squash 树和 #787 经 #785 交付的等价补丁。回放成功代表复现了历史预期，不产生当前结项许可。
