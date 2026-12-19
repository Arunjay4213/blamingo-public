# Efficiency, 2026-12

Issue #543, decision 220.
Step 1, the $0 baseline, is `baseline.md`; the results so far by category are `results.md`.

| Path | What it is |
|---|---|
| `baseline.md` | Where each second and each dollar goes, per category, with the top 10 |
| `vault_runs.py` | Reads the vault repo's workflow runs, jobs, steps and logs, read-only |
| `stage_latency.py` | Joins a read-only copy of the server's database with the vault runs, per stage |
| `model_calls.py` | Totals the recorded model calls: tokens and dollars by step and case, repeated prompts |
| `time_suites.sh` | Times our five suites one after another with `/usr/bin/time -v` and the slowest tests |
| `test-loop.md` | Our five suites in parallel processes: counts and times before and after, the floor, the tests changed |
| `time_test_loop.sh` | Times each suite's old command and right after it the new one, at a load under 4, into `data/test-loop/` |
| `data/` | What the four scripts wrote; the job logs and the database copy stay in the scratch folder |
| `cache-check/` | The paid check of PR #553's prompt caching: `plan.md` (question and pass conditions, written before any call), `run.py` (paid with `--foundry-file`, hard cap $1.00, refuses an uncommitted repo; `--dry` against a fake endpoint at $0), `dry/` (the $0 run's output), `paid/` (the $0.20 run on Foundry: every checkable condition held) |
| `results.md` | Before and after per category, the method, and where 5x is not reached and why |
| `judge/` | The judge's timings (PR #558, not merged) and the two larger changes that need Arunjay's OK, with their scripts |
| `vault.md` | The vault's steps before and after the auditor, per stage, from the recorded runs, and the cuts of PR #564 with their estimate |

No script of the baseline reads a key, the Foundry file or the live server's database, and none calls a model.
`cache-check/run.py --foundry-file` is the one that calls a model; its key is read only by `foundry.read_settings`.
