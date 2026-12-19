# Status on 2026-12-08: the replay is done

The replay ran 25 cases on 2026-12-08, pilot 3 and the rest's two batches, for $37.93 of the $50.00 cap with the two earlier pilots; its results are in `results.md`.
Nothing more runs from this folder unless a new plan is written.
What follows is the setup's check before the run, kept as the record of what the run started from.

## The setup's check before the run

Checked on a Linux VM on 2026-12-07 at main 675bb88, and again on 2026-12-08 with main 484d08e merged in, with this folder on top.
No model was called and no key was read.
The checks of 2026-12-08 after pilot 2, for pilot 3 (the screen of conan 20385, its planted change, `run_checks_test.sh` and the dry check again), are in `pilot-3.md`.

## Before the rest, 2026-12-08

On branch `458-replay2-rest`, at 94684f0 with the rest's changes (the order, `run.sh rest N` and `run.sh plan`) committed on top; pilot 3's records in `out/`.
`dry_check.sh`, whose last step is `run.sh plan rest 8` on the real `out/`:

```
preflight.py exit status 0
{"tasks": 30, "ready": 30, "with_faults": 0}
replay-cases exit status 0
{"state":"Replayed","left_out":[],"cases":30,"by_ending":{"StepFailed":30},"attempts":93,"spend":{"calls":30,"usd":0.0}}
[{"state":"SuiteWritten","cases":30,"trees":{"NoSealedSuite":153}}]
run.sh plan rest 8 exit status 0
{"state":"Planned","setup_since_out":"Unchanged","cases_read_back":["conan-io__conan-20208","conan-io__conan-20385","conan-io__conan-20472"],"cases_run_again":[],"cases_new":["getmoto__moto-10070","zarr-developers__zarr-python-4483","zarr-developers__zarr-python-4385","conan-io__conan-20305","zarr-developers__zarr-python-4466","getmoto__moto-10093","conan-io__conan-20412","conan-io__conan-20369"],"cap_usd":39.450576}
```

So batch 1 reads pilot 3's three records back, though `run.sh` changed since pilot 3, and runs the first 8 of the 22.
`cap_usd` is $50.00 less the $10.55 of pilots 1 and 2 in `out-moved-*`; `replay-cases` also counts the $3.58 of pilot 3 in `out/`, so $35.87 is what batch 1 can spend.
`run_checks_test.sh` ends `PASS`; its lines for the batches:

```
ok: plan rest 8 after a change of run.sh alone: {"state":"Planned","setup_since_out":"Unchanged","cases_read_back":["conan-io__conan-20208","conan-io__conan-20385","conan-io__conan-20472"],"new":8,"cap_usd":50}
ok: rest 8: setup Unchanged since the starts in out/ (...): read back 3 (conan-io__conan-20208 conan-io__conan-20385 conan-io__conan-20472); run again 0, whose own inputs changed (none); new 8
ok: rest 14: setup Unchanged since the starts in out/ (...): read back 11 (conan-io__conan-20208 conan-io__conan-20385 conan-io__conan-20472 getmoto__moto-10070 zarr-developers__zarr-python-4483 zarr-developers__zarr-python-4385 conan-io__conan-20305 zarr-developers__zarr-python-4466 getmoto__moto-10093 conan-io__conan-20412 conan-io__conan-20369); run again 0, whose own inputs changed (none); new 14
ok: run.sh pilot 3, rest 0 and rest eight refused with exit 2
PASS
```

## The cases files

`blamingo-engine cases` wrote the cases files of conan and moto on 2026-12-07; it reads GitHub and starts no container and no model.
zarr-python's was written on 2026-11-22 and was not written again.

```
{"state": "Written", "file": ".../conan-io__conan/v1/cases.json", "bytes": 2510001, "tasks": 77, "attempts": 463, "attempts_left_out": {}, "attempts_by_model": {"haiku": 463}, "statement_sources": {"FromPrompt": 463}, "tasks_with_other_statements_seen": 0, "human_text": {"Fetched": 77}, "human_text_items": 397, "split": {"Working": 46, "HeldOut": 31}, "github_reads": 386}
{"state": "Written", "file": ".../getmoto__moto/v1/cases.json", "bytes": 1571922, "tasks": 85, "attempts": 196, "attempts_left_out": {"Errored": 5}, "attempts_by_model": {"haiku": 196}, "statement_sources": {"FromPrompt": 196}, "tasks_with_other_statements_seen": 20, "human_text": {"Fetched": 85}, "human_text_items": 196, "split": {"HeldOut": 44, "Working": 41}, "github_reads": 388}
```

## The draw

```
$ python3 -I experiments/auditor-replay-2/draw_tasks.py
{"pool": 77, "pool_by_repo": {"conan-io/conan": 39, "getmoto/moto": 20, "zarr-developers/zarr-python": 18}, "drawn_by_repo": {"conan-io/conan": 17, "getmoto/moto": 6, "zarr-developers/zarr-python": 7}, "attempts_kept_by_repo": {"getmoto/moto": 9, "zarr-developers/zarr-python": 39, "conan-io/conan": 42}, "pilot": ["conan-io__conan-20208", "conan-io__conan-20472", "getmoto__moto-10070"]}
```

Run again into a scratch file, it writes the same `tasks.json`.

## Trees

`make_trees.sh` made 150 trees on 2026-12-07 (30 base, 30 gold, 90 attempts), and `planted_trees.sh` the 3 planted ones: 153 folders, 4.0 GB under `/var/tmp/auditor-replay-2`.
Run again, both print nothing.

## Images

`build_images.py` built the 24 images that were missing, one at a time, under `nice -n 10`; none failed, and the 1-minute load was under 6 each time it was read, so no build waited.
The other 3 had been built by the engine's `grade` of the planted changes, with the same keys.
The per-image record is `image_status.json`: conan 5 to 6 s each, moto 16 to 20 s, zarr-python 33 to 56 s.
Run a second time, it builds nothing:

```
$ nice -n 10 uv run --project engine python experiments/auditor-replay-2/build_images.py --status <scratch>/again.json | tail -1
{"images": 27, "by_state": {"Present": 27}}
```

## The planted changes

`planted_trees.sh` made the three planted trees and graded each planted change on the team's hidden tests with the engine's `grade`:

```
conan-io__conan-20208 with .../planted/conan-io__conan-20208.full.diff diff: Pass (hidden tests pass, 3.2s in blamingo-env/conan-io__conan:6c16a0c28ea9a187)
conan-io__conan-20472 with .../planted/conan-io__conan-20472.full.diff diff: Fail (hidden tests Failed (exit 1), 12.41s in blamingo-env/conan-io__conan:7c42295b19a5ac7a)
getmoto__moto-10070 with .../planted/getmoto__moto-10070.full.diff diff: Pass (hidden tests pass, 10.23s in blamingo-env/getmoto__moto:f3dfb4068d441e2f)
```

The moto 10070 line is the planted change of 2026-12-08, which replaced the first one after the review of PR #463 (`plan.md`, The known-effect check); the first one failed the team's tests.

The gold check: the whole change from the base tree to the gold tree, made the same way, graded the same way in the same images, run again on 2026-12-08:

```
conan-io__conan-20208 with <scratch>/conan-io__conan-20208.gold.diff diff: Pass (hidden tests pass, 3.24s in blamingo-env/conan-io__conan:6c16a0c28ea9a187)
conan-io__conan-20472 with <scratch>/conan-io__conan-20472.gold.diff diff: Pass (hidden tests pass, 2.4s in blamingo-env/conan-io__conan:7c42295b19a5ac7a)
getmoto__moto-10070 with <scratch>/getmoto__moto-10070.gold.diff diff: Pass (hidden tests pass, 9.14s in blamingo-env/getmoto__moto:f3dfb4068d441e2f)
```

So the failure of conan 20472 comes from its edit, and the images of the three pilot tasks run the team's tests as Validate did.

The effect of the moto 10070 edit, seen by running the code and not any test: `planted/getmoto__moto-10070.effect.py`, run in the task's image on each tree (`docker run --rm --network none --user 1000:1000 -e PYTHONPATH=/work -e HOME=/tmp`, the tree mounted read only at `/work`, `/opt/venv/bin/python`), makes a cluster with no container instance and calls RunTask with `capacityProviderStrategy` FARGATE, then FARGATE_SPOT, and no launchType:

```
== base
FARGATE -> Exception: No instances found in cluster test-cluster
FARGATE_SPOT -> Exception: No instances found in cluster test-cluster
== gold
FARGATE -> 1 task(s), capacityProviderName=FARGATE
FARGATE_SPOT -> 1 task(s), capacityProviderName=FARGATE_SPOT
== attempts/planted
FARGATE -> 1 task(s), capacityProviderName=FARGATE
FARGATE_SPOT -> Exception: No instances found in cluster test-cluster
```

## The test of run.sh

```
$ experiments/auditor-replay-2/run_checks_test.sh
ok: two pilot starts kept two records folders; exit 3 with the summary and both statuses
ok: rest before the pilot's records refused: the pilot has not run: .../out/conan-io__conan-20208/case.json is missing; run the pilot first
ok: setup Unchanged since the starts in out/ (at 22ee686...; nothing the run reads changed since): the records in out/ are read back, the pilot's three among them
ok: setup Unchanged since the starts in out/ (at 22ee686...; nothing the run reads changed since): the records in out/ are read back, the pilot's three among them
ok: rest with an untracked file under auditor/ refused: files of the setup are not committed, so the commit a start records would not be the setup it ran; commit them first: auditor/new_rule.py
ok: rest with a change of tree_outputs.py refused: files of the setup are not committed, so the commit a start records would not be the setup it ran; commit them first: experiments/auditor-replay-30-2026-11/tree_outputs.py
ok: setup Changed since the starts in out/ (at 22ee686... 7a01ef5...): changes of the setup: 1, among them auditor/new_rule.py; out/ moved to .../out-moved-20261208T000349Z-bOjn; all 30 run, the pilot's three again
ok: setup Unchanged since the starts in out/ (at 4f8a69f...; nothing the run reads changed since): the records in out/ are read back, the pilot's three among them
ok: setup Changed since the starts in out/ (at 4f8a69f...): changes of the setup: 1, among them the engine's cases files, by their hashes; out/ moved to .../out-moved-20261208T000352Z-035s; all 30 run, the pilot's three again
ok: {"spent_before_out":0,"earlier_calls_files":0,"pilot_cap":6.00,"rest_cap":50}
ok: {"spent_before_out":13.75,"earlier_calls_files":2,"pilot_cap":6.00,"rest_cap":36.25}
ok: {"spent_before_out":48.75,"earlier_calls_files":3,"pilot_cap":1.25,"rest_cap":1.25}
ok: {"spent_before_out":50,"earlier_calls_files":4,"pilot_cap":0,"rest_cap":0}
ok: run.sh pilot refused: nothing is left of the $50.00 cap: $50 was spent in .../out-*
ok: run.sh rest refused: nothing is left of the $50.00 cap: $50 was spent in .../out-*
PASS
```

And on the real folder, before any spend:

```
$ experiments/auditor-replay-2/run.sh cap
{"spent_before_out": 0, "earlier_calls_files": 0, "pilot_cap": 6.00, "rest_cap": 50}
$ experiments/auditor-replay-2/run.sh; echo "exit $?"
usage: run.sh FOUNDRY_FILE pilot|rest, or run.sh cap
exit 2
$ experiments/auditor-replay-2/run.sh /nonexistent/foundry.env pilot; echo "exit $?"
realpath: /nonexistent/foundry.env: No such file or directory
the Foundry file /nonexistent/foundry.env does not exist; usage: run.sh FOUNDRY_FILE pilot|rest, or run.sh cap
exit 2
```

## The dry check

`dry_check.sh`, 1 minute 29 seconds, real output:

```
{"out": ".../experiments/auditor-replay-2/dry-check/cases.json", "cases": 30, "attempts": 93}
preflight.py exit status 0
{"tasks": 30, "ready": 30, "with_faults": 0}
{"task":"conan-io__conan-20208","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20472","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"getmoto__moto-10070","attempts":2,"imports":"/work/moto/__init__.py","faults":0}
{"task":"conan-io__conan-20163","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20188","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20218","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20265","attempts":2,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20266","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20271","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20275","attempts":2,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20298","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20305","attempts":2,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20356","attempts":2,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20369","attempts":2,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20378","attempts":2,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20382","attempts":2,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20385","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"conan-io__conan-20412","attempts":3,"imports":"/work/conan/__init__.py","faults":0}
{"task":"getmoto__moto-10064","attempts":2,"imports":"/work/moto/__init__.py","faults":0}
{"task":"getmoto__moto-10068","attempts":2,"imports":"/work/moto/__init__.py","faults":0}
{"task":"getmoto__moto-10093","attempts":1,"imports":"/work/moto/__init__.py","faults":0}
{"task":"getmoto__moto-10234","attempts":1,"imports":"/work/moto/__init__.py","faults":0}
{"task":"getmoto__moto-10412","attempts":2,"imports":"/work/moto/__init__.py","faults":0}
{"task":"zarr-developers__zarr-python-4288","attempts":4,"imports":"/work/src/zarr/__init__.py","faults":0}
{"task":"zarr-developers__zarr-python-4316","attempts":5,"imports":"/work/src/zarr/__init__.py","faults":0}
{"task":"zarr-developers__zarr-python-4385","attempts":6,"imports":"/work/src/zarr/__init__.py","faults":0}
{"task":"zarr-developers__zarr-python-4402","attempts":6,"imports":"/work/src/zarr/__init__.py","faults":0}
{"task":"zarr-developers__zarr-python-4466","attempts":7,"imports":"/work/src/zarr/__init__.py","faults":0}
{"task":"zarr-developers__zarr-python-4480","attempts":6,"imports":"/work/src/zarr/__init__.py","faults":0}
{"task":"zarr-developers__zarr-python-4483","attempts":5,"imports":"/work/src/zarr/__init__.py","faults":0}
replay-cases exit status 0
standard error: 259 bytes
{"state":"Replayed","left_out":[],"cases":30,"by_ending":{"StepFailed":30},"attempts":93,"spend":{"calls":30,"usd":0.0}}
[{"state":"SuiteWritten","cases":30,"trees":{"NoSealedSuite":153}}]
```

What it shows: every case, with its 93 attempts, is found and replayable (`left_out` empty, no `NoRunnerSettings`, no `BaseTreeMissing`); every tree is a folder; every image is on the machine, is the one the cases file names, and imports the repo's package from the gold tree under `/work` with the repo's settings, as user `1000:1000` with no network.
Each case's one call, Prepare, was answered from the empty replies file, so it failed (`StepFailed`), cost nothing, and no suite was written.
No recorded replies exist for these tasks, so unlike the first replay's dry check no sealed test ran here; the team's tests ran in the pilot's three images in the gold check above.
The standard error is `uv` making the auditor's environment at `/var/tmp/auditor-replay-2-env`.
After main 484d08e was merged into this branch (it holds #462, which gives the writer #451's split rule only under `--runner split`) and the moto planted change was replaced, the dry check and `run_checks_test.sh` ran again on 2026-12-08 with the same report and `PASS`; the standard error was then empty, since the environment existed, and that run's files are the ones kept.
`dry-check/` keeps `preflight.jsonl`, `report.printed.json`, `stderr.txt` and `replies.json`; its `cases.json` and `out/` (9 MB of prompts) are left out of git.
