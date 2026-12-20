output "namespace" {
  value = var.namespace
}

output "grafana_service" {
  value = "kube-prometheus-stack-grafana.${var.namespace}.svc"
}

output "loki_push_url" {
  value = "http://loki-gateway.${var.namespace}.svc/loki/api/v1/push"
}
