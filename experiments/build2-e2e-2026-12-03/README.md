# Builds 2 and 3 end to end on real GitHub, 2026-12-03

Issue #382, the integration piece of the contract #352, section 6.
One task went through the whole flow on real GitHub with prepared replies and no model spend: the connector in a container, the server as relay, the vault repo's CI running the three jobs, and the sealed check posted on two real pull requests by the GitHub app.

## Setup

| Part | State |
|---|---|
| Server | Deployed on a Linux VM from `main` at `43ad64a` at 05:00 UTC, the live database backed up first. |
| Vault repo | `<owner>/<vault-repo>`, private, `main` at `f4c44d7` with the template and the auditor at `43ad64a`. |
| GitHub app | BlamingoApp installed by Arunjay on `Arunjay4213/blamingo` only; the installation event reached the server at 04:39:13 UTC. |
| Connector | Installed from `main` at `43ad64a` in a `python:3.12-slim` container with only a connector token (bank fixture, person `e2e-person`) and a read-only `e2e-developer` deploy key of `Arunjay4213/blamingo` mounted. |
| Model | None: the bank fixture's prepared replies (`bank.json`). Spend $0.00. |
| Command | `vault-repo/e2e/run.sh experiments/build2-e2e-2026-12-03 --with-pull-requests`, from 05:01:17 to 05:07 UTC. |

## Result

Every check held (`output.txt`, exit 0).

| Check | Result |
|---|---|
| The task was sealed with its behaviours and the unanswered topic | Held |
| The bad change was `Failed`, the good one `Passed` with a certificate, the forging `conftest.py` `Failed` | Held |
| `git ls-remote` of the vault repo with the developer's key, and anonymously | Refused both (`access.txt`) |
| The vault's log names the task, and `vault-data` holds the sealed file | Held |
| No ref of `Arunjay4213/blamingo` holds the sealed file's name or its ciphertext | Held |
| The client's whole transcript holds no line of the tests, no test name and no ciphertext | Held (`Clean`, 0 found; `transcript.jsonl`) |
| `blamingo-auditor verify` accepts the good certificate with the vault's public signing key | `Valid`, `Bound`, `Passed` (`good.certificate.json`) |
| Server routes for another task, `../vault` and `..%2Fvault` | 404 or 400 |
| The vault repo's only collaborator is Arunjay, its only deploy key `vault-admin`, its environment holds the four secret names | Held |
| The pull request from `blamingo-e2e/bad` (#383) gets a failure check | Held |
| The pull request from `blamingo-e2e/good` (#385) gets a success check | Held |

Read back from GitHub after the run, not from the script:

| Vault workflow run | Conclusion | Time |
|---|---|---|
| start | success | 05:01:43 to 05:02:11 |
| seal | success | 05:02:17 to 05:02:46 |
| judge (bad, from the connector) | failure | 05:02:51 to 05:03:28 |
| judge (good, from the connector) | success | 05:03:38 to 05:04:15 |
| judge (forge, from the connector) | failure | 05:04:24 to 05:04:56 |
| judge (bad, from pull request #383) | failure | 05:05:17 to 05:05:52 |
| judge (good, from pull request #385) | success | 05:06:21 to 05:07:04 |

A judge run's conclusion is `failure` when the verdict is `Failed`, because the job exits 1.

| Pull request head | Check | Conclusion | App | Title |
|---|---|---|---|---|
| #383, `bb5a30e` | Blamingo | failure | blamingoapp | Failed: 2 behaviours failed |
| #385, `7ae548d` | Blamingo | success | blamingoapp | Passed: the sealed tests pass |

## What this run cannot show

- What a model writes: every reply was prepared, so the questions, the suite and the verdicts are the fixture's, not a model's.
- What a second GitHub account sees: the developer's access is stood in for by a read-only deploy key, and a non-collaborator by an anonymous request.
- Proofs: the bank fixture has no rule to prove, so no proof ran in the vault's CI.
- A person answering in a real editor: the elicitation form was answered by the test client.
- Anything about a repo other than the tiny bank fixture, such as a `src/` layout or the repo's own fixtures, which the split runner cannot yet run.

## Files

| File | What it holds |
|---|---|
| `output.txt` | The run's whole output. |
| `transcript.jsonl` | Every tool call and result between the test client and the connector. |
| `good.certificate.json` | The signed certificate of the good change. |
| `access.txt` | The two refused `git ls-remote` attempts of the vault repo. |
