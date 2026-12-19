# The end-to-end run after the runner checks the judge's files, 2026-12-09

The run of `../build2-e2e-2026-12-09e/` repeated after PR #591 (#588: `results.json` read without links, capped and checked whole; `subjects.txt`'s pids never signalled; the JUnit report and pytest output read safely), with the vault rebuilt at `b65a7cf`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-09f --with-pull-requests` |
| Main | `b65a7cf`, from 11:10:25 UTC |
| Result | every check held (`output.txt`) |

At both protocols the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.

## What this cannot show

The same limits as `../build2-e2e-2026-12-09b/README.md`; no file here is rewritten by a sealed test, which `auditor/tests/test_results_shape.py` covers.
