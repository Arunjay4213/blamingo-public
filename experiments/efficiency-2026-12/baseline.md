# Efficiency baseline: where each second and each dollar goes, 2026-12-08

Part of #543, step 1 of decision 220 (`docs/DECISIONS.md`).
It spent $0: every number below comes from a record that already existed, or from one $0 run of our own test suites on a Linux VM.
Each number names its source.
A number marked "guess" is not measured; it is there only to rank what to try first.

## Sources and how to make them again

| Source | What it gives | Read with |
|---|---|---|
| The vault repo's 60 workflow runs, 2026-12-03 to 2026-12-08, read-only through `gh api` (runs, jobs, steps, logs) | Seconds of each runner step, the auditor's result line with `spend_usd`, the judge's progress lines | `vault_runs.py` into `data/vault_runs.json` and `data/progress_lines.txt` |
| A copy of the server's database before PR #499 (`/var/tmp/blamingo-orch/server-db-backup-20261203/server-before-499.sqlite3`, opened read-only) | Each Vault job of the server with its steps (`Dispatch`, `WaitForRun`, `ReadResult`, `PostSealedCheck`) and its times | `stage_latency.py` into `data/stage_latency.txt` and `.json` |
| `calls.jsonl` of every model call recorded under `experiments/` (125 files, 799 calls) | Input and output tokens and dollars of each call, by step and by case | `model_calls.py` into `data/model_calls-*.json` |
| `experiments/judge-time-2026-12-08`, `build5-2026-12-08`, `lean-check-461-2026-12-08`, `build4-proof-in-ci-2026-12-03`, `auditor-replay-30`, `auditor-replay-2`, `auditor-fixes-rerun-2026-12-08`, `auditor-fixes-rerun-2-2026-12-08` | Judge phase timings on a Linux VM, the paid Lean check, the replays' costs and image builds | Read as committed |
| The file times of the paid Lean check's run folder, `/var/tmp/lean-check-461/paid` (`work-start-*`, `work-seal-*`, `work-judge-*`, created and last changed) | Wall time of start, seal and judge with the real model on a Linux VM | `stat` only; nothing in it was read |
| One run of each of our five suites on a Linux VM | Wall time, CPU time, peak memory and the slowest tests | `time_suites.sh` into `data/suites/` |

Commands, from the scratch folder `~/blamingo-effbase-scratch`, with `E` the checkout's `experiments` folder and `server.sqlite3` a copy of the backup above:

```
python3 $E/efficiency-2026-12/vault_runs.py vault
python3 $E/efficiency-2026-12/stage_latency.py server.sqlite3 vault/runs.json stage_latency.json
python3 $E/efficiency-2026-12/model_calls.py calls-all.json $E
python3 $E/efficiency-2026-12/model_calls.py calls-r30.json $E/auditor-replay-30/out
$E/efficiency-2026-12/time_suites.sh ~/blamingo-effbase suites
```

The job logs stay in the scratch folder and are not committed; only their timing and progress lines are.

Machines:

| Name | What | Source |
|---|---|---|
| GitHub's runner | `ubuntu-24.04`, a private repo's standard runner; the judge reports 2 processors on it ("2 at a time" in its progress line of run `48023188889`) | `data/vault_runs.json`, `data/progress_lines.txt` |
| a Linux VM | m7g.2xlarge, 8 arm64 cores, 30 GB; other projects' jobs were running beside ours (section 4) | `data/suites/*.meta` |

## 1. Latency a user feels

### 1a. The three stages of a real task, real model, on GitHub's runner

The real tasks are build 5's (`t20261207-9`, `t20261207-8`, `t20261207-4`) and build 4's (`t20261203-2`, a small ticket).
"Server" is the server's Vault job from its creation to the result read (the start job is created in the same second as the task, a judge job in the same second as the pull request's webhook, `stage_latency.py`'s delivery check).
"Run" is GitHub's run, "auditor" its `job-start`, `job-seal` or `job-judge` step.

| Task | Stage | Server | Run | Auditor | Image steps | Lean steps | Rest of the runner | Source |
|---|---|---|---|---|---|---|---|---|
| `t20261207-9` (build 5) | start | 107 s | 101 s | 71 s | 9 s | 0 | 12 s, queue 3 s | `data/stage_latency.txt`, job 102 |
| | seal | 355 s | 348 s | 320 s | 9 s | 0 | 11 s, queue 3 s | job 103 |
| | judge, third run (after #474 and #499) | not in the copy (taken before #499) | 915 s | 886 s | 9 s | 0 | 11 s, queue 3 s | run `48023188889` |
| | judge, first and second runs (before #474) | 3633 s, 3631 s | 3628 s, 3624 s | cancelled at the 60-minute limit | | | | jobs 106, 112 |
| `t20261207-8` | start | 117 s | 107 s | 69 s | 15 s | 0 | 14 s | job 96 |
| | seal (`Refused`) | 325 s | 317 s | 281 s | 6 s | 0 | 18 s | job 97 |
| `t20261207-4` | start | 127 s | 118 s | 69 s | 18 s (image not in the cache) | 0 | 18 s | job 86 |
| `t20261203-2` (build 4) | start | 74 s | 64 s | 35 s | none then | 0 | 17 s | job 16 |
| | seal | 74 s | 66 s | 44 s | none then | 0 | 11 s | job 17 |
| | judge, with a proof | 211 s | 207 s | 159 s | none then | 25 s (Lean not in the cache: install 18 s, save 7 s) | 11 s | job 18 |

So a real task on this repo waits about 107 s for its questions, about 355 s from the answers to the seal, and about 915 s from the push to the check, 1377 s in all, beside the person's and the coding agent's own time.
The judge is 66% of that, the seal 26%, the start 8%.

### 1b. The part of a stage that is not the auditor

With prepared replies the auditor takes 3 to 8 s, so these runs show what every stage costs before the auditor starts (medians, `data/stage_latency.txt`):

| Stage, prepared replies | Runs | Server | Run | Auditor | Queue | Image steps | Rest of the runner | Server minus run |
|---|---|---|---|---|---|---|---|---|
| start | 8 | 39 s | 34.5 s | 3 s | 4 s | 9.5 s | 13.5 s | 5.5 s |
| seal | 7 | 44 s | 34 s | 7 s | 3 s | 10 s | 10 s | 9 s |
| judge | 21 | 46 s | 35 s | 8 s | 4 s | 6 s | 11 s | 10 s |

About 36 to 38 s of each stage is not the auditor: GitHub's queue, the job's set-up and two checkouts, loading the target's image from the cache, the commit to `vault-data`, and the server's wait for the run.
The server asks GitHub about the run every 10 s (`BLAMINGO_VAULT_POLL_SECONDS`, default 10, `server/src/blamingo_server/config.py`), which is why its `WaitForRun` step mostly reads 32, 42 or 52 s and the server ends 5 to 10 s after the run (median).
For three stages that is about 110 to 115 s of a task.

### 1c. The same stages on a Linux VM, real model

The paid Lean check ran build 5's ticket and PR #461's head on a Linux VM through the vault's scripts on 2026-12-08 (`experiments/lean-check-461-2026-12-08`, the folder times of `/var/tmp/lean-check-461/paid`).

| Stage | Wall time | Inside it | Source |
|---|---|---|---|
| start | 66 s (17:27:21 to 17:28:27) | | `work-start-*` created and last changed |
| seal | 368 s (17:28:27 to 17:34:34) | | `work-seal-*` |
| judge | 637 s (17:34:34 to 17:45:12) | sealed tests 91 s, edits 486 s (16 run, 4 at a time), proofs 54 s | `work-judge-*`, `paid/judge.stderr.txt` |
| In all | 1071 s | | |

The $0 reproduction of build 5's judge on a Linux VM (`experiments/judge-time-2026-12-08/final/timings.jsonl`) took 593 s for `judge.sh`: prepare 1.5 s, image plan and build 1.1 s, sealed tests 103 s, edits 486 s, no proof.

### 1d. Inside the judge

| Phase | GitHub's runner, build 5 run `48023188889` | a Linux VM, Lean check | a Linux VM, $0 reproduction |
|---|---|---|---|
| Sealed tests on the change | 99 s, 10 tests | 91 s, 10 tests | 103 s, 15 tests |
| Deliberate edits | 783 s: 150 found, 134 `NotReached`, 16 run 2 at a time (14 noticed, 2 unnoticed) | 486 s, 16 run 4 at a time | 486 s, 16 run 4 at a time |
| Proofs | 0 s, `NoRuleToProve` | 54 s, 1 rule tried, `PropertyTested` | 0 s |
| `job-judge` in all | 886 s | about 631 s | 590 s |

The edits are 88% of the judge on GitHub's runner and 77% on a Linux VM (Lean check).
One edit reruns the whole sealed suite on an edited copy, each test in a fresh container (`alterations.run_one_edit`, `decide`), and these sealed tests wait real seconds for retries, so one edit costs about what the sealed run costs: 20 to 157 s each, 13 of 16 more than 78 s (`judge-time-2026-12-08/final/timings.jsonl`).
An edit is `Noticed` as soon as the suite's verdict is anything but `Passed`, yet the run goes on to the last test (`alterations._edit_state`): 14 of the 16 edits were noticed.
The proof's 54 s were about 46 to 52 s of model time (`lean-check-461-2026-12-08/README.md`, "Why no proof held").

## 2. Model cost

### 2a. Per real task

The vault's result lines give each job's dollars only; no live job records its tokens or its calls (a gap for step 2).

| Task | start | seal | judge | In all | Source |
|---|---|---|---|---|---|
| `t20261207-9` (build 5, GitHub) | $0.642528 | $0.389404 | $0 in each of 3 runs (no rule to prove) | $1.031932 | vault runs `47947034800`, `47947535590`, `48023188889` |
| Lean check, same ticket and head (a Linux VM) | $0.530924 | $0.483876 | $0.13724 (all of it the proof) | $1.15204 | `lean-check-461-2026-12-08/paid/summary.json` |
| `t20261207-8` | $0.785464 | $0.986516 (`Refused`) | | $1.77198 | vault runs `47934621917`, `47940500113` |
| `t20261207-4` | $0.770768 | | | $0.770768 | vault run `47929953312` |
| `t20261203-2` (build 4, small ticket) | $0.087684 | $0.04652 | $0.1356 (the proof) | $0.269804 | `build4-proof-in-ci-2026-12-03/README.md` |

### 2b. Per replay case, by step, with tokens

All calls are Claude Opus 5.5 on Foundry at effort `high`, $4 per million input and $20 per million output tokens (`auditor/src/blamingo_auditor/foundry.py`, `setup.json` of each start).
No call sets `cache_control`, so no input is ever served from the provider's cache (`rg cache_control auditor/src` finds nothing).

| Records | Cases | Calls | Input tokens | Output tokens | Dollars | Input's share of the dollars | Per case: mean, median, range |
|---|---|---|---|---|---|---|---|
| `auditor-replay-30/out` | 30 | 241 | 5,422,545 | 438,116 | $30.45 | 71% | $1.015, $0.994, $0.643 to $1.532 |
| `auditor-replay-2/out` | 25 | 196 | 5,257,106 | 317,494 | $27.38 | 77% | $1.095, $1.226, $0.119 to $1.586 |
| both fixes reruns | 11 | 102 | 3,122,145 | 185,183 | $16.19 | 77% | $1.472, $1.742, $1.011 to $1.858 |
| every `calls.jsonl` under `experiments/` (pilots, checks and reruns included) | 125 | 799 | 19,576,785 | 1,358,198 | $105.47 | 74% | |

By step, every record (`data/model_calls-all.json`), biggest first:

| Step | Job | Calls | Input per call | Output per call | Dollars | Share | Share of its prompt that repeats an earlier prompt of the case |
|---|---|---|---|---|---|---|---|
| writing | seal | 125 | 61,655 | 6,342 | $46.68 | 44% | 30% |
| reading (3 per case) | start | 279 | 28,179 | 1,407 | $39.30 | 37% | 67% |
| prepare | start | 97 | 34,909 | 236 | $14.00 | 13% | 0% |
| grouping | start | 93 | 2,720 | 974 | $2.83 | 3% | 0% |
| requirements | start | 94 | 1,641 | 270 | $1.13 | 1% | 0% |
| stand_in, stand_in_requirements (replay only) | | 109 | | | $1.51 | 1% | 0% |

The replay-30 split is the same in shape: reading $13.07 (43%), writing $12.95 (43%), prepare $2.83 (9%).

Two kinds of input are sent more than once:

| What | Calls | Dollars | Source |
|---|---|---|---|
| The second and third reading of a case: the same prompt as the first, byte for byte (`pipeline.READERS` holds three readers and each reading of a case had one prompt in all 30 replay-30 cases) | 166 | $23.54 | `model_calls-all.json`, `exact_repeats_of_step_and_prompt.same_record` |
| A call whose step and prompt are byte-identical to a call of an earlier record (a rerun or a pilot of the same case) | 107 | $9.71 (prepare $4.22, reading $4.03, writing $0.88) | `another_record` in the same file |
| Input tokens that repeat the start of an earlier prompt of the same case (estimated from characters) | | 7,246,643 of 19,576,785 input tokens, 37% | `prefix_shared_with_an_earlier_prompt_of_the_case` |

The three readings are deliberate samples: they look for the points on which independent readings differ, so collapsing them into one answer would change the questions a person is asked (decision 220, "fewer samples" needs Arunjay).
Provider prompt caching does not change an answer and is allowed; at Opus 5.5's prices a cache read is $0.20 per million tokens (0.05 of the input price) and a 5-minute cache write 1.25 of it (the claude-api reference, prompt caching), and Foundry supports it.

## 3. Compute

| Item | Number | Source |
|---|---|---|
| Runner minutes of build 5's task (5 runs, GitHub rounds each job up to the minute) | 8616 s, 146 minutes; the two judges cancelled before #474 are 7252 s of it | `data/stage_latency.txt`, runner time per task |
| The same task's three stages after #474 | 101 + 348 + 915 = 1364 s, 24 minutes rounded up | the same |
| Build 4's task with one proof | 337 s, 6 minutes | the same |
| A task on prepared replies (start, seal, 3 to 5 judges) | 168 to 256 s, 5 to 7 minutes | the same |
| All 60 vault runs | 11,214 s, 211 minutes | the same |
| CPU minutes on the runner | not recorded; at most 2 processors times the runner time | |
| Peak memory of a vault job | not recorded | |
| The target image on GitHub's runner | built in 17 s when not in the cache (run `47929953312`), loaded from the cache in 8 to 9 s in each later run of every stage | job logs, "Cache hit for: image-2a126801..." |
| Lean on GitHub's runner | 18 s to install and 7 s to save to the cache when not cached (run `47040873619`); 0 s when no proof is needed | `data/vault_runs.json` |
| Replay images on a Linux VM | replay-30: 22 built in 170 s in all, at most 17.7 s; replay-2: 24 built in 401 s, at most 56.3 s, 3 already present | `auditor-replay-30/image_status.json`, `auditor-replay-2/image_status.json` |
| Replay wall time | replay-30's 30 cases took 1 hour 55 minutes, about 230 s a case (`auditor-replay-2/plan.md`); replay-2's batch 1 (8 cases) took at most 37.6 minutes and the fixes rerun's sample (3 cases) at most 10.2 minutes, from one start's `started_at` to the next | `out/starts/*/setup.json` |
| How a replay runs | one case at a time (`cases.py`'s loop), and within a case one model call at a time (`pipeline.read_ticket`: prepare, requirements, the three readings, grouping, in that order) | code |

The CPU time and peak memory of our own suites are in section 4; they count the processes the suites start, not the containers docker starts for them, whose time goes to docker's daemon.

## 4. Our own test loop

Each suite ran once on a Linux VM on 2026-12-08, 17:48 to 18:23 UTC, one after another and alone among our own jobs, with each folder's Verify command, `--durations` added (`time_suites.sh`, `data/suites/`).
Other projects' jobs on a Linux VM kept its 1-minute load at 3.7 to 9.8 over 8 cores at the start and end of each suite (each `.meta`), so these times are under a shared machine, as our agents meet it.
The code under test is the same in each folder at `16adf4b` and `46cfcc7`; the branch moved between the two only in `experiments/` and `docs/`.
No repo has a GitHub Actions workflow, so the CI time of a pull request is 0 and this loop is all of it.

| Suite | Tests | Wall | Runner's own time | CPU (user + system) | Share of a processor | Peak memory | The slowest tests |
|---|---|---|---|---|---|---|---|
| auditor tests | 462 | 807.8 s | 804.3 s | 593.4 s | 73% | 573 MiB | top 10: 324.6 s (40%), top 30: 512.5 s (64%) |
| server tests | 219 | 696.4 s | 694.8 s | 272.7 s | 39% | 527 MiB | top 10: 172.2 s (25%), top 30: 269.4 s |
| auditor probes | 203 | 347.9 s | 346.3 s | 315.1 s | 90% | 544 MiB | top 10: 163.2 s (47%), top 30: 281.7 s |
| vault-repo tests | 58 | 184.1 s | 183.9 s | 134.7 s | 73% | 111 MiB | top 3: 139.4 s (76%) |
| connector tests | 51 | 12.4 s | 11.0 s | 8.9 s | 72% | 83 MiB | the slowest 1.8 s |
| In all, one after another | 993 | 2048.6 s, 34 minutes | | 1324.8 s | | | |

All five run in one process, one test at a time.
CPU here counts the processes a suite starts, not the containers docker runs for it.

The slowest tests, each with its source in `data/suites/<suite>.log`:

| Test | Suite | Seconds | Why it is slow, from its file |
|---|---|---|---|
| `test_proofs_of_new_functions` ... `test_a_passed_change_that_adds_the_helper_has_both_rules_proved_on_its_version` | auditor | 117.8 | runs the real Lean 4.36.0 on two rules |
| `test_real_engine.py::test_a_gap_fix_is_planned_at_3_rounds_piloted_proved_on_the_gate_and_opened_as_a_pull_request_that_says_so` | server | 103.0 | runs the server against the real engine |
| `test_this_repo` ... `test_a_change_to_server_is_judged_failed_when_broken_and_passed_when_good_in_the_image_of_its_lock_files` | vault-repo | 75.7 | clones this repo, builds its image, runs start, seal and two judges |
| `test_verdict_cause` ... `test_a_subject_whose_start_up_hangs_did_not_start` | auditor | 47.1 | waits for a subject's start-up limit, in docker |
| `test_probe_jobs` ... `test_a_task_id_that_could_leave_the_vault_folder_is_refused_by_each_job_before_anything_is_written` | probes | 35.7 | runs each job on each hostile task id |
| `test_scripts` ... `BankFixtureTest` ... `test_the_three_scripts_fail_the_bad_change_and_pass_the_good_one_with_a_certificate_verify_accepts` | vault-repo | 34.8 | the bank fixture through every script, under split |
| `test_image_steps` ... `test_the_bank_fixture_on_a_base_with_no_lock_files_gets_an_image_of_pytest_and_judges_as_before` | vault-repo | 28.9 | builds an image and judges |

The server's 219 tests are even rather than long: past its slowest, each of the next 29 takes 4.4 to 12.4 s, since each starts the real `blamingo-server serve` process (`server/README.md`, Verify), and it used 39% of a processor, so most of its time is waiting.
The earlier records agree: auditor 462 tests in 799.9 s and probes 203 in 325.8 s on 2026-12-08 (`auditor/README.md`), server 219 in 671 s (`server/README.md`).

## 5. The top 10, across categories

Ranked by the seconds or dollars at stake in the records above.
Each "first guess" is a guess, to be proved on the golden set of step 2 before it lands; none is measured.

| # | Item | Category | Size now | Allowed fixes, first guess | What may not be reachable without touching quality, first guess |
|---|---|---|---|---|---|
| 1 | The deliberate edits in the judge | latency, compute | 783 of 886 s of build 5's judge on GitHub's runner (2 at a time), 486 s on a Linux VM (4 at a time); 13 of 16 edits over 78 s (1d) | Stop an edit's run at its first test that does not pass, since the edit is then `Noticed` whatever the later tests do (skipping work an earlier result fixes; to prove on the golden set, with the `TimedOut` and budget cases); run first the tests that caught earlier edits of the same function; run an edit's tests in parallel containers. | The unnoticed edits must run every test to the end (2 of 16 here, about 105 s each), so this suite's floor is one full suite run per unnoticed edit, divided by the runner's processors. |
| 2 | The seal | latency, cost | 320 s of `job-seal` on GitHub (build 5), 368 s on a Linux VM (Lean check), 281 s (`t20261207-8`); $0.39 to $0.99 a task (2a) | First record its phases, as the judge prints them since #474; then run the checks at the seal (2 seal runs, `pipeline.DEFAULT_SEAL_RUNS`) in parallel, and cache the writer's prompt prefix on the rewrite. | The writer's own output, about 6,300 tokens a call (2b), and the number of seal runs; a guess is that the writer's call is the larger part, which no allowed fix shortens beyond its time to first token. |
| 3 | The writer's calls | cost | $46.68 of $105.47 recorded (44%); 61,655 input and 6,342 output tokens a call (2b) | Provider prompt caching of the part a rewrite repeats (30% of its prompt repeats an earlier prompt of the case); an exact-call cache across reruns ($0.88 recorded). | The output tokens, $0.13 a call at $20 per million, and the input of a first call: about 34% of the writer's dollars are output. 5x on the writer alone looks out of reach without a shorter prompt or a cheaper model, which need Arunjay. |
| 4 | The three readings of a ticket | cost, latency | $39.30 of $105.47 recorded (37%); the same 28,000-token prompt three times a case; $23.54 of it on the second and third copies (2b) | Prompt caching: the second and third reading read the first one's cache at 0.05 of the input price, which brings the readings' input cost per case from 3.0 to about 1.35 times one prompt (a guess of about $5.7, 19%, of replay-30's $30.45); write the cache first, then send the two others together. An exact-call cache must keep the three readings apart (key on the reader), since they are deliberate samples. | The readings' output (about 20% of their dollars) and three independent samples stay. |
| 5 | The judge's sealed run on the change | latency | 99 s on GitHub, 91 to 103 s on a Linux VM, for 10 to 15 tests that wait real seconds, each in a fresh container one after another (1d) | Run the sealed tests in parallel containers; it is the same suite and the same verdict, to prove on the golden set. | The longest single test, which no record gives; this suite's tests sleep on purpose, so their floor is the longest test's own waits. |
| 6 | What every vault stage costs before the auditor starts | latency, CI | About 36 to 38 s a stage, 111 s a task (1b): queue 3 to 5 s, set-up, checkouts and commit 10 to 14 s, image from the cache 6 to 10 s, the server's 10-second poll 5 to 10 s | React to GitHub's `workflow_run` webhook, or poll more often, instead of every 10 s; load the target image in parallel with the checkouts; check out `vault-data` shallow. | GitHub's queue and job set-up, about 5 to 10 s a stage, while the jobs run on GitHub's runners. |
| 7 | The start's calls in a row | latency | `job-start` 69 to 71 s on GitHub with the real model, 66 s for the whole start on a Linux VM; 6 calls one after another (prepare, requirements, 3 readings, grouping; section 3) | Send the requirements and the three readings at once after prepare, since none reads another's reply; prompt caching lowers the time to first token of the readings. | Prepare, one reading and the grouping still run one after another, since each needs the reply before; per-call seconds are not recorded, so the floor is not known. |
| 8 | Our own test suites | dev loop | 2048.6 s, 34 minutes, for all five one after another, each in one process at 39% to 90% of one of the Linux VM's 8 processors; auditor tests 808 s, server 696 s, probes 348 s (section 4) | Run the test files in parallel processes, each with its own temporary folder (as #516 did for the judge), keeping every test and probe; reuse built images across tests. | Tests whose time is their own real waits (retries, time limits) keep that time; they only overlap. |
| 9 | The replay runs one case and one call at a time | latency, compute | replay-30: 30 cases in 1 hour 55 minutes, about 230 s a case; image builds 170 s (replay-30) and 401 s (replay-2) (section 3) | Run cases in parallel, as they share nothing but the image cache; build each image once per base; the per-case parallel calls of item 7. | The spend is the same; only the wall time falls. |
| 10 | Identical calls sent again in a later run | cost | $9.71 of $105.47 recorded (9%), prepare $4.22 and readings $4.03 (2b); 7,252 s of runner time in build 5's two judges that hit the 60-minute limit (section 3, fixed by #474) | An exact-call cache keyed on the model, the whole request bytes, the settings and the sample's index, kept with the vault's private records; it can only return a reply the same request already got. | Nothing is lost on the first run of a case; the saving is on reruns and pilots only. |

Where 5x looks out of reach, as a first guess:

- Model cost per task: input is 74% of recorded dollars and about 37% of input repeats an earlier prompt of the case, so caching alone saves about 0.74 × 0.37 × 0.95, about a quarter, less the write premium: about 1.3x (a guess); 5x would need a smaller model, lower effort or shorter prompts, which need Arunjay (decision 220).
- The latency of a single model call: no allowed fix shortens the writer's 6,300 output tokens.
- The judge on this suite: about 2 full suite runs for the unnoticed edits plus the sealed run is the floor, about 300 s on GitHub's runner against 886 s now, about 3x (a guess).

## What this baseline cannot show

- Per-call model latency: no record has the seconds of a model call, so the model's share of start and seal is inferred, not measured.
- The seal's split between the writer's calls and the checks at the seal: `job-seal` prints no phase lines, as the judge does since #474.
- CPU and memory of a vault job and of the containers the judge starts.
- The judge on other repos: every judged real task so far is on this repo, with a suite whose tests wait real seconds.
- The server's judge job of build 5's third run: the server copy is from before #499, and the live database is not read.
- Cost per task beyond this repo: only the replays give cost on other repos, and they include stand-in steps a real task does not make.
