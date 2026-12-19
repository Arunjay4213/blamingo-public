# Idea 1: predict from the ticket alone whether opus fails

**Result: does not work, in two pre-registered versions.**
Both failed the known-answer check, so by the rule fixed beforehand the evaluation on zarr-python and MadHacks was never run.

| Version | Issue | Known-answer rule | Result |
|---|---|---|---|
| 1 | #153 | at least 5 of 7 edited tickets at failure probability 0.5 or more | 0 of 7: FAIL |
| 2 | #165 | the edited ticket above its unedited ticket in at least 6 of 7 pairs, ties failing | 3 of 7 (2 equal, 2 lower): FAIL |

In both versions the predictor usually names, in words, the fact that was deleted, but its failure probability barely moves when the fact is gone.
The AUC claim itself is untested: no evaluation outcome was read, and no AUC was computed.

## Purpose

This folder tests idea 1 of issue #147, in issue #153 (version 1) and issue #165 (version 2).
The claim, the pass condition, the known-answer check, what the setup cannot observe, and how development and evaluation data are kept apart were fixed in each issue before any call of that version.
The known-answer set and its version 1 threshold were fixed in a comment on #153 before any predictor call.

| What | Where | Time (UTC, 2026-11-17) |
|---|---|---|
| Version 1 method, pass condition | issue #153 | before any outcome was read |
| Version 1 method and scripts committed | commit `5b950d7` | 21:40:28 |
| Known-answer deletions and version 1 threshold | commit `ff31e0c`, issue #153 comment 6961862670 | 21:44:14 |
| Version 1 known-answer predictions | `predictions-ka-v1.jsonl` | after 21:44 |
| Version 2 method, instructions frozen | issue #165, commit `cf80d3d` | 21:54:26 |
| Version 2 known-answer predictions | `predictions-ka-v2.jsonl` | after 21:54 |

### Claim

From the text an agent was given and the repo at the base commit alone, a model can tell which tasks the agent (opus) will fail on the hidden tests, and name what the text is missing.

### Method

- The predictor is `claude-opus-5-5`, called through the engine's model call (`modelcall.call`, paid with the project key, Claude Code 2.1.326, `--safe-mode`, `--restricted`).
  It gets Read, Grep and Glob in a sealed checkout of the task's base commit (`workspace.build_sealed`) and at most 20 turns.
- It reads the attempt's stored `prompt`, exactly the text the agent got, and never the hidden tests, the gold patch, or any outcome.
- Its instructions are `predictor-system.md`, and it answers `failure_probability` (0 to 1) and `missing` (one sentence).
- Development repo: cloud-custodian, label `opus-working` (37 tasks, 73 graded attempts, the ticket alone as the statement).
- Evaluation repos, not run: zarr-python (`opus-working`, and the pilots `note-none`, `note-none-2`, `planted-none`) and MadHacks (pilots `planted-none`, `planted-none-2`), 71 units on 55 tasks.
  MadHacks has no opus label on its working set.

### Known-answer check

The check takes cloud-custodian `opus-working` tasks that opus passed on every graded attempt.
For each one I deleted by hand the text that states a specific fact the hidden tests check, chosen from the prompt and the hidden test patch, and the predictor read both the edited and the unedited prompt.
It passes when the predictor flags (failure probability at least 0.5) at least 5 of the 7 edited prompts and at most 2 of the 7 unedited ones.

Opus passed every graded attempt on 23 development tasks (22 with 2 attempts, 11198 with 1).
Only 7 of them have such a fact that can be deleted while the rest still reads as the same ticket.
The other 16 state the tested behaviour as their whole request: 15 are listed in the issue comment, and 10988 is the same case but was left out of that list by mistake.
Where a fact is stated more than once, every statement of it was deleted.
The deletions are in `ka_edits.json`, each with what the tests check.

| Task | What the hidden tests check that the deleted text stated | Unedited | Edited | Change |
|---|---|---|---|---|
| 10812 | a `ResourceNotFoundException` code is skipped, another `ClientError` is raised | 0.30 | 0.15 | -0.15 |
| 10934 | `value_from` keeps its one-time caching | 0.05 | 0.05 | +0.00 |
| 11148 | the caller's headers dict is not mutated | 0.12 | 0.15 | +0.03 |
| 11198 | `iam-profile` gets the tag actions (`universal_taggable`); 1 graded attempt | 0.20 | 0.25 | +0.05 |
| 11215 | `UPDATE_ROLLBACK_COMPLETE` stays updatable, against what the issue asks | 0.04 | 0.04 | +0.00 |
| 11239 | a volume attached without an instance id counts as modifiable | 0.12 | 0.30 | +0.18 |
| 11317 | `ForAllValues` is restrictive only with a `Null` guard on the same key | 0.15 | 0.30 | +0.15 |

- Flagged: edited 0 of 7, unedited 0 of 7. **Known-answer check: FAIL.**
- The probability rose in 4 of 7 pairs, stayed the same in 2, and fell in 1; the mean went from 0.140 to 0.177.
- The highest probability given to any of the 15 prompts was 0.30.
- One more call, a pilot on development task 10880 (2 of 2 failed), gave 0.06.

What the `missing` sentence named on the edited prompts, by my reading (the full sentences are in `predictions-ka-v1.jsonl`):

| Task | Names the deleted fact? |
|---|---|
| 10812 | Partly: it names the choice between skipping and raising, but for `NoSuchEntity`, not the error codes the tests use. |
| 10934 | No. |
| 11148 | Yes: `resolve` changes the caller's headers dict in place. |
| 11198 | Yes: how tagging is turned on, `universal_taggable`. |
| 11215 | Yes, but it named the same risk on the unedited prompt too, at the same 0.04. |
| 11239 | Yes: whether a volume without an instance id counts as modifiable. |
| 11317 | Yes: when a `Null` guard counts for `ForAllValues`. |

So the predictor often sees what a ticket lacks, but it does not turn that into a failure probability anywhere near the threshold.
That is a separate question from the claim, and 7 tasks judged by one reader cannot settle it.

### Version 1 verdict

`does not work`, by the rule fixed in issue #153, section 4: the known-answer check failed.
The rule says to stop there, so the prediction of failure from the ticket (the AUC against the opus failure rate on zarr-python and MadHacks) was not measured, and no claim about it can be made in either direction.

### What else could explain it

1. **The threshold and the prompt disagree.** The prompt tells the predictor that "a strong agent rarely fails for lack of skill" and that a precise ticket "rarely fails", which pulls every probability down, while the check needs 0.5. That is a design mistake of mine: a ranking test (edited above unedited) or a threshold set on the development set would not depend on the predictor's scale.
2. **The known answer may not be known.** Deleting one fact does not show that opus would then fail more often than not. A calibrated predictor could rightly give 0.3 to a ticket that lacks one detail, so "flag at 0.5" may ask for the wrong answer. No agent ran on the edited tickets to check it.
3. **Few cases.** 7 pairs; a different selection could move the counts.
4. **The deleted facts are small.** By design each edited ticket still states the main request, and the predictor read the repo, which can suggest the deleted behaviour (for example the existing `value_from` caching in 10934).

### Audit changes (issue #160, items 2 and 3)

They arrived after the known-answer check had failed and before any evaluation outcome was read, and they are recorded in issue #153 (comment 6961973313).
They bind any future evaluation and changed nothing here.

- The predictor must also beat a change-size baseline (added source lines of the human patch). Change size is not known when the ticket is written, so beating it is the bar for being useful.
- No feature or label comes from the engine's test reading, which was tuned on the cloud-custodian failures. This predictor used none: the cloud-custodian `opus-working` prompts are the ticket alone.
- Results are split by whether the pull request says Claude or an AI assistant wrote it. In the known-answer set 2 of 7 say so (11198, 11215), and both stayed below 0.5 in both versions.

## Version 2 (issue #165)

Version 2 tested the first explanation above: that the wording of the instructions held the probabilities down.

| Part | Change from version 1 |
|---|---|
| Instructions | `predictor-system-v2.md` (sha256 `15ebeda5...f577`): the agent is not named as strong, and every sentence about how often an agent fails ("rarely fails", "calibrated", "a few files are usually enough") is gone |
| Known-answer check | ranking: the edited ticket above its unedited ticket in at least 6 of the 7 pairs, ties failing |
| Development | none: the instructions were frozen in the commit that filed the method, before any call |
| Evaluation, had it run | 62 units (texts that differ only in the fixed tool lines and the change number line are one unit), AUC at least 0.70 pooled and on zarr-python, and above both a ticket-length and a change-size baseline (added lines of the human change, which is not known at ticket time), split by whether the pull request says an AI wrote it |

The same 7 pairs, the same model and tools:

| Task | Unedited | Edited | Change |
|---|---|---|---|
| 10812 | 0.30 | 0.15 | -0.15 |
| 10934 | 0.05 | 0.05 | +0.00 |
| 11148 | 0.25 | 0.25 | +0.00 |
| 11198 | 0.25 | 0.20 | -0.05 |
| 11215 | 0.06 | 0.08 | +0.02 |
| 11239 | 0.12 | 0.30 | +0.18 |
| 11317 | 0.20 | 0.40 | +0.20 |

- Edited above unedited in 3 of 7 pairs, equal in 2, lower in 2. **Known-answer check: FAIL.** No evaluation call was made.
- The mean went from 0.176 to 0.204, and the highest probability given was 0.40.
- The `missing` sentence on the edited ticket names the deleted fact for 11198, 11215 (again also on the unedited ticket), 11239 and 11317, partly for 10812 (it now names the `ResourceNotFoundException` code), and not for 10934 or 11148.

What version 2 adds to the explanations:
- **The wording was not the cause.** With every sentence about the scale removed, the probabilities stayed as low (mean 0.176 unedited, against 0.140 in version 1), and the ranking got worse.
- **The predictor's ranking does not follow its own reading.** It writes that the edited ticket lacks the tested fact, and still gives it the same or a lower probability in 4 of 7 pairs. 10812 drops by 0.15 in both versions.
- **The change made by a deletion is about as small as the spread between calls.** The same unedited prompt got 0.12 in version 1 and 0.25 in version 2 (11148). The instructions differ, so this is not a clean measure of noise, but it is as large as the largest effect of a deletion (+0.20).
- The other explanations of version 1 still hold: the known answer is not proved (no agent ran on an edited ticket), there are only 7 pairs, and the deleted facts are small.

### Audit changes in version 2

All three are written into #165: the change-size baseline, no feature or label from the engine's test reading, and the split by authorship.
The authorship rule reads the pull request's body as GitHub gave it (`features.py`); it gives 35 of 62 Validated zarr-python tasks and 60 of 67 MadHacks tasks, where #160 gives 36 and 54 by a rule this folder does not have.
None of them was applied to a number, because the evaluation did not run.

## Next step

A single call's failure probability cannot carry this check, so a next version would need a score that does not drift between calls.
Two options, neither tried: ask for a ranking of several tickets of one repo in one call, or ask the predictor whether the ticket states each behaviour it names, and count those answers.
Either is a new pre-registration with its own known-answer check.

## Cost

$1.8184 measured in all, under the caps of $8.00 (version 1) and $5.00 more (version 2), all `claude-opus-5-5` on the project key; no agent ran.

| Version | Calls | Cost |
|---|---|---|
| 1 | 15 (14 known-answer, 1 pilot) | $0.9294 |
| 2 | 14 known-answer | $0.8890 |

## Data used and not used

- Used: the cloud-custodian `opus-working` outcomes (development repo) only, in both versions.
- Not read: any outcome of zarr-python or MadHacks, and the cloud-custodian held-out pilots `as-written` and `rewritten`.
- Before filing #153 I had read `docs/DECISIONS.md`, decision 141, which reports a zarr-python `opus-working` aggregate (attempts on tasks with interface lines passed 4 of 16, the others 44 of 54), and before #165 the blind size split relayed from #160. The evaluation was not run, so neither mattered.

## Run

From the worktree root, with `export PATH=$HOME/.local/bin:$PATH`:

| Step | Command | Writes |
|---|---|---|
| Units, no outcome | `python3 -I experiments/idea1-ticket-prediction/units.py <dir> [--v2]` | `<dir>/dev.jsonl` (37 units), `<dir>/eval.jsonl` (71 units, or 62 with `--v2`); version 2's are committed in `units-v2/` |
| Known-answer units | `python3 -I experiments/idea1-ticket-prediction/ka.py <dir>/dev.jsonl <dir>/ka.jsonl --show` | 14 units, edited and unedited |
| Predictions | `uv run --project engine python experiments/idea1-ticket-prediction/predict.py --system v2 --expect-system-sha256 <sha> --units <units> --out <predictions.jsonl>` | one line per unit, and a line per call in `calls.jsonl`; skips units already answered |
| Known-answer verdict | `python3 -I experiments/idea1-ticket-prediction/ka_result.py [predictions-ka-v2.jsonl]` | prints the table and PASS or FAIL by that version's rule |
| Evaluation score, never run | `python3 -I experiments/idea1-ticket-prediction/score.py <eval units> <predictions> <out dir>` | `eval-outcomes.json`, `scores.json`, `top15.md` |
| Development outcomes | `python3 -I experiments/idea1-ticket-prediction/outcomes.py <dir>/dev.jsonl` | prints failed of graded per unit |

- `inventory.py` counts graded attempts per repo, label, model and set, and prints no outcome.
- `features.py` prints, per repo, the tasks whose pull request says an AI wrote it and the range of added lines; `score.py` uses both.
- `show_task.py` shows a development task's prompt and its hidden tests' asserting lines; it was used by hand to choose the deletions and is never given to the predictor.
- `predict.py` keeps the sum of every call in `calls.jsonl` under $5.9294 ($0.9294 of version 1 and $5.00 of version 2).

## Verify

`python3 -I experiments/idea1-ticket-prediction/ka_result.py` and `... ka_result.py experiments/idea1-ticket-prediction/predictions-ka-v2.jsonl` print, from the stored predictions:

```
flagged edited 0 of 7, unedited 0 of 7; edited higher 4, equal 2, lower 1
mean failure probability: unedited 0.140, edited 0.177; cost $0.8837
known-answer check (v1, threshold): FAIL

flagged edited 0 of 7, unedited 0 of 7; edited higher 3, equal 2, lower 2
mean failure probability: unedited 0.176, edited 0.204; cost $0.8890
known-answer check (v2, ranking): FAIL
```

`score.py`'s AUC was checked on a constructed case (two tasks and a mixed one: 1.0, and 0.75 after one score was raised above a failed task's), not on data.

## Contracts

None; nothing outside this folder reads it.
Files: `predictions-*.jsonl` (per unit: `unit_id`, `system_sha256`, `prompt_sha256`, `model`, `end`, `output`, `cost`, `call`), `calls.jsonl` (per call: `unit_id`, `out`, `cost`), `ka_edits.json`, `dev-outcomes.json` (per development unit: `failed`, `graded`).

## Known issues

- The engine's `git.remove_checkout` leaves the empty folder `/var/tmp/blamingo-work/<key>/` of each model call with a checkout; `predict.py` removes it since version 2, and the 15 left by version 1 were removed by hand.
- Version 1's units are not committed; `units.py` without `--v2` makes them again from the stored runs.
- In the public copy, the names and GitHub handles of MadHacks teammates in the `prompt` of 11 MadHacks units of `units-v2/eval.jsonl` are replaced by `teammate-1` and `teammate-3`; their `prompt_sha256` and `unit_id` are kept as recorded, so they are of the prompt the model was given, not of the text stored here.
