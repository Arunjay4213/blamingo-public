# The second fixes rerun of 2026-12-08: conan 20208 and zarr-python 4316

## Purpose

A rerun, with the auditor on main after PRs #526 and #527 (decision 219), of the two cases whose faults the first fixes rerun found (#521, #522, #523, #524), on the same inputs as that rerun, to measure whether the fixes do what they were for.
The questions and what counts as fixed are in `plan.md`, written before any call.
The rerun made 19 model calls for $2.94 (`out/*/calls.jsonl`, `results.md`).

| File | What it is |
|---|---|
| `plan.md` | The two cases, each one's questions and conditions, its two earlier results, the cap and what the rerun cannot observe. |
| `tasks.json` | `tasks` (2) and `questions`, task to its question. |
| `run.sh` | The paid run, one phase: `run.sh FOUNDRY_FILE run`; `run.sh cap` prints the cap and spends nothing. A thin copy of `../auditor-fixes-rerun-2026-12-08/run.sh`. |
| `compare.py` | Prints each case's results in the second replay, the first fixes rerun and this rerun side by side, with signals for its question. |
| `run_checks_test.sh` | Checks `run.sh`'s refusals and cap in a temporary git repo with `uv` stood in for: no spend, no key. |
| `dry_check.sh` | Runs the preflight with imports and `replay-cases` on the two with `--cap-usd 0` and an empty replies file, then `compare.py`: no call, no key read. |
| `dry-check/` | The dry check's preflight lines, report and standard error; its cases file and `out/` are left out of git. |

## Run

On a Linux VM, from the repo root; the second replay's trees must be under `/var/tmp/auditor-replay-2/` and its images in Docker.

```
experiments/auditor-fixes-rerun-2-2026-12-08/run_checks_test.sh           # no spend
experiments/auditor-fixes-rerun-2-2026-12-08/dry_check.sh                 # no spend
experiments/auditor-fixes-rerun-2-2026-12-08/run.sh cap                   # prints the cap
experiments/auditor-fixes-rerun-2-2026-12-08/run.sh <foundry file> run    # the two cases; at most $4.00
python3 -I experiments/auditor-fixes-rerun-2-2026-12-08/compare.py        # each case beside its two earlier results
```

`run.sh` works as the first fixes rerun's does (`../auditor-fixes-rerun-2026-12-08/README.md`, Run), with one phase, a cap of $4.00 less the spend of every earlier output folder `out-*/` beside it, and its own environment `/var/tmp/auditor-fixes-rerun-2-env`.
It refuses an uncommitted setup, a setup or cases file changed since a start recorded in `out/`, and a start with nothing left of the cap.

## Verify

1. `run_checks_test.sh` ends `PASS`.
2. `dry_check.sh` prints `preflight.py exit status 0` with `{"tasks": 2, "ready": 2, "with_faults": 0}`, and `replay-cases exit status 0` with `"state":"Replayed"`, `left_out` empty, 2 cases, 8 attempts and `usd` 0, then each case's two earlier results.
3. `run.sh cap` prints `cap_given_to_replay_cases` 4 before any spend.

## Contracts

- Inputs: the second replay's folder and trees, and the engine's cases files it reads (`experiments/auditor-replay-2/README.md`, Contracts); `compare.py` also reads `../auditor-fixes-rerun-2026-12-08/out`.
- `tasks.json`: `tasks` (task ids) and `questions` (task id to text).
- `compare.py` prints one JSON line per case: `task`, `question`, and `second_replay`, `first_fixes_rerun` and `this_rerun`, each `{"state": "NotRun"}` or `ending`, `usd`, `calls`, `gold`, `attempts`, `planted`, `suite_attempts` and `signals`.

## Known issues

- The dry check calls no model, so it cannot show the new prompt rules or the seal's `AssertsOnlyAbsences` at work; only the paid run shows them.
- `compare.py`'s signals are patterns over the prompts and the sealed files: a test that builds `path/to/conanfile.py` with `os.path.join`, or expects a refusal other than with `pytest.raises(ValueError)`, is missed by them; a reader answers each question.
- The trees and images are the second replay's, under `/var/tmp` and in Docker; `run.sh` does not check that they are unchanged.
- `run_checks_test.sh` leaves its scratch folder under `/var/tmp` (`auditor-fixes-rerun-2-run-test.*`); it can be removed by hand.
