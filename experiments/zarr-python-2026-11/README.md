# zarr-python before and after, November 2026

**Result: this run cannot tell whether either instruction file changes the pass rate on zarr-python.**
Neither file shows a gain the run can tell apart from chance, and it was too small to show a small one.

- Held-out set, 26 tasks, 3 attempts each, model `haiku`, compared on the 65 attempts that have a counted grade in all three arms, on 22 tasks: no file 35 of 65 passed (54%), generic file 38 of 65 (58%), diagnosed file 35 of 65 (54%).
- These counts leave out the grades of 4204, 4206, 4218 #1, 4316, 4340 and 4342, which were made before the `recheck` of 2026-11-17 moved shared test helpers under `src/zarr/testing/` from the gold patch into their test patch, and the two tasks that recheck rejected (4331, 4377); the older count included them (review B3).
- The generic file passed 3 attempts more than no file, in 3 tasks, and fewer in none; the diagnosed file passed the same number.
  The gap of 3 is larger than the spread between rounds of any one arm (at most 1), so that spread does not explain it, but the permutation test over every attempt gives p = 0.30 and the sign test p = 0.25, so the run does not show a difference.
- The run could not have shown a small gain either.
  A file that made 2 held-out tasks go from never passing to always passing would have been accepted in 17% of runs like this one (`prove --plan --baseline heldout-none` on the stored run: 2,000 simulated runs, each task's pass share drawn from what its `heldout-none` attempts leave possible, decision 177).
  From the same baseline, 6 rounds would reach 38%.
- The engine's verdict on each file (`prove --no-run` on a copy of the run) is `Inconclusive(TooFewMatchedCells)`, not `Rejected`: with 4 tasks `Pending`, 65 of 78 cells are matched, and a verdict needs 90%.
- No held-out task went from failing every attempt to passing every attempt between no file and either file, in either direction.
- The diagnosis behind the diagnosed file did not hold up when it was checked for this write-up: both tasks behind its one cause were misread, so 0 of 33 counted failed baseline attempts came from missing repo knowledge.
  The file's first section therefore tests a hint with no evidence behind it, and only its test-running section rests on what the baseline showed.
- Two side effects were measured, and neither is a pass-rate effect.
  The diagnosed file changed how the agent ran tests: 0 of its 78 held-out attempts were killed at the time limit (no file: 3 of 80, generic: 2 of 78), and test time per attempt fell from 79 s to 30 s.
  Both files raised the cost per attempt, from $0.0225 to $0.0287 (diagnosed) and $0.0289 (generic), with a higher cost in 21 of the 22 compared tasks for each.
- 378 of 390 attempts ended `Graded` and 12 ended `Errored`, so the arms are not equal in size; section 2 gives every number both ways.
  Measured spend $9.8497, upper bound $13.8497, of the $20.00 cap.

## 1. What was run

- Repository: zarr-developers/zarr-python, root package, pull requests merged 2026-07-16 to 2026-11-16.
- Engine run `v1` on a Linux VM: 278 merged pull requests scanned, 62 Validated, split into 36 working and 26 held-out tasks.
- Agent: Claude Code, model `haiku`, limits 30 turns, $1.00 and 900 s per attempt, `--jobs 3` or `4`.
- Engine: one checkout at commit `0d2f008` (main at `121bd86` plus the instruction-file handoff) for every attempt of every label.
- Every task gets the closed issue's title and body (or the pull request's when there is no issue) and one fixed line naming the test command.
  The only shell command is `blamingo-test`, which runs pytest in a container with no network and a 600 s limit per call.
- Arms on the held-out set, 3 attempts per task each:
  - `heldout-none`: no instruction file.
  - `heldout-generic`: a 32-line `AGENTS.md` written from zarr's README and folder tree only.
  - `heldout-diagnosed`: an 18-line `AGENTS.md` with a section on checks and error messages and a section on running tests (section 5).
- Labels on the working set, 2 attempts per task each: `baseline` (no file) and `working-diagnosed`.
- The engine hands a workspace's `AGENTS.md` to the agent with `--append-system-prompt-file`, since `--safe-mode` turns off Claude Code's own discovery.
  A one-attempt check with a marker file (`infra-canary`) confirmed the file reaches the agent, and every attempt with a variant records `instruction_files: ["AGENTS.md"]`.
- The arms ran one after another, not interleaved: `heldout-none` 10:35 to 11:52 UTC, `heldout-diagnosed` 11:52 to 12:53, 6 left-out tasks of `heldout-none` 12:53 to 13:21, `heldout-generic` 13:21 to 14:56.
  A drift over the night would therefore hit the arms differently, and this run cannot rule it out.

Integrity checks, all from `outcomes.py`:

| Check | Result |
|---|---|
| Variant patch of every `heldout-diagnosed` and `working-diagnosed` attempt | sha256 `b16e67b5...5ee28`, equal to the committed `engine/variants/zarr-diagnosed.patch` and to the copy on a Linux VM |
| Variant patch of every `heldout-generic` attempt | sha256 `c926b5b0...35e10`, equal to the committed `engine/variants/zarr-generic.patch` and to the copy on a Linux VM |
| Model and limits | `haiku`, 30 turns, $1.00, 900 s in all 390 attempts |
| Fairness rule | `fairness.py` run again gives a file equal to `fairness.json`, which is from 08:49 UTC, before the first held-out attempt (10:35 UTC) |
| Diagnosed file frozen before held-out attempts | patch file time 10:24 UTC, first held-out attempt 10:35 UTC |
| Sum of `run-set.log` against the attempt records | $9.8496 against $9.8497, 4 attempts of unknown cost in both |

Files in this folder:

| File | What it is |
|---|---|
| `outcomes.py` | The checks above, the pass counts and the test-call and spend tables, from the task files: `uv run python -I ../experiments/zarr-python-2026-11/outcomes.py <run dir> ../experiments/zarr-python-2026-11/fairness.json` in `engine/`. Reads only, and only the attempts of this write-up's five labels. A cell is the engine's counted attempt (`states.counted_graded`), so it leaves out the grades made before the task was validated again (review B3), and its pass counts equal `compare`'s on the stored run. It reads the tasks of today's split, which no longer holds 4331 and 4377 (rejected by the same `recheck`), so its every-attempt rows leave out those two tasks' 9 attempts and count 380, where the tables below count them. |
| `view.py` | Shows one task and its attempts (diff, test calls, final message, hidden test output), used to read failures and flips. |
| `fairness.py`, `fairness.json` | The mechanical fair-task rule and its output. |
| `diagnosis.md` | One class and one line of evidence per failed baseline attempt. |
| `notes.md` | The running notes of the session that ran the attempts, with corrections. |
| `usage.md` | Spend per command and per label. |
| `driver.sh`, `rs.sh`, `chunks.py`, `queue1.sh`, `queue2.sh` | The scripts that started the run-set commands, kept as the record of how the attempts were run. |

## 2. Every number

### Attempts that did not end Graded

| Task | Label | Attempt | End | Rerun |
|---|---|---|---|---|
| 4340 | `heldout-none` | #1 | `Errored(AgentTimeout)` | yes, graded Fail |
| 4340 | `heldout-none` | #2 | `Errored(AgentTimeout)` | yes, graded Fail |
| 4410 | `heldout-none` | #3 | `Errored(AgentTimeout)` | no |
| 4340 | `heldout-generic` | #1 | `Errored(AgentTimeout)` | no |
| 4340 | `heldout-generic` | #2 | `Errored(AgentTimeout)` | no |
| 4218 | `baseline` | #2 | `Errored(AgentTimeout)` | no |
| 4377 | `baseline` | #1 | `Errored(AgentTimeout)` | once, stopped by hand: `Errored(Interrupted)` |
| 4377 | `baseline` | #2 | `Errored(AgentTimeout)` | no |
| 4581 | `baseline` | #2 | `Errored(AgentTimeout)` | no |
| 4218 | `working-diagnosed` | #1 | `Errored(GradeOutOfMemory)` | no |
| 4218 | `working-diagnosed` | #2 | `Errored(GradeOutOfMemory)` | no |

That is 12 `Errored` attempts with the interrupted rerun.
`heldout-diagnosed` has none.

- Every `AgentTimeout` came from slow test runs, not slow thinking: a test call that ran into its 600 s limit (all 5 held-out timeouts: 4 after naming `tests/test_regression/`, whose tests try to download old zarr releases with no network, and 1 after running the whole `tests` folder) or repeated Hypothesis runs (4377, per the notes).
- `GradeOutOfMemory` on 4218 means the hidden tests went over the grading container's 2 GB.
  The task asks for array creation that does not grow with the chunk count, so an agent fix that still grows can use that memory.
  This was not verified, so the two attempts stay `Errored` and are not counted as failures.
- The arms are not balanced.
  `heldout-diagnosed` and `heldout-generic` have 66 counted grades, `heldout-none` 65 (4410 has 2).
  `heldout-none` also got a rerun of 4340 that `heldout-generic` did not get, through a bug in the chunk script.
- 4204, 4316, 4340 and 4342 have no counted grade in any arm: every grade they have was made before the `recheck` of 2026-11-17 10:00 moved a shared test helper (`src/zarr/testing/store.py` for 4204, `strategies.py` for the other three; for the working tasks, `store.py` for 4206 and `stateful.py` and `strategies.py` for 4218) from the gold patch into their test patch, so the hidden tests they were graded on are not the tasks' tests now (review B3).
  They are `Pending` until a `run-set` of their labels runs them again.
- **The valid comparison is the matched one**: the 65 of 78 (task, attempt number) cells that have a counted grade in all three arms.
  It leaves out the 12 cells of those four tasks and 4410 #3 in every arm.
  The "all graded" rows are given for completeness; they differ from the matched rows only by 4410 #3.
- For the working set the matched cells are 67 of 72: 4206 (both), 4218 (both) and 4581 #2 are left out; 4206 and 4218 have no counted grade, for the same reason.

### Held-out set

26 tasks, 3 attempts per task and arm.
"Fair" is the mechanical rule in `fairness.py`, fixed before any held-out attempt ran: 22 held-out tasks are fair, 4 are not (4187, 4257, 4270, 4340).
With a counted grade: 19 fair tasks and 3 unfair ones (4340 has none).

Matched, 65 attempts per arm on 22 tasks:

| Arm | Attempts passed | Tasks passed at least once | Tasks passed every attempt | Tasks whose attempts disagree | Fair tasks: attempts passed | Fair tasks: passed at least once | Unfair tasks: attempts passed |
|---|---|---|---|---|---|---|---|
| `heldout-none` | 35 of 65 (54%) | 13 of 22 | 11 | 2 | 35 of 56 (62%) | 13 of 19 | 0 of 9 |
| `heldout-generic` | 38 of 65 (58%) | 14 of 22 | 12 | 2 | 38 of 56 (68%) | 14 of 19 | 0 of 9 |
| `heldout-diagnosed` | 35 of 65 (54%) | 13 of 22 | 11 | 2 | 35 of 56 (62%) | 13 of 19 | 0 of 9 |

Against `heldout-none`, per task on the matched cells (`compare`): `heldout-generic` +3 attempts, more passes in 3 tasks and fewer in 0, permutation test p = 0.30, sign test p = 0.25; `heldout-diagnosed` +0, more in 1 task and fewer in 1, p = 1.00.

All graded attempts (unequal arms, not a valid comparison):

| Arm | Attempts passed | Tasks passed at least once | Fair tasks: attempts passed | Unfair tasks: attempts passed |
|---|---|---|---|---|
| `heldout-none` | 35 of 65 (54%) | 13 of 22 | 35 of 56 (62%) | 0 of 9 |
| `heldout-generic` | 39 of 66 (59%) | 14 of 22 | 39 of 57 (68%) | 0 of 9 |
| `heldout-diagnosed` | 36 of 66 (55%) | 13 of 22 | 36 of 57 (63%) | 0 of 9 |

Attempts passed per round (round k is attempt k of every task; 22, 22 and 21 matched attempts):

| Arm | Round 1 | Round 2 | Round 3 |
|---|---|---|---|
| `heldout-none` | 12 | 12 | 11 |
| `heldout-generic` | 13 | 13 | 12 |
| `heldout-diagnosed` | 12 | 11 | 12 |

Effort per attempt, matched (turns are the count Claude Code reports, which can pass the limit of 30, so read it as a relative measure):

| Arm | Mean cost | Mean turns | Mean test calls | Mean agent seconds | Ended at the turn limit | Cost higher than no file |
|---|---|---|---|---|---|---|
| `heldout-none` | $0.0225 | 19.7 | 2.15 | 119 | 7 of 65 | - |
| `heldout-generic` | $0.0289 | 24.3 | 2.55 | 136 | 8 of 65 | in 21 of 22 tasks |
| `heldout-diagnosed` | $0.0287 | 22.2 | 2.20 | 104 | 6 of 65 | in 21 of 22 tasks |

- Neither file lowered the cost at a flat pass rate.
  Both raised it, by 28% (generic) and 28% (diagnosed), and the rise shows in nearly every task, so it is not attempt-to-attempt variation.
  The attempts took more turns with a file than without.
- Passing attempts alone: $0.0270 with no file, $0.0330 generic, $0.0328 diagnosed.

How the agent ran tests, every attempt of the label (reruns and `Errored` included):

| Label | Attempts | Test calls | Test seconds per attempt | `-p no:warnings` | Named `tests/test_regression` | Path not found | Call killed at 600 s | Same arguments again | `AgentTimeout` |
|---|---|---|---|---|---|---|---|---|---|
| `heldout-none` | 80 | 181 | 79.4 | 2 | 2 | 6 | 3 | 27 | 3 |
| `heldout-generic` | 78 | 212 | 61.6 | 7 | 2 | 10 | 3 | 27 | 2 |
| `heldout-diagnosed` | 78 | 174 | 29.5 | 0 | 0 | 1 | 0 | 18 | 0 |
| `baseline` | 77 | 176 | 84.5 | 6 | 1 | 2 | 2 | 22 | 4 |
| `working-diagnosed` | 76 | 150 | 29.2 | 0 | 0 | 0 | 0 | 14 | 0 |

- Each habit the diagnosed file names went to 0 or near 0 with it, on both sets: `-p no:warnings`, `tests/test_regression/`, guessed paths.
  So the file reaches the agent and the agent follows it.
- Test seconds depend on machine load, and the conan experiment shared a Linux VM for part of the night, so the seconds are weaker evidence than the counts.
- The timeouts are few (3, 2 and 0), so "the file prevents timeouts" is supported by the mechanism seen in the test calls, not by the counts alone.

### Working set

36 tasks, 2 attempts per task and label; 30 tasks are fair, 6 are not (4218, 4277, 4353, 4382, 4385, 4405).
34 tasks have a counted grade (4206 and 4218 have none).
`working-diagnosed` is not evidence, because the file was written after these tasks were read.

| Label | Attempts passed, matched | Tasks passed at least once, matched | Tasks passed both | Tasks whose attempts disagree | Fair tasks: attempts passed | Unfair tasks: attempts passed | All graded attempts | Mean cost, matched |
|---|---|---|---|---|---|---|---|---|
| `baseline` | 34 of 67 (51%) | 18 of 34 | 17 | 1 | 34 of 57 (60%) | 0 of 10 | 34 of 67 (51%) | $0.0149 |
| `working-diagnosed` | 36 of 67 (54%) | 20 of 34 | 17 | 3 | 36 of 57 (63%) | 0 of 10 | 37 of 68 (54%) | $0.0163 |

- Per round, matched: `baseline` 18 of 34 and 16 of 33; `working-diagnosed` 17 of 34 and 19 of 33.
- Unfair tasks passed 0 attempts in every label of both sets: 0 of 20 counted working attempts and 0 of 27 counted held-out attempts.
- The working and held-out sets are close here (51% and 54% with no file), unlike conan, but a working number must still never be set beside a held-out number as a before and after.

## 3. Noise check

- Between rounds of one arm, the pass count moves by up to 1 attempt (22, 22 and 21 per round).
- Between arms, the matched totals differ by at most 3 of 65 attempts (`heldout-generic` 38 against 35).
- 18 of the 22 held-out tasks with a counted grade gave the same result in every counted attempt of every arm: 10 always passed, 8 always failed.
  All difference between arms sits in 4 tasks (4146, 4201, 4410, 4435), and each of the 4 also disagrees with itself inside at least one arm.
- On the working set, 30 of the 34 tasks with a counted grade gave the same result in every counted attempt of both labels (16 always passed, 14 always failed), and 4 changed (3 up, 1 down).
- Conclusion: the generic file's gap of 3 attempts, in 3 tasks, gives a permutation p of 0.30, so it cannot be told apart from attempt-to-attempt variation, and that is all this run says: with a power of 17% for 2 tasks that go from never to always passing, it does not show that the files have no effect.
  With 22 graded tasks, of which 4 vary, this set could only show an effect that moves several tasks from always failing to always passing, and none moved between no file and either file.

## 4. Failure classes on the working set

The baseline failed 33 of its 67 counted attempts, in 17 tasks.
Every failed attempt was read during the run, and the table in [`diagnosis.md`](diagnosis.md) has one line of evidence per attempt; its 3 lines for 4206 and 4218 #1 are of grades that no longer count (section 2).
For the write-up, 16 of the 33 counted lines (tasks 4219, 4227, 4277, 4412, 4475, 4480, 4589, 4612) were checked against the attempt data: the diff, the test calls, the final message, the hidden test output, and for 4219, 4475 and 4480 the base commit.
12 lines held and 4 were wrong (4475 and 4480, both attempts each).

| Class | Failed attempts | Tasks |
|---|---|---|
| HiddenName | 16 | 8 |
| AgentError | 13 | 7 |
| VagueTask | 4 | 2 |
| RanOut | 0 | 0 |
| RepoKnowledge | 0 | 0 |
| Infrastructure | 0 | 0 |

- No cause has 2 tasks behind it, so no cause counts.
- What was wrong: the run-time diagnosis put 4475 and 4480 in `RepoKnowledge` under one cause, "reuse the validation and the message the repository already has".
  For 4475 it said the expected message already exists in the base code.
  It does not: the gold patch adds it.
  For 4480 the helper the gold fix calls does exist, but the failing tests check a behaviour (rejecting a chunk size of 0) that the issue never asks for.
- The other 17 counted lines were not checked again, so the counts for `AgentError` and the remaining `HiddenName` tasks rest on the first reading.
- 8 of 17 failing tasks need an exact name or message the task text does not require.
  `fairness.py` flags 5 of those 8 (4277, 4353, 4382, 4385, 4405) and misses 3 (4219, 4412, 4475), so the mechanical rule misses cases a reader finds.

## 5. The two instruction files

### Diagnosed (`engine/variants/zarr-diagnosed.patch`)

```
# AGENTS.md

## Checks and error messages

- Before you write a new check on an input, look for one that already exists and call it. The `parse_*` functions in `src/zarr/core/common.py`, and the `parse_*` functions next to the class you are changing, already validate shapes, names and configuration, and raise the error and message the rest of the code uses.
- Before you write a new error message, search `src/zarr/` for the condition you are reporting. When the code already raises an error for the same condition in another place, such as another method of the same class, raise the same exception type with the same message, so every path reports the condition the same way.
- Tests check error messages with `pytest.raises(..., match=...)`, so a new wording for an existing condition makes them fail.

## Running tests

- Run tests only with the test command named in the task, followed by pytest arguments, for example `tests/test_array.py` or `tests/test_codecs/test_sharding.py -k shard`.
- Tests are laid out by source area: `tests/test_codecs/` for `src/zarr/codecs/`, `tests/test_store/` for `src/zarr/storage/`, `tests/test_dtype/` for `src/zarr/core/dtype/`, `tests/test_metadata/` for metadata, and single files such as `tests/test_array.py`, `tests/test_group.py` and `tests/test_api.py`. List the folder before you name a file.
- Do not pass `-p no:warnings`. `pyproject.toml` sets `strict = true` and `filterwarnings = ["error", ...]`; without the warnings plugin every test module fails to collect with "'filterwarnings' not found in `markers`".
- Warnings are errors in this test suite: a test that raises an unexpected warning fails.
- Every run prints the 10 slowest tests and then a "short test summary info" block that lists each failed or errored test, followed by the pass and fail counts. Read that block to know the result.
- `tests/test_array.py` takes about a minute; run a single file or `-k` selection first, then the files that cover your change before you stop.
- Do not run `tests/test_regression/`. Its tests start `uv run` scripts that download old zarr releases, and with no network a run stalls until the 600-second limit of the test command.
- The Hypothesis property tests (`tests/test_properties.py`, `tests/test_array_stateful.py`) take minutes. Do not add `--run-slow-hypothesis`, which turns on the slowest stateful tests, and run these files at most once.
```

Justification per line:

| Lines | Built from | Holds after the check |
|---|---|---|
| Checks and error messages, all 3 | The cause `ReuseValidation`, tasks 4475 and 4480 | No. Both tasks were misread (section 4). These lines are general advice with no failure behind them. |
| Run tests only with the named command | The brief allows a plain statement of how to run tests | Yes |
| Test layout, list the folder first | Guessed paths that do not exist (4218 #1, 4382 #1) | Yes: path-not-found calls 6 with no file, 1 with this file |
| No `-p no:warnings`; warnings are errors | 4 baseline attempts whose call failed to collect (4382 #1, 4450 #1, 4206 #2, 4402 #1) | Yes: 6 baseline calls and 2 held-out calls with no file, 0 with this file |
| Read the summary block | Not recorded in the notes; the baseline has 22 test calls repeated with the same arguments | Partly: repeated calls on the held-out set 27 with no file, 18 with this file |
| `tests/test_array.py` takes about a minute | Test-call times in the baseline | Yes |
| Do not run `tests/test_regression/` | 4581 #2, killed at the time limit | Yes: named in 2 held-out calls with no file and 2 with the generic file, each then killed at 600 s; 0 with this file |
| Hypothesis tests take minutes | 4377 #1 and #2, killed at the time limit | Partly: named in 8 held-out calls with no file and 0 with this file, but in 9 working calls with this file (baseline 13) |

### Generic control (`engine/variants/zarr-generic.patch`)

Written from zarr's `README.md` and the folder tree at main `d8b8543` only.
The notes give 08:40 UTC as the time of writing; the file and its commit are from 09:17 UTC, after one pilot failure had been read, so "before any failure was read" cannot be verified.
Nothing in its text comes from a failure.

```
# AGENTS.md

## Project

zarr-python is the Python implementation of the Zarr storage format: compressed, chunked, N-dimensional arrays that can be stored in memory, on disk, in a zip file or in object storage, and organised into groups.
This repository holds the main `zarr` package (`src/zarr/`) and three sub-packages under `packages/` (`zarr-metadata`, `zarr-indexing`, `zarr-http-server`), each with its own project file.

## Layout

- `src/zarr/api/`: the public functions, in `asynchronous.py` and `synchronous.py`.
- `src/zarr/core/`: arrays (`array.py`), groups (`group.py`), indexing, chunk grids, the codec pipeline, configuration and metadata.
- `src/zarr/codecs/`: the built-in codecs (bytes, blosc, gzip, zstd, sharding, transpose and others) and the numcodecs wrappers.
- `src/zarr/storage/`: store implementations (local, memory, zip, fsspec, obstore and wrappers).
- `src/zarr/abc/`: abstract base classes for stores, codecs, buffers and metadata.
- `src/zarr/core/dtype/`: the data type system.
- `src/zarr/testing/`: shared test helpers and Hypothesis strategies.
- `src/zarr/errors.py`: the package's exception and warning classes.
- `tests/`: the test suite, laid out to follow the source (`tests/test_array.py`, `tests/test_codecs/`, `tests/test_store/` and so on).
- `docs/`: the user guide and API docs; `changes/`: release note fragments.

## Coding style

- Python 3.12 or newer, with type annotations on public functions.
- Follow the style of the surrounding code; keep changes small and focused on the task.
- Keep public behaviour backwards compatible unless the task asks for a change.
- Add or update tests in `tests/` for every behaviour you change.
- Write docstrings for new public functions and classes.

## Running tests

- Run tests only with the test command named in the task, followed by pytest arguments, for example `tests/test_array.py` or `tests/test_codecs/ -k blosc`.
- Run the test files that cover the code you changed before you stop. The full suite is slow; `tests/test_array.py` alone can take over a minute.
```

Unlike in the conan run, the two files do not share their "Running tests" lines, so the arms differ in more than one section.

## 6. What flipped

Held-out tasks whose outcomes differ between or inside arms (attempt 1, 2, 3; P = Pass, F = Fail, - = no graded attempt).
All four are fair tasks.

| Task | `heldout-none` | `heldout-generic` | `heldout-diagnosed` |
|---|---|---|---|
| 4146 | FFF | PFF | FFF |
| 4201 | PFP | PPP | PPP |
| 4410 | PP- | PPP | PFP |
| 4435 | FPF | FPP | FFP |

- Between no file and either file, no task went from failing all 3 attempts to passing all 3, in either direction.
  Against no file, the generic file passed one attempt more in 3 tasks (4146, 4201, 4435) and fewer in none; the diagnosed file one more in 4201 and one fewer in 4410, on the two attempts both arms have.
- 4204, 4316 and 4342, whose grades no longer count (section 2), are not in the table.
- The two tasks the diagnosed file's first section was built from, 4475 and 4480, are working tasks.
  Under `working-diagnosed` they failed both attempts again, on the same hidden tests as in the baseline (section 4 explains why the file could not help).

Working set, `baseline` to `working-diagnosed` (not evidence):

| Task | `baseline` | `working-diagnosed` |
|---|---|---|
| 4227 | FF | FP |
| 4288 | FF | FP |
| 4408 | PF | PP |
| 4324 | PP | FP |
| 4475 | FF | FF |
| 4480 | FF | FF |

- 4227 and 4288 each gained one pass of two.
  In both, the other `working-diagnosed` attempt made the same mistake as the baseline, so this looks like variation, not the file.

## 7. Decisions made alone

Decisions of the session that ran the attempts are in [`notes.md`](notes.md).
The main ones:
- No exclusions: every task stays in both sets, and the fair-task rule only splits the report.
- The fair-task rule and the diagnosed file were frozen before any held-out attempt ran.
- The same limits and the same engine commit for every label.
- Arms ran in sequence, with the generic arm last, so that the two arms that answer the question would finish if the night ran out.

Decisions of the write-up:
- Compared the arms on matched cells, because the arms have 65, 66 and 66 counted grades and one arm got a rerun the others did not.
- Reran nothing, so the 12 `Errored` attempts stay as they are.
  New agent runs were not allowed for the write-up.
- Reclassified 4475 as `HiddenName` and 4480 as `VagueTask` after checking the base commit and the issue text.
  4475 is a border case: the phrase the test matches is in the task title, so the mechanical rule calls the task fair, but the task body asks for different words.
- Kept the diagnosed file's first section in the report as run, and said that its basis was wrong, instead of describing the arm as a diagnosis.
- Left the two `GradeOutOfMemory` attempts as `Errored`, not `Fail`, because the cause was not verified.

Exclusions: none.

Engine bugs fixed: none in the write-up.
The run's one engine change is the instruction-file handoff, which is on `main`.

Problems found, not fixed here:
- An agent that ends its turn while a test run it started is still going is killed at 900 s and ends `Errored(AgentTimeout)`, and its diff is never graded (6 of the 9 `AgentTimeout` attempts have a result line from before the kill).
- The chunk script bug that left 6 tasks out of `heldout-none` for a while and gave that arm a rerun of 4340 (`notes.md`, 05:52).
- The arms were not interleaved by round, as they were in the conan run.

Usage: see [`usage.md`](usage.md).

| Label | Attempts | Graded | Measured spend |
|---|---|---|---|
| `baseline` (pilot and rest) | 77 | 72 | $1.2957 and 3 of unknown cost |
| `heldout-none` | 80 | 77 | $1.9048 |
| `heldout-generic` | 78 | 76 | $2.2724 and 1 of unknown cost |
| `heldout-diagnosed` | 78 | 78 | $2.2630 |
| `working-diagnosed` | 76 | 74 | $2.1071 |
| `infra-canary` | 1 | 1 | $0.0066 |
| Total | 390 | 378 | $9.8497 measured; $13.8497 with each unknown-cost attempt at its $1.00 limit; cap $20.00 |

Not done, and why:
- No second diagnosed file was tried, and no stronger model was run.
  Both are new spend.
- The other 18 diagnosis lines were not checked again.
- The passing attempts of 4227 and 4288 were read only in their final messages.

What this run says about the engine, for the next one:
- **Check a diagnosis mechanically before a fix is built on it.**
  The one cause of this run was wrong on both tasks, and one `git grep` at the base commit would have shown it for 4475.
  A claim "the repository already has X" must be checked against the base commit, and a claim "the agent missed knowledge" must first rule out that the tests check something the task never asks for.
- **Filter tasks harder in Validate.**
  Tasks the mechanical rule calls unfair passed 0 of 47 counted attempts across all labels.
  The rule still misses hidden wording (4219, 4412, 4475) and hidden requirements (4480, 4612).
  A check that each hidden test's assertion can be derived from the task text would remove both kinds.
- **The remaining failures are the model's, not the repository's.**
  13 of 33 counted failed baseline attempts are `AgentError`: a wrong fix, or no fix, on a task that states what is wanted.
  An instruction file did not move those, so the next lever to test is the model or the limits, and the fix kinds to test are ones a diagnosis can support: a missing test for a behaviour, or a module that is hard to change correctly.
- **The set is too small for small effects.**
  4 of the 22 graded held-out tasks vary, and the rounds of one arm spread by 1 attempt.
  A set like this, at 3 rounds, can show an effect of several tasks, not of one or two: its power for 2 tasks is 17% (`prove --plan` on the `heldout-none` arm).
  More rounds raise it slowly: the same power function (`power_from_attempts` in `engine/src/blamingo_engine/prove.py`) gives 22% at 4 rounds, 31% at 5 and 38% at 6.
  More tasks (a longer merge window, or more repos) are needed for a verdict that speaks for more of the repo.
- **Instruction text does change behaviour and cost.**
  The test-running lines removed the slow and broken test calls, and both files cost 28% more per attempt.
  So a fix must be judged on pass rate and cost together, and "add an instruction file" is not free.
- **Fix the timeout case in the engine.**
  Grade the diff of an agent that has printed its result, instead of waiting for a background test run to end.

## 8. What may go on the website

Nothing from this run may be shown as a before-and-after result, because the run shows no difference in pass rate, and it could not have shown a small one.

May be stated, with this folder as the source:
- 278 merged zarr-python pull requests were replayed; 62 became validated tasks.
- With no instruction file, `haiku` passed 34 of 67 counted attempts on 34 working tasks and 35 of 65 counted attempts on 22 held-out tasks.
- Every one of the 33 counted failed working attempts was read.
  0 were caused by missing repo knowledge; 16 needed an exact name or message that the task text does not require.
- In this run neither a generic `AGENTS.md` nor one written after reading the failures showed a change in the pass rate on held-out tasks that the run can tell from chance: 38 and 35 of 65 against 35 of 65, the gap of 3 with permutation p = 0.30.
  This must be worded as "the run could not tell": it would have shown a gain of 2 tasks only 17% of the time.
- Both instruction files raised the measured cost per attempt, by 28% each.
- With the file's notes on running tests, no held-out attempt was killed at the time limit (0 of 78, against 3 of 80 with no file).
  This is a count of 3, so it must be worded as an observation, not as a rate.

May not be stated:
- That Blamingo improved an agent on zarr-python.
- That an instruction file has no effect on zarr-python, or that a fix was rejected.
  The run was too small to say so.
- Any percentage gain in pass rate, or a working number beside a held-out number as a before and after.
- That the diagnosed file is a verified diagnosis.
  Its first section rests on a misreading.
- The drop in test seconds as a speed-up, since machine load was not controlled.

Whether any of the allowed lines goes on the site is Arunjay's decision.
