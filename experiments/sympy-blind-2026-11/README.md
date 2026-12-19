# sympy/sympy for #226, step 2: mine, validate, split and the gate

**Paused on 2026-11-19 at 19:30 UTC, unfinished: Arunjay's direction change keeps only sentry-python, tox, MadHacks and zarr-python in the new plan, so the other screened repos' validation stops.**

**What sympy showed before the pause: its gate measures almost nothing humans miss. Of the 100 Validated pull requests, the gate's checks would have caught 1 first push, and the rule humans miss most that a diff shows, ruff, is not a gate check because CI installs it unpinned.**

- Validated 100 of a seeded sample of 120 Candidates (seed 20261119; 133 of the 253 Candidates were not drawn), split 54 working and 46 held out (seed 20261118).
- Gate: three steps of CI's Code Quality job, `code-quality`, `invalid-escapes` and `setup-lists`; on the 65 of 100 Validated tasks the gate run reached before the pause, every human change and every base passes all three (section 5).
- Not done at the pause: the gate on the other 35 tasks, the gate's known answer, validating again the 3 tasks rejected under load, the whole suite's time and memory, and the tool forms in a real workspace (section 10).
- Free: no agent ran and no model was called; no agent outcome on sympy exists.

## Purpose

Step 2 of issue #226 for `sympy/sympy`, the fourth repo of the screen (`experiments/repo-screen-2026-11/README.md`, decision 175).

## 1. How large the gradable part is

The screen counted 66 of 272 task-like pull requests with a first-push fix, and none of its checks can be graded on a diff:

| Screen's checks (pull requests) | Why not a gate check |
|---|---|
| `ci/circleci: Build Docs Preview` 49, `Click here to see a preview of the documentation.` 44, `test / Build Docs` 12 | docs builds |
| `sympy-bot/release-notes` 11 | the bot reads the pull request description; no file of the diff holds the note, so no diff form of it exists |
| `test / Mypy` 10, `test / Mypy With python-flint` 10 | mypy is installed unpinned when CI runs (section 5) |

The screen's name rule missed `test / Code Quality`, the job the gate is taken from, because its name holds no rule word.
`first_push.py` read every check of each pull request again, every name (commits a force-push replaced are not read):

| Set | `test / Code Quality` failed first, passed later | of which a gate check | of which ruff or flake8 (not gate checks) | Other first-push fixes, largest |
|---|---|---|---|---|
| 254 Candidates of the first mine (`runs/first-push-candidates.txt`) | 16 | 1 (29815) | 15 | `test / Check Authors` 38, docs previews 29 |
| 100 Validated (`runs/first-push-validated.txt`) | 7 | 1 (29815) | 6 | `test / Check Authors` 15, docs previews 11 |

- Which step failed: GitHub's job steps where it still keeps them (`code_quality_steps.py`, ruff in every case), else every Code Quality step run again at the commit of the failed run (`first_push_checks.sh`, `runs/first-push-checks.txt`, with today's ruff and flake8).
- 29815 failed `bin/test quality`: a unicode character in a file not on the whitelist of `sympy/testing/quality_unicode.py`.
- `test / Check Authors` asks that a new author is in `.mailmap`; it reads the commits' authors, not the diff.

So the gradable part of sympy's human misses is about 1 in 100 for the gate as built, and about 7 in 100 if ruff were a check.

## 2. Repo config

`engine/repos/sympy__sympy.toml`, read from `.github/workflows/runtests.yml` and `requirements-dev.txt` at the base commits (`bases.py`; `runs/bases-candidates.txt`, `runs/bases-validated.txt`).

| Part | Value | Why |
|---|---|---|
| Base image | `python:3.14-slim` by digest | CI's Code Quality and Tests jobs run Python 3.14 at every base |
| Install | `uv pip install --exclude-newer {base_date} -r requirements-dev.txt setuptools` | CI's `pip install -r requirements-dev.txt`, which pins nothing, resolved as of each base's date (decision 185); `pip install .` adds only mpmath, which the file names; setuptools for `bin/test_setup.py` |
| Tests | `python -m pytest -q -p no:cacheprovider <files>`, sympy imported from the checkout (`PYTHONPATH`) | CI's `pytest -n auto --timeout 10`; pyproject's addopts leave out `slow` and `tooslow` as in CI |
| Left out | CI's `--timeout 10` per test | at 2 CPUs on a shared machine it would fail tests CI's runners pass in time |
| `checkout_files` | `sympy/_version.py` with a version | from 2026-08-29 `sympy/release.py` takes the version from `git describe` and raises ImportError in a checkout with no tags (25 of the 100 Validated bases) |
| Globs | tests `sympy/*/tests/*`, source `sympy/*` | |
| Limits | - | section 6 |

## 3. Mine

`mine --since 2026-06-01 --until 2026-11-18 --run-id v1`, three times, the same counts the last two times (`runs/mine-first.log`, `runs/mine-second.log`, `runs/mine.log`):

1. The first gave 163 tasks the unrelated issue #1234, read from the pull request template's HTML comment; the fix is PR #237.
2. The second was validated in part, under the old images and before the sample rule (`runs/validate-first.log`: 6 Validated, 1 NotRed); it was stopped.
3. The third, at 07:36 to 08:07 UTC (1,872 s, load 2.99 at its start), so that the sample is drawn from every Candidate and nothing validated under the old images is kept.

| | Count |
|---|---|
| Merged into `master` | 408 |
| Candidate | 253 |
| Rejected(NoTestChange) | 104 |
| Rejected(NoSourceChange) | 27 |
| Rejected(DescriptionLeaksFix) | 23 |
| Rejected(IssueNotFetched) | 1 (30337: issue #30298 is a 404) |

## 4. Validate

`validate --sample 120 --seed 20261119 --jobs 2` through the orchestrator's slot script (`runs/validate.sh`, `runs/validate.log`), 08:10 to 10:57 UTC, 10,043 s.
The 1-minute load, sampled every 5 minutes, was 0.77 to 18.55 (`runs/validate.log.samples`); 89 images were built, one per base date group, each removed when its group was done, at most 4 at once (`Ready` against `removed image` lines of the log).

| State in the sample of 120 | Tasks |
|---|---|
| Validated | 100 |
| Rejected(NotRed) | 16 |
| Rejected(EnvFailed) | 2 (30266 RED1, 30918 BASE: each killed at 300 s) |
| Rejected(TestsSkipped) | 1 (30571: GOLD2 skipped its 40 tests) |
| Rejected(MessageCannotBeStated) | 1 (30205) |

- The 3 `EnvFailed` and `TestsSkipped` tasks were rejected at a load above 8 (09:11, 09:49 and 10:37 UTC, load about 10 to 15), so by the orchestrator's rule they are to be validated again in a slot; not done before the pause, and the engine on `main` has no command that makes a rejected task a Candidate again (a `validate --again` is on the PennyLane branch, `31ec19d`).
- The 16 `NotRed` are not load's: their new tests passed on the old code without a time limit.
- No task was rejected for needing the network (`NeedsNetwork`): 0.
- 14 of the 100 Validated pull requests say an agent wrote them (`AgentWritten`), 86 do not say.
- A Validated task took 78 to 666 s, median 128 s, with the gate's checks.

## 5. The merge gate

Read from the base commits' own files.

| CI on a pull request | Diff-gradable | Here |
|---|---|---|
| Code Quality: `bin/test quality`, and Slow Tests for its `test_files` | yes | check `code-quality`: `pytest -m "" sympy/testing/tests/test_code_quality.py`. Its `test_files`, the test that reads every file (trailing whitespace, tabs, implicit imports, unicode, the `__future__` import), is marked `@slow` at 96 of the 100 Validated bases, so CI's `bin/test quality` deselects it there and CI's Slow Tests job runs it; `-m ""` runs both parts. `rule_file` `doc/src/contributing/new-contributors-guide/writing-tests.md`, `rule_section` "Code Quality Checks" |
| Code Quality: `python -We:invalid -We::SyntaxWarning -m compileall -f -q sympy/` | yes | check `invalid-escapes`, the same command |
| Code Quality: `bin/test_setup.py`, until 2026-11-03 | yes | check `setup-lists`: setup.py must list every package; passes where the base has no such script (16 of 100) |
| Code Quality: `ruff check sympy`; `flake8 sympy` until 2026-09-03 | yes, but not as CI ran it | not checks: `requirements-dev.txt` names them unpinned, so CI ran the newest version on the day; writing-tests.md asks for "the latest version of Ruff" |
| Code Quality: `bin/slotscheck`; Mypy, Mypy With python-flint; Sphinx Lint | yes, but not as CI ran it | not checks: unpinned, as ruff; Sphinx Lint is also a docs check |
| Check Authors (`bin/mailmap_check.py`) | no | reads commit authors |
| `sympy-bot/release-notes` | no | reads the pull request description |
| Build Docs, CircleCI docs preview, Doctests, the test jobs, sdist Check, Python 2 Import check, Benchmarks, zizmor | no | builds and tests, not rule checks |

CI applies no fixes itself: sympy has no pre-commit config, no pre-commit.ci and no autofix bot, so the gate judges the tree as the change leaves it.

The gate `b023eb79f0ed0b46` on the 65 of 100 Validated tasks that have its record (`gate --show`, `runs/gate-show.txt`; `gate --jobs 2` in a machine slot, 18:20 UTC to the pause, `runs/gate.log`):

| Check | Human change passes | Base commit passes | Dropped |
|---|---|---|---|
| `code-quality` | 65 of 65 | 65 of 65 | none |
| `invalid-escapes` | 65 of 65 | 65 of 65 | none |
| `setup-lists` | 65 of 65 | 65 of 65 | none |

The other 35 tasks have no record of this gate; `gate --run` gives them one when it runs again.

### Known answer

`after_gate.sh` grades four planted diffs on task 29789 (a base from 2026-05-22 with `bin/test_setup.py`) with `grade --diff`, which runs the gate on them; each outcome was written here before the run.
It did not run before the pause, so the column "Got" is empty.
What was run by hand, before the gate was defined: in an image of the run, `pytest -m "" sympy/testing/tests/test_code_quality.py` passed 7 tests at sympy's newest commit and failed `test_files` once a file with trailing whitespace was added.

| Planted diff (`known-answer/`) | Expected `code-quality` | Expected `invalid-escapes` | Expected `setup-lists` | Got |
|---|---|---|---|---|
| `control.diff`: a new module with the `__future__` import | Passed | Passed | Passed | - |
| `general-exception.diff`: a function that raises `Exception` | Failed | Passed | Passed | - |
| `invalid-escape.diff`: the string `"\d"` | Passed | Failed | Passed | - |
| `new-package.diff`: a new package `sympy/plantedpkg` | Passed | Passed | Failed | - |

`config_paths` of `code-quality` is the test file only.
`sympy/testing/quality_unicode.py` was a config path in the first gate (`627c206b41617f7e`), and then the human change of 29815 failed: it adds its file to the whitelist there, which the check's own message tells a contributor to do, and the gate had left that edit out.
It is not a config path now, and the gate was run again.

## 6. Whole suite, time and memory

Not measured before the pause.
`measure.sh` would run CI's `pytest -n auto` at the newest Validated base (31195) at 2 CPUs and report its time and the container's peak memory; until then `test_timeout_seconds` 600, `attempt_timeout_seconds` 1,500 and `container_memory` `4g` in the config are placeholders, not measurements, and no baseline may run on them.

## 7. What the agent is told and can run

### Instruction files

sympy's own `AGENTS.md` (and `CLAUDE.md`, which points to it) is at 61 of the 100 Validated bases, and there it says "Code quality checks can be run with `python bin/test quality` and `ruff check sympy`".
So at those tasks the agent is already told the gate's main rule, and a line from `gap` has less room there.

### Statements that name a gated rule (addendum, item 2)

`statement_rules.py` (`runs/statement-rules.txt`): 16 of the 100 Validated statements name a gated rule or a Code Quality step, 22 lines, all from the pull request body.
13 of them name the code-quality check itself, in the author's own report ("Both `python bin/test quality` and `ruff check sympy` passed", "Code-quality tests: 6 passed, 1 deselected"); the other 3 name mypy, ruff or `bin/test polys`.
sympy's template has no checklist line for code quality, so none comes from the template.

### Tool forms in the agent's shell (addendum, item 1)

Not run before the pause (`tool_forms.sh`, through `measure.sh`, in real workspaces of 29789 and 31195).
What is known without it: the gate's commands need only the prepared image's Python and pytest, so the agent's shell has what the gate runs; sympy's lint tools (ruff, flake8, mypy, slotscheck, sphinx-lint) are installed from `requirements-dev.txt` as of each base's date, while CI installed them on the day it ran, so their versions can differ from CI's.
sympy documents no `uv run`, `make`, `tox` or `nox` target.

## 8. Split

`split --seed 20261118 --held-out 0.5`: 54 working, 46 held out (`runs/split.txt`).
A split with the sample's seed 20261119 put all 100 in the held-out set (`runs/split-same-seed-as-sample.txt`): the sample is the 120 lowest sha256 of `20261119:<id>`, and the split holds out a task when the same hash is below half, so the same seed makes the two choices one.
The split was made again with another seed before any attempt.
The engine now draws a sample with its own key, `sample:<seed>:<task id>`, so one seed for both no longer makes them one (issue #271, decision 197).

## 9. What would make an agent's attempt unfair, or the gate empty

- The gate's checks catch about 1 human first push in 100 (section 1); a baseline may miss them rarely, and then `gap` has nothing to count.
- `code-quality` reads every file, so an agent's stray file with trailing whitespace anywhere in the tree fails it, as CI's Slow Tests job would.
- 13 statements already report running the code-quality check, and sympy's `AGENTS.md` names it at 61 bases.
- ruff is the rule humans miss most that a diff shows, and it is left out; a decision to pin it per base date would make it a check.

## 10. Not finished at the pause

| Step | State |
|---|---|
| Gate records | 65 of 100 Validated tasks; `runs/gate_and_after.sh` runs the rest and then `after_gate.sh` |
| Known answer | expected outcomes written (section 5), not run |
| 3 tasks rejected under load | not validated again |
| Whole suite time and memory | not measured; the config's limits are placeholders |
| Tool forms in a workspace | not run |
| `engine/README.md` and root README rows | not added: sympy is not part of the new plan, and its config is not ready for a baseline |

Every sympy image built was removed by its command; no sympy image, container or scratch copy is left on a Linux VM.

## Run

On a Linux VM, from `engine/`, with `export PATH=$HOME/.local/bin:$PATH`; heavy commands through the slot script.

```
uv run blamingo-engine mine --repo sympy/sympy --since 2026-06-01 --until 2026-11-18 --run-id v1
bash ../experiments/sympy-blind-2026-11/runs/validate.sh <log> --sample 120 --seed 20261119
uv run blamingo-engine split --run ~/blamingo-runs/sympy__sympy/v1 --seed 20261118 --held-out 0.5
bash ../experiments/sympy-blind-2026-11/runs/heavy.sh <log> gate --jobs 2
uv run blamingo-engine gate --run ~/blamingo-runs/sympy__sympy/v1 --show
python3 -I ../experiments/sympy-blind-2026-11/bases.py ~/blamingo-runs/sympy__sympy v1 Validated
python3 -I ../experiments/sympy-blind-2026-11/first_push.py ~/blamingo-runs/sympy__sympy/v1 <out.jsonl> Validated
python3 -I ../experiments/sympy-blind-2026-11/statement_rules.py ~/blamingo-runs/sympy__sympy/v1
```

## Verify

- `jq '.validate_sample | del(.tasks)' run.json` prints size 120, seed 20261119, drawn from 253.
- `jq '.split | {seed, w: (.working|length), h: (.held_out|length)}' run.json` prints 20261118, 54, 46.
- `gate --show` prints the table of section 5.

## Contracts

| File | What |
|---|---|
| `bases.py` | per CI definition, the distinct texts over the base commits |
| `base_dates.py` | each Validated task with its base date and set |
| `first_push.py` | per check name, the pull requests whose first CI run failed it and a later run passed it |
| `code_quality_steps.py`, `first_code_quality_commits.py`, `first_push_checks.sh` | which Code Quality step failed on a first push |
| `statement_rules.py` | the Validated statements that name a gated rule |
| `tool_forms.sh`, `measure.sh` | the agent's tool forms in a real workspace, and the whole suite's time and memory |
| `runs/` | the logs and outputs named above |

## Known issues

- The first-push reads skip commits a force-push replaced, which the screen read.
- An image is resolved as of the base commit's date; CI resolved its unpinned tools on the day it ran, after that date.
