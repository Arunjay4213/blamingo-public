# Retro-review: merged pull requests that failed a later fix's tests (issue #266)

**On hold since 2026-11-19, 20:25 UTC: all new experiment work stopped. The run was stopped cleanly before any zarr-python case was read, so this folder holds the plan, the method, the known-answer check and a partial run, and no example case.**

| What | State |
|---|---|
| Plan and pass conditions | posted before any case was read (issue #266, comments 7020026763 and 7020283634) |
| Method | committed first (7759fd5); `retro.py`, `run.sh` |
| Known answer (MadHacks #254 and #251) | passed: read by hand, then `IntroducedHere` from the script with real test output (below) |
| zarr-python, rule and blame | done for all 62 Validated tasks: 51 bug fixes with lines to blame, 6 not bug fixes, 5 fixes that only add lines; 201 pairs, of which 179 are `OutsideWindow` and 22 inside the window |
| zarr-python, test runs | the fix's own base ran for the 13 fixes with a pair inside the window; of the 22 pairs, 1 ended (`RunDidNotEnd`, below) and 21 were not run |
| Cases read by hand on zarr-python | none |

## Purpose

Step 1 of the plan, narrowed by the orchestrator to a few hand-read cases on zarr-python, as examples.
The question: when a later bug fix came with tests, did the earlier merged pull request that wrote the lines the fix changes already fail those tests on the day it merged?
That is a review no reader of the earlier pull request had: the team's own later test, run at the earlier merge and at its parent.
No agent ran and no model was called; the stored run was only read.

The plan and its pass conditions were posted before any case was read (issue #266, comments 7020026763 and, narrowed, 7020283634), and the method was committed first (7759fd5).
Wording rule: a change "failed the team's tests"; it is never called wrong because a hidden test failed.
Whether the earlier change missed a case it set out to handle, or the requirement changed, is a hand reading of the code, stated per case.

## Run

On a Linux VM, from `engine/` in a clone, reading the stored run only (checkouts and images go to the scratch folder):

```
experiments/retro-review-2026-11/run.sh <scratch folder> <slot script>
uv run python ../experiments/retro-review-2026-11/retro.py cases ../experiments/retro-review-2026-11/zarr-developers__zarr-python.json
```

`run.sh` runs `retro.py run` on `~/blamingo-runs/zarr-developers__zarr-python/v1` inside a slot of the machine's slot script, one container at a time.
`retro.py run <run> --scratch S --out O --only N --no-containers` does the rule and the blame only.

## The method

| Step | Rule |
|---|---|
| Bug fix | a Validated task whose pull request, or the issue it closes, has a label containing `bug`, or whose title has one of the words `fix`, `fixes`, `fixed`, `fixing`, `bug`, `bugs`, `bugfix`, `regression` |
| Lines | every non-blank line the fix's gold patch (its source part, as Mine split it) removes or changes |
| Blame | `git blame -w -M --first-parent` at the fix's base commit, so each line lands on a first-parent commit of the base branch |
| Pull request | that commit is the `merge_commit_sha` of a merged pull request in the stored mine; else GitHub's `commits/<sha>/pulls`; one pair per distinct pull request |
| Window | the stored run's mine window, 2026-07-16 to 2026-11-16; an earlier pull request merged before it is `OutsideWindow` and not run |
| Test run | the engine's sealed container (no network, the config's limits), an image from that commit's own `uv.lock`, the commit with the fix's test files put in as they are after the fix, the fix's test files run; each fixed test (`validation.fixed_tests.tests`) read from pytest's JUnit report |
| Per fixed test | `Passed`; `SameFailure`, a failure with the same exception name as at the fix's own base; `CannotReach`, absent from the report, an error, a skip, or another exception |
| Usable tests | a fixed test counts only when it fails at the fix's own base by an exception other than `ImportError` or `ModuleNotFoundError`; a fix with none is `NoBaseFailure` |

The states of a pair, read at the earlier pull request's merge commit M and its first parent:

| State | Meaning |
|---|---|
| `IntroducedHere` | some usable fixed test is `SameFailure` at M, and `Passed` or `CannotReach` at the parent |
| `Predates` | every such test is `SameFailure` at the parent too; blame goes on from the parent, from the lines the earlier pull request removed in the hunks where it wrote the blamed lines, at most 3 steps |
| `NotComparable` | no usable test is `SameFailure` at M, and one at least `CannotReach` |
| `NotBrokenAtMerge` | every usable test passes at M: what the test checks broke later, through another change |

## Known answer

MadHacks fix #254 and its earlier pull request #251, read by hand first, then run before zarr-python (`known-answer-madhacks-254.json`).
By hand: #251 (https://github.com/Arunjay4213/MadHacks/pull/251, `AgentWritten`) added `sentence_key`, which calls `text.casefold()`, and used it in `CacheFile.load`, whose `except` catches only `KeyError`, `TypeError` and `ValueError`.
A cache entry whose sentence is not a string then raises `AttributeError` and stops the final reader at startup; before #251 the key was the raw sentence and no such call was made.
Greptile flagged it on #251; #254 (https://github.com/Arunjay4213/MadHacks/pull/254) merged 8 minutes later with the test `engine/tests/test_final_reader_key.py::test_a_restart_keeps_the_saved_answers_when_one_cache_entry_is_broken`.
The script gave `IntroducedHere`, with this output (load 7.3 on 8 cores):

| Commit | `[3]` | `[None]` | `[bad2]` |
|---|---|---|---|
| #251's merge `804b94f5bb` (also #254's base) | failure `AttributeError: 'int' object has no attribute 'casefold'` | failure, the same for `'NoneType'` | failure, the same for `'list'` |
| its parent `bcd613aa1c` | not run: `ImportError: cannot import name 'sentence_key' from 'engine.final_reader'` | the same | the same |

So the method finds a case read by hand to be a change that shipped a missed case, through the "cannot reach the code" branch: at the parent the code under test did not exist.
The MadHacks run went no further: the scope change dropped MadHacks.

## The partial zarr-python run

`zarr-developers__zarr-python.json` holds what ran before the stop, from 19:45 to 20:25 UTC, at a machine load of 5 to 21 on 8 cores from other agents' work.
At the 13 fixes' own bases, every usable fixed test failed by its own exception, except fix #4385, where 17 of 25 did (the other 8 are absent from that run's report, so they are not usable).
The one pair that ended, fix #4218 and #4193, is `RunDidNotEnd`: the fix's test files ran at #4193's merge for the 600 s limit and were killed at about 75%, at load 20.
It needs a run again at a lower load before it says anything.

## What this cannot see

- A fix that only adds lines has nothing to blame: 5 zarr-python fixes.
- A fix whose title and labels do not say so: 6 zarr-python Validated tasks are not bug fixes by the rule.
- A fix with no test, or one Mine or Validate rejected: only Validated tasks are read, so a fix that changed no test file is never seen.
- An earlier change merged before the window: 179 of zarr-python's 201 pairs are `OutsideWindow` and are not run.
- A change that failed the team's tests and has not been fixed by the window's end: "found so far" only.
- Blame lands on the last change of a removed line, which is not always the change that made the bug: a docstring line, a renamed variable, or a reformat (`-w` drops only whitespace) moves the blame to a change that did not touch the behaviour; `-M` follows moves inside a file, not across files.
- The fix's test files are put into an older tree, and the rest of the tests (`conftest.py`, `zarr.testing`) stay as they were then, so a test can fail or not run there for a reason that is not the code under test.
- "The same exception name" is a heuristic: an `AssertionError` at M can come from another assertion of the same test than at the fix's base.
- A fixed test can fail at the fix's base only because the fix changed what is asked (a new error message, a new name); such a test makes `IntroducedHere` for a change that met the requirement of its day, which only the hand reading separates.
- Authorship is what the pull request says: `NotStated` is "does not say", never "written by a human".

## Verify

The known answer above.
`retro.py cases` prints every route and state from the result file, and each `IntroducedHere` pair with each usable test's result at the fix's base, M and the parent.

## Contracts

`zarr-developers__zarr-python.json`: `fixes` (per Validated task: `route`, `bug_fix_reason`, `blamed` lines by commit, `base_failures`), `pairs` (fix, earlier pull request, `state`, `parent_commit`), `runs` (per fix and commit: the run's end, load, seconds, log tail, and each fixed test's result and message).
`zarr-developers__zarr-python.github.json`: the GitHub answers the rule and the blame read (labels, and pulls of a commit), so a second run reads the same.
Nothing else reads these files.

## Known issues

- On hold: 21 of zarr-python's 22 pairs inside the window were not run, and the one that ran timed out under load. To go on, run `run.sh` again; it reads the GitHub answers from the cache and runs every pair again.
- The MadHacks stored run was not run past the known answer.
- A first reading found that the fixed tests of zarr-python fix #4324 include one (`[with_key]`) that fails at the fix's base only because the fix changed the error message; such a test can make `IntroducedHere` for a change that met the requirement of its day (above). It was not run.
