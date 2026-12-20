# Компоненты кластера, которые нужны приложению: Ingress-контроллер
# и Istio для Canary, Blue-Green, A/B и shadow-развертываний.

resource "helm_release" "ingress_nginx" {
  # Istio ставится раньше: sidecar добавляется при создании пода.
  name             = "ingress-nginx"
  repository       = "https://kubernetes.github.io/ingress-nginx"
  chart            = "ingress-nginx"
  version          = "4.11.3"
  namespace        = "ingress-nginx"
  create_namespace = true

  values = [<<-EOT
    controller:
      replicaCount: 2
      metrics:
        enabled: true
        serviceMonitor:
          enabled: true
          additionalLabels:
            release: kube-prometheus-stack
      service:
        # Сохраняем адрес клиента для логов и ограничений по IP.
        externalTrafficPolicy: Local
      # Sidecar Istio в поде ingress-nginx применяет VirtualService
      # к внешнему трафику. Входящий трафик от балансировщика идет
      # мимо sidecar, перехватывается только исходящий.
      podLabels:
        sidecar.istio.io/inject: "true"
      podAnnotations:
        traffic.sidecar.istio.io/includeInboundPorts: ""
  EOT
  ]

  depends_on = [helm_release.istiod]
}

resource "helm_release" "istio_base" {
  name             = "istio-base"
  repository       = "https://istio-release.storage.googleapis.com/charts"
  chart            = "base"
  version          = "1.24.0"
  namespace        = "istio-system"
  create_namespace = true

  depends_on = [module.kubernetes]
}

resource "helm_release" "istiod" {
  name       = "istiod"
  repository = "https://istio-release.storage.googleapis.com/charts"
  chart      = "istiod"
  version    = "1.24.0"
  namespace  = "istio-system"

  values = [<<-EOT
    meshConfig:
      # Логи доступа Envoy в JSON, чтобы Loki разбирал поля запроса.
      accessLogFile: /dev/stdout
      accessLogEncoding: JSON
  EOT
  ]

  depends_on = [helm_release.istio_base]
}

resource "helm_release" "istio_ingressgateway" {
  name             = "istio-ingressgateway"
  repository       = "https://istio-release.storage.googleapis.com/charts"
  chart            = "gateway"
  version          = "1.24.0"
  namespace        = "istio-ingress"
  create_namespace = true

  depends_on = [helm_release.istiod]
}

# Airflow ставится только в production: staging проверяет сервис,
# а переобучение работает с данными продакшена.
resource "helm_release" "airflow" {
  count            = var.environment == "production" ? 1 : 0
  name             = "airflow"
  repository       = "https://airflow.apache.org"
  chart            = "airflow"
  version          = "1.18.0"
  namespace        = "airflow"
  create_namespace = true
  timeout          = 1200
  values           = [file("${path.module}/values/airflow.yaml")]

  depends_on = [module.kubernetes]
}
