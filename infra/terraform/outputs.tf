output "cluster_id" {
  value = module.kubernetes.cluster_id
}

output "cluster_name" {
  value = module.kubernetes.cluster_name
}

output "registry_id" {
  value = module.storage.registry_id
}

output "bucket_names" {
  value = module.storage.bucket_names
}

output "storage_access_key" {
  value = module.storage.access_key
}

output "storage_secret_key" {
  value     = module.storage.secret_key
  sensitive = true
}

output "kubeconfig_command" {
  description = "Команда для получения kubeconfig"
  value       = "yc managed-kubernetes cluster get-credentials ${module.kubernetes.cluster_name} --external --force"
}
