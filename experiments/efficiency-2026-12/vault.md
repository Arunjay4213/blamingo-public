# The vault stages' overhead: each step before and after the auditor, and what was cut

Part of #543, item 6 of `baseline.md`, decision 220 (`docs/DECISIONS.md`).
It spent $0: no model call and no new vault run.
Every "before" number comes from the 60 recorded runs of the vault repo, 2026-12-03 to 2026-12-08, read with `gh api` (`data/vault_runs.json`, and the job logs `vault_runs.py` saved in the baseline's scratch folder), or from the copy of the server's database that `baseline.md` names.
Every "after" number is an estimate from those step times, not a measurement; the orchestrator runs the real end-to-end check after deploy.

## How the step times were read

The GitHub API gives each step's time in whole seconds, so each step was timed from the job log's own timestamps (0.1 microsecond resolution).
A step starts at its `##[group]Run <action or command>` line and ends where the next one starts; the setup action's three inner steps (`Install uv`, `Install the auditor`, `Check the tools`) are split the same way.
"Runner start" is from the run's `created_at` to the log's first line: GitHub's queue and the runner's boot.
"Status update" is from the log's last line to the run's `updated_at`, when GitHub's list of runs shows it `completed`.
The server's steps come from `job_steps` of the database copy; "poll lag" is from the run's `updated_at` to the end of the server's `WaitForRun`.

The script that split the logs (`steps.py`, 90 lines) and the one that read the database (`poll_lag.py`) were run from `~/blamingo-effvault-scratch`; the markers above are all they match on.

## Before: each step of a stage, in seconds

Medians of the runs with the image steps and prepared replies (10 starts, 9 of which reached the auditor, 8 seals, 24 judges), and build 5's three runs with the real model on this repo (`t20261207-9`: start `47947034800`, seal `47947535590`, judge `48023188889`).

| Step | Start, median | Seal, median | Judge, median | Build 5 start | Build 5 seal | Build 5 judge |
|---|---|---|---|---|---|---|
| Server: `Dispatch` | 1.5 | 1 | 1 | | | |
| GitHub: runner start (queue, boot) | 7.0 | 6.5 | 6.5 | 6.2 | 6.5 | 6.0 |
| Set up job (action downloads) | 1.4 | 0.9 | 1.0 | 0.9 | 0.9 | 1.7 |
| Check out `main` | 1.4 | 1.1 | 1.1 | 1.2 | 0.9 | 4.8 |
| Check out `vault-data` | 0.7 | 0.8 | 0.7 | 0.8 | 0.7 | 0.5 |
| Download setup-uv | 0.6 | 0.7 | 0.6 | 0.3 | 0.4 | 0.3 |
| Install uv (of which the "latest" lookup, all 60 runs: 0.41) | 1.5 | 1.6 | 1.4 | 1.5 | 1.3 | 1.3 |
| `uv sync` of the auditor | 0.7 | 0.5 | 0.6 | 0.8 | 0.7 | 0.8 |
| Check the tools | 0.05 | 0.04 | 0.05 | 0.06 | 0.05 | 0.04 |
| `prepare.sh` | 1.8 | 1.4 | 2.2 | 3.3 | 3.1 | 5.0 |
| Image plan | 0.05 | 0.06 | 0.05 | 0.07 | 0.07 | 0.05 |
| Image cache restore (43 to 58 MB) | 1.3 | 1.3 | 1.3 | 1.3 | 1.3 | 1.1 |
| Image build or load (`docker load` on a hit) | 8.2 | 8.6 | 5.3 | 8.1 | 7.8 | 2.9 |
| `needs_lean.sh` (judge) | | | 0.02 | | | 0.02 |
| **Before the auditor, runner** | **28.1** | **23.5** | **23.7** | | | |
| The auditor (`scripts/<job>.sh`) | 2.9 | 6.1 | 6.3 | 71.0 | 319.7 | 886.4 |
| `commit.sh` | 1.9 | 2.0 | 1.8 | 2.0 | 1.9 | 1.9 |
| Post steps | 0.8 | 0.7 | 0.6 | 1.2 | 1.1 | 0.7 |
| GitHub: status update | 3.1 | 2.5 | 2.5 | 2.3 | 1.6 | 1.6 |
| **After the auditor, runner** | **5.8** | **5.1** | **5.1** | | | |
| Server: poll lag | 4 | 7 | 7 | | | |
| Server: `ReadResult` | 0 | 0 | 0 | | | |
| Server: `PostSealedCheck` | | | 2 | | | |

The server's steps are in whole seconds, as the database keeps them; with the real model the poll lag was 8 (start, 4 runs), 6 (seal, 3) and 1 (judge, 1), and its range over all 47 jobs that read a result is 0 to 11 s, as a poll every 10 s gives.
Build 4's judge (`47040873619`) is the one run that installed Lean: restore 0.3 s (a miss), install 17.7 s, save 7.1 s.
So a stage costs about 37 to 39 s besides its auditor, about 115 s for a task's start, seal and one judge.

## What was cut

| Cut | Kind (decision 220) | Saved, estimate | Evidence |
|---|---|---|---|
| A start no longer downloads or loads the cached image. In `start.yml` the image's cache step is `lookup-only: true` and the build step runs only when `cache-hit` is not `true`. | Skipping work an earlier result already fixed | about 9 s per start on a hit: the load's 8.2 s (median; 8.1 s for build 5) and the restore's 1.3 s, less the lookup it still makes (0.35 s, the restore of a miss) | `job-start` has no option to run a container (`--image`, `--runner`), and `start.sh` gives it none; a hit under the plan's exact key is an archive that a run that succeeded saved after `docker save` succeeded. On a miss nothing changes: the start builds the image and the cache saves it. actions/cache at the pinned commit sets `cache-hit` on a lookup-only hit and does not save on a hit (`src/restoreImpl.ts`, `src/saveImpl.ts` at `5a3ec84`). |
| `prepare.sh` fetches the base, and for a judge the head with it, in one shallow fetch, and asks whether the url can be reached (`git ls-remote`) only when that fetch fails. | Fewer round trips; the same commits fetched | about 0.3 s per stage (one SSH connection to GitHub took 0.31 to 0.34 s from a Linux VM), and for a judge on this repo about 1.5 s: its separate second fetch sent the whole tree again | On this repo, base `c423e63~6` and head `c423e63`, the fetched pack fell from 29.7 MB in 2 packs to 14.8 MB in 1, and the base and head checkouts and the `git diff --binary` that `judge.sh` writes are byte-identical before and after (176,094 bytes). Over `file://` on a Linux VM `prepare.sh judge` took 7.5 s before and 4.0 s after. Build 5's judge spent 5.0 s in `prepare.sh` against 3.1 to 3.3 s for its start and seal, which fetch one commit. |
| The setup action installs uv 0.13.13, the version 50 of the 60 recorded runs used (the other 10 used 0.13.12), instead of looking up the latest. | The same tool, without a lookup | 0.41 s per stage (median of the lookup in all 60 runs, 0.19 to 0.82 s) | `uv sync --frozen` installs the auditor from its lock either way; the pin also stops the uv version from changing between runs, which it did on 2026-12-07. |
| The server polls the list of runs every 2 s instead of 10, sending the last answer's `ETag` as `If-None-Match`; an unchanged list comes back `304` and the last answer is reused. | A shorter poll where the rate limit allows | about 4 s per stage: the poll lag falls from a mean of 5 s plus the call to a mean of 1 s plus the call | See "Requests per hour" below. |

Per task, with a cache hit at the start:

| Stage | Before, besides the auditor | Saved | After, estimate |
|---|---|---|---|
| Start | 39 s | 9 + 0.3 + 0.4 + 4 = about 14 s | about 25 s |
| Seal | 37 s | 0.3 + 0.4 + 4 = about 5 s | about 32 s |
| Judge, prepared replies' tiny repo | 39 s | 0.7 + 0.4 + 4 = about 5 s | about 34 s |
| Judge, this repo | 39 s | 1.5 + 0.4 + 4 = about 6 s | about 33 s |
| A task: start, seal, one judge | about 115 s | about 25 s | about 90 s, 1.3 times faster |

The e2e task of `run.sh` (start, seal and three judges on the fixture branches) saves about 14 + 5 + 3 × 5 = 34 s.

## Requests per hour against GitHub's limit

The vault token is the Linux VM's gh token (`vault-repo/setup.sh`, step 9), so its 5000 requests an hour are shared with every `gh` call on a Linux VM.
At most one vault job runs at a time (`store.claim_next`), and a running vault job sends one request per poll.

| | Requests sent per hour while a vault job runs | Counted against the limit | Per task (build 5's three stages, 1364 s of runs) |
|---|---|---|---|
| Before: every 10 s, no `ETag` | 360 | 360, 7% of 5000 | about 137 counted |
| After: every 2 s with `ETag` | 1800 | only the `200` answers: the first look, and one at each change of the run's status (listed, in progress, completed), so about 4 per stage | about 680 sent, about 12 counted |
| After, if GitHub sent no `ETag` | 1800 | 1800, 36% of 5000 | about 680 counted |

GitHub does not count a `304` answer to a conditional request against the primary rate limit.
Checked on 2026-12-09 with the Linux VM's gh, read-only:
the vault's list of `judge.yml` runs asked for twice, the second time with the first answer's `ETag`, got `200` then `304`, and the remaining limit stayed at 4953;
an in-progress run of another repo (`python/cpython` run `48200154657`) asked for every 2 s for 3.5 minutes with its `ETag` got one `200` and 89 `304` answers, and the limit fell only by what other `gh` calls on a Linux VM used meanwhile.
At 30 requests a minute the poll stays far under GitHub's secondary limit of 900 points a minute for REST calls.

## What was not cut, and why

| Item | Seconds | Why it stays |
|---|---|---|
| GitHub's queue, the runner's boot, the run's status update | about 9 to 10 per stage | GitHub's own, while each stage is its own job on GitHub's runner. |
| Loading the image in seal and judge | 5 to 8.6, plus the 1.3 s restore | The auditor starts the target's containers soon after it starts, so the image must be loaded first. Loading it in the background during the setup action would save at most the setup's 2.6 s, but needs a process that outlives its step and a new failure path. |
| A cache of uv's downloads | `uv sync` takes 0.5 to 0.8 s | Restoring a cache costs about as much (the image's 43 to 58 MB took a median 1.3 s), so nothing is saved. |
| A sparse checkout of `main` | its fetch is about 0.5 s of 1.1 to 1.4 | `main` holds about 2.7 MB of files; the job does not read the auditor's `tests/` and `probes/` (1.1 MB), so a sparse, blob-filtered checkout would save at most about 0.2 s, against a file list that must follow what `uv sync` of the auditor needs. |
| A sparse checkout of `vault-data` | 0.7 | The auditor reads all of `vault/`, and `commit.sh` adds `vault/` and `open/`; it is already a depth-1 fetch. |
| Lean | 0 on a judge with no rule to prove | Its archive is already cached under its exact sha256 and skipped when no rule needs proving. |
| `commit.sh`, the post steps | about 2.6 | The push to `vault-data` is the result; the post steps take the token back out of the checkouts. |
| GitHub's `workflow_run` webhook in place of the poll | the remaining poll lag, about 1 s plus the call | The app is not installed on the vault repo, which the server reaches with the vault token alone (#352). |
| The checkout of `main` at 3 to 5.7 s in 15 of the 60 runs, build 5's judge among them | up to 4.5 | About 3.5 s pass between the step's start and its first output, before any git command (run `48025800563`: 28.31 to 31.78): the first node action starting on a fresh runner, which any first action pays. |

So the overhead does not reach 5x.
After these cuts about 90 s a task remains, about a third of it GitHub's queue, boot and status updates, and most of the rest steps each stage needs because each stage is a new GitHub job on a new runner.
A 5x cut, to about 23 s a task, would need the stages not to start a new job each, such as a runner that stays up between stages, which changes what each job can read and is outside the allowed kinds.

## Nothing the auditor is given or outputs changes

- The auditor gets the same command lines, files and image: no script that runs it changed, and the start's auditor never got an image.
- The image's plan and key are unchanged, so seal and judge restore and load the same archive.
- `prepare.sh` gives the same states and exit codes: a url that cannot be reached still exits 3 with nothing written, and a judge whose base and head are both missing is still `BaseNotFound`, since a failed fetch falls back to asking for each commit in turn, the base first. A new test, `test_a_url_that_cannot_be_reached_writes_nothing_and_a_judge_names_a_missing_base_before_its_head`, holds both, with a base missing beside a head that exists, a head missing, and a head equal to its base.
- The checkouts and the change are byte-identical before and after on this repo (see the table of cuts).
- The server reads the same list of runs: a `304` means GitHub's answer is the one it last sent with that `ETag`. `server/tests/test_vault_poll.py` holds both kinds of answer, and the frozen fake, which sends no `ETag`, still runs every vault job of the server's suite through the plain GET.
- The security properties of `vault-repo/README.md` stand: no step got a secret or an input it did not have, the environment and deploy keys are unchanged, and the image steps still hold no secret (`test_template.py` and the frozen `test_target_image.py` pass unchanged).

One behaviour changes, in a double fault only: on a cache hit a start no longer finds out itself that the cached archive cannot be loaded.
The seal then finds it, builds the image again as every job does on a bad archive, and ends `ImageNotBuilt` only if that build fails too, after the start's model calls were made.
That needs an archive that was saved by a run that succeeded and passed the cache's own check on download, yet does not load, and a build of the same lock files that fails; it is in `vault-repo/README.md`, Known issues.

The tests, on a Linux VM on 2026-12-09:

```
$ cd vault-repo && python3 ../tools/run_tests.py tests
Ran 60 tests in 65.328s with 8 workers
OK

$ cd server && uv run pytest -q -n auto --dist worksteal
221 passed in 160.83s (0:02:40)
```

The vault-repo suite includes `test_this_repo.py`, which runs this repo's start, seal and two judges through `prepare.sh`, both image steps and each job script with prepared replies, and the e2e parts (`test_e2e_parts.py`, the client against the connector's fake server).

## Measured after the deploy

The end-to-end run of 2026-12-09 (`../build2-e2e-2026-12-09/`, at `f5268c8`) used the new workflows; compared with the end-to-end run of 2026-12-08 (`../build2-e2e-2026-12-08b/`) on the same fixture, the steps before the auditor took, as medians of the API's whole-second step times (`vault_runs.py`):

| Stage | Before | After | Runs before / after |
|---|---|---|---|
| Start | 19 s | 6.5 s | 2 / 2 |
| Seal | 17 s | 13.5 s | 2 / 2 |
| Judge | 18 s | 15.5 s | 7 / 8 |
| Per task (start, seal, one judge) | 54 s | 35.5 s | |

The steps after the auditor and GitHub's queue were about the same (2 to 3 s each); the server's 2 s poll is not in these step times.

## What this cannot show

- The step times are whole seconds from the API, and two or eight runs per stage; the server's poll is not measured here.
- The number of `200` answers a vault run's list gives over a whole run is inferred from how the list changes, not measured on a vault run.
- `lookup-only` has not run on GitHub in this repo's workflows; its behaviour is read from the pinned action's source.
