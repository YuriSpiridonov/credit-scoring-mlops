terraform {
  required_version = ">= 1.6"

  required_providers {
    yandex = {
      source  = "yandex-cloud/yandex"
      version = "~> 0.130"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.15"
    }
  }
}

provider "yandex" {
  cloud_id                 = var.cloud_id
  folder_id                = var.folder_id
  zone                     = var.default_zone
  service_account_key_file = var.service_account_key_file
}

# Helm подключается к кластеру по выходам модуля kubernetes. Токен берется
# через yc CLI, поэтому статический kubeconfig в репозитории не нужен.
provider "helm" {
  kubernetes {
    host                   = module.kubernetes.external_endpoint
    cluster_ca_certificate = module.kubernetes.ca_certificate
    exec {
      api_version = "client.authentication.k8s.io/v1beta1"
      command     = "yc"
      args        = ["k8s", "create-token"]
    }
  }
}
