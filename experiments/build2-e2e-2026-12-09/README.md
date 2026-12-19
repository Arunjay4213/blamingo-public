# The end-to-end run after the vault's overhead cuts, 2026-12-09

The run of `../build2-e2e-2026-12-08b/` repeated after PR #564 (the start no longer loads the image, one fetch for base and head, uv pinned, the server polling every 2 s with GitHub's cache tag), with the server deployed and the vault rebuilt at `f5268c8`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-09 --with-pull-requests` |
| Main | `f5268c8`, from 01:35:07 UTC |
| Result | every check held (`output.txt`) |

At both protocols the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.
So the vault's new workflows give the same outputs as before on this fixture.

## What this cannot show

The same limits as `../build2-e2e-2026-12-08/README.md`.
The seconds the cuts save per stage are measured from these runs' step times with `../efficiency-2026-12/vault_runs.py`, not here.
