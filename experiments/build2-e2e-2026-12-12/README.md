# The end-to-end run after decisions 229 and 230, 2026-12-12

The run of `../build2-e2e-2026-12-10/` repeated at `3944b4a`, right after the server was deployed with PR #659 (decision 230: the person confirms the ticket) and PR #660 (decision 229: a task belongs to one pull request).
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-12 --with-pull-requests` |
| Main | `3944b4a`, from 22:44:17 UTC |
| Result | every check held but the last: the good change's pull request got `failure` (`output.txt`) |

At both protocols the client confirmed the ticket through the form, the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`.
The pull request of the bad change (#383) got `failure`, "Failed: 2 behaviours failed".
The pull request of the good change (#385) got `failure`, "Blamingo task belongs to another pull request": `run.sh` names the same task in both pull requests, and since decision 229 the first one binds it.
That is the new rule working as built; `run.sh` is being changed to give each pull request its own task (issue #672).

## What this cannot show

The same limits as `../build2-e2e-2026-12-09b/README.md`; the client is scripted, so it confirms the ticket as a person would, without a person.
