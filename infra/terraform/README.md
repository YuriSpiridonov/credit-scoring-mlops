# Инфраструктура в Yandex Cloud (Terraform)

Конфигурация создает окружение для сервиса кредитного скоринга:
сеть, кластер Managed Kubernetes, бакеты Object Storage, реестр образов
и стек мониторинга.

## Структура

| Каталог | Назначение |
|---|---|
| `bootstrap/` | Бакет и YDB для remote state. Запускается один раз, state локальный. |
| `modules/vpc` | Сеть, подсети в зонах, NAT-шлюз, группы безопасности. |
| `modules/kubernetes` | Кластер, сервисные аккаунты, ключ KMS, группы узлов CPU и GPU. |
| `modules/storage` | Бакеты для DVC, отчетов и логов, Container Registry. |
| `modules/monitoring` | Helm-релизы Prometheus, Grafana, Loki, Alloy, Pushgateway. |
| `addons.tf` | Ingress NGINX и Istio. |
| `environments/` | Параметры и настройки backend для staging и production. |

## Безопасность

- Узлы не имеют публичных адресов. Выход в интернет идет через NAT-шлюз.
- API кластера и SSH доступны только с адресов из `admin_cidrs`.
- Calico включает объекты NetworkPolicy. Сами политики лежат в `k8s/base`.
- Secret в etcd и объекты в бакетах шифруются ключами KMS.
- У каждого компонента свой сервисный аккаунт с минимальными ролями.
- Секреты передаются через `*.auto.tfvars` или переменные `TF_VAR_*`
  и не попадают в git.

## Порядок развертывания

1. Установите Terraform 1.6 или новее и `yc` CLI. Выполните `yc init`.
2. Создайте хранилище для state:

   ```bash
   cd bootstrap
   terraform init
   terraform apply -var cloud_id=<id> -var folder_id=<id> \
     -var state_bucket_name=credit-scoring-tfstate
   ```

3. Создайте таблицу блокировок в YDB. Terraform-провайдер AWS не
   работает с YDB, поэтому используйте AWS CLI:

   ```bash
   aws dynamodb create-table --table-name terraform-state-lock \
     --attribute-definitions AttributeName=LockID,AttributeType=S \
     --key-schema AttributeName=LockID,KeyType=HASH \
     --endpoint <lock_endpoint из выхода bootstrap>
   ```

4. Запишите `lock_endpoint` в `environments/<env>.backend.hcl`.
5. Передайте ключи state через переменные окружения:

   ```bash
   export AWS_ACCESS_KEY_ID=$(terraform -chdir=bootstrap output -raw access_key)
   export AWS_SECRET_ACCESS_KEY=$(terraform -chdir=bootstrap output -raw secret_key)
   ```

6. Скопируйте `terraform.tfvars.example` в `secrets.auto.tfvars`
   и заполните значения.
7. Разверните окружение:

   ```bash
   terraform init -backend-config=environments/staging.backend.hcl
   terraform plan -var-file=environments/staging.tfvars
   terraform apply -var-file=environments/staging.tfvars
   ```

8. Получите kubeconfig командой из выхода `kubeconfig_command`.

Для production повторите шаги 7 и 8 с файлами `production.*`.
Каждое окружение хранит state под своим ключом в одном бакете.

## Ограничения

- Конфигурация не проверялась командой `terraform apply` в реальном облаке.
  Версии чартов и провайдера указаны на момент написания.
- Helm-провайдер получает токен через `yc`. Поэтому `yc` должен быть
  установлен там, где запускается Terraform.
- Первый `apply` идет в два шага, если кластера еще нет: Helm-провайдеру
  нужен адрес API. При ошибке выполните сначала
  `terraform apply -target=module.kubernetes`.
