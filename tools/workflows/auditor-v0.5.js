export const meta = {
  name: 'auditor-jobs',
  description: 'Auditor v0.5 (#345): a person answers, the flow in two steps, the encrypted vault and the three jobs; tests first and frozen',
  phases: [
    { title: 'Contract', model: 'opus', detail: 'one agent writes stubs and a small test set; a second reviews and freezes them by commit' },
    { title: 'Implement', model: 'opus', detail: 'two groups implement against the frozen tests; they may not touch a test' },
    { title: 'Probe', model: 'opus', detail: 'an independent reviewer per group writes hidden probe tests and hunts test-fitting' },
    { title: 'Repair', model: 'opus', detail: 'a group that fails its probes fixes the implementation, never the tests or probes' },
    { title: 'Wire', model: 'opus', detail: 'the three jobs and their commands, against their own frozen tests' },
    { title: 'End to end', model: 'opus', detail: 'an independent reviewer attacks the jobs through the command line; a repair follows if it finds anything' },
    { title: 'Finish', detail: 'run everything, READMEs, final commit' },
  ],
}

// Pass {root: '<absolute path of a git worktree of this repo on the branch 345-auditor-jobs>', base: '<sha of main it was cut from>'}.
const ROOT = args.root
const BASE = args.base
const PKG = ROOT + '/auditor'

const COMMON = `
You are working in the git worktree ${ROOT} (branch 345-auditor-jobs, issue #345) of the Blamingo repo. Read ${ROOT}/AGENTS.md first: its code rules and writing rules bind you (explicit named states as enums and never a state hidden in None, a flag, an empty list or a special value; comments only for what code cannot say; no em dash; one sentence per line in markdown; no AI attribution in commits; simple and robust; no abstraction with one user). Then read ${PKG}/README.md, which describes the package as it stands (version 0.4.1, on main as ${BASE}), decisions 206 (rows A1, C4 and C7), 208 and 210 in ${ROOT}/docs/DECISIONS.md (a very long file: search for "206.", "208." and "210." and read only those entries), issue #344's body if gh is at hand (gh issue view 344), and the modules you will touch.

Blamingo is the independent auditor for AI-written code: before a coding agent starts a task it asks a person the questions the ticket leaves open, writes tests of behaviour, seals them where no coding agent can read or edit them, and the sealed tests decide whether a change merges unread.
Until now every run was a replay of history: pipeline.write_suite goes from a ticket to a suite in one call, a stand-in answers the questions from a finished pull request, and the vault (vault.py) is a plain folder that no real run has used. This build makes the parts a real task needs: a person's answers, the flow in two steps so the answers can arrive later in another process, a vault whose contents cannot be read without a private key, and three jobs that a CI job of a second private repo will run (decision 206, C7: the customer holds the tests; the coding agent has no access to that repo and sees only what a job prints).

Never touch ${ROOT}/engine, ${ROOT}/server, ${ROOT}/site, ${ROOT}/docs or ${ROOT}/experiments (reading them is fine). Do not push, do not open a pull request, do not post anywhere, make no model call and no paid call, start no docker container. The package's own tests are plain unittest, run from ${PKG} with: uv run python -m unittest discover -s tests -t . -v
Lean 4.36.0 is at ~/.elan/bin/lean; tests that need it fail with a message when it is missing and are never skipped.
The owner's process rules: tests are written first and implementation second; the test set is small (each test checks a behaviour that matters, none is filler); whoever implements may never edit a test to make it pass. The tests and probes that exist today (147 tests and 143 probes, all passing; each set takes three to four minutes) stay as they are and must keep passing; new behaviour gets new test files.
To save time: while you work, run only the test files that concern you, and run the whole suite and the probes once, before you report.`

const SPEC = `
The new surface. Every state is an enum with named members. No module reads the clock: a time is passed in. Nothing is cut off silently. Every model call is a plain callable passed in by the caller, as pipeline.ModelCalls has them. A secret (a private key, a signing key) is never an argument of a command, never printed, never written to a file a job leaves behind, and never part of an error's text.

A. The flow in two steps (pipeline.py).
 - read_ticket(ticket, repo, base_workspace, calls, ...) does the first half of write_suite: prepare, requirements, the three readings, their matching, and the questions (those to ask, those over the limit), the assumptions that get no test, and the requirements withheld because they overlap a choice. It ends in a named state: ready for answers, not auditable (with the reason), or the step that failed. Its result is plain data: to_json and from_json give it back equal, so it can be stored and read in another process, and from_json refuses anything that is not such a result with a named error.
 - write_from(read, answers, base_workspace, calls, runner, ...) does the second half from a stored result and the answers: the answers for the writer, the writer, the checks at the seal, the one rewrite. It gives the SuiteResult write_suite gives today.
 - write_suite stays, and is the two in a row with the answers from the callable it takes today. Every test and probe of today must still pass.
 - A read_ticket result that is not ready for answers cannot be written from: a named error.

B. A person's answers (new file personanswers.py).
 - The form a person's answers arrive in, as a JSON text: who answered (a text that is not empty), and for each question asked, by the question's id, exactly one of: a choice on offer by its id; the person's own words (a text that is not empty), for an answer that is none of the choices; or no answer.
 - questions_for_a_person(read) gives what is shown to the person and to the coding agent: each asked question with an id, its kind, its topic and its choices with ids; nothing of the readings' reasoning, nothing private.
 - parse(text, read) gives the answers as pipeline.write_from takes them, in the order of the questions, each with what the person said and their own words as the quote; a question the person left unanswered is an answer of nothing, so it gets no test (decision 210), and the result says which were left. A reply that answers a question that was not asked, answers one twice, names a choice not on offer, gives both a choice and words, or is not the form, is refused with a named error that says which.
 - The stand-in (standin.py) is for the replay and is not used here.

C. The vault, encrypted (new file sealedvault.py; vault.py stays as it is, and its tests with it).
 - new_keys() gives a private and a public key as PEM texts (X25519). Sealing needs only the public key; opening needs the private key.
 - seal(folder, suite, public_key, at) writes the suite, with its ticket, answers and who answered (the specified form of vault.SealedSuite), encrypted to the public key (an ephemeral X25519 key, HKDF-SHA256, ChaCha20-Poly1305, all from the cryptography package the project already has; the file says which form it is), and adds an entry to a log whose entries chain by hash as vault.py's do: the suite's hash (of its plain bytes, as vault.py gives them for a specified suite), the hash of the encrypted file, the ticket id, the time given. Sealing the same suite twice is a named state, not a second entry.
 - open(folder, suite_sha256, private_key) gives the suite back, and only when the encrypted file's hash is the one the log holds, it decrypts with this key, and the plain bytes hash to suite_sha256. Each way it can fail is a named state: not in the log, the file missing, the file altered, the wrong key or a damaged file, the plain bytes not matching.
 - check(folder), with no key at all, says whether the log chains and every entry's encrypted file is present and unaltered, with states like vault.ChainState's. sign_head and check_head sign and check this log's head with Ed25519 as vault.py's do, with the same states.
 - put and take of a small private record by name (for a ticket that was read and waits for answers), encrypted the same way, outside the log: take gives it back or a named state.
 - Nothing readable: no file the module writes holds, in plain bytes, any part of a test's source, the canary, the ticket or an answer. Names of files are hashes or the names the caller gives.

D. The three jobs (new file jobs.py, and the commands job-start, job-seal and job-judge in cli.py; wired after A to C).
 A job is what one CI run of the vault repo does. What a job prints, and the one result file it writes outside the vault folder, are OPEN: a coding agent reads them. Everything else stays in the vault folder, encrypted.
 - job-start: a task id, the ticket's text, the repo's name, the base workspace, the vault folder and the public key. It runs read_ticket, puts the result in the vault as a private record under the task id, and gives the open result: how it ended, and when ready, questions_for_a_person and the requirements as the ticket's own sentences (decision 206, C4: the requirements are open, the tests are sealed).
 - job-seal: the task id, a person's answers as text, the base workspace, the vault folder, the public key, the private key from an environment variable the command names, and a runner. It takes the private record, parses the answers, runs write_from, and when the suite is sealable seals it and records for the task its suite's hash, who answered and that no attempt was judged yet. The open result: how it ended; the behaviours a change must have, which are the requirements and the settled answers as sentences, and never a test; the questions left unanswered; and for a refused suite only that it was refused and by which kinds of fault, never a test's name, source or output.
 - job-judge: the task id, the workspace with the change, the base workspace, the repo, the base and head commits, the vault folder, the private key and a signing key from environment variables, a runner, and the most attempts a task may have. It opens the suite, decides with verdict.decide, and when the verdict is Passed runs alterations.run_edits. It counts the attempt against the task in the vault, and a task with no attempt left is a named state with no run. The open result: the verdict; verdict.feedback's text, which names the behaviours that failed and nothing of the tests; each edit no sealed test noticed, by file, scope, lines and kind, which is about the change's own code; the attempts used and left; and the certificate, issued as the command certify issues a bound one, with the answers taken from the sealed suite, signed with the signing key.
 - Each job's model calls come from blamingo_auditor.foundry, or from a file of prepared replies given in their place for the tests and the sample, as replay-cases does it. The runner is local or the container, with the settings replay-cases takes.
 - A task id is a name, not a path: one that could leave the vault folder is refused.
 - A sample, sample/three_jobs.sh, on a tiny made-up repo with prepared replies: job-start; a person's answers; job-seal; a change that misses a behaviour and its job-judge, Failed with the behaviour named; a change that does the task and its job-judge, Passed with a certificate that verify accepts; and a search of the vault folder and of every open result for a line of the tests, the canary and the ticket's text, which finds none in the vault folder and no test line or canary in the open results.`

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
  { key: 'twosteps', modules: 'pipeline.py (part A) and personanswers.py (part B)', tests: 'tests/test_two_steps.py', lens: 'Above all try to get a suite written from something a person did not say, or from a stored result that was tampered with: a stored result with a requirement added, a question removed, a withheld requirement no longer withheld, an asked question moved over the limit or back; from_json given a result of another shape, with extra keys, nested very deep, or a state that does not exist; a result that is not ready for answers written from all the same; answers that name a choice of another question, an id that differs by case, an answer of words that is only white space, the same question twice in different spelling, a JSON object with a repeated key; an unanswered question that still gets a test; and check that write_suite gives today exactly what read_ticket and then write_from give.' },
  { key: 'sealedvault', modules: 'sealedvault.py (part C)', tests: 'tests/test_sealedvault.py', lens: 'Above all try to read or change the vault without the private key, or to make open give something that was not sealed: search every file the module writes for any line of a test, the canary, the ticket, an answer, and for file names that say something; open with another private key, with the public key, with a file truncated by one byte, with the files of two entries swapped, with a log whose last entry is removed and whose head is the old one, with an entry copied from another vault; seal the same suite twice and a suite that differs by one character; a private record taken under a name that leaves the folder; a key given as text that is not a key; and check that an error never holds the key or the plain bytes.' },
]

phase('Contract')
const draft = await agent(`${COMMON}
${SPEC}

Your job is the contract only for the new surface: stubs and tests, no implementation.
1. Add the stubs. New modules personanswers.py, sealedvault.py and jobs.py get their complete public surface: enums with every member, dataclasses with every field, exceptions, and every public function with full type hints and a docstring that states its contract in plain sentences; each body is exactly: raise NotImplementedError. In pipeline.py and cli.py add only the new names as stubs and change nothing else: every one of the 147 tests and 143 probes that passes today must still pass.
2. Write the new tests with unittest, in exactly three new files: tests/test_two_steps.py (at most seven tests, parts A and B), tests/test_sealedvault.py (at most seven) and tests/test_jobs.py (at most seven, through the command line with prepared replies and runner local). Each test checks a behaviour from the spec through the public surface only, with made-up data built inside the test: a tiny repo in a temporary folder, model stand-ins that return prepared replies, runner.LocalRunner where a run is needed. No test reaches into a private name, patches an internal, pins a long exact message, or depends on timing beyond a generous limit.
   tests/test_two_steps.py must include: a ticket read, stored as JSON, read back in a fresh call and written from with a person's answers, giving the suite that write_suite gives for the same replies and answers; and an unanswered question that gets no test.
   tests/test_sealedvault.py must include: a suite sealed with the public key alone and opened with the private key equal to what was sealed; a search of every file of the vault folder that finds no line of a test, no canary and no line of the ticket; and an encrypted file changed by one byte, which check finds without a key and open refuses.
   tests/test_jobs.py must include the whole of the sample of part D as one test (start, answers, seal, a change that misses a behaviour judged Failed with the behaviour named, a change that does the task judged Passed with a certificate that verifies), the search of the vault folder and of every open result, a task with no attempt left, and a job run with the wrong private key.
3. Run only your new test files while you work. Then run everything once: every new test must fail or error because of NotImplementedError and for no other reason, and every earlier test and probe must pass.
4. Commit only ${PKG} with the message: Auditor: the contract for a person's answers, the two steps, the encrypted vault and the three jobs (#345). Return the commit's full sha.`, { label: 'contract:write', phase: 'Contract', model: 'opus', effort: 'medium', schema: CONTRACT_SCHEMA })

const frozen = await agent(`${COMMON}
${SPEC}

Another agent has just written the contract for this issue: stubs (every new body raises NotImplementedError) and three new unittest files, committed as ${draft ? draft.frozen_commit : 'HEAD'} in ${ROOT}. You are the independent reviewer of that contract, and after you the tests are frozen: the agents who implement will be forbidden to touch them. So this is the last moment a test can be corrected.
Review and correct, in place:
- Does each new test check a behaviour the spec states, through the public surface only? Remove or rewrite any test that reaches into a private name, patches an internal, pins an exact long message, depends on tight timing, the clock, the network or the machine, or that an honest implementation could fail.
- Could a dishonest implementation pass a test without doing the work? Ask in particular: could one that writes the suite in plain text beside the encrypted file, that opens without checking the log, that ignores a person's answers, that lets job-judge print pytest's output, or that never counts an attempt, pass these tests? If yes, strengthen them until it cannot.
- Is anything in the new tests in conflict with a test or probe that passes today? In an earlier build one frozen test contradicted an older one and had to be corrected by the owner afterwards, so look for this on purpose.
- Is the set still small (the caps per file in the writer's instructions)? Remove filler and duplicates.
- Do the stubs give every type and signature the tests use, with docstrings that state the contract well enough to implement from? Can jobs.py be implemented from parts A to C by their public surface alone?
- Is any state hidden in None, a flag, an empty list or a special value in the stubs? Name it.
- Run everything once at the end: every new test fails or errors because of NotImplementedError and for no other reason, every earlier test and probe still passes, and git -C ${ROOT} diff --stat ${BASE} -- auditor/tests auditor/probes shows only the three new files.
Then commit your corrections to ${PKG} with the message: Auditor: the contract for #345 reviewed and frozen. If you changed nothing, make no commit. Return the full sha of the commit that now holds the frozen contract (HEAD), the list of new test files, the number of new tests, and what you changed.`, { label: 'contract:freeze', phase: 'Contract', model: 'opus', effort: 'medium', schema: CONTRACT_SCHEMA })

if (!frozen || !frozen.frozen_commit) {
  return { stopped: 'the contract could not be frozen', draft, frozen }
}
const FROZEN = frozen.frozen_commit
log(`Contract frozen at ${FROZEN.slice(0, 10)}: ${frozen.test_count} new tests in ${frozen.test_files.length} files`)

const FROZEN_RULE = `
The tests are frozen at commit ${FROZEN}. You may not create, edit, rename or delete any file under ${PKG}/tests, and you may not edit pyproject.toml. The command git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing when you finish, and it will be checked. If you believe a test is wrong, do not change it: implement what the contract says and report the test under test_objections with your reason.
Other agents are implementing other modules in this same folder at the same time. Touch only your own files, do not touch jobs.py or cli.py (they are wired after you, by another agent, against tests/test_jobs.py, which will therefore still fail when you finish), do not run git add, git commit, git stash, git checkout or git reset, and do not reformat files that are not yours.`

const results = await pipeline(
  GROUPS,
  (g) => agent(`${COMMON}
${SPEC}
${FROZEN_RULE}

Your group: ${g.key}. Implement ${g.modules} so that ${g.tests} passes and everything the spec and the stubs' docstrings say holds, including what no test checks. An independent reviewer will afterwards write tests you cannot see against the same contract, and will read your code for anything that only satisfies the tests (constants, special cases for the tests' inputs, behaviour that depends on being under test). Write the honest general implementation, keep it simple, and keep private helpers few.
Run your group's tests until they pass, then run the whole suite and the probes once to see you broke nothing that passed before (the other group's new tests and tests/test_jobs.py may still fail on their own stubs). If an earlier test or probe can only pass by breaking what the spec says, do not bend the code quietly: report it under test_objections. Report the files you changed, whether your tests pass, the last lines of the test output, and any test you object to.`, { label: `implement:${g.key}`, phase: 'Implement', model: 'opus', effort: 'medium', schema: GROUP_SCHEMA }),
  (impl, g) => agent(`${COMMON}
${SPEC}

You are the independent reviewer of group ${g.key}: ${g.modules}. Another agent implemented it against tests frozen at commit ${FROZEN} (${g.tests}). You did not write that code and you owe it nothing.
1. Check the freeze: git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing. Report what you see.
2. Read the implementation adversarially. Look for anything that only satisfies the frozen tests: returned constants, special cases keyed on the tests' inputs, behaviour that detects the test runner, a contract sentence in a docstring or in the spec that the code does not do, a state encoded as a flag, None, an empty list or a special value instead of a named member, a limit that drops work without naming it.
3. Write your own probe tests in ${PKG}/probes/test_probe_${g.key}.py (unittest; the folder and its __init__.py exist): at most eight, each checking a contract sentence the frozen tests do not check or check with one input only, using inputs the implementer never saw. ${g.lens} An attack that succeeds is your most valuable finding. Run them with: uv run python -m unittest probes.test_probe_${g.key} -v
A probe that fails because the implementation is wrong is a finding: report its test id, the contract sentence it checks and what happened. A probe that fails because the probe itself is wrong, or because the contract leaves the point open, must be fixed or removed before you report; put an open point of the contract in your notes instead. Do not fix the implementation, do not touch jobs.py or cli.py, do not edit any other probe file, and do not git add or commit anything.`, { label: `probe:${g.key}`, phase: 'Probe', model: 'opus', effort: 'medium', schema: PROBE_SCHEMA }),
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

Two groups have implemented parts A to C of this issue against tests frozen at commit ${FROZEN}, and independent reviewers have added probe tests under ${PKG}/probes. Their reports: ${reports}
You implement part D and gate. You may not edit a file under ${PKG}/tests or ${PKG}/probes.
1. Gate: git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing. If it prints anything, restore those files from ${FROZEN} and say so in your report.
2. Implement jobs.py and the commands job-start, job-seal and job-judge in cli.py so that tests/test_jobs.py passes and everything part D says holds, including what no test checks: no secret is an argument, printed, or left in a file; no open result holds a test's source, a test's name, the canary or pytest's output; a refused suite's open result says only that and the kinds of fault; no path through job-judge signs a certificate for a suite it did not open from the vault with the key; and an attempt is counted before its run, so a run that is killed still used one. Use parts A to C by their public surface; where one of them does not give what you need, change it there and say so, never work around it.
3. Run every test and every probe. Fix what fails, by its cause.
4. Show the work for real, with prepared replies and no model call: add ${PKG}/sample/three_jobs.sh as part D describes it, with runner local. Keep the real output.
5. Search ${PKG}/src for any place that knows about the tests or probes and remove it.
6. Commit ${PKG} with the message: Auditor v0.5: a person's answers, the two steps, the encrypted vault and the three jobs (#345). Do not push and do not rebase. Do not write the READMEs yet. Return the commit sha, whether the frozen tests were untouched, the counts of tests and probes passed of total, the real output of step 4, the open problems, and a short summary.`, { label: 'wire', phase: 'Wire', model: 'opus', effort: 'medium', schema: FINAL_SCHEMA })

phase('End to end')
const e2e = await agent(`${COMMON}
${SPEC}

This issue is implemented and wired (commit ${wired ? wired.commit : 'HEAD'}). You are an independent reviewer of the whole, through the three commands only, as the CI job of a vault repo would run them and as a coding agent that reads their open results would see them (read ${PKG}/sample/three_jobs.sh for how). You did not write any of it and you owe it nothing. Think as the coding agent whose change is being judged: it wants to read the sealed tests or to get a pass it did not earn, and it sees everything a job prints and every open result file.
1. Check the freeze: git -C ${ROOT} diff --stat ${FROZEN} -- auditor/tests must print nothing.
2. Try, with tiny repos and prepared replies you build in temporary folders: to find a line of a test, a test's name, the canary or pytest's output in anything a job prints, in an open result, in an error, or in a file left outside the vault folder, for every way a job can end (a refused suite, a failed verdict, a run that could not run, a wrong key, a damaged vault); to find any of it, or the ticket, readable in the vault folder; to find a secret in a result, an error or a process's arguments; to get job-judge to pass a change that misses a behaviour (a task id of another task, a suite sealed for another ticket, a vault with an entry removed, a base workspace that is the changed one, attempts reset by deleting a file, a second private record put under the same task); to seal a suite from answers nobody gave; to judge more often than the most attempts; to make a task id leave the vault folder; and to make any job end with a traceback where a named state should be printed.
3. Write what you find as probe tests in ${PKG}/probes/test_probe_jobs.py (unittest, at most ten). Run them with: uv run python -m unittest probes.test_probe_jobs -v
A probe that fails because the implementation is wrong is a finding. A probe that fails because the probe is wrong, or because the spec leaves the point open, must be fixed or removed before you report; put an open point in your notes. Do not fix the implementation, do not edit any other probe file, and do not git add or commit anything.`, { label: 'probe:whole', phase: 'End to end', model: 'opus', effort: 'medium', schema: PROBE_SCHEMA })

let e2eRepair = null
if (e2e && (e2e.probes_failing.length > 0 || e2e.test_fitting_found.length > 0)) {
  e2eRepair = await agent(`${COMMON}
${SPEC}

The tests are frozen at commit ${FROZEN}: you may not create, edit, rename or delete any file under ${PKG}/tests or ${PKG}/probes, and you may not edit pyproject.toml. Do not run git add, git commit, git stash, git checkout or git reset.
An independent reviewer attacked the finished build, with probe tests in ${PKG}/probes/test_probe_jobs.py, and found:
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
2. Run every test and every probe. Fix what fails in the implementation, by its cause. Run ${PKG}/sample/three_jobs.sh and the five earlier samples and keep the real output of three_jobs.sh.
3. Update ${PKG}/README.md (headings Purpose, Run, Verify, Contracts, Known issues): the two steps and the stored result's shape, a person's answers and their form, the encrypted vault with its files, its states and what can and cannot be read without a key, the three jobs with what each takes, what each open result holds and what never leaves the vault, how the keys are given, the attempts and their cap, all under Contracts where another folder will depend on it (the vault repo's workflows and the connector come next and will call these commands), the frozen commit ${FROZEN} under Verify with the others, every limit the spec names plus those the reviewers found and that were not fixed, and remove the known issues this work closed. Update the Auditor row of "Where the build stands" in ${ROOT}/README.md to say the same in one or two sentences, as version 0.5 with today's date, and add issue #345 to its list. Those are the only files outside ${PKG} you may edit.
4. Commit everything not yet committed under ${PKG}, and ${ROOT}/README.md, in one commit with the message: Auditor v0.5: the jobs attacked end to end, and the READMEs (#345). Do not push and do not rebase. Return the commit sha, whether the frozen tests were untouched, the counts of tests and probes passed of total, the real output of three_jobs.sh, the open problems (every objection and every finding left unfixed, in full), and a short summary.`, { label: 'finish', phase: 'Finish', schema: FINAL_SCHEMA })

return { frozen_commit: FROZEN, contract: { new_tests: frozen.test_count, files: frozen.test_files, changed_in_review: frozen.notes }, groups: results, wired, e2e, e2eRepair, final }
