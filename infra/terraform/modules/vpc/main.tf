resource "yandex_vpc_network" "this" {
  name = "${var.name}-network"
}

# NAT-шлюз дает узлам выход в интернет (образы, пакеты) без публичных
# адресов на самих узлах. Так узлы недоступны снаружи напрямую.
resource "yandex_vpc_gateway" "nat" {
  name = "${var.name}-nat"
  shared_egress_gateway {}
}

resource "yandex_vpc_route_table" "nat" {
  name       = "${var.name}-nat-route"
  network_id = yandex_vpc_network.this.id

  static_route {
    destination_prefix = "0.0.0.0/0"
    gateway_id         = yandex_vpc_gateway.nat.id
  }
}

resource "yandex_vpc_subnet" "this" {
  count          = length(var.zones)
  name           = "${var.name}-${var.zones[count.index]}"
  zone           = var.zones[count.index]
  network_id     = yandex_vpc_network.this.id
  v4_cidr_blocks = [var.subnet_cidrs[count.index]]
  route_table_id = yandex_vpc_route_table.nat.id
}

# Группа безопасности для служебного трафика кластера. Правила взяты
# из документации Managed Service for Kubernetes.
resource "yandex_vpc_security_group" "cluster" {
  name       = "${var.name}-k8s-cluster"
  network_id = yandex_vpc_network.this.id

  ingress {
    description       = "Проверки здоровья от сетевого балансировщика"
    protocol          = "TCP"
    predefined_target = "loadbalancer_healthchecks"
    from_port         = 0
    to_port           = 65535
  }

  ingress {
    description       = "Трафик между мастером и узлами внутри группы"
    protocol          = "ANY"
    predefined_target = "self_security_group"
    from_port         = 0
    to_port           = 65535
  }

  ingress {
    description    = "Трафик между подами и сервисами"
    protocol       = "ANY"
    v4_cidr_blocks = [var.pod_cidr, var.service_cidr]
    from_port      = 0
    to_port        = 65535
  }

  ingress {
    description    = "ICMP из внутренних подсетей для диагностики"
    protocol       = "ICMP"
    v4_cidr_blocks = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
  }

  egress {
    description    = "Исходящий трафик"
    protocol       = "ANY"
    v4_cidr_blocks = ["0.0.0.0/0"]
    from_port      = 0
    to_port        = 65535
  }
}

# Доступ к API Kubernetes только с адресов администраторов и CI.
resource "yandex_vpc_security_group" "master" {
  name       = "${var.name}-k8s-master"
  network_id = yandex_vpc_network.this.id

  ingress {
    description    = "API Kubernetes"
    protocol       = "TCP"
    v4_cidr_blocks = var.admin_cidrs
    port           = 443
  }

  ingress {
    description    = "API Kubernetes, второй порт"
    protocol       = "TCP"
    v4_cidr_blocks = var.admin_cidrs
    port           = 6443
  }
}

resource "yandex_vpc_security_group" "nodes" {
  name       = "${var.name}-k8s-nodes"
  network_id = yandex_vpc_network.this.id

  ingress {
    description    = "NodePort для входящего трафика через балансировщик"
    protocol       = "TCP"
    v4_cidr_blocks = ["0.0.0.0/0"]
    from_port      = 30000
    to_port        = 32767
  }

  ingress {
    description    = "SSH только для администраторов"
    protocol       = "TCP"
    v4_cidr_blocks = var.admin_cidrs
    port           = 22
  }
}
