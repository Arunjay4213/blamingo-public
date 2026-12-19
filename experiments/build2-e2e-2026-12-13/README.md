# The end-to-end run after the review's fixes, 2026-12-13

The run of `../build2-e2e-2026-12-12b/` repeated at `5349474`, with the server deployed and the vault rebuilt at that commit, after the fixes of the review of 2026-12-12 merged: among them the image that installs wheels only with no network at install and Lean in a fixed image (PR #697), the judge's change taken from the merge base with the default branch (PR #697), attempts given back for setup faults (PR #685), the split runner's limits (PR #687) and the proof levels (PR #686).
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-13 --with-pull-requests` |
| Main | `5349474` |
| Result | every check held (`output.txt`) |

At both protocols the client confirmed the ticket through the form, the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`.
On GitHub the pull request of the bad change (#700) got `failure` and the good one (#701) `success`, each naming its task, and #702, naming #701's task, got "Blamingo task belongs to another pull request"; all three were closed at the end, which ended their tasks.

## What this cannot show

The same limits as `../build2-e2e-2026-12-09b/README.md`; `bank.json` has no rule to prove, so no Lean container started and the proof changes of PR #686 are not exercised here; the client confirms the ticket as a person would, without a person.
