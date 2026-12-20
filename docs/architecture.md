# Архитектура сервиса процессинга платежей (C4)

> **Область файла:** компоненты и связи между ними, контракт API, правила валидации, модель данных, топология RabbitMQ, правила обработки платежа, повторов и webhook. Почему выбрано то или иное решение, описано в ADR по ссылкам. Правила ведения документов: [README](../README.md#документация).

C4-диаграмма компонентов сервиса. Номера на стрелках соответствуют блокам в разделе «Связи». Блоки под схемой сворачиваются по клику на заголовок. Пометка «решение, не из ТЗ» или «трактовка ТЗ» без ссылки на ADR значит, что решение принято до 2026-12-20 и отдельного ADR на него нет.

## Границы и цели

- **Входит:** создание и чтение платежа, асинхронная обработка, webhook с результатом ([ADR-0009](adr/0009-scope-and-targets.md)).
- **Не входит:** список и поиск платежей, отмена, возврат.
- **Пропускная способность:** 100 платежей в минуту на одном consumer.
- **Время до webhook:** не больше 15 сек от ответа `202`, если повторов не было.

## Схема

```mermaid
C4Component
  title Payment Service: компоненты

  Boundary(clientB, "Клиент", "") {
    System_Ext(client, "Клиентская система", "Создаёт платежи, принимает webhook")
  }

  System_Boundary(ps, "Payment Service") {

    Container_Boundary(api, "API (FastAPI, Pydantic v2)") {
      Component(router, "Payments Router", "FastAPI router", "POST /api/v1/payments, GET /api/v1/payments/:payment_id")
      Component(auth, "Auth", "FastAPI dependency", "Проверка X-API-Key")
      Component(service, "Payments Service Layer", "Python", "Идемпотентность, платёж и outbox-запись в одной транзакции")
      Component(relay, "Outbox Relay", "asyncio background task", "Публикует события из outbox в RabbitMQ")
    }

    Boundary(infra, "Инфраструктура", "") {
      ContainerDb(db, "PostgreSQL", "SQLAlchemy 2.0 async, Alembic", "Таблицы payments, outbox")
      ContainerQueue(mq, "RabbitMQ", "AMQP", "exchange payments; queues payments.new, payments.new.retry.1s, payments.new.retry.2s, payments.new.dlq")
    }

    Container_Boundary(consumer, "Consumer (FastStream): один обработчик") {
      Component(handler, "Payment Handler", "FastStream subscriber", "Единственный обработчик payments.new, делает всё")
      Component(retry, "Retry / DLQ Policy", "модуль handler", "Повторы и DLQ")
      Component(emulator, "Gateway Emulator", "модуль handler", "Эмуляция шлюза")
      Component(webhook, "Webhook Sender", "модуль handler, httpx", "POST результата на webhook_url")
    }
  }

  Rel(client, router, "1")
  Rel(router, auth, "2")
  Rel(router, service, "3")
  Rel(service, db, "4")
  Rel(relay, db, "5")
  Rel(relay, mq, "6")
  Rel(mq, handler, "7")
  Rel(handler, db, "8")
  Rel(handler, emulator, "9")
  Rel(handler, webhook, "10")
  Rel(webhook, client, "11")
  Rel(handler, retry, "12")
  Rel(retry, mq, "13")

  UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="3")
```

## Связи

<details>
<summary><strong>1. Клиент → Payments Router: создаёт платёж, читает статус</strong></summary>

- **Что:** клиент создаёт платёж (`POST /api/v1/payments`) или запрашивает его состояние (`GET /api/v1/payments/{payment_id}`).
- **Протокол:** HTTP(S), JSON.
- **Заголовки:** `X-API-Key` во всех запросах; `Idempotency-Key` обязателен при создании.
- **Body при создании:** сумма, валюта, описание, метаданные, `webhook_url`.
- **Ответ:** на создание `202 Accepted` с `payment_id`, `status`, `created_at`; на чтение `200 OK` с детальной информацией о платеже (код это решение, не из ТЗ) или `404 Not Found`, если платежа нет (см. 4).
- **Поля ответа `GET`:** `payment_id`, `amount`, `currency`, `description`, `metadata`, `status`, `idempotency_key`, `webhook_url`, `created_at`, `processed_at` (пусто, пока платёж `pending`). Это все поля Payment из ТЗ. Плюс `failure_reason`: причина отказа шлюза у `failed`, иначе `null` ([ADR-0032](adr/0032-failure-reason.md)). Служебное поле `webhook_sent_at` не отдаётся. `amount` передаётся строкой, например `"100.00"`, чтобы не терять точность decimal (решение, не из ТЗ).
- **Время в JSON:** ISO 8601 в UTC с суффиксом `Z`, например `2026-12-20T10:00:00.123456Z` ([ADR-0010](adr/0010-api-conventions.md)).
- **Тело ошибки:** формат FastAPI `{"detail": "<текст>"}`; у `422` в `detail` список ошибок полей ([ADR-0010](adr/0010-api-conventions.md)).

</details>

<details>
<summary><strong>2. Router → Auth: проверка X-API-Key</strong></summary>

- **Что:** проверка статического API-ключа из заголовка `X-API-Key`.
- **Как:** FastAPI dependency, подключённая ко всем эндпоинтам API (`/api/v1/...`). Ключ сравнивается за постоянное время ([ADR-0013](adr/0013-api-key-rotation.md)).
- **Ошибка:** нет ключа или ключ неверный, ответ `401 Unauthorized` (решение, не из ТЗ).
- **Служебные пути:** `/docs`, `/redoc` и `/openapi.json` открыты без ключа. В OpenAPI описана схема безопасности `X-API-Key`, в Swagger UI есть кнопка Authorize (трактовка ТЗ, [ADR-0010](adr/0010-api-conventions.md)).

</details>

<details>
<summary><strong>3. Router → Payments Service Layer: валидирует POST и передаёт запрос</strong></summary>

- **Что:** router валидирует запрос `POST` через Pydantic v2 и передаёт его в сервисный слой. `GET` проходит без валидации body: `payment_id` из пути принимается строкой (решение, не из ТЗ).
- **Правила валидации:**

  | Поле | Правило | Источник |
  |---|---|---|
  | `Idempotency-Key` | заголовок обязателен; 1–255 печатных ASCII-символов | обязательность из ТЗ; формат [ADR-0011](adr/0011-field-validation-and-storage.md) |
  | `amount` | `Decimal`, больше 0, не больше 2 знаков после запятой, не больше 9 999 999 999 999 999.99 | тип из ТЗ; ограничения [ADR-0011](adr/0011-field-validation-and-storage.md) |
  | `currency` | одно из `RUB`, `USD`, `EUR` | ТЗ |
  | `description` | обязательна; после обрезки пробелов по краям 1–500 символов | тип из ТЗ; ограничения [ADR-0011](adr/0011-field-validation-and-storage.md) |
  | `metadata` | JSON-объект, можно не передавать; сериализованный размер не больше 16 КБ | ТЗ; необязательность это решение, не из ТЗ; размер [ADR-0011](adr/0011-field-validation-and-storage.md) |
  | `webhook_url` | валидный `http`/`https` URL | ТЗ; формат это решение, не из ТЗ |

- **Ошибка:** запрос не прошёл валидацию, ответ `422 Unprocessable Entity` (стандарт FastAPI; решение, не из ТЗ).
- **Как:** вызов внутри процесса.

</details>

<details>
<summary><strong>4. Payments Service Layer → PostgreSQL: платёж + outbox в одной транзакции</strong></summary>

- **Что при создании** ([ADR-0007](adr/0007-idempotency-key-replay.md)): поиск платежа по `idempotency_key`:
  - платёж не найден: в одной транзакции пишет строку в `payments` (статус `pending`) и событие в `outbox`; ответ `202 Accepted`.
  - платёж найден, поля запроса (`amount`, `currency`, `description`, `metadata`, `webhook_url`) совпадают: новый платёж не создаётся, ответ `202 Accepted` с данными существующего платежа и его текущим статусом.
  - платёж найден, поля запроса отличаются: ответ `409 Conflict`, платёж не создаётся.
- **Сравнение полей** ([ADR-0012](adr/0012-idempotency-key-rules.md)): после валидации; `amount` как `Decimal` (`100` равно `100.00`), `metadata` как объекты (порядок ключей не важен), отсутствующие `metadata` равны `null`, `description` после обрезки пробелов.
- **Срок и область ключа** ([ADR-0012](adr/0012-idempotency-key-rules.md)): ключ живёт бессрочно и уникален глобально.
- **Гонка:** уникальный индекс на `idempotency_key`. Запрос, который проиграл гонку, получает нарушение уникальности, перечитывает платёж и отвечает по правилам выше ([ADR-0007](adr/0007-idempotency-key-replay.md)).
- **Что при чтении:** выборка платежа по `payment_id`. Платёж найден: `200 OK`. Платёж не найден, в том числе если `payment_id` неверного формата: `404 Not Found` (решение, не из ТЗ).
- **Протокол:** SQL, SQLAlchemy 2.0 async.

</details>

<details>
<summary><strong>5. Outbox Relay → PostgreSQL: забирает неопубликованные события</strong></summary>

- **Что:** relay периодически забирает пачку записей с `published_at IS NULL`. После подтверждения публикации ставит `published_at` (опрос по интервалу и пачки это решение, не из ТЗ). Если пачка полная и опубликована целиком, следующая берётся сразу, без паузы: так очередь в outbox разбирается быстрее интервала опроса (решение, не из ТЗ).
- **Протокол:** SQL, `SELECT ... FOR UPDATE SKIP LOCKED`: несколько экземпляров relay не возьмут одну запись.
- **Где работает:** фоновая задача в контейнере api ([ADR-0003](adr/0003-outbox-relay-in-api.md)).

</details>

<details>
<summary><strong>6. Outbox Relay → RabbitMQ: публикует в payments.new</strong></summary>

- **Что:** публикация события о новом платеже в exchange `payments` с routing key `payments.new`; сообщение попадает в очередь `payments.new` (см. «Брокер»).
- **Тело сообщения** ([ADR-0015](adr/0015-message-format.md)): JSON с полями `event_id` (UUID записи outbox), `event_type` (`payment.created`), `payment_id`, `occurred_at`. Остальные данные платежа consumer читает из БД.
- **Протокол:** AMQP, publisher confirms, флаг `mandatory`: если сообщение некуда доставить, брокер возвращает его и публикация считается неуспешной (решение, не из ТЗ). Возврат превращается в ошибку публикации только с `Channel(on_return_raises=True)` в FastStream ([ADR-0023](adr/0023-faststream-publish-and-concurrency.md)).
- **Гарантия:** `published_at` ставится только после подтверждения от брокера. Если relay упал между публикацией и записью `published_at`, событие уйдёт повторно; consumer это выдерживает (см. 8).

</details>

<details>
<summary><strong>7. RabbitMQ → Payment Handler: доставляет сообщение</strong></summary>

- **Что:** доставка сообщения из очереди `payments.new` единственному обработчику.
- **Протокол:** AMQP, FastStream subscriber, ручное подтверждение `AckPolicy.MANUAL` (решение, не из ТЗ, [ADR-0023](adr/0023-faststream-publish-and-concurrency.md)).
- **Параллелизм** ([ADR-0016](adr/0016-consumer-concurrency-and-timeout.md)): handler обрабатывает до `CONSUMER_PREFETCH` сообщений одновременно (по умолчанию 10). Задаётся через `Channel(prefetch_count=CONSUMER_PREFETCH)`, FastStream сам вызывает handler параллельно ([ADR-0023](adr/0023-faststream-publish-and-concurrency.md)).
- **Ответы handler брокеру:**
  - `ack`: обработка завершена, или сообщение уже переложено в retry-очередь или DLQ с подтверждением от брокера (8, 13).
  - `nack` с `requeue=true`: брокер не подтвердил публикацию в retry-очередь или DLQ (13).
  - `reject` с `requeue=false`: сообщение не удалось разобрать (12).

</details>

<details>
<summary><strong>8. Payment Handler → PostgreSQL: проверяет и обновляет статус</strong></summary>

- **Блокировка** ([ADR-0006](adr/0006-advisory-lock-in-consumer.md)): перед чтением платежа handler берёт `pg_advisory_lock` с ключом из хеша `payment_id` и держит его до конца обработки сообщения, включая отправку webhook. Дубль того же платежа ждёт снятия блокировки.
- **Что:** под блокировкой handler читает платёж и выбирает шаг по его состоянию ([ADR-0006](adr/0006-advisory-lock-in-consumer.md)):
  - `status = pending`: провести платёж (9), записать и закоммитить `status` и `processed_at`, затем отправить webhook (10). Порядок «статус, потом webhook» из ТЗ.
  - статус итоговый, `webhook_sent_at` пустой: только отправить webhook (10).
  - `webhook_sent_at` заполнен: `ack` без действий.
- **После успешной отправки webhook:** handler пишет `webhook_sent_at`.
- **Протокол:** SQL.

</details>

<details>
<summary><strong>9. Payment Handler → Gateway Emulator: проводит платёж</strong></summary>

- **Что:** эмуляция платёжного шлюза: задержка 2–5 сек, 90% успех, 10% ошибка. Значения из ТЗ заданы переменными `GATEWAY_*` в `.env.example`, чтобы ускорять нагрузочные прогоны ([ADR-0025](adr/0025-configuration-from-env.md)).
- **Результат** ([ADR-0005](adr/0005-gateway-error-is-failed.md)): успех даёт статус `succeeded`, ошибка шлюза даёт статус `failed`. Ошибка шлюза на повтор не уходит, клиент получает webhook со статусом `failed`. Вместе со статусом записывается причина отказа `failure_reason`: эмулятор выбирает случайно из `insufficient_funds`, `card_declined`, `limit_exceeded` ([ADR-0032](adr/0032-failure-reason.md)).
- **Как:** вызов внутри процесса, реального внешнего шлюза нет.
- **Ограничение** ([ADR-0017](adr/0017-gateway-rerun-limitation.md)): если обработка упала после ответа эмулятора, но до записи статуса, на повторе эмулятор вызывается снова и может дать другой результат.

</details>

<details>
<summary><strong>10. Payment Handler → Webhook Sender: передаёт результат</strong></summary>

- **Что:** передача результата обработки для уведомления клиента.
- **Как:** вызов внутри процесса.

</details>

<details>
<summary><strong>11. Webhook Sender → Клиент: POST на webhook_url</strong></summary>

- **Что:** `POST` на `webhook_url` платежа с `payment_id`, `status`, `processed_at`, `failure_reason` (состав полей это решение, не из ТЗ; `failure_reason` по [ADR-0032](adr/0032-failure-reason.md)).
- **Протокол:** HTTP(S), JSON; клиент `httpx` (решение, не из ТЗ).
- **Заголовки** ([ADR-0019](adr/0019-webhook-delivery.md)):
  - `X-Webhook-Id`: равен `payment_id`, при повторах не меняется; клиент отсеивает по нему повторы, доставка «хотя бы один раз»;
  - `X-Webhook-Timestamp`: Unix-время отправки в секундах;
  - `X-Webhook-Signature`: `sha256=` и hex от HMAC-SHA256 по строке `<timestamp>.<тело>` на секрете `WEBHOOK_SECRET`.
- **Редиректы:** не выполняются, `3xx` это ошибка отправки ([ADR-0019](adr/0019-webhook-delivery.md)).
- **Защита от SSRF** ([ADR-0019](adr/0019-webhook-delivery.md)): адрес из `webhook_url` разрешается через DNS; если приватные сети запрещены (`WEBHOOK_ALLOW_PRIVATE_NETWORKS=false`), а адрес приватный, loopback, link-local или зарезервированный, отправка не выполняется и считается ошибкой.
- **Ошибка:** сетевая ошибка, превышение таймаута, отказ проверки SSRF или ответ не `2xx` считается ошибкой отправки и уходит на повтор (12). Значение таймаута задаётся переменной окружения, см. deployment.md (решение, не из ТЗ).

</details>

<details>
<summary><strong>12. Payment Handler → Retry / DLQ Policy: передаёт техническую ошибку</strong></summary>

- **Что** ([ADR-0005](adr/0005-gateway-error-is-failed.md)): на повтор уходят ошибки отправки webhook и технические сбои обработки (БД недоступна, исключение в коде). Ошибка шлюза (9) сюда не попадает.
- **Таймаут обработки** ([ADR-0016](adr/0016-consumer-concurrency-and-timeout.md)): обработка одного сообщения дольше `PROCESSING_TIMEOUT_SECONDS` (по умолчанию 30 сек) прерывается и считается техническим сбоем.
- **Исключение** ([ADR-0008](adr/0008-unparseable-message-to-dlq.md)): сообщение, которое не удалось разобрать, на повтор не уходит. Handler отклоняет его через `reject` с `requeue=false`, брокер перекладывает его в `payments.new.dlq` через DLX очереди `payments.new`.
- **Как:** вызов внутри процесса; номер попытки хранится в заголовке сообщения `attempt`, нет заголовка: первая попытка ([ADR-0004](adr/0004-retry-via-ttl-queues.md)). Служебные заголовки брокера (`x-death` и другие с префиксом `x-`) при повторной публикации не копируются.

</details>

<details>
<summary><strong>13. Retry / DLQ Policy → RabbitMQ: в retry-очередь или DLQ</strong></summary>

- **Что** ([ADR-0004](adr/0004-retry-via-ttl-queues.md)): всего 3 попытки обработки. Первая при доставке, вторая через 1 сек, третья через 2 сек. Перед 2-й попыткой сообщение публикуется в `payments.new.retry.1s`, перед 3-й в `payments.new.retry.2s`. После 3-й неудачной попытки сообщение уходит в `payments.new.dlq`.
- **Порядок:** сначала публикация в retry-очередь или DLQ и подтверждение от брокера, затем `ack` исходного сообщения. Если подтверждения нет, handler делает `nack` с `requeue=true`, и исходное сообщение возвращается в `payments.new` с тем же номером попытки.
- **Протокол:** AMQP, publisher confirms.
- **После DLQ** ([ADR-0018](adr/0018-dlq-handling.md)): если сообщение ушло в DLQ до записи статуса, платёж остаётся `pending`. Сообщения из DLQ переносятся в `payments.new` вручную; заголовки, включая номер попытки, сохраняются, поэтому перенесённое сообщение получает одну попытку.

</details>

<details>
<summary><strong>14. RabbitMQ → RabbitMQ: возврат из retry по TTL (нет на схеме)</strong></summary>

- **Что:** когда TTL сообщения в `payments.new.retry.1s` или `payments.new.retry.2s` истекает, брокер через dead-letter exchange `payments` с routing key `payments.new` возвращает его в `payments.new` (см. «Брокер»).
- **Почему нет на схеме:** Mermaid не рисует стрелку из элемента в себя.

</details>

## Элементы

<details>
<summary><strong>Контекст: клиентская система</strong></summary>

| Элемент | Тип C4 | Назначение |
|---|---|---|
| Клиентская система | `System_Ext` | Создаёт платежи через API, принимает webhook с результатом |

Внешнего платёжного шлюза на схеме нет: по ТЗ он эмулируется внутри consumer (Gateway Emulator).

</details>

<details>
<summary><strong>Контейнеры: API, Consumer, PostgreSQL, RabbitMQ</strong></summary>

| Элемент | Тип C4 | Назначение |
|---|---|---|
| API | `Container` | FastAPI: приём и выдача платежей, запись в outbox, outbox relay |
| Consumer | `Container` | FastStream: один обработчик `payments.new`, делающий всё |
| PostgreSQL | `ContainerDb` | Таблицы `payments` и `outbox` |
| RabbitMQ | `ContainerQueue` | Exchange, очереди и привязки из раздела «Брокер» |

</details>

<details>
<summary><strong>Компоненты API: Router, Auth, Payments Service Layer, Outbox Relay</strong></summary>

| Элемент | Назначение |
|---|---|
| Payments Router | Эндпоинты платежей (связь 1) |
| Auth | Проверка `X-API-Key` (связь 2) |
| Payments Service Layer | Сервисный слой API. Не путать с системой Payment Service целиком. Идемпотентность, создание платежа и outbox-записи в одной транзакции (связь 4) |
| Outbox Relay | Фоновая задача: публикует записи outbox в RabbitMQ (связи 5, 6) |

</details>

<details>
<summary><strong>Компоненты Consumer: один handler и его модули</strong></summary>

По ТЗ consumer это один обработчик, делающий всё. Payment Handler единственный subscriber; остальные три элемента это модули кода внутри него, а не отдельные обработчики.

| Элемент | Назначение |
|---|---|
| Payment Handler | Подписчик `payments.new`: получает сообщение, проводит платёж, обновляет статус, шлёт webhook, при ошибке отдаёт сообщение на повтор (связи 7, 8) |
| Gateway Emulator | Эмуляция шлюза (связь 9) |
| Webhook Sender | Отправка результата на `webhook_url` (связь 11) |
| Retry / DLQ Policy | Повторы и DLQ (связи 12, 13) |

</details>

<details>
<summary><strong>Данные: таблицы payments и outbox</strong></summary>

| Таблица | Поля |
|---|---|
| `payments` | id, amount, currency, description, metadata, status, idempotency_key, webhook_url, created_at, processed_at, failure_reason, webhook_sent_at |
| `outbox` | id, aggregate_id, event_type, payload, created_at, published_at |

**Типы колонок `payments`:**

| Колонка | Тип | Источник |
|---|---|---|
| `id` | `UUID` | решение, не из ТЗ |
| `amount` | `NUMERIC(18, 2)` | [ADR-0011](adr/0011-field-validation-and-storage.md) |
| `currency` | `VARCHAR(3)` | решение, не из ТЗ |
| `description` | `VARCHAR(500)` | [ADR-0011](adr/0011-field-validation-and-storage.md) |
| `metadata` | `JSONB`, null если не передано | [ADR-0011](adr/0011-field-validation-and-storage.md) |
| `status` | `VARCHAR(16)` | решение, не из ТЗ |
| `idempotency_key` | `VARCHAR(255)` | [ADR-0011](adr/0011-field-validation-and-storage.md) |
| `webhook_url` | `TEXT` | решение, не из ТЗ |
| `failure_reason` | `VARCHAR(32)`, null кроме `failed` | [ADR-0032](adr/0032-failure-reason.md) |
| `created_at`, `processed_at`, `webhook_sent_at` | `TIMESTAMPTZ` | [ADR-0010](adr/0010-api-conventions.md) |

**Индексы:**

- уникальный на `payments.idempotency_key` (уникальность ключа из ТЗ);
- частичный `outbox (created_at) WHERE published_at IS NULL` для relay ([ADR-0014](adr/0014-indexes-and-retention.md)).

**Ограничения CHECK** (решение, не из ТЗ, [ADR-0026](adr/0026-migrations-from-bytecode-and-db-checks.md)): `amount > 0`, `currency` из `RUB`, `USD`, `EUR`, `status` из `pending`, `succeeded`, `failed`; `failure_reason` из `insufficient_funds`, `card_declined`, `limit_exceeded` и только у `failed` ([ADR-0032](adr/0032-failure-reason.md)).

**Типы колонок `outbox`:** `id`, `aggregate_id` `UUID`; `event_type` `VARCHAR(64)`; `payload` `JSONB`; `created_at`, `published_at` `TIMESTAMPTZ` (решение, не из ТЗ).

**Хранение:** платежи и записи outbox хранятся бессрочно, очистки нет ([ADR-0014](adr/0014-indexes-and-retention.md)).

`webhook_sent_at` нужен для ветвления в связи 8 ([ADR-0006](adr/0006-advisory-lock-in-consumer.md)). Поля `outbox` это решение, не из ТЗ.

</details>

<details>
<summary><strong>Брокер: exchange payments, 4 очереди и привязки</strong></summary>

| Имя | Тип | Назначение |
|---|---|---|
| `payments` | exchange | Точка публикации событий о платежах (решение, не из ТЗ) |
| `payments.new` | queue | Новые платежи на обработку (имя из ТЗ) |
| `payments.new.retry.1s` | queue | Ожидание 1 сек перед 2-й попыткой ([ADR-0004](adr/0004-retry-via-ttl-queues.md)) |
| `payments.new.retry.2s` | queue | Ожидание 2 сек перед 3-й попыткой ([ADR-0004](adr/0004-retry-via-ttl-queues.md)) |
| `payments.new.dlq` | queue | Сообщения, не обработанные после 3 попыток (ТЗ), и сообщения, которые не удалось разобрать ([ADR-0008](adr/0008-unparseable-message-to-dlq.md)). Имя очереди это решение, не из ТЗ |

**Привязки и аргументы очередей (решение, не из ТЗ).** Exchange `payments` типа `direct`, durable. Все очереди durable, тип `classic` (аргумент `x-queue-type=classic` у каждой очереди), сообщения persistent.

| Очередь | Binding: exchange → routing key | Аргументы очереди | Кто публикует |
|---|---|---|---|
| `payments.new` | `payments` → `payments.new` | `x-dead-letter-exchange=payments`, `x-dead-letter-routing-key=payments.new.dlq` | Outbox Relay; брокер при возврате из retry-очередей |
| `payments.new.retry.1s` | `payments` → `payments.new.retry.1s` | `x-message-ttl=1000`, `x-dead-letter-exchange=payments`, `x-dead-letter-routing-key=payments.new` | Retry / DLQ Policy |
| `payments.new.retry.2s` | `payments` → `payments.new.retry.2s` | `x-message-ttl=2000`, `x-dead-letter-exchange=payments`, `x-dead-letter-routing-key=payments.new` | Retry / DLQ Policy |
| `payments.new.dlq` | `payments` → `payments.new.dlq` | нет | Retry / DLQ Policy после 3-й неудачи; брокер, если сообщение из `payments.new` отклонено без повтора |

У retry-очередей нет подписчиков: сообщение лежит в очереди до истечения TTL, затем брокер перекладывает его в `payments.new`.

</details>
