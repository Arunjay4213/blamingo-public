"""The screen of conan 20385 (#458, decision of 2026-12-08, step 3): the issue's own case, run on a tree mounted at
/work, in the task's image with no network.

The issue: "When conan downloads sources from the backup URL, I would like the original URL to be passed as a header.
Maybe something like `X-Resource-Original-Url: https://example.com/libfoo.tar.gz`."
A recipe's source() downloads https://example.com/libfoo.tar.gz with its sha256, and `core.sources:download_urls`
names a backup server first, a small HTTP server on 127.0.0.1 in this process that serves the file under its sha256
and records each request's headers. The case holds when a header of the request for the file carries the original
URL; the issue's header name is only a suggestion ("Maybe something like"), so any header name counts.
It is not a test and no suite reads it.
"""

import hashlib
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from conan.api.conan_api import ConanAPI
from conan.cli.cli import Cli
from conan.internal.util.files import save

ORIGINAL = "https://example.com/libfoo.tar.gz"
CONTENT = b"the sources of libfoo\n"
SHA256 = hashlib.sha256(CONTENT).hexdigest()
RECIPE = f'''from conan import ConanFile
from conan.tools.files import download


class Foo(ConanFile):
    name = "foo"
    version = "1.0"

    def source(self):
        download(self, "{ORIGINAL}", "libfoo.tar.gz", sha256="{SHA256}")
'''
requests = []


class Backup(BaseHTTPRequestHandler):
    def do_GET(self):
        requests.append((self.path, dict(self.headers)))
        if self.path == f"/{SHA256}":
            body = CONTENT
        elif self.path == f"/{SHA256}.json":
            body = json.dumps({"references": {}}).encode()
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", 0), Backup)
threading.Thread(target=server.serve_forever, daemon=True).start()
backup = f"http://127.0.0.1:{server.server_port}/"

root = tempfile.mkdtemp()
home = os.path.join(root, "home")
save(os.path.join(home, "profiles", "default"), "[settings]\nos=Linux\narch=x86_64\n")
save(os.path.join(home, "global.conf"),
     f"core.sources:download_urls=['{backup}', 'origin']\n"
     f"core.sources:download_cache={os.path.join(root, 'download-cache')}\n")
save(os.path.join(root, "foo", "conanfile.py"), RECIPE)
api = ConanAPI(cache_folder=home)
api.migrate()
try:
    Cli(api).run(["source", os.path.join(root, "foo")])
    ended = "ok"
except BaseException as error:
    ended = f"{type(error).__name__}: {str(error).splitlines()[0][:150]}"
server.shutdown()

print("conan source ->", ended)
for path, headers in requests:
    carrying = {name: value for name, value in headers.items() if ORIGINAL in value}
    print(f"backup GET {path.replace(SHA256, '<sha256>')}: headers carrying the original URL: {carrying or 'none'}")
asked = [headers for path, headers in requests if path == f"/{SHA256}"]
held = bool(asked) and all(any(ORIGINAL in value for value in headers.values()) for headers in asked)
print("the issue's case:", "holds" if held else "does not hold")
