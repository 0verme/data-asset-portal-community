import { readdir, readFile, mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { parseStableReleaseTag } from "../frontend/scripts/release-metadata.mjs";
import { snapshotFile, validateSnapshot } from "./scripts/readiness.mjs";

const snapshot = JSON.parse(await readFile(snapshotFile, "utf8"));
validateSnapshot(snapshot);

const packageUrl = new URL("../frontend/package.json", import.meta.url);
const { version } = JSON.parse(await readFile(packageUrl, "utf8"));
const { tag: releaseTag } = parseStableReleaseTag("v" + version);
const websiteDir = path.dirname(fileURLToPath(import.meta.url));
const localesDir = path.join(websiteDir, "locales");
const templatePath = path.join(websiteDir, "page.template.html");
const checkOnly = process.argv.slice(2).includes("--check");
const unknownArgs = process.argv.slice(2).filter((arg) => arg !== "--check");

if (unknownArgs.length > 0) {
  throw new Error(`Unknown option: ${unknownArgs.join(" ")}`);
}

const outputPathFor = (locale) => {
  if (locale === "zh-CN") return "index.html";
  if (locale === "en-US") return "en/index.html";
  throw new Error(`Unsupported website locale: ${locale}`);
};

function escapeAttribute(value) {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll('"', "&quot;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function snapshotStrings(copy) {
  const highlightIds = ["data-warehouse", "root", "lineage"];
  // Preserve existing fragment links to module rows.
  const anchors = {"data-warehouse": "table", indicator: "metric", codeTable: "code"};
  const rows = snapshot.items.map(item => {
    const {moduleId, status, numerator, denominator, percentage, definition, excludedDisabledCount, updatedAt} = item;
    const name = copy["module." + moduleId];
    const scope = copy["scope." + moduleId];
    if (!name || !scope) throw new Error("Missing readiness label for " + moduleId);
    const ready = status === "ready";
    const value = ready ? `${numerator} / ${denominator} · ${percentage}%` : copy["status." + status];
    const bar = ready ? `<div class="readiness-track" aria-hidden="true"><span style="width: ${percentage}%"></span></div>` : "";
    const notes = [`${copy["stats.scope"]} · ${scope}`];
    if (definition) notes.push(escapeAttribute(definition));
    if (excludedDisabledCount > 0) notes.push(`${copy["stats.excluded"]} ${excludedDisabledCount}`);
    if (updatedAt) notes.push(`${copy["stats.updated"]} ${escapeAttribute(updatedAt)}`);
    return {
      highlight: highlightIds.includes(moduleId),
      html: `<li class="readiness-row" id="ready-${anchors[moduleId] ?? moduleId}">
                <div class="readiness-meta"><span>${name}</span><span>${value}</span></div>
                ${bar}<p>${notes.join(" · ")}</p>
              </li>`,
    };
  });
  // Use a stable Shanghai wall-clock string across Node/ICU versions for committed HTML.
  const localTime = new Date(Date.parse(snapshot.sampledAt) + 8 * 60 * 60 * 1000);
  const version = build => `${build.productVersion} (${build.buildSha.slice(0, 7)})`;
  return {
    "snapshot.iso": snapshot.sampledAt,
    "snapshot.date": localTime.toISOString().slice(0, 16).replace("T", " "),
    "snapshot.frontend": version(snapshot.frontend),
    "snapshot.backend": version(snapshot.backend),
    "snapshot.highlights": rows.filter(row => row.highlight).map(row => row.html).join("\n              "),
    "snapshot.others": rows.filter(row => !row.highlight).map(row => row.html).join("\n              "),
  };
}

function render(template, localeData, locale) {
  const rendered = template.replace(/\{\{(@?)([A-Za-z0-9_.-]+)\}\}/g, (_match, attribute, key) => {
    const value = localeData[key];
    if (typeof value !== "string") {
      throw new Error(`Missing string for ${locale}.${key}`);
    }
    const text = value.replaceAll("{releaseTag}", releaseTag);
    return attribute ? escapeAttribute(text) : text;
  });
  const unresolved = rendered.match(/\{\{[^}]+\}\}/);
  if (unresolved) throw new Error(`Unresolved template token: ${unresolved[0]}`);
  return rendered;
}

const template = await readFile(templatePath, "utf8");
const localeFiles = (await readdir(localesDir)).filter((name) => name.endsWith(".json")).sort();
if (localeFiles.length === 0) throw new Error(`No locale files found in ${localesDir}`);

let stale = false;
for (const fileName of localeFiles) {
  const locale = fileName.slice(0, -".json".length);
  const localeData = JSON.parse(await readFile(path.join(localesDir, fileName), "utf8"));
  const outputRelativePath = outputPathFor(locale);
  const outputPath = path.join(websiteDir, outputRelativePath);
  const generated = render(template, {...localeData, ...snapshotStrings(localeData)}, locale);

  if (checkOnly) {
    let current;
    try {
      current = await readFile(outputPath, "utf8");
    } catch {
      current = null;
    }
    if (current !== generated) {
      console.error(`Out of date: website/${outputRelativePath}`);
      stale = true;
    }
  } else {
    await mkdir(path.dirname(outputPath), { recursive: true });
    await writeFile(outputPath, generated, "utf8");
    console.log(`Generated website/${outputRelativePath}`);
  }
}

if (stale) {
  console.error("Generated pages differ from committed files. Run: node website/build.mjs");
  process.exitCode = 1;
} else if (checkOnly) {
  console.log("Website pages are up to date.");
}
