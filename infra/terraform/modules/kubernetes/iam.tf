# Два сервисных аккаунта по принципу минимальных прав: кластер управляет
# сетью и балансировщиками, узлы только скачивают образы.
resource "yandex_iam_service_account" "cluster" {
  name = "${var.name}-k8s-cluster"
}

resource "yandex_iam_service_account" "nodes" {
  name = "${var.name}-k8s-nodes"
}

locals {
  cluster_roles = [
    "k8s.clusters.agent",
    "vpc.publicAdmin",
    "load-balancer.admin",
    "logging.writer",
  ]
}

resource "yandex_resourcemanager_folder_iam_member" "cluster" {
  for_each  = toset(local.cluster_roles)
  folder_id = var.folder_id
  role      = each.value
  member    = "serviceAccount:${yandex_iam_service_account.cluster.id}"
}

resource "yandex_resourcemanager_folder_iam_member" "nodes_puller" {
  folder_id = var.folder_id
  role      = "container-registry.images.puller"
  member    = "serviceAccount:${yandex_iam_service_account.nodes.id}"
}

# Ключ KMS шифрует объекты Secret в etcd.
resource "yandex_kms_symmetric_key" "secrets" {
  name              = "${var.name}-k8s-secrets"
  default_algorithm = "AES_256"
  rotation_period   = "8760h"
}

resource "yandex_kms_symmetric_key_iam_binding" "secrets" {
  symmetric_key_id = yandex_kms_symmetric_key.secrets.id
  role             = "kms.keys.encrypterDecrypter"
  members          = ["serviceAccount:${yandex_iam_service_account.cluster.id}"]
}
