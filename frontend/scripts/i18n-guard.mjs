import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { isDeepStrictEqual } from "node:util";
import { parseArgs } from "node:util";
import { debtSnapshot, newCopy, scanCopy } from "./i18n-copy.mjs";
import { loadBundles, parseUniqueJson, verifyBundles } from "./i18n-resources.mjs";

const repo = fileURLToPath(new URL("../../", import.meta.url));
const debtPath = "frontend/scripts/i18n-debt.json";
const sourcePath = "frontend/src";
const { values } = parseArgs({ options: {
  base: { type: "string" },
  "update-debt": { type: "boolean" },
  "compare-only": { type: "boolean" },
  "rescan-base": { type: "boolean" },
} });

function git(args, encoding = "utf8") {
  return execFileSync("git", args, { cwd: repo, maxBuffer: 48 * 1024 * 1024, encoding });
}

function referenceDebt(base, rescan) {
  if (!/^[0-9a-f]{40}$/u.test(base)) throw new Error("--base requires the full comparison commit SHA");
  git(["rev-parse", "--verify", `${base}^{commit}`]);
  if (!rescan && git(["ls-tree", base, "--", debtPath]).trim()) {
    return parseUniqueJson(debtPath, git(["show", `${base}:${debtPath}`]));
  }

  // A bootstrap or a scanner migration derives its maximum from the base
  // source, never from the candidate ledger.
  const temp = mkdtempSync(join(tmpdir(), "dap-i18n-base-"));
  try {
    const archive = git(["archive", base, sourcePath], "buffer");
    execFileSync("tar", ["-xf", "-", "-C", temp], { input: archive });
    return debtSnapshot(scanCopy(join(temp, sourcePath)));
  } finally {
    rmSync(temp, { recursive: true, force: true });
  }
}

try {
  const update = values["update-debt"];
  const compareOnly = values["compare-only"];
  const rescan = values["rescan-base"];
  if (!values.base && (update || compareOnly || rescan)) {
    throw new Error("Debt updates and rule migrations require --base");
  }
  if (compareOnly && (update || rescan)) throw new Error("--compare-only cannot change debt rules or records");
  const found = scanCopy(join(repo, sourcePath));
  const snapshot = debtSnapshot(found);
  const tracked = update || compareOnly ? snapshot : parseUniqueJson(debtPath, readFileSync(join(repo, debtPath), "utf8"));
  const allowed = values.base ? referenceDebt(values.base, rescan) : tracked;
  const violations = newCopy(found, allowed);
  if (violations.length) throw new Error(`New static UI copy:\n${violations.join("\n")}`);
  if (!isDeepStrictEqual(snapshot, tracked)) {
    throw new Error("Static UI copy debt ledger is out of date. Regenerate against the trusted base after reducing debt.");
  }

  const localization = join(repo, sourcePath, "i18n");
  const bundles = loadBundles(join(localization, "locales"));
  const keys = verifyBundles(
    bundles,
    readFileSync(join(localization, "index.ts"), "utf8"),
    readFileSync(join(localization, "locale.ts"), "utf8"),
  );
  if (update) writeFileSync(join(repo, debtPath), JSON.stringify(snapshot, null, 2) + "\n");
  console.log(`i18n: ${Object.keys(bundles["en-US"]).length} namespaces, ${keys} paired keys, ${[...found.values()].flat().length} debt occurrences in ${found.size} files.`);
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
