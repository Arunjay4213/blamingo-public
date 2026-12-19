# Ticket as written against ticket rewritten, cloud-custodian on opus 5.5, November 2026

**In the pilot of issue #144 the rewritten ticket passed 1 of 10 held-out attempts against 2 of 10 as written, so its condition to go on to a proof failed and no proof followed.**
**The pilot does not show that rewriting tickets cannot help, nor that only a ticket's author can add what it lacks (section 6).**

- Question (issue #144): does rewriting a ticket from the template, by a model that sees only the ticket and the repo, make an agent succeed more often?
- Prep: the stored cloud-custodian run was brought to the current rules; `rewrite --set heldout` stopped at its $5.00 cap with 73 tickets `Rewritten`, 2 `Refused` and 14 not reached, for $4.8666.
- Pilot, 10 held-out tasks with 1 attempt per arm: hidden tests passed `as-written` 2 of 10, `rewritten` 1 of 10, permutation p = 1.0000; the only difference is task 10481.
- The task rule (the 10 lowest-numbered tasks with a rewritten ticket) picked 9 tasks that had been rejected as `HiddenName` or `HiddenMessage` the day before and reopened that day.
- The template forbids adding anything the ticket does not state or imply, so a rewrite cannot add what the ticket's author left out; the conclusion posted on the issue holds by construction (issue #160, item 4).
- Measured spend: $11.2581 ($4.8666 for 75 rewrite calls, $6.3915 for 20 attempts), no attempt of unknown cost.

## 1. What was run

| Setting | Value |
|---|---|
| Repository | cloud-custodian/cloud-custodian; stored run `~/blamingo-runs/cloud-custodian__cloud-custodian/v1` on a Linux VM |
| Prep | `recheck --no-outcomes`, `validate`, `split --seed 20261116 --held-out 0.5`, `rewrite --set heldout --max-cost 5.00 --jobs 3`, 18:52 to 20:34 UTC (`runs/prep-cc.sh`) |
| Tasks | 10463 10481 10487 10512 10622 10636 10650 10656 10668 10673 |
| Labels | `as-written` (statement `PullRequestWithInterface`) and `rewritten` (statement `TicketRewritten`) |
| Variant | none in either arm; no instruction file was loaded in any attempt |
| Agent, model, effort | Claude Code 2.1.326 (every record and session), `claude-opus-5-5`, `medium` |
| Auth | `ApiKey`, source `ANTHROPIC_API_KEY`, every session |
| Remote feature flags | `Off` (decision 113), recorded on the run set and every attempt |
| Limits per attempt | 30 turns, $1.00, 1,980 s; a call 600 s and 8 GB |
| Shell, test command, environment | `ContainerShell`, `NotNamed`, `Prepared` |
| Statement, both arms | ends "This change is pull request #N."; the same interface lines in both |
| Rounds, cells | 1, 20 |
| `--jobs`, cap | 2, $8.00 |
| Engine | prep at main `3edd450`; pilot at main `244aebb`, 20:35 to 21:06 UTC, from the reflog of `~/blamingo-exp2`, as the issue comment states |
| Rewriter | `claude-opus-5-5` through the engine's model call, remote flags `Off`, template `engine/ticket-template.md`, sha256 `aca3b22d8b2486c063cff91c52e7cb6c3537a2169bfe13edbd774cd360405727` on every rewrite, which is the file's hash today |

### The template and the rewrite

`engine/ticket-template.md` holds headings for what should change and why, the behaviour in the cases the ticket names, the exact text a user or caller sees, the public names and what must not change, with `Not stated.` under a heading the ticket does not answer.
Its rules: nothing the ticket does not state or imply, no code, no file to change, no test named (decision 142).
The rewriter sees the ticket as written, the template, and a sealed checkout of the base commit; never the hidden tests, the gold patch or the completed statement.
A rewrite that fails the engine's checks is `Refused` and never told.

### Prep, from `runs/prep-cc.log`

| Step | Result |
|---|---|
| `recheck` | 83 tasks reopened as `Candidate`: 47 from `Rejected(HiddenMessage)`, 35 from `Rejected(HiddenName)`, 1 from `Validated`; 3 more now `Rejected(MessageCannotBeStated)` |
| `validate` | 83 of 83 checked: 81 `Validated`, 2 `Rejected(EnvFailed)` (10968, 11232) |
| `split` | the stored seed and fraction, adding tasks only: 76 working, 89 held out |
| `rewrite --set heldout` | `StoppedByBudget`: 75 calls, $4.8666 of $5.00; 73 `Rewritten`, 2 `Refused`, 14 not started |

The two refusals: 10891, `AddsFixLine` (`- location: us-central1`), and 11074, `LeaksFix` (score 1.0, at least 0.3).
Neither is among the 10 pilot tasks, and `compare` names both as left out of every arm (decision 144).

### The plan, as written on the issue at 18:52 UTC, before any attempt

- Tasks: the 10 lowest-numbered held-out tasks whose rewrite is not `Refused`.
- Outcome: hidden tests, pass or fail, with TestShare beside it.
- Pass conditions to go on to a proof: `rewritten` passes at least as many attempts as `as-written`; a fresh agent reads 4 attempts and finds no failure of ours left unexplained, and no rewrite that leaks the fix or invents a requirement the tests then reward.
- Cannot observe: whether a team's own tickets look like these pull request texts; anything but cloud-custodian; whether a human would fill the template the same way.

### What this setup cannot observe

Beyond the plan's list:

- 9 of the 10 pilot tasks were `Rejected(HiddenName)` or `Rejected(HiddenMessage)` on 2026-11-16 and reopened on 2026-11-17 (each task's `history`); only 10636 was `Validated` before.
  They are tasks whose hidden tests need names or texts the ticket lacks, and both arms got those as interface lines.
- The lowest-numbered tasks are the pull requests that were open longest, whose design may have moved furthest from the ticket (issue #160, item 4; not checked here).
- The template allows no addition, so the rewrite can only reorder and restate the ticket; it cannot test whether a fuller ticket helps.
- Whose work the ground truth is: 0 of the 10 pilot tasks, and 12 of the 165 Validated cloud-custodian tasks, have a pull request body that says Claude wrote or helped write the change (`experiments/zarr-note-rule-2026-11/authorship.py`).

### Files in this folder

`runs/prep-cc.sh` with `runs/prep-cc.log`, and `runs/cc144.sh` with `runs/cc144.log`, copied from `~/blamingo-runs/exp105/`.
The numbers below are from `compare` of the engine at `557cdf5` on a copy of the task files, from `experiments/zarr-note-rule-2026-11/labels.py` on the run folder, and from the rewrite records on each task.

## 2. Every number

| Outcome, 10 matched cells | `as-written` | `rewritten` | Gap | Permutation p | Sign test p |
|---|---|---|---|---|---|
| Hidden tests | 2/10 | 1/10 | -1 | 1.0000 | 1.00 |

| Task | `as-written` | `rewritten` | Hidden tests passed, failed: `as-written` | `rewritten` |
|---|---|---|---|---|
| 10463 | F | F | 12, 3 | 12, 3 |
| 10481 | P | F | 96, 0 | 95, 1 |
| 10487 | F | F | 33, 1 | 33, 1 |
| 10512 | F | F | 114, 2 | 114, 2 |
| 10622 | F | F | 19, 4 | 20, 3 |
| 10636 | P | P | 43, 0 | 43, 0 |
| 10650 | F | F | 68, 3 | 67, 4 |
| 10656 | F | F | 43, 4 | 44, 3 |
| 10668 | F | F | 40, 1 | 39, 2 |
| 10673 | F | F | 80, 64 | 80, 64 |

- 1 task always passed, 8 always failed, and 1 differs, so the comparison rests on one attempt.
- No attempt ended `Errored`, none at the turn limit.
- No gate: cloud-custodian has none in the engine (decision 122).

| Per attempt | `as-written` | `rewritten` |
|---|---|---|
| Measured cost, mean | $0.3366 | $0.3026 |
| Measured cost, range | $0.1959 to $0.6441 | $0.1289 to $0.6888 |
| Turns, mean | 12.7 | 10.4 |
| Seconds the agent ran, mean | 129.5 | 132.4 |
| Seconds with grading, mean | 172.2 | 173.1 |

### TestShare was not computed

The plan put TestShare beside the outcome.
The 20 attempts store per-test results, because the pilot ran at `244aebb`, which has #145.
The tasks do not: the prep validated 9 of them at `3edd450`, before #145 was merged, and 10636 was validated the day before, so none has `fixed_tests`, and `compare --outcome TestShare` prints "no attempts on Validated tasks".
`fixed-tests` on the run would add them, with containers and no model; it was not run, and no TestShare is reported for this pilot.

## 3. The fresh reading

A fresh agent read 4 tasks (10673, 10481, 10463, 10656), as the comment at 21:10 UTC records; the reading itself is not stored.

- Every failure it read is the ticket's: what the tests check is a choice the human made after writing the ticket (a dict shape, a list of states, a key name, a function signature, behaviour added to an existing action), and none of it is in the ticket or the repo.
- Not the setup: the 64 failures of 10673 have many different causes.
- The rewrite leaked nothing, but twice it resolved a stale or self-contradicting ticket the wrong way, and once it invented a "must not change" line that points away from the fix; neither changed an outcome.

## 4. Spend

| Phase | Calls or attempts | Measured cost | Cap |
|---|---|---|---|
| `rewrite --set heldout` | 75 calls | $4.8666 | $5.00 |
| Pilot | 20 attempts | $6.3915 | $8.00 |
| Total for #144 | | $11.2581 | |

The run-set record gives $6.391492 with 0 attempts of unknown cost.
This write-up started no attempt and no model call.

## 5. What the issue comments say that the data does not

- 21:10 UTC: "Cost $6.03" and "Measured spend for #144: $10.90 (rewrites $4.87, attempts $6.03)". The records hold $6.3915 for the attempts and $11.2581 in all.
- 21:10 UTC: "on stored opus working attempts, tickets that lacked nothing passed 42/47 on cloud-custodian and 44/54 on zarr, against 7/22 and 4/16".
  - `tickets --label opus-working` on the stored zarr-python run gives 44 of 56 against 4 of 14 today.
  - The cloud-custodian split rests on a reading of the hidden tests on a scratch copy (decision 141), which no stored run holds; on the stored run `tickets` can split only by interface lines, and gives 49 of 71 for tickets that lacked nothing and no attempt on the others (without 10634's two grades, made before the task was validated again, review B3).
  - The split is circular (issue #160, item 3): the test reader was built and checked on these same failed attempts, then used to split them; on zarr-python the attempts were already given the names and texts the ticket lacked.
  - The cloud-custodian `opus-working` attempts ran on the setup of 2026-11-16: no lint tools in the image, a 2 GB memory limit, failures of the base suite in the container, and the ticket text alone (`experiments/cloud-custodian-opus-2026-11/README.md`).
- 21:10 UTC: "a model that sees only the ticket and the repo cannot add what the ticket's author never wrote, so it is not a fix", and "the fix has to come from the person writing the ticket".
  The first half is true by construction, because the template forbids additions; the second is not tested by this pilot.

## 6. What may be stated, and what may not

May be stated, with this folder as the source:

- On 10 held-out cloud-custodian tasks, with `claude-opus-5-5` at medium effort, the ticket rewritten to the template passed the hidden tests in 1 of 10 attempts and the ticket as written in 2 of 10.
- The rewriter refused 2 of 75 tickets it was asked to rewrite, by the engine's checks for leaks and added fix lines.

May not be stated:

- That rewriting tickets cannot help agents: the template allows no addition, and 10 tasks picked by number, 9 of them reopened that day, carry one differing attempt.
- That only the ticket's author can supply what a ticket lacks: that is the template's rule, not a finding.
- That tickets which lack something fail more often, as a diagnosis: the split quoted on the issue is circular (section 5), and issue #160 shows a blind measure, the size of the human change, splits nearly as well.
- Any TestShare for this pilot: none was computed.

Whether any of the allowed lines goes on the site is Arunjay's decision.
