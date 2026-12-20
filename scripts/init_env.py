"""Создать .env из .env.example. Если .env есть: дописать только новые переменные, свои значения не трогать."""

import re
import shutil
from pathlib import Path

VARIABLE = re.compile(r"^([A-Z][A-Z0-9_]*)=")

source, target = Path(".env.example"), Path(".env")


def names(path: Path) -> list[str]:
    return [match[1] for line in path.read_text().splitlines() if (match := VARIABLE.match(line))]


if not target.exists():
    shutil.copyfile(source, target)
    created = names(target)
    print(f"==> {target} создан из {source}: переменных {len(created)}")
    print("    " + ", ".join(created))
    raise SystemExit(0)

present = set(names(target))
missing = [
    line for line in source.read_text().splitlines() if (match := VARIABLE.match(line)) and match[1] not in present
]
if missing:
    with target.open("a") as env:
        env.write("\n# --- добавлено из .env.example ---\n" + "\n".join(missing) + "\n")
print(f"==> {target} уже есть: переменных {len(present)}, добавлено новых {len(missing)}")
for line in missing:
    print(f"    + {line.split('=', 1)[0]}")
