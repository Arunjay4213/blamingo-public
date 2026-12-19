# The auditor's first real model calls

Issue #328.
The plan, the pass conditions and what the setup cannot observe were written in the issue before any call.
Nothing here is a rate: step 0 is one ticket.

## Setup

| | |
|---|---|
| Model | `claude-opus-5-5` on Foundry, effort high, no tools |
| Code | `auditor/src/blamingo_auditor/foundry.py` and `first_calls.py` in this folder, at the commit that added this file |
| Task | `tox-dev__tox-4367`, the first of `random.Random(20261122).sample` over the 169 Validated tox tasks sorted by id |
| Ticket | The pull request's text and the issue it closes, as the engine stored them (2,992 characters) |
| Repo notes | Every module of tox at the base commit that is not a test, with its public functions and classes (38,411 characters), made by script |
| Answers | No person and no stand-in: the choice most readings made |

Run on a Linux VM on 2026-11-22:

```
cd auditor && uv run python ../experiments/auditor-first-calls-2026-11/first_calls.py --run ~/blamingo-runs/tox-dev__tox/v1 --seed 20261122 --count 1 --out OUT --cap-usd 3
```

## Step 0: one ticket

Every prompt and reply is in `step0/tox-dev__tox-4367/calls.jsonl`, and what each step gave in `result.json`.

| Step | Result | Cost |
|---|---|---|
| Reading 1 | Read, 12 decisions | $0.106 |
| Reading 2 | Refused by `parse_reading`: the reply was the right JSON inside a code fence | $0.122 |
| Reading 3 | Read, 14 decisions | $0.109 |
| Questions | 23 from the two readings that were read | none |
| Tests | Written and accepted by the checks: one file, 15 tests | $0.292 |
| Total | 4 calls | $0.629 |

## What step 0 showed

1. **A reply in a code fence is refused.**
   The prompt asks for "one JSON object and nothing else", one reply of four came fenced, and the parser refuses it (the probe `test_probe_ask` holds it to that).
   The cause is that nothing makes the provider return bare JSON.
2. **Topics and choices are matched as exact text, so almost nothing matches.**
   The two readings cover the same ground (where registration happens, when the inline plugin loads, a runner name registered twice, the default runner, the order of choices, the error for an unknown runner) in different words.
   Of 26 decisions only 3 topics matched, and on all 3 the choices were counted as a disagreement because they were worded differently.
   So 23 questions came out where a person would see perhaps two.
   This was predicted in the issue before the run.
3. **A reading's own choice becomes a sealed test.**
   With no person, every question was answered with a reading's choice, and the test writer wrote a test for each.
   Three of the 15 tests check things the ticket does not state: that a changelog file for issue 4365 exists, that runner names keep their order of registration, and that a later runner with the same id replaces the earlier one.
   Whether the merged change passes them is not known, since no test was run in step 0.
4. **The prompts work otherwise.**
   Both readings that were read name real decisions of this ticket, and the tests use tox's real public names from the notes.
   This is one reader's impression of one ticket, not a measurement.

## Step 0 again, after two fixes

Findings 1 and 2 were fixed by their causes, tests first (`auditor/tests/test_grouping.py`), and the same ticket was run again on 2026-11-22.

- A reading is asked for as a JSON schema, which the provider holds the reply to (`model.json_call`, `questions.READING_SCHEMA`).
- The readings are matched by meaning: one more model call arranges the decisions' ids into points and positions, a script checks that every decision is placed exactly once and no reader is in two positions of a point, and no text of that reply is used (`questions.group_by_meaning`).

| Step | Result | Cost |
|---|---|---|
| Readings 1 to 3 | All read: 14, 14 and 15 decisions | $0.108, $0.111, $0.112 |
| Matching by meaning | Accepted by the script's checks: 14 points, 7 on which every reading agrees, 7 open | $0.038 |
| Tests | Refused, `ReplyUnreadable`: the reply was the right JSON inside a code fence | $0.191 |
| Total | 5 calls | $0.560 |

What it showed:

5. **23 questions became 7, and 7 is still too many.**
   Five of the 7 are points only one or two readings raised, and two are points where the readings were put in different positions.
   Read by the session, both of those two look like the same choice in different words, so the matching split what it should have joined; this is one reader's view of one ticket.
   Decision 206 (B3) allows at most three questions, so the open points need an order, which is not built.
6. **The code fence is not rare.**
   Of the calls not held to a schema, one of four was fenced in the first run and the one such call in the second.
   The test writer's reply is a map from path to source, which a schema cannot hold; it becomes a list of path and source after build #327, which edits the same file, has merged.
7. **The readings list work, not only behaviour.**
   "Add a changelog entry" and "add regression tests" are among the points every reading agreed on.
   They are not behaviour a user sees, and the reading prompt does not say so.

## Step 1, part a: five tickets, readings and matching only

Run on 2026-11-22 with the script at commit 3ddac85, after decision 208 and with a reading prompt that asks only for behaviour a user sees.
The sample is `random.Random(20261122).sample` of 5 over the 216 Validated tasks of tox `v1` and sentry-python `v3` in the engine's `cases.json`; all five came out as tox.
Every prompt and reply is in `step1a/`.

| Task | Merged | Decisions per reading | Points | All agree | Chose differently | Raised by some only |
|---|---|---|---|---|---|---|
| `tox-dev__tox-4014` | 2026-08-09 | 20, 16, 14 | 22 | 9 | 2 | 11 |
| `tox-dev__tox-4142` | 2026-10-10 | 9, 10, 9 | 13 | 5 | 1 | 7 |
| `tox-dev__tox-4263` | 2026-10-29 | 11, 13, 15 | 16 | 7 | 0 | 9 |
| `tox-dev__tox-4284` | 2026-10-29 | 18, 18, 15 | 20 | 14 | 1 | 5 |
| `tox-dev__tox-4303` | 2026-10-30 | 11, 14, 13 | 15 | 7 | 3 | 5 |

25 calls, all read by the code, $1.74.

What it showed:

8. **The setup could not observe the stand-in.**
   None of the five has a linked issue or a comment or review, so the ticket was the pull request's own text, written after the work, and the stand-in for the person had nothing to read: it answered 0 of 44.
   In the export 51 of 169 Validated tox tasks and 20 of 47 sentry-python tasks have a linked issue; the next run samples only those.
9. **A ticket gives 13 to 22 points, and the readings chose differently on 0 to 3 of them.**
   The 7 such points, read by the session, are real differences: the wording of an error, where a masked secret ends, which version of a dependency.
   Under the rule that a point some readings did not raise is also open, 6 to 13 points a ticket were open.
   The rule was changed after this run: only a point on which the readings chose differently is a question, at most three, and the rest are assumptions (`questions.kind_of`, `questions.to_ask`).
10. **No chore was listed.**
    None of the 206 decisions names a changelog, a test to add or documentation.

## Step 1, part a again: five tickets that have an issue

Run on 2026-11-22 with the script at commit bf0c292, and the stand-in asked again at commit f2aca7d on the stored questions.
The sample is `random.Random(20261122).sample` of 5 over the 71 Validated tasks of tox and sentry-python whose pull request closes an issue.
The ticket is the issue, written before the work; the stand-in for the person reads the pull request's text, comments and reviews.
Only a point on which the readings chose differently is a question, at most three.
Every prompt and reply is in `step1a-issue/`; the stand-in's second answers are in each task's `stand_in_again.json`.

| Task | Merged | Points | All agree | Chose differently | Raised by some only | Asked | People's words settle it as a choice | as something else | not at all |
|---|---|---|---|---|---|---|---|---|---|
| `getsentry__sentry-python-6702` | 2026-07-08 | 20 | 7 | 6 | 7 | 3 | 0 | 1 | 2 |
| `getsentry__sentry-python-6790` | 2026-07-09 | 13 | 7 | 1 | 5 | 1 | 1 | 0 | 0 |
| `tox-dev__tox-4180` | 2026-10-28 | 16 | 8 | 1 | 7 | 1 | 0 | 0 | 1 |
| `tox-dev__tox-4320` | 2026-10-30 | 14 | 7 | 1 | 6 | 1 | 0 | 1 | 0 |
| `tox-dev__tox-4360` | 2026-11-02 | 15 | 5 | 3 | 7 | 3 | 0 | 2 | 1 |

30 calls, all read by the code, $2.19.

What it showed:

11. **The stand-in's first form hid an outcome.**
    It could answer a choice or `not_said`, and the prompt sent "settled, but as none of the choices" to `not_said`, so it answered 1 of 9.
    Asked again with three named outcomes (`Said`), where a settlement outside the choices must rest on a sentence the script finds word for word in what people wrote: 1 a choice, 4 something else, 4 not at all.
12. **Where the readings chose differently, what the team did was mostly none of their choices.**
    Of the 5 questions people's words settle, 4 are settled as something no reading proposed.
    These are counts from five tickets and one model, not rates.
13. **One ticket had six points of difference, so three were not asked.**
    `getsentry__sentry-python-6702` points to a specification on another site, which the readings cannot open.
    A ticket that rests on a document outside the repo is not something this setup can read.
14. **The stand-in reads the pull request's own text, which was written after the work.**
    All 4 quotes it rested on come from there or from review comments, so it knows more than a person asked before the work would.
    Decision 206 (C1) says real use lies between this and a run with no answers.

## Step 1 part b and step 2: the tests written and run, on the five tickets with an issue

Run on 2026-11-22 on a Linux VM. Tests were written from each ticket's stored points with `write_tests_with_claims`, the reply held to a schema (`testwriter.listed_files_call`), and every point given to the writer as an answer (decision 208).
They were run with pytest inside each task's own image (`runner.ContainerRunner`, images and trees from the engine, PR #332) on the code before the team's change and on the merged change without the team's tests.
The split runner was not used: tox keeps its code under `src/` and its tests need the repo's own fixtures and a shared file system, which it cannot give.
Files per task in `step1a-issue/`: `tests.json`, `runs.json`, `team_change.diff`, `gold_pytest_output.txt`.

| Task | Tests | Stated | Answered | Assumed | New-behaviour tests that pass before the change | Tests the merged change does not pass | of them Assumed |
|---|---|---|---|---|---|---|---|
| `getsentry__sentry-python-6702` | 34 | 1 | 2 | 31 | 0 | 21 | 19 |
| `getsentry__sentry-python-6790` | 18 | 0 | 1 | 17 | 0 | 14 | 13 |
| `tox-dev__tox-4180` | 19 | 1 | 0 | 18 | 0 | 1 | 1 |
| `tox-dev__tox-4320` | 16 | 1 | 1 | 14 | 0 | 14 | 13 |
| `tox-dev__tox-4360` | 16 | 1 | 2 | 13 | 0 | 6 | 6 |
| All | 103 | 4 | 6 | 93 | 0 of 76 | 56 | 52 |

All five replies of the writer were accepted by the checks on claims and behaviour ($2.81), and all ten runs completed.
Under decision 208 each Assumed test the merged change fails is a question to a person: 52 on five tickets.

## Step 3: two independent readers

Two readers with no part in the setup (`claude-opus-5-5`, separate sessions, the same brief, neither saw the other's result) put each of the 56 failing tests in one class from the test, its traceback and the team's change.
Their full results are `reading/reader-1.json` and `reading/reader-2.json`.
They gave the same class to 52 of 56.

| Class, where both agree | Tests |
|---|---|
| The merged change behaves differently from the test's sentence | 16 |
| The merged change does it under a name or shape the test did not guess | 18 |
| The merged change does not deal with the point | 10 |
| The test is wrong and would fail on a change that does what its sentence says | 6 |
| Cannot tell from the files | 2 |

What both readers reported, each on their own:

15. **One point the readings agreed on and never asked decided most of a ticket.**
    The ticket of `tox-dev__tox-4320` offers two outcomes, keep the package names or reject the table; all three readings chose "keep", so it was no question; the team rejected, and 10 or 11 of the 14 failures follow from it.
    Readings that agree are three runs of one model, not three opinions.
16. **A specification outside the repo was guessed.**
    The ticket of `getsentry__sentry-python-6702` points to one; the 8 failures of name and shape there are guesses at its fields.
17. **The readings did not know the code as it is.**
    On `getsentry__sentry-python-6790` the option already existed as a dictionary of settings; the readings took it for a new on/off flag, and 13 of 14 failures are one `TypeError`.
    The repo notes are an outline of names, not the code.
18. **Guards that guard nothing.**
    Five guards failed on the code before the change or passed only because the old code ignores the input.
    The checks at the seal of build #327 refuse a guard that fails before the change; this run did not make them, which was an omission of the setup.
19. **One wrong assumption spread into tests of other points**, such as an empty dictionary used to mean "not configured".
20. **The stand-in's one answer as an offered choice had no quote and was wrong** about the value; only its "something else" answers were held to a quote.
21. **Tests that check something neither the ticket nor their point states:** 21 by one reader and 22 by the other, on four of the five tickets.

Both readers also noted that a skipped test is recorded as `Errored`; that is the runner's rule (a test that did not run to its end has shown nothing), and it hid two guards that never ran.

## Verdict

**The pilot does not pass, so the run of 30 tickets does not start.**

| Pass condition (issue #328) | Result |
|---|---|
| 1. A readable reply at each model step on at least 4 of 5 tickets | Met: 5 of 5 at every step |
| 2. The tests run on both trees on at least 3 of 5 | Met: 5 of 5, in the team's images |
| 3. No test of new behaviour passes before the change | Met: 0 of 76 |
| 4. No test that checks something unstated, on at least 4 of 5 tickets | Not met: clean on 1 of 5 |
| 5. Cost and time per ticket measured | Met |

What five tickets say, as counts and not rates: the path works end to end, and what is sealed is mostly wrong about what the team wanted.
Most failures on the merged change are not broken tests (6 of 52 agreed) but guesses: at names, at behaviour, and at things the team never built.
In the replay the team was never told the assumptions, so the 18 failures of name and shape overstate what real use would see; the 26 of behaviour and of things not built do not depend on that.

## Second round: the same five tickets after decision 209

Arunjay agreed to fix the first round's causes and run the same five again; the rules are decision 209 and the script is `pilot2.py`, whose plan and my expectation were written in the issue before the run.
Run on 2026-11-22 on a Linux VM, same model and effort, same trees and images. Everything is in `round2/`, and the two readers' results in `reading2/`.

| Task | Result of the first call | Points | Given a test | Tests | The merged change does not pass | Checks at the seal |
|---|---|---|---|---|---|---|
| `getsentry__sentry-python-6702` | Rests on an outside document: not auditable, nothing more run | - | - | - | - | - |
| `getsentry__sentry-python-6790` | Auditable | 11 | 1 | 5 | 2 | Faults: a name the check cannot follow |
| `tox-dev__tox-4180` | Auditable | 13 | 3 | 11 | 8 | Faults: a guard that does not pass |
| `tox-dev__tox-4320` | Auditable, and the ticket offers a choice | 17 | 1 | 3 | 0 | Held |
| `tox-dev__tox-4360` | Auditable | 15 | 3 | 9 | 1 | Held |
| All | | 56 | 8 | 28 | 11 | |

The checks at the seal are those of `check_suite` with the names read from the import root (`src/` for tox); read from the top of the workspace, the names check gives `UnknownModule` on all three tox suites, since it does not know a package kept under `src/`.
In this pilot the checks were recorded and did not stop a suite; in use `seal` refuses a suite with faults, which would have left the two suites that Held: 12 tests, 1 of which the merged change does not pass.
22 calls, all read by the code, $5.10. No test of new behaviour passes before the change (0 of 22).

Two readers who had seen neither round (`claude-opus-5-5`, separate sessions, the same brief) gave the same class to all 11 failing tests:

| Class | Tests | Where |
|---|---|---|
| The test is wrong | 8 | `tox-dev__tox-4180`, one mistake: the tests give the repo's `tox_project` fixture a path inside a folder it does not create, so each crashes before any tox code runs |
| The merged change behaves differently | 3 | `getsentry__sentry-python-6790` twice (the option is a dictionary, the tests expect a boolean), `tox-dev__tox-4360` once (a new `.tox` folder is not owner-only) |

What both readers reported, each on their own:

22. **A crash in a test's set-up counts as "fails before the change".**
    The 8 broken tests of `tox-dev__tox-4180` met the rule that a test of new behaviour must not pass before the change, so the ticket's main point was never checked.
    The guard among them was flagged by the checks at the seal.
23. **An answer taken from people's words is taken from the pull request's own description of the finished change.**
    It is the answer key, and it was still wrong 3 times: the readers found the quote supports the choice only in part on 3 of the 8 points given a test (both readers: the same 3).
    The script checks that a quote is in the text, not that it supports the whole choice.
24. **A ticket of one line was read the same wrong way by all three readings**, with the source in front of them, and the stand-in did not correct it.
25. **Tests that check something unstated:** on 2 of the 4 tickets by one reader (4 tests) and on 1 of the 4 by the other (2 tests), against 21 and 22 tests on 4 of 5 in the first round.
26. **Some tests pass for a wrong reason:** 3 by one reader and 2 by the other, such as a guard set up so that both choices give the same result.

### Against the first round

| | First round | Second round |
|---|---|---|
| Tests written | 103 on 5 tickets | 28 on 4 tickets, 1 ticket not auditable |
| The merged change does not pass | 56 | 11 |
| of them the test's own mistake, both readers | 6 | 8, one mistake in one suite |
| of them a wrong guess, both readers | 44 | 3 |
| Tests that check something unstated | 21 and 22 | 4 and 2 |

What I wrote before the run: one ticket marked not auditable (it was), far fewer tests (28 against 103), and the merged change failing well under half (11 of 28, which is not well under half; without the one broken suite it is 3 of 17).

## Verdict

**The second round does not pass either, and the run of 30 tickets does not start.**

| Pass condition (issue #328) | First round | Second round |
|---|---|---|
| 1. A readable reply at each model step on at least 4 of 5 tickets | Met, 5 of 5 | Met, 5 of 5 |
| 2. The tests run on both trees on at least 3 of 5 | Met, 5 of 5 | Met, 4 of 5, the fifth not auditable |
| 3. No test of new behaviour passes before the change | Met, 0 of 76 | Met as written, 0 of 22, but 8 of those failed in set-up and showed nothing |
| 4. No test that checks something unstated, on at least 4 of 5 tickets | Not met, 1 of 5 | Not met by one reader (2 of 4 audited tickets clean), met by the other only if the ticket with no tests counts (3 of 4) |
| 5. Cost and time per ticket measured | Met | Met |

The causes of the first round are mostly removed: wrong guesses fell from 44 to 3 on the same tickets.
Three causes remain, each named by both readers: a set-up crash that counts as a failure before the change, a quote that is found but supports only part of its choice, and a stand-in that reads the description of the finished change.
The same five tickets have now shaped two sets of rules, so a third run on them would say little; the next run belongs on five tickets not yet used.

## Third round: five tickets not used before

Arunjay agreed ("ok") to fix the second round's causes and to run on five new tickets, since the first five had shaped two sets of rules.
The seed, the rule and the five tasks were written in the issue before the draw: `random.Random(20261123).sample` of 5 over the 66 Validated tasks with an issue not yet used.
Script `pilot2.py` at commit db04e27, run on 2026-11-22 on a Linux VM. Everything is in `round3/`, the readers' results in `reading3/`.

Changes against the second round: the checks at the seal stop a suite, every test file needs a guard that shares its set-up, and a refused suite is written once more with the faults in front of the writer; each choice is cut down to what its quoted sentence supports, and a call that sees only the sentence and the claim must say the claim follows.

| Task | Points | Given a test | Seal | Tests | Fail before, pass after | Guards that pass both times | The merged change does not pass |
|---|---|---|---|---|---|---|---|
| `tox-dev__tox-4423` | 18 | 1 | Sealed | 9 | 5 | 4 | 0 |
| `tox-dev__tox-4035` | 11 | 0 | Sealed | 10 | 8 | 2 | 0 |
| `tox-dev__tox-4074` | 12 | 0 | Sealed after its rewrite | 4 | 2 | 2 | 0 |
| `tox-dev__tox-4323` | 17 | 0 | Sealed after its rewrite | 5 | 3 | 2 | 0 |
| `getsentry__sentry-python-7186` | 13 | 1 | Refused | - | - | - | - |
| All | 71 | 2 | 4 sealed | 28 | 18 | 10 | 0 |

The sentry suite was refused by the writer's own check: the ticket is about a private function, and its tests reached private names.
Both rewrites followed guards that did not pass on the code before the change.
The one stored agent attempt among these tasks (`tox-dev__tox-4323`, graded Passed on the team's tests) passes all 5 sealed tests (`stored_attempt_run.json`).
37 calls, $6.04.

### Two readers

Two readers who had seen no round (`claude-opus-5-5`, separate sessions, the same brief) were asked whether tests that all pass are right or only too weak to fail.

| | Reader 1 | Reader 2 | Named by both |
|---|---|---|---|
| Tests of new behaviour that failed before the change for another reason than the missing behaviour | 0 | 0 | |
| Tests that a wrong or lazy change would also pass | 10 | 17 | 10 |
| Tests that check something neither the ticket nor their point states | 6, on 3 of 4 tickets | 6, on 3 of 4 tickets | 6 |
| Behaviours the ticket asks for that no test checks | 11 | 8 | |

What both reported, each on their own:

27. **The set-up cause is gone.** Every test of new behaviour failed before the change at the missing behaviour.
28. **The tests accept too much.** Three tests of one ticket assert only that the command ends with 0, and tests of two others accept any error of a class; no test reads an error message.
29. **The check on a quote now refuses what it should accept.** Points whose claim repeats the quoted sentence almost word for word were refused, and across four tickets one point was given a test. The call that judges sees only the sentence, so a sentence that leans on the one before it supports nothing.
30. **A refused point is tested all the same, under the label Stated.** The writer says by itself that a test "checks the ticket", and nothing checks that the ticket states it: four tests of one ticket use a folder named like the config file, a case the ticket does not describe.
31. **Parts of the ticket are not tested at all**, such as three of the four places one ticket lists.

### The same question asked by script

`alterations.run_edits` of build #327 was run on the team's change with each sealed suite (`edits.json`): every statement the change adds is taken out, and every added condition negated, in a copy, and the sealed tests run on the copy.

| Task | Edits | Noticed | Not noticed |
|---|---|---|---|
| `tox-dev__tox-4423` | 7 | 5 | 2 |
| `tox-dev__tox-4035` | 0: the change only widens three `except` clauses, which this check does not edit | | |
| `tox-dev__tox-4074` | 6 | 1 | 5 |
| `tox-dev__tox-4323` | 23 | 15 | 8 |
| All | 36 | 21 | 15 |

On `tox-dev__tox-4323` the 8 edits no test notices are in the three places the readers said no test covers.
On `tox-dev__tox-4074` both readers found the tests sound for the ticket; the 5 edits no test notices are in lines the change rewrote around an inline default, which the ticket does not ask about.
So an edit no test notices means code no sealed test stands behind, whether the tests are thin or the change does more than the ticket.

### Verdict of the third round

**It does not pass, and the run of 30 tickets does not start.**

| Pass condition (issue #328) | Third round |
|---|---|
| 1. A readable reply at each model step on at least 4 of 5 tickets | Met: 4 of 5, the fifth suite refused for private names |
| 2. The tests run on both trees on at least 3 of 5 | Met: 4 of 5 |
| 3. No test of new behaviour passes before the change | Met: 0 of 18, each failing at the missing behaviour |
| 4. No test that checks something unstated, on at least 4 of 5 tickets | Not met: both readers name the same 6 tests on 3 of the 4 sealed tickets |
| 5. Cost and time per ticket measured | Met |

What I wrote before the run: at least four auditable (five were), at least one rewrite and one refusal (two and one), the merged change failing at most one test in five (none of 28), and a test of something unstated on at most one ticket (three: wrong).

Across the three rounds the failure moved.
In the first the sealed tests were wrong about what the team wanted: the merged change failed 56 of 103.
In the third the merged change fails none of 28, and the tests are thin: they would also pass some wrong changes, and they leave parts of the ticket and of the change with no test behind them.

## Fourth round: decision 210 on five more new tickets

Arunjay agreed ("yes") to the simpler pipeline of decision 210 and to five more new tickets.
The seed, the rule and the five tasks were written in the issue before the draw: `random.Random(20261124).sample` of 5 over the 61 Validated tasks with an issue not yet used.
Script `pilot3.py` at commit 15e8246, run on 2026-11-23 on a Linux VM, after `dry_run3.py` passed. Everything is in `round4/`, the readers' results in `reading4/`.

One call lists the ticket's requirements as sentences copied word for word; the writer writes at least one test for each and for each settled question, and none for anything else; a test that names no sentence, or a sentence with no test, refuses the suite; an example is a question; the readings only find points of difference; a suite refused by the writer's own checks gets its one rewrite too; and `alterations.run_edits` runs on the team's change for every sealed suite.

| Task | Requirements | Questions | Seal | Tests | The merged change does not pass | Deliberate edits not noticed |
|---|---|---|---|---|---|---|
| `tox-dev__tox-4333` | 1 | 0 | Sealed after its rewrite | 4 | 0 | 1 of 4 |
| `tox-dev__tox-4321` | 1 | 1, settled | Sealed after its rewrite | 5 | 0 | 0 of 2 |
| `tox-dev__tox-4436` | 3 | 0 | Sealed | 10 | 0 | nothing to edit |
| `getsentry__sentry-python-6450` | 1, and 1 example | 1, the example, not settled | Sealed | 4 | 0 | 0 of 1 |
| `getsentry__sentry-python-7295` | 1 | 0 | Refused: guards do not pass before the change, also after the rewrite | - | - | - |
| All | 7 | 2 | 4 sealed | 23 | 0 | 1 of 7 |

The two stored agent attempts among the sealed tasks (`tox-dev__tox-4333` and `tox-dev__tox-4321`, both graded Passed on the team's tests) pass every sealed test (`stored_attempt_run.json`).
29 calls, $5.63.

### Two readers, and a control

Two readers who had seen no round judged the four sealed suites with the third round's questions, and the list of requirements against the ticket.
Then two more readers were given the teams' own tests for the same four tickets (`reading4-control/`, 9 tests, each task's test patch), with the same questions and without being told who wrote them.

| | The auditor's 23 tests, reader 1 | reader 2 | The teams' own 9 tests, reader 1 | reader 2 |
|---|---|---|---|---|
| Tests that a wrong or lazy change would also pass | 9 | 0 | 8 | 3 |
| Tests that check something the ticket does not say | 5, on 2 of 4 tickets | 6, on 3 of 4 tickets | 4, on 2 of 4 tickets | 3, on 2 of 4 tickets |
| Behaviours the ticket asks for that no test checks | 6 | 6 | 2 | 2 |
| Tests of new behaviour that failed before the change for another reason | 0 | 0 | not asked | not asked |

What both readers of the auditor's suites reported, each on their own:

32. **The list of requirements takes the wrong sentences.** On two tickets it lists the title or a description of the fault (3 and 4 such sentences), and on one it leaves out the ticket's own check and marks the expected output as an example.
33. **The rule for an example was stepped around.** The example nobody settled was tested all the same, under the name of another requirement, and no script caught it.
34. **One suite tests the team's design.** On `tox-dev__tox-4333` the tests ask that a path be made absolute when the arguments are read; a correct change that resolves it later would fail them, and no test checks that the file inspected is the file installed.
35. **One question was settled from the pull request's description of the finished change**, and three of that ticket's five tests rest on it.
36. **Where the suites are sound they catch the lazy change.** On `tox-dev__tox-4436` two tests use names on no list, so a change that only extends tox's own list fails; both readers of the control found that the team's own three tests all pass that change.

### Verdict of the fourth round

**As written, it does not pass: condition 4 is not met.**

| Pass condition (issue #328) | Fourth round |
|---|---|
| 1. A readable reply at each model step on at least 4 of 5 tickets | Met: 5 of 5 |
| 2. The tests run on both trees on at least 3 of 5 | Met: 4 of 5 sealed and run, the fifth refused |
| 3. No test of new behaviour passes before the change | Met: 0 of 16, each failing at the missing behaviour |
| 4. No test that checks something unstated, on at least 4 of 5 tickets | Not met: clean on 2 of 4 by one reader and 1 of 4 by the other |
| 5. Cost and time per ticket measured | Met |

The control says what condition 4 measures.
By the same questions the teams' own tests, which their maintainers wrote and merged, check something the ticket does not say on 2 of the same 4 tickets, by both readers.
So the condition as I wrote it is one the teams' own tests do not meet either, and it cannot be the bar for going on.
It was written before any call and I am not changing it by myself: what replaces it is Arunjay's decision (issue #328).

What I wrote before the run: at least four sealed (four), the merged change failing at most 2 tests (none), tests of something unstated on at most one ticket (two and three: wrong), tests a wrong change would pass well below 10 and 17 (9 and 0: one reader yes, one no), and at least a quarter of the edits unnoticed (1 of 7: wrong, the changes were small).

### The four rounds

| | Round 1 | Round 2 | Round 3, new tickets | Round 4, new tickets |
|---|---|---|---|---|
| Tests | 103 | 28 | 28 | 23 |
| The team's merged change does not pass | 56 | 11 | 0 | 0 |
| Tests of new behaviour that failed before the change for the wrong reason | not asked | 8 | 0 | 0 |
| Tests a wrong change would also pass, two readers | not asked | 3 and 2 | 10 and 17 | 9 and 0 |
| Tests that check something unstated, two readers | 21 and 22 | 4 and 2 | 6 and 6 | 5 and 6 |
| Deliberate edits to the team's change that no test notices | not run | not run | 15 of 36 | 1 of 7 |
| Stored attempts that passed the team's tests and pass the sealed tests | not run | not run | 1 of 1 | 2 of 2 |

Counts from five tickets a round and one model, not rates.

## Cost

$24.70, above the $15 cap, which Arunjay said on 2026-11-22 may be exceeded: $7.93, $5.10, $6.04 and $5.63 for the four rounds.
In the last three rounds a ticket that is written costs $0.76 to $1.55.
The ten readers did not run on the Foundry budget.
