"""Чтение `.env` без зависимостей: ключ провайдера живёт в файле, не в коде.

`python -m factory run` запускается из терминала и видит только `os.environ`,
поэтому `.env` в корне проекта нужно прочитать самим. Здесь ровно минимум:
строки `KEY=VALUE`, комментарии, `export KEY=VALUE` и парные кавычки.
Полноценный dotenv не нужен, а лишняя зависимость в фабрике — лишний способ
сломать прогон на чужой машине.

Приоритет: **окружение сильнее файла**. Явный `export FACTORY_LLM_API_KEY=…` в
оболочке должен побеждать то, что лежит на диске, иначе нельзя ни сменить ключ
на один прогон, ни отключить сеть, ни воспроизвести прогон с другим лимитом.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Mapping, Optional

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"


def dotenv_values(path: Optional[Path | str] = None) -> Dict[str, str]:
    """Пары ``KEY=VALUE`` из файла; отсутствующий файл — пустой словарь."""
    target = Path(path or ENV_FILE)
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}

    values: Dict[str, str] = {}
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        if text.startswith("export "):
            text = text[len("export "):].strip()
        key, _, raw = text.partition("=")
        key = key.strip()
        if not key or " " in key:
            continue
        value = raw.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def merged_env(
    env: Optional[Mapping[str, str]] = None,
    path: Optional[Path | str] = None,
) -> Dict[str, str]:
    """Файл плюс окружение: файл — база, окружение и явный ``env`` — сверху."""
    merged = dict(dotenv_values(path))
    merged.update(dict(os.environ))
    if env is not None:
        merged.update(dict(env))
    return merged
