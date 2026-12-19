# getsentry/sentry-python for #226: step 2 (config, mine, validate, split, the gate) and step 3 (sonnet baseline, gap)

**Step 3 (section 11): a 3-round `claude-sonnet-5-5` baseline on the 23 working tasks passed the hidden tests in 47/69 attempts and the gate in 52/69; `gap` wrote no patch (`BestCaseNotAccepted`, best case 56/69, p = 0.4262), so no pilot or proof ran. 12 of the 69 attempts pass the gate and fail the hidden tests. Foundry $3.7822, Anthropic API $0.**

**46 usable tasks in run `v3`, 23 working and 23 held out, of the 50 Candidates whose hidden tests run offline in one container: tox's `common` env, the core tests and 14 integration folders. 47 are Validated, and 6445 is left out of every stage because no CI lint image can be built at its base (section 4). 216 more Candidates of the window need an integration's library or a service and are left out.**
**The merge gate is four steps of CI's Lint Sources job (`ruff check`, `ruff format --check`, `find_raise_from_none.py`, `mypy sentry_sdk`), with the tools of each base's `uv.lock`; every human change and every base of the 46 passes all four.**
**One whole-suite run takes 357 to 467 s at 2 CPUs and peaks at 0.33 GiB; it is clean at 10 of 10 seeded bases.**

- Window: pull requests merged into `master` from 2026-06-01 to 2026-11-18, 997 in all.
- The sample rule (decision 184) draws 120 Candidates with seed 20261119; with 50, all were drawn and none was left out.
- In the agent's shell every name of ruff and mypy runs CI's version since decision 188 (section 7); the repo's own `uv run tox -e py3.14-common` needs the network and does not run, a recorded limit.
- Found on the way and fixed in the engine: an issue number in a template's HTML comment was taken as the issue a pull request closes (PR #237).
- Step 2 of #226 is free: no agent attempt and no model call, $0; no agent outcome was read before step 3.
- Why this repo: fifth of the 49 screened by #226's step 1, `CI / Lint Sources` failing first and passing later on 63 of 279 task-like human pull requests (`experiments/repo-screen-2026-11/README.md`, decision 175).

## 1. The config

`engine/repos/getsentry__sentry-python.toml`, read from the repo's own CI (`.github/workflows/ci.yml`, `test-integrations-common.yml`, `test.yml`), `tox.ini`, `pyproject.toml`, `CONTRIBUTING.md` and `AGENTS.md` at the base commits of the window.

| Part | Here | From |
|---|---|---|
| Python | 3.14 (`python:3.14-slim` by digest) | `ci.yml` Lint Sources and `.python-version` use 3.14; tox's `common` runs 3.6 to 3.15t |
| Test environment `/opt/venv` | tox's `common` env: the `test` group and the `common:` deps of `tox.ini`'s `[testenv]` as they are from 2026-06-30 to the window's end, resolved as of the base commit's own date (`--exclude-newer {base_date}`, decision 186) | `tox.ini`; `requirements-testing.txt` held the same list before #6693 (2026-06-30) with a few more (asttokens, responses, setuptools, docker), left out |
| The SDK | imported from the checkout (`PYTHONPATH`), with the metadata of a distribution `sentry-sdk` 2.99.0 and no code | tox installs it (`-e .`), and `test_modules.py::test_basic` asserts a distribution `sentry-sdk` |
| CI environment `/opt/lint` (`lint_install_command`) | `uv sync --frozen` of the base's `uv.lock`, groups `dev` and `typing`, in the CI lint image, where the gate's checks and the agent's shell run; every name of ruff and mypy is handed to it, and `uv run` runs there with no sync (decision 188) | Lint Sources runs `uv run ruff ...`, `uv run --group typing mypy sentry_sdk`; every tool is pinned by `uv.lock` (ruff 0.15.14 to 0.17.5, mypy 2.1.0 to 2.4.1 over the window) |
| Test command | `python -m pytest -q -p no:cacheprovider -W error::pytest.PytestUnraisableExceptionWarning <files>`, with `pyproject.toml`'s addopts (`--cov`, `-s`, `-vvv`) | tox's `commands` |
| `PYTEST_ADDOPTS` | `--ignore=tests/test_shadowed_module.py`, as tox's `common`, and a `--deselect` of 8 tests that need a default release (section 3) | `tox.ini` `setenv` |
| Tasks kept | hidden tests only in the core tests and the 14 integration folders the `common` env runs; every other integration folder, `tests/test_gevent.py`, `tests/test_ai_integration_deactivation.py` and `tests/test_shadowed_module.py` are `unsupported_globs` | the whole suite at the newest base (section 3) |
| Base branch | `master` | |
| Limits | 2 CPUs, `container_memory` 4g, `container_pids` 2048, `test_timeout_seconds` 720, `attempt_timeout_seconds` 2,340 | section 3 |

CI also runs many other tox envs, one per integration and library version, some with Postgres, MySQL, Redis or ClickHouse service containers (`test-integrations-dbs.yml`, `-tasks.yml`, `-web-1.yml`, `-cloud.yml`).
One image cannot hold them all: the SDK enables an integration by itself when its library is installed (`auto_enabling_integrations`), so installing the integrations' libraries beside the core tests would change what the core tests see in CI's `common` env.
So the config keeps only the tasks whose hidden tests run in `common`.

How many tasks that leaves, from a first mine of the same window without the folder rule, into a scratch folder (`runs/probe-folders.txt`): 266 Candidates, of which 50 have every hidden test in the core tests or in a folder `common` runs.
The other 216 have a hidden test in an integration folder whose library `common` lacks; the most are django 20, boto3 20, aiohttp 18, asgi 15, openai 14, openai_agents 13, flask 13 and tornado 13 (a task can count in several).

## 2. Mine

`mine --since 2026-06-01 --until 2026-11-18`, four times, each with the same counts:
- `v1` first, then removed with nothing validated, because its statements were made before the engine fix of section 10 (`runs/mine.log`);
- `v1` again on engine `f99656d`, 358 s, at a 1-minute load of 5.3, validated once in images of one fixed dependency date (section 4), and not used;
- `v2` on engine `bddb50d`, after decision 186, 450 s, at a load of 2.0 (`runs/mine-v2.log`), validated, and not used since decision 188;
- `v3` on engine `8fc8704`, after decision 188, 511 s, at a load of 8.7 (`runs/mine-v3.log`): the run of every number below.

| State | Pull requests |
|---|---|
| Merged in the window | 997 |
| Candidate | 50 |
| Rejected(OtherBaseBranch) | 397 (merged into `major/3.0`, release branches and others) |
| Rejected(UnsupportedSubproject) | 284 |
| Rejected(NoTestChange) | 236 |
| Rejected(NoSourceChange) | 27 |
| Rejected(DescriptionLeaksFix) | 3 |

## 3. The whole suite, time and memory

**One whole-suite run takes 357 to 467 s at 2 CPUs and peaks at 0.33 GiB and 1,032 processes and threads.**

| Measure | Where | Load (1-minute) | Result |
|---|---|---|---|
| `suite --run v2` (decision 181): the whole suite with no change at 10 Validated bases drawn with seed 20261119, in a slot | 6478, 6654, 6863, 6895, 7163, 7274, 7422, 7692, 7751, 7793 | 4.0 at the start, 7.6 at the end | 0 failed at all 10; 2,141 to 2,530 passed, 155 to 177 skipped, 9 deselected; 357 to 467 s (`runs/suite-10-bases.txt`) |
| `runs/suite.sh` in task 8215's image, 4 GB and 2,048 processes, in a slot | 8215's base | 6.5 to 6.7 | 2,302 passed, 179 skipped, 9 deselected, 0 failed; 411 s; peak 0.33 GiB (`memory.peak`) and 1,032 processes and threads (`pids.peak`) (`runs/suite.txt`) |
| `mypy sentry_sdk` alone, in the shell | 8324's base | 13 | 55 s, 1.66 GB |

The skipped tests are the integration folders whose library `common` lacks, skipped whole as in CI's `common` env (`runs/suite-folders.txt`), and tests marked for other Python versions.

What the suite needed, each found by a failure at task 8324's base and fixed at its cause:

| Failure | Cause | Fix |
|---|---|---|
| `INTERNALERROR`, `os.fork` `BlockingIOError` after 1,711 passed | threads the tests leave running count against the pids limit: the suite peaks at 1,041 | `container_pids` 2048 |
| `tests/integrations/modules/test_modules.py::test_basic` | it asserts a distribution `sentry-sdk` is installed; tox installs the SDK, the engine imports it from the checkout | the metadata of a distribution `sentry-sdk` 2.99.0, a stand-in version, and no code |
| 8 tests (`test_default_release`, 4 `wsgi` session tests, `test_logger_with_all_attributes`, 2 `test_decorator` span templates) | the SDK's default release is `git rev-parse HEAD`, and no checkout of the engine is a git repository in its container | a `--deselect` of the 8; pytest matches it as a prefix, so `test_default_release_empty_string` is left out too (9 deselected) |

Limits from these (`engine/README.md`, Time limits): `test_timeout_seconds` 720 (1.5 x 467 s), `attempt_timeout_seconds` 2,340 (900 s plus three runs), `container_memory` 4g (mypy's 1.6 GiB is the largest), `container_pids` 2048.

## 4. Validate

`validate --sample 120 --seed 20261119 --jobs 2` on `v3`, under the orchestrator's slot-3 lock, 15:33:42 to 17:17:27 UTC, 6,225 s (`runs/validate-v3.log`).
The sample rule of 2026-11-19 (decision 184) draws 120; with 50 Candidates the sample is all 50, so no Candidate was left undrawn.
The 1-minute load, sampled every 5 minutes, was 5.6 to 18.7 (`runs/validate-v3-load.txt`); free space on `/` stayed above 90 GB.
It built 94 images, a prepared image per base commit date (decision 186) and a CI lint image on each, at most 4 at once, each removed when its tasks were done.

| State | Tasks |
|---|---|
| Validated | 47 |
| Rejected(NotRed) | 3 |

- 3 of the 47 Validated pull requests say an agent wrote them (`AgentWritten`), 44 do not say.
- `NotRed`: 7168 (`tests/tracing/test_span_batcher.py`), 7495 (`tests/utils/test_general.py`) and 7701 (`tests/test_basics.py`): the new tests pass on the old code, in 13 to 71 s, with no time limit reached, as on `v1` and `v2`, so none is a rejection a load can cause and none was validated again (the machine rule of 03:17 UTC).
- No task failed for the network: no `EnvFailed`, and no `NeedsNetwork` line in any check.
- **6445 is Validated and left out of every stage** (the orchestrator, on #226, 2026-11-19). Its base (2026-05-29) is from before the repo moved to uv and has no `uv.lock`; its CI linted with `requirements-linting.txt`, which pins nothing. So its CI lint image cannot build: every gate check is dropped as `NotRun`, and an agent, whose shell is that image, has none. Before decision 188 its prepared image held the lint environment and failed to build (`ImageBuildFailed`); now the prepared image builds and only the lint image fails. The config's `exclude` names it for every later mine; `recheck` does not apply an exclude, so in `v3` it stays Validated, and the baseline runs on the other 23 working tasks.

Earlier validations of the same 50, not used: `v1` (`--jobs 1`, images of one fixed date, `runs/validate-first.log`) and `v2` (decision 186's images, before decision 188, `runs/validate-v2.log`). Both gave the same 46 Validated with a gate and the same 3 `NotRed`, with 6445 `ImageBuildFailed`.

## 5. Split

`split --seed 20261118 --held-out 0.5`, the seed of #216 and of #226's screen, and tox's share: 24 working, 23 held out (`runs/split.txt`); less 6445, 23 working.
The 46 others fall in the same sets as in `v1` and `v2`, since a set is a hash of the seed and the task's id.

## 6. The merge gate

What CI runs on a pull request, read at the bases (`ci.yml` changed in the window only by action pins and, on 2026-11-16, the `Typos` step):

| CI on a pull request | Diff-checkable | Here |
|---|---|---|
| `ci.yml`, job Lint Sources: `uv run ruff check tests sentry_sdk` | yes | check `ruff-check`, `/opt/lint/bin/ruff check tests sentry_sdk` in the CI lint image (decision 188), over the whole tree as CI runs it, `base_must_pass` |
| the same job: `uv run ruff format --check tests sentry_sdk` | yes | check `ruff-format`, the same way |
| the same job: `uv run python scripts/find_raise_from_none.py` | yes | check `raise-from-none`, `python scripts/find_raise_from_none.py` (a standard-library script; `config_paths` holds it) |
| the same job: `uv run --group typing mypy sentry_sdk` | yes, pinned by `uv.lock` | check `mypy`, `/opt/lint/bin/mypy sentry_sdk` in CI's `typing` environment of the base's lock |
| the same job: `uv run typos --hidden` | yes, pinned | not a check: the step exists only from 2026-11-16 (#8279), at 1 of the 50 Candidate bases (`runs/typos_bases.sh`) |
| `ci.yml`, jobs Build Package and Build SDK API Doc | in principle | not checks: a package and Lambda layer build, and a Sphinx build |
| `validate-pr.yml` | no | it reads the pull request's text, its issue and the author's role |
| `changelog-preview.yml` (craft) | no | the changelog is written from pull request titles at release; no file per pull request |
| `test.yml` and the `test-integrations-*.yml` groups | the suite yes | the hidden tests are the first outcome |

- Every tool is the version the base's `uv.lock` pins; none is resolved at run time, so no check is left out for being unpinned.
- `config_paths`: `pyproject.toml` (ruff's and mypy's config) for the ruff and mypy checks, the script for `raise-from-none`; a change's edits to them are left out.
- Rule text for `gap`: `CONTRIBUTING.md`, sections "Linting / Formatting" (both ruff checks) and "Typing" (`mypy`); `raise-from-none` has no rule text, so its sentence is its one-line command.
- The repo's CI pushes no fixes of its own: `.pre-commit-config.yaml` has only local hooks and no `ci:` section, no workflow commits fixes, and the screen found no bot autofix commit on 279 pull requests (`experiments/repo-screen-2026-11/`).
  So the gate judges the tree as the author pushed it, as CI does.

The gate `9d6f89c835e4319c` on the Validated tasks of `v3` (`gate --show`, `runs/gate-show.txt`), made by Validate: 46 of 47 have a current record; 6445's checks are all `NotRun` (section 4).

| Check | Human change passes | Base commit passes | Dropped |
|---|---|---|---|
| `ruff-check` | 46 of 46 | 46 of 46 | none |
| `ruff-format` | 46 of 46 | 46 of 46 | none |
| `raise-from-none` | 46 of 46 | 46 of 46 | none |
| `mypy` | 46 of 46 | 46 of 46 | none |

So every check is kept on every task, and no repo rule such as a label waiver is needed.

### Known answer

`known_answer.py` on task 8215's base in `v3`, with the engine's own `gate._run_check`, each outcome fixed in the script and committed (`b87182a`) before its first run (`runs/known-answer.txt`: `KNOWN ANSWER HOLDS`, 13 of 13), 17:17 to 17:23 UTC under the slot-3 lock, load 9.3 to 12.2.
It held the same on `v1` at 06:49 UTC.

| Planted change | ruff-check | ruff-format | raise-from-none | mypy |
|---|---|---|---|---|
| none | Passed | Passed | Passed | Passed |
| `sentry_sdk/planted_known.py` with `import os` | Failed | Passed | - | Passed |
| `tests/test_planted_known.py` with `import os` | Failed | - | - | - |
| a badly formatted source file | - | Failed | - | - |
| a source file that raises `ValueError() from None` | - | - | Failed | - |
| a function annotated `-> int` that returns a str | Passed | - | - | Failed |
| the unused import, and `pyproject.toml` told to ignore F401 there | Failed: the change's edit to `pyproject.toml` is left out | - | - | - |

## 7. The agent's image: the lint, format and type commands in every form

**Since decision 188 (PR #251) every form of ruff and mypy runs CI's version.**
In a real `workspace --shell ContainerShell` at task 8302's base (`runs/every-form-workspace.txt`, 14:07 to 14:10 UTC, load 8.6 to 10.7), where the base's `uv.lock` pins ruff 0.17.5 and mypy 2.4.1:

| Form | Gives |
|---|---|
| `ruff`, `python -m ruff`, `/opt/venv/bin/python -m ruff`, `uv run ruff`, `/opt/lint/bin/ruff` | ruff 0.17.5 |
| `mypy`, `python -m mypy`, `/opt/venv/bin/python -m mypy`, `uv run mypy`, `uv run --group typing mypy` | mypy 2.4.1 |
| `python -m ruff check tests sentry_sdk`, `uv run ruff format --check tests sentry_sdk` | "All checks passed!", "512 files already formatted", exit 0 |
| `python -m mypy sentry_sdk`, `uv run --group typing mypy sentry_sdk` | "Success: no issues found in 203 source files" |
| `python scripts/find_raise_from_none.py` | exit 0 |
| `python -m pytest tests/test_basics.py`, `uv run pytest tests/test_basics.py` | 125 passed |

The forms that still fail, as in a contributor's checkout or because the container has no network or git, are in the table below, which is the check as first run (before decision 188).

As first run, in a real `workspace --shell ContainerShell` at task 8324's base (`master` of 2026-11-18), as an agent got it (`runs/forms.sh`, `runs/forms.txt`), and again at task 8215's base in `v2`'s image (`runs/workspace-shell.txt`), with the same outcome per form.
CI's versions at 8324's base, from its `uv.lock`: ruff 0.17.5, mypy 2.4.1, typos 1.52.2; at 8215's: ruff 0.17.3, mypy 2.4.1, and no typos (the step came later).

| Form | Runs (before decision 188) | Same version as CI |
|---|---|---|
| `ruff`, `mypy`, `typos` (bare) | yes | yes: ruff 0.17.5, mypy 2.4.1, typos 1.52.2 |
| `uv run ruff ...`, `uv run mypy`, `uv run --group typing mypy ...`, `uv run typos` (CONTRIBUTING.md, AGENTS.md) | yes, with a warning that `VIRTUAL_ENV=/opt/venv` is ignored | yes |
| `uv run ruff check tests sentry_sdk`, `uv run ruff format --check tests sentry_sdk`, `uv run python scripts/find_raise_from_none.py` (CI's own lines) | yes, exit 0 at the base | yes |
| `python -m ruff`, `/opt/venv/bin/python -m ruff` | no: `No module named ruff` | - |
| `python -m mypy`, `/opt/venv/bin/python -m mypy` | no: `No module named mypy` | - |
| `black`, `python -m black` | no; the repo does not use black | - |
| `pre-commit` (bare) | no: not on `PATH` | - |
| `uv run pre-commit run --all-files ruff-check` (CONTRIBUTING.md registers the hooks) | no: `git failed ... are you in a Git repository directory?` | - |
| `tox` (bare) | no: not on `PATH` | - |
| `uv run tox --version` | yes, tox 4.67.13 with tox-uv | yes, the lock's |
| `uv run tox -e py3.14-common ...`, `TESTPATH=... uv run tox -e py3.14-common` (AGENTS.md: "Use tox for testing (not pytest directly)") | no: tox-uv resolves the env from the network, `failed to lookup address information` | - |
| `make` | not in the image; the repo has no Makefile target for lint | - |
| `python -m pytest`, `uv run pytest` | yes, pytest 9.1.1 of `/opt/venv` | tox's `common` pins `pytest<9.2.0` |
| `uv run python -m pytest` | no: `/opt/ci/bin/python: No module named pytest` | - |

The forms that failed and work in a contributor's checkout:
- `python -m ruff` and `python -m mypy`: fixed by decision 188, above.
- `uv run tox -e py3.14-common`: tox-uv downloads the env's packages, and the container has no network.
- `uv run pre-commit run`: the workspace has no git repository in the container.
- `uv run python -m pytest`: in a contributor's checkout this runs `.venv`'s Python, which has no pytest either (the `test` group is not a default group), so it fails there too; not an engine fault.

What the gate runs is CI's command with `/opt/lint`'s tool in the same image (section 6), so a form that runs gives the gate's answer.

## 8. Statements that name a gated rule

The addendum's check 2, by `statement_rules.py` (`runs/statement-rules.txt`), which prints every statement line with `ruff`, `mypy`, `lint`, `format`, `from None`, `pre-commit` or `type check`, read by hand after.

**3 of the 46 usable Validated statements of `v3` name a gated rule**, each in the author's own words, not a template line (the search printed 7 of 47: these 3, 3 that are no rule, and 6445):

| Task | Set | The line |
|---|---|---|
| 7186 | working | "`ruff check` and `ruff format --check`: clean on the changed files." and "`mypy sentry_sdk`: no new errors" |
| 7561 | held out | "`ruff check` and `ruff format --check` clean on `sentry_sdk/scrubber.py` and `tests/test_scrubber.py`" |
| 8215 | working | "`uv run ruff check` / `ruff format --check` on the changed files", "clean", "`uv run --group typing mypy sentry_sdk`", "no issues in 203 files" and "Tests added and linted with `uv run ruff` as requested." |

The other 3 the search printed are not rules: 7422 ("Skip formatting log records", Python's `format()`), 7868 (the return type `Optional[str]`), 8302 (a `.format(...)` call in the issue's code).
The template's reminder "Please add tests to validate your changes, and lint your code using `uv run ruff`." stands in no usable statement; it stands in 6445's, which is left out (section 4).
No Validated statement has the template's example issue #1234 (section 10).

## 9. What would make an agent's attempt unfair, or cannot be seen

What could make an agent's attempt unfair, for the orchestrator to weigh before a baseline:

1. **The repo's own `AGENTS.md` (and `CLAUDE.md`, the same text) says "Use **tox** for testing (not pytest directly)" with `uv run tox -e py3.14-common`, which fails offline in the container.** An agent that follows the repo's instruction file loses calls until it falls back to `python -m pytest`. Every arm meets this alike, but it is a cost a contributor does not have.
2. **Fixed (decision 188, PR #251)**: `python -m ruff` and `python -m mypy` said `No module named ...` while the config kept CI's tools in an environment the engine did not know of, the trap of the audit's item 1. Now every form runs CI's tools (section 7), and the tasks were validated again under it as `v3`.
3. **The gate judges the whole tree** (`ruff check tests sentry_sdk`, `mypy sentry_sdk`), as CI does; every base passes all four, so a failure is the change's.
4. **A default release needs git.** An agent's own new test that asserts a default `sentry.release` fails in the container and would pass in CI. Hidden tests that need one fail GOLD, so no Validated task depends on it.
5. **Statements**: 3 of 46 name a gated rule in the author's words (section 8), 1 of them held out.
6. **6445** has no image an agent could run in; it is left out of every stage, so the baseline's working set is the other 23.

What this setup cannot observe:
- every integration test folder outside `common` (216 of 266 Candidates are not tasks for that reason), and so the AI, web framework and database integrations most of the repo's work is on;
- the `Typos` step (from 2026-11-16), the docs build, the package build, the 3.6 to 3.15t matrix (the image is 3.14 only), and coverage;
- `Validate PR`'s rules (an issue reference, a maintainer conversation), which the gate cannot read from a diff;
- whether a maintainer would merge the change.

## 10. Engine change found here

Mine took an issue reference inside an HTML comment as the issue a pull request closes.
sentry-python's template holds `<!-- * resolves: #1234 -->`, so 63 of the 266 Candidates of the first mine got the unrelated issue #1234 in their statement.
Fixed in PR #237 (merge commit `f99656d`), with a test that failed first; on the stored runs it changes no Validated task, and the Candidates of sympy `v1` (101), aiohttp `v1` (3) and mne-python `v1` (1), which the orchestrator told to mine again.
`v1` was mined again after the fix (`runs/mine.log`, second block), and `v2` and `v3` after it too.
Decision 188 (PR #251) is the second engine change from this repo (section 7).

## 11. Step 3: the sonnet baseline and `gap`

**`gap` wrote no patch: `BestCaseNotAccepted`. Only `ruff-check` counts (on 6702 and 7933), and even if every counted miss were fixed the gate would go from 52/69 to 56/69, permutation p = 0.4262. By the brief nothing more runs: no pilot and no proof.**
**12 of the 69 baseline attempts pass the merge gate and fail the hidden tests, on 6 of the 23 tasks (section 11.4).**

- Run `v3`, gate `9d6f89c835e4319c`, the 23 working tasks less none: 6445 is left out of every stage (`step3/left-out.txt`; #226, comment 7016652588, a reason fixed before any attempt).
- Every attempt: `claude-sonnet-5-5`, effort medium, Foundry, `ContainerShell` with the test command not named, `Prepared`, $1.00, 30 turns and 2,340 s, `--jobs 2`, all in machine slot 3, which `step3/runner.sh` held from 17:28:13 to 18:53:46 UTC.
- Each stage was posted on #226 before it started: stage 1 at 17:27:36 UTC (comment 7016748061), stage 2 at 17:38:21 UTC (comment 7017012440), 7 s before its first attempt.
- After the baseline, Arunjay's direction of 2026-11-19 ends this step at `gap` whatever it wrote: a gain on the gate alone is no longer the proof; the product is the change that passes CI and is still wrong. `gap`'s own result also ends it.
- Spend: Foundry $3.7822 for 69 attempts, every cost measured; Anthropic API $0 (`step3/runs/spend-baseline.txt`).

### 11.1 Stages and engine commits

| Stage | When (UTC) | Engine | Load (1-minute) | Result |
|---|---|---|---|---|
| 1, cost: `sonnet-working` round 1 on 5 tasks drawn with seed 20261119 (`step3/cost-tasks.txt`: 7692 7144 7430 7150 6821) | 17:28 to 17:37 | `f95ce46` (engine as `bb7f02d`) | 7.8 to 13.2 | `Completed`, 5 of 5 Graded, $0.2886, $0.0577 per attempt |
| 2, baseline: rounds 1 to 3 on the 23 (`step3/working-tasks.txt`), the 5 cells of stage 1 reused | 17:38 to 18:52 | `0e74512` (engine as `bb7f02d`) | 4.7 to 11.5 | `Completed`, 69 of 69 Graded, none `Errored`, none at a turn, dollar or time limit |
| `gate --label sonnet-working`, `gate --show`, `signals`, `report` | 18:52 to 18:53 | `558e103` (`origin/main` `9ea4e76` merged in, PRs #259 and #262) | 3.1 to 5.3 | gate name unchanged; the 69 already had current gate results from Grade; 6445's record made, every check `NotRun` |
| `gap --label sonnet-working --variant sentry-gap-rule`, once, not edited | 18:53 | `558e103` | 3.1 | `BestCaseNotAccepted`, exit 3, no patch (`step3/runs/gap.txt`, `step3/gap.json`) |

### 11.2 What stage 1 measured, for the rest of Foundry

Posted on #226 (comment 7017012440): at $0.0577 per attempt the about $165 left on Foundry pays for about 2,850 attempts.
A repo with W working and H held-out tasks needs 3W + 24 + 6H attempts for baseline, pilot and proof: 231 for sentry-python (about $13.3), so about 11 repos of its shape, or about 5 of 60 and 60.
Over all 69 the mean was $0.0548.
Another repo's agents do other work per task, so its own stage 1 measures its own cost.

### 11.3 The baseline

| | `sonnet-working` |
|---|---|
| Hidden tests passed | 47/69 (68%); 16/23 tasks passed at least once |
| Gate passed | 52/69 (75%) |
| `ruff-check` | 60/69 |
| `ruff-format` | 65/69 |
| `raise-from-none` | 69/69 |
| `mypy` | 63/69 |
| Mean cost per attempt | $0.0548 |
| Mean turns | 7.4 |
| Agent wall time, mean and median | 56 s, 16 s |

Files: `step3/runs/baseline.log`, `baseline-gate-show.txt`, `baseline-signals.txt` and `.json`, `baseline-report.txt`, `spend-baseline.txt`.

`gap` (decision 176's thresholds, frozen at #232's merge):

| Row | Human (tasks) | Agent (attempts) | Tasks where a miss repeats | Missed, not repeated | Verdict |
|---|---|---|---|---|---|
| gate `ruff-check` | 23/23 | 60/69 | 2: 6702, 7933 | 4 | Counts |
| gate `ruff-format` | 23/23 | 65/69 | 1: 6791 | 2 | TooFewTasks |
| gate `raise-from-none` | 23/23 | 69/69 | 0 | 0 | TooFewTasks |
| gate `mypy` | 23/23 | 63/69 | 1: 7274 | 3 | TooFewTasks |
| signal `test-file` | 23/23 | 16/69 | 18 | 0 | Counts, but a signal counts only beside a gate gap a patch is written for |
| signal `test-function` | 20/23 | 7/69 | 18 | 0 | HumanShareLow |

- Best case: 52/69 to 56/69 on 23 tasks, permutation p = 0.4262, above 0.05: `BestCaseNotAccepted`.
- The gate misses are spread: 17 failed attempts on 10 tasks, and a miss repeats on 4 tasks, each for one check.
- Sonnet adds or changes a test file in 16 of 69 attempts, where every human change does; no gate check sees that, so `gap` writes no line for it.

### 11.4 Gate and hidden tests, attempt by attempt

Each cell is one attempt: the gate's result (with the checks it failed) / the hidden tests' result (`step3/side_by_side.py`, `step3/runs/side-by-side.txt`).

| Task | Attempt 1 | Attempt 2 | Attempt 3 |
|---|---|---|---|
| 6555 | Passed / Pass | Passed / Pass | Passed / Pass |
| 6692 | Passed / Pass | Passed / Pass | Passed / Pass |
| 6702 | Failed (ruff-check) / Fail | Failed (ruff-check) / Fail | Failed (ruff-check, ruff-format, mypy) / Fail |
| 6757 | Failed (ruff-check) / Fail | **Passed / Fail** | **Passed / Fail** |
| 6791 | Passed / Pass | Failed (ruff-format) / Pass | Failed (ruff-format) / Pass |
| 6821 | **Passed / Fail** | Passed / Pass | Failed (ruff-format) / Pass |
| 6897 | Passed / Pass | Passed / Pass | Passed / Pass |
| 6976 | Failed (ruff-check) / Pass | Passed / Pass | Passed / Pass |
| 7143 | **Passed / Fail** | **Passed / Fail** | **Passed / Fail** |
| 7144 | **Passed / Fail** | **Passed / Fail** | **Passed / Fail** |
| 7150 | Passed / Pass | Passed / Pass | Passed / Pass |
| 7184 | Passed / Pass | Passed / Pass | Passed / Pass |
| 7186 | Passed / Pass | Passed / Pass | Passed / Pass |
| 7274 | Failed (mypy) / Fail | Failed (mypy) / Fail | Failed (mypy) / Fail |
| 7295 | Passed / Pass | Passed / Pass | Passed / Pass |
| 7422 | Passed / Pass | Passed / Pass | Passed / Pass |
| 7430 | Passed / Pass | Failed (ruff-check) / Pass | Failed (mypy) / Pass |
| 7692 | **Passed / Fail** | Failed (mypy) / Fail | **Passed / Fail** |
| 7694 | Passed / Pass | Passed / Pass | Passed / Pass |
| 7786 | Passed / Pass | Failed (ruff-check) / Pass | Passed / Pass |
| 7868 | Passed / Pass | Passed / Pass | Passed / Pass |
| 7933 | Failed (ruff-check) / Fail | Failed (ruff-check) / Fail | **Passed / Fail** |
| 8215 | Passed / Pass | Passed / Pass | Passed / Pass |

| Gate | Hidden tests | Attempts |
|---|---|---|
| Passed | Pass | 40 |
| **Passed** | **Fail** | **12** |
| Failed | Pass | 7 |
| Failed | Fail | 10 |

**12 of 69 attempts pass the gate and fail the hidden tests**, on 6 tasks: 7143 (3), 7144 (3), 6757 (2), 7692 (2), 6821 (1), 7933 (1).
Read only far enough to say whose Fail it may be, not judged:
- On 7143 and 7144 every attempt fails one fixed test, `test_span_batcher_lock_reset_in_child_after_fork`, the same 1 test in each. The test patch makes it assert that a private counter the human change adds is reset in a child after a fork: `batcher._span_number` on 7143, `batcher._total_running_size` on 7144. Neither prompt names that attribute, and no 7143 diff has `_span_number`. So these 6 are at least partly the task's: a hidden test that reads a private name the statement does not give.
- 6757 fails 11 of 137 hidden tests in each of its 3 attempts, and 7692 3 of 379; not read further.

## Run

On a Linux VM, from this branch's `engine/` folder, with `export PATH=$HOME/.local/bin:$PATH`; logs in `~/blamingo-runs/sentry226/`, copies in `runs/`.

```
uv run blamingo-engine mine --repo getsentry/sentry-python --since 2026-06-01 --until 2026-11-18 --run-id v3
<slot> bash ../experiments/sentry-python-blind-2026-11/runs/revalidate-v3-inner.sh
# validate --sample 120 --seed 20261119 --jobs 2, split --seed 20261118 --held-out 0.5, gate --show, known_answer.py <run> 8215
<slot> bash ../experiments/sentry-python-blind-2026-11/runs/validate-v2.sh   # on v2: suite --run, the 8215 workspace, suite.sh
python3 -I ../experiments/sentry-python-blind-2026-11/statement_rules.py ~/blamingo-runs/getsentry__sentry-python/v3
# step 3: one runner holds slot 3 and runs each queued stage (`cost 5.00`, `baseline 8.00`, `grade`, `gap`)
flock /tmp/claude-1000/blamingo-heavy-slots/slot-3.lock bash ../experiments/sentry-python-blind-2026-11/step3/runner.sh <queue dir>
python3 -I ../experiments/sentry-python-blind-2026-11/step3/spend.py ~/blamingo-runs/getsentry__sentry-python/v3 sonnet-working
python3 -I ../experiments/sentry-python-blind-2026-11/step3/side_by_side.py ~/blamingo-runs/getsentry__sentry-python/v3 sonnet-working
```

## Verify

- `report --run ~/blamingo-runs/getsentry__sentry-python/v3` prints `'Validated': 47` and `'Rejected(NotRed)': 3` beside Mine's rejections.
- `jq .split ~/blamingo-runs/getsentry__sentry-python/v3/run.json` gives seed 20261118, 24 working (6445 among them) and 23 held out, and `validate_sample` size 120, seed 20261119, drawn from 50.
- `gate --show` prints gate `9d6f89c835e4319c`, `46 of 47 Validated tasks have a current gate record`, each check 46/46 for the human change and the base.
- `known_answer.py <run> 8215` prints `KNOWN ANSWER HOLDS`.
- `statement_rules.py <run>` prints `7 of 47 Validated statements have a line naming a gated rule or the lint step` (3 are rules, section 8) and `0 of 47 have the template's example issue #1234`.
- `step3/draw.py <run> 20261119 5 step3/left-out.txt` prints `step3/cost-tasks.txt` again.
- `step3/spend.py <run> sonnet-working` prints `69 attempts, measured $3.7822 on 69`; `step3/side_by_side.py <run> sonnet-working` ends `69 attempts; gate Passed and hidden tests Fail: 12`.
- `gate --show` prints `label sonnet-working: 69 Graded attempts, 69 with a gate record`, gate `52/69`; `gap --label sonnet-working --variant <new name>` prints `BestCaseNotAccepted` and `52/69 -> 56/69`, `p 0.4262`.

## Contracts

| File | What |
|---|---|
| `folders.py` | per Candidate of a run, the test folders of its hidden tests (`runs/probe-folders.txt`) |
| `suite_folders.py` | per test folder of a whole-suite output, the outcomes and module skips (`runs/suite-folders.txt`) |
| `statement_rules.py` | the statements of a state that name a gated rule or the lint step, and the tasks given the template's issue #1234 |
| `comment_refs.py` | per stored run, the tasks whose stored issue the HTML-comment rule changes |
| `known_answer.py` | the gate's known answer, 7 planted cases with their outcomes fixed before the run |
| `runs/mine-v2.sh`, `runs/validate-v2.sh` | the mine of `v2`, and in one slot its validate, split, gate record, suite and workspace checks |
| `runs/revalidate-v3-inner.sh` | `v3`'s validate, split, gate record and known answer |
| `runs/suite.sh` | the whole suite at 2 CPUs with its time, peak memory and peak processes |
| `runs/forms.sh` | the lint, format and type commands in every form, in a workspace shell |
| `runs/typos_bases.sh` | the tasks whose base has CI's typos step |
| `runs/` | the logs and outputs named above |
| `step3/draw.py` | N working tasks by the lowest sha256 of `<seed>:<task id>`, less a leave-out file |
| `step3/left-out.txt`, `cost-tasks.txt`, `working-tasks.txt` | 6445 and its reason; stage 1's 5 tasks; the 23 |
| `step3/stage.sh`, `step3/runner.sh` | one stage of step 3, and the runner that holds slot 3 and runs the queued stages |
| `step3/spend.py` | per label and provider: measured cost, unknown-cost bounds, turns, time and ends |
| `step3/side_by_side.py` | per attempt of a label, the gate's result beside the hidden tests', and the counts of each pair |
| `step3/gap.json`, `step3/runs/` | `gap`'s whole result; the stage logs and outputs of section 11 |

## Known issues

- Only the tests of tox's `common` env are tasks; 216 of 266 Candidates of the window need an integration's library or a service (section 1).
- `uv run tox -e py3.14-common`, which the repo's `AGENTS.md` names, needs the network and does not run in the agent's shell (section 7), a recorded limit.
- 8 tests that need a default release are deselected, and `--deselect` as a prefix also leaves out `test_default_release_empty_string`.
- 6445's base has no `uv.lock`, so its CI lint image does not build; it is Validated in `v3` and left out of every stage, and the config's `exclude` rejects it at the next mine.
- The whole-suite measures (section 3) were made on `v2`'s prepared images; decision 188 took `/opt/ci` out of them and changed nothing the tests use, so they were not measured again.
- 7143's and 7144's after-fork hidden test reads a private attribute the human change adds and the statement does not name (section 11.4), so every attempt there fails it.
- The 69-attempt baseline ran without the pilot of AGENTS.md, section 3: the orchestrator's brief orders a 5-attempt cost stage first and a pilot only before a two-arm run; a one-arm baseline has no effect for a known-effect check to find.
- `ruff` and `mypy` write `.ruff_cache` and `.mypy_cache` into the workspace when an agent runs them; the engine leaves both folders out of the diff (`ENVIRONMENT_FOLDERS` in `git.py`).
