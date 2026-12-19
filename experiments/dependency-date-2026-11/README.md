# Each base's dependencies as of its own date (issue #245)

## Purpose

The proof of the fix of issue #245: a prepared image of a base with no lock file installed that base's dependencies as of one fixed date, the day the config was written, and not as of the base commit's date.
On tox the whole suite failed with no change at 5 of 10 seeded bases (`experiments/audit-grading-2026-11/README.md`, item 4).
No agent ran and no model was called; stored runs were only read, and the measure ran on a scratch copy.
Every image build and container run was in a machine slot, with the load recorded.

## The cause, before the fix

`cause.sh` runs `cause.py` on main's engine at two failing tox bases, one of each group of failures (`cause.txt`, slot from 07:41 to 07:44 UTC, load 3.2 to 2.6).
At each base it builds the prepared image twice, with the config's fixed date (`2026-11-18T00:00:00Z`) and with the base commit's own committer time, and runs the failing tests in both.

| Base | Committed | Packages that differ | Failing tests, fixed date | Same tests, base date |
|---|---|---|---|---|
| 4303 (`c0dff2838a`) | 2026-10-30T01:17:08Z | 15 of 91, among them `virtualenv` 21.15.8 against 21.15.1, `python-discovery` 1.9.5 against 1.6.7, `platformdirs`, `filelock`, `pyproject-api` | 4 failed | 4 passed |
| 3992 (`122bdb60a3`) | 2026-07-20T21:43:07Z | 63 of 128 | 3 failed | 3 failed |

So at 4303 the cause is the date: with the packages of the base's own date the 4 tests pass.
At 3992 it is not: `why.py` (in a slot, load 2.5) shows each of the 3 `test_package_cmd_builder` tests running `python -I -m pip install build` from PyPI inside the test, which fails with no network (`Failed to resolve 'pypi.org'`, `No matching distribution found for build`).
That is a test that needs the network at the older bases, not a dependency version, and this pull request does not change it (Known issues).

## The fix

- `install_command` takes `{base_date}`, the base commit's committer time in UTC (`images.base_date`, from the mirror), and every config with no lock file resolves with `--exclude-newer {base_date}`: tox, moto, conan, MadHacks and marshmallow.
- The date is written into the Dockerfile, so it is part of the image key and of each build record; an old image of a fixed date has another key and is never used again.
- A config with a lock file (zarr-python, cloud-custodian) names no date, so its images and their keys are unchanged.
- A fixed `--exclude-newer` date in `install_command`, `lint_install_command` or `offline_source_command` is refused when the config is loaded.

The test that failed first: `tests/test_pins.py`, class `DependencyDate` (`before-fix.txt`: on main 2 errors, `module 'blamingo_engine.images' has no attribute 'base_date'` and `dockerfile() takes 1 positional argument but 2 were given`, and 2 failures, `ValueError not raised` and MadHacks's fixed date).

## The measure, after the fix

`suite.sh`: `suite --run <copy of tox> --pytest-args "-n 2"` at the same 10 bases (seed 20261119), in a slot from 07:45 to 08:03 UTC, load 2.9 at the start and 3.0 at the end (`suite-tox.txt`, `suite-tox.json`).

| Bases | Before (#243) | After |
|---|---|---|
| 4303, 4319, 4328 | 4 tests fail | clean |
| 3992, 4020 | 3 tests fail | 3 tests fail, the network tests above |
| 4161, 4185, 4276, 4366, 4402 | clean | clean |
| Clean bases | 5 of 10 | 8 of 10 |

Each base ran in 76 to 111 s, far from the 600 s limit, and each image built in 9 to 20 s.

## Stored runs built the old way

`stored_runs.py` lists what each stored run holds that was made in an image of a fixed date (read only):

| Run | Validated | Rejected(EnvFailed) | Graded attempts |
|---|---|---|---|
| tox `v1` | 169 of 381 | 26 | `opus-working` 94, `pilot-none` 10, `pilot-rule` 10 |
| moto `v1` | 85 of 274 | 4 | `baseline` 74, `heldout-none`, `heldout-generic`, `heldout-diagnosed` 38 each, `working-check` 8 |
| conan `v1` | 77 of 175 | 0 | `baseline` 92, `working-diagnosed` 92, three held-out labels 93 each |
| MadHacks `v1` | 67 of 187 | 3 | 167 over 10 labels |
| marshmallow `v0` to `v3-jobs4` | 15 to 18 of 103 | 0 | 20 |
| sentry-python `v1` (#226) | 46 so far | 0 | none |

zarr-python and cloud-custodian install their lock files, so nothing of theirs changes.

What could change, and what it would take:

- Validate verdicts.
  A task judged in an image of newer packages than its base had can have another verdict.
  On tox, 9 rejected tasks have a hidden test file that holds one of the tests that failed here (EnvFailed 3990, 4095, 4109, 4126, 4349, 4401 and 4419, NotGold 4292, NotRed 4277); validated again, 4 of them pass (Stored tox results).
- Grades of stored attempts.
  Every Validated task passed GOLD in its old image, so a grade can change only where a hidden test behaves differently with the older packages.
  On tox, 6 tasks with stored attempts have such a hidden test file (4120, 4162, 4291, 4326, 4328, 4390).
  There GOLD and an empty diff give every hidden test its stored result (Stored tox results).
- What an agent saw.
  An agent at a base like 4303 that ran the whole suite saw 4 failures not of its change; that cannot be undone without new paid attempts.
- Gate records.
  The gate's ruff hooks use the ruff the base pins, so they do not depend on this; a command check that runs in the prepared image (tox's `news`) could, in principle.

## Stored tox results

The two free checks above, run on a scratch copy of tox `v1` with the engine of #247 (`93e995f`); the stored run was only read.
No agent ran and no model was called.

### The 9 rejected tasks, validated again

`stored.sh prep` made the 9 tasks Candidates again on the copy (`stored_reset.py`), and `stored.sh validate` ran `validate --jobs 1` in a machine slot from 19:29:53 to 20:01:13 UTC, load 7.03 at the start and 19.56 at the end (`stored-validate.txt`; `stored-verdicts.txt` from `stored.sh verdicts`).

| Task | Stored | Now | Why |
|---|---|---|---|
| 4126 | EnvFailed | **Validated** | BASE passes with the packages of its date |
| 4401 | EnvFailed | **Validated** | the same |
| 4419 | EnvFailed | **Validated** | the same |
| 4292 | NotGold | **Validated** | GOLD passes twice |
| 3990, 4095, 4109 | EnvFailed | EnvFailed | `NeedsNetwork`: BASE runs `pip install` from PyPI inside a test |
| 4349 | EnvFailed | EnvFailed | BASE fails the same 4 tests as before (`test_virtualenv_api.py` 3, `test_show_config.py` 1), on assertions, in 7.5 s; not examined further |
| 4277 | NotRed | NotRed | the new tests pass on the old code |

- So 4 of the 9 become Validated, and tox `v1` would hold 173 Validated tasks in place of 169 under the new rule.
- No rejection needed a second run under the machine rule: every container exited on its own, none timed out, and each check took about the seconds it took when it was stored.
- The human change of 4401 and of 4419 fails the `news` check, and the gate drops `news` for both (`HumanChangeFails`). Both pull requests have the label `skip news`, as 4429 does, so this is the waiver that `experiments/blind-loop-2026-11/README.md`, section 4, describes.
- The 4 tasks are in neither half of the split, and none has an attempt.

### GOLD and an empty diff at the 6 graded tasks

`stored.sh grades` ran `stored_grades.py`, which grades as `grade --diff gold` and `--diff empty` do, in a machine slot from 20:01:13 to 20:07:18 UTC, load 19.56 at the start and 17.47 at the end (`stored-grades.txt`).

| Task | GOLD | Empty | Hidden tests whose result differs from the stored GOLD1 and RED1 |
|---|---|---|---|
| 4120, 4162, 4291, 4326, 4328, 4390 | Pass at all 6 | Fail at all 6 | 0 at each task, for GOLD and for empty |

- GOLD still passes and the empty diff still fails at every task, test by test as stored, so no stored attempt was graded again.
- The gate was not run here: `grade` prints the gate `NotRecorded` when a task's stored gate record has another definition hash than the config of today.

### The numbers of #216

No number of `experiments/blind-loop-2026-11/README.md` changes, so the write-up was not corrected:
- Hidden tests, baseline 65/94: a grade could change only at the 6 tasks above, and there each hidden test gives the result it gave when stored.
- Gate, baseline 78/94 and pilot 8/10 against 9/10: no gate check depends on the installed packages. `ruff-check` and `ruff-format` run in the CI lint image with the ruff the base pins, and `news` uses the Python standard library alone.
- The 169 Validated tasks and the split are what the stored run holds; the 4 tasks above would be added only by validating the run again.

## Run

On a Linux VM, from `engine/`, with `export PATH=$HOME/.local/bin:$PATH`, each heavy step through the orchestrator's slot script:

```
heavy bash ../experiments/dependency-date-2026-11/cause.sh > ../experiments/dependency-date-2026-11/cause.txt 2>&1   # on main's engine
heavy uv run python ../experiments/dependency-date-2026-11/why.py ~/blamingo-runs/tox-dev__tox/v1 tox-dev__tox-3992 /var/tmp/a245-why <test id>
heavy bash ../experiments/dependency-date-2026-11/suite.sh > ../experiments/dependency-date-2026-11/suite-tox.txt 2>&1
python3 -I ../experiments/dependency-date-2026-11/stored_runs.py ~/blamingo-runs tox-dev__tox getmoto__moto conan-io__conan Arunjay4213__MadHacks marshmallow-code__marshmallow getsentry__sentry-python
bash ../experiments/dependency-date-2026-11/stored.sh prep
heavy bash ../experiments/dependency-date-2026-11/stored.sh validate > ../experiments/dependency-date-2026-11/stored-validate.txt 2>&1
heavy bash ../experiments/dependency-date-2026-11/stored.sh grades > ../experiments/dependency-date-2026-11/stored-grades.txt 2>&1   # add --attempts to grade every stored attempt too
bash ../experiments/dependency-date-2026-11/stored.sh verdicts > ../experiments/dependency-date-2026-11/stored-verdicts.txt
bash ../experiments/dependency-date-2026-11/stored.sh clean
```

## Verify

- `uv run python -m unittest discover -s tests -p test_pins.py -k DependencyDate` passes 4 tests, which fail on main (`before-fix.txt`).
- `suite-tox.txt` ends with `whole suite (tests) at 10 bases of 169 Validated tasks, seed 20261119: 8 clean`.
- `stored-verdicts.txt` shows `now Validated` for 4126, 4401, 4419 and 4292, and the stored reason for the other 5; `stored-grades.txt` shows `gold: Pass (stored Pass)` and `empty: Fail (stored Fail)` with `tests that differ from the stored run: 0` at each of the 6 tasks.

## Contracts

| File | What it is |
|---|---|
| `cause.py`, `cause.sh`, `cause.txt` | the two images of one base, their package differences and the failing tests in each, on main's engine |
| `why.py` | the error lines of given tests at one base in the image of the new rule |
| `before-fix.txt` | the new tests on main's code |
| `suite.sh`, `suite-tox.txt`, `suite-tox.json` | the whole suite at the 10 seeded bases with the new rule |
| `stored_runs.py` | per stored run, the verdicts and attempts made in images of a fixed date |
| `stored.sh`, `stored_reset.py` | the scratch copy of tox `v1` with the 9 rejected tasks made Candidates again, and the steps run on it |
| `stored_grades.py`, `stored-grades.txt` | per task, GOLD and an empty diff (and with `--attempts` every stored attempt) graded in the image of the new rule, beside the stored results test by test |
| `stored_verdicts.py`, `stored-verdicts.txt`, `stored-validate.txt` | the 9 tasks' new verdicts beside the stored ones, and the validate log |

## Known issues

- At 3992 and 4020 three `test_package_cmd_builder` tests install `build` from PyPI inside the test, so they fail in any container with no network; at the newer sampled bases they pass. Not changed here: a `--deselect` would change Grade for a hidden test file that holds one of them (4287, 4291, 4328 and 4390 are Validated with that file).
- `cause.py` and `why.py` call the engine's functions of their day: `cause.py` ran on main before the fix, and `ensure_image` takes a date since.
