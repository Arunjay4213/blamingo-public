# The auditor's replay of 30 tickets: the whole run of 2026-12-03 and its reading

## Purpose

Everything needed to run the replay of issue #342 on a Linux VM: the plan as of 2026-12-03 (`plan.md`), the images, the planted changes of the pilot's known-effect check, the runner settings, and one command per phase.
Two pilots called a model from this folder: the third, 24 calls, $2.66 (`out-pilot-3/`), and the fourth, 24 calls, $2.79 (`out/`).
The third did not meet conditions 3 and 5 (`pilot-3-reading.md`).
The fourth met all five; its reader asked that the report's handling of stored attempts that lack the agreed shape and `run.sh`'s commit rule be settled before `rest` starts (`pilot-4-reading.md`).
#403 settled both: the sealed tests judge every stored attempt and the shape is its own column (`plan.md`, "The agreed shape and the stored attempts"), and `rest` runs all 30 again after a change of the setup.
The whole run of all 30 tasks ran on 2026-12-03 from 17:06 to 19:01 UTC, 241 calls, $30.45 (`out/`); its results and the blind reading of its disagreements are in `results.md`, and the reading of the sealed failures the readers questioned is in `reading-unpassed.md`.
The records of the two earlier pilots are in `experiments/auditor-replay-30-2026-11`.

| File | What it is |
|---|---|
| `plan.md` | #342's plan brought up to date with the package on `main`, the known-effect check, the cost estimate, and what is open before the 27 start. |
| `status.md` | Which images were built, the cap test, and the dry check's real output. |
| `tasks.json` | The 30 task ids: `pilot` (3) and `rest` (27). |
| `settings.json` | The runner settings by repo that `replay-cases --settings` takes. |
| `images.json` | Task id to image tag, `image.now.tag` of each case; read by `preflight.py` and by `tree_outputs.py`. |
| `build_images.py` | Builds every task's image that is missing, one at a time, with the engine's build, from the kept base trees. |
| `image_status.json` | What the first `build_images.py` of 2026-12-03 did for each image. |
| `planted/` | Per pilot task: `<task>.diff`, the planted edit against the gold tree; `<task>.full.diff`, the whole change from the base tree; `<task>.team-grade.txt`, the engine's grade of it on the team's tests; and `planted.json`, the sentence each edit breaks. |
| `planted_trees.sh` | Makes `<trees>/<task>/attempts/planted` for each pilot task, its full diff and its team grade, each only when missing. |
| `make_cases.py` | Writes the one cases file the replay reads: the 30 cases, each pilot case with the attempt `planted`. |
| `preflight.py` | Checks, with no model call, that each task's case, trees, image and settings are there. |
| `run.sh` | The paid run: `pilot`, then `rest`; `run.sh cap` prints the caps and spends nothing. |
| `run_checks_test.sh` | Checks `run.sh`'s cap, its records per start, its exit when `tree_outputs.py` fails, its refusal of `rest` before the pilot, and its setup check (a change of `*.md` files, records, or code the run does not read is no change; an uncommitted or untracked file of the setup is refused; a change of the setup or of a cases file's hash moves `out/` aside, all 30 run, and the moved spend counts against the cap), in a temporary git repo with `uv` stood in for: no spend, no key. |
| `dry_check.sh` | Runs `replay-cases` on the pilot's three tasks, planted changes included, with `--cap-usd 0` and the replies the model gave in the second pilot: no call, no key read. |
| `dry-check/pilot/` | The dry check's cases file, replies, records and report. |
| `out/` | Written by `run.sh`: the whole run's records of 2026-12-03, all 30 tasks, at commit b85500e. |
| `out-moved-20261203T170632Z-dDpt/` | The fourth pilot's records of 2026-12-03, at commit f0c39be, moved aside by `rest` because the setup changed after it; its spend counts against the cap. `replay-totals` refuses it, because its tox-4377 record holds the verdict `AgreedShapeMissing`, which the replay no longer gives (decision 214). |
| `results.md` | The whole run's results, #342's expectations against them, and the blind reading of the 17 disagreements. |
| `reading-30/` | The blind readers' packets' script and key, and both readers' answers. |
| `seal-checks/` | `measure_literals.py`, which runs the literal check of PR #428 over the run's 30 recorded suites with no model call (`uv run --project auditor python experiments/auditor-replay-30/seal-checks/measure_literals.py experiments/auditor-replay-30/out`), and its output: with the answers as the writer now gets them it refuses tox 4048, 4332 and 4334 and holds on the other 27, and with the answers of the run only tox 4048; and `dry_4388.py`, the no-spend dry run of the stand-in's requirement review on tox 4388; and `measure_inputs.py`, the measurement of #431 over the 33 recorded suites of five ways a script could check the texts a test gives the code, none of which refuses only the bad suites (`auditor/README.md`, Known issues). |
| `out-pilot-3/` | The third pilot's records of 2026-12-03, at commit 2819d73. |
| `pilot-3-reading.md` | The independent reader's reading of the third pilot, and the five conditions against it. |
| `pilot-4-reading.md` | The independent reader's reading of the fourth pilot, the five conditions against it, and how many stored attempts lack the agreed shape. |
| `reading-unpassed.md` | The 30-ticket run's 12 sealed tests the merged change did not pass and its 2 attempts that passed the team's tests and failed the sealed tests, each traced to the suite, the setup or the change. |

## Run

On a Linux VM, each command from the repo root.
The trees must be under `/var/tmp/auditor-replay-30/` and the engine's runs under `~/blamingo-runs/`.

```
nice -n 10 uv run --project engine python experiments/auditor-replay-30/build_images.py   # builds only what is missing
experiments/auditor-replay-30/planted_trees.sh                                            # makes only what is missing
experiments/auditor-replay-30/run_checks_test.sh                                          # no spend
experiments/auditor-replay-30/dry_check.sh                                                # no spend
experiments/auditor-replay-30/run.sh cap                                                  # prints the caps
experiments/auditor-replay-30/run.sh <foundry file> pilot                                 # the three and their planted changes
experiments/auditor-replay-30/run.sh <foundry file> rest                                  # all 30
```

`run.sh` refuses to start without the Foundry file's path, and never reads it: only the auditor's `foundry.py` does.
The cap is $45.00 for the whole replay: `run.sh` takes off it the spend of every `calls.jsonl` under an earlier output folder `out-*/` beside it, and `replay-cases` counts what `out/` already holds; the pilot gets at most $6.00 of it.
A start with nothing left of the cap is refused.
`run.sh ... rest` refuses to start until the pilot's three records are in `out/`, unless a `rest` start is already recorded there.
The setup is what the run reads: `auditor/`, this folder and `experiments/auditor-replay-30-2026-11/tree_outputs.py`, except `*.md` files and the run's own records (`out/` and `out-*/` beside it), and the engine's two cases files by hash.
Both phases refuse to start while a file of the setup is not committed or not tracked, so the commit a start records is the setup it ran.
`rest` then compares `HEAD` with the commit, and the cases files' hashes with those, of every start recorded in `out/starts/`; a change elsewhere in the repo (`site/`, `server/`, `engine/`, `docs/` and the like) is not a change of the setup.
With no change, the records in `out/` are read back, the pilot's three among them.
With a change, `out/` is moved to `out-moved-<time>/`, whose spend then counts against the cap, and all 30 run, the pilot's three again with their planted changes, as #342's rule asks.
It prints which, `setup Unchanged ...` or `setup Changed ...` with the files, and records it in the start's `setup.json` as `setup_since_out` and `moved_out_to`.
It refuses when a recorded start's commit is not in the repo, since then whether the setup changed cannot be told.
The pilot's five conditions (`plan.md`) are checked by a person or an independent reader before `rest` is given.
Each start writes its records into its own new folder `out/starts/<phase>-<time>-<4 random characters>/`, so no start overwrites another: `setup.json`, `cases.json`, `preflight.jsonl`, `report.printed.json`, `stderr.txt` and `tree-outputs.txt`.
Each start runs `make_cases.py` and `preflight.py` and stops on any fault, then `replay-cases`, then `tree_outputs.py` of the earlier folder for the reader; it prints the summary and both exit statuses, and exits non-zero when either failed.
To run only the pilot again after a change of the setup, move `out/` to `out-<name>/` beside it first; its spend then still counts against the cap, and a case whose record is in `out/` is read back and never run again.
The auditor's environment is made at `/var/tmp/auditor-replay-30-env` (`UV_PROJECT_ENVIRONMENT`), since `auditor/.venv` is not ignored by git.

## Verify

1. `nice -n 10 uv run --project engine python experiments/auditor-replay-30/build_images.py --status <scratch file>` ends with `"by_state": {"Present": 22}` once every image is there.
2. `experiments/auditor-replay-30/planted_trees.sh` prints nothing once the planted trees, diffs and grades are there.
3. `experiments/auditor-replay-30/run_checks_test.sh` ends `PASS`.
4. `experiments/auditor-replay-30/dry_check.sh` prints `replay-cases exit status 0` and a report whose `state` is `Replayed`, with each of the three cases `SuiteWritten`, no tree `CouldNotRun`, and `spend.usd` 0.
   Its real output is in `status.md`.
5. `experiments/auditor-replay-30/run.sh` with no argument, with a Foundry file that does not exist, or with `rest` before the pilot has run, exits 2 and writes nothing.

## Contracts

- Inputs: the engine's `cases.json` of `~/blamingo-runs/getsentry__sentry-python/v3` and `~/blamingo-runs/tox-dev__tox/v1` (`engine/README.md`, section cases.json), whose sha256 `plan.md` records, and the trees `/var/tmp/auditor-replay-30/<task>/{base,gold,attempts/<id>}` (`auditor/README.md`, section The replay over the engine's cases).
- The cases file `make_cases.py` writes is the engine's form; each pilot case has one more attempt with `id` and `label` `planted`, `model` `hand edit`, `diff`, `grade` (the team's tests' verdict) and `grade_detail`.
- `settings.json` is the form `replay-cases --settings` takes: repo to `python`, `user`, `environment`.
- `out/` holds what `replay-cases` writes (`<task>/calls.jsonl`, `<task>/case.json`, `report.json`), a folder under `starts/` per start, and `<task>/outputs/<tree>.txt` and `<task>/team_change.diff` from `tree_outputs.py`.
- Every folder `out-*/` beside `run.sh` is an earlier output folder of this replay, and every `calls.jsonl` under it counts against the cap.

## Known issues

- `run.sh`'s setup check does not see the trees and images under `/var/tmp` and in Docker.
  After `rest` moves `out/` aside, the move is a change of the working tree that is committed with the run's records.

- The trees and the images live only on a Linux VM, in `/var/tmp` and in Docker.
  The trees were made by the engine's `case-checkout` on 2026-11-24, and the script that made them was lost with a scratch folder.
  A lost tree is made again by hand with `blamingo-engine case-checkout` (`--base`, `--without-tests` for gold, `--attempt ID`), and a lost planted tree by `planted_trees.sh`.
- On 2026-12-03 Docker's build cache still held the layers of the November builds, so each image took 3 to 18 seconds.
  An image built with no cache installs again from the package index, by the base commit's date or lock file, and has the same key.
  Nothing checks that it holds the same versions as the pilots' image, but the engine's build record under `~/blamingo-runs/<repo>/images/builds/` lists them.
- An image's build that failed once leaves a record `BuildFailed` under `~/blamingo-runs/<repo>/images/<key>.json`, and the engine does not try it again until that record is removed.
- A call that Foundry bills and the Anthropic SDK then fails on is raised as the SDK's error with no spend recorded (`auditor/src/blamingo_auditor/foundry.py`, lines 56 and 57), so the ledger, and the cap, can be below what was billed.
- The bound of one call past the cap, about $0.36, rests on the six cases of the two pilots only.
- `nice` lowers only the client's priority: Docker builds and runs the containers in its own daemon.
- `user` is `1000:1000`, the uid and gid of `ubuntu` on a Linux VM; another machine needs its own.
- `planted_trees.sh` and `run_checks_test.sh` leave their scratch folders under `/var/tmp` (`auditor-replay-30-planted-git.*`, `auditor-replay-30-run-test.*`); they can be removed by hand.
- `run_checks_test.sh` stands in for `replay-cases`, so it does not show that `replay-cases` counts what `out/` already holds; that is the package's contract (`auditor/README.md`, section The replay over the engine's cases).
