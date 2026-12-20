# ADR-0023. FastStream: публикация с on_return_raises, параллельность через prefetch канала

- **Статус:** принято
- **Дата:** 2026-12-20
- **Источник:** решение, не из ТЗ
- **Затрагивает:** architecture.md, code-structure.md
- **Дополняет:** [ADR-0003](0003-outbox-relay-in-api.md), [ADR-0016](0016-consumer-concurrency-and-timeout.md)

## Контекст

ТЗ требует RabbitMQ через FastStream. До реализации проверялись два риска ([spikes/faststream](../../spikes/faststream/README.md), faststream 0.7.9, aio-pika 10.2.7).

1. Relay ставит `published_at` только после успешной публикации (связь 6 в [architecture.md](../architecture.md)). Если сообщение некуда доставить, брокер возвращает его (`basic.return`), но publisher confirm всё равно положительный. Публикация должна поднять ошибку, иначе событие потеряется молча.
2. Consumer должен обрабатывать до 10 сообщений одновременно ([ADR-0016](0016-consumer-concurrency-and-timeout.md)). Неизвестно было, вызывает ли FastStream handler параллельно.

Результат проверки:

- `RabbitBroker.publish` с `mandatory=True` (это значение по умолчанию) ошибки не поднимает.
- С `default_channel=Channel(on_return_raises=True)` публикация поднимает `PublishError` с `NO_ROUTE`. Обычная публикация с этим флагом проходит.
- Подписчик с `Channel(prefetch_count=10)` обрабатывает 10 сообщений одновременно и с подтверждением по умолчанию, и с `AckPolicy.MANUAL`. Параметра `max_workers` у подписчика RabbitMQ нет, он и не нужен.

## Варианты

1. **FastStream с настройкой канала.** Relay и consumer используют `RabbitBroker` с `Channel(on_return_raises=True)`. Плюсы: один клиент брокера, как требует ТЗ. Минусы: поведение держится на флаге, который легко забыть; нужен тест.
2. **Relay публикует через aio-pika напрямую.** Плюсы: полный контроль. Минусы: второй клиент брокера и второе соединение в api. Проверка показала, что это не нужно.

## Решение

- Relay и consumer создают `RabbitBroker(default_channel=Channel(publisher_confirms=True, on_return_raises=True, ...))`. Публикация в `payments.new`, retry-очереди и DLQ считается успешной, только если не было исключения.
- Consumer задаёт параллельность через `Channel(prefetch_count=CONSUMER_PREFETCH)`. Отдельного механизма параллельности нет.
- Подписчик consumer работает с `AckPolicy.MANUAL`: `ack`, `nack` и `reject` handler делает сам по правилам связи 7 в [architecture.md](../architecture.md).

## Последствия

- Резервный вариант с прямой публикацией через aio-pika не нужен.
- Нужен интеграционный тест: публикация в exchange без привязанной очереди поднимает ошибку, `published_at` не ставится.
- С `AckPolicy.MANUAL` сообщение без явного ответа остаётся неподтверждённым до остановки consumer. Каждая ветка handler должна заканчиваться `ack`, `nack` или `reject`.
- Риски в [code-structure.md](../code-structure.md), раздел «Проверить до реализации», закрыты.
