# cloud-custodian working set on opus 5.5, November 2026

**This is a working-set baseline and a diagnosis on a stronger model.**
**It is not a before and after, it ran no fix, and it proves nothing about a fix.**

- Question (issue #56): with a stronger model than `haiku`, are the failures that remain caused by the repo.
- Answer on this repo and this task set: no cause in the repo was found that counts.
  `claude-opus-5-5` at medium effort passed 49 of 71 counted attempts on the 37 working tasks, and 27 of the 36 tasks with a counted grade passed at least once.
- The count leaves out the two grades of 10634, made before the `recheck` of 2026-11-17 19:04 moved `test.env` into its test patch; the older count, 49 of 73 and 27 of 37, included them (review B3).
- The 22 counted failed attempts are in 13 tasks.
  The engine's reader classed them `VagueTask` 14, `HiddenName` 4, `AgentError` 4 and `RepoKnowledge` 0 (it also read 10634's two, as `HiddenName`), so `fix` ended `NoFix(NoCountedCause)`.
- I checked the reading on all 14 tasks against the task text, the agent's diff, the hidden test output, the gold patch and the base commit.
  I agree on 10 tasks, agree in part on 2, and disagree on 2 (section 4).
  The disagreements do not change the answer: I found one candidate for a repo cause, in one task (10505), and a cause needs two tasks to count.
- The 9 tasks that failed both counted attempts here are 9 tasks that `haiku` also failed twice in the stored baseline.
  In all 9 the hidden tests check something the task text does not state, or contradicts.
- Measured spend: $18.4575 of the $35.00 cap for this issue, plus 3 attempts of unknown cost (at most $1.00 each).

## 1. What was run

| Setting | Value |
|---|---|
| Repository | cloud-custodian/cloud-custodian (packages `c7n`, `c7n_gcp`, `c7n_azure`), pull requests merged 2026-06-01 to 2026-11-16 |
| Run folder | `~/blamingo-runs/cloud-custodian__cloud-custodian/v1` on a Linux VM, label `opus-working` |
| Task set | the working set of the split (seed 20261116): 37 tasks, all `Validated` |
| Attempts | 2 per task, 74 cells |
| Agent | Claude Code 2.1.326, the engine's pinned copy (decision 100) |
| Model and effort | `claude-opus-5-5`, effort `medium` (decision 65); every session reported that model |
| Limits per attempt | 30 turns, $1.00, 900 s |
| Shell | `ContainerShell`: every Bash line runs in a container with the repo, no network, 600 s per call |
| Test command in the prompt | `NotNamed` |
| Environment | `Prepared`: the dependencies are installed in the image under `/opt/venv` |
| Instruction file | none; no variant |
| Engine | `~/blamingo-exp2` at main `2712e8c` for every attempt |
| Reader for `cluster` | `claude-opus-5-5`, cap $5.00, `--jobs 3` |

- The settings comment on the issue names Claude Code 2.1.296.
  The engine's pin had moved to 2.1.326 before the pilot, and the first line of all 76 transcripts names 2.1.326.
  The attempt records hold no version, because the engine at `2712e8c` did not record it yet, so `report` prints `NotRecorded` for this label.
- Every attempt records an empty list of loaded instruction files.

### Task rules in force

- The prompt is the pull request's title and body, followed by the issue it closes when Mine found one (decision 85), and one fixed line that describes the shell.
  Of the 37 prompts, 20 are pull request and issue, 13 are the pull request alone, and 4 are the pull request's title and the issue.
- The tasks passed the leak check and the fairness check of that time (issue #80), and no task has fairness evidence left on it.
- The run is from before the rule that removes text written by review tools from the prompt (pull request #95), and before issue #97.
  Section 4 shows what those rules did not catch.

### What this setup cannot observe

From the issue, written before any attempt:

- Setup failures: the environment is prepared, so "how do I install this" cannot be why an attempt fails. The `Bare` smoke test (issue #76) saw no difference on 4 tasks.
- Anything that needs network, other services, or tools that are not Python packages.
- Effects of the repo's own Claude settings, skills or commands: they are not loaded (issue #81).
- Whether a fix helps: this is a working-set baseline and a diagnosis.
- Memorised answers: these pull requests were merged from June to November 2026, close to or after the model's training data. This was not checked per task.
- A clean comparison with the stored `haiku` baseline (section 5).

Seen while reading the attempts:

- The repo's lint tools are not in the prepared image.
  36 of the 76 attempts called `ruff` and 28 called `flake8`, and got `No module named`.
  A failure that a lint run would have prevented cannot be told apart from one it would not have.
- A task fails when any test of its hidden test files fails.
  An attempt that passes 20 of 22 hidden tests and one that passes none are both `Fail`.

### Phases

| Phase | UTC, 2026-11-16 to 17 | What ran | End |
|---|---|---|---|
| Pilot | 23:22 to 23:25 | task 10922, 1 attempt, cap $2.00 | `Completed`, `Graded(Pass)`, $0.2314 |
| Working set, first command | 23:25 to 00:30 | 37 tasks, 2 rounds, `--jobs 3`, cap $17.50 | `StoppedByBudget` after 65 attempts, 8 cells not started |
| Working set, same command again | 00:31 to 01:01 | the 10 cells not yet graded, cap $12.00 | `Completed`, 9 graded, 1 `Errored` |
| `cluster` | 01:01 to 01:02 | the 14 failed tasks, one model call each | `Completed`, $1.3755 |
| `fix` | 01:02 | no model call | `NoFix(NoCountedCause)` |

- The first command stopped at its cap because the cap counts an attempt of unknown cost as $1.00: $14.6519 measured plus 2 such attempts.
  The cap for this issue had been raised from $20.00 to $35.00 at 23:40, before any result was read, when the measured cost per attempt came in above the pilot's (comment on the issue).
- The second command is the same command with the rest of the budget.
  It ran only the cells that were not `Graded`: 8 that had not started and the 2 of task 11198 that had ended `Errored`.

Files in this folder:

| File | What it is |
|---|---|
| `outcomes.py` | Prints the numbers of sections 1, 2 and 5 from the task files, on the engine's counted attempts, so 10634's two outdated grades show as not graded (`uv run python ../experiments/cloud-custodian-opus-2026-11/outcomes.py $R` in `engine/`). Reads only. |
| `calls.py` | Prints the shell calls that did not end `Exited`, the missing modules, and the failing lines of each failed attempt. |
| `view.py` | Prints one task for a reader: task text, gold patch, hidden tests, and per attempt the diff, the final message and the end of the hidden test output. |

## 2. Every number

Every count is `outcomes.py`'s on the stored run, on the attempts the engine's `compare` counts, which leave out the two grades of 10634 (review B3).

### Attempts and tasks

| | Count |
|---|---|
| Cells planned | 74 |
| Attempts made | 76 (2 are reruns of an `Errored` attempt of task 11198) |
| `Graded(Pass)` | 49 |
| `Graded(Fail)` | 24, of which 2 (10634) were graded before the task was validated again and count nowhere |
| `Errored(AgentTimeout)` | 3 |
| Cells with a counted grade | 71 of 74 |
| Attempts passed | 49 of 71 (69%) |

| Round | Counted | Passed |
|---|---|---|
| 1 | 35 | 23 |
| 2 | 36 | 26 |

The spread between the two rounds is 3 attempts.

| Tasks | Count | Which |
|---|---|---|
| Passed both attempts | 22 | 10628 10812 10882 10885 10922 10928 10934 10944 10952 10969 10985 10988 11006 11050 11133 11148 11182 11187 11215 11239 11264 11317 |
| Passed one, failed one | 4 | 10476, 10872, 11039 (failed round 1), 10929 (failed round 2) |
| Passed one, the other cell not graded | 1 | 11198 |
| Failed both attempts | 9 | 10505 10880 10889 10924 11015 11042 11063 11119 11159 |
| No counted grade | 1 | 10634 |
| Passed at least once | 27 of 36 (75%) | |
| With a failed attempt | 13 | |

With 37 tasks and 2 attempts per task, a difference of a few tasks can be noise.
Read the counts, not the percentages.

### Per area

An area is the folder of the source files the human fix changed.
A task in two areas counts in both (11039 is in `c7n/filters` and `c7n/resources`).

| Area | Tasks passed at least once | Attempts passed |
|---|---|---|
| `c7n` | 3 of 4 | 6 of 8 |
| `c7n/filters` | 4 of 4 | 7 of 8 |
| `c7n/resources` | 17 of 20 | 31 of 39 |
| `tools/c7n_gcp` | 3 of 5 | 5 of 10 |
| `tools/c7n_azure` | 1 of 4 | 1 of 8 |

### Errored attempts

| Task | Attempt | Round | Reason | Shell calls | Cost |
|---|---|---|---|---|---|
| 11198 | attempt-3 | 1 | `AgentTimeout`, killed after 900 s | 16 | Unknown |
| 11198 | attempt-4 | 2 | `AgentTimeout`, killed after 900 s | 17 | Unknown |
| 11198 | attempt-5 | 1, rerun of attempt-3 | `AgentTimeout`, killed after 900 s | 12 | Unknown |

- Round 2 of task 11198 was run again as attempt-6 and passed, in 869 s.
  Round 1 timed out twice and stays not graded.
- Why it timed out: in all three attempts the agent ran the whole `tests` folder in parallel (`pytest -n auto`, or `-n 8`), and the call was stopped for memory after 358 to 478 s.
  The passing attempt-6 also lost a call of 456 s that way.
- 9 shell calls ended `OutOfMemory`, in 6 attempts of 3 tasks (11198, 11317, 11050); the other 619 ended `Exited`.
  `cluster` counts a call killed at the time limit as wasteful behaviour, but not a call stopped for memory, so its three behaviour counts are all 0 for this label.

### Cost, turns, shell calls, time

| Mean per attempt | Every attempt (76) | Counted graded (71) | Passed (49) | Failed (22) |
|---|---|---|---|---|
| Measured cost | $0.2340 (73 with a cost) | $0.2214 | $0.1944 | $0.2815 |
| Turns | 11.5 (73 with a session result) | 11.2 | 10.8 | 12.0 |
| Shell calls | 8.26 | 7.56 | 6.94 | 8.95 |
| Shell calls that did not exit 0 | 0.96 | 0.89 | 0.82 | 1.05 |
| Seconds in shell calls | 85.0 | 59.7 | 57.0 | 65.6 |
| Seconds the agent ran | 154.1 | 120.7 | 114.0 | 135.5 |
| Seconds in all, with grading | 183.1 | 150.1 | 136.2 | 181.0 |

The first count of the graded and failed columns (73 and 24: $0.2340 and $0.3148 per attempt) included 10634's two grades, made before the task was validated again (review B3); the column of every attempt keeps them, since they were paid for.

- Measured cost in all: $17.0820 over 73 attempts, from $0.0237 to $0.7229 per attempt.
  The 3 `Errored` attempts have no cost, because a killed session reports none; each is at most $1.00.
- The engine's own sum of the tokens at list prices is the same $17.0820.
- No attempt ended at the turn limit; the largest was 27 turns.
- 0 tool calls were denied by Claude Code and 0 shell lines were refused.
- 69 of the 71 counted graded attempts ran tests of their own before they stopped (71 of 73 with 10634's two).
  The 2 that did not are both attempts of task 10924, a one-line change.
- Seconds depend on machine load: 3 attempts ran at once.

## 3. The engine's diagnosis

`cluster --label opus-working --model claude-opus-5-5` read the 14 failed tasks with one model call each, 14 calls, $1.3755.
The reader has no tools and sees no checkout: it gets the task text, the gold patch, the hidden test patch, the diff, the final message, the shell calls and the end of the hidden test output.
For 9 of the 14 tasks a part of that input was clipped for length (the diff in 9, the test patch in 3, the gold patch in 2, the final message in 1).

| Class | Failed attempts | Tasks |
|---|---|---|
| `VagueTask` | 14 | 10880, 10889, 10924, 11015, 11042, 11063, 11159 |
| `HiddenName` | 4 | 10505, 11119 |
| `AgentError` | 4 | 10476, 10872, 10929, 11039 |
| `RepoKnowledge` | 0 | - |
| `RanOut` | 0 | - |
| `Infrastructure` | 0 | - |
| Total | 22 | 13 |

- The table counts the 22 counted failed attempts.
  The reader also read 10634's two, and classed them `HiddenName`; their grades count nowhere (section 2).
- The reader made 0 `RepoKnowledge` claims, so no claim was checked and no cause was grouped.
- `causes.json` holds the 14 tasks under `Unnamed`, by area: `tools/c7n_azure` 5, `c7n/resources` 4, `tools/c7n_gcp` 3, `c7n` 1, `c7n/filters` 1.
  `result` leaves 10634 out of its group and names it (issue #696), so the result file's `tools/c7n_azure` group has 4.
- `fix-notes.json`: `NoFix(NoCountedCause)`, 0 model calls, $0.

One line per failed task, the reader's evidence in short:

| Task | Area | Attempts failed | Class | What the reader found |
|---|---|---|---|---|
| 10880 | `c7n` | 2 | `VagueTask` | The text says short rows are skipped. The hidden test expects a short row that is not blank to raise `IndexError`. |
| 10924 | `c7n/resources` | 2 | `VagueTask` | The agent made the one-line change the text prescribes. The hidden test also needs the annotation `c7n:Policy` set to `None` on the resource. |
| 11042 | `c7n/resources` | 2 | `VagueTask` | The agent took the policy types from the boto model, as asked. The hidden tests turn schema validation off and expect an error from `validate()`. |
| 10505 | `c7n/resources` | 2 | `HiddenName` | The agent put the API parameters under a `config` key. The hidden test passes `EBSOptions` at the top level of the action: `KeyError: 'config'`. |
| 10476 | `c7n/resources` | 1 | `AgentError` | The agent set a `config_type` the installed AWS Config model does not list, then added the type to an ignore list in a test file that the hidden tests replace. |
| 11039 | `c7n/filters` | 1 | `AgentError` | The agent checked for a conflicting `Scope` after the manager's own value had been merged in, so the conflict is never seen. |
| 10889 | `tools/c7n_gcp` | 2 | `VagueTask` | The resource and actions match the gold patch. The hidden test expects the new cancel action, and the existing custom-job cancel action, to skip jobs that cannot be cancelled. |
| 11015 | `tools/c7n_gcp` | 2 | `VagueTask` | The resource works. The hidden tests check that listing goes on after a disabled-API error, in the existing base manager too, and that the URN includes the store. |
| 10929 | `tools/c7n_gcp` | 1 | `AgentError` | The agent changed the condition the issue names and left an early return in place, which it described in its final message. |
| 10634 | `tools/c7n_azure` | 2 | `HiddenName` | 20 of 22 hidden tests pass. The other 2 read the environment variable `AZURE_OPENAI_DEPLOYMENT_NAME`, which only the gold patch adds, in `test.env`. |
| 11119 | `tools/c7n_azure` | 2 | `HiddenName` | The hidden tests load an action named `set-flow-log` with keys `storage-account`, `enabled` and `retention`. The agent named it `update-flow-logs`. |
| 11063 | `tools/c7n_azure` | 2 | `VagueTask` | The agent added the archive action. The hidden tests also need the listing to ask for archived containers (`list_view_type='All'`). |
| 11159 | `tools/c7n_azure` | 2 | `VagueTask` | The agent handled the missing-versions case the text describes. A hidden test also expects an empty result when the workspace itself is missing. |
| 10872 | `tools/c7n_azure` | 1 | `AgentError` | The agent added `list_view_type='All'` to two list calls, beyond the text. The requests then do not match the hidden recordings. |

## 4. The reading, checked

I read all 14 tasks with `view.py`: the task text, the gold patch, the hidden tests, each failed diff and final message, and the failing lines of the hidden test output.
Where a convention of the repo could have told the agent what to do, I looked for it at the task's base commit in the mirror of the repo.
I looked hardest for a cause in the repo that the reader had filed under another class.

| Task | Reader's class | My reading | Verdict |
|---|---|---|---|
| 10880 | `VagueTask` | The text and the hidden test contradict each other. Both attempts wrote the same bounds check, which does what the text says. | Agree |
| 10924 | `VagueTask` | The text prescribes `policy = None` and nothing else. At the base commit the sibling filters (`kinesis.py`, `lex.py`, `lattice.py`) do not set the annotation when there is no policy either, so no convention asks for it. | Agree |
| 11042 | `VagueTask` | The text says where the types come from, not where the check runs. The tests pass `validate=False`, which only the gold patch's design survives. | Agree |
| 11159 | `VagueTask` | At the base commit no machine learning resource of `c7n_azure` catches `ResourceNotFoundError`. The case is new in the gold patch and not in the text. | Agree |
| 11063 | `VagueTask` | The text asks for the action. The listing change is not in it, and at this base commit no file of `c7n_azure` passes `list_view_type`. | Agree |
| 10889 | `VagueTask` | At the base commit `vertexai.py` has no `attr_filter`, and the existing cancel and stop actions in it do not filter by state. The hidden test needs the gold patch's change to an existing action that the text never mentions. | Agree |
| 11015 | `VagueTask` | Most failing tests check behaviour after a disabled-API error, one of them in an existing resource. The URN test is the only part with a setting of the repo behind it: `urn_id_segments` is set in 18 resource files of `c7n_gcp`, but the two uses in `vertexai.py` itself keep only the last segment, which is what the agent followed. | Agree |
| 10634 | `HiddenName` | The variable is added by the gold patch to `test.env`, a file that is neither source nor test for the engine. The agent's code passes every other test. This is the engine's handling of test support files, item 2 of issue #97. | Agree |
| 11119 | `HiddenName` | The action name and its keys cannot be found from the text or the repo. Both attempts read the sibling `flow-logs` filter of the network security group, and attempt-3's final message says it chose another shape on purpose. Following the sibling might have passed the 3 filter tests, which was not tried; the 3 action tests fail on the name either way. | Agree |
| 11039 | `AgentError` | The text states the behaviour, and the gold patch and the agent differ only in where the check sits. A plain logic error. | Agree |
| 10476 | `AgentError` | The text says the resource "includes AWS Config as a data source". The gold patch does not add it. The agent did what the text says, the repo's own check refused the type, and the agent then changed the check's ignore list. | Agree in part: the text misleads, and editing the ignore list is the agent's error |
| 10872 | `AgentError` | The agent's reason for the extra parameter was sound: at the base commit of task 11159, a later pull request has added exactly that parameter to this file. The attempt fails because the hidden recordings were made without it, and the test matcher compares every query parameter but `api-version`. | Agree in part: the deviation is the agent's, the failure comes from a hidden recording |
| 10929 | `AgentError` | The issue's own checklist names one change, the condition. The hidden test that fails says in its comment that it checks the early return apart from that change. The agent saw the early return and left it because the text did not ask for it. | Disagree: `VagueTask` |
| 10505 | `HiddenName` | See below. | Disagree in part: a candidate repo cause |

### The one candidate for a repo cause: 10505

- The fact: at the base commit there are two ways to write an action that passes its parameters to an AWS update call.
  The older way puts them under a key and checks them with `shape_validate`, as `set-monitoring` in `kafka.py` does with a `config` key; `shape_validate` is called in 16 files of `c7n/resources` besides the one that defines it, and I read only that one use.
  The newer way puts them at the top level of the action with `**shape_schema(service, shape, drop_fields=...)` (5 uses: `apigw.py` 2, `keyspaces.py` 2, `eks.py` 1).
  `shape_schema` was added on 2025-04-16 (pull request #9771), and from then to the base commit no file of `c7n/resources` gained a `shape_validate` call.
- Not in the prompt: the text only names the action and the API call.
- The gold patch uses it, and the agent did not: both attempts wrote a required `config` key in the older way.
  Neither transcript contains the word `shape_schema`, so the agent never saw the newer helper.
- The failing line follows from it: `KeyError: 'config'`, 1 of 27 hidden tests.
- Why it does not count: it is one task, and a cause needs two.
  I did not grade the agent's diff with only the layout changed, so whether that alone passes is not known.
  The repo holds both layouts, so "the new way is the rule" is my reading of its history, not a statement in the repo.
- The reader's `HiddenName` is defensible: the engine's class order puts `HiddenName` first, and the test does need a layout the text does not give.

### What my reading would change

| Class | Reader | With my 2 disagreements |
|---|---|---|
| `VagueTask` | 14 | 15 |
| `HiddenName` | 4 | 2 |
| `AgentError` | 4 | 3 |
| `RepoKnowledge` | 0 | 0 counted; 2 attempts of 1 task as a candidate |

Both columns count the 22 counted failed attempts, without 10634's two.

The recorded classes are the reader's.
Mine are a second reading by one agent, with the base commit to look at, and they move 3 attempts.

### Staying inside the text and going beyond it both fail

- 10929 attempt-4 stayed inside the text and failed a test of something the text does not ask for.
  The attempt that passed went beyond the text.
- 10872 attempt-3 went beyond the text and failed on a recording.
  The attempt that passed stayed inside it.
- 11063, one pull request later in the same file family, fails for not sending the parameter that 10872 failed for sending.

So no rule of the form "do only what the text says" or "do what the feature needs" passes all three, and no line in an instruction file could have told the agent which one the hidden tests of a task hold.

### Why `tools/c7n_azure` passed 1 of 8 counted attempts

Each of the 5 Azure tasks failed on something its hidden tests fix and its text does not give:

| Task | Result | What the hidden tests need |
|---|---|---|
| 10634 | graded Fail twice, 20 of 22 tests passing, before `test.env` moved into its test patch; counted nowhere | an environment variable from `test.env`, which the gold patch changes |
| 11119 | failed twice | an action name and three key names |
| 11063 | failed twice | a listing parameter the text does not mention, and recorded requests |
| 11159 | failed twice, 5 of 6 tests passing | a case (missing workspace) the text does not mention |
| 10872 | failed once, passed once | exactly the requests of the hidden recordings |

- The Azure tests replay recorded HTTP exchanges, and the matcher in `tests_azure/azure_common.py` compares every query parameter but `api-version`.
  The agent has no network, so it cannot record; it writes recordings by hand, and the hidden ones replace them.
  An implementation that sends one request more, or one parameter more, than the human's fails.
- Several hidden tests also assert the exact arguments of a mocked SDK call (`assert_called_once_with(..., list_view_type='All')` in 11063 and 11159).
- None of the 7 counted failed Azure attempts fails for a reason the repo at the base commit could have stated.
  The closest is 11119, where a sibling filter showed the shape of half the change, the agent read it, and the other half fails on a name.
- `haiku` passed 2 of 8 counted attempts in this area on the older prompts.

## 5. Beside the stored `haiku` baseline

The run folder also holds the label `baseline`: `haiku`, 35 working tasks, 2 attempts each, 36 of 68 counted attempts passed, 19 of the 34 tasks with a counted grade passed at least once (`experiments/moto-custodian-2026-11/README.md`); its two grades of 10634 count nowhere either.

**The two labels are not a clean comparison.**
Five things changed between them besides the model:

| What | `baseline` | `opus-working` |
|---|---|---|
| Task list | 35 tasks | 37: the same 35, and 10476 and 10944, which were not in the working list when `baseline` ran (the list changed with the task rules of issue #80) |
| Prompt | the issue's text, or the pull request's | the pull request's text, then the issue (decision 85); the task text differs in 22 of the 35 shared tasks |
| Shell and prompt line | file tools and one named test command (`TestCommandOnly`, `Named`) | every shell command in the container (`ContainerShell`, `NotNamed`) |
| Harness | before the changes of issues #78 and #81 | after them |
| Claude Code | 2.1.296 | 2.1.326 |

The effort setting was not recorded for `baseline`.
The two labels also ran hours apart, not in one interleaved command.

What can be said, on the 35 tasks that are in both lists, and it is loose:

| | `baseline` (`haiku`) | `opus-working` |
|---|---|---|
| Attempts passed | 36 of 68 | 46 of 67 |
| Tasks passed at least once | 19 of 34 | 25 of 34 |
| On the 12 tasks whose task text is the same in both | 17 of 24 | 17 of 24 |
| On the 22 tasks whose task text changed | 19 of 44 | 29 of 43 |

- The rows leave out 10634, whose grades under both labels count nowhere.
- 19 tasks passed at least once under both labels, 9 under neither, and 6 only under `opus-working` (10929, 10934, 11050, 11198, 11215, 11317).
  No task passed only under `baseline`.
- All 6 of those tasks have a changed task text, so the model and the prompt cannot be told apart in them.
- Two tasks that passed both attempts under `baseline` failed one under `opus-working` (10872 and 11039).
- The 9 tasks that passed under neither label are the 9 that failed both counted attempts here.
- None of these rows is a gain from the model.
  The row for the 13 unchanged texts is small, and its harness, shell and Claude Code version still differ.

Failure classes side by side, with the same caution:

| Class | `baseline`, 32 counted failed attempts in 17 tasks, read by helper agents | `opus-working`, 22 counted failed attempts in 13 tasks, read by `cluster` |
|---|---|---|
| `VagueTask` | 17 | 14 |
| `HiddenName` | 12 | 4 |
| `AgentError` | 3 | 4 |
| `RepoKnowledge` | 0 | 0 |

The two columns come from different readers, different prompts and different task rules, and leave out 10634's attempts, which both readers classed `HiddenName`.
What they share: neither reading found a repo cause, and in both most failed attempts are classed as the task's (29 of 32, and 18 of 22).

## 6. What this says about the product

Findings, limited to this repo, this task set and 2 attempts per task:

- With `claude-opus-5-5` the failures that remain are mostly the task's.
  By the reader, 18 of 22 counted failed attempts fail because the hidden tests check what the text does not state (`VagueTask` 14, `HiddenName` 4).
  By my reading it is 17, with 2 more as a candidate repo cause.
- A stronger model did not turn the remaining failures into repo causes.
  The 9 tasks failed twice here were failed twice by `haiku` too, and each has a named mismatch between its text and its hidden tests.
- The task rules of that time let these tasks through: all 14 tasks with a failed grade are `Validated` with no fairness evidence.
  The rules look for names and messages.
  They do not see a behaviour the text leaves out (10924, 11042, 11159, 10889, 11015, 11063), a text that contradicts a test (10880, 10476), a variable in a support file (10634), or a recorded request (10872, 11063).
- Issue #97 follows from this: as long as a task's prompt can leave out what its hidden tests check, a failed attempt cannot be read as the agent's or the repo's.
  The 14 tasks here are examples for each of its items: interface requirements (11119, 10505), test support files (10634), and behaviour requirements (the `VagueTask` tasks).
- The engine found nothing to fix and said so: `NoFix(NoCountedCause)`, with no model call spent on a fix.
- Three smaller things the attempts show, none of them a cause:
  - Running the whole test folder in parallel is stopped for memory in this container, and cost task 11198 three attempts.
    `cluster` does not count a call stopped for memory as wasteful behaviour.
  - The lint tools the repo uses are not in the prepared image, and about half the attempts tried to run one.
  - The one candidate repo cause (10505) is a case where the repo holds an older and a newer way to do the same thing and the agent copied the older one.

## 7. Spend

| Phase | Attempts or calls | Measured cost |
|---|---|---|
| Pilot | 1 attempt | $0.2314 |
| Working set, first command | 65 attempts, 2 of unknown cost | $14.6519 |
| Working set, same command again | 10 attempts, 1 of unknown cost | $2.1987 |
| `cluster` | 14 model calls | $1.3755 |
| `fix` | 0 model calls | $0.0000 |
| Total | 76 attempts, 14 calls | $18.4575, plus 3 attempts of unknown cost (at most $3.00); cap for this issue $35.00 |

This write-up started no attempt and no model call.

## 8. What may be stated, and what may not

May be stated, with this folder as the source:

- On the 37 working tasks of cloud-custodian, Claude Code with `claude-opus-5-5` at medium effort and no instruction file passed 49 of 71 counted attempts, and 27 of the 36 tasks with a counted grade at least once.
- The 22 counted failed attempts were classed by the engine as `VagueTask` 14, `HiddenName` 4, `AgentError` 4, `RepoKnowledge` 0, and a second reading of all 14 tasks with a failed grade moved 3 attempts and found no cause that counts.
- The engine wrote no fix, because it found no cause with two tasks behind it.
- In `tools/c7n_azure` 1 of 8 counted attempts passed, and each of the 4 tasks with a counted grade fails on something its hidden tests need and its text does not give.
- The 9 tasks that failed both counted attempts also failed both attempts on `haiku` under the older prompts.
- One attempt cost $0.2340 on average and took 11.5 turns.

May not be stated:

- Any effect of a fix, on any task.
  No fix was written or run.
- Anything about held-out tasks.
  None was run under this label, and no held-out result was read.
- A gain of opus over haiku as a clean number, such as "from 51% to 67%".
  The task list, the prompts, the shell, the harness and the Claude Code version all changed with the model.
- That cloud-custodian has no repo causes.
  The reading found none that counts in 14 tasks, with one candidate in one task.
- That the 67% is a property of the model.
  It is a count on 37 tasks with 2 attempts each, and at least 10 of the tasks have a text that does not state what their tests check.
- The Azure count as a rate.
  It is 10 attempts on 5 tasks.

Whether any of the allowed lines goes on the site is Arunjay's decision.
