# A screen of public Python repos for rules humans miss on their first push (issue #226, step 1)

**Chosen, by the posted rule: `pydata/xarray`, `PennyLaneAI/pennylane`, `mne-tools/mne-python`, `sympy/sympy`, `getsentry/sentry-python`.**
**49 repos were screened; 12 passed the engine-fit filter and were measured on 3,165 pull requests.**
**For PennyLane and sympy most of the score is docs builds, which also fail and pass again inside one pull request; without docs checks, which is not the posted score, `langchain-ai/langchain` would take PennyLane's place (section 5).**

- Step 1 of #226 is free: GitHub API reads only, no agent and no model call, $0.
- The method was committed in `25e1e6f` and posted on #226 (comment 6995145408) before any repo was counted.
- No agent outcome on any of these repos was read.
- The chosen repos go to step 2 (mine, validate, split and the gate, with gate fairness checked); nothing here says an agent will miss these rules.

## 1. The method, as posted

The whole method is in `method.md`, the post as written.
In short:

| Part | Rule |
|---|---|
| Candidates | 49 active public Python repos with pytest and CI on pull requests, pure Python or with a pure-Python fallback, none used here before (`candidates.txt`); dbt-core was dropped before the post because its repo is now Rust |
| Window | merged into the default branch, `mergedAt` from 2026-06-01 to 2026-11-18 (UTC), not by a bot account |
| Task-like pull request | changes a test module (`test_*.py`, `*_test.py`) and a source file (`.py`, `.pyi`, `.pyx` outside test, docs, example and benchmark folders), from the first 100 changed files |
| Filter | at least 150 task-like human pull requests; pytest; tests that run offline, judged by hand from CI config in `fit.json` before that repo's measures were fetched |
| Measured | all task-like human pull requests, or 300 chosen by the seed 20261118 when there are more |
| Score | first-push fix: a rule check (changelog, type, lint and format, docs, by name) failed on the first CI run and passed on a later run of the same pull request, from `statusCheckRollup` of the pull request's commits and of the commits a force-push replaced |
| Tie-breaks | bot autofix commits (a `[bot]` author, an autofix headline); maintainer requests (a request word and a note or format term in one sentence of a maintainer's comment) |
| Cut-off | the top 5 by score that pass the filter |

## 2. Known answer of the task-like count

`calibrate_check.py` compares this screen's path rule with tox's stored Mine run (`~/blamingo-runs/tox-dev__tox/v1`, read only), pull request by pull request, over Mine's own window (`runs/calibrate-tox.txt`).

| | Mine | Screen |
|---|---|---|
| Merged into `main`, all authors | 373 | 374 (4450 was merged after Mine ran) |
| Task-like | 228 | 228 |
| Task-like in both | 227 | 227 |

The two that differ: 4401 changes 232 files and the screen reads only the first 100, which hold no test module; 4193 changes a `.py` file outside tox's `src/`, which Mine's config does not call source.
So the generic path rule counts what Mine counts to within 1 in 228 on a repo where both can be compared.

## 3. Changes to the run after the post, none to the method

| Change | Why | Effect |
|---|---|---|
| A commit's checks are read up to 100 (the API's maximum), not 80 | airflow commits have 81 checks, so 80 cut some; every measured row was fetched again with 100 | each row records how many of its CI runs had more than 100 checks (`ci_heads_cut_at_100_checks`) |
| A query that times out twice is sent again as small queries: the pull request without its checks, then each commit's checks alone | sentry-python's and others' pull requests time out as one query | the same data; checked equal on tox 4429 |
| 2 pull requests a query, 6 queries at once, 5 tries with growing waits | 5 a query timed out (HTTP 504), 8 at once met a secondary rate limit once | speed only |
| `fill`: the pull requests whose result could change are read again past 100 checks a CI run | 7 repos have CI runs with more than 100 checks (sentry-python and celery on every pull request), and a cut list can only hide a first-push fix | 812 pull requests read again (`runs/fill-effect.txt`); 10 became a first-push fix, celery 9 and sympy 1; no rank changed. A CI run still marked cut in `counts.json` is a later run read only until every rule check that failed on the first run was found in it, or belongs to a pull request that already had a fix |
| A rate-limit wait is at most 5 minutes, then the balance is asked again | a reset time read from one answer can be stale, so one wait could run past the reset | speed only |

## 4. The filter

- 36 of 49 have fewer than 150 task-like human pull requests in the window.
  Several active repos fall here because most of their merged pull requests change no test module (mypy 39 of 392 human, pylint 27 of 260: most of their test changes are data files, mypy's `test-data/` and pylint's functional cases), or because their activity in the window is small (Textual 6 merged, setuptools 27, sphinx 54).
- 13 reach 150; their CI files were read by hand (`runs/ci/`, `ci_lines.py`) and judged in `fit.json`, each before its own measures were fetched (11 before any; home-assistant and litellm, whose listing finished last, while the first 11 were being measured).
- 12 pass. `BerriAI/litellm` fails the posted candidate rule: every unit-test shard of `test-unit.yml` first builds or restores a Rust bridge and imports `litellm.rust_bridge._native`, so the package cannot be imported from its checkout. This was found only when its CI was read, after the post.
- The 12 that pass, with the caveat each judgement carries, are in `fit.json`: airflow runs its sqlite jobs in its own Breeze image, langchain is a monorepo of packages, sentry-python's database and task integration tests need service containers, mne-python's tests need a testing dataset download, prefect's sqlite cells need no service.

| Repo | Merged | Human | Task-like human | Filter |
|---|---|---|---|---|
| `home-assistant/core` | 12462 | 12118 | 6228 | pass |
| `apache/airflow` | 4598 | 4302 | 2334 | pass |
| `pydantic/pydantic-ai` | 3315 | 3117 | 2002 | pass |
| `PennyLaneAI/pennylane` | 614 | 575 | 449 | pass |
| `scrapy/scrapy` | 649 | 643 | 347 | pass |
| `langchain-ai/langchain` | 1160 | 616 | 288 | pass |
| `getsentry/sentry-python` | 600 | 508 | 279 | pass |
| `sympy/sympy` | 407 | 402 | 272 | pass |
| `mne-tools/mne-python` | 466 | 437 | 264 | pass |
| `celery/celery` | 434 | 340 | 229 | pass |
| `PrefectHQ/prefect` | 966 | 318 | 175 | pass |
| `pydata/xarray` | 313 | 293 | 158 | pass |
| `BerriAI/litellm` | 4774 | 2650 | 1754 | fails the candidate rule: a compiled Rust module |
| `beetbox/beets` | 230 | 230 | 136 | fewer than 150 |
| `conda/conda` | 347 | 307 | 126 | fewer than 150 |
| `aio-libs/aiohttp` | 556 | 212 | 124 | fewer than 150 |
| `pydantic/pydantic` | 421 | 363 | 124 | fewer than 150 |
| `pdm-project/pdm` | 137 | 123 | 105 | fewer than 150 |
| `quantumlib/Cirq` | 234 | 227 | 104 | fewer than 150 |
| `pytest-dev/pytest` | 241 | 160 | 83 | fewer than 150 |
| `pypa/pip` | 194 | 175 | 81 | fewer than 150 |
| `strawberry-graphql/strawberry` | 260 | 114 | 79 | fewer than 150 |
| `fastapi/fastapi` | 498 | 305 | 74 | fewer than 150 |
| `Kludex/starlette` | 164 | 145 | 68 | fewer than 150 |
| `optuna/optuna` | 158 | 146 | 65 | fewer than 150 |
| `beeware/briefcase` | 218 | 99 | 63 | fewer than 150 |
| `ipython/ipython` | 144 | 139 | 62 | fewer than 150 |
| `litestar-org/litestar` | 167 | 91 | 56 | fewer than 150 |
| `psf/black` | 287 | 252 | 55 | fewer than 150 |
| `networkx/networkx` | 148 | 140 | 52 | fewer than 150 |
| `pymc-devs/pymc` | 69 | 69 | 49 | fewer than 150 |
| `kedro-org/kedro` | 117 | 111 | 48 | fewer than 150 |
| `python-poetry/poetry` | 113 | 110 | 44 | fewer than 150 |
| `python/mypy` | 397 | 392 | 39 | fewer than 150 |
| `urllib3/urllib3` | 98 | 80 | 36 | fewer than 150 |
| `ansible/ansible` | 168 | 168 | 35 | fewer than 150 |
| `pylint-dev/pylint` | 397 | 260 | 27 | fewer than 150 |
| `pypa/hatch` | 61 | 61 | 26 | fewer than 150 |
| `mitmproxy/mitmproxy` | 134 | 67 | 24 | fewer than 150 |
| `ibis-project/ibis` | 65 | 35 | 20 | fewer than 150 |
| `sunpy/sunpy` | 74 | 66 | 16 | fewer than 150 |
| `dask/dask` | 70 | 52 | 15 | fewer than 150 |
| `python-trio/trio` | 55 | 32 | 14 | fewer than 150 |
| `spack/spack` | 457 | 429 | 12 | fewer than 150 |
| `dask/distributed` | 47 | 39 | 11 | fewer than 150 |
| `pypa/setuptools` | 27 | 24 | 9 | fewer than 150 |
| `sphinx-doc/sphinx` | 54 | 54 | 8 | fewer than 150 |
| `Textualize/textual` | 6 | 6 | 4 | fewer than 150 |
| `PyGithub/PyGithub` | 68 | 67 | 0 | fewer than 150 (its test modules are not named `test_*.py`) |

## 5. The ranking

The score is the posted one; the column "without docs checks" is not part of the rule and is shown because of what section 5.2 found.
Each share's denominator is the measured pull requests with at least one CI run.

| Rank | Repo | First-push fix (the score) | Bot autofix | Maintainer request | Not the score: without docs checks | Measured of task-like |
|---|---|---|---|---|---|---|
| 1 (chosen) | `pydata/xarray` | 100 of 157 (63.7%) | 19 of 157 (12.1%) | 1 of 157 (0.6%) | 51 of 157 (32.5%) | 158 of 158 |
| 2 (chosen) | `PennyLaneAI/pennylane` | 183 of 300 (61.0%) | 0 of 300 (0.0%) | 3 of 300 (1.0%) | 22 of 300 (7.3%) | 300 of 449 |
| 3 (chosen) | `mne-tools/mne-python` | 136 of 262 (51.9%) | 50 of 262 (19.1%) | 9 of 262 (3.4%) | 123 of 262 (46.9%) | 264 of 264 |
| 4 (chosen) | `sympy/sympy` | 66 of 272 (24.3%) | 0 of 272 (0.0%) | 3 of 272 (1.1%) | 21 of 272 (7.7%) | 272 of 272 |
| 5 (chosen) | `getsentry/sentry-python` | 64 of 279 (22.9%) | 0 of 279 (0.0%) | 1 of 279 (0.4%) | 63 of 279 (22.6%) | 279 of 279 |
| 6 | `langchain-ai/langchain` | 39 of 288 (13.5%) | 0 of 288 (0.0%) | 1 of 288 (0.3%) | 39 of 288 (13.5%) | 288 of 288 |
| 7 | `celery/celery` | 24 of 229 (10.5%) | 18 of 229 (7.9%) | 5 of 229 (2.2%) | 14 of 229 (6.1%) | 229 of 229 |
| 8 | `scrapy/scrapy` | 21 of 299 (7.0%) | 0 of 299 (0.0%) | 1 of 299 (0.3%) | 19 of 299 (6.4%) | 300 of 347 |
| 9 | `home-assistant/core` | 20 of 300 (6.7%) | 0 of 300 (0.0%) | 1 of 300 (0.3%) | 11 of 300 (3.7%) | 300 of 6228 |
| 10 | `apache/airflow` | 19 of 300 (6.3%) | 0 of 300 (0.0%) | 8 of 300 (2.7%) | 19 of 300 (6.3%) | 300 of 2334 |
| 11 | `PrefectHQ/prefect` | 10 of 175 (5.7%) | 0 of 175 (0.0%) | 0 of 175 (0.0%) | 10 of 175 (5.7%) | 175 of 175 |
| 12 | `pydantic/pydantic-ai` | 8 of 300 (2.7%) | 0 of 300 (0.0%) | 0 of 300 (0.0%) | 5 of 300 (1.7%) | 300 of 2002 |

No two scores tie, so the tie-breaks decided nothing.

| Repo | First-push fixes by category (pull requests) | The checks that failed first and passed later most often |
|---|---|---|
| `pydata/xarray` | docs 74, type 33, lint 18 | `docs/readthedocs.org:xray` 74; `CI Additional / Mypy` 26; `pre-commit.ci - pr` 18; `CI Additional / Mypy 3.11` 12 |
| `PennyLaneAI/pennylane` | docs 171, lint 21, changelog 1 | `docs/readthedocs.com:xanaduai-pennylane` 140; `Documentation check / sphinx` 23; `Formatting check / black-pylint` 21; `Read the Docs check / rtd_check` 16 |
| `mne-tools/mne-python` | changelog 106, docs 53, lint 42 | `Changelog / Check towncrier entry in doc/changes/dev/` 103; `Check the rendered docs here!` 53; `autofix.ci / Autofix and style` 28; `pre-commit.ci - pr` 7 |
| `sympy/sympy` | docs 57, changelog 11, type 10 | `ci/circleci: Build Docs Preview` 49; `Click here to see a preview of the documentation.` 44; `test / Build Docs` 12; `sympy-bot/release-notes` 11 |
| `getsentry/sentry-python` | lint 63, docs 1 | `CI / Lint Sources` 63; `CI / Build SDK API Doc` 1 |
| `langchain-ai/langchain` | lint 39 | `CI / lint (libs/langchain_v1, 3.10)` 13; `CI / lint (libs/langchain_v1, 3.14)` 13; `CI / lint (libs/core, 3.11)` 8; `CI / lint (libs/core, 3.12)` 8 |
| `celery/celery` | lint 14, docs 10 | `Linter / linter` 11; `docs/readthedocs.org:celery` 10; `pre-commit.ci - pr` 3 |
| `scrapy/scrapy` | type 15, lint 8, docs 3 | `Checks / checks (3.10, mypy)` 9; `Checks / checks (3.10, typing)` 3; `Checks / checks (3.14, pylint)` 3 |
| `home-assistant/core` | docs 9, lint 6, type 5 | `docs-missing` 9; `CI / Check mypy` 5; `CI / Check pylint on tests` 5 |
| `apache/airflow` | type 8, lint 6, changelog 6, docs 1 | `Tests (AMD) / MyPy providers checks` 8; `Build documentation (--spellcheck-only)` 6; `Check newsfragment PR number` 6 |
| `PrefectHQ/prefect` | lint 6, type 4 | `Static analysis / Pre-commit checks` 6; `Static analysis / Type Checks` 4 |
| `pydantic/pydantic-ai` | lint 4, docs 3, type 1 | `CI / lint` 4; `CI / docs-assets` 3; `CI / mypy` 1 |

A pull request can count in more than one category; the full check names and counts are in `counts.json`.

### 5.1 Why each chosen repo was chosen

| Repo | Why, from the checks behind its score |
|---|---|
| `pydata/xarray` | first by score; its type checks (`CI Additional / Mypy` and the mypy test cells) and `pre-commit.ci` fail first and pass later on 51 of 157 pull requests without any docs check, and a bot pushes an autofix commit on 19; the rest is its Read the Docs build |
| `PennyLaneAI/pennylane` | second by score, almost all from docs builds: Read the Docs (140), `Documentation check / sphinx` (23), `rtd_check` (16), doc code examples; `Formatting check / black-pylint` is its main non-docs check (21) |
| `mne-tools/mne-python` | third by score; `Changelog / Check towncrier entry in doc/changes/dev/` fails first on 103 of 262, and a bot (autofix.ci or pre-commit.ci) pushes an autofix commit on 50; the entry's file name holds the pull request's number, which a human knows only once the pull request is open, so part of this changelog share is the order of work, not a forgotten rule |
| `sympy/sympy` | fourth by score, mostly CircleCI docs previews and `test / Build Docs`; `sympy-bot/release-notes` (11) checks the pull request description, not the diff, and `test / Mypy` fails first on 10 |
| `getsentry/sentry-python` | fifth by score, one check: `CI / Lint Sources` fails first and passes later on 63 of 279 |

### 5.2 Docs builds

Docs builds are the largest part of the score for xarray, PennyLane and sympy.
`docs_status.py` read the build statuses of 6 PennyLane, 6 xarray, 4 mne-python and 4 sympy pull requests counted this way (`runs/docs-status.txt`).
Each first status is a real build failure ("Read the Docs build failed!", or the CircleCI artifact link in `FAILURE` or `ERROR`), but within one pull request the same status flips between failed and succeeded several times, for example PennyLane 9502: failed, failed, failed, succeeded, succeeded, failed, succeeded.
So a docs build's first failure is partly flakiness or a broken default branch, not only a human's miss, as section 6 of the post warned.
The rule is kept as posted: decision 173 forbids changing it after the ranking is seen.
Without the docs category PennyLane has 22 of 300 and would rank below langchain (39 of 288); the other four chosen repos stay in the top 5.
For step 2 this matters because a gate check is kept only if a diff can be graded on it and every human change passes it; a whole docs build is neither, so PennyLane's and sympy's gates will rest on their smaller lint, type and changelog shares.

### 5.3 Reading flagged pull requests

Airflow's first 8 flagged pull requests were read in the data: each names a real rule check (`MyPy providers checks`, the spellcheck docs build, `check-newsfragment-pr-number`).
Of the first 6 maintainer requests on airflow, 2 are requests for a change note or a format run (68624 "`prek run ruff-format`", 72113 "add a newsfragment"), and at least 2 are false matches (70793 matched "format" in "per the accepted format"; 70800 matched "squash commit message"), which is why that measure is only the second tie-break.

## 6. What this cannot see

- A check that failed for a reason other than the human's change (an outage, a broken default branch, a flaky docs build) and passed later counts as a first-push fix.
- A re-run of a check on the same commit shows only its last result, so a failure fixed by a re-run is not counted.
- A rule check is found by its name; one with an unusual name is missed and a non-rule check with a matching name is caught. Every matched check name and its count is in `counts.json` (`first_push_fix_checks`).
- The maintainer-request word list is rough: it catches sentences such as "please add a disclosure section ... per the accepted format", and misses requests worded otherwise. It is only the second tie-break.
- A pull request opened by an agent under a human account counts as human.
- The pure-Python, pytest and offline judgements are read from CI files, not run; step 2's Validate is where they are tested.

## Files

| File | What |
|---|---|
| `method.md` | the method as posted on #226 before any count |
| `candidates.txt` | the 49 candidates |
| `screen.py` | the screen, run in this order: `meta`, `prs`, `calibrate`, `ci`, `measure`, `fill`, `table` |
| `calibrate_check.py` | the known answer of the task-like count on tox |
| `ci_lines.py` | prints the lines of a CI summary the offline judgement turns on |
| `fill_progress.py` | per repo, what `fill` changed (`runs/fill-effect.txt`) |
| `docs_status.py`, `docs_status.sh` | the docs build statuses of section 5.2 (`runs/docs-status.txt`) |
| `tables.py` | prints this write-up's tables from `counts.json` |
| `fit.json` | the hand judgement of pytest, offline and pure Python per repo, with its reason |
| `counts.json` | every repo's raw counts |
| `ranking.txt` | the ranking |
| `runs/meta.json` | repo metadata |
| `runs/calibrate-tox.json`, `runs/calibrate-tox.txt` | the known answer's data and output |

The raw per-pull-request data (`runs/prs/`, `runs/measure/`), the CI files read by hand (`runs/ci/`) and the API logs are not part of the public copy.
