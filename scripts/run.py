"""Запуск команды с журналом. Старт и конец: runs/commands.log. Вывод: runs/<имя>/<время>.log и latest.log.

    python3 scripts/run.py <имя> "<команда>"             вывод в терминал и в лог
    python3 scripts/run.py --self-log <имя> "<команда>"
        команда сама пишет лог в $RUN_RESULT (rich: перехват ломает индикатор)

Логи отдаются другим людям: пути, имя пользователя и компьютера маскируются, время в UTC.
Только стандартная библиотека: запускается до установки зависимостей.
"""

import argparse
import getpass
import os
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

RUNS = Path("runs")
JOURNAL = RUNS / "commands.log"
REPO = Path.cwd().resolve()


def secrets() -> list[tuple[str, str]]:
    """Что заменить в логах. Порядок важен: длинные пути раньше коротких."""
    pairs = [(str(REPO), "."), (str(Path.home()), "~"), (getpass.getuser(), "<user>")]
    host = socket.gethostname()
    pairs += [(host, "<host>"), (host.split(".")[0], "<host>")]
    return [(value, mask) for value, mask in pairs if len(value) > 2]


SECRETS = secrets()


def mask(text: str) -> str:
    for value, replacement in SECRETS:
        text = text.replace(value, replacement)
    return text


def mask_file(path: Path) -> None:
    if path.exists():
        path.write_text(mask(path.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def journal(line: str) -> None:
    with JOURNAL.open("a", encoding="utf-8") as file:
        file.write(mask(line) + "\n")


def run_tee(command: str, log: Path) -> int:
    process = subprocess.Popen(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert process.stdout is not None
    with log.open("wb") as file:
        # куски, не строки: иначе прогресс uv и docker приходит с задержкой
        while chunk := os.read(process.stdout.fileno(), 4096):
            sys.stdout.buffer.write(mask(chunk.decode("utf-8", "replace")).encode())
            sys.stdout.buffer.flush()
            file.write(chunk)
    return process.wait()


def run_self_log(command: str, log: Path) -> int:
    # относительный от корня репозитория: в контейнере корень смонтирован в /repo
    env = {**os.environ, "RUN_RESULT": str(log)}
    return subprocess.run(command, shell=True, env=env).returncode


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-log", action="store_true")
    parser.add_argument("name")
    parser.add_argument("command")
    args = parser.parse_args()

    folder = RUNS / args.name
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%SZ")
    log = folder / f"{stamp}.log"

    journal(f"{now()} START {args.name} log={log}")
    print(f"==> {args.name}: старт {now()}")
    print(f"==> лог: {log}", flush=True)
    started = time.monotonic()

    try:
        code = run_self_log(args.command, log) if args.self_log else run_tee(args.command, log)
    except KeyboardInterrupt:
        code = 130

    # файл маскируется целиком: в терминале путь мог разрезаться между кусками
    mask_file(log)
    hang = log.with_name(log.name + ".hang.txt")
    if hang.exists() and hang.stat().st_size == 0:
        hang.unlink()  # файл создаётся заранее, пустой значит зависания не было
    mask_file(hang)

    duration = time.monotonic() - started
    lines = len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0
    latest = folder / "latest.log"
    latest.unlink(missing_ok=True)
    latest.symlink_to(log.name)
    journal(f"{now()} END   {args.name} exit={code} duration={duration:.1f}s lines={lines} log={log}")

    mark = "✓ готово" if code == 0 else f"✗ ошибка, код {code},"
    print(f"==> {args.name}: {mark} за {duration:.1f} сек, строк в логе: {lines}, лог: {log}")
    return code


if __name__ == "__main__":
    sys.exit(main())
