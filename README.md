# Payment Service

Микросервис асинхронной обработки платежей. Принимает запрос на оплату, проводит его через эмулятор платёжного шлюза и сообщает клиенту результат через webhook. Тестовое задание, требования в [docs/payment_service1.pdf](docs/payment_service1.pdf).

> **Статус:** реализован. Цели [ADR-0009](docs/adr/0009-scope-and-targets.md) проверены нагрузкой `make app-load`: 300 платежей за 3 минуты (100 в минуту), webhook принят не позже 15 сек у всех 300, p95 5,6 сек.

## Запуск за 2 минуты

Нужны Docker с compose v2, `make` и `python3`. Из корня репозитория:

```bash
make app-env && make app-data && make app-build && make app-up
```

Затем откройте:

- <http://localhost:8081/> — демо-страница: вкладка «Клиент» создаёт платёж и показывает статус и webhook, вкладка «Админ» показывает все платежи;
- <http://localhost:8000/docs> — Swagger API, ключ `API_KEY` из `.env`;
- <http://localhost:15672/> — RabbitMQ, очереди и DLQ, логин `RABBITMQ_USER` / `RABBITMQ_PASSWORD` из `.env`.

Остановить: `make app-down`. Если порт 8000, 8081 или 15672 занят, поменяйте `API_HOST_PORT`, `RECEIVER_UI_HOST_PORT` или `RABBITMQ_UI_HOST_PORT` в `.env` и снова выполните `make app-up`. Подробно: разделы «Быстрый старт» и «Как посмотреть сервис».

## Стек

FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), PostgreSQL, RabbitMQ (FastStream), Alembic, Docker, docker-compose.

## Как это работает

1. Клиент отправляет `POST /api/v1/payments`. Сервис в одной транзакции сохраняет платёж в статусе `pending` и событие в таблицу `outbox`, отвечает `202 Accepted`.
2. Outbox relay публикует событие в очередь `payments.new`.
3. Consumer проводит платёж через эмулятор шлюза, записывает статус `succeeded` или `failed` и отправляет webhook на `webhook_url`.
4. Если обработка или отправка webhook не удалась, сообщение повторяется ещё 2 раза с задержкой, затем уходит в DLQ.

Подробно: [docs/architecture.md](docs/architecture.md), сценарии: [docs/sequences.md](docs/sequences.md).

## Быстрый старт

Нужны Docker с compose v2, `make` и `python3` на хосте (только для `make`-обёртки). Всё остальное работает в контейнерах. Команды из корня репозитория, по одной:

```bash
make app-env
```

```bash
make app-data
```

```bash
make app-build
```

```bash
make app-up
```

```bash
make app-check
```

```bash
make app-check-broker
```

```bash
make app-check-schema
```

- `app-env` создаёт `.env` из `.env.example`.
- `app-data` готовит папку данных `data/` внутри репозитория: postgres и rabbitmq хранят данные там, а не в томах Docker ([ADR-0028](docs/adr/0028-data-inside-repo.md)).
- `app-build` собирает образ.
- `app-up` поднимает postgres, rabbitmq, api, consumer и демо-получатель webhook и ждёт healthcheck.
- `app-check` проверяет каркас изнутри сети compose.
- `app-check-broker` проверяет брокер и relay: exchange, очереди и их аргументы, привязки, все ли записи outbox опубликованы.
- `app-check-schema` проверяет схему БД после миграций: таблицы, колонки, индексы, ограничения.

Имитатор клиентов: `make app-simulate` после `make app-up`. Клиенты параллельно создают и читают платежи, каждый запрос пишется в `runs/app-simulate/requests-<время>.jsonl`, в конце сводка. Параметры `SIMULATOR_*` в `.env.example` ([ADR-0027](docs/adr/0027-client-simulator.md)).

Что открыть в браузере после запуска: раздел «Как посмотреть сервис».

### Запуск, перезапуск, остановка

| Ситуация | Команды по порядку |
|---|---|
| Первый запуск | `make app-env && make app-data && make app-build && make app-up` |
| Запуск после остановки | `make app-up` |
| Остановить | `make app-down`; данные в `data/` сохраняются |
| Перезапустить без изменений | `make app-down && make app-up` |
| Изменился код (`app/`, `Dockerfile`, зависимости) | `make app-build && make app-up`; новые миграции применятся при старте api |
| Изменился `.env` | `make app-up`: compose пересоздаёт контейнеры с новыми значениями |
| В `.env.example` появились новые переменные | `make app-env && make app-up`; `app-env` дописывает их в `.env` |
| Начать с пустой БД и очередями | `make app-down && make app-clean && make app-data && make app-up`; `app-clean` безвозвратно удаляет все платежи и сообщения |
| Состояние контейнеров | `make app-ps` |
| Логи | `make app-logs` (последние 50 строк), `make app-logs-since` (10 минут, в файл) |

`make app-up` ждёт, пока все сервисы пройдут healthcheck. Если сервис не стал healthy, команда завершится с ошибкой: причина в `make app-logs`. Порядок старта и healthcheck: [docs/deployment.md](docs/deployment.md).

Все команды: `make`. Результат каждой команды пишется в `runs/<команда>/latest.log`.

После правки зависимостей в `pyproject.toml` нужно обновить `uv.lock`: `make app-tools && make app-lock`.

## Как посмотреть сервис

Поднять всё: `make app-env && make app-data && make app-build && make app-up` (раздел «Быстрый старт»). Адреса ниже для значений из `.env.example`. Порты меняются в `.env`.

| Что | Адрес | Вход |
|---|---|---|
| Страница клиента | <http://localhost:8081/>, вкладка «Клиент» | без входа |
| Страница админа | <http://localhost:8081/>, вкладка «Админ» | без входа |
| Документация API, Swagger | <http://localhost:8000/docs> | ключ `API_KEY` в кнопке Authorize |
| RabbitMQ: очереди, retry, DLQ | <http://localhost:15672/> | `RABBITMQ_USER` / `RABBITMQ_PASSWORD` |
| Логи всех сервисов | `make app-logs-since`, файл `runs/app-logs-since/latest.log` | — |

Демо-страница открыта только на `127.0.0.1` и поднимается только в профиле `demo`. Ключ API к запросам добавляет сервер страницы, в браузер он не попадает ([ADR-0031](docs/adr/0031-demo-page.md)).

### Клиент: создать платёж и дождаться результата

1. Откройте вкладку «Клиент». Поля формы уже заполнены, `webhook_url` указывает на демо-получатель.
2. Нажмите «Оплатить». Справа от формы появится ответ api: `HTTP 202` и `payment_id` в статусе `pending`.
3. В списке «Мои платежи» за 2–6 сек статус сменится на `succeeded` или `failed`. У `failed` под статусом причина: `insufficient_funds`, `card_declined` или `limit_exceeded`. Примерно каждый десятый платёж получает `failed`.
4. Колонка «Webhook» покажет «принят» и число доставок: столько раз сервис отправлял webhook, пока получатель не ответил `200`. «Не принят» с 3 доставками значит, что сообщение ушло в DLQ.

Что ещё попробовать:

- **Идемпотентность.** Нажмите «Оплатить» ещё раз, не меняя `Idempotency-Key`: тот же `payment_id`, нового платежа нет. Поменяйте сумму при том же ключе: `409`. Кнопка «новый» даёт новый ключ.
- **Ошибки валидации.** Сумма `0`, пустое описание или неверный `webhook_url`: `422` со списком полей.

Список «Мои платежи» хранится только в этой вкладке браузера. После очистки БД старые строки в нём остаются: закройте вкладку и откройте страницу заново.

### Админ: все платежи

Вкладка «Админ» обновляется раз в 2 сек:

- счётчики: всего платежей, `pending`, `succeeded`, `failed`;
- «webhook не отправлен»: платежи с итоговым статусом, которым webhook ещё не доставлен, например ушли в DLQ;
- «outbox не опубликован»: события, которые relay ещё не отправил в брокер; в норме `0`;
- таблица последних 50 платежей всех клиентов: статус и причина отказа, ключ, время создания, обработки и отправки webhook.

### RabbitMQ: очереди и DLQ

Откройте <http://localhost:15672/>, вкладка Queues and Streams:

| Очередь | Что в ней |
|---|---|
| `payments.new` | новые события и сообщения после паузы повтора; в норме пустая |
| `payments.new.retry.1s`, `payments.new.retry.2s` | сообщения ждут повтора 1 и 2 сек |
| `payments.new.dlq` | сообщения после 3 неудачных попыток и сообщения, которые не удалось разобрать |

Посмотреть сообщения в DLQ: откройте `payments.new.dlq`, раздел Get messages, режим Nack message requeue true, нажмите Get Message(s). Видны тело события с `payment_id` и заголовок `attempt`. Найти платёж по `payment_id` можно во вкладке «Админ».

Вернуть сообщения из DLQ: в той же очереди раздел Move messages, назначение `payments.new`. Перенесённое сообщение получает одну попытку ([ADR-0018](docs/adr/0018-dlq-handling.md)).

Чтобы видеть сбои, включите случайные отказы получателя прямо в команде, `.env` править не нужно:

```bash
make app-up RECEIVER_FAIL_MODE=random
```

Затем создайте несколько платежей на странице клиента. Каждая доставка webhook падает с долей `RECEIVER_FAIL_RATE`, по умолчанию `0.5`. Примерно половина платежей получит webhook с первой доставки, часть после повтора, около 12% (0,5³) уйдут в DLQ через 3–4 сек после итогового статуса. У таких платежей на вкладке «Админ» webhook так и не будет отправлен ([ADR-0033](docs/adr/0033-random-receiver-failures.md)). Режим `always` отправляет в DLQ каждый платёж, `first` отказывает только на первую доставку: виден повтор и успех. Долю тоже можно задать: `make app-up RECEIVER_FAIL_MODE=random RECEIVER_FAIL_RATE=0.2`. Выключить сбои: `make app-up` без переменных, получатель вернётся к значениям из `.env`. Подробно по логам: раздел «Как проверить повторы и DLQ».

### Логи

`make app-logs-since` сохраняет логи всех сервисов за последние 10 минут в `runs/app-logs-since/latest.log`. Логи в JSON, у записей о платеже есть поле `payment_id`: по нему виден весь путь платежа. Основные события: `payment.created`, `outbox.published`, `message.received`, `gateway.charged`, `payment.status_set`, `webhook.sent`, `retry.scheduled`, `retry.dead_lettered`.

## Конфигурация

Все переменные окружения перечислены в [.env.example](.env.example): значения и описание каждой. Код читает их только через `app/core/config.py`, значений по умолчанию в коде нет. Режим сбоев демо-получателя (`RECEIVER_FAIL_MODE`, `RECEIVER_FAIL_RATE`) можно задать и в `.env`, и в команде: `make app-up RECEIVER_FAIL_MODE=random`. Правила: [docs/deployment.md](docs/deployment.md), раздел «Переменные окружения».

## API

Все запросы требуют заголовок `X-API-Key` со значением `API_KEY` из `.env`. С хоста api доступен на порту `API_HOST_PORT`. OpenAPI: `http://localhost:<API_HOST_PORT>/docs`. Ответы ниже получены командой `make app-examples` на поднятом сервисе.

Поле `failure_reason`: причина отказа у `failed` (`insufficient_funds`, `card_declined`, `limit_exceeded`), иначе `null` ([ADR-0032](docs/adr/0032-failure-reason.md)).

### Создание платежа

```bash
curl -X POST http://localhost:8000/api/v1/payments \
  -H "X-API-Key: <API_KEY>" \
  -H "Idempotency-Key: order-ee14f25f" \
  -H "Content-Type: application/json" \
  -d '{"amount": "1500.00", "currency": "RUB", "description": "Заказ 42", "metadata": {"order_id": 42}, "webhook_url": "http://webhook-receiver:8080/webhook"}'
```

`202 Accepted`:

```json
{
  "payment_id": "62105066-cf7f-41ef-b688-2740a3ad7f39",
  "status": "pending",
  "created_at": "2026-12-20T18:42:14.987264Z"
}
```

Повтор с тем же `Idempotency-Key` и тем же телом возвращает тот же ответ `202`, второй платёж не создаётся. Тот же ключ с другими полями даёт `409`.

### Получение платежа

```bash
curl http://localhost:8000/api/v1/payments/62105066-cf7f-41ef-b688-2740a3ad7f39 \
  -H "X-API-Key: <API_KEY>"
```

`200 OK`, примерно через 5 сек после создания:

```json
{
  "payment_id": "62105066-cf7f-41ef-b688-2740a3ad7f39",
  "amount": "1500.00",
  "currency": "RUB",
  "description": "Заказ 42",
  "metadata": {"order_id": 42},
  "status": "succeeded",
  "idempotency_key": "order-ee14f25f",
  "webhook_url": "http://webhook-receiver:8080/webhook",
  "created_at": "2026-12-20T18:42:14.987264Z",
  "processed_at": "2026-12-20T18:42:19.688235Z",
  "failure_reason": null
}
```

Сумма отдаётся строкой с двумя знаками, время в UTC с `Z` ([ADR-0010](docs/adr/0010-api-conventions.md)).

### Коды ответов

Тело ошибки в формате FastAPI: `{"detail": ...}`.

| Код | Когда | Тело |
|---|---|---|
| `202` | Платёж создан или повтор с тем же ключом и телом | как в примере создания |
| `200` | Платёж найден | как в примере получения |
| `401` | Нет `X-API-Key` или ключ неверный | `{"detail": "Нет ключа API или ключ неверный"}` |
| `404` | Платежа нет или `payment_id` не UUID | `{"detail": "Платёж не найден"}` |
| `409` | `Idempotency-Key` уже использован платежом с другими полями | `{"detail": "Idempotency-Key уже использован платежом 62105066-cf7f-41ef-b688-2740a3ad7f39 с другими полями"}` |
| `422` | Тело или `Idempotency-Key` не прошли валидацию | список ошибок полей, пример ниже |

`422` на `amount: "0"` и `currency: "GBP"`:

```json
{
  "detail": [
    {"type": "greater_than", "loc": ["body", "amount"], "msg": "Input should be greater than 0", "input": "0", "ctx": {"gt": 0}},
    {"type": "enum", "loc": ["body", "currency"], "msg": "Input should be 'RUB', 'USD' or 'EUR'", "input": "GBP", "ctx": {"expected": "'RUB', 'USD' or 'EUR'"}}
  ]
}
```

### Webhook

После обработки сервис отправляет `POST` на `webhook_url` с полями `payment_id`, `status`, `processed_at`, `failure_reason`. Успешная доставка: ответ `2xx`. Редиректы не выполняются. Доставка «хотя бы один раз»: отсеивайте повторы по `X-Webhook-Id`.

Проверка подписи: посчитайте HMAC-SHA256 от строки `<X-Webhook-Timestamp>.<тело>` на секрете `WEBHOOK_SECRET` и сравните с `X-Webhook-Signature` без префикса `sha256=`. Правила: [docs/architecture.md](docs/architecture.md), связь 11.

Пример доставки, как её принял демо-получатель:

```http
POST /webhook
Content-Type: application/json
X-Webhook-Id: 62105066-cf7f-41ef-b688-2740a3ad7f39
X-Webhook-Timestamp: 1797792139
X-Webhook-Signature: sha256=c90ba461b19bc33c4aea9748b93ceff1db17e3de6c7f79a6d3f786a54a153a68

{"payment_id":"62105066-cf7f-41ef-b688-2740a3ad7f39","status":"succeeded","processed_at":"2026-12-20T18:42:19.688235Z","failure_reason":null}
```

Тело без пробелов: подпись считается по точным байтам тела.

Проверка подписи на Python:

```python
expected = hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
valid = hmac.compare_digest(f"sha256={expected}", signature)
```

Что получатель принял, видно с хоста: `http://localhost:8081/webhooks/<payment_id>`, или изнутри сети compose: `http://webhook-receiver:8080/webhooks/<payment_id>`.

## Как проверить повторы и DLQ

Тестовый приёмник webhook поднимается вместе с сервисом: в `.env` задано `COMPOSE_PROFILES=demo` ([ADR-0029](docs/adr/0029-demo-receiver-by-default.md)). Его адрес внутри сети compose: `http://webhook-receiver:8080/webhook` (`RECEIVER_SERVICE_HOST`, `RECEIVER_PORT`). Режим ответа задаёт `RECEIVER_FAIL_MODE` в `.env` или в команде `make app-up RECEIVER_FAIL_MODE=...`: `off` отвечает `200`, `always` всегда `500`, `first` отвечает `500` на первую доставку каждого платежа, `random` отвечает `500` на долю `RECEIVER_FAIL_RATE` доставок. Очереди видны в management UI RabbitMQ на порту `RABBITMQ_UI_HOST_PORT` хоста.

Как посмотреть и перенести сообщения DLQ: раздел «RabbitMQ: очереди и DLQ».

**Повтор, затем успех.**

```bash
make app-up RECEIVER_FAIL_MODE=first && make app-simulate; make app-logs-since; make app-down
```

В сводке имитатора у каждого платежа 2 доставки webhook. Путь одного платежа по логу `runs/app-logs-since/latest.log`, время UTC:

| Время | Событие в логе | Что произошло |
|---|---|---|
| 16:42:49.068 | `message.received`, `attempt=1` | consumer взял сообщение |
| 16:42:51.112 | `gateway.charged` | эмулятор шлюза ответил через 2 сек |
| 16:42:51.127 | `payment.status_set` | статус и `processed_at` записаны |
| 16:42:51.138 | `webhook.received`, `answered=500` | получатель отказал |
| 16:42:51.145 | `retry.scheduled`, `target=payments.new.retry.1s` | сообщение в retry-очереди, исходное подтверждено |
| 16:42:52.146 | `message.received`, `attempt=2` | через 1 сек TTL вернул сообщение; шлюз не вызывается, статус уже записан |
| 16:42:52.153 | `webhook.received`, `answered=200`; `webhook.sent` | webhook доставлен |
| 16:42:52.157 | `payment.processed` | `webhook_sent_at` записан, `ack` |

**3 попытки, затем DLQ.** С `make app-up RECEIVER_FAIL_MODE=always` каждое сообщение проходит попытки 1, 2, 3 с паузами 1 и 2 сек, затем `retry.dead_lettered` и `payments.new.dlq`. Статус платежа уже записан, `webhook_sent_at` пуст. `make app-check-broker` покажет число сообщений в DLQ. Тот же путь с переносом из DLQ проверяет `make test-integration`.

После проверки `make app-up` без переменных вернёт режим из `.env`.

## Тесты

Всё запускается в Docker ([ADR-0030](docs/adr/0030-tests-and-load.md)). Сначала собрать образ с dev-зависимостями: `make test-build`.

| Команда | Что проверяет | Нужно окружение |
|---|---|---|
| `make test-unit` | Сервисы на фейках, подпись webhook, SSRF, повторы, валидация | нет |
| `make test-lint`, `make test-format` | `ruff`: линтер и формат | нет |
| `make test-format-apply` | `ruff format`: переписывает файлы под формат | нет |
| `make test-types` | `mypy --strict` для `app/` | нет |
| `make test-integration` | Неразобранное сообщение в DLQ, дубль сообщения, 3 попытки и перенос из DLQ | `make app-up` |
| `make app-simulate` | Смесь клиентских сценариев и сводка ([ADR-0027](docs/adr/0027-client-simulator.md)) | `make app-up` |
| `make app-load` | Ровный поток `SIMULATOR_LOAD_RATE_PER_MINUTE` платежей в минуту; цель: webhook не позже 15 сек у всех | `make app-up` |
| `make app-check`, `make app-check-broker`, `make app-check-schema` | Каркас, топология и relay, схема БД | `make app-up` |
| `make app-examples` | Настоящие запросы и ответы для примеров в README | `make app-up` |

Какой сценарий где проверяется: [docs/code-structure.md, «Покрытие сценариев»](docs/code-structure.md).

## Структура проекта

```text
app/
  api/          точка входа api: FastAPI, роутер, проверка ключа; в lifespan миграции и outbox relay
  consumer/     точка входа consumer: подписчик, повторы и DLQ, эмулятор шлюза, отправка webhook
  outbox/       цикл relay
  services/     логика: создание платежа, публикация outbox, обработка; порты и UnitOfWork
  repositories/ SQL: платежи, outbox, advisory lock
  models/       таблицы SQLAlchemy
  schemas/      тела запросов и ответов, событие, webhook
  migrations/   Alembic
  core/         настройки, БД, брокер и топология, логи, healthcheck
  demo/         демо-получатель webhook и демо-страница «Клиент» и «Админ»
tests/          unit на фейках, integration против compose
scripts/        обёртка make, проверки, имитатор клиентов и нагрузка
```

Слои и правило зависимостей: [docs/code-structure.md](docs/code-structure.md).

## Вне объёма

Список и поиск платежей в API, отмена, возврат ([ADR-0009](docs/adr/0009-scope-and-targets.md)). Вкладка «Админ» демо-страницы показывает платежи, читая БД напрямую: это демо-инструмент, не часть API.

## Известные ограничения

- Повтор после сбоя может дать другой результат эмулятора шлюза. С реальным шлюзом нужен его ключ идемпотентности ([ADR-0017](docs/adr/0017-gateway-rerun-limitation.md)).
- Платёж, чьё сообщение ушло в DLQ до записи статуса, остаётся `pending` до ручного переноса сообщения ([ADR-0018](docs/adr/0018-dlq-handling.md)).
- Записи outbox и платежи не удаляются ([ADR-0014](docs/adr/0014-indexes-and-retention.md)).
- Метрик нет ([ADR-0021](docs/adr/0021-operations.md)).
- `/docs` и `/openapi.json` открыты без ключа ([ADR-0010](docs/adr/0010-api-conventions.md)).
- Проверка SSRF не защищает от DNS rebinding ([ADR-0019](docs/adr/0019-webhook-delivery.md)).
- API-ключ меняется только перезапуском api ([ADR-0013](docs/adr/0013-api-key-rotation.md)).
- Демо-получатель хранит доставки в памяти: после перезапуска контейнера история пропадает ([ADR-0029](docs/adr/0029-demo-receiver-by-default.md)).
- Вкладка «Админ» открыта без входа. Безопасно только локально: порт на `127.0.0.1`, в проде профиль `demo` не включается ([ADR-0031](docs/adr/0031-demo-page.md)).
- Платежи `failed`, обработанные до миграции `0002`, остаются без `failure_reason` ([ADR-0032](docs/adr/0032-failure-reason.md)).

## Документация

Каждый факт описан полностью только в одном файле, другие файлы ставят на него ссылку. Причины решений описаны только в ADR ([ADR-0002](docs/adr/0002-documentation-structure.md)).

| Файл | Что в нём |
|---|---|
| [docs/payment_service1.pdf](docs/payment_service1.pdf) | ТЗ, главный источник требований |
| [docs/architecture.md](docs/architecture.md) | Компоненты и связи, контракт API, валидация, модель данных, топология RabbitMQ, правила обработки, повторов и webhook |
| [docs/sequences.md](docs/sequences.md) | Порядок шагов во времени и сценарии |
| [docs/deployment.md](docs/deployment.md) | Сервисы docker-compose, порты, порядок старта, миграции, объявление топологии, переменные окружения |
| [docs/code-structure.md](docs/code-structure.md) | Пакеты и слои, модули компонентов, точки входа, транзакции и блокировки в коде, инструменты |
| [docs/design-questions.md](docs/design-questions.md) | Вопросы проектирования: на какие ответило ТЗ, на какие мы, где ответ |
| [docs/adr/](docs/adr/README.md) | Почему приняты решения, которых нет в ТЗ |
| [spikes/](spikes/README.md) | Проверки технических рисков до реализации |
| [Makefile](Makefile) | Все команды; `make` без аргументов показывает список |

Правила:

- Приоритет при противоречии: ТЗ, затем architecture.md, затем остальные документы.
- Решение, которого нет в ТЗ, помечается «решение, не из ТЗ», выбранное прочтение неоднозначного места ТЗ помечается «трактовка ТЗ». Для решений с 2026-12-20 рядом стоит ссылка на ADR.
- Новое решение: ADR, правка документа, которому принадлежит факт, обновление [docs/design-questions.md](docs/design-questions.md).
