locals {
  name = "credit-${var.environment}"

  # Диапазоны подов и сервисов не должны пересекаться с подсетями VPC.
  pod_cidr     = "10.112.0.0/16"
  service_cidr = "10.96.0.0/16"
}

module "vpc" {
  source       = "./modules/vpc"
  name         = local.name
  zones        = var.zones
  subnet_cidrs = var.subnet_cidrs
  pod_cidr     = local.pod_cidr
  service_cidr = local.service_cidr
  admin_cidrs  = var.admin_cidrs
}

module "kubernetes" {
  source          = "./modules/kubernetes"
  name            = local.name
  folder_id       = var.folder_id
  network_id      = module.vpc.network_id
  subnet_ids      = module.vpc.subnet_ids
  zones           = module.vpc.zones
  k8s_version     = var.k8s_version
  regional_master = var.regional_master
  pod_cidr        = local.pod_cidr
  service_cidr    = local.service_cidr
  cpu_node_group  = var.cpu_node_group
  gpu_node_group  = var.gpu_node_group

  master_security_group_ids = [
    module.vpc.cluster_security_group_id,
    module.vpc.master_security_group_id,
  ]
  node_security_group_ids = [
    module.vpc.cluster_security_group_id,
    module.vpc.nodes_security_group_id,
  ]
}

module "storage" {
  source         = "./modules/storage"
  name           = local.name
  folder_id      = var.folder_id
  buckets_prefix = "${var.buckets_prefix}-${var.environment}"
}

module "monitoring" {
  source                 = "./modules/monitoring"
  environment            = var.environment
  grafana_admin_password = var.grafana_admin_password
  logs_bucket            = module.storage.bucket_names["logs"]
  s3_access_key          = module.storage.access_key
  s3_secret_key          = module.storage.secret_key
  telegram_bot_token     = var.alert_telegram_bot_token
  telegram_chat_id       = var.alert_telegram_chat_id

  depends_on = [module.kubernetes]
}
