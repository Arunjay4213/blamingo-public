import json
import os
import re
import shutil
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from . import apikey, gate, git, proc, sandbox, statement, states, stopcheck
from .agentbinary import UPDATER_OFF, AgentBinary, unchanged
from .agentcall import CALLS_KEYS, background_output_dir, remove_tools, setup_effort, shell_started_marker, write_shell
from .config import LIST_PRICES, AgentConfig, RepoConfig, expand
from .grade import GradeInfraError, grade_diff
from .images import ImageScope, base_date, ensure_bare_image, ensure_image
from .states import (AUTH_API_KEY, FLAGS_OFF, CostKind, Effort, Environment, ErrorReason, ImageState, LoadRecord, Provider,
                     RunState, ShellAccess, StatementKind, StopCheck, TestCommandInPrompt)
from .store import RunPaths, read_jsonl, save_task, write_text
from .variants import Variant
from .workspace import build_sealed, remove_workspace


@dataclass(frozen=True)
class Limits:
    max_turns: int
    max_budget_usd: float
    timeout_seconds: int


@dataclass(frozen=True)
class AttemptSpec:
    """What identifies an attempt: the label it belongs to, its number within the label, and its settings."""

    label: str
    number: int
    model: str
    effort: Effort
    binary: AgentBinary
    limits: Limits
    variant: Variant
    shell: ShellAccess
    test_command_in_prompt: TestCommandInPrompt
    environment: Environment = Environment.PREPARED
    # The statement kind of the arm; None is the run's own kind. See `statement.for_arm`.
    statement_kind: StatementKind | None = None
    stop_check: StopCheck = StopCheck.NONE


def new_session(task_id: str, attempt_id: str) -> str:
    """The label on an attempt's containers, which the engine removes them by.

    Two run directories can hold the same task with the same attempt id (a copy of a run, for example), so the id
    alone would let one command remove the containers of another.
    """
    return f"{task_id}-{attempt_id}-{uuid.uuid4().hex[:8]}"


def tool_lines(agent: AgentConfig, cfg: RepoConfig, environment: Environment, shell: ShellAccess,
               test_command_in_prompt: TestCommandInPrompt, attempt_timeout_seconds: int) -> str:
    """The fixed text after the statement: what the agent's tools do, and its limits."""
    if environment is Environment.BARE:
        template = agent.bare_prompt_suffix
    elif shell is ShellAccess.TEST_COMMAND_ONLY:
        template = agent.prompt_suffix
    elif test_command_in_prompt is TestCommandInPrompt.NAMED:
        template = f"{agent.shell_prompt_suffix} {agent.shell_prompt_test_command}"
    else:
        template = agent.shell_prompt_suffix
    return expand([template], {
        "test_command": " ".join(sandbox.test_command(cfg, ["<test files>"])),
        "attempt_timeout_seconds": str(attempt_timeout_seconds),
        "call_timeout_seconds": str(cfg.test_timeout_seconds),
        "container_memory": sandbox.memory_text(cfg.container_memory),
        "container_cpus": f"{cfg.container_cpus:g}",
    })[0]


def prompt_for(task: dict, agent: AgentConfig, cfg: RepoConfig, spec: AttemptSpec) -> str:
    suffix = tool_lines(agent, cfg, spec.environment, spec.shell, spec.test_command_in_prompt, spec.limits.timeout_seconds)
    return f"{statement.text(task, spec.statement_kind)}\n\n{suffix}"


@dataclass(frozen=True)
class SessionFiles:
    """What Claude Code reads and writes for one session, in a folder of the engine outside the workspace."""

    folder: Path

    @property
    def config_root(self) -> Path:
        """An empty folder that stands in for the workspace as the place of project settings, skills and MCP servers."""
        return self.folder / "config"

    @property
    def instructions(self) -> Path:
        return self.folder / "instructions.jsonl"

    @property
    def debug_log(self) -> Path:
        return self.folder / "debug.log"

    @property
    def stop_check_spec(self) -> Path:
        return self.folder / "stop-check.json"

    @property
    def stop_checks(self) -> Path:
        """One line per firing of the stop check."""
        return self.folder / "stop-checks.jsonl"

    @property
    def stop_check_scratch(self) -> Path:
        return self.folder / "stop-check-copy"

    def make(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)
        self.config_root.mkdir(parents=True)

    def settings(self, stop_check: StopCheck = StopCheck.NONE, timeout_seconds: int = 0,
                 workspace: Path | None = None) -> str:
        """Settings for `--settings`: one hook, run without a shell, that appends each loaded instruction file to a file,
        and rules that deny reading the folders of both key files. With RepoChecks also the stop check's Stop hook
        (stopcheck.py), and rules that deny writing to its program beside `workspace`, to this folder, which holds its
        spec and log, and to the engine's code, which the program runs.

        The file tools need an approval outside the workspace, which nobody gives, and `FILE_MENTIONS_OFF` stops the
        one reader that asks for none. The rules are a second stop. The Read rule is not wider, because Claude Code
        also holds a Bash line against a Read rule, and the agent's lines run in a container with its own `/`.
        """
        record = "import sys; open(sys.argv[1], 'a').write(sys.stdin.read().strip() + '\\n')"
        hook = {"type": "command", "command": sys.executable, "args": ["-I", "-c", record, str(self.instructions)]}
        hooks = {"InstructionsLoaded": [{"hooks": [hook]}]}
        # `//` starts an absolute path in a rule, and a rule for a folder covers everything in it.
        deny = [f"Read(/{folder})" for folder in apikey.credential_folders()]
        if stop_check is StopCheck.REPO_CHECKS:
            hooks["Stop"] = [{"hooks": [stopcheck.hook(workspace, timeout_seconds)]}]
            deny += [f"{tool}(/{path})" for path in (stopcheck.program(workspace), self.folder.resolve(), ENGINE_CODE)
                     for tool in ("Edit", "Write")]
        return json.dumps({"hooks": hooks, "permissions": {"deny": deny}})


# The engine's own code, which the stop check runs.
ENGINE_CODE = Path(__file__).resolve().parent


def agent_command(agent: AgentConfig, spec: AttemptSpec, prompt: str, shell_program: Path, files: SessionFiles,
                  workspace: Path) -> list[str]:
    return expand(agent.command, {
        "binary": str(spec.binary.path), "prompt": prompt, "model": spec.model, "effort": spec.effort, "shell": str(shell_program),
        "max_turns": str(spec.limits.max_turns), "max_budget_usd": f"{spec.limits.max_budget_usd:.2f}",
        "config_root": str(files.config_root), "debug_log": str(files.debug_log),
        "settings": files.settings(spec.stop_check, spec.limits.timeout_seconds, workspace),
    })


# The only variables of the host that a Claude Code process of the engine gets: where programs and its config are, the
# language, and the way to the network. Anything else of the host's environment could change every arm, or every
# reading of Cluster, the way a setting would, as `ANTHROPIC_MODEL` or a `CLAUDE_CODE_` variable of the session that
# started the engine does. No key or provider variable of that shell is taken either: they come from the provider's file.
# `PATH` is for the programs Claude Code starts itself. The engine never finds Claude Code through it.
PASSED_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TZ", "TMPDIR", "CLAUDE_CONFIG_DIR",
              "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS")
# Without it, Claude Code 2.1.326 reads every `@path` in a prompt as a file to attach to its first request, from
# anywhere on the host and through a link, with no permission asked. A prompt is a pull request's text, or holds one,
# and the host has the API key file, the Claude login and the run directories with the hidden tests. With it the
# prompt is sent as the text it is. The name is in the binary and in no help text.
FILE_MENTIONS_OFF = {"CLAUDE_CODE_DISABLE_FILE_MENTIONS": "1"}
# Claude Code fetches the values of its feature flags from Anthropic and caches them in the login's `.claude.json`,
# which every session of the owner rewrites, and the values change the agent's system text. With this switch every
# flag takes the value compiled into the pinned binary (docs/DECISIONS.md, decision 113). The binary reads it, and
# `DISABLE_GROWTHBOOK` the same way, only to say that flags are off; nothing else turns off with it.
REMOTE_FLAGS_OFF = {"CLAUDE_CODE_DISABLE_FEATURE_FLAGS": "1"}


def claude_code_env() -> dict[str, str]:
    """The environment of every Claude Code process the engine starts, an agent under test or a model call."""
    env = {name: os.environ[name] for name in PASSED_ENV if name in os.environ}
    # Claude Code keeps notes per working directory in the login's own folder and loads them into later sessions.
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    # The owner's settings, where the updater may be turned off, are not loaded (`--setting-sources project`).
    env.update(UPDATER_OFF)
    env.update(FILE_MENTIONS_OFF)
    env.update(REMOTE_FLAGS_OFF)
    # The variables of one provider only. With `ANTHROPIC_API_KEY`, Claude Code 2.1.326 in headless mode sends the key
    # and not the login that `HOME` holds (checked against a stand-in API: the request has `x-api-key` and no
    # `authorization`); with the Foundry switch it sends to Foundry. The engine does not rest on that: a session whose
    # first line says otherwise is never used (`auth_not_api_key`).
    env.update(apikey.read().env)
    return env


def run_claude_code(cmd: list[str], cwd: Path, env: dict[str, str], timeout: float,
                    cancel: threading.Event | None = None) -> tuple[proc.Result, int]:
    """Run a Claude Code process. Its output comes back with the API key replaced wherever it stood, and the count.

    Every transcript, record, log line and error message the engine keeps of a session is made from this output, so
    this is the place that keeps the key out of all of them.
    """
    result = proc.run(cmd, cwd=cwd, env=env, timeout=timeout, cancel=cancel)
    stdout, in_stdout = apikey.read().redact(result.stdout)
    stderr, in_stderr = apikey.read().redact(result.stderr)
    return replace(result, stdout=stdout, stderr=stderr), in_stdout + in_stderr


# What `claude auth status --json` of 2.1.326 answers per provider with the engine's environment, as printed on a Linux VM.
# A login answers authMethod "claude.ai" and apiProvider "firstParty"; Foundry with the Anthropic key set as well adds
# apiKeySource "ANTHROPIC_API_KEY".
STATUS_AUTH = {
    Provider.ANTHROPIC_API: {"authMethod": "api_key", "apiProvider": "firstParty", "apiKeySource": apikey.API_KEY_SOURCE},
    Provider.FOUNDRY: {"authMethod": "third_party", "apiProvider": "foundry", "apiKeySource": None},
}
# What the `init` line of a 2.1.326 session says per provider. It names no provider. On Foundry `apiKeySource` is
# "none", as on a login; `fast_mode_disabled_reason` tells the two apart: the binary gives "not_first_party" when the
# provider is neither Anthropic's API nor Vertex, and a session on the login said "sdk_opt_in_required". The init line
# is the one check of a session killed before its result line.
SESSION_AUTH = {
    Provider.ANTHROPIC_API: {"apiKeySource": apikey.API_KEY_SOURCE},
    Provider.FOUNDRY: {"apiKeySource": "none", "fast_mode_disabled_reason": "not_first_party"},
}
# What a 2.1.326 result line names, per model it billed, as `provider`: "the API provider that served this model".
SERVED_BY = {Provider.ANTHROPIC_API: "firstParty", Provider.FOUNDRY: "foundry"}


def _fields(values: dict) -> str:
    return ", ".join(f"{name} {value!r}" for name, value in values.items())


def auth_before_start(binary: AgentBinary) -> str | None:
    """Why Claude Code would not pay with the project's key of the provider, asked of the program before a command
    starts anything.

    None when it would. `claude auth status` makes no model call and reads the same environment a session gets. It
    is asked first because a session names its source only after it has started, and several start at once.
    """
    key = apikey.read()
    result, _ = run_claude_code([str(binary.path), "auth", "status", "--json"], Path("/"), claude_code_env(), 60)
    try:
        status = json.loads(result.stdout)
    except ValueError:
        status = None
    if not isinstance(status, dict):
        return f"`claude auth status --json` printed no JSON object (exit {result.exit_code})"
    want = STATUS_AUTH[key.provider]
    got = {name: status.get(name) for name in want}
    if got == want:
        return None
    return (f"with the project's key for {key.provider} in {', '.join(key.env)}, `claude auth status` reports "
            f"{_fields(got)}, where {_fields(want)} is expected")


def session_init(stream: str) -> dict | None:
    """The session's first line, or None when the session printed no such line."""
    return next((e for e in stream_events(stream) if e.get("type") == "system" and e.get("subtype") == "init"), None)


def reported_api_key_source(stream: str) -> str | None:
    """What the session's first line names as the source of its API key, or None when the session printed no such line."""
    return (session_init(stream) or {}).get("apiKeySource")


def reported_fast_mode_reason(stream: str) -> str | None:
    """Why the session's first line says fast mode is off, which tells a session on Foundry from one on a login."""
    return (session_init(stream) or {}).get("fast_mode_disabled_reason")


def reported_providers(stream: str) -> list[str | None] | None:
    """Who served each model the session's last result line bills, or None when it has no result line."""
    results = result_events(stream)
    return sorted({usage.get("provider") for usage in results[-1].get("modelUsage", {}).values()},
                  key=str) if results else None


def auth_not_api_key(stream: str) -> str | None:
    """Why a session's model calls cannot be taken as paid with the project's key of the provider, or None when its
    first line, and its last result line where it has one, say they were.

    A stream with neither a first line nor a result is a process that never became a session, which is named by
    other checks. A result line that bills no model spent nothing.
    """
    init = session_init(stream)
    if init is None and not result_events(stream):
        return None
    key = apikey.read()
    want = SESSION_AUTH[key.provider]
    got = {name: (init or {}).get(name) for name in want}
    served = reported_providers(stream)
    if got == want and served in (None, [], [SERVED_BY[key.provider]]):
        return None
    return (f"the engine gave the session the project's key for {key.provider} as {', '.join(key.env)}, and the "
            f"session reported {_fields(got)} and served by {served}, where {_fields(want)} and served by "
            f"{[SERVED_BY[key.provider]]} are expected, so its model calls may have been paid with a Claude login or "
            "another key")


def agent_env(shell_program: Path, background_output: Path) -> dict[str, str]:
    """The agent's environment: a few variables of the host, Claude Code's Bash tool pointed at the engine's shell, and
    its temporary folder at the one the shell's containers can read (agentcall.background_output_dir)."""
    return {**claude_code_env(), "CLAUDE_CODE_SHELL": str(shell_program), "CLAUDE_CODE_TMPDIR": str(background_output)}


# Claude Code 2.1.326 loads AGENTS.md through a built-in plugin, which fires no InstructionsLoaded hook. Its one trace
# is this line of the debug log, written when a session starts in a folder with an AGENTS.md and no CLAUDE.md.
AGENTS_MD_LOADED = re.compile(r"AGENTS\.md loaded: (.+)$", re.MULTILINE)


def loaded_instructions(files: SessionFiles, workspace: Path) -> list[dict]:
    """Every instruction file Claude Code said it loaded in a session, in order: its path, why, and how the engine knows.

    A path inside the workspace is relative to it. `reason` is Claude Code's own word: `session_start`, `include`
    (an `@` import, with the importing file as `from`), `nested_traversal` (the agent read a file in that folder, named
    as `from`), `path_glob_match` or `compact`.
    """
    def name(path: str | None) -> str | None:
        if not path:
            return None
        resolved = Path(path).resolve()
        return str(resolved.relative_to(workspace)) if resolved.is_relative_to(workspace) else str(resolved)

    workspace = workspace.resolve()
    loaded = [{"path": name(e["file_path"]), "reason": e.get("load_reason"), "memory_type": e.get("memory_type"),
               "from": name(e.get("parent_file_path") or e.get("trigger_file_path")),
               "recorded_by": LoadRecord.INSTRUCTIONS_LOADED_HOOK} for e in read_jsonl(files.instructions)]
    log = files.debug_log.read_text(errors="replace") if files.debug_log.exists() else ""
    loaded += [{"path": name(path.strip()), "reason": "session_start", "memory_type": "Project", "from": None,
                "recorded_by": LoadRecord.DEBUG_LOG}
               for found in AGENTS_MD_LOADED.findall(log) for path in found.split(", ")]
    return loaded


def session_config(stream: str) -> dict:
    """What the session's first line says Claude Code started with: its tools, MCP servers, plugins, skills and agents."""
    init = next((e for e in stream_events(stream) if e.get("type") == "system" and e.get("subtype") == "init"), {})
    return {key: init.get(key, []) for key in ("tools", "mcp_servers", "plugins", "skills", "agents")}


def reported_version(stream: str) -> str | None:
    """The Claude Code version the session's first line names, or None when the session printed no such line."""
    return next((e.get("claude_code_version") for e in stream_events(stream)
                 if e.get("type") == "system" and e.get("subtype") == "init"), None)


def host_config_loaded(config: dict, instructions: list[dict]) -> list[str]:
    """What reached the session from outside the workspace and Claude Code's own built-in parts. Empty when nothing did."""
    found = [f"MCP server {server.get('name')}" for server in config["mcp_servers"]]
    found += [f"plugin {plugin.get('name')} from {plugin.get('path')}" for plugin in config["plugins"]
              if plugin.get("path") != "builtin"]
    found += [f"instruction file {entry['path']} ({entry['memory_type']})" for entry in instructions
              if Path(entry["path"]).is_absolute() or entry["memory_type"] != "Project"]
    return found


# The instruction files Claude Code loads when a session starts in a folder. One that a variant adds has to be among
# the loaded files, or the attempt measured the agent without the variant.
ROOT_INSTRUCTION_FILES = ("CLAUDE.md", "AGENTS.md", ".claude/CLAUDE.md", ".claude/AGENTS.md")


def variant_files_not_loaded(variant: Variant, workspace: Path, instructions: list[dict]) -> list[str]:
    loaded = {entry["path"] for entry in instructions}
    return [path for path in variant.paths
            if path in ROOT_INSTRUCTION_FILES and (workspace / path).is_file() and path not in loaded]


def bash_calls_run(stream: str) -> int:
    """How many Bash tool calls of a session Claude Code ran, which leaves out the ones it denied."""
    events = stream_events(stream)
    asked = sum(1 for e in events if e.get("type") == "assistant"
                for part in e.get("message", {}).get("content", [])
                if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") == "Bash")
    denied = sum(1 for e in events if e.get("type") == "result"
                 for d in e.get("permission_denials", []) if d.get("tool_name") == "Bash")
    return asked - denied


def _add_counts(total: dict, part: dict) -> dict:
    """Add the numbers of `part` to `total`, key by key and through nested objects. Anything else is taken from `part`."""
    out = dict(total)
    for key, value in part.items():
        if isinstance(value, dict):
            out[key] = _add_counts(out.get(key) if isinstance(out.get(key), dict) else {}, value)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = (out.get(key) if isinstance(out.get(key), (int, float)) else 0) + value
        else:
            out[key] = value
    return out


def read_claude_results(results: list[dict]) -> dict:
    """The measures of a session from all of its result lines. Raises ValueError when there is none.

    Claude Code prints a result line each time a session comes to rest, so a session that a background command woke
    again has several. `total_cost_usd` and `modelUsage` count the whole session up to their line. `num_turns`,
    `usage`, `duration_ms` and `permission_denials` count only the part since the line before, so they are added up.
    An error in any part is the session's: `subtype` and `is_error` are the first part's that reports one.
    """
    if not results or any(not isinstance(r, dict) or "total_cost_usd" not in r for r in results):
        raise ValueError("no Claude Code result object")
    last = results[-1]
    decides = next((r for r in results if r.get("is_error")), last)
    usage: dict = {}
    for result in results:
        # `iterations` describes the last request alone, and a list cannot be added up.
        usage = _add_counts(usage, {k: v for k, v in result.get("usage", {}).items() if k != "iterations"})
    turns = [r["num_turns"] for r in results if r.get("num_turns") is not None]
    reported_ms = [r["duration_ms"] for r in results if r.get("duration_ms") is not None]
    return {
        "cost_usd": last["total_cost_usd"],
        "usage": usage,
        "turns": sum(turns) if turns else None,
        "agent_reported_ms": sum(reported_ms) if reported_ms else None,
        "subtype": decides.get("subtype"),
        "is_error": decides.get("is_error"),
        "api_error_status": decides.get("api_error_status"),
        "api_error": decides.get("api_error"),
        "models_used": sorted(last.get("modelUsage", {})),
        "permission_denials": [d for r in results for d in r.get("permission_denials", [])],
        "result_lines": len(results),
    }


def session_cost(result: proc.Result, last_result_usd: float) -> dict:
    """What a session cost. A result line counts the session only up to itself, so the cost is known only when the
    session exited on its last line. One that was killed after a background command woke it, or that printed on after
    its last result line, spent an unknown amount more, and is charged as Unknown: the budget counts it at the attempt's
    limit. The figure of its last result line is kept as a lower bound."""
    events = stream_events(result.stdout)
    if result.finish is proc.Finish.EXITED and events and events[-1].get("type") == "result":
        return {"kind": CostKind.MEASURED, "usd": last_result_usd}
    return {"kind": CostKind.UNKNOWN, "at_least_usd": last_result_usd}


def cost_at_list_prices(stream: str) -> float | None:
    """The session's cost in dollars as the engine works it out from token counts, to set beside the one Claude Code reports.

    The prompt side is priced request by request, from the usage on each assistant line: input, cache writes by their
    lifetime, cache reads. The output side is the session's output tokens from its last result line, because an
    assistant line holds the count from when its answer began, not the final one. None when the session has no result
    line, or ran a model with no price in `LIST_PRICES`.
    """
    events = stream_events(stream)
    results = [e for e in events if e.get("type") == "result"]
    billed = results[-1].get("modelUsage", {}) if results else {}
    if not billed or any(model not in LIST_PRICES for model in billed):
        return None
    requests = {}
    for event in events:
        message = event.get("message", {}) if event.get("type") == "assistant" else {}
        if message.get("id") and message.get("usage") and message.get("model") in LIST_PRICES:
            requests[message["id"]] = (LIST_PRICES[message["model"]], message["usage"])
    usd = sum(LIST_PRICES[model].output * counts.get("outputTokens", 0) for model, counts in billed.items())
    for price, usage in requests.values():
        writes = usage.get("cache_creation") or {"ephemeral_5m_input_tokens": usage.get("cache_creation_input_tokens", 0)}
        usd += (price.input * usage.get("input_tokens", 0)
                + price.cache_write_5m * writes.get("ephemeral_5m_input_tokens", 0)
                + price.cache_write_1h * writes.get("ephemeral_1h_input_tokens", 0)
                + price.cache_read * usage.get("cache_read_input_tokens", 0))
    return round(usd / 1e6, 6)


def stream_events(stream: str) -> list[dict]:
    """The JSON objects of a stream-json transcript, in order. Lines that are not one are skipped."""
    events = []
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def result_events(stream: str) -> list[dict]:
    """Every `{"type": "result"}` line of a stream-json transcript, in order."""
    return [event for event in stream_events(stream) if event.get("type") == "result"]


# Claude Code's own value of `api_error` for the account's usage limit: a plan limit (session, weekly, per model) or a
# spend cap. Every other refusal with status 429 is a throttle that clears without a reset.
API_ERROR_USAGE_LIMIT = "usage_limit_reached"
LIMIT_OF_STATUS = {429: ErrorReason.RATE_LIMITED, 529: ErrorReason.OVERLOADED}
LIMIT_OF_ERROR = {"rate_limit": ErrorReason.RATE_LIMITED, "overloaded": ErrorReason.OVERLOADED}


def is_api_retry(event: dict) -> bool:
    """A line Claude Code 2.1.326 prints each time it waits to send a refused request again, before the next answer.

    Its fields, read from the binary and seen against a stand-in that refused every request: `attempt`, `max_retries`,
    `retry_delay_ms`, `error_status` (the HTTP status, or null) and `error` (`rate_limit` for a 429, `overloaded` for a
    529, else `authentication_failed`, `server_error` or `unknown`). It gives up after 10 tries of a 429, about 3 minutes.
    """
    return event.get("type") == "system" and event.get("subtype") == "api_retry"


def limit_of(event: dict) -> ErrorReason | None:
    """The limit one line names: a result line, an assistant line that wraps an API error, or an `api_retry` line.
    None when it names none."""
    if event.get("api_error") == API_ERROR_USAGE_LIMIT:
        return ErrorReason.USAGE_LIMIT
    status = event.get("error_status") if is_api_retry(event) else event.get("api_error_status")
    error = event.get("error")
    return LIMIT_OF_STATUS.get(status) or (LIMIT_OF_ERROR.get(error) if isinstance(error, str) else None)


def limit_end(stream: str) -> ErrorReason | None:
    """The account or capacity limit that ended a session, or None when it ended any other way.

    Claude Code 2.1.296 ends a turn that died on an API error with a result line of `subtype: "success"` and
    `is_error: true`, the error text in `result` and the HTTP status in `api_error_status`. A session killed before its
    result line (at the time limit, for example) is read from its last request line: the assistant line that wraps the
    error, with the same fields, or the retry line of a refused request Claude Code was still waiting to send again.
    An API error that Claude Code retried and got past leaves an answer or a result line without `is_error` after it,
    and is not an end. A result line followed by more requests (a background command woke the session) is not the
    session's end, so its last request line is read (issue #256).
    """
    events = stream_events(stream)
    last_result = next((i for i in range(len(events) - 1, -1, -1) if events[i].get("type") == "result"), None)
    last_request = next((i for i in range(len(events) - 1, -1, -1)
                         if events[i].get("type") == "assistant" or is_api_retry(events[i])), None)
    request = [events[last_request]] if last_request is not None else []
    if last_result is not None and (last_request is None or last_request < last_result):
        if not events[last_result].get("is_error"):
            return None
        request = [events[last_result], *request]
    return next((limit_of(e) for e in request if limit_of(e)), None)


def refused_retries(stream: str) -> list[dict]:
    """Every retry line of a refused request in the session, whether Claude Code got past it or not."""
    return [e for e in stream_events(stream) if is_api_retry(e)]


def reported_models(stream: str) -> list[str]:
    """Every model the session says ran: the one its `init` line starts with, and each one its result line bills."""
    events = stream_events(stream)
    init = [e["model"] for e in events if e.get("type") == "system" and e.get("subtype") == "init" and e.get("model")]
    billed = [m for e in events if e.get("type") == "result" for m in e.get("modelUsage", {})]
    return sorted({*init, *billed})


# What a session of Claude Code 2.1.326 says about a model beside its id. None of it names a snapshot: the id has no
# date, and no line carries a version or a fingerprint of the model, so a provider that moves the id leaves no trace
# here. These are the fields that would show another serving of the same id.
MODEL_USAGE_FIELDS = ("canonicalModel", "provider", "contextWindow", "maxOutputTokens", "costBasis")
REQUEST_USAGE_FIELDS = ("service_tier", "inference_geo", "speed")


def model_details(result: dict) -> dict:
    """Per model a result object bills, what it says of the model beside the id."""
    return {model: {field: usage.get(field) for field in MODEL_USAGE_FIELDS}
            for model, usage in result.get("modelUsage", {}).items()}


def reported_model_details(stream: str) -> dict:
    """Per model of a session: the last result line's `model_details`, and how its requests were served.

    `served` holds every distinct combination of service tier, place and speed that an answer of the model names.
    """
    events = stream_events(stream)
    results = [e for e in events if e.get("type") == "result"]
    details = model_details(results[-1]) if results else {}
    for event in events:
        message = event.get("message", {}) if event.get("type") == "assistant" else {}
        if message.get("model") and isinstance(message.get("usage"), dict):
            served = {field: message["usage"].get(field) for field in REQUEST_USAGE_FIELDS}
            seen = details.setdefault(message["model"], {}).setdefault("served", [])
            if served not in seen:
                seen.append(served)
    return details


def _keep_files(paths: RunPaths, task: dict, attempt: dict, result: proc.Result) -> None:
    """Everything the Cluster stage will read later, outside the task file so the task file stays small."""
    folder = paths.attempt_dir(task["id"], attempt["id"])
    calls_key = CALLS_KEYS[ShellAccess(attempt["shell"])]
    files = {
        "transcript": ("transcript.jsonl", result.stdout),
        "stderr": ("stderr.txt", result.stderr),
        "diff": ("diff.patch", attempt["diff"]),
        calls_key: (f"{calls_key}.jsonl", "".join(json.dumps(c) + "\n" for c in attempt[calls_key])),
    }
    attempt["files"] = {}
    for key, (name, text) in files.items():
        write_text(folder / name, text)
        attempt["files"][key] = str((folder / name).relative_to(paths.run_dir))


def run_attempt(cfg: RepoConfig, agent: AgentConfig, paths: RunPaths, task: dict, spec: AttemptSpec,
                scope: ImageScope, cancel: threading.Event, replaces: str | None = None) -> dict:
    """One agent attempt on one task, ending Graded or Errored. Never retries.

    The caller must make sure no other attempt of the same task runs at the same time: the task file is rewritten whole.
    """
    started = time.monotonic()
    attempt = states.queue_attempt(task, {
        "label": spec.label, "number": spec.number, "agent": agent.name, "model": spec.model, "effort": spec.effort,
        "claude_code_version": spec.binary.version, "agent_binary": spec.binary.record(), "auth": AUTH_API_KEY,
        "provider": apikey.read().provider, "remote_flags": FLAGS_OFF,
        "variant": spec.variant.record(), "shell": spec.shell, "test_command_in_prompt": spec.test_command_in_prompt,
        "environment": spec.environment, "stop_check": spec.stop_check,
        "statement_kind": spec.statement_kind or statement.kind_of(task),
        "statement_sha256": statement.sha256(task, spec.statement_kind),
        "limits": asdict(spec.limits), "cost": {"kind": CostKind.NOT_STARTED},
        "run_dir": str(paths.run_dir.resolve()),
    })
    if replaces:
        attempt["replaces"] = replaces
    name = f"agent-{task['id']}-{attempt['id']}"
    workspace = paths.agent_workspace(name)
    tools = paths.work / f"{name}.tools"
    calls_log = paths.work / f"{name}.calls.jsonl"
    files = SessionFiles(paths.work / f"{name}.session")
    attempt["session"] = new_session(task["id"], attempt["id"])
    environment = sandbox.environment_name(attempt["session"])
    save_task(paths, task)
    try:
        try:
            problems = build_sealed(paths.mirror, task, workspace, cfg.checkout_files, spec.variant)
        except git.OverlayDidNotApply as e:
            states.error_attempt(attempt, ErrorReason.VARIANT_DID_NOT_APPLY, str(e)[-1500:])
            return attempt
        if problems:
            states.error_attempt(attempt, ErrorReason.SEAL_BROKEN, "; ".join(problems))
            return attempt
        image = ensure_image(cfg, paths.images, workspace, scope, base_date(paths.mirror, task["base_commit"]))
        attempt["image"], attempt["image_id"], attempt["base_image"] = image.tag, image.image_id, cfg.base_image
        if image.state is not ImageState.READY:
            states.error_attempt(attempt, ErrorReason.GRADE_ENV_FAILED, f"image {image.state}: {image.detail[-800:]}")
            return attempt
        # The stop check runs the gate where Grade runs it, in the prepared image, whatever the agent's calls run in.
        prepared_tag = image.tag
        if spec.environment is Environment.PREPARED and gate.agent_uses_lint_image(cfg):
            # The agent's lint and type checks are its repo's CI's, as the gate's are; the tests' `python` is unchanged.
            image = gate.lint_image(cfg, paths, task["base_commit"], image.tag, scope)
            attempt["image"], attempt["image_id"] = image.tag, image.image_id
            if image.state is not ImageState.READY:
                states.error_attempt(attempt, ErrorReason.GRADE_ENV_FAILED, f"image {image.state}: {image.detail[-800:]}")
                return attempt
        if spec.environment is Environment.BARE:
            # Grade still runs in the prepared image. The agent's calls run in the Bare one.
            image = ensure_bare_image(cfg, paths.images, workspace, scope, image)
            attempt["image"], attempt["image_id"] = image.tag, image.image_id
            if image.state is not ImageState.READY:
                states.error_attempt(attempt, ErrorReason.GRADE_ENV_FAILED, f"image {image.state}: {image.detail[-800:]}")
                return attempt
        if cancel.is_set():
            states.error_attempt(attempt, ErrorReason.INTERRUPTED, "stopped before the agent started")
            return attempt
        remove_tools(tools)
        calls_log.unlink(missing_ok=True)
        shell_started_marker(calls_log).unlink(missing_ok=True)
        shell_program = write_shell(tools, cfg, image.tag, workspace, calls_log, attempt["session"], spec.shell,
                                    spec.environment)
        if spec.environment is Environment.BARE:
            try:
                sandbox.start_environment(cfg, image.tag, workspace, attempt["session"], background_output_dir(workspace))
            except sandbox.EnvironmentNotStarted as e:
                states.error_attempt(attempt, ErrorReason.ENVIRONMENT_LOST, str(e))
                return attempt
        attempt["prompt"] = prompt_for(task, agent, cfg, spec)
        files.make()
        if spec.stop_check is StopCheck.REPO_CHECKS:
            stopcheck.write_spec(files.stop_check_spec, cfg, paths, task, attempt["id"], prepared_tag, attempt["session"],
                                 workspace, spec.variant.paths_at(paths.mirror, task["base_commit"]), files.stop_checks,
                                 files.stop_check_scratch)
        cmd = agent_command(agent, spec, attempt["prompt"], shell_program, files, workspace)
        attempt["command"] = cmd
        states.start_attempt(attempt)
        save_task(paths, task)

        # The agent runs on the host with the API key in its environment. Only its Bash tool runs code, and its shell
        # runs it in containers, which get nothing of that environment.
        result, key_in_output = run_claude_code(cmd, workspace, agent_env(shell_program, background_output_dir(workspace)),
                                                spec.limits.timeout_seconds, cancel)
        attempt["cost"] = {"kind": CostKind.UNKNOWN}
        if spec.environment is Environment.BARE:
            attempt["environment_end"] = sandbox.environment_state(environment, with_size=True)
            sandbox.remove_environment(environment)
        attempt["leftover_containers"] = sandbox.kill_session(attempt["session"])
        calls, key_in_calls = apikey.read().redact(calls_log.read_text() if calls_log.exists() else "")
        attempt[CALLS_KEYS[spec.shell]] = [json.loads(line) for line in calls.splitlines() if line.strip()]
        if spec.stop_check is StopCheck.REPO_CHECKS:
            fired, key_in_stop_checks = apikey.read().redact(files.stop_checks.read_text() if files.stop_checks.exists() else "")
            key_in_calls += key_in_stop_checks
            attempt["stop_checks"] = [json.loads(line) for line in fired.splitlines() if line.strip()]
            attempt["stop_check_summary"] = stopcheck.summary(attempt["stop_checks"])
        shell_started = shell_started_marker(calls_log).exists()
        if spec.shell is ShellAccess.CONTAINER_SHELL:
            attempt["setup"] = setup_effort(attempt["shell_calls"])
        attempt["wall_seconds"] = result.seconds
        attempt["exit_code"] = result.exit_code
        attempt["stderr_tail"] = proc.tail(result.stderr)
        attempt["instruction_files"] = loaded_instructions(files, workspace)
        not_loaded = variant_files_not_loaded(spec.variant, workspace, attempt["instruction_files"])
        attempt["nested_git_removed"] = git.remove_nested_git(workspace)
        attempt["environment_folders_left_out"] = git.environment_folders(workspace)
        attempt["diff"], key_in_diff = apikey.read().redact(git.working_diff(workspace, attempt["environment_folders_left_out"]))
        attempt["api_key_redactions"] = key_in_output + key_in_calls + key_in_diff
        attempt["ignored_paths_left_out"] = git.ignored_paths(workspace, attempt["environment_folders_left_out"])
        _keep_files(paths, task, attempt, result)
        if agent.output_format == "claude-stream-json":
            try:
                attempt["measures"] = read_claude_results(result_events(result.stdout))
                # The last line holds the final message of the session.
                attempt["agent_output"] = result_events(result.stdout)[-1]
                attempt["measures"]["cost_at_list_prices_usd"] = cost_at_list_prices(result.stdout)
                attempt["cost"] = session_cost(result, attempt["measures"]["cost_usd"])
            except ValueError as e:
                attempt["agent_output"] = proc.tail(result.stdout, 2000)
                attempt["output_problem"] = str(e)
            attempt["reported_models"] = reported_models(result.stdout)
            attempt["reported_model_details"] = reported_model_details(result.stdout)
            attempt["reported_claude_code_version"] = reported_version(result.stdout)
            attempt["reported_api_key_source"] = reported_api_key_source(result.stdout)
            attempt["reported_fast_mode_reason"] = reported_fast_mode_reason(result.stdout)
            attempt["session_config"] = session_config(result.stdout)
        else:
            attempt["agent_output"] = proc.tail(result.stdout, 20000)

        # First of all the checks: commands that ran outside the engine's shell ran on the host, whatever else happened.
        if agent.output_format == "claude-stream-json" and not shell_started and bash_calls_run(result.stdout):
            states.error_attempt(attempt, ErrorReason.SHELL_NOT_IN_CONTAINER,
                                 f"Claude Code ran {bash_calls_run(result.stdout)} Bash calls and never started {shell_program}")
            return attempt
        # A session that was not paid with the project's key spent a Claude login, and run-set stops on it.
        not_key = auth_not_api_key(result.stdout) if agent.output_format == "claude-stream-json" else None
        if not_key:
            states.error_attempt(attempt, ErrorReason.AUTH_NOT_API_KEY, not_key)
            return attempt
        # An attempt whose output, shell calls or diff held the key saw the key, and is not a clean attempt.
        if attempt["api_key_redactions"]:
            states.error_attempt(attempt, ErrorReason.API_KEY_IN_OUTPUT,
                                 f"the provider's key stood {attempt['api_key_redactions']} times in the session's output, "
                                 f"its shell calls or its diff, and was replaced by {apikey.read().redacted} before "
                                 "anything was stored")
            return attempt
        # Next: a session of a program that is not the pinned one measured another agent, however it ended.
        if not unchanged(spec.binary):
            states.error_attempt(attempt, ErrorReason.AGENT_BINARY_CHANGED,
                                 f"{spec.binary.path} is no longer the file with sha256 {spec.binary.sha256}")
            return attempt
        if attempt.get("reported_claude_code_version") not in (None, spec.binary.version):
            states.error_attempt(attempt, ErrorReason.CLAUDE_CODE_VERSION_DIFFERS,
                                 f"the engine pins {spec.binary.version}, the session reported "
                                 f"{attempt['reported_claude_code_version']}")
            return attempt
        # Then: what the owner's own Claude setup put into the session would be in every arm, and is no result of the repo.
        leaked = host_config_loaded(attempt["session_config"], attempt["instruction_files"]) if "session_config" in attempt else []
        if leaked:
            states.error_attempt(attempt, ErrorReason.HOST_CONFIG_LOADED, "; ".join(leaked)[:1500])
            return attempt
        if result.finish is proc.Finish.CANCELLED:
            states.error_attempt(attempt, ErrorReason.INTERRUPTED, f"stopped by the user after {result.seconds}s")
            return attempt
        if agent.output_format == "claude-stream-json":
            # Before the time limit and the crash check: a session that sat at a limit until it was killed ended on the limit.
            limit = limit_end(result.stdout)
            if limit:
                states.error_attempt(attempt, limit, f"{result.finish}, exit {result.exit_code}: "
                                                     f"{proc.tail(json.dumps(attempt['agent_output']), 500)}")
                return attempt
            # A session killed at its time limit after the provider refused a request lost that time to the provider,
            # whether Claude Code was still retrying or had got past it (issue #256), so its diff is no measure of the
            # agent: a 429 or 529 is the limit it names, any other refusal as one that gave up on a 503 is.
            retries = refused_retries(result.stdout) if result.finish is proc.Finish.TIMED_OUT else []
            if retries:
                named = next((limit_of(r) for r in retries if limit_of(r)), None)
                waited = sum(r.get("retry_delay_ms") or 0 for r in retries) / 1000
                states.error_attempt(attempt, named or ErrorReason.AGENT_REPORTED_ERROR,
                                     f"killed at the time limit of {spec.limits.timeout_seconds}s after Claude Code "
                                     f"retried a refused request {len(retries)} times, {waited:.0f}s of waits in all: "
                                     f"{json.dumps(retries[-1])[:500]}")
                return attempt
        # The time limit is the attempt's, as the turn and dollar limits are: an attempt killed at it is graded on its
        # diff as it stands. Running it again until one finished in time would favour the arm that times out more
        # (decision 155).
        attempt["finish"] = result.finish
        killed_at_time_limit = result.finish is proc.Finish.TIMED_OUT
        if spec.environment is Environment.BARE and not attempt["environment_end"]["running"]:
            # Every call after the container went away failed for a reason that is ours, so the diff is not graded.
            states.error_attempt(attempt, ErrorReason.ENVIRONMENT_LOST, attempt["environment_end"]["detail"])
            return attempt
        if agent.output_format == "claude-stream-json":
            if "measures" not in attempt and not killed_at_time_limit:
                states.error_attempt(attempt, ErrorReason.AGENT_CRASHED,
                                     f"exit {result.exit_code}, unreadable output: {attempt['output_problem']}")
                return attempt
            # Hitting our own turn or budget limit is the agent not finishing, which is graded. Anything else is ours.
            subtype = attempt.get("measures", {}).get("subtype") or ""
            if attempt.get("measures", {}).get("is_error") and not subtype.startswith("error_max"):
                states.error_attempt(attempt, ErrorReason.AGENT_REPORTED_ERROR,
                                     f"{subtype}: {proc.tail(json.dumps(attempt['agent_output']), 500)}")
                return attempt
            # A session with a result and no version named is not known to be the pinned version.
            if attempt["reported_claude_code_version"] is None:
                states.error_attempt(attempt, ErrorReason.CLAUDE_CODE_VERSION_DIFFERS,
                                     f"the engine pins {spec.binary.version}, the session reported no version")
                return attempt
            # A run on another model is not a result for the model asked for, whatever its diff does.
            if any(m != spec.model for m in attempt["reported_models"]):
                states.error_attempt(attempt, ErrorReason.REPORTED_MODEL_DIFFERS,
                                     f"asked for {spec.model}, the agent reported {', '.join(attempt['reported_models'])}")
                return attempt
            # A fix the agent never loaded was not tested, whatever the diff does.
            if not_loaded:
                states.error_attempt(attempt, ErrorReason.VARIANT_NOT_LOADED,
                                     f"variant {spec.variant.name} has {', '.join(not_loaded)}, and Claude Code loaded "
                                     f"{', '.join(e['path'] for e in attempt['instruction_files']) or 'no instruction file'}")
                return attempt
            # A stop check that did not run as the arm says was not tested either.
            failed = stopcheck.not_run_as_set(attempt.get("stop_checks"), subtype, killed_at_time_limit)
            if spec.stop_check is StopCheck.REPO_CHECKS and failed:
                states.error_attempt(attempt, ErrorReason.STOP_CHECK_FAILED, failed)
                return attempt

        try:
            graded = grade_diff(cfg, paths, task, attempt["diff"], attempt["id"], scope,
                                spec.variant.paths_at(paths.mirror, task["base_commit"]))
        except GradeInfraError as e:
            attempt["grade_check"] = e.check
            states.error_attempt(attempt, e.reason, e.detail)
            return attempt
        attempt["grade_check"] = graded.check
        if graded.gate_check is not None:
            attempt["gate_check"] = graded.gate_check
        states.grade_attempt(attempt, graded.outcome, (f"killed at the time limit of {spec.limits.timeout_seconds}s, "
                                                       "the diff as it stood: " if killed_at_time_limit else "")
                             + graded.detail)
        return attempt
    except Exception as e:  # noqa: BLE001 - a bug in the engine must still leave the attempt in a final state
        if attempt["status"]["state"] == RunState.RUNNING and attempt["cost"]["kind"] == CostKind.NOT_STARTED:
            attempt["cost"] = {"kind": CostKind.UNKNOWN}
        states.error_attempt(attempt, ErrorReason.ENGINE_ERROR, f"{type(e).__name__}: {e}"[-1500:])
        return attempt
    finally:
        attempt["total_seconds"] = round(time.monotonic() - started, 1)
        save_task(paths, task)
        sandbox.kill_session(attempt["session"])
        remove_workspace(workspace)
        remove_tools(tools)
        shutil.rmtree(files.folder, ignore_errors=True)
        calls_log.unlink(missing_ok=True)
        shell_started_marker(calls_log).unlink(missing_ok=True)


def interrupt_unfinished(paths: RunPaths, task: dict) -> list[str]:
    """Mark attempts a crashed command left Queued or Running as Errored(Interrupted), and remove what they left behind.

    Its containers are removed only for an attempt started from this run directory. A copy of a run directory holds
    the original's unfinished attempts with their session labels, and while the original's command runs, those
    containers are that command's. Everything else removed is in this directory or named by it.
    """
    found = []
    here = str(paths.run_dir.resolve())
    for attempt in task.get("attempts", []):
        state = attempt["status"]["state"]
        if state in (RunState.QUEUED, RunState.RUNNING):
            if state == RunState.RUNNING and attempt["cost"]["kind"] == CostKind.NOT_STARTED:
                attempt["cost"] = {"kind": CostKind.UNKNOWN}
            detail = "found unfinished when the next command started"
            if attempt.get("run_dir") == here:
                sandbox.kill_session(attempt["session"])
            else:
                started_from = attempt.get("run_dir") or "a run directory it does not name (it is from before 2026-11-19)"
                detail += (f"; it was started from {started_from}, so its containers were left to the command there "
                           f"(docker ps --all --filter label={sandbox.LABEL_SESSION}={attempt['session']})")
            states.error_attempt(attempt, ErrorReason.INTERRUPTED, detail)
            name = f"agent-{task['id']}-{attempt['id']}"
            remove_workspace(paths.agent_workspace(name))
            git.remove_checkout(paths.work / f"grade-{task['id']}-{attempt['id']}")
            remove_tools(paths.work / f"{name}.tools")
            shutil.rmtree(paths.work / f"{name}.session", ignore_errors=True)
            calls_log = paths.work / f"{name}.calls.jsonl"
            calls_log.unlink(missing_ok=True)
            shell_started_marker(calls_log).unlink(missing_ok=True)
            found.append(attempt["id"])
    if found:
        save_task(paths, task)
    return found
