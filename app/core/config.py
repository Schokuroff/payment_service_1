"""Настройки сервиса. Единственное место, где код читает переменные окружения.

Значения: .env.example (локально копия в .env, в проде хранилище секретов). Здесь только типы, описания и проверки.
Значений по умолчанию нет: без переменной сервис не стартует.
"""

from functools import lru_cache
from typing import Literal
from urllib.parse import quote

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    # только окружение: .env передаёт compose, в проде переменные задаёт хранилище секретов
    model_config = SettingsConfigDict(env_file=None, extra="ignore", frozen=True)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(description="Уровень логов")

    api_bind_host: str = Field(description="Адрес, на котором слушает uvicorn")
    api_port: int = Field(gt=0, lt=65536, description="Порт uvicorn")
    api_service_host: str = Field(description="Имя api в сети compose, для проверок и тестов")
    api_key: SecretStr = Field(min_length=1, description="Ключ для X-API-Key")

    db_host: str = Field(description="Хост PostgreSQL")
    db_port: int = Field(gt=0, lt=65536, description="Порт PostgreSQL")
    db_name: str = Field(description="Имя БД")
    db_user: str = Field(description="Пользователь БД")
    db_password: SecretStr = Field(min_length=1, description="Пароль БД")

    rabbitmq_host: str = Field(description="Хост RabbitMQ")
    rabbitmq_port: int = Field(gt=0, lt=65536, description="Порт AMQP")
    rabbitmq_vhost: str = Field(description="Virtual host")
    rabbitmq_user: str = Field(description="Пользователь RabbitMQ")
    rabbitmq_password: SecretStr = Field(min_length=1, description="Пароль RabbitMQ")

    outbox_poll_interval_seconds: float = Field(gt=0, description="Интервал опроса outbox")
    outbox_batch_size: int = Field(gt=0, description="Размер пачки outbox")

    consumer_prefetch: int = Field(gt=0, description="Сообщений в обработке одновременно")
    processing_timeout_seconds: float = Field(gt=0, description="Таймаут обработки сообщения")

    gateway_min_delay_seconds: float = Field(ge=0, description="Эмулятор шлюза: наименьшая задержка")
    gateway_max_delay_seconds: float = Field(ge=0, description="Эмулятор шлюза: наибольшая задержка")
    gateway_success_rate: float = Field(ge=0, le=1, description="Эмулятор шлюза: доля успешных платежей")

    webhook_timeout_seconds: float = Field(gt=0, description="Таймаут запроса webhook")
    webhook_secret: SecretStr = Field(min_length=1, description="Секрет подписи webhook")
    webhook_allow_private_networks: bool = Field(description="Разрешить webhook на приватные адреса")

    receiver_bind_host: str = Field(min_length=1, description="Адрес, на котором слушает демо-получатель webhook")
    receiver_port: int = Field(gt=0, lt=65536, description="Порт демо-получателя webhook внутри сети compose")
    receiver_service_host: str = Field(min_length=1, description="Имя демо-получателя в сети compose")
    receiver_fail_mode: Literal["off", "always", "first", "random"] = Field(description="Когда получатель отвечает 500")
    receiver_fail_rate: float = Field(ge=0, le=1, description="Режим random: доля доставок с ответом 500")

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )

    @property
    def rabbitmq_url(self) -> str:
        user = quote(self.rabbitmq_user, safe="")
        password = quote(self.rabbitmq_password.get_secret_value(), safe="")
        vhost = quote(self.rabbitmq_vhost, safe="")
        return f"amqp://{user}:{password}@{self.rabbitmq_host}:{self.rabbitmq_port}/{vhost}"

    @property
    def api_base_url(self) -> str:
        return f"http://{self.api_service_host}:{self.api_port}"

    @property
    def receiver_base_url(self) -> str:
        return f"http://{self.receiver_service_host}:{self.receiver_port}"


@lru_cache
def get_settings() -> Settings:
    # все поля приходят из окружения
    return Settings()
