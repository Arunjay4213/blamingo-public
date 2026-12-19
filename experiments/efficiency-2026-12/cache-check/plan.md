# The prompt-cache check: plan, written before any call

Issue #543, decision 220, after PR #553.
Written and committed before `run.py` makes any call; the conditions below are not changed after the run.

## The question

PR #553 sends the three readings of a ticket as one text block marked `cache_control: {"type": "ephemeral"}`, the second and third once the first's response has begun, and records cache writes and reads in the ledger.
It was shown only at $0, against a fake endpoint.
Does Claude Opus 5.5 on our Foundry resource, through the real `foundry.foundry_post` and `model.json_call(..., repeats=3)`:

1. write the prompt to its cache on the first reading and read it on the second and third,
2. see the same input in both forms of the prompt, a string and the one marked block,
3. give three readings of the same form as before, which still differ as samples,
4. finish the three in about the time of one,
5. and bill what the ledger records?

## What is sent

One prompt, three times, as `job-start` sends the readings since #553:

| What | Value |
|---|---|
| Prompt | The first `reading` line's `prompt` of `experiments/auditor-replay-30/out/tox-dev__tox-4388/calls.jsonl`, the smallest recorded reading prompt: 44,297 characters, sha256 `266a657f0786b373ec1a5243a67bc35cf1a8122f3d8812ec4608f256edf594df`; its three recorded readings each used 15,811 input tokens and 1,759 to 1,874 output tokens, $0.098 to $0.101 each, with no cache. |
| Call | `model.json_call(foundry.foundry_post(settings, "high"), "claude-opus-5-5", 4500, foundry.OPUS_5_5, spend, 1.00, questions.READING_SCHEMA, repeats=3)`, asked three times, as `pipeline.read_ticket` asks it. |
| Token count | Two `messages.count_tokens` requests on the same resource, which are not billed: the prompt as a string, and as the one block with `cache_control`. |
| Settings | `--foundry-file`, read only by `foundry.read_settings`; nothing prints or stores the key or the resource. |

Why the prompt is a recorded one and not today's: the check is about the cache, the sending and the reply's form, not about what today's pipeline would ask; a recorded prompt is fixed and its uncached cost is known.

## Cost

| Item | Expected |
|---|---|
| Cache write, first reading | 15,811 × $5 per million = $0.079 |
| Cache reads, second and third | 2 × 15,811 × $0.20 per million = $0.006 |
| Output, three readings | about 3 × 1,800 × $20 per million = $0.108 |
| Token counts | $0 |
| In all | about $0.19 (the same three readings without the cache cost $0.299) |

Hard limit: the ledger's cap is $1.00, and `run.py` refuses to start unless three copies at their most fit under it (one token per byte of the request plus 1,000 at $5 per million, and 4,500 output tokens at $20 per million: about $0.33 each, $0.98 for three), so no outcome can spend more than $1.00.
4,500 output tokens is above every recorded reading's output, thinking included (at most 2,593 on all records; this prompt's three used 1,759 to 1,874); a reply cut off at that limit fails condition 3.
`run.py` also refuses to start when the repo has any change not committed, so the result names the exact code that ran.

## Pass conditions

All five must hold for the check to pass.

| # | Condition | Measured by |
|---|---|---|
| 1 | The first reading's `usage.cache_creation_input_tokens` is at least 15,000, and the second's and third's `usage.cache_read_input_tokens` are each at least 95% of the first's `cache_creation_input_tokens`. | The responses' `usage`, as `run.py` records them. |
| 2 | `count_tokens` gives the same `input_tokens` for the prompt as a string and as the one marked block. | The two counts. |
| 3 | Each of the three replies is parsed by `questions.parse_reading` with no error, and the three reply texts are not all identical. | `run.py` parses each. |
| 4 | The second and third requests are sent after the first's stream has begun, and the last of the three ends within 1.5 times the first's own time (from its sending to its end) after the first was sent. | Times `run.py` takes around each request. |
| 5 | The ledger's total equals the sum over the three responses of their `usage` at $4 input, $5 cache write, $0.20 cache read and $20 output per million, and equals, within $0.01, what Foundry reports for those three calls (the Foundry portal's Monitor tab or Azure Cost Management, read by the person who runs the check and written into the result). | `run.py` for the first; the person for the second. |

If condition 1 fails while the others hold, the likely cause is that the copies were sent before the first's cache entry could be read; the next step is to send them after the first's first content event instead of its first event, at $0 first.
If condition 2 fails, the marked block changes what the model is given, and #553's caching must be turned off until Arunjay decides.

## How to run

At $0, against a fake endpoint in the same process (no key, no network):

```
uv run --project auditor python experiments/efficiency-2026-12/cache-check/run.py --dry --out experiments/efficiency-2026-12/cache-check/dry
```

The dry run checks the script, not the provider: its endpoint answers with made-up usage that shows a cache write and two reads, so its conditions hold by construction.

Paid, from a clean checkout, by the person who holds the key:

```
uv run --project auditor python experiments/efficiency-2026-12/cache-check/run.py --foundry-file ~/.config/blamingo/foundry.env --out experiments/efficiency-2026-12/cache-check/paid
```

It writes `result.json` (the commit, the prompt's sha256, each request's times and `usage`, the token counts, the ledger, each condition's measure and whether it held) and `replies.json` (the three reply texts), and prints one summary line per condition.
