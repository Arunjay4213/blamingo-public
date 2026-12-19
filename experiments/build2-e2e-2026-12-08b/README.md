# The end-to-end run after the judge names its cause, 2026-12-08

The run of `../build2-e2e-2026-12-08/` repeated after PR #499 (#472: the split runner's first request runs none of the change's code, the judge names its cause and signs it, each test's container has process, memory and `/tmp` limits) and PR #498 (#464), with the server deployed and the vault rebuilt at `3262c92`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-08b --with-pull-requests` |
| Main | `3262c92`, from 08:40:56 UTC |
| Tasks | `t20261208-3` (protocol `2026-07-28`), `t20261208-4` (legacy elicitation) |
| Result | every check held (`output.txt`) |

At both protocols the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.

## What this cannot show

The same limits as `../build2-e2e-2026-12-08/README.md`.
No change here fails to collect or to start, so the named causes of #499 are not exercised on GitHub; they are tested by `auditor/tests/test_verdict_cause.py` with the real split runner.
