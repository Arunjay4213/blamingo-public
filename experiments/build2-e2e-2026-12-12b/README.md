# The end-to-end run with one task per pull request, 2026-12-12

The run of `../build2-e2e-2026-12-12/` repeated at `2d213fa`, after PR #676 (issue #672) gave each pull request its own task, as decision 229 requires.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-12b --with-pull-requests` |
| Main | `2d213fa` |
| Result | every check held (`output.txt`) |

At both protocols the client confirmed the ticket through the form (decision 230), the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`.
On GitHub, against the deployed server:

| Pull request | Task | Check named Blamingo |
|---|---|---|
| #677 from the bad change | `t20261212-3` | failure, naming its task |
| #678 from the good change | `t20261212-4` | success, naming its task |
| #679 from the forged change, naming #678's task | `t20261212-4` | failure, "Blamingo task belongs to another pull request" |

The run closed the old pull requests #383 and #385, which earlier runs had reused, and at its end closed #677 to #679, which ended their tasks.

## What this cannot show

The same limits as `../build2-e2e-2026-12-09b/README.md`; the client is scripted, so it confirms the ticket as a person would, without a person.
