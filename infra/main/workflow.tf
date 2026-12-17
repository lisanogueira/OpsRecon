# --- Fluxo -------------------------------------------------------------------

locals {
  transient_errors = [
    "Lambda.ServiceException",
    "Lambda.AWSLambdaException",
    "Lambda.SdkClientException",
    "Lambda.TooManyRequestsException",
    "Lambda.ClientExecutionTimeoutException",
  ]

  on_failure = [{
    ErrorEquals = ["States.ALL"]
    ResultPath  = "$.error"
    Next        = "SendToErrorQueue"
  }]

  retry = [
    {
      ErrorEquals     = local.transient_errors
      IntervalSeconds = 2
      MaxAttempts     = 4
      BackoffRate     = 2
      JitterStrategy  = "FULL"
    },
    {
      ErrorEquals     = ["States.ALL"]
      IntervalSeconds = 5
      MaxAttempts     = 1
      BackoffRate     = 2
    },
  ]

  after_reconcile = var.enable_ai_summary ? "Summarize" : "Notify"

  states = {
    Start = {
      Type    = "Pass"
      Comment = "Guarda o evento original e o nome da execucao, que vai para os logs"
      Parameters = {
        "detail.$"    = "$"
        "execution.$" = "$$.Execution.Name"
      }
      Next = "Validate"
    }

    Validate = {
      Type       = "Task"
      Resource   = aws_lambda_function.step["validate"].arn
      ResultPath = "$.validation"
      Retry      = local.retry
      Catch      = local.on_failure
      Next       = "IsValid"
    }

    IsValid = {
      Type = "Choice"
      Choices = [{
        Variable      = "$.validation.valid"
        BooleanEquals = true
        Next          = "Reconcile"
      }]
      Default = "Notify"
    }

    Reconcile = {
      Type       = "Task"
      Resource   = aws_lambda_function.step["reconcile"].arn
      ResultPath = "$.reconciliation"
      Retry      = local.retry
      Catch      = local.on_failure
      Next       = local.after_reconcile
    }

    Notify = {
      Type       = "Task"
      Resource   = aws_lambda_function.step["notify"].arn
      ResultPath = "$.notification"
      Retry      = local.retry
      Catch      = local.on_failure
      End        = true
    }

    SendToErrorQueue = {
      Type     = "Task"
      Resource = "arn:aws:states:::sqs:sendMessage"
      Parameters = {
        QueueUrl = aws_sqs_queue.errors.url
        MessageBody = {
          "execution.$" = "$$.Execution.Id"
          "input.$"     = "$$.Execution.Input"
          "error.$"     = "$.error"
        }
      }
      ResultPath = null
      Retry      = local.retry
      Next       = "Failed"
    }

    Failed = {
      Type  = "Fail"
      Error = "ReconciliationFailed"
      Cause = "Veja a mensagem na fila de erros e os logs da etapa"
    }
  }

  # O resumo é um extra: se ele falhar, o relatório sai mesmo assim.
  ai_states = {
    for name, state in {
      Summarize = {
        Type       = "Task"
        Resource   = try(aws_lambda_function.step["summarize"].arn, "")
        ResultPath = "$.ai"
        Retry      = local.retry
        Catch = [{
          ErrorEquals = ["States.ALL"]
          ResultPath  = "$.ai_error"
          Next        = "Notify"
        }]
        Next = "Notify"
      }
    } : name => state if var.enable_ai_summary
  }
}

resource "aws_sfn_state_machine" "reconciliation" {
  name     = "${local.name}-reconciliation"
  role_arn = aws_iam_role.states.arn

  definition = jsonencode({
    Comment        = "OpsRecon: valida, concilia, resume e notifica"
    StartAt        = "Start"
    TimeoutSeconds = 1800
    States         = merge(local.states, local.ai_states)
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.states.arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  depends_on = [aws_iam_role_policy.states]
}

resource "aws_cloudwatch_log_group" "states" {
  name              = "/aws/vendedlogs/states/${local.name}-reconciliation"
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "states_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_iam_role" "states" {
  name                 = "${local.name}-states"
  path                 = "/opsrecon/"
  assume_role_policy   = data.aws_iam_policy_document.states_trust.json
  permissions_boundary = local.boundary_arn
}

data "aws_iam_policy_document" "states" {
  statement {
    actions   = ["lambda:InvokeFunction"]
    resources = [for function in aws_lambda_function.step : function.arn]
  }

  statement {
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.errors.arn]
  }

  statement {
    actions = [
      "logs:CreateLogDelivery",
      "logs:DeleteLogDelivery",
      "logs:DescribeLogGroups",
      "logs:DescribeResourcePolicies",
      "logs:GetLogDelivery",
      "logs:ListLogDeliveries",
      "logs:PutResourcePolicy",
      "logs:UpdateLogDelivery",
    ]
    resources = ["*"] # a AWS não aceita escopo por recurso nestas ações
  }
}

resource "aws_iam_role_policy" "states" {
  name   = "permissions"
  role   = aws_iam_role.states.name
  policy = data.aws_iam_policy_document.states.json
}

# --- Gatilho -----------------------------------------------------------------

resource "aws_cloudwatch_event_rule" "file_arrived" {
  name        = "${local.name}-file-arrived"
  description = "Arquivo novo em incoming/"

  event_pattern = jsonencode({
    source        = ["aws.s3"]
    "detail-type" = ["Object Created"]
    detail = {
      bucket = { name = [aws_s3_bucket.data.bucket] }
      # O ponto exige uma extensão, e assim ignora pastas criadas no console.
      object = { key = [{ wildcard = "incoming/*.*" }] }
    }
  })
}

resource "aws_cloudwatch_event_target" "start_reconciliation" {
  rule       = aws_cloudwatch_event_rule.file_arrived.name
  arn        = aws_sfn_state_machine.reconciliation.arn
  role_arn   = aws_iam_role.events.arn
  input_path = "$.detail"

  dead_letter_config {
    arn = aws_sqs_queue.errors.arn
  }

  depends_on = [aws_iam_role_policy.events]
}

data "aws_iam_policy_document" "events_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_iam_role" "events" {
  name                 = "${local.name}-events"
  path                 = "/opsrecon/"
  assume_role_policy   = data.aws_iam_policy_document.events_trust.json
  permissions_boundary = local.boundary_arn
}

data "aws_iam_policy_document" "events" {
  statement {
    actions   = ["states:StartExecution"]
    resources = [aws_sfn_state_machine.reconciliation.arn]
  }
}

resource "aws_iam_role_policy" "events" {
  name   = "permissions"
  role   = aws_iam_role.events.name
  policy = data.aws_iam_policy_document.events.json
}
