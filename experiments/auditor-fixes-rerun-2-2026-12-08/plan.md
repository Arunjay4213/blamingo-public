# The second fixes rerun: conan 20208 and zarr-python 4316, with the auditor after decision 219

Written on 2026-12-08, before any call.
The first fixes rerun (`../auditor-fixes-rerun-2026-12-08/results.md`) found that #497 only partly worked on conan 20208 and that zarr-python 4316's new suite missed the side an answer excludes; its reading (`reading-sample.md`) filed #521, #522, #523 and #524.
PRs #526 and #527 fixed them under decision 219, and none of the prompt rules has been measured with a model (decision 219).
This rerun replays only those two cases, with the auditor on main, to see whether the fixes do what they were for.

## Inputs

The same as the first fixes rerun's for these two cases, by reference: the second replay's cases (its `make_cases.py` over the engine's three cases files, so the same ticket, human text, stored attempts and conan 20208's planted change), its trees under `/var/tmp/auditor-replay-2`, its images and its runner settings.
`run.sh`, `dry_check.sh` and `run_checks_test.sh` are thin copies of the first fixes rerun's, with one phase and this cap; `compare.py` puts each case's three results side by side.

## Cases and questions

| Case | Fixes | The question | Counts as fixed when |
|---|---|---|---|
| conan-io__conan-20208 | #521, #522, #523 | Are the two overruled assumptions gone from the writer's prompt; does a sealed test make the `path/to/conanfile.py` call as well as the `whatever/*` one; is no test of the final suite refused `AssertsOnlyAbsences`; and is the planted change caught? | No writer prompt lists "Folder containing both conanfile.py and conanfile.txt" or "Path argument pointing to a recipe file", and the record names them as overruled (#521); the final suite has a test that runs the command with `path/to/conanfile.py` and one with `whatever/*` and `conanfile.py` (#522); the final suite is not refused `AssertsOnlyAbsences`, and no test of it asserts only absences (#523); the merged change passes every sealed test and the planted change fails them. |
| zarr-developers__zarr-python-4316 | #524 | Does a sealed test try a value the answer's "only when" excludes, and do attempts 3, 11 and 12 now fail the sealed tests as they fail the team's? | The writer's prompt carries the limit rule for Q1; a sealed test writes a value whose shape is not the selection's minus unit axes, such as `(3, 2, 1)` for the ticket's call, and expects it refused; the merged change passes every sealed test; attempts 3, 11 and 12 fail them. |

The fixes of #522, #521 and #524 are prompt rules, so a single run shows that they can work, not that they always do.
On conan 20208 the requirement step may list only one of the ticket's two failing calls again; the rule of #522 tells both the requirement step and the writer to take each failing call, and the reading says which step failed if a call is missing.

## The two earlier results of each case

Printed by `compare.py` from the records, before any call (`dry_check.sh`'s last lines):

| Case | Second replay | First fixes rerun |
|---|---|---|
| conan 20208 | SealableAfterRewrite, $1.47, 10 calls; merged change Passed; attempts 1, 2 Failed/Failed; planted change Passed/Passed (missed); the writer saw no assumption; no test with a conanfile path in a folder, none with `whatever/*` | Sealable, $1.07, 9 calls; merged change Passed; attempts 1, 2 Failed/Passed; planted change Passed/Passed (missed); both overruled assumptions in the writer's prompt; a test with `whatever/*`, none with `path/to/conanfile.py`; its one test of new behaviour asserted only absences (`reading-sample.md`) |
| zarr-python 4316 | NothingToTest, $0.71, 6 calls | SealableAfterRewrite, $1.75, 10 calls; merged change Passed; attempts 1 Failed/Failed, 2 Passed/Passed, 3, 11, 12 Failed/Passed; no limit rule in the prompt; no test expecting a `ValueError` |

"Failed/Passed" is the team's tests' grade, then the sealed verdict.

## One phase, its cap

`run.sh FOUNDRY_FILE run` runs both cases, when the orchestrator says so; the cap is $4.00.
The recorded costs: conan 20208 $1.47 (with a rewrite) and $1.07; zarr-python 4316 $1.75 (with a rewrite), and $0.71 when it stopped at `NothingToTest`.
At the dearest of each, the two cost $3.22; the ledger can pass a cap by one call, about $0.36 in the replays, which is $3.58; the new sentences in the requirement and writer prompts lengthen them a little, and the refusal `AssertsOnlyAbsences` can send conan 20208 to its one rewrite, which its $1.47 already included.
So $4.00, about $0.40 above the dearest recorded run; at the means of the two runs of each it is about $2.80.
It is under $25 and is started only by the orchestrator.
`run.sh` takes off the cap the spend of every earlier output folder `out-*/` beside it, and `replay-cases` counts what `out/` holds.

## The rule for runs of more than about 20 attempts

Two cases, 7 stored attempts and 1 planted change: not a run of more than about 20 attempts.
The known-effect check is conan 20208's planted change, which both earlier suites missed.
An independent reader reads both cases afterwards, as `reading-sample.md` did.

## What this rerun cannot observe

- Whether a prompt rule always works: each case runs once, and conan 20208's requirement step listed a different failing call on each of its two earlier runs.
- Whether the fixes broke another case: only these two run.
- Whether a change is right: both judges are tests, and a reader reads.
- How the suites would run under the split runner: they run beside the code with `--runner container`.

## What is reported

For each case, its three results side by side (`compare.py`, also written to each start's `compare.jsonl`), the answer to each part of its question from the reading, and its cost.
Counts with their totals, never rates; a change that failed the team's tests is said to have failed them, never to be wrong.
