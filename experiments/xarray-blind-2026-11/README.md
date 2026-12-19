# pydata/xarray for the blind loop (issue #226, step 2)

**Paused on 2026-11-19 at 19:30 UTC by a direction change: Arunjay's new plan uses only sentry-python, tox, MadHacks and zarr-python, so xarray's step 2 stops here with what is below.**

Step 2 of #226 on `pydata/xarray`, the first repo of the screen (`experiments/repo-screen-2026-11/README.md`): mine, validate, split and the merge gate, with no agent and no model call, $0.
No agent has run on xarray, and none ran in this step.

- Mined: 313 merged pull requests from 2026-06-01 to 2026-11-18, 151 Candidates.
- Validated a sample of 120 drawn with the seed 20261119 (31 not drawn): **91 Validated**, 24 `NotRed`, 3 `EnvFailed`, 1 `MessageCannotBeStated`, 1 `PromptTooLong`.
- Split with the seed 20261119 and a held-out share of 0.5: **29 working, 62 held out**.
- Gate `625ee818fae8c32d`: pre-commit.ci's `ruff-check` (both entries) and `ruff-format`; every human change and every base of the 91 passes both, so no task drops a check.
- Left out: mypy (pinned, but CI solves its environment when it runs; 15 errors at a green base in this image), every docs build, the doctests and the network checks. xarray's CI has no changelog check.
- Whole suite at task 11900's base: 23,143 passed, 0 failed, 833 s at 2 CPUs, peak 6.7 GiB, at a load of 10 to 30 outside a slot.
- Not finished: `suite` at 10 seeded bases in a slot, the forms check again after decision 188, and a known-answer check of the gate.

The split's seed is 20261119 with a held-out share of 0.5, as tox used, recorded in `2cc8cc7` before Validate started.

## 1. Why xarray

The screen ranked it first: 100 of 157 measured task-like human pull requests had a rule check fail on the first CI run and pass later.
By check name (`runs/measure/pydata__xarray.jsonl` of the screen): Read the Docs 74, `CI Additional / Mypy` 26, `pre-commit.ci - pr` 18, `Mypy 3.11` 12, the typing test cells 14, `Mypy 3.12` 5.
Without docs builds it is 51 of 157, mostly mypy and pre-commit.ci.
This matters below: the gate can keep pre-commit.ci's ruff hooks, but not mypy (section 4).

## 2. The repo config

`engine/repos/pydata__xarray.toml`, read from the repo's CI (`.github/workflows/ci.yaml`, `ci-additional.yaml`), `pixi.toml`, `pyproject.toml`, `.pre-commit-config.yaml`, `AGENTS.md` and `doc/contribute/contributing.md` at the base commits.

| Part | What CI and the docs do | Here |
|---|---|---|
| Install | pixi environments from conda-forge, solved when CI runs (`pixi.lock` is not committed); the test cells use the features test, backends, accel, numba, dask, viz, extras | from PyPI: the project's dependencies, every extra and the `dev` group of the base's `pyproject.toml` (its `xarray[complete,types]` is the project itself and is left out), plus the PyPI names of the test features' packages that `pyproject.toml` lacks (pint, array-api-strict, numexpr, jax, rasterio, boto3, aiobotocore, toolz, tzdata), resolved as of the base commit's own date (`{base_date}`, issue #245), so one image per base, Python 3.12, with `g++` for a package that had no aarch64 wheel on a base's date (cartopy 0.25.0 on 2026-07-30) |
| Left out of the install | iris | `cf-units` has no linux aarch64 wheel and does not build without udunits2, so the iris conversion tests skip |
| The project | installed by pixi-build | imported from the checkout (`PYTHONPATH`); the install writes the metadata of a distribution `xarray` 9999 with the base's entry points and no code, because xarray finds its dask chunk manager by its own entry point |
| pytest | `python -m pytest -n 4 --timeout 180 --cov ...`; network, flaky and mypy tests skip unless asked | `python -m pytest -q -p no:cacheprovider -n 2`, one worker per container CPU; the same default skips |
| Test files | `testpaths = ["xarray/tests", "properties"]` | `test_globs` `xarray/tests/*` and `properties/*`; the root `conftest.py` travels with the hidden tests (`test_support_globs`) |
| Time limit | the slowest cells take about 20 minutes (`timeout-minutes: 60`) | measured below |

### Whole suite

`runs/suite.sh` runs `pytest -n auto xarray/tests properties` in the prepared image of task 11900 (the newest base), with the container settings of the engine: 2 CPUs, 8 GB, no network.

| Run | Result | Time | Peak memory | Peak processes | Load average (1, 5, 15 min) |
|---|---|---|---|---|---|
| first image (`runs/suite-11900-a.txt`) | 6 failed, 39 errors, 20,877 passed | 931 s | 6.5 GiB | 512, the limit then | 13.0 to 11.7, with peaks to 32 |
| with `tzdata` and 1,024 processes (`runs/suite-11900-b.txt`) | 23,143 passed, 0 failed | 833 s | 6.7 GiB | 571 | 10.8 at start, 29.5 at end |

The first run's errors: four test files did not collect because the base image's time zone data lacks legacy names (`No time zone found with key US/Pacific`); conda-forge's Python carries `tzdata`, so the install adds it.
Its process count stopped at the limit of 512.

From the second run: `test_timeout_seconds` 1,260 (1.5 times 833 s, rounded up to a minute), `attempt_timeout_seconds` 3,420 (900 s plus three runs), `container_memory` 8g, `container_pids` 1,024.
Both runs were before the dependency-date rule (issue #245) and outside a heavy slot, at one base only; `suite` at 10 seeded Validated bases in a slot (decision 181) was queued and stopped by the pause, so the claim of a clean suite holds for task 11900's base alone.

## 3. Mine, Validate, Split

### Mine

`mine --since 2026-06-01 --until 2026-11-18 --run-id v1` (`runs/mine.log`): 313 merged pull requests, 151 Candidates, 136 `NoTestChange`, 18 `NoSourceChange`, 8 `DescriptionLeaksFix`.
The run was mined four times with the same window and the same counts, each time before any result of it was kept:

| Mine | Engine | Why it was mined again |
|---|---|---|
| 1 | `97d6751` | not kept: main gained the HTML-comment rule of #237 before Validate started (no linked issue changed) |
| 2 | `f99656d` | not kept: 18 tasks were validated over every Candidate before the sample rule (decision 183), and then main gained decision 181's template rule, under which 33 of 313 prompts change (`prompt_diff.py`) |
| 3 | `ca7734e` | not kept: the sample's first 30 tasks were validated in images that held pre-release numba (below), so the run was set aside and every sample task is validated in the corrected images |
| 4 | `3526400` | the run reported here; its prompts equal mine 3's |

### Validate

`validate --sample 120 --seed 20261119` (the orchestrator's sample rule, decision 183), in a heavy slot through `runs/validate226.sh`: 120 of the 151 Candidates drawn, 31 not drawn.
`--jobs 2` from 11:48:04 to 17:24:15 UTC (20,171 s, stopped cleanly on the orchestrator's word, 106 tasks done), then `--jobs 1` from 17:24:16 to 18:20:36 UTC (3,380 s, the last 12), engine of `0c4306a` (`runs/validate.log`).
The 1-minute load average, sampled every 5 minutes (`runs/validate-load.log`), was 4.4 to 18.7, and above 8 in 44 of 79 samples, from the other repos' validations and baselines.

| State | Tasks of the sample |
|---|---|
| Validated | 91 |
| Rejected(NotRed) | 24 |
| Rejected(EnvFailed) | 3 |
| Rejected(MessageCannotBeStated) | 1 |
| Rejected(PromptTooLong) | 1 |

(`sample_states.py`, `runs/sample-states.txt`.)

- `NotRed`: in each of the 24 the first RED run ran the hidden tests and they passed on the old code (no run where every test skipped; `runs/sample-states.txt` and the task files). Many are maintenance pull requests, such as 11499 (pre-commit hooks), 11649 (Python 3.11 dropped) and 11775 (docstring lint). Whether a new test skipped there for a package the image lacks was not read per task.
- `EnvFailed`, all three at BASE, none from a time limit:
  - 11763 and 11784: `test_groupby_bins_datetime_mean` and `test_groupby_bins_mean_time_series` raise `OverflowError` from `numpy_groupies` at the base, with no change: the PyPI versions of the base's date differ from the conda-forge ones CI ran. The other 13,945 and 1,001 tests passed.
  - 11423: the only touched test file, `test_dask_expr_protocol.py`, skips whole at the base (`importorskip("dask_array")`; the package is in neither the base's `pyproject.toml` nor its pixi test features), so pytest exits 5.
- The heavy rule asks that a rejection for a reason load can cause, made while the load was above 8, be validated again in a slot. 11763 (17:05) and 11784 (15:26) were judged at loads above 8. They were not validated again: their failures are an exception raised by a library and a skipped file, which a time limit or load does not cause, and the engine had no command to make a rejected task a Candidate again until `validate --again` (engine Verify step 102) reached `main` after the pause. This is a deviation from that rule, stated here.
- The Validated include 0 tasks from the runs set aside.

### Split

`split --seed 20261119 --held-out 0.5` (`runs/split.txt`): 29 working, 62 held out.
The hash rule put 68% of the tasks in the held-out set; the seed was recorded before Validate, so the split stands.
The 68% is not chance: the sample and the split hashed the same `<seed>:<task id>` with the same seed, so the split held out every sampled task of low hash (issue #271, decision 197).
With independent draws, on a scratch copy, the same 91 split with the seed 20261118 are 54 working and 37 held out.

What the environment needed, each found by a failure and fixed at its cause before the reported run:

| Failure | Cause | Fix |
|---|---|---|
| Whole suite at 11900: 4 files did not collect | the base image's time zone data lacks legacy names (`US/Pacific`) | `tzdata` in the install, which conda-forge's Python carries |
| Whole suite at 11900: the process count stopped at 512 | 8 xdist workers with numba and dask threads | `container_pids` 1,024 (571 used) |
| Image of task 11067 (base of 2026-07-30) did not build | cartopy 0.25.0 had no linux aarch64 wheel then and builds from source | `g++` in the image |
| BASE failed 476 and 744 tests at tasks 11430 and 11461 (`AttributeError` from numba) | resolved by date, uv took the newest numpy and then numba 0.63.0b1 or 0.67.0rc1, the only numba for it, at 9 of 53 images; conda-forge has no pre-releases and takes an older numpy | `--prerelease=disallow`: at 11430's date uv then takes numpy 2.4.6 and numba 0.66.0 |

## 4. The merge gate

The gate is two of xarray's own CI checks, pre-commit.ci's ruff hooks `ruff-check` and `ruff-format`, run as the base commit's `.pre-commit-config.yaml` defines them with the ruff its rev pins (`engine/repos/pydata__xarray.toml`).
Gate `625ee818fae8c32d` on the 91 Validated tasks (`gate --show`, `runs/gate-show.txt`), the same name after the merges of #249 and #251:

| Check | Human change passes | Base commit passes | Dropped |
|---|---|---|---|
| `ruff-check` (both entries from 2026-10-21) | 91 of 91 | 91 of 91 | none |
| `ruff-format` | 91 of 91 | 91 of 91 | none |

So no check needed `base_must_pass` handling or a repo rule for a failing human change, and none has a `rule_file`: both are hook checks, whose sentence is the hook's own command.
The ruff of the bases: 0.15.15 to 0.17.3, all tags; 28 of the 91 bases have the second `ruff-check` entry (`hook_defs.py`, `runs/hook-defs-validated.txt`).
#249 made that entry run; every gate record above was made after its merge (11:57 to 18:20 UTC, engine `0c4306a`), and every human change and base passes it, so it dropped the check for no task.
No check is a changelog or news rule, because xarray's CI has none (below).

| CI on a pull request | Diff-checkable | Here |
|---|---|---|
| pre-commit.ci: `ruff-check` (args `--fix --show-fixes`) and `ruff-format` of `astral-sh/ruff-pre-commit` | yes | hook checks, with the ruff of the base's rev (0.15.15 to 0.17.3 over the Candidate bases, all tags) |
| pre-commit.ci: the second `ruff-check` hook, `ruff-check-docstring-sections` (`--preview --select D420,DOC102,DOC202,DOC402`), from 2026-10-21 | yes | part of `ruff-check`: since #249 (`705a8cc`) every entry of a ruff hook runs with its own args and files |
| pre-commit.ci: trailing-whitespace, end-of-file-fixer, check-yaml, debug-statements, mixed-line-ending, pygrep hooks, blackdoc, prettier, validate-cff, taplo, validate-pyproject, typos, zizmor, sync-mypy-version | yes | not checks: the engine runs only the ruff and mypy hooks |
| `ci-additional.yaml`, jobs Mypy and Mypy 3.12 (3.11 before 2026-10-01): `python -m mypy` in pixi's typing environments | yes, but not as CI ran it | not a check: mypy is pinned by the base, but what it reads is solved when CI runs (below) |
| the pre-commit `mypy` hook (mirrors-mypy) | | `stages: [manual]`, so pre-commit.ci does not run it |
| `ci.yaml`, the typing test cells (`pytest -m mypy --run-mypy`) | the suite yes | tests, not a rule; the hidden tests are the first outcome |
| `ci-additional.yaml`, Doctests (`pytest --doctest-modules xarray -Werror`) | in principle | a test run, not a lint, format, type or changelog rule, and `-Werror` fails on warnings of the unpinned dependencies |
| `ci-additional.yaml`, Stubtest | | `continue-on-error: true`, informational |
| `ci-additional.yaml`, Pyright | | runs only with the label `run-pyright` |
| `ci-additional.yaml`, Minimum Version Policy, actions lockfile, zizmor | | need the network (conda metadata, `gh`, GitHub Actions) |
| `ci-additional.yaml`, generate-aggregations and generate-ops are up to date | when a change edits the generators | each runs `pre-commit run --all-files`, which needs the network for the hook environments; 7 of 151 Candidates touch those files |
| `ci-additional.yaml`, Check redirects of moved doc pages | | reads the whole git history of `doc/`, which a one-commit checkout does not have; a docs check |
| Read the Docs build | | a docs build, never a check |
| `doc/whats-new.rst` | | no CI job asks for an entry; the pull request template has a checklist line. 129 of 151 Candidates edit it |

pre-commit.ci applies fixes itself (`autofix_commit_msg: "style: pre-commit fixes"`): on a pull request it pushes a commit that fixes what its hooks can fix, ruff's fixable findings and formatting included.
The gate judges the change after those fixes (decision 181): the ruff hooks first run as the config defines them, `--fix` kept, and the check-only command decides, so a fixable finding does not fail the gate, as it does not block a pull request in the repo.
The screen counted such a bot commit on 19 of 157 measured pull requests.

### Why mypy is not a check

`runs/mypy-11900.txt`, at the base of task 11900, where CI was green, in the prepared image (mypy 2.4.1, the base's pin):

| Environment | mypy result |
|---|---|
| the image as installed (pandas-stubs 3.1.0, numpy 2.5.5) | 15 errors in 7 files, 85 s at load 30 to 36 |
| pixi.toml's cap `pandas-stubs<=2.3.3.251219` resolved by uv, which takes numpy down to 2.3.5 | 4 errors in 2 files |
| pandas-stubs 2.3.3.251219 forced beside numpy 2.5.5 (`--no-deps`) | no issues |

CI's environment is whatever pixi solves when the job runs, and before 2026-09-28 its stubs came from `mypy --install-types` over the network.
So no image holds the environment of a base's CI run, and building one would be choosing versions by hand until a base passes.
This is tox's `type` env case (decision 170).
It is the largest share of xarray's human first-push misses, so it is the largest thing this gate cannot see.

## 5. What an agent's container gives (addendum, check 1)

`runs/agent_tools.sh` builds a real `workspace --shell ContainerShell` of task 11900 in a heavy slot and runs every form of the lint and type commands through the agent's own shell (`runs/forms.sh`), then the gate's two hook commands as the gate states them (`runs/agent-tools-11900.txt`, 2026-11-19 07:35 UTC, load 2.7 to 2.8, on the engine of `1a3e570`).
The container is the CI lint image, which the agent gets because the gate has hook checks.
The repo documents its commands in `AGENTS.md` (`pixi exec pre-commit run --all-files`, `pixi run -e test-py314-with-typing -- python -m mypy`) and `doc/contribute/contributing.md` (`pre-commit install`, `pre-commit run --all-files`); it names no `uv run`, `make`, `tox` or `nox` target.

| Form | In the agent's container | Same version as CI |
|---|---|---|
| `ruff`, `python -m ruff`, `/opt/venv/bin/python -m ruff`, `uv run ruff` | runs, ruff 0.17.3 | yes, the base's ruff-pre-commit rev |
| `ruff check --force-exclude --no-fix --show-fixes <files>`, `ruff format --force-exclude --check <files>` (the gate's hook commands) | run: `All checks passed!`, `2 files already formatted` | yes |
| `mypy`, `python -m mypy`, `/opt/venv/bin/python -m mypy`, `uv run mypy` | runs, mypy 2.4.1 | the base's pin, but in an environment CI does not have (section 4): it reports 15 errors at a base CI passed |
| `black`, `python -m black` | fails: not installed | - (pixi's `dev` feature has black; no CI check runs it outside blackdoc) |
| `pre-commit --version` | runs, 4.7.0 | - |
| `pre-commit run --all-files` | fails: `git failed. Is it installed, and are you in a Git repository directory?` | - |
| `pixi ...`, both forms `AGENTS.md` names | fails: `pixi: command not found` | - |

The first run of the same forms, on the engine before decision 180 (`runs/forms-11900.txt`), had `python -m ruff` fail with `No module named ruff`; it works now.

Engine faults left, reported and not worked around in the config, because each works in a contributor's checkout:
- `pre-commit run` fails: the container has no `git` and no network for the hook environments. Decision 180 does not provide a whole-hook-manager target.
- `pixi` is missing, and the repo's own `AGENTS.md`, which the agent loads, names pixi for both the tests and the type check.
- `mypy` runs, but in the image's environment it reports errors CI does not (section 4), so an agent told by `AGENTS.md` to type-check sees 15 errors that are not its own.

## 6. Statements that name a gated rule (addendum, check 2)

`gated_words.py` over the 91 Validated statements (`runs/gated-words.txt`): **15 of 91** have a line that names the gated rules or their run (`ruff`, `pre-commit`, lint or format).
None is a template line: xarray's pull request template has no lint item, and its checklist lines are cut (decision 181).
Every one is the author's own text about what they ran, for example 11900 "`ruff check` and `ruff format` are clean on the changed files", 11586 "`uv run pre-commit run --files ...`: passed", 11643 and 11724 an AI prompt that says "run relevant tests and lint".
So in those 15 the statement tells the agent of the rule the gate checks, which a ticket without such a line does not; a baseline on them shows the line's effect, not the repo's.
The stripping code was not changed.

## 7. What could make an agent's attempt unfair

- The repo's own `AGENTS.md`, which the agent loads, tells it to run tests and mypy through `pixi`, which the container does not have; an agent that follows it spends calls finding another way.
- `mypy` runs in the container but reports errors CI does not (15 at task 11900's base), and `AGENTS.md` asks for type hints and a mypy run; an agent can spend its attempt on errors that are not its own. The gate does not judge mypy, so this costs time and calls, not a gate pass.
- `pre-commit run` fails (no `git`, no network), so the repo's documented way to run all hooks does not work; `ruff` itself works by every name.
- 15 of 91 statements name the gated rule (section 6).
- The environment is PyPI's as of each base's date, not conda-forge's: iris is missing, and `numpy_groupies` differs at some bases (11763, 11784). A hidden test that depends on such a package can differ from CI.
- The split is 29 working and 62 held out, so a 3-round working-set baseline has 87 attempts.

## Run

On a Linux VM, from this branch's `engine/` folder, with `export PATH=$HOME/.local/bin:$PATH`; logs in `~/blamingo-runs/xarray226/`, copies in `runs/`.
Heavy commands run through the orchestrator's slot script (`heavy`), at most two on the machine at once.

```
uv run blamingo-engine mine --repo pydata/xarray --since 2026-06-01 --until 2026-11-18 --run-id v1
tmux new-session -d -s xarray226-validate "bash ../experiments/xarray-blind-2026-11/runs/validate226.sh"
uv run blamingo-engine split --run ~/blamingo-runs/pydata__xarray/v1 --seed 20261119 --held-out 0.5
uv run blamingo-engine gate --run ~/blamingo-runs/pydata__xarray/v1 --show
python3 -I ../experiments/xarray-blind-2026-11/bases.py ~/blamingo-runs/pydata__xarray/v1 Validated pyproject.toml .pre-commit-config.yaml
uv run python -I ../experiments/xarray-blind-2026-11/hook_defs.py ~/blamingo-runs/pydata__xarray/v1 Validated
python3 -I ../experiments/xarray-blind-2026-11/gated_words.py ~/blamingo-runs/pydata__xarray/v1 Validated
bash ../experiments/xarray-blind-2026-11/runs/suite.sh <prepared image> <workspace> 8g 1024 -n auto xarray/tests properties
bash ../experiments/xarray-blind-2026-11/runs/forms.sh <workspace>.tools/bash
```

## Contracts

| File | What |
|---|---|
| `bases.py` | per file, the distinct texts over a run's task bases |
| `hook_defs.py` | per distinct pre-commit config, the ruff rev and hooks as the engine reads them, and the mypy pins |
| `gated_words.py` | the statements that name the gated rules or their run |
| `runs/suite.sh`, `runs/incontainer.sh` | a whole suite, or one command line, in a workspace's image with the engine's container settings, timed with peak memory |
| `runs/forms.sh` | each form of the lint and type commands in an agent's shell |
| `runs/validate226.sh` | Validate in a heavy slot, with load and disk logged |
| `runs/cleanup-ws.sh` | removes the measurement workspaces |
| `runs/agent_tools.sh`, `runs/after_validate.sh` | in a slot: a real workspace's lint forms and the gate's hook commands; then `suite` at 10 seeded bases |
| `runs/progress.sh`, `sample_states.py`, `prompt_diff.py` | Validate's progress, the sample's states, and the prompts that differ between two mines |
| `runs/` | the logs and outputs named above |

## Known issues

- mypy, xarray's largest share of human first-push misses, is not a gate check: no image holds CI's environment for it (section 4).
- The two `EnvFailed` tasks judged at a load above 8 were not validated again (section 3), because their failures are deterministic and the engine could not then make a rejected task a Candidate again; `validate --again` can now, if the step resumes.
- 24 `NotRed`: not read per task for a new test that skips for a package the image lacks.
- The whole-suite measurement (`runs/suite-11900-*.txt`) ran at one base, at a load of 10 to 30 from other work, outside a slot; `suite` at 10 seeded bases (`runs/after_validate.sh`) was stopped by the pause before it started.
- The forms check of section 5 ran on the engine of decision 180; it was not run again after decision 188 (#251). xarray's gate has no command check and its config no `lint_install_command`, so #251 should not change its agent image, but that was not checked in a workspace.
- No known-answer check of the gate (planted ruff findings at a base) was run.
- After Validate, the install's `--exclude-newer={base_date}` was written as `--exclude-newer {base_date}`, the form the engine's unit test `test_every_config_that_resolves_by_date_uses_the_base_commits_date` asks for. uv gets the same arguments, so the same packages, but the image keys differ from the ones Validate built; every image was removed, so a resumed step builds them again.
- The engine's 503 unit tests pass after the last merge of `main` (`unittest discover -s tests`, 144 s, outside a slot, load 5.9 at the start and 6.5 at the end); the gate's name is still `625ee818fae8c32d`.
