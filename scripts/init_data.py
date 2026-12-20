"""Подготовить папку данных DATA_DIR внутри репозитория и найти старые тома Docker проекта.

Только стандартная библиотека: работает до установки зависимостей.
"""

import json
import subprocess
from pathlib import Path

REPO = Path.cwd().resolve()
SERVICES = ("postgres", "rabbitmq")
PROJECT = "payment-service"


def env_value(name: str) -> str:
    for line in Path(".env").read_text().splitlines():
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"✗ в .env нет {name}: запустите make app-env")


def inside_repo(raw: str) -> Path:
    path = (REPO / raw).resolve()
    if Path(raw).is_absolute() or not path.is_relative_to(REPO) or path == REPO:
        raise SystemExit(f"✗ DATA_DIR={raw}: нужна папка внутри репозитория, путь от корня, например ./data")
    return path


def project_volumes() -> list[str]:
    result = subprocess.run(
        ["docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={PROJECT}", "--format", "json"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [json.loads(line)["Name"] for line in result.stdout.splitlines() if line.strip()]


raw = env_value("DATA_DIR")
data = inside_repo(raw)
print(f"==> DATA_DIR={raw}: папка внутри репозитория")
for service in SERVICES:
    folder = data / service
    existed = folder.exists()
    # заранее: иначе Docker создаст папку от root
    folder.mkdir(parents=True, exist_ok=True)
    files = sum(1 for _ in folder.rglob("*"))
    print(f"✓ {raw}/{service}: {'уже была' if existed else 'создана'}, файлов {files}")

volumes = project_volumes()
if volumes:
    print(f"! тома Docker проекта вне репозитория: {', '.join(volumes)}. Удалить: make app-drop-volumes")
else:
    print("✓ томов Docker проекта нет: все данные в репозитории")
print(f"Вывод: данные postgres и rabbitmq хранятся в {raw}, старых томов {len(volumes)}.")
