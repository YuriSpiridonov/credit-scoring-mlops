# Bootstrap создает бакет для remote state. Этот каталог хранит свой
# state локально: бакета еще нет, и хранить в нем state самого бакета нельзя.

terraform {
  required_version = ">= 1.6"
  required_providers {
    yandex = {
      source  = "yandex-cloud/yandex"
      version = "~> 0.130"
    }
  }
}

provider "yandex" {
  cloud_id  = var.cloud_id
  folder_id = var.folder_id
  zone      = "ru-central1-a"
}

variable "cloud_id" {
  type = string
}

variable "folder_id" {
  type = string
}

variable "state_bucket_name" {
  type        = string
  description = "Имя бакета для state, должно быть уникальным во всем Object Storage"
}

# Отдельный сервисный аккаунт только для state: у него нет прав на кластер.
resource "yandex_iam_service_account" "terraform_state" {
  name        = "terraform-state"
  description = "Доступ Terraform к бакету с remote state"
}

resource "yandex_resourcemanager_folder_iam_member" "state_storage" {
  folder_id = var.folder_id
  role      = "storage.editor"
  member    = "serviceAccount:${yandex_iam_service_account.terraform_state.id}"
}

resource "yandex_resourcemanager_folder_iam_member" "state_ydb" {
  folder_id = var.folder_id
  role      = "ydb.editor"
  member    = "serviceAccount:${yandex_iam_service_account.terraform_state.id}"
}

resource "yandex_iam_service_account_static_access_key" "terraform_state" {
  service_account_id = yandex_iam_service_account.terraform_state.id
  description        = "Ключ для backend s3"
}

resource "yandex_kms_symmetric_key" "state" {
  name              = "terraform-state-key"
  default_algorithm = "AES_256"
  rotation_period   = "8760h"
}

resource "yandex_storage_bucket" "state" {
  bucket     = var.state_bucket_name
  access_key = yandex_iam_service_account_static_access_key.terraform_state.access_key
  secret_key = yandex_iam_service_account_static_access_key.terraform_state.secret_key

  # Версии state нужны, чтобы откатиться после неудачного apply.
  versioning {
    enabled = true
  }

  server_side_encryption_configuration {
    rule {
      apply_server_side_encryption_by_default {
        kms_master_key_id = yandex_kms_symmetric_key.state.id
        sse_algorithm     = "aws:kms"
      }
    }
  }

  depends_on = [yandex_resourcemanager_folder_iam_member.state_storage]
}

# YDB в serverless-режиме поддерживает DynamoDB API. Backend s3 использует
# его для блокировки state, чтобы два apply не шли одновременно.
resource "yandex_ydb_database_serverless" "state_lock" {
  name = "terraform-state-lock"
}

output "state_bucket" {
  value = yandex_storage_bucket.state.bucket
}

output "lock_endpoint" {
  value = yandex_ydb_database_serverless.state_lock.document_api_endpoint
}

output "access_key" {
  value = yandex_iam_service_account_static_access_key.terraform_state.access_key
}

output "secret_key" {
  value     = yandex_iam_service_account_static_access_key.terraform_state.secret_key
  sensitive = true
}
