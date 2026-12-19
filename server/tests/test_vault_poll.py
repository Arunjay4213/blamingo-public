"""The vault job's look at the list of runs asks GitHub with the last ETag, so an unchanged list is answered 304 (#543).

The frozen fake GitHub sends no ETag, so the server's own tests cover the plain GET; these cover GitHub's 304.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from blamingo_server import vault
from blamingo_server.states import VaultJob, VaultRunState

TASK, REQUEST = "t1", "r1"


class RunsList:
    """GitHub's list of a workflow's runs on localhost: one run, its ETag the run's status, 304 when it matches."""

    def __init__(self, with_etag: bool):
        self.with_etag = with_etag
        self.status = "in_progress"
        self.asked_with: list[str | None] = []
        self.not_modified = 0
        runs = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                etag = f'W/"{runs.status}"'
                asked = self.headers.get("If-None-Match")
                runs.asked_with.append(asked)
                if runs.with_etag and asked == etag:
                    runs.not_modified += 1
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.end_headers()
                    return
                run = {"id": 7, "display_title": vault.run_name(VaultJob.START, TASK, REQUEST), "status": runs.status,
                       "conclusion": "success" if runs.status == "completed" else None}
                data = json.dumps({"total_count": 1, "workflow_runs": [run]}).encode()
                self.send_response(200)
                if runs.with_etag:
                    self.send_header("ETag", etag)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture(params=[True, False], ids=["etag", "no-etag"])
def client_and_runs(request, tmp_path):
    runs = RunsList(with_etag=request.param)
    token = tmp_path / "vault-token"
    token.write_text("made-up-token\n")
    config = SimpleNamespace(github_api=runs.url, vault_repo="owner/vault", vault_token_file=token)
    yield vault.VaultClient(config), runs
    runs.close()


def test_an_unchanged_list_is_asked_with_its_etag_and_read_from_the_304_and_a_changed_one_is_read_anew(client_and_runs):
    client, runs = client_and_runs
    seen = [client.find_run(VaultJob.START, TASK, REQUEST) for _ in range(3)]
    runs.status = "completed"
    seen.append(client.find_run(VaultJob.START, TASK, REQUEST))

    assert [run.state for run in seen] == [VaultRunState.RUNNING] * 3 + [VaultRunState.COMPLETED]
    assert [run.run_id for run in seen] == [7] * 4
    assert seen[-1].conclusion == "success"
    if runs.with_etag:
        assert runs.asked_with == [None, 'W/"in_progress"', 'W/"in_progress"', 'W/"in_progress"']
        assert runs.not_modified == 2
    else:
        assert runs.asked_with == [None] * 4
        assert runs.not_modified == 0
