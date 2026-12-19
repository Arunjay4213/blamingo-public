# The judge's time, 2026-12-08 and 2026-12-09

Measured on build 5's judge reproduction (`../../judge-time-2026-12-08/`), `judge.sh` on a Linux VM, main then a branch back to back.
The scripts here (`summarize.py`, `earlystop.py`, `subject_bench.py`) made the numbers; the run folders stayed in the agent's scratch folder on a Linux VM.
Each pair started only at a 1-minute load under 4, with the golden lock held so no `golden/check` overlapped; the load is that of `/proc/loadavg` at the start and end of each run, and other agents' tests ran on a Linux VM meanwhile.

| Change | Load (start, end of each run) | Before | After | Outputs |
|---|---|---|---|---|
| Start the next test's container while the current test runs (PR #558) | 0.4 to 1.6 | 595.1 s (sealed run 103.9, edits 486.4) | 570.7 s (sealed run 98.7, edits 467.2) | identical apart from `issued_at` and `signature`; all 150 edit states the same |
| The same | about 7 | 610.9 s | 595.4 s | identical |
| An edit's run stops at its first failing test (issue #601) | before 1.46 then 2.30, after 2.30 then 5.69 | 637.0 s (sealed run 105.6, edits 526.5; the 16 edit runs 1901.0 s summed) | 347.3 s (sealed run 105.1, edits 236.9; the 16 edit runs 768.7 s summed): 1.83x | identical apart from `issued_at` and `signature`: verdict `Passed`, 14 noticed, 2 unnoticed (the same two), 134 not reached, `Ran` |

PR #558 was not merged: a 3 to 4% gain did not justify a background thread in the split runner, the boundary that keeps a change's code in containers.
Issue #601 was Arunjay's option A (2026-12-09): the estimate below gave 1.9x, the run gave 1.83x.
The 14 noticed edits each took 11 to 40 s instead of 133 to 142 s; the 2 unnoticed edits run every test, about 115 to 127 s, and now take most of the edits' time.

## Why the gain of PR #558 is small

The time is the suite's own real waits: one test waits 60.2 s on purpose, and the first five tests take 0.2 s each, shorter than a container takes to start.

## Stopping at the first failing test (issue #601)

| What | Rule |
|---|---|
| Estimate, before the change | 16 edit runs from 1748 s to about 667 s; the judge from about 595 s to about 320 s (1.9x), by `earlystop.py` on the low-load run |
| What changes | Each deliberate edit's run gets pytest's `-x` (the judge's pytest under the split runner); the sealed run on the change runs every test, so every verdict is the same |
| The one difference in an output | An edit's state is `Noticed` once a test fails; before, a later test could still push it past its time limit (`TimedOut`) or the judge's budget (`NotRun`), and now it reads `Noticed`. Edits that then fit within the budget run too. In `certify` and `replay-cases`, which have neither limit, it is exact. |
| On the golden set | `74 of 74 outputs the same as the frozen ones; 0 differences` (a Linux VM, 2026-12-09, at `a2e0337`): no golden case has an edit that a test catches and a later test then holds past a limit, so `expected/` is unchanged |

## Running one run's tests in parallel, not allowed by decision 220 as it stands

| Change | Estimate on the low-load run | Why it is not output-identical |
|---|---|---|
| Run one run's tests in parallel | the sealed run cannot go below its 60.2 s test (at most 1.6x on that phase) | The judge side is one pytest process; module state, wide fixtures, the random module or files in the judge's folder can carry from one test to the next, and nothing checks that the tests are independent; a shorter sealed run also shortens every edit's time limit. |

With it, the floor on this suite is about 60 s for the sealed run plus 60 s for the unnoticed edits plus container starts: about 4.5x at best from 595 s.
