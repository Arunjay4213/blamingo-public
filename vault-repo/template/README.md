# The vault repo

## Purpose

This private repo seals Blamingo's tests and judges changes against them, where no coding agent and no developer can read them.
The Blamingo server dispatches the workflows `start`, `seal` and `judge` and reads their open results from `vault-data`; the vault's admin starts `explain` by hand.
It is built from `vault-repo/` of `Arunjay4213/blamingo`; change it there, never here.

| Path | What it is |
|---|---|
| `.github/workflows/{start,seal,judge}.yml` | One workflow per job, dispatched by the server only. |
| `.github/workflows/explain.yml` | Shows the admin alone why a judged head's verdict is what it is, started by hand. |
| `.github/actions/setup/` | Installs uv and the auditor. |
| `scripts/` | `prepare.sh` checks the request and checks out the target; `start.sh`, `seal.sh`, `judge.sh` and `explain.sh` run the jobs; `explain_step.sh` makes a judge's checks and image for `explain`; `needs_lean.sh` tells whether `judge`'s proofs need Lean and `install_lean.sh` installs it; `commit.sh` pushes to `vault-data`. |
| `auditor/`, `AUDITOR_COMMIT` | A copy of the auditor, and the commit of `Arunjay4213/blamingo` it was copied from. |
| `vault.toml` | The spend cap of each task, the attempts, the longest ticket and the time limit. |
| `targets/<owner>__<name>.toml` | One file per repo the vault may judge: what to clone, the secret that holds its deploy key, and the runner. |
| `fixtures/` | Prepared model replies, for runs with no model spend. |
| `keys/` | The public halves of the vault's key and of the signing key, and the admin's public key that `explain` encrypts to, once there is one. |

| Branch | Holds | Who can write |
|---|---|---|
| `main` | This folder. | Arunjay, and the deploy key `vault-admin`. |
| `vault-data` | `vault/` (the sealed tests, encrypted), `open/<task>/` (the open results) and `explained/<task>/` (the explanations, encrypted to the admin). | The workflows' `GITHUB_TOKEN`. |

## Run

Nobody runs anything here by hand but `explain`, which the admin starts from the Actions page; `vault-repo/README.md` of `Arunjay4213/blamingo`, "Reading why a verdict is what it is", says how to read what it writes.
The server dispatches a workflow with `ref: main`; each run is named `<job> <task> <request>`.

To change `main`, change `vault-repo/` in `Arunjay4213/blamingo` and run its `setup.sh` again on a Linux VM.

## Verify

The open result of a run is `open/<task>/<job>-<request>.json` on `vault-data`.
A run that stops before the auditor writes `{"state": <WrapperState>, "task"}` there: `RepoNotAllowed`, `BaseNotFound`, `HeadNotFound`, `TicketTooLong`, `FixtureNotFound`, `TaskNotStarted`, for `start` `ShapeTooLong`, or, for `start` and `seal`, `CapReached`.
A run stopped while the auditor ran, such as by the time limit, leaves `{"state": "RunStarted", "task"}`, which counts as the task's whole spend cap.
Every such result of `judge` also has `head_commit`, the head as given.
A run that ends red without that file could not reach the target, or could not push to `vault-data`; its log says which.

## Contracts

The contract is issue #352 of `Arunjay4213/blamingo`, section 1, and `vault-repo/README.md` there.

## Known issues

- The workflows trust the copy of the auditor on `main`.
- On a GitHub-hosted runner the change's code, and Lean on text the model wrote after reading it, run in containers on the machine that holds the secrets.
