"""What an attempt depends on is named by something that cannot move, or is recorded with the result (issue #91).

No container, no agent and no model call. `docker` is replaced where a test would start it. RECORDED_RESULT and
RECORDED_ANSWER are the last result line and the first assistant line of a stored session of Claude Code 2.1.326 on
a Linux VM (cloud-custodian task 11317, attempt 4), cut down to the fields the engine reads.
"""

import dataclasses
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import hostprograms, images, modelcall, proc
from blamingo_engine.agent import PASSED_ENV, agent_env, reported_model_details
from blamingo_engine.agentbinary import AgentBinary
from blamingo_engine.config import ENGINE_DIR, BaseImageNotPinned, load_repo_config
from blamingo_engine.prove import judge
from blamingo_engine.report import comparison
from blamingo_engine.runset import check_label_settings, other_base_lines
from blamingo_engine.states import (FLAGS_OFF, NOT_RECORDED, BaseTag, CandidateState, CostKind, ImageState, RunState,
                                    VerdictReason)
from madeupkey import made_up_key_file

BASE_A = "python:3.12-slim@sha256:" + "a" * 64
BASE_B = "python:3.12-slim@sha256:" + "b" * 64
DATE = "2026-06-01T00:00:00Z"
RECORDED_ANSWER = {"type": "assistant", "message": {
    "model": "claude-opus-5-5", "id": "msg_011Ch7XeeZ4v7K7Us2jp3a1N", "role": "assistant",
    "usage": {"input_tokens": 2, "output_tokens": 16, "service_tier": "standard", "inference_geo": "global",
              "speed": "standard"}}}
RECORDED_RESULT = {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.3838538, "modelUsage": {
    "claude-opus-5-5": {"inputTokens": 44, "outputTokens": 8920, "costUSD": 0.3838538, "contextWindow": 1000000,
                        "maxOutputTokens": 128000, "canonicalModel": "claude-opus-5-5", "provider": "firstParty",
                        "costBasis": "list"}}}


def config(base_image: str):
    return dataclasses.replace(load_repo_config("marshmallow-code/marshmallow"), base_image=base_image)


class BaseImage(unittest.TestCase):
    def test_every_repo_config_names_its_base_image_by_digest(self):
        for path in sorted((ENGINE_DIR / "repos").glob("*.toml")):
            cfg = load_repo_config(path.stem.replace("__", "/", 1))
            self.assertRegex(cfg.base_image, r"@sha256:[0-9a-f]{64}$", path.name)

    def test_a_config_that_names_its_base_by_tag_is_refused(self):
        text = (ENGINE_DIR / "repos" / "marshmallow-code__marshmallow.toml").read_text()
        pinned = load_repo_config("marshmallow-code/marshmallow").base_image
        with tempfile.TemporaryDirectory() as temp, mock.patch("blamingo_engine.config.ENGINE_DIR", Path(temp)):
            (Path(temp) / "repos").mkdir()
            by_tag = "\n".join('base_image = "python:3.12-slim"' if line.startswith("base_image") else line
                               for line in text.splitlines())
            (Path(temp) / "repos" / "made__up.toml").write_text(by_tag)
            with self.assertRaises(BaseImageNotPinned) as refused:
                load_repo_config("made/up")
            self.assertIn("images base", str(refused.exception))
            (Path(temp) / "repos" / "made__up.toml").write_text(text)
            self.assertEqual(load_repo_config("made/up").base_image, pinned)

    def test_two_bases_give_two_image_keys_and_two_bare_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            checkout = Path(temp)
            (checkout / "pyproject.toml").write_text("[project]\nname = 'made-up'\n")
            keys = {base: images.image_key(config(base), checkout, DATE) for base in (BASE_A, BASE_B)}
            self.assertNotEqual(keys[BASE_A], keys[BASE_B])
            self.assertEqual(keys[BASE_A], images.image_key(config(BASE_A), checkout, DATE))
            # The same prepared tag for both, so only the final stage's base differs.
            bare = {base: images._bare_key(config(base), checkout, "blamingo-env/made__up:0") for base in (BASE_A, BASE_B)}
            self.assertNotEqual(bare[BASE_A], bare[BASE_B])

    def test_an_image_built_on_another_base_is_not_taken_for_the_image(self):
        """The reproduction of the bug: the image of base A is on the machine, and the config now names base B."""
        with tempfile.TemporaryDirectory() as temp:
            checkout, records = Path(temp) / "checkout", Path(temp) / "images"
            checkout.mkdir()
            records.mkdir()
            (checkout / "pyproject.toml").write_text("[project]\nname = 'made-up'\n")
            on_machine = {images.image_tag(config(BASE_A), images.image_key(config(BASE_A), checkout, DATE))}
            with mock.patch.object(images, "_has_image", lambda ref: ref in on_machine):
                for base, state in ((BASE_A, ImageState.READY), (BASE_B, ImageState.MISSING)):
                    cfg = config(base)
                    key = images.image_key(cfg, checkout, DATE)
                    self.assertEqual(images.current_state(records, key, images.image_tag(cfg, key)), state, base)

    def test_a_build_labels_the_image_with_its_base_and_keeps_a_record_of_what_it_holds(self):
        contents = {"python": "3.12.16", "system_packages": ["bash 5.2 arm64"], "interpreter_packages": ["pip==26.0"],
                    "environment_packages": ["pytest==9.0.0"], "wheels": []}
        commands: list[list[str]] = []

        def build(cmd, **_kwargs):
            commands.append(cmd)
            return proc.Result(proc.Finish.EXITED, 0, "", "", 1.0)

        with tempfile.TemporaryDirectory() as temp:
            checkout, records = Path(temp) / "checkout", Path(temp) / "images"
            checkout.mkdir()
            (checkout / "pyproject.toml").write_text("[project]\nname = 'made-up'\n")
            cfg, scope = config(BASE_A), images.ImageScope(keep=True)
            with mock.patch.object(images, "_has_image", lambda ref: False), \
                    mock.patch.object(images, "image_id", lambda ref: "" if not commands else "sha256:" + "c" * 64), \
                    mock.patch.object(images.proc, "run", build), \
                    mock.patch.object(images, "read_contents", lambda tag: contents), \
                    mock.patch.object(images, "disk_summary", lambda: ""), mock.patch("builtins.print"):
                image = images.ensure_image(cfg, records, checkout, scope, DATE)
            self.assertEqual((image.state, image.image_id), (ImageState.READY, "sha256:" + "c" * 64))
            self.assertIn(f"blamingo.base={BASE_A}", commands[0])
            record = json.loads(images.build_record_path(records, image.key, image.image_id).read_text())
            self.assertEqual((record["base_image"], record["image_id"], record["contents"]), (BASE_A, image.image_id, contents))
            self.assertIn(f"FROM {BASE_A}", record["dockerfile"])
            # The record of the build is not one of the files a command removes with its images.
            self.assertNotIn(images.build_record_path(records, image.key, image.image_id), scope.records)

    def test_an_image_whose_contents_cannot_be_listed_is_not_ready(self):
        def not_read(tag):
            raise images.ContentsNotRead("exit 1: dpkg-query: not found")

        with tempfile.TemporaryDirectory() as temp:
            checkout, records = Path(temp) / "checkout", Path(temp) / "images"
            checkout.mkdir()
            with mock.patch.object(images, "_has_image", lambda ref: False), \
                    mock.patch.object(images, "image_id", lambda ref: ""), mock.patch.object(images, "_docker"), \
                    mock.patch.object(images.proc, "run", lambda cmd, **_: proc.Result(proc.Finish.EXITED, 0, "", "", 1.0)), \
                    mock.patch.object(images, "read_contents", not_read), \
                    mock.patch.object(images, "disk_summary", lambda: ""), mock.patch("builtins.print"):
                image = images.ensure_image(config(BASE_A), records, checkout, images.ImageScope(keep=True), DATE)
            self.assertEqual(image.state, ImageState.BUILD_FAILED)
            self.assertIn("could not be listed", image.detail)

    def test_the_tag_of_a_pin_is_same_moved_or_not_read(self):
        def registry(printed: str, code: int = 0):
            return mock.patch.object(images, "_docker", lambda *args: subprocess.CompletedProcess(args, code, printed, "no route"))

        with registry("sha256:" + "a" * 64 + "\n"):
            self.assertEqual(images.base_tag_now(BASE_A), (BaseTag.SAME, "sha256:" + "a" * 64))
        with registry("sha256:" + "b" * 64 + "\n"):
            self.assertEqual(images.base_tag_now(BASE_A), (BaseTag.MOVED, "sha256:" + "b" * 64))
        with registry("", 1):
            self.assertEqual(images.base_tag_now(BASE_A), (BaseTag.NOT_READ, "no route"))


def mirror_of_two_commits(temp: Path, files: dict[str, str]) -> tuple[Path, list[str]]:
    """A bare mirror of two commits with the same `files`, committed on 2026-06-01 and 2026-09-15."""
    work, mirror = temp / "work", temp / "mirror.git"
    work.mkdir()
    for name, text in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)

    def run(*args: str, date: str = "") -> str:
        env = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a",
               "GIT_COMMITTER_EMAIL": "a@b", "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        return subprocess.run(["git", *args], cwd=work, env=env, check=True, capture_output=True, text=True).stdout.strip()

    run("init", "--quiet")
    run("add", ".")
    commits = []
    for date in ("2026-06-01T10:20:30+02:00", "2026-09-15T23:59:00Z"):
        run("commit", "--quiet", "--allow-empty", "-m", date, date=date)
        commits.append(run("rev-parse", "HEAD"))
    subprocess.run(["git", "clone", "--quiet", "--bare", str(work), str(mirror)], check=True)
    return mirror, commits


class DependencyDate(unittest.TestCase):
    """A base with no lock file gets its dependencies as they were when it was committed, not as on one day (#245)."""

    def test_a_config_without_a_lock_resolves_as_of_each_base_commits_own_date(self):
        cfg = load_repo_config("tox-dev/tox")
        with tempfile.TemporaryDirectory() as temp:
            mirror, (june, september) = mirror_of_two_commits(Path(temp), {"pyproject.toml": "[project]\nname='x'\n"})
            self.assertEqual(images.base_date(mirror, june), "2026-06-01T08:20:30Z")
            self.assertEqual(images.base_date(mirror, september), "2026-09-15T23:59:00Z")
            self.assertIn("--exclude-newer 2026-06-01T08:20:30Z ", images.dockerfile(cfg, images.base_date(mirror, june)))
            # The same dependency files at two dates are two images, so no image of another date is taken.
            self.assertNotEqual(images.image_key_at(cfg, mirror, june), images.image_key_at(cfg, mirror, september))
            checkout = Path(temp) / "work"
            self.assertEqual(images.image_key_at(cfg, mirror, june),
                             images.image_key(cfg, checkout, images.base_date(mirror, june)))

    def test_a_config_with_a_lock_installs_it_and_its_image_does_not_depend_on_the_date(self):
        cfg = load_repo_config("zarr-developers/zarr-python")
        with tempfile.TemporaryDirectory() as temp:
            mirror, (june, september) = mirror_of_two_commits(
                Path(temp), {"pyproject.toml": "[project]\nname='x'\n", "uv.lock": "version = 1\n"})
            self.assertEqual(images.image_key_at(cfg, mirror, june), images.image_key_at(cfg, mirror, september))
            self.assertEqual(images.dockerfile(cfg, "2026-06-01T08:20:30Z"), images.dockerfile(cfg, "2026-09-15T23:59:00Z"))

    def test_a_config_that_fixes_one_date_for_every_base_is_refused(self):
        text = (ENGINE_DIR / "repos" / "tox-dev__tox.toml").read_text()
        with tempfile.TemporaryDirectory() as temp, mock.patch("blamingo_engine.config.ENGINE_DIR", Path(temp)):
            (Path(temp) / "repos").mkdir()
            (Path(temp) / "repos" / "made__up.toml").write_text(
                text.replace("--exclude-newer {base_date}", "--exclude-newer 2026-11-18T00:00:00Z"))
            with self.assertRaises(ValueError) as refused:
                load_repo_config("made/up")
            self.assertIn("{base_date}", str(refused.exception))

    def test_every_config_that_resolves_by_date_uses_the_base_commits_date(self):
        for path in sorted((ENGINE_DIR / "repos").glob("*.toml")):
            cfg = load_repo_config(path.stem.replace("__", "/", 1))
            install = " ".join(cfg.install_command)
            if "--exclude-newer" in install:
                self.assertIn("--exclude-newer {base_date}", install, path.name)


class StoredResultsOfAnotherBase(unittest.TestCase):
    def tasks(self) -> list[dict]:
        def attempt(label: str, number: int, base: str | None) -> dict:
            return {"label": label, "number": number, "status": {"state": RunState.GRADED},
                    **({"base_image": base} if base else {})}

        validated = {"state": CandidateState.VALIDATED}
        return [
            {"status": validated, "validation": {"image": {"tag": "t", "key": "k"}},
             "attempts": [attempt("baseline", 1, None), attempt("other", 1, None)]},
            {"status": validated, "validation": {"image": {"tag": "t", "key": "k", "base_image": BASE_A}},
             "attempts": [attempt("baseline", 1, BASE_A), attempt("baseline", 2, BASE_B)]},
        ]

    def test_verdicts_and_attempts_are_counted_by_the_base_they_were_made_on(self):
        made_on = images.bases_of(self.tasks(), ["baseline"])
        self.assertEqual(made_on, {"validated_tasks": {NOT_RECORDED: 1, BASE_A: 1},
                                   "graded_attempts": {"baseline": {NOT_RECORDED: 1, BASE_A: 1, BASE_B: 1}}})
        self.assertIn("other", images.bases_of(self.tasks())["graded_attempts"])

    def test_a_command_says_what_was_made_on_another_base(self):
        lines = other_base_lines(images.bases_of(self.tasks(), ["baseline"]), BASE_B)
        self.assertEqual(len(lines), 2)
        self.assertIn(f"1 on {NOT_RECORDED}", lines[0])
        self.assertIn(f"1 on {BASE_A}", lines[0])
        self.assertIn("The verdicts are kept as stored", lines[0])
        self.assertIn("label baseline", lines[1])
        self.assertNotIn(f"on {BASE_B}", lines[1])

    def test_a_command_says_nothing_when_everything_was_made_on_its_base(self):
        task = {"status": {"state": CandidateState.VALIDATED}, "validation": {"image": {"base_image": BASE_A}},
                "attempts": [{"label": "baseline", "status": {"state": RunState.GRADED}, "base_image": BASE_A}]}
        self.assertEqual(other_base_lines(images.bases_of([task], ["baseline"]), BASE_A), [])


class ModelCallEnvironment(unittest.TestCase):
    """What the shell that started the engine has set must not reach a call of `cluster`, `fix` or `recheck --judge`."""

    HOST = {"PATH": "/usr/bin", "HOME": "/home/made-up", "HTTPS_PROXY": "http://proxy:3128",
            "ANTHROPIC_MODEL": "claude-other", "ANTHROPIC_BASE_URL": "http://elsewhere", "CLAUDE_CODE_SIMPLE": "1",
            "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli", "GH_TOKEN": "made-up",
            "DISABLE_PROMPT_CACHING": "0", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "0", "DISABLE_AUTOUPDATER": "0"}

    def test_a_model_call_gets_the_variables_an_agent_gets_and_no_other_of_the_host(self):
        with mock.patch.dict(os.environ, self.HOST, clear=True), made_up_key_file():
            env = modelcall.call_env()
            agent = agent_env(Path("/made-up/bash"), Path("/made-up/ws.claude-tmp"))
        self.assertEqual({name for name in env if name in self.HOST and name in PASSED_ENV}, {"PATH", "HOME", "HTTPS_PROXY"})
        self.assertEqual([name for name in env if name.startswith(("ANTHROPIC", "GH_")) or name in ("CLAUDECODE", "CLAUDE_CODE_SIMPLE")],
                         ["ANTHROPIC_API_KEY"])
        self.assertEqual((env["DISABLE_PROMPT_CACHING"], env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"], env["DISABLE_AUTOUPDATER"]),
                         ("1", "1", "1"))
        self.assertEqual({k: v for k, v in agent.items() if k not in ("CLAUDE_CODE_SHELL", "CLAUDE_CODE_TMPDIR")},
                         {k: v for k, v in env.items() if k != "DISABLE_PROMPT_CACHING"})

    def test_the_call_is_started_with_that_environment(self):
        started = {}

        def run(cmd, cwd, env, timeout, cancel=None):
            started.update(env=env, cmd=cmd)
            lines = ({"type": "system", "subtype": "init", "apiKeySource": "ANTHROPIC_API_KEY"},
                     {**RECORDED_RESULT, "structured_output": {"ok": True}})
            return proc.Result(proc.Finish.EXITED, 0, "".join(json.dumps(line) + "\n" for line in lines), "", 1.0)

        with tempfile.TemporaryDirectory() as temp, mock.patch.dict(os.environ, self.HOST, clear=True), \
                made_up_key_file(), mock.patch.object(modelcall.proc, "run", run):
            binary = AgentBinary("2.1.326", Path(temp) / "claude", "0" * 64)
            answered = modelcall.call("class", "claude-opus-5-5", binary, "system", "prompt", {"type": "object"},
                                      modelcall.Budget(1.0), Path(temp) / "work")
            self.assertEqual(started["env"], modelcall.call_env())
        self.assertNotIn("ANTHROPIC_MODEL", started["env"])
        self.assertEqual(answered.record["cost"]["kind"], CostKind.MEASURED)
        self.assertEqual(answered.record["model_details"]["claude-opus-5-5"]["canonicalModel"], "claude-opus-5-5")


class ModelDetails(unittest.TestCase):
    def test_what_a_session_says_of_its_model_beside_the_id(self):
        stream = "\n".join(json.dumps(line) for line in (RECORDED_ANSWER, RECORDED_ANSWER, RECORDED_RESULT))
        self.assertEqual(reported_model_details(stream), {"claude-opus-5-5": {
            "canonicalModel": "claude-opus-5-5", "provider": "firstParty", "contextWindow": 1000000,
            "maxOutputTokens": 128000, "costBasis": "list",
            "served": [{"service_tier": "standard", "inference_geo": "global", "speed": "standard"}]}})

    def test_a_session_without_a_result_line_still_says_how_it_was_served(self):
        self.assertEqual(reported_model_details(json.dumps(RECORDED_ANSWER)), {"claude-opus-5-5": {
            "served": [{"service_tier": "standard", "inference_geo": "global", "speed": "standard"}]}})


def graded(label: str, number: int, outcome: str, **settings) -> dict:
    return {"id": f"{label}-{number}", "label": label, "number": number, "model": "claude-opus-5-5", "effort": "medium",
            "claude_code_version": "2.1.326", "auth": "ApiKey", **settings, "status": {"state": "Graded", "outcome": outcome},
            "cost": {"kind": "Measured", "usd": 0.02}}


class RemoteFlagsAreOff(unittest.TestCase):
    """Every Claude Code process the engine starts evaluates no remote feature flag, and says so (decision 113)."""

    SETTINGS = {"agent": "claude-code", "model": "claude-opus-5-5", "effort": "medium", "claude_code_version": "2.1.326",
                "auth": "ApiKey", "remote_flags": FLAGS_OFF}

    def test_an_agent_and_a_model_call_get_the_switch_whatever_the_host_has(self):
        host = {"PATH": "/usr/bin", "HOME": "/home/made-up", "CLAUDE_CODE_DISABLE_FEATURE_FLAGS": "0"}
        with mock.patch.dict(os.environ, host, clear=True), made_up_key_file():
            for env in (agent_env(Path("/made-up/bash"), Path("/made-up/ws.claude-tmp")), modelcall.call_env()):
                self.assertEqual(env["CLAUDE_CODE_DISABLE_FEATURE_FLAGS"], "1")

    def test_a_model_call_records_it(self):
        with tempfile.TemporaryDirectory() as temp, made_up_key_file():
            made = modelcall.call("class", "claude-sonnet-5-5", AgentBinary("2.1.326", Path("/owned/claude"), "0" * 64),
                                  "system", "prompt", {"type": "object"}, modelcall.Budget(0.0), Path(temp))
        self.assertEqual(made.record["remote_flags"], FLAGS_OFF)

    def test_a_label_of_attempts_from_before_takes_no_attempt_with_flags_off(self):
        check_label_settings([{"id": "t-1", "attempts": [{"label": "pilot", **self.SETTINGS}]}], "pilot", self.SETTINGS)
        before = {k: v for k, v in self.SETTINGS.items() if k != "remote_flags"}
        with self.assertRaises(SystemExit) as refused:
            check_label_settings([{"id": "t-1", "attempts": [{"label": "pilot", **before}]}], "pilot", self.SETTINGS)
        self.assertIn("'remote_flags': ('NotRecorded', 'Off')", str(refused.exception))

    def test_prove_does_not_judge_an_arm_with_flags_off_against_one_from_before(self):
        for base, fix, holds in ((FLAGS_OFF, FLAGS_OFF, True), (None, FLAGS_OFF, False), (None, None, True)):
            def flags(value):
                return {"remote_flags": value} if value else {}
            tasks = [{"id": f"made-up-{i}", "attempts": [graded("base", n, "Fail", **flags(base)) for n in (1, 2)]
                      + [graded("fix", n, "Pass", **flags(fix)) for n in (1, 2)]} for i in range(24)]
            verdict = judge(comparison(tasks, ["base", "fix"]))
            self.assertEqual(verdict["reason"] != VerdictReason.SETTINGS_DIFFER, holds, (base, fix))
            self.assertEqual(verdict["figures"]["settings"]["base"]["remote_flags"], [base or NOT_RECORDED])


class HostPrograms(unittest.TestCase):
    def test_each_program_is_recorded_with_its_path_and_version_or_as_not_found(self):
        with tempfile.TemporaryDirectory() as temp:
            for name, body in (("docker", "echo 'docker client 29.9.2, server 29.9.2'"), ("git", "echo 'git version 2.43.0'"),
                               ("uv", "exit 3")):
                program = Path(temp) / name
                program.write_text(f"#!/bin/sh\n{body}\n")
                program.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": temp}, clear=True):
                recorded = hostprograms.versions()
        self.assertEqual(recorded["docker"], {"found": "VersionRead", "path": f"{temp}/docker", "version": "docker client 29.9.2, server 29.9.2"})
        self.assertEqual(recorded["git"]["version"], "git version 2.43.0")
        self.assertEqual((recorded["uv"]["found"], recorded["uv"]["path"]), ("NoVersion", f"{temp}/uv"))
        self.assertEqual(recorded["gh"], {"found": "NotOnPath"})
        self.assertEqual(recorded["python"]["found"], "VersionRead")
        self.assertTrue(recorded["machine"]["architecture"])
        self.assertIn("gh NotOnPath", hostprograms.summary(recorded))
        json.dumps(recorded)


if __name__ == "__main__":
    unittest.main()
