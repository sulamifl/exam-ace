"""Собрать западный банк упражнений из экзамен-паков.

Западный трек не может жить на CSCA-математике: IELTS, TOEFL и SAT спрашивают
другое. Паки (`data/exams/*.json`) уже содержат авторские вопросы с ключами и
объяснениями, но устроены как «набор с общим текстом». Движок же работает с
плоским банком самодостаточных вопросов, поэтому здесь:

* каждый вопрос с вариантами превращается в вопрос движка;
* общий текст набора (пассаж или расшифровка аудио) кладётся в ``context`` —
  без него вопрос «what do the zooxanthellae provide?» не имеет смысла;
* вопросы со свободным ответом (``short_answer``, ``numeric``) остаются на
  странице паков: у движка нет поля ввода, и притворяться, что есть, нельзя;
* тема — экзамен плюс секция, навык — тип вопроса внутри секции, поэтому
  «micro-lesson» и задача-близнец попадают в тот же тип задания.

Скрипт детерминированный: одинаковые паки дают одинаковый банк. Файлы в
``content/west/`` лежат в репозитории, а ``tests/test_west_bank.py`` проверяет,
что они не разошлись с паками.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
EXAMS_DIR = ROOT / "data" / "exams"
OUT_DIR = ROOT / "content" / "west"

#: (экзамен, секция, тема в продукте, префикс навыка)
SECTIONS: Tuple[Tuple[str, str, str, str], ...] = (
    ("ielts", "reading", "IELTS Reading", "ielts_reading"),
    ("ielts", "listening", "IELTS Listening", "ielts_listening"),
    ("toefl", "reading", "TOEFL Reading", "toefl_reading"),
    ("toefl", "listening", "TOEFL Listening", "toefl_listening"),
    ("sat", "rw", "SAT Reading & Writing", "sat_rw"),
    ("sat", "math", "SAT Math", "sat_math"),
)

#: Тип вопроса → подпись и типичная ошибка. Ошибка нужна экрану разбора: он
#: показывает не просто «неверно», а что именно студент сделал не так.
TYPE_INFO: Dict[str, Dict[str, str]] = {
    "multiple_choice": {
        "subtopic": "Выбор одного варианта",
        "trap": "Выбирать вариант, где слова совпадают с текстом, а смысл — нет: совпадение лексики не равно совпадению утверждения.",
    },
    "true_false_not_given": {
        "subtopic": "Верно / неверно / нет в тексте",
        "trap": "Ставить False там, где текст просто молчит. Not Given — это отсутствие утверждения, а не его опровержение.",
    },
    "true_false": {
        "subtopic": "Верно / неверно",
        "trap": "Смешивать «не сказано» с «неверно»: если текст не утверждает обратного, вариант не становится ложным.",
    },
    "matching_headings": {
        "subtopic": "Подбор заголовков",
        "trap": "Цепляться за совпавшее слово в первом предложении вместо главной мысли всего абзаца.",
    },
}

#: Сколько времени честно тратить на вопрос в каждом типе задания.
SECONDS_BY_TYPE = {"matching_headings": 100, "true_false_not_given": 80, "true_false": 70}


def _read_pack(exam: str, section: str) -> List[Dict[str, Any]]:
    path = EXAMS_DIR / f"{exam}-{section}.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def _context(pack_set: Dict[str, Any]) -> str:
    """Общий текст набора одной строкой — пассаж или расшифровка аудио."""
    passage = pack_set.get("passage")
    if isinstance(passage, dict):
        title = str(passage.get("title") or "").strip()
        paragraphs = passage.get("paragraphs")
        if isinstance(paragraphs, list) and paragraphs:
            body = "\n\n".join(str(item).strip() for item in paragraphs if str(item).strip())
        else:
            body = str(passage.get("text") or "").strip()
        if body:
            return f"{title}\n\n{body}".strip() if title else body
    audio = str(pack_set.get("audioText") or "").strip()
    if audio:
        return "Расшифровка аудио\n\n" + audio
    return ""


def _difficulty(index: int, count: int) -> str:
    """Первая треть набора — разминка, последняя — самая тяжёлая часть."""
    if count < 3:
        return "medium"
    if index < count / 3:
        return "easy"
    if index >= count * 2 / 3:
        return "hard"
    return "medium"


def _engine_question(
    *,
    topic: str,
    prefix: str,
    set_title: str,
    context: str,
    raw: Dict[str, Any],
    index: int,
    count: int,
    set_id: str,
) -> Optional[Dict[str, Any]]:
    """Один вопрос пака в формате движка, либо None, если формат не подходит."""
    qtype = str(raw.get("type") or "multiple_choice")
    info = TYPE_INFO.get(qtype)
    options = [str(option) for option in (raw.get("options") or [])]
    answer = raw.get("answer")
    if info is None or len(options) < 2:
        return None
    if not isinstance(answer, int) or isinstance(answer, bool) or not 0 <= answer < len(options):
        return None
    question_id = f"west-{set_id}-{raw.get('id')}"
    prompt = str(raw.get("prompt") or "").strip()
    return {
        "id": question_id,
        "subject": "english",
        "topic": topic,
        "subtopic": info["subtopic"],
        "difficulty": _difficulty(index, count),
        "skill": f"{prefix}_{qtype}",
        "concept": set_title,
        "questionPattern": qtype,
        "question": prompt,
        "context": context,
        "setId": set_id,
        "options": options,
        "correctAnswer": options[answer],
        "explanation": str(raw.get("explanation") or "").strip(),
        "commonMistake": info["trap"],
        "mistakeType": "concept_gap",
        "estimatedTime": SECONDS_BY_TYPE.get(qtype, 85),
        "tags": [prefix, qtype],
    }


def collect() -> Dict[str, List[Dict[str, Any]]]:
    """Все подходящие вопросы, разложенные по темам."""
    by_topic: Dict[str, List[Dict[str, Any]]] = {}
    for exam, section, topic, prefix in SECTIONS:
        bucket = by_topic.setdefault(topic, [])
        for pack_set in _read_pack(exam, section):
            questions = pack_set.get("questions") or []
            context = _context(pack_set)
            set_id = str(pack_set.get("id") or f"{exam}-{section}")
            set_title = str(pack_set.get("title") or topic).strip()
            for index, raw in enumerate(questions):
                built = _engine_question(
                    topic=topic,
                    prefix=prefix,
                    set_title=set_title,
                    context=context,
                    raw=raw,
                    index=index,
                    count=len(questions),
                    set_id=set_id,
                )
                if built is not None:
                    bucket.append(built)
    return by_topic


def _blueprint(by_topic: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    total = sum(len(items) for items in by_topic.values())
    return {
        "totalQuestions": total,
        # Источник — не наши моки, а состав заданий в самих паках: тема весит
        # столько, сколько в банке настоящих вопросов этого экзамена.
        "source": "data/exams: IELTS Academic, TOEFL iBT and Digital SAT section sets",
        "modules": {topic: len(by_topic[topic]) for topic in sorted(by_topic)},
    }


def _practice(by_topic: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    questions = [question for topic in sorted(by_topic) for question in by_topic[topic]]
    return {
        "id": "west-practice",
        "title": "IELTS / TOEFL / SAT — западный банк практики",
        "description": (
            "Вопросы из наборов IELTS Academic, TOEFL iBT и Digital SAT с ключами, "
            "объяснением и общим текстом задания. Тема — экзамен и секция, навык — тип вопроса."
        ),
        "subject": "english",
        "totalScore": 100,
        "questionCount": len(questions),
        "sections": [
            {"topic": topic, "questions": len(by_topic[topic])} for topic in sorted(by_topic)
        ],
        "questions": questions,
    }


def _diagnostic(by_topic: Dict[str, List[Dict[str, Any]]], per_topic: int = 6) -> Dict[str, Any]:
    """Быстрый срез по всем экзаменам: одинаковое число вопросов на каждую тему.

    Внутри темы берём вопросы разных навыков по кругу — иначе диагностика
    окажется срезом одного типа задания и покажет неверную картину.
    """
    picked: List[Dict[str, Any]] = []
    for topic in sorted(by_topic):
        by_skill: Dict[str, List[Dict[str, Any]]] = {}
        for question in by_topic[topic]:
            by_skill.setdefault(question["skill"], []).append(question)
        # детерминированный порядок: навык, затем id внутри навыка
        queues = [by_skill[skill] for skill in sorted(by_skill)]
        taken = 0
        while taken < per_topic and any(queues):
            for queue in queues:
                if taken >= per_topic:
                    break
                if queue:
                    picked.append(queue.pop(0))
                    taken += 1
    return {
        "id": "west-diagnostic",
        "title": "Диагностика западного трека",
        "description": (
            "Срез по IELTS, TOEFL и SAT: показывает, какой экзамен и какая секция "
            "проседают сильнее всего."
        ),
        "subject": "english",
        "totalScore": 100,
        "questionCount": len(picked),
        "instructions": "Отвечайте подряд, без подготовки. Пропуск считается ошибкой — так видно реальный уровень.",
        "sections": [{"topic": topic, "questions": per_topic} for topic in sorted(by_topic)],
        # Полные объекты, а не ссылки: ContentBank индексирует вопросы из каждого
        # файла, и диагностика с одними id роняла загрузку банка (KeyError topic).
        "questions": picked,
    }


def _mock(
    *,
    paper_id: str,
    title: str,
    description: str,
    minutes: int,
    scale: str,
    section: str,
    questions: List[Dict[str, Any]],
) -> Dict[str, Any]:
    distribution: Dict[str, int] = {}
    for question in questions:
        distribution[question["topic"]] = distribution.get(question["topic"], 0) + 1
    return {
        "id": paper_id,
        "title": title,
        "description": description,
        "subject": "english",
        "durationMinutes": minutes,
        # Сырой балл: 1 вопрос = 1 балл. Шкала экзамена (band / 200–800 / 0–30)
        # считается отдельно и показывается рядом, чтобы не подменять одно другим.
        "totalScore": len(questions),
        "questionCount": len(questions),
        "scale": scale,
        "scaleSection": section,
        "moduleDistribution": distribution,
        "questions": questions,
    }


def _take(questions: Iterable[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    return list(questions)[:limit]


def _set_order(questions: List[Dict[str, Any]]) -> List[str]:
    """Порядок наборов в том виде, в каком они лежат в паке."""
    order: List[str] = []
    for question in questions:
        if question["setId"] not in order:
            order.append(question["setId"])
    return order


def _sets_of(topic_questions: List[Dict[str, Any]], set_ids: Iterable[str]) -> List[Dict[str, Any]]:
    wanted = set(set_ids)
    return [question for question in topic_questions if question["setId"] in wanted]


def mocks(by_topic: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    reading = by_topic["IELTS Reading"]
    ielts_two = _sets_of(reading, _set_order(reading)[:2])
    toefl_two = _sets_of(by_topic["TOEFL Reading"], _set_order(by_topic["TOEFL Reading"])[:2])

    sat_math = [question for question in by_topic["SAT Math"] if question["questionPattern"] == "multiple_choice"]
    sat = _take(by_topic["SAT Reading & Writing"], 6) + _take(sat_math, 14)

    return [
        _mock(
            paper_id="west-1",
            title="IELTS Academic Reading — пробник",
            description=(
                f"Два пассажа, {len(ielts_two)} вопросов, 40 минут. Сырой балл пересчитывается "
                "в band по таблице Cambridge — band виден на экране результата."
            ),
            minutes=40,
            scale="ielts-reading",
            section="reading",
            questions=ielts_two,
        ),
        _mock(
            paper_id="west-2",
            title="Digital SAT — пробник (R&W + Math)",
            description=(
                f"Модуль Reading & Writing и математика: {len(sat)} вопросов, 35 минут. "
                "Балл секции считается по шкале 200–800, а не в процентах."
            ),
            minutes=35,
            scale="sat",
            section="rw",
            questions=sat,
        ),
        _mock(
            paper_id="west-3",
            title="TOEFL iBT Reading — пробник",
            description=(
                f"Два академических текста, {len(toefl_two)} вопросов, 36 минут. "
                "Сырой балл переводится в балл секции 0–30."
            ),
            minutes=36,
            scale="toefl-reading",
            section="reading",
            questions=toefl_two,
        ),
    ]


def build() -> Dict[str, Any]:
    by_topic = collect()
    if not by_topic:
        raise SystemExit("нет экзамен-паков: сначала заполните data/exams")
    return {
        "exam-blueprint.json": _blueprint(by_topic),
        "practice.json": _practice(by_topic),
        "diagnostic.json": _diagnostic(by_topic),
        **{f"mock-test-{paper['id']}.json": paper for paper in mocks(by_topic)},
    }


LEGACY_MOCKS = (
    "mock-test-west-mock-ielts-reading.json",
    "mock-test-west-mock-sat.json",
    "mock-test-west-mock-toefl-reading.json",
)


def write(payloads: Dict[str, Any]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, payload in payloads.items():
        path = OUT_DIR / name
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    payloads = build()
    write(payloads)
    total = payloads["practice.json"]["questionCount"]
    print(f"west bank: {total} questions, {payloads['diagnostic.json']['questionCount']} diagnostic items")
    for name in sorted(payloads):
        print(" ", name)


if __name__ == "__main__":
    main()
