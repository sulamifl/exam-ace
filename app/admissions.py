"""Платформа вузовского приёма в exam-ace.

Модуль закрывает дыру, которая до сих пор была только в PRD: у продукта не
было приёмной кампании, абитуриента, заявления и решения. Здесь — модель и
хранилище, без FastAPI и без БД: один JSON-файл рядом с сессиями, как у
`accounts.py`. Этого достаточно, чтобы абитуриент прошёл путь

    кампания → программа → заявление → документы → подача → решение

и увидел его целиком при следующем входе, а тесты не требовали ни Postgres,
ни запуска сервера.

Ключевые правила (каждое — отдельный отказ, а не «молча проглотили»):

* заявление создаётся только на существующих программу и абитуриента,
  причём программа должна быть в открытой кампании;
* подать заявление нельзя без обязательных документов, нельзя дважды и
  нельзя после закрытия кампании (`allow_late` снимает последнее);
* решение выносится только по поданному заявлению и только один раз —
  повторное решение меняет статус, но пишется в историю;
* профиль 🍖 Grill Me превращается в ранжированные рекомендации программ:
  страна/язык/бюджет/риск влияют на балл, и каждое попадание объяснено.
"""

from __future__ import annotations

import json
import secrets
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from csca_engine.content import ROOT

from . import countries

SCHEMA = "admissions.v1"
DEFAULT_PATH = ROOT / "data" / "admissions.json"

#: Статусы заявления. Переходы ограничены: назад из решения не ходим.
STATUS_DRAFT = "draft"
STATUS_SUBMITTED = "submitted"
STATUS_DECIDED = "decided"
STATUS_WITHDRAWN = "withdrawn"
STATUSES = (STATUS_DRAFT, STATUS_SUBMITTED, STATUS_DECIDED, STATUS_WITHDRAWN)

DECISION_OFFER = "offer"
DECISION_WAITLIST = "waitlist"
DECISION_REJECT = "reject"
DECISIONS = (DECISION_OFFER, DECISION_WAITLIST, DECISION_REJECT)

#: Что обязано быть в досье до подачи. Проверяется по `kind` документа.
REQUIRED_DOCS = ("passport", "diploma", "transcript")

_ALLOWED_TRANSITIONS = {
    STATUS_DRAFT: (STATUS_SUBMITTED, STATUS_WITHDRAWN),
    STATUS_SUBMITTED: (STATUS_DECIDED, STATUS_WITHDRAWN),
    STATUS_DECIDED: (),
    STATUS_WITHDRAWN: (),
}

#: Уровни обучения — значения из справочника, а не свободный текст.
LEVELS = ("bachelor", "master", "phd", "language", "college")

#: Ключи профиля Grill Me, которые влияют на рекомендацию.
RISK_BUCKETS = {"safe": "надёжно", "balanced": "сбалансированно", "ambitious": "амбициозно"}


class AdmissionError(ValueError):
    """Действие отклонено правилом домена; сообщение показывается как есть."""


def _now() -> float:
    return time.time()


def _today() -> str:
    return date.today().isoformat()


def _id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(5)}"


def _as_date(value: Any) -> Optional[str]:
    """Нормализовать дату кампании. Пустое значение — «без дедлайна»."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as error:
        raise AdmissionError(f"дата должна быть в формате YYYY-MM-DD: {text}") from error


class AdmissionStore:
    """Кампании, программы, абитуриенты и заявления в одном JSON-файле."""

    def __init__(self, path: Path | str = DEFAULT_PATH) -> None:
        self.path = Path(path)

    # ---------------------------------------------------------------- хранилище
    def _empty(self) -> Dict[str, Any]:
        return {
            "schema": SCHEMA,
            "campaigns": {},
            "programs": {},
            "applicants": {},
            "applications": {},
        }

    def _read(self) -> Dict[str, Any]:
        if not self.path.exists():
            return self._empty()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return self._empty()
        data = self._empty()
        if isinstance(raw, dict):
            for key in ("campaigns", "programs", "applicants", "applications"):
                value = raw.get(key)
                if isinstance(value, dict):
                    data[key] = value
        return data

    def _write(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.path)

    # ---------------------------------------------------------------- кампании
    def create_campaign(
        self,
        name: str,
        *,
        year: Optional[int] = None,
        opens: Any = None,
        closes: Any = None,
        allow_late: bool = False,
        note: str = "",
    ) -> Dict[str, Any]:
        title = str(name or "").strip()
        if not title:
            raise AdmissionError("название кампании обязательно")
        campaign = {
            "id": _id("cmp"),
            "name": title,
            "year": int(year or date.today().year),
            "opens": _as_date(opens),
            "closes": _as_date(closes),
            "allow_late": bool(allow_late),
            "note": str(note or ""),
            "created_at": _now(),
        }
        data = self._read()
        data["campaigns"][campaign["id"]] = campaign
        self._write(data)
        return campaign

    def list_campaigns(self) -> List[Dict[str, Any]]:
        data = self._read()
        items = list(data["campaigns"].values())
        items.sort(key=lambda item: (item.get("year", 0), item.get("created_at", 0)))
        return items

    def get_campaign(self, campaign_id: str) -> Optional[Dict[str, Any]]:
        return self._read()["campaigns"].get(str(campaign_id or ""))

    def is_open(self, campaign: Dict[str, Any], *, today: Optional[str] = None) -> bool:
        """Открыта ли кампания сегодня. Без дат — открыта (ручной режим)."""
        moment = today or _today()
        opens = campaign.get("opens")
        closes = campaign.get("closes")
        if opens and moment < str(opens):
            return False
        if closes and moment > str(closes):
            return bool(campaign.get("allow_late"))
        return True

    # ---------------------------------------------------------------- программы
    def create_program(
        self,
        campaign_id: str,
        title: str,
        *,
        university: str,
        country: str = countries.DEFAULT_COUNTRY,
        level: str = "bachelor",
        seats: int = 0,
        tuition: Optional[int] = None,
        currency: str = "RUB",
        language: str = "ru",
        city: str = "",
        requirements: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        campaign = self.get_campaign(campaign_id)
        if campaign is None:
            raise AdmissionError(f"кампания не найдена: {campaign_id}")
        name = str(title or "").strip()
        if not name:
            raise AdmissionError("название программы обязательно")
        if str(level) not in LEVELS:
            raise AdmissionError(f"неизвестный уровень: {level}")
        # Страна — поле программы, а не подстрока в названии вуза: без него
        # рекомендация «Казахстан» находила китайские вузы по слову в тексте.
        wanted = str(country or "").strip()
        code = countries.DEFAULT_COUNTRY if not wanted else countries.normalize_country(wanted)
        if code is None:
            raise AdmissionError(f"неизвестная страна: {country}")
        program = {
            "id": _id("prg"),
            "campaign_id": campaign["id"],
            "title": name,
            "university": str(university or "").strip() or "—",
            "country": code,
            "country_name": countries.country_name(code),
            "level": str(level),
            "seats": max(0, int(seats or 0)),
            "tuition": None if tuition is None else max(0, int(tuition)),
            "currency": str(currency or "RUB").upper()[:8],
            "language": str(language or "ru")[:8],
            "city": str(city or "").strip(),
            "requirements": [str(item).strip() for item in (requirements or []) if str(item).strip()],
            "created_at": _now(),
        }
        data = self._read()
        data["programs"][program["id"]] = program
        self._write(data)
        return program

    def list_programs(self, *, campaign_id: Optional[str] = None) -> List[Dict[str, Any]]:
        data = self._read()
        items = list(data["programs"].values())
        if campaign_id:
            items = [item for item in items if item.get("campaign_id") == campaign_id]
        items.sort(key=lambda item: (item.get("university", ""), item.get("title", "")))
        return items

    def get_program(self, program_id: str) -> Optional[Dict[str, Any]]:
        return self._read()["programs"].get(str(program_id or ""))

    # -------------------------------------------------------------- абитуриенты
    def upsert_applicant(
        self,
        email: str,
        *,
        name: str = "",
        phone: str = "",
        subject: str = "",
        profile: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Найти абитуриента по email (или subject) и обновить контакты.

        `subject` — глобальный ``eduos:usr_…``: он первичен, поэтому смена
        адреса почты не создаёт второго абитуриента.
        """
        clean = str(email or "").strip().lower()
        key_subject = str(subject or "").strip()
        if not clean and not key_subject:
            raise AdmissionError("нужен email или subject")
        data = self._read()
        found = None
        for item in data["applicants"].values():
            if key_subject and item.get("subject") == key_subject:
                found = item
                break
            if not key_subject and clean and item.get("email") == clean:
                found = item
                break
        if found is None:
            found = {
                "id": _id("apl"),
                "email": clean,
                "name": str(name or "").strip(),
                "phone": str(phone or "").strip(),
                "subject": key_subject,
                "profile": dict(profile or {}),
                "created_at": _now(),
            }
            data["applicants"][found["id"]] = found
        else:
            if clean:
                found["email"] = clean
            if name:
                found["name"] = str(name).strip()
            if phone:
                found["phone"] = str(phone).strip()
            if key_subject:
                found["subject"] = key_subject
            if profile:
                merged = dict(found.get("profile") or {})
                merged.update(profile)
                found["profile"] = merged
            found["updated_at"] = _now()
            data["applicants"][found["id"]] = found
        self._write(data)
        return found

    def get_applicant(self, applicant_id: str) -> Optional[Dict[str, Any]]:
        return self._read()["applicants"].get(str(applicant_id or ""))

    def find_applicant(self, email: str) -> Optional[Dict[str, Any]]:
        """Абитуриент по почте — только чтение, в отличие от `upsert_applicant`.

        Экрану приёма нужно показать «мои заявления» ещё до первого действия.
        Через upsert это было бы враньём в другую сторону: просмотр списка
        тихо заводил бы абитуриента на каждого, кто открыл страницу.
        """
        clean = str(email or "").strip().lower()
        if not clean:
            return None
        for item in self._read()["applicants"].values():
            if str(item.get("email") or "").strip().lower() == clean:
                return item
        return None

    def list_applicants(self) -> List[Dict[str, Any]]:
        return list(self._read()["applicants"].values())

    # ---------------------------------------------------------------- заявления
    def create_application(
        self,
        applicant_id: str,
        program_id: str,
        *,
        profile: Optional[Dict[str, Any]] = None,
        note: str = "",
        portal: str = "",
    ) -> Dict[str, Any]:
        applicant = self.get_applicant(applicant_id)
        if applicant is None:
            raise AdmissionError(f"абитуриент не найден: {applicant_id}")
        program = self.get_program(program_id)
        if program is None:
            raise AdmissionError(f"программа не найдена: {program_id}")
        campaign = self.get_campaign(program.get("campaign_id", ""))
        if campaign is None:
            raise AdmissionError("у программы нет кампании")
        if not self.is_open(campaign):
            raise AdmissionError(f"кампания закрыта: {campaign.get('name')}")
        data = self._read()
        for item in data["applications"].values():
            if item.get("applicant_id") == applicant["id"] and item.get("program_id") == program["id"]:
                if item.get("status") != STATUS_WITHDRAWN:
                    raise AdmissionError("заявление на эту программу уже есть")
        application = {
            "id": _id("app"),
            "applicant_id": applicant["id"],
            "program_id": program["id"],
            "campaign_id": campaign["id"],
            "status": STATUS_DRAFT,
            "documents": [],
            "history": [{"at": _now(), "status": STATUS_DRAFT, "note": "заявление создано"}],
            "profile": dict(profile or applicant.get("profile") or {}),
            "note": str(note or ""),
            # Адрес настоящей анкеты вуза: агент заполняет ту страницу, которую
            # открыл человек, а не встроенную демо-форму.
            "portal": str(portal or ""),
            "decision": None,
            "created_at": _now(),
        }
        data["applications"][application["id"]] = application
        self._write(data)
        return application

    def get_application(self, application_id: str) -> Optional[Dict[str, Any]]:
        return self._read()["applications"].get(str(application_id or ""))

    def set_portal(self, application_id: str, url: str) -> Dict[str, Any]:
        """Запомнить адрес настоящей анкеты: его откроет живой браузер."""
        application = self._require_application(application_id)
        data = self._read()
        stored = data["applications"].get(application["id"])
        if stored is None:
            raise AdmissionError("заявление исчезло между чтением и записью")
        stored["portal"] = str(url or "").strip()
        data["applications"][application["id"]] = stored
        self._write(data)
        return stored

    def list_applications(
        self,
        *,
        applicant_id: Optional[str] = None,
        program_id: Optional[str] = None,
        campaign_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        items = list(self._read()["applications"].values())
        if applicant_id:
            items = [item for item in items if item.get("applicant_id") == applicant_id]
        if program_id:
            items = [item for item in items if item.get("program_id") == program_id]
        if campaign_id:
            items = [item for item in items if item.get("campaign_id") == campaign_id]
        if status:
            items = [item for item in items if item.get("status") == status]
        items.sort(key=lambda item: item.get("created_at", 0), reverse=True)
        return items

    def add_document(
        self,
        application_id: str,
        kind: str,
        *,
        name: str = "",
        uri: str = "",
        checksum: str = "",
    ) -> Dict[str, Any]:
        application = self._require_application(application_id)
        if application["status"] not in (STATUS_DRAFT, STATUS_SUBMITTED):
            raise AdmissionError("документы принимаются только до решения")
        doc_kind = str(kind or "").strip().lower()
        if not doc_kind:
            raise AdmissionError("тип документа обязателен")
        document = {
            "kind": doc_kind,
            "name": str(name or doc_kind),
            "uri": str(uri or ""),
            "checksum": str(checksum or ""),
            "added_at": _now(),
        }
        data = self._read()
        stored = data["applications"].get(application["id"])
        if stored is None:
            raise AdmissionError("заявление исчезло между чтением и записью")
        stored.setdefault("documents", []).append(document)
        stored.setdefault("history", []).append(
            {"at": _now(), "status": stored["status"], "note": f"документ: {doc_kind}"}
        )
        data["applications"][application["id"]] = stored
        self._write(data)
        return stored

    def missing_documents(self, application: Dict[str, Any]) -> List[str]:
        have = {str(doc.get("kind")) for doc in application.get("documents") or []}
        return [kind for kind in REQUIRED_DOCS if kind not in have]

    def submit(self, application_id: str, *, today: Optional[str] = None) -> Dict[str, Any]:
        application = self._require_application(application_id)
        self._transition(application, STATUS_SUBMITTED)
        missing = self.missing_documents(application)
        if missing:
            raise AdmissionError("не хватает документов: " + ", ".join(missing))
        program = self.get_program(application.get("program_id", ""))
        campaign = self.get_campaign((program or {}).get("campaign_id", ""))
        if campaign is None:
            raise AdmissionError("у программы нет кампании")
        if not self.is_open(campaign, today=today):
            raise AdmissionError(f"кампания закрыта: {campaign.get('name')}")
        updated = self._set_status(application, STATUS_SUBMITTED, "заявление подано")
        return updated

    def decide(
        self,
        application_id: str,
        decision: str,
        *,
        reason: str = "",
        score: Optional[int] = None,
    ) -> Dict[str, Any]:
        application = self._require_application(application_id)
        verdict = str(decision or "").strip().lower()
        if verdict not in DECISIONS:
            raise AdmissionError(f"неизвестное решение: {decision}")
        if application["status"] != STATUS_SUBMITTED:
            raise AdmissionError("решение выносится только по поданному заявлению")
        updated = self._set_status(
            application,
            STATUS_DECIDED,
            f"решение: {verdict}" + (f" ({reason})" if reason else ""),
        )
        data = self._read()
        stored = data["applications"][application["id"]]
        stored["decision"] = {
            "verdict": verdict,
            "reason": str(reason or ""),
            "score": None if score is None else int(score),
            "at": _now(),
        }
        data["applications"][application["id"]] = stored
        self._write(data)
        return stored

    def withdraw(self, application_id: str, *, note: str = "") -> Dict[str, Any]:
        application = self._require_application(application_id)
        self._transition(application, STATUS_WITHDRAWN)
        return self._set_status(application, STATUS_WITHDRAWN, note or "заявление отозвано")

    # ---------------------------------------------------------------- сводка
    def summary(self, applicant_id: str) -> Dict[str, Any]:
        """Что у абитуриента происходит: заявления, решения, следующие шаги."""
        applicant = self.get_applicant(applicant_id)
        if applicant is None:
            raise AdmissionError(f"абитуриент не найден: {applicant_id}")
        applications = self.list_applications(applicant_id=applicant["id"])
        counts = {status: 0 for status in STATUSES}
        offers = 0
        for item in applications:
            counts[item.get("status", STATUS_DRAFT)] = counts.get(item.get("status", STATUS_DRAFT), 0) + 1
            verdict = (item.get("decision") or {}).get("verdict")
            if verdict == DECISION_OFFER:
                offers += 1
        next_steps = []
        for item in applications:
            if item["status"] == STATUS_DRAFT:
                missing = self.missing_documents(item)
                next_steps.append(
                    {
                        "application_id": item["id"],
                        "action": "документы" if missing else "подать",
                        "missing": missing,
                    }
                )
        return {
            "applicant": applicant,
            "applications": applications,
            "counts": counts,
            "offers": offers,
            "next_steps": next_steps,
        }

    # ---------------------------------------------------------------- рекомендации
    def recommend(self, profile: Dict[str, Any], *, limit: int = 5) -> List[Dict[str, Any]]:
        """Ранжировать открытые программы по профилю 🍖 Grill Me.

        Балл объясним: за каждое совпадение начисляется вес, причина попадает
        в `reasons`. Профиль может быть неполным — тогда просто меньше причин,
        а не пустая выдача.
        """
        answers = dict((profile or {}).get("answers") or {})
        assumptions = dict((profile or {}).get("assumptions") or {})
        wanted = countries.resolve_many(_split(answers.get("countries")))
        languages = _split(answers.get("languages"))
        budget = _number(answers.get("budget"))
        risk = str(answers.get("risk") or "").strip().lower()
        ranked: List[Dict[str, Any]] = []
        for program in self.list_programs():
            campaign = self.get_campaign(program.get("campaign_id", ""))
            if campaign is None or not self.is_open(campaign):
                continue
            score = 0
            reasons: List[str] = []
            haystack = " ".join(
                str(program.get(key) or "") for key in ("university", "city", "title")
            ).lower()
            # Страна программы сравнивается кодом, а не подстрокой: подстрока
            # находила «Казахстан» в китайском вузе, если слово встретилось
            # в названии, и путала «Китай» с «Китайский».
            program_country = countries.normalize_country(program.get("country"))
            for code in wanted:
                matched = program_country == code
                if not matched and program_country is None:
                    # Программа создана до мультистрановости: поля нет, остаётся
                    # старый путь по названию — иначе такие записи выпадут из
                    # рекомендаций полностью.
                    matched = countries.country_name(code).lower() in haystack
                if matched:
                    score += 3
                    reasons.append(f"страна: {countries.country_name(code)}")
            if languages:
                if str(program.get("language", "")).lower() in [item.lower() for item in languages]:
                    score += 2
                    reasons.append(f"язык: {program.get('language')}")
            tuition = program.get("tuition")
            if budget and isinstance(tuition, int):
                if tuition <= budget:
                    score += 2
                    reasons.append("бюджет подходит")
                elif tuition <= budget * 1.25:
                    score += 1
                    reasons.append("бюджет почти подходит")
            if risk in RISK_BUCKETS:
                if risk == "safe" and program.get("seats", 0) >= 20:
                    score += 1
                    reasons.append("много мест — надёжный вариант")
                if risk == "ambitious":
                    score -= 1
                    reasons.append("амбициозная цель — вариант как цель")
            if assumptions:
                reasons.append("часть данных — допущения, уточните перед подачей")
            ranked.append(
                {
                    "program": program,
                    "campaign": campaign,
                    "score": score,
                    "reasons": reasons,
                }
            )
        ranked.sort(key=lambda item: (-item["score"], item["program"].get("title", "")))
        return ranked[: max(1, int(limit or 5))]

    # ---------------------------------------------------------------- служебное
    def _require_application(self, application_id: str) -> Dict[str, Any]:
        application = self.get_application(application_id)
        if application is None:
            raise AdmissionError(f"заявление не найдено: {application_id}")
        return application

    def _transition(self, application: Dict[str, Any], target: str) -> None:
        current = str(application.get("status") or STATUS_DRAFT)
        if target == current:
            raise AdmissionError(f"заявление уже в статусе {target}")
        allowed = _ALLOWED_TRANSITIONS.get(current, ())
        if target not in allowed:
            raise AdmissionError(f"из {current} нельзя перейти в {target}")

    def _set_status(self, application: Dict[str, Any], status: str, note: str) -> Dict[str, Any]:
        data = self._read()
        stored = data["applications"].get(application["id"])
        if stored is None:
            raise AdmissionError("заявление исчезло между чтением и записью")
        stored["status"] = status
        stored.setdefault("history", []).append({"at": _now(), "status": status, "note": note})
        data["applications"][application["id"]] = stored
        self._write(data)
        return stored


SEED_CAMPAIGN_NOTE = (
    "Кампания открыта платформой: программы — вузы из каталога, количество "
    "мест вуз пока не опубликовал."
)


def seed_campaign(store: AdmissionStore, *, today: Optional[date] = None) -> Dict[str, Any]:
    """Открыть приём — один раз, до появления настоящих кампаний вузов.

    Без кампании экран приёма показывал 341 вуз и «Кампаний пока нет»: кнопка
    «Подать заявление» была неактивна физически, путь «программа → заявление →
    документы → решение» нельзя было пройти. Существующие кампании не трогаем.
    """
    moment = today or date.today()
    return store.create_campaign(
        f"Приём {moment.year}",
        year=moment.year,
        opens=moment.isoformat(),
        closes=(moment + timedelta(days=180)).isoformat(),
        note=SEED_CAMPAIGN_NOTE,
    )


def seed_programs(
    store: AdmissionStore,
    campaign_id: str,
    universities: Iterable[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Программы первой кампании — из каталога вузов, без выдуманных чисел.

    Название, город, страна и требования берутся из карточки вуза. Места
    остаются нулём (вуз их не публиковал), и экран пишет «места не указаны», а
    не рисует случайные сто: цифра, которую никто не подтверждал, — это тот же
    обман, что и подставленные «89 дней до экзамена».
    """
    created: List[Dict[str, Any]] = []
    for item in universities:
        name = str(item.get("name_en") or item.get("name_ru") or "").strip()
        if not name:
            continue
        requirements = [str(value) for value in (item.get("csca_requirements") or [])]
        special = str(item.get("special_requirement") or "").strip()
        if special:
            requirements.append(special)
        created.append(
            store.create_program(
                campaign_id,
                f"Bachelor · {name}",
                university=name,
                country=str(item.get("country") or ""),
                seats=0,
                language="en" if item.get("english_programs_available") else "",
                city=str(item.get("location_city") or ""),
                requirements=requirements,
            )
        )
    return created


def _split(value: Any) -> List[str]:
    """«Китай, Малайзия»/«китай;малайзия» → список без пустых элементов."""
    text = str(value or "")
    parts = [chunk.strip() for chunk in text.replace(";", ",").split(",")]
    return [part for part in parts if part]


def _number(value: Any) -> Optional[int]:
    """Бюджет из ответа: «до 200 000 ₽/год» → 200000. Нет цифр — None."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return int(digits) if digits else None


__all__ = [
    "AdmissionError",
    "AdmissionStore",
    "SEED_CAMPAIGN_NOTE",
    "seed_campaign",
    "seed_programs",
    "DECISIONS",
    "DECISION_OFFER",
    "DECISION_REJECT",
    "DECISION_WAITLIST",
    "LEVELS",
    "REQUIRED_DOCS",
    "SCHEMA",
    "STATUSES",
    "STATUS_DECIDED",
    "STATUS_DRAFT",
    "STATUS_SUBMITTED",
    "STATUS_WITHDRAWN",
]
