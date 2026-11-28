variable "region" {
  description = "AWS region. Pick an EU region to keep compliance data in the Union."
  type        = string
  default     = "eu-central-1"
}

variable "environment" {
  description = "Short environment name used in resource names, such as prod or staging."
  type        = string
  default     = "prod"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,15}$", var.environment))
    error_message = "Use 2 to 16 lowercase letters, digits or hyphens."
  }
}

variable "image" {
  description = "Container image, ideally pinned by digest, such as ghcr.io/ayminovitch/annexa@sha256:..."
  type        = string
}

variable "domain_name" {
  description = "Public host name of the deployment, such as annexa.example.com."
  type        = string
}

variable "certificate_arn" {
  description = "ACM certificate for domain_name in the same region."
  type        = string
}

variable "vpc_cidr" {
  description = "CIDR block of the VPC."
  type        = string
  default     = "10.40.0.0/16"
}

variable "availability_zones" {
  description = "Number of availability zones to spread subnets across."
  type        = number
  default     = 2

  validation {
    condition     = var.availability_zones >= 2 && var.availability_zones <= 3
    error_message = "Use 2 or 3 availability zones."
  }
}

variable "single_nat_gateway" {
  description = "Use one NAT gateway instead of one per zone. Cheaper, but a zone outage cuts outbound traffic."
  type        = bool
  default     = true
}

variable "db_instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.medium"
}

variable "db_allocated_storage" {
  description = "Initial RDS storage in GiB. Storage autoscales up to four times this."
  type        = number
  default     = 50
}

variable "db_multi_az" {
  description = "Run a standby RDS instance in another zone."
  type        = bool
  default     = true
}

variable "db_backup_retention_days" {
  description = "Days of automated RDS backups."
  type        = number
  default     = 14
}

variable "redis_node_type" {
  description = "ElastiCache node type."
  type        = string
  default     = "cache.t4g.small"
}

variable "api_desired_count" {
  description = "Number of API tasks."
  type        = number
  default     = 2
}

variable "api_max_count" {
  description = "Upper bound for API autoscaling."
  type        = number
  default     = 6
}

variable "api_cpu" {
  description = "CPU units per API task."
  type        = number
  default     = 512
}

variable "api_memory" {
  description = "Memory in MiB per API task."
  type        = number
  default     = 1024
}

variable "worker_cpu" {
  description = "CPU units per worker task."
  type        = number
  default     = 512
}

variable "worker_memory" {
  description = "Memory in MiB per worker task."
  type        = number
  default     = 1024
}

variable "llm_provider" {
  description = "Language model provider: none, openrouter, anthropic, gemini or openai_compatible."
  type        = string
  default     = "openrouter"
}

variable "openrouter_model" {
  description = "OpenRouter model for screening and answers."
  type        = string
  default     = "google/gemini-2.5-flash"
}

variable "openrouter_api_key" {
  description = "OpenRouter API key. Leave empty to add it to the secret by hand later."
  type        = string
  default     = ""
  sensitive   = true
}

variable "smtp" {
  description = "SMTP relay for password resets and notifications. Leave host empty to disable e-mail."
  type = object({
    host     = string
    port     = number
    username = string
    password = string
    from     = string
  })
  default = {
    host     = ""
    port     = 587
    username = ""
    password = ""
    from     = ""
  }
  sensitive = true
}

variable "github_token" {
  description = "Token used to comment drift results on pull requests. Optional."
  type        = string
  default     = ""
  sensitive   = true
}

variable "sentry_dsn" {
  description = "Sentry DSN for error reporting. Optional."
  type        = string
  default     = ""
  sensitive   = true
}

variable "evidence_retention_days" {
  description = "Days to keep evidence entries before they are purged behind a signed checkpoint. 0 keeps them forever."
  type        = number
  default     = 3650
}

variable "audit_retention_days" {
  description = "Days to keep audit events. 0 keeps them forever."
  type        = number
  default     = 2555
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days."
  type        = number
  default     = 90
}

variable "alarm_email" {
  description = "E-mail address subscribed to operational alarms. Optional."
  type        = string
  default     = ""
}

variable "deletion_protection" {
  description = "Protect the database and load balancer from accidental deletion."
  type        = bool
  default     = true
}
