# zarr-python: an enforced check (a Stop hook) against a reminder line (issue #192)

**Verdict: cannot tell. The proof was not run. The pilot shows that the hook works as set in real attempts, and what it costs.**

- The main question cannot be answered on the gate at 2 rounds: hook against line has power 0.00, because #190's line already passes 41 of 42 attempts (section 1).
- The pilot also showed that the proof would not fit the $45.00 cap ($48.77 needed by the plan's rule, $39.94 left).
- The orchestrator decided on #192 not to raise the cap and not to run the proof, for the power reason.
- Pilot, 5 held-out tasks x 1 round x 3 arms, 15 of 15 Graded: the hook fired in 5 of 5 attempts and sent 3 of them back (1, 1 and 2 times). Each firing took 21 to 25 s.
- Mean per attempt: cost $0.3023 with neither, $0.3518 with the line, $0.3583 with the hook. Turns 15.6, 18.0 and 18.8. Session time 145 s, 208 s and 259 s.
- Spend: $5.0621 of $45.00.

## Purpose

Arunjay's direction (issue #192): after the reminder line of #190, test an enforced check as a third arm.
The question: on zarr-python's own merge gate, does a Stop hook that runs the repo's checks and sends the agent back until they pass do better than a line in `AGENTS.md` that asks for them?

## 1. Plan

Fixed before any attempt, in this commit, and posted on #192.

| Part | What |
|---|---|
| Tasks | #190's 21 held-out tasks, `../zarr-lint-rule-2026-11/heldout-tasks.txt` (sha256 `549790fa...`), unchanged, 2 rounds |
| Arms, mixed in every command | `stop-none`: no variant. `stop-line`: variant `zarr-lint-rule`, sha256 `ba0a14c0...`, the line of #190. `stop-hook`: no variant, stop check `RepoChecks` (cap 3 sendings back, `engine/README.md`, Stop check) |
| Shared settings | `ContainerShell`, `Prepared`, `claude-opus-5-5`, medium effort, the engine's per-attempt limits (30 turns, $1.00, 1,560 s), `--jobs 2`, commands of 6 tasks (`runs/proof192.sh`) |
| Engine | current `main`; all three arms run fresh; #190's stored arms are not reused, so `stop-none` and `stop-line` are also a replication of #190 |
| Outcome, judged once | Gate (the five checks), with `judge.py`: the engine's unchanged `report.comparison(outcome=Gate)` and `prove.judge` (accept rule 3, at least 20 tasks) for stop-hook against stop-none, stop-line against stop-none, and stop-hook against stop-line |
| Correction | Holm over the three Gate p values. A verdict that rests on the pass-rate test (`PassRateHigherCostNotHigher`, `PassRateHigherCostHigher`, `PassRateLower`) stands only at Holm-adjusted p <= 0.05; otherwise it is `Inconclusive (NotSignificantAfterHolm)` |
| Beside, not judged | hidden tests and TestsAndGate (the same three comparisons, with Holm); cost; turns; how sessions ended; hook firings and sendings back per attempt; attempts sent back the cap's 3 times; gate fails by check; added `type: ignore` and `noqa` lines in `src/` and `tests/` (`beside.py`); a split by authorship |
| Cap | $45.00 on the key in total: pilot at most $7.00, proof the rest |

Two workarounds, said plainly, written when `prove` could not do either; since #157 it can (engine `README.md`, prove):
- `judge.py` calls what `prove` calls, as #190's `judge.py` did, because `prove` then could not judge the Gate or a subset of the held-out set.
  It is not the `prove` command.
  `prove --outcome Gate --leave-out ../zarr-lint-rule-2026-11/heldout-left-out.txt` now judges the same 21 tasks.
- `prove.judge` then required both arms to share every setting, `stop_check` among them.
  `judge.py` checks that the arms differ in no setting but `stop_check`, then gives `prove.judge` a copy of the comparison with the fix arm's `stop_check` set to the baseline's, and prints that it did.
  `prove.judge` now judges a fix arm whose one change is `stop_check` from `None` to `RepoChecks` (decision 166), so `stop-hook` against `stop-none` and `stop-line` against `stop-none` need no copy.
  `stop-hook` against `stop-line` is no fix on a baseline, since the hook arm drops the line's variant, and `prove` refuses it.

### What each comparison can show

From #190's stored Gate shares, with the engine's `prove.power` (`power.py`, `runs/power.txt`):

| Comparison | Baseline in #190 | Power, rule effect (2 lowest tasks never to always) | Power, every attempt passes with the fix |
|---|---|---|---|
| stop-hook against stop-none | 18/42 | 0.13 | 1.00 |
| stop-line against stop-none | 18/42 | 0.13 | 1.00 |
| stop-hook against stop-line | 41/42 | 0.00 | 0.00 |

- So the Gate cannot show the hook beating the line: the line left 1 attempt of 42 to gain in #190. That comparison can give only `PassRateLower` (the hook loses), or an `Inconclusive` that says nothing about a gain.
- Whether the hook does better than the line is then read from the figures beside: hidden tests, cost, turns and `type: ignore` lines. They decide nothing.
- The hook runs the same gate code as the outcome, so a hook arm that ends its turn with the gate failing is one sent back 3 times, or ended by a turn, dollar or time limit.

### Pilot (decision 114), before the proof

- Tasks: 5 of the 21, `random.Random("20261118-issue-192-pilot").sample` (`plan.py`, `pilot-tasks.txt`): 4616, 4410, 4201, 4265, 4179.
- 1 round, the three arms on labels `stop-pilot-none`, `stop-pilot-line`, `stop-pilot-hook`, the same settings, cap $7.00 (`runs/pilot192.sh`). The pilot's attempts are not part of the proof.
- It measures cost and time per attempt and checks the hook in real attempts. Its gate and test outcomes decide nothing, and are reported after the proof.
- The proof starts only if all three hold:
  1. No `stop-pilot-hook` attempt is `Errored(StopCheckFailed)`, no firing is `EngineError`, and every hook attempt that ended its turn has a firing.
  2. A fresh agent reads 2 hook attempts end to end (`reading.py`, seeded, from those sent back at least once) and finds that the hook fired at each stop, sent the agent back with the failing checks, could not be changed by the agent, and treated the arms alike.
  3. The proof fits: 42 x (the sum of the three arms' mean measured pilot cost) x 1.1 + $2.00 (the start rule's room for 2 jobs) is at most $45.00 less the pilot's counted spend.
- If 3 fails, I stop and ask. Rounds cannot be cut: 2 is the fewest the accept rule takes. Arms are not cut either, since that changes the question.

### Known-answer checks, before any attempt

| Check | Expected | Result |
|---|---|---|
| `judge.py --known-answer` on #190's `lint-none` and `lint-rule` | #190's verdict: `Accepted (PassRateHigherCostNotHigher)`, 18/42 against 41/42 | holds (`runs/known-answer-judge190.txt`) |
| `beside.py` on the same labels | the audit's added `type: ignore` lines in `src/`: 2 without the line, 7 with it; #190's gate fails by check and `uv run` pytest counts | holds: 2 and 7; mypy 17, release-note 6, ruff-check 6, ruff-format 6 against release-note 1; 0 and 14 (`runs/known-answer-beside190.txt`) |
| `hook_probe.py`, free, no model, on pilot task 4616 with the real five-check gate | base: `SentBack` (release-note); human change: `Passed`, nothing printed; a type error in `src/`: `SentBack` (mypy, ruff-format, release-note); base: `SentBack`; then `CapReached` with no check run; no API key in the hook's environment; program and spec not writable | holds, `PROBE PASSES`, 12:18 to 12:21 UTC (`runs/probe.log`); each firing with a check took 20 s, 17 s of it mypy |

- The first probe start, at 12:17, reported its own workspace as not sealed: it was under `~`, which holds a `CLAUDE.md`. Agents' workspaces are under `/var/tmp/blamingo-work`, so the probe was moved there and run again. Nothing of the hook was wrong.
- Seen in the probe: when `release-note` fails, the agent is told only the check's name, source and exit 1, because the check prints nothing.

## 2. Pilot result

`runs/pilot192.sh 7.00`, 12:20 to 12:54 UTC, engine `9d50cff`, `Completed`: 15 of 15 cells Graded, none errored, $5.0621 measured, no attempt of unknown cost (`runs/pilot192.log`, `runs/spend-pilot.txt`).
Its gate and test outcomes are not reported. Five tasks at one round decide nothing, and these held-out tasks may serve a later proof.

| Per attempt, mean (`runs/pilot-effort.txt`) | `stop-pilot-none` | `stop-pilot-line` | `stop-pilot-hook` |
|---|---|---|---|
| Cost | $0.3023 | $0.3518 | $0.3583 |
| Turns | 15.6 | 18.0 | 18.8 |
| Session seconds | 145 | 208 | 259 |

- The hook attempt costs 19% more than one with neither, and 2% more than one with the line.
- Its extra time is mostly its firings, 21 to 25 s each, of which 17 s is mypy.
- At 4410 all three arms cost the most ($0.69 to $0.77), and the hook attempt used 29 of its 30 turns.

| Condition | Result |
|---|---|
| 1. The hook ran in every hook attempt | holds: 5 of 5 fired, no `EngineError`, none `Errored`; sent back 0, 0, 1, 1 and 2 times, every last decision `Passed`; 21 to 25 s per firing (`runs/pilot-hook-mechanics.txt`) |
| 2. A fresh reader, 2 hook attempts (4410 and 4265, `pilot-reading/`) | holds: "hook works as set: yes" and "arms treated alike: yes" (below) |
| 3. The proof fits | **fails**: mean cost per attempt none $0.3023, line $0.3518, hook $0.3583; 42 x $1.0124 x 1.1 + $2.00 = $48.77, against $39.94 left of the $45.00 (`runs/fit.txt`) |

- Under condition 3 the plan says stop and ask, so I asked on #192 and started no proof attempt.
- The orchestrator decided there not to raise the cap and not to run the proof: hook against line has power 0.00 on the gate at 2 rounds, so the main question cannot conclude.
- The pilot's five tasks cost more than #190's proof average in every arm: 4410 cost $0.69 to $0.77 in all three. With #190's proof means for none and line ($0.2672, $0.2749) and the pilot's hook-to-none ratio (1.185), the proof is $36.07 expected, $41.68 by the rule, which still does not fit.
- What the reader found, beside the two verdicts:
  - In 4410 the hook caught mypy errors in the agent's new test file, which its own mypy run on `src/` had missed. The agent saw only the last 600 characters of the mypy output and ran mypy itself for the rest.
  - In 4410 the agent added 8 `# type: ignore[...]` lines in its test file, on calls that pass wrong arguments on purpose, as the human test patch also does.
  - In 4265 the hook sent the agent back twice: a mypy fix then broke `ruff-check` (PLC0414). The agent then wrote a `TypeGuard[Any]` helper, which passes both checks but weakens typing; the human change used `# noqa: PLC0414`.
  - The 4410 hook attempt used 29 of its 30 turns. Turns after a sending back count against the same limit.
  - In 4265 the agent ran `python -m mypy`, which the CI lint image makes fail on purpose (`engine/README.md`, Known issues), and concluded mypy was not installed. That is the same in every arm.

## 3. What else could explain it, and what may be stated

- Five tasks are a small sample, and their costs are above #190's 21-task average in every arm. So the cost figures show the size of the hook's extra cost, not a measured effect.
- The two readings are two attempts. They show that the hook works and can change what an agent writes, as in 4265. They do not show how often that happens.

May be stated:
- On zarr-python the engine's Stop hook runs the repo's five merge-gate checks at each stop, sends the agent back with the failing checks, and lets it stop once they pass. This was checked in a free probe and in 5 real `claude-opus-5-5` attempts.
- In this pilot a hook attempt cost about the same as one with the reminder line, and took longer.

May not be stated:
- That an enforced check beats a reminder line, or the reverse, on any outcome.

## 4. What this setup cannot observe

- Whether a maintainer would merge, or any repo rule outside the five checks; a note's number and text.
- The ruff hooks run on the changed files; CI runs them over all files.
- The hook arm is told the gate's output, so after its first stop it knows every check that failed. It is the gate itself, so a hook gate pass is close to true by construction; the question is whether the loop reaches it within the cap and the limits, and at what cost to tests, money and turns.
- 43 of 62 Validated pull requests name an agent, so the ground truth is partly an agent's work.
- These held-out tasks were used in #190 and in earlier experiments.

## Run

On a Linux VM, from this worktree's `engine/` folder, with `export PATH=$HOME/.local/bin:$PATH`.
Logs are in `~/blamingo-runs/stop192/`, with copies in `runs/`; tmux sessions start with `stop192-`.

```
python3 -I ../experiments/zarr-stop-hook-2026-11/plan.py ../experiments/zarr-lint-rule-2026-11/heldout-tasks.txt ../experiments/zarr-stop-hook-2026-11/pilot-tasks.txt
uv run python ../experiments/zarr-stop-hook-2026-11/power.py ~/blamingo-runs/zarr-developers__zarr-python/v1 ../experiments/zarr-lint-rule-2026-11/heldout-tasks.txt
uv run python ../experiments/zarr-stop-hook-2026-11/judge.py --known-answer ~/blamingo-runs/zarr-developers__zarr-python/v1 ../experiments/zarr-lint-rule-2026-11/heldout-tasks.txt 2 lint-none lint-rule
uv run python ../experiments/zarr-stop-hook-2026-11/hook_probe.py ~/blamingo-runs/zarr-developers__zarr-python/v1 zarr-developers__zarr-python-4616
bash ../experiments/zarr-stop-hook-2026-11/runs/start.sh stop192-pilot ../experiments/zarr-stop-hook-2026-11/runs/pilot192.sh 7.00
python3 -I ../experiments/zarr-stop-hook-2026-11/reading.py ~/blamingo-runs/zarr-developers__zarr-python/v1 ../experiments/zarr-stop-hook-2026-11/pilot-reading stop-pilot-hook
python3 -I ../experiments/zarr-lint-rule-2026-11/spend.py ~/blamingo-runs/zarr-developers__zarr-python/v1 stop-pilot-none stop-pilot-line stop-pilot-hook
```

The proof was not run.
If a later run takes it up, it starts with `runs/start.sh stop192-proof runs/proof192.sh <proof cap>`, then `judge.py <run dir> <tasks file> 2 stop-none stop-line stop-hook` and `beside.py` on the same labels.

## Verify

- `judge.py --known-answer ...` prints `verdict: Accepted (PassRateHigherCostNotHigher)` and `The fix arm passed 41 of 42 matched attempts and the baseline 18 of 42`.
- `hook_probe.py ...` ends `PROBE PASSES`.
- `spend.py <run dir> stop-pilot-none stop-pilot-line stop-pilot-hook` prints `measured $5.0621; ...; counted against the cap $5.0621`.

## Contracts

| File | What it is |
|---|---|
| `plan.py`, `pilot-tasks.txt` | the pilot's 5 tasks, drawn with the recorded seed |
| `power.py` | the power of each comparison from #190's stored shares |
| `judge.py` | the three Gate comparisons with the engine's `comparison` and `judge`, and Holm |
| `beside.py` | the figures beside the outcome, hook firings among them |
| `hook_probe.py` | the free probe of the hook on a real task |
| `reading.py`, `pilot-reading/` | the 2 hook attempts the fresh reader read |
| `runs/` | the run scripts and the logs of each step: `probe.log`, `pilot192.log`, `spend-pilot.txt`, `pilot-hook-mechanics.txt`, `pilot-effort.txt`, `fit.txt`, `power.txt` |

## Known issues

- `judge.py` is not the `prove` command (#157), and sets `stop_check` equal for `prove.judge`, as said in section 1. Its three-arm path never ran on data; only `--known-answer` did.
- `engine/README.md`, Known issues, still says that no agent attempt has run with `RepoChecks` and that no stop check has run with the hook checks. Both are no longer true after this pilot. This experiment does not edit `engine/`, so that file's owner should update it.
