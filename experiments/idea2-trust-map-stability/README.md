# Idea 2: is the trust map stable enough to act on

Issue #152, part of #147.
No model calls, no agent runs, cost $0.

## 1. Claim

An area's measured pass rate on some of its tasks predicts its pass rate on its other tasks, so the review rule of decision 22 ("Agent can merge on its own" and the rest) is a real decision and not noise.
Simplest direct way to see it: split each area's tasks into two random halves, compute the area's pass rate and review-rule label on each half, and see whether the areas rank the same way and get the same label on both halves.

## 2. Method, frozen before any evaluation outcome was read

- Area and task pass are the engine's own (`engine/src/blamingo_engine/result.py`, imported, not copied): a task counts in its main area (`main_area`), and it passes when every graded attempt under the label passed (`task_outcome`, decision 47). A `NeverGraded` or `NotRun` task is left out. The label is `merge_rule_label` (decision 22, with the minimum of 5 tasks of decisions 52 and 99).
- Areas are named `<repo>:<area>` and pooled across the repos of one data set.
- A qualifying area has at least 10 counted tasks, so each half has at least 5. The halves hold floor(N/2) and ceil(N/2) tasks.
- 2000 random splits, seed 20261117. Per split: the Spearman rank correlation (average ranks for ties) of the half-A and half-B rates over the qualifying areas, and per qualifying area whether the two halves get the same label. A split where one half's rates are all equal has no correlation and is counted apart.
- Data sets, never mixed:
  - Primary, opus: label `opus-working` on cloud-custodian and zarr-python, working set only.
  - Secondary, haiku: label `baseline`, working set only, on conan, zarr-python, moto and cloud-custodian. These ran with the old statements, prompts and harness. No held-out label is read.
- Secondary and descriptive only: a time split, each area's tasks ordered by merge time (`pr.merged_at`), earlier half against later half.

### Pass condition

Per data set:

| Part | Pass | Cannot tell |
|---|---|---|
| Correlation | median Spearman over the splits at least 0.5 | fewer than 4 qualifying areas |
| Label | over all (qualifying area, split) pairs, the same label on both halves in at least 70% | no qualifying area |

Works when both parts pass, does not work when either part fails, cannot tell otherwise.

### How many tasks per area it takes

- Label part, exact, no simulation: for a true area rate p and n tasks, the chance that two independent halves of n tasks get the same label, and the chance that n tasks give the label of the true rate.
- Correlation part, simulated: 6 areas with true rates evenly spaced over a wide (0.3 to 0.95), a medium (0.5 to 0.9) and a narrow (0.7 to 0.9) spread; 200 data sets per cell, each split 200 times as above. Also with each data set's own observed rates of areas with at least 5 tasks as the true rates; observed rates hold noise, so this overstates the spread and understates the tasks needed.
- False pass by chance: every area at the same true rate 0.8.

## 3. Known-answer check: passed

Synthetic tasks, every id and path marked `SYNTHETIC`, in the shape of stored task files and run through the same code (`stability.py known-answer`, output in `output/known-answer.txt`).

| Check | Result |
|---|---|
| KA1: 6 areas of 40 counted tasks, planted rates 0.20, 0.40, 0.60, 0.75, 0.85, 0.97, with tasks whose main area must be found, tasks with an `Errored` attempt, a re-run attempt, `NeverGraded` and `Rejected` tasks | counted tasks and passes per area equal the generated ones exactly |
| KA1: each recovered rate within 3 standard errors of the planted rate | 6 of 6 |
| KA1: median split-half Spearman at least 0.8 | 0.899 |
| KA1: each area's label agreement within 0.03 of its exact hypergeometric value | 6 of 6 (largest gap 0.017) |
| KA2: 6 areas all at 0.80, 20 data sets: mean of the median Spearman between -0.15 and 0.15 | 0.088 |
| Every split's halves disjoint and complete | asserted on every area of every split |

In KA2, 1 of the 20 null data sets had a median of 0.52, so a pass of the correlation part can happen with no real difference between areas; section 4 gives how often.

## 4. How many tasks it takes (from `stability.py simulate`, output in `output/simulate.txt`)

### Label part, exact

n is tasks per half, or tasks behind a label; "from n" is the smallest n from which the chance stays at or above the bar up to 200.

| True area rate | Its label | Two halves get the same label, at least 0.7, from n | n tasks give the true label, at least 0.7, from n | at least 0.9, from n |
|---|---|---|---|---|
| 0.50 | Not ready for agents yet | 8 | 5 | 12 |
| 0.60 | Not ready for agents yet | 28 | 11 | 45 |
| 0.70 | A human approves each change | never up to 200 | never up to 200 | never up to 200 |
| 0.80 | A human approves each change | 34 | 17 | 44 |
| 0.85 | A human approves each change | 61 | 32 | 93 |
| 0.90 | Agent can merge on its own | never up to 200 | never up to 200 | never up to 200 |
| 0.95 | Agent can merge on its own | 20 | 10 | 40 |
| 0.97 | Agent can merge on its own | 10 | 5 | 20 |

An area whose true rate sits on a threshold (0.70 or 0.90) flips label about half the time at any size.

### Correlation part, simulated, 6 areas

Mean over 200 data sets of the median Spearman, by tasks per half:

| Spread of true rates | 5 | 10 | 15 | 20 | 30 | 40 | 60 | 80 | Reaches 0.5 at n per half |
|---|---|---|---|---|---|---|---|---|---|
| wide, 0.3 to 0.95 | 0.626 | 0.814 | 0.871 | 0.911 | 0.947 | 0.961 | 0.981 | 0.992 | 5 |
| medium, 0.5 to 0.9 | 0.358 | 0.566 | 0.680 | 0.765 | 0.836 | 0.880 | 0.920 | 0.937 | 10 |
| narrow, 0.7 to 0.9 | 0.177 | 0.230 | 0.346 | 0.415 | 0.559 | 0.612 | 0.742 | 0.781 | 30 |

### False pass by chance, every area at 0.8

| Areas | 10 per half | 20 per half |
|---|---|---|
| 4 | 0.183 | 0.133 |
| 5 | 0.077 | 0.107 |
| 6 | 0.060 | 0.047 |
| 8 | 0.027 | 0.017 |

With 4 or 5 areas the correlation part passes in 8% to 18% of data sets where the areas do not differ at all.

## 5. Evaluation

Read once, after the method was committed and pushed as 3e36db3 at 2026-11-17 21:44 UTC (on the branch as 52c7c45 after a rebase, with the same author time).
Output in `output/evaluate-opus.txt`, `output/evaluate-haiku.txt` and the matching JSON.

### Opus, `opus-working`, cloud-custodian and zarr-python

73 tasks with attempts, 71 with a counted Pass or Fail (zarr-python 4218 has no graded attempt, and cloud-custodian 10634 only grades made before the task was validated again).
`task_outcome` leaves such grades out since review B3; the older count included 10634's, which made `tools/c7n_azure` 0/5, and in the haiku set zarr-python 4206 and 4218's, which made `zarr/core` 8/17 and `zarr/storage` 5/9.

| Area | Passed / tasks | Label on all its tasks |
|---|---|---|
| cloud-custodian `c7n/resources` | 15/19 | A human approves each change |
| zarr-python `zarr/core` | 10/16 | Not ready for agents yet |
| zarr-python `zarr/storage` | 6/9 | Not ready for agents yet |
| cloud-custodian `tools/c7n_gcp` | 2/5 | Not ready for agents yet |
| zarr-python `zarr/api` | 4/5 | A human approves each change |
| 5 more areas, among them cloud-custodian `tools/c7n_azure` at 0/4 | 1 to 4 tasks each | Not measured, so not ready |

| Measure, 2000 splits | Value | Pass condition | Part |
|---|---|---|---|
| Qualifying areas (10 or more tasks) | 2 | at least 4 for the correlation part | |
| Median Spearman | 1.0, from 2 areas, where Spearman can only be -1 or 1 (mean 0.495) | at least 0.5 | cannot tell |
| Same label on both halves, pooled | 0.538 | at least 0.70 | fail |
| `c7n/resources`, same label | 0.695 (exact hypergeometric 0.697) | | |
| `zarr/core`, same label | 0.381 (exact 0.392) | | |
| Time split, earlier against later half | `c7n/resources` 7/9 and 8/10, same label; `zarr/core` 6/8 and 4/8, labels differ | descriptive | |

Verdict for opus, by the frozen rule: does not work (label part fails, correlation part cannot tell).

### Haiku, `baseline`, conan, zarr-python, moto and cloud-custodian

156 tasks with attempts, 151 with a counted Pass or Fail.
moto spreads its 37 tasks over 27 areas with at most 3 tasks each, so no moto area has a label.

| Qualifying area | Passed / tasks | Label on all | Same label on both halves (exact) |
|---|---|---|---|
| cloud-custodian `c7n/resources` | 9/17 | Not ready for agents yet | 0.847 (0.847) |
| zarr-python `zarr/core` | 8/16 | Not ready for agents yet | 0.864 (0.868) |
| conan `conan/tools` | 8/14 | Not ready for agents yet | 0.417 (0.408) |
| conan `conan/api` | 7/12 | Not ready for agents yet | 0.759 (0.758) |
| conan `conan/internal` | 3/12 | Not ready for agents yet | 1.000 (1.000) |

| Measure, 2000 splits | Value | Pass condition | Part |
|---|---|---|---|
| Qualifying areas | 5 | at least 4 | |
| Median Spearman | 0.051 (mean 0.031; 9% of splits at 0.5 or more) | at least 0.5 | fail |
| Same label on both halves, pooled | 0.777 | at least 0.70 | pass |
| Time split | Spearman 0.154; 4 of 5 areas keep their label (`conan/tools` 5/7 then 3/7 changes) | descriptive | |

Verdict for haiku, by the frozen rule: does not work (correlation part fails).
The label part passes only because 4 of the 5 areas are far below 70%, so both halves say "Not ready for agents yet"; an area near a threshold (`conan/tools`, 57%) flips in 58% of splits.

### Tasks it takes, with each data set's own area rates as true rates

From `observed-simulation`, areas with at least 5 tasks, mean of the median Spearman over 200 data sets:

| True rates from | Areas | 5 | 10 | 15 | 20 | 30 | 40 | 60 | 80 | Reaches 0.5 at n per half |
|---|---|---|---|---|---|---|---|---|---|---|
| opus | 5 | 0.363 | 0.566 | 0.656 | 0.721 | 0.798 | 0.847 | 0.892 | 0.892 | 10 |
| haiku | 9 | 0.230 | 0.344 | 0.422 | 0.515 | 0.635 | 0.679 | 0.764 | 0.818 | 20 |

The opus figure rests on rates from 5-task areas (`tools/c7n_gcp`, `zarr/api`), so it overstates the spread the most.

## 6. Verdict

**Does not work at the sizes the stored runs have.**
With 8 to 10 tasks per half, the review-rule label of an opus area is the same on two halves of its own tasks in 54% of splits, against the 70% the claim needs, and the haiku areas do not rank the same way on two halves (median Spearman 0.05, against 0.5).
How many tasks it would take is a property of the rule, not of these runs (section 4):
- For the label: from 34 tasks per half (about 68 per area) for an area truly at 80%, 61 per half at 85%, 20 per half at 95%, and never for an area that sits on 70% or 90%.
- For the ranking: from about 10 tasks per half when areas differ widely (rates 0.5 to 0.9) to 30 per half when they do not (0.7 to 0.9), and 20 per half with the haiku areas' own rates.
- The largest area in these data sets has 19 tasks.

## 7. What else could explain it

- Small samples, not unstable areas. The opus label agreement equals the exact value from the counts alone (0.695 against 0.697, 0.381 against 0.392), so the failure is what 9 or 10 tasks per half give near a threshold. The data cannot tell whether an area's true rate is stable over time; they show that 20 or fewer tasks cannot pin it down well enough for a three-band label.
- Areas near a threshold. `zarr/core` at 62% and `c7n/resources` at 79% are within one or two tasks of 70% on a half, and the rule's bands are 20 points wide. A rule with fewer bands, or one that says how sure it is, would flip less; this test does not measure that.
- Areas that do not differ. The 5 qualifying haiku areas lie between 25% and 58%. If their true rates are close, no sample size makes them rank the same way, and a correlation near 0 is the right answer, not a failure of measurement. The data cannot tell this apart from too few tasks.
- Pooling repos. Correlations are over areas of different repos, so a repo effect could raise them; here the correlation is near 0 anyway.
- The haiku label pass is near the default answer: when every area is far below 70%, "Not ready" on both halves needs no measurement.
- With 4 or 5 areas, the correlation part passes by chance in 8% to 18% of data sets with no real difference (section 4), so a pass on so few areas would also have been weak.

## 8. What the setup cannot observe

- Time: random halves are exchangeable, while the product predicts future tasks from past ones. The time split is one split per area and only partly covers this.
- Half size: each half holds half an area's tasks, so a label on all of them is somewhat more stable than measured here; the exact tables in section 4 give the full-size figures.
- One model and one harness setting per data set. The haiku runs used the old statements, prompts and harness.
- Only Validated tasks: a real stream of pull requests includes tasks Validate rejects.
- Whether an agent change merged under the rule is right beyond the hidden tests.
- A task passes only when every attempt passed, so rates depend on the number of attempts per task (2 attempt numbers per task in every label used here; a re-run after an error replaces the earlier try).

## Run

From `engine/`, with copies of the stored runs (never the runs under `~/blamingo-runs`):

```
uv run python ../experiments/idea2-trust-map-stability/stability.py known-answer
uv run python ../experiments/idea2-trust-map-stability/stability.py simulate
uv run python ../experiments/idea2-trust-map-stability/stability.py evaluate opus <copy of cloud-custodian v1> <copy of zarr-python v1>
uv run python ../experiments/idea2-trust-map-stability/stability.py evaluate haiku <copies of conan, zarr-python, moto, cloud-custodian v1>
uv run python ../experiments/idea2-trust-map-stability/stability.py observed-simulation ../experiments/idea2-trust-map-stability/output/evaluate-opus.json
```

Each command writes its JSON to `output/`.
