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
ROUTES = {
    "/" + REGISTRY["locales"][lang]["prefix"] + page["slug"]: lang
    for page in REGISTRY["pages"] for lang in page["published"]
}
SITEMAP = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
MIME = {
    ".css": {"text/css"}, ".js": {"text/javascript", "application/javascript"},
    ".svg": {"image/svg+xml"}, ".webp": {"image/webp"}, ".jpg": {"image/jpeg"},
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
        self.parts = {"title": [], "h1": []}
        self.counts = Counter()
        self.reading = None
        self.lang = ""
        self.feed(body.decode("utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.counts[tag] += 1
        if tag in self.parts:
            self.reading = tag
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "html":
            self.lang = a.get("lang")
        if tag == "meta":
            self.meta[a.get("name") or a.get("property")] = a.get("content", "")
        if tag == "img":
            require(a.get("alt", "").strip(), "Image missing alt: " + str(a))
        if tag == "link" and a.get("rel") == "canonical":
            self.canonicals.append(a.get("href"))
        for key in ("href", "src", "poster"):
            if a.get(key):
                self.links.append(a[key])

    def handle_endtag(self, tag):
        if self.reading == tag:
            self.reading = None

    def handle_data(self, data):
        if self.reading:
            self.parts[self.reading].append(data.strip())

    def title(self, tag):
        return "".join(self.parts[tag]).strip()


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

    def pages(self):
        for path, lang in ROUTES.items():
            body, row = self.get(path, {200}, {"text/html"})
            doc = self.docs[path] = Document(body)
            row.update(title=doc.title("title"), h1=doc.title("h1"), description=doc.meta.get("description"),
                       canonical=doc.canonicals, lang=doc.lang)
            require(doc.lang == lang and doc.counts["h1"] == 1 and row["h1"], f"{path}: lang or H1")
            require(doc.counts["main"] == 1 and doc.counts["title"] == 1 and row["title"], f"{path}: title/main")
            require(row["description"] and doc.canonicals == [ORIGIN + path], f"{path}: metadata")
            require(len(doc.ids) == len(set(doc.ids)), f"{path}: duplicate id")
            require(not re.search(r'\b(noindex|none)\b', doc.meta.get("robots", ""), re.I), f"{path}: robots meta")
            require(self.preview == bool(re.search(r'\b(noindex|none)\b', row["robots"])), f"{path}: X-Robots-Tag {row['robots']!r}")
            require(doc.meta.get("og:url") == ORIGIN + path and doc.meta.get("twitter:card") == "summary_large_image",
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
        expected = {p[1:] + "index.html" for p in ROUTES} | {"404.html"}
        require(html == expected, f"Unregistered or missing HTML: {html ^ expected}")
        self.pages()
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
        missing = ["/missing-" + uuid.uuid4().hex + "/nested/", "/page.template"]
        missing += ["/" + locale["prefix"] + page["slug"] for lang, locale in REGISTRY["locales"].items()
                    for page in REGISTRY["pages"] if lang not in page["published"]]
        for path in missing:
            body, _ = self.get(path, {404}, {"text/html"})
            require(body == (WEBSITE / "404.html").read_bytes(), f"{path}: missing branded 404")
            error = Document(body)
            require(error.meta.get("robots") == "noindex", f"{path}: 404 indexing")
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
