# Diagnosis of working-set failures (label `baseline`)

Each failed attempt gets exactly one class.
When more than one applies, the first in this order wins: `Infrastructure`, `HiddenName`, `RanOut`, `VagueTask`, `RepoKnowledge`, `AgentError`.
`HiddenName` wins over the others because a correct fix still fails on it, so no repository change could turn that attempt into a pass.
Evidence comes from the agent's diff, its test calls and final message, and the hidden-test output from grading.

| Task | Attempt | Class | Evidence |
|---|---|---|---|
| 4385 | #1 | HiddenName | The hidden tests import `check_dtype_spec_no_object_codec_v2`, a new helper the issue never names, so they fail at collection. The agent changed nothing: it found `>u1` already accepted (an earlier fix, 4381) and stopped. |
| 4218 | #1 | HiddenName | The hidden tests import `is_regular_1d` from `zarr.core.chunk_grids`, a name the description never gives, and fail at collection. The agent also ended at the turn limit (31 turns) in a 9-file redesign. |
| 4219 | #1 | HiddenName | Correct check, but the hidden test matches the message "Invalid chunk key", which the description does not give; the agent wrote "Chunk key ... does not start with 'c/'". |
| 4466 | #1 | AgentError | Special-cased only the key `()`; the hidden test also needs a full integer index such as `(1, 2)` to return a view, the same copy the issue describes. |
| 4412 | #1 | HiddenName | The hidden test matches "zarr_format=3 array in a zarr_format=2 group", and `test_like_args` calls the private `_like_args` with a new `zarr_format` argument. |
| 4475 | #1 | HiddenName | Its diff matches the gold structure, but its new check raises "Shard is truncated or corrupt: ...", and the hidden test matches "too short to hold its index". That wording is new in the gold patch: `git grep` finds no "too short" under `src/` at the base commit `24ea324`. The phrase is in the task title, which is why `fairness.py` calls the task fair, but the body asks for "a `ValueError` saying the shard is truncated or corrupt", and nothing says which words the test checks. |
| 4475 | #2 | HiddenName | Same as #1: its own wording for the new message; the same 48 hidden tests fail. |
| 4405 | #1 | HiddenName | The hidden tests match "paths overlap", which the description does not give; the agent raised its own message. |
| 4480 | #1 | VagueTask | 5 of the 6 failing hidden tests (`test_sharding_codec_rejects_inner_chunk_size_zero`) check that `ShardingCodec` rejects an inner chunk size of 0 when it is constructed. The issue text asks only for validation of a nested sharding codec and never mentions a size of 0, so the agent did not add that check. The gold fix gets it by calling the existing helper `parse_chunk_shape`, but knowing the helper does not help an agent that was never asked for the behaviour. The sixth failure is the agent's own: it rejected a nested codec after a transpose. |
| 4227 | #1 | AgentError | Changed no source file. It decided the bug was macOS case-insensitivity and only added a test; the real fault is in nesting the flat consolidated keys, which the hidden tests hit with `MemoryStore`. |
| 4206 | #1 | RanOut | Ended at the turn limit (31 turns) on a 7-file change; missed `CacheStore` (in `experimental/`) and the latency behaviour of `LatencyStore`, 6 hidden tests fail. |
| 4412 | #2 | HiddenName | Same hidden message and private signature as #1; also hit the turn limit. |
| 4219 | #2 | HiddenName | Same as #1: correct check, own message ("Chunk key 'c.0.1' does not start with 'c/' for separator '/'") where the test wants "Invalid chunk key". |
| 4227 | #2 | AgentError | Same as #1: no source change, only a new test; concluded the report is a macOS filesystem effect. |
| 4466 | #2 | AgentError | Changed `core/array.py` instead of the buffer's `__getitem__`; the copy the issue describes stays, 2 hidden tests fail. |
| 4405 | #2 | HiddenName | Same as #1: own message where the tests match "paths overlap"; 12 hidden tests fail. |
| 4480 | #2 | VagueTask | Same as #1: the nested validation the issue asks for is there, and the 5 failing tests check the zero-size rejection the issue never asks for. |
| 4206 | #2 | RanOut | Same as #1: turn limit (31 turns), the same 6 hidden tests fail (`CacheStore` sync-IO opt-out, `LatencyStore` latency, wrapper sync methods). |
| 4450 | #1 | AgentError | A long multi-part `ZipStore` fix; the agent did most parts but 6 hidden tests fail (failed-close guard, a used copy of an open writer, unpickling state from an older release). |
| 4288 | #1 | AgentError | Fixed the defaults but kept "explicit `fill_value=None` keeps the source's fill value", although it noticed the `DEFAULT_FILL_VALUE` sentinel that exists to tell "not given" apart from `None`; the test expects `None` to mean what it means in `create_array`. |
| 4385 | #2 | HiddenName | Same as #1: no change made, and the hidden tests fail at collection on the import of `check_dtype_spec_no_object_codec_v2`. |
| 4450 | #2 | AgentError | Same 6 hidden tests fail as in #1 (failed-close guard, used copy of an open writer, unpickling older state); 1 test call. |
| 4382 | #1 | HiddenName | The hidden test `test_all_equal_matches_full_scan` fails with `AttributeError` on the new private helper `_compare_all`; the agent named its helper `_array_equal_leading_axis`. |
| 4408 | #2 | AgentError | Attempt 1 passed. This one added a new `config` check for groups that runs after the store is changed, so `test_overwrite_invalid_keyword_keeps_existing_node[open-group]` finds the existing node gone. |
| 4382 | #2 | HiddenName | Same as #1: `AttributeError` on the private helper `_compare_all` the hidden test calls; 10 hidden tests fail. |
| 4288 | #2 | AgentError | Same choice as #1, stated in its message: it kept explicit `fill_value=None` as "keep the source", although it notes the issue asks for the opposite. |
| 4612 | #1 | VagueTask | The description says "a couple deprecation warnings" without naming them; the agent found and fixed one (`core/metadata/v2.py`), the hidden test checks the other (`storage/__init__.py`). |
| 4612 | #2 | VagueTask | Same as #1. |
| 4402 | #1 | AgentError | Skipped empty keys in `FsspecStore.list_dir` but wrote no HTTP test; `test_list_dir_http_yields_only_children` fails. Its second test call used `-p no:warnings`, which ends in a collection error under this repo's pytest config, so it stopped without a verified run. |
| 4589 | #1 | AgentError | Changed no source file; it decided `longlong` already works and only extended a test, while the hidden dtype tests fail in the same container with `DataTypeValidationError: Invalid data type: uint64`. |
| 4353 | #1 | HiddenName | The hidden test checks which private helper each filesystem call runs through (`_ensure_root`, a name the description never gives); the agent's helpers were `_get` and `_open_root`. |
| 4402 | #2 | AgentError | Same fix as #1 in 5 turns with 1 test call, no HTTP listing test; the same hidden test fails. |
| 4589 | #2 | AgentError | Generalised `_check_native_dtype` to compare kind and width, close to the gold fix, but without checking that the input is a NumPy dtype first, so 38 hidden tests that pass a non-dtype get the wrong error. |
| 4353 | #2 | HiddenName | Same hidden test as #1: it requires specific private helper names (`_ensure_root` and others) for each filesystem call; 4 fail. |
| 4277 | #1 | HiddenName | The hidden tests import `_CODEC_PACKAGE_PREFIXES` from `zarr.registry`, a private constant the issue never names, and fail at collection. |
| 4277 | #2 | HiddenName | Same import error as #1. |

## Counts

33 counted failed attempts on 17 tasks.
The 3 lines of 4206 and 4218 #1 above are of grades made before the `recheck` of 2026-11-17 moved a shared test helper under `src/zarr/testing/` into those tasks' test patch, so they count nowhere (review B3); with them the table had 36 lines on 19 tasks.
The 5 baseline attempts that ended `Errored` (4 `AgentTimeout`, 1 `Interrupted`) are not failures and are not classed.

| Class | Failed attempts | Tasks |
|---|---|---|
| HiddenName | 16 | 4219, 4277, 4353, 4382, 4385, 4405, 4412, 4475 (8) |
| AgentError | 13 | 4227, 4288, 4402, 4408, 4450, 4466, 4589 (7) |
| VagueTask | 4 | 4480, 4612 (2) |
| RanOut | 0 | - |
| RepoKnowledge | 0 | - |
| Infrastructure | 0 | - |

Every task failed the same way in both of its attempts, except 4408 (one Pass, one AgentError).

## Causes behind RepoKnowledge

None.
No failed attempt is left in the class, so no cause has 2 tasks behind it.

The first reading of this table, made during the run, put 4475 and 4480 in `RepoKnowledge` under one cause, `ReuseValidation`: "the repository already had the check or the message, and the agent wrote its own".
The first section of the diagnosed `AGENTS.md` was built on that reading, and the file was frozen and run before the reading was checked.
The check, made for the write-up, shows the reading was wrong for both tasks:

| Task | What the first reading said | What the task data shows |
|---|---|---|
| 4475 | The base code already has the message "The stored shard is too short to hold its index". | The gold patch adds that message. Nothing under `src/` at the base commit has it. |
| 4480 | The agent should have called the existing helper `parse_chunk_shape`. | The helper exists at the base commit (`src/zarr/core/common.py`), but the failing tests check a behaviour the issue never asks for. |

Under `working-diagnosed` both tasks failed both attempts again, with the same hidden tests failing.
In 4475 the agent followed the file, searched, and reported "The condition had no existing message to reuse in `src/zarr/`", which is true.

## Test-running problems seen in the test calls

These did not decide a failure on their own, so they are not a class, but they cost attempts time or a verified run.
The diagnosed `AGENTS.md` covers them as "how to run tests", which the brief allows without a cause.
The attempt columns list examples seen while reading, not full counts; the counts per label are in the write-up, section 2.

| What happened | Attempts |
|---|---|
| `-p no:warnings` makes every module fail to collect ("'filterwarnings' not found in `markers`"), because `pyproject.toml` sets `strict = true` and `filterwarnings = error` | 4382 #1, 4450 #1, 4206 #2, 4402 #1 |
| A guessed test path that does not exist (`tests/test_sharding.py`, `tests/test_chunk_utils.py`) | 4218 #1, 4382 #1 |
| `tests/test_regression/` in a test call: it starts `uv run` scripts that download old zarr releases, and with no network the call ran into the 600 s test limit | 4581 #2 (then `AgentTimeout`) |
| Hypothesis property tests, once with `--run-slow-hypothesis`: four calls of 39 to 169 s | 4377 #1 (then `AgentTimeout`) |
