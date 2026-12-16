module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 6.0"

  name               = "pm-${var.env}"
  cidr               = "10.40.0.0/16"
  azs                = ["${var.region}a", "${var.region}b"]
  public_subnets     = ["10.40.0.0/24", "10.40.1.0/24"]
  private_subnets    = ["10.40.10.0/24", "10.40.11.0/24"]
  database_subnets   = ["10.40.20.0/24", "10.40.21.0/24"]
  enable_nat_gateway = true
  # One NAT: crawls leave from one fixed IP, which site owners can allowlist.
  single_nat_gateway = true
}

resource "aws_security_group" "alb" {
  name   = "pm-alb-${var.env}"
  vpc_id = module.vpc.vpc_id
  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "app" {
  name   = "pm-app-${var.env}"
  vpc_id = module.vpc.vpc_id
  ingress {
    from_port       = 8021
    to_port         = 8021
    protocol        = "tcp"
    security_groups = [aws_security_group.alb.id]
  }
  egress {
    description = "crawl targets over HTTP(S), database, Redis"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "data" {
  name   = "pm-data-${var.env}"
  vpc_id = module.vpc.vpc_id
  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
  ingress {
    from_port       = 6379
    to_port         = 6379
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}
