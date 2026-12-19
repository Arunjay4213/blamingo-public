# Why build 5's seal was refused as GuardDoesNotPass, 2026-12-07

Issue #451.
Build 5's task `t20261207-8` (ticket #437, base `cbdc33a`) ended its seal `Refused` with `fault_kinds` `[GuardDoesNotPass]` and a spend of $0.99 (vault run `2151b172fc466a68`).
The suite of a refused seal is never sealed, so it cannot be read from the live vault.
It was reproduced on a Linux VM with a local vault, keys made for the run, the real model and the vault's own `start.sh` and `seal.sh`, as `vault-repo/tests/test_this_repo.py` runs them (`--runner split`, the image built from the three lock files).

## Setup

| Input | Value |
|---|---|
| Base | `cbdc33a4d9936e813d8859b384696adf642fec9b`, from a local clone given to `prepare.sh` as the target's `url` |
| Ticket | `ticket.txt`, the `TICKET` input of the live start run, read from its log: #437's title, a blank line and its body without the first paragraph |
| Shape | The live `SHAPE` input: `blamingo_server.github.retry_after_seconds(value: str \| None) -> int \| None`, New |
| Answers | The Shape question `Agree`, as the person answered live; the reading questions this start asked and the live one did not, no answer |
| Vault main | `vault-repo/build.sh` of the worktree; `auditor/src` and `vault-repo/template` at `cbdc33a` are the same as the live vault's `AUDITOR_COMMIT` `de2da11` |
| Model | Foundry, through `~/.config/blamingo/foundry.env`, cap $3.00 per task from `vault.toml` |

`repro.py` is the driver; the task id in the results is the test harness's `t20261203-1`.
`observe_sitecustomize.py` was on `PYTHONPATH` of the job scripts only to write what `pipeline.write_from` returned (each attempt's files, checks and pytest's output on the base) to a file; it changes nothing the auditor does.
`state.json` with the run's keys stayed in the scratch folder and is not here.

## Results

| Run | Auditor | Start | Seal | Spend |
|---|---|---|---|---|
| Live, build 5 | `de2da11` | `ReadyForAnswers`, only the Shape question, which said `blamingo_server.github` "is not in the code yet" | `Refused`, `GuardDoesNotPass` | $0.785 + $0.987 |
| 1, before the fix | `cbdc33a` | `ReadyForAnswers`, two reading questions and the Shape question, which again said "its module is not in the code yet" (`run1/start.result.json`) | First try `AnswersRefused` (`QuestionLeftOut`, my answers file named only q1; $0, `run1/seal-first-try-answers-refused.json`). Then `Sealed` after a rewrite, in 9 minutes: the first suite was refused with 4 `GuardDoesNotPass` (`run1/attempts_faults.json`) | $0.779 + $1.165 |
| 2, after the fix | `562b195` | `ReadyForAnswers`, one reading question and the Shape question, now "beside blamingo_server.github.GitHub.create_check_run" (`run2/start.result.json`) | `Sealed` on the first suite, no fault, in 6 minutes (`run2/seal.result.json`) | $0.781 + $0.552 |

Total spend here: $3.28, over the $3.00 asked by $0.28; the coordinator approved the second run if the cause needed it.
A third seal was started by my mistake while run 1's seal was still running and was killed within about a second, while it waited on the task's lock; it made no model call.

## The guard and why it failed

Run 1's first suite is `run1/attempt1_test_github_retry_after.py`.
Its fixture `github` starts a `ThreadingHTTPServer` on `127.0.0.1` in the test's own process and calls `blamingo_server.github.api_request` against it.
The four guards say what the base code does, and it does it:

| Guard | Asserts |
|---|---|
| `test_503_waits_one_then_two_seconds` | three requests, the gaps about 1 and 2 seconds, the third answer returned |
| `test_403_without_retry_after_is_not_retried` | `GitHubError` with status 403 after one request |
| `test_404_is_not_retried` | `GitHubError` with status 404 after one request |
| `test_502_is_retried_until_it_succeeds` | the answer after a 502 |

In one process on the base code (`run1/attempt1_one_process_on_base.txt`, `uv run pytest` in `server/`) the four guards pass and the 11 tests of new behaviour fail.
Under the split runner (`run1/attempt1_split_runner_on_base.txt`) all 15 fail with `GitHubError: GET /repos/o/r: no response: URLError: <urlopen error [Errno 111] Connection refused>`.
`api_request` runs in the subject, a container started with `--network none`, so `127.0.0.1` there is the container's own loopback, where nothing listens; the server is in the judge's process on the host.

So the cause is neither the image nor an import path: `blamingo_server.github` and `cryptography` imported in the subject, and the error came from inside `api_request`.
Nor is a guard wrong about the base code.
The writer was never told that its tests run apart from the code, with no network, and wrote a test-side server that the split runner can never serve.
The told text of the rewrite (`run1/attempt2_told.txt`) ends with the `Connection refused` lines, and in run 1 the writer found a way: its rewrite (`run1/attempt2_test_github_retry_after.py`) makes the listening socket through `github.http.client.socket` and the calling thread through `github.threading`, so both live in the subject.
Live, the rewrite was refused too; its suite cannot be read, so whether it failed the same way is not known.

## What was changed

| Change | Where | Test that failed before it |
|---|---|---|
| A rule in `REQUIREMENT_RULES`: the code under test runs in another process with no network; never start a server in the test for the code to call; make what the code must reach through the code's own modules, or replace a name it calls with `monkeypatch.setattr` | `auditor/src/blamingo_auditor/testwriter.py` | `auditor/tests/test_writer_knows_the_split.py`, which also checks under `docker_transport` that a test-side server is refused and that both ways the rule names pass |
| `job-start --settings`: the shape check and the Shape question read the repo's modules under the target's `import_paths`, as seal and judge do; the seal builds the Shape question from the same roots; `start.sh` passes `--settings` under `split` | `auditor/src/blamingo_auditor/cli.py`, `jobs.py`, `vault-repo/template/scripts/start.sh` | `auditor/tests/test_start_import_paths.py`; `vault-repo/tests/test_this_repo.py` now starts with a shape, and failed on the topic "its module is not in the code yet" |

The second change is not the cause of the refusal: the Shape question's wrong text did not reach the writer, which gets only the agreed entries.
It would have refused a `Changed` entry of any module under `server/src` as `ChangedNotAtBase`, and never checked a `New` one against the base.

## What this cannot show

- One run before and one after, with a model that wrote different suites each time; run 2 sealing on its first suite is one sample, not a rate.
- The live start asked no reading question and these asked one or two, so the writer got different answers than live.
- No judge was run on run 2's suite, so whether a change that does what #437 asks passes it under the split runner is not shown here.
- The rule names two ways that work under `docker_transport`; a test that needs a file both sides can read still has none.
