"""A prepared image holds the repo's developer tools, and a call stopped for memory is told and counted (issue #99).

No container, no agent and no model call. STORED_CALL is the record of one shell call of a stored attempt
(cloud-custodian task 11198, attempt 3, on a Linux VM), with its output cut.
"""

import tempfile
import unittest
from pathlib import Path

from blamingo_engine import sandbox
from blamingo_engine.agent import AttemptSpec, Limits, prompt_for
from blamingo_engine.agentbinary import AgentBinary
from blamingo_engine.cluster import wasteful_behaviours
from blamingo_engine.config import load_agent_config, load_repo_config
from blamingo_engine.states import CauseState, Effort, Environment, ShellAccess, TestCommandInPrompt, WastefulBehaviour
from blamingo_engine.store import RunPaths
from blamingo_engine.variants import load_variant

STORED_CALL = {
    "at": "2026-11-17T00:18:26+00:00",
    "line": "source /opt/venv/bin/activate; python -m pytest -n auto -q tests -p no:cacheprovider 2>&1 | tail -3",
    "end": {"kind": "OutOfMemory", "detail": "over 2g"}, "seconds": 371.33, "output_tail": "",
}
# Per repo, what installs the developer tools of its documented setup, as the words its install command must hold.
DEVELOPER_TOOLS = {
    "cloud-custodian/cloud-custodian": "--group lint",
    "getmoto/moto": "-r /tmp/dev.txt",
    "zarr-developers/zarr-python": "--group dev",
    "marshmallow-code/marshmallow": "mypy types-simplejson",
}


def attempt(number: int, calls: list[dict]) -> dict:
    return {"id": f"attempt-{number}", "label": "working", "number": number, "status": {"state": "Graded", "outcome": "Pass"},
            "shell": "ContainerShell", "shell_calls": calls, "diff": ""}


class CallStoppedForMemory(unittest.TestCase):
    def behaviour(self, tasks: list[dict]) -> dict:
        with tempfile.TemporaryDirectory() as temp:
            found = wasteful_behaviours(RunPaths(Path(temp) / "repo" / "run"), tasks, "working")
        return {b["kind"]: b for b in found}[WastefulBehaviour.CALL_STOPPED_FOR_MEMORY]

    def test_a_call_stopped_for_memory_is_a_wasteful_behaviour_of_its_own(self):
        exited = {**STORED_CALL, "end": {"kind": "Exited", "code": 0}, "seconds": 2.0}
        tasks = [{"id": "repo-1", "attempts": [attempt(1, [STORED_CALL, exited]), attempt(2, [STORED_CALL])]},
                 {"id": "repo-2", "attempts": [attempt(1, [exited])]}]
        found = self.behaviour(tasks)
        self.assertEqual((found["calls"], found["attempts"], found["tasks"], found["seconds"]), (2, 2, ["repo-1"], 742.7))
        self.assertEqual(found["state"], CauseState.NOT_COUNTED)
        self.assertEqual(found["examples"][0]["call"], STORED_CALL["line"])

    def test_it_is_counted_when_two_tasks_show_it(self):
        tasks = [{"id": f"repo-{n}", "attempts": [attempt(1, [STORED_CALL])]} for n in (1, 2)]
        self.assertEqual(self.behaviour(tasks)["state"], CauseState.COUNTED)

    def test_a_call_stopped_at_the_time_limit_is_still_its_own_kind(self):
        timed_out = {**STORED_CALL, "end": {"kind": "TimedOut", "detail": "killed after 600s"}}
        with tempfile.TemporaryDirectory() as temp:
            found = {b["kind"]: b["calls"] for b in wasteful_behaviours(
                RunPaths(Path(temp) / "repo" / "run"), [{"id": "repo-1", "attempts": [attempt(1, [timed_out])]}], "working")}
        self.assertEqual((found[WastefulBehaviour.CALL_TIMED_OUT], found[WastefulBehaviour.CALL_STOPPED_FOR_MEMORY]), (1, 0))


class LimitsInThePrompt(unittest.TestCase):
    def test_every_prompt_names_the_memory_limit_the_cpus_and_the_time_of_the_session(self):
        agent, variant = load_agent_config("claude-code"), load_variant("none")
        binary = AgentBinary("2.1.326", Path("/made-up/claude"), "0" * 64)
        task = {"prompt": {"title": "A title", "body": "A body."}}
        for repo in ("cloud-custodian/cloud-custodian", "Arunjay4213/MadHacks"):
            cfg = load_repo_config(repo)
            memory = sandbox.memory_text(cfg.container_memory)
            for shell, named, environment in (
                    (ShellAccess.TEST_COMMAND_ONLY, TestCommandInPrompt.NAMED, Environment.PREPARED),
                    (ShellAccess.CONTAINER_SHELL, TestCommandInPrompt.NOT_NAMED, Environment.PREPARED),
                    (ShellAccess.CONTAINER_SHELL, TestCommandInPrompt.NOT_NAMED, Environment.BARE)):
                spec = AttemptSpec("label", 1, agent.model, Effort.MEDIUM, binary, Limits(30, 1.0, 900), variant, shell,
                                   named, environment)
                prompt = prompt_for(task, agent, cfg, spec)
                self.assertIn(f"uses more than {memory} of memory", prompt, (repo, shell, environment))
                self.assertIn(f"The container gets {cfg.container_cpus:g} CPUs", prompt)
                self.assertIn("The whole session is stopped after 900 seconds.", prompt)
                for placeholder in ("{container_", "{call_", "{attempt_"):
                    self.assertNotIn(placeholder, prompt)

    def test_the_tmp_of_a_container_has_the_size_of_the_repo_config(self):
        for repo, size in (("conan-io/conan", "2g"), ("zarr-developers/zarr-python", "512m")):
            args = sandbox.docker_run_args(load_repo_config(repo), "image", Path("/w"), "name", "session", "/w")
            self.assertIn(f"/tmp:rw,exec,nosuid,nodev,size={size}", args)

    def test_a_memory_limit_reads_as_a_person_writes_it(self):
        self.assertEqual((sandbox.memory_text("8g"), sandbox.memory_text("512m")), ("8 GB", "512 MB"))


class DeveloperTools(unittest.TestCase):
    def test_each_install_holds_the_developer_tools_of_the_repo_s_documented_setup(self):
        for repo, words in DEVELOPER_TOOLS.items():
            self.assertIn(words, " ".join(load_repo_config(repo).install_command), repo)

    def test_moto_s_developer_requirements_key_the_image(self):
        self.assertIn("requirements-dev.txt", load_repo_config("getmoto/moto").dependency_files)


if __name__ == "__main__":
    unittest.main()
