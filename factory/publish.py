"""Стадия `published`: перенос reviewed items в `content/practice.json`.

Фабрика касается `content/` ровно в одном месте — здесь, и только после того,
как `tools/validate_content.py` сказал «ошибок нет». Порядок жёсткий:

1. очередь ревью → items со статусом `reviewed` (что публиковать);
2. предпросмотр банка в памяти: вопросы, привязка к секции, обратные
   twin-ссылки, `questionCount`;
3. прогон валидатора на **копии** `content/` во временном каталоге — до записи;
4. если включён ``pdf_check`` — `build_pdfs` и `verify_pdfs` на той же копии:
   вопрос, которого нет в PDF, публиковать нельзя (неделя 4 плана);
5. атомарная замена `practice.json` (временный файл + ``replace``) и повторная
   проверка уже настоящего каталога; если покраснело — откат из снимка;
6. статус `published` в очереди ставится только после зелёной проверки, а
   проверенные PDF копируются в `pdf/` — уже из опубликованного банка.

Так банк нельзя испортить: пока валидатор красный, файл на диске не менялся, а
сломанный кейс (битый item, дубль id, неизвестная секция) — это отказ, а не
наполовину записанный банк.

Почему валидатор — подпроцесс, а не импорт: `main()` валидатора проверяет весь
каталог целиком, ровно так, как это делает CI. Импорт проверял бы те же правила,
но не тот каталог (в тестах нужен временный), и расхождение «фабрика проверила
одно, CI другое» было бы невидимым. Каталог передаётся через
``CSCA_CONTENT_DIR``.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import pdfcheck as pdf_stage
from . import review as review_stage

ROOT = Path(__file__).resolve().parent.parent

#: Банк, в который пишет фабрика. Другие файлы `content/` она не трогает:
#: диагностика и моки собираются блюпринтом, а не генерацией.
CONTENT_DIR = ROOT / "content"
PRACTICE_FILE = "practice.json"

#: Единственный валидатор проекта. Второго описания модели вопроса быть не может.
VALIDATOR = ROOT / "tools" / "validate_content.py"

#: Поля, которые нужны гейтам и очереди, но которых нет в банке: если их
#: оставить, у части вопросов появится форма, которую не читает ни приложение,
#: ни валидатор, и банк станет неоднородным.
FACTORY_ONLY_FIELDS = ("status", "provenance")


class PublishError(RuntimeError):
    """Публиковать нечего или нельзя. Банк при этом не изменён."""


@dataclass(frozen=True)
class Outcome:
    """Что получилось: какие id ушли в банк, какие пропущены и почему."""

    published: Tuple[str, ...]
    skipped: Mapping[str, str]
    questions_before: int
    questions_after: int
    dry_run: bool
    log: str = ""
    pdfs: Tuple[str, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        return {
            "published": list(self.published),
            "skipped": dict(self.skipped),
            "questions_before": self.questions_before,
            "questions_after": self.questions_after,
            "dry_run": self.dry_run,
            "log": self.log,
            "pdfs": list(self.pdfs),
        }


def missing_fields(item: Mapping[str, Any]) -> Tuple[str, ...]:
    """Обязательные поля банка, которых у item нет.

    Список берётся из валидатора, а не копируется: правило «что обязательно в
    вопросе» уже сформулировано там, и вторая копия неизбежно разойдётся.
    """
    from tools import validate_content as bank_rules  # локально: импорт тянет csca_engine

    missing: List[str] = []
    for field in bank_rules.REQUIRED_FIELDS:
        value = item.get(field)
        if value is None or (isinstance(value, (str, list, dict)) and not value):
            missing.append(field)
    return tuple(missing)


def ready_items(queue: Mapping[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """Items со статусом `reviewed` и их полным телом; остальные — с причиной.

    Тело item живёт в очереди, а не в каталоге прогона: каталоги прогонов
    временные, и публикация не должна зависеть от того, дожил ли до неё `/tmp`.
    """
    items: List[Dict[str, Any]] = []
    skipped: Dict[str, str] = {}
    for qid, entry in sorted((queue.get("items") or {}).items()):
        row = entry if isinstance(entry, Mapping) else {}
        status = str(row.get("status") or "draft")
        if status == "published":
            skipped[qid] = "уже опубликован"
            continue
        if status != "reviewed":
            skipped[qid] = f"статус {status}: нужен reviewed (два ревьюера ≥ порога)"
            continue
        payload = row.get("item")
        if not isinstance(payload, Mapping) or not payload:
            skipped[qid] = "в очереди нет тела item: перезалейте `review --run <каталог прогона>`"
            continue
        missing = missing_fields(payload)
        if missing:
            skipped[qid] = "не хватает полей банка: " + ", ".join(missing)
            continue
        items.append(dict(payload))
    return items, skipped


def bank_item(item: Mapping[str, Any]) -> Dict[str, Any]:
    """Item в форме вопроса банка: без фабричных полей, всё остальное как есть."""
    return {
        key: copy.deepcopy(value)
        for key, value in item.items()
        if key not in FACTORY_ONLY_FIELDS
    }


def section_for(data: Mapping[str, Any], topic: Any) -> Dict[str, Any]:
    """Секция практики, в которую попадает вопрос темы `topic`.

    Привязка идёт по `section.module`, а не по названию: заголовок секции
    может быть человеческим («Functions and Trigonometry»), модуль — строгим.
    """
    sections = [row for row in data.get("sections") or () if isinstance(row, dict)]
    for section in sections:
        if str(section.get("module") or "") == str(topic or ""):
            return section
    known = ", ".join(repr(str(row.get("module") or "")) for row in sections) or "секций нет"
    raise PublishError(f"в {PRACTICE_FILE} нет секции для module={topic!r}; есть: {known}")


def preview(data: Mapping[str, Any], items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Новый банк в памяти: вопросы, секции, обратные twin-ссылки, счётчик.

    Дубликат id — отказ, а не «пропустим»: если id уже в банке, значит item
    публикуется второй раз, и молча продолжать нельзя.
    """
    new = copy.deepcopy(dict(data))
    questions: List[Dict[str, Any]] = new.setdefault("questions", [])
    known = {str(row.get("id")) for row in questions if isinstance(row, Mapping)}
    index = {str(row.get("id")): row for row in questions if isinstance(row, Mapping)}

    added: List[Dict[str, Any]] = []
    for item in items:
        payload = bank_item(item)
        qid = str(payload.get("id") or "")
        if qid in known:
            raise PublishError(f"id {qid!r} уже есть в {PRACTICE_FILE}: публикация повторилась бы")
        section = section_for(new, payload.get("topic"))
        section.setdefault("questionIds", []).append(qid)
        questions.append(payload)
        index[qid] = payload
        known.add(qid)
        added.append(payload)

    # Банк держит twin-связи в обе стороны: приложение показывает пару из
    # любого конца, а валидатор считает одностороннюю ссылку предупреждением.
    for payload in added:
        for twin in payload.get("relatedQuestionIds") or ():
            target = index.get(str(twin))
            if not isinstance(target, dict):
                continue
            links = target.setdefault("relatedQuestionIds", [])
            if payload["id"] not in links:
                links.append(payload["id"])

    new["questionCount"] = len(questions)
    return new


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Записать JSON атомарно и в том же формате, что уже лежит в банке.

    `indent=2`/`ensure_ascii=False`/без хвостового перевода строки — проверено
    на текущем `practice.json`: перезапись даёт побайтово тот же файл, поэтому
    правка фабрики выглядит в диффе как добавленные вопросы, а не как весь файл.
    """
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def validate(directory: Path | str) -> Tuple[int, str]:
    """Прогнать `tools/validate_content.py` на указанном каталоге контента."""
    env = dict(os.environ)
    env["CSCA_CONTENT_DIR"] = str(Path(directory).resolve())
    process = subprocess.run(
        [sys.executable, str(VALIDATOR), "--quiet"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    log = "\n".join(part.strip() for part in (process.stdout, process.stderr) if part.strip())
    return process.returncode, log


def _copy_papers(papers: Sequence[Path], target: Path) -> Tuple[str, ...]:
    """Скопировать проверенные PDF в `pdf/`; неудача копирования не отменяет публикацию.

    Банк к этому моменту уже записан и проверен, поэтому сбой копирования — это
    «PDF отстали от банка», а не «публикация не состоялась»: чинится повторным
    `tools/build_pdfs.py`, а не откатом правильного банка.
    """
    names: List[str] = []
    for paper in papers:
        try:
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(paper, target / paper.name)
            names.append(Path(paper).name)
        except OSError:
            continue
    return tuple(names)


def publish(
    *,
    work_dir: Optional[Path | str] = None,
    content_dir: Optional[Path | str] = None,
    dry_run: bool = False,
    limit: Optional[int] = None,
    pdf_check: bool = False,
    pdf_dir: Optional[Path | str] = None,
    pdf_run: Optional[pdf_stage.Runner] = None,
) -> Outcome:
    """Перенести reviewed items в банк; при любом отказе файл остаётся прежним.

    ``pdf_check`` включает шаг недели 4: из предпросмотра собираются PDF и
    сверяются с JSON — ещё до записи банка. Проверенные бумаги копируются в
    `pdf/` только после зелёного валидатора, поэтому в `pdf/` попадает ровно
    то, что уже опубликовано.
    """
    directory = Path(content_dir or CONTENT_DIR)
    practice = directory / PRACTICE_FILE
    if not practice.is_file():
        raise PublishError(f"нет файла {practice}: публиковать некуда")

    queue = review_stage.load(work_dir)
    items, skipped = ready_items(queue)
    if limit is not None:
        items = items[: max(0, int(limit))]
    snapshot = practice.read_text(encoding="utf-8")
    data = json.loads(snapshot)
    before = len(data.get("questions") or [])
    if not items:
        return Outcome((), skipped, before, before, dry_run, "")

    candidate = preview(data, items)
    ids = tuple(str(bank_item(item).get("id")) for item in items)
    after = int(candidate.get("questionCount") or 0)
    note = ""

    workspace = Path(tempfile.mkdtemp(prefix="factory-publish-"))
    try:
        copied = workspace / directory.name
        shutil.copytree(directory, copied)
        write_json(copied / PRACTICE_FILE, candidate)
        code, log = validate(copied)
        if code != 0:
            raise PublishError(
                "валидатор отклонил предпросмотр, банк не тронут:\n" + (log or "без вывода")
            )

        papers: Tuple[Path, ...] = ()
        if pdf_check:
            try:
                papers = pdf_stage.check(copied, workspace / "pdf", run=pdf_run)
            except pdf_stage.PdfError as error:
                raise PublishError(str(error)) from error
            note = pdf_stage.describe(papers)

        if dry_run:
            # Имена собранных бумаг отдаём и в предпросмотре: видно, что шаг
            # действительно прошёл, хотя ни банк, ни `pdf/` не тронуты.
            return Outcome(
                ids,
                skipped,
                before,
                after,
                True,
                "\n".join(p for p in (log, note) if p),
                tuple(Path(paper).name for paper in papers),
            )

        write_json(practice, candidate)
        code, real_log = validate(directory)
        if code != 0:
            practice.write_text(snapshot, encoding="utf-8")
            raise PublishError(
                "после записи валидатор покраснел, файл откачен:\n" + (real_log or "без вывода")
            )

        for qid in ids:
            entry = (queue.get("items") or {}).get(qid)
            if isinstance(entry, dict):
                entry["status"] = "published"
        review_stage.save(queue, work_dir)

        copied_pdfs = _copy_papers(papers, Path(pdf_dir or pdf_stage.DEFAULT_PDF_DIR))
        log = "\n".join(p for p in (note, real_log) if p)
        return Outcome(ids, skipped, before, after, False, log, copied_pdfs)
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
