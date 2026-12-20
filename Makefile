SPIKE_FS := spikes/faststream
FS_COMPOSE := docker compose -f $(SPIKE_FS)/docker-compose.yml
# -e RUN_RESULT: путь к логу от run.py; -T: без TTY, когда вывод идёт через run.py
FS_RUN := $(FS_COMPOSE) run --rm -e RUN_RESULT runner
FS_RUN_PIPE := $(FS_COMPOSE) run --rm -T runner

# Журнал: runs/commands.log. Результат: runs/<цель>/latest.log.
RUN := python3 scripts/run.py
RUN_SELF := python3 scripts/run.py --self-log

.DEFAULT_GOAL := help

.PHONY: help
help: ## Показать список команд
	@grep -E '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-30s %s\n", $$1, $$2}'

.PHONY: runs
runs: ## Последние 20 строк журнала запусков
	@tail -n 20 runs/commands.log

# --- Сервис: всё в Docker, значения переменных из .env ---

APP_COMPOSE := docker compose
TOOLS_IMAGE := payment-service-tools
# скрипты проверок подключаются томом на один запуск, в образ не входят
APP_CHECK := $(APP_COMPOSE) run --rm --no-deps -T -v "$(CURDIR)/scripts/checks:/checks:ro" --entrypoint python api

.PHONY: app-env
app-env: ## Сервис: создать .env из .env.example или дописать в .env новые переменные
	@$(RUN) $@ "python3 scripts/init_env.py"

.PHONY: app-data
app-data: ## Сервис: подготовить папку данных DATA_DIR внутри репозитория, найти старые тома Docker
	@$(RUN) $@ "python3 scripts/init_data.py"

.PHONY: app-tools
app-tools: ## Сервис: собрать образ с uv для app-lock
	@$(RUN) $@ "docker build --target tools -t $(TOOLS_IMAGE) ."

.PHONY: app-lock
app-lock: ## Сервис: обновить uv.lock по pyproject.toml (в контейнере)
	@$(RUN) $@ "docker run --rm -v \"$(CURDIR)\":/work -w /work $(TOOLS_IMAGE) uv lock"

.PHONY: app-build
app-build: ## Сервис: собрать образ api и consumer
	@$(RUN) $@ "$(APP_COMPOSE) build"

.PHONY: app-up
app-up: ## Сервис: поднять postgres, rabbitmq, api, consumer и дождаться healthcheck
	@$(RUN) $@ "$(APP_COMPOSE) up -d --wait"

.PHONY: app-ps
app-ps: ## Сервис: состояние контейнеров
	@$(RUN) $@ "$(APP_COMPOSE) ps"

.PHONY: app-logs
app-logs: ## Сервис: последние 50 строк логов каждого контейнера
	@$(RUN) $@ "$(APP_COMPOSE) logs --tail 50 --no-color"

.PHONY: app-check
app-check: ## Сервис: проверить каркас (настройки, api, БД, брокер, образ)
	@$(RUN) $@ "$(APP_CHECK) /checks/skeleton.py"

.PHONY: app-check-schema
app-check-schema: ## Сервис: проверить схему БД после миграций (таблицы, колонки, индексы, ограничения)
	@$(RUN) $@ "$(APP_CHECK) /checks/schema.py"

.PHONY: app-check-broker
app-check-broker: ## Сервис: проверить брокер, relay и consumer (топология, outbox, очереди разобраны, статусы платежей)
	@$(RUN) $@ "$(APP_CHECK) /checks/broker.py"

.PHONY: app-examples
app-examples: ## Сервис: настоящие запросы и ответы для примеров в README, webhook от демо-получателя
	@$(RUN) $@ "$(APP_CHECK) /checks/examples.py"

.PHONY: app-migrate
app-migrate: ## Сервис: применить миграции отдельно от старта api (повторный запуск ничего не меняет)
	@$(RUN) $@ "$(APP_COMPOSE) run --rm --no-deps -T api python -m app.migrations"

.PHONY: app-drop-volumes
app-drop-volumes: ## Сервис: УДАЛИТЬ старые тома Docker проекта (данные теперь в DATA_DIR)
	@$(RUN) $@ "docker volume rm payment-service_pg_data payment-service_mq_data"

.PHONY: app-load
app-load: ## Сервис: нагрузка ровным потоком (SIMULATOR_LOAD_* в .env), цель webhook не позже 15 сек; журнал в runs/app-load/
	@$(RUN) $@ "$(APP_COMPOSE) run --rm --no-deps -T --user \$$(id -u):\$$(id -g) -v \"$(CURDIR)/scripts/simulate:/simulate:ro\" -v \"$(CURDIR)/runs/app-load:/journal\" --entrypoint python api /simulate/load.py"

.PHONY: app-simulate
app-simulate: ## Сервис: имитация клиентов (SIMULATOR_* в .env); журнал запросов в runs/app-simulate/
	@$(RUN) $@ "$(APP_COMPOSE) run --rm --no-deps -T --user \$$(id -u):\$$(id -g) -v \"$(CURDIR)/scripts/simulate:/simulate:ro\" -v \"$(CURDIR)/runs/app-simulate:/journal\" --entrypoint python api /simulate/simulate.py"

.PHONY: app-logs-since
app-logs-since: ## Сервис: логи всех сервисов за последние 10 минут, для разбора прогона
	@$(RUN) $@ "$(APP_COMPOSE) logs --since 10m --no-color --timestamps"

.PHONY: app-down
app-down: ## Сервис: остановить контейнеры, данные в DATA_DIR сохраняются
	@$(RUN) $@ "$(APP_COMPOSE) down"

.PHONY: app-clean
app-clean: ## Сервис: УДАЛИТЬ данные БД и брокера из DATA_DIR (сначала make app-down)
	@$(RUN) $@ "$(APP_COMPOSE) run --rm --no-deps -T data-clean"

# --- Тесты и проверки кода, всё в Docker ---

TEST_RUN := $(APP_COMPOSE) run --rm --no-deps -T tests

.PHONY: test-build
test-build: ## Тесты: собрать образ с dev-зависимостями (pytest, ruff, mypy)
	@$(RUN) $@ "$(APP_COMPOSE) build tests"

.PHONY: test-unit
test-unit: ## Тесты: unit-тесты с фейками, без БД и брокера
	@$(RUN) $@ "$(TEST_RUN) pytest tests/unit -v"

.PHONY: test-integration
test-integration: ## Тесты: integration-тесты против поднятого compose (сначала make app-up)
	@$(RUN) $@ "$(TEST_RUN) pytest tests/integration -v"

.PHONY: test-lint
test-lint: ## Тесты: ruff check, линтер
	@$(RUN) $@ "$(TEST_RUN) ruff check ."

.PHONY: test-format
test-format: ## Тесты: ruff format --check, только показывает, что отформатировать
	@$(RUN) $@ "$(TEST_RUN) ruff format --check --diff ."

.PHONY: test-format-apply
test-format-apply: ## Тесты: ruff format, переписывает файлы репозитория; запуск от текущего пользователя
	@$(RUN) $@ "$(APP_COMPOSE) run --rm --no-deps -T --user \$$(id -u):\$$(id -g) formatter ruff format ."

.PHONY: test-types
test-types: ## Тесты: mypy, проверка типов app/
	@$(RUN) $@ "$(TEST_RUN) mypy app"

# --- Проверка FastStream (spikes/faststream), всё в Docker ---

.PHONY: spike-fs-build
spike-fs-build: ## Проверка FastStream: собрать образ со скриптами и зависимостями
	@$(RUN) $@ "$(FS_COMPOSE) build runner"

.PHONY: spike-fs-versions
spike-fs-versions: ## Проверка FastStream: версии пакетов в образе
	@$(RUN) $@ "$(FS_RUN_PIPE) uv pip list --python /venv/bin/python"

.PHONY: spike-fs-up
spike-fs-up: ## Проверка FastStream: поднять RabbitMQ (UI на порту 15673)
	@$(RUN) $@ "$(FS_COMPOSE) up -d --wait rabbitmq"

.PHONY: spike-fs-status
spike-fs-status: ## Проверка FastStream: состояние контейнеров
	@$(RUN) $@ "$(FS_COMPOSE) ps"

.PHONY: spike-fs-source
spike-fs-source: ## Проверка FastStream: найти в исходниках нужные параметры
	@$(RUN) $@ "$(FS_RUN_PIPE) grep -rnE 'on_return_raises|max_workers|ack_policy|mandatory' /venv/lib/python3.12/site-packages/faststream/rabbit --include=*.py"

.PHONY: spike-fs-mandatory
spike-fs-mandatory: ## Проверка FastStream: риск 1, публикация с mandatory
	@$(RUN_SELF) $@ "$(FS_RUN) python $(SPIKE_FS)/check_mandatory.py"

.PHONY: spike-fs-concurrency
spike-fs-concurrency: ## Проверка FastStream: риск 2, параллельная обработка
	@$(RUN_SELF) $@ "$(FS_RUN) python $(SPIKE_FS)/check_concurrency.py"

.PHONY: spike-fs-concurrency-manual
spike-fs-concurrency-manual: ## Проверка FastStream: риск 2 с ручным ack
	@$(RUN_SELF) $@ "$(FS_RUN) python $(SPIKE_FS)/check_concurrency.py --manual-ack"

.PHONY: spike-fs-down
spike-fs-down: ## Проверка FastStream: остановить и удалить контейнеры
	@$(RUN) $@ "$(FS_COMPOSE) down -v"
