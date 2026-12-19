# The auditor's replay of 30 tickets with stored attempts: the plan as of 2026-12-03

This is the plan of issue #342, brought up to date with the package on `main` at 1a845f6.
The tasks, the pilot's draw, its four pass conditions, what is reported and what is expected are copied from #342 unchanged.
One condition is added to the pilot: the known-effect check of decision 114, set by the orchestrator on 2026-12-03.
Every place where this text differs from #342 is listed under "What changed against #342", with the reason.
Nothing here has been run with a model; the setup was checked with no spend (`status.md`).

## What it is for

Four rounds of five tickets (#328) showed that the team's own merged change passes the sealed tests (none of 28 and none of 23 failed in the last two rounds).
They could not show the other side: whether the sealed tests reject a change the team would reject.
This run sets the sealed verdict beside the engine's grade for stored agent attempts.

## Tasks

Every Validated task of tox `v1` and sentry-python `v3` in the engine's `cases.json` whose pull request closes an issue, whose human text was fetched, that has at least one graded stored attempt, and that no round of #328 used: 30 tasks, with 48 attempts (tox by `claude-opus-5-5`, sentry-python by `claude-sonnet-5-5`).
No sample is drawn, so there is no seed for the tasks.
`tox-dev__tox-4367` meets the rule and is left out, because step 0 of #328 read it.
The 30 ids are in `tasks.json`, split into the pilot's three and the other 27.

| Cases file | sha256 on 2026-12-03 |
|---|---|
| `~/blamingo-runs/getsentry__sentry-python/v3/cases.json` | `0c5d49b9c5eec8dc86e0156afcd1ca47eb0c11a30a71f8253d42e7b4a87a51a3` |
| `~/blamingo-runs/tox-dev__tox/v1/cases.json` | `94a4baa9a75b02137dedddfd48296eb581fba543861ed3c4db39df02a4c66035` |

`run.sh` records both hashes again in the `setup.json` of each start.
The replay reads one cases file that `make_cases.py` writes from these two at each start: the 30 cases, each pilot case with its planted change as one more attempt (see The known-effect check).

## Setup

| Part | Value |
|---|---|
| Command | `blamingo-auditor replay-cases`, version 0.5, at the commit `run.sh` records in each start's `setup.json` (1a845f6 or later). |
| Model | `claude-opus-5-5` on Foundry at effort `high`, for every call: Prepare, Requirements, the three readings, the matching, the stand-in and the writer. |
| The person | The stand-in, which reads what people wrote on the pull request and its issue (`standin.answers`), every answer resting on a quote. |
| Runner | `--runner container`, each case in its own image, `image.now.tag` of its case, with `settings.json`. |
| Trees | `/var/tmp/auditor-replay-30/<task>/{base,gold,attempts/<id>}`, kept since 2026-11-24 as the engine's session prepared them (gold without the team's tests), and `attempts/planted` of each pilot task, made by `planted_trees.sh`. |
| Images | 22 distinct images for the 30 tasks, rebuilt on 2026-12-03 by `build_images.py` with the engine's own build (`status.md`). |
| Settings | `--seal-runs 2`, `--max-edits 60`, `--timeout` 600 s (the default), `--limit` 3 (the default), as in both pilots. |
| Cap | $45.00 over the whole replay, every pilot and rerun included, see Cost. |

## Pilot of this setup, first

Three of the tasks, drawn with `random.Random(20261125).sample(the 31 tasks sorted by id, 3)` before `tox-dev__tox-4367` was removed: getsentry__sentry-python-6692, tox-dev__tox-4345, tox-dev__tox-4377.
The draw was run again on 2026-12-03 and gives the same three.
They run first, alone (`run.sh FOUNDRY_FILE pilot`), each with its planted change as one more attempt.
The run goes on to the other 27 (`run.sh FOUNDRY_FILE rest`) only if all five hold:

1. Every case ends in a named state and no command ends with a traceback.
2. No case ends `ChecksCouldNotBeMade` or with a tree verdict `CouldNotRun` for a reason of the setup (an image, a path, the settings); such a reason is fixed and the three are run again.
3. One independent reader reads the three end to end and finds no fault of the setup, as against a fault of a suite.
4. The cost per case is measured and 30 cases fit the cap.
5. The known-effect check: on at least 2 of the 3 tasks, the merged change passes its sealed tests and the planted change fails them.
   The team's tests' verdict on each planted change is recorded beside it and is not part of the condition.

Conditions 1 to 4 are #342's; condition 5 was set by the orchestrator on 2026-12-03 under decision 114 and is copied into #342 by the orchestrator before the pilot runs.
If the setup changes after the pilot, the three are run again with the others; if it does not, their results count.
`run.sh` refuses to start while a file of the setup is not committed.
The setup is what the run reads from the repo, `auditor/`, this folder and `experiments/auditor-replay-30-2026-11/tree_outputs.py`, except `*.md` files and the run's own records (`out/`, `out-*/`), and the engine's two cases files by their hashes in `setup.json`; the trees and images under `/var/tmp` and in Docker are not checked.
`run.sh rest` compares the repo with the commit and hashes of every start recorded in `out/`: a change of the setup since any of them makes it move `out/` to `out-moved-<time>/` and runs all 30, the pilot's three again; it says which it did and records it in the start's `setup.json` (`setup_since_out`).
The setup changed after the fourth pilot (#403: the sealed tests now judge every stored attempt, whatever its shape), so the pilot's three run again with the 27, and the fourth pilot's records stay in the folder `rest` moves them to.

### The known-effect check

For each pilot task, one planted change: the team's merged change with one requirement the ticket states plainly undone by a small hand edit.
Each edit was made by reading the ticket (the issue's text, which is what the writer is given) and the merged diff only, before any suite of this run is written, and committed (f64d596) before any replay judged it.
The edits are `planted/<task>.diff` against the gold tree; `planted/planted.json` holds each one's sentence and what it does.

| Task | Sentence of the ticket it breaks | The edit | The team's tests |
|---|---|---|---|
| getsentry__sentry-python-6692 | "Either the values should be dropped (as in: not set in the span) or be left but `null`.", for the ticket's example `set_user({"email": None, "username": None})` | The check that leaves out a user value that is None applies to `email` only, so a `username`, `id` or `ip_address` of None is still set and stringified. | Failed |
| tox-dev__tox-4345 | "Expected: tox should reject a bootstrap cache parent that resolves outside the work directory before creating a lock or environment there." | The check of the cache parent moves inside the file lock: tox still rejects the parent, but only after it made the parent folder and the lock file there. | Failed |
| tox-dev__tox-4377 | "A `.tox` that an older tox created under the same umask still fails after upgrading." | The repair takes group write off the folders below `.tox` but no longer off `.tox` itself, so the ticket's second error ("Removing only `.tox/.tmp` moves the error up to `.tox`") remains. | Failed |

The team's tests' verdict is the engine's `grade` of `planted/<task>.full.diff`, the whole change from the base tree, on the team's hidden tests (`planted/<task>.team-grade.txt`).
The same way of making the diff, applied to the gold tree, passes the team's tests on all three, so the three failures come from the edits.

Each edit undoes part of one requirement and leaves the rest of the merged change in place, so the sealed tests can miss it: the effect is meant to be moderate, not built at the two ends (`AGENTS.md`, section 3).
What the author of the edits had read before making them, besides the ticket and the diff: the two earlier pilots' README, which says the first pilot's tests of 6692 were written for an earlier version of the pull request and that the tests of 4377 call `create_session_view` with three arguments; and, for 4345, the names and outcomes of the second pilot's three sealed tests, which the first dry check compared.
No sealed test's source was read.

## What is reported, as counts with their totals and never as rates

| | |
|---|---|
| Suites | How each case ended: sealable at once or after its rewrite, refused, not auditable, checks could not be made. |
| The merged change | Sealed tests it does not pass, by basis (Stated or Answered) and role. |
| The attempts | The table of the engine's grade (Passed or Failed the team's tests) against the sealed verdict, once with every sealed test and once with the Stated tests only, since an Answered test rests on the pull request's own description of the finished change. |
| Disagreements | Every attempt on which the two differ is read by two independent readers who are not told which side said what: did the attempt do what the ticket asks. |
| Deliberate edits | Noticed and not, on the merged change. |
| The control | The engine's grade is the team's own tests; nothing else is added. |
| Cost | Per case and in all. |

The engine's grade is not a label of right or wrong: two AI readers judged on 2026-11-19 that a maintainer would accept 19 of 35 changes that failed the team's tests.
The report's `totals.attempts.table` counts the three planted changes with the 48 stored attempts; the table of the 48 is made from the case records by leaving out the attempt `planted`, and the planted changes are reported only under the known-effect check.

### The agreed shape and the stored attempts

The stored attempts were made before any agreed shape existed (decision 214), so none of them was held to one.
On a task where a shape is read from the merged change, the sealed tests still run on every attempt, whatever its shape (#403).
Each attempt's record says, in its own field `shape`, whether it has that shape: `Has`, `Lacks` with the names it lacks (`shape_missing`), or `NotChecked` when no shape was agreed.
Each row of the attempts table, engine's grade against sealed verdict, also gives `lacking_shape`, how many of its attempts lack the shape.
So the shape is a column beside the two judges, never a verdict: an attempt that lacks it is counted in its row by what the sealed tests said.
A sealed test that calls a name the attempt lacks, or calls it with the agreed signature the attempt does not have, fails on it for the shape alone.
So for an attempt that lacks the shape, the record says whether every sealed failure is at the shape (`shape_failures`: `FailedOnlyAtTheShape`, `FailedElsewhere`, `NotTold` or `NoSealedFailure`), read from each failed test's traceback in pytest's output.
A failure is at the shape only when its error names the whole agreed name.
For a missing name that is `ModuleNotFoundError: No module named 'M'` with M exactly the name's module, `ImportError: cannot import name 'X' from 'M'` or `AttributeError: module 'M' has no attribute 'X'`, and for a method `type object 'C' has no attribute 'X'` or `'C' object has no attribute 'X'` with C exactly its class.
For a differing signature it is a `TypeError` of the call (`X() takes`, `X() got`, `X() missing`).
An error on an instance of any other class, `NoneType` among them, is never at the shape.
The module and instance forms matter for tasks among the 27 whose agreed names sit in a new module or are methods, such as tox 4342, 4328 and 4048.
Each row of the table gives `failed_only_at_the_shape`, and those attempts are counted apart from agreement and disagreement: a `Failed` from the sealed tests there says only that the shape differs.
The fourth pilot's tox 4377 attempt-1, judged again with no model call, is `Failed` with `FailedOnlyAtTheShape`: its one failed test fails with `ImportError: cannot import name 'repair_staging_path' from 'tox.util.file_view'`.
A `NotTold` attempt is read by the reader in `out/<task>/outputs/<attempt>.txt`.
By the fourth pilot's reading, 12 of the 43 stored attempts of the 27 lack the shape read from their merged change, 8 of the 18 the team's tests failed and 4 of the 25 they passed (`pilot-4-reading.md`).

## What I expect, stated so it can be wrong

- At least 20 of 30 suites are sealable.
- The merged change passes every sealed test on at least 16 of the sealable suites.
- Of the attempts graded Passed on sealable tasks, at least 4 in 5 pass the sealed tests.
- Of the attempts graded Failed on sealable tasks, between a third and two thirds fail the sealed tests.

## What this run cannot observe

- Whether a change is right: both judges are tests, and the readers see only the disagreements.
- A person's answers: the stand-in reads the description of the finished change.
- Anything outside two Python repos, or about attempts written to attack the audit.
- These tasks and their merged changes may be in the model's training data up to its cut-off; merge dates are reported per case.
- Whether an agent held to the agreed shape would have used it: the stored attempts were made before any shape existed, so an attempt that lacks the shape was never asked for it, and a sealed test that calls a missing name fails on it for the name alone. The `shape` column (see "The agreed shape and the stored attempts") shows how many attempts this touches in each row of the table.

## Cost

The cap is $45.00 for the whole replay, pilots and reruns included.
The orchestrator set it on 2026-12-03, under decision 211, as the replay's share of that decision's $75.00, since Arunjay asked the orchestrator to decide such points; it leaves $30.00 for builds 4 and 5.
`run.sh` keeps it so: before any start it takes off the spend recorded in every `calls.jsonl` under an earlier output folder `out-*/` beside it, and `replay-cases` counts every call already recorded in `out/`.
The pilot alone gets $6.00, about twice its measured cost, or less when less is left.
`run_checks_test.sh` checks this with made-up records and no spend (`status.md`).

The cost of a case is the cost of writing its suite: the model is called only for Prepare, Requirements, three readings, the matching, the stand-in when a question is asked, and the writer once or twice.
Running the suite on the trees, the planted changes among them, and the deliberate edits call no model, so a case with three attempts costs no more than one with one.

| Source | Cases | Cost per case |
|---|---|---|
| First pilot of #342 on the package, 2026-11-24 (`experiments/auditor-replay-30-2026-11/pilot-1`) | 3 | $0.98, $1.08, $1.35 |
| Second pilot of #342 on the package, 2026-11-24 (`pilot-2`) | 3 | $1.00, $0.60, $1.04 |
| Rounds 2 to 4 of #328 on the pilot scripts (`experiments/auditor-first-calls-2026-11`) | 15 | $0.76 to $1.55 a written ticket |

At the mean of the six cases on the package, $1.01, 30 cases cost about $30.30.
At the highest of the six, $1.35, they cost $40.60; at the highest of #328, $1.55, $46.50.
So 30 cases fit $45.00 at every cost measured on the package, and would pass it only if every case cost as much as the dearest ticket of #328.
The ledger checks the cap before each call: the call that crosses it is recorded and the next is refused, so the run can pass the cap by one call.
In the six pilot cases the dearest single call cost $0.36, a writer's; that bound rests on those six cases only.
A run stopped at the cap ends `StoppedAtTheCap`, its stopped case is named, and running `run.sh` again spends only what is left.
A call that Foundry bills and the SDK then fails on is not in the ledger (Known issues in `README.md`).

## What changed against #342

### The commit

#342 named main 93e7a06; the run now starts from 1a845f6 or later, recorded in each start's `setup.json`.
Two merges since changed the code the replay runs.
#343 (b19e039): the container mounts `/tmp` exec, and the stand-in is told that a later text overrides an earlier one, both from the first pilot's reader.
#345 (version 0.5): `write_suite` is now `read_ticket` then `write_from`, the same steps in the same order with the same checks; `runner.Inherits` touches only `LocalRunner`; `alterations.run_edits_after` is a split of `run_edits` with the same result.
`cases.py`, which holds the replay, is unchanged since 93e7a06.

### The cap

#342 set $45 over the whole replay, after $24.70 spent on #328.
It is now $45.00 over the whole replay, every pilot and rerun of this plan included, as the replay's share of decision 211's $75.00 measured from 2026-12-03 (see Cost).
The $24.70 of #328 and the $6.06 of the two pilots of 2026-11-24 were spent before 2026-12-03 and count against neither.

### The fifth condition

#342 had four pass conditions for the pilot; the known-effect check is the fifth, with three planted changes judged as attempts of the pilot.
Decision 114 (`AGENTS.md`, section 3, item 1) asks for such a check before a run of more than about 20 attempts, and the second pilot's reader found that the three tasks' stored attempts do not provide one.
The orchestrator decided on 2026-12-03 that it runs as part of the pilot.

### The pilot runs a third time

By #342's own rule the three are run again, since the setup changed after the second pilot: the merges above, and the planted changes.
They run in a fresh `out/`; the records of the first two pilots stay in `experiments/auditor-replay-30-2026-11`.

### Trees, images and settings

The trees are the ones the engine's session prepared, with the planted trees added.
The images were removed while the run was on hold, and the scripts that built them were lost with a scratch folder, so `build_images.py` rebuilt them, each only when the engine's key of the base tree's dependency files equals `image.now.key` of its case.
#342 named no settings file and the pilots' file was not kept.
`settings.json` takes the values of #328's `run_tests.py` and of the engine's README, section cases.json: `/opt/venv/bin/python`, user `1000:1000`, `PYTHONPATH` `/work/src` for tox and `/work` for sentry-python, and `COVERAGE_FILE=/tmp/.coverage` for sentry-python.
The repo configs' `PYTEST_ADDOPTS` are left out: they only deselect the team's own tests, which a sealed suite does not run.

### Decisions 209 and 210

Decisions 209 and 210 force no change to #342's text.
Both were built before 93e7a06 (#337, frozen at a83a1c6, and #339), so #342 already described a suite of decision 210: each requirement a sentence copied from the ticket, a test for each requirement and each answer and for nothing else, the readings used only to find questions and their agreed points given no test, an example becoming a question, and the deliberate edits after the work.
The basis of a test is `Stated`, `Answered` or `Unnamed`, so the "Stated tests only" row of the report reads `tests[].basis` of each case record.

## Open before the 27 start

These do not change the conditions above, and are not decided here.

1. **A task whose merged change fails its sealed tests.**
   The second pilot's reader asked that such a task be counted apart, not as agreement on its attempts.
   The report's `totals.attempts.table` does not do this; it can be done from the case records afterwards.
2. **An error at the call into the project, against a failed assertion.**
   `TestOnTree` has `Failed` for both.
   The reader's outputs (`out/<task>/outputs/<tree>.txt`, from `tree_outputs.py`) show which, and a reader records it.
3. **Tests that accept any exception**, so an edit that makes the code raise `NameError` goes unnoticed.
   It is a fault of a suite, which the deliberate edits report counts as it is.
