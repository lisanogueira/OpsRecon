# alias/aws/sns não serve: a política dessa chave é da AWS e não deixa o
# CloudWatch chamar kms:Decrypt / kms:GenerateDataKey*. O Step Functions não
# publica nestes tópicos (a falha vai para o SQS); quem publica é a Lambda
# notify e o alarme do CloudWatch.
resource "aws_kms_key" "notifications" {
  description             = "Criptografa os topicos SNS de relatorio e de alarme."
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.notifications_key.json
}

resource "aws_kms_alias" "notifications" {
  name          = "alias/${local.name}-sns"
  target_key_id = aws_kms_key.notifications.key_id
}

data "aws_iam_policy_document" "notifications_key" {
  statement {
    sid       = "EnableAccountIam"
    actions   = ["kms:*"]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${var.account_id}:root"]
    }
  }

  statement {
    sid       = "AllowSnsDelivery"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey*"]
    resources = ["*"]

    principals {
      type        = "Service"
      identifiers = ["sns.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }

  statement {
    sid       = "AllowCloudWatchAlarms"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey*"]
    resources = ["*"]

    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:cloudwatch:${var.region}:${var.account_id}:alarm:opsrecon-*"]
    }
  }
}

resource "aws_sns_topic" "reports" {
  name              = "${local.name}-reports"
  kms_master_key_id = aws_kms_key.notifications.arn
}

resource "aws_sns_topic" "alerts" {
  name              = "${local.name}-alerts"
  kms_master_key_id = aws_kms_key.notifications.arn
}

data "aws_iam_policy_document" "alerts_topic" {
  statement {
    sid       = "AllowCloudWatchPublish"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]

    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:cloudwatch:${var.region}:${var.account_id}:alarm:opsrecon-*"]
    }
  }
}

resource "aws_sns_topic_policy" "alerts" {
  arn    = aws_sns_topic.alerts.arn
  policy = data.aws_iam_policy_document.alerts_topic.json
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
