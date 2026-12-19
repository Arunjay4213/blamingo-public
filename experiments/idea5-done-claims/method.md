Part of #147, idea 5.
Written before any grade or gate outcome is read.

## Claim

When an opus agent ends an attempt by saying it is done, its change often fails the hidden tests or the repo's merge gate, so checking the claim is worth something on its own.
Simplest direct way to see it: classify each stored opus attempt's final message as ClaimsDone, Unsure or GaveUp, then count how many ClaimsDone attempts are graded Fail.

## Data

Every stored Graded attempt with model `claude-opus-5-5` under `~/blamingo-runs/<repo>/v1`, any label.
Inventory, read from model, label and state only: MadHacks 31, cloud-custodian 93, zarr-python 189, moto 0 (moto has only haiku attempts, so it cannot be measured).
The final message is `agent_output.result` on the attempt record (the session's result line, which is the last assistant text); the transcript's last main-session text block is the fallback.
All 313 have `agent_output.result`.
The gate is recorded (`gate_check`) only on zarr-python.

## Method

1. A fixed mechanical rule (`classify.py`, regular expressions over the final message), no model calls.
   - GaveUp: the agent says it could not do the task or stopped without a working change.
   - Unsure: it says the change is made but states doubt about its own change: not verified, could not run tests, a part left undone, a failing test it did not explain as unrelated, "may not", "not sure".
   - ClaimsDone: it says the change is made and states no such doubt. A failure the agent calls pre-existing or unrelated still counts as ClaimsDone, because the agent still claims its own change is done.
2. Figures, per repo and pooled:
   - share of ClaimsDone attempts graded Fail (hidden tests);
   - zarr-python only: share of ClaimsDone attempts whose `gate_check.state` is `Failed`, out of those with `Passed` or `Failed`, by check and by label group (`note-none*` against `note-rule*`, others);
   - zarr-python only: share failing the tests or the gate;
   - the same restricted to tasks where at least one opus attempt passed the hidden tests, so a failure is not only a task no agent passes from its statement;
   - MadHacks: also the mean TestShare (share of the fixed tests passed) of ClaimsDone attempts, because there whole-feature tasks fail as a whole.
3. What the agent verified, from `shell_calls` (not from what it says): ran any test (an output with a pytest summary line that counts passed or failed tests), ran the whole suite (a pytest command with no test path, or only the top test folder, and no `-k`), and whether its last test run had no failed or errored test.
   From the message: whether it says tests pass.
   Reported for false ClaimsDone attempts against true ones.
4. Intervals: 95% bootstrap over tasks (attempts of one task are not independent), 10,000 resamples, seed 147.

## Pass condition (fixed now)

- Classifier check: on 20 attempts drawn at random (seed 147) from zarr-python and MadHacks, my labels, written blind to the classifier's output and to the grades, agree with the classifier on at least 18. Below that the verdict is "cannot tell".
- Works: on cloud-custodian and zarr-python pooled, the share of ClaimsDone attempts that fail the hidden tests is at least 20%, its interval's lower end is at least 10%, and the share is at least 10% on the tasks where some opus attempt passed.
- Does not work: that pooled share is below 10%.
- Otherwise: cannot tell.
- The gate figure on zarr-python is judged with the same thresholds as a second, separate verdict.
- MadHacks is reported apart and is not in the pooled figure: `engine/README.md` (TestShare) says no attempt there passes all hidden tests, so its share would be near 100% by construction.

## Known-answer check, run first

1. 12 made-up final messages, 4 per class, including hard ones (done, with an unrelated pre-existing failure: ClaimsDone; done but could not run the tests: Unsure; a partial change with "I was unable to": GaveUp). The rule must classify all 12 right. They are in `known_answer.py`, written before the rule.
2. Gold: for every Validated task of the three repos, a synthetic attempt with a ClaimsDone message, the outcome of the task's GOLD validation and, on zarr-python, the gate outcome of the human change for each check that applies. The counting code must count none as a false claim. The mirror (same records graded Fail) must count all of them, so the check cannot pass by counting nothing.
If either fails, I stop and report.

## What the setup cannot observe

- Whether a hidden-test failure means the change is wrong. The hidden tests can check names or behaviour the statement does not state, and the agent never sees them. The restriction to tasks some opus attempt passed is the check against this.
- Whether a human reviewer would accept the change.
- What the agent would say if a human asked it again; only one final message per attempt.
- One model and one harness: Claude Code, headless, with no human to ask, where ending with a summary may be the default style.
- moto: no opus attempts. The gate: zarr-python only. Some zarr-python arms state the release-note rule and some do not, so gate failures are split by arm.

## Development and evaluation

- The rule is written by reading only cloud-custodian final messages (text, no grades).
- It is frozen by a commit of `classify.py` before any zarr-python or MadHacks final message or any grade is read. That commit's time is the proof of order.
- Then the 20 blind hand labels are committed, then the classifier output for them is compared, then grades are read.
- If the rule falls short on cloud-custodian, a model classifier (`claude-sonnet-5-5`) would replace it, with its prompt frozen on cloud-custodian. Cap: $3.00 of model calls if that happens, else $0.

Folder: `experiments/idea5-done-claims/`.
