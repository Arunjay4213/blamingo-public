#!/usr/bin/env bash
# before_fix.sh <engine as on main> <this worktree's engine>: runs this pull request's new tests against the engine
# code of main, to show each fails there. The test files are copied over main's; main's code is unchanged.
set -euo pipefail
before="$1"
after="$2"
for f in test_gate.py test_signals.py test_tasks.py test_overlap.py; do
  cp "$after/tests/$f" "$before/tests/$f"
done
cd "$before/tests"
run() {
  local out
  if out=$(uv run --quiet --project "$before" python -m unittest "$1" 2>&1); then
    echo "PASSES on main: $1"
  else
    echo "fails on main:  $1"
    echo "$out" | grep -E "^(AssertionError|ModuleNotFoundError|ImportError|TypeError|ValueError|AttributeError)" | head -n 1 | cut -c1-220 | sed 's/^/    /'
  fi
}
# main has no suite.py, so the test module that imports it cannot load: that is this test's failure.
run test_tasks.WholeSuiteSample.test_the_whole_suite_is_measured_at_a_seeded_sample_of_bases_not_one
# The other tests of that module need the module to load, so the new, unused file is copied for them.
cp "$after/src/blamingo_engine/suite.py" "$before/src/blamingo_engine/suite.py"
tests=(
  test_signals.LintCommands.test_every_name_of_a_gated_tool_gives_the_ci_one
  test_gate.HookChecks.test_where_pre_commit_ci_pushes_fixes_the_change_is_judged_after_them
  test_tasks.TemplateText.test_an_item_annotated_shortened_or_of_an_older_template_is_cut
  test_overlap.CallsAtOnce.test_a_file_moved_out_of_the_workspace_is_named_when_the_call_ends
  test_gate.ToxNews.test_a_name_the_bases_changelogs_rst_hook_fails_is_not_a_fragment
  test_gate.RuffBaseCheck.test_the_base_check_of_a_ruff_hook_runs_over_the_tree_so_a_dirty_base_drops_it
  test_tasks.OddPaths.test_a_non_ascii_path_is_read_from_a_diff_and_kept_by_mine
  test_tasks.OddPaths.test_a_hidden_test_path_with_brackets_wins_over_the_agents_edit
)
for t in "${tests[@]}"; do
  run "$t"
done
