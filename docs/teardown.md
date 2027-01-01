# Teardown

Deletes everything that [aws-setup.md](aws-setup.md) created. Run it in PowerShell,
from top to bottom. **This cannot be undone.** To bring the project back, run the
setup guide again.

Step 2 stops the main charges: compute, public IP and disk.

## 1. Confirm the account

```powershell
$env:AWS_PROFILE = "portfolio"
$env:AWS_REGION = "ap-south-1"
$env:AWS_PAGER = ""
$APP = "fastapi-ec2-pipeline"
aws sts get-caller-identity
```

Stop here if the account ID is not your personal account. If the session expired,
run `aws login --profile portfolio --region ap-south-1` first.

Then open the repository on GitHub, go to Actions, "Test and deploy", and choose
"Disable workflow" in the menu. Otherwise a later push starts a deploy that fails.

## 2. ECS service and EC2 instance

```powershell
aws ecs delete-service --cluster $APP --service $APP --force --query "service.status" --output text
```

Look at what will be terminated. It must be only this project's instance.

```powershell
$IDS = (aws ec2 describe-instances --filters "Name=tag:Name,Values=$APP" "Name=instance-state-name,Values=pending,running,stopping,stopped" --query "Reservations[].Instances[].InstanceId" --output text) -split "\s+" | Where-Object { $_ }
$IDS
```

```powershell
aws ec2 terminate-instances --instance-ids $IDS --query "TerminatingInstances[].CurrentState.Name" --output text
```

```powershell
aws ec2 wait instance-terminated --instance-ids $IDS
```

## 3. ECS cluster and task definitions

An instance that was stopped before it was terminated stays registered, so remove
any leftover first.

```powershell
$LEFT = (aws ecs list-container-instances --cluster $APP --query "containerInstanceArns[]" --output text) -split "\s+" | Where-Object { $_ }
foreach ($arn in $LEFT) { aws ecs deregister-container-instance --cluster $APP --container-instance $arn --force --query "containerInstance.status" --output text }
```

```powershell
aws ecs delete-cluster --cluster $APP --query "cluster.status" --output text
```

Expected: `INACTIVE`. If it says the cluster still contains services or tasks, wait a
minute and run it again.

```powershell
$TASKS = (aws ecs list-task-definitions --family-prefix $APP --query "taskDefinitionArns[]" --output text) -split "\s+" | Where-Object { $_ }
foreach ($arn in $TASKS) {
  aws ecs deregister-task-definition --task-definition $arn --query "taskDefinition.status" --output text
  aws ecs delete-task-definitions --task-definitions $arn --query "taskDefinitions[0].status" --output text
}
```

## 4. Images, logs and firewall

```powershell
aws ecr delete-repository --repository-name $APP --force --query "repository.repositoryName" --output text
```

```powershell
aws logs delete-log-group --log-group-name "/ecs/$APP"
```

```powershell
$SG = aws ec2 describe-security-groups --filters "Name=group-name,Values=$APP-web" --query "SecurityGroups[0].GroupId" --output text
aws ec2 delete-security-group --group-id $SG
```

## 5. IAM

The instance role:

```powershell
aws iam remove-role-from-instance-profile --instance-profile-name "$APP-instance" --role-name "$APP-instance"
aws iam delete-instance-profile --instance-profile-name "$APP-instance"
aws iam detach-role-policy --role-name "$APP-instance" --policy-arn arn:aws:iam::aws:policy/service-role/AmazonEC2ContainerServiceforEC2Role
aws iam delete-role --role-name "$APP-instance"
```

The GitHub deploy role:

```powershell
aws iam delete-role-policy --role-name "$APP-deploy" --policy-name deploy
aws iam delete-role --role-name "$APP-deploy"
```

The GitHub OIDC provider is shared by the whole AWS account. Skip this command if
another repository uses it. Keeping it costs nothing.

```powershell
$ACCOUNT = aws sts get-caller-identity --query Account --output text
aws iam delete-open-id-connect-provider --open-id-connect-provider-arn "arn:aws:iam::${ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"
```

## 6. Verify that nothing is left

```powershell
"Instances: " + (aws ec2 describe-instances --filters "Name=tag:Name,Values=$APP" "Name=instance-state-name,Values=pending,running,stopping,stopped" --query "Reservations[].Instances[].InstanceId" --output text)
"Disks:     " + (aws ec2 describe-volumes --query "Volumes[].VolumeId" --output text)
"Clusters:  " + (aws ecs list-clusters --query "clusterArns[?ends_with(@, '/$APP')]" --output text)
"Images:    " + (aws ecr describe-repositories --query "repositories[?repositoryName=='$APP'].repositoryName" --output text)
"Logs:      " + (aws logs describe-log-groups --log-group-name-prefix "/ecs/$APP" --query "logGroups[].logGroupName" --output text)
"Firewall:  " + (aws ec2 describe-security-groups --filters "Name=group-name,Values=$APP-web" --query "SecurityGroups[].GroupId" --output text)
"Roles:     " + (aws iam list-roles --query "Roles[?starts_with(RoleName, '$APP')].RoleName" --output text)
```

Every line must be empty after the colon. "Disks" lists all disks in the region,
so a disk from another project may appear there.

Finally, delete the `AWS_ROLE_ARN` secret and the `APP_URL` variable in the GitHub
repository settings, and check the Billing console the next day.
