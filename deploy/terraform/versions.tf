terraform {
  required_version = ">= 1.9"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }
}

provider "aws" {
  region = var.region
  default_tags { tags = { app = "price-monitor", env = var.env } }
}
