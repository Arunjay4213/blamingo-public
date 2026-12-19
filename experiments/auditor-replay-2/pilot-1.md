# Pilot 1 of the second replay, 2026-12-08: stopped at its cap, condition 4 fails

Command: `experiments/auditor-replay-2/run.sh ~/.config/blamingo/foundry.env pilot`, from 03:55 to 04:06 UTC, main `f35bc27`.
Records: `out/` (start `out/starts/pilot-20261208T035525Z-A8km`).
The pass conditions are those of `plan.md`, copied into #458 before the run.

## What happened

The run stopped at its $6.00 cap with `StoppedAtTheCap`, after 27 calls costing $6.890356.
The cap is checked between calls, so the last call took it $0.89 past the cap.
The two conan cases ended `SuiteWritten`; moto 10070 stopped after its first writing call and holds no suite.

| Case | Calls | Cost | Largest call |
|---|---|---|---|
| conan-io__conan-20208 | 9 | $1.62 | writing, 67,935 input tokens, $0.53 |
| conan-io__conan-20472 | 8 | $1.21 | writing, 71,848 input tokens, $0.49 |
| getmoto__moto-10070 | 10 | $4.06 | writing, 442,805 input tokens, $1.88; prepare, 417,237 input tokens, $1.67 |

## Cause of the cost

`ticketread.outline` lists every public function, class and method of every module of the repo, with no limit on its length, and both `prepare` and the writer get it word for word.
On moto, a large repo, that outline is most of the 417,237 and 442,805 input tokens.
The same calls are made by the product's start and seal jobs, so a task on a repo of moto's size would reach the vault's cap of $3.00 per task (#480).

## The conditions

| Condition | Result |
|---|---|
| 1. A named state, no traceback | Held: `SuiteWritten`, `SuiteWritten`, `StoppedAtTheCap`. |
| 2. No setup fault | Held for the two conan cases: no `ChecksCouldNotBeMade`, no `CouldNotRun`. |
| 3. An independent reading | Not done; it waits for the pilot to be run again. |
| 4. Cost fits the cap | Fails: the dearest case, $4.06 and unfinished, times 27 is about $110, against $43.11 left of $50.00. |
| 5. Known effect on at least 2 of 3 | Open: 1 of 2. |

The known-effect check on the two conan cases:

| Task | Merged change, sealed tests | Planted change, sealed tests | Planted change, team's tests |
|---|---|---|---|
| conan-io__conan-20208 | Passed | Passed (missed) | Passed |
| conan-io__conan-20472 | Passed | Failed (caught) | Failed |

All 4 stored attempts of the two conan cases failed the team's tests, and all 4 failed the sealed tests; the run's attempts table also counts the planted changes.
The deliberate edits: 18 noticed and 8 unnoticed of 26.

## Next

The rest (27 tasks) does not run on this setup.
The outline gets a length limit with the cost measured at $0 on moto's tree (#480); the pilot then runs again, with its estimate posted first.
