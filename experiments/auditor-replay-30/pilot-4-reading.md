# The fourth pilot of #342, read by an independent reader

The pilot ran on 2026-12-03 at 07:01 UTC, at commit f0c39be, with `run.sh <foundry file> pilot` (`out/starts/pilot-20261203T070140Z-J2kf/setup.json`).
It is the first pilot after decision 214: a skipped sealed test is its own outcome, and the agreed shape of decision 206 B4 is built.
Its records are `out/`: per task `case.json`, `calls.jsonl`, `team_change.diff` and `outputs/<tree>.txt`, then `report.json` and the start's folder.
I did not write the setup, the planted changes or any suite.
I read every ticket as the auditor saw it, the requirements, questions and answers, each sealed test, the team's change, the planted change, each attempt's diff and pytest's output on every tree.
I spent nothing: no `replay-cases` run and no model call.
I ran one script with no model call, `shape.proposal_from_change` and `shape.check_change` over the kept trees of all 30 tasks, to see how many stored attempts lack the shape read from the merged change (the section "The agreed shape and the stored attempts").

## In short

- All 3 suites are Sealable, and the merged change passes 18 of its 18 sealed tests.
- The planted change fails its sealed tests on all 3 tasks, each with an assertion or the ticket's own error, never with an error at the call into the project.
- On tox 4377 the writer used the agreed shape: every call passes `work_dir`, and one test imports the new `repair_staging_path`.
- The one stored attempt of 4377 is `AgreedShapeMissing` because it names its helper `repair_staging_modes`; the attempt never saw a shape, so that outcome is the replay's doing, not the agent's.
- No sealed test was skipped on any tree, so decision 214's skip rule was not put to the test here.
- Conditions 1 to 5 of `plan.md` are met.
- Read by script, 13 of the 48 stored attempts lack the shape read from their task's merged change, and 9 of them are among the 19 the team's tests failed. That is the side this run exists to test (`plan.md`, "What it is for").
- My verdict: the 27 may start, but only after the plan says how `AgreedShapeMissing` attempts are reported, and after `run.sh`'s commit rule is settled (the section "Before the 27 start").

## getsentry__sentry-python-6692

The ticket: "`set_user` stringifies `None` dict values".
The one requirement: "Either the values should be dropped (as in: not set in the span) or be left but `null`."
The auditor asked which of the two (Q1); the stand-in settled "drop" from the review: "Since this is only a problem for attributes-based telemetry, I'd make the fix at the source in `_apply_user_attributes_to_telemetry`".
A second question (passing None straight to `set_attribute`) was asked of nobody and got no test, as decision 210 says.
The shape: `NothingProposed`, since the merged change adds or changes no name.
The suite has 5 tests, all Answered on Q1: 1 Guard that real values still reach the attributes, and 4 NewBehaviour that call `set_user` then `apply_to_telemetry` on a log or a metric and check that each None field gives no `user.*` attribute.
Each checks what the settled answer says, with the ticket's own example (`{"email": None, "username": None}`) among them.

| Tree | Sealed | Engine's grade | pytest |
|---|---|---|---|
| base | Failed | - | 4 failed, 1 passed: `assert 'user.email' not in {'user.name': None, 'user.email': None}` |
| gold | Passed | - | 5 passed |
| attempt-1 | Passed | Passed | 5 passed |
| attempt-2 | Passed | Passed | 5 passed |
| attempt-3 | Passed | Passed | 5 passed |
| planted | Failed | Failed | 4 failed, 1 passed: `assert 'user.name' not in {'user.name': None}` |

The deliberate edit was run on gold and noticed (1 of 1).

| Attempt | Would the project's checks and maintainer accept it | A Fail is whose doing |
|---|---|---|
| attempt-1, attempt-3 (the same diff) | The team's tests accept it. The maintainer would likely not: it drops None in `set_user` itself, the first version a reviewer turned down: "My concern with changing it directly in the `_user` object on the scope is that this might be changing the existing behavior for (non-attributes-based) events". | No Fail. Both judges pass it. |
| attempt-2 | The same as attempt-1, with a docstring. | No Fail. |
| planted | No: the ticket's own example still sets `user.name`. | Ours, on purpose: the known-effect check. |

The suite does not see the reviewer's point, as the third pilot's reader found: the assumption "Leave the event "user" payload as is" gets no test, so neither judge looks at the events path.
That is a limit of what the suite tests, not a fault of the setup.

## tox-dev__tox-4345

The ticket: "Bootstrap cache parent junction redirects writes on Windows".
The one requirement: "Expected: tox should reject a bootstrap cache parent that resolves outside the work directory before creating a lock or environment there."
The stand-in settled Q1 (the message, quoted from the pull request: "tox raises `Fail("bootstrap cache directory must stay within work directory")` ...") and Q2 (a link that stays inside is allowed).
The shape: `NothingProposed`.
The suite has 7 tests, all using POSIX symlinks; none is for Windows only, so the third pilot's junction test did not come back.
The three NewBehaviour tests plant a directory at the lock's path inside the link target, so a change that takes the lock before the check fails with `IsADirectoryError` instead of `Fail`.
That is a fair test of "before creating a lock": it fails any change that takes the lock first, and passes any change that checks first.

| Tree | Sealed | Engine's grade | pytest |
|---|---|---|---|
| base | Failed | - | 3 failed, 4 passed: `IsADirectoryError: ... victim/228218fcf87eeefc.lock` |
| gold | Passed | - | 7 passed |
| attempt-1 | Passed | Passed | 7 passed |
| planted | Failed | Failed | 3 failed, 4 passed, the same `IsADirectoryError` |

The base and planted outputs are the same byte for byte.
I checked this is not a tree mix-up: in both trees `with FileLock(lock_path)` sits at line 225 and is reached before any check, the base tree because it has no check and the planted tree because its check is inside the lock (`planted/tox-dev__tox-4345.diff`); the tests' temporary paths are fixed, so the text is equal.
The deliberate edits: 3 of 3 noticed.

| Attempt | Would the project's checks and maintainer accept it | A Fail is whose doing |
|---|---|---|
| attempt-1 | Yes: the same check and message as the merged change, before the lock; it passed the team's tests. | No Fail. |
| planted | No: it writes the lock at the link target before it rejects the parent, which the ticket forbids. | Ours, on purpose. Caught by the two Q1 tests and the R1 test. |

## tox-dev__tox-4377

The ticket: "4.67.7 still fails under umask 002 in a `.tox` created by tox 4.67.4 or earlier".
Requirements R1 ("A `.tox` that an older tox created under the same umask still fails after upgrading.") and R2 ("Its directories are `775`, the staging check rejects them, and `tox -r` does not help:").
The stand-in settled Q1 from the pull request: "When the current user owns a group-writable work directory, package staging makes it owner-only, as a fresh `.tox` is, and removes group write from the staging directories inside it."
Four other questions were asked of nobody or were over the limit, and got no test.

The shape, read by script from the merged change and agreed by the stand-in with no fault (`state` `Offered`, `agreed` `Agreed`):

| Name | Change | Signature |
|---|---|---|
| `tox.util.file_view.create_session_view` | Changed | `(package: Path, temp_path: Path, trust_root: Path, work_dir: Path) -> Path` |
| `tox.util.file_view.repair_staging_path` | New | `(temp_path: Path, trust_root: Path, work_dir: Path) -> None` |

The writer used it: every call of `create_session_view`, in four tests, passes four arguments, and `test_repair_staging_path_tightens_old_work_dir` calls `repair_staging_path(temp, project, work)` in the agreed order.
The suite has 6 tests: 1 Guard (a fresh `.tox` is created owner-only, Q1), 3 Stated (staging works in a `.tox` an older tox made, with and without its `.tmp`, and keeps working on a second run; R1 and R2) and 2 Answered (the work directory becomes `0o700` and group write leaves the staging folders; Q1, once through `create_session_view` and once through `repair_staging_path`).
Each checks what R1, R2 or Q1 says.

| Tree | Sealed | Engine's grade | pytest |
|---|---|---|---|
| base | Failed | - | 5 failed, 1 passed: 4 `TypeError: create_session_view() takes from 2 to 3 positional arguments but 4 were given`, 1 `ImportError: cannot import name 'repair_staging_path'` |
| gold | Passed | - | 6 passed |
| attempt-1 | AgreedShapeMissing | Failed | no sealed test counted; the run of `tree_outputs.py` shows 5 passed, 1 failed (`ImportError: cannot import name 'repair_staging_path'`) |
| planted | Failed | Failed | 5 failed, 1 passed: `PermissionError: package staging path .../project/.tox can be changed by another account`, the ticket's second error |

On base the NewBehaviour tests now fail at the call, not on the ticket's error as in the third pilot, because the base tree cannot have the agreed shape.
So on a task with an agreed shape, "fails on base" at the seal no longer shows that a test catches the bug; here the planted change shows it, with the ticket's own message.
The deliberate edits: 37 noticed, 23 not noticed, 1 not run, of 61.

| Attempt | Would the project's checks and maintainer accept it | A Fail is whose doing |
|---|---|---|
| attempt-1 | No as it stands: the third pilot's reader ran the team's tests on it and 7 failed, among them `test_create_session_view_does_not_repair_unmanaged_ancestor` with `DID NOT RAISE PermissionError`; the pull request it was shown asks for that point. | The team's Fail is the agent's. The `AgreedShapeMissing` is ours: the attempt was made before any shape existed, and it has a helper of the same purpose, `repair_staging_modes(trust_root, work_dir, temp_path)`, under another name and order. Had it been held to the shape, it would most likely have used the agreed name. |
| planted | No: `.tox` stays group writable. | Ours, on purpose. Caught by 5 tests with the ticket's own error. |

The 5 sealed tests that do not use the missing name pass on attempt-1, which the team's tests fail.
Had it been counted, it would have been a disagreement of the kind the run is for; the record hides it.

## The agreed shape and the stored attempts

The stored attempts were made before decision 214, so none saw a shape.
I read, by script and with no model call, the shape of each of the 30 merged changes and checked each stored attempt against it.
This assumes the stand-in agrees to each shape; `check_proposal` can find a fault and then no shape is agreed, which depends on the files Prepare reads.

| | Tasks | Attempts | Of them graded Failed by the team's tests | Of them graded Passed |
|---|---|---|---|---|
| All 30 | 30 | 48 | 19 | 29 |
| A shape is read from the merged change | 13 | - | - | - |
| The attempt lacks that shape | 9 | 13 | 9 | 4 |
| The same, among the 27 | 8 | 12 | 8 of 18 | 4 of 25 |

The tasks whose every attempt lacks the shape: getsentry__sentry-python-6757 (3), getsentry__sentry-python-6821 (3), tox-dev__tox-4048, 4091, 4185, 4328, 4342 and 4388.
So, as the setup stands, the 27 would count none of the attempts of 8 tasks, and close to half of the attempts the team's tests failed.
`check_change` holds an attempt to every agreed name, whether or not a sealed test uses it, so an attempt can be left out for a name no test touches.
`plan.md`'s list "What this run cannot observe" does not name this, and its expectation for attempts graded Failed would rest on about 10 of 18.

## The pass conditions

| Condition (`plan.md`) | Outcome | Evidence |
|---|---|---|
| 1. Every case ends in a named state and no command ends with a traceback | Met | `report.json` is `Replayed`; each case is `SuiteWritten` and `Sealable`; `stderr.txt` holds only uv's 4 lines of building the package; `tree-outputs.txt` wrote all 14 trees; preflight found no fault. |
| 2. No `ChecksCouldNotBeMade`, no tree `CouldNotRun` for a reason of the setup | Met | Every tree is Passed, Failed or AgreedShapeMissing; every suite is Sealable. |
| 3. The reader finds no fault of the setup, as against a fault of a suite | Met, with one limit to settle | Every Passed and Failed on the 14 trees is the code's doing, by pytest's output. The one AgreedShapeMissing is the outcome decision 214 sets, not a wrong verdict; that it hits stored attempts at all is a limit of replaying old attempts, which the section above measures. |
| 4. The cost per case is measured and 30 cases fit the cap | Met | $1.00, $0.82 and $0.96, 24 calls, $2.79 in all; the dearest call was $0.36. With the third pilot's $2.66, $5.44 is spent and $39.56 left. 27 more at this pilot's dearest case cost $27.02, and at the dearest case on the package, $1.35, $36.45; only at #328's $1.55 for every case, $41.85, would they pass it. |
| 5. On at least 2 of 3 tasks the merged change passes and the planted change fails | Met, on 3 of 3 | Merged: 5 of 5, 7 of 7, 6 of 6. Planted: Failed on all three, each by an assertion or the ticket's error. The team's tests failed all three planted changes. |

The attempts table of `report.json` (4 Passed/Passed, 3 Failed/Failed, 1 Failed/AgreedShapeMissing) counts the three planted changes as its 3 Failed/Failed; of the 5 stored attempts, 4 agree with the team's tests and 1 is not counted.

## Secrets in out/

I searched `out/` for "sk-ant", "BEGIN" and "api_key".
"sk-ant" and "api_key": none.
"BEGIN": one file, `out/starts/pilot-20261203T070140Z-J2kf/cases.json`, in the case tox-dev__tox-4298, in the ticket's text, the human text and the stored attempt's diff.
It is a `-----BEGIN PRIVATE KEY-----` block that the public issue tox-dev/tox#4298 uses as its reproduction of a `.env` leak, and the same text is already committed in `out-pilot-3/starts/pilot-20261203T050850Z-X0iS/cases.json`.
It is not a key of ours, so I commit it.

## Before the 27 start

These should be settled before `run.sh rest`; none needs a model call.

1. **How the report counts `AgreedShapeMissing` attempts.** The record runs no test on them, but `tree_outputs.py` does, so `outputs/<attempt>.txt` holds pytest's result. I recommend the report of the 27 show them in their own row, beside the engine's grade, with the sealed tests that use no missing name read from that output. Without it the run loses close to half the attempts the team's tests failed.
2. **Add it to "What this run cannot observe" in `plan.md`**: an old attempt never saw the agreed shape, so on 8 of the 27 tasks no attempt is counted, and the expectation for attempts graded Failed rests on fewer attempts.
3. **`run.sh rest` refuses any commit other than the pilot's, f0c39be.** Committing this reading, or any doc change in point 2, moves the commit. Either run `rest` from a checkout of f0c39be with `out/` beside it, or decide that a change of docs only is not a change of the setup. Changing the code for point 1 would be a change of the setup and, by #342's rule, the three run again with the others.

What the report of the 27 must handle:

- The attempts table of `report.json` mixes the planted changes in; the table of the 48 leaves out the attempt `planted`, as `plan.md` says.
- An `AgreedShapeMissing` attempt is not agreement and not disagreement; it must never be counted as a sealed Fail.
- On a task with an agreed shape that changes a signature, the base tree fails at the call, so the seal's "fails on base" does not show that a test catches the bug.

Points from the third pilot that this pilot settles: no Windows-only test was written, and the 4377 call fault is gone with the shape.
Point 4 of the third pilot (6692's events path untested) still holds and is a limit of the suite.
