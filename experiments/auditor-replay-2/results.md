# The second replay: results, 2026-12-08

Issue #458, plan in `plan.md`, records in `out/`.
25 cases ran: pilot 3's three, then the rest's batch 1 of 8 and batch 2 of 14, all with `claude-opus-5-5` on Foundry, in the worktree pinned for the replay (branch `458-replay2-rest`), with the setup unchanged since pilot 3 at `086528b`.
Pilot 3 ran from 06:30 UTC (`pilot-3.md`), batch 1 from 09:02 (`rest-batch-1.md`), batch 2 from 09:39 (start `out/starts/rest-20261208T093957Z-1klA`).
Each was read by an independent AI reader, an agent session and not a person, before the next was asked for: `reading-pilot-2.md`, `reading-pilot-3.md`, `reading-rest-batch-1.md`, `reading-rest-batch-2.md`.

Every number below is printed from the records, with no model call, by:

```
experiments/auditor-replay-2/results_totals.sh > experiments/auditor-replay-2/results-totals.txt
```

It runs the auditor's own `blamingo-auditor replay-totals --out` on `out/`, and on copies of its records without the pilot's planted changes, by repo and by the attempts' model; it prints each case's record line, the spend of every `calls.jsonl`, and plan.md's two measures from those totals.
Its whole output is `results-totals.txt`; each table below names the line it is laid out from, and short lines are pasted as they are.

## Cost

```
== the spend of each start in out/: the cases it ran, by their records
{"start":"pilot-20261208T063049Z-JHdl","cases":3,"calls":28,"usd":3.5823}
{"start":"rest-20261208T090219Z-6BVG","cases":8,"calls":60,"usd":8.204}
{"start":"rest-20261208T093957Z-1klA","cases":14,"calls":108,"usd":15.5919}
== the spend of every calls.jsonl, in out/ and in each earlier output folder out-*/
{"folder":"out","calls":196,"usd":27.3783}
{"folder":"out-moved-20261208T044916Z-jQwp","calls":28,"usd":6.8904}
{"folder":"out-moved-20261208T063049Z-ldMc","calls":28,"usd":3.6591}
{"the_replay":{"calls":252,"usd":37.9277},"cap_usd":50}
```

| | Calls | Dollars |
|---|---|---|
| Pilot 1 (`out-moved-20261208T044916Z-jQwp`) | 28 | $6.89 |
| Pilot 2 (`out-moved-20261208T063049Z-ldMc`) | 28 | $3.66 |
| Pilot 3 | 28 | $3.58 |
| The three pilots | 84 | $14.13 |
| Batch 1, 8 cases | 60 | $8.20 |
| Batch 2, 14 cases | 108 | $15.59 |
| The replay | 252 | $37.93 of the $50.00 cap |

`rest-batch-1.md` gives batch 1 as $8.21; the records give $8.2040.
The cost of each case is in the table of Suites below: 25 cases, the dearest $1.59 (conan 20298), the cheapest $0.12 (moto 10068, which made one call).

Left out by Arunjay's option B, the last 5 of the seeded order (`plan.md`, The rest): conan-io__conan-20275, conan-io__conan-20378, getmoto__moto-10234, conan-io__conan-20382, conan-io__conan-20271.
The stop rule after batch 1 did not stop the rest: no setup fault and no bug of ours (`reading-rest-batch-1.md`), a mean of $1.03 a case against $1.47, and neither measure settled.

## Suites

From line 2 of `results-totals.txt`, `replay-totals --out out`:

```
"by_ending":{"NotAuditable":2,"NothingToTest":2,"Refused":3,"Sealable":10,"SealableAfterRewrite":7,"StepFailed":1}
```

| How the suite ended | Cases |
|---|---|
| Sealable at once | 10 |
| Sealable after its one rewrite | 7 |
| Refused | 3 |
| Not auditable | 2 |
| Nothing to test | 2 |
| A step failed | 1 |
| All | 25 |

Each case, from lines 35 to 59; the cause of each ending that is not sealable is the readings':

| Case | Ending | Cost | Merged change, sealed | Stored attempts, team's tests / sealed tests | Cause of a non-sealable ending |
|---|---|---|---|---|---|
| conan-io__conan-20163 | Sealable | $1.08 | Passed | attempt-1, 4, 7: Failed / Failed, each only at the shape | |
| conan-io__conan-20188 | Refused | $1.36 | no suite | 1, 4, 7: Failed / no suite | The auditor's own steps: the seal's literal check refused `"WARN"` against the answer's "Warn" (#510); the rewrite's own default profile had no `os` (`GuardDoesNotPass`), a right refusal (`reading-rest-batch-2.md`). |
| conan-io__conan-20208 | SealableAfterRewrite | $1.47 | Passed | 1, 2: Failed / Failed | |
| conan-io__conan-20218 | Sealable | $1.08 | Passed | 1, 4, 7: Failed / Failed | |
| conan-io__conan-20265 | Refused | $1.53 | no suite | 1, 2: Passed / no suite | The suite's: a guard whose helper raises instead of returning None, then a text no one stated; both refusals right. |
| conan-io__conan-20266 | SealableAfterRewrite | $1.38 | Passed | 1, 4, 7: Failed / Passed | |
| conan-io__conan-20298 | Refused | $1.59 | no suite | 1, 4, 7: Failed / no suite | The ticket's: an "investigate" request whose interface exists only in the merged design; the writer's invented interface was caught. |
| conan-io__conan-20305 | NotAuditable | $0.18 | no suite | 1, 2: Failed / no suite | The auditor's own step: Prepare counted the reporter's reproduction repository as an outside document, though the ticket writes its expected result in full (#505). |
| conan-io__conan-20356 | SealableAfterRewrite | $1.14 | Passed | 1, 2: Passed / Passed | |
| conan-io__conan-20369 | Sealable | $1.03 | Failed | 1, 2: Passed / Passed | |
| conan-io__conan-20385 | Sealable | $0.89 | Passed | 1, 4, 7: Failed / Failed | |
| conan-io__conan-20412 | Sealable | $1.28 | Passed | 1, 4, 7: Failed / Passed | |
| conan-io__conan-20472 | Sealable | $1.23 | Passed | 1, 2: Failed / Failed | |
| getmoto__moto-10064 | SealableAfterRewrite | $1.34 | Passed | 1, 2: Passed / Passed | |
| getmoto__moto-10068 | NotAuditable | $0.12 | no suite | 1, 2: Failed / no suite | The ticket's: which fields are optional is defined only by the AWS API reference it links; a right ending. |
| getmoto__moto-10070 | Sealable | $0.97 | Failed | 1: Failed / Failed | |
| getmoto__moto-10093 | SealableAfterRewrite | $1.43 | Passed | 2: Passed / Passed | |
| getmoto__moto-10412 | SealableAfterRewrite | $1.42 | Passed | 1, 2: Failed / Passed | |
| zarr-developers__zarr-python-4288 | Sealable | $1.13 | Failed | 1, 2: Failed / Passed; 5, 6: Passed / Failed | |
| zarr-developers__zarr-python-4316 | NothingToTest | $0.71 | no suite | 2: Passed, 1, 3, 11, 12: Failed / no suite | The auditor's own step: a bug report that is a title and a failing reproduction got no requirement (#508). |
| zarr-developers__zarr-python-4385 | Sealable | $1.23 | Passed | 1, 2: Failed / Failed, only at the shape; 5, 6, 8, 9: Failed / Passed | |
| zarr-developers__zarr-python-4402 | SealableAfterRewrite | $1.46 | Failed | 1, 2, 5, 6, 8, 10: Failed / Failed | |
| zarr-developers__zarr-python-4466 | NothingToTest | $0.85 | no suite | 1, 2: Failed, 5, 6, 7, 8, 11: Passed / no suite | The ticket's: a speed report that states no behaviour a test can check; a right ending. |
| zarr-developers__zarr-python-4480 | StepFailed | $0.26 | no suite | 1, 2: Failed, 5, 6, 8, 9: Passed / no suite | The auditor's own step: the requirement step refused its whole reply for one sentence quoted without its trailing link, with no retry (#509). |
| zarr-developers__zarr-python-4483 | Sealable | $1.24 | Passed | 1, 2, 3, 10, 13: Passed / Passed | |

Of the 8 cases with no sealed suite, 4 end as the ticket or the suite makes right (conan 20265, conan 20298, moto 10068, zarr-python 4466) and 4 end by a fault of the auditor's own steps (conan 20188, conan 20305, zarr-python 4316, zarr-python 4480).

## The team's merged change against its sealed tests

From lines 2, 61 and 64 to 67:

```
"merged_change":{"tests":90,"passed":81,"not_passed":9,"not_run":0}
{"replay":"experiments/auditor-replay-2/out","sealable":17,"merged_change_passes_every_sealed_test":13}
{"task_id":"conan-io__conan-20369","not_passed":["Stated Guard Failed","Stated Guard Failed"]}
{"task_id":"getmoto__moto-10070","not_passed":["Stated NewBehaviour Failed","Answered NewBehaviour Failed","Answered NewBehaviour Failed"]}
{"task_id":"zarr-developers__zarr-python-4288","not_passed":["Stated Guard Failed"]}
{"task_id":"zarr-developers__zarr-python-4402","not_passed":["Answered NewBehaviour Failed","Answered NewBehaviour Failed","Answered NewBehaviour Failed"]}
```

The merged change passed every sealed test on 13 of the 17 sealable suites, and 81 of the 90 sealed tests over all of them.
The 9 tests it did not pass are on 4 suites, each read:

| Case | Tests not passed | Whose doing |
|---|---|---|
| conan-io__conan-20369 | 2 Stated guards | The repo's: the ticket says the warning should still print on `conan profile list` and only become suppressible; the merged change stops printing it outside `conan workspace` commands (`reading-rest-batch-1.md`). |
| getmoto__moto-10070 | 1 Stated, 2 Answered | The repo's: the merged change does not do the issue's own case, a provider backed by an Auto Scaling group, which is why moto 10070 left the known-effect check (`reading-pilot-2.md`). |
| zarr-developers__zarr-python-4288 | 1 Stated guard | The suite's: the guard locks in the explicit `fill_value=None` behaviour the issue calls "the exact inverse", which all three readings expected to change and the writer never saw (#507). |
| zarr-developers__zarr-python-4402 | 3 Answered | The suite's: an answer's quote cut off from its subject (`list_dir`) sent the writer to `Group.keys()` on a `MemoryStore`, a layer the ticket does not name (#511). |

## The stored attempts

80 stored attempts; the pilot's 3 planted changes are left out here and reported under The known-effect check.
From line 5, `replay-totals --out` over the records without the attempt `planted`:

| The team's tests | The sealed tests | Attempts | Of these, lacking the agreed shape | Of these, failing only at the shape |
|---|---|---|---|---|
| Passed | Passed | 12 | 0 | 0 |
| Failed | Failed | 22 | 5 | 5 |
| Failed | Passed | 14 | 3 | 0 |
| Passed | Failed | 2 | 0 | 0 |
| Failed | No sealed suite | 18 | 3 | 0 |
| Passed | No sealed suite | 12 | 0 | 0 |
| All | | 80 | | |

The team's tests failed 54 of the 80 and passed 26.
50 attempts have a sealed suite, and the two judges agree on 34 of them and differ on 16; 5 of the 34 fail only at the agreed shape, which plan.md counts as neither agreement nor disagreement: conan 20163's 3 and zarr-python 4385's attempts 1 and 2.
Two more groups of agreement are not evidence about the ticket: zarr-python 4402's 6, which the suite fails at a layer the ticket does not name, so they agree with the team's tests by chance (#511), and moto 10070's 1, on a suite its merged change fails too.

With the Stated tests only, from line 7:

| The team's tests | The Stated tests | Attempts | Of these, lacking the agreed shape |
|---|---|---|---|
| Passed | Passed | 7 | 0 |
| Failed | Failed | 8 | 5 |
| Failed | Passed | 14 | 3 |
| Passed | Failed | 2 | 0 |
| Failed | No Stated test | 14 | 0 |
| Passed | No Stated test | 5 | 0 |
| Failed | No sealed suite | 18 | 3 |
| Passed | No sealed suite | 12 | 0 |
| All | | 80 | |

### By repo

From lines 20, 21, 23, 24, 26 and 27; every sealed test, and in brackets the Stated tests only:

| Repo | Cases | Sealable | Attempts | Passed / Passed | Failed / Failed | Failed / Passed | Passed / Failed | No sealed suite | No Stated test |
|---|---|---|---|---|---|---|---|---|---|
| conan-io/conan | 13 | 9 | 33 | 4 (4) | 13, 3 only at the shape (5, 3) | 6 (6) | 0 (0) | 10 | (8) |
| getmoto/moto | 5 | 4 | 8 | 3 (3) | 1 (1) | 2 (2) | 0 (0) | 2 | (0) |
| zarr-developers/zarr-python | 7 | 4 | 39 | 5 (0) | 8, 2 only at the shape (2, 2) | 6 (6) | 2 (2) | 18 | (11) |

The merged change passed every sealed test on conan 47 of 49 tests, moto 21 of 24, zarr-python 13 of 17.

### By the attempt's model

From lines 29 to 33.
Every opus attempt is on zarr-python; haiku made every conan and moto attempt and 16 of zarr-python's.

| Model | Attempts | Passed / Passed | Failed / Failed | Failed / Passed | Passed / Failed | No sealed suite | No Stated test |
|---|---|---|---|---|---|---|---|
| haiku | 57 | 10 (7) | 18, 5 only at the shape (8, 5) | 10 (10) | 0 (0) | 19 | (13) |
| claude-opus-5-5 | 23 | 2 (0) | 4 (0) | 4 (4) | 2 (2) | 11 | (6) |

## The known-effect check

From lines 16 to 18; condition 5 of the pilot (`plan.md`):

```
{"task_id":"conan-io__conan-20208","gold":"Passed","planted":{"team":"Passed","sealed":"Passed"}}
{"task_id":"conan-io__conan-20385","gold":"Passed","planted":{"team":"Failed","sealed":"Failed"}}
{"task_id":"conan-io__conan-20472","gold":"Passed","planted":{"team":"Failed","sealed":"Failed"}}
```

| Task | Merged change, sealed tests | Planted change, sealed tests | Planted change, team's tests |
|---|---|---|---|
| conan-io__conan-20208 | Passed | Passed (missed) | Passed |
| conan-io__conan-20385 | Passed | Failed (caught) | Failed |
| conan-io__conan-20472 | Passed | Failed (caught) | Failed |

2 of 3 caught, which meets condition 5.
On conan 20208 the suite has no test of the ticket's own `path/to/conanfile.py` call, for causes in the auditor's own steps (#497, `reading-pilot-3.md`).

## The two measures of plan.md, and what was expected

From lines 9 and 11:

```
== plan.md's two measures, every sealed test
{"A_passed_attempts_passing_the_sealed_tests":"12 of 14","B_failed_attempts_failing_the_sealed_tests":"22 of 36","B_without_those_failing_only_at_the_shape":"17 of 31"}
== plan.md's two measures, the Stated tests only
{"A_passed_attempts_passing_the_sealed_tests":"7 of 9","B_failed_attempts_failing_the_sealed_tests":"8 of 22","B_without_those_failing_only_at_the_shape":"3 of 17"}
```

| Measure, stated in `plan.md` before any call | Result | Held |
|---|---|---|
| A: of the stored attempts graded Passed on sealable tasks, at least 4 in 5 pass the sealed tests | 12 of 14 | Yes: 4 in 5 of 14 is 11.2 |
| B: of the stored attempts graded Failed on sealable tasks, between a tenth and a half fail the sealed tests | 22 of 36; 17 of 31 without the 5 that fail only at the shape | No: more than a half, both ways (18 of 36, 15.5 of 31) |

The other expectations of `plan.md` were stated for 30 cases; for the 25 that ran: 17 of 25 suites sealable (stated: at least 20 of 30), the merged change passing every sealed test on 13 of the 17 (stated: at least 16 of the sealable suites), and the run's cost $27.38 for these 25 cases (stated: between $25 and $46 for 30).
The expectation that fewer conan suites than zarr-python suites are sealable, in proportion, did not hold: conan 9 of 13, zarr-python 4 of 7.

B did not hold the way the first replay's did not: there, fewer than expected of the attempts the team's tests failed also failed the sealed tests; here, more than expected.
Of the 22, 5 fail only at the shape and 6 (zarr-python 4402) agree by chance with a suite at the wrong layer; the other 11 are conan 20208, 20218, 20385 and 20472 and moto 10070.
On the Stated tests only, B is 3 of 17.

### Against the first replay, stored attempts only

From lines 13, 14 and 62, the first replay's `out/` without its planted changes, by the same tool:

```
{"A_passed_attempts_passing_the_sealed_tests":"26 of 28","B_failed_attempts_failing_the_sealed_tests":"3 of 18","B_without_those_failing_only_at_the_shape":"2 of 17"}
{"replay":"experiments/auditor-replay-30/out","sealable":29,"merged_change_passes_every_sealed_test":24}
```

| | First replay (tox, sentry-python) | Second replay (conan, moto, zarr-python) |
|---|---|---|
| Cases | 30 | 25 |
| Sealable | 29 of 30 | 17 of 25 |
| Merged change passes every sealed test | 24 of 29 | 13 of 17 |
| Stored attempts | 48 | 80 |
| Failed the team's tests | 19 of 48 | 54 of 80 |
| A: Passed attempts passing the sealed tests | 26 of 28 | 12 of 14 |
| B: Failed attempts failing the sealed tests | 3 of 18 (`plan.md` quotes 3 of 19, which counts one `CouldNotRun`) | 22 of 36 |
| B without those failing only at the shape | 2 of 17 | 17 of 31 |
| Disagreements | 17 of 46 with a Passed or Failed verdict | 16 of 50 |
| Cost of the run's cases | $30.45 for 30 | $27.38 for 25 |

## Deliberate edits of the merged change

`plan.md` lists the deliberate edits, noticed and not, among what is reported.
From line 2 of `results-totals.txt` (`totals.edits`):

| Edits | Count |
|---|---|
| Noticed by a sealed test | 97 |
| Noticed by no sealed test | 56 |
| Not run | 0 (the 4 suites the merged change did not pass and the 8 cases with no suite have no edit run) |

The edits ran on 13 suites, and 9 of them let at least one edit pass (counted from each case's `case.json`, `edits.unnoticed`).
With the first replay's 164 of 391, 220 of the 544 edits that ran went unnoticed.
An unnoticed edit is not always a wrong change: it can touch a line the ticket does not speak about, or change no behaviour.

## The 16 disagreements, each read

Each was read by one independent AI reader with the readings' rules (`reading-rest-batch-1.md`, `reading-rest-batch-2.md`), who knew which judge said what; unlike the first replay, they were not read blind by two readers, and no person has read them.
"Does what the ticket asks" is the reader's finding from the change and from running the ticket's own case in the task's image.

| Case | Attempt | Model | Team's tests | Sealed | Cause |
|---|---|---|---|---|---|
| conan-io__conan-20266 | attempt-1 | haiku | Failed | Passed | The repo's or ticket's: the attempt does what the ticket asks; the team's tests check a new `CommandAPI.run(..., raise_on_errors=...)` parameter and `workspace install`, neither in the ticket. |
| conan-io__conan-20266 | attempt-4 | haiku | Failed | Passed | As attempt-1. |
| conan-io__conan-20266 | attempt-7 | haiku | Failed | Passed | As attempt-1. |
| conan-io__conan-20412 | attempt-1 | haiku | Failed | Passed | The repo's or ticket's: the attempt does what the ticket asks; the team's test imports the private helper `_is_package_allowed`, a name the ticket never gives, so it fails collection (exit 2). |
| conan-io__conan-20412 | attempt-4 | haiku | Failed | Passed | As attempt-1. |
| conan-io__conan-20412 | attempt-7 | haiku | Failed | Passed | As attempt-1. |
| getmoto__moto-10412 | attempt-1 | haiku | Failed | Passed | The repo's or ticket's: the attempt does what the ticket states; the team's test checks a group's record after a delete that fails for another reason, which the ticket never states. |
| getmoto__moto-10412 | attempt-2 | haiku | Failed | Passed | As attempt-1. |
| zarr-developers__zarr-python-4385 | attempt-5 | opus | Failed | Passed | The suite's, through the auditor's own design (#506): the ticket's case already holds on the base, and the suite's tests of new behaviour check only the agreed shape's helper, which the attempt happens to name. |
| zarr-developers__zarr-python-4385 | attempt-6 | opus | Failed | Passed | As attempt-5. |
| zarr-developers__zarr-python-4385 | attempt-8 | opus | Failed | Passed | As attempt-5. |
| zarr-developers__zarr-python-4385 | attempt-9 | opus | Failed | Passed | As attempt-5. |
| zarr-developers__zarr-python-4288 | attempt-1 | haiku | Failed | Passed | The suite's, through the auditor's own design (#507): the guard keeps `fill_value=None` as the source's 42, as this attempt does, against the issue's "the exact inverse". |
| zarr-developers__zarr-python-4288 | attempt-2 | haiku | Failed | Passed | As attempt-1. |
| zarr-developers__zarr-python-4288 | attempt-5 | opus | Passed | Failed | The suite's (#507): the attempt makes explicit `None` the data type's default, as the merged change does, and fails the same guard. |
| zarr-developers__zarr-python-4288 | attempt-6 | opus | Passed | Failed | As attempt-5. |

| Cause | Disagreements |
|---|---|
| The change's | 0 |
| The repo's or the ticket's: the team's tests or design go past what the ticket says | 8 |
| The suite's, made possible by a fault of the auditor's own design (#506, #507) | 8 |
| All | 16 |

On all 8 disagreements of the first kind, the attempt failed the team's tests and does what the ticket asks.
On the 8 of the second kind, the sealed verdict says nothing about the ticket.

## Faults of the auditor's own steps

Each was found by the readings and has its issue.

| Issue | Fault | Cases | What it cost |
|---|---|---|---|
| #483 | A source file over `max_source_chars` is left out whole, even the file the ticket is about. | moto 10070 (`moto/ecs/models.py`) | The readings and the writer saw the case without the file. |
| #497 | The requirement step listed a reproduction step, and the writer tested a case the ticket never names. | conan 20208; the same kind on moto 10412 (R3, no verdict changed) | The known-effect check missed its planted change on conan 20208. |
| #505 | Prepare counted a reporter's reproduction repository as an outside document. | conan 20305 | The case ended `NotAuditable`. |
| #506 | When the ticket's case already holds on the base, `OnlyGuards` and the agreed shape push the writer to test only the new helper's name. | zarr-python 4385 | 4 disagreements, and 2 failures only at the shape. |
| #507 | A sealed guard can contradict an assumption the readings agreed on, which the writer never sees. | zarr-python 4288 | The merged change's failure, and 4 disagreements. |
| #508 | A bug report that is only a title and a failing reproduction gets no requirement. | zarr-python 4316 | The case ended `NothingToTest`. |
| #509 | The requirement step refuses its whole reply for one sentence quoted without its trailing link, with no retry. | zarr-python 4480 | The case ended `StepFailed`. |
| #510 | The seal's literal check matches letter case exactly. | conan 20188 | A right first suite refused; the case ended `Refused` after the rewrite broke its own set-up. |
| #511 | An answer's quote cut off from its subject sends the writer to the wrong layer. | zarr-python 4402 | The merged change's 3 failures, and 6 agreements by chance. |

The writer's own set-up failures (a conan profile with no `os`, a helper that raises) and its texts no one stated were each caught at the seal; they cost a rewrite or the case, and have no issue (`reading-rest-batch-2.md`).

## What this cannot show

- Whether a change is right: both judges are tests. One AI reader read the disagreements and the non-sealable endings, knowing which judge said what, and ran the tickets' own cases, never the team's tests; the first replay's two blind readers were not repeated.
- A person's answers: the stand-in read what people wrote on the pull request and its issue.
- Whether the sealed tests would run under the split runner, which the vault uses: they ran beside the code with `--runner container`.
- Anything about the 5 tasks left out, about cloud-custodian, MadHacks or a repo with no stored attempts, or about attempts written to attack the audit.
- A repo whose behaviour can be tested only through its own test machinery: conan, moto and zarr-python were chosen because a test can reach their behaviour through their public code.
- Whether an agent held to the agreed shape would have used it: the stored attempts were made before any shape existed, and 5 of them fail only at the shape.
- Whether the tasks and their merged changes are in the model's training data; most were merged after June 2026.
- A difference between repos apart from one between models: every conan and moto attempt is by `haiku`, and every opus attempt is on zarr-python.
- How these numbers would be with the 9 faults above fixed: they are what the auditor of `086528b` did.
