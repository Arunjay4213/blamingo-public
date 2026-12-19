# Changes CI would pass that are wrong (counted from stored runs, 2026-11-19)

**Result: on tox, CI would have passed 73 of 93 opus changes and 20 of those 73 failed the team's tests for the same pull request. On zarr-python it is 13 of 48.**
**Over the whole suite (section Whole suite, partial and on hold): of 26 tox changes that fail the team's tests, CI would pass 21.**

## Purpose

Arunjay, 2026-11-19: "if ci fails, they will already know because their push didn't go through and their agent will just fix it. what does blamingo add".
A change that fails CI is fixed on the next push.
The change only Blamingo can see is the one CI passes and the team's own tests for that pull request fail.
This folder counts those in runs already stored, with no agent run and no model call.

## Run

On a Linux VM, in `engine/`, reading a stored run only:

```
uv run python ../experiments/green-but-wrong-2026-11/green.py ~/blamingo-runs/<owner>__<repo>/v1 opus-working > <owner>__<repo>.json
uv run python ../experiments/green-but-wrong-2026-11/repeats.py ~/blamingo-runs/zarr-developers__zarr-python/v1=opus-working \
  ~/blamingo-runs/tox-dev__tox/v1=opus-working ~/blamingo-runs/cloud-custodian__cloud-custodian/v1=opus-working \
  ~/blamingo-runs/getsentry__sentry-python/v3=sonnet-working > repeats.json
```

The site copies the four files unchanged into `site/src/data/measured/` (`green/` and `repeats.json`), with `index.json` made by the engine's `index` beside them (`engine/README.md`, index).

## What is counted

Each Graded attempt of the label that has a gate result is one change.
The attempts are the engine's counted ones (`states.counted_graded`): the latest per attempt number, and never a grade made before its task was validated again (review B3).

| Name | Meaning |
|---|---|
| CI would pass | every check of the repo's merge gate passed (lint, format, type check, release note, as the repo's config lists them), and no test outside the task's fixed tests failed |
| right | the hidden tests passed: the tests the team wrote for that pull request, which the agent never saw |
| wrong | not right |

## Numbers

All with `claude-opus-5-5` at medium effort, label `opus-working`, working set.

| Repo | Tasks | Changes | CI would pass | Of those, wrong | Right in all |
|---|---|---|---|---|---|
| tox-dev/tox | 93 | 93 | 73 | 20 | 65 |
| zarr-developers/zarr-python | 35 | 70 | 48 | 13 | 48 |
| cloud-custodian/cloud-custodian | 36 | 71 | 68 (lint check only) | 21 | 49 |

The per-area rows are in each json file under `rows`.
The first cloud-custodian count, 37 tasks, 73 changes, 69 passing the lint check and 22 of those wrong, included the two grades of task 10634, made before the `recheck` of 2026-11-17 19:04 moved `test.env` into its test patch (review B3).

## What this cannot say

- "No test that passed before now fails" is judged only in the test files the task's pull request touches, not in the repo's whole suite, so a change that breaks a test elsewhere counts here as one CI would pass.
- cloud-custodian's run stored no per-test results (`no_results` 71 of 71), so its 68 is the lint check alone and is not comparable with the other two.
- tox has 1 attempt per task and the other two have 2.
- One tox change is left out and named in the file's `left_out` (task 4332): its tests did not run to an end, so whether a test that passed before fails is not known. tox has 94 working tasks and 93 are counted.
- "Wrong" is "fails the team's tests for that pull request". A change that solves the ticket another way than the team did is counted wrong.
- These are working-set tasks, counted after the fact. Nothing was planned before the runs, so this is a description and not a tested claim.

## Repeats: 59 of 66

`repeats.json` holds one row per graded attempt (`right` is whether it passed the team's tests): 304 attempts on 188 tasks of 4 repos, the three above with `claude-opus-5-5` and sentry-python's 3-round `sonnet-working` label with `claude-sonnet-5-5`.
It was written by `repeats.py` for the site, whose `site/src/data/measured.ts` counts this figure.

| Count | Value |
|---|---|
| Tasks tried more than once | 93: cloud-custodian 35 and zarr-python 35 at 2 attempts, sentry-python 23 at 3; tox's 94 tasks and 1 cloud-custodian task have 1 attempt |
| Attempts on them | 209 |
| Failed attempts on them | 66, of which 59 on tasks where every attempt failed |
| By task | 26 of the 33 tasks with a failed attempt failed every attempt (zarr-python 10, cloud-custodian 9, sentry-python 7); 19 of the 26 were tried only twice; 60 tasks passed every attempt |

The first count, 61 of 68 on 306 attempts and 27 of 34 tasks, included cloud-custodian 10634's two Fail grades, made before the task was validated again (review B3).

- The attempts of a task are repeats of the same prompt with no feedback, so this says nothing of a retry that is told what failed.
- It says that failures repeat on the same tasks, not why they fail.
- Nothing was planned before the runs, so this too is a description and not a tested claim.

## Whole suite (issue #264, 2026-11-19): partial, on hold

**On hold since 2026-11-19 about 20:30 UTC: new experiment work stopped, and the orchestrator stopped this run at a clean point.**
**Only tox was measured, 26 of its 29 changes that fail the team's tests: CI would pass 21 of them, against 20 of 28 by the touched-files count.**
**zarr-python, cloud-custodian and MadHacks have no whole-suite number yet.**

### Method

The engine command `ci-would-pass` (`engine/README.md`, section ci-would-pass; decision 201) judges each Graded attempt that fails the hidden tests:

1. the stored merge gate must pass;
2. the repo's whole suite, as `suite` runs it with the config's deselections, runs at the base commit once and with the change's whole diff, the agent's own tests included and the team's hidden tests left out;
3. no test may fail with the change that did not fail at the base: a test that passed there (`TestsRegressed`), the agent's own new test or a file that no longer collects (`NewTestsFail`), or a suite that writes no report (`NoTestReport`);
4. a failing test whose file passes when run again alone is not counted.

Known answer first: limited to the touched test files (`--touched-files`), the command gives tox 20 of 73 and zarr-python 13 of 48, with tox's 4332 left out as `NoTestResults`, as `green.py` did (`engine/tests/test_ciwouldpass.py`, written and failing before the command existed, commit 97c4d04).

### Run

On a Linux VM, 2026-11-19 19:14 to about 20:30 UTC, on a scratch copy of `tasks/` and `run.json`, in slot 3 (the orchestrator's) at `--jobs 1`, `--pytest-args "-n 2"`, load 4 at the start and 11 to 16 later (other agents' validations).
Each tox base suite took 77 to 139 s; at the bases measured, 3 tests fail at the base with no change, and are not counted against any change.
The records were checked on the copy, then added to the stored run by a script that writes a task file only when it equals the stored one with the new `ci_check` taken out: 26 task files and 17 base records under `ci-base/`.
The next `ci-would-pass` on the stored run with the same arguments measures only the 3 changes left.

```
cd engine
uv run blamingo-engine ci-would-pass --run ~/blamingo-runs/tox-dev__tox/v1 --label opus-working --pytest-args "-n 2" --show --json ../experiments/green-but-wrong-2026-11/tox-dev__tox.whole-suite.json
```

### tox, `opus-working`, the changes that fail the team's tests

| Count | Whole suite | Touched test files |
|---|---|---|
| Changes that fail the team's tests | 29 | 29 |
| Measured | 26 (3 not run: 4342, 4377, 4386) | 28 (4332 has no per-test results) |
| CI would pass | 21 | 20 |
| CI would fail: a gate check | 4 (4014, 4120, 4289, 4322) | 4, the same |
| CI would fail: a test | 1 (4332, `NoTestReport`) | 4 (4111, 4295, 4296, 4342) |

| Area | Failed the team's tests | Whole suite: CI would pass / measured | Touched files: CI would pass / measured |
|---|---|---|---|
| `tox` | 4 | 3/3 | 4/4 |
| `tox/config` | 12 | 8/11 | 6/12 |
| `tox/tox_env` | 12 | 10/12 | 9/11 |
| `tox/util` | 1 | 0/0 | 1/1 |

Where the two counts differ:
- 4295 and 4296: the touched-files count failed them on tests the team's pull request adds (`test_pip_install_whole_substitution_can_supply_requirements[...-unicode-separator]`, `test_ensure_empty_dir_uses_path_without_open_flag[directory]` and `[nofollow]`). Those are hidden tests the change misses, not tests CI runs, so CI would pass both.
- 4111: `test_config_deps_req` and `test_deps_show_binary_options_as_pip_gets_them[comment-kept]` fail in the team's version of the test files and pass in the whole suite with the agent's own version, so CI would pass it.
- 4332: the stored diff deletes `src/tox/tox_env/python/virtual_env/package/pyproject.py`, which tox imports, so pytest stops at import and writes no report. CI would fail it; the touched-files count could not place it.
- In the 26 measured, no test that passed at the base failed with the change in the whole suite.
- 28 of the 29 changes edit a file under the test globs (the diff's paths, `diff_touches_test_files`), and so do all 21 that CI would pass.

### What this cannot say

- It is tox alone, 26 of 29 changes, one attempt per task.
- The gate result is the stored one, of gate definition `d337d6bbc073074b` made on 2026-11-18; the config's gate is now `c5d935ce34f776b4`, and the stored result was not made again. The touched-files count reads the same stored result.
- tox's CI also runs its `type` env, which the gate does not run (`engine/README.md`, Merge gate), and a change that edits the dependency files runs in the base's image.
- The command's other limits are in `engine/README.md`, section ci-would-pass.
- Working-set tasks, counted after the fact, so this is a description and not a tested claim.

### To finish

On a Linux VM, each in a machine slot at `--jobs 1`, on a scratch copy first: tox (3 changes left), zarr-python and cloud-custodian with `--label opus-working --pytest-args "-n 2"`, MadHacks with `--label as-is` and no `-n` (it has no pytest-xdist and no gate).
Left, by the stored gate results: 48 changes whose gate passed or that have no gate (tox 3, zarr-python 17, cloud-custodian 22, MadHacks 6), at 32 base commits (tox 3, zarr-python 11, cloud-custodian 13, MadHacks 5).

Files: `tox-dev__tox.whole-suite.json` (the summary and one row per change, from the stored run).
