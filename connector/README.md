# Connector

## Purpose

`blamingo-connector` is the MCP server inside Claude Code that brings a task to Blamingo before the work starts (decision 206, A1).
It gives the coding agent three tools: `start_task`, `wait` and `check_change`.
The person confirms the ticket Blamingo received and answers Blamingo's questions in a form in the editor (MCP elicitation), so the agent never writes the answers, and nothing is sealed from a ticket the person did not confirm (decision 230).
The connector talks only to the Blamingo server's `/connector` API and holds only a Blamingo token, never a GitHub credential (decision 212).
The shared contract is issue #352, sections 3 and 7.

| Module | What it holds |
|---|---|
| `server.py` | `Settings`, `INSTRUCTIONS` with `PROPOSE_SHAPE` and `RULE_IN_A_PURE_FUNCTION` (also in `start_task`'s description), `FormChannel` (how the form reaches the person, by protocol version), `AskState` (where one `wait` call stands with the form, `FormTextGiven` included) with `WRITE_THE_FORM_TEXT`, `ShapeEntry` (one entry of the proposed shape), `build_server` (the MCP server, its three tools, the posted head and the start result's shape faults of each task), `judge_run_failed` (what `wait` gives for a judgement not for the agent's change), `why` with `ENDING_DETAIL`, `JUDGE_RUN_DETAIL` and `CAUSE_DETAIL` (why a task ended, a judge run judged nothing, or the sealed tests reached no verdict) and `main` (stdio). |
| `relay.py` | `TaskStage`, `TaskEnding`, `VerdictCause`, `Confirmation`, `JudgeRunState`, `Refusal`, `Refused`, `TaskStatus`, `read_token`, `start_refusals`, and one function per request of the server's `/connector` API (`post_answers` and `post_ticket_not_confirmed` for the two bodies of `.../answers`). |
| `gitremote.py` | `origin_repo`, `base_commit` and `pushed_head`, from the clone and `git ls-remote origin`. |
| `form.py` | `questions_of` (the questions of a `job-start` result, checked), `form_text` (the ticket and the questions whole, for the chat), `form_schema` (the elicitation's schema, the ticket's field first, with `LABEL_COLUMNS`), `form_message` (the form's message), `ticket_confirmed` (whether the reply confirms the ticket) and `person_answers` (the answers made from a confirming reply). |
| `view.py` | `for_agent`: the only keys of a task the agent gets. |

## Run

A token is for one person on one repo: the server refuses a task for another repo with 404, which `start_task` reports as `TokenForAnotherRepo`, naming the clone's repo and `BLAMINGO_TOKEN_FILE`.
With one repo, install once, at user scope, so Claude Code starts it in every project:

```
claude mcp add --scope user blamingo -e BLAMINGO_SERVER=<url> -- uvx --from <path or git URL>#subdirectory=connector blamingo-connector
```

Save the token that `blamingo-server connector-token` printed once to `~/.config/blamingo-connector/token`, with mode 0600.
With more than one repo, install it in each clone at local scope, each with its own token file, as `demo-repo/README.md` does:

```
claude mcp add --scope local blamingo -e BLAMINGO_SERVER=<url> -e BLAMINGO_TOKEN_FILE=<that repo's token file> -- uvx --from <path or git URL>#subdirectory=connector blamingo-connector
```

`--scope local` holds in that clone only, and wins there over a `blamingo` at user scope.

| Environment variable | Meaning |
|---|---|
| `BLAMINGO_SERVER` | The Blamingo server's base URL, http or https with a host. Required; without it the connector exits at start with a message naming it. |
| `BLAMINGO_TOKEN_FILE` | The file that holds the Blamingo token. Default `~/.config/blamingo-connector/token`. A test setup points it at another token, for example the end-to-end fixture's. It must be an absolute path (`~` allowed) outside every git working tree, so a token cannot be committed; otherwise the connector exits at start with a message naming it. |
| `BLAMINGO_AGENT` | The agent named in each change sent to be judged. Default `claude-code`. |
| `BLAMINGO_MODEL` | The model named in each change sent to be judged. When it is not set, the model the coding agent gives `check_change` is named, else `unknown`. Claude Code tells an MCP server no model, so the connector cannot take it from the editor: its client info, in the `initialize` request and in each request's `_meta` at 2026-07-28, is `{"name": "claude-code", "title": "Claude Code", "version": "2.1.326", "description", "websiteUrl"}`, and no tool call carries the model either (issue #605). |

## Verify

```
cd connector && uv run python ../tools/run_tests.py tests
```

The tests use `unittest`; `tools/run_tests.py` runs them in worker processes, each test once (`tools/README.md`), and `uv run python -m unittest discover -s tests -t . -v` runs the same tests one at a time.
The suite has 64 tests; on 2026-12-13 they passed in 3.3 s.
On a Linux VM on 2026-12-09 (8 processors), the 57 tests of then passed in 3.6 s at a 1-minute load of 5.4, and in 12.5 s one at a time at a load of 5.2.
They start a small fake Blamingo server inside the test (`tests/fake_blamingo.py`) and a git clone whose `origin` is a bare repo on disk.
The fake's `GET` gives each task's `ticket` as posted, which a test may change to play a server that holds another text; it takes answers only with the ticket's `confirmation`, ends the task `TicketNotConfirmed` on `TicketNotConfirmed`, and answers `400` to any other body, as the real server does.
The fake's seal run (`SealRun`) moves the task to `Sealed` as the answers are taken, stays at `Sealing` with the start result until the test writes one, as the real server holds it while `seal.yml` runs, or ends the task and keeps the start result, as the real server does after a seal run that wrote no result.
The fake's judge run (`JudgeRun`) gives a result whose `head_commit` and certificate name the posted head, fails and leaves the task at the stage and result it had, or stays at `Judging` with the earlier result until the test writes one.
The fake's `GET` gives each task's `ending` and `last_judge_run` as the real server sets them for these runs (`VaultRunEndedWithoutResult` for a failed seal run, `VaultJobFailed` for a failed judge run, `Result` for a task whose start ends it), or, with `sends_run_states` False, neither key, as a server before #454.
A task posted with a shape that is not empty gets one more question in the fake's start result, of kind `Shape`, with the auditor's topic (its first sentence, then one line per entry with its name and signature) and the choices "Agree" and "No answer", or, with `shape_faults` set on the fake, those faults and no such question.
An in-process MCP client (`mcp.Client`) calls the tools, and its elicitation handler plays the person.
Most tests connect it in `legacy` mode (the `initialize` handshake, protocol 2025-11-25); the tests of the form at Claude Code's protocol connect it at `2026-07-28`, the version Claude Code 2.1.326 speaks (below).
No test reaches the network, a real Blamingo server or a model.

To see how Claude Code shows a form at no cost, without a model call, start `claude --mcp-config <file> --strict-mcp-config --settings '{"tui":"default"}'` in tmux with a small stdio MCP server that answers `server/discover` with "Method not found", answers `initialize` at 2025-11-25, and a few seconds after `notifications/initialized` sends `elicitation/create` with the schema of `form.form_schema`; Claude Code cancels a form sent at once, before its screen is ready.
To see the whole flow, the agent's reply with `form_text` and then the form, in a real Claude Code at no cost, start the fake of `tests/fake_blamingo.py` as a process, and a small HTTP server that answers `POST /v1/messages` (streamed) as a model that calls `start_task`, then `wait`, writes `form_text` and calls `wait` again; start `claude` in tmux with `CLAUDE_CONFIG_DIR` set to a scratch folder, `ANTHROPIC_BASE_URL` set to that server, a made-up `ANTHROPIC_API_KEY`, `ENABLE_TOOL_SEARCH=false`, `--strict-mcp-config` with this folder's connector, and `--settings '{"tui":"fullscreen"}'`; the pull request of issue #610 shows the screens.
To check the form in a real Claude Code session, register this folder's connector in a scratch clone with `claude mcp add --scope local`, `BLAMINGO_SERVER` and `BLAMINGO_TOKEN_FILE` set to a token issued with a replies fixture, start `claude` in tmux, and read the pane with `tmux capture-pane`; issue #449 shows the steps.

## Contracts

### The tools

| Tool | Input | Gives the agent |
|---|---|---|
| `start_task` | `ticket`, optional `base_branch` (default: `origin`'s default branch), optional `shape` (below) | `{"task", "stage"}` |
| `wait` | `task` | `{"task", "stage"}` and the keys below that the task's last open result holds, as soon as the stage is `Sealed`, `Judged` or `Ended`, or after 40 seconds; only `{"task", "stage"}` when that result is not the stage's own (below); or `{"task", "stage", "state": "JudgeRunFailed", "detail"}` (below); to any of these, `{"ending", "detail"}`, `{"last_judge_run", "detail"}` or `{"cause", "detail"}` (below); or, at `WaitingForAnswers` before the form, `{"task", "stage", "form_detail", "form_text"}` (below) |
| `check_change` | `task`, optional `model` (the id of the agent's own model, at most 100 characters of `MODEL_ID`: letters, digits and `._:/@[]-`, no space) | `{"task", "stage"}`, after posting the clone's `HEAD` |

- `shape` is the agent's proposal of the outside shape of its change (#352, section 7, decision 214): a list of at most 20 entries `{"name", "kind", "signature", "change"}`, `name` as `<module>.<qualified name>`, ASCII Python identifiers joined by dots, at most 200 characters, `kind` `function`, `method` or `class`, `signature` the def line's parameters and return annotation as Python source, at most 300 characters, and `change` `New` or `Changed`.
  The tool's input schema states each field and each limit, with no other key allowed in an entry; a shape outside it is the SDK's validation error, and nothing is posted.
  An empty list says the change adds or changes no outside name.
- The server instructions and the description of `start_task` tell the agent to give the outside names and signatures its change will add or change, before it writes any code, and that the person will be asked to agree.
- Both also hold `RULE_IN_A_PURE_FUNCTION` (issue #537): when the ticket states exact rules (numbers, limits, formats, or what counts as absent or invalid), the agent puts their logic in a small pure function of plain values (int, bool, str or None) and names it in the shape with its signature, even when only its own code calls it, because Blamingo can then prove the rules about it.
  It asks for no other change of design, and for no such function when the ticket states no exact rule.
  The `shape` argument's description says the same in one clause.
- Claude Code 2.1.326 passes a stdio server's instructions, and each tool's description, to the model up to their first 4096 characters, and a deferred tool's description up to 16384 once tool search loads it; the tests keep both texts within 4096.
  The instructions reach Claude Code in the `initialize` result at 2025-11-25 and in the `server/discover` result at 2026-07-28, and the tests read them at both.
- The stage `wait` gives is always the one of the server's last `GET /connector/tasks/<task>`, never one the connector assumes, also after it posts the answers.
- The server's `GET` gives its last open result at every stage, so the result is not always the stage's own; then `wait` gives only `{"task", "stage"}`:
  at `Reading`, `Sealing` and `Judging`, where a vault job runs and the result is an earlier job's (at `Sealing` the start result, whose `state` `ReadyForAnswers` would say the task still waits for answers);
  and at `Ended` with a result whose `state` is `ReadyForAnswers` or `Sealed`, which a run that ended the task without a result of its own left behind.
- The connector remembers, per task, the head the server last took (`202`) from `check_change`, in the MCP server process's memory only.
- A result is a judgement when the stage is `Judged`, or `Ended` with a `verdict` or `certificate` key.
- The head a judgement is for is the result's own `head_commit` when it is a string, else its certificate's `head_commit`, else none.
- A judgement is for the agent's change when that head is the remembered head, or the clone's `HEAD` while `git ls-remote origin` shows it as a branch head.
  The second is the normal path of a linked pull request: the agent pushes a new head, the server judges it from the webhook, and the agent's own `check_change` gets `WrongStage` while that run is on.
- When a head is remembered for the task and a judgement is not for the agent's change, `wait` gives `state` `JudgeRunFailed`, the stage, and a `detail` sentence saying the verdict Blamingo holds is not for the agent's change, naming the pushed `HEAD` (else the remembered head), and to call `check_change` again; no key of the result.
  The cause: after a failed judge run the server puts the task back at `Judged` with the earlier change's result (issue #352, section 2), which would otherwise reach the agent as the verdict on its new change.
- When no head is remembered for the task, `wait` gives the result as above.
- The server's `GET` gives the task's `ending` (`TaskEnding`) and its latest judge run's state `last_judge_run` (`JudgeRunState`), by name (#352, section 2).
  `wait` adds them as named states with a `detail` sentence fixed per state, the connector's own words, never the server's:

| Stage | Server gives | `wait` adds | `detail` tells the agent |
|---|---|---|---|
| `Ended` | `ending` `Result`, `VaultRunEndedWithoutResult` or `VaultJobFailed` | `ending` | why the task ended, that no change of it can be judged, not to call `check_change` again, and to tell the person |
| `Ended` | `ending` `TicketNotConfirmed` | `ending` | nothing was sealed because the person did not confirm the ticket, not to call `check_change` again, to tell the person, and to call `start_task` again with the ticket exactly as the person wrote it, asking for it if the agent does not have it whole |
| `Ended` | `ending` `PullRequestMerged` | `ending` | the task's pull request was merged, so its change is on the base branch, not to call `check_change` again, to tell the person, and for more work to call `start_task` with the new ticket and name the new task in a new pull request (decision 229) |
| `Ended` | `ending` `PullRequestClosed` | `ending` | the task's pull request was closed without a merge and reopening it does not bring the task back, not to call `check_change` again, to tell the person, and to go on by calling `start_task` again with the ticket as the person wrote it and naming the new task in the pull request (decision 229) |
| `Sealed` or `Judged` | `last_judge_run` `CapReached` or `UnknownState` (`PERSISTENT_JUDGE_RUNS`) | `last_judge_run` | the last judge run judged nothing and why, any verdict given is an earlier run's, not to call `check_change` again, and to tell the person, who needs to act |
| `Sealed` or `Judged` | `last_judge_run` `WrapperState`, `VaultRunEndedWithoutResult` or `VaultJobFailed` | `last_judge_run` | the last judge run judged nothing and why, any verdict given is an earlier run's, to call `check_change` once more, and to stop and tell the person if that run judges nothing too |
| `Judged`, when no row above adds a `detail` | a result whose `cause` is one of the setup's (`SubjectDidNotStart`, `WireBroken`, `WorkspaceUnusable`, `TestFilePathRefused`, `RunnerFault`, `CallbacksBeyondLimit`) | `cause` | Blamingo could not judge the change and why, that Blamingo counts it as a fault of its own setup, not of the code, not to change the code for it, to tell the person, and to call `check_change` again only if the person asks, since a judge run can use an attempt (the judge gives it back only for some setup faults, issue #670); for `WireBroken` also that code which ends its process while it is imported, or closes file descriptors it did not open, causes it too, and to fix that if the change does it |
| `Judged`, when no row above adds a `detail` | a result whose `cause` is one of the change's (`CollectionFailedOnChange`, `CollectionTimeLimit`, `TestSkippedOnChange`, `TestsTimeLimit`) | `cause` | what in the change stopped the sealed tests, that it is the change's doing, not Blamingo's, and to fix it, push it and call `check_change` again; for a package the change adds, to tell the person instead, since it must land on the base branch first |
| any other | `ending` `NotEnded`, `last_judge_run` `NotRun` or `ResultRead`, a `cause` `Ran` or `NotGiven`, a name this connector does not know, or no such key | nothing | |

- The two groups of causes are the ones the server's check posts as could-not-judge `cancelled` and as `failure` (`server/src/blamingo_server/sealedcheck.py`, decision 213), so the agent and the pull request say the same.
  A cause comes only with a verdict `wait` shows, never with `JudgeRunFailed`, and only as a name of `VerdictCause`, so no other text of the result's `cause` reaches the agent.
  An `ending` or `last_judge_run` detail wins over it, since each says whether to call `check_change` at all.

- A judge run's `detail` comes only when the verdict shown is not for the agent's head: at `Sealed`, with `JudgeRunFailed` (the head rule above), and when no head is remembered.
  When a head is remembered and the verdict shown is for it, a run that judged nothing came later, for another head; the agent acts on its own verdict, and is neither told to stop nor to spend an attempt judging the same head again.
- This `detail` replaces the one of `JudgeRunFailed`, so an agent is never told to call `check_change` again on an ended task or after a run that judged nothing for a cause that persists.
- `WrapperState` is in the retry-once group: the server's `GET` does not say which wrapper state, the commonest, `ImageNotBuilt`, is usually a passing fault, and a retry after any of them costs one Actions run, no attempt and nothing of the spend cap.
- A result's `NoAttemptLeft` ends the task (`ending` `Result`), so it reaches the agent with its `state` and the `Result` detail.
- A server that sends neither key, as one before #454, gets the answers of before.
  A value that is not a name this connector knows, or not a text, is taken as not given, so the server can add a state without breaking a connector already installed.

- `repo` is the last two path parts of `origin`'s URL, without `.git`; `base` is the head of the base branch as `git ls-remote origin` shows it.
- At `WaitingForAnswers`, the first `wait` call for a task's form shows no form and returns at once with `form_detail`, the fixed instruction `WRITE_THE_FORM_TEXT`, and `form_text` (`form.form_text`), so the agent writes it in the chat before the form (issue #610, decision 230).
  `form_text` is a line naming the task, then the ticket exactly as the server's `GET` gives it, never the agent's own `start_task` argument, then what the form's first field asks, then the questions whole from the server's text, or a line saying there is none.
  The next call shows the form; a ticket or questions that change before then go to the agent again first.
  The connector keeps which forms it gave the agent in the MCP server process's memory only, so after a restart the agent is given them once more.
  A ticket or questions whose text holds the token are `ServerFailed`, and neither the agent nor the person sees them; so is a `GET` with no ticket, as from a server before decision 230.
- After that, `wait` shows the person one form, posts the reply, then polls on; one `wait` call shows the form at most once.
- The form always comes, also when the result at `WaitingForAnswers` has `questions` `[]`: then it has the ticket's field alone (decision 230, which replaces issue #465's rule that a task with no question shows no form).
- A reply that confirms the ticket posts the answers; "No", no pick, a declined or a cancelled form posts that the ticket is not confirmed, the server ends the task with the ending `TicketNotConfirmed` and seals nothing, and `wait` gives that ending with its `detail` (the table above).
- A question whose id is not `qN`, or a result at `WaitingForAnswers` without a `questions` list in the contract's form, is `ServerFailed`, and no form is shown.
  So is a question whose choice texts repeat or take the form's own "Something else" or "No answer", since the form tells a pick by its text alone; only a question of kind `Shape` may have a choice "No answer" (the form section, below).
- The keys `wait` passes on, from `view.py`: `state`, `verdict`, `failed_behaviours`, `skipped_behaviours`, `feedback`, `attempts_used`, `attempts_left`, `edits_state`, `certificate`, `shape_state`, `shape_reason` and `shape_detail` as they are; `requirements` (`sentence`, `kind`), `questions` (`topic`, `choices` with `text`), `behaviours` (`name`, `basis`, `text`), `unanswered` (`topic`), `unnoticed_edits` (`path`, `scope_kind`, `scope`, `first_line`, `last_line`, `kind`), `proofs` (`behaviour`, `level`, `detail`), `shape_faults` (`name`, `fault`, `detail`), `shape_missing` (`name`, `detail`) and `agreed_shape` (`name`, `kind`, `signature`, `change`) with only those keys in each item.
- At `Sealed` the agent sees whether the person agreed to its shape (`shape_state` `Agreed` or `NotAgreed`), the person's own words when they did not agree in words (`shape_reason`), and one sentence of what that means for the change (`shape_detail`), as the auditor's seal result gives them (issue #606).
  Any other key never reaches the agent.
- A judged change without the agreed shape reaches the agent as `state` `AgreedShapeMissing`, with `shape_missing` naming each agreed name the change lacks or has with another signature, and what differs.
- At `Sealed`, the seal result replaces the start result, so a seal result with no `shape_faults` gets those the connector saw in the task's start result (at `WaitingForAnswers` or `Sealing`), kept in the MCP server process's memory only.
- A listed key whose value is not of the contract's kind is left out too: in a list item each value is a string or an integer (a question's `choices` a list of `{"text"}`), `failed_behaviours` and `skipped_behaviours` are lists of strings, `certificate` an object, the attempts integers and the rest strings.
  A list item that is not an object, or keeps no key, is left out of its list.
- A listed value that holds the token anywhere in its text is left out, so a server that echoes the token never passes it to the agent.
- The task id in `wait` and `check_change` must be `t<yyyymmdd>-<n>`; any other is `TaskIdRefused` before a request is sent, so nothing else is put into a request's path.
- No tool takes another argument, so the agent can give neither an answer nor a head.
  The `model` of `check_change` is only the name the certificate gives the model; the server's pull request path takes the same name from the agent's `Blamingo-Model:` line.
- A refused call is a tool error whose text names a `Refusal`, as `<Refusal>: <one sentence>` after the SDK's `Error executing tool <tool>: `: `NoOrigin`, `BranchNotFound`, `NotPushed`, `TokenMissing`, `TokenRefused` (401 or 403), `TokenForAnotherRepo` (404 on `start_task`, naming the clone's repo, that a token is for one repo, and `BLAMINGO_TOKEN_FILE`), `TaskRefused` (400 on `start_task`), `TaskIdRefused` (400 on any other route), `TaskNotFound` (404 on any other route), `WrongStage` (409), `ServerUnreachable`, `ServerFailed`, `ElicitationUnsupported`, `FormNotShown`.
- The token file must hold the token alone, as one word of visible ASCII characters; anything else is `TokenMissing`, because http.client would raise an error that holds the token in clear.
- An answer of the server outside the contract (a status line that is not HTTP, another status, a redirect, no JSON object, a task id not `t<yyyymmdd>-<n>` or not the one asked for, a stage not of `TaskStage`, a `result` neither an object nor null) is `ServerFailed`.
  A redirect is never followed, so the token goes only to `BLAMINGO_SERVER`.
- No refusal's text holds the token or any text of the server's answer.

### The form

The first field, `ticket`, is a required choice field titled "Is the ticket in the chat the one you gave?", whose `oneOf` offers "Yes, seal it" and "No, it is not my ticket", each its own `const` and `title`, within 48 columns (decision 230).
Its description says the ticket is written in full in the chat above and that Blamingo seals nothing unless the person picks "Yes, seal it"; the ticket itself is never in the form, whose fields show one line each in the fullscreen view.
Each question `qN`, the Nth of the list, is a required choice field `qN` titled "N. " and its topic, and an optional text field `qN_words` titled "N. Your own words".
The choice field's `oneOf` offers its choices in order, then "Something else" and "No answer"; each option's `const` is the choice's whole text and its `title`, the label the person sees, is a letter (A, B, ...) and the start of the text.
A question of kind `Shape` is shown the same way: the server gives it the choices "Agree" and "No answer", so its options are "A. Agree", "Something else" and "No answer", and its topic, written whole in the description, lists each proposed name and signature.

What Claude Code 2.1.326 shows of a form, read from its bundled code and checked in a real session at 120 and 400 columns (issue #605):

| Part of the form | Default view (`tui` `default`) | Fullscreen view (`tui` `fullscreen`) |
|---|---|---|
| A field's `title`, an option's `title` | Whole up to 48 columns; a longer one is cut to 47 and "…", whatever the terminal's width | The same, and also cut to the terminal's width |
| A field's `description` | Whole, wrapped, one line per line of the text | One line, cut at the terminal's width |
| The `message` | At most 4 lines, each cut at the terminal's width; more becomes "… (+N more lines)" | The same, fewer on a short terminal |

It shows a title as a JSON string, with a backslash before each double quote, when the title starts or ends with a double quote, ends with "…", holds a newline or a run of spaces, or is longer than 256 characters.
Round 2's escaped choice was such a title: the choice's own text was `"Re-run ignored: the task has ended"`, with its quotes.
So the connector keeps every title within `LABEL_COLUMNS` (48), cut after a whole word and ended with " ..." when longer, with runs of spaces made one, each double quote shown as a single quote and "…" as "...".
The description holds what a title cannot: the topic whole, unless the title shows it whole, then, on its own line after its letter, the whole text of each choice its label does not show whole.
Since the fullscreen view shows only the description's first line, the agent writes the ticket and every question and choice whole in the chat before the form (`form_text`, issue #610), and the form's labels point to it by the same number and letter.
After the ticket, `form_text` holds, per question, "N. " and the topic, a blank line, then one line per choice the form offers, its letter and whole text, then "Something else: your own words" and "No answer"; a blank line parts two questions.
When the start result's `over_the_limit` names open points the limit left unasked (`auditor/README.md`, The jobs), `form_text` ends with `form.NOT_ASKED` and one line `- <topic>` each, so the person knows of every open point found and that no sealed test checks them (review of 2026-12-12, A9); a result without them, or without the key, adds nothing.
Claude Code shows that reply above the form, wrapped, one line per line of the text; the person scrolls the chat with Page Up while the form is open.
The message is at most four short lines: that Blamingo seals tests for the task only from a ticket the person confirms, that the first field asks whether the ticket in the chat above is theirs, and, when there are questions, that each is written in full in the chat and how to pick.
In a question of kind `Shape` only, a choice whose text is "No answer" is the form's own "No answer", never shown twice; in any other question such a choice is `ServerFailed`.
A choice text (the `const` the client sends back) gives `{"question", "choice"}`; "Something else" with words gives `{"question", "words"}`; anything else, "No answer" included, gives `no_answer`.
Only an accepted form with "Yes, seal it" confirms the ticket; any other reply, a declined or a cancelled form included, is not a confirmation, and no answer is posted (decision 230).
The confirmation is not one of the answers: the server queues the seal with the answers alone, so the test writer never sees it.
A client that offers no elicitation, or only URL elicitation, is refused with `ElicitationUnsupported`, and nothing is posted, also when the task has no question.

How the form reaches the person depends on the protocol version the client speaks (`FormChannel`):

| Protocol version | `FormChannel` | How the form is shown |
|---|---|---|
| up to 2025-11-25 (the `initialize` handshake) | `Request` | `wait` sends a standalone `elicitation/create` request and waits for the reply within the same call. |
| from 2026-07-28 (`server/discover`, no handshake), which Claude Code 2.1.326 speaks | `InputRequired` | `wait` returns an `InputRequiredResult` whose `input_requests` hold the form under the key `questions`, also when it asks only for the ticket's confirmation; the client shows it and calls `wait` again with the person's reply in `input_responses` and the echoed `request_state`. |

The 2026-07-28 protocol forbids a request from the server, so a standalone `elicitation/create` there fails in the SDK with "Cannot send 'elicitation/create': this transport context has no back-channel for server-initiated requests" (issue #449).
The `request_state` is the task id and a SHA-256 of the form and of `form_text`, sealed by the SDK under a key held only by this connector process, so the client cannot forge it; a reply counts only when it is for that task's form and ticket as they are now, and otherwise the form is shown again.
The SDK takes a sealed `request_state` back for 12 hours (`FORM_STATE_SECONDS`) instead of its default of 600 seconds, so a person may take up to 12 hours over the form.
`FormNotShown` refuses a client that does not take the form, with a fixed sentence, never the client's own error, and nothing is posted:
over `Request`, an error answered in place of the reply; over `InputRequired`, where a client cannot answer with an error, a well-formed reply under `questions` that is not an elicitation's.

### What the connector sends the server

The routes, bodies and stages of issue #352, section 2, with `Authorization: Bearer <token>` read from the token file at each request.
A task is `{"ticket", "repo", "base"}`, with `shape` (#352, section 7) when the agent gave one, an empty list included, and no `shape` key when it gave none.
The reply to a form that confirms the ticket is `{"confirmation": "TicketConfirmed", "answers": {"answers": [...]}}`, a person's answers of `auditor/README.md` without `answered_by`, which the server sets; `{"answers": []}` when there is no question.
Any other reply is `{"confirmation": "TicketNotConfirmed"}`, on which the server ends the task.
The server refuses answers without `confirmation` with `400`.
`GET` gives the task's `ticket` exactly as the server received it; it is the ticket the form shows.
A change is `{"head", "agent", "model"}`, with `agent` from the settings, and `model` from the settings, else the `model` the agent gave `check_change`, else `unknown`.

## Known issues

- A declined or a cancelled form posts that the ticket is not confirmed, and the server ends the task (decision 230), so a form closed by accident, for example to read the chat above it, costs the task; the agent is told to start it again.
- The person's answers are posted when the form is closed; if that request fails, the next `wait` shows the form again.
- The coding agent runs as the same user as the connector, so it can read the token and answer the questions itself, or post the ticket's confirmation; the server records the token's person as `answered_by` (issue #352, Known limits).
  The confirmation closes the gap for an honest agent that shortens or rewords the ticket, not for one that steps outside its tools (decision 230).
- The person sees the ticket whole only in the chat, which rests on the agent writing `form_text` as it was given; the form's field says the ticket is in the chat above, but a person who confirms without reading it confirms a ticket they did not check.
- Every `400` of the server on a route with a task id is named `TaskIdRefused`, also one for a body it refuses, such as answers without `confirmation`; the connector never sends such a body.
- `state` reaches the agent as the server's free string; #352, section 3, does not list it, but the frozen tests require it (for example `RepoNotAllowed`). #352 should list it.
- `certificate` is passed whole, because its signature covers every key. So "any other key never reaches the agent" does not hold inside it: a forged certificate could carry any nested key, test text included. The server checks the signature before posting the check (#352, section 2), but `wait` does not.
- `check_change` checks `HEAD` against what `origin` points to now, not against the repo the task was started on. An agent that points `origin` at another repo where it pushed passes `NotPushed`; the server then fails to find the head on GitHub.
- The listed free-text keys (`feedback`, `failed_behaviours`, `skipped_behaviours`, `behaviours[].text`, `proofs[].detail`, `shape_faults[].detail`, `shape_missing[].detail`) have no length limit and no check of their content.
  Keeping test text out of them rests on the auditor alone.
- Two `wait` calls at the same time for one task can each show the form, since each call asks at most once on its own.
- Over `InputRequired`, a reply whose `request_state` the SDK no longer takes (more than 12 hours after the form was shown, or after a restart of the connector, whose key is held in memory only) is refused by the SDK before any connector code runs.
  The agent gets the SDK's raw JSON-RPC error `-32602` "Invalid or expired requestState", not a named refusal, and the person's answers in that form are lost; the next `wait` shows the form again.
  Only the SDK's request-state middleware sees the state, and `MCPServer` runs it outside every middleware a server can add, so the connector cannot name this refusal without changing the SDK's private middleware list.
- A restart of the connector (Claude Code restarted, or the MCP server reconnected) forgets every posted head, so a `wait` after it gives a judgement as it is, even one for an earlier head.
- A `check_change` whose `202` answer is lost (`ServerUnreachable` after the request was sent) leaves the earlier head remembered; the new head is still the agent's while it is the pushed `HEAD`.
- The server's `GET` names a judge run that the vault stopped only as `WrapperState`, not which wrapper state, so the agent retries once after a cause that persists, such as `RepoNotAllowed` or `FixtureNotFound`, before it stops; that retry costs one Actions run.
- A `VaultRunEndedWithoutResult` judge run that was the workflow's time limit leads, after the one retry, to `CapReached`; the agent then stops, but the first detail cannot tell it that the retry would not help.
- A server before #454 sends neither `ending` nor `last_judge_run`, so against it a judge run that fails from `Sealed` gives `Sealed` again without saying the run failed, and a task ended without a result gives `{"task", "stage": "Ended"}` alone.
- After a `VaultRunEndedWithoutResult` or `VaultJobFailed` judge run the `detail` is the same each time, so stopping after the one retry rests on the agent; the connector does not count the runs.
- `TaskEnding` and `JudgeRunState` are copies of the server's enums of the same names, `VerdictCause` of the auditor's, and the two groups of `CAUSE_DETAIL` of the server check's `SETUP_CAUSES` and `CHANGE_CAUSES`; a state or cause added there gives the agent no `detail` until this folder adds it.
- The `WireBroken` detail cannot tell the agent whether its code broke the wire, since the judge cannot tell either; it says both and leaves the choice to the agent.
- The head compared is the one the server sent; `wait` does not check the certificate's signature.
- #352, section 7, names `shape_faults` and the state `AgreedShapeMissing` but not the keys of a fault, nor the key that names the missing names.
  The connector reads `shape_faults` items as `{"name", "fault", "detail"}` and the missing names as `shape_missing`, items `{"name", "detail"}`; the auditor's open results must use these, or #352 must name others and this folder follow.
- A shape entry's `name` must be ASCII, so a Python name with other Unicode letters, which Python allows, is refused; the pattern stays ASCII so a JSON schema client and pydantic read it alike.
- How often a coding agent follows `RULE_IN_A_PURE_FUNCTION` is not measured: on build 5, before this text, attempt 2's agent named such a function in its shape and attempt 3's did not (the orchestrator, 2026-12-08, issue #537).
  Whether the ticket states an exact rule is the agent's own reading.
- In Claude Code's fullscreen view each field's description is one line cut at the terminal's width, so the form alone shows a long choice or the shape's names and signatures only in part; the person reads them whole only in the chat, which rests on the agent writing `form_text` as it was given.
  Fullscreen is the default where Claude Code's feature flag turns it on, as it does for the account on a Linux VM (2026-12-09); `"tui": "default"` in Claude Code's settings shows the descriptions whole.
  How often a real model writes `form_text` whole and unchanged is not measured: the check in a real Claude Code (below Verify) used a scripted model that does.
- The model a change names, when `BLAMINGO_MODEL` is not set, is the coding agent's own word, as is the `Blamingo-Model:` line the server reads from a pull request.
- The start result's `shape_faults` reach the agent at `Sealed` only from this process's memory; a restart of the connector between the form and `Sealed` loses them, unless the seal result carries them itself.
