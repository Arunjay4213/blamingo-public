# Our own test loop in parallel

Issue #543, decision 220, item 8 of `baseline.md`.
Each suite's test files now run in parallel processes, every test exactly once, with the same tests and the same outcomes.
No test or probe was dropped and no frozen test or probe was changed.

## Method

- Machine: a Linux VM, m7g.2xlarge, 8 arm64 processors, other projects' jobs beside ours.
- `time_test_loop.sh` ran, for each suite, the folder's old command (one process, one test at a time) and right after it the new one, holding `/var/tmp/golden-check.lock` so no `golden/check` ran meanwhile, and starting each command only once the 1-minute load was under 4.
- The first run (`data/test-loop/run-1/`) checked the load once per suite, and its probes started one at a time at load 5.2; the probes were timed again with the script as committed (`data/test-loop/run-2/`), and those times are the ones in the table.
- Each `.log` is the command's whole output; `times.txt` has each command's start, load and wall time.
- The timed code is commit `47a0c9c` (the probes of `run-2/` its merge with `main`, `343cfdd`, which changed no suite); the `BuildProbe` fix came after and adds a clone of about 0.1 s to one vault-repo test.

| Suite | Old command | New command |
|---|---|---|
| auditor tests | `uv run python -m unittest discover -s tests -t .` | `uv run python ../tools/run_tests.py tests` |
| auditor probes | `uv run python -m unittest discover -s probes -t .` | `uv run python ../tools/run_tests.py probes` |
| server | `uv run pytest -q` | `uv run pytest -q -n auto --dist worksteal` |
| vault-repo | `python3 -m unittest discover -s tests -t .` | `python3 ../tools/run_tests.py tests` |
| connector | `uv run python -m unittest discover -s tests -t .` | `uv run python ../tools/run_tests.py tests` |

## Result

On 2026-12-08 and 2026-12-09 (UTC), every command passed with no test skipped; the counts are those each command printed.

| Suite | Tests before | Tests after | Before | After | Faster | 1-minute load at the two starts |
|---|---|---|---|---|---|---|
| auditor tests | 490 | 490 | 1000.3 s | 141.3 s | 7.1x | 2.66, 0.83 |
| auditor probes | 203 | 203 | 330.0 s | 49.3 s | 6.7x | 3.48, 1.03 |
| server | 219 | 219 | 669.7 s | 108.8 s | 6.2x | 3.69, 0.45 |
| vault-repo | 58 | 58 | 185.5 s | 72.9 s | 2.5x | 2.22, 1.50 |
| connector | 51 | 51 | 10.8 s | 3.3 s | 3.2x | 1.44, 1.37 |
| all five, one after another | 1021 | 1021 | 2196.3 s, 36.6 min | 375.6 s, 6.3 min | 5.8x | |

The times are wall times of the whole command, `uv run` included.
`baseline.md` had 462 auditor tests in 807.8 s on 2026-12-08 at a load of 3.7 to 9.8; the suite has 28 more tests since, and these runs are at a lower load.
`tools/test-suites` runs all five the new way, one after another.

## Why not more

A suite in parallel lasts at least as long as its longest single test, and these are real work, not waiting:

| Suite | Longest test | Its time in the parallel run | What it spends the time on |
|---|---|---|---|
| auditor tests | `test_proofs_of_new_functions` ... `test_a_passed_change_that_adds_the_helper_has_both_rules_proved_on_its_version` | 118 to 141 s | Lean 4.36.0 proving two rules |
| server | `test_real_engine.py::test_a_gap_fix_is_planned_at_3_rounds_piloted_proved_on_the_gate_and_opened_as_a_pull_request_that_says_so` | about 100 s | the engine's own commands: `prove` 47 s, `run-set` 23 s, `gap` 11 s, measured with a timing wrapper around `uv` |
| vault-repo | `test_this_repo.py` | 73 s | clones this repo, builds its image, runs start, seal and two judges |
| auditor probes | `test_probe_jobs` ... `test_a_task_id_that_could_leave_the_vault_folder_is_refused_by_each_job_before_anything_is_written` | about 40 s | each job on each hostile task id |

The tests that wait real seconds wait for the limit they check: a subject's start-up limit (`START_FLOOR_S`, 10 s, and a run limit of 20 s), a request limit, the listener's 10 s request deadline, a test's own time limit.
A shorter wait would need a shorter limit in the code or in the test, which changes what the test checks, so they were left as they are and only overlap with other tests now.

## Tests changed, and why

| Test | Change | Why |
|---|---|---|
| `server/tests/test_server.py`, the harness | Each server's port is drawn below the kernel's ephemeral range and claimed with a lock file (`claimed_port`), instead of bind(0) and release. | A released port could be taken by another test's server or fake GitHub, which bind port 0, before this server bound it; the test could then have talked to another test's server. |
| `vault-repo/tests/test_image_steps.py`, the test of a lock folder with no `uv.lock` | Its target is `test__partial` instead of `test__lib`. | Under `test__lib` its image had the same tag as the one `test_target_image.py` (frozen) builds and then removes with `docker image rm`, so run at once one could remove the image the other was using. What it checks is unchanged. |
| `vault-repo/tests/test_probe_independent.py`, `BuildProbe` | The stray key goes into a sparse clone of this HEAD, with this checkout's `build.sh` copied in, instead of into this checkout's `template/scripts/`. | `test_build.py` reads every file under `template/` and compares it with the build; the second of the first three parallel runs failed it, because it read the probe's stray file while the probe ran. The probe's assertions are unchanged. |
| `server/tests/slowest_first.py` (new), loaded by `addopts` | Orders the tests by the time each took in the last run. | Without it the 100 s test started late and the run took 150 to 190 s instead of about 110. |

## Three runs in a row

`tools/test-suites` (all five, the new way, one after another) ran three times back to back on 2026-12-09 from 00:25 UTC, at a 1-minute load of 6.2, 3.4 and 4.1 at each start (`data/test-loop/three-runs/`).
Each run printed the same counts, 490, 203, 219, 58 and 51, and each suite passed in each run.

| Run | auditor | probes | server | vault-repo | connector | In all |
|---|---|---|---|---|---|---|
| 1 | 141.9 s | 49.3 s | 114.4 s | 73.9 s | 3.4 s | 382.9 s |
| 2 | 142.4 s | 48.8 s | 113.8 s | 75.1 s | 3.3 s | 383.4 s |
| 3 | 142.2 s | 49.4 s | 115.4 s | 73.7 s | 3.3 s | 384.0 s |

An earlier set of three runs, before the `BuildProbe` fix above, failed `test_build.py` in its second run (`before-the-probe-fix-run-2.log`); that is how the shared `template/` was found.

## The golden set

`golden/check` on this branch (commit `cfc006a`), on a Linux VM from 00:44 UTC on 2026-12-09: `golden: ran ['replay', 'lean461', 'samples', 'constants'] in 1290 s, 0 failed` and `golden: 74 of 74 outputs the same as the frozen ones; 0 differences`.
This branch changes no product code, only tests, their configuration and `tools/`.
