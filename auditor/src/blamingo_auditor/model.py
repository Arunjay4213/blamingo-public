"""The adapter from a model provider to the `ModelCall` the rest of the package takes, with a ledger of what it spent.

The request is the body of the Anthropic Messages API, which both of the engine's providers accept (Anthropic's API,
and Azure Foundry, whose deployments are named as the model ids).
The HTTPS request itself is the caller's `post`, so this module sends nothing by itself and reads no key.
"""

import hashlib
import json
import os
import threading
from collections import Counter, deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from anthropic import APIStatusError

from blamingo_auditor.questions import ModelCall

# A post may also take `started`, a callable it calls once the provider's response has begun; only a call asked more
# than once in a row with one prompt (`repeats`) passes it.
Post = Callable[..., dict]

# The provider's prompt cache keeps a prefix 5 minutes. A 5-minute write costs 1.25 times the input and a read 0.1
# times it, unless a model's own prices say otherwise (https://platform.claude.com/docs/en/about-claude/pricing,
# "Prompt caching").
CACHE_WRITE_TIMES_INPUT = 1.25
CACHE_READ_TIMES_INPUT = 0.1
EPHEMERAL = {"type": "ephemeral"}
# Tokens a request may hold beyond one per byte of its JSON: the turn's own markers and the format's instructions.
TOKENS_BEYOND_THE_BYTES = 1_000


@dataclass(frozen=True)
class Price:
    """What a model costs, in US dollars per million tokens: input, output, and the input written to and read from the
    provider's prompt cache, which default to the multiples of the input that most models are priced at."""

    usd_per_million_input: float
    usd_per_million_output: float
    usd_per_million_cache_write: float | None = None
    usd_per_million_cache_read: float | None = None

    def __post_init__(self) -> None:
        if self.usd_per_million_cache_write is None:
            object.__setattr__(self, "usd_per_million_cache_write", CACHE_WRITE_TIMES_INPUT * self.usd_per_million_input)
        if self.usd_per_million_cache_read is None:
            object.__setattr__(self, "usd_per_million_cache_read", CACHE_READ_TIMES_INPUT * self.usd_per_million_input)


@dataclass(frozen=True)
class CallSpend:
    """What one call used and cost. `input_tokens` is the input not read from or written to the provider's cache, as
    the Messages API's `usage.input_tokens` counts it."""

    input_tokens: int
    output_tokens: int
    usd: float
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0


class Spend:
    """A ledger of model calls. One ledger may be shared by several `messages_call` callables, and its total is theirs."""

    def __init__(self) -> None:
        """An empty ledger: no call, a total of 0."""
        self._calls: list[CallSpend] = []

    def record(
        self, input_tokens: int, output_tokens: int, price: Price, cache_write_tokens: int = 0,
        cache_read_tokens: int = 0,
    ) -> CallSpend:
        """Add one call and return it, its cost being each count of tokens times its price per million, over a million."""
        usd = (
            input_tokens * price.usd_per_million_input + output_tokens * price.usd_per_million_output
            + cache_write_tokens * price.usd_per_million_cache_write
            + cache_read_tokens * price.usd_per_million_cache_read
        ) / 1_000_000
        call = CallSpend(
            input_tokens=input_tokens, output_tokens=output_tokens, usd=usd, cache_write_tokens=cache_write_tokens,
            cache_read_tokens=cache_read_tokens,
        )
        self._calls.append(call)
        return call

    def add(self, call: CallSpend) -> None:
        """Add a call as another ledger recorded it, such as one a run before this one paid for, so it counts toward
        the total and the cap."""
        self._calls.append(call)

    @property
    def calls(self) -> tuple[CallSpend, ...]:
        """Every call recorded, in the order recorded."""
        return tuple(self._calls)

    @property
    def total_usd(self) -> float:
        """The sum of the cost of every call recorded."""
        return sum(call.usd for call in self._calls)


@dataclass(eq=False)
class BudgetSpent(Exception):
    """A call was refused before the model was called, because the ledger's total had reached the cap."""

    spent_usd: float
    cap_usd: float


@dataclass(eq=False)
class ModelReplyUnusable(Exception):
    """The model answered, and its spend is recorded, but the answer has no text to use or was cut off.

    `stop_reason` is the response's `stop_reason` as the provider gave it, and `text` the text of its `text` blocks,
    joined in order, which is cut off for `max_tokens` and the empty text when there is no such block.
    """

    stop_reason: str
    text: str = ""


class ModelUnreachable(Exception):
    """The call could not be made: the provider's settings could not be read, the request failed after the
    provider's own retries, or a stand-in of prepared replies has none left for the prompt. Nothing was recorded. The
    message never holds a key or the body of the provider's response.

    `http_status` is the status code of the provider's last response when the request failed on one, such as 400 or
    529, and None when no response came: a refused connection, a stream that dropped, or no request at all.
    """

    def __init__(self, message: str, http_status: int | None = None) -> None:
        super().__init__(message)
        self.http_status = http_status


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class CallStore:
    """The responses the provider gave, kept as files under `folder`, each keyed on the exact call: the whole request
    as sent to `post`, the `settings` the post adds to it (such as the effort), and which sample of that request in
    this run it is, counted from 1 in the order the calls are asked, so the three readings of a ticket stay three
    replies and a rerun gives each reader the reply that reader had.

    It only ever gives back the response the very same call got before. It is for reruns of the replay
    (`replay-cases --call-store`); no job of the vault takes one, so a person's task always asks the model.
    A file that is not such a response, or is another call's, is a miss, and the call's response is written over it.
    """

    def __init__(self, folder: Path, settings: dict) -> None:
        self.folder = folder
        self.settings = settings
        self._asked: Counter[str] = Counter()
        self._lock = threading.Lock()

    def entry(self, request: dict) -> dict:
        """The key of the next sample of `request`: the request, the settings and the sample's number."""
        exact = _canonical({"request": request, "settings": self.settings})
        with self._lock:
            self._asked[exact] += 1
            sample = self._asked[exact]
        return {"request": request, "settings": self.settings, "sample": sample}

    def get(self, entry: dict) -> dict | None:
        try:
            stored = json.loads(self._path(entry).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            return None
        if not isinstance(stored, dict) or stored.get("call") != entry or not isinstance(stored.get("response"), dict):
            return None
        return stored["response"]

    def put(self, entry: dict, response: dict) -> None:
        path = self._path(entry)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.partial")
        partial.write_text(_canonical({"call": entry, "response": response}), encoding="utf-8")
        os.replace(partial, path)

    def _path(self, entry: dict) -> Path:
        return self.folder / f"{hashlib.sha256(_canonical(entry).encode('utf-8')).hexdigest()}.json"


def messages_call(
    post: Post, model: str, max_tokens: int, price: Price, spend: Spend, cap_usd: float, repeats: int = 1,
    store: CallStore | None = None,
) -> ModelCall:
    """Return a ModelCall that sends each prompt as one Messages API request through `post` and returns the reply text.

    The request is `{"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]}`.
    The reply text is the text of the response's `content` blocks of type `text`, joined in order.
    The response's `usage` is recorded in `spend` at `price` for every response the provider gave for this call:
    `input_tokens`, `output_tokens`, `cache_creation_input_tokens` and `cache_read_input_tokens`.
    Before each call, BudgetSpent is raised when `spend.total_usd` has reached `cap_usd`, and `post` is not called; the
    call that crosses the cap is recorded and its text returned, and the next one is refused.
    ModelReplyUnusable is raised, after the spend is recorded, when the response has no text block or its
    `stop_reason` is `max_tokens`.
    Any exception `post` raises is raised as ModelUnreachable, with only the exception's type in its message, and its
    HTTP status when it is the SDK's `APIStatusError`, and nothing is recorded, so every caller has three failures to
    handle whatever the SDK or its transport raises.

    `repeats` is how many times in a row the caller asks one prompt, as samples (the three readings of a ticket).
    When it is more than 1, the prompt is sent as one text block marked for the provider's prompt cache, which is the
    same text the string form stands for; and the first ask sends the copies after the first as soon as the provider's
    response to the first has begun (`post` is given `started`), so they read the first's cache and run at the same
    time. Each later ask with the same prompt takes the next copy, records its spend and returns its text, so the
    ledger, the order of the replies and every failure are what asking one at a time gives. The copies are sent
    together only when the ledger has room for all but the last at their most (one token per byte of the request, plus
    TOKENS_BEYOND_THE_BYTES, at the dearer input price, and `max_tokens` of output), so a copy is never refused by
    the cap after it was sent; otherwise the asks are sent one at a time. A copy nobody takes, because the next ask is
    another prompt, has its spend recorded before that ask.

    With a `store`, a call the store holds a response for is answered from it, at no spend, and every response the
    provider gives is put in it.
    """
    return _call(post, model, max_tokens, price, spend, cap_usd, {}, repeats, store)


def json_call(
    post: Post, model: str, max_tokens: int, price: Price, spend: Spend, cap_usd: float, schema: dict,
    repeats: int = 1, store: CallStore | None = None,
) -> ModelCall:
    """As `messages_call`, with the provider asked to hold the reply to a JSON schema.

    The request also carries `"output_config": {"format": {"type": "json_schema", "schema": schema}}`, so the reply
    text is JSON of that shape with nothing around it. The caller's parser still checks it.
    """
    return _call(
        post, model, max_tokens, price, spend, cap_usd, {"output_config": {"format": {"type": "json_schema", "schema": schema}}},
        repeats, store,
    )


def _call(
    post: Post, model: str, max_tokens: int, price: Price, spend: Spend, cap_usd: float, more: dict, repeats: int,
    store: CallStore | None,
) -> ModelCall:
    # Copies of one request sent ahead of the asks that take them, oldest first.
    waiting: deque[tuple[dict, Future]] = deque()
    pool: list[ThreadPoolExecutor] = []

    def request_of(prompt: str) -> dict:
        content: str | list[dict] = prompt
        if repeats > 1:
            content = [{"type": "text", "text": prompt, "cache_control": EPHEMERAL}]
        return {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": content}], **more}

    def obtain(request: dict, entry: dict | None, started: Callable[[], None] | None = None) -> tuple[dict, bool]:
        """The response and whether the provider was paid for it."""
        if entry is not None:
            kept = store.get(entry)
            if kept is not None:
                return kept, False
        response = post(request) if started is None else post(request, started=started)
        if entry is not None:
            store.put(entry, response)
        return response, True

    def entry_of(request: dict) -> dict | None:
        return store.entry(request) if store is not None else None

    def record(response: dict) -> None:
        usage = response["usage"]
        spend.record(
            usage["input_tokens"], usage["output_tokens"], price, usage.get("cache_creation_input_tokens") or 0,
            usage.get("cache_read_input_tokens") or 0,
        )

    def settle_leftovers() -> None:
        while waiting:
            _, copy = waiting.popleft()
            try:
                response, paid = copy.result()
            except Exception:
                continue
            if paid:
                record(response)

    def room_for_copies(request: dict) -> bool:
        most_tokens_in = len(_canonical(request).encode("utf-8")) + TOKENS_BEYOND_THE_BYTES
        most_usd = (
            most_tokens_in * max(price.usd_per_million_input, price.usd_per_million_cache_write)
            + max_tokens * price.usd_per_million_output
        ) / 1_000_000
        return spend.total_usd + (repeats - 1) * most_usd < cap_usd

    def first_with_copies(request: dict) -> tuple[dict, bool]:
        if not pool:
            pool.append(ThreadPoolExecutor(max_workers=repeats, thread_name_prefix="model-copy"))
        entries = [entry_of(request) for _ in range(repeats)]
        # A cache entry can be read only once the response that writes it has begun
        # (https://platform.claude.com/docs/en/build-with-claude/prompt-caching, concurrent requests).
        begun = threading.Event()
        first = pool[0].submit(obtain, request, entries[0], begun.set)
        first.add_done_callback(lambda _: begun.set())
        begun.wait()
        waiting.extend((request, pool[0].submit(obtain, request, entry)) for entry in entries[1:])
        return first.result()

    def ask(prompt: str) -> str:
        request = request_of(prompt)
        if waiting and waiting[0][0] != request:
            settle_leftovers()
        if spend.total_usd >= cap_usd:
            settle_leftovers()
            raise BudgetSpent(spent_usd=spend.total_usd, cap_usd=cap_usd)
        try:
            if waiting:
                response, paid = waiting.popleft()[1].result()
            elif repeats > 1 and room_for_copies(request):
                response, paid = first_with_copies(request)
            else:
                response, paid = obtain(request, entry_of(request))
        except Exception as error:
            # The SDK raises its transport's own errors, not only `anthropic.APIError`, when a stream drops mid-reply.
            if isinstance(error, APIStatusError):
                raise ModelUnreachable(
                    f"the request to {model} failed: {type(error).__name__}, HTTP {error.status_code}",
                    http_status=error.status_code,
                ) from None
            raise ModelUnreachable(f"the request to {model} failed: {type(error).__name__}") from None
        if paid:
            record(response)
        texts = [block["text"] for block in response["content"] if block.get("type") == "text"]
        stop_reason = response["stop_reason"]
        if not texts or stop_reason == "max_tokens":
            raise ModelReplyUnusable(stop_reason=stop_reason, text="".join(texts))
        return "".join(texts)

    return ask
