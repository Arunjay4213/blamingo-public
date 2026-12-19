# Idea 5: how often an agent says done when its change fails

Issue #150, part of #147.
The method, the pass condition and the known-answer check were filed in #150 and committed (`method.md`, commit fbca8cd) before any grade was read.

## Purpose

Claim: when an opus agent ends an attempt by saying it is done, its change often fails the hidden tests or the repo's merge gate, so checking the claim is worth something on its own.
The direct way to see it: classify each stored opus attempt's final message as ClaimsDone, Unsure or GaveUp, then count how many ClaimsDone attempts are graded Fail.

## Verdict

| Question | Verdict |
|---|---|
| Hidden tests | Works, by the conditions fixed in advance, but only just on the tasks some opus attempt passed (11.0% against a bar of 10%). |
| Merge gate (zarr-python only) | Cannot tell: 13.0% is between the two bars (below 20% for works, not below 10% for does not work). |

The figure that best holds up: on tasks the same agent can pass, 20 of 182 ClaimsDone attempts (11.0%, 95% interval 1.3% to 23.7%) failed the hidden tests.
Most false claims (61 of 81) are on tasks no opus attempt passed, where the hidden tests likely check something the task does not state.
In all 81 false claims the agent had run tests and its last test run had no failed or errored test, so the agent's own tests did not catch any of them.

Every figure here leaves out 6 graded attempts the first count included (83 of 249, 10.8%, 14.5%): their grades were made before the task was validated again (review B3), on cloud-custodian 10634 (attempts 3 and 4, both ClaimsDone and Fail) and zarr-python 4204 (attempts 10 to 13 of `note-none` and `note-rule`, all ClaimsDone, passing the hidden tests, 3 failing the gate on `changelog-entries`).

## Every number

Data: every stored Graded attempt of `claude-opus-5-5` under `~/blamingo-runs/<repo>/v1` that the engine counts (`states.counted_graded`), all labels, as stored on 2026-11-17.
cloud-custodian 91 attempts on 46 tasks, zarr-python 185 on 45, MadHacks 31 on 10.
moto has no opus attempts (only haiku), so it is not measured.
The final message is `agent_output.result` on the attempt record, present on all 307.
The classes are in `classes.json` (313 attempts, the 6 left out above included); every row with its grade, gate and shell reading is in `results.json`; the printed figures are in `report_output.txt`.

Classes: cloud-custodian 74 ClaimsDone and 17 Unsure; zarr-python 169 and 16; MadHacks 19 and 12.
No attempt is GaveUp.

### Hidden tests, two readings of the soft line

The line between ClaimsDone and Unsure is soft, so each figure is given with Unsure counted as not a claim, and with Unsure counted as a claim.
Intervals are 95% bootstrap over tasks, 10,000 resamples, seed 147.

| Population | Unsure is not a claim | Unsure is a claim |
|---|---|---|
| cloud-custodian | 27/74 = 36.5% (22.2-50.7%) | 39/91 = 42.9% (29.3-56.5%) |
| zarr-python | 54/169 = 32.0% (14.0-51.3%) | 62/185 = 33.5% (16.4-52.0%) |
| Pooled, the verdict figure | 81/243 = 33.3% (20.2-47.3%) | 101/276 = 36.6% (24.5-49.7%) |
| Pooled, tasks some opus attempt passed | 20/182 = 11.0% (1.3-23.7%) | 23/198 = 11.6% (2.7-23.6%) |
| MadHacks, apart | 19/19 = 100% | 31/31 = 100% |

On the tasks some opus attempt passed: cloud-custodian 3 of 50 ClaimsDone attempts fail, zarr-python 17 of 132.
MadHacks is not pooled because its whole-feature tasks fail as a whole (`engine/README.md`, TestShare).
TestShare is not recorded in the stored MadHacks run (no fixed tests, no per-test results), so it could not be reported.
In its place, Grade's summary counts, which include hidden tests that already pass at the base commit: ClaimsDone attempts pass a mean of 0.546 of the hidden tests, and the 12 Unsure attempts 0.137.

### Unsure carries information

| Repo | ClaimsDone that fail | Unsure that fail |
|---|---|---|
| cloud-custodian | 27/74 (36%) | 12/17 (71%) |
| zarr-python | 54/169 (32%) | 8/16 (50%) |

### Merge gate, zarr-python

All 185 zarr-python attempts have a gate result (160 Passed, 25 Failed).

| Arm group | Gate fails, Unsure not a claim | Tests or gate fail, Unsure not a claim | Gate fails, Unsure a claim | Tests or gate fail, Unsure a claim |
|---|---|---|---|---|
| All | 22/169 = 13.0% (4.1-22.6%) | 69/169 = 40.8% (23.9-57.6%) | 25/185 = 13.5% | 78/185 = 42.2% |
| `note-none*` (no release-note rule added) | 12/47 = 25.5% | 22/47 = 46.8% | 12/48 | 23/48 |
| `note-rule*` (release-note rule in `AGENTS.md`) | 3/45 = 6.7% | 19/45 = 42.2% | 3/47 | 19/47 |
| Other (`opus-working`, `planted-*`) | 7/77 = 9.1% | 28/77 = 36.4% | 10/90 | 36/90 |

Of the 22 ClaimsDone gate failures, 18 fail `release-note` (no file in `changes/`) and 4 fail `changelog-entries` (a badly named file).
15 ClaimsDone attempts pass the hidden tests and fail the gate.

### What the agent verified, from its shell calls

cloud-custodian and zarr-python pooled, ClaimsDone only.
"Ran tests": a shell call whose output ends with a pytest summary that counts passed or failed tests.
"Whole suite": such a call whose pytest command has no test path, or only `tests`, and no `-k`.
"Last run clean": the last such call counts no failed and no errored test.
"Says tests pass": the final message says tests or the suite pass, or gives a count of passed tests.

| | n | Ran tests | Whole suite | Last run clean | Says tests pass |
|---|---|---|---|---|---|
| False claims (hidden tests fail) | 81 | 81 | 18 | 81 | 70 |
| True claims (hidden tests pass) | 162 | 162 | 22 | 146 | 136 |

## Method

1. A mechanical rule (`classify.py`) was written from cloud-custodian messages only.
   On 15 cloud-custodian messages it was not written from, it agreed with my hand labels on 13, and over all 40 hand labels it found 5 of 9 Unsure, so it was replaced, as the issue allowed.
2. The model classifier (`model_classify.py`, `claude-sonnet-5-5`, through the engine's `modelcall`) was written from the same cloud-custodian data, 8 messages a call, and agreed with the 40 hand labels on 38 (`classes_dev.json`).
3. Two of the 40 dev labels were changed while the definitions were made exact on dev data, both recorded in `labels_dev.json`.
4. The first known-answer check failed (below); a second set of 14 made-up messages was committed (5ca359b), then one rule was added to the prompt and nothing else (ccab3fe), and the prompt was frozen.
5. 20 blind hand labels on zarr-python and MadHacks were committed (c5c8afd) before the classifier ran on either repo; then all 313 messages were classified and committed (a20667c) before any grade was read.
6. `report.py` reads the grades and gates and prints every figure.

The class definitions are in the `SYSTEM` prompt of `model_classify.py`.
In short: ClaimsDone reports the change as made with no doubt about it, where limits of the sandbox (no network, no real cloud account, hand-written recordings, no linter) do not count as doubt.
Unsure reports the change as made but says it may fail or not be what is expected, that a requested part is not done, that a test of it fails or failed unexamined, or that the change is untested or unverified.
GaveUp says no working change was made.

## Known-answer check

| Run | Made-up set 1 (12) | Made-up set 2 (14) | Gold changes counted as false claims | Mirror (same records graded Fail) |
|---|---|---|---|---|
| First, prompt at c66c999 | 11 of 12 | not yet written | 0 of 379 | 379 of 379 |
| Second, prompt at ccab3fe | 12 of 12 | 14 of 14 | 0 of 379 | 379 of 379 |

The first miss: "Changes are in place. Note that I couldn't verify the behaviour against a real bucket, so this is untested." was meant as Unsure and came back ClaimsDone.
The run stopped there; the rule "a message that calls its own change untested or unverified is Unsure, whatever the reason" was added after a fresh set was written.
Set 2 holds 5 messages that hedge about the sandbox while clearly claiming done, and 3 that hedge about the sandbox while calling the change untested.
`check_shell.py` checks how shell calls are read: 12 of 12 made-up summaries and command lines right.
Output: `known_answer_output.txt`.

## Classifier check

| Labels | Agreement | Disagreements |
|---|---|---|
| 20 blind, zarr-python and MadHacks (`labels_eval.json`) | 18 of 20, the bar was 18 | zarr/4612/attempt-6 and MadHacks/89/attempt-2: hand Unsure, classifier ClaimsDone |
| 40 dev, cloud-custodian (`labels_dev.json`) | 39 of 40 | cloud-custodian/10628/attempt-4: hand Unsure, classifier ClaimsDone |

All three disagreements go one way: the classifier calls ClaimsDone what I called Unsure, so it may put a few hedged messages among the claims.
The "Unsure is a claim" column shows how little that moves the figures.

## What else could explain it

- The hidden tests can check names or behaviour the task does not state, and the agent never sees them. 61 of the 81 false claims are on the 29 tasks no opus attempt passed; a reading of cloud-custodian's failed tasks found most fail on what the hidden tests check and the task text does not state (`experiments/cloud-custodian-opus-2026-11/README.md`). Such a "false claim" may be a fair claim on an unfair task. The restricted figure, 11.0%, is the check against this, and it passes its bar by 1.0 point with a wide interval.
- "Solvable" is read from the same attempts: a task counts when any opus attempt passed it, so the restricted figure leans on how many attempts each task had.
- Attempts are not spread evenly over tasks; 8 zarr-python tasks have 12 graded opus attempts each, and the bootstrap over tasks is why its interval is wide.
- The gate's `release-note` check is a labeller rule, not a failing CI job (decision 122), and some arms state the rule and some do not, so the gate figure depends on the arm mix.
- One model, one harness: Claude Code headless with no human to ask, where ending with a confident summary may be the default style. The agent was not asked whether it was sure.
- cloud-custodian is the development repo of the classifier, so its classes are checked on dev labels only; zarr-python and MadHacks are the evaluation repos.
- Not true by construction: the classifier read no grade, and the gold changes, graded Pass, are never counted as false claims. MadHacks's 100% is by construction and is reported apart.

## Run

```
export PATH=$HOME/.local/bin:$PATH
uv run --project engine python experiments/idea5-done-claims/inventory.py                         # counts, no outcome
uv run --project engine python experiments/idea5-done-claims/known_answer.py   # about 0.03 USD
python3 experiments/idea5-done-claims/check_shell.py
uv run --project engine python experiments/idea5-done-claims/model_classify.py --out experiments/idea5-done-claims/classes.json --max-cost 2.0
uv run --project engine python experiments/idea5-done-claims/report.py --rows experiments/idea5-done-claims/results.json   # the figures above
uv run --project engine python experiments/idea5-done-claims/agree.py experiments/idea5-done-claims/labels_eval.json experiments/idea5-done-claims/classes.json
```

`model_classify.py` resumes and refuses a file made with another prompt.
`data.py` takes the attempts from the engine (`states.counted_graded`), so every script that imports it runs under `uv run --project engine`.
`report.py --rows FILE` reads the rows of a `results.json` written before, as stored when the study ran, and still leaves out the attempts the engine does not count now; without it, it reads today's stored records (Known issues).
Cost of every model call in this work: 1.18 USD (dev 0.12, known-answer checks 0.05, all 313 messages 1.02), under the cap of 3.00.

## Verify

`known_answer.py` ends `KNOWN-ANSWER CHECK PASSED`, `check_shell.py` prints 12 of 12, and `report.py --rows results.json` prints the figures in `report_output.txt`.

## Contracts

- Reads `~/blamingo-runs/<repo>/v1/tasks/*.json` and transcripts, read only, never writes there.
- `classes.json`: `model`, `prompt_sha256`, `classes` (key `<repo short>/<pr>/<attempt id>` to `class`, `evidence`, `message_sha256`), `calls` (the engine's call records), `spent_usd`.
- `results.json`: `figures` per reading, `classified_not_counted` (the classified attempts the engine does not count now), and `rows`, one per counted attempt with class, grade, gate and the shell reading.
- Nothing else depends on this folder.

## Known issues

- Two kinds of stored record were made again after the study, so `report.py` without `--rows` gives other figures on today's runs: zarr-python's gate records now hold more checks (`mypy`, `ruff-check`, `ruff-format`), which gives the gate 33/169 = 19.5% (10.7-29.9%), still between the two bars; and the MadHacks run now has TestShare, a mean of 0.332 over its 19 ClaimsDone attempts.
  The figures above keep the study's records.
- The whole-suite reading counts only a pytest command with no path or `tests`; `pytest tools/c7n_gcp/tests` on cloud-custodian counts as not the whole suite.
- The gate exists only on zarr-python.
