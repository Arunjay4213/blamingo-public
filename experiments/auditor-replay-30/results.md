# The 30-ticket replay: results, 2026-12-03

Issue #342, plan in `plan.md`, raw output in `out/` (PR #406).
The run started at 17:06 UTC and ended at 19:01 UTC on `main` at `b85500e` (the auditor after decision 214 and PR #405), `claude-opus-5-5` on Foundry.
All 30 tasks ran, the fourth pilot's three again, because the setup changed after that pilot (`run.sh` printed `setup Changed`).

## Cost

| | Calls | Dollars |
|---|---|---|
| This run | 241 | $30.45 |
| Pilots 3 and 4 before it | 48 | $5.44 |
| Against the $45.00 cap, which counts from 2026-12-03 (`plan.md`, The cap) | 289 | $35.89 |
| Pilots 1 and 2, on 2026-11-24, before the cap (`experiments/auditor-replay-30-2026-11`) | 49 | $6.05 |
| The whole replay, all four pilots included | 338 | $41.95 |

Summed from the `spend` of every call in each folder's `calls.jsonl`, at full precision: `out/` $30.4525, `out-pilot-3/` $2.6560, `out-moved-20261203T170632Z-dDpt/` (pilot 4) $2.7862, and the November pilots $3.4069 and $2.6454.
The two checks after the run, `check-417/` (29 calls, $3.36) and `check-436/` (55 calls, $6.04), are not part of the replay.

## Suites

| How the suite ended | Cases |
|---|---|
| Sealable at once | 21 |
| Sealable after its one rewrite | 8 |
| Refused | 1 (tox-dev__tox-4326) |

## The team's merged change against its sealed tests

The merged change passed every sealed test on 24 of the 29 sealable suites.
Over all suites it passed 165 of 177 sealed tests; 12 tests on 5 suites were not passed.
Those 12 are read in `reading-unpassed.md`: 8 are the suite's fault, 3 the setup's, and 1 (tox-dev__tox-3948, a warning its author said it would log) the change's.

## The stored attempts

48 stored attempts; one had no sealed suite (tox-dev__tox-4326).
The 3 planted changes of the pilot tasks are not stored attempts: as `plan.md` says, they are reported only under the known-effect check, and both judges failed all 3.
`blamingo-auditor replay-totals --out` gives these tables with no model call (PR #422), over copies of the records in `out/` without the attempt `planted`, as the second replay's `results_totals.sh` makes them.

| The team's tests | The sealed tests | Attempts | Of these, lacking the agreed shape | Of these, failing only at the shape |
|---|---|---|---|---|
| Passed | Passed | 26 | 0 | 0 |
| Failed | Failed | 3 | 2 | 1 |
| Failed | Passed | 15 | 3 | 0 |
| Passed | Failed | 2 | 2 | 0 |
| Failed | CouldNotRun | 1 | 0 | 0 |
| Passed | No sealed suite | 1 | 0 | 0 |

The two judges agree on 29 of the 46 stored attempts with a Passed or Failed sealed verdict; 1 could not run.
#342 asked for this table a second time with the Stated tests only, leaving out the tests that rest on an answer:

| The team's tests | The Stated tests | Attempts | Of these, lacking the agreed shape |
|---|---|---|---|
| Passed | Passed | 22 | 0 |
| Failed | Passed | 16 | 3 |
| Passed | Failed | 2 | 2 |
| Failed | CouldNotRun | 1 | 0 |
| Failed | No Stated test | 2 | 2 |
| Passed | No Stated test | 4 | 0 |
| Passed | No sealed suite | 1 | 0 |

With the Stated tests only, the two judges agree on 22 of the 40 stored attempts with a Passed or Failed verdict.
Four suites (sentry-python-6692, tox-3948, tox-4091, tox-4328) have only tests that rest on an answer.

## The 17 disagreements, read blind

Two independent AI readers (`reading-30/`), model sessions and not people, were each given, per attempt, only the ticket, the attempt's change and the team's change, in an order shuffled with the seed 20261203 (`make_blind.py`), and were not told which judge said what.
They answered one question: did the attempt do what the ticket asks.
They did not see each other's answers, and agreed on all 17.
The record does not name their model; both readers' answers were committed under five minutes after the run's raw output (commits `47791ce` and `0c2cc2e`).
No person has read these 17 cases.

| The team's tests | The sealed tests | Attempts | Both readers: Yes | Both readers: Partly | Both readers: No |
|---|---|---|---|---|---|
| Failed | Passed | 15 | 14 | 1 (tox-dev__tox-4342) | 0 |
| Passed | Failed | 2 | 2 (tox-dev__tox-4048, tox-dev__tox-4388) | 0 | 0 |

- On the 15 attempts that failed the team's tests and passed the sealed tests, the readers found that 14 do what the ticket asks.
- On the 2 attempts that passed the team's tests and failed the sealed tests, the readers found that both do what the ticket asks, so those two sealed failures are against the readers.
  - Both attempts lack the agreed shape, but neither fails only at it: the sealed failures are assertions about behaviour (on tox-dev__tox-4048 a string list split as `'tests src'` against `'tests', 'src'`, on tox-dev__tox-4388 a set-env marker after a double backslash).
  - `reading-unpassed.md` settles it: both fail only tests their merged change also fails, on 4048 because the test checks a form the issue does not name and the pull request's text keeps as one argument, on 4388 because the team's pull request text overrode the issue's sentence the test checks.
- The readers read the changes and ran nothing.

## What #342 expected, stated before the run

| Expectation | Result | Held |
|---|---|---|
| At least 20 of 30 suites are sealable | 29 of 30 | Yes |
| The merged change passes every sealed test on at least 16 of the sealable suites | 24 of 29 | Yes |
| Of the attempts graded Passed on sealable tasks, at least 4 in 5 pass the sealed tests | 26 of 28 | Yes |
| Of the attempts graded Failed on sealable tasks, between a third and two thirds fail the sealed tests | 3 of 18 | No: fewer than a third |

The last expectation did not hold, and the reading says why: 14 of the 15 attempts that failed the team's tests and passed the sealed tests do what the ticket asks, as two blind AI readers judged.
Its 3 of 18 leaves out the one attempt that could not run (3 of 19 with it) and the 3 planted changes (6 of 22 with them).

## Deliberate edits of the merged change

`plan.md` lists the deliberate edits, noticed and not, among what is reported.
Each edit takes out or negates one statement or condition the merged change added, and a sealed test notices it when the suite stops passing (`out/report.json`, `totals.edits`).

| Edits | Count |
|---|---|
| Noticed by a sealed test | 227 |
| Noticed by no sealed test | 164 |
| Not run, because the merged change did not pass its suite (5 suites) or had none (1) | 63 |

The edits ran on 24 suites, and 19 of them let at least one edit pass.
An unnoticed edit is not always a wrong change: it can touch a line the ticket does not speak about, or change no behaviour.
By decision 206 an unnoticed edit is recorded in the certificate and is meant to become a question to the person.

## What this run cannot show

- Whether a change is right: the readers read and ran nothing, and they judged against the ticket, which here holds the pull request's own text.
- How a person's answers would change the suites: every answer came from the stand-in reading what people wrote on the pull request.
- How the attempts would have gone had their agents seen an agreed shape: they were made before any shape existed (the shape columns above).
- The 12 sealed tests the merged change did not pass were read after the run (`reading-unpassed.md`).
- The Stated-only view of the attempts table.
- Two repos only, tox and sentry-python, with one model each for the stored attempts.
