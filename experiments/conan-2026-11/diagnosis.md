# Diagnosis of working-set baseline failures

One row per failed task (both attempts read when both failed).
Classes as in the brief: `RepoKnowledge`, `HiddenName`, `VagueTask`, `AgentError`, `RanOut`, `Infrastructure`.
`Fair` is the mechanical rule in `fairness.py`, computed before any result.

| Task | Fair | Class | Evidence |
|---|---|---|---|
| 20275 | no | HiddenName | Agent used the CMakeDeps `_MESSAGE_MODE` pattern the issue points to; hidden test asserts the exact strings `pkg_NOT_FOUND_MESSAGE` and `if(NOT ${CMAKE_FIND_PACKAGE_NAME}_FIND_QUIETLY)`, which the issue does not give. |
| 20336 | yes | AgentError | Agent stopped the re-download with `exists_prev`, but left the cached revision's timestamp old; hidden test checks the cache takes the server's timestamp. The issue does not ask for it; no second task shows the same missing rule, so not counted as RepoKnowledge. |
| 20197 | no | HiddenName | Agent made the empty pattern a warning as the issue asks; hidden tests assert the reworded message "because the selection is empty". |
| 20367 | no | HiddenName | Agent warned through `output.warning`; hidden test asserts a `print("WARNING: Bazel 6.x support is deprecated` line inside the generated `dependencies.bzl`. |
| 20400 | yes | VagueTask | Prompt is a one-line changelog about a docstring; hidden tests need `latest_recipe_revision`, `latest_package_revision` and callers to raise and change error text across 4 test files. Agent changed only the docstring and ran no test. |
| 20414 | yes | HiddenName | Agent changed the signature correctly; hidden tests assert new output "Provider 'myprivate' authenticated successfully", not in the prompt. The fairness rule misses it because the message is an f-string. |
| 20176 | no | HiddenName | Hidden tests use a new `get_ref(folder)` hook on `Workspace`; agent passed remotes to the loader, which fixes the reported error but not the new hook. |
| 20208 | no | HiddenName | Agent mapped a `conanfile.py` path to its folder; hidden tests assert new help text "Path to a conanconfig.yml file" and an error naming both files. |
| 20269 | no | HiddenName | Agent took name and version from `--ref` when not overridden, as the issue asks; gold instead rejects the combination with an exact new message. |
| 20382 | no | HiddenName | Agent made expressions top-level items, which the issue asks; hidden test needs several licenses joined as `(a) AND (b)` with the exact warning "The AND relationship is an assumption". |
| 20452 | no | HiddenName | Agent added a conf `core.cache:database_path`; hidden tests use the new conf name `core.cache:root_database_folder` and a hashed subfolder layout. |
| 20114 | no | HiddenName | Hidden test imports a new constant `CONAN_METADATA_SUBFOLDER` from `conan.internal.paths`; agent built a `.conan` folder under another name, so the module fails to import. |
| 20246 | yes | HiddenName | Agent added `architecture_bits` returning ints and raising on unknown arch; hidden test expects strings `"64"` and `"32"` and `None` for unknown or missing arch, which the prompt does not state. |
| 20297 | yes | VagueTask | Issue only asks to check sources-only packages; agent made the target (as gold does), but hidden test also needs sources passed only to direct dependents, which the issue never mentions. |
| 20305 | no | HiddenName | Hidden tests assert new output messages "Using the visible node" and "Using the host context node" that the issue does not give. |
| 20354 | yes | HiddenName | Agent read the inline `configurations` map, with a `to_conan(configuration=...)` argument; hidden tests call `to_conan(config="release")` and expect `serialize()` to keep a `configurations` key in the gold's shape. |
| 20472 | no | HiddenName | Agent stopped clearing `os.environ` (a fair fix of the race); hidden test needs the gold's design (`trust_env = False`, `REQUESTS_CA_BUNDLE` kept, a new `.netrc` warning). |
| 19404 | yes | AgentError | Agent stopped `conan export` locking python_requires and edited 2 existing lockfile tests to match; gold leaves `export` and changes `create` and `export-pkg` so no partial lockfile is injected. Its own first test run showed the existing tests failing. |
| 20102 | no | VagueTask | Prompt is a user question about release versioning; agent rightly made no change; hidden tests need a new `micro_mode` package_id mode. |
| 20274 | yes | VagueTask | Prompt is "Improve steps output" with an empty body; hidden tests need "Package step for <ref>:" lines. |
| 20337 | no | HiddenName | Agent added `extra_info` keyed by name and a recipe `cpe` attribute; hidden tests pass a new `cpes=` argument and key `extra_info` by name, name/version, full ref, purl and bom-ref. |
| 20347 | no | HiddenName | Agent added objects to `INTERFACE_LINK_LIBRARIES`; hidden tests need a new `<target>_OBJECTS OBJECT IMPORTED` target. |
| 20422 | yes | AgentError | Agent found the cause (host profile `[tool_requires]` applied to the virtual root of `--tool-requires`) and then made no change, saying the decision was too broad. |
| 20202 (#2 only) | yes | VagueTask | Prompt is a feedback-collection issue ("Get Workspace out of incubating"); attempt 1 removed the enable gate and passed, attempt 2 judged that no code change was asked and made none. |
| 20348 (#2 only) | yes | AgentError | Attempt 1 passed; attempt 2 passed the reference everywhere but printed the cache reference instead of `conanfile.py` for a local `conan source`, 3 hidden asserts fail. |

Per-attempt notes:
- In every task that failed both attempts, attempt 2 failed the same hidden tests as attempt 1 (20176 fails one more test of the same new hook), so one class per task holds for both, with one exception.
- 20336 attempt 2 is `RanOut`: it hit the 30-turn limit while debugging its own `TestClient` reproduction test and left `if False and ...` in the fix.

## Counts, per failed attempt

48 failed attempts out of 92 (23 tasks failed both, 2 failed one).

| Class | Failed attempts | Tasks |
|---|---|---|
| RepoKnowledge | 0 | 0 |
| HiddenName | 32 | 16: 20114, 20176, 20197, 20208, 20246, 20269, 20275, 20305, 20337, 20347, 20354, 20367, 20382, 20414, 20452, 20472 |
| VagueTask | 9 | 5: 20102, 20202 (one attempt), 20274, 20297, 20400 |
| AgentError | 6 | 4: 19404, 20336 (one attempt), 20348 (one attempt), 20422 |
| RanOut | 1 | 1: 20336 (one attempt) |
| Infrastructure | 0 | 0 |

## Causes

No `RepoKnowledge` cause has 2 tasks behind it, so no cause counts.

Candidates that were considered and rejected:
- "Any bug from an issue can be reproduced as an integration test with `TestClient`, which runs conan commands in process and can start a local server": only 20422 failed for lack of it (both attempts said they could not run a reproducer, then changed nothing). In 20336 the agent did write such a test. One task, so it does not count.
- "When a cached revision is found again on a server, the cache takes the server's timestamp": only 20336.
- "`create` and `export-pkg` also run the export step": only 19404.
- Agents ran `test/functional/...` tests that need cmake in 6 tasks (20269, 20275, 20297, 20305, 20347, 20348) and guessed missing test file names in 6 (19404, 20269, 20274, 20297, 20348, 20414). Each cost a test call but none caused a failure: every one of those tasks failed for another reason or passed.

What the failures say about conan with this model:
- 16 of the 23 tasks that failed both times need an exact new name, message or parameter the prompt does not give. Conan's tests assert command output text closely, so a correct fix with different wording fails.
- The mechanical fairness rule agrees: unfair tasks passed 2 of 16, fair tasks 21 of 30.
