# Промышленное развертывание кредитной скоринговой системы с полным MLOps-циклом

Итоговый проект по дисциплине "Автоматизация процессов доставки и
развертывания моделей машинного обучения".

Проект продолжает работу прошлого курса
([credit-default-automation](https://github.com/YuriSpiridonov/credit-default-automation)):
там были подготовка данных, логистическая регрессия, API, DVC и CI.
Здесь модель доведена до промышленного развертывания в Yandex Cloud.

## Цель

Построить систему оценки вероятности дефолта, которая:

- работает с низкой задержкой и масштабируется под нагрузку;
- выкатывает новые версии модели без простоя и откатывает их
  при проблемах;
- следит за сервисом, данными и качеством модели;
- сама переобучает модель при дрифте и при накоплении новых данных.

## Данные

Набор [Default of Credit Card Clients](https://archive.ics.uci.edu/dataset/350)
(UCI): 30 000 клиентов банка на Тайване, 23 признака (лимит, пол,
образование, возраст, история задержек, суммы счетов и платежей за
6 месяцев), целевая переменная - дефолт в следующем месяце (22% клиентов).

## Подход

| Этап | Что сделано | Где |
|---|---|---|
| 1. Модель | MLP на PyTorch, экспорт в ONNX, проверка конвертации, int8-квантизация, структурный pruning, бенчмарк CPU/GPU, нагрузочный тест API | `src/models`, `src/benchmark`, `reports/benchmark.md` |
| 2. Инфраструктура | Terraform для Yandex Cloud: модули vpc, kubernetes, storage, monitoring; remote state в Object Storage; группы узлов CPU и GPU; группы безопасности и Calico | `infra/terraform` |
| 3. Контейнеры и K8s | Многостадийные образы API, frontend и пайплайна; DVC в образе; Kustomize: rolling update, ConfigMap, Secret, Service, Ingress, HPA, NetworkPolicy | `Dockerfile`, `frontend`, `docker`, `k8s` |
| 4. CI/CD | test -> security -> build -> deploy -> monitor; bandit, pip-audit, gitleaks, Trivy; staging и production; canary, blue-green, shadow, A/B через Istio; автоматический откат | `.github/workflows`, `scripts/deploy` |
| 5. Мониторинг | Prometheus, Grafana (3 дашборда), Loki и Alloy, алерты по метрикам и логам, runbook | `k8s/monitoring`, `monitoring`, `docs/runbook.md` |
| 6. Дрифт и версии | Evidently: дрифт данных, PSI прогнозов, падение качества; A/B-анализ моделей; shadow-развертывание | `src/monitoring`, `reports/drift.md`, `reports/ab_test.md` |
| 7. Автоматизация | Airflow: 3 DAG, триггеры по дрифту и по данным, champion/challenger-тесты кандидата; HPA, автомасштабирование узлов, Redis | `airflow/dags`, `src/pipeline`, `reports/retraining.md` |

Архитектура и потоки данных описаны в [docs/architecture.md](docs/architecture.md).

## Результаты

### Модель

| Модель | ROC-AUC | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| Логистическая регрессия (прошлый курс) | 0.743 | 0.469 | 0.566 | 0.513 |
| MLP, ONNX fp32 (этот проект) | 0.774 | 0.464 | 0.604 | 0.524 |

Сеть лучше регрессии на 0.031 ROC-AUC, 95% bootstrap-интервал
[0.023; 0.040] (`reports/ab_test.md`).

### Производительность

Подробно: [reports/benchmark.md](reports/benchmark.md).

- ONNX Runtime быстрее PyTorch в 2.7-6.9 раза. Максимальное
  расхождение выходов 1.2e-7.
- int8 уменьшает модель в 2.8 раза без потери качества, но не ускоряет
  такую маленькую сеть. Pruning ускоряет большие батчи в 2 раза, но
  снижает ROC-AUC на 0.009. В продакшене модель fp32.
- Сама сеть занимает 0.1% времени запроса. Узким местом была проверка
  входа через Pandera (20 мс из 28 мс). Замена на Pydantic подняла
  пропускную способность с 31 до 88 запросов в секунду на ядро.
- Рекомендуемая конфигурация: под с 1 vCPU и 768 МБ, HPA от 3 до 10
  подов, узлы по 4 vCPU. GPU не дает выигрыша для онлайн-API.

### Дрифт и переобучение

Подробно: [reports/drift.md](reports/drift.md), [reports/retraining.md](reports/retraining.md).

- На партии без изменений ложных срабатываний нет.
- Кризисный сценарий найден по PSI прогнозов (0.56), concept drift -
  по падению ROC-AUC до 0.649.
- Полный цикл переобучения проверен локально: модель, дообученная на
  данных кризиса, лучше текущей на 0.014 ROC-AUC на новых клиентах
  и проходит все 6 автоматических проверок.

## Структура проекта

```
.github/workflows/    CI/CD и workflow обновления модели
airflow/dags/         DAG мониторинга дрифта, новых данных и переобучения
docker/               образ пайплайна (credit-train)
docs/                 архитектура и runbook
frontend/             веб-интерфейс (nginx)
infra/terraform/      инфраструктура Yandex Cloud
k8s/                  манифесты Kustomize: base, istio, overlays, monitoring, pipeline
monitoring/           генератор дашбордов, локальный стек мониторинга
reports/              отчеты: бенчмарк, дрифт, A/B, переобучение
scripts/deploy/       выкатка через Istio и smoke-тест
src/api/              FastAPI-сервис
src/benchmark/        бенчмарк модели и нагрузочный тест API
src/data/             загрузка, проверка и подготовка данных
src/models/           обучение, ONNX, квантизация, pruning, инференс
src/monitoring/       Evidently, PSI, A/B-анализ, генерация партий
src/pipeline/         шаги пайплайна переобучения
tests/                тесты (pytest)
Dockerfile            образ API
dvc.yaml              пайплайн DVC: prepare -> train -> train_nn -> convert_onnx -> optimize
```

## Инструкции

### Локальный запуск

Нужен Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -r requirements.txt

dvc repro                           # подготовка, обучение, ONNX, оптимизация
pytest                              # 28 тестов, тест DAG пропускается без Airflow
uvicorn src.api.app:app --port 8000
```

Документация API: http://localhost:8000/docs. Пример запроса:

```bash
python -m scripts.deploy.smoke_test --base-url http://localhost:8000
```

### Docker Compose

```bash
docker compose up --build                         # API, frontend, Redis
docker compose --profile monitoring up --build    # плюс Prometheus, Grafana, Loki
```

| Сервис | Адрес |
|---|---|
| Интерфейс | http://localhost:8080 |
| API | http://localhost:8000/docs |
| Grafana | http://localhost:3000 (admin / admin) |
| Prometheus | http://localhost:9090 |

### Отчеты и эксперименты

```bash
python -m src.models.onnx_conversion                  # проверка ONNX и скорость
python -m src.models.optimize                         # квантизация и pruning
python -m src.benchmark.benchmark --host local-cpu    # бенчмарк модели
python -m src.benchmark.load_test --name api-local    # нагрузочный тест (API запущен)
python -m src.monitoring.simulate_batch --scenario crisis
python -m src.monitoring.evidently_drift --current data/current/batch_crisis.csv
python -m src.monitoring.ab_test                      # регрессия против сети
python monitoring/grafana/build_dashboards.py         # пересобрать дашборды
```

Сценарии партий: `none`, `limits`, `crisis`, `concept`. HTML-отчет
Evidently сохраняется в `reports/drift/`.

Проверка пайплайна переобучения без облака:

```bash
python -m src.pipeline.retrain check-drift --storage ./pipeline-storage --local
python -m src.pipeline.retrain train --storage ./pipeline-storage --local
```

Команда `train` меняет `dvc.lock` и модели, поэтому запускайте ее
в копии репозитория. Порядок прогона описан в `reports/retraining.md`.

### Развертывание в облаке

1. Создайте инфраструктуру по инструкции
   [infra/terraform/README.md](infra/terraform/README.md).
2. Задайте в `.dvc/config` имя бакета DVC из выхода Terraform
   и отправьте данные и модели: `dvc push`.
3. Замените `REGISTRY_ID` в `k8s/overlays/*/kustomization.yaml`
   и хосты `credit.example.com` на свои.
4. Настройте секреты GitHub (Settings -> Secrets and variables -> Actions):

   | Имя | Тип | Значение |
   |---|---|---|
   | `YC_SA_KEY_JSON` | secret | JSON-ключ сервисного аккаунта для CI |
   | `YC_REGISTRY_ID` | secret | ID реестра из выхода `registry_id` |
   | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | secret | ключ S3 из выхода `storage_access_key` |
   | `REDIS_PASSWORD` | secret окружения | пароль Redis, отдельный для staging и production |
   | `K8S_CLUSTER_NAME` | variable окружения | `credit-staging-k8s` или `credit-production-k8s` |
   | `PIPELINE_BUCKET` | variable | бакет reports для пайплайна переобучения |

5. В окружении `production` включите обязательное подтверждение
   (Required reviewers).
6. Подготовьте пространство имен пайплайна:
   `cp k8s/pipeline/secrets.env.example k8s/pipeline/secrets.env`,
   заполните его и выполните `kubectl apply -k k8s/pipeline`.
   В Airflow задайте переменные `credit_train_image` и
   `credit_pipeline_storage`.
7. Push в `main` выкатывает staging. Production выкатывается тегом:
   `git tag v1.0.0 && git push origin v1.0.0`. Другую стратегию
   можно выбрать при ручном запуске workflow CI/CD.

Ручное управление выкаткой:

```bash
kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090:9090 &
python -m scripts.deploy.rollout canary --namespace credit-production \
  --image cr.yandex/<registry>/credit-api:<tag> --version v1.1.0
python -m scripts.deploy.rollout ab --namespace credit-production \
  --image cr.yandex/<registry>/credit-api:<tag> --version v1.1.0 --ab-percent 50
python -m scripts.deploy.rollout rollback --namespace credit-production
```

## Ограничения

- Облачная часть (Terraform, Kubernetes, Istio, Airflow, CI/CD-выкатка)
  написана, но не разворачивалась в реальном облаке. Локально
  проверены синтаксис HCL и YAML. Команды `terraform validate`,
  `kubeconform` и импорт DAG выполняет CI на GitHub.
- Docker-образы локально не собирались (Docker не установлен на
  машине разработки). Их собирает CI.
- Замеры производительности сделаны на настольном ПК, а не на облачных
  инстансах. GPU-замер не выполнен, для него подготовлен Job
  `k8s/jobs/benchmark-gpu.yaml`.
- Потока реальных заявок нет. Дрифт и переобучение проверены на
  смоделированных партиях.
- Evidently 0.7 не работает с pandas 3, поэтому в проекте pandas 2.3.
- Ссылки на runbook в алертах и адрес репозитория в настройках
  Airflow предполагают репозиторий `YuriSpiridonov/credit-scoring-mlops`.

## Выводы

1. Перевод модели в ONNX дает выигрыш в скорости и снимает
   зависимость API от PyTorch: образ API меньше и проще.
2. Оптимизировать нужно весь путь запроса, а не только модель. Для
   табличной модели узкое место - проверка и подготовка данных.
3. Несколько независимых сигналов дрифта (признаки, прогнозы,
   качество) надежнее одного порога: каждый сценарий в эксперименте
   поймал свой сигнал.
4. Переобученная модель проходит тот же путь, что и код: автоматические
   проверки, pull request, canary-выкатка с откатом. Это дает контроль
   над каждой версией модели в продакшене.
