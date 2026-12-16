resource "aws_ecs_cluster" "main" {
  name = "pm-${var.env}"
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/pm/${var.env}"
  retention_in_days = 30
}

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "execution" {
  name               = "pm-exec-${var.env}"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "secrets" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = [aws_secretsmanager_secret.app.arn] }]
  })
}

resource "aws_iam_role" "task" {
  name               = "pm-task-${var.env}"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

# The fetcher archives pages that failed to parse; nothing else touches S3.
resource "aws_iam_role_policy" "raw" {
  role = aws_iam_role.task.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = ["s3:PutObject"], Resource = ["${aws_s3_bucket.raw.arn}/*"] }]
  })
}

locals {
  secrets = [for n in ["DATABASE_URL", "REDIS_URL", "WEBHOOK_URL", "WEBHOOK_SECRET"] : { name = n, valueFrom = "${aws_secretsmanager_secret.app.arn}:${n}::" }]
  log = {
    logDriver = "awslogs"
    options   = { awslogs-group = aws_cloudwatch_log_group.app.name, awslogs-region = var.region, awslogs-stream-prefix = "pm" }
  }
  # name => image, command, cpu, memory, count
  services = {
    fetcher   = { image = var.image_rust, command = ["fetcher"], cpu = 1024, memory = 2048, count = var.fetcher_min }
    scheduler = { image = var.image_py, command = ["python", "-m", "monitor.scheduler"], cpu = 256, memory = 512, count = 1 }
    alerts    = { image = var.image_py, command = ["python", "-m", "monitor.alerts"], cpu = 256, memory = 512, count = 1 }
    browser   = { image = var.image_py, command = ["sh", "-c", "while true; do scrapy crawl browser; sleep 5; done"], cpu = 1024, memory = 2048, count = 1 }
    api       = { image = var.image_py, command = ["uvicorn", "monitor.api:app", "--host", "0.0.0.0", "--port", "8021"], cpu = 512, memory = 1024, count = 2 }
  }
}

resource "aws_ecs_task_definition" "svc" {
  for_each                 = local.services
  family                   = "pm-${each.key}-${var.env}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  runtime_platform {
    cpu_architecture        = "ARM64"
    operating_system_family = "LINUX"
  }
  container_definitions = jsonencode([{
    name             = each.key
    image            = each.value.image
    command          = each.value.command
    portMappings     = each.key == "api" ? [{ containerPort = 8021 }] : []
    environment      = [{ name = "S3_BUCKET", value = aws_s3_bucket.raw.bucket }, { name = "SITE_RPS", value = "northgate:400,books:2" }]
    secrets          = local.secrets
    logConfiguration = local.log
    stopTimeout      = 30
  }])
}

resource "aws_ecs_service" "svc" {
  for_each        = local.services
  name            = each.key
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.svc[each.key].arn
  desired_count   = each.value.count
  launch_type     = "FARGATE"
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets         = module.vpc.private_subnets
    security_groups = [aws_security_group.app.id]
  }
  dynamic "load_balancer" {
    for_each = each.key == "api" ? [1] : []
    content {
      target_group_arn = aws_lb_target_group.api.arn
      container_name   = "api"
      container_port   = 8021
    }
  }
  lifecycle {
    ignore_changes = [desired_count] # the fetcher autoscales
  }
}

# Fetchers scale on CPU (each task paces itself per site, so more tasks never exceed a site's cap
# by more than tasks x SITE_RPS: keep SITE_RPS = site cap / fetcher_max).
resource "aws_appautoscaling_target" "fetcher" {
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.svc["fetcher"].name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = var.fetcher_min
  max_capacity       = var.fetcher_max
}

resource "aws_appautoscaling_policy" "fetcher_cpu" {
  name               = "fetcher-cpu"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.fetcher.service_namespace
  resource_id        = aws_appautoscaling_target.fetcher.resource_id
  scalable_dimension = aws_appautoscaling_target.fetcher.scalable_dimension
  target_tracking_scaling_policy_configuration {
    target_value = 60
    predefined_metric_specification { predefined_metric_type = "ECSServiceAverageCPUUtilization" }
  }
}

# Discovery crawl every 30 minutes as a one-off task.
resource "aws_ecs_task_definition" "discover" {
  family                   = "pm-discover-${var.env}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 1024
  memory                   = 2048
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn
  container_definitions = jsonencode([{
    name = "discover", image = var.image_py, command = ["scrapy", "crawl", "discover"], secrets = local.secrets, logConfiguration = local.log
  }])
}

resource "aws_iam_role" "scheduler" {
  name = "pm-scheduler-${var.env}"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "scheduler.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "scheduler" {
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["ecs:RunTask"], Resource = [aws_ecs_task_definition.discover.arn] },
      { Effect = "Allow", Action = ["iam:PassRole"], Resource = [aws_iam_role.execution.arn, aws_iam_role.task.arn] },
    ]
  })
}

resource "aws_scheduler_schedule" "discover" {
  name                = "pm-discover-${var.env}"
  schedule_expression = "rate(30 minutes)"
  flexible_time_window { mode = "OFF" }
  target {
    arn      = aws_ecs_cluster.main.arn
    role_arn = aws_iam_role.scheduler.arn
    ecs_parameters {
      task_definition_arn = aws_ecs_task_definition.discover.arn
      launch_type         = "FARGATE"
      network_configuration {
        subnets         = module.vpc.private_subnets
        security_groups = [aws_security_group.app.id]
      }
    }
  }
}
