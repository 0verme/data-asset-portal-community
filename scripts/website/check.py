"""Check the published page registry against files and actual HTTP GET responses."""
import argparse
import hashlib
import json
import re
import threading
import uuid
from collections import Counter
from fnmatch import fnmatchcase
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from serve import WEBSITE, server

REGISTRY = json.loads(Path(__file__).with_name("routes.json").read_text())
ORIGIN = REGISTRY["origin"]
GROUPS = {
    page["id"]: {lang: "/" + config["prefix"] + page["slug"] for lang, config in REGISTRY["locales"].items()}
    for page in REGISTRY["pages"]
}
ROUTES = {path: lang for group in GROUPS.values() for lang, path in group.items()}
BUILD_TAG = json.loads((WEBSITE.parent / "frontend/release.json").read_text())["websiteVersion"]
SITEMAP = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
MIME = {
    ".css": {"text/css"}, ".js": {"text/javascript", "application/javascript"},
    ".svg": {"image/svg+xml"}, ".ico": {"image/x-icon", "image/vnd.microsoft.icon"}, ".webp": {"image/webp"}, ".jpg": {"image/jpeg"},
    ".png": {"image/png"}, ".mp4": {"video/mp4"}, ".json": {"application/json"},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Document(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.links = []
        self.ids = []
        self.meta = {}
        self.canonicals = []
        self.alternates = []
        self.switches = []
        self.in_switcher = False
        self.in_footer = False
        self.footer = []
        self.structured_data = []
        self.reading_schema = False
        self.robot_directives = []
        self.parts = {"title": [], "h1": []}
        self.counts = Counter()
        self.reading = None
        self.lang = ""
        self.feed(body.decode("utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.counts[tag] += 1
        if tag == "nav":
            self.in_switcher = "language-switcher" in a.get("class", "").split()
        if tag == "a" and self.in_switcher:
            self.switches.append(a)
        if tag == "footer":
            self.in_footer = True
        if tag == "script" and a.get("type") == "application/ld+json":
            self.reading_schema = True
        if tag == "link" and a.get("rel") == "alternate" and "hreflang" in a:
            self.alternates.append((a["hreflang"], a.get("href")))
        if tag in self.parts:
            self.reading = tag
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "html":
            self.lang = a.get("lang")
        if tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            self.meta[key] = a.get("content", "")
            if key in {"robots", "googlebot", "bingbot"}:
                self.robot_directives.append(self.meta[key])
        if tag == "img":
            require(a.get("alt", "").strip(), "Image missing alt: " + str(a))
        if tag == "link" and a.get("rel") == "canonical":
            self.canonicals.append(a.get("href"))
        for key in ("href", "src", "poster", "data-image"):
            if a.get(key):
                self.links.append(a[key])

    def handle_endtag(self, tag):
        if tag == "nav":
            self.in_switcher = False
        if tag == "footer":
            self.in_footer = False
        if tag == "script":
            self.reading_schema = False
        if self.reading == tag:
            self.reading = None

    def handle_data(self, data):
        if self.in_footer:
            self.footer.append(data)
        if self.reading_schema:
            self.structured_data.append(json.loads(data))
        if self.reading:
            self.parts[self.reading].append(data.strip())

    def title(self, tag):
        return " ".join(piece for piece in self.parts[tag] if piece)


class RedirectsOff(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Audit:
    def __init__(self, base, preview):
        self.base = base.rstrip("/")
        self.preview = preview
        self.client = build_opener(RedirectsOff())
        self.rows = {}
        self.docs = {}
        self.assets = set()

    def get(self, path, expected, types=None):
        request = Request(self.base + path, headers={"User-Agent": "DAP-website-check/1.0"})
        try:
            response = self.client.open(request, timeout=30)
        except HTTPError as error:
            response = error
        with response:
            body = response.read()
            row = self.rows[path] = {
                "status": response.status, "type": response.headers.get_content_type(),
                "robots": ", ".join(response.headers.get_all("X-Robots-Tag") or []).lower(),
                "location": response.headers.get("Location"), "bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
            }
        require(row["status"] in expected, f"{path}: {row['status']} (expected {expected})")
        if types:
            require(row["type"] in types, f"{path}: {row['type']} (expected {types})")
        return body, row

    def redirect(self, path, target):
        _, row = self.get(path, {301, 308})
        require(row["location"] and urljoin(self.base + path, row["location"]) == self.base + target,
                f"{path}: unexpected redirect {row['location']}")

    def translations(self, path, lang, doc, row):
        page = next(page for page in REGISTRY["pages"] if GROUPS[page["id"]][lang] == path)
        group = GROUPS[page["id"]]
        expected = [(language, ORIGIN + target) for language, target in group.items()]
        require(Counter(doc.alternates) == Counter(expected), f"{path}: hreflang differs from page group")
        switches = [(a.get("hreflang"), urljoin(self.base + path, a.get("href", "")), a.get("aria-current"))
                    for a in doc.switches if a.get("href")]
        expected_switches = [(language, self.base + target, "page" if lang == language else None)
                             for language, target in group.items()]
        require(Counter(switches) == Counter(expected_switches), f"{path}: invalid language switch")
        require(re.findall(r"\bv\d+\.\d+\.\d+\b", " ".join(doc.footer)) == [BUILD_TAG],
                f"{path}: footer version differs from {BUILD_TAG}")
        require(doc.meta.get("og:locale") == REGISTRY["locales"][lang]["ogLocale"], f"{path}: og:locale")
        row.update(hreflang=dict(doc.alternates), switches=dict((lang, url) for lang, url, _ in switches),
                   release=BUILD_TAG)
        if page.get("breadcrumb"):
            require(len(doc.structured_data) == 1, f"{path}: missing breadcrumb")
            schema = doc.structured_data[0]
            items = schema.get("itemListElement", [])
            require(schema.get("@type") == "BreadcrumbList" and
                    [(i.get("position"), i.get("item")) for i in items] ==
                    [(1, ORIGIN + GROUPS["home"][lang]), (2, ORIGIN + path)] and
                    all(i.get("name") and i.get("@type") == "ListItem" for i in items),
                    f"{path}: breadcrumb differs from page group")
            row["breadcrumb"] = items

    def pages(self):
        for path, lang in ROUTES.items():
            body, row = self.get(path, {200}, {"text/html"})
            doc = self.docs[path] = Document(body)
            row.update(title=doc.title("title"), h1=doc.title("h1"), description=doc.meta.get("description"),
                       canonical=doc.canonicals, lang=doc.lang)
            require(doc.lang == lang and doc.counts["h1"] == 1 and row["h1"], f"{path}: lang or H1")
            require(doc.counts["main"] == 1 and doc.counts["title"] == 1 and row["title"], f"{path}: title/main")
            require(row["description"] and doc.canonicals == [ORIGIN + path], f"{path}: metadata")
            self.translations(path, lang, doc, row)
            require(len(doc.ids) == len(set(doc.ids)), f"{path}: duplicate id")
            require(not re.search(r'\b(noindex|none)\b', " ".join(doc.robot_directives), re.I), f"{path}: robots meta")
            require(self.preview == bool(re.search(r'\b(noindex|none)\b', row["robots"])), f"{path}: X-Robots-Tag {row['robots']!r}")
            require(doc.meta.get("og:url") == ORIGIN + path and doc.meta.get("twitter:card") == "summary",
                    f"{path}: sharing metadata")
            for family in ("og:", "twitter:"):
                require(doc.meta.get(family + "title") == row["title"] and
                        doc.meta.get(family + "description") == row["description"] and
                        doc.meta.get(family + "image:alt"), f"{path}: {family} fields")
                image_url = doc.meta.get(family + "image", "")
                require(image_url.startswith(ORIGIN + "/"), f"{path}: share image URL")
                self.assets.add(urlsplit(image_url).path)
            require(body == (WEBSITE / path[1:] / "index.html").read_bytes(), f"{path}: differs from build")
            self.redirect(path + "index.html", path)
            if path != "/":
                self.redirect(path[:-1], path)
        for field in ("title", "description", "h1"):
            values = [self.rows[p][field] for p in ROUTES]
            require(len(values) == len(set(values)), "Duplicate " + field)

    def compatibility(self):
        baseline = json.loads(Path(__file__).with_name("fixtures").joinpath("seo-baseline.json").read_text())
        # Older share cards still use these published JPEG URLs. They are not page downloads.
        for path in baseline["legacyShareImages"]:
            self.get(path, {200}, {"image/jpeg"})
        for path, expected in baseline["pages"].items():
            require(path in self.docs, f"Published URL removed: {path}")
            doc = self.docs[path]
            require(doc.title("title") == expected["title"], f"{path}: published title changed")
            for key, value in expected["metadata"].items():
                require(doc.meta.get(key) == value, f"{path}: published metadata changed: {key}")
            require(doc.canonicals == expected["canonical"], f"{path}: published canonical changed")
            require(sorted(doc.alternates) == sorted(tuple(a) for a in expected["alternates"]),
                    f"{path}: published language alternates changed")
            require(doc.structured_data == expected["structuredData"], f"{path}: structured data changed")
            require(set(expected["anchors"]) <= set(doc.ids), f"{path}: published fragment removed")

    def resources(self):
        for path, doc in self.docs.items():
            for link in doc.links:
                dest = urlsplit(urljoin(self.base + path, link))
                if dest.netloc not in {urlsplit(self.base).netloc, urlsplit(ORIGIN).netloc}:
                    continue
                if dest.path in ROUTES or (dest.path == path and dest.fragment):
                    require(not dest.fragment or unquote(dest.fragment) in self.docs[dest.path].ids,
                            f"{path}: invalid fragment {link}")
                else:
                    self.assets.add(dest.path)
        for path in sorted(self.assets):
            file = WEBSITE / unquote(path).lstrip("/")
            require(file.is_file() and file.suffix in MIME, "Missing or noncanonical internal reference: " + path)
            body, _ = self.get(path, {200}, MIME[file.suffix])
            require(body == file.read_bytes(), f"{path}: differs from build")

    def production_headers(self):
        # CI runs without the Pages edge. Check deployed _headers rules against canonical production URLs.
        pattern = None
        for raw in (WEBSITE / "_headers").read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if not raw[0].isspace():
                pattern = re.sub(r":[a-zA-Z][\w-]*", "*", line)
            elif re.match(r"x-robots-tag\s*:", line, re.I) and re.search(r"\b(noindex|none)\b", line, re.I):
                for path in ROUTES:
                    target = ORIGIN + path if "://" in pattern else path
                    require(not fnmatchcase(target, pattern), f"{path}: production noindex in _headers {pattern}")

    def run(self):
        self.production_headers()
        html = {p.relative_to(WEBSITE).as_posix() for p in WEBSITE.rglob("*.html")}
        expected = {p[1:] + "index.html" for p in ROUTES} | {
            config["prefix"] + "404.html" for config in REGISTRY["locales"].values()
        }
        require(html == expected, f"Unregistered or missing HTML: {html ^ expected}")
        self.pages()
        self.compatibility()
        body, _ = self.get("/sitemap.xml", {200}, {"application/xml", "text/xml"})
        xml = ElementTree.fromstring(body)
        require(xml.tag == SITEMAP + "urlset", "Invalid sitemap namespace")
        locs = [u.findtext(SITEMAP + "loc") for u in xml]
        require(sorted(locs) == sorted(ORIGIN + p for p in ROUTES), "Sitemap differs from published routes")
        body, _ = self.get("/robots.txt", {200}, {"text/plain"})
        robots = body.decode("utf-8")
        require(not re.search(r"<(?:!doctype|html|body|head)\b", robots, re.I) and re.search(r"^User-agent:\s*\*", robots, re.I | re.M), "Invalid robots.txt")
        parser = RobotFileParser()
        parser.parse(robots.splitlines())
        require(parser.site_maps() == [ORIGIN + "/sitemap.xml"], "Incorrect Sitemap in robots.txt")
        require(all(parser.can_fetch("*", ORIGIN + p) for p in ROUTES), "Public page disallowed")
        unknown = "missing-" + uuid.uuid4().hex + "/nested/"
        missing = {prefix + unknown: lang for lang, prefix in GROUPS["home"].items()}
        missing.update({"/page.template": "zh-CN", "/en/missing-asset.png": "en"})
        for path, lang in missing.items():
            body, _ = self.get(path, {404}, {"text/html"})
            error_file = WEBSITE / (REGISTRY["locales"][lang]["prefix"] + "404.html")
            require(body == error_file.read_bytes(), f"{path}: missing localized branded 404")
            error = Document(body)
            require(error.lang == lang and error.meta.get("robots") == "noindex" and
                    not error.canonicals and not error.alternates, f"{path}: invalid 404 SEO")
            other = next(locale for locale in REGISTRY["locales"] if locale != lang)
            require(any(a.get("hreflang") == other and a.get("href") == GROUPS["home"][other]
                        and not a.get("aria-current") for a in error.switches), f"{path}: 404 language switch")
            self.docs[path] = error
        self.resources()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--base", help="Check this deployed origin instead of a temporary loopback server")
    cli.add_argument("--preview", action="store_true", help="Require Pages preview noindex on content pages")
    cli.add_argument("--json", type=Path, help="Write the HTTP evidence matrix")
    args = cli.parse_args()
    http = None
    if not args.base:
        http = server()
        threading.Thread(target=http.serve_forever, daemon=True).start()
    audit = Audit(args.base or f"http://127.0.0.1:{http.server_port}", args.preview)
    try:
        audit.run()
        print(f"Passed {len(audit.rows)} HTTP checks at {audit.base}")
    finally:
        if args.json:
            args.json.write_text(json.dumps({"base": audit.base, "responses": audit.rows}, ensure_ascii=False, indent=2) + "\n")
        if http:
            http.shutdown()
            http.server_close()
