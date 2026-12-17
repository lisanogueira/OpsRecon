locals {
  pandas_layer_arn = format(
    "arn:aws:lambda:%s:336392948345:layer:AWSSDKPandas-Python313-Arm64:%d",
    var.region, var.pandas_layer_version,
  )

  # "global.anthropic.claude-x" -> "anthropic.claude-x"
  bedrock_base_model = join(".", slice(
    split(".", var.bedrock_model_id), 1, length(split(".", var.bedrock_model_id)),
  ))

  objects = "${aws_s3_bucket.data.arn}/"

  # Uma entrada por Lambda, com as permissões que só ela tem.
  functions = {
    validate = {
      memory      = 1024
      timeout     = 60
      layers      = []
      environment = { MAX_FILE_MB = tostring(var.max_file_mb) }
      statements = [
        {
          actions   = ["s3:GetObject", "s3:GetObjectVersion", "s3:DeleteObject"]
          resources = ["${local.objects}incoming/*"]
        },
        {
          actions   = ["s3:PutObject"]
          resources = ["${local.objects}quarantine/*"]
        },
      ]
    }

    reconcile = {
      memory  = 2048
      timeout = 300
      layers  = [local.pandas_layer_arn]
      environment = {
        AMOUNT_TOLERANCE = var.amount_tolerance
        PRICE_TOLERANCE  = var.price_tolerance
      }
      statements = [
        {
          actions   = ["s3:GetObject", "s3:GetObjectVersion"]
          resources = ["${local.objects}incoming/*"]
        },
        {
          actions   = ["s3:PutObject"]
          resources = ["${local.objects}processed/*", "${local.objects}reports/*"]
        },
      ]
    }

    summarize = {
      memory      = 256
      timeout     = 90
      layers      = []
      environment = { BEDROCK_MODEL_ID = var.bedrock_model_id }
      statements = [
        {
          actions   = ["s3:GetObject"]
          resources = ["${local.objects}reports/*"]
        },
        {
          # O perfil de inferência roteia entre regiões, por isso o "*" no modelo.
          actions = ["bedrock:InvokeModel"]
          resources = [
            "arn:aws:bedrock:${var.region}:${var.account_id}:inference-profile/${var.bedrock_model_id}",
            "arn:aws:bedrock:*::foundation-model/${local.bedrock_base_model}",
          ]
        },
      ]
    }

    notify = {
      memory  = 256
      timeout = 30
      layers  = []
      environment = {
        REPORTS_TOPIC_ARN      = aws_sns_topic.reports.arn
        REPORT_URL_TTL_SECONDS = tostring(var.report_url_ttl_seconds)
      }
      statements = [
        {
          actions   = ["s3:GetObject", "s3:PutObject"]
          resources = ["${local.objects}reports/*"]
        },
        {
          actions   = ["sns:Publish"]
          resources = [aws_sns_topic.reports.arn]
        },
        {
          actions   = ["kms:Decrypt", "kms:GenerateDataKey*"]
          resources = [aws_kms_key.notifications.arn]
        },
      ]
    }
  }

  # Com o resumo desligado, nem a Lambda nem a permissão do Bedrock existem.
  enabled_functions = toset([
    for name in ["validate", "reconcile", "summarize", "notify"] : name
    if name != "summarize" || var.enable_ai_summary
  ])
}

data "archive_file" "source" {
  type             = "zip"
  source_dir       = "${path.module}/../../src"
  output_path      = "${path.module}/.build/source.zip"
  output_file_mode = "0644"
  excludes         = ["**/__pycache__/**"]
}

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  for_each = local.enabled_functions

  name                 = "${local.name}-${each.key}"
  path                 = "/opsrecon/"
  assume_role_policy   = data.aws_iam_policy_document.lambda_trust.json
  permissions_boundary = local.boundary_arn
}

data "aws_iam_policy_document" "lambda" {
  for_each = local.enabled_functions

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda[each.key].arn}:*"]
  }

  dynamic "statement" {
    for_each = local.functions[each.key].statements

    content {
      actions   = statement.value.actions
      resources = statement.value.resources
    }
  }
}

resource "aws_iam_role_policy" "lambda" {
  for_each = local.enabled_functions

  name   = "permissions"
  role   = aws_iam_role.lambda[each.key].name
  policy = data.aws_iam_policy_document.lambda[each.key].json
}

resource "aws_cloudwatch_log_group" "lambda" {
  for_each = local.enabled_functions

  name              = "/aws/lambda/${local.name}-${each.key}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "step" {
  for_each = local.enabled_functions

  function_name    = "${local.name}-${each.key}"
  role             = aws_iam_role.lambda[each.key].arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "opsrecon.handlers.${each.key}.handler"
  filename         = data.archive_file.source.output_path
  source_code_hash = data.archive_file.source.output_base64sha256
  memory_size      = local.functions[each.key].memory
  timeout          = local.functions[each.key].timeout
  layers           = local.functions[each.key].layers

  environment {
    variables = merge(
      { ENVIRONMENT = var.environment, LOG_LEVEL = "INFO" },
      local.functions[each.key].environment,
    )
  }

  depends_on = [aws_iam_role_policy.lambda]
}
