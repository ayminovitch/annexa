# Annexa on AWS

This Terraform root module runs Annexa on ECS Fargate (ARM64) behind an Application Load Balancer, with RDS for PostgreSQL 17 (pgvector), ElastiCache for Valkey and Secrets Manager. Everything except the load balancer sits in private subnets.

| Piece | What it runs |
| --- | --- |
| `api` service | Uvicorn with two workers per task, autoscaled on CPU from `api_desired_count` to `api_max_count` |
| `worker` service | Celery worker: outbox delivery, checkpoints, retention |
| `beat` service | Celery beat, always exactly one task |
| `migrate` task | `annexa-admin db-init` then `alembic upgrade head`, run on demand |
| RDS | Encrypted, TLS enforced, Multi-AZ by default, 14 days of backups, deletion protection |
| ElastiCache | Valkey 8 with a replica, TLS and an auth token |
| Secrets Manager | One JSON secret with database URLs, signing keys and API keys |

## Deploy

1. Request an ACM certificate for your domain in the target region.
2. Copy `backend.tf.example` to `backend.tf` and point it at an encrypted S3 bucket. The state holds generated passwords, so keep it private.
3. Copy `terraform.tfvars.example` to `terraform.tfvars` and fill it in. Pin `image` to a release tag or digest.
4. Apply:

   ```bash
   terraform init
   terraform apply
   ```

5. Run the migration task printed as `migrate_command`, then wait for it to stop with exit code 0.
6. Point your DNS record at `load_balancer_dns_name`.
7. Create the first organisation with the command printed as `bootstrap_command`.

To upgrade, change `image`, run the migration task, then `terraform apply`. ECS rolls the services and rolls back on its own if the new tasks fail their health checks.

## Secrets

Terraform generates the database passwords, the Valkey token, `JWT_SECRET`, `SECRET_ENCRYPTION_KEY`, `LEDGER_SIGNING_KEY` and `METRICS_TOKEN`. The ledger key has `prevent_destroy` set: losing it doesn't break old signatures, but rotating it means adding the old public key to `LEDGER_PREVIOUS_PUBLIC_KEYS` first.

Language model keys are optional variables. You can leave them empty and add `OPENROUTER_API_KEY` to the secret in the console later; new tasks pick it up on the next deploy.

## Monitoring

CloudWatch alarms cover API 5xx errors, unhealthy targets, database CPU and storage, and a stopped worker. They publish to an SNS topic, optionally subscribed to `alarm_email`. The load balancer returns 404 for `/metrics`; scrape it from inside the VPC with the `METRICS_TOKEN` from the secret and the alert rules in `deploy/observability`.

## Cost

With the defaults (two API tasks, one worker, one beat, `db.t4g.medium` Multi-AZ, two `cache.t4g.small` nodes, one NAT gateway) the bill in eu-central-1 is roughly 330 to 380 USD a month before traffic. Setting `db_multi_az = false` and `single_nat_gateway = true` suits a staging environment.
