variable "region" {
  type        = string
  description = "AWS region, e.g. ap-south-1 (Mumbai) for India."
}
variable "environment" {
  type    = string
  default = "prod"
}
variable "name" {
  type    = string
  default = "agriagent"
}
variable "image_tag" {
  type        = string
  default     = "latest"
  description = "Tag of the backend image in ECR used by both the API and the worker."
}
variable "api_desired_count" {
  type    = number
  default = 1
}
variable "worker_desired_count" {
  type        = number
  default     = 1
  description = "Set to 0 to stop satellite processing (and its cost) without destroying anything."
}
variable "api_cpu" {
  type    = number
  default = 512
}
variable "api_memory" {
  type    = number
  default = 1024
}
variable "worker_cpu" {
  type    = number
  default = 1024
}
variable "worker_memory" {
  type    = number
  default = 4096
}
variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}
variable "db_allocated_gb" {
  type    = number
  default = 20
}
variable "db_deletion_protection" {
  type    = bool
  default = true
}
variable "db_skip_final_snapshot" {
  type    = bool
  default = false
}
variable "enable_nat" {
  type        = bool
  default     = true
  description = "Private subnets need a NAT gateway to reach Copernicus Data Space and ECR. NAT has hourly and per-GB charges; check current AWS pricing."
}
variable "alert_email" {
  type        = string
  default     = ""
  description = "Email for CloudWatch alarm notifications (AWS sends a confirmation link). Empty = alarms exist but notify nobody."
}
variable "monthly_budget_usd" {
  type        = number
  default     = 0
  description = "If > 0, creates an AWS Budget that emails alert_email at 80% of this amount. Set deliberately."
}
variable "log_retention_days" {
  type    = number
  default = 30
}
variable "artifact_noncurrent_days" {
  type        = number
  default     = 30
  description = "Old versions of overwritten artifacts are deleted after this many days."
}
variable "max_scene_cloud" {
  type    = number
  default = 70
}
