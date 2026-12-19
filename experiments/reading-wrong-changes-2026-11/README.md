# Would a maintainer reject the changes that pass CI and fail the team's tests (2026-11-19)

**Result: of 35 such changes, read by two independent AI readers and no person, a maintainer would reject 15 and accept 19. The readers agree on 34 of 35.**
**So a failed hidden test is not a wrong change: more than half of these fail only on a private detail the task never fixed.**

## Purpose

Every count of "changes CI would pass that are wrong" (`experiments/green-but-wrong-2026-11`) calls a change wrong when it fails the tests the team wrote for the pull request.
An adversarial review and an independent judge both said that rests on a reading nobody had done.
This is that reading.
No agent ran and no model was paid for through the engine; the readers are AI readers in the laptop session.

## Run

On a Linux VM, in `engine/`, reading stored runs only:

```
uv run python ../experiments/reading-wrong-changes-2026-11/export.py <out dir> \
  ~/blamingo-runs/zarr-developers__zarr-python/v1=opus-working \
  ~/blamingo-runs/tox-dev__tox/v1=opus-working \
  ~/blamingo-runs/getsentry__sentry-python/v3=sonnet-working
```

It writes one file per task that has a change whose merge-gate checks pass, that breaks no test outside the task's fixed tests, and that fails the hidden tests: the first such attempt of the task.
Each file holds the task as the agent saw it, the agent's change, the failing tests, the end of the test log, the team's tests and the team's change.
`index.json` lists the 35 files.

## Method

- Two readers, each given the same neutral brief and no word of what was hoped for, read all 35 files. The second read them in reverse order and was told not to open the first reader's output.
- One question per file: would a careful maintainer reject this change or ask for changes because its behaviour is wrong or incomplete.
- Four classes, fixed in the brief before reading:

| Class | Meaning |
|---|---|
| `WrongByTheTask` | the task text determines the behaviour and the change does not do it |
| `WrongByIntent` | the text leaves it open and the agent's behaviour differs from the team's in a way a user would notice |
| `AcceptableAlternative` | the change does what the task asks; the tests depend on a private detail the text does not fix |
| `CannotTell` | the file does not let the reader decide |

## Result

| | Reader 1 | Reader 2 |
|---|---|---|
| `WrongByTheTask` | 7 | 6 |
| `WrongByIntent` | 8 | 10 |
| `AcceptableAlternative` | 19 | 19 |
| `CannotTell` | 1 | 0 |

- Same class in 32 of 35; same reject or accept in 34 of 35 (`agreement.json`). The one difference is tox 4013, whose diff is cut where it decides.
- Both reject: 15 (tox 7, zarr-python 4, sentry-python 4). Both accept: 19 (tox 12, zarr-python 5, sentry-python 2).
- Why the 19 fail, as reader 2 grouped them: the exact wording of a message or generated line 6, the shape or return of an internal helper 5, the order or redundancy of marker clauses 2, the name of a private counter 2, which standard-library call the test patches 2, method against property 1, an exception class 1.

## What this cannot say

- The readers are AI readers. No maintainer of these projects and no human has read the cases yet.
- The brief, the 35 files the readers read and each reader's model are not committed, so the reading cannot be checked from this repo; `export.py` rebuilds the files only from the stored runs on a Linux VM.
- One change per task was read, the first that qualifies, so 15 of 35 is a count of tasks and not a rate over all changes.
- The test log is only its last lines. For 13 files it shows no assertion, and the cause is read from the two diffs.
- Some diffs are cut at 420 lines; tox 4013 and tox 4386 hide deciding code.
- In four files the task text disagrees with the merged tests (tox 4174, tox 4172, zarr-python 4277, zarr-python 4402), so a reject there measures a description that drifted, not the agent.
- In tox 4377 the agent rewrote an existing test, so "broke no test that passed before" does not cover it.
- The statement's own "what the tests require" lines give names without signatures, which alone explains several failures (zarr-python 4382, tox 4091, tox 4013, tox 4172, sentry-python 7143 and 7144). That is an engine fault to fix, filed with this write-up.
