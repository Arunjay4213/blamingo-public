# conan experiment: running notes

Run directory: a Linux VM `~/blamingo-runs/conan-io__conan/v1`.
Engine checkout: a Linux VM `~/blamingo-conan`, branch `19-conan-experiment` (issue #19).
tmux session: `conan-exp`.
Model `haiku`, agent `claude-code`, default limits (30 turns, $1.00, 900 s per attempt), `--jobs 3`.
Usage cap for all attempts: $10.00.

## Setup decisions

- The a Linux VM clone `~/blamingo` is on the zarr experiment's branch, so this experiment uses its own clone `~/blamingo-conan` to leave it untouched.
- The branch carries a cherry-pick of the zarr branch's commit that hands a workspace's `AGENTS.md` to the agent (`--append-system-prompt-file`), because `--safe-mode` turns off instruction-file discovery and a variant would otherwise reach nothing.
- Variants are applied at the base commit only; conan has no `AGENTS.md` or `CLAUDE.md` in its tree (research notes), to be confirmed for every task before Prove.

## Log

### 2026-11-16 08:52 UTC (02:52 Central): pilot
- `run-set --tasks <first 6 working> --label baseline --max-cost 1.00 --jobs 3`: Completed, 5 of 6 Pass, $0.0503 measured, about $0.0084 per attempt, 28 to 95 s each.
- Checked 20179 by hand: 11 turns, one `blamingo-test` call through the wrapper, a real one-line fix, hidden tests `6 passed`. No errors, no conan containers left.
- Cost per attempt is about 1% of the $1.00 per-attempt limit, so the $10.00 cap does not bind; the brief's attempt counts are kept as written.

### Fairness rule, fixed at 08:58 UTC, before any held-out attempt ran
- `fairness.py` in this folder, sha256 `aa94fd6df0b9eebff8fd5c2f07666c0199bd41f94f63529bfa69549b8602cc6e`.
- Unfair: the hidden tests use an identifier (4+ characters, outside `#` comments) or a string literal (10+ characters) that is on an added line of the gold patch, absent from the base commit's `conan/` and `conans/` source, and absent from the prompt.
- First version did not skip `#` comments and flagged English words from comments; it was changed once, before any held-out result existed.
- The rule is strict on purpose and still flags some plain words in strings (for example 20382 `assumption`), so "fair" is a subset, not an exact list.
- Result: working 30 of 46 fair, held-out 15 of 31 fair. For the held-out set only the yes or no was printed.

### Generic control written at 09:00 UTC, before reading any failure
- `engine/variants/conan-generic.patch`, 26 lines, from conan's `README.md` and the folder tree at develop2 `4d4f32a` only.
- Its "Running tests" line about the task's test command is shared word for word with the diagnosed variant, so the two differ only in content.

### 08:55 UTC: working baseline started
- `run-set --set working --attempts 2 --label baseline --max-cost 1.50 --jobs 3` (86 attempts to run).
- No Validated task's base commit has `AGENTS.md`, `CLAUDE.md` or `.github/copilot-instructions.md` (checked all 77 with `git cat-file -e`), so both variants are new files and apply everywhere.

### 09:10 UTC: baseline round 1 done
- Attempt 1 of all 46 tasks: 23 failed (counting the pilot's 20275), $0.40 measured so far for 46 attempts.
- Read all 23 failures (table in `diagnosis.md`): almost all are `HiddenName` (exact new messages, conf names, parameters), a few `VagueTask`, 3 `AgentError`, no `RepoKnowledge` yet.
- Repeated but harmless agent behaviour: running `test/functional/...` tests that need cmake (they error with "Required 'cmake' tool ... is not available"), and guessing test file names that do not exist (`audit_test.py`, `workspace_test.py`, `install_test.py`, `export_test.py`). Neither caused a failure by itself.

### 09:25 UTC: baseline done
- `baseline`: 44 of 92 attempts passed (48%), 23 of 46 tasks passed at least once, $0.8392 measured ($0.0091 per attempt), no `Errored` attempt.
- Decision point A: 48% is between 15% and 85%, so the normal path applies. The worry that conan is too well known to this model did not show here.
- Only 2 of 46 tasks had attempts that disagree (20202, 20348), so repeat attempts of one task agree 96% of the time under baseline.
- Diagnosis (`diagnosis.md`): 48 failed attempts are 32 HiddenName, 9 VagueTask, 6 AgentError, 1 RanOut, 0 RepoKnowledge, 0 Infrastructure. No cause has 2 tasks behind it.

### Diagnosed variant, decided alone
- Because no cause qualifies, the brief allows only the plain statement of how to run tests. `conan-diagnosed.patch` is 6 lines: the generic file's "Running tests" section, word for word.
- So the held-out arms compare: no file, a 26-line generic overview that contains the same test section, and the test section alone. The diagnosed arm is not built from any failure, and the write-up says so.
- I did not stretch a one-task candidate (reproducing with `TestClient`, from 20422) into a line, because the brief requires 2 tasks.

### 09:29 UTC: Prove started
- `logs/prove.sh` on a Linux VM runs round k = 1, 2, 3, and in each round `heldout-none`, `heldout-generic`, `heldout-diagnosed` with `--attempts k`, so the three arms run close in time and drift (load, time of night, the zarr run sharing the login) hits them alike.
- Then `working-diagnosed`, 2 attempts on the working set. This number is not evidence, since the variant was chosen after reading these tasks.
- Each held-out command has a $0.60 cap; the working check $1.50.

### 12:26 UTC: Prove done
- `prove.sh` ended `ALLDONE`; every command returned 0 and `Completed`, none stopped on its cap.
- Held-out, 93 attempts per arm: `heldout-none` 15 passed, `heldout-generic` 17, `heldout-diagnosed` 17. Per round: 4, 6, 5; 6, 6, 5; 6, 6, 5.
- 26 of 31 held-out tasks gave the same result in every attempt of every arm, so no effect of either file shows.
- `working-diagnosed`: 44 of 92, the same count as `baseline`; 20422 went from FF to PP, 20415 and 20214 from PP to FP.
- Measured spend for the experiment: $5.4893.
- No conan container is left on a Linux VM; the engine removed the conan images at the end of each command.
