# zarr-python working set on opus 5.5, human changes against agent changes, November 2026

**This is a working-set baseline and a diagnosis for issue #130, and it ran no fix and proves nothing about a fix.**
**Its conclusion as posted on the issue, that zarr-python leaves opus nothing to fix, is not supported (section 6).**

- Question (issue #130): what do zarr-python's human changes consistently contain that opus's changes lack?
- Baseline `opus-working`: `claude-opus-5-5` at medium effort passed the hidden tests in 48 of 70 graded attempts, and 25 of 35 tasks passed at least once.
  The merge gate passed in 65 of 70.
  Task 4218 ended `Errored(GradeOutOfMemory)` in both attempts.
- `signals`, with zarr-python's own ruff, ruff format and mypy: under the rule of decision 137 (the human change has the signal and no attempt does, on at least 4 tasks), no signal is a cause candidate; the largest is 3 tasks (`test-function`, `docs`).
- Under the rule "at least one attempt lacks it", which counts the inconsistency an instruction file could fix, two signals pass the 4-task bar: mypy on 8 tasks and the release note on 5, and ruff format and test-function are on 6 and 5 (section 3).
- `cluster` with an opus reader on the 12 failed tasks: `VagueTask` 10, `HiddenName` 6, `AgentError` 6, `RepoKnowledge` 0 of 22 failed attempts.
  The reader's class order puts `HiddenName` and `VagueTask` before `RepoKnowledge`, and the reader sees no checkout, so 0 is largely produced by the prompt (issue #160, item 1).
- 20 of the 36 working tasks have a pull request body that says Claude wrote or helped write the change, so "human against agent" is partly the model against its own earlier work.
- Measured spend: $20.3342 ($18.7550 for 72 attempts, $1.5792 for `cluster`), no attempt of unknown cost.

## 1. What was run

| Setting | Value |
|---|---|
| Repository | zarr-developers/zarr-python, stored run `~/blamingo-runs/zarr-developers__zarr-python/v1` on a Linux VM |
| Label | `opus-working` |
| Task set | the working set: 36 Validated tasks, 2 attempts each, 72 cells |
| Agent | Claude Code 2.1.326, the engine's pinned copy; every attempt record and session reports it |
| Model and effort | `claude-opus-5-5`, `medium`; every session reported that model alone |
| Auth | `ApiKey`, source `ANTHROPIC_API_KEY`, every session |
| Limits per attempt | 30 turns, $1.00, 1,560 s; a call 600 s and 8 GB |
| Shell, test command, environment | `ContainerShell`, `NotNamed`, `Prepared` |
| Statement | `PullRequestWithInterface`, ending "This change is pull request #N." |
| Instruction file | none; no instruction file was loaded in any attempt |
| Remote feature flags | as they were, read from the flag cache (1,406 flags at the start, 1,411 at the end) |
| `--jobs`, cap | 2, $22.00 |
| Engine, run | `~/blamingo-exp2` at main `a2ab3ed`, 12:45 to 14:59 UTC on 2026-11-17 |
| Engine, `signals --lint` and `cluster` | `~/blamingo-exp2` at main `c4d560e`, 15:00 to 15:51 and 15:31 to 15:32 UTC |
| Reader for `cluster` | `claude-opus-5-5`, cap $4.00, `--jobs 3` |

The engine commit is the one `~/blamingo-exp2` had checked out when each command started, from its reflog.
The `signals` command and its rule were merged at 13:37 UTC (pull request #131), while the run was going; the run's attempts do not depend on it, but the rule was fixed after the run started (issue #160, item 6).

### The plan, as written on the issue at 12:40 UTC, before any attempt

- Comparison, no model: for each signal a program can read from a diff, the share of human changes that have it and the share of agent attempts that have it, on the same tasks, ranked by gap.
  "A signal counts as a cause candidate only with a gap on at least 4 tasks."
- Pilot conditions (decision 114): 1, the known-effect check passed in #128; 2, a fresh agent read 4 attempts of this setup; 3, what it cannot observe; 4, cost per attempt about $0.23, measured in #105.
- What it is not: a working-set baseline and diagnosis; a fix would be proved on held-out tasks.

How "a gap on at least 4 tasks" was read is the rule of decision 137, merged during the run: tasks where the human change has the signal and no attempt does.

### What this setup cannot observe

From the plan: setup failures, network needs, whether a maintainer merges, anything the signals do not cover.
From the audit of issue #160 and the data:

- Whose work the ground truth is: 20 of the 36 working tasks (35 of 62 Validated) have a pull request body that says Claude wrote or helped write the change (`experiments/zarr-note-rule-2026-11/authorship.py`; issue #160 counts 36 of 62).
- A repo cause that the reader files under another class (section 4).
- Condition 1 rests on the planted check of #128, which is true by construction (`experiments/planted-rule-2026-11/README.md`).

### Files in this folder

| File | What it is |
|---|---|
| `lintgaps.py` | From the JSON of `signals --lint`, per signal the tasks where at least one attempt lacks what the human change has. Reads only. |
| `classes.py` | The reader's class and evidence for each failed attempt in the run's `cluster.json`. Reads only. |
| `runs/` | `run130.sh` with `opus-working.log`, `lint130.sh` with `signals-lint.log`, `cluster130.sh` with `cluster130.log`, copied from `~/blamingo-runs/exp105/`. The JSON `signals-lint.json` (190 KB) stays there. |

## 2. Every number

From `report` and `signals` of the engine at `557cdf5` on a copy of the task files, `experiments/zarr-note-rule-2026-11/labels.py` on the run folder, and the logs.

| | Count |
|---|---|
| Cells | 72 |
| `Graded(Pass)` | 48 |
| `Graded(Fail)` | 22 |
| `Errored(GradeOutOfMemory)` | 2, both of 4218, as in the stored `working-diagnosed` haiku label |
| Attempts passed, of graded | 48 of 70 |
| Tasks passed at least once | 25 of 35 |
| Passed per round | 25 of 35, then 23 of 35 |
| Gate passed | 65 of 70 |
| A release note added | 63 of 70, every one with a name that starts with an integer |

| Mean per attempt, every attempt (72) | Value |
|---|---|
| Measured cost | $0.2605, from $0.0561 to $0.7250 |
| Turns | 13.5 |
| Seconds the agent ran | 173.7 |
| Seconds with grading | 212.0 |

No attempt ended at the turn limit, and none had a tool call denied.

Failed tasks: 4128, 4206, 4277, 4385, 4402, 4405, 4450, 4475, 4589 and 4612 failed both attempts; 4382 and 4412 failed one.

## 3. The signals

`signals --lint` (`runs/signals-lint.log`), 35 Validated tasks with a graded attempt, 70 graded attempts:

| Signal | Human (tasks) | Agent (attempts) | Agent (tasks, any attempt) | Gap, points | Human only, no attempt has it | At least one attempt lacks it |
|---|---|---|---|---|---|---|
| test-function | 33/35 | 60/70 | 31/35 | +9 | 3 | 5 |
| docs | 3/35 | 0/70 | 0/35 | +9 | 3 | 3 |
| test-file | 35/35 | 66/70 | 33/35 | +6 | 2 | 2 |
| mypy | 35/35 | 61/70 | 34/35 | +13 | 1 | 8 |
| ruff-format | 35/35 | 64/70 | 35/35 | +9 | 0 | 6 |
| release-note | 33/35 | 63/70 | 34/35 | +4 | 0 | 5 |
| ruff-check | 35/35 | 68/70 | 35/35 | +3 | 0 | 2 |
| annotated | 34/34, 1 n/a | 61/61, 9 n/a | 31/31, 4 n/a | 0 | 0 | 0 |
| deprecation, type-stub, config | 0/35 | 0/70 | 0/35 | 0 | 0 | 0 |
| public-export | 0/35 | 1/70 | 1/35 | -1 | 0 | 0 |

The last column is from `lintgaps.py`, on tasks where the human change has the signal:

| Signal | Attempts that lack it | Tasks |
|---|---|---|
| mypy | 9 | 4324, 4382, 4385, 4450, 4475, 4495, 4581 (1 of 2 each), 4480 (2 of 2) |
| ruff-format | 6 | 4284, 4288, 4382, 4408, 4412, 4581 (1 of 2 each) |
| release-note | 5 | 4279, 4353, 4408, 4415, 4612 (1 of 2 each) |
| test-function | 8 | 4412, 4581 (1 of 2), 4466, 4589, 4612 (2 of 2) |
| docs | 6 | 4128, 4277, 4612 (2 of 2) |
| test-file | 4 | 4466, 4612 (2 of 2) |
| ruff-check | 2 | 4405, 4475 (1 of 2 each) |

- The rule of decision 137 counts a task only when every attempt lacks the signal, so it counts inconsistency as no gap.
  An instruction file is a fix for exactly that kind of miss: an attempt that sometimes skips mypy or the release note.
- With "at least one attempt lacks it", mypy (8 tasks) and the release note (5) pass the 4-task bar, and ruff-format (6) and test-function (5) do too.
  None of these was planned as the rule, so they are candidates to test, not causes found.
- The issue comment at 15:51 calls the mypy gap "inconsistency, not missing knowledge".
  That is a reading; the data says only that 9 attempts on 8 tasks leave a mypy error in a file they touch that the human change does not.

## 4. The engine's diagnosis

`cluster --label opus-working --model claude-opus-5-5` (`runs/cluster130.log`): 12 failed tasks, one model call each, $1.5792.
For 7 of the 12 tasks a part of the reader's input was clipped for length (the diff in 7, the gold patch in 5, the test patch in 4, the final message in 3, the prompt in 1).

| Class | Failed attempts | Tasks |
|---|---|---|
| `VagueTask` | 10 | 4206, 4385, 4402, 4405, 4612 |
| `HiddenName` | 6 | 4277, 4382, 4450 (1), 4475 |
| `AgentError` | 6 | 4128, 4412, 4450 (1), 4589 |
| `RepoKnowledge` | 0 | - |
| `RanOut`, `Infrastructure` | 0 | - |

- The reader made 0 `RepoKnowledge` claims, so no claim was checked and no cause was counted; `fix` was not run.
- Behaviour counts from the records (calls timed out, stopped for memory, repeated without an edit): 0 each.

The reader's evidence in short, from `classes.py`:

| Task | Class | What the reader found |
|---|---|---|
| 4128 | `AgentError` x2 | The agent wrote its own wording for the wrong-node-type errors; the hidden tests match the existing `ContainsGroupError` wording. |
| 4206 | `VagueTask` x2 | 317 hidden tests pass; one needs `CacheStore` to opt out of sync IO, which the text never mentions. |
| 4277 | `HiddenName` x2 | Hidden tests need table values given nowhere, and an error type that contradicts the text. |
| 4382 | `HiddenName` | The test calls `_compare_all` as a static method; the text gave only its name. |
| 4385 | `VagueTask` x2 | The tests need a precedence and a place for the normalization that the text does not state. |
| 4402 | `VagueTask` x2 | The test needs relative links normalized, which the text's own rule contradicts. |
| 4405 | `VagueTask` x2 | The test needs metadata-only copies allowed, which the text does not say. |
| 4412 | `AgentError` | The agent rewrote existing test cases instead of keeping the old behaviour; the other attempt passed. |
| 4450 | `HiddenName`, `AgentError` | Message wording the text does not give; and a `clear()` that does not keep a guard the text describes. |
| 4475 | `HiddenName` x2 | The message regex "too short to hold its index" is not in the text. |
| 4589 | `AgentError` x2 | The agent dropped a dtype guard the base commit had; one attempt removed it to quiet mypy. |
| 4612 | `VagueTask` x2 | The test needs a second warning's stack level fixed, which the text does not name. |

Why `RepoKnowledge` 0 is weak evidence (issue #160, item 1):

- `engine/src/blamingo_engine/cluster.py` tells the reader "the first in this order wins", with `HiddenName` (2) and `VagueTask` (4) before `RepoKnowledge` (5), and `RepoKnowledge` also needs "the tests are fair".
- The reader sees no checkout of the repo.
- A missed repo convention almost always also means "the tests check what the text does not ask", so the order files it as `VagueTask` or `HiddenName`.
  cloud-custodian 10505 is a case of this (`experiments/cloud-custodian-opus-2026-11/README.md`, section 4).
- No second reading of these 12 tasks was made.

## 5. Spend

| Phase | Attempts or calls | Measured cost |
|---|---|---|
| Run | 72 attempts | $18.7550 |
| `signals --lint` | no model | $0.0000 |
| `cluster` | 12 calls | $1.5792 |
| Total | | $20.3342; cap $22.00 for the run, $4.00 for `cluster` |

The run-set record gives $18.754991 with 0 attempts of unknown cost.
This write-up started no attempt and no model call.

## 6. What the issue comments say that the data does not support

- 15:51 UTC: "Measured spend for #130: about $19.60." The records hold $20.3342.
- 15:51 UTC: "Result: on zarr with opus, neither method finds a repo cause" and "a documented open-source repo leaves a strong agent little to learn from the repo."
  Not supported (issue #160, items 1, 2 and 6):
  - the signals rule counts a task only when every attempt misses, and under "at least one attempt misses" mypy and the release note pass the bar;
  - the classifier's order makes `RepoKnowledge` nearly impossible;
  - 20 of the 36 working tasks are partly Claude's own work.
- 15:51 UTC: "This is the fifth repo and second model".
  Issue #160 notes that moto and conan have no `claude-opus-5-5` attempts; this is the second repo with an opus working baseline, after cloud-custodian.

## 7. What may be stated, and what may not

May be stated, with this folder as the source:

- On the 36 working tasks of zarr-python, Claude Code with `claude-opus-5-5` at medium effort and no instruction file passed the hidden tests in 48 of 70 graded attempts and 25 of 35 tasks at least once, and zarr-python's release-note gate in 65 of 70.
- On every diff signal, opus's attempts and zarr-python's merged changes differ on at most 3 tasks where no attempt has the signal; where at least one attempt lacks it, mypy differs on 8 tasks and the release note on 5.
- The engine's reader classed the 22 failed attempts `VagueTask` 10, `HiddenName` 6, `AgentError` 6, `RepoKnowledge` 0.

May not be stated:

- That zarr-python has nothing an instruction file could fix, or no repo causes: see section 6.
- That opus does what zarr-python's humans do: 20 of the 36 tasks' changes were written with Claude's help.
- Any effect of a fix: none was written or run.
- The 69% as a property of the model: it is 70 attempts on 35 tasks.

Whether any of the allowed lines goes on the site is Arunjay's decision.
