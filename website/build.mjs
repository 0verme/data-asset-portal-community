import { readFile, mkdir, writeFile } from "node:fs/promises";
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
const sourceDir = path.resolve(websiteDir, "../scripts/website");
const template = name => readFile(path.join(sourceDir, "templates", name + ".html"), "utf8");
async function readJSON(file) {
  return JSON.parse(await readFile(file, "utf8"));
}
const { origin, locales, pages } = await readJSON(path.join(sourceDir, "routes.json"));
const checkOnly = process.argv.slice(2).includes("--check");
const unknownArgs = process.argv.slice(2).filter((arg) => arg !== "--check");

if (unknownArgs.length > 0) {
  throw new Error(`Unknown option: ${unknownArgs.join(" ")}`);
}

function escapeAttribute(value) {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll('"', "&quot;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function snapshotStrings(copy, locale) {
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
    if (definition) {
      const translated = locale === "zh-CN" ? definition : copy.readinessDefinitions?.[definition];
      if (!translated) throw new Error(`Missing readiness definition in ${locale}: ${definition}`);
      notes.push(escapeAttribute(translated));
    }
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

const layout = await template("page.template");
const metadata = await template("metadata");
const outputs = new Map();
const routes = new Set();
const slashPath = /^(?:[a-z0-9-]+\/)*$/;
const languageEntries = Object.entries(locales);
if (locales["zh-CN"]?.prefix !== "" || locales.en?.prefix !== "en/") {
  throw new Error("The published Chinese and English URL prefixes must be preserved");
}
if (!pages.some(page => page.id === "home" && page.slug === "") ||
    pages.some(page => !slashPath.test(page.slug)) ||
    new Set(pages.map(page => page.id)).size !== pages.length) {
  throw new Error("Invalid page registry");
}

// One page ID identifies every translation, including when linking from a preview host.
function translations(page, current, label) {
  const alternates = [];
  const links = [];
  for (const [lang, { prefix, label: name }] of languageEntries) {
    const pathname = "/" + prefix + page.slug;
    alternates.push(`    <link rel="alternate" hreflang="${lang}" href="${escapeAttribute(new URL(pathname, origin).href)}">`);
    const active = lang === current ? ' aria-current="page"' : "";
    links.push(`<a lang="${lang}" hreflang="${lang}" href="${pathname}"${active}>${escapeAttribute(name)}</a>`);
  }
  return {
    "head.alternates": alternates.join("\n"),
    "language.switcher": `          <nav class="language-switcher" aria-label="${escapeAttribute(label)}">${links.join("")}</nav>`,
  };
}

function registerPage(route, html) {
  if (!slashPath.test(route) || routes.has(route)) throw new Error("Invalid or duplicate route: /" + route);
  routes.add(route);
  outputs.set(route + "index.html", html);
}

for (const [locale, { prefix, ogLocale }] of languageEntries) {
  if (!slashPath.test(prefix)) throw new Error("Invalid locale prefix: " + prefix);
  const common = await readJSON(path.join(localesDir, locale + ".json"));
  if (!common["footer.description"]?.includes("{releaseTag}")) {
    throw new Error("Missing website build version in " + locale + " footer");
  }
  for (const page of pages) {
    const route = prefix + page.slug;
    const root = route ? "../".repeat(route.split("/").length - 1) : "./";
    const home = page.slug ? "../".repeat(page.slug.split("/").length - 1) : "./";
    const featureCopy = await readJSON(path.join(localesDir, locale + "." + page.copy + ".json"));
    for (const key of ["seo.title", "seo.description", "seo.ogImageAlt"]) {
      if (!featureCopy[key]) throw new Error("Missing " + locale + "/" + page.id + ": " + key);
    }
    const canonical = new URL(route, origin).href;
    const strings = {
      ...common, ...featureCopy, ...translations(page, locale, common["language.label"]),
      ...Object.fromEntries(pages.map(target => ["site." + target.id, home + target.slug])),
      "site.assetPrefix": root,
      "site.homeNav": page.slug ? home : "", "site.brandLink": page.slug ? home : "#top",
      "seo.url": canonical, "seo.image": new URL(page.image, origin).href,
      "seo.htmlLang": locale, "seo.ogLocale": ogLocale,
    };
    if (page.id === "home") Object.assign(strings, snapshotStrings(strings, locale));
    let head = render(metadata, strings, locale).trimEnd();
    if (page.breadcrumb) {
      if (!strings[page.breadcrumb]) throw new Error("Missing breadcrumb for " + page.id);
      const items = [[common["breadcrumb.home"], new URL(prefix, origin).href], [strings[page.breadcrumb], canonical]];
      const schema = { "@context": "https://schema.org", "@type": "BreadcrumbList",
        itemListElement: items.map(([name, item], i) => ({ "@type": "ListItem", position: i + 1, name, item })) };
      head += '\n    <script type="application/ld+json">' + JSON.stringify(schema).replaceAll("<", "\\u003c") + "</script>";
    }
    registerPage(route, render(layout, {
      ...strings, "head.metadata": head,
      "head.preload": page.preload ? `    <link rel="preload" as="image" href="${root}${page.preload}" fetchpriority="high">\n` : "",
      "head.styles": page.stylesheet ? `    <link rel="stylesheet" href="${root}${page.stylesheet}">\n` : "",
      body: render(await template(page.id), strings, locale).trimEnd(),
    }, locale));
  }
}

// Pages serves this document at the missing URL, at any nesting depth.
const errorLocale = "zh-CN";
const copy = await readJSON(path.join(localesDir, errorLocale + ".json"));
const errorStrings = {
  ...copy, "site.assetPrefix": "/", "site.home": "/", "site.homeNav": "/", "site.brandLink": "/",
  "site.data-catalog": "/" + pages.find(page => page.id === "data-catalog").slug, "language.switcher": "", "seo.htmlLang": errorLocale,
  "seo.title": copy["error.title"], "seo.description": copy["error.description"],
  "head.metadata": '    <meta name="robots" content="noindex">', "head.preload": "", "head.styles": "",
};
outputs.set("404.html", render(layout, {
  ...errorStrings, body: render(await template("404"), errorStrings, errorLocale).trimEnd(),
}, errorLocale));
outputs.set("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
  [...routes].map(route => new URL(route, origin).href).map(url => '  <url><loc>' + escapeAttribute(url) + '</loc></url>').join("\n") + "\n</urlset>\n");
outputs.set("robots.txt", `User-agent: *\nAllow: /\n\nSitemap: ${origin}/sitemap.xml\n`);

// Cloudflare canonicalizes /index.html itself. Explicitly normalize bare directory routes.
outputs.set("_redirects", [...routes].filter(Boolean).map(route => "/" + route.slice(0, -1) + " /" + route + " 301\n").join(""));

// Pages publishes the checked-in website directory directly. Copy from the app's brand master.
for (const file of ["logo.svg", "favicon.ico", "logo-512.png"]) {
  outputs.set("assets/brand/" + file, await readFile(new URL("../frontend/public/brand/" + file, import.meta.url)));
}

for (const [file, generated] of outputs) {
  const output = path.join(websiteDir, file);
  if (checkOnly) {
    const current = await readFile(output).catch(error => {
      if (error.code !== "ENOENT") throw error;
      return null;
    });
    if (!current?.equals(Buffer.from(generated))) {
      console.error("Out of date: website/" + file + ". Run: node website/build.mjs");
      process.exitCode = 1;
    }
  } else {
    await mkdir(path.dirname(output), { recursive: true });
    await writeFile(output, generated);
    console.log("Generated website/" + file);
  }
}
