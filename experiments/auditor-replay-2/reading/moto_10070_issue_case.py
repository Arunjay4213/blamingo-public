"""The issue's own case of moto 10070, run on a tree mounted at /work: RunTask with a capacityProviderStrategy naming a
provider backed by an Auto Scaling group, and no launchType. Through boto3 and mock_aws, as a user of moto calls it,
with no container instance and then with the group's instance registered; and through moto's Flask test client, the
way the sealed suite calls moto, with the FARGATE provider. It is not a test and no suite reads it (reading-pilot-2.md)."""

import json

import boto3
from moto import mock_aws


def setup(ecs, asg, cluster):
    asg.create_launch_configuration(
        LaunchConfigurationName="lc", ImageId="ami-12c6146b", InstanceType="t2.medium"
    )
    asg.create_auto_scaling_group(
        AutoScalingGroupName="asg", LaunchConfigurationName="lc", MinSize=1, MaxSize=2,
        DesiredCapacity=1, AvailabilityZones=["us-east-1a"],
    )
    group = asg.describe_auto_scaling_groups(AutoScalingGroupNames=["asg"])["AutoScalingGroups"][0]
    ecs.create_capacity_provider(
        name="cp", autoScalingGroupProvider={"autoScalingGroupArn": group["AutoScalingGroupARN"]}
    )
    ecs.create_cluster(clusterName=cluster, capacityProviders=["cp"])
    ecs.register_task_definition(
        family="app", containerDefinitions=[{"name": "c", "image": "busybox", "memory": 128}]
    )
    return [i["InstanceId"] for i in group["Instances"]]


def run(ecs, cluster):
    try:
        tasks = ecs.run_task(
            cluster=cluster, taskDefinition="app",
            capacityProviderStrategy=[{"capacityProvider": "cp", "weight": 1}],
        )["tasks"]
        task = tasks[0]
        return (f"{len(tasks)} task(s), capacityProviderName={task.get('capacityProviderName')}, "
                f"containerInstanceArn={'set' if task.get('containerInstanceArn') else 'none'}")
    except Exception as error:
        return f"{type(error).__name__}: {error}"


@mock_aws
def with_no_container_instance():
    ecs = boto3.client("ecs", region_name="us-east-1")
    asg = boto3.client("autoscaling", region_name="us-east-1")
    ids = setup(ecs, asg, "test-cluster")
    listed = ecs.list_container_instances(cluster="test-cluster")["containerInstanceArns"]
    return f"ASG instances={len(ids)}, ECS container instances={len(listed)} -> " + run(ecs, "test-cluster")


@mock_aws
def with_the_group_instance_registered():
    ecs = boto3.client("ecs", region_name="us-east-1")
    asg = boto3.client("autoscaling", region_name="us-east-1")
    ids = setup(ecs, asg, "test-cluster")
    ecs.register_container_instance(
        cluster="test-cluster", instanceIdentityDocument=json.dumps({"instanceId": ids[0]})
    )
    return "after RegisterContainerInstance of the ASG's instance -> " + run(ecs, "test-cluster")


def flask_client_fargate():
    from moto.moto_server.werkzeug_app import create_backend_app

    client = create_backend_app("ecs").test_client()

    def call(action, payload):
        response = client.post("/", data=json.dumps(payload), headers={
            "X-Amz-Target": f"AmazonEC2ContainerServiceV20141113.{action}",
            "Content-Type": "application/x-amz-json-1.1"})
        return response.status_code, response.data.decode()

    call("CreateCluster", {"clusterName": "flask-cluster"})
    call("RegisterTaskDefinition", {"family": "app", "containerDefinitions": [
        {"name": "c", "image": "busybox", "memory": 128}]})
    try:
        status, text = call("RunTask", {"cluster": "flask-cluster", "taskDefinition": "app",
                                        "capacityProviderStrategy": [{"capacityProvider": "FARGATE", "weight": 1}]})
    except Exception as error:
        return f"{type(error).__name__}: {error}"
    if status != 200:
        return f"HTTP {status}: {text[:200]}"
    task = json.loads(text)["tasks"][0]
    return f"HTTP 200, capacityProviderName={task.get('capacityProviderName')}"


print("boto3 and mock_aws, ASG provider, nothing registered:", with_no_container_instance())
print("boto3 and mock_aws, ASG provider:", with_the_group_instance_registered())
print("Flask test client, FARGATE provider, no instance:", flask_client_fargate())
