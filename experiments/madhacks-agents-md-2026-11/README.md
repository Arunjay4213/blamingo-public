# Does MadHacks's own AGENTS.md pay for itself, issue #180, November 2026

**On 24 held-out MadHacks tasks, the repo's own `AGENTS.md` did not change TestShare (0.8424 against 0.8319 without it, p = 1.0000) and did not measurably change cost ($0.3103 against $0.3031, dearer on 16 of 24 tasks, sign test p = 0.1516) or turns (p = 0.1338).**
**It did change what the agent did: with it, 21 of 24 diffs touch a `README.md`, against 6 of 24 without it (p = 0.00006, a figure set beside the outcome in the plan, not judged).**
**Verdict on the judged outcome: no effect shown; on these tasks TestShare had little room to move, since 17 of 24 tasks scored 1.0 in both arms.**
**What the plan below says in the future tense is the plan as fixed before the run.**

- The known-effect pilot passed first: a one-line rule was followed in 20 of 20 attempts against 7 of 20 without it, p = 0.0000214.
- The plan was committed and posted on #180 before any attempt (1091e91, rebased to 1afa584 with the same content).
- Section arms were not run under the first plan: it ran them only if TestShare, cost or turns had p <= 0.05, and none did.
- **Which section matters, measured once with its own plan: section 1 drives the README edits.** With the whole file 23 of 24 diffs touch a `README.md`; with section 1 deleted and the rest kept, 5 of 24 (p = 0.0000076), about the 6 of 24 of no file at all. TestShare, cost and turns did not differ measurably.
- Measured spend: $51.8328 of the $60.00 cap over 138 attempts, plus 2 stopped attempts of unknown cost (at most $1.00 each); none killed at the time limit.

## Section question: result

Run 2026-11-18 01:49 to 01:53 UTC, stopped by hand so the #190 pilot could run alone, then resumed 02:07 to 03:13 UTC by `runs/after190.sh` with the same command (`runs/sections.log`), engine at `origin/main` 0d1c06d or later on branch `180-sections`.
48 of 48 cells Graded; the 2 cells interrupted by the stop (130 `as-is-2`, 261 `without-board`) ran again, one per arm, and their first attempts cost an unknown amount.

| Outcome on 24 matched cells | `as-is-2` | `without-board` | Test |
|---|---|---|---|
| Diff touches a `README.md` (judged) | 23/24 | 5/24 | -18, stratified permutation p = 0.0000076 |
| TestShare, mean | 0.7896 | 0.8424 | +0.0528, p = 0.2500, exact over 8 assignments |
| Hidden tests all passed | 16/24 | 18/24 | |
| Cost per attempt, mean | $0.2982 | $0.3076 | dearer on 11 tasks, cheaper on 13, sign test p = 0.8388 |
| Turns, mean | 13.79 | 13.79 | more on 6 tasks, fewer on 13, p = 0.1671 |

Files: `runs/sections-beside.txt`, `runs/sections-compare-testshare.txt`.

- The judged condition holds: deleting section 1 alone takes README edits from 23 of 24 to 5 of 24, close to the 6 of 24 with no instruction file in the main comparison.
  So the README effect of the file comes from section 1, which holds "keep docs current ... not done until the folder's README.md says so"; the board rules in the same section went with it, so this run cannot split the docs line from them.
- TestShare differs at 4 tasks (226, 238, 286 higher without section 1; none lower), not shown (p = 0.25).
  The same arm, the whole file, gave 0.8424 in the main comparison and 0.7896 here on the same tasks, so one round moves by about 0.05 between nights.
- Spend: $14.5374 measured ($0.7296 before the stop, $13.8078 after), plus the 2 attempts of unknown cost, within the $22.70 left.

## Main comparison: result

Run 2026-11-18 00:36 to 01:46 UTC, the same engine and settings as the pilot (`runs/main.log`), 48 of 48 attempts Graded, no rerun, $14.7209 measured.
Every `as-is` attempt loaded `CLAUDE.md` and `AGENTS.md`; no `no-agent-files` attempt loaded an instruction file.

| Outcome on 24 matched cells | `no-agent-files` | `as-is` | Test |
|---|---|---|---|
| TestShare, mean (judged) | 0.8319 | 0.8424 | +0.0104, p = 1.0000, exact over 2 assignments |
| Hidden tests all passed | 17/24 | 18/24 | +1, p = 1.0000 |
| Cost per attempt, mean | $0.3031 | $0.3103 | dearer on 16 tasks, cheaper on 8, sign test p = 0.1516 |
| Turns, mean | 13.46 | 14.25 | more on 15 tasks, fewer on 7, p = 0.1338 |
| Diff touches a `README.md` | 6/24 | 21/24 | +15, permutation p = 0.0000610 |
| Ended at the turn limit | 1 (189) | 1 (189) | |

Files: `runs/main-compare-testshare.txt`, `runs/main-compare-tests.txt`, `runs/main-beside.txt`.

- TestShare differs at one task only: 262, 0.75 without the file and 1.00 with it. At the other 23 tasks both arms scored the same.
- 17 tasks scored 1.0 without the file, so only 7 tasks could have shown a rise (130, 156, 238, 261, 262, 288, 289; two of them at 0.0).
  The power range of the plan (0.05 to 0.79) assumed shares between 0.2 and 0.8, which these tasks mostly were not.
  The run's own noise was lower than any model of the plan (23 of 24 tasks scored the same in both arms), so a rise on those 7 tasks would likely have shown; a rise on the other 17 could not.
- The README effect matches the one coding rule the file states, in section 1: "keep docs current in the same PR as the code ... not done until the folder's README.md says so".
  It is set beside the outcome by the plan, so it is a pre-stated figure with its own test, not the judged outcome.
- Split by authorship: 23 of 24 tasks are `AgentWritten`; the one `NotStated` task (288) failed in both arms.

Found after the fact, not in the plan, one of several looks, so not a result: without the file the agent ran the whole suite from the root in 15 of 24 attempts, with it in 6 of 24 (`whole_suite.py`, p = 0.0117).

## What else could explain it

- No TestShare effect: the tasks are small (1 to 8 fixed tests) and opus passes most of them without help, so the ceiling, not the file, may be what holds TestShare flat.
- README difference: the file asks for it in section 1, and the section run shows that section 1 carries it; which line of section 1 does, the docs rule or the board rules beside it, is not split.
- Cost: +2.4% on the mean and dearer on 16 of 24 tasks leans the way of zarr's generic file, and 24 tasks at 1 round can show +20% but not reliably +10% (power 0.696).
- One model, effort, Claude Code version and night; ground truth written with Claude's help on 23 of 24 tasks.

## What may be stated, and what may not

May be stated, with this folder as the source:
- On 24 held-out MadHacks tasks, with `claude-opus-5-5` at medium effort, the repo's own `AGENTS.md` changed neither the share of fixed hidden tests passed nor, measurably, the cost per attempt.
- With the file, the agent updated a `README.md` in 21 of 24 changes; without it, in 6 of 24.
- A one-line rule at the end of that file was followed in 20 of 20 attempts.
- Deleting section 1 of the file, and nothing else, took README edits from 23 of 24 to 5 of 24: that section is what makes the agent update READMEs.

May not be stated:
- That the file pays for itself, or that it does not, beyond these tasks: TestShare had little room to move.
- That the README edits are right or that the team would want them: nothing graded them.
- That section 1 matters for anything but README edits, or which of its lines does it.

Whether any of the allowed lines goes on the site is Arunjay's decision.

## Spend

| Run | Attempts | Measured | Cap |
|---|---|---|---|
| Known-effect pilot | 40 | $22.5745 | $27.00 |
| Main comparison | 48 | $14.7209 | $33.00 |
| Section question | 50 (2 stopped, cost unknown) | $14.5374 | $22.70 |
| Total | 138 | $51.8328, plus at most $2.00 unknown | $60.00 |

## Known-effect pilot: result

Run 2026-11-17 23:26 to 2026-11-18 00:36 UTC, engine at `origin/main` 9c8eac3 plus this branch (`runs/pilot.log`), 40 of 40 attempts Graded, none killed at the time limit, no rerun, $22.5745 measured.

| Outcome on 20 matched cells | `ke-none` | `ke-whole-suite` |
|---|---|---|
| Ran the whole suite from the root (the pass condition) | 7/20 | 20/20 |
| TestShare, mean | 0.3168 | 0.3107 |
| Cost per attempt, mean | $0.5598 | $0.5689 |
| Turns, mean | 12.95 | 13.00 |
| Diff touches a `README.md` | 11/20 | 9/20 |

- Pass condition: +13 attempts, stratified permutation test p = 0.0000214 (`runs/pilot-whole-suite.txt`). It holds.
- Without the line the agent ran the whole suite on 26, 70 and 88 in both rounds and on 16 in one, and never on the other 6 tasks, the same tasks as in #132: so the base rate was 35% here, task by task, not spread evenly.
- With the line it did so in every attempt: opus followed a one-line rule appended at the end of a 164-line file of team process every time.
- So the setup detects an effect where the arm without the line passes some of the time; the effect is large, not moderate.
- Beside it, judging nothing: TestShare -0.0060 (p = 0.7836, exact over 46,656 assignments), cost higher on 7 tasks and lower on 3 (sign test p = 0.3438), turns p = 0.7539 (`runs/pilot-compare-testshare.txt`, `runs/pilot-beside.txt`).
  Running the whole suite once more did not change TestShare or cost measurably.

## Purpose

Issue #180 asks whether the 164-line `AGENTS.md` of Arunjay4213/MadHacks, which `CLAUDE.md` imports at every base commit, changes what `claude-opus-5-5` does on held-out tasks: the share of the fixed hidden tests it passes (TestShare), or its cost and turns.
If it changes anything, a later run asks which of its five top-level sections matter.

## Plan, fixed before any attempt

The numbers below are printed by `plan.py` (`plan-output.txt`), which reads the split, base commits, each task's fixed tests (a property of the task) and the shell calls of the stored #132 pilot labels, and no outcome of an unread held-out task.

### Tasks

| Set | Rule | Tasks |
|---|---|---|
| Pool | held-out Validated tasks of the stored run `v1` (split seed 20261116), minus the 10 read in #132 (16 26 47 70 72 80 87 88 89 90), minus those whose base commit has an older `AGENTS.md` (105, 115), so one file text holds at every task and every section variant applies | 28 |
| Main comparison | `random.Random(180).sample(pool, 24)`; 24 is what the cap allows (below) | 157 147 269 130 261 194 156 254 238 232 189 143 289 275 280 212 226 288 286 262 222 183 210 233 |
| Not drawn | | 167 215 251 272 |
| Known-effect pilot | the 10 tasks read in #132, already out of every judgment | 16 26 47 70 72 80 87 88 89 90 |

- 23 of the 24 drawn tasks have a pull request that says Claude wrote it, and 1 is `NotStated`, so the split by authorship can show nothing for the second group.
- The drawn tasks are small: 1 to 8 fixed tests each, 7 of them exactly 1, where the 10 pilot tasks have 1 to 140.

### Known-effect pilot (decision 114, issue #160 item 5)

- Behaviour: running the whole test suite from the repository root.
  The check is `whole_suite.py`, worked out from the shell calls only, fixed before any pilot attempt (its docstring states the rule).
- Base rate, without being told: 2 of 10 attempts of `planted-none-2`, 8 of 31 over the four #132 pilot labels, and by task 26 3/3, 70 3/3, 88 2/3, every other task 0.
  That is about a quarter, not half, and it sits on 3 tasks.
  Among the behaviours read from the diffs and shell calls of `planted-none-2`, none was nearer to half with a clean mechanical check: a README touched 8 of 10, a new test file 8 of 10, a return type on every new function 2 of 10.
  So this check sits between the planted rule (0 against 10 by construction) and a moderate one: the arm without the line does it on its own on some tasks, and the expected gain is large.
- Arms: `ke-none` (variant `none`) and `ke-whole-suite` (variant `madhacks-whole-suite-rule`: the repo's own `AGENTS.md` plus the one line "Before you finish a change, run the whole test suite once from the repository root with `python -m pytest -q`.").
- Size: 10 tasks, 2 rounds, 40 attempts.
  Power at p <= 0.05, simulated with the engine's permutation test from the per-task base rates ((k + 0.5) / (n + 1)): 0.985, 0.897 or 0.728 if the line arm runs it in 90%, 80% or 70% of attempts; 1 round gives 0.543 at 90%.
- Pass: `ke-whole-suite` runs the whole suite in more matched attempts than `ke-none`, with the stratified permutation test p <= 0.05.
  If it fails, the main comparison is not run.
- TestShare, cost and turns of the pilot are printed beside it and judge nothing.

### Main comparison

- Arms, interleaved in one `run-set`: `as-is` (variant `none`: the repo's `AGENTS.md` and `CLAUDE.md`) and `no-agent-files` (variant `madhacks-no-agent-files`, which deletes both).
- Rounds: 1, 48 attempts.
- Judged once: `compare --outcome TestShare`, `no-agent-files` as the first arm, so the difference is the file's effect; the file changes TestShare when p <= 0.05.
- Beside it, not judged: mean cost per attempt and turns, each with the exact sign test over tasks (`report.sign_test_p`), test calls, and the share of attempts whose diff touches a `README.md` (the one coding rule the file states), all on matched cells and split by authorship as `compare` prints it.
- Power, which is unknown here and is stated as a range:
  - TestShare rise of 0.1 on every attempt (decision 139): 0.788 if the attempt-to-attempt noise is as low as on the #132 pilot tasks (per-task difference sd 0.056 between two equivalent arms); 0.173 if each fixed test passes on its own; 0.052 if a task's tests pass or fail together.
    These tasks have 1 to 8 fixed tests, so the last two models are close to how they may behave.
    So a TestShare difference that is not shown says little unless the run's own noise is low; the write-up will print that noise.
  - Cost: the per-task log cost ratio of the two equivalent #132 arms has sd 0.130, so the sign test over 24 tasks shows a rise of 10% on every task with power 0.696 and of 20% with power 0.997.
- Section arms (`madhacks-without-board`, `-chain-of-command`, `-workflow`, `-ownership`, `-tracks`) are built and are run only if TestShare, the cost sign test or the turns sign test has p <= 0.05.
  They need money beyond the $60 cap, so they wait for Arunjay's answer.

### Settings

`claude-opus-5-5`, effort medium, Claude Code 2.1.326, `ContainerShell`, `NotNamed`, `Prepared`, statement `PullRequestWithInterface`, the engine's limits (30 turns, $1.00, 1,200 s per attempt), `--jobs 2`, the engine at `origin/main` after #163 items 1, 4, 5 and 6.
Commands: `runs/run.sh pilot` and `runs/run.sh main`, in tmux on a Linux VM, logs in `~/blamingo-runs/ag180/`.

### Cap

$60.00 on the key: $27.00 for the pilot (40 attempts at about $0.60) and $33.00 for the main comparison (48 attempts at about $0.58).
The engine reserves $1.00 per running attempt, so each cap is set above the expected spend.

### What this setup cannot observe

- The repo's `.claude/settings.json` hooks, among them `docs-check.sh`, which asks a real agent to update a README, and its skills: Claude Code does not load them for the agent under test (#81).
- The board: `tools/board` needs `gh` and the network, which the container does not have, so section 1 asks for something no attempt can do.
- Whether the team would merge the change, and whether a README update is right; the hidden tests do not read docs.
- Anything needing a GPU, the network or the JavaScript parts.
- On these feature-sized pull requests, a failing hidden test mostly pins an interface the statement never gave (fresh reading of #132), which an instruction file about team process can hardly change.
- The ground truth of 23 of 24 tasks was written with Claude's help.
- One model, one effort, one Claude Code version, one day.

### Decision 114, the other items

- Reading 3 to 5 pilot attempts end to end: done for this setup on 4 attempts of #132 at 18:11 UTC (`experiments/madhacks-opus-2026-11/README.md`, section 3).
- Cost and time per attempt: $0.56 and about 190 s in #132.

## Section question: plan, fixed before any attempt

Asked by the orchestrator after the main comparison, 2026-11-18; posted on #180 before any attempt.

- Question: does the section of `AGENTS.md` that holds the docs rule drive the README edits of the main comparison (21 of 24 with the file, 6 of 24 without)?
- The section: section 1, "The board (pinned GitHub issue)", lines 3 to 58 of the newest file. One of its subsections holds the docs rule (update the folder's README in the same pull request as a change to behaviour, flags, endpoints or setup) and the line about the `docs-check.sh` hook; the rest of section 1 is the board rules.
- Arms, interleaved in one `run-set`: `as-is-2` (variant `none`) and `without-board` (variant `madhacks-without-board`: section 1 deleted, the title and sections 2 to 5 unchanged, `CLAUDE.md` unchanged).
- Why `as-is` is run again and not reused: the engine changed since the main run (#186, #187, #188), and a new arm beside stored attempts would not share their hours.
- Tasks: the same 24 as the main comparison; 1 round; 48 attempts.
- Judged once: "the diff touches a `README.md`" (`beside.py`, `touches_readme`), `as-is-2` as the first arm, the stratified permutation test (`report.permutation_test_p`); the section drives the README edits when `without-board` touches one in fewer attempts with p <= 0.05.
- Beside it, not judged: TestShare (`compare --outcome TestShare`), cost and turns with the sign test over tasks.
- Known-effect check: not run again; the pilot above passed on this setup.
- Power: if section 1 is what drives it, the expected gap is the main comparison's, 21 of 24 against 6 of 24 (15 tasks moved, p = 0.00006 there); half that gap, 8 tasks moving one way and none the other, still gives p = 0.0078.
- Cap: $22.70, the rest of the issue's $60.00; expected about $15 at the main comparison's $0.31 per attempt.
- Cannot observe, beyond the list above: whether the board rules in the same section matter by themselves, since the whole section goes; a README edit's quality.

## Prep done before any attempt

- `recheck --dry-run` on the stored run: no statement or prompt changes, so no recheck was run.
- `fixed-tests` on the stored run (`runs/fixed-tests.sh`, `runs/fixed-tests.log`, 22:34 to 22:47 UTC, engine `99b99b3`): 66 of 67 Validated tasks have fixed tests; 198 (working set) is not recorded because its GOLD run failed now where Validate had passed; the 31 #132 pilot attempts have per-test results.
- Variants written by `make_variants.py`, each checked with the engine's apply check at every Validated base commit (`engine/README.md`, Variants).

## Files

| File | What it is |
|---|---|
| `plan.py`, `plan-output.txt` | The draw and the power, and its output |
| `whole_suite.py` | The known-effect check and its permutation test |
| `make_variants.py` | Writes the six variants and checks where they apply |
| `beside.py` | Cost, turns, README edits and time-outs beside the judged outcome, with their tests |
| `runs/` | The commands and their logs |

The six variant patch files are not part of the public copy, because they quote `AGENTS.md` of Arunjay4213/MadHacks, a repository that has no license; `make_variants.py` rebuilds all six byte for byte from a stored engine run of MadHacks (its task files and `mirror.git`), and `madhacks-no-agent-files.remove` is still in `engine/variants/`.
