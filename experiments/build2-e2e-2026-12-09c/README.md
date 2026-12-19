# The end-to-end run after the split seal's overlap, 2026-12-09

The run of `../build2-e2e-2026-12-09b/` repeated after PR #577 (each namespaced judge run with its own `/dev/shm` and the other user-writable folders, IPC namespace, and the seal's two base runs at the same time while the judge side is `OwnNamespaces`), with the vault rebuilt at `b4feb0b`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-09c --with-pull-requests` |
| Main | `b4feb0b`, from 05:41:16 UTC |
| Result | every check held (`output.txt`) |

At both protocols the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.

## What this cannot show

The same limits as `../build2-e2e-2026-12-09b/README.md`.
