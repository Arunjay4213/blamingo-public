# A check of the case each requirement is about, 2026-12-07

The code this run measured (PR #447) was not merged: on the task it was built for the model recorded another case of the ticket, the check refused no test, and its rate of refusing good suites is unmeasured; the orchestrator kept the run's record and left the pull request open as material for a later attempt.

## Purpose

Issue #436 added two things to the auditor.
The step Requirements now records, for each requirement, the ticket's own quote of the case it is said of, or that it names none.
A check at the seal (`cases`) then asks of each test of new behaviour that names such a requirement whether it gives the code that case: by script when the quote is in a text the test gives the code, else by one model call per test.
It was built for tox 4048, whose sealed tests apply R1 and R2, said of the `{ replace = "posargs", ... }` table, to the `"{posargs}"` string form, which the merged change does not change (`../reading-unpassed.md`, `../check-417/README.md`).

This run wrote suites again with the real model for tox 4048 and five other tasks of the 30, chosen with `random.Random(20261207).sample` over the other 29 ids, sorted: sentry 7422, tox 4342, sentry 7144, tox 4330 and tox 4327.
It answers, for each task: how the suite ended, whether the merged change passes every sealed test, and how many tests the `cases` check refused and whether each refusal was right.

### Result

| Task | Requirements and their cases | How the suite ended | Merged change on the sealed tests | Tests the `cases` check refused | Spend |
|---|---|---|---|---|---|
| tox 4048 | R1 and R2 both `ACase`, quote `tox -- tests src` (the command line), not the table | Sealable | Fails 3 of 6: R1 and R2 on the `"{posargs}"` string form, as in the 30-ticket run, and Q1 | 0, after 2 model calls, both `Yes` | $0.79 |
| sentry 7422 | R1 `NoCase` | Sealable | Passes 3 of 3 | 0, none checked | $1.02 |
| tox 4342 | R1 `ACase`, the issue's four-line `tox.toml` | Sealable | Passes 3 of 3 | 0, the one test of new behaviour gives the case by script | $0.90 |
| sentry 7144 | R1 `NoCase` (the title "Add global span batcher limits") | Sealable after the writer refused its own first suite | Fails 1 of 2 (`assert 0 > 0`: no span was flushed) | 0, none checked | $1.48 |
| tox 4330 | R1 `NoCase` | Sealable | Passes 2 of 2 | 0, none checked | $0.82 |
| tox 4327 | R1 `NoCase` | No record: stopped at the cap | - | - | $1.02 |

- The new check refused no test on any task, and each test it passed gives the code the case that was recorded: on 4048 both tests it asked about give the code the command line `tox -- tests src`, which is the case recorded for R1 and R2.
- So the check did not catch 4048, and the cause is the record, not the check: the model quoted the command line as the case, and the table it is said of is a line in a code block that it did not choose.
  Both quotes are the ticket's code, so no script can tell which one the sentence is about.
- On 4342 the recorded case is the right one, the ticket's only configuration, and the test of new behaviour gives it word for word.
- 4048's Q1 test fails the merged change for the reason `../reading-unpassed.md` gives: the stand-in settled Q1 from a maintainer's comment that the merged code and the pull request's text do not follow.
  The `cases` check never reads a settled question.
- 7144's failing test names a requirement with no case, so the check does not apply; this run did not read why the merged change flushes no span.

### Cost

55 calls, $6.04 by the ledger: the cap is checked before each call, and the last call before it went over by $0.04.
The run ended `StoppedAtTheCap`: tox 4327's rewrite call was refused, so it has no record.
Of the 55 calls, 2 were the new case call ($0.02 of the 4048 spend).
With this run, the replay of issue #342 and its checks have spent $45.30; this run had its own approval of $6.00 (issue #436), which it used, so it was not run again after the review's fixes.

## Run

`run.sh FOUNDRY_FILE` runs the measurement: the same `replay-cases` arguments as `../run.sh`, with `--cap-usd 6.00`, then `../../auditor-replay-30-2026-11/tree_outputs.py` on the same tasks, as `../run.sh` does.
It uses its own uv environment, `/var/tmp/auditor-436-env`, so the replay's shared one is left as it is, and the trees under `/var/tmp/auditor-replay-30`.
The script passes the Foundry file only as a path; only the auditor's `foundry.py` reads it.
It spends model money: run it only with the owner's approval.

`recheck.py` checks the stored suites again with the auditor's current code and no model call, replaying the recorded replies of the case call:

```
UV_PROJECT_ENVIRONMENT=/var/tmp/auditor-436-env uv run --project ../../../auditor python recheck.py
```

## Verify

The run was made on branch `436-auditor-requirement-case` at `dc6a034`; the review's fixes of the `cases` check came after it, in `0685940`.
`recheck.py` on the current code gives the same verdicts on every stored suite, and each recorded case is still a whole quote of the ticket's code.
Output on 2026-12-07:

```
{"task": "getsentry__sentry-python-7144", "ending": "SealableAfterRewrite", "cases": {"R1": "NoCase"}, "case_is_ticket_code": {}, "check": "Held", "refused": 0, "calls": 0, "recorded_calls_left": 0}
{"task": "getsentry__sentry-python-7422", "ending": "Sealable", "cases": {"R1": "NoCase"}, "case_is_ticket_code": {}, "check": "Held", "refused": 0, "calls": 0, "recorded_calls_left": 0}
{"task": "tox-dev__tox-4048", "ending": "Sealable", "cases": {"R1": "ACase", "R2": "ACase"}, "case_is_ticket_code": {"R1": true, "R2": true}, "check": "Held", "refused": 0, "calls": 2, "recorded_calls_left": 0}
{"task": "tox-dev__tox-4330", "ending": "Sealable", "cases": {"R1": "NoCase"}, "case_is_ticket_code": {}, "check": "Held", "refused": 0, "calls": 0, "recorded_calls_left": 0}
{"task": "tox-dev__tox-4342", "ending": "Sealable", "cases": {"R1": "ACase"}, "case_is_ticket_code": {"R1": true}, "check": "Held", "refused": 0, "calls": 0, "recorded_calls_left": 0}
```

## Contracts

| What | Where |
|---|---|
| The tasks and their order | `out/starts/*/setup.json`: tox 4048, then `random.Random(20261207).sample` of the other 29 ids of `../tasks.json`, sorted, 5 |
| One folder per task with a record | `out/<task>/`: `case.json` (the suite record of `replay-cases`, as `auditor/README.md`, Contracts, "The replay over the engine's cases"), `calls.jsonl` (each call's kind, prompt, reply and spend; the case call is `cases`), `team_change.diff`, and `outputs/` from `tree_outputs.py` |
| Each requirement's case | `case.json`, `suite.requirements[]`: `case_named` (`ACase`, `NoCase` or `NotRecorded`) and `case`, the ticket's quote |
| The whole run | `out/report.json`, and `out/starts/<start>/` with `cases.json`, `preflight.jsonl`, `report.printed.json`, `stderr.txt` and `tree-outputs.txt` |

## Known issues

- One run of five suites; the model's records and suites differ from run to run, and one more 4048 run may quote the table.
- How often the check refuses a good suite: it refused none here, but only 3 tests reached it, 2 by a model call.
- The requirements prompt changed with the review's fixes (it now asks for the ticket's code for the case); how it records cases has not been measured with the real model.
- Whether telling the model to quote the configuration rather than the command line would catch 4048 without refusing good suites elsewhere is not tried.
- tox 4327, which the cap stopped.
- The run went $0.04 over its $6.00 cap, because the ledger checks the cap before each call (`auditor/README.md`, Known issues).
