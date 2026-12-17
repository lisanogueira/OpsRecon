resource "aws_sns_topic" "reports" {
  name = "${local.name}-reports"
}

resource "aws_sns_topic" "alerts" {
  name = "${local.name}-alerts"
}

# O e-mail precisa ser confirmado pelo link que a AWS envia.
resource "aws_sns_topic_subscription" "email" {
  for_each = { reports = aws_sns_topic.reports.arn, alerts = aws_sns_topic.alerts.arn }

  topic_arn = each.value
  protocol  = "email"
  endpoint  = var.notification_email
}

resource "aws_sqs_queue" "errors" {
  name                      = "${local.name}-errors"
  message_retention_seconds = 1209600 # 14 dias
  sqs_managed_sse_enabled   = true
}

data "aws_iam_policy_document" "errors_queue" {
  statement {
    sid       = "AllowUndeliveredEvents"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.errors.arn]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_cloudwatch_event_rule.file_arrived.arn]
    }
  }
}

resource "aws_sqs_queue_policy" "errors" {
  queue_url = aws_sqs_queue.errors.url
  policy    = data.aws_iam_policy_document.errors_queue.json
}
