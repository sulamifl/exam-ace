"""PDF-гейт публикации: `build_pdfs` → `verify_pdfs` на предпросмотре банка.

Неделя 4 плана: банк нельзя считать опубликованным, если новые вопросы не
доехали до PDF. Поэтому стадия `published` умеет ставить перед записью ещё
один шаг — собрать пять бумаг из **предпросмотра** и сверить, что каждый
вопрос, вариант и разбор присутствуют в PDF.

Почему подпроцессы, а не импорт: сборщику нужны `fpdf`, сверке — `pypdf`, а
фабрика живёт на stdlib. Запускать их внутри процесса фабрики значило бы
тащить две тяжёлые зависимости в её окружение и в CI. Отдельный интерпретатор
(по умолчанию `.venv-pdf`) решает это без новых зависимостей, а каталоги
передаются через `CSCA_CONTENT_DIR`/`CSCA_PDF_DIR` — так инструменты можно
натравить на временную копию и не задеть настоящие `content/` и `pdf/`.

``run`` — точка подмены для тестов: шаг описывается как
``run(скрипт, каталог контента, каталог PDF) -> (код, вывод)``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent

#: Инструменты проекта, а не копии: второй сборщик PDF означал бы два ответа
#: на вопрос «как выглядит бумага».
BUILDER = ROOT / "tools" / "build_pdfs.py"
VERIFIER = ROOT / "tools" / "verify_pdfs.py"

#: Куда сборщик кладёт бумаги по умолчанию (`--pdf-dir` у CLI это меняет).
DEFAULT_PDF_DIR = ROOT / "pdf"

#: Интерпретатор с `fpdf`/`pypdf`. В `.venv` фабрики этих пакетов нет.
DEFAULT_PYTHON = ROOT / ".venv-pdf" / "bin" / "python"

#: Шаг: скрипт, каталог контента, каталог PDF → код возврата и вывод.
Runner = Callable[[Path, Path, Path], Tuple[int, str]]


class PdfError(RuntimeError):
    """Сборка или сверка PDF не прошла. Банк и `pdf/` при этом не изменены."""


def interpreter(env: Optional[Mapping[str, str]] = None) -> str:
    """Интерпретатор с `fpdf`/`pypdf`: переменная окружения, локальный venv, текущий."""
    source = env if env is not None else os.environ
    explicit = str(source.get("CSCA_PDF_PYTHON") or "").strip()
    if explicit:
        return explicit
    if DEFAULT_PYTHON.is_file():
        return str(DEFAULT_PYTHON)
    return sys.executable


def runner(script: Path, content_dir: Path, pdf_dir: Path) -> Tuple[int, str]:
    """Запустить инструмент на указанной паре каталогов и вернуть код и вывод."""
    env = dict(os.environ)
    env["CSCA_CONTENT_DIR"] = str(Path(content_dir).resolve())
    env["CSCA_PDF_DIR"] = str(Path(pdf_dir).resolve())
    process = subprocess.run(
        [interpreter(), str(script)],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    log = "\n".join(
        part.strip() for part in (process.stdout, process.stderr) if part.strip()
    )
    return process.returncode, log


def check(
    content_dir: Path | str,
    pdf_dir: Path | str,
    *,
    run: Optional[Runner] = None,
) -> Tuple[Path, ...]:
    """Собрать PDF из этого контента и сверить их с JSON; вернуть собранные файлы.

    Оба шага обязательны: сборка без сверки доказывает только то, что
    `fpdf` не упал, а сверка и есть проверка «вопрос доехал до бумаги».
    """
    content = Path(content_dir)
    target = Path(pdf_dir)
    target.mkdir(parents=True, exist_ok=True)
    step = run or runner

    code, log = step(BUILDER, content, target)
    if code != 0:
        raise PdfError("build_pdfs отказал, банк не тронут:\n" + (log or "без вывода"))

    papers = tuple(sorted(target.glob("*.pdf")))
    if not papers:
        raise PdfError("build_pdfs не собрал ни одного PDF, банк не тронут")

    code, log = step(VERIFIER, content, target)
    if code != 0:
        raise PdfError(
            "verify_pdfs нашёл пропуски в PDF, банк не тронут:\n" + (log or "без вывода")
        )
    return papers


def describe(papers: Sequence[Path]) -> str:
    """Строка для отчёта: сколько бумаг собрано и какие."""
    names = ", ".join(Path(paper).name for paper in papers)
    return f"PDF: собрано и проверено {len(papers)} ({names})"
