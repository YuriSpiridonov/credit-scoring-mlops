environment     = "production"
regional_master = true
zones           = ["ru-central1-a", "ru-central1-b", "ru-central1-d"]
subnet_cidrs    = ["10.20.0.0/24", "10.21.0.0/24", "10.22.0.0/24"]
buckets_prefix  = "credit-scoring"

# Конфигурация выбрана по результатам бенчмарка (reports/benchmark.md):
# узкое место - препроцессинг на CPU, поэтому выгоднее больше
# небольших подов на узлах с 4 vCPU, а не GPU.
cpu_node_group = {
  platform_id = "standard-v3"
  cores       = 4
  memory      = 8
  disk_size   = 64
  min_size    = 3
  max_size    = 9
  preemptible = false
}

# GPU-группа создается с нулем узлов и нужна только для бенчмарка.
gpu_node_group = {
  enabled     = true
  platform_id = "standard-v3-t4"
  cores       = 4
  memory      = 16
  gpus        = 1
  disk_size   = 64
  max_size    = 1
}
