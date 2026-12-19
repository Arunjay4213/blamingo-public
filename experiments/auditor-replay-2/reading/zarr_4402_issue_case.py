"""The issue's own case of zarr-python 4402, run on a tree mounted at /work: a Zarr group served over HTTP by a small
server in this process, whose directory pages link to their children, back to the site root (`href="/"`, the
self-link the issue suspects) and to an in-page anchor; then `zarr.open_group` on its URL and the group's keys and
members, which the issue reports hold the empty string. It is not a test and no suite reads it
(reading-rest-batch-2.md)."""

import os
import tempfile
import threading
from http.server import HTTPServer, SimpleHTTPRequestHandler

import zarr

root = tempfile.mkdtemp()
group = zarr.open_group(os.path.join(root, "data.zarr"), mode="w", zarr_format=2)
group.create_group("a").create_array("b", shape=(2,), dtype="i4")
group.create_array("x", shape=(3,), dtype="i4")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=root, **kwargs)

    def list_directory(self, path):
        names = sorted(os.listdir(path))
        links = ['<a href="/">home</a>', '<a href="#usage">usage</a>']
        links += [f'<a href="{n}{"/" if os.path.isdir(os.path.join(path, n)) else ""}">{n}</a>' for n in names]
        body = ("<html><body>" + "".join(links) + "</body></html>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return None

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_address[1]}/data.zarr"


async def listed():
    store = zarr.storage.FsspecStore.from_url(url, read_only=True)
    return [name async for name in store.list_dir("")]


print("list_dir(''):", sorted(zarr.core.sync.sync(listed())))
try:
    opened = zarr.open_group(url, mode="r")
    print("keys:", sorted(opened.keys()))
    print("members:", sorted(name for name, _ in opened.members()))
except Exception as error:
    print(f"{type(error).__name__}: {str(error)[:200]}")
server.shutdown()
