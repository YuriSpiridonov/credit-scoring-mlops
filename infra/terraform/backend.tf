# Remote state в Object Storage. Значения bucket, key и endpoint для
# блокировки передаются при init из файла environments/<env>.backend.hcl:
#   terraform init -backend-config=environments/staging.backend.hcl
terraform {
  backend "s3" {
    endpoints = {
      s3 = "https://storage.yandexcloud.net"
    }
    region = "ru-central1"

    # Object Storage совместим с S3, но не является AWS. Эти проверки
    # обращаются к AWS API и в Yandex Cloud завершаются ошибкой.
    skip_region_validation      = true
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_s3_checksum            = true
  }
}
