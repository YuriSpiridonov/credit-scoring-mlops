variable "name" {
  type        = string
  description = "Префикс имен ресурсов"
}

variable "zones" {
  type = list(string)
}

variable "subnet_cidrs" {
  type = list(string)
}

variable "pod_cidr" {
  type        = string
  description = "Диапазон адресов подов (cluster_ipv4_range)"
}

variable "service_cidr" {
  type        = string
  description = "Диапазон адресов сервисов (service_ipv4_range)"
}

variable "admin_cidrs" {
  type        = list(string)
  description = "Адреса администраторов для API кластера и SSH"
}
