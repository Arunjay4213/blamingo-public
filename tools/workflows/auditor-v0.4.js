export const meta = {
  name: 'auditor-pipeline',
  description: 'Auditor v0.4 (#337): the pipeline of decision 210 in the package and the replay over the engine cases; tests first and frozen',
  phases: [
    { title: 'Contract', model: 'opus', detail: 'one agent writes stubs and a small test set; a second reviews and freezes them by commit' },
    { title: 'Implement', model: 'opus', detail: 'three groups implement against the frozen tests; they may not touch a test' },
    { title: 'Probe', model: 'opus', detail: 'an independent reviewer per group writes hidden probe tests and hunts test-fitting' },
    { title: 'Repair', model: 'opus', detail: 'a group that fails its probes fixes the implementation, never the tests or probes' },
    { title: 'Wire', model: 'opus', detail: 'the pipeline, the replay over cases and the command line, against their own frozen tests' },
    { title: 'End to end', model: 'opus', detail: 'an independent reviewer attacks the whole through its public surface; a repair follows if it finds anything' },
    { title: 'Finish', detail: 'run everything, READMEs, final commit' },
  ],
}

// Pass {root: '<absolute path of a git worktree of this repo on the branch 337-auditor-pipeline>', base: '<sha of main it was cut from>'}.
const ROOT = args.root
const BASE = args.base
const PKG = ROOT + '/auditor'
const PILOT = ROOT + '/experiments/auditor-first-calls-2026-11'

const COMMON = `
You are working in the git worktree ${ROOT} (branch 337-auditor-pipeline, issue #337) of the Blamingo repo. Read ${ROOT}/AGENTS.md first: its code rules and writing rules bind you (explicit named states as enums and never a state hidden in None, a flag, an empty list or a special value; comments only for what code cannot say; no em dash; one sentence per line in markdown; no AI attribution in commits; simple and robust; no abstraction with one user). Then read ${PKG}/README.md, which describes the package as it stands (version 0.3 plus the first model calls, on main as ${BASE}), decisions 208, 209 and 210 at the end of ${ROOT}/docs/DECISIONS.md (the last 60 lines of a very long file; read only those), and the modules you will touch.

Blamingo is the independent auditor for AI-written code: before a coding agent starts a ticket it asks a person the questions the ticket leaves open, writes tests of behaviour, seals them where no coding agent can read or edit them, and the sealed tests decide whether a change merges unread.
Four rounds of a pilot with a real model (${PILOT}/README.md, read its sections "Fourth round" and "The four rounds" and the numbered findings 22 to 36) ended in a pipeline that lives only in experiment scripts: ${PILOT}/first_calls.py, pilot2.py and pilot3.py, with ${PILOT}/dry_run3.py as a run of it on a made-up repo. Those scripts are the reference for behaviour. This build moves that pipeline into the package, with the faults the pilot's readers found closed, and adds the replay over the engine's cases. The package must never import from the experiments folder, and the experiment scripts stay as they are.

Never touch ${ROOT}/engine, ${ROOT}/server, ${ROOT}/site, ${ROOT}/docs or ${ROOT}/experiments (reading them is fine). Do not push, do not open a pull request, do not post anywhere, make no model call and no paid call, start no docker container. The package's own tests are plain unittest, run from ${PKG} with: uv run python -m unittest discover -s tests -t . -v
Lean 4.36.0 is at ~/.elan/bin/lean; tests that need it fail with a message when it is missing and are never skipped.
The owner's process rules: tests are written first and implementation second; the test set is small (each test checks a behaviour that matters, none is filler); whoever implements may never edit a test to make it pass. The tests and probes that exist today (110 tests and 104 probes, all passing; the whole suite takes about three minutes and the probes about four) stay as they are and must keep passing; new behaviour gets new test files.
To save time: while you work, run only the test files that concern you, and run the whole suite and the probes once, before you report.`

const SPEC = `
The new surface. Every state is an enum with named members. No module reads the clock. Nothing is cut off silently: where a limit stops work, what was left out is named in the result. Every model call is a plain callable ModelCall = Callable[[str], str] passed in by the caller; a function that needs the provider to hold its reply to a JSON schema publishes that schema as a constant, as questions.READING_SCHEMA does, and still checks the reply itself. Every text a model returns is checked by script against the ticket or the repo before it is used, and the checks are named in the docstrings.

A. Reading a ticket (new file ticketread.py). Reference: pilot2.prepare, pilot2.sources_of, pilot2.notes_of, first_calls.outline_of, pilot3.requirements_of.
 - outline(workspace) gives every Python module of a workspace folder that is not a test, with its public functions and classes; sources(workspace) their text by path. Both read a folder, not a git mirror.
 - prepare(ticket, repo, outline, paths, ask) asks one call for three things and checks each: outside_documents, the links in the ticket to a document outside the repo on which the expected behaviour depends (each must be a link found in the ticket and not into the repo); alternatives, the places where the ticket itself offers more than one acceptable outcome (the quote found word for word in the ticket with white space squeezed, at least two outcomes); and files, the paths to read (a path not in the repo is named and left out, and no more than a limit are kept, the rest named). A ticket with an outside document is not auditable, a named state.
 - requirements(ticket, ask) asks one call for the ticket's requirements, each a sentence found word for word in the ticket, with a kind: Requirement, or Example for what the ticket gives only as one possible form. A sentence not in the ticket or listed twice refuses the reply. The prompt tells the model to leave out the ticket's title when it only names the fault, a description of what happens today, a step to reproduce it, background, a reason, a guess and a question (finding 32); no script can check that, and the docstring says so.
 - notes(repo, outline, sources, files, max_chars) builds the repo notes for a reading or for the writer from the chosen files up to a size, naming the files left out for size.

B. Questions (questions.py, additions only). Reference: pilot3.run_task.
 - QuestionKind: TicketOffersAChoice, Example, ReadingsDiffer. questions_for(alternatives, requirements, topics, limit) gives the questions to ask in that order and the ones over the limit, each with its kind; an Example's question offers two choices, exactly this form or any form that says the same. The points on which the readings agree, and those only some raised, are returned as assumptions that get no test (decision 210).

C. The stand-in for a person (new file standin.py; for the replay only, and its docstring says a person answers in use). Reference: first_calls.stand_in_answers after its last change.
 - answers(questions, written_by_people, ask): each question ends in one of three named states: a choice on offer, something else, or nothing; every answer that is not nothing rests on a quote found word for word in what people wrote, and records which kinds of text hold it (the engine's HumanTextKind names). Any other reply is refused.

D. The writer and the checks at the seal (testwriter.py, suitechecks.py). Reference: pilot3.WRITER_RULES, pilot3.checks_of, pilot3.unanchored_tests, pilot2.files_without_a_guard, pilot2.refusal_text.
 - A suite written from requirements is given the requirements as answers named R1, R2, ... and the settled questions as Q1, ...; write a function that builds that list, with the basis of each (Stated for R, Answered for Q).
 - The writing prompt for such a suite carries the pilot's rules: a test for every answer and for nothing else; every test names its answer and never says it checks the ticket; assert on what a user sees and not only on an exit status or on any error of a class; a guard in every test file that shares the file's set-up; a test of new behaviour fails on today's code because the behaviour is missing and not in its set-up. Keep writing_prompt, write_tests and write_tests_with_claims working as they do for today's callers and tests.
 - New faults, each its own SuiteFaultKind, found without running anything: NamesNoSentence (a test that says it checks the ticket, in a suite written from requirements); NoGuardInFile; OnlyGuards (a suite whose every test is a guard, which is issue #324's open point); TestsAnUnsettledExample (finding 33: a test holds a literal, that is a text in backticks or in quotes of at least a few characters, taken from a sentence listed as an Example whose question nobody settled).
 - check_names takes the folders modules are imported from: by default the top of the workspace, and src/ when it holds packages. Today a package kept under src/ is UnknownModule on every import.
 - refusal_text(report, output) gives what the writer is told when its suite is refused: every fault, and the end of pytest's output on the code as it is.

E. The pipeline (new file pipeline.py; wired after A to D). Reference: pilot3.run_task.
 - write_suite(...) goes from a ticket, the repo's name and the base workspace to a suite that passed the checks at the seal: prepare, requirements, three readings on the notes and their matching by meaning, the questions, the answers (from a callable the caller passes in: the stand-in in the replay, a person in use), the answers for the writer, the writer with the reply as a list of files, the checks at the seal with a Runner, and one rewrite when the writer's own checks or the checks at the seal refuse the suite. It needs one ModelCall per kind of call, passed in by name, so a caller can bind each to its schema.
 - Its result names how it ended (Sealable, SealableAfterRewrite, Refused, NotAuditable with the reason, or the step that failed and why) and carries what each step gave: the prepared ticket, the requirements, the questions with what became of each, the assumptions given no test, each attempt of the writer with its checks, the final files, and each test's basis. It seals nothing itself and writes no file.

F. The replay over the engine's cases (new file cases.py, and a command replay-cases in cli.py). Reference: pilot3.py's main, run_tests.py, the two stored_attempt_run.json files, and the contract of cases.json in ${ROOT}/engine/README.md (section "cases.json"; read only that section).
 - It reads cases.json files and takes of each case what it needs: the task id, the repo, the items of human_text (the ticket is the Issue items, and the pull request's own text when there is no issue, which is recorded), the image's tag, and the graded attempts with the engine's grade.
 - Trees are folders the caller prepared: <trees>/<task id>/base, <trees>/<task id>/gold and <trees>/<task id>/attempts/<attempt id>. A tree that is missing is a named state for that run, never an error that stops the others.
 - For each case: write_suite on base with the stand-in; for a suite that is sealable, run it with the runner on base, on gold and on every attempt tree, and run alterations.run_edits on gold. The runner is made per case from the image's tag and from settings the caller gives by repo (the interpreter's path, the user, the environment), as runner.ContainerRunner takes them.
 - The report, one JSON object: per case its states, the requirements, the questions and what became of them, the tests with basis, role and outcome on each tree, the edits, and the cost of its calls; and totals as counts with their totals, never as rates: cases by how the suite ended; tests the merged change does not pass; for the attempts, a table of the engine's grade (Passed or Failed the team's tests) against the sealed verdict (Passed, Failed, or the run's other states); edits noticed and not; and the spend. The engine's grade is not a label of right or wrong and no field calls it one.
 - A case is written to disk as soon as it ends, with every prompt and reply of its calls, so a stopped run loses nothing it paid for, and a run started again skips the cases already written.
 - The command replay-cases takes the cases files, the task ids or a count with a seed and a filter for cases with an issue, the trees folder, the output folder, the settings by repo, a cap in dollars, and the provider's settings through blamingo_auditor.foundry; with a file of prepared replies in their place it makes no call, which is how its tests and the sample run it.`

const CONTRACT_SCHEMA = {
  type: 'object',
  properties: {
    frozen_commit: { type: 'string', description: 'full sha of the commit that holds the stubs and tests' },
    test_files: { type: 'array', items: { type: 'string' }, description: 'the NEW test files only' },
    test_count: { type: 'integer', description: 'the number of NEW tests' },
    tests_fail_as_expected: { type: 'boolean', description: 'true when every new test fails or errors because of NotImplementedError and for no other reason, and every earlier test and probe still passes' },
    notes: { type: 'string' },
  },
  required: ['frozen_commit', 'test_files', 'test_count', 'tests_fail_as_expected', 'notes'],
}
const GROUP_SCHEMA = {
  type: 'object',
  properties: {
    group: { type: 'string' },
    files_changed: { type: 'array', items: { type: 'string' } },
    tests_passing: { type: 'boolean' },
    test_output_tail: { type: 'string' },
    test_objections: { type: 'array', items: { type: 'string' }, description: 'tests you believe are wrong, with the reason; you did not change them' },
    notes: { type: 'string' },
  },
  required: ['group', 'files_changed', 'tests_passing', 'test_output_tail', 'test_objections', 'notes'],
}
const PROBE_SCHEMA = {
  type: 'object',
  properties: {
    group: { type: 'string' },
    probe_files: { type: 'array', items: { type: 'string' } },
    probes_failing: { type: 'array', items: { type: 'string' }, description: 'each failing probe: its test id, the contract sentence it checks, and what happened' },
    test_fitting_found: { type: 'array', items: { type: 'string' } },
    frozen_tests_untouched: { type: 'boolean' },
    notes: { type: 'string' },
  },
  required: ['group', 'probe_files', 'probes_failing', 'test_fitting_found', 'frozen_tests_untouched', 'notes'],
}
const FINAL_SCHEMA = {
  type: 'object',
  properties: {
    commit: { type: 'string' },
    frozen_tests_untouched: { type: 'boolean' },
    tests: { type: 'string', description: 'passed of total, all test files' },
    probes: { type: 'string', description: 'passed of total, all probe files' },
    sample_output: { type: 'string', description: 'the real output of the sample script' },
    open_problems: { type: 'array', items: { type: 'string' } },
    summary: { type: 'string' },
  },
  required: ['commit', 'frozen_tests_untouched', 'tests', 'probes', 'sample_output', 'open_problems', 'summary'],
}

const GROUPS = [
  { key: 'ticketread', modules: 'ticketread.py, and questions.py for the additions of part B only', tests: 'tests/test_ticketread.py', lens: 'Above all try to get text into the result that is not in the ticket or the repo: a link that is not in the ticket or that is into the repo under another spelling; a quote that differs from the ticket by one word, by case, by a character that looks the same, or that joins two sentences far apart; a requirement listed twice with different white space; a path that leaves the workspace or names a test file; a reply of another shape, with extra keys, or nested very deep; the limit on files reached with the rest not named; an Example that gets no question; a question over the limit that is dropped without being named; an assumption that ends up among the questions.' },
  { key: 'sealrules', modules: 'testwriter.py and suitechecks.py (part D only)', tests: 'tests/test_sealrules.py', lens: 'Above all try to get a clean report for a suite that part D should refuse: a test that names no sentence through a claim line written another way; a file whose only guard is in another file, or whose guard shares nothing with the other tests; a suite of guards only; a test that holds the literal of an unsettled example split in two, in another quote style, inside an f-string or built from parts; a package under src/ that is still UnknownModule, and a module that is not in the repo that the new import roots now let through; and check that every fault the frozen tests and the 104 probes rely on is still found.' },
  { key: 'standin', modules: 'standin.py (part C)', tests: 'tests/test_standin.py', lens: 'Above all try to get an answer accepted that people did not give: a quote that is not in what they wrote, that is in the question itself, that differs by one word, or that is found only by joining two items; a choice that is not on offer; a question answered twice or not at all; an answer of nothing that carries a choice; a reply of another shape.' },
]

phase('Contract')
const draft = await agent(`${COMMON}
${SPEC}

Your job is the contract only for the new surface: stubs and tests, no implementation.
1. Add the stubs. New modules ticketread.py, standin.py, pipeline.py and cases.py get their complete public surface: enums with every member, dataclasses with every field, exceptions, schema constants, and every public function with full type hints and a docstring that states its contract in plain sentences; each body is exactly: raise NotImplementedError. For the files that exist and work (questions.py, testwriter.py, suitechecks.py, cli.py) add only the new names as stubs and the new fields and parameters with defaults that keep today's callers and tests working, and change nothing else: every one of the 110 tests and 104 probes that passes today must still pass.
2. Write the new tests with unittest, in exactly five new files: tests/test_ticketread.py (at most seven tests, parts A and B), tests/test_standin.py (at most three), tests/test_sealrules.py (at most seven), tests/test_pipeline.py (at most five) and tests/test_cases.py (at most five, of which at least two through the command line with prepared replies). Each test checks a behaviour from the spec through the public surface only, with made-up data built inside the test: a tiny repo in a temporary folder, model stand-ins that return prepared replies, runner.LocalRunner where a run is needed. No test reaches into a private name, patches an internal, pins a long exact message, or depends on timing beyond a generous limit.
   tests/test_pipeline.py must include the run of ${PILOT}/dry_run3.py as a test of write_suite: a first reply of the writer that leaves a requirement without a test, a rewrite that is told why and is sealable, an example that the caller's answers settle, and an assumption of the readings that is given no test.
   tests/test_cases.py must include: a case whose suite is sealable, run on base, gold and one attempt tree, with the engine's grade set beside the sealed verdict in the totals; a case with a missing tree that does not stop the next case; and a run started again that makes no call for a case already written.
3. Run only your new test files while you work. Then run everything once: every new test must fail or error because of NotImplementedError and for no other reason, and every earlier test and probe must pass.
4. Commit only ${PKG} with the message: Auditor: the contract for the pipeline of decision 210 and the replay over cases (#337). Return the commit's full sha.`, { label: 'contract:write', phase: 'Contract', model: 'opus', effort: 'medium', schema: CONTRACT_SCHEMA })

const frozen = await agent(`${COMMON}
${SPEC}

Another agent has just written the contract for this issue: stubs (every new body raises NotImplementedError) and five new unittest files, committed as ${draft ? draft.frozen_commit : 'HEAD'} in ${ROOT}. You are the independent reviewer of that contract, and after you the tests are frozen: the agents who implement will be forbidden to touch them. So this is the last moment a test can be corrected.
Review and correct, in place:
- Does each new test check a behaviour the spec states, through the public surface only? Remove or rewrite any test that reaches into a private name, patches an internal, pins an exact long message, depends on tight timing, the clock, the network or the machine, or that an honest implementation could fail.
- Could a dishonest implementation pass a test without doing the work? Ask in particular: could one that never checks a quote against the ticket, never runs the checks at the seal, never runs a suite on an attempt's tree, or reads its totals from the prepared replies, pass these tests? If yes, strengthen them until it cannot.
- Is anything in the new tests in conflict with a test or probe that passes today? In an earlier build one frozen test contradicted an older one and had to be corrected by the owner afterwards, so look for this on purpose.
- Is the set still small (the caps per file in the writer's instructions)? Remove filler and duplicates.
- Do the stubs give every type and signature the tests use, with docstrings that state the contract well enough to implement from? Can pipeline.py and cases.py be implemented from parts A to D by their public surface alone?
- Is any state hidden in None, a flag, an empty list or a special value in the stubs? Name it.
- Run everything once at the end: every new test fails or errors because of NotImplementedError and for no other reason, every earlier test and probe still passes, and git -C ${ROOT} diff --stat ${BASE} -- auditor/tests auditor/probes shows only the five new files.
Then commit your corrections to ${PKG} with the message: Auditor: the contract for #337 reviewed and frozen. If you changed nothing, make no commit. Return the full sha of the commit that now holds the frozen contract (HEAD), the list of new test files, the number of new tests, and what you changed.`, { label: 'contract:freeze', phase: 'Contract', model: 'opus', effort: 'medium', schema: CONTRACT_SCHEMA })

if (!frozen || !frozen.frozen_commit) {
  return { stopped: 'the contract could not be frozen', draft, frozen }
}
const FROZEN = frozen.frozen_commit
log(`Contract frozen at ${FROZEN.slice(0, 10)}: ${frozen.test_count} new tests in ${frozen.test_files.length} files`)

const FROZEN_RULE = `
The tests are frozen at commit ${FROZEN}. You may not create, edit, rename or delete any file under ${PKG}/tests, and you may not edit pyproject.toml. The command git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing when you finish, and it will be checked. If you believe a test is wrong, do not change it: implement what the contract says and report the test under test_objections with your reason.
Other agents are implementing other modules in this same folder at the same time. Touch only your own files, do not touch pipeline.py, cases.py or cli.py (they are wired after you, by another agent, against tests/test_pipeline.py and tests/test_cases.py, which will therefore still fail when you finish), do not run git add, git commit, git stash, git checkout or git reset, and do not reformat files that are not yours.`

const results = await pipeline(
  GROUPS,
  (g) => agent(`${COMMON}
${SPEC}
${FROZEN_RULE}

Your group: ${g.key}. Implement ${g.modules} so that ${g.tests} passes and everything the spec and the stubs' docstrings say holds, including what no test checks. An independent reviewer will afterwards write tests you cannot see against the same contract, and will read your code for anything that only satisfies the tests (constants, special cases for the tests' inputs, behaviour that depends on being under test). Write the honest general implementation, keep it simple, and keep private helpers few. Where the pilot's scripts already do the thing, carry their behaviour over and close the fault the spec names.
Run your group's tests until they pass, then run the whole suite and the probes once to see you broke nothing that passed before (other groups' new tests, tests/test_pipeline.py and tests/test_cases.py may still fail on their own stubs). If an earlier test or probe can only pass by breaking what the spec says, do not bend the code quietly: report it under test_objections. Report the files you changed, whether your tests pass, the last lines of the test output, and any test you object to.`, { label: `implement:${g.key}`, phase: 'Implement', model: 'opus', effort: 'medium', schema: GROUP_SCHEMA }),
  (impl, g) => agent(`${COMMON}
${SPEC}

You are the independent reviewer of group ${g.key}: ${g.modules}. Another agent implemented it against tests frozen at commit ${FROZEN} (${g.tests}). You did not write that code and you owe it nothing.
1. Check the freeze: git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing. Report what you see.
2. Read the implementation adversarially. Look for anything that only satisfies the frozen tests: returned constants, special cases keyed on the tests' inputs, behaviour that detects the test runner, a contract sentence in a docstring or in the spec that the code does not do, a state encoded as a flag, None, an empty list or a special value instead of a named member, a limit that drops work without naming it.
3. Write your own probe tests in ${PKG}/probes/test_probe_${g.key}.py (unittest; the folder and its __init__.py exist): at most eight, each checking a contract sentence the frozen tests do not check or check with one input only, using inputs the implementer never saw. ${g.lens} An attack that succeeds is your most valuable finding. Run them with: uv run python -m unittest probes.test_probe_${g.key} -v
A probe that fails because the implementation is wrong is a finding: report its test id, the contract sentence it checks and what happened. A probe that fails because the probe itself is wrong, or because the contract leaves the point open, must be fixed or removed before you report; put an open point of the contract in your notes instead. Do not fix the implementation, do not touch pipeline.py, cases.py or cli.py, do not edit any other probe file, and do not git add or commit anything.`, { label: `probe:${g.key}`, phase: 'Probe', model: 'opus', effort: 'medium', schema: PROBE_SCHEMA }),
  (probe, g) => {
    if (!probe) return { group: g.key, probe: null, repair: null }
    if (probe.probes_failing.length === 0 && probe.test_fitting_found.length === 0) return { group: g.key, probe, repair: null }
    return agent(`${COMMON}
${SPEC}
${FROZEN_RULE}

Group ${g.key} (${g.modules}) was implemented and then probed by an independent reviewer, whose probe tests are in ${PKG}/probes/test_probe_${g.key}.py. The reviewer found:
Failing probes: ${JSON.stringify(probe.probes_failing)}
Test-fitting or contract gaps in the code: ${JSON.stringify(probe.test_fitting_found)}
You also may not edit any file under ${PKG}/probes. Fix the implementation so that it does what the contract says: remove any special case, constant or test-fitting the reviewer found, and make the failing probes pass by implementing the behaviour, never by matching the probe's input. For an attack that succeeded, remove the cause, so that the whole family of such attacks fails, and say in your notes which other attacks the same cause allowed and whether you checked them. If a finding is wrong (the contract does not say what the reviewer assumed), leave the code and say why under test_objections. Run this group's frozen tests and its probes, then the whole suite and the probes once, and report.`, { label: `repair:${g.key}`, phase: 'Repair', model: 'opus', effort: 'medium', schema: GROUP_SCHEMA }).then((repair) => ({ group: g.key, probe, repair }))
  },
)

const reports = JSON.stringify(results.filter(Boolean).map((r) => ({ group: r.group, failing: r.probe ? r.probe.probes_failing : null, fitting: r.probe ? r.probe.test_fitting_found : null, repair_notes: r.repair ? r.repair.notes : null, objections: r.repair ? r.repair.test_objections : null })))

phase('Wire')
const wired = await agent(`${COMMON}
${SPEC}

Three groups have implemented parts A to D of this issue against tests frozen at commit ${FROZEN}, and independent reviewers have added probe tests under ${PKG}/probes. Their reports: ${reports}
You implement parts E and F and gate. You may not edit a file under ${PKG}/tests or ${PKG}/probes.
1. Gate: git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing. If it prints anything, restore those files from ${FROZEN} and say so in your report.
2. Implement pipeline.py, cases.py and the command replay-cases in cli.py so that tests/test_pipeline.py and tests/test_cases.py pass and everything parts E and F say holds, including what no test checks: no path through write_suite gives a sealable suite that the checks at the seal did not hold; no rewrite is made without the writer being told why; a case's file on disk holds every prompt and reply it paid for; and no total is a rate or calls the engine's grade right or wrong. Use parts A to D by their public surface; where one of them does not give what you need, change it there and say so, never work around it.
3. Run every test and every probe. Fix what fails, by its cause.
4. Show the work for real, with prepared replies and no model call: add ${PKG}/sample/replay_cases.sh, which on a tiny made-up repo with a cases file of two cases (one with a tree for an attempt that does the ticket and one for an attempt that does not, one case whose ticket rests on an outside document) runs replay-cases with runner.LocalRunner standing in for the container through a setting you add for samples and tests, and prints the report. Keep the real output.
5. Search ${PKG}/src for any place that knows about the tests or probes, or that imports from the experiments folder, and remove it.
6. Commit ${PKG} with the message: Auditor v0.4: the pipeline of decision 210 and the replay over the engine's cases (#337). Do not push and do not rebase. Do not write the READMEs yet. Return the commit sha, whether the frozen tests were untouched, the counts of tests and probes passed of total, the real output of step 4, the open problems, and a short summary.`, { label: 'wire', phase: 'Wire', model: 'opus', effort: 'medium', schema: FINAL_SCHEMA })

phase('End to end')
const e2e = await agent(`${COMMON}
${SPEC}

This issue is implemented and wired (commit ${wired ? wired.commit : 'HEAD'}). You are an independent reviewer of the whole, through pipeline.write_suite and the command replay-cases only, as a service or a person running a replay would use them (read ${PKG}/sample/replay_cases.sh for how). You did not write any of it and you owe it nothing. In an earlier build the parts were each correct and the whole still signed a pass it should not have, because two commands were left on an old path; look for that kind of gap.
1. Check the freeze: git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing.
2. Try, with tiny repos and prepared replies you build in temporary folders: to get a sealable suite the checks should refuse (a guard that fails on the code as it is, a test that names no sentence, a requirement with no test, an unsettled example tested under another name, guards only, a second rewrite); to get text into a suite's answers that is neither in the ticket nor in what people wrote; to get a report whose totals disagree with its cases, that counts a missing tree as a failed test, that drops an attempt, that calls the engine's grade right or wrong, or that gives a rate; to make a run started again pay for a case twice or skip one that was only half written; to make the cap in dollars be passed by more than one call; and to make any path end with a traceback where a named state should be given.
3. Write what you find as probe tests in ${PKG}/probes/test_probe_replay_cases.py (unittest, at most eight). Run them with: uv run python -m unittest probes.test_probe_replay_cases -v
A probe that fails because the implementation is wrong is a finding. A probe that fails because the probe is wrong, or because the spec leaves the point open, must be fixed or removed before you report; put an open point in your notes. Do not fix the implementation, do not edit any other probe file, and do not git add or commit anything.`, { label: 'probe:whole', phase: 'End to end', model: 'opus', effort: 'medium', schema: PROBE_SCHEMA })

let e2eRepair = null
if (e2e && (e2e.probes_failing.length > 0 || e2e.test_fitting_found.length > 0)) {
  e2eRepair = await agent(`${COMMON}
${SPEC}

The tests are frozen at commit ${FROZEN}: you may not create, edit, rename or delete any file under ${PKG}/tests or ${PKG}/probes, and you may not edit pyproject.toml. Do not run git add, git commit, git stash, git checkout or git reset.
An independent reviewer attacked the finished build, with probe tests in ${PKG}/probes/test_probe_replay_cases.py, and found:
Failing probes: ${JSON.stringify(e2e.probes_failing)}
Gaps in the code: ${JSON.stringify(e2e.test_fitting_found)}
Fix the implementation so that it does what the contract says, by the cause and not by matching the probe's input: for each finding say in your notes which other paths the same cause could have broken and whether you checked them. If a finding is wrong (the spec does not say what the reviewer assumed), leave the code and say why under test_objections. Run every test and every probe once at the end, then report.`, { label: 'repair:whole', phase: 'End to end', model: 'opus', effort: 'medium', schema: GROUP_SCHEMA })
}

phase('Finish')
const final = await agent(`${COMMON}
${SPEC}

This issue is implemented, wired (commit ${wired ? wired.commit : 'HEAD'}) and probed end to end. The end-to-end reviewer's report: ${JSON.stringify(e2e ? { failing: e2e.probes_failing, gaps: e2e.test_fitting_found, notes: e2e.notes } : null)}. The repair that followed, if any: ${JSON.stringify(e2eRepair ? { notes: e2eRepair.notes, objections: e2eRepair.test_objections, files: e2eRepair.files_changed } : null)}. The groups' reports: ${reports}
You finish and gate. You may not edit a file under ${PKG}/tests or ${PKG}/probes.
1. Gate: git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing. If it prints anything, restore those files from ${FROZEN} and say so.
2. Run every test and every probe. Fix what fails in the implementation, by its cause. Run ${PKG}/sample/replay_cases.sh and the four earlier samples and keep the real output of replay_cases.sh.
3. Update ${PKG}/README.md (headings Purpose, Run, Verify, Contracts, Known issues): the pipeline and its states, the reading of a ticket and what a script checks of each reply, the questions and their kinds, the stand-in and that a person answers in use, the new faults at the seal, the replay over cases with the shape of its report and of the trees folder and the settings by repo under Contracts, the fields of cases.json it reads, the frozen commit ${FROZEN} under Verify with the others, every limit the spec names plus those the reviewers found and that were not fixed, and remove the known issues this work closed. Update the Auditor row of "Where the build stands" in ${ROOT}/README.md to say the same in one or two sentences, as version 0.4 with today's date, and add issue #337 to its list. Those are the only files outside ${PKG} you may edit.
4. Commit everything not yet committed under ${PKG}, and ${ROOT}/README.md, in one commit with the message: Auditor v0.4: the whole attacked end to end, and the READMEs (#337). Do not push and do not rebase. Return the commit sha, whether the frozen tests were untouched, the counts of tests and probes passed of total, the real output of replay_cases.sh, the open problems (every objection and every finding left unfixed, in full), and a short summary.`, { label: 'finish', phase: 'Finish', schema: FINAL_SCHEMA })

return { frozen_commit: FROZEN, contract: { new_tests: frozen.test_count, files: frozen.test_files, changed_in_review: frozen.notes }, groups: results, wired, e2e, e2eRepair, final }
