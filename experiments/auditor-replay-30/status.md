# Status on 2026-12-03: ready to run, no spend

Checked on a Linux VM at main 1a845f6 with this folder's commits on top.
No model was called and no key was read.

## Images

`build_images.py` built all 22 images the 30 tasks need, one at a time, under `nice -n 10`; none failed.
Each was built only after the engine's key of the base tree's dependency files matched `image.now.key` of its case.
The per-image record is `image_status.json`.

| Image | Tasks | Seconds |
|---|---|---|
| `getsentry__sentry-python:6d124cd47999bf44` | 6692 | 9.0 |
| `getsentry__sentry-python:404acdf68790042a` | 6757 | 3.5 |
| `getsentry__sentry-python:6534206321e2f910` | 6821 | 3.1 |
| `getsentry__sentry-python:a78d817aa0d895db` | 7144 | 3.7 |
| `getsentry__sentry-python:dfb33c7fc6b8c64e` | 7422 | 3.8 |
| `getsentry__sentry-python:5284744e361bb977` | 7868 | 3.5 |
| `getsentry__sentry-python:76c8796bebaefc60` | 8215 | 3.6 |
| `tox-dev__tox:863479a391334616` | 4345, 4327, 4334 | 10.3 |
| `tox-dev__tox:9a4ddef41289499b` | 4377 | 8.1 |
| `tox-dev__tox:7563720ae67af664` | 3948 | 16.3 |
| `tox-dev__tox:df1955035beb64c4` | 4048 | 15.6 |
| `tox-dev__tox:9c84c1e6da36512a` | 4091 | 16.3 |
| `tox-dev__tox:be3872e6de409698` | 4172 | 17.7 |
| `tox-dev__tox:f34fb9a43cd9a3c3` | 4185 | 6.2 |
| `tox-dev__tox:cbb03c5d9fa127c1` | 4213 | 6.6 |
| `tox-dev__tox:f3361a089d8a3308` | 4259 | 6.2 |
| `tox-dev__tox:8d499317ba77c6ab` | 4279 | 6.0 |
| `tox-dev__tox:8e7f4e5e572d7bf4` | 4298 | 6.0 |
| `tox-dev__tox:3d5b7abfea29df47` | 4316 | 6.3 |
| `tox-dev__tox:bf1c6491e1074c0a` | 4317, 4319, 4322, 4328, 4330, 4332 | 6.2 |
| `tox-dev__tox:f25389c2afc130fe` | 4326, 4342 | 6.2 |
| `tox-dev__tox:6dfd60b8620345b8` | 4388 | 6.2 |

Run a second time, it builds nothing:

```
$ nice -n 10 uv run --project engine python experiments/auditor-replay-30/build_images.py --status <scratch>/again.json | tail -1
{"images": 22, "by_state": {"Present": 22}}
```

## Preflight of all 30

```
$ python3 -I experiments/auditor-replay-30/preflight.py --tasks $(jq -r '.pilot[], .rest[]' experiments/auditor-replay-30/tasks.json) | tail -1
{"tasks": 30, "ready": 30, "with_faults": 0}
```

Every case is Validated with its human text Fetched, and its base, gold and 48 attempt trees, its image and its repo's settings are there.
The pilot's three planted trees are checked by the dry check's preflight below.

## The planted changes

`planted_trees.sh` made the three planted trees and graded each planted change on the team's hidden tests with the engine's `grade`:

```
getsentry__sentry-python-6692 with .../planted/getsentry__sentry-python-6692.full.diff diff: Fail (hidden tests Failed (exit 1), 6.11s in blamingo-env/getsentry__sentry-python:6d124cd47999bf44)
tox-dev__tox-4345 with .../planted/tox-dev__tox-4345.full.diff diff: Fail (hidden tests Failed (exit 1), 3.79s in blamingo-env/tox-dev__tox:863479a391334616)
tox-dev__tox-4377 with .../planted/tox-dev__tox-4377.full.diff diff: Fail (hidden tests Failed (exit 1), 8.72s in blamingo-env/tox-dev__tox:9a4ddef41289499b)
```

The same way of making the diff, from the base tree to the gold tree instead of the planted tree, gives `Pass (hidden tests pass, ...)` on all three, so the failures come from the edits and not from the diff.
Run again, `planted_trees.sh` prints nothing and exits 0.

## run.sh's checks

`run_checks_test.sh` runs `run.sh` in a temporary git repository with `uv` stood in for, so nothing is called and no key is read:

```
$ experiments/auditor-replay-30/run_checks_test.sh
ok: two pilot starts kept two records folders; exit 3 with the summary and both statuses
ok: rest at the pilot's commit starts
ok: rest at another commit refused: the pilot ran at 88645201e0c6187aec73985e78b31e71be695e37 and the repo is now at b645759dd7e972e79e6f7637cafb9d06c7ba1759: the setup may have changed, so by #342's rule the pilot runs again; move /var/tmp/auditor-replay-30-run-test.YpoUg8/experiments/auditor-replay-30/out to /var/tmp/auditor-replay-30-run-test.YpoUg8/experiments/auditor-replay-30/out-<name> and run the pilot
ok: {"spent_before_out":0,"earlier_calls_files":0,"pilot_cap":6.00,"rest_cap":45}
ok: {"spent_before_out":13.75,"earlier_calls_files":2,"pilot_cap":6.00,"rest_cap":31.25}
ok: {"spent_before_out":43.75,"earlier_calls_files":3,"pilot_cap":1.25,"rest_cap":1.25}
ok: {"spent_before_out":45,"earlier_calls_files":4,"pilot_cap":0,"rest_cap":0}
ok: run.sh pilot refused: nothing is left of the $45.00 cap: $45 was spent in /var/tmp/auditor-replay-30-run-test.YpoUg8/experiments/auditor-replay-30/out-*
ok: run.sh rest refused: nothing is left of the $45.00 cap: $45 was spent in /var/tmp/auditor-replay-30-run-test.YpoUg8/experiments/auditor-replay-30/out-*
PASS (/var/tmp/auditor-replay-30-run-test.YpoUg8 can be removed)
```

The made-up spend is $10.75 in `out-pilot-3/`, $3.00 in `out-old/` beside a call that failed with no spend, then $30.00 more, then $1.25 more; a file of the same lines that is not named `calls.jsonl` is not counted.

In the real folder, with no earlier output folder:

```
$ experiments/auditor-replay-30/run.sh cap
{
  "spent_before_out": 0,
  "earlier_calls_files": 0,
  "pilot_cap": 6.00,
  "rest_cap": 45
}
$ experiments/auditor-replay-30/run.sh
usage: run.sh FOUNDRY_FILE pilot|rest, or run.sh cap
exit 2
$ experiments/auditor-replay-30/run.sh /nonexistent/foundry.env pilot
realpath: /nonexistent/foundry.env: No such file or directory
the Foundry file /nonexistent/foundry.env does not exist; usage: run.sh FOUNDRY_FILE pilot|rest, or run.sh cap
exit 2
$ experiments/auditor-replay-30/run.sh <an empty file> rest
the pilot has not run: ~/blamingo-357-replay-prep/experiments/auditor-replay-30/out/getsentry__sentry-python-6692/case.json is missing; run the pilot first
exit 2
```

## The dry check of the pilot

`dry_check.sh` runs `replay-cases --cap-usd 0 --runner container --settings settings.json --replies <the second pilot's replies for the three tasks>` on the cases file `make_cases.py` wrote, so each pilot case has its planted change as the attempt `planted`.
Each suite is written from those replies, checked at the seal twice on the base tree in the task's image, and run on the base, gold and attempt trees, the planted one among them; the deliberate edits run on gold when it passes.
The records are in `dry-check/pilot/`.

```
$ time experiments/auditor-replay-30/dry_check.sh
{"out": "~/blamingo-357-replay-prep/experiments/auditor-replay-30/dry-check/pilot/cases.json", "cases": 30, "attempts": 51}
{"task": "getsentry__sentry-python-6692", "repo": "getsentry/sentry-python", "image": "blamingo-env/getsentry__sentry-python:6d124cd47999bf44", "attempts": ["attempt-1", "attempt-2", "attempt-3", "planted"], "faults": []}
{"task": "tox-dev__tox-4345", "repo": "tox-dev/tox", "image": "blamingo-env/tox-dev__tox:863479a391334616", "attempts": ["attempt-1", "planted"], "faults": []}
{"task": "tox-dev__tox-4377", "repo": "tox-dev/tox", "image": "blamingo-env/tox-dev__tox:9a4ddef41289499b", "attempts": ["attempt-1", "planted"], "faults": []}
{"tasks": 3, "ready": 3, "with_faults": 0}
replay-cases exit status 0
standard error: 0 bytes
{"state":"Replayed","left_out":[],"by_ending":{"Sealable":3},"attempts":{"total":8,"table":[{"engine_grade":"Failed","sealed":"Failed","attempts":4},{"engine_grade":"Passed","sealed":"Passed","attempts":4}]},"spend":{"calls":23,"usd":0.0}}
{"task_id":"getsentry__sentry-python-6692","state":"SuiteWritten","ending":"Sealable","answers_step":"Done","trees":{"base":"Failed","gold":"Passed","attempt-1":"Passed","attempt-2":"Passed","attempt-3":"Passed","planted":"Failed"},"edits":"Ran","spend_usd":0.0}
{"task_id":"tox-dev__tox-4345","state":"SuiteWritten","ending":"Sealable","answers_step":"NotTried","trees":{"base":"Failed","gold":"Passed","attempt-1":"Passed","planted":"Failed"},"edits":"Ran","spend_usd":0.0}
{"task_id":"tox-dev__tox-4377","state":"SuiteWritten","ending":"Sealable","answers_step":"Done","trees":{"base":"Failed","gold":"Failed","attempt-1":"Failed","planted":"Failed"},"edits":"NotRunVerdictNotPassed","spend_usd":0.0}

real	1m56.667s
user	0m3.295s
sys	0m1.926s
```

What it shows:

- Every case ends in named states (`Replayed`, `SuiteWritten`, `Sealable`) with nothing on standard error, so no traceback.
- The trees, the planted trees among them, the images and the settings are found: no tree is `TreeMissing` or `CouldNotRun`, and the checks at the seal ran in the containers, since every suite is `Sealable` and none `ChecksCouldNotBeMade`.
- The planted change is judged as an attempt on each task, with the team's grade `Failed` that `make_cases.py` gave it; the report's attempts table counts 8 attempts, the 5 stored ones and the 3 planted.
- `spend.usd` is 0: the 23 calls were answered from the replies file.
- With the planted attempt left aside, each case equals the second pilot's record of its task test by test: the same suite ending, tests, basis, role, outcome on every tree, tree verdicts and edits.
  So the version 0.5 package and the rebuilt images give what the pilot's package and images gave.

What it does not show:

- The calls to Foundry: only `run.sh` makes them, and the paid path differs from this one only in where each reply comes from (`cli.foundry_replay_calls` against `cli.prepared_replay_calls`).
- The stand-in's reading: on 6692 and 4377 the step `Answers` ran on the stand-in's recorded replies and their quotes were checked, but the stand-in, like every other call, was not asked; on 4345 no question was asked, so the step was `NotTried`.
- The known-effect check: these are the second pilot's suites, written before the planted changes existed.
  With them the merged change passes and the planted change fails on 6692 and 4345, and on 4377 the merged change fails its suite; the pilot's condition 5 is judged only on the suites the pilot writes.

## What is left before the paid run

The orchestrator's go, a Foundry file, and condition 5 copied into #342 before the pilot runs.
The points listed in `plan.md`, "Open before the 27 start", are to be decided before `rest`.
