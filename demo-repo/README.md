# demo-repo

## Purpose

What makes `<owner>/<demo-repo>`, a private repo set up like a customer's, where `main` takes a change only with a passed Blamingo check (issue #643).

| Path | What it is |
|---|---|
| `make.sh` | Makes the repo, its first commit and the ruleset on `main`, with Arunjay's `gh` login; a second run changes nothing. |
| `project/` | The content of the first commit: a small tool hire shop's back office, Python, standard library only. Its own README and AGENTS.md are the demo's, not this folder's. |
| `tickets/` | Tickets to give Claude Code in the demo, without solutions. `1-late-fee.md` states an exact rule; `2-cancel-a-booking.md` leaves open what "in good time" and "part of it" mean, which Blamingo should ask; `3-say-what-is-in-the-way.md` is small, and leaves open what to say when two bookings are in the way. |

`project/` is only where the repo started: after `make.sh` ran, the repo's `main` goes its own way, and a change here never reaches it.

## Run

On a Linux VM, in a clone of `main` of this repo with nothing uncommitted, in this order:

| Step | Who | What |
|---|---|---|
| 1 | Arunjay, or the orchestrator on his word | `demo-repo/make.sh` |
| 2 | The same | `vault-repo/setup.sh`, which adds the vault's read-only deploy key to the demo repo, sets `DEMO_DEPLOY_KEY` and pushes the vault's `main` with the demo's target file. |
| 3 | Arunjay | Adds the app to the repo, below. |
| 4 | Arunjay | If step 1 ended with "main is NOT protected", `demo-repo/make.sh` again. |
| 5 | Arunjay | Makes his connector token and connects Claude Code, below. |

### What only Arunjay can do

Add the app to the repo, in the browser ([GitHub's steps](https://docs.github.com/en/apps/using-github-apps/reviewing-and-modifying-installed-github-apps)):

1. Open <https://github.com/settings/installations> (profile picture, "Settings", under "Integrations" "Applications", "Installed GitHub Apps").
2. Beside BlamingoApp click "Configure".
3. Under "Repository access" keep "Only select repositories", and in the dropdown "Select repositories" pick `<demo-repo>`.
4. Click "Save".

GitHub then tells the server, which queues one `Diagnose` job for the repo.
The job ends at once in `WaitingForRepoConfig`, since the engine has no config for this repo: it runs no engine command, calls no model and spends nothing, whatever `BLAMINGO_DIAGNOSE_MAX_COST_USD` is.

### Use it

Make a token for the repo, once, on a Linux VM; it goes into a file and is never shown:

```
(umask 077
 set -a; . ~/.config/blamingo/server.env; set +a
 uv run --quiet --project ~/blamingo-live/server blamingo-server connector-token \
   --person arunjay --repo <owner>/<demo-repo> > ~/.config/blamingo-connector/demo-token)
```

A token is for one person on one repo, so this one has a file of its own beside the one for `Arunjay4213/blamingo`.

Connect Claude Code in a clone, once, on a Linux VM, where the server listens:

```
gh repo clone <owner>/<demo-repo> ~/demo-repo
cd ~/demo-repo
claude mcp add --scope local blamingo -e BLAMINGO_SERVER=http://127.0.0.1:<port> \
  -e BLAMINGO_TOKEN_FILE=$HOME/.config/blamingo-connector/demo-token \
  -- uv run --project ~/blamingo-live/connector blamingo-connector
```

`--scope local` holds in that clone only, and wins there over a `blamingo` at user scope.

Then start `claude` in `~/demo-repo`, paste a ticket of `tickets/`, and answer the form.
This spends money: a task's sealing and proofs may cost up to the vault's cap (`cap_usd_per_task`, $3.00), and Claude Code's own work comes on top.

## Verify

```
(cd demo-repo/project/backend && uv run pytest -q)
(cd vault-repo && python3 -m unittest tests.test_demo_repo_make tests.test_demo_repo)
```

The first runs the project's own tests.
The second, which is part of the vault-repo suite of `tools/test-suites`, runs `make.sh` against a stand-in for `gh` with a bare repo on disk as GitHub's, then judges a broken and a good change to `project/` with made-up sealed tests under the split runner; no model call.
Both read `project/` as committed, so commit first.

## Contracts

- The vault's target file `vault-repo/template/targets/<owner>__<demo-repo>.toml` names `backend/src` as the import path and `backend` as the lock folder, so the code stays in `backend/src/toolhire` and its lock in `backend/uv.lock`.
  The vault takes no lock file at the top of a repo.
- `make.sh` adds a `CLAUDE.md` that names `AGENTS.md`; it is not in `project/`, where Claude Code would read it at work in this repo too.
- The first commit is by `blamingo-setup@users.noreply.github.com` with the subject "The tool hire desk"; `make.sh` knows its own repo by that root commit, and stops at any other history.
- The check is pinned to the app id 5790531 (`server/REGISTER.md`).

What the rule on `main` does:

| What happens | What GitHub and Blamingo do |
|---|---|
| A pull request with no `Blamingo-Task:` line | It gets the check `Blamingo review`, which says nothing of the code; the check `Blamingo` never comes, so GitHub shows it as expected and the pull request cannot be merged. Adding the line later has the change judged. |
| A task that failed | The check `Blamingo` is `failure`, and the pull request cannot be merged. A new commit is judged again, up to the task's five attempts; after that only a new task can pass. |
| A task that could not be judged | The check is `cancelled` or `timed_out`, which blocks as a failure does. |
| A task that passed | The check is `success`. The pull request can be merged, with no approval; Arunjay presses the button, and nothing merges by itself. |
| A push after a pass | The new commit has no check, so the pull request is blocked again. The server judges the new commit by itself, which uses an attempt. |
| `main` moved on after a pass | The pull request is blocked until `main` is merged into its branch ("Update branch"); that new commit is judged by itself, which uses an attempt (`docs/DECISIONS.md`, decision 206, B6). |
| A push straight to `main`, a force-push, or deleting `main` | GitHub refuses it, from Arunjay and every token of his too. |
| A `Blamingo` check or status from anybody else | It does not count, since the rule takes it only from the app. |

How the owner changes the repo itself: by a Blamingo task too, when the change has behaviour a test can see.
A change with none, such as to a README, the rules for agents or the lock file, has nothing to seal, so no task of it can pass.
It can go along in the pull request of a task that passes, since the sealed tests judge behaviour only.
On its own, Arunjay opens <https://github.com/<owner>/<demo-repo>/settings/rules>, sets the ruleset `main` to "Disabled", pushes, and sets it back to "Active"; `make.sh` then says whether the rule is whole again.
"No bypass" so means that nobody is exempt while the rule is on: an admin of a repo can always turn it off, and GitHub has no way to prevent that.

## Known issues

- Not tried against GitHub: that it takes the ruleset's required check before the app is on the repo.
  GitHub's page on rulesets asks, for choosing an app there, that it be installed and have posted a check lately; its API states no such condition.
  If it refuses, `make.sh` stops and says that `main` is not protected; the fix is to add the app and run it again.
- Agents on a Linux VM run with Arunjay's `gh` login, an admin's, so they could turn the rule off as he can.
- A task has five attempts in all, so a passed pull request that has to take in `main` often can run out of them before it merges, and then needs a new task.
- The check belongs to a commit, so a pull request of a commit that already passed can be merged whatever its description says.
