terraform {
  required_version = ">= 1.10"

  required_providers {
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Bucket e região chegam por -backend-config, porque dependem da conta.
  backend "s3" {
    key          = "main/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]

  default_tags {
    tags = {
      Project     = "opsrecon"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

locals {
  name         = "opsrecon-${var.environment}"
  boundary_arn = "arn:aws:iam::${var.account_id}:policy/opsrecon-workload-boundary"
}
