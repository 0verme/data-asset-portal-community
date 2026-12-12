import { tmpdir } from "node:os";
import { cp, mkdtemp, readdir, readFile, mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseStableReleaseTag } from "../frontend/scripts/release-metadata.mjs";
import { snapshotFile, validateSnapshot } from "./scripts/readiness.mjs";
import { header, footer, homePage, docsPage } from "../scripts/website/components.mjs";
import { documentationFrame, preserveHomeAnchors, uiExtras } from "../scripts/website/document-components.mjs";
import { catalogDemoPaths, demoLink } from "../scripts/website/demo-links.mjs";

// Preserve the existing snapshot/release contracts; browsing never requests product APIs.
validateSnapshot(JSON.parse(await readFile(snapshotFile, "utf8")));
const preview = process.argv.includes("--candidate-preview");
const { websiteVersion, productVersion } = JSON.parse(await readFile(new URL("../frontend/release.json", import.meta.url), "utf8"));
const { tag: releaseTag } = parseStableReleaseTag(preview ? productVersion : websiteVersion);
const websiteDir = path.dirname(fileURLToPath(import.meta.url));
const localesDir = path.join(websiteDir, "locales");
const sourceDir = path.resolve(websiteDir, "../scripts/website");
const template = name => readFile(path.join(sourceDir, "templates", name + ".html"), "utf8");
const readJSON = async file => JSON.parse(await readFile(file, "utf8"));
const { origin, locales, pages } = await readJSON(path.join(sourceDir, "routes.json"));
const checkOnly = process.argv.slice(2).includes("--check");
const unknownArgs = process.argv.slice(2).filter(arg => !["--check", "--candidate-preview"].includes(arg));
if (unknownArgs.length) throw new Error(`Unknown option: ${unknownArgs.join(" ")}`);

function escapeAttribute(value) {
  return value.replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}
function render(markup, data, locale) {
  const result = markup.replace(/\{\{(@?)([A-Za-z0-9_.-]+)\}\}/g, (_match, attribute, key) => {
    if (typeof data[key] !== "string") throw new Error(`Missing string for ${locale}.${key}`);
    const value = data[key].replaceAll("{releaseTag}", releaseTag);
    return attribute ? escapeAttribute(value) : value;
  });
  const unresolved = result.match(/\{\{[^}]+\}\}/);
  if (unresolved) throw new Error(`Unresolved template token: ${unresolved[0]}`);
  return result;
}
const layout = await template("page.template");
const metadata = await template("metadata");
const outputs = new Map();
const routes = new Set();
const slashPath = /^(?:[a-z0-9-]+\/)*$/;
const languageEntries = Object.entries(locales);
if (locales["zh-CN"]?.prefix !== "" || locales.en?.prefix !== "en/") throw new Error("Published locale prefixes must be preserved");
if (!pages.some(page => page.id === "home" && page.slug === "") || pages.some(page => !slashPath.test(page.slug)) || new Set(pages.map(page => page.id)).size !== pages.length) throw new Error("Invalid page registry");

function translations(page, current, label) {
  const alternates = [], links = [];
  for (const [lang, { prefix, label: name }] of languageEntries) {
    const pathname = "/" + prefix + page.slug;
    alternates.push(`    <link rel="alternate" hreflang="${lang}" href="${escapeAttribute(new URL(pathname, origin).href)}">`);
    // Keep both language identities in the HTML, with only the alternate shown in the compact header.
    const state = lang === current ? ' aria-current="page" hidden' : ' class="language" data-language';
    links.push(`<a lang="${lang}" hreflang="${lang}" href="${pathname}"${state}>${escapeAttribute(name)}</a>`);
  }
  return { "head.alternates": alternates.join("\n"), "language.switcher": `<nav class="language-switcher" aria-label="${escapeAttribute(label)}">${links.join("")}</nav>` };
}
function registerPage(route, html) {
  if (!slashPath.test(route) || routes.has(route)) throw new Error("Invalid or duplicate route: /" + route);
  routes.add(route); outputs.set(route + "index.html", html);
}
async function visualCopy(locale, common) {
  const copy = await readJSON(path.join(localesDir, locale + ".v2.json"));
  return { ...copy, releaseTag, demoUrl: demoLink(locale), footerNote: common["footer.title"], buildNotice: common["footer.description"].replaceAll("{releaseTag}", releaseTag) };
}
function chrome(c, home, docs, isDocs, switcher) {
  return {
    "v2.header": header(c, home, docs, isDocs, switcher), "v2.footer": footer(c, home, docs), "v2.extras": uiExtras(c),
    "page.bodyClass": isDocs ? "docs-page" : "home-page", "copy.label": c.copy, "copy.copied": c.copied, "copy.error": c.copyFailed,
  };
}

for (const [locale, { prefix, ogLocale }] of languageEntries) {
  if (!slashPath.test(prefix)) throw new Error("Invalid locale prefix");
  const common = await readJSON(path.join(localesDir, locale + ".json"));
  if (!common["footer.description"]?.includes("{releaseTag}")) throw new Error("Missing build version in footer");
  const c = await visualCopy(locale, common);
  const absoluteHome = "/" + prefix, docs = absoluteHome + "docs/";
  for (const page of pages) {
    const route = prefix + page.slug;
    const root = route ? "../".repeat(route.split("/").length - 1) : "./";
    const home = page.slug ? "../".repeat(page.slug.split("/").length - 1) : "./";
    const featureCopy = await readJSON(path.join(localesDir, locale + "." + page.copy + ".json"));
    for (const key of ["seo.title", "seo.description", "seo.ogImageAlt"]) if (!featureCopy[key]) throw new Error("Missing " + locale + "/" + page.id + ": " + key);
    const canonical = new URL(route, origin).href;
    const language = translations(page, locale, common["language.label"]);
    const english = locale === "en";
    const catalogPreview = english ? `assets/media/${c.galleryTabs[1].detail}` : "assets/media/catalog-preview.webp";
    const ingestionPreview = english ? "assets/media/ingested-field-preview-en.png" : "assets/media/ingested-field-preview.webp";
    const preloadedImage = page.preload?.[locale];
    const strings = {
      "catalogPreview.image": catalogPreview,
      "catalogPreview.original": `assets/media/${c.galleryTabs[1].image}`,
      "catalogPreview.width": english ? String(c.galleryTabs[1].dimensions[0]) : "800",
      "catalogPreview.height": english ? String(c.galleryTabs[1].dimensions[1]) : "500",
      "ingestionPreview.image": ingestionPreview,
      "ingestionPreview.original": english ? "assets/media/ingested-field-en.png" : "assets/media/ingested-field.webp",
      "ingestionPreview.width": english ? "1128" : "800",
      "ingestionPreview.height": english ? "685" : "569",
      ...common, ...featureCopy, ...language,
      ...Object.fromEntries(Object.entries(catalogDemoPaths).map(([key, pathname]) => ["demo." + key, demoLink(locale, pathname)])),
      ...Object.fromEntries(pages.map(target => ["site." + target.id, home + target.slug])),
      "site.assetPrefix": root, "site.homeNav": page.slug ? home : "", "site.brandLink": page.slug ? home : "#top",
      "seo.url": canonical, "seo.image": new URL(page.image, origin).href, "seo.htmlLang": locale, "seo.ogLocale": ogLocale,
      ...chrome(c, absoluteHome, docs, page.id !== "home", language["language.switcher"]),
    };
    let head = render(metadata, strings, locale).trimEnd();
    if (page.breadcrumb) {
      if (!strings[page.breadcrumb]) throw new Error("Missing breadcrumb for " + page.id);
      const items = [[common["breadcrumb.home"], new URL(prefix, origin).href], [strings[page.breadcrumb], canonical]];
      const schema = { "@context": "https://schema.org", "@type": "BreadcrumbList", itemListElement: items.map(([name, item], i) => ({ "@type": "ListItem", position: i + 1, name, item })) };
      head += '\n    <script type="application/ld+json">' + JSON.stringify(schema).replaceAll("<", "\\u003c") + "</script>";
    }
    let body;
    if (page.id === "home") body = render(await template("home"), { ...strings, "v2.body": preserveHomeAnchors(homePage(c, absoluteHome, docs)) }, locale).trimEnd();
    else if (page.id === "docs") body = render(await template("docs"), { ...strings, "v2.body": docsPage(c, absoluteHome, docs) }, locale).trimEnd();
    else body = documentationFrame(c, absoluteHome, docs, render(await template(page.id), strings, locale).trimEnd(), page.id);
    registerPage(route, render(layout, {
      ...strings, "head.metadata": head,
      "head.preload": preloadedImage ? `    <link rel="preload" as="image" href="${root}${preloadedImage}" fetchpriority="high">\n` : "",
      "head.styles": page.stylesheet ? `    <link rel="stylesheet" href="${root}${page.stylesheet}">\n` : "", body,
    }, locale));
  }
}

// Pages serves the closest 404.html without redirecting or turning the miss into a 200.
for (const [locale, { prefix }] of languageEntries) {
  const common = await readJSON(path.join(localesDir, locale + ".json"));
  const c = await visualCopy(locale, common);
  const home = "/" + prefix;
  // A missing page has no translated counterpart: switch to the other locale's home.
  const { "language.switcher": switcher } = translations({ slug: "" }, locale, common["language.label"]);
  const errorStrings = {
    ...common, ...chrome(c, home, home + "docs/", false, switcher),
    "site.assetPrefix": "/", "site.home": home, "site.data-catalog": home + "data-catalog/",
    "seo.htmlLang": locale, "seo.title": common["error.title"], "seo.description": common["error.description"],
    "head.metadata": '    <meta name="robots" content="noindex">', "head.preload": "", "head.styles": "",
  };
  outputs.set(prefix + "404.html", render(layout, { ...errorStrings, body: render(await template("404"), errorStrings, locale).trimEnd() }, locale));
}
outputs.set("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + [...routes].map(route => new URL(route, origin).href).map(url => '  <url><loc>' + escapeAttribute(url) + '</loc></url>').join("\n") + "\n</urlset>\n");
outputs.set("robots.txt", `User-agent: *\nAllow: /\n\nSitemap: ${origin}/sitemap.xml\n`);
outputs.set("_redirects", [...routes].filter(Boolean).map(route => "/" + route.slice(0, -1) + " /" + route + " 301\n").join(""));
for (const file of ["logo.svg", "favicon.ico", "logo-512.png"]) outputs.set("assets/brand/" + file, await readFile(new URL("../frontend/public/brand/" + file, import.meta.url)));
if (checkOnly && preview) throw new Error("Candidate preview is separate from tracked website verification");
const destination = preview ? await mkdtemp(path.join(tmpdir(), "dap-preview-")) : websiteDir;
if (preview) {
  for (const entry of await readdir(websiteDir)) {
    if (["assets", "evidence", "_headers"].includes(entry) || /\.(css|js)$/.test(entry)) {
      await cp(path.join(websiteDir, entry), path.join(destination, entry), { recursive: true });
    }
  }
  console.log("Local candidate preview:", destination);
}
for (const [file, generated] of outputs) {
  const output = path.join(destination, file);
  if (checkOnly) {
    const current = await readFile(output).catch(error => { if (error.code !== "ENOENT") throw error; return null; });
    if (!current?.equals(Buffer.from(generated))) { console.error("Out of date: website/" + file + ". Run: node website/build.mjs"); process.exitCode = 1; }
  } else { await mkdir(path.dirname(output), { recursive: true }); await writeFile(output, generated); console.log("Generated website/" + file); }
}
