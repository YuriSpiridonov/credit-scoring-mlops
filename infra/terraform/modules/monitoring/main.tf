# Стек наблюдаемости ставится Helm-чартами в отдельное пространство имен:
#   - kube-prometheus-stack: Prometheus, Alertmanager, Grafana, экспортеры;
#   - Loki: хранение логов в Object Storage;
#   - Alloy: сбор логов подов и отправка в Loki;
#   - Pushgateway: прием метрик дрифта от пакетных задач Evidently.

resource "helm_release" "kube_prometheus_stack" {
  name             = "kube-prometheus-stack"
  repository       = "https://prometheus-community.github.io/helm-charts"
  chart            = "kube-prometheus-stack"
  version          = "65.5.0"
  namespace        = var.namespace
  create_namespace = true
  timeout          = 900

  values = [
    templatefile("${path.module}/values/kube-prometheus-stack.yaml", {
      environment          = var.environment
      prometheus_retention = var.prometheus_retention
      telegram_enabled     = var.telegram_bot_token != ""
      telegram_chat_id     = var.telegram_chat_id
    })
  ]

  set_sensitive {
    name  = "grafana.adminPassword"
    value = var.grafana_admin_password
  }

  # Токен бота не попадает в values-файл и в план Terraform.
  dynamic "set_sensitive" {
    for_each = var.telegram_bot_token != "" ? [1] : []
    content {
      name  = "alertmanager.config.receivers[1].telegram_configs[0].bot_token"
      value = var.telegram_bot_token
    }
  }
}

resource "helm_release" "loki" {
  name       = "loki"
  repository = "https://grafana.github.io/helm-charts"
  chart      = "loki"
  version    = "6.18.0"
  namespace  = var.namespace
  timeout    = 900

  values = [
    templatefile("${path.module}/values/loki.yaml", {
      logs_bucket = var.logs_bucket
    })
  ]

  set_sensitive {
    name  = "loki.storage.s3.accessKeyId"
    value = var.s3_access_key
  }

  set_sensitive {
    name  = "loki.storage.s3.secretAccessKey"
    value = var.s3_secret_key
  }

  depends_on = [helm_release.kube_prometheus_stack]
}

resource "helm_release" "alloy" {
  name       = "alloy"
  repository = "https://grafana.github.io/helm-charts"
  chart      = "alloy"
  version    = "0.9.2"
  namespace  = var.namespace
  values     = [file("${path.module}/values/alloy.yaml")]

  depends_on = [helm_release.loki]
}

resource "helm_release" "pushgateway" {
  name       = "prometheus-pushgateway"
  repository = "https://prometheus-community.github.io/helm-charts"
  chart      = "prometheus-pushgateway"
  version    = "2.15.0"
  namespace  = var.namespace

  values = [<<-EOT
    serviceMonitor:
      enabled: true
      additionalLabels:
        release: kube-prometheus-stack
  EOT
  ]

  depends_on = [helm_release.kube_prometheus_stack]
}
