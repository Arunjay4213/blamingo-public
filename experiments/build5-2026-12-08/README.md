# Build 5 judged: PR #461 passes its sealed tests, 2026-12-08

Build 5 (#437) is the first task run by a person through the whole product: Arunjay, in a real interactive Claude Code session with the connector, on this repo.
Task `t20261207-9`: the read on 2026-12-07 ($0.64), the form answered in the editor, sealed with 4 behaviours ($0.39), and the coding agent's pull request #461, "Server: honour GitHub's Retry-After when it limits the rate (#437)", head `5146df9738a048738d9c7afd572d1bb012d0b16b`.

## The judge runs

| Vault run | Started (UTC) | Judge | End |
|---|---|---|---|
| `cdd770d2cd6f649c` | 2026-12-08 00:04 | before #474 | cancelled by the job's 60-minute limit; the server posted `failure` |
| `f81d7eaf260fd25a` | 01:06 | before #474 | cancelled at 02:07; the server, by then at #471, posted `timed_out`, "Blamingo could not judge this change" |
| `0e659655e0024338` | 08:49 | after #474 and #499 | `Passed`; the check `success`, "Passed: the sealed tests pass", at 09:04:29 |

The third run was started by Re-run on the `Blamingo` check (#477), sent as BlamingoApp with `/var/tmp/blamingo-orch/rerequest_check.py`, since GitHub refuses a person's token on that call (404); the live server accepted `check_run.rerequested` and judged the same head.
The task used 3 of its 5 attempts, and the judges spent $0 (no rule to prove).

## The judge's progress lines on GitHub's runner

```
judge: sealed tests on the change: Passed, 10 tests, 99 s
judge: edits: 150 found, 134 in files the sealed run never opened, 16 to run, 2 at a time, each stopped after 328 s, none started after 2299 s
judge: edits: Ran: 16 run (14 noticed, 2 unnoticed), 0 not run, 134 not reached, 0 timed out, in 783 s
judge: proofs: NoRuleToProve, 0 tried, 0 s
```

The 2 edits the sealed tests missed negate the conditions at `server/src/blamingo_server/github.py:238` and `:245` in `api_request`, the same 2 the Linux VM reproduction found (`../judge-time-2026-12-08/`).

## What this cannot show

The ticket asked nothing of the person (`questions: []`), so the form held no question; a task with real open questions through a person's editor is not yet run.
No rule was sealed for a proof, so the proof path did not run on this repo.
