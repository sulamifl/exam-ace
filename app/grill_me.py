"""🍖 Grill Me — навык «допросить до задачи» для модулей выбора.

Зачем это нужно
---------------
Во всех пяти продуктах есть место, где ИИ сразу выдаёт результат: подбор
вуза (Saiyan, LeadAI), подбор специальности и программы (exam-ace, Shunyi),
рекомендация по приёмной кампании (EduOS). Пользователь вводит три слова
(«хочу в Германию») — и получает список, который к его реальной ситуации
не имеет отношения: не тот бюджет, не тот дедлайн, не тот язык.

`/grill-me` меняет логику: агент **не** отвечает, пока не собран профиль.
Он задаёт по одному вопросу, каждый следующий зависит от предыдущих, и
только потом отдаёт управление модулю выбора — уже с профилем.

Контракт (`grill_profile.v1`)
----------------------------
Слоты фиксированы, чтобы профиль читался любым продуктом:

    goal         что человек хочет (вуз/специальность/страна/программа)
    level        чем меряется: баллы, оценки, язык, опыт
    budget       сколько денег в год реально есть
    countries    куда готов ехать
    languages    на каком языке готов учиться
    deadline     когда надо подать
    risk         стратегия: «наверняка» / «сбалансированно» / «в мечту»
    constraints  визы, семья, работа, здоровье, прочее «нельзя»

Правила движка
--------------
1. Один вопрос за раз. Порядок — по `blocking` и `weight`: сначала то, без
   чего рекомендация бессмысленна (goal, level, budget).
2. Вопрос переформулируется под уже данные ответы — не «какой бюджет?», а
   «при IELTS 6.5 и Германии 8 000 € в год реально?».
3. «Не знаю» **не** заполняет слот: он превращается в `assumption` —
   допущение, которое модуль выбора обязан показать пользователю.
4. Стоп: все `blocking` заполнены, ИЛИ задано `MAX_QUESTIONS`, ИЛИ
   пользователь сказал «хватит». В последних двух случаях профиль
   `partial`, а не «готов».
5. Результат — не текст, а значение: `profile`, `assumptions`, `missing`,
   `completeness`, `next` (что вызвать). Так модуль выбора не зависит от
   того, кто задавал вопросы.

Модуль ничего не знает ни про HTTP, ни про LLM, ни про БД: только чистая
функция «состояние → состояние». Поэтому он побайтово переносится в другие
продукты (Saiyan, exam-ace, Shunyi) и портируется в JS (LeadAI).
"""

from __future__ import annotations

import hashlib
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SCHEMA = "grill_profile.v1"

#: Предел вопросов: после него профиль закрывается как `partial`. Число не
#: «круглое»: девять вопросов — это тот момент, когда пользователь ещё
#: отвечает, а не бросает чат.
MAX_QUESTIONS = 9

#: Слова, которыми человек говорит «не знаю». Регистр и пунктуация снимаются.
_UNKNOWN_WORDS = (
    "не знаю", "незнаю", "не уверен", "не уверена", "хз", "неизвестно",
    "не решил", "не решила", "пока нет", "idk", "dont know", "don't know",
    "unknown", "no idea", "n/a", "нет данных",
)

#: Слова-стопы: «хватит спрашивать».
_STOP_WORDS = (
    "хватит", "достаточно", "хорош", "давай результат", "покажи результат",
    "stop", "enough", "finish", "go",
)

STATUS_ASKING = "asking"
STATUS_READY = "ready"
STATUS_PARTIAL = "partial"


class GrillError(ValueError):
    """Некорректный переход состояния (безопасное сообщение)."""


# -------------------------------------------------------------------------
# Слоты
# -------------------------------------------------------------------------

#: `blocking` — без слота рекомендация бессмысленна; `weight` — порядок
#: внутри группы; `hint` — что подставить, если человек ответил «не знаю».
SLOTS: Tuple[Dict[str, Any], ...] = (
    {
        "key": "goal",
        "question": "Куда вы целитесь: вуз, специальность, страна или программа?",
        "why": "Без цели подбор превращается в список всего подряд.",
        "blocking": True,
        "weight": 100,
        "hint": "например: «магистратура по Data Science в Германии»",
        "assumption": "цель не уточнена — рассматриваются все направления",
    },
    {
        "key": "level",
        "question": "Что у вас уже есть из «входных»: баллы, оценки, язык, опыт?",
        "why": "Проходной балл и язык отсекают большинство вариантов.",
        "blocking": True,
        "weight": 90,
        "hint": "например: «IELTS 6.5, GPA 4.2/5, бакалавр экономики»",
        "assumption": "уровень неизвестен — программы подбираются по нижней границе",
    },
    {
        "key": "budget",
        "question": "Сколько в год реально есть на обучение и жизнь?",
        "why": "Бюджет решает, нужна ли стипендия и какие страны вообще открыты.",
        "blocking": True,
        "weight": 80,
        "hint": "например: «до 10 000 € в год, стипендия нужна»",
        "assumption": "бюджет не назван — считаем, что нужна стипендия или грант",
    },
    {
        "key": "countries",
        "question": "В какие страны готовы ехать, а какие — нет?",
        "why": "Страна меняет язык, визы, стоимость и сроки.",
        "blocking": False,
        "weight": 70,
        "hint": "например: «Германия, Чехия; США не хочу»",
        "assumption": "география не ограничена",
    },
    {
        "key": "languages",
        "question": "На каком языке готовы учиться?",
        "why": "Программы на местном языке требуют сертификата, не только желания.",
        "blocking": False,
        "weight": 60,
        "hint": "например: «английский; немецкий учу с нуля»",
        "assumption": "язык обучения — английский",
    },
    {
        "key": "deadline",
        "question": "К какому сроку нужна подача?",
        "why": "Дедлайн отсекает набор, который уже закрылся.",
        "blocking": False,
        "weight": 50,
        "hint": "например: «до марта следующего года»",
        "assumption": "срок — ближайший открытый набор",
    },
    {
        "key": "risk",
        "question": "Какая стратегия ближе: «наверняка», «сбалансированно» или «в мечту»?",
        "why": "От этого зависит, сколько вузов и с каким риском предлагать.",
        "blocking": False,
        "weight": 40,
        "hint": "например: «сбалансированно: 2 надёжных, 2 средних, 1 мечта»",
        "assumption": "стратегия сбалансированная",
    },
    {
        "key": "constraints",
        "question": "Есть ограничения, которые нельзя обойти: визы, семья, работа, здоровье?",
        "why": "Ограничение, о котором не спросили, ломает весь план.",
        "blocking": False,
        "weight": 30,
        "hint": "например: «нельзя уезжать больше чем на год»",
        "assumption": "жёстких ограничений нет",
    },
)

#: Что вызывать после профиля — по продукту. Значения совпадают с именами
#: модулей выбора, чтобы роутер не изобретал соответствие.
NEXT_BY_MODULE: Dict[str, str] = {
    "eduos": "admissions",
    "saiyan": "matching",
    "exam-ace": "admissions.strategy",
    "examace": "admissions.strategy",
    "shunyi-pro": "program",
    "shunyipro": "program",
    "leadai": "recommendations",
}


def slot_by_key(key: str) -> Optional[Dict[str, Any]]:
    for slot in SLOTS:
        if slot["key"] == key:
            return dict(slot)
    return None


def slot_keys() -> Tuple[str, ...]:
    return tuple(slot["key"] for slot in SLOTS)


def _ordered_slots(slots: Sequence[Dict[str, Any]] = SLOTS) -> List[Dict[str, Any]]:
    return sorted(slots, key=lambda s: (-int(s["weight"]), s["key"]))


def _normalize(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def is_unknown(value: Any) -> bool:
    """Ответ «не знаю» — это не пустая строка, а отдельный факт."""
    text = _normalize(value)
    if not text:
        return True
    return any(word == text or text.startswith(word) for word in _UNKNOWN_WORDS)


def is_stop(value: Any) -> bool:
    text = _normalize(value).strip(" .!?,")
    return any(text == word or text.startswith(word) for word in _STOP_WORDS)


# -------------------------------------------------------------------------
# Состояние
# -------------------------------------------------------------------------

def new_session(module: str, *, seed: Optional[Dict[str, Any]] = None,
                now: Optional[float] = None) -> Dict[str, Any]:
    """Новая сессия допроса. ``seed`` — уже известное (из профиля/анкеты)."""
    moment = time.time() if now is None else now
    name = str(module or "eduos").strip().lower() or "eduos"
    answers: Dict[str, str] = {}
    assumptions: Dict[str, str] = {}
    for key, value in (seed or {}).items():
        if key not in slot_keys():
            continue
        if is_unknown(value):
            slot = slot_by_key(key) or {}
            assumptions[key] = str(slot.get("assumption") or "")
            continue
        answers[key] = str(value).strip()
    digest = hashlib.sha256(f"{name}:{moment}:{len(answers)}".encode("utf-8")).hexdigest()
    return {
        "id": f"grill-{digest[:16]}",
        "schema": SCHEMA,
        "module": name,
        "answers": answers,
        "assumptions": assumptions,
        "asked": [],
        "created_at": moment,
        "updated_at": moment,
        "status": STATUS_ASKING,
    }


def _filled(state: Dict[str, Any], key: str) -> bool:
    return bool((state.get("answers") or {}).get(key))


def blocking_missing(state: Dict[str, Any]) -> List[str]:
    return [s["key"] for s in SLOTS if s["blocking"] and not _filled(state, s["key"])]


def _context(state: Dict[str, Any]) -> str:
    """Хвост вопроса, собранный из уже данных ответов."""
    answers = state.get("answers") or {}
    parts: List[str] = []
    level = answers.get("level")
    goal = answers.get("goal")
    budget = answers.get("budget")
    countries = answers.get("countries")
    if level:
        parts.append(f"при «{level}»")
    if countries:
        parts.append(f"и направлении «{countries}»")
    elif goal:
        parts.append(f"и цели «{goal}»")
    if budget:
        parts.append(f"с бюджетом «{budget}»")
    if not parts:
        return ""
    return " Уточню с учётом уже сказанного: " + " ".join(parts) + " —"


def next_question(state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Следующий вопрос или ``None``, если спрашивать больше не о чем."""
    asked = list(state.get("asked") or [])
    if len(asked) >= MAX_QUESTIONS:
        return None
    for slot in _ordered_slots():
        if _filled(state, slot["key"]):
            continue
        if slot["key"] in (state.get("assumptions") or {}):
            continue
        question = slot["question"]
        context = _context(state)
        if context:
            question = f"{question}{context}"
        return {
            "key": slot["key"],
            "question": question,
            "why": slot["why"],
            "hint": slot["hint"],
            "blocking": bool(slot["blocking"]),
            "index": len(asked) + 1,
            "of_max": MAX_QUESTIONS,
        }
    return None


def answer(state: Dict[str, Any], key: str, value: Any,
           *, now: Optional[float] = None) -> Dict[str, Any]:
    """Принять ответ. Возвращает новое состояние (исходное не меняется)."""
    slot = slot_by_key(key)
    if slot is None:
        raise GrillError(f"Неизвестный слот: {key!r}")
    moment = time.time() if now is None else now
    updated = {
        **state,
        "answers": dict(state.get("answers") or {}),
        "assumptions": dict(state.get("assumptions") or {}),
        "asked": list(state.get("asked") or []),
        "updated_at": moment,
    }
    if is_stop(value):
        updated["asked"].append({"key": key, "value": "__stop__", "at": moment})
        # "Хватит вопросов" closes the slot as an assumption. Without this the same
        # question came back as the next one and the screen looked frozen on Q3.
        updated["assumptions"][key] = str(slot.get("assumption") or "")
        updated["status"] = STATUS_PARTIAL
        return updated

    updated["asked"].append({"key": key, "value": str(value or "").strip(), "at": moment})
    if is_unknown(value):
        updated["assumptions"][key] = str(slot["assumption"])
        updated["answers"].pop(key, None)
    else:
        updated["answers"][key] = str(value).strip()
        updated["assumptions"].pop(key, None)
    updated["status"] = _status(updated)
    return updated


def _status(state: Dict[str, Any]) -> str:
    if state.get("status") == STATUS_PARTIAL:
        return STATUS_PARTIAL
    asked = list(state.get("asked") or [])
    if asked and str(asked[-1].get("value") or "") == "__stop__":
        return STATUS_PARTIAL
    if not blocking_missing(state):
        return STATUS_READY
    # Вопросы кончились (лимит или все слоты закрыты допущениями), а
    # блокирующие так и не заполнены — это `partial`, а не вечное `asking`:
    # иначе сессия висела бы в статусе «спрашиваю», не задав ни вопроса.
    if next_question(state) is None:
        return STATUS_PARTIAL
    return STATUS_ASKING


def is_complete(state: Dict[str, Any]) -> bool:
    return _status(state) == STATUS_READY


def _risk_split(risk: str) -> List[Dict[str, str]]:
    """Раскладка стратегии в доли — модуль выбора читает её, а не догадки."""
    text = _normalize(risk)
    if any(word in text for word in ("наверняк", "safe", "надёж", "надеж")):
        return [
            {"bucket": "safe", "share": "0.7"},
            {"bucket": "target", "share": "0.3"},
            {"bucket": "reach", "share": "0.0"},
        ]
    if any(word in text for word in ("мечт", "reach", "ambit", "агрес")):
        return [
            {"bucket": "safe", "share": "0.2"},
            {"bucket": "target", "share": "0.3"},
            {"bucket": "reach", "share": "0.5"},
        ]
    return [
        {"bucket": "safe", "share": "0.4"},
        {"bucket": "target", "share": "0.4"},
        {"bucket": "reach", "share": "0.2"},
    ]


def finish(state: Dict[str, Any], *, now: Optional[float] = None) -> Dict[str, Any]:
    """Собрать `grill_profile.v1` для модуля выбора."""
    moment = time.time() if now is None else now
    answers = dict(state.get("answers") or {})
    assumptions = dict(state.get("assumptions") or {})
    missing = [s["key"] for s in SLOTS if not answers.get(s["key"])]
    completeness = round(len(answers) / float(len(SLOTS)), 3)
    status = _status(state)
    module = str(state.get("module") or "eduos")
    profile = {
        "schema": SCHEMA,
        "session_id": state.get("id"),
        "module": module,
        "answers": answers,
        "assumptions": assumptions,
        "missing": missing,
        "completeness": completeness,
        "status": status,
        "questions_asked": len(state.get("asked") or []),
        "strategy": _risk_split(answers.get("risk") or ""),
        "next": NEXT_BY_MODULE.get(module, "recommendations"),
        "finished_at": moment,
    }
    return profile


def describe(profile: Dict[str, Any]) -> str:
    """Короткая строка для логов и для кнопки «что я понял»."""
    if profile.get("status") != STATUS_READY:
        return (
            f"Профиль неполный ({profile.get('completeness', 0):.0%}): "
            f"не хватает {', '.join(profile.get('missing') or []) or 'ничего'}"
        )
    return (
        f"Профиль собран: цель «{profile['answers'].get('goal')}», "
        f"бюджет «{profile['answers'].get('budget')}», "
        f"допущений {len(profile.get('assumptions') or {})}"
    )


__all__ = [
    "GrillError",
    "MAX_QUESTIONS",
    "NEXT_BY_MODULE",
    "SCHEMA",
    "SLOTS",
    "STATUS_ASKING",
    "STATUS_PARTIAL",
    "STATUS_READY",
    "answer",
    "blocking_missing",
    "describe",
    "finish",
    "is_complete",
    "is_stop",
    "is_unknown",
    "new_session",
    "next_question",
    "slot_by_key",
    "slot_keys",
]
