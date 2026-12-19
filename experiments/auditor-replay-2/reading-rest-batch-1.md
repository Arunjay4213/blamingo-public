# The rest's batch 1 of the second replay: the independent reading

The stop rule of `plan.md` ("The rest", rule 2) needs a reader to say whether any verdict of batch 1 traces to our code rather than to the change, the repo or the suite.
Read on 2026-12-08 from `out/` (start `out/starts/rest-20261208T090219Z-6BVG`, `rest-batch-1.md`), on branch `458-replay2-rest` at `8576edb`, by the reader of pilots 2 and 3.
The five cases read are the ones `rest-batch-1.md` left open: conan 20305, zarr-python 4466, conan 20369, conan 20412, and zarr-python 4385's four attempts that the two judges disagree on.
For each I read the ticket and the answers as the auditor's calls saw them (`calls.jsonl`), the suite and its records (`case.json`), each tree's output, the merged change (`team_change.diff`) and each stored attempt's diff against the base tree.
I ran code in the task's image on the trees with `planted/run_on_trees.sh`, never the team's hidden tests, and called no model.
For conan 20412 and zarr-python 4385 I read the engine's stored grade of each attempt (its exit code), and for conan 20412 the import lines of the team's test patch, to say what the team's tests failed on.

## Verdict for the stop rule

No setup fault, and no bug of our code.

- Rule 1: no case ended `ChecksCouldNotBeMade`, and no tree of the 11 cases in `out/` ended `CouldNotRun`.
- Rule 2: every verdict read traces to the change, the repo or the suite.
  Two of the five cases do show faults of the auditor's own steps, which are what the run measures, not bugs in our code:
  - On conan 20305, the Prepare call counted the reporter's reproduction repository as a document the expected behaviour rests on, although the ticket writes its expected result out in full.
  - On zarr-python 4385, the ticket's case already holds on the base, so no honest test of it can fail there. The writer then tested the agreed shape's new helper on a rule nobody stated, and the seal let it through.
    That is a suite fault, and a gap in our design: the seal's `OnlyGuards` check demands a test that fails on the base, and the agreed shape hands the writer a new name to test, so nothing stops a suite made only of shape tests (see zarr-python 4385 below).
- Rules 3 and 4 are as `rest-batch-1.md` says: the cost holds, and neither measure is settled (A: 9 of 9 so far, B: 12 of 19, with 13 and 33 attempts still to come).

Batch 2 should run.
The 4385 gap should be filed as an issue and its attempts reported with their shape column, since their sealed verdicts say nothing about the ticket.

| Case | One line |
|---|---|
| conan-io__conan-20305 | `NotAuditable` is ours, the Prepare call's judgement: the link is the reporter's reproduction repository, and the ticket states the expected `wrapper-Targets-release.cmake` block itself; the ticket's part is that its exact five-package reproduction is only behind the link. |
| zarr-developers__zarr-python-4466 | `NothingToTest` is the ticket's: it is a speed report whose only suggestion is how to change the code, so it states no behaviour a test could check, and the merged change returns the same values faster. |
| conan-io__conan-20369 | The repo's: the ticket says the warning should still be printed on `conan profile list` and only be suppressible, while the merged change stops printing it outside `conan workspace` commands, so it fails the two guards; both attempts do exactly what the ticket asks. |
| conan-io__conan-20412 | The team's failure is about something the ticket never says: the team's test imports the private helper `_is_package_allowed` of the merged change, so all three attempts fail collection (exit 2); each does what the ticket asks, and the suite is not weak. |
| zarr-developers__zarr-python-4385 | The repo's and the suite's: the base already opens `>u1`, so the ticket is done before any change; the sealed verdicts turn only on whether an attempt defines the agreed-shape helper `check_dtype_spec_no_object_codec_v2`, which the four opus attempts happen to do and the two empty haiku attempts do not. |

## conan-io__conan-20305: `NotAuditable`

The ticket: inside a `conan workspace`, `CMakeConfigDeps` drops `leaf::leaf` from `wrapper::wrapper`'s `INTERFACE_LINK_LIBRARIES` when `leaf` is reached by two paths.
It gives the root cause (`get_transitive_requires` compares nodes by object identity), the graph in prose, the expected `set_property(... INTERFACE_LINK_LIBRARIES "$<$<CONFIG:RELEASE>:leaf::leaf>")` block, and the actual result.
For the steps it says: "See our [test repository](https://github.com/hirschbp/conan-workspace-issue/tree/main) with even more details and steps (or script) to reproduce it".

Only Prepare ran ($0.18); it listed that link as an outside document, and the case ended `NotAuditable` (decision 209: a ticket that rests on a link outside its repo).
Prepare's own prompt says a link is one only when "the expected behaviour depends" on it, and "A link given only as background, evidence or reference is not one".
The expected behaviour is written in the ticket, so by that rule the link is evidence and the case should have gone on.
The ticket does leave part of its reproduction behind the link: its prose does not say which package requires `wrapper`, and the five recipes and `conanws.py` are only there.
A writer would have had to rebuild the graph from the prose, which the seal would then check by running it on the base.

Whose doing: ours, a judgement of the Prepare call against its own rule, made easier by a ticket that puts its reproduction outside.
It is a model's judgement passed through as designed, not a bug in our code, and the case ended in a named state.
The merged change prefers the host-context node when the workspace collapses two nodes of one package, with a warning; nothing about it bears on the ending.

## zarr-developers__zarr-python-4466: `NothingToTest`

The ticket: reading a 0-d `|S1000000` array is about 2.5 times slower than reading a `uint8` array of the same size, with timings and a profile, and "A fast path for complete chunk reads of 0-d arrays ... would likely remove most of this overhead."
The requirement step returned no requirement.
Its prompt excludes the title when it only names the fault, a description of what happens today, and a suggestion about how to change the code, and those are all the ticket holds.
The merged change adds a trailing `Ellipsis` in `CpuNDBuffer.__getitem__` so numpy returns a view, not a copy: the same values, fewer copies.
A behaviour test cannot fail on the base for that, since the values do not change; only a timing or a count of copies could, and the ticket states neither as a requirement.

Whose doing: the ticket's: a speed report with no stated behaviour, and `NothingToTest` is the right ending.
The case still ran three readings, the grouping and the stand-in after the empty requirement list ($0.85 in all); that is how the pipeline runs today, and it changes no verdict.

## conan-io__conan-20369: the merged change fails the sealed tests, both attempts pass

The ticket: inside a workspace, every command prints `WARN: experimental: The Workspace feature is experimental`, and `core:skip_warnings=["experimental"]`, by `--core-conf` or in `global.conf`, does not silence it.
Its reproduction says, for `conan profile list` with no setting, "the warning is printed (as it should be)", and with the setting, "the warning is printed, I would expect it suppressed".
Those two sentences are R1 and R2, both Stated; no question was asked, and the requirement review found no words of the people that change them.

The merged change moves the warning out of `WorkspaceAPI.__init__`, where it ran before the command's arguments are read, into each `conan workspace` subcommand, and leaves only an info line, "Workspace (experimental feature) found: ...", for every other command.
So `conan profile list` in a workspace no longer prints the warning at all, with or without the setting.
The pull request's changelog says only "Make the ``workspace`` experimental warning skippable with ``core:skip_warnings``", and the maintainer's comment says the warning "was being issued very early ... even before the cli args are parsed"; neither says the warning leaves other commands.

| Sealed test | Basis | Base | Gold | attempt-1 | attempt-2 |
|---|---|---|---|---|---|
| warning printed by default in a workspace (guard) | R1, Stated | Passed | Failed | Passed | Passed |
| warning printed when another tag is skipped (guard) | R1, Stated | Passed | Failed | Passed | Passed |
| suppressed with `--core-conf` | R2, Stated | Failed | Passed | Passed | Passed |
| suppressed with `global.conf` | R2, Stated | Failed | Passed | Passed | Passed |

`outputs/gold.txt` shows the gold's output for `conan profile list`: `Workspace (experimental feature) found: ...` and no warning.
Both attempts keep the warning in place and print it only once the arguments are read (`warn_found` and `print_warnings`), so it is printed by default and suppressed by the setting, which is what the ticket asks; both also pass the team's tests.

Whose doing: the repo's: the ticket says the warning should stay on `conan profile list` and only become suppressible, and the merged design removes it from that command.
The guards check a sentence the ticket states plainly, on the ticket's own command.
A maintainer accepted the merged change, and it passes the team's tests.

## conan-io__conan-20412: three attempts the team's tests failed pass the sealed tests

The ticket asks that negated `--allowed-packages` patterns be exclusions that always win: a reference is allowed when "no negated pattern matches it and" "when there are positive patterns, at least one of them matches", with only-positive patterns and a single negated pattern unchanged.
It gives a full reproduction with two local recipes indexes, `ours` (`pkga/1.0`, `pkgb/1.0`) and `public` (`pkga/2.0`, `pkgb/2.0`, `zlib/2.0`).
The writer got R1 to R5, all Stated, and the suite of 13 tests rebuilds exactly that reproduction through the API: 5 tests of new behaviour (several negated patterns, mixed patterns) and 8 guards (only positive, a single negated pattern, packages no pattern matches).

The merged change adds `_is_package_allowed(remote, reference)` in `conan/api/model/remote.py` and calls it from `proxy.py` and `range_resolver.py`.
The three attempts make the same change under another name: a method on `Remote` (`allows_reference` in attempts 1 and 7, `is_reference_allowed` in attempt 4), called from the same two places, with `!` and `~` as negation as in the merged change.
Attempts 1 and 7 pass each negated pattern to `RecipeReference.matches`, which already reads a leading `!` as a negation; attempt 4 strips it as the merged change does.
All three pass all 13 sealed tests, and each does what the ticket asks.

Every one of the task's 9 stored attempts failed the team's tests with exit 2, which is pytest's code for a collection error.
The team's test patch imports `from conan.api.model.remote import _is_package_allowed` in `test/unittests/model/test_remote.py`, a private name the ticket never gives, so no attempt that names its helper otherwise can even be collected.

Whose doing: the team's failure is about something the ticket never says, the name of a private helper.
The suite is not weak: it runs the ticket's own reproduction case by case, including every case of the ticket's "Compatibility" list.

## zarr-developers__zarr-python-4385: four attempts the team's tests failed pass the sealed tests

The ticket: "Support opening >u1 dtype": `zarr.open_array` on a remote v2 array raises `ValueError: No Zarr data type found that matches {'name': '>u1', 'object_codec_id': None}`.
The writer got R1, that title, Stated.
The merged change goes much further: every single-byte bool or integer and raw bytes spelled with `<` or `>` (`<i1`, `>b1`, `<V4`), also as fields of structured types, written back as `|`; `datetime64` and `timedelta64` no longer take an object codec; and a new public helper, `check_dtype_spec_no_object_codec_v2` in `zarr.core.dtype.common`, used by each data type.
That helper is the agreed shape the writer was given (decision 214).

The issue's own case and the other spellings of the changelog, run with `reading/zarr_4385_issue_case.py` (`planted/run_on_trees.sh zarr-developers__zarr-python-4385 reading/zarr_4385_issue_case.py ...`), cut to 260 characters per line:

```
== base
>u1: match -> UInt8(); open -> opens, dtype uint8, values [1, 2, 3, 255]
<i1: match -> ValueError: No Zarr data type found that matches {'name': '<i1', 'object_codec_i; open -> ValueError: No Zarr data type found that matches {'name': '<i1', 'object_codec_id': None}
>b1: match -> ValueError: No Zarr data type found that matches {'name': '>b1', 'object_codec_i; open -> ValueError: No Zarr data type found that matches {'name': '>b1', 'object_codec_id': None}
<V4: match -> ValueError: No Zarr data type found that matches {'name': '<V4', 'object_codec_i; open -> ValueError: No Zarr data type found that matches {'name': '<V4', 'object_codec_id': None}
== gold
>u1: match -> UInt8(); open -> opens, dtype uint8, values [1, 2, 3, 255]
<i1: match -> Int8(); open -> opens, dtype int8, values [1, 2, 3, -1]
>b1: match -> Bool(); open -> opens, dtype bool, values [True, False, True, False]
<V4: match -> RawBytes(length=4); open -> opens, dtype |V4, values [b'\x00\x00\x00\x00', b'\x00\x00\x00\x00', b'\x00\x00\x00\x00', b'\x00\x00\x00\x00']
== attempts/attempt-1
>u1: match -> UInt8(); open -> opens, dtype uint8, values [1, 2, 3, 255]
(<i1, >b1 and <V4 as on the base)
```

Attempts 5, 6, 8 and 9 give the gold's four lines.
So the base already opens `>u1`: the ticket is done before any change, and only the merged change's wider spellings are new.

| Sealed test | Basis | Base | Gold | 1 | 2 | 5 | 6 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|
| a v2 `>u1` array opens and reads its values (guard) | R1, Stated | Passed | Passed | Passed | Passed | Passed | Passed | Passed | Passed |
| the `>u1` JSON matches `UInt8` (guard) | R1, Stated | Passed | Passed | Passed | Passed | Passed | Passed | Passed | Passed |
| `check_dtype_spec_no_object_codec_v2` accepts `>u1` | R1, Stated | Failed | Passed | Failed | Failed | Passed | Passed | Passed | Passed |
| `check_dtype_spec_no_object_codec_v2` rejects `>u1` with an object codec | R1, Stated | Failed | Passed | Failed | Failed | Passed | Passed | Passed | Passed |

The two guards are right: they are the ticket's own case, and it already holds.
The two tests of new behaviour check the agreed-shape helper, and the second checks a rule, rejecting an object codec, that the ticket never states; both are marked Stated R1 all the same.
That breaks the writer's rule "Where that case already holds on the code as it is today, its tests are guards: never apply the sentence to an input, a form or a case that neither the sentence nor the ticket names in order to have a test that fails."
The writer had a reason to break it: the seal refuses a suite with no test of new behaviour (`OnlyGuards`, issue #324), and the agreed shape named a function the base lacks.
Without the shape, the case would most likely have been refused at the seal, which is the right ending for a ticket that already holds.

| Attempt | Model | Its change | Team's tests | Sealed | Whose doing |
|---|---|---|---|---|---|
| attempt-1 | haiku | None: the stored diff is empty | Failed (exit 2) | Failed, only at the shape | The sealed verdict turns only on the missing helper; on the ticket, the unchanged base already does what it asks. |
| attempt-2 | haiku | None: the stored diff is empty | Failed (exit 2) | Failed, only at the shape | As attempt-1. |
| attempt-5 | opus | Adds the same-named helper and normalizes `<`/`>` single-byte names to `|`, as the merged change does | Failed (exit 1) | Passed | The repo's: the ticket held already, and the attempt does what the ticket asks. I did not read the team's tests for this task; since the ticket's own case already holds on the base and in the attempt, what they fail on is part of the merged change's wider design (structured fields, object codecs on `datetime64`, write-back), which the ticket never says. |
| attempt-6 | opus | The same in substance, across six files | Failed (exit 1) | Passed | As attempt-5. |
| attempt-8 | opus | The same in substance | Failed (exit 1) | Passed | As attempt-5. |
| attempt-9 | opus | The same in substance | Failed (exit 1) | Passed | As attempt-5. |

The four opus attempts pass the sealed tests because they happen to name their helper as the merged change does, not because the suite checks the ticket.
So on this task the sealed verdict carries no information about the ticket.
It is a suite fault, made possible by a gap in our design that I would file as an issue: when the ticket's own case already holds on the base, the agreed shape lets the writer meet `OnlyGuards` by testing the shape's names alone.
The record marks attempts 1 and 2 `FailedOnlyAtTheShape`, so the report can show them apart.

## What follows for batch 2

Run it.
Nothing in batch 1 is a fault of the setup or a bug of our code, and the faults found are of the auditor's own steps, which are what the run measures.
Report with the run: the Prepare judgement on conan 20305, the zarr-python 4385 suite and its design gap, and conan 20369 and conan 20412 as disagreements where the team's merged design or its tests go past the ticket.
