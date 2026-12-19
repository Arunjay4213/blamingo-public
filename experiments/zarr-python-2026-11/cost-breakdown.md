# Where the cost rise of the instruction files comes from

An addendum to `README.md` in this folder, for issue #43 (item 7 of the review in issue #42).
No agent ran for it.
Every number comes from the stored attempts of the zarr-python run `v1` and the conan run `v1`, read by `cost_breakdown.py`.

```sh
python3 -I cost_breakdown.py ~/blamingo-runs/zarr-developers__zarr-python/v1 heldout-none heldout-generic heldout-diagnosed --cells 4387,4201,4146
python3 -I cost_breakdown.py ~/blamingo-runs/conan-io__conan/v1 heldout-none heldout-generic heldout-diagnosed
```

The script counts the cells that are Graded in all three arms: 75 cells on 26 tasks for zarr-python, 93 cells on 31 tasks for conan.
Token counts are the totals of Claude Code's result line, which the engine stores on each attempt.
A request is one call to the model, counted from the saved transcript.

## Finding

1. **The file itself costs under 1% of an attempt.**
   It is 170 to 861 tokens.
   It is passed with `--append-system-prompt-file`, and it did not break the prompt cache: in all 336 matched attempts with a file, the first request read the system prompt, the tools and the file from the cache, and only the task text (about 1,300 to 2,000 tokens) was written, the same as without a file.
   Every later request reads the file again at the cache read price, which comes to $0.00002 to $0.00015 per attempt.
2. **The rise is the agent doing more work when it has a file.**
   Turns rose by 7% to 21%, output tokens by 10% to 26%, and every extra request reads the whole conversation so far again.
   This is a product finding: an instruction file is not free, and three of the four files raised the cost in more than 80% of the tasks.
3. **On zarr-python a price step makes the mean jump.**
   Every attempt with a request above about 100,000 prompt tokens cost more than its tokens at the prices that fit all other attempts exactly, by up to three times.
   17 of 225 matched zarr attempts are of this kind (16 above the mark in tasks 4342, 4376, 4387 and 4410, and one explained under "Records that do not add up"), and none of 279 conan attempts.
   This part is 24% of the generic file's rise and 56% of the diagnosed file's.
   The rule that sets the price above the mark was not looked up; only the stored costs show it.
4. **The mean cost of one arm is noisy by more than the 5% tolerance.**
   The same tasks under the same arm gave these means per round: zarr diagnosed $0.0302, $0.0218, $0.0345 (the largest is 58% above the smallest), zarr generic 17%, zarr no file 10%, conan 2% to 16%.
5. **Nothing else explains it.**
   No matched attempt lacks a measured cost in any arm.
   Attempts that ended at the turn limit did not rise with a file (zarr 11, 12 and 8 of 75; conan 7, 4 and 4 of 93).
   Test calls rose only with the zarr generic file.
   Uncached input is about 30 tokens per attempt in every arm.

## Numbers

Prices per million tokens, fitted on the attempts with small requests and exact to the last digit on them: input $0.10, cache write $0.20, cache read $0.01, output $0.50.
All cache writes are of the one-hour kind.

Mean per matched attempt:

| Repo | Arm | Cost | Turns | Requests | Test calls | Cache write tokens | Cache read tokens | Output tokens | Cost above the fitted prices | At the turn limit |
|---|---|---|---|---|---|---|---|---|---|---|
| zarr-python | `heldout-none` | $0.0237 | 20.5 | 15.6 | 2.27 | 36,130 | 557,962 | 14,362 | $0.00368 | 11 |
| zarr-python | `heldout-generic` | $0.0294 | 24.7 | 18.3 | 2.68 | 42,776 | 689,628 | 17,736 | $0.00505 | 12 |
| zarr-python | `heldout-diagnosed` | $0.0289 | 22.7 | 16.3 | 2.24 | 39,991 | 613,737 | 16,305 | $0.00656 | 8 |
| conan | `heldout-none` | $0.0122 | 16.7 | 13.1 | 2.23 | 23,716 | 315,535 | 8,530 | $0 | 7 |
| conan | `heldout-generic` | $0.0150 | 18.7 | 14.6 | 2.26 | 27,920 | 402,045 | 10,757 | $0 | 4 |
| conan | `heldout-diagnosed` | $0.0133 | 17.9 | 13.6 | 2.22 | 25,745 | 345,401 | 9,343 | $0 | 4 |

The rise against `heldout-none`, split by what was billed:

| Repo | File | Cost | Turns | Cache writes | Cache reads | Output | Above the fitted prices | Carrying the file | Tasks dearer, cheaper |
|---|---|---|---|---|---|---|---|---|---|
| zarr-python | generic, 835 tokens | +24.1% | +20.6% | 23% of the rise | 23% | 30% | 24% | 3% of the rise, 0.6% of the baseline cost | 24, 2 |
| zarr-python | diagnosed, 861 tokens | +21.9% | +10.6% | 15% | 11% | 19% | 56% | 3%, 0.6% | 23, 3 |
| conan | generic, 688 tokens | +23.2% | +12.2% | 30% | 31% | 39% | 0% | 4%, 0.8% | 25, 6 |
| conan | diagnosed, 170 tokens | +9.1% | +7.3% | 37% | 27% | 37% | 0% | 2%, 0.2% | 17, 14 |

At the fitted prices alone, without the step, the zarr rise is +21.7% (generic) and +11.5% (diagnosed).

## Paired attempts of the same task

Cost, turns, requests, test calls and the largest request in prompt tokens.

| Task | Round | No file | Generic | Diagnosed |
|---|---|---|---|---|
| 4387 | 1 | $0.1417, 31, 30, 8, 117,831 | $0.1310, 55, 30, 5, 110,826 | $0.2391, 56, 25, 3, 138,447 |
| 4387 | 2 | $0.1341, 52, 28, 4, 115,903 | $0.1642, 49, 24, 4, 119,833 | $0.0935, 39, 24, 3, 103,979 |
| 4387 | 3 | $0.2041, 31, 30, 4, 127,425 | $0.2416, 53, 28, 4, 136,526 | $0.2654, 51, 24, 3, 147,057 |
| 4201 | 1 | $0.0067, 11, 7, 1, 22,890 | $0.0163, 26, 16, 2, 38,545 | $0.0131, 20, 12, 1, 38,431 |
| 4201 | 2 | $0.0131, 16, 13, 3, 36,741 | $0.0238, 24, 16, 2, 62,083 | $0.0076, 12, 7, 1, 26,185 |
| 4201 | 3 | $0.0069, 11, 6, 1, 24,720 | $0.0183, 22, 12, 2, 49,226 | $0.0192, 21, 15, 2, 47,538 |
| 4146 | 1 | $0.0066, 11, 8, 1, 21,529 | $0.0089, 17, 11, 2, 24,274 | $0.0094, 19, 14, 1, 24,016 |
| 4146 | 2 | $0.0037, 8, 7, 1, 14,164 | $0.0083, 16, 10, 1, 22,616 | $0.0050, 7, 5, 1, 21,230 |
| 4146 | 3 | $0.0031, 7, 5, 1, 12,995 | $0.0111, 13, 11, 3, 32,478 | $0.0038, 8, 7, 1, 15,199 |

- Task 4387 is above the price step in all nine attempts, and its cost runs from $0.09 to $0.27 inside one arm.
  Its three attempts are 24% to 28% of each arm's spend on the 75 matched attempts.
- In 4201 and 4146, which are small tasks, the attempts with the generic file take about twice the turns in every round, and those with the diagnosed file in 3 of 6, with one to three test calls in every arm.
  The extra turns are mostly reading and editing, not testing.

## Records that do not add up

- zarr-python 4483, generic, round 2: the transcript has two result lines, because a background task woke the session after its first result.
  The stored cost ($0.0153) is the total, and the stored token counts are those of the last line only.
  It is the only one of the 504 matched attempts.
- The turn count that Claude Code reports is not the number of requests (20.5 against 15.6 in the baseline), so both are shown.

## What this means for the cost condition

Recorded in `docs/DECISIONS.md`, decision 56.
The tolerance stays at 5%, since carrying the file costs under 1% and the rest is real extra work.
The mean alone no longer rejects, because one arm's mean moves by more than the tolerance between rounds: the rise must also show across tasks, by a sign test over the tasks' mean costs.
With that rule both zarr-python files and the conan generic file still fail on cost, and the conan diagnosed file (+9.1%, dearer in 17 tasks and cheaper in 14) does not.
