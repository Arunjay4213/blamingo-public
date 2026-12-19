# The rest, batch 1 of the second replay, 2026-12-08

Command: `experiments/auditor-replay-2/run.sh ~/.config/blamingo/foundry.env rest 8`, from 09:02 to about 09:32 UTC, in the worktree pinned for the replay (branch `458-replay2-rest`, setup unchanged since pilot 3 at `086528b`).
Records: `out/` (start `out/starts/rest-20261208T090219Z-6BVG`); pilot 3's three cases were read back, not run again.
Arunjay chose option B on 2026-12-08: 22 of the 27, in the seeded order, in batches, stopping early by the rule in `plan.md`.

## Cost

The 8 new cases cost $8.20 in total ($8.2040 by the records), a mean of $1.03 and at most $1.43 (moto 10093).
The replay has spent $22.33 of its $50.00 cap: $14.13 in the three pilots and $8.20 here.

## Cases

| Case | Ending | Cost | Merged change, sealed tests | Stored attempts: team's grade / sealed verdict |
|---|---|---|---|---|
| getmoto__moto-10070 | SuiteWritten | $0.97 | Failed | Failed/Failed |
| zarr-developers__zarr-python-4483 | SuiteWritten | $1.24 | Passed | Passed/Passed x5 |
| zarr-developers__zarr-python-4385 | SuiteWritten | $1.23 | Passed | Failed/Failed x2, Failed/Passed x4 |
| conan-io__conan-20305 | `NotAuditable` | $0.18 | no sealed suite | Failed x2, no sealed suite |
| zarr-developers__zarr-python-4466 | `NothingToTest` | $0.85 | no sealed suite | Failed x2, Passed x5, no sealed suite |
| getmoto__moto-10093 | SuiteWritten | $1.43 | Passed | Passed/Passed |
| conan-io__conan-20412 | SuiteWritten | $1.28 | Passed | Failed/Passed x3 |
| conan-io__conan-20369 | SuiteWritten | $1.03 | Failed | Passed/Passed x2 |

## The two measures so far (11 cases, the pilot's three among them)

| Stored attempts with a sealed suite | Agree |
|---|---|
| Passed the team's tests | 9 of 9 passed the sealed tests |
| Failed the team's tests | 12 of 19 failed the sealed tests |

## The stop rule

The cost holds: a mean of $1.03 against $1.47.
Whether a setup fault or a bug of ours is in the batch waits for an independent reading of `conan-20305` (`NotAuditable`), `zarr-python-4466` (`NothingToTest`), `conan-20369` (its merged change fails its sealed tests while two attempts pass both) and `conan-20412` (three attempts that failed the team's tests pass the sealed tests).
Batch 2 starts only after that reading.
