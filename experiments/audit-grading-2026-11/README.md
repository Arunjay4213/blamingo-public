# The audit's grading and gate faults, part 4 (issue #234)

The read-only audit of 2026-11-19 found seven faults in what the agent's container and statement give the agent before the gate judges it.
This folder holds the proof of each fix that needs real containers or stored data.
No agent ran and no model was called; stored runs were only read, and every regrade ran on a scratch copy.
The re-judgment of #190 is the second step of #234, in a pull request of its own after the first: Step 2 below.

## Purpose

For each item: the finding, the engine test that failed before the fix, the fix, and what it changes in stored data.

## Items

| Item | Finding | Test that failed on main | Fix |
|---|---|---|---|
| 1 | The lint image removed `ruff` and `mypy` from `/opt/venv` and linked the bare names only, so `/opt/venv/bin/python -m mypy` said `No module named mypy` (35 of 36 such zarr-python calls) | `test_signals.LintCommands.test_every_name_of_a_gated_tool_gives_the_ci_one` | every name gives the CI tool: the pinned ruff in every environment, `python -m mypy` handed to CI's mypy, `uv run` with no network, `just` at the Justfile's pin (decision 180) |
| 2 | `--fix` became `--no-fix`, so a finding pre-commit.ci fixes itself failed the gate | `test_gate.HookChecks.test_where_pre_commit_ci_pushes_fixes_the_change_is_judged_after_them` | where pre-commit.ci runs and `autofix_prs` is not off, the change is judged after the hooks' own fixes (decision 181) |
| 3 | A template item was cut only word for word, and only from the base's template | `test_tasks.TemplateText.test_an_item_annotated_shortened_or_of_an_older_template_is_cut` | every template version in the base's history, and an item that is the template's in substance (decision 181) |
| 4 | The whole suite was claimed clean from one base, and a file an agent moved to `/tmp` vanished with nothing said | `test_tasks.WholeSuiteSample.test_the_whole_suite_is_measured_at_a_seeded_sample_of_bases_not_one`, `test_overlap.CallsAtOnce.test_a_file_moved_out_of_the_workspace_is_named_when_the_call_ends` | `suite` measures the whole suite at a seeded sample of bases; the shell names every repository file a call left gone (decision 181) |
| 5 | tox's `news` accepted names its own `changelogs-rst` hook rejects | `test_gate.ToxNews.test_a_name_the_bases_changelogs_rst_hook_fails_is_not_a_fragment` | a fragment a `language: fail` hook of the base fails is not valid (decision 181) |
| 6 | A ruff hook's base check ran on no file, so `BaseFails` could not trigger | `test_gate.RuffBaseCheck.test_the_base_check_of_a_ruff_hook_runs_over_the_tree_so_a_dirty_base_drops_it` | the base check runs the hook over every file of its types in the tree (decision 181) |
| 7 | A quoted path (`docs/über.rst`) made the gate say "diff did not apply" and Mine drop the file; a hidden test path with `[ ]` was read as a pattern | `test_tasks.OddPaths.test_a_non_ascii_path_is_read_from_a_diff_and_kept_by_mine`, `test_tasks.OddPaths.test_a_hidden_test_path_with_brackets_wins_over_the_agents_edit` | quoted paths are read back everywhere a diff is read, and Mine lists paths with `-z`; `git apply --exclude` escapes `[`, `*`, `?`, and pathspecs are `:(literal)` |

`before_fix.sh` runs each of these tests against main's engine code with this pull request's test files; `before-fix.txt` is its output: all 9 fail there, each on its assertion but two, which fail on what main lacks: the suite test on the module `suite`, the bot-fix test on `hooks.pre_commit_ci_runs`.

## Item 1: every name of a gated tool, in real workspaces

`lint_forms.sh` builds the sealed `ContainerShell` workspace of a task with the engine on a scratch copy and runs each form through the agent's own shell.
`lint-forms-zarr-4616.txt` and `lint-forms-tox-4449.txt` are the outputs.

| Form | zarr-python 4616 | tox 4449 |
|---|---|---|
| `ruff --version`, `python -m ruff --version`, `/opt/venv/bin/python -m ruff --version`, `uv run ruff --version` | `ruff 0.17.3`, the base's pin, every time | `ruff 0.17.4`, the base's frozen pin, every time |
| `mypy --version`, `python -m mypy --version`, `/opt/venv/bin/python -m mypy --version`, `uv run mypy --version`, `uv run --frozen mypy --version`, `uv run python -m mypy --version` | `mypy 2.4.1 (compiled: yes)` every time | not found: tox gates no mypy, and its `type` group needs Python 3.15 at this base |
| `just typecheck`, `uv run --frozen mypy`, `/opt/venv/bin/python -m mypy`, `python -m mypy` | `Success: no issues found in 212 source files` every time | no Justfile |
| `tox -e fix`, `python -m tox -e fix` | not tox | `could not find python interpreter with spec(s): 3.15`: the repo's own hook environments need Python 3.15 and the network |

Before the fix the same zarr-python image gave `No module named mypy` for both `python -m mypy` forms, and the prepared environment's own mypy, with the test extras, reported 4 errors CI does not.

## Item 2: the bot's fixes

`bot_fix_bases.py`: pre-commit.ci pushes fixes at 83 of 83 Validated tox bases (38 with a `ci:` section, the other 45 known from the bot's commits in the history) and at 0 of 60 zarr-python bases (`autofix_prs: false`), so zarr-python's gate is unchanged and keeps its name `1518be4489018fcd`.

The regrade of tox's stored attempts with the new gate `c5d935ce34f776b4` (items 2, 5 and 6 together), on a scratch copy, in a machine slot from 07:13 to 07:28 UTC at a load of 7.0 falling to 4.2, `gate --jobs 2` (`regrade-tox.txt`; `regrade_diff.py` against the stored run, `regrade-tox-diff.txt`):

| Label | Gate passed, stored | Regraded |
|---|---|---|
| `opus-working` | 78 of 94 | 82 of 94 |
| `pilot-none` | 8 of 10 | 8 of 10 |
| `pilot-rule` | 9 of 10 | 9 of 10 |

- 9 attempts changed, all by pre-commit.ci's fixes (item 2): 4 `opus-working` attempts now pass (4213, 4269, 4279, 4404), and 5 attempts (4049, 4120 twice, 4267, 4289) that failed both ruff hooks now fail only `ruff-check`, with a finding no fix removes. This is the audit's count: 4 of the baseline attempts that failed a ruff check are clean after the bot's fixes.
- The news rule of item 5 changed no stored result, as the audit found (no stored fragment has a name the old hook rejects), and the base check of item 6 dropped no check: the base passes both ruff hooks over the whole tree at all 169 tasks.
- The stored run itself was not written; its gate records stay those of `d337d6bbc073074b`.

## Item 3: statements that still name a gated rule

`gated_rule_lines.py` lists, per Validated statement, each line that names a rule the repo's gate checks (the release note, or a lint or type tool), on the stored statements and on a scratch copy brought to the new rule by `recheck`.

| Repo | Statements before | After the fix | Lines after |
|---|---|---|---|
| zarr-python | 20 of 62 | 20 of 62 | 30, all from the pull request body |
| tox | 51 of 169 | 38 of 169 | 58 from the body, 4 from the issue |
| cloud-custodian | 34 of 165 | 34 of 165, no template at any base, so listed from the stored statements | 34 |

What is left is the author's own prose, which the rule keeps by design: "`ruff check` and `ruff format --check` clean", "The full test suite passes locally, and so does mypy", "The news fragment is `docs/changelog/4144.bugfix.rst`".
The lists are `gated-zarr-python.txt`, `gated-tox.txt` and `gated-cloud-custodian.txt`.
A statement that names a gated rule tells the agent the rule the gate then measures, in both arms of a comparison alike; a proof of a line that states that rule can only show less there.

## Item 4: the whole suite at many bases

The rule: a repo config's claim that the whole suite is clean holds only as `suite` measures it, at a seeded random sample of 10 Validated bases (`suite.SAMPLE`, `suite.SEED` 20261119), run in a machine slot, and a test that fails there with no change is the setup's until shown otherwise.
A first run on tox at a load of 30 to 46 on 8 cores was stopped by the slot rule after 6 bases and is not counted, since a load that high can make a test fail on time.

tox, measured in a slot on 2026-11-19 from 06:54 to 07:13 UTC (load 10.9 at the start, 7.0 at the end), `suite --pytest-args "-n 2"` (`suite-tox.txt`, `suite-tox.json`): the whole suite is clean at 5 of the 10 bases, so the config's claim of a clean suite holds at half of them.

| Bases | What fails with no change |
|---|---|
| 4303, 4319, 4328 | 4 tests: `test_show_config_exception` and 3 of `test_virtualenv_api` |
| 3992, 4020 (the 2 oldest sampled bases) | 3 tests of `test_package_cmd_builder` (`test_build_wheel_external`, `test_build_wheel_external_runs_once`, `test_run_installpkg_targz`) |
| 4161, 4185, 4276, 4366, 4402 | none |

At load 7 to 11 the suite ran 83 to 125 s per base, far from the 600 s limit, so no failure here is a time limit's.
They are the audit's names (`tox_whole_suite.py`: whole-suite runs of 6 attempts at 4 tasks saw `test_show_config_exception` and the `test_virtualenv_api` tests), so an agent at those bases saw failures that were not of its change.
Issue #245 showed the cause of the first group and fixed it: the image resolved every base's dependencies at one date (`--exclude-newer 2026-11-18`); with each base's own date the suite is clean at 8 of 10, and the second group is tests that install `build` from the network (`experiments/dependency-date-2026-11/README.md`, decision 186).

For a file an agent moves out of the workspace, the simplest robust rule is to say so at once: the shell lists the workspace's files before the agent starts and, after each call, names those the call left gone.
A `/tmp` kept between calls would remove the trap too, but it needs a host folder with no size limit, and zarr-python's benchmarks once wrote gigabytes there.

## Step 2: #190 judged again (decisions 182 and 190)

The rule, the same for both arms, reads no outcome (issue #256): a Graded attempt is set aside when its shell said a tool of a check that applies to its task is missing (`No module named mypy` or `ruff`) and never ran it (`gate.met_trap`), whatever its gate then said.
The rule of decision 182 set aside only such attempts whose gate failed on those checks alone, so a fix arm that met the trap more often lost only its fails: with no effect that was `Accepted` in 6.1% of runs against 0.9% as run (the fresh review's `v_set_aside.py`).
A set-aside attempt has no gate result for the judgment, so its cell is matched in neither arm.
`told_missing.py` counts it per label; `rejudge_190.sh` judges #190 with and without it (`rejudge-190.txt`, `rejudge-190-prove.json`, on a scratch copy of the stored run, re-run on 2026-11-19 for #256).
The corrected judgment is written to `prove-unplanned.json`, never to `prove.json`.

| Label | Gate passed, as stored | Set aside (of them passed) | Gate passed of the rest |
|---|---|---|---|
| zarr-python `lint-none` (#190 proof) | 18 of 42 | 13 (3) | 15 of 29 |
| zarr-python `lint-rule` (#190 proof) | 41 of 42 | 0 | 41 of 42 |
| zarr-python `lint2-pilot-none` (#190 pilot) | 24 of 40 | 14 (6) | 18 of 26 |
| zarr-python `lint2-pilot-rule` (#190 pilot) | 39 of 39 | 0 | 39 of 39 |
| tox `opus-working` | 78 of 94 | 4 (0), all `python -m ruff` | 78 of 90 |
| tox `pilot-none` | 8 of 10 | 1 (1) | 7 of 9 |
| tox `pilot-rule` | 9 of 10 | 0 | 9 of 10 |

| Judgment | Verdict | Figures |
|---|---|---|
| #190 proof, as run | `Accepted (PassRateHigherCostNotHigher)`, on a plan stated at judging | 41 of 42 against 18 of 42, gap +23, p < 0.0001 |
| #190 proof, set-aside | `Inconclusive (TooFewTasks)` | 18 tasks and 29 of 42 cells judged, 20 tasks and 90% needed; on them 28 against 15, gap +13, p = 0.0002, 12 tasks up and 0 down, not judged |
| #190 pilot, its own condition, set-aside (`pilot_aside.py`) | holds | 25 of 25 against 17 of 25, gap +8, p = 0.0078 |

The site (`site/src/data/measured/`, decision 189) shows decision 182's figures and is not changed here, because `site/` is another session's folder.

## Run

On a Linux VM, from `engine/`, with `export PATH=$HOME/.local/bin:$PATH`, on scratch copies made by `cp` of a stored run's `tasks/`, `run.json` and `mirror.git`.
Since 2026-11-19 03:17 UTC every heavy command (`recheck`, `suite`, `gate`, an image build, the whole unit suite) runs through the orchestrator's slot script, at most two on the machine at once, with the load recorded:

```
bash ../experiments/audit-grading-2026-11/lint_forms.sh <runs copy> zarr-developers__zarr-python-4616 /var/tmp/ws-zarr
bash ../experiments/audit-grading-2026-11/lint_forms.sh <runs copy> tox-dev__tox-4449 /var/tmp/ws-tox
uv run python ../experiments/audit-grading-2026-11/bot_fix_bases.py ~/blamingo-runs/tox-dev__tox/v1
BLAMINGO_RUNS=<runs copy> uv run blamingo-engine recheck --run <runs copy>/tox-dev__tox/v1
python3 -I ../experiments/audit-grading-2026-11/gated_rule_lines.py <runs copy>/tox-dev__tox/v1 tox-dev/tox
BLAMINGO_RUNS=<runs copy> uv run blamingo-engine suite --run <runs copy>/tox-dev__tox/v1 --pytest-args "-n 2"
BLAMINGO_RUNS=<runs copy> uv run blamingo-engine gate --run <runs copy>/tox-dev__tox/v1 --label opus-working --label pilot-none --label pilot-rule
bash ../experiments/audit-grading-2026-11/before_fix.sh <engine of main> .
bash ../experiments/audit-grading-2026-11/rejudge_190.sh <runs copy> > ../experiments/audit-grading-2026-11/rejudge-190.txt
uv run python ../experiments/audit-grading-2026-11/told_missing.py <runs copy>/zarr-developers__zarr-python/v1 lint-none lint-rule lint2-pilot-none lint2-pilot-rule
uv run python ../experiments/audit-grading-2026-11/pilot_aside.py <runs copy>/zarr-developers__zarr-python/v1 lint2-pilot-none lint2-pilot-rule 2 ../experiments/zarr-lint-rule-2026-11/pilot-tasks.txt
```

## Verify

- `before_fix.sh` prints `fails on main:` for all 9 tests.
- `lint_forms.sh` on zarr-python 4616 prints `ruff 0.17.3` and `mypy 2.4.1` for every form and `Success: no issues found in 212 source files` for `just typecheck` and both `python -m mypy` forms.

## Contracts

| File | What it is |
|---|---|
| `lint_forms.sh`, `lint-forms-*.txt` | item 1's forms in real workspaces |
| `bot_fix_bases.py` | item 2's count of bases where pre-commit.ci pushes fixes |
| `gated_rule_lines.py`, `gated-*.txt` | item 3's lists |
| `before_fix.sh`, `before-fix.txt` | the new tests against main's code |
| `told_missing.py` | per label, the attempts the set-aside rule takes out |
| `rejudge_190.sh` | #190's proof by `prove --no-run`, as run and with the set-aside, on a scratch copy; writes `rejudge-190.txt` and copies `rejudge-190-prove.json` |
| `pilot_aside.py` | #190's pilot as judged and with the set-aside |
| `suite-tox.txt`, `suite-tox.json` | item 4's whole suite on tox at 10 seeded bases |
| `regrade-tox.txt`, `regrade_diff.py`, `regrade-tox-diff.txt` | items 2, 5 and 6 on tox's stored attempts, and the change against the stored gate |
| `checkout_forms.sh`, `checkout-forms.txt` | the follow-up's forms in real workspaces |
| `rejudge-190.txt`, `rejudge-190-prove.json` | `prove --no-run` on #190 without and with `--set-aside ToolToldMissing`, and the second's record (its `prove-unplanned.json`) |
| `hooks_old_vs_new.py`, `tox_fail_hooks.py`, `hooks_226.py`, `template_left_all.py`, `template_rule_change.py`, `hand_on_in_image.py` and their `.txt` | the follow-up of issue #255 (below) |

## Known issues

- The stored tox run's gate records are of the gate before this change (`d337d6bbc073074b`, now `c5d935ce34f776b4`), so a later `gap` or `prove` on tox needs `gate` on the stored run first, which writes its task files.
- tox's whole suite fails with no change at 2 of 10 sampled bases since issue #245 (item 4).

## Follow-up: the project's own commands and `uv run pytest`

Two side findings of item 1, fixed in the lint layer (decision 183), each with a test that failed on main (`test_signals.LintCommands.test_the_projects_own_commands_and_uv_run_pytest_work_as_in_a_checkout`, `test_signals.LintCommands.test_a_console_script_runs_its_entry_point_from_the_checkout`), and run in real workspaces in a slot (`checkout_forms.sh`, `checkout-forms.txt`, load 4.2 to 2.9):

| Form | Before | After |
|---|---|---|
| tox 4449: `tox --version`, `/opt/venv/bin/tox --version` | `tox: command not found` (`lint-forms-tox-4449.txt`), and `/opt/venv/bin/tox: No such file or directory` in stored attempts: 12 of 114 were told one or the other | `4.99.0 from /var/tmp/.../src/tox/__init__.py`, the checkout's tox |
| zarr-python 4616: `uv run pytest tests/test_cli` | ran `/opt/lint`'s pytest, without typer: `2 skipped`, as `/opt/lint/bin/python -m pytest` still gives | `37 passed` |
| zarr-python 4616: `zarr --help` | not found | the CLI's usage |
| zarr-python 4616: `uv run --frozen mypy` | `Success: no issues found in 212 source files` | the same: CI's environment is unchanged |

The whole unit suite in the same slot: `Ran 453 tests`, `OK`, at a load of 2.9.

## Follow-up: what the fresh review left, items F to I (issue #255, decision 194)

The review of 2026-11-19 (issue comment 7016362777) found the pre-commit config still read with line patterns, only mypy and ruff handed on in the lint image, template items kept with their box taken out, and two file name cases.
Each fix has a test that failed on `main` (`engine/README.md`, Verify step 101); these are the checks on the stored runs, all read only:

| Script | What it shows | Output |
|---|---|---|
| `hooks_old_vs_new.py <clone> <run dirs>` | main's line reading against the YAML reading, on the distinct configs of each stored run's Validated bases: the same commands, fixes, bot setting and stated entries on 103 of 104; the other is sentry-python `v3` base `8a4062bb42`, whose bare `args: [--fix]` main dropped | `hooks-old-vs-new.txt` |
| `tox_fail_hooks.py <tox run>` | all 70 tox bases with the `changelogs-rst` hook write its `files` and `exclude` on one line, so the news check's reading is YAML's there; 99 have no such hook | `tox-fail-hooks.txt` |
| `hooks_226.py` | the hooks and the lint tools the CI workflows of #226's five repos name at their mirrors' heads | `hooks-226.txt` |
| `template_left_all.py <run dirs>` | per stored run, the boxed checklist lines the template rule keeps and those that name a gated rule, before and after the change; the same 6 lines name one after it as before (tox 4397's three, in the author's own words with the author's results; zarr-python 4330's and 4332's "Update the (existing) unreleased changelog entry", in no template version; cloud-custodian 11116's and moto 10348's, with no template at the base). xarray's run was being validated by another job meanwhile, 83 then 89 Validated | `template-left-before.txt`, `template-left-after.txt` |
| `template_rule_change.py <clone> <run dirs>` | the statements main's rule and the new one clean differently: 2 of xarray's 90 Validated (11477 and 11569, each `- Tests added` and its `whats-new.rst` item with the boxes taken out), none of the 11 other stored runs | `template-rule-change.txt` |
| `hand_on_in_image.py <lint image> <tool>` | the line `hooks._hand_on` adds, run in a throwaway container of a real sentry-python lint image (no network), then the tool by its name and by `python -m`: `python -m tox` said `No module named tox` before and runs CI's tox after; `coverage` was the tests' 7.11.0 and is CI's 7.14.1 by its name, by `python -m` and by its path; run outside the slot script on the orchestrator's one-off instruction, load 5.8 | `hand-on-in-image.txt` |

Run from `engine/` with `uv run python ../experiments/audit-grading-2026-11/<script>`, except `hooks_226.py`, which needs only `python3 -I`.
