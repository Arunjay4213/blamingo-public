"""Which instruction files reach the agent under test, how the engine records them, and where the fix is written.

No agent is started. RECORDED lines are what Claude Code 2.1.296 wrote on a Linux VM: the input of its InstructionsLoaded
hook, and the one line of its debug log that names a loaded AGENTS.md, with the workspace path shortened.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import fix
from blamingo_engine.agent import (SessionFiles, agent_env, host_config_loaded, loaded_instructions, session_config,
                                   variant_files_not_loaded)
from blamingo_engine.states import LoadRecord
from blamingo_engine.variants import Variant
from blamingo_engine.workspace import instructions_above
from madeupkey import MADE_UP_KEY, made_up_key_file

RECORDED_HOOK_INPUTS = [
    {"hook_event_name": "InstructionsLoaded", "file_path": "{ws}/CLAUDE.md", "memory_type": "Project", "load_reason": "session_start"},
    {"hook_event_name": "InstructionsLoaded", "file_path": "{ws}/docs/imported.md", "memory_type": "Project",
     "load_reason": "include", "parent_file_path": "{ws}/CLAUDE.md"},
    {"hook_event_name": "InstructionsLoaded", "file_path": "{ws}/sub/CLAUDE.md", "memory_type": "Project",
     "load_reason": "nested_traversal", "trigger_file_path": "{ws}/sub/file.py"},
]
RECORDED_DEBUG_LINE = ("2026-11-16T22:21:08.793Z [DEBUG] [cc-plugin-agents-md] $.ui.log (to debug): no CLAUDE.md found; "
                       "AGENTS.md loaded: {ws}/AGENTS.md\n")
BUILTIN_PLUGINS = [{"name": "cc-plugin-agents-md", "path": "builtin", "source": "cc-plugin-agents-md@builtin"}]


class Loaded(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name).resolve() / "key" / "repo"
        self.workspace.mkdir(parents=True)
        self.files = SessionFiles(Path(self.temp.name) / "session")
        self.files.make()

    def write(self, hook_inputs: list[dict], debug: str = "") -> None:
        fill = lambda text: text.replace("{ws}", str(self.workspace))  # noqa: E731
        self.files.instructions.write_text("".join(fill(json.dumps(e)) + "\n" for e in hook_inputs))
        self.files.debug_log.write_text(fill(debug))

    def test_each_file_is_recorded_with_its_reason_and_where_it_came_from(self):
        self.write(RECORDED_HOOK_INPUTS)
        self.assertEqual(
            [(e["path"], e["reason"], e["from"], e["recorded_by"]) for e in loaded_instructions(self.files, self.workspace)],
            [("CLAUDE.md", "session_start", None, LoadRecord.INSTRUCTIONS_LOADED_HOOK),
             ("docs/imported.md", "include", "CLAUDE.md", LoadRecord.INSTRUCTIONS_LOADED_HOOK),
             ("sub/CLAUDE.md", "nested_traversal", "sub/file.py", LoadRecord.INSTRUCTIONS_LOADED_HOOK)])

    def test_a_loaded_agents_md_is_read_from_the_debug_log(self):
        self.write([], RECORDED_DEBUG_LINE)
        self.assertEqual([(e["path"], e["reason"], e["recorded_by"]) for e in loaded_instructions(self.files, self.workspace)],
                         [("AGENTS.md", "session_start", LoadRecord.DEBUG_LOG)])

    def test_a_session_with_no_record_loaded_nothing(self):
        self.assertEqual(loaded_instructions(self.files, self.workspace), [])

    def test_a_file_from_outside_the_workspace_is_host_config(self):
        home_file = {"hook_event_name": "InstructionsLoaded", "file_path": "/home/ubuntu/.claude/CLAUDE.md",
                     "memory_type": "User", "load_reason": "session_start"}
        above = {"hook_event_name": "InstructionsLoaded", "file_path": str(self.workspace.parent / "CLAUDE.md"),
                 "memory_type": "Project", "load_reason": "session_start"}
        self.write([*RECORDED_HOOK_INPUTS, home_file, above])
        config = {"mcp_servers": [], "plugins": BUILTIN_PLUGINS}
        found = host_config_loaded(config, loaded_instructions(self.files, self.workspace))
        self.assertEqual(found, ["instruction file /home/ubuntu/.claude/CLAUDE.md (User)",
                                 f"instruction file {self.workspace.parent / 'CLAUDE.md'} (Project)"])
        self.write(RECORDED_HOOK_INPUTS)
        self.assertEqual(host_config_loaded(config, loaded_instructions(self.files, self.workspace)), [])

    def test_an_mcp_server_or_a_plugin_of_the_owner_is_host_config(self):
        stream = json.dumps({"type": "system", "subtype": "init", "tools": ["Bash"], "mcp_servers": [{"name": "gmail", "status": "connected"}],
                             "plugins": [*BUILTIN_PLUGINS, {"name": "cloudflare", "path": "/home/ubuntu/.claude/plugins/cloudflare"}]})
        self.assertEqual(host_config_loaded(session_config(stream), []),
                         ["MCP server gmail", "plugin cloudflare from /home/ubuntu/.claude/plugins/cloudflare"])

    def test_a_root_instruction_file_of_a_variant_must_be_among_the_loaded_files(self):
        for name in ("AGENTS.md", "scripts/tool.py", "moto/ecr/AGENTS.md"):
            (self.workspace / name).parent.mkdir(parents=True, exist_ok=True)
            (self.workspace / name).write_text("x")
        variant = Variant("with-file", "", "", ["AGENTS.md", "scripts/tool.py", "moto/ecr/AGENTS.md"])
        self.write([], RECORDED_DEBUG_LINE)
        self.assertEqual(variant_files_not_loaded(variant, self.workspace, loaded_instructions(self.files, self.workspace)), [])
        # The same variant in a repo that has a CLAUDE.md: Claude Code loads that file and never the AGENTS.md.
        self.write(RECORDED_HOOK_INPUTS[:1])
        self.assertEqual(variant_files_not_loaded(variant, self.workspace, loaded_instructions(self.files, self.workspace)),
                         ["AGENTS.md"])


class Isolation(unittest.TestCase):
    def test_instruction_files_above_a_workspace_are_found(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve() / "home"
            workspace = home / "runs" / "work" / "repo"
            workspace.mkdir(parents=True)
            (workspace / "CLAUDE.md").write_text("the repo's own")
            self.assertEqual([p for p in instructions_above(workspace) if home in p.parents], [])
            (home / ".claude").mkdir()
            (home / ".claude" / "CLAUDE.md").write_text("the owner's")
            (home / "runs" / "AGENTS.md").write_text("a stray file")
            self.assertEqual([p for p in instructions_above(workspace) if home in p.parents],
                             [home / "runs" / "AGENTS.md", home / ".claude" / "CLAUDE.md"])

    def test_the_agent_gets_a_few_variables_of_the_host_and_no_other(self):
        host = {"PATH": "/usr/bin", "HOME": "/home/u", "LANG": "C.UTF-8", "ANTHROPIC_MODEL": "x", "CLAUDE_CODE_EFFORT_LEVEL": "max",
                "CLAUDE_CODE_SHELL_PREFIX": "/x", "ANTHROPIC_API_KEY": "k", "CLAUDECODE": "1", "GH_TOKEN": "t"}
        with mock.patch.dict(os.environ, host, clear=True), made_up_key_file():
            self.assertEqual(agent_env(Path("/t/bash"), Path("/t/ws.claude-tmp")), {
                "PATH": "/usr/bin", "HOME": "/home/u", "LANG": "C.UTF-8", "CLAUDE_CODE_SHELL": "/t/bash",
                "CLAUDE_CODE_TMPDIR": "/t/ws.claude-tmp",
                "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_FILE_MENTIONS": "1",
                "CLAUDE_CODE_DISABLE_FEATURE_FLAGS": "1",
                # The key of the key file, never the one of the shell that started the engine.
                "ANTHROPIC_API_KEY": MADE_UP_KEY})

    def test_the_settings_hold_one_hook_that_needs_no_shell(self):
        files = SessionFiles(Path("/t/session"))
        hooks = json.loads(files.settings())["hooks"]
        self.assertEqual(list(hooks), ["InstructionsLoaded"])
        hook = hooks["InstructionsLoaded"][0]["hooks"][0]
        self.assertEqual((hook["type"], hook["args"][-1]), ("command", "/t/session/instructions.jsonl"))
        self.assertTrue(Path(hook["command"]).is_absolute())


class FixFiles(unittest.TestCase):
    def targets(self, files: dict[str, str]) -> list[str]:
        return fix.fix_files(files.get)

    def test_the_fix_goes_where_claude_code_loads_it(self):
        self.assertEqual(self.targets({}), ["AGENTS.md"])
        self.assertEqual(self.targets({"AGENTS.md": "x"}), ["AGENTS.md"])
        self.assertEqual(self.targets({"CLAUDE.md": "x"}), ["CLAUDE.md"])
        self.assertEqual(self.targets({".claude/CLAUDE.md": "x"}), [".claude/CLAUDE.md"])

    def test_a_repo_with_both_files_gets_the_fix_in_both_unless_one_imports_the_other(self):
        self.assertEqual(self.targets({"CLAUDE.md": "Notes.\n", "AGENTS.md": "x"}), ["CLAUDE.md", "AGENTS.md"])
        self.assertEqual(self.targets({"CLAUDE.md": "@AGENTS.md\n", "AGENTS.md": "x"}), ["AGENTS.md"])
        self.assertEqual(self.targets({".claude/CLAUDE.md": "See below.\n@../AGENTS.md\n", "AGENTS.md": "x"}), ["AGENTS.md"])

    def test_a_new_file_starts_with_its_own_name(self):
        lines = [{"basis": "Cause", "text": "A fact."}]
        self.assertTrue(fix.file_text("AGENTS.md", "", lines).startswith("# AGENTS.md\n"))
        self.assertTrue(fix.file_text("CLAUDE.md", "# Notes\n", lines).startswith("# Notes\n\n"))


if __name__ == "__main__":
    unittest.main()
