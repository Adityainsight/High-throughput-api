# Reference deployment. NOT applied or validated; review costs and security before `terraform apply`.
terraform {
  required_providers { aws = { source = "hashicorp/aws", version = "~> 5.0" } }
}
provider "aws" { region = var.region }

variable "region" { default = "ap-south-1" }
variable "vpc_id" {}
variable "public_subnets" { type = list(string) }
variable "private_subnets" {
  type        = list(string)
  description = "need NAT or VPC endpoints for ECR, SSM, SQS"
}
variable "image" { description = "ECR image URI of this app" }
variable "certificate_arn" {}
variable "zone_id" {}
variable "domain" {}
variable "db_password" {
  sensitive   = true
  description = "URL-safe characters only"
}
variable "min_nodes" { default = 2 }
variable "max_nodes" { default = 6 }
variable "rps_per_node" {
  type        = number
  description = "your measured value"
}

locals { sg = { alb = 443, app = 8000, redis = 6379, db = 5432 } }
resource "aws_security_group" "s" {
  for_each = local.sg
  name     = "hta-${each.key}"
  vpc_id   = var.vpc_id
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}
resource "aws_security_group_rule" "in" {
  for_each                 = { alb = null, app = "alb", redis = "app", db = "app" }
  type                     = "ingress"
  protocol                 = "tcp"
  from_port                = local.sg[each.key]
  to_port                  = local.sg[each.key]
  security_group_id        = aws_security_group.s[each.key].id
  cidr_blocks              = each.value == null ? ["0.0.0.0/0"] : null
  source_security_group_id = each.value == null ? null : aws_security_group.s[each.value].id
}

resource "aws_lb" "api" {
  name            = "hta"
  subnets         = var.public_subnets
  security_groups = [aws_security_group.s["alb"].id]
}
resource "aws_lb_target_group" "api" {
  name     = "hta"
  port     = 8000
  protocol = "HTTP"
  vpc_id   = var.vpc_id
  health_check { path = "/healthz" }
}
resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.api.arn
  port              = 443
  protocol          = "HTTPS"
  certificate_arn   = var.certificate_arn
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
}
resource "aws_route53_record" "api" {
  zone_id = var.zone_id
  name    = var.domain
  type    = "A"
  alias {
    name                   = aws_lb.api.dns_name
    zone_id                = aws_lb.api.zone_id
    evaluate_target_health = true
  }
}

resource "aws_elasticache_subnet_group" "r" {
  name       = "hta"
  subnet_ids = var.private_subnets
}
resource "aws_elasticache_replication_group" "r" {
  replication_group_id       = "hta"
  description                = "cache, rate limits"
  node_type                  = "cache.t4g.small"
  num_node_groups            = 2
  replicas_per_node_group    = 1
  automatic_failover_enabled = true
  transit_encryption_enabled = true
  parameter_group_name       = "default.redis7.cluster.on"
  subnet_group_name          = aws_elasticache_subnet_group.r.name
  security_group_ids         = [aws_security_group.s["redis"].id]
}

resource "aws_db_subnet_group" "d" {
  name       = "hta"
  subnet_ids = var.private_subnets
}
resource "aws_db_instance" "primary" {
  identifier              = "hta-primary"
  engine                  = "postgres"
  engine_version          = "16"
  instance_class          = "db.t4g.medium"
  allocated_storage       = 50
  db_name                 = "app"
  username                = "app"
  password                = var.db_password
  db_subnet_group_name    = aws_db_subnet_group.d.name
  vpc_security_group_ids  = [aws_security_group.s["db"].id]
  backup_retention_period = 7
  skip_final_snapshot     = true
}
resource "aws_db_instance" "replica" {
  identifier             = "hta-replica"
  replicate_source_db    = aws_db_instance.primary.identifier
  instance_class         = "db.t4g.medium"
  vpc_security_group_ids = [aws_security_group.s["db"].id]
  skip_final_snapshot    = true
}
# Load db/init.sql into the primary once, from a host inside the VPC.

resource "aws_sqs_queue" "dlq" { name = "hta-events-dlq" }
resource "aws_sqs_queue" "events" {
  name           = "hta-events"
  redrive_policy = jsonencode({ deadLetterTargetArn = aws_sqs_queue.dlq.arn, maxReceiveCount = 5 })
}
resource "aws_ssm_parameter" "db" {
  name  = "/hta/db_password"
  type  = "SecureString"
  value = var.db_password
}

resource "aws_iam_role" "app" {
  name               = "hta-app"
  assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "ec2.amazonaws.com" } }] })
}
resource "aws_iam_role_policy" "app" {
  role = aws_iam_role.app.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [
    { Effect = "Allow", Action = ["sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage"], Resource = aws_sqs_queue.events.arn },
    { Effect = "Allow", Action = "ssm:GetParameter", Resource = aws_ssm_parameter.db.arn }
  ] })
}
resource "aws_iam_role_policy_attachment" "ecr" {
  role       = aws_iam_role.app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly"
}
resource "aws_iam_instance_profile" "app" {
  name = "hta-app"
  role = aws_iam_role.app.name
}

data "aws_ssm_parameter" "ami" { name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64" }
resource "aws_launch_template" "api" {
  name_prefix            = "hta-"
  image_id               = data.aws_ssm_parameter.ami.value
  instance_type          = "c7i.xlarge"
  vpc_security_group_ids = [aws_security_group.s["app"].id]
  iam_instance_profile { name = aws_iam_instance_profile.app.name }
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }
  user_data = base64encode(templatefile("${path.module}/user_data.sh", {
    region  = var.region
    image   = var.image
    primary = aws_db_instance.primary.address
    replica = aws_db_instance.replica.address
    redis   = aws_elasticache_replication_group.r.configuration_endpoint_address
    sqs     = aws_sqs_queue.events.url
  }))
}
resource "aws_autoscaling_group" "api" {
  name                      = "hta"
  min_size                  = var.min_nodes
  max_size                  = var.max_nodes
  vpc_zone_identifier       = var.private_subnets
  target_group_arns         = [aws_lb_target_group.api.arn]
  health_check_type         = "ELB"
  health_check_grace_period = 180
  launch_template {
    id      = aws_launch_template.api.id
    version = aws_launch_template.api.latest_version
  }
  instance_refresh { strategy = "Rolling" }
}
resource "aws_autoscaling_policy" "rps" {
  name                   = "requests-per-target"
  autoscaling_group_name = aws_autoscaling_group.api.name
  policy_type            = "TargetTrackingScaling"
  target_tracking_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ALBRequestCountPerTarget"
      resource_label         = "${aws_lb.api.arn_suffix}/${aws_lb_target_group.api.arn_suffix}"
    }
    target_value = var.rps_per_node * 0.6 * 60 # metric is per minute
  }
}
