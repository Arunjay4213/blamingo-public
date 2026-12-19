# Results of the fixes rerun, 2026-12-08

The 9 cases of the second replay that the auditor's fixes of 2026-12-08 target (PRs #513, #515, #517, decisions 217 and 218), run again on the same tickets, answers, stored attempts and planted change, per `plan.md`.
Sample of 3 (start `out/starts/sample-20261208T122807Z-cIMw`) for $4.00, then the other 6 for $9.25: $13.25 of the $15.00 cap.
Each row's "before" is the second replay (`../auditor-replay-2/`), and each case's own question is in `plan.md`; "team / sealed" is the stored attempt's grade by the team's tests and its sealed verdict.

| Case | Fix | Before | After | Cost | Did the fix do what it was for |
|---|---|---|---|---|---|
| zarr-python 4288 | #507 | merged change Failed; attempts the team passed failed the sealed tests | merged change Passed; attempts 1, 2 Failed/Failed and 5, 6 Passed/Passed | $1.18 | Yes |
| conan 20208 | #497 | no test of the ticket's own call; planted change missed | a test of one of the ticket's two failing calls, not `path/to/conanfile.py`; planted change missed; attempts 1, 2 Failed/Passed | $1.07 | Partly (`reading-sample.md`) |
| zarr-python 4316 | #508 | `NothingToTest` | a suite after one rewrite; merged change Passed; attempts 1 Failed/Failed, 2 Passed/Passed, 3, 11, 12 Failed/Passed | $1.75 | Yes at its step; the suite misses the side an answer excludes (`reading-sample.md`) |
| zarr-python 4480 | #509 | `StepFailed` at the requirements | past the requirements; `Refused` (`GuardDoesNotPass`, then `ExactLongText` and `PrivateName`) | $1.86 | Yes at its step |
| conan 20305 | #505 | `NotAuditable` | past `prepare`; `Refused` (`TestsAnExampleLiteral`, then `GuardDoesNotPass`) | $1.85 | Yes at its step |
| conan 20188 | #510 | `Refused` for `WARN` against "Warn" | sealed; merged change Passed; attempts 1, 4, 7 Failed/Failed | $1.01 | Yes |
| zarr-python 4402 | #511 | merged change Failed, tested at the wrong layer | merged change Passed; no test names `FsspecStore` or an HTTP listing; attempts 1, 2, 5, 6, 8, 10 Failed/Passed | $1.76 | Partly |
| zarr-python 4385 | #506 | sealed on a helper's name only | `AlreadyHoldsOnTheBase` after `OnlyGuards` and `FailsOnlyAtNewNames` | $1.74 | Yes |
| moto 10070 | #483 | the writer saw nothing of `moto/ecs/models.py` | a prompt shows `run_task`'s source; merged change still Failed, which is the repo's (`../auditor-replay-2/reading-pilot-2.md`) | $1.03 | Yes |

Seven fixes did what they were for at the step they target, and two did partly (#497, #511).
Fixing a step lets three cases reach a later one that refuses them (4480, 20305) or a suite too weak to separate the attempts (4316); those are new faults, not the old ones.

## New faults found here

From `reading-sample.md` (conan 20208, zarr-python 4316): #521 (an assumption a settled answer overrules still reaches the writer since #507), #522 (only one of a ticket's failing calls is tested), #523 (a test that asserts only an absence), #524 (an answer's limit tested on one side only).
zarr-python 4402's six Failed/Passed attempts and the two new refusals (4480, 20305) are not read yet.

## What this cannot show

One run per case: a fix that worked once may not work every time, and one that did not may on another run.
The cases are those the fixes were made from, so this shows the fixes reach their own cases, not that they help elsewhere; no untouched case was run as a control.
