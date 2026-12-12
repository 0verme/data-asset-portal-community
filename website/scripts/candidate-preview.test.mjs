import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, readdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

test("candidate preview renders both locales and their static dependencies outside the production directory", async t => {
  const temp = await mkdtemp(join(tmpdir(), "dap-site-test-"));
  t.after(() => rm(temp, { recursive: true, force: true }));
  const site = fileURLToPath(new URL("../", import.meta.url));
  const { productVersion } = JSON.parse(await readFile(join(site, "../frontend/release.json"), "utf8"));
  const build = (...args) => execFileSync(process.execPath, [join(site, "build.mjs"), ...args], {
    env: { ...process.env, TMPDIR: temp, TMP: temp, TEMP: temp }, stdio: "pipe",
  });
  build("--candidate-preview");
  const dirs = (await readdir(temp)).filter(entry => entry.startsWith("dap-preview-"));
  assert.equal(dirs.length, 1);
  for (const path of ["index.html", "en/index.html"]) {
    assert.ok((await readFile(join(temp, dirs[0], path), "utf8")).includes(productVersion));
  }
  for (const path of ["styles.css", "app.js", "assets/brand/favicon.ico"]) {
    assert.ok((await readFile(join(temp, dirs[0], path))).length > 0);
  }
  assert.throws(() => build("--candidate-preview", "--check"), /separate/);
  build("--check");
});
