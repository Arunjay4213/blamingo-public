# The split runner cannot reliably see a call the change makes from a thread of its own (issue #607)

Issue #607 asks whether round 2's two failed behaviours (`experiments/round2-2026-12-09`, pull request #603) come from the split runner and not from the change.
This experiment answers with fixtures run under the real split runner and the container runner on a Linux VM, with no model call.

## Answer

| Question | Answer |
|---|---|
| Can a sealed test see a call that the change's code makes after its function returned, from a thread or a queue worker it started? | Under the container runner, yes, when the test waits for it. Under the split runner before the fix of issue #611, not reliably: never when the test waits by sleeping or by polling only its own objects, and only some of the time when it waits inside calls to the code. After that fix, yes, in every run (see "After the fix"). |
| Why | Two faults of the wire between judge and subject, both read in `auditor/src/blamingo_auditor/proxy.py` and `subject.py` and seen in the runs below. |
| Is it a limit Blamingo must state and handle? | Yes. It is a fault of the runner, not of the change: a correct change that posts from a worker fails the team's tests under the split runner and passes them under the container runner. Follow-up issues #611 and #612. |
| Does it explain round 2? | Probably, about 80% sure. See "Round 2". |

### The two faults

1. **The judge reads the subject only while a request is pending.**
   `Connection._exchange` reads the subject's output only while it waits for the answer to a request.
   A `Callback` the subject sends at any other time waits unread in the pipe until the sealed test's next request to the code, or until `Connection.end`, after the test has ended.
   So a test that sleeps, or polls a list of its own, never sees the call, however long it waits.
   The subject does not stop: its threads keep running, and the call is answered late, after the test ended.
2. **In the subject, any thread that waits reads the judge's messages.**
   The serving loop (`subject.serve`) and a thread of the change that waits for the answer to its callback (`_Server.call_back`) both read the same standard input, and each takes whatever line comes next.
   The wire assumes one conversation at a time, each answer for the latest request still pending (the docstring of `subject.py`), which a second thread breaks.
   - When the serving loop takes the judge's answer to the thread's callback, it treats it as the end of the wire and the subject exits: the test is `Errored` (`BreakReason.Exited` or `ClosedOutput` in the runs below).
   - When the thread takes a request of the judge, it serves it on the worker's thread: the test's `running.join()` ran on the worker thread itself and raised `RuntimeError: cannot join current thread`.

A third thing seen, which is not a fault: a sealed test cannot pass an object of its own, such as a `FakeGitHub` instance, to the code (`TypeError: A FakeGitHub cannot cross to the subject`); only a function crosses, as the writer's `SPLIT_RULE` already says.

## Fixtures

All files are in this folder; `run_fixture.py` runs them.

| Fixture | Change | Sealed tests |
|---|---|---|
| `plain` | `plain/notify.py`: `post_now` calls the function it is given; `post_later` starts a thread that calls it 0.2 s later; `Worker` takes a job, returns, and a thread of its own drains the queue and calls `github.post_comment` | `plain/sealed_async.py`, 8 tests: with no wait, with a 3 s poll of the test's own list, with a poll that also calls the code (`notify.ping`) between checks, and waiting inside a call (`worker.wait_until_idle()`) |
| `pr603` | Pull request #603's head `616414a`, the whole repo, with the vault target's import paths `server/src`, `connector/src`, `auditor/src` and its image | `pr603/sealed_worker.py`, 3 tests: the server's real `Worker` started with `GitHub.post_comment` replaced by a function of the test, a `ReRunComment` job queued with `relay.queue_re_run_comment`, then a 5 s poll of the test's own list, a poll that reads the jobs between checks as the team's own `test_ignored_re_run.py` does, or a 5 s sleep and then `stop.set()` and `running.join()` |
| `fromimport` | `fromimport/pkg`: `a` imports `b` | `fromimport/sealed_fromimport.py`: `from pkg import a, b`, then `b` used first in one test and after `a` in another |

The split runner is `SplitRunner(docker_transport(image, "/usr/local/bin/python"), import_paths=...)`, the judge in namespaces of its own (`OwnNamespaces`), as the vault runs it.
The container runner is `ContainerRunner(image, "/usr/local/bin/python", uid:gid, PYTHONPATH)`.
The image is `blamingo-target/arunjay4213__blamingo:334ec98e0321978a00da3f014515924f`, the one the vault's judge used for round 2.

To run, from the top of the repo, with `~/blamingo-607-scratch/pr603` a checkout of `616414aa00baeea34b15b25078181c2f6f17cba3`:

```
uv run --project auditor python experiments/split-async-2026-12-09/run_fixture.py plain ~/blamingo-607-scratch
uv run --project auditor python experiments/split-async-2026-12-09/run_fixture.py pr603 ~/blamingo-607-scratch ~/blamingo-607-scratch/pr603
uv run --project auditor python experiments/split-async-2026-12-09/run_fixture.py fromimport ~/blamingo-607-scratch
```

## Output

Run on a Linux VM on 2026-12-09.

### `plain`, once under each runner

```
== split runner: Completed, cause Ran, 15.7 s
   Passed   test_a_call_made_before_the_function_returns_is_seen
   Failed   test_a_thread_that_calls_after_return_with_a_poll_of_the_tests_own_fake
   Passed   test_a_thread_that_calls_after_return_with_a_poll_that_also_asks_the_code
   Failed   test_a_thread_that_calls_after_return_with_no_wait
   Failed   test_a_worker_given_the_fake_object_itself
   Failed   test_a_worker_with_post_comment_replaced_and_a_poll_of_the_tests_own_list
   Passed   test_a_worker_with_post_comment_replaced_and_a_poll_that_also_asks_the_code
   Passed   test_a_worker_with_post_comment_replaced_and_the_test_waiting_inside_a_call
== container runner: Completed, cause Ran, 2.1 s
   Passed   test_a_call_made_before_the_function_returns_is_seen
   Passed   test_a_thread_that_calls_after_return_with_a_poll_of_the_tests_own_fake
   Passed   test_a_thread_that_calls_after_return_with_a_poll_that_also_asks_the_code
   Failed   test_a_thread_that_calls_after_return_with_no_wait
   Passed   test_a_worker_given_the_fake_object_itself
   Passed   test_a_worker_with_post_comment_replaced_and_a_poll_of_the_tests_own_list
   Passed   test_a_worker_with_post_comment_replaced_and_a_poll_that_also_asks_the_code
   Passed   test_a_worker_with_post_comment_replaced_and_the_test_waiting_inside_a_call
```

The test with no wait fails under both runners: it is a race in the test, which no runner can fix.

### `plain`, 5 times under the split runner

| Test | Passed | Failed | Errored |
|---|---|---|---|
| a call made before the function returns | 5 | 0 | 0 |
| a thread, no wait | 0 | 5 | 0 |
| a thread, poll of the test's own fake | 0 | 5 | 0 |
| a thread, poll that also asks the code | 5 | 0 | 0 |
| a worker given the fake object itself | 0 | 5 (`TypeError`, the object cannot cross) | 0 |
| a worker, `post_comment` replaced, poll of the test's own list | 0 | 3 | 2 |
| a worker, `post_comment` replaced, poll that also asks the code | 3 | 0 | 2 |
| a worker, `post_comment` replaced, the test waiting inside a call | 5 | 0 | 0 |

The test waiting inside a call always passed because the worker's callback came while the serving thread was busy in that call and not reading, so only the worker read the answer.

### `pr603`, the real worker of pull request #603

Once under each runner:

```
== split runner: Completed, cause Ran, 27.7 s
   Failed   test_the_comment_after_a_sleep_and_then_the_test_stops_and_joins_the_worker
   Failed   test_the_comment_with_a_poll_of_the_tests_own_list
   Passed   test_the_comment_with_a_poll_that_reads_the_jobs_as_the_teams_own_test_does
== container runner: Completed, cause Ran, 10.9 s
   Passed   test_the_comment_after_a_sleep_and_then_the_test_stops_and_joins_the_worker
   Passed   test_the_comment_with_a_poll_of_the_tests_own_list
   Passed   test_the_comment_with_a_poll_that_reads_the_jobs_as_the_teams_own_test_does
```

5 times under the split runner:

| Test | Passed | Failed | Errored |
|---|---|---|---|
| a 5 s poll of the test's own list | 0 | 4 | 1 |
| a poll that reads the jobs between checks | 2 | 0 | 3 |
| a 5 s sleep, then stop and join the worker | 1 | 1 (`RuntimeError: cannot join current thread`) | 3 |

The breaks of the `Errored` tests were `BreakReason.Exited` (3) and `BreakReason.ClosedOutput` (3).

3 more times under each runner (two of the split runs took 85.5 s and 83.2 s, so some requests reached the 60 s limit of one request):

| Test | Split: Passed | Failed | Errored | Container: Passed |
|---|---|---|---|---|
| a 5 s poll of the test's own list | 0 | 0 | 3 | 3 |
| a poll that reads the jobs between checks | 1 | 0 | 2 | 3 |
| a 5 s sleep, then stop and join the worker | 0 | 0 | 3 | 3 |

In all 9 split runs: the poll of the test's own list passed 0 times, the poll that reads the jobs 4 times, the sleep and join once.
In all 4 container runs every test passed.

### `fromimport`

```
== split runner: Completed, cause Ran, 3.8 s
   Passed   test_the_submodule_used_after_one_that_imports_it
   Failed   test_the_submodule_used_first
== container runner: Completed, cause Ran, 2.4 s
   Passed   test_the_submodule_used_after_one_that_imports_it
   Passed   test_the_submodule_used_first
```

The failure is `AttributeError: module 'pkg' has no attribute 'b'`.
During collection `b` was already imported in the collection subject (by `a`), so the judge keeps it as the attribute `b` of `pkg` and fetches it again by attribute in each test's fresh subject, where nothing has imported it yet.
Python itself imports `pkg.b` when the attribute is missing.
The `pr603` fixture met this first with `from blamingo_server import config, github, relay, store, worker`, so it uses `import blamingo_server.store as store` instead.
It is a separate fault of the split runner, issue #612.

## After the fix (issue #611)

The fix gives each side of the wire one reader that hands every message to the thread it is for, and the judge runs a call from the change's own thread on a thread of its own while the test runs, sleeps or polls (`auditor/README.md`, "The wire").
Both fixtures were run on a Linux VM on 2026-12-09 with `REPEAT`, the same commands as above, from two trees: `main` at `50006ea` (before) and branch `611-split-threads` (after), with the same image and PR #603's head `616414a`.
Before: 4 runs under each runner. After: 5 runs under each runner.

### `plain`

Passed out of the runs, per runner.

| Test | Split before | Split after | Container before | Container after |
|---|---|---|---|---|
| a call made before the function returns | 4 of 4 | 5 of 5 | 4 of 4 | 5 of 5 |
| a thread, poll of the test's own fake | 0 of 4 | 5 of 5 | 4 of 4 | 5 of 5 |
| a thread, poll that also asks the code | 4 of 4 | 5 of 5 | 4 of 4 | 5 of 5 |
| a worker, `post_comment` replaced, poll of the test's own list | 0 of 4 | 5 of 5 | 4 of 4 | 5 of 5 |
| a worker, `post_comment` replaced, poll that also asks the code | 3 of 4 (1 `Errored`) | 5 of 5 | 4 of 4 | 5 of 5 |
| a worker, `post_comment` replaced, the test waiting inside a call | 4 of 4 | 5 of 5 | 4 of 4 | 5 of 5 |
| a thread, no wait | 0 of 4 | 0 of 5 | 0 of 4 | 0 of 5 |
| a worker given the fake object itself | 0 of 4 | 0 of 5 | 4 of 4 | 5 of 5 |

The last two rows are not ways of waiting.
The test with no wait is a race in the test, which fails under both runners.
The fake object cannot cross to the subject under the split runner, by design: only a function of the test crosses (`TypeError: A FakeGitHub cannot cross to the subject`), as the writer's `SPLIT_RULE` says.
A split run took 11.2 to 11.6 s before and 5.1 to 5.2 s after; a container run 2.1 to 2.4 s both times.

### `pr603`, the real worker of pull request #603

| Test | Split before | Split after | Container before | Container after |
|---|---|---|---|---|
| a 5 s poll of the test's own list | 0 of 4 (1 `Failed`, 3 `Errored`) | 5 of 5 | 4 of 4 | 5 of 5 |
| a poll that reads the jobs between checks | 1 of 4 (2 `Failed`, 1 `Errored`) | 5 of 5 | 4 of 4 | 5 of 5 |
| a 5 s sleep, then stop and join the worker | 1 of 4 (3 `Errored`) | 5 of 5 | 4 of 4 | 5 of 5 |

A split run took 16.1 to 78.9 s before (two runs reached the 60 s limit of one request) and 11.3 to 11.5 s after; a container run 7.5 to 8.3 s both times.
With the 9 split runs of 2026-12-09 above, the split runner had passed these tests in 0 of 13, 5 of 13 and 2 of 13 runs on the code before the fix.

### What still is not served

More than `proxy.MAX_OPEN_CALLBACKS` (16) calls from the change's own threads open at once end that test with no outcome, and the run `CouldNotRun` `CallbacksBeyondLimit`, posted as could not judge (`auditor/tests/test_split_threads.py`).

## Round 2

How sure this explains round 2's two failed behaviours: about 80%.

For it:

- In pull request #603 a comment is posted only by `Worker._re_run_comment`, run by a thread the `Worker` starts (its new `comments` thread or a worker thread).
  The shape was not agreed, so the sealed tests could use only names of the base code, and the base code has no function that gives the comment's text.
  So any sealed test of the comment's words had to start the worker's threads and wait for `GitHub.post_comment`, the shape these fixtures run.
- On that shape the split runner never passed a test that waited by polling its own list (0 of 9 runs), passed the other two ways of waiting in 5 of 18, and the container runner passed every test in all 4 runs.
- The two behaviours that failed are the two about the comment's words; the other two behaviours (R1, and the check left as it is) can be tested by what does not happen, which passes either way.
- The same 2 behaviours failed on both heads.
  A test that waits without asking the code fails every time, which fits best; a test that asks the code between checks passed 4 of 9 runs here, so both such tests failing on both heads would happen about 1 time in 10.

Against, or not known:

- Nobody has read the sealed suite, so it is not known how its tests wait, nor that they observe the comment through `post_comment` at all.
- A sealed test could also fail #603 for the change's own reasons, for example a setup in which #603 queues no comment (a head with no judge run and no notice check).
- The from-import fault above could also fail a test, though the two behaviours that passed show that the suite's imports worked at least for them.

The decisive check costs no model call: judge #603's head `616414a` again with the same sealed suite under the container runner, from the vault (a run of `job-judge --runner container`).
If the two behaviours pass there, the split runner is the cause.
It needs a vault run, which only someone with the vault's secrets can start, so it is not run here.

## What Blamingo should do

Filed as issue #611 (the first three rows) and issue #612 (the last):

| What | Why |
|---|---|
| Make the wire carry calls from other threads: the judge answers a `Callback` whenever it comes, on a thread of the judge, and the subject has one reader that sends each answer to the thread that waits for it and each request of the judge to the serving thread. | A correct change that does work on a worker cannot pass under the split runner today. This touches the wire in both processes, so it needs its own issue and review; it is not a small fix. |
| Until then, name it: a subject that calls the judge from a thread other than the one serving the judge's request makes the test end as a named cause the server posts as "could not judge", not as `Failed`. | The coding agent and the person are now told the change failed when the setup could not see the work. A wrong change could use it only to turn a `Failed` into "could not judge", never into a pass. |
| Tell the writer, in `testwriter.SPLIT_RULE`: when the code does the work on a thread or queue it starts, make the test drive that work inside one of its calls to the code (call the code's own function that runs or waits for the job), never wait by sleeping or by polling the test's own objects. | Even after the fix, a test that waits inside a call is the steady way. Under the split runner today it passed 5 of 5 in `plain`. |
| The from-import fault: a submodule a sealed test takes with `from pkg import sub` must be imported again in each test's subject when its package lacks the attribute, as Python does. | It fails a correct change's test depending on which module the test touches first. |

## What this cannot show

- The fixtures are written to the shape of #603, not read from the sealed suite.
- The counts are of 5 runs on a Linux VM; the timing of threads on GitHub's runner differs, so the shares of `Passed` and `Errored` there may differ.
- No run under `local_transport`; the wire's code is the same there.
