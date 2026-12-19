# The end-to-end run after the read-only judge, 2026-12-09

The run of `../build2-e2e-2026-12-09d/` repeated after PR #587 (#583: in the namespaced judge every mount outside the run's own folders is read-only, the user's home and `/run` are covered by empty read-only folders, the runner reads the judge's files only through handles or as plain files), with the vault rebuilt at `84c9280`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-09e --with-pull-requests` |
| Main | `84c9280`, from 10:20:37 UTC |
| Result | every check held (`output.txt`) |

At both protocols the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.
On GitHub's runner the judge's open result says `"judge_side": "OwnNamespaces"`, so the read-only judge with the home and `/run` hidden ran there; the security review of PR #587 could check this only on a Linux VM.

## What this cannot show

The same limits as `../build2-e2e-2026-12-09b/README.md`.
