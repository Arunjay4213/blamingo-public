# Where build 5's judge spent its hour, and the judge after the fix, 2026-12-08

Issue #467, PR #474.
Build 5's judge (vault run `47950343816`, task `t20261207-9`, head `5146df9`) printed nothing for 60 minutes and was cancelled by the job's time limit.
This reproduces that judge on a Linux VM at $0 and times each phase, before and after the fix.

## Plan

1. Run the vault's own `prepare.sh`, `build_image.sh plan`, `build_image.sh build` and `judge.sh` on a Linux VM, as `vault-repo/tests/test_this_repo.py` runs them, with a local vault, and time each phase of the auditor.
2. Find where the time goes, fix the cause, and run the same judge again.
3. No model call: the suite holds no rule to prove, so the judge makes none.

## Inputs

No input is drawn at random, so there is no seed.

| Input | Value |
|---|---|
| Repo | `Arunjay4213/blamingo`, from a local bare clone holding only the two commits below, given to `prepare.sh` as the target's `url` |
| Base | `30dbf67a34b71d8306ae502b63c5459134bac639`, the live task's (its `request.json`) |
| Head | `5146df9738a048738d9c7afd572d1bb012d0b16b`, PR #461 |
| Runner and image | `--runner split`, the image `build_image.sh` builds from the three lock files at base, as live |
| Suite | The suite #451's reproduction sealed in its run 2 (`experiments/build5-guard-2026-12-07`), resealed by `scripts/reseal.py` with keys made for that run: no agreed shape and no rule to prove, as the live seal had them, and the test file calling `github._retry_after_seconds`, the private name PR #461 gives the helper. 15 tests, all about `server/src/blamingo_server/github.py`. The live suite is sealed and cannot be read. |
| Model | None. `FOUNDRY_ENV` is a stand-in that is never read. |
| Vault settings | `vault.toml` as built by `vault-repo/build.sh` from the commit under test |

The sealed test text and the keys stay in the scratch folder and are not here.

## Results

| Run | Auditor | Sealed run on the change | Edits | `judge.sh` in all | Verdict |
|---|---|---|---|---|---|
| Before | `2b98e20` (main) | 103 s, Passed | 284 found; each run one at a time took 100.7 to 102.1 s (6 measured, then the run was stopped); 200 would take about 5.6 hours | about 5.7 hours, projected | Passed |
| Budget only | `dd84600` (test files left out, budget 2400 s, 4 workers, no NotReached) | 102 s, Passed | 150 found; 87 ran (14 caught, 73 missed), 63 not run, `TimeBudgetReached` at 2297 s; all 73 missed edits are in files the sealed run never opens | 2404.5 s | Passed |
| Final | `d1b99d0` (as above, with NotReached) | 103 s, Passed | 150 found, 134 `NotReached`, 16 run 4 at a time: 14 caught, 2 missed (`github.py` lines 238 and 245, negated conditions), `Ran`, 485 s | 593.2 s | Passed |

Where the 284 edits were:

| File | Edits | After the fix |
|---|---|---|
| `connector/tests/test_tools.py` | 70 | left out, a test file |
| `vault-repo/tests/test_e2e_parts.py` | 40 | left out, a test file |
| `server/tests/test_task_states.py` | 18 | left out, a test file |
| `server/tests/test_relay.py` | 6 | left out, a test file |
| `vault-repo/tests/scenario_on_fake.py` | 40 | `NotReached` |
| `connector/src/blamingo_connector/server.py` | 32 | `NotReached` |
| `vault-repo/e2e/client.py` | 31 | `NotReached` |
| `connector/src/blamingo_connector/relay.py` | 17 | `NotReached` |
| `connector/tests/fake_blamingo.py` | 13 | `NotReached` |
| `server/src/blamingo_server/relay.py` | 1 | `NotReached` |
| `server/src/blamingo_server/github.py` | 16 | run |

The cause: each edit runs the 15 sealed tests again, each in a fresh container, and these tests wait real seconds for retries, so one edit costs what the sealed run costs.
Most edits were in files the sealed tests never open, and they ran in path order, so the 16 that matter came after 62 in `connector/`.
The judge printed nothing until its result, so the log showed none of this.

The two runs after the fix were made before the review of #474 changed three things: an edit stopped by its own time limit is now `TimedOut` rather than caught, edits run at most one per processor (the vault's GitHub runner has 2), and every runner copy leaves out `__pycache__` folders and `*.pyc` files (#476).
None of these changes which edits are reached or how long one takes on a Linux VM, which has 8 processors; on a 2-processor runner the 16 edits would take about twice the 485 s.

## Files

| Path | What it is |
|---|---|
| `before/timings.jsonl`, `before/before.log` | The before run, cut after 6 edits |
| `budget-only/`, `final/` | Each run's phase timings, the auditor's progress lines (`judge.stderr.txt`) and its open result |
| `scripts/judge_repro.py` | The driver: `python3 judge_repro.py SOURCE_CLONE RUN_DIR`; it builds the vault's main from `SOURCE_CLONE` at `HEAD` with `vault-repo/build.sh`, copies the resealed vault, and runs the four scripts |
| `scripts/reseal.py` | `uv run --project auditor python reseal.py DATA_DIR STATE_JSON`: reseals #451's suite as described above |
| `scripts/observe_sitecustomize.py` | Put on `PYTHONPATH` of `judge.sh` (the driver does it) to time each phase into `timings.jsonl`; it changes nothing the auditor does and writes no test text |
| `scripts/pyc_pr474.py` | The reviewer's check of #476: which files the watch sees and which code runs when a change commits a `.pyc` |

The scripts name the scratch folders they ran from (`~/blamingo-467-scratch`, `~/blamingo-451-scratch/run2`); those hold the keys and the sealed suite and are not committed.

Command lines, from `~/blamingo-467-scratch`:

```
uv run --project ~/blamingo-467/auditor python reseal.py sealed-data ~/blamingo-451-scratch/run2/state.json
python3 judge_repro.py ~/blamingo-467 before          # at 2b98e20
python3 judge_repro.py ~/blamingo-467 after           # at dd84600
python3 judge_repro.py ~/blamingo-467 after-reached   # at d1b99d0
```

The two runs after the fix ran from local commits before a rebase onto `origin/main`; `dd84600` and `d1b99d0` are the same commits rebased, with the same `auditor/` and `vault-repo/`.

## What this cannot show

- One change and one suite; the cost of an edit depends on the suite, and this one waits real seconds.
- The judge ran on a Linux VM (8 processors, arm64), not on GitHub's runner.
- The live suite could not be read, so the reseal stands in for it; its tests are about the same file.
- The cancelled live run's `RunStarted` did reach `vault-data` (commit `70888bb`), which this does not reproduce; it is read from the live log and the vault's history.
