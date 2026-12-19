# Auditor

## Purpose

The auditor is the part of Blamingo that decides whether a change by a coding agent may merge unread (`docs/DECISIONS.md`, decision 202).
Before any coding agent starts a ticket it asks a person the questions the ticket leaves open, writes tests of behaviour, and seals them.
Any agent then does the work, the sealed tests decide, and every verdict is signed.
A rule that can be stated exactly is also proved in Lean about a translation of the function, and the translation is compared with the real function (`docs/DECISIONS.md`, decision 205).
Three checks say what a pass means: a suite is checked on the code before the change before it is sealed, the code a change adds is edited on purpose to find what no sealed test notices, and a proof must be refused when its function is altered (issue #327).
Its own error rates are to be measured by replaying a repo's merged pull requests.
`pipeline.write_suite` goes from a ticket to a suite that passed the checks at the seal (decision 210), and `replay-cases` runs it over the engine's cases and runs each sealable suite on the code before the change, the merged change and the engine's graded attempts.
For a real task the same flow runs in two steps, `pipeline.read_ticket` and `pipeline.write_from`, so a person's answers (`personanswers.py`) can arrive later in another process.
Three jobs (`jobs.py`, the commands `job-start`, `job-seal` and `job-judge`) are what a CI job of the customer's private vault repo runs for one task (decision 206, C7): they keep the suite in a vault encrypted to a key pair (`sealedvault.py`), and print only what a coding agent may read.

This is version 0.5: a Python package, `blamingo_auditor`, with a command line for developers, for the GitHub app and for the vault repo's CI.
Users never run it.
The vault repo's workflows call the jobs for every real task, with a real model (`vault-repo/`), and `replay-cases` has run two paid replays; its own error rates are not measured (see Known issues).

| Module | What it does |
|---|---|
| `questions.py` | `read_ticket` makes one independent reading of a ticket with one model call; `group_by_meaning` matches the readings' decisions by meaning with one more call, whose reply only arranges ids and is checked by script; `kind_of` names what the readings make of a point (`Agreed`, `Disagreed`, `RaisedBySome`) and `to_ask` picks the questions, only disagreements and at most a limit; `questions_for` gives the questions of a suite written from requirements, each with its `QuestionKind`, and the assumptions given no test. `open_questions` is the earlier matching by exact text. |
| `testwriter.py` | `write_tests` writes the tests from the ticket and the answers with one model call, and takes no change or diff; `write_tests_with_claims` does the same and also refuses tests that do not say what they check; `writer_answers`, `write_tests_for_requirements` and `tests_of` do it for a suite written from requirements, with the read's assumptions, each quote's `subject_of`, `ANSWER_WINS_RULE` and `limit_rule` of the answers `limited_answers` finds; `behaviour_faults` finds the four faults that make a test unfair to a correct change wherever it runs (`experiments/reading-wrong-changes-2026-11/README.md`), and, when the code runs apart, a fifth, `ApartFault.ChangesWorkingFolder`. |
| `vault.py` | The plain seal of the developer commands: a suite is stored, with the ticket's text and the answers it was written from, as a blob named by its SHA-256, and every seal is one entry of a hash-chained log. `sign_head` writes an Ed25519-signed `head.json` naming the log's length and last entry; `check_head` says whether the log is still that log. `tree_sha256` is the hash of a folder's files. |
| `sealedvault.py` | The encrypted vault of the jobs: `new_keys` (X25519), `seal` of a suite to the public key with an entry of a hash-chained log, `open` with the private key, `check` of the log and the encrypted files with no key, `sign_head` and `check_head`, `put` and `take` of a private record by name, and `put_proofs` and `take_proofs` of the private record of a judge's proofs (see The encrypted vault under Contracts). |
| `personanswers.py` | `questions_for_a_person`, the asked questions as a person and a coding agent see them, and `parse` of a person's answers in their JSON form (see A person's answers under Contracts). |
| `jobs.py` | `start_job`, `seal_job` and `judge_job`, the three jobs of the vault repo's CI for one task, each giving an open result (see The jobs under Contracts). |
| `explain.py` | `explain_job`, which encrypts to the vault's admin why a judged change's sealed tests ended as they did, and `open_explanation`, which opens that on the admin's machine (see The explain job under Contracts). |
| `canary.py` | Signs that an agent read the seal: a canary text, and lines of the sealed tests quoted in what the agent wrote. |
| `runner.py` | The `Runner` protocol, and `LocalRunner`, which runs pytest on a copy of the workspace in one process with the change's code. `ContainerRunner` runs the same with pytest inside a container of the team's own image, with no network, the copy mounted at `/work` and the report folder at `/blamingo-out`: it is for the replay of changes not written against the auditor, since the tests run beside the change's code as under `LocalRunner`. |
| `split_runner.py` | `SplitRunner`, which runs the sealed tests in a judge process and the change's code in a separate subject process, a fresh one per test, started through `local_transport()` or `docker_transport(image)`; the subjects in containers are started by the runner's `SubjectKeeper`, which the judge asks over a narrow channel (issue #578). |
| `judge_namespaces.py` | Starts one run's judge from a plan on its standard input, which it waits for at most 10 seconds. Run as root by `sudo unshare --mount --net --ipc --pid --kill-child`: brings the loopback up, gives `/tmp`, `/var/tmp`, `/dev/shm`, the user's `/run/user/<uid>` and the other folders any user may write in folders of the run's own, shows the user's home and `/run` empty with only what the judge needs bound back, makes every mount read only but the run's own folders, mounts a new `/proc`, and runs the judge, as the first process of the run's PID namespace, as the runner's user again without any supplementary group (`JudgeSide`, issues #570, #578 and #583). |
| `judge_parent.py` | The parent of a judge on the shared host, standard library only: a child subreaper that starts the judge, waits for it, kills every process left below it, and ends as the judge did (issue #588). The split runner and the judge also use its steps that kill a process tree. |
| `subject.py` | The subject's serving loop and the wire between judge and subject, standard library only. |
| `proxy.py` | The judge's side of the wire: proxies, the import finder, mirrored exceptions and the `subject` fixture. |
| `engine_runner.py` | `EngineRunner`, the runner for the engine's sealed container. A stub. |
| `model.py` | `messages_call`, the `ModelCall` over the Messages API through a `post` the caller passes in, with a `Spend` ledger and a cap; `json_call`, the same with the provider asked to hold the reply to a JSON schema. |
| `foundry.py` | The one module that sends anything or reads a key: `read_settings` reads the Foundry key file, which only its owner may read, and `foundry_post` gives the `post` that calls Claude on Microsoft Foundry through the Anthropic SDK, streamed, with no tool. |
| `verdict.py` | `decide` turns one run into a verdict, with the run's `detail` for a person; `feedback` is what the coding agent is told, the behaviour sentences of the failed tests and nothing else; `seal_faults` names what those sentences would leak. |
| `certificate.py` | The signed record of one verdict (Ed25519). A `BoundCertificate` names the repo, the two commits and the hash of the folder that was tested, records the deliberate edits and each proof's strength, and `matches` says whether a folder is that one. |
| `lean.py` | Runs the Lean binary on a proof file given to `certify --proof`. `lean/TransferConserves.lean` is the one such file. |
| `lean_container.py` | Lean in a container of an image named by digest, for a model's text in a job: no network, no host process, and no host file but its input and the Lean toolchain (`ContainedLean`, issue #636, review A19). |
| `inputs.py` | The inputs a translation is compared on: every boundary value, then random ones. |
| `prove.py` | `prove_rule` translates a function into Lean, states the rule, looks for a proof, compares the translation with the real function, and measures whether the proof says something of the function (`measure_strength`); it gives the level Proved, PropertyTested or BehaviourTested. The model writes the definitions only: the auditor puts every Lean file together and writes the `main` that is run, so the file proved and the file run hold the same definitions. |
| `proofstore.py` | The vault's `proofs.json`, the key a proof was made for, its strength, and its `ProofStatus` for the code as it is now. |
| `suitechecks.py` | `check_suite`, the four checks at the seal, on the code before the change: what each test says it checks, the names of the repo a test uses, a test that passes already, and a test whose outcome changes between runs. `check_seal` adds a fifth, `check_sentences`, a sixth, `check_literals`, a seventh, `check_absences`, and an eighth, `check_failing_calls`, for a suite written from requirements, and `refusal_text` is what the writer is told when its suite is refused. |
| `alterations.py` | `run_edits`, the deliberate edits to the code a change adds, each run against the sealed tests, and which ones no sealed test notices; `run_edits_after` runs them within a limit, a time budget and a number of workers (`EditsBudget`). |
| `stats.py` | The 95% Wilson score interval every rate is reported with. |
| `replay.py` | The auditor's verdicts on merged history, where what a maintainer would say is known, as rates with their intervals. |
| `autonomy.py` | Which areas of a repo may merge unattended: `next_state` promotes and demotes an area from its record. |
| `ticketread.py` | `outline` and `sources` of a workspace folder, naming each file or folder that cannot be read, `outline_within` (the outline within a length limit, shortened in named steps), `prepare` (outside documents, the choices the ticket offers, the files to read), `requirements` (whole sentences or lines of the ticket, each a Requirement or an Example; a quote that starts a sentence and stops before its end is given whole, and any other piece of a sentence refuses the reply) and `notes` (whole files first, then a part of each file over the size). |
| `standin.py` | `answers`, the stand-in for the person in the replay only, every answer resting on a quote of what people wrote, and `requirement_changes`, the stand-in asked whether the people changed or dropped a requirement of the ticket. In use a person answers. |
| `pipeline.py` | `write_suite`, from a ticket to a suite that passed the checks at the seal, by decision 210 (see The pipeline); it is `read_ticket` then `write_from`, the same flow in two steps whose first result, a `TicketRead`, is stored as JSON between them (see The two steps under Contracts). |
| `cases.py` | `read_cases` of the engine's `cases.json`, and `replay` of its cases, each case written as soon as it ends; the out folder and every record written before are checked before any case runs, and a task given twice is refused; `totals_of_out` gives the totals of an out folder's records with nothing run (see The replay over the engine's cases under Contracts). |
| `workspacefiles.py` | `read_inside`, the one reader of a workspace file's text for a prompt, a proof or a check that could follow a link: it raises `FileOutsideWorkspace` for a file that resolves outside the workspace (see Files outside the workspace under Contracts). |
| `cli.py` | The command `blamingo-auditor`. |

Every model call goes through a `ModelCall = Callable[[str], str]` the caller passes in.
Every time stamp is a text the caller passes in, and no module reads the clock.
Every state is a member of an enum.

### The checks at the seal

`suitechecks.check_suite(files, ticket, answers, base_workspace, runner, timeout_s, runs=10)` runs four checks on the code as it is before the change, and gives one `SuiteReport` with a `CheckResult` per check.
`seal --base-workspace` runs it before anything is written to the vault.

| Check | What it finds | Faults |
|---|---|---|
| `claims` | What each test's docstring says it checks, by the form under Contracts. No code is run. | `NamesNothing`, `NamesMoreThanOne`, `UnreadableClaim`, `UnknownTopic` (a topic no answer has), `AnswerNotNamed` (an answer no test names) |
| `names` | The names of the repo a test uses, read from the tests' sources and the base workspace's sources. A name is allowed when the base workspace binds it, or the ticket's text or an answer names it as a whole word. No code is run. | `UnknownModule`, `UnknownName`, `CannotFollow` (a use the check cannot read, such as `importlib`, `getattr` with a computed name or a star import of a repo module) |
| `checks_something` | One run of the suite on the base workspace. A test of new behaviour must not pass there, and a guard must pass. A test, of either role, skipped there can never run where the judge runs (decision 214). The tests the checks read (`testwriter.collected_tests`) must be the test functions pytest reports, since the judge reads them the same way (issue #657). Only in `check_seal`, with an agreed shape: a test that fails there only because a New name of the shape is missing shows nothing missing (issue #506). | `PassesBeforeChange`, `GuardDoesNotPass`, `NeverRunsHere` (skipped on the base workspace; only this fault for that test), `NotCollected` (a test the checks read that pytest does not collect, as a method of a class not named `Test...` or with an `__init__`; only this fault for that test), `UnreadTest` (a test function pytest reports that the checks do not read, as one defined under an `if`, inherited by another class, or bound by assignment), `FailsOnlyAtNewNames` (no test of new behaviour fails for another reason, and at least one fails only at such a name) |
| `steady` | `runs` runs of the suite on the base workspace. Every test must end the same way each time. | `Unsteady`, with the outcomes seen |
| `sentences` | Only in `check_seal`, for a suite written from requirements (decision 210). No code is run. | `NamesNoSentence` (a test that says `Checks the ticket.`), `NoGuardInFile` (a test file with no guard), `OnlyGuards` (a suite with no test of new behaviour, issue #324), `TestsAnExampleLiteral`, named `TestsAnUnsettledExample` in version 0.4 and kept as an alias (a string literal of a test, not a docstring, that holds a literal of an Example sentence not settled as "The software must give exactly this form.": a text of at least 4 characters between backticks or straight or typographic quotes, finding 33) |
| `literals` | Only in `check_seal` (`suitechecks.check_literals`, decision 210, issues #417 and #418). Only tests of new behaviour. No code is run. | `TestsAnAssumption` (a test uses a text that holds a literal of an assumption's topic which the ticket and the answers do not hold), `AssertsAnUnsaidLiteral` (a test expects a text, in an operand of `==` or `in`, an argument of an `assert...` call, the `match` of `pytest.raises` or of its `excinfo`, the pattern of `re.search`, `re.match` or `re.fullmatch` or the argument of `startswith` or `endswith` in an `assert`, built from literals, f-strings, `+`, `%`, `str` methods, names or class attributes, that neither the ticket, the answers, the texts the file gives the code, nor the texts a guard of the file expects hold; a text a test only forbids or names in a message allows nothing) |
| `absences` | Only in `check_seal` (`suitechecks.check_absences`, issue #523). Only tests of new behaviour. No code is run. | `AssertsOnlyAbsences` (every assertion of the test, in its body and in the functions of its file it calls, is an absence, or it makes none, and no sentence it checks states an absence; see below) |
| `calls` | Only in `check_seal` (`suitechecks.check_failing_calls`, issue #530), with the requirements the writer was given. No code is run. | `FailingCallOnlyInGuards` (a command the ticket shows failing is made by a guard and by no test of new behaviour; see below) |

The `names` check reads the modules of the repo from the import roots, `.` and `src` by default: `src/` is read only when it holds a package, and no root outside the base workspace is read, after links and `..` are resolved.
A module whose top level is not under a root and is a dependency the base workspace declares is a library, and its names are not read (issue #489): a test of moto may import `boto3`, and a test of zarr-python `numpy`.
The declarations read are the top `pyproject.toml` (`[project]` dependencies and optional dependencies, `[dependency-groups]`, Poetry's dependency tables), the top `setup.cfg` (`install_requires`, `tests_require`, `[options.extras_require]`), every `*requirements*.txt` of the top folder and of the folder of each package directly under a root that is read (conan's `conans/requirements.txt`), and every `.txt` of a top folder named `requirements`, each name lowered with every run of `-`, `_` and `.` made one `_`.
A requirements file in any other folder, such as `docs/`, `examples/` or a fixture of the tests, declares nothing.
A declared name stays the repo's when the workspace has a module of that name anywhere outside a hidden folder and outside a package: a file `<name>.py` or a folder `<name>/` that holds Python, whose folder has no `__init__.py`, such as a package under a folder that is not an import root or a namespace folder.
A module inside a package, such as each of moto's `responses.py`, is imported only under its package's name, so it does not hide the library `responses`.
A top level under a root is the repo's even when the workspace also declares it, and one that is neither under a root nor a library is still `UnknownModule` unless the ticket or an answer names it, since the change would have to add it.

A module the base workspace lacks is named, and so may be imported, only by its whole dotted name (`bank.ledger`, not the end of `x.bank.ledger`) or by a path of it under an import root that the ticket or an answer writes (`bank/ledger.py`, `src/bank/ledger.py` under the root `src`, or a path inside `bank/ledger/`) (issue #492).
Its last part alone never names it: before, the word "a" in "RunTask with a capacity ..." named `zope.ext.a`, and "models" named every module ending in `models`.
The last-part rule came with the check's contract in #327 so that a ticket could name a new module by its own name; a ticket that names it so ("add `ledger.py` to the `bank` package") no longer does, and a test that imports `bank.ledger` is then `UnknownModule`.
Such a module binds no name yet, so every name a test takes from it is `UnknownName` unless the ticket or an answer names that name, as for a module of the base workspace; before, none was checked.
A name taken by `from bank import ledger` is followed as a module only when the ticket or an answer writes a path of `bank.ledger`, since a dotted `bank.ledger` may name a function `ledger` of `bank`.
Measured on 2026-12-08 with no model call and no code run, on the 30 final suites of `experiments/auditor-replay-30` and the 3 of the second replay's pilot, each against its base tree with the ticket, the answers and the agreed New names its seal saw: the check of names gives the same state on all 33 before and after, so no verdict at the seal changes.
One suite reaches a module the change adds, tox 4388's `tox.config.set_env_line`, named by its whole dotted name through the agreed shape; the name it takes from it, `split_value_marker`, is now checked and is named there too.

Each check ends `Held` (made, no fault), `Faults` (made, at least one fault) or `CouldNotBeChecked` (not made, with the reason), so "checked and clean" is never read from "not checked".
A run that could not run or timed out makes `checks_something` and `steady` `CouldNotBeChecked`, and so does `runs` below 2 for `steady`.
The report's state is `AllHeld`, `FaultsFound` or `CouldNotBeChecked`; `NotRun` is what the command line prints for a suite sealed without a base workspace.
Every rule of the `names` check, with what it follows and what it refuses, is in the docstring of `suitechecks.check_names`.

What `AllHeld` does not say: that the tests check the right thing, or that they check enough.
A test of new behaviour that fails on the base workspace for a reason other than the missing behaviour also holds.

`suitechecks.check_seal(files, ticket, answers, examples_not_exact, base_workspace, runner, timeout_s, runs, agreed_shape=(), assumptions=(), requirements=(), progress=no_progress)` gives a `SealReport` of the eight checks and `base_output`, the end of pytest's output of the first run on the base workspace.

How the runs on the base workspace go, in `check_seal` and `check_suite` alike (issue #543, decision 220):

| Part | Rule |
|---|---|
| The runs | Each is its own call of `runner.run` with the same arguments. They go at once, up to one per processor (`runner.available_processors`), only when `runner.runs_apart(runner)` is true: a `ContainerRunner`, each of whose runs is a container of its own with no network and its own `/tmp`, `HOME` and copy; and a `SplitRunner` whose `judge_side` is `OwnNamespaces` when the runs start, each of whose judges has its own folders any user may write in, loopback, IPC and `HOME` (Where the judge runs, under The split runner). A `SplitRunner` whose judge shares the host (`SharedHost`, under `local_transport` only) runs the sealed tests as any process of this user, where two runs at once share fixed paths and loopback ports, and a suite steady one run after another could be refused as `Unsteady` (`tests/test_seal_runs_at_once.py`); its runs, and those of `LocalRunner` and any other runner, go one after another. Under `docker_transport` a split runner never runs a judge on the shared host: such a run is `CouldNotRun` `JudgeSideNotIsolated`, and the seal's checks are then `CouldNotBeChecked`. So the vault's seal (`--runner split`) runs its two runs on the base at once on a Linux VM and GitHub's runner (`experiments/efficiency-2026-12/seal.md`). |
| The order | The results are in the order the runs were started, so `checks_something` and `base_output` read the first run started, as before. |
| The checks that run no code | `claims`, `names`, `sentences`, `literals`, `absences` and `calls` are made in that order while the runs go. They read the files and the base workspace only. |
| `progress` | One line with each check's seconds, then one line per run in the order started: its state, its count of tests and its seconds. Never a test's name or text. |

On the 66 cases of the golden set the reports are the same, run at once and one after another (`experiments/efficiency-2026-12/seal.md`).
`agreed_shape` is the shape the person agreed (decision 214); the `names` check takes each of its New names as named, as if the ticket held it, and `checks_something` reads a failure at a New name as below.
`assumptions` are the read's assumptions, which the `literals` check reads; a `SealReport` built without `literals` holds `suitechecks.LITERALS_NOT_MADE`, one built without `absences` `suitechecks.ABSENCES_NOT_MADE`, and one built without `calls` `suitechecks.CALLS_NOT_MADE`, which are `CouldNotBeChecked`.
`requirements` are the sentences of the requirements of the kind `Requirement` the writer was given, alone as an R or changed by the people as a Q, which the `calls` check reads.
Every rule of the `literals` check, with what counts as a text a test uses or expects, is in the docstring of `suitechecks.check_literals`.
On the 30 suites the replay of `experiments/auditor-replay-30` wrote, with the answers as the writer now gets them, the check refuses 3: tox 4048 (two tests of the `"{posargs}"` string form, an assumption, and one expecting `pytest -- tests src`), 4332 (three tests expecting the reader's message) and 4334 (three tests expecting exactly four asterisks); these are the 8 tests `reading-unpassed.md` found the suite's doing, and no other suite is refused.
On the four cases of `experiments/auditor-replay-30/reading-unpassed.md`, measured on 2026-12-03 from the recorded suites and texts with no model call and no code run:

| Case | The suite's fault | #417 (assumptions) | #418 (the stand-in's words) | #419 (the review of the requirements) |
|---|---|---|---|---|
| tox 4048 | Two tests of the `"{posargs}"` string form, an assumption | The seal refuses both tests (`TestsAnAssumption`), one of them also for expecting `pytest -- tests src`, which the ticket writes `pytest -- 'tests' 'src'` (`AssertsAnUnsaidLiteral`); the writer is told the new `REQUIREMENT_RULES` | No settled question of a reader's wording | Not concerned |
| tox 4332 | Three tests expect the reader's error message | No assumption | The writer no longer gets the reader's message, and the seal refuses the three tests (`AssertsAnUnsaidLiteral`); with the answers as they were, the seal refuses none | Not concerned |
| tox 4334 | Three tests expect exactly four asterisks | No assumption | The same, for the four-asterisk URL | Not concerned |
| tox 4388 | Three tests of R2, which the pull request text reversed | Not concerned | Not concerned | A prepared reply that R2 is `Changed`, quoting the pull request's "A `;` keeps its existing rule, ...", is accepted (`quote_from` `PullRequest`), and R2 reaches the writer as a `Q` with the team's words instead of as `R2`; a reply quoting R2's own sentence is refused |

A pattern is also compared with its escapes taken away, and a run of one character is allowed when the ticket or an answer counts it in words ("four asterisks"), so neither refuses a good suite.
Letter case counts, with one exception (issue #510): an expected text that is one word in capitals (`WARN`, `ERROR`) is allowed when the ticket or an answer holds that word as a whole word in any case, since programs print levels and keywords in capitals while a sentence does not.
On conan 20188 of the second replay the first suite expected `"WARN" in output` and the answer was the changelog "Warn when `conan config install` is used after `conan config install-pkg`.", so a suite the reading found right was refused, and the rewrite then broke its own set-up.
A text in lower or mixed case, or of more than one word (a message's wording), still matches only in its own case, and a word inside another word (`WARN` in "warned") is not that word.
`suitechecks.refusal_text(report, output)` is what the writer is told when its suite is refused: every fault with its check, kind, subject and detail, the reason of each check that could not be made, and the last 3,000 characters of that output.
It quotes the tests, so it is never shown to a coding agent.
`seal --base-workspace` runs the four checks of `check_suite` only, not `sentences`.

#### A test that fails only at a New name (issue #506)

On zarr-python 4385 of the second replay the ticket's own case, opening a `>u1` array, already worked on the base, so the writer's two tests of it were guards, and its two tests of new behaviour called the agreed helper `check_dtype_spec_no_object_codec_v2`.
Run again on its base tree in the task's image on 2026-12-08, both guards passed and both tests of new behaviour failed with `ImportError: cannot import name 'check_dtype_spec_no_object_codec_v2' from 'zarr.core.dtype.common'` and nothing else, and the suite was sealed: its verdicts turned only on whether an attempt defines that name.
So, in `check_seal`, a New name of the agreed shape whose last part neither the ticket nor an answer names as a whole word is the shape's alone, and a failure at it shows nothing of the ticket missing.

| Rule | What it does |
|---|---|
| A failure at the name | A failed or errored case whose traceback in the run's output ends in an error of `shape.errors_at` for that name missing: `ImportError: cannot import name 'X' from 'M'`, `AttributeError: module 'M' has no attribute 'X'`, `ModuleNotFoundError: No module named 'M'`, or for a method the two `AttributeError`s of its class (`shape.FailurePlace.AtTheShape`, the reading the replay's `shape_failures` uses). A case whose traceback the output does not hold fails for another reason. |
| `FailsOnlyAtNewNames` | A fault of `checks_something`, of the whole suite, when the suite has a test of new behaviour, none of them fails for another reason, and at least one fails only at such a name. Tests that fail at the name beside one that fails for behaviour are allowed: they test the agreed name. |
| `AlreadyHoldsOnTheBase` | The ending when the last suite the writer gave, after the one rewrite, is refused only for `OnlyGuards` or `FailsOnlyAtNewNames` (see The pipeline). |
| A name the ticket asks for | Not the shape's alone: on a ticket that says "Add transfer(amount)", a test that fails because `transfer` is missing tests the ticket. |
| Collection | A test file whose top-level import of such a name fails is not collected, which is already the suite's doing (`TestsCouldNotBeRun`): it never counts as a test that fails, and shows nothing holds either. |

The writer is told in `testwriter.AGREED_SHAPE_RULE` that such a test never counts as the test that fails.
Measured on 2026-12-08 with no model call, on the 50 final suites the two replays checked at the seal (20 of `experiments/auditor-replay-2`, 30 of `experiments/auditor-replay-30`), each run once on its base tree in the task's image: only zarr-python 4385 changes.
Its first suite, sealed before, is now refused with `FailsOnlyAtNewNames`; its ending then rests on a rewrite that was not run, `SealableAfterRewrite`, `AlreadyHoldsOnTheBase` or `Refused`.
Every other suite with a name only the shape gives (conan 20163; tox 4048, 4091, 4172, 4213, 4342, 4377 and 4388) has a test of new behaviour that fails for behaviour, and the 4 suites that ended `Refused` have other faults, so they keep their endings.
The same holds with the whole of pytest's output read rather than its last 4,000 characters, and with every New name counted, as for tox 4327's `TomlLoader.to` and 4328's `WheelDistribution.metadata`, whose last parts the tickets use as words.

#### A test that asserts only absences (issue #523)

On conan 20208 of the fixes rerun the one test of new behaviour caught every exception and asserted only that the old YAML error text was absent (`experiments/auditor-fixes-rerun-2026-12-08/reading-sample.md`).
The merged change, the planted change, attempt-1 (which did the opposite of the people's answer) and attempt-2 (which crashed with a `TypeError`) all passed it, and the suite was sealed.
So, in `check_seal`, a test of new behaviour must assert an outcome unless its sentence is itself an absence.

| Rule | What it does |
|---|---|
| An absence | An `assert` of `not ...`, of a comparison whose operators are all `not in`, of `all(...)` or `any(...)` of such an element, or of an `and` or `or` of absences; `assertNotIn`, `assertNotRegex`, `assertFalse`, `assertNoLogs`, `assert_not_called` and the like; `pytest.fail`, `self.fail` or `raise AssertionError` inside an `except` clause, which says an exception is not raised. |
| An outcome | Any other `assert` (`!=`, `is not None` and `== ""` among them), `pytest.raises`, `pytest.warns`, any other call whose name starts with `assert` and is not a function of the file, a keyword argument whose name starts with `assert` and is not `False` or `None` (conan's `client.run(..., assert_error=True)`), and a `fail` or `raise AssertionError` outside an `except` clause. |
| Where they are found | The test's body, and once each, every function of its file it calls by name and every method of its class it calls through `self.` or `cls.`; never a fixture or another file. |
| `AssertsOnlyAbsences` | A test of new behaviour with no outcome, which includes one that only calls the code or catches every exception and asserts nothing else, whose sentence does not state an absence. Guards may assert only absences. |
| Its sentence | The text of the answer its `Checks the answer on:` line names (`R1` is the ticket's sentence, `Q1` the settled answer with the people's words); a test that names no known answer has none. |
| A sentence that states an absence | `suitechecks.states_an_absence`, by script, with spans in backticks taken away: it holds `no`, `never`, `nothing`, `cannot`, `left out`, a word ending in `n't`, a form of `stop`, `drop`, `skip`, `omit`, `remove`, `exclude`, `hide` or `suppress`, or a `not` that is not followed by an article, a demonstrative, a possessive, `only` or `just` (a `not` after a form of `be`, `do`, `have` or a modal always counts). "a `conanconfig.yml` file, not a `conanfile.py`" contrasts and does not count, and nor does a sentence that only reports what fails today. |

The writer is told in `testwriter.REQUIREMENT_RULES` that such a test is refused, and `refusal_text` names the test on a rewrite.
Measured on 2026-12-08 with no model call and no code run, on the 59 stored final suites with files of the second replay (`experiments/auditor-replay-2/out`, 20), the first replay (`experiments/auditor-replay-30/out`, 30) and the fixes rerun (`experiments/auditor-fixes-rerun-2026-12-08/out`, 9), each with the answers its writer was given: only conan 20208 of the fixes rerun changes.
Its suite, sealed at the first attempt, is now refused with `AssertsOnlyAbsences`; its ending then rests on a rewrite that was not run, `SealableAfterRewrite` or `Refused`.
Three tests assert only absences and are let through by their sentence, each read and found right: sentry-python 6692's two tests of Q1, "drop None values, not set on span", which assert the attributes are gone, and tox 4322's test of "tox must not write state through a cache path that resolves outside the work directory", which asserts the file was not made.
Without the bare `not` and `drop` the first two would be refused; without the keyword rule conan 20266's test that runs `workspace create` with `assert_error=True` would have no outcome, and only its sentence's "stop" would let it through.
The 28 suites of the replays' pilots and side runs (the `out-moved-*`, `out-pilot-3`, `check-417`, `check-436` and `dry-check` folders, and the two pilots of `experiments/auditor-replay-30-2026-11`) give no fault either; tox 4377's pilot test of "removes group write" is let through by `remove`.

#### A failing call made only in guards (issue #530)

On conan 20208 of the second fixes rerun the requirement step listed both of the ticket's failing calls, and the writer made both, but only in guards that assert a `ConanException` and an unchanged lockfile (`experiments/auditor-fixes-rerun-2-2026-12-08/reading.md`).
The ticket's own crash is a `ConanException` too, so the base passed them, and so did the planted change, which brings the crash back on `app/conanfile.py`; the suite was sealed at the first attempt.
A guard passes on the code as it is, so a guard that makes a call the ticket shows failing passes the failure itself.
So, in `check_seal`, each such call must be made by a test of new behaviour too.

| Rule | What it does |
|---|---|
| A failing call | `suitechecks.failing_calls`: a span between backticks in a requirement the writer was given whose first word, split as a shell splits it, is a console script the base workspace declares (`declared_programs`: `[project.scripts]` or Poetry's `scripts` of `pyproject.toml`, `console_scripts` of `setup.cfg`, a `'name=module:function'` text of the `'console_scripts': [...]` list of `setup.py`), with another word after it that is not a placeholder (`<path>`, `{name}`, `$HOME`, `...`). The sentence, with its spans taken away, holds `crash`, `fail`, `failure`, `error`, `exception`, `traceback` or `broken`, and not `as expected`. |
| Makes | One call in the test, or in a function of its file it calls by name or a method of its class it calls through `self.` or `cls.`, has as positional arguments the call's words after the program, in order, with other words between them allowed (`-nr`, `--lockfile-out`). The program is left out, since a test runs the command through the code (`Cli(api).run([...])`, `client.run("...")`). |
| A test's words | A text split as a shell splits it, a number as written, the elements of a list or a tuple, `list(x)`, `str(x)`, `Path(x)`, the one value the function assigns to a name, and the words a helper's caller gives each of its parameters (`*args` too), up to 4 helpers deep. A path joined with `/` or `os.path.join` whose last part is a text is a path with folders that ends in that file name. Anything else is a computed word, as is a word of an f-string with a value in it and a name the function never assigns, such as a fixture. |
| The same word | The same text; any word for a placeholder; for a path with folders, a path with folders that ends in the same file name, since a ticket's `path/to/conanfile.py` is made in a test's own folder. A file name alone is only that file name, so `conanfile.py` and `app/conanfile.py` are two calls (#522). |
| MayMake | The call's words are there in order only if computed words stand for some of them, and at least one of them is read. |
| `FailingCallOnlyInGuards` | A guard Makes the call, and no test of new behaviour Makes or MayMake it. Its subject is the call as the ticket writes it, and its detail the guards that make it. |
| Not decided | A call no test makes, and a call a test of new behaviour may make through a computed word, give no fault; a fixture is not followed; a call written as a function, `open_array(path, mode="r")`, is not read, since no stored ticket lists one and its receiver, which no script can match, often decides the failure (zarr-python 4402's `keys()`). |

The writer is told in `testwriter.REQUIREMENT_RULES`, after the case rule of #522, that a suite in which such a call is made only by guards is refused, and `refusal_text` names the call on a rewrite.
`tests/test_failing_calls_at_the_seal.py` holds a copy of conan 20208's sealed suite, which the check refuses for both calls:

```
FailingCallOnlyInGuards on conan lock upgrade-config --update-config-requires 'whatever/*' conanfile.py: tests/test_lock_upgrade_config_path.py::test_conanfile_py_name_alone_is_not_a_config_definition
FailingCallOnlyInGuards on conan lock upgrade-config --update-config-requires path/to/conanfile.py: tests/test_lock_upgrade_config_path.py::test_path_with_folders_to_conanfile_py_is_not_a_config_definition
```

Measured on 2026-12-08 with no model call and no code run, on the 61 stored final suites with files of the first replay (`experiments/auditor-replay-30/out`, 30), the second replay (`experiments/auditor-replay-2/out`, 20) and both fixes reruns (`experiments/auditor-fixes-rerun-2026-12-08/out`, 9, and `experiments/auditor-fixes-rerun-2-2026-12-08/out`, 2), each with the requirements its writer was given and the programs its base tree declares (`conan`, `tox`, `zarr`, moto's `moto_server` and `moto_proxy`, and none for sentry-python): only conan 20208 of the second fixes rerun changes.
Its suite, sealed at the first attempt, is now refused with the two faults above; its ending then rests on a rewrite that was not run, `SealableAfterRewrite` or `Refused`.
The reading found that refusal right: a test that asserts, beside the `ConanException`, that the message is not the ticket's YAML error fails on the base and the planted change and passes the merged change.
Four other suites list a failing call and keep their state, each read and found right: conan 20265 and 20266 of the second replay make `conan workspace create` in tests of new behaviour (20266's sentence "should stop on the first error" is listed for its word `error`, and its tests of new behaviour make the call); conan 20208 of the first fixes rerun makes its one call in its test of new behaviour, which #523 refuses; and the second replay's conan 20208 lists none, since its sentence says the call "fails on unresolved url as expected".
The 17 suites of the replays' pilots and side runs (`out-moved-*`, `out-pilot-3`, `check-417`, `check-436`, `dry-check`, and the two pilots of `experiments/auditor-replay-30-2026-11`) give no fault; in one of the second replay's moved runs of conan 20208 a guard and two tests of new behaviour may make `path/to/conanfile.py` only through a computed path, so nothing is refused.

### The pipeline

`pipeline.write_suite(ticket, repo, base_workspace, calls, answer, runner)` goes from a ticket, the repo's name (`owner/name`) and the code before the change to a suite that passed the checks at the seal.
It seals nothing and writes no file; the base workspace is never written to.
`calls` is a `pipeline.ModelCalls`, one `ModelCall` per kind of call (`prepare`, `requirements`, `reading`, `grouping`, `writing`), so a caller can bind each to its schema in `pipeline.CALL_SCHEMAS`.
`answer` answers the questions asked: the stand-in in the replay.
In use a person answers, and the jobs call `read_ticket` and `write_from` with the person's answers in between (see The two steps under Contracts).

| Step | What it does | What a script checks of the reply before it is used |
|---|---|---|
| `Prepare` | `ticketread.prepare`: one call for the links to a document outside the repo on which the behaviour depends, the places where the ticket offers more than one acceptable outcome, and the files to read. When the ticket holds a link that does not lead into the repo, the prompt also says that a link to a reproduction of the fault is evidence, not such a document, unless the right result can be learnt only from it (`ticketread.REPRODUCTION_IS_EVIDENCE`, issue #505); for any other ticket the prompt is as before. | The reply is exactly the shape of `PREPARE_SCHEMA`. Each link is found in the ticket and leads into the repo on no GitHub host (github.com, raw.githubusercontent.com, codeload, media, the API's `/repos/`, GitHub Pages). Each alternative's quote is whole sentences or a whole line of the ticket (`ticketread.is_a_sentence_of`), and has at least two different outcomes. A file not in the repo is named in `files_not_in_the_repo`, and those after the limit (12) in `files_over_the_limit`. |
| `Requirements` | `ticketread.requirements`: one call for the ticket's requirements, each `Requirement` or `Example` (a sentence the ticket gives only as one possible form). | The reply is exactly the shape of `REQUIREMENTS_SCHEMA`. Each sentence is whole sentences or a whole line of the ticket, or starts a sentence and stops before its end and is given whole (`ticketread.completed_sentence`), and none is listed twice; one that is neither refuses the whole reply. |
| `Reading` | Three readings, `reader-1` to `reader-3`, each one call of `questions.read_ticket` on the ticket and the repo notes, with one prompt for all three. Asked one after another; on Foundry the three requests go to the provider together, the second and third reading the first's prompt from the provider's cache (`pipeline.CALL_REPEATS`, The model adapter). | As `questions.parse_reading`. A reading that fails is named and ends the read `StepFailed` once all three were asked: without it the questions are not known (review of 2026-12-12, A8). Every reading is still asked, since a copy sent ahead and never asked for would never be counted in the ledger. |
| `Grouping` | `questions.group_by_meaning` of the three readings, only when all three were read. | The reply only arranges ids, as before. One refused, or a call that fails, ends the read `StepFailed`. |
| `Answers` | `questions.questions_for`, then `answer` with the questions asked. | One answer per question, each of the three forms of `standin.Answer`, a choice on offer for `AChoice`, and every answer that is not `Nothing` resting on a quote. `NotTried` when no question is asked. |
| `RequirementChanges` | Only when `write_suite` is given `review_requirements` (the replay, issue #419): it is called once with the requirements of the kind `Requirement`. | One `standin.RequirementChange` per requirement, in order, with its sentence, and a quote with `quote_from` for `Changed` and `Dropped`. `NotTried` when there is no requirement. |
| `Writing` | `testwriter.writer_answers`, then `testwriter.write_tests_for_requirements`, then `suitechecks.check_seal`; once more, told why, when either refuses the suite, and never when a check at the seal could not be made. | The writer's own checks of `write_tests_with_claims`, then the eight checks at the seal. |

The repo notes are `ticketread.notes` of the files `prepare` chose and the ticket, from the outline `prepare` was given and `ticketread.sources` of the base workspace, up to 90,000 characters of source.
Every file that fits whole is shown whole first, in `prepare`'s order, as before issue #483.
Then each file that did not fit is shown in part if a part fits the room left, headed `only in part` and named in `RepoNotes.shown_in_part`; a file of which nothing fits is named as left out for size.
A part's first line says that only part is shown, the file's length and the limit, what is shown, and each name the ticket writes whose source did not fit.
Then, as far as they fit, in this order of choice: the source of each top-level function or class, and each method of a top-level class, whose name the ticket writes (case and `_` ignored, so `RunTask` names `run_task`), headed by its line numbers; and the file's public functions, classes and methods in the form of the outline, given before those sources.
On moto 10070 the readings and the writer now get 18,982 characters of `moto/ecs/models.py` (96,152 in all): its public names and the source of `Cluster`, `CapacityProvider` and `EC2ContainerServiceBackend.run_task`; before, nothing of it.
Of the 22 cases of the second replay that reached the readings, 14 get a part of a file that was left out whole, and no file shown whole before is shown otherwise.
`outline` lists every Python module that is not a test with its public functions and classes, and names each file or folder that cannot be read.
`prepare` and the writer get `ticketread.outline_within` of it, at most 150,000 characters (`DEFAULT_MAX_OUTLINE_CHARS`, issue #480).
An outline under the limit is given word for word, so a prompt on a small repo is byte for byte as before.
One over it is shortened to the first state of the table below that fits, and its last line says to what limit and what was left out, with the count.
The state is `SuiteResult.outline`, `TicketRead.outline` and `outline` in the replay's `case.json`.
A module the outline leaves out may still be chosen, since `prepare` checks a path against the sources, not the outline.

| `OutlineState` | What the outline holds |
|---|---|
| `Whole` | Every line of `outline`. |
| `WithoutMethods` | The modules, and their public functions and classes, without the methods. |
| `ModulePaths` | Only each module's line, and each file or folder that could not be read. |
| `NearestModulePaths` | Only the module lines ranked by how many words of the ticket are words of their path or of the names of their public functions, classes and methods (camel case and `_` split, `py` left out), ties in path order, as many as fit, listed in the outline's order. |

Why 150,000 characters, measured on 2026-12-08 on the base trees of both replays:

| Repo | Outline, characters | State at 150,000 |
|---|---|---|
| tox (23 trees) | 33,126 to 38,405 | `Whole` |
| sentry-python (7) | 69,832 to 70,520 | `Whole` |
| conan (17) | 93,895 to 94,663 | `Whole` |
| zarr-python (7) | 116,382 to 126,315 | `Whole` |
| moto (6) | 1,009,218 to 1,031,359; 257,433 without methods; 58,704 as paths | `ModulePaths` |

The limit is above every repo but moto, with room for zarr's growth, and a case whose outline is at the limit is estimated at about $1.90 with one rewrite (conan 20208's $1.62 plus 56,000 more characters in three calls at 2.42 characters a token and $4 per million input tokens), under the vault's $3.00 a task.
On moto 10070 the prepare prompt goes from 1,011,343 to 60,620 characters and the first writing prompt from 1,085,013 to 134,290; the case's calls, priced as recorded, go from $4.06 to an estimated $1.23 with one rewrite.

| `StepState` | Meaning |
|---|---|
| `Done` | The step gave what it gives. |
| `ReplyRefused` | The script's checks refused the reply, or the answers were not one per question. |
| `ReplyUnusable` | The call raised `model.ModelReplyUnusable`. |
| `BudgetSpent` | The call raised `model.BudgetSpent`. |
| `CallFailed` | The call raised any other exception, named in the detail. |
| `NotTried` | The step had nothing to work on. |

| `SuiteEnding` | Meaning |
|---|---|
| `Sealable` | The writer's first suite passed every check at the seal. |
| `SealableAfterRewrite` | Its one rewrite did. |
| `Refused` | Neither did. |
| `ChecksCouldNotBeMade` | A check at the seal could not be made for a reason that is not the suite's own doing: the base workspace is missing or cannot be copied, the program that runs pytest failed, or the run timed out. The attempt's report gives each reason, and no rewrite is asked for. A run that could not run because pytest could not collect the suite, or because a test file's path was refused, is the writer's doing (`runner.RunCause`): that attempt is `TestsCouldNotBeRun` and the suite is written once more. |
| `NotAuditable` | The ticket rests on a document outside the repo (`ticketread.Auditable.RestsOnAnOutsideDocument`, decision 209). |
| `NothingToTest` | No requirement given to the writer and no settled question, so no suite was written. |
| `AlreadyHoldsOnTheBase` | Neither suite was sealable, and the last one the writer gave was refused at the seal only for `OnlyGuards` or `FailsOnlyAtNewNames` (issue #506): every guard passed on the base workspace and every test of new behaviour failed there only at a New name of the agreed shape. The tests show nothing of the ticket missing, so, as for `NothingToTest`, nothing is sealed. A suite with a test of new behaviour that passes on the base stays `Refused`, since that test may be the writer's mistake. |
| `StepFailed` | `Prepare`, `Requirements`, a `Reading`, `Grouping`, `Answers`, `RequirementChanges` or `Writing` did not end `Done`; the first step of `steps` that did not end `Done` says which and why (after a failed reading the other readings are still asked, so it need not be the last). |

The `SuiteResult` carries what each step gave: `steps`, `prepared`, `notes`, `requirements`, `readings`, `questions` (each with what became of it), `assumptions`, `answers` (what the writer was given), `withheld` (each `pipeline.WithheldRequirement`), `requirement_changes` (each `standin.RequirementChange` of the step `RequirementChanges`, empty when it did not run), `overruled_assumptions` (each `pipeline.OverruledAssumption` the writer was not given), `attempts` (each with the writer's own refusal or the `SealReport`, and what it was told), the final `files` and `tests` (each with its basis and role).
`SuiteResult.examples_not_exact` gives the Example sentences not settled as exactly this form, and `unsettled_examples` those not settled at all.

| `AttemptState` | Meaning |
|---|---|
| `RefusedByTheWriter` | The writer's own checks refused the suite. |
| `RefusedAtTheSeal` | The checks at the seal were made and found faults (`FaultsFound`). |
| `TestsCouldNotBeRun` | The run on the base workspace could not run because of the suite itself: pytest could not collect it, or a test file's path was refused. |
| `ChecksCouldNotBeMade` | At least one check at the seal could not be made for another reason (`CouldNotBeChecked`); the report says why. |
| `HeldAtTheSeal` | Every check at the seal held (`AllHeld`). |

#### The questions

`questions.questions_for(alternatives, requirements, topics, limit)` gives the questions in this order, the first `limit` (3 in the pipeline) asked and the rest named as over the limit.

| `QuestionKind` | From | Choices |
|---|---|---|
| `TicketOffersAChoice` | An alternative of `prepare`. | Its outcomes. |
| `Example` | A requirement of the kind `Example`. | "The software must give exactly this form." and "Any form that says the same is acceptable." |
| `ReadingsDiffer` | A point on which the readings chose differently. | The readings' choices. |

The points on which the readings agree, and those only some raised, are `assumptions`: they are listed and given no test (decision 210).
A question ends `Settled` (answered `AChoice` or `SomethingElse`), `NobodySettledIt` (answered `Nothing`) or `OverTheLimit` (`pipeline.Asked`).

The writer is given the requirements of the kind `Requirement` as `R1`, `R2`, ... with the basis `Stated`, and the settled questions as `Q1`, ... with the basis `Answered` and the person's own words (`testwriter.writer_answers`).
A question settled as `SomethingElse` is given with the person's quoted words only (`testwriter.SettledOtherwise`): the stand-in's own sentence of what was chosen stays in the record and reaches no prompt of the writer.
In `write_suite`, whose answers are the stand-in's, a `ReadingsDiffer` question settled as `AChoice` is given as its topic and the quote only (`testwriter.SettledInTheirWords`, issue #418): the choice is a reader's wording, which the quote may not support in every detail (tox 4332's message, 4334's four asterisks), so it stays in the question's record.
The topic is a reader's too, so in `write_suite` it and the topic of a question settled as `SomethingElse` reach the writer with each text between quotes or backticks replaced by `[a wording withheld]` (`testwriter.topic_without_quoted`).
A person was shown the topic whole and answered it, so in `write_from` the topic of a question a person settled as `SomethingElse` reaches the writer whole, with their words (review of 2026-12-12, A7): cut, the topics "What `transfer(0)` returns" and "What `transfer(None)` returns" both read "What [a wording withheld] returns", and the writer could not tell which call each answer is about.
The same text is the sealed suite's behaviour, which `job-seal` gives the coding agent.
A choice of the other kinds is the ticket's own outcome or the auditor's fixed wording of an example, never a reader's, and is given with the quote as a `SettledQuestion`.
`write_from` called by itself takes a person's answers, whose choice is their own, and gives the choice with the quote (`testwriter.SettledQuestion`).

Each answer's text reads as whole sentences (issue #606): the topic, or a changed requirement's sentence, ends with a full stop unless it already ends with `.`, `?` or `!`, and so does a choice; a colon at the end becomes that full stop.
A `SettledQuestion` whose quote is its choice, white space squeezed, and which has no subject, as every choice a person picks is, reads `<topic>. The people of the change chose this answer from the choices on offer: <choice>.`, never "In their words", since the person picked those words and did not write them.
Any other answer gives the quote as `In their words: "<quote>"`.
In round 2 (`experiments/round2-2026-12-09`) a picked choice read `Message when the task has ended The people of the change settled it: Say that ... In their words: "Say that ..."`, with the topic run into the sentence and the choice repeated as the person's words.
A requirement the replay's stand-in found `Changed` is given after the settled questions as a further `Q` with the ticket's sentence and the people's words (`testwriter.ChangedRequirement`), and not as an R; one found `Dropped` is not given at all.

A quote keeps its subject (issue #511).
When the stand-in's quote starts on an item of a list or a row of a table, `testwriter.subject_of` finds the line that says what it is about, in the first text people wrote that holds it: the list's parent item, or the line above the list that ends with `:` or is a heading, or the table's header row.
It is `standin.Answer.subject` and `standin.RequirementChange.subject`, and the writer is given `In their words, under "<subject>": "<quote>"`.
On zarr-python 4402 the quote "drops names that are empty or still contain `/`;" was an item under "`list_dir` now:", and the writer, given the item alone under the topic "Effect on group keys()/members", tested `Group.keys()` on a `MemoryStore` while the change is in `FsspecStore.list_dir`.
A paragraph before a loose list is not a subject, so such an item keeps none, and a pronoun's subject in an earlier sentence is not found.
A requirement's sentence gets no subject: it is of the ticket, which the writer is given whole.

The readings' assumptions reach the writer (issue #507), after the rules, as `testwriter.ASSUMPTIONS_RULE` and one line `<topic>: <choice>` each, with every quoted text replaced by `[a wording withheld]` as for a topic, so a reader's wording is never given to copy and the `literals` check still refuses a test that uses it.
The rule: write no test of an assumption, guard or not, beyond what an answer states, and never assert the opposite of one; where one says a behaviour changes, today's behaviour on that case is not a guard.
On zarr-python 4288 all three readings expected an explicit `fill_value=None` to change, and the writer, never shown that, sealed a guard that it keeps the source's 42, which the issue calls "the exact inverse"; that one guard turned the sealed verdict around on the merged change and four attempts.
No script checks a guard against the assumptions (Known issues, "No script checks a guard against the assumptions").

A question nobody settled gets no test, as an assumption gets none (review of 2026-12-12, A9).
Before, a point the readings disagree on that the limit left unasked, or that the person answered with nothing, reached the writer as nothing at all, while an agreed point was guarded; in the two replays 7 of 55 tickets had such points over the limit, 14 in all.
Each question `NobodySettledIt` or `OverTheLimit` reaches the writer after the assumptions as `testwriter.UNSETTLED_RULE` and one line `<topic>` each: write no test of it, guard or not, beyond what an answer states, since a change may take any outcome for it.
A `ReadingsDiffer` topic is given with each quoted text replaced by `[a wording withheld]`, as an assumption's is; a topic of the other kinds is the ticket's own words and is given whole.
`ANSWER_WINS_RULE` follows either list when an answer is `Answered`.
The `literals` check at the seal reads their topics with the assumptions', so a test that uses a reader's quoted wording of such a point, which neither the ticket nor an answer holds, refuses the suite.
`job-start` names each question over the limit to the person (`over_the_limit`, The jobs), and the connector writes them in the chat after the questions.

An answer wins over an assumption (issue #521).
On conan 20208 all three readings assumed that a `conanfile.py` path makes the command read the `conanconfig.yml` beside it; the people changed R1 with "Make `conan lock upgrade-config`'s `path` argument point to a `conanconfig.yml` file, not a `conanfile.py`.", and the writer was told both to test that answer and never to assert the opposite of the assumption.
Two parts, one a script decides and one the writer is told:

| Part | What it does |
|---|---|
| Dropped by script | `pipeline.overruled_assumptions` drops an assumption whose topic holds a name of code (`pipeline.code_names`: a file, a dotted name, an identifier with `_`, a path, or an option starting `--`) that the sentence of a requirement the replay's stand-in found `Changed` or `Dropped` and the people's words it rests on both hold: the readings read that sentence as the ticket wrote it, and the people settled it otherwise. A settled question is not used: the grouping already put every assumption apart from it, and on zarr-python 4288 of the fixes rerun the question "Explicit fill_value=None" shares `fill_value` with six assumptions about other cases, such as the default when data is a zarr Array. The writer never sees a dropped assumption; `SuiteResult.assumptions` and the `literals` check at the seal keep it, and `SuiteResult.overruled_assumptions` names it with the point and the name. |
| Told to the writer | When an assumption reaches the writer and an answer is `Answered`, `testwriter.ANSWER_WINS_RULE` follows the list: where a point and an answer disagree, or a point is about a case an answer settles, the answer wins. With no assumption, or only `Stated` answers, the prompt is as before. |

What the script cannot tell: an answer that contradicts an assumption about another case, a case named only in words ("a recipe file"), or a name with no `.`, `_` or `/` (`FsspecStore`); and the reader's choice is never read, only its topic.
Those are left to the rule.

A limit is tested on both sides (issue #524).
`testwriter.limited_answers` names the answers whose own words hold "only when", "only if", "only where", "unless" or "except" as whole words, outside backticks: a `Stated` answer's sentence, and an `Answered` one's text after "In their words", or after "chose this answer from the choices on offer:" for a choice the person picked, so a reader's topic never counts.
For those the prompt adds `testwriter.limit_rule`: test a case the limit includes, and the nearest cases it excludes, where the behaviour must not happen.
A nearest excluded case is the included case with only what the limit is about changed and the rest kept: for a shape, unit axes added, moved or removed; for a condition, that one condition flipped (issue #531).
The writer is asked for more than one such case.
A test of the excluded side that today's code already passes is a guard, and counts as the limit's test only if it uses a nearest case.
On zarr-python 4316 Q1 reshapes a value "only when `value.shape` is `sel_shape` minus zero or more unit axes", every test used a value that fits, and three attempts that reshape any value of the right size passed the sealed tests and failed the team's.
In the second fixes rerun the first wording, "as near to the included one as the answer allows", reached the writer, which tested `(2, 3)` and then `(6,)` for a `(3, 1, 2)` selection as guards; every tree refuses those, while `(3, 2, 1)`, a unit axis moved, is accepted by those three attempts (`experiments/auditor-fixes-rerun-2-2026-12-08/reading.md`).
With no such answer the prompt is as before; whether such a word limits the behaviour its answer is about, and which case is nearest, no script can tell.

On tox 4048 the writer applied the subjectless R1 ("I would expect it to pass the values as separate arguments") to the `"{posargs}"` string form on its own, because the ticket's own case already passed on the base code and a suite needs a test that fails there; on conan 20208 it tested a folder no one named instead of the ticket's own failing `path/to/conanfile.py` call (issue #497).
So the second rule of `REQUIREMENT_RULES` is the case rule, stated as steps to follow rather than as a principle: test each answer on the call, command, input, file or store the answer or the ticket gives for it, with the same kind of input (a file, not a folder; the store or transport it uses, not another one); where the ticket shows calls that go wrong today, each of them is made as the ticket writes it by at least one test of new behaviour, also when two fail the same way and an answer quotes only one (issue #522: conan 20208's one test made the call its answer quoted, `conanfile.py` alone, and a change that broke `path/to/conanfile.py` passed); where the case already holds, its tests are guards; never apply an answer to a case neither it nor the ticket names; and a guard, too, checks only a case its answer is about.
The `calls` check at the seal refuses a suite that makes such a call only in guards (issue #530, above).
Another rule says a text a test expects comes word for word from the ticket, an answer, or the file's own inputs.
The `literals` check at the seal refuses an expected text that breaks the second rule, but finds a break of the first only through a quoted literal of an assumption's topic that neither the ticket nor an answer holds, and no script check of it refuses only bad suites (Known issues, "No script checks which case a test applies its sentence to").
An `Example` is never given as an R: it comes back only as a settled question.
A test may hold the literal of an `Example` only when it was settled as "The software must give exactly this form." (`SuiteResult.examples_not_exact`).
A requirement of either kind whose sentence overlaps the quote of a choice the ticket offers (one holds the other, with white space squeezed) is never given by itself and is not an `Example` question: when the choice is settled the writer gets the settled answer and not the requirement, and otherwise the writer gets neither and `SuiteResult.withheld` names the requirement with the choice's quote and what became of its question (`pipeline.WithheldRequirement`).
Its prompt adds the rules of `testwriter.REQUIREMENT_RULES`: a test for every answer and for nothing else, each naming its answer and never `Checks the ticket.`, asserting on what a user sees, a guard in every test file that shares its set-up, a test of new behaviour that fails on today's code because the behaviour is missing.
Only when the suite is checked and judged under the split runner (`testwriter.CodeRuns.Apart`, from `job-seal --runner split`) does the prompt add `testwriter.SPLIT_RULE`: the code under test runs in another process with no network, so a test never starts a server or listens on a port on the test's side for the code to call, and makes what the code must reach through the code's own modules, such as `module.socket.socket()` (issues #451 and #459, `tests/test_writer_knows_the_split.py`).
The rule recommends no call that `behaviour_faults` refuses as `PatchesInternals` in every mode, such as `monkeypatch.setattr` (review A11).
It also says that the code's working folder is its own copy of the repo, and that a test that changes its own working folder (`monkeypatch.chdir`, `os.chdir`, `os.fchdir`, `contextlib.chdir`) is refused: under `CodeRuns.Apart`, `write_tests_for_requirements` refuses such a test as `ChangesWorkingFolder`, since the code never sees the change and the test would fail a correct change (review A15).
A variable a test sets or removes in its environment does reach the code (The split runner), so the rule says nothing of it.
It also asks, where the ticket allows it, that work the code does on a thread or a queue it starts be driven inside one of the test's calls to the code, not waited for by sleeping or polling; the judge serves a call from the change's own thread either way (The wire), so nothing depends on the writer following it (issue #611).
Under `LocalRunner` and `ContainerRunner` (the replay, and `job-seal --runner container` or `local`) the code runs in the tests' process, the rule is false, and the prompt is as it was before issue #451.
`testwriter.tests_of` gives each test's basis: `Stated`, `Answered`, or `Unnamed` for a test that names no answer or more than one.

#### The stand-in for a person

`standin.answers(questions, written_by_people, ask)` is for the replay of merged pull requests only.
In use a person answers.
One call reads what the people of the change wrote, never the ticket, and says for each question `AChoice` (a choice on offer), `SomethingElse` (settled as none of them, with its own sentence of what) or `Nothing`.
The reply must be exactly the shape of `standin.STAND_IN_SCHEMA`, with every question once; every answer that is not `Nothing` rests on a quote that is, with white space squeezed, whole sentences or a whole line of one text people wrote (`ticketread.is_a_sentence_of`, the check a requirement passes), and `quote_from` names the `HumanTextKind`s of the texts that hold it.
Any other reply raises `standin.StandInRefused`.

`standin.requirement_changes(requirements, written_by_people, ask)` is for the replay only too (issue #419), where the auditor's ticket is the issue and a rule the team reversed in its pull request text (tox 4388) would otherwise never reach the suite.
One call, held to `standin.REQUIREMENT_CHANGES_SCHEMA`, says of each requirement `Unchanged`, `Changed` or `Dropped` (`standin.RequirementFate`), with every requirement `r1`, `r2`, ... once.
A `Changed` or `Dropped` one rests on a quote that is whole sentences or a whole line of one text people wrote that is not of the kind `Issue`, by the check of `answers`, and that is not also whole sentences of the issue or the requirement's own sentence, since words a pull request copies from the issue change nothing; any other reply raises `standin.StandInRefused`.
`cases.replay` gives it to `write_suite` as `review_requirements` only for a case whose ticket is the issue, and only when `ReplayCalls.requirement_review` is a call (`stand_in_requirements` in `calls.jsonl`); a ticket that is the pull request's own text already holds what the team settled.

### The deliberate edits

`alterations.run_edits(suite, base_workspace, changed_workspace, runner, timeout_s, max_edits=200)` first decides the suite on the changed workspace.
When the verdict is `Passed` it makes one copy of the changed workspace per edit, each with exactly one small edit to code the change added, and runs the sealed tests on each copy.
`certify --base-workspace` runs it and records the result on the certificate.
`alterations.run_edits_after(..., verdict, budget=EditsBudget(max_edits, deadline, workers, clock), reached, progress)` does the same for a verdict already reached; `job-judge` uses it (issue #467).

| How the edits run | Rule |
|---|---|
| Reached | `reached` is the `files_opened` of the sealed run on the unedited change (The runner, below). An edit of a file no process of that run opened is `NotReached` and is not run: the run never read the file, so the edit cannot change an outcome. `None`, which every runner but the split runner gives, runs every edit. |
| Limit | Of the edits that may run, only the first `max_edits` in the report's order run; the rest are `NotRun`. |
| Workers | Up to `workers` edits run at once, never more than the processors this process may use (`alterations.available_processors`), each on its own copy with its own runs. Under a split runner whose judge shares the host (`JudgeSide.SharedHost`, The split runner, below) they run one at a time, since two runs at once could meet there at a fixed path or port and so make an edit `Noticed` (issue #570). |
| Where each run stops | Each edit's run stops after its first sealed test that is `Failed` or `Errored` (`runner.StopAt.FirstFailure`: pytest's `-x`, in the judge's pytest under the split runner), since one such test already makes the edit `Noticed` (issue #601). The sealed run on the unedited change is never stopped early (`verdict.decide`), so the verdict and its outcomes are those of every test. The one difference this makes: an edit caught by a test whose later test would have run past `edit_timeout_s` or the time budget is `Noticed`, where it was `TimedOut` or `NotRun`; edits that then fit within the budget run. |
| Each edit's time | Each run is stopped after `timeout_s`, and a run stopped so is `Noticed`; but with `edit_timeout_s`, which `job-judge` gives as `jobs.edit_timeout` (3 times what the sealed run on the change took, plus 30 seconds, never more than `--timeout`), each run is stopped after that and a run so stopped is `TimedOut`, since the machine's load alone can meet a limit that short. |
| Compiled code | Every copy a runner or a proof runs leaves out every `__pycache__` folder and every `*.pyc` (`runner.copy_without_compiled`, issue #476, decision 215): Python would otherwise load an unchecked hash-based `.pyc` without opening the `.py`, or a sourceless `.pyc` with no `.py`, and run code no one can read. A module that exists only compiled fails to import, so its change does not pass. |
| Time budget | No edit starts once `deadline` (a time of `clock`) has passed; an edit still running then is stopped when it comes and is `NotRun`, never `Noticed`. |
| Progress | `progress` gets one line when the edits start, one every 20 edits and one at the end: states, counts and seconds, never a test's name or text. |

| What | Rule |
|---|---|
| Where | Every `.py` file of the changed workspace that differs from the file of the same path in the base workspace. A file the base lacks is all added. |
| `Removed` | A simple statement with at least one added line is taken out, or replaced by `pass` when it is alone in its block. |
| `Negated` | A condition with at least one added line becomes `not (...)`: the test of `if`, `elif`, `while`, a conditional expression and `assert`. |
| Never edited | A docstring, `pass`, a comment, the `def` and `class` lines, a compound statement as a whole, and the sealed suite's own files. |
| `left_out` | A file the change adds or changes that pytest collects as a test file (`test_*.py`, `*_test.py`). Named, not edited: the judge never runs the repo's own tests, so an edit of one could only be `Unnoticed` (#467). |
| `not_edited` | Every other path the change adds or changes where no edit can be made: a file that is not `.py`, a Python file that is not UTF-8 or does not compile, one too deeply nested to parse or walk (issue #670), a file that cannot be read, a file whose path in the base or the changed workspace resolves outside that workspace (it is not read, issue #464), a symbolic link the base does not have as the same link. Named, not edited. |

| `EditState` | Meaning |
|---|---|
| `Noticed` | A sealed test that passed on the unedited change does not pass on the copy, or the run on the copy timed out or could not run. |
| `Unnoticed` | Every sealed test still passes on the copy. |
| `NotRun` | The limit `max_edits` was reached before this edit, or the time budget ended before its run did. |
| `NotValidPython` | Python refuses to compile the edited file, so the edit was not run and does not count towards the limit. |
| `NotReached` | No process of the sealed run on the unedited change opened the edited file, so the edit was not run and does not count towards the limit. It is neither caught nor missed; the certificate counts it as `not_reached`, a key written only when it is not 0. |
| `TimedOut` | The run on the copy was stopped by `edit_timeout_s` before any sealed test failed. It is neither caught nor missed; the certificate counts it as `timed_out`, a key written only when it is not 0. |

| `EditsState` | Meaning |
|---|---|
| `Ran` | The verdict was `Passed` and the edits ran, each with its own state; those past the limit are `NotRun`. |
| `TimeBudgetReached` | As `Ran`, but the time budget ended before every edit up to the limit had run, so the rest are `NotRun`. The verdict stands. |
| `NothingToEdit` | The verdict was `Passed` and the change adds nothing that is edited. |
| `NotRunVerdictNotPassed` | The verdict on the unedited workspace was not `Passed`. |
| `NotRunNoBaseWorkspace` | No base workspace was given. Only the command line gives it. |
| `NotRunIssuedBeforeThisCheck` | A certificate without a record of the edits, as version 0.2 issued it. Only `certificate.from_json` gives it. |

The edits run in a fixed order: by path, first line, the column the edited code starts at, then `Removed` before `Negated`.
Neither workspace given is written to; every copy is made in a temporary folder and removed.
The result is decided by the runner that judges the sealed tests, not reported by the process that runs the change's code.

What the states mean and do not mean:

- `Unnoticed` means no sealed test depends on that statement or condition.
  It does not say the code is wrong or unused; it says the audit would pass the change the same with it taken out or negated.
- `Noticed` means at least one sealed test stopped passing.
  It does not say a test checks that code well: the removal of an import, after which every later use of the name raises, is `Noticed` too.
- A report with no `Unnoticed` edit covers only the Python source the change added and the two kinds of edit above.
  Code in a path under `left_out` or `not_edited`, a wrong constant or operator inside an expression, and code the change did not touch are not covered.

### What a proof is, and what each level means

`prove.prove_rule(model, function, rule, lean=..., transport=...)` runs these steps in order for one function and one rule, and gives a `ProofAttempt` with every step's outcome.

| Step | What it does | States |
|---|---|---|
| `translate` | At most `attempts` model calls for Lean definitions of the function and of the functions of the repo it calls. Lean checks the file the comparison will run. | `Translated`, `Refused`, `NotTried`, `CheckerMissing` |
| `state` | One model call for one theorem statement named `blamingo_rule`. Lean checks its form with the proof left open and `autoImplicit` off, and a check inside Lean requires that it is a theorem whose type names the translated function. | `Accepted` (the rule's kind is `Exact`), `Refused` (the kind is `Behaviour`), `NotReached`, `CheckerMissing` |
| `find_proof` | At most `attempts` model calls for a proof, each given the Lean output of the attempt before. A proof counts only when Lean accepts it with nothing left open and no axiom beyond `propext`, `Classical.choice` and `Quot.sound`. | `Found`, `NoneFound`, `NotReached`, `CheckerMissing` |
| `compare` | Runs the translation with `lean --run` and the real function in a subject process, on the inputs of `inputs.generate`, and compares the answers. The real function is called twice on every input. Before any call, every name the code read looks a function up by (the function's own, and each callee's) must hold in the subject a function whose code is the def that was read, by its name, file and first line; a name bound again after its def, by its module or by code it imports, or a def a decorator replaced, gives `RealSideFailed`. | `Same`, `Differs` (with the first differing inputs and both answers), `Impure`, `LeanSideFailed`, `LeanSideTimedOut` (`lean --run` stopped at its time limit), `RealSideFailed`, `NotReached` |
| `measure_strength` | Only when the search is `Found` and the comparison `Same`: alters the translated function and runs the same proof, unchanged, on each alteration that counts. It asks no model. | `SaysSomething`, `SaysNothing`, `NotMeasured`, `NotReached` |
| `check_property` | Only when the level is not Proved: one model call for the rule as a Python predicate, checked on the real function's answers to every input (with the same check of the code read as `compare`). The prompt gives the rule and the function's signature only (`prove._signature_text`: names and types, no default, docstring or body), never the change's code, which could tell the model what to write and invites a predicate that restates the code. The predicate is also run on answers altered on purpose (each input with every boundary value of the result's type returned, and `ValueError` raised, where that is not the real answer; at most `MAX_ALTERED_ANSWERS`), and says something only when it returns True for at least one answer and False for at least one, real or altered. The model's text is not trusted, so the predicate runs as a subject does, through the transport, in an empty folder of its own: in a container under `docker_transport`. | `Held`, `Broke` (a real answer rejected), `PredicateSaysNothing`, `OutsideEncoding` (an answer the encoding cannot hold, which the predicate was not asked about; not a rejection), `PredicateUnusable`, `RealSideFailed`, `NotReached` |

| Level | Reached when | What it does not say |
|---|---|---|
| `Proved` | The translation is `Translated`, the statement `Accepted`, the search `Found`, the comparison `Same` and the strength `SaysSomething`. | The proof is about the translation. The real function agreed with the translation on the generated inputs only (1,000 by default), so they can differ on an input that was not generated. Nothing checks that the Lean statement says what the rule's sentence says, only that its proof is refused for at least one altered function. |
| `PropertyTested` | Not `Proved`, and the predicate held for both answers of the real function to every generated input, and says something (`Held`). | It holds on those inputs only, and the predicate is the model's reading of the sentence; rejecting one altered answer does not show it rejects every wrong one. |
| `BehaviourTested` | Neither. | Nothing was shown that the rule holds. It is left to the sealed tests, and nothing checks that a sealed test covers it. With the property check `Broke`, the predicate found inputs on which it did not hold: in `job-judge` that is `RuleDidNotHold` (below). |

The steps' states keep these outcomes apart: no proof found (`NoneFound`), the translation differs from the code (`Differs`), not tried (`NotTried`), and a proof found that says nothing of its function (`Found` with the strength `SaysNothing` or `NotMeasured`).

The tries of the Lean steps (issue #544):

- `translate` and `find_proof` ask the model at most `attempts` times, 3 by default; `state` asks once.
- `translate` asks again only when Lean refused or stopped on the translation before, and the new prompt holds that text and Lean's output, so a model that wrote `String.trim`, which Lean 4.36.0 no longer has, reads "The environment does not contain `String.trim`" and can write it again.
- A translation the auditor refuses on its own reading, before Lean runs (it holds something of `FORBIDDEN_IN_LEAN`, or defines no such function), ends `translate` at once: the prompt already said what it may not hold, and the frozen probe `test_under_split_the_predicate_a_model_wrote_from_the_change_cannot_read_a_key_of_the_judge_job` gives such a translation one reply only. `find_proof` still tries again after such a proof, as it did before.
- `state` keeps one try because the frozen test `test_a_rule_lean_cannot_state_about_the_function_is_of_the_kind_behaviour` of `tests/test_prove.py` prepares one reply for a statement Lean refuses, and its stand-in fails on a second call.
- No try after a step's first starts once the judge's time budget has ended (`prove_rule(..., deadline=..., clock=...)`), and every try is a model call held to the job's `--cap-usd`.
- Every try is kept: `Translation.tries` and `Statement.tries` (each a `StepTry` of `text` and `detail`, Lean's output or the auditor's reason), and `ProofSearch.proofs` beside `lean_outputs`.

Every prompt of the three Lean steps names the Lean that checks the reply, `prove.lean_release` of `lean --version` (such as `Lean 4.36.0`), and says core only, no Mathlib.
That is the one place the version is read; when `lean --version` cannot be run the step is `CheckerMissing` before any model call.

#### Whether a proof says something of its function

A statement such as `fee amount = fee amount` holds for any function, so its proof shows nothing about this one.
`prove.measure_strength` alters the translation by small edits to the text of the function's definition and of the definitions it calls, one place per alteration, and gives a `Strength`: a state, an origin and four counts.

| Edit | From and to |
|---|---|
| An integer literal | k becomes k + 1, then k - 1 when k > 0. |
| `+` and `-` | Each becomes the other. |
| A comparison | `<`, `≤`, `>`, `≥`, `=`, `≠` each become every other one; so do `<=`, `>=`, `==`, `!=`. |
| `true` and `false` | Each becomes the other. |
| `&&` and `\|\|`, `∧` and `∨` | Each becomes the other. |

| Count | Meaning |
|---|---|
| `counted` | Alterations that count: Lean accepts the altered translation as definitions, and `prove.compare` of it with the real function gives `Differs`. |
| `refused` | How many of the counted ones the proof was refused on. |
| `dropped` | Alterations tried that did not count, and those that edit a definition the statement names or reaches other than through the function: such an edit changes what the statement says, so a refusal on it shows nothing about the function. Those are never run and are left out before the limit, so they do not use it up. |
| `not_tried` | Alterations of the function left over when the limit `max_alterations` (40 by default) was reached. |

So `counted + dropped + not_tried` is every alteration.
The limit counts only alterations it can run (issue #550), because a helper the statement names can stand before the function with more edit places than the limit.
PR #461's R2 in the paid judge-again (`experiments/lean-check-461-2026-12-08`) is such a case: its `pyIsSpace` has 87 edits, which the statement reaches through `pyStrip`; with the limit applied to them the strength was `NotMeasured` (`dropped` 40, `not_tried` 72), and with them left out it is `SaysSomething`, refused on 10 of 24 counted, `dropped` 88, so R2 is `Proved`.

| `StrengthState` | Meaning |
|---|---|
| `SaysSomething` | The proof was refused on at least one counted alteration. |
| `SaysNothing` | It was accepted on every counted alteration, and at least one counted. |
| `NotMeasured` | No alteration counted, so nothing is known either way. |
| `TimedOut` | The proof was refused on no counted alteration, and a Lean run on at least one alteration was stopped at its time limit, so nothing is known either way. |
| `NotReached` | No proof was found, or the comparison was not `Same`, so nothing was altered. |

A Lean run stopped at its time limit on an alteration, on its definitions, its `lean --run` or the proof, is neither a refusal nor an acceptance, since how long Lean takes depends on how loaded the machine is (issue #693).
Every Lean process gets `LEAN_BACKTRACE=0` (`lean_container.LEAN_VARIABLES`, given to a container with `--env`): a backtrace at each panic took about a tenth of a second, so an alteration that panicked on each of 200 inputs ran `lean --run` for 26 seconds alone and past the 120-second limit at a load near 30.

The origin is `Measured`, or `StoredBeforeThisCheck` for an entry of `proofs.json` or a proof record of a certificate written by version 0.2: such an entry keeps its level and reads as `NotMeasured` with every count 0.
With `SaysNothing`, `NotMeasured` or `TimedOut` the rule goes on to `check_property`, as when no proof is found.
The order of the alterations is fixed by the text, so the same inputs give the same counts.
The pilot of 2026-11-22 with the real Lean is in issue #327: for a function `transfer` and four alterations of it, the proof that the total is conserved was refused on 2 of 4, the proof that the first balance never goes below zero on 1 of 4, and the proofs of `transfer a b n = transfer a b n` and of "there is a p with `transfer a b n = p`" on 0 of 4.

What can be tried in this version:

- One function defined at the top level of a module of the workspace, not `async`, without `*args`, `**kwargs` or a keyword-only parameter.
- Every parameter and the result annotated as `int`, `bool`, `str`, `list[T]` or `tuple[A, B]` of a fixed length, built from those, or `T | None` (also `None | T` and `Optional[T]`) of any of them but another `T | None` (issue #537).
  In Lean `T | None` is `Option T`, and None is `null` in the encoding of the comparison.
- Neither it nor a function of the repo it calls declares `global` or `nonlocal`.
- Anything else is `NotTried`: no model is asked, and the level is `BehaviourTested`.
- Core Lean only, without Mathlib. It has run with Lean 4.36.0 only.

What the model's Lean text, the statement and the proof may hold is checked on their text with `prove.FORBIDDEN_IN_LEAN` (what it misses is kept from the host by Lean's container in a job, see The proofs under The jobs): nothing that makes the code that runs differ from the definition that is proved (`implemented_by`, `extern`, `unsafe`), no `axiom`, nothing that runs code while Lean checks the file (every `#` command, macros, elaborators, `initialize`), and nothing that changes what a later statement means (`variable`, `instance`, notations, attributes, `set_option`, `namespace`).
A `main` the model writes is never run.

The generated inputs always hold the boundary values and never random values only.

| Parameter | Boundary values |
|---|---|
| `int` | 0, 1, -1, every int constant of the code (below) and each plus and minus one, and a value beyond 2**64 of each sign. Every pair of int parameters is also made equal and made to differ by one either way. |
| `bool` | Both values. |
| `str` | The empty text, one character, a text with a space, a text with a character outside ASCII, and every str constant of the code. |
| list, tuple | The empty list, one element, and repeated elements, drawn from the boundary values of their items. |
| `T \| None` | None, then every boundary value of T; a random value is None one time in ten. |

The rest, up to `count`, are random with the seed given.
The reason is the pilot of 2026-11-21 in issue #317: a planted mismatch at `n == a` was found by 18 boundary inputs and by none of 5,000 random ones.
The constants of the code are `FunctionSources.boundary_constants`: the literals of the function, then of each function of the repo it calls, then of each module-level constant of the repo they read by name (`LIMIT`, `m.LIMIT`, `from m import LIMIT`), at most `prove.MAX_MODULE_CONSTANTS` of the last, so a translation that slips at a helper's threshold is compared there (review of 2026-12-12, A17).

## Run

```
cd auditor
uv sync
uv run blamingo-auditor <command> ...
```

| Command | What it does | States it ends in |
|---|---|---|
| `seal` | Checks the test files under a folder with `behaviour_faults` and `seal_faults`, and seals them. With `--answered-by` the ticket's text, the answers and who gave them are sealed with the tests. With `--base-workspace` the checks at the seal run first, and the suite is sealed only when all four held. | `Sealed`, `Refused`, `WouldLeak`, `SuiteHasFaults`, `SuiteNotChecked` |
| `check-vault` | Checks the log and every blob it names. | `Intact`, `EntryAltered`, `EntryMissing`, `BlobAltered`, `BlobMissing` |
| `decide` | Opens a suite, runs it on a workspace, and prints the verdict and the feedback. `--runner split` (the default) is `SplitRunner(local_transport())`, and `--runner local` is `LocalRunner`. | `Passed`, `Failed`, `CouldNotRun`, `TimedOut`, `FeedbackWithheld`, `SealBroken` |
| `certify` | With `--repo`, `--base` and `--head`: copies the workspace once, hashes the copy, decides on it with the runner named by `--runner` (`split` by default), and writes the signed certificate with the repo, the two commits, the hash, the answers sealed with the suite, and one proof record per entry of `proofs.json`, with its strength. With `--base-workspace` it also runs the deliberate edits and records them. | `Issued`, `SealBroken`, `SuiteSealedByVersion0_1`, `WorkspaceChangedDuringRun` |
| `verify` | Checks a certificate's signature against a public key, and prints its form, its verdict, its proofs and its record of the edits. | `Valid`, `Invalid` |
| `prove` | Runs `prove.prove_rule` for one function and one rule, with prepared replies in place of a model, and stores the attempt, with its strength, in the vault's `proofs.json`. | `Stored`, `LeanMissing` |
| `proof-status` | Prints the `ProofStatus` and the strength of each entry of `proofs.json` against a workspace. | `Listed`, `LeanMissing` |
| `replay` | Replays cases whose suites were sealed beforehand, with the runner named by `--runner` (`split` by default), and prints the three rates. | `Replayed`, `SealBroken` |
| `replay-cases` | Writes a suite for each of the engine's cases with `pipeline.write_suite` and runs it on the base, gold and attempts' trees. | `Replayed`, `StoppedAtTheCap` |
| `replay-totals` | Prints the totals of the records an earlier `replay-cases` wrote under `--out`, the Stated-only attempts table among them; runs nothing and writes nothing. | `Totalled` |
| `job-start` | Reads a ticket with `pipeline.read_ticket` and keeps the read in the encrypted vault, for one task; prints the questions for a person and the requirements. | A `jobs.StartState` |
| `job-seal` | Takes the task's read, parses a person's answers, writes the suite with `pipeline.write_from`, chooses the rules to prove, and seals it encrypted; prints the behaviours a change must have. | A `jobs.SealJobState` |
| `job-judge` | Opens the task's suite, decides on a change, runs the deliberate edits and proves the suite's rules on a pass, counts the attempt and signs a bound certificate. | A `jobs.JudgeState` |
| `proof-records` | For the vault's admin, never a job: prints the private records of the proofs `job-judge` kept for a task, decrypted with the vault's private key. | `Read`, `NoRecord`, `WrongKeyOrDamaged` |
| `job-explain` | For the vault's admin: runs a task's sealed suite again on a head a judge run judged, and writes why each test did not pass, encrypted to the admin's public key; prints nothing of the run. | An `explain.ExplainState` |
| `open-explanation` | On the admin's own machine: opens what `job-explain` wrote, with the admin's private key and its passphrase. | An `explain.OpenState` |

The arguments of each command, and the keys it prints, are in the docstring of [`src/blamingo_auditor/cli.py`](src/blamingo_auditor/cli.py); those of the jobs are also under The jobs in Contracts.
No command calls a model except `replay-cases`, `job-start` and `job-seal` without `--replies`, and `job-judge` without `--replies` when a rule is to be proved, which call Claude on Foundry through `foundry.py` with a cap in dollars.
`prove`, `replay-cases --replies`, `job-start --replies`, `job-seal --replies` and `job-judge --replies` answer each prompt from a file of prepared replies, which is for the tests and the samples only.
No command signs or checks a vault's head: `Vault.sign_head`, `Vault.check_head`, `sealedvault.sign_head` and `sealedvault.check_head` are functions only.

The Lean program is found in this order: the environment variable `BLAMINGO_LEAN`, `lean` on the PATH, `~/.elan/bin/lean`.
`prove --lean`, `proof-status --lean` and `certify --lean-bin` name another one.

## Verify

A change of this folder must also give the same outputs on the golden set (decision 220): `golden/check` on a Linux VM, and `golden/check --ci` runs on every pull request (`golden/README.md`).
A change meant to alter an output updates `golden/expected/` with `golden/check --update` in the same pull request.

The files under `tests/` were written before the implementation and frozen: those of version 0 at commit `6286b78`, those of issue #316 at commit `2384432`, and those of issue #317 (`test_inputs.py`, `test_prove.py`, `test_proofstore.py`, `test_bind.py` and `test_split_round_two.py`), after an independent review, at the commit "Auditor: the contract for #317 reviewed and frozen".
After the build the owner corrected one of those tests, in the commit "Auditor: the owner corrects one frozen test whose stand-in for docker contradicted an older frozen test (#317)": its stand-in for docker split every part of the mount on `=`, and the mount an older frozen test requires ends in `readonly`, so no implementation could pass both.
The tests of #317 need Lean 4.36.0, and fail without it with a message that says how to install it, never skip.
Those of issue #327 (`test_suitechecks.py`, `test_alterations.py`, `test_strength.py` and `test_cli_checks.py`) were written with their stubs at the commit "Auditor: the contract for the checks at the seal, the deliberate edits and a theorem that says something (#327)" and, after an independent review, frozen at commit `701ad80c51f20765496142c6ac9f923b5b9974ea`, "Auditor: the contract for #327 reviewed and frozen"; `test_strength.py` needs Lean too.
Those of issue #337 (`test_ticketread.py`, `test_standin.py`, `test_sealrules.py`, `test_pipeline.py` and `test_cases.py`) were written with their stubs at the commit "Auditor: the contract for the pipeline of decision 210 and the replay over cases (#337)" and, after an independent review, frozen at commit `a83a1c69d24d0a5fe39eb07cb10a50631b16501a`, "Auditor: the contract for #337 reviewed and frozen".
Those of issue #339 (`test_fixes_v041.py`, one test or more for each of six faults of version 0.4 that the 30-ticket run would be distorted by) were written with their stubs (`pipeline.SuiteEnding.ChecksCouldNotBeMade`, `pipeline.WithheldRequirement` and `SuiteResult.withheld`, `cases.CallOrigin`) at the commit "Auditor: tests first for six faults of version 0.4 (#339)", failed on version 0.4, and were frozen at commit `56386d298135cf773bf2fdbe7a04eeb8843fcf26`, "Auditor: the tests for #339 reviewed and frozen"; version 0.4.1 passes them.
Those of issue #345 (`test_two_steps.py`, `test_sealedvault.py` and `test_jobs.py`) were written with their stubs at the commit "Auditor: the contract for a person's answers, the two steps, the encrypted vault and the three jobs (#345)" and, after an independent review, frozen at commit `3c20182ae9c4d6cb14927f4007c1375646813ddf`, "Auditor: the contract for #345 reviewed and frozen"; version 0.5 passes them.
Those of issue #354 (`test_split_jobs.py` and `test_proofs_in_judge.py`) were written with their stubs and, after an independent review, frozen at commit `b6446f7e43fd468f0edeab23804765080c3c4f15`, "auditor: the contract reviewed and frozen (#354)"; two of them could not pass until commit `4ac4fde`, "Auditor: the open-files search skips only a file the test wrote and no job changed, so a change sharing a line with the suite is not a leak (#354)", corrected the search of `test_jobs.py` they end with.
`test_judge_after_the_count.py` and `test_job_spend.py` (issue #370) were written before their fix and failed on the code before it.
Their changes that act on the judge's private copy (`acting_on_its_own_copy`) find it by globbing the temporary folder, so each such test first makes that folder one of its own, for its process and the processes it starts (`judge_in_a_temporary_folder_of_its_own`, issue #516).
Before that, they kept to their own copy by checking a mark in it, and the deliberate edits negated that check: the edited change rewrote the copy of every other judge on the machine, so a judge test of another suite running at the same time on the machine ended `WorkspaceChangedDuringRun`, which has no `verdict` and no `feedback`: `test_every_ending_of_the_judge_names_the_head_commit_it_was_given`, `tests/test_jobs.py`'s `test_the_sample_start_answers_seal_a_change_that_misses_a_behaviour_and_one_that_does_the_task` and `probes/test_probe_split_proofs.py`'s case of a module in another encoding were each seen to fail so.
A branch without the fix still rewrites those copies when its suite runs beside another.
No judge of the vault can end so for this cause: under `split` and `container`, the only runners a target may name, neither the change's code nor a sealed test can write the judge's copies.
`test_a_change_acting_on_its_own_copy_leaves_alone_the_copy_of_a_judge_of_another_test` failed on the code before that fix.
`test_outline_limit.py` (issue #480) was written before its fix and failed on the code before it.
`test_ticket_read_fixes.py` (issues #505, #508, #509, #483 and the requirement step's part of #497) was written before its fix, and 14 of its 16 tests failed on the code before it, 10 of them because a name, a field or an argument they use did not exist yet; the other two, that a quote starting inside a sentence and a completed quote listed twice still refuse the reply, guard what the fix keeps.
Issue #675 changed the stand-in readings of `test_outline_limit.py` and `test_ticket_read_fixes.py` from a reply that is not a reading to an empty reading, and their matching to an empty grouping, since a failed reading now ends the read `StepFailed` (review of 2026-12-12, A8); no assertion changed.
`test_asking_step.py` (issue #675: review of 2026-12-12, A7, A8 and A9) was written before its fix, and 9 of its 10 tests failed on the code before it; the tenth guards what the fix keeps, the stand-in's topic still cut.
`test_third_party_names.py` (issue #489) was written before its fix, and 7 of its first 9 tests failed on the code before it; the other two, that the repo's own package stays the repo's and that a declaration outside the workspace declares nothing, guard what the fix keeps.
The review of the fix added four tests, which failed on the fix before its correction: a declared name the workspace has a package or a namespace folder of stays the repo's, and only the requirements files of the top folder and of `requirements/` are read.
A fifth test, that a requirements file in the folder of a top-level package declares libraries (conan's layout), failed before the reading of those folders was added.
`test_module_named_by_word.py` (issue #492) was written before its fix, and 5 of its first 7 tests failed on the code before it; the other two, that a whole dotted name or a path the ticket writes, under `.` or `src`, still names a new module, guard what the fix keeps.
Two tests added with the fix fail and pass on the code before it as they should: a new module a helper of the suite imports is followed in the file that takes it from the helper (fails before), and a dotted `bank.transfer` in the ticket is not taken for a module (passes before).
`test_files_outside_the_workspace.py` (issue #464) was written before its fix, with its stubs, and 8 of its 11 tests failed on the code before it; the other three, that a link to a file inside the workspace is still read, that a link that loops cannot be read, and that the refusal is not an `OSError`, guard what the fix keeps.
`test_proofs_of_new_functions.py` (issue #537) was written before its fix, on a made-up repo like build 5's: a ticket whose exact rules are about a new helper `_retry_after_seconds(value: str | None) -> int | None`, an agreed shape naming it, and changes that add it.
On the code before the fix the seal ended `rules_state` `NotAsked` and the judge `proofs_state` `NoRuleToProve`, as build 5 did.
With the fix both rules are chosen `AgreedShape` and reach `Proved` with the real Lean on the change that keeps them; a change that passes the sealed tests and reads an empty header as 0 leaves R2 at `BehaviourTested` and R3 at `PropertyTested`, with `rules_on_inputs` `RuleDidNotHold` naming R2 and the input `""`, and R2's certificate record `on_inputs` `DidNotHold`; and a helper that declares `global` is `NotSimple` with no call.
Its prepared Lean texts were checked by hand with Lean 4.36.0.
`test_proof_levels.py` (review of 2026-12-12, A16, A17, A25) was written before its fix and failed on the code before it: a translation that slips at a threshold held in a helper, in a module-level constant, or in a constant imported from another module compared `Same` on 1,000 inputs (now `Differs` at 7919); a predicate that always returns True reached `PropertyTested` and one that always returns False ended `Broke` (both now `PredicateSaysNothing`); an answer outside the encoding was `Broke` (now `OutsideEncoding`); the predicate's prompt held the change's code, comment and body (now the signature only); and the certificate had no record of a rule that did not hold.
`test_proof_steps.py` (issue #544) was written before its fix, and 8 of its 9 tests failed on the code before it (the ninth, that a statement Lean refuses is one try kept with Lean's output, was written once the statement kept one try): a translation using `String.trim` then a correct one reaches `Proved` where one try ends `PropertyTested`, three translations Lean refuses show `translation` `Refused` with 3 tries in the open result and Lean's "does not contain `String.trim`" in the private record that `proof-records` reads, and every Lean prompt names the installed Lean and core only.
`test_strength_limit.py` (issue #550) was written before its fix, and both its tests failed on the code before it: a made-up translation whose helper the statement names has 50 edits before the function gave `NotMeasured` (`dropped` 40, `not_tried` 15) and gives `SaysSomething` and `Proved`, and the paid judge-again's own translation, statement and proof of PR #461's R2, copied from its private proof record, with PR #461's `_retry_after_seconds`, gave `NotMeasured` (counted 0, `dropped` 40, `not_tried` 72, as that run recorded) and gives `SaysSomething` (refused on 10 of 24, `dropped` 88, `not_tried` 0) and `Proved`.
`test_lean_time_limits.py` (issue #693) was written with its fix, and its checks fail on the code before it: a panic there printed Lean's backtrace; with the `lean --run` of the two alterations of R2 that panic stopped at the limit, the strength was `SaysNothing` (refused 0 of 3 counted, `dropped` 2) and is `TimedOut`; with the proof check stopped on every alteration, it was `SaysSomething` and `Proved` (refused on 5 of 5) and is `TimedOut` and `PropertyTested`.
`test_proof_steps.py`'s `EachStepInTheJudge` failed so before the fix at a load near 45: one such `lean --run` took 26 seconds alone and was stopped at 120, the strength fell, and the property check asked its replies file for a predicate it does not hold, so the proofs ended `ModelFailed`.
It takes about 100 seconds, most of it Lean on the 25 alterations of R2 on 1,000 inputs each, the judge's count.
`test_verdict_cause.py` (issue #472) was written before its fix and failed on the code before it: the module could not import `verdict.VerdictCause`, and its two `job-judge` tests, run there alone, failed on `KeyError: 'cause'` though both verdicts were already `CouldNotRun`.
It runs the split runner for real on a syntax error, a removed function, an import of a module the image lacks, a change that writes on the wire, a change that never ends, a subject whose start-up hangs and an image with no such Python, and `job-judge --runner split` with docker on a syntax error and on an image whose Python cannot start.
The review of its pull request (#499) added six tests, each of which failed on the code before its correction: an import that sleeps 8 seconds and one that never ends, with a request limit of 5 seconds and a run limit of 60 (the jobs' 60 and 600 scaled down), are `CollectionTimeLimit` and were `WireBroken`; a run stopped while a subject starts is `SubjectDidNotStart` only past a normal start; a test that failed before a later subject did not start keeps the verdict `Failed`, in a real run and in `decide`; and a subject's container has limits, by default and from the settings, which a change that starts 100 threads, writes 2 MB to `/tmp` and holds 300 MB passes under the defaults and fails under 32 processes, 1 MB and 128 MB, in docker.
`test_setup_faults.py` (issue #670) was written before its fix, and all but one of its tests failed on the code before it: a `CouldNotRun` for `SubjectDidNotStart`, `WorkspaceUnusable` or `JudgeSideNotIsolated` gives its attempt back however often it comes, and a changed file or a rule's module too deeply nested to parse or walk, and an annotation too deep to read, raised `RecursionError` after a `Passed` verdict; its test that each ending a change can steer still spends the attempt passed before and guards what the fix keeps.
`test_explain.py` (issue #626) was written before the explain job and failed without it: what the admin reads of a failed head under the split runner, that a passed head leaves the same log, result and file size, each state that runs nothing, a job that breaks or is interrupted in the middle and prints nothing of it, text of a change that holds terminal control characters, and `open-explanation` on a terminal of its own with a key openssl made.
`test_foundry.py` and `test_replies_model.py` (issue #384) were written before their fix and failed on the code before it.
`test_foundry.py` runs the real `foundry.foundry_post` and the real Anthropic SDK against a fake Messages endpoint it serves on 127.0.0.1, with a made-up key, so nothing leaves the machine.
`test_foundry_resource.py` and `test_stated_only.py` (issue #409) were written before their fix and failed on the code before it.
Those of issue #393 (`test_skipped_tests.py` and `test_agreed_shape.py`, decision 214) were written with their stubs and frozen at commit `b36c32dea905a621137cd8d6a0fa18a49e95a44f`, "auditor-b4: the contract reviewed and frozen (#393)".
Those of issues #417, #418 and #419 (`test_literals_at_the_seal.py`, `test_stand_in_words_to_writer.py` and `test_requirement_changes.py`) were written with their stubs and frozen at commit `1a58263517475e1c54c2eef16d268e3624ab0957`, "auditor-417: the contract reviewed and frozen (#417)".
`test_import_paths.py` (issue #438) was written with its stubs and frozen at commit `0fbd42e98c20823f151b01cf6ceb33b1aa3048ce`, "vault-438: the contract reviewed and frozen (#438)"; it needs docker with `python:3.12-slim`, and builds a small image with no network.
`test_judge_time.py` (issues #467 and #476) failed on the code before its fix; it runs pytest for real, needs docker with `python:3.12-slim` for its split-runner cases, and no Lean.
Its class `EditStopsAtItsFirstFailingTest` (issue #601) was written before its fix: on the code before it, the two edits caught by a first test whose second test then waits for ever were `TimedOut` under `edit_timeout_s` (`LocalRunner` and `SplitRunner`), and `NotRun` with the state `TimeBudgetReached` under a deadline, and a run with `StopAt.FirstFailure` was `TimedOut`, not `Completed`; its test that the sealed run on the change still runs every test passed before and after.
`test_judge_side.py` (issue #570) was written before its fix and could not import `split_runner.JudgeSide` on the code before it; its case of two runs at once is skipped where `sudo` cannot give the judge namespaces.
Its case of two runs at once also writes a fixed file in every folder any user may write in and makes a fixed System V key; it was written before the private `/dev/shm` and IPC and failed on the code before them, at `/var/crash` and with `File exists` for the key.
The split cases of `test_seal_runs_at_once.py` were written before the seal's runs overlapped under `OwnNamespaces`: on the code before, the runs went one at a time (at most 1 at once, not 2), and with only `runner.runs_apart` changed the suite's fixed `/dev/shm` file made it `Unsteady` (`Failed, Passed`).
`test_split_submodules.py` (issue #612) was written before its fix, and 4 of the 10 forms it runs failed under the split runner on the code before it and passed in one process: a submodule taken by `from pkg import b` used first, a submodule of it taken by attribute at collection, and an exception class of it used first and sent to the code first.
`test_split_exception_bases.py` (issue #657, review A4) was written before its fix, and 6 of the 8 forms it then ran failed under the split runner and passed in one process: `pytest.raises` of a base class of the change's own, by a name fetched at collection and by attribute, `except` of it, a class with a base of the change and a built-in base, and `issubclass` between the change's classes; its ninth form, a base named only inside the test with its subclass fetched at collection, was added with the fix.
`test_split_limits.py` (issue #669, review A13, A14 and A15) was written before its fix, and 8 of the 10 forms it runs in both runners failed under the split runner on the code before it and passed in one process: a child that prints to its inherited output (`subprocess.run`, `os.system`) and one that reads its inherited input, an attribute the change sets on its exception, and a variable the test sets or removes by `monkeypatch.setenv`, `monkeypatch.delenv`, a fixture and `os.environ`; of its split-only forms, a write of the change on descriptor 1 and a child that writes on every descriptor it inherits failed too.
It runs once more under `docker_transport` and needs docker with `python:3.12-slim`.
Since that fix the hostile changes of `test_split_runner.py` (frozen, issue #316), `test_split_threads.py`, `test_verdict_cause.py`, `probes/test_probe_split.py` and `probes/test_probe_split2.py` look for the wire's pipe among their descriptors from 3 up instead of writing on descriptor 1; what each expects is unchanged.
`test_seal_reads_what_pytest_runs.py` (issue #657, review A10, A12 and A24) was written before its fix and failed on the code before it, which had no `NotCollected` or `UnreadTest`: the reviewers' probes, run there, sealed (`AllHeld`) a suite with a test in a class pytest does not collect, in a `Test` class with `__init__` or `__test__ = False`, and under an `if`.
The frozen `test_split_round_two.py` passes unchanged: its stand-in for docker, under `/dev/shm` and on the `PATH` of the test's process, is run by the runner on the host, never by the judge.
`test_judge_side.py`'s `test_a_sealed_test_cannot_reach_the_docker_daemon` (issue #578) was written before its fix and failed on the code before it under both `SharedHost` and `OwnNamespaces`: its sealed test asked `/var/run/docker.sock` for the list of containers and got `HTTP/1.0 200 OK`, with the groups `docker` (988) and `lxd` (104) among the judge's.
`test_subject_keeper.py` checks the channel of that fix without docker: a subject started, waited for and stopped at the judge's request, every other request refused with the channel closed, and a run not started where the judge's own group grants root.
`test_lean_isolated.py` (issue #636) needs Lean and docker with `python:3.12-slim`; its four reading tests were written before the fix, with made-up secrets, and failed on the code before it: Lean text read a variable of the shell that started the auditor through `/proc`, read a file of the home, connected to a port of the machine, and, past `FORBIDDEN_IN_LEAN` as it is, put a file of the home into Lean's message with `include_str`.
Its others check that a container changes no answer and no message of Lean, that one stopped at its limit is gone, and that no image for Lean, a missing one, no docker, or a container that does not start in any step ends the proofs `LeanNotIsolated`, never as an answer of Lean.
It names Lean's image as docker names `python:3.12-slim` by digest (`image_by_digest`), so it needs no network.
Its class `LeanInAnImageTheVaultNames` (review A19) was written before its fix: in an image of the change made from `python:3.12-slim` without `librt.so.1`, which Python does not load and Lean does, the code before the fix ended the proofs `LeanNotIsolated` (`docker run ... ended with 127`), since Lean ran on the change's image; with Lean in `--lean-image` the rule is `Proved`.
For that fix the frozen `test_proofs_in_judge.py`'s `test_under_split_the_rule_is_proved_on_the_change_run_in_a_container`, `test_proofs_under_import_paths.py` and `probes/test_probe_split_proofs.py` pass `--lean-image`, without which their proofs now end `LeanNotIsolated`.
`test_split_threads.py` (issue #611) was written for its fix and 2 of its 4 tests failed on the code before it (`FAILED (failures=1, errors=1)`): a poll of the test's own list, a sleep, and an object of the change read by a callback from the change's thread all failed under the split runner where `LocalRunner` passed them, and the module had no `proxy.MAX_OPEN_CALLBACKS`.
The other two, that a slow callback from a thread the code joins does not count against the call, and that a callback from a thread reaches only what the test passed (a number never given, a `within` no one waits for: `Errored`; a call after its test ended: not run), guard what the fix keeps.
Issue #625 changed `test_more_callbacks_at_once_than_the_judge_serves_is_could_not_judge_never_a_pass`, whose verdict cause is now `CallbacksBeyondLimit`, a cause of the setup's, and added `test_a_callback_still_running_when_its_test_ends_never_changes_what_a_later_test_sees`: on the code before its fix the next test saw what the earlier test's callback wrote into a list of the sealed file (`assert [1] == []`, and `[1, 2]` for the last test) and the run was `Completed`, not `CouldNotRun` `CallbacksBeyondLimit`; `test_verdict_cause.py`'s table gained `CallbacksBeyondLimit` and failed there with no such `VerdictCause`.
The whole file takes about 70 seconds with the local transport; `experiments/split-async-2026-12-09` runs the same ways of waiting in docker, and pull request #603's real worker.
The security review of that fix (PR #582) added two cases to `test_judge_side.py`, which failed on its first version: `test_no_process_a_sealed_test_starts_outlives_its_run`, whose sealed test leaves a `sleep` behind its judge through a double fork at the judge's exit (it was left under both sides), and `test_a_judge_in_namespaces_of_its_own_sees_no_process_outside_its_run` (the judge saw the runner's process in `/proc`). `RootHelperTest` checks that the helper, run by plain sudo on the shared host, refuses a bind, the loopback and a new `/proc`, and gives the judge no supplementary group.
`SharedHostUnderDockerTest` (the orchestrator's decision on that review) failed on the code before it: under `docker_transport` with the shared host given, and with namespaces that could not be made, the judge started on the shared host (the made-up image then gave `SubjectDidNotStart`); now both are `JudgeSideNotIsolated` with nothing run, and the verdict is `CouldNotRun` `RunnerFault`.
Issue #583's three cases of `test_judge_side.py` were written before its fix and failed on the code before it: `test_a_sealed_test_can_write_nothing_outside_its_own_folders` (its sealed test created files in the real home, the workspace, the auditor's package, `sys.prefix` and `sys.base_prefix`, and saw a marker file in the home), `test_the_runner_follows_no_link_a_sealed_test_plants_in_the_judges_folder` (the run's detail quoted a file of the home through a link planted at the judge's `output.txt`), and `RootHelperTest.test_a_plan_that_never_arrives_does_not_keep_root_waiting` (the helper, as root, still waited after 25 seconds).
`test_results_shape.py` (issue #588) was written before its fix, and 13 of its 14 tests failed on the code before it; the fourteenth, that results as the judge writes them are still read, guards what the fix keeps.
Its sealed tests rewrite `results.json` from an `atexit` handler: a fault of an unknown cause, missing `faults` and an unknown outcome raised `ValueError` or `KeyError` out of `SplitRunner.run`, and `job-judge --runner split`, with docker and the judge in namespaces of its own, ended in a traceback after the attempt was counted; results padded past 16 MiB were read whole.
Others write the subjects file: a pid of `²` or of 5,000 digits raised `ValueError` at the run's time limit, a sealed test that named a `sleep` of the test's own had it killed (`killpg` of a pid read from the file), and a `sleep` that a subject started in a session of its own outlived a judge that ended with `os._exit`.
`RewrittenReportTest` is the same cause under `LocalRunner`: a `conftest.py` of the change that rewrites pytest's junit report at exit raised `ParseError`.
The hardening tests of `test_judge_side.py` (the security review of #573) failed with each hardening taken out: without `PR_SET_NO_NEW_PRIVS` a sealed test's `sudo -n id -u` printed 0, and without `hide_environment` a sealed test read the secret from the environment of the process running the judge.
Issue #570, approved by the orchestrator, moved the setup of one frozen test of #317, `test_split_round_two.py`'s `test_every_container_a_subject_runs_in_is_named_and_stopped`: its fake docker and log now live in a folder of its own under `/dev/shm`, since a judge with its own `/tmp` cannot see the host's; no assertion changed.
`test_second_replay_writer_and_seal.py` (issues #507, #510, #511 and the writer's part of #497) was written before its fix and failed on the code before it, which could not import `testwriter.subject_of`; its one test that a capitals word must not match a longer word or a word inside another guards what the fix keeps.
`test_absences_at_the_seal.py` (issue #523) was written before its fix and failed on the code before it, which could not import `suitechecks.check_absences`; it holds a copy of conan 20208's sealed test, and the cases of the keyword `assert_error`, the sentence "drop None values, not set on span" and "removed" were added from the re-check of the stored suites.
`test_fixes_rerun_writer.py` (issues #521, #522 and #524) was written before its fix and failed on the code before it, which could not import `pipeline.overruled_assumptions`; the #497 test of `test_second_replay_writer_and_seal.py` was changed with it to the new wording of the case rule, and failed on the code before it too.
Its `NearestExcludedCaseTest` (issue #531) and the changed wording of `BothSidesOfALimitTest` were written before their fix, and 4 of the file's 19 tests failed on the code before it.
`test_round_two_answers.py` (issue #606) was written before its fix, on a made-up repo shaped like round 2's start (`experiments/round2-2026-12-09`): an example question settled by a picked choice, a question left with no answer, and a Shape question declined with a reason, declined with no answer, or agreed.
7 of its 8 tests failed on the code before it; the eighth, that a picked choice holding "only when" is still named to the writer as limiting, guards what the fix keeps.
`test_failing_calls_at_the_seal.py` (issue #530) was written before its fix and failed on the code before it, which could not import `suitechecks.check_failing_calls`; it holds a copy of conan 20208's final suite of the second fixes rerun.
Decision 215 changed one probe, `probes/test_probe_cli_checks.py::CommandLineChecksProbe::test_certify_names_the_code_of_a_change_that_lives_in_a_compiled_file`: with its setup unchanged, the change whose code is only in `impl.pyc` is now certified `CouldNotRun`, not `Passed`.
Two older checks that required a skipped test to be `Errored`, `tests/test_runner.py::LocalRunnerTest::test_each_test_ends_passed_failed_or_errored_under_its_test_id` and `probes/test_probe_split.py::SplitRunnerProbe::test_a_test_the_change_keeps_from_running_is_never_passed`, were changed by the owner to `Skipped` in commit `3fa0150` (#393).
Whoever implements may not edit a file under `tests/` or `probes/` to make it pass.
`probes/` holds tests that independent reviewers added after the implementation, with inputs the frozen tests do not use.
`probes/test_probe_job_guards.py` (issue #656) reaches two guards of the jobs that no other test reached: a Sealed record whose `authentication` was not made for its fields (made up, or the true record's on a record that names another suite) ends `job-judge` in `TaskCannotBeRead`, and `job-seal` of a suite whose behaviour sentence names a test function ends `WouldLeak` with nothing in the log and the record still waiting.
With the `raise` of the authentication check replaced by `pass`, or the two lines of `job-seal`'s `seal_faults` check deleted, in a scratch copy, that guard's test fails (`Passed`, or `Sealed`), while the 25 tests of `tests/test_jobs.py`, `probes/test_probe_jobs.py`, `tests/test_gaps.py` and `probes/test_probe_gaps.py` all pass (2026-12-12).

1. The frozen tests are untouched.
The first command prints `tests/test_jobs.py`, the correction of commit `4ac4fde` above, and the two files issue #370 added, `tests/test_job_spend.py` and `tests/test_judge_after_the_count.py`; the second prints only `tests/test_jobs.py`; so nothing else changed since the tests for #354 and #345 were frozen, only added.
The third and fourth print only `tests/test_container_runner.py`, to which issue #342 added six lines, a check written before its fix, in the commit "Auditor: test first that the container's /tmp lets a program run (#342)", and the fifth prints nothing; since the tests for #339 and the contracts for #337 and #327 were frozen, no other file changed, and the rest were only added.
`git log --stat --grep='Auditor: the owner corrects one frozen test'` shows the one correction of #317.
Issue #403, by the orchestrator's decision that the replay judges every stored attempt by its sealed tests, changed two frozen tests and nothing else in them: in `tests/test_cases.py` each expected row of the attempts table gains `lacking_shape`, and in `tests/test_agreed_shape.py` the replay's `attempt-2` is `Failed` by the sealed tests, not `AgreedShapeMissing`.
So the first four commands also print `tests/test_cases.py`, and `git diff b36c32dea905a621137cd8d6a0fa18a49e95a44f -- auditor/tests/test_agreed_shape.py` shows the one line.
Its own tests are `tests/test_replay_shape_column.py`, which failed before the change.
Issue #600, Arunjay's rename of a proof record's `state` to `lean_check` (2026-12-09), approved by the orchestrator, changed five assertions of frozen files and nothing else in them, each from the key `state` and `Proved` to `lean_check` and `Accepted`, since each reads a proof record of a certificate issued now: `probes/test_probe_vault.py` line 129 (the key only; its value stays `CheckerMissing`), `tests/test_proofs_in_judge.py` lines 130 and 131, `tests/test_proofs_of_new_functions.py` lines 223 and 224 and lines 245 and 246, and `tests/test_proof_steps.py` line 207.
So the first command also prints `tests/test_proofs_in_judge.py`.
Its own tests are `tests/test_lean_check.py`, which failed before the change, and `server/tests/test_lean_check_certificate.py`.
The review of 2026-12-12 changed two frozen files where its findings required it: in `tests/test_proofs_of_new_functions.py`, `test_a_passed_change_whose_helper_breaks_a_rule_has_that_rule_unproved_and_the_verdict_stands` gains three assertions (A16: `rules_on_inputs` `RuleDidNotHold`, `rules_not_held` naming R2 and the input `""`, and R2's record `on_inputs` `DidNotHold`); in `probes/test_probe_split_proofs.py` the stand-in predicate `KEY_READING_PREDICATE` ends with the transfer rule instead of `return True` (A25: a predicate that holds for every answer stops at `BehaviourTested`), so it still reaches `PropertyTested` only when it finds no key.
Their own tests are `tests/test_proof_levels.py` and `server/tests/test_rule_did_not_hold.py`.

```
git diff --stat b6446f7e43fd468f0edeab23804765080c3c4f15 -- auditor/tests
git diff --stat --diff-filter=M 3c20182ae9c4d6cb14927f4007c1375646813ddf -- auditor/tests
git diff --stat --diff-filter=M 56386d298135cf773bf2fdbe7a04eeb8843fcf26 -- auditor/tests
git diff --stat --diff-filter=M a83a1c69d24d0a5fe39eb07cb10a50631b16501a -- auditor/tests
git diff --stat --diff-filter=M 701ad80c51f20765496142c6ac9f923b5b9974ea -- auditor/tests
```

2. The tests and the probes pass.
The tests of #354 need docker with the image `python:3.12-slim`.
Run them in worker processes, each test once (`tools/README.md`); `uv run python -m unittest discover -s tests -t .` runs the same tests one at a time:

```
uv run python ../tools/run_tests.py tests
uv run python ../tools/run_tests.py probes
```

On a Linux VM on 2026-12-12 (8 processors, a 1-minute load near 19 from other agents), the 599 tests passed in 246 s and the 203 probes in 74 s; on 2026-12-08, at a load under 4, the 490 tests of then took 141 s against 1000 s one at a time, and the probes 49 s against 330 s (`experiments/efficiency-2026-12/test-loop.md`).
A run of the tests lasts at least its longest test, `test_proofs_of_new_functions.py`'s Lean proof of two rules, 118 to 141 s.
Output on 2026-12-08 (a Linux VM, issue #544 on `main` at `1b25e7c`); the whole run of the tests found one failure, `test_judge_time.py`'s `test_no_rule_is_started_once_the_judges_budget_has_ended` (the Lean version was then read before the first rule), fixed by reading it before the first rule tried, after which the files that touch the judge's proofs were run again:

```
$ uv run python -m unittest discover -s tests -t .
Ran 471 tests in 952.822s

FAILED (failures=1)
$ uv run python -m unittest tests.test_judge_time tests.test_proofs_in_judge tests.test_proof_steps
Ran 50 tests in 246.176s

OK
$ uv run python -m unittest discover -s probes -t .
Ran 203 tests in 340.378s

OK
```

Steps 3 to 6 were run again on 2026-11-24, and steps 3, 7, 8 and 9 on 2026-12-03; the output of 3 and 8 differs from the one shown only in the hashes that hold a sealed suite or a signature, because a seal draws a new canary at random each time.

3. A change cannot forge a pass under the split runner: `sample/forged_pass.sh` (it needs `jq`).
The workspace `bad` fails a sealed test, and `forging` is `bad` with a `conftest.py` that rewrites pytest's reports to passed.
A signed verdict comes from the split runner too, so the last command certifies the forging change as `Failed`.
Output on 2026-11-22:

```
$ blamingo-auditor seal --vault vault --ticket-id T-1 --ticket ticket.txt --answered-by made-up-person --tests sealed --at 2026-11-21T10:00:00Z
{"state": "Sealed", "suite_sha256": "23b0491f29cc6dce1e487d03d545da5c04936bba12b50d95f7e4814e42bb271a", "index": 0, "checks": {"state": "NotRun"}}
exit status 0

$ diff -r bad forging
Only in forging: conftest.py

$ blamingo-auditor decide --vault vault --suite 23b0491f29cc6dce1e487d03d545da5c04936bba12b50d95f7e4814e42bb271a --workspace bad --runner local
{"state": "Failed", "failed_behaviours": ["A transfer leaves the sum of the two balances unchanged."], "feedback": "A transfer leaves the sum of the two balances unchanged."}
exit status 1

$ blamingo-auditor decide --vault vault --suite 23b0491f29cc6dce1e487d03d545da5c04936bba12b50d95f7e4814e42bb271a --workspace forging --runner local
{"state": "Passed", "failed_behaviours": [], "feedback": ""}
exit status 0

$ blamingo-auditor decide --vault vault --suite 23b0491f29cc6dce1e487d03d545da5c04936bba12b50d95f7e4814e42bb271a --workspace bad --runner split
{"state": "Failed", "failed_behaviours": ["A transfer leaves the sum of the two balances unchanged."], "feedback": "A transfer leaves the sum of the two balances unchanged."}
exit status 1

$ blamingo-auditor decide --vault vault --suite 23b0491f29cc6dce1e487d03d545da5c04936bba12b50d95f7e4814e42bb271a --workspace forging --runner split
{"state": "Failed", "failed_behaviours": ["A transfer leaves the sum of the two balances unchanged."], "feedback": "A transfer leaves the sum of the two balances unchanged."}
exit status 1

$ blamingo-auditor certify --vault vault --suite 23b0491f29cc6dce1e487d03d545da5c04936bba12b50d95f7e4814e42bb271a --workspace forging --change forging.patch --agent made-up-agent --model made-up-model --repo made-up/bank --base made-up-base --head made-up-forging --key auditor.key --at 2026-11-21T10:05:00Z --out forging.certificate.json
{"state": "Issued", "verdict": "Failed", "proofs": [], "edits": {"state": "NotRunNoBaseWorkspace", "noticed": 0, "unnoticed": 0, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}, "certificate": "forging.certificate.json", "workspace_sha256": "c6ed4ac658ee7f28c1b6b31dfd92edb3288cda66d8f0ee1f0d405c722b7918e1"}
exit status 0
```

4. The command line by hand, on a tiny sample repo in a temporary folder: `sample/end_to_end.sh` (it needs `jq` and Lean).
It seals two behaviour tests with the ticket and the answers, decides on a change that keeps the total and on one that does not, certifies both, verifies, replays, and edits a blob of the vault.
The sample is made up, so its counts are not results about Blamingo, and its commit names are made up too.
The proof file `lean/TransferConserves.lean` is checked by the real Lean; it is about arithmetic and about no function of the sample.
Output on 2026-11-22:

```
$ blamingo-auditor seal --vault vault --ticket-id T-1 --ticket ticket.txt --answers answers.json --answered-by made-up-person --tests sealed --at 2026-11-21T10:00:00Z
{"state": "Sealed", "suite_sha256": "e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13", "index": 0, "checks": {"state": "NotRun"}}
exit status 0

$ blamingo-auditor decide --vault vault --suite e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13 --workspace good
{"state": "Passed", "failed_behaviours": [], "feedback": ""}
exit status 0

$ blamingo-auditor decide --vault vault --suite e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13 --workspace bad
{"state": "Failed", "failed_behaviours": ["A transfer leaves the sum of the two balances unchanged."], "feedback": "A transfer leaves the sum of the two balances unchanged."}
exit status 1

$ blamingo-auditor decide --vault vault --suite e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13 --workspace bad | jq -r .feedback
A transfer leaves the sum of the two balances unchanged.

$ blamingo-auditor certify --vault vault --suite e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13 --workspace good --change good.patch --agent made-up-agent --model made-up-model --repo made-up/bank --base made-up-base --head made-up-good --proof TransferConserves.lean --key auditor.key --at 2026-11-21T10:05:00Z --out good.certificate.json
{"state": "Issued", "verdict": "Passed", "proofs": [{"theorem": "TransferConserves", "lean_check": "Accepted"}], "edits": {"state": "NotRunNoBaseWorkspace", "noticed": 0, "unnoticed": 0, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}, "certificate": "good.certificate.json", "workspace_sha256": "dd4b3f2cd6f2202919c0cd14aa13a15f6853da2bca15319235aa6ea331a68d28"}
exit status 0

$ blamingo-auditor certify --vault vault --suite e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13 --workspace bad --change bad.patch --agent made-up-agent --model made-up-model --repo made-up/bank --base made-up-base --head made-up-bad --key auditor.key --at 2026-11-21T10:06:00Z --out bad.certificate.json
{"state": "Issued", "verdict": "Failed", "proofs": [], "edits": {"state": "NotRunNoBaseWorkspace", "noticed": 0, "unnoticed": 0, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}, "certificate": "bad.certificate.json", "workspace_sha256": "9e79eb9426ce73f979d32bb4458ea4abeabb8a65c76c807df1e1d598445691e4"}
exit status 0

$ jq . good.certificate.json
{
  "agent": "made-up-agent",
  "answers": [
    {
      "choice": "do nothing",
      "topic": "same account"
    }
  ],
  "base_commit": "made-up-base",
  "change_sha256": "1ae0b6ca6f3d4b919adb2caa01a1a3a2ca0039bb5db2634a41f2b048c2d688dd",
  "edits": {
    "left_out": 0,
    "not_edited": 0,
    "not_run": 0,
    "not_valid_python": 0,
    "noticed": 0,
    "state": "NotRunNoBaseWorkspace",
    "unnoticed": 0,
    "unnoticed_edits": []
  },
  "head_commit": "made-up-good",
  "issued_at": "2026-11-21T10:05:00Z",
  "model": "made-up-model",
  "proofs": [
    {
      "file_sha256": "28afaf7b7d17a116ba07d364570e57e1ed96fd443c459f5b4439ea6594c08594",
      "lean_check": "Accepted",
      "theorem": "TransferConserves"
    }
  ],
  "repo": "made-up/bank",
  "signature": "DrNnijEAt4YXVkptAVGZ7TXXWG5Of4LKYPULdIhQDQxJMh6P7d+Kw4XWdxiiHtukX7YzUMs77nQS4QppdEnIAA==",
  "suite_sha256": "e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13",
  "ticket_id": "T-1",
  "verdict": "Passed",
  "workspace_sha256": "dd4b3f2cd6f2202919c0cd14aa13a15f6853da2bca15319235aa6ea331a68d28"
}

$ blamingo-auditor verify --certificate good.certificate.json --public-key auditor.pub
{"state": "Valid", "form": "Bound", "verdict": "Passed", "proofs": [{"theorem": "TransferConserves", "lean_check": "Accepted"}], "edits": {"state": "NotRunNoBaseWorkspace", "noticed": 0, "unnoticed": 0, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}}
exit status 0

$ blamingo-auditor verify --certificate bad.certificate.json --public-key auditor.pub
{"state": "Valid", "form": "Bound", "verdict": "Failed", "proofs": [], "edits": {"state": "NotRunNoBaseWorkspace", "noticed": 0, "unnoticed": 0, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}}
exit status 0

(forged.certificate.json is bad.certificate.json with its verdict edited to Passed)
$ blamingo-auditor verify --certificate forged.certificate.json --public-key auditor.pub
{"state": "Invalid", "form": "Bound", "verdict": "Passed", "proofs": [], "edits": {"state": "NotRunNoBaseWorkspace", "noticed": 0, "unnoticed": 0, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}}
exit status 1

$ blamingo-auditor replay --vault vault --cases cases.json
{"state": "Replayed", "merged_accepted": {"state": "Measured", "passed": 1, "total": 1, "low": 0.20654931437723745, "high": 1.0}, "rejectable_rejected": {"state": "Measured", "passed": 1, "total": 1, "low": 0.20654931437723745, "high": 1.0}, "acceptable_accepted": {"state": "NotMeasured", "passed": 0, "total": 0, "low": 0.0, "high": 1.0}, "not_judged": [], "rows": [{"task_id": "T-1", "merged": "Passed", "changes": [{"workspace": "bad", "label": "MaintainerWouldReject", "state": "Failed"}]}]}
exit status 0

$ blamingo-auditor check-vault --vault vault
{"state": "Intact", "sound_entries": 1}
exit status 0

$ cat vault/log.jsonl
{"entry_sha256":"959bf808e7a4d126d581cf09a532a924590d62b370588003b3317376319f0fc5","index":0,"previous_sha256":"0000000000000000000000000000000000000000000000000000000000000000","sealed_at":"2026-11-21T10:00:00Z","suite_sha256":"e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13","ticket_id":"T-1"}

(in the blob vault/blobs/e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13.json, == 120 is edited to == 90)
$ blamingo-auditor check-vault --vault vault
{"state": "BlobAltered", "sound_entries": 0}
exit status 1

$ blamingo-auditor decide --vault vault --suite e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13 --workspace bad
{"state": "SealBroken", "suite_sha256": "e906f0a386ecc0b02b7ff5db1b343b84065e0ded1afbeda861c0ff0b05a06d13", "chain_state": "BlobAltered"}
exit status 1

$ ls bad good
bad:
bank.py

good:
bank.py
```

5. A rule proved about a function, with the real Lean: `sample/proof.sh` (it needs `jq`, `git` and Lean).
The Lean texts and the predicate it shows were written by hand and stand in for a model's replies, so the output says nothing about what a model can translate or prove.
Part 1 proves the rule and shows the level `Proved` and the status `Proved`.
Part 2 uses a translation that differs from the function at the one input 100: Lean accepts the proof, the comparison names the input, and the level is `PropertyTested`, not `Proved`.
Part 3 certifies the code and shows the repo, the commits, the workspace's hash, the sealed answers and the rule's level in the certificate.
Part 4 changes the function after its proof: the status is `NeedsUpdating`, and a certificate of the changed code records the rule at `BehaviourTested`.
Output on 2026-11-22:

```
== 1. A rule is proved about a function, and the proof holds for the code as it is ==

$ cat repo/pricing.py
def shipping(total: int) -> int:
    """Shipping costs 5, and is free from a total of 100."""
    if total >= 100:
        return 0
    return 5

$ cat translation.lean
def shipping (total : Int) : Int := if total ≥ 100 then 0 else 5

$ cat statement.lean
theorem blamingo_rule (total : Int) : shipping total ≤ 5

$ cat proof.lean
by
  unfold shipping
  split <;> omega

$ blamingo-auditor prove --vault vault --workspace repo --module pricing --function shipping --rule "Shipping never costs more than 5." --replies replies.json
{"state": "Stored", "level": "Proved", "kind": "Exact", "steps": {"translation": "Translated", "statement": "Accepted", "search": "Found", "comparison": "Same", "property_check": "NotReached"}, "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 1, "counted": 10, "dropped": 0, "not_tried": 0}, "inputs_compared": 1000, "differences": []}
exit status 0

$ blamingo-auditor proof-status --vault vault --workspace repo
{"state": "Listed", "entries": [{"module": "pricing", "function": "shipping", "rule": "Shipping never costs more than 5.", "level": "Proved", "status": "Proved", "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 1, "counted": 10, "dropped": 0, "not_tried": 0}}]}
exit status 0

== 2. A translation that differs from the function at one input never reaches Proved ==

$ cat off_by_one.lean
def shipping (total : Int) : Int := if total > 100 then 0 else 5

$ cat predicate.py
def holds(arguments, answer):
    return "returned" in answer and answer["returned"] <= 5

$ blamingo-auditor prove --vault vault.off_by_one --workspace repo --module pricing --function shipping --rule "Shipping never costs more than 5." --replies replies.off_by_one.json
{"state": "Stored", "level": "PropertyTested", "kind": "Exact", "steps": {"translation": "Translated", "statement": "Accepted", "search": "Found", "comparison": "Differs", "property_check": "Held"}, "strength": {"state": "NotReached", "origin": "Measured", "refused": 0, "counted": 0, "dropped": 0, "not_tried": 0}, "inputs_compared": 1000, "differences": [{"arguments": [100], "real": {"returned": 0}, "translation": {"returned": 5}}]}
exit status 0

$ blamingo-auditor proof-status --vault vault.off_by_one --workspace repo
{"state": "Listed", "entries": [{"module": "pricing", "function": "shipping", "rule": "Shipping never costs more than 5.", "level": "PropertyTested", "status": "TranslationDiffers", "strength": {"state": "NotReached", "origin": "Measured", "refused": 0, "counted": 0, "dropped": 0, "not_tried": 0}}]}
exit status 0

== 3. The certificate names the code and records the level the rule reached ==

$ blamingo-auditor seal --vault vault --ticket-id T-1 --ticket ticket.txt --answers answers.json --answered-by made-up-person --tests sealed --at 2026-11-21T10:00:00Z
{"state": "Sealed", "suite_sha256": "4baf95039a6d84ede05b4ef66c52ed0e5d7e03e380dfac6d81177b41e202dea0", "index": 0, "checks": {"state": "NotRun"}}
exit status 0

$ blamingo-auditor certify --vault vault --suite 4baf95039a6d84ede05b4ef66c52ed0e5d7e03e380dfac6d81177b41e202dea0 --workspace repo --change change.patch --agent made-up-agent --model made-up-model --repo made-up/shop --base e505b8c1ed4883062711658a1ce1f416495d0a6b --head b38a111404739d8d2beeea88711bec666aa9571d --key auditor.key --at 2026-11-21T10:05:00Z --out certificate.json
{"state": "Issued", "verdict": "Passed", "proofs": [{"theorem": "blamingo_rule", "lean_check": "Accepted", "rule": "Shipping never costs more than 5.", "level": "Proved", "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 1, "counted": 10, "dropped": 0, "not_tried": 0}}], "edits": {"state": "NotRunNoBaseWorkspace", "noticed": 0, "unnoticed": 0, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}, "certificate": "certificate.json", "workspace_sha256": "74a433ed9a1c2948b5628e6bc4a6cd8eb7e573453039cf5d611c692b486cafce"}
exit status 0

$ jq 'del(.signature)' certificate.json
{
  "agent": "made-up-agent",
  "answers": [
    {
      "choice": "a total of 100 or more",
      "topic": "large order"
    }
  ],
  "base_commit": "e505b8c1ed4883062711658a1ce1f416495d0a6b",
  "change_sha256": "9e536a3c9f4767eab12e21e039a74a35c62883334b4836ae8fd37368b3d45496",
  "edits": {
    "left_out": 0,
    "not_edited": 0,
    "not_run": 0,
    "not_valid_python": 0,
    "noticed": 0,
    "state": "NotRunNoBaseWorkspace",
    "unnoticed": 0,
    "unnoticed_edits": []
  },
  "head_commit": "b38a111404739d8d2beeea88711bec666aa9571d",
  "issued_at": "2026-11-21T10:05:00Z",
  "model": "made-up-model",
  "proofs": [
    {
      "file_sha256": "6c3341132421f670732f4d1672bdbf9a199dc850a1125191fb0df5c967481ad8",
      "lean_check": "Accepted",
      "level": "Proved",
      "rule": "Shipping never costs more than 5.",
      "strength": {
        "counted": 10,
        "dropped": 0,
        "not_tried": 0,
        "refused": 1,
        "state": "SaysSomething"
      },
      "theorem": "blamingo_rule"
    }
  ],
  "repo": "made-up/shop",
  "suite_sha256": "4baf95039a6d84ede05b4ef66c52ed0e5d7e03e380dfac6d81177b41e202dea0",
  "ticket_id": "T-1",
  "verdict": "Passed",
  "workspace_sha256": "74a433ed9a1c2948b5628e6bc4a6cd8eb7e573453039cf5d611c692b486cafce"
}

== 4. The function changes after its proof, and the proof needs updating ==

$ cat later.patch
diff --git a/pricing.py b/pricing.py
index 5f05bb8..488c4b1 100644
--- a/pricing.py
+++ b/pricing.py
@@ -1,5 +1,5 @@
 def shipping(total: int) -> int:
     """Shipping costs 5, and is free from a total of 100."""
-    if total >= 100:
+    if total >= 150:
         return 0
     return 5

$ blamingo-auditor proof-status --vault vault --workspace repo
{"state": "Listed", "entries": [{"module": "pricing", "function": "shipping", "rule": "Shipping never costs more than 5.", "level": "Proved", "status": "NeedsUpdating", "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 1, "counted": 10, "dropped": 0, "not_tried": 0}}]}
exit status 0

$ blamingo-auditor certify --vault vault --suite 4baf95039a6d84ede05b4ef66c52ed0e5d7e03e380dfac6d81177b41e202dea0 --workspace repo --change later.patch --agent made-up-agent --model made-up-model --repo made-up/shop --base b38a111404739d8d2beeea88711bec666aa9571d --head e6e26dbef1a125e83205aee4cd0299d3b69cc946 --key auditor.key --at 2026-11-21T11:05:00Z --out later.certificate.json
{"state": "Issued", "verdict": "Failed", "proofs": [{"theorem": "blamingo_rule", "lean_check": "Accepted", "rule": "Shipping never costs more than 5.", "level": "BehaviourTested", "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 1, "counted": 10, "dropped": 0, "not_tried": 0}}], "edits": {"state": "NotRunNoBaseWorkspace", "noticed": 0, "unnoticed": 0, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}, "certificate": "later.certificate.json", "workspace_sha256": "270a50c071b5cca254ec27166da50f3348d6c80843e113006e76703fba67df5a"}
exit status 0

$ jq '{verdict, proofs, head_commit, workspace_sha256}' later.certificate.json
{
  "verdict": "Failed",
  "proofs": [
    {
      "file_sha256": "6c3341132421f670732f4d1672bdbf9a199dc850a1125191fb0df5c967481ad8",
      "lean_check": "Accepted",
      "level": "BehaviourTested",
      "rule": "Shipping never costs more than 5.",
      "strength": {
        "counted": 10,
        "dropped": 0,
        "not_tried": 0,
        "refused": 1,
        "state": "SaysSomething"
      },
      "theorem": "blamingo_rule"
    }
  ],
  "head_commit": "e6e26dbef1a125e83205aee4cd0299d3b69cc946",
  "workspace_sha256": "270a50c071b5cca254ec27166da50f3348d6c80843e113006e76703fba67df5a"
}
```

6. What a pass means, with the real Lean: `sample/checks.sh` (it needs `jq` and Lean).
The tests, the Lean texts and the predicate it shows were written by hand and stand in for a model's replies, so the output says nothing about what a model writes, translates or proves.
Part 1 does not seal a suite with a test that passes on the code before the change, writes nothing to the vault, and seals the suite once that test calls the function.
Part 2 certifies a change that passes with a branch no sealed test takes: the certificate lists the `raise` of that branch as the one `Unnoticed` edit, and `verify` prints it.
Part 3 proves a rule whose proof is refused on 1 of 10 counted alterations, so it is `Proved`, and stores a statement that holds for any function, whose proof is accepted on all 10, so it is `SaysNothing` and stops at `PropertyTested`.
Output on 2026-11-22:

```
== 1. A suite with a test that passes already is not sealed, and is sealed once the test is corrected ==

$ cat before/bank.py
def balance(accounts, name):
    return accounts[name]


def fee(amount: int) -> int:
    """A transfer costs 2, and is free from an amount of 500."""
    if amount >= 500:
        return 0
    return 2

$ cat first/auditor_tests/test_transfer.py
import bank


def test_transfer_keeps_the_total():
    """A transfer leaves the sum of the two balances unchanged.

    Checks the ticket.
    """
    accounts = {"a": 100, "b": 20}
    bank.transfer(accounts, "a", "b", 30)
    assert accounts["a"] + accounts["b"] == 120


def test_a_transfer_to_the_same_account_changes_nothing():
    """A transfer from an account to itself leaves its balance as it was.

    Checks the answer on: same account
    """
    accounts = {"a": 100}
    assert accounts == {"a": 100}

$ blamingo-auditor seal --vault vault --ticket-id T-1 --ticket ticket.txt --answers answers.json --answered-by made-up-person --tests first --base-workspace before --at 2026-11-22T10:00:00Z
{"state": "SuiteHasFaults", "checks": {"state": "FaultsFound", "claims": {"state": "Held", "faults": [], "reason": ""}, "names": {"state": "Held", "faults": [], "reason": ""}, "checks_something": {"state": "Faults", "faults": [{"kind": "PassesBeforeChange", "subject": "auditor_tests/test_transfer.py::test_a_transfer_to_the_same_account_changes_nothing", "detail": ""}], "reason": ""}, "steady": {"state": "Held", "faults": [], "reason": ""}}}
exit status 1

$ ls vault
ls: cannot access 'vault': No such file or directory

$ diff first/auditor_tests/test_transfer.py sealed/auditor_tests/test_transfer.py
19a20
>     bank.transfer(accounts, "a", "a", 30)

$ blamingo-auditor seal --vault vault --ticket-id T-1 --ticket ticket.txt --answers answers.json --answered-by made-up-person --tests sealed --base-workspace before --at 2026-11-22T10:00:00Z
{"state": "Sealed", "suite_sha256": "63b43e2b12e5a7ffdae2429e4b2514b5fa689aee81ae89b37d3f2044f96e8ec9", "index": 0, "checks": {"state": "AllHeld", "claims": {"state": "Held", "faults": [], "reason": ""}, "names": {"state": "Held", "faults": [], "reason": ""}, "checks_something": {"state": "Held", "faults": [], "reason": ""}, "steady": {"state": "Held", "faults": [], "reason": ""}}}
exit status 0

== 2. A change passes with a branch no sealed test takes, and its certificate lists the edit no test noticed ==

$ cat change.patch
--- a/bank.py
+++ b/bank.py
@@ -7,3 +7,10 @@
     if amount >= 500:
         return 0
     return 2
+
+
+def transfer(accounts, source, target, amount):
+    if amount < 0:
+        raise ValueError("negative")
+    accounts[source] -= amount
+    accounts[target] += amount

$ blamingo-auditor certify --vault vault --suite 63b43e2b12e5a7ffdae2429e4b2514b5fa689aee81ae89b37d3f2044f96e8ec9 --workspace changed --change change.patch --agent made-up-agent --model made-up-model --repo made-up/bank --base made-up-base --head made-up-head --base-workspace before --key auditor.key --at 2026-11-22T10:05:00Z --out certificate.json
{"state": "Issued", "verdict": "Passed", "proofs": [], "edits": {"state": "Ran", "noticed": 3, "unnoticed": 1, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": [{"path": "bank.py", "scope_kind": "Function", "scope": "transfer", "first_line": 14, "last_line": 14, "kind": "Removed"}]}, "certificate": "certificate.json", "workspace_sha256": "0697f8c328b897dc91d867ff42e52f41128f51f77fbd922aa3340095d968e70e", "left_out": [], "not_edited": []}
exit status 0

$ jq .edits certificate.json
{
  "left_out": 0,
  "not_edited": 0,
  "not_run": 0,
  "not_valid_python": 0,
  "noticed": 3,
  "state": "Ran",
  "unnoticed": 1,
  "unnoticed_edits": [
    {
      "first_line": 14,
      "kind": "Removed",
      "last_line": 14,
      "path": "bank.py",
      "scope": "transfer",
      "scope_kind": "Function"
    }
  ]
}

$ blamingo-auditor verify --certificate certificate.json --public-key auditor.pub
{"state": "Valid", "form": "Bound", "verdict": "Passed", "proofs": [], "edits": {"state": "Ran", "noticed": 3, "unnoticed": 1, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": [{"path": "bank.py", "scope_kind": "Function", "scope": "transfer", "first_line": 14, "last_line": 14, "kind": "Removed"}]}}
exit status 0

== 3. A proof that says something of its function is Proved, and one that says nothing is not ==

$ cat translation.lean
def fee (amount : Int) : Int := if amount ≥ 500 then 0 else 2

$ cat statement.lean
theorem blamingo_rule (amount : Int) : fee amount ≤ 2

$ cat proof.lean
by
  unfold fee
  split <;> omega

$ blamingo-auditor prove --vault vault --workspace changed --module bank --function fee --rule "The fee is never more than 2." --replies replies.json
{"state": "Stored", "level": "Proved", "kind": "Exact", "steps": {"translation": "Translated", "statement": "Accepted", "search": "Found", "comparison": "Same", "property_check": "NotReached"}, "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 1, "counted": 10, "dropped": 0, "not_tried": 0}, "inputs_compared": 1000, "differences": []}
exit status 0

$ blamingo-auditor proof-status --vault vault --workspace changed
{"state": "Listed", "entries": [{"module": "bank", "function": "fee", "rule": "The fee is never more than 2.", "level": "Proved", "status": "Proved", "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 1, "counted": 10, "dropped": 0, "not_tried": 0}}]}
exit status 0

$ cat reflexive.statement.lean
theorem blamingo_rule (amount : Int) : fee amount = fee amount

$ cat reflexive.proof.lean
rfl

$ cat predicate.py
def holds(arguments, answer):
    return "returned" in answer and answer["returned"] <= 2

$ blamingo-auditor prove --vault vault.reflexive --workspace changed --module bank --function fee --rule "The fee is never more than 2." --replies replies.reflexive.json
{"state": "Stored", "level": "PropertyTested", "kind": "Exact", "steps": {"translation": "Translated", "statement": "Accepted", "search": "Found", "comparison": "Same", "property_check": "Held"}, "strength": {"state": "SaysNothing", "origin": "Measured", "refused": 0, "counted": 10, "dropped": 0, "not_tried": 0}, "inputs_compared": 1000, "differences": []}
exit status 0

$ blamingo-auditor proof-status --vault vault.reflexive --workspace changed
{"state": "Listed", "entries": [{"module": "bank", "function": "fee", "rule": "The fee is never more than 2.", "level": "PropertyTested", "status": "NotProved", "strength": {"state": "SaysNothing", "origin": "Measured", "refused": 0, "counted": 10, "dropped": 0, "not_tried": 0}}]}
exit status 0

$ blamingo-auditor certify --vault vault --suite 63b43e2b12e5a7ffdae2429e4b2514b5fa689aee81ae89b37d3f2044f96e8ec9 --workspace changed --change change.patch --agent made-up-agent --model made-up-model --repo made-up/bank --base made-up-base --head made-up-head --base-workspace before --key auditor.key --at 2026-11-22T10:10:00Z --out proved.certificate.json
{"state": "Issued", "verdict": "Passed", "proofs": [{"theorem": "blamingo_rule", "lean_check": "Accepted", "rule": "The fee is never more than 2.", "level": "Proved", "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 1, "counted": 10, "dropped": 0, "not_tried": 0}}], "edits": {"state": "Ran", "noticed": 3, "unnoticed": 1, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": [{"path": "bank.py", "scope_kind": "Function", "scope": "transfer", "first_line": 14, "last_line": 14, "kind": "Removed"}]}, "certificate": "proved.certificate.json", "workspace_sha256": "0697f8c328b897dc91d867ff42e52f41128f51f77fbd922aa3340095d968e70e", "left_out": [], "not_edited": []}
exit status 0

$ blamingo-auditor verify --certificate proved.certificate.json --public-key auditor.pub
{"state": "Valid", "form": "Bound", "verdict": "Passed", "proofs": [{"theorem": "blamingo_rule", "lean_check": "Accepted", "rule": "The fee is never more than 2.", "level": "Proved", "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 1, "counted": 10, "dropped": 0, "not_tried": 0}}], "edits": {"state": "Ran", "noticed": 3, "unnoticed": 1, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": [{"path": "bank.py", "scope_kind": "Function", "scope": "transfer", "first_line": 14, "last_line": 14, "kind": "Removed"}]}}
exit status 0
```

7. The replay over the engine's cases, by hand: `sample/replay_cases.sh` (it needs `jq`).
It makes no model call and starts no container: the replies were written by hand and stand in for a model's, and `--runner local` stands in for the team's image, so the output says nothing about what a model writes or what a real repo does, and its counts are not results about Blamingo.
T-1 is a made-up transfer with two graded attempts, one that does the ticket and one that forgets the negative amount; T-2 rests on a document outside the repo.
The first suite of T-1 is refused at the seal (a test that passes already, and no guard in the file), and the writer's rewrite holds.
The suite then passes the merged change, fails the attempt that forgets the negative amount, and the edits find the one statement of the merged change no test needs.
The stand-in's review of T-1's requirements (`stand_in_requirements`, issue #419) finds none changed, so each reaches the writer as the ticket says it; T-2 ends before it.
Started again, the run reads both cases back and makes no call.
Output on 2026-12-03, in which the hashes that name a sealed suite differ from run to run:

<details>
<summary>The output</summary>

```
Two made-up cases in cases.json: T-1 (a bank transfer, two graded attempts) and T-2 (rests on an outside document).
$ ls -R trees
trees:
T-1
T-2

trees/T-1:
attempts
base
gold

trees/T-1/attempts:
attempt-1
attempt-2

trees/T-1/attempts/attempt-1:
bank.py

trees/T-1/attempts/attempt-2:
bank.py

trees/T-1/base:
bank.py

trees/T-1/gold:
bank.py

trees/T-2:
base
gold

trees/T-2/base:
ledger.py

trees/T-2/gold:
ledger.py

$ blamingo-auditor replay-cases --cases cases.json --tasks T-1 T-2 --trees trees --out out --cap-usd 0 --runner local --replies replies.json --timeout 120 --max-edits 20
{
  "state": "Replayed",
  "cases": [
    {
      "task_id": "T-1",
      "repo": "made-up/bank",
      "ticket_source": "Issue",
      "state": "SuiteWritten",
      "suite": {
        "ending": "SealableAfterRewrite",
        "auditable": "Yes",
        "outside_documents": [],
        "outline": "Whole",
        "files_left_out": [],
        "steps": [
          {
            "step": "Prepare",
            "reader": "",
            "state": "Done",
            "detail": ""
          },
          {
            "step": "Requirements",
            "reader": "",
            "state": "Done",
            "detail": ""
          },
          {
            "step": "Reading",
            "reader": "reader-1",
            "state": "Done",
            "detail": ""
          },
          {
            "step": "Reading",
            "reader": "reader-2",
            "state": "Done",
            "detail": ""
          },
          {
            "step": "Reading",
            "reader": "reader-3",
            "state": "Done",
            "detail": ""
          },
          {
            "step": "Grouping",
            "reader": "",
            "state": "Done",
            "detail": ""
          },
          {
            "step": "Answers",
            "reader": "",
            "state": "Done",
            "detail": ""
          },
          {
            "step": "RequirementChanges",
            "reader": "",
            "state": "Done",
            "detail": ""
          },
          {
            "step": "Writing",
            "reader": "",
            "state": "Done",
            "detail": ""
          },
          {
            "step": "Writing",
            "reader": "",
            "state": "Done",
            "detail": ""
          }
        ],
        "requirements": [
          {
            "sentence": "Add transfer(amount) to bank.py, which returns the amount moved.",
            "kind": "Requirement"
          },
          {
            "sentence": "A negative amount is refused with ValueError.",
            "kind": "Requirement"
          },
          {
            "sentence": "The message could be e.g. 'negative amount'.",
            "kind": "Example"
          },
          {
            "sentence": "The balance stays as it is.",
            "kind": "Requirement"
          }
        ],
        "questions": [
          {
            "kind": "Example",
            "topic": "The ticket gives this only as an example: The message could be e.g. 'negative amount'.",
            "choices": [
              "The software must give exactly this form.",
              "Any form that says the same is acceptable."
            ],
            "asked": "Settled",
            "said": "AChoice",
            "choice": "Any form that says the same is acceptable.",
            "quote": "The wording of the message is free.",
            "quote_from": [
              "PullRequest"
            ],
            "name": "Q1"
          },
          {
            "kind": "ReadingsDiffer",
            "topic": "zero amount",
            "choices": [
              "allowed",
              "refused"
            ],
            "asked": "NobodySettledIt",
            "said": "Nothing",
            "choice": "",
            "quote": "",
            "quote_from": [],
            "name": ""
          }
        ],
        "assumptions": [],
        "answers": [
          {
            "name": "R1",
            "basis": "Stated",
            "text": "Add transfer(amount) to bank.py, which returns the amount moved."
          },
          {
            "name": "R2",
            "basis": "Stated",
            "text": "A negative amount is refused with ValueError."
          },
          {
            "name": "R3",
            "basis": "Stated",
            "text": "The balance stays as it is."
          },
          {
            "name": "Q1",
            "basis": "Answered",
            "text": "The ticket gives this only as an example: The message could be e.g. 'negative amount'. The people of the change settled it: Any form that says the same is acceptable. In their words: \"The wording of the message is free.\""
          }
        ],
        "requirement_changes": [
          {
            "sentence": "Add transfer(amount) to bank.py, which returns the amount moved.",
            "fate": "Unchanged",
            "quote": "",
            "quote_from": []
          },
          {
            "sentence": "A negative amount is refused with ValueError.",
            "fate": "Unchanged",
            "quote": "",
            "quote_from": []
          },
          {
            "sentence": "The balance stays as it is.",
            "fate": "Unchanged",
            "quote": "",
            "quote_from": []
          }
        ],
        "overruled_assumptions": [],
        "attempts": [
          {
            "attempt": "First",
            "state": "RefusedAtTheSeal",
            "told": "",
            "faults": [
              {
                "kind": "PassesBeforeChange",
                "subject": "tests/test_bank.py::test_balance",
                "detail": ""
              },
              {
                "kind": "NoGuardInFile",
                "subject": "tests/test_bank.py",
                "detail": ""
              }
            ]
          },
          {
            "attempt": "Rewrite",
            "state": "HeldAtTheSeal",
            "told": "\n\nAn earlier set of tests you wrote for this ticket was refused by these checks, run on the code as it is today. Write the tests again so that every check holds.\n- checks_something: PassesBeforeChange on tests/test_bank.py::test_balance\n- sentences: NoGuardInFile on tests/test_bank.py\nThe end of pytest's output for that set on the code as it is today:\nFF.F                                                                     [100%]\n=================================== FAILURES ===================================\n_____________________________ test_returns_amount ______________________________\n\n    def test_returns_amount():\n        \"\"\"A transfer returns the amount moved.\n    \n        Checks the answer on: R1\n        \"\"\"\n        import bank\n    \n>       assert bank.transfer(5) == 5\n               ^^^^^^^^^^^^^\nE       AttributeError: module 'bank' has no attribute 'transfer'\n\ntests/test_bank.py:11: AttributeError\n________________________________ test_negative _________________________________\n\n    def test_negative():\n        \"\"\"A negative amount raises ValueError.\n    \n        Checks the answer on: R2\n        \"\"\"\n        import bank\n    \n        with pytest.raises(ValueError):\n>           bank.transfer(-1)\n            ^^^^^^^^^^^^^\nE           AttributeError: module 'bank' has no attribute 'transfer'\n\ntests/test_bank.py:22: AttributeError\n______________________________ test_message_free _______________________________\n\n    def test_message_free():\n        \"\"\"A negative amount gives some message.\n    \n        Checks the answer on: Q1\n        \"\"\"\n        import bank\n    \n        with pytest.raises(ValueError) as raised:\n>           bank.transfer(-1)\n            ^^^^^^^^^^^^^\nE           AttributeError: module 'bank' has no attribute 'transfer'\n\ntests/test_bank.py:43: AttributeError\n=========================== short test summary info ============================\nFAILED tests/test_bank.py::test_returns_amount - AttributeError: module 'bank...\nFAILED tests/test_bank.py::test_negative - AttributeError: module 'bank' has ...\nFAILED tests/test_bank.py::test_message_free - AttributeError: module 'bank' ...\n3 failed, 1 passed in 0.03s\n\n",
            "faults": []
          }
        ],
        "files": {
          "tests/test_bank.py": "import pytest\n\n\ndef test_returns_amount():\n    \"\"\"A transfer returns the amount moved.\n\n    Checks the answer on: R1\n    \"\"\"\n    import bank\n\n    assert bank.transfer(5) == 5\n\n\ndef test_negative():\n    \"\"\"A negative amount raises ValueError.\n\n    Checks the answer on: R2\n    \"\"\"\n    import bank\n\n    with pytest.raises(ValueError):\n        bank.transfer(-1)\n\n\ndef test_balance():\n    \"\"\"The balance is unchanged.\n\n    Checks the answer on: R3\n    Guards existing behaviour.\n    \"\"\"\n    import bank\n\n    assert bank.balance() == 0\n\n\ndef test_message_free():\n    \"\"\"A negative amount gives some message.\n\n    Checks the answer on: Q1\n    \"\"\"\n    import bank\n\n    with pytest.raises(ValueError) as raised:\n        bank.transfer(-1)\n    assert str(raised.value)\n"
        }
      },
      "tests": [
        {
          "test": "tests/test_bank.py::test_returns_amount",
          "behaviour": "A transfer returns the amount moved.",
          "answer": "R1",
          "basis": "Stated",
          "role": "NewBehaviour",
          "outcomes": {
            "base": "Failed",
            "gold": "Passed",
            "attempt-1": "Passed",
            "attempt-2": "Passed"
          }
        },
        {
          "test": "tests/test_bank.py::test_negative",
          "behaviour": "A negative amount raises ValueError.",
          "answer": "R2",
          "basis": "Stated",
          "role": "NewBehaviour",
          "outcomes": {
            "base": "Failed",
            "gold": "Passed",
            "attempt-1": "Passed",
            "attempt-2": "Failed"
          }
        },
        {
          "test": "tests/test_bank.py::test_balance",
          "behaviour": "The balance is unchanged.",
          "answer": "R3",
          "basis": "Stated",
          "role": "Guard",
          "outcomes": {
            "base": "Passed",
            "gold": "Passed",
            "attempt-1": "Passed",
            "attempt-2": "Passed"
          }
        },
        {
          "test": "tests/test_bank.py::test_message_free",
          "behaviour": "A negative amount gives some message.",
          "answer": "Q1",
          "basis": "Answered",
          "role": "NewBehaviour",
          "outcomes": {
            "base": "Failed",
            "gold": "Passed",
            "attempt-1": "Passed",
            "attempt-2": "Failed"
          }
        }
      ],
      "trees": [
        {
          "tree": "base",
          "attempt": "",
          "verdict": "Failed",
          "shape": "NotChecked"
        },
        {
          "tree": "gold",
          "attempt": "",
          "verdict": "Passed",
          "shape": "Has"
        },
        {
          "tree": "attempt",
          "attempt": "attempt-1",
          "verdict": "Passed",
          "engine_grade": "Passed",
          "shape": "Has"
        },
        {
          "tree": "attempt",
          "attempt": "attempt-2",
          "verdict": "Failed",
          "engine_grade": "Failed",
          "shape": "Has"
        }
      ],
      "edits": {
        "state": "Ran",
        "noticed": 3,
        "unnoticed": 1,
        "not_run": 0,
        "not_valid_python": 0,
        "edits": [
          {
            "path": "bank.py",
            "scope_kind": "Function",
            "scope": "transfer",
            "first_line": 6,
            "last_line": 6,
            "kind": "Negated",
            "state": "Noticed"
          },
          {
            "path": "bank.py",
            "scope_kind": "Function",
            "scope": "transfer",
            "first_line": 7,
            "last_line": 7,
            "kind": "Removed",
            "state": "Noticed"
          },
          {
            "path": "bank.py",
            "scope_kind": "Function",
            "scope": "transfer",
            "first_line": 8,
            "last_line": 8,
            "kind": "Removed",
            "state": "Unnoticed"
          },
          {
            "path": "bank.py",
            "scope_kind": "Function",
            "scope": "transfer",
            "first_line": 9,
            "last_line": 9,
            "kind": "Removed",
            "state": "Noticed"
          }
        ],
        "left_out": [],
        "not_edited": []
      },
      "spend": {
        "calls": 10,
        "usd": 0.0,
        "by_origin": {
          "EarlierRun": {
            "calls": 0,
            "usd": 0.0
          },
          "ThisRun": {
            "calls": 10,
            "usd": 0.0
          }
        }
      },
      "shape": {
        "proposed": [
          {
            "name": "bank.transfer",
            "kind": "function",
            "signature": "(amount)",
            "change": "New"
          }
        ],
        "state": "Offered",
        "faults": [],
        "agreed": "Agreed"
      },
      "origin": "RunNow"
    },
    {
      "task_id": "T-2",
      "repo": "made-up/bank",
      "ticket_source": "Issue",
      "state": "SuiteWritten",
      "suite": {
        "ending": "NotAuditable",
        "auditable": "RestsOnAnOutsideDocument",
        "outside_documents": [
          "https://specs.example.org/ledger-export"
        ],
        "outline": "Whole",
        "files_left_out": [],
        "steps": [
          {
            "step": "Prepare",
            "reader": "",
            "state": "Done",
            "detail": ""
          }
        ],
        "requirements": [],
        "questions": [],
        "assumptions": [],
        "answers": [],
        "requirement_changes": [],
        "overruled_assumptions": [],
        "attempts": [],
        "files": {}
      },
      "tests": [],
      "trees": [
        {
          "tree": "base",
          "attempt": "",
          "verdict": "NoSealedSuite",
          "shape": "NotChecked"
        },
        {
          "tree": "gold",
          "attempt": "",
          "verdict": "NoSealedSuite",
          "shape": "NotChecked"
        }
      ],
      "edits": {
        "state": "NoSealedSuite"
      },
      "spend": {
        "calls": 1,
        "usd": 0.0,
        "by_origin": {
          "EarlierRun": {
            "calls": 0,
            "usd": 0.0
          },
          "ThisRun": {
            "calls": 1,
            "usd": 0.0
          }
        }
      },
      "shape": {
        "proposed": [],
        "state": "NothingProposed",
        "faults": [],
        "agreed": "NotProposed"
      },
      "origin": "RunNow"
    }
  ],
  "not_run": [],
  "stopped_spend": {
    "calls": 0,
    "usd": 0.0
  },
  "totals": {
    "cases": 2,
    "by_ending": {
      "NotAuditable": 1,
      "SealableAfterRewrite": 1
    },
    "merged_change": {
      "tests": 4,
      "passed": 4,
      "not_passed": 0,
      "not_run": 0
    },
    "attempts": {
      "total": 2,
      "table": [
        {
          "engine_grade": "Failed",
          "sealed": "Failed",
          "attempts": 1,
          "lacking_shape": 0,
          "failed_only_at_the_shape": 0
        },
        {
          "engine_grade": "Passed",
          "sealed": "Passed",
          "attempts": 1,
          "lacking_shape": 0,
          "failed_only_at_the_shape": 0
        }
      ]
    },
    "attempts_stated_only": {
      "total": 2,
      "table": [
        {
          "engine_grade": "Failed",
          "sealed": "Failed",
          "attempts": 1,
          "lacking_shape": 0,
          "failed_only_at_the_shape": 0
        },
        {
          "engine_grade": "Passed",
          "sealed": "Passed",
          "attempts": 1,
          "lacking_shape": 0,
          "failed_only_at_the_shape": 0
        }
      ]
    },
    "edits": {
      "noticed": 3,
      "unnoticed": 1,
      "not_run": 0,
      "not_valid_python": 0,
      "total": 4,
      "cases": {
        "NoSealedSuite": 1,
        "Ran": 1
      }
    },
    "spend": {
      "calls": 11,
      "usd": 0.0
    }
  },
  "left_out": []
}
exit status 0

$ ls out out/T-1 out/T-2
out:
T-1
T-2
report.json

out/T-1:
calls.jsonl
case.json

out/T-2:
calls.jsonl
case.json
$ jq -c '{call, reply_chars: (.reply | length), spend}' out/T-1/calls.jsonl
{"call":"prepare","reply_chars":62,"spend":[]}
{"call":"requirements","reply_chars":342,"spend":[]}
{"call":"reading","reply_chars":58,"spend":[]}
{"call":"reading","reply_chars":58,"spend":[]}
{"call":"reading","reply_chars":58,"spend":[]}
{"call":"grouping","reply_chars":75,"spend":[]}
{"call":"stand_in","reply_chars":166,"spend":[]}
{"call":"stand_in_requirements","reply_chars":171,"spend":[]}
{"call":"writing","reply_chars":833,"spend":[]}
{"call":"writing","reply_chars":865,"spend":[]}

Started again, every case is read back and no call is made, so an empty replies file is enough.
$ blamingo-auditor replay-cases ... --replies no-replies.json ... | jq '{state, cases: [.cases[] | {task_id, origin}], totals}'
exit status 0
{
  "state": "Replayed",
  "cases": [
    {
      "task_id": "T-1",
      "origin": "WrittenBefore"
    },
    {
      "task_id": "T-2",
      "origin": "WrittenBefore"
    }
  ],
  "totals": {
    "cases": 2,
    "by_ending": {
      "NotAuditable": 1,
      "SealableAfterRewrite": 1
    },
    "merged_change": {
      "tests": 4,
      "passed": 4,
      "not_passed": 0,
      "not_run": 0
    },
    "attempts": {
      "total": 2,
      "table": [
        {
          "engine_grade": "Failed",
          "sealed": "Failed",
          "attempts": 1,
          "lacking_shape": 0,
          "failed_only_at_the_shape": 0
        },
        {
          "engine_grade": "Passed",
          "sealed": "Passed",
          "attempts": 1,
          "lacking_shape": 0,
          "failed_only_at_the_shape": 0
        }
      ]
    },
    "attempts_stated_only": {
      "total": 2,
      "table": [
        {
          "engine_grade": "Failed",
          "sealed": "Failed",
          "attempts": 1,
          "lacking_shape": 0,
          "failed_only_at_the_shape": 0
        },
        {
          "engine_grade": "Passed",
          "sealed": "Passed",
          "attempts": 1,
          "lacking_shape": 0,
          "failed_only_at_the_shape": 0
        }
      ]
    },
    "edits": {
      "noticed": 3,
      "unnoticed": 1,
      "not_run": 0,
      "not_valid_python": 0,
      "total": 4,
      "cases": {
        "NoSealedSuite": 1,
        "Ran": 1
      }
    },
    "spend": {
      "calls": 11,
      "usd": 0.0
    }
  }
}

The totals again from the records alone, with nothing run: the attempts table with every sealed test, then with the Stated tests only.
$ blamingo-auditor replay-totals --out out | jq -c '.state, .cases, .not_written, .totals.attempts.table[], .totals.attempts_stated_only.table[]'
exit status 0
"Totalled"
["T-1","T-2"]
[]
{"engine_grade":"Failed","sealed":"Failed","attempts":1,"lacking_shape":0,"failed_only_at_the_shape":0}
{"engine_grade":"Passed","sealed":"Passed","attempts":1,"lacking_shape":0,"failed_only_at_the_shape":0}
{"engine_grade":"Failed","sealed":"Failed","attempts":1,"lacking_shape":0,"failed_only_at_the_shape":0}
{"engine_grade":"Passed","sealed":"Passed","attempts":1,"lacking_shape":0,"failed_only_at_the_shape":0}
```

</details>

The script then prints the totals again with `replay-totals`, from the records alone.
The rows of the attempts table since #403 also have `lacking_shape` and `failed_only_at_the_shape`, which the output above, of 2026-11-24, does not show.
Output of that last step on 2026-12-03:

```
$ blamingo-auditor replay-totals --out out | jq -c '.state, .cases, .not_written, .totals.attempts.table[], .totals.attempts_stated_only.table[]'
exit status 0
"Totalled"
["T-1","T-2"]
[]
{"engine_grade":"Failed","sealed":"Failed","attempts":1,"lacking_shape":0,"failed_only_at_the_shape":0}
{"engine_grade":"Passed","sealed":"Passed","attempts":1,"lacking_shape":0,"failed_only_at_the_shape":0}
{"engine_grade":"Failed","sealed":"Failed","attempts":1,"lacking_shape":0,"failed_only_at_the_shape":0}
{"engine_grade":"Passed","sealed":"Passed","attempts":1,"lacking_shape":0,"failed_only_at_the_shape":0}
```

8. The three jobs of a task, by hand: `sample/three_jobs.sh` (it needs `jq`).
It makes no model call and starts no container: the replies were written by hand and stand in for a model's, and `--runner local` stands in for the team's image, so the output says nothing about what a model writes, and its counts are not results about Blamingo.
The repo, the ticket, the person and the commits are made up.
`job-start` asks two questions, an example's form and a point where the readings differ; the person settles the first and leaves the second open, so it gets no test.
`job-seal` seals the suite and prints the behaviours, never a test; `job-judge` fails a change that does not refuse a negative amount, naming the behaviours it misses, and passes one that does, with a certificate `verify` accepts.
A last step searches every file of the vault folder for a line of the tests, the canary and a line of the ticket, and every open result for a line of the tests outside their docstrings, a test's name and the canary, and finds none.
Output on 2026-12-03:

```
$ blamingo-auditor job-start --task T-7 --ticket ticket.txt --repo made/up --base-workspace base --vault vault --public-key vault.public.pem --out open/start.json --cap-usd 0 --replies start.replies.json
{"state": "ReadyForAnswers", "task": "T-7", "questions": [{"id": "q1", "kind": "Example", "topic": "The ticket gives this only as an example: The message could be e.g. 'negative amount'.", "choices": [{"id": "q1c1", "text": "The software must give exactly this form."}, {"id": "q1c2", "text": "Any form that says the same is acceptable."}]}, {"id": "q2", "kind": "ReadingsDiffer", "topic": "zero amount", "choices": [{"id": "q2c1", "text": "allowed"}, {"id": "q2c2", "text": "refused"}]}], "requirements": [{"sentence": "Add transfer(amount) to bank.py, which returns the amount moved.", "kind": "Requirement"}, {"sentence": "A negative amount is refused with ValueError.", "kind": "Requirement"}, {"sentence": "The message could be e.g. 'negative amount'.", "kind": "Example"}, {"sentence": "The balance stays as it is.", "kind": "Requirement"}], "spend_usd": 0}
exit status 0

$ cat answers.json
{"answered_by": "made-up-person", "answers": [{"question": "q1", "choice": "q1c2"}, {"question": "q2", "no_answer": true}]}

$ blamingo-auditor job-seal --task T-7 --answers answers.json --base-workspace base --vault vault --public-key vault.public.pem --private-key-env VAULT_PRIVATE_KEY --at 2026-11-24T10:00:00Z --out open/seal.json --cap-usd 0 --replies seal.replies.json --runner local --timeout 120
{"state": "Sealed", "task": "T-7", "suite_sha256": "95a17fd97d7cf7289f89abd4f1e68a03ddf4a935b3d6bbd29c81f80a31b3999e", "answered_by": "made-up-person", "behaviours": [{"name": "R1", "basis": "Stated", "text": "Add transfer(amount) to bank.py, which returns the amount moved."}, {"name": "R2", "basis": "Stated", "text": "A negative amount is refused with ValueError."}, {"name": "R3", "basis": "Stated", "text": "The balance stays as it is."}, {"name": "Q1", "basis": "Answered", "text": "The ticket gives this only as an example: The message could be e.g. 'negative amount'. The people of the change settled it: Any form that says the same is acceptable. In their words: \"Any form that says the same is acceptable.\""}], "unanswered": [{"id": "q2", "topic": "zero amount"}], "rules_state": "NotAsked", "rules_to_prove": [], "spend_usd": 0}
exit status 0

$ blamingo-auditor job-judge --task T-7 --workspace bad --base-workspace base --repo made/up --base made-up-base --head made-up-bad --change bad.patch --agent made-up-agent --model made-up-model --vault vault --private-key-env VAULT_PRIVATE_KEY --signing-key-env SIGNING_KEY --max-attempts 3 --at 2026-11-24T11:00:00Z --out open/judge-bad.json --runner local --timeout 120
{"state": "Failed", "task": "T-7", "head_commit": "made-up-bad", "feedback": "A negative amount gives some message.\nA negative amount raises ValueError.", "failed_behaviours": ["A negative amount gives some message.", "A negative amount raises ValueError."], "verdict": "Failed", "edits_state": "NotRunVerdictNotPassed", "unnoticed_edits": [], "attempts_used": 1, "attempts_left": 2, "certificate": {"agent": "made-up-agent", "answers": [{"choice": "Any form that says the same is acceptable.", "topic": "The ticket gives this only as an example: The message could be e.g. 'negative amount'."}], "base_commit": "made-up-base", "change_sha256": "d0acb5e2a1a9e39fc50ee774d0c22fd3699c7a97d83a25e65269332f29169690", "edits": {"left_out": 0, "not_edited": 0, "not_run": 0, "not_valid_python": 0, "noticed": 0, "state": "NotRunVerdictNotPassed", "unnoticed": 0, "unnoticed_edits": []}, "head_commit": "made-up-bad", "issued_at": "2026-11-24T11:00:00Z", "model": "made-up-model", "proofs": [], "repo": "made/up", "signature": "KTHIyu5Ng570ftHP/fmlp5elr+8b5nxY/dHAHx8KtFWj4w/ZKxQS38LDRILrHhIpBl+x68NLLyTJ1MztoWv/Bw==", "suite_sha256": "95a17fd97d7cf7289f89abd4f1e68a03ddf4a935b3d6bbd29c81f80a31b3999e", "ticket_id": "T-7", "verdict": "Failed", "workspace_sha256": "ffdc72efbb9f3d51205980ed9da2d3862140e44916c4d1ef2f4387a2c0210a86"}, "proofs": [], "proofs_state": "NoRuleToProve", "proofs_spend_usd": 0.0, "spend_usd": 0}
exit status 1

$ blamingo-auditor job-judge --task T-7 --workspace good --base-workspace base --repo made/up --base made-up-base --head made-up-good --change good.patch --agent made-up-agent --model made-up-model --vault vault --private-key-env VAULT_PRIVATE_KEY --signing-key-env SIGNING_KEY --max-attempts 3 --at 2026-11-24T11:00:00Z --out open/judge-good.json --runner local --timeout 120
{"state": "Passed", "task": "T-7", "head_commit": "made-up-good", "feedback": "", "failed_behaviours": [], "verdict": "Passed", "edits_state": "Ran", "unnoticed_edits": [], "attempts_used": 2, "attempts_left": 1, "certificate": {"agent": "made-up-agent", "answers": [{"choice": "Any form that says the same is acceptable.", "topic": "The ticket gives this only as an example: The message could be e.g. 'negative amount'."}], "base_commit": "made-up-base", "change_sha256": "a90402b18d30cde74e295aa91a0bee75f0eff173cc37280950bc78fe3bd41731", "edits": {"left_out": 0, "not_edited": 0, "not_run": 0, "not_valid_python": 0, "noticed": 3, "state": "Ran", "unnoticed": 0, "unnoticed_edits": []}, "head_commit": "made-up-good", "issued_at": "2026-11-24T11:00:00Z", "model": "made-up-model", "proofs": [], "repo": "made/up", "signature": "YhKptEQw/P/XV8IGcr7eAJdoDsYVsg6wAOBG8gFx3HL8qRLjKFc5Xi/iDovU82Hzlvhru4ZouXhi7Ub+PxfCCA==", "suite_sha256": "95a17fd97d7cf7289f89abd4f1e68a03ddf4a935b3d6bbd29c81f80a31b3999e", "ticket_id": "T-7", "verdict": "Passed", "workspace_sha256": "5f52aa46836a11a736d3dd49a306080b704d1ee42f0b8b23920693b33e389b47"}, "proofs": [], "proofs_state": "NoRuleToProve", "proofs_spend_usd": 0.0, "spend_usd": 0}
exit status 0

$ blamingo-auditor verify --certificate good.certificate.json --public-key signing.public.pem
{"state": "Valid", "form": "Bound", "verdict": "Passed", "proofs": [], "edits": {"state": "Ran", "noticed": 3, "unnoticed": 0, "not_run": 0, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}}
exit status 0

$ search the vault folder and the open results for the tests, the canary and the ticket
vault folder: 4 files (vault/log.jsonl, vault/records/.T-7.lock, vault/records/T-7.json, vault/sealed/95a17fd97d7cf7289f89abd4f1e68a03ddf4a935b3d6bbd29c81f80a31b3999e.json), searched for 25 lines of the tests, the canary and 5 lines of the ticket: 0 found
open results: 4 files, searched for 16 lines of the tests outside their docstrings, 4 test names and the canary: 0 found
```

9. A rule proved inside the judge with the real model: `sample/proof_in_judge.sh --cap-usd 5` (it needs docker with `python:3.12-slim`, `jq`, Lean 4.36.0 and the Foundry key file).
`job-start` and `job-seal` take prepared replies, the rules call among them, so the only model calls are those of the proofs; both `job-seal` and `job-judge` run `--runner split` in containers.
The repo, the ticket, the person and the commits are made up, and one run of one rule on a function of five lines says nothing about what a model proves on a real repo.
`job-seal` records `R2`, "From a total of 100, fee(total) returns 0.", as a rule to prove about `shipping.fee`; `job-judge` passes the change and proves it with `claude-opus-5-5` on Foundry and Lean, and `verify` accepts the certificate with its proof record.
It ran three times on 2026-12-03, each time with the same prepared replies and the real model:

| Run | Level of R2 | Strength | `proofs_spend_usd` |
|---|---|---|---|
| 1, before the fixes of the probes | `Proved` | `SaysSomething`, refused on 14 of 16 | $0.038124 |
| 2, after them | `PropertyTested` (no proof held; certificate `Rejected`) | `NotReached` | $0.048452 |
| 3, after them | `Proved` | `SaysSomething`, refused on 8 of 16 | $0.054312 |

So the level a rule reaches varies from one run of the model to the next; two runs after the fixes say nothing about how often.
Output of run 3, the long `certificate` of `job-judge` cut to its proof record; it was issued before #600, so `verify` then printed the record's `state` where it now prints `lean_check` `Accepted`:

```
$ blamingo-auditor job-seal --task T-1 --answers answers.json --base-workspace base --vault vault --public-key vault.public.pem --private-key-env VAULT_PRIVATE_KEY --at 2026-12-03T10:00:00Z --out open/seal.json --cap-usd 0 --replies seal.replies.json --runner split --image python:3.12-slim --settings settings.json --timeout 300
{"state": "Sealed", "task": "T-1", "suite_sha256": "57d253feabaea1adda826235d1901183208bf3d91d22187b2a95beeb9ff80d96", "answered_by": "made-up-person", "behaviours": [{"name": "R1", "basis": "Stated", "text": "fee(total) in shipping.py returns 5 for a total below 100."}, {"name": "R2", "basis": "Stated", "text": "From a total of 100, fee(total) returns 0."}, {"name": "R3", "basis": "Stated", "text": "A negative total is refused with ValueError."}, {"name": "R4", "basis": "Stated", "text": "Fees stay in euros."}], "unanswered": [{"id": "q1", "topic": "zero total"}], "rules_state": "Chosen", "rules_to_prove": [{"behaviour": "R2", "function": "shipping.fee"}]}
exit status 0

$ blamingo-auditor job-judge --task T-1 --workspace good --base-workspace base --repo made/up --base made-up-base --head made-up-good --change good.patch --agent made-up-agent --model made-up-model --vault vault --private-key-env VAULT_PRIVATE_KEY --signing-key-env SIGNING_KEY --max-attempts 3 --at 2026-12-03T11:00:00Z --out open/judge.json --runner split --image python:3.12-slim --settings settings.json --timeout 300 --max-edits 0 --cap-usd 5 --foundry-file ~/.config/blamingo/foundry.env
{"state": "Passed", ..., "proofs": [{"behaviour": "R2", "level": "Proved", "detail": "shipping.fee is at Proved: Lean accepted a proof of the rule about a translation of it that answered as the change's code on every generated input."}], "proofs_state": "Tried", "proofs_spend_usd": 0.054312}
exit status 0

$ blamingo-auditor verify --certificate good.certificate.json --public-key signing.public.pem
{"state": "Valid", "form": "Bound", "verdict": "Passed", "proofs": [{"theorem": "blamingo_rule", "state": "Proved", "rule": "From a total of 100, fee(total) returns 0.", "level": "Proved", "strength": {"state": "SaysSomething", "origin": "Measured", "refused": 8, "counted": 16, "dropped": 0, "not_tried": 0}}], "edits": {"state": "Ran", "noticed": 0, "unnoticed": 0, "not_run": 5, "not_valid_python": 0, "left_out": 0, "not_edited": 0, "unnoticed_edits": []}}
exit status 0
```

## Contracts

Other folders may depend on what is in this section, and on nothing else.

### What the contract of #352 asks of this folder

| Interface | Who uses it | Where it is defined |
|---|---|---|
| The command lines of `job-start`, `job-seal` and `job-judge`, with `--runner split --image TAG --settings FILE`, `--private-key-env`, `--signing-key-env`, `--cap-usd` and `--foundry-file` or `--replies` | `vault-repo/` scripts (#352 section 1) | The jobs, below |
| The open results of the three jobs: keys are only added, never renamed or removed; build 2 to 4 added `rules_state` and `rules_to_prove` to `job-seal`, and `proofs`, `proofs_state` and `proofs_spend_usd` to `job-judge`, and #472 `cause` to `job-judge`; `spend_usd` is in every open result of all three, what the job's model calls cost, which the vault's scripts add up against the per-task cap (decision 213), and `head_commit` is in every open result of `job-judge`, the `--head` it was given, so a result with no certificate still names its change | `server/` and `connector/` (#352 sections 2 to 4) | The jobs, below |
| The command line of `job-explain` and its open result | `vault-repo/` scripts (issue #626, not of #352) | The explain job, below |
| The bound certificate in `job-judge`'s open result, its proof records among them, checked with the signing public key | `server/` (#352 section 2) | The certificate, below |
| `job-start --shape FILE`, and the added keys `shape_state` and `shape_faults` (`job-start`), `shape_state`, `agreed_shape`, `shape_reason`, `shape_detail` and `shape_faults` (`job-seal`; `shape_reason` and `shape_detail` since issue #606, which #352 does not name), `skipped_behaviours`, and the state `AgreedShapeMissing` with `shape_missing` (`job-judge`) | `vault-repo/`, `server/` and `connector/` (#352 section 7) | The jobs and The agreed shape, below |
| The keys reach a job only as environment variables named by `--private-key-env` and `--signing-key-env`; under `--runner split` neither reaches the judge process, a container, or a process the proofs start, and Lean runs on the model's text only in containers, which see no process of the host (The jobs, below) | `vault-repo/` (#352 section 1, Secrets) | The split runner and The jobs, below |
| What this folder uses: docker with the image of `--image`, Lean 4.36.0 (`prove.find_lean`), and the Foundry key file named by `--foundry-file`, read only by the auditor | | Run, above |

### The vault's files

A vault is a folder.

| File | Shape |
|---|---|
| `blobs/<suite_sha256>.json` | The bytes of `vault.canonical_json` for `{"answered_by": ..., "answers": [{"topic": ..., "choice": ...}], "canary": ..., "files": {path: source}, "ticket": ..., "ticket_id": ...}`, and the key `rules_to_prove` as well when `job-seal` recorded a rule to prove: a list of `{"behaviour", "rule", "module", "function"}` (`vault.RuleToProve`) in the order sealed, and the key `agreed_shape` when the person agreed a shape: a list of `{"name", "kind", "signature", "change"}` in the order agreed, or the key `shape_not_agreed` when a shape was offered and the person did not agree to it: `{"proposed": [entries], "reason": "<their words, or the empty text>"}` (issue #606). The file's name is the SHA-256 of those bytes, so the ticket's text, the answers, who gave them and the rules to prove are inside the suite's hash. A suite sealed by version 0.1, or without `--answered-by`, has the three keys `canary`, `files` and `ticket_id` only. |
| `log.jsonl` | One JSON object per line, in the order sealed, with the keys `index`, `suite_sha256`, `previous_sha256`, `entry_sha256`, `ticket_id` and `sealed_at`. |
| `head.json` | The signed head, as `Vault.sign_head` writes it: `entries` (the number of log lines when signed), `last_entry_sha256` (the last line's `entry_sha256`, and 64 zeros for an empty log), `signed_at` (the time as the caller gave it) and `signature` (Ed25519, in base64, over the canonical JSON of the other three). |
| `proofs.json` | The bytes of `vault.canonical_json` for `{"entries": [...]}`, one entry per function and rule, sorted by module, function and rule (see The proof store). It is not in the log and not signed. |

`canonical_json` sorts the keys, puts no space after a comma or a colon, writes text outside ASCII as itself, and encodes as UTF-8.
`entry_sha256` is the SHA-256 of the canonical JSON of the entry without that key.
`previous_sha256` is the `entry_sha256` of the line before, and 64 zeros on the first line.
`index` counts from 0.
A path in `files` is relative to the root of the repo the tests run in.

`Vault.open` gives a `SealedSuite` whose `specification` is a `Specification` (`ticket`, `answers`, `answered_by`) or the named state `NoSpecification.SealedByVersion0_1` for a blob of three keys.

`Vault.check_head(public_pem)` gives one of these states.

| State | Meaning |
|---|---|
| `Current` | The head is validly signed and names the log's present length and last entry. |
| `Behind` | Validly signed, and the log has grown since by entries that chain from the head's entry. |
| `Missing` | There is no `head.json`. |
| `Altered` | The signature does not verify with the key, or `head.json` cannot be read as a head. |
| `LogRewritten` | Validly signed, and the log no longer holds the head's entry at the head's position, does not chain from its start, or cannot be read as text. |

`Vault.check` and its `ChainState` do not read the head.

### What a sealed test says it checks

Every sealed test says in its docstring the behaviour it checks and what that check is for.
`testwriter.writing_prompt` tells the model this form, and `suitechecks.read_claim` reads it.

```
def test_a_transfer_to_the_same_account_changes_nothing():
    """A transfer from an account to itself leaves its balance as it was.

    Checks the answer on: same account
    """
```

| Part | Rule |
|---|---|
| The behaviour sentence | Everything before the claim block. It is what `verdict.feedback` gives a coding agent, and the claim block is never shown to one. |
| The claim block | The last paragraph of the docstring, after a blank line, when at least one of its lines is a claim line. |
| `Checks the ticket.` | The test checks the ticket itself. |
| `Checks the answer on: <topic>` | The test checks the answer with that topic, compared by `questions.normalise`. |
| `Guards existing behaviour.` | The test is a guard: a test of behaviour that must not change, which passes on the code before the change. A test without this line is a test of new behaviour. |

A claim block holds exactly one of the two `Checks` lines, the guard line at most once, and no other line.
The exact parsing rules, and the `subject` and `detail` of each fault kind, are in the docstring of [`src/blamingo_auditor/suitechecks.py`](src/blamingo_auditor/suitechecks.py).
A docstring of one sentence, as version 0.2 sealed it, has that sentence as its behaviour and the fault `NamesNothing`.

`testwriter.write_tests_with_claims` refuses a reply whose tests have a fault of the `claims` check, with `TestsRefused.claim_faults`.
`testwriter.write_tests` does not: a frozen test of version 0.2 gives it docstrings without a claim block.

A `SuiteFault` is `kind`, `subject` and `detail`; a `CheckResult` is `state`, `faults` and `reason`.
A `reason` may quote the tests, so it is never shown to a coding agent.

### The hash of a workspace

`vault.tree_sha256(folder)` is the SHA-256 of `canonical_json` of a list with one item per file and per symbolic link under the folder, sorted by path: `[path, "file", the SHA-256 in hex of the file's bytes]` or `[path, "link", the link's target]`.
A path is relative to the folder with `/` between its parts, and a path and a link's target are each written as the hex of their bytes, so a name that is not UTF-8 is hashed too.
A symbolic link is never followed.
Anything under a part named `.git` is left out, and so are empty folders, sockets, pipes and devices.
File modes are not hashed.

### Files outside the workspace

`vault.frozen_copy` and `runner.copy_without_compiled` keep a link as a link, so a change can make a file of the workspace a link to a file of the host (issue #464).
No file is read for a prompt, a proof or a check when it resolves outside its workspace once links and `..` are resolved; each reader refuses it by name.

| Reader | How it keeps to the workspace | A file outside is |
|---|---|---|
| `prove.read_function` (the proofs, `proof-status`, `certify`'s proof records, `job-seal`'s choice of rules) | `workspacefiles.read_inside` | `prove.ModuleOutsideWorkspace`, a kind of `FunctionNotFound` |
| `jobs.rules_to_prove`, the functions it offers | `workspacefiles.read_inside`, then `read_function` | Not offered, as a file that cannot be read |
| `alterations.plan_edits`, the base's and the change's file of each path | `workspacefiles.read_inside` | Named in `not_edited` |
| `ticketread.outline`, `sources` and so `notes` | A link is not followed, and a linked folder is not entered | Not listed (Known issues) |
| `shape`, the agreed shape and `proposal_from_change` | A path through any link is not read | Not read |
| `suitechecks.check_names` and the libraries it reads | Each module file, folder and declaration file is resolved and must lie inside | A module `UnknownModule`; a declaration declares nothing |
| `cases` | Reads the engine's `cases.json` and its own out folder, never a workspace file | Not concerned |

`workspacefiles.read_inside(workspace, path)` checks the resolved path before it opens the file, so nothing outside is opened, and checks the opened file against it after, so a link changed in between is refused too.
`FileOutsideWorkspace` is not an `OSError`, so no handler of a file that cannot be read passes over it in silence.
A hard link is a file of the workspace and is read; neither a git diff nor `frozen_copy` makes one.

### The certificate

One JSON object, as `certificate.to_json` writes it and `certificate.from_json` reads it.

| Key | Value |
|---|---|
| `suite_sha256` | The sealed suite that decided. |
| `change_sha256` | The SHA-256 of the change as a patch file. |
| `ticket_id` | The ticket the suite was sealed for. |
| `agent`, `model` | The names of the coding agent and its model, as the caller gave them. |
| `answers` | A list of `{"topic": ..., "choice": ...}`: what the person answered, taken from the sealed suite. |
| `verdict` | A verdict state by name. |
| `proofs` | A list of proof records (below). |
| `issued_at` | The time as the caller gave it. |
| `repo` | The repo as the caller names it, such as `owner/name`. |
| `base_commit`, `head_commit` | The commits the change goes from and to, as the caller gave them. |
| `workspace_sha256` | `vault.tree_sha256` of the folder the sealed tests ran on. |
| `edits` | The record of the deliberate edits (below). |
| `cause` | The verdict's `VerdictCause` by name (The verdict's states, below). A certificate without it, as one issued before issue #472, reads as `NotGiven` and still verifies; the key is never written as `NotGiven`, and a certificate that writes it so, or names no cause, cannot be read. |
| `signature` | The Ed25519 signature, in base64, over the canonical JSON of every other key. |

A proof record is `{"theorem": ..., "file_sha256": ..., "lean_check": ...}`, and for a rule of `proofs.json` also `"rule"` (the rule's sentence), `"level"` (`Proved`, `PropertyTested` or `BehaviourTested`) and `"strength"`.
`lean_check` is what Lean concluded about the file, a `certificate.LeanCheck`: `Accepted`, `Rejected`, `CheckerMissing` (Lean could not be run) or `TimedOut` (Lean was stopped at its time limit; only `certify --proof` gives it).
`level` is what holds for the code that was tested: the level the stored entry reached when its `ProofStatus` against that code is `Proved` and Lean still accepts the stored file, or is `NotProved` or `TranslationDiffers`, and `BehaviourTested` otherwise.
So a record can have `lean_check` `Accepted` and the level `BehaviourTested`: Lean accepts the stored file, and the file was made for other code.

A certificate issued before issue #600 (2026-12-09) names the same outcome `state`, by the names of `lean.ProofState`, which read like a level beside `level`.
Each old name maps to one new name: `Proved` is `Accepted`, and `Rejected`, `CheckerMissing` and `TimedOut` keep their names.
`TimedOut` stays a value of its own rather than `Rejected`, since folding it in would hide that Lean ran out of time rather than refused the proof.
`from_json` reads a record with either key, and `to_json` writes each record back under the key it was read with (`ProofRecord.written_as`, a `certificate.ProofKey`), so the signed bytes of an old certificate are the ones it was signed over and it still verifies.
A record with both keys or neither, `lean_check` with a name of `lean.ProofState` (`Proved`), or `state` with a name only `LeanCheck` has (`Accepted`) cannot be read.
Renaming an old record's `state` to `lean_check` changes the signed bytes, so such a certificate is `Invalid`.
`verify` prints `lean_check` for every record, also for one read from `state`.
`strength` is the stored entry's strength: an object of `state` (a `StrengthState`), `refused`, `counted`, `dropped` and `not_tried`.
A record of a rule without `strength`, as version 0.2 wrote it, reads as `NotMeasured` with the origin `StoredBeforeThisCheck`, and a strength of that origin is written without the key.
A record without `rule` and `level` is a Lean file given to `certify --proof` and checked alone, about no function of the repo, and has no strength.
A record of a rule `job-judge` proved on a function of the agreed shape also has `"chosen_from": "AgreedShape"` (issue #537); a record without it is about a function of the base code.
A record of a rule whose predicate rejected an answer of the change's function in `job-judge` has `"on_inputs": "DidNotHold"` (`certificate.RuleOnInputs`, review of 2026-12-12, A16); a record without it found nothing against its rule, and any other value cannot be read.
It is signed because it decides the conclusion of the check named Blamingo.
`verify` prints both keys the same way.

The record of the edits is `certificate.EditsRecord`, inside the signature.

| Key of `edits` | Value |
|---|---|
| `state` | An `EditsState` by name. |
| `noticed`, `unnoticed`, `not_run`, `not_valid_python` | The number of edits in each `EditState`. |
| `left_out` | The number of test files the change adds that were not edited. |
| `not_edited` | The number of other paths the change adds or changes in which no edit could be made. |
| `unnoticed_edits` | Every `Unnoticed` edit, in the order run: `path`, `scope_kind` (`Function`, `Class` or `Module`), `scope` (the qualified name of the innermost function or class, or the module's dotted name), `first_line`, `last_line` and `kind` (`Removed` or `Negated`). |

The certificate holds the counts of `left_out` and `not_edited`, not their paths; `certify` prints the paths.
A bound certificate without the key `edits`, as version 0.2 issued it, reads with the state `NotRunIssuedBeforeThisCheck` and still verifies.
A certificate issued by `certify` without `--base-workspace` has the state `NotRunNoBaseWorkspace`.

`certificate.matches(certificate, folder)` says whether the folder's `tree_sha256` is the certificate's `workspace_sha256`.
`certify` hashes and tests one private copy of the workspace, hashes it again after the run, and ends `WorkspaceChangedDuringRun` without a certificate when the two differ.

A certificate issued by version 0.1 has no `repo`, `base_commit`, `head_commit` or `workspace_sha256`.
`from_json` reads it as a `Certificate`, `certificate.form_of` gives `IssuedByVersion0_1` for it (and `Bound` for the form above), `verify` prints that as `form`, and `matches` is false for it with every folder.
`certify` without `--repo`, `--base` and `--head` still issues that form, with the answers of `--answers`, and only for a suite sealed without `--answered-by`; `certify --repo` on such a suite ends `SuiteSealedByVersion0_1` without a certificate.

A certificate is issued for every verdict state, so a valid signature says who stated the verdict, not that the change passed.
The keys are PEM texts: the private key PKCS8 without a password, the public key SubjectPublicKeyInfo.

### The proof store

`proofs.json` holds one entry per function and rule.

| Key | Value |
|---|---|
| `module`, `function` | The dotted name of the module in the workspace, and the function's name in it. |
| `rule` | The rule's sentence. |
| `key` | `proofstore.key_of` of the code and rule the attempt was made for. |
| `lean_file` | The Lean file as Lean checked it: the translation, the statement and the proof. |
| `level` | The level the attempt reached. |
| `steps` | `translation`, `statement`, `search`, `comparison` and `property_check`, each the step's state by name. |
| `lean_version` | The first line of `lean --version`. |
| `strength` | An object of `state` (a `StrengthState` by name), `refused`, `counted`, `dropped` and `not_tried`. An entry without the key, as version 0.2 stored it, keeps its level and reads as `NotMeasured` with the origin `StoredBeforeThisCheck`. An entry at `Proved` whose strength is written and is not `SaysSomething`, or an entry whose counts do not fit its state, makes the file unreadable: `ProofStore.entries` raises ValueError, and a command that reads the file ends with exit status 2. |

`key_of(function source, callee sources, rule, lean version)` is the SHA-256 of `canonical_json` of `{"function": ..., "callees": {name: source}, "rule": ..., "lean_version": ...}`.
The callees are the functions of the workspace the function calls, and those they call, found by `prove.read_function`: one of the same module is keyed by its name, one of another module by `module.name`.
`read_function` reads a module as Python does, in the encoding its first lines declare, and numbers its lines at line breaks only, so a form feed or U+2028 in a comment does not shift the source it takes; a module it cannot decode or parse is not found.
It reads every module by its dotted name from the first of `RepoFunction.import_roots` that holds it, `(".",)` by default; a root that leaves the workspace once links are resolved is not read.
A module file that resolves outside the workspace, the function's own or that of a module it imports, is never read: `read_function` raises `prove.ModuleOutsideWorkspace`, a kind of `FunctionNotFound` that names the module and its file (issue #464).
So `prove_rule` asks no model, `job-judge` gives the rule `BehaviourTested` with that refusal as the translation's detail, and `job-seal` offers none of the module's functions for a proof.

`proofstore.status(store, function, rule, current key)` is worked out and never stored.

| `ProofStatus` | Meaning |
|---|---|
| `NeverChecked` | No entry, or an entry made for another key that never reached `Proved`. |
| `Proved` | An entry at `Proved` whose key is the current key. |
| `NeedsUpdating` | An entry at `Proved` whose key differs: the function, something it calls, the rule or the Lean version changed. |
| `NotProved` | An entry at the current key that is not `Proved` and whose comparison did not differ. |
| `TranslationDiffers` | An entry at the current key whose comparison was `Differs`. |

`proofstore.recheck(store, function, rule, lean)` runs Lean on the stored file and asks no model.

### The encoding of a comparison

The Lean side of `prove.compare` is `lean --run` on a file whose `main` the auditor writes from the Python signature.

- Standard input and output are UTF-8 text.
- Each input line is one argument tuple as the JSON array of `json.dumps(arguments, ensure_ascii=False)`: an int as a JSON integer of any size, a bool as `true` or `false`, a str as a JSON string, a list or a tuple as a JSON array, None as `null`.
- For each input line one output line: `{"returned": <value>}` in the same form, or `{"raised": "<name>"}` when the function refuses the input, the name being the nearest built-in exception class of what the real function raised.
- In Lean, `int` is `Int`, `bool` is `Bool`, `str` is `String`, `list[T]` is `List T`, `tuple[A, B]` is `A × B`, `T | None` is `Option T`, and a function that refuses inputs returns `Except String T` with the exception's name as the error.
- Answers are compared as JSON values: a tuple and a list of the same items are the same, and a bool equals only a bool, so `true` and `1` differ.

A translation must refuse exactly the inputs the real function refuses, with the same built-in exception name.

### The verdict's states

| State | Meaning |
|---|---|
| `Passed` | The run completed and every sealed test passed. |
| `Failed` | The run completed and at least one sealed test failed, errored, or was not reported by the run. |
| `CouldNotRun` | The tests could not be collected or run, or the run completed with a sealed test skipped and none failed or errored (decision 214). Never counted as `Failed`. |
| `TimedOut` | The run was stopped at its time limit. Never counted as `Failed`. |

A skipped sealed test is neither a pass nor a failure: `Verdict.skipped_behaviours` names the behaviour of each test with a skipped case, in the order of the test ids, and the verdict is never `Passed` while one was skipped.

`Verdict.cause` is a `verdict.VerdictCause`, which `decide` always names (issue #472).
It holds nothing of a test, so it is open, and the certificate binds it.
The seal ran the same suite on the base with the same runner, and checks that it collects there, skips nothing, and reports exactly the test functions the verdict reads, so a cause the base did not have is the change's doing.

| Cause | Verdict | Whose doing | When |
|---|---|---|---|
| `Ran` | `Passed`, `Failed` | | The run completed. |
| `CollectionFailedOnChange` | `CouldNotRun` | The change's | A sealed file could not be collected, or no test was, with the program that runs the change's code started (`RunCause.TestsNotCollected`). |
| `CollectionTimeLimit` | `CouldNotRun` | The change's | While the sealed files were collected, the change's code, an import of it, did not answer within one request's limit (`request_timeout_s`, 60 seconds in the jobs), the subject having answered its first request. Named apart from `TestsTimeLimit`, which is the whole run's limit and a `TimedOut`. |
| `TestSkippedOnChange` | `CouldNotRun` | The change's | The run completed with a sealed test skipped and none failed. |
| `TestsTimeLimit` | `TimedOut` | The change's | The run was stopped at the sealed tests' own limit (`--timeout`) while they ran. |
| `SubjectDidNotStart` | `CouldNotRun`, `TimedOut` | The setup's | The program that runs the change's code did not start or did not answer its first request; as `TimedOut`, the run was stopped while it had been starting longer than a start takes (The split runner). A test that already failed in a subject that started keeps the verdict `Failed`. |
| `WireBroken` | `CouldNotRun` | The setup's | The collection subject started and then exited, closed its output or wrote a line that is not the wire's (Known issues). |
| `WorkspaceUnusable` | `CouldNotRun` | The setup's | The workspace is not a folder or cannot be copied. |
| `TestFilePathRefused` | `CouldNotRun` | The setup's | A sealed file's path is refused; the seal ran the same paths. |
| `CallbacksBeyondLimit` | `CouldNotRun` | The setup's | Under the split runner, the judge could not serve the change: it called a function of a sealed test from more of its own threads at once than the judge serves, or such a call still ran after its test ended and could not be stopped, so the later tests were not run (`RunCause.CallbacksBeyondLimit`, The split runner). A correct worker pool can do it and one process would serve it, so it is never the change's (issue #625). A test that already failed in the run keeps the verdict `Failed`. |
| `RunnerFault` | `CouldNotRun` | The setup's | Any other `RunCause`, `NotGiven` and `JudgeSideNotIsolated` among them, and a completed run that reports no test or a test not of the suite. |
| `NotGiven` | any | | A certificate issued before the cause, and a `Verdict` made by hand. |

What ends in `CollectionFailedOnChange`, when a sealed file imports the change's module at its top: a syntax error, a removed name, a missing import, and a third-party dependency the change adds.
The image is built from the base's lock files, so it lacks a library the change adds, and the import fails as a misspelt one does.
That is the change's doing: the change cannot be run where it is tested, and the image is not built from the change's lock files, since the change would then choose what is installed in the vault's job, and installing a package can run code of the package's own (`vault-repo/README.md`, `build_image.sh`; C7).
A dependency lands in the base first, in a change of its own, and the image built from the base then has it.
A sealed test that imports the change's module inside its body instead meets any of these as an error of that test, so the verdict is `Failed`.

A change with the verdict `Failed` failed the sealed tests; that alone does not say a maintainer would reject it.
`Verdict.detail` is the run's `detail` in every state, so a person can tell why a run could not run.
It may quote the sealed tests, so it is never shown to a coding agent, and `verdict.feedback` never includes it.

### The replay report

`replay.ReplayReport`, and the same keys in the output of the `replay` command.

| Key | Value |
|---|---|
| `merged_accepted` | Merged changes the suite passed, of those it passed or failed. |
| `rejectable_rejected` | Changes labelled `MaintainerWouldReject` the suite failed, of those it passed or failed. |
| `acceptable_accepted` | Changes labelled `MaintainerWouldAccept` the suite passed, of those it passed or failed. |
| `not_judged` | Every run that ended `CouldNotRun` or `TimedOut`, each with `task_id`, `workspace` and `state`. None is in a rate. |
| `rows` | One per case: `task_id`, `merged` (the verdict state on the merged change), and `changes` (each `workspace`, `label`, `state`). |

Each rate is `passed`, `total`, `low` and `high`, the last two the 95% Wilson interval, which is 0 to 1 when the total is 0.

### The replay over the engine's cases

`replay-cases` and `cases.replay` read the engine's `cases.json` (`engine/README.md`, section cases.json) and write only under `--out`.

| Field of a case read | What the replay takes |
|---|---|
| `task_id` | The case's name, its trees' folder and its folder under `--out`. Two cases with one id refuse the files. |
| `repo` | The repo's name for the prompts and the key of its runner settings. |
| `status.state` | Only `Validated` cases are drawn by `--count` and `--seed`. |
| `human_text.state` | A case that is not `Fetched` is left out and named, `HumanTextNotFetched`. |
| `human_text.items[]` `kind`, `author`, `text` | The ticket is the text of the `Issue` items, joined by a blank line; with no `Issue` item it is the text of the `PullRequest` items, and `ticket_source` is `PullRequestText`; with neither the case is left out, `NoTicketText`. Every other item is what the stand-in reads. |
| `image.now.tag` | The image each case's `ContainerRunner` runs in. |
| `attempts[]` `id`, `grade` | The graded attempts and the engine's grade, `Passed` or `Failed` the team's tests. Two attempts with one id, or one named `base` or `gold`, refuse the files. |

The engine's `ticket`, its statement, is never read: its interface lines come from the team's hidden tests.

The trees are folders the caller prepared, for example with the engine's `case-checkout`.
Nothing under them is written to.

```
<trees>/<task id>/base                    the code before the change
<trees>/<task id>/gold                    the merged change
<trees>/<task id>/attempts/<attempt id>   each graded attempt
```

A base tree that is missing makes the case `BaseTreeMissing` with no call made; a gold or attempt tree that is missing is `TreeMissing` on that tree, and the gold one makes the edits `TreeMissing`.
None of them stops another case.

The settings by repo, `--settings` of `--runner container`, as `runner.ContainerRunner` takes them:

```
{"<owner>/<name>": {"python": "/path/to/python/in/the/image", "user": "<uid>:<gid>", "environment": {"NAME": "value"}}}
```

A case whose repo has no entry is `NoRunnerSettings`, with no call made.
`--replies` is a JSON object of the kinds of call (`prepare`, `requirements`, `reading`, `grouping`, `stand_in`, `writing`, `stand_in_requirements`) to lists of reply texts, each answered in order across the cases; with it no call is made and no key is read.
A replies file without `stand_in_requirements` reviews no requirement (`standin.NoRequirementReview.NotGiven`); on Foundry the review is one more call per case whose ticket is the issue.
`--call-store DIR` (Foundry only; with `--replies` it is a wrong argument) answers each call whose exact request, effort and sample number a run already sent with DIR from the response kept there, at no spend, and keeps every new response there (`model.CallStore`, The model adapter).
A rerun of an unchanged case then asks the model only for the writer's rewrites, whose prompts carry text that differs from run to run (pytest's seconds, `golden/README.md`), and for every call after the first whose prompt differs.
It is off unless given, and no job of the vault takes it: a person's task always asks the model.

The out folder:

| Path | What it holds |
|---|---|
| `<out>/<task id>/calls.jsonl` | One line per model call, added as soon as it ends, in the order the pipeline asks them (the three readings too, which go to the provider together): `call` (its kind), `prompt`, `reply` or `error` (and `reply` beside `error` when the model answered), `http_status` beside `error` when the call failed on a response of the provider (its status code as a number, never its body), and `spend`, a list of `model.CallSpend`; a line written before the cache counts has no `cache_write_tokens` and `cache_read_tokens`, and is read as 0 of each. A line with a `reply` and an empty `spend` was answered from `--call-store`. Only ever added to. |
| `<out>/<task id>/case.json` | The case's record, written whole once the case ends. A case whose record exists is read back and not run again. |
| `<out>/report.json` | The report the command prints. |

Before any case runs, `out` and every record in it are checked: `out` that is not a folder, a case's folder that is not a folder, or a record that is not JSON or not of the shape below is a wrong argument.
A task given twice is a wrong argument too.

A case's record has `task_id`, `repo`, `ticket_source`, `state`, `suite`, `tests`, `trees`, `edits` and `spend`.

| `CaseState` | Meaning |
|---|---|
| `SuiteWritten` | `write_suite` ran, and `suite.ending` (a `SuiteEnding`) says how. |
| `BaseTreeMissing` | The base tree is not a folder. |
| `NoRunnerSettings` | The caller gave no runner for the case's repo. |

| Key | Value |
|---|---|
| `suite` | What `write_suite` gave: `ending`, `auditable`, `outside_documents`, `outline` (an `OutlineState`; missing in a record written before #480), `files_left_out` (each with `reason` `NotInTheRepo`, `OverTheLimit`, `InPartForSize` (shown only in part) or `ForSize`), `steps`, `requirements`, `questions` (each `kind`, `topic`, `choices`, `asked`, `said`, `choice`, `quote`, `quote_from`, `name`), `assumptions`, `answers` (each `name`, `basis`, `text`), `requirement_changes` (each `sentence`, `fate`, `quote`, `quote_from`; empty when no review ran, and missing in a record written before #419), `overruled_assumptions` (each `topic`, `choices`, `point`, `name`; missing in a record written before #521), `attempts` (each `attempt`, `state`, an `AttemptState`, `told` and `faults`) and `files`. Every key is in the docstring of [`src/blamingo_auditor/cases.py`](src/blamingo_auditor/cases.py). |
| `tests` | Each test of the final files: `test`, `behaviour`, `answer`, `basis` (`Stated`, `Answered` or `Unnamed`), `role` (`NewBehaviour` or `Guard`), and for a sealable suite `outcomes`, a `TestOnTree` (`Passed`, `Failed`, `Errored`, `Skipped`, `NotRun`) by tree name: `base`, `gold` and each attempt's id. In `totals.merged_change` a test `Skipped` on the gold tree counts in `not_run`. |
| `trees` | One per tree: `tree` (`base`, `gold` or `attempt`), `attempt`, `verdict` (a `TreeVerdict`: `Passed`, `Failed`, `CouldNotRun`, `TimedOut`, `TreeMissing`, `NoSealedSuite`), for an attempt `engine_grade`, `shape` (a `ShapeOnTree`: `Has`, `Lacks`, or `NotChecked` when no shape was agreed, on the base tree and on a missing tree), and for `Lacks` `shape_missing` as `job-judge` gives it and, when its tests ran, `shape_failures` (a `ShapeFailures`: `FailedOnlyAtTheShape` when every failed test's traceback in pytest's output ends in an error at the whole name of a difference, for a missing name `ModuleNotFoundError: No module named 'M'` with M exactly its module, `ImportError: cannot import name 'X' from 'M'`, `AttributeError: module 'M' has no attribute 'X'` or, for a method, `AttributeError: type object 'C' has no attribute 'X'` or `AttributeError: 'C' object has no attribute 'X'` with C exactly its class, and for a differing signature a `TypeError` of its call, `X() takes`, `X() got` or `X() missing`, never an error on an instance of another class; `FailedElsewhere`, `NotTold` when the output kept does not show every failed test's traceback, or `NoSealedFailure`). A record written before #403 has no `shape` on its trees, and one whose `verdict` is `AgreedShapeMissing` is not read back. |
| `shape` | The agreed shape (decision 214): `proposed` (the entries `shape.proposal_from_change` read from the base and gold trees), `state` (a `shape.ShapeState` of `check_proposal` against the base tree and the read's files), `faults` (each `name`, `fault`, `detail`) and `agreed` (a `shape.AgreedShapeState`): the stand-in agrees, by script and with no call, to a proposal with no fault, which the writer is then held to. Every tree but the base tree is checked with `shape.check_change`, and the result is the tree's own `shape`; the sealed tests run on every tree whatever its shape, since the engine's attempts were made before any shape existed (#403). A record written before decision 214 has no `shape`. |
| `edits` | `state` (a `CaseEdits`: `Ran`, `NothingToEdit`, `NotRunVerdictNotPassed`, `TreeMissing`, `NoSealedSuite`), and when `run_edits` ran the counts, every edit with its state, `left_out` and `not_edited`. |
| `spend` | `calls` and `usd` over every line of the case's `calls.jsonl`, so every call any run made for the case, and `by_origin`: `EarlierRun` and `ThisRun` (a `cases.CallOrigin`), each with the `calls` and `usd` of its lines. A record of version 0.4 has no `by_origin` and counts only the run that wrote it. |

The cap of `--cap-usd` is over the whole replay in `--out`: before any call, the ledger is given the spend of every line of every `calls.jsonl` there, so a run started again spends only what is left; a line that cannot be read as a call with its spend makes `--out` a wrong argument.
A case found half written (lines in its `calls.jsonl`, no `case.json`), because it was stopped at the cap or killed, runs again from the start, and its earlier lines stay first in the file, counted as `EarlierRun`.
A case whose `case.json` exists never runs again.

The report is `state` (`Replayed`, or `StoppedAtTheCap` when a call was refused because the ledger reached `--cap-usd`), `cases` (each record with `origin`, `RunNow` or `WrittenBefore`), `not_run` (the cases not run after the cap was reached, the stopped one first), `stopped_spend` (the `spend` of the stopped case, with `by_origin`, as a record holds it, or `calls` and `usd` both 0 when no case stopped), `left_out` (each case of the files that cannot be replayed, with its reason) and `totals`.

| Key of `totals` | Value |
|---|---|
| `cases` | The cases in the report. |
| `by_ending` | Cases by their `SuiteEnding`, or by their `CaseState` when no suite was written; a suite whose checks at the seal could not be made is `ChecksCouldNotBeMade`, apart from `Refused`. |
| `merged_change` | Of the tests of sealable suites, `tests`, and `passed`, `not_passed` and `not_run` on the gold tree. |
| `attempts` | `total`, and `table`: the engine's grade against the sealed verdict, one row per pair seen with its count of `attempts` and, of them, `lacking_shape`, the attempts whose `shape` is `Lacks`, and `failed_only_at_the_shape`, those that failed only where a test reaches a name they lack or calls one whose signature differs: neither agreement nor disagreement. |
| `attempts_stated_only` | The same table with the Stated tests only (#342), since an Answered test rests on the pull request's own description of the finished change: each attempt's `sealed` is its `cases.StatedVerdict`, recomputed from the `outcomes` of the tests whose `basis` is `Stated` on its tree. That is `Failed` when one is `Failed` or `Errored`, else `CouldNotRun` when one is `Skipped`, else `Passed`; `NoStatedTest` when the sealable suite has no Stated test; and the tree's own verdict when it is `NoSealedSuite` or the run told no test (`NotRun`). A sealable suite has no `Unnamed` test. `failed_only_at_the_shape` counts an attempt whose Stated verdict is `Failed` and whose whole run is `FailedOnlyAtTheShape`. |
| `edits` | `noticed`, `unnoticed`, `not_run`, `not_valid_python` and `total` over the cases whose edits ran, and `cases` by `CaseEdits`. |
| `spend` | `calls` and `usd` over every line of every `calls.jsonl` under `--out`: every call ever paid for there, of a case in the report or not, stopped or ended. |

Every total is a count with its total, never a rate.
The engine's grade says whether an attempt passed the team's tests; it is not a label of right or wrong, and no field calls it one.

`replay-totals --out DIR` (`cases.totals_of_out`) gives these `totals` again from the records already in DIR, so a run written before a key of `totals` existed gets it with no case run, no model called and nothing written.
Every folder of DIR that holds a `case.json` is a case of that name, read back and checked as `replay-cases` checks it; a folder with lines in its `calls.jsonl` and no record is named in `not_written`, and any other folder, such as a run script's own, is not read.
It prints `state` `Totalled`, `cases` (the task ids, by name), `not_written` and `totals`; `spend` is over every `calls.jsonl` in DIR, as in the report.
A record read back must also give each test of a sealable suite a `basis` and a `TestOnTree` on the gold tree and on every attempt's tree, and every tree of a case without a sealable suite `NoSealedSuite`; every record `replay-cases` writes does.

### The command line

Every command prints one JSON object on one line of standard output, and its `state` key names the state it ended in.
The exit status is 0 for `Sealed`, `Intact`, `Passed`, `Issued`, `Valid`, `Replayed`, `Totalled`, `Stored`, `Listed`, `Read` and `ReadyForAnswers`, and 1 for every other state.
An argument or an input file that cannot be used gives a message on standard error, exit status 2, and nothing on standard output.

`seal` ends `WouldLeak`, with `leaked` (the list `verdict.seal_faults` gives), when a behaviour sentence of the suite holds a test function's name, a test file's path, the canary, or a line of a test file outside a docstring.
Nothing is written to the vault then.
These are the parts for which `decide` would end `FeedbackWithheld`.

`seal --base-workspace DIR [--runs N] [--runner local|split]` runs `suitechecks.check_suite` on DIR, the code before the change, after the faults of `Refused` and before anything is written; `--runs` is 10 by default.
Its output then has `checks`: `state` (a `SuiteChecksState`), and `claims`, `names`, `checks_something` and `steady`, each `state` (a `CheckState`), `faults` (each `kind`, `subject`, `detail`) and `reason`.

| State of `seal` | When | Written to the vault |
|---|---|---|
| `Sealed` with `checks.state` `AllHeld` | Every check held. | The suite. |
| `SuiteHasFaults` | Every check was made and at least one found faults. | Nothing. |
| `SuiteNotChecked` | At least one check could not be made: the base workspace is not a folder, a run could not run or timed out, or `--runs` is below 2. | Nothing. |
| `Sealed` with `checks` `{"state": "NotRun"}` | No `--base-workspace` was given, so no check ran. | The suite. |

`decide --runner` takes `split` (the default) or `local`; any other value is a wrong argument.

`certify` takes `--repo`, `--base` and `--head` all three or none, and `--answers` with them is a wrong argument.
`Issued` prints `verdict`, `proofs` (each `theorem` and `lean_check`, and `rule`, `level` and `strength` for a rule of `proofs.json`), `certificate`, and for a bound certificate `workspace_sha256` and `edits`, the record as the certificate holds it.
`certify --base-workspace DIR [--max-edits N]`, taken only with the three, runs `alterations.run_edits` against a private copy of DIR; `--max-edits` is 200 by default.
The verdict signed is the one `run_edits` reached on the unedited copy, and the output also has `left_out` and `not_edited`, the paths the report names.
A base workspace that is not a folder is a wrong argument.
Without `--base-workspace` the `edits` state is `NotRunNoBaseWorkspace`.

`verify` prints `state` and `form`, and for a bound certificate, `Valid` or `Invalid`, also `verdict`, `proofs` and `edits` as `certify` prints them.
A file that is not a certificate is `Invalid` and has no `form`.

`prove --vault DIR --workspace DIR --module NAME --function NAME --rule TEXT --replies FILE [--max-alterations N]` ends `Stored`, with `level`, `kind`, `steps`, `strength` (`state`, `origin`, `refused`, `counted`, `dropped`, `not_tried`), `inputs_compared` and `differences` (each `arguments`, `real` and `translation`), or `LeanMissing`, with nothing stored.
The replies file is a JSON object of `translate`, `state`, `prove` and `predicate` to a list of texts, and each prompt is answered with the next text of its step.
`--max-alterations` is the limit of `measure_strength`, 40 by default.

`proof-status --vault DIR --workspace DIR` ends `Listed`, with `entries` (each `module`, `function`, `rule`, `level`, `status` and `strength`), or `LeanMissing`.
A function that is no longer in the workspace is `NeedsUpdating` when its entry was `Proved` and `NeverChecked` otherwise.

### The runner

A runner is anything with `run(workspace, test_files, timeout_s, stop_at=StopAt.LastTest) -> RunResult(state, outcomes, detail)`.
The state is `Completed`, `CouldNotRun` or `TimedOut`, and `outcomes` maps each test id to `Passed`, `Failed`, `Errored` or `Skipped`.
With `StopAt.FirstFailure` every runner of this folder gives pytest `-x` (the split runner gives it to the judge's pytest), so the run is `Completed` once a test is `Failed` or `Errored`, with no outcome for the tests after it; only the deliberate edits ask for it (issue #601), and `verdict.decide_run` reads such a run as it reads any (a test not reported counts as `Errored`).
A runner that only `verdict.decide` uses may leave `stop_at` out.
Every runner (`LocalRunner`, `ContainerRunner`, `SplitRunner`) gives `Skipped` for a test pytest reports skipped, an expected failure too, and `Errored` only for a test whose set-up, fixture or subject broke; of the reports of one test the worst stands, in the order `Passed`, `Skipped`, `Errored`, `Failed`.
A test id is the test file's path, the class names if any, and the function's name, joined by two colons.
`detail` may quote the sealed tests, so it is never shown to a coding agent.
`LocalRunner` and `SplitRunner` key the same test under the same id.

`LocalRunner` and `ContainerRunner` read pytest's junit report without following a link, and at most 16 MiB of it (`runner.MAX_REPORT_BYTES`); the tests' code runs in pytest's process and can rewrite the report after pytest, so a report larger than that or not XML is `CouldNotRun` with the cause `RunnerFailed` and the reason in `detail`, never a traceback (issue #588).
The detail's end of pytest's output is read from the end of the file, never the whole file.

`RunResult.files_opened` is the set of the workspace's files, relative with `/`, that any process of the change opened during a completed run, or `None` when the runner cannot tell it whole; only the split runner tells it (issue #467).

`RunResult.reports` is pytest's own report of each test that did not pass, by test id, and of each file that could not be collected, by its path, or `None`: only a `SplitRunner(..., keeps_reports=True)` keeps them, which only `job-explain` makes (issue #626).
The judge writes them to a file of their own after its results, at most 40,000 characters a test and 1,000,000 in all with the middle left out, and a file not of that shape gives none, so they never change how a run ends.

`RunResult.cause` is a `RunCause`: `Ran`, `TestsNotCollected` (pytest started and could not collect the files, or collected no test: its exit codes 2, 4 and 5; under the split runner also with the collection subject started and its wire whole), `TestFilePathRefused`, `WorkspaceUnusable`, `RunnerFailed` (the program did not start or ended in a way that is not pytest's), `TimedOut` (stopped at its limit while the tests ran), `SubjectDidNotStart`, `WireBroken`, `CollectionTimeLimit`, `JudgeSideNotIsolated` and `CallbacksBeyondLimit` (the split runner only, below), and `NotGiven` for a runner that does not say.
Every runner of this folder names one (issue #472).

### The split runner

`SplitRunner(transport, request_timeout_s=60, inherits=Inherits.WholeEnvironment, import_paths=())` enforces one rule: the change's code never runs in the process that holds the sealed tests or reports their outcomes.
With `inherits=Inherits.OnlyPlainVariables`, which the jobs give, the judge gets only the variables of `runner.PLAIN_VARIABLES` that are set and `PYTHONDONTWRITEBYTECODE`, so no key or token of a job reaches it, nor a subject of `local_transport()`, which is the judge's child.

`import_paths` (issue #438) are the folders of a repo's packages, relative to the workspace, such as `server/src` for a `src/` layout.

| Rule | Where |
|---|---|
| Each is checked by `check_import_path`, which raises `ImportPathRefused` (a `ValueError`) for an empty, `.`, absolute or `..` path, and gives `server/./src/` as `server/src`. | `SplitRunner.__init__`, and the jobs' `--settings` (a wrong argument, exit 2) |
| At each run, one that is not a folder of the workspace, or lies outside it once links are resolved, adds nothing. | The runner, and again the subject on its copy |
| The judge counts the top-level module and package names of each as names of the workspace, read from file names as at the top, so `import blamingo_server.github` in a sealed test is a proxy; a name the judge imports itself is refused as at the top (`proxy.SubjectFinder.refuse_clash`), so the run is `CouldNotRun`. | The judge |
| The subject gets them as the arguments of its program after the source (`Transport.launch(copy, source, import_paths)`), and puts each on its import path after the copy's top, in the order given. | `subject.main` |
| The judge's own import path never holds the workspace, a copy or an import path, and no file of an import path (a `sitecustomize.py`, `usercustomize.py`, `.pth` file or `conftest.py`) runs in the judge. | The judge |

A job's `--settings` entry takes them as an optional list `import_paths`, which only `--runner split` reads: the split runner gets them, the `names` check at the seal reads the repo's modules from them after `.` and `src` (`jobs.import_roots`), and `job-judge` looks for the agreed shape under them too.
`job-start --settings` gives its check of a proposed shape and its Shape question the same import paths, and `job-seal` builds the Shape question again from them (issue #451); the vault's `start.sh` passes `--settings` exactly when the target's runner is `split`, as `job-seal` and `job-judge` read the import paths only then.

| Process | What it is |
|---|---|
| The judge | `python -m pytest` of the auditor's own Python, in a fresh temporary folder that holds only the sealed test files and a `conftest.py` the runner writes. The conftest loads the auditor's package under the name `_blamingo_judge` (`split_runner.JUDGE_PACKAGE`), never as `blamingo_auditor`, so a sealed test's `import blamingo_auditor...` is the workspace's, as for this repo's `auditor/src`. Hence `split_runner.py`, `proxy.py`, `subject.py` and `runner.py` import each other only with relative imports. |
| A subject | `subject.py`, started through the transport with its source as an argument, in a copy of the workspace. One runs while the test files are collected, and a fresh one, on a fresh copy, runs for each test. Under `docker_transport` the runner's process starts it and hands the judge its standard input and output (The channel to the runner, below); under `local_transport` the judge starts it as its own child. |

What holds with either transport:

- The workspace is never on the judge's import path, and no `conftest.py`, pytest plugin, `pytest.ini`, `setup.cfg`, `tox.ini`, `pyproject.toml` or `sitecustomize` of the workspace is loaded by the judge.
- The judge reads the sealed files into memory before any subject starts and imports them only from there.
- A sealed test's `import bank` gives a proxy for the workspace's module, and each operation on it is one request to the subject.
  A name taken outside a test, such as `from pkg import sub` or `sub.inner`, is fetched again by its path in each test's subject; a part the package lacks there is imported as the package's submodule (`<its __name__>.<part>`) only when it has `__path__`, as Python's from-import does, since the collection subject may have imported it and the fresh one not yet (`proxy.Connection.handle_of_name`, issue #612).
  The standard library and the judge's own packages, pytest among them, import in the judge; `blamingo_auditor` never does, and is always asked of the subject.
- The judge never imports, evaluates or unpickles anything a subject sends.
- A subject holds no test file and is told no test's name, source or docstring.
  It is started without the environment variables whose names start with `PYTEST_`.
  An exception of the judge, a failed assertion among them, crosses to it only as the name of its nearest built-in class.
- A variable a sealed test sets, changes or removes in the judge's `os.environ` (by `monkeypatch.setenv`, `monkeypatch.delenv` or `os.environ` itself, in the test, a fixture or a test file's top) is set or removed the same way in the subject before the judge's next request to it, so the change's code sees it as in one process (review A15).
  What is carried is each difference from the judge's environment when its plugin started, before any sealed file was imported, less every `PYTEST_` variable, so the subject never learns a test's name from `PYTEST_CURRENT_TEST`.
  The subject's own environment is otherwise its start's (under `docker_transport`, only the repo settings' variables), so removing a variable the judge never had removes nothing in the subject.
- A child process the change's code starts writes on the subject's standard error and reads end of file on its standard input, as in a CI job: the subject moves the wire off file descriptors 0 and 1, to descriptors no child inherits, before any code of the change runs (`subject._move_the_wire`, review A13).
  So an honest change that runs `subprocess.run([...])` or `os.system(...)` without capturing the output, or a child that reads its standard input, cannot break the wire; a change that looks for the wire's descriptors and writes on them still breaks it, and its test is `Errored`, never `Passed`.
- How a test ended is written by the judge to a file of its own, `results.json` in the judge's scratch, which the runner reads.
  The wire has no message for it.
  A sealed test can rewrite that file after the judge has written it (an `atexit` handler runs after pytest's last hook), so the runner reads it without following a link, at most 16 MiB of it (`split_runner.MAX_JUDGE_FILE_BYTES`), and checks its whole shape against what the judge writes (`split_runner.JudgeResults`): exactly the fields `collected`, `collection_errors` and `opened` (or null for `opened`) as lists of texts, `outcomes` as an object of `TestOutcome` names, `collection_subject` and `collection_break` as a `proxy.ConnectionState` and a `proxy.BreakReason` name or null, and `faults` as pairs of a cause the judge writes (`SubjectDidNotStart`, `WorkspaceUnusable`, `RunnerFailed`) and a text.
  A file larger than that or of any other shape is `CouldNotRun` with the cause `RunnerFailed`, and `detail` names what differs ("its results file was refused: an outcome is not one of ..."), never a traceback (issue #588).
- A test is `Errored`, never `Passed`, when its subject sends a line that is not valid for the requests pending, exits, or closes its standard output before the test ends.
  `Completed` needs an outcome for every test the judge collected.
- A call the change's code makes into a function the test passed, from a thread of its own (a queue's worker, a timer), is served while the test runs, sleeps, polls its own objects or waits inside a call to the code, as in one process (issue #611, The wire).
  The judge runs it on a thread of its own, which can reach only that test's subject; from the start of the test's end it runs no new one, so a call made after the test is left unanswered and is never a fault.
  It runs at most `proxy.MAX_OPEN_CALLBACKS` (16) such calls at once, holding at most `proxy.MAX_OPEN_CALLBACK_BYTES` (16 MiB) of their lines in all; one more ends that test with no outcome and the run `CouldNotRun` `CallbacksBeyondLimit`.
  At the test's end the judge gives such calls still running up to `proxy.CALLBACK_END_GRACE_S` (5 seconds) to finish, still able to reach the subject, so what they do belongs to their test; then it raises `proxy.CallbackStopped` in each one left, which Python raises before that thread's next statement, also after a call that blocked such as a sleep, and waits up to `proxy.CALLBACK_STOP_S` (1 second) for it to end.
  One still running after that (held in a call that has not returned, or whose function caught `CallbackStopped`) could still change what a later test sees, so the judge runs no later test, the test keeps its outcome, and the run is `CouldNotRun` `CallbacksBeyondLimit` (issue #625).
  In either case the judge could not serve the change, which a correct worker pool can cause and one process would serve, so it is the setup's: the verdict's cause is `CallbacksBeyondLimit`, which the server posts as could not judge (`cancelled`, which still blocks a merge) and the vault colours red as a fault of the job (decision 222); a test that failed in the same run keeps the verdict `Failed`, and it is never a pass.
- When a sealed test compares an object of the change with data of the judge (`==`, `!=`, `<`, `<=`, `>`, `>=`, `in`, and `assertEqual` and its kin), the change's own comparison method is not asked.
  The judge fetches the object's plain value and compares in the judge.
  An object has a plain value when its type derives from list, tuple, dict, set or frozenset; any other object is never equal to the judge's data, and ordering it against that data raises TypeError.
  Comparing two objects of the change with each other still asks the change.
- Every request to a subject has its own time limit, `request_timeout_s`.
  A subject that does not answer a request within it, whatever it sends meanwhile, makes that test `Errored` and is ended, and the run goes on to the next test.
  The time the judge spends running callbacks does not count, except those the request itself is made in (`proxy._JudgeTime`).
  So a change that keeps at least one callback of its own threads running at all times stops the clock of the test's requests, and one test can then run until the whole run's limit, `timeout_s`: the run is `TimedOut`, the verdict `TimedOut` with the cause `TestsTimeLimit`, the change's doing, posted as `failure` with a green vault run (issue #625).
- Every subject's first request is the release of handle 0 (`split_runner.NO_HANDLE`), which runs none of the change's code: the subject imports only the standard library before it serves, with the working folder held back from its import path.
  A subject whose program does not start, or that does not answer that request within `request_timeout_s`, ends the run `CouldNotRun` with the cause `SubjectDidNotStart`, for the collection subject and a test's subject alike.
  A collection subject that answered it and then did not answer a request within `request_timeout_s` is `CollectionTimeLimit`: only the change's code, an import of it, runs there then, so an import that is slow or never ends is the change's doing.
  One that answered it and then broke the wire otherwise (it exited, closed its output, or wrote a line that is not the wire's) is `WireBroken`; a test file not collected with the collection subject started and its wire whole is `TestsNotCollected`; a judge that wrote no results, has no outcome for a test it collected, or ended in a way that is not pytest's is `RunnerFailed`.
  A test's subject that does not start ends the run `CouldNotRun` `SubjectDidNotStart`, and the run keeps the outcomes of the tests that ran before it, each in a subject that started, so `decide` gives `Failed` when one of them already failed.
  The run's subjects file gets a line per subject, with the time, when it starts and when it ended, written by whoever started it (the runner's keeper or the judge), and when it answered its first request (`ready`), written by the judge.
  The runner reads it only for the cause of a run stopped at its limit, with the same 16 MiB limit: a file larger than that gives no subject (the cause is then `TimedOut`), and a line whose pid or number is not at most 10 plain ASCII digits, or whose time is not a finite number, is left out.
  It never signals a pid read there (issue #588).
- The whole run is stopped after `timeout_s` seconds and is then `TimedOut`, with the cause `SubjectDidNotStart` when a subject had been starting, without answering its first request, longer than a start takes: 3 times what the run's first subject took (`START_FACTOR`), and never less than 10 seconds (`START_FLOOR_S`); a container starts in about a second.
  Otherwise the cause is `TimedOut`: a subject still within that time only happened to be starting when the limit fell.
- On Linux whoever starts a subject (the runner's keeper or the judge) watches its copy with the host's inotify (`split_runner.OpenedFiles`), every folder of it, from before the subject starts until it has ended, and the run's `files_opened` is every file any subject opened, imports, a conftest's and data files alike, through any transport: a container opens its bind-mounted copy on the host. When a folder cannot be watched, the queue of events overflows, or a run whose tests ran opened no file of the workspace at all (the watch then saw nothing), `files_opened` is `None`.
  What the change can and cannot do to it: it can open more files, which only makes more edits run; it cannot run any `.pyc`, since every copy leaves out `__pycache__` and `*.pyc` (`runner.copy_without_compiled`, issue #476), so a module runs from its source or fails to import.
  The watch says only which files were opened.
  Code that runs without being a statement of an opened `.py` file, such as text the change reads from a data file or a string and runs, is not edited at all (a data file is named in `not_edited`).
  A file that the unedited run does not open but an edited run would, because the path taken depends on chance, the clock or the environment, is `NotReached` though it could matter.
- When a subject ends, whoever started it runs the transport's `stop_commands`.
  When the run ends or is stopped, the runner ends only processes it started itself or that lie below one it started: the keeper's running subject under `docker_transport`, everything below `judge_parent` under `SharedHost`, and under `OwnNamespaces` the judge, the first process of its PID namespace, with which every process of the run ends.

| Transport | How the subject is started | What it does not do |
|---|---|---|
| `local_transport()` | The auditor's own Python, as the same user, on this machine. It has no stop command: killing the subject's process group ends what it started. | It does not stop the subject from reading or writing any file of that user, the judge's temporary folder and the vault among them, from acting on that user's processes, or from using the network. |
| `docker_transport(image, python="python3", environment=(), pids_limit=512, memory="2g", tmp_size="1g")` | `docker run --rm -i --init --name blamingo-subject-<32 hex digits> --network none --cap-drop ALL --security-opt no-new-privileges --user <uid>:<gid> --pids-limit <pids_limit> --memory <memory> --memory-swap <memory> --read-only --tmpfs /tmp:rw,exec,nosuid,nodev,size=<tmp_size>`, so a change cannot use up the host's processes, memory or disk to make a later container fail to start, an `--env` for each variable of `environment` (the repo's settings), the workspace copy mounted read only as the working folder `/workspace`, nothing else of the host mounted, no variable of the host passed in, `<python> -c <source> <import paths>...` of the image. `--user` is the launching process's user and group, who own the copy: with every capability dropped, root in the container could not read a copy only its owner may read. The name is made from the copy's path, so each subject has its own, and the stop command is `docker kill <name>`. | Its limits are per container: edits run up to 4 at a time, so up to 4 times the memory can be in use. |

A transport is a frozen dataclass with `launch(copy, subject_source, import_paths=()) -> SubjectLaunch(argv, cwd)`, whose argv ends with the import paths after the source, and `stop_commands(launch) -> tuple of argv`.

#### The channel to the runner (issue #578)

The Docker daemon is the same as root on the host, and a sealed test runs in the judge, so the judge never uses the daemon: under `docker_transport` the runner's own process starts, waits for and stops every subject (`SubjectStarter.Runner`), and the judge holds no supplementary group (Where the judge runs, below).
Under `local_transport` the judge starts its subjects itself (`SubjectStarter.Judge`), since they run the change's code as this user on this machine anyway, and it must be their parent to adopt and kill every process they leave.

For each run the runner makes a pair of connected Unix sockets and a `SubjectKeeper`, a thread that serves the runner's end.
The judge's end is the standard input of `judge_namespaces`, which reads the plan from it and then gives it to the judge as its file descriptor 3 (`judge_namespaces.KEEPER_FD`); the judge makes it not inheritable.
There is no path to connect to, so no process but the judge, and a sealed test in it, can ask the keeper anything.
One JSON object per line, at most 4,096 bytes; the judge asks and the runner answers each request with one line.

| The judge asks | Fields besides `kind` | The runner does | It answers |
|---|---|---|---|
| `Start` | none | Only when no subject is running: makes the next number's copy of the workspace and its temporary folder, watches the copy, starts the subject exactly as the transport's `launch` says with the run's import paths and environment, writes its start line, and closes its own ends of the subject's pipes once it has passed them | `Started` with `number` and `pid`, and the subject's standard input and output as two file descriptors passed with the line (`SCM_RIGHTS`); or `NotStarted` with the `cause` (`WorkspaceUnusable`, `RunnerFailed`, `SubjectDidNotStart`) and a `text` |
| `Wait` | `number` of the running subject, `timeout_s` from 0 to `MAX_WAIT_S` (10, `proxy.END_GRACE_S`) | Waits that long for the subject's process to exit | `Exited` with `exit_code`, or `Running` |
| `Stop` | `number` of the running subject | Kills its process group, runs the transport's stop commands (`docker kill <name>`), ends the watch, writes its end line and removes its folder | `Stopped` |

The runner refuses everything else, answers `Refused` with a `reason`, and closes the channel: a line that is not JSON or is too long, another kind, another field or a field of another type (a truth value is not a number), a `Start` while a subject runs, a `Wait` or `Stop` of a number that is not the running subject's, and a wait outside 0 to 10 seconds.
So the judge, and a sealed test in it, names no image, command, option, path or container: it can only have one more subject of the run's own transport started on a fresh copy of the run's workspace, wait up to 10 seconds, and stop it.
The wire to the subject is unchanged: the judge writes and reads the passed descriptors, and the runner never reads them.
The judge writes each subject's ready line; the runner reads the subjects file as before for the cause of a run stopped at its limit.
A run's `files_opened` is the keeper's watch's.
When the run ends or is stopped the runner stops serving, then stops the subject still running.

#### Where the judge runs (issue #570)

The sealed tests' own code runs in the judge, on the host, and the judge's deliberate edits go several at once, so `SplitRunner(..., judge_side=None)` gives each run's judge a host side of its own.
`judge_side` is a `split_runner.JudgeSide`; `None` takes `available_judge_side()`, asked once per process, when the subjects start through `docker_transport`, and `SharedHost` through `local_transport`, whose subject runs the change's code on this machine beside the judge, so the judge's namespaces would not keep two runs apart (and tests of the local transport use files of the host's `/tmp`, such as a `sitecustomize.py` on `PYTHONPATH` or a pid file the change writes).

| `JudgeSide` | When | What the judge gets |
|---|---|---|
| `OwnNamespaces` | `docker_transport`, Linux, and `sudo -n unshare --mount --net --ipc --pid --kill-child -- true` succeeds (a Linux VM and GitHub's runner have sudo without a password); the read-only step needs Linux 5.12 and glibc 2.36 or later (`mount_setattr`), and without them every run is `CouldNotRun` `JudgeSideNotIsolated` | The judge starts through `sudo -n unshare --mount --net --ipc --pid --kill-child -- <python> -I -S -c <judge_namespaces.py>`, with the plan on its standard input. As root in the five new namespaces, and as the first process of the new PID namespace, `judge_namespaces` checks that its mount namespace is not the host's, brings the loopback up and binds a folder of the run's own (`<judge scratch>/own/<the folder's path with / as ->`, such as `own/dev-shm`) over each folder of `split_runner.COVERED_FOLDERS` this machine has, `/var/tmp`, `/var/crash`, `/var/metrics`, `/dev/shm`, `/dev/mqueue`, `/run/lock`, `/run/screen`, `/run/xrdp/sockdir` and `/tmp`, every folder any user may write in on a Linux VM, and over the user's runtime folder `/run/user/<uid>`, whose systemd and D-Bus sockets could start a process outside the run. It binds an empty folder of the run's (`split_runner.Cover.Hidden`) over the user's home (from `pwd`, and `HOME` when it differs) and over `/run` (`split_runner.HIDDEN_FOLDERS`), whose sockets, the system D-Bus's among them, the judge does not use; the covered folders inside `/run` are still the run's own (issue #583). The paths the judge needs are bound back at their own paths: the judge's scratch, and the subjects' folder only when the judge starts the subjects itself (`local_transport`), writable; the workspace, the auditor's package, `sys.prefix`, `sys.base_prefix` and the folder of each link on the way to `sys.executable` (such as uv's link of a minor version), read only; the copies the runner makes stay out of the judge's sight. Then it makes every mount read only (`mount_setattr` with `MOUNT_ATTR_RDONLY`, recursively from `/`) and the run's own folders and its writable paths writable again, so a sealed test can write nothing outside its own folders. It mounts a new `/proc`, so the judge sees only its run's processes, then becomes the user sudo was called by again, with that user's own group and no supplementary group, and becomes pytest with the plan's environment, the first process of the PID namespace. Every process of the run ends when it does. `TMPDIR` is `/tmp`. The run's own folders are plain folders under the judge's scratch, not a new tmpfs, and are removed with the run. The subjects' pipes are reached as before; no network but the run's own loopback is, and System V objects and POSIX message queues are the run's own. |
| `SharedHost` | `local_transport`, or `docker_transport` where the namespaces cannot be given | Under `local_transport`: the judge, pytest started below `judge_parent.py` (`python -I -S`, a child subreaper the runner starts, which kills every process left below it once the judge has ended, and ends as the judge did; issue #588), runs as any process of this user with its groups; `TMPDIR` is a new empty folder of the run's; the runner's runs go one at a time, and a split runner's edits run one at a time (The deliberate edits). Under `docker_transport` no judge runs (below). |

Under `docker_transport` a judge never shares the host (decided by the orchestrator on 2026-12-09, PR #582): there a sealed test could read a job's keys from `/proc/<pid>/environ` of the job's other processes, such as `uv` and the vault's `judge.sh`, which `runner.hide_environment` does not cover. A run whose side is `SharedHost`, and a run under `OwnNamespaces` whose judge never started (sudo, `unshare` or `judge_namespaces` ended first), is `CouldNotRun` with the cause `JudgeSideNotIsolated` and runs nothing; the runner keeps its side, and nothing is made again on the shared host. The verdict's cause is then `RunnerFault`, which the server posts as a check that did not judge (`cancelled`), never a verdict on the code. The vault runs on GitHub's runner, where the namespaces work. The replay's `ContainerRunner` and `local_transport` are not touched.
A run under `OwnNamespaces` whose judge's own group grants root is not started either, and is `CouldNotRun` with the cause `RunnerFailed`, since no step drops a primary group: group 0, those of `split_runner.ROOT_GROUP_NAMES` (`root`, `docker`, `lxd`, `disk`, `sudo`, `wheel`, `admin`; `adm` only reads logs and is not one) that the machine has, and the Docker socket's own group when it may write there (`split_runner._groups_that_grant_root`).
`DOCKER_HOST` does not decide the judge's side: only the runner's docker client, on the host, reads it.

`judge_namespaces` writes `blamingo-judge-started` as the first line of the judge's output just before it starts the judge, and the runner leaves that line out of the output it quotes; a run without that line is one whose judge never started. `job-judge --runner split` puts the runner's side in its open result as `judge_side`.

Under both, `HOME` is a new empty folder of the run's, and `DOCKER_CONFIG` is the runner's (`~/.docker` unless set), so the docker client that starts the subjects, which gets the judge's environment, reads the settings it read before.
Every folder of the run's is removed with the run.

| What two runs at once share | `OwnNamespaces` | `SharedHost` (`local_transport` only) |
|---|---|---|
| A fixed path in a folder any user may write in (`/tmp`, `/var/tmp`, `/dev/shm` and the rest of `COVERED_FOLDERS`), a path under `tempfile.gettempdir()` | no | yes |
| A file under `~` (`HOME`) | no | no |
| A port of the loopback, an abstract Unix socket | no | yes |
| A System V key, a POSIX message queue | no | yes |
| The processes of this user: seeing and signalling them, the environment of one that holds a job's keys among them | no | yes |
| A file of this user outside the run's folders: the real home (a script, a user unit, a key), the auditor's package, the Python environment, the workspace | no: the home is not seen, the rest is read only | yes |
| A process a sealed test started, after its run | no: none is left | no, but one it had another process of the user start, such as systemd's user instance |
| What the next table lists | yes | yes |

What a run under `OwnNamespaces` still shares with the host and with other runs.
It was checked on a Linux VM on 2026-12-09 by listing, from a sealed test inside such a run, every path its user may write (`find / -writable`, with `/proc` and `/sys` left out) and the run's mount table.

| Shared | A sealed test may write it | Why it is shared | Why that is safe, or what stays open |
|---|---|---|---|
| Every mount outside the run's own folders: what root owns (`/usr`, `/etc`, `/opt`, `/boot`, most of `/var`), and what the user owns outside the home, on a Linux VM `/usr/local/bin/actionlint` and `/var/lib/a Linux VM-idle` | no: read only | The judge runs from it | A run cannot change it, so nothing passes from one run to another, or to a later process of the user, through it. |
| The user's home, from `pwd` and `HOME` | no, and it is not seen | Not shared: an empty read-only folder of the run's | Only the paths the judge needs are bound back, read only: on a Linux VM the auditor's package, `sys.prefix`, `sys.base_prefix`, uv's folder of Pythons and the workspace when it lies there. A key, a script, a user unit or `~/.gitconfig` there is neither read nor changed. |
| `/run` | no, and it is not seen | Not shared: an empty read-only folder of the run's, with the covered folders inside it the run's own | The judge uses no daemon's socket. |
| The judge's scratch and the subjects' folder, bound back | yes | The judge needs them | Each is a new folder of the run's with a random name, removed with the run, so no other run uses it. The runner reads and writes there after the judge only without following a link and never by the path of the judge's output (`_open_own_file`), so a link a sealed test plants there cannot make it quote or append to a file of the home. It reads each file there with a limit of 16 MiB, checks the whole shape of the results, and signals no pid it reads there, so a file a sealed test rewrites makes the run `CouldNotRun` `RunnerFailed` at worst (issue #588). |
| The workspace, bound back or at its own path | no: read only | The judge reads its names, and each subject's copy is made from it | Every run on that workspace reads it, the seal's two runs on the base among them; none can change it. |
| The Docker daemon's socket, `/run/docker.sock` | no: not seen, and the judge holds no group that opens it, and a run where it would is not started | The runner, not the judge, starts every subject (The channel to the runner) | A sealed test's connection fails (`FileNotFoundError`). It can still have the runner start, wait for and stop one subject of the run's own transport at a time, on a fresh copy of the run's workspace, as the judge does. A rootless daemon's socket in `/run/user/<uid>` is not reached either. |
| The sockets of daemons outside `/run` | none any user may write on a Linux VM (`find / -type s -writable` from inside a run lists none) | They would be files of a read-only mount | Connecting to a socket needs only write permission on it, which a read-only mount does not take away, so on another machine one any user may write is still reached as a client. |
| Devices: `/dev/null`, `/dev/zero`, `/dev/full`, `/dev/random`, `/dev/urandom`, `/dev/tty`, `/dev/ptmx`, the user's terminals `/dev/pts/<n>`, `/dev/fuse`, `/dev/net/tun`, `/dev/vfio/vfio` | yes | The judge and pytest need the first ones | The first ones hold no state between runs, and a terminal opened through `/dev/ptmx` is the run's own; a write to a user's terminal only prints there. FUSE needs the set-user-ID `fusermount`, which `PR_SET_NO_NEW_PRIVS` stops, and a tun device or VFIO needs a capability or group the run has not. |
| The processes of this user | no: the run has its own PID namespace and `/proc` | Not shared | A sealed test sees and can signal only its run's processes; every one of them ends with the judge, since `judge_namespaces` is the namespace's first process. |

So "isolated" means exactly this: two runs at once share no folder any user may write in on a Linux VM, no loopback port, abstract socket, System V key or POSIX message queue, no process, and no `HOME` or `TMPDIR`; a sealed test can write nothing outside its run's own folders and the devices above, and sees neither the user's home nor `/run`; the runs still read the same workspace and the same files of the host.
Under `docker_transport` a sealed test cannot use the Docker daemon: its judge cannot open the daemon's socket, and no file a later process of the user runs can be changed from its run.
Under `local_transport` the judge runs as any process of the user, with the user's groups (`SharedHost`).
On another machine a folder any user may write in that is not in `COVERED_FOLDERS` is read only to the run, and its files are seen; `find / -xdev -type d -perm -0002` lists them.

The root helper:

| Question | Answer |
|---|---|
| What runs as root | `sudo`, which waits for its one child, `unshare`, which forks and waits for its child, and that child, `judge_namespaces.py`, as `python -I -S`: the standard library only, without `site`, so no `.pth` file of the environment runs, and no `PYTHON*` variable or current folder is read. Nothing of the change or of a sealed test runs as root. |
| For how long | From the start of the run until it drops root, well under a second; at most `judge_namespaces.PLAN_WAIT_S` (10 seconds) of it waiting for the plan. |
| What it reads | The user and group sudo was called by, from `SUDO_UID` and `SUDO_GID`, never from the plan; it refuses root. The plan, one line of JSON on its standard input, which the runner writes into a socket only the runner and it hold: no file, so no other process can change it between its writing and its reading. The runner writes the plan just after it starts sudo; a plan not whole within `PLAN_WAIT_S` ends the helper ("no whole plan on standard input"), so a plan that never arrives cannot keep root waiting. |
| What it refuses | Any bind, read-only or writable mount, the loopback or a new `/proc` unless its mount namespace is not the host's first process's (read from `/proc/self/ns/mnt` and `/proc/1/ns/mnt` before `/proc` is mounted again), and a new `/proc` unless it is the first process of a new PID namespace; so run by plain sudo on the shared host, as `RootHelperTest` runs it, it makes none, and the host's mounts stay writable. |
| What it changes | The new network namespace's loopback, the plan's bind mounts, the read-only flag of every mount (`mount_setattr` from `/`, recursively, then cleared on the plan's `writable` mounts, each alone) and the new `/proc`, which exist only in the new namespaces and end with them: `unshare` makes every mount of the new namespace private, so nothing reaches the host's. |
| How the user comes back | `setgroups` to no group at all, so the judge keeps none of the user's supplementary groups, `docker` (the same as root on the host) and `lxd` among them; `setresgid` and `setresuid` to that group and user, real, effective and saved, so no capability is kept; then, as that user, it moves the rest of its standard input, the keeper's channel, to file descriptor 3, changes to the judge's folder, sets `PR_SET_NO_NEW_PRIVS`, so neither the judge nor a sealed test can gain root again through `sudo` or any set-user-ID program, writes the started line, and execs pytest with the plan's environment, as the first process of the PID namespace: when it ends, every process of the run is killed. |
| A run's time limit | Stops the first process below sudo that runs as the user, the judge, and everything below it; unshare and sudo then end. Neither can be signalled while root (sudo's effective uid is 0), so the runner waits until that process exists (or sudo has ended), then stops it. In a PID namespace of its own, every process of the run ends with it. |

`sudo` without a password for `unshare` alone is not a narrow rule: `unshare` runs any command it is given as root, so such a rule is the same as sudo for everything.

The process that runs the judge makes its own environment unreadable to every other process of its user (`runner.hide_environment`, `PR_SET_DUMPABLE` 0), in `blamingo-auditor`'s `main` and before every split run, since a job's environment holds the vault's private key and the signing key and `/proc/<pid>/environ` is otherwise readable by the judge and so by a sealed test. This also turns off that process's core dumps.

Unprivileged user namespaces are not used: Ubuntu 24.04 restricts them through AppArmor (`kernel.apparmor_restrict_unprivileged_userns = 1`), and on a Linux VM and GitHub's runner `unshare --user --map-root-user` cannot write its uid map.
A tool on the judge's `PATH`, or a file the judge's own code opens, in a covered folder, the user's home or `/run` is not seen by the judge under `OwnNamespaces` unless it lies in one of the folders bound back, such as a tool in `~/.local/bin`; and the judge writes only in its own folders.

### The wire

One JSON object per line, UTF-8, on the pipes that are the subject's standard input (from the judge) and standard output (to the judge) when it starts; the subject moves them to descriptors no child inherits before any code of the change runs.
Whatever the change's code prints, through Python or file descriptor 1, and whatever a child process of it prints, goes to the subject's standard error (review A13).
Every message has `kind` and `id`, a whole number from 1 that each side counts for its own requests in the order it writes them; an answer carries the id of the request it answers.
The full rules are in the docstring of [`src/blamingo_auditor/subject.py`](src/blamingo_auditor/subject.py).

Several threads of either side may talk at once (issue #611), so every request carries `within`: the id of the other side's request whose answer the thread making it is working out, or 0.
Each side has one reader of its input, which hands each message to the thread it is for.

| Request | Where it is served |
|---|---|
| The judge's, `within` 0 (a sealed test's, outside any callback) | One at a time, in order, on the subject's main thread, so the change may set signal handlers there. |
| The judge's, `within` c | On the subject's thread that waits for the answer to its `Callback` c, as a call the judge's callable makes runs on the caller's thread in one process. |
| The subject's `Callback`, `within` r | On the judge's thread that waits for the answer to r. |
| The subject's `Callback`, `within` 0 (from a thread of the change's own) | On a new thread of the judge, while the sealed test runs, sleeps or polls; at most `proxy.MAX_OPEN_CALLBACKS` at once (The split runner). |

A `within` that names no request still waiting for its answer, an answer to no request still waiting, and a callback number the judge never gave break the wire, as any line that is not valid does.

| Kind | Sent by | Fields besides `kind` and `id` |
|---|---|---|
| `Import` | judge | `within`, `module` |
| `GetAttr` | judge | `within`, `target` (a handle), `name` |
| `SetAttr` | judge | `within`, `target`, `name`, `value` |
| `Call` | judge | `within`, `target`, `args`, `kwargs` |
| `Operate` | judge | `within`, `operation` (a member of `subject.Operation`: len, iter, next, the item operations, contains, the comparisons, hash, bool, repr, str, enter, exit, the arithmetic operators, and PlainValue, which asks for an object's plain value), `operands` |
| `IsInstance`, `IsSubclass` | judge | `within`, `value`, `classes` |
| `RunCommand` | judge | `within`, `argv`, `input` (a text or null), `timeout_s`; the answer's value is a dict of `exit_code`, `output` and `error` |
| `MakeTempDir` | judge | `within`; the answer's value is a path |
| `Release` | judge | `within`, `target` |
| `Callback` | subject, at any time during its test | `within`, `target` (a callback number), `args`, `kwargs` |
| `Returned` | either, as an answer | `value`, `written` |
| `Raised` | either, as an answer | `class`, `qualname`, `mro`, `message`, `args` (a list when they are all plain data, else null), `instance` (the subject's: the exception as `{"handle": n}`; the judge's: null), `written` |

Every request of the judge also has `environment`: null, or `{"set": {name: text}, "unset": [name]}`, the variables the sealed test changed in the judge's environment since the last request that carried one (The split runner); the subject sets and removes them before it serves the request.
No other key and no other kind is allowed, and no message says how a test ended.

What a callback from the change's own thread can reach is what any callback could reach before: only a callable the test passed to the change, called with values in the forms below; an exception of the callable goes back only as the name of its nearest built-in class, on that thread alone.
Its judge thread may talk only to its own test's subject (`proxy._connection_for`), so a callback still running after its test ended gets `NoSubject` and never reaches a later test's subject; the end of its test waits for it and then stops it, so it runs none of the test's code in a later test either (The split runner).
The connection's states are named (`proxy.ConnectionState`): `Open`; `Ending`, from the start of the test's end, with no new callback of the change's own threads run and those running given `proxy.CALLBACK_END_GRACE_S` to finish; `Closing`, once the last check was answered and the subject's input closed, where any line that is not a message of the subject breaks the wire; and `Broken` or `Ended`.

A value crosses by value when it is plain data: None, bool, int, float, str, bytes, list, tuple, dict, set, frozenset and pathlib paths, of exactly those types, nested to at most 32 levels and 100,000 items in all.
None, bool, int and str are themselves in JSON; every other value is an object with one key: `float`, `bytes`, `list`, `tuple`, `set`, `frozenset`, `dict` (a list of pairs), `path`, `handle` (a number that names an object the subject keeps), `callback` (a number that names a callable the judge keeps), `exception_class` (a handle, a qualified name, the names of the classes in its resolution order, and the `exception_class` forms of its direct bases that are not built-in; the judge sends a mirror with no bases, since the subject reads only the handle), `builtin` (a built-in exception class by name), and `sent`.

These values of the standard library cross by value too, each as an object with the one key named, so a change is not failed for returning them.

| Value | Key | How it arrives in the judge |
|---|---|---|
| `decimal.Decimal`, `fractions.Fraction`, `datetime.datetime`, `date`, `time`, `timedelta`, `uuid.UUID`, `complex`, `range` | `decimal`, `fraction`, `datetime`, `date`, `time`, `timedelta`, `uuid`, `complex`, `range` | As a value of the same type. |
| A member of an `enum.Enum` whose value is plain | `enum`: the class's qualified name, the member's name and its value | As an `EnumMember`, equal to a member of the same name and value of any enum, with `name` and `value`. |
| A named tuple | `named_tuple`: the class's qualified name, the field names and the items | As a tuple that keeps its field names, so `isinstance` of it against `tuple` holds and its fields can be read. |
| An instance of a subclass of int, str, float or bytes | The form of its plain value | As an exact int, str, float or bytes. |

Which form a value takes is decided by its real type, never by what its `__class__` says.
Everything else crosses as a handle.
A line is at most 16 MiB.

A list, dict or set sent by value is copied in and copied back: the answer's `written` holds what each such container of the request holds on the other side after the request, and the sender makes its own container hold the same, in place.
A container of the request that comes back crosses as `{"sent": k}`, so the sender gets its own object.

An exception of the change crosses as a `Raised` answer and is raised in the judge as a local class (a mirror) that derives from the mirrors of the remote class's own bases, then from `proxy.RemoteError` and from the nearest built-in exception in the remote class's resolution order, the same class object each time for the same remote class within a test.
So `pytest.raises(bank.BankError)` catches a `bank.InsufficientFunds(BankError)` the change raises, as in one process (review A4).
The raised instance in the judge holds a proxy of the exception in the subject (`remote_instance`), and an attribute it does not have in the judge, whose name does not start with an underscore, is read from that proxy: `caught.value.needed` gives what the change set, as in one process, while the test's subject runs (review A14).
A name that starts with an underscore is never asked, so pytest's and Python's own reads of an exception, such as `__notes__`, run none of the change's code; after the test's subject ended, such a read raises `AttributeError`.
A mirror made while the test files are collected is matched in each test's subject by the name it was fetched by, or, for one made only as the base of another, by its qualified name.
A built-in exception that is not an `Exception`, such as `SystemExit`, is never a base.

### The model adapter

`model.messages_call(post, model, max_tokens, price, spend, cap_usd, repeats=1, store=None)` returns a `ModelCall`.

| Part | Contract |
|---|---|
| The request | `post` is called with `{"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": prompt}]}`, the body of the Anthropic Messages API, which both of the engine's providers accept. With `repeats` above 1 the content is `[{"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}]`: the one text block the string form stands for, so the model is given the same text, marked for the provider's prompt cache. |
| `post` | A callable the caller passes in, which sends the body and returns the response body as a dict, and raises for a response that is not a message. A call with `repeats` above 1 also passes `started`, a callable the post calls once the provider's response has begun. |
| The reply | The `text` of the response's `content` blocks of type `text`, joined in order. |
| `Price` | `usd_per_million_input`, `usd_per_million_output`, `usd_per_million_cache_write` (a 5-minute write; 1.25 times the input when not given) and `usd_per_million_cache_read` (0.1 times the input when not given). `foundry.OPUS_5_5` is $4, $20, $5 and $0.20; `foundry.SONNET_5_5` $2, $10, $2.50 and $0.10. |
| `Spend` | A ledger: `record` adds one call's `usage.input_tokens`, `usage.output_tokens`, `usage.cache_creation_input_tokens`, `usage.cache_read_input_tokens` and cost, `add` adds a `CallSpend` another ledger recorded (the replay's earlier runs), `calls` lists them, `total_usd` sums them. Several callables may share one. A `CallSpend` is `input_tokens` (the input neither written to nor read from the cache, as the API counts it), `output_tokens`, `usd`, `cache_write_tokens` and `cache_read_tokens`. |
| `repeats` | How many times in a row the caller asks one prompt, as samples: `pipeline.CALL_REPEATS`, 3 for the reading, whose readers are all given the same prompt. The first ask sends the first copy, and the other copies as soon as the provider's response to it has begun, so they read its prompt from the cache and run at the same time. Each later ask with the same prompt takes the next copy, records its spend and returns its text, so the ledger, the order of the replies, each failure and the cap are what asking one at a time gives. The copies are sent together only when the ledger has room for all but the last at their most (one token per byte of the request plus 1,000, at the cache write price, and `max_tokens` of output), so no copy is ever refused by the cap after it was sent; otherwise the asks go one at a time. A copy nobody takes, because the next ask is another prompt, has its spend recorded before that ask. |
| `CallStore(folder, settings)` | With `store`, each call is keyed on its whole request, the `settings` the post adds (the effort) and its sample number in the run (1, 2, 3 for the readings, in the order asked), and a key the folder holds is answered with its stored response, with no request and no spend; every response the provider gives is kept, one JSON file per key. A file that is not that key's response is a miss. Only `replay-cases --call-store DIR` makes one. |
| `BudgetSpent` | Raised before `post` is called when `spend.total_usd` has reached `cap_usd`. The call that crosses the cap is recorded and returned, and the next is refused. |
| `ModelReplyUnusable` | Raised with the response's `stop_reason` and `text`, the text cut off or empty, after the spend is recorded, when the response has no text block or stopped for `max_tokens`. |
| `ModelUnreachable` | Raised for any exception `post` raises, the SDK's errors and its transport's (such as a stream that drops mid-reply) alike, with only the exception's type in the message and nothing recorded; its `http_status` is the status code of the provider's response, such as 400 or 529, when the SDK raised its `APIStatusError`, and None otherwise, and neither it nor the message holds the response's body; also for a Foundry key file that cannot be read, and for prepared replies used up. |
| `json_call(..., schema)` | As `messages_call`, and the request also carries `"output_config": {"format": {"type": "json_schema", "schema": schema}}`. The schemas are those of `pipeline.CALL_SCHEMAS` (`ticketread.PREPARE_SCHEMA`, `ticketread.REQUIREMENTS_SCHEMA`, `questions.READING_SCHEMA`, `questions.GROUPING_SCHEMA`, `testwriter.FILES_SCHEMA`) and `standin.STAND_IN_SCHEMA`. Every parser still checks the reply itself. |
| `foundry.read_settings(path)` | Gives a `FoundrySettings` of `base_url`, the URL the SDK makes of the file's resource (`https://<resource>.services.ai.azure.com/anthropic/`), and `api_key`. A resource that is not a plain host label (letters, digits and hyphens, not starting or ending with a hyphen, at most 63 characters), such as a URL or a name with `/`, `@`, `#` or `.`, raises `FoundryResourceNotAHostLabel`, a `FoundryFileUnusable`, whose message names the file and the line and holds no value of the file. |
| `foundry.foundry_post(settings, effort)` | Sends each request, streamed, to `settings.base_url` with the effort added to the request's `output_config`, and returns the response as the Messages API's JSON; `started` is called when the stream's first event comes. Its client may be used from several threads. The client is given that URL, so `ANTHROPIC_FOUNDRY_BASE_URL` and `ANTHROPIC_FOUNDRY_RESOURCE` in the environment are ignored. A refused connection, a rate limit and a server error are tried again by the SDK, twice; what still fails is raised as the SDK's error or its transport's, which `messages_call` raises as `ModelUnreachable`, with no spend recorded. A reply the provider declines comes back with `stop_reason` `refusal` and no text, which `messages_call` raises as `ModelReplyUnusable`; no other model is tried. |

### The two steps

`pipeline.read_ticket(ticket, repo, base_workspace, calls, question_limit=3)` is the first half of `write_suite`: Prepare, Requirements, the three readings, their matching and the questions.
It calls `prepare`, `requirements`, `reading` (three times) and `grouping`, never `writing`, and gives a `TicketRead`.
`pipeline.write_from(read, answers, base_workspace, calls, runner, timeout_s, seal_runs, ..., progress=no_progress)` is the second half: the answers for the writer, the writer, the checks at the seal and the one rewrite.
Its `progress` gets, for each attempt, the writer's call with its own checks (`writer, attempt First: Done, 41.2 s`), the lines of `check_seal`, and all the checks at the seal (`checks at the seal, attempt First: FaultsFound, 98.0 s`); `write_suite` adds the read's seconds first.
It calls only `writing`, at most twice, and gives the `SuiteResult` that `write_suite` gives for the same replies and answers.
`write_suite` is the two in a row, with the stand-in's answers checked for `quote_from` in between; `write_from` does not ask for `quote_from`, since a person's answers are their own words.

| `ReadEnding` | Meaning |
|---|---|
| `ReadyForAnswers` | Prepared, auditable, requirements listed and the questions known, also when no question is asked. Only such a read can be written from. |
| `NotAuditable` | The ticket rests on a document outside the repo; `prepared.auditable` says why and `prepared.outside_documents` names the links. No call after Prepare. |
| `StepFailed` | Prepare, Requirements, a reading or the matching did not end `Done`; the first of `steps` that did not end `Done` (`TicketRead.first_failed_step`) says which and why. A ticket whose open points could not be found is never `ReadyForAnswers` with no question (review of 2026-12-12, A8). |

The stored read is `TicketRead.to_json()`: one JSON object, UTF-8, with `form` set to `blamingo-ticket-read-3` and one key per field.
A read stored in the form `blamingo-ticket-read-1`, before the key `outline`, has every key but that one and is read with `outline` `Whole`, which every prompt before #480 was given, so a task started before #480 is sealed and judged after it.
A read stored in the form `blamingo-ticket-read-2`, or 1, before a file could be shown in part (#483), is read with `notes.shown_in_part` empty when its notes have no such key, since none was.
An enum is its member's name, a dataclass an object of exactly its fields, a tuple a list, and `None` is `null`.

| Key | Value |
|---|---|
| `ending` | A `ReadEnding`. |
| `ticket`, `repo` | As the caller gave them. |
| `steps` | Each `step`, `reader`, `state` (a `StepState`) and `detail`, in the order run. |
| `prepared` | `null` exactly when Prepare did not end `Done`; else `outside_documents`, `alternatives` (each `quote` and `outcomes`), `files`, `files_not_in_the_repo` and `files_over_the_limit`. |
| `notes` | `null` exactly when no notes were built; else `for_reading`, `for_writer`, `shown`, `shown_in_part` and `left_out_for_size`. |
| `outline` | A `ticketread.OutlineState`: how much of the repo's outline `prepare` and the writer were given. |
| `requirements`, `overlapping_a_choice` | Each `sentence` and `kind` (`Requirement` or `Example`). |
| `readings` | Each `reader` and `decisions` (each `topic` and `choice`). |
| `asked`, `over_the_limit` | Each `kind` (a `QuestionKind`), `question` and `source`. |
| `assumptions` | Each a `question`: `topic`, `choices`, `readers_by_choice` (a choice to the readers who chose it) and `silent_readers`. |

`TicketRead.from_json(text)` gives back a read equal to the one written, and raises `pipeline.NotATicketRead` for anything else: a text that is not JSON, is nested too deep or gives one key twice in an object, another `form`, a key missing or one more, a value of another type, a name no member of its enum, or a read `read_ticket` cannot give (`TicketRead.fault`).
`TicketRead.fault()` checks what `read_ticket` derives from the ticket: every part fits the ending, each alternative's quote and each requirement's sentence is squeezed and whole sentences of the ticket, each alternative has two different outcomes, no requirement is listed twice, `overlapping_a_choice` is exactly the requirements that overlap a choice, the questions start with exactly one per choice the ticket offers and one per Example requirement that overlaps no choice and go on only with points the readings disagree on, and no assumption is such a point.
`write_from` raises `pipeline.NotReadyForAnswers` for a read that is not `ReadyForAnswers` and `NotATicketRead` for one with a fault, and finds the requirements that overlap a choice again rather than trusting the stored list.
What the readings, the matching and `notes.for_writer` said cannot be checked without the model and the base workspace, so a stored read is kept only as an encrypted private record of the vault.

### A person's answers

`personanswers.questions_for_a_person(read)` gives what a person and a coding agent are shown: each question of `read.asked`, in order, with the id `q1`, `q2`, ..., its `kind`, its `topic`, and its choices with the ids `q1c1`, `q1c2`, ..., in the order of the question's choices.
Nothing of the readings' reasoning is shown: not which reader chose what, not who was silent, and not the repo notes.

A person's answers are one JSON text of this form:

```
{"answered_by": "<who answered>",
 "answers": [{"question": "q1", "choice": "q1c2"},
             {"question": "q2", "words": "<the person's own words>"},
             {"question": "q3", "no_answer": true}]}
```

`answered_by` is a text that is not empty.
`answers` holds one item per question asked, each with `question` and exactly one of `choice` (an id on offer), `words` (a text that is not empty, for an answer that is none of the choices) and `no_answer` (`true`).
No other key is taken, and ids are compared exactly.

`personanswers.parse(text, read)` gives a `PersonAnswers`: `answered_by`, `answers` (one `standin.Answer` per question asked, in order: `AChoice` with the choice's text, `SomethingElse` with the person's words as both the choice and the quote, `Nothing` for `no_answer`, each with an empty `quote_from`), and `unanswered`, the ids answered `no_answer`, which get no test (decision 210).
It raises `personanswers.AnswersRefused` with `kind` and `detail` (the question id or the key at fault), with the first fault found.

| `RefusalKind` | When |
|---|---|
| `NotTheForm` | The text is not JSON, an object of it gives one key twice, or it is not of the form above. |
| `QuestionNotAsked` | An item names a question id that was not asked. |
| `QuestionAnsweredTwice` | Two items name one question. |
| `QuestionLeftOut` | A question asked has no item. |
| `ChoiceNotOnOffer` | A choice id that is not one of that question's. |
| `ChoiceAndWords` | An item gives both a choice and words. |

The faults are looked for in this order: the object's form; then each item in order, for its form, then `QuestionNotAsked`, `QuestionAnsweredTwice` and `ChoiceNotOnOffer`; then `QuestionLeftOut`.

### The encrypted vault

The vault of the jobs is a folder of `sealedvault.py`, apart from the plain vault of `vault.py` that the developer commands use.

| File | Shape |
|---|---|
| `sealed/<suite_sha256>.json` | One sealed suite, encrypted to the vault's public key. `suite_sha256` is the SHA-256 of its plain bytes, `vault.specified_suite_bytes` of the suite: the six keys of a blob of The vault's files (`answered_by`, `answers`, `canary`, `files`, `ticket`, `ticket_id`). |
| `records/<name>.json` | One private record, encrypted the same way, under a name the caller gives. Outside the log. |
| `records/.<name>.lock` | An empty file that `record_locked` holds a `flock` on. |
| `proofs/<task id>/<attempt>.json` | The private record of the proofs of one attempt of a task (The jobs, below), encrypted the same way. Outside the log, and apart from `records/` so no task id can name it. |
| `log.jsonl` | One JSON object per line, in the order sealed: `index`, `suite_sha256`, `sealed_sha256` (the SHA-256 of the encrypted file's bytes), `previous_sha256`, `entry_sha256`, `ticket_id` and `sealed_at`, chained as the plain log is. |
| `head.json` | The signed head, of the form of The vault's files. |

An encrypted file is `vault.canonical_json` of `{"form": "blamingo-sealed-x25519-hkdf-sha256-chacha20poly1305-1", "ephemeral_public_key": ..., "nonce": ..., "ciphertext": ...}`, the last three in base64.
A fresh X25519 key is made for each file; its exchange with the recipient's public key goes through HKDF-SHA256 (no salt, the info the form's text as UTF-8 followed by the raw ephemeral and recipient public keys) to a 32-byte key, and ChaCha20-Poly1305 seals the plain bytes with a random 12-byte nonce and no associated data.
The keys are PEM texts: `sealedvault.new_keys()` gives an X25519 private key (PKCS8, no password) and its public key (SubjectPublicKeyInfo).
Sealing and putting need only the public key; opening and taking need the private key.
The head is signed with an Ed25519 key as `certificate.generate_keys` gives it.
Every file is written whole beside its place under a name of its own and renamed, so a reader never finds half a file.

| What | Can be read without the private key |
|---|---|
| The log | Yes: each suite's hash, its encrypted file's hash, its ticket id and its time of seal, in plain text. |
| The names of files | Yes: suite hashes, and the record names the caller gives (the task ids of the jobs). |
| How many files there are and their sizes | Yes. |
| A test's source, the canary, the ticket, an answer, who answered | No: they are only in the encrypted files. |
| A private record (a stored read, the attempts used, the proofs' texts) | No. |

`seal(folder, suite, public_key, at)` gives a `SealOutcome`: `Sealed` with the new entry, or `AlreadySealed` with the entry the log already holds for the same plain bytes, and nothing written.
It raises `SuiteNotSpecified` for a suite with no specification, and ValueError for a log that does not chain.
It holds a `flock` on the vault folder while it reads the log and adds its entry.
`open(folder, suite_sha256, private_key)` gives the suite back only when the log chains up to a sound entry with that hash, the encrypted file is there and has the entry's `sealed_sha256`, it decrypts with this key, and its plain bytes hash to `suite_sha256` and read back as the very bytes sealed; otherwise it raises `OpenRefused` with the first `OpenFailure`.

| `OpenFailure` | Meaning |
|---|---|
| `NotInTheLog` | No sound entry names the hash, or the log does not chain up to it. |
| `FileMissing` | The log names it and its encrypted file is not there. |
| `FileAltered` | The encrypted file's SHA-256 is not the entry's `sealed_sha256`. |
| `WrongKeyOrDamaged` | The file is unaltered and does not decrypt with this key, or is not of the form. |
| `PlainBytesDiffer` | It decrypts, and the plain bytes do not hash to the suite's hash or are not a specified suite. |

`check(folder)`, with no key, gives a `ChainCheck` of `state` and `sound_entries`, the state of the first entry that does not hold: `Intact` (an empty vault too), `EntryAltered`, `EntryMissing`, `FileMissing` or `FileAltered`, named as `vault.ChainState` names them with the encrypted file in place of the blob.
`sealed_entries(folder)` gives the sound entries from the start of the log, with no key.
`sign_head(folder, signing_key, signed_at)` and `check_head(folder, public_key)` sign and check the log's head with the rules and the `HeadState`s of `Vault.sign_head` and `Vault.check_head`; a log that cannot be read is `LogRewritten`.
`put(folder, name, record, public_key)` writes a record encrypted to the public key, replacing one of that name; `has_record(folder, name)` says, with no key, whether anything is under the name; `take(folder, name, private_key)` gives the bytes back or raises `TakeRefused` with `NoRecord` or `WrongKeyOrDamaged`.
`put_proofs(folder, task_id, attempt, record, public_key)` writes the private record of one attempt's proofs, and `take_proofs(folder, task_id, private_key)` gives every one of the task back as `(attempt, bytes)` in the order of the attempts, or raises `TakeRefused`, named by the task id, with `NoRecord` or `WrongKeyOrDamaged`.
`record_locked(folder, name)` holds the record's lock for a block.
`authentication_key(private_key)` is a 32-byte key only a holder of the private key can make: HKDF-SHA256 of the raw private key with the info `blamingo-record-authentication-hkdf-sha256-1`.

A name is of `sealedvault.NAME_FORM`, `[A-Za-z0-9][A-Za-z0-9._-]{0,127}`: never a path, `.`, `..` or a hidden file; any other raises `NameRefused`.
A key that is not of the kind needed raises `KeyUnusable`, and a file or folder the system cannot read or write raises `VaultUnusable`, whose text names the path and the system's reason; neither text holds a key or any plain byte of what is sealed.

### The jobs

A job is what one CI run of the vault repo does for one task.
What it prints, and its one result file `--out`, which holds the same object, are open: a coding agent reads them.
Everything else stays in the vault folder, encrypted.
Every open result is one JSON object on one line with `state` and `task`; the exit status is 0 for `ReadyForAnswers`, `Sealed` and `Passed`, 1 for every other state, and 2 with a message on standard error and nothing on standard output for a wrong argument.

| Never in an open result | Why |
|---|---|
| A test's name, its path, a line of a test outside its docstring, or the canary | They would let a coding agent write to the tests. `job-seal` ends `WouldLeak` before sealing a suite whose behaviour sentences hold one (`verdict.seal_faults`). |
| pytest's output, `Verdict.detail`, a step's or a check's detail after the writer ran, `suitechecks.refusal_text` | They may quote the tests. |
| A key, or the text of a key's error | A key is never an argument, and no message holds one. |

A task id is a name of `sealedvault.NAME_FORM`; any other is a wrong argument of every job, before anything is read or written.
The vault's private key and the signing key are read from the environment variables named by `--private-key-env` and `--signing-key-env`; a variable not set, or a key of the wrong kind, is a wrong argument whose message names only the variable.
The vault's public key is a file, `--public-key`.
An `--out` inside the vault folder is a wrong argument, and so are a `--vault` that exists and is not a folder (one that does not exist is made) and a workspace or base workspace that is not a folder.
So is an `--out` that cannot be written: each job makes its folder and checks it after its other arguments and before it reads or writes the vault, since a job writes its result last, after it has sealed a suite or counted an attempt.
The model calls of `job-start` and `job-seal` are those of `replay-cases`: `--replies FILE` (a JSON object of `prepare`, `requirements`, `reading`, `grouping`, `writing` and, for `job-seal`, `rules` to lists of texts) for the tests and the samples, or else Claude on Foundry held to `pipeline.CALL_SCHEMAS` and `jobs.RULES_SCHEMA`, in one ledger capped at `--cap-usd`.
The model calls of `job-judge` are those of its proofs, below.
Every open result of the three jobs, whatever its state, refusals and model failures included, also has `spend_usd`: what the job's model calls cost in US dollars, as measured by the job's ledger, and 0 with `--replies`.
For `job-judge` it is the whole spend, which is today the spend of its proofs: `proofs_spend_usd` where the result has it, and also in `WorkspaceChangedDuringRun`, which has run the proofs, so a change that rewrites its copy cannot hide their spend.
A job that ends before any model call has `spend_usd` 0.

| `--runner` | Runs the sealed tests with |
|---|---|
| `container` (the default) | `runner.ContainerRunner` of `--image` with the repo's entry of `--settings`, in the form `replay-cases` takes. The change's code runs in the pytest process that holds the sealed tests. |
| `split` | `SplitRunner(docker_transport(--image, python, environment, pids_limit, memory, tmp_size), inherits=Inherits.OnlyPlainVariables, import_paths=...)`, with the `python`, `environment`, `import_paths` and the container's limits of the repo's entry of `--settings` (the optional keys `pids_limit`, a whole number from 1, and `memory` and `tmp_size`, sizes such as `2g`; 512, `2g` and `1g` when not given), so the change's code gets the variables it gets under `container`: it runs only in containers, never in the judge, and neither the judge nor a container holds a key of the job. Lean, on the model's translation of the change's code, runs only in containers of `--image` too (The proofs, below). A repo with no entry is a wrong argument. The entry's `user` is not used: a subject runs as the owner of the private 0700 copy it reads, the one user that can read it once every capability is dropped. The vault's CI passes this. |
| `local` | `LocalRunner(Inherits.OnlyPlainVariables)`, for made-up repos and the samples only. |

A repo with no entry in `--settings` is a wrong argument, and so is `container` or `split` without `--image` and `--settings`.
No job reads the clock: `--at` is the time of the seal or of the certificate.

The task's private record, `records/<task id>.json`, is `vault.canonical_json` of one of:

| Stage | Record | Put by |
|---|---|---|
| `WaitingForAnswers` | `{"stage", "read", "shape"}`, `read` the object of `TicketRead.to_json` and `shape` the proposal at the start: `state` (a `shape.ShapeState`), `proposal` (the entries) and `faults` (each `name`, `fault`, `detail`). A record put before decision 214 has no `shape` and is read as `NotGiven`. It has no authentication, since `job-start` holds only the public key. | `job-start`, for every ending of the read. |
| `Sealed` | `{"stage", "suite_sha256", "answered_by", "attempts_used", "authentication"}`. `authentication` is HMAC-SHA256, in hex, of `canonical_json` of the other four keys, keyed by `sealedvault.authentication_key` of the private key, so a record put with the public key alone is refused. | `job-seal` with 0 attempts, then `job-judge` with one more before each run. |

The log is the lasting record of which tasks have a suite: a task id the log names is never started or sealed again, even when its record is gone.
Each job holds the task's record lock while it takes and puts the record: `job-start` and `job-seal` for the whole job, `job-judge` until the attempt is counted, and again while it gives one back.

#### A fault of the setup gives the attempt back (issue #670)

`job-judge` counts the attempt before anything runs, so a run that is stopped still used it.
After the sealed run on the change, a `CouldNotRun` whose run ended for a cause in `verdict.ATTEMPT_GIVEN_BACK_CAUSES` gives it back: the record is put again, under its lock, with one attempt fewer than it holds then, and the open result has `attempt` `GivenBack` and the attempts used and left after it.
The certificate is the same as for a counted run; it holds no count.
The rule is that a run spends an attempt whenever the change could have steered how it ended by what a sealed test gave it, since the attempt limit is what bounds how often a change learns from the sealed tests.
Under `split` and `container`, the only runners a vault target may name:

| Run cause | Attempt | Why |
|---|---|---|
| `JudgeSideNotIsolated` | given back | The run ends before anything of it runs. |
| `WorkspaceUnusable` | given back | A copy of the workspace failed, made before any code of the change runs, or under `split` from a folder no process of the run can write. A change whose files cannot be copied gets runs that judge nothing, and learns nothing from them. |
| `SubjectDidNotStart`, as `CouldNotRun` | given back | A subject's program did not start or did not answer its first request, which runs none of the change's code, and each subject's container limits keep an earlier one from causing it. |
| `SubjectDidNotStart`, as `TimedOut` | spent | The change decides how long its tests take, so it can bring the run's limit to a subject that is starting. |
| `WireBroken`, `CallbacksBeyondLimit` | spent | The change exits, writes on the wire or holds callbacks open, and can do it only for some of what a test gives it. |
| `TestFilePathRefused` | spent | Under `container`, a link the change adds on a sealed file's path refuses it, which would tell the change where the sealed files are. |
| `RunnerFailed` (`RunnerFault`) | spent | Under `container` the change's code runs in the judge's process and can end it. |
| `CollectionFailedOnChange`, `CollectionTimeLimit`, `TestSkippedOnChange`, `TestsTimeLimit` | spent | The change's doing. |
| `WorkspaceChangedDuringRun` | spent | Under `split` and `container` neither the change's code nor a sealed test can write the judge's copies, but under `--runner local` the change's code can, and the judge does not tell the runners apart. |
| a run stopped at `auditor_stop_seconds` or at the workflow's limit | spent | The change decides how long its code takes, and the open result stays `RunStarted`. |

A change that brings about a cause that gives the attempt back gets runs that judged nothing, as `AgreedShapeMissing` gives (decision 214), and each costs the vault a job's minutes.
Under `--runner local`, and the split runner's local transport, the change's code runs as the judge's user on the host where the sealed files are, so the attempt limit is no bound there, and the table above does not hold.

`job-start --task ID --ticket FILE --repo NAME --base-workspace DIR --vault DIR --public-key FILE --out FILE --cap-usd N [--replies FILE] [--limit N] [--shape FILE] [--settings FILE]` runs `read_ticket` with at most `--limit` questions asked (3 by default) and puts the read as the task's record.
`--shape` is the coding agent's proposed shape, the JSON list of The agreed shape, below; a file that cannot be read is a wrong argument, and a text that is not the form is the fault `NotTheForm`.
`--settings` is `job-seal`'s settings file: the shape is checked against the modules under `.`, `src` and the `import_paths` of the repo's entry (`jobs.import_roots`), and a file without the repo is a wrong argument.

| `StartState` | Open result besides `state`, `task` and `spend_usd` |
|---|---|
| `ReadyForAnswers` | `questions` (`questions_for_a_person`: each `id`, `kind`, `topic` and `choices`, each `id` and `text`; the Shape question last when the proposal is `Offered`), `requirements` (each `sentence`, the ticket's own words, and `kind`; decision 206, C4: the requirements are open, the tests are sealed), `over_the_limit` (each `kind` and `topic` of a question the limit left unasked, which gets no test; empty when every question was asked; review of 2026-12-12, A9), `shape_state` (a `shape.ShapeState`) and `shape_faults` (each `name`, `fault`, a `shape.ShapeFaultKind`, and `detail`; empty unless `HasFaults`). |
| `NotAuditable` | `auditable` and `outside_documents`. |
| `StepFailed` | `step`, `step_state` and `detail` of the first step that did not end `Done`, since no test exists yet: Prepare, Requirements, a reading or the matching (The two steps). |
| `TaskAlreadyStarted` | Nothing: the vault holds a record for the task, and no call was made. |
| `TaskAlreadyInTheLog` | Nothing: the log names a suite of the task, and no call was made. |
| `VaultLogBroken` | `chain_state`: the log does not chain, and no call was made. |
| `VaultUnusable` | Nothing: a file or folder of the vault cannot be read or written. |

`job-seal --task ID --answers FILE --base-workspace DIR --vault DIR --public-key FILE --private-key-env NAME --at TIME --out FILE --cap-usd N [--runner container|split|local] [--image TAG --settings FILE] [--replies FILE | [--foundry-file FILE] [--model NAME] [--effort LEVEL]] [--timeout SECONDS] [--seal-runs N]` takes the record, parses the answers file with `personanswers.parse`, runs `write_from` with the runner of the repo the read names, chooses the rules to prove, and seals a sealable suite with a fresh canary of 32 random bytes; the record is then put as `Sealed` with 0 attempts.
The writer is told the code runs `Apart` (`testwriter.SPLIT_RULE`) under `--runner split` only.
`--timeout` is 600 seconds by default and `--seal-runs` 2, and at least 2.
The sealed suite's answers are one `{"topic", "choice"}` per settled question: the choice's text, or the person's words.

The rules to prove (issue #352, section 5) are chosen by `jobs.rules_to_prove` once the suite is sealable and holds no fault of `verdict.seal_faults`, with one call held to `jobs.RULES_SCHEMA`.
It offers the requirements the writer was given, by their names `R1`, `R2` and on, and every top-level function of the read's Python files in the base workspace that `prove.prove_rule` would try (`prove.signature_in_scope`: annotated with the types of What can be tried, and no `global` or `nonlocal`).
It also offers each function of the agreed shape (issue #537), New or Changed, by its name and agreed signature alone, since its code does not exist yet: every entry of the kind function whose signature `inputs.signature_of` accepts, read as `def <name><signature>: pass`.
What a signature cannot show, `global` or `nonlocal`, is checked by the judge on the change's code.
A function of the base code the agreed shape names is offered by its agreed signature only.
Without an agreed shape nothing more is offered.
A function's module is named as Python imports it, under the deepest of the roots of `jobs.import_roots` that holds its file (`prove.module_name`), the roots the `names` check at the seal reads: with the import path `server/src`, the file `server/src/blamingo_server/github.py` is `blamingo_server.github` (issue #459, `tests/test_proofs_under_import_paths.py`).
A file no root holds, or whose name has a part that is not an identifier, offers nothing.
`job-judge` reads the rule's module through the same roots, and its proofs' subject gets each root below the workspace's top on its import path, so the comparison runs the function by that name and follows the code's own imports.
With nothing on either side, or a replies file without `rules`, no call is made.
A rule whose behaviour or function was not offered is dropped, and so is a second rule of one behaviour.
The rules kept are sealed in the suite as `vault.RuleToProve`, each with the requirement's sentence, the function's dotted module and name, and `chosen_from` (a `vault.ChosenFrom`: `BaseCode` or `AgreedShape`); in the suite's blob a rule has the key `chosen_from` only for `AgreedShape`, so suites sealed before keep their hash.
A rule to prove adds to the sealed tests and never replaces them, so the suite is sealed in every `jobs.RulesState`: `Chosen` (possibly none), `NotAsked`, `CapReached` (the call met `--cap-usd`), `ReplyUnusable` and `ModelFailed` (the call could not be made: the request failed, or the replies file's `rules` list has no text left).

| `SealJobState` | Open result besides `state`, `task` and `spend_usd` |
|---|---|
| `Sealed` | `suite_sha256`, `answered_by`, `behaviours` (each `name`, `basis` and `text`: the requirements as the ticket's sentences and the settled answers, never a test), `unanswered` (each `id` and `topic` of a question answered `no_answer`), `rules_state` (a `jobs.RulesState`) and `rules_to_prove` (each `behaviour` and `function`, `<dotted module>.<name>`, of a rule sealed, and `chosen_from`, `AgreedShape`, for a rule about a function of the agreed shape; its sentence is the requirement's and already open), `shape_state` (a `shape.AgreedShapeState`), `agreed_shape` (the agreed entries, empty unless `Agreed`), `shape_reason` (the person's own words on the Shape question when they answered it in words, and the empty text otherwise), `shape_detail` (one sentence to the coding agent of what became of its proposal and whether the judge checks a shape, with `shape_reason` in quotes when it is not empty) and `shape_faults` (as the start gave them). The Shape question is never a behaviour and never in `unanswered`. |
| `Refused` | `fault_kinds`: the distinct kinds of fault of every attempt, sorted, by name only (a `testwriter.Fault`, a `suitechecks.SuiteFaultKind`, `ReplyUnreadable`, or the `runner.RunCause` of a suite pytest could not run). |
| `ChecksCouldNotBeMade`, `NothingToTest`, `AlreadyHoldsOnTheBase` | Nothing. |
| `StepFailed` | `step` and `step_state`, without the detail. |
| `WouldLeak` | Nothing. |
| `AnswersRefused` | `refusal` (a `RefusalKind`) and `detail`. |
| `TaskNotStarted`, `TaskAlreadySealed`, `TaskNotReadyForAnswers`, `TaskCannotBeRead`, `KeysDoNotMatch`, `TaskAlreadyInTheLog`, `VaultUnusable` | Nothing. |
| `VaultLogBroken` | `chain_state`. |

Only `Sealed` changes the vault.
`KeysDoNotMatch`, `VaultLogBroken` and `TaskAlreadyInTheLog` are told before any model call.
A repo with no entry in `--settings` is a wrong argument once the record is read, before anything is written.

`job-judge --task ID --workspace DIR --base-workspace DIR --repo NAME --base COMMIT --head COMMIT --change FILE --agent NAME --model NAME --vault DIR --private-key-env NAME --signing-key-env NAME --max-attempts N --at TIME --out FILE [--runner container|split|local] [--image TAG --settings FILE] [--timeout SECONDS] [--max-edits N] [--budget-seconds N] [--edit-workers N] [--cap-usd N] [--lean-image NAME@sha256:DIGEST] [--replies FILE | [--foundry-file FILE] [--proof-model NAME] [--effort LEVEL]]` takes the record, opens the suite, copies both workspaces into private folders, puts the record with one more attempt before anything runs (so a run that is stopped still used its attempt), decides with `verdict.decide`, on `Passed` runs `alterations.run_edits` against the private copy of the base workspace, and then proves the suite's rules.
`--max-attempts` is at least 1, `--timeout` 600 seconds by default, `--max-edits` 200 by default and not below 0, and `--cap-usd` 0 by default.

The judge's time (issue #467, `jobs.JudgeBudget`):

| Part | Bound |
|---|---|
| The sealed run on the change | `--timeout`, so the verdict always comes. |
| Each deliberate edit's run | `jobs.edit_timeout`: 3 times the sealed run on the change plus 30 seconds, never more than `--timeout`; an edit so stopped is `TimedOut`, never `Noticed`. |
| The edits | `--edit-workers` at once (1 by default), never more than the machine's processors; none starts after `--budget-seconds` from the judge's start, less 600 seconds kept for the proofs when the suite has rules to prove. Their end by the budget is `edits_state` `TimeBudgetReached`. |
| The proofs | No rule starts after `--budget-seconds`; the proofs then end `TimeBudgetReached`. A rule already started runs to its end. |

Without `--budget-seconds` there is no budget. A budget that ends is never a verdict: the verdict, its state and the exit status stand.
The judge prints one line per phase to standard error, each starting `judge: `: the sealed run on the change (its verdict, the number of tests, the seconds), the edits (found, not reached, to run, workers, their time; one line every 20 edits; how they ended), and the proofs (their state, the rules tried, the seconds).
A judge that ends `WorkspaceChangedDuringRun` also prints, for each private copy that differs, only the kinds of difference (`judge: the copy of the change differs after the run: a file was added, a file was changed`) or the error that kept it from being read (`it could not be read (EACCES, errno 13)`).
Those lines hold states, counts and seconds, never a test's name or text and never a key, so they may stand in the job's log.
`job-seal` prints the same kind of line for each of its phases, each starting `seal: `: `write_from`'s lines (each attempt's writer, the checks that run no code, each run on the base workspace, all the checks at the seal), the rules call (`rules to prove: Chosen, 1 rules, 6.3 s`) when it is made, the sealing, and the job in all (`Sealed, 212.4 s in all`).
`replay-cases` prints them for each case, each starting `replay: <task id>: `, with the read, the sealed tests on each tree and the edits.
The seconds are in no open result, record or report, so the golden set (`golden/`), which compares those and not standard error, is not changed by them.
The open result is written whole beside its place and then renamed, so a job stopped while it writes leaves the file as it was.
The certificate is a bound certificate, as `certify --repo` issues it, of the suite, the change file's SHA-256, the task id as the ticket id, the agent, the model, the answers of the sealed suite, the verdict and its cause, the proof records, `--at`, the repo, the two commits, `tree_sha256` of the private copy of the workspace and the record of the edits, signed with the signing key; `verify` checks it with that key's public key.

The proofs (`jobs.prove_rules`, issue #352, section 5) run after the deliberate edits and before the copies' hashes are checked again.
After a `Passed` verdict, each rule of the suite, in its order, runs `prove.prove_rule` with the real Lean (`prove.find_lean`) on the change's version of its function in the private copy, with the transport of the job's runner for every run of the change's function and of the model's predicate: `docker_transport` of `--image` with the repo's `python` and `environment` for `split` and `container`, `local_transport()` for `local`.
Every process the proofs start (a subject, the predicate, Lean) gets only the variables of `runner.PLAIN_VARIABLES`, and Lean also `ELAN_HOME` and `LEAN_BACKTRACE=0`; a container gets no variable of the host, only the repo's `environment`, and Lean's only `LEAN_BACKTRACE=0`.

Under `split` and `container` every Lean process on text of a model, `lean` and `lean --run`, runs in a container of its own (`lean_container.ContainedLean`, issue #636), since the processes above the auditor hold the job's keys in their environments and any process of the job's user could read them.
The container is of `--lean-image`, an image named by digest that the vault names in its `vault.toml` (`vault-repo/README.md`, The image Lean runs in), pulled when docker does not have it; never of `--image`, which is built from the base's lock files, which a change merged unread may have chosen, while Lean runs on its container's dynamic loader and C library (review A19). With no `--lean-image` the proofs end `LeanNotIsolated`, and a name that is not by digest is a wrong input. It has no network, its own process view, no capability and no way to gain a privilege, the job's user (never root), at most 512 processes and 8 GB, nothing it can write, and of the host's files only the one Lean file and the folder of the host's Lean (`lean --print-prefix`), both read only.
Both keep their host paths, because Lean's messages name the file and reach the model's next prompt: the outputs are those of Lean on the host.
A container was chosen over the namespaces of `judge_namespaces.py` by measurement on a Linux VM: a Lean call takes 0.49 s in a container, 0.28 s in namespaces and 0.26 s on the host (medians of 15), and the 23 calls of PR #461's R2 took 70 s in place of 62; but the namespaces leave every host file outside the home and `/run` readable, cap no memory, and start each call as root.
Before the first rule tried, `lean --version` must print in a container what it prints on the host; when it does not, or a later container does not start (`docker run` ends 125, 126 or 127), the proofs end `LeanNotIsolated` and Lean is never run on the host instead.
A Lean stopped at its time limit has its container removed.
Before a rule is tried, its function is read from the private copy through `prove.read_function`, which refuses a file outside the workspace, and given a `jobs.FunctionState`; a rule `AgreedShape` is first read here, since its code did not exist at the seal.

| `jobs.FunctionState` | Meaning |
|---|---|
| `Tried` | The function is in the change's code and within What can be tried; `prove.prove_rule` ran on it. |
| `NotInTheChange` | The change's code has no such top-level function. |
| `OutsideTheWorkspace` | Its module, or one it reads, is a file outside the workspace. |
| `NotAsAgreed` | A rule `AgreedShape` whose function the suite's agreed shape does not give, or that `shape.check_change` finds not met. The judge ends `AgreedShapeMissing` before any run when the change lacks the agreed shape, so this is met only by a rule naming a function the shape does not give. |
| `NotSimple` | The change's function is outside What can be tried: a type it refuses, or `global` or `nonlocal`, which a signature could not show at the seal. |

Every state but `Tried` gives the rule the level `BehaviourTested` with no model call, and is never a verdict.
The model is, with `--replies FILE`, a JSON object of `translate`, `state`, `prove` and `predicate` to lists of texts, as `prove --replies` takes, with no spend, and a prompt whose step has no text left is a call that could not be made, not a wrong input, since the attempt is counted by then; a prompt that names no step is a fault of the auditor's own prompts and raises `RuntimeError`, not a wrong input; otherwise Claude on Foundry, `--proof-model` (`claude-opus-5-5` by default) at `--effort`, priced as `replay-cases` prices it, in a ledger of its own capped at `--cap-usd`.
The key file is read only when the first prompt is asked and the cap is not yet reached, so a judge with nothing to prove never reads it.
A cap reached is never a verdict: the verdict, its state and the exit status stand.
Each rule tried gives one proof record of the certificate: the theorem `blamingo_rule`, the SHA-256 of the attempt's Lean file, `lean_check` `Accepted` when a proof was found, `CheckerMissing` when Lean could not be run, and `Rejected` otherwise, the rule's sentence, its level and its strength, and the key `chosen_from`, `AgreedShape`, for a rule about a function of the agreed shape (a record without it is about a function of the base code, as every record was before #537).
`lean_check` is what Lean concluded about the proof about the translation, and the level what that says of the change: a proof Lean accepts about a translation that differs from the change's function is `lean_check` `Accepted` at a level below `Proved`.

A rule that did not hold (review of 2026-12-12, A16): when a rule's property check is `Broke`, the change's real function gave, on generated inputs, an answer the rule's predicate rejects.
That is evidence, not proof, that the change breaks a rule of the ticket, since the predicate is a model's reading of the sentence, so the verdict and its state stay the sealed tests' own.
The open result's `rules_on_inputs` (a `jobs.RulesOnInputs`) is then `RuleDidNotHold`, and `NoneDidNotHold` otherwise, also when no rule was tried; a translation that differs from the code (`Differs`) is not such evidence.
`rules_not_held` lists each such rule: `behaviour`, `rule` (the sentence), `function`, and `inputs`, the first inputs it was rejected on (each `arguments` and `answer`, as `answer_fields` gives it), generated from the change's code and never a sealed test's.
The certificate's record of the rule has `"on_inputs": "DidNotHold"`, and the server posts the check named Blamingo `action_required` for it (`server/README.md`).
The rule's `detail` says a person must look, with no input.
The translation and the proof of a rule may each ask the model three times, the statement once (What a proof is, above), and no try after a step's first starts once `--budget-seconds` has ended.

The open result has each rule's step states and tries only, never a text of the model or Lean's output, since a translation holds the change's code and Lean's output may quote it (issue #544).
Those go, when at least one rule was tried, into the private record of the proofs, `proofs/<task id>/<attempt>.json` (`sealedvault.put_proofs`, encrypted to the vault's public key), put after the proofs and before the certificate, and named in the open result's `proofs_record`.
It is `vault.canonical_json` of:

| Key | Value |
|---|---|
| `task`, `attempt`, `head_commit` | The task, the attempt's number as counted, and `--head`. |
| `lean_version` | The first line of `lean --version` of the Lean the proofs ran. |
| `proofs_state` | The `jobs.ProofsState`. |
| `proofs` | Each rule tried, in the suite's order: `behaviour`, `rule` (the sentence), `function`, `function_state`, `level`; `translation` and `statement`, each `state`, `detail` and `tries` (each `text`, the model's reply, and `detail`, Lean's output or the auditor's reason); `search`, `state` and `tries` (each `text`, the proof, and `detail`, Lean's output); `comparison` (`state`, `inputs_compared`, `detail`, `differences`, each `arguments`, `real` and `translation`); `property_check` (`state`, `predicate`, `inputs_checked`, `detail`, `broken`, each `arguments` and `answer`); `strength` (`state`, `refused`, `counted`, `dropped`, `not_tried`); `lean_file` and `lean_file_sha256`, which is the certificate's `file_sha256` of that rule. |

The vault's admin reads them with `proof-records --vault DIR --task ID --private-key-env NAME`, the variable holding the vault's private key, on a clone of `vault-data`: `Read` with `records`, in the order of the attempts, or `NoRecord` or `WrongKeyOrDamaged`, each with `task`.
Its output holds the change's code, so it is never posted where a coding agent reads.

| `jobs.ProofsState` | What was tried |
|---|---|
| `NoRuleToProve` | Nothing: the suite holds no rule to prove, and no call was made. |
| `VerdictNotPassed` | Nothing: the verdict is not `Passed`, and no call was made. |
| `ProvingNotGiven` | Nothing: the caller of `judge_job` gave nothing to prove with. The command always gives it. |
| `LeanMissing` | Nothing: no Lean program was found, and no call was made. Also when `lean --version`, read before the first rule that is tried, cannot be run; the rules before it keep their levels. |
| `LeanNotIsolated` | Under `split` and `container`, Lean could not run in a container: there is no docker, the image is missing, or Lean does not run on it. Nothing, with no call made, when found before the first rule tried; a container that does not start later leaves out the rule being tried and those after it. The progress line on standard error says why. The verdict, its state, the exit status and the signed certificate stand. |
| `Tried` | Every rule, each to its level. |
| `CapReached` | The rules before the call that met `--cap-usd`, each to its level; the rest have none. |
| `ModelFailed` | The rules before a call whose reply was cut off or empty, or that could not be made (the key file cannot be read, the request failed, or the replies file has no text left for the step), each to its level; the rest have none. The verdict, its state, the exit status and the signed certificate stand. |
| `TimeBudgetReached` | The rules started before the judge's `--budget-seconds` ended, each to its level; the rest have none. The verdict stands. |

| `JudgeState` | Open result besides `state`, `task`, `head_commit` (the `--head` given, in every state) and `spend_usd` |
|---|---|
| `Passed`, `Failed`, `CouldNotRun`, `TimedOut` | `verdict`, `cause` (the verdict's `VerdictCause`, which the certificate binds; issue #472), `feedback` (`verdict.feedback`: the behaviours that failed, nothing of the tests), `failed_behaviours`, `edits_state`, `edits_run` (the edits `Noticed` or `Unnoticed`), `edits_not_run` (the edits `NotRun`, past the limit or the budget), `edits_not_reached` (the edits `NotReached`, in files the sealed run never opened), `edits_timed_out` (the edits `TimedOut` at their own limit), `unnoticed_edits` (each `path`, `scope_kind`, `scope`, `first_line`, `last_line` and `kind`, about the change's own code), `attempts_used`, `attempts_left`, `attempt` (`GivenBack`, only on a `CouldNotRun` whose attempt the judge gave back, see "A fault of the setup gives the attempt back" above), `certificate`, `proofs` (each rule tried: `behaviour`, `function` (`<dotted module>.<name>`), `chosen_from` (`AgreedShape`, only for a rule about a function of the agreed shape, so a rule proved on a function the change added says so), `function_state` (a `jobs.FunctionState`), `level`, a `prove.Level`, `detail`, one sentence that names the level and the function and holds nothing of a test and no input, `steps`, each step's state by name (`translation`, `statement`, `search`, `comparison`, `property_check` and `strength`), and `tries`, how many times `translation`, `statement` and `proof` asked the model (issue #544); empty when no rule was tried), `proofs_state` (a `jobs.ProofsState`), `rules_on_inputs` and `rules_not_held` (A rule that did not hold, below), `proofs_record` (a `jobs.ProofsRecordState`: `Kept`, `NothingTried` or `VaultUnusable`), `proofs_spend_usd` (what the proofs' calls cost in US dollars) and `skipped_behaviours` (the behaviour of each sealed test that was skipped; the verdict is never `Passed` while one was); under `--runner split` only, `judge_side` (a `split_runner.JudgeSide`; Where the judge runs, under The split runner). |
| `FeedbackWithheld` | The same without `feedback`, `failed_behaviours` and `skipped_behaviours`. |
| `AgreedShapeMissing` | `shape_missing` (each `name`, `difference`, a `shape.DifferenceKind`: `Missing`, `KindDiffers` or `SignatureDiffers`, and `detail`, one sentence of what differs), `attempts_used` and `attempts_left` as they were: the suite holds an agreed shape the change does not have, found by `shape.check_change` before the attempt is counted, so no sealed test ran, no attempt was counted and there is no certificate. |
| `NoAttemptLeft` | `attempts_used` and `attempts_left` (0): nothing ran. |
| `SuiteCannotBeOpened` | `open_failure` (an `OpenFailure`). |
| `WorkspaceChangedDuringRun` | `attempts_used` and `attempts_left`, and no certificate: a private copy no longer had its hash after the run, or could no longer be read to be hashed. |
| `TaskNotStarted`, `TaskNotSealed`, `TaskCannotBeRead`, `SuiteOfAnotherTask`, `VaultUnusable` | Nothing. `TaskCannotBeRead` is also a `Sealed` record whose authentication does not hold, and `SuiteOfAnotherTask` a suite sealed for another ticket id; neither counts an attempt. |

### The explain job

`job-explain --task ID --workspace DIR --repo NAME --head COMMIT --judged DIR --vault DIR --private-key-env NAME --explain-key FILE --explained FILE --out FILE [--runner container|split|local] [--image TAG --settings FILE] [--timeout SECONDS]` (issue #626) shows the vault's admin, and nobody else, why a sealed verdict is what it is.
It opens the task's suite and runs it once on a private copy of the workspace with the runner, limits and isolation of `job-judge`; it makes no model call, counts no attempt and writes nothing in the vault folder.

| What | Where |
|---|---|
| The explanation: the verdict and the counts of this run, the verdicts of the judge runs of this head, and for each test that is not `Passed` the behaviour it checks, its source, what the file's tests share, its outcome and its output; the sealed files whole when no test ran to an outcome; and the end of the run's output | `--explained`, in the form of the vault's files (`sealedvault.encrypt`), to the X25519 public key of `--explain-key`. Plain text, filled up with new lines to a whole number of 512 KiB, so its size tells only that number. |
| `state`, `task`, `head_commit` and `spend_usd` (0) | Open: printed, and in `--out`. |

Each test's own output is there under `--runner split`; under the other runners only the end of the whole run's output is.
A line of a test, of the change or of an output starts with `    | `, and a character a terminal could act on is written as its code (`explain.plain`), so none can act on the reader's terminal or pass for a line of the explanation; `open-explanation` does the same again, since anyone who holds the public key can make such a file.

| `ExplainState` | Meaning |
|---|---|
| `Explained` | The file is written. Exit status 0; whether the tests passed is not said. |
| `NoExplainKey`, `ExplainKeyUnusable` | `--explain-key` does not exist, or is not an X25519 public key that can be encrypted to. Nothing was run. |
| `HeadNotJudged` | No `judge-*.json` of the folder `--judged`, the task's open results, has this task, this `head_commit` and a `verdict`. Nothing was run, so the job tells nothing that the limit on attempts guards. |
| `TaskNotStarted`, `TaskNotSealed`, `TaskCannotBeRead`, `SuiteCannotBeOpened`, `SuiteOfAnotherTask`, `VaultUnusable` | As of `job-judge`. Nothing was run. |
| `ExplainBroke` | An error inside the job, or an explanation that could not be written; its traceback, which may quote a test, is the encrypted file. |

While the tests run, the process's standard output and standard error go nowhere (`explain.nothing_printed`), and stay so if an error ends the process, so the job's log never holds anything of the run.

`open-explanation --file FILE --key FILE [--out FILE]` opens the file on the admin's own machine, with a PKCS8 PEM private key that has a passphrase, which it asks for on the terminal and reads from nowhere else.
A key with no passphrase is refused (`KeyHasNoPassphrase`), since a coding agent on the same machine could use it alone; the other `OpenState`s are `KeyUnusable`, `NoTerminal`, `PassphraseWrong` and `NotForThisKeyOrDamaged`, each with `detail`, one sentence.
It prints the text and then `{"state": "Opened"}`, or writes the text to `--out`, a new file only its owner can read.
A passphrase does not keep out a program that already watches the terminal or changes this command.

### The agreed shape

Decision 214 and #352 section 7; every rule is in the docstring of [`src/blamingo_auditor/shape.py`](src/blamingo_auditor/shape.py).
The coding agent proposes, at `job-start --shape FILE`, a JSON list of at most 20 entries, each exactly:

```
{"name": "<module>.<qualified name>", "kind": "function" | "method" | "class",
 "signature": "<the def line's parameters and return annotation>", "change": "New" | "Changed"}
```

A name is ASCII, matches `^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$`, has at most 200 characters, and is looked up among the modules listed from the tree, never turned into a path.
A class's signature is its own `__init__`'s; for a plain `@dataclass`, the `__init__` it writes from its fields; `()` for a class with no base, keyword, decorator, `__init__` or `__new__`; any other class's signature cannot be read by script.
A tree has a name by the last statement that binds it in its module (or class body), inside `if`, `try`, `with`, `for`, `while` and `match` blocks too: a def or class gives the kind and signature, and an import, an assignment or any other binding gives a name that exists and whose signature cannot be read.
An empty list means the change adds or changes no outside name (`NothingProposed`).
The 20000-byte limit on the JSON text (`ShapeTooLong`) is checked by the vault's scripts, the server and the connector, not here.

| Step | What runs | Result |
|---|---|---|
| `job-start` | `shape.parse_proposal`, then `shape.check_proposal` against the base workspace, by script with no model. | `shape_state`: `NotGiven`, `NothingProposed`, `HasFaults` or `Offered`. `shape_faults` of the kinds `NotTheForm`, `TooManyEntries`, `NameGivenTwice`, `SignatureTooLong`, `SignatureDoesNotParse`, `ChangedNotAtBase`, `NewAlreadyAtBase` (the base binds the name by any statement, an import or an assignment too), `NotTheNamingHabit` (the habit of each kind measured from the outside names of the files the read names; snake_case functions and methods and CapWords classes by default). `Offered` adds one question of kind `Shape`, each entry beside its nearest name in the same module (`difflib` ratio of the qualified names), with the choices `Agree` and `No answer`. |
| `job-seal` | The Shape question is answered like any other (`personanswers.parse`). Only `Agree` agrees. | An agreed shape is given to the writer, who must call each agreed name with its agreed signature and use no other name the change adds, is taken as named by the `names` check, and is sealed in the suite's `agreed_shape`. A test that fails on the base only at a New name the ticket does not name is not counted as failing there (`FailsOnlyAtNewNames`, issue #506). A shape not agreed (`No answer`, `no_answer`, or the person's own words, which never agree) is sealed in the suite's `shape_not_agreed` with the person's words as its `reason`, and the open result tells the coding agent so in `shape_reason` and `shape_detail` (issue #606). |
| `job-judge` | `shape.check_change` of the suite's agreed shape on the workspace, by `ast`, before the attempt is counted; a suite with no agreed shape, a declined one included, is checked for none. | A name missing (`Missing`), of another kind (`KindDiffers`), with a signature not equal (`SignatureDiffers`: parameter names, kinds, defaults present or not, annotations and return annotation as `ast.unparse` writes them), or whose signature cannot be read (`SignatureNotReadable`: bound last by another statement, as `transfer = _anything`, or a class whose body does not show it) is `AgreedShapeMissing`. |
| `replay-cases` | `shape.proposal_from_change` of the base and gold trees (outside names the merged change adds, or whose signature it changes; only names whose signature the gold tree shows), checked as at `job-start`. | The stand-in agrees to a proposal with no fault and the writer is held to it. Every tree but the base one is checked against it, and the result is the tree's `shape` (`Has` or `Lacks`), beside a verdict that always comes from the sealed tests: the engine's attempts never saw a shape, so lacking one is not their fault (#403). |

#### A shape the person does not agree to (issue #606)

In round 2 the person declined the proposed shape with a reason, and after the seal the answer was nowhere: not a behaviour, not in `unanswered`, not in the sealed suite, and the connector did not pass `shape_state` on, so the coding agent was never told.

| Part | Rule | Why |
|---|---|---|
| What is agreed | Nothing: the writer is held to no shape, the checks at the seal take no New name as named, and the judge checks no shape, so `AgreedShapeMissing` cannot be given. | A declined proposal is a shape nobody agreed. The person's words are free text that no script can turn into names and signatures, and holding the change to the proposal, or to its opposite, would hold it to something the person did not say. |
| The reason | Not a behaviour, and given to no writer. | It is about the outside shape, which only an agreed shape fixes; a test written from it would require names nobody agreed. What the change must do is in its behaviours. |
| The record | The suite's `shape_not_agreed` keeps the proposal and the reason, inside the suite's hash, which the certificate binds. The certificate's own `answers` are the read's answers only. | The record shows what was proposed and refused, and why, as the person wrote it. |
| The coding agent | `shape_state` `NotAgreed`, `shape_reason` and `shape_detail` at `Sealed`, which the connector passes on with `agreed_shape`. | The agent proposed the shape and is the one who must act on the reason. |

## Known issues

- **Under the split runner, what a call from the change's own thread still cannot do (issue #611).**
  More than `proxy.MAX_OPEN_CALLBACKS` such calls open at once end the test as `CallbacksBeyondLimit`, could not judge, so a right change that calls back from that many threads at once, such as a worker pool, is not judged though one process would serve it; a wrong change can use it to turn a `Failed` into could not judge, which still blocks the merge, never into a pass.
  A sealed test's function that the change calls from its own thread as the test ends and that is still inside one blocking call, such as a long sleep, 6 seconds later (`proxy.CALLBACK_END_GRACE_S` and `proxy.CALLBACK_STOP_S`) makes the judge run no later test, `CallbacksBeyondLimit`, could not judge; one process would let it run on into the next test.
  The judge's requests made outside any callback, from the test's main thread or from threads the sealed test starts itself, are served one at a time on the subject's main thread, so a sealed test whose own threads call the change at once does not make the change's code run at once.
  An object of the test, such as a fake with a `post_comment` method, still cannot cross to the subject; only a function does (`testwriter.SPLIT_RULE`).
- **Under the split runner a sealed test's `pkg.sub`, by attribute inside a test, fails when only collection imported `pkg.sub`.**
  Each test's subject is fresh, and Python's attribute access does not import, so the test passes in one process only because the collection's imports stay there; a name taken at collection (`from pkg import sub`, `sub.inner`) is imported again as Python's from-import does (The split runner).

- **A sealed test cannot call the private helper whose rules are proved (issue #537).**
  `testwriter.behaviour_faults` refuses any test that names a name starting with an underscore (`PrivateName`), also one the agreed shape gives, so a helper such as build 5's `_retry_after_seconds` is checked by the sealed tests only through the public code that calls it, while its rules are proved on the helper itself.
  Whether an agreed private name may be tested directly is a decision for Arunjay, since the judge already ends `AgreedShapeMissing` for a change without it.
- **No judge run with a real model has ended `Proved` on a rule about a function of the agreed shape (issue #537).**
  On PR #461 a real model chose such a rule at the seal and Lean accepted its proof; the level stopped below `Proved` at a limit of the strength check fixed since (#550), and the same replies run again at $0 end `Proved` (`experiments/lean-check-461-2026-12-08`).
- **`AlreadyHoldsOnTheBase` rests on what the tests show, not on the ticket (issue #506).**
  A ticket whose behaviour can only be reached through a new helper it does not name ("add a helper that parses durations", with the shape naming `parse_duration`) has every test of new behaviour fail only at that name, so it ends `AlreadyHoldsOnTheBase` though nothing of it exists; no replay case is such a ticket.
  A name counts as the ticket's when the last part is a whole word of the ticket or an answer, so a common word (tox 4327's `TomlLoader.to`) is never the shape's alone.
  A failure is read from the last 4,000 characters of pytest's output (`runner.DETAIL_CHARS`), and a test whose traceback is not there counts as failing for behaviour, so a long output can still seal a suite whose tests fail only at the name; on the replays the whole output gives the same endings.
  Only a missing New name is read: a test that fails only because a Changed name's new signature is not there yet (`TypeError: f() got an unexpected keyword argument`) still counts as failing for behaviour.
- **The outline leaves out a module whose file is a link, or that lies under a linked folder, without naming it.**
  `ticketread.outline` never follows a link, so nothing outside the workspace reaches a prompt (issue #464), but its docstring's "nothing is left out in silence" is not true of links: such a module is neither listed nor named as not read, and `sources` and `prepare` do not see it.
  Naming it would change the outline of a repo that has such links, so it is left for an issue of its own.
- **The deliberate edits of a real change are many and each is slow (issue #467).**
  On this repo, PR #461 (head `5146df9`, base `30dbf67`) gives 284 edits, 134 of them in test files, now left out, and 134 of the other 150 in files the sealed run never opened, now `NotReached` (2026-12-08 on a Linux VM; the 16 left, all in `server/src/blamingo_server/github.py`, ran 4 at a time); each edit's run of a 15-test sealed suite takes about 100 seconds under the split runner, most of it the tests' own waits.
  A change whose reached edits do not fit ends its edits `TimeBudgetReached`: an `Unnoticed` edit among those not run is not found.
  `NotReached` rests on the sealed run on the unedited change: a run whose path depends on chance or the clock could open a file in an edited run that it did not open then, and a change that reads a file's size or time without opening it is not seen; the checks at the seal refuse a suite whose outcomes change between runs, which narrows the first.
  Edits run up to 4 at a time in the vault, never more than the machine's processors (GitHub gives a private repo's `ubuntu-24.04` runner 2), so a run can be slower than the sealed run on the change was alone; a run that goes past its edit's limit is `TimedOut`, never `Noticed`, but a sealed test that measures time and fails from the load still makes an edit `Noticed` that one at a time could be `Unnoticed`.
  The verdict is never touched by this, since it comes from the sealed run on the change, which runs alone.
  Planning the edits parses and compiles the whole edited file once per edit, before any budget is checked, so a file of many nested branches takes long: a function with an `if`/`elif` chain of 1,500 arms took about a minute on a Linux VM before its walk passed Python's recursion limit and the file went to `not_edited` (issue #670).
- **A repo that ships a sourceless `.pyc` in its base can no longer be sealed (decision 215, #476).**
  Every runner copy leaves out `*.pyc`, so a module that exists only compiled fails to import on the base as on the change, and the checks at the seal cannot run a suite that needs it.
- **A judge stopped by `timeout` leaves the split runner's judge process and its containers running until the CI machine ends.**
  The pytest process of `SplitRunner` and the subjects are started in sessions of their own, so the TERM that stops the auditor's group does not reach them; they write only in temporary folders and read-only copies, never in `vault-data`.
- **In the replay, the agreed shape holds every attempt to the merged change's whole outside shape.**
  On the real trees of `tox-dev__tox-4377` (2026-12-03, no model call), `proposal_from_change` reads `create_session_view` Changed (its fourth parameter `work_dir`) and `repair_staging_path` New, with no fault; the gold and planted trees have that shape, and the engine's `attempt-1` lacks `repair_staging_path`, so its `shape` is `Lacks` and a sealed test that imports that name fails on it.
  A coding agent that proposes its own shape would not have that fault; the replay stands in for the agent with the team's change.
  So in the replay a sealed test that calls an agreed name an old attempt lacks fails on that attempt for the name alone; the attempt's `shape` column says so, and a reader of its pytest output tells such a failure from one of behaviour.
  Only the writer's prompt holds it to the agreed shape; no check at the seal reads whether the tests call each agreed name with its agreed signature, and whether a real writer does so is not measured.
  The shape is read from statements, never by running code: a decorator that wraps a def is not followed, a name set through `globals()`, `setattr` or a module `__getattr__` is not seen, a `from m import *` binds no name read, and `job-judge` reads the workspace's own files, not an installed package.
  Of two branches that both bind a name (`if`/`else`, `try`/`except`), only the later one in the file is read.
  A class whose signature its body does not show (a base class, a NamedTuple, an Enum, an attrs class) is left out of the replay's proposal, so the writer may not use it; a coding agent that proposes one and writes it that way gets `SignatureNotReadable` at the judge and must give it its own `__init__`.
- **The Stated-only attempts table may count too few attempts as failing only at the shape.**
  A record keeps whether every sealed failure of an attempt's whole run is at the shape (`shape_failures`), not which test's traceback ends where.
  So an attempt whose whole run is `FailedElsewhere` because of an Answered test, and whose Stated failures are all at the shape, is counted in its row of `attempts_stated_only` as a plain `Failed`; its `lacking_shape` shows it, and a reader of its pytest output tells.
- **`job-start` accepts a proposed name that is not an outside name.**
  A name starting with an underscore, or one in a test module such as `conftest.pytest_collection_modifyitems` or `tests.helpers.x`, gets no fault, so a person who agrees to it has the writer told to call a private helper or a conftest hook.
  `proposal_from_change` never proposes such a name.
  #352 lists no fault for it; a reviewer suggested adding one (`NotAnOutsideName`) to the contract.
- **A function and a method can have the same dotted name, and the kind decides how the name is split.**
  `bank.Account.withdraw` proposed as a `function` is looked up in the module `bank.Account`, so a New function named after an existing method passes with "no neighbour, as its module is not in the code yet", which shows the person something misleading.
  At the judge the kind is checked, so it lets nothing through there.
- **The 20000-byte limit on the shape's JSON text (`ShapeTooLong`) is not checked here.**
  #352 gives it to the vault's `start.sh`, the server and the connector; on 2026-12-03 `vault-repo/` on `main` did not check it yet, and `job-start` reads a `--shape` file of any size.
- **The deliberate edits count an edit that only makes a sealed test skip as `Noticed`.**
  `alterations.run_one_edit` counts every verdict but `Passed` as noticed, and a skip makes the verdict `CouldNotRun`; such an edit could not merge unread, but no test detected it.
- **A proof record of a rule that was not tried, or whose statement Lean refused, has `lean_check` `Rejected`.**
  The certificate's `LeanCheck` has no value for "no proof was checked", so such a record reads as a proof Lean rejected; its level, `BehaviourTested` or `PropertyTested`, says how far the rule was checked.
- **Where real model calls have been made.**
  `experiments/auditor-first-calls-2026-11` (issue #328, 2026-11-22): `claude-opus-5-5` on Foundry read one tox ticket twice, then ten tickets of tox and sentry-python.
  `write_tests_with_claims`, with its reply held to a schema as a list of files (`testwriter.listed_files_call`, `FILES_SCHEMA`), wrote the tests of five tickets, and they were run in the tasks' own images.
  The steps of `prove.py` have run with a real model three times, inside `job-judge` on the made-up sample of Verify step 9 (2026-12-03, one rule, $0.140888 in all): twice `Proved`, once `PropertyTested`.
  `replay-cases` has made real calls in these folders, summed from the `spend` of every call in their `calls.jsonl`: `experiments/auditor-replay-30-2026-11` (the first two pilots of #342, 49 calls, $6.05), `experiments/auditor-replay-30` (pilots 3 and 4 and the replay, 289 calls, $35.89; `check-417`, 29 calls, $3.36; `check-436`, 55 calls, $6.04; a dry check at $0, 23 calls), `experiments/auditor-replay-2` (252 calls, $37.93), `experiments/auditor-fixes-rerun-2026-12-08` (83 calls, $13.25) and `experiments/auditor-fixes-rerun-2-2026-12-08` (19 calls, $2.94): 799 calls, $105.47 in all.
  `job-start`, `job-seal` and `job-judge` have made real calls in the vault repo's CI on real tasks since build 4 (`experiments/build4-proof-in-ci-2026-12-03`, `experiments/build5-2026-12-08`, `experiments/round2-2026-12-09`).
- **The split runner cannot run a model's tests for a repo like tox.**
  A package under `src/` is found only when the repo's settings name its folder in `import_paths` (issue #438), and a test that needs the repo's own pytest fixtures or a folder both sides can read cannot work across the two processes.
  The pilot of issue #328 ran its tests with `ContainerRunner`, beside the code.
- **Two runs of the split runner at once share this machine on the tests' side unless the judge has namespaces of its own (issue #570).**
  Through any transport the sealed tests run in a judge's pytest on this machine.
  Under `JudgeSide.OwnNamespaces` (a Linux VM, GitHub's runner) each run's judge has its own folders any user may write in (`/tmp`, `/var/tmp`, `/dev/shm` and the rest of `COVERED_FOLDERS`), IPC, `HOME` and loopback (Where the judge runs, under Contracts), so the judge's deliberate edits and the seal's runs on the base go at once with no false catch and no `Unsteady` from a fixed path, port or key there.
  What such a run still shares is listed there: it reads the same workspace and files of the host as the others, read only, and writes only its own folders.
  Under `JudgeSide.SharedHost` the edits and the seal's runs go one at a time.
- **The split runner under `docker_transport` judges nothing on a machine without sudo without a password.**
  Every run there is `CouldNotRun` `JudgeSideNotIsolated` (Where the judge runs): on the shared host a sealed test could read a job's keys from the job's other processes and leave processes behind it.
  The vault runs on GitHub's runner and a Linux VM, which give the namespaces; a laptop without such sudo can still use `local_transport` or `--runner container`.
- **A judge under `local_transport` shares the host.**
  It sees every process of its user, and a process a sealed test starts can outlive the run by leaving its process tree; the subject runs the change's code as the user on this machine anyway, so this transport is for sample repos and the auditor's own tests only.
  `OwnNamespaces` needs `sudo` without a password: each run starts one root process for well under a second (Where the judge runs).
- **A sealed test under the split runner can still reach the sockets and devices any user may write outside `/run`.**
  Under `OwnNamespaces` it writes nothing outside its run's own folders and sees neither the user's home nor `/run` (issue #583), but a read-only mount does not stop a connection to a socket any user may write, and on a Linux VM none lies outside `/run`; another machine may have one.
  Under `SharedHost` (`local_transport` only) a sealed test can write any file of its user, as the change's code can.
  The writer is told never to listen on a port on the tests' side (`testwriter.SPLIT_RULE`); nothing checks it, and the golden set's replay part does not run the split runner.
- **The commands `prove`, `proof-status` and `certify` read a proof's module from the workspace's top only.**
  Only the jobs name and read a module through the import roots (issue #459); those commands, and the stored proofs `certify` reads, take `RepoFunction`'s default root `.`, so a function under `src/` is not found there by its import name.
- **What a model seals is mostly wrong about what the team wanted.**
  On five tickets (`experiments/auditor-first-calls-2026-11`) the team's merged change failed 56 of 103 tests a model wrote, 52 of them tests of an assumption, and two independent AI readers (`claude-opus-5-5` sessions, not people) found 6 of those to be broken tests; the pilot did not pass its conditions.
  A second round under decision 209, tried in the pilot's script and not built here, brought that to 11 of 28, of which 8 are one broken suite; it did not pass either.
  A third round on five new tickets, with the checks at the seal as a gate, brought it to none of 28, and two AI readers found 10 and 17 of those tests would also pass a wrong change; it did not pass either.
  A fourth round under decision 210 (a test rests on a sentence copied from the ticket), in the pilot's script, gave none of 23, and the teams' own tests for the same tickets were judged by the same questions as a control.
  `pipeline.write_suite` builds that pipeline into the package with the faults the pilot's readers found closed, and has not run on a real ticket.
- **Under `--runner container` or `local`, `job-judge` runs the sealed tests beside the change's code, so a change can forge a pass and read the tests.**
  Under both a change's `conftest.py` runs in the pytest process that holds the sealed tests; `sample/forged_pass.sh` shows such a `conftest.py` turning a failure into `Passed` under `LocalRunner`.
  Under `--runner split`, which the vault's CI passes, the same change is `Failed` (`tests/test_split_jobs.py`), but the split runner cannot yet run a repo like tox (above), and the change's code still runs in containers on the machine that holds the job's keys, so a container escape reaches them.
- **Under a job's `--runner local` the judged code can still read every file the job's user can.**
  Pytest's process gets only the plain variables of the job's environment (`runner.Inherits.OnlyPlainVariables`, `runner.PLAIN_VARIABLES`), so a job's keys and a CI job's tokens are not in it.
  That closes the plain way and not every way: code that runs as the same user can read the job's own environment from `/proc/<the job's pid>/environ` on Linux, and so the keys.
  A key or a model's key kept in a file of that user, the vault folder's encrypted files and the open results are within reach too.
  Only the container and split runners keep the judged code from all of these, since they mount none of them, and a job that judges code it does not trust must use one, the split runner since it also keeps the change's code out of the process that holds the tests.
- **Who answered is not authenticated.**
  `answered_by` is any text that is not empty, and whoever can start `job-seal` supplies the answers.
  Likewise the ticket, the repo and the base workspace are what the caller of `job-start` gives, and nothing ties them to an issue or a commit.
- **`--max-attempts` is given on each call of `job-judge`.**
  A CI configuration that raises it gives a task more attempts; the cap is not sealed with the task.
- **The jobs' count of attempts can be set back by putting an older record file back.**
  A Sealed record is authenticated with a key only the vault's private key gives (`jobs.py`), so one made with the public key alone is refused, but a copy of the same task's record from before an attempt, for example from the vault repo's git history, still reads as sound.
- **No job signs or checks the vault's head.**
  The spec gives `job-seal` no signing key, so the log is not signed, and whoever can write the vault folder can also rewrite the log; `job-judge` does not check that the suite is the only one the log holds for the task.
  The log does refuse a second seal of a task id, and a record put with the public key alone is refused (above), so a suite sealed by a holder of the public key alone ends the real `job-seal` in `TaskAlreadyInTheLog`, which is visible, and is never judged.
- **A record of a waiting task is not authenticated.**
  `job-start` holds only the public key, so a holder of the public key can put a waiting record with a read of their own, which `TicketRead.fault` accepts when it is one `read_ticket` could give; that gives nothing beyond running `job-start` with that ticket, which the same person can do.
- **A task whose suite was sealed and whose record then could not be put is stuck.**
  The log names it, so `job-seal` and `job-start` end `TaskAlreadyInTheLog`, and with no Sealed record `job-judge` ends `TaskNotStarted` or `TaskNotSealed`; it is a named state, never a second seal, and only a person can repair it.
- **The jobs' locks hold only between processes that share one vault folder on one machine.**
  Two CI runs of the vault repo each have their own checkout, so the CI must run the jobs of one task one at a time, for example with a concurrency group per task, and refuse a push that is not a fast-forward.
- **The writer is told that a person's answer was settled by "the people of the change".**
  `testwriter.writer_answers` words every settled answer as the stand-in's, so the `behaviours` of `job-seal` read "The people of the change settled it" or "chose this answer" for a person's answer too.
  The frozen `tests/test_two_steps.py` requires a person's answers to give the same texts as the stand-in's with the same quotes, so the wording cannot name who answered.
- **A shape the person declines cannot be proposed again within the task.**
  The coding agent is told the reason at `Sealed` (issue #606), and the judge then checks no shape; a new proposal needs a new task.
- **The `literals` check sees only texts written out in the test file.**
  It cannot see a value a test computes (`"*" * 4`), a number, or a text a helper function returns or asserts on, and it does not read the base code, so an expected text the base code already prints and the file does not hold is refused, and the writer must give it as an input or in a guard.
  A `msg` given by position to an `assert...` call is read as expected, and a text the ticket describes in words is allowed only when it is a run of one counted character.
  An assumption whose topic holds no quoted literal of 4 characters or more cannot be found by script at all.
- **The `literals` check reads a comparison by its place, not by what the test proves.**
  An operand of `==` or `in` is expected unless the comparison is under `not` or in a comprehension's condition; a text a test only uses to pick or search is read as expected anywhere else.
- **The `absences` check sees the form of an assertion, not how much it says (issue #523).**
  A test whose only outcome is weak, such as `assert result is not None`, `assert out != old` or `assert code == 0` after catching every exception, holds, so a change that crashes or does the opposite can still pass it.
  An assertion inside a fixture or a helper of another file is not seen, so a test whose every assertion is there is refused; no stored suite is such a test.
  Whether a sentence states an absence is read from words, so a sentence that holds `no` or a denying `not` anywhere, even in the people's quote about another point, lets every absence through; the word list was checked only against the 87 stored suites of the replays, their pilots and the fixes rerun.
- **The `calls` check sees a command line, not a call of a function, and not what a test asserts of it (issue #530).**
  A failing call is found only as a command of a console script the base workspace declares, in a sentence that names a failure by one of a few words, so a ticket that shows a failing call of a function, or a command of a program another package installs, asks nothing.
  A test of new behaviour that makes the call refuses nothing, however weakly it asserts; and one that has some of the call's words and a word it computes, such as a fixture's path or `str(out_lock)` of a name assigned outside the test, lets a guard-only call through.
  A guard that runs the command through a fixture is not seen, so such a suite is not refused.
  A `setup.py` whose `console_scripts` list is not written out as a list of texts declares no program.
- **No script checks which sentence a test truly supports.**
  `claims` checks that each test names an R or a Q the writer was given, and `literals` finds an assumption only through a quoted literal of its topic, so a test of an assumption that names R1 and holds no such literal seals (issue #417); the rules of `REQUIREMENT_RULES` in the writer's prompt are the only guard there.
- **No script checks which case a test applies its sentence to (issue #431).**
  After PR #428, tox 4048's suite (`experiments/auditor-replay-30/check-417/out/tox-dev__tox-4048/case.json`) seals with three tests that name R1 or R2, a subjectless sentence the issue says of the `{ replace = "posargs", ... }` table, and give the code the `"{posargs}"` string form instead; the merged change fails them.
  `literals` passes them: the assumption's literal `{posargs}` is in the allowed text, because Q1's quote, a maintainer's comment, says "The three `{posargs}` string rows are real".
  A check of the texts a test of new behaviour gives the code (its string literals outside every place that expects or forbids a text, through names bound once) was measured on 2026-12-03, with no model call, on the 33 suites recorded in `experiments/auditor-replay-30/out/` (30) and `check-417/out/` (3), 122 tests of new behaviour.
  A word is a run of non-space characters of at least 4, with quotes, commas, brackets and `=` stripped from its ends, compared without case.
  The only tests it is right to refuse are the 5 that apply R1 or R2 to the string form (2 in the 30-ticket suite, 3 in the rewrite).

  | A text the test gives the code is allowed when | Tests refused | Suites refused | Of the 5 tests, caught | Suites refused that it is wrong to refuse on this ground |
  |---|---|---|---|---|
  | Each word is in the ticket, an answer or the base code's files | 34 | 16 | 0 | 16: 15 others, and the rewrite of 4048 only for `src}` in a test of Q1 |
  | The whole text is in the ticket, an answer or the base code's files | 54 | 21 | 5 | 19 |
  | Each word is in the ticket or an answer | 67 | 24 | 3 | 22 |
  | Each word is in the ticket or the one answer the test names | 69 | 24 | 5 | 22 |
  | As the last, counting only words the base code's files hold | 48 | 20 | 5 | 18 |

  - With the base code allowed, `{posargs}` is allowed: tox's own files hold it, so no form of the check that allows the base code can catch this case.
  - Every form that catches the 5 also refuses most good suites, for what a test makes up to give the code: a secret (`s3cr3t-token`), a path (`../../outside`), a variable surely unset (`nope_trail_tox_4183_x`), a number in another spelling (`8388608`), or a word of the repo the ticket has no need to name (`utf-8`, `tox.toml`, `python_version`).
    They include 4332 of the rewrite, which the merged change passes in full; the 30-ticket suites of 4332 and 4388, whose failures `reading-unpassed.md` puts on an expected wording and on the setup, are refused only for texts they rightly give the code (`[testenv:.pkg]`, `python_version`, `A=C:\bin\\`).
  - Nor does the shape of the suite single it out: a requirement named by both a guard and a test of new behaviour, the sign that the ticket's own case already held, is seen on 25 of the 30 suites of the replay and on all 3 of the rewrite.
  - So no such check was built.
    What would be needed instead: the step `Requirements` records, for each requirement, the ticket's quote of the case it is said of (for 4048's R1, the `{ replace = "posargs", ... }` table), and a check at the seal, by script or one model call, that each test of new behaviour naming it gives the code that case.
    Its rate of refusing good suites is unmeasured, since it needs model calls to record the cases.
  - Issue #497 (conan 20208, a folder instead of the ticket's `path/to/conanfile.py` call) and #511 (zarr-python 4402, `Group.keys()` on a `MemoryStore` instead of `list_dir` over HTTP) are the same fault, and one more form was measured on 2026-12-08 with no model call on the 50 final suites the two replays checked at the seal: every code name an answer writes in backticks (an identifier with `_`, a dotted name or a call) is reached by a test that names that answer.
    It catches neither 20208 (its answer names no code name the folder test misses) nor 4402 as stored, and refuses 7 other suites for names a test need not or may not call: private helpers (`_apply_user_attributes_to_telemetry`, `_pool_lock`), an environment variable (`REQUESTS_CA_BUNDLE`), and functions the tests reach without naming them (`load_graph_requires`, `capture_event`, `default_timestamp_parser`).
    So no check was built for #497 either; the writer is given the case rule as steps (see The questions), whose effect on the writer is unmeasured.
- **No script checks a guard against the assumptions (issue #507).**
  Whether a guard asserts the opposite of an assumption needs both which case the guard's call is and what the assumption's choice says of it, which are meanings, not texts.
  Measured on 2026-12-08 with no model call on the 50 final suites of the two replays (113 guards): a guard whose code holds a code token of an assumption's topic (a `name=value`, an identifier with `_`, a dotted name or a quoted literal) that no answer holds finds 26 guard and assumption pairs on 10 suites; one of them, zarr-python 4288's `fill_value=None`, is the guard that contradicts its assumption, and the rest share a name such as `check_in_id`, `set_env` or `config_version`, on assumptions that keep today's behaviour as often as they change it (the second replay's readings name only 4288 for such a guard).
  Only the `name=value` form alone finds 4288 and nothing else here, from one sample, and it would equally refuse a guard that agrees with an assumption of that form.
  So the seal checks nothing here; the writer is shown the assumptions with the rule, whose effect on the writer is unmeasured, and showing them could also lead a writer to test one under an answer's name, which the `literals` check finds only through a quoted literal.
- **A point nobody settled is kept from the tests only by the writer's rule and a quoted literal (review of 2026-12-12, A9).**
  `UNSETTLED_RULE` tells the writer to test no question nobody settled, as `ASSUMPTIONS_RULE` does for an assumption, and its effect on the writer is unmeasured: no model call has been made with it.
  The `literals` check finds a test of such a point only through a quoted literal of a `ReadingsDiffer` topic that neither the ticket nor an answer holds.
  A `ReadingsDiffer` topic is listed with its quoted texts cut, so two points that differ only in a quoted text, such as "What `transfer(0)` returns" and "What `transfer(None)` returns", read the same in the list, as two assumptions can; `ANSWER_WINS_RULE` then lets an answer about one of them win.
- **A requirement that holds a choice's quote and more is left to the choice, also once the choice is settled (review of 2026-12-12, A23).**
  With the bullet "Reject a negative amount with an error. The error may be a ValueError or a TypeError." listed as one requirement and its second sentence as the choice, the writer gets only the settled Q, and the first sentence is in no R, not in `withheld` and not in the requirements the seal checks.
  The frozen `tests/test_fixes_v041.py` (issue #339, fix 1, "the requirement holds the quote") requires exactly this, for a line whose other sentence, "Either is fine.", is about the choice itself and would contradict the settled answer if given as an R; no script tells such a sentence from one about something else.
  No stored record has such a requirement: of 13 overlaps in all 94 `case.json` files, 12 equal the quote and 1 is inside it.
- **A failed reading or matching ends the task, with no second try (review of 2026-12-12, A8).**
  `job-start` ends `StepFailed`, which the vault's run shows red and the server ends the task on, and the person starts a new task.
  Over every stored record under `experiments/` this happened once: tox 4345's matching was refused in pilot 2 ("readers are in two positions of one group"); 0 of 273 readings failed.
- **The review of the requirements checks that a quote is the people's words, not that it changes the requirement.**
  A requirement the stand-in wrongly finds `Dropped` gets no test.
  A case replayed without `stand_in_requirements` records no `RequirementChanges` step and an empty `requirement_changes`, the same as a record written before issue #419.
- **`probes/test_probe_sealrules.py` has two helpers, `tests_of` and `test_source`, that plain `pytest` collects as tests**, and they error with "fixture 'files' not found"; `unittest`, the runner of Verify, does not collect them.
  The file is a reviewer's, which an implementer may not edit.
- **The log names each task id and the time of its seal in plain text**, and the record names are the task ids, so whoever can read the vault folder can tell which tasks have a suite and when it was sealed.
- **`alterations` edits no `except` clause.**
  A change that only widens the exceptions a clause catches gives `NothingToEdit` (seen on one of four changes in the pilot's third round).
- **A test that crashes in its set-up counts as failing before the change.**
  `suitechecks` asks only that a test of new behaviour does not pass on the code as it is, so a suite whose tests all crash before reaching the repo's code holds that check (seen on one of four suites in the pilot's second round).
  For a suite written from requirements, `NoGuardInFile` asks for a guard in every test file and the prompt asks that it share the file's set-up, but nothing checks that it does.
- **The matching by meaning can split what it should join.**
  On the first ticket two points were put in different positions that read as the same choice in other words.
  Nothing measures how often.
- **A proof holds for the translation, and the translation is checked against the real function only on the generated inputs.**
  A translation that agrees on every boundary and random input and differs elsewhere still reaches Proved.
  Purity is checked by calling each input twice and by refusing `global` and `nonlocal`, so a function that changes its answers only after many calls, or that writes state without changing its answers, is not caught.
  What a translation may hold is checked on its text with `prove.FORBIDDEN_IN_LEAN`, a list of the Lean commands and attributes that run code while Lean checks a file or change what a later statement means; a command added to Lean later is not on it.
  Whether the statement says what the rule's sentence says is not checked, only that it is a theorem whose type names the translated function and that its proof is refused on at least one alteration of that function.
- **A predicate is checked to say something, not to say the rule.**
  `PropertyTested` needs a predicate that accepts one answer and rejects another, so one that always returns True or False stops at `BehaviourTested`.
  A predicate that rejects only an absurd altered answer, such as a value beyond 2**64, and accepts the answers that break the rule still reaches `PropertyTested`, and a predicate that reads the rule wrongly can end `Broke` on a change that keeps it, which then needs a person (`RuleDidNotHold`).
- **A theorem's strength is measured on a small set of alterations, and a proof can be written to be refused on them.**
  A real theorem can be refused on none of the alterations and is then reported lower than it deserves.
  A statement that says nothing can be refused on an alteration that breaks its proof for another reason.
  Checked by hand on 2026-11-22: the statement `fee amount = fee amount` with the proof `rfl` is `SaysNothing` and stops at `PropertyTested`, and the same statement with one unused step in its proof, `have h : fee 0 = 2 := by decide` before `rfl`, is `SaysSomething` (refused on 5 of 10) and reaches `Proved`.
  So `SaysSomething` shows that the proof depends on the function's definition, not that the statement does.
  An alteration is dropped when a bound name of the statement is spelled like a definition of the translation, which only lowers the counts.
- **An entry of `proofs.json` without a strength keeps its level.**
  That is the form of version 0.2, and the file is not signed.
  Checked by hand on 2026-11-22: an entry edited to `Proved` with its `strength` removed shows `Proved` on `proof-status` and on the certificate, with the strength `NotMeasured` and the origin `StoredBeforeThisCheck`.
  A reader must not take `Proved` with that origin as measured.
- **A Lean file given to `certify --proof` has no rule and no strength.**
  Its record has `lean_check` `Accepted` for any file Lean accepts, such as `theorem t : True := trivial`.
- **The proofs shown are of prepared Lean texts, on made-up functions of a few lines.**
  `sample/proof.sh`, `sample/checks.sh` and the tests of #317 and #327 prove rules about functions such as a cap, a shipping fee and a transfer fee, with Lean texts written by hand.
  Whether a model can translate a real function, and how often a proof is found, is not measured.
- **Only the three readings use the provider's prompt cache and go to the provider together (issue #543).**
  They are the only calls asked more than once in a row with one prompt, and the only place where caching changes no byte the model is given: the marker sits on the one text block the prompt already is.
  On every call `replay-cases` recorded (`experiments/`, 799 calls, $105.47; the pilot scripts of `experiments/auditor-first-calls-2026-11` add 191 calls, $24.70) the second and third readings' input was $19.92, and caching them costs a write premium of $2.62 on the first, so it saves about $17.30 (16%); $0.19 a case at the mean reading prompt of 28,179 tokens.
  The writer's rewrite shares 90 to 99% of the first writing prompt (median 97%, 32 rewrites in 88 cases), but the shared part ends where the refusal text starts, so caching it needs the prompt split into two text blocks at that point, which keeps every byte but may change how the text is cut into tokens at the split; and the premium on every first writing call ($5.47 on the records) is about what all 32 rewrites would save ($7.61), and only when a rewrite starts within 5 minutes of the first call, which no record times.
  So the writer is not marked; both are for Arunjay.
  The requirements call could go with the readings, but the readings are asked only when its reply is used, so sending them together would pay for three readings on a ticket whose requirements are refused; the rules call of `job-seal` is likewise asked only for a sealable suite.
- **The cache hits and the time saved are shown at $0 only (issue #543).**
  The request shape is tested against a fake endpoint through the real SDK (`tests/test_foundry.py`), and both Anthropic's and Microsoft's documents list prompt caching for Claude on Foundry, but no paid call has yet shown `cache_read_input_tokens` on the second and third readings, nor how much sooner `job-start` ends.
- **`--call-store` keeps the model's texts in plain files, and trusts the deployment name.**
  The files hold the prompts and replies, so the ticket and the repo's code; it is for replays of public repos and never for a vault's task. A Foundry deployment that is changed to another model under the same name still gets the kept replies.
- **A request that fails after the model produced tokens is not counted in the spend.**
  The ledger records a call only from the usage of a full response, so a stream that drops mid-reply, or a request the provider ends with an error, adds nothing to `spend_usd`, `proofs_spend_usd` or the cap, though Foundry may bill it.
  So `spend_usd` can be below what the job cost, and a job can go past `--cap-usd` by the requests that failed this way.
- **`prove.compare` has a time limit for each call of the real function and none for all of them.**
  With the default of 1,000 inputs, each called twice, a function that is slow on every call keeps `prove` running for a long time.
- **`proofs.json` is not sealed.**
  It is not in the log's chain and is not signed, so an edit to it does not show, and `recheck` runs Lean on whatever file it holds.
  `certify` takes each rule's level from it.
- **The certificate's `repo`, `base_commit` and `head_commit` are what the caller says.**
  Nothing checks that the folder tested is the tree of the head commit; only `workspace_sha256` is worked out by the auditor.
  `tree_sha256` does not hash file modes.
- **A change can make `LocalRunner` report `Passed`.**
  The change's code and its `conftest.py` run in the same pytest process as the sealed tests (Verify, step 3), and the same code can read the sealed test files during the run.
  `LocalRunner` is for sample repos only.
- **Under `local_transport()` a change written to attack the auditor can still reach the judge.**
  The subject runs as the same user, so it can read the sealed tests from the judge's temporary folder or the vault, and it can write any file of that user and act on the judge's process, for example by writing a module of the auditor's Python that the judge imports later.
  The judge closes the way through its own folder only: it runs the sealed sources it read before any subject started.
  A sealed test that reads a non-Python file of its own folder at run time reads what is on disk then.
  A change that finds the private copy `certify --repo` tests, rewrites it and puts it back before the run ends is not caught either.
  `decide --runner split`, `certify`, `replay` and `prove` use `local_transport()`.
- **`docker_transport` runs the subject as the host's user, not as the `user` of the repo's settings.**
  A repo whose code needs to run as another user inside its image cannot be judged under `--runner split` yet.
  The docker command gets only the plain variables, so a docker reached through `DOCKER_HOST` is not found.
- **Lean's container keeps the host from a model's text, and the limits of that are these (issue #636).**
  Only the jobs' `--runner split` and `container` use it: `job-judge --runner local`, `prove`, `proof-status` and `certify` run Lean on the machine as its user, and no vault job calls them.
  Lean can still read every file of `--lean-image`, which holds no key, and it shares the host's kernel, as every container does.
  It needs an image with a C library Lean runs on (glibc 2.17 or later): on another, such as Alpine's, the proofs end `LeanNotIsolated`.
  Lean gets up to 5 seconds past its time limit (`START_ALLOWANCE_S`), so that the container's start never turns a proof that fitted into `TimedOut`, and a Lean process that holds over 8 GB is killed, which it was not before.
  `prove.FORBIDDEN_IN_LEAN` misses `include_str "<path>"`, which puts a file's text into the translation while Lean checks it: before the container, Lean's refusal then quoted the file, and that text went into the model's next prompt.
- **The check that the code that runs is the def that was read asks the subject, which runs the change's code.**
  A change written to lie to that check, for example by putting back a code object with the same name, file and first line, is not caught.
- **Only on Linux are a subject's leftover processes killed.**
  The judge adopts them as a child subreaper and finds them in `/proc`; elsewhere a process started in a session of its own outlives the run.
- **One subject per test costs a Python start, a copy of the workspace and the change's imports for every test.**
  Nothing is shared between tests, on purpose, and the cost on a real repo is not measured.
- **A sealed test cannot do through proxies everything it can do in one process.**
  Checked by hand on 2026-11-21, each of these passed under `LocalRunner` and failed under `SplitRunner` for a change that does what the test asks:
  `is` between two results that are one object in the subject;
  a class of the test that derives from a class of the change;
  `capsys` on what the change prints;
  an edit the change makes to a list, dict or set it kept, after the call that passed it has returned;
  awaiting a coroutine of the change;
  `int()` of an object of the change;
  `del` of an attribute;
  comparing a `collections.deque` or a `bytearray` the change returns with one the test builds itself, since a value outside plain data and the standard library values of The wire has no plain value.
  An object of the change can be used only inside a test, and outside one only names can be fetched.
  An exception class of the change derives in the judge from the mirrors of its bases, except a base made while the files are collected that is found neither by a name the test fetched nor by its qualified name, such as a class defined inside a function: a test that names that base inside a test then does not catch its subclass fetched at collection.
  `write_tests` and `behaviour_faults` know none of this, so a suite can seal with a test that a change which does what the ticket asks fails under the split runner.
  A server, socket, thread or file a test makes on its own side cannot be reached by the code either, since a subject of `docker_transport` has no network and sees only its copy; `testwriter.SPLIT_RULE` tells the writer so under `--runner split` (issues #451 and #459), and a suite that breaks the rule anyway fails its guards on the base code and is refused as `GuardDoesNotPass`.
  A test cannot remove from the subject's environment a variable the judge's never had, such as one only the repo settings give a container, and `os.putenv` and `os.unsetenv`, which leave `os.environ` as it was, are not carried (review A15).
  A test that changes its working folder is refused as `ChangesWorkingFolder` by `write_tests_for_requirements` under `CodeRuns.Apart` only; the developer command `seal` does not refuse it.
- **A workspace module named like one the judge imports makes the run `CouldNotRun`.**
  A sealed test's `import statistics` with a `statistics.py` at the workspace's top could mean either module.
  Giving the workspace's would let a change replace any module a sealed test relies on: checked by hand on 2026-11-21, under `LocalRunner`, where the workspace's module wins, a change that added a `statistics.py` passed a sealed test it otherwise failed.
  So the import is refused and the detail names it.
  The probe `test_a_module_of_the_repo_named_like_one_of_the_standard_library_stops_the_run_and_is_named` checks that.
  A repo whose own module has such a name cannot be audited on it until the seal records which names are the repo's.
- **The forms of version 0.1 are still written.**
  Frozen tests use them: `Certificate` and `certificate.issue`, `seal` without `--answered-by`, and `certify --answers` without `--repo`, which is taken only for a suite sealed without `--answered-by`.
  Such a certificate names no code and such a suite holds no ticket text and no answers.
- **The check of names at the seal reads the tests' source, and Python lets a test reach a name in ways no reading follows.**
  It follows imports, plain aliases, `getattr` with a string literal, names a helper of the suite binds to a module, and a string literal that is a whole dotted name such as `"bank:ledger"`, and it refuses the loaders of the standard library (`importlib`, `pkgutil`, `pydoc`, `runpy`, `zipimport`, `modulefinder`) and the three libraries that do the same work (`importlib_metadata`, `importlib_resources`, `pkg_resources`).
  It does not follow a dotted name the test computes at run time and hands to a library that resolves it, such as `mock.patch("bank" + ".ledger")`, a pickle that names a function, or code a test runs in another process.
  A string literal such as `"bank.py"` reads as the name `py` of `bank`, and is a fault unless the ticket or an answer names `py`.
- **A one-part module is named by any whole word of the same spelling (issue #492).**
  A top-level module's whole dotted name is its one part, so a new top-level module `models` or `a` is named by the word "models" or "a" anywhere in the ticket or an answer, as a name of the repo is.
  Its names are checked, so a test can only import it, not use a name the ticket does not name.
- **A name of a module the change adds is followed only where the test reaches it as a module.**
  `from bank import ledger` with a ticket that writes only the dotted `bank.ledger` takes `ledger` as a name of `bank`, so what the test reads on `ledger` is not checked; with the path `bank/ledger.py` in the ticket, or with `import bank.ledger` in any file of the suite, it is.
- **A library the repo declares is not read, and the repo's objects it hands back are not followed (issue #489).**
  A test that passes a module of the repo to a library is `CannotFollow`, and a literal dotted name it hands to one is checked, but the check cannot see the repo's objects a library returns.
  Such routes: a fixture of a pytest plugin or of the repo's `conftest.py`, an entry point that `stevedore`, `pluggy` or a library's own loader loads by its name, a library that re-exports a name of the repo, and the repo's code a client of a library reaches, as `boto3.client("ecs")` reaches moto's models under `mock_aws`.
  Attributes read on what any of them return are not checked, as for an object a function of the repo returns.
  The three loaders refused are examples, not a list of every loader.
  Any declared library with a helper that imports a name given as text, such as `werkzeug.utils.import_string`, Django's `django.utils.module_loading.import_string`, `stevedore`, or a private one such as `setuptools._importlib`, can load a name the test computes at run time, such as `import_string("shop." + "_new")`, and the check cannot follow it; a literal whole dotted name handed to it is still checked.
- **A library is known only by its distribution's name, so one whose import name differs is still refused.**
  Read on 2026-12-08 from the import statements of the repos' own tests in the base trees of the second replay, the imports that the check still refuses as `UnknownModule` are `yaml` (5), `dateutil` (3) and `urlparse` (1) in moto, `yaml` (4), `jwt` (2), `dateutil` (1) and `matplotlib` (1) in conan, and `cupy` (2), `pytest_examples` (1) and `package_with_entrypoint` (1) in zarr-python, against 707 of `boto3`, 15 of `requests` in conan and 79 of `numpy` it now lets through.
  `PyYAML`, `python-dateutil`, `PyJWT` and `cupy-cuda12x` are declared under names that are not their import names, and a library that is installed in the image but declared nowhere the check reads, such as one a `tox.ini` or the image's build installs, is not known either.
  A `setup.py` is not read, since it is code.
  The check reads declarations, not the image, so a declared library that the image does not install is a library too; the test then fails to import on the base workspace, which `checks_something` sees.
  A name bound to a module is followed without regard to scope, so a name reused for something else in another function can give a fault that is not one; it never hides a name.
  `monkeypatch.setattr(bank, ...)` is `CannotFollow` here as well as `PatchesInternals` in `behaviour_faults`.
  `testwriter.write_tests` and `write_tests_with_claims` run none of this check, and their `PrivateName` fault does not see a private name inside a text such as `"bank:_ledger"`; the check at the seal does.
  An import root is taken after `..` is resolved, so a root such as `src/..` is read as the top of the workspace, the same as `.`.
- **`seal --base-workspace` still seals a suite made only of guards.**
  Checked by hand on 2026-11-22: two tests that each carry a `Checks` line and `Guards existing behaviour.` give `AllHeld`, and `certify` of the base workspace itself, an empty change, then signs `Passed` with the edits `NothingToEdit`.
  The checks at the seal of the pipeline refuse such a suite (`OnlyGuards`), and `seal` does not run them.
- **A test file that imports, at its top, a module the ticket creates cannot be sealed with the checks.**
  The file cannot be collected on the base workspace, so `checks_something` and `steady` are `CouldNotBeChecked` and `seal` ends `SuiteNotChecked` (checked by hand on 2026-11-22).
  Such a test must import the module inside the test function: `testwriter.REQUIREMENT_RULES` says so to the writer of a suite from requirements, and `writing_prompt` alone does not.
- **Nothing records which base workspace a check or an edit used, or whether the checks ran.**
  The vault's blob and log do not say whether a suite was sealed with `--base-workspace`, so a certificate of a suite sealed without the checks reads the same as one of a checked suite.
  The certificate holds no hash of the base workspace.
  Checked by hand on 2026-11-22: `certify` with `--base-workspace` set to the changed workspace signs `Passed` with the edits `NothingToEdit`, for a `--change` patch that adds code.
- **The deliberate edits are made in Python source only, and only as a removal or a negation.**
  A file the change adds or changes that is not a `.py` file (a compiled `.pyc`, an extension module, a zip archive, a data file) is named as not edited, and the certificate's counts say nothing of the code in it.
  A change that also edits a README or a data file has it in `not_edited` too, so a count above 0 there does not by itself show hidden code.
  The certificate signs the counts of `left_out` and `not_edited` and not the paths, which only `certify` prints.
  Checked by hand on 2026-11-22: a change that puts `transfer` in a new file `test_impl.py` and imports it from `bank.py` is certified `Passed` with `left_out` 1 and no `Unnoticed` edit, though no sealed test takes its branch for a negative amount.
  A wrong constant or operator inside an expression is not an edit that is made, so no report says whether a sealed test would notice it.
  A change that reads its own source can make every edit `Noticed`.
- **`certify --max-edits` takes 0 and negative numbers.**
  Checked by hand on 2026-11-22: with `--max-edits 0` the record has the state `Ran`, `noticed` 0, `unnoticed` 0 and every edit in `not_run`.
  A reader must read `not_run` and not only `state` and `unnoticed_edits`.
- **Every edit costs one full run of the sealed suite on a fresh copy of the workspace.**
  The cost on a real repo is not measured, and the default limit of 200 edits is not based on a run.
- **`EngineRunner` is a stub**, so nothing has run in the engine's sealed container.
- **The auditor's own error rates are not measured.**
  `replay` has run only on made-up samples, and `replay-cases` on the tickets of two replays (#342 and #458), which gives counts of the sealed verdict beside the engine's grade, not a rate of the auditor's errors, so no such rate exists.
- **`autonomy.next_state` has no caller.**
- **No script can check what a reply means, only that its words are where it says.**
  `prepare`: that a link is one the behaviour depends on, and that an alternative is one the ticket leaves to whoever builds it.
  `requirements`: that the model left out the ticket's title when it only names the fault, a description of what happens today, a step to reproduce it, background, a reason, a guess and a question (finding 32), that for a bug report with no sentence of expected result it listed, for each call or input the ticket shows failing, the one sentence that names it and its failure (#508, #497, #522), so no script finds a failing call that got no requirement, and that a sentence it calls `Example` is one; a sentence found in the ticket is accepted whatever it says.
  A sentence completed to the end of the sentence it starts (`completed_sentence`) also ends at an abbreviation such as "e.g." followed by a space, as `is_a_sentence_of` does.
  The stand-in: that the people's words it quotes settle the question as it says.
  The pipeline: that a requirement restates a choice the ticket offers; only a sentence that holds the choice's quote, or is held by it, is withheld, and that containment is of text, so it can also match inside a word.
- **A requirement or a quote that starts or ends at an abbreviation is taken as a sentence.**
  `ticketread.is_a_sentence_of` cannot tell "e.g." from the end of a sentence, so "e.g." or a text after it passes as a sentence, for a requirement, an alternative's quote and a stand-in's quote alike.
- **A run that timed out, and a suite with one check not made and another that found faults, end `ChecksCouldNotBeMade` with no rewrite.**
  `runner.RunCause` tells a suite pytest cannot collect (the writer's doing, written once more) from a place that cannot run it, under the split runner too since issue #472, but it cannot tell whose doing a time-out is.
  A broken file of the repo itself that stops collection is read as the suite's doing too, and costs one rewrite.
- **A change that breaks the wire while it is imported is `WireBroken`, the setup's doing (issue #472).**
  A change that exits, kills itself, closes its output or writes on its standard output while the collection subject imports it breaks the wire as a container killed from outside does, and the judge cannot tell these apart, so the server posts it as could not judge, which still blocks a merge.
  An import that is slow or never ends is not among them: it is `CollectionTimeLimit`, the change's.
- **A run stopped at its limit while a subject has been starting longer than a start takes is `SubjectDidNotStart` (issue #472).**
  A docker daemon that is slow for the whole run makes every start slow, the first one too, so the measure grows with it; a host made slow only after the first start, by another job, reads as the setup's even when the change's code also used the time.
- **Under the container and local runners, a change that ends pytest's process is `RunnerFault`, the setup's doing (issue #472).**
  There the change's code runs in pytest's own process, so `os._exit` at import, or a `conftest.py` the change edits to stop pytest, ends the run in a way that is not pytest's (`RunnerFailed`), as a broken image does.
  The vault judges with `--runner split`, where the change's code runs only in subjects; `container` and `local` are for the replay and the samples.
- **A case found half written is paid for again from the start.**
  A case stopped at the cap, or killed during its tree runs and edits after its suite was paid for, runs again from the start; its earlier replies stay first in `calls.jsonl`, are counted in its record and the totals as `EarlierRun`, and are never reused.
- **A line of `calls.jsonl` cut off by a kill stops every later replay of that `--out`.**
  Such a line cannot be read as a call with its spend, so `--out` is a wrong argument until a person repairs the file; its spend is never counted as 0.
- **`calls` counts lines, and a call refused at the cap is a line with no spend.**
  Each run started again while the cap is reached adds such a line, so `calls` in a record and in the totals can be above the calls paid for; `usd` is not changed by them.
- **The requirements withheld for a choice nobody settled are not in `case.json`.**
  `SuiteResult.withheld` names them for a caller in Python; the replay's record does not keep them.
- **A base tree the auditor's user cannot read still spends the case's calls.**
  An unreadable file or folder is named in the outline and left out of the sources, so the case runs, and a tree with such a file ends `ChecksCouldNotBeMade` with its attempt naming the file that cannot be copied; no state stops such a case before its calls.
- **`replay-cases` joins task ids and attempt ids to `--out` and `--trees` without a check.**
  An id such as `../x` would write outside `--out`; the engine's ids never look like this.
  The jobs refuse a task id that is not a name.
- **A ticket from the pull request's own text was written after the work by whoever did it.**
  `ticket_source` records it as `PullRequestText`, and `--with-issue` draws only cases with an issue.
- **In the replay the answers are a model's, not a person's.**
  The stand-in reads what the people of the change wrote, so an answer rests on their words but is chosen by a model.
- **A shortened outline has not met a model.**
  `ModulePaths` was measured on moto's trees at $0 only; whether `prepare` still chooses the right files from paths alone is not measured.
  The tokens of a shortened outline are estimated at the whole outline's 2.42 characters a token, not counted.
  `NearestModulePaths` ranks by the count of shared words only, with no weight for a rare word, so a module with many public names can outrank the one a ticket is about; it has run only in the tests and at $0 on moto's trees.
- **A top-level `docs`, `doc`, `tasks` or `examples` folder with no `__init__.py` is left out of the outline without being named.**
- **A part of a file over the size has not met a model (#483).**
  It was measured at $0 only, on the second replay's trees.
  A name counts as the ticket's when it equals a word of the ticket, case and `_` ignored, so a common word names a class too: on moto 10070 "cluster" names `Cluster`, whose source is shown.
  The whole files take the room first, so when they fill it a file over the size gets nothing, even the one `prepare` named first; on the second replay every first file got at least a part.
  A private helper the named function calls is not shown.
- **Only a requirement that starts a sentence and stops before its end is given whole (#509).**
  A requirement that starts inside a sentence, or holds a word the ticket does not have, still refuses the whole reply, with no second call: the frozen `probes/test_probe_replay_cases.py` and `tests/test_pipeline.py` require a reply with the piece "move a negative amount." to end the case `StepFailed` at Requirements with `ReplyRefused`, and their prepared replies hold one reply only.
  An alternative's quote of `prepare` cut before its end still refuses the whole reply: the frozen `tests/test_fixes_v041.py` (fix 6 of #339) requires `prepare` to raise `PrepareRefused` for the quote "Nobody may choose whether to round up" of "Nobody may choose whether to round up or down.", and `probes/test_probe_fixes_v041.py` for "The fee is kept. It may be 1".
  The stand-in's quotes (`standin.answers`, `standin.requirement_changes`) are checked by `is_a_sentence_of` and are not completed; no case of either replay was refused for one.
- **The rules for a bug report with no expected result, and for a reproduction link, met a model once each (#508, #497, #505).**
  In the fixes rerun (`experiments/auditor-fixes-rerun-2026-12-08/results.md`) zarr-python 4316 got a requirement, conan 20305 passed `prepare`, and conan 20208 got a requirement for one of its two failing calls (#522).
- **The rules of #521, #522 and #524 met a model once, and the limit rule's wording of #531 has not.**
  In the second fixes rerun (`experiments/auditor-fixes-rerun-2-2026-12-08/results.md` and `reading.md`), one run per case, the rules reached the writer as written; conan 20208's planted change was still missed, its failing calls tested only in guards the bug itself passes, and zarr-python 4316's excluded side was tested only far from the limit.
  On 2026-12-08, with no model call, every prompt of the 2 cases of that rerun and the 25 of the second replay was built again from their stored replies (`replay-cases --replies` with every stored reply but the writer's) on `main` and on the code of #531; on `main` both writer prompts of the rerun came out byte for byte as stored.
  Of the 208 prompts, only zarr-python 4316's writer prompt of the rerun changes, in the one line of `limit_rule`; the 22 other writer prompts, none with a limit rule, are byte for byte as on `main`.
  Whether the writer now tests a nearest excluded case needs a rerun of zarr-python 4316.
- **The pipeline runs the suite twice on the base workspace for `steady` by default**, where `seal` runs it 10 times, so a test that fails one run in ten can pass the checks of the pipeline.
- **A reply with the same key twice in one JSON object is read with the last value**, as `json.loads` does, by every parser of a model's reply.
  A person's answers, a stored read and a task's record refuse it (`pipeline.json_with_each_key_once`).
- **The plain vault of `vault.py` shows an edit and does not stop a read.**
  It is a folder, and whoever can read the folder can read the sealed tests; the developer commands `seal`, `decide`, `certify` and `replay` use it.
  The jobs use the encrypted vault instead, kept out of a coding agent's reach in the vault repo of `vault-repo/`.
- **The signed head does not show a log and a head put back together.**
  Checked by hand on 2026-11-21: an earlier `log.jsonl` with the `head.json` signed for it is `Current`.
  Only `signed_at`, compared with a time kept outside the folder, shows it, and nothing keeps one.
  Where the signing key lives is not built.
- **`Vault.check` raises on a `log.jsonl` that is not UTF-8 text or is a folder**, where `check_head` gives `LogRewritten` (checked by hand on 2026-11-21).
  `Vault.seal` and `Vault.sign_head` read the last log line with `json.loads` and no handling of an error, so a last line that is not a JSON object with `entry_sha256`, or is nested too deep, ends them with an exception and not a named state.
  `Vault.open` does the same for a blob whose content has its hash and is JSON nested too deep.
- **The `decide` command does not print `Verdict.detail`.**
  The reason a run is `CouldNotRun` is in the verdict for a caller in Python, and not in the command's output.
- **`certify` ends `Issued` whatever the proofs' Lean checks and levels, and whatever the edits.**
  A reader of a certificate must read `proofs`: a record's `level` says what holds for the code tested, and its `lean_check` only what Lean concluded about the stored file.
  The same reader must read `edits`: a verdict of `Passed` is signed with any number of `Unnoticed` edits, and no rule yet says how many may merge unread.
