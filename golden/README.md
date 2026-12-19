# Golden set

## Purpose

The quality guard of decision 220 (`docs/DECISIONS.md`): an optimization may land only if the auditor gives the same outputs as before on a frozen set of recorded inputs and model replies.
The set runs the auditor's real pipeline at $0, with the recorded replies in place of the model, and compares every output that says something about quality with the frozen copy in `expected/`.
A pull request that changes one of them fails, unless it also updates `expected/` and the change is reviewed.

What the set holds:

| Part | What runs | Inputs | Where it can run |
|---|---|---|---|
| `replay` | `replay-cases --replies` on each case alone, `--runner container`, `--seal-runs 2`, `--max-edits 60`, as every recorded replay ran | The 66 cases with recorded replies: `experiments/auditor-replay-30` (30), `auditor-replay-2` (25), `auditor-fixes-rerun-2026-12-08` (9) and `auditor-fixes-rerun-2-2026-12-08` (2), copied into `inputs/replay/` by `freeze_inputs.py` | a Linux VM: the trees under `/var/tmp/auditor-replay-30` and `/var/tmp/auditor-replay-2`, and the 49 `blamingo-env/*` images |
| `lean461` | `prove.prove_rule` on PR #461's `_retry_after_seconds` on five paths: proved, translation refused once, translation refused three times (since #548 asks again), statement refused, no proof in 3 attempts (`lean461.py`); a path whose stand-in runs out of replies ends `raised` `ModelUnreachable`, as `job-judge --replies` ends it | The stand-in replies of `experiments/lean-check-461-2026-12-08` (the dry check's and `proof_paths.py`'s), and the two files of PR #461's head the proof reads, in `inputs/lean461/` | Anywhere with Lean 4.36.0; GitHub's runner too |
| `constants` | Reads `suitechecks.REFUSAL_OUTPUT_CHARS` and `runner.DETAIL_CHARS`, the lengths of the quotes of pytest's output, which the rules below cut where a quote starts | The auditor itself | Anywhere |
| `samples` | The six $0 scripts of `auditor/sample/`: `checks`, `end_to_end`, `forged_pass`, `proof`, `replay_cases`, `three_jobs` (seal, decide, certify, verify, prove, proof-status, replay-cases, job-start, job-seal, job-judge) | Hand-written replies in the scripts | Anywhere with `jq` and Lean 4.36.0; GitHub's runner too |

What is compared, per part:

| Part | Output | Compared |
|---|---|---|
| `replay` | `expected/replay/<set>/<task>.json`: the case's whole `case.json` (seal decisions and refusals with their faults, the suite's files and tests, each test's outcome on every tree, the verdict and shape of every tree, every deliberate edit with its state, the questions, answers, assumptions and steps), the report's `state`, `left_out` and `totals`, the command's exit status, the sha256 of the replies file, and per model call its kind, the sha256 and length of its prompt, and the sha256 of its reply | Byte for byte after the rules below |
| `lean461` | `expected/lean461.json`: each path's whole `ProofAttempt` (level; translation, statement, search, comparison, strength and property states with their details; inputs compared; differences; counts of alterations; the Lean file) and the sha256 and length of each prompt | Byte for byte after the rules below |
| `samples` | `expected/samples/<name>.txt`: everything the script prints (verdicts, causes, feedback, certificates, open results, proof levels, edit records) and its exit status | Byte for byte after the rules below |

A prompt is compared by hash, so a change of what a model sees fails the guard (decision 220 needs Arunjay's OK for that).
The texts are kept on the machine that ran the set, in the store `/var/tmp/blamingo-golden/prompts/<sha256>.txt` (`$GOLDEN_STORE`), so a difference prints a diff of both prompts when that machine ran the frozen version too.

### What is made stable, and why

Two runs of the same code on the same machine give the same outputs except in these places.
Each was found by running the set twice; each rule is in `golden.py` (`STABLE_RULES`, `stable_tail`, `RANDOM_VALUE_KEYS`) and tested in `test_golden.py`.
A new rule must be followed by a full `golden/check --update`, since prompts are kept in `expected/` as hashes and a text search of `expected/` cannot find the prompts a rule changes.

| Where | Rule | Why it differs between two runs |
|---|---|---|
| Any text | The path of this checkout becomes `<repo>` | A message can name a file of the set by its path, such as the replies file of a case whose writer is asked for a rewrite the recorded run never needed (`RepliesUsedUp`). |
| Any text | Colour codes are removed | moto's pytest settings colour its output. |
| pytest's summary line, in a refusal told to the writer and in the rewrite prompt | `in 1.19s` becomes `in <seconds>s` | pytest prints the run's wall time. |
| pytest's list of slowest tests | Each `0.22s call  tests/...` line is removed, and the count of hidden ones becomes `<n>` | zarr-python and sentry-python run pytest with `--durations`, and which tests are slowest differs from run to run. |
| Any text | `127.0.0.1:36157` becomes `127.0.0.1:<port>` (also `localhost`, `0.0.0.0`) | A repo's tests serve on a port the system picks. |
| Any text | A run of exactly 32 hex digits becomes `<hex32>` | A repo's tests make random ids (sentry-python's check-in and event ids) that its assertions print. A 64-digit hash is still compared. |
| Any text | tox's `(0.09 seconds)` and `(0.03=setup[0.01]+cmd[0.02] seconds)` become `(<s> seconds)` and `(<s>=setup[<s>]+cmd[<s>] seconds)`, the step names kept | tox ends a run with its wall time, which a tox test quotes in its failure (replay-30 tox 4326 showed `0.09` then `0.12` under load). |
| Any text | A date and time such as `2026-12-08 17:53:31 UTC` becomes `<time>` | A repo's own output prints the time it ran (conan's `Exported:` line). |
| A quote of pytest's output's end: after "The end of pytest's output for that set...", "A test file could not be collected.", "No test was collected.", "pytest ended with exit code N." or "Stopped after N seconds." | What comes before the quote's first section line (`____ test_x ____`, `==== FAILURES ====`) becomes `<the start, cut>`, and every run of 12 or more hex digits in it becomes `<hex>` | A quote is the last 3,000 characters (`suitechecks.REFUSAL_OUTPUT_CHARS`) or 4,000 bytes (`runner.DETAIL_CHARS`) of the output, so when an earlier part changes length (the list of durations, a random name), the quote starts some lines earlier or later; conan's tests name build folders at random (`mycon9f1f0337639aa`). |
| Lean's messages, in a proof's details and in the next proof prompt | `/tmp/blamingo-lean-3i5uz7rp` becomes `/tmp/blamingo-lean-<tmp>` | `prove.py` runs Lean in a new temporary folder. |
| The same | `blamingo-axioms-<32 hex>` becomes `blamingo-axioms-<nonce>` | `prove.py` marks Lean's axiom report with a random nonce, so a model cannot write the report itself. |
| Any text | `/tmp/tmp.XXXXXXXXXX` becomes `/tmp/tmp.<tmp>`; a Python temporary folder (`/tmp/tmpXXXXXXXX`, `/tmp/blamingo-...-XXXXXXXX`) likewise | Each sample script and each runner works in a new temporary folder, and a repo's tests make their own (conan's `/tmp/tmpde__e191conans`), which pytest's output can name. |
| The samples' `suite_sha256` | Each distinct value becomes `<suite_sha256 #n>`, everywhere it appears | A sealed suite holds a canary drawn at random on each seal, and its hash covers it. |
| The samples' `entry_sha256` and `previous_sha256` of a vault log | Likewise (a `previous_sha256` of all zeros, the first entry's, is kept) | A log entry's hash covers the suite's hash, and the next entry names it. |
| The samples' `signature` | Likewise | Each sample makes a new Ed25519 key pair. |
| The samples' `change_sha256` | Likewise | `three_jobs.sh` makes its patches with `diff -u`, whose header holds the files' times. |

The set runs with `CI` and `BUILD_NUMBER` unset (`golden.set_environment`): when either is set, as on GitHub's runner, pytest writes its short summary lines whole instead of cutting them at 80 columns, and `LocalRunner` and the local transport pass the host's environment on, so the text a writer is told differs between a Linux VM and GitHub's runner.
`ContainerRunner` passes no variable of the host, so the replay part does not depend on it.

Nothing else is excluded: every count, state, fault, test outcome, edit, file of a suite, hash of a workspace and certificate field is compared as it is.
Times are not in the compared outputs at all: the run's seconds are printed, not stored.

## Run

```
golden/check                 # every part, on a Linux VM
golden/check --ci            # only lean461, samples and constants, as GitHub's runner runs them
golden/check --tasks replay-2/conan-io__conan-20208   # one replay case, to look into it
golden/check --update        # accept an intended change: prints every difference, then writes expected/
```

Exit 0 when every output is the same, 1 when any differs or a part failed, 2 when an input is missing or a tree is not the one frozen.
A part fails when it raises, or when its command exits other than 0 (a sample script, or a replay case's `replay-cases`, which every frozen case exits 0 from whatever its state) or a replay case writes no `case.json`.
A failed part fails the check even when its output is not frozen, and `--update` then writes nothing to `expected/`.
`compare` takes the outputs each part must give from the parts themselves (`outputs_of`: each replay case, each sample, `lean461.json`, `constants.json`), not from the files that happen to exist, so an output a run did not give is a difference whether or not it is frozen, and `compare --update` refuses to write while one is missing.
A run that includes the replay part waits for any other such run on the same machine (`flock` on `/var/tmp/golden-check.lock`, or `$GOLDEN_LOCK`), since two at once loaded a Linux VM enough to time tests out, which reads as a difference.
Each run keeps its folder under `/var/tmp/blamingo-golden/runs/<commit>-<time>/` (`$GOLDEN_RUNS`): `raw/` is what the commands wrote, `stable/` what is compared.
The auditor's environment is `uv run --project auditor`; set `UV_PROJECT_ENVIRONMENT` to keep it outside the repo.

Needs: `uv`, `jq`, Lean 4.36.0 (`BLAMINGO_LEAN`, `lean` on the path, or `~/.elan/bin/lean`), and for `replay` docker with the images and the trees named in `inputs/replay/`.
Before the replay runs, every tree folder is checked against `inputs/replay/trees.json`: by the paths, sizes and times of its files, and by their content when those differ.
A missing image is built by the replay's `build_images.py`, a missing tree by its `make_trees.sh` or `planted_trees.sh`.

Time and size, measured on a Linux VM on 2026-12-08 (8 cores, 32 GB, `--jobs 4`):

| What | Time |
|---|---|
| Whole set, wall clock | 22 min 21 s and 21 min 54 s (two runs) |
| Its work, summed | replay 4,468 s over 66 cases (7 s to 422 s each; `replay-2/zarr-developers__zarr-python-4483` is the longest), samples 152 s, lean461 67 s |
| CPU of the auditor's own processes | 419 s user and 158 s system; the containers' CPU is not counted |
| Peak memory of one process | 555 MB |
| The tree check before the replay | under 30 s by paths and times; a few minutes when it must read every file |
| `golden/check --ci` on GitHub's runner | about 2 min 20 s for the set, 3 min 25 s for the job with Lean installed |

`inputs/` is 2.8 MB and `expected/` 1.5 MB; a run's folder is about 45 MB, and the store of prompt texts 33 MB per distinct set of prompts.

### Accepting an intended change

A pull request that means to change an output (a new field, a new rule at the seal, a changed prompt with Arunjay's OK):

1. Run `golden/check` on `main` first, on the same machine, so the store holds the frozen prompts.
2. Run `golden/check --update` on the branch. It prints every difference, prompts as text diffs, and writes the new outputs to `expected/`.
3. Commit `expected/` in the same pull request and paste the printed differences in its description. The reviewer accepts each one or not.

CI passes only when the committed `expected/` matches a fresh run, so an output that changes without step 3 fails the pull request.

## Verify

```
python3 -I -m unittest discover -s golden      # the guard's own rules, under a second
golden/check                                    # the set against expected/
```

Run on a Linux VM on 2026-12-08, on `main` at `2f582e1` (the auditor as #546 left it):

| Check | Result |
|---|---|
| The guard's own tests | `Ran 18 tests ... OK` then; `Ran 23 tests ... OK` on 2026-12-12 (`python3 -I -m unittest discover -s golden`), of which the 3 of `MissingOutputs` failed before issue #656 |
| A scratch checkout of `golden/` with no `auditor/`, so every part of `--ci` fails, `golden/check --ci --update` (issue #656) | Before: exit 0, `expected/lean461.json` and `constants.json` deleted and the six samples frozen with exit status 127; a second `golden/check --ci` then gave `6 of 6 outputs the same`, exit 0. Now: `golden: a part failed ... nothing was written to expected/`, exit 1, `expected/` unchanged; with those two frozen files removed, `golden/check --ci` and `--update` each name both as `this run gave no such output, and none is frozen` and exit 1 |
| Two whole runs of the set, one after the other, compared with each other | `74 of 74 outputs the same as the frozen ones; 0 differences`, once the rules above were in place; each rule was added for a difference the two runs showed |
| A seal fault renamed (`GuardDoesNotPass` to `GuardFails`) and an edit kind renamed (`Removed` to `Deleted`), on one case | `0 of 1 outputs the same`: the fault, ten edit kinds, the text the writer was told and the rewrite prompt, shown as a diff of both prompts |
| The same two changes, `golden/check --ci` | `6 of 8 outputs the same`: `samples/checks.txt` and `samples/replay_cases.txt` |
| Both changes undone | `1 of 1 outputs the same as the frozen ones; 0 differences` |
| `golden/check --ci` on GitHub's runner, x86-64 (a Linux VM is arm64) | `7 of 7 outputs the same`, once `CI` was taken out of the set's environment |

Of the 66 cases, 59 end as their recorded run ended; 7 end otherwise, because today's auditor treats the recorded replies differently: 5 ask the writer for a rewrite the recorded run never needed and end `StepFailed` (`RepliesUsedUp`), conan 20188 of the second replay is now `Sealable` (recorded `Refused`), and tox 4334 is now `Refused` (recorded `SealableAfterRewrite`).
The frozen outputs are today's, as the guard needs.

## Contracts

| File | Shape |
|---|---|
| `inputs/replay/<set>/set.json` | `recorded_in` (the experiment's out folder), `trees` (the folder of the trees on a Linux VM), `tasks`. |
| `inputs/replay/<set>/cases.json` | The engine's cases of those tasks, as the recorded start read them (`cases.read_cases`). |
| `inputs/replay/<set>/settings.json` | The runner settings of `replay-cases --settings`. |
| `inputs/replay/<set>/replies/<task>.json` | A replies file of `replay-cases --replies`: kind of call to the recorded replies in order. A writer's reply is in the provider's list form (`testwriter.listed_files_call`), since `calls.jsonl` records it after it became the map form. |
| `inputs/replay/trees.json` | Tree folder to `sha256` (`golden.trees_sha256`) and `stat` (`golden.trees_stat`). |
| `inputs/lean461/head-tree/` | `server/src/blamingo_server/__init__.py` and `github.py` at PR #461's head `5146df9`. |
| `expected/` | What `golden.py run` writes under `stable/`, as the table under Purpose says. |

`.github/workflows/golden.yml` runs the guard's tests and `golden/check --ci` on every pull request and on `main`.

## Known issues

- The replay part cannot run on GitHub's runner: its trees (several GB under `/var/tmp`) and 49 images are only on a Linux VM, so it is a command every agent runs before a merge, not a CI job.
- The models' own replies of build 4 (`experiments/build4-proof-in-ci-2026-12-03`), build 5 (PR #461, `experiments/build5-2026-12-08`) and the paid Lean check (`experiments/lean-check-461-2026-12-08`) were not recorded: the vault's jobs kept no model text then. They are in the set only through stand-in replies on the same code (`lean461`, and the `samples`). Since #548 a judge keeps each proof's model texts in the vault (`proof-records`), so a later paid proof can be added here with its real replies; the start and seal jobs still keep none.
- Not covered: Foundry calls and the spend ledger with a real model (`model.py`, `foundry.py`), the split runner's docker transport on a real repo's image, `job-judge`'s time budget and `TimedOut` edits, the vault repo's scripts, the server and the connector.
- The recorded replies were made for the prompts of their day; today's prompts differ (decisions 218 and 219), so a case's frozen outputs are what today's code does with those replies, not what the recorded run did.
- A prompt's text diff needs the frozen prompt in the store of the machine that runs `--update`; on another machine only the hashes differ.
