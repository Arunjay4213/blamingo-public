# The end-to-end proof of the vault's run colours, 2026-12-09

The run of `../build2-e2e-2026-12-09f/` repeated after PR #595 (#594, decision 222: a vault run is green when its job reaches an outcome, red only when the job itself breaks), with the vault rebuilt at `83193ad`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-09g --with-pull-requests` |
| Main | from 16:09:20 UTC |
| Result | every check held (`output.txt`) |

## The colours, read back from GitHub

Every vault run this end-to-end run started ended `success`: 2 starts, 2 seals and 8 judges (tasks `t20261209-13` and `t20261209-14`), the judges of the bad and forged changes among them, which reached `Failed` verdicts.
The pull request from `blamingo-e2e/bad` (#383) still got the `Blamingo` check `failure`, "Failed: 2 behaviours failed" (16:19:07 UTC), and the one from `blamingo-e2e/good` (#385) got `success`, "Passed: the sealed tests pass" (16:20:11 UTC).
So a planted failure no longer marks a vault run red, and a wrong change still fails its pull request.

## What this cannot show

No job broke in this run, so a red run is shown only by `vault-repo/tests/test_run_colour.py`.
