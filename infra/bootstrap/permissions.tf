locals {
  account = var.account_id
  region  = var.region

  data_bucket    = "arn:aws:s3:::opsrecon-*-data-${local.account}"
  workload_roles = "arn:aws:iam::${local.account}:role/opsrecon/*"
  lambda_arn     = "arn:aws:lambda:${local.region}:${local.account}:function:opsrecon-*"
  states_arn     = "arn:aws:states:${local.region}:${local.account}:stateMachine:opsrecon-*"
  rule_arn       = "arn:aws:events:${local.region}:${local.account}:rule/opsrecon-*"
  topic_arn      = "arn:aws:sns:${local.region}:${local.account}:opsrecon-*"
  queue_arn      = "arn:aws:sqs:${local.region}:${local.account}:opsrecon-*"
  alarm_arn      = "arn:aws:cloudwatch:${local.region}:${local.account}:alarm:opsrecon-*"
  dashboard_arn  = "arn:aws:cloudwatch::${local.account}:dashboard/opsrecon-*"
  budget_arn     = "arn:aws:budgets::${local.account}:budget/opsrecon-*"
  pandas_layer   = "arn:aws:lambda:${local.region}:336392948345:layer:AWSSDKPandas-*"
  log_groups = [
    "arn:aws:logs:${local.region}:${local.account}:log-group:/aws/lambda/opsrecon-*",
    "arn:aws:logs:${local.region}:${local.account}:log-group:/aws/vendedlogs/states/opsrecon-*",
  ]
}

# --- Limite dos papéis da aplicação ------------------------------------------
# A pipeline cria papéis no IAM. Sem este limite, quem controlasse a pipeline
# poderia criar um papel de administrador. Com ele, nenhum papel criado por ela
# passa destas ações, seja qual for a política anexada.

data "aws_iam_policy_document" "workload_boundary" {
  statement {
    sid       = "Data"
    actions   = ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${local.data_bucket}/*"]
  }

  statement {
    sid       = "Messaging"
    actions   = ["sns:Publish", "sqs:SendMessage"]
    resources = [local.topic_arn, local.queue_arn]
  }

  statement {
    sid       = "Orchestration"
    actions   = ["lambda:InvokeFunction", "states:StartExecution"]
    resources = [local.lambda_arn, "${local.lambda_arn}:*", local.states_arn]
  }

  statement {
    sid       = "FunctionLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [for arn in local.log_groups : "${arn}:*"]
  }

  statement {
    sid     = "ClaudeModels"
    actions = ["bedrock:InvokeModel"]
    resources = [
      "arn:aws:bedrock:*::foundation-model/anthropic.claude-*",
      "arn:aws:bedrock:${local.region}:${local.account}:inference-profile/*.anthropic.claude-*",
    ]
  }

  statement {
    sid       = "StepFunctionsLogDelivery"
    actions   = local.log_delivery_actions
    resources = ["*"] # a AWS não aceita escopo por recurso nestas ações
  }

  # Teto para publicar no tópico criptografado. A política da Lambda restringe à chave.
  statement {
    sid       = "PublishEncryptedNotification"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey*"]
    resources = ["arn:aws:kms:${local.region}:${local.account}:key/*"]
  }
}

locals {
  log_delivery_actions = [
    "logs:CreateLogDelivery",
    "logs:DeleteLogDelivery",
    "logs:DescribeLogGroups",
    "logs:DescribeResourcePolicies",
    "logs:GetLogDelivery",
    "logs:ListLogDeliveries",
    "logs:PutResourcePolicy",
    "logs:UpdateLogDelivery",
  ]
}

resource "aws_iam_policy" "workload_boundary" {
  name        = "opsrecon-workload-boundary"
  description = "Limite maximo dos papeis criados pela pipeline do OpsRecon"
  policy      = data.aws_iam_policy_document.workload_boundary.json
}

# --- Plan: leitura dos recursos e trava do estado, usado nos pull requests ----

data "aws_iam_policy_document" "plan" {
  statement {
    sid       = "StateBucket"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.state.arn]
  }

  statement {
    sid       = "ReadState"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.state.arn}/main/*"]
  }

  # use_lockfile grava e apaga main/terraform.tfstate.tflock antes do plan.
  statement {
    sid     = "StateLock"
    actions = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = [
      "${aws_s3_bucket.state.arn}/main/*.tflock",
    ]
  }

  statement {
    sid = "ReadResources"
    actions = [
      "budgets:ListTagsForResource",
      "budgets:ViewBudget",
      "cloudwatch:DescribeAlarms",
      "cloudwatch:GetDashboard",
      "cloudwatch:ListTagsForResource",
      "events:DescribeRule",
      "events:ListTagsForResource",
      "events:ListTargetsByRule",
      "iam:GetRole",
      "iam:GetRolePolicy",
      "iam:ListAttachedRolePolicies",
      "iam:ListRolePolicies",
      "lambda:GetFunction",
      "lambda:GetFunctionCodeSigningConfig",
      "lambda:GetFunctionConfiguration",
      "lambda:ListVersionsByFunction",
      "logs:ListTagsForResource",
      "s3:GetAccelerateConfiguration",
      "s3:GetBucket*",
      "s3:GetEncryptionConfiguration",
      "s3:GetLifecycleConfiguration",
      "s3:GetReplicationConfiguration",
      "s3:ListBucket",
      "s3:ListTagsForResource",
      "sns:GetSubscriptionAttributes",
      "sns:GetTopicAttributes",
      "sns:ListTagsForResource",
      "sqs:GetQueueAttributes",
      "sqs:GetQueueUrl",
      "sqs:ListQueueTags",
      "states:DescribeStateMachine",
      "states:ListStateMachineVersions",
      "states:ListTagsForResource",
    ]
    resources = concat(
      [
        local.data_bucket, local.workload_roles, local.lambda_arn, local.states_arn,
        local.rule_arn, local.topic_arn, "${local.topic_arn}:*", local.queue_arn,
        local.alarm_arn, local.dashboard_arn, local.budget_arn,
      ],
      flatten([for arn in local.log_groups : [arn, "${arn}:*"]]),
    )
  }

  statement {
    sid = "ReadWithoutResourceScope"
    actions = [
      "cloudwatch:DescribeAlarms",
      "kms:ListAliases",
      "logs:DescribeLogGroups",
      "states:ValidateStateMachineDefinition",
    ]
    resources = ["*"]
  }

  statement {
    sid = "ReadNotificationKey"
    actions = [
      "kms:DescribeKey",
      "kms:GetKeyPolicy",
      "kms:GetKeyRotationStatus",
      "kms:ListResourceTags",
    ]
    resources = [
      "arn:aws:kms:${local.region}:${local.account}:key/*",
      "arn:aws:kms:${local.region}:${local.account}:alias/opsrecon-*",
    ]
  }
}

# --- Apply: altera só recursos com o prefixo do projeto ----------------------

data "aws_iam_policy_document" "apply" {
  statement {
    sid       = "WriteState"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.state.arn}/main/*"]
  }

  statement {
    sid       = "ReleaseStateLock"
    actions   = ["s3:DeleteObject"]
    resources = ["${aws_s3_bucket.state.arn}/main/*.tflock"]
  }

  # Configura o bucket de dados, mas não lê nem apaga o conteúdo.
  statement {
    sid = "DataBucketSettings"
    actions = [
      "s3:CreateBucket",
      "s3:DeleteBucket",
      "s3:DeleteBucketPolicy",
      "s3:PutBucket*",
      "s3:PutEncryptionConfiguration",
      "s3:PutLifecycleConfiguration",
      "s3:TagResource",
      "s3:UntagResource",
    ]
    resources = [local.data_bucket]
  }

  # Curinga por serviço, mas restrito ao prefixo "opsrecon-" desta conta.
  statement {
    sid = "ProjectResources"
    actions = [
      "budgets:*",
      "cloudwatch:*",
      "events:*",
      "lambda:*",
      "logs:*",
      "sns:*",
      "sqs:*",
      "states:*",
    ]
    resources = concat(
      [
        local.lambda_arn, "${local.lambda_arn}:*", local.states_arn, "${local.states_arn}:*",
        local.rule_arn, local.topic_arn, "${local.topic_arn}:*", local.queue_arn,
        local.alarm_arn, local.dashboard_arn, local.budget_arn,
      ],
      flatten([for arn in local.log_groups : [arn, "${arn}:*"]]),
    )
  }

  statement {
    sid       = "ReplaceEmailSubscription"
    actions   = ["sns:Unsubscribe"]
    resources = ["*"] # a AWS não aceita escopo por recurso nesta ação
  }

  # CreateKey não aceita ARN de chave. As demais ações ficam no prefixo do projeto.
  statement {
    sid       = "CreateNotificationKey"
    actions   = ["kms:CreateKey"]
    resources = ["*"]
  }

  statement {
    sid = "ManageNotificationKey"
    actions = [
      "kms:CreateAlias",
      "kms:DeleteAlias",
      "kms:DescribeKey",
      "kms:EnableKeyRotation",
      "kms:GetKeyPolicy",
      "kms:GetKeyRotationStatus",
      "kms:ListResourceTags",
      "kms:PutKeyPolicy",
      "kms:ScheduleKeyDeletion",
      "kms:TagResource",
      "kms:UntagResource",
      "kms:UpdateAlias",
      "kms:UpdateKeyDescription",
    ]
    resources = [
      "arn:aws:kms:${local.region}:${local.account}:key/*",
      "arn:aws:kms:${local.region}:${local.account}:alias/opsrecon-*",
    ]
  }

  statement {
    sid       = "UsePandasLayer"
    actions   = ["lambda:GetLayerVersion"]
    resources = ["${local.pandas_layer}:*"]
  }

  # Criar papel ou mexer em política só vale para papéis que têm o limite.
  statement {
    sid = "WriteWorkloadRolesWithBoundary"
    actions = [
      "iam:CreateRole",
      "iam:DeleteRolePolicy",
      "iam:PutRolePermissionsBoundary",
      "iam:PutRolePolicy",
    ]
    resources = [local.workload_roles]

    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [aws_iam_policy.workload_boundary.arn]
    }
  }

  statement {
    sid = "ManageWorkloadRoles"
    actions = [
      "iam:DeleteRole",
      "iam:ListInstanceProfilesForRole",
      "iam:TagRole",
      "iam:UntagRole",
      "iam:UpdateAssumeRolePolicy",
      "iam:UpdateRole",
      "iam:UpdateRoleDescription",
    ]
    resources = [local.workload_roles]
  }

  statement {
    sid       = "PassWorkloadRoles"
    actions   = ["iam:PassRole"]
    resources = [local.workload_roles]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["events.amazonaws.com", "lambda.amazonaws.com", "states.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "read" {
  for_each = local.roles

  name   = "read"
  role   = aws_iam_role.github[each.key].name
  policy = data.aws_iam_policy_document.plan.json
}

resource "aws_iam_role_policy" "apply" {
  name   = "apply"
  role   = aws_iam_role.github["apply"].name
  policy = data.aws_iam_policy_document.apply.json
}
