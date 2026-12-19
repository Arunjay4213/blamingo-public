export const meta = {
  name: 'auditor-fixes',
  description: 'Auditor v0.4.1 (#339): six faults of the pipeline and the replay fixed before the 30-ticket run; tests first and frozen',
  phases: [
    { title: 'Contract', model: 'opus', detail: 'one agent writes a small test set and any stubs; a second reviews and freezes them by commit' },
    { title: 'Implement', model: 'opus', detail: 'one agent fixes the six against the frozen tests; it may not touch a test' },
    { title: 'Probe', model: 'opus', detail: 'an independent reviewer writes hidden probe tests through the public surface' },
    { title: 'Repair', model: 'opus', detail: 'fixes what the probes found, never the tests or probes' },
    { title: 'Finish', detail: 'run everything, READMEs, final commit' },
  ],
}

// Pass {root: '<absolute path of a git worktree of this repo on the branch 339-auditor-fixes>', base: '<sha of main it was cut from>'}.
const ROOT = args.root
const BASE = args.base
const PKG = ROOT + '/auditor'

const COMMON = `
You are working in the git worktree ${ROOT} (branch 339-auditor-fixes, issue #339) of the Blamingo repo. Read ${ROOT}/AGENTS.md first: its code rules and writing rules bind you (explicit named states as enums and never a state hidden in None, a flag, an empty list or a special value; comments only for what code cannot say; no em dash; one sentence per line in markdown; no AI attribution in commits; simple and robust; no abstraction with one user; a bug fix removes the cause and names what else the same cause could have broken). Then read ${PKG}/README.md (the package as it stands, version 0.4, on main as ${BASE}), in particular its Known issues, and the modules you will touch: pipeline.py, cases.py, ticketread.py, questions.py, standin.py, suitechecks.py, testwriter.py and the command replay-cases in cli.py.

Blamingo is the independent auditor for AI-written code. pipeline.write_suite goes from a ticket and the code before a change to a suite of tests that passed the checks at the seal, and cases.py replays it over the engine's stored cases. A run of 30 real tickets with a paid model comes next, and six faults of version 0.4 would distort what it measures; this build fixes those six and nothing else.

Never touch ${ROOT}/engine, ${ROOT}/server, ${ROOT}/site, ${ROOT}/docs or ${ROOT}/experiments (reading them is fine). Do not push, do not open a pull request, do not post anywhere, make no model call and no paid call, start no docker container. The package's own tests are plain unittest, run from ${PKG} with: uv run python -m unittest discover -s tests -t . -v
The owner's process rules: tests are written first and implementation second; the test set is small; whoever implements may never edit a test to make it pass. The tests and probes that exist today (135 tests and 134 probes, all passing; each set takes about four minutes) stay as they are and must keep passing; new behaviour gets one new test file. A test or probe of today that pins one of the six faults as the expected behaviour is not to be bent around: report it, and the owner decides.
To save time: while you work, run only the test files that concern you, and run the whole suite and the probes once, before you report.`

const SPEC = `
The six fixes. Every new state is a named member of an enum. Each fix closes its cause, so the family of cases around it is closed too.

1. A choice the ticket offers that is also a requirement. Today a sentence that ticketread.prepare gives as an alternative's quote and that ticketread.requirements also lists as a Requirement is given to the writer as a requirement even when nobody settled the choice, so a test of one of the outcomes is sealed. Rule: a requirement whose sentence overlaps the quote of a choice the ticket offers (one holds the other, with white space squeezed) is never given to the writer by itself. When the choice is settled, the writer gets the settled answer and not that requirement. When it is not settled, or is over the limit of questions, the writer gets neither, and the result names the requirement as withheld and why.

2. An example settled as "any form". Today a test may hold the literal of an Example once its question is settled, whichever way. Rule: a test may hold an example's literal only when the example was settled as exactly this form; settled as any form that says the same, or not settled, the literal in a test is the fault TestsAnUnsettledExample (rename the kind if its name no longer says what it finds, keeping today's callers working).

3. Checks at the seal that could not be made. Today, when the runner's run on the code before the change could not run or timed out, or the base workspace is missing, write_suite pays for a rewrite and ends Refused. Rule: it ends in a state of its own that says the checks could not be made and why, makes no rewrite, and cases.py counts such a case apart from refused suites in its totals.

4. The cap and a run started again. Today --cap-usd limits each run of replay-cases, a run started again counts nothing of what earlier runs spent, and a case that was stopped half way is paid for again with its first calls in no report. Rule: the cap is over the whole replay in the output folder: what the cases already on disk cost counts toward it before any call is made; the totals sum every call ever paid for in that folder; and a case found half written is run again with the record of its earlier calls kept beside the new ones and named as from an earlier run. A case that ended is still never run again.

5. An answer that is none of the choices. Today, for such an answer, the stand-in's own sentence is given to the writer, and only its quote is checked against what people wrote. Rule: the writer is given the people's quoted words for that question; the stand-in's sentence stays in the record and reaches no prompt of the writer.

6. Quotes as fragments. Today the quote of a choice the ticket offers and the quote of a stand-in's answer are checked as fragments of their text, so half a sentence that says the opposite of the whole is accepted; only requirements must be whole sentences. Rule: both must be whole sentences of their text by the same check requirements use, and a reply with a fragment is refused.`

const CONTRACT_SCHEMA = {
  type: 'object',
  properties: {
    frozen_commit: { type: 'string' },
    test_files: { type: 'array', items: { type: 'string' } },
    test_count: { type: 'integer' },
    tests_fail_as_expected: { type: 'boolean', description: 'true when every new test fails for the fault it names and for no other reason, and every earlier test and probe still passes' },
    earlier_tests_that_pin_a_fault: { type: 'array', items: { type: 'string' }, description: 'tests or probes of today that expect one of the six faults, with the fault' },
    notes: { type: 'string' },
  },
  required: ['frozen_commit', 'test_files', 'test_count', 'tests_fail_as_expected', 'earlier_tests_that_pin_a_fault', 'notes'],
}
const WORK_SCHEMA = {
  type: 'object',
  properties: {
    files_changed: { type: 'array', items: { type: 'string' } },
    tests_passing: { type: 'boolean' },
    test_output_tail: { type: 'string' },
    test_objections: { type: 'array', items: { type: 'string' } },
    same_cause_elsewhere: { type: 'array', items: { type: 'string' }, description: 'for each fix, what else the same cause could have broken and whether you checked it' },
    notes: { type: 'string' },
  },
  required: ['files_changed', 'tests_passing', 'test_output_tail', 'test_objections', 'same_cause_elsewhere', 'notes'],
}
const PROBE_SCHEMA = {
  type: 'object',
  properties: {
    probe_files: { type: 'array', items: { type: 'string' } },
    probes_failing: { type: 'array', items: { type: 'string' } },
    test_fitting_found: { type: 'array', items: { type: 'string' } },
    frozen_tests_untouched: { type: 'boolean' },
    notes: { type: 'string' },
  },
  required: ['probe_files', 'probes_failing', 'test_fitting_found', 'frozen_tests_untouched', 'notes'],
}
const FINAL_SCHEMA = {
  type: 'object',
  properties: {
    commit: { type: 'string' },
    frozen_tests_untouched: { type: 'boolean' },
    tests: { type: 'string' },
    probes: { type: 'string' },
    sample_output: { type: 'string' },
    open_problems: { type: 'array', items: { type: 'string' } },
    summary: { type: 'string' },
  },
  required: ['commit', 'frozen_tests_untouched', 'tests', 'probes', 'sample_output', 'open_problems', 'summary'],
}

phase('Contract')
const draft = await agent(`${COMMON}
${SPEC}

Your job is the contract only: tests, and stubs for any new name the tests need. No fix.
1. Write the tests with unittest in exactly one new file, tests/test_fixes_v041.py, at most ten tests, at least one for each of the six fixes, each through the public surface only (pipeline.write_suite, cases.py's public functions, the command replay-cases with prepared replies, and the public functions of the parts), with made-up data built inside the test and runner.LocalRunner where a run is needed. Each test reproduces its fault: it must fail on the code as it is today, for that fault. No test reaches into a private name, patches an internal, pins a long exact message, or depends on timing.
2. Where a fix needs a new named state or field, add it as a stub that keeps today's callers and tests working, and say which in your notes.
3. Look for tests and probes of today that expect one of the six faults as the right behaviour. Do not change them; list them under earlier_tests_that_pin_a_fault.
4. Run only your new file while you work. Then run everything once: every new test must fail for its fault and for no other reason, and every earlier test and probe must pass.
5. Commit only ${PKG} with the message: Auditor: tests first for six faults of version 0.4 (#339). Return the commit's full sha.`, { label: 'contract:write', phase: 'Contract', model: 'opus', effort: 'medium', schema: CONTRACT_SCHEMA })

const frozen = await agent(`${COMMON}
${SPEC}

Another agent has just written the tests for this issue in tests/test_fixes_v041.py, committed as ${draft ? draft.frozen_commit : 'HEAD'} in ${ROOT}. It reported these earlier tests or probes as expecting one of the six faults: ${JSON.stringify(draft ? draft.earlier_tests_that_pin_a_fault : [])}. You are the independent reviewer, and after you the tests are frozen.
Review and correct, in place:
- Does each test reproduce its fault through the public surface, and fail today for that fault and no other reason?
- Could a fix that only matches the test's input pass it? Strengthen it until a fix must close the cause: use two different inputs where one would do for a special case.
- Is any of the six without a test, or the set larger than ten?
- Check the list of earlier tests that pin a fault yourself, and correct it. Do not change those tests.
- Run everything once at the end, and check that git -C ${ROOT} diff --stat ${BASE} -- auditor/tests auditor/probes shows only the one new file.
Then commit your corrections to ${PKG} with the message: Auditor: the tests for #339 reviewed and frozen. If you changed nothing, make no commit. Return the full sha of the commit that now holds the frozen tests (HEAD), the file, the number of tests, the corrected list of earlier tests that pin a fault, and what you changed.`, { label: 'contract:freeze', phase: 'Contract', model: 'opus', effort: 'medium', schema: CONTRACT_SCHEMA })

if (!frozen || !frozen.frozen_commit) {
  return { stopped: 'the tests could not be frozen', draft, frozen }
}
const FROZEN = frozen.frozen_commit
log(`Tests frozen at ${FROZEN.slice(0, 10)}: ${frozen.test_count} tests`)

const FROZEN_RULE = `
The tests are frozen at commit ${FROZEN}. You may not create, edit, rename or delete any file under ${PKG}/tests or ${PKG}/probes, and you may not edit pyproject.toml. The command git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing when you finish. If you believe a test is wrong, do not change it: report it under test_objections with your reason.
These earlier tests or probes were reported to expect one of the six faults: ${JSON.stringify(frozen.earlier_tests_that_pin_a_fault)}. Do not edit them and do not bend a fix around them: if one of them fails after your fix because it expects the fault, leave it failing and name it under test_objections; the owner corrects it.
Do not run git add, git commit, git stash, git checkout or git reset.`

phase('Implement')
const impl = await agent(`${COMMON}
${SPEC}
${FROZEN_RULE}

Fix the six so that tests/test_fixes_v041.py passes and each rule of the spec holds, including what no test checks. An independent reviewer will afterwards write tests you cannot see against the same six rules and will read your code for anything that only satisfies the tests. For each fix, remove the cause, look for the same cause elsewhere in the package, and report what you found under same_cause_elsewhere. Keep each fix small and in the module where the cause is.
Run the new file until it passes, then the whole suite and the probes once. Report the files you changed, whether the new tests pass, the last lines of the output, and any objection.`, { label: 'implement', phase: 'Implement', model: 'opus', effort: 'medium', schema: WORK_SCHEMA })

phase('Probe')
const probe = await agent(`${COMMON}
${SPEC}

You are the independent reviewer of six fixes another agent made against tests frozen at commit ${FROZEN} (tests/test_fixes_v041.py). You did not write that code and you owe it nothing. Its report of the same cause elsewhere: ${JSON.stringify(impl ? impl.same_cause_elsewhere : null)}
1. Check the freeze: git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing.
2. Read the fixes adversarially: a special case keyed on the tests' inputs, a rule of the spec the code does not do, a state encoded as a flag, None or a special value, a count that is now wrong somewhere else.
3. Write your own probe tests in ${PKG}/probes/test_probe_fixes_v041.py (unittest), at most ten, through the public surface, with inputs the implementer never saw. For each of the six try the neighbours of the fault: a requirement that overlaps a choice's quote only in part, or two choices over one requirement; an example settled as any form whose literal is built from parts, and one settled as exactly this form whose literal must be allowed; a run that times out on the second of the seal's runs, a base folder that does not exist; a replay stopped twice, a cap already passed by what is on disk, totals after three runs; an answer that is none of the choices whose quote is two sentences; a quote that is one whole sentence plus half of the next, or whole sentences from two different items. Run them with: uv run python -m unittest probes.test_probe_fixes_v041 -v
A probe that fails because the implementation is wrong is a finding. A probe that fails because the probe is wrong, or because the spec leaves the point open, must be fixed or removed before you report; put an open point in your notes. Do not fix the implementation, do not edit any other file, and do not git add or commit anything.`, { label: 'probe', phase: 'Probe', model: 'opus', effort: 'medium', schema: PROBE_SCHEMA })

let repair = null
if (probe && (probe.probes_failing.length > 0 || probe.test_fitting_found.length > 0)) {
  phase('Repair')
  repair = await agent(`${COMMON}
${SPEC}
${FROZEN_RULE}

The six fixes were probed by an independent reviewer, whose probes are in ${PKG}/probes/test_probe_fixes_v041.py. The reviewer found:
Failing probes: ${JSON.stringify(probe.probes_failing)}
Gaps in the code: ${JSON.stringify(probe.test_fitting_found)}
Fix the implementation so that it does what the spec says, by the cause and never by matching a probe's input, and say for each finding what else the same cause allowed and whether you checked it. If a finding is wrong (the spec does not say what the reviewer assumed), leave the code and say why under test_objections. Run the new tests and the probes, then everything once, and report.`, { label: 'repair', phase: 'Repair', model: 'opus', effort: 'medium', schema: WORK_SCHEMA })
}

phase('Finish')
const final = await agent(`${COMMON}
${SPEC}

The six fixes are made against tests frozen at commit ${FROZEN} and probed. The implementer's report: ${JSON.stringify(impl ? { notes: impl.notes, objections: impl.test_objections, same_cause: impl.same_cause_elsewhere } : null)}. The reviewer's: ${JSON.stringify(probe ? { failing: probe.probes_failing, gaps: probe.test_fitting_found, notes: probe.notes } : null)}. The repair's, if any: ${JSON.stringify(repair ? { notes: repair.notes, objections: repair.test_objections, same_cause: repair.same_cause_elsewhere } : null)}. Earlier tests or probes reported to expect a fault: ${JSON.stringify(frozen.earlier_tests_that_pin_a_fault)}.
You finish and gate. You may not edit a file under ${PKG}/tests or ${PKG}/probes.
1. Gate: git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing. If it prints anything, restore those files from ${FROZEN} and say so.
2. Run every test and every probe. Fix what fails in the implementation, by its cause. A test or probe of before this build that fails only because it expects one of the six faults stays failing: list it in open_problems with the fault it expects, for the owner to correct. Run ${PKG}/sample/replay_cases.sh and keep its real output.
3. Update ${PKG}/README.md: the six rules where the pipeline, the stand-in, the seal's faults and the replay's report are described, the new states and fields under Contracts, the frozen commit ${FROZEN} under Verify with the others, and remove from Known issues the ones this work closed. Change the Auditor row of "Where the build stands" in ${ROOT}/README.md only as far as it names something this build changed. Those are the only files outside ${PKG} you may edit.
4. Commit ${PKG} and ${ROOT}/README.md in one commit with the message: Auditor v0.4.1: six faults of the pipeline and the replay fixed before the 30-ticket run (#339). Do not push and do not rebase. Return the commit sha, whether the frozen tests were untouched, the counts of tests and probes passed of total, the real output of the sample, the open problems in full, and a short summary.`, { label: 'finish', phase: 'Finish', schema: FINAL_SCHEMA })

return { frozen_commit: FROZEN, contract: { tests: frozen.test_count, pins_a_fault: frozen.earlier_tests_that_pin_a_fault, changed_in_review: frozen.notes }, impl, probe, repair, final }
