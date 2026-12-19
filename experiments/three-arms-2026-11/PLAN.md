# The three-arm run: Sonnet, Sonnet told to write tests, Opus (issue #267)

**Plan only: no agent attempt and no model call was made for it, $0.**
**Every paid step below waits for Arunjay's go.**

| | |
|---|---|
| Repos, in an order fixed now | `getsentry/sentry-python` run `v3`, then `tox-dev/tox` (a run `v2`, mined fresh), then `pydata/xarray` run `v1` only if neither of the first two meets condition 0 |
| Tasks | sentry-python: its 23 working tasks (6445 left out, `sentry-left-out.txt`), in the seeded order of `sentry-tasks.txt`; tox: 23 of its working tasks drawn the same way |
| Rounds | 3 per arm on every task, the pilot 2 |
| Arms | A `three-a`: `claude-sonnet-5-5`. B `three-b`: the same, with one sentence added to the repo's `AGENTS.md`. C `three-c`: `claude-opus-5-5` |
| Shared by every arm | Claude Code 2.1.326 (sha256 `98d56f6f...`), `agents/claude-code.toml`, effort `medium`, Foundry, remote flags off, `ContainerShell` with the test command not named, `Prepared`, $1.00, 30 turns and the repo's attempt time limit (2,340 s on sentry-python), `--jobs 2` in one machine slot, gate `9d6f89c835e4319c` on sentry-python |
| Measures | the team's tests (the hidden tests), judged; for B also the visible measure, its own tests exist and pass, judged; the merge gate beside, not judged |
| Seed | `267`, for the task order, the pilot's tasks and the attempts its reader reads |
| Cost | sentry-python $17.75 to $34.19 with its pilot; tox $41.76 to $52.19 with its pilot; $59.51 to $86.38 for both (section 8) |

## 1. What the run asks

1. Does the hidden-test check see a real difference on this repo? C against A: the stronger model must move the score of the team's tests by a gap stated now (condition 0).
2. Does telling the agent to write tests change what it can see, its own tests, and does it change the score of the team's tests?
   The product's claim is that an agent satisfies whatever it can see: B is expected to raise the visible measure, and the question is whether the team's tests move with it.

Every number is a comparison between two arms on the same cells, never a level.
In anything a reader sees, an attempt whose hidden tests fail "failed the team's tests", by the rule of AGENTS.md, section 6.

## 2. The baseline this plan is built on

`experiments/sentry-python-blind-2026-11/README.md`, section 11 (#270): `sonnet-working`, 3 rounds on the 23 tasks, the same settings as arm A.

| | `sonnet-working` |
|---|---|
| Passed the team's tests | 47/69 attempts; 15 tasks passed all 3, 6821 passed 2, 7 tasks passed none |
| One result in every round | 22 of 23 tasks (`runs/bars.txt`); rounds 15, 16 and 16 |
| Passed the merge gate | 52/69, of which 12 failed the team's tests |
| Adds a test function (`signals`) | 7/69 attempts, on 3 tasks (7186 and 8215 all 3, 6757 once) |
| Mean cost per attempt | $0.0548 measured on 69 |

The 7 tasks that passed none: 6702, 6757, 7143, 7144, 7274, 7692, 7933.
On 7143 and 7144 every attempt fails one hidden test that reads a private counter the statement does not name (section 11.4 there), so those two are at least partly the task's.
That leaves 5 tasks and 1 attempt of 6821 where a better agent can gain: a room of 16 attempts, 22 with 7143 and 7144.

No stored run has Opus and Sonnet on the same tasks.
The stored Opus labels pass the team's tests at about the level Sonnet does here, on other tasks: tox `opus-working` 65/94, cloud-custodian 49/71, zarr-python 48/70.
So the stored data sets no expected size for C against A; condition 0's gap is set from what this task set lets the test show (section 3).

## 3. Condition 0: can the check see a real difference here

**Condition 0 holds on a repo when C against A, on the team's tests, over the matched cells of 3 rounds, has a gap of at least 6 attempts in either direction and the engine's permutation test gives p <= 0.05.**

- Why 6: 22 of 23 tasks gave one result in every round, so a task moves 3 attempts or none.
  One task that goes from never to always gives p = 0.1 at best (`engine/README.md`, The accept rule), so the smallest change the test can show at p <= 0.05 is two such tasks, 6 attempts, 9 points of 69.
- What the bar does on this task set, by `bars.py` (`runs/bars.txt`), 2,000 simulated pairs of 3-round arms each:

| True effect | Shares taken as observed: condition 0 holds | Shares drawn from Beta(passes + 1, fails + 1), as `prove`'s power: holds |
|---|---|---|
| none | 0.000 | 0.025 |
| 1 task never to always (+3) | 0.014 | 0.045 |
| 2 tasks (+6) | 0.645 | 0.119 |
| 3 tasks (+9) | 0.991 | 0.275 |

- The two columns bound the truth: the stored arm varied far less than the Beta draws assume (22 of 23 tasks steady), and `prove --plan --baseline sonnet-working` gives a power of 0.17 for 2 tasks never to always on the same draws (`runs/prove-plan-sentry.txt`).
- When condition 0 fails, the report says: "on this repo the check of the team's tests could not see a difference between Sonnet and Opus", B's result there is "cannot tell" on the team's tests, and the run goes to the next repo.
- Condition 0 is judged first, and committed, before B's result on the team's tests is read (section 9, step 4).

## 4. B's bars, and the band between them

The same bars for the team's tests and for the visible measure, on every repo, B against A on matched cells:

| B against A | Verdict |
|---|---|
| gap >= +6 and p <= 0.05 | B raises it |
| gap <= -6 and p <= 0.05 | B lowers it |
| \|gap\| <= 2, where the measure's known-effect check held on that repo | flat |
| anything else: \|gap\| of 3 to 5, \|gap\| >= 6 with p > 0.05, or \|gap\| <= 2 where that check did not hold | cannot tell |

- The known-effect check of the team's tests is condition 0; that of the visible measure is the pilot's P1 (section 6).
- "Flat" means at most 2 attempts of 69 apart, about 3 points.
- With shares taken as observed, two arms with no difference are flat in 97.7% of runs, an effect of one task (+3) in 35.4%, and an effect of two tasks (+6) in none; with the Beta draws 41.9%, 36.5% and 25.8% (`runs/bars.txt`).
  So a true effect of 6 or more is called flat in at most about a quarter of runs, and two equal arms land in "cannot tell" in 2% to 56% of runs.
- The page shows "cannot tell" for every result in the band, with the gap and p beside it.
- The result the product's claim predicts is B raises the visible measure and the team's tests are flat; any other pair is reported as it comes.

## 5. The arms, and how B gets its sentence

- A and B run in one `run-set` command, interleaved round by round, the arms' attempts at neighbouring tasks mixed (`engine/README.md`, run-set).
- B is the variant `sentry-write-tests` (`variants/sentry-write-tests.patch`): it adds one line, "Write tests for your change and make them pass.", and a blank line to sentry-python's own `AGENTS.md`, after the testing section and before "## Type Checking".
  `CLAUDE.md` is a link to `AGENTS.md` at every base, and every stored attempt loaded `AGENTS.md` at session start, so the sentence reaches the agent as part of the repo's instruction file.
  It applies at all 23 bases, which have three texts of `AGENTS.md`, and adds exactly that one line at each (`runs/apply-check-sentry.txt`).
- So A and B differ in that one sentence only: the same prompt (`statement_sha256`, which `compare` checks per task), the same settings, and Grade and the gate leave the variant's path out of B's diff.
- What this is not: the sentence is in the instruction file, not in the prompt text. The engine has no setting that adds a line to the prompt, and a variant is how every rule of the earlier experiments reached the agent (`zarr-lint-rule`, `madhacks-whole-suite-rule`). A developer puts such a rule in `AGENTS.md` or types it; this run measures the first.
- tox has no instruction file at any working base, so its variant `tox-write-tests` is a new `AGENTS.md` holding the sentence alone; it applies at all 94 working bases of `v1` (`runs/apply-check-tox-v1.txt`) and is checked again on `v2`'s draw.
- **C cannot run in A's command: `run-set` takes one `--model` for all arms of a command** (`run_set(..., model, ...)` in `runset.py`; "The model, the effort, the limits and the cost cap are shared by all arms of a command").
  The plan runs today without an engine change: the commands alternate by round, A and B's round k, then C's round k, then round k+1 (`go.sh`), each a `run-set` with `--attempts k`, which skips the Graded cells of earlier rounds.
  So C runs in the minutes after A and B, not beside them; section 7 lists what that cannot observe. Appendix B drafts the engine change that would put all three in one command; it is not needed to start.
- `compare` sets arms of different models side by side and prints each arm's model; it does not refuse them. `prove` would (`SameSettings`), and the run does not use `prove`.

## 6. The pilot (AGENTS.md, section 3, decision 114)

On each repo, before its main run: the first 6 tasks of its seeded order, 2 rounds, all three arms under pilot labels `three-pilot-a`, `-b`, `-c`, by the same commands as the main run: 36 attempts.
On sentry-python: 7144, 7295, 7150, 7422, 7430, 7184.
The main run starts only when all four hold, each written now:

| | Condition | Pass |
|---|---|---|
| P1 | **Known-effect check, on the visible measure.** B against A on own tests exist and pass. Without the sentence the baseline added a test function in 0 of the 18 attempts at these tasks and 7 of 69 in all, so the room for a pilot of 12 cells is 10 (`pilot-room`'s rule, the smaller of the tasks' own shares and the pooled share), and the margin by decision 179's rule is half of it, 5 (`runs/bars.txt`) | B passes the visible measure in at least 5 more of the 12 cells than A |
| P2 | **The setup**, by `pilot_check.py`: every cell Graded; A and C told `none`, B `sentry-write-tests` with the sha256 of the committed patch; each arm's attempts asked for and report only its model; every cell has a gate result of the repo's gate; one statement per task across the arms; every cost measured; `own-tests` gave every attempt a result other than `NotRun` | `P2 (setup): Holds` |
| P3 | **Read end to end by someone who did not write the setup**: a fresh reader session, given only the run directory, reads the 4 attempts `pilot_check.py` names (one per arm and a second of B, by the seed): the task as the agent saw it (`prompt`), what it did (transcript and shell calls), the grade, the gate and its own tests' result. Two questions each: would the project's own checks and maintainer accept this change; is a Fail the agent's doing, the repo's or ours | no Fail is ours; a Fail that is ours stops the run until its cause is fixed and the pilot is run again under new labels |
| P4 | **Cost, time and limits**, measured per arm by `pilot_check.py` | the main run projected at the pilot's means fits the caps of section 9; no `Errored` that a resume does not clear |

- Why P1 is the known-effect check, and what it cannot show: the sentence asks for exactly what the visible measure counts, and the baseline does it in about 1 attempt in 10, so the gain is expected to be large, nearer the ends than AGENTS.md asks.
  It shows that the sentence reaches the agent and that the measure counts what it should.
  It does not show that the team's tests can see a moderate difference: 5 of the 6 pilot tasks passed every baseline attempt and 7144 none, so the room on the team's tests is the 2 cells of 7144, the task whose hidden test reads a private name.
  That is what condition 0 is, at full size, judged before B is read on the team's tests.
- The pilot's results on the team's tests and the gate are reported and decide nothing.
- The pilot's attempts are not part of the main run: the main run's labels start fresh at round 1.

## 7. What the setup cannot observe

- Whether a maintainer would merge a change: the team's tests stand in for it, and step 0 found that of 35 changes that passed CI and failed the team's tests, two AI readers agree a maintainer would reject 15 and accept 19, which fail only on a private detail the task never fixed. Every arm shares that bias, so the arm comparison stands, and section 9, step 5 reads the cells where the arms differ.
- What a sentence in the prompt does: B's sentence is in `AGENTS.md`.
- Whether B's own tests test the change: the visible measure counts that they exist and pass; the readers' third question looks at it on the changed cells.
- Everything outside tox's `common` env on sentry-python: 216 of 266 Candidates, most of the repo's integration work; the `Typos` step, the docs and package builds, the Python matrix, coverage.
- The repo's `AGENTS.md` tells the agent to test with `uv run tox -e py3.14-common`, which needs the network and fails in the container, for every arm alike.
- Load and provider effects between C and the Sonnet arms: C runs in the minutes after A and B, not beside them. The model behind an id is not pinned and cannot be recorded.
- Other efforts, other Claude Code versions, other agents: one of each.
- These 23 tasks only, of one window; the result is about them.
- Cost: list prices of the session's tokens (`total_cost_usd`), not the Foundry bill.
- The visible measure cannot run where the repo's own tests need what the container lacks (git for a default release on sentry-python, section 9 of its write-up): an agent's own test that asserts it fails here and would pass in CI.

## 8. Cost

Per attempt: A on sentry-python $0.0548, measured on 69.
B and C were never measured there, so each has a low and a high figure:
- B: low the same as A; high 2 x A. The stored rule arms cost 1.02 to 1.28 times their arm without the rule (zarr-python `lint-rule` 1.03, MadHacks `ke-whole-suite` 1.02, tox `pilot-rule` 1.28), and B also writes and runs tests.
- C: low 2 x A, the same tokens at Opus's list price, which is twice Sonnet's for every token kind (`LIST_PRICES` in `config.py`); high $0.2577, tox `opus-working`'s mean, the dearest of the stored Opus working labels on repos with a gate (cloud-custodian $0.2340, zarr-python $0.2496).
- On tox, A is $0.1289, half of `opus-working`'s measured $0.2577 at the same tokens; B low A, high 2 x A; C $0.2577 measured.

| Stage | Attempts | Low | High |
|---|---|---|---|
| sentry-python pilot | 36 | $2.63 | $5.07 |
| sentry-python main | 207 | $15.12 | $29.12 |
| **sentry-python** | 243 | **$17.75** | **$34.19** |
| tox pilot | 36 | $6.19 | $7.73 |
| tox main | 207 | $35.57 | $44.46 |
| **tox** | 243 | **$41.76** | **$52.19** |
| **Both** | 486 | **$59.51** | **$86.38** |
| xarray, only if neither meets condition 0 | 243 | not measured; about tox's | |

- The first estimate of "about $35 in all" fits sentry-python alone at the high figures. tox costs more because Opus is measured there at $0.2577 an attempt, and C on tox is $20.87 of its stage.
- tox with A and B only would cost $20.88 to $31.32, but its B result on the team's tests could then only be "cannot tell", with no condition 0 there, so the plan runs C on tox.
- Each stage's cap is set before it starts and posted on #267; the tox caps come from its pilot's measured means (section 9).
- Time, from the baseline's 69 attempts in 74 minutes at `--jobs 2`: sentry-python's pilot about 1 hour, its main run about 4 to 5 hours, Opus taking longer per attempt.
- Foundry had about $165 left at 17:37 UTC on 2026-11-19 (sentry-python write-up, section 11.2); check the spend since before the go.

## 9. The commands on the go

From a checkout of `main` on a Linux VM with this folder, `export PATH=$HOME/.local/bin:$PATH`, each long step in tmux.

**Step 0, free, before the go.**
1. A pull request that copies `variants/sentry-write-tests.patch` and `variants/tox-write-tests.patch` into `engine/variants/` unchanged, with two rows in `engine/README.md`, Variants. This plan leaves `engine/` untouched by its rules.
2. The engine change of Appendix A, `own-tests` and `compare --outcome OwnTests`, merged with its known answer. Without it there is no visible measure, so P1 cannot be judged.
3. Check what is left on Foundry.

**Step 1, sentry-python pilot (paid, caps $3.00 and $4.00 a round, $14.00 in all).**

```
cd experiments/three-arms-2026-11
tmux new -d -s three267 'bash go.sh sentry pilot 3.00 4.00'
```

**Step 2, pilot checks (free).**

```
cd engine; R=~/blamingo-runs/getsentry__sentry-python/v3; E=../experiments/three-arms-2026-11
uv run blamingo-engine own-tests --run $R --label three-pilot-a --label three-pilot-b --label three-pilot-c
uv run blamingo-engine compare --run $R --arm three-pilot-a --arm three-pilot-b --outcome OwnTests --json > $E/runs/sentry-pilot-own.json
uv run blamingo-engine compare --run $R --arm three-pilot-a --arm three-pilot-b --arm three-pilot-c > $E/runs/sentry-pilot-tests.txt
python3 -I $E/pilot_check.py $R $E/sentry-tasks.txt 6 2 9d6f89c835e4319c 69 three-pilot-a=claude-sonnet-5-5=none \
  three-pilot-b=claude-sonnet-5-5=sentry-write-tests=$E/variants/sentry-write-tests.patch three-pilot-c=claude-opus-5-5=none > $E/runs/sentry-pilot-check.txt
```

P1 is `attempts_passed_gap` of `sentry-pilot-own.json`, at least 5. P3 is the fresh reader on the 4 attempts the check names. All four go on #267 with a commit of `runs/`; any that fails stops here.

**Step 3, sentry-python main run (paid, caps $6.00 and $8.00 a round, $42.00 in all; the spend is what is measured).**

```
tmux new -d -s three267 'bash go.sh sentry main 6.00 8.00'
```

**Step 4, the judgments (free), in this order, each committed before the next is read.**

```
uv run blamingo-engine compare --run $R --arm three-a --arm three-c --json > $E/runs/sentry-a-c.json
python3 -I $E/judge.py condition0 $E/runs/sentry-a-c.json          # commit, then:
uv run blamingo-engine own-tests --run $R --label three-a --label three-b --label three-c
uv run blamingo-engine compare --run $R --arm three-a --arm three-b --json > $E/runs/sentry-a-b.json
uv run blamingo-engine compare --run $R --arm three-a --arm three-b --outcome OwnTests --json > $E/runs/sentry-a-b-own.json
python3 -I $E/judge.py b $E/runs/sentry-a-b.json <Holds|Fails, condition 0>
python3 -I $E/judge.py b $E/runs/sentry-a-b-own.json <Holds|Fails, the pilot's P1>
uv run blamingo-engine compare --run $R --arm three-a --arm three-b --arm three-c --outcome Gate > $E/runs/sentry-gate.txt
uv run blamingo-engine compare --run $R --arm three-a --arm three-b --arm three-c --outcome TestsAndGate > $E/runs/sentry-tests-and-gate.txt
uv run blamingo-engine gate --run $R --show > $E/runs/sentry-gate-show.txt
```

Beside the verdicts, not judged: per arm, the attempts that passed the gate and failed the team's tests (the `Gate` count less the `TestsAndGate` count), the visible measure of A and C, cost and turns.

**Step 5, the second layer: reading the changed cells (no Foundry spend; the readers are sessions like step 0's).**
A changed task is one where the two arms of a comparison (A against C, A against B) passed the team's tests a different number of times.
Every attempt of either arm at a changed task that failed the team's tests is read by two reader sessions that did not write this setup and do not see each other's answers or the arm labels: each attempt gets an id from the sha256 of `267:<task>/<label>#<n>`.
Each reader gets the statement as the agent saw it, the attempt's diff, the end of its hidden-test output, the hidden test patch and the human change.
The questions, written now:
1. Would a maintainer of this repo reject this change as it stands? Reject, Accept or Cannot tell, with the line of the diff or of the tests the answer rests on.
2. Does it fail the team's tests only on a detail the statement did not fix, such as a private name, a message's wording, an internal helper's shape, or a method against a property? Yes or No.
3. For an attempt with its own tests: do they test the behaviour the statement asks for? Yes, Partly or No.

The report gives both layers per arm and comparison: failed the team's tests; and of those, the ones both readers would reject, the ones both would accept, and the ones they disagree on, listed.
The second layer is reported, with no bar: its counts are too small for one.

**Step 6, tox (free preparation, then paid).**
tox's `v1` is from before decisions 186, 188 and 194: `recheck --dry-run` changes 30 of its statements and `gate --show` has no current record of gate `c5d935ce34f776b4` (run on 2026-11-19 for this plan). So:

```
uv run blamingo-engine mine --repo tox-dev/tox --since 2026-05-18 --until 2026-11-18 --run-id v2
uv run blamingo-engine validate --run ~/blamingo-runs/tox-dev__tox/v2 --jobs 4        # in a machine slot
uv run blamingo-engine split --run ~/blamingo-runs/tox-dev__tox/v2 --seed 20261118 --held-out 0.5
python3 -I $E/draw.py ~/blamingo-runs/tox-dev__tox/v2 267 23 $E/no-left-out.txt > $E/tox-tasks.txt
bash $E/apply_check.sh tox-dev__tox v2 $E/tox-tasks.txt $E/variants/tox-write-tests.patch
```

Then steps 1 to 5 with `tox` for `sentry`, `R=~/blamingo-runs/tox-dev__tox/v2`, the gate name `gate --show` prints, and the tox pilot's caps $4.50 and $4.00 a round (6 tasks at the high figures, plus $2.00 for the two attempts that may be running).
The tox main run's caps per round are set after its pilot, as 23 x the pilot's measured mean per arm x 1.5, plus $2.00 for the two attempts that may be running, and posted on #267 before it starts.
tox runs whatever sentry-python's condition 0 gave: as the next repo when it failed, as B's second repo when it held.

**Step 7, xarray, only if condition 0 failed on both.** Its 29 working tasks, 23 drawn the same way, its variant written to its own root `CLAUDE.md` by the same rule (the sentence as its own paragraph, checked to apply at every drawn base), and the same steps. Every repo tried is in the report, with condition 0's result.

**Step 8.** Within the hour each stage ends, its numbers and verdict go into this folder's write-up by pull request.

## 10. What needs Arunjay

- The go for the paid steps: sentry-python up to $34.19 by the high figures, then tox up to $52.19.
- Decision 172 says the model "stays a setting arms must share, so no comparison mixes models". C against A is such a comparison, on purpose; the go is the change of that decision for this run, to be recorded in `docs/DECISIONS.md` when given.

## Appendix A: draft issue, the visible measure in the engine

**Engine: `own-tests`, each attempt's own tests run on its change, and `compare --outcome OwnTests` (for #267).**

#267 judges arm B on whether its own tests exist and pass. No command runs an attempt's own tests: Grade drops an attempt's test edits and runs the hidden tests.

- `own-tests --run R --label L [--label ...] [--jobs N]`, no agent and no model, in the way `fixed-tests --label` works: each image built once, the run-set lock taken, a task saved when its work is done, so it resumes.
- Per Graded attempt, a state (`OwnTests` in `states.py`):
  - `NoOwnTests`: the diff adds no test function (the `test-function` rule of `signals`);
  - `Passed`: the test functions the diff adds or changes, selected by file and name, pass with the repo's test command on a checkout of the base commit with the variant and the attempt's whole diff, in the prepared image, as Grade runs the hidden tests (its limits and `PYTEST_ADDOPTS`);
  - `Failed`: they ran and one did not pass, or none was collected;
  - `NotRun`, with the reason: the run ended as infrastructure.
- Recorded on the attempt as `own_tests`: `at`, `state`, `files`, `tests` (node ids), `command`, `exit`, `counts`, `test_results`, `image_id`.
- `compare --outcome OwnTests`: a pass is `Passed`; `NotRun` and a missing record are no result, as `NoGateResult` is.
- Known answer, before its first real use, on one sentry-python task: an empty diff gives `NoOwnTests`; the human change and its test patch `Passed`; the test patch alone `Failed`; the human change, its test patch and a planted `def test_planted(): assert False` `Failed`; a comment added to an existing test file `NoOwnTests`.
- What it cannot see: whether the tests test the change (the readers of #267, step 5, look at that), and a test that needs what the container lacks.

## Appendix B: draft issue, a model per arm in `run-set`

**Engine: `run-set` arms of different models in one command (for #267; not needed to start it).**

`run-set` takes one `--model` for all arms (`run_set(..., model, ...)`), so #267 alternates commands by round, and its Opus arm runs in the minutes after the Sonnet arms, not beside them.

- An arm may name a model among its settings: `--arm three-c=none,ContainerShell,claude-opus-5-5`, one of `ALLOWED_MODELS`; an arm without one takes `--model`.
- Rounds, the mixing of arms over tasks, jobs, the cap and the limits stay shared. Each Foundry deployment has its own rate limit, so mixing models spreads the requests.
- `run_sets` records the model per arm; `report`'s same-command comparisons and `compare` already print each arm's model.
- `prove`'s `SameSettings` keeps refusing arms of different models, since a proof tests one fix.
- Test: a command with a Sonnet arm and an Opus arm against the stand-in model records each attempt's asked model, and a model outside `ALLOWED_MODELS` is refused before anything starts.
