locals {
  subnet_by_zone = zipmap(var.zones, var.subnet_ids)
}

# Группа с автомасштабированием может жить только в одной зоне,
# поэтому создаем по одной CPU-группе на каждую зону.
resource "yandex_kubernetes_node_group" "cpu" {
  for_each   = local.subnet_by_zone
  cluster_id = yandex_kubernetes_cluster.this.id
  name       = "${var.name}-cpu-${each.key}"
  version    = var.k8s_version

  node_labels = {
    workload = "cpu"
  }

  instance_template {
    platform_id = var.cpu_node_group.platform_id

    resources {
      cores  = var.cpu_node_group.cores
      memory = var.cpu_node_group.memory
    }

    boot_disk {
      type = "network-ssd"
      size = var.cpu_node_group.disk_size
    }

    network_interface {
      nat                = false
      subnet_ids         = [each.value]
      security_group_ids = var.node_security_group_ids
    }

    scheduling_policy {
      preemptible = var.cpu_node_group.preemptible
    }

    container_runtime {
      type = "containerd"
    }
  }

  scale_policy {
    auto_scale {
      min     = ceil(var.cpu_node_group.min_size / length(var.zones))
      max     = ceil(var.cpu_node_group.max_size / length(var.zones))
      initial = ceil(var.cpu_node_group.min_size / length(var.zones))
    }
  }

  allocation_policy {
    location {
      zone = each.key
    }
  }

  # Новый узел поднимается раньше, чем старый уходит на обновление.
  deploy_policy {
    max_expansion   = 1
    max_unavailable = 0
  }

  maintenance_policy {
    auto_upgrade = true
    auto_repair  = true
    maintenance_window {
      day        = "sunday"
      start_time = "03:00"
      duration   = "3h"
    }
  }
}

# GPU-группа нужна для бенчмарка и для тяжелых моделей в будущем.
# Минимум 0 узлов: группа не стоит денег, пока в ней нет подов.
# Taint не пускает на дорогие узлы поды, которым GPU не нужен.
resource "yandex_kubernetes_node_group" "gpu" {
  count      = var.gpu_node_group.enabled ? 1 : 0
  cluster_id = yandex_kubernetes_cluster.this.id
  name       = "${var.name}-gpu"
  version    = var.k8s_version

  node_labels = {
    workload = "gpu"
  }

  node_taints = ["nvidia.com/gpu=true:NoSchedule"]

  instance_template {
    platform_id = var.gpu_node_group.platform_id

    resources {
      cores  = var.gpu_node_group.cores
      memory = var.gpu_node_group.memory
      gpus   = var.gpu_node_group.gpus
    }

    boot_disk {
      type = "network-ssd"
      size = var.gpu_node_group.disk_size
    }

    network_interface {
      nat                = false
      subnet_ids         = [var.subnet_ids[0]]
      security_group_ids = var.node_security_group_ids
    }

    # Yandex Cloud сам ставит драйверы NVIDIA и CUDA на узлы.
    gpu_settings {
      gpu_environment = "runc_drivers_cuda"
    }

    container_runtime {
      type = "containerd"
    }
  }

  scale_policy {
    auto_scale {
      min     = 0
      max     = var.gpu_node_group.max_size
      initial = 0
    }
  }

  allocation_policy {
    location {
      zone = var.zones[0]
    }
  }
}
