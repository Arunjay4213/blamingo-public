"""What Claude Code 2.1.326 prints on Foundry when the model's endpoint refuses, and how the engine reads it. No cost.

Each case runs the pinned binary with the engine's own environment for a made-up Foundry key, its requests sent to a
stand-in on localhost (`ANTHROPIC_FOUNDRY_BASE_URL`, the resource left out as Claude Code requires beside a base URL)
that answers every request with one refusal, and a proxy address that refuses every connection, so nothing leaves the
machine. The bodies follow the two shapes a refusal through Foundry can have: Azure's own error object
(`{"error": {"code", "message"}}`) and the Anthropic error object the Foundry endpoint passes on.
Prints per case the fields the engine reads and `limit_end`, and writes the cut-down lines to <out.json>.
Usage (from engine/): uv run python ../experiments/jobs-foundry-2026-11/foundry_limits.py <out.json>"""

import json
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "engine" / "tests"))
from madeupkey import MADE_UP_FOUNDRY_KEY, made_up_foundry_file  # noqa: E402

from blamingo_engine import agentbinary, apikey, proc  # noqa: E402
from blamingo_engine.agent import (auth_not_api_key, claude_code_env, limit_end, read_claude_results,  # noqa: E402
                                   result_events, stream_events)

AZURE_429 = {"error": {"code": "RateLimitReached", "message": (
    "Your requests to claude-opus-5-5 for claude-opus-5-5 in GlobalStandard have exceeded the token rate limit for "
    "your current AIServices S0 pricing tier. Please retry after 1 second.")}}
CASES = {
    "azure-429": (429, AZURE_429),
    "anthropic-429": (429, {"type": "error", "error": {"type": "rate_limit_error", "message": "stand-in: rate limited"}}),
    "anthropic-529": (529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}),
    "azure-503": (503, {"error": {"code": "ServiceUnavailable", "message": "stand-in: the service is busy"}}),
}
ASSISTANT_FIELDS = ("type", "api_error_status", "error", "is_api_error_message")
INIT_FIELDS = ("type", "subtype", "model", "claude_code_version", "apiKeySource", "fast_mode_disabled_reason")
RESULT_FIELDS = ("type", "subtype", "is_error", "api_error_status", "api_error", "num_turns", "total_cost_usd", "result")


def refusing_server(status: int, body: dict, seen: list[str]) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length", 0)))
            seen.append(f"POST {self.path}")
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("retry-after", "1")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            seen.append(f"GET {self.path}")
            self.send_response(404)
            self.send_header("content-length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def run_case(name: str, binary: Path, base_env: dict[str, str]) -> dict:
    status, body = CASES[name]
    seen: list[str] = []
    server = refusing_server(status, body, seen)
    try:
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as cwd:
            env = {k: v for k, v in base_env.items() if k not in (apikey.FOUNDRY_RESOURCE, "CLAUDE_CONFIG_DIR")}
            env.update({"HOME": home, "ANTHROPIC_FOUNDRY_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                        "HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "NO_PROXY": "127.0.0.1"})
            command = [str(binary), "-p", "Say hi.", "--output-format", "stream-json", "--verbose",
                       "--model", "claude-opus-5-5", "--max-turns", "1", "--setting-sources", "project"]
            result = proc.run(command, cwd=Path(cwd), env=env, timeout=900)
    finally:
        server.shutdown()
    events = stream_events(result.stdout)
    assistant = next((e for e in reversed(events) if e.get("type") == "assistant"), {})
    results = result_events(result.stdout)
    retries = [e for e in events if e.get("type") == "system" and e.get("subtype") == "api_retry"]
    measures = read_claude_results(results) if results else {}
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    return {
        "init": {k: init.get(k) for k in INIT_FIELDS}, "auth_not_api_key": auth_not_api_key(result.stdout),
        "case": name, "status_sent": status, "seconds": result.seconds, "finish": result.finish, "exit": result.exit_code,
        "requests": len([s for s in seen if s.startswith("POST")]), "paths": sorted(set(seen)),
        "api_retry_lines": len(retries), "api_retry_statuses": sorted({r.get("error_status") for r in retries}, key=str),
        "api_retry_errors": sorted({str(r.get("error")) for r in retries}),
        "last_assistant": {k: assistant.get(k) for k in ASSISTANT_FIELDS if k in assistant},
        "result": {k: (v[:300] if isinstance(v, str) else v) for k, v in (results[-1] if results else {}).items()
                   if k in RESULT_FIELDS},
        "engine_is_error": measures.get("is_error"), "engine_subtype": measures.get("subtype"),
        "limit_end": limit_end(result.stdout),
        "made_up_key_in_output": MADE_UP_FOUNDRY_KEY in result.stdout + result.stderr,
    }


def main() -> None:
    binary = agentbinary.owned().path
    with made_up_foundry_file():
        base_env = claude_code_env()
        assert base_env.get(apikey.FOUNDRY_KEY_VARIABLE) == MADE_UP_FOUNDRY_KEY, "not the made-up key"
        with ThreadPoolExecutor(len(CASES)) as pool:
            found = list(pool.map(lambda name: run_case(name, binary, base_env), CASES))
    for case in found:
        print(f"{case['case']}: {case['requests']} requests in {case['seconds']:.0f}s, {case['api_retry_lines']} api_retry "
              f"lines {case['api_retry_statuses']} {case['api_retry_errors']}; last assistant {case['last_assistant']}; "
              f"result subtype {case['result'].get('subtype')} is_error {case['result'].get('is_error')} "
              f"status {case['result'].get('api_error_status')} api_error {case['result'].get('api_error')}; "
              f"limit_end -> {case['limit_end']}; init {case['init']}; auth_not_api_key -> {case['auth_not_api_key']}")
    Path(sys.argv[1]).write_text(json.dumps(found, indent=1, default=str) + "\n")


if __name__ == "__main__":
    main()
