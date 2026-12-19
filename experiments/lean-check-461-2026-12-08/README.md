# The Lean check on PR #461, 2026-12-08

The question, inputs, cap, refusals and pass conditions are in `plan.md`.
`run.py` runs it; `auditor_side.py` holds its parts that run in the auditor's environment.
`proof_paths.py` (run from `auditor/` with `uv run python ../experiments/lean-check-461-2026-12-08/proof_paths.py`, $0) times each path a proof can take on the paid run's head tree and image, and wrote `proof_paths.out.jsonl`.
`strength_analysis.py` (run the same way with the judge-again run folder, $0) counts the strength check's alterations of the judge-again proof and measures it again, and wrote `strength_analysis.out.jsonl`.

## Dry check, $0

Run on a Linux VM on 2026-12-08 at commit `c55b9c3` (auditor with PR #539):

```
$ python3 experiments/lean-check-461-2026-12-08/run.py dry /var/tmp/lean-check-461/dry
start: exit 0, state ReadyForAnswers, spend_usd 0
```

| Part | Result |
|---|---|
| Setup | Accepted: clean worktree with `8ef2175`, base without the helper, head with it as agreed, `cap_usd_per_task` 3.00. |
| `start.sh` with stored replies on the real base | `ReadyForAnswers`, `shape_state` `Offered`, no fault; one question, the Shape question: "New function blamingo_server.github._retry_after_seconds(value: str \| None) -> int \| None, beside blamingo_server.github.GitHub.pull_request_files". |
| Proof of the head's helper, hand-written Lean as the model's replies, the split image as transport | `Proved`: translation `Translated`, statement `Accepted`, search `Found`, comparison `Same` on 1000 inputs, strength `SaysSomething` (refused on 2 of 2 counted alterations). |
| Spend | $0. |

The rule proved is "A Retry-After that is not a whole number of seconds (an HTTP date, an empty value, a negative number) counts as absent.", stated in Lean as: for every text whose ASCII-trimmed form is empty or holds a character that is not a digit, `_retry_after_seconds (some text) = none`.
This shows the setup, the shape check through the import paths, and that PR #461's helper can be translated, proved and compared under the split image.
It does not show what a model chooses at the seal or writes for the proof; that is the paid run.

Two refusals were checked: a run folder that exists, and a paid run whose Foundry file is missing; each ended `refused:` with exit 2 before anything ran.

## Paid run

Run by the orchestrator on a Linux VM on 2026-12-08, 17:27 to 17:45 UTC, at commit `45b7ae5`, with the real model through the Foundry file:

```
python3 experiments/lean-check-461-2026-12-08/run.py paid /var/tmp/lean-check-461/paid --foundry-file FILE
```

The run's open results, `summary.json` and the judge's progress lines are in `paid/`; they hold no key, no sealed test and no canary.
The keys and the sealed suite stay in `/var/tmp/lean-check-461/paid`.

| Job | Ended | Spend |
|---|---|---|
| start | `ReadyForAnswers`, `shape_state` `Offered`, no fault; questions q1 (`ReadingsDiffer`) and q2 (`Shape`) | $0.530924 |
| seal | `Sealed`, `shape_state` `Agreed`, `rules_state` `Chosen`, one rule: R2 on `blamingo_server.github._retry_after_seconds`, `chosen_from` `AgreedShape`; behaviours R1 to R4, the ticket's four sentences | $0.483876 |
| judge | `Passed` (10 sealed tests, 91 s); edits `Ran`, 16 run, 14 noticed, 2 unnoticed (`github.py` lines 238 and 245, negated, the same two as `../judge-time-2026-12-08`), 134 not reached; proofs `Tried`, 1 rule, 54 s | $0.13724 |
| Total | | $1.15204, under the cap of $3.00 |

The answers were q1 no answer and q2 Agree, made by `run.py` (`paid/summary.json`, `answers`).

The proof of R2, "A Retry-After that is not a whole number of seconds (an HTTP date, an empty value, a negative number) counts as absent.":

| Where | What it says |
|---|---|
| Open result `proofs` | `function_state` `Tried`, `level` `PropertyTested`: no proof held, and the rule held on the change's code for every generated input. |
| Certificate | `state` `Rejected`, strength `NotReached`, and the SHA-256 of the attempt's Lean file. |

So the answer to the question of `plan.md` is no for this run: the rule was chosen at the seal from the agreed shape, as #537 meant, but no Lean proof held on PR #461's version.

## Why no proof held

### What the records show

- Lean found no proof: the certificate's `Rejected` is the search state `NoneFound` or `NotReached`, never `Found`, so a proof that Lean accepted about a translation that differed from the code (which would read `Proved` there) is ruled out.
- No Lean call ran out of time: each is stopped after 120 seconds (`prove.DEFAULT_LEAN_TIMEOUT_S`), and the whole proof took 54 seconds.
- The judge's budget did not end it: `proofs_state` is `Tried`.
- The model's reading of the rule held: the property check ran PR #461's helper in the split image on the generated inputs and the predicate held on every answer.
- The Lean harness can handle this function and this rule: the dry check above proved the same rule about the same code, `str | None` as `Option String` and the int parsing included, through the same harness and image, at the level `Proved`.

### What the records cannot show, and why

Which step refused is not recorded anywhere.
`job-judge` keeps of each attempt only its level and `detail` in the open result and the search state, the strength and a hash of the Lean file in the certificate; it drops each step's state, the model's translation, statement and proofs, and Lean's output.
Three paths give exactly the records this run has, as `proof_paths.py` shows at $0 with stand-in replies on the run's head tree and image (`proof_paths.out.jsonl`):

| Path | Model calls | The auditor's own time | Open result and certificate |
|---|---|---|---|
| The translation refused by Lean | 2 | 1.9 s | `PropertyTested`, `Rejected`, `NotReached` |
| The statement refused | 3 | 3.6 s | the same |
| No proof found in 3 attempts | 6 | 8.4 s | the same |

The run's 54 seconds and $0.13724 fit each of them: the model took 46 to 52 seconds, and at $4 per million input and $20 per million output tokens the prompts (2,307 to 8,858 characters) cost under $0.01, so the model wrote about 6,400 to 6,700 tokens, thinking included, over 2 to 6 calls.

### The likeliest cause, not shown

The translation refused by Lean because the model used a String function Lean 4.36.0 no longer has.
The dry check's own first translation, written by hand, used `String.trim`, which Lean 4.36.0 does not have (`trimAscii` now gives a `String.Slice`); Lean refused it, and `proof_paths.py`'s first path shows the same text refused.
A model taught on earlier Lean would write that, the translate prompt names neither the Lean version nor this change, and `prove.translate` asks once, with no second try given Lean's error, unlike `find_proof`, which gets three tries each with Lean's output.
This is the model's reply meeting two gaps of ours, the prompt and the single try; it is not a limit of what Lean can prove about this parsing, since the dry check proved it.

## Proposed fix (not made in this branch)

1. **Record each attempt (needed to know the cause).** `job-judge` puts each step's state in each `proofs` entry of the open result (`steps`, as `prove` already prints them: translation, statement, search, comparison, property check, with the number of proof attempts), which hold nothing of a test; and it keeps the model's texts and Lean's output for each step in the vault as a private record (`sealedvault.put`, say `proofs/<task>-<attempt>`), since a translation holds the change's code and Lean's output may quote it. A $0 fixture shows it: the stored-reply judge of `auditor/tests/test_proofs_of_new_functions.py` with a translation Lean refuses must give `steps.translation` `Refused` in the open result and Lean's message in the private record.
2. **Give the translation and the statement the tries the proof has.** `prove.translate`, and `prove.state`, ask again up to `attempts` times, each later prompt holding Lean's output for the text before, as `find_proof` does. A $0 fixture shows it: stand-in replies of a `String.trim` translation then the dry check's translation must reach `Translated` and `Proved`, where today they end `Refused` and `PropertyTested`.
3. **Name the Lean in the translate prompt.** Say it is Lean 4.36.0 core with no Mathlib. A $0 fixture can only show that the prompt says it, not that a model then writes a text Lean accepts.

After 1, a second judge on the same seal shows the cause for about $0.14 (one more attempt of the task's five; the proofs' spend of this run), and after 2 whether a second try finds the proof.

## What this run cannot show

- Which step refused (above).
- How often a model finds this proof: one run, one rule.
- A rule about the 60-second cap: PR #461 applies it in `api_request`, which cannot be proved (`plan.md`), so the seal chose none about it, as expected.
- A person's answers: q1 got no answer and the shape was agreed by the script.

## Judge again with the auditor of #544

`plan.md`, "Judge again (#544)", has the question, the $1.00 cap and the refusals.

### Stand-in dry check, $0

Run on a Linux VM on 2026-12-08 at commit `ad16e72` (main with PR #548):

```
$ python3 experiments/lean-check-461-2026-12-08/run.py judge-again /var/tmp/lean-check-461/judge-again-stand-in-2 --first-run /var/tmp/lean-check-461/paid --stand-in
judge: exit 0, state Passed, spend_usd 0
```

| Part | Result |
|---|---|
| Setup | Accepted; the first run had used 1 of 5 attempts; the copy's `cap_usd_per_task` 2.15204 leaves exactly $1.00 (`cap_left` printed 1.00000000000000000). |
| Judge | `Passed`, attempts used 2, left 3; edits `Ran`, 16 run; proofs `Tried`, $0. |
| R2 | `Proved`: steps translation `Translated`, statement `Accepted`, search `Found`, comparison `Same`, strength `SaysSomething`; tries translation 2, statement 1, proof 1. Certificate `Proved`, `chosen_from` `AgreedShape`. |
| Private record of the proofs | `Read`, attempt 2; its first translation try holds Lean's "The environment does not contain `String.trim`". |
| The first run's folder | Unchanged: the SHA-256 over its `data`, `main`, `target.git`, `state.json` and `summary.json` files was the same before and after. |

Two refusals were checked at $0, each exit 2 before anything ran: a task with no attempt left (a copy of the first run with `max_attempts` 1: "the task has used 1 of its 1 attempts; none is left"), and a run folder that exists.
The first stand-in run, at `37a9fa1`, read the private record from the wrong folder (`NoRecord`); `ad16e72` reads it from the vault folder, and the result above is that run's.

### Paid run

Run by the orchestrator on a Linux VM on 2026-12-08 with the real model:

```
python3 experiments/lean-check-461-2026-12-08/run.py judge-again /var/tmp/lean-check-461/judge-again --first-run /var/tmp/lean-check-461/paid --foundry-file FILE
```

Its `summary.json`, open result and progress lines are in `judge-again/`; the private record of the proofs stays in the run folder.

| Part | Result |
|---|---|
| Spend | $0.33104 (the proofs), within the $1.00; the task in all $1.48308 of $3.00. |
| Judge | `Passed`, 10 sealed tests in 89 s; attempts used 2 of 5; edits `Ran`, 16 run, 14 noticed, 2 unnoticed (the same two), 134 not reached; proofs `Tried`, 1 rule, 138 s; Lean 4.36.0. |
| R2's steps | translation `Translated` (1 try), statement `Accepted`, search `Found` (3 tries), comparison `Same`, property check `Held`, strength `NotMeasured`: counted 0, dropped 40, not tried 72. |
| R2's level | `PropertyTested`; the certificate's record `state` `Proved`, `level` `PropertyTested`. |
| The proof's tries | 1: refused before Lean, the proof holds `lemma` (`prove.FORBIDDEN_IN_PROOF`); 2: Lean's parse error at a backquote; 3: accepted, on the axioms `propext`, `Classical.choice` and `Quot.sound` only. |

So the #544 auditor answered what the first run could not: the model's translation, statement and proof all held, and the rule stopped at `PropertyTested` only because the strength check measured nothing.

### Why the strength check measured nothing

The model's translation defines four helpers before the function: `pyIsSpace` (Python's whitespace, as a list of 11 code-point tests), `pyStrip` (built on it), `isAsciiDigit` and `digitsValue`.
Its statement says: for every text where `pyStrip s.toList` is empty or holds a character that is not `Char.isDigit`, `_retry_after_seconds (some s) = none`.
The statement names `pyStrip`, so an edit of `pyStrip` or of `pyIsSpace`, which `pyStrip` calls, changes what the statement says, and `measure_strength` drops such an edit without Lean (`_EditReach.AlsoTheStatement`), as it must.
But the limit of 40 alterations (`DEFAULT_MAX_ALTERATIONS`) is applied to the list before those are dropped, and the list is in the order of the text.
`strength_analysis.py` ($0, the record's own translation, statement and proof, the run's head tree and image) counts them (`strength_analysis.out.jsonl`):

| Definition edited | Statement reaches it | Edits |
|---|---|---|
| `pyIsSpace` | yes | 87 |
| `isAsciiDigit` | no | 15 |
| `digitsValue` | no | 8 |
| `_retry_after_seconds` | no | 2 |

All 40 tried were edits of `pyIsSpace`, each dropped without Lean, and the 25 edits that could count were among the 72 not tried.
No alteration failed to translate or compile, no budget or cap stopped the check (138 s, `proofs_state` `Tried`), and none was found equivalent: none was run.
It is our harness, the place where the limit is applied, not the alteration generator's edits and not a limit of Lean.

Measured again at $0 with the same function but the edits the statement reaches left out before the limit: `SaysSomething`, the proof refused on 10 of 24 counted alterations, 1 dropped, 0 not tried.
So with that fix this run's R2 would have been `Proved`.

### The fix (PR #556, #550)

`prove.measure_strength` now leaves the edits the statement reaches out of the list before `max_alterations` is applied and counts them in `dropped`; what counts is unchanged, so a proof that holds for broken code is still never `Proved`.
Replayed at $0 with this run's own translation, statement, proof and rule (copied from the private proof record into `auditor/tests/test_strength_limit.py`) and the real Lean 4.36.0, 1000 inputs, seed 0: before the fix `NotMeasured` (0 of 0, 40 dropped, 72 not tried) and `PropertyTested`; after it `SaysSomething` (refused on 10 of 24, 88 dropped, 0 not tried) and **`Proved`**.
So R2, "A Retry-After that is not a whole number of seconds ... counts as absent", is proved in Lean about PR #461's `_retry_after_seconds` from a real model's texts; no paid run has yet shown a `Proved` level end to end in one judge run.

### The certificate's `state` beside `level`

It does not read correctly.
`state` is what Lean found of the proof about the translation (`lean.ProofState`: `Proved`, `Rejected`, `CheckerMissing`), and `level` is what that says of the change's code; so a record reads `state` `Proved` and `level` `PropertyTested` when Lean accepted a proof that the strength check could not show says anything of the function, which a reader takes as a contradiction.
A clearer form names the Lean outcome for what it is, for example the key `lean_check` with `Accepted`, `Rejected` or `CheckerMissing`, while `verify` still reads `state` in certificates already issued; that changes the certificate's file form, which the server and `verify` read, so it is Arunjay's to decide.
