locals {
  state_machine = { StateMachineArn = aws_sfn_state_machine.reconciliation.arn }

  alarms = {
    error-queue = {
      description = "Ha mensagens na fila de erros"
      namespace   = "AWS/SQS"
      metric      = "ApproximateNumberOfMessagesVisible"
      statistic   = "Maximum"
      dimensions  = { QueueName = aws_sqs_queue.errors.name }
    }
    execution-failed = {
      description = "Uma execucao do fluxo falhou"
      namespace   = "AWS/States"
      metric      = "ExecutionsFailed"
      statistic   = "Sum"
      dimensions  = local.state_machine
    }
    execution-timed-out = {
      description = "Uma execucao do fluxo passou do tempo limite"
      namespace   = "AWS/States"
      metric      = "ExecutionsTimedOut"
      statistic   = "Sum"
      dimensions  = local.state_machine
    }
    file-quarantined = {
      description = "Um arquivo foi para a quarentena"
      namespace   = "OpsRecon"
      metric      = "FilesQuarantined"
      statistic   = "Sum"
      dimensions  = { Environment = var.environment }
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "this" {
  for_each = local.alarms

  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = "${each.value.description}. Procedimento em docs/RUNBOOK.md"
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  statistic           = each.value.statistic
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = each.key == "error-queue" ? [aws_sns_topic.alerts.arn] : []
}

resource "aws_cloudwatch_dashboard" "this" {
  dashboard_name = local.name

  dashboard_body = jsonencode({
    widgets = [
      for index, widget in [
        {
          title   = "Divergências e operações"
          stat    = "Sum"
          metrics = [for m in ["OperationsReconciled", "Breaks"] : ["OpsRecon", m, "Environment", var.environment]]
        },
        {
          title   = "Taxa de conciliação (%)"
          stat    = "Average"
          metrics = [["OpsRecon", "MatchRate", "Environment", var.environment]]
        },
        {
          title = "Execuções do fluxo"
          stat  = "Sum"
          metrics = [
            for m in ["ExecutionsSucceeded", "ExecutionsFailed", "ExecutionsTimedOut"] :
            ["AWS/States", m, "StateMachineArn", aws_sfn_state_machine.reconciliation.arn]
          ]
        },
        {
          title = "Quarentena e fila de erros"
          stat  = "Maximum"
          metrics = [
            ["OpsRecon", "FilesQuarantined", "Environment", var.environment],
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", aws_sqs_queue.errors.name],
          ]
        },
        {
          title = "Duração das Lambdas (p95, ms)"
          stat  = "p95"
          metrics = [
            for f in aws_lambda_function.step :
            ["AWS/Lambda", "Duration", "FunctionName", f.function_name]
          ]
        },
        {
          title = "Erros das Lambdas"
          stat  = "Sum"
          metrics = [
            for f in aws_lambda_function.step :
            ["AWS/Lambda", "Errors", "FunctionName", f.function_name]
          ]
        },
        ] : {
        type   = "metric"
        x      = index % 2 * 12
        y      = floor(index / 2) * 6
        width  = 12
        height = 6
        properties = {
          title   = widget.title
          region  = var.region
          stat    = widget.stat
          period  = 300
          view    = "timeSeries"
          metrics = widget.metrics
        }
      }
    ]
  })
}

resource "aws_budgets_budget" "monthly" {
  name         = "${local.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # Avisa em 80% do gasto real e quando a previsão passa do teto.
  dynamic "notification" {
    for_each = { ACTUAL = 80, FORECASTED = 100 }

    content {
      notification_type          = notification.key
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      comparison_operator        = "GREATER_THAN"
      subscriber_email_addresses = [var.notification_email]
    }
  }
}
