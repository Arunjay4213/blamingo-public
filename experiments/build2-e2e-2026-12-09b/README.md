# The end-to-end run after the split judge's isolation, 2026-12-09

The run of `../build2-e2e-2026-12-09/` repeated after PR #573 (#570, decision 221: each split judge run in its own mount and network namespace with its own `HOME`, the auditor's environment hidden), with the vault rebuilt at `a822a79`.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-09b --with-pull-requests` |
| Main | `a822a79`, from 04:26:42 UTC |
| Result | every check held (`output.txt`) |

At both protocols the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.
On GitHub's runner the judge's open result says `"judge_side": "OwnNamespaces", "judge_side_fallback": null`, and its edits ran 2 at a time, so the namespace path is the one that ran there.

## What this cannot show

The same limits as `../build2-e2e-2026-12-08/README.md`.
The fixture's suite uses no fixed path or port, so the clash the isolation removes cannot happen here; that is shown by `auditor/tests/test_judge_side.py` and PR #573's reproduction.
