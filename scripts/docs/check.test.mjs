import assert from "node:assert/strict";
import test from "node:test";
import { checkDocs } from "./check.mjs";

function check(contents, baseline) {
  const files = new Map(Object.entries(contents));
  return checkDocs(files, file => contents[file], baseline && new Map(baseline));
}

test("resolves Markdown, reference, escaped, duplicate and explicit anchors offline", () => {
  const result = check({
    "README.md": [
      "[标题](docs/guide%20one.md?mode=remote#%E4%BD%BF%E7%94%A8-setup)",
      "[第二节][duplicate]",
      "[explicit](docs/guide%20one.md#stable)",
      "[directory](docs/#directory-guide)",
      "[offsite](https://example.test/missing#external)",
      "[Setext](#multi-line-heading)",
      '<a href="  docs/guide%20one.md#stable  ">HTML whitespace</a>',
      "",
      "Multi-line",
      "heading",
      "-------",
      "`[literal](not-a-link.md)`",
      "",
      "~~~text",
      "[example](not-a-link.md#example)",
      "~~~",
      "",
      "[duplicate]: <docs/guide one.md#使用-setup-1> \"Heading\"",
    ].join("\n"),
    "docs/README.md": "# Directory guide\n",
    "docs/architecture.html": '<a id="overview"></a><a href="#overview">Section</a><a href="#top">Top</a>',
    "docs/guide one.md": "# 使用 `setup`\n\n## 使用 *setup*\n\n<a name='stable'></a>\n",
    "website/index.html": [
      '<a href="https://github.com/0verme/data-asset-portal-community/blob/main/docs/guide%20one.md#stable">Guide</a>',
      '<a href="https://github.com/0verme/data-asset-portal-community/blob/main/docs/guide%20one.md?plain=1#L1-L3">Source lines</a>',
      '<a href="https://github.com/0verme/data-asset-portal-community/blob/main/docs/architecture.html#L1">HTML source</a>',
    ].join(""),
  });
  assert.deepEqual(result, { errors: [], targets: 11 });
});

test("scans unchanged sources when target files or anchors disappear", () => {
  const { errors } = check({
    "README.md": [
      "[deleted](docs/deleted.md)",
      "[renamed heading](docs/guide.md#old-heading)",
      "[bad local](#absent)",
      "[escape](../outside.md)",
      "[absolute](/docs/guide.md)",
      "[missing directory README](docs/#anchor)",
      "<a href='docs/guide.md#bad-html'>broken</a>",
      "",
      "[unused]: docs/missing.md",
    ].join("\n"),
    "docs/guide.md": "# New heading\n",
    "website/en/index.html": [
      '<a href="https://github.com/0verme/data-asset-portal-community/tree/main/docs/missing">Invalid directory</a>',
      '<a href="https://github.com/0verme/data-asset-portal-community/tree/main#absent">Invalid root anchor</a>',
      '<a href="https://raw.githubusercontent.com/0verme/data-asset-portal-community/refs/heads/main/docs/missing.txt">Invalid raw file</a>',
      '<a href="https://github.com/0verme/data-asset-portal-community/blob/main/docs/guide.md?plain=1#L1-L9">Invalid source line</a>',
      '<a href="https://github.com/0verme/data-asset-portal-community/blob/main/script.py#L4">Invalid source line</a>',
    ].join(""),
    "docs/architecture.html": '<a href="#removed">Broken diagram link</a>',
    "script.py": "pass\n",
  });
  assert.equal(errors.length, 14);
  assert.match(errors[0], /missing tracked path: docs\/deleted/);
  assert.match(errors[1], /missing anchor: docs\/guide\.md#old-heading/);
  assert.match(errors[2], /missing anchor: #absent/);
  assert.match(errors[3], /escapes repository root/);
  assert.match(errors[4], /nonportable local path/);
  assert.match(errors[5], /missing document for directory anchor: docs\/#anchor/);
  assert.match(errors[6], /missing anchor: docs\/guide\.md#bad-html/);
  assert.match(errors[7], /missing tracked path: docs\/missing.md/);
  assert.match(errors[8], /website\/en\/index\.html: missing tracked path/);
  assert.match(errors[9], /website\/en\/index\.html: missing anchor/);
  assert.match(errors[10], /website\/en\/index\.html: missing tracked path/);
  assert.match(errors[11], /website\/en\/index\.html: missing source line/);
  assert.match(errors[12], /website\/en\/index\.html: missing source line/);
  assert.match(errors[13], /docs\/architecture\.html: missing anchor/);
});

test("retains historical receipts and test fixtures while rejecting new transient output", () => {
  const { errors } = check({
    "README.md": "![正式截图](docs/images/product.png) ![误提交截图](docs/images/test-failed-1.png)\n\n[unused]: docs/images/orphan.png",
    "docs/evidence/old.json": "{}",
    "docs/evidence/new.json": "{}",
    "docs/evidence/replaced.json": "{new}",
    "docs/evidence/README.md": "# Updated evidence index",
    "docs/evidence/new/README.md": "# A temporary acceptance receipt",
    "docs/ui-evidence/run.webm": "",
    "docs/images/product.png": "",
    "docs/images/walkthrough.png": "",
    "docs/images/architecture.png": "",
    "docs/images/backend.png": "",
    "backend/README.md": "![JDBC installation](../docs/images/backend.png)",
    "docs/architecture.html": '<img src="images/architecture.png">',
    "examples/metadata_ingestion/README.md": "![Guide screenshot](../../docs/images/walkthrough.png)",
    "docs/images/orphan.png": "",
    "backend/tests/fixtures/README.md": "![Fixture-only image](../../../docs/images/orphan.png)",
    "acceptance-notes.md": "![Receipt-only image](docs/images/orphan.png)",
    "docs/serial-closure-2026-10-17.md": "![Receipt-only image](images/orphan.png)",
    "docs/lineage-coverage-acceptance.md": "![Historical image](images/orphan.png)",
    "docs/lineage-review-acceptance.md": "# New one-time receipt",
    "docs/images/trace.zip": "",
    "docs/images/test-failed-1.png": "",
    "error-context.md": "# Playwright error context",
    "acceptance/report.md": "",
    "frontend/test-results/report.md": "",
    "backend/tests/fixtures/contract.json": "{}",
    "backend/tests/fixtures/acceptance/payload.json": "{}",
    "scripts/retail_eval/fixtures/replay.json": "{}",
    "website/evidence/catalog.json": "{}",
  }, [
    ["docs/evidence/old.json", "{}"],
    ["docs/evidence/deleted.json", "{}"],
    ["docs/serial-closure-2026-10-17.md", "![Receipt-only image](images/orphan.png)"],
    ["docs/evidence/replaced.json", "{old}"],
    ["docs/evidence/README.md", "# Evidence index"],
    ["docs/lineage-coverage-acceptance.md", "# Older historical receipt"],
  ]);
  assert.deepEqual(errors.map(error => error.split(":")[0]), [
    "docs/evidence/new.json",
    "docs/evidence/replaced.json",
    "docs/evidence/new/README.md",
    "docs/ui-evidence/run.webm",
    "docs/images/orphan.png",
    "acceptance-notes.md",
    "docs/lineage-coverage-acceptance.md",
    "docs/lineage-review-acceptance.md",
    "docs/images/trace.zip",
    "docs/images/test-failed-1.png",
    "error-context.md",
    "acceptance/report.md",
    "frontend/test-results/report.md",
    "docs/evidence/deleted.json",
  ]);
});

test("checks staged contents even when a working-tree edit hides a broken link", async () => {
  const { execFileSync, spawnSync } = await import("node:child_process");
  const { mkdtempSync, rmSync, writeFileSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const repo = mkdtempSync(join(tmpdir(), "dap-docs-gate-"));
  const git = (...args) => execFileSync("git", args, { cwd: repo, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
  try {
    git("init", "--quiet");
    writeFileSync(join(repo, "README.md"), "[Guide](guide.md#old-heading)");
    writeFileSync(join(repo, "guide.md"), "# Old heading");
    git("add", ".");
    git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "--quiet", "-m", "add docs");
    const baseline = git("rev-parse", "HEAD").trim();
    git("rm", "--quiet", "guide.md");
    writeFileSync(join(repo, "guide.md"), "# Old heading");
    writeFileSync(join(repo, "README.md"), "The broken link was removed without staging.");
    const command = fileURLToPath(new URL("./check.mjs", import.meta.url));
    const result = spawnSync(process.execPath, [command, baseline], { cwd: repo, encoding: "utf8" });
    assert.equal(result.status, 1);
    assert.match(result.stderr, /README\.md: missing tracked path: guide\.md#old-heading/);
  } finally {
    rmSync(repo, { recursive: true, force: true });
  }
});
