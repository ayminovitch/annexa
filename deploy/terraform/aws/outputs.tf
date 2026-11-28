output "load_balancer_dns_name" {
  description = "Point a CNAME or alias record for domain_name at this name."
  value       = aws_lb.main.dns_name
}

output "app_secret_arn" {
  description = "Secrets Manager secret holding the runtime configuration."
  value       = aws_secretsmanager_secret.app.arn
}

output "cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "migrate_command" {
  description = "Run this after every deploy that ships a migration, before updating the services."
  value = join(" ", [
    "aws ecs run-task",
    "--region ${var.region}",
    "--cluster ${aws_ecs_cluster.main.name}",
    "--task-definition ${aws_ecs_task_definition.migrate.family}",
    "--launch-type FARGATE",
    "--network-configuration 'awsvpcConfiguration={subnets=[${join(",", aws_subnet.private[*].id)}],securityGroups=[${aws_security_group.app.id}],assignPublicIp=DISABLED}'",
  ])
}

output "bootstrap_command" {
  description = "Run once to create the first organisation and owner."
  value = join(" ", [
    "aws ecs execute-command",
    "--region ${var.region}",
    "--cluster ${aws_ecs_cluster.main.name}",
    "--task <api-task-id> --container api --interactive",
    "--command \"annexa-admin bootstrap --tenant 'Your Org' --email you@example.com\"",
  ])
}
