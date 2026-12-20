FROM python:3.12-slim

RUN pip install --no-cache-dir uv

# venv вне /repo: том с кодом его не перекроет
ENV UV_PROJECT_ENVIRONMENT=/venv \
    UV_LINK_MODE=copy \
    PATH=/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /deps
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen

WORKDIR /repo
