# Сценарии сервиса процессинга платежей (sequence diagrams)

> **Область файла:** порядок шагов во времени и сценарии. Правила, по которым выполняется каждый шаг (коды ответов, валидация, ветки обработки, очереди, задержки), описаны в [architecture.md](architecture.md), здесь на них только ссылки. Правила ведения документов: [README](../README.md#документация).

Две диаграммы покрывают все 16 сценариев: синхронный API и асинхронную обработку. На стрелках только номера шагов. Что происходит на каждом шаге, описано в блоке «Шаги» под диаграммой. Сценарии в разделе «Сценарии» ссылаются на эти номера. Блоки сворачиваются по клику на заголовок.

## Диаграмма A. API: создание и получение платежа

```mermaid
sequenceDiagram
  participant C as Клиент
  participant R as Payments Router
  participant A as Auth
  participant S as Payments Service Layer
  participant DB as PostgreSQL

  C->>R: 1
  R->>A: 2
  alt ключ неверный
    R-->>C: 3
  else POST
    R->>R: 4
    alt невалидный
      R-->>C: 5
    else валидный
      R->>S: 6
      S->>DB: 7
      alt не найден
        S->>DB: 8
        alt вставка прошла
          R-->>C: 9
        else гонка
          S->>DB: 10
        end
      else найден, поля совпадают
        R-->>C: 11
      else найден, поля отличаются
        R-->>C: 12
      end
    end
  else GET
    R->>S: 13
    S->>DB: 14
    alt найден
      R-->>C: 15
    else нет
      R-->>C: 16
    end
  end
```

<details>
<summary><strong>Шаги диаграммы A: 16 шагов</strong></summary>

Ответы клиенту на диаграмме отдаёт Payments Router. Результат от Payments Service Layer возвращается в Router без отдельной стрелки. Номера связей в скобках ведут в раздел «Связи» architecture.md.

| № | Откуда → куда | Что происходит |
|---|---|---|
| 1 | Клиент → Router | HTTP-запрос на создание или чтение платежа (связь 1) |
| 2 | Router → Auth | Проверка `X-API-Key` (связь 2) |
| 3 | Router → Клиент | Ошибка аутентификации (связь 2) |
| 4 | Router → Router | Валидация `POST` (связь 3) |
| 5 | Router → Клиент | Ошибка валидации (связь 3) |
| 6 | Router → Service Layer | Создать платёж с `Idempotency-Key` |
| 7 | Service Layer → PostgreSQL | Поиск платежа по `idempotency_key` (связь 4) |
| 8 | Service Layer → PostgreSQL | Платёж не найден: платёж и outbox в одной транзакции (связь 4) |
| 9 | Router → Клиент | Платёж создан (связь 1) |
| 10 | Service Layer → PostgreSQL | Гонка: повторный поиск по `idempotency_key`, дальше шаг 11 или 12 (связь 4) |
| 11 | Router → Клиент | Существующий платёж, поля совпадают (связь 4) |
| 12 | Router → Клиент | Конфликт: поля отличаются (связь 4) |
| 13 | Router → Service Layer | Получить платёж |
| 14 | Service Layer → PostgreSQL | Поиск платежа по `payment_id` (связь 4) |
| 15 | Router → Клиент | Детали платежа (связь 1) |
| 16 | Router → Клиент | Платежа нет (связь 4) |

</details>

## Диаграмма B. Асинхронная обработка: outbox, consumer, повторы, DLQ

```mermaid
sequenceDiagram
  participant O as Outbox Relay
  participant DB as PostgreSQL
  participant MQ as RabbitMQ
  participant H as Payment Handler
  participant C as Клиент (webhook_url)

  loop по интервалу
    O->>DB: 1
    O->>MQ: 2
    MQ-->>O: 3
    O->>DB: 4
  end

  MQ->>H: 5
  alt не разобрано
    H->>MQ: 6
    MQ->>MQ: 7
  else разобрано
    H->>DB: 8
    H->>DB: 9
    alt webhook уже доставлен
      H->>MQ: 10
    else webhook не доставлен
      opt pending
        H->>H: 11
        H->>DB: 12
      end
      H->>C: 13
      alt 2xx
        H->>DB: 14
        H->>MQ: 15
      else ошибка
        alt попытка 1 или 2
          H->>MQ: 16
        else попытка 3
          H->>MQ: 17
        end
        alt confirm
          H->>MQ: 18
          MQ->>MQ: 19
        else нет confirm
          H->>MQ: 20
        end
      end
    end
    H->>DB: 21
  end
```

<details>
<summary><strong>Шаги диаграммы B: 21 шаг</strong></summary>

Payment Handler на диаграмме включает свои модули: Gateway Emulator (шаг 11), Webhook Sender (шаг 13) и Retry / DLQ Policy (шаги 16-17). По ТЗ это один обработчик, поэтому отдельных участников для модулей нет. Номера связей в скобках ведут в раздел «Связи» architecture.md.

| № | Откуда → куда | Что происходит |
|---|---|---|
| 1 | Relay → PostgreSQL | Забрать пачку неопубликованных записей outbox (связь 5) |
| 2 | Relay → RabbitMQ | Публикация события (связь 6) |
| 3 | RabbitMQ → Relay | Publisher confirm (связь 6) |
| 4 | Relay → PostgreSQL | `SET published_at`, `COMMIT`. Если relay упал до `COMMIT`, событие уйдёт повторно (S14) |
| 5 | RabbitMQ → Handler | Доставка сообщения из `payments.new` (связь 7) |
| 6 | Handler → RabbitMQ | Сообщение не удалось разобрать: `reject` (связь 12) |
| 7 | RabbitMQ → RabbitMQ | DLX перекладывает сообщение в DLQ (связь 12) |
| 8 | Handler → PostgreSQL | Взять advisory lock на платёж. Дубль того же платежа ждёт здесь (связь 8) |
| 9 | Handler → PostgreSQL | Прочитать платёж и выбрать ветку (связь 8) |
| 10 | Handler → RabbitMQ | Webhook уже доставлен: `ack` без действий (связь 8) |
| 11 | Handler → Handler | Только для `pending`: провести платёж через Gateway Emulator (связь 9) |
| 12 | Handler → PostgreSQL | Записать `status` и `processed_at`, `COMMIT` (связь 8) |
| 13 | Handler → Клиент | Отправить webhook (связь 11) |
| 14 | Handler → PostgreSQL | Успех отправки: записать `webhook_sent_at` (связь 8) |
| 15 | Handler → RabbitMQ | `ack` (связь 7) |
| 16 | Handler → RabbitMQ | Ошибка на шагах 8–14 или таймаут обработки, попытка 1 или 2: публикация в retry-очередь следующей попытки (связи 12, 13) |
| 17 | Handler → RabbitMQ | Ошибка на попытке 3: публикация в DLQ (связь 13) |
| 18 | Handler → RabbitMQ | Брокер подтвердил публикацию: `ack` исходного сообщения (связь 13) |
| 19 | RabbitMQ → RabbitMQ | Только для retry: TTL истёк, сообщение возвращается в `payments.new`, снова шаг 5 (связь 14) |
| 20 | Handler → RabbitMQ | Подтверждения нет: `nack` с `requeue=true`, снова шаг 5 (связь 13) |
| 21 | Handler → PostgreSQL | Снять advisory lock, если он взят на шаге 8 (связь 8) |

</details>

## Сценарии

### Из ТЗ

<details>
<summary><strong>S1. Создание платежа: 202, платёж pending + outbox. Диаграмма A, шаги 1-2, 4, 6-9</strong></summary>

- Ключ верный, запрос валидный, платежа с таким `Idempotency-Key` нет.
- Платёж и событие в outbox пишутся в одной транзакции (шаг 8), клиент получает `202 Accepted` (шаг 9).

</details>

<details>
<summary><strong>S2. Повтор POST с тем же ключом и теми же полями: 202, дубля нет. Диаграмма A, шаги 1-2, 4, 6-7, 11</strong></summary>

- Платёж с таким `Idempotency-Key` уже есть, поля запроса совпадают. Новый платёж не создаётся ([ADR-0007](adr/0007-idempotency-key-replay.md)).

</details>

<details>
<summary><strong>S3. Получение платежа: 200. Диаграмма A, шаги 1-2, 13-15</strong></summary>

- Клиент получает детальную информацию о платеже.

</details>

<details>
<summary><strong>S4. Неверный или пустой X-API-Key: 401. Диаграмма A, шаги 1-3</strong></summary>

- Проверка одна для всех эндпоинтов.

</details>

<details>
<summary><strong>S5. Публикация события через outbox. Диаграмма B, шаги 1-4</strong></summary>

- Relay по интервалу забирает неопубликованные записи, публикует их, ждёт подтверждения от брокера и ставит `published_at`.

</details>

<details>
<summary><strong>S6. Обработка, успех: succeeded + webhook. Диаграмма B, шаги 5, 8-15, 21</strong></summary>

- Платёж в `pending`. Эмулятор вернул успех (шаг 11), handler коммитит `succeeded` (шаг 12), шлёт webhook (шаг 13), клиент ответил `2xx`.
- Handler пишет `webhook_sent_at` (шаг 14) и подтверждает сообщение (шаг 15).

</details>

<details>
<summary><strong>S7. Обработка, ошибка шлюза: failed + webhook. Диаграмма B, шаги 5, 8-15, 21</strong></summary>

- Те же шаги, что в S6, но эмулятор вернул ошибку: статус `failed`, повтора нет ([ADR-0005](adr/0005-gateway-error-is-failed.md)).

</details>

<details>
<summary><strong>S8. Webhook не доставлен, повтор с задержкой, затем успех. Диаграмма B, шаги 5, 8-13, 16, 18-19, 21, затем 5, 8-9, 13-15, 21</strong></summary>

- Клиент ответил не `2xx` или недоступен. Сообщение уходит в retry-очередь (шаг 16), после подтверждения `ack` (шаг 18).
- По истечении TTL брокер возвращает сообщение в `payments.new` (шаг 19).
- При повторе статус уже итоговый: шаги 11-12 пропускаются, handler только шлёт webhook.

</details>

<details>
<summary><strong>S9. 3 попытки исчерпаны: DLQ. Диаграмма B, шаги 17-18</strong></summary>

- Третья попытка снова неудачна: сообщение публикуется в DLQ (шаг 17), после подтверждения `ack` (шаг 18). Шаг 19 не выполняется.

</details>

### Из наших решений

<details>
<summary><strong>S10. Тот же ключ, другие поля: 409. Диаграмма A, шаги 1-2, 4, 6-7, 12</strong></summary>

- Платёж с таким `Idempotency-Key` есть, но поля запроса отличаются. Платёж не создаётся ([ADR-0007](adr/0007-idempotency-key-replay.md)).

</details>

<details>
<summary><strong>S11. Невалидный запрос: 422. Диаграмма A, шаги 1-2, 4-5</strong></summary>

- Нарушено правило валидации, например валюта не из `RUB`, `USD`, `EUR`.

</details>

<details>
<summary><strong>S12. GET несуществующего платежа: 404. Диаграмма A, шаги 1-2, 13-14, 16</strong></summary>

- Платежа с таким `payment_id` нет или `payment_id` неверного формата.

</details>

<details>
<summary><strong>S13. Гонка двух POST с одним ключом. Диаграмма A, шаги 8, 10, затем 11 или 12</strong></summary>

- Оба запроса не нашли платёж (шаг 7) и пытаются вставить (шаг 8). Второй получает нарушение уникальности, перечитывает платёж (шаг 10) и отвечает как в S2 или S10 ([ADR-0007](adr/0007-idempotency-key-replay.md)).

</details>

<details>
<summary><strong>S14. Дубль сообщения от relay: ждёт lock, идёт по состоянию платежа. Диаграмма B, шаг 4, затем шаги 8-15</strong></summary>

- Relay упал до `COMMIT`, событие опубликовано дважды.
- Дубль ждёт advisory lock (шаг 8), затем читает платёж (шаг 9) и идёт по ветке для его текущего состояния ([ADR-0006](adr/0006-advisory-lock-in-consumer.md)):
  - webhook уже доставлен: шаг 10. Обычный случай.
  - статус итоговый, webhook не доставлен: шаги 13-15.
  - статус `pending`, первая обработка упала до записи статуса: шаги 11-15.

</details>

<details>
<summary><strong>S15. Сообщение не удалось разобрать: сразу в DLQ. Диаграмма B, шаги 5-7</strong></summary>

- Handler отклоняет сообщение (шаг 6), брокер перекладывает его в DLQ (шаг 7). Повторов нет ([ADR-0008](adr/0008-unparseable-message-to-dlq.md)).

</details>

<details>
<summary><strong>S16. Брокер не подтвердил публикацию в retry или DLQ: nack. Диаграмма B, шаги 16 или 17, затем 20</strong></summary>

- Handler делает `nack` (шаг 20). Сообщение возвращается в `payments.new` с тем же номером попытки.

</details>
