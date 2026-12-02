"""Живая подача заявки: прогон ISSUT по настоящему браузеру.

Что делает по шагам:

1. заводит кампанию, программу, абитуриента и заявление в приёме;
2. строит план по живой странице (`/api/admissions/demo-form`) — дерево
   присылать не нужно, агент читает разметку сам;
3. запускает прогон с согласием человека (`driver=playwright`,
   `user_consent=true`) — клик по «Отправить» делает агент;
4. проверяет, что форма действительно приняла заявку (`/demo-form/inbox`),
   а не что отчёт просто написал «submitted».

Запуск (сервер уже поднят с `ISSUT_LIVE_BROWSER=1`):

    python3.12 scripts/issut_live_demo.py http://127.0.0.1:8001
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else os.getenv("EXAM_ACE_URL", "http://127.0.0.1:8001")).rstrip("/")
API = BASE + "/api/admissions"

#: Профиль абитуриента. Ключи — те же, что ждёт стратегия ISSUT.
PROFILE = {
    "full_name": "Иванов Иван Иванович",
    "snils": "123-456-789 00",
    "email": "ivanov@example.com",
    "phone": "+7 900 111-22-33",
    "program": "Прикладная информатика",
    "exam_score": "265",
    "consent": "да",
}


def call(method: str, path: str, body: dict | None = None, timeout: float = 240.0) -> tuple[int, dict]:
    """Запрос к API приёма: (код, json) даже для ошибок."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        API + path, data=data, method=method, headers={"content-type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        raw = error.read() or b"{}"
        try:
            return error.code, json.loads(raw)
        except ValueError:
            return error.code, {"detail": raw.decode("utf-8", "replace")}


def need(step: str, status: int, payload: dict, key: str) -> str:
    """Остановиться с человеческим текстом, если шаг не дал ожидаемого."""
    if status >= 400 or not payload.get(key):
        raise SystemExit(f"{step}: {status} {json.dumps(payload, ensure_ascii=False)[:400]}")
    return str(payload[key])


CAMPAIGN_NAME = "Приём 2026 (живая подача)"
PROGRAM_TITLE = "Прикладная информатика"
PROGRAM_UNIVERSITY = "Демо-университет"


def ensure_campaign() -> str:
    """Одна демо-кампания, а не новая на каждый прогон.

    Скрипт пишет в тот же `data/admissions.json`, что и продукт: тринадцать
    прогонов оставили тринадцать одинаковых кампаний, и экран приёма честно
    показывал их все.
    """
    status, payload = call("GET", "/campaigns")
    for item in payload.get("campaigns") or []:
        if item.get("name") == CAMPAIGN_NAME:
            return str(item["id"])
    status, campaign = call("POST", "/campaigns", {"name": CAMPAIGN_NAME, "year": 2026})
    return need("кампания", status, campaign, "id")


def ensure_program(campaign_id: str) -> str:
    status, payload = call("GET", f"/programs?campaign_id={campaign_id}")
    for item in payload.get("programs") or []:
        if item.get("title") == PROGRAM_TITLE and item.get("university") == PROGRAM_UNIVERSITY:
            return str(item["id"])
    status, program = call(
        "POST",
        "/programs",
        {
            "campaign_id": campaign_id,
            "title": PROGRAM_TITLE,
            "university": PROGRAM_UNIVERSITY,
            "seats": 25,
        },
    )
    return need("программа", status, program, "id")


def main() -> int:
    campaign_id = ensure_campaign()
    print(f"кампания: {campaign_id}")
    program_id = ensure_program(campaign_id)
    print(f"программа: {program_id}")

    status, applicant = call(
        "POST",
        "/applicants",
        {"email": PROFILE["email"], "name": PROFILE["full_name"], "phone": PROFILE["phone"]},
    )
    applicant_id = need("абитуриент", status, applicant, "id")
    print(f"абитуриент: {applicant_id}")

    status, application = call(
        "POST",
        "/applications",
        {"applicant_id": applicant_id, "program_id": program_id, "profile": PROFILE},
    )
    application_id = need("заявление", status, application, "id")
    print(f"заявление: {application_id}")

    form_url = f"{BASE}/api/admissions/demo-form"
    status, plan = call(
        "POST",
        f"/applications/{application_id}/plan",
        {"url": form_url, "profile": PROFILE},
    )
    if status >= 400:
        raise SystemExit(f"план: {status} {json.dumps(plan, ensure_ascii=False)[:400]}")
    built = plan.get("plan") or {}
    print(f"план: {built.get('status')}, шагов {len(built.get('steps') or [])}")
    print(f"  {plan.get('describe') or plan.get('summary') or ''}")

    before = call("GET", "/demo-form/inbox")[1].get("count", 0)
    status, run = call(
        "POST",
        f"/applications/{application_id}/run",
        {"driver": "playwright", "url": form_url, "user_consent": True},
    )
    if status >= 400:
        raise SystemExit(f"прогон: {status} {json.dumps(run, ensure_ascii=False)[:400]}")
    report = run.get("report") or {}
    print(f"прогон: {report.get('status')}, согласие {run.get('consent')}")
    if report.get("error"):
        print(f"  ошибка: {report['error']}")
    for step in report.get("journal") or []:
        print(f"  · {step.get('action')} {step.get('intent') or ''} {step.get('status') or ''}")

    # Отправку делает JS формы, поэтому запись приходит на сервер чуть позже клика
    # (а через туннель — заметно позже). Ждём до 15 секунд, а не один запрос.
    after = call("GET", "/demo-form/inbox")[1]
    for _ in range(30):
        if after.get("count", 0) > before:
            break
        time.sleep(0.5)
        after = call("GET", "/demo-form/inbox")[1]
    accepted = after.get("count", 0) > before
    print(f"форма приняла заявку: {'да' if accepted else 'НЕТ'} (в inbox {after.get('count', 0)})")
    if accepted:
        print(f"  запись: {json.dumps(after['items'][-1], ensure_ascii=False)}")
    return 0 if accepted and report.get("status") == "submitted" else 1


if __name__ == "__main__":
    raise SystemExit(main())
