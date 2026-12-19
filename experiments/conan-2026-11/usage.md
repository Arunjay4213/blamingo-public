# Usage

Cap for all agent attempts in this experiment: $10.00, model `haiku`.
Costs are the engine's measured cost per attempt, summed per command in `run-set.log`.

| Command | Label | Attempts | Cap handed out | Measured spend |
|---|---|---|---|---|
| pilot, first 6 working tasks | `baseline` | 6 | $1.00 | $0.0503 |
| working set, rest of 2 attempts | `baseline` | 86 | $1.50 | $0.7889 |
| held-out, rounds 1, 2, 3 | `heldout-none` | 31 + 31 + 31 | 3 x $0.60 | $0.3971 + $0.3643 + $0.3701 = $1.1315 |
| held-out, rounds 1, 2, 3 | `heldout-generic` | 31 + 31 + 31 | 3 x $0.60 | $0.4667 + $0.4296 + $0.4974 = $1.3937 |
| held-out, rounds 1, 2, 3 | `heldout-diagnosed` | 31 + 31 + 31 | 3 x $0.60 | $0.4091 + $0.4174 + $0.4083 = $1.2348 |
| working set, 2 attempts | `working-diagnosed` | 92 | $1.50 | $0.8901 |

Caps handed out in total: $9.40 of $10.00.
Measured in total: $5.4893 for 463 attempts, all `Graded`.
No command stopped on its cap.
