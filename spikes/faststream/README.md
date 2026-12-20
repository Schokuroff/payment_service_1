# Проверка FastStream: mandatory и параллельная обработка

Проверяем два технических риска из [docs/code-structure.md](../../docs/code-structure.md), раздел «Проверить до реализации».

## Что проверяем

### Риск 1. Публикация с `mandatory`

**Зачем.** Relay ставит `published_at` только после успешной публикации (связь 6 в [architecture.md](../../docs/architecture.md)). Если сообщение некуда доставить, RabbitMQ его выбрасывает. Флаг `mandatory` просит брокер вернуть такое сообщение (`basic.return`), но publisher confirm на него всё равно положительный (`basic.ack` идёт после `basic.return`). Значит, одного confirm мало: relay должен увидеть возврат как ошибку, иначе событие потеряется.

**Вопрос:** какой вызов FastStream (или aio-pika) даёт исключение, когда сообщение вернулось из-за `mandatory`?

### Риск 2. Параллельная обработка

**Зачем.** По [ADR-0016](../../docs/adr/0016-consumer-concurrency-and-timeout.md) consumer обрабатывает до 10 сообщений одновременно. `prefetch_count=10` только разрешает брокеру отдать 10 неподтверждённых сообщений. Если FastStream вызывает handler последовательно, параллельности нет.

**Вопрос:** каким механизмом получить 10 параллельных обработок в одном подписчике с ручным подтверждением?

## План

1. **Окружение.** Всё в Docker, [docker-compose.yml](docker-compose.yml):
   - `rabbitmq`: `rabbitmq:3.13-management`, UI на порту `15673`.
   - `runner`: образ из [Dockerfile](Dockerfile), Python 3.12, зависимости из [pyproject.toml](pyproject.toml) и `uv.lock` в `/venv`. Корень репозитория смонтирован в `/repo`, имя хоста `spike`. Скрипты ходят в RabbitMQ по адресу из `RABBIT_URL`.
   - Версии записываются в результат.
2. **Исходники.** Найти в установленном FastStream параметры `mandatory`, `on_return_raises`, `max_workers` и место, где создаётся канал aio-pika.
3. **Риск 1:** [check_mandatory.py](check_mandatory.py).
   - Exchange `probe.mandatory` без привязанных очередей.
   - Публикация через `RabbitBroker.publish` с `mandatory=True` и без него: есть ли исключение.
   - Тот же вызов с `default_channel=Channel(on_return_raises=True)`.
   - Та же публикация через канал aio-pika с `on_return_raises=False` и `True`.
   - Контроль: публикация с `Channel(on_return_raises=True)` в exchange с привязанной очередью проходит без исключения, сообщение лежит в очереди.
4. **Риск 2:** [check_concurrency.py](check_concurrency.py).
   - Подписчик на очередь, `Channel(prefetch_count=10)`, handler ждёт `asyncio.sleep(2)` и пишет время начала и конца.
   - 10 сообщений. Около 2 сек на все: параллельно. Около 20 сек: последовательно.
   - Два режима подтверждения: по умолчанию и `AckPolicy.MANUAL` с `message.ack()` в конце handler.
   - После остановки подписчика в очереди нет неподтверждённых сообщений.
5. **Итог.** Записать результат ниже и ADR в `docs/adr/`. Если вывод меняет решение, обновить документ-владелец.

## Как запустить

Команды из корня репозитория, по одной, в таком порядке:

| Шаг | Команда | Что делает |
|---|---|---|
| 1 | `make spike-fs-build` | Собирает образ `runner` с зависимостями |
| 2 | `make spike-fs-versions` | Показывает версии пакетов в образе |
| 3 | `make spike-fs-up` | Поднимает RabbitMQ, ждёт healthcheck |
| 4 | `make spike-fs-source` | Ищет нужные параметры в исходниках FastStream |
| 5 | `make spike-fs-mandatory` | Риск 1: таблица случаев и вывод |
| 6 | `make spike-fs-concurrency` | Риск 2: таблица по сообщениям, статистика, вывод |
| 7 | `make spike-fs-concurrency-manual` | Риск 2 с ручным подтверждением |
| 8 | `make spike-fs-down` | Останавливает и удаляет контейнеры |

`make spike-fs-status` показывает состояние контейнеров. После правки скриптов пересобирать образ не нужно: код подключён томом. После правки зависимостей нужен `make spike-fs-build`.

Результат каждой команды пишется в `runs/<команда>/latest.log`, журнал запусков в `runs/commands.log`.

## Результат

**Итог: оба риска закрыты, FastStream подходит.** Вывод и решение: [ADR-0023](../../docs/adr/0023-faststream-publish-and-concurrency.md).

- Relay видит возврат сообщения, только если у канала `Channel(on_return_raises=True)`. Тогда `RabbitBroker.publish` поднимает `PublishError` с `NO_ROUTE`. Одного `mandatory=True` мало.
- Подписчик обрабатывает сообщения параллельно, до `prefetch_count` одновременно. Работает и с подтверждением по умолчанию, и с `AckPolicy.MANUAL`.

Прогоны 2026-12-20. Версии: faststream 0.7.9, aio-pika 10.2.7, aiormq 7.2.6, RabbitMQ 3.13, Python 3.12. Прогон 1 на хосте, прогон 2 в Docker.

**Исходники.**
- У `RabbitBroker.publish` параметр `mandatory` по умолчанию `True`.
- `on_return_raises` есть только у `Channel` (по умолчанию `False`). FastStream передаёт его в канал aio-pika (`rabbit/helpers/channel_manager.py`).
- `max_workers` у подписчика RabbitMQ нет.
- Подтверждение по умолчанию `AckPolicy.REJECT_ON_ERROR`: ack после успешного handler, reject без возврата в очередь при исключении (`rabbit/subscriber/config.py`).

**Риск 1, mandatory.**

| Случай | Исключение при `NO_ROUTE` |
|---|---|
| FastStream, `mandatory` по умолчанию | нет |
| FastStream, `mandatory=True` | нет |
| FastStream, `mandatory=True`, `default_channel=Channel(on_return_raises=True)` | `PublishError: Basic.Return(reply_code=312, reply_text='NO_ROUTE')` |
| aio-pika, `on_return_raises=False` | нет |
| aio-pika, `on_return_raises=True` | `PublishError`, `NO_ROUTE` |
| aio-pika `connect_robust`, `on_return_raises=True` | `PublishError`, `NO_ROUTE` |
| Контроль: FastStream, `Channel(on_return_raises=True)`, очередь есть | нет, 1 сообщение в очереди |

Без `on_return_raises` возврат теряется молча. С ним ошибку видно и в FastStream, и в aio-pika. Контроль показывает, что флаг не мешает обычной публикации.

**Риск 2, параллельность.** `Channel(prefetch_count=10)`, 10 сообщений, handler ждёт 2 сек.

| Подтверждение | Время на 10 | Одновременно | Не подтверждено |
|---|---|---|---|
| по умолчанию, `AckPolicy.REJECT_ON_ERROR` | 2,0 сек | 10 | 0 |
| `AckPolicy.MANUAL`, `message.ack()` в конце handler | 2,0 сек | 10 | 0 |

Отдельный механизм параллельности не нужен.

**Замечание.** Прогон 2 сначала запускался на хосте, и `check_mandatory.py` завис ещё до первого случая: процесс занимал 98% CPU, место зависания не установлено. В Docker тот же скрипт прошёл за 1,5 сек. Для защиты в скрипте остались таймаут 10 сек на случай и дамп стека через 120 сек.
