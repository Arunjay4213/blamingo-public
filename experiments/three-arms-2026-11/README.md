# The three-arm run (issue #267)

## Purpose

The plan of the run of Sonnet, Sonnet told to write tests, and Opus on sentry-python, then tox: `PLAN.md`.
No attempt has run; this folder holds the plan, its scripts and the free checks made for it.

## Run

On a Linux VM, `export PATH=$HOME/.local/bin:$PATH`; the paid commands are in `PLAN.md`, section 9, and wait for Arunjay's go.

```
python3 -I draw.py ~/blamingo-runs/getsentry__sentry-python/v3 267 23 sentry-left-out.txt > sentry-tasks.txt
bash apply_check.sh getsentry__sentry-python v3 sentry-tasks.txt variants/sentry-write-tests.patch
cd ../../engine && uv run python ../experiments/three-arms-2026-11/bars.py ~/blamingo-runs/getsentry__sentry-python/v3 sonnet-working \
  ../experiments/sentry-python-blind-2026-11/step3/runs/baseline-signals.json ../experiments/three-arms-2026-11/sentry-tasks.txt
uv run blamingo-engine prove --run ~/blamingo-runs/getsentry__sentry-python/v3 --plan --baseline sonnet-working
bash go.sh sentry pilot 3.00 4.00     # paid; PLAN.md section 9
```

## Verify

- `draw.py` writes `sentry-tasks.txt` again byte for byte (seed 267).
- `apply_check.sh` ends `sentry-write-tests.patch: applies at 23 of 23 base commits`, each with 1 line added and 0 removed (`runs/apply-check-sentry.txt`); on tox `v1` `tox-write-tests.patch: applies at 94 of 94 base commits` (`runs/apply-check-tox-v1.txt`).
- `bars.py` prints `runs/bars.txt` again: hidden tests 47/69, 22 of 23 tasks with one result, pilot room 10 and margin 5.
- `judge.py` on the stored tox #216 pilot arms prints `runs/judge-check.txt`: gap +0, p 1.0000, condition 0 `Fails`, B `Flat` with the check held and `CannotTell` without.
- `pilot_check.py` on the stored `sonnet-working` label, given a wrong model and a wrong variant for two of its three arms, prints `P2 (setup): Fails` naming each such cell and exits 1 (`runs/pilot-check-stored.txt`).
- `pilot_check.py` with `sonnet-working=claude-sonnet-5-5=none` for all three arms: on a scratch copy after `own-tests`, `P2 (setup): Holds`, exit 0 (`runs/pilot-check-copy-own-tests.txt`); on the stored run, where no attempt has `own_tests`, `P2 (setup): Fails` with `own tests NotRecorded` for each of the 36 cells, exit 1 (`runs/pilot-check-stored-no-own-tests.txt`).
- `variant_engine_check.py`, from `engine/`, ends `sentry-write-tests: applies through the engine at 23 of 23 bases with exactly the one sentence added; 3 distinct base texts of AGENTS.md` and, on tox `v1`'s 94 working tasks (`runs/tox-v1-working.txt`), `94 of 94` (`runs/variant-engine-check-*.txt`).
- `own_tests_known_answer.py`, from `engine/` in a machine slot, on a scratch copy of sentry-python `v3` and task 7186: `5 of 5 cases give the expected state` (`runs/own-tests-known-answer.txt`).
- `own-tests --label sonnet-working` on the same copy: 69 Graded attempts, `NoOwnTests 62, Passed 7`, the 7 that `signals` counts (`runs/own-tests-sonnet-working.txt`).
- `stage.sh` with `THREE_RUNS=<scratch copy>` and a cap of $0.50 starts nothing and ends `StoppedByBudget` for the pilot's and the main run's commands, each printing the plan's settings (`runs/stage-no-cost.txt`).

## Contracts

| File | What |
|---|---|
| `PLAN.md` | the plan: arms, measures, condition 0, B's bars, the pilot, what cannot be observed, cost, the commands, two draft engine issues |
| `draw.py` | a run's usable working tasks in the seeded order (sha256 of `<seed>:<task id>`), the first N |
| `sentry-tasks.txt`, `sentry-left-out.txt`, `no-left-out.txt` | sentry-python's 23 in order (the pilot is the first 6); 6445 and its reason; an empty leave-out list |
| `variants/*.patch` | B's sentence for sentry-python (one line into its `AGENTS.md`) and for tox (a new `AGENTS.md`); `engine/variants/` holds the same bytes (issue #282) |
| `variant_engine_check.py` | a variant of `engine/variants/` made by the engine at every base of a task list, and the lines it adds to `AGENTS.md` |
| `own_tests_known_answer.py` | the five cases of `PLAN.md`, Appendix A, on one task in its real image |
| `apply_check.sh` | a variant applied as the engine applies it at every base of a task list, with the lines it adds |
| `bars.py` | the baseline per task, the simulated bars, and the pilot's room on the visible measure |
| `judge.py` | condition 0 and B's verdict from `compare --json` files |
| `pilot_check.py` | the pilot's P2 and P4, and the attempts its fresh reader reads |
| `stage.sh`, `go.sh` | one paid `run-set` command; a stage's commands alternating by round. `THREE_RUNS` points `stage.sh` at another runs folder, for the no-cost check on a copy |
| `runs/` | the outputs named above |

## Known issues

- On the stored baseline, own tests that exist and pass and the team's tests disagree once in 7: 6757 `sonnet-working#1` passed its own 4 tests and failed the team's, having rewritten assertions of two existing tests to fit its change. `own-tests` counts a changed test as the attempt's own, as Appendix A asks.
- `run-set` takes one model per command, so C runs in its own commands, alternating by round with A and B (`PLAN.md`, section 5, Appendix B).
- `pilot_check.py` checks that `AGENTS.md` was loaded, which on sentry-python every arm loads; the variant's sha256 on each B attempt is what shows B got the sentence.
