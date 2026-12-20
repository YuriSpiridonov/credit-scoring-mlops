resource "yandex_logging_group" "master" {
  name             = "${var.name}-k8s-master"
  retention_period = "72h"
}

resource "yandex_kubernetes_cluster" "this" {
  name                    = "${var.name}-k8s"
  network_id              = var.network_id
  service_account_id      = yandex_iam_service_account.cluster.id
  node_service_account_id = yandex_iam_service_account.nodes.id
  release_channel         = "STABLE"
  cluster_ipv4_range      = var.pod_cidr
  service_ipv4_range      = var.service_cidr

  # Calico включает поддержку объектов NetworkPolicy внутри кластера.
  network_policy_provider = "CALICO"

  kms_provider {
    key_id = yandex_kms_symmetric_key.secrets.id
  }

  master {
    version            = var.k8s_version
    public_ip          = true
    security_group_ids = var.master_security_group_ids

    dynamic "zonal" {
      for_each = var.regional_master ? [] : [1]
      content {
        zone      = var.zones[0]
        subnet_id = var.subnet_ids[0]
      }
    }

    dynamic "regional" {
      for_each = var.regional_master ? [1] : []
      content {
        region = "ru-central1"
        dynamic "location" {
          for_each = zipmap(var.zones, var.subnet_ids)
          content {
            zone      = location.key
            subnet_id = location.value
          }
        }
      }
    }

    maintenance_policy {
      auto_upgrade = true
      maintenance_window {
        day        = "sunday"
        start_time = "02:00"
        duration   = "3h"
      }
    }

    master_logging {
      enabled                    = true
      log_group_id               = yandex_logging_group.master.id
      kube_apiserver_enabled     = true
      cluster_autoscaler_enabled = true
      events_enabled             = true
      audit_enabled              = true
    }
  }

  depends_on = [
    yandex_resourcemanager_folder_iam_member.cluster,
    yandex_resourcemanager_folder_iam_member.nodes_puller,
    yandex_kms_symmetric_key_iam_binding.secrets,
  ]
}
