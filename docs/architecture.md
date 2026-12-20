# Архитектура системы кредитного скоринга

## 1. Назначение

Система оценивает вероятность дефолта клиента кредитной карты по его
анкете и истории платежей. Ответ API используют системы банка при
решении о выдаче или изменении лимита.

Требования, из которых исходит архитектура:

| Требование | Как выполнено |
|---|---|
| Отказоустойчивость | 3+ пода в трех зонах, региональный мастер, PDB, outlier detection в Istio |
| Масштабирование | HPA по CPU, автомасштабирование групп узлов, кэш Redis |
| Безопасная выкатка | Canary, blue-green, shadow через Istio, автоматический откат |
| Воспроизводимость | DVC связывает версию кода, данных и модели через `dvc.lock` |
| Наблюдаемость | Метрики Prometheus, логи Loki, алерты, runbook |
| Контроль качества модели | Evidently, champion/challenger-проверки, A/B-анализ |

## 2. Общая схема

```mermaid
flowchart LR
    subgraph Clients[Клиенты]
        U[Сотрудник банка<br/>браузер]
        S[Системы банка<br/>B2B API]
    end

    subgraph YC[Yandex Cloud]
        subgraph K8S[Managed Kubernetes]
            ING[Ingress NGINX<br/>+ sidecar Istio]
            GW[Istio Gateway]
            FE[credit-frontend<br/>nginx]
            API[credit-api stable<br/>FastAPI + ONNX]
            CAN[credit-api canary]
            R[(Redis)]
            subgraph MON[monitoring]
                P[Prometheus]
                G[Grafana]
                L[Loki]
                A[Alloy]
                AM[Alertmanager]
                PG[Pushgateway]
            end
            subgraph PIPE[airflow + credit-pipeline]
                AF[Airflow]
                POD[Поды задач<br/>образ credit-train]
            end
        end
        OS[(Object Storage<br/>DVC, отчеты, логи)]
        CR[(Container Registry)]
    end

    GH[GitHub Actions]

    U --> ING --> FE
    ING --> API
    S --> GW --> API
    API -. canary/A/B/shadow .-> CAN
    API --> R
    P --> API
    A --> L --> OS
    P --> AM
    L --> AM
    AF --> POD --> OS
    POD --> PG --> P
    POD -. repository_dispatch .-> GH
    GH --> CR
    GH --> K8S
```

## 3. Компоненты

### 3.1. Модель

- MLP на PyTorch: 31 -> 128 -> 64 -> 1, BatchNorm, Dropout 0.2.
  ROC-AUC 0.774 против 0.743 у логистической регрессии прошлого курса.
- Продакшен-формат: ONNX fp32. Сравнение с int8 и pruned-версиями
  и выбор описаны в `reports/benchmark.md`.
- Препроцессор sklearn (масштабирование, one-hot) хранится отдельно
  в `preprocessor.joblib`. Версии sklearn и pandas зафиксированы.

### 3.2. API (`src/api`)

| Путь | Назначение |
|---|---|
| `POST /predict` | Оценка одной заявки |
| `POST /predict/batch` | Пакет до 1000 заявок |
| `GET /health` | Liveness-проба |
| `GET /ready` | Readiness-проба: модель загружена |
| `GET /model-info` | Версия и порог модели |
| `GET /metrics` | Метрики Prometheus |

Модель загружается один раз при старте. Вход проверяет Pydantic
с теми же правилами, что Pandera при обучении. Каждый ответ содержит
заголовки `x-model-version` и `x-request-id`. Логи пишутся в JSON.

### 3.3. Инфраструктура (`infra/terraform`)

| Модуль | Ресурсы |
|---|---|
| vpc | Сеть, подсети в 3 зонах, NAT-шлюз, 3 группы безопасности |
| kubernetes | Кластер (Calico, KMS), сервисные аккаунты, группы узлов CPU и GPU |
| storage | Бакеты dvc, reports, logs (KMS, lifecycle), Container Registry |
| monitoring | kube-prometheus-stack, Loki, Alloy, Pushgateway |
| addons.tf | ingress-nginx, Istio, Airflow |

Remote state хранится в бакете с версионированием, блокировка через YDB.
Staging и production используют одну конфигурацию с разными `tfvars`
и разными ключами state.

### 3.4. Kubernetes (`k8s`)

- `base` - Deployment, Service, HPA, PDB, Ingress, NetworkPolicy,
  ServiceMonitor, Redis, frontend.
- `istio` - компонент Kustomize: canary-Deployment, DestinationRule,
  VirtualService, Gateway, PeerAuthentication.
- `overlays/staging`, `overlays/production` - размер, хосты, образы.
- `monitoring` - дашборды и правила алертов.
- `pipeline` - пространство имен и права для задач Airflow.

### 3.5. Стратегии выкатки

Все стратегии используют два Deployment (`track: stable` и
`track: canary`) и меняют только VirtualService:

| Стратегия | Трафик в canary | Когда использовать |
|---|---|---|
| canary | 10% -> 25% -> 50% -> promote | Обычная выкатка (по умолчанию) |
| blue-green | 0% -> smoke-тест по заголовку -> 100% | Нужен мгновенный откат |
| shadow | копия 100%, ответы отбрасываются | Проверка новой модели без влияния на клиентов |
| A/B | фиксированная доля, например 50% | Сравнение моделей по бизнес-метрикам |

На каждом шаге `scripts/deploy/rollout.py` читает из Prometheus долю
ошибок и p95 задержки canary и сравнивает их со stable. При нарушении
порога весь трафик возвращается в stable автоматически.

Seldon Core не используется. Его функции (A/B, shadow, canary)
закрывает Istio, который уже нужен для mTLS и маршрутизации. Кроме того,
Seldon Core v2 распространяется по лицензии BSL, а не Apache 2.0.

## 4. Потоки данных

### 4.1. Онлайн-запрос

1. Клиент отправляет заявку на `https://credit.example.com/api/predict`.
2. Ingress NGINX передает запрос sidecar Istio, тот выбирает stable
   или canary по весам VirtualService.
3. API проверяет кэш Redis, затем схему заявки.
4. Признаки, препроцессор и ONNX-сеть дают вероятность.
5. API обновляет метрики и пишет строку лога в JSON.

### 4.2. CI/CD

```mermaid
flowchart LR
    PR[Pull request] --> T[test<br/>pytest, lint,<br/>kubeconform,<br/>terraform validate]
    PR --> D[dags<br/>импорт DAG]
    PR --> SEC[security<br/>bandit, pip-audit,<br/>gitleaks, Trivy IaC]
    T --> B[build<br/>3 образа + Trivy]
    D --> B
    SEC --> B
    B --> ST[deploy-staging<br/>apply + smoke]
    ST --> APR{Ручное<br/>подтверждение}
    APR --> PRD[deploy-production<br/>canary/blue-green/...]
    PRD --> M[monitor<br/>10 минут,<br/>rollout undo]
```

- Push в `main` выкатывает staging.
- Тег `v*` или ручной запуск выкатывает production после
  подтверждения в окружении GitHub `production`.

### 4.3. Переобучение

```mermaid
flowchart TB
    D1[credit_drift_monitoring<br/>ежедневно] -->|дрифт| R
    D2[credit_new_data<br/>ежечасно] -->|5000+ новых строк| R
    W[Расписание<br/>раз в неделю] --> R
    R[credit_retraining: train<br/>dvc add, dvc repro, dvc push] --> C{6 проверок<br/>champion/challenger}
    C -->|не прошел| X[Стоп, модель не меняется]
    C -->|прошел| P[publish<br/>MLflow alias challenger]
    P --> GH[Pull request с dvc.lock]
    GH --> CI[CI/CD: canary-выкатка]
```

Переобученная модель не попадает в продакшен напрямую. Она проходит
ревью pull request и обычный путь CI/CD с canary-выкаткой. Так у
каждой версии модели есть коммит, ревьюер и возможность отката.

## 5. Управление версиями

| Что | Где хранится | Как связано |
|---|---|---|
| Код | git | коммит |
| Данные (исходные и новые партии) | DVC: `UCI_Credit_Card.csv`, `data/incoming.dvc` | хеши в `dvc.lock` |
| Модель и препроцессор | Кэш DVC в Object Storage | хеши в `dvc.lock` |
| Образ API | Container Registry | тег = SHA коммита, модель внутри по `dvc.lock` |
| Эксперименты | MLflow | run_id, метрики, alias champion/challenger |
| Выкатка в кластере | метка `version` пода | значение тега git |

Чтобы восстановить любую версию модели, достаточно коммита:
`git checkout <commit> && dvc pull`.

## 6. Мониторинг

| Уровень | Источник | Примеры метрик и алертов |
|---|---|---|
| Инфраструктура | node-exporter, kube-state-metrics | CPU узлов, рестарты, HPA |
| Сервис | `/metrics` API, Envoy, Ingress | RPS, 5xx, p95, ошибки 422 |
| Модель онлайн | `/metrics` API | доля прогнозов дефолта по версиям, распределение вероятностей |
| Модель пакетно | Evidently -> Pushgateway | дрифт признаков, PSI, ROC-AUC на размеченных данных |
| Логи | Alloy -> Loki | ошибки, медленные запросы, 5xx Ingress |

Действия по каждому алерту описаны в `docs/runbook.md`.

## 7. Безопасность

- Узлы без публичных IP, доступ к API кластера только из `admin_cidrs`.
- NetworkPolicy по принципу "запрещено все, что не разрешено".
- mTLS между подами (Istio, STRICT).
- Контейнеры без root, read-only файловая система, без capabilities.
- Secret в etcd и бакеты шифруются ключами KMS.
- Ключи S3 при сборке передаются как build secrets и не остаются в слоях.
- CI проверяет код (bandit), зависимости (pip-audit), историю на секреты
  (gitleaks), IaC и образы (Trivy). Образ с критической уязвимостью,
  для которой есть исправление, не попадает в реестр.

## 8. Ограничения и что можно улучшить

- Конфигурации Terraform, Kubernetes и Airflow не разворачивались
  в реальном облаке. Синтаксис проверен локально, `terraform validate`,
  `kubeconform` и импорт DAG выполняются в CI.
- Географическая репликация не сделана. В Yandex Cloud для этой
  задачи доступен один регион `ru-central1`. Отказоустойчивость
  обеспечена тремя зонами доступности внутри региона.
- CI применяет манифесты командой `kubectl apply`. GitOps-подход
  (Argo CD) убрал бы доступ CI к кластеру, это следующий шаг.
- Препроцессинг на pandas остается узким местом (около 8 мс на заявку).
  Перенос признаков в ONNX-граф (skl2onnx) ускорил бы API в разы.
