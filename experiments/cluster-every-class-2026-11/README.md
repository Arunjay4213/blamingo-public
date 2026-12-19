# `cluster` with every class judged on its own, cloud-custodian `opus-working`, 2026-11-17

Issue #160, item 1.
No agent ran.
Model calls only: `claude-opus-5-5` as the reader, cap $3.00 for the item.

## What changed in the classifier

| | Before (decision 59) | Now (decision 149) |
|---|---|---|
| Classes per failed attempt | one: the first that applies in the order `Infrastructure`, `HiddenName`, `RanOut`, `VagueTask`, `RepoKnowledge`, `AgentError` | a yes or no with evidence for each of the six, judged on its own |
| `RepoKnowledge` | only when the task text is clear and the tests are fair | whenever a fact of the repo at the base commit would have prevented the failure, also when the text is vague or a name is hidden |
| What the reader sees | text only, no tools | the same text, and Read, Grep and Glob in a sealed checkout of the base commit |
| Claim checks | six mechanical checks, then a judged check (`RequirementInPrompt`) that turned a claim into `VagueTask` when the text did not state the tested behaviour | the same six mechanical checks; the judged check is gone. A failed check makes the `RepoKnowledge` verdict `Disproved` and changes no other verdict |
| Overlaps | resolved by the order | reported |
| A cause counts | with 2 tasks | with 2 tasks |

## Known-answer check first

`tests/synthetic_run.py` makes a run with a planted cause: two tasks fail because a new resource must be listed in `app/resources/resource_map.py`.
`cluster --max-cost 0.30` with `claude-sonnet-5-5`: `Completed`, 2 claims verified, `cause-1 Counted, 2 tasks` (101 and 102), $0.0568.
The planted cause is still found.

## The run

Scratch copy of `~/blamingo-runs/cloud-custodian__cloud-custodian/v1` (tasks, `run.json`, `attempts/`, `mirror.git`) in `~/blamingo-runs/scratch160/`.
The stored run was only read; its `cluster.json` (class order, sha256 `1eb57227...e677`) is the "before".
Command: `cluster --label opus-working --model claude-opus-5-5 --max-cost 2.90 --jobs 3`.
Result: `Completed`, 14 failed tasks, 24 failed attempts, 14 calls, $1.8301.
Its whole `cluster.json` is in this folder: `cloud-custodian-opus-working.cluster.json`.

| Class | Attempts the model says | Attempts after the checks | Attempts it is the only class of | Tasks | Before: attempts |
|---|---|---|---|---|---|
| `RepoKnowledge` | 2 | 2 | 0 | 1 | 0 |
| `HiddenName` | 6 | 6 | 0 | 3 | 6 |
| `VagueTask` | 17 | 17 | 12 | 9 | 14 |
| `AgentError` | 6 | 6 | 3 | 5 | 4 |
| `RanOut` | 0 | 0 | 0 | 0 | 0 |
| `Infrastructure` | 2 | 2 | 2 | 1 | 0 |

Attempts by the set of classes that apply: `VagueTask` 12, `AgentError` 3, `HiddenName+VagueTask` 2, `Infrastructure` 2, `HiddenName+VagueTask+AgentError` 2, `RepoKnowledge+HiddenName` 2, `VagueTask+AgentError` 1.
7 of 24 attempts have more than one class.
As the engine counts now, 10634's two attempts are in no count: their grades were made before the `recheck` of 2026-11-17 19:04 moved `test.env` into the task's test patch (review B3).
Without them it is 22 failed attempts in 13 tasks, `Infrastructure` 0 (before: `HiddenName` 4), and 7 of 22 attempts have more than one class.

Per attempt, where the answer changed:

| Task | Attempts | Before | Now |
|---|---|---|---|
| 10505 | 3, 4 | `HiddenName` | `RepoKnowledge+HiddenName`, claim verified |
| 10634 | 3, 4 | `HiddenName` | `Infrastructure` |
| 11015 | 3, 4 | `VagueTask` | `HiddenName+VagueTask` |
| 11119 | 3, 4 | `HiddenName` | `HiddenName+VagueTask+AgentError` |
| 10476 | 1 | `AgentError` | `VagueTask+AgentError` |

The other 15 attempts got the same one class as before.

### 10505

The claim, verified by all six checks: `c7n/resources/aws.py` holds `def shape_schema(service, shape_name, drop_fields=()):`, and "passthrough update actions in c7n build their schema with `shape_schema(service, RequestShape, drop_fields=(id_field))`, which puts the API request parameters directly at the action's top level instead of under a wrapper key".
The reader's evidence names the repo's existing update actions (apigw, keyspaces) that do this; the agent put the parameters under a `config` key, and the hidden test fails with `KeyError: 'config'`.
`HiddenName` also applies: the task text does not say where the parameters go.
This is the case the issue named, and the class order had filed it under `HiddenName` alone.

### Causes

One cause, `NotCounted`: 10505 alone stands behind it, and a cause needs 2 tasks.
So `causes.json` names no cause, and `fix` would end `NoFix(NoCountedCause)`, as before.
On this label the count of repo causes is still 0, now with the order removed; one task has a verified repo fact.

## What this cannot show

- One reading per task by one model. No second reader, and no human read of the 24 verdicts here; the verdicts other than `RepoKnowledge` are the model's own and no engine check reads them.
- The reader used its tools in 4 of 14 calls (10634, 10924, 10505, 11159: cache reads beyond the fixed system prompt); the other 10 answered from the text alone.
- 10634 as `Infrastructure`: the reader says the tests need `AZURE_OPENAI_DEPLOYMENT_NAME`, which the grading environment does not set. The earlier write-up (`experiments/cloud-custodian-opus-2026-11/`) names 10634 a test support file case. Which one holds was not checked here.
- 14 failed tasks of one label on one repo. zarr-python and MadHacks were not run again.

## Spend

| Step | Calls | Cost |
|---|---|---|
| Synthetic known-answer check, `claude-sonnet-5-5` | 5 | $0.0568 |
| cloud-custodian copy, `claude-opus-5-5` | 14 | $1.8301 |
| Total | 19 | $1.8869 of the $3.00 cap |
