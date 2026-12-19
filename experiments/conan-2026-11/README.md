# conan before and after, November 2026

**Result: this run cannot tell whether either instruction file changes the pass rate on conan.**
It shows no gain, and it was too small to show a small one.

- Held-out set, 31 tasks, 3 attempts each, model `haiku`: no file 15 of 93 attempts passed (16%), generic file 17 of 93 (18%), diagnosed file 17 of 93 (18%).
- The gap of 2 attempts is as large as the spread between rounds of one arm (4 to 6 passes per round of 31), so the run does not show a difference.
- The run could not have shown a small gain either.
  A file that made 2 held-out tasks go from never passing to always passing would have been accepted in 64% of runs like this one (simulated with `power` in `engine/src/blamingo_engine/prove.py`, 2,000 runs, baseline pass shares from the `heldout-none` arm; `docs/DECISIONS.md`, decision 73).
  The engine's verdict on each file is therefore `Inconclusive(TooLittlePowerToRuleOutAGain)`, not `Rejected`.
  From the same baseline, 4 rounds would reach 81%.
- The diagnosis found nothing to fix in the repo: of 48 failed baseline attempts, 0 came from missing repo knowledge and 32 needed an exact name or message that the task text does not give.
- The diagnosed file is therefore only a 3-line note on running tests, and this experiment does not test a real diagnosis.
- All 463 attempts ended `Graded`; none was `Errored`. Measured spend $5.4893 of the $10.00 cap.

## 1. What was run

- Repository: conan-io/conan, branch `develop2`, pull requests merged 2026-07-16 to 2026-11-16.
- Engine run `v1` on a Linux VM: 175 merged pull requests scanned, 77 Validated, split by seed 20261116 into 46 working and 31 held-out tasks.
- Agent: Claude Code, model `haiku`, limits 30 turns, $1.00 and 900 s per attempt, `--jobs 3`.
- Every task gets the closed issue's title and body (or the pull request's when there is no issue) and one fixed line naming the test command. The only shell command is `blamingo-test`, which runs pytest in a container with no network.
- Arms on the held-out set, 3 attempts per task each:
  - `heldout-none`: no instruction file.
  - `heldout-generic`: a 26-line `AGENTS.md` written from conan's README and folder tree only.
  - `heldout-diagnosed`: a 6-line `AGENTS.md` holding only the test-running section (see section 5 for why it is that short).
- The engine hands a workspace's `AGENTS.md` to the agent with `--append-system-prompt-file`, since `--safe-mode` turns off Claude Code's own discovery. This was checked on a recorded attempt command.

## 2. Every number

Held-out set: 31 tasks, 3 attempts per task and arm, 93 attempts per arm.
"Fair" is the mechanical rule in `fairness.py`, fixed before any held-out attempt ran: 15 held-out tasks are fair, 16 are not.

| Arm | Attempts passed | Tasks passed at least once | Tasks passed all 3 | Tasks whose attempts disagree | Fair tasks: attempts passed | Fair tasks: passed at least once | Unfair tasks: attempts passed | Measured spend | Per attempt |
|---|---|---|---|---|---|---|---|---|---|
| `heldout-none` | 15 of 93 (16%) | 6 of 31 | 4 | 2 | 12 of 45 (27%) | 5 of 15 | 3 of 48 | $1.1315 | $0.0122 |
| `heldout-generic` | 17 of 93 (18%) | 8 of 31 | 4 | 4 | 14 of 45 (31%) | 7 of 15 | 3 of 48 | $1.3937 | $0.0150 |
| `heldout-diagnosed` | 17 of 93 (18%) | 7 of 31 | 5 | 2 | 14 of 45 (31%) | 6 of 15 | 3 of 48 | $1.2348 | $0.0133 |

Attempts passed per round (round k is attempt k of every task, 31 attempts):

| Arm | Round 1 | Round 2 | Round 3 |
|---|---|---|---|
| `heldout-none` | 4 | 6 | 5 |
| `heldout-generic` | 6 | 6 | 5 |
| `heldout-diagnosed` | 6 | 6 | 5 |

Working set: 46 tasks, 2 attempts per task, 92 attempts per label.
`working-diagnosed` is not evidence, because the file was chosen after these tasks were read.

| Label | Attempts passed | Tasks passed at least once | Tasks passed both | Tasks whose attempts disagree | Fair tasks: attempts passed | Unfair tasks: attempts passed | Measured spend | Per attempt |
|---|---|---|---|---|---|---|---|---|
| `baseline` | 44 of 92 (48%) | 23 of 46 | 21 | 2 | 40 of 60 (67%) | 4 of 32 | $0.8392 | $0.0091 |
| `working-diagnosed` | 44 of 92 (48%) | 24 of 46 | 20 | 4 | 40 of 60 (67%) | 4 of 32 | $0.8901 | $0.0097 |

- Every one of the 463 attempts ended `Graded`. No attempt was `Errored`, so no arm lost attempts to infrastructure.
- The two sets are not alike: with no instruction file the working set passed 48% of attempts and the held-out set 16%. On fair tasks alone it is 67% against 27%. The split is random over 77 tasks, so this is the draw, and a working number must never be compared with a held-out number. Only arms on the same set compare.

## 3. Noise check

- Between rounds of one arm, the pass count moves by up to 2 of 31 attempts (`heldout-none`: 4, 6, 5).
- Between arms, the totals differ by 2 of 93 attempts. The whole gap comes from round 1 (4 against 6 and 6); rounds 2 and 3 are equal in all three arms.
- 26 of 31 held-out tasks gave the same result in every attempt of every arm: 22 always failed, 4 always passed (20217, 20390, 20471, 20386). All difference between arms sits in 5 tasks, each of which also disagrees with itself inside at least one arm.
- On the working set, the same file against no file gave 44 of 92 both times, with 6 tasks changing in one or both attempts (3 up, 3 down).
- Conclusion: a gap of 2 attempts cannot be told apart from attempt-to-attempt variation, and that is all this run says: with a power of 64% for 2 tasks that go from never to always passing, it does not show that the files have no effect. With 31 tasks and about 5 that vary, this set could only show an effect that moves several tasks from always failing to always passing, and none moved.

## 4. Failure classes on the working set

The baseline failed 48 of 92 attempts, in 25 tasks.
Every failed attempt was read: the diff, the test calls, the agent's last message and the hidden test output.
The full table, one line of evidence per task, is in [`diagnosis.md`](diagnosis.md).

| Class | Failed attempts | Tasks |
|---|---|---|
| RepoKnowledge | 0 | 0 |
| HiddenName | 32 | 16 |
| VagueTask | 9 | 5 |
| AgentError | 6 | 4 |
| RanOut | 1 | 1 |
| Infrastructure | 0 | 0 |

- No cause has 2 tasks behind it, so no cause counts.
- Most failures are hidden names: 16 of the 23 tasks that failed both attempts need an exact new message, conf name or parameter that the prompt does not give. Conan's tests assert command output text closely, so a correct fix worded differently fails.
- The candidates that had only one task each are listed in `diagnosis.md`: reproducing a bug as a `TestClient` integration test (20422), the server's timestamp winning when a cached revision is found again (20336), and `create` and `export-pkg` also running the export step (19404).
- Two agent habits showed up often but caused no failure on their own: running `test/functional` tests that need cmake (6 tasks), and guessing test file names that do not exist (6 tasks).

## 5. The two instruction files

### Diagnosed (`engine/variants/conan-diagnosed.patch`)

```
# Instructions for agents working on Conan

## Running tests
- Tests use pytest. Run them with the test command named in the task, passing pytest arguments such as a test file or `path::test_name`.
- `-s` shows output that pytest otherwise captures.
- Some tests need external tools such as CMake or Ninja, which `test/conftest.py` and an optional `conftest_user.py` configure.
```

Justification per line:
- Every line is the "plain statement of how to run tests through the provided command" that the brief allows without a cause, because step 2 found no cause with 2 tasks behind it.
- The three lines are the generic file's "Running tests" section, word for word, so this arm differs from the generic one only by leaving out the overview.
- Checked against develop2 `4d4f32a`: pytest is the framework (`test/README.md`), `-s` is from the root `README.md`, and `test/conftest.py` defines the tools and imports `test/conftest_user.py` when present.

This arm is therefore not built from failures. It tests whether a short note on running tests changes anything, not whether a diagnosis does.

### Generic control (`engine/variants/conan-generic.patch`)

Written at 09:00 UTC from conan's `README.md` and the folder tree at develop2 `4d4f32a` only, before any failure was read.

```
# Instructions for agents working on Conan

## Overview
Conan is a decentralized, open-source C and C++ package manager written in Python.
This repository holds the Conan 2 client in `conan/`, the entry points, server and requirements files in `conans/`, and the test suite in `test/`.
The main development branch is `develop2`.

## Layout
- `conan/api/`: the Python API, `ConanAPI` and its sub-APIs in `conan/api/subapi/`.
- `conan/cli/`: the command line: argument parsing, one module per `conan` command in `commands/`, and formatters and printers.
- `conan/tools/`: the tools that recipes import, one folder per build system or area (`cmake`, `gnu`, `meson`, `microsoft`, `apple`, `files`, `env`, `scm` and others).
- `conan/internal/`: internal code: the dependency graph, the cache, the model classes, the REST client, the recipe loader and the default settings.
- `conan/errors.py`: the exception classes.
- `conans/`: `conan.py` and `conan_server.py` entry points, the server, and the requirements files.
- `test/unittests/`, `test/integration/`, `test/functional/` and `test/performance/`: the tests, by kind.

## Coding style
- Follow PEP 8 and the style of the surrounding code.
- Do not break documented behavior or existing package recipes: Conan is committed to stability since 1.0.
- Add tests for your change.
- Recipe tools live under `conan/tools/<area>/` and are imported from `conan.tools.<area>`.

## Running tests
- Tests use pytest. Run them with the test command named in the task, passing pytest arguments such as a test file or `path::test_name`.
- `-s` shows output that pytest otherwise captures.
- Some tests need external tools such as CMake or Ninja, which `test/conftest.py` and an optional `conftest_user.py` configure.
```

## 6. What flipped

Held-out tasks whose outcomes differ between arms (attempt 1, 2, 3; P = Pass, F = Fail). All five are fair tasks.

| Task | `heldout-none` | `heldout-generic` | `heldout-diagnosed` |
|---|---|---|---|
| 20449 | FFF | PFP | PFF |
| 20271 | FPP | FPF | PPP |
| 20240 | FPF | FFF | FPF |
| 20335 | FFF | FPF | FFF |
| 20169 | FFF | PFF | FFF |

- No task went from failing all 3 attempts to passing all 3, in either direction, between any two arms.
- Counting a task as passed when 2 of 3 attempts pass: none to diagnosed changes nothing (5 tasks each); none to generic gains 20449 and loses 20271 (5 tasks each).
- 20449 is the only task with a pattern worth a look: 0 of 3 without a file, 3 of 6 with one. Its passing attempts were not read, so no cause is claimed.

Working set, `baseline` to `working-diagnosed` (not evidence):

| Task | `baseline` | `working-diagnosed` |
|---|---|---|
| 20422 | FF | PP |
| 20274 | FF | PF |
| 20202 | PF | FP |
| 20415 | PP | FP |
| 20214 | PP | FP |
| 20348 | PF | FF |

- 20422 is the task where the baseline agent found the cause and then changed nothing. With the test-running note it passed twice. One task on the working set, so it supports nothing yet.

## 7. Decisions made alone

Decisions:
- Used a separate a Linux VM clone, `~/blamingo-conan`, because `~/blamingo` was checked out on the zarr experiment's branch.
- Cherry-picked the zarr branch's engine commit that hands a workspace's `AGENTS.md` to the agent. Without it, a variant's file sits in the workspace but never reaches the agent, because `--safe-mode` turns off instruction-file discovery. It changes nothing for an attempt without an instruction file, so zarr and the `none` arm behave as before.
- Fixed the fairness rule (`fairness.py`) before any held-out attempt ran. It was changed once, to skip `#` comments, also before any held-out attempt. For the held-out set only yes or no was printed.
- Wrote the generic control before reading any failure, and gave both files the same "Running tests" lines, so the arms differ only in content.
- Kept the brief's attempt counts (2 per working task, 3 per held-out task per arm) although the budget would have paid for far more, because the brief fixes them.
- Interleaved the arms: round k ran attempt k of all three arms one after another, so time-of-night drift and the shared login with the zarr run hit all arms alike.
- Made the diagnosed file only the test-running section, because no cause had 2 tasks behind it. I did not turn the one-task `TestClient` candidate into a line.
- Classified 20246, 20354 and 20414 as `HiddenName` although the mechanical rule calls them fair: their hidden tests need a return type, a keyword name or an f-string message that the rule cannot see. The rule itself was not changed.

Exclusions: none. No working or held-out task was removed.

Engine bugs fixed: none. The only engine change on the branch is the cherry-picked instruction-file handoff above, authored for the zarr experiment.

Usage: see [`usage.md`](usage.md).

| Label | Attempts | Measured spend |
|---|---|---|
| `baseline` (pilot and rest) | 92 | $0.8392 |
| `heldout-none` | 93 | $1.1315 |
| `heldout-generic` | 93 | $1.3937 |
| `heldout-diagnosed` | 93 | $1.2348 |
| `working-diagnosed` | 92 | $0.8901 |
| Total | 463 | $5.4893 of $10.00 |

Not done, and why:
- No second diagnosed file was tried. The brief allows a cause only with 2 tasks behind it, and none had.
- The passing attempts of 20449 and 20422 were not read.
- No stronger model was run. That is new spend, so it needs Arunjay.

What this run says about the engine, for the next one:
- On conan with haiku, the limit is the task set, not the repo. 16 of the 23 tasks that failed both baseline attempts need an exact new name or message the task text never gives, so no instruction file can make them pass.
- Validate should reject such tasks before any agent runs. `fairness.py` is a first mechanical rule for it; it called 31 of 77 tasks unfair, and unfair tasks passed 4 of 32 working attempts and 3 of 48 held-out attempts per arm.
- With the unfair tasks gone, 15 held-out tasks remain, of which about 5 vary. That is too few to prove a fix. A conan run needs a longer merge window to get enough fair tasks.

## 8. What may go on the website

Nothing from this run may be shown as a before-and-after result, because the run shows no difference, and it could not have shown a small one.

May be stated, with this folder as the source:
- 175 merged conan pull requests were replayed; 77 became validated tasks.
- With no instruction file, `haiku` passed 44 of 92 attempts on 46 working tasks and 15 of 93 attempts on 31 held-out tasks.
- Every one of the 48 failed working attempts was read. 0 were caused by missing repo knowledge; 32 needed an exact name or message that the task text does not give.
- In this run a generic `AGENTS.md` written from the README and folder tree showed no difference on held-out tasks: 17 of 93 against 15 of 93, inside the run-to-run spread.
  This must be worded as "the run could not tell": it would have shown a gain of 2 tasks only 64% of the time.

May not be stated:
- That Blamingo improved an agent on conan.
- That an instruction file has no effect on conan, or that a fix was rejected.
  The run was too small to say so.
- Any percentage gain, or the working 48% set beside the held-out 16% or 18% as a before and after.
- That the diagnosed file is a diagnosis. It is a 3-line note on running tests.

Whether any of the allowed lines goes on the site is Arunjay's decision.
