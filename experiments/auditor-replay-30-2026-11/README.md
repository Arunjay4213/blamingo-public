# The auditor's replay of 30 tickets with stored attempts

Issue #342. The plan, the tasks, the pilot's conditions and what is expected were written there before any call.
The run is on hold since 2026-11-24, after its pilot: Arunjay asked for the parts that have never met a real task to be built first (issue #344).
Nothing here is a rate: the pilot is three tickets.

## Setup

`blamingo-auditor replay-cases` with `claude-opus-5-5` on Foundry at effort high, `--runner container` in each task's own image, the stand-in for the person reading what people wrote on the pull request, `--seal-runs 2`, `--max-edits 60`, a cap of $45 over the whole replay.
Trees and images were prepared by the engine's session under `/var/tmp/auditor-replay-30/` on a Linux VM (base, gold without the team's tests, and one tree per graded attempt).
`tree_outputs.py` writes pytest's output per tree afterwards, for a reader; it calls no model.

## The pilot of three, twice

The three tasks were drawn with `random.Random(20261125).sample` over the tasks sorted by id: `getsentry__sentry-python-6692`, `tox-dev__tox-4345`, `tox-dev__tox-4377`.

| | Pilot 1, main 93e7a06 | Pilot 2, main b19e039 |
|---|---|---|
| Suites | 1 sealable at once, 2 after their rewrite | 3 sealable at once |
| The merged change does not pass | 10 of 22 tests, on 2 of 3 tasks | 8 of 17 tests, on 1 of 3 tasks |
| Attempts: the team's tests against the sealed verdict | Passed and Passed 4, Failed and Failed 1 | Passed and Passed 4, Failed and Failed 1 |
| Deliberate edits not noticed | 0 of 3, on 1 task | 1 of 4, on 2 tasks |
| Calls and cost | 26, $3.41 | 23, $2.65 |

Records: `pilot-1/` and `pilot-2/`, each with every case's `case.json`, `calls.jsonl` (every prompt and reply), `outputs/` and `team_change.diff`, the report as printed, and the independent reader's `reader.json`.

### What the first reader found

1. **A fault of the setup.** A program under `/tmp` could not run in the container: Docker mounts a tmpfs noexec, the engine mounts it exec, and `runner.ContainerRunner` did not. On `tox-dev__tox-4345` two guards failed before the change for that reason and the suite was written again around it. Fixed in PR #343.
2. **The stand-in settled a question from text a review had overturned.** On `getsentry__sentry-python-6692` the pull request's opening text describes a first version; the merged change is narrower, and three tests written for the first version fail on it. The stand-in's prompt now says a later text overrides an earlier one (PR #343).
3. **Tests tied to a helper whose signature the team changed.** On `tox-dev__tox-4377` every test calls `create_session_view` with three arguments and the merged change requires a fourth, so all fail with one `TypeError`. A fault of the suite, not of the setup.

The setup changed, so the three were run again, as the plan says.

### What the second reader found

No fault of the setup: every outcome matches pytest's output, every tree holds what it is said to hold, every verdict follows from its tests.
For the 27 tickets still to run:

4. **The pilot holds no attempt that tells the two judges apart.** Four attempts pass both and one fails both, and that one fails for the same `TypeError` as the merged change. The known-effect check of decision 114 is not met by these three tasks.
5. **The agents that made the attempts were shown the pull request's text, and the test writer was not.** Where that text gives a changed signature or a new name, the sealed suite fails the merged change and every attempt that follows it. A task whose merged change fails must not be counted as agreement on its attempts, and an error at the call into the project is to be told from a failed assertion.
6. **Some tests accept any exception**, so a deliberate edit that makes the code raise `NameError` went unnoticed.
7. **On `getsentry__sentry-python-6692` all three attempts do what a reviewer turned down**, and neither the team's tests nor the sealed tests see it.

## Against the pilot's conditions

| Condition (issue #342) | Pilot 1 | Pilot 2 |
|---|---|---|
| 1. Every case ends in a named state, no traceback | Met | Met |
| 2. No case stopped by the setup | Met | Met |
| 3. An independent reader finds no fault of the setup | Not met: the tmpfs | Met |
| 4. The cost per case is measured and 30 fit the cap | Met: $1.14 a case | Met: $0.88 a case |

## Cost

$6.06 for the two pilots, on top of the $24.70 of #328.

## Before the run goes on

Points 4, 5 and 6 above are to be dealt with first: record for each failing test whether it is an error at the call into the project or a failed assertion, count a task whose merged change fails apart, and add to the reading packs each attempt's change.
