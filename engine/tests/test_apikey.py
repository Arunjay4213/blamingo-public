"""Every model call is paid with the project's key of one provider, the key reaches nothing stored, and no session runs
on a login (issues #106 and #208).

No agent, no container and no model call. The keys are made-up values in temp files. RECORDED_INIT_KEY is the first line
of a real session of Claude Code 2.1.326 on a Linux VM that was started with the key, and RECORDED_INIT_LOGIN that of a
stored session from before the key (cloud-custodian task 11317, attempt 4). RECORDED_INIT_FOUNDRY and
RECORDED_INIT_LOGIN_TODAY are first lines of 2.1.326 on a Linux VM on 2026-11-18, started with the Foundry variables and
with none, against a closed port. All are cut down to the fields the engine reads.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blamingo_engine import apikey, modelcall, proc, sandbox
from blamingo_engine.agent import (AttemptSpec, Limits, SessionFiles, agent_command, agent_env, auth_before_start,
                                   auth_not_api_key, reported_api_key_source, reported_fast_mode_reason, run_claude_code)
from blamingo_engine.agentbinary import AgentBinary
from blamingo_engine.config import load_agent_config
from blamingo_engine.prove import judge
from blamingo_engine.report import comparison, label_summary
from blamingo_engine.runset import check_label_settings, limit_stop
from blamingo_engine.states import (AUTH_API_KEY, NOT_RECORDED, CallEnd, CostKind, Effort, ErrorReason, Provider,
                                    SetResult, ShellAccess, TestCommandInPrompt, VerdictReason)
from blamingo_engine.store import RunPaths
from blamingo_engine.variants import load_variant
from madeupkey import (MADE_UP_FOUNDRY_FILE, MADE_UP_FOUNDRY_KEY, MADE_UP_KEY, MADE_UP_RESOURCE, made_up_foundry_file,
                       made_up_key_file)

RECORDED_INIT_KEY = {"type": "system", "subtype": "init", "model": "claude-opus-5-5", "apiKeySource": "ANTHROPIC_API_KEY",
                     "claude_code_version": "2.1.326"}
RECORDED_INIT_LOGIN = {"type": "system", "subtype": "init", "model": "claude-opus-5-5", "apiKeySource": "none",
                       "claude_code_version": "2.1.326"}
RECORDED_INIT_FOUNDRY = {"type": "system", "subtype": "init", "model": "claude-sonnet-5-5", "apiKeySource": "none",
                         "claude_code_version": "2.1.326", "fast_mode_state": "off",
                         "fast_mode_disabled_reason": "not_first_party"}
RECORDED_INIT_LOGIN_TODAY = {**RECORDED_INIT_FOUNDRY, "fast_mode_disabled_reason": "sdk_opt_in_required"}
# `claude auth status --json` of 2.1.326 on a Linux VM, cut down to the fields the engine reads.
STATUS_KEY = {"loggedIn": True, "authMethod": "api_key", "apiProvider": "firstParty", "apiKeySource": "ANTHROPIC_API_KEY"}
STATUS_LOGIN = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}
STATUS_FOUNDRY = {"loggedIn": True, "authMethod": "third_party", "apiProvider": "foundry"}
FOUNDRY_ENV = {apikey.FOUNDRY_SWITCH: "1", apikey.FOUNDRY_RESOURCE: MADE_UP_RESOURCE,
               apikey.FOUNDRY_KEY_VARIABLE: MADE_UP_FOUNDRY_KEY}
# `provider` and `costBasis` are what the result lines of 2.1.326 on a Linux VM name per model, on the key and on Foundry.
RESULT = {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.01, "structured_output": {"ok": True},
          "modelUsage": {"claude-sonnet-5-5": {"costUSD": 0.01, "provider": "firstParty", "costBasis": "list"}}}
RESULT_FOUNDRY = {**RESULT, "modelUsage": {"claude-sonnet-5-5": {"costUSD": 0.01, "provider": "foundry", "costBasis": "list"}}}
BINARY = AgentBinary("2.1.326", Path("/owned/claude"), "0" * 64)


def stream(*events: dict) -> str:
    return "".join(json.dumps(e) + "\n" for e in events)


def process_that_prints(stdout: str, stderr: str = ""):
    def run(cmd, cwd, env, timeout, cancel=None):
        return proc.Result(proc.Finish.EXITED, 0, stdout, stderr, 1.0)
    return mock.patch.object(proc, "run", run)


class KeyFile(unittest.TestCase):
    def test_the_key_is_read_from_the_file_the_variable_names(self):
        with made_up_key_file(f"  {MADE_UP_KEY}\n\n") as path:
            key = apikey.read()
            self.assertEqual((key.value, key.path), (MADE_UP_KEY, path))
            self.assertNotIn(MADE_UP_KEY, repr(key))

    def test_a_file_that_cannot_be_used_is_a_named_error_that_says_what_to_do(self):
        with mock.patch.dict(os.environ, {apikey.KEY_FILE_VARIABLE: "/nonexistent/key"}):
            apikey.read.cache_clear()
            with self.assertRaises(apikey.ApiKeyFileMissing) as missing:
                apikey.read()
            self.assertIn("chmod 600 /nonexistent/key", str(missing.exception))
        with made_up_key_file(" \n"), self.assertRaises(apikey.ApiKeyFileEmpty):
            apikey.read()
        for mode in (0o644, 0o640, 0o604):
            with made_up_key_file(mode=mode) as path, self.assertRaises(apikey.ApiKeyFileReadableByOthers) as wide:
                apikey.read()
            self.assertIn(f"chmod 600 {path}", str(wide.exception))
            self.assertNotIn(MADE_UP_KEY, str(wide.exception))

    def test_without_the_variable_the_file_is_the_one_in_the_config_folder(self):
        with mock.patch.dict(os.environ, clear=True):
            self.assertEqual(apikey.key_file(), apikey.DEFAULT_KEY_FILE)
            self.assertEqual(apikey.foundry_file(), apikey.DEFAULT_FOUNDRY_FILE)


class FoundryFile(unittest.TestCase):
    def test_the_three_variables_are_read_and_the_key_is_not_shown(self):
        with made_up_foundry_file(f"# a comment\nexport {MADE_UP_FOUNDRY_FILE}\n".replace("\n", "\n\n")) as path:
            key = apikey.read()
            self.assertEqual((key.provider, key.path, key.value, key.env), (Provider.FOUNDRY, path, MADE_UP_FOUNDRY_KEY, FOUNDRY_ENV))
            self.assertNotIn(MADE_UP_FOUNDRY_KEY, repr(key))
        quoted = MADE_UP_FOUNDRY_FILE.replace(f"={MADE_UP_FOUNDRY_KEY}", f'="{MADE_UP_FOUNDRY_KEY}"')
        with made_up_foundry_file(quoted):
            self.assertEqual(apikey.read().value, MADE_UP_FOUNDRY_KEY)

    def test_a_file_that_cannot_be_used_is_a_named_error_that_never_shows_the_key(self):
        cases = [
            (MADE_UP_FOUNDRY_FILE + "ANTHROPIC_FOUNDRY_BASE_URL=http://x\n", apikey.FoundryFileInvalid, "line 4"),
            (MADE_UP_FOUNDRY_FILE + f"{MADE_UP_FOUNDRY_KEY}\n", apikey.FoundryFileInvalid, "line 4"),
            (MADE_UP_FOUNDRY_FILE.replace(f"{apikey.FOUNDRY_RESOURCE}={MADE_UP_RESOURCE}", f"{apikey.FOUNDRY_RESOURCE}="),
             apikey.FoundryFileInvalid, f"no value for {apikey.FOUNDRY_RESOURCE}"),
            (MADE_UP_FOUNDRY_FILE.replace(f"{apikey.FOUNDRY_SWITCH}=1", f"{apikey.FOUNDRY_SWITCH}=0"),
             apikey.FoundryFileInvalid, "not 1"),
            ("", apikey.FoundryFileInvalid, "no value for"),
        ]
        for text, error, said in cases:
            with made_up_foundry_file(text), self.assertRaises(error) as raised:
                apikey.read()
            self.assertIn(said, str(raised.exception))
            self.assertNotIn(MADE_UP_FOUNDRY_KEY, str(raised.exception))
        with made_up_foundry_file(mode=0o640), self.assertRaises(apikey.ApiKeyFileReadableByOthers):
            apikey.read()


class WhichProvider(unittest.TestCase):
    def test_foundry_while_its_file_exists_the_anthropic_api_otherwise_and_the_variable_wins(self):
        with made_up_foundry_file() as path:
            for named, chosen in ((None, Provider.FOUNDRY), ("AnthropicApi", Provider.ANTHROPIC_API),
                                  ("Foundry", Provider.FOUNDRY)):
                with mock.patch.dict(os.environ, {apikey.FOUNDRY_FILE_VARIABLE: str(path)}, clear=True):
                    if named:
                        os.environ[apikey.PROVIDER_VARIABLE] = named
                    self.assertEqual(apikey.provider(), chosen, named)
        with mock.patch.dict(os.environ, {apikey.FOUNDRY_FILE_VARIABLE: "/nonexistent/foundry.env"}, clear=True):
            self.assertEqual(apikey.provider(), Provider.ANTHROPIC_API)

    def test_an_unknown_provider_is_a_named_error(self):
        with mock.patch.dict(os.environ, {apikey.PROVIDER_VARIABLE: "Bedrock"}):
            apikey.read.cache_clear()
            with self.assertRaises(apikey.ProviderUnknown) as unknown:
                apikey.read()
            apikey.read.cache_clear()
        self.assertIn("AnthropicApi or Foundry", str(unknown.exception))


class WhereTheKeyGoes(unittest.TestCase):
    def test_every_claude_code_process_gets_the_key_of_the_file_and_not_one_of_the_host(self):
        host = {"PATH": "/usr/bin", "HOME": "/home/u", "ANTHROPIC_API_KEY": "the-shell's", "ANTHROPIC_AUTH_TOKEN": "t",
                "CLAUDE_CODE_OAUTH_TOKEN": "t"}
        with mock.patch.dict(os.environ, host, clear=True), made_up_key_file():
            for env in (agent_env(Path("/t/bash"), Path("/t/ws.claude-tmp")), modelcall.call_env()):
                self.assertEqual(env["ANTHROPIC_API_KEY"], MADE_UP_KEY)
                self.assertFalse({"ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"} & set(env))

    def test_a_process_gets_the_credentials_of_one_provider_only(self):
        host = {"PATH": "/usr/bin", "HOME": "/home/u", "ANTHROPIC_API_KEY": "the-shell's",
                **{name: "the-shell's" for name in apikey.FOUNDRY_VARIABLES}, "ANTHROPIC_FOUNDRY_BASE_URL": "http://x"}
        with mock.patch.dict(os.environ, host, clear=True), made_up_foundry_file():
            for env in (agent_env(Path("/t/bash"), Path("/t/ws.claude-tmp")), modelcall.call_env()):
                self.assertEqual({k: v for k, v in env.items() if k.startswith(("ANTHROPIC", "CLAUDE_CODE_USE"))}, FOUNDRY_ENV)
        with mock.patch.dict(os.environ, host, clear=True), made_up_key_file():
            for env in (agent_env(Path("/t/bash"), Path("/t/ws.claude-tmp")), modelcall.call_env()):
                self.assertEqual({k: v for k, v in env.items() if k.startswith(("ANTHROPIC", "CLAUDE_CODE_USE"))},
                                 {"ANTHROPIC_API_KEY": MADE_UP_KEY})

    def test_no_command_line_holds_the_key(self):
        agent = load_agent_config("claude-code")
        spec = AttemptSpec("label", 1, agent.model, Effort(agent.effort), BINARY, Limits(1, 1.0, 60), load_variant("none"),
                           ShellAccess.TEST_COMMAND_ONLY, TestCommandInPrompt.NAMED)
        with made_up_key_file():
            commands = (agent_command(agent, spec, "the task", Path("/t/bash"), SessionFiles(Path("/t/session")), Path("/t/ws")),
                        modelcall.call_command("claude-sonnet-5-5", BINARY, "system", "prompt", {}, 0.25))
        for command in commands:
            self.assertNotIn(MADE_UP_KEY, " ".join(command))

    def test_docker_is_started_without_any_variable_of_claude_code(self):
        self.assertEqual(sorted(sandbox.DOCKER_ENV), ["HOME", "PATH"])

    def test_the_key_is_replaced_in_the_output_of_a_claude_code_process(self):
        printed = stream({"type": "user", "message": {"content": f"ANTHROPIC_API_KEY={MADE_UP_KEY}"}})
        with made_up_key_file(), process_that_prints(printed, f"error: {MADE_UP_KEY} twice {MADE_UP_KEY}"):
            result, replaced = run_claude_code(["claude"], Path("/"), {}, 60)
        self.assertEqual(replaced, 3)
        self.assertNotIn(MADE_UP_KEY, result.stdout + result.stderr)
        self.assertIn(apikey.REDACTED, result.stdout)
        self.assertEqual(result.stderr.count(apikey.REDACTED), 2)

    def test_the_foundry_key_is_replaced_in_the_output_of_a_claude_code_process(self):
        printed = stream({"type": "user", "message": {"content": f"{apikey.FOUNDRY_KEY_VARIABLE}={MADE_UP_FOUNDRY_KEY}"}})
        with made_up_foundry_file(), process_that_prints(printed, f"error: {MADE_UP_FOUNDRY_KEY}"):
            result, replaced = run_claude_code(["claude"], Path("/"), {}, 60)
        self.assertEqual(replaced, 2)
        self.assertNotIn(MADE_UP_FOUNDRY_KEY, result.stdout + result.stderr)
        self.assertIn(apikey.FOUNDRY_REDACTED, result.stdout + result.stderr)

    def test_output_without_the_key_comes_back_as_it_was(self):
        with made_up_key_file(), process_that_prints("out\n", "err"):
            result, replaced = run_claude_code(["claude"], Path("/"), {}, 60)
        self.assertEqual((result.stdout, result.stderr, replaced), ("out\n", "err", 0))


class FilesAPromptNames(unittest.TestCase):
    """Claude Code 2.1.326 attaches a file a prompt names as `@path`, from anywhere on the host, unless it is told not to.
    That it obeys the two settings below is checked on the real program by tests/claude_probe.py, scenario key-routes."""

    def test_no_claude_code_process_reads_a_prompt_for_files_to_attach(self):
        with made_up_key_file():
            for env in (agent_env(Path("/t/bash"), Path("/t/ws.claude-tmp")), modelcall.call_env()):
                self.assertEqual(env["CLAUDE_CODE_DISABLE_FILE_MENTIONS"], "1")

    def test_the_agent_is_denied_the_folders_of_both_key_files_whichever_provider_is_chosen(self):
        with made_up_key_file() as key, made_up_foundry_file() as foundry:
            folders = [key.resolve().parent, foundry.resolve().parent]
            for provider in Provider:
                with mock.patch.dict(os.environ, {apikey.PROVIDER_VARIABLE: provider.value}):
                    apikey.read.cache_clear()
                    settings = json.loads(SessionFiles(Path("/t/session")).settings())
                self.assertEqual(settings["permissions"], {"deny": [f"Read(/{folder})" for folder in folders]})
        with made_up_key_file() as key, mock.patch.dict(os.environ, {apikey.FOUNDRY_FILE_VARIABLE: str(key.parent / "foundry.env")}):
            settings = json.loads(SessionFiles(Path("/t/session")).settings())
        self.assertEqual(settings["permissions"], {"deny": [f"Read(/{key.resolve().parent})"]})


class AuthOfASession(unittest.TestCase):
    def test_claude_code_is_asked_how_it_would_pay_before_anything_starts(self):
        with made_up_key_file(), process_that_prints(json.dumps(STATUS_KEY)):
            self.assertIsNone(auth_before_start(BINARY))
        with made_up_key_file(), process_that_prints(json.dumps(STATUS_LOGIN)):
            self.assertIn("authMethod 'claude.ai', apiProvider 'firstParty', apiKeySource None", auth_before_start(BINARY))
        with made_up_key_file(), process_that_prints(json.dumps(STATUS_FOUNDRY)):
            self.assertIn("authMethod 'third_party', apiProvider 'foundry'", auth_before_start(BINARY))
        with made_up_key_file(), process_that_prints("not json"):
            self.assertIn("no JSON object", auth_before_start(BINARY))

    def test_on_foundry_claude_code_must_say_foundry_and_no_anthropic_key(self):
        with made_up_foundry_file(), process_that_prints(json.dumps(STATUS_FOUNDRY)):
            self.assertIsNone(auth_before_start(BINARY))
        # What 2.1.326 answers on Foundry when ANTHROPIC_API_KEY is set as well.
        with made_up_foundry_file(), process_that_prints(json.dumps({**STATUS_FOUNDRY, "apiKeySource": "ANTHROPIC_API_KEY"})):
            self.assertIn("apiKeySource 'ANTHROPIC_API_KEY'", auth_before_start(BINARY))
        for status in (STATUS_LOGIN, STATUS_KEY):
            with made_up_foundry_file(), process_that_prints(json.dumps(status)):
                self.assertIn("where authMethod 'third_party', apiProvider 'foundry', apiKeySource None is expected",
                              auth_before_start(BINARY))

    def test_the_source_is_read_from_the_first_line_of_the_session(self):
        self.assertEqual(reported_api_key_source(stream(RECORDED_INIT_KEY)), "ANTHROPIC_API_KEY")
        self.assertEqual(reported_api_key_source(stream(RECORDED_INIT_LOGIN)), "none")
        self.assertIsNone(reported_api_key_source(stream(RESULT)))

    def test_a_session_on_the_key_is_taken_and_one_on_a_login_or_with_no_source_is_not(self):
        with made_up_key_file():
            self.assertIsNone(auth_not_api_key(stream(RECORDED_INIT_KEY, RESULT)))
            self.assertIn("apiKeySource 'none'", auth_not_api_key(stream(RECORDED_INIT_LOGIN, RESULT)))
            self.assertIn("apiKeySource 'none'", auth_not_api_key(stream(RECORDED_INIT_LOGIN)))
            self.assertIn("apiKeySource 'none'", auth_not_api_key(stream(RECORDED_INIT_FOUNDRY)))
            self.assertIn("apiKeySource None", auth_not_api_key(stream(RESULT)))
            self.assertIn("apiKeySource '/login managed key'",
                          auth_not_api_key(stream({**RECORDED_INIT_KEY, "apiKeySource": "/login managed key"})))

    def test_on_foundry_a_session_on_foundry_is_taken_and_one_on_a_login_or_the_anthropic_key_is_not(self):
        with made_up_foundry_file():
            self.assertIsNone(auth_not_api_key(stream(RECORDED_INIT_FOUNDRY, RESULT_FOUNDRY)))
            self.assertIsNone(auth_not_api_key(stream(RECORDED_INIT_FOUNDRY)))
            self.assertIn("fast_mode_disabled_reason 'sdk_opt_in_required'",
                          auth_not_api_key(stream(RECORDED_INIT_LOGIN_TODAY, RESULT)))
            self.assertIn("fast_mode_disabled_reason None", auth_not_api_key(stream(RECORDED_INIT_LOGIN)))
            self.assertIn("apiKeySource 'ANTHROPIC_API_KEY'",
                          auth_not_api_key(stream({**RECORDED_INIT_FOUNDRY, "apiKeySource": "ANTHROPIC_API_KEY"})))
            self.assertIn("apiKeySource None", auth_not_api_key(stream(RESULT_FOUNDRY)))
            self.assertEqual(reported_fast_mode_reason(stream(RECORDED_INIT_FOUNDRY)), "not_first_party")

    def test_the_result_line_must_name_the_provider_as_the_one_that_served_every_model(self):
        with made_up_foundry_file():
            self.assertIn("served by ['firstParty']", auth_not_api_key(stream(RECORDED_INIT_FOUNDRY, RESULT)))
            no_provider = {**RESULT, "modelUsage": {"claude-sonnet-5-5": {"costUSD": 0.01}}}
            self.assertIn("served by [None]", auth_not_api_key(stream(RECORDED_INIT_FOUNDRY, no_provider)))
            self.assertIsNone(auth_not_api_key(stream(RECORDED_INIT_FOUNDRY, {**RESULT, "modelUsage": {}})))
        with made_up_key_file():
            self.assertIsNone(auth_not_api_key(stream(RECORDED_INIT_KEY, RESULT)))
            self.assertIn("served by ['foundry']", auth_not_api_key(stream(RECORDED_INIT_KEY, RESULT_FOUNDRY)))

    def test_a_process_that_never_became_a_session_is_left_to_the_other_checks(self):
        with made_up_key_file():
            self.assertIsNone(auth_not_api_key("not json\n"))

    def test_run_set_stops_at_once_after_a_session_that_was_not_on_the_key(self):
        graded = {"status": {"state": "Graded", "outcome": "Pass"}}
        not_key = {"status": {"state": "Errored", "reason": ErrorReason.AUTH_NOT_API_KEY}}
        self.assertEqual(limit_stop([graded, not_key]), SetResult.STOPPED_BY_AUTH)
        self.assertIsNone(limit_stop([not_key, graded]))


class AuthOfAModelCall(unittest.TestCase):
    def call(self, printed: str, key_file=made_up_key_file) -> modelcall.ModelCall:
        with tempfile.TemporaryDirectory() as temp, key_file(), process_that_prints(printed):
            self.budget = modelcall.Budget(1.0)
            return modelcall.call("class", "claude-sonnet-5-5", BINARY, "system", "prompt", {"type": "object"}, self.budget,
                                  Path(temp) / "work")

    def test_a_call_on_the_key_records_its_auth(self):
        made = self.call(stream(RECORDED_INIT_KEY, RESULT))
        self.assertEqual((made.end, made.output), (CallEnd.ANSWERED, {"ok": True}))
        self.assertEqual((made.record["auth"], made.record["provider"], made.record["reported_api_key_source"],
                          made.record["api_key_redactions"]), (AUTH_API_KEY, Provider.ANTHROPIC_API, "ANTHROPIC_API_KEY", 0))

    def test_a_call_on_foundry_records_its_provider_and_what_the_session_said(self):
        made = self.call(stream(RECORDED_INIT_FOUNDRY, RESULT_FOUNDRY), made_up_foundry_file)
        self.assertEqual((made.end, made.record["provider"], made.record["reported_api_key_source"],
                          made.record["reported_fast_mode_reason"]), (CallEnd.ANSWERED, Provider.FOUNDRY, "none", "not_first_party"))
        with self.assertRaises(modelcall.AuthNotApiKey):
            self.call(stream(RECORDED_INIT_LOGIN_TODAY, RESULT), made_up_foundry_file)

    def test_a_call_on_foundry_whose_output_held_the_foundry_key_is_not_used(self):
        made = self.call(stream(RECORDED_INIT_FOUNDRY, {**RESULT_FOUNDRY, "result": f"the key is {MADE_UP_FOUNDRY_KEY}"}),
                         made_up_foundry_file)
        self.assertEqual((made.end, made.record["api_key_redactions"]), (CallEnd.FAILED, 1))
        self.assertIn(apikey.FOUNDRY_REDACTED, made.record["detail"])
        self.assertNotIn(MADE_UP_FOUNDRY_KEY, json.dumps(made.record))

    def test_a_call_on_a_login_ends_the_command_and_its_cost_still_counts(self):
        with self.assertRaises(modelcall.AuthNotApiKey) as stopped:
            self.call(stream(RECORDED_INIT_LOGIN, RESULT))
        self.assertIn("apiKeySource 'none'", str(stopped.exception))
        self.assertEqual(self.budget.unknown_cost_calls, 1)

    def test_a_call_whose_output_held_the_key_is_not_used(self):
        made = self.call(stream(RECORDED_INIT_KEY, {**RESULT, "result": f"the key is {MADE_UP_KEY}"}))
        self.assertEqual((made.end, made.output, made.record["api_key_redactions"]), (CallEnd.FAILED, None, 1))
        self.assertTrue(made.record["detail"].startswith("ApiKeyInOutput"))
        self.assertNotIn(MADE_UP_KEY, json.dumps(made.record))
        self.assertEqual(made.record["cost"]["kind"], CostKind.MEASURED)


def attempt(label: str, number: int, outcome: str, **settings) -> dict:
    return {"id": f"{label}-{number}", "label": label, "number": number, "model": "claude-opus-5-5", "effort": "medium",
            "claude_code_version": "2.1.326", **settings, "status": {"state": "Graded", "outcome": outcome},
            "cost": {"kind": "Measured", "usd": 0.02}}


class AuthIsASetting(unittest.TestCase):
    SETTINGS = {"agent": "claude-code", "model": "claude-opus-5-5", "effort": "medium", "claude_code_version": "2.1.326",
                "auth": AUTH_API_KEY}

    def test_a_label_of_attempts_from_before_the_key_takes_no_attempt_on_the_key(self):
        check_label_settings([{"id": "t-1", "attempts": [{"label": "pilot", **self.SETTINGS}]}], "pilot", self.SETTINGS)
        on_login = {k: v for k, v in self.SETTINGS.items() if k != "auth"}
        with self.assertRaises(SystemExit) as refused:
            check_label_settings([{"id": "t-1", "attempts": [{"label": "pilot", **on_login}]}], "pilot", self.SETTINGS)
        self.assertIn("'auth': ('NotRecorded', 'ApiKey')", str(refused.exception))

    def test_prove_does_not_judge_an_arm_on_the_key_against_one_from_before_it(self):
        for base, fix, holds in ((AUTH_API_KEY, AUTH_API_KEY, True), (None, AUTH_API_KEY, False), (None, None, True)):
            def with_auth(auth):
                return {"auth": auth} if auth else {}
            tasks = [{"id": f"made-up-{i}", "attempts": [attempt("base", n, "Fail", **with_auth(base)) for n in (1, 2)]
                      + [attempt("fix", n, "Pass", **with_auth(fix)) for n in (1, 2)]} for i in range(24)]
            verdict = judge(comparison(tasks, ["base", "fix"]))
            self.assertEqual(verdict["reason"] != VerdictReason.SETTINGS_DIFFER, holds, (base, fix))
            self.assertEqual(verdict["figures"]["settings"]["base"]["auth"], [base or NOT_RECORDED])

    def test_a_label_takes_no_attempt_of_another_provider_and_one_from_before_ran_on_the_anthropic_api(self):
        foundry = {**self.SETTINGS, "provider": Provider.FOUNDRY.value}
        anthropic = {**self.SETTINGS, "provider": Provider.ANTHROPIC_API.value}
        check_label_settings([{"id": "t-1", "attempts": [{"label": "pilot", **self.SETTINGS}]}], "pilot", anthropic)
        with self.assertRaises(SystemExit) as refused:
            check_label_settings([{"id": "t-1", "attempts": [{"label": "pilot", **self.SETTINGS}]}], "pilot", foundry)
        self.assertIn("'provider': ('AnthropicApi', 'Foundry')", str(refused.exception))

    def test_prove_does_not_judge_an_arm_on_foundry_against_one_on_the_anthropic_api(self):
        for base, fix, holds in ((Provider.FOUNDRY, Provider.FOUNDRY, True), (None, Provider.FOUNDRY, False),
                                 (Provider.ANTHROPIC_API, Provider.FOUNDRY, False), (None, Provider.ANTHROPIC_API, True)):
            def with_provider(provider):
                return {"provider": provider} if provider else {}
            tasks = [{"id": f"made-up-{i}", "attempts": [
                attempt("base", n, "Fail", auth=AUTH_API_KEY, **with_provider(base)) for n in (1, 2)]
                + [attempt("fix", n, "Pass", auth=AUTH_API_KEY, **with_provider(fix)) for n in (1, 2)]} for i in range(24)]
            verdict = judge(comparison(tasks, ["base", "fix"]))
            self.assertEqual(verdict["reason"] != VerdictReason.SETTINGS_DIFFER, holds, (base, fix))
            self.assertEqual(verdict["figures"]["settings"]["base"]["provider"], [base or Provider.ANTHROPIC_API])

    def test_report_names_the_auth_of_a_label(self):
        task = {"id": "made-up-1", "changes": [], "attempts": [attempt("new", 1, "Pass", auth=AUTH_API_KEY),
                                                 attempt("old", 1, "Pass")]}
        paths = RunPaths(Path("/made-up-run"))
        self.assertEqual(label_summary(paths, [task], "new")["auth"], [AUTH_API_KEY])
        self.assertEqual(label_summary(paths, [task], "old")["auth"], [NOT_RECORDED])
        task["attempts"].append(attempt("foundry", 1, "Pass", auth=AUTH_API_KEY, provider=Provider.FOUNDRY))
        self.assertEqual(label_summary(paths, [task], "foundry")["provider"], [Provider.FOUNDRY])
        self.assertEqual(label_summary(paths, [task], "old")["provider"], [Provider.ANTHROPIC_API])


if __name__ == "__main__":
    unittest.main()
