variable "name" {
  type = string
}

variable "folder_id" {
  type = string
}

variable "buckets_prefix" {
  type = string
}

variable "logs_retention_days" {
  type    = number
  default = 30
}
