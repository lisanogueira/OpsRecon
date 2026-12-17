variable "account_id" {
  description = "ID da conta AWS. Impede aplicar na conta errada."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "O ID da conta tem 12 dígitos."
  }
}

variable "region" {
  description = "Região da AWS."
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Nome do ambiente, usado no prefixo dos recursos."
  type        = string
  default     = "prod"

  validation {
    condition     = can(regex("^[a-z0-9]{2,10}$", var.environment))
    error_message = "Use de 2 a 10 letras minúsculas ou números."
  }
}

variable "notification_email" {
  description = "Recebe relatórios, alarmes e o alerta de orçamento."
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[^@ ]+@[^@ ]+$", var.notification_email))
    error_message = "Informe um e-mail válido."
  }
}

variable "enable_ai_summary" {
  description = "Liga o resumo em linguagem natural com o Bedrock."
  type        = bool
  default     = false
}

variable "bedrock_model_id" {
  description = "Perfil de inferência do Claude no Bedrock (global., us., eu. etc.)."
  type        = string
  default     = "global.anthropic.claude-haiku-5-5"

  validation {
    condition     = can(regex("^[a-z]+\\.anthropic\\.claude-", var.bedrock_model_id))
    error_message = "Use o ID de um perfil de inferência, como global.anthropic.claude-haiku-5-5."
  }
}

variable "amount_tolerance" {
  description = "Diferença máxima aceita no valor bruto, por operação."
  type        = string
  default     = "0.01"
}

variable "price_tolerance" {
  description = "Diferença máxima aceita no preço unitário."
  type        = string
  default     = "0"
}

variable "max_file_mb" {
  description = "Arquivos maiores que isto vão para a quarentena."
  type        = number
  default     = 20
}

variable "report_url_ttl_seconds" {
  description = "Validade do link do relatório. Ele também expira junto com a sessão da Lambda."
  type        = number
  default     = 3600

  validation {
    condition     = var.report_url_ttl_seconds >= 60 && var.report_url_ttl_seconds <= 43200
    error_message = "Use entre 60 segundos e 12 horas."
  }
}

variable "pandas_layer_version" {
  description = "Versão da layer pública AWSSDKPandas-Python313-Arm64."
  type        = number
  default     = 17
}

variable "log_retention_days" {
  description = "Retenção dos logs no CloudWatch."
  type        = number
  default     = 30
}

variable "monthly_budget_usd" {
  description = "Teto mensal que dispara o alerta de orçamento, em dólares."
  type        = number
  default     = 5
}

variable "force_destroy" {
  description = "Permite que o terraform destroy apague o bucket com dados dentro."
  type        = bool
  default     = false
}
