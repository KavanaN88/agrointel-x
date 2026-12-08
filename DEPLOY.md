# Cloud deployment guide — AgriAgent Cloud

## What is implemented, and how far it was verified

| Piece | Status |
|---|---|
| Storage abstraction (`database` / `local` / `s3`), key validation, size + type limits, SSE, presigned URLs | **Implemented and unit-tested** (S3 tested against a *mocked* S3, `moto`) |
| Queue transport (`database` / `sqs`) with retries, dead-letter support, reconciler for lost messages | **Implemented and unit-tested** (SQS mocked) |
| Config validation, request IDs, JSON logs, `/api/ready` | **Implemented and tested** |
| Dockerfiles (api+worker image, frontend+nginx), `docker-compose.yml` | **Written; `docker compose config` passes. Images were NOT built here (no Docker daemon in the build sandbox)** |
| Terraform for AWS (`infra/terraform`) | **Written, NOT validated or applied** (Terraform could not be installed in the sandbox). Run `terraform validate` and `terraform plan` and read the plan before applying |
| Real AWS, real CDSE, real RDS/PostGIS | **Not verified.** Nothing has been deployed to any account |

Not built: custom domain + ACM certificate, WAF, autoscaling of the worker, end-to-end TLS between CloudFront and the load balancer, S3 storage for soil lab documents and report exports (those features store data in PostgreSQL today).

## 0. Where things live

```
Browser -> CloudFront ─ /*      -> private S3 bucket (website)
                      └ /api/*  -> ALB -> ECS Fargate "api"  ─┬─> RDS PostgreSQL + PostGIS (private subnets)
                                                              ├─> S3 artifact bucket (private)
                                                              └─> SQS jobs queue (+ dead-letter queue)
ECS Fargate "worker" <- SQS (PostgreSQL stays the source of truth for job state) -> Copernicus Data Space (via NAT)
Secrets: Secrets Manager (JWT, CDSE client, RDS password).  Logs/alarms: CloudWatch + SNS email.
```
The browser only talks to CloudFront, so there is no CORS to configure and no secret in the frontend.

## 1. Run everything locally (no AWS)

```powershell
cd agriagent-cloud
docker compose up --build
```
Website http://localhost:8080 · API http://localhost:8000/api/ready · files are kept in a Docker volume (`STORAGE_BACKEND=local`).
To try S3 semantics locally with MinIO: `docker compose --profile s3 up --build`, create a bucket named `agriagent-local` at http://localhost:9001 (user/password `minioadmin`), then set
`STORAGE_BACKEND=s3 S3_ENDPOINT_URL=http://minio:9000 AWS_ACCESS_KEY_ID=minioadmin AWS_SECRET_ACCESS_KEY=minioadmin` in your shell before `docker compose up`.

Without Docker, the old workflow is unchanged (see RUN.md); the cloud features are off by default (`STORAGE_BACKEND=database`, `QUEUE_BACKEND=database`).

Tests: `cd backend && pip install -r requirements-dev.txt && python -m pytest`

## 2. Deploy to AWS

On Windows, use the PowerShell version in `DEPLOY_WINDOWS.md`.

You need: an AWS account, AWS CLI v2 signed in (`aws configure sso` or an IAM user with permission to create the resources below), Terraform ≥ 1.6, and Docker.
Resources created: VPC, subnets, NAT gateway, ALB, ECS cluster + 2 services, ECR, RDS, 2 S3 buckets, SQS + DLQ, 2 secrets, CloudFront, CloudWatch alarms/log groups, SNS topic, IAM roles, optional Budget. **Several of these cost money while they exist** (NAT gateway, ALB, RDS, Fargate tasks). Check AWS pricing for your region and set `monthly_budget_usd`. Destroy the stack when you are not using it.

### Step 1 — create the infrastructure
```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars      # edit region, alert_email
terraform init
terraform validate
terraform plan -out plan.out                       # READ this
terraform apply plan.out
```
Note the outputs (`terraform output`).

### Step 2 — build and push the backend image
```bash
REPO=$(terraform output -raw ecr_repository_url)
aws ecr get-login-password --region <region> | docker login --username AWS --password-stdin ${REPO%%/*}
docker build -t $REPO:latest ../../backend
docker push $REPO:latest
```
(The first `terraform apply` creates the services before an image exists; they start failing until you push. Push, then run `aws ecs update-service --cluster agriagent-prod --service api --force-new-deployment` and the same for `worker`.)

### Step 3 — create the database schema (enables PostGIS)
```bash
aws ecs run-task --cluster $(terraform output -raw ecs_cluster) --launch-type FARGATE \
  --task-definition $(terraform output -raw init_db_task_definition) \
  --network-configuration "awsvpcConfiguration={subnets=[$(terraform output -json private_subnet_ids | jq -r 'join(",")')],securityGroups=[$(terraform output -raw ecs_security_group_id)]}"
```
Check the task's log in CloudWatch (`/agriagent/prod/worker`, stream prefix `init-db`) for “Database schema is ready.” If it says PostGIS could not be enabled, your RDS engine version/region lacks it: pick another PostgreSQL version in `data.tf`.

### Step 4 — add the Copernicus credentials (optional; without them live satellite data is reported “not configured”)
```bash
aws secretsmanager put-secret-value --secret-id $(terraform output -raw cdse_secret_arn) \
  --secret-string '{"client_id":"YOUR_ID","client_secret":"YOUR_SECRET"}'
aws ecs update-service --cluster agriagent-prod --service worker --force-new-deployment
aws ecs update-service --cluster agriagent-prod --service api    --force-new-deployment
```

### Step 5 — build and publish the website
```bash
cd frontend && npm ci && npm run build            # VITE_API_BASE_URL stays empty: same origin through CloudFront
aws s3 sync dist s3://$(terraform -chdir=../infra/terraform output -raw site_bucket) --delete
aws cloudfront create-invalidation --distribution-id $(terraform -chdir=../infra/terraform output -raw cloudfront_distribution_id) --paths "/*"
```
Open `terraform output website_url`.

### Step 6 — verify (checklist)
- [ ] `https://<site>/api/ready` → `{"status":"ready"}` with `database: ok`, `storage: s3: ok`, queue `sqs`.
- [ ] **Manage > Cloud Status** in the app shows “AWS services in use” with File storage = S3 and Job queue = SQS (it reads the live configuration; it says “Running locally” otherwise).
- [ ] Register, add a farm, press **Run now**. The job goes queued → running → succeeded in the UI.
- [ ] In the artifact bucket, objects appear under `farms/<farm-id>/satellite/<observation-id>/…`; the NDVI image loads on the Crop Health page.
- [ ] The bucket reports “Block all public access: On”; opening an object URL without a signature is denied.
- [ ] CloudWatch log group `/agriagent/prod/worker` shows JSON lines with `request_id`/job messages.
- [ ] After adding CDSE secrets, `/api/health` shows `live_satellite_configured: true` and a real (non-synthetic) run returns a Sentinel-2 scene. (Not verified by me: needs your credentials.)
- [ ] The alarm email subscription is confirmed (AWS sends a link).

## 3. Migrating existing images to S3
Existing rows keep working (images stay in PostgreSQL until moved). To move them: set the S3 variables and run
`python scripts/migrate_artifacts.py` (add `--delete-db-copy` after you have checked the site) from a task or machine that can reach both the database and the bucket.

## 4. Configuration reference
| Variable | Meaning |
|---|---|
| `APP_ENV` | `production` makes startup fail on a weak `JWT_SECRET`, localhost CORS, `DEV_RETURN_RESET_CODE=true` or `ALLOW_SYNTHETIC=true` |
| `STORAGE_BACKEND` | `database` (default), `local`, `s3` — `S3_BUCKET_NAME`, `AWS_REGION`, optional `S3_ENDPOINT_URL` |
| `QUEUE_BACKEND` | `database` (default) or `sqs` — `SQS_QUEUE_URL` |
| `DATABASE_URL` **or** `DB_HOST`,`DB_USER`,`DB_PASSWORD`,`DB_NAME`,`DB_SSLMODE` | the second form is used on AWS so the password comes from Secrets Manager |
| `CDSE_CLIENT_ID`, `CDSE_CLIENT_SECRET` | Copernicus OAuth client (server side only) |
| `LOG_FORMAT` | `json` for CloudWatch |
| `VITE_API_BASE_URL` | frontend → API address; **public**, never put secrets in any `VITE_*` variable. Empty = same origin |
AWS credentials are never configured in the app on AWS: the ECS task role supplies them.

## 5. Security notes
- Buckets: private, public access blocked, AES-256 encryption, HTTPS-only policy. The artifact bucket is reachable only by the ECS task role (get/put/delete objects in that one bucket).
- Images reach the browser only through the API after an ownership check (observation → farm → user), or a presigned URL valid ≤ 15 min issued after the same check (`GET /api/observations/{id}/geotiff-url`).
- Database: private subnets, no public address, accepts connections only from the ECS security group; encrypted at rest; 7-day backups; deletion protection on by default.
- The load balancer accepts traffic only from CloudFront (prefix list) **and** only with a secret header CloudFront adds. Known limit: the CloudFront→ALB hop is plain HTTP inside AWS. For end-to-end TLS add a custom domain + ACM certificate and an HTTPS listener (not included). The CloudFront prefix-list rule counts heavily against the default security-group rule quota; request a quota increase if Terraform reports a limit error.
- Secrets live in Secrets Manager; none are in the image, in Terraform code, or in the frontend. The CDSE secret is created empty and you fill it with the CLI, so it does not enter Terraform state. The generated JWT secret and origin header value **do** exist in Terraform state, so protect the state file (use an S3 backend with encryption for a shared project).

## 6. Recovery
- **A job failed**: `GET /api/monitoring/jobs/{id}` shows `error` and `attempts`. Temporary errors retry automatically with backoff (max `JOB_MAX_ATTEMPTS`); permanent errors (`failed`) and exhausted retries (`dead`) do not. Press **Run now** again after fixing the cause (e.g. CDSE credentials).
- **Messages in the dead-letter queue**: inspect with `aws sqs receive-message --queue-url <dlq url>`. The job row in PostgreSQL has the real state; fix the cause and re-run the farm. The queue holds only job ids.
- **Worker crashed mid-job**: the job is recovered after `JOB_STALE_MINUTES` and the SQS message reappears after its visibility timeout; the duplicate-job guard prevents double runs.
- **Lost SQS message**: the worker reconciler claims queued jobs older than 2 minutes directly from PostgreSQL.
- **Database unreachable**: `/api/ready` returns 503 and the ALB stops sending traffic. Check the RDS status, the security group and the `DB_*` values/secret. Restore from an RDS snapshot if needed.
- **Pause processing / save cost**: set `worker_desired_count = 0` and apply. Jobs wait in the queue.

## 7. Cost controls included
Single NAT gateway, small RDS class, Fargate sizes as variables, worker concurrency 1 per task, CloudFront price class 100, 30-day log retention, S3 lifecycle rules (old versions after 30 days, `tmp/` after 1 day, abandoned multipart uploads after 7 days), ECR keeps 10 images, optional AWS Budget alert. I have not estimated a monthly price; use the AWS Pricing Calculator with your region.
