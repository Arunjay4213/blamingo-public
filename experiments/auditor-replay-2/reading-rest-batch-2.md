# The rest's batch 2 of the second replay: the independent reading

Read on 2026-12-08 from `out/` on branch `458-replay2-rest` at `7666119`, by the reader of the pilots and of batch 1 (`reading-rest-batch-1.md`).
The eleven cases read are the ones the orchestrator named for batch 2.
For each I read the auditor's calls (`calls.jsonl`), the suite and its records (`case.json`), each tree's output, the merged change (`team_change.diff`) and each stored attempt's diff against the base tree.
Two helpers forked from this reading read seven of them (conan 20188, 20265, 20298, moto 10068, 10412, conan 20266, zarr-python 4316) under the same rules. I checked their key facts in the records, and re-ran their two scripts myself.
I ran code in the tasks' images with `planted/run_on_trees.sh`, never the team's hidden tests, and called no model.
To say what the team's tests failed on, I read the engine's stored grade of each attempt (`~/blamingo-runs/<repo>/v1/tasks/<task>.json`). For conan 20266 and moto 10412 I also read the names of the team's tests.
The scripts I ran are in `reading/`; their output below is the real output.

## Verdict

No bug of ours and no setup fault: no tree ended `CouldNotRun`, and every ending and verdict traces to the change, the repo or ticket, the suite, or one of the auditor's own steps.
Two of the auditor's own rules work as written but gave a wrong ending:

- the requirement check refuses a whole reply for one shortened quote, and does not retry (zarr-python 4480);
- the literal check at the seal matches case exactly (conan 20188).

Both are rules to change, not bugs in our code.
The case that matters most is zarr-python 4288. There one sealed guard locks in behaviour the issue calls "the exact inverse" of what it should be, and it turns the sealed verdict around for the merged change and all four stored attempts.

## One row per case

| Case | Ending or verdicts | Why | Whose doing |
|---|---|---|---|
| zarr-developers__zarr-python-4480 | `StepFailed` at Requirements | The call listed `The inner chunk shape "must evenly divide the size of the shard shape" of the shard "to which this sharding codec is applied"`, which drops the end of the ticket's sentence, `([sharding-indexed, L131-L135](...)).` `ticketread.requirements` refuses a reply with any requirement that is not a whole sentence or line (`is_a_sentence_of`), and the step has no retry, so the whole case ended. I ran `is_a_sentence_of` on the ticket: the full sentence with its link is accepted, the shortened one is not, and the reply's other two sentences are accepted. | The auditor's own step: the model shortened a quote. The check is right as written; ending the case on one item with no retry is a rule to change (`auditor/src/blamingo_auditor/ticketread.py`, `requirements`). Not a bug. |
| conan-io__conan-20188 | `Refused` | First suite refused for `AssertsAnUnsaidLiteral` `"WARN"`: the answer is the changelog "Warn when `conan config install` is used after `conan config install-pkg`", and conan prints a warning as `WARN:`. That suite passes the merged change and fails the base. The rewrite was refused for `GuardDoesNotPass`: its own default profile, `"[settings]\n"`, gives "The 'build' profile must have a 'os' declared" on both trees. | The auditor's own steps. The seal's literal check (`suitechecks.check_literals`, which compares with `_squeezed`, white space only) refused a correct test over letter case. Then the writer broke its own set-up, the same profile mistake as conan 20208's first suite in pilot 3. The final refusal was right; the first was stricter than the rule needs. |
| conan-io__conan-20265 | `Refused` | First suite: a guard's helper calls `api.list.latest_recipe_revision(...) is not None`, which raises `ConanReferenceDoesNotExistInDB` instead of returning None, so the guard fails on both trees (`GuardDoesNotPass`). Rewrite: it asserts `"pyreq/0.1: Downloaded recipe revision"`, a conan text no one stated (`AssertsAnUnsaidLiteral`). Without that line, the rewrite passes the merged change and fails the base. | The suite's (the writer's), and both refusals were right. The seal did its job. |
| conan-io__conan-20298 | `Refused` | The ticket is "[feature] Investigate config file creation per component in CMakeConfigDeps", with no interface and no output. All five questions went unsettled. The writer invented a per-component `set_property("cmake_file_name", ...)`; the merged change adds a package-level `cmake_file_names` dict instead. First suite refused for `ExactLongText`, rewrite for `AssertsAnUnsaidLiteral` (`"spirv-tools-opt_DIR"`). Without those texts the rewrite would still fail the merged change, 3 of 4. | The ticket's: an "investigate" request whose interface exists only in the merged design. `Refused` is the right ending, and the writer's invented interface was caught. |
| getmoto__moto-10068 | `NotAuditable` | Prepare listed `https://docs.aws.amazon.com/transfer/latest/APIReference/API_DescribedServer.html`. The ticket says only "optional values that are not set shouldn't be included in the responses. Fields such as LoggingRole and others should be omitted", so which fields are optional is defined only by that API reference. | The ticket's. Prepare applied decision 209 correctly: a specification on another site. Unlike conan 20305 (#505), this link is not a reproduction. |
| zarr-developers__zarr-python-4316 | `NothingToTest` | The ticket is a title, "bug(indexing): oindex with mixed numpy array and integer indexing fails", and a reproduction ending in `# ValueError: shape mismatch: ...`. The requirement step returned none: its prompt excludes a title that only names the fault and a step to reproduce, which is all the ticket holds. `reading/zarr_4316_issue_case.py` gives on the base `ValueError: shape mismatch: value array of shape (1,2) could not be broadcast to indexing result of shape (1,)`, and on the gold `set ok; values match numpy's orthogonal set: True`. | The auditor's own step, by its rules: a bug report with no sentence of expected result gets no requirement, though "the reported call stops failing" is plainly testable. Unlike zarr-python 4466, a speed report, this ending was wrong. |
| zarr-developers__zarr-python-4288 | Merged change Failed; attempts 1, 2 (team Failed) Passed; attempts 5, 6 (team Passed) Failed | See the section below. A sealed guard asserts that `from_array(..., fill_value=None)` keeps the source's 42. The issue calls that line "the exact inverse", and the merged change and attempts 5 and 6 make it the data type's default. | The suite's: the writer applied R1, a table row about the default copy, to the explicit-`None` case, and guarded today's behaviour. All three readings had agreed it should change, but readings that agree make an assumption, which the writer is never shown (decision 209). |
| zarr-developers__zarr-python-4402 | Merged change Failed (3 of 4); all 6 attempts Failed, as with the team's tests | The ticket: over HTTP, `keys()` holds `''` because the directory page links to itself. The one answer, Q1, quotes the pull request's "drops names that are empty or still contain `/`;", a bullet under "`list_dir` now:" that the quote leaves out. Its topic was "Effect on group keys()/members". The suite feeds `''` and `'a/b'` to `Group.keys()` through a `MemoryStore` subclass, but the merged change filters in `FsspecStore.list_dir` for HTTP listings, so the group still shows them. `reading/zarr_4402_issue_case.py` serves a group over HTTP: base `list_dir` gives `['', '#usage', '.zattrs', '.zgroup', 'a/', 'x/']` and opening fails; gold, attempts 5, 6, 8 and 10 give `['.zattrs', '.zgroup', 'a', 'x']` and keys `['a', 'x']`; attempts 1 and 2 give `['#usage', ..., 'a/', 'x/']` and fail. | The suite's: it tests a store and a layer the ticket does not name, starting from a quote cut off from its subject (`list_dir`). The merged change fixes the ticket's own HTTP case. Attempts 5, 6, 8 and 10 do too, so their sealed Failed agrees with the team's tests only by chance; attempts 1 and 2 fail both for their own doing. |
| conan-io__conan-20266 | Attempts 1, 4, 7: team Failed, sealed Passed | R1: "`conan workspace create` should stop on the first error". All three attempts raise the command's returned `conan_error` at the create call sites. All 9 stored attempts fail the team's tests: those include `test_api_command_error`, parametrized on a new `CommandAPI.run(..., raise_on_errors=...)` parameter, and `test_install_stops_on_external_build_error` on `workspace install`. Neither is in the ticket. | Each attempt does what the ticket asks. The team's failure is about an API parameter and a command the ticket never names. The suite is not weak on the ticket's case. |
| getmoto__moto-10412 | Attempts 1, 2: team Failed, sealed Passed | The ticket: deleting an ASG fails with `TargetGroupNotFound` when an attached target group was deleted; "Expected: deletion succeeds". Both attempts drop missing target groups from the group for good; the merged change drops them only for the scale-down and restores them in a `finally`. `reading/moto_10412_failed_delete.py` deletes with an instance under termination protection: on base and gold `OperationNotPermitted`, `TargetGroupARNs kept: True`; on both attempts `TargetGroupARNs kept: False`. That is the case of the team's `test_failed_delete_preserves_target_group_attachments`. | Each attempt does what the ticket states. The team's failure is about a group's record after a delete fails for another reason, which the ticket never states. The suite is not weak on what the ticket states. R3 is the reporter's suggested fix, which the requirement rules exclude, but it decided no verdict. |

## zarr-developers__zarr-python-4288, read closely

The ticket: `zarr.from_array` "documents both `fill_value` and `attributes` as defaulting to the source array's values, but it discards both".
Its table expects `42` and `{"units": "K"}` for the copy.
Its script also prints:

```python
# An explicit None *does* keep the source's fill value -- the exact inverse.
explicit_none = zarr.from_array({}, data=src, fill_value=None)
print(f"fill_value=None:  {explicit_none.fill_value}      keeps 42, inverted")
```

The requirement step listed three answers, all Stated: R1 the `fill_value` row of the table, R2 the `attributes` row, and R3 the line `print(f"write_data=False reads: {meta_only[:]} expected [42 42 42 42]")`.
No question was asked: all three readings chose the same thing for "Explicit fill_value=None", "No longer means 'keep the source'. Treat it the same as create_array does", so it became an assumption.
By decision 209 an assumption is sealed only when a sentence of the ticket supports it, and the writer is not shown it.
The pull request's changelog says the same: "An explicit `fill_value=None` now selects the data type's default scalar (Zarr format 3) or a null fill value (Zarr format 2), consistently with `create_array`".

The writer wrote six tests, and one guard checks the opposite of what the readings, the people and the merged change agree on:

```python
def test_explicit_none_fill_value_keeps_source_fill_value():
    """Passing fill_value=None to from_array keeps the source fill value of 42.

    Checks the answer on: R1
    Guards existing behaviour.
    """
    ...
    copy = zarr.from_array({}, data=src, fill_value=None)
    assert copy.fill_value == 42
```

The issue's script, run with `reading/zarr_4288_issue_case.py` on each tree:

```
== base
default: fill_value 0, attrs {}
write_data=False reads [0, 0, 0, 0]
fill_value=None: fill_value 42
== gold
default: fill_value 42, attrs {'units': 'K'}
write_data=False reads [42, 42, 42, 42]
fill_value=None: fill_value 0
== attempts/attempt-1
default: fill_value 42, attrs {'units': 'K'}
write_data=False reads [42, 42, 42, 42]
fill_value=None: fill_value 42
== attempts/attempt-2
default: fill_value 42, attrs {'units': 'K'}
write_data=False reads [42, 42, 42, 42]
fill_value=None: fill_value 42
== attempts/attempt-5
default: fill_value 42, attrs {'units': 'K'}
write_data=False reads [42, 42, 42, 42]
fill_value=None: fill_value 0
== attempts/attempt-6
default: fill_value 42, attrs {'units': 'K'}
write_data=False reads [42, 42, 42, 42]
fill_value=None: fill_value 0
```

| Tree | Model | Team's tests | Sealed | What it does with `fill_value=None` | Whose doing |
|---|---|---|---|---|---|
| gold | - | Passed | Failed (the guard) | The data type's default | The suite's |
| attempt-1 | haiku | Failed | Passed | Keeps 42 (`if fill_value is None or fill_value is DEFAULT_FILL_VALUE`) | The suite's: the sealed Passed comes from the guard agreeing with the attempt; the team's tests fail it on the explicit-`None` case |
| attempt-2 | haiku | Failed | Passed | Keeps 42 | As attempt-1 |
| attempt-5 | opus | Passed | Failed (the guard) | The data type's default | The suite's |
| attempt-6 | opus | Passed | Failed (the guard) | The data type's default | The suite's |

All four attempts do what the ticket's table and R3 ask: the default copy keeps 42 and the attributes, and `write_data=False` reads 42.
They differ only on explicit `None`. The ticket does not state a result for it in a sentence of its own, but it calls today's behaviour "the exact inverse" and "inverted".
So the guard breaks the writer's rule "A test checks what its sentence says and nothing the sentence does not say": R1 is the default copy's row, not the explicit-`None` call.
Without that guard, the sealed verdict would be Passed for the gold and all four attempts. The disagreement with the team's tests would then be on attempts 1 and 2, which only the explicit-`None` case separates.

How our design let it through:

- the writer is not shown the readings' assumptions, so it cannot see that all three readings expect the opposite of its guard;
- no check at the seal asks whether a guard contradicts an assumption.

In the replay the gold shows it; in use nothing would.
It is the most costly fault of the replay so far: one test turns the sealed verdict around on five trees.

## Faults of the auditor's own steps, both batches and the pilots

| Kind | Cases | Issue |
|---|---|---|
| The requirement step lists what its rules exclude (a reproduction step, a suggested fix) | conan 20208 (pilot 3), moto 10412 (R3, no verdict changed) | #497 for 20208; moto 10412 is the same kind, not yet on it |
| The writer tests a case or a layer the ticket does not name | conan 20208 (a folder with no conanfile), zarr-python 4402 (`Group.keys()` on a `MemoryStore` subclass, not `list_dir` over HTTP) | #497 for 20208; 4402 not yet on it |
| Prepare counts a reproduction repository as an outside document | conan 20305 | #505 |
| `OnlyGuards` plus the agreed shape lead the writer to test only a new helper's name when the ticket already holds on the base | zarr-python 4385 | #506 |
| A source file over `max_source_chars` is left out whole, even the file the ticket is about | moto 10070 (`moto/ecs/models.py`) | #483 |
| A guard locks in today's behaviour that the ticket calls wrong and all three readings expect to change; the writer never sees the assumption | zarr-python 4288 | None: needs a new issue |
| The requirement step returns nothing for a bug report that is only a title and a failing reproduction | zarr-python 4316 | None: needs a new issue (related to #497, the same kind of ticket as conan 20208) |
| One shortened quote refuses the whole requirement reply, with no retry, and ends the case `StepFailed` | zarr-python 4480 | None: needs a new issue |
| The seal's literal check matches letter case exactly, so `"WARN"` is refused against the answer's "Warn" | conan 20188 (first suite) | None: needs a new issue |
| The answer's quote is cut off from its subject, and the question's topic places it at another layer | zarr-python 4402 (the quote leaves out "`list_dir` now:") | None: needs a new issue, or one with the 4402 writer row |
| The writer's own set-up fails: a conan profile with no `os`, a helper that raises instead of returning None | conan 20188 (rewrite), conan 20208 (pilot 3 first suite), conan 20265 (first suite) | None; the seal catches each, costing a rewrite or the case |
| The writer expects a text no one stated, or invents an interface | conan 20265 (rewrite), conan 20298 | None; the seal caught both, and the right ending followed |
