"""The engine starts only its own copy of one Claude Code version, and that version is a recorded setting.

No agent is started. The programs installed here are made-up scripts that print a version the way `claude --version`
does. RECORDED_INIT is the first line of a real session of Claude Code 2.1.326 on a Linux VM, cut down to the fields the
engine reads.
"""

import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import agentbinary, modelcall
from blamingo_engine.agent import AttemptSpec, Limits, SessionFiles, agent_command, agent_env, reported_version
from blamingo_engine.agentbinary import AgentBinaryChanged, AgentBinaryMissing, Installed, InstallRefused
from blamingo_engine.config import CLAUDE_CODE_VERSION, ENGINE_DIR, load_agent_config
from blamingo_engine.prove import judge
from blamingo_engine.report import comparison, label_summary
from blamingo_engine.runset import check_label_settings
from blamingo_engine.states import Effort, ShellAccess, TestCommandInPrompt, VerdictReason
from blamingo_engine.store import RunPaths
from blamingo_engine.variants import load_variant
from madeupkey import made_up_key_file

RECORDED_INIT = {"type": "system", "subtype": "init", "model": "claude-opus-5-5", "claude_code_version": "2.1.326"}


def made_up_program(folder: Path, name: str, version: str) -> Path:
    program = folder / name
    program.write_text(f"#!/bin/sh\necho '{version} (Claude Code)'\n")
    program.chmod(0o755)
    return program


class OwnedCopy(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        patched = mock.patch.object(agentbinary, "BINARIES_DIR", self.folder / "owned")
        patched.start()
        self.addCleanup(patched.stop)
        self.source = made_up_program(self.folder, "from-the-updater", CLAUDE_CODE_VERSION)

    def test_a_missing_copy_is_named_with_the_command_that_installs_it(self):
        with self.assertRaises(AgentBinaryMissing) as missing:
            agentbinary.owned()
        self.assertIn(f"blamingo-engine agent install --from <path of a Claude Code {CLAUDE_CODE_VERSION} binary>",
                      str(missing.exception))
        self.assertIn(str(self.folder / "owned" / CLAUDE_CODE_VERSION / "claude"), str(missing.exception))

    def test_install_copies_once_and_the_copy_does_not_follow_its_source(self):
        how, binary = agentbinary.install(self.source)
        self.assertEqual((how, binary.version), (Installed.COPIED, CLAUDE_CODE_VERSION))
        self.assertEqual(binary.path, self.folder / "owned" / CLAUDE_CODE_VERSION / "claude")
        self.assertFalse(binary.path.is_symlink())
        self.assertEqual(agentbinary.install(self.source), (Installed.ALREADY_INSTALLED, binary))
        # What the updater did on 2026-11-16: the name the copy was made from now holds a newer version, or nothing.
        made_up_program(self.folder, "from-the-updater", "9.9.9")
        self.assertEqual(agentbinary.owned(), binary)
        self.assertEqual(agentbinary.version_of(binary.path), CLAUDE_CODE_VERSION)
        self.source.unlink()
        self.assertTrue(agentbinary.unchanged(binary))

    def test_install_refuses_a_program_of_another_version(self):
        other = made_up_program(self.folder, "newer", "2.1.327")
        with self.assertRaises(InstallRefused) as refused:
            agentbinary.install(other)
        self.assertIn("reports version 2.1.327", str(refused.exception))
        self.assertFalse((self.folder / "owned").exists())

    def test_install_refuses_another_file_under_the_same_version(self):
        agentbinary.install(self.source)
        rebuilt = made_up_program(self.folder, "rebuilt", CLAUDE_CODE_VERSION)
        rebuilt.write_text(rebuilt.read_text() + "# another build\n")
        with self.assertRaises(InstallRefused):
            agentbinary.install(rebuilt)

    def test_a_copy_that_was_replaced_is_refused(self):
        _, binary = agentbinary.install(self.source)
        binary.path.chmod(0o755)
        binary.path.write_text("#!/bin/sh\necho '9.9.9 (Claude Code)'\n")
        self.assertFalse(agentbinary.unchanged(binary))
        with self.assertRaises(AgentBinaryChanged):
            agentbinary.owned()


class NothingFromPath(unittest.TestCase):
    def test_the_agent_command_starts_the_owned_copy_by_its_absolute_path(self):
        agent = load_agent_config("claude-code")
        binary = agentbinary.AgentBinary(CLAUDE_CODE_VERSION, Path("/owned/2.1.326/claude"), "0" * 64)
        spec = AttemptSpec("label", 1, agent.model, Effort.MEDIUM, binary, Limits(30, 1.0, 900), load_variant("none"),
                           ShellAccess.TEST_COMMAND_ONLY, TestCommandInPrompt.NAMED)
        command = agent_command(agent, spec, "the task", Path("/t/bash"), SessionFiles(Path("/t/session")), Path("/t/ws"))
        self.assertEqual(command[0], "/owned/2.1.326/claude")
        self.assertNotIn("claude", command[1:])

    def test_no_command_template_names_a_program_to_look_up(self):
        agents = [tomllib.loads(path.read_text())["command"] for path in (ENGINE_DIR / "agents").glob("*.toml")]
        for command in (*agents, modelcall.COMMAND):
            self.assertEqual(command[0], "{binary}")

    def test_the_updater_is_off_for_the_agent_and_for_a_model_call(self):
        with made_up_key_file():
            self.assertEqual(agent_env(Path("/t/bash"), Path("/t/ws.claude-tmp"))["DISABLE_AUTOUPDATER"], "1")
            self.assertEqual(modelcall.call_env()["DISABLE_AUTOUPDATER"], "1")


def attempt(label: str, number: int, outcome: str, **settings) -> dict:
    return {"id": f"{label}-{number}", "label": label, "number": number, "model": "claude-opus-5-5", "effort": "medium",
            **settings, "status": {"state": "Graded", "outcome": outcome}, "cost": {"kind": "Measured", "usd": 0.02}}


class VersionIsASetting(unittest.TestCase):
    SETTINGS = {"agent": "claude-code", "model": "claude-opus-5-5", "effort": "medium", "claude_code_version": "2.1.326"}

    def test_the_version_is_read_from_the_first_line_of_the_session(self):
        self.assertEqual(reported_version(json.dumps(RECORDED_INIT) + "\n"), "2.1.326")
        self.assertIsNone(reported_version('{"type": "result"}\nnot json\n'))

    def test_label_refuses_another_version_and_an_attempt_without_a_recorded_one(self):
        same = {"id": "t-1", "attempts": [{"label": "pilot", **self.SETTINGS}]}
        check_label_settings([same], "pilot", self.SETTINGS)
        without = {k: v for k, v in self.SETTINGS.items() if k != "claude_code_version"}
        for stored, shown in (({**without, "claude_code_version": "2.1.296"}, "2.1.296"), (without, "NotRecorded")):
            task = {"id": "t-1", "attempts": [{"label": "pilot", **stored}]}
            with self.assertRaises(SystemExit) as refused:
                check_label_settings([task], "pilot", self.SETTINGS)
            self.assertIn(f"'claude_code_version': ('{shown}', '2.1.326')", str(refused.exception))

    def test_prove_does_not_judge_arms_of_different_versions(self):
        for base, fix, holds in (("2.1.326", "2.1.326", True), ("2.1.296", "2.1.326", False), (None, "2.1.326", False),
                                 (None, None, True)):
            def with_version(version):
                return {"claude_code_version": version} if version else {}
            tasks = [{"id": f"made-up-{i}", "attempts": [attempt("base", n, "Fail", **with_version(base)) for n in (1, 2)]
                      + [attempt("fix", n, "Pass", **with_version(fix)) for n in (1, 2)]} for i in range(24)]
            verdict = judge(comparison(tasks, ["base", "fix"]))
            self.assertEqual(verdict["reason"] != VerdictReason.SETTINGS_DIFFER, holds, (base, fix))
            self.assertEqual(verdict["figures"]["settings"]["fix"]["claude_code_version"], [fix or "NotRecorded"])

    def test_one_arm_that_mixes_versions_is_not_judged(self):
        tasks = [{"id": f"made-up-{i}",
                  "attempts": [attempt("base", n, "Fail", claude_code_version="2.1.326") for n in (1, 2)]
                  + [attempt("fix", 1, "Pass", claude_code_version="2.1.296"),
                     attempt("fix", 2, "Pass", claude_code_version="2.1.326")]} for i in range(24)]
        c = comparison(tasks, ["base", "fix"])
        self.assertEqual(c["per_arm"]["fix"]["claude_code_version"], ["2.1.296", "2.1.326"])
        self.assertEqual(judge(c)["reason"], VerdictReason.SETTINGS_DIFFER)

    def test_report_names_the_version_of_a_label(self):
        task = {"id": "made-up-1", "changes": [], "attempts": [attempt("new", 1, "Pass", claude_code_version="2.1.326"),
                                                 attempt("old", 1, "Pass")]}
        paths = RunPaths(Path("/made-up-run"))
        self.assertEqual(label_summary(paths, [task], "new")["claude_code_version"], ["2.1.326"])
        self.assertEqual(label_summary(paths, [task], "old")["claude_code_version"], ["NotRecorded"])

    def test_a_model_call_records_the_version_and_the_copy_it_ran(self):
        binary = agentbinary.AgentBinary(CLAUDE_CODE_VERSION, Path("/owned/claude"), "a" * 64)
        with made_up_key_file():
            made = modelcall.call("step", "claude-sonnet-5-5", binary, "system", "x" * (modelcall.MAX_PROMPT_BYTES + 1), {},
                                  modelcall.Budget(1.0), Path("/unused"))
        self.assertEqual((made.record["claude_code_version"], made.record["agent_binary_sha256"]),
                         (CLAUDE_CODE_VERSION, "a" * 64))
        self.assertEqual(modelcall.versions([made.record, {"step": "stored before"}]), f"{CLAUDE_CODE_VERSION}, NotRecorded")


if __name__ == "__main__":
    unittest.main()
