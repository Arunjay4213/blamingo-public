# The auditor's second replay: 30 tickets on zarr-python, conan and moto

Issue #458, mandate of 2026-12-07, round 4: measure the auditor beyond the first replay's 30 tickets on tox and sentry-python (`experiments/auditor-replay-30`).
This plan is written before any model call of this replay.
It follows the first replay's plan (`experiments/auditor-replay-30/plan.md`) and states only what differs or what the new repos add.
Nothing here has been run with a model; the setup was checked with no spend (`status.md`).

## What it is for

The first replay set the sealed tests' verdict beside the team's tests' verdict on 48 stored attempts of two repos.
The team's tests failed only 19 of those 48, so the question "do the sealed tests reject a change the team's tests reject" rests on few attempts.
This replay asks the same question on three other repos, with 90 stored attempts of which the team's tests failed 59.

## Repos

Every repo the engine has mined and validated under `~/blamingo-runs/` was checked, except tox and sentry-python, which the first replay used.

| Repo | Qualifies | Why |
|---|---|---|
| zarr-developers/zarr-python `v1` | Yes | 18 Validated tasks close an issue and have graded stored attempts (`claude-opus-5-5` and `haiku`). A `src/` layout: the package is under `src/`, which `import_paths` `["src"]` gives the split runner (#438) and `PYTHONPATH` `/work/src` gives the container runner. The public API (`zarr.create_array(store={})` and the like) needs no fixture of the repo. |
| conan-io/conan `v1` | Yes | 39 such tasks, attempts by `haiku`. Packages `conan` and `conans` at the top. Tests drive the program through `conan.test.utils.tools.TestClient`, a module of the package and not a pytest fixture; `test/conftest.py` only puts optional build tools on the `PATH`. |
| getmoto/moto `v1` | Yes | 20 such tasks, attempts by `haiku`. Package `moto` at the top. Tests use `moto.mock_aws` and `boto3`, both importable without the repo's fixtures; `tests/conftest.py` adds fixtures such as `account_id` that a test does not need. |
| cloud-custodian/cloud-custodian `v1` | No | 32 such tasks, but its behaviour is tested through the repo's own test machinery: the team's tests of 13 of the 32 take the repo's `test` fixture of `tests/conftest.py`, and of 20 replay recorded AWS responses (placebo files under `tests/data/placebo/`) through it or `tests/common.py`. The product judges a change through the split runner, which cannot load the repo's own fixtures, so a suite that needs them could not be judged in the vault. The replay's container runner could load them, so a replay on cloud-custodian would measure a setup the product does not have. |
| Arunjay4213/MadHacks `v1` | No | 27 such tasks, but it is the team's own two-day hackathon repo: its issues and pull requests were written by the team, many by coding agents (the engine marks the pull request body `AgentWritten`), so the stand-in would read an agent's text where it should read a person's. Its image also needs torch. |
| PennyLaneAI/pennylane, pydata/xarray, mne-tools/mne-python, sympy/sympy, marshmallow-code/marshmallow | No | Validated tasks (18, 91, 44, 100, 15) but no stored attempt: the screened set of #226 was validated and never given to an agent. |
| aio-libs/aiohttp, urllib3/urllib3 | No | Mined only: no Validated task. |

The replay itself runs each suite with `--runner container`, as the first replay did, since `replay-cases` offers no other runner for a real repo (`auditor/README.md`, Known issues: the split runner cannot run a model's tests for a repo like tox).
The split runner's two limits were used only to choose the repos: a repo whose packages are not at the top or under one import path, or whose behaviour cannot be tested without its own pytest fixtures, would give a suite the vault could not judge.

## Tasks

The pool: every case of the three cases files that is `Validated`, whose human text is `Fetched`, that has an `Issue` item (so the ticket is the issue's text, as in the first replay), and that has at least one graded attempt of the variant `none`.
That is 77 tasks: conan 39, moto 20, zarr-python 18.
No task of the pool was used by an earlier run of the auditor (`experiments/auditor-*`); many were used by the engine's own experiments, which made their stored attempts.

The 30 are `random.Random(20261207).sample(the pool's 77 ids sorted, 30)`, by `draw_tasks.py`, which writes `tasks.json`.
They are conan 17, zarr-python 7 and moto 6.

| Repo | Tasks | Stored attempts kept | Team's tests Passed | Team's tests Failed | Models | Merged |
|---|---|---|---|---|---|---|
| conan-io/conan | 17 | 42 | 10 | 32 | `haiku` | 2026-07-20 to 2026-11-12 |
| zarr-developers/zarr-python | 7 | 39 | 17 | 22 | `claude-opus-5-5` 23, `haiku` 16 | 2026-08-26 to 2026-10-09 |
| getmoto/moto | 6 | 9 | 4 | 5 | `haiku` | 2026-06-13 to 2026-10-22 |
| All | 30 | 90 | 31 | 59 | | |

Only the attempts of the variant `none` are kept (`make_cases.py`).
An attempt of another variant was told a rule, a note or a diagnosis that the ticket does not hold (for zarr-python, half its attempts), so its change answers more than the ticket the sealed tests are written from.
The kept zarr-python attempts include 2 of the stop-check arm of #192, whose hook sent the agent back until the repo's lint checks passed; it adds nothing to the ticket.

| Cases file | sha256 on 2026-12-07 | Written |
|---|---|---|
| `~/blamingo-runs/zarr-developers__zarr-python/v1/cases.json` | `7cefba98d9685983dd89ef7909f432a06fb48e50b0686e0f05f6fcbc675be023` | 2026-11-22 |
| `~/blamingo-runs/conan-io__conan/v1/cases.json` | `955ff535ac43e4c76a5301118b62d0ac3ef25b901f857612b82ff8a9c55bf979` | 2026-12-07, by `blamingo-engine cases` for this replay |
| `~/blamingo-runs/getmoto__moto/v1/cases.json` | `944d20ad41bedddf5ba607f8c4c2214c8808c92a6836b0c36e1140312fbc0269` | 2026-12-07, by `blamingo-engine cases` for this replay |

`run.sh` records the three hashes again in the `setup.json` of each start, and a change of one is a change of the setup.

## Setup

| Part | Value |
|---|---|
| Command | `blamingo-auditor replay-cases` at the commit `run.sh` records in each start's `setup.json`. |
| Model | `claude-opus-5-5` on Foundry at effort `high`, for every call, as in the first replay. |
| The person | The stand-in, which reads what people wrote on the pull request and its issue. |
| Runner | `--runner container`, each case in its own image, `image.now.tag` of its case, with `settings.json`. |
| Trees | `/var/tmp/auditor-replay-2/<task>/{base,gold,attempts/<id>}`, made on 2026-12-07 by `make_trees.sh` with the engine's `case-checkout` (gold without the team's tests), and `attempts/planted` of each pilot task, made by `planted_trees.sh`. |
| Images | 27 distinct images for the 30 tasks, built on 2026-12-07 by `build_images.py` with the engine's own build (`status.md`). |
| Settings | `--seal-runs 2`, `--max-edits 60`, `--timeout` 600 s, `--limit` 3, as in the first replay. |
| Runner settings | `settings.json`: `/opt/venv/bin/python`, user `1000:1000`; `PYTHONPATH` `/work/src` and `HYPOTHESIS_PROFILE` `ci` for zarr-python, whose `tests/conftest.py` loads that profile; `PYTHONPATH` `/work` for conan and moto; `import_paths` `["src"]` for zarr-python, which only the split runner reads. The repo configs' `PYTEST_ADDOPTS` are left out: they only deselect the team's own tests. |
| Cap | $50.00 over the whole replay, every pilot and rerun included, see Cost. |
| What changed since the first replay's run (b85500e) | #417 (PR #428): the writer's prompt has two more rules, "a test checks its sentence on the case the ticket says the sentence is about" and "a text a test of new behaviour expects comes word for word from the ticket or an answer" (or from the file's own texts); the seal adds the literal check (`suitechecks.check_literals`), which refuses a test that expects a text the ticket and the answers do not hold; the stand-in's choice reaches the writer only in the people's own words (#418); and the stand-in reviews the requirements against what the people of the change wrote, one more call per case (#419). The split runner's rule of #451 reaches the writer only under `--runner split` since #462, so not in this replay. |

## Pilot of this setup, first

Three of the 30: the first picks of `random.Random(458).sample(the 30 ids sorted, k)` (`draw_tasks.py`) that are in the known-effect check, which are now conan-io__conan-20208, conan-io__conan-20385 and conan-io__conan-20472.
The draw's first three picks were conan 20208, moto 10070 and conan 20472, and pilots 1 and 2 ran those (`pilot-1.md`, `pilot-2.md`).
After pilot 2, the decision on #458 of 2026-12-08, following the independent reading (`reading-pilot-2.md`), took moto 10070 out of the known-effect check: its merged change does not do what the issue asks in the issue's own case (RunTask with a provider backed by an Auto Scaling group still raises the issue's error), so no suite written from the issue can pass the merged change there, and no planted change can work.
Moto 10070 stays one of the 30, without a planted change, and is reported with that cause.
Its place went to the draw's next pick, conan 20385, after a screen at $0: the issue's own case fails on the base tree and passes on the gold tree in the task's image (`pilot-3.md`).
Had it failed the screen, zarr-python-4483 and then zarr-python-4385, the next picks, would have been screened the same way.
The pilot runs first, alone (`run.sh FOUNDRY_FILE pilot`), each task with its planted change as one more attempt, so with 3, 4 and 3 attempts.
Conan 20208 and 20472 are read back from pilot 2's records, since nothing they read changed, and only conan 20385 runs (`run.sh`, case by case; `pilot-3.md`).
The pilot holds no zarr-python task; zarr-python's images and settings are checked only by the dry check, which imports the package from every gold tree in its image (`status.md`).
The run goes on to the other 27 (`run.sh FOUNDRY_FILE rest`) only if all five hold:

1. Every case ends in a named state and no command ends with a traceback.
2. No case ends `ChecksCouldNotBeMade` or with a tree verdict `CouldNotRun` for a reason of the setup (an image, a path, the settings); such a reason is fixed and the three are run again.
3. One independent reader, who did not write this setup, reads the three end to end and finds no fault of the setup, as against a fault of a suite: the ticket as the writer saw it, the suite, each tree's outcome, and whether a Failed is the change's doing, the repo's or ours.
4. The cost per case is measured, and the other 27 cases at the dearest of the three fit what is left of the $50.00 cap.
5. The known-effect check: on at least 2 of the 3 tasks, the merged change passes its sealed tests and the planted change fails them.
   The team's tests' verdict on each planted change is recorded beside it and is not part of the condition.

The conditions are those of the first replay, written here before the pilot runs, to be copied into #458 by the orchestrator before it starts the pilot.
Condition 5 can be met: in the first replay the merged change passed every sealed test on 24 of 29 sealable suites, and its known-effect check met condition 5 on all 3 tasks.
Conditions 1 to 5 did not change with the pilot's list (the decision's point 5): condition 5 needs 2 of conan 20208, conan 20472 and conan 20385.
After the pilot, `run.sh rest` reads back each case whose own inputs did not change and runs the others; a change of what every case reads (the auditor, the runner settings, the cases files by hash, the replay's arguments) runs all 30 again, the pilot's three with their planted changes.
Moto 10070 runs again in `rest`, about $1.30, since its planted change was taken out of its case.

### The known-effect check

For each pilot task, one planted change: the team's merged change with one requirement the ticket states plainly undone in part by a small hand edit.
The edits of conan 20208 and 20472 were made on 2026-12-07, and that of conan 20385 on 2026-12-08, each by reading the ticket (the issue's text, which is what the writer is given) and the merged diff, and the code around the edit in the gold tree, before any suite of its task was written.
No test of the team's was read, and no sealed test of the task's.
The edits are `planted/<task>.diff` against the gold tree; `planted/planted.json` holds each one's sentence and what it does.

| Task | Sentence of the ticket it breaks | The edit | The team's tests |
|---|---|---|---|
| conan-io__conan-20208 | "When attempting to call `conan lock upgrade-config --update-config-requires path/to/conanfile.py` it crashes with: ERROR: Error while loading config file /path/to/conanfile.py: mapping values are not allowed here" | The check that refuses a path ending in `.py` applies only to a path with no folder: `conanfile.py`, the ticket's second call, is still refused with the merged change's message, while `path/to/conanfile.py`, its first, is read as a config file again and fails as the ticket reports. | Passed |
| conan-io__conan-20472 | "All Windows system environment variables should be preserved/inherited during recipe execution." | With `core.net.http:clean_system_proxy` set, every request again removes the five proxy variables, in both cases, from the process's `os.environ` and never puts them back; `ProgramData`, `SystemRoot`, `COMSPEC` and every other variable are left as they are. | Failed |
| conan-io__conan-20385 | "When conan downloads sources from the backup URL, I would like the original URL to be passed as a header." | The header the merged change sends to the backup server, `X-Conan-Origin-Urls`, carries only each URL's path: for the issue's `https://example.com/libfoo.tar.gz` it says `["/libfoo.tar.gz"]`. A header is still passed, but not the original URL, from which a proxy could not download the file. | Failed |

The team's tests' verdict is the engine's `grade` of `planted/<task>.full.diff`, the whole change from the base tree, on the team's hidden tests (`planted/<task>.team-grade.txt`).
The same way of making the diff, applied to the gold tree, passes the team's tests on all three (`status.md`, `pilot-3.md`), so the failures of conan 20472 and 20385 come from their edits.
The team's tests pass the planted change of conan 20208: they do not call the command with a path in a folder.
The effect of conan 20385's edit was seen by running the issue's own case, not a test, in the task's image (`planted/conan-io__conan-20385.effect.py`, output in `pilot-3.md`): no `X-` header on the base tree, `["https://example.com/libfoo.tar.gz"]` on the gold tree, `["/libfoo.tar.gz"]` on the planted tree.

Moto 10070's planted change (`planted/getmoto__moto-10070.diff`, the FARGATE_SPOT path) is kept as a record and is no longer an attempt of its case.
Pilot 2 showed why it could not work: the merged change fails the issue's own case, and the planted change broke a path the issue never names (`reading-pilot-2.md`, finding 1).
To keep that from happening again, the screen of `pilot-3.md` now comes before a planted change: the issue's own case must fail on the base tree and pass on the gold tree, and the effect script runs that same case.

Each edit leaves the rest of the merged change in place and undoes one part of one requirement, so a suite can miss it: the effect is meant to be moderate, not built at the two ends (`AGENTS.md`, section 3).
The author of the edits had read, besides the tickets and the diffs, the repos' `conftest.py` files at a base commit, to judge the repos (see Repos); of cloud-custodian, which this replay does not use, which team tests use recorded data; and the team's tests' verdict on the first planted change of moto 10070 (Failed), before making its replacement.
Before conan 20385's edit its author had read pilot 2's records and reading, which hold the sealed tests of the other pilot tasks, never of conan 20385, and the gold tree's output of the screen, which names the merged change's header.

## The rest: 22 of the 27, in two batches

Written on 2026-12-08, after pilot 3 and before any call of the rest.
Pilot 3 met conditions 1, 2 and 5, and condition 3 was read in `reading-pilot-3.md`, but condition 4 failed: its dearest case, $1.47, times 27 is about $39.70, against $35.87 left of the $50.00 cap (`pilot-3.md`).
Arunjay chose option B: the rest runs 22 of the 27, under the same $50.00 cap, in two batches, and stops early when the first results settle the question or show a bug (the orchestrator's brief, section 0a).

### Which 22

The replay's seeded order is the order of the one sample the pilot was taken from, `random.Random(458).sample(the 30 ids sorted, 30)` (`draw_tasks.py`), with the pilot's three left out; `tasks.json` holds it as `rest_order`, and `rest_count` is 22.
It is not the order of `tasks.json`'s `rest`, which is sorted by id: the first 22 of that would leave out the 5 highest ids, all zarr-python tasks.
It is the same order that gave the pilot its 4th pick, conan 20385, after moto 10070 left the known-effect check.
The 22, in order (batch 1 is the first 8):

| # | Task | # | Task |
|---|---|---|---|
| 1 | getmoto__moto-10070 | 12 | zarr-developers__zarr-python-4288 |
| 2 | zarr-developers__zarr-python-4483 | 13 | conan-io__conan-20266 |
| 3 | zarr-developers__zarr-python-4385 | 14 | conan-io__conan-20188 |
| 4 | conan-io__conan-20305 | 15 | zarr-developers__zarr-python-4480 |
| 5 | zarr-developers__zarr-python-4466 | 16 | getmoto__moto-10064 |
| 6 | getmoto__moto-10093 | 17 | getmoto__moto-10068 |
| 7 | conan-io__conan-20412 | 18 | conan-io__conan-20218 |
| 8 | conan-io__conan-20369 | 19 | conan-io__conan-20265 |
| 9 | getmoto__moto-10412 | 20 | zarr-developers__zarr-python-4316 |
| 10 | conan-io__conan-20163 | 21 | conan-io__conan-20356 |
| 11 | zarr-developers__zarr-python-4402 | 22 | conan-io__conan-20298 |

Left out, the last 5 of the order: conan-io__conan-20275, conan-io__conan-20378, getmoto__moto-10234, conan-io__conan-20382, conan-io__conan-20271.
The 22 are conan 10, zarr-python 7 and moto 5; with the pilot's three, the replay judges 25 tasks.
Their stored attempts: the pilot's 7 (all Failed the team's tests), batch 1's 27 (14 Failed, 13 Passed) and batch 2's 46 (33 Failed, 13 Passed), 80 in all.

### How it runs

`run.sh FOUNDRY_FILE rest 8` runs batch 1: the pilot's three are read back and the first 8 of the 22 run.
`run.sh FOUNDRY_FILE rest 14` then runs the other 14, with the pilot's three and batch 1 read back; `run.sh FOUNDRY_FILE rest` with no N runs every one of the 22 not yet in `out/`.
`run.sh plan rest 8` says first, with no call and no write, what a start would read back and run, and with what cap.
A change of `run.sh` alone changes no case's input, so it reads the pilot's records back (`status.md`, and `run_checks_test.sh`): `run.sh` is not one of the things every case reads, which are the auditor, `tree_outputs.py`, `settings.json`, the cases files by hash and the replay's arguments, and the arguments it gives `replay-cases` are compared one by one with each earlier start.

### The question, and when it is settled

The question the rest answers: on repos beyond tox and sentry-python, do the sealed tests reject the stored attempts that the team's tests reject, and pass the ones the team's tests pass?
Its two measures are the expectations of "What I expect" on the stored attempts of sealable tasks, over the 25 tasks:

- A: of the stored attempts graded Passed, at least 4 in 5 pass the sealed tests;
- B: of the stored attempts graded Failed, between a tenth and a half fail the sealed tests.

After batch 1, each measure is counted on the pilot's three and batch 1's 8 together.
A measure is settled when batch 2 cannot move it across its line, counting each of batch 2's attempts of that grade (13 Passed, 33 Failed) on whichever side would change the result: for A, met when `p / (n + 13) ≥ 4/5`, missed when `(p + 13) / (n + 13) < 4/5`, with `p` of `n` Passed attempts passing so far; for B, the same with 33 and the two lines of a tenth and a half.
An attempt that ends with no Passed or Failed verdict counts in neither, which can only move a measure less.

### Stop rule after batch 1, written before any call of the rest

Batch 2 does not start, and the rest ends with batch 1's records, if any of these holds after batch 1:

1. A setup fault: a case ends `ChecksCouldNotBeMade`, or a tree ends `CouldNotRun` for a reason of the setup (an image, a path, the settings), as in condition 2.
2. A bug: a case that ends in no named state, a command that ends with a traceback, or a verdict that a reader traces to our code and not to the change, the repo or the suite.
3. The cost: the mean cost per case of batch 1's 8 is above $1.47, pilot 3's dearest case.
4. Both A and B are settled, as defined above.

Rules 1 and 2 stop the rest until the cause is fixed; a fix to the auditor then runs every case again by `run.sh`'s rule, which is asked for again with its cost.
Rule 3 stops it until the cost is asked for again.
Rule 4 ends it: the question has its answer for these repos.
Batch 1's records are committed and read by the orchestrator before batch 2 is asked for, as every run's are.

## What is reported, as counts with their totals and never as rates

The table of #342, unchanged:

| | |
|---|---|
| Suites | How each case ended: sealable at once or after its rewrite, refused, not auditable, checks could not be made. |
| The merged change | Sealed tests it does not pass, by basis (Stated or Answered) and role. |
| The attempts | The table of the engine's grade (Passed or Failed the team's tests) against the sealed verdict, once with every sealed test and once with the Stated tests only, since an Answered test rests on the pull request's own description of the finished change. |
| Disagreements | Every attempt on which the two differ is read by two independent readers who are not told which side said what: did the attempt do what the ticket asks. |
| Deliberate edits | Noticed and not, on the merged change. |
| The control | The engine's grade is the team's own tests; nothing else is added. |
| Cost | Per case and in all. |

Added for this replay: each count also by repo, and the attempts table also by the attempt's model (`haiku` or `claude-opus-5-5`), from the case records.
The engine's grade is not a label of right or wrong: two AI readers judged on 2026-11-19 that a maintainer would accept 19 of 35 changes that failed the team's tests.
The report's `totals.attempts.table` counts the three planted changes with the 90 stored attempts; the table of the 90 is made from the case records by leaving out the attempt `planted`, and the planted changes are reported only under the known-effect check.
The agreed shape is a column beside the two judges, as in the first replay (`experiments/auditor-replay-30/plan.md`, "The agreed shape and the stored attempts"): the stored attempts were made before any shape existed.

## What I expect, stated so it can be wrong

- At least 20 of 30 suites are sealable (the first replay: 29 of 30).
- The merged change passes every sealed test on at least 16 of the sealable suites (the first replay: 24 of 29).
- Of the stored attempts graded Passed on sealable tasks, at least 4 in 5 pass the sealed tests (the first replay: 26 of 28).
- Of the stored attempts graded Failed on sealable tasks, between a tenth and a half fail the sealed tests (the first replay: 3 of 19).
- Fewer conan suites than zarr-python suites are sealable, in proportion, since a conan test must build a whole project through `TestClient`.
- The whole run costs between $25 and $46 (see Cost).

## What this run cannot observe

- Whether a change is right: both judges are tests, and the readers see only the disagreements.
- A person's answers: the stand-in reads what people wrote on the pull request and its issue.
- Whether the sealed tests would run under the split runner, which the vault uses: the replay runs them beside the code with `--runner container`. A suite that imports a dependency of the repo (`numpy`, `boto3`) or calls `TestClient` is not shown to work across the two processes.
- Anything about cloud-custodian, MadHacks or a repo with no stored attempts, or about attempts written to attack the audit.
- A repo whose behaviour can be tested only through its own test machinery: the three repos were chosen because a test can reach their behaviour through their public code, so this replay says nothing about repos like cloud-custodian.
- Whether an agent held to the agreed shape would have used it: the stored attempts were made before any shape existed.
- The pilot holds no zarr-python task, so condition 2 is not checked on zarr-python before the 27 start.
- These tasks and their merged changes may be in the model's training data; most were merged after June 2026, and merge dates are reported per case.
- For conan and moto, the attempts are all by `haiku`, so a difference between repos is also a difference between models.

## Cost

The cap is $50.00 for the whole replay, pilots and reruns included; the mandate's budget for round 4 is $150.00, all through Foundry, and any job over $25 is asked first.
`run.sh` keeps the cap as the first replay's did: before any start it takes off the spend recorded in every `calls.jsonl` under an earlier output folder `out-*/` beside it, and `replay-cases` counts every call already recorded in `out/`.
The pilot alone gets $6.00, or less when less is left.

The cost of a case is the cost of writing its suite: the model is called for Prepare, Requirements, three readings, the matching, the stand-in when a question is asked, the stand-in's review of the requirements, and the writer once or twice.
Running the suite on the trees, the planted changes and the deliberate edits calls no model, so a case with seven attempts costs no more than one with one.

| Source | Cases | Cost per case |
|---|---|---|
| First replay, whole run of 2026-12-03 (`experiments/auditor-replay-30/out`) | 30 | mean $1.02, median $0.99, lowest $0.64, highest $1.53 |
| First replay, third pilot (`out-pilot-3`) | 3 | $0.97, $0.76, $0.92 |

| Job | At the mean, $1.02 | At the highest, $1.53 |
|---|---|---|
| The pilot, 3 cases | $3.05 | $4.60 |
| The rest, 27 cases | $27.41 | $41.37 |
| The whole run, 30 cases | $30.45 | $45.96 |

These costs were measured before #417 (see Setup): the first replay's cases made no requirement review, which is one more call per case here, and had no literal check at the seal, which can send more suites to their one rewrite, a second writer's call.
So this setup's cost per case is likely above them, and condition 4 of the pilot measures the cost of this setup before the 27 start.
So the pilot is estimated at about $3, at most about $5, and under its $6.00 cap at every cost measured; it is under $25.
The rest, about $27 and at most about $41, is over $25 and is asked for before it starts.
The whole replay is estimated at about $31, and fits $50.00 at the highest cost per case measured, with $4 left for one pilot run again.
The ledger checks the cap before each call, so the run can pass it by one call, about $0.36 in the first replay.
The new repos' tickets and the files the readings open may be longer than tox's and sentry-python's, which is why the cap is set at the highest measured cost and not at the mean.
The first replay's 30 cases took 1 hour 55 minutes; this one runs 93 attempt trees against 51, so the test runs add time but no cost.

### After pilot 2

Pilots 1 and 2 spent $10.55 of the $50.00 cap, $6.89 of it in pilot 1's records, which were moved aside, and $3.66 in pilot 2's three cases, which stay in `out/` (`pilot-2.md`).
Pilot 2 measured this setup: $1.03, $1.31 and $1.32 a case.
Pilot 3 runs only conan 20385, about $1.30; the pilot's $6.00 cap counts the $3.66 already in `out/`, so $2.34 is left for it.
Had `run.sh` moved out/ aside after this change, as it did before, the two conan cases would have run again for $2.34 more, and the rest would no longer fit: so `run.sh` now reads back case by case (see Pilot).
After pilot 3, about $38.20 is left; `rest` runs the 26 new cases and moto 10070 again, whose $1.32 then counts as earlier spend, so 27 cases at the dearest measured, $1.32, cost about $35.60 against about $36.90 left.
That fits, by little: condition 4 is checked again on pilot 3's cost before `rest` is asked for.

### The rest (option B)

The three pilots spent $14.13: $6.89 in pilot 1, $3.66 in pilot 2 and $3.58 in pilot 3, so $35.87 is left of the $50.00 cap.
Pilot 3's cases cost $1.47, $0.89 and $1.23, a mean of $1.19.
The 22 at pilot 3's dearest, $1.47, cost about $32.34, and at its mean about $26.27, both under $35.87; batch 1 is about $11.76 at $1.47, and batch 2 about $20.58.
`run.sh`'s hard cap stays $50.00 for the whole replay, every earlier output folder's spend taken off it, so neither batch can pass it by more than one call.
