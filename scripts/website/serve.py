"""Local HTTP preview of the committed static files with Pages-style directory URLs."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

WEBSITE = Path(__file__).resolve().parents[2] / "website"


class PageHandler(SimpleHTTPRequestHandler):
    def send_head(self):
        url = urlsplit(self.path)
        if url.path.endswith("/index.html"):
            self.send_response(308)
            self.send_header("Location", urlunsplit(("", "", url.path[:-10], url.query, "")))
            self.end_headers()
            return None
        return super().send_head()

    def error_document(self):
        root = Path(self.directory)
        requested = Path(self.translate_path(self.path))
        file = root / "404.html"
        for directory in requested.parents:
            if directory == root:
                break
            if root not in directory.parents:
                continue
            candidate = directory / "404.html"
            try:
                if candidate.is_file():
                    file = candidate
                    break
            except OSError:
                # Malformed/overlong path components cannot contain a handler.
                continue
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(file.stat().st_size))
        self.end_headers()
        return file.open("rb")

    def send_error(self, code, message=None, explain=None):
        if code != 404:
            return super().send_error(code, message, explain)
        self.send_response(404)
        with self.error_document() as body:
            if self.command != "HEAD":
                self.copyfile(body, self.wfile)

    def list_directory(self, path):
        self.send_error(404)
        return None

    def log_message(self, format, *args):
        pass


def server(port=0):
    return ThreadingHTTPServer(("127.0.0.1", port), partial(PageHandler, directory=str(WEBSITE)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    with server(args.port) as http:
        print(f"http://127.0.0.1:{http.server_port}/", flush=True)
        http.serve_forever()
