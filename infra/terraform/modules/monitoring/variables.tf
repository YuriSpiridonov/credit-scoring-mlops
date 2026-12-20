variable "namespace" {
  type    = string
  default = "monitoring"
}

variable "environment" {
  type = string
}

variable "grafana_admin_password" {
  type      = string
  sensitive = true
}

variable "logs_bucket" {
  type = string
}

variable "s3_access_key" {
  type = string
}

variable "s3_secret_key" {
  type      = string
  sensitive = true
}

variable "telegram_bot_token" {
  type      = string
  sensitive = true
  default   = ""
}

variable "telegram_chat_id" {
  type    = string
  default = ""
}

variable "prometheus_retention" {
  type    = string
  default = "15d"
}
