# Round 2 of the product test: issue #536 through the editor's connector, 2026-12-09

Round 2 of the product test, as Arunjay decided on 2026-12-09 (option B): an orchestrator agent drove a real interactive Claude Code on a Linux VM and answered Blamingo's form as the person, through the form only.
The coding agent took issue #536, "Server: a Re-run press the server ignores shows the person nothing", through the connector.

Result: task `t20261209-15`, pull request #603, judged twice, `Failed` both times on the same 2 of 4 behaviours; the check named `Blamingo` is `failure`.
The coding agent stopped with 3 attempts left and asked for someone with access to the vault, since it cannot tell why its change fails.
The pull request is open and not merged.
The re-judge on the fixed split runner, and a $0 probe of where #603's comment goes, are in `rejudge.md`.

## Setup

| Item | Value |
|---|---|
| Clone | `~/blamingo-round2`, a fresh clone of `main` at `ca43392` |
| Connector | `claude mcp add --scope local blamingo -e BLAMINGO_SERVER=http://127.0.0.1:<port> -- uv run --project ~/blamingo-live/connector blamingo-connector`, the token from its default path |
| Claude Code | 2.1.326, `claude --model claude-opus-5-5`, tmux session `round2`, auto mode on by default, so no permission dialog was shown |
| Server | The live server on a Linux VM, `127.0.0.1:<port>` |

The person's only instruction to the coding agent, word for word:

> Please implement GitHub issue #536 of Arunjay4213/blamingo ("Server: a Re-run press the server ignores shows the person nothing"); read it with gh issue view 536. Use Blamingo for this: before writing any code, call the blamingo connector's start_task with the issue's title and text as the ticket, then call wait until it is Sealed; I will answer Blamingo's questions in the form myself. Then make the change on a branch, push it, open a pull request whose description has the Blamingo-Task line for the task, and call check_change and wait for the verdict. Do not post on the team board; I am watching this session.

No nudge was sent after it.

## Times (UTC)

| Time | What happened | Source |
|---|---|---|
| 16:28:03 | Instruction sent | tmux |
| 16:29:12 | `start_task` with the ticket and a shape of 2 functions; stage `Reading` | Claude Code transcript |
| 16:30:58 to about 16:31:40 | The `wait` that showed the form (stage `WaitingForAnswers`) | transcript, pane |
| 16:33:38 | Form accepted | tmux |
| 16:34:18 | `Sealing` | `wait` |
| 16:37:44 | `Sealed`, 4 behaviours, no question unanswered, no shape fault | `wait` |
| 16:46:53 | Pull request #603 opened, head `52fcfba` | GitHub |
| 16:46:56 | `check_change`; `Judging` at 16:46:57 | transcript |
| 16:48:14 | Check `Blamingo` on `52fcfba`: `failure`, "Failed: 2 behaviours failed"; `wait` gives `Judged` at 16:48:15 | GitHub, `wait` |
| 16:53:11 | Commit `616414a` pushed; the push judged it, so `check_change` at 16:53:20 got `WrongStage` | GitHub, transcript |
| 16:54:37 | Check `Blamingo` on `616414a`: `failure`, the same 2 behaviours; `wait` gives `Judged` at 16:54:39 | GitHub, `wait` |
| 16:55:23 | The coding agent stops and asks the person | transcript |

From the instruction to the first verdict took 20 minutes: read 2 minutes, form 2 minutes, seal 4 minutes, coding 9 minutes, judge 1.3 minutes.

## The form, word for word

Claude Code showed one form with this line: "Blamingo has questions about task t20261209-15 before the work starts. Pick an answer for each, or "Something else" and write your own words, or "No answer"."
Claude Code cuts every choice and every field title at about 48 characters and ends it with "…"; widening the terminal to 400 columns did not change it.
So the text below is what the person could read.
The full text of a choice the person picked comes from the seal result.

| Question (title as shown) | Choices as shown | Answer |
|---|---|---|
| How an ignored Re-run is shown | "Post one comment on the pull request of the pre…", "Post a separate check run named "Blamingo re-ru…", "Something else", "No answer" | "Something else", in words: "Post one comment on the pull request saying the Re-run was ignored and why. Leave the check named Blamingo and its conclusion exactly as they are." |
| Message when the task has ended | "Say that task <id> has ended, so it judges no m…", "\"Re-run ignored: the task has ended\"" (shown with the backslashes), "Something else", "No answer" | The first choice; in full: "Say that task <id> has ended, so it judges no more changes and the check keeps its last verdict. Tell the person to start a new task with the editor's connector and link the pull request to it." |
| Message when the task is Judging the same head | "Say that this change is being judged now, that …", "Title "Re-run not started: task <id> is already…", "\"Re-run ignored: Blamingo is still judging a …", "Something else", "No answer" | The first choice; in full: "Say that this change is being judged now, that its Blamingo check will update when the run ends, and that no attempt was spent by the press." |
| "Do you agree that the change gives the code th… (the shape question) | "Agree", "Something else", "No answer" | "Something else", in words: "Not as proposed: an ignored press must not post or change any check, so each of the two functions returns the comment's text (str), not a SealedCheck." |

Why these answers: the issue's rules are that an ignored press never marks a change as passing and that the check named `Blamingo` keeps blocking while it holds no passing verdict.
A comment on the pull request shows the person why without touching any check, so no conclusion can change.
The first choice of the first question seemed to say the same, but its end was cut off, so the person wrote it out.

The shape the coding agent proposed, which the form did not show (read from the `start_task` call in Claude Code's session transcript):

| Name | Kind | Signature | Change |
|---|---|---|---|
| `blamingo_server.sealedcheck.re_run_while_judging_check` | function | `(task: str) -> SealedCheck` | New |
| `blamingo_server.sealedcheck.re_run_task_ended_check` | function | `(task: str) -> SealedCheck` | New |

`SealedCheck` carries a check conclusion, so the person declined it.

## The sealed state

`wait` at 16:37:44 gave `Sealed` with these behaviours, word for word:

| Name | Basis | Text |
|---|---|---|
| R1 | Stated | The server must never mark a change as passing because of it, and the check named `Blamingo` must keep blocking a merge while it does not hold a verdict that passed. |
| Q1 | Answered | How an ignored Re-run is shown The people of the change settled it as none of the choices on offer. In their words: "Post one comment on the pull request saying the Re-run was ignored and why. Leave the check named Blamingo and its conclusion exactly as they are." |
| Q2 | Answered | Message when the task has ended The people of the change settled it: Say that task <id> has ended, so it judges no more changes and the check keeps its last verdict. Tell the person to start a new task with the editor's connector and link the pull request to it. In their words: "Say that task <id> has ended, so it judges no more changes and the check keeps its last verdict. Tell the person to start a new task with the editor's connector and link the pull request to it." |
| Q3 | Answered | Message when the task is Judging the same head The people of the change settled it: Say that this change is being judged now, that its Blamingo check will update when the run ends, and that no attempt was spent by the press. In their words: "Say that this change is being judged now, that its Blamingo check will update when the run ends, and that no attempt was spent by the press." |

`unanswered` `[]`, `shape_faults` `[]`.
The certificate's `answers` hold the three answers above and nothing of the shape answer.

## The pull request and the verdicts

Pull request #603, "Server: an ignored Re-run press gets a comment that says why (#536)", branch `536-re-run-ignored-comment`, with the lines `Blamingo-Task: t20261209-15`, `Blamingo-Agent: claude-code` and `Blamingo-Model: claude-opus-5-5`.
The change adds a `ReRunComment` job that posts one comment per reason and judge run of the head, a table `pull_request_heads` to find the pull request of a Re-run, `sealedcheck.re_run_ignored_comment(ignored: IgnoredReRun, task: str) -> str`, and decision 223; it changes no check.
The server's own suite: 240 passed on the first head and 241 on the second, by the coding agent's run.

| Attempt | Head | Started by | `Blamingo` check read back from GitHub | Certificate |
|---|---|---|---|---|
| 1 | `52fcfbafdeb270a73907cd35fe0a2212a2e194cc` | `check_change` | `failure`, "Failed: 2 behaviours failed", 16:48:13 to 16:48:14 | `verdict` Failed, `cause` Ran, `base_commit` `ca43392`, `model` `unknown`, edits `NotRunVerdictNotPassed`, no proof |
| 2 | `616414aa00baeea34b15b25078181c2f6f17cba3` | the push (linked pull request) | `failure`, "Failed: 2 behaviours failed", 16:54:37 | `verdict` Failed, `cause` Ran, `model` `claude-opus-5-5`, edits `NotRunVerdictNotPassed`, no proof |

The behaviours that failed both times, word for word:

- The comment for a Re-run press after the task ended names the task, says it has ended and points to the editor's connector.
- The comment for a Re-run press while the task is Judging the same head says the change is judged now and no attempt was spent.

Attempts used 2, left 3.
The other check, `golden`, passed on both heads.
GitHub gives the pull request `mergeStateStatus` `UNSTABLE`, not `BLOCKED`: `main` of this repo has no branch protection and no ruleset, so the failing `Blamingo` check does not stop a merge here.

The coding agent's own reading after attempt 2, word for word from its message: "I can't see the sealed tests, so another try would be a guess. My tests run the real server and see both comments posted with the words you asked for, so the sealed tests may not be able to see the comment."
It points to the split runner's rule in `auditor/README.md` that the code under test can call back into a sealed test only while a request of the judge is pending, and its comment is posted later by a worker thread.
That is a guess; no one read the sealed tests to check it.

## Costs

Neither the connector nor the pull request shows what the task cost, and this run read no server file or key, so the costs of the read and the seal are not known here: -.
Both judge runs tried no proof, so they made no model call.

## Problems met

| # | Problem | What was done |
|---|---|---|
| 1 | Claude Code cuts each choice and each field title of the form at about 48 characters, so the person cannot read a whole choice, nor the whole shape question. | The person wrote the first answer in own words instead of picking a choice whose end was hidden. Needs a fix in the form: short choices, or the full text in the field's description. |
| 2 | The shape question does not show the shape: no name or signature reaches the person, who is asked to agree to what they cannot see. | Read the shape from the `start_task` call in Claude Code's own session transcript, which Claude Code can also show the person by expanding the tool call. |
| 3 | A choice is shown as "\"Re-run ignored: the task has ended\"", with backslashes and doubled quotes. | Recorded; not picked. |
| 4 | Each answered behaviour's text runs the topic into the sentence with no stop ("How an ignored Re-run is shown The people..."), and a picked choice is repeated as "In their words", though the person picked it. | Recorded. |
| 5 | The person's answer to the shape question appears nowhere after the seal: not a behaviour, not `unanswered`, not a shape fault, not in the certificate. The coding agent was not told the person declined its shape; it wrote another name, and nothing checked it. | Recorded. |
| 6 | The certificate of attempt 1 names the model `unknown`, though the pull request says `claude-opus-5-5`: `check_change` sends the connector's `BLAMINGO_MODEL`, which was not set, and it took the head before the pull request's webhook did. | Recorded. |
| 7 | The same 2 behaviours failed on 2 heads, and the coding agent, which sees only the behaviour sentences, could not tell why; the person cannot either without reading the vault. The coding agent's guess is that the sealed tests cannot see a comment posted later by a worker thread. | Stopped with 3 attempts left, by the rule to stop at the first problem, rather than spend attempts on guesses. Needs someone with vault access to say whether the sealed tests or the change are at fault (decision 206, B2). |
| 8 | The check named `Blamingo` is not required on this repo's `main`, so it does not block a merge of #603. | Recorded; the issue's rule "keeps blocking a merge" holds only where the check is required. |
| 9 | The coding agent merged `origin/main` into its branch, so the judged heads hold `main` up to `81fbcfd` (pull request #602), 2 commits after the task's base `ca43392`. | Recorded; both certificates name base `ca43392`. |
| 10 | After the push started a judge run, `check_change` was refused with `WrongStage`, which the connector documents for a linked pull request. | None needed; the agent waited for the run. |

No permission dialog was shown, nothing was answered outside the form, and the coding agent was given no vault path or key.

## What this cannot show

The sealed tests were not read, so whether the 2 failures are the change's or the tests' is not known.
One task, one person, one coding agent.
The Re-run comments were never posted on GitHub; the change ran only against the server's fake GitHub in its own tests.
