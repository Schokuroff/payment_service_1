# Структура кода сервиса процессинга платежей (по слоям)

> **Область файла:** дерево пакетов, слои и правило зависимостей, где в коде живёт каждый компонент, точки входа и команды запуска, где в коде открываются транзакции и берутся блокировки, соглашения по коду и инструменты, технические риски, которые нужно проверить до реализации. Что делает каждый компонент, описано в [architecture.md](architecture.md), порядок шагов в [sequences.md](sequences.md). Правила ведения документов: [README](../README.md#документация).

Вся структура кода это решение, не из ТЗ: ТЗ задаёт только стек. Номера на стрелках схемы соответствуют блокам в разделе «Зависимости». Блоки сворачиваются по клику на заголовок.

## Дерево пакетов

<details>
<summary><strong>Дерево: один пакет app/ на api и consumer, плюс tests/</strong></summary>

Пакет `app/` общий для api и consumer: оба собираются из одного образа и отличаются только командой запуска (deployment.md, «Сервисы»).

```text
.
├── app/
│   ├── core/                  # инфраструктура, доступна всем слоям
│   │   ├── config.py          # Settings: единственное чтение окружения, значения в .env.example
│   │   ├── db.py              # async engine, фабрика сессий, transaction(): сессия с транзакцией
│   │   ├── broker.py          # RabbitBroker, топология из architecture.md, RabbitEventPublisher
│   │   ├── healthcheck.py     # healthcheck контейнера: открыт ли порт из аргумента
│   │   └── logging.py         # structlog, JSON в stdout
│   ├── domain/                # ядро без зависимостей, доступно всем слоям
│   │   ├── enums.py           # Currency, PaymentStatus
│   │   └── errors.py          # PaymentNotFound, IdempotencyConflict
│   ├── models/                # модели SQLAlchemy 2.0
│   │   ├── base.py            # Base и соглашение об именах ограничений
│   │   ├── payment.py         # Payment: таблица payments
│   │   └── outbox.py          # OutboxEvent: таблица outbox
│   ├── schemas/               # схемы Pydantic v2
│   │   ├── types.py           # деньги строкой, время в UTC с Z
│   │   ├── payment.py         # PaymentCreate, PaymentAccepted, PaymentRead
│   │   ├── events.py          # PaymentCreatedEvent: сообщение в payments.new
│   │   └── webhook.py         # WebhookPayload
│   ├── repositories/          # доступ к БД, только SQL
│   │   ├── payment.py         # PaymentRepository, advisory lock
│   │   └── outbox.py          # OutboxRepository, FOR UPDATE SKIP LOCKED
│   ├── services/              # бизнес-логика, не знает про FastAPI и FastStream
│   │   ├── ports.py           # протоколы UnitOfWork, репозитории, Gateway, WebhookClient, EventPublisher
│   │   ├── uow.py             # SqlUnitOfWork: транзакция с репозиториями, advisory lock (ADR-0030)
│   │   ├── payment.py         # PaymentService: создание и чтение платежа
│   │   ├── outbox.py          # OutboxService: публикация пачки событий
│   │   └── processing.py      # ProcessingService: ветки обработки
│   ├── migrations/            # Alembic: env.py, versions/; запуск upgrade_to_head() (ADR-0026)
│   │   └── versions/
│   │       └── 0001_create_payments_and_outbox.py
│   ├── api/                   # точка входа api
│   │   ├── main.py            # FastAPI app, lifespan: топология, запуск relay; запуск uvicorn
│   │   ├── deps.py            # require_api_key, сессия БД
│   │   └── routers/
│   │       └── payments.py    # эндпоинты платежей
│   ├── outbox/                # точка входа relay, работает внутри api
│   │   └── relay.py           # OutboxRelay: цикл опроса
│   ├── demo/                  # точка входа демо-получателя webhook, профиль compose demo (ADR-0029)
│   │   ├── webhook_receiver.py # приём webhook, история доставок
│   │   ├── ui.py              # демо-страница: прокси к api, сводка админа (ADR-0031)
│   │   ├── admin_sql.py       # SQL вкладки «Админ», только чтение
│   │   └── index.html         # страница без сборки: вкладки «Клиент» и «Админ»
│   └── consumer/              # точка входа consumer
│       ├── main.py            # FastStream app
│       ├── handler.py         # подписчик payments.new
│       ├── retry.py           # публикация в retry-очереди и DLQ
│       ├── gateway.py         # эмулятор шлюза
│       └── webhook.py         # отправка webhook через httpx: подпись, проверка SSRF
├── deploy/
│   └── rabbitmq/enabled_plugins  # плагины RabbitMQ: management и shovel
├── scripts/
│   ├── run.py                 # обёртка make-целей: журнал и логи в runs/
│   ├── init_env.py            # .env из .env.example
│   ├── checks/                # проверки шагов; в образ не входят, SQL в checks/sql.py
│   └── simulate/              # имитатор клиентов и нагрузка load.py (ADR-0027, ADR-0030)
├── tests/                     # ADR-0030; запуск в образе test, код томом
│   ├── fakes.py               # фейки портов в памяти
│   ├── unit/                  # сервисы на фейках, webhook, повторы, схемы
│   └── integration/           # против поднятого compose: S9 с переносом из DLQ, S14, S15
├── docs/
├── spikes/                    # проверки технических рисков, не часть app/
├── Makefile                   # команды для запуска пользователем
├── Dockerfile
├── docker-compose.yml
├── .env.example               # все переменные окружения: значения и описания
├── pyproject.toml
├── uv.lock
├── CLAUDE.md
└── README.md
```

</details>

## Слои и зависимости

```mermaid
flowchart LR
  subgraph entry["Точки входа"]
    api["api"]
    outbox["outbox"]
    consumer["consumer"]
  end

  services["services"]
  repositories["repositories"]
  models["models"]
  schemas["schemas"]

  api -->|1| services
  outbox -->|2| services
  consumer -->|3| services
  services -->|4| repositories
  repositories -->|5| models
  api -->|6| schemas
  consumer -->|7| schemas
  services -->|8| schemas
```

Слои `core` и `domain` на схеме не показаны: их может импортировать любой слой, а сами они ничего из `app/` не импортируют, кроме того что `core` использует `domain`.

## Зависимости

<details>
<summary><strong>Правило: зависимости идут только по стрелкам, обратных импортов нет</strong></summary>

- Слой может импортировать только то, на что указывает его стрелка, плюс `core` и `domain`.
- `services` не импортирует ничего из `api`, `outbox` и `consumer` и не знает про FastAPI и FastStream. Всё, что нужно сервисам снаружи (шлюз, webhook, публикация в брокер), описано протоколами в `services/ports.py`, а реализации передаются из точек входа.
- `repositories` не содержат бизнес-правил, только запросы.
- `models` не импортируют `schemas`, и наоборот. Преобразование модели в схему делает `services`.
- Правило проверяется в тестах или линтером импортов (решение, не из ТЗ).

</details>

<details>
<summary><strong>1. api → services: создать и прочитать платёж</strong></summary>

- Router вызывает `PaymentService.create` и `PaymentService.get`.
- Router переводит исключения `domain/errors.py` в HTTP-коды из architecture.md: `IdempotencyConflict` и `PaymentNotFound`.

</details>

<details>
<summary><strong>2. outbox → services: публикация пачки событий</strong></summary>

- `OutboxRelay` по интервалу `OUTBOX_POLL_INTERVAL_SECONDS` вызывает `OutboxService.publish_pending`.
- Реализацию `EventPublisher` relay передаёт из `core/broker.py`.

</details>

<details>
<summary><strong>3. consumer → services: обработка платежа</strong></summary>

- Handler держит advisory lock через `ProcessingService.lock`, вызывает `ProcessingService.process` и передаёт сервису реализации `Gateway` (`consumer/gateway.py`) и `WebhookClient` (`consumer/webhook.py`).
- Любое исключение из `ProcessingService.process` (БД, webhook, таймаут) handler считает техническим сбоем и передаёт в `consumer/retry.py`. Ошибка шлюза исключением не является: она даёт статус `failed`.

</details>

<details>
<summary><strong>4. services → repositories: доступ к данным</strong></summary>

- Сервисы получают `UnitOfWork` из `services/ports.py` и не знают про SQLAlchemy. `begin()` открывает транзакцию и отдаёт репозитории платежей и outbox, `advisory_lock()` блокирует платёж ([ADR-0030](adr/0030-tests-and-load.md)).
- Реализация `SqlUnitOfWork` в `services/uow.py` создаёт `PaymentRepository` и `OutboxRepository` из сессии. Точки входа передают её в сервисы, тесты передают фейк.
- Транзакциями управляют сервисы (см. «Транзакции и блокировки»).

</details>

<details>
<summary><strong>5. repositories → models: SQL через модели SQLAlchemy</strong></summary>

- Репозитории строят запросы по моделям `Payment` и `OutboxEvent`.

</details>

<details>
<summary><strong>6. api → schemas: тело запроса и ответы</strong></summary>

- `PaymentCreate` для тела `POST`, `PaymentAccepted` для ответа на создание, `PaymentRead` для ответа `GET`. Поля и правила валидации в architecture.md, связи 1 и 3.

</details>

<details>
<summary><strong>7. consumer → schemas: разбор сообщения</strong></summary>

- Handler разбирает тело сообщения в `PaymentCreatedEvent`. Если разобрать не удалось, handler отклоняет сообщение (architecture.md, связь 12).

</details>

<details>
<summary><strong>8. services → schemas: события и webhook</strong></summary>

- `PaymentService` кладёт в outbox `PaymentCreatedEvent` и возвращает `PaymentAccepted` и `PaymentRead`. `ProcessingService` собирает `WebhookPayload`.

</details>

## Компоненты C4 → модули

<details>
<summary><strong>Где в коде каждый компонент из architecture.md</strong></summary>

| Компонент (architecture.md) | Модули |
|---|---|
| Payments Router | `app/api/routers/payments.py` |
| Auth | `app/api/deps.py`, зависимость `require_api_key` на всех эндпоинтах |
| Payments Service Layer | `app/services/payment.py`, `app/repositories/payment.py`, `app/repositories/outbox.py` |
| Outbox Relay | `app/outbox/relay.py` (цикл), `app/services/outbox.py` (логика) |
| Payment Handler | `app/consumer/handler.py` (подписчик, `ack`, `nack`, `reject`, порядок шагов), `app/services/processing.py` (advisory lock и ветки обработки) |
| Retry / DLQ Policy | `app/consumer/retry.py` |
| Gateway Emulator | `app/consumer/gateway.py` |
| Webhook Sender | `app/consumer/webhook.py` |
| PostgreSQL | `app/core/db.py`, `app/models/`, `app/migrations/` |
| RabbitMQ | `app/core/broker.py`: одно описание топологии для api и consumer |

Retry / DLQ Policy, Gateway Emulator и Webhook Sender лежат в `app/consumer/`, потому что это модули Payment Handler внутри одного обработчика.

</details>

<details>
<summary><strong>Точки входа: команды запуска</strong></summary>

| Сервис | Команда | Модуль |
|---|---|---|
| api | `python -m app.api.main`: `upgrade_to_head()`, затем uvicorn на `API_BIND_HOST:API_PORT`, один worker ([ADR-0026](adr/0026-migrations-from-bytecode-and-db-checks.md)) | `app/api/main.py`: в lifespan объявляет топологию и запускает `OutboxRelay` как фоновую задачу |
| consumer | `python -m app.consumer.main` | `app/consumer/main.py`: при старте объявляет ту же топологию и регистрирует подписчика `payments.new` |

</details>

## Транзакции и блокировки

<details>
<summary><strong>Создание и чтение платежа: PaymentService</strong></summary>

- `PaymentService.create` открывает одну транзакцию на поиск по ключу, `INSERT` в `payments` и `INSERT` в `outbox` (`UnitOfWork.begin()`). Нарушение уникальности `idempotency_key` `SqlUnitOfWork` превращает в `DuplicateIdempotencyKey`: транзакция откатывается, платёж перечитывается в новой.
- `PaymentService.get` сначала проверяет `payment_id` как UUID. Неверный формат сразу даёт `PaymentNotFound`, без запроса в БД: иначе PostgreSQL вернул бы ошибку типа и ответ был бы `500`, а не `404`. Тип `UUID` для `id` это решение, не из ТЗ.

</details>

<details>
<summary><strong>Relay: OutboxService, транзакция на пачку</strong></summary>

- `OutboxService.publish_pending` выполняет шаги B1–B4 из sequences.md в одной транзакции на пачку.
- Если публикация события не подтверждена или вернулась из-за `mandatory`, `published_at` для него не ставится.

</details>

<details>
<summary><strong>Обработка: handler и ProcessingService</strong></summary>

Как шаги B5–B21 из sequences.md распределены по коду:

| Шаги | Где | Что в коде |
|---|---|---|
| B5–B7 | `consumer/handler.py` | Разбор в `PaymentCreatedEvent`; при ошибке `reject` |
| B8, B21 | `ProcessingService.lock` | `async with`: `UnitOfWork.advisory_lock`, в `SqlUnitOfWork` это `pg_advisory_lock` на отдельном соединении через `PaymentRepository`. Session-level lock держится на соединении, поэтому соединение живёт до выхода из блока. Выход из блока: `pg_advisory_unlock` и закрытие соединения. Handler не ходит в репозитории напрямую |
| B9–B14 | `ProcessingService.process` | Своя транзакция на запись статуса и `processed_at`, отдельная транзакция на `webhook_sent_at` |
| B10, B15 | `consumer/handler.py` | `ack` |
| B16–B20 | `consumer/retry.py` | Публикация в retry-очередь или DLQ с подтверждением, затем `ack`; без подтверждения `nack` |

Блокировка снимается последней, после `ack` или `nack`.

</details>

## Соглашения

<details>
<summary><strong>Настройки, сериализация, тесты, инструменты</strong></summary>

- **Настройки:** один класс `Settings` в `core/config.py`, единственное место чтения окружения; значения в `.env.example`, значений по умолчанию нет ([ADR-0025](adr/0025-configuration-from-env.md)).
- **SQL:** только в `repositories/`. Сервисы и точки входа SQL не пишут.
- **Ресурсы:** соединения, сессии, транзакции, HTTP-клиенты и блокировки открываются через `async with`; свои ресурсы оформляются `@asynccontextmanager`.
- **Образ:** в контейнере только байт-код в `/srv/service.zip`, точки входа запускаются как модули ([ADR-0024](adr/0024-docker-image-without-sources.md)).
- **Зависимости:** uv, `pyproject.toml` и `uv.lock`; в Dockerfile `uv sync --frozen --no-dev` ([ADR-0022](adr/0022-uv-dependency-manager.md)).
- **Логи:** `structlog` из `core/logging.py`. В записях о платеже поле `payment_id`, в consumer ещё `attempt` ([ADR-0021](adr/0021-operations.md)).
- **API-ключ:** сравнение в `require_api_key` через `hmac.compare_digest` ([ADR-0013](adr/0013-api-key-rotation.md)).
- **Таймаут обработки:** handler оборачивает обработку сообщения в `asyncio.timeout(PROCESSING_TIMEOUT_SECONDS)` ([ADR-0016](adr/0016-consumer-concurrency-and-timeout.md)).
- **Graceful shutdown:** relay и handler останавливаются через `asyncio.Event` и дожидаются текущей работы ([ADR-0021](adr/0021-operations.md)).
- **Сериализация `amount`:** в схемах ответа `Decimal` отдаётся строкой.
- **Тесты (решение, не из ТЗ):** `pytest` и `pytest-asyncio`, запуск в образе `test` ([ADR-0030](adr/0030-tests-and-load.md)). Unit-тесты сервисов с фейковыми `UnitOfWork`, `Gateway`, `WebhookClient`, `EventPublisher`. Integration-тесты против поднятого compose только для того, чего нет в имитаторе. Где проверяется каждый сценарий, в таблице «Покрытие сценариев».
- **Инструменты (решение, не из ТЗ):** `ruff` для линтинга и форматирования, `mypy --strict` для типов `app/`. Python 3.12.

</details>

<details>
<summary><strong>Покрытие сценариев S1–S16 из sequences.md</strong></summary>

| Сценарий | Где проверяется |
|---|---|
| S1, S2, S10, S13 | `tests/unit/test_payment_service.py`; на живом окружении `make app-simulate` |
| S3, S12 | `tests/unit/test_payment_service.py`; `make app-simulate` |
| S4, S11 | `tests/unit/test_schemas.py` (422); `make app-simulate` (401, 422) |
| S5 | `tests/unit/test_outbox_service.py`; `make app-check-broker` |
| S6, S7 | `tests/unit/test_processing_service.py`; `make app-simulate`, `make app-load` |
| S8 | `tests/unit/test_processing_service.py`; `make app-simulate` с `RECEIVER_FAIL_MODE=first` |
| S9 | `tests/unit/test_retry.py`; `tests/integration/test_messages.py`, с ручным переносом из DLQ |
| S14 | `tests/unit/test_processing_service.py`; `tests/integration/test_messages.py` |
| S15 | `tests/integration/test_messages.py` |
| S16 | `tests/unit/test_retry.py` |

</details>

## Проверить до реализации

<details>
<summary><strong>Технические риски: что проверить в FastStream</strong></summary>

Проверка: [spikes/faststream/](../spikes/faststream/README.md), статус «проверено», вывод в [ADR-0023](adr/0023-faststream-publish-and-concurrency.md).

- ✓ Публикация с `mandatory` поднимает ошибку при возврате сообщения, только если у брокера `Channel(on_return_raises=True)`. Прямая публикация через aio-pika не нужна.
- ✓ Подписчик обрабатывает сообщения параллельно, до `prefetch_count` канала. Работает и с `AckPolicy.MANUAL`.

</details>
