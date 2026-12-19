# The end-to-end run after the questions are written in full, 2026-12-09

The run of `../build2-e2e-2026-12-09h/` repeated at `88b8e61`, after PR #631 (#610: at `WaitingForAnswers` the first `wait` returns the questions in full for the agent to write in the chat, and the next `wait` shows the form) and PR #630 (#620: the client stops with `FormUnreadable` on a form it cannot read).
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-09i --with-pull-requests` |
| Main | `88b8e61`, from 21:11:48 UTC |
| Result | every check held (`output.txt`) |

At both protocols the client passed through the new step, the form reached it through its channel, the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.

## What this cannot show

The same limits as `../build2-e2e-2026-12-09b/README.md`; the client is scripted, so it does not show whether a real model writes the questions in the chat unchanged.
