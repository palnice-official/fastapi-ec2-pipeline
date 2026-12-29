# AWS setup

One-time setup, run by hand from the project folder in PowerShell. Keep the same
terminal open, because later steps use variables from earlier ones. If you close
it, run step 1 and the variable block of step 2 again.

Billing starts at step 7 (EC2 launch). Steps 1 to 6 cost nothing or a few cents.

## 1. Sign in and confirm the account

Sign in through the browser. This gives temporary credentials, not access keys.

```powershell
$env:AWS_PROFILE = "portfolio"
```

```powershell
$env:AWS_REGION = "ap-south-1"
```

```powershell
$env:AWS_PAGER = ""
```

```powershell
aws login --profile portfolio --region ap-south-1
```

```powershell
aws sts get-caller-identity
```

Stop here if the account ID is not your personal account.

## 2. Create the GitHub repository and load variables

On github.com create an empty **public** repository called `fastapi-ec2-pipeline`
(no README, no .gitignore). It must exist now because the IAM trust policy uses
its numeric ID.

Replace the username, then run the block:

```powershell
$GH_USER = "palnice-official"
$APP = "fastapi-ec2-pipeline"
$REGION = $env:AWS_REGION
$ACCOUNT = aws sts get-caller-identity --query Account --output text
$REGISTRY = "$ACCOUNT.dkr.ecr.$REGION.amazonaws.com"
$IMAGE = "$REGISTRY/${APP}:bootstrap"
$repo = Invoke-RestMethod "https://api.github.com/repos/$GH_USER/$APP"
"$($repo.owner.login)@$($repo.owner.id)/$($repo.name)@$($repo.id)"
```

The last line must print something like `name@123/fastapi-ec2-pipeline@456`.

Now fill the placeholders in the templates. The output goes to `infra/rendered/`,
which git ignores.

```powershell
$values = @{
  "__ACCOUNT_ID__" = $ACCOUNT
  "__AWS_REGION__" = $REGION
  "__IMAGE__"      = $IMAGE
  "__OWNER__"      = $repo.owner.login
  "__OWNER_ID__"   = [string]$repo.owner.id
  "__REPO__"       = $repo.name
  "__REPO_ID__"    = [string]$repo.id
}
New-Item -ItemType Directory -Force infra/rendered | Out-Null
foreach ($file in "github-trust.json", "github-deploy-policy.json", "task-definition.json") {
  $text = [IO.File]::ReadAllText("$PWD\infra\$file")
  foreach ($key in $values.Keys) { $text = $text.Replace($key, $values[$key]) }
  [IO.File]::WriteAllText("$PWD\infra\rendered\$file", $text)
}
Select-String -Path infra/rendered/*.json -Pattern "__"
```

The last line must print nothing. Any match is a placeholder that was not filled.

## 3. ECR repository and first image

```powershell
aws ecr create-repository --repository-name $APP --image-tag-mutability IMMUTABLE
```

```powershell
aws ecr put-lifecycle-policy --repository-name $APP --lifecycle-policy-text file://infra/ecr-lifecycle.json
```

```powershell
aws ecr get-login-password | docker login --username AWS --password-stdin $REGISTRY
```

```powershell
docker build --platform linux/amd64 --provenance=false --build-arg APP_VERSION=bootstrap -t $IMAGE .
```

```powershell
docker push $IMAGE
```

## 4. Log group

```powershell
aws logs create-log-group --log-group-name "/ecs/$APP"
```

```powershell
aws logs put-retention-policy --log-group-name "/ecs/$APP" --retention-in-days 7
```

## 5. IAM role for the EC2 instance

Lets the ECS agent join the cluster, pull from ECR and write logs.

```powershell
aws iam create-role --role-name "$APP-instance" --assume-role-policy-document file://infra/ec2-trust.json
```

```powershell
aws iam attach-role-policy --role-name "$APP-instance" --policy-arn arn:aws:iam::aws:policy/service-role/AmazonEC2ContainerServiceforEC2Role
```

```powershell
aws iam create-instance-profile --instance-profile-name "$APP-instance"
```

```powershell
aws iam add-role-to-instance-profile --instance-profile-name "$APP-instance" --role-name "$APP-instance"
```

## 6. ECS cluster and network

```powershell
aws ecs create-cluster --cluster-name $APP
```

```powershell
$VPC = aws ec2 describe-vpcs --filters "Name=is-default,Values=true" --query "Vpcs[0].VpcId" --output text
$SUBNET = aws ec2 describe-subnets --filters "Name=vpc-id,Values=$VPC" "Name=default-for-az,Values=true" --query "Subnets[0].SubnetId" --output text
"$VPC $SUBNET"
```

Both values must be real IDs, not `None`. Only port 80 is opened. There is no SSH.

```powershell
$SG = aws ec2 create-security-group --group-name "$APP-web" --description "HTTP only" --vpc-id $VPC --query GroupId --output text
```

```powershell
aws ec2 authorize-security-group-ingress --group-id $SG --protocol tcp --port 80 --cidr 0.0.0.0/0
```

## 7. EC2 instance (billing starts here)

```powershell
$AMI = aws ssm get-parameters --names /aws/service/ecs/optimized-ami/amazon-linux-2023/recommended/image_id --query "Parameters[0].Value" --output text
```

```powershell
$INSTANCE = aws ec2 run-instances --image-id $AMI --instance-type t3.micro --subnet-id $SUBNET --security-group-ids $SG --associate-public-ip-address --iam-instance-profile "Name=$APP-instance" --metadata-options "HttpTokens=required,HttpPutResponseHopLimit=1" --user-data file://infra/user-data.sh --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$APP}]" --query "Instances[0].InstanceId" --output text
```

- "Invalid IAM Instance Profile": IAM needs a few seconds to spread. Run it again.
- "Unsupported" instance type in this zone: change `Subnets[0]` to `Subnets[1]` in
  step 6, load `$SUBNET` again, and retry.

```powershell
aws ec2 wait instance-status-ok --instance-ids $INSTANCE
```

```powershell
aws ecs list-container-instances --cluster $APP
```

The list must contain one ARN. If it is empty, wait a minute and run it again.

## 8. ECS service

```powershell
aws ecs register-task-definition --cli-input-json file://infra/rendered/task-definition.json
```

```powershell
aws ecs create-service --cluster $APP --service-name $APP --task-definition $APP --desired-count 1 --launch-type EC2 --availability-zone-rebalancing DISABLED --deployment-configuration "minimumHealthyPercent=0,maximumPercent=100,deploymentCircuitBreaker={enable=true,rollback=true}"
```

```powershell
aws ecs wait services-stable --cluster $APP --services $APP
```

```powershell
$IP = aws ec2 describe-instances --instance-ids $INSTANCE --query "Reservations[0].Instances[0].PublicIpAddress" --output text
```

```powershell
curl.exe "http://$IP/health"
```

Expected: `{"status":"ok","version":"bootstrap"}`

If it fails, read the reason:

```powershell
aws ecs describe-services --cluster $APP --services $APP --query "services[0].events[:5].message"
```

Once it works, cap the CPU cost. T3 starts in "unlimited" mode, which can bill
extra for sustained high CPU. Standard mode slows down instead.

```powershell
aws ec2 modify-instance-credit-specification --instance-credit-specifications "InstanceId=$INSTANCE,CpuCredits=standard"
```

## 9. GitHub OIDC role

```powershell
aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com --client-id-list sts.amazonaws.com
```

```powershell
aws iam create-role --role-name "$APP-deploy" --assume-role-policy-document file://infra/rendered/github-trust.json
```

```powershell
aws iam put-role-policy --role-name "$APP-deploy" --policy-name deploy --policy-document file://infra/rendered/github-deploy-policy.json
```

```powershell
aws iam get-role --role-name "$APP-deploy" --query "Role.AssumeRolePolicyDocument.Statement[0].Condition"
```

The `sub` value must match your repository, its IDs, and `refs/heads/main`.

## 10. Connect GitHub to AWS

In the GitHub repository open Settings, then "Secrets and variables", then Actions.

| Type | Name | Value |
|---|---|---|
| Secret | `AWS_ROLE_ARN` | output of the first command below |
| Variable | `APP_URL` | output of the second command below, no slash at the end |

```powershell
aws iam get-role --role-name "$APP-deploy" --query Role.Arn --output text
```

```powershell
"http://" + (aws ec2 describe-instances --filters "Name=tag:Name,Values=$APP" "Name=instance-state-name,Values=running" --query "Reservations[0].Instances[0].PublicIpAddress" --output text)
```

Update `APP_URL` whenever the instance is stopped and started, because its public
IP changes.

## Pausing

Stopping the instance stops the compute and public IP charges. The disk is still
billed, and the public IP changes on the next start.

```powershell
aws ec2 stop-instances --instance-ids $INSTANCE
```

```powershell
aws ec2 start-instances --instance-ids $INSTANCE
```
