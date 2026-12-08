terraform {
  required_version = ">= 1.6"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 5.60" }
    random = { source = "hashicorp/random", version = "~> 3.6" }
  }
  # Local state by default. For a team, add an S3 backend (see README.md) so the state file is not on one laptop.
}

provider "aws" {
  region = var.region
  default_tags { tags = { Project = "agriagent-cloud", Environment = var.environment, ManagedBy = "terraform" } }
}

# CloudFront certificates and the WAF/edge APIs live in us-east-1; this stack only needs the default CloudFront cert.
data "aws_caller_identity" "me" {}
data "aws_availability_zones" "az" { state = "available" }
