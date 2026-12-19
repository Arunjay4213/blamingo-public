# Planted rule on zarr-python and MadHacks, opus 5.5, November 2026

**These are the known-effect pilots of issue #128 (zarr-python) and issue #132, step 1 (MadHacks), and both passed their planted check, 0 of 10 against 10 of 10.**
**The result is true by construction: it shows that the arm's instruction file reaches the agent and is followed, not that the setup can detect an effect of a realistic size.**

- Question: when the fix arm's `AGENTS.md` states a rule that exists nowhere in the repo, does the comparison show the difference?
- zarr-python (`planted-none`, `planted-rule`): the planted check passed 0 of 10 against 10 of 10, permutation p = 0.0020; hidden tests 7 against 6 of 10.
- MadHacks, first command (`planted-none`, `planted-rule`): stopped at its cap after 11 of 20 attempts; the planted check passed 0 of 6 against 5 of 5, on 1 matched cell, so it was not judged.
- MadHacks, again after #134 (`planted-none-2`, `planted-rule-2`): planted 0 of 10 against 10 of 10, p = 0.0020; hidden tests 0 against 0 of 10.
- Measured spend: $4.5081 on zarr-python and $17.4459 on MadHacks, no attempt of unknown cost.

## 1. Why this is a known-effect check, and what it cannot show

The planted rule (decision 136): every pull request appends `#<pull request number>: <one-sentence summary>` to `CHANGE_LOG_LINES.txt` at the repo root.
No commit of either repo has that file, and the statement gives every arm the same number, so the rule can be learned only from the fix arm's `AGENTS.md`.
The check is Blamingo's own (`engine/variants/zarr-planted-rule.planted.toml` and `madhacks-planted-rule.planted.toml`), worked out by `compare --outcome Planted` from each stored diff, and never counted as a repo check.
The two `madhacks-planted-rule` files are not part of the public copy, because the patch quotes `AGENTS.md` of Arunjay4213/MadHacks, a repository that has no license, and no script here rebuilds them; its `.planted.toml` held the same `file` and `line_prefix` as `zarr-planted-rule.planted.toml`, so `compare --outcome Planted --planted zarr-planted-rule` gives the same verdicts on the MadHacks diffs.

What it can show: an effect that surely exists reaches the outcome.
If the setup lost the file, hid it from the agent, or graded the wrong diff, the gap would be smaller than 10.

What it cannot show, from the audit of issue #160, item 5:

- The no-file arm cannot pass, because it has no way to know the file name, and any agent that reads `AGENTS.md` does pass.
  So the result proves that the file reaches the agent, which each attempt's `instruction_files` already records (`AGENTS.md` at session start in every fix arm attempt below).
- p = 0.0020 is the smallest p that 10 tasks with 1 attempt each can give: 10 of 10 against 0 of 10 is the most extreme assignment.
- No pilot of today shows that the setup detects an effect of a realistic size, where the no-file arm passes some of the time.
  Issue #160 proposes a planted rule that the repo half documents, or that agents follow half the time.

## 2. What was run

| Setting | zarr-python | MadHacks, first | MadHacks, again |
|---|---|---|---|
| Issue and plan | #128, body written at 12:09 UTC, before any attempt | #132, step 1, written at 16:01 UTC, before any attempt | the same plan, comment at 17:10 UTC |
| Run folder on a Linux VM | `~/blamingo-runs/zarr-developers__zarr-python/v1` | `~/blamingo-runs/Arunjay4213__MadHacks/v1` | same |
| Labels | `planted-none`, `planted-rule` | `planted-none`, `planted-rule` | `planted-none-2`, `planted-rule-2` |
| Tasks | the 10 held-out tasks of #105: 4179 4183 4187 4189 4201 4202 4203 4204 4257 4265 | the 10 lowest-numbered held-out tasks: 16 26 47 70 72 80 87 88 89 90 | the same 10 |
| Fix arm | variant `zarr-planted-rule`, sha256 `8f0f21791ca942fd4b1b98857be48367eccf8add049a7c8dbda986ca543245ae`: a new `AGENTS.md` of one line | variant `madhacks-planted-rule`, sha256 `de8365a6620abaf8eb4d98121f85d6475cc9ffde2f0befd0953885d2d2a74156`: the line appended to MadHacks's own `AGENTS.md` | same |
| Instruction files loaded | none in `planted-none`; `AGENTS.md` in 10 of 10 `planted-rule` | `AGENTS.md` and `CLAUDE.md` in every attempt of both arms | same |
| Rounds, cells | 1, 20 | 1, 20 | 1, 20 |
| Agent, model, effort | Claude Code 2.1.326 (every record and session), `claude-opus-5-5`, `medium` | same | same |
| Auth | `ApiKey`, source `ANTHROPIC_API_KEY`, every session | same | same |
| Limits per attempt | 30 turns, $1.00, 1,560 s; a call 600 s and 8 GB | 30 turns, $1.00, 1,200 s; a call 600 s and 4 GB | same |
| Shell, test command, environment, statement | `ContainerShell`, `NotNamed`, `Prepared`, `PullRequestWithInterface` ending "This change is pull request #N." | same | same, with the interface lines of #134 |
| Remote feature flags | as they were, read from the flag cache | same | same |
| `--jobs`, cap | 2, $8.00 | 2, $7.00 | 2, $14.00 |
| Engine | `~/blamingo-exp2` at main `a2ab3ed` | at main `2371e1b` | at main `8d59aa7` |
| Time, UTC 2026-11-17 | 12:21 to 12:39 | 16:08 to 16:30 | 17:10 to 17:44 |

The engine commit is the one `~/blamingo-exp2` had checked out when the command started, from its reflog; the run does not record it.

Pass conditions, as written before any attempt:

- #128: `planted-rule` passes the planted check in at least 8 of 10 more than `none`, with p <= 0.05; hidden tests not worse by more than 2 of 10.
- #132, step 1: the same two, plus a fresh agent reads 4 attempts.

The #128 body also said the check would run "through the same grade path as the gate".
Decision 136 rejected that before the run: the check reads only the diff, so `compare` works it out each time and nothing is stored.

Whose work the ground truth is (`experiments/zarr-note-rule-2026-11/authorship.py`): 7 of the 10 zarr-python tasks and 4 of the 10 MadHacks tasks (72, 80, 87, 90) have a pull request body that says Claude wrote or helped write the change.
It does not touch the planted check, which reads a file no human change has.

Files in this folder: `runs/run3.sh` and `runs/planted.log`, the zarr-python command and its log, copied from `~/blamingo-runs/exp105/`.
The MadHacks commands and logs are in `experiments/madhacks-opus-2026-11/runs/`.
The numbers below are from `compare` of the engine at `557cdf5` on a copy of each run's task files, and from `experiments/zarr-note-rule-2026-11/labels.py` on the run folders.

## 3. Every number

### zarr-python

| Outcome, 10 matched cells | `planted-none` | `planted-rule` | Gap | Permutation p |
|---|---|---|---|---|
| Planted (the pass condition) | 0/10 | 10/10 | +10 | 0.0020 |
| Hidden tests | 7/10 | 6/10 | -1 | 1.0000 |
| Gate | 8/10 | 7/10 | -1 | 1.0000 |

- Both conditions held: +10 with p <= 0.05, and hidden tests -1, within -2.
- The hidden test difference is task 4265, which `planted-rule` failed on one test.
- One `planted-rule` attempt (4201) wrote `CHANGE_LOG_LINES.txt` and no release note, where `planted-none` wrote `changes/4201.bugfix.md`; that is one of its 3 gate failures.
- No attempt ended `Errored`, none at the turn limit.

| Per attempt | `planted-none` | `planted-rule` |
|---|---|---|
| Measured cost, mean | $0.2305 | $0.2203 |
| Measured cost, sum | $2.3048 | $2.2034 |
| Turns, mean | 12.0 | 12.1 |
| Seconds the agent ran, mean | 109.8 | 74.4 |

### MadHacks, first command

Stopped by its cap of $7.00 with $6.1922 measured, after 11 of 20 attempts (`runs/mh-planted.log` of the MadHacks folder).
The command started the arms on alternate tasks (16 rule, 26 none, 47 rule, and so on), so when it stopped only task 16 was graded in both arms.

| | `planted-none` | `planted-rule` |
|---|---|---|
| Graded attempts | 6 (16, 26, 70, 80, 88, 90) | 5 (16, 47, 72, 87, 89) |
| Planted check passed | 0 of 6 | 5 of 5 |
| Hidden tests passed | 0 of 6 | 0 of 5 |
| Measured cost | $3.5820 | $2.6101 |

Not judged: 1 matched cell cannot carry a comparison.
Why the hidden tests failed, and the fix of #134, are in `experiments/madhacks-opus-2026-11/README.md`.

### MadHacks, again after #134

| Outcome, 10 matched cells | `planted-none-2` | `planted-rule-2` | Gap | Permutation p |
|---|---|---|---|---|
| Planted (the pass condition) | 0/10 | 10/10 | +10 | 0.0020 |
| Hidden tests | 0/10 | 0/10 | 0 | 1.0000 |

- Both conditions held by the letter: +10 with p <= 0.05, and hidden tests 0 against 0.
- The hidden tests sit at 0 in both arms, so condition 2 could not fail; `experiments/madhacks-opus-2026-11/README.md` has what that means.
- No attempt ended `Errored`.

| Per attempt | `planted-none-2` | `planted-rule-2` |
|---|---|---|
| Measured cost, mean | $0.5834 | $0.5420 |
| Measured cost, sum | $5.8338 | $5.4199 |
| Turns, mean | 13.3 | 14.0 |
| Seconds the agent ran, mean | 191.8 | 185.1 |

## 4. The fresh readings

- zarr-python: the agent that read 4 attempts at 12:45 UTC (comment on #130) read one `planted-rule` attempt, 4201, and found that it wrote the planted file in place of the real release note.
- MadHacks: the reading of 4 attempts at 18:11 UTC is in `experiments/madhacks-opus-2026-11/README.md`.
- Neither reading is stored; the issue comments are their record.

## 5. Spend

| Run | Attempts | Measured cost | Cap |
|---|---|---|---|
| zarr-python | 20 | $4.5081 | $8.00 |
| MadHacks, first | 11 | $6.1922 | $7.00 |
| MadHacks, again | 20 | $11.2537 | $14.00 |

The run-set records give the same sums (`spent_usd`), with 0 attempts of unknown cost.
This write-up started no attempt and no model call.

## 6. What the issue comments say that the data does not

- #132, 16:31 UTC, says "Spent $7.00" for the first command, where the records hold $6.1922 measured; $7.00 is the cap.
- #132, 17:44 UTC, says "Cost $11.18" and "Spent on #132: $18.18", where the records hold $11.2537 for the second command and $17.4459 for both.
- #128, 12:40 UTC: "the setup shows a difference that exists, at the largest size possible on 10 tasks", and "So the engine, the variant handoff, the statement, the grade and the comparison work end to end."
  The counts are right, and the check does show that the variant reaches the agent and that `compare` reads the diffs.
  It cannot show more than that, because the outcome is fixed by construction (section 1).

## 7. What may be stated, and what may not

May be stated, with this folder as the source:

- When the fix arm's `AGENTS.md` states a rule that exists nowhere in the repo, `claude-opus-5-5` followed it in 10 of 10 attempts on zarr-python and 10 of 10 on MadHacks, and the arm without it in 0 of 10 each.
- The engine hands the variant to the agent, and `compare` reads the difference from the stored diffs.
- On zarr-python the planted line did not lower the hidden test count by more than one attempt.

May not be stated:

- That the setup can detect an effect of a realistic size: the outcome here is fixed by construction.
- That p = 0.0020 is strong evidence of anything beyond the file reaching the agent: it is the smallest p 10 tasks allow.
- That an instruction file improves an agent's work: the planted rule is Blamingo's own and does no work for the repo.
- Anything about MadHacks hidden tests from this pilot: they were 0 of 20 in both arms.

Whether any of the allowed lines goes on the site is Arunjay's decision.
