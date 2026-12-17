output "state_bucket" {
  description = "Bucket do estado remoto."
  value       = aws_s3_bucket.state.bucket
}

output "role_arns" {
  description = "Papéis assumidos pela pipeline."
  value       = { for name, role in aws_iam_role.github : name => role.arn }
}
