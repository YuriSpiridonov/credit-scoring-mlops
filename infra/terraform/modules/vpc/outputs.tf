output "network_id" {
  value = yandex_vpc_network.this.id
}

output "subnet_ids" {
  value = yandex_vpc_subnet.this[*].id
}

output "zones" {
  value = yandex_vpc_subnet.this[*].zone
}

output "cluster_security_group_id" {
  value = yandex_vpc_security_group.cluster.id
}

output "master_security_group_id" {
  value = yandex_vpc_security_group.master.id
}

output "nodes_security_group_id" {
  value = yandex_vpc_security_group.nodes.id
}
