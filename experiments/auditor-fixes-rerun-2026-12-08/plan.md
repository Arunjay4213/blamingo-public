# The fixes rerun: the second replay's cases that the fixes target, with the auditor on main

Written on 2026-12-08, before any call.
The second replay (`experiments/auditor-replay-2/results.md`) found nine faults of the auditor's own steps.
PRs #513, #515 and #517 fixed them, under decisions 217 and 218, and none of the fixes has been measured with a model (decision 218).
This rerun replays only the cases each fix was made for, with the auditor on main, to see whether each fix does what it was for.

## Cases, questions and what counts as fixed

Every case the second replay's readings tied to a fixed fault is here, so nothing is drawn and there is no seed.
Each case reuses the second replay's case as it was: the same ticket and human text (the same engine cases files, by hash), the same stored attempts, the same planted change for conan 20208, the same trees, images and runner settings.

| # | Case | Fix | The question | Counts as fixed when | Second replay |
|---|---|---|---|---|---|
| 1 | zarr-developers__zarr-python-4288 | #507 (PR #515): the writer sees the readings' agreed assumptions | Does the suite stop asserting the opposite of the agreed assumption (explicit `fill_value=None` keeps the source's 42), and do the merged change and the attempts the team's tests passed now pass? | No sealed test asserts that explicit `fill_value=None` keeps 42, the merged change passes every sealed test, and attempts 5 and 6 pass them. | Sealable, $1.13; merged change Failed (one Stated guard); attempts 1, 2 Failed/Passed, 5, 6 Passed/Failed |
| 2 | conan-io__conan-20208 | #497 (PR #515, decision 218): the writer is told to make the ticket's own failing call | Does a sealed test make the ticket's own `path/to/conanfile.py` call, and is the planted change caught? | A sealed test runs `conan lock upgrade-config ... path/to/conanfile.py` (a conanfile path inside a folder), the merged change passes every sealed test, and the planted change fails them. | SealableAfterRewrite, $1.47; merged change Passed; planted change Passed (missed); no test called the command with a conanfile path |
| 3 | zarr-developers__zarr-python-4316 | #508 (PR #517): a bug report with no expected result requires that its failing call stop failing | Does the bug report get a requirement and a suite, not `NothingToTest`? | The requirement step lists a requirement, and the case does not end `NothingToTest`. | NothingToTest, $0.71 |
| 4 | zarr-developers__zarr-python-4480 | #509 (PR #517): a requirement quoted without the end of its sentence is taken whole | Does the case go on past the requirement step? | The case does not end `StepFailed` at the requirement step. | StepFailed, $0.26 |
| 5 | conan-io__conan-20305 | #505 (PR #517): a reproduction link is evidence | Is the reproduction repository taken as evidence? | The case does not end `NotAuditable`. | NotAuditable, $0.18 |
| 6 | conan-io__conan-20188 | #510 (PR #515): one capitalized word matches in any case | Is no test refused for expecting `WARN` against the answer's "Warn"? | No suite attempt is refused `AssertsAnUnsaidLiteral` on `WARN`. | Refused, $1.36: first suite `AssertsAnUnsaidLiteral` on `WARN`, rewrite `GuardDoesNotPass` |
| 7 | zarr-developers__zarr-python-4402 | #511 (PR #515): a quote that is a list item carries the line it belongs to | Does a sealed test reach `FsspecStore.list_dir`, and does the merged change pass? | A sealed test goes through `FsspecStore` (or an HTTP file system) to `list_dir`, and the merged change passes every sealed test. | SealableAfterRewrite, $1.46; merged change Failed (3 Answered tests on `Group.keys()` over a `MemoryStore`); all 6 attempts Failed/Failed |
| 8 | zarr-developers__zarr-python-4385 | #506 (PR #513, decision 217): a name-only failure does not count | Does the case end `AlreadyHoldsOnTheBase`, or seal a suite whose verdicts turn on behaviour and not on the agreed name? | The case ends `AlreadyHoldsOnTheBase`, or it seals a suite where no attempt's verdict turns only on whether it defines `check_dtype_spec_no_object_codec_v2`. | Sealable, $1.23; attempts 1, 2 Failed only at the shape, 5, 6, 8, 9 Failed/Passed on the helper's name |
| 9 | getmoto__moto-10070 | #483 (PR #517): an oversized file the ticket is about passes its public names and named sources | Does the writer see the source of `run_task` in `moto/ecs/models.py`? | A prompt of the case shows `moto/ecs/models.py` with the backend's `def run_task(self, cluster_str, ...)`. | Sealable, $0.97; merged change Failed (the issue's own case, which it does not do, `reading-pilot-2.md`); the writer saw nothing of `moto/ecs/models.py` |

A fix "did what it was for" on a case when the last column's condition holds there; whether the result is right for the ticket is read, as before.
Moto 10070's merged change does not do the issue's own case, so its merged change failing the sealed tests again is not a sign against #483.
Each case runs once, so a case that holds once shows that the fix can work, not that it always does.

`compare.py` prints, for each case, its second-replay result beside its rerun result, with a signal for the questions that a record can point at: the sealed test files' matches of a pattern for cases 1, 2 and 7, and whether a prompt shows `moto/ecs/models.py` with `run_task`'s source for case 9.
A signal is a pointer; a reader who did not write this setup answers each question from the records, as the second replay's readings did.

## Two phases

| Phase | Cases | Command | Cap |
|---|---|---|---|
| Sample | 4288, 20208, 4316 | `run.sh FOUNDRY_FILE sample` | $6.00 |
| Rest | 4480, 20305, 20188, 4402, 4385, 10070 | `run.sh FOUNDRY_FILE rest`, only when the orchestrator says so | $10.00 |
| Whole | the nine | | $15.00 |

The sample's three are the orchestrator's choice: the two fixes with no seal check behind them (#507, #497, whose effect rests on what the writer is told), with the known-effect check's planted change on conan 20208, and one fix of the reading (#508).
An independent reader reads the sample end to end before the rest is asked for: the ticket and answers as the writer saw them, the suite, each tree's outcome, and the question of each case.
The rest runs only if the sample shows no setup fault and no bug of ours; whether each sample case was fixed does not decide it, since the rest's cases test other fixes.

## The caps, from the second replay's recorded costs

| Case | Second replay | Why it may cost more now |
|---|---|---|
| zarr-python 4288 | $1.13 | The writer's prompt now holds the readings' assumptions. |
| conan 20208 | $1.47 | |
| zarr-python 4316 | $0.71, stopped at `NothingToTest` | It should now run every step, like a full case. |
| zarr-python 4480 | $0.26, stopped at `StepFailed` | It should now run every step. |
| conan 20305 | $0.18, stopped at `NotAuditable` | It should now run every step. |
| conan 20188 | $1.36 | |
| zarr-python 4402 | $1.46 | |
| zarr-python 4385 | $1.23 | |
| moto 10070 | $0.97 in batch 1, $1.32 in pilot 2 | The writer now sees the sources of `moto/ecs/models.py`'s named functions. |

A full case of the second replay cost at most $1.59 (conan 20298), and its 25 cases cost $27.38, a mean of $1.10.
The sample's cap: three full cases at $1.59 are $4.77, and the ledger can pass a cap by one call, about $0.36 in the replays; $6.00 leaves about $0.90 for the longer prompts.
The rest's cap: six full cases at $1.59 are $9.54; $10.00.
The whole cap is $15.00, which binds before the sum of the two, $16.00.
`run.sh` gives `replay-cases` the phase's cap on top of what `out/` already holds, never more than what is left of the $15.00, since `replay-cases` counts every call recorded in `out/`.
Estimated at the costs above, with the three early-ended cases at $1.30 each: the sample about $3.90, the rest about $7.62, the whole about $11.52.
Both phases are under $25, so neither needs asking for that reason; each is still started only by the orchestrator.

## The rule for runs of more than about 20 attempts

The rerun judges 36 stored attempts and 1 planted change, but it makes one suite per case, so it is a run of nine cases, and its sample of three is its pilot (`AGENTS.md`, section 3).
1. The known-effect check: conan 20208's planted change, made for the second replay from the ticket and the merged diff, which its suite missed; case 2 asks whether it is caught.
2. The sample is read end to end by a reader who did not write this setup, before the rest.
3. What the rerun cannot observe is listed below.
4. Cost and time are measured per case by the records, against the second replay's.

## What this rerun cannot observe

- Whether a fix always works: each case runs once, and the second replay's readings saw a requirement vary from run to run (conan 20208, decision 218).
- Whether a fix broke a case it does not target: only these nine run; the 16 other cases of the second replay and the first replay's 30 are not run again.
- Whether a change is right: both judges are tests, and the readers read.
- A person's answers: the stand-in reads what people wrote, as before.
- How the suites would run under the split runner: they run beside the code with `--runner container`, as in both replays.
- Anything the second replay could not observe about these cases (`experiments/auditor-replay-2/plan.md`), such as attempts made before any agreed shape existed.

## What is reported

For each case, its second-replay result and its rerun result side by side (`compare.py`), the answer to its question from the reading, and its cost; and `replay-totals --out out` for the rerun's totals.
Counts with their totals, never rates; a change that failed the team's tests is said to have failed them, never to be wrong.
