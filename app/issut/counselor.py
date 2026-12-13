"""🤖 AI-советник подачи — LLM поверх детерминированного плана ISSUT.

Почему модель стоит именно здесь, а не в `executor`: LLM умеет объяснять,
приоритизировать и писать человеческим языком, но не имеет права придумывать
значения полей. Заполнение анкеты остаётся за [`strategy`](strategy.py:1) и
[`executor`](executor.py:1), где каждое значение сверяется с профилем
(`guardrails`). Поэтому советник получает **уже посчитанный** план, задачи и
рекомендации и возвращает только текст.

Три правила зафиксированы в коде, а не только в описании:

* **Без ключа — не врём.** Модуль работает, но помечает ответ `source="rules"`:
  тот же совет собирается детерминированно из плана, и UI честно пишет
  «правила», а не «ИИ».
* **Сеть не ломает продукт.** Ошибка провайдера не превращается в 500: совет
  деградирует до правил с `degraded=True` и причиной в `error`.
* **Ключ не уезжает в ответы.** `settings()` отдаёт модель, адрес и таймаут, но
  никогда сам токен.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Dict, List, Mapping, Optional

#: Ключ провайдера. Без него советник работает в режиме правил.
ENV_KEY = "ISSUT_LLM_API_KEY"
#: Те же ключи, что уже носит остальной продукт (тьютор, контент-фабрика).
#: Один ключ в окружении хоста должен зажигать всех: иначе на проде картинки
#: генерируются, а советник честно пишет «LLM не подключён» — и это выглядит
#: как поломка модуля, а не как незаполненная переменная.
ENV_KEY_FALLBACKS: tuple[str, ...] = ("DEEPSEEK_API_KEY", "FACTORY_LLM_API_KEY", "OPENAI_API_KEY")
#: OpenAI-совместивый базовый адрес; по умолчанию — DeepSeek.
ENV_BASE_URL = "ISSUT_LLM_BASE_URL"
ENV_MODEL = "ISSUT_LLM_MODEL"
ENV_TIMEOUT = "ISSUT_LLM_TIMEOUT"

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_TIMEOUT = 30.0

SOURCE_LLM = "llm"
SOURCE_RULES = "rules"

#: Человеческие имена документов. API носит коды (`passport`), а студент читает
#: совет глазами — «Не хватает документов: passport» выглядит как лог, не как ответ.
DOC_NAMES = {
    "passport": ("паспорт", "passport"),
    "diploma": ("аттестат/диплом", "school certificate or diploma"),
    "transcript": ("выписка оценок", "transcript"),
    "photo": ("фото", "photo"),
    "hsk": ("сертификат HSK", "HSK certificate"),
    "ielts": ("сертификат IELTS", "IELTS certificate"),
    "recommendation": ("рекомендательное письмо", "recommendation letter"),
}

#: Человеческие имена полей анкеты: `нет значения: full_name` — это лог движка,
#: а студент пришёл узнать, что от него требуется.
FIELD_NAMES = {
    "last_name": ("фамилия", "last name"),
    "first_name": ("имя", "first name"),
    "full_name": ("ФИО", "full name"),
    "birth_date": ("дата рождения", "date of birth"),
    "passport_number": ("номер паспорта", "passport number"),
    "snils": ("СНИЛС", "SNILS"),
    "inn": ("ИНН", "INN"),
    "email": ("эл. почта", "email"),
    "phone": ("телефон", "phone"),
    "exam_score": ("балл экзамена", "exam score"),
    "program": ("программа", "programme"),
}


#: `strategy.summary` отдаёт задачи строкой («нет значения: full_name»), а не
#: объектом: разбираем её, чтобы код поля не доходил до студента.
TASK_CODE = re.compile(r"^(нет значения|нет файла|missing value|missing file):\s*(\S+)$")


def _task_text(task: Any, ru: bool) -> str:
    """Задача плана человеческим языком: коды полей и документов → названия."""
    if isinstance(task, Mapping):
        task = task.get("title") or ""
    text = str(task or "")
    match = TASK_CODE.match(text)
    if not match:
        return text
    is_file = "файла" in match.group(1) or "file" in match.group(1)
    table = DOC_NAMES if is_file else FIELD_NAMES
    label = table.get(match.group(2), (match.group(2), match.group(2)))[0 if ru else 1]
    if ru:
        return f"{'нет файла' if is_file else 'нет значения'}: {label}"
    return f"{'missing file' if is_file else 'missing value'}: {label}"


#: Что продукт обещает на лендинге и в кабинете. Один список — одна правда:
#: экран и маркетинг читают его из `/api/admissions/counselor`, а не из копий.
BENEFITS = (
    "Разбирает профиль и говорит, какие вузы реальны, а какие — самообман.",
    "Собирает очередь подач safe → balanced → ambitious и объясняет порядок.",
    "Показывает, каких документов не хватает, до начала заполнения анкеты.",
    "Заполняет формы заявления по смыслу полей и останавливается перед отправкой.",
    "Пишет по шагам, что произошло в прогоне: заполнено, загружено, ждёт человека.",
)

LANGUAGES = {"ru": "по-русски", "en": "in English"}


class LLMError(RuntimeError):
    """Провайдер ответил ошибкой или таймаутом; текст уже пригоден для лога."""


def _key() -> tuple[str, str]:
    """Первый заданный ключ и имя его переменной (значение наружу не идёт)."""
    for name in (ENV_KEY, *ENV_KEY_FALLBACKS):
        value = (os.environ.get(name) or "").strip()
        if value:
            return value, name
    return "", ""


def settings() -> Dict[str, Any]:
    """Публичная часть конфигурации: без ключа, его здесь нет по замыслу."""
    key, key_env = _key()
    timeout = DEFAULT_TIMEOUT
    raw = (os.environ.get(ENV_TIMEOUT) or "").strip()
    if raw:
        try:
            timeout = max(1.0, float(raw))
        except ValueError:
            timeout = DEFAULT_TIMEOUT
    return {
        "configured": bool(key),
        "key_env": key_env or None,
        "model": (os.environ.get(ENV_MODEL) or DEFAULT_MODEL).strip(),
        "base_url": (os.environ.get(ENV_BASE_URL) or DEFAULT_BASE_URL).strip(),
        "timeout": timeout,
    }


def configured() -> bool:
    return settings()["configured"]


def instructions(language: str = "ru") -> str:
    """Системная инструкция: что модель может и чего ей нельзя."""
    answer_in = LANGUAGES.get((language or "ru").lower(), LANGUAGES["ru"])
    return (
        "Ты — советник по поступлению в вузы внутри продукта CSCA Prep. "
        f"Отвечай {answer_in}, коротко и по делу: не больше 6 пунктов.\n"
        "Правила, которые нельзя нарушать:\n"
        "1. Ты НЕ придумываешь персональные данные, оценки, дедлайны и требования вузов. "
        "Если факта нет в переданном плане, профиле или рекомендациях — так и скажи.\n"
        "2. Ты не отправляешь заявления и не обещаешь, что заявление уже отправлено: "
        "отправку подтверждает человек.\n"
        "3. Ты опираешься только на блок <context>: это детерминированный план агента ISSUT.\n"
        "4. В конце дай ровно один следующий шаг, который человек делает сегодня.\n"
        "Формат: 1-2 предложения оценки ситуации, затем пункты, затем «Следующий шаг: …»."
    )


def _compact(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Сжать контекст до фактов: модели не нужны внутренние ключи и ПДн."""
    application = payload.get("application") or {}
    profile = payload.get("profile") or {}
    plan = payload.get("plan") or {}
    return {
        "программа": {
            "университет": application.get("university") or "",
            "название": application.get("program_title") or application.get("title") or "",
            "страна": application.get("country") or "",
            "уровень": application.get("level") or "",
            "язык_обучения": application.get("language") or "",
            "стоимость": application.get("tuition"),
            "валюта": application.get("currency") or "",
        },
        "статус_заявления": application.get("status") or "draft",
        "документы": sorted(
            {
                str(doc.get("kind") or "")
                for doc in application.get("documents") or []
                if isinstance(doc, Mapping)
            }
        ),
        "профиль": {
            key: profile.get(key)
            for key in ("country", "language", "budget", "risk", "level", "subject")
            if profile.get(key) not in (None, "", [])
        },
        "план_агента": {
            "статус": plan.get("status"),
            "заполнить_полей": plan.get("fills"),
            "загрузить_файлов": plan.get("uploads"),
            "кнопка_отправки_на_странице": plan.get("submit"),
            "задачи_человеку": list(plan.get("tasks") or []),
        } if plan else {"статус": "план ещё не построен"},
        "рекомендации_вузов": [
            {
                "название": item.get("title") or item.get("program") or "",
                "университет": item.get("university") or "",
                "балл": item.get("score"),
                "почему": item.get("reason") or "",
            }
            for item in (payload.get("recommendations") or [])[:5]
            if isinstance(item, Mapping)
        ],
    }


def prompt(payload: Mapping[str, Any], language: str = "ru") -> List[Dict[str, str]]:
    """Сообщения для провайдера. Вынесено отдельно, чтобы тесты не ходили в сеть."""
    context = json.dumps(_compact(payload), ensure_ascii=False, indent=2)
    question = payload.get("question") or (
        "Оцени шансы и скажи, что мешает подаче прямо сейчас."
    )
    return [
        {"role": "system", "content": instructions(language)},
        {
            "role": "user",
            "content": f"<context>\n{context}\n</context>\n\nВопрос студента: {question}",
        },
    ]


def fallback(payload: Mapping[str, Any], language: str = "ru") -> str:
    """Детерминированный совет: тот же план, но без модели.

    Это не заглушка «ИИ недоступен», а рабочий ответ: задачи берутся из плана
    агента, поэтому совет остаётся верным и полезным, когда ключа нет.
    """
    ru = (language or "ru").lower() != "en"
    plan = payload.get("plan") or {}
    application = payload.get("application") or {}
    tasks = [str(task) for task in plan.get("tasks") or [] if task]
    missing = [str(kind) for kind in payload.get("missing") or [] if kind]
    recommendations = [item for item in payload.get("recommendations") or [] if isinstance(item, Mapping)]
    status = str(plan.get("status") or "")

    lines: List[str] = []
    if not plan:
        # Совет до плана — не отговорка: заявление, статус и нехватка документов
        # уже известны, и именно это студент пришёл узнать.
        university = str(application.get("university") or "").strip()
        title = str(application.get("program_title") or "").strip()
        # Название программы уже содержит вуз («Bachelor · Beijing Normal
        # University») — иначе вуз дублировался в первой же фразе.
        parts = (university, title)
        if university and title and university in title:
            parts = (title,)
        where = " · ".join(part for part in parts if part)
        app_status = str(application.get("status") or "draft")
        lines.append(
            (
                f"Заявление{(' — ' + where) if where else ''} в статусе «{app_status}»."
                if ru
                else f"Application{(' — ' + where) if where else ''} is in status “{app_status}”."
            )
        )
        if missing:
            names = ", ".join(DOC_NAMES.get(kind, (kind, kind))[0 if ru else 1] for kind in missing)
            lines.append(
                (f"Не хватает документов: {names}.")
                if ru
                else (f"Missing documents: {names}.")
            )
        else:
            lines.append(
                "Все обязательные документы приложены."
                if ru
                else "Every required document is attached."
            )
    elif tasks:
        lines.append(
            "Подача заблокирована: анкета не заполнится без этих данных."
            if ru
            else "The application is blocked until these gaps are closed."
        )
        lines.extend(f"• {_task_text(task, ru)}" for task in tasks[:6])
    elif status:
        lines.append(
            f"План агента готов ({status}): агент заполнит поля и остановится перед отправкой."
            if ru
            else f"The agent plan is ready ({status}): it fills the form and stops before submit."
        )
    else:
        lines.append(
            "План ещё не построен: постройте его на анкете, и агент назовёт недостающее."
            if ru
            else "No plan yet: build it on the application form and the agent will list the gaps."
        )

    if recommendations:
        top = recommendations[0]
        name = top.get("title") or top.get("program") or top.get("university") or ""
        reason = top.get("reason") or ""
        if name:
            lines.append(
                (f"Ближайшая цель: {name}{(' — ' + reason) if reason else ''}.")
                if ru
                else (f"Closest target: {name}{(' — ' + reason) if reason else ''}.")
            )

    if not plan:
        next_step_ru = (
            "Следующий шаг: загрузите недостающие документы, затем постройте план агента — он заполнит анкету и остановится перед отправкой."
            if missing
            else "Следующий шаг: постройте план агента — он заполнит анкету и остановится перед отправкой."
        )
        next_step_en = (
            "Next step: attach the missing documents, then build the agent plan — it fills the form and stops before submit."
            if missing
            else "Next step: build the agent plan — it fills the form and stops before submit."
        )
        lines.append(next_step_ru if ru else next_step_en)
    else:
        lines.append(
            "Следующий шаг: закройте первую задачу из списка — после этого план станет готов к прогону."
            if ru
            else "Next step: close the first gap above; the plan then becomes runnable."
        )
    return "\n".join(lines)


def _chat(messages: List[Dict[str, str]], *, transport: Optional[Callable[..., str]] = None) -> str:
    """Один вызов провайдера. `transport` нужен тестам, чтобы не ходить в сеть."""
    if transport is not None:
        text = transport(messages)
        text = (text or "").strip()
        if not text:
            raise LLMError("провайдер вернул пустой ответ")
        return text

    key, _name = _key()
    if not key:
        raise LLMError("ключ не задан")
    config = settings()
    url = config["base_url"].rstrip("/") + "/chat/completions"
    body = {
        "model": config["model"],
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 800,
    }
    try:
        import httpx  # локальный импорт: без LLM зависимость не нужна

        response = httpx.post(
            url,
            json=body,
            headers={"Authorization": f"Bearer {key}"},
            timeout=config["timeout"],
        )
        response.raise_for_status()
        data = response.json()
    except Exception as error:  # noqa: BLE001 - сеть, таймаут, битый JSON
        raise LLMError(f"провайдер недоступен: {error}") from error

    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise LLMError("провайдер ответил без choices[0].message.content") from error
    text = (text or "").strip()
    if not text:
        raise LLMError("провайдер вернул пустой ответ")
    return text


def advise(
    payload: Mapping[str, Any],
    *,
    language: str = "ru",
    use_llm: bool = True,
    transport: Optional[Callable[..., str]] = None,
) -> Dict[str, Any]:
    """Совет по заявлению: LLM, а при её отсутствии — честные правила.

    Возвращает `text`, `source` (`llm`/`rules`), модель и признак деградации,
    чтобы UI показывал «AI-советник» только тогда, когда им пользуется модель.
    """
    config = settings()
    if use_llm and config["configured"]:
        try:
            text = _chat(prompt(payload, language), transport=transport)
            return {
                "text": text,
                "source": SOURCE_LLM,
                "model": config["model"],
                "degraded": False,
                "error": "",
            }
        except LLMError as error:
            return {
                "text": fallback(payload, language),
                "source": SOURCE_RULES,
                "model": config["model"],
                "degraded": True,
                "error": str(error),
            }
    if use_llm and transport is not None:
        # Транспорт дали явно (тест или другой вызывающий код) — ключ не нужен.
        try:
            text = _chat(prompt(payload, language), transport=transport)
            return {
                "text": text,
                "source": SOURCE_LLM,
                "model": config["model"],
                "degraded": False,
                "error": "",
            }
        except LLMError as error:
            return {
                "text": fallback(payload, language),
                "source": SOURCE_RULES,
                "model": config["model"],
                "degraded": True,
                "error": str(error),
            }
    return {
        "text": fallback(payload, language),
        "source": SOURCE_RULES,
        "model": "rules",
        # Просили модель — ответ деградирован; если модель и не просили, это
        # штатный режим правил, и называть его деградацией нельзя.
        "degraded": bool(use_llm),
        "error": "" if not use_llm else "ключ не задан",
    }


__all__ = [
    "BENEFITS",
    "DEFAULT_BASE_URL",
    "DEFAULT_MODEL",
    "DEFAULT_TIMEOUT",
    "ENV_BASE_URL",
    "ENV_KEY",
    "ENV_KEY_FALLBACKS",
    "ENV_MODEL",
    "ENV_TIMEOUT",
    "LLMError",
    "SOURCE_LLM",
    "SOURCE_RULES",
    "advise",
    "configured",
    "fallback",
    "instructions",
    "prompt",
    "settings",
]
