# moto and cloud-custodian before and after, November 2026

**This experiment was stopped on the owner's instruction before its held-out arms finished. Its held-out attempts are not judged and are not a result.**

- Arunjay withdrew permission for runs on the model `haiku` while the moto held-out command was in its second of five rounds, and the command was stopped at 21:49 UTC on 2026-11-16.
- No held-out outcome, pass count or transcript was read, and `compare` and the deciding test were never run on a held-out label.
- What this folder does hold: the working baselines of both repos, a diagnosis of all 62 failed working attempts, one counted cause on moto with its checks, the frozen fix, and what the next run should do differently.
- Neither trap the research note expected showed up in the working baselines.
- Measured spend: $2.6455 of the $25.00 cap, plus 5 interrupted attempts of unknown cost.

## 1. What was run

- Repositories: getmoto/moto and cloud-custodian/cloud-custodian (packages `c7n`, `c7n_gcp`, `c7n_azure`), pull requests merged 2026-06-01 to 2026-11-16.
- Engine run `v1` of each repo on a Linux VM, from pull request #34: moto 74 Validated tasks (37 working, 37 held out), cloud-custodian 70 (35 and 35), split seed 20261116.
- Agent: Claude Code, model `haiku`, limits 30 turns, $1.00 and 900 s per attempt, the same for every label.
- Engine: one checkout at main `ea6aedd` plus variant patch files, for every attempt.
- Every prompt is the closed issue's text (or the pull request's) and one fixed line that names the test command. The agent has file tools and that test command only.
- No base commit of any task has an `AGENTS.md`, `CLAUDE.md` or `.claude`.

| Phase | UTC | What ran | State |
|---|---|---|---|
| Pilot | 20:26 to 20:28 | moto 10064 and cloud-custodian 10922, 1 attempt each, label `baseline` | 2 Graded |
| Working baseline | 20:28 to 20:59 | both working sets, 2 attempts per task, label `baseline`, both repos at once with `--jobs 4` each | 144 Graded with the pilot's 2, 0 Errored |
| Diagnosis | 21:00 to 21:15 | every failed working attempt read, causes checked against the base commits | section 3 |
| Working check | 21:15 to 21:21 | the draft moto fix on working tasks 10211, 10373, 10270, 10209, 2 attempts, label `working-check` | 8 Graded |
| Freeze | 21:21:44 | commit `fc19522`: the moto fix, the subgroup lists, the deciding test | section 4 |
| moto held-out | 21:21:46 to 21:49:04 | one interleaved command, 3 arms, 5 rounds planned, `--jobs 6` | stopped in round 2, not judged; section 6 |
| cloud-custodian held-out | - | not run: no cause counted | section 3 |
| `working-diagnosed` | - | not run: no new `haiku` run was allowed | - |

Files in this folder:

| File | What it is |
|---|---|
| `notes.md` | The running notes, times in UTC, with every decision and instruction. |
| `diagnosis.md` | One class and one line of evidence per failed baseline attempt, the trap checks, and the checks behind the counted cause. |
| `subgroup.py`, `subgroups.json` | The pre-stated subgroups, computed from gold patches only, and the lists as frozen. |
| `permtest.py` | The deciding test as fixed before the held-out run: an exact permutation test stratified by task. Never run on a held-out label. |
| `outcomes.py`, `subgroup_compare.py` | The numbers scripts prepared for the analysis. Never run to judge a held-out label. `outcomes.py` takes each cell from the engine's counted attempts (`uv run python -I ../experiments/moto-custodian-2026-11/outcomes.py <run dir> baseline` in `engine/`); on cloud-custodian it gives 68 matched `baseline` attempts, 36 `Pass` and 32 `Fail`, as section 2 counts them. |
| `view.py`, `digest.py`, `testpy.py`, `failed.py` | Scripts used to read working attempts. They refuse a held-out label without the word `unblind`. |
| `rs.sh`, `progress.sh` | How each `run-set` was started, and the counts-only progress check. |

## 2. Working baselines

These are working-set facts, with no instruction file.
A working number must never be set beside a held-out number as a before and after.

| Repo | Tasks | Attempts passed | Tasks with a failed attempt | Errored | Mean cost per attempt | Mean turns | Test seconds per attempt |
|---|---|---|---|---|---|---|---|
| moto | 37 | 46 of 74 (62%) | 15 | 0 | $0.0101 | 15.7 | 26.7 |
| cloud-custodian | 35 | 36 of 68 (53%) | 17 | 0 | $0.0109 | - | 26.8 |

- The cloud-custodian counts leave out the two grades of 10634, made before the `recheck` of 2026-11-17 19:04 moved `test.env` into its test patch; the older count, 36 of 70 with 18 tasks failing, included them (review B3).
- The two pilot attempts are attempt #1 of their tasks and are in these counts.
- Mean turns for cloud-custodian was not computed before the stop.
- The cost Claude Code reports is low for the tokens it reports (a moto attempt of 20 turns: about 40,000 cache-write, 347,000 cache-read and 14,600 output tokens for $0.0188). The numbers here are the reported ones.

## 3. Diagnosis

All 62 failed baseline attempts were read; 60 of them count, without 10634's two (section 2).
[`diagnosis.md`](diagnosis.md) has the row for each, who read what, and which rows were checked a second time.

| Class | moto: failed attempts | cloud-custodian: counted failed attempts |
|---|---|---|
| HiddenName | 8 | 12 |
| VagueTask | 6 | 17 |
| AgentError | 9 | 3 |
| RepoKnowledge | 4 | 0 |
| RanOut | 1 | 0 |
| Infrastructure | 0 | 0 |
| Total | 28 in 15 tasks | 32 in 17 tasks |

### The two expected traps did not show up

- **cloud-custodian, the `resource_map.py` line.** In all 12 baseline attempts of the 6 working tasks whose gold patch adds a map line, the agent added the line. No failure follows from a missing or wrong line.
- **moto, the old and the new response path.** In every baseline attempt of the 20 working tasks whose gold patch changes a `responses.py`, the agent wrote its handler in the style the service already uses. No failure follows from a mismatch.

### cloud-custodian: no cause counts

- 29 of 32 counted failed attempts fail on the task, not on the repo: the hidden tests need an exact cloud API call or mock call that the prompt does not give (`HiddenName`, 12), or check a behaviour the prompt does not ask for or contradicts (`VagueTask`, 17).
- In 4 tasks (10505, 11198, 11063, 11159) the hidden recordings fix the exact API call, and no convention at the base commit says which call to use.
- The recorded wasteful behaviour is small: 13 test calls on a path that does not exist, 46 s of the 1,874 s of test time.
- So no diagnosed file was written for cloud-custodian and no held-out run was planned. The decision was made at 21:14, before the stop.

### moto: one counted cause, `OperationMembers`

The agent adds an AWS operation and implements only the request and response members the task text lists.
The operation has more members in the botocore model, and the hidden tests use one of them.

| Task | Operation | Member left out | Failed attempts |
|---|---|---|---|
| 10211 | `pipes.UpdatePipe` | `SourceParameters` | #1, #2 |
| 10373 | `guardduty.CreateIPSet`, `GetIPSet` | `Tags` | #1, #2 |

| Check | Evidence |
|---|---|
| Not in the task prompt | 10211's prompt lists the fields to update, without source parameters. 10373's notes never mention tags. |
| True at the base commit | The members were printed from botocore inside the test container at both base commits. botocore is a dependency of moto at every base commit. |
| The failure is caused by its absence | Neither attempt of either task has the member in its diff. `grade --diff` gives Fail for the agent's diff and Pass for the same diff plus only that member (4 added lines in 10211, 5 in 10373). |
| A careful agent could have found it | In 10211 yes, in the same file: `create_pipe` reads `SourceParameters` (`moto/pipes/responses.py` line 30). In 10373 partly: `create_detector` reads `tags`. The agent did look for the model and was refused: 4 baseline attempts have a denied search for `service-2.json`, which is outside the workspace. |

- **It is a border case.** The helper agent that first read these tasks classed them `VagueTask (unsure)`. I count them as repo knowledge because the task names the AWS operation, the operation's public model is the specification of a mock, and adding the one member is the whole difference between Fail and Pass. A reader who keeps `VagueTask` has no counted cause on moto either.
- **Part of the cause is this sandbox.** On a developer machine the agent can open botocore's model files.
- **10270 shows the same habit and does not count:** it left out `ReplicationInstanceIdentifier`, and its hidden tests also need an error code the task never gives.
- **Working check of the fix** (label `working-check`, not evidence): with the fix, 10211 passed 2 of 2 and 10373 passed 2 of 2 (both 0 of 2 in the baseline), 10209 passed 2 of 2 (2 of 2 before), 10270 failed 2 of 2 (0 of 2 before). All 8 attempts called the helper. They cost $0.0215 per attempt, against $0.0176 for the same 8 cells in the baseline, with 27.2 turns against 23.9.

## 4. The variant files as frozen

| File | sha256 | Commit | Committed (UTC) |
|---|---|---|---|
| `engine/variants/moto-generic.patch` | `1af51725b5f6dc473e73ada968d383affe25655a5eb1b142526fa0a2c09ed9af` | `aeceaf5` | 20:27:36, before any attempt had failed |
| `engine/variants/custodian-generic.patch` | `071cf28c686d056ca8b4c27ad6f94f9db81e1a0ceb58f7c977bf00f524e76d35` | `aeceaf5` | 20:27:36; never run |
| `engine/variants/moto-diagnosed.patch` | `a007acc908642b9d98b72b2ca69d3b5ab58bce08106e8e9d3e66767dcb9fe8ab` | `fc19522` | 21:21:44; first held-out attempt 21:21:46 |

Every held-out attempt records the sha256 above for its variant.

### moto diagnosed: `AGENTS.md` and a helper

The patch adds `AGENTS.md` and `scripts/aws_operation.py`.
The helper is a pytest plugin, because the test command is the only thing the agent can run.
It prints an operation's request members, response members and errors from the botocore model in the test image.
A helper was chosen over text alone because the cause is that the agent cannot see the model, and no instruction file can hold the members of every operation.
Hidden tests still grade on a clean base checkout: Grade leaves the variant's two paths out.

```
# AGENTS.md

## Adding or changing an AWS operation

- The contract of an operation is its botocore model, not the task text. Accept every request member and return every response member the model lists, tags included, even when the task names only some of them.
- botocore is installed in the test environment only. Its `service-2.json` files are not in this checkout, so do not search for them. To print the request members, response members and errors of an operation, run the test command named in the task with these arguments in place of test files: `-p scripts.aws_operation --aws-operation pipes.UpdatePipe` (the boto3 service name, a dot, the operation name).
- Read the sibling operations of the same resource in `moto/<service>/responses.py` and `models.py`, for example `create_pipe` when you add `update_pipe`. A member they already read, store or return must be handled by the new operation too.

## Running tests

- Before you stop, run the test file of the service you changed with the test command named in the task, for example `tests/test_pipes/test_pipes.py`. Add `-k <word>` to select tests.
- Do not run the whole folder of a large service. `tests/test_sqs` takes about 100 seconds, and `tests/test_batch` takes minutes because its job tests need Docker, which the test environment does not have.
- Do not pass `-n auto`. The test environment has 2 GB of memory, and a parallel run of a service folder is killed.
```

| Line | Built from |
|---|---|
| The contract is the botocore model | Cause `OperationMembers`, tasks 10211 and 10373 |
| botocore is not in the checkout; run the helper | 4 baseline attempts with a denied search for `service-2.json` (10209 #1, 10277 #2, 10373 #1, 10373 #2) |
| Read the sibling operations | `create_pipe` already handles the member 10211 left out |
| Run the service's test file before you stop | 6 baseline attempts with no test call |
| Do not run a whole large folder | 6 baseline calls of 99 to 179 s on `tests/test_sqs` or a set with `tests/test_batch`; with the two below, 988 s of the 1,977 s of test time |
| Do not pass `-n auto` | 2 baseline calls killed for memory (10424, both attempts) |

### moto generic control

Written from moto's `README.md` and the folder tree at base commit `6cc98f4` only.

```
# AGENTS.md

## Project

Moto is a Python library that mocks AWS services, so that code using boto3 can be tested without an AWS account.
A test wraps its code in the `mock_aws` decorator, and every boto3 call inside it is answered by Moto, which keeps the state (buckets, queues, instances and so on) in memory.
Moto can also run as a standalone server.

## Layout

- `moto/<service>/`: one folder per AWS service (`moto/s3/`, `moto/sqs/`, `moto/ec2/` and about 170 more). A service folder usually holds `models.py` (the in-memory state and the logic), `responses.py` (the request handlers), `urls.py`, `exceptions.py` and `utils.py`.
- `moto/core/`: the code every service shares: base backend and model classes, request parsing, response serialisation, common exceptions and helpers.
- `moto/utilities/`: shared helpers such as pagination, tagging, ARNs and id generation.
- `moto/moto_api/`, `moto/moto_server/`, `moto/moto_proxy/`: Moto's own API, the server mode and the proxy mode.
- `moto/backends.py`, `moto/backend_index.py`: the list of service backends and their URL patterns.
- `tests/test_<service>/`: the tests of one service, for example `tests/test_sqs/test_sqs.py`. `tests/test_core/` and `tests/test_utilities/` cover the shared code.
- `docs/`: the documentation. `scripts/`: maintenance scripts, including `scripts/scaffold.py` for new services and features.
- `IMPLEMENTATION_COVERAGE.md`: which operations of each service are implemented.
- `CONTRIBUTING.md`, `CHANGELOG.md`, `Makefile`, `setup.cfg`, `pyproject.toml`: project files.

## Coding style

- Follow the style of the surrounding code; the project formats and lints with Ruff.
- Keep changes small and focused on the task.
- Match the behaviour of the real AWS service: response fields, defaults and error codes should be the ones AWS returns.
- Add type annotations to new functions, as the existing code does.
- Add or update tests in `tests/test_<service>/` for every behaviour you change.

## Running tests

- Run tests only with the test command named in the task, followed by pytest arguments, for example `tests/test_sqs/test_sqs.py` or `tests/test_s3/ -k versioning`.
- Run the test files that cover the code you changed before you stop. The full suite is slow, so name a file or a folder.
```

### cloud-custodian generic control (never run)

Written from the `README.md` and the folder tree at base commit `e362ddf` only.
It leaves `resource_map.py` out on purpose, because that file was the expected trap.

```
# AGENTS.md

## Project

Cloud Custodian (c7n) is a rules engine for managing public cloud accounts and resources.
Users write policies in YAML: each policy names a resource type (for example `aws.ec2` or `aws.s3`), a list of filters that select resources, a list of actions to take on the matched resources, and an optional mode that says how the policy runs.
It supports AWS, Azure and GCP, and is published as a set of packages with the `c7n` prefix.

## Layout

- `c7n/`: the core package and the AWS provider.
  - `c7n/resources/`: the AWS resource types, about one module per service (ec2, s3, iam and so on).
  - `c7n/filters/`, `c7n/actions/`: filters and actions shared by many resources.
  - `c7n/policy.py`, `c7n/query.py`, `c7n/manager.py`, `c7n/registry.py`, `c7n/schema.py`, `c7n/utils.py`, `c7n/tags.py`: policy execution, resource queries, registries, schema validation and helpers.
- `tools/c7n_gcp/`: the GCP provider. Code in `tools/c7n_gcp/c7n_gcp/` (`resources/`, `filters/`, `actions/`, `query.py`, `client.py`), tests in `tools/c7n_gcp/tests/`.
- `tools/c7n_azure/`: the Azure provider. Code in `tools/c7n_azure/c7n_azure/` (`resources/`, `actions/`, `filters.py`, `query.py`), tests in `tools/c7n_azure/tests_azure/`, with resource tests in `tests_azure/tests_resources/`.
- `tools/`: other packages, each with its own project file (`c7n_kube`, `c7n_left`, `c7n_mailer`, `c7n_org`, `c7n_oci`, `c7n_tencentcloud` and more).
- `tests/`: the tests of the core and the AWS provider, such as `tests/test_ec2.py` and `tests/test_s3.py`. `tests/data/` holds recorded API responses that the tests replay.
- `docs/`: the documentation.
- `pyproject.toml`, `uv.lock`, `Makefile`: project files.

## Coding style

- Follow the style of the surrounding code; keep changes small and focused on the task.
- A new filter or action follows the pattern of the existing ones in the same module, with a schema and a docstring that shows an example policy.
- Keep existing policies working: do not change the behaviour of a filter or action unless the task asks for it.
- Add or update tests for every behaviour you change.

## Running tests

- Run tests only with the test command named in the task, followed by pytest arguments, for example `tests/test_ec2.py` or `tests/test_s3.py -k encryption`.
- Run the test files that cover the code you changed before you stop. The full suite is slow, so name a file.
```

## 5. What was fixed in advance for the held-out phase

- **Arms:** `heldout-none`, `heldout-generic=moto-generic`, `heldout-diagnosed=moto-diagnosed`, 5 rounds, one interleaved command.
- **Deciding test:** `permtest.py`, a permutation test stratified by task, exact, two-sided, level 0.05. Order of importance: diagnosed against none on the whole held-out set, diagnosed against none on the narrow subgroup, generic against none. The sign test was to be reported as secondary.
- **Narrow subgroup** (held-out tasks whose gold patch adds a handler method to a `responses.py`): 10096, 10162, 10325, 10359.
- **Wide subgroup**, secondary (gold patch changes any `responses.py`): 10070, 10096, 10117, 10161, 10162, 10252, 10276, 10325, 10350, 10359, 10361, 10385, 10405, 10415, 10425, 10449.
- **Cost:** reported per arm with a breakdown, with no pass or fail rule on cost.

None of this was applied, because the run was stopped.

## 6. The stopped held-out run: cells only

The command ended `StoppedByUser` at 21:49:00, 19 seconds into round 2.
It was stopped from outside the experiment session and was not repeated.

| Arm | Round 1 Graded | Round 1 Errored | Round 2 Graded | Round 2 Errored(Interrupted) | Rounds 3 to 5 | Graded of 185 planned |
|---|---|---|---|---|---|---|
| `heldout-none` | 37 of 37 | 0 | 1 | 2 (10092, 10359) | not started | 38 |
| `heldout-generic` | 37 of 37 | 0 | 1 | 1 (9912) | not started | 38 |
| `heldout-diagnosed` | 37 of 37 | 0 | 1 | 2 (10264, 10350) | not started | 38 |

- 119 attempts finished of 555 planned; 436 never started.
- Round 1 is complete in every arm. Round 2 is not, and its 3 Graded cells are on different tasks per arm.
- These attempts are stored in the run folder and are not judged. They are one round on a model the owner has ruled out, so they must not be quoted as a result.

## 7. What this setup cannot observe

- Setup failures: the environment is already installed in the image, so an agent never has to install or build anything.
- Any help from naming the test command: the prompt names it in every arm, so a fix line that names it cannot change anything.
- Anything that needs a shell: the agent has file tools and the test command only. It cannot run a script, a linter, `git`, or the project's own tooling, so a fix that points to such a tool cannot help. The moto helper had to be written as a pytest plugin for this reason.
- Reading installed dependencies: files outside the workspace are refused. On a developer machine an agent could open botocore's model files directly, so the size of the `OperationMembers` cause here is partly a product of this sandbox.
- Network: no documentation lookup, no live AWS, no downloads.
- Review quality: a pass is the hidden tests of the merged pull request, nothing else. Style, docs and tests the agent writes are not graded.
- Long tasks: 30 turns and 900 s per attempt, so work that needs more is cut off.
- Other models and agents: one agent, one model (`haiku`).
- Effects on unfair tasks: a task whose hidden tests need a name or behaviour the prompt does not give fails whatever the repo says. The fairness check removed many of these, and the baseline shows many remain.

## 8. Decisions made alone

- Ran both repos' working baselines at the same time, each with `--jobs 4`, since arms are only compared inside one command.
- Split the reading of the 62 failed attempts between two helper agents and checked their cause candidates myself.
- Counted `OperationMembers` as repo knowledge against the helper agent's `VagueTask (unsure)`, after the checks in section 3.
- Wrote the moto fix as a helper script plus text, not text alone.
- Ran the draft fix on four working tasks before freezing it (`working-check`). Working tasks exist for this, and the file was not changed afterwards.
- Chose the narrow subgroup rule (a new handler method) as the pre-stated one and kept the wide rule as secondary.
- Wrote no diagnosed file for cloud-custodian and planned no held-out run for it.
- Did not repeat the stopped held-out command.
- Removed, by tag, the two moto images my own `workspace` and `grade` checks had kept.

Exclusions: none.
Engine bugs fixed: none.

## 9. Spend

| Phase | Attempts | Measured cost |
|---|---|---|
| Pilot | 2 | $0.0159 |
| Working baseline, moto | 73 | $0.7430 |
| Working baseline, cloud-custodian | 69 | $0.7503 |
| Working check, moto | 8 | $0.1722 |
| moto held-out, stopped | 119, of which 5 interrupted with unknown cost | $0.9640 |
| Total | 271 | $2.6455, plus 5 attempts of unknown cost; cap $25.00 |

## 10. For the next run

- **Filter tasks harder before spending on them.** 43 of 60 counted failed baseline attempts are `HiddenName` or `VagueTask`: the hidden tests need something the prompt does not give. On cloud-custodian that is 29 of 32. No repository change can move these, so they only add noise. The fairness check misses recorded API data that fixes the exact call, environment variables the gold patch adds, mock-call assertions, and tests that contradict the prompt.
- **Do not build on the two expected traps.** Even `haiku` added the `resource_map.py` line 12 times of 12 and matched the response style every time. A stronger model will too.
- **Check whether the one cause survives a stronger model and a normal sandbox.** `OperationMembers` rests on 2 tasks, and part of it is that the agent cannot read installed dependencies. Run the working baseline on the new model first and look at 10211 and 10373 before reusing `moto-diagnosed.patch`.
- **Let the agent read the installed dependencies, or say plainly that it cannot.** 8 of 74 moto baseline attempts had a denied tool call, 4 of them a search for the botocore model.
- **Keep the mechanical check of a cause.** Grading the agent's diff plus only the missing piece took minutes and turned an unsure reading into a yes or no. It should be a step of the engine.
- **Expect cloud-custodian to need different tasks, not a different file.** With the current task set its failures are almost all task-side. A stronger model may pass more of the `AgentError` share (3 attempts) and none of the rest.
- **Store the whole hidden-test log.** Only the last 1,500 characters are kept, and for 4 tasks the error line was cut off.
- **Plan for the wall time.** With `--jobs 6` the moto held-out round of 111 attempts took 27 minutes, with the load at 3 to 5 of 8 cores, so `--jobs 8` is possible.
- **The fixed prompt line makes some agents skip tests.** It says "then stop", and 3 attempts gave that as the reason for not running tests.
