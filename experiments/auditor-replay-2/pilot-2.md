# Pilot 2 of the second replay, 2026-12-08: cost fits, the known-effect check fails

Command: `experiments/auditor-replay-2/run.sh ~/.config/blamingo/foundry.env pilot`, from 04:49 to about 05:00 UTC, main `c6c5e8a`, after #482 limited the repo outline and #485 made a pilot start from an empty `out/` after a setup change.
Records: `out/` (start `out/starts/pilot-20261208T044916Z-tKKK`); pilot 1's records were moved to `out-moved-20261208T044916Z-jQwp/` (`pilot-1.md`).
A run at 04:47 UTC before #485 read pilot 1's records back and stopped at the cap before any call, with no spend.

## Cost

All three cases ended `SuiteWritten`, for $3.66 in 28 calls.

| Case | Calls | Cost | Outline |
|---|---|---|---|
| conan-io__conan-20208 | 9 | $1.03 | `Whole` |
| conan-io__conan-20472 | 9 | $1.31 | `Whole` |
| getmoto__moto-10070 | 10 | $1.32 | `ModulePaths` |

The replay has spent $10.55 of its $50.00 cap, $6.89 of it in pilot 1.

## The conditions

| Condition | Result |
|---|---|
| 1. A named state, no traceback | Held. |
| 2. No setup fault | No `ChecksCouldNotBeMade` and no `CouldNotRun`; whether moto's failures on the merged change are the setup's is for condition 3. |
| 3. An independent reading | Open. |
| 4. Cost fits the cap | Held: the dearest case, $1.32, times 27 is about $35.60, against $39.45 left. |
| 5. Known effect on at least 2 of 3 | Fails: 1 of 3. |

| Task | Merged change, sealed tests | Planted change, sealed tests | Planted change, team's tests |
|---|---|---|---|
| conan-io__conan-20208 | Passed | Passed (missed) | Passed |
| conan-io__conan-20472 | Passed | Failed (caught) | Failed |
| getmoto__moto-10070 | Failed (4 of 5 tests) | Failed | Passed |

On moto 10070 the 4 sealed tests that fail on the merged change all run RunTask with a capacity provider backed by an Auto Scaling group, and all fail with the issue's own error, `No instances found in cluster` (`out/getmoto__moto-10070/outputs/gold.txt`).
The planted change of moto breaks the FARGATE_SPOT path, which no sealed test calls.

## Stored attempts

All 5 stored attempts failed the team's tests, and all 5 failed the sealed tests; the run's attempts table also counts the two planted changes, which belong only to the known-effect check above.

## Next

The rest does not run: condition 5 fails.
An independent reader reads the three cases end to end (condition 3), and says for moto 10070 whether the sealed tests ask for what the issue's text asks and the merged change does not do, which is a fault of the ticket against the merged change, or whether the setup broke them.
