# The auditor's second replay: 25 tickets on zarr-python, conan and moto, done

## Purpose

The second replay of issue #458: the plan (`plan.md`), the draw of the 30 tasks, the trees and images, the planted changes of the pilot's known-effect check, the runner settings, one command per phase, the run's records and its results.
It follows the first replay, `experiments/auditor-replay-30`, on repos that replay did not use.
The replay is done: three pilots, then 22 of the 27 other tasks in two batches under Arunjay's option B, 25 cases in all, 252 calls, $37.93 of the $50.00 cap (`results.md`).

| File | What it is |
|---|---|
| `results.md` | The results: cost, endings, the merged change, the stored attempts by repo and model, the known-effect check, plan.md's two measures against the first replay, each disagreement's cause and the faults of the auditor's own steps. |
| `results_totals.sh`, `results-totals.txt` | Prints every number of `results.md` from the records with the auditor's `replay-totals`, with no model call, and its output of 2026-12-08. |
| `rest-batch-1.md` | Batch 1 of the rest: the 8 cases, their cost and the stop rule after them. |
| `out/` | The 25 cases' records (pilot 3 and both batches); `out-moved-*/` hold pilots 1 and 2. |
| `plan.md` | The repos and why, the draw, the setup, the pilot and its five conditions, the known-effect check, the report table of #342, the expectations, what the run cannot observe, and the cost estimate. |
| `status.md` | Which images were built, the gold check of the planted changes, the test of `run.sh`, and the dry check's real output. |
| `draw_tasks.py` | Draws the 30 tasks and the pilot's 3 with the seeds in `plan.md` and writes `tasks.json`. |
| `tasks.json` | The seeds, the pool's size, and the 30 task ids: `pilot` (3) and `rest` (27). |
| `make_trees.sh` | Makes every task's base, gold and kept attempt trees with the engine's `case-checkout`, each only when missing. |
| `settings.json` | The runner settings by repo that `replay-cases --settings` takes, with `import_paths` for zarr-python's `src/` layout. |
| `images.json` | Task id to image tag, `image.now.tag` of each case; read by `preflight.py` and by `tree_outputs.py`. |
| `build_images.py` | Builds every task's image that is missing, one at a time, with the engine's build, from the base trees. |
| `image_status.json` | What `build_images.py` did for each image on 2026-12-07. |
| `planted/` | Per task of the known-effect check (conan 20208, 20385, 20472) and moto 10070, which left it on 2026-12-08: `<task>.diff`, the planted edit against the gold tree; `<task>.full.diff`, the whole change from the base tree; `<task>.team-grade.txt`, the engine's grade of it on the team's tests; `planted.json`, the sentence each edit breaks (moto's entry says why it left, and `make_cases.py` reads entries of pilot tasks only). Scripts, none a test and none read by a suite: `conan-io__conan-20385.screen.py`, the screen of `pilot-3.md`, and `<task>.effect.py`, each edit's effect on the issue's case, with their outputs `.screen.txt` and `.effect.txt`; `run_on_trees.sh TASK SCRIPT TREE...` runs one in the task's image on its trees. |
| `reading-pilot-2.md`, `reading-pilot-3.md`, `reading-rest-batch-1.md`, `reading-rest-batch-2.md`, `reading/` | The independent readings of pilots 2 and 3 (condition 3) and of the rest's two batches, and the scripts they ran in the tasks' images (with `planted/run_on_trees.sh`) to see the tickets' own calls on each tree, one per task, named `<repo>_<number>_<case>.py`; none is a test and no suite reads them. |
| `planted_trees.sh` | Makes `<trees>/<task>/attempts/planted` for each pilot task, its full diff and its team grade, each only when missing. |
| `make_cases.py` | Writes the one cases file the replay reads: the 30 cases with their attempts of the variant `none`, each pilot case with the attempt `planted`. |
| `preflight.py` | Checks, with no model call, that each task's case, trees, image and settings are there; with `--imports`, that the image imports the repo's package from the gold tree. |
| `run.sh` | The paid run: `pilot`, then `rest [N]` in batches; `run.sh plan ...` says what a start would read back and run, and `run.sh cap` prints the caps; neither spends nor writes. |
| `case_inputs.py` | Gives each case's own inputs by sha256, its case object and its trees, which `run.sh` records per start and compares to read a case back. |
| `run_checks_test.sh` | Checks `run.sh`'s cap, its records per start, its refusal of `rest` before the pilot, its setup check, its read-back case by case (the change of 2026-12-08 among them) and the rest's batches, in a temporary git repo with `uv` stood in for: no spend, no key, about 4 minutes, most of it hashing the trees. |
| `pilot-1.md`, `pilot-2.md`, `pilot-3.md` | The pilots: what ran, the cost and the five conditions; `pilot-3.md` also holds the screen of conan 20385 and its planted change's effect. |
| `dry_check.sh` | Runs `preflight.py --imports` on the 30, then `replay-cases` on the 30 with `--cap-usd 0` and an empty replies file: no call, no key read. |
| `dry-check/` | The dry check's preflight lines, report and standard error; its cases file and `out/` are made again by each run and left out of git (`.gitignore`), so `run.sh` does not count them as files of the setup that are not committed. |

## Run

On a Linux VM, each command from the repo root.
The trees are under `/var/tmp/auditor-replay-2/` and the engine's runs under `~/blamingo-runs/`.

```
python3 -I experiments/auditor-replay-2/draw_tasks.py                                    # writes tasks.json; the same seeds give the same draw
experiments/auditor-replay-2/make_trees.sh                                                # makes only what is missing
nice -n 10 uv run --project engine python experiments/auditor-replay-2/build_images.py    # builds only what is missing
experiments/auditor-replay-2/planted_trees.sh                                             # makes only what is missing
experiments/auditor-replay-2/run_checks_test.sh                                           # no spend
experiments/auditor-replay-2/dry_check.sh                                                 # no spend
experiments/auditor-replay-2/run.sh cap                                                   # prints the caps
experiments/auditor-replay-2/run.sh <foundry file> pilot                                  # the three and their planted changes
experiments/auditor-replay-2/run.sh plan rest 8                                           # what batch 1 would read back and run; no call, no write
experiments/auditor-replay-2/run.sh <foundry file> rest 8                                 # batch 1: the first 8 of the 22
experiments/auditor-replay-2/run.sh <foundry file> rest 14                                # batch 2: the other 14
experiments/auditor-replay-2/run.sh <foundry file> rest                                   # every one of the 22 not yet in out/
```

`run.sh` works as the first replay's does (`experiments/auditor-replay-30/README.md`, Run), with these values:

| | Value |
|---|---|
| Cap of the whole replay | $50.00, less the spend of every `calls.jsonl` under an earlier output folder `out-*/` beside it |
| Cap of the pilot | $6.00, or less when less is left |
| Cases files, recorded by sha256 in each start's `setup.json` | `~/blamingo-runs/{zarr-developers__zarr-python,conan-io__conan,getmoto__moto}/v1/cases.json` |
| The setup, which must be committed before a start | `auditor/`, this folder and `experiments/auditor-replay-30-2026-11/tree_outputs.py`, except `*.md` files and `out/` and `out-*/` |
| The auditor's environment | `/var/tmp/auditor-replay-2-env` (`UV_PROJECT_ENVIRONMENT`) |

`run.sh` never reads the Foundry file; only the auditor's `foundry.py` does.
`run.sh ... rest` refuses to start until the pilot's three records are in `out/`.
Its tasks are the pilot's three and the first `rest_count` (22) of `tasks.json`'s `rest_order`, the seeded order (`plan.md`, The rest); with N, only the first N of those 22 that have no `case.json` in `out/` run, and the ones that have one are read back, so each start's report covers every case so far.
What a start reads back from `out/` is decided in two steps, against every start recorded in `out/starts/`.
A change of what every case reads (`auditor/`, `tree_outputs.py`, `settings.json`, the cases files by hash, the replay's arguments) moves `out/` aside to `out-moved-<time>/`, and the phase runs from an empty `out/`.
Otherwise each case of the phase is read back when its own inputs (`case_inputs.py`: its case object as `make_cases.py` writes it, and its trees) are those of the last start that ran it; a case whose inputs changed is moved to `out-moved-<time>/<task>/` and runs again, and a case with no records runs.
A start recorded before `case_inputs.py` existed, such as pilot 2's, gives a case's object from its own `cases.json`, and its trees are taken as unchanged.
Each start's `setup.json` records `case_inputs`, `cases_read_back`, `cases_run_again` and `cases_new`.
Every spend moved aside counts against the $50.00 cap, and a pilot's cap stays the smaller of what is left and $6.00, which counts what `out/` already holds.

## Verify

1. `python3 -I experiments/auditor-replay-2/draw_tasks.py --out <scratch file>` writes the same ids as `tasks.json`.
2. `nice -n 10 uv run --project engine python experiments/auditor-replay-2/build_images.py --status <scratch file>` ends with `"by_state": {"Present": 27}`.
3. `experiments/auditor-replay-2/make_trees.sh` and `experiments/auditor-replay-2/planted_trees.sh` print nothing once every tree, diff and grade is there.
4. `experiments/auditor-replay-2/run_checks_test.sh` ends `PASS`.
5. `experiments/auditor-replay-2/dry_check.sh` prints `preflight.py exit status 0` with `{"tasks": 30, "ready": 30, "with_faults": 0}`, and `replay-cases exit status 0` with a report whose `state` is `Replayed`, `left_out` empty, 30 cases all `StepFailed` (the empty replies file answers no call), 93 attempts, 153 trees `NoSealedSuite` and `spend.usd` 0.
   Its real output is in `status.md`.
6. `experiments/auditor-replay-2/run.sh` with no argument, or with a Foundry file that does not exist, exits 2 and writes nothing; `run.sh cap` prints the caps.
7. `experiments/auditor-replay-2/results_totals.sh` prints, in about 20 seconds and with no model call, the same output as `results-totals.txt`, whose last line is `{"the_replay":{"calls":252,"usd":37.9277},"cap_usd":50}`.

## Contracts

- Inputs: the engine's `cases.json` of `~/blamingo-runs/zarr-developers__zarr-python/v1`, `~/blamingo-runs/conan-io__conan/v1` and `~/blamingo-runs/getmoto__moto/v1` (`engine/README.md`, section cases.json), whose sha256 `plan.md` records, and the trees `/var/tmp/auditor-replay-2/<task>/{base,gold,attempts/<id>}` (`auditor/README.md`, section The replay over the engine's cases).
- The cases file `make_cases.py` writes is the engine's form, with only the attempts whose `variant.name` is `none`; each pilot case has one more attempt with `id` and `label` `planted`, `model` `hand edit`, `diff`, `grade` (the team's tests' verdict) and `grade_detail`.
- `settings.json` is the form `replay-cases --settings` takes: repo to `python`, `user`, `environment`, and `import_paths`.
- `tasks.json` has `task_seed`, `pilot_seed`, `pool`, `pilot`, `rest` (the 27, sorted), `rest_order` (the 27 in the seeded order) and `rest_count` (22); `draw_tasks.py` leaves the tasks of its `OUT_OF_THE_CHECK` out of the pilot.
- `run.sh plan` prints one JSON object: `state` `Planned`, `phase`, `setup_since_out`, `cases_read_back`, `cases_run_again`, `cases_new`, `cap_usd` and `tasks`.
- A start's `setup.json` has `case_inputs`, task to `{"case": sha256, "trees": sha256}`, which a later start compares; a start of before 2026-12-08 has none.
- `out/` holds what `replay-cases` writes, a folder under `starts/` per start, and the outputs of `tree_outputs.py`, as in the first replay; every folder `out-*/` beside `run.sh` is an earlier output folder whose spend counts against the cap.

## Known issues

- The trees and the images live only on a Linux VM, in `/var/tmp` and in Docker; `run.sh` sees a change of a case's trees only against a start that recorded them, and never a change of an image.
  A lost tree is made again by `make_trees.sh`, a lost planted tree by `planted_trees.sh`, and a lost image by `build_images.py`.
- An image built again with no cache installs again from the package index, by the base commit's date or lock file, and has the same key; nothing checks that it holds the same versions.
- 29 of the 30 cases have `image.same_key` false: the repo configs changed after Validate, so the image is not the one Validate ran in.
  The merged change, made into a diff as the planted ones are, passes the team's tests in today's image on the three pilot tasks (`status.md`); the other 27 are not checked so.
- `blamingo-engine cases` rewrites `cases.json` whole and reads GitHub again, so running it after the pilot can change a cases file's hash, which `run.sh` counts as a change of what every case reads, so all 30 run again.
- The pilot holds no zarr-python task (`plan.md`), so zarr-python's runner settings meet a sealed test only in the 27.
- `user` is `1000:1000`, the uid and gid of `ubuntu` on a Linux VM; another machine needs its own.
- The scripts leave scratch folders under `/var/tmp` (`auditor-replay-2-planted-git.*`, `auditor-replay-2-run-test.*`, `auditor-replay-2-dry-check-out.*`); they can be removed by hand.
- Every known issue of the first replay's `run.sh` and ledger applies here too (`experiments/auditor-replay-30/README.md`, Known issues): a call Foundry bills and the SDK then fails on is not in the ledger, and the bound of one call past the cap rests on the first replay's calls.
