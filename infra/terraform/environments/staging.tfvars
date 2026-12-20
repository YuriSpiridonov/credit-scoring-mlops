environment     = "staging"
regional_master = false
zones           = ["ru-central1-a"]
subnet_cidrs    = ["10.10.0.0/24"]
buckets_prefix  = "credit-scoring"

# Staging работает на прерываемых ВМ: они дешевле в несколько раз,
# а короткие простои для тестового окружения допустимы.
cpu_node_group = {
  platform_id = "standard-v3"
  cores       = 2
  memory      = 4
  disk_size   = 64
  min_size    = 1
  max_size    = 3
  preemptible = true
}

gpu_node_group = {
  enabled     = false
  platform_id = "standard-v3-t4"
  cores       = 4
  memory      = 16
  gpus        = 1
  disk_size   = 64
  max_size    = 1
}
