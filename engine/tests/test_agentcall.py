"""What the agent's shell runs, refuses and records. No container and no agent is started.

RECORDED scripts are what Claude Code 2.1.296 passed to its shell on a Linux VM, with the snapshot path shortened.
"""

import unittest

from blamingo_engine import agentcall
from blamingo_engine.agentcall import Request, container_command, parse_request
from blamingo_engine.config import load_repo_config
from blamingo_engine.report import denied_calls, effort
from blamingo_engine.states import ShellAccess

PREAMBLE = ("source /home/u/.claude/shell-snapshots/snapshot-bash-1.sh 2>/dev/null || true && shopt -u extglob 2>/dev/null"
            " || true && { \\builtin unalias -- 'unsetenv'; \\builtin unset -f -- 'unsetenv'; } >/dev/null 2>&1 || true")
RECORDED_PIPE = PREAMBLE + " && eval 'echo hi | tr a-z A-Z; pwd; echo $X' < /dev/null && pwd -P >| /tmp/claude-1a4f-cwd"
RECORDED_QUOTES = (PREAMBLE + " && eval 'echo '\"'\"'it'\"'\"'\"'\"'\"'\"'\"'\"'s'\"'\"' \"a $HOME b\" `echo tick` $(echo sub) \\$x'"
                   " < /dev/null && pwd -P >| /tmp/claude-0e70-cwd")
RECORDED_HEREDOC = PREAMBLE + " && eval 'python - <<'\"'\"'EOF'\"'\"'\nprint(1)\nEOF' && pwd -P >| /tmp/claude-a6fe-cwd"
RECORDED_BARE = PREAMBLE + " && eval pwd < /dev/null && pwd -P >| /tmp/claude-e065-cwd"
RECORDED_SNAPSHOT = "SNAPSHOT_FILE=/home/u/.claude/shell-snapshots/snapshot-bash-1.sh\n      source \"/home/u/.bashrc\" < /dev/null\n"


class ParseRequest(unittest.TestCase):
    def test_a_command_is_read_back_exactly(self):
        self.assertEqual(parse_request(["-c", RECORDED_PIPE]).line, "echo hi | tr a-z A-Z; pwd; echo $X")
        self.assertEqual(parse_request(["-c", "-l", RECORDED_PIPE]).line, "echo hi | tr a-z A-Z; pwd; echo $X")
        self.assertEqual(parse_request(["-c", RECORDED_QUOTES]).line,
                         "echo 'it'\"'\"'s' \"a $HOME b\" `echo tick` $(echo sub) \\$x")
        self.assertEqual(parse_request(["-c", RECORDED_HEREDOC]).line, "python - <<'EOF'\nprint(1)\nEOF")
        self.assertEqual(parse_request(["-c", RECORDED_BARE]).line, "pwd")

    def test_the_calls_claude_code_makes_for_itself_are_setup(self):
        self.assertIs(parse_request(["-c", "env"]).request, Request.SETUP)
        self.assertIs(parse_request(["-c", "-l", RECORDED_SNAPSHOT]).request, Request.SETUP)

    def test_any_other_form_is_unknown(self):
        for args in (["-c", "ls"], ["ls"], ["-c", "echo x && eval 'ls'"], ["-c", RECORDED_PIPE + "; id"],
                     ["-c", PREAMBLE + " && eval ls -la < /dev/null && pwd -P >| /tmp/c"], ["-c", RECORDED_PIPE, "extra"], []):
            self.assertIs(parse_request(args).request, Request.UNKNOWN, args)

    def test_text_after_the_quoted_command_is_never_taken_as_part_of_it(self):
        # A command that ends its own quote cannot add words: Claude Code quotes each quote, and anything else is unknown.
        script = PREAMBLE + " && eval 'ls' ; id ' < /dev/null && pwd -P >| /tmp/c"
        self.assertIs(parse_request(["-c", script]).request, Request.UNKNOWN)


class ContainerCommand(unittest.TestCase):
    def test_the_container_shell_runs_the_line_as_it_is(self):
        cfg = load_repo_config("marshmallow-code/marshmallow")
        self.assertEqual(container_command(cfg, ShellAccess.CONTAINER_SHELL, "cd tests && ls | wc -l"),
                         ["bash", "-c", "cd tests && ls | wc -l"])

    def test_the_test_command_only_runs_the_line_in_a_restricted_bash(self):
        cfg = load_repo_config("marshmallow-code/marshmallow")
        command = container_command(cfg, ShellAccess.TEST_COMMAND_ONLY, "blamingo-test tests -q | tail; python x.py")
        self.assertEqual(command[:2] + command[3:], ["bash", "-c", "bash", "blamingo-test tests -q | tail; python x.py"])
        setup = command[2]
        self.assertTrue(setup.endswith('PATH=/tmp/.blamingo-bin exec "$BASH" -r -c "$1"'))
        self.assertIn("exec %s\\n' '/opt/venv/bin/python -m pytest", setup)
        self.assertIn('"$@"', setup)
        # Compressed files are read with a script that can only decompress to its output.
        self.assertIn("""exec %s -cd "$@"\\n' "$(command -v gzip)" > /tmp/.blamingo-bin/zcat""", setup)
        # The line is an argument, never part of the text the unrestricted bash reads.
        self.assertNotIn("python x.py", setup)

    def test_pytest_arguments_stop_at_the_first_shell_operator(self):
        # Through the module: a function named `test_args` imported here would be collected by pytest as a test.
        args = agentcall.test_args
        self.assertEqual(args("blamingo-test tests/a.py::t -k 'x or y' -q 2>&1 | tail -n 5"), ["tests/a.py::t", "-k", "x or y", "-q"])
        self.assertEqual(args("blamingo-test tests/b.py; echo exit=$?"), ["tests/b.py"])
        self.assertEqual(args("blamingo-test"), [])
        self.assertEqual(args("cat tests/b.py | head"), [])


class DeniedCalls(unittest.TestCase):
    def test_denials_and_refusals_are_counted_together(self):
        attempt = {"measures": {"permission_denials": [{"tool_name": "Read"}]},
                   "test_calls": [{"end": {"kind": "Refused"}}, {"end": {"kind": "Exited", "code": 0}},
                                  {"end": {"kind": "Exited", "code": 127}, "restricted": True}]}
        self.assertEqual(denied_calls(attempt), 3)
        self.assertIsNone(denied_calls({"shell_calls": []}))
        block = effort([attempt, {"measures": {"permission_denials": []}, "shell_calls": []}])
        self.assertEqual((block["denied_calls_mean"], block["attempts_with_a_denied_call"]), (1.5, 1))


if __name__ == "__main__":
    unittest.main()
