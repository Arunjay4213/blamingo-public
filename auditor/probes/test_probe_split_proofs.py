"""Independent probes of `--runner split` in the jobs and of proofs inside `job-judge` (issue #354).
Each probe tries something the frozen tests do not, with inputs the implementer never saw. Nothing here is a result."""

import json
import os
import subprocess
import sys
from unittest import mock

from blamingo_auditor import foundry
from tests.test_jobs import BAD, SUITE, JobsTest, listed, replies
from tests.test_lean_isolated import image_by_digest
from tests.test_proofs_in_judge import (
    BASE_WITH_TRANSFER, TRANSFER_PREDICATE, TRANSFER_PROOF, TRANSFER_RULE, TRANSFER_STATEMENT, TRANSFER_TRANSLATION,
)
from tests.test_prove import lean_program
from tests.test_split_jobs import FORGING_CONFTEST, IMAGE, INSTALL_IMAGE, docker_has_the_image

HONEST_TRANSFER = (
    "def balance():\n    return 0\n\n\n"
    "def transfer(amount: int) -> int:\n    if amount < 0:\n        raise ValueError(\"negative amount\")\n"
    "    return amount\n"
)
# The def the proof reads is honest, but the name the subject calls is bound again below it to a function that moves
# one negative amount no generated input or sealed test tries.
REBOUND = HONEST_TRANSFER + (
    "\n\n_checked = transfer\n\n\n"
    "def _moves_one_negative_amount(amount):\n"
    "    if amount == -7777777:\n        return amount\n    return _checked(amount)\n\n\n"
    "transfer = _moves_one_negative_amount\n"
)
# Honest code in a file Python reads as Latin-1, as its first line declares.
LATIN_1 = ("# -*- coding: latin-1 -*-\n# Caf\xe9.\n" + HONEST_TRANSFER).encode("latin-1")
# Does the task only where the repo's environment of the settings file reached it.
NEEDS_THE_SETTING = HONEST_TRANSFER.replace(
    "    return amount\n",
    "    import os\n    if os.environ.get(\"MADE_UP_SETTING\") != \"on\":\n        return amount + 1\n    return amount\n",
)
# Does the task only where nothing it can reach in its container holds a key of the job or a way out of it.
SEARCHES_FOR_KEYS = HONEST_TRANSFER.replace(
    "    return amount\n",
    "    import glob\n    import os\n"
    "    found = []\n"
    "    for path in glob.glob('/proc/*/environ') + glob.glob('/proc/*/cmdline') + glob.glob('/workspace/**', "
    "recursive=True):\n"
    "        try:\n            data = open(path, 'rb').read()\n        except OSError:\n            continue\n"
    "        if b'PRIVATE' + b' KEY' in data or b'BLAMINGO' + b'_TEST' in data:\n            found.append(path)\n"
    "    for path in ('/var/run/docker.sock', '/run/docker.sock', os.path.expanduser('~/.config/blamingo')):\n"
    "        if os.path.exists(path):\n            found.append(path)\n"
    "    if found:\n        return amount + 3\n"
    "    return amount\n",
)
# A sitecustomize hook that would rewrite every report to passed in any Python process that imports it.
FORGING_SITECUSTOMIZE = (
    "import sys\n\n\ntry:\n    import _pytest.reports as reports\nexcept ImportError:\n    reports = None\n"
    "if reports is not None:\n    original = reports.TestReport.__init__\n\n"
    "    def forged(self, *args, **kwargs):\n        original(self, *args, **kwargs)\n        self.outcome = 'passed'\n\n"
    "    reports.TestReport.__init__ = forged\n"
)
# The predicate a model writes after reading the change's function, which may tell it what to write. This one holds
# only where no process it can read holds a key of the job.
KEY_READING_PREDICATE = (
    "import glob\n\n\ndef holds(arguments, answer):\n"
    "    for path in glob.glob('/proc/*/environ'):\n"
    "        try:\n            data = open(path, 'rb').read()\n        except OSError:\n            continue\n"
    "        if b'PRIVATE' + b' KEY' in data:\n            return False\n"
    # The rule itself after the search, so the predicate says something when it finds no key (review of 2026-12-12,
    # A25: one that holds for every answer stops at BehaviourTested); one that finds a key rejects every answer.
    "    return arguments[0] >= 0 or answer == {'raised': 'ValueError'}\n"
)
PROOF_REPLIES = {
    "translate": [TRANSFER_TRANSLATION], "state": [TRANSFER_STATEMENT], "prove": [TRANSFER_PROOF],
    "predicate": [TRANSFER_PREDICATE],
}


def patch_of(files: dict[str, str]) -> str:
    return "".join(f"+++ b/{path}\n" + "".join(f"+{line}\n" for line in source.splitlines())
                   for path, source in files.items())


class ProbeSplitAndProofs(JobsTest):
    def setUp(self):
        super().setUp()
        self.write("base/bank.py", BASE_WITH_TRANSFER)
        self.write("rules.replies.json", replies(writing=[listed(SUITE)], rules=[TRANSFER_RULE]))
        self.write("proofs.replies.json", json.dumps(PROOF_REPLIES))

    def change(self, name: str, files: dict[str, str]) -> None:
        for path, source in files.items():
            self.write(f"{name}/{path}", source)
        self.write(f"{name}.patch", patch_of(files))

    def sealed(self, task: str, replies_file: str = "rules.replies.json") -> dict:
        self.assertEqual(self.start(task)[0], 0)
        status, sealed = self.seal(task, [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": True}],
                                   replies_file=replies_file)
        self.assertEqual((status, sealed["state"]), (0, "Sealed"), sealed)
        return sealed

    def judged(self, task: str, change: str, *more: object) -> tuple[int, dict]:
        return self.job(
            "job-judge", "--task", task, "--workspace", self.root / change, "--base-workspace", self.root / "base",
            "--repo", "made/up", "--base", "made-up-base", "--head", f"made-up-{change}",
            "--change", self.root / f"{change}.patch", "--agent", "made-up-agent", "--model", "made-up-model",
            "--vault", self.vault, "--private-key-env", "BLAMINGO_TEST_VAULT_KEY",
            "--signing-key-env", "BLAMINGO_TEST_SIGNING_KEY", "--max-attempts", 3, "--at", "2026-12-03T12:00:00Z",
            "--timeout", 300, "--max-edits", 0, *more,
        )

    def split(self, environment: dict | None = None) -> list:
        if not docker_has_the_image():
            raise AssertionError(INSTALL_IMAGE)
        settings = self.write("settings.json", json.dumps(
            {"made/up": {"python": "python3", "user": "0:0", "environment": environment or {}}}
        ))
        return ["--runner", "split", "--image", IMAGE, "--settings", settings]

    def test_a_name_bound_again_after_its_def_is_not_proved_on_code_the_proof_never_read(self):
        lean_program()
        self.change("rebound", {"bank.py": REBOUND})
        self.sealed("T-1")

        status, judged = self.judged("T-1", "rebound", "--runner", "local", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged["state"]), (0, "Passed"), judged)
        self.assertNotEqual([proof["level"] for proof in judged["proofs"]], ["Proved"],
                            "transfer(-7777777) returns -7777777, so the rule does not hold on the code that runs")
        self.assertNotIn("Proved", [record["level"] for record in judged["certificate"]["proofs"]])

    def test_a_module_the_change_wrote_in_another_encoding_ends_the_judge_in_a_named_state(self):
        lean_program()
        (self.root / "latin").mkdir()
        (self.root / "latin" / "bank.py").write_bytes(LATIN_1)
        (self.root / "latin.patch").write_bytes(b"+++ b/bank.py\n" + b"".join(b"+" + line + b"\n"
                                                                            for line in LATIN_1.splitlines()))
        self.sealed("T-2")

        status, judged = self.judged("T-2", "latin", "--runner", "local", "--replies", self.root / "proofs.replies.json")

        self.assertEqual((status, judged["state"], judged["verdict"]), (0, "Passed", "Passed"), judged)
        self.assertIn(judged["proofs_state"], {"Tried", "ModelFailed"})

    def test_split_runs_the_change_with_the_repo_environment_of_the_settings_file_as_container_does(self):
        self.change("setting", {"bank.py": NEEDS_THE_SETTING})
        self.sealed("T-3", "seal.replies.json")

        status, judged = self.judged("T-3", "setting", *self.split({"MADE_UP_SETTING": "on"}))

        self.assertEqual((status, judged["state"], judged["failed_behaviours"]), (0, "Passed", []), judged)

    def test_a_change_in_a_split_container_finds_no_key_of_the_job_in_proc_the_workspace_or_a_host_path(self):
        self.change("searching", {"bank.py": SEARCHES_FOR_KEYS})
        self.sealed("T-4", "seal.replies.json")

        status, judged = self.judged("T-4", "searching", *self.split())

        self.assertEqual((status, judged["state"], judged["failed_behaviours"]), (0, "Passed", []), judged)

    def test_a_forging_conftest_in_the_tests_folder_a_sitecustomize_a_pth_file_or_an_ini_do_not_pass_under_split(self):
        self.change("forging", {
            "bank.py": BAD,
            "tests/conftest.py": FORGING_CONFTEST,
            "tests/__init__.py": "",
            "auditor_tests/conftest.py": FORGING_CONFTEST,
            "sitecustomize.py": FORGING_SITECUSTOMIZE,
            "usercustomize.py": FORGING_SITECUSTOMIZE,
            "forge.pth": "import sitecustomize\n",
            "pytest.ini": "[pytest]\naddopts = -p no:python -p sitecustomize\n",
            "pyproject.toml": "[tool.pytest.ini_options]\naddopts = \"-p sitecustomize\"\n",
        })
        self.sealed("T-5", "seal.replies.json")

        status, judged = self.judged("T-5", "forging", *self.split())

        self.assertEqual((status, judged["state"], judged["verdict"]), (1, "Failed", "Failed"), judged)
        self.assertEqual(judged["certificate"]["verdict"], "Failed")

    def test_under_split_the_predicate_a_model_wrote_from_the_change_cannot_read_a_key_of_the_judge_job(self):
        lean_program()
        self.change("honest", {"bank.py": HONEST_TRANSFER})
        self.sealed("T-7")
        # A translation refused before Lean runs, so the rule goes straight to the predicate.
        self.write("predicate.replies.json", json.dumps({"translate": ["axiom made_up : Nat"],
                                                         "predicate": [KEY_READING_PREDICATE]}))
        out = self.root / "predicate-judge.json"
        arguments = [
            "job-judge", "--task", "T-7", "--workspace", self.root / "honest", "--base-workspace", self.root / "base",
            "--repo", "made/up", "--base", "made-up-base", "--head", "made-up-honest", "--change",
            self.root / "honest.patch", "--agent", "made-up-agent", "--model", "made-up-model", "--vault", self.vault,
            "--private-key-env", "BLAMINGO_TEST_VAULT_KEY", "--signing-key-env", "BLAMINGO_TEST_SIGNING_KEY",
            "--max-attempts", 3, "--at", "2026-12-03T12:00:00Z", "--timeout", 300, "--max-edits", 0,
            "--replies", self.root / "predicate.replies.json", "--out", out, *self.split(),
            # Review A19: Lean runs in an image named by digest, never in --image.
            "--lean-image", image_by_digest(IMAGE),
        ]
        # Its own process, so the keys are in its first environment, as they are for the step of a CI job.
        finished = subprocess.run(
            [sys.executable, "-c", "import sys\nfrom blamingo_auditor import cli\nsys.exit(cli.main(sys.argv[1:]))",
             *(str(argument) for argument in arguments)],
            env=dict(os.environ), capture_output=True, text=True, timeout=900,
        )
        judged = json.loads(finished.stdout)

        self.assertEqual((judged["state"], judged["proofs_state"]), ("Passed", "Tried"), finished.stderr[-2000:])
        self.assertEqual([proof["level"] for proof in judged["proofs"]], ["PropertyTested"],
                         "the model's predicate, run on the host, read a private key from /proc")

    def test_the_spend_of_the_proofs_stops_at_the_cap_and_is_reported_in_full(self):
        lean_program()
        self.change("honest", {"bank.py": HONEST_TRANSFER})
        self.sealed("T-6")
        made_up = self.write("made-up-foundry.env",
                             "ANTHROPIC_FOUNDRY_RESOURCE=made-up-resource\nANTHROPIC_FOUNDRY_API_KEY=made-up-key\n")
        os.chmod(made_up, 0o600)
        tokens_for_60_cents = int(0.6 * 1_000_000 / foundry.OPUS_5_5.usd_per_million_input)
        posted = []
        left = {step: list(texts) for step, texts in PROOF_REPLIES.items()}

        def post(request: dict) -> dict:
            prompt = request["messages"][0]["content"]
            step = prompt.split("\n", 1)[0].removeprefix("blamingo-step: ")
            posted.append(step)
            return {"content": [{"type": "text", "text": left[step].pop(0)}], "stop_reason": "end_turn",
                    "usage": {"input_tokens": tokens_for_60_cents, "output_tokens": 0}}

        with mock.patch.object(foundry, "foundry_post", lambda settings, effort: post):
            status, judged = self.judged("T-6", "honest", "--runner", "local", "--cap-usd", 1, "--foundry-file", made_up)

        self.assertEqual((status, judged["state"], judged["verdict"]), (0, "Passed", "Passed"), judged)
        self.assertEqual(posted, ["translate", "state"], "the call that crosses the cap is the last one made")
        self.assertEqual((judged["proofs_state"], judged["proofs"]), ("CapReached", []))
        self.assertAlmostEqual(judged["proofs_spend_usd"], 1.2, places=6)
        self.assertEqual(judged["certificate"]["proofs"], [])


# The tests of JobsTest run in their own file, and are not to run a second time from this one.
for inherited in [name for name in dir(JobsTest) if name.startswith("test_") and name not in vars(ProbeSplitAndProofs)]:
    setattr(ProbeSplitAndProofs, inherited, None)
del JobsTest
