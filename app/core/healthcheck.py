"""Healthcheck контейнера: открыт ли порт из аргумента. Код выхода 0 или 1.

Запуск: python -m app.core.healthcheck <порт>. Порт подставляет compose из .env.
"""

import socket
import sys

try:
    socket.create_connection(("localhost", int(sys.argv[1])), timeout=2).close()
except (OSError, IndexError, ValueError):
    sys.exit(1)
