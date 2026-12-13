"""Точка входа: `python -m factory <run|status>`.

Отдельный файл, потому что `python -m factory` ищет `__main__.py`, а не `cli.py`;
логика остаётся в :mod:`factory.cli`, чтобы её можно было вызвать из тестов.
"""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
