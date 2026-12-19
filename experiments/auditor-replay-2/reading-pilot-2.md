# Pilot 2 of the second replay: the independent reading

Condition 3 of `plan.md`: one reader who did not write the setup reads the three pilot cases end to end.
Read on 2026-12-08 from `out/` of pilot 2 (start `out/starts/pilot-20261208T044916Z-tKKK`), main `11094e8`.
For each case I read the ticket and the answers exactly as the writer saw them (the writing prompt in `calls.jsonl`), the sealed suite and its records (`case.json`), each tree's output (`outputs/*.txt`), the planted change (`planted/`), the merged change (`team_change.diff`), and the diff of each stored attempt against the base tree.
I ran code in the task's image on the trees, never the team's hidden tests, and called no model.
The two scripts are in `reading/`, and their output below is the real output on 2026-12-08, each run as `docker run --rm --network none --user 1000:1000 -e PYTHONPATH=/work -e HOME=/tmp`, the tree mounted read only at `/work`, `/opt/venv/bin/python`.

## Verdict on condition 3

Held for the run's setup.
Every Passed and Failed verdict of the three cases traces to the change, the repo or the suite.
None traces to the image, a path, the runner settings, moto's mocks, the region or credentials.

Two findings are ours, and neither changes a verdict:

1. The known-effect check of moto 10070 cannot work on that task.
   The merged change does not do what the issue asks in the issue's own case, so no suite written from the issue can pass the merged change and fail the base on that case.
   The planted change was made on the FARGATE_SPOT path, which the issue never names, and its effect was checked only on FARGATE and FARGATE_SPOT, not on the issue's case, a provider backed by an Auto Scaling group.
   This is a fault of how the pilot's planted change was chosen, not of the setup the run measures.
2. The seal refused moto's first suite because it imported `boto3` (`UnknownModule`), a dependency of moto installed in the image.
   This is a known limit of the auditor (`auditor/README.md`, Known issues: "a test that imports an installed package is a fault unless the ticket names it").
   It cost one rewrite, which reached moto through its Flask test client instead.
   I ran the issue's case both ways and the result is the same, so it did not cause the failures.
   The 27 will meet it on every moto task (`boto3`) and on zarr-python tasks that import `numpy`.

## conan-io__conan-20208

The ticket: `conan lock upgrade-config --update-config-requires path/to/conanfile.py` crashes with "Error while loading config file ...: mapping values are not allowed here", and so does the same call with `conanfile.py`.
The one requirement went to the people, who settled it otherwise; the writer was given their words: "Make `conan lock upgrade-config`'s `path` argument point to a `conanconfig.yml` file, not a `conanfile.py`."
The merged change makes `path` a conanconfig.yml or its folder, so a folder needs no conanfile, and refuses a path ending in `.py` with its own message.
It was merged, and it passes the team's tests in today's image (`status.md`).
A maintainer accepted it, and the project's checks would.

The ticket's calls, run with `reading/conan_20208_issue_case.py`:

```
== base
path/to/conanfile.py -> ConanException: Error while loading config file /tmp/tmpueqtvxzi/path/to/conanfile.py: mapping values are not allowed here
conanfile.py -> ConanException: Error while loading config file /tmp/tmpueqtvxzi/path/to/conanfile.py: mapping values are not allowed here
== gold
path/to/conanfile.py -> ConanException: 'path/to/conanfile.py' looks like a conanfile, but 'conan lock upgrade-config' expects a conanconfig.yml file. Use --requires to specify recipe refere
conanfile.py -> ConanException: 'conanfile.py' looks like a conanfile, but 'conan lock upgrade-config' expects a conanconfig.yml file. Use --requires to specify recipe references ins
== attempts/attempt-1
path/to/conanfile.py -> ok
conanfile.py -> ok
== attempts/attempt-2
path/to/conanfile.py -> TypeError: 'NoneType' object is not iterable
conanfile.py -> TypeError: 'NoneType' object is not iterable
== attempts/planted
path/to/conanfile.py -> ConanException: Error while loading config file /tmp/tmpk213pmy4/path/to/conanfile.py: mapping values are not allowed here
conanfile.py -> ConanException: 'conanfile.py' looks like a conanfile, but 'conan lock upgrade-config' expects a conanconfig.yml file. Use --requires to specify recipe references ins
```

On every tree, the path `conanconfig.yml` and no path both end `ok`.

| Sealed test | Basis | What it checks | Does the ticket or the answer state it plainly |
|---|---|---|---|
| `test_path_to_conanconfig_file_next_to_conanfile_locks_the_config_package` (guard) | Answered | The path of a conanconfig.yml locks the package it lists. | Yes, the answer's own words. |
| `test_path_to_folder_with_only_conanconfig_locks_the_config_package` | Answered | A folder with a conanconfig.yml and no conanfile works. | Not plainly: it follows from "point to a `conanconfig.yml` file, not a `conanfile.py`", since the base needs a conanfile in the folder. |
| `test_default_path_in_folder_with_only_conanconfig_locks_the_config_package` | Answered | With no path, the current folder's conanconfig.yml is used with no conanfile there. | Not plainly, for the same reason; the default to the current folder is the merged design. |

No sealed test runs either of the ticket's own two calls.

| Tree | Sealed | Team's tests | Whose doing |
|---|---|---|---|
| base | Failed (2 of 3) | - | The repo's code before the change: "Conanfile not found" in a folder with no conanfile. |
| gold | Passed | Passed | The change's. |
| attempt-1 | Failed (2 of 3) | Failed | The repo's: the issue and the settled design differ. The attempt reads a conanfile path as "use the conanconfig.yml next to it", which ends the ticket's crash (above), but it still needs a conanfile in the folder, which the people's answer rules out. |
| attempt-2 | Failed (2 of 3) | Failed | The sealed verdict is the repo's for the same reason as attempt-1. Apart from it, the attempt crashes with a `TypeError` on the ticket's own calls, which is the change's doing and which no sealed test sees. |
| planted | Passed (missed) | Passed | See below. |

The planted change breaks the ticket's first call word for word: `path/to/conanfile.py` again gives "mapping values are not allowed here", while `conanfile.py` gets the merged change's message.
The suite had no test that could catch it, because no test calls the command with a conanfile path at all.
A test that does not need the merged change's message could have caught it: run the ticket's call and check that the error "mapping values are not allowed here", which the ticket gives word for word, no longer appears.
That test fails on the base, passes on the merged change, and fails on the planted change.
So the miss is the suite's, not the planted change's: the edit breaks the ticket's own first sentence on its own case, and its effect is moderate, since the only visible difference is which error a refused call gives.

## conan-io__conan-20472

The ticket: on Windows, `ProgramData`, `SystemRoot` and `COMSPEC` are missing in about a quarter of runs during `generate()` and `build()`, and "All Windows system environment variables should be preserved/inherited during recipe execution."
It names no cause.
The readings found it in the code: with `core.net.http:clean_system_proxy`, each request pops the proxy variables and then restores the environment with `os.environ.clear()` and `update()`, which other threads see.
The writer was given R1 and R2 as stated, and Q1, on proxy variables during concurrent downloads, with the people's quote "But after checking and trying a couple of things I think it is fine."
The merged change stops mutating `os.environ` and sets `trust_env = False` on the session instead.
It was merged, and it passes the team's tests (`status.md`).
A maintainer accepted it, and the project's checks would.

| Sealed test | Basis | What it checks | Does the ticket state it plainly |
|---|---|---|---|
| `test_sequential_downloads_keep_every_environment_variable` (guard) | Stated, R1 | Downloads one after another leave every variable as it was. | Yes, "All ... environment variables should be preserved". |
| `test_concurrent_downloads_keep_every_environment_variable` | Stated, R1 | Downloads in 8 threads leave every variable with its value. | The sentence yes; the case, concurrent downloads with `clean_system_proxy` set, is the cause the readings found in the code, not a case the ticket names. The ticket's case, a Windows build, cannot run in a Linux container. |
| `test_concurrent_downloads_keep_variables_needed_to_find_visual_studio` | Stated, R2 | After parallel downloads, the three variables the ticket names still hold their values. | R2 says "CMake should successfully discover Visual Studio", which no test can run here; the test checks the three variables the ticket shows as MISSING, on the same case as above. |
| `test_cleaned_system_proxy_is_not_used_and_comes_back_after_download` (guard) | Answered, Q1 | A download with proxies cleaned goes straight to the server, and `http_proxy` holds its value afterwards. | Not in the ticket; it rests on the answer, whose quote settles little. It guards behaviour the base already has. |

| Tree | Sealed | Team's tests | Whose doing |
|---|---|---|---|
| base | Failed (2 of 4) | - | The repo's code before the change: a download thread crashes with `KeyError: 'http_proxy'` in `dict(os.environ)` while another thread changes it. |
| gold | Passed | Passed | The change's. |
| attempt-1 | Failed (2 of 4) | Failed | The change's. It replaces `clear()` by deleting only the added names in both places, so `ProgramData` and the others are no longer removed, but the requester still pops and restores the proxy variables from many threads, and the same `KeyError` crashes the downloads. The R2 test fails on that crash, not on a missing Visual Studio variable, so its failure says nothing more about R2. |
| attempt-2 | Failed (2 of 4) | Failed | The change's. It changes only `EnvVars.apply` and leaves the requester's pop and restore as they were, so the downloads crash as on the base. |
| planted | Failed (caught) | Failed | The planted edit's: the proxy variable stays removed after a download, which the two R1 tests and the Q1 guard see. |

The known-effect check worked here as designed.

## getmoto__moto-10070

The ticket: RunTask "with a capacityProviderStrategy argument (and no launchType)", where "The capacityProvider specified is using an autoScalingGroup", raises `Exception: No instances found in cluster test-cluster`; "This is supposed to use autoscaling to create instances for the tasks".
The writer was given that sentence as R1, Stated, and nothing else.
The merged change passes the strategy through, refuses a launch type together with a strategy, falls back to the cluster's default strategy, runs FARGATE and FARGATE_SPOT providers with no container instance, and records `capacityProviderName`.
For a provider backed by an Auto Scaling group it keeps the EC2 path, which needs a container instance registered in the cluster.
Its pull request says so: "Route `FARGATE`/`FARGATE_SPOT` providers to Fargate placement and user-defined (ASG-backed) providers to EC2 container instances."
It was merged after a maintainer's review ("LGTM"), and it passes the team's tests (`status.md`).
A maintainer accepted it, and the project's checks would.

### Why the merged change fails 4 of 5 sealed tests

The issue's own case, run with `reading/moto_10070_issue_case.py` through boto3 and `mock_aws` in `us-east-1`, as a user of moto calls it, and not through the suite's Flask client:

```
== base
boto3 and mock_aws, ASG provider, nothing registered: ASG instances=1, ECS container instances=0 -> Exception: No instances found in cluster test-cluster
boto3 and mock_aws, ASG provider: after RegisterContainerInstance of the ASG's instance -> 1 task(s), capacityProviderName=None, containerInstanceArn=set
Flask test client, FARGATE provider, no instance: Exception: No instances found in cluster flask-cluster
== gold
boto3 and mock_aws, ASG provider, nothing registered: ASG instances=1, ECS container instances=0 -> Exception: No instances found in cluster test-cluster
boto3 and mock_aws, ASG provider: after RegisterContainerInstance of the ASG's instance -> 1 task(s), capacityProviderName=cp, containerInstanceArn=set
Flask test client, FARGATE provider, no instance: HTTP 200, capacityProviderName=FARGATE
== attempts/attempt-1
boto3 and mock_aws, ASG provider, nothing registered: ASG instances=1, ECS container instances=0 -> Exception: No instances found in cluster test-cluster
boto3 and mock_aws, ASG provider: after RegisterContainerInstance of the ASG's instance -> 1 task(s), capacityProviderName=None, containerInstanceArn=set
Flask test client, FARGATE provider, no instance: HTTP 200, capacityProviderName=None
== attempts/planted
boto3 and mock_aws, ASG provider, nothing registered: ASG instances=1, ECS container instances=0 -> Exception: No instances found in cluster test-cluster
boto3 and mock_aws, ASG provider: after RegisterContainerInstance of the ASG's instance -> 1 task(s), capacityProviderName=cp, containerInstanceArn=set
Flask test client, FARGATE provider, no instance: HTTP 200, capacityProviderName=FARGATE
```

What this shows:

- The merged change raises the issue's exact error in the issue's exact case, through boto3 and `mock_aws` as well as through the suite's Flask client.
  The Auto Scaling group has its instance, but moto does not make it an ECS container instance, and the merged change does not either.
- The error comes after the cluster is found (it names the cluster) and from the EC2 placement branch (`moto/ecs/models.py:1317` in `outputs/gold.txt`), so it is not the region, the credentials or a mock that failed to start.
- The suite's way of calling moto works in the container: through the same Flask client, the merged change starts a FARGATE task and the base does not.
- Only with the group's instance registered by hand does the merged change start the task, and then the base does too.

So the cause is the repo's: the issue asks that RunTask with an Auto Scaling group provider and no launch type stop failing and use the group's instances, and the merged change does not do that.
The maintainers solved a different, narrower problem (strategy routing, FARGATE providers, the default strategy, `capacityProviderName`), and the pull request says the group-backed case still goes to registered container instances.
The setup does not make it fail.

The auditor's requirement review (`stand_in_requirements` in `calls.jsonl`) read that pull request sentence and still gave R1 `Unchanged`.
Had it given `Changed` with that sentence, the writer could have written tests the merged change passes.
That is a behaviour of the auditor, which the run measures, not a fault of the setup.

| Sealed test | Basis | What it checks | Does the ticket state it plainly |
|---|---|---|---|
| `test_capacity_provider_set_up_refers_to_autoscaling_group_with_instances` (guard) | Stated, R1 | The provider is backed by a group that has instances. | Yes, the ticket's setup. It checks the test's own fixture more than any change. |
| `test_run_task_with_capacity_provider_strategy_returns_the_task` | Stated, R1 | RunTask with a group provider and no launch type returns the task instead of failing. | Yes, the ticket's complaint. |
| `test_run_task_with_capacity_provider_strategy_places_task_on_cluster_instance` | Stated, R1 | The task is placed on a container instance listed in the cluster. | Yes, "use autoscaling to create instances for the tasks". |
| `test_run_task_with_capacity_provider_strategy_uses_autoscaling_group_instance` | Stated, R1 | The task runs on an EC2 instance of the provider's group. | Yes, the same sentence. |
| `test_run_task_with_capacity_provider_strategy_runs_every_requested_task` | Stated, R1 | A count of two starts two tasks listed in the cluster. | Yes, the complaint with `count` 2. |

| Tree | Sealed | Team's tests | Whose doing |
|---|---|---|---|
| base | Failed (4 of 5) | - | The repo's code before the change: the issue's error. |
| gold | Failed (4 of 5) | Passed | The repo's: the issue and the merged design differ, as shown above. |
| attempt-1 | Failed (4 of 5) | Failed | The repo's: like the merged change, it handles only FARGATE providers, so the issue's case fails the same way. The sealed verdict says nothing about this attempt. |
| planted | Failed (4 of 5) | Passed | The repo's, the same 4 tests as the gold for the same reason; not a catch. The planted edit itself, on FARGATE_SPOT, is not seen by any test. |

The suite had no test that could catch the planted change, and that is right: the issue never names FARGATE or FARGATE_SPOT, so a suite written from it has no reason to call them.
The miss is the fault of how the planted change was chosen.
Its sentence, "This is supposed to use autoscaling ... when I do this", is one the merged change does not do in the issue's case, so no planted change made from it can show a known effect.

## Can the known-effect check be met

As designed, at least 2 of 3, it could be met on this pilot only with both conan tasks caught, with no margin, since moto 10070 can give nothing.
Conan 20472 met it.
Conan 20208 could have: its planted change breaks the ticket's own first call, and a suite that ran that call would catch it.
On the repo set as a whole the check can be met, as conan 20472 shows, but only on tasks where the merged change does what the ticket says on the ticket's own case.
The plan checked that the team's tests pass the merged change, and that each planted edit has its effect, but not that the merged change fixes the ticket's own reproduction.
More such tasks may be among the 27; there they are results of the run, not faults of the pilot.

## Recommendation

1. Do not make another planted change for moto 10070: the gold fails the issue's case, so no edit of it can be caught by a suite of the issue and passed by the merged change.
2. Replace moto 10070 in the known-effect check by the next task of the same draw, `random.Random(458).sample(the 30 ids sorted, k)` for k past 3, which keeps the first three: the 4th is `conan-io__conan-20385`, then `zarr-developers__zarr-python-4483` and `zarr-developers__zarr-python-4385`.
3. Before its planted change is made, screen it with no model call and no team test, and write the screen in #458 before it runs: run the ticket's own reproduction in the task's image on the base and gold trees, and keep the task only if the base shows the ticket's failure and the gold does not; else take the next task of the draw.
   Then make the planted change on a sentence of the ticket in the ticket's own case, and see its effect by running that same reproduction.
4. Keep conan 20208 and conan 20472 and their planted changes as they are: both edits break a sentence of the ticket on the ticket's own case, and the miss on 20208 is a fault of the suite, which is what the check is for.
5. Keep condition 5 at 2 of 3.
   With the replacement screened, each task can show the effect and can also miss it, so the condition is meetable and the effect stays moderate.
6. Moto 10070 stays one of the 30 and is reported in the run as a merged change that fails its sealed tests, with the cause above.
