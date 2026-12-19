# The Lean check on PR #461, 2026-12-08

## The question

Are the exact rules of #437's ticket about `_retry_after_seconds` chosen at the seal and `Proved` in Lean on PR #461's version of it?

Issue #537 made this possible: the seal now offers the rule chooser each function of the agreed shape by its name and signature, and the judge proves such a rule on the change's version after a `Passed` verdict (PR #539).
Build 5 (`../build5-2026-12-08`) ran before that fix and ended `rules_state` `NotAsked` and `proofs_state` `NoRuleToProve`.

## What can be proved here, and what cannot

PR #461's helper is the one pure function the change adds:

```python
def _retry_after_seconds(value: str | None) -> int | None:
    if value is None or not re.fullmatch(r"[0-9]+", value.strip()):
        return None
    return int(value)
```

Of the ticket's four requirements, only one is about the helper alone: "A Retry-After that is not a whole number of seconds (an HTTP date, an empty value, a negative number) counts as absent."
The 60-second cap is not in the helper: PR #461 applies it in `api_request` (`wait = min(retry_after, MAX_RETRY_AFTER_SECONDS)`), and `api_request` cannot be proved, since it is not annotated with types the proofs handle and it makes network requests.
So the expected outcome is at most one rule chosen about `_retry_after_seconds`; a rule about the cap, the waits of 1 and 2 seconds, or other statuses stays with the sealed tests.

## Why not `replay-cases`

`replay-cases` runs no proofs today: `cases.py` writes a suite and runs it on the trees, and never calls `jobs.prove_rules`.
It also offers only `--runner container` or `local`, not `split`.
The smallest way that proves is the vault's own scripts (`prepare.sh`, `build_image.sh`, `start.sh`, `seal.sh`, `judge.sh`) run on a Linux VM with a local vault, as `vault-repo/tests/test_this_repo.py` and the #451 reproduction (`../build5-guard-2026-12-07/repro.py`) run them.
They run `job-start`, `job-seal` and `job-judge` with `--runner split` and the image built from this repo's lock files at the base, as the live vault does.

## Inputs

No input is drawn at random, so there is no seed.

| Input | Value |
|---|---|
| Repo | `Arunjay4213/blamingo`, a local bare repository holding only the base and head below, given to the vault as the target's `url` |
| Base | `30dbf67a34b71d8306ae502b63c5459134bac639`, the live build 5 task's |
| Head (the one attempt) | `5146df9738a048738d9c7afd572d1bb012d0b16b`, PR #461 |
| Ticket | `ticket.txt`, #437's text as build 5's start got it (a copy of `../build5-guard-2026-12-07/ticket.txt`) |
| Shape | `[{"name": "blamingo_server.github._retry_after_seconds", "kind": "function", "signature": "(value: str \| None) -> int \| None", "change": "New"}]` |
| Answers | Made by `run.py` from the start's questions, a file `personanswers.parse` accepts: the Shape question `Agree`, every other question `no_answer`, so a question the readings disagree on gets no test (as build 4's driver did). No person answers, and the connector's answers endpoint is not used. |
| Model | Claude on Foundry (`claude-opus-5-5`, the vault's defaults) through `--foundry-file`, paid run only |
| Vault | Built by `vault-repo/build.sh` from this worktree's `HEAD`, with keys made for the run; `vault.toml`'s `cap_usd_per_task` must be 3.00 |

## The cap

$3.00 for the whole task, hard: `run.py` refuses to start unless `vault.toml`'s `cap_usd_per_task` is exactly 3.00, the vault's scripts give each job only what is left of it (`cap_left`), and `run.py` adds up the spend of every open result after each job and stops before the next one if the total has reached $3.00.
Expected from recorded costs: build 5's read $0.64 and seal $0.39 on this repo, and build 4's proofs $0.136 for three rules; about $1.10 to $1.20.

## A setup that is refused

`run.py` stops before anything runs when any of these holds: the worktree has an uncommitted or untracked file; `HEAD` lacks PR #539's commit `8ef2175`; the run folder exists; docker, uv or Lean is missing; the base or head commit is missing; the base already has `_retry_after_seconds`; the head does not have it with the agreed signature (`shape.check_change`); the cap is not 3.00; for the paid run, the Foundry file is missing or can be read by anyone but its owner.

## Pass conditions, written before the run

| Step | The question is answered yes when |
|---|---|
| Dry check, $0 | Setup accepted; `start.sh` with stored replies on the real base ends `ReadyForAnswers` with `shape_state` `Offered` and a Shape question naming `_retry_after_seconds`; and `prove.prove_rule` on the head's helper, with a hand-written Lean translation, statement and proof as the model's replies, the `split` image as transport, ends `Proved` with strength `SaysSomething`. |
| Paid run | `seal` ends `Sealed` with `rules_state` `Chosen` and at least one rule whose `function` is `blamingo_server.github._retry_after_seconds` and `chosen_from` `AgreedShape`; `judge` ends `Passed` with that rule's `function_state` `Tried` and `level` `Proved`. |

A `Proved` short of that (`PropertyTested` or `BehaviourTested`) answers no for this one run; one run cannot say how often a model finds the proof.

## What this cannot observe

- How often a proof is found: one run.
- A person's answers: the stand-in agrees to the shape and answers no other question.
- The live vault and the GitHub check: this runs on a Linux VM with a local vault and no pull request check.
- The rules a model would choose for a ticket that states the cap about the helper: PR #461 keeps the cap outside it.

## Run

```
python3 experiments/lean-check-461-2026-12-08/run.py dry /var/tmp/lean-check-461/dry
python3 experiments/lean-check-461-2026-12-08/run.py paid /var/tmp/lean-check-461/paid --foundry-file FILE
```

The run folders hold keys and the sealed suite, so they stay out of the repo; `run.py` writes `summary.json` there, which holds neither, and the numbers and verdict go into this folder's `README.md` within the hour the run ends.

## Judge again (#544)

The first paid run ended `PropertyTested` with no record of which Lean step refused (`README.md`).
PR #548 (#544) records each step's state and tries in the open result and the model's texts and Lean's output in the vault's private record of the proofs, gives the translation three tries, and names the Lean version in the prompts.
The question: on the same seal and head, with that auditor, which step refuses, and is R2 now `Proved`?

`run.py judge-again` copies the first run's vault and target into a new folder, builds the vault's main from `HEAD` (which must hold `efaad01`), and runs only `prepare.sh`, both `build_image.sh` steps and `judge.sh`; the first run's folder is only read.
It refuses everything the first run refuses, a first-run folder with no `Sealed` result, and a task whose Sealed record has used all of `max_attempts` (5; the first run used 1).
Its hard cap is $1.00: the copy's `cap_usd_per_task` is set to the task's spend so far plus $1.00, so `judge.sh` gives the proofs `--cap-usd 1.00`.
With `--stand-in` it costs $0: the translation's first reply uses `String.trim`, which Lean 4.36.0 refuses, and the second is the dry check's.

| Run | Answered |
|---|---|
| Stand-in, $0 | The judge ends `Passed`; R2's `steps.translation` is `Translated` with `tries.translation` 2, and its level `Proved`; the private record holds Lean's refusal of the first try. |
| Paid | The open result's `steps` and `tries`, and the private record, name the step that refused, or R2 reaches `Proved`. Either answers the question; only `Proved` is a yes to the question at the top. |

```
python3 experiments/lean-check-461-2026-12-08/run.py judge-again /var/tmp/lean-check-461/judge-again-stand-in --first-run /var/tmp/lean-check-461/paid --stand-in
python3 experiments/lean-check-461-2026-12-08/run.py judge-again /var/tmp/lean-check-461/judge-again --first-run /var/tmp/lean-check-461/paid --foundry-file FILE
```
