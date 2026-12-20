# Сервисный аккаунт приложения: DVC, Airflow и Loki пишут в бакеты
# от его имени. Права на кластер у него нет.
resource "yandex_iam_service_account" "storage" {
  name = "${var.name}-storage"
}

resource "yandex_resourcemanager_folder_iam_member" "storage_editor" {
  folder_id = var.folder_id
  role      = "storage.editor"
  member    = "serviceAccount:${yandex_iam_service_account.storage.id}"
}

resource "yandex_resourcemanager_folder_iam_member" "kms_user" {
  folder_id = var.folder_id
  role      = "kms.keys.encrypterDecrypter"
  member    = "serviceAccount:${yandex_iam_service_account.storage.id}"
}

resource "yandex_iam_service_account_static_access_key" "storage" {
  service_account_id = yandex_iam_service_account.storage.id
  description        = "Ключ S3 для DVC, Airflow и Loki"
}

resource "yandex_kms_symmetric_key" "storage" {
  name              = "${var.name}-storage"
  default_algorithm = "AES_256"
  rotation_period   = "8760h"
}

locals {
  buckets = {
    # Кэш DVC: данные, модели и препроцессор всех версий.
    dvc = { versioning = true, expire_days = 0 }
    # Отчеты Evidently и эталонные выборки для мониторинга дрифта.
    reports = { versioning = false, expire_days = 180 }
    # Чанки логов Loki. Старые логи удаляются правилом жизненного цикла.
    logs = { versioning = false, expire_days = var.logs_retention_days }
  }
}

resource "yandex_storage_bucket" "this" {
  for_each   = local.buckets
  bucket     = "${var.buckets_prefix}-${each.key}"
  access_key = yandex_iam_service_account_static_access_key.storage.access_key
  secret_key = yandex_iam_service_account_static_access_key.storage.secret_key

  versioning {
    enabled = each.value.versioning
  }

  server_side_encryption_configuration {
    rule {
      apply_server_side_encryption_by_default {
        kms_master_key_id = yandex_kms_symmetric_key.storage.id
        sse_algorithm     = "aws:kms"
      }
    }
  }

  dynamic "lifecycle_rule" {
    for_each = each.value.expire_days > 0 ? [1] : []
    content {
      id      = "expire-old-objects"
      enabled = true
      expiration {
        days = each.value.expire_days
      }
    }
  }

  # Бакеты закрыты от анонимного доступа.
  anonymous_access_flags {
    read        = false
    list        = false
    config_read = false
  }

  depends_on = [yandex_resourcemanager_folder_iam_member.storage_editor]
}

resource "yandex_container_registry" "this" {
  name = "${var.name}-registry"
}
