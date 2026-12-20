# Модель кредитного дефолта

Проект предсказывает вероятность дефолта по данным клиентов кредитной карты.

## Запуск

```powershell
python -m pip install -r requirements.txt
python -m src.data.prepare
python -m src.models.train
pytest -q
uvicorn src.api.app:app --reload
```

Для обучения создаются модель `models/credit_default.joblib` и ROC-график.
MLflow сохраняет параметры, четыре метрики, график и модель.

## Исследование данных

Краткий воспроизводимый EDA-отчёт запускается командой:

```powershell
python -m src.data.eda --input UCI_Credit_Card.csv
```

Отчёт показывает размер набора, число пропусков, баланс целевого класса
и основные статистики денежных и возрастных признаков.

## Структура

- `src/data` - загрузка и Pandera-проверка CSV.
- `src/features.py` - агрегаты платежей и возрастные группы.
- `src/models` - sklearn Pipeline, GridSearchCV и MLflow.
- `src/api` - endpoint `POST /predict`.
- `src/monitoring` - расчёт PSI.
- `tests` - тесты правил данных и признаков.
- `dvc.yaml` - стадии `prepare` и `train`.

## API

Endpoint принимает все поля одной строки исходного CSV. Он возвращает:

```json
{"prediction": 0, "probability": 0.23}
```

## DVC и CI

Команда `dvc repro` выполняет подготовку и обучение.
GitHub Actions устанавливает зависимости, проверяет данные, запускает тесты,
flake8 и black. Валидация данных выполняется на шаге `prepare`.

После `dvc repro` DVC обновляет `dvc.lock`, обработанный набор данных,
модель и `metrics.json`. Исходный CSV хранится в репозитории.

## MLflow

Для просмотра экспериментов запустите:

```powershell
mlflow ui
```

В эксперименте `credit-default` записываются ROC-AUC, Precision, Recall,
F1, параметр `C`, график ROC-кривой и обученная модель.

Проведено пять конфигураций LogisticRegression с `C` от 0.01 до 100.
Лучшая конфигурация использовала `C=100` и показала ROC-AUC 0.7427,
Precision 0.4688, Recall 0.5659 и F1 0.5128.

## Docker

```powershell
docker build --tag credit-default-api .
docker run --rm -p 8000:8000 credit-default-api
```

После запуска API доступен по адресу `http://localhost:8000/docs`.

Для автоматической локальной демонстрации сборки, запуска и запроса:

```powershell
.\scripts\demo.ps1
```

## Мониторинг

Сначала запустите API локально, затем выполните:

```powershell
python -m src.monitoring.check_drift `
  --input UCI_Credit_Card.csv `
  --model models/credit_default.joblib `
  --base-url http://127.0.0.1:8000 `
  --sample-size 100
```

Скрипт отправляет новые записи в `/predict`, сравнивает вероятности API
с вероятностями локальной модели и выводит значение PSI.
