# Running notes

Written during the run by the session that ran the attempts.
The result is in [`README.md`](README.md).

Times are UTC.
Run directories on a Linux VM: `~/blamingo-runs/getmoto__moto/v1` and `~/blamingo-runs/cloud-custodian__cloud-custodian/v1`.
Per-command logs: `a Linux VM:~/blamingo-runs/exp35/`.
Branch `35-moto-custodian-experiment` (issue #35), checked out in `a Linux VM:~/blamingo-exp2`.
Engine for every attempt: that checkout at main `ea6aedd`, plus variant patch files only.

## Decisions made alone

1. **Budget accounting.** Hard cap $15.00 of measured cost, raised to $25.00 by the orchestrator at 21:20 (see the log). Every run-set gets a `--max-cost` so that spent plus open caps stays under the cap.
2. **Limits.** Agent config defaults for every label: 30 turns, $1.00 and 900 s per attempt.
3. **No instruction file exists at any base commit.** Checked the root tree of every base commit of the 74 moto and 70 cloud-custodian tasks in the mirrors: none has `AGENTS.md`, `CLAUDE.md` or `.claude`. So the `none` arm gets no file, and a new-file patch applies at every base commit.
4. **Both repos run at the same time**, each in its own tmux session, `--jobs 4` each on 8 cores. Free disk was 37 GB at the start; a custodian run-set keeps about 13 GB of images and a moto one about 4 GB, so about 20 GB stays free. Arms of one repo always share one command, so the load is the same for every arm.
5. **The generic control leaves `resource_map.py` out.** The file is visible in the folder tree, but it is the trap the research note expects, and I knew that before writing. A control that names it would no longer be a control. The generic files name folders and the main modules only.

## Log

- 20:26 pilot started: moto 10064 and cloud-custodian 10922, 1 attempt each, label `baseline`, cap $1.00 each.
- 20:27 generic control files written from the README and the folder tree at the newest base commit (moto `6cc98f4`, cloud-custodian `e362ddf`) and committed as `aeceaf5` at 20:27:36, before any attempt had failed. sha256: moto `1af51725...`, cloud-custodian `071cf28c...`.
- 20:28 pilot done. moto 10064: Pass, $0.0034, 4 turns, 10 s of agent time, 0 test calls (the agent said it did not run tests because the prompt says to stop after the change). cloud-custodian 10922: Pass, $0.0125, 20 turns, 55 s, 1 test call of 6.5 s through `blamingo-test`. No limit was near. At this cost the plan fits the cap with 3 held-out rounds.
- 20:28 working baseline started for both repos: 2 attempts per task, `--jobs 4`, caps $2.00 (moto) and $2.50 (cloud-custodian).
- 20:59 working baseline done, no `Errored` attempt. moto: 46 of 74 attempts passed, 28 failed in 15 tasks, $0.7430. cloud-custodian: 36 of 70 passed, 34 failed in 18 tasks, $0.7503. Spent so far $1.5092.
- 21:00 Decision: the reading of the 62 failed attempts is split between two helper agents, one per repo, each with the class order and the four checks a `RepoKnowledge` claim needs. They read only and never see a held-out label. I check every cause they propose against the mirror myself before it counts, and spot-check the other classes.
- 21:02 First mechanical check of the expected custodian trap, done by me from the attempt diffs: in all 12 baseline attempts of the 6 working tasks whose gold patch adds a `resource_map.py` line (10634, 10872, 10889, 10988, 11015, 11159), the agent's diff adds the map line for every new resource. The key and the class path match the gold line in 10 of 12; in 10634 the agent put the classes in new modules of its own, and its map lines point at those. So no failure comes from a missing map line.
- 21:10 both helper agents returned. Neither found a `RepoKnowledge` failure, and neither expected trap showed up: custodian agents add the `resource_map.py` line in 12 of 12 attempts, and moto agents write each handler in the style its service already uses in every attempt. Their tables are in `diagnosis.md` with my changes marked.
- 21:12 One candidate from the moto table needed a closer look: in 10211 and 10373 the agent implemented a new operation with only the members the task text lists, and the hidden tests use another member of the same operation in the botocore model (`SourceParameters` of `UpdatePipe`, `Tags` of `CreateIPSet` and `GetIPSet`). The helper agent classed both as `VagueTask (unsure)`. I checked it mechanically:
  - the members are in the botocore model of the test image (printed in the container at both base commits);
  - neither attempt of either task has the member in its diff;
  - the agent's diff plus only that member passes the hidden tests: `grade --diff` gives Fail for the agent's diff and Pass for the diff with the member added, on 10211 #1 and 10373 #1;
  - the agent looked for the model and was refused: 4 baseline attempts have a denied Grep or Glob for `service-2.json` (10209 #1, 10277 #2, 10373 #1, 10373 #2), because botocore is installed in the test image and is not in the workspace;
  - a sibling operation at the base commit already handles the member (`create_pipe` reads `SourceParameters` in `moto/pipes/responses.py` line 30, `create_detector` reads `tags` in `moto/guardduty/responses.py` line 34).
  Decision: these 4 attempts are `RepoKnowledge` with the cause `OperationMembers`, and the cause counts with 2 tasks. It is a border case and `diagnosis.md` says why.
- 21:14 Decision: cloud-custodian gets no diagnosed file and no held-out phase. No cause counts (31 of its 34 failed attempts are `HiddenName` or `VagueTask`), and the recorded wasteful behaviour is too small to give a file real content: 13 test calls on a path that does not exist, 46 s of the 1,874 s of test time in the baseline. The two slow calls (208 and 239 s) belong to one task's own new tests, not to a file that is slow at other base commits (the same `test_vertexai.py` ran in 13 s in 10889).
- 21:15 Draft `moto-diagnosed.patch` written (sha256 `a007acc9...`): an `AGENTS.md` and a helper `scripts/aws_operation.py` that prints an operation's members from botocore through the test command. The helper is a non-text fix: the cause is that the agent cannot see the model, and a line of text cannot hold the members of every operation. Checked with `workspace --variant moto-diagnosed`: the patch applies, and the helper prints the members inside the container.
- 21:15 Decision: before freezing, the draft runs on the working tasks behind the cause, label `working-check` (10211, 10373, 10270, 10209, 2 attempts, cap $0.60). This uses working tasks only, which is what they are for, and tells whether the agent uses the helper at all. `working-check` is not evidence.
- 21:17 **Design changes from the orchestrator** (design review #42 and an instruction from Arunjay), received before any held-out attempt had started, so none is affected:
  1. Held-out arms run 5 rounds instead of 3. The cap for issue #35 is $25.00 instead of $15.00. Posted on the issue at 21:20, before the held-out run started.
  2. The test that decides is a permutation test stratified by task, two-sided, level 0.05, in `permtest.py`: within each task the arm labels of the matched attempts are shuffled between the two arms, and the statistic is the passes of the fix arm minus the passes of the baseline arm. `permtest.py` computes it exactly (no sampling). Order of importance: diagnosed against none on the whole held-out set, diagnosed against none on the pre-stated subgroup, generic against none. The sign test is reported as secondary.
  3. The 5% cost rule is not applied as a verdict. Cost is reported per arm with a breakdown.
  4. Each run lists what its setup cannot observe (below).
  5. Unchanged: model, limits, the test command named in the prompt of every arm, freeze before the first held-out attempt.

## What this setup cannot observe

- Setup failures: the environment is already installed in the image, so an agent never has to install or build anything.
- Any help from naming the test command: the prompt names it in every arm, so a fix line that names it cannot change anything.
- Anything that needs a shell: the agent has file tools and the test command only. It cannot run a script, a linter, `git`, or the project's own tooling, so a fix that points to such a tool cannot help. The moto helper had to be written as a pytest plugin for this reason.
- Reading installed dependencies: files outside the workspace are refused. On a developer machine an agent could open botocore's model files directly, so the size of the `OperationMembers` cause here is partly a product of this sandbox.
- Network: no documentation lookup, no live AWS, no downloads.
- Review quality: a pass is the hidden tests of the merged pull request, nothing else. Style, docs and tests the agent writes are not graded.
- Long tasks: 30 turns and 900 s per attempt, so work that needs more is cut off.
- Other models and agents: one agent, one model (`haiku`).
- Effects on unfair tasks: a task whose hidden tests need a name or behaviour the prompt does not give fails whatever the repo says. The fairness check removed many of these, and the baseline shows many remain.

## Log, continued

- 21:21 `working-check` done (21:15:47 to 21:21:26), $0.1722: 10211 passed 2 of 2 (baseline 0 of 2), 10373 passed 2 of 2 (baseline 0 of 2), 10209 passed 2 of 2 (baseline 2 of 2), 10270 failed 2 of 2 (baseline 0 of 2; its hidden tests also need an error code the task never gives). Every one of the 8 attempts called the helper first. The draft is unchanged, so the frozen file is the one `working-check` ran with.
- 21:21 **Frozen before any held-out attempt (commit `fc19522` at 21:21:44):** `engine/variants/moto-diagnosed.patch`, sha256 `a007acc908642b9d98b72b2ca69d3b5ab58bce08106e8e9d3e66767dcb9fe8ab`, and the subgroup lists in `subgroups.json` (from `subgroup.py`, which reads gold patches only). Narrow subgroup, the pre-stated one for comparison (b): held-out tasks whose gold patch adds a handler method to a `responses.py`: 10096, 10162, 10325, 10359. Wide subgroup, secondary: the 16 held-out tasks whose gold patch changes any `responses.py`.
- 21:21 Held-out run for moto started at 21:21:46, one command: `--set heldout --attempts 5 --arm heldout-none --arm heldout-generic=moto-generic --arm heldout-diagnosed=moto-diagnosed --jobs 6 --max-cost 10.00`. 555 attempts. Spent $1.6814, so spent plus the open cap is $11.68 of $25.00.
- 21:26 **Instruction from Arunjay, relayed by the orchestrator:** do not judge the held-out arms yet, because a review of the engine's numbers and statistics is running. Run the held-out and working-diagnosed attempts, check that every cell is Graded or has its Errored reason listed, then stop before `compare`, `permtest.py` or any reading of held-out outcomes, pass counts or transcripts. No verdict and no pull request until the go-ahead. Until then held-out progress is followed by counts of finished and Errored attempts only. Up to this point nothing of a held-out outcome was read: the progress checks counted log lines, and `outcomes.py` was run once at 21:23 on the labels `baseline` and `working-check`, where its spend and state table also listed 2 finished held-out attempts by state and cost, without outcomes.
- 21:45 **Instruction from Arunjay, relayed by the orchestrator:** use opus 5.5 at medium effort, not haiku. No new haiku run starts. The moto held-out command that is running finishes as it is, and may be repeated unchanged if it stops inside a round. So no `working-diagnosed` run is started (the plan was the whole working set, 2 attempts), and `working-check` stays the only run of the frozen file on working tasks.
- 21:49 The moto held-out command ended `StoppedByUser` at 21:49:00, 19 seconds into round 2. I did not stop it: its tmux session `exp35-heldout-moto` was gone when I looked, so it was ended from outside this session, after the instruction not to run haiku. I did not repeat the command, because a stop by a person outranks my permission to resume, and a resume would start 436 more haiku attempts.
  - Round 1 is complete and balanced: 37 of 37 cells Graded in each of `heldout-none`, `heldout-generic` and `heldout-diagnosed`, no `Errored`.
  - Round 2: 1 cell Graded per arm (3 attempts), and 5 attempts `Errored(Interrupted)` with unknown cost: 10092 and 10359 under `heldout-none`, 9912 under `heldout-generic`, 10264 and 10350 under `heldout-diagnosed`. Rounds 3 to 5 did not start.
  - The engine's end line: `cells Graded per arm: heldout-none 38/185, heldout-generic 38/185, heldout-diagnosed 38/185; Graded in every arm: 37/185`.
  - Measured cost of the command: $0.9640, plus the 5 interrupted attempts of unknown cost.
  - To finish it later on the same model, repeat the same command with all three arms from this checkout; it skips Graded cells and reruns the 5 interrupted ones in every arm's plan.
- 21:50 Removed the two moto images that my own `workspace` and `grade --keep-images` checks had kept (`docker rmi` by tag, no prune). A cloud-custodian container and image that another session is using were left alone.
- 21:50 Stopped here as instructed: no `compare`, no `permtest.py`, no reading of any held-out outcome, pass count or transcript. No verdict, no write-up `README.md`, no pull request.
- Spend at the stop, measured: pilot $0.0159, working baseline $1.4933 (moto $0.7430, cloud-custodian $0.7503), `working-check` $0.1722, moto held-out $0.9640. Total $2.6455 of the $25.00 cap, plus 5 interrupted attempts of unknown cost.
