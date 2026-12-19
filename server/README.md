# Server

## Purpose

The server is the part of Blamingo that GitHub talks to.
It receives the app's webhook deliveries, queues jobs, runs the engine for them, and posts the results back to GitHub.
It also serves the editor connector's API, runs the vault repo's workflows for the connector's tasks, and posts the sealed check on a pull request linked to a task.
Users run nothing; this folder is run by whoever operates Blamingo.

The app is registered as BlamingoApp and the server runs on a Linux VM, where GitHub reaches only its `/webhook` path.
[`REGISTER.md`](REGISTER.md) has the app's details, how it was set up, and what is left.
The tests here run against a fake GitHub API on localhost.
What has run against GitHub itself is under Known issues.

| Module | What it does |
|---|---|
| `listener.py` | HTTP on `127.0.0.1` only: `POST /webhook`, `GET /healthz`. Limits what a sender may send before it is known, checks the signature, records the delivery, queues jobs, answers. Does no work in the request. Logs each delivery as `delivery <id> <event>[.<action>] from <sender>: <outcome>`, the id and event as sent only in GitHub's form (see "Contracts", "HTTP"), and each refusal with its sender and a fixed reason or the error's type name, never a byte of the body. |
| `webhook.py` | The signature check, and what each event means: repos installed or removed, jobs queued. |
| `store.py` | One SQLite file: deliveries, repos, jobs, every job transition, every step. |
| `states.py` | Every state and every named transition. |
| `worker.py` | Worker threads that run queued jobs step by step. |
| `engine.py` | The adapter: the only module that knows the engine's commands, run directory and files. |
| `github.py` | App token, installation tokens, and the API calls: changed files, check run, comment, the default branch's head, the repo a fork was made from, a file's hash at a commit, branch with one commit and a pull request. A call that makes something looks for it first (see Calls that make something on GitHub). |
| `result.py` | Checks a result file against `RunData` in `site/src/data/run.ts` (the optional `heldOutOutcome` only when the file has it), and the engine's index file against `IndexFile` there (for `engine/check-result --index`; the server reads no index file). |
| `render.py` | Pure functions from a result to the fix pull request's text and the check run's text. Text Blamingo did not write enters only through `inert` (see Text Blamingo did not write). |
| `setups.py` | Reads a repo's setups file: the two labels of a stored run that the check on its pull requests sets side by side (see The check run). |
| `setups/` | One file per repo, `<owner>__<repo>.toml`. Today only `Arunjay4213__MadHacks.toml`. |
| `relay.py` | The connector's API under `/connector/tasks`: a person's token, a task's stage, and the vault jobs each request queues (see The connector's API). Also `load_json`, the one decode of every request body, the connector's and the webhook's, which refuses a lone UTF-16 surrogate and arrays or objects nested deeper than Python's recursion limit. |
| `vault.py` | The vault repo's API calls with the vault token alone: dispatch a workflow, find its run by run-name, read its open result and the public signing key. |
| `sealedcheck.py` | The `Blamingo-Task:` link from a pull request to a task, and the check named Blamingo for a judge's result, its certificate checked with the auditor's own `certificate.verify`, for a change that lacks the agreed shape, for a judge run that ended without a verdict or whose result is a fault of the job ("could not judge"), for a task not found, for a task and a pull request that belong to others, and the task and ticket every such check names. |
| `cli.py` | `blamingo-server serve`, `jobs`, `resume`, `connector-token` and `tasks`. |
| `app-manifest.json` | The app's permissions and events, for GitHub's manifest flow. |
| `blamingo-server.service` | A systemd user unit. |

## Run

Needs Python 3.12, `uv`, and `setpriv` from util-linux (on Ubuntu by default).
The engine's own needs are in [`engine/README.md`](../engine/README.md).

```
cd server
uv run blamingo-server serve     # listens on 127.0.0.1 on the port of BLAMINGO_SERVER_PORT until SIGTERM or Ctrl-C
uv run blamingo-server jobs      # every job, its state, and each step with how it ended
uv run blamingo-server resume 3  # queue waiting job 3 again if what it waited for is there now
uv run blamingo-server connector-token --person ann --repo OWNER/NAME [--replies-fixture FILE]
                                 # print a new connector token once; only its SHA-256 is kept
uv run blamingo-server tasks     # every task of the connector: id, repo, person, stage, and why it last moved
```

`resume` checks the waiting condition with its own settings and only queues the job; the running server takes it from the queue within a second.
If what the job waits for is still missing, it prints what that is and exits 1.
A job that waits for a limit of the provider's key, or for disk, is queued at once: nothing on the machine says whether the limit is over, so whoever runs `resume` decides that.

Settings are environment variables.
Under systemd they come from `~/.config/blamingo/server.env`.

| Variable | Default | Meaning |
|---|---|---|
| `BLAMINGO_APP_ID` | none, required | the GitHub app's id |
| `BLAMINGO_PRIVATE_KEY_FILE` | `~/.config/blamingo/app.pem` | the app's private key; refused if inside the repo |
| `BLAMINGO_WEBHOOK_SECRET_FILE` | `~/.config/blamingo/webhook-secret` | the webhook secret, one line; refused if inside the repo |
| `BLAMINGO_SERVER_PORT` | `8471` | the port on `127.0.0.1`, a whole number from 1; the address is not a setting |
| `BLAMINGO_SERVER_STATE` | `~/blamingo-server` | `server.sqlite3` and `logs/job-<id>/<step>-<attempt>.log` |
| `BLAMINGO_RUNS` | `~/blamingo-runs` | the engine's runs directory |
| `BLAMINGO_DIAGNOSE_MAX_COST_USD` | not set | the budget of one Diagnose job for every engine command that spends (see Budget), an amount above 0; while not set, none starts |
| `BLAMINGO_MINE_DAYS` | `120` | how far back a Diagnose job mines merged pull requests, a whole number from 1 |
| `BLAMINGO_SERVER_WORKERS` | `2` | jobs run at once, a whole number from 1; at most one of them is a Diagnose job |
| `BLAMINGO_GITHUB_API` | `https://api.github.com` | the GitHub API's base address; tests point it at the fake |
| `BLAMINGO_ENGINE_DIR` | `../engine` | where the engine's `repos/` configs are |
| `BLAMINGO_SETUPS_DIR` | `setups` in this folder | where the setups files are; tests point it at their own folder |
| `BLAMINGO_ENGINE_COMMAND` | `uv run --project <engine dir> blamingo-engine` | the engine command; tests point it at a stub |
| `BLAMINGO_VAULT_REPO` | `<owner>/<vault-repo>` | the vault repo the vault jobs dispatch to and read from |
| `BLAMINGO_VAULT_TOKEN_FILE` | `~/.config/blamingo/vault-token` | the credential for the vault repo, one line; refused if inside any git repo; read only by `vault.vault_token()`, at each call, so the server starts without it |
| `BLAMINGO_VAULT_POLL_SECONDS` | `2` | how often a vault job looks at the list of runs, a number above 0; an unchanged list is answered `304`, which GitHub does not count against the vault token's rate limit (see `WaitForRun`) |

A setting that is not a number in its range stops every command with `configuration:` and the setting's name, so `0`, `nan` or a negative budget never reaches a job.

### On a Linux VM

| What | Where |
|---|---|
| The service | systemd user unit `blamingo-server`, enabled, with `Restart=on-failure`, so it starts again after a failure and after a reboot. The server ends itself with exit code 1 when a worker thread ends on an error outside a job. |
| The code it runs | the clone `~/blamingo-live`, on `main` |
| Its settings | `~/.config/blamingo/server.env`, which holds only `BLAMINGO_APP_ID`, so no agent run can start |
| The key and the webhook secret | `~/.config/blamingo/app.pem` and `~/.config/blamingo/webhook-secret`. Never read, print or copy them. |
| Its state and logs | `~/blamingo-server`, and `journalctl --user -u blamingo-server` |
| The public side | Tailscale Funnel forwards `/webhook`, and nothing else, to `the server's port on 127.0.0.1`. Every request then comes from `127.0.0.1`, and Funnel (Tailscale 1.104.5 on a Linux VM) sets `X-Forwarded-For` to the address it was reached from. The log shows that address as `203.0.113.7 via 127.0.0.1`, and a header that is not a list of addresses without an IPv6 scope id (`%<text>`) as `127.0.0.1 (its X-Forwarded-For is not a list of addresses)`, for reading only: no decision uses it, because a sender on the machine itself can send any value. |

`~/blamingo-live` does not follow `main` by itself.
After each merge that changes `server/` or `engine/`, run on a Linux VM:

```
git -C ~/blamingo-live pull --ff-only
systemctl --user restart blamingo-server
curl http://127.0.0.1:<port>/healthz
```

A job that was `Running` at the restart is queued again (`requeue_interrupted`).

To see the jobs of the running service:

```
set -a; . ~/.config/blamingo/server.env; set +a
uv run --project ~/blamingo-live/server blamingo-server jobs
```

a Linux VM powers itself off when it is idle in set hours.
A running `blamingo-server` counts as work there, so a Linux VM stays on while the service runs; do not change the hours rules (`docs/DECISIONS.md`, decision 53).

## Verify

```
cd server
uv run pytest -q -n auto --dist worksteal
```

The suite has 273 tests. `-n auto` runs them in one pytest-xdist worker per processor, each test once; `uv run pytest -v` runs them one at a time.
On a Linux VM on 2026-12-12 (8 processors, at a 1-minute load near 28 from other work), the 265 of then all passed in 377 s; on 2026-12-09, 263 passed in 108 s; one at a time they took 670 s on 2026-12-08.
`tests/slowest_first.py`, loaded by `addopts`, orders the tests by the time each took in the last run, kept in `.pytest_cache`, so the longest, `test_real_engine.py`'s gap fix (about 100 s of the engine's own commands), starts first.
Each test starts the real `blamingo-server serve` process on its own localhost port, with a fake GitHub API (`tests/fake_github.py`) and a stub engine command (`tests/stub_engine.py`).
A test waits for what it reads, with `wait_for`'s bound of 15 seconds, never for a job's state alone: a failed `Check` job is `Failed` before its check run is closed, and a judge job posts its check before it moves the task to `Judged`, so at a load near 30 a test that read on the state alone failed about 1 run in 20 (#690).
The harness claims that port below the kernel's ephemeral range with a lock file under the temporary folder (`claimed_port` in `tests/test_server.py`): a port drawn from port 0 and released could be taken by another test's server or fake GitHub before the server bound it.
`tests/test_diagnose.py` holds the tests of the `Diagnose` job, `tests/test_server.py` the others, and `tests/conftest.py` the shared `harness`.
`tests/test_relay.py` and `tests/test_sealed_check.py` hold the connector's API, the vault jobs and the sealed check; with `tests/fake_github.py` and `tests/conftest.py` they are frozen at commit `9770617` and are edited only when #352 changes, as when it gave `judge.yml` its input `replies_fixture`, `start.yml` its input `shape`, and `GET /connector/tasks/<task>` the keys `ending` and `last_judge_run` (#454), the key `ticket` and the answers their `confirmation` (decision 230).
`tests/test_agreed_shape.py` holds the agreed shape of #352, section 7: the `shape` of a new task in its accepted and refused forms, at 20000 bytes and one more, and as `start.yml` gets it, `AgreedShapeMissing` and its check, also with hostile names, and the new open-result keys `shape_faults` and `skipped_behaviours` passed on untouched.
`tests/test_probe_independent.py` and `tests/test_relay_inputs.py` hold inputs the frozen tests do not use: answers without the person's confirmation of the ticket and a ticket not confirmed, forks, odd task paths, requests sent at once, a head that is not a commit, result keys of another type, and a lone UTF-16 surrogate in each text of each connector route that takes a body and in each `Blamingo-` line of a linked pull request, and a body of 100,000 nested brackets on each connector route and in a delivery.
`tests/test_task_states.py` holds a task's named states in their columns, the migration of an older database and its judge jobs (also with the `neutral` checks of a server before decision 213), a check taken from the judge's result whatever the conclusion of its vault run, a green run of a `Failed` verdict a `failure` check and a red run with a whole `Passed` verdict a `success` check (#594), a failed judge run that gives the task back also when no check can be posted, a judge result kept when its check cannot be posted, `CapReached`, each wrapper state and an unknown state of a judge that keep the task and a head that waited through one, a judge's `NoAttemptLeft` that ends the task, the named judge states held to the auditor's, the conclusions, the could-not-judge checks (`cancelled` for a failed run, a wrapper state, an unknown state and `CapReached`; `timed_out` for a run stopped at its time limit, by GitHub's list of the run's jobs as the real run 47950343816 gave it, and `cancelled` for one cancelled sooner or whose jobs cannot be read), a verified `CouldNotRun` and `TimedOut` with no cause that stay `failure` with their own titles, each cause of the change's doing a `failure` and each of the setup's a `cancelled` could-not-judge check, each titled with its cause, a cause the certificate does not bind that is `CertificateRejected` (#472), a `TimedOut` whose certificate does not verify that is `CertificateRejected`, `WorkspaceChangedDuringRun` a `cancelled` could-not-judge check with the task kept `Judged` and no signing key needed, each other fault of the job (`TaskCannotBeRead`, `SuiteCannotBeOpened`, `SuiteOfAnotherTask`, `VaultUnusable`) a `cancelled` could-not-judge check that ends the task and says to start a new one, a `FeedbackWithheld` taken by the verdict and cause its certificate binds and one whose `verdict` is not its certificate's that is `CertificateRejected`, the vault's own `run_outcome` asked of every judge state and cause so that no result the vault colours red is posted `failure` but the ones without a cause (#596), `JUDGE_RUN_TIME_LIMIT` held to the vault template's `judge.yml`, the not-found and ended-task checks, a superseded notice and the notice of the latest run, a job whose failure cannot be settled, a job of an unknown kind, and the judge run's replies fixture.
Its `test_a_correct_change_with_more_callbacks_at_once_than_the_judge_serves_is_could_not_judge_never_a_failure` (#625) runs the real split runner, with the local transport, on a correct worker pool that calls a sealed test's function from 17 threads at once, and checks the check is `cancelled` and the vault run red; it failed when the server posted that cause as `failure`.
`tests/test_sealed_rerun.py` holds Re-run on the check named Blamingo and Re-run all checks of a judged head (#475).
`tests/test_setup_faults.py` (#670, review A18, A20, A27, B2, B19) was written before its fix and failed on the code before it: a `Passed` verdict whose signing key cannot be read, or does not parse, is a could-not-judge `SigningKeyNotRead` check and an edit posts the verdict once the key can be read, with one judge run; the could-not-judge check of a run with a result offers no edit of the description; a setup cause's check says whether the vault gave the attempt back; and a failed run's check says when the run may have used an attempt.
`tests/test_task_binding.py` holds a task bound to one pull request (decision 229, review A1, A2, A3 and B1): a line edited to another task, and back; another pull request that names a bound task; the task ended by a merge and by a close, and not brought back by a reopen; another task's pass judged by the connector on a pull request's head, which posts nothing; a verdict the connector got before any pull request, posted when one binds the task, also while that run goes on, with no new attempt; a bound task's verdict on a commit that is not its pull request's, and on one that is another task's pull request's head too; a push while the task is judged; the ticket and behaviours shown as inert code and cut within GitHub's limit; and a database from before binding.
`tests/test_lean_check_certificate.py` holds the sealed check of a certificate whose proof record has `lean_check`, and of the real certificate of `experiments/lean-check-461-2026-12-08` issued with `state`, signed again in the test (#600).
`tests/test_rule_did_not_hold.py` (review of 2026-12-12, A16) holds the `action_required` check of a `Passed` verdict whose certificate records a rule that did not hold, posted on a pull request through the fake GitHub, and the `CertificateRejected` of a result that disagrees with its certificate about it; 5 of its 6 tests failed on the server before the fix.
`tests/test_vault_poll.py` holds the look at the list of runs against a small server of its own that answers with an `ETag` and `304`, and one that sends no `ETag`, since the frozen fake sends none (#543).
The fake GitHub has no route for a run's jobs, so those tests answer it by wrapping the fake's `respond` in the test, and the frozen `tests/fake_github.py` is unchanged.
`tests/fake_github.py` can answer a request with a body that is not JSON (`answers_to_garble`).
`tests/test_rate_limit.py` calls `github.api_request` against its own small HTTP server on localhost, with `time.sleep` recorded instead of slept: the waits after a 429 and a 403, with and without a usable Retry-After, and that other statuses keep their rules (#437).
`tests/test_real_engine.py` runs the same server against the real engine (The real engine, below).
The app key is a throwaway RSA key made in the test's temp folder, and the fake checks the app token's signature with its public half.
The stub engine ends each command the way the test's script file says, and writes what the real engine writes where the server reads it: every attempt and its cost in the task files, a `run_sets` entry with the settings and the attempt limits each agent command ran with, a `validations` entry, `commands` in `cluster.json`, `at` in `fix-notes.json` and `prove.json`, the rules of `gap`'s patch as `sentences`, and a result file whose `heldOutOutcome` is `prove.json`'s outcome and whose causes are unnamed without `causes.json`.
It refuses what the real engine refuses where the server could get it wrong: an agent without the shell in the container, a label whose attempts ran with other settings or limits, `gap` on a baseline of fewer than 3 rounds, `prove` at other rounds or another outcome than it recorded, `result` with a held-out label beside `prove.json`.
Its `validate` takes 2 seconds to end at SIGTERM, then records `StoppedByUser` and exits 2, as the real one does once it has killed its containers and removed its images.
The webhook bodies in `tests/fixtures/` are GitHub's example payloads from [octokit/webhooks](https://github.com/octokit/webhooks/tree/main/payload-examples/api.github.com), cut down to the fields a reader needs, and each is signed with the test secret.

Every end the real engine has for a command the server runs (`engine/README.md`) is an end of the stub, and a test runs each:

| Command | Ends of the real engine | Tests |
|---|---|---|
| `validate` | `Completed` (0); `StoppedByDisk`, `StoppedByUser` (2); `NoImageBuilt` (3); a refusal, `StoppedByEngineError` (1) | every Diagnose test; disk stop; validate stopped by a signal; no validated task; exit 2 without a record |
| `run-set` | `Completed` (0); `StoppedByBudget`, `StoppedByUser`, `StoppedByErrors`, `StoppedByUsageLimit`, `StoppedByRateLimits` (2); `StoppedByAuth`, `StoppedByEngineError` (1) | prove that did not complete (its runs are `run-set`'s); limit of the key; other ends; killed mid-run; exit 2 without a record |
| `gate` | `Completed` (0), `StoppedByImage`, `StoppedByUser` (2), each also in `run.json` `gate_commands`, which the server does not read | other ends |
| `gap` | `Written` (0); `NoGateGap`, `BestCaseNotAccepted`, `DidNotApplyAtEveryBase` (3); a refusal (1) | accepted fix; gap with no patch (three cases); other ends |
| `cluster` | `Completed` (0); `StoppedByBudget`, `StoppedByRateLimits`, `StoppedByLimit`, `StoppedByModelErrors`, `StoppedByUser` (2); a refusal (1) | cluster and fix that stop; limit of the key; exit 2 without a record. `StoppedByLimit` needs `--limit`, which the server never gives |
| `fix` | `Written` (0); `NoFix` (3); `Stopped(Budget)`, `Stopped(ModelError)`, `Stopped(LinesRejected)`, `Stopped(StoppedByUser)` (2); a refusal (1) | cluster and fix that stop; gap with no patch; exit 2 without a record |
| `prove --plan`, `pilot-room`, `compare`, `result` | the plan, the room, the comparison or the file (0); a refusal (1). `pilot-room` exits 3 only with `--margin`, which the server never gives | every Diagnose test; a plan with no measured cost; a fix that does not apply |
| `prove` | a verdict (0); a run not `Completed` (2); `StoppedByAuth` (1, no verdict) | prove that did not complete (four cases); fix not accepted |
| any command | exit 2 from `uv run` or the argument parser, before the command records anything; and from a stop signal in a command that records no end of its own (`gap`, `compare`, `result`, `pilot-room`, `prove --plan`), which prints `<command>: StoppedByUser` | exit 2 without a record (seven cases) |

| Test | Shows |
|---|---|
| bad signature | `401`, and no delivery or job is recorded |
| request refused before its body (eight cases) | with the body announced and never sent, the answer comes at once: `413` for 2 MB and for a length of 5,000 digits, `401` without the signature header, `400` without the event header, `411` for a chunked body, `404`, `405`, and `431` for 10 KB of headers; nothing is recorded |
| body not as long as it says | shorter than `Content-Length` is `400`; longer is cut at `Content-Length`, so its signature fails; bytes after a whole delivery are dropped |
| slow senders | 32 connections that each send one byte a second are all answered `408` at 10 seconds, and a signed `ping` sent meanwhile waits for a free handler and is then answered `Pong` |
| ping and repeated delivery | `Pong`; a redelivered `ping` and the second copy of any delivery id are `Duplicate` and add no job |
| replayed body | a signed `pull_request` or `installation` body sent again under a new delivery id, also under another event name, is `409` `ReplayedBody`, records nothing and adds no job; the same delivery id is still `Duplicate`; an `installation_repositories` added, removed and added again, and a `check_run` re-run twice, with the same bodies, are each taken |
| database from before body hashes | its `deliveries` rows get `body_sha256` empty and stay seen |
| body that is not UTF-8 | a signed delivery whose body is not UTF-8 is `400`, and the log holds `UnicodeDecodeError` and not a byte of the body |
| header values in the log (six cases) | an `X-GitHub-Delivery` or `X-GitHub-Event` holding a line break, 3,600 bytes or bytes that are not ASCII leaves none of itself in either log line, the answered delivery's or the refused body's, and shows its placeholder |
| header values in GitHub's form (seven cases) | GitHub's example delivery id and each event the server handles, and `branch_protection_configuration`, the longest GitHub sends, are logged as sent |
| IPv6 scope id in `X-Forwarded-For` | an entry such as `fe80::1%<text>`, whose text holds an escape sequence or a line break, makes the log say the header is not a list of addresses and leaves none of the text in it; `2001:db8::1` is shown |
| install waits for a budget and a config | `WaitingForBudget` after Mine, Validate, Split, and `resume` leaves a job waiting while what it waits for is missing; a repo without an engine config is `WaitingForRepoConfig`; after a restart with a budget the job runs to the pull request; only Mine gets the token |
| accepted fix | Mine, Validate, Split, RunWorkingSet at 3 rounds, Report, Gate, Gap, PlanProof on the gate with gap's variant, PilotRoom, Pilot, JudgePilot, Prove on the gate with gap's variant at 3 rounds, Result, CompareFixWithHead, OpenFixPullRequest; every command's arguments and cap; the plan, the decision, the pilot's tasks, seed, room, margin and figures, the verdict and its power, and the agent settings and limits in the job's data; the commit holds the files of `fix.json` on the default branch's head; the pull request is titled by gap's rules, lists each with its counts, and counts the held-out tasks that passed the merge gate; the check names the verdict with its power, says it was judged on the merge gate, and names its columns "merge-gate pass rate" |
| no merge gate | a config with no `[[gate]]` ends `NoMergeGate` with no engine command, and the check on a pull request gives the reason |
| gap with no patch (three cases) | after `NoGateGap`, `BestCaseNotAccepted` and `DidNotApplyAtEveryBase`, Cluster and Fix run; with `NoFix`, the held-out run without a fix and `Result`, then `MeasuredNoFix`; the caps; the check says the held-out set was measured in one setup and shows no rate |
| fix of the model path | `fix`'s patch is copied into the engine's `variants/` under the job's name and proved on `Tests` |
| cluster and fix that stop (six cases) | a stopped `cluster` and a stopped `fix` are each run again and the job goes on to the pull request, every cap lowered by all recorded spend; three stopped tries end `Failed`; a `fix` or `cluster` stopped at its cap ends `Failed` at once; with the step's limit already spent, no command starts |
| the check shows only its repo's own result file | a result file written by hand beside the runs is not shown; the file a job wrote is, under "Held-out merge-gate pass rate" for its proof on the gate; the same file written again after the job is refused with a sentence that says so |
| proof that does not fit the budget | with $4, `WaitingForLargerBudget` after PlanProof, PilotRoom and BaselineResult, with the rounds, the power, the planned cost of the pilot and the proof, the spend, the budget and the budget needed, $4.29; no pilot or proof attempt; the check says the working set was measured in one setup and shows no rate; `resume`, and a server start with $4.28, leave it waiting; with $4.29 the pilot, the proof and `result` run, and no step before them again |
| proof with too little power to rule out a gain | a plan with a power of 0.16 still runs the pilot and the 3-round proof; the PlanProof step says the proof can accept and cannot say "no gain"; the job ends `FixInconclusive` with `Inconclusive (TooLittlePowerToRuleOutAGain), power 0.16`, and the check shows that line |
| too few matched tasks | 21 held-out tasks and a gate result on 18 of 20 working-set tasks give about 18.9: `TooFewTasks` before any pilot or proof |
| pilot with no room, pilot that fails | room 0 ends `PilotHasNoRoom` with no pilot; a gain of 1 against a margin of 2 ends `PilotFailed` with no proof |
| baseline without a measured cost, fix that does not apply | `PlanProof` fails with the reason |
| prove run that did not complete (four cases) | two `Incomplete` tries then a verdict, each with a lower cap and the planned rounds; three end `Failed`; `StoppedByBudget` ends `Failed` at once; `StoppedByAuth` ends `Failed` and says why |
| limit of the key (three cases) | a `prove` that ends `StoppedByUsageLimit`, and a working-set run and a `cluster` that end `StoppedByRateLimits`, are not run again; the job waits through a server start, and goes on after `resume`, or after a server start once it has waited 5 hours |
| agent settings changed (five cases) | a job resumed after the model, the Claude Code version, the provider, the agent config's `max_turns` or the repo config's `attempt_timeout_seconds` changed ends `SettingsChanged`, names the change, and starts no command |
| run-set killed with the server | the next working-set cap counts the attempt that was Graded and the one still `Running` at its limit: $3.94, not $4.00 |
| validate stopped for disk | `WaitingForDisk`, and `resume` runs Validate again to the pull request |
| validate stopped by a signal | `StoppedByUser` from a signal the server did not send makes the step `Incomplete`, and the next try runs to the pull request |
| exit 2 without a record (seven cases) | `validate`, `run-set`, `cluster`, `fix`, the pilot and `prove` exiting 2 before they record an end, and `cluster` after an earlier stopped one, fail the step with the parser's message |
| other ends of gate, gap and run-set (three cases) | `gate` `StoppedByImage` and `gap` refused fail the step; a working-set run that ends `StoppedByAuth` says why |
| no validated task (three cases) | with images that did not build, `EnvironmentFailed` and the counts per reason, also when `validate` ended `NoImageBuilt` (exit 3); otherwise `NoValidatedTasks` with the counts |
| too few tasks after failed builds | 40 of 59 candidates fail their image build and 19 validate: `TooFewTasks` names the 40 builds as the environment's failure, with the counts per state |
| copies of engine rules | `WORKING_SET_ATTEMPTS`, the provider's variable and file names and the agent config's path are the engine's; the provider is chosen as the engine chooses it; spend per attempt by the engine's rule |
| fix not accepted (Rejected, Inconclusive) | `FixRejected` or `FixInconclusive` with the verdict and reason; no tree, branch or pull request; a later pull request's check shows the verdict, and hyphens for the areas, because the engine writes no "after" for a fix it did not accept |
| fix file changed on the default branch | `FixNeedsRebase` naming the file and both commits; no tree, branch or pull request |
| pull request gets a check run | a completed, neutral check run on the head commit: the change "Not judged", each area with its files and, after an accepted fix, its rate before and after it, no setups compared, merging without a person's review "Locked"; "not measured" for a repo with no job; a job that fails after its check run exists closes it as "Check did not finish"; one token request for three jobs |
| database error outside a job | with the database's write lock held by another process, the idle worker's look at the queue fails, the server logs it and ends with exit code 1, and the job stays `Running`; started again, Validate runs again, Mine does not, and the job goes on |
| `/healthz` with worker threads gone | `503` with `workers_stopped` and the counts |
| server stopped mid-step (SIGKILL, SIGTERM) | at SIGTERM the server waits for the engine command to end; with SIGKILL the command gets SIGTERM from `setpriv` and ends; after restart Validate runs again, Mine does not, and the job runs to the pull request |
| removing the app | the queued job is `Cancelled` at once, the running one before its next step; only one Diagnose job ran at a time |
| fix pull request | the title and body from a result, then tree, commit, branch, pull request and comment on the fake; the same result with `heldOutOutcome` `Gate` counts the tasks that passed the merge gate; a proof with no named area has no row for one |
| step run again, answer lost | the check run, the branch and the pull request are each made once when the call is made twice and when the fake carries out a request and answers `502`; a branch of that name with other content is refused |
| text Blamingo did not write | 27 hostile texts (links, images, autolinks, mentions, issue references, closing keywords, a commit id, HTML, table borders, backticks, line breaks, direction marks) as area, path, cause and fix line: each becomes one code element holding only letters, digits, spaces and character references, and the rest of the check and of the pull request body is the same as with harmless text |
| unmeasured and broken results | hyphens for Pending numbers, and for both rates of an area whose "after" is Pending; no rate at all without a proof; a `TooFewTasks` area has no rate and names the number of tasks the file says it needs; a `TooFewTasks` row without `needed`, or with a total that is 0 or not below it, is refused; a result file with a missing field is refused with the field's name |
| never graded | a working-set task with the outcome `NeverGraded` is in neither the passed nor the failed count of the fix pull request and has its own line; with a `Pending` task the counts are hyphens; an unknown outcome is refused |
| cost | 0.0236 shows as $0.0236 and 0.0288 as $0.0288, where two decimals gave $0.02 and $0.03; 0.5 shows as $0.50 |
| manifest | its events and permissions are the ones the server uses, Issues read-only among them |
| too few tasks (five cases) | with a budget set, a fork with no merged pull requests ends `NoMergedPullRequests` and names the repo it was forked from, a repo that is not a fork ends the same way without that sentence, no candidate after Mine and no Validated task after Split end `NoValidatedTasks`, and 9 held-out tasks end `TooFewTasks`; no command that spends starts; the check on a later pull request gives the reason |
| the copied minimum | `MIN_HELD_OUT_TASKS` equals `MIN_TASKS` in the engine's `prove.py` |
| Re-run on the check | `check_run` and `check_suite` `rerequested` each queue a Check job for the pull request of that commit, with no pull request in the payload; with no earlier Check job for the commit the delivery is `Ignored` |
| Re-run on the check named Blamingo (`tests/test_sealed_rerun.py`) | on a could-not-judge check, the judge runs again for the head with the task, agent and model of its judge job, and the check becomes `success`; the same body under a new delivery id is `ReplayedBody` and the same delivery id `Duplicate`; a press `Ignored` while the task was `Judging` is taken when the same body comes after the run, and only then is it `ReplayedBody`; Re-run all checks judges a linked head again; a Re-run while the task is `Judging`, of `Blamingo review` on a linked head, of another app's check run or suite, of an older head's check after a newer head was judged, of an ended task's check and of a "task not found" check is `Ignored`; a review check of a server before decision 213, named `Blamingo`, gets a Check job; every could-not-judge check and the check of a verdict say a Re-run spends one of the task's attempts |
| token for Mine | Mine gets a token made for it, not the one a Check job left in the cache |
| fix beyond its files | a proved variant that adds an executable file and deletes a file ends `FixNeedsRebase` naming both; no tree, branch or pull request |
| two setups side by side | with a setups file, the step CompareSetups runs `compare --arm <first> --arm <second> --outcome Tests --json` on the stored run it names, and the check shows each setup's agent, attempts passed and mean cost (an unknown cost as "at least"), the gap with its p and whether it is shown, the cost per task, and the run, the task files' sha256 and the write-up; a file with one setup fails the step, and the check says "Check did not finish" |
| committed setups files | each file in `setups/` loads and names a write-up that is in the repo |
| percent and summary size | 43 of 48 shows 89%; a pull request in 2,000 areas gets a summary within 65,535 characters that says how many areas are not shown |
| settings out of range | a budget of `0`, `nan`, `inf`, a negative or a word, and a port, worker count or mine window that is not a whole number from 1, are each refused with the setting's name |

### The real engine

The stub is kinder than the engine wherever nobody wrote the difference down, so `tests/test_real_engine.py` runs one `Diagnose` job with the engine's own code behind the server's adapter.
`tests/real_engine.py` stands where `blamingo-engine` stands (`uv run --project engine python tests/real_engine.py`) and runs the engine's `cli.main()` with only what needs GitHub, Docker, a paid agent or a model call stood in:

| Stood in | With |
|---|---|
| `mine` | the tasks of the stored run `REAL_ENGINE_STORED_RUN` (default `~/blamingo-runs/zarr-developers__zarr-python/v1`) without their attempts, and its repo's `mirror.git`, copied into the test's runs folder; the stored run is never written |
| `validate` | a `validations` entry only: the stored tasks are Validated, and `mine`'s copy names their gate records, and the stored attempts' results of the same gate, by the gate of now; the stored records were made under its name before decision 204, so without this `gate` would make every record again with Docker and the job would pass its 1500 s |
| `run_attempt`, the agent and its Grade | a stored attempt of the same task, its diff, cost, grade and gate result, under the label, number and settings the real `run_attempt` records: `opus-working` for `baseline` and `pilot-none`, `lint2-pilot-rule` for `pilot-fix`, `lint-none` and `lint-rule` for the held-out arms; a cell with none gets another label's attempt, with a made-up gate pass for a fix arm |
| `agent show`, the key check | fixed answers; no Claude Code is started and no model is called |

The repo of the fake is given zarr-python's engine config, gate included, and the engine's `agents/`, `variants/` and ticket template are copied, so `gap` writes its variant into the test's folder.
`REAL_ENGINE_FIX_COSTS_AS_BASELINE=1` makes a fix arm's cells cost what the baseline's do, so the replayed proof can end `Accepted`; nothing such a run prints is a result.
The test is skipped on a machine without the stored run or `uv`, and takes about 2 minutes on a Linux VM (126 s at a load of 10 to 12 on 2026-11-19).
A second test runs the check of a MadHacks pull request as it runs live: the engine's own MadHacks config, no budget, the committed `setups/Arunjay4213__MadHacks.toml`, and a copy of the stored run `REAL_ENGINE_MADHACKS_RUN` (default `~/blamingo-runs/Arunjay4213__MadHacks/v1`, its `run.json` and `tasks/`) behind the engine's own `compare`, through the same `real_engine.py`; the one command it runs is not paid and has nothing stood in. It takes about 3 seconds.

| Test | Shows, on the real engine's files |
|---|---|
| gap fix through the real engine | `gap` writes a patch of 5 rules; the plan is 3 rounds; PilotRoom, Pilot, JudgePilot and Prove run; the verdict is `Accepted` on the gate; the pull request is titled "Add the 5 rules coding agents miss in this repo", lists each rule with the human and agent shares and the tasks where the miss repeats, never says "No cause named" or "with the tests of each one hidden", and counts "Held-out tasks whose every attempt passed the merge gate", 15 of 25 before; the check names its columns "Held-out merge-gate pass rate", says they are not about correctness, and shows no review rule |
| a MadHacks pull request | the install ends `NoMergeGate` with no engine command; the pull request's check runs CompareSetups and is titled "2 agent setups compared on 24 past pull requests"; it shows the figures of `experiments/madhacks-agents-md-2026-11/README.md`, main comparison: without the repo's `AGENTS.md` and `CLAUDE.md` 17 of 24 attempts passed every hidden test at $0.3031, with them 18 of 24 at $0.3103, p = 1.0000, cost higher on 16 tasks and lower on 8, with the run and the write-up named; the change "Not judged"; the `NoMergeGate` reason; merging without a person's review "Locked" |

## Contracts

### HTTP

| Request | Answer |
|---|---|
| `GET /healthz`, every worker thread alive | `200 {"status": "ok", "workers_alive": 2, "workers": 2}` |
| `GET /healthz`, a worker thread gone | `503 {"status": "workers_stopped", "workers_alive": 1, "workers": 2}` |
| any other path; the wrong method for a path | `404`; `405` |
| `POST /webhook`, signature wrong or missing | `401 {"error": "bad signature"}`, nothing recorded |
| `POST /webhook`, without `X-GitHub-Delivery` or `X-GitHub-Event` | `400`, nothing recorded |
| `POST /webhook`, without `Content-Length`, or with `Transfer-Encoding` | `411`, nothing recorded |
| `POST /webhook`, not JSON, a lone UTF-16 surrogate in any text or key (see below), arrays or objects nested deeper than Python's recursion limit, or a handled event without its documented fields | `400 {"error": "payload does not have the documented shape"}`, nothing recorded |
| `POST /webhook`, delivery id seen before | `200 {"result": "Duplicate"}` |
| `POST /webhook`, a new delivery id with a body recorded before, for any event but `installation_repositories`, `check_run` and `check_suite`; or a `check_run` or `check_suite` that would queue a judge job, with a body recorded before as `Accepted` | `409 {"result": "ReplayedBody"}`, nothing recorded |
| `POST /webhook`, `ping` | `200 {"result": "Pong"}` |
| `POST /webhook`, an event below | `202 {"result": "Accepted"}` |
| `POST /webhook`, any other event or action | `200 {"result": "Ignored"}` |

The signature is `X-Hub-Signature-256`, HMAC-SHA256 of the raw body with the webhook secret.
A delivery and everything it causes are written in one transaction, with the SHA-256 of its body in `deliveries.body_sha256`.

The signature covers neither `X-GitHub-Delivery` nor `X-GitHub-Event`, so a captured delivery could be sent again under a new id.
Such a body is `ReplayedBody` and records nothing, so a replay cannot add rows either.
The window is the life of the `deliveries` table, which the server never empties, as for delivery ids: a captured body does as much harm a month later, and the payloads checked do not repeat for a real event, because each holds something GitHub changes with each event (a new installation's id, a pull request's `updated_at`), and a `ping` refused would have changed nothing.
For the same reason the log shows these two headers as sent only in GitHub's documented form, and otherwise a fixed placeholder, so a line break, 8 KB of text or a byte that is not ASCII in either never reaches it.
A delivery id must be a lowercase GUID such as GitHub's example `72d3162e-cc78-11e3-81ab-4c9367dc0958` (`listener.DELIVERY_ID_FORM`), else it shows as `<not a GitHub delivery id>`.
An event must be lowercase letters and underscores, at most 40 characters, as every GitHub event is (`listener.EVENT_FORM`), else it shows as `<not a GitHub event name>`.
The store keeps both as sent: the check is for the log only.
"Redeliver" in GitHub sends the same `X-GitHub-Delivery` as the first delivery (GitHub's "Best practices for using webhooks"), so it is `Duplicate`, as before; the id is checked first.
`ReplayedBody` is `409` and not `200` so that GitHub's list of deliveries shows it as failed should GitHub ever send one.
`installation_repositories`, `check_run` and `check_suite` are left out (`webhook.REPEATABLE_BODY_EVENTS`): their payloads hold nothing that changes from one event to the next, so the same body comes again when the same person adds, removes and adds a repo, or re-runs a check run that nothing changed (GitHub: "the check run itself is not updated").
A `check_run` or `check_suite` that would queue a judge job is left out only until a delivery of its body is `Accepted` (see Re-run on the check named Blamingo): a judge run can spend an attempt, and after it GitHub shows the new check run, whose Re-run sends another body.
A body of another event sent as one of these is `Ignored`, because none of their actions is an action of another event handled here.
A lone UTF-16 surrogate is a JSON escape from `\uD800` to `\uDFFF` without its pair, such as `\ud800` alone.
It is not text and has no UTF-8 form, so the store, the logs and the vault's inputs must not get one.
`relay.load_json` decodes every request body, the webhook's and the connector's, and refuses one anywhere in it, so a `Blamingo-Task:`, `Blamingo-Agent:` or `Blamingo-Model:` line that holds one gets no job and no check.
Every answer carries `Connection: close`: one connection serves one request.

Until the signature is checked the sender is unknown, so the listener sets every limit itself.
The path, the method, the three GitHub headers and `Content-Length` are checked before a byte of the body is read.
The constants are in `listener.py`.

| Limit | Value | Over it | Why this value |
|---|---|---|---|
| `MAX_BODY_BYTES` | 1 MB | `413`, from `Content-Length`, body unread | GitHub's cap is 25 MB, but its example `pull_request` payload is 28 KB and the largest one is about 0.8 MB (a pull request text of 65,536 characters, each written as two `\uXXXX` escapes); an `installation` payload is 3 KB plus about 140 bytes per repo |
| `MAX_HEADER_BYTES` | 8 KB, request line included | `431` | a delivery has under 1 KB of headers, and a proxy adds a few lines |
| `REQUEST_DEADLINE_SECONDS` | 10 seconds from accepting the connection to the last byte of the body, however the bytes are paced | `408` | GitHub gives up on a delivery after 10 seconds |
| `CLOSE_WAIT_SECONDS` | 1 second to send the answer and for the sender to close | the connection is closed | unread request bytes are read and dropped in this time, so that closing does not reset the connection before the sender has the answer |
| `MAX_CONNECTIONS` | 32 requests served at once | further connections wait, 32 of them in the kernel's queue, and are served in order | bounds the memory for requests at about 32 MB; a request whose body is here is answered in milliseconds |

A body shorter than its `Content-Length` is `400` when the sender closes and `408` when it stalls.
Bytes beyond `Content-Length` are never kept.

| Event and action | Effect |
|---|---|
| `installation` `created` | each repo becomes `Installed`; one `Diagnose` job per repo that has none unfinished |
| `installation_repositories` `added` | the same, for the added repos |
| `installation` `deleted` | each repo of the installation becomes `Removed`; its unfinished jobs but `Vault` jobs are cancelled |
| `installation_repositories` `removed` | the same, for the removed repos |
| `pull_request` `opened`, `synchronize`, `reopened`, with no `Blamingo-Task:` line | one `Check` job for the pull request's head commit |
| `pull_request` `opened`, `synchronize`, `reopened`, `edited`, with a `Blamingo-Task:` line | when the head's repo is this repo: the task bound to the pull request notes the head; then one `judge.yml` vault job for the head when the task is of this repo, `Sealed` or `Judged`, bound to this pull request or to none (it is then bound to it), and its latest judge run that did not fail was not for this head; a `Verdict` notice when that run was for this head and its check is not the newest on it; the head waits when the task is not yet `Ended`, `Sealed` or `Judged`; one `NoticeCheck` job `PullRequestOfAnotherTask` when the pull request is bound to another task that has not ended, `TaskNotFound` when no task of this repo has the line's id, `TaskOfAnotherPullRequest` when the task is bound to another pull request, or `TaskEnded` when the task is `Ended` (see Task and pull request). `Ignored` otherwise. No `Check` job |
| `pull_request` `closed` | the task bound to the pull request that has not ended ends, `PullRequestMerged` when `merged` is true, else `PullRequestClosed`, and a head of it that waited is dropped; `Ignored` when no such task is bound |
| `check_run` `rerequested` of this app's check named `Blamingo`, at the `head_sha` of its task's newest judge job | one `judge.yml` vault job for that head, its task, agent and model those of the latest judge job of the head, when the task is `Sealed` or `Judged`; `Ignored` otherwise. No `Check` job |
| `check_suite` `rerequested` of this app | the same `judge.yml` vault job when the payload's `head_sha` is that of its task's newest judge job, and the `Check` jobs of the row below |
| `check_run` `rerequested` of any other check, `check_suite` `rerequested` | one new `Check` job for each pull request that an earlier `Check` job of this repo checked at the payload's `head_sha`; `Ignored` when there is none and no judge job was queued |

"Re-run" on one check sends `check_run`, and "Re-run all checks" sends `check_suite`.
The pull request is taken from the server's own earlier job because GitHub leaves `pull_requests` empty in both payloads for a pull request from a fork.

#### Re-run on the check named Blamingo

Re-run on the sealed check of a head judges that head again (#475).
It does exactly what the connector's `.../changes` with that head, agent and model does (`relay.start_judging`): it moves a `Sealed` or `Judged` task to `Judging` and queues `judge.yml`, whether or not that head was judged before, so the vault counts the attempt and the spend against the task's cap as for any judge run.
A task that is `Judging` or `Ended` gets nothing, as `.../changes` is `409` there.
The head is linked to a task by the server's own judge jobs, never by the payload: a judge job exists only for a head of the repo itself, from a pull request or from the connector.
Only the head of the task's newest judge job is judged again, so a Re-run on the check of an earlier commit never replaces the verdict of the task's latest change or spends an attempt on it.
The check is told apart by the payload's `check_run`: its `app.id` must be `BLAMINGO_APP_ID` and its name `Blamingo`.
GitHub sends `check_run` `rerequested` only to the app that made the check run, and this app names only the sealed check `Blamingo`; the app's id is checked as well.
A `check_suite` must be of this app too.
A Re-run that is not of this app, or a check named `Blamingo` at a head that is not its task's newest judged head, such as a "task not found" check or a review check of a server before decision 213, gets the `Check` jobs of the review check's Re-run, which a linked pull request never has.
A Re-run that would queue a judge job is a replay, `ReplayedBody`, only when a delivery of the same body was `Accepted`, since each judge run can spend an attempt.
A press that was `Ignored`, such as one while the task was `Judging`, blocks nothing: pressing Re-run again on the same check run sends the same body, and it is taken.
The check's summary says that a Re-run judges the change again and that a judge run spends one of the task's attempts unless the vault gives it back for a fault of its setup that the change cannot cause (`sealedcheck.RE_RUN_SPENDS`), on every check of a judge's result and every could-not-judge check.

### The connector's API

The editor's connector (`connector/`) calls these routes through the same listener; the contract is issue #352, section 2.
Each request only records and queues, as `/webhook` does.

| Request (`Authorization: Bearer <token>`) | Answer |
|---|---|
| `POST /connector/tasks` `{"ticket", "repo", "base"}`, optional `"shape"` | `202 {"task", "stage": "Reading"}`; the id is `t<yyyymmdd>-<n>`; queues `start.yml` with `requested_by` the token's person, the token's replies fixture, and `shape`, the proposal's JSON text (UTF-8, non-ASCII characters not escaped), empty when the key is missing or `null`; the task keeps the same text in its `shape` column |
| `POST /connector/tasks/<task>/answers` `{"confirmation": "TicketConfirmed", "answers": <personanswers JSON>}` | `202 {"stage": "Sealing"}`; `answered_by` is set to the token's person; queues `seal.yml` with `answers` alone, so the confirmation never reaches the test writer; `409` unless `WaitingForAnswers` |
| `POST /connector/tasks/<task>/answers` `{"confirmation": "TicketNotConfirmed"}` | `202 {"stage": "Ended"}`; ends the task with the ending `TicketNotConfirmed` and queues nothing; `409` unless `WaitingForAnswers` |
| `POST /connector/tasks/<task>/changes` `{"head", "agent", "model"}` | `202 {"stage": "Judging"}`; queues `judge.yml`; `409` unless `Sealed` or `Judged`; `400` when `head` is not a commit of 40 lowercase hex characters, as `git rev-parse HEAD` prints it |
| `GET /connector/tasks/<task>` | `200 {"task", "stage", "ticket", "result", "ending", "last_judge_run"}`, `ticket` the ticket exactly as `POST /connector/tasks` received it, read from the inputs of the task's start job (`Store.ticket`, which the check's summary shows too; `null` for a task without one, which only a test makes), `result` the last open result exactly as the job wrote it, or `null`; `ending` the task's `TaskEnding` and `last_judge_run` its latest judge run's `JudgeRunState`, by name, from the task's columns (below) |
| no token, or one the server did not issue | `401` |
| a task id not of `sealedvault.NAME_FORM` (after percent-decoding) | `400` |
| a task of another repo than the token's, no such task, or a `repo` in the body other than the token's | `404` |
| a body that is not a JSON object, or a key above missing or not a text that is not empty (`answers`: not an object) | `400` |
| answers without `confirmation` `TicketConfirmed` or `TicketNotConfirmed` at the body's top level (`relay.Confirmation`) | `400` with the fixed error `relay.CONFIRMATION_ERROR`; nothing is queued and the task still waits (decision 230: the coding agent writes the ticket, so the server seals only a ticket the person confirmed) |
| a body with a lone UTF-16 surrogate in any text or key, at any depth (`ticket`, `repo`, `base`, `shape`, the texts of `answers`, `head`, `agent`, `model`, or a key) | `400` with the fixed error `relay.LONE_SURROGATE_ERROR`, which never holds what was sent; checked where the body is decoded, before any other key is read, so nothing is stored or dispatched |
| a body that nests arrays or objects deeper than Python's recursion limit (on Python 3.12 on a Linux VM, 5,000 levels are read and 10,000 are refused) | `400` with the fixed error `relay.TOO_DEEP_ERROR`, checked in the same place |
| a `shape` that is not a list of at most 20 entries, each an object of exactly `name` (matching `^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$`, ASCII only, with no final line break, of at most 200 characters), `kind` (`function`, `method` or `class`), `signature` (a text of at most 300 characters) and `change` (`New` or `Changed`) | `400` with the fixed error `relay.SHAPE_FORM_ERROR`, which never holds what was sent |
| a `shape` whose JSON text, as the server would send it, is over 20000 bytes | `400` with the fixed error `relay.SHAPE_TOO_LONG_ERROR`; nothing is dispatched |
| another action after the task id; the wrong method | `404`; `405` |

Every error answer is `{"error": "<why>"}`.
A request that moves a stage checks and moves it in one transaction, so of two sent at once one is `409`.
A token is `blc_` and 43 random characters; `connector-token` prints it once and the `connector_tokens` table keeps its SHA-256, the person, the repo and the replies fixture.
No answer holds the vault token or anything from `vault/`.

| `TaskStage` | Meaning |
|---|---|
| `Reading` | `start.yml` is queued or running |
| `WaitingForAnswers` | its result is `ReadyForAnswers` |
| `Sealing` | `seal.yml` is queued or running |
| `Sealed` | its result is `Sealed` |
| `Judging` | `judge.yml` is queued or running |
| `Judged` | its result is one of `JUDGE_VERDICTS`: `Passed`, `Failed`, `CouldNotRun`, `TimedOut`, `FeedbackWithheld`, `WorkspaceChangedDuringRun` or `AgreedShapeMissing`; another change may be judged |
| `Ended` | any other result of a start or seal run (a job's or a wrapper's state, such as `RepoNotAllowed` or `CapReached`, or one the server does not know); a judge result in `JUDGE_ENDINGS`: `NoAttemptLeft`, `TaskNotStarted`, `TaskNotSealed`, `TaskCannotBeRead`, `SuiteCannotBeOpened`, `SuiteOfAnotherTask` or `VaultUnusable`; or a start or seal run failed before it had a result. The result stays the last one read |

A task moves out of `Reading`, `Sealing` or `Judging` only when its vault job ends, so a `Judged` task already shows what became of its check.
A judge run that fails before it has a result does not end the task: it goes back to the stage it had when the run was queued, `Sealed` or `Judged` (the job's `returns_to`), with the result it had.
So does a judge result that judged nothing (`vault.judge_run_failure`): one of the vault's wrapper states in `JUDGE_WRAPPER_STATES` but `CapReached` (`RepoNotAllowed`, `BaseNotFound`, `HeadNotFound`, `TicketTooLong`, `ShapeTooLong`, `FixtureNotFound`, `ImageNotBuilt`) is the failure `WrapperState`, and any state in none of the named sets, or one that is missing or not a text, is `UnknownState`.
The judge states the server knows are named in `states.py`, and a test holds `JUDGE_VERDICTS` and `JUDGE_ENDINGS` to the auditor's `jobs.JudgeState`, so a new state of the auditor or the vault is taken only by a deliberate change.
A start's or seal's `CapReached`, the vault's wrapper state when the task's spend cap (`cap_usd_per_task` in `vault.toml`) is used up (decision 213), ends the task like any other wrapper state, with the ending `Result`.
The vault writes no `CapReached` for a judge run, whose proofs end `CapReached` inside a usual verdict; one that came all the same would have judged nothing, so the task goes back to `Sealed` or `Judged` as for a failed run and keeps its last result, `last_judge_run` is `CapReached`, and the check is a `cancelled` could-not-judge check that says the cap is used up.

Besides its stage, each task keeps these named states in its own columns of the `tasks` table; its `detail` column is a line for the operator, and nothing reads a state from it.
`GET /connector/tasks/<task>` gives `ending` and `last_judge_run`, so the connector can tell the agent why a task ended or a judge run judged nothing; it gives neither the check columns nor `detail`.
The state a `WrapperState` or `UnknownState` run's result held is not given, since no column keeps it.

| Column | Values |
|---|---|
| `ending` (`TaskEnding`) | `NotEnded`; `Result` (the result's state ended it); `VaultRunEndedWithoutResult` (the run completed and its result file is not on `vault-data`) or `VaultJobFailed` (any other failed step: GitHub refused the dispatch, the run was never listed, the vault token could not be read, the result is not a JSON object of the task, or an error outside a step), for a start or seal run; `TicketNotConfirmed` (the person did not confirm the ticket in the connector's form, so nothing was sealed); `PullRequestMerged` or `PullRequestClosed` (the pull request the task is bound to was merged, or closed without a merge). A task is `Ended` exactly when its ending is not `NotEnded`; `Store` refuses any other pair |
| `binding` (`TaskBinding`), `pull_request`, `pull_request_head` | `Unbound`, with the other two null; or `Bound`, with the pull request's number in the task's repo and the head GitHub last sent for it (see Task and pull request) |
| `last_judge_run` (`JudgeRunState`) | `NotRun`, `ResultRead`, `CapReached`, or the judge run's failure, `VaultRunEndedWithoutResult`, `VaultJobFailed`, `WrapperState` or `UnknownState` (the result's state itself is in the judge job's `result` and in the task's `detail`) |
| `check_state` (`CheckState`) | the latest judge run's check: `NoCheck`, `Queued` (a failed run's check waits in its `NoticeCheck` job), `Posted`, `CertificateRejected`, `SigningKeyNotRead` (the server could not read the vault's public signing key, so a could-not-judge check was posted), `HeadOfAnotherTask` (a failure that says the head is another task's pull request's was posted instead of the verdict) or `CheckNotPosted` (see The sealed check) |
| `check_conclusion` | `success`, `failure`, `cancelled`, `timed_out` or `action_required` when a check was posted, else null; `neutral` only on a row from a server before decision 213, which posted it for verdicts such as `CouldNotRun` (nothing posts it now) |
| `check_not_posted_reason` | `NotInstalled`, `PostFailed`, `NoPullRequest` (the task is bound to no pull request) or `NotHeadOfPullRequest` (the head is not its pull request's, see Task and pull request) when `CheckNotPosted`, else null |

The columns are added when the server opens a database without them, new or old, after `BEGIN IMMEDIATE`.
A task from before `binding` is `Unbound`, and `waiting_heads` of a server before it, whose rows name no pull request, is made again empty, with a log line that counts the heads dropped.
For an old database that one pass fills each task's `last_judge_run` and check from the newest finished judge job of the task in the `jobs` table, and its ending from the start of its `detail`, the only place the server before them kept it.
A judge job that server queued and that has not ended gets `returns_to`: `Sealed` while its task's result is the seal's, else `Judged`.
`blamingo-server tasks` prints each task's stage, `ending`, `pull request`, `judge` and `check` from these columns, then the detail, such as `Judged  ending NotEnded  pull request #12  judge ResultRead  check CheckNotPosted NotInstalled  judge Passed`.

#### Vault jobs

A `Vault` job is one run of one of the vault repo's workflows, with a request id of 16 random hex characters made when it is queued, so a run-name and a result file are never another run's, even after the database is lost.
It is reached with the vault token alone, never as the app.

| Step | What it does |
|---|---|
| `Dispatch` | `POST .../actions/workflows/<job>.yml/dispatches` with `ref: main` and exactly the workflow's inputs, sent once. A later attempt (after a stop or a lost answer) first looks for the run for up to 300 seconds, a lost answer counting as not listed yet, and dispatches again only when it is not listed; after 3 such attempts the job fails |
| `WaitForRun` | Lists the workflow's runs (`event=workflow_dispatch`, `branch=main`) every `BLAMINGO_VAULT_POLL_SECONDS` until the run whose `display_title` is `<job> <task> <request>` is `completed`. Each list is asked for with the `ETag` of the last answer to the same request as `If-None-Match` (`github.api_get_unless_unchanged`), and a `304` reuses that answer. A run not listed 300 seconds after the step starts fails the job; a lost answer is asked again. For a judge run it then records in the job's data `run_time_limit` (`RunTimeLimit`, see The sealed check) |
| `ReadResult` | Reads `open/<task>/<job>-<request>.json` on `vault-data` through the contents API, whatever the run's conclusion. Not there, or holding only the placeholder `{"state": "RunStarted"}` the run writes before the auditor runs (a run that stopped early): the step fails with `VaultRunEndedWithoutResult`, so `RunStarted` is never read as a result. A judge's result that judged nothing is kept in the job's `result` and fails the step with `WrapperState` or `UnknownState` (see the tasks table above) |
| `PostSealedCheck` | Judge jobs only; see The sealed check |

The server reads a vault run's `conclusion` in two places only, and never for a verdict or a task's stage: `WaitForRun`'s step detail, a log line, and `VaultClient.run_time_limit`, which tells whether a judge run that ended without a verdict was stopped at its time limit, for the could-not-judge check's `timed_out` (#468, #471).
A vault run is green whenever its job reached an outcome, a `Failed` verdict among them, and red only when the job broke (`vault-repo/README.md`, A run's colour); every verdict and stage comes from the result `ReadResult` reads (`tests/test_task_states.py`, issue #594).

At most one `Vault` job runs at a time; the others stay `Queued` in order.

The vault token is the Linux VM's gh token, so its 5000 requests an hour are shared with every `gh` call on a Linux VM.
At the 2-second poll a running vault job sends 1800 requests an hour, and GitHub counts only those answered `200`: about one when the run is listed and one at each change of its status.
On 2026-12-09 an in-progress run of another repo, asked for every 2 seconds for 3.5 minutes with its `ETag`, got one `200` and 89 `304` answers, and the `304`s left the rate limit as it was (`experiments/efficiency-2026-12/vault.md`).
Without an `ETag` from GitHub, every request counts: 1800 an hour, 36% of the token's limit, while a vault job runs.
A vault job that fails, in a step or outside one, moves its task in the same database transaction that marks it `Failed`, so no call to GitHub sits between the two.
A job whose `ReadResult` succeeded is not failed for its task: the result stands, and a judge's check that was not posted is `PostFailed`.
A server stopped during a step requeues the job, and the step is run again; a dispatch already made is found by its run-name, not made again.

#### The sealed check

A pull request is linked to a task by a line `Blamingo-Task: <task>` in its description; `Blamingo-Agent:` and `Blamingo-Model:` lines give the judge's `agent` and `model`, `unknown` when missing or empty.
A linked pull request never gets the earlier review check.
A linked pull request whose head is in another repo, such as a fork, is `Ignored` and gets no check: anyone can open one and copy a task's line, which would spend the task's attempts and run code nobody with access to the repo pushed on the vault's runner, and a check would tell them which task ids exist.
A line that names no task of the pull request's repo, an unknown id or a task of another repo alike, queues a `NoticeCheck` job `TaskNotFound`, at most one per head whatever ids its lines name, and no judge run: its step `PostNoticeCheck` posts a `failure` check named `Blamingo`, titled "Blamingo task not found", with the line's id in an indented code block.
A line that names an `Ended` task of the repo queues a `NoticeCheck` job `TaskEnded` the same way: a `failure` check titled "Blamingo task ended".
A head that arrives while the task is `Reading`, `WaitingForAnswers`, `Sealing` or `Judging` waits in the table `waiting_heads` with its pull request's number, one per task, a later head replacing an earlier one.
When the running vault job ends and the task is `Sealed` or `Judged`, the waiting head is taken up as a delivery of its pull request would be (Task and pull request); when the task is `Ended`, it is dropped.
`.../changes` never waits: it is `409` outside `Sealed` and `Judged`, as #352 states.
`judge.yml` gets `replies_fixture`, the replies fixture of the token that made the task (empty for none), on both paths, as `start.yml` and `seal.yml` do.

#### Task and pull request

A task belongs to one pull request (`docs/DECISIONS.md`, decision 229): the coding agent writes the `Blamingo-Task:` line, so the server does not take it on trust.

| Rule | What the server does |
|---|---|
| Binding | A task is bound to the first pull request of its repo whose description names it while it is `Sealed` or `Judged`; the task keeps its number and the head GitHub last sent for it (`binding`, `pull_request`, `pull_request_head`). A head that waited is bound when it is taken up. |
| Another pull request | A pull request that names a task bound to another one is not judged and gets a `TaskOfAnotherPullRequest` notice: a `failure` titled "Blamingo task belongs to another pull request", which names that pull request. |
| Changing the line | A pull request bound to a task that has not ended, whose line names another task, is not judged for it and gets a `PullRequestOfAnotherTask` notice: a `failure` titled "This pull request belongs to another Blamingo task", which shows the named id in an indented code block. Once its task has ended, such as with `NoAttemptLeft`, the pull request may name a new task. |
| Merged or closed | `pull_request` `closed` ends the bound task, `PullRequestMerged` or `PullRequestClosed`; a judge run going on then changes nothing of the task, and a reopened pull request's line gets `TaskEnded`. |
| Where a check goes | A judge run's check, and a failed run's could-not-judge check, is posted only for a task bound to a pull request, and only when the run was started by a delivery of that pull request (its number is in the judge job's data) or its head is the pull request's newest head. Otherwise nothing is posted and the check is `CheckNotPosted` `NoPullRequest` or `NotHeadOfPullRequest`; the verdict stays on the task, which the connector reads. |
| No pull request yet | When a pull request then binds the task and its head is the head of the task's latest judge run that did not fail, a `Verdict` notice posts that run's check with no new run and no attempt; the same is done when a check posted since covers it, such as a `PullRequestOfAnotherTask` notice after the line is put back. |
| One commit, two tasks | A verdict whose head is also the newest head of another task's pull request is not posted: a `failure` titled "This commit is the head of another Blamingo task's pull request" is posted instead (`HeadOfAnotherTask`), since a check on a commit counts for every pull request of that commit. |

A `TaskOfAnotherPullRequest` or `PullRequestOfAnotherTask` notice is not queued again while the same notice is the newest check the server put or will put on the head; the newest is taken in the order the jobs were made (`relay.newest_check_on`).
A `Verdict` notice whose head a later judge job of the task has is `Superseded`, as a `JudgeRunFailed` notice is.

Every check named Blamingo but "Blamingo task not found" names its task (`sealedcheck.about_task`): its title stays the verdict's, and its summary opens with the task id and the first non-empty line of the task's ticket, cut at 300 characters, and ends with the whole ticket as `start.yml` got it and the `behaviours` of the task's `Sealed` result, one line each as `<name> (<basis>): <text>`.
The ticket and the behaviours are each in an indented code block, with every control and format character but a line break and a tab shown as U+FFFD, so no backtick, tag, markdown or direction mark in them can end the block or reorder what is shown.
GitHub refuses a summary or details text over 65535 characters ([REST API, check runs](https://docs.github.com/en/rest/checks/runs)) and does not say how it counts them, so the server counts bytes of UTF-8 and cuts the end of a longer text, with a note that says so (`sealedcheck.OUTPUT_MAX_BYTES`); the task and the first line, at the start, are always shown.

A judge run that fails before it has a result (`VaultRunEndedWithoutResult`, or `VaultJobFailed` from any other failure), or whose result judged nothing (`WrapperState` or `UnknownState`), gives the task back as `Sealed` or `Judged` (see the tasks table above) and records the failure in `last_judge_run`, in the transaction that fails the job.
The same transaction queues a `NoticeCheck` job `JudgeRunFailed`, which names the failed judge job and keeps its `run_time_limit`, and for `WrapperState` or `UnknownState` keeps the result's `state`, and sets the task's check to `Queued`; the job posts the could-not-judge check (below) on the head, titled "Blamingo could not judge this change: <failure>", that shows that `state` as JSON in an indented code block.
Its conclusion is `timed_out` when `run_time_limit` is `Hit`, else `cancelled`.
The task's check then becomes `Posted` with that conclusion, or `PostFailed` when the job fails, but only while that judge job is the task's latest: a later judge run sets its own.

| `RunTimeLimit` | When |
|---|---|
| `Hit` | GitHub gave the run `timed_out`; or it gave it `cancelled` and, by GitHub's list of the run's jobs (`GET .../actions/runs/<id>/jobs`), a job is `timed_out` or ran for at least `vault.JUDGE_RUN_TIME_LIMIT` (60 minutes, the `timeout-minutes` of the vault's `judge.yml`) |
| `NotHit` | any other conclusion, or `cancelled` with every job shorter: a person cancelled it |
| `NotKnown` | `cancelled` and that list cannot be read or gives no job's times; also a notice queued by a server before #468 |

GitHub gives a run whose job hit `timeout-minutes` the conclusion `cancelled`, not `timed_out`, for the run and for the job: the judge run of `t20261207-9` (run 47950343816 of the vault repo) ran its job from 00:04:33 to 01:04:50 on 2026-12-08, both are `cancelled`, and its annotation says "The job has exceeded the maximum execution time of 1h0m0s".
So the length of the job tells a timeout from a person's cancel.
A notice whose head a later judge job of the task has is `Superseded` before it posts anything, so a late notice never covers a newer verdict.
Without an installation on the task's repo no job is queued and the check is `CheckNotPosted` `NotInstalled`.
Its head is not taken as judged, so pushing again, editing the description or Re-run on the check judges it.
Its summary says the run spent no attempt for a wrapper state, which the vault writes with no judge run, and otherwise that it counted one if the vault's judge had begun before the run ended, since the judge counts the attempt before it runs anything (`auditor/README.md`, The jobs).
A failed start or seal run ends the task with the failure as its `ending`.

The check named `Blamingo` on a linked pull request is `success` only for a `Passed` verdict whose certificate verifies and records no rule of the ticket that did not hold, since GitHub counts `neutral` as passing for a required check (`docs/DECISIONS.md`, decision 213).
A `Passed` verdict whose judge found a rule of the ticket that did not hold on the change's code (the result's `rules_on_inputs` `RuleDidNotHold`, which the certificate binds as a proof record's `on_inputs` `DidNotHold`; `auditor/README.md`, A rule that did not hold) is `action_required`, titled "A rule of the ticket did not hold on this change: a person must look" (`sealedcheck.rule_did_not_hold_check`, review of 2026-12-12, A16).
Its summary says the sealed tests passed, that the finding is evidence and not proof since the rule's Python is a model's reading, and shows each rule's behaviour, sentence and first five inputs with the function's answer, in indented code blocks; it blocks a required check as `failure` does.
A judge run with no verdict at all gets the could-not-judge check, `timed_out` or `cancelled`, never a plain `failure`, which would say the code is wrong (#468): a failed judge run (`VaultRunEndedWithoutResult`, `VaultJobFailed`, `WrapperState`, `UnknownState`), `CapReached`, and a result that is a fault of the job (`states.JUDGE_JOB_FAULTS`, #596), each of which the vault colours red (`vault-repo/README.md`, A run's colour).
It is titled "Blamingo could not judge this change: <reason>", and its summary says Blamingo did not judge the change, that the check says nothing of whether its code is right, and how the task can be judged again: for a failed run, push a commit, edit the pull request's description, or press Re-run on the check (see Re-run on the check named Blamingo); for a run that has a result (a cause of the setup, `WorkspaceChangedDuringRun`), push a commit or press Re-run, since its head is the task's last judged head and an edit of the description only posts that run's check again (decision 229, `relay.queue_held_verdict`); for `CapReached`, once the vault's admin raises the cap, push a commit, the editor's connector, or Re-run; and what a Re-run spends (`sealedcheck.RE_RUN_SPENDS`).
The faults of the job are `WorkspaceChangedDuringRun` (the judge's copy of the workspace changed during the run; the vault's runners run the change's code on a copy, so the judge's host changed it), which counted an attempt and keeps the task `Judged`, and the `JUDGE_ENDINGS` `TaskCannotBeRead`, `SuiteCannotBeOpened`, `SuiteOfAnotherTask` and `VaultUnusable` (the vault's records do not open with its keys, name another task, or cannot be read or written), which end the task, so their summary says to start a new task once the vault's admin has mended the vault, since Re-run on an ended task's check does nothing.
None of them has a certificate, so their check, like `CapReached`'s and `AgreedShapeMissing`'s, is made without reading the signing key (`sealedcheck.uncertified_check`).
The auditor's `CouldNotRun` and `TimedOut` are verdicts, and the judge's result names their cause, `cause`, which the certificate binds as it binds the verdict (#472; the causes are in `auditor/README.md`, The verdict's states).
A cause of the change's doing stays `failure`, titled with the cause (`sealedcheck.CHANGE_CAUSES`): `CollectionFailedOnChange` (a syntax error, a missing name or import, or a dependency the change adds that the image, built from the base's lock files, lacks), `CollectionTimeLimit` (an import of the change that is slow or does not finish), `TestSkippedOnChange`, and `TestsTimeLimit` (code that does not finish).
A cause of the setup's doing gets the could-not-judge check, `cancelled`, titled "Blamingo could not judge this change: <cause>", with the certificate in its details and, with the attempts used and left, whether the vault gave the run's attempt back (the result's `attempt` is `GivenBack`, `states.ATTEMPT_GIVEN_BACK`; `auditor/README.md`, The jobs) or counted it (`sealedcheck.setup_cause_check`, `sealedcheck.SETUP_CAUSES`): `SubjectDidNotStart`, `WireBroken`, `WorkspaceUnusable`, `TestFilePathRefused`, `RunnerFault`, and `CallbacksBeyondLimit` (the judge could not serve the change: it called the sealed tests' functions from more of its own threads at once than the judge serves, or such a call could not be stopped after its test ended; a correct worker pool can do it, so it is never a failure of the code, #625).
A result with no cause, from an auditor before #472, stays `failure` titled with what usually causes it (`sealedcheck.FAILURE_TITLES`), since a syntax error, a removed function or a missing import makes the sealed tests fail to collect, and code that never ends stops them at their limit (#471).
The vault colours such a result red, since it cannot tell whose doing it is; it is the one red result the server posts as `failure` (decision 213), and today's auditor always names a cause.
A `FeedbackWithheld` is a verdict whose behaviour sentences would show part of the seal: its certificate binds the verdict in its `verdict` key, and it is taken by that verdict's cause as above, `cancelled` for a cause of the setup and otherwise `failure`, titled "FeedbackWithheld: the sealed tests did not pass this change, and which behaviours failed is withheld".
Every other outcome is `failure`, titled with which: a `Failed` verdict and the other verdicts on the code, `AgreedShapeMissing`, a certificate that does not verify (`CertificateRejected`, a forged or broken verdict), a task not found and a task ended.
GitHub passes a required check only when it is `success`, `neutral` or `skipped` ("Required status checks must have a `successful`, `skipped`, or `neutral` status", GitHub Docs, [About protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches); "Successful check statuses are `success`, `skipped`, and `neutral`", [Troubleshooting required status checks](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks)), and `cancelled`, `timed_out` and `action_required` are conclusions an app may post ([REST API, check runs](https://docs.github.com/en/rest/checks/runs)), so each blocks a required check named `Blamingo` as `failure` does (not tried on a repo; see Known issues).
No other check is named `Blamingo`: the earlier review check of a pull request with no task line is `Blamingo review`, so a required check named `Blamingo` is only ever the sealed check.
After a judge run that has a result, whether it came from a pull request, from `.../changes` or from a Re-run, `PostSealedCheck` posts a check run named `Blamingo` on the judged head of the task's repo as the app, where Task and pull request lets it:

| Judge result | Check state | Conclusion |
|---|---|---|
| a certificate that `blamingo_auditor.certificate.verify` finds Valid with `keys/signing.public.pem` of the vault's `main`, bound, naming this repo, this head as `head_commit`, this task as `ticket_id`, the result's `state` as `verdict` (for `FeedbackWithheld`, the result's `verdict`), and the result's `cause` as `cause` (`NotGiven` for a result and a certificate with none) | `Posted` | `success` for `Passed`, but `action_required` when the result's `rules_on_inputs` is `RuleDidNotHold`; for a verdict `CouldNotRun` or `TimedOut`, also under `FeedbackWithheld`, whose cause is the setup's, `cancelled`, titled "Blamingo could not judge this change: <cause>"; `failure` for any other state, titled `Failed: <n> behaviours failed`, `<state> (<cause>): <what the cause means>` for a cause of the change's doing, "CouldNotRun: the sealed tests could not run on this change, usually an import or syntax error in it" or "TimedOut: the sealed tests did not finish on this change, usually code in it that does not finish" with no cause, or `<state>: the sealed tests did not pass this change` |
| `CapReached` | `Posted` | `cancelled`, titled "Blamingo could not judge this change: CapReached"; the summary says the task's spend cap is used up |
| `WorkspaceChangedDuringRun`, `TaskCannotBeRead`, `SuiteCannotBeOpened`, `SuiteOfAnotherTask` or `VaultUnusable` | `Posted` | `cancelled`, titled "Blamingo could not judge this change: <state>"; the summary says what the state means, that it is a fault of the vault's judge job, the attempts used and left when the result has them, and for all but `WorkspaceChangedDuringRun` that the task has ended |
| `AgreedShapeMissing`, whatever its certificate | `Posted` | `failure`, titled "AgreedShapeMissing: the change lacks the agreed shape"; the summary says the sealed tests did not run and no attempt was spent, and shows each entry of the result's `shape_missing` as `<name> (<difference>): <detail>` in an indented code block |
| a certificate that is missing, unreadable, not bound, not valid, or names another repo, head, task, verdict or cause, or whose proof records disagree with the result's `rules_on_inputs` (a missing key reads `NoneDidNotHold`) | `CertificateRejected` | `failure`, titled `CertificateRejected` with the reason in the summary |
| a result with a certificate, and the vault's public signing key that the server cannot read from the vault repo (a GitHub error past the client's tries, the vault token unusable, the file missing) or that does not parse | `SigningKeyNotRead` | `cancelled`, titled "Blamingo could not judge this change: SigningKeyNotRead": nothing was checked, so it is a fault of Blamingo's setup, never the change's (#670); the summary gives the result's verdict as unconfirmed and says that, once the key can be read, an edit of the description posts the result's check with no new run and no attempt (`relay.queue_held_verdict` posts again over a `SigningKeyNotRead` check), and that a push or a Re-run judges again and spends an attempt |
| the app not installed on the task's repo | `CheckNotPosted` `NotInstalled` | nothing posted |
| the task bound to no pull request, or the head not its pull request's (Task and pull request) | `CheckNotPosted` `NoPullRequest` or `NotHeadOfPullRequest` | nothing posted |
| the head also the newest head of another task's pull request | `HeadOfAnotherTask` | `failure`, titled "This commit is the head of another Blamingo task's pull request" |
| GitHub refused or lost the check run | `CheckNotPosted` `PostFailed` | nothing posted; the job still succeeds and the task is `Judged` |

A result key the server does not know is left out of the check, and `failed_behaviours`, `unnoticed_edits` or `shape_missing` that is not a list is shown as empty.
`shape_faults` of a start's and a seal's result and `skipped_behaviours` of a judge's are such keys: `GET /connector/tasks/<task>` passes them on untouched and the check does not show them.
The summary holds the task and its ticket's first line, the verdict, the failed behaviour sentences, the attempts used and left, the state of the deliberate edits, the unnoticed edits, the proof results, that a Re-run spends one of the task's attempts, and the whole ticket and the sealed behaviours; the details text holds the certificate as JSON.
The server reads a certificate only through `certificate.from_json` and `certificate.verify`, so it takes a proof record with `lean_check`, as the judge issues it since #600, and one with `state`, as a certificate issued before (`auditor/README.md`, The certificate); the details text shows the certificate as issued, with the key it has (`tests/test_lean_check_certificate.py`).
Every outside text is in an indented code block, so GitHub links and acts on none of it and none of it can end the block.
It shows no test: the open result holds none.
The check run's `external_id` is `blamingo-job-<job id>`, so a step run again finds the check run it made.

### Jobs

Job kinds: `Diagnose`, `Check`, `Vault`, `NoticeCheck`.
A row of a kind this server does not know, such as `TaskNotFoundCheck` from a never-deployed version, is read as `Unknown` and never taken.

| Job state | Meaning |
|---|---|
| `Queued`, `Running` | waiting for a worker, or held by one |
| `WaitingForRepoConfig`, `WaitingForBudget` | stopped until something outside the job is there |
| `WaitingForUsageLimit`, `WaitingForRateLimits` | an engine command stopped at a limit of the provider's key (see Limits of the key and of the disk); the command is not run again until the job is resumed |
| `WaitingForDisk` | `validate` stopped because the disk where Docker keeps its data is below the engine's floor; `resume` or a server start runs it again |
| `WaitingForLargerBudget` | a fix was written and planned, and the pilot and the proof cost more than is left of the budget (see Planning the proof). No pilot or proof attempt was started. The job goes on with the pilot when it is resumed with a budget that covers both. |
| `Succeeded` | `Diagnose`: the fix pull request is open. `Check`: the check run is complete. |
| `FixRejected`, `FixInconclusive` | the engine's verdict on the fix was `Rejected` or `Inconclusive`; no pull request was opened. Nothing broke. |
| `PilotHasNoRoom` | the working-set baseline passed the pilot's tasks so often that the pilot could show no gain (see The pilot), so neither it nor the proof ran. The repo has the working set's result file. Nothing broke. |
| `PilotFailed` | the pilot's gain was below the margin fixed before it ran, so the proof did not run. The repo has the working set's result file. Nothing broke. |
| `FixNeedsRebase` | the fix was `Accepted` but cannot be committed on the default branch's head without a human |
| `MeasuredNoFix` | `gap` wrote no patch, and the engine's Fix stage ended `NoFix`: no cause has 2 tasks behind it, or the patch does not apply at every task's base commit. The held-out set was measured without a fix and the repo has a result file. Nothing broke. |
| `NoMergeGate` | the engine's config for the repo has no `[[gate]]` check, so Blamingo has nothing to find or prove a fix on. No engine command ran. Nothing broke. |
| `NoMergedPullRequests` | Mine found no merged pull request in the window. For a fork the detail names the repo it was forked from. No agent ran. Nothing broke. |
| `NoValidatedTasks` | there are merged pull requests, and none became a task: no candidate after Mine, or no Validated task after Validate. No agent ran. Nothing broke. |
| `EnvironmentFailed` | no task was validated, and for some the image that runs the repo's tests did not build: Blamingo's environment failed, and whether those tasks would validate is not known. No agent ran. |
| `TooFewTasks` | the held-out set has fewer than 20 tasks, or, from the plan, would give fewer than 20 with a result in both arms, so `prove` could only say `Inconclusive(TooFewTasks)`. No pilot or proof attempt ran. Nothing broke. |
| `SettingsChanged` | the model, the effort, the Claude Code version, the provider or a limit of a new agent attempt is not the one of the job's first agent command, so the job ended before its next one (see Agent settings). |
| `Failed` | a step failed; the step's row has the reason |
| `Cancelled` | the app was removed from the repo |
| `Superseded` | a `NoticeCheck` job for a failed judge run whose head a later judge job has; it posted nothing |

| Transition | From | To | When |
|---|---|---|---|
| `start` | `Queued` | `Running` | a worker takes the oldest queued job; a `Diagnose` or `Vault` job waits while another of its kind is `Running` |
| `succeed` | `Running` | `Succeeded` | every step of the job succeeded |
| `fail` | `Running` | `Failed` | a step failed |
| `wait_for_repo_config` | `Running` | `WaitingForRepoConfig` | the engine has no `repos/<owner>__<repo>.toml` |
| `wait_for_budget` | `Running` | `WaitingForBudget` | the next step starts agents and `BLAMINGO_DIAGNOSE_MAX_COST_USD` is not set |
| `wait_for_larger_budget` | `Running` | `WaitingForLargerBudget` | after `PilotRoom`, the planned cost of the pilot and the proof with its margin is more than is left of the budget |
| `end_pilot_has_no_room` | `Running` | `PilotHasNoRoom` | after `PilotRoom`, the room is 0 |
| `end_pilot_failed` | `Running` | `PilotFailed` | after `JudgePilot`, the gain is below the margin |
| `reject_fix` | `Running` | `FixRejected` | `prove.json` says `Rejected` |
| `end_inconclusive` | `Running` | `FixInconclusive` | `prove.json` says `Inconclusive` |
| `need_rebase` | `Running` | `FixNeedsRebase` | `CompareFixWithHead` found a fix file that changed, or the engine wrote no `fix.json` |
| `end_without_fix` | `Running` | `MeasuredNoFix` | `gap` wrote no patch, `fix-notes.json` says `NoFix`, and `RunHeldOutBaseline` and `Result` succeeded |
| `end_no_merge_gate` | `Running` | `NoMergeGate` | before `Mine`, the repo config has no `[[gate]]` |
| `end_no_merged_pull_requests` | `Running` | `NoMergedPullRequests` | after `Mine`, `run.json` says 0 merged pull requests |
| `end_no_validated_tasks` | `Running` | `NoValidatedTasks` | after `Mine`, `run.json` counts no `Candidate`; or after `Split`, both sets are empty and no task was rejected `ImageBuildFailed` |
| `end_environment_failed` | `Running` | `EnvironmentFailed` | after `Split`, both sets are empty and a task was rejected `ImageBuildFailed` |
| `end_too_few_tasks` | `Running` | `TooFewTasks` | after `Split`, the held-out set has fewer than `MIN_HELD_OUT_TASKS` tasks; or after `PlanProof`, the held-out tasks to expect with a result are fewer |
| `end_settings_changed` | `Running` | `SettingsChanged` | before an agent command, its settings are not the job's recorded ones |
| `wait_for_usage_limit` | `Running` | `WaitingForUsageLimit` | a command that spends ended `StoppedByUsageLimit` |
| `wait_for_rate_limits` | `Running` | `WaitingForRateLimits` | a command that spends ended `StoppedByRateLimits` |
| `wait_for_disk` | `Running` | `WaitingForDisk` | `validate` ended `StoppedByDisk` |
| `resume_waiting` | the six waiting states | `Queued` | at server start, or by `blamingo-server resume <job id>`, when what the job waited for is there; at server start a job that waits for a limit of the key must also have waited its time (see Limits of the key and of the disk) |
| `requeue_interrupted` | `Running` | `Queued` | the server stopped during the job: at SIGTERM, or found at the next start |
| `cancel` | any unfinished state | `Cancelled` | the app was removed from the repo; a `Running` job is cancelled by its worker before its next step |
| `supersede` | `Running` | `Superseded` | a `NoticeCheck` job for a failed judge run, before posting, finds a later judge job of the task for its head |

Step states: `Running`, then `Succeeded`, `Failed`, `Interrupted`, `Incomplete` or `StoppedByLimit`.
`Incomplete` is for the steps whose command can stop part way (see Stopped commands), and the step is run again at once.
`StoppedByLimit` is for a command that stopped at a limit of the key or of the disk: the job waits, and the step is run again when the job is resumed.
A step whose agent settings changed is `Failed`, and the job `SettingsChanged`.
A job that is run again skips the steps that already `Succeeded` and runs the others as a new attempt.

| Job | Steps, in order |
|---|---|
| `Diagnose`, `gap` wrote a patch, the proof ran | `Mine`, `Validate`, `Split`, `RunWorkingSet`, `Report`, `Gate`, `Gap`, `PlanProof`, `PilotRoom`, `Pilot`, `JudgePilot`, `Prove`, `Result`, `CompareFixWithHead`, `OpenFixPullRequest` |
| `Diagnose`, `gap` wrote no patch, `fix` wrote one | the same with `Cluster` and `Fix` after `Gap` |
| `Diagnose`, no proof (`TooFewTasks`, `PilotHasNoRoom`, `WaitingForLargerBudget`, `PilotFailed`) | the steps up to the one that decided it, then `BaselineResult`; a job resumed from `WaitingForLargerBudget` then goes on with `Pilot` |
| `Diagnose`, `gap` wrote no patch and `fix` ended `NoFix` | `Mine`, `Validate`, `Split`, `RunWorkingSet`, `Report`, `Gate`, `Gap`, `Cluster`, `Fix`, `RunHeldOutBaseline`, `Result` |
| `Diagnose`, no merge gate | none |
| `Diagnose`, no merged pull request | `Mine`, `LookUpForkParent` |
| `Diagnose`, no candidate after Mine | `Mine` |
| `Diagnose`, no Validated task, or too few held out | `Mine`, `Validate`, `Split` |
| `Check` | `CreateCheckRun` (in progress), `ListChangedFiles`, `CompareSetups` (only when the repo has a setups file), `CompleteCheckRun` (neutral) |
| `Vault` | `Dispatch`, `WaitForRun`, `ReadResult`, and for a judge run `PostSealedCheck` (see Vault jobs) |
| `NoticeCheck` | `PostNoticeCheck` (see The sealed check) |

A `Diagnose` job waits before `Mine` (`WaitingForRepoConfig`), before its first step that spends (`WaitingForBudget`), after `validate` stopped for disk, after a command that stopped at a limit of the key, and before a pilot and proof whose planned cost does not fit the budget (`WaitingForLargerBudget`).
Nothing in it waits for a file written by hand.

### Task counts

An engine command that exits with 0 may still have produced nothing to work on, so the job reads what each stage produced before it goes on.
Both reads come before the first step that spends, and before the wait for a budget, so a repo that cannot be measured ends without a budget too.

| Read after | From | The job ends in |
|---|---|---|
| `Mine` | `run.json`: `mine.merged_prs` is 0 | `NoMergedPullRequests`, after the step `LookUpForkParent` asked GitHub whether the repo is a fork |
| `Mine` | `run.json`: `mine.by_state` has no `Candidate` | `NoValidatedTasks`, with the engine's count per rejection reason |
| `Split` | `run.json`: `split.working` and `split.held_out` are both empty, and the task files: no task `Rejected(ImageBuildFailed)` | `NoValidatedTasks`, with the count of the tasks per state and reason |
| `Split` | the same, and some task `Rejected(ImageBuildFailed)` | `EnvironmentFailed`, with the same counts: the repo's tasks were not judged, so "none passed validation" would not be true |
| `Split` | `run.json`: `split.held_out` has fewer than 20 ids | `TooFewTasks`, with the counts; where tasks were `Rejected(ImageBuildFailed)`, their number and the counts per state, since a build that failed says nothing about its task |
| `PlanProof` | the plan: the held-out tasks times the share of working-set tasks with a result on the proof's outcome is below 20 | `TooFewTasks`, with the figures, before any pilot or proof attempt: `prove` judges only tasks with a result in both arms (`EnoughTasks`) |

- 20 is `MIN_HELD_OUT_TASKS` in `engine.py`, a copy of the engine's `MIN_TASKS` in `prove.py` (the condition `EnoughTasks`); a test compares the two.
- The count after `PlanProof` is an estimate from the working set: the held-out set is taken to be like it, as the plan takes it. It does not see a held-out task whose attempts all end `Errored` in a way no working-set task did.
- The counts are kept in the job's data: `mined` (`merged_pull_requests`, `candidates`), `split` (`working`, `held_out`) and `fork_parent`.
- The job's detail is a full sentence for the repo's users, and the check on a pull request of that repo shows it (see The check run).
- The server never mines the pull requests of the repo a fork was made from (`docs/DECISIONS.md`, decision 69). A fork is measured on the pull requests merged in the fork itself.
- For a repo with too few tasks an operator can install again with a longer window (`BLAMINGO_MINE_DAYS`); nothing else in the server changes the count.

### The fix path

A `Diagnose` job runs what the experiments run (`docs/DECISIONS.md`, decisions 167, 174, 176 and 178).
A repo config with no `[[gate]]` ends the job `NoMergeGate` before `Mine`.

| Step | What it does |
|---|---|
| `RunWorkingSet` | the working set under the label `baseline`, 3 rounds (`WORKING_SET_ATTEMPTS`, a copy of `gap`'s `MIN_ATTEMPTS_PER_TASK`; a test compares the two), because `gap` counts only a miss that repeats, at least 2 of at least 3 attempts (decision 176) |
| `Gate` | `gate --label baseline`: the merge gate on the working-set attempts, and the tasks' gate records. No agent, no model |
| `Gap` | `gap --label baseline --variant <name>`, which writes `variants/<name>.patch` in the engine's folder when a gate gap counts. `<name>` is `server-<owner>-<repo>-<run id>` in lower case (`variant_name` in `engine.py`). The job's data `gap` keeps its end and the file its `--json` wrote |

| `gap` ended | The fix | The job |
|---|---|---|
| `Written` | gap's variant, proved on `Gate` | `PlanProof` and on (Planning the proof) |
| `NoGateGap`, `BestCaseNotAccepted`, `DidNotApplyAtEveryBase` | `cluster` and `fix` read the failed attempts with a model; `fix`'s patch is copied into `variants/<name>.patch` and proved on `Tests` | when `fix` ends `Written`, `PlanProof` and on |
| the same, and `fix` ended `NoFix` | none | `RunHeldOutBaseline`, the held-out set with no fix in 2 rounds under `heldout-none`, then `Result`, and `MeasuredNoFix`; the job's detail and its data key `no_fix` hold gap's end, the reason and the engine's detail |

The job's data `fix` holds the variant, the outcome and who made it (`gap` or `fix`).
`cluster` and `fix` run only where `gap` writes no patch: they never found a cause on a stored run, and the one `Accepted` fix came from the gate (decision 167).

| After `Result`, `prove.json` says | The job |
|---|---|
| `Accepted` | runs `CompareFixWithHead`, then `OpenFixPullRequest`, and ends `Succeeded` |
| `Rejected` | ends `FixRejected`; the job's detail is the verdict, the reason and the engine's explanation |
| `Inconclusive` | ends `FixInconclusive`, with the same detail |

The job's data keeps `verdict` and `reason`, and after the pull request `fix_pull_request` (`number`, `html_url`).

The pull request says what was found and what was judged (`render.fix_pull_request`, audit part 3, item A):

| Part | A fix of `gap` | A fix of `fix` |
|---|---|---|
| Title | "Add the N rules coding agents miss in this repo" | "Fix N causes of agent failure", N the named causes |
| What Blamingo found | each rule of the patch from the `sentences` of the file `gap --json` wrote: its name, "A check of the merge gate" or "A habit no check enforces", the human changes and agent attempts that follow it, and the tasks where the agent's miss repeats | the result file's clusters with their causes |
| The proof | "Held-out tasks whose every attempt passed ..." by the result's `heldOutOutcome`: the merge gate, the task's hidden tests, or both, with a line that says which and that the hidden tests were not judged on `Gate`; a row for the area of a named cause only when there is one | the same |

`fix.json` holds each fix file whole, as it is after the patch at the run's newest base commit, which is older than the default branch's head.
`CompareFixWithHead` reads the head once and compares each file's hash there with its hash at that base commit.
Only when every file is the same at both, or absent at both, does `OpenFixPullRequest` commit the files, on a branch `blamingo/fix-job-<job id>` whose parent is the head that was compared.
Otherwise the job ends `FixNeedsRebase` and names the files and the two commits, and nothing is written to the repo.

### Planning the proof

A proof runs 3 rounds, capped by cost, whatever its power (Arunjay, 2026-11-19, `docs/DECISIONS.md`, decision 177).
The engine gives `Rejected(NoPassRateGain)` only to a proof with a power of at least 0.8, and one with less ends `Inconclusive(TooLittlePowerToRuleOutAGain)` unless the fix is accepted or shown to lower the pass rate (`engine/README.md`, section prove); such a proof can still accept a fix, so it runs.
So the job never starts a proof it cannot pay for to the end, and never starts one before its pilot passed, and the power is shown beside the plan and the verdict.

| Step | What it does |
|---|---|
| `PlanProof` | Runs `prove --plan --baseline baseline --outcome <outcome> --fix-variant <variant> --json` on the working-set baseline, as #216 planned: the held-out set is taken to be like it. It starts nothing and writes nothing to the run, and checks that the fix applies at every held-out base commit. The server keeps what it printed in `logs/job-<id>/PlanProof-<attempt>.json` and the figures it uses in the job's data, `proof_plan` (`rounds`, `power`, `min_power`, `attempts_to_run`, `expected_cost_usd`, ...); the step's detail gives the rounds, the power and whether a proof that shows no gain could say so. For a fix of `fix`, it first copies `fix.patch` to `variants/<variant>.patch`, and refuses a file of that name with another text |
| The count | `TooFewTasks` when the plan's held-out tasks to expect with a result are below 20 (see Task counts) |
| `PilotRoom` | Draws the pilot's tasks and fixes its pass condition (see The pilot) |
| The decision | Made after `PilotRoom` and kept in the job's data, `proof` (`decision`, `rounds`, `budget_needed_usd`, and `detail` when nothing starts). It is no step: it runs nothing. |
| `Pilot`, `JudgePilot` | The pilot, then its verdict (see The pilot) |
| `Prove` | `prove --attempts 3 --outcome <outcome> --fix-variant <variant> --shell ContainerShell`: both arms, `heldout-none` and `heldout-<variant>`, on the held-out set, mixed from round 1. Its verdict, `power` and the rule's `MIN_POWER` and `EFFECT_TASKS` are kept in the job's data (`verdict`, `reason`, `power`, `power_rule`) before `Result` runs, so a check that shows the result file shows them too |

| The plan and the budget | `proof.decision` | The job |
|---|---|---|
| the job's spend, plus 1.25 times the planned cost of the proof and the pilot, plus one attempt's limit, is within the budget | `Run` | runs `Pilot` with all that is left of the budget as its cap, and, when it passes, `Prove` with `--attempts 3` and all that is left then |
| that sum is above the budget, or no budget is set | `NeedsLargerBudget` | runs `BaselineResult` and waits in `WaitingForLargerBudget`; the detail states the rounds, the power, the planned cost, the spend, the budget, and the budget that would be enough |

- The power does not decide whether the proof runs.
- The planned cost of the proof is the plan's `attempts_to_run` at the baseline's mean cost per attempt: every cell of both arms on the held-out tasks in 3 rounds, since the baseline label ran on the working set only. The pilot's is its 24 attempts at the same mean. The server does not pass `--max-cost` to `prove --plan`: the engine would refuse there and fail the step, where the server waits in `WaitingForLargerBudget` for a budget that covers the pilot and the proof with their margin.
- 1.25 is `PROOF_COST_MARGIN` in `worker.py`. The plan prices a fix arm's attempt like a baseline attempt, and on the stored runs a fix arm cost up to 24% more (`docs/DECISIONS.md`, decision 56).
- One attempt's limit is the largest `limits.max_budget_usd` of the baseline's attempts, $1.00 by the engine's agent config. The engine starts an attempt only while its cap covers that amount for every running attempt and the new one (`docs/DECISIONS.md`, decision 96), so a command ends `StoppedByBudget` unless its cap is that much above what it spends.
- `Run` is decided once, before the pilot's first attempt. A pilot or proof that stopped and is run again has spent part of its planned cost, and is not turned down for that.
- `NeedsLargerBudget` is decided again each time the job runs, from the stored plan and the budget then set. `blamingo-server resume <job id>` and a server start queue a job in `WaitingForLargerBudget` when the budget is at least `proof.budget_needed_usd`. The job then skips every step that succeeded and goes on with `Pilot`.
- `BaselineResult` is `result --trust-map-set WorkingSet`, so the repo has a result file of the working set while no fix is proved; the check names it as one setup on the working set and shows none of its rates (The check run). It has its own step name because `Result` still has to run after a proof that starts later.
- `PlanProof` fails, and the job with it, when no baseline attempt has a measured cost, or when the fix does not apply at a held-out base commit.

### The pilot

AGENTS.md, section 3, asks a pilot before any run of more than about 20 attempts, with its pass condition written before it runs and one the run can meet given the baseline (`docs/DECISIONS.md`, decisions 159, 174, 177 and 179).

| Part | What it is |
|---|---|
| Tasks | 6 working-set tasks (`PILOT_TASKS`), drawn by `random.Random(<job id>).sample` from the sorted working set, written to `logs/job-<id>/pilot-tasks.txt` with the seed; never chosen by their misses, which on #216 left room for 2 where the margin asked 3 |
| Rounds | 2 per arm (`PILOT_ROUNDS`), so 24 attempts: `run-set --tasks <ids> --arm pilot-none,ContainerShell --arm pilot-fix=<variant>,ContainerShell --attempts 2`, the arms mixed |
| Room | `pilot-room --baseline baseline --tasks-file <file> --rounds 2 --outcome <outcome> --json`, before the budget decision: the largest margin a fix that turns every baseline fail into a pass meets in 4 of 5 pilots on those tasks (decision 177) |
| Pass condition | a gain of at least half the room, rounded up, and at least 1 (`PILOT_MARGIN_SHARE`), fixed in the job's data `pilot` before any pilot attempt, so a fix that does half of what a perfect one does can meet it |
| Room 0 | `BaselineResult`, and the job ends `PilotHasNoRoom`: no pilot could show a gain |
| `JudgePilot` | `compare --arm pilot-none --arm pilot-fix --outcome <outcome> --json`: the attempts passed on matched cells per arm; the gain, the figures and `decision` (`Passed` or `Failed`) go into `pilot` |
| Gain below the margin | `BaselineResult`, and the job ends `PilotFailed`; no held-out attempt starts |

What the server does not do of section 3: no person reads 3 to 5 pilot attempts before the proof, and no list of what the setup cannot observe is made per job.

`RunWorkingSet` and `RunHeldOutBaseline` start with no pilot, by choice (`docs/DECISIONS.md`, decision 191).
Each runs one arm, without a fix, and compares it with nothing: the working-set run is what `gap` and the plan read, and the held-out run without a fix gives a repo that has no fix its measured areas.
The pilot of section 3 is a known-effect check, whether a setup can show a difference between two arms that exists; a run of one arm has no difference to show, and no verdict rests on it.
What a pilot would also catch, a setup in which attempts break, the engine stops in these runs too: `run-set` ends `StoppedByErrors` when 3 of the first 5 finished attempts are `Errored` (`--stop-on-errors`, default 3/5), and the working-set run may spend at most 40% of the budget (Budget).
A setup whose attempts are graded but fail for a reason of the setup, not the agent, is caught by neither, nor by a pilot without a person reading its attempts.

A pilot of 12 cells per arm checks the setup and is no evidence: a fix with no effect passes a margin of 1 or 2 by chance in a share of runs that is not measured. The verdict is the proof's.

### Budget

`BLAMINGO_DIAGNOSE_MAX_COST_USD` is the budget of one `Diagnose` job.
Six steps spend money, and each has a limit on the job's total spend.
Its command gets as `--max-cost` that limit less everything the job has spent so far, rounded down to a cent.

| Step | Spends on | May bring the job's total spend up to |
|---|---|---|
| `RunWorkingSet` | agent attempts, 3 per working-set task | 40% of the budget |
| `Cluster` | model calls, only when `gap` wrote no patch | 44% |
| `Fix` | one model call per try, only when `gap` wrote no patch | 45% |
| `RunHeldOutBaseline` | agent attempts, 2 per held-out task, only when there is no fix | the whole budget |
| `Pilot` | 24 agent attempts | the whole budget, and it starts only when its planned cost and the proof's fit (see Planning the proof) |
| `Prove` | agent attempts, the planned rounds per held-out task and arm | the whole budget, after the pilot passed |

- A step gets its own share plus what the steps before it left of theirs, so the caps handed out never add up to more than the budget.
- A step that is run again gets only what is left, because the engine counts each command's spend from zero.
- With nothing left under its limit, the step fails before its command starts, and names the amounts.
- The engine starts an attempt only while the cap covers one attempt's limit for every running attempt and the new one, so `run-set` and `prove` never pass their cap, a cap below one attempt's limit ($1.00 by default) starts nothing, and up to that much of every cap stays unspent.
- 40% is just under three sevenths. The working-set run is 3 attempts per task, and the least a proof costs is 2 rounds in each of 2 arms on the other half of the tasks, 4 per task. A working-set run above three sevenths of the budget belongs to a job that cannot pay for its proof, so it is stopped there. `cluster` is a few cents per failed working-set task and `fix` at most $0.25 per try.
- `Pilot` and `Prove` have no share to size, because the number of rounds is not known before the plan. Whether they start is the decision of Planning the proof.
- So a job with a budget B spends at most B on agent attempts, `cluster` and `fix` together (see Known issues for the model calls of `cluster` and `fix`). On a pilot and a proof it spends nothing unless its spend so far, plus 1.25 times their planned cost, plus one attempt's limit, is within B.
- In attempts at one cost each, with as many working-set as held-out tasks: the working-set run is 3 per task, and a proof at N rounds 2N. A budget covers both from about 3 + 1.25 x 2N attempts per held-out task, plus the pilot's 24 with the margin, `cluster`, `fix` and one attempt's limit: 13 per task for 4 rounds and 18 for 6.
- The sets are made by a hash of each task's id, so the two are about the same size and not exactly.

The spend is added up in one function, `Engine.committed_usd`, from the files the engine writes.

| Command | Where its spend is | What is counted |
|---|---|---|
| `run-set`, `prove` | every attempt in the task files, which the engine saves when the attempt starts and when it ends | by the engine's rule against a cap (`Budget` in its `runset.py`): a `Measured` cost; for an `Unknown` one, and for an attempt still `Running` with no cost, the attempt's `limits.max_budget_usd`. So a command killed before it wrote its `run_sets` entry is counted too (audit part 3, item 1) |
| `cluster` | `cluster.json`, `calls[]` of every command | the `usd` of a `Measured` call, $0.25 for an `Unknown` one (the engine's `MAX_CALL_COST_USD`, copied in `engine.py`), nothing for `NotStarted` |
| `fix` | `fix-notes.json`, `cost_usd` of the latest command only | the server reads it before every command that spends and keeps each `fix` command's amount in the job's data, `fix_commands_usd`, under the file's `at` |

### Stopped commands

`validate`, `run-set`, `cluster`, `fix` and `prove` exit with 2 when they stopped part way, and the same command then continues.
`uv run`, when it cannot start the engine, and the engine's argument parser exit with 2 too, so exit 2 is a stop only when the command also recorded its end (`StopRecord` in `engine.py`).
The steps `Validate`, `RunWorkingSet`, `Cluster`, `Fix`, `RunHeldOutBaseline`, `Pilot` and `Prove` share one rule.

| The command ends with | The step |
|---|---|
| exit 0, and for `fix` also exit 3 (`NoFix`), for `validate` exit 3 (`NoImageBuilt`, read after `Split` as `EnvironmentFailed` when no task validated) | `Succeeded` |
| exit 2 with no end this command recorded | `Failed`, with the log's end, which holds the parser's or `uv run`'s message |
| exit 2, stopped at its cost cap (`StoppedByBudget`, `Stopped(Budget)`) | `Failed`: another try would get the same limit less what this one spent |
| exit 2, stopped at a limit of the key (`StoppedByUsageLimit`, `StoppedByRateLimits`) or of the disk (`StoppedByDisk`) | `StoppedByLimit`, and the job waits (see Limits of the key and of the disk); it does not count as a try |
| exit 2, any other end | `Incomplete`, and the step is run again; the third such try is `Failed` with how it ended (`STOPPED_MAX_TRIES` in `worker.py`) |
| exit 1 of `run-set` or `prove` with a `run_sets` entry `StoppedByAuth` | `Failed`, and the detail says a session was not paid with the provider's key, which no repeat mends |
| any other exit code | `Failed`; exit 1 is a refusal, `StoppedByEngineError` of `run-set`, or an error |

An end counts only when it is newer than before the command: a new entry of `run.json` `validations`, a new `run_sets` entry of the command's labels, a new entry of `cluster.json` `commands` (then `status.state`), another `at` in `fix-notes.json` (then `status`) or in `prove.json` (then `run.result`).
So a `cluster.json` left by an earlier stopped `cluster` is never read as the end of a command that failed to start (audit part 3, item 8).
`gate` exits 2 for `StoppedByImage`, an image that did not build, which a repeat does not build: its step fails at any exit but 0.

### Limits of the key and of the disk

Every agent attempt and model call is paid with the project's key of one provider (`engine/README.md`, API key).
A command that ended at a limit of it would end the same way if it were run again at once.

| The command ended | The job waits in | A server start queues it again after |
|---|---|---|
| `StoppedByRateLimits`: 3 attempts or calls in a row ended on status 429 or 529 | `WaitingForRateLimits` | 15 minutes |
| `StoppedByUsageLimit`: an attempt named `usage_limit_reached`, the limit of a Claude login's plan | `WaitingForUsageLimit` | 5 hours |
| `StoppedByDisk` of `validate`: free disk below the engine's floor and no image to release | `WaitingForDisk` | no wait: `validate` costs nothing, and stops at once again while the disk is short |

- No engine command runs on a Claude login since the key (decision 124), so `StoppedByUsageLimit` is not expected; the state stays for an engine that names it.
- `blamingo-server resume <job id>` queues the job again at once, whatever the time.
- The times are `LIMIT_WAIT` in `worker.py`, counted from the moment the job began to wait.
- A resumed command gets its step's limit less everything spent, as any repeated command does. If the limit still holds, it stops the same way and the job waits again.

### Agent settings

A label and `prove` refuse to mix two values of the model, the effort, the Claude Code version, the provider or the limits of an attempt (issue #232).
Before its first agent command a job records the values a new attempt would get in its data, `agent_settings`; before every later one it reads them again, and when one differs the job ends `SettingsChanged`, naming the change, before it pays more (audit part 3, items 9 and D).
A job recorded before a setting was compared has no value for it, and a resume then counts it as changed.

| Setting | Read from |
|---|---|
| `model`, `effort` | the engine's `agents/claude-code.toml`: the server passes neither `--model` nor `--effort` |
| `max_turns`, `max_budget_usd` | the same file: the server passes neither `--max-turns` nor `--max-attempt-cost` |
| `timeout_seconds` | the repo config's `attempt_timeout_seconds`: the server passes no `--timeout` |
| `claude_code_version` | what `agent show` prints; it fails the step when the engine's copy is missing or changed |
| `provider` | the engine's rule, copied in `provider_now`: `BLAMINGO_PROVIDER`, else `Foundry` while `BLAMINGO_FOUNDRY_ENV_FILE` or `~/.config/blamingo/foundry.env` exists, else `AnthropicApi`; a test compares the names with the engine's `apikey.py` |

After each agent command the server compares these with what the command's new `run_sets` entry recorded, and fails the step when they differ: its own reading of the engine is then out of date.

### Calls that make something on GitHub

A step can reach GitHub twice with the same call: the server stopped after GitHub answered and before the step was recorded, or the answer was lost on the way.
So each call that makes something first looks for it by a name only that step uses.

| Made by | Found by |
|---|---|
| `CreateCheckRun` | the check runs named `Blamingo review` on the head commit, the one with external id `blamingo-job-<job id>` (`PostSealedCheck` and `PostNoticeCheck` the same way, named `Blamingo`) |
| `OpenFixPullRequest`, the branch | `blamingo/fix-job-<job id>`. It is used as it is only when its commit has exactly the fix's tree and the compared head as its one parent; with any other content the step fails and names the branch. |
| `OpenFixPullRequest`, the pull request | the pull requests whose head is that branch, in any state |

- A `POST` of a check run, a branch, a pull request or a comment is sent once. When its answer is lost (`502`, `503`, `504`, or no answer), the server looks again before it sends another, up to 3 times.
- A `GET`, a `PATCH`, and the `POST` of a token, a tree or a commit are sent again as they are: a second copy changes nothing a user sees.
- Those are sent again after `502`, `503`, `504` or no answer, 1 second after the first try and 2 seconds after the second.
- A rate limit is GitHub's `429`, or a `403` with a Retry-After of a whole number of seconds. GitHub made nothing, so every call, a `POST` sent once too, is sent again, up to 3 tries, after the seconds Retry-After names but at most 60 (`MAX_RETRY_AFTER_SECONDS`). A Retry-After that is not a whole number of seconds (an HTTP date, empty, negative) counts as none: a `429` then waits 1 and 2 seconds, and a `403` is an error at once (#437).
- These rules are `github.api_request`, so the vault's calls in `vault.py` follow them too.

### Worker threads

A worker thread that meets an error outside a job (the queue cannot be read, or a job's state cannot be written) logs `worker-<n> ended on an error outside a job` and stops the server, which ends with exit code 1.
systemd starts it again after 5 seconds (`Restart=on-failure` in the unit file).
At that start a job found `Running` is queued again and its `Running` step becomes `Interrupted`, as after any stop.
A database error inside a job is handled the same way: it does not fail the job or the step.
Any other error inside a job fails that job with `InternalError`, settling its task as any failed job does, and the thread goes on.
When that settling raises too, the job alone is marked `Failed` and the error is logged, so one bad job cannot stop the server at every start.
`GET /healthz` counts the threads that are alive, so a thread that is gone for any reason shows there.

### Text Blamingo did not write

A path and an area name are chosen by whoever opens a pull request, a fork included, and a cause and a fix line are written by a model.
`render.inert` is the one way such text enters the check and the fix pull request.

| Rule | Why |
|---|---|
| The text is put in a `code` element | GitHub links `@name`, `#12`, a commit id and an address, and acts on "fixes #12", everywhere except inside code |
| Every character but an ASCII letter, a digit and a space is written as a character reference | the text cannot hold a tag |
| White space becomes a space, and a control or format character becomes U+FFFD | a line break cannot start a block, and a direction mark cannot reorder what is shown |
| The element is placed only in an HTML block: the tables are `<table>` blocks and a path is a `<p>` block | markdown is not read inside an HTML block. In a markdown paragraph GitHub would still link an email address |
| The lines of a fix are in a fenced `diff` block in which every line starts with `+` | no line can close the fence |

A cell that is not `render.Html` is escaped by the table, so text is safe unless code says otherwise.
The titles of the check and of the pull request hold counts only.
The reason a repo could not be measured is written by the server. The only outside values in it are counts, the engine's own state names, and repo names, which GitHub limits to letters, digits, `.`, `-` and `_`.

### The check run

The check run is named `Blamingo review`, is always neutral, and never runs the pull request's code.
It is not named `Blamingo`, which only the sealed check of a linked pull request is (decision 213), so a required check named `Blamingo` never passes on this one.
It is the review an engineer cannot write for an agent's work on this repo (`docs/DECISIONS.md`, decision 198), in four parts, and every number on it is set beside the one it is compared with:

| Part | What it says |
|---|---|
| This change | "Not judged": Blamingo grades a change only by the tests the team merged for the same work, which do not exist yet for a new pull request. Then the areas the pull request touches (the engine's area rule) with the number of changed files, and, only after a proved fix, each area's held-out rate before and after it |
| Which setup passes the team's tests | With a setups file: the two setups side by side, from a stored run (below). Without one: that no two setups have been compared on this repo, and no number |
| Blamingo's fix | The proof's verdict with its power, or that the repo was measured in one setup only and proved no fix, so no rate is shown, or why the repo could not be measured, or that it is not measured yet |
| Merging without a person's review | "Locked": no area has enough measured past tasks to decide it (decision 148) |

The title holds counts only: "2 agent setups compared on 24 past pull requests" with a setups file, "N areas of the code touched" without one.
A `Check` job that fails after `CreateCheckRun` completes its check run as neutral with the title "Check did not finish", just after the job is marked `Failed`.

#### Two setups from a stored run

A setups file, `setups/<owner>__<repo>.toml`, names a stored run under the runs directory, the write-up in this repo that reported it, and exactly two `[[setup]]` tables, the reference first, each a `label` of that run and a `name` for the repo's readers:

```toml
run = "Arunjay4213__MadHacks/v1"
source = "experiments/madhacks-agents-md-2026-11/README.md"

[[setup]]
label = "no-agent-files"
name = "Without the repo's AGENTS.md and CLAUDE.md"

[[setup]]
label = "as-is"
name = "With the repo's AGENTS.md and CLAUDE.md"
```

- The step `CompareSetups` runs `compare --arm <first> --arm <second> --outcome Tests --json` on that run, which starts nothing and writes nothing to the run, and keeps what it read in the job's data `setups`.
- Shown per setup: its name and label, the model, effort and Claude Code version its attempts recorded, the attempts that passed every hidden test of the cells Graded in both, and the mean cost per attempt ("at least" the known part, with the count, where some cost is unknown).
- Below: the gap in passed attempts with the permutation test's p; "These runs do not show that either setup passes the team's tests more often" above p = 0.05 (`SHOWN_AT_P` in `render.py`), and that the gap is larger than chance alone gives at or below it; the tasks where the second setup cost more and less; the engine's own caution line; and the stored run, the two labels, the first 16 characters of the task files' sha256 `compare` printed, and the write-up.
- A file that is not as above (one setup, two equal labels, a `run` outside the runs directory) fails the step, and so does a `compare` that refuses or finds no task Graded in both: the check then says "Check did not finish".
- Whoever adds a file checks that `compare` on the run prints the write-up's figures; for MadHacks the test of the real engine does.

#### Blamingo's own measurement

It shows only a result file that a `Diagnose` job of its repo wrote, the latest such job's, exactly as it wrote it (audit part 3, item 3).
The step that writes it (`Result` or `BaselineResult`) checks the file against `RunData` and records in the job's data `result_file` its path, its sha256 and the set its trust map counts, from `result-detail.json` `trust_map.set`.
A file written by hand beside the run directories, or the job's file written again by any run of the engine, is not shown: the check then says that the file was changed or removed since the job wrote it.

| The job that wrote the file | The check |
|---|---|
| proved a fix on the held-out set (`Result` after `Prove`) | the verdict with its power, as "The proof of Blamingo's fix on the held-out tasks, judged on the merge gate: Inconclusive (TooLittlePowerToRuleOutAGain), power 0.16.", with a sentence on what the power is (decision 177); the power is `-` when a data condition of the rule failed. Each area's rate before and after the fix, only where both are measured, which the engine writes only for an accepted fix; else two hyphens |
| ran one setup only: `MeasuredNoFix`, or `BaselineResult` (`WaitingForLargerBudget`, `TooFewTasks` from the plan, `PilotHasNoRoom`, `PilotFailed`) | that the repo was measured on its held-out or working-set tasks in one setup only and proved no fix there, and no rate: a rate alone would be a level |

- The columns name the set and what a pass was, the file's `heldOutOutcome`: "Held-out merge-gate pass rate" for `Gate`, with lines that say the hidden tests were not judged and that these rates say how often agent changes meet the repo's own checks, not whether they are correct; "tests-and-gate pass rate" for `TestsAndGate`.
- An area the file calls `TooFewTasks` shows its count without a rate, with the number of tasks the file says it needs. The engine's `result` decides which areas those are (fewer than 5 held-out tasks, `MIN_TASKS_FOR_RULE` in `engine/src/blamingo_engine/result.py`); the server holds no copy of the number.
- The percent shown is the pass rate rounded down to a whole percent, so 43 of 48 shows 89% and never 90%.
- When the repo's latest `Diagnose` job ended in `NoMergeGate`, `NoMergedPullRequests`, `NoValidatedTasks`, `EnvironmentFailed` or `TooFewTasks` and there is no result file, the summary says "Blamingo could not measure this repo" and gives that job's detail.
- GitHub refuses a summary above 65,535 characters, so the areas table is cut to the areas that fit, in the order of their names, and a line says how many are not shown.

### What the server uses from the engine

All through `engine.py`, as separate commands, each a recorded step with its exit code and log.

| Step | Command |
|---|---|
| `Mine` | `mine --repo R --since S --until U --runs-dir D --run-id job-<job id>-try-<attempt>` |
| `Validate` | `validate --run <run dir>` |
| `Split` | `split --run <run dir>` |
| `RunWorkingSet` | `run-set --run <run dir> --set working --arm baseline,ContainerShell --attempts 3 --max-cost <cap>` |
| `Report` | `report --run <run dir> --json` |
| `Gate` | `gate --run <run dir> --label baseline` |
| `Gap` | `gap --run <run dir> --label baseline --variant <variant> --json <log folder>/Gap-<attempt>.json` |
| `Cluster` | `cluster --run <run dir> --max-cost <cap>`, only when `gap` wrote no patch |
| `Fix` | `fix --run <run dir> --max-cost <cap>`, only when `gap` wrote no patch |
| `RunHeldOutBaseline` | `run-set --run <run dir> --set heldout --arm heldout-none,ContainerShell --attempts 2 --max-cost <cap>`, only when there is no fix |
| `PlanProof` | `prove --run <run dir> --plan --baseline baseline --outcome <outcome> --fix-variant <variant> --json`, its standard output kept apart from the log |
| `PilotRoom` | `pilot-room --run <run dir> --baseline baseline --tasks-file <log folder>/pilot-tasks.txt --rounds 2 --outcome <outcome> --json`, its standard output kept apart |
| `Pilot` | `run-set --run <run dir> --tasks <ids> --arm pilot-none,ContainerShell --arm pilot-fix=<variant>,ContainerShell --attempts 2 --max-cost <cap>` |
| `JudgePilot` | `compare --run <run dir> --arm pilot-none --arm pilot-fix --outcome <outcome> --json`, its standard output kept apart |
| `Prove` | `prove --run <run dir> --attempts 3 --max-cost <cap> --shell ContainerShell --outcome <outcome> --fix-variant <variant>` |
| `Result` | `result --run <run dir>` after `Prove`; `result --run <run dir> --heldout-label heldout-none` when there is no fix |
| `BaselineResult` | `result --run <run dir> --trust-map-set WorkingSet`, when a fix was written and its proof does not start |
| `CompareSetups` | `compare --run <runs dir>/<setups file's run> --arm <first label> --arm <second label> --outcome Tests --json`, its standard output kept apart, only when the repo has a setups file |
| before every agent command | `agent show` (see Agent settings) |

- `<outcome>` is `Gate` for gap's variant and `Tests` for `fix`'s; `<variant>` is the job's (The fix path).
- Exit code 0 is success; anything else fails the step, except the exit codes 2 and 3 named under Stopped commands and The fix path. `<cap>` is the step's cap under Budget.
- `Mine` gets the installation's token in its environment: `GH_TOKEN` for `gh`, and `GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_0`, `GIT_CONFIG_VALUE_0` as an authorization header for `git` on `https://github.com/`. No other step gets it. It reads the issue each pull request closes, which on a private repo needs the app's Issues permission (read-only, approved by Arunjay on 2026-11-19); a task whose issue cannot be read is rejected `IssueNotFetched`, never given the pull request's text alone (`engine/README.md`, Task file).
- The server relies on `validate`, `run-set`, `cluster`, `fix` and `prove` resuming when repeated, on `split`, `report`, `gate`, `gap`, `result`, `prove --plan`, `pilot-room` and `compare` being safe to repeat, and on the engine ending cleanly at SIGTERM within the server's 60 seconds (`STOP_GRACE_SECONDS`), after which it is killed.
- Every command that starts agents gives them a shell that runs any line in the task's container, and the prompt does not name the test command: `ContainerShell` with the engine's default `NotNamed`, the settings of the experiments (`docs/DECISIONS.md`, decision 83; `SHELL` in `engine.py`). The engine's own default is `TestCommandOnly`, so the setting is passed on every such command.
- The server relies on `prove` recording the rounds and the outcome before the fix arm's first attempt and taking the same again when the command is repeated.
- A result file without a fix counts 2 attempts per task, and one with a proved fix counts the planned rounds, so "passed every attempt" is stricter in the second.
- The area rule (the folder of a file, two levels deep, without a leading `src/`) is copied in `engine.area_of`.

| File the server reads | For |
|---|---|
| `<engine dir>/repos/<owner>__<repo>.toml` | whether it exists, whether it has a `[[gate]]`, and `attempt_timeout_seconds` (Agent settings) |
| `<engine dir>/agents/claude-code.toml` | `model`, `effort`, `max_turns`, `max_budget_usd` (Agent settings) |
| `<run dir>/run.json` | `mine.merged_prs`, `mine.by_state.Candidate` and the other counts of `mine.by_state`; the ids of `split.working` and `split.held_out`; `validations[].result`, `run_sets[].arms[].label` and `.result`: how a command ended; `run_sets[]` `model`, `effort`, `claude_code_version`, `provider` and `limits` (`max_turns`, `max_budget_usd`, `timeout_seconds`): what an agent command ran with |
| `<run dir>/tasks/*.json` | `status.state` and `.reason`: the counts after `Split`; `attempts[].cost`, `.limits.max_budget_usd`, `.status.state`, `.label`: the spend and one attempt's limit |
| `<run dir>/cluster.json` | `calls[].cost.kind` and `.usd`: the spend; `commands` and `status.state`: how a stopped `cluster` ended |
| `<run dir>/fix-notes.json` | `at` and `cost_usd`: the spend of the latest `fix` command; `status.state`, `.reason`, `.detail`: `Written`, `NoFix` or `Stopped` |
| what `gap --json` writes | `result`; for `Written`, `sentences[]` `kind`, `gap`, `human`, `attempts` and the number of `tasks`: the rules the fix pull request lists |
| what `prove --plan --json` prints | `label`, `outcome`, `tasks`, `held_out_tasks`, `rounds`, `power.<rule.EFFECT>`, `attempts_to_run`, `cost_usd_mean`, `rule.MIN_POWER`, `rule.EFFECT`, `fix_variant.does_not_apply_at` |
| what `pilot-room --json` prints | `largest_gain`, `baseline.passed`, `baseline.graded` |
| what `compare --json` prints | for the pilot `cells`, `matched_cells`, `per_arm.<label>.matched.attempts_passed`; for two setups `matched_tasks`, `per_arm.<label>` `model`, `effort_setting`, `claude_code_version`, `matched.attempts_passed`, `matched.graded_attempts` and `matched.effort` `cost_usd_mean`, `attempts_without_measured_cost`, `cost_usd_at_least_mean`; `against_first_arm.<second label>` `attempts_passed_gap`, `permutation_test_p`, `tasks_cost_higher`, `tasks_cost_lower`; `caution`; `stored_source.task_files_sha256` |
| `setups/<owner>__<repo>.toml` | the stored run and the two labels the check sets side by side (The check run) |
| `<run dir>/prove.json` | `at`, `verdict`, `reason`, `explanation`, `figures.power`, `rule.MIN_POWER`, `rule.EFFECT_TASKS`, `run.result`, `fix_variant.sha256` |
| `<run dir>/fix.json` | `base_commit` and `files`, used only when its `verdict` and `variant.sha256` are those of `prove.json` |
| `<engine dir>/variants/<variant>.patch` | used only when its SHA-256 is `prove.json`'s `fix_variant.sha256`: per `diff --git` section the lines `new file mode`, `new mode`, `index <hash>..<hash> <mode>`, `deleted file mode` and `rename from`, to tell whether the files of `fix.json` are the whole fix (see below) |
| `<run dir>/result.json` | the text of the fix pull request and the check run, with `heldOutOutcome` naming what a pass was; `result.py` checks every field against `RunData`. A cost is shown with the file's 4 decimal places, less the zeros after the cents (`_dollars` in `render.py`, the same rule as `dollars` in `run.ts`). A working-set task with the outcome `NeverGraded` is counted on its own line, apart from passed and failed. The check matches `trustMap[].area` to the engine's area names, ignoring a trailing `/`. |
| `<run dir>/result-detail.json` | `trust_map.set`: which set the result file's trust map counts |

The server never reads `<runs>/<owner>__<repo>/result.json`, which `result` writes for any run of the repo.

| File the server writes | For |
|---|---|
| `<engine dir>/variants/<variant>.patch` | a fix of `fix`, copied from `fix.patch` so `run-set` can run it in the pilot. `gap` writes the same path for its own fix. Neither is committed, and both stay after the job |
| `<state>/logs/job-<id>/pilot-tasks.txt` | the pilot's tasks, with the seed |

`fix.json` carries a file's text and nothing else, so a commit made from it gives every file the mode `100644` and deletes nothing.
`CompareFixWithHead` therefore reads the proved variant's patch and ends the job in `FixNeedsRebase`, naming each finding, when a section deletes or renames a file, states a mode other than `100644`, or states no mode at all, and when the patch is no longer the one that was proved.
The patches `gap` and `fix` write come from `git diff` and state `100644` for each file, so they pass.

### Needed from the engine, not there yet

| Need | Shape the server expects |
|---|---|
| A result file that names its set and the job it was made for | `RunData` has no such field, so the server records each file it had written with its sha256 and reads `trust_map.set` from `result-detail.json`. A field in `result.json` itself, through `site/src/data/run.ts`, would let any reader tell a hand run's file from a job's |
| The settings a new attempt would get | the server reads them from four places (Agent settings), one of them a copy of the engine's provider rule. A command that prints them, as `agent show` prints the version, would remove the copy |
| The planned cost of what is still to run | `prove --plan` gives the attempts still to run per row (`attempts_to_run`), and the server prices them at the baseline's mean cost. A stated allowance for the fix arm's higher cost would replace `PROOF_COST_MARGIN`. |
| A folder for variants a server makes | `gap` writes into the engine's `variants/`, so on a Linux VM the server's variants are untracked files in `~/blamingo-live/engine/variants/`. An option for another folder would keep the clone clean |
| The spend of every `fix` command | `fix-notes.json` holds `cost_usd` of the latest command only, and its `at` has a resolution of one second. The server keeps the earlier amounts itself. A total over all commands in the file, as `cluster.json` has in `calls[]`, would let the server read it in one place. |
| The count for a call of unknown cost | `cluster.json` does not say what an `Unknown` call counts, so the server copies $0.25 from the engine's `MAX_CALL_COST_USD`. `commands[].spent_usd` includes those calls at that amount, but an entry is written only when a command ends, so the calls of a command that was killed are in `calls[]` alone. A total that is written with each call would remove the copy. |
| The fix as the tree that was tested | `fix.json` with a `mode` per file and an entry for each deleted file, or the commit itself. The server could then open a pull request for a fix that adds an executable file or deletes a file, and would not read the variant's patch. |
| The number of Validated tasks after `validate` | `validate` writes no count into `run.json`. The server reads it one step later, as the sizes of the two sets of `split`, which are made from exactly the Validated tasks. |
| The least number of held-out tasks | `MIN_TASKS` is in the engine's source only, and in `prove.json` only after `prove` ran. A place the server can read it before any spend, such as the `split` record, would remove the copy `MIN_HELD_OUT_TASKS`. |
| A named end of a rate limit in `fix` | a rate limit of `fix`'s one model call ends `Stopped(ModelError)`, which the server runs again up to 3 tries; `cluster` names it `StoppedByRateLimits` and the job waits |
| A fix made at the default branch's head | `fix.json` is made at the run's newest base commit, so a fix file that changed since ends the job in `FixNeedsRebase`. |
| Whether the fix is merged | nothing in `RunData` says which of `BeforeFix` and `AfterFix` holds for the base branch, so the check run shows both |
| The pull request's number | `RunData.fix.number` stays `Pending`; the server keeps the number in the job's data and does not write it back |
| A config for any repo | `mine` needs `repos/<owner>__<repo>.toml`, written by hand today. Until the engine can make one, a newly installed repo stops in `WaitingForRepoConfig`. |

## Known issues

- The app is installed on one repo, `Arunjay4213/blamingo`, whose `Diagnose` job waits in `WaitingForRepoConfig`, so no job has opened a fix's pull request on GitHub: those calls are verified only against the fake.
  What turning it on for MadHacks needs is in [`REGISTER.md`](REGISTER.md), What is left.
- When the app's hourly quota is used up, GitHub may answer `403` with `x-ratelimit-remaining: 0` and `x-ratelimit-reset` and no Retry-After. The server reads only Retry-After, so that `403` is an error at once and the step fails or is tried again by its job's own rules (#437 kept other answers as they were).
- The real `mine`, `validate`, `cluster` and `fix`, and the agent and Grade inside `run-set` and `prove`, have not been started by the server. Every other command of the gap path runs as the engine's own code in `tests/test_real_engine.py`, on one stored run (zarr-python), and `CompareSetups`'s `compare` on the stored MadHacks run; the model path of `cluster` and `fix` is tested against the stub only.
- The two setups a check compares are chosen by hand in a setups file, from runs an experiment paid for; no job of the server runs candidate setups yet. Only MadHacks has a file, and both of its setups are `claude-opus-5-5` at medium effort, so it answers whether the repo's own `AGENTS.md` changed what the agent passes, and not which model passes the team's tests more often.
- A hidden test that fails is not proof that a change is wrong: two AI readers, not people, judged a maintainer would accept 19 of 35 such changes (AGENTS.md, section 6). The check counts "passed every hidden test" and calls nothing wrong.
- The MadHacks comparison is 24 tasks at 1 attempt each, the size at which, by the engine's own caution, a gap of a few tasks can be noise. Its numbers change if anyone adds attempts under `as-is` or `no-agent-files` to the stored run; the check then shows the new ones, with the task files' sha256 they come from, and the test of the real engine fails.
- The check does not say which of the compared setups wrote the pull request it is on, or whether an agent wrote it at all.
- The plan is made from the working-set baseline and taken to hold for the held-out set; a held-out set that differs, in its tasks' pass shares or in how many end with no result, can still end `Inconclusive(TooLittlePowerToRuleOutAGain)` or `Inconclusive(TooFewTasks)` having paid for the proof.
- The plan reads 3 attempts per working-set task and draws each task's share from a prior (decision 177), so its power is low, near 0.15 on sets shaped like the stored ones. Such a proof spends its 3 rounds and can end `Inconclusive(TooLittlePowerToRuleOutAGain)` on a fix that has a small gain; it cannot end `Rejected(NoPassRateGain)`.
- The margin of 25% is a rule and not a bound. A pilot or proof whose attempts cost more than planned stops at its cap, and the job then ends `Failed` having paid for part of it.
- The pilot's pass condition is not calibrated: how often a fix with no effect passes a margin of 1 or 2 on 12 cells per arm is not measured, and no person reads its attempts before the proof (AGENTS.md, section 3, items 2 and 3; `docs/DECISIONS.md`, decision 179).
- The working-set run, `cluster` and `fix` are not planned. A budget so small that 40% of it is under the working-set run's cost plus one attempt's limit ends the job `Failed` at `RunWorkingSet`, after the attempts that fit.
- A job in `WaitingForLargerBudget` is unfinished, as every waiting job is, so installing the app again on its repo queues no new `Diagnose` job. Removing the app cancels it.
- The reading of `cluster.json` and `fix-notes.json` was written from the engine's code and is tested only against the stub engine's files: a Linux VM has no stored run with either file.
- A repo has no result file, and its check has no measured area, until a `Diagnose` job gets past `Result` or `BaselineResult`.
- A repo config with no `[[gate]]` gets no measurement at all: the job ends `NoMergeGate` before `Mine`. Of the engine's configs, zarr-python, cloud-custodian and tox have a gate today.
- `MeasuredNoFix` with the reason `DidNotApplyAtEveryBase` means a cause was counted and a fix was written but could not be proved. The server treats it like no cause: it does not retry with a patch made another way.
- A `Failed` `Diagnose` job is never retried, and neither are `FixRejected`, `FixInconclusive`, `FixNeedsRebase`, `PilotHasNoRoom`, `PilotFailed`, `MeasuredNoFix`, `NoMergeGate`, `NoMergedPullRequests`, `NoValidatedTasks`, `EnvironmentFailed`, `TooFewTasks` and `SettingsChanged`. Installing the app again queues a new `Diagnose` job, which mines and spends from the start. "Redeliver" in the app's settings restarts nothing: the same delivery id is `Duplicate`. A `Check` job is run again by "Re-run" on its check.
- `EnvironmentFailed` is not resumed with `validate --retry-image-builds`: a new job, after the repo config's install is mended, mines and validates again.
- The variants the server's jobs write stay in the engine's `variants/` after the job, as untracked files of the clone the server runs from.
- A job whose `validate` stopped for disk is queued again at every server start, and stops again at once while the disk is short.
- A repo with fewer than 20 held-out tasks gets no measurement at all, also no pass rate per area, although the held-out set could be run without a fix as `MeasuredNoFix` does. Whether to do that is open (`docs/DECISIONS.md`, decision 68).
- A fork is not measured on the history of the repo it was forked from, so the app installed on a fresh fork ends `NoMergedPullRequests` (`docs/DECISIONS.md`, decision 69).
- A job that waits for a limit of the key or for disk is queued again only by `resume` or by a server start. A server that keeps running does not queue it by itself after the wait.
- A `check_suite` `rerequested` delivery has not been seen from GitHub, only `check_suite` `requested`, which is ignored; a `check_run` `rerequested` has, and started a judge.
- "Re-run" finds the pull request through the server's earlier `Check` job for the commit, and the task through its earlier judge job of the head. After the server's database was deleted there is none, and the delivery is `Ignored`.
- A Re-run on the check named Blamingo while its task is `Judging`, or on the check of an ended task, is `Ignored` and gives no feedback on the pull request: the person sees nothing happen.
- A Re-run judges the head with the task of the head's last judge job.
- A task from before binding (decision 229) is `Unbound`, also one whose pull request was merged before this server ran: the first pull request that names it while it is `Sealed` or `Judged` binds it, as for a task that only the connector judged. Its check then names that task and its ticket, which is what tells a reader the pull request borrowed it.
- Two pull requests that name one task while it is `Reading`, `WaitingForAnswers`, `Sealing` or `Judging` each wait for it, and the later head replaces the earlier: the task is bound to the pull request of the head that waited last, and the other gets `TaskOfAnotherPullRequest` at its next push or edit.
- A task bound to a pull request whose line is then removed gives that pull request the earlier review check; the task stays bound to it.
- Which check is the newest on a head is taken from the order the server made its jobs, so a judge run that started before a notice and posted after it can be followed by one `Verdict` or notice more than needed, or by one fewer.
- A `check_suite` body that was `Accepted` for its review `Check` jobs alone is `ReplayedBody` when sent again after its head got a judge job: the store keeps a delivery's outcome, not what it queued.
- The site rounds a pass rate to the nearest whole percent (`percent` in `site/src/data/run.ts`), so it can still show 90% beside the rule for under 90%.
- `BLAMINGO_DIAGNOSE_MAX_COST_USD` caps one job. Nothing in the server adds up spend across jobs, so the total cap of `docs/DECISIONS.md`, decision 29, is not enforced here.
- The caps the server hands out add up to the budget, and `run-set` and `prove` hold their cap. `cluster` and `fix` still guess the cost of the next model call from the largest one seen, so one of them can end above its cap by at most $0.25 per running call (`docs/DECISIONS.md`, decision 96).
- The spend is what the engine's files record. An agent attempt is in its task file from its start, so a killed `run-set` or `prove` is counted, its running attempts at their limit. A `fix` that died before writing `fix-notes.json` spent at most $0.25 the server does not count.
- `resume` uses the settings of its own environment. A job resumed with a budget the server process does not have goes back to `WaitingForBudget`, or to `WaitingForLargerBudget` when the server's budget does not cover the proof.
- `CompareFixWithHead` compares only the files of the fix. A change elsewhere on the default branch that makes the fix wrong is not noticed.
- A fix that deletes or renames a file, or adds or changes one with a mode other than `100644`, gets no pull request: the job ends `FixNeedsRebase` and the patch has to be applied by hand. A file whose mode changed on the default branch since the fix was made, with the same content, is not noticed.
- A result file written by an engine from before `TooFewTasks` says `Measured` for an area with 1 to 4 held-out tasks, and the check then shows a rate and a rule for it. The server cannot tell such a file from a new one, so `result` has to be run again on the run before the file is read (`engine/README.md`, Known issues).
- The engine's `gh` and `git` calls use the installation's token only in `Mine`. Mine gets a token made when it starts, which lasts one hour, so a `Mine` longer than that on a private repo would fail.
- The app's Issues permission (read-only) was approved by Arunjay on 2026-11-19 and is set by him in the app's settings. Until it is set, on a private repo every pull request that closes an issue becomes a task `Rejected(IssueNotFetched)`, because the engine never gives the agent the pull request's text alone, and each lookup waits through its 5 tries.
- The job ids in the names of Calls that make something on GitHub start again at 1 if the server's database is deleted. A branch `blamingo/fix-job-<job id>` left by an earlier database then fails `OpenFixPullRequest` unless it holds the same fix, and has to be deleted by hand.
- `post_comment` is used by no step. Its `POST` is sent once, and nothing looks for an earlier comment.
- A Mine step that is run again uses a new run directory and leaves the unfinished one on disk.
- An `installation` `suspend` is ignored: jobs of a suspended installation fail at their next GitHub call.
- A delivery above 1 MB is refused with `413` and lost: an `installation` event that lists more than about 7,000 repos, for example. GitHub shows it as failed in the app's settings.
- A sender that keeps 32 slow connections open holds every handler for as long as it keeps opening them. Memory stays bounded, but a delivery then waits up to 10 seconds for a free handler, and GitHub may give up on it. The listener cannot tell such a sender from GitHub before the signature, and Funnel has no rate limit.
- `GET /healthz` shares the 32 handlers with `/webhook`, so it waits too while they are all taken.
- A captured `installation_repositories`, `check_run` or `check_suite` delivery can still be sent again under a new id and is taken: an `added` queues a `Diagnose` job for a repo that has none unfinished, which spends its budget, a `removed` cancels jobs, a re-run queues a `Check` job, and each adds a row to `deliveries`; a re-run that would queue a judge job is `ReplayedBody` once a delivery of its body was `Accepted`. These bodies repeat for real events (see HTTP), so the body cannot tell a replay from them. Capturing a signed delivery takes access to a Linux VM or to the app's list of deliveries on GitHub, which shows each one's headers and body for 3 days.
- Which payloads can repeat was read from GitHub's documentation and octokit's example payloads, not seen from GitHub. If a `pull_request` or `installation` body did repeat for a real event, it would be `ReplayedBody` and lost, and GitHub would list it as failed with `409`.
- A delivery recorded before `body_sha256` existed has none, so its body can be sent again once under a new id; that copy is recorded with its hash.
- While the database cannot be written (a full disk, for example), the server ends and is started again every few seconds until it can. Each round is in the journal.
- Nothing watches `/healthz`. It is for the operator and for the deploy steps.
- A cause is shown in code type in the fix pull request, because only code is left alone by GitHub.
- If a Linux VM is off, deliveries are lost: GitHub does not retry, and the server does not ask GitHub for missed deliveries.
- Steps have no time limit of their own; they rely on the engine's limits.
- The check run shows the measurements of the latest result file a job wrote, which may be older than the base branch.
- A job that ran before this version of the server has no `result_file` in its data, so its repo's check says it is not measured until a new job writes one.
- A run directory whose labels got attempts from an older server holds 1-round or 2-round `baseline` attempts, or `TestCommandOnly` ones from before decision 83. `gap` refuses the first and the engine the second, so a job resumed on such a run directory ends `Failed` at `Gap` or at its next agent step, and has to start again from `Mine`.
- The relay and the sealed check have run against GitHub on this repo and the vault repo `<owner>/<vault-repo>` since 2026-12-03 (`experiments/build2-e2e-2026-12-03`, `experiments/build5-2026-12-08`, `experiments/round2-2026-12-09`); their edge cases are tested only against the fake GitHub (`tests/test_relay.py`, `tests/test_sealed_check.py`). Listing runs by `display_title`, `branch=main` and `event=workflow_dispatch` follows GitHub's documentation and has found the vault's runs on those real tasks.
- A `Vault` job holds a worker thread while its run goes on, which can be many minutes. With the default 2 workers, a running `Diagnose` job and a `Vault` job leave no thread for a `Check` job until one ends.
- A task whose start or seal run failed (`VaultRunEndedWithoutResult`, `VaultJobFailed`), or whose ticket the person did not confirm (`TicketNotConfirmed`), cannot go on: the person starts a new task.
- The confirmation of the ticket rests on the connector: whoever holds the person's token, the coding agent included (#352, Known limits), can post it.
  The server checks that it was posted, not that a person posted it.
- `GET /connector/tasks/<task>` reads the ticket by scanning the repo's jobs for the task's start job, as `last_judged_head` does for judge jobs; a column on the task would read it at once.
- The vault token is a copy of the Linux VM's gh token, which reaches every repo Arunjay can (#352, Known limits); `vault_token()` is the one place a later change points at the app's installation token for the vault repo.
- A pull request from a fork with a `Blamingo-Task:` line is `Ignored`: it gets neither the sealed check, the not-found check nor the earlier review check, so a contributor without push access has no way in.
- A pull request whose line named no task and is then edited to name a real one keeps the not-found check on its head beside the judge's check; both are named `Blamingo`.
- A vault job whose failure cannot be settled (a bug) is marked `Failed` alone, and its task stays in `Reading`, `Sealing` or `Judging` until someone mends it by hand.
- Renaming the earlier review check to `Blamingo review` leaves the check runs already posted under the name `Blamingo` as they are; a branch rule that requires `Blamingo` should be set only once the sealed check is in use on the repo.
- A judge run's attempt is spent even when its check cannot be posted, and `.../changes` with a head that was already judged judges it again; only a pull request delivery skips a head its task's latest judge run had.
- The app's manifest subscribes to `pull_request`, which includes `edited`; the earlier review check ignores `edited`, as before.
- Repo names are compared with exact case: the token's repo, the webhook's `full_name` and the certificate's `repo`. A token issued for `arunjay4213/blamingo` never links a pull request of `Arunjay4213/blamingo`, and its checks are `CheckNotPosted` `NotInstalled`. Issue tokens with the repo's name exactly as GitHub shows it.
- A later `Dispatch` attempt whose run list is lost for all of its 300 seconds dispatches again, so a run can be made twice; the two write the same result file, and at most 3 dispatches are made.
- #352 lists no `405`; a wrong method on a connector route gets one.
- GitHub refuses a dispatch with an input the workflow does not declare, so the server needs the vault's `start.yml` with its input `shape` (#396) on `main` before it is deployed; before that every new task ends `VaultJobFailed`.
- #352 does not say what becomes of a linked head that arrives while the task is not `Sealed` or `Judged`; the server keeps the latest one and judges it later (The sealed check). The contract should say so, and that a fork's pull request is never judged.
- A result of an auditor before #472 names no cause for `CouldNotRun` or `TimedOut`, so a fault of the setup in it is posted as `failure` like a change that does not import.
- A judge's `NoAttemptLeft`, `TaskNotStarted` or `TaskNotSealed` holds no certificate, so its `failure` check (decision 213 keeps `failure` for no attempt left) is titled `CertificateRejected`, "holds no certificate", where the title should name the state.
- `VaultUnusable` ends the task, as the other `JUDGE_ENDINGS` do, though a file of the vault that could not be read or written may be a passing fault; a new task is then needed.
- A change that exits or writes on the judge's wire while it is imported is `WireBroken`, and is posted as could not judge, since the judge cannot tell it from a container that was killed; the check still blocks a merge.
- The connector passes on a judge result's certificate, which holds the cause, but not the result's key `cause` (`connector/README.md`, the keys `wait` passes on).
- `vault.JUDGE_RUN_TIME_LIMIT` is a copy of the `timeout-minutes` of the vault template's `judge.yml`; a test holds the two equal, but a vault repo whose deployed `judge.yml` has another limit is not read. A run a person cancels after that long is taken as timed out.
- Reading a run's jobs needs the vault token to read the vault repo's Actions, as listing its runs does; when it cannot, a run stopped at its time limit gets `cancelled`, not `timed_out`.
- That GitHub blocks a merge on a required check named `Blamingo` that is `cancelled`, `timed_out` or `action_required` follows GitHub's documentation and has not been tried on a repo.
- An `action_required` check for a rule that did not hold can be cleared only by a new commit, judged again at the cost of an attempt, or by an admin merging without the check; a person who reads the rule and finds the change right has no way in Blamingo to accept it.
- A `Check` job is marked `Failed` before its check run is closed, and a server that stops between the two leaves that check in progress for ever: a `Failed` job is not run again at the next start.
