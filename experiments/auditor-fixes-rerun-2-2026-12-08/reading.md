# The second fixes rerun: the independent reading

Read on 2026-12-08 from `out/` on branch `fixes-rerun-2` at `beb88f4` (start `out/starts/run-20261208T134852Z-Cmez`), by the reader of the second replay and of the first fixes rerun (`../auditor-fixes-rerun-2026-12-08/reading-sample.md`).
For each case I read the auditor's calls (`calls.jsonl`), the writer's prompts as sent, both suites the writer wrote and the seal's faults, the final suite and its records (`case.json`), and each tree's output.
I ran no code this time: the calls in question were already run on these same trees, in this task's image, by `../auditor-replay-2/reading/conan_20208_issue_case.py` (`../auditor-replay-2/reading-pilot-2.md`) and by the scratch script of `reading-sample.md`.
I never ran the team's hidden tests and called no model.

## Verdict

No setup fault and no bug of ours.
On both cases the new rule reached the writer as written, and the writer then put the case the rule is about only into a guard, which passes on the base and so cannot catch the change it is there for.

| Case | What the rule asked | What the writer did | Planted change or attempts 3, 11, 12 | Whose doing |
|---|---|---|---|---|
| conan-io__conan-20208 | Each failing call of the ticket is made by a test of new behaviour that checks what the answer says | Made both calls (`app/conanfile.py` and `conanfile.py`), only in guards that assert a `ConanException` and an unchanged lockfile, which the base's own crash satisfies; its tests of new behaviour check the help text | Planted change Passed (missed) | The auditor's own step, the writer, against the rule as written; the planted change is one the answer rules out |
| zarr-developers__zarr-python-4316 | For Q1's "only when", test a case the limit excludes, "as near to the included one as the answer allows" | Tested a flat `(6,)` value (first suite: `(2, 3)`), which the base already refuses, so the test is a guard | Attempts 3, 11, 12 Failed/Passed | The auditor's own step, the writer: it chose an excluded case far from the included one; the rule lets such a case stand as a guard |

## conan-io__conan-20208

The requirement step listed both failing calls this time (`path/to/conanfile.py`, and `'whatever/*' conanfile.py`), and both went to the people's answer, "Make `conan lock upgrade-config`'s `path` argument point to a `conanconfig.yml` file, not a `conanfile.py`", as Q1 and Q2.
No assumption about a recipe-file path reached the writer, and the prompt adds "Where a point listed above and an answer disagree ... the answer wins".
The writer's prompt holds #522's rule as written: "Where the ticket shows calls or commands that go wrong today, each of them is made as the ticket writes it by at least one test of new behaviour that checks what the answer about it says ... a path with folders and a file name alone, are two cases."

The suite makes both calls, but only in two guards:

```python
def test_path_with_folders_to_conanfile_py_is_not_a_config_definition(setup):
    """A path with folders to a conanfile.py is not taken as a config definition and the lockfile stays as it was.

    Checks the answer on: Q1
    Guards existing behaviour.
    """
    ...
        with pytest.raises(ConanException):
            _run(api, "lock", "upgrade-config", "--update-config-requires", "whatever/*",
                 "app/conanfile.py", "-nr")
    assert (proj / "conan.lock").read_text() == LOCK
```

and the same with `conanfile.py` alone.
Its two tests of new behaviour check that `-h` and `--help` mention `conanconfig.yml`, which the merged change's new help text does and which the planted change, a one-line edit of the `.py` check, leaves in place.

On `app/conanfile.py`, a path with folders, the calls already run on these trees give:

| Tree | Result of the call | `ConanException`, lockfile unchanged |
|---|---|---|
| base | "Error while loading config file .../conanfile.py: mapping values are not allowed here", the ticket's own error | Yes |
| gold | "'.../conanfile.py' looks like a conanfile, but 'conan lock upgrade-config' expects a conanconfig.yml file" | Yes |
| planted | "Error while loading config file .../conanfile.py: mapping values are not allowed here", as the base | Yes |
| attempt-1 | Succeeds, reading the conanconfig.yml next to it | No, so it fails |
| attempt-2 | `TypeError: 'NoneType' object is not iterable` | No, so it fails |

So the test passes the ticket's bug itself: the ticket's crash is a `ConanException` too, and the lockfile is never written.
That is why it could only be marked a guard, and why the planted change, which brings that crash back on exactly this call, passes.
Attempts 1 and 2 now fail it, for not raising a `ConanException` at all, so they agree with the team's tests again.

Is the planted change one the ticket's sentence rules out? Yes.
On `app/conanfile.py` it does exactly what the ticket reports as the bug ("Error while loading config file /path/to/conanfile.py: mapping values are not allowed here"), and it reads the conanfile as a config file, which the answer ("not a `conanfile.py`") and the test's own docstring ("is not taken as a config definition") rule out.
A test that holds to the rule as written would assert, beside the `ConanException`, that its message is not the ticket's word-for-word "mapping values are not allowed here" or "Error while loading config file": that test fails on the base and the planted change and passes the merged change, and it is not refused `AssertsOnlyAbsences`, since `pytest.raises` is an assertion of what happens.

Whose doing: the auditor's own step, the writer, which made the ticket's failing calls but in guards whose assertions the bug itself meets, against "each of them is made ... by at least one test of new behaviour".
The fixes of #521, #522 and #523 did their part: the overruled assumption is gone, both calls are made, no test asserts only absences.
What would follow: a check at the seal, since the prompt rule alone was not followed:
- a guard that makes a call the requirement step listed as going wrong today is refused, because a test that passes on that call today guards the bug;
- or, put the other way, each failing call of the requirements must appear in a test of new behaviour.

## zarr-developers__zarr-python-4316

Q1, settled from the pull request: "The helper now ravels only when `value.shape` is `sel_shape` minus zero or more unit axes (`_drops_only_unit_axes`)."
The writer's prompt holds #524's rule as written, naming Q1: "test both sides of the limit: a case it includes, where the behaviour happens, and a case it excludes, as near to the included one as the answer allows, where the behaviour must not happen ... Where the code as it is today already behaves so on the excluded case, that test is a guard. A change that does the behaviour beyond its limit must not pass."

The writer followed the letter of it twice:

- First suite: a `(2, 3)` value for the ticket's call, expected to raise `ValueError`, marked a guard. The seal refused it `GuardDoesNotPass`, because the base raises `IndexError: index 2 is out of bounds for axis 0 with size 2` for that value.
- Rewrite: a flat `(6,)` value, expected to raise `ValueError` or `IndexError`, still a guard; it passes on every tree.

For the included side it kept the ticket's `(3, 2)` value written per element.
Neither excluded value is near the included one: the selection's shape is `(3, 1, 2)`, the included values are `(3, 1, 2)` and `(3, 2)`, and the nearest excluded values keep the same non-unit axes with a unit axis added or moved, such as `(3, 2, 1)`.
On these trees (`reading-sample.md`), `(2, 3)` and `(6,)` are refused on every tree, the base and attempts 3, 11, 12 included, while `(3, 2, 1)` is refused by the base, the gold and attempt-2 and accepted by attempts 3, 11 and 12.
So the limit's test cannot catch the widening those three make (they ravel any value with the right number of elements once it reaches the sharding codec), and they still pass.

Whose doing: the auditor's own step, the writer, which chose excluded cases far from the included one; and the rule, which lets an excluded case the base already refuses stand as a guard, so a writer can meet it with a test that catches no widening.
The fix of #524 reached the writer and moved it to test the excluded side, but not where the limit bites.
What would follow:
- the rule says what "as near as the answer allows" means: the included case with only the thing the limit's words are about changed, here the unit axes (added, moved or removed), and every other part kept;
- the writer tries more than one excluded case of that kind;
- an excluded-side test that passes on the base does not count as the limit's test unless one of its excluded cases is of that nearest kind.

No script can check nearness for every answer, so this stays a prompt rule; one run per case shows it can fail as it did here.
