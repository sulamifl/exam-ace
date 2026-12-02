"""Память агента: успешные семантические селекторы по домену.

Второй вуз на том же движке приёмной кампании проходит быстрее первого: агент
уже знает, что «поле с подписью СНИЛС» на `abit.example.ru` — это `input#snils_1`.
Но память — подсказка, а не истина: если селектор не сработал, он инвалидируется,
и следующий прогон ищет заново по смыслу.

Что здесь **не** хранится: значения полей. Только «как найти элемент».
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

#: Версия формата памяти.
SCHEMA = "issut_memory.v1"

#: Сколько доменов держим — дальше память начинает мешать, а не помогать.
MAX_DOMAINS = 200

#: Сколько провалов подряд переводят селектор в недоверие.
FAIL_LIMIT = 2

#: Что помним про элемент.
ENTRY_KEYS = ("intent", "selector", "role", "label", "hits", "fails", "seen_at")


class StoreError(ValueError):
    """Память не читается или её формат не тот."""


def domain_of(url: str) -> str:
    """`https://abit.example.ru/apply?x=1` → `abit.example.ru`."""
    text = str(url or "").strip()
    if not text:
        return ""
    if "://" in text:
        text = text.split("://", 1)[1]
    text = text.split("/", 1)[0].split("?", 1)[0]
    if "@" in text:
        text = text.rsplit("@", 1)[1]
    return text.lower()


class Memory:
    """Кеш селекторов: домен → намерение → как найти узел."""

    def __init__(self, path: Optional[Path | str] = None) -> None:
        self.path = Path(path) if path else None
        self._data: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self._hits = 0
        self._misses = 0
        if self.path is not None:
            self.load()

    # --- чтение/запись файла ---------------------------------------------
    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise StoreError(f"память: файл не читается ({error})") from error
        if not isinstance(raw, Mapping) or raw.get("schema") != SCHEMA:
            raise StoreError("память: неизвестный формат")
        domains = raw.get("domains")
        if not isinstance(domains, Mapping):
            raise StoreError("память: нет доменов")
        clean: Dict[str, Dict[str, Dict[str, Any]]] = {}
        for domain, intents in domains.items():
            if not isinstance(intents, Mapping):
                continue
            clean[str(domain)] = {
                str(intent): dict(entry)
                for intent, entry in intents.items()
                if isinstance(entry, Mapping)
            }
        self._data = clean

    def save(self) -> None:
        if self.path is None:
            return
        payload = {"schema": SCHEMA, "domains": self._data}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    # --- работа ----------------------------------------------------------
    def remember(
        self,
        domain: str,
        intent: str,
        selector: str,
        *,
        role: str = "",
        label: str = "",
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Запомнить удачный селектор. Значения полей не сохраняются."""
        host = domain_of(domain)
        if not host:
            raise MemoryError("память: не указан домен")
        key = str(intent or "").strip()
        if not key:
            raise MemoryError("память: не указано намерение")
        value = str(selector or "").strip()
        if not value:
            raise MemoryError("память: пустой селектор")
        if host not in self._data and len(self._data) >= MAX_DOMAINS:
            self._drop_weakest()
        bucket = self._data.setdefault(host, {})
        previous = bucket.get(key) or {}
        entry = {
            "intent": key,
            "selector": value,
            "role": str(role or previous.get("role") or ""),
            "label": str(label or previous.get("label") or ""),
            "hits": int(previous.get("hits") or 0),
            "fails": 0,
            "seen_at": int(now if now is not None else time.time()),
        }
        bucket[key] = entry
        return dict(entry)

    def lookup(self, domain: str, intent: str) -> Optional[Dict[str, Any]]:
        """Подсказка по домену, если ей ещё можно верить."""
        entry = (self._data.get(domain_of(domain)) or {}).get(str(intent or ""))
        if entry is None:
            self._misses += 1
            return None
        self._hits += 1
        return dict(entry)

    def hit(self, domain: str, intent: str) -> Optional[Dict[str, Any]]:
        """Отметить, что подсказка сработала."""
        entry = (self._data.get(domain_of(domain)) or {}).get(str(intent or ""))
        if entry is None:
            return None
        entry["hits"] = int(entry.get("hits") or 0) + 1
        entry["fails"] = 0
        entry["seen_at"] = int(time.time())
        return dict(entry)

    def fail(self, domain: str, intent: str) -> bool:
        """Подсказка не сработала. `True` — селектор инвалидирован."""
        host = domain_of(domain)
        bucket = self._data.get(host) or {}
        entry = bucket.get(str(intent or ""))
        if entry is None:
            return False
        entry["fails"] = int(entry.get("fails") or 0) + 1
        if entry["fails"] >= FAIL_LIMIT:
            bucket.pop(str(intent), None)
            if not bucket:
                self._data.pop(host, None)
            return True
        return False

    def invalidate(self, domain: str, intent: Optional[str] = None) -> int:
        """Забыть домен целиком или одно намерение. Возвращает число записей."""
        host = domain_of(domain)
        if host not in self._data:
            return 0
        if intent is None:
            return len(self._data.pop(host) or {})
        bucket = self._data[host]
        removed = 1 if bucket.pop(str(intent), None) else 0
        if not bucket:
            self._data.pop(host, None)
        return removed

    def entries(self, domain: str) -> List[Dict[str, Any]]:
        """Что помним про домен — для отладки и тестов."""
        bucket = self._data.get(domain_of(domain)) or {}
        return [dict(entry) for entry in bucket.values()]

    def _drop_weakest(self) -> None:
        """Выбросить домен с наименьшей пользой, чтобы освободить место."""
        weakest = min(
            self._data,
            key=lambda host: sum(int(item.get("hits") or 0) for item in self._data[host].values()),
            default=None,
        )
        if weakest:
            self._data.pop(weakest, None)

    def summary(self) -> Dict[str, Any]:
        """Сводка памяти: домены, селекторы, попадания и промахи."""
        return {
            "schema": SCHEMA,
            "domains": len(self._data),
            "selectors": sum(len(bucket) for bucket in self._data.values()),
            "hits": self._hits,
            "misses": self._misses,
        }


__all__ = [
    "ENTRY_KEYS",
    "FAIL_LIMIT",
    "MAX_DOMAINS",
    "Memory",
    "SCHEMA",
    "StoreError",
    "domain_of",
]
