# ---------- PostgreSQL with PostGIS (RDS) ----------
# RDS for PostgreSQL ships the PostGIS extension; it is enabled by scripts/init_db.py (CREATE EXTENSION postgis),
# which the deployment steps run once as a one-off ECS task. Verify the engine version supports PostGIS in your region.
resource "aws_db_subnet_group" "main" {
  name       = "${local.name}-db"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "main" {
  identifier                  = "${local.name}-db"
  engine                      = "postgres"
  engine_version              = "16"
  instance_class              = var.db_instance_class
  allocated_storage           = var.db_allocated_gb
  storage_type                = "gp3"
  storage_encrypted           = true
  db_name                     = "agriagent"
  username                    = "agriagent_admin"
  manage_master_user_password = true # password is generated and kept in Secrets Manager; never in Terraform code
  db_subnet_group_name        = aws_db_subnet_group.main.name
  vpc_security_group_ids      = [aws_security_group.db.id]
  publicly_accessible         = false
  backup_retention_period     = 7
  deletion_protection         = var.db_deletion_protection
  skip_final_snapshot         = var.db_skip_final_snapshot
  final_snapshot_identifier   = var.db_skip_final_snapshot ? null : "${local.name}-final"
  auto_minor_version_upgrade  = true
  performance_insights_enabled = false
  enabled_cloudwatch_logs_exports = ["postgresql"]
}

# ---------- private artifact bucket ----------
resource "aws_s3_bucket" "artifacts" {
  bucket_prefix = "${local.name}-artifacts-"
  force_destroy = false
}
resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_ownership_controls" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule { object_ownership = "BucketOwnerEnforced" }
}
resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule { apply_server_side_encryption_by_default { sse_algorithm = "AES256" } }
}
resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  versioning_configuration { status = "Enabled" }
}
resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket     = aws_s3_bucket.artifacts.id
  depends_on = [aws_s3_bucket_versioning.artifacts]
  rule {
    id     = "expire-old-versions-and-multipart"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration { noncurrent_days = var.artifact_noncurrent_days }
    abort_incomplete_multipart_upload { days_after_initiation = 7 }
  }
  rule {
    id     = "expire-temporary-objects"
    status = "Enabled"
    filter { prefix = "tmp/" }
    expiration { days = 1 }
  }
}
data "aws_iam_policy_document" "artifacts_tls" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.artifacts.arn, "${aws_s3_bucket.artifacts.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}
resource "aws_s3_bucket_policy" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  policy = data.aws_iam_policy_document.artifacts_tls.json
}

# ---------- job queue with dead-letter queue ----------
resource "aws_sqs_queue" "dlq" {
  name                      = "${local.name}-jobs-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}
resource "aws_sqs_queue" "jobs" {
  name                       = "${local.name}-jobs"
  visibility_timeout_seconds = 900 # must exceed the longest expected job
  message_retention_seconds  = 345600
  receive_wait_time_seconds  = 10
  sqs_managed_sse_enabled    = true
  redrive_policy             = jsonencode({ deadLetterTargetArn = aws_sqs_queue.dlq.arn, maxReceiveCount = 5 })
}

# ---------- secrets ----------
resource "random_password" "jwt" {
  length  = 64
  special = false
}
resource "aws_secretsmanager_secret" "jwt" {
  name_prefix = "${local.name}/jwt-"
}
resource "aws_secretsmanager_secret_version" "jwt" {
  secret_id     = aws_secretsmanager_secret.jwt.id
  secret_string = random_password.jwt.result
}

# Copernicus Data Space OAuth client. Terraform creates an EMPTY secret; you put the real values in with the AWS CLI
# (see DEPLOY.md), so they never appear in code or Terraform state. Empty = live satellite data reported as "not configured".
resource "aws_secretsmanager_secret" "cdse" {
  name_prefix = "${local.name}/cdse-"
}
resource "aws_secretsmanager_secret_version" "cdse" {
  secret_id     = aws_secretsmanager_secret.cdse.id
  secret_string = jsonencode({ client_id = "", client_secret = "" })
  lifecycle { ignore_changes = [secret_string] }
}
