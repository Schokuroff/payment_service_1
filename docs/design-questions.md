# Вопросы проектирования сервиса

Общие вопросы, на которые нужно ответить при проектировании сервиса, разбиты по блокам. Таблица показывает, кто ответил на каждый вопрос.

| Колонка | Что значит |
|---|---|
| **ТЗ** | ✓ если ответ задан в ТЗ |
| **Мы** | ✓ если ТЗ не отвечает или отвечает частично и ответ приняли мы. Решения с 2026-12-20 и ключевые решения до этой даты описаны в ADR |
| **Где ответ** | ссылка на ТЗ, ADR или раздел документа, которому принадлежит ответ |

Галочки в обеих колонках значат, что ТЗ задаёт основу, а детали решили мы. Строка без галочек означает, что вопрос открыт.

Номера вопросов постоянные: их не меняют и не переиспользуют, новый вопрос получает следующий номер в своём блоке. Когда открытый вопрос решён, нужно записать ADR в [adr/](adr/README.md), обновить документ, которому принадлежит ответ, и заполнить строку здесь.

Сводка: 124 вопроса. Только ТЗ: 32. Только мы: 90. ТЗ и мы: 2. Открыто: 0.

## 1. Назначение и границы

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 1.1 | Что делает сервис? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, схема](architecture.md) |
| 1.2 | Кто клиенты сервиса? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, «Элементы»](architecture.md) |
| 1.3 | С какими внешними системами сервис взаимодействует? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, «Элементы»](architecture.md) |
| 1.4 | Что не входит в объём (отмена, возврат, список платежей)? |  | ✓ | [ADR-0009](adr/0009-scope-and-targets.md), [arch, «Границы и цели»](architecture.md) |
| 1.5 | Какая ожидаемая нагрузка (запросов в секунду, платежей в сутки)? |  | ✓ | [ADR-0009](adr/0009-scope-and-targets.md), [arch, «Границы и цели»](architecture.md) |
| 1.6 | За какое время платёж должен быть обработан? |  | ✓ | [ADR-0009](adr/0009-scope-and-targets.md), [arch, «Границы и цели»](architecture.md) |

## 2. API: контракт

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 2.1 | Какие эндпоинты и методы? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связь 1](architecture.md) |
| 2.2 | Как версионируется API? | ✓ |  | [ТЗ](payment_service1.pdf): префикс `/api/v1` |
| 2.3 | Какие поля в теле запроса на создание? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связь 1](architecture.md) |
| 2.4 | Какие поля в ответе на создание? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связь 1](architecture.md) |
| 2.5 | Какой код ответа на создание? | ✓ |  | [ТЗ](payment_service1.pdf) |
| 2.6 | Какие поля в ответе на чтение? |  | ✓ | [arch, связь 1](architecture.md) |
| 2.7 | Какой код ответа на чтение? |  | ✓ | [arch, связь 1](architecture.md) |
| 2.8 | Что отвечать, если платежа нет? |  | ✓ | [arch, связь 4](architecture.md) |
| 2.9 | Что отвечать на невалидный запрос? |  | ✓ | [arch, связь 3](architecture.md) |
| 2.10 | Какой формат тела у ответа с ошибкой? |  | ✓ | [ADR-0010](adr/0010-api-conventions.md), [arch, связь 1](architecture.md) |
| 2.11 | Какой формат у `payment_id`, кто его генерирует? |  | ✓ | [arch, «Данные»](architecture.md), [code, «Транзакции и блокировки»](code-structure.md) |
| 2.12 | В каком виде отдавать сумму в JSON? |  | ✓ | [arch, связь 1](architecture.md) |
| 2.13 | В каком формате и часовом поясе отдавать даты? |  | ✓ | [ADR-0010](adr/0010-api-conventions.md), [arch, связь 1](architecture.md) |
| 2.14 | Нужны ли список платежей, поиск, пагинация? |  | ✓ | [ADR-0009](adr/0009-scope-and-targets.md), [arch, «Границы и цели»](architecture.md) |
| 2.15 | Публиковать ли OpenAPI-схему и `/docs`? |  | ✓ | [ADR-0010](adr/0010-api-conventions.md), [arch, связь 2](architecture.md) |

## 3. Валидация входных данных

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 3.1 | Какие валюты допустимы? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связь 3](architecture.md) |
| 3.2 | Какой тип у суммы? | ✓ |  | [ТЗ](payment_service1.pdf) |
| 3.3 | Какие ограничения у суммы: знак, число знаков после запятой? |  | ✓ | [arch, связь 3](architecture.md) |
| 3.4 | Какая максимальная сумма? |  | ✓ | [ADR-0011](adr/0011-field-validation-and-storage.md), [arch, связь 3](architecture.md) |
| 3.5 | Обязательно ли описание, какая максимальная длина? |  | ✓ | [ADR-0011](adr/0011-field-validation-and-storage.md), [arch, связь 3](architecture.md) |
| 3.6 | Обязательны ли метаданные? |  | ✓ | [arch, связь 3](architecture.md) |
| 3.7 | Есть ли ограничение на размер и вложенность метаданных? |  | ✓ | [ADR-0011](adr/0011-field-validation-and-storage.md), [arch, связь 3](architecture.md) |
| 3.8 | Какой формат у `webhook_url`? |  | ✓ | [arch, связь 3](architecture.md) |
| 3.9 | Обязателен ли `Idempotency-Key`? | ✓ |  | [ТЗ](payment_service1.pdf) |
| 3.10 | Какие формат и максимальная длина у `Idempotency-Key`? |  | ✓ | [ADR-0011](adr/0011-field-validation-and-storage.md), [arch, связь 3](architecture.md) |

## 4. Аутентификация и доступ

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 4.1 | Каким способом клиент аутентифицируется? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связь 2](architecture.md) |
| 4.2 | Какие эндпоинты требуют аутентификации? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связь 2](architecture.md) |
| 4.3 | Что отвечать без ключа или с неверным ключом? |  | ✓ | [arch, связь 2](architecture.md) |
| 4.4 | Где хранится ключ? |  | ✓ | [deploy, «Переменные окружения»](deployment.md) |
| 4.5 | Один ключ на всех или ключ на каждого клиента? | ✓ |  | [ТЗ](payment_service1.pdf): один статический ключ |
| 4.6 | Как менять ключ без простоя? |  | ✓ | [ADR-0013](adr/0013-api-key-rotation.md), [deploy, «Переменные окружения»](deployment.md) |
| 4.7 | Закрывать ли ключом служебные пути (`/docs`, `/openapi.json`)? |  | ✓ | [ADR-0010](adr/0010-api-conventions.md) (трактовка ТЗ), [arch, связь 2](architecture.md) |

## 5. Модель данных

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 5.1 | Какие поля у платежа? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, «Данные»](architecture.md) |
| 5.2 | Какие статусы у платежа? | ✓ |  | [ТЗ](payment_service1.pdf) |
| 5.3 | Какие переходы между статусами допустимы? |  | ✓ | [arch, связи 8, 9](architecture.md) |
| 5.4 | Какой тип у идентификатора платежа? |  | ✓ | [arch, «Данные»](architecture.md) |
| 5.5 | Какой тип колонки у суммы (точность, масштаб)? |  | ✓ | [ADR-0011](adr/0011-field-validation-and-storage.md), [arch, «Данные»](architecture.md) |
| 5.6 | Как хранить время: тип колонки, часовой пояс? |  | ✓ | [ADR-0010](adr/0010-api-conventions.md), [arch, «Данные»](architecture.md) |
| 5.7 | Какие таблицы нужны? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, «Данные»](architecture.md) |
| 5.8 | Какие поля у таблицы outbox? |  | ✓ | [arch, «Данные»](architecture.md) |
| 5.9 | Какие служебные поля нужны (например, отметка доставки webhook)? |  | ✓ | [ADR-0006](adr/0006-advisory-lock-in-consumer.md), [arch, «Данные»](architecture.md) |
| 5.10 | Какие ограничения уникальности? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, «Данные»](architecture.md) |
| 5.11 | Какие ещё индексы нужны? |  | ✓ | [ADR-0014](adr/0014-indexes-and-retention.md), [arch, «Данные»](architecture.md) |
| 5.12 | Сколько хранить данные, нужна ли очистка? |  | ✓ | [ADR-0014](adr/0014-indexes-and-retention.md), [arch, «Данные»](architecture.md) |

## 6. Идемпотентность

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 6.1 | Каким механизмом защищаться от дублей? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связь 4](architecture.md) |
| 6.2 | Что отвечать на повтор с тем же ключом и теми же полями? |  | ✓ | [ADR-0007](adr/0007-idempotency-key-replay.md), [arch, связь 4](architecture.md) |
| 6.3 | Что отвечать на тот же ключ с другими полями? |  | ✓ | [ADR-0007](adr/0007-idempotency-key-replay.md), [arch, связь 4](architecture.md) |
| 6.4 | Как сравнивать поля: `100` и `100.00`, порядок ключей в метаданных? |  | ✓ | [ADR-0012](adr/0012-idempotency-key-rules.md), [arch, связь 4](architecture.md) |
| 6.5 | Что делать при гонке параллельных запросов с одним ключом? |  | ✓ | [ADR-0007](adr/0007-idempotency-key-replay.md), [arch, связь 4](architecture.md) |
| 6.6 | Сколько живёт ключ? |  | ✓ | [ADR-0012](adr/0012-idempotency-key-rules.md), [arch, связь 4](architecture.md) |
| 6.7 | Ключ уникален глобально или в пределах клиента? |  | ✓ | [ADR-0012](adr/0012-idempotency-key-rules.md), [arch, связь 4](architecture.md) |

## 7. Брокер и сообщения

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 7.1 | Какой брокер? | ✓ |  | [ТЗ](payment_service1.pdf) |
| 7.2 | Как называется очередь новых платежей? | ✓ |  | [ТЗ](payment_service1.pdf) |
| 7.3 | Какие exchange, тип exchange, routing key? |  | ✓ | [arch, «Брокер»](architecture.md) |
| 7.4 | Что лежит в теле сообщения? |  | ✓ | [ADR-0015](adr/0015-message-format.md), [arch, связь 6](architecture.md) |
| 7.5 | Как consumer подтверждает сообщения (ack, nack, reject)? |  | ✓ | [arch, связь 7](architecture.md) |
| 7.6 | Сколько сообщений consumer обрабатывает параллельно (prefetch)? |  | ✓ | [ADR-0016](adr/0016-consumer-concurrency-and-timeout.md), [arch, связь 7](architecture.md) |
| 7.7 | Сколько экземпляров consumer? | ✓ |  | [ТЗ](payment_service1.pdf), [deploy, связь 4](deployment.md) |
| 7.8 | Кто и когда объявляет очереди и exchange? |  | ✓ | [deploy, «Топология RabbitMQ»](deployment.md) |
| 7.9 | Durable ли очереди, persistent ли сообщения? |  | ✓ | [arch, «Брокер»](architecture.md) |

## 8. Гарантии публикации событий

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 8.1 | Как гарантировать, что событие о платеже будет опубликовано? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связи 4–6](architecture.md) |
| 8.2 | Где работает outbox relay? |  | ✓ | [ADR-0003](adr/0003-outbox-relay-in-api.md), [arch, связь 5](architecture.md) |
| 8.3 | Как relay выбирает записи: интервал, пачка, блокировка? |  | ✓ | [arch, связь 5](architecture.md) |
| 8.4 | Как relay узнаёт, что брокер принял сообщение? |  | ✓ | [arch, связь 6](architecture.md) |
| 8.5 | Что если событие опубликовано дважды? |  | ✓ | [ADR-0006](adr/0006-advisory-lock-in-consumer.md), [arch, связь 6](architecture.md) |
| 8.6 | Чистить ли опубликованные записи outbox? |  | ✓ | [ADR-0014](adr/0014-indexes-and-retention.md), [arch, «Данные»](architecture.md) |

## 9. Обработка платежа

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 9.1 | Как эмулировать шлюз: время, доля успехов? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связь 9](architecture.md) |
| 9.2 | Ошибка шлюза это статус `failed` или повод для повтора? |  | ✓ | [ADR-0005](adr/0005-gateway-error-is-failed.md) (трактовка ТЗ), [arch, связь 9](architecture.md) |
| 9.3 | В каком порядке шаги обработки? | ✓ |  | [ТЗ](payment_service1.pdf), [seq, диаграмма B](sequences.md) |
| 9.4 | Когда ставится дата обработки? |  | ✓ | [arch, связь 8](architecture.md) |
| 9.5 | Как не провести платёж дважды? |  | ✓ | [ADR-0006](adr/0006-advisory-lock-in-consumer.md), [arch, связь 8](architecture.md) |
| 9.6 | Допустимо ли, что после сбоя до записи статуса шлюз даст другой результат? |  | ✓ | [ADR-0017](adr/0017-gateway-rerun-limitation.md), [arch, связь 9](architecture.md) |
| 9.7 | Есть ли ограничение на общее время обработки сообщения? |  | ✓ | [ADR-0016](adr/0016-consumer-concurrency-and-timeout.md), [arch, связь 12](architecture.md) |
| 9.8 | Как клиент узнаёт причину `failed`? |  | ✓ | [ADR-0032](adr/0032-failure-reason.md), [arch, связь 11](architecture.md) |

## 10. Ошибки, повторы, DLQ

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 10.1 | Какие ошибки повторять? | ✓ | ✓ | [ТЗ](payment_service1.pdf): ошибки отправки; остальное [ADR-0005](adr/0005-gateway-error-is-failed.md), [arch, связь 12](architecture.md) |
| 10.2 | Сколько попыток? | ✓ |  | [ТЗ](payment_service1.pdf) |
| 10.3 | «3 попытки» это всего 3 или первая плюс 3 повтора? |  | ✓ | [ADR-0004](adr/0004-retry-via-ttl-queues.md) (трактовка ТЗ), [arch, связь 13](architecture.md) |
| 10.4 | Какие задержки между попытками? | ✓ | ✓ | [ТЗ](payment_service1.pdf): экспоненциальные; значения [ADR-0004](adr/0004-retry-via-ttl-queues.md), [arch, связь 13](architecture.md) |
| 10.5 | Каким механизмом делать задержку? |  | ✓ | [ADR-0004](adr/0004-retry-via-ttl-queues.md), [arch, «Брокер»](architecture.md) |
| 10.6 | Где хранится номер попытки? |  | ✓ | [ADR-0004](adr/0004-retry-via-ttl-queues.md), [arch, связь 12](architecture.md) |
| 10.7 | Что отправляется в DLQ? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, «Брокер»](architecture.md) |
| 10.8 | Что делать с сообщением, которое не удалось разобрать? |  | ✓ | [ADR-0008](adr/0008-unparseable-message-to-dlq.md) (трактовка ТЗ), [arch, связь 12](architecture.md) |
| 10.9 | Что если брокер не подтвердил публикацию в retry-очередь или DLQ? |  | ✓ | [arch, связь 13](architecture.md) |
| 10.10 | Как разбирать и переотправлять сообщения из DLQ? |  | ✓ | [ADR-0018](adr/0018-dlq-handling.md), [arch, связь 13](architecture.md) |
| 10.11 | Что с платежом, если сообщение ушло в DLQ до записи статуса? |  | ✓ | [ADR-0018](adr/0018-dlq-handling.md), [arch, связь 13](architecture.md) |

## 11. Webhook

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 11.1 | Когда отправляется webhook? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связь 8](architecture.md) |
| 11.2 | Какие поля в теле webhook? |  | ✓ | [arch, связь 11](architecture.md) |
| 11.3 | Какой ответ клиента считать успехом? |  | ✓ | [arch, связь 11](architecture.md) |
| 11.4 | Какой таймаут у запроса? |  | ✓ | [deploy, «Переменные окружения»](deployment.md) |
| 11.5 | Повторять ли отправку при ошибке? | ✓ |  | [ТЗ](payment_service1.pdf), [arch, связи 11–13](architecture.md) |
| 11.6 | Следовать ли редиректам? |  | ✓ | [ADR-0019](adr/0019-webhook-delivery.md), [arch, связь 11](architecture.md) |
| 11.7 | Подписывать ли webhook, чтобы клиент мог проверить источник? |  | ✓ | [ADR-0019](adr/0019-webhook-delivery.md), [arch, связь 11](architecture.md) |
| 11.8 | Защищаться ли от SSRF через `webhook_url`? |  | ✓ | [ADR-0019](adr/0019-webhook-delivery.md), [arch, связь 11](architecture.md) |
| 11.9 | Как клиенту отсеять повторно полученный webhook? |  | ✓ | [ADR-0019](adr/0019-webhook-delivery.md), [arch, связь 11](architecture.md) |
| 11.10 | Как проверить webhook локально из контейнера? |  | ✓ | [ADR-0020](adr/0020-demo-webhook-receiver.md), [deploy, связь 7](deployment.md) |

## 12. Развёртывание

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 12.1 | Из каких сервисов состоит окружение? | ✓ |  | [ТЗ](payment_service1.pdf), [deploy, «Сервисы»](deployment.md) |
| 12.2 | Какие образы и версии? |  | ✓ | [deploy, «Сервисы»](deployment.md) |
| 12.3 | Какие порты открыты наружу? |  | ✓ | [deploy, «Сервисы»](deployment.md) |
| 12.4 | В каком порядке стартуют сервисы, какие healthcheck? |  | ✓ | [deploy, «Порядок старта»](deployment.md) |
| 12.5 | Кто и когда запускает миграции? |  | ✓ | [deploy, «Миграции»](deployment.md) |
| 12.6 | Какие переменные окружения? |  | ✓ | [deploy, «Переменные окружения»](deployment.md) |
| 12.7 | Где хранятся секреты? |  | ✓ | [deploy, «Переменные окружения»](deployment.md) |
| 12.8 | Какие тома нужны? |  | ✓ | [deploy, «Сервисы»](deployment.md) |
| 12.9 | Нужен ли тестовый приёмник webhook для демонстрации? |  | ✓ | [ADR-0020](adr/0020-demo-webhook-receiver.md), [deploy, «Сервисы»](deployment.md) |

## 13. Эксплуатация и наблюдаемость

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 13.1 | Какой формат логов? |  | ✓ | [ADR-0021](adr/0021-operations.md), [code, «Соглашения»](code-structure.md) |
| 13.2 | Нужны ли метрики? |  | ✓ | [ADR-0021](adr/0021-operations.md), [deploy, «Эксплуатация»](deployment.md) |
| 13.3 | Как связать логи одного платежа между api и consumer? |  | ✓ | [ADR-0021](adr/0021-operations.md), [code, «Соглашения»](code-structure.md) |
| 13.4 | Нужен ли эндпоинт healthcheck? |  | ✓ | [deploy, «Порядок старта»](deployment.md) |
| 13.5 | Как сервисы останавливаются (graceful shutdown)? |  | ✓ | [ADR-0021](adr/0021-operations.md), [deploy, «Эксплуатация»](deployment.md) |
| 13.6 | Как сервисы переживают недоступность БД или брокера? |  | ✓ | [ADR-0021](adr/0021-operations.md), [deploy, «Эксплуатация»](deployment.md) |
| 13.7 | Можно ли запускать несколько экземпляров api и relay? |  | ✓ | [ADR-0003](adr/0003-outbox-relay-in-api.md), [arch, связь 5](architecture.md) |

## 14. Разработка

| № | Вопрос | ТЗ | Мы | Где ответ |
|---|---|:-:|:-:|---|
| 14.1 | Какой стек? | ✓ |  | [ТЗ](payment_service1.pdf) |
| 14.2 | Какая версия Python? |  | ✓ | [code, «Соглашения»](code-structure.md) |
| 14.3 | Какой менеджер зависимостей? |  | ✓ | [ADR-0022](adr/0022-uv-dependency-manager.md), [code, «Соглашения»](code-structure.md) |
| 14.4 | Как устроен код: пакеты, слои? |  | ✓ | [code, «Дерево пакетов»](code-structure.md) |
| 14.5 | Какие тесты и какой объём? |  | ✓ | [ADR-0030](adr/0030-tests-and-load.md), [code, «Соглашения»](code-structure.md) |
| 14.6 | Какие линтеры и проверка типов? |  | ✓ | [ADR-0030](adr/0030-tests-and-load.md), [code, «Соглашения»](code-structure.md) |
| 14.7 | Что должно быть в README? | ✓ |  | [ТЗ](payment_service1.pdf): запуск и примеры; шаблон в [README.md](../README.md) |
