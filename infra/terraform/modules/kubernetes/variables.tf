variable "name" {
  type = string
}

variable "folder_id" {
  type = string
}

variable "network_id" {
  type = string
}

variable "subnet_ids" {
  type = list(string)
}

variable "zones" {
  type = list(string)
}

variable "k8s_version" {
  type = string
}

variable "regional_master" {
  type = bool
}

variable "pod_cidr" {
  type = string
}

variable "service_cidr" {
  type = string
}

variable "master_security_group_ids" {
  type = list(string)
}

variable "node_security_group_ids" {
  type = list(string)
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
