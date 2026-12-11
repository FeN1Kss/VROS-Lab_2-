# ЛР2. Метрики сервісу і межа масштабованості 

# ЗК-61МП Чувіков Максим Варіант 26

Сервіс `/telemed-sessions` з ЛР1, доповнений метриками Prometheus (`/metrics`), `/livez`, заголовком `X-Pod` і коректною зупинкою. До стенда додано Prometheus. Повний опис вимірювань і розрахунків у [звіті](report/Звіт_ЛР2_ЗК-61МП_Чувіков_Максим.md).

## Запуск

```
cp .env.example .env
docker compose -f docker/docker-compose.yml --env-file .env up -d --build
```

Сервіс на `http://localhost:8080` (`LB_PORT`), Prometheus на `http://localhost:9090` (`PROM_PORT`). Розмір пулу задає `DB_POOL_SIZE`.

Кілька екземплярів і перезапуск балансувальника:

```
docker compose -f docker/docker-compose.yml --env-file .env up -d --scale web=4
docker compose -f docker/docker-compose.yml --env-file .env restart lb
```

## Вимірювання

Скрипти запускаються з віртуального оточення `.venv` (залежності з `requirements.txt`, а також `matplotlib`, `psutil`). У Git Bash перед запуском задати `MSYS_NO_PATHCONV=1`.

```
python loadtest/seed.py
python loadtest/stepload.py --path /noop --out loadtest/results/noop_4p
python loadtest/series.py --instances 4 --tag n4_r1 --limit 6399.5
python loadtest/graceful.py
python loadtest/pool_check.py
python loadtest/analyze.py
```

Сирі результати лежать у `loadtest/results/`, діаграми в `report/img/`.
