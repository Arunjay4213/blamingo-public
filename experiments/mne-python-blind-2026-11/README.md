# mne-tools/mne-python for #226, step 2: mine, validate, split and the gate

**Paused on 2026-11-19 at 19:30 UTC by a direction change: Arunjay's new plan uses only sentry-python, tox, MadHacks and zarr-python, so the remaining screened repos' validation stopped. Validate was stopped cleanly with 66 of the 120 sampled tasks checked; no split was made and no agent ran.**

- Mined: 466 merged pull requests, 253 Candidates (section 3).
- Sample (decision 184): 120 Candidates drawn with seed 20261119, over 104 base commits and so 103 images of 4.4 GB each (section 4).
- Reached: 44 Validated, 14 NotRed, 6 EnvFailed, 1 NotGold, 1 MessageCannotBeStated; 54 still Candidates. The rejections made under a load above 8 were not validated again.
- Gate: `changelog` (the towncrier action's rule, with the pull request's number), `changelog-names`, `ruff-check` (its three hook entries) and `ruff-format` (section 5); its known answer holds, 21 of 21.
- Engine changes made for this repo, each with a test that failed first: the pull request number for a command check (`{pr_number}`), every entry of a ruff hook on its own `files` and `exclude`, and (PR #248, on main) a hook's paths through a file of the checkout rather than as arguments.
- No agent ran and no model was called.

## 1. Why this repo

Issue #226's screen read 49 public Python repos and ranked 12 that fit the engine (`experiments/repo-screen-2026-11/README.md`, decision 175).
mne-python came third: on 136 of 262 measured human pull requests merged from 2026-06-01 to 2026-11-18 the first CI run failed a changelog, type, lint, format or docs check that a later run passed.
Most of it is the towncrier changelog check (103), and autofix.ci pushed a style fix on 50.

## 2. The config

`engine/repos/mne-tools__mne-python.toml`, read from the repo's CI (`.github/workflows/tests.yml`, `tools/github_actions_*.sh`), `pyproject.toml`, `AGENTS.md` and `doc/development/contributing.rst`.

| Part | Here | Why |
|---|---|---|
| Python | 3.12 (`python:3.12-slim`, the digest every config uses) | CI's `minimal` kind runs 3.12; the window's bases ask for 3.11 or newer |
| Install | `-r pyproject.toml --extra hdf5 --group test` and the extra packages of CI's `pip-ft` kind and of its group `test_extra_ft`, with pytest-qt removed, resolved as of the base commit's own time (`--exclude-newer {base_date}`, decision 186) | `pip-ft` is the CI job without Qt and 3D rendering, which a container with no display cannot run; `test_extra_ft` exists only from 2026-06-19, so its packages are named; `mne-bids` is left out, because it installs `mne` from PyPI |
| openmeeg | `>=2.5.7`, the bound of the repo's own `full-no-qt` extra, not pip-ft's `>=2.6` | 2.6 was released on 2026-10-01, so the oldest base (2026-05-19) did not resolve with it; with `>=2.5.7` both the oldest and the newest base of the sample resolve (`resolve_check.py`, `runs/resolve-check.txt`). Approved by the orchestrator |
| Testing data | the MNE testing dataset of the base's `mne/datasets/config.py` (version, address, md5), unpacked at `/opt/mne_data` and made read-only, as `tools/github_actions_download.sh` fetches it; `MNE_DATA` points there | 204 of the 253 Candidates have a hidden test file that uses it (`runs/candidates.txt`) |
| Image key | `pyproject.toml`, `mne/datasets/config.py` and the base's date | one image per base commit: 4.4 GB, built in 260 to 285 s |
| Skips | `MNE_TEST_ALLOW_SKIP`, CI's own rule (`mne/conftest.py`) that a skip whose reason the pattern does not match is an error, with the pattern of CI's `minimal` kind less "testing" | a test that needs the testing dataset and does not find it fails, in Validate, Grade and an agent's run alike |
| Network | `MNE_SKIP_NETWORK_TESTS=1`, CI's switch (its `old` kind) | containers have no network |
| Left out | `--deselect` of four tests that fail at the base in any container here (section 6) | none of them is the change's |
| Test command | `python -m pytest -q -p no:cacheprovider <files>` | as every config |
| Limits | `container_memory` 8g, `container_tmp` 2g, 2 CPUs, 512 processes; `test_timeout_seconds` 600, `attempt_timeout_seconds` 1,800, `validate_timeout_seconds` 600 | the time limits are not yet set from a measurement taken at a normal load (section 6) |

### The testing data is never the fix

4 of the 253 Candidates change a dataset version in `mne/datasets/config.py` (12663, 14056, 14059, 14061).
Validate and Grade use the image of the base commit, which holds the base's version.
With the bumped version, `testing.data_path(download=False)` finds the data out of date and returns an empty path, so every test that needs the data skips with "Requires testing dataset".
That reason is not in the allowed pattern, so the skip is an error: such a GOLD run fails, and the task cannot be `Validated` by skipping.
The same holds for an agent that changes the version: its data tests fail.
Of the 4, only 14059 is in the sample.

## 3. Mine

`mine --repo mne-tools/mne-python --since 2026-06-01 --until 2026-11-18 --run-id v1` (`runs/mine.log`), 13 min 49 s, load 14.7 at the start.

| State | Pull requests |
|---|---|
| Merged in the window | 466 |
| Candidate | 253 |
| Rejected(NoTestChange) | 185 |
| Rejected(NoSourceChange) | 12 |
| Rejected(DescriptionLeaksFix) | 9 |
| Rejected(OtherBaseBranch) | 7 |

The run was mined twice with the same counts.
The first mine (02:11 UTC) read an issue reference inside the pull request template's HTML comment as the issue task 14370 closes (#1234); the engine of #237 reads the issue it does close (14335), so the run was removed and mined again at 03:21 UTC, before any task was validated.

## 4. Validate: a seeded sample of 120

By decision 184 each repo of #226 validates a seeded random sample of 120 Candidates.
`validate.sample` drew it from the 253 Candidates at 07:38:59 UTC (`run.json` `validate_sample`, `runs/sample.txt`): 120 tasks over 104 base commits.
`runs/validate.sh` runs `validate --sample 120 --seed 20261119 --jobs 1` in a slot of the machine's heavy-job script, with the load and free disk sampled every 5 minutes beside it.
One job, not two, with the orchestrator's approval: each base has its own image, images build one at a time and the next one builds while a task runs, so a second job gains little and would hold 5 images of 4.4 GB at once, above the 4 allowed.

| Run | When (UTC) | Load | What happened |
|---|---|---|---|
| 1 | 08:19 to 10:09 | 4.1 to 15.8 | 15 of 119 checked, then `OSError: Argument list too long` (`runs/validate-1-argument-list-too-long.log`), below |
| 2 | 12:40 to 19:30 (queued from 11:08) | 1.9 to 19.2 | 51 more checked, then stopped by Ctrl-C for the pause: `StoppedByUser; 51 of 105 candidates checked`, the one running task left a Candidate (`runs/validate-2-paused.log`, `runs/validate-load.txt`) |

The statement checks rejected 1 of the 120 before any image (14455, `MessageCannotBeStated`).
The 66 checked tasks of the sample (`outcomes.py`, `runs/outcomes-paused.txt`):

| State | Tasks | Cause |
|---|---|---|
| Validated | 44 | |
| Rejected(NotRed) | 14 | 13 with skipped hidden tests (3D rendering, Qt), whose remaining tests pass at the base; 1 whose new tests pass on the old code |
| Rejected(EnvFailed) | 6 | 5 `TimedOut` at the 600 s limit of a run, under load; 1 base failure of `mne/viz/_brain/tests/test_brain.py`, whose 3D fixtures error |
| Rejected(NotGold) | 1 | 14016 |
| Rejected(MessageCannotBeStated) | 1 | 14455 |
| Candidate (not checked) | 54 | the pause |

The machine rule of 03:17 UTC asks that a rejection made under a load above 8 for a reason load can cause be validated again before counts are reported; the pause came first, so the 5 `TimedOut` (and any other such rejection) were not redone, and these counts are as reached, not final.

### The crash, and its fix

The base check of a ruff hook runs over the whole tree (#234).
On mne-python, pre-commit.ci's fixes (three ruff-check entries and ruff-format) and the three check entries over about 1,500 files went into one `sh -c` string of 765 KB; Linux allows one argument at most 128 KiB, so the container did not start.
Fixed at the cause: a hook's paths are written to a file of the checkout and a runner in the image's Python starts ruff on batches of at most 100,000 bytes (PR #248, on main), and each fix and each entry is a container of its own on the same checkout.
The 15 tasks checked before the crash ran the same commands with lists that fit, so their records stand.

## 5. The merge gate

Read from the base commits' own files.

| CI on a pull request | Diff-checkable | Here |
|---|---|---|
| `check_changelog.yml`: scientific-python/action-towncrier-changelog, with `[tool.changelog-bot.towncrier_changelog]` (`verify_pr_number = true`, skip label `no-changelog-entry-needed`) | yes | check `changelog`: the action's rule, with the task's pull request number (`{pr_number}`) |
| `autofix.yml`: rename a fragment named by its type alone to the pull request's number (`rename_towncrier.py`, from 2026-09-27 the action `mne-tools/rename-towncrier`, which also takes `<type>.<count>.rst`) | yes | part of `changelog`: such a stub is renamed first, as the bot does before the check runs again |
| `check_changelog.yml`: `python tools/check_changelog_names.py`, from 2026-08-06 | yes | check `changelog-names`, over the whole tree, `base_must_pass`; at an older base the script is not there, the human change fails it, and it is dropped for that task |
| the ruff hooks of `.pre-commit-config.yaml` (three `ruff-check` entries, one `ruff-format`), run by pre-commit.ci and from 2026-07-14 by prek in autofix.ci | yes | checks `ruff-check` and `ruff-format`, each entry on its own files with its own args, with the ruff the base pins; at all 120 sampled bases the config has the three entries |
| the `ty` hook (rev pinned, v0.0.104 at the newest base) | yes, but not as CI ran it | not a check: its `additional_dependencies` (numpy, scipy, matplotlib, pandas and others) are resolved unpinned when CI runs, and the engine runs only ruff and mypy hooks; left out as tox's `type` env was |
| codespell, yamllint, rstcheck, toml-sort, zizmor, file-contents-sorter, and the local hooks sort-contributor-names and check-static-docs | yes | not checks: the engine runs only ruff and mypy hooks |
| autofix.ci: `vulture` and `tools/dev/ensure_headers.py` | yes | not checks: vulture, gitpython and numpy are installed unpinned (`pip install --upgrade`), and `ensure_headers.py` reads git, which a checkout here does not have inside it |
| `tests.yml`: the test matrix; Azure: the slow tests; Codecov | the suite yes | the hidden tests are the first outcome |
| CircleCI: the docs build | no | a docs build, never a check |

Every human change must pass each kept check or be dropped by the repo's own rule. On the 44 Validated tasks (`drops.py`, `runs/drops-paused.txt`):

| Check | Dropped for | Why |
|---|---|---|
| `changelog` | 3 (14168, 14181, 14229) | each has the label `no-changelog-entry-needed`, CI's own waiver; none is dropped without it |
| `changelog-names` | 24 | the base is from before 2026-08-06 and has no `tools/check_changelog_names.py` (`can't open file` in all 24) |
| `ruff-check`, `ruff-format` | 0 | every human change and every base passes, over all three ruff-check entries |

### The fixes CI pushes itself

mne-python's CI fixes some rules itself and pushes the fix to the pull request, so the gate judges the tree after those fixes, as the repo does.
- autofix.ci (and pre-commit.ci before 2026-07-14) runs the hooks with their `--fix` and commits the result: the engine of #234 judges a hook check after the ruff fixes where pre-commit.ci's bot has a commit in the history (decision 181), which holds at all 120 sampled bases; here each fix runs per hook entry, on its own files.
- autofix.ci renames a changelog stub to the pull request's number: the `changelog` check does the same rename first.
- autofix.ci also adds missing file headers and runs check-static-docs with `--fix`; neither is a check here.

### Rule text

`changelog` has `rule_file` `AGENTS.md` and `rule_section` "Changelog is per-PR fragment files (towncrier), not a single hand-edited file", the repo's own text for the rule, 1,599 characters at the newest base (orchestrator's decision, 2026-11-19).
It names the file `doc/changes/dev/<PR-number>.<type>.rst` or the stub `<type>.rst` that the bot renames, and every statement ends "This change is pull request #N.", so the agent is told which number to use.
The contributing guide's section "Describe your changes in the changelog" states the same rule in 3,263 characters, above the 3,000 a quote may have (decision 174, kept as frozen), so `gap` refused it; with `AGENTS.md` it writes the sentence and quotes the section (`runs/gap-sentences.txt`).
`changelog-names` has no rule file: its rule is in the same section, so `gap` states it by its one-line command, `python tools/check_changelog_names.py`, rather than quote the section twice.
The ruff-check sentence names each entry's command and files.

### The repo's own instruction files, which the agent reads with no line

mne-python has a root `AGENTS.md` and a root `CLAUDE.md`, and what an agent's session loads of them depends on the base (`instruction_files.py`, `runs/instruction-files-sample.txt`, read by the engine's rule in `engine/README.md`, section Instruction files: Claude Code 2.1.326 loads a root `CLAUDE.md` and what it imports with `@path`, and a root `AGENTS.md` only where there is no `CLAUDE.md`).

| Sample bases | Root files | The session loads | The changelog section |
|---|---|---|---|
| 90 (from 2026-07-22) | `CLAUDE.md`, which says "See @AGENTS.md for guidance on working with this repository.", and `AGENTS.md` | `CLAUDE.md`, and `AGENTS.md` through its `@AGENTS.md` | in `AGENTS.md` |
| 17 (2026-07-02 to 2026-07-22) | `CLAUDE.md` with the whole guidance | `CLAUDE.md` | in `CLAUDE.md` |
| 13 (before 2026-07-02) | none | nothing | none |

So with no line the agent already reads the repo's changelog section at 107 of the 120 sampled bases (at the newest base also its "Lint / format" commands, `make ruff`, and "at minimum run `pre-commit run --files <changed files>`"), provided the inline `@AGENTS.md` is imported.
That proviso is not observed yet: the stored runs show an import only as a line alone (MadHacks, `@AGENTS.md`, recorded as `include` from `CLAUDE.md`), and no stored attempt has an import inside a sentence; the first mne attempt's `instruction_files` will show it.
Two things follow for step 3, reported and not changed:
- `gap` would quote the same `AGENTS.md` section the agent already reads at 90 of the bases, so the changelog part of its line repeats the repo's own text.
- `fix.fix_files`, which `gap` uses, takes `CLAUDE.md` as importing `AGENTS.md` only when `@AGENTS.md` is a line alone (`IMPORTS_AGENTS_FILE`); mne's is inside a sentence, so at the newest base `gap` writes its line to both `CLAUDE.md` and `AGENTS.md`, and if the inline import holds the agent reads it twice.

### Known answer

`known_answer.py` on task 14560, the newest base, with the engine's own `gate._run_check`, each outcome fixed before the run: `runs/known-answer.txt`, 21 of 21 as expected, `KNOWN ANSWER HOLDS`.
It plants a numbered fragment, a stub by type and by type and count, a fragment of another number and of an unknown type, a credit with and without its link target, an unused import, a missing docstring and `np.float_` in `mne/` and in `examples/` (the first fails and the second passes, by the hook's entries), a badly formatted file, and an F401 ignore in `pyproject.toml` (left out, `config_paths`).
The first run (`runs/known-answer-first.txt`) failed one case: the stub `bugfix.rst` crashed the command, whose regex group for the count is empty there; fixed in the config, no expected outcome changed.
`changelog_old_base.py` runs the command's program at a base from before 2026-09-27: `bugfix.rst` passes, `bugfix.2.rst` fails, as that base's own rename does (`runs/changelog-old-base.txt`).
That run was before the path-file change and the base-date images, and it was not run again before the pause; Validate's gate records of the 44 Validated tasks ran the current code on real changes (section 5).

## 6. The agent's container

### What runs offline

The whole suite at the base of task 14560 (`runs/whole_suite.sh`, `pytest -n auto -m "not (ultraslowtest or pgtest)" mne`, 2 CPUs, a 24 GB limit to measure the peak; `runs/whole-suite-first-under-load.txt`): 5,700 passed, 4 failed, 938 skipped, 9 xfailed, in 1,150 s, a peak of 9.6 GiB and 425 processes.
That run was at a load of 35 on 8 cores (the machine rule of 03:17 UTC), so its time is not a measurement; no run at a normal load was made before the pause, so the time limits are not set from a measurement.
- The skips are what CI's `pip-ft` job also lacks: 3D rendering (pyvista, vtk), Qt, dipy, MNE-C, and the misc dataset, which CI's every kind may skip.
- The 4 failures are the four tests the config deselects, each for a cause in the container and not in the change: `test_datasets_basic` expects the data under a home folder with no `MNE_DATA` set, and a container's home is an empty tmpfs; `test_sys_info_basic` reads the CPU model from `/proc/cpuinfo`, which arm64 Linux does not have; `test_sys_info_check_other` needs a distribution `mne`, and mne is imported from the checkout; `test_shielding_factor` fails "SVD did not converge" with arm64's OpenBLAS, where CI runs on x86_64.
- 9.6 GiB is above the config's 8 GB `container_memory`, so an agent's `pytest -n auto mne` would end `OutOfMemory`; `-n 2` and targeted test files fit.
- The orchestrator's rule (2026-11-19): when the whole suite is measured at a normal load, if `pytest -n auto` still passes 8 GB, the config's `container_memory` is set to fit it where the engine allows it, or else this is recorded as a known unfairness. The engine's rule caps a repo at 8 GB, what three attempts at once can each use on the 32 GB machine (`engine/README.md`, Memory and CPU limits), so a higher limit is a change of that rule, to be stated with the measurement.

### The repo's tools in the agent's shell

`workspace --shell ContainerShell` on task 14560 (before the lint image of #243 and #248), each form run in the agent's own shell (`tool_forms.sh`, `runs/tool-forms-14560.txt`):

| Form | Here | The same version as CI |
|---|---|---|
| `ruff`, `ruff check`, `ruff format --check` | runs | yes, 0.17.5, the base's pinned rev |
| `python -m ruff`, `/opt/venv/bin/python -m ruff` | `No module named ruff` | an engine fault then, fixed since by #243 (decision 180); not checked again before the pause. #251 (decision 188) changes nothing for mne-python: it acts where a config has `lint_install_command` or no pre-commit rev pins ruff, and mne-python has neither, so its image keys and its command checks' image (the prepared one) stay |
| `codespell`, `python -m codespell_lib` | runs, 2.4.3 | yes, the base's rev v2.4.3 (from the `test` group) |
| `ty`, `python -m ty` | not found | not installed: CI runs it through prek with unpinned dependencies |
| `mypy`, `python -m mypy` | not found | the repo has moved from mypy to ty (#14036) |
| `pre-commit`, `prek`, `make ruff`, `make pre-commit` | not found | the repo's documented `make ruff` is `pre-commit run -a`, which builds its hook environments from the network, so it cannot work offline; `make` is not in the image |
| `uv run ruff` | fails: it tries to sync the project from the network | in a contributor's checkout it would work; an engine gap, reported and not worked around |
| `python tools/check_changelog_names.py`, and the `changelog` check's program | runs | they are the gate's own commands |

## 7. Statements that name a gated rule

`statement_rules.py` on the sample (`runs/statement-rules-sample.txt`): 22 of 120 statements hold a line about the changelog, ruff, pre-commit or lint.
- 3 name a changelog fragment with another number than the pull request's: 13680 (`12379.other.rst`), 14436 (`9953.bugfix.rst`) and 14447 (`14385.newfeature.rst`); the human's final file is `<the pull request's number>.<type>.rst` in each, which the `changelog` check asks for. An agent that follows the statement's file name fails the check; the statement also ends "This change is pull request #N.". They stay as they are (orchestrator, 2026-11-19).
- 2 more name the fragment or its rule (14500 with its own number, 13932 "should use the final PR number"), 1 says no entry is needed (14181), and 1 names the changelog-name check (14279).
- 9 say ruff, codespell or pre-commit passed (14100, 14163, 14164, 14211, 14377, 14447, 14455, 14526, 14534), and 3 are about the hooks themselves (14036, 14443, and the dependabot bump 14480).
The template stripping is being fixed by another agent; these are reported, and the stripping code is not changed here.
On the 44 Validated tasks (`statement_rules.py <run dir>`, `runs/statement-rules-validated.txt`): 8 of 44 (13680, 13911, 14036, 14100, 14163, 14164, 14181, 14211); of the 3 wrong fragment numbers, 13680 is among them.

## What could make an agent's attempt unfair

- The repo's own `AGENTS.md`, which the agent loads, says from 2026-11-11 to name the fragment `doc/changes/dev/<type>.rst` and let the bot rename it; the `changelog` check takes that stub, as the bot does, so following it passes.
- 3 statements name a fragment with a wrong number (section 7).
- 3D and Qt tests skip in the image, so a task whose hidden tests are only those is `NotRed` and is not kept; a kept task's other hidden tests can still include some that skip.
- An agent's `pytest -n auto mne` goes over the 8 GB limit (section 6).
- `uv run`, `make` and `pre-commit` do not work offline, though the repo's docs name `make ruff`.

## Run

On a Linux VM, from this branch's `engine/` folder, with `export PATH=$HOME/.local/bin:$PATH`; logs in `~/blamingo-runs/mne226/`, copies in `runs/`.

```
uv run blamingo-engine mine --repo mne-tools/mne-python --since 2026-06-01 --until 2026-11-18 --run-id v1
uv run python ../experiments/mne-python-blind-2026-11/candidates.py ~/blamingo-runs/mne-tools__mne-python/v1
uv run python ../experiments/mne-python-blind-2026-11/resolve_check.py ~/blamingo-runs/mne-tools__mne-python/v1 <scratch>
bash ../experiments/mne-python-blind-2026-11/runs/validate.sh validate   # in tmux; through the slot script
python3 -I ../experiments/mne-python-blind-2026-11/outcomes.py ~/blamingo-runs/mne-tools__mne-python/v1
python3 -I ../experiments/mne-python-blind-2026-11/statement_rules.py ~/blamingo-runs/mne-tools__mne-python/v1 sample
python3 -I ../experiments/mne-python-blind-2026-11/drops.py ~/blamingo-runs/mne-tools__mne-python/v1
uv run python ../experiments/mne-python-blind-2026-11/known_answer.py ~/blamingo-runs/mne-tools__mne-python/v1 14560
uv run python ../experiments/mne-python-blind-2026-11/changelog_old_base.py <mirror> e4cb5abf1fa491b3794781cbf36302b41e04f397 <scratch>
uv run python ../experiments/mne-python-blind-2026-11/hook_entries.py <run dir> ...
```

## Verify

- `known_answer.py` prints `KNOWN ANSWER HOLDS` with 21 lines `as expected`.
- `changelog_old_base.py` prints `KNOWN ANSWER HOLDS`.
- `hook_entries.py` on the stored zarr-python, tox and cloud-custodian runs prints one ruff-check and one ruff-format entry with no patterns at every Validated base (`runs/hook-entries-stored.txt`), so the entry change runs the commands they ran.

## Contracts

| File | What |
|---|---|
| `candidates.py` | per Candidate: its image, whether a hidden test uses the testing dataset, dataset bumps, Python files outside `mne/` and `tools/` |
| `resolve_check.py` | whether the install resolves at the sample's oldest and newest base |
| `known_answer.py`, `changelog_old_base.py` | the gate's known answers |
| `hook_entries.py` | per stored run, the ruff hook entries of every Validated base |
| `tool_forms.sh` | the repo's tool forms in an agent's shell |
| `file_list_in_container.py` | the path file of a hook in a real container |
| `outcomes.py`, `drops.py`, `statement_rules.py` | the sample's outcomes, the gate's drops with labels, the statements that name a gated rule |
| `runs/validate.sh`, `runs/whole_suite.sh`, `runs/remine.sh` | Validate in a slot, the whole suite, the second mine |
| `runs/` | logs and outputs named above |

## Known issues

- Paused (2026-11-19, direction change): 54 of the sample are not validated, the load-hit rejections are not redone, and the split, the whole-suite time at a normal load, the known answer on the current code and the tool forms in the current lint image were not done.
- With no line the agent already reads the repo's changelog section at 107 of 120 bases, if Claude Code imports the `@AGENTS.md` inside `CLAUDE.md`'s sentence, which no stored attempt shows yet; `gap` would write its line to both files there (section 5).
- CI's waiver for the label `no-changelog-entry-needed` is not modelled; such a human change fails `changelog`, which is then dropped for its task.
