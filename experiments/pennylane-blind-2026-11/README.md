# PennyLaneAI/pennylane for issue #226, step 2: mine, validate, split and the gate

**Paused on 2026-11-19 at 19:30 UTC by a direction change: Arunjay's new plan uses only sentry-python, tox, MadHacks and zarr-python, so the validation of the other screened repos stops.**
**PennyLane's Validate of its seeded sample was never finished: 21 of the 120 were checked, in an image whose Formatting check environment was then replaced, and the run waited 7.7 hours for a machine slot after that.**

- Done: the config, the gate and its known answer, mine, one whole-suite run, the forms check, and the reasons each choice was made.
- Not done: Validate of the sample in the final image, the split, the gate fairness on the sample, and the forms check in the final image.
- Step 2 of #226 is free: no agent attempt and no model call. No agent has run on PennyLane, and no agent outcome was read.
- Engine at `origin/main` of 2026-11-19 with the config of this pull request, `engine/repos/PennyLaneAI__pennylane.toml`.

## 1. How large the gradable part of PennyLane's score is

The screen ranked PennyLane second with 183 of 300 measured pull requests whose first CI run failed a rule check that a later run passed (`experiments/repo-screen-2026-11/README.md`).
Almost all of that is docs builds, which are never gate checks:

| Category | Pull requests (of 300) | Checks |
|---|---|---|
| docs | 171 | Read the Docs 140, `Documentation check / sphinx` 23, `Read the Docs check / rtd_check` 16, `Test Documentation Code Examples` 14 + 7 + 6 |
| lint and format | 21 | `Formatting check / black-pylint` 21 |
| changelog | 1 | `Changelog Reminder`, a workflow that comments and fails no job |
| type | 0 | CI runs no type checker on a pull request (`ty` is in the dev group, but no workflow runs it) |

So the part a gate can grade is 22 of 300 (7.3%), and the part a CI check fails is 21 of 300 (7.0%), all of it the one job `black-pylint`.
A pull request counts once per category, so these overlap with the docs share.

## 2. The config

`engine/repos/PennyLaneAI__pennylane.toml`, read from the repo's CI files and contributor docs at the base commits (`bases.py`, `runs/bases-candidates.txt`).

| Key | Value | From |
|---|---|---|
| Install | `uv sync --frozen` of the base's `uv.lock`, groups `dev`, `ci`, `doctest` and `qchem`, and `h5py` at its `uv.lock` version | `unit-test.yml` installs `--group dev --group ci`; the interface jobs add torch and jax, `qchem-tests` the group `qchem`, `data-tests` h5py. `uv.lock` is at every base (since 2026-02-27) |
| Not installed | the group `external-libraries` (pennylane-qiskit from git), catalyst (a nightly build), `stim` (no wheel for linux arm64; it would build from source) | their tests skip, as in CI's jobs that lack them |
| PennyLane's own metadata | a distribution `pennylane` 0.99.0 with the entry points of the base's `pyproject.toml`, and no code | PennyLane finds `default.qubit` and its other devices by entry point (`devices/device_constructor.py`); the engine imports it from the checkout |
| CI's lint environment | `/opt/ci-format`: `uv pip install --group dev`, as `format.yml` runs it, in that file's Python (3.11 until 2026-06-30, then 3.12), with no package newer than the base commit's time (`{base_date}`); `/opt/ci-tach`: the tach `module-validation.yml` pins. The tests' own black, isort, pylint, astroid and tach are removed and those names linked to CI's | the job installs the group fresh, and nothing else; pylint gives other results with jax installed, with `uv.lock`'s numpy, and on another Python (section 5) |
| Test command | `python -m pytest -q -p no:cacheprovider <files>`, `PYTHONPATH` the checkout, `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS` 1 | `unit-test.yml`, step `Run PennyLane Unit Tests` |
| Tests | `tests/*` and `pennylane/devices/tests/*` are tests; only `tests/test_*.py` and `tests/*/test_*.py` are run | `pennylane/devices/tests` is the device suite, which CI runs in its own job with `--device` |
| Unsupported | `pennylane/labs/*` | its own workflow (`tests-labs.yml`, `--import-mode=importlib`), `pytest.ini`, `.pylintrc` and `.coveragerc` |
| `reject_dependency_changes` | true | the image is built from the base's lock |
| Base branch | `main` | |
| Limits | 900 s a call, 2,400 s an attempt, 900 s a Validate run, 8 GB, 2 CPUs, 512 processes, a 1 GB `/tmp` | section 9: set for the hidden test files, since the whole suite fits no attempt |

The config's `dependency_files` gained `.github/workflows/module-validation.yml` after Mine ran, so a pull request that changes that workflow is not `Rejected(DependencyChange)` in this run; such a change does not change the tests.

## 3. Mine

`mine --repo PennyLaneAI/pennylane --since 2026-06-01 --until 2026-11-18 --run-id v1`, 02:11 to 02:44 UTC on 2026-11-19, 1,995 s, with a 1-minute load of 10 to 17 from the other #226 agents (`runs/mine.log`).

| State | Pull requests |
|---|---|
| Candidate | 375 |
| Rejected(NoTestChange) | 133 |
| Rejected(UnsupportedSubproject) | 68 |
| Rejected(OtherBaseBranch) | 27 |
| Rejected(NoSourceChange) | 24 |
| Rejected(DescriptionLeaksFix) | 8 |
| Rejected(DependencyChange) | 6 |
| Merged in the window | 641 |

Mine ran on the engine before #237 (a closing reference inside an HTML comment closes nothing); `closing_check.py` applies that rule to every task file and changes the issue of none (`runs/closing-check.txt`).
18 of the 641 have a linked issue.

## 4. Validate

The sample rule of #226 (decision 184): `validate --sample 120 --seed 20261119 --jobs 2`, in a machine slot.
The sample was drawn at 10:57 UTC from 363 Candidates (the 375 less 11 rejected by the statement checks of an earlier run, and 1 `EnvFailed` by an interrupted run, below); 243 Candidates were not drawn (`run.json` `validate_sample`).

What happened, in order (`runs/validate.log`, `runs/validate-load.log`):

| When (UTC) | What | Why it was stopped or redone |
|---|---|---|
| 03:18 to 03:59 | Validate over every Candidate, `--jobs 2`; the statement checks rejected 11 (`MessageCannotBeStated` 10, `RequirementsAmountToFix` 1); 3 tasks ran | 9003 failed BASE and 9368 RED on `qp.qjit` tests marked `external`, which CI runs only with catalyst: `PYTEST_ADDOPTS` now leaves out `external` and `catalyst`, and `validate --again` (this pull request) made them Candidates again |
| 04:20 to 04:45 | the same, 5 more tasks | pylint failed human change 9458 that CI passed: the Formatting environment then took `format.yml`'s Python and a fresh resolution (section 5) |
| 11:08 to 11:47 | the sample, 21 tasks: 18 `Validated`, 1 `EnvFailed` (9496, 6 jax cases fail at its base), 2 `NotRed` | pylint failed human changes 9556 and 9674 that CI passed: the Formatting environment then resolved as of each base's time, which changes every image |
| 11:47 to 19:30 | the sample again, the 21 named with `--again`, waiting for a slot | never got one; stopped by the pause |

One task, 9461, is `Rejected(EnvFailed)` with `DockerError: Unable to find image`: it was running when the 04:45 run was interrupted and its image removed. That is an end of the engine's stop, not of the task, and #246 changed how `validate` stops; 9461 was not drawn, so it changes no count of the sample.

Counts reached on the sample, in the superseded image (`runs/counts.txt`, `runs/fairness-partial.txt`), reported and not used:

| | Tasks |
|---|---|
| Checked | 21 of 120 |
| Validated | 18 |
| Rejected(EnvFailed) | 1 (9496) |
| Rejected(NotRed) | 2 (9593, 9637) |
| Hidden tests need the network | 0 |

The rejections the heavy-job rule names were made at a 1-minute load of 3.3 to 7.5, below 8; none was validated again.

## 5. The gate

Read from the base commits' own workflow files with `bases.py` (`runs/bases-candidates.txt`): over the 308 distinct bases of the 375 Candidates, `format.yml`'s job `black-pylint` has four forms (black with `-t py311` flags at 68 tasks, `-t py312` flags at 300, `--config ./pyproject.toml` at 7; pylint with `-rn -sn` and labs from 2026-11-12), `module-validation.yml` pins tach 0.28.5 at 368 tasks and 0.35.1 at 7, and the Changelog Reminder's `changelog_regex` is `doc/releases/changelog-dev.md` at 323 and `.rst` at 52.
So each check reads the base's own file.

| CI on a pull request | Diff-checkable | Here |
|---|---|---|
| `format.yml`, job `black-pylint`: black and isort `--check` on `pennylane/` and `tests/`, pylint on the source and on the test files | yes | check `black-pylint`: each line of the base's job, on the changed Python files in the folder it names, in CI's environment (below) |
| `module-validation.yml`, job `tach`: `tach check` | yes | check `tach`: over the whole repo, as CI runs it (it has no per-file mode), with the tach the workflow pins, `base_must_pass` |
| `changelog_reminder.yml`: comments when no changed file matches `changelog_regex`; fails no job | yes | check `changelog`: some changed file matches the base's `changelog_regex`. The repo's rule, "Write a changelog entry for all Pull Requests" (`doc/development/guide/pullrequests.rst`, section "Ready for review?"), has no exemption, and the workflow has no skip label. Whether every human change of the sample keeps it is not measured (below) |
| `docs.yml` (Sphinx), Read the Docs, `rtd-check.yml`, `documentation-tests.yml` (doc code examples, the changelog's examples) | no | docs builds and doc tests are never gate checks; they are 171 of the 183 pull requests of the screen's score |
| `tests.yml` / `interface-unit-tests.yml`, the test matrix, and Codecov | the suite yes | the hidden tests are the first outcome; the whole suite per change is not run |
| `code_security_scan.yml` (bandit, through XanaduAI's shared workflow), `codeql.yml` | in principle | not checks: a workflow of another repo with its own tool versions, and a hosted analysis |
| `.pre-commit-config.yaml` (gitleaks, pyupgrade, isort, black, tach, pylint) | yes | not checks: no CI job runs pre-commit and no pre-commit.ci app comments on PennyLane's pull requests (the screen found no `pre-commit.ci` check and no bot autofix commit in 300) |
| `ty` (in the group `dev` with a baseline file from 2026-11-16) | yes | not a check: no workflow runs it |

CI does not fix anything itself: no pre-commit.ci, autofix.ci or other bot commits to PennyLane's pull requests (screen: bot autofix 0 of 300), so the gate judges the tree as the author left it, as CI does.

### `black-pylint` on the changed files, in CI's environment

- CI's job installs `uv pip install --group dev` and nothing else, resolved when it runs, in the Python of `format.yml`. Three things change pylint's result, each found on a real case:
  - what it can import: in the tests' environment, which has jax, pylint reports `W0223 abstract-method` on `QpPrimitive` (`pennylane/capture/custom_primitives.py`) and a `useless-suppression` at the head of 2026-11-18, where CI's job is green (`black-pylint success`, run 44382447615);
  - the versions: with `uv.lock`'s numpy 2.2.0 (held there by the group `docs`) pylint reports `E1137 unsupported-assignment-operation` twice in `tests/templates/subroutines/arithmetic/test_incrementer.py` on the human change of task 9458, and with the group resolved as of CI's run (numpy 2.4.6, pylint 4.0.5) it does not (`ci_lint_env.sh`, `runs/ci-lint-9458.txt`);
  - the Python: on 3.12 pylint reports `W4904 deprecated-class` (`typing.Hashable`) in `signed_out_multiplier.py` of the same change, which CI's job, on Python 3.11 then, passed (its `black-pylint` check is `success` at the pull request's head, `43623e2`).
  - the day: with the group resolved as of the newest upload in the base's `uv.lock`, a first choice, pylint reports `E0110 abstract-class-instantiated` and `W0223 abstract-method` in `tests/core/operator/test_operator2.py` on the human changes of tasks 9674 and 9556, which CI passed (`black-pylint success` at both heads, `53bebe3` and `db70d0a`). At 9674's base of 2026-06-16 the lock's newest upload was of 2026-05-07; resolved as of each base's own time, pylint is 4.0.6 and both pass (`runs/ci-lint-basedate.txt`).
  So the check runs in `/opt/ci-format`: the group resolved as `format.yml` resolves it, in that file's Python, with no package newer than the base commit's own time (`{base_date}`), the nearest the image can know to the day CI ran on the pull request, which is later. The cost is one image per base commit.
- Versions: black and tach are pinned exactly (`black==26.3.1`, then `26.10.1`; tach by the workflow); isort `~=7.0.0` and pylint `~=4.0.0`, then `~=4.1.3`, are pinned to a patch series, and the resolution takes the newest patch as of the base's time, as CI takes the newest on its day. Where the two days differ, so can the patch; the fairness check below is what shows they agree on the human changes.
- Changed files, not the whole tree: black and isort judge each file alone, and both rcfiles turn off pylint's two checks across files (`duplicate-code`, `cyclic-import`), so on the files a change touches this is CI's result. The whole tree takes about 10 minutes at 2 CPUs (black 96 s, isort 10 s, pylint 149 s on the source and 348 s on the tests, at a load of 13 to 23), which Validate's two runs per task and every attempt would pay.
  What this cannot see: a pylint message that a change causes in a file it does not change, such as a caller of a function whose arguments it changed.
- Every step runs whatever an earlier one gave, as CI's `if: always()` does.
- `config_paths`: `format.yml`, `pyproject.toml`, `.pylintrc`, `tests/.pylintrc`; `tach`: `tach.toml`, `module-validation.yml`; `changelog`: `changelog_reminder.yml`.
- `rule_file` and `rule_section`: `black-pylint` quotes `AGENTS.md`, section "Linting and formatting" (the repo's own text for agents; its contributor guide's section "Continuous Integration Checks" has 5,047 characters, more than `gap` quotes); `changelog` quotes `doc/development/guide/pullrequests.rst`, section "Ready for review?" (1,341 characters); `tach` is the one-line command.

### Known answer

`known_answer.py` on two bases, the newest form (task 10501, base `21451a616e`) and the oldest (task 9457, base `ece2d2eb34`, black with `-t py311` flags, the `.md` changelog), with the engine's own `gate._run_check`, each outcome fixed before the run (`runs/known-answer.txt`: `KNOWN ANSWER HOLDS`, 22 of 22 on both bases):

| Planted change | black-pylint | tach | changelog |
|---|---|---|---|
| none | Passed | Passed | Failed |
| an entry appended to the base's changelog file | - | - | Passed |
| a clean new source module | Passed | - | - |
| a new source module with an unused import | Failed (pylint) | - | - |
| a badly formatted new source module | Failed (black) | - | - |
| a new test module with its imports out of order | Failed (isort) | - | - |
| a new module in `pennylane/math` that imports `pennylane.labs` | - | Failed | - |
| the unused import, and `format.yml` told not to run pylint | Failed: the edit to `format.yml` is left out | - | - |
| a source change, and the reminder told to match `pennylane/` | - | - | Failed: the edit is left out |

The known answer last ran with the Formatting environment resolved as of the lock's newest upload (07:36 UTC); its rerun in the base-date image was queued and never got a slot. The planted cases do not depend on the date, but the run is not of the final config.

### Fairness on the Validated tasks

Not measured in the final image.
On the 18 sample tasks validated in the superseded image, whose Formatting environment resolved as of the lock's newest upload (`runs/fairness-partial.txt`):

| Check | Human change passes | Base passes |
|---|---|---|
| `black-pylint` | 16 of 18: 9556 and 9674 fail, the two cases the base-date resolution fixes (`runs/ci-lint-basedate.txt`) | 18 of 18 |
| `tach` | 18 of 18 | 18 of 18 |
| `changelog` | 18 of 18 | 0 of 18, by design: a base changes no file |

So no human change of these 18 failed the changelog rule; whether every one of the sample does is not known.

## 6. Split

Not done: Validate of the sample did not finish.

## 7. The agent's image: every form of the lint commands (audit part 4, item 1)

PennyLane's config has no hook check and no `lint_install_command`, so an agent's shell runs in the prepared image itself (`gate.agent_uses_lint_image` is false).
`forms.sh` ran each form through the shell of a real `workspace --run ... --task PennyLaneAI__pennylane-10501 --shell ContainerShell` (`runs/forms-10501.txt`; base `21451a616e`, where CI pins black 26.3.1, isort `~=7.0.0`, pylint `~=4.1.3` and tach 0.35.1).
The forms are those PennyLane's `AGENTS.md`, `Makefile`, `doc/development/guide/pullrequests.rst` and `.pre-commit-config.yaml` name; the repo has no `tox`, `nox` or `uv run` target for them.

| Form | In the agent's shell | CI's version | Same as CI |
|---|---|---|---|
| `black`, `isort`, `pylint`, `tach` (bare, as `AGENTS.md` writes them) | run: black 26.3.1, isort 7.0.0, pylint 4.1.3 with astroid 4.3.4, tach 0.35.1, in CI's environment (`/opt/ci-format`, `/opt/ci-tach`) | black 26.3.1, isort 7.0.x, pylint 4.1.x, tach 0.35.1 | yes for black and tach; isort and pylint at the `uv.lock` patch, where CI takes the newest patch of the series |
| `python -m black`, `python -m isort`, `python -m pylint`, `python -m tach` | `No module named ...`, exit 1 | - | no: fails |
| `/opt/venv/bin/python -m <tool>` | the same, `No module named ...` | - | no: fails |
| `make format check=1`, `make lint` | `make: command not found`, exit 127 | - | no: fails; the Makefile also calls `python3 -m isort` and `python3 -m pylint`, which would fail as above |
| `pre-commit run --files <file>` | `git failed. Is it installed`; the image has no git, and pre-commit would also fetch its hook repos from the network | - | no: fails |
| `ls -ld .venv ../.venv` (`AGENTS.md`, step 1) | neither exists, exit 2 | - | as `AGENTS.md` expects when there is no venv |
| the gate's own command lines on a file (`black --config ./pyproject.toml --check`, `isort --settings-path ./pyproject.toml --check`, `pylint -rn -sn --persistent=n --rcfile=.pylintrc`, `tach check`) | run, exit 0 on `pennylane/wires.py` | | yes |

This table is of the first image (02:45 UTC): the Formatting environment was then the `uv.lock` versions in Python 3.12, and the `python -m` forms had no stand-in.
Why the `python -m` forms failed: the config removes black, isort, pylint, astroid and tach from the tests' environment and links the bare names to CI's lint environment, because pylint in the tests' environment, which has jax, reports two findings at a green head (section 5).
In a contributor's checkout after `uv sync` the `python -m` forms work, and give that contributor's environment, not CI's.
After decision 188 the config adds, in `/opt/venv`, a module of each name (`black`, `isort`, `pylint`, `tach`) whose `__main__` hands the call to CI's tool, as the engine's `MYPY_SHIM` does for mypy, so `python -m <tool>` with either python gives CI's.
**That fix is not verified:** the forms check in the final image (`runs/probes.sh`) waited for a slot and was stopped by the pause.
The config does not use `lint_install_command` for it: the engine runs that command without `{base_date}` and in the image's own Python, and hands on only ruff and mypy, while PennyLane's Formatting check needs the base's date and `format.yml`'s Python (3.11 before 2026-06-30).
The repo documents no `uv run` form for these tools; `uv run pylint` in the prepared image would try to sync a project environment with no network.
`make` is missing from the prepared image of every repo (only a `Bare` image gets `bare_system_packages`), and so is git: both are engine faults, the same for every repo, and not changed here.
`--persistent=n`, which `AGENTS.md` asks for, is not needed in the container: `HOME` is `/tmp`, which is writable.

## 8. Statements that name a gated rule (audit part 4, item 2)

`statements.py` on the statements of the 18 sample tasks Validated in the superseded image (`runs/statements-partial.txt`): 2 of 18 name a gated rule, one black and one pylint, both the author's own prose, not a template line.
Over all 375 Candidates at Mine (before the template rule of #241), 22 named one: the changelog 10, pylint 8, black 7, tach 7, isort 4, a lint or format run 4; most are agent-written pull request bodies saying "Pylint, Black, isort, and `tach check` passed", and one is a ticked template line, 9749 "- [x] Add a new entry to the `doc/releases/changelog-dev.md` file".

## 9. One whole-suite run

`runs/whole-suite.sh 24g`: `python -m pytest -n auto -q -p no:cacheprovider tests` with the config's `PYTEST_ADDOPTS`, in the prepared image of task 10501 (base `21451a616e`) on its sealed workspace, at 2 CPUs and a 24 GB limit, in a machine slot, 05:04 to 07:33 UTC on 2026-11-19, at a 1-minute load of 2 to 5 (`runs/whole-suite-24g.txt`).

| | |
|---|---|
| Time | 8,947 s (2 h 29 min) |
| Peak memory | the whole 24 GB limit; the kernel killed a process in the container for memory (`OOMKilled` true), and pytest still ended |
| Result | 161 failed, 60,126 passed, 5,585 skipped, 2,713 xfailed, 103 xpassed |
| Workers | `-n auto` starts 8, because the container shows the machine's 8 cores |

The run's log keeps only its last 40 lines, so the 161 failures are not all named; the ones shown are `lightning.qubit` cases of `tests/transforms/test_defer_measurements.py` and THC template tests, and some may be the process the kernel killed.
So the suite is not claimed clean, and no `suite` measurement at 10 bases was made: one run of it takes 2.5 hours of a slot.
The image's test environment is the same as the one of this pull request's config at that base; only the Formatting check environment changed after the run (section 5).

The hidden tests of one task alone are short: on the 18 sample tasks Validated, Validate's second GOLD run (the task's hidden test files, one process, 2 CPUs) took 16 to 126 s, median 17 s; 14 of 18 under 60 s, 17 under 120 s and all 18 under 300 s (`hidden_times.py`, `runs/hidden-times-partial.txt`).

What this means for an attempt, stated and not worked around:
- The config's limits are 900 s a call, 2,400 s an attempt and 8 GB, set for the hidden test files (Validate's slowest runs take about 150 s each). An agent that runs the whole suite in one call is stopped at 900 s, and with `-n auto` it is killed for memory well before.
- The engine's rule sets a call to at least 1.5 times the whole suite at 2 CPUs; for PennyLane that is 3.7 hours, so the rule cannot hold here.
- CI itself never runs the whole suite in one job: it splits it over about 20 jobs by marker and group.

## 10. What could make an agent's attempt unfair

- The whole suite does not fit an attempt: 8,947 s at 2 CPUs and more than 24 GB with `-n auto`, against a call of 900 s and 8 GB (section 9). An agent that tries it loses the call; an agent that runs only the files it changed is not hurt.
- PennyLane's own `AGENTS.md` and `CLAUDE.md` (`@AGENTS.md`) are in the workspace at 231 of the 375 Candidate bases (from 2026-08-04), and they state the lint commands and the changelog rule. So at those bases the agent is told the gated rules before any line of Blamingo's, and a `gap` line would repeat them.
- The `black-pylint` check runs pylint on the changed files only; a pylint message a change causes in a file it does not change is not seen, which makes the gate easier than CI, not harder.
- isort and pylint are the newest patch of their pinned series as of the base's time; CI took the newest as of its own run, later. Where a patch released between the two changes a finding, the gate and CI differ.
- `python -m pylint`, `-m black`, `-m isort` and `-m tach` hand on to CI's tools; `make` and `pre-commit` are missing in the image (section 7), so the repo's `make format check=1` and `make lint` fail.
- Tests marked `external` or `catalyst` are not run (`PYTEST_ADDOPTS`), and tests that need stim, catalyst or pennylane-qiskit skip; an agent's change to such a test is not graded on it.
- a Linux VM is linux arm64 and CI's runners are x86-64: at task 9496's base 6 `test_xzx_decomposition_jax` cases failed in the first image, so it was `EnvFailed`; the stored log's end does not show why, and numerics of jax on arm64 are one possible cause, not checked.
- The changelog check asks for an edit to `doc/releases/changelog-dev.*`; the pull request number the entry should link is not known to an agent, and the check reads no content, so any edit passes.

## Run

On a Linux VM, from this branch's `engine/` folder, with `export PATH=$HOME/.local/bin:$PATH`; logs in `~/blamingo-runs/pl226/`, copies in `runs/`.
Every heavy command goes through the machine's slot script (at most two heavy jobs on a Linux VM at once).

```
uv run blamingo-engine mine --repo PennyLaneAI/pennylane --since 2026-06-01 --until 2026-11-18 --run-id v1
python3 -I ../experiments/pennylane-blind-2026-11/bases.py ~/blamingo-runs/PennyLaneAI__pennylane v1
uv run python ../experiments/pennylane-blind-2026-11/closing_check.py ~/blamingo-runs/PennyLaneAI__pennylane/v1
bash ../experiments/pennylane-blind-2026-11/runs/start-validate.sh [--again IDS --why TEXT]   # in tmux pl226-validate
uv run python ../experiments/pennylane-blind-2026-11/known_answer.py ~/blamingo-runs/PennyLaneAI__pennylane/v1 10501 9457
uv run blamingo-engine workspace --run ~/blamingo-runs/PennyLaneAI__pennylane/v1 --task PennyLaneAI__pennylane-10501 --out /var/tmp/pl226-ws10501 --shell ContainerShell --keep-images
bash ../experiments/pennylane-blind-2026-11/forms.sh /var/tmp/pl226-ws10501.tools/bash
bash ../experiments/pennylane-blind-2026-11/runs/whole-suite.sh 24g
uv run blamingo-engine gate --run ~/blamingo-runs/PennyLaneAI__pennylane/v1 --show
uv run blamingo-engine split --run ~/blamingo-runs/PennyLaneAI__pennylane/v1 --seed 20261118 --held-out 0.5
python3 -I ../experiments/pennylane-blind-2026-11/statements.py ~/blamingo-runs/PennyLaneAI__pennylane/v1
python3 -I ../experiments/pennylane-blind-2026-11/counts.py ~/blamingo-runs/PennyLaneAI__pennylane/v1 --load-reasons
```

## Verify

- `known_answer.py` prints `KNOWN ANSWER HOLDS`.
- `counts.py` prints the counts of section 4; `gate --show` the table of section 5; `split` again with the same seed and fraction moves no task.

## Contracts

| File | What |
|---|---|
| `history.py` | per commit of a clone since a date, the lines of named files that match a pattern (the tool pins over the window) |
| `bases.py` | per CI definition the gate reads, the distinct texts over the tasks' base commits |
| `closing_check.py` | whether #237's closing-reference rule changes any task's issue |
| `probe_image.py`, `probe_run.sh` | a prepared image of one commit built outside a run, and one command in it with the engine's container settings and its peak memory |
| `known_answer.py` | the gate's known answer |
| `forms.sh` | every form of the lint commands through an agent's shell |
| `statements.py` | the statements that name a gated rule |
| `counts.py` | tasks per state and reason, and the rejections load can cause with their time |
| `settle_progress.py` | which task Validate's statement step is on |
| `ci_lint_env.sh` | CI's Formatting environment rebuilt on the host as of a given time and Python, on a task's human change |
| `fairness.py` | per gate check, on the sample's Validated tasks, the human and base passes and each drop |
| `hidden_times.py` | how long each Validated sample task's hidden tests take alone |
| `runs/start-validate.sh`, `runs/whole-suite.sh`, `runs/probes.sh` | Validate, the whole-suite run, and the forms check with the known answer, through the slot script |
| `runs/wait-progress.sh`, `runs/wait-any.sh` | waits on the logs |
| `runs/` | the logs and outputs named above |

## Known issues

- `black-pylint` runs on the changed files, so it cannot see a pylint message a change causes in a file it does not change (section 5).
- isort and pylint run at the `uv.lock` patch of their pinned series, which can be older than the patch CI resolved on the day.
- `make` and `pre-commit` fail in the agent's shell; the `python -m` stand-ins are not verified in a built image (section 7).
- Validate of the sample, the split, the gate's fairness and the forms check in the final image are not done (paused).
- The gate's definition does not hash `install_command`, so the Formatting environment's changes kept the gate's name; stored records made before them are stale by content, not by name.
