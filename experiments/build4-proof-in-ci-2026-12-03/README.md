# Build 4: proofs with a real model inside the vault's CI, 2026-12-03

One task went through the vault repo's CI with the real model at every step: the ticket read, the suite written and sealed with the rules to prove chosen, and the judge proving those rules with the real Lean after a `Passed` verdict.
It is the first proof a model made inside the vault's CI.

## Setup

| Part | State |
|---|---|
| Server | Live on a Linux VM, `main` at `43ad64a`. |
| Vault repo | `main` at `9929c62`, with the template and the auditor at `2819d73` (after the auditor recorded every spend, #379). |
| Model | Claude on Foundry, through the vault's `FOUNDRY_ENV` secret; no prepared replies. |
| Cap | $3.00 for the task (`cap_usd_per_task`, decision 213). |
| Target | Two orphan branches of `Arunjay4213/blamingo`: `blamingo-e2e/proof-base` (`b11e3b5`, `fee` not written) and `blamingo-e2e/proof-good` (`c4880c0`, `fee` written), made by `push.sh` from `fixture/`. The ticket and the code are those of `auditor/sample/proof_in_judge.sh`. |
| Driver | `drive.py`, a client of the server's `/connector` API with a connector token that names no fixture: it posts the ticket, answers every question with no answer, waits for the seal, posts the good head, and waits for the judge. Every call and answer is in `calls.jsonl`. |

## Result

`output.txt` holds the driver's output; the vault's runs were read back from GitHub.

| Vault run | Conclusion | Time (UTC) | Measured spend |
|---|---|---|---|
| start `t20261203-2` | success | 05:09:58 to 05:11:02 | $0.087684 |
| seal | success | 05:11:13 to 05:12:19 | $0.04652 |
| judge (good head) | success | 05:12:28 to 05:15:55 | $0.1356 |
| Total | | | $0.269804 |

- The read gave the ticket's four sentences as requirements and one question (the wording of the `ValueError`), which was left unanswered, so it got no test.
- The seal chose three rules to prove, all about `shipping.fee`: R1, R2 and R3.
- The judge gave `Passed` with no failed behaviour, and the proofs ended:

| Rule | Sentence | Level | What it means |
|---|---|---|---|
| R3 | A negative total is refused with ValueError. | Proved | Lean accepted a proof about a translation of `fee` that answered as the change's code on every generated input. |
| R2 | From a total of 100, fee(total) returns 0. | PropertyTested | No proof held, and the rule held on the change's code for every generated input. |
| R1 | fee(total) in shipping.py returns 5 for a total below 100. | BehaviourTested | The rule did not hold on every generated input. |

R1's level is a finding about the ticket, not a fault of the code: a negative total is below 100, and the ticket's own R3 says it is refused, so read alone R1 is false for negative totals.
The sealed tests and the verdict are not affected; only the strength of R1's evidence is.

## What this run cannot show

- How often a proof is found: one task, one run; the auditor's sample of the same function reached `Proved` on one run and `PropertyTested` on another (`auditor/README.md`).
- A person's answers: the one question was left unanswered by the driver.
- A real repo: the target is a five-line function.
- The check on a pull request for this task: the change was posted through the API, not a pull request.
