variable "cloud_id" {
  type        = string
  description = "ID облака в Yandex Cloud"
}

variable "folder_id" {
  type        = string
  description = "ID каталога, в котором создаются ресурсы"
}

variable "service_account_key_file" {
  type        = string
  description = "Путь к JSON-ключу сервисного аккаунта для Terraform"
  default     = null
}

variable "environment" {
  type        = string
  description = "Окружение: staging или production"
  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment должен быть staging или production."
  }
}

variable "default_zone" {
  type    = string
  default = "ru-central1-a"
}

variable "zones" {
  type        = list(string)
  description = "Зоны доступности для подсетей и узлов"
  default     = ["ru-central1-a", "ru-central1-b", "ru-central1-d"]
}

variable "subnet_cidrs" {
  type    = list(string)
  default = ["10.10.0.0/24", "10.11.0.0/24", "10.12.0.0/24"]
}

variable "k8s_version" {
  type    = string
  default = "1.31"
}

variable "regional_master" {
  type        = bool
  description = "Региональный мастер в трех зонах. Для staging хватает зонального."
  default     = false
}

variable "admin_cidrs" {
  type        = list(string)
  description = "Адреса, с которых разрешен доступ к API кластера и SSH к узлам"
}

variable "cpu_node_group" {
  type = object({
    platform_id = string
    cores       = number
    memory      = number
    disk_size   = number
    min_size    = number
    max_size    = number
    preemptible = bool
  })
}

variable "gpu_node_group" {
  type = object({
    enabled     = bool
    platform_id = string
    cores       = number
    memory      = number
    gpus        = number
    disk_size   = number
    max_size    = number
  })
}

variable "buckets_prefix" {
  type        = string
  description = "Префикс имен бакетов, должен быть уникальным в Object Storage"
}

variable "grafana_admin_password" {
  type      = string
  sensitive = true
}

variable "alert_telegram_bot_token" {
  type      = string
  sensitive = true
  default   = ""
}

variable "alert_telegram_chat_id" {
  type    = string
  default = ""
}
