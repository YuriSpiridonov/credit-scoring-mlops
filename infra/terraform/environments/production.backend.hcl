bucket = "credit-scoring-tfstate"
key    = "production/terraform.tfstate"

# Блокировка state через YDB (DynamoDB API). Адрес берется из выхода
# lock_endpoint каталога bootstrap.
dynamodb_endpoint = "https://docapi.serverless.yandexcloud.net/ru-central1/CHANGE_ME/CHANGE_ME"
dynamodb_table    = "terraform-state-lock"
