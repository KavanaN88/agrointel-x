# Deploy to AWS from Windows (PowerShell), step by step

**Read first.** This creates paid AWS resources (NAT gateway, load balancer, database, containers). Expect roughly tens of US dollars per month while it runs.
The Terraform files were written but **not run or validated** by the author (no Terraform or Docker was available), so expect to fix small errors. Always run `terraform destroy` when you finish a demo.

## A. One-time setup
1. Create an AWS account at https://aws.amazon.com (needs a card). Sign in as the root user once, then in IAM create an **IAM user** with programmatic access (give it `AdministratorAccess` for a personal demo only) and create an access key.
2. Install: **AWS CLI v2**, **Terraform** (>= 1.6), **Docker Desktop** (start it and wait until it says running), and **Node.js** (you have it).
3. In PowerShell: `aws configure` and enter the access key, secret, region `ap-south-1`, output `json`. Check with `aws sts get-caller-identity`.

## B. Create the infrastructure
```powershell
cd agriagent-cloud\infra\terraform
copy terraform.tfvars.example terraform.tfvars
notepad terraform.tfvars        # set alert_email to your email; set monthly_budget_usd (e.g. 30)
terraform init
terraform validate
terraform plan -out plan.out
terraform apply plan.out        # takes 10-20 minutes
terraform output
```
`terraform output` is your first cloud output: it lists the website URL, buckets, SQS queue and ECS cluster.

## C. Push the backend image
```powershell
$REPO = terraform output -raw ecr_repository_url
$REG  = $REPO.Split("/")[0]
aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin $REG
docker build -t "${REPO}:latest" ..\..\backend
docker push "${REPO}:latest"
aws ecs update-service --cluster agriagent-prod --service api    --force-new-deployment
aws ecs update-service --cluster agriagent-prod --service worker --force-new-deployment
```

## D. Create the database tables
```powershell
$SUBNETS = (terraform output -json private_subnet_ids | ConvertFrom-Json) -join ","
$SG = terraform output -raw ecs_security_group_id
$TD = terraform output -raw init_db_task_definition
$CL = terraform output -raw ecs_cluster
aws ecs run-task --cluster $CL --launch-type FARGATE --task-definition $TD --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}"
```
Wait 2 minutes, then check the log in the AWS Console: CloudWatch > Log groups > `/agriagent/prod/worker` for "Database schema is ready."

## E. Publish the website
```powershell
cd ..\..\frontend
npm ci
npm run build
$BUCKET = terraform -chdir=..\infra\terraform output -raw site_bucket
$DIST   = terraform -chdir=..\infra\terraform output -raw cloudfront_distribution_id
aws s3 sync dist "s3://$BUCKET" --delete
aws cloudfront create-invalidation --distribution-id $DIST --paths "/*"
terraform -chdir=..\infra\terraform output website_url
```
Open that URL in your browser.

## F. Show the cloud output
1. Open `<website_url>/api/ready`. You should see `"status":"ready"` with `storage: s3: ok` and queue `sqs`.
2. Register, add a farm, press **Run now** (synthetic demo mode is fine).
3. Open **Manage > Cloud Status** in the app. It should say **AWS services in use**, with File storage = S3 and Job queue = SQS, and your artifact count under `s3`.
4. In the AWS Console show: **S3** (artifact bucket with `farms/...` objects), **SQS** (queue activity), **ECS** (running api and worker services), **CloudWatch** (logs), **CloudFront** (distribution).

## G. Stop the charges
```powershell
cd agriagent-cloud\infra\terraform
terraform destroy
```
If it refuses because deletion protection is on, set `db_deletion_protection = false` in `terraform.tfvars`, run `terraform apply`, then destroy again.
