ARG PYTHON_IMAGE=python:3.12-slim

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

# uv и системный Python: для make app-lock и для сборки
FROM ${PYTHON_IMAGE} AS tools
COPY --from=uv /uv /uvx /bin/
ENV UV_PROJECT_ENVIRONMENT=/venv \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1

# тесты, ruff, mypy: зависимости с dev-группой; код подключается томом, в образ не входит
FROM tools AS test
WORKDIR /deps
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen
ENV PATH=/venv/bin:$PATH \
    PYTHONPATH=/repo \
    PYTHONUNBUFFERED=1 \
    MYPY_CACHE_DIR=/tmp/mypy \
    RUFF_CACHE_DIR=/tmp/ruff
WORKDIR /repo

FROM tools AS build
WORKDIR /src
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY app ./app
# в образ идёт только байт-код одним архивом: дерева исходников в контейнере нет
RUN python -m compileall -b -q app \
    && find app -name "*.py" -delete \
    && python -m zipfile -c /service.zip app

FROM ${PYTHON_IMAGE} AS runtime
RUN useradd --system --uid 10001 --no-create-home service
COPY --from=build /venv /venv
COPY --from=build /service.zip /srv/service.zip
ENV PATH=/venv/bin:$PATH \
    PYTHONPATH=/srv/service.zip \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /srv
USER service
