# Развёртывание сервиса процессинга платежей (docker-compose)

> **Область файла:** сервисы docker-compose, сеть и порты, порядок старта и healthcheck, запуск миграций, кто и когда объявляет топологию RabbitMQ, эксплуатация (остановка, перезапуск, логи), переменные окружения. Что делают сервисы и какая у брокера топология, описано в [architecture.md](architecture.md). Правила ведения документов: [README](../README.md#документация).

Номера на стрелках схемы соответствуют блокам в разделе «Связи». «На хост» значит, что порт опубликован наружу; «внутри сети» значит, что порт доступен только сервисам compose. Блоки сворачиваются по клику на заголовок.

## Схема

```mermaid
flowchart LR
  client["Клиентская система<br/>(вне compose)"]

  subgraph compose["docker-compose"]
    api["api<br/>FastAPI + Outbox Relay<br/>API_PORT, на хост API_HOST_PORT"]
    consumer["consumer<br/>FastStream"]
    pg[("postgres<br/>DB_PORT внутри сети")]
    mq[["rabbitmq<br/>RABBITMQ_PORT внутри сети<br/>UI на хост RABBITMQ_UI_HOST_PORT"]]
  end

  client -->|1| api
  api -->|2| pg
  api -->|3| mq
  mq -->|4| consumer
  consumer -->|5| pg
  consumer -->|6| mq
  consumer -->|7| client
```

## Связи

Что передаётся по каждой связи, описано в связях architecture.md, номера указаны в скобках. Здесь только то, что касается окружения.

<details>
<summary><strong>1. Клиент → api: HTTP на порт API_HOST_PORT</strong></summary>

- **Что:** API платежей (связь 1).
- **Порт:** uvicorn слушает `API_PORT`, на хост публикуется как `API_HOST_PORT` (решение, не из ТЗ, [ADR-0025](adr/0025-configuration-from-env.md)).

</details>

<details>
<summary><strong>2. api → postgres: миграции, платежи, outbox</strong></summary>

- **Что:** при старте миграции (см. «Миграции»), затем работа с таблицами (связи 4, 5).
- **Подключение:** `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, драйвер `asyncpg` (решение, не из ТЗ).

</details>

<details>
<summary><strong>3. api → rabbitmq: объявление топологии и публикация из outbox</strong></summary>

- **Что:** при старте объявление топологии (см. «Топология RabbitMQ»), затем публикация из outbox (связь 6).
- **Подключение:** `RABBITMQ_HOST`, `RABBITMQ_PORT`, `RABBITMQ_VHOST`, `RABBITMQ_USER`, `RABBITMQ_PASSWORD`.

</details>

<details>
<summary><strong>4. rabbitmq → consumer: доставка из payments.new</strong></summary>

- **Что:** доставка сообщений (связь 7).
- **Количество:** один контейнер consumer, одна реплика: по ТЗ consumer один (трактовка ТЗ).

</details>

<details>
<summary><strong>5. consumer → postgres: статус платежа, advisory lock</strong></summary>

- **Что:** блокировка, чтение и запись платежа (связь 8).
- **Подключение:** те же `DB_*`. Consumer миграции не запускает.

</details>

<details>
<summary><strong>6. consumer → rabbitmq: топология, ack, retry, DLQ</strong></summary>

- **Что:** при старте объявление той же топологии, что и у api. Во время работы подтверждения и публикация в retry-очереди и DLQ (связи 7, 13).
- **Подключение:** `RABBITMQ_HOST`, `RABBITMQ_PORT`, `RABBITMQ_VHOST`, `RABBITMQ_USER`, `RABBITMQ_PASSWORD`.

</details>

<details>
<summary><strong>7. consumer → Клиент: webhook</strong></summary>

- **Что:** отправка webhook (связь 11).
- **Сеть:** запрос уходит из контейнера consumer. Адрес `localhost` в `webhook_url` указывает на сам контейнер, а не на хост. Для локальной проверки нужен адрес, доступный из контейнера: приёмник из профиля `demo` (`http://<RECEIVER_SERVICE_HOST>:<RECEIVER_PORT>/webhook`, [ADR-0020](adr/0020-demo-webhook-receiver.md), [ADR-0029](adr/0029-demo-receiver-by-default.md)) или `http://host.docker.internal:<порт>`. Приватные адреса пропускает только `WEBHOOK_ALLOW_PRIVATE_NETWORKS=true`.
- **Таймаут:** `WEBHOOK_TIMEOUT_SECONDS`.

</details>

## Сервисы

<details>
<summary><strong>Сервисы compose: postgres, rabbitmq, api, consumer</strong></summary>

Состав сервисов из ТЗ: postgres, rabbitmq, api, consumer. Пятый сервис `webhook-receiver` запускается только с профилем `demo` ([ADR-0020](adr/0020-demo-webhook-receiver.md)); локально профиль включён переменной `COMPOSE_PROFILES=demo` в `.env` ([ADR-0029](adr/0029-demo-receiver-by-default.md)). Образы и тома это решение, не из ТЗ.

| Сервис | Образ | Команда | Порты на хост | Том |
|---|---|---|---|---|
| `postgres` | `postgres:16` | по умолчанию | нет | `${DATA_DIR}/postgres` |
| `rabbitmq` | `rabbitmq:3.13-management`, плагины `rabbitmq_shovel` и `rabbitmq_shovel_management` для переноса сообщений из DLQ ([ADR-0018](adr/0018-dlq-handling.md)) | по умолчанию | `RABBITMQ_UI_HOST_PORT` (management UI) | `${DATA_DIR}/rabbitmq` |
| `api` | собственный, общий `Dockerfile` на `python:3.12-slim`: в образе только байт-код одним архивом, не root ([ADR-0024](adr/0024-docker-image-without-sources.md)) | `python -m app.api.main`: миграции, затем uvicorn с одним worker | `API_HOST_PORT` | нет |
| `consumer` | тот же образ, что у api | `python -m app.consumer.main` | нет | нет |
| `webhook-receiver` | тот же образ, что у api; только профиль `demo`; стартует после healthy api | `python -m app.demo.webhook_receiver` | демо-страница на `RECEIVER_UI_HOST_BIND:RECEIVER_UI_HOST_PORT` ([ADR-0031](adr/0031-demo-page.md)); внутри сети `http://<RECEIVER_SERVICE_HOST>:<RECEIVER_PORT>/webhook` | нет |
| `tests` | этап `test` того же `Dockerfile`: зависимости с dev-группой, без кода; только профиль `tools` | `make test-*`: `pytest`, `ruff`, `mypy` | нет | репозиторий в `/repo`, только чтение ([ADR-0030](adr/0030-tests-and-load.md)) |
| `formatter` | тот же, что у `tests`; только профиль `tools` | `make test-format-apply`: `ruff format` от текущего пользователя | нет | репозиторий в `/repo` на запись |

- С пустым `COMPOSE_PROFILES` `docker compose up` поднимает 4 сервиса из ТЗ. С `COMPOSE_PROFILES=demo` (так в `.env.example`) ещё и получатель.
- api и consumer собираются из одного образа и отличаются только командой.
- Uvicorn запускается с одним worker, чтобы в api работал один Outbox Relay ([ADR-0003](adr/0003-outbox-relay-in-api.md)).
- Точные команды запуска описаны в code-structure.md, «Точки входа».
- Данные postgres и rabbitmq лежат в папке `DATA_DIR` внутри репозитория, а не в томах Docker. Папку готовит `make app-data`, данные удаляет `make app-clean` через служебный сервис `data-clean` (профиль `tools`) ([ADR-0028](adr/0028-data-inside-repo.md)).

</details>

## Порядок старта

<details>
<summary><strong>Порядок старта: postgres и rabbitmq, затем api, затем consumer</strong></summary>

| Сервис | Ждёт | Healthcheck |
|---|---|---|
| `postgres` | ничего | `pg_isready` |
| `rabbitmq` | ничего | `rabbitmq-diagnostics -q check_port_connectivity`: порт AMQP принимает соединения. `ping` для этого не годится: проходит, пока порт ещё закрыт |
| `api` | `postgres` и `rabbitmq` в состоянии healthy | `python -m app.core.healthcheck ${API_PORT}`: открыт ли порт `API_PORT`; так же у получателя с `RECEIVER_PORT` |
| `consumer` | `postgres`, `rabbitmq` и `api` в состоянии healthy | нет |

- Порядок задаётся через `depends_on` с `condition: service_healthy` (решение, не из ТЗ).
- Healthcheck api проверяет только, что порт `API_PORT` открыт. Uvicorn открывает порт после миграций, поэтому healthy api означает, что схема БД готова. Отдельного эндпоинта для healthcheck нет: по ТЗ `X-API-Key` нужен на всех эндпоинтах, а набор эндпоинтов задан ТЗ (решение, не из ТЗ).
- Consumer ждёт api, потому что сам миграции не запускает и без них не найдёт таблицы.

</details>

## Миграции

<details>
<summary><strong>Миграции: upgrade head при старте api</strong></summary>

- **Что:** Alembic создаёт таблицы и индексы из architecture.md, раздел «Данные».
- **Кто запускает:** контейнер api, функцией `upgrade_to_head()` перед запуском uvicorn ([ADR-0026](adr/0026-migrations-from-bytecode-and-db-checks.md)). Отдельно: `make app-migrate`, повторный запуск ничего не меняет. Отдельного сервиса для миграций нет, потому что состав compose задан ТЗ (решение, не из ТЗ).
- **Если миграция упала:** api не стартует, порт `API_PORT` не открывается, api не становится healthy, consumer не запускается.
- **Режим:** Alembic в асинхронном режиме, то же подключение из `Settings`, что у приложения (решение, не из ТЗ).

</details>

## Топология RabbitMQ

<details>
<summary><strong>Топология: объявляют и api, и consumer при старте</strong></summary>

- **Что объявляется:** exchange, очереди и привязки из architecture.md, раздел «Брокер».
- **Кто объявляет:** и api, и consumer, из одного общего описания в коде (решение, не из ТЗ). Объявление идемпотентно: повторное объявление с теми же аргументами ничего не меняет.
- **Почему api тоже объявляет:** relay может начать публикацию раньше, чем consumer объявит очереди. Без очереди `payments.new` публикация с `mandatory` вернётся как неуспешная (связь 6 в architecture.md).
- **Изменение аргументов:** TTL retry-очередей задан аргументом очереди, а не переменной окружения. RabbitMQ не даёт изменить аргументы существующей очереди, поэтому для смены задержек очередь нужно удалить и объявить заново.

</details>

## Эксплуатация

<details>
<summary><strong>Остановка, перезапуск, недоступность БД и брокера, логи</strong></summary>

Решения в [ADR-0021](adr/0021-operations.md).

- **Graceful shutdown по SIGTERM:**
  - api: uvicorn перестаёт принимать соединения и дожидается текущих запросов; relay дожидается текущей пачки.
  - consumer: перестаёт получать новые сообщения и дожидается текущих, не дольше `PROCESSING_TIMEOUT_SECONDS`. Сообщения без `ack` брокер вернёт в очередь.
  - `stop_grace_period: 35s` у api и consumer.
- **Перезапуск:** `restart: unless-stopped` у api и consumer.
- **Недоступность брокера:** соединение с RabbitMQ переподключается автоматически.
- **Недоступность БД:** соединения проверяются перед выдачей из пула; relay пропускает цикл; в consumer ошибка уходит на повтор (связь 12 в architecture.md).
- **Логи:** JSON в stdout, смотреть через `docker compose logs`, искать по `payment_id`.
- **Метрик нет.** Очереди видны в management UI.

</details>

## Переменные окружения

<details>
<summary><strong>Переменные: единственный список в .env.example</strong></summary>

Решение в [ADR-0025](adr/0025-configuration-from-env.md).

- **Где значения и описания:** только в [.env.example](../.env.example). У каждой переменной комментарий: назначение, кто читает, секрет или нет. Здесь переменные не перечисляются, чтобы список был в одном месте.
- **Как читает код:** только через `Settings` в `app/core/config.py`: типы, описания и проверки, значений по умолчанию нет. Без переменной сервис не стартует.
- **Группы:** логи (`LOG_LEVEL`), api (`API_*`), PostgreSQL (`DB_*`), RabbitMQ (`RABBITMQ_*`), outbox relay (`OUTBOX_*`), consumer (`CONSUMER_PREFETCH`, `PROCESSING_TIMEOUT_SECONDS`), webhook (`WEBHOOK_*`), тестовый приёмник (`RECEIVER_FAIL_MODE`).
- **Секреты:** `API_KEY`, `DB_PASSWORD`, `RABBITMQ_PASSWORD`, `WEBHOOK_SECRET`, тип `SecretStr`.
- **Локально:** `make app-env` копирует `.env.example` в `.env`. Compose передаёт `.env` сервисам через `env_file`, а образам postgres и rabbitmq отдаёт значения через `${...}`.
- **В проде:** те же имена задаёт хранилище секретов, например Vault (Vault Agent или external-secrets). Код не меняется.
- Задержки повторов и число попыток переменными не задаются ([ADR-0004](adr/0004-retry-via-ttl-queues.md)).

</details>
