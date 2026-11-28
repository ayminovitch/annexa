resource "random_password" "jwt" {
  length  = 64
  special = false
}

resource "random_password" "metrics" {
  length  = 40
  special = false
}

resource "random_bytes" "encryption_key" {
  length = 32
}

resource "random_bytes" "ledger_key" {
  length = 32

  lifecycle {
    prevent_destroy = true
  }
}

locals {
  db_host    = aws_db_instance.main.address
  redis_host = aws_elasticache_replication_group.main.primary_endpoint_address

  required_secrets = {
    DATABASE_URL           = "postgresql+asyncpg://annexa_app:${random_password.db_app.result}@${local.db_host}:5432/annexa?ssl=require"
    MIGRATION_DATABASE_URL = "postgresql+asyncpg://annexa:${random_password.db_owner.result}@${local.db_host}:5432/annexa?ssl=require"
    APP_DB_PASSWORD        = random_password.db_app.result
    REDIS_URL              = "rediss://:${random_password.redis.result}@${local.redis_host}:6379/0?ssl_cert_reqs=required"
    JWT_SECRET             = random_password.jwt.result
    SECRET_ENCRYPTION_KEY  = replace(replace(random_bytes.encryption_key.base64, "+", "-"), "/", "_")
    LEDGER_SIGNING_KEY     = replace(replace(random_bytes.ledger_key.base64, "+", "-"), "/", "_")
    METRICS_TOKEN          = random_password.metrics.result
  }

  optional_secrets = {
    OPENROUTER_API_KEY = var.openrouter_api_key
    SMTP_PASSWORD      = var.smtp.password
    GITHUB_TOKEN       = var.github_token
    SENTRY_DSN         = var.sentry_dsn
  }

  app_secrets = merge(
    local.required_secrets,
    { for k, v in local.optional_secrets : k => v if v != "" },
  )

  runtime_secret_names = [
    for k in keys(local.app_secrets) : k
    if !contains(["MIGRATION_DATABASE_URL", "APP_DB_PASSWORD"], k)
  ]
  migration_secret_names = ["MIGRATION_DATABASE_URL", "APP_DB_PASSWORD"]
}

resource "aws_secretsmanager_secret" "app" {
  name                    = "${local.name}/app"
  description             = "Runtime secrets for Annexa ${var.environment}"
  recovery_window_in_days = 30
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id     = aws_secretsmanager_secret.app.id
  secret_string = jsonencode(local.app_secrets)
}
