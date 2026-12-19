# Usage

Cap for all agent attempts in this experiment: $20.00, model `haiku` (the issue said $30.00; the lead lowered it at 08:50 UTC, when the conan experiment got $10.00).
Costs are the engine's measured cost per attempt (Claude Code `total_cost_usd`), summed per command in `run-set.log`.
Times are UTC on 2026-11-16.

| Start | Command | Label | Attempts finished | Cap | Measured spend | Unknown cost |
|---|---|---|---|---|---|---|
| 08:35 | pilot, 6 working tasks, 1 attempt | `baseline` | 6 | $3.00 | $0.0761 | 0 |
| 08:45 | check that the instruction file reaches the agent | `infra-canary` | 1 | $0.50 | $0.0066 | 0 |
| 08:46 | working chunk 1 | `baseline` | 37 | $3.00 | $0.7907 | 0 |
| 09:28 | working chunk 2 | `baseline` | 16 | $3.00 | $0.2338 | 0 |
| 09:42 | working chunk 3 | `baseline` | 11 | $3.00 | $0.1143 | 2 |
| 10:14 | working chunk 4 | `baseline` | 6 | $3.00 | $0.0808 | 0 |
| 10:23 | rerun of timed-out attempts, stopped by hand | `baseline` | 1 | $3.00 | $0.0000 | 1 |
| 10:35 | held-out chunk 1 | `heldout-none` | 45 | $3.00 | $0.7543 | 0 |
| 11:15 | held-out chunk 2 | `heldout-none` | 15 | $3.00 | $0.1820 | 0 |
| 11:49 | held-out chunk 2 again (script bug), reran 4340 #1 and #2 | `heldout-none` | 2 | $3.00 | $0.0398 | 0 |
| 11:52 | held-out chunk 1 | `heldout-diagnosed` | 51 | $6.00 | $1.0401 | 0 |
| 12:23 | held-out chunk 2 | `heldout-diagnosed` | 18 | $6.00 | $1.0837 | 0 |
| 12:43 | held-out chunk 3 | `heldout-diagnosed` | 9 | $6.00 | $0.1392 | 0 |
| 12:53 | the 6 held-out tasks the script bug left out | `heldout-none` | 18 | $6.00 | $0.9287 | 0 |
| 13:21 | held-out chunk 1 | `heldout-generic` | 51 | $6.00 | $1.1376 | 0 |
| 13:59 | held-out chunk 2 | `heldout-generic` | 18 | $6.00 | $0.9959 | 0 |
| 14:21 | held-out chunk 3 | `heldout-generic` | 9 | $6.00 | $0.1389 | 1 |
| 14:56 | working chunk 1 | `working-diagnosed` | 44 | $6.00 | $0.9856 | 0 |
| 15:30 | working chunk 2 | `working-diagnosed` | 22 | $6.00 | $0.2849 | 0 |
| 15:43 | working chunk 3 | `working-diagnosed` | 10 | $6.00 | $0.8366 | 0 |

Per label, from the attempt records (`outcomes.py`):

| Label | Attempts | Graded | Errored | Measured spend | Unknown cost |
|---|---|---|---|---|---|
| `baseline` | 77 | 72 | 5 | $1.2957 | 3 |
| `heldout-none` | 80 | 77 | 3 | $1.9048 | 0 |
| `heldout-generic` | 78 | 76 | 2 | $2.2724 | 1 |
| `heldout-diagnosed` | 78 | 78 | 0 | $2.2630 | 0 |
| `working-diagnosed` | 76 | 74 | 2 | $2.1071 | 0 |
| `infra-canary` | 1 | 1 | 0 | $0.0066 | 0 |
| Total | 390 | 378 | 12 | $9.8497 | 4 |

- Measured in total: $9.8497 for 390 attempts.
  The per-command column sums to $9.8496; the last digit differs by rounding.
- 4 attempts have no cost: Claude Code was killed before it reported one (3 at the 900 s limit, 1 stopped by hand).
  Counting each at its $1.00 per-attempt limit, as the engine's cap does, gives an upper bound of $13.8497, under the $20.00 cap.
- 6 more attempts that ended `Errored(AgentTimeout)` have a measured cost.
  Their transcripts hold a result line, with the cost so far, from before the kill.
  In the two read to the end (4340 `heldout-none` #1 and 4581 `baseline` #2) the agent had ended its turn while a test run it had started was still going.
  That cost leaves out anything the session used after the line, so it is a lower bound for those 6.
- No command stopped on its cap.
- The run-set cap was $3.00 per command until 10:38 UTC and $6.00 after, so that a few attempts killed at the time limit, each counted at $1.00, could not end a chunk early.
  Commands ran one at a time.
