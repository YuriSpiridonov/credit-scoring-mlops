$ErrorActionPreference = "Stop"

# Собрать образ приложения.
docker build --build-arg MODEL_SOURCE=local --tag credit-default-api:demo .

# Запустить контейнер для демонстрации API.
$containerId = docker run --detach --publish 8000:8000 credit-default-api:demo
try {
    # Дождаться готовности документации FastAPI.
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        try {
            Invoke-WebRequest -Uri "http://127.0.0.1:8000/ready" -UseBasicParsing | Out-Null
            break
        } catch {
            if ($attempt -eq 19) {
                throw
            }
            Start-Sleep -Seconds 1
        }
    }

    # Взять одну запись из CSV без целевой переменной и отправить её в API.
    $payload = python -c "import pandas as pd; print(pd.read_csv('UCI_Credit_Card.csv').drop(columns=['default.payment.next.month']).iloc[0].to_json())"
    $result = Invoke-RestMethod `
        -Uri "http://127.0.0.1:8000/predict" `
        -Method Post `
        -ContentType "application/json" `
        -Body $payload
    $result | ConvertTo-Json
} finally {
    # Остановить и удалить временный контейнер после демонстрации.
    docker rm --force $containerId | Out-Null
}
