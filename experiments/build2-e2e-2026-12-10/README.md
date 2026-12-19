# The end-to-end run after Lean moved into containers, 2026-12-10

The run of `../build2-e2e-2026-12-09i/` repeated at `3ab4a46`, after PR #640 (#636, decision 226: in a vault job, Lean runs on a model's text only in containers), with the vault rebuilt at that commit.
Prepared replies (`bank.json`), no model spend.

| Field | Value |
|---|---|
| Command | `BLAMINGO_SERVER=http://127.0.0.1:<port> E2E_TOKEN_FILE=~/.config/blamingo/e2e-connector-token vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-10 --with-pull-requests` |
| Main | `3ab4a46`, from 18:02:41 UTC |
| Result | every check held (`output.txt`) |

At both protocols the form reached the client through its channel, the task sealed, the bad change `Failed`, the good change `Passed` with a certificate that verifies, and the forged change `Failed`; the pull requests #383 and #385 got a `failure` and a `success` check.

## What this cannot show

`bank.json` has no rule to prove (`"proofs": []` in the certificates), so no Lean container started: it shows that the change broke nothing else.
That Lean runs in its container on GitHub's runner rests on the tests of PR #640, run there once (Actions run `48610837478`, 11 of 11 passed).
The other limits are those of `../build2-e2e-2026-12-09b/README.md`.
