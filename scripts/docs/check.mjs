import { execFileSync } from "node:child_process";
import { posix } from "node:path";
import { pathToFileURL } from "node:url";
import GithubSlugger from "github-slugger";
import MarkdownIt from "markdown-it";
import { parseFragment } from "parse5";

const markdown = new MarkdownIt({ html: true });
const repositoryMain = /^https:\/\/(?:github\.com\/0verme\/data-asset-portal-community\/(?:blob|tree)\/main|raw\.githubusercontent\.com\/0verme\/data-asset-portal-community\/(?:refs\/heads\/)?main)(?:\/|(?=[?#]|$))/i;
const docsHtml = /^docs\/.*\.html?$/i;
const deployedHtml = /^website\/(?:.*\/)?(?:index|404)\.html$/;
const productImage = /^docs\/images\/.+\.(?:avif|gif|jpe?g|png|svg|webp)$/i;
const outputDirectory = /(?:^|\/)(?:acceptance|playwright-report|test-results|\.playwright|tmp)(?:\/|$)/i;
const generatedOutput = /(?:^|\/)(?:trace\.zip|error-context\.md|test-failed-\d+\.png|\.DS_Store)$|(?:\.log|\.trace\.zip)$/i;
const fixtureDirectory = /^(?:backend\/tests|frontend\/e2e|scripts\/retail_eval)\/fixtures\//;
const historicalEvidence = /^docs\/(?:evidence|ui-evidence)\//;
const publishedMarkdown = /^(?:README(?:\.en)?|CONTRIBUTING|DEPLOYMENT|DEVELOPMENT|(?:docs|website|examples|deploy|backend\/schema)\/.*|(?:backend|frontend)\/README)\.md$/i;
const acceptanceReport = /(?:^|[/-])acceptance(?:-.*)?\.md$|^docs\/(?:serial-closure-|field-mapping-measurement\.md$|retail-integrity-)/i;
const isHistoricalOriginal = file => (historicalEvidence.test(file) && file !== "docs/evidence/README.md")
  || (acceptanceReport.test(file) && !fixtureDirectory.test(file));
const supportDirectory = /(?:^|\/)(?:tests?|__tests__|fixtures|e2e|evidence|ui-evidence)\//;

function visitHtml(html, onElement) {
  const pending = [parseFragment(html)];
  while (pending.length) {
    const node = pending.pop();
    if (node.attrs) onElement(node.tagName, Object.fromEntries(node.attrs.map(({ name, value }) => [name, value])));
    pending.push(...(node.childNodes ?? []).toReversed());
  }
}

function parseDocument(text, isMarkdown) {
  const anchors = new Set();
  const links = [];
  const definitions = [];
  const slugger = new GithubSlugger();
  const html = (tag, attributes) => {
    if (attributes.id) anchors.add(attributes.id);
    if (tag === "a" && attributes.name) anchors.add(attributes.name);
    for (const field of ["href", "src"]) {
      if (attributes[field]?.trim()) links.push(attributes[field].trim());
    }
  };
  if (!isMarkdown) {
    visitHtml(text, html);
    return { anchors, links, definitions };
  }
  const env = {};
  const tokens = markdown.parse(text, env);
  for (const [index, token] of tokens.entries()) {
    if (token.type === "heading_open") {
      const heading = tokens[index + 1].children
        .filter(({ type }) => ["text", "code_inline", "image", "softbreak"].includes(type))
        .map(({ type, content }) => type === "softbreak" ? " " : content).join("");
      anchors.add(slugger.slug(heading));
    }
    for (const item of token.children ?? [token]) {
      if (item.type === "html_inline" || item.type === "html_block") visitHtml(item.content, html);
      if (item.type === "link_open") links.push(item.attrGet("href"));
      if (item.type === "image") links.push(item.attrGet("src"));
    }
  }
  for (const { href } of Object.values(env.references ?? {})) {
    if (!links.includes(href)) definitions.push(href);
  }
  return { anchors, links, definitions };
}

export function checkDocs(files, read, baseline = files) {
  const errors = [];
  const directories = new Set(["."]);
  const docs = new Map();
  const imageReferences = new Set();
  let targets = 0;
  for (const file of files.keys()) {
    for (let dir = posix.dirname(file); !directories.has(dir); dir = posix.dirname(dir)) {
      directories.add(dir);
    }
    if (/\.md$/i.test(file) || docsHtml.test(file) || deployedHtml.test(file)) {
      docs.set(file, parseDocument(read(file), /\.md$/i.test(file)));
    }
  }
  for (const [file, { links, definitions }] of docs) {
    for (const url of [...links, ...definitions]) {
      const onMain = repositoryMain.test(url);
      const repoRelativeLinks = !deployedHtml.test(file);
      if (!onMain && (!repoRelativeLinks || /^(?:[\w+.-]+:|\/\/)/.test(url))) continue;
      targets++;
      const report = reason => errors.push(`${file}: ${reason}: ${url}`);
      const [resource, ...fragment] = url.replace(repositoryMain, "").split("#");
      const [pathname, ...query] = resource.split("?");
      let path;
      let anchor;
      try {
        path = decodeURIComponent(pathname);
        anchor = decodeURIComponent(fragment.join("#"));
      } catch {
        report("invalid URL encoding");
        continue;
      }
      if (path.startsWith("/") || path.includes("\\")) {
        report("absolute or nonportable local path");
        continue;
      }
      const target = (path
        ? posix.normalize(onMain ? path : posix.join(posix.dirname(file), path))
        : onMain ? "." : file).replace(/\/$/, "");
      if (target === ".." || target.startsWith("../")) {
        report("link escapes repository root");
        continue;
      }
      if (!files.has(target) && !directories.has(target)) {
        report("missing tracked path");
        continue;
      }
      if (productImage.test(target) && links.includes(url) && !supportDirectory.test(file)
          && !outputDirectory.test(file) && !generatedOutput.test(file) && !acceptanceReport.test(file)
          && (publishedMarkdown.test(file) || docsHtml.test(file) || deployedHtml.test(file))) {
        imageReferences.add(target);
      }
      if (!anchor) continue;
      const line = /^L(\d+)(?:-L(\d+))?$/.exec(anchor);
      const sourceView = !/\.md$/i.test(target) || new URLSearchParams(query.join("?")).get("plain") === "1";
      if (line && onMain && sourceView && files.has(target)) {
        const start = Number(line[1]);
        const end = Number(line[2] ?? line[1]);
        const lineCount = read(target).replace(/\r?\n$/, "").split("\n").length;
        if (start < 1 || end < start || end > lineCount) report("missing source line");
        continue;
      }
      const targetPage = directories.has(target) ? posix.join(target, "README.md") : target;
      if (/\.(?:md|html?)$/i.test(targetPage)) {
        if (!files.has(targetPage)) {
          report("missing document for directory anchor");
          continue;
        }
        const parsed = docs.get(targetPage) ?? parseDocument(read(targetPage), /\.md$/i.test(targetPage));
        const topOfHtml = /\.html?$/i.test(targetPage) && anchor.toLowerCase() === "top";
        if (!topOfHtml && !parsed.anchors.has(anchor)) report("missing anchor");
      }
    }
  }
  for (const [file, blob] of files) {
    if (baseline.get(file) === blob) continue;
    if (generatedOutput.test(file) || (outputDirectory.test(file) && !fixtureDirectory.test(file))) {
      errors.push(`${file}: generated acceptance output belongs outside Git`);
    } else if (isHistoricalOriginal(file)) {
      errors.push(`${file}: store new acceptance material in its PR, CI artifacts or the workspace acceptance directory`);
    } else if (file.startsWith("docs/images/") && !imageReferences.has(file)) {
      errors.push(`${file}: new or replaced product images need a published documentation reference`);
    }
  }
  for (const file of baseline.keys()) {
    if (isHistoricalOriginal(file) && !files.has(file)) {
      errors.push(`${file}: retained acceptance original is missing from the index`);
    }
  }
  return { errors, targets };
}

const splitPaths = output => output.split("\0").filter(Boolean);

function run() {
  const root = execFileSync("git", ["rev-parse", "--show-toplevel"], { encoding: "utf8" }).trimEnd();
  const git = (...args) => execFileSync("git", args, { cwd: root, encoding: "utf8", maxBuffer: 32 * 1024 * 1024 });
  const base = process.argv[2];
  if (base && !/^[a-f0-9]{40}$/i.test(base)) throw new Error("Docs baseline must be a full commit SHA.");
  const baseline = new Map(splitPaths(git("ls-tree", "-rz", base || "HEAD")).map(entry => {
    const tab = entry.indexOf("\t");
    return [entry.slice(tab + 1), entry.slice(0, tab).split(" ")[2]];
  }));
  const index = splitPaths(git("ls-files", "--stage", "-z"));
  const files = new Map();
  for (const entry of index) {
    const tab = entry.indexOf("\t");
    const file = entry.slice(tab + 1);
    const [mode, blob, stage] = entry.slice(0, tab).split(" ");
    if (/^100(?:644|755)$/.test(mode) && stage === "0") files.set(file, blob);
    else if (file.startsWith("docs/") || outputDirectory.test(file) || generatedOutput.test(file) || /\.md$/i.test(file)) {
      throw new Error(`${file}: documentation and acceptance paths must not be symlinks or submodules`);
    }
  }
  const contents = new Map();
  const read = file => {
    const blob = files.get(file);
    if (!contents.has(blob)) contents.set(blob, git("cat-file", "blob", blob));
    return contents.get(blob);
  };
  const { errors, targets } = checkDocs(files, read, baseline);
  for (const error of errors) console.error(error);
  console.log(`Checked ${targets} repository documentation links; ${errors.length} findings.`);
  if (errors.length) process.exitCode = 1;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) run();
