# The end-to-end run after the judge lost the docker group, 2026-12-09

The run of `../build2-e2e-2026-12-09c/` repeated after PR #582 (#578: the judge keeps no supplementary group, only the runner starts containers over a socket pair, the judge has its own PID namespace, the shared host is refused under the Docker transport), with the vault rebuilt at `ec76742`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-09d --with-pull-requests` |
| Main | `ec76742`, from 09:07:16 UTC |
| Result | every check held (`output.txt`) |

At both protocols the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.
On GitHub's runner the judge's open result says `"judge_side": "OwnNamespaces"`, so the runner started the subjects for a judge with no supplementary group.

## What this cannot show

The same limits as `../build2-e2e-2026-12-09b/README.md`.
