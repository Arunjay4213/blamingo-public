# The highest safe `--jobs` for `run-set` on a Linux VM through Foundry (issue #212)

**Chosen `--jobs` by the written rule: 1.**
**Recommended: 4 for `Prepared` zarr-python runs, because every part of an attempt that the agent does not choose stayed within 20% of `--jobs 1` up to 4. The chosen value changes only if the orchestrator changes it on #212.**

- No level hit a time, memory or rate limit: 28 of 28 attempts `Graded(Pass)`, no `finish` `TimedOut`, no `OutOfMemory`, no `api_retry` line, and Azure counted 311 requests, all with status 200.
- The rule's third condition, the median attempt time within 20% of `--jobs 1`, failed at 2 (1.227) and at 4 (1.572) and held at 3 (0.989). With 4 attempts, what the agents chose to do moved the median: at 4 one agent ran the whole suite for 230 s, and at 2 a session worked alone most of the time and was still slower.
- What the agent does not choose stayed within 20% at every level: Grade's run of the hidden tests 0.998 to 1.041 of `--jobs 1`, the gate's mypy 0.988 to 1.007, container start unchanged at 0.3 s, model time per turn 1.009 to 1.16.
- Levels 4, 3 and 2 ran twice. The first pass ran beside other agents' CPU-busy work and level 1 did not, so they were run again on a quiet a Linux VM and the reruns are the ones judged.
- Foundry: a 429 ends `Errored(RateLimited)` and a 529 `Errored(Overloaded)`, never graded, checked with Claude Code 2.1.326 against a stand-in in Azure's error shape (section 4).
- Spend: $5.2469 of the $8.00 cap, 28 attempts.

## 1. Plan

Fixed before any attempt in issue #212 and committed (`c5b3ca3`), with two additions posted on the issue before the runs they name: the sustained command (comment 6987775918) and the rerun of levels 4, 3 and 2 (comment 6988794009).

| Part | What |
|---|---|
| Run | a scratch copy of the stored zarr-python run `v1` (`run.json`, `tasks/`, `mirror.git`) at `~/blamingo-runs/jobs-foundry/` (`runs/copy.sh`); the stored run was only read |
| Tasks | 4466, 4239, 4227, 4455: `random.Random('20261118-jobs-foundry').sample(<the 36 Validated working tasks, sorted>, 4)` (`plan.py`, `tasks.txt`), working set only |
| Arm | variant `none`, `ContainerShell`, one label per level, 1 round |
| Agent | `claude-opus-5-5`, effort `medium`, Claude Code 2.1.326, provider `Foundry`, 30 turns, $1.00 and 1,560 s per attempt |
| Order | `--jobs` 4, 3, 2, 1, each its own `run-set` (`runs/levels.sh`); then 4, 3, 2 again (`runs/rerun.sh`) |
| Start | the first pass waited for a 1-minute load under 3; the rerun for a load under 1.5 and no other agent's container |
| Cap | $8.00 in total; each command's `--max-cost` was what was left |
| Sampler | once a second: load average, available memory, swap, each container's cgroup `memory.peak` against its limit, and every fifth second the running containers' names (`sample.py`) |

Pass rule of a level: no time or memory limit hit (no `finish` `TimedOut`, no `OutOfMemory` end, no container at its memory limit, the host's available memory never under 1 GiB), no `Errored(RateLimited)` or `Errored(Overloaded)`, and the median `wall_seconds` at most 1.2 x that of `--jobs 1`.
The chosen value is the highest passing level with every level below it passing.

## 2. Numbers per level

Levels judged: 1, 2r, 3r, 4r.
Session time per task in order 4227, 4239, 4455, 4466 (`runs/measure.txt`, `runs/measure.json`).

| Level | Command time | Session time per task (s) | Median (s) | Of `--jobs 1` | Turns | Passes the rule | Cost |
|---|---|---|---|---|---|---|---|
| 1 | 858 s | 77, 82, 206, 75 | 79.8 | 1.000 | 14, 10, 21, 5 | yes | $0.7928 |
| 2r | 528 s | 106, 89, 139, 34 | 97.9 | 1.227 | 16, 8, 21, 5 | no, the median | $0.7136 |
| 3r | 742 s | 67, 79, 417, 78 | 78.9 | 0.989 | 15, 8, 20, 5 | yes | $0.7248 |
| 4r | 586 s | 90, 112, 139, 357 | 125.4 | 1.572 | 12, 12, 14, 8 | no, the median | $0.7787 |

The parts the agent does not choose, each against `--jobs 1`: per-task ones as the median over attempts of the attempt's value over the same task's at `--jobs 1`.

| Level | Grade's run (s, ratio) | pytest's own time in Grade | gate mypy over the tree | gate short checks (container start) | model and Claude Code time per turn |
|---|---|---|---|---|---|
| 1 | 6.56, 1.000 | 3.19 s, 1.000 | 21.6 s, 1.000 | 0.3 s, 1.0 | 3.50 s, 1.000 |
| 2r | 6.01, 1.004 | 3.16 s, 0.998 | 21.4 s, 0.988 | 0.3 s, 1.0 | 3.56 s, 1.016 |
| 3r | 6.16, 1.009 | 3.18 s, 0.999 | 22.1 s, 1.006 | 0.3 s, 1.0 | 3.53 s, 1.009 |
| 4r | 6.21, 1.035 | 3.29 s, 1.041 | 21.7 s, 1.007 | 0.3 s, 1.0 | 4.06 s, 1.160 |

Time per turn is the session time outside shell calls over the turns.
The gate records its short checks to a tenth of a second, so container start is seen only to that.

Load and memory (`runs/load.txt`, `runs/measure.txt`):

| Level | 1-minute load: median, max, share above 3 | Lowest available memory | Highest container peak | Sessions at once, seconds by count |
|---|---|---|---|---|
| 1 | 1.76, 2.52, 0% | 26.13 GiB | 0.67 of 8 GiB | 1: 501 |
| 2r | 1.88, 3.16, 4% | 26.27 GiB | 0.45 of 8 GiB | 1: 324, 2: 33 |
| 3r | 1.76, 3.36, 9% | 26.00 GiB | 1.13 of 8 GiB | 1: 717, 2: 65 |
| 4r | 2.15, 5.41, 34% | 25.85 GiB | 1.31 of 8 GiB | 1: 333, 2: 142, 3: 93, 4: 13 |

Sessions at once are counted from the windows of each session's shell calls, from the first call's start to the last call's end.
Swap stayed at 2.5 MiB at every level.

Foundry (`runs/azure-metrics.json`, Azure's counts for the opus deployment from 18:15 to 20:10 UTC, which also holds any other use of it in that window):

| Measure | Total | Most in one minute | Deployment limit per minute |
|---|---|---|---|
| Requests | 311, all status 200 | 21 | 1,000 |
| Input and output tokens (`TotalTokens`) | 125,348 | 7,658 | 1,000,000 tokens |
| Cache-read tokens | 4,428,530 | 247,816 | the same, if Azure counts them |

A session used up to 172,325 tokens a minute with cache reads (`tokens_all_per_minute`).
Azure's `TotalTokens` leaves cache reads out; if the token limit counts them too, about 5 such sessions at once reach 1,000,000 a minute, and this measurement does not show which way Azure counts.

### The first pass, deciding nothing

| Level | Median (s), of `--jobs 1` | Load: median, max, share above 3 | Another agent's container |
|---|---|---|---|
| 4 | 85.4, 1.071 | 2.95, 4.28, 47% | in 22 of 94 named samples |
| 3 | 84.4, 1.058 | 3.15, 8.00, 55% | 0 of 91 |
| 2 | 91.1, 1.143 | 2.88, 4.95, 35% | 0 of 102 |

During these levels the small-fixes agent (#217) ran about 80 CPU-busy loops (48 in a container, 32 on the host), and #214 ran stand-in commands with a waiting loop that kept one core busy.
Level 1 ran after them, with no load above 3.
The load average cannot tell a level's own work from other work, so the three levels were run again (`runs/load-first-pass.txt`, the issue's rerun comment).
By the rule over the levels alone, the first pass would have given 4.

### The sustained command, not run

It was to run 2 attempts of each task at `--jobs 4`, so that 4 sessions overlap for longer.
In the first pass its tmux wait matched its own session's name and never ended.
After the reruns $2.7531 was left, which allowed an attempt limit of only $0.45, under the $0.50 the plan set, so the rerun script did not start it.

## 3. Verdict

- By the written rule `--jobs` is 1, since 2r fails and the choice needs every level below it to pass.
- The rule's failures are not load. At 2r the two middle attempts were 4227 (106 s against 77 s at `--jobs 1`) and 4239 (89 s against 82 s), while a session worked alone in 324 of the 357 seconds in which any worked. At 4r the median rose with 4466, whose agent ran `pytest tests/ -n 2` for 230 s, a run no other attempt of that task made. 3r passed with its own such run: 4455's agent ran the suite for 225 s, which put 417 s at the top of the four, where it does not move the median.
- What load would slow, a container's start, the same pytest run, the same mypy run, and Foundry's answer time, stayed within 20% of `--jobs 1` at every level, and within 5% except model time per turn at 4 (1.16).
- Recommendation: `--jobs 4` for `Prepared` zarr-python runs on a quiet a Linux VM, with the limits of section 5; the chosen value stays 1 until the orchestrator changes it on #212.
- Speed: the 4 tasks took 858 s at `--jobs 1` and 528 to 742 s at 2 to 4. With 4 tasks of unequal length the slowest task and the image builds set the command time, so no gain past 2 shows here.

## 4. Foundry 429 and 529 ends

| Case (`foundry_limits.py`, made-up key, stand-in on localhost, no cost) | What Claude Code 2.1.326 did | Last lines | The engine |
|---|---|---|---|
| 429 in Azure's shape `{"error": {"code": "RateLimitReached", ...}}` | 10 retries, 179 to 189 s | status 429, `error` `rate_limit` | `RateLimited` |
| 429 in Anthropic's shape | 10 retries, 177 to 180 s | status 429, `rate_limit` | `RateLimited` |
| 529 `overloaded_error` | 2 retries, 3 to 6 s | status 529, `server_error` | `Overloaded` |
| 503 in Azure's shape | 10 retries, 179 to 188 s | status 503, `server_error` | no limit, so `AgentReportedError` |

Each case ran twice (`runs/foundry-limits.txt`, `runs/foundry-limits.json`), and every session's first line said `apiKeySource` `none` and `fast_mode_disabled_reason` `not_first_party`, which the engine's check of a Foundry session lets by.
The binary's own mapping (`v2t`) reads the status alone: 529 or an `overloaded_error` body is `overloaded`, 429 is `rate_limit`.
Its 429 branch can also set `api_error` `usage_limit_reached`, the account's plan limit; no Foundry case did.
`tests/test_limits.py` now holds these lines and pushes a Foundry 429, 529 and 503 session through the whole of `run_attempt` with a diff Grade would fail: `Errored(RateLimited)`, `Errored(Overloaded)` and `Errored(AgentReportedError)`, with no outcome.
With the limit check removed the test fails, and the attempt is still `Errored(AgentReportedError)`, not `Fail`, because the session's result line has `is_error`.
The classifier needed no fix.

## 5. What this cannot observe

- Four short tasks: 4 sessions worked at once for 13 seconds in 4r. The result says little about 4 sessions at once for long, which is how a larger set runs.
- 4 attempts per level, one round: the median moves with what each agent chooses, as section 3 shows.
- `--jobs` 5 to 8, other repos (moto, conan and cloud-custodian have heavier suites), `Bare` attempts and `RepoChecks` stop checks.
- Other agents' work on a Linux VM: the rerun waited for quiet at its start, but nothing stopped another agent from starting work during it. The samples show at most one other container, in 1 of 148 named samples of 3r.
- Whether Azure's token limit counts cache reads.
- What real Azure sends when it refuses: the stand-in's bodies follow Azure's and Anthropic's error shapes, and the engine reads only the status.

## Run

On a Linux VM, from this worktree's `engine/` folder, with `export PATH=$HOME/.local/bin:$PATH`.

```
python3 -I ../experiments/jobs-foundry-2026-11/plan.py ~/blamingo-runs/zarr-developers__zarr-python/v1 ../experiments/jobs-foundry-2026-11/tasks.txt
../experiments/jobs-foundry-2026-11/runs/copy.sh
uv run python ../experiments/jobs-foundry-2026-11/foundry_limits.py ../experiments/jobs-foundry-2026-11/runs/foundry-limits.json
tmux new-session -d -s jobs212 "../experiments/jobs-foundry-2026-11/runs/levels.sh ~/blamingo-runs/jobs-foundry/zarr-developers__zarr-python/v1 ../experiments/jobs-foundry-2026-11/runs"
tmux new-session -d -s rerun212 "../experiments/jobs-foundry-2026-11/runs/rerun.sh ~/blamingo-runs/jobs-foundry/zarr-developers__zarr-python/v1 ../experiments/jobs-foundry-2026-11/runs"
python3 -I ../experiments/jobs-foundry-2026-11/measure.py ~/blamingo-runs/jobs-foundry/zarr-developers__zarr-python/v1 ../experiments/jobs-foundry-2026-11/runs ../experiments/jobs-foundry-2026-11/runs/measure.json
python3 -I ../experiments/jobs-foundry-2026-11/load_check.py ../experiments/jobs-foundry-2026-11/runs 4 3 2 1 4r 3r 2r
../experiments/jobs-foundry-2026-11/runs/azure-metrics.sh 2026-11-18T18:15:00Z 2026-11-18T20:10:00Z ../experiments/jobs-foundry-2026-11/runs/azure-metrics.json
```

## Verify

- `measure.py` ends `judged levels: 1, 2r, 3r, 4r; chosen --jobs: 1; first failing level: 2; sustained --jobs 4 passes: None`.
- `spend.py ~/blamingo-runs/jobs-foundry/zarr-developers__zarr-python/v1 <the nine labels of rerun.sh>` prints `counted $5.2469; left $2.7531`.
- `uv run python -m unittest discover -s tests -p "test_limits.py"` passes 20 tests.

## Contracts

| File | What it is |
|---|---|
| `plan.py`, `tasks.txt` | the 4 tasks and their seed |
| `sample.py` | the host sampler; `runs/samples<level>.jsonl` are its output |
| `spend.py` | what the labels counted against the $8.00 |
| `measure.py` | the numbers per attempt and level and the pass rule; `runs/measure.txt` and `runs/measure.json` |
| `load_check.py` | the load per level and other agents' containers; `runs/load.txt`, `runs/load-first-pass.txt` |
| `foundry_limits.py` | the Foundry refusal stand-in; `runs/foundry-limits.txt` and `.json` |
| `runs/levels.sh`, `runs/rerun.sh`, `runs/copy.sh` | the commands as run |

## Known issues

- The scratch copy at `~/blamingo-runs/jobs-foundry/` holds the attempts' task files and transcripts; `measure.py` reads them there.
- `run-set` removed every zarr-python image it built after each level (each log ends with the images left); a marshmallow image seen after level 4 was another agent's.
