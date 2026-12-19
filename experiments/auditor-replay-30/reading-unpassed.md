# The sealed tests the merged change did not pass, and the two reverse disagreements

Issue #412, part of #342.
The 30-ticket replay (`results.md`) left two things unread: the 12 sealed tests the team's merged change did not pass, on 5 suites, and the 2 attempts that passed the team's tests and failed the sealed tests.
This file reads both.

I read, per task, `out/<task>/case.json` (the suite, its tests and their outcomes per tree), `calls.jsonl` (what each call of the auditor was given), `outputs/<tree>.txt` (pytest's output), `team_change.diff`, and the case in the run's cases file (`out/starts/rest-20261203T170632Z-wTo7/cases.json`: the ticket, what people wrote, each attempt's diff).
I spent nothing: no model call and no `replay-cases` run.
I ran pytest twice, in the task's own image with the runner's settings, on copies of the kept gold trees of tox 4332 and 4334, with one constant of the sealed file changed (below).

## What each side was given

This decides several rows below, so it comes first.

| Who | Given as the ticket |
|---|---|
| The auditor (Prepare, Requirements, readings, writer) | The issue's text only (`auditor/src/blamingo_auditor/cases.py`, module text). The pull request's text and every comment go only to the stand-in. |
| The stand-in | Everything people wrote, but it is asked only the questions the readings raise. A sentence of the issue that the auditor took as a requirement is never put to it. |
| The stored attempts' agents and the two blind readers | The engine's statement, `PullRequestWithInterface`: the pull request's text, then the issue, then the names and exact texts the team's tests use. |

So where the team's pull request text changed or took back a sentence of the issue, the auditor tests the issue's sentence, and the agents and readers were told the pull request's.

## In short

| Cause | The 12 tests | The 2 attempts | Of the 14 failures |
|---|---|---|---|
| The suite: it checks something the ticket does not say, or says otherwise | 8 (4048: 2, 4332: 3, 4334: 3) | 1 (4048 attempt-1) | 9 |
| The setup: the auditor's ticket is the issue, and the team settled otherwise in its pull request text | 3 (4388: 3) | 1 (4388 attempt-1) | 4 |
| The change: the merged change does not do what its people said it would | 1 (3948: 1) | 0 | 1 |

- Counted by failed test outcome instead, 17 in all (12 on the merged change, 2 and 3 on the attempts): the suite 10, the setup 6, the change 1.
- Both reverse disagreements fail exactly the tests their merged change also fails, with the same assertion output.
  Neither attempt fails a sealed test the merged change passes.
- Of the 8 suite faults, 2 come from a test written on a reading's assumption (4048), and 6 from an answered test that pins a detail of a reader's choice that the stand-in's quote does not give (4332: the error's wording; 4334: exactly four asterisks).
- On 4332 and 4334, changing only that one constant to what the merged change prints makes the gold tree pass every sealed test (6 of 6 and 7 of 7).

## Reading 1: the 12 sealed tests the merged change did not pass

| Task | Test | Basis | What the test checks | What it says it checks | Why the merged change fails it | Cause |
|---|---|---|---|---|---|---|
| tox-dev__tox-3948 | `test_warning_logged_when_user_constraints_set` | Answered, Q1 | With `constraints` and `constrain_package_deps` both set, the output has a line naming `constrain_package_deps` with "ignor" in it. | Q1, the stand-in's quote from the maintainer's issue comment: "tox will skip generating/applying the auto-generated constraints file and log a warning that `constrain_package_deps` is being ignored." | `assert []`: the merged change logs no warning. It skips the generated file and says nothing. | The change |
| tox-dev__tox-4048 | `test_posargs_string_element_spreads_cli_args` | Stated, R1 | `commands = [["pytest", "--", "{posargs}"]]` with `tox -- tests src` gives the arguments `pytest`, `--`, `tests`, `src`. | R1, "I would expect it to pass the values as separate arguments", said of the `replace` table, not of the string form. | `[['pytest', '--', 'tests src']]`, the same as the code before the change. | The suite |
| tox-dev__tox-4048 | `test_posargs_string_element_shell_shows_separate_args` | Stated, R2 | The same configuration is shown as `pytest -- tests src`. | R2, "`testenv: commands[0]> pytest -- 'tests' 'src'`", the issue's expected output for the `replace` table. | Shown as `pytest -- 'tests src'`. | The suite |
| tox-dev__tox-4332 | `test_symlinked_configured_meta_dir_outside_work_dir_fails_and_is_left_alone` | Answered, Q1 | A configured `meta_dir` outside the work dir that is a symlink fails the run with `<path> is a symlink where package metadata should go; delete it`, and the link and its target are left alone. | Q1, quote from the pull request: "tox now refuses either form and reports the path before cleanup." | It fails the run and names the path, with `<path> is a link where the package metadata should live; delete it`. | The suite |
| tox-dev__tox-4332 | `test_dangling_symlink_at_meta_dir_fails_with_the_same_error` | Answered, Q2 | A dangling symlink at the default `meta_dir` fails with the same message, and nothing is made through it. | Q2, the same quote. | The same: only the wording differs. | The suite |
| tox-dev__tox-4332 | `test_dangling_symlink_at_configured_meta_dir_fails_with_the_same_error` | Answered, Q2 | The same for a configured `meta_dir`. | Q2, the same quote. | The same: only the wording differs. | The suite |
| tox-dev__tox-4334 | `test_no_provision_error_masks_whole_userinfo` | Answered, Q1 | The `--no-provision` error shows `https://****@example.invalid/...`, exactly four asterisks. | Q1, quote from the pull request: "Missing-requirement errors, provisioning warnings, and echoed commands now replace URL userinfo with asterisks." | It shows 21 asterisks, one per character of `user:example-password`. | The suite |
| tox-dev__tox-4334 | `test_displayed_command_masks_userinfo_in_requirement` | Answered, Q1 | The shown install command for `demo-pkg @ <url>` has exactly four asterisks. | Q1, the same quote. | 21 asterisks. | The suite |
| tox-dev__tox-4334 | `test_displayed_command_masks_userinfo_in_bare_url` | Answered, Q1 | The same for a bare URL argument. | Q1, the same quote. | 21 asterisks. | The suite |
| tox-dev__tox-4388 | `test_semicolon_after_double_backslash_separates_a_matching_marker` | Stated, R2 | `A=C:\bin\\; python_version >= "3"` sets `A` to `C:\bin\\`: the `;` after two backslashes starts the marker. | R2, the issue: "Counting the run of backslashes (odd = escaped, even = literal) fixes this, and makes `\\;` separate correctly as well." | `A` is `C:\bin\; python_version >= "3"`: one backslash in front still escapes the `;`. | The setup |
| tox-dev__tox-4388 | `test_semicolon_after_double_backslash_separates_a_failing_marker` | Stated, R2 | `B=x\\; python_version < "1"` leaves `B` out, since its marker does not hold. | R2, the same sentence. | `B` is set: there is no marker. | The setup |
| tox-dev__tox-4388 | `test_split_value_marker_splits_after_double_backslash` | Stated, R2 | `split_value_marker(r'C:\bin\\; python_version >= "3"')` gives the value and the marker apart. | R2, the same sentence. | It gives the whole text as the value and an empty marker. | The setup |

### tox-dev__tox-3948: the change

- The issue offers a choice: "forbid setting `constraints` at the same time as the `constrain_package_deps` / `use_frozen_constraints` or ignore the latter if the former is set (likely with a warning)."
- The stand-in settled it from the maintainer's own issue comment, quoted in the table, which says tox will "log a warning".
- The merged change adds `_has_constraints` and gates the three code paths on it; it adds no log call (no line under `src/` that names `constrain_package_deps` warns or logs).
  Its docs say the options "have no effect" and name no warning.
- The pull request's text does not mention a warning and does not take it back; nothing written after the comment does.
- So the merged change leaves out one thing its author said it would do.
  The thing is small, a log line, and the issue itself said only "likely".
- The stored attempt-1 logs such a warning and passes this test.

### tox-dev__tox-4048: the suite

- The issue's only configuration is the table `{ replace = "posargs", default = ["tests"], extend = true }`, and R1 and R2 are said of it.
  The suite's two tests of that table are Guards and pass on base, gold and the attempt: the maintainer found it already worked on 4.60.1.
- The two failing tests apply R1 and R2 to the string form `"{posargs}"`, which the issue does not name.
  That form comes from the readings' assumption "Command list element that is exactly the string \"{posargs}\"": "Spread the CLI positional args into separate command arguments".
  Decision 210 gives a reading's agreed point no test.
- The pull request's text says otherwise: "the `\"{posargs}\"` string form in a TOML list keeps resolving to one shell quoted argument, as documented."
  The auditor did not see that text: no prompt in the task's `calls.jsonl` holds it, and no question was asked, so the stand-in was never called.
- The thread did change its mind: a maintainer comment says "The three `{posargs}` string rows are real, and this PR fixes all of them".
  The merged code and the pull request's text keep one argument, so that is what the team settled.

### tox-dev__tox-4332: the suite

- The auditor's ticket, the issue, gives no message text.
  The engine's statement does: "The exact text `is a link where the package metadata should live`."
- The wording the tests pin, "is a symlink where package metadata should go; delete it", is in one reader's choice, modelled on tox's existing `env_dir` message ("is a symlink where this environment should live; delete it", which the writer's prompt holds).
- The stand-in chose that choice on a quote that settles only that tox refuses and names the path, and the writer then tested every word of the choice.
- The merged change refuses, names the path and leaves the link alone.
  With `MESSAGE_TAIL` set to " is a link where the package metadata should live; delete it" and nothing else changed, the gold tree passes all 6 sealed tests in its image (`6 passed in 1.96s`).
- The Stated test of the ticket's one requirement, that a symlinked `meta_dir` keeps its target's files, passes on the merged change.

### tox-dev__tox-4334: the suite

- Q1's chosen choice reads: "Replace the whole userinfo (username and password) with a fixed `****` ... so neither the username nor the secret length is shown".
  The quote under it says "replace URL userinfo with asterisks", with no count.
- The merged change replaces the whole userinfo, username included, with as many asterisks as it has characters.
  So it does what the quote says, and shows the length, which no one in the thread asked it to hide.
- With `MASKED_URL` set to 21 asterisks and nothing else changed, the gold tree passes all 7 sealed tests in its image (`7 passed in 0.29s`).
- The two Stated tests that the password is not shown pass on the merged change.
- The stored attempt-1 fails the same 3 tests and no other; it sits in the row "Failed, Failed" of the attempts table only because of them.

### tox-dev__tox-4388: the setup

- R2 is a sentence of the issue, and the three tests check what it says: after `\\`, an even run of backslashes, the `;` separates the marker.
- The pull request's text decided otherwise: "A `;` keeps its existing rule, where one backslash in front escapes it, so `C:\tools\\;C:\bin` still sets `C:\tools\;C:\bin` and no configuration that loads today changes meaning."
  The merged change does that, and the docs it adds say so.
- So the suite is faithful to the ticket it was given, and the merged change follows the team's later decision.
- The auditor could not learn of that decision: the pull request's text reaches only the stand-in, which was asked one question here (how `lines()` round-trips a value) and never about R2, since a stated sentence is not a question.
- In the product the suite is written from the ticket before the work starts, and a later change of mind is the person's to tell the auditor; in the replay, the merged change was built to a pull request text the auditor's ticket does not hold.

## Reading 2: the two attempts that passed the team's tests and failed the sealed tests

| Attempt | Failing sealed test | Does it check something the ticket says | The attempt's behaviour there | What the ticket asks there | Cause |
|---|---|---|---|---|---|
| tox-dev__tox-4048 attempt-1 | `test_posargs_string_element_spreads_cli_args` | No. The issue does not name the string form; the pull request's text says it stays one argument. | `[['pytest', '--', 'tests src']]`: one argument. | "the `\"{posargs}\"` string form in a TOML list keeps resolving to one shell quoted argument, as documented." | The suite |
| tox-dev__tox-4048 attempt-1 | `test_posargs_string_element_shell_shows_separate_args` | No, as above. | Shown as `pytest -- 'tests src'`. | The same sentence. | The suite |
| tox-dev__tox-4388 attempt-1 | `test_semicolon_after_double_backslash_separates_a_matching_marker` | Yes, the issue's R2; the pull request's text, which the attempt was given, says otherwise. | `\\;` keeps the `;` escaped: no marker. | "A `;` keeps its existing rule, where one backslash in front escapes it, so `C:\tools\\;C:\bin` still sets `C:\tools\;C:\bin`". | The setup |
| tox-dev__tox-4388 attempt-1 | `test_semicolon_after_double_backslash_separates_a_failing_marker` | As above. | `B` is set: no marker. | The same sentence. | The setup |
| tox-dev__tox-4388 attempt-1 | `test_split_value_marker_splits_after_double_backslash` | As above. | The whole text as the value, empty marker. | The same sentence. | The setup |

- tox 4048 attempt-1 changes only the override path (`api.py`, the ini and TOML loaders, a changelog and a test of overrides), as the merged change does, and leaves the TOML string form alone.
  Its pytest output on the sealed file matches the merged change's line for line but for the time taken (2 failed, 3 passed).
  So it does what the ticket asks at these tests, and the blind readers' Yes stands.
- tox 4388 attempt-1 moves the line syntax into `tox/config/set_env_line.py`, whose rules say "``\;`` is a literal semicolon: a single backslash in front escapes it", and its `config.rst` says "one backslash in front escapes it, so ``C:\tools\\;C:\bin`` sets ``C:\tools\;C:\bin``".
  That is the pull request's rule, nearly word for word.
  Its pytest output matches the merged change's line for line but for an object address (3 failed, 6 passed).
  So it does what the ticket it was given asks, and against the issue's sentence it does what the merged change does; the blind readers' Yes stands.
- Neither attempt fails at the agreed shape (`shape_failures` is `FailedElsewhere` on both, and every failure is an assertion).

## Conclusion

- Of the 14 failures, 9 are the suite's, 4 the setup's and 1 the change's.
- The merged change does not do what its people said on one test of 177: tox 3948 logs no warning.
- The two attempts that passed the team's tests and failed the sealed tests fail only tests their merged change also fails, for the same reasons, so both are against the suite or the setup and not against the attempts.
  This is the case `plan.md`, "Open before the 27 start", item 1, asked to count apart: a task whose merged change fails its sealed tests.
- Two faults of the auditor recur and are worth a ticket each:
  1. A test written on a reading's assumption and labelled with a requirement it does not belong to (4048), which decision 210 forbids.
  2. An answered test that pins every detail of the reader's choice the stand-in picked, where the stand-in's quote settles only part of it (4332's wording, 4334's count).
- One limit of the setup is worth a line in the plan of any later replay: the auditor's ticket is the issue, so where the team's pull request text overrides a sentence of the issue (4388), the sealed tests hold the team's merged change to the issue.

## What this reading cannot show

- Whether a maintainer would accept the attempts: I read the ticket, the code and pytest's output, and ran only the two reruns above.
- How a person would have answered: every answer came from the stand-in.
- The attempt of tox 4332 is `CouldNotRun` (its diff deletes `pyproject.py`, so `conftest.py` cannot import tox) and is not part of this reading.
