# The end-to-end run after the judge's time limits, 2026-12-08

The run of `../build2-e2e-2026-12-07c/` repeated after PR #474 (#467, #476: unreached edits skipped, edits in parallel under time budgets, compiled files never run), PR #471 (could-not-judge check) and PR #477 (Re-run re-judges), with the vault repo's `main` rebuilt by `vault-repo/setup.sh` at `b22049c`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-08 --with-pull-requests` |
| Main | `f35bc27`, from 03:55:10 to about 04:05 UTC |
| Server | deployed at `327935e` |
| Tasks | `t20261208-1` (protocol `2026-07-28`), `t20261208-2` (legacy elicitation) |
| Result | every check held (`output.txt`) |

At both protocols the form reached the client through its channel, the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`.
The good certificate's deliberate edits: 3 caught, none missed; the counts `not_reached` and `timed_out` are written only when not zero, so they are absent here.
On GitHub the pull request from `blamingo-e2e/bad` (#383) got a `failure` check and the one from `blamingo-e2e/good` (#385) a `success` check.
The client's transcripts hold no line of the tests, no test name and no ciphertext, and the vault's collaborators, deploy keys and secret names are unchanged (`access.txt`).

## What this cannot show

The same limits as `../build2-e2e-2026-12-03/README.md`.
The fixture is one module at the top of the workspace, so this run does not reach the case build 5 hit: a real repo whose judge runs many edits.
That case is judged when PR #461 is judged again on GitHub's runner.
No path here ends without a verdict, so the could-not-judge check and Re-run are not exercised; the could-not-judge check was seen live on PR #461 (`timed_out`, 02:07 UTC).
