"""The prompt-cache check of plan.md: one recorded reading prompt sent three times as `job-start` sends the readings
since #553, through the real `foundry.foundry_post` and `model.json_call(..., repeats=3)`, under a hard cap of $1.00.

    run.py --foundry-file PATH --out DIR    paid: refuses unless the repo has nothing uncommitted
    run.py --dry --out DIR                  $0: the same code against a fake endpoint served in this process

The key is read only by `foundry.read_settings` and given only to the Anthropic SDK; nothing here prints or stores it
or the resource. Run with the auditor's environment: `uv run --project auditor python <this file> ...`.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from anthropic import AnthropicFoundry

from blamingo_auditor import foundry, model, questions

REPO = Path(__file__).resolve().parents[3]
RECORD = REPO / "experiments" / "auditor-replay-30" / "out" / "tox-dev__tox-4388" / "calls.jsonl"
PROMPT_SHA256 = "266a657f0786b373ec1a5243a67bc35cf1a8122f3d8812ec4608f256edf594df"
MODEL = "claude-opus-5-5"
EFFORT = "high"
MAX_TOKENS = 4_500
CAP_USD = 1.00
COPIES = 3
PRICE = foundry.OPUS_5_5
LEAST_CACHE_WRITE = 15_000
LEAST_READ_SHARE = 0.95
MOST_TIME_TIMES_ONE = 1.5


def recorded_prompt() -> str:
    for line in RECORD.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if entry.get("call") == "reading":
            prompt = entry["prompt"]
            if hashlib.sha256(prompt.encode("utf-8")).hexdigest() != PROMPT_SHA256:
                sys.exit(f"the first reading prompt of {RECORD} is not the one plan.md names")
            return prompt
    sys.exit(f"{RECORD} has no reading")


def commit_of_a_clean_repo(dry: bool) -> str:
    changes = subprocess.run(["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True, check=True)
    if changes.stdout.strip() and not dry:
        sys.exit("the repo has changes not committed; commit them first, so the result names the code that ran")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, check=True)
    return head.stdout.strip() + (" with changes not committed" if changes.stdout.strip() else "")


def most_usd_of_one_copy(prompt: str) -> float:
    """What one copy can cost at most, as `model.json_call` bounds it before sending copies together."""
    request = {
        "model": MODEL, "max_tokens": MAX_TOKENS,
        "messages": [{"role": "user", "content": [{"type": "text", "text": prompt, "cache_control": model.EPHEMERAL}]}],
        "output_config": {"format": {"type": "json_schema", "schema": questions.READING_SCHEMA}},
    }
    tokens_in = len(model._canonical(request).encode("utf-8")) + model.TOKENS_BEYOND_THE_BYTES
    return (tokens_in * max(PRICE.usd_per_million_input, PRICE.usd_per_million_cache_write)
            + MAX_TOKENS * PRICE.usd_per_million_output) / 1_000_000


def usd_of(usage: dict) -> float:
    return (
        usage["input_tokens"] * PRICE.usd_per_million_input + usage["output_tokens"] * PRICE.usd_per_million_output
        + (usage.get("cache_creation_input_tokens") or 0) * PRICE.usd_per_million_cache_write
        + (usage.get("cache_read_input_tokens") or 0) * PRICE.usd_per_million_cache_read
    ) / 1_000_000


class TimedPost:
    """`foundry_post` with the time each request was sent, began to stream and ended, in the order sent."""

    def __init__(self, post):
        self.post = post
        self.requests: list[dict] = []
        self.started_at = time.monotonic()
        self.lock = threading.Lock()

    def seconds(self) -> float:
        return round(time.monotonic() - self.started_at, 3)

    def __call__(self, request: dict, started=None) -> dict:
        content = request["messages"][0]["content"]
        one_marked_block = (isinstance(content, list) and len(content) == 1
                            and set(content[0]) == {"type", "text", "cache_control"}
                            and content[0]["cache_control"] == model.EPHEMERAL)
        record = {"sent_s": self.seconds(), "began_s": None, "ended_s": None, "usage": None, "error": None,
                  "as_one_marked_block": one_marked_block}
        with self.lock:
            self.requests.append(record)

        def began() -> None:
            record["began_s"] = self.seconds()
            if started is not None:
                started()

        try:
            response = self.post(request, started=began)
        except Exception as error:
            record["error"] = type(error).__name__
            raise
        finally:
            record["ended_s"] = self.seconds()
        record["usage"] = {key: response["usage"].get(key) for key in (
            "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
        return response


def counted_tokens(settings: foundry.FoundrySettings, prompt: str) -> dict:
    """The input tokens of the prompt as a string and as the one marked block, by `count_tokens`, which is not billed."""
    client = AnthropicFoundry(base_url=settings.base_url, api_key=settings.api_key)
    forms = {"string": prompt, "one_marked_block": [{"type": "text", "text": prompt, "cache_control": model.EPHEMERAL}]}
    counts = {}
    for name, content in forms.items():
        try:
            counts[name] = client.messages.count_tokens(
                model=MODEL, messages=[{"role": "user", "content": content}]).input_tokens
        except Exception as error:
            counts[name] = f"failed: {type(error).__name__}"
    return counts


def conditions(timed: TimedPost, replies: list, counts: dict, spend: model.Spend) -> list[dict]:
    sent = timed.requests
    held = []

    def condition(number: int, holds: bool | None, measure: object) -> None:
        held.append({"condition": number, "held": holds, "measure": measure})

    usages = [request["usage"] or {} for request in sent]
    if len(sent) == COPIES and all(usages):
        written = usages[0].get("cache_creation_input_tokens") or 0
        reads = [usage.get("cache_read_input_tokens") or 0 for usage in usages[1:]]
        condition(1, written >= LEAST_CACHE_WRITE and all(read >= LEAST_READ_SHARE * written for read in reads),
                  {"first_cache_write": written, "later_cache_reads": reads})
    else:
        condition(1, False, {"requests": len(sent), "errors": [request["error"] for request in sent]})

    condition(2, isinstance(counts.get("string"), int) and counts.get("string") == counts.get("one_marked_block"), counts)

    parsed = []
    for number, reply in enumerate(replies, start=1):
        if not isinstance(reply, str):
            parsed.append(f"no reply: {reply['error']}")
            continue
        try:
            questions.parse_reading(reply, f"reader-{number}")
            parsed.append("parsed")
        except Exception as error:
            parsed.append(f"refused: {type(error).__name__}")
    texts = [reply for reply in replies if isinstance(reply, str)]
    condition(3, parsed == ["parsed"] * COPIES and len(set(texts)) > 1,
              {"parsed": parsed, "distinct_texts": len(set(texts))})

    if len(sent) == COPIES and sent[0]["began_s"] is not None:
        first = sent[0]
        one = first["ended_s"] - first["sent_s"]
        all_three = max(request["ended_s"] for request in sent) - first["sent_s"]
        after_it_began = all(request["sent_s"] >= first["began_s"] for request in sent[1:])
        condition(4, after_it_began and all_three <= MOST_TIME_TIMES_ONE * one, {
            "first_began_s": first["began_s"], "later_sent_s": [request["sent_s"] for request in sent[1:]],
            "first_took_s": round(one, 3), "three_took_s": round(all_three, 3),
        })
    else:
        condition(4, False, {"requests": len(sent)})

    priced = sum(usd_of(usage) for usage in usages if usage)
    condition(5, None if abs(priced - spend.total_usd) < 1e-9 else False, {
        "ledger_usd": round(spend.total_usd, 6), "usage_priced_usd": round(priced, 6),
        "foundry_reported_usd": "to be read from Foundry's Monitor tab or Azure Cost Management and written here",
    })
    return held


class FakeEndpoint:
    """Foundry's Messages API as far as this check uses it, in this process: each message request streams a reading
    whose made-up usage shows a cache write on the first and reads on the later ones, after a pause like a
    generation's; `count_tokens` gives one count for any form. No model, no key, no network."""

    def __init__(self, prompt_tokens: int):
        self.bodies: list[dict] = []
        self.lock = threading.Lock()
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path.endswith("/count_tokens"):
                    self.whole(json.dumps({"input_tokens": prompt_tokens}).encode())
                    return
                with endpoint.lock:
                    endpoint.bodies.append(body)
                    number = len(endpoint.bodies)
                usage = {"input_tokens": 3, "output_tokens": 1,
                         "cache_creation_input_tokens": prompt_tokens if number == 1 else 0,
                         "cache_read_input_tokens": 0 if number == 1 else prompt_tokens}
                reading = json.dumps({"decisions": [{"topic": f"made-up topic {number}", "choice": "made-up choice"}]})
                start = event("message_start", {"type": "message_start", "message": {
                    "id": f"msg_made_up_{number}", "type": "message", "role": "assistant", "model": MODEL, "content": [],
                    "stop_reason": None, "stop_sequence": None, "usage": usage}})
                rest = b"".join([
                    event("content_block_start", {"type": "content_block_start", "index": 0,
                                                  "content_block": {"type": "text", "text": ""}}),
                    event("content_block_delta", {"type": "content_block_delta", "index": 0,
                                                  "delta": {"type": "text_delta", "text": reading}}),
                    event("content_block_stop", {"type": "content_block_stop", "index": 0}),
                    event("message_delta", {"type": "message_delta",
                                            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                                            "usage": {"output_tokens": 1_800}}),
                    event("message_stop", {"type": "message_stop"}),
                ])
                time.sleep(0.1)
                self.close_connection = True
                self.send_response(200)
                self.send_header("Connection", "close")
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(start) + len(rest)))
                self.end_headers()
                self.wfile.write(start)
                self.wfile.flush()
                time.sleep(1.0)
                self.wfile.write(rest)
                self.wfile.flush()

            def whole(self, body: bytes):
                self.close_connection = True
                self.send_response(200)
                self.send_header("Connection", "close")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def settings(self) -> foundry.FoundrySettings:
        return foundry.FoundrySettings(base_url=f"http://127.0.0.1:{self.server.server_port}/anthropic/",
                                       api_key="made-up-key")

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def event(name: str, data: dict) -> bytes:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--foundry-file", type=Path)
    mode.add_argument("--dry", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()

    prompt = recorded_prompt()
    commit = commit_of_a_clean_repo(arguments.dry)
    most = COPIES * most_usd_of_one_copy(prompt)
    if most > CAP_USD:
        sys.exit(f"three copies could cost ${most:.2f} at their most, over the cap of ${CAP_USD:.2f}")

    endpoint = FakeEndpoint(15_811) if arguments.dry else None
    try:
        settings = endpoint.settings if endpoint else foundry.read_settings(arguments.foundry_file)
        timed = TimedPost(foundry.foundry_post(settings, EFFORT))
        spend = model.Spend()
        ask = model.json_call(timed, MODEL, MAX_TOKENS, PRICE, spend, CAP_USD, questions.READING_SCHEMA,
                              repeats=COPIES)
        began_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        replies: list = []
        for _ in range(COPIES):
            try:
                replies.append(ask(prompt))
            except Exception as error:
                replies.append({"error": f"{type(error).__name__}: {error}"})
        counts = counted_tokens(settings, prompt)
    finally:
        if endpoint:
            endpoint.close()

    held = conditions(timed, replies, counts, spend)
    result = {
        "mode": "dry, fake endpoint, $0" if arguments.dry else "paid, Foundry",
        "commit": commit, "began_at": began_at, "model": MODEL, "effort": EFFORT, "max_tokens": MAX_TOKENS,
        "cap_usd": CAP_USD, "most_usd_of_three_copies": round(most, 4),
        "prompt": {"record": str(RECORD.relative_to(REPO)), "sha256": PROMPT_SHA256, "characters": len(prompt)},
        "requests": timed.requests, "token_counts": counts,
        "ledger": [vars(call) for call in spend.calls], "ledger_usd": round(spend.total_usd, 6),
        "conditions": held,
    }
    arguments.out.mkdir(parents=True, exist_ok=True)
    (arguments.out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (arguments.out / "replies.json").write_text(json.dumps(replies, indent=2, ensure_ascii=False) + "\n",
                                                encoding="utf-8")
    print(f"{result['mode']}; commit {commit}; ledger ${spend.total_usd:.6f}; at most ${most:.4f}")
    for item in held:
        state = {True: "held", False: "FAILED", None: "held so far; Foundry's figure to be read by a person"}
        print(f"condition {item['condition']}: {state[item['held']]}: {json.dumps(item['measure'])}")
    return 0 if all(item["held"] is not False for item in held) else 1


if __name__ == "__main__":
    sys.exit(main())
