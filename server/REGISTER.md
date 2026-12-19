# The Blamingo GitHub app: what is registered, and what is left

The app is registered, and the server runs on a Linux VM behind Tailscale Funnel.
The app is installed on one repo, `Arunjay4213/blamingo`, where it has posted real `Blamingo` checks (`experiments/build2-e2e-2026-12-03`, `experiments/build5-2026-12-08`); what is left to turn it on for MadHacks is under What is left.

## The registered app

| Field | Value |
|---|---|
| Name | BlamingoApp (the name Blamingo was taken) |
| Slug | `blamingoapp` |
| App id | 5790531 |
| Owner | `Arunjay4213` |
| Name it acts under | `blamingoapp[bot]` |
| Repository permissions | Checks, Contents and Pull requests: read and write. Issues and Metadata: read-only. Issues read-only was approved by Arunjay on 2026-11-19, who sets it in the app's settings himself; until he reports it set, the registered app may not have it. |
| Events | Pull request |
| Where it can be installed | Only on the owner's account |

Checked from a Linux VM on the same day: the account `blamingoapp[bot]` exists on GitHub, `server.env` holds this app id, and the server answered GitHub's signed `ping` with `Pong`.
The permissions, the event and the install setting are visible only in the app's settings page in the browser, so they are recorded here as reported.

## What is left

To turn the check on for Arunjay4213/MadHacks, so a teammate's pull request gets the review (issue #268), in this order:

| Step | Who | How, and why |
|---|---|---|
| 1. Deploy the server of #268 | the orchestrator, on a Linux VM | `git -C ~/blamingo-live pull --ff-only`, `systemctl --user restart blamingo-server`, `curl http://127.0.0.1:<port>/healthz` ([`README.md`](README.md), On a Linux VM). The service runs the server from before #268 until then, whose check shows no setups and still shows review rules. The check reads `~/blamingo-runs/Arunjay4213__MadHacks/v1`, which must stay there, and its first `compare` lets `uv` sync `~/blamingo-live/engine`'s environment, which needs the network once. |
| 2. Agree that the numbers may be public | Arunjay | MadHacks is a public repo, so every check on it is public: the two setups, 17 and 18 of 24, $0.3031 and $0.3103, the stored run's name and the write-up's path. The write-up says that whether its lines go on the site is Arunjay's decision; a check is the same kind of publishing. |
| 3. Set Issues to read-only in the app's settings, before installing | Arunjay, in the browser | Approved on 2026-11-19. The MadHacks check does not need it: MadHacks has no merge gate, so its `Diagnose` job ends `NoMergeGate` before `Mine`, the one step that reads issues. Any repo whose job reaches `Mine` needs it on a private repo. Set before the install, the install grants it; set after, GitHub asks the account to accept the new permission, and until then it is not granted. |
| 4. Install the app on MadHacks only | Arunjay, in the browser | Step 7, item 2, with "Only select repositories" and `Arunjay4213/MadHacks`. "All repositories" would put a Blamingo check on every pull request of every repo of the account, this one included, and queue a `Diagnose` job for each (those without an engine config wait in `WaitingForRepoConfig`). The MadHacks job ends `NoMergeGate` at once, with no engine command and no spend. |
| 5. Leave the budget unset | Arunjay decides | The MadHacks check reads stored runs only, and its `Diagnose` job spends nothing whatever the budget. A `BLAMINGO_DIAGNOSE_MAX_COST_USD` in `~/.config/blamingo/server.env` would only let the job of another installed repo with a merge gate start agents ([`README.md`](README.md), Budget; `docs/DECISIONS.md`, decisions 29 and 34). |
| 6. Keep the server's machine on while teammates push | nobody | GitHub does not send a delivery again, so a pull request opened while the machine is off gets no check until the next push or "Re-run". |

Then a teammate opens a pull request on MadHacks, and `blamingo-server jobs` on a Linux VM shows its `Check` job with `CompareSetups`.
For any other repo, the old rows stand: a fork has none of its parent's pull requests and ends `NoMergedPullRequests`, a repo the engine has no config for stops in `WaitingForRepoConfig`, and a full run needs about 40 gradable merged pull requests of its own in the window ([`README.md`](README.md), Task counts).

Day-to-day running and updating of the service is in [`README.md`](README.md), section "Run".

## The steps, and their state

The steps below are how the app and the server were set up, kept so that they can be repeated on another machine or for another app.
Registration and installing happen in a browser under Arunjay's GitHub account, and a change to Funnel needs Arunjay's word (`docs/DECISIONS.md`, decisions 6 and 29).

| Step | State |
|---|---|
| 1. Find the public address | Done |
| 2. Make the webhook secret | Done |
| 3. Register the app in the browser | Done |
| 4. Put the app id and the key on a Linux VM | Done |
| 5. Start the server | Done, as the systemd user service |
| 6. Turn on Funnel | Done, on since 2026-11-16 18:39 UTC |
| 7. Check the connection, then install | The `ping` is answered. Installed on `Arunjay4213/blamingo`; MadHacks is left (step 4). |

The app's permissions and events are in [`app-manifest.json`](app-manifest.json).
Step 3 enters the same values by hand in GitHub's form.

## 1. Find the public address

On a Linux VM:

```
tailscale status --json | jq -r '.Self.DNSName' | sed 's/\.$//'
```

It prints a name such as `a Linux VM.example.ts.net`.
The public address is `https://` plus that name.
It is called `PUBLIC_URL` below.
This command changes nothing and does not turn Funnel on.

## 2. Make the webhook secret

On a Linux VM:

```
mkdir -p ~/.config/blamingo && chmod 700 ~/.config/blamingo
openssl rand -hex 32 > ~/.config/blamingo/webhook-secret
chmod 600 ~/.config/blamingo/webhook-secret
cat ~/.config/blamingo/webhook-secret
```

Copy the printed value for step 3.
Do not paste it into chat or the repo.

## 3. Register the app in the browser

1. Open <https://github.com/settings/apps/new>.
2. Fill the form:

| Field | Value |
|---|---|
| GitHub App name | `BlamingoApp` |
| Description | the `description` in `app-manifest.json` |
| Homepage URL | `https://github.com/Arunjay4213/blamingo` |
| Callback URL | leave empty |
| Request user authorization (OAuth) during installation | off |
| Setup URL | leave empty |
| Webhook, Active | on |
| Webhook URL | `PUBLIC_URL/webhook` |
| Webhook secret | the value from step 2 |
| SSL verification | enabled |

3. Under "Repository permissions" set exactly these, and leave every other permission at "No access":

| Permission | Access |
|---|---|
| Checks | Read and write |
| Contents | Read and write |
| Issues | Read-only: Mine reads the issue a pull request closes, and a task whose issue cannot be read is rejected `IssueNotFetched` |
| Metadata | Read-only (GitHub sets it) |
| Pull requests | Read and write |

4. Under "Subscribe to events" tick only "Pull request".
   The "installed" and "repositories added or removed" messages are sent to every app, so there is no box for them.
5. Under "Where can this GitHub App be installed?" choose "Only on this account".
6. Click "Create GitHub App".
7. On the page that opens, note the "App ID" (a number).
8. Scroll to "Private keys" and click "Generate a private key". The browser downloads a `.pem` file.

## 4. Put the app id and the key on a Linux VM

Copy the key from the laptop, then delete the laptop copy:

```
scp ~/Downloads/blamingoapp.*.private-key.pem a Linux VM:.config/blamingo/app.pem
rm ~/Downloads/blamingoapp.*.private-key.pem
```

On a Linux VM:

```
chmod 600 ~/.config/blamingo/app.pem
cat > ~/.config/blamingo/server.env <<'EOF'
BLAMINGO_APP_ID=<the App ID from step 3>
EOF
chmod 600 ~/.config/blamingo/server.env
gh repo clone Arunjay4213/blamingo ~/blamingo-live
```

The server reads `~/.config/blamingo/app.pem` and `~/.config/blamingo/webhook-secret` by default.
It refuses to start if either file is inside the repo.
`~/blamingo-live` is a clone that stays on `main`, apart from the clones agents work in.
It does not follow `main` by itself; how to update it is in [`README.md`](README.md), section "Run".
Every setting that can go in `server.env` is in [`README.md`](README.md), section "Run".
Leave `BLAMINGO_DIAGNOSE_MAX_COST_USD` out until you want installs to start agent runs: without it the server spends nothing.

## 5. Start the server

As a systemd user service, which restarts on failure and after a reboot:

```
mkdir -p ~/.config/systemd/user
cp ~/blamingo-live/server/blamingo-server.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now blamingo-server
sudo loginctl enable-linger ubuntu
curl http://127.0.0.1:<port>/healthz
journalctl --user -u blamingo-server -f
```

`curl` must print `{"status": "ok"}`.
`enable-linger` keeps the service running when nobody is logged in.

Or, for a first try, in tmux:

```
tmux new -s blamingo-server
set -a; . ~/.config/blamingo/server.env; set +a
uv run --project ~/blamingo-live/server blamingo-server serve
```

The server listens on `127.0.0.1:<port>` only.
Until step 6, GitHub cannot reach it and its deliveries fail, which does no harm.

## 6. Turn on Funnel

This makes `PUBLIC_URL/webhook`, and no other path or port, reachable from the internet.

```
sudo tailscale funnel --bg --set-path /webhook http://127.0.0.1:<port>/webhook
tailscale funnel status
```

The first time, Tailscale may print a link to turn on HTTPS certificates and Funnel for the tailnet.
Open it, approve, and run the command again.

To turn it off:

```
sudo tailscale funnel reset
```

## 7. Check the connection, then install

1. On the app's settings page open "Advanced". "Recent Deliveries" lists the `ping` GitHub sent when the app was made; its response must be `200` with `{"result": "Pong"}`.
   "Redeliver" sends the same delivery id again, which the server answers `200` with `{"result": "Duplicate"}` and records nothing for: that answer also shows the connection works.
   For the same reason "Redeliver" never starts a job again, a failed one included; to start a `Diagnose` job again, remove the app from the repo and install it again.
2. Open "Install App" and install it on one repo you own.
3. On a Linux VM, see what the server did:

```
set -a; . ~/.config/blamingo/server.env; set +a
uv run --project ~/blamingo-live/server blamingo-server jobs
```

A repo the engine has no config for shows `WaitingForRepoConfig`.
A repo whose config has no `[[gate]]` check shows `NoMergeGate` and runs nothing.
A repo with a config and a gate runs Mine, Validate and Split and then shows `WaitingForBudget`.
The states are explained in [`README.md`](README.md), section "Contracts".

## The manifest flow, as another way to do step 3

GitHub can also create the app from `app-manifest.json` in one click.
This path has not been tried.
The `name` in the file is `Blamingo`, which is taken, so change it first.
Replace `PUBLIC_URL` in the file, post it as the `manifest` field of an HTML form to `https://github.com/settings/apps/new`, and GitHub sends the browser to the manifest's `redirect_url` with `?code=...` in the address.
Then `curl -X POST https://api.github.com/app-manifests/<code>/conversions` returns the app id, the key and the webhook secret, which go in the same files as above.
The form in step 3 needs no extra page and no code exchange, which is why it comes first.
