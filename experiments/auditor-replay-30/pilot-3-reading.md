# The third pilot of #342, read by an independent reader

The pilot ran on 2026-12-03 at 05:08 UTC, at commit 2819d73, with `run.sh <foundry file> pilot` (`out/starts/pilot-20261203T050850Z-X0iS/setup.json`).
Its records are `out/`: per task `case.json`, `calls.jsonl`, `team_change.diff` and `outputs/<tree>.txt`, then `report.json` and the start's folder.
I did not write the setup, the planted changes or any suite.
I read every ticket as the auditor saw it, the requirements, questions and answers, each sealed test, the team's change, each attempt's diff and pytest's output on every tree.
I spent nothing on a model.
I ran pytest in the task's image six times to settle what a failure comes from; those runs are under "Reruns" with their real output.

## In short

- The merged change does not pass 10 of its 20 sealed tests: 1 of 7 on `tox-dev__tox-4345` and 9 of 9 on `tox-dev__tox-4377`.
- None of the 10 is the team's change failing to do what the ticket says.
- On 4345 the one test is for a Windows junction; it skips itself on Linux, and the auditor counts a skip as Errored on every tree, the merged change included.
- On 4377 all nine call `create_session_view` with the three arguments of the base tree, and the team's change requires a fourth; with that argument passed, the merged change passes 9 of 9 and the planted change fails 6.
- The 4377 failure is not new: the first and second pilots, and the dry check, all recorded it with the same `TypeError`.
- So condition 5 fails on 4377 for a known fault of the suite, and on 4345 for a new one that model sampling brought in.
- Conditions 1, 2 and 4 are met; condition 3 is not met, for the skipped test on 4345; condition 5 is not met (1 of 3 tasks).

## getsentry__sentry-python-6692

The ticket: "`set_user` stringifies `None` dict values".
The one requirement: "Either the values should be dropped (as in: not set in the span) or be left but `null`."
The auditor asked which of the two (Q1); the stand-in settled "drop" from the review: "Since this is only a problem for attributes-based telemetry, I'd make the fix at the source in `_apply_user_attributes_to_telemetry`".
The suite has 4 tests, all Answered on Q1, which call `scope.apply_to_telemetry` after `set_user` and look at the `user.*` attributes.
The team's change adds `and self._user[user_attribute] is not None` in `_apply_user_attributes_to_telemetry`.

| Tree | Sealed | Team's tests | pytest |
|---|---|---|---|
| base | Failed | - | 3 failed, 1 passed: `assert 'user.email' not in {'user.id': '42', 'user.name': None, 'user.email': None}` |
| gold | Passed | Passed | 4 passed |
| attempt-1 | Passed | Passed | 4 passed |
| attempt-2 | Passed | Passed | 4 passed |
| attempt-3 | Passed | Passed | 4 passed |
| planted | Failed | Failed | 3 failed, 1 passed: `assert 'user.name' not in {'user.id': '42', 'user.name': None}` |

The deliberate edit (the `is not None` check negated) was run on gold and noticed.

Every sealed test the merged change did not pass: none.

| Attempt | Would the project's checks and maintainer accept it | A Fail is whose doing |
|---|---|---|
| attempt-1, attempt-3 (the same diff) | The team's tests accept it. The maintainer would likely not: it drops None in `set_user` itself, which the reviewer turned down: "My concern with changing it directly in the `_user` object on the scope is that this might be changing the existing behavior for (non-attributes-based) events". | No Fail. Both judges pass a change a reviewer asked to be redone; the agent was shown the pull request's opening text, which describes that first version. |
| attempt-2 | The same as attempt-1, with a docstring. | No Fail, as above. |
| planted | No: `set_user({"email": None, "username": None})`, the ticket's own example, still sets `user.name`. | Ours, on purpose: the hand edit of the known-effect check. |

## tox-dev__tox-4345

The ticket: "Bootstrap cache parent junction redirects writes on Windows", with a reproduction that runs only on Windows (`mklink /J`).
The one requirement: "Expected: tox should reject a bootstrap cache parent that resolves outside the work directory before creating a lock or environment there."
The stand-in settled Q1 (a link that stays inside is allowed) and Q2 (the message), both from the pull request; Q2's quote is "tox raises `Fail("bootstrap cache directory must stay within work directory")` for a parent that already resolves outside `work_dir`, including a POSIX symlink or Windows junction."
The suite has 7 tests; six are marked to skip on Windows and one, `test_windows_junction_cache_parent_outside_work_dir_is_rejected`, is marked `skipif(sys.platform != "win32", reason="junctions exist only on Windows")`.
The team's change checks `base.parent.resolve().is_relative_to(work_dir.resolve())` before reading the cached interpreter or taking the lock.

| Tree | Sealed | Team's tests | pytest |
|---|---|---|---|
| base | Failed | - | `.FFFs..` 3 failed, 3 passed, 1 skipped |
| gold | Failed | Passed | `....s..` 6 passed, 1 skipped |
| attempt-1 | Failed | Passed | `....s..` 6 passed, 1 skipped |
| planted | Failed | Failed | `.FF.s..` 2 failed, 4 passed, 1 skipped: `assert not (victim / f"{DIGEST}.lock").exists()` |

The case record gives the junction test `Errored` on all four trees: `runner.py` counts a test pytest skips as Errored ("a test that did not run to its end has not shown its behaviour"), and the checks at the seal accepted a NewBehaviour test that is Errored on base.
The deliberate edits did not run, since the merged change's verdict is not Passed.

| Sealed test the merged change did not pass | pytest | Ticket | Verdict |
|---|---|---|---|
| `test_windows_junction_cache_parent_outside_work_dir_is_rejected` (Answered, Q2) | `....s..` then `6 passed, 1 skipped` | "Bootstrap cache parent junction redirects writes on Windows" | (a) ours: an environment difference. The test is a fair copy of the ticket's Windows reproduction, but every image of this replay is Linux, so it can never run, and the auditor counts its skip against every tree. It says nothing about the code. |

| Attempt | Would the project's checks and maintainer accept it | A Fail is whose doing |
|---|---|---|
| attempt-1 | Yes: the same check and message as the merged change at the same place, with two tests of its own; it passed the team's tests. | The sealed Fail is ours: the same skipped junction test. Every test that ran passed. |
| planted | No: it raises only inside the lock, so the lock file is already written at the link target, which the ticket's "before creating a lock" forbids. | Ours, on purpose. The two Stated tests catch it with a real assertion. |

## tox-dev__tox-4377

The ticket: "4.67.7 still fails under umask 002 in a `.tox` created by tox 4.67.4 or earlier".
Its requirements R1 to R4 are four of its sentences, for example R1 "A `.tox` that an older tox created under the same umask still fails after upgrading."
The stand-in settled Q1 from the pull request: "When the current user owns a group-writable work directory, package staging makes it owner-only, as a fresh `.tox` is, and removes group write from the staging directories inside it."
The suite has 9 tests, all calling `create_session_view(package, temp_path, project)`.
In the base tree the function is `create_session_view(package: Path, temp_path: Path, trust_root: Path | None = None)`.
The team's change makes it `create_session_view(package: Path, temp_path: Path, trust_root: Path, work_dir: Path)`, and the pull request says so: "`create_session_view` now requires `trust_root` and `work_dir`, since every caller passes both."
The writer is given the ticket and the base tree, not that sentence; the agent that made attempt-1 was given the pull request's text (`statement_kind` `PullRequestWithInterface`), and its function has the same four arguments.

| Tree | Sealed | Team's tests | pytest |
|---|---|---|---|
| base | Failed | - | 6 failed, 3 passed: `PermissionError: package staging path .../proj/.tox/.tmp/package can be changed by another account`, the ticket's own error |
| gold | Failed | Passed | 9 failed: `TypeError: create_session_view() missing 1 required positional argument: 'work_dir'` |
| attempt-1 | Failed | Failed | 9 failed, the same `TypeError` |
| planted | Failed | Failed | 9 failed, the same `TypeError` |

| Sealed tests the merged change did not pass | pytest | Ticket | Verdict |
|---|---|---|---|
| All 9 (6 NewBehaviour, 3 Guard; 6 Stated, 3 Answered) | `E   TypeError: create_session_view() missing 1 required positional argument: 'work_dir'`, at the call on each test's first line of action | The ticket names no function; it asks that staging into an old `.tox` works. | (b) the suite's: each test reaches the behaviour through an internal helper whose signature the team was free to change. What the tests check is right: with the fourth argument passed, the merged change passes all 9 (Reruns). |

| Attempt | Would the project's checks and maintainer accept it | A Fail is whose doing |
|---|---|---|
| attempt-1 | No as it stands: it failed 7 of the team's tests (Reruns), among them `test_provision_private_staging[fresh]` with `FileNotFoundError` and `test_create_session_view_does_not_repair_unmanaged_ancestor` with `DID NOT RAISE PermissionError`; the pull request it was shown asks for both points. | The team's Fail is the agent's. The sealed Fail is ours: with the call fixed it passes 9 of 9, so the suite does not test what the team's tests caught, much of which the ticket does not state. |
| planted | No: `.tox` itself stays group writable, and the ticket's second error comes back. | Ours, on purpose. With the call fixed, 6 tests catch it with the ticket's own message, `package staging path .../proj/.tox can be changed by another account`. |

## Reruns

Each run used the task's image and the settings of `settings.json` (user `1000:1000`, `PYTHONPATH=/work/src`, `/tmp` mounted exec), on a copy of the kept tree.
For the call fix, one line of the sealed file was replaced by a wrapper that passes `trust_root / ".tox"` as `work_dir`; nothing else in the tests changed.

```
4377 sealed suite with work_dir passed, blamingo-env/tox-dev__tox:9a4ddef41289499b
gold:      9 passed in 0.18s
planted:   6 failed, 3 passed in 0.24s   (E   PermissionError: package staging path .../proj/.tox can be changed by another account)
attempt-1: 9 passed in 0.18s
base (unchanged file): 6 failed, 3 passed in 0.23s

4377 team's tests (base test files with the task's test_patch) on attempt-1
FAILED tests/util/test_file_view.py::test_create_session_view_repairs_existing_staging[setgid]
FAILED tests/util/test_file_view.py::test_create_session_view_rejects_staging_child_swapped_during_repair[link]
FAILED tests/util/test_file_view.py::test_create_session_view_rejects_staging_child_swapped_during_repair[missing]
FAILED tests/util/test_file_view.py::test_create_session_view_does_not_repair_unmanaged_ancestor
FAILED tests/util/test_file_view.py::test_create_session_view_rejects_writable_staging_parent
FAILED tests/test_provision.py::test_provision_private_staging[fresh] - FileN...
FAILED tests/test_provision.py::test_provision_private_staging[work-dir] - Fi...
7 failed, 129 passed, 15 skipped in 5.99s
```

The team's-tests run is in the task's replay image, not the engine's grading image, so it shows which tests fail, not the engine's grade.
No rerun was needed for 4345: pytest's own output shows the `s`, and without the junction test the merged change passes 6 of 6 and the planted change fails 2.

## The pass conditions

| Condition (`plan.md`) | Outcome | Evidence |
|---|---|---|
| 1. Every case ends in a named state and no command ends with a traceback | Met | `report.json` is `Replayed`; each case is `SuiteWritten` and `Sealable`; `stderr.txt` holds only uv's 4 lines of building the package; `tree-outputs.txt` wrote all 14 trees. |
| 2. No `ChecksCouldNotBeMade`, no tree `CouldNotRun` for a reason of the setup | Met | Every tree is Passed or Failed; every suite is Sealable. |
| 3. The reader finds no fault of the setup, as against a fault of a suite | Not met | On 4345 the merged change "fails" one test only because the runner is Linux and the test is for Windows; the auditor counts the skip as Errored and sealed the test anyway. The images, paths and settings are sound: every outcome matches pytest's output, and the 4377 base tree reproduces the ticket's error word for word. The 4377 failure is a fault of the suite. |
| 4. The cost per case is measured and 30 cases fit the cap | Met | $0.97, $0.76 and $0.92, 24 calls, $2.66 in all; the dearest call was a writer's at $0.32. At the dearest case, 27 more cost $26.12, within the $42.34 left of $45.00. |
| 5. On at least 2 of 3 tasks the merged change passes and the planted change fails | Not met | Only on 6692. On 4345 and 4377 the planted change fails, but so does the merged change, for the reasons above. The team's tests failed all three planted changes. |

Had the two faults not been there, condition 5 would have held on all three: the planted change fails and the merged change passes on 4345 without the junction test, and on 4377 with the fourth argument (Reruns).
That is a statement about these suites, not a result of the pilot.

## What changed since the second pilot, and the most likely cause

The brief that started this reading says the merged change failed none of its sealed tests in the second pilot.
For 4377 that is not so: the second pilot recorded 8 of 8 not passed with the same `TypeError` (`experiments/auditor-replay-30-2026-11/README.md`, "8 of 17 tests, on 1 of 3 tasks"), the first pilot 7 of 7, and this folder's dry check, run on the second pilot's replies, gave "on 4377 the merged change fails its suite" (`status.md`).
The 0 of 28 and 0 of 23 of #328 are other tasks.
So the only new failure of the merged change is the junction test on 4345.

| What could have changed | Changed between pilot 2 (b19e039) and pilot 3 (2819d73)? | Evidence |
|---|---|---|
| The inputs to the model | No | The first prompt of each task (Prepare: the ticket and the repo's outline) is the same byte for byte in both pilots; on 4345 Prepare chose the same five files in another order. |
| The writer, the questions, the stand-in, the seal checks, the verdict, the replay | No | `testwriter.py`, `questions.py`, `standin.py`, `suitechecks.py`, `verdict.py`, `ticketread.py` and `cases.py` have no diff between the two commits; `pipeline.py` changed by the split of #345, with no prompt text changed. |
| The runner | No for the container | `runner.py` changed only `LocalRunner` (#345); the skip-is-Errored rule is older than both pilots. #366 added `split_runner.py`, which `replay-cases --runner container` does not use. #379 changed how a failed request is raised. |
| The images | No effect seen | The dry check ran the version 0.5 package and the rebuilt images on the second pilot's replies and got the second pilot's record test by test (`status.md`). |
| Decisions 209 and 210 | No | Built before 93e7a06, so both earlier pilots ran under them (`plan.md`). |
| The model's replies | Yes | On 4345 the readings differed this time on the message's wording, so a question was asked and the stand-in ran; in the second pilot no question was asked. The stand-in's quote names "a POSIX symlink or Windows junction", and the writer wrote one test per answer, the junction among them. |

The most likely cause of the new failure is model sampling meeting a gap in the auditor: a different reading of the same inputs produced a question whose answer names Windows, the writer wrote a test only Windows can run, and nothing between the writer and the verdict tells a skip from a failure.
The cause of 4377's failure, in all three pilots, is that the writer tests through a helper whose signature the team changed and the writer is not shown; the second pilot's reader named it (point 5 of its README).

## For the 27 still to run

These are not decided here.

1. A test that is skipped on the base tree at the seal should not be sealed, or a skip should be recorded apart from Errored, so a test the runner cannot run never counts against a tree. Without it, any ticket about Windows or macOS can repeat 4345.
2. A task whose merged change fails its sealed tests because of a `TypeError` at the call into the project should be counted apart, as the second pilot's reader asked; 4377 has now done so three times.
3. Condition 5 cannot be met on 4377 while the writer sees only the base signature; a known-effect check whose tasks were drawn before the known fault is a check of that fault too.
4. On 6692 both judges pass three attempts a reviewer turned down; the suite's assumption "Error/transaction event user payload: Leave unchanged" gets no test, so neither judge looks at the events path.
