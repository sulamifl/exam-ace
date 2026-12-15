"""Разведчик каталога: агент сам читает сайты, приносит программы и следит за ними.

Задача звучала так: «чтобы наш агент сам ходил по интернету в поисках крутых
программ, сам заносил их к нам в данные и периодически мониторил». Здесь три
роли, и они разделены намеренно:

1. **Ходит** — `fetch()` открывает страницу источника и складывает сырой HTML в
   `data/scout/raw/`. Адреса берутся только из белого списка
   `data/scout/sources.json`: агент не переходит по ссылкам со страниц и не
   гуляет по интернету сам. Список правит человек — одна строка, один источник.
2. **Заносит** — `extract()` вытаскивает из текста карточки (название, город,
   стоимость, HSK, английские программы, дедлайн). Каждая карточка несёт
   `source_url` и `source_text` — кусок страницы, откуда взяты факты. Чего на
   странице нет, то остаётся пустым: разведчик не додумывает HSK «по аналогии».
3. **Мониторит** — `run()` сравнивает свежие карточки с прошлым снимком
   (`state.json`) и пишет в `changes.jsonl` события `new` / `changed` / `gone`.

Чего он не делает: **не пишет в каталог**. `data/universities*.json` — это то,
что видят студенты; попасть туда кандидат может только через человека, который
посмотрит `candidates.json` и решит. Поэтому «агент сам заносит» здесь значит
«агент сам приносит готовое к заносу», и `catalog.total()` остаётся честным
числом, пока человек не согласился.

Запуск:

    .venv/bin/python -m app.scout --list        # что за источники
    .venv/bin/python -m app.scout --run        # обойти и записать кандидатов
    .venv/bin/python -m app.scout --run --dry-run   # то же, но ничего не пишем
    .venv/bin/python -m app.scout --report     # что уже принесено

Офлайн-режим: `SCOUT_ONLINE=0` выключает сеть целиком (тесты и CI).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SCOUT_DIR = ROOT / "data" / "scout"

USER_AGENT = "exam-ace-scout/1.0 (+https://slayit.onrender.com)"
TIMEOUT = 20

#: Поля кандидата. Всё, что не вытащено из страницы, остаётся пустым.
FIELDS = (
    "name_en",
    "name_cn",
    "location_city",
    "cost_per_year",
    "hsk_required",
    "english_programs_available",
    "programs_count",
    "deadline",
)

#: Стартовые источники. Это точки входа, а не истина: их правят руками в
#: `sources.json`. Агент никогда не добавляет сюда адреса сам.
#:
#: Здесь только те страницы, которые честно читаются без обмана: живой прогон
#: 2026-02 показал, что campuschina.org отвечает 412, study-uk и mastersportal —
#: 403, а csca.cn отдаёт пустую оболочку SPA. Их можно вернуть руками в
#: `sources.json`, когда они начнут пускать робота.
DEFAULT_SOURCES: List[Dict[str, str]] = [
    {
        "id": "cn-double-first-class",
        "name": "КНР: список Double First-Class",
        "url": "https://en.wikipedia.org/wiki/Double_First-Class_Construction",
        "track": "china",
        "note": "госсписок сильнейших вузов Китая: из него видно, кого нет в каталоге",
    },
    {
        "id": "cucas",
        "name": "CUCAS — каталог вузов Китая",
        "url": "https://www.cucas.cn/",
        "track": "china",
        "note": "витрина вузов и программ для иностранных студентов",
    },
    {
        "id": "uk-universities",
        "name": "Великобритания: список вузов",
        "url": "https://en.wikipedia.org/wiki/List_of_universities_in_the_United_Kingdom",
        "track": "west",
        "note": "западное направление: полный список университетов страны",
    },
]

# --------------------------------------------------------------- разбор текста

_BLOCKS = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_TAGS = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"[ \t\u00a0]+")
_BREAKS = re.compile(r"</?(?:p|div|li|tr|td|th|h[1-6]|br|section|article)\b[^>]*>", re.I)
_UNI_EN = re.compile(r"\b(?:University|Institute|College|Academy)\b")
_UNI_CN = re.compile(r"大学|学院")
_PRICE = re.compile(r"(?:¥|￥|RMB|CNY)\s*([0-9][0-9\s,\.]{2,})")
_HSK = re.compile(r"HSK\s*(?:level\s*)?([1-6])", re.I)
_ENGLISH = re.compile(r"English[- ]taught|taught in English|in English|英语授课", re.I)
_PROGRAMS = re.compile(r"(\d{1,3})\s*(?:programs?|programmes?|majors?|программ\w*)", re.I)
_DATE = re.compile(r"(20\d\d)[-./](\d{1,2})[-./](\d{1,2})")
_FOOTNOTE = re.compile(r"\[\s*[0-9a-z]{1,3}\s*\]", re.I)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def name_key(value: Any) -> str:
    """Ключ для сравнения названий: регистр, пунктуация и пробелы не важны."""
    text = unescape(str(value or "")).lower()
    text = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def page_text(html: str) -> str:
    """Текст страницы по строкам: теги сняты, скрипты выброшены."""
    raw = _BLOCKS.sub(" ", str(html or ""))
    raw = _BREAKS.sub("\n", raw)
    raw = _TAGS.sub(" ", raw)
    raw = unescape(raw)
    lines = []
    for line in raw.splitlines():
        cleaned = _SPACES.sub(" ", line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _digits(value: str) -> str:
    keep = "".join(char for char in str(value or "") if char.isdigit() or char == ",")
    return keep.strip(",")


# Служебные слова: имя вуза не начинается с них и не обрывается на них.
_CONNECTORS = {"and", "of", "the", "for", "in", "on", "at", "&", "de", "la", "le", "y", "und"}
_HEAD_WORDS = {"university", "college", "institute", "academy"}
# Слова меню и заголовков: строка с ними — не название вуза, а кнопка сайта.
_NOT_NAME_WORDS = {
    "application", "applications", "apply", "admission", "admissions", "ranking",
    "rankings", "level", "levels", "list", "guide", "guides", "fee", "fees",
    "tuition", "requirement", "requirements", "program", "programs", "programme",
    "programmes", "scholarship", "scholarships", "search", "news", "events",
    "about", "contact", "login", "more", "all", "recommendation", "recommendations",
    "find", "browse", "explore", "compare", "discover", "choose", "best", "top",
    "you", "your", "here", "click",
}


def _looks_like_name(line: str) -> bool:
    return bool(_UNI_EN.search(line) or _UNI_CN.search(line))


def _en_name(line: str) -> str:
    """Название вуза из строки. Кнопка меню или обрывок фразы — не название.

    Проверка простая, без угадывания: ключевое слово стоит близко к началу
    строки, слов немного, первое — с заглавной. Отдельно отсекаются
    заголовки («University Application») и обрубленные имена («… Science and»).
    """
    match = _UNI_EN.search(line)
    if not match or match.start() > 40:
        return ""
    text = re.split(r"[|·•–—]", line)[0]
    # Сноска энциклопедии («[ a ]») — не часть названия: иначе вуз не совпадёт
    # с тем, что уже лежит в каталоге, и всплывёт как «новый».
    text = _FOOTNOTE.sub("", text)
    text = _SPACES.sub(" ", text).strip(" .,:;-")
    words = text.split()
    if len(words) < 2 or len(words) > 6 or not words[0][:1].isupper():
        return ""
    if words[0].lower() in _HEAD_WORDS and words[1].lower() not in _CONNECTORS:
        return ""          # «University Application» — кнопка, а не вуз
    if words[-1].lower() in _CONNECTORS:
        return ""          # «China University of Science and» — имя обрезано
    if any(word.lower() in _NOT_NAME_WORDS for word in words):
        return ""
    return text[:90]


def _cn_name(line: str) -> str:
    """Китайское название: иероглифы не разделяются пробелом — берём первый токен."""
    token = re.split(r"[\s，。,:;|·•–—]", line.strip())[0]
    if not _UNI_CN.search(token) or len(token) > 20:
        return ""
    return token


def _context(lines: List[str], at: int, radius: int = 1) -> str:
    """Своя строка плюс соседние — но не соседние названия вузов.

    Сосед-название — это начало следующей карточки: его «HSK 5» и «¥18,000»
    относятся к другому вузу, и приписывать их этому нельзя.
    """
    parts = [lines[at]]
    for offset in range(1, radius + 1):
        for index in (at - offset, at + offset):
            if 0 <= index < len(lines) and not _looks_like_name(lines[index]):
                parts.append(lines[index])
    return " ".join(parts)


def extract(text: str, *, url: str = "", track: str = "china") -> List[Dict[str, Any]]:
    """Найти в тексте карточки вузов. Пустое поле — «на странице этого нет»."""
    lines = [line for line in str(text or "").splitlines() if line.strip()]
    found: List[Dict[str, Any]] = []
    seen = set()
    for at, line in enumerate(lines):
        chinese = bool(_UNI_CN.search(line))
        name_cn = _cn_name(line) if chinese else ""
        name_en = "" if chinese else _en_name(line)
        if not (name_en or name_cn):
            continue
        key = name_key(name_en or name_cn)
        if not key or key in seen:
            continue
        seen.add(key)
        around = _context(lines, at)
        card: Dict[str, Any] = {
            "name_en": name_en,
            "name_cn": name_cn,
            "location_city": "",
            "cost_per_year": "",
            "hsk_required": None,
            "english_programs_available": None,
            "programs_count": None,
            "deadline": "",
            "track": track,
            "source_url": url,
            "source_text": around[:400],
        }
        price = _PRICE.search(around)
        if price:
            card["cost_per_year"] = "¥" + _digits(price.group(1))
        if _HSK.search(around) or "HSK" in around.upper():
            card["hsk_required"] = True
        if _ENGLISH.search(around):
            card["english_programs_available"] = True
        programs = _PROGRAMS.search(around)
        if programs:
            card["programs_count"] = int(programs.group(1))
        date = _DATE.search(around)
        if date:
            card["deadline"] = f"{date.group(1)}-{int(date.group(2)):02d}-{int(date.group(3)):02d}"
        found.append(card)
    return found


# ------------------------------------------------------------------- сеть


def fetch(
    url: str,
    *,
    timeout: int = TIMEOUT,
    opener: Optional[Callable[..., Any]] = None,
    raw_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Открыть страницу. Сеть выключается `SCOUT_ONLINE=0` — тогда честная ошибка."""
    address = str(url or "").strip()
    if not address:
        return {"url": "", "status": 0, "text": "", "hash": "", "error": "пустой адрес источника"}
    if str(os.getenv("SCOUT_ONLINE", "1")).strip().lower() in {"0", "false", "no", "off"}:
        return {"url": address, "status": 0, "text": "", "hash": "", "error": "офлайн-режим (SCOUT_ONLINE=0)"}
    open_url = opener or urlopen
    request = Request(address, headers={"User-Agent": USER_AGENT, "Accept-Language": "en,zh;q=0.8,ru;q=0.6"})
    try:
        with open_url(request, timeout=timeout) as response:  # type: ignore[union-attr]
            body = response.read() or b""
            charset = getattr(response, "headers", None)
            text = ""
            for encoding in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
                try:
                    text = body.decode(encoding)
                    break
                except (UnicodeDecodeError, AttributeError):
                    continue
            if not text:
                text = body.decode("utf-8", errors="replace")
            digest = hashlib.sha256(body).hexdigest()[:16]
            if raw_dir is not None:
                try:
                    target = Path(raw_dir)
                    target.mkdir(parents=True, exist_ok=True)
                    (target / f"{digest}.html").write_text(text, encoding="utf-8")
                except OSError:  # pragma: no cover - снимок не критичен для отчёта
                    pass
            return {"url": address, "status": int(getattr(response, "status", 0) or 200), "text": text, "hash": digest, "error": ""}
    except (URLError, OSError, ValueError) as error:  # pragma: no cover - сеть
        return {"url": address, "status": 0, "text": "", "hash": "", "error": f"{type(error).__name__}: {error}"}


# ------------------------------------------------- сравнение с каталогом


def index_catalogue(universities: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Индекс каталога по нормализованным названиям (английскому и китайскому)."""
    index: Dict[str, Dict[str, Any]] = {}
    for item in universities:
        for field in ("name_en", "name_cn"):
            key = name_key(item.get(field))
            if key:
                index.setdefault(key, item)
    return index


def classify(candidates: Iterable[Dict[str, Any]], index: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Пометить каждую карточку: `known` (уже в каталоге) или `new` (кандидат)."""
    marked = []
    for card in candidates:
        item = index.get(name_key(card.get("name_en") or card.get("name_cn")))
        card = dict(card)
        card["state"] = "known" if item else "new"
        card["university_id"] = item.get("id") if item else None
        marked.append(card)
    return marked


# --------------------------------------------------------- состояние и отчёт


def _read_json(path: Path, default: Any) -> Any:
    if not Path(path).exists():
        return default
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):  # pragma: no cover - битый файл не должен валить разведчика
        return default


def _write_json(path: Path, payload: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def sources_path(scout_dir: Path = SCOUT_DIR) -> Path:
    return Path(scout_dir) / "sources.json"


def load_sources(path: Optional[Path] = None, *, create: bool = True) -> List[Dict[str, str]]:
    """Белый список источников. Файла нет — создаём из `DEFAULT_SOURCES`."""
    target = Path(path) if path is not None else sources_path()
    data = _read_json(target, None)
    if isinstance(data, dict):
        data = data.get("sources")
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict) and item.get("url")]
    if create:
        _write_json(target, {"sources": [dict(item) for item in DEFAULT_SOURCES]})
    return [dict(item) for item in DEFAULT_SOURCES]


def _snapshot(candidates: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Слепок для сравнения: что запомнили про каждую карточку."""
    rows = []
    for card in candidates:
        rows.append(
            {
                "key": name_key(card.get("name_en") or card.get("name_cn")),
                "values": {field: card.get(field) for field in FIELDS},
            }
        )
    return rows


def diff(
    previous: Optional[Dict[str, Any]],
    candidates: Iterable[Dict[str, Any]],
    *,
    source_id: str = "",
) -> List[Dict[str, Any]]:
    """Что изменилось с прошлого обхода: `new`, `changed`, `gone`."""
    before = {row["key"]: row["values"] for row in (previous or {}).get("candidates", [])}
    now = _snapshot(candidates)
    after = {row["key"]: row["values"] for row in now}
    events: List[Dict[str, Any]] = []
    for key, values in after.items():
        if key not in before:
            events.append({"at": _now(), "source": source_id, "key": key, "event": "new", "values": values})
            continue
        changed = {
            field: {"was": before[key].get(field), "now": values.get(field)}
            for field in FIELDS
            if before[key].get(field) != values.get(field)
        }
        if changed:
            events.append({"at": _now(), "source": source_id, "key": key, "event": "changed", "fields": changed})
    for key, values in before.items():
        if key not in after:
            events.append({"at": _now(), "source": source_id, "key": key, "event": "gone", "values": values})
    return events


def run(
    sources: Optional[Iterable[Dict[str, Any]]] = None,
    *,
    catalogue: Any = None,
    fetcher: Optional[Callable[..., Dict[str, Any]]] = None,
    scout_dir: Path = SCOUT_DIR,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Один обход: сходить, разобрать, сравнить, записать кандидатов и события."""
    directory = Path(scout_dir)
    fetch_one = fetcher or fetch
    listing = list(sources) if sources is not None else load_sources(sources_path(directory))
    state = _read_json(directory / "state.json", {})
    if not isinstance(state, dict):
        state = {}
    if catalogue is None:
        try:  # свой каталог: без него агент не отличит новое от уже известного
            from .universities import UniversityCatalog

            catalogue = UniversityCatalog()
        except Exception:  # pragma: no cover - каталог не обязателен для обхода
            catalogue = None
    index = index_catalogue(catalogue.all() if catalogue is not None else [])

    checked: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    candidates: List[Dict[str, Any]] = []

    for source in listing:
        address = str(source.get("url") or "")
        result = fetch_one(address)
        if result.get("error"):
            errors.append({"source": source.get("id") or address, "url": address, "error": result["error"]})
            checked.append({"id": source.get("id") or address, "url": address, "ok": False, "candidates": 0, "moved": False})
            continue
        text = page_text(result.get("text") or "")
        cards = classify(extract(text, url=address, track=str(source.get("track") or "china")), index)
        previous = state.get(source.get("id") or address) or {}
        events += diff(previous, cards, source_id=str(source.get("id") or address))
        state[source.get("id") or address] = {
            "url": address,
            "hash": result.get("hash") or "",
            "checked_at": _now(),
            "candidates": _snapshot(cards),
        }
        checked.append(
            {
                "id": source.get("id") or address,
                "url": address,
                "ok": True,
                "candidates": len(cards),
                "moved": (result.get("hash") or "") != (previous.get("hash") or ""),
            }
        )
        candidates += cards

    report_payload = {
        "generated_at": _now(),
        "checked": checked,
        "errors": errors,
        "candidates": candidates,
        "events": events,
        "counts": {
            "candidates": len(candidates),
            "new": sum(1 for card in candidates if card.get("state") == "new"),
            "known": sum(1 for card in candidates if card.get("state") == "known"),
            "events": len(events),
        },
    }
    if not dry_run:
        _write_json(directory / "candidates.json", report_payload)
        _write_json(directory / "state.json", state)
        if events:
            target = directory / "changes.jsonl"
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                for event in events:
                    handle.write(json.dumps(event, ensure_ascii=False) + "\n")
    return report_payload


def report(scout_dir: Path = SCOUT_DIR, *, limit: int = 20) -> Dict[str, Any]:
    """Что уже принесено: для экрана и для `--report`. Ничего не запускает."""
    directory = Path(scout_dir)
    payload = _read_json(directory / "candidates.json", {}) or {}
    state = _read_json(directory / "state.json", {}) or {}
    changes: List[Dict[str, Any]] = []
    log = directory / "changes.jsonl"
    if log.exists():
        try:
            lines = log.read_text(encoding="utf-8").splitlines()[-int(limit) :]
            changes = [json.loads(line) for line in lines if line.strip()]
        except (OSError, ValueError):  # pragma: no cover
            changes = []
    checked = payload.get("checked") or []
    return {
        "generated_at": payload.get("generated_at", ""),
        "sources": [
            {
                "id": source.get("id") or source.get("url"),
                "name": source.get("name") or source.get("id") or source.get("url"),
                "url": source.get("url"),
                "track": source.get("track") or "china",
                "checked_at": (state.get(source.get("id") or source.get("url")) or {}).get("checked_at", ""),
            }
            for source in load_sources(sources_path(directory), create=False)
        ],
        "counts": payload.get("counts") or {"candidates": 0, "new": 0, "known": 0, "events": 0},
        "candidate_total": len(payload.get("candidates") or []),
        # В экран идут только те, кого ещё нет в каталоге: уже известные —
        # шум для человека, который решает, что заносить.
        "candidates": [card for card in (payload.get("candidates") or []) if card.get("state") == "new"][: int(limit)],
        "changes": changes,
        "errors": payload.get("errors") or [],
        "checked": checked,
        "publishes": False,
    }


# ---------------------------------------------------------------------- CLI


def main(argv: Optional[List[str]] = None) -> int:  # pragma: no cover - CLI
    parser = argparse.ArgumentParser(description="Разведчик каталога вузов")
    parser.add_argument("--run", action="store_true", help="обойти источники и записать кандидатов")
    parser.add_argument("--dry-run", action="store_true", help="обойти, но ничего не записывать")
    parser.add_argument("--list", action="store_true", help="показать белый список источников")
    parser.add_argument("--report", action="store_true", help="показать, что уже принесено")
    parser.add_argument("--json", action="store_true", help="вывести результат как JSON")
    args = parser.parse_args(argv)

    if args.list:
        for source in load_sources():
            print(f"{source.get('id'):<14} {source.get('track','china'):<6} {source.get('url')}")
        return 0

    if args.report or not (args.run or args.dry_run or args.list):
        payload = report()
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        counts = payload["counts"]
        print(f"кандидатов: {counts['candidates']} (новых {counts['new']}, уже в каталоге {counts['known']})")
        for change in payload["changes"][-10:]:
            print(f"  {change.get('at')} {change.get('event')}: {change.get('key')}")
        return 0

    result = run(dry_run=args.dry_run)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    counts = result["counts"]
    print(f"обойдено источников: {len(result['checked'])}, ошибок: {len(result['errors'])}")
    print(f"кандидатов: {counts['candidates']} (новых {counts['new']}), событий: {counts['events']}")
    if args.dry_run:
        print("dry-run: на диск ничего не записано")
    else:
        print(f"записано: {Path(SCOUT_DIR) / 'candidates.json'}")
    return 0 if not result["errors"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
