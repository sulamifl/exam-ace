"""Ограничители: то, что агент не имеет права сделать сам.

Пять правил, и все — отказы, а не предупреждения:

1. отправка формы требует либо **одноразового** токена подтверждения (его
   выдаёт человек в UI, а не агент), либо **явного согласия** «подай сам»,
   которое тоже одноразовое: одно согласие — одна отправка одного заявления;
2. согласие не отменяет живого браузера: `replay` (снимок экрана) не кликает
   никогда, даже с согласием — иначе агент «отправил бы» в пустоту;
3. значение, которое агент пишет в поле, обязано совпасть с профилем — иначе
   это подмена данных (в том числе «сайт уже подставил другое»);
4. число попыток на шаг и число отправок в час ограничено;
5. в журнал персональные данные не попадают: значения маскируются.

`Guard` хранит состояние в памяти процесса: токен и согласие живут минуты,
журнал — до конца прогона. Ничего из этого не пишется на диск.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Mapping, Optional

#: Версия политики.
SCHEMA = "issut_guard.v1"

#: Сколько раз можно пытаться выполнить один шаг, прежде чем сдаться.
MAX_ATTEMPTS = 3

#: Сколько отправок в час допускает человек (защита от «агент разослал всем»).
MAX_SUBMITS_PER_HOUR = 5

#: Сколько живёт токен подтверждения.
CONFIRM_TTL = 600

#: Сколько живёт согласие «подай сам». Короче токена: согласие выдаётся на
#: один прогон, а не на сутки вперёд.
CONSENT_TTL = 300

#: Намерения, значения которых нельзя показывать в журнале.
SENSITIVE_INTENTS = (
    "field:passport_number",
    "field:snils",
    "field:inn",
    "field:birth_date",
    "field:phone",
    "field:email",
)


class GuardError(ValueError):
    """Нарушение политики: шаг выполнять нельзя."""


class Refused(GuardError):
    """Именно отказ по правилу — так его и читает UI."""


def is_sensitive(intent: str) -> bool:
    """Секретное ли поле: паспорт, СНИЛС, ИНН и прочее."""
    return str(intent or "") in SENSITIVE_INTENTS


def mask(value: Any, *, keep: int = 4) -> str:
    """Маска значения: последние `keep` символов видны, остальное — звёздочки."""
    text = str(value if value is not None else "")
    if not text:
        return ""
    if len(text) <= keep:
        return "*" * len(text)
    return "*" * (len(text) - keep) + text[-keep:]


def redact(intent: str, value: Any) -> str:
    """Значение для журнала: у секретных полей — маска, у остальных — как есть."""
    if is_sensitive(intent):
        return mask(value)
    text = str(value if value is not None else "")
    return text if len(text) <= 120 else text[:117] + "…"


def check_value(intent: str, expected: Any, actual: Any) -> None:
    """Значение на странице обязано совпасть с профилем — иначе отказ."""
    left = str(expected if expected is not None else "").strip()
    right = str(actual if actual is not None else "").strip()
    if not right:
        return  # пусто — заполняем, это норма
    if left == right:
        return
    raise Refused(
        f"{intent}: на странице уже другое значение "
        f"({redact(intent, right)} ≠ {redact(intent, left)}) — подмена запрещена"
    )


class Guard:
    """Состояние прогона: попытки, отправки, подтверждения, журнал."""

    def __init__(
        self,
        *,
        max_attempts: int = MAX_ATTEMPTS,
        max_submits: int = MAX_SUBMITS_PER_HOUR,
        ttl: int = CONFIRM_TTL,
        consent_ttl: int = CONSENT_TTL,
        now: Optional[float] = None,
    ) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.max_submits = max(1, int(max_submits))
        self.ttl = max(1, int(ttl))
        self.consent_ttl = max(1, int(consent_ttl))
        self._now = now
        self._attempts: Dict[str, int] = {}
        self._tokens: Dict[str, Dict[str, Any]] = {}
        self._consents: Dict[str, Dict[str, Any]] = {}
        self._used: set = set()
        self._submits: List[float] = []
        self._journal: List[Dict[str, Any]] = []
        self._screenshots: List[str] = []

    # --- время -----------------------------------------------------------
    def now(self) -> float:
        return float(self._now() if callable(self._now) else time.time())

    # --- попытки ---------------------------------------------------------
    def before_step(self, intent: str) -> int:
        """Отметить попытку шага. Больше лимита — отказ."""
        count = self._attempts.get(intent, 0) + 1
        if count > self.max_attempts:
            raise Refused(f"{intent}: попыток {count - 1}, лимит {self.max_attempts}")
        self._attempts[intent] = count
        return count

    def attempts(self, intent: str) -> int:
        return self._attempts.get(intent, 0)

    def reset_attempts(self, intent: str) -> None:
        self._attempts.pop(intent, None)

    # --- отправки --------------------------------------------------------
    def _recent_submits(self) -> List[float]:
        border = self.now() - 3600.0
        self._submits = [at for at in self._submits if at >= border]
        return self._submits

    def can_submit(self) -> bool:
        """Есть ли ещё право на отправку в этом часе."""
        return len(self._recent_submits()) < self.max_submits

    def note_submit(self) -> None:
        if not self.can_submit():
            raise Refused(f"отправок за час уже {self.max_submits} — дальше человек сам")
        self._submits.append(self.now())

    # --- подтверждение ---------------------------------------------------
    def issue(self, application_id: str) -> Dict[str, Any]:
        """Выдать одноразовый токен подтверждения для заявления."""
        target = str(application_id or "").strip()
        if not target:
            raise GuardError("подтверждение: не указано заявление")
        issued = self.now()
        token = f"{target}.{int(issued)}.{len(self._tokens) + 1}"
        record = {
            "token": token,
            "application_id": target,
            "issued_at": int(issued),
            "expires_at": int(issued) + self.ttl,
        }
        self._tokens[token] = record
        return dict(record)

    def consume(self, token: Optional[str], application_id: str) -> Dict[str, Any]:
        """Погасить токен. Повторный, чужой или просроченный — отказ."""
        record = self._tokens.get(str(token or ""))
        if record is None:
            raise Refused("подтверждение: токен неизвестен")
        if record["token"] in self._used:
            raise Refused("подтверждение: токен уже использован")
        if str(record["application_id"]) != str(application_id or "").strip():
            raise Refused("подтверждение: токен выдан для другого заявления")
        if self.now() > float(record["expires_at"]):
            raise Refused("подтверждение: токен просрочен")
        self._used.add(record["token"])
        self.note_submit()
        return dict(record)

    def pending(self) -> List[Dict[str, Any]]:
        """Токены, которые ещё не погашены."""
        return [dict(item) for item in self._tokens.values() if item["token"] not in self._used]

    # --- согласие «подай сам» -------------------------------------------
    def grant_consent(self, application_id: str, *, note: str = "") -> Dict[str, Any]:
        """Человек разрешил агенту отправить сам. Одно согласие — одна отправка.

        Согласие не токен и не секрет: оно живёт в памяти процесса, привязано к
        заявлению и гаснет при первой отправке. Повторный ``run`` с тем же
        заявлением потребует нового согласия — это и есть разница между «разрешил
        один раз» и «разрешил навсегда».
        """
        target = str(application_id or "").strip()
        if not target:
            raise GuardError("согласие: не указано заявление")
        granted = self.now()
        record = {
            "application_id": target,
            "granted_at": int(granted),
            "expires_at": int(granted) + self.consent_ttl,
            "note": str(note or ""),
            "used": False,
        }
        self._consents[target] = record
        return dict(record)

    def consent(self, application_id: str) -> Optional[Dict[str, Any]]:
        """Действующее согласие по заявлению или ``None``."""
        record = self._consents.get(str(application_id or "").strip())
        if record is None or record["used"]:
            return None
        if self.now() > float(record["expires_at"]):
            return None
        return dict(record)

    def consume_consent(self, application_id: str) -> Dict[str, Any]:
        """Погасить согласие. Нет, просрочено, уже использовано — отказ."""
        target = str(application_id or "").strip()
        record = self._consents.get(target)
        if record is None:
            raise Refused("согласие: человек не разрешал отправку — нужен токен подтверждения")
        if record["used"]:
            raise Refused("согласие: уже использовано — нужен новый явный ответ человека")
        if self.now() > float(record["expires_at"]):
            raise Refused("согласие: просрочено — спросите человека заново")
        record["used"] = True
        self.note_submit()
        return dict(record)

    def has_consent(self, application_id: str) -> bool:
        """Есть ли действующее согласие по этому заявлению."""
        return self.consent(application_id) is not None

    # --- журнал ----------------------------------------------------------
    def record(
        self,
        action: str,
        *,
        intent: str = "",
        value: Any = "",
        status: str = "ok",
        screenshot: str = "",
    ) -> Dict[str, Any]:
        """Строка журнала. Значение маскируется, если поле секретное."""
        entry = {
            "at": int(self.now()),
            "action": str(action),
            "intent": str(intent or ""),
            "status": str(status),
            "value": redact(intent, value) if value != "" else "",
            "screenshot": str(screenshot or ""),
        }
        if entry["screenshot"]:
            self._screenshots.append(entry["screenshot"])
        self._journal.append(entry)
        return entry

    @property
    def journal(self) -> List[Dict[str, Any]]:
        return [dict(item) for item in self._journal]

    @property
    def screenshots(self) -> List[str]:
        return list(self._screenshots)

    def summary(self) -> Dict[str, Any]:
        """Что было: шаги, отказы, отправки, попытки (без значений полей)."""
        refused = [item for item in self._journal if item["status"] != "ok"]
        return {
            "schema": SCHEMA,
            "steps": len(self._journal),
            "refused": len(refused),
            "submits": len(self._recent_submits()),
            "screenshots": len(self._screenshots),
            "attempts": dict(self._attempts),
            "pending_confirmations": len(self.pending()),
            "consents_left": sum(
                1
                for item in self._consents.values()
                if not item["used"] and self.now() <= float(item["expires_at"])
            ),
        }


def guard_from(settings: Optional[Mapping[str, Any]] = None) -> Guard:
    """Собрать ограничитель из настроек, не доверяя значениям извне."""
    settings = settings if isinstance(settings, Mapping) else {}
    return Guard(
        max_attempts=settings.get("max_attempts") or MAX_ATTEMPTS,
        max_submits=settings.get("max_submits") or MAX_SUBMITS_PER_HOUR,
        ttl=settings.get("ttl") or CONFIRM_TTL,
    )


__all__ = [
    "CONFIRM_TTL",
    "CONSENT_TTL",
    "Guard",
    "GuardError",
    "MAX_ATTEMPTS",
    "MAX_SUBMITS_PER_HOUR",
    "Refused",
    "SCHEMA",
    "SENSITIVE_INTENTS",
    "check_value",
    "guard_from",
    "is_sensitive",
    "mask",
    "redact",
]
