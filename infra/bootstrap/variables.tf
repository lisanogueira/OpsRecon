variable "account_id" {
  description = "ID da conta AWS. Impede aplicar na conta errada."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "O ID da conta tem 12 dígitos."
  }
}

variable "region" {
  description = "Região da AWS. Use a mesma na stack principal."
  type        = string
  default     = "us-east-1"
}

variable "github_repository" {
  description = "Repositório no formato dono/nome, com maiúsculas e minúsculas exatas. O padrão é o nome canônico deste repositório."
  type        = string
  default     = "lisanogueira/OpsRecon"

  validation {
    condition     = can(regex("^[^/]+/[^/]+$", var.github_repository))
    error_message = "Use o formato dono/nome."
  }
}

variable "github_owner_id" {
  description = "ID numérico do dono (claim repository_owner_id). O padrão é o de lisanogueira/OpsRecon."
  type        = string
  default     = "119270950"

  validation {
    condition     = can(regex("^[0-9]+$", var.github_owner_id))
    error_message = "O ID do dono é numérico."
  }
}

variable "github_repository_id" {
  description = "ID numérico do repositório (claim repository_id). O padrão é o de lisanogueira/OpsRecon."
  type        = string
  default     = "1501072175"

  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "O ID do repositório é numérico."
  }
}
