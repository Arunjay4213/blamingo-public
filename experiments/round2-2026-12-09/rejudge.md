# Pull request #603 judged again, and where its comment goes, 2026-12-09

## The re-judge

| Item | Value |
|---|---|
| Why | To rule out the split runner, fixed by #611 (PR #623) |
| Started | Re-run on the `Blamingo` check of head `616414aa00baeea34b15b25078181c2f6f17cba3`, 18:55 UTC |
| Vault | at `615fc0d` |
| Verdict | `Failed`, the same 2 of 4 behaviours as attempts 1 and 2 |
| Check `Blamingo`, read back from GitHub | `failure`, "Failed: 2 behaviours failed", 18:56:32 to 18:56:33 UTC; attempts used 3, left 2 |

So the split runner was not the cause.
No one can read the sealed suite, so the next guess was tested at $0, without the vault, below.

## The probe

`probe_603.py` in this folder drives the two cases of the failed behaviours through the server's own harness at `616414a`: the real `blamingo-server serve` process with its worker threads, the fake GitHub of `server/tests/fake_github.py`, and the stub vault results the server's tests use.
Each case runs twice: once with the server running as it does live, and once with the server stopped and `webhook.receive` called in the test's process on the server's own database, which is what a test does that calls the webhook handler and runs no worker.
A third pair presses on a head that the connector's `.../changes` judged, never seen in a `pull_request` delivery, with the repo's own fixture `tests/fixtures/check_run.rerequested.json`, whose `check_run.pull_requests` is `[]`.

Run it with `cp probe_603.py <worktree of 616414a>/server/tests/test_probe_round2.py`, then in `server/`: `uv run pytest -q -s -p no:slowest_first tests/test_probe_round2.py`.
On a Linux VM on 2026-12-09 its 6 tests passed (5 in 53 s, the sixth in 34 s) and printed the results below.

## The results

| Case | Server | Press answered | Comment posted | Time from press to comment | Path |
|---|---|---|---|---|---|
| Task `Ended` (judge gave `NoAttemptLeft`), head seen in a `pull_request` delivery | running, with its worker | `200 Ignored` in 0.006 s | yes, on pull request 2 | 0.25 s | `webhook.receive` queues a `ReRunComment` job (`Queued` when the answer is sent); the worker's own `comments` thread posts it with `GitHub.post_comment`, `POST /repos/<repo>/issues/<n>/comments`; job `Succeeded` |
| Task `Judging` the same head (a second press on the check whose first press started the run) | running, with its worker | `200 Ignored` in 0.006 s | yes, on pull request 2 | 0.46 s | the same job and thread |
| Task `Ended` | stopped; `webhook.receive` called in the test's process | `Ignored` | no; the fake GitHub has no comment | - | a `ReRunComment` job stays `Queued` in the database |
| Task `Judging` | stopped; `webhook.receive` called in the test's process | `Ignored` | no | - | a `ReRunComment` job stays `Queued` |
| Task `Ended`, head judged through the connector, payload `pull_requests` `[]` | running, with its worker | `200 Ignored` | no, after 30 s | - | no job is queued: the server knows no pull request for the head |
| Task `Judging`, the same | running, with its worker | `200 Ignored` | no, after 30 s | - | no job is queued |

The comments posted, word for word (the harness's task is `t20261209-1`):

- Ended: "Re-run was ignored: task t20261209-1 has ended, so it judges no more changes and the check keeps its last verdict. Start a new task with the editor's connector and link the pull request to it."
- Judging: "Re-run was ignored: this change is being judged now. Its Blamingo check will update when the run ends, and no attempt was spent by the press."

| Failed behaviour | What the comment holds |
|---|---|
| "The comment for a Re-run press after the task ended names the task, says it has ended and points to the editor's connector." | The task's id, "has ended", and "the editor's connector": all three. |
| "The comment for a Re-run press while the task is Judging the same head says the change is judged now and no attempt was spent." | "being judged now" and "no attempt was spent": both. |

No check changed in any case.

## What this says

When the server runs as it does live, both comments are posted within half a second, and each holds what its behaviour requires.
`webhook.receive` takes no GitHub client and calls none: it only queues the job.
So a test that calls the webhook handler and then looks at a fake GitHub, without running the worker, sees no comment, in both cases.
A test that sends the press to a running server and looks at once, before about 0.5 s, sees none either.
A test whose head never came in a `pull_request` delivery and whose press lists no pull request, as the repo's own fixture does, sees no comment however long it waits, because #603 finds the pull request only from those two sources.

Any of these three would fail both behaviours, but this does not show which one the sealed tests do.
Q1, "Post one comment on the pull request saying the Re-run was ignored and why", passed all three judge runs, so a sealed test may see a comment in some setup, or Q1's test may look only at the check; which one is not known.
Before #603 the server had `GitHub.post_comment` but no step used it (`server/README.md` at `ca43392`), so a test written at the base had to guess how a comment is posted.

## What this cannot show

The sealed suite was not read, so whether it calls the handler alone, looks too early, or uses a head with no known pull request is not known.
On GitHub a press's `check_run.pull_requests` lists the open pull requests of the same repo at that head, so the third case is not what a person meets live; it is what a test built on the repo's fixture meets.
The probe ran only against the fake GitHub.
