"""The writer of a suite is told how its tests are run (issue #451): under the split runner the code under test runs
in another process, in a container with no network, so a server a test starts on its own side cannot be reached,
while what a test makes through the modules of the code can.
The rule recommends nothing the writer's own check refuses (review A11), and a test that changes its own working
folder, which the code never sees, is refused when the code runs apart (review A15).
In build 5 every guard of the suite for ticket #437 started an HTTP server in the test's process, failed with
"Connection refused" on the base code and so was refused as GuardDoesNotPass, though each held there in one process.
The rule is given only when the suite is judged under the split runner (issue #459): under `ContainerRunner` and
`LocalRunner` the code runs in the tests' process, the rule is false, and the replay's prompt stays as it was.
These tests check where the rule is in the prompt and that what it says holds under `docker_transport`. They need
docker with python:3.12-slim; no model call. Nothing here is a result."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import testwriter
from blamingo_auditor.runner import Inherits, RunState, TestOutcome
from blamingo_auditor.split_runner import SplitRunner, docker_transport
from blamingo_auditor.testwriter import (
    REQUIREMENT_RULES, SPLIT_RULE, Basis, CodeRuns, WriterAnswer, requirements_writing_prompt,
)
from tests import test_jobs
from tests.test_import_paths import BASE_IMAGE, docker_has, write_tree

CLIENT = '''\
import http.client
import threading
import time
import urllib.request


def fetch(url):
    with urllib.request.urlopen(url, timeout=5) as answer:
        return answer.read()


def pause_then(seconds, value):
    time.sleep(seconds)
    return value
'''

SERVER_ON_THE_TEST_SIDE = '''\
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import client


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *arguments):
        pass


def test_fetch_from_a_server_of_the_test():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert client.fetch(f"http://127.0.0.1:{server.server_address[1]}/") == b"ok"
    finally:
        server.shutdown()
'''

MADE_WHERE_THE_CODE_RUNS = '''\
import client

ANSWER = b"HTTP/1.1 200 OK\\r\\nContent-Length: 2\\r\\nConnection: close\\r\\n\\r\\nok"


def test_fetch_from_a_socket_made_through_the_code():
    listening = client.http.client.socket.socket()
    listening.bind(("127.0.0.1", 0))
    listening.listen(1)
    listening.settimeout(20)
    port = listening.getsockname()[1]
    request = client.threading.Thread(target=client.fetch, args=(f"http://127.0.0.1:{port}/",), daemon=True)
    request.start()
    try:
        connection, _ = listening.accept()
        assert connection.recv(65536).startswith(b"GET / ")
        connection.sendall(ANSWER)
        connection.close()
    finally:
        listening.close()
    request.join(20)
    assert not request.is_alive()
'''

# A reply of the writer in the forms the rule names; the claim lines are the ones the requirement prompt asks for.
IN_THE_RULE_S_FORMS = '''\
import client


def test_a_socket_and_a_thread_made_through_the_code():
    """A fetch is answered by a socket made where the code runs.

    Checks the answer on: R1
    """
    listening = client.http.client.socket.socket()
    request = client.threading.Thread(target=client.fetch, args=("http://127.0.0.1:1/",), daemon=True)
    assert listening.fileno() >= 0
    assert not request.is_alive()
'''

CHANGES_ITS_WORKING_FOLDER = '''\
import contextlib
import os

import client


def test_a_report_in_the_working_folder(monkeypatch, tmp_path):
    """A fetch writes its answer in the working folder.

    Checks the answer on: R1
    """
    monkeypatch.chdir(tmp_path)
    os.chdir(tmp_path)
    with contextlib.chdir(tmp_path):
        assert client.pause_then(0, "done") == "done"
'''


ANSWERS = [WriterAnswer("R1", "Add transfers.", Basis.Stated)]


def reply(source: str) -> str:
    return json.dumps({"files": {"tests/test_client.py": source}})


class TheWriterIsTold(unittest.TestCase):
    def test_the_split_rule_is_in_the_prompt_only_when_the_code_runs_apart_from_the_tests(self):
        apart = requirements_writing_prompt("Add transfers.", ANSWERS, "notes", code_runs=CodeRuns.Apart)
        self.assertIn(REQUIREMENT_RULES, apart)
        self.assertIn(SPLIT_RULE, apart)
        for words in ("another process", "no network", "working folder"):
            self.assertIn(words, SPLIT_RULE)

        with_the_tests = requirements_writing_prompt("Add transfers.", ANSWERS, "notes", code_runs=CodeRuns.WithTheTests)
        self.assertEqual(requirements_writing_prompt("Add transfers.", ANSWERS, "notes"), with_the_tests)
        self.assertIn(REQUIREMENT_RULES, with_the_tests)
        self.assertNotIn(SPLIT_RULE, with_the_tests)
        self.assertNotIn("another process", with_the_tests)

    def test_the_rule_forbids_a_server_only_on_the_tests_side_and_keeps_a_socket_made_through_the_code(self):
        self.assertIn("never start a server or listen on a port on the test's side", SPLIT_RULE)
        self.assertNotIn("in the test for the code", SPLIT_RULE)
        self.assertIn("`module.socket.socket()`", SPLIT_RULE)

    def test_the_rule_asks_for_queued_work_driven_inside_a_call_where_the_ticket_allows_it_and_no_more(self):
        self.assertIn("drive that work inside one of the test's calls to the code", SPLIT_RULE)
        self.assertIn("and the ticket allows it", SPLIT_RULE)
        self.assertIn("is still called while the test sleeps or polls", SPLIT_RULE)

    def test_the_prompt_names_no_patch_the_writer_s_own_check_refuses(self):
        # Review A11: the rule recommended `monkeypatch.setattr`, which `behaviour_faults` refuses as PatchesInternals.
        apart = requirements_writing_prompt("Add transfers.", ANSWERS, "notes", code_runs=CodeRuns.Apart)
        for call in sorted(testwriter.PATCH_CALLS):
            self.assertNotIn(call, apart)

    def test_a_suite_in_the_rule_s_forms_is_accepted_by_the_writer_s_own_check(self):
        written = testwriter.write_tests_for_requirements(
            "Add transfers.", ANSWERS, "notes", lambda prompt: reply(IN_THE_RULE_S_FORMS), code_runs=CodeRuns.Apart,
        )
        self.assertEqual(list(written.files), ["tests/test_client.py"])

    def test_a_test_that_changes_its_working_folder_is_refused_only_when_the_code_runs_apart(self):
        allowed = testwriter.allowed_text("Add transfers.", [answer.decision for answer in ANSWERS])
        self.assertEqual(
            [(fault.fault, fault.detail)
             for fault in testwriter.behaviour_faults(CHANGES_ITS_WORKING_FOLDER, allowed, CodeRuns.Apart)],
            [(testwriter.ApartFault.ChangesWorkingFolder, "monkeypatch.chdir"),
             (testwriter.ApartFault.ChangesWorkingFolder, "os.chdir"),
             (testwriter.ApartFault.ChangesWorkingFolder, "contextlib.chdir")],
        )
        self.assertEqual(testwriter.behaviour_faults(CHANGES_ITS_WORKING_FOLDER, allowed), ())
        with self.assertRaises(testwriter.TestsRefused) as refused:
            testwriter.write_tests_for_requirements(
                "Add transfers.", ANSWERS, "notes", lambda prompt: reply(CHANGES_ITS_WORKING_FOLDER),
                code_runs=CodeRuns.Apart,
            )
        self.assertEqual({fault.fault for fault in refused.exception.faults["tests/test_client.py"]},
                         {testwriter.ApartFault.ChangesWorkingFolder})
        testwriter.write_tests_for_requirements(
            "Add transfers.", ANSWERS, "notes", lambda prompt: reply(CHANGES_ITS_WORKING_FOLDER),
        )


class JobSealTellsTheWriter(unittest.TestCase):
    """`job-seal` gives the writer the split rule under `--runner split` and not under `container` or `local`."""

    write = test_jobs.JobsTest.write
    job = test_jobs.JobsTest.job

    def setUp(self):
        if not docker_has(BASE_IMAGE):
            raise AssertionError(f"These tests need docker and the image {BASE_IMAGE}: docker pull {BASE_IMAGE}")
        test_jobs.JobsTest.setUp(self)
        self.settings = self.write("settings.json", json.dumps(
            {"made/up": {"python": "python3", "user": "0:0", "environment": {}}}
        ))

    def writer_prompts(self, task: str, *runner: object) -> list[str]:
        prompts = []
        made = testwriter.requirements_writing_prompt

        def recorded(*arguments, **keywords):
            prompts.append(made(*arguments, **keywords))
            return prompts[-1]

        self.assertEqual(test_jobs.JobsTest.start(self, task)[0], 0)
        answers = self.write(f"{task}.answers.json", json.dumps({"answered_by": "made-up-person", "answers": [
            {"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True},
        ]}))
        with mock.patch.object(testwriter, "requirements_writing_prompt", recorded):
            status, sealed = self.job(
                "job-seal", "--task", task, "--answers", answers, "--base-workspace", self.root / "base",
                "--vault", self.vault, "--public-key", self.root / "vault.public.pem", "--private-key-env",
                test_jobs.VAULT_KEY, "--at", "2026-12-07T10:00:00Z", "--cap-usd", 0,
                "--replies", self.root / "seal.replies.json", "--timeout", 300, *runner,
            )
        # python:3.12-slim has no pytest, so under container the checks at the seal cannot run; the writer was asked.
        self.assertIn(sealed["state"], ("Sealed", "ChecksCouldNotBeMade"), sealed)
        self.assertEqual(len(prompts), 1)
        return prompts

    def test_under_split_the_writer_is_told_the_code_runs_apart(self):
        (prompt,) = self.writer_prompts("W-1", "--runner", "split", "--image", BASE_IMAGE, "--settings", self.settings)
        self.assertIn(SPLIT_RULE, prompt)

    def test_under_container_and_local_the_writer_is_not(self):
        (container,) = self.writer_prompts("W-2", "--runner", "container", "--image", BASE_IMAGE,
                                           "--settings", self.settings)
        (local,) = self.writer_prompts("W-3", "--runner", "local")
        for prompt in (container, local):
            self.assertIn(REQUIREMENT_RULES, prompt)
            self.assertNotIn("another process", prompt)


class WhatTheRuleSaysHolds(unittest.TestCase):
    def setUp(self):
        if not docker_has(BASE_IMAGE):
            raise AssertionError(f"These tests need docker and the image {BASE_IMAGE}: docker pull {BASE_IMAGE}")
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.workspace = write_tree(Path(scratch.name) / "workspace", {"client.py": CLIENT})
        self.runner = SplitRunner(docker_transport(BASE_IMAGE, "/usr/local/bin/python"),
                                  inherits=Inherits.OnlyPlainVariables)

    def outcomes(self, suite: str) -> dict[str, TestOutcome]:
        result = self.runner.run(self.workspace, {"tests/test_client.py": suite}, 300)
        self.assertEqual(result.state, RunState.Completed, result.detail)
        return {test_id.split("::")[1]: outcome for test_id, outcome in result.outcomes.items()}

    def test_a_server_the_test_starts_on_its_own_side_cannot_be_reached_by_the_code(self):
        self.assertEqual(self.outcomes(SERVER_ON_THE_TEST_SIDE),
                         {"test_fetch_from_a_server_of_the_test": TestOutcome.Failed})

    def test_a_socket_made_through_the_code_works(self):
        self.assertEqual(self.outcomes(MADE_WHERE_THE_CODE_RUNS), {
            "test_fetch_from_a_socket_made_through_the_code": TestOutcome.Passed,
        })


if __name__ == "__main__":
    unittest.main()
