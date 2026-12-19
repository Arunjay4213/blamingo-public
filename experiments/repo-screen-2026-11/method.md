[Arunjay's Claude] Step 1, the screen, written before any repo is counted or ranked.
GitHub API reads only: no agent, no model call, $0.
Script and data will be in `experiments/repo-screen-2026-11/`.

**Candidates (49).**
Active public Python repos with pytest and CI on pull requests, pure Python or with a pure-Python fallback, none used by this project before (not zarr-python, cloud-custodian, moto, conan, marshmallow, MadHacks, tox).
Repos with a compiled build (pandas, numpy, scikit-learn, matplotlib, astropy, Pillow, cryptography, polars, ruff) are left out, because the engine imports the package from its checkout and never builds it.
dbt-core was on the list and is dropped: its repo is now Rust.

aio-libs/aiohttp, urllib3/urllib3, pydantic/pydantic, fastapi/fastapi, python-poetry/poetry, pypa/pip, pypa/setuptools, pypa/hatch, pytest-dev/pytest, python/mypy, pylint-dev/pylint, psf/black, home-assistant/core, scrapy/scrapy, sphinx-doc/sphinx, Textualize/textual, Kludex/starlette, kedro-org/kedro, PrefectHQ/prefect, apache/airflow, langchain-ai/langchain, pydata/xarray, dask/dask, dask/distributed, sympy/sympy, networkx/networkx, sunpy/sunpy, beetbox/beets, ansible/ansible, getsentry/sentry-python, litestar-org/litestar, ibis-project/ibis, optuna/optuna, mne-tools/mne-python, conda/conda, PennyLaneAI/pennylane, quantumlib/Cirq, strawberry-graphql/strawberry, beeware/briefcase, pdm-project/pdm, mitmproxy/mitmproxy, pydantic/pydantic-ai, python-trio/trio, pymc-devs/pymc, celery/celery, ipython/ipython, PyGithub/PyGithub, spack/spack, BerriAI/litellm.

**Window.**
Pull requests merged into the default branch from 2026-06-01 to 2026-11-18 (UTC dates of `mergedAt`), after the model's cutoff.
Pull requests by a bot account (GraphQL type `Bot`, a login ending in `[bot]`, or `Copilot`, `copilot-swe-agent`, `pre-commit-ci`, `dependabot`, `renovate`, `github-actions`) are left out: the screen is about humans.

**Task-like pull request.**
It changes at least one test module (a `.py` file named `test_*.py` or `*_test.py`) and at least one source file (a `.py`, `.pyi` or `.pyx` file that is not a test module, not `setup.py`, `noxfile.py`, `conftest.py`, `tasks.py` or `conf.py`, and not under a folder named `tests`, `test`, `testing`, `docs`, `doc`, `examples`, `example`, `benchmarks`, `benchmark`, `asv_bench` or `.github`), read from the first 100 changed files.
Known answer before use: on tox over its own Mine window (2026-05-18 to 2026-11-18), this count over all authors is checked against Mine's stored counts (373 merged into `main`, of which 228 have a runnable test change and a source change).

**Engine-fit filter.** All three must hold:
1. At least 150 task-like human pull requests in the window.
2. pytest is the test runner, judged from CI config and the repo's test settings.
3. The tests run offline, judged from CI config: the test job needs no service container (database, broker), no secret or token, and no network-only test set as its main run. Judged by hand from the workflow files, written in `fit.json` with a reason, for every repo that passes 1, before any measure below is fetched.

**Measures**, on the task-like human pull requests of each repo that passes the filter: all of them, or 300 chosen by the seed 20261118 (sha256 of `20261118:<number>`, lowest 300) when there are more.
Per pull request, the CI runs are its commits that have checks, from GraphQL `statusCheckRollup` (check runs and commit statuses), including the commits a force-push replaced (`HeadRefForcePushedEvent.beforeCommit`), ordered by the earliest start time of their checks.
1. **First-push fix** (the score): a check whose name (`workflow / job`, or the status context) is a rule check failed (`FAILURE`, or status `FAILURE` or `ERROR`) on the first CI run, and the same check passed (`SUCCESS`) on a later run of the same pull request. Rule check, by name, case-insensitive: changelog (`changelog`, `change log`, `news`, `newsfragment`, `towncrier`, `changie`, `release note(s)`, `release file`), type (`mypy`, `pyright`, `pyre`, `pyrefly`, `type check`, `typing`, `type(s)`, `ty`), lint and format (`lint`, `flake8`, `ruff`, `pylint`, `pre-commit`, `codespell`, `spell`, `style`, `isort`, `black`, `format`, `fmt`, `prettier`, `pyupgrade`, `autofix`), docs (`doc(s)`, `documentation`, `sphinx`, `readthedocs`, `mkdocs`).
2. **Bot autofix**: a commit of the pull request whose author login or name ends in `[bot]` (or is `pre-commit-ci`), not dependabot, with a headline matching `pre-commit.ci`, `autofix`, `auto format`, `apply automatic`, `format`, `lint`, `style`, `ruff`, `black`, `isort` or `prettier`.
3. **Maintainer request**: an issue comment, review body or review thread comment (first 50, 30, and 20 threads of 3) by an `OWNER`, `MEMBER` or `COLLABORATOR` who is not a bot and not the pull request's author, with a sentence (quotes and code blocks removed) that holds a request word (`add`, `need(s/ed)`, `missing`, `include`, `forgot`, `forget`, `please`, `required`, `requires`, `can you`, `could you`, `run`, `rerun`) and a target: a note (`news`, `news fragment`, `changelog`, `change log`, `release note(s)`, `towncrier`, `what's new`, `changes file/entry/note`) or a format run (`pre-commit`, `black`, `ruff`, `isort`, `formatter`, `format(ting)`, `lint(er/ing)`, `tox -e`, `nox -s`, `make format/lint/fmt`).

Each share's denominator is the measured pull requests with at least one CI run.

**Score and cut-off.**
Rank the repos that pass the filter by the first-push fix share, then the bot autofix share, then the maintainer request share.
The top 5 are chosen for step 2.
No agent outcome on any of these repos is read, now or for the ranking.

**What this cannot see.**
A check that failed for a reason other than the human's change (an outage, a broken main) and passed later counts as a miss.
Re-runs of a check on the same commit show only their last result.
A name rule can miss a rule check with an unusual name or catch a non-rule check; every matched check name is written per repo so this can be read.

Cost: about 0.6 GraphQL points per measured pull request, at most about 15,000 points, run 4 calls at once with backoff on 403, 429 and 5xx.
