"""The resource of the Foundry key file must be a plain host label, so the URL made of it can only name a host under
`services.ai.azure.com` (#409). Made-up keys in temporary files; nothing leaves the machine and no model is called."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import cli, foundry
from blamingo_auditor.model import Price, Spend, json_call
from tests import test_cases as made_up_replay
from tests.test_foundry import MADE_UP_KEY, SCHEMA, Answer, FakeEndpoint

PRICE = Price(usd_per_million_input=4.0, usd_per_million_output=20.0)
NOT_HOST_LABELS = {
    "a hash": "made-up#resource",
    "a lone hash": "#",
    "an at sign": "made-up@resource",
    "a slash": "made-up/resource",
    "a full URL": "https://made-up-resource.services.ai.azure.com/anthropic/",
    "a trailing slash": "made-up-resource/",
    "a dot": "made-up.resource",
    "a space": "made up",
    "a leading hyphen": "-made-up",
    "a trailing hyphen": "made-up-",
    "64 characters": "a" * 64,
    "a letter outside ASCII": "made-up-résource",
    "the key with a slash": MADE_UP_KEY + "/",
}
HOST_LABELS = ("made-up-resource", "a", "A1", "a" * 63, "0-0")


class ResourceIsAHostLabel(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def key_file(self, resource: str) -> Path:
        path = self.folder / "foundry.env"
        path.write_text(f"ANTHROPIC_FOUNDRY_RESOURCE={resource}\nANTHROPIC_FOUNDRY_API_KEY={MADE_UP_KEY}\n",
                        encoding="utf-8")
        os.chmod(path, 0o600)
        return path

    def test_a_resource_that_is_not_a_host_label_is_refused_by_name_and_the_message_never_holds_the_key(self):
        for case, resource in NOT_HOST_LABELS.items():
            with self.subTest(case=case):
                path = self.key_file(resource)
                with self.assertRaises(foundry.FoundryResourceNotAHostLabel) as raised:
                    foundry.read_settings(path)
                self.assertIsInstance(raised.exception, foundry.FoundryFileUnusable)
                message = str(raised.exception)
                self.assertIn(str(path), message)
                self.assertIn(foundry.RESOURCE, message)
                self.assertNotIn(MADE_UP_KEY, message)

    def test_a_host_label_gives_the_url_of_that_host(self):
        for resource in HOST_LABELS:
            with self.subTest(resource=resource):
                settings = foundry.read_settings(self.key_file(resource))
                self.assertEqual(settings.base_url, f"https://{resource}.services.ai.azure.com/anthropic/")
                self.assertNotIn(MADE_UP_KEY, repr(settings))

    def test_replay_cases_with_such_a_file_is_a_wrong_argument_that_never_shows_the_key(self):
        (self.folder / "trees" / "t-1" / "base").mkdir(parents=True)
        cases_file = self.folder / "cases.json"
        cases_file.write_text(json.dumps([made_up_replay.engine_case("t-1", [])]), encoding="utf-8")
        printed, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors), \
                self.assertRaises(SystemExit) as exited:
            cli.main([
                "replay-cases", "--cases", str(cases_file), "--tasks", "t-1", "--trees", str(self.folder / "trees"),
                "--out", str(self.folder / "out"), "--cap-usd", "1", "--runner", "local",
                "--foundry-file", str(self.key_file(MADE_UP_KEY + "/")),
            ])
        self.assertEqual(exited.exception.code, 2)
        self.assertEqual(printed.getvalue(), "")
        self.assertIn(foundry.RESOURCE, errors.getvalue())
        self.assertNotIn(MADE_UP_KEY, errors.getvalue())
        self.assertFalse((self.folder / "out").exists())


class BaseUrlOfTheEnvironmentIsIgnored(unittest.TestCase):
    def test_the_requests_go_to_the_url_of_the_settings_whatever_ANTHROPIC_FOUNDRY_BASE_URL_says(self):
        endpoint = FakeEndpoint(Answer.FullReply)
        self.addCleanup(endpoint.close)
        elsewhere = FakeEndpoint(Answer.FullReply)
        self.addCleanup(elsewhere.close)
        variables = {
            "ANTHROPIC_FOUNDRY_BASE_URL": f"http://127.0.0.1:{elsewhere.server.server_port}/anthropic/",
            "ANTHROPIC_FOUNDRY_RESOURCE": "made-up-elsewhere",
        }
        with mock.patch.dict(os.environ, variables):
            post = foundry.foundry_post(endpoint.settings, "high")
            reply = json_call(post, "made-up-model", 4_000, PRICE, Spend(), 1.0, SCHEMA)("the prompt")

        self.assertEqual(reply, '{"answer": "yes"}')
        self.assertEqual((len(endpoint.requests), len(elsewhere.requests)), (1, 0))


if __name__ == "__main__":
    unittest.main()
