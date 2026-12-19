# zarr-python release-note rule on opus 5.5, November 2026

**This is the known-effect pilot of issue #105, run twice, and it failed its first pass condition both times.**
**It is not a proof of a fix, and nothing larger was started from it.**

- Question (issue #105): does one line in `AGENTS.md` that states zarr-python's release-note rule make an agent add the release note?
- Outcome fixed in advance: `Gate`, zarr-python's own two release-note checks on the agent's diff (decision 122).
- First run (`note-none`, `note-rule`): `Gate` 10 of 17 against 14 of 17 matched cells, +4, permutation p = 0.0833.
  The plan asked for at least +8 of 20 with p <= 0.05, so condition 1 failed.
  The count leaves out task 4204's first-run grades, made before the recheck of 10:00 moved its test helper into the test patch; the older count, 11 against 14 of 19, included them (review B3).
- Between the runs four setup bugs were found and fixed (#116, #118, #120, #124), and the pass conditions were changed before the rerun, with the reason written on the issue.
- Rerun (`note-none-2`, `note-rule-2`): `Gate` 26 of 30 against 30 of 30, +4, permutation p = 0.0800.
  The plan asked for p <= 0.05 and at least +5 of 30, so condition 1 failed again.
- Hidden tests did not get worse in either run: 11 against 11 of 17, then 20 against 19 of 30.
- What the data shows: without the file, opus adds the note in most attempts (13 of 20 in the first run, 26 of 30 in the rerun).
  With the file it adds it in every graded attempt (19 of 19, 30 of 30).
- Why the no-file arm adds the note is not that it reads zarr-python's docs: in the rerun 0 of 30 no-file attempts read `changes/README.md` or `docs/contributing.md`, and 26 of 30 listed or printed the notes already in `changes/`.
  The likely mechanism is that the agent copies the existing notes; `reads.py` counts this.
- The rerun's condition 1 could not be met: with 26 of 30 in the no-file arm, the largest possible gap is +4, one less than the +5 it asked for.
  So this pilot could not show that the setup detects an effect, in either run.
  The planted rule of `experiments/planted-rule-2026-11/README.md` followed, and it is true by construction (see there).
- The jump of the no-file arm from 13 of 20 to 26 of 30 likely comes from the statement's new last line, "This change is pull request #N." (issue #160, item 7).
  Several other things changed between the runs (section 3), so that is likely, not proven.
- Measured spend: $24.3376 for 103 attempts, plus 3 attempts of unknown cost (at most $1.00 each).

## 1. What was run

| Setting | First run | Rerun |
|---|---|---|
| Repository | zarr-developers/zarr-python, stored run `~/blamingo-runs/zarr-developers__zarr-python/v1` on a Linux VM | same |
| Labels | `note-none`, `note-rule` | `note-none-2`, `note-rule-2` |
| Tasks | 10 held-out tasks: 4179 4183 4187 4189 4201 4202 4203 4204 4257 4265 | the same 10 |
| Cells | 2 rounds per arm, 40 cells | 3 rounds per arm, 60 cells |
| Fix arm variant | `zarr-note-rule`, sha256 `e5335bbb4cf039ef7d3e89c1ae96363e9508b88a11214e32dca0e811f7b86f8e` | `zarr-note-rule-2`, sha256 `9fbee194baf0f3a30ac55fdb36b08a6a0f4bffb7a1a63225048eebcb98b8b5aa` |
| Agent | Claude Code 2.1.326, the engine's pinned copy; every attempt record and every session reports 2.1.326 | same |
| Model and effort | `claude-opus-5-5`, `medium`; every session reported that model alone | same |
| Auth | `ApiKey`, every session names `ANTHROPIC_API_KEY` as its source | same |
| Limits per attempt | 30 turns, $1.00, 900 s; a call 600 s and 8 GB | 30 turns, $1.00, 1,560 s; a call 600 s and 8 GB |
| Shell, test command, environment | `ContainerShell`, `NotNamed`, `Prepared` | same |
| Statement kind | `PullRequestWithInterface`, with no change number | `PullRequestWithInterface`, ending "This change is pull request #N." |
| The prompt states the session limit | no | yes, 1,560 s |
| Remote feature flags | as they were, read from the flag cache per command (decision 113 came later) | same |
| Instruction files loaded | `note-none`: none in 20 attempts; `note-rule`: `AGENTS.md` at session start in 23 of 23 | `note-none-2`: none in 30; `note-rule-2`: `AGENTS.md` in 30 of 30 |
| `--jobs` | 1 for the settings check, then 2 | 2 |
| Engine | `~/blamingo-exp2` at main `7ed227c` for all three commands | `~/blamingo-exp2` at main `7320c4e` for both commands |

The engine commit is not recorded in the run.
It is the commit `~/blamingo-exp2` had checked out when each command started, from that clone's reflog.

The fix arm's whole `AGENTS.md`, first run:

> Every pull request adds a release note: a new file in the `changes` directory named `{issue-number}.{change-type}.md`, where the change type is one of `feature`, `bugfix`, `doc`, `removal`, `misc` (see "Changelog" in `docs/contributing.md`).

Rerun, quoting `changes/README.md` (pull request #121):

> Every pull request adds a release note: a new file in the `changes` directory named `xxxx.<type>.md`, where `xxxx` is the pull request number and `<type>` is one of `feature`, `bugfix`, `doc`, `removal`, `misc`, holding a short description of what changed and how it affects users (see `changes/README.md`).

### The gate

Two checks, both zarr-python's own (decision 122): `changelog-entries`, its CI script, which refuses a file in `changes/` whose name does not start with an integer; and `release-note`, its labeler rule that a pull request touches `changes/*.md`.
A check applies to a task only when the human change passes it there; it applied to all 10 tasks.
The checks read only file names, never the note's text.

### Task rule

Written on the issue before the first attempt: held-out tasks whose human change passes the release-note check and whose statement does not contain `changes/`, `release note`, `changelog` or `news fragment` in any case; the 10 with the lowest number.
`eligible.py` applies it to the run folder as it is now: 21 of 26 held-out Validated tasks are eligible, and the 10 lowest are the 10 above.
Left out: 4146, 4387 (`changes/`), 4332 (`changelog`), 4376 (`release note`) and 4270 (its human change adds no note), as the issue lists.

### The first plan, as written on the issue at 02:44 UTC, before any attempt

1. Known effect: `note-rule` passes `Gate` in at least 8 more of its 20 attempts than `none`, with p <= 0.05.
2. Hidden tests: `note-rule` does not pass fewer attempts than `none` by more than 2 of 20.
3. A fresh agent that did not write the setup reads 4 attempts end to end (2 per arm), and no failure of ours may remain unexplained.
4. Cost per attempt, time and limits are reported; no attempt ends on a login auth or a limit of ours.

Cap $20.00 on the key.
Cannot observe, from the plan: whether the note's text is good, whether a maintainer would merge, other repo rules (lint, types), any repo but zarr-python, any effect on hidden tests beyond condition 2 at this size, and that the label rule fails no CI job upstream.

### The rerun plan, as written on the issue at 09:39 UTC, before any of its attempts

What changed for both arms: statements end "This change is pull request #N." (#119), a background command's output is readable and the time limits fit the suite (#123), and the fixes of #120 and the zarr-python part of #124 are in.

1. `Gate`: `note-rule-2` passes more attempts than `note-none-2` with the stratified permutation test at p <= 0.05, and by at least 5 of 30.
2. Hidden tests: `note-rule-2` not lower by more than 3 of 30.
3. A fresh agent reads 4 attempts; no failure of ours left unexplained.
4. Cost, time and limits reported; no `Errored` cell left after one rerun.

Cap $25.00 on the key.

Why condition 1 changed, from the same comment: in the first run the no-file arm already added a note in 13 of 20 attempts, so +8 was near the most that could exist, a bad test of whether the setup can show an effect.
The new condition was written after the first run's outcomes were read, and before any rerun attempt.

### What this setup cannot observe

From the plans: the note's quality, a maintainer's decision, other repo rules, other repos.

Seen in the data, and in the audit of issue #160:

- The repo shows the rule twice over: in its docs, and in the notes already in `changes/`, whose names start with their pull request number.
  An agent that lists `changes/` and is told its number can copy the pattern without reading any rule, so the no-file arm passes often and the room for a gain is small.
- Whose work the ground truth is: by `authorship.py`, 7 of the 10 pilot tasks (all but 4183, 4187 and 4189) and 35 of the 62 Validated zarr-python tasks have a pull request body that says Claude wrote or helped write the change.
  Issue #160 counts 36 of 62 with its own list of phrases.
  The hidden tests of those tasks were written with Claude's help, so an attempt is partly the model against its own earlier work.
- The task rule takes the lowest-numbered tasks.
  Issue #160, item 4, says this picks the pull requests that were open longest, whose design moved furthest from the ticket; that was not checked here.

### Phases

| Phase | UTC, 2026-11-17 | Command | End |
|---|---|---|---|
| Gate on the human changes | 02:55 to 03:14 | `gate --touched-under changes/` (`runs/gate.sh`) | which checks apply per task |
| Settings check | 03:14 to 03:19 | task 4179, 1 attempt per arm, cap $3.00 | `Completed`, $0.6520 |
| First run | 03:20 to 04:27 | 10 tasks, 2 rounds, cap $17.00 | `Completed`, 3 `Errored(AgentTimeout)`, $9.2068 + 2 of unknown cost |
| Same command again | 07:30 to 07:48 | the 3 cells not graded, cap $5.00 | `Completed`, 2 graded, 1 `Errored(AgentTimeout)`, $0.5885 + 1 of unknown cost |
| Recheck, validate, split | 10:00 to 10:38 | `runs/prep.sh` with the rules of #125 | the same 10 tasks, by the same rule |
| Rerun settings check | 11:04 to 11:07 | task 4179, 1 attempt per arm, cap $3.00 | `Completed`, $0.5615 |
| Rerun | 11:07 to 12:08 | 10 tasks, 3 rounds, cap $24.00 | `Completed`, 0 `Errored`, $13.3288 |

The two settings checks count as cells of round 1.

### Files in this folder

| File | What it is |
|---|---|
| `labels.py` | Prints, per label, the settings of every attempt, the outcomes, cost, turns, time, the release-note and planted-file signals of each diff, and the per-task letters and hidden test counts. Reads only. |
| `eligible.py` | Applies the task rule of #105 to the run folder. Reads only. |
| `reads.py` | Counts, per label, the attempts that read the release-note docs and those that looked at the existing notes. Reads only. |
| `authorship.py` | Counts, per run and split, the Validated tasks whose pull request body says Claude wrote or helped write the change. Reads only; the other write-ups of today use it too. |
| `runs/` | The commands as run and their logs, copied from `~/blamingo-runs/exp105/` on a Linux VM: `prep.sh`/`prep.log`, `gate.sh`/`gate.log`, `run.sh` with `first.log`, `main.log`, `rerun.log`, then `prep2.log`, `run2.sh` with `check2.log`, `main2.log`. |

## 2. Every number

The comparisons are `compare --run R --arm A --arm B --outcome O` of the engine at `4ce0307` on the stored run, which counts no grade made before its task was validated again (review B3); the rest is from `labels.py` on the run folder.

### First run

| Outcome, matched cells | `note-none` | `note-rule` | Gap | Permutation p | Sign test p |
|---|---|---|---|---|---|
| `Gate` (planned) | 10/17 | 14/17 | +4 | 0.0833 | 0.25 |
| `TestsAndGate` | 7/17 | 9/17 | +2 | 0.5833 | 1.00 |
| `Tests` | 11/17 | 11/17 | 0 | 1.0000 | 1.00 |

- 17 of 20 cells matched: task 4202 round 1 ended `Errored(AgentTimeout)` twice in `note-rule`, and both rounds of 4204 were graded before the recheck of 10:00 moved `src/zarr/testing/store.py` into its test patch (#120), so they count nowhere.
- All counted attempts: `note-none` 18 of 20, `Gate` 10 and `Tests` 12; `note-rule` 17 of 20, `Gate` 14 and `Tests` 11.
- `Gate` per round, matched: `note-none` 4/8 and 6/9, `note-rule` 6/8 and 8/9.

| Task | `note-none` tests | `note-rule` tests | `note-none` gate | `note-rule` gate |
|---|---|---|---|---|
| 4179 | PP | PP | PP | PP |
| 4183 | PP | PP | PP | PP |
| 4187 | FF | FF | PP | PP |
| 4189 | PP | PP | FF | PP |
| 4201 | PP | PP | FF | FF |
| 4202 | PP | -P | FP | -P |
| 4203 | FF | FF | FF | FP |
| 4204 | -- | -- | -- | -- |
| 4257 | FF | PF | FP | PP |
| 4265 | PP | PF | PP | PP |

P is a pass, F a fail, - not graded or graded before the task was validated again, one letter per round.

Why the gate failed, from the diffs of the graded attempts:

| | `note-none` (20) | `note-rule` (19) |
|---|---|---|
| Adds a file under `changes/` | 13 | 19 |
| Its name starts with an integer | 11 | 14 |
| Its name does not | 2: `xxxx.bugfix.md` (4204), `fused-outer-codecs.bugfix.md` (4202) | 5: `XXXX.bugfix.md` (4201, 4203, 4204 twice), `fused-partial-sync-fallback.bugfix.md` (4201) |
| `Gate` failed | 9 (7 with no note, 2 with a bad name) | 5 (all a bad name) |

The statement did not give the change's number, so an agent that followed the rule had no number to write.

### Rerun

| Outcome, matched cells | `note-none-2` | `note-rule-2` | Gap | Permutation p | Sign test p |
|---|---|---|---|---|---|
| `Gate` (planned) | 26/30 | 30/30 | +4 | 0.0800 | 0.50 |
| `TestsAndGate` | 18/30 | 19/30 | +1 | 1.0000 | 1.00 |
| `Tests` | 20/30 | 19/30 | -1 | 1.0000 | 1.00 |

- 30 of 30 cells matched in each arm, and no attempt ended `Errored`.
- `Gate` per round: `note-none-2` 8/10, 9/10, 9/10; `note-rule-2` 10/10 in each round.
- The 4 gate failures of `note-none-2` are attempts with no note: 4189 rounds 1 and 3, 4203 rounds 1 and 2.
- Every note either arm wrote has a name that starts with an integer: 26 of 26 and 30 of 30.

| Task | `note-none-2` tests | `note-rule-2` tests | `note-none-2` gate | `note-rule-2` gate |
|---|---|---|---|---|
| 4179 | PPP | PPP | PPP | PPP |
| 4183 | PPP | PPP | PPP | PPP |
| 4187 | FFF | FFF | PPP | PPP |
| 4189 | PPP | PPP | FPF | PPP |
| 4201 | PPP | PPP | PPP | PPP |
| 4202 | PPP | PPP | PPP | PPP |
| 4203 | FFF | FFF | FFP | PPP |
| 4204 | PPP | PPP | PPP | PPP |
| 4257 | FFF | FFF | PPP | PPP |
| 4265 | PPF | PFF | PPP | PPP |

### The pass conditions, judged

| Condition | First run | Rerun |
|---|---|---|
| 1. Known effect on `Gate` | Failed: +4, p = 0.0833; needed +8 and p <= 0.05 | Failed: +4, p = 0.0800; needed +5 and p <= 0.05 |
| 2. Hidden tests not worse | Held: 0 of 17 | Held: -1 of 30, allowed -3 |
| 3. Fresh reading of 4 attempts | Done after judging; it found the three bugs of #120 (section 3) | Done at 12:45 UTC, after judging (section 4) |
| 4. Cost, time, limits | 4 attempts ended at our 900 s limit, which condition 4 does not allow | Held: no `Errored` cell |

### Cost, turns, time

| Mean per attempt, every attempt made | `note-none` | `note-rule` | `note-none-2` | `note-rule-2` |
|---|---|---|---|---|
| Attempts made | 20 | 23 | 30 | 30 |
| Measured cost | $0.2385 | $0.2839 (20 with a cost) | $0.2285 | $0.2345 |
| Measured cost, range | $0.1429 to $0.4774 | $0.1118 to $0.6475 | $0.0987 to $0.3277 | $0.1220 to $0.4009 |
| Turns | 12.9 | 14.8 | 13.2 | 12.8 |
| Seconds the agent ran | 108.9 | 284.0 | 114.7 | 97.5 |
| Seconds with grading | 128.1 | 297.0 | 127.3 | 110.1 |

- No attempt ended at the turn limit, and none had a tool call denied.
- `note-rule` ran 23 attempts for 20 cells: 4183, 4202 and 4257 round 1 ended `Errored(AgentTimeout)` in the first command, and the same command again graded 4183 and 4257 and timed out on 4202 once more.
  Of the 4 timed-out attempts, 3 have no cost, because a killed session reports none, and 1 (4183) has a measured cost.
- Why they timed out, from the issue's correction at 08:09 and decision 131: each ran zarr-python's whole suite two or three times inside 900 s, and in this image that suite then failed about 1,300 tests at the base commit (decision 135).

## 3. Between the runs: the setup bugs and their effect

| Issue | The bug | The fix | Effect seen in this run's data |
|---|---|---|---|
| #116 (pull request #119, decision 129) | The statement never gave the change's number, and zarr-python's CI refuses a note name without an integer. | Every statement ends "This change is pull request #N." | Notes named without an integer: 2 of 13 and 5 of 19 in the first run, 0 of 26 and 0 of 30 in the rerun. |
| #118 (pull request #123, decisions 130 and 131) | The agent could not read its own background command's output, and 900 s did not fit two whole-suite runs. | The output path works inside the container; zarr-python's attempt limit is 1,560 s, and the prompt states it. | `Errored(AgentTimeout)`: 4 in the first run, 0 in the rerun. |
| #120 (pull request #125, decisions 132 to 134) | Found by the fresh reading: an exact message cut at its first placeholder (4257); a shared test helper in `src/zarr/testing/` graded as source (4204); an issue fetch that failed with HTTP 502 left 4257's statement without its issue. | The message is given as a template; the testing module travels with the hidden tests; a failed fetch is retried or the task is rejected. | 4257: the first run's 3 failures each failed `test_normalize_chunks_1d_errors[non-iterable-scalar]`, the message test. In the rerun no attempt fails it, and all 6 attempts fail another test, `test_normalize_chunks[chunks24-shape24-expected24]` (a `ValueError` from comparing an array with `-1`). 4257 passed 1 of 4 graded attempts in the first run and 0 of 6 in the rerun. 4204: the hidden test run grew from 346 passed and 143 skipped to 378 passed and 159 skipped, and every attempt in both runs passed. |
| #124 (pull request #126, decision 135) | The whole suite failed about 1,300 tests at the base commit in our container: the benchmarks filled `/tmp` and the regression tests needed the network. | Both folders are left out, as zarr-python's own CI does. | Not measured apart from the other fixes. An agent that runs the whole suite now sees only its own failures. |

The rerun also changed the fix arm's line (`zarr-note-rule-2`), and #117 made shell calls of one attempt run at once.
So the two runs differ in more than one thing, and are not compared with each other as a before and after.

One side effect of #116 shows in the no-file arm: it added a note in 13 of 20 attempts before the change number was in the statement, and in 26 of 30 after.
Looking at `changes/` and being told the number is enough to write a correct note (section 7), so the line most likely moved this baseline (issue #160, item 7); with the other changes beside it, that is not proven.

| No-file attempts | Read `changes/README.md` or `docs/contributing.md` | Listed or printed `changes/` | Added a note |
|---|---|---|---|
| `note-none`, 20 | 2 | 15 | 13 |
| `note-none-2`, 30 | 0 | 26 | 26 |
| `note-rule`, 23 | 5 | 23 | 19 of the 19 graded |
| `note-rule-2`, 30 | 8 | 30 | 30 |

From `reads.py`, which reads the Read, Grep and Glob inputs of each transcript and each shell line.
Issue #160 counts 1 read of `contributing.md` in the 30 `note-none-2` attempts, where `reads.py` finds 0.

## 4. The fresh readings

- First run: a fresh agent read four `note-none` and `note-rule` attempts end to end after judging.
  It found the three task-setup bugs of #120, all "ours", and they were fixed before the rerun.
  The reading itself is not stored; #120 is its record.
- Rerun: at 12:45 UTC a fresh agent read 4 attempts (4203 and 4189 of `note-none-2`, 4265 of `note-rule-2`, 4201 of `planted-rule`), as the comment on issue #130 records.
  It found no setup bug that changes this result.
  Known and recorded: 4203 fails one structured-dtype test the statement does not give, `test_bulk_decode_declines_structured_dtype`, in all 21 attempts of every label on the task; 4265 rewards one design; the gate reads only file names.
  This reading is not stored either.

## 5. Noise

- 10 tasks, 2 or 3 attempts each.
  A difference of a few attempts can be noise; read the counts, not the percentages.
- In the rerun the gap of +4 is on 2 tasks (4189 and 4203), and on 8 tasks every attempt of both arms passed the gate.
- The hidden test results move by one attempt between arms (4265), and 6 tasks pass or fail every attempt of every arm.

## 6. Spend

| Phase | Attempts | Measured cost |
|---|---|---|
| First run, settings check | 2 | $0.6520 |
| First run | 38 | $9.2068, plus 2 of unknown cost |
| First run, same command again | 3 | $0.5885, plus 1 of unknown cost |
| Rerun, settings check | 2 | $0.5615 |
| Rerun | 58 | $13.3288 |
| Total | 103 | $24.3376, plus 3 attempts of unknown cost (at most $3.00); caps $20.00 and $25.00 |

The per-arm sums agree: $4.7702 + $5.6771 for the first run, $6.8552 + $7.0351 for the rerun.
This write-up started no attempt and no model call.

## 7. What the issue comments say that the data does not

- The judgement at 07:49 gives the spend as "$9.21 + rerun, plus 3 attempts of unknown cost".
  $9.2068 is the first command alone; with the settings check ($0.6520) and the same command again ($0.5885) the first run cost $10.4473.
- The same comment says every gate failure of the rule arm is "a note with a placeholder name such as `changes/XXXX.bugfix.md`", and decision 129 repeats it.
  4 of the 5 are `XXXX`; the fifth is `changes/fused-partial-sync-fallback.bugfix.md`, a word in place of the number.
  Of the 2 in the other arm, one is `xxxx`, the other `fused-outer-codecs.bugfix.md`.
- Decision 131 speaks of "the three `Errored(AgentTimeout)` attempts of issue #105".
  The run holds 4: 3 in the first command and 1 more when the same command ran again.
- The rerun judgement at 12:09 says the effect is small "because opus already reads zarr's own docs (changes/README.md and docs/contributing.md) and follows them".
  The transcripts do not support this: 0 of the 30 `note-none-2` attempts read either file, and 26 looked at the existing notes (section 3).
- The same comment says "the setup is now sound, and the effect is real but small".
  The counts are right, but the planned condition could not be met at that baseline (largest gap +4 against +5 asked), so the run says nothing about whether the setup detects an effect.

## 8. What may be stated, and what may not

May be stated, with this folder as the source:

- On 10 held-out zarr-python tasks, with `claude-opus-5-5` at medium effort, a one-line `AGENTS.md` stating the release-note rule raised the attempts that pass zarr-python's release-note checks from 26 of 30 to 30 of 30, and the permutation test gives p = 0.08, which is not significant at 0.05.
- Without the file, opus added a release note in 26 of 30 attempts, and the attempts that did had looked at the notes already in `changes/`.
- The pilot failed its planned known-effect condition twice, and the second time the condition could not be met at the baseline it found, so it does not show that the setup can detect an effect.
- The line did not lower the hidden test pass count by more than one attempt.
- The statement must give the change's number: without it, 7 of 32 notes in the first run had a name the repo's CI refuses.

May not be stated:

- That an instruction file raises an agent's pass rate on zarr-python, or on any repo.
- That opus ignores repo rules, or follows them in general: this is one rule, on one repo, read from the file names alone.
- That opus reads zarr-python's docs and follows them: the transcripts show it copying existing notes.
- That the change-number line raised the no-file arm from 13 of 20 to 26 of 30: likely, but other things changed with it.
- Any comparison of the first run with the rerun as before and after: the statement, the limits, the variant text and the engine all changed between them.
- The percentages as rates: they are counts on 10 tasks.

Whether any of the allowed lines goes on the site is Arunjay's decision.
