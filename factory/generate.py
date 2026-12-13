"""Модуль генерации: промпт-спека, вызов модели и приведение черновика.

Три решения, которые определяют этот файл
-----------------------------------------
1. **Промпт — это данные, а не литерал.** Он собирается из :class:`ExamSpec`:
   модуль, подтемы, сложности, категории ошибок и уже существующие формулировки
   навыка. Модель не может «придумать таксономию», потому что ей её не дают.
2. **Идемпотентность важнее удобства.** `prompt_hash` считается из подписи
   спеки, навыка, seed и модели, а id item выводится из этого хеша. Одинаковый
   прогон обязан дать те же items — иначе фабрика несовместима с философией
   воспроизводимости остального продукта.
3. **Сеть — только по явному запросу.** Без `FACTORY_LLM_API_KEY` (или
   `DEEPSEEK_API_KEY`) генерация не падает в сеть и не выдумывает контент, а
   поднимает :class:`LLMUnavailable`. Прогон на фикстурах — через `fetch`,
   который передаёт вызывающий; тесты не ходят в интернет никогда.

Модель пишет **черновик** (`status="draft"`). Ни один item отсюда не попадает в
`content/`: это делает только стадия публикации после гейтов и ревью.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .env import merged_env
from .spec import SPEC_VERSION, ExamSpec, Skill, SpecError

#: Ожидаемое время решения по сложности, если модель его не указала.
DEFAULT_TIME = {"easy": 45, "medium": 75, "hard": 110}

#: Версия промпта. Меняется вместе с формулировкой правил, потому что от неё
#: зависит `prompt_hash`, а значит и воспроизводимость прогона.
PROMPT_VERSION = "prompt/1"

FACTORY_TAG = "content-factory/1"

#: Сколько вопросов просить за один вызов. Больше — модель начинает повторяться
#: и терять поле `options`; меньше — растёт цена накладных расходов.
BATCH_SIZE = 10

Fetch = Callable[[str, str], Tuple[str, Dict[str, int]]]


class LLMUnavailable(RuntimeError):
    """Модель не настроена: ключа нет, а сеть без явного запроса не дёргается."""


class GenerationError(RuntimeError):
    """Ответ модели не разобрался в список черновиков."""


@dataclass(frozen=True)
class LLMConfig:
    """Настройки OpenAI-совместимого провайдера (по умолчанию DeepSeek)."""

    api_key: str = ""
    base_url: str = "https://api.deepseek.com/v1"
    model: str = "deepseek-chat"
    timeout: float = 60.0

    @property
    def enabled(self) -> bool:
        return bool(self.api_key.strip())

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "LLMConfig":
        # Явный mapping — ровно он (так тесты не зависят от машины); иначе
        # `.env` в корне проекта плюс окружение, где окружение сильнее файла.
        source = dict(env) if env is not None else merged_env()
        key = (source.get("FACTORY_LLM_API_KEY") or source.get("DEEPSEEK_API_KEY") or "").strip()
        return cls(
            api_key=key,
            base_url=(source.get("FACTORY_LLM_BASE_URL") or "https://api.deepseek.com/v1").strip(),
            model=(source.get("FACTORY_LLM_MODEL") or "deepseek-chat").strip(),
            timeout=float(source.get("FACTORY_LLM_TIMEOUT") or 60),
        )


@dataclass
class GenerationResult:
    """Что вернула модель и по какому контракту это было запрошено."""

    items: List[Dict[str, Any]] = field(default_factory=list)
    malformed: List[Dict[str, Any]] = field(default_factory=list)
    prompt_hash: str = ""
    model: str = ""
    usage: Dict[str, int] = field(default_factory=dict)
    raw_count: int = 0


# --------------------------------------------------------------------------
# Промпт
# --------------------------------------------------------------------------


def build_prompt(
    spec: ExamSpec,
    skill_name: str,
    n: int,
    *,
    avoid: Sequence[str] = (),
) -> Tuple[str, str]:
    """Собрать системный и пользовательский промпты для одного навыка."""
    skill = spec.skill(skill_name)
    plan = spec.difficulty_targets(skill_name, n)
    system = _SYSTEM_TEMPLATE.format(
        modules=", ".join(spec.modules),
        difficulties=", ".join(spec.difficulties),
        mistake_types=", ".join(spec.mistake_types),
    )
    user = _user_prompt(spec, skill, n, plan, avoid)
    return system, user


_SYSTEM_TEMPLATE = """Ты — автор заданий для экзамена CSCA (математика), который сдаёт
иностранный абитуриент для поступления в китайский вуз.

Ты пишешь АВТОРСКИЕ задания в стиле экзамена. Ты не копируешь задания прошлых
лет: меняй числа, контекст, переменные и формулировку. Повторяй только навык,
концепт и тип вопроса.

Модули экзамена: {modules}
Уровни сложности: {difficulties}
Категории ошибок (PRD §14): {mistake_types}

Жёсткие требования к каждому заданию:
1. Ровно четыре варианта ответа, все разные, все записаны по-разному.
2. Ровно один верный ответ; три дистрактора — типичные ошибки, а не случайные
   числа. Для каждого дистрактора объясни, какую ошибку он ловит.
3. Объяснение — минимум два шага решения, а не одна итоговая формула.
4. Задание решается без калькулятора за указанное в estimatedTime время.
5. Никаких ссылок на источник, никаких «см. выше», никаких вариантов вида
   «все перечисленные».
6. Язык — английский, математическая нотация — Unicode (², ³, √, ≤, π).
7. Ответ должен быть доказуемо верным. Если задание вычислительное, добавь
   блок verify: {{"kind": "equals", "expr": "<числовое выражение>",
   "expected": "<числовое значение>"}} — он будет пересчитан автоматически.

Верни строго JSON-объект {{"items": [...]}}, без текста вокруг, где каждый
элемент — объект с полями:
skill, topic, subtopic, difficulty, questionPattern, concept, question,
options (4 строки), correctAnswer, optionRationales (объект «вариант» → причина),
explanation, steps (массив строк), commonMistake, mistakeType, estimatedTime,
tags (массив строк), verify (обязателен для вычислительных заданий)."""


def _user_prompt(
    spec: ExamSpec,
    skill: Skill,
    n: int,
    plan: Mapping[str, int],
    avoid: Sequence[str],
) -> str:
    lines = [
        f"Навык: {skill.name}",
        f"Модуль: {skill.topic}",
        f"Допустимые подтемы: {', '.join(skill.subtopics) or '—'}",
        f"Сколько заданий: {n}",
        "Распределение по сложности: "
        + ", ".join(f"{level} — {count}" for level, count in plan.items() if count),
        f"В банке по этому навыку уже {skill.questions} заданий, twin-механика требует соседа.",
    ]
    if avoid:
        lines.append("Не повторяй эти формулировки:")
        lines.extend(f"- {text}" for text in avoid)
    lines.append(
        "Верни JSON-объект {\"items\": [...]} с "
        f"{n} заданиями строго по плану сложности."
    )
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Вызов модели
# --------------------------------------------------------------------------


def http_fetch(config: LLMConfig, temperature: float = 0.8) -> Fetch:
    """Транспорт к OpenAI-совместимому API (stdlib, без зависимостей).

    Температура вынесена наружу: фабрике нужен разброс вариантов (0.8), а
    тьютору в разборе ошибки — устойчивость (0.4). Один транспорт, две задачи.
    """

    def fetch(system: str, user: str) -> Tuple[str, Dict[str, int]]:
        if not config.enabled:
            raise LLMUnavailable(
                "нет FACTORY_LLM_API_KEY или DEEPSEEK_API_KEY: сетевой прогон недоступен"
            )
        body = json.dumps(
            {
                "model": config.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "response_format": {"type": "json_object"},
                "temperature": temperature,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            config.base_url.rstrip("/") + "/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=config.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:300]
            raise GenerationError(f"провайдер ответил {error.code}: {detail}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise GenerationError(f"провайдер недоступен: {error}") from error

        try:
            text = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise GenerationError("в ответе провайдера нет choices[0].message.content") from error
        usage = payload.get("usage") or {}
        return text, {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
        }

    return fetch


def fixture_fetch(payload: Mapping[str, Any]) -> Fetch:
    """Прогон без сети: «ответ модели» приходит из фикстуры."""

    blob = json.dumps(payload, ensure_ascii=False)

    def fetch(system: str, user: str) -> Tuple[str, Dict[str, int]]:
        return blob, {"prompt_tokens": 0, "completion_tokens": 0}

    return fetch


def load_fixture(path: Path | str) -> Dict[str, Any]:
    """Прочитать фикстуру-ответ модели; битый файл — ошибка, а не пустой список."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        payload = json.loads(text)
    except ValueError as error:
        raise GenerationError(f"{path}: фикстура не JSON ({error})") from error
    if not isinstance(payload, dict):
        raise GenerationError(f"{path}: ожидался объект {{\"items\": [...]}}")
    return payload


# --------------------------------------------------------------------------
# Генерация
# --------------------------------------------------------------------------


def prompt_hash(
    spec: ExamSpec,
    skill_name: str,
    n: int,
    *,
    seed: int,
    model: str,
) -> str:
    """Хеш запроса: одинаковый вход обязан дать тот же набор черновиков."""
    payload = "|".join(
        [PROMPT_VERSION, SPEC_VERSION, spec.signature, skill_name, str(n), str(seed), model]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def generate(
    spec: ExamSpec,
    skill_name: str,
    n: int,
    *,
    config: Optional[LLMConfig] = None,
    fetch: Optional[Fetch] = None,
    seed: Optional[int] = None,
    avoid: Optional[Sequence[str]] = None,
    now: Optional[float] = None,
) -> GenerationResult:
    """Сгенерировать `n` черновиков по одному навыку и привести их к контракту."""
    if n <= 0:
        raise ValueError("n должен быть > 0")
    skill = spec.skill(skill_name)
    settings = config or LLMConfig.from_env()
    transport = fetch or http_fetch(settings)
    used_seed = int(seed if seed is not None else int(time.time()))
    stamp = float(now if now is not None else time.time())
    digest = prompt_hash(spec, skill_name, n, seed=used_seed, model=settings.model)

    system, user = build_prompt(
        spec,
        skill_name,
        n,
        avoid=avoid if avoid is not None else spec.existing_texts(skill_name),
    )
    text, usage = transport(system, user)
    raw_items = _payload_items(text)

    result = GenerationResult(prompt_hash=digest, model=settings.model, usage=dict(usage), raw_count=len(raw_items))
    for index, raw in enumerate(raw_items):
        normalised, problems = normalise_item(
            raw,
            spec=spec,
            default_skill=skill,
            index=index,
            prompt_hash=digest,
            seed=used_seed,
            model=settings.model,
            now=stamp,
        )
        if normalised is None:
            result.malformed.append({"index": index, "problems": problems, "raw": raw})
            continue
        result.items.append(normalised)
    return result


def _payload_items(text: str) -> List[Dict[str, Any]]:
    payload = _parse_json(text)
    if isinstance(payload, dict):
        items = payload.get("items")
        if not isinstance(items, list):
            raise GenerationError("в ответе модели нет ключа items со списком")
        return [item for item in items if isinstance(item, dict)]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    raise GenerationError("ответ модели не разобрался ни как объект, ни как список")


def _parse_json(text: str) -> Any:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"```$", "", cleaned).strip()
    try:
        return json.loads(cleaned)
    except ValueError:
        pass
    for opening, closing in (("{", "}"), ("[", "]")):
        start, end = cleaned.find(opening), cleaned.rfind(closing)
        if start >= 0 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except ValueError:
                continue
    raise GenerationError("ответ модели не содержит валидного JSON")


# --------------------------------------------------------------------------
# Приведение черновика
# --------------------------------------------------------------------------


def normalise_item(
    raw: Mapping[str, Any],
    *,
    spec: ExamSpec,
    default_skill: Skill,
    index: int,
    prompt_hash: str,
    seed: int,
    model: str,
    now: float,
) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Привести ответ модели к контракту item; вернуть черновик и список проблем.

    Проблемы не «исправляются» молча: если модель не дала четыре варианта или
    потеряла ответ, черновик уходит в `malformed`, а не в гейты с пустыми
    полями — иначе отчёт покажет отказ гейта вместо плохого ответа модели.
    """
    problems: List[str] = []
    skill_name = str(raw.get("skill") or default_skill.name).strip()
    try:
        skill = spec.skill(skill_name)
    except SpecError:
        # Неизвестный навык — не повод терять данные: черновик пойдёт в гейт
        # schema и будет отклонён с внятным кодом `unknown_skill`.
        skill = default_skill

    options = raw.get("options")
    if not isinstance(options, list) or len(options) != 4:
        problems.append("options: ожидался список из четырёх вариантов")
        options = options if isinstance(options, list) else []
    options = [str(option).strip() for option in options]

    answer = str(raw.get("correctAnswer") or raw.get("answer") or "").strip()
    if not answer:
        problems.append("correctAnswer: пустой ответ")

    difficulty = str(raw.get("difficulty") or "medium").strip()
    if difficulty not in spec.difficulties:
        problems.append(f"difficulty: {difficulty!r} вне шкалы, взят medium")
        difficulty = "medium"

    twins = raw.get("relatedQuestionIds")
    if not isinstance(twins, list) or not twins:
        twins = list(spec.twin_ids(skill_name))

    rationales = raw.get("optionRationales")
    if isinstance(rationales, dict):
        rationales = {
            str(key): str(value)
            for key, value in rationales.items()
            if str(key).strip() in options and str(value).strip()
        }
    else:
        rationales = {}

    steps = raw.get("steps")
    steps = [str(step).strip() for step in steps] if isinstance(steps, list) else []

    item: Dict[str, Any] = {
        "id": _item_id(skill_name, prompt_hash, index),
        "subject": str(raw.get("subject") or "mathematics"),
        # Тему и подтему задаёт реестр, а не модель: иначе вопрос «про
        # логарифмы» уезжает в Geometry, и гейт честно отклоняет его кодом
        # `skill_topic_mismatch` — так ушло 54 из 57 отказов первого батча.
        "topic": skill.topic or str(raw.get("topic") or ""),
        "subtopic": _subtopic(raw.get("subtopic"), skill),
        "difficulty": difficulty,
        "skill": skill_name,
        "concept": str(raw.get("concept") or (skill.subtopics[0] if skill.subtopics else skill_name)),
        "questionPattern": str(raw.get("questionPattern") or skill_name),
        "question": str(raw.get("question") or "").strip(),
        "options": options,
        "correctAnswer": answer,
        "explanation": str(raw.get("explanation") or "").strip(),
        "commonMistake": str(raw.get("commonMistake") or "").strip(),
        "mistakeType": str(raw.get("mistakeType") or "unknown").strip(),
        "estimatedTime": _estimated_time(raw.get("estimatedTime"), difficulty),
        "tags": _tags(raw.get("tags"), skill, difficulty),
        "relatedQuestionIds": [str(twin) for twin in twins],
        "status": "draft",
        "provenance": {
            "factory": FACTORY_TAG,
            "prompt_version": PROMPT_VERSION,
            "spec_version": SPEC_VERSION,
            "spec_signature": spec.signature,
            "model": model,
            "prompt_hash": prompt_hash,
            "seed": seed,
            "skill": skill_name,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        },
    }
    if rationales:
        item["optionRationales"] = rationales
    if steps:
        item["steps"] = steps
    if isinstance(raw.get("verify"), dict):
        item["provenance"]["verify"] = dict(raw["verify"])

    if problems:
        return None, problems
    return item, []


def _subtopic(value: Any, skill: Skill) -> str:
    """Подтема навыка из реестра; незнакомая формулировка заменяется, не теряется."""
    text = str(value or "").strip()
    if text and (not skill.subtopics or text in skill.subtopics):
        return text
    return skill.subtopics[0] if skill.subtopics else text


def _item_id(skill_name: str, digest: str, index: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", skill_name.lower()).strip("-")[:40] or "item"
    return f"fx-{slug}-{digest[:6]}{index:02d}"


def _estimated_time(value: Any, difficulty: str) -> int:
    try:
        seconds = int(float(value))
    except (TypeError, ValueError):
        return DEFAULT_TIME.get(difficulty, 75)
    if not 20 <= seconds <= 300:
        return DEFAULT_TIME.get(difficulty, 75)
    return seconds


def _tags(value: Any, skill: Skill, difficulty: str) -> List[str]:
    if isinstance(value, list):
        tags = [str(tag).strip() for tag in value if str(tag).strip()]
        if tags:
            return tags
    return [skill.name, skill.topic.lower(), difficulty]
