"""The effect of conan 20385's planted change, seen by running the issue's own case and not any test, on a tree mounted
at /work: the same case as `conan-io__conan-20385.screen.py` (a recipe downloads https://example.com/libfoo.tar.gz
with its sha256, the backup server is listed first), printing every header of the backup request for the file whose
name starts with `X-`, so a header that carries part of the original URL shows too. It is not a test and no suite
reads it.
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
        body = {f"/{SHA256}": CONTENT, f"/{SHA256}.json": json.dumps({"references": {}}).encode()}.get(self.path)
        if body is None:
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
root = tempfile.mkdtemp()
home = os.path.join(root, "home")
save(os.path.join(home, "profiles", "default"), "[settings]\nos=Linux\narch=x86_64\n")
save(os.path.join(home, "global.conf"),
     f"core.sources:download_urls=['http://127.0.0.1:{server.server_port}/', 'origin']\n"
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
    if path == f"/{SHA256}":
        extra = {name: value for name, value in headers.items() if name.lower().startswith("x-")}
        print("backup GET /<sha256>: X- headers:", extra or "none")
        print("the original URL in a header:", any(ORIGINAL in value for value in headers.values()))
