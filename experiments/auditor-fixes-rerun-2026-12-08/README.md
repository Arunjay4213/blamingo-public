# The fixes rerun of 2026-12-08: the second replay's cases that the fixes target

## Purpose

A rerun, with the auditor on main, of the nine cases of the second replay (`experiments/auditor-replay-2`) whose faults PRs #513, #515 and #517 fixed (decisions 217 and 218), to measure whether each fix does what it was for.
The cases, each one's question and what counts as fixed are in `plan.md`, written before any call.
The rerun made 83 model calls for $13.25 (`out/*/calls.jsonl`, `results.md`).

| File | What it is |
|---|---|
| `plan.md` | The nine cases, each one's fix, question, condition and second-replay result; the two phases and their caps; what the rerun cannot observe. |
| `tasks.json` | `sample` (3), `rest` (6) and `questions`, task to its question. |
| `run.sh` | The paid run: `sample`, then `rest`; `run.sh cap` prints the caps and spends nothing. |
| `compare.py` | Prints each case's second-replay result beside its rerun result, with a signal for its question. |
| `run_checks_test.sh` | Checks `run.sh`'s refusals and caps in a temporary git repo with `uv` stood in for: no spend, no key. |
| `dry_check.sh` | Runs the preflight with imports and `replay-cases` on the nine with `--cap-usd 0` and an empty replies file, then `compare.py`: no call, no key read. |
| `dry-check/` | The dry check's preflight lines, report and standard error; its cases file and `out/` are left out of git. |

## Run

On a Linux VM, from the repo root; the second replay's trees must be under `/var/tmp/auditor-replay-2/` and its images in Docker.

```
experiments/auditor-fixes-rerun-2026-12-08/run_checks_test.sh              # no spend
experiments/auditor-fixes-rerun-2026-12-08/dry_check.sh                    # no spend
experiments/auditor-fixes-rerun-2026-12-08/run.sh cap                      # prints the caps
experiments/auditor-fixes-rerun-2026-12-08/run.sh <foundry file> sample    # 4288, 20208, 4316; at most $6.00
experiments/auditor-fixes-rerun-2026-12-08/run.sh <foundry file> rest      # the other six, when the orchestrator says so; at most $10.00
python3 -I experiments/auditor-fixes-rerun-2026-12-08/compare.py           # each case beside its second-replay result
```

| | Value |
|---|---|
| Whole cap | $15.00, less the spend of every earlier output folder `out-*/` beside `run.sh` |
| Phase caps | the sample $6.00, the rest $10.00, each on top of what `out/` already holds, which `replay-cases` counts |
| The second replay's parts, by reference | its `make_cases.py` (the cases with their attempts and planted changes), `preflight.py`, `settings.json`, `images.json` and trees; never copied |
| The setup, which must be committed before a start | `auditor/`, this folder, `experiments/auditor-replay-2` and `experiments/auditor-replay-30-2026-11/tree_outputs.py`, except `*.md` files and records |
| The auditor's environment | `/var/tmp/auditor-fixes-rerun-env` (`UV_PROJECT_ENVIRONMENT`), apart from the second replay's |

`run.sh` refuses to start without the Foundry file's path, and never reads it.
`run.sh ... rest` refuses until the sample's three records are in `out/`, and reads them back.
A start refuses while a file of the setup is not committed, and when the setup or a cases file changed since a start recorded in `out/`, so both phases run on one auditor; to run again on a changed auditor, move `out/` aside by hand, and its spend still counts.
Each start writes `out/starts/<phase>-<time>-<4 characters>/`: `setup.json`, `cases.json`, `preflight.jsonl`, `report.printed.json`, `stderr.txt`, `tree-outputs.txt` and `compare.jsonl`.

## Verify

1. `run_checks_test.sh` ends `PASS`.
2. `dry_check.sh` prints `preflight.py exit status 0` with `{"tasks": 9, "ready": 9, "with_faults": 0}`, and `replay-cases exit status 0` with `"state":"Replayed"`, `left_out` empty, 9 cases, 36 attempts and `usd` 0, then each case's second-replay result.
3. `run.sh cap` prints `sample_cap_given_to_replay_cases` 6 and `rest_cap_given_to_replay_cases` 10 before any spend.

## Contracts

- Inputs: the second replay's folder and trees, and the engine's cases files it reads (`experiments/auditor-replay-2/README.md`, Contracts).
- `tasks.json`: `sample`, `rest` (task ids) and `questions` (task id to text), read by `run.sh`, `compare.py` and `dry_check.sh`.
- `compare.py` prints one JSON line per case: `task`, `question`, and `replay` and `rerun`, each `{"state": "NotRun"}` or `ending`, `usd`, `calls`, `gold`, `attempts`, `planted`, `refusals` and `signal`.
- `out/` holds what `replay-cases` writes and a folder under `starts/` per start, as in the second replay.

## Known issues

- The trees and images are the second replay's, under `/var/tmp` and in Docker; `run.sh` does not check that they are unchanged.
- The dry check calls no model, so it cannot show the fixed prompts (the assumptions to the writer, the oversized file's sources); only a paid run shows them.
- `compare.py`'s signals are patterns over the sealed files and the prompts; a reader answers each question.
- `run_checks_test.sh` leaves its scratch folder under `/var/tmp` (`auditor-fixes-rerun-run-test.*`); it can be removed by hand.
