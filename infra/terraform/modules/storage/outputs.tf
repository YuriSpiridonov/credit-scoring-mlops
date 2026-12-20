output "bucket_names" {
  value = { for key, bucket in yandex_storage_bucket.this : key => bucket.bucket }
}

output "registry_id" {
  value = yandex_container_registry.this.id
}

output "access_key" {
  value = yandex_iam_service_account_static_access_key.storage.access_key
}

output "secret_key" {
  value     = yandex_iam_service_account_static_access_key.storage.secret_key
  sensitive = true
}
