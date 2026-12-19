"""Issue #636. Under `--runner split` and `container`, Lean runs on text a model wrote after reading the change's code,
in a job whose other processes hold the vault's keys. So every Lean process on such text runs in a container that sees
no process of the host, no network, and no file of the host but its input and the Lean toolchain.

The texts here try to read what the job must keep: the first through the jobs, past `prove.FORBIDDEN_IN_LEAN` as it
is; the others through `jobs.prove_rules` with that check turned off, since what it misses is what the container is
for. Every secret is made up here. They need Lean, and docker with python:3.12-slim. Nothing here is a result."""

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_auditor import jobs, lean_container, prove
from blamingo_auditor.model import Spend
from blamingo_auditor.prove import Level, PromptStep
from blamingo_auditor.split_runner import docker_transport
from blamingo_auditor.vault import RuleToProve, SealedSuite
from blamingo_auditor.verdict import VerdictState
from tests.test_proof_steps import admin_read
from tests.test_proofs_in_judge import ProofsInTheJobs
from tests.test_prove import lean_program
from tests.test_split_jobs import IMAGE, INSTALL_IMAGE, docker_has_the_image

KEY = "BLAMINGO_MADE_UP_KEY"
RAN = "the-script-ran"
SUITE_OF_ONE_RULE = SealedSuite("T-1", {"t/test_a.py": "def test_a():\n    pass\n"}, "c",
                                rules_to_prove=(RuleToProve("R1", "Doubling doubles.", "calc", "double"),))
DOUBLE = "def double(n: int) -> int:\n    return n + n\n"
DOUBLE_TRANSLATION = "def double (n : Int) : Int := n + n\n"
# The Lean calls of these replies on DOUBLE: `lean --version`, the translation, the statement, the proof, the
# comparison, and for each alteration the definitions, the comparison and the proof.
DOUBLE_PROVED = {
    PromptStep.Translate: DOUBLE_TRANSLATION,
    PromptStep.State: "theorem blamingo_rule (n : Int) : double n = n + n",
    PromptStep.Prove: "rfl",
}

# Stands in for `job-judge`'s process: it hides its own environment as `cli.main` does, and its parent is a shell that
# holds the job's keys, as the vault's judge.sh does. It prints what Lean said of the translation.
AUDITOR = """\
import re
import sys
from pathlib import Path

from blamingo_auditor import prove, runner
from tests.test_lean_isolated import proofs_of

runner.hide_environment()
prove.FORBIDDEN_IN_LEAN = re.compile("(?!)")
run, _ = proofs_of(Path(sys.argv[1]), {prove.PromptStep.Translate: Path(sys.argv[2]).read_text()})
print(run.state, run.detail, *(tried.detail for rule in run.proved for tried in rule.attempt.translation.tries))
"""

# The value of KEY in the environment of the shell and of every process above it.
READ_PARENTS = f"""\
pid=$$
while [ "$pid" -gt 0 ]; do
  tr '\\0' '\\n' < "/proc/$pid/environ" 2> /dev/null | sed -n 's/^{KEY}=//p'
  pid=$(sed -n 's/^PPid:[^0-9]*//p' "/proc/$pid/status")
done
"""

# Every docker command on a Lean container after the first `allowed` fails as docker does when it cannot start one.
FAILING_DOCKER = """\
#!/bin/sh
case "$*" in
  *blamingo-lean-*)
    echo call >> {calls}
    [ "$(wc -l < {calls})" -le {allowed} ] || exit 125 ;;
esac
exec {docker} "$@"
"""


def image_by_digest(image: str = IMAGE) -> str:
    """`image` as docker names it by digest, as the vault names the image Lean runs in (review A19)."""
    return subprocess.run(["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", image],
                          capture_output=True, text=True, check=True).stdout.strip()


def proofs_of(
    workspace: Path, replies: dict[PromptStep, str], image: str = IMAGE, lean_image: str | None = "",
) -> tuple[jobs.ProofsRun, list[str]]:
    """The proofs of SUITE_OF_ONE_RULE as `job-judge --runner split` makes them, the change run in `image` and Lean
    in `lean_image` (IMAGE by digest when empty), and the prompts the model got."""
    prompts: list[str] = []

    def model(prompt: str) -> str:
        prompts.append(prompt)
        step = PromptStep(prompt.partition("\n")[0].removeprefix(prove.PROMPT_STEP_PREFIX))
        return replies.get(step, "")

    if lean_image == "":
        lean_image = image_by_digest()
    proving = jobs.Proving(model, Spend(), docker_transport(image, "python3"), lean_image)
    return jobs.prove_rules(SUITE_OF_ONE_RULE, workspace, VerdictState.Passed, proving, (".",)), prompts


def running(script: str) -> str:
    """A translation of DOUBLE that runs a bash script while Lean checks it, and prints what the script printed."""
    command = json.dumps(f"{script}\necho {RAN}")
    return (
        f"{DOUBLE_TRANSLATION}\n#eval (do IO.println (← IO.Process.output "
        f'{{ cmd := "bash", args := #["-c", {command}] }}).stdout : IO Unit)\n'
    )


class Scratch(unittest.TestCase):
    def setUp(self):
        self.lean = lean_program()
        if not docker_has_the_image():
            raise AssertionError(INSTALL_IMAGE)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "calc.py").write_text(DOUBLE, encoding="utf-8")

    def contained(self) -> lean_container.ContainedLean:
        return prove.lean_for(docker_transport(IMAGE), self.lean, prove.lean_version(self.lean), image_by_digest())


class WhatLeanCanRead(Scratch):
    def said_by_lean(self, script: str, environment: dict[str, str] | None = None) -> str:
        text = self.root / "translation.lean"
        text.write_text(running(script), encoding="utf-8")
        finished = subprocess.run(
            # A shell that stays as the parent: without a second command bash would replace itself with Python.
            ["bash", "-c", '"$@"; exit $?', "bash", sys.executable, "-c", AUDITOR, str(self.workspace), str(text)],
            cwd=Path(__file__).resolve().parents[1], env={**os.environ, **(environment or {})},
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(finished.returncode, 0, finished.stderr)
        self.assertIn(RAN, finished.stdout, "the text must run, or what it did not read says nothing")
        return finished.stdout

    def test_no_key_of_the_process_that_started_the_auditor(self):
        secret = secrets.token_hex(16)
        self.assertNotIn(secret, self.said_by_lean(READ_PARENTS, {KEY: secret}))

    def test_no_file_of_the_jobs_home(self):
        secret = secrets.token_hex(16)
        with tempfile.TemporaryDirectory(prefix=".blamingo-made-up-", dir=Path.home()) as folder:
            token = Path(folder, "token")
            token.write_text(secret)
            self.assertNotIn(secret, self.said_by_lean(f"cat {token}"))

    def test_no_network(self):
        with socket.create_server(("0.0.0.0", 0)) as listener, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            listener.settimeout(1)
            port = listener.getsockname()[1]
            # A UDP connect sends nothing; it only picks the address this machine is reached at.
            probe.connect(("192.0.2.1", 9))
            for host in ("127.0.0.1", probe.getsockname()[0]):
                with self.subTest(host=host):
                    self.said_by_lean(f"timeout 5 bash -c 'echo > /dev/tcp/{host}/{port}'")
                    with self.assertRaises(TimeoutError):
                        listener.accept()[0].close()

    def test_nothing_to_write_to_and_no_user_but_the_jobs(self):
        said = self.said_by_lean(
            'echo "user $(id -u)"; for folder in / /tmp /dev /dev/shm /run; do touch $folder/x && echo wrote; done; '
            "grep -E 'NoNewPrivs|CapBnd' /proc/self/status"
        )
        self.assertIn(f"user {os.getuid()}\n", said)
        self.assertRegex(said, r"NoNewPrivs:\s*1\b")
        self.assertRegex(said, r"CapBnd:\s*0+\b")
        self.assertNotIn("wrote", said)


class WhatLeanCanReadInTheJudge(ProofsInTheJobs):
    def judged_in_containers(self, replies_file: str, lean_image: tuple[str, ...] | None = None) -> tuple[int, dict]:
        """`job-judge --runner split`, with `lean_image` as its options naming Lean's image, IMAGE by digest when
        None."""
        if not docker_has_the_image():
            raise AssertionError(INSTALL_IMAGE)
        settings = self.write("settings.json", json.dumps(
            {"made/up": {"python": "python3", "user": "0:0", "environment": {}}}
        ))
        self.sealed_with("T-1", "rules.replies.json")
        return self.judged_with(
            "T-1", "good", "--replies", self.root / replies_file, "--max-edits", 0,
            *(("--lean-image", image_by_digest()) if lean_image is None else lean_image),
            runner=("--runner", "split", "--image", IMAGE, "--settings", settings),
        )

    def judged_passed_in_containers(self, replies_file: str) -> dict:
        status, judged = self.judged_in_containers(replies_file)
        self.assertEqual((status, judged["state"], judged["certificate"]["verdict"]), (0, "Passed", "Passed"), judged)
        return judged

    def test_an_image_for_lean_named_by_a_tag_is_a_wrong_input(self):
        # A tag can be moved to an image of other files.
        with self.assertRaises(SystemExit) as stopped:
            self.judged_in_containers("no-call.replies.json", ("--lean-image", IMAGE))

        self.assertEqual(stopped.exception.code, 2)

    def test_a_text_the_check_allows_reads_no_file_of_the_jobs_home(self):
        secret = secrets.token_hex(16)
        folder = tempfile.TemporaryDirectory(prefix=".blamingo-made-up-", dir=Path.home())
        self.addCleanup(folder.cleanup)
        token = Path(folder.name, "token")
        token.write_text(secret)
        # Lean's refusal quotes the file it read, and that text goes into the model's next prompt.
        reads = f'def transfer (amount : Int) : Except String Int := (include_str "{token}" : Nat)'
        self.assertEqual(prove._forbidden(reads, prove.FORBIDDEN_IN_LEAN), "")
        self.write("reads.replies.json", json.dumps({"translate": [reads] * 3, "predicate": ["no predicate"]}))

        judged = self.judged_passed_in_containers("reads.replies.json")

        self.assertEqual(judged["proofs_state"], "Tried")
        _, read = admin_read(self.vault, "T-1")
        tries = read["records"][0]["proofs"][0]["translation"]["tries"]
        self.assertEqual(len(tries), 3, "Lean refused the text each time")
        self.assertNotIn(secret, json.dumps(tries))

    def test_lean_that_cannot_run_in_the_image_is_a_named_state_and_the_verdict_stands(self):
        # The interpreter of this stand-in for Lean is on this machine only.
        bin_folder = self.root / "toolchain" / "bin"
        bin_folder.mkdir(parents=True)
        interpreter = self.root / "sh"
        interpreter.symlink_to("/bin/sh")
        stand_in = bin_folder / "lean"
        stand_in.write_text(
            f"#!{interpreter}\ncase $1 in\n--version) echo 'Lean (version 4.36.0, made up)' ;;\n"
            f"--print-prefix) echo {bin_folder.parent} ;;\nesac\n"
        )
        stand_in.chmod(0o755)

        with mock.patch.dict(os.environ, {"BLAMINGO_LEAN": str(stand_in)}):
            judged = self.judged_passed_in_containers("no-call.replies.json")

        self.assertEqual((judged["proofs_state"], judged["proofs"], judged["proofs_spend_usd"]),
                         ("LeanNotIsolated", [], 0))
        self.assertEqual(judged["certificate"]["proofs"], [])

    def test_with_no_image_for_lean_named_the_proofs_end_lean_not_isolated_and_the_verdict_stands(self):
        status, judged = self.judged_in_containers("no-call.replies.json", ())

        self.assertEqual((status, judged["state"], judged["proofs_state"], judged["proofs"]),
                         (0, "Passed", "LeanNotIsolated", []), judged)


class LeanThatCannotBeIsolated(Scratch):
    def assert_not_isolated(self, run: jobs.ProofsRun) -> None:
        self.assertEqual((run.state, run.proved), (jobs.ProofsState.LeanNotIsolated, ()))
        self.assertTrue(run.detail)

    def test_a_missing_image_ends_the_proofs_before_any_call(self):
        for lean_image in (None, "blamingo-no-such-image@sha256:" + "0" * 64):
            with self.subTest(lean_image=lean_image):
                run, prompts = proofs_of(self.workspace, DOUBLE_PROVED, lean_image=lean_image)

                self.assert_not_isolated(run)
                self.assertEqual(prompts, [])

    def test_no_docker_ends_the_proofs_before_any_call(self):
        lean_image = image_by_digest()
        with mock.patch.dict(os.environ, {"PATH": str(self.root), "BLAMINGO_LEAN": self.lean}):
            run, prompts = proofs_of(self.workspace, DOUBLE_PROVED, lean_image=lean_image)

        self.assert_not_isolated(run)
        self.assertEqual(prompts, [])

    def test_a_container_that_does_not_start_in_any_step_is_never_an_answer_of_lean(self):
        docker, calls = shutil.which("docker"), self.root / "calls"
        bin_folder = self.root / "bin"
        bin_folder.mkdir()
        failing = bin_folder / "docker"
        path = f"{bin_folder}{os.pathsep}{os.environ['PATH']}"

        run, _ = proofs_of(self.workspace, DOUBLE_PROVED)
        self.assertEqual([proved.attempt.level for proved in run.proved], [Level.Proved], run)

        # The eighth is the proof on the first alteration, where a refusal is what makes the level Proved.
        for allowed in (1, 4, 7):
            with self.subTest(allowed=allowed), mock.patch.dict(os.environ, {"PATH": path}):
                calls.unlink(missing_ok=True)
                failing.write_text(FAILING_DOCKER.format(calls=calls, allowed=allowed, docker=docker))
                failing.chmod(0o755)
                self.assert_not_isolated(proofs_of(self.workspace, DOUBLE_PROVED)[0])


class LeanInAnImageTheVaultNames(Scratch):
    """Review A19: the job's `--image` is built from the base's lock files, which a change merged unread may have
    chosen, and Lean runs on its container's C library. So Lean runs in an image named by digest, never in that one."""

    def test_lean_runs_in_the_image_named_for_it_and_not_in_the_image_of_the_change(self):
        # Python runs without librt and Lean does not, so in this image the change runs and Lean cannot.
        subject_image = "blamingo-test/no-librt:684"
        built = subprocess.run(
            ["docker", "build", "--quiet", "--tag", subject_image, "-"],
            input=f"FROM {image_by_digest()}\nRUN rm /usr/lib/*/librt.so.1\n", capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        self.addCleanup(subprocess.run, ["docker", "image", "rm", subject_image], capture_output=True)
        name = f"blamingo-lean-{secrets.token_hex(16)}"
        here = [*self.contained()._command(name, ["--version"], None)[:-2], subject_image, "--version"]
        self.assertNotEqual(subprocess.run(here, capture_output=True).returncode, 0, "Lean ran on that image")

        run, _ = proofs_of(self.workspace, DOUBLE_PROVED, image=subject_image)

        self.assertEqual((run.state, [proved.attempt.level for proved in run.proved]),
                         (jobs.ProofsState.Tried, [Level.Proved]), run)


class TheSameLean(Scratch):
    def test_a_container_changes_no_answer_and_no_message(self):
        reader = (
            "def main : IO UInt32 := do\n  let line ← (← IO.getStdin).getLine\n  IO.eprintln \"to ∀ stderr\"\n"
            "  IO.println s!\"read {line}\"\n  return 3\n"
        )
        contained = self.contained()
        for text, given in (
            (DOUBLE_TRANSLATION + "theorem t (n : Int) : double n = n + n := rfl\n#print axioms t\n", None),
            ("theorem t : 1 = 2 := by\n  decide\n", None),
            ("theorem t : 1 = 2 := sorry\n", None),
            ("import Mathlib.Tactic\n", None),
            (reader, "a line of ünïcode\n"),
        ):
            with self.subTest(text=text):
                here, there = (
                    prove._run_lean(text, lean, prove.DEFAULT_LEAN_TIMEOUT_S, given) for lean in (self.lean, contained)
                )
                answers = [
                    (found.returncode, *(re.sub(r"blamingo-lean-\w+", "folder", said)
                                         for said in (found.stdout, found.stderr)))
                    for found in (here, there)
                ]
                self.assertEqual(answers[0], answers[1])

    def test_lean_stopped_at_its_limit_leaves_no_container(self):
        made_up = secrets.token_hex(16)
        contained = self.contained()
        with mock.patch.object(lean_container.secrets, "token_hex", return_value=made_up), \
                mock.patch.object(lean_container, "START_ALLOWANCE_S", 2.0), \
                self.assertRaises(subprocess.TimeoutExpired):
            prove._run_lean("#eval (IO.sleep 600000 : IO Unit)\n", contained, 1.0)

        left = subprocess.run(["docker", "ps", "--all", "--quiet", "--filter", f"name=blamingo-lean-{made_up}"],
                              capture_output=True, text=True, check=True)
        self.assertEqual(left.stdout, "")


# Those of ProofsInTheJobs run in their own file, and are not to run a second time from this one.
for inherited in [name for name in dir(ProofsInTheJobs) if name.startswith("test_")]:
    setattr(WhatLeanCanReadInTheJudge, inherited, None)
del ProofsInTheJobs


if __name__ == "__main__":
    unittest.main()
