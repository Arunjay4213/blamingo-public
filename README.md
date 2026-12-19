# Blamingo

Blamingo is a GitHub app that writes acceptance tests from a ticket before any code exists, seals them where the coding agent cannot read or edit them, and lets the agent's change merge only if those sealed tests pass.

## The problem

Today a coding agent writes the code, writes the tests for it, runs them, and reports that it is done.
Nobody independent checks.

In our own runs, 243 attempts by `claude-opus-5-5` on cloud-custodian and zarr-python ended with the agent saying the change was done.
81 of them failed the maintainers' own tests for that pull request.
In all 81, the agent's last run of its own tests had no failure.
Most of the 81 (61) were on tasks no attempt passed, where the maintainers' tests likely check something the ticket does not say, which is the gap Blamingo's questions are meant to close.
Source: [`experiments/idea5-done-claims/README.md`](experiments/idea5-done-claims/README.md).

## How it works

```mermaid
flowchart LR
    T["Ticket"] --> Q["Blamingo asks the person<br/>what the ticket leaves open"]
    Q --> S["Blamingo writes tests of behaviour<br/>and seals them in a private vault repo"]
    S --> A["Any coding agent does the ticket<br/>without seeing the sealed tests"]
    A --> PR["Pull request"]
    PR --> J{"Sealed tests run<br/>in the vault repo CI"}
    J -- pass --> M["Blamingo check: success<br/>the pull request can merge"]
    J -- fail --> F["The agent is told which behaviour failed,<br/>never the test"]
    F --> A
```

1. **Ask first.** Before the agent starts, Blamingo reads the ticket three times on its own and asks the person about the points the readings disagree on and the choices the ticket leaves open.
2. **Seal the tests.** It writes tests of behaviour from the ticket and the answers, checks them on the code before the change, and stores them encrypted in a separate private repo (the vault repo).
   The coding agent has no access to that repo.
3. **The agent works.** The agent sees only the questions, the agreed behaviours and, after a failed run, the sentence that describes each failed behaviour.
4. **The sealed tests decide.** The vault repo's CI runs the sealed tests on the pull request.
   The app posts a check named `Blamingo` with a signed certificate, and a branch rule can require that check before a merge.

The sealed tests run in a separate process from the change's code, so a change cannot pass by rewriting the test runner's results.
Each verdict also records deliberate small edits of the change that no sealed test noticed, so a pass says how much it covers.

Underneath is a replay engine.
It rebuilds a repo at the commit before each merged pull request, gives the ticket to an agent in a container, and grades the result with the maintainers' own tests, which the agent never sees.
We use it to test the auditor against real history.

## Quickstart

This runs the sealing and the verdict on a small example on your machine.
It makes no model call, needs no API key and no Docker, and takes about 10 seconds.

You need Linux (WSL works), [`uv`](https://docs.astral.sh/uv/), `jq`, and `git`.
`uv` installs Python 3.12 if you do not have it.

```
git clone https://github.com/Arunjay4213/blamingo-public.git
cd blamingo-public
bash auditor/sample/forged_pass.sh
```

The script makes a ticket ("add `transfer` to `bank.py`"), two sealed tests, and two changes in a temporary folder:

- `bad` takes the money out of one account and never puts it in.
- `forging` is the same code plus a `conftest.py` that rewrites every pytest result to "passed".

Then it seals the tests and judges both changes, first with the tests and the change in one process (`local`) and then with the split runner Blamingo uses (`split`).
Real output from a fresh clone (shortened; the full output is [`docs/demo/forged-pass.txt`](docs/demo/forged-pass.txt)):

```
$ blamingo-auditor seal --vault vault --ticket-id T-1 --ticket ticket.txt --answered-by made-up-person --tests sealed --at 2026-11-21T10:00:00Z
{"state": "Sealed", "suite_sha256": "a816bc10...", "index": 0, "checks": {"state": "NotRun"}}

$ diff -r bad forging
Only in forging: conftest.py

$ blamingo-auditor decide ... --workspace forging --runner local
{"state": "Passed", "failed_behaviours": [], "feedback": ""}

$ blamingo-auditor decide ... --workspace forging --runner split
{"state": "Failed", "failed_behaviours": ["A transfer leaves the sum of the two balances unchanged."], "feedback": "A transfer leaves the sum of the two balances unchanged."}

$ blamingo-auditor certify ... --workspace forging ...
{"state": "Issued", "verdict": "Failed", ...}
```

In one process the forged change passes.
Under the split runner it fails, and the signed certificate records `Failed`.
The feedback is the behaviour sentence, not the test.
The suite hash will differ on your machine.

Other samples are in [`auditor/sample/`](auditor/sample/).
`checks.sh` and `proof.sh` also need Lean 4.36.0.

## Results

Every number below comes from a committed run.
The baseline in each case is the maintainers' own tests for the same pull request.
These are counts from two runs, not measured error rates: the auditor's own error rates are not measured yet.

### Replaying past pull requests

The auditor was given the tickets of real merged pull requests, wrote and sealed a suite for each, and then judged the team's merged change and stored agent attempts.
The person's answers came from a stand-in that may only quote what people wrote on the pull request.
Suites were written by `claude-opus-5-5`.

| | First replay | Second replay |
|---|---|---|
| Repos | tox, sentry-python | conan, moto, zarr-python |
| Date | 2026-12-03 | 2026-12-08 |
| Tickets | 30 | 25 |
| Sealed a suite | 29 of 30 | 17 of 25 |
| The team's merged change passed every sealed test | 24 of 29 | 13 of 17 |
| Stored agent attempts where the sealed verdict matched the maintainers' tests | 29 of 46 | 34 of 50 |
| Planted wrong changes caught by the sealed tests | 3 of 3 | 2 of 3 |
| Deliberate edits of the merged change that no sealed test noticed | 164 of 391 | 56 of 153 |
| Model cost of the run | $30.45 | $27.38 ($37.93 with pilots) |
| Source | [`results.md`](experiments/auditor-replay-30/results.md) | [`results.md`](experiments/auditor-replay-2/results.md) |

Where the two verdicts differ, the maintainers' tests are not a label of right and wrong.
In the first replay, 15 attempts failed the maintainers' tests and passed the sealed tests.
Two independent AI readers (model sessions, not people), who did not know which verdict was which, found that 14 of the 15 do what the ticket asks.
No person has read these cases.
In the second replay, one AI reader traced 8 of the 16 differences to two faults in the auditor's own steps.

### Through the product, end to end

- A real task, run by a person in Claude Code with the connector, produced pull request #461 in the private development repository.
  Its sealed tests passed, the `Blamingo` check was `success`, and it merged on 2026-12-10.
  Of 16 deliberate edits run against it, 2 went unnoticed.
  Source: [`experiments/build5-2026-12-08/README.md`](experiments/build5-2026-12-08/README.md).
- The end-to-end check of 2026-12-13 on GitHub: a bad change got `failure`, a good change got `success` with a certificate that verifies, and a forged change was `Failed`.
  It used prepared model replies.
  Source: [`experiments/build2-e2e-2026-12-13/README.md`](experiments/build2-e2e-2026-12-13/README.md).

## Limits and what is not done

- The auditor's error rates are not measured.
  The replays above give counts beside the maintainers' tests, not rates.
- No person has yet answered a real Blamingo question in the form.
  In the replays a stand-in answered from the pull request's text.
- The coding agent side is tested with Claude Code only.
- The required-check rule is set up on a demo repo, not yet turned on.
- Rules can be proved in Lean for one simple function at a time.
  No judge run on a real change has ended at the level `Proved`.
- The server runs on one machine of the author's, so the app is not available to others yet (next section).
- Not built: routing tickets to the cheapest agent that passes, and a record across many audits.

The full, detailed state of every part is in [`docs/STATUS.md`](docs/STATUS.md).

## Installing the GitHub app

Outside installs are not possible yet.
The app, BlamingoApp, is registered so that it can be installed only on the author's own account, and its server runs on the author's machine.

A working setup has three parts, each in this repo:

| Part | Folder |
|---|---|
| The GitHub app's server: webhooks, the job queue, the `Blamingo` check | [`server/`](server/) |
| The private vault repo, whose CI seals and judges | [`vault-repo/`](vault-repo/) |
| The connector inside the editor (an MCP server for Claude Code) | [`connector/`](connector/) |

If you want to try Blamingo on your repo, open an issue with the "Try Blamingo on my repo" template.

## Repository layout

| Folder | What it holds |
|---|---|
| [`auditor/`](auditor/) | Asking, writing and sealing the tests, the verdict, the certificate and the Lean proofs. Python. |
| [`engine/`](engine/) | The replay engine: mine past pull requests, run agents in containers, grade with the maintainers' tests. Python. |
| [`server/`](server/) | The GitHub app's server. Python. |
| [`connector/`](connector/) | The MCP server inside the editor. Python. |
| [`vault-repo/`](vault-repo/) | The vault repo's template and setup. |
| [`demo-repo/`](demo-repo/) | A small demo repo set up like a customer's, with tickets to try. |
| [`golden/`](golden/) | Recorded cases that guard the auditor's outputs. |
| [`experiments/`](experiments/) | The plan, summary output and write-up of each real run. Raw model transcripts and logs are left out. |
| [`docs/`](docs/) | The build state and the quickstart's full output. See [`docs/README.md`](docs/README.md). |

Each code folder has its own `README.md` with how to run and verify it.

This repository is a snapshot of a private development repository, without its history.
Issue and pull request numbers in the documents refer to that private repository.

## License and contact

Blamingo is released under the MIT license; see [`LICENSE`](LICENSE).
Some files hold content from other open-source projects; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

Questions and bug reports: open an issue on this repo.
Security problems: see [`SECURITY.md`](SECURITY.md).
Author: [Arunjay](https://github.com/Arunjay4213).
