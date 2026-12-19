# The whole loop, blind, on a new repo: tox-dev/tox (issue #216)

**Step 2 stopped at the pilot: `gap` wrote a patch blind, and its pilot failed the pass condition written first, so no proof ran.**

- Step 1 (free) chose `tox-dev/tox`: 169 Validated tasks of 214 Candidates (381 merged pull requests), split 94 working and 75 held out with the seed 20261118, gated on three of its own CI checks, `news`, `ruff-check` and `ruff-format`.
- The thresholds of `gap` are frozen at engine commit `87c1605` (decision 167), before this repo was looked at.
- Before step 2, tox's agents had no `ruff`; fixed in PR #224 (decision 171) before any attempt.
- **Baseline** `opus-working`, 1 round on the 94 working tasks: gate 78/94, hidden tests 65/94, $24.2221.
- **`gap`**, once, unedited: `Written`, `tox-gap-rule` (ruff-check 12 tasks, ruff-format 7, news 3; best case 78/94 to 94/94, p < 0.0001).
- **Pilot**, 10 of the 16 gap tasks, 1 round: gate 8/10 without the line and 9/10 with it, gap +1 against a margin of 3: **fails**. Without the line the agents passed 8 of the 10 tasks the baseline had missed, so the condition, which I set, could not be met (section 11).
- Spend: $29.2024 of the $75 cap, all measured.
- One deviation from step 1's posted rule, stated in section 4: the `news` check fails one human change, 4429, which is the one Validated pull request that CI exempts from the rule (label `skip news`); it is kept, dropped for that task.

## 1. The choice rule, posted before mining

Posted on #216 at 18:38 UTC on 2026-11-18 (comment 6987994343), before any mining.
Candidates were judged only from their config, CI files and pull request counts, never from agent results or from their instruction files.

| Repo | Lint and type checks in CI on every pull request | Changelog rule in CI | Merged into the default branch, 2026-05-18 to 2026-11-18, not by a Bot account (all) |
|---|---|---|---|
| `tox-dev/tox` | tox env `type` (`ty`, `mypy`, `pyrefly`) in `check.yaml`; ruff hooks run by pre-commit.ci | `news.yaml`: `release-creator validate-news` | 325 (373) |
| `aio-libs/aiohttp` | `make mypy` in the Lint job; pre-commit hooks | fragment names (pre-commit) and the Lint step that a new fragment references the pull request | 255 (625) |
| `urllib3/urllib3` | `nox -s lint`: pre-commit, then `mypy` | `towncrier check` in `changelog.yml` | 87 (105) |

Left out by their config: `HypothesisWorks/hypothesis` (built with maturin, a Rust extension), `psf/black` and `pylint-dev/pylint` (most test changes are data files, which Mine rejects), `pytest-dev/pytest` (no CI job asks for a changelog entry), `pypa/pip` (most tests need the network).

The rule:
1. Mine all three over merges of 2026-05-18 to 2026-11-18 into the default branch.
2. Validate in order of Candidate count, highest first, with `--jobs` at most 4.
3. Gate checks are the repo's own CI checks a diff can be graded on, set as in #206; a check is kept only if every Validated human change passes it.
4. The first repo with at least 40 Validated tasks and at least one kept check is chosen, and the later ones are not validated.
5. `split` with a seed recorded on #216; no `gap` and no agent in this step.

## 2. Mine

Engine `87c1605` with the three new configs (`engine/repos/tox-dev__tox.toml`, `aio-libs__aiohttp.toml`, `urllib3__urllib3.toml`), `mine --since 2026-05-18 --until 2026-11-18 --run-id v1`, one after another (`runs/mine.log`).

| Repo | Merged | Candidate | NoTestChange | NoSourceChange | DescriptionLeaksFix | OtherBaseBranch | Other | Time | Load average at start |
|---|---|---|---|---|---|---|---|---|---|
| tox | 381 | 214 | 127 | 18 | 14 | 8 | - | 98 s | 3.62 |
| aiohttp | 1390 | 116 | 450 | 33 | 14 | 765 | UnsupportedSubproject 6, DependencyChange 4, IssueNotFetched 2 | 281 s | 3.03 |
| urllib3 | 105 | 34 | 50 | 15 | 5 | - | DependencyChange 1 | 18 s | 4.96 |

So the order is tox, aiohttp, urllib3, posted on #216 (comment 6988223851).
urllib3 cannot reach 40 Validated.
Validate waited until the `--jobs` measurement of #212 had ended (PR #219 merged at 20:14 UTC), as the orchestrator asked.

tox's run was mined three times with the same window, each time 381 merged and 214 Candidates (`runs/mine.log`):
- A smoke Validate of 4 tasks found the image without tox's own distribution metadata (section 3), so the run was removed and mined again.
- The second re-mine was killed by a `tmux kill-session` of mine whose name matched the new session as a prefix; the run had been removed and not yet written, and it was mined again.
No task of tox was ever run by an agent.

## 3. Validate tox

`validate --jobs 4`, 20:27 to 21:12 UTC, 2,690 s, on the config of this pull request but its `PYTEST_ADDOPTS` (`runs/tox-validate.log`).
The load average sampled every 5 minutes was 3.33 to 6.23, with another agent's stand-in runs (#214) on the machine.

| State | Tasks |
|---|---|
| Validated | 169 |
| Rejected(NoTestChange) | 127 |
| Rejected(EnvFailed) | 26 |
| Rejected(NoSourceChange) | 18 |
| Rejected(NotRed) | 17 |
| Rejected(DescriptionLeaksFix) | 14 |
| Rejected(OtherBaseBranch) | 8 |
| Rejected(NotGold) | 1 |
| Rejected(MessageCannotBeStated) | 1 |

- 12 of the 169 Validated pull requests say an agent wrote them (`AgentWritten`), 157 do not say (`NotStated`).
- The 26 `EnvFailed`, by `envfailed.py` (`runs/envfailed.txt`): 20 failed BASE only on tests the config now deselects, 3 need the network, 1 ran out of its 4 GB in RED, 2 failed on other tests.
  They were not validated again, so the set is smaller than it could be, not wrong.
  In images of each base's own date (issue #245), 4 rejected tasks pass Validate, `EnvFailed` 4126, 4401 and 4419 and `NotGold` 4292, and no number below changes (`experiments/dependency-date-2026-11/README.md`, Stored tox results).

What the environment needed, each found by a failure and fixed at its cause:

| Failure | Cause | Fix |
|---|---|---|
| Smoke Validate: 3 of 4 tasks `EnvFailed`, 52 of 52 tests of a file failing at the base | tox checks that a distribution `tox` is installed before it runs and, finding none, runs `pip install tox`, which fails offline; the engine imports tox from the checkout | the install writes the metadata of a distribution `tox` 4.99.0, the version of the checkout's stand-in `src/tox/version.py`, and no code |
| `ty` warned on `tests/test_version.py` | the stand-in `version.py` assigned a literal; the generated file declares `__version__: str` | the stand-in declares the types |
| Whole suite at task 4449: 7 failed, 3 errors | seven tests start tox in a fresh process, which cannot import it; the manpage tests run `man` | `--deselect` of the seven and of `tests/docs/test_manpage.py`; no hidden test file of a Validated task is one of these files. Then 4,246 passed, 0 failed |

The deselect was added after Validate; `grade --diff gold` on tasks 4187 and 4181, drawn with the seed 20261118, passes the hidden tests and the gate after it (`runs/grade-gold.txt`).

Limits, measured in the image of task 4449 at 2 CPUs (`engine/README.md`, Memory and CPU limits): `pytest -n auto tests` takes 123 s, peaks at 1.13 GiB and 91 processes; so `test_timeout_seconds` 600, `attempt_timeout_seconds` 1,320 and `container_memory` 4g.

## 4. tox's merge gate

Read from the base commits' own files with `bases.py`: the news rule, the towncrier types, the ruff hooks and the type env all change over the 111 distinct bases of the 214 Candidates, so each check reads the base's own file.

| CI on a pull request | Diff-checkable | Here |
|---|---|---|
| `news.yaml`: `release-creator validate-news`, from 2026-07; the Chronographer app before it (label `bot:chronographer:skip`) | yes | check `news`: the name rule of validate-news against the base's `[tool.towncrier]` |
| pre-commit.ci: `ruff-check` and `ruff-format` of `astral-sh/ruff-pre-commit` | yes | hook checks, with the ruff of the base's rev, frozen revs included (an engine fix, below) |
| `check.yaml`, tox env `type`: `ty check`, and from a later base `mypy` and `pyrefly check` | yes, but not as CI ran it | not a check: CI resolves the tools unpinned when it runs, so no image holds the `ty` of a base's CI run; the newest `ty` reports 57 diagnostics at the base of task 3948, where CI was green. cloud-custodian's bandit and semgrep are left out for the same reason |
| the other pre-commit hooks (codespell, pyproject-fmt, simplint, mdformat, docstrfmt, yamlfmt, zizmor and others) | yes | not checks: the engine runs only the ruff and mypy hooks |
| `check.yaml`, the test matrix, with `diff-cover` | the suite yes | the hidden tests are the first outcome; coverage per change needs the whole suite |
| `check.yaml`, tox envs `docs`, `pkg_meta`, `dev` | in principle | not run and not examined further: a Sphinx build, a package build with `twine check`, and the development env |

The gate `d337d6bbc073074b` on the 169 Validated tasks (`gate --show`, `runs/gate-show.txt`):

| Check | Human change passes | Base commit passes | Dropped |
|---|---|---|---|
| `news` | 168 of 169 | 0 of 169, by design: a base changes no file | 4429 (`HumanChangeFails`) |
| `ruff-check` | 169 of 169 | 169 of 169 | none |
| `ruff-format` | 169 of 169 | 169 of 169 | none |

The deviation: the posted rule keeps a check only if every Validated human change passes it, and `news` fails one.
That pull request, 4429 ("pin simplint 0.12.2"), is the only one of the 169 that CI exempts from the rule: it has the label `skip news` (`news_waivers.py`, `runs/news-waivers.txt`, which reads every Validated pull request's labels and author type).
So the check fails a human change only where the repo's CI asks for no fragment.
The engine drops it for that task and never runs it on its attempts, which is what CI's waiver does.
`news` is kept for that reason; removing it is one table of the config, if Arunjay or the orchestrator prefer the rule as written.

### Known answer

`known_answer.py` on task 4449, whose base pins ruff by a frozen rev (`# frozen: v0.17.4`), with the engine's own `gate._run_check`, each outcome fixed before the run (`runs/known-answer.txt`: `KNOWN ANSWER HOLDS`):

| Planted change | news | ruff-check | ruff-format |
|---|---|---|---|
| none | Failed | Passed | Passed |
| `docs/changelog/99999.bugfix.rst` with a sentence | Passed | - | - |
| `docs/changelog/+planted-known.feature.rst` with a sentence | Passed | - | - |
| `docs/changelog/99999.oops.rst`, a type the base does not have | Failed | - | - |
| a good fragment and an empty one | Failed | - | - |
| a source file with an unused import | - | Failed | Passed |
| a badly formatted source file | - | - | Failed |
| the unused import, and `pyproject.toml` told to ignore F401 there | - | Failed: the change's edit to `pyproject.toml` is left out | - |

The first run (`runs/known-answer-first.txt`) failed one case: the planted file with the unused import also ended in an empty line, which ruff-format rightly failed.
The plant was fixed, and no expected outcome changed.

## 5. Engine change

`hooks.ruff_version` read a frozen rev (`rev: "c0f278f1..." # frozen: v0.17.4`, as `pre-commit autoupdate --freeze` writes it) as the version `c0f278f1...`, so the lint image would have run `pip install ruff==c0f278f1...` and failed for 99 of tox's 169 Validated tasks, whose bases have a frozen rev (`runs/bases-validated.txt`).
It now takes the version from the comment, and a commit with no such comment names no version, so the hook is not run.
`tests/test_signals.py`, `test_a_frozen_rev_is_read_from_its_comment`, failed before the fix (`'c0f278f1254ccc8fb09676bcdb8d847e7db493e5' != '0.17.4'`) and passes after it; the engine's 401 tests pass on `c7346c8` with this change.
What the same cause could have broken: any repo with a frozen ruff rev; no stored run has one, zarr-python's and the tests' revs are tags, and the gate's definition reads `lint_layer` of an empty config, so no stored gate name changes.

## 6. Split

`split --seed 20261118 --held-out 0.5`, the seed posted on #216 (comment 6990985736) before Validate ended: 94 working, 75 held out (`runs/split.txt`).

## 7. What the gate cannot see

- The type checks, which CI runs and the gate does not.
- The fragment's reStructuredText, shape and credit rules of validate-news, and CI's waiver by label, which the `news` check does not model (one Validated task has the label).
- pre-commit.ci fixes what ruff can fix by its own commit, so a fixable ruff finding the gate fails would not block a pull request in the repo.
- Whether a fragment's number is the pull request's, tox's other pre-commit hooks, and whether a maintainer would merge.

## 8. Step 2: the plan

Posted on #216 at 21:47 UTC on 2026-11-18 (comment 6992548812), before any attempt, from commit `4b5a225`, which holds `draw.py`, the run scripts and the proof's 30 held-out tasks.
Changes after it, each on #216 before the attempts they bear on:

| When (UTC) | Change | Why |
|---|---|---|
| 21:40, before the plan | engine fix, PR #224 (bb390f4): a `Prepared` agent gets the CI lint image when the gate has a hook check | tox's agents had no `ruff` while the gate ran its two ruff hooks (issue #223, decision 171) |
| during the baseline, before any outcome was read | the baseline's cap is $33, not $30, inside the $75, taken from the proof's share | the orchestrator's decision, so that start headroom cannot hold back the last attempts; the baseline ended `Completed` under $30, so nothing ran again |

Every arm: `claude-opus-5-5`, effort `medium`, Foundry, `ContainerShell` with the test command not named, `Prepared`, $1.00, 30 turns and 1,320 s per attempt, `--jobs 3`, through `runs/stage216.sh` in tmux with `runs/diskguard.sh` beside it.

## 9. Baseline

`runs/stage216.sh baseline 30.00`, label `opus-working`, 1 round on the 94 working tasks, 21:47:47 to 23:18:54 UTC, engine `4b5a225` (`runs/baseline.log`).
It ended `Completed`: 94 of 94 Graded, none `Errored`, 3 ended at the turn limit, none at the time limit.

| | `opus-working` |
|---|---|
| Hidden tests passed | 65/94 (69%) |
| Gate passed (`d337d6bbc073074b`) | 78/94 (83%) |
| `news` | 91/94 |
| `ruff-check` | 82/94 |
| `ruff-format` | 87/94 |
| Mean cost per attempt | $0.2577 |
| Mean turns | 13.9 |
| Shell calls per attempt | 11.27 |
| Spend | $24.2221 measured, no attempt of unknown cost (`runs/spend-baseline.txt`) |

The agents ran in the CI lint image (`blamingo-lint/tox-dev__tox:<key>`), with the ruff the base pins.
Files: `runs/baseline-report.txt` (`report`), `runs/baseline-gate-show.txt` (`gate --show`), `runs/baseline-signals.txt` (`signals --label opus-working`).

## 10. gap

`gap --run ~/blamingo-runs/tox-dev__tox/v1 --label opus-working --variant tox-gap-rule --json ../experiments/blind-loop-2026-11/gap.json`, run once, at the thresholds of `87c1605` (`gap.py` has not changed since), with no edit to what it wrote (`runs/gap.txt`, `gap.json`).

| Row | Human (tasks) | Agent (attempts) | Tasks an attempt misses | Verdict |
|---|---|---|---|---|
| gate `news` | 94/94 | 91/94 | 3: 3991 4029 4168 | Counts |
| gate `ruff-check` | 94/94 | 82/94 | 12: 3991 4014 4049 4120 4213 4267 4279 4289 4317 4322 4402 4418 | Counts |
| gate `ruff-format` | 94/94 | 87/94 | 7: 4049 4120 4267 4269 4279 4289 4404 | Counts |
| signal `test-function` | 87/94 | 85/94 | 5 | Counts |
| signal `release-note` | 94/94 | 91/94 | 3, the same as `news` | Counts |
| signal `docs` | 94/94 | 91/94 | 3, the same as `news` | Counts |
| signal `test-file` | 94/94 | 91/94 | 3 | Covered by `test-function` |
| signals `config`, `public-export`, `type-stub`, `deprecation` | under 90% | | | HumanShareLow |
| signal `annotated` | 87/87 | 88/88 | 0 | TooFewTasks |

- Best case: gate 78/94 to 94/94 on 94 tasks, permutation p < 0.0001.
- **Result: `Written`**, `engine/variants/tox-gap-rule.patch` (a new `AGENTS.md`, sha256 `b981b9d20b4f...`), applying at all 83 task base commits; `tox-gap-rule.gap.json` beside it names the gap of each sentence.
- It has three gate sentences (the `news` command, `ruff check --force-exclude --no-fix --unsafe-fixes --exit-non-zero-on-fix`, `ruff format --force-exclude --check`) and three signal sentences (a test function, a release note under `docs/changelog/`, the documentation).
- What `gap` did here that it did not do on zarr-python, stated and not changed:
  - `news` has no `rule_file`, so its sentence is the check's whole Python command with `'<the files you changed>'`, 23 lines.
  - The signals `release-note` and `docs` count on the same 3 tasks as `news`: tox's fragment folder is `docs/changelog/`, so a fragment is both, and `gap` folds a signal into a gate check only when the names match (`release-note` on zarr-python). So the line asks for the fragment twice.
- `prove --plan --outcome Gate --baseline opus-working --fix-variant tox-gap-rule --leave-out heldout-left-out.txt` (`runs/prove-plan.txt`): the variant applies at all 23 held-out base commits.
  The power for `NeverToAlways` is 0.00 at the planned 2 rounds and 1.00 at 3; it matters only for a `Rejected` verdict, is reported, and decides nothing.
  With 1 attempt per task the plan is too hopeful, as it says.

## 11. Pilot

Drawn by `draw.py pilot` from `gap.json` (`pilot-tasks.txt`): 10 of the 16 working tasks where the baseline missed a counted gate check, so G = 10 and the pass margin is max(2, ceil(0.3 x 10)) = 3 Gate passes more under the line.
Tasks: 4279 4317 4029 4120 4402 4289 4269 4267 4404 4418.

`runs/stage216.sh pilot 16.77`, labels `pilot-none` and `pilot-rule` (variant `tox-gap-rule`), 1 round, interleaved, 23:38:30 to 23:56:50 UTC, engine `25b6093` (`runs/pilot.log`).
It ended `Completed`: 20 of 20 Graded, none `Errored`; every `pilot-rule` attempt loaded the `AGENTS.md`.

| | `pilot-none` | `pilot-rule` |
|---|---|---|
| **Gate passed (judged)** | **8/10** | **9/10** |
| Hidden tests passed | 8/10 | 8/10 |
| Mean cost per attempt | $0.2184 | $0.2797 |
| Mean turns | 12.8 | 14.1 |
| Agent wall time, mean and median | 141.8 s, 103.0 s | 133.8 s, 86.3 s |
| Ended at the turn limit | 1 (4120) | 1 (4120) |

- **Pass condition 1: fails.** Gap +1 against the margin of 3 (`compare --outcome Gate`, `runs/pilot-gate.txt`): one task up (4317), none down, permutation p = 1.0000.
- So, by the plan, the pilot stops the run: no fresh reading, no proof, and `tox-gap-rule` has no verdict.
- Pass condition 4, measured and not needed: no `Errored` attempt, no `OutOfMemory`, and 120 x $0.2797 + $4 = $37.56, which was within the $45.80 left.

Per task, reported and not judged (`pilot_beside.py`, `runs/pilot-beside.txt`; "ran" is a shell line naming `ruff check`, `ruff format`, `towncrier`, or the `news` command's `tomllib`):

| Task | Baseline gate fails | `pilot-none` | `pilot-rule` |
|---|---|---|---|
| 4279 | ruff-check, ruff-format | Passed | Passed |
| 4317 | ruff-check | Failed: ruff-check | Passed |
| 4029 | news | Passed | Passed |
| 4120 | ruff-check, ruff-format | Failed: ruff-check, ruff-format | Failed: news, ruff-check (at the turn limit) |
| 4402 | ruff-check | Passed | Passed |
| 4289 | ruff-check, ruff-format | Passed | Passed |
| 4269 | ruff-format | Passed | Passed |
| 4267 | ruff-check, ruff-format | Passed | Passed |
| 4404 | ruff-format | Passed | Passed |
| 4418 | ruff-check | Passed | Passed |

- The line changed what the agents did: 9 of 10 `pilot-rule` attempts ran `ruff check`, `ruff format` and the `news` command, against 4 of 10 `pilot-none` attempts that ran a ruff command and none that ran the `news` command.
- It changed the gate little, because without the line the agents already passed 8 of the 10 tasks the baseline had failed.

### Why the condition could not be met, and whose mistake that is

The condition assumed that a task where the baseline missed would often be missed again without the line.
It was not: `pilot-none` passed the gate on 8 of the 10, close to the baseline's 78 of 94 over all tasks.
So on tox a baseline miss says little about the next attempt at the same task, and these 10 tasks were no harder for the gate than the rest.
With 8 of 10 passed without the line, the most the line could gain was 2, below the margin of 3.
AGENTS.md, section 3, asks that a pilot's condition be one the run can meet given the baseline.
I set the margin from G alone and did not ask how often a miss repeats, which a 1-round baseline cannot show.
That is my planning mistake, not evidence about the line.

What the pilot does show:
- The setup works end to end on tox: 20 attempts, no `Errored`, the variant loaded, the agents ran the line's commands in the lint image, and the gate graded both arms.
- On tox, opus misses the gate in about 17% of attempts (16 of 94), spread over tasks rather than stuck to a few.
  A line that removed every miss could raise 78 of 94 to 94 of 94, but each task holds only a small share of that.
- It cannot tell whether the line raises the gate pass rate: 10 cells at 80% leave room for 2.

## 12. Step 2's result

**Stopped at the pilot, as the plan says: `tox-gap-rule` was written blind and was not proved.**

- The baseline and `gap` ran as planned; `gap` wrote a patch at the thresholds frozen before tox was looked at.
- The pilot's known-effect condition failed: gate 8/10 against 9/10, gap +1, margin 3.
- No held-out task was run; no held-out outcome exists.
- Spend: $29.2024 of $75 ($24.2221 baseline, $4.9803 pilot), all measured (`runs/spend-baseline.txt`, `runs/spend-pilot.txt`).

What could still be done, a decision for the orchestrator:
- A new pilot whose condition fits a spread-out miss rate of about 17%: tasks drawn at random from the whole working set, 2 or more rounds, and a margin set from the 78 of 94 baseline, with new labels and the condition posted first.
- The proof as planned (30 held-out tasks x 2 rounds) costs about $37.56 at the pilot's line-arm cost; $45.80 of the cap is left.

## Run

On a Linux VM, from this branch's `engine/` folder, with `export PATH=$HOME/.local/bin:$PATH`; logs in `~/blamingo-runs/blind216/`, copies in `runs/`.

```
python3 -I ../experiments/blind-loop-2026-11/draw.py proof ~/blamingo-runs/tox-dev__tox/v1 ../experiments/blind-loop-2026-11
bash ../experiments/blind-loop-2026-11/runs/start216.sh baseline 30.00     # tmux blind216-baseline, guard blind216-guard-baseline
uv run blamingo-engine gap --run ~/blamingo-runs/tox-dev__tox/v1 --label opus-working --variant tox-gap-rule --json ../experiments/blind-loop-2026-11/gap.json
python3 -I ../experiments/blind-loop-2026-11/draw.py pilot ~/blamingo-runs/tox-dev__tox/v1 ../experiments/blind-loop-2026-11/gap.json ../experiments/blind-loop-2026-11
bash ../experiments/blind-loop-2026-11/runs/start216.sh pilot 16.77
uv run blamingo-engine compare --run ~/blamingo-runs/tox-dev__tox/v1 --arm pilot-none --arm pilot-rule --outcome Gate
python3 -I ../experiments/blind-loop-2026-11/pilot_beside.py ~/blamingo-runs/tox-dev__tox/v1 ../experiments/blind-loop-2026-11/pilot-tasks.txt opus-working pilot-none pilot-rule
python3 -I ../experiments/zarr-lint-rule-2026-11/spend.py ~/blamingo-runs/tox-dev__tox/v1 <labels>
```

## Verify

- `draw.py proof` writes the same `heldout-tasks.txt` (30 ids) and `heldout-left-out.txt` (45) again; `draw.py pilot` the same `pilot-tasks.txt`.
- `compare --arm pilot-none --arm pilot-rule --outcome Gate` prints `8/10` and `9/10`, `attempts passed +1, permutation test p = 1.0000`.
- `spend.py <run dir> opus-working` prints `counted against the cap $24.2221`; with `pilot-none pilot-rule`, `$4.9803`.

## Contracts

| File | What |
|---|---|
| `bases.py` | per CI definition, the distinct texts over the base commits |
| `news_waivers.py` | the Validated pull requests CI exempts from the news rule, from their labels and author type |
| `known_answer.py` | the gate's known answer |
| `envfailed.py` | tox's `EnvFailed` tasks by cause |
| `draw.py` | the proof's and the pilot's task draws by seed |
| `heldout-tasks.txt`, `heldout-left-out.txt` | the proof's 30 held-out tasks, and the other 45 with their reason for `prove --leave-out` |
| `pilot-tasks.txt` | the pilot's 10 working tasks |
| `gap.json` | `gap`'s whole result |
| `pilot_beside.py` | per pilot task, the baseline's and each arm's gate fails, hidden tests and lint commands run; reported, not judged |
| `runs/stage216.sh`, `runs/start216.sh`, `runs/diskguard.sh` | the paid stages, their start and the disk guard |
| `runs/` | the logs and outputs named above |

## Known issues

- The pilot's pass condition did not fit the baseline: it assumed a task's miss would repeat, and on tox it mostly did not (section 11). A new pilot needs new labels and a condition posted first.
- `known_answer.py` passes the base commit's date to `ensure_image`, which takes it since decision 186; its stored output is from before, and it has not been run again since.
- `pilot_beside.py` finds the lint commands an attempt ran by words in its shell lines; it reports, and decides nothing.
- `tox-gap-rule` asks for tox's fragment twice, as a gate sentence and a signal sentence, and states the `news` rule as its 23-line command. The engine of issue #228 quotes the section "Changelog entries" of `docs/development.rst` once instead, and refuses this 1-round baseline (`engine/README.md`, gap).
