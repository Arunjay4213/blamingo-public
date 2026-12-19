# Idea 4: a cheaper proof of a fix

Issue #156, part of #147.

## Purpose

Test the claim that a proof of a fix, and the per-area review labels, can run at least 50% fewer attempts and give the same answers as the full design of `prove` (every held-out task, R rounds, both arms).
The method, the pass condition and the known-answer check are in issue #156 and were committed in `aaa511c` (2026-11-17 21:44 UTC) before the check ran.

## Verdict

**Does not work.**
Both cheaper designs failed the known-answer check, so, as the issue fixed in advance, nothing was run on stored data and no stored outcome was read.
Of the stored runs only their structure was listed (labels, task counts, attempt numbers), to name the evaluation data in the issue.

- `OneThenMoreWhereArmsDiffer` (one attempt per task in both arms, more only where the two first grades differ) keeps the false accept rate at or below 1.35%, and at 3 rounds it accepts the rule's own planted effect more often than the full design.
  But for a fix that helps many tasks a little (`VaryingRise`) it accepts a quarter to a half less often: 0.2945 against 0.5575 and 0.657 against 0.900 at 3 rounds.
  It also saves 50% of the attempts only where most tasks always pass or always fail.
- `GroupSequential` (looks after round 2 and round 3, alpha spending) keeps the false accept rate at or below 1.1%, but accepts less often than the full design under every planted effect, and runs 81% to 95% of the full design's attempts.
  It cannot reach 50% by arithmetic: the accept rule needs 2 rounds, so the earliest stop saves 1 round of 3.

## The claim and the designs

| Design | What it runs | Test |
|---|---|---|
| Full | Every task, rounds 1..R, both arms. | The engine's `permutation_test_p`, one stratum per task; accept when the gap is above 0 and p <= 0.05. |
| OneThenMoreWhereArmsDiffer | Attempt 1 of every task in both arms; attempts 2..R in both arms only on tasks whose first two grades differ. | `permutation_test_p` with one stratum per (task, stage). |
| GroupSequential | Rounds 1 and 2; accept if the gap is above 0 and p <= 0.0164; stop for no gain if the gap is 0 or below; else round 3 and accept at p <= 0.0336. | The engine's test at each look. |

Why each keeps the false accept rate:
- `OneThenMoreWhereArmsDiffer`: whether a task goes on depends only on the two first grades as a pair, not on which arm had which.
  Under no effect the two arm labels of stage 1 stay equally likely, and the stage 2 attempts stay exchangeable among themselves, so the test stratified by (task, stage) is exact.
  Pooling both stages of a task into one stratum, as the engine does for a full design, would not be exact: once the first two grades are known to differ, an uneven split of a task's passes is more likely than the hypergeometric says.
- `GroupSequential`: the Lan-DeMets O'Brien-Fleming spending function at information 2/3 gives alpha_1 = 2(1 - Φ(1.96/√(2/3))) = 0.0164; the last look gets alpha_2 = 0.05 - alpha_1 = 0.0336.
  For any two valid p-values P(accept) <= alpha_1 + alpha_2 = 0.05, whatever their correlation.
  Stopping for no gain only removes chances to accept.

Per-area labels (decision 22, at least 5 tasks): after the verdict stages, an area's label is final as soon as every way its open tasks can still end gives the same label; until then the next attempt of its first open task is run.
This gives the full design's label by construction, so the label check tests the code, and only the attempts saved are a finding.

## Known-answer check

Synthetic runs: 30 tasks, 2000 runs per case, seed 20261117, every attempt graded, the cost condition taken to hold.
Baseline pass shares per task come from one of two mixes chosen without looking at stored data: `MostlyFixed` (35% of tasks never pass, 35% always pass, the rest pass with a share from 0.15 to 0.85) and `MostlyVarying` (20%, 20%, the rest).
Planted effects are the engine's two: `NeverToAlways`, the 2 tasks with the lowest share pass every attempt (the effect the accept rule's power is defined on), and `VaryingRise`, every varying task passes 0.3 more often.
A design passes when its accept rate under no effect is at most 0.05 in every case, and under each planted effect is at least the full design's on the same simulated attempts, less 2 paired standard errors.

Accept rate, and attempts as a share of the full design's (label attempts included, on areas of 12, 8, 6 and 4 tasks):

| Rounds | Mix | Effect | Full | OneThen... | GroupSeq. | OneThen... attempts | GroupSeq. attempts |
|---|---|---|---|---|---|---|---|
| 3 | MostlyFixed | None | 0.0140 | 0.0100 | 0.0095 | 0.426 | 0.809 |
| 3 | MostlyFixed | NeverToAlways | 0.2465 | 0.3420 | 0.2030 (fails) | 0.482 | 0.952 |
| 3 | MostlyFixed | VaryingRise | 0.5575 | 0.2945 (fails) | 0.5075 (fails) | 0.443 | 0.930 |
| 3 | MostlyVarying | None | 0.0165 | 0.0135 | 0.0110 | 0.505 | 0.812 |
| 3 | MostlyVarying | NeverToAlways | 0.1610 | 0.2195 | 0.1295 (fails) | 0.552 | 0.929 |
| 3 | MostlyVarying | VaryingRise | 0.9000 | 0.6570 (fails) | 0.8780 (fails) | 0.536 | 0.830 |
| 2 | MostlyFixed | None | 0.0095 | 0.0040 | = Full | 0.572 | 1.000 |
| 2 | MostlyFixed | NeverToAlways | 0.1345 | 0.1155 (fails) | = Full | 0.608 | 1.000 |
| 2 | MostlyFixed | VaryingRise | 0.3720 | 0.1875 (fails) | = Full | 0.583 | 1.000 |
| 2 | MostlyVarying | None | 0.0100 | 0.0090 | = Full | 0.631 | 1.000 |
| 2 | MostlyVarying | NeverToAlways | 0.0980 | 0.1020 | = Full | 0.666 | 1.000 |
| 2 | MostlyVarying | VaryingRise | 0.6980 | 0.4980 (fails) | = Full | 0.656 | 1.000 |

"Fails" marks a rate more than 2 paired standard errors below the full design's; the standard errors are in `known_answer.json`, at most 0.0105.
The labels of the cheaper designs equal the full design's in every one of the simulated runs (for example 4039 of 4039 label sets in the first row), as built.
The no-effect rates of the full design (0.0095 to 0.0165) are below 0.05 because an accept needs the gap above 0, so only one side of the two-sided test can accept.

## Why it fails

- A pair of first attempts that agree (both pass or both fail) carries no information for a permutation test, because swapping its labels changes nothing.
  So skipping the later attempts loses information only on tasks that vary.
- Under `NeverToAlways` the effect sits on 2 tasks that always disagree at attempt 1 (fail against pass), so they always go on.
  Half or more of the noisy varying tasks agree at attempt 1 and are dropped: a task with pass share s in both arms agrees with probability s² + (1 - s)², which is at least 0.5.
  Less noise and the same signal: the cheaper design accepts more often at 3 rounds.
- Under `VaryingRise` the effect is spread over the varying tasks, and half or more of them agree at attempt 1 and are dropped with their part of the effect.
  That removes about half the evidence, and the acceptance falls by a quarter to a half.
- At 2 rounds a task that goes on gets only 1 more attempt per arm, and two strata of 1 attempt per arm are weaker than one stratum of 2, so even the concentrated effect is accepted less often in the `MostlyFixed` mix.
- Skipping attempts is free only on tasks known not to vary, and one attempt per arm cannot tell which tasks those are.

## What else could explain it, and what it does not show

- The synthetic mixes are guesses, not measured from stored runs.
  The saving depends on how many tasks vary; the loss under `VaryingRise` follows from the argument above for any mix with varying tasks, so a different mix moves the numbers, not the direction.
- `VaryingRise` is a choice of planted effect.
  Had the check used `NeverToAlways` alone, `OneThenMoreWhereArmsDiffer` would have passed it at 3 rounds and failed it at 2.
  The 3-round part of this was seen in development (seed 1) and stated in issue #156 before the check; it is not a tested claim.
- The stored-run steps of the pass condition (same verdicts, same labels, attempts saved on stored runs, false accept rate on resampled stored attempts) were not run, so this write-up has no number from a stored run.
- Resampling stored attempts could not have tested a cheaper design fully anyway, because it cannot create new variety: a task whose stored attempts all passed always passes when resampled.

## Next step

A narrower claim can be tested as a new frozen method: for a fix whose gain sits on a few tasks that never pass, `OneThenMoreWhereArmsDiffer` at 3 rounds accepts at least as often with about half the attempts.
That needs its own issue, a fresh seed, and the stored-run steps above.
It would also need a reason to expect that a fix's gain is concentrated, because a design that loses half its acceptances on a spread gain would reject good fixes.

## Run

```
python3 -I known_answer.py 20261117 2000 > known_answer.json
```

It takes about 20 seconds, makes no model call and reads no stored run.
`designs.py` imports the engine from `engine/src` in this repo, read-only.

## Verify

`jq .checks known_answer.json` prints, for each cheaper design, whether it passed each part of the check and which cases failed.

## Contracts

- `designs.py`: the three designs, the accept rule for a design that does not run every cell (`verdict`), and the label procedure. A task is `{"id", "base": [cell]*R, "fix": [cell]*R}`, a cell is `("P" | "F" | "E", cost or None)` or `None` for no attempt.
- `known_answer.json`: per case, the accept rate of each design, the paired counts and standard errors, the attempts as a share of the full design's, and the label agreement.
- Nothing else in the repo reads these files.

## Known issues

- `designs.verdict` was written for the stored-run steps and has never run, because the known-answer check failed first; no stored-run script was written.
- Spend: $0.
