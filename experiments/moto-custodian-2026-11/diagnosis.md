# Diagnosis of working-set failures (label `baseline`)

Each failed attempt gets exactly one class.
When more than one applies, the first in this order wins: `Infrastructure`, `HiddenName`, `RanOut`, `VagueTask`, `RepoKnowledge`, `AgentError`.
`HiddenName` wins because a correct fix written another way still fails, so no repository change could turn that attempt into a pass.

How the reading was done:

- Two helper agents, one per repo, read every failed attempt: prompt, diff, test calls, final message, hidden test output, the code of the failing hidden test, and the gold patch. They were given the class order and the four checks a `RepoKnowledge` claim needs.
- Neither helper classed any attempt as `RepoKnowledge`.
- I checked the two expected traps from the attempt diffs myself, read 10889, 11198, 10880, 10924, 10211 and 10373 in full, and changed one thing: 10211 and 10373 (4 attempts) from `VagueTask (unsure)` to `RepoKnowledge`, after the mechanical checks in the section "The one counted cause".
- The other rows are the helpers' reading and were not checked again. Rows marked "(unsure)" are theirs.
- The stored hidden-test log is the last 1,500 characters per attempt. Where the error line is cut off, the row says so.

## Counts

| Class | moto: failed attempts | moto: tasks | cloud-custodian: failed attempts | cloud-custodian: tasks |
|---|---|---|---|---|
| HiddenName | 8 | 10262, 10270, 10286, 10407, 10430 | 12 | 10505, 11015, 11050, 11063, 11159, 11198 |
| VagueTask | 6 | 10044, 10313, 10407, 10412 | 17 | 10880, 10889, 10924, 10929, 10985, 11042, 11119, 11215, 11317 |
| AgentError | 9 | 10068, 10130, 10272, 10297, 10555 | 3 | 10934, 11239 |
| RepoKnowledge | 4 | 10211, 10373 | 0 | - |
| RanOut | 1 | 10044 | 0 | - |
| Infrastructure | 0 | - | 0 | - |
| Total | 28 in 15 tasks | | 32 in 17 tasks | |

The cloud-custodian counts leave out the two rows of 10634, whose grades were made before the `recheck` of 2026-11-17 19:04 moved `test.env` into its test patch and count nowhere (review B3); with them it was `HiddenName` 14 and 34 in 18 tasks.

moto 10044 and 10407 each have their two attempts in two classes.
No baseline attempt ended `Errored`.

## The two expected traps

Both were tested as hypotheses, and neither showed up.

### cloud-custodian: the `resource_map.py` line

6 working tasks have a gold patch that adds a `resource_map.py` line.
In all 12 baseline attempts of those tasks the agent's diff adds the map line for every new resource.

| Task | Attempt | Outcome | Map line added | Same key and class path as the gold line |
|---|---|---|---|---|
| 10634 | #1, #2 | Fail, Fail | yes | no: the agent put the classes in new modules of its own and its lines point there |
| 10872 | #1, #2 | Pass, Pass | yes | yes |
| 10889 | #1, #2 | Fail, Fail | yes | yes |
| 10988 | #1, #2 | Pass, Pass | yes | yes |
| 11015 | #1, #2 | Fail, Fail | yes | yes |
| 11159 | #1, #2 | Fail, Fail | yes | yes |

- No failure follows from a missing or wrong map line. The 8 failed attempts are classed below on other grounds.
- The step is not in the developer docs the helper searched (`git grep -i resource_map <base> -- docs/source/developer '*.md'` finds nothing; `docs/source/aws/contribute.rst` line 75 does name it), and the agent found it every time.
- These tasks are still harder than the rest: 4 of their 10 counted attempts passed (10634's two grades count nowhere), against 36 of 68 for the whole working set. The reason is what their hidden tests check, not the map.

### moto: the old and the new response path

For every baseline attempt of the 20 working tasks whose gold patch changes a `responses.py`, the helper compared the style of the service at the base commit with the style of the agent's handler.
Styles: (i) `automated_parameter_parsing = True` with `ActionResult`, (ii) `ActionResult` with parameters read by hand, (iii) `json.dumps` with `_get_param` or `json.loads(self.body)`.

- In every attempt the agent wrote its handler in the style the service already uses.
- No attempt returned `json.dumps` in an `ActionResult` service, used the wrong parameter casing, or left out the `urls.py` route.
- No hidden test failure follows from a style mismatch.

## The one counted cause: `OperationMembers` (moto)

**What happens.**
The agent adds an AWS operation and implements the request and response members the task text lists.
The operation has more members in the botocore model, and the hidden tests use one of them.

**What in the repo can be changed.**
botocore is installed in the test environment and is not in the checkout, and nothing in the repo prints an operation's members or tells the agent that the model, not the task text, is the contract.
The fix adds both: a helper the agent can run through the test command, and three lines of `AGENTS.md`.

| Task | Operation | Member left out | Attempts | Failing hidden test |
|---|---|---|---|---|
| 10211 | `pipes.UpdatePipe` | `SourceParameters` (request) | #1, #2 | `test_update_pipe_all_fields`: `KeyError: 'SourceParameters'` |
| 10373 | `guardduty.CreateIPSet`, `GetIPSet` | `Tags` (request and response) | #1, #2 | `test_get_ip_set`, `test_get_ip_set__not_activated`: `KeyError: 'Tags'` |

The four checks, with the evidence:

| Check | 10211 | 10373 |
|---|---|---|
| Not in the task prompt | The prompt lists "description, desired state, role ARN, enrichment, target and their parameters, log configuration and KMS key". No source parameters. | The prompt's notes cover status, `expectedBucketOwner`, errors and listing. No tags. |
| True at the base commit | Printed in the container at base `668ddf2`: `UpdatePipe` request members include `SourceParameters`. | Printed in the container at base `9250964`: `CreateIPSet` request and `GetIPSet` response include `Tags`. |
| The failure is caused by its absence | Neither attempt's diff under `moto/` has `SourceParameters` or `source_parameters`. `grade --diff` on attempt #1's diff: Fail. On the same diff plus `source_parameters` passed through `update_pipe` (4 added lines): Pass. | Neither attempt's diff under `moto/` adds a line with `tags`. `grade --diff` on attempt #1's diff: Fail. On the same diff plus tags read, stored and returned (5 added lines): Pass. Attempt #2's final message says tags were "not stored, because your notes did not mention them". |
| Could a careful agent have found it | Yes, in the same file: `create_pipe` reads `SourceParameters` at `moto/pipes/responses.py` line 30 and `describe_pipe` returns it at line 92. | Partly: `create_detector` reads `tags` at `moto/guardduty/responses.py` line 34. The agent did look for the model: attempt #1 has a denied Grep and attempt #2 a denied Glob for `service-2.json`, which is outside the workspace. |

It holds at the other base commits it would apply to: botocore is a dependency of moto at every base commit, so the model is in every image, and `scripts/` exists and has no `aws_operation.py` at any of the 53 base commits of the 74 tasks.

**Why this is a border case.**
The helper agent classed both tasks as `VagueTask (unsure)`, because the prompts list behaviour in detail and leave these members out, and `VagueTask` comes before `RepoKnowledge` in the order.
I count them as `RepoKnowledge` for three reasons.
The task names the AWS operation, and for a mock of AWS the operation's public model is the specification, which the engine's own fairness rule also treats as given.
The agent tried to read that model and the sandbox refused.
And the check above shows the one missing member is the whole failure.
A reader who keeps `VagueTask` gets no counted cause for moto either, and then this experiment has no diagnosed arm at all.

**A third task shows the same habit and does not count.**
In 10270 (`dms.ModifyReplicationInstance`) both attempts left out the request member `ReplicationInstanceIdentifier`, so the rename did nothing (`assert 1 == 0`).
The same hidden tests also need the error code `InvalidParameterCombinationException`, which the task never gives, so the attempts are `HiddenName` and the fix cannot make them pass.

**Part of the cause is the sandbox.**
On a developer machine an agent can open botocore's `service-2.json`.
Here it cannot read outside the workspace, and 4 baseline attempts were refused that read (10209 #1, 10277 #2, 10373 #1, 10373 #2).
So the size of this cause in this run is not the size it would have for an agent with a normal shell.

No other cause has 2 tasks behind it, in either repo.

## moto: one row per failed attempt

| Task | Attempt | Class | Evidence |
|---|---|---|---|
| 10044 | #1 | VagueTask | 10 hidden tests fail, for example `test_tag_and_untag_resources_acm` ("Service not yet supported") and a range check on `TagsPerPage`. The prompt says "finalize integration", names no service and no range check. The agent migrated two services that are not in the gold patch and stopped. |
| 10044 | #2 | RanOut | Ended at the turn limit with no final message, 8 files into a 67-file change; 13 hidden tests fail. |
| 10068 | #1 | AgentError (unsure) | `test_describe_server_omits_unset_optional_fields`: `'WorkflowDetails' not in {...}` fails. The agent's helper drops `None` and empty dicts but not a structure of empty lists. |
| 10068 | #2 | AgentError | Same test: `'EndpointDetails': {}` stays, because the agent's helper leaves empty nested dicts. |
| 10130 | #2 | AgentError | `test_delete_objects_if_match_etag`: `'PreconditionFailed' == 'NoSuchKey'` fails. The prompt says "in a similar fashion to" `DeleteObject`, whose code raises the missing-key error; attempt #1 copied that and passed. |
| 10211 | #1 | RepoKnowledge | `OperationMembers`: `update_pipe` has no `SourceParameters`. See the section above. The helper agent's class was `VagueTask (unsure)`. |
| 10211 | #2 | RepoKnowledge | Same test, same omission. |
| 10262 | #1 | HiddenName | Two tests want `'execution'` before `'domain'` in the combined validation message. The prompt says only that AWS "combines the messages". 36 other tests pass. |
| 10262 | #2 | HiddenName | Same two tests, same order. |
| 10270 | #1 | HiddenName | `test_modify_replication_instance_update_engine_major_version`: `DID NOT RAISE ClientError`; it wants the code `InvalidParameterCombinationException`, which the prompt never gives. A second failure is the agent's: it left out `ReplicationInstanceIdentifier`. |
| 10270 | #2 | HiddenName | Same two failures. |
| 10272 | #1 | AgentError | `test_between_function_operands_cannot_be_null`: `DID NOT RAISE ClientError`. The agent raises while evaluating an item, and the test scans an empty table (read from the code, not reproduced). The gold fix raises when the expression is built. |
| 10272 | #2 | AgentError | Same test, same place. No test call. |
| 10286 | #2 | HiddenName | `test_delete_nonexistent_file_system` wants the text "File system 'fs-...' does not exist.". The prompt gives the code, not the text. The agent reused the repo's existing wording; attempt #1 happened to write the expected text. |
| 10297 | #1 | AgentError | `test_dynamo_type_number_size[0-2]`: `1 == 2` fails. The agent strips zeros, so `"0"` has no digits left. |
| 10297 | #2 | AgentError | `test_dynamo_type_number_size[...-20]`: `15 == 20` fails; the agent's `Decimal` rounding cuts long numbers (read from the code). No test call. |
| 10313 | #1 | VagueTask | The task is "Automated changes by create-pull-request": new EC2 instance types from live AWS. The agent said it cannot fetch them and changed nothing. |
| 10313 | #2 | VagueTask | Same. |
| 10373 | #1 | RepoKnowledge | `OperationMembers`: no tags on IP sets. See the section above. The helper agent's class was `VagueTask (unsure)`. |
| 10373 | #2 | RepoKnowledge | Same two tests. No test call, because the agent mistyped the wrapper path. |
| 10407 | #1 | VagueTask | `test_s3_presigned_request_using_requests_is_recorded_once`: `['PUT','PUT','GET','GET'] == ['PUT','GET']` fails. The prompt is about `upload_part` hanging and never mentions the recorder. |
| 10407 | #2 | HiddenName (unsure) | The same recorder test, and `test_performance_for_url_with_many_dots`, which calls an internal function with a new argument type. Error line cut off. |
| 10412 | #1 | VagueTask | `test_failed_delete_preserves_target_group_attachments` wants a deleted target group still attached after a delete that fails for another reason. The prompt asks to keep surviving attachments. |
| 10412 | #2 | VagueTask | Same. |
| 10430 | #1 | HiddenName | 5 DynamoDB tests want exact new error texts, such as the prefix "1 validation error detected: ". The prompt says "fixes some DynamoDB error messages". |
| 10430 | #2 | HiddenName | Same 5 tests. |
| 10555 | #1 | AgentError (unsure) | 46 EKS tests fail on the error code. The prompt says several services are migrated and `AWSError` is removed; the agent migrated 4 services, not EKS, and kept `AWSError`. |
| 10555 | #2 | AgentError (unsure) | Same 46 tests; 3 services migrated. |

## cloud-custodian: one row per failed attempt

| Task | Attempt | Class | Evidence |
|---|---|---|---|
| 10505 | #1 | HiddenName | The hidden recordings hold only `es.UpdateElasticsearchDomainConfig`. The agent called the opensearch client's `update_domain_config`, the call the issue links to. `OSError: response file (.../es.UpdateDomainConfig_1...) not found`. |
| 10505 | #2 | HiddenName | Same call, same error. |
| 10634 | #1 | HiddenName | Two hidden tests read the environment variable `AZURE_OPENAI_DEPLOYMENT_NAME`, which only the gold patch adds to `test.env`. `TypeError: endswith first arg must be str ..., not NoneType`. |
| 10634 | #2 | HiddenName | Same two tests. Two delete tests also fail; error lines cut off. |
| 10880 | #1 | VagueTask | `test_csv_column_ragged_rows_raise` asserts a short row still raises `IndexError`. The prompt says the change "skips rows that do not contain the requested column". |
| 10880 | #2 | VagueTask | Same. |
| 10889 | #1 | VagueTask | `test_vertexai_job_cancel_skips_non_cancellable_states`, also run on an existing resource, needs a state filter on cancel actions that the prompt never asks for. 36 other tests pass, the new resource's replay included. |
| 10889 | #2 | VagueTask | Same. |
| 10924 | #1 | VagueTask | The hidden test asserts a `c7n:Policy` annotation set to None. The prompt says only "Initialize policy = None before the conditional block", which the agent did. No test call. |
| 10924 | #2 | VagueTask | Same. |
| 10929 | #1 | VagueTask | `test_missing_value_batch_has_no_metrics` uses `missing-value: -1` on an empty batch. The prompt names only the `missing-value: 0` case, which the agent fixed. |
| 10929 | #2 | VagueTask | Same. |
| 10934 | #1 | AgentError (unsure) | `test_value_from_takes_precedence_over_value_path`: `get_values` called 2 times, expected once. The agent recomputes everything per resource. |
| 10934 | #2 | AgentError (unsure) | Same. |
| 10985 | #2 | VagueTask | The one-line prompt does not say which resource; the agent fixed `directconnect-gateway`, the test checks `directconnect`. |
| 11015 | #1 | HiddenName | Six tests check things the prompt does not give: an exact mock call, an exact URN, and swallowing "API disabled" errors. |
| 11015 | #2 | HiddenName | Same six tests. |
| 11042 | #1 | VagueTask | Two tests expect `PolicyValidationError` with `validate=False`. The prompt asks only to take policy types from the boto model. |
| 11042 | #2 | VagueTask | Same. |
| 11050 | #1 | HiddenName | The tests pass hand-made resources that carry only `KeyManager: 'AWS'` and an `Id`; the prompt defines the cases by alias and ARN. This attempt also left half of the task undone. |
| 11050 | #2 | HiddenName | Both halves done as the prompt words them; the same eight tests fail. |
| 11063 | #1 | HiddenName | A test asserts `data_containers.list(..., list_view_type='All')` and the recordings hold `listViewType=All`. The prompt asks only for an `archive` action. Error line cut off. |
| 11063 | #2 | HiddenName | Same four tests. |
| 11119 | #1 | VagueTask | All seven failing tests target `azure.vnet`. The prompt asks for a filter on `azure.networkwatcher`, which the agent built. Error line cut off. |
| 11119 | #2 | VagueTask | Same. |
| 11159 | #1 | HiddenName | A test asserts `environment_containers.list(..., list_view_type='All')`. The agent copied the sibling resource, which calls the list without it. Error line cut off. |
| 11159 | #2 | HiddenName | Same four tests. |
| 11198 | #1 | HiddenName | The hidden recordings hold only `tagging.GetResources`. The agent fetched tags with `get_instance_profile`, the way `iam-role` does. `OSError: response file ... not found` in 13 tests. |
| 11198 | #2 | HiddenName | Same call. The agent wrote 23 recordings of its own so old tests pass; the two new tests fail on the missing recording. |
| 11215 | #1 | VagueTask | The tests still assert that `UPDATE_ROLLBACK_COMPLETE` is updatable, which the prompt lists as ineligible. |
| 11215 | #2 | VagueTask | Same. |
| 11239 | #2 | AgentError (unsure) | The prompt says "Add support for ecs attachments"; the agent excluded those volumes, attempt #1 included them and passed. |
| 11317 | #1 | VagueTask | Five tests check rules for a Null guard, negated set operators and `IfExists`. The prompt is a title and a link the agent cannot open. |
| 11317 | #2 | VagueTask | Same. |

### Why cloud-custodian has no cause

- **Recorded data fixes the exact call.** In 10505, 11198, 11063 and 11159 the agent's code makes a cloud API call that differs from the one in the hidden recordings. No convention at the base commit says which call to use: in `c7n/resources/iam.py` both ways of fetching tags exist side by side, `list_view_type` appears nowhere under `tools/c7n_azure/c7n_azure` at 11063's base, and at 11159's base the sibling resource calls the list without it. So these are `HiddenName`.
- **10505 is the closest to repo knowledge**, with one task: every action in `c7n/resources/elasticsearch.py` uses `client('es')`. The issue itself links to the opensearch call, so the agent did what the task says.
- **The rest is the tasks.** In 9 tasks the hidden tests check a second behaviour the prompt does not ask for, or contradict the prompt.

## Wasteful behaviour that did not decide a failure

Counted over every baseline attempt, passed ones included.

| Behaviour | moto (74 attempts, 121 test calls) | cloud-custodian (70 attempts, 127 test calls) |
|---|---|---|
| Test call on a path that does not exist | 2 calls | 13 calls in 10 attempts, 46 s; 9 guess a `test_policy.py` in the GCP or Azure package, where there is none |
| Test call over 60 s | 8 calls, 988 s of the 1,977 s of test time: `tests/test_sqs` about 100 s (10348 and 10403, both attempts), `tests/test_cloudformation` with `-n auto` 120 s (10424, both), a set with `tests/test_batch` 168 and 179 s (10555, both) | 2 calls, 447 s of 1,874 s, both in 11015 on that task's own new tests |
| Test call killed for memory | 2, both `-n auto` on `tests/test_cloudformation` (10424) | 0 |
| Test call killed at the time limit | 0 | 0 |
| No test call at all | 6 attempts (10064 #1, 10272 #2, 10297 #2, 10313 #1 and #2, 10373 #2); three say the prompt told them to stop | 3 attempts (10924 #1 and #2, 10969 #2) |
| Denied read of the botocore model | 4 attempts | - |
| Ended at the turn limit | 1 | 0 |
| Wrote its own recordings | - | 7 attempts, 6 of them passed |

- The moto lines are used in the diagnosed file's "Running tests" section.
- The cloud-custodian lines are too small to carry a file: the wrong paths cost 46 s in total, and the slow calls belong to one task.
- In the `tests/test_batch` calls, 10 job tests fail because they need Docker, which the container does not have.
