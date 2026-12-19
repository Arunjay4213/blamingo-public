# The end-to-end run on main after the day's merges, 2026-12-09

The run of `../build2-e2e-2026-12-09g/` repeated at `f0a9889`, after the certificate's `lean_check` (#600), the judge's early stop (#601), the server's mapping of the judge's own faults (#596), the form fitting Claude Code (#605), a declined shape kept (#606), the split runner's submodule import (#612), and the end-to-end client choosing an answer by its value (#619), with the vault rebuilt at `f0a9889`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-09h --with-pull-requests` |
| Main | `f0a9889`, from 18:42:06 UTC |
| Result | every check held (`output.txt`) |

At both protocols the form reached the client through its channel, the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.

## What this cannot show

The same limits as `../build2-e2e-2026-12-09b/README.md`.
