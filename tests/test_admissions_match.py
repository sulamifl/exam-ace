"""Живые жалобы студентки: подбор вузов, дубли, подача и один аккаунт на почту.

Четыре строки из чата, каждая — баг:

1. «функция подбора вузов просто вернула мне то что я сама написала… он ничего
   мне не подобрал, а просто вернул мой инпут с подписью профиль готов» —
   `/api/grill/finish` отдавал профиль и его же описание, а вузы не искал;
2. «вузы дублируются» — в каталоге семь пар с одним и тем же вузом;
3. «подать заявление можно не во все уники из списка вузы, а только в те что
   отображаются в блоке кампании, и там все вперемешку и китайские и западные» —
   программы кампании не фильтровались по направлению, а у вузов каталога
   кнопки подачи не было вовсе;
4. «при регистрации можно создать несколько аккаунтов на один и тот же имейл» —
   сервер такое запрещает, но студентка видела английскую ошибку и не поняла,
   что аккаунт один.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import admissions as adm  # noqa: E402
from app import admissions_match as match  # noqa: E402
from app import admissions_router, grill_me as grill, grill_router, universities  # noqa: E402
from app.accounts import AccountError, UserStore  # noqa: E402

#: Ответы из того самого диалога — с городами, HSK 5 и «денег нет».
REPORTED_PROFILE = {
    "answers": {
        "goal": (
            "985 вузы Китая в Пекине, Шэньчжэне и Тяньцзине, software engineering / AI, "
            "бакалавриат, полное покрытие (обучение и общежитие) плюс месячная стипендия"
        ),
        "level": "HSK 5 (241 балл, HSKK 65), средний балл аттестата 4.8, Duolingo 135 (C1)",
        "budget": "денег на оплату 985 нет, 1500 юаней в месяц на проживание",
        "countries": "только Китай",
        "languages": "только китайский",
        "risk": "ambitious",
    }
}


@pytest.fixture(scope="module")
def catalog():
    return universities.UniversityCatalog()


# --------------------------------------------------------------- 2. дубли вузов


def test_no_university_is_listed_twice(catalog):
    seen = {}
    for item in catalog.all():
        name = (item.get("name_cn") or item.get("name_en") or "").strip().lower()
        key = (name, (item.get("location_city") or "").strip().lower())
        assert key not in seen, f"дубль в каталоге: {key}"
        seen[key] = item
    # 317 записей Китая минус семь дублей плюс 24 вуза Запада.
    assert catalog.total() == 334


def test_a_duplicate_keeps_both_sets_of_requirements(catalog):
    """Слияние не теряет данные: HSK, программы и предметы объединяются."""
    merged = catalog.get(54)  # id записи, которую склеили
    assert merged["id"] == 3
    assert merged["hsk_required"] is True  # «да» от одной из двух записей
    assert merged["programs_count"] == 20  # большее из 10 и 20
    assert "Chinese (Humanities)" in merged["csca_requirements"]
    assert "Physics" in merged["csca_requirements"]


def test_two_different_universities_with_one_english_name_stay_two(catalog):
    """暨南大学 и 济南大学 по-английски оба Jinan University — это две школы."""
    names = {
        item["name_cn"]
        for item in catalog.all()
        if str(item.get("name_en") or "").lower().startswith("jinan university")
    }
    assert {"暨南大学", "济南大学"} <= names


# ------------------------------------------------------------- 1. подбор вузов


def test_the_grill_matches_universities_instead_of_echoing_answers(catalog):
    found = match.matches(REPORTED_PROFILE, catalog, limit=3)
    assert found, "подбор обязан вернуть вузы, а не только ответы студентки"
    for row in found:
        assert row["university"]["country"] == "CN"
        assert row["reasons"], "у каждого вуза должна быть причина"


def test_the_match_names_the_city_and_the_hsk(catalog):
    found = match.matches(REPORTED_PROFILE, catalog, limit=3)
    cities = {row["university"]["location_city"] for row in found}
    assert cities <= {"Beijing", "Shenzhen", "Tianjin"}, cities
    reasons = " ".join(reason for row in found for reason in row["reasons"])
    assert "HSK 5" in reasons


def test_an_empty_profile_does_not_invent_a_match(catalog):
    assert match.matches({}, catalog) == []
    assert match.matches({"answers": {}}, catalog) == []


def test_the_finish_response_carries_matches_and_says_so(catalog):
    app = FastAPI()
    app.include_router(
        grill_router.create_router(match_of=lambda profile: match.matches(profile, catalog, limit=3))
    )
    client = TestClient(app)
    state = grill.new_session(grill_router.PRODUCT)
    for key, value in REPORTED_PROFILE["answers"].items():
        state = client.post(
            "/api/grill/answer", json={"state": state, "key": key, "value": value}
        ).json()["state"]

    body = client.post("/api/grill/finish", json={"state": state}).json()
    assert len(body["matches"]) == 3
    assert "Подобрано:" in body["summary"]
    # Строка не должна разрастаться: страница показывает её одним абзацем.
    assert len(body["summary"]) < 600


def test_finish_without_matches_says_what_is_missing():
    app = FastAPI()
    app.include_router(grill_router.create_router(match_of=lambda profile: []))
    client = TestClient(app)
    state = grill.new_session(grill_router.PRODUCT)
    body = client.post("/api/grill/finish", json={"state": state}).json()
    assert body["matches"] == []
    assert grill_router.NO_MATCH_NOTE in body["summary"]


# --------------------------------------------------- 3. трек и подача из любого вуза


@pytest.fixture
def admissions_client(tmp_path, catalog):
    store = adm.AdmissionStore(tmp_path / "admissions.json")
    app = FastAPI()
    app.include_router(admissions_router.create_router(store, catalog=catalog))
    client = TestClient(app)
    campaign = adm.seed_campaign(store)
    adm.seed_programs(store, campaign["id"], catalog.search(only_countries=["CN"], limit=3)["universities"])
    adm.seed_programs(
        store, campaign["id"], catalog.search(only_countries=["GB", "US", "CA", "AU"], limit=3)["universities"]
    )
    return client, store, campaign


def test_the_campaign_lists_only_the_chosen_track(admissions_client):
    client, _, campaign = admissions_client
    both = client.get("/api/admissions/programs", params={"campaign_id": campaign["id"]}).json()
    assert {item["country"] for item in both["programs"]} == {"CN", "GB"}

    china = client.get(
        "/api/admissions/programs", params={"campaign_id": campaign["id"], "track": "china"}
    ).json()
    assert china["track"] == "china"
    assert {item["country"] for item in china["programs"]} == {"CN"}

    west = client.get(
        "/api/admissions/programs", params={"campaign_id": campaign["id"], "track": "west"}
    ).json()
    assert {item["country"] for item in west["programs"]} == {"GB"}


def test_any_university_of_the_catalogue_can_be_applied_to(admissions_client, catalog):
    client, _, campaign = admissions_client
    listed = {item["university"] for item in client.get(
        "/api/admissions/programs", params={"campaign_id": campaign["id"]}
    ).json()["programs"]}
    # Вуза нет среди программ кампании — и всё равно подать заявление можно.
    target = next(
        item for item in catalog.all(only_countries=["CN"]) if item["name_en"] not in listed
    )
    picked = client.post(
        "/api/admissions/programs/pick",
        json={"campaign_id": campaign["id"], "university_id": target["id"]},
    )
    assert picked.status_code == 200
    program = picked.json()
    assert program["university"] == target["name_en"]
    assert program["country"] == "CN"
    assert program["city"] == target["location_city"]
    assert program["seats"] == 0  # мест вуз не публиковал — не выдумываем

    # Повторное нажатие не плодит вторую программу того же вуза.
    again = client.post(
        "/api/admissions/programs/pick",
        json={"campaign_id": campaign["id"], "university_id": target["id"]},
    ).json()
    assert again["id"] == program["id"]

    unknown = client.post(
        "/api/admissions/programs/pick",
        json={"campaign_id": campaign["id"], "university_id": 999999},
    )
    assert unknown.status_code == 404


# --------------------------------------------------------------- 4. один аккаунт


def test_a_second_account_on_the_same_email_is_refused(tmp_path):
    store = UserStore(tmp_path / "users.json")
    store.signup("Student@Example.com", "correct-horse-battery", "session-a")
    for variant in ("student@example.com", " STUDENT@EXAMPLE.COM "):
        with pytest.raises(AccountError):
            store.signup(variant, "correct-horse-battery", "session-b")
    assert store.count() == 1


def test_the_duplicate_email_error_is_explained_in_russian(tmp_path):
    """Сервер отвечает по-английски; экран обязан сказать это по-русски.

    Студентка прочла «That email is already registered» как «система не
    разберётся, какой из аккаунтов её» — то есть решила, что аккаунтов два.
    """
    store = UserStore(tmp_path / "users.json")
    store.signup("student@example.com", "correct-horse-battery", "session-a")
    with pytest.raises(AccountError) as error:
        store.signup("student@example.com", "correct-horse-battery", "session-b")

    page = (_ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")
    assert str(error.value) in page, "серверный текст обязан быть в словаре экрана"
    assert "уже зарегистрирован" in page
    assert "authErrorText" in page


def test_the_admissions_screen_scopes_programmes_and_applies_from_the_catalogue():
    page = (_ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")
    assert "track=${encodeURIComponent(trackKey())}" in page
    assert "/api/admissions/programs/pick" in page
    assert "admApplyUni(" in page
