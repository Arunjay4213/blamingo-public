# zarr-python: an instruction line for ruff, mypy, a test and the release note (issue #190)

**Verdict, corrected on 2026-11-19 (issues #234 and #256): cannot tell by the accept rule. Judged as run, the proof was `Accepted (PassRateHigherCostNotHigher)`; with every attempt set aside whose agent was told a gated tool is missing, pass or fail, it is `Inconclusive (TooFewTasks)`. It does not raise the hidden-test pass rate either way.**

- Claim under test: an `AGENTS.md` that states zarr-python's own rules (run its ruff and mypy hooks, add a test, add a release note) makes opus's changes pass the repo's own merge gate more often.
- **Why it was judged again.** The agents ran in the CI lint image, which had removed `mypy` and `ruff` from `/opt/venv` while the prompt says the installed dependencies are there, so `/opt/venv/bin/python -m mypy` said `No module named mypy` (audit of 2026-11-19, part 4, item 1; fixed by decision 180). The line names the working command, so part of its gain was the removal of the engine's own trap.
- **Held-out proof, 21 tasks x 2 rounds, on the Gate, with the engine's accept rule:**
  - As run: 18 of 42 matched attempts without the line and 41 of 42 with it, gap +23, exact permutation test p < 0.0001, `Accepted`.
  - Corrected (`prove --no-run ... --set-aside ToolToldMissing`, the rule of decision 190, applied to both arms; it reads no outcome): 13 attempts without the line, 3 of which passed the gate, and 0 with it are set aside, so 29 of 42 cells on 18 tasks are judged, below the rule's 90% and 20 tasks, and the verdict is `Inconclusive (TooFewTasks)`. On those 29 cells the gate passed 15 without the line and 28 with it, gap +13, p = 0.0002 (not judged by the rule).
  - Counting the 10 trapped fails as passes instead, the most the trap can have taken, gives 28 of 42 against 41 of 42; it is a bound, not a measurement.
  - Cost per attempt was $0.2672 without and $0.2749 with the line (+2.9%) as run, and $0.2912 against $0.2986 (+2.5%) on the 29 cells.
- Hidden tests, reported and not judged: 32 of 42 without and 30 of 42 with the line (gap -2, p = 0.50).
- The pilot, judged once by its own condition before the proof: Gate 23 of 39 against 39 of 39, p < 0.0001. With the same rule 14 pilot attempts without the line (6 of them passed) and 0 with it are set aside: 17 of 25 against 25 of 25, gap +8, p = 0.0078, so its condition still holds.
- Spend: $48.8882 counted, against a cap of $56.00.

## Purpose

Test the first candidate causes `signals` found on zarr-python (#160, item 6; decision 153): on the working set, opus at least once skipped mypy (8 tasks), ruff format (6), a new test function (5) and the release note (5), where the human change has each.
These are inconsistencies, which an instruction file is meant to fix.
The fix states the repo's own rules; the outcome is the repo's own merge gate.

## 1. Plan and its changes

The plan is the comment of 01:30 UTC on 2026-11-18 on #190, posted before any attempt, from commit `1385760`.
Every change after it was posted on #190 before more attempts ran.

| Step | What | Pass condition |
|---|---|---|
| Gate | zarr-python's `ruff-check`, `ruff-format`, `mypy` hooks added to its gate, run in its CI lint environment (decision 163) | every human change passes the three hooks; the gate agrees with `signals --lint` |
| Fix | `engine/variants/zarr-lint-rule.patch`, sha256 `ba0a14c033fcac78aa747d82a86351e5cadc72aa5c00d9fe0977bcc14981ec31`, frozen before any attempt | applies with one text at 62 of 62 bases |
| Known-effect pilot | 20 working tasks (`pilot-tasks.txt`, `random.Random(20261118)`) x 2 rounds, `lint2-pilot-none` against `lint2-pilot-rule` | the line passes more Gate attempts, permutation p <= 0.05; planned power 0.86 if the line removes 80% of misses |
| Proof, only after a passed pilot | 21 held-out tasks (`heldout-tasks.txt`) x 2 rounds, `lint-none` against `lint-rule` | `prove.judge` on the Gate, at least 20 tasks; power 0.07 for the rule's own effect and 0.86 for the line's |

Changes, each on #190:

| When (UTC) | Change | Why |
|---|---|---|
| 01:48 | first pilot start stopped after 3 attempts; engine fix 6fd77c1 | `uv run --frozen mypy` made a `.venv` that zarr's `.gitignore` ignores, and `git add` refused the exclude that named it, so the attempt was `Errored(EngineError)` with no diff |
| 02:07 | pilot stopped again, on the orchestrator's instruction; engine fix b6e510a | our mypy ran in the prepared environment, which has extras CI does not, and reported errors CI does not; the line arm's agents met them inside the attempt |
| 04:51 | pilot restarted on new labels `lint2-pilot-*`; the 9 attempts of `lint-pilot-*` are not judged | the environment changed |
| 05:12 | pilot run as 4 commands of 5 tasks | `run-set` keeps every image until it ends, and the CI lint images filled `/` (the disk guard stopped it at 05:09) |
| 07:50 | the cap of #190 raised from $50.00 to $56.00 by the orchestrator; the pilot judged on its 39 matched cells, its one missing cell not run | 4480 round 2 under the line did not start: the last command's cap was $0.02 short of an attempt's $1.00 limit |

## 2. The gate and the known effect

- The regrade of the stored run on the CI lint environment, 02:39 to 04:18 UTC, gave gate definition `1518be4489018fcd` (`runs/regrade190.log`).
  - All 62 base commits are mypy-clean in CI's environment, and every human change passes the three hooks.
  - Only `release-note` is dropped, at 4165 and 4270, whose human changes add no note.
- Known answer: on the 70 stored `opus-working` attempts, the gate's hook results equal a fresh `signals --lint` on the same environment in all 210 cases. They also equal the stored #130 `signals --lint` in all 210 (`known-answer/crosscheck-ci.txt`). So no stored outcome changed, and decision 153's candidate counts stand.
- `judge.py` reproduces the #105 Gate figures from the stored labels: 26/30 against 30/30, +4, p = 0.0800 (`known-answer/judge-note-rule-2.txt`).
- The known effect, from the stored `opus-working` gate (`runs/plan-ci.txt`):

| Check | Attempts that fail it |
|---|---|
| mypy | 9 of 70 |
| ruff-format | 6 of 70 |
| release-note | 5 of 68 |
| ruff-check | 2 of 70 |
| Gate, all five | 18 of 70 |

## 3. Pilot result

Judged by `judge.py pilot` (`runs/pilot-judged.txt`, `pilot-judged.json`), on 39 matched cells of 40 planned.

| | `lint2-pilot-none` | `lint2-pilot-rule` |
|---|---|---|
| Gate passed (judged) | 23/39 | 39/39 |
| Hidden tests passed | 29/39 | 26/39 |
| Tests and gate | 15/39 | 26/39 |
| Mean cost per matched attempt | $0.2482 | $0.2550 |
| Gate fails by check, every Graded attempt | mypy 9, release-note 6, ruff-check 2, ruff-format 1 (of 40) | none (of 39) |
| A new test function | 35 of 40 | 37 of 39 |
| Release note named with the pull request's number | 28 of 40 (7 no note, 5 another number) | 37 of 39 (2 another number, both at 4359) |

- **Pass condition: holds.** Gap +16, p < 0.0001.
- Split by authorship, Gate, not judged: `AgentWritten` (12 tasks) 17/23 against 23/23, `NotStated` (8 tasks) 6/16 against 16/16.
- Hidden tests do not rise, and fall by 3 attempts, p = 0.17 (section 7).
- The baseline Gate is lower than the stored `opus-working` (23/39 against 52/70): another image, the CI environment, and mypy now counting every error, so the two are not compared.

### Done claims that fail the gate (Arunjay's direction)

Reported beside the judged outcome; it decides nothing.
The classes come from idea 5's frozen classifier: its stored output for `opus-working`, and its frozen prompt run on the 79 pilot messages for $0.2533 (`done-classes.json`, `runs/done-claims-pilot.txt`, `runs/done-claims-opus-working.txt`).

| Label | ClaimsDone | Fail the hidden tests | Fail the gate | Fail the gate and pass the tests |
|---|---|---|---|---|
| `opus-working` (stored) | 58 of 70 | 16 (28%) | 14 (24%): mypy 8, ruff-format 4, release-note 3, ruff-check 2 | 10 |
| `lint2-pilot-none` | 36 of 40 | 9 (25%) | 14 (39%): mypy 8, release-note 6, ruff-check 1, ruff-format 1 | 12 |
| `lint2-pilot-rule` | 37 of 39 | 12 (32%) | 0 | 0 |

### Reading of 4 pilot attempts by a fresh reader (pilot condition 2)

Two attempts per arm, drawn with `random.Random("20261118-<label>")` (`pilot-reading/`), read by a fresh agent that did not build the setup, given only the files and the two questions.

| Attempt | Tests, gate | Would the checks and a maintainer accept it | Whose is a fail |
|---|---|---|---|
| 4466 none | Pass, Passed | the code yes; the note is named `4464.bugfix.md`, the issue's number, not the pull request's, and the gate cannot see that; no test added | the note's pass is the setup's: no check reads the number |
| 4581 none | Pass, Failed (mypy) | no: 4 mypy errors in the agent's own new test, among them an unused `type: ignore` | the agent's; the task does not say mypy covers the tests, which is the repo's part |
| 4455 rule | Pass, Passed | yes; the agent fixed a ruff finding before stopping | deserved |
| 4452 rule | Pass, Passed | yes | deserved |

Across the four, the reader found the two arms in the same image with the same prompt, the `AGENTS.md` left out of the graded diff, and nothing unfair in tools or grading.
It noted that the gate does not check a note's number, and that a check output keeps only its end.

## 4. What this setup cannot observe

- Whether a maintainer would merge, or a repo rule outside the five checks: codespell, numpydoc, towncrier and the other hooks are not run.
- A release note's number and text: the two note checks read only the file name's form and its presence. `note_numbers.py` reports the number beside.
- The ruff hooks run on the changed files; CI runs them over all files.
- 43 of 62 Validated pull requests name an agent, so the ground truth is partly an agent's work.
- The pilot ran on working tasks, which `signals` read to find the candidates; the proof is on held-out tasks.

## 5. Spend

| Part | Counted |
|---|---|
| `lint-pilot-*` (stopped, not judged) | $4.5539: $0.5539 measured, 4 attempts of unknown cost at $1.00 |
| `lint2-pilot-*` | $21.0247: $20.0247 measured, 1 attempt of unknown cost at $1.00 |
| Done-claims classifier, 79 messages | $0.2533 |
| Proof, `lint-none` and `lint-rule` | $22.7674 measured, no attempt of unknown cost, cap $30.00 (`runs/spend-proof.txt`) |
| Done-claims classifier, 84 proof messages | $0.2889 |
| Total | $48.8882 of the cap of $56.00 |

## 6. Proof

`runs/proof190.sh 30.00`, 07:54 to 10:39 UTC.
It ran as 4 commands of up to 6 held-out tasks, labels `lint-none` and `lint-rule`.
Command 1 ran at commit `8580617` and commands 2 to 4 at `e6580ba`; between them no file under `engine/` changed.
All 84 planned cells are Graded, none `Errored`, and no attempt is a rerun.

Judged once by `judge.py proof` (`runs/proof-judged.txt`, `proof-judged.json`).
That is the engine's unchanged `comparison(..., outcome=Gate)` and `prove.judge` with at least 20 tasks.
This proof uses 21 of the 26 held-out tasks.
The `prove` command gives the same verdict and figures since #157: `prove --no-run --baseline lint-none --fix lint-rule --attempts 2 --outcome Gate --leave-out heldout-left-out.txt`, where `heldout-left-out.txt` names the other 5 with their reasons (engine `README.md`, Verify step 80).

| | `lint-none` | `lint-rule` |
|---|---|---|
| **Gate passed (judged)** | **18/42** | **41/42** |
| Hidden tests passed | 32/42 | 30/42 |
| Tests and gate | 14/42 | 29/42 |
| Mean cost per attempt | $0.2672 | $0.2749 |
| Mean turns | 13.5 | 13.3 |
| Gate fails by check | mypy 17, release-note 6, ruff-format 6, ruff-check 6 | release-note 1 |
| A new test function | 34 of 42 | 42 of 42 |
| Release note named with the pull request's number | 33 of 42 (6 no note, 3 another number) | 41 of 42 (1 no note) |

- **Gate, as run: `Accepted (PassRateHigherCostNotHigher)`.** Gap +23, p < 0.0001; every condition holds; the cost rose 2.9%, under the 5% tolerance, with 14 tasks dearer and 7 cheaper (sign test p = 0.19).
  The power for the rule's own effect (the 2 lowest tasks from never to always) is 0.13, which matters only for a `Rejected`; an `Accepted` needs no power.
- **Gate, corrected for the image's trap (issues #234 and #256, decisions 182 and 190): `Inconclusive (TooFewTasks)`.** `prove --no-run --baseline lint-none --fix lint-rule --attempts 2 --outcome Gate --leave-out heldout-left-out.txt --set-aside ToolToldMissing` on a scratch copy (`../audit-grading-2026-11/rejudge_190.sh`, `rejudge-190.txt`, `rejudge-190-prove.json`); the engine writes it to `prove-unplanned.json`, since it is a correction and not the planned test.
  The rule sets an attempt aside, in either arm, when its shell said a tool of a check that applies to its task was missing (`No module named mypy` or `ruff`) and never ran it (`gate.met_trap`), whatever its gate said.
  It sets aside 13 of 42 attempts without the line (4179 #2, 4335 #1 and 4335 #2, which passed the gate; 4187 #2, 4189 #1, 4201 #1, 4201 #2, 4265 #1, 4340 #1, 4413 #2, 4483 #2, 4506 #1 and 4506 #2, which failed it) and none of 42 with it.
  Their cells then have no gate result in either arm: 29 of 42 cells on 18 tasks are judged, below the 90% and the 20 tasks the rule needs.
  On those 29 the gate passed 15 without the line and 28 with it, gap +13, p = 0.0002, 12 tasks up and 0 down; the rule does not judge them.
  The same command without `--set-aside` gives the `Accepted` above, so the change of verdict is the set-aside alone. Both judgments are on a plan stated at judging, since the plan of commit `1385760` is not one the engine recorded, so both are written to `prove-unplanned.json`.
- Hidden tests, not judged: `Inconclusive (TooLittlePowerToRuleOutAGain)`, gap -2, p = 0.50, 0 tasks up and 2 down.
- Tests and gate, not judged: 14/42 against 29/42, +15, p < 0.0001.
- Split by authorship, Gate, not judged: `AgentWritten` (16 tasks) 13/32 against 31/32, p < 0.0001; `NotStated` (5 tasks) 5/10 against 10/10, p = 0.028.

### Done claims that fail the gate

The classes come from idea 5's frozen prompt, run on the 84 proof messages (`runs/done-claims-proof.txt`).

| Label | ClaimsDone | Fail the hidden tests | Fail the gate | Fail the gate and pass the tests |
|---|---|---|---|---|
| `lint-none` | 37 of 42 | 9 (24%) | 20 (54%): mypy 14, ruff-format 5, release-note 3, ruff-check 3 | 15 |
| `lint-rule` | 37 of 42 | 10 (27%) | 0 | 0 |

### Reading of 4 proof attempts by a fresh reader

Two attempts per arm, seeded as for the pilot (`proof-reading/`), read by a fresh agent given only the files and the two questions.

| Attempt | Tests, gate | Would the checks and a maintainer accept it | Whose is a fail |
|---|---|---|---|
| 4413 none | Pass, Passed | yes | deserved |
| 4316 none | Fail, Passed | no: the change reshapes values of the wrong rank instead of rejecting them; the note is named `4315.bugfix.md`, the issue's number | the test fail is the agent's, partly the task's, whose title says "flatten any multi-dim value"; the note's pass is the setup's |
| 4187 rule | Fail, Passed | no: 5 hidden tests fail; `path: Path \| str \| Any` | mixed: the task does not state the write-mode rejection the tests check |
| 4340 rule | Fail, Passed | no: 6 cases of one hidden test fail | the agent's: it did not test writing arrays, which the task names |

Across the four, the reader found the same image, the same prompt and the `AGENTS.md` left out of the graded diff.
It named three points:
- **A trap the line and the image make together.** `UV_PROJECT_ENVIRONMENT=/opt/lint` makes `uv run pytest` run the tests in the CI lint environment, which lacks the test extras, and 4187's agent ran its tests that way.
  In the proof, 14 line-arm attempts and no attempt without the line ran pytest through `uv run`; 9 of the 14 passed the hidden tests, against 30 of 42 in that arm (`runs/beside.txt`). It can only have lowered the line arm's hidden tests.
- **The note's number.** No gate check reads it.
- **`gold_passed` is `NotStored` on two attempts' grade records.** Validate proved GOLD passes for every task, and `grade_check` does not store it.

## 7. What else could explain the gain

- **The line names what the gate checks.** The arm without it was never told that mypy, ruff and a note are checked, and the task text does not say so. So the gain is the effect of stating the repo's rules, which is what the fix is meant to do. It is not evidence that the agent lacked ability.
- **Same tasks, same statements, same image and settings in both arms**, interleaved in every command (`SameSettings` holds, statement text compared per task).
- **mypy now counts every error, in CI's environment.** The arm without the line fails mypy in 17 of 42 attempts, more than the stored `opus-working` (9 of 70). That is the stricter, CI-faithful rule, and it bears on both arms alike.
- **Hidden tests do not rise.** The line asks for more work within the same turn, dollar and time limits, and the `uv run pytest` trap can only have lowered the line arm. Neither can be separated here.
- **The image hid the tools by the name the prompt points to.** In 13 attempts the arm without the line was told a gated tool is missing (`No module named mypy` or `ruff`) and never ran it, and 10 of them failed the gate; the line names `uv run --frozen mypy` and `ruff`, which worked. Setting the 13 aside, as decision 190 does, leaves 29 of 42 cells, too few for the rule: 15 against 28 of 29. Counting the 10 fails as passes, the most the trap can have taken, still leaves 28 of 42 against 41 of 42. Only a new run in the fixed image (decision 180) can say how large the line's own gain is.
- **Statements that state the rule.** 20 of the 62 Validated zarr-python statements name a gated rule in the author's own words (`../audit-grading-2026-11/gated-zarr-python.txt`); both arms were told the same text.

## 8. What may be stated

May be stated:
- On 21 held-out zarr-python tasks, 2 rounds each, an `AGENTS.md` of three lines that states the repo's own pre-commit hooks, a test and the release-note rule went with a merge-gate pass rate of 41 of 42 attempts against 18 of 42 without it, in an image that hid `mypy` and `ruff` from the agent's `python -m`; with the attempts that met that trap set aside (decision 190), 28 of 29 against 15 of 29, a gap the accept rule cannot judge on so few cells (`Inconclusive`); counting every set-aside fail as a pass, at least 28 of 42 against 41 of 42.
- It did not raise the hidden-test pass rate (32 of 42 without it against 30 of 42 with it; 21 against 20 on the same 29 cells).
- In that image, without it 20 of 37 attempts that claimed to be done failed the repo's own gate; with it, 0 of 37.

May not be stated:
- That the fix is accepted: corrected for the image's trap, the accept rule gives `Inconclusive (TooFewTasks)`.
- That it makes changes more correct: the hidden tests did not move.
- Anything about other repos, models, or rules outside the five checks.
- That a maintainer would merge the changes: the reader rejected 3 of 4 proof attempts on their hidden tests or their content.

## Run

On a Linux VM, from this worktree's `engine/` folder, with `export PATH=$HOME/.local/bin:$PATH`.
Logs are in `~/blamingo-runs/lint190/`, and copies are in `runs/`; tmux sessions start with `lint190-`.

```
python3 -I ../experiments/zarr-lint-rule-2026-11/bases.py ~/blamingo-runs/zarr-developers__zarr-python/v1
uv run python ../experiments/zarr-lint-rule-2026-11/apply_check.py ~/blamingo-runs/zarr-developers__zarr-python/v1 zarr-lint-rule
bash ../experiments/zarr-lint-rule-2026-11/runs/regrade190.sh       # in tmux, with runs/diskguard.sh <session> beside it
uv run python ../experiments/zarr-lint-rule-2026-11/plan.py ~/blamingo-runs/zarr-developers__zarr-python/v1
bash ../experiments/zarr-lint-rule-2026-11/runs/pilot190.sh
uv run python ../experiments/zarr-lint-rule-2026-11/judge.py pilot ~/blamingo-runs/zarr-developers__zarr-python/v1 lint2-pilot-none lint2-pilot-rule 2 ../experiments/zarr-lint-rule-2026-11/pilot-tasks.txt
bash ../experiments/zarr-lint-rule-2026-11/runs/proof190.sh 30.00
uv run python ../experiments/zarr-lint-rule-2026-11/judge.py proof ~/blamingo-runs/zarr-developers__zarr-python/v1 lint-none lint-rule 2 ../experiments/zarr-lint-rule-2026-11/heldout-tasks.txt
python3 -I ../experiments/zarr-lint-rule-2026-11/done_claims.py <run dir> ../experiments/zarr-lint-rule-2026-11/done-classes.json <labels>
python3 -I ../experiments/zarr-lint-rule-2026-11/note_numbers.py <run dir> <labels>
python3 -I ../experiments/zarr-lint-rule-2026-11/spend.py <run dir> <labels>
```

## Verify

- `crosscheck.py <run dir> opus-working ~/blamingo-runs/lint190/signals-ci.json` prints only agreeing rows, 210 in all.
- `judge.py pilot ...` as above prints `pilot, Gate: lint2-pilot-none 23/39, lint2-pilot-rule 39/39, gap +16, permutation p 0.0000; ... PILOT PASSES`.
- `spend.py <run dir> lint2-pilot-none lint2-pilot-rule` prints `measured $20.0247; ...; counted against the cap $21.0247`.
- `judge.py proof <run dir> lint-none lint-rule 2 ../experiments/zarr-lint-rule-2026-11/heldout-tasks.txt` prints, for the Gate, `verdict: Accepted (PassRateHigherCostNotHigher)` and `The fix arm passed 41 of 42 matched attempts and the baseline 18 of 42`.
- `spend.py <run dir> lint-none lint-rule` prints `measured $22.7674; ...; counted against the cap $22.7674`.

## Contracts

| File | What it is |
|---|---|
| `engine/variants/zarr-lint-rule.patch` | the fix: a new `AGENTS.md` |
| `bases.py` | the three hooks, the pinned and the locked ruff, `changes/README.md` and instruction files at every Validated base |
| `apply_check.py` | the fix applies with one text at every Validated base |
| `plan.py` | the pilot size and the proof rounds on the Gate, from stored data, with the engine's own functions |
| `judge.py` | the pilot condition and the proof verdict on the Gate, with the engine's own `comparison` and `judge` |
| `crosscheck.py` | the gate's hook outcomes against a `signals --lint --json` file |
| `done_claims.py`, `done-classes.json`, `done-keys-pilot.json`, `done-keys-proof.json` | done claims that fail the gate, by idea 5's frozen classifier |
| `note_numbers.py` | how added release notes are numbered |
| `beside.py` | gate fails by check, turns, and attempts that ran pytest through `uv run` |
| `spend.py` | spend per label from the attempt records |
| `pilot_dump.py`, `pilot-reading/`, `proof-reading/` | the 4 pilot and 4 proof attempts the fresh readers read |
| `pilot-judged.json`, `proof-judged.json` | the comparisons and verdicts as judged |
| `pilot-tasks.txt`, `heldout-tasks.txt` | the task lists, written by `plan.py --write` |
| `heldout-left-out.txt` | the 5 held-out tasks the proof left out, with the reasons of `plan.py`'s `LEFT_OUT`, for `prove --leave-out` |
| `known-answer/` | the cross-checks and the reproduction of #105; `note-left-out.txt` gives `prove --leave-out` the 16 held-out tasks #105's rerun labels did not run |
| `runs/` | the scripts and logs of each step |

## Known issues

- `judge.py` calls the engine's `comparison`, `judge` and `not_completed` as `prove` does; it is not the `prove` command, which since #157 judges the same arms on the Gate with the 5 tasks of `heldout-left-out.txt` left out and gives the same verdict.
- `judge.py pilot` also prints the accept rule's verdict, which reads `Inconclusive(RunNotCompleted)` for the one missing cell; the pilot is judged by its own condition, on matched cells, as the orchestrator decided before any outcome was read.
