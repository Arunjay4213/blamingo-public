"""A case of moto 10412 the ticket does not state, run on a tree mounted at /work: an Auto Scaling group attached to a
target group that is then deleted, whose delete fails for another reason (an instance with termination protection).
It prints the error and whether the group still lists the deleted target group afterwards, which is what the team's
tests check and the stored attempts change. It is not a test and no suite reads it (reading-rest-batch-2.md)."""

import boto3
from botocore.exceptions import ClientError
from moto import mock_aws


@mock_aws
def run():
    ec2 = boto3.client("ec2", region_name="us-east-1")
    elbv2 = boto3.client("elbv2", region_name="us-east-1")
    asg = boto3.client("autoscaling", region_name="us-east-1")
    vpc = ec2.create_vpc(CidrBlock="10.0.0.0/16")["Vpc"]["VpcId"]
    subnet = ec2.create_subnet(VpcId=vpc, CidrBlock="10.0.0.0/24")["Subnet"]["SubnetId"]
    arn = elbv2.create_target_group(Name="t", Protocol="HTTP", Port=80, VpcId=vpc)["TargetGroups"][0]["TargetGroupArn"]
    asg.create_launch_configuration(LaunchConfigurationName="lc", ImageId="ami-12345678", InstanceType="t2.micro")
    asg.create_auto_scaling_group(AutoScalingGroupName="asg", LaunchConfigurationName="lc", MinSize=1, MaxSize=1,
                                  DesiredCapacity=1, VPCZoneIdentifier=subnet, TargetGroupARNs=[arn])
    instance = asg.describe_auto_scaling_groups()["AutoScalingGroups"][0]["Instances"][0]["InstanceId"]
    ec2.modify_instance_attribute(InstanceId=instance, DisableApiTermination={"Value": True})
    elbv2.delete_target_group(TargetGroupArn=arn)
    try:
        asg.delete_auto_scaling_group(AutoScalingGroupName="asg", ForceDelete=True)
        print("delete with termination protection: succeeded")
    except ClientError as error:
        print("delete with termination protection:", error.response["Error"]["Code"])
    groups = asg.describe_auto_scaling_groups()["AutoScalingGroups"]
    print("group left:", len(groups), "TargetGroupARNs kept:", bool(groups and groups[0]["TargetGroupARNs"] == [arn]))


run()
