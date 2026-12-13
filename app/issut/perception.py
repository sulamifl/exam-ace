"""Восприятие экрана: a11y-дерево → `screen_graph.v1`.

Идея ISSUT: агент опирается на **смысл** элемента (это поле паспорта, это
кнопка «Отправить»), а не на координаты и не на «третий input в форме».
Координаты меняются от любого редизайна — смысл остаётся.

Намерение (`intent`) — это строка вида `field:passport_number` или
`action:submit`. Она и есть контракт между слоями: стратегия говорит «нужен
`field:diploma`», исполнитель ищет узел с этим намерением.

Сопоставление — правила по подписи/типу/роли (детерминированно, без модели):
это делает слой проверяемым на фикстурах и объяснимым в журнале. Модель
подключается сверху как уточнение, а не как единственный источник истины.
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, Iterable, List, Mapping, Optional

#: Версия графа экрана.
SCHEMA = "screen_graph.v1"

#: Сколько узлов разумно видеть на одной странице анкеты.
MAX_NODES = 500

#: Поля: ключевые слова в подписи → намерение. Порядок важен: длинные раньше.
#:
#: Подписи даны на языках тех стран, куда реально подаются: ru, en, zh, es, de,
#: fr, pt, it, tr, ko, ja, ar. Плюс технические имена полей (`given_name`,
#: `passport`, `hsk`) — портал вуза часто не даёт подписи, но `name`/`id` есть.
FIELD_RULES = (
    ("field:full_name", (
        "имя и фамилия", "фио", "full name", "fullname", "applicant name", "name in full",
        "姓名", "姓名全称", "nombre completo", "vollständiger name", "nom complet",
        "nome completo", "nome e cognome", "ad soyad", "氏名", "성명", "الاسم الكامل",
    )),
    ("field:passport_number", (
        "серия и номер паспорта", "паспорт", "passport", "passeport", "reisepass",
        "pasaporte", "passaporto", "pasaport", "护照", "パスポート", "여권", "جواز السفر",
    )),
    ("field:snils", ("снилс", "snils")),
    ("field:inn", ("инн", "inn")),
    ("field:birth_date", (
        "дата рождения", "birth", "date of birth", "geburtsdatum", "date de naissance",
        "fecha de nacimiento", "data di nascita", "doğum", "出生", "出生日期", "生年月日",
        "생년월일", "تاريخ الميلاد",
    )),
    ("field:exam_score", (
        "балл", "баллы", "score", "егэ", "hsk", "ielts", "toefl", "gpa", "sat",
        "成绩", "分数", "点数", "점수", "الدرجة",
    )),
    ("field:diploma", (
        "диплом", "аттестат", "diploma", "certificate", "graduation", "毕业证书",
        "卒業証明", "졸업증명", "شهادة التخرج",
    )),
    ("field:transcript", ("транскрипт", "выписка", "transcript", "成绩单", "成績証明")),
    ("field:program", (
        "специальность", "программа", "program", "programme", "course", "major",
        "专业", "專攻", "전공", "التخصص",
    )),
    ("field:phone", (
        "телефон", "phone", "mobile", "tel", "telefon", "téléphone", "teléfono", "telefono",
        "手机", "電話", "전화", "الهاتف",
    )),
    ("field:email", (
        "почта", "email", "e-mail", "mail", "correo", "courriel", "邮件", "邮箱",
        "電子メール", "이메일", "البريد",
    )),
    ("field:last_name", (
        "фамилия", "last name", "surname", "family name", "nachname", "apellido",
        "cognome", "soyad", "姓", "성", "اسم العائلة",
    )),
    ("field:first_name", (
        "имя", "first name", "given name", "forename", "vorname", "prénom", "nombre",
        "ad", "名", "이름", "الاسم الأول",
    )),
    ("field:consent", (
        "согласие", "consent", "agree", "gdpr", "privacy", "consentement",
        "einwilligung", "consentimiento", "同意", "개인정보", "الموافقة",
    )),
)

#: Действия: что можно нажать. `action:submit` — запрещён без подтверждения.
ACTION_RULES = (
    ("action:submit", (
        "отправить", "подать заявление", "submit", "send", "apply", "absenden",
        "envoyer", "enviar", "invia", "gönder", "提交", "送出", "제출", "إرسال",
    )),
    ("action:upload", (
        "загрузить", "прикрепить", "upload", "attach", "hochladen", "choisir un fichier",
        "subir archivo", "carica", "选择文件", "上传", "파일 선택", "تحميل",
    )),
    ("action:next", (
        "далее", "продолжить", "next", "continue", "weiter", "suivant", "siguiente",
        "avanti", "devam", "下一步", "次へ", "다음", "التالي",
    )),
    ("action:login", (
        "войти", "login", "log in", "sign in", "anmelden", "connexion",
        "iniciar sesión", "accedi", "giriş", "登录", "ログイン", "로그인", "تسجيل الدخول",
    )),
    ("action:save", (
        "сохранить", "save", "draft", "speichern", "enregistrer", "guardar",
        "salva", "kaydet", "保存", "저장", "حفظ",
    )),
)

#: Роли, которые не несут ни поля, ни действия.
SKIP_ROLES = ("presentation", "none", "img", "image", "banner", "separator")


class PerceptionError(ValueError):
    """Дерево не похоже на страницу анкеты."""


def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _label(node: Mapping[str, Any]) -> str:
    for key in ("label", "name", "text", "placeholder", "aria_label", "title"):
        text = _norm(node.get(key))
        if text:
            return text
    return ""


def _word_in(word: str, label: str) -> bool:
    """Короткий латинский токен ищем словом, длинный — подстрокой.

    `ad` (турецкое «имя») внутри `address` — это не имя, `sat` внутри
    `satisfaction` — не балл: короткие ключи иначе ловят чужие поля.
    """
    if len(word) > 3 or not word.isascii():
        return word in label
    return re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", label) is not None


def _match(table: Iterable[tuple], label: str) -> Optional[str]:
    for intent, keywords in table:
        for word in keywords:
            if _word_in(word, label):
                return intent
    return None


def _role(node: Mapping[str, Any]) -> str:
    return _norm(node.get("role") or node.get("tag") or node.get("type"))


#: Ключи разметки, по которым поле опознаётся без человеческой подписи.
HINT_KEYS = ("name", "field_name", "input_name", "autocomplete", "type", "input_type", "id")


def _hint(node: Mapping[str, Any]) -> str:
    """Технические подсказки поля: `name`, `autocomplete`, `type`, `id`.

    Портал вуза часто рисует подпись картинкой или скрывает её от a11y-дерева,
    но `name="email"` / `autocomplete="given-name"` / `type="tel"` остаются:
    по ним поле и опознаётся, когда подписи нет вовсе.
    """
    # `given-name` / `passport_number` в разметке пишут через дефис и подчёркивание,
    # а правила ищут слова: приводим приметы к нормальному виду.
    parts = [re.sub(r"[-_]+", " ", _norm(node.get(key))) for key in HINT_KEYS]
    return " ".join(part for part in parts if part)


def intent_for(node: Mapping[str, Any]) -> Optional[str]:
    """Намерение узла: `field:*`, `action:*` или `None` (непрофильный узел)."""
    role = _role(node)
    if role in SKIP_ROLES:
        return None
    label = _label(node)
    hint = _hint(node)
    if not label and not hint:
        return None
    field_role = role in ("textbox", "input", "select", "combobox", "checkbox",
                          "radio", "textarea", "text", "email", "tel", "date",
                          "number", "url", "search")
    if field_role:
        found = _match(FIELD_RULES, label) or _match(FIELD_RULES, hint)
        if found:
            return found
    found = _match(ACTION_RULES, label) or _match(ACTION_RULES, hint)
    if found:
        return found
    if field_role:
        return "field:other"
    return None


def build_graph(
    tree: Iterable[Mapping[str, Any]],
    *,
    url: str = "",
    title: str = "",
    captured_at: Optional[float] = None,
) -> Dict[str, Any]:
    """Дерево узлов → граф экрана. Неизвестные узлы сохраняются без намерения."""
    if not isinstance(tree, (list, tuple)):
        raise PerceptionError("дерево: ожидался список узлов")
    if len(tree) > MAX_NODES:
        raise PerceptionError(f"дерево: больше {MAX_NODES} узлов")
    nodes: List[Dict[str, Any]] = []
    seen: Dict[str, int] = {}
    for index, raw in enumerate(tree, start=1):
        if not isinstance(raw, Mapping):
            raise PerceptionError(f"узел {index}: ожидался объект")
        intent = intent_for(raw)
        node = {
            "id": str(raw.get("id") or f"n{index}"),
            "role": _role(raw),
            "label": _label(raw),
            "intent": intent,
            "required": bool(raw.get("required")),
            "value_hint": _norm(raw.get("value") or raw.get("value_hint") or ""),
        }
        if intent:
            seen[intent] = seen.get(intent, 0) + 1
        nodes.append(node)
    return {
        "schema": SCHEMA,
        "url": str(url or ""),
        "title": str(title or ""),
        "captured_at": int(time.time() if captured_at is None else float(captured_at)),
        "nodes": nodes,
        "intents": sorted(seen),
        "duplicates": {key: count for key, count in seen.items() if count > 1},
    }


def find(graph: Mapping[str, Any], intent: str) -> List[Dict[str, Any]]:
    """Все узлы с намерением. Пустой список — поля на странице нет."""
    nodes = graph.get("nodes") if isinstance(graph, Mapping) else None
    if not isinstance(nodes, list):
        raise PerceptionError("граф: нет узлов")
    return [node for node in nodes if node.get("intent") == intent]


def one(graph: Mapping[str, Any], intent: str) -> Optional[Dict[str, Any]]:
    """Ровно один узел или `None`. Неоднозначность — ошибка, а не догадка."""
    found = find(graph, intent)
    if not found:
        return None
    if len(found) > 1:
        raise PerceptionError(f"намерение {intent}: узлов {len(found)}, нужно одно")
    return found[0]


def fields(graph: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Поля формы по порядку — то, что агент будет заполнять."""
    nodes = graph.get("nodes") or []
    return [node for node in nodes if str(node.get("intent") or "").startswith("field:")]


def actions(graph: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Действия страницы. `action:submit` среди них — повод остановиться."""
    nodes = graph.get("nodes") or []
    return [node for node in nodes if str(node.get("intent") or "").startswith("action:")]


def submit_node(graph: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Кнопка отправки: её нажимает человек, не агент."""
    return one(graph, "action:submit")


def missing(graph: Mapping[str, Any], needed: Iterable[str]) -> List[str]:
    """Каких требуемых намерений нет на странице: это задачи, а не ошибки."""
    present = {node.get("intent") for node in graph.get("nodes") or []}
    return [intent for intent in needed if intent not in present]


def describe(graph: Mapping[str, Any]) -> str:
    """Строка для журнала: сколько полей и действий, что за страница."""
    nodes = graph.get("nodes") or []
    page = graph.get("title") or graph.get("url") or "страница"
    ambiguous = len(graph.get("duplicates") or {})
    return (
        f"{page}: полей {len(fields(graph))}, действий {len(actions(graph))}, "
        f"узлов {len(nodes)}, неоднозначных намерений {ambiguous}"
    )


__all__ = [
    "MAX_NODES",
    "PerceptionError",
    "SCHEMA",
    "actions",
    "build_graph",
    "describe",
    "fields",
    "find",
    "intent_for",
    "missing",
    "one",
    "submit_node",
]
