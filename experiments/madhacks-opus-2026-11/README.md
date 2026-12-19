# MadHacks on opus 5.5, issue #132 so far, November 2026

**Issue #132 is paused after step 1, and no attempt of either pilot passed all its hidden tests: 0 of 31.**
**Steps 2 and 3 have not run, and nothing here is a result about the repo's own `AGENTS.md`.**

- Plan (issue #132): step 1, a known-effect pilot with the planted rule; step 2, a working baseline and the signals comparison; step 3, whether MadHacks's own `AGENTS.md` helps, on held-out tasks.
- Step 1, first command: stopped at its $7.00 cap after 11 of 20 attempts; 0 of 11 passed the hidden tests, and 7 of the 11 failed at collection on a name the hidden tests import that the statement did not give (#134).
- #134 was fixed (pull request #135, decision 138), and step 1 ran again on new labels: 0 of 20 passed the hidden tests in both arms, though the attempts now pass many of them (task 16: 47 of 104, task 47: 39 or 40 of 143).
- At a floor of 0, a pass-or-fail outcome cannot show a difference between arms, so a share-of-tests outcome was built: `TestShare` (#136, then #145).
  On the pilot it gives 0.3088 against 0.3295, p = 0.3125 (decision 143), on a scratch copy that was deleted; the stored run cannot give it (section 4).
- A fresh agent read 4 attempts and found that most failing hidden tests pin interface details the statement never gave.
- 54 of the 67 Validated MadHacks tasks have a pull request body that says Claude wrote or helped write the change, so the interfaces the hidden tests pin were mostly chosen by another Claude session (issue #160, item 2).
- The planted check of step 1 is in `experiments/planted-rule-2026-11/README.md`.
- Measured spend on #132: $17.4459, no attempt of unknown cost, of the $80.00 cap for the issue.

## 1. What was run

| Setting | Value |
|---|---|
| Repository | Arunjay4213/MadHacks, pull requests merged 2026-11-14 and 15; stored run `~/blamingo-runs/Arunjay4213__MadHacks/v1` on a Linux VM |
| Prep | `recheck --no-outcomes`, `validate`, `split --seed 20261116 --held-out 0.5` at 15:51 to 16:04 UTC (`runs/prep-madhacks.sh`): 67 Validated, 27 working, 40 held out |
| Tasks | the 10 lowest-numbered held-out tasks: 16 26 47 70 72 80 87 88 89 90 |
| Labels | `planted-none`, `planted-rule`; then `planted-none-2`, `planted-rule-2` |
| Fix arm | variant `madhacks-planted-rule`, sha256 `de8365a6620abaf8eb4d98121f85d6475cc9ffde2f0befd0953885d2d2a74156`: one line appended to the repo's own `AGENTS.md` |
| Instruction files loaded | `AGENTS.md` and `CLAUDE.md`, in every attempt of all four labels |
| Agent, model, effort | Claude Code 2.1.326 (every record and session), `claude-opus-5-5`, `medium` |
| Auth | `ApiKey`, source `ANTHROPIC_API_KEY`, every session |
| Limits per attempt | 30 turns, $1.00, 1,200 s; a call 600 s and 4 GB |
| Shell, test command, environment, statement | `ContainerShell`, `NotNamed`, `Prepared`, `PullRequestWithInterface` ending "This change is pull request #N." |
| Remote feature flags | as they were, read from the flag cache |
| Gate | none: MadHacks has no workflow file at any base commit (decision 122) |
| `--jobs`, caps | 2; $7.00, then $14.00 |
| Engine | `~/blamingo-exp2` at main `2371e1b` (16:08 to 16:30 UTC), then `8d59aa7` (17:10 to 17:44 UTC), from its reflog |

The variant `madhacks-planted-rule` (its patch and its `.planted.toml`) is not part of the public copy, because the patch quotes `AGENTS.md` of Arunjay4213/MadHacks, a repository that has no license, and no script here rebuilds it; `madhacks-no-agent-files.remove` is still in `engine/variants/`.

### The plan, as written on the issue at 16:01 UTC, before any attempt

- Step 1: 10 held-out tasks, arms `planted-none` (the repo as it is) and `planted-rule`, 1 round, 20 attempts, cap $7.
  Pass: planted check +8 of 10 or more with p <= 0.05; hidden tests not worse by more than 2 of 10; a fresh agent reads 4 attempts.
- Step 2: all Validated working tasks, 2 attempts, label `opus-working`, then `signals --lint` and `cluster`.
- Step 3: held-out set, arms `as-is` and `no-agent-files` (variant `madhacks-no-agent-files.remove`), 2 rounds first, then `prove --plan`.
- Cannot observe: setup failures; anything needing a GPU, network or the JavaScript parts; whether the team would merge; the repo's own Claude settings and skills (not loaded, #81).

At 17:44 UTC, after step 1 was judged, the issue proposed judging MadHacks on the share of hidden tests passed, and left the 10 pilot tasks out of step 3's judgment because their failures had been read.

### What this setup cannot observe

Beyond the plan's list:

- Whose work the ground truth is: 54 of 67 Validated tasks, 21 of 27 working and 33 of 40 held out, have a pull request body that says Claude wrote or helped write the change (`experiments/zarr-note-rule-2026-11/authorship.py`).
  4 of the 10 pilot tasks (72, 80, 87, 90) say so; the count is a lower bound, since a body can leave it out.
  A hidden test that pins an interface then pins a choice another Claude session made.
- The task rule takes the lowest-numbered tasks; issue #160, item 4, says this picks the pull requests that were open longest.

### Files in this folder

| File | What it is |
|---|---|
| `imports.py` | Per pilot task, the requirement lines each label's statement had, the lines #134 added, and the hidden test counts and collection import errors of each attempt. Reads only. |
| `runs/` | `prep-madhacks.sh` with `prep-madhacks.log`, and `mh.sh` with `mh-planted.log` and `mh-planted2.log`, copied from `~/blamingo-runs/exp105/`. |

## 2. Every number

From `experiments/zarr-note-rule-2026-11/labels.py`, `imports.py` and `compare` of the engine at `557cdf5` on a copy of the task files.

### Step 1, first command

| | `planted-none` | `planted-rule` |
|---|---|---|
| Graded attempts | 6 | 5 |
| Hidden tests passed | 0 | 0 |
| Failed at collection on an import of a name the statement did not give | 5 (16, 26, 70, 80, 88) | 2 (16, 87) |
| Measured cost, mean | $0.5970 | $0.5220 |

The names, from the stored test output: `Event` from `steering.eval.scenarios` (16, both arms), `read` from `commands.reader` (26), `normalize` from `commands.dictionary` (70), `Frame` from `engine.tools.demo_run` (80), `prompt_spec` from `engine.final_reader` (87), `STYLE` from `commands.world` (88).

### The bug of #134 and its fix

The fairness check called a name given when it was a whole word anywhere in the base tree or the prompt, so common words such as `read`, `Event` and `Frame` got no requirement line.
The fix (decision 138): a name a hidden test imports from a repo module is hidden unless that module defines it at the base commit.

| Task | Requirement lines before, after | Lines added |
|---|---|---|
| 16 | 32, 35 | `Aligner` from `steering`; `Event` and `main` from `steering.eval.scenarios` |
| 26 | 16, 20 | `KEYWORDS`, `read`, `resolve` from `commands.reader`; `CommandService` from `commands.service` |
| 70 | 17, 19 | `KEYWORDS`, `normalize` from `commands.dictionary` |
| 80 | 31, 33 | `Frame`, `Sent` from `engine.tools.demo_run` |
| 87 | 33, 39 | 7 lines, among them `prompt_spec` from `engine.final_reader` |
| 88 | 29, 34 | 5 lines, among them `STYLE` from `commands.world` |
| 90 | 20, 22 | `ChunkShape`, `ShortChunkMode` from `engine.engine` |
| 47, 72, 89 | unchanged (50, 13, 1) | none |

Effect: attempts that failed at collection on such an import went from 7 of 11 to 0 of 20.
One attempt still did not collect after the fix (26, `planted-rule-2`), on `KeyError: 'label'` inside a test file, an error of its own code.

### Step 1, again after #134

| Task | Fixed tests (decision 143) | Human change passes | `planted-none-2` passed, failed | `planted-rule-2` passed, failed |
|---|---|---|---|---|
| 16 | 57 | 104 | 47, 57 | 47, 57 |
| 26 | 43 | 43 | 11, 89 | did not collect |
| 47 | 140 | 140 | 39, 101 | 40, 100 |
| 70 | 49 | 65 | 47, 30 | 49, 28 |
| 72 | 7 | 14 | 12, 2 | 12, 2 |
| 80 | 23 | 23 | 12, 11 | 11, 12 |
| 87 | 14 | 14 | 0, 14 | 1, 13 |
| 88 | 91 | 116 | 50, 66 | 51, 72 |
| 89 | 1 | 15 | 14, 1 | 14, 1 |
| 90 | 13 | 13 | 7, 6 | 9, 4 |

- Hidden tests passed: 0 of 10 in each arm, permutation p = 1.0000.
- 47 also has 3 `xfailed` and 88 one `skipped` in each arm; at 26 the human change passes 43 and the attempt's run collected 100.
- Measured cost, mean: $0.5834 and $0.5420; turns 13.3 and 14.0; no attempt `Errored`, none at the turn limit.
- The grade itself is sound by the issue's check at 17:44: the human change of task 16 still passes in the current image (a `grade --diff gold` run, not stored).

## 3. The fresh reading

At 18:11 UTC, a fresh agent read 4 attempts (tasks 16, 47, 80, 90), as the issue comment records; the reading itself is not stored.

- Most failing hidden tests fail on interface details the statement never gave: constructors, argument order, return types, a property against a method, option spellings, tuned default numbers.
  A maintainer would mostly accept the work.
- The interface list also left out names (`Aligner.place`, used by many tests) and called one property a method.
- `TestShare` as first built counted tests that already passed at the base commit (task 16: all 47 passes are old tests), which #145 fixed.
- On a small change inside an existing API (task 90) the measure is fair, and the failures are real slips.

Its conclusion: on this repo's feature-sized pull requests, the hidden tests mostly measure whether an agent guessed the human's interface, which no instruction file could change.
With 54 of 67 tasks written with Claude's help, that interface was mostly guessed first by another Claude session.

## 4. TestShare

| Version | Rule | On the pilot |
|---|---|---|
| #136 (pull request #137, decision 139 as first merged) | tests the attempt passes over tests the human change passes, capped at 1; tasks with subtests left out | 7 of 10 tasks judged, means 0.5116 and 0.5386 (decision 143) |
| #145 (decision 143) | only the hidden tests the human change fixes: they fail at the base commit and pass with it, from per-test JUnit results | 10 of 10 tasks judged, means 0.3088 (`planted-none-2`) and 0.3295 (`planted-rule-2`), difference +0.0206, p = 0.3125, exact over 64 label assignments |

The pilot table of decision 143, per task, the mean TestShare of the matched attempts:

| Task | Fixed tests | `planted-none-2` | `planted-rule-2` |
|---|---|---|---|
| 16 | 57 | 0.0000 | 0.0000 |
| 26 | 43 | 0.2093 | 0.1860 |
| 47 | 140 | 0.2786 | 0.2857 |
| 70 | 49 | 0.5510 | 0.5918 |
| 72 | 7 | 0.7143 | 0.7143 |
| 80 | 23 | 0.5217 | 0.4783 |
| 87 | 14 | 0.0000 | 0.0714 |
| 88 | 91 | 0.2747 | 0.2747 |
| 89 | 1 | 0.0000 | 0.0000 |
| 90 | 13 | 0.5385 | 0.6923 |

**These numbers cannot be reproduced from the stored run (issue #160, item 8).**
They come from `fixed-tests` on a scratch copy of the run, which was deleted afterwards.
The stored run has no `fixed_tests` on any task and no per-test results on any of these attempts, so `compare --outcome TestShare` on it prints "no attempts on Validated tasks".
To have them in the run, `fixed-tests --run ~/blamingo-runs/Arunjay4213__MadHacks/v1 --label planted-none-2 --label planted-rule-2` must run there (containers only, no model); it was not run for this write-up.

The table is a harness check, not a result, as decision 143 says: the planted rule does no work for the repo, so no difference is expected.

## 5. Where the issue stands

- Step 1: the planted check passed (`experiments/planted-rule-2026-11/README.md`), and hidden tests sit at 0.
- Steps 2 and 3: paused since 18:11 UTC, until it is decided whether MadHacks can carry a measurement at all, for example restricted to tasks that change an existing API.

## 6. Spend

| Phase | Attempts | Measured cost | Cap |
|---|---|---|---|
| Step 1, first command | 11 | $6.1922 | $7.00 |
| Step 1, again | 20 | $11.2537 | $14.00 |
| Total for #132 | 31 | $17.4459 | $80.00 for the issue |

This write-up started no attempt and no model call.

## 7. What the issue comments say that the data does not

- 16:31 UTC: "Spent $7.00" for the first command; the records hold $6.1922, and $7.00 is its cap.
- 17:44 UTC: "Cost $11.18" and "Spent on #132: $18.18"; the records hold $11.2537 and $17.4459.
- 17:44 UTC: "task 47: 40 and 100"; that is `planted-rule-2`, and `planted-none-2` passed 39 and failed 101.

## 8. What may be stated, and what may not

May be stated, with this folder as the source:

- On 10 held-out MadHacks tasks, Claude Code with `claude-opus-5-5` at medium effort passed all hidden tests in 0 of 20 attempts, with or without one extra line in the repo's `AGENTS.md`.
- Until #134 was fixed, 7 of 11 attempts failed at collection on names the hidden tests import that the statement did not give.
- The attempts pass many hidden tests but not all, so pass or fail sits at the floor on this repo.

May not be stated:

- Any TestShare number as a result: they are a harness check, and they rest on a scratch copy that no longer exists.
- That MadHacks's own `AGENTS.md` helps or does not help: step 3 has not run.
- That the MadHacks hidden tests measure a human design: most of these pull requests say Claude wrote or helped write them.

Whether any of the allowed lines goes on the site is Arunjay's decision.
