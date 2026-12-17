output "data_bucket" {
  description = "Bucket que recebe os arquivos em incoming/AAAA-MM-DD/."
  value       = aws_s3_bucket.data.bucket
}

output "state_machine_arn" {
  description = "Fluxo de conciliação."
  value       = aws_sfn_state_machine.reconciliation.arn
}

output "error_queue_url" {
  description = "Fila de erros."
  value       = aws_sqs_queue.errors.url
}

output "dashboard_url" {
  description = "Painel no CloudWatch."
  value       = "https://${var.region}.console.aws.amazon.com/cloudwatch/home?region=${var.region}#dashboards/dashboard/${local.name}"
}
