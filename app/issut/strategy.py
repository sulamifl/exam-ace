"""Стратегия подачи: профиль + заявление + граф экрана → план шагов.

План — это **данные**, а не код: список шагов (`fill` / `upload` / `submit`) и
список задач человеку (чего не хватает). Такой план можно показать до запуска,
сравнить с профилем и сохранить в журнал — агент ничего не решает по дороге.

Два правила, которые здесь зафиксированы:

* очередь заявок идёт от безопасных к целевым (`safe → balanced → ambitious`),
  потому что первая подача выявляет требования сайта, пока риск мал;
* данных агент не придумывает: нет значения в профиле или файла в материалах —
  это задача пользователю, а не догадка.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

#: Версия плана.
SCHEMA = "issut_plan.v1"

#: Больше шагов на одну анкету не бывает — иначе это не анкета, а сайт.
MAX_STEPS = 60

#: Порядок риска: сначала то, что почти наверняка пройдёт.
RISK_ORDER = ("safe", "balanced", "ambitious")

#: Порядок заполнения полей — от устойчивых к «плавающим».
FIELD_ORDER = (
    "field:last_name",
    "field:first_name",
    "field:full_name",
    "field:birth_date",
    "field:passport_number",
    "field:snils",
    "field:inn",
    "field:email",
    "field:phone",
    "field:exam_score",
    "field:program",
)

#: Поля, которые заполняются файлом, а не текстом: намерение → вид документа.
DOC_BY_INTENT = {
    "field:diploma": "diploma",
    "field:transcript": "transcript",
}

#: Что считается материалами, без которых подача бессмысленна.
NEEDED_DOCS = ("passport", "diploma", "transcript")

#: Шаг отправки: его выполняет executor только после подтверждения человека.
STEP_SUBMIT = "submit"

#: Статусы плана.
STATUS_READY = "ready"
STATUS_NEEDS_USER = "needs_user"
STATUS_BLOCKED = "blocked"


class StrategyError(ValueError):
    """Заявление или граф не годятся для плана."""


def _key(intent: str) -> str:
    """`field:passport_number` → `passport_number`."""
    return str(intent or "").split(":", 1)[-1]


#: Как люди и разные вузы называют одно и то же поле. Профиль студента
#: приходит из анкеты exam-ace, но у вуза США это `gpa`, у китайского — `hsk`,
#: у британского — `ielts`: без синонимов половина полей осталась бы пустой.
PROFILE_ALIASES = {
    "full_name": ("full_name", "fullname", "name", "applicant_name", "fio", "фио"),
    "first_name": ("first_name", "given_name", "forename", "vorname", "имя"),
    "last_name": ("last_name", "surname", "family_name", "nachname", "фамилия"),
    "passport_number": ("passport_number", "passport", "passport_no", "id_number", "паспорт"),
    "birth_date": ("birth_date", "dob", "date_of_birth", "geburtsdatum", "дата_рождения"),
    "email": ("email", "e_mail", "mail", "почта"),
    "phone": ("phone", "tel", "mobile", "telefon", "телефон"),
    "exam_score": ("exam_score", "score", "gpa", "sat", "hsk", "ielts", "toefl", "балл"),
    "program": ("program", "programme", "major", "course", "специальность"),
    "diploma": ("diploma", "аттестат", "certificate"),
    "transcript": ("transcript", "выписка"),
    "snils": ("snils", "снилс"),
    "inn": ("inn", "инн"),
    "consent": ("consent", "согласие"),
}


def value_for(profile: Mapping[str, Any], intent: str) -> str:
    """Значение из профиля: по намерению, короткому ключу и синониму вуза."""
    if not isinstance(profile, Mapping):
        return ""
    key = _key(intent)
    for name in (intent, key) + tuple(PROFILE_ALIASES.get(key, ())):
        raw = profile.get(name)
        if raw is None or raw == "":
            continue
        if isinstance(raw, bool):
            return "да" if raw else ""
        return str(raw).strip()
    return ""


def asset_for(assets: Mapping[str, Any], kind: str) -> str:
    """Путь к файлу документа: `assets["diploma"]` или `assets["field:diploma"]`."""
    if not isinstance(assets, Mapping):
        return ""
    for name in (kind, f"field:{kind}"):
        raw = assets.get(name)
        if raw:
            return str(raw).strip()
    return ""


def _documents(application: Mapping[str, Any]) -> Dict[str, str]:
    """Уже приложенные к заявлению документы: вид → uri."""
    found: Dict[str, str] = {}
    for doc in application.get("documents") or []:
        if not isinstance(doc, Mapping):
            continue
        kind = str(doc.get("kind") or "").strip().lower()
        uri = str(doc.get("uri") or "").strip()
        if kind and uri:
            found[kind] = uri
    return found


def _task(kind: str, intent: str, title: str) -> Dict[str, Any]:
    return {"kind": kind, "intent": intent, "title": title}


def plan(
    application: Mapping[str, Any],
    graph: Mapping[str, Any],
    *,
    profile: Optional[Mapping[str, Any]] = None,
    assets: Optional[Mapping[str, Any]] = None,
    confirm_required: bool = True,
) -> Dict[str, Any]:
    """Собрать план по анкете. Ошибок не скрывает: непонятное — в задачи."""
    if not isinstance(application, Mapping):
        raise StrategyError("заявление: ожидался объект")
    if not isinstance(graph, Mapping) or not isinstance(graph.get("nodes"), list):
        raise StrategyError("граф экрана: нет узлов")

    from . import perception  # локальный импорт: слой не тянет за собой лишнего

    source = profile if profile is not None else application.get("profile") or {}
    stored = _documents(application)
    steps: List[Dict[str, Any]] = []
    tasks: List[Dict[str, Any]] = []

    # Порядок полей — как на странице: человек (и сайт) ждёт сверху вниз.
    for node in perception.fields(graph):
        intent = str(node.get("intent") or "")
        if not intent:
            continue
        if intent in DOC_BY_INTENT:
            kind = DOC_BY_INTENT[intent]
            uri = asset_for(assets or {}, kind) or stored.get(kind, "")
            if not uri:
                tasks.append(_task("document", intent, f"нет файла: {kind}"))
                continue
            steps.append({"action": "upload", "intent": intent, "kind": kind, "source": uri})
            continue
        value = value_for(source, intent)
        if not value:
            if intent == "field:consent":
                steps.append({"action": "fill", "intent": intent, "value": "да", "origin": "consent"})
                continue
            tasks.append(_task("field", intent, f"нет значения: {_key(intent)}"))
            continue
        steps.append({"action": "fill", "intent": intent, "value": value, "origin": "profile"})

    submit = perception.submit_node(graph)
    if submit is None and (perception.find(graph, "action:next")
                           or perception.find(graph, "action:save")):
        # Многошаговая анкета: экран кончается «Далее»/«Сохранить», отправка —
        # на последнем шаге. Это не блокировка: исполнитель пройдёт экраны сам.
        status = STATUS_NEEDS_USER
    elif submit is None:
        tasks.append(_task("page", "action:submit", "на странице нет кнопки отправки"))
        status = STATUS_BLOCKED
    else:
        steps.append({
            "action": STEP_SUBMIT,
            "intent": "action:submit",
            "requires": "confirm" if confirm_required else "none",
        })
        status = STATUS_NEEDS_USER if tasks else STATUS_READY

    if len(steps) > MAX_STEPS:
        raise StrategyError(f"план: шагов больше {MAX_STEPS}")

    return {
        "schema": SCHEMA,
        "application_id": str(application.get("id") or ""),
        "program_id": str(application.get("program_id") or ""),
        "status": status,
        "steps": steps,
        "tasks": tasks,
        # Профиль и файлы остаются в плане: у многошаговой анкеты каждый новый
        # экран — новый план, и значения для него берутся отсюда, а не из воздуха.
        "profile": dict(source) if isinstance(source, Mapping) else {},
        "assets": dict(assets) if isinstance(assets, Mapping) else {},
        "page": {
            "url": str(graph.get("url") or ""),
            "title": str(graph.get("title") or ""),
            "fields": len(perception.fields(graph)),
            "actions": len(perception.actions(graph)),
        },
    }


def fills(plan_value: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Только заполнение и загрузка — без отправки."""
    return [step for step in plan_value.get("steps") or [] if step.get("action") != STEP_SUBMIT]


def submit_step(plan_value: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Шаг отправки, если он вообще есть в плане."""
    for step in plan_value.get("steps") or []:
        if step.get("action") == STEP_SUBMIT:
            return step
    return None


def documents_ready(plan_value: Mapping[str, Any]) -> bool:
    """Все ли материалы на месте (иначе подача — потеря времени)."""
    return not [task for task in plan_value.get("tasks") or [] if task.get("kind") == "document"]


def order(
    applications: Iterable[Mapping[str, Any]],
    programs: Optional[Mapping[str, Mapping[str, Any]]] = None,
    *,
    today: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Очередь подач: сначала безопасные, внутри — по близости дедлайна."""
    items: List[Dict[str, Any]] = []
    for application in applications:
        if not isinstance(application, Mapping):
            continue
        status = str(application.get("status") or "draft")
        if status != "draft":
            continue
        program = (programs or {}).get(str(application.get("program_id") or ""), {})
        risk = str(program.get("risk") or "balanced")
        deadline = str(program.get("deadline") or "9999-12-31")
        items.append({
            "application_id": str(application.get("id") or ""),
            "program_id": str(application.get("program_id") or ""),
            "risk": risk,
            "deadline": deadline,
            "reason": f"риск {risk}, дедлайн {deadline}",
        })
    rank = {name: index for index, name in enumerate(RISK_ORDER)}
    items.sort(key=lambda item: (rank.get(item["risk"], len(rank)), item["deadline"]))
    for index, item in enumerate(items, start=1):
        item["order"] = index
        if today and item["deadline"] < str(today):
            item["reason"] += " · дедлайн прошёл"
    return items


def describe(plan_value: Mapping[str, Any]) -> str:
    """Строка для журнала: столько-то шагов, столько-то задач, такой статус."""
    steps = len(plan_value.get("steps") or [])
    tasks = len(plan_value.get("tasks") or [])
    return (
        f"план {plan_value.get('application_id') or '—'}: "
        f"шагов {steps}, задач {tasks}, статус {plan_value.get('status')}"
    )


def summary(plan_value: Mapping[str, Any]) -> Dict[str, Any]:
    """Короткая сводка для API: без значений полей, только счётчики."""
    return {
        "status": plan_value.get("status"),
        "fills": len([s for s in plan_value.get("steps") or [] if s.get("action") == "fill"]),
        "uploads": len([s for s in plan_value.get("steps") or [] if s.get("action") == "upload"]),
        "submit": submit_step(plan_value) is not None,
        "tasks": [task.get("title") for task in plan_value.get("tasks") or []],
    }


__all__ = [
    "DOC_BY_INTENT",
    "FIELD_ORDER",
    "MAX_STEPS",
    "NEEDED_DOCS",
    "RISK_ORDER",
    "SCHEMA",
    "STATUS_BLOCKED",
    "STATUS_NEEDS_USER",
    "STATUS_READY",
    "STEP_SUBMIT",
    "StrategyError",
    "asset_for",
    "describe",
    "documents_ready",
    "fills",
    "order",
    "plan",
    "submit_step",
    "summary",
    "value_for",
]
