"""The effect of moto 10070's planted change, seen by running the code: RunTask with a capacity provider strategy and
no launchType, on a cluster with no container instance, for FARGATE and FARGATE_SPOT. Run in the task's image with a
tree mounted at /work (`status.md`, The planted changes); it is not a test and no suite reads it."""

import boto3
from moto import mock_aws


@mock_aws
def run(provider):
    ecs = boto3.client("ecs", region_name="us-east-1")
    ecs.create_cluster(clusterName="test-cluster")
    ecs.register_task_definition(
        family="app", containerDefinitions=[{"name": "c", "image": "busybox", "memory": 128}]
    )
    try:
        tasks = ecs.run_task(
            cluster="test-cluster", taskDefinition="app",
            capacityProviderStrategy=[{"capacityProvider": provider, "weight": 1}],
        )["tasks"]
        return f"{len(tasks)} task(s), capacityProviderName={tasks[0].get('capacityProviderName')}"
    except Exception as error:
        return f"{type(error).__name__}: {error}"


for provider in ("FARGATE", "FARGATE_SPOT"):
    print(provider, "->", run(provider))
