"""«Что осталось закрыть», сетка требований и сортировка каталога.

Три вещи, которые студентка просила после разговора про Common App:

1. «Скажите, чего мне не хватает для этого вуза» — `admissions_match.gaps()`
   и `POST /api/admissions/gaps`;
2. «Покажите требования двух-трёх вузов рядом» — `GET /api/admissions/requirements`
   и таблица сравнения на экране;
3. «Дайте отсортировать по цене и распечатать» — `sort=cost` в поиске каталога.

Главное правило этих тестов — честность: пустое поле каталога никогда не
превращается в «не требуется» и не превращается в «вы не проходите».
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
from app import admissions_router, admissions_match as match, universities  # noqa: E402


@pytest.fixture(scope="module")
def catalog():
    return universities.UniversityCatalog()


@pytest.fixture
def client(tmp_path, catalog):
    store = adm.AdmissionStore(tmp_path / "admissions.json")
    app = FastAPI()
    app.include_router(admissions_router.create_router(store, catalog=catalog))
    return TestClient(app)


# --------------------------------------------------- 1. что осталось закрыть


def _university(**overrides):
    base = {
        "id": 1,
        "name_en": "Test University",
        "hsk_required": True,
        "english_programs_available": False,
        "english_programs_count": 0,
        "cost_per_year": "¥20,000",
        "csca_requirements": ["Mathematics"],
    }
    base.update(overrides)
    return base


def test_hsk_below_the_bar_is_a_blocking_gap():
    gap = match.gaps(_university(), {"answers": {"level": "HSK 3"}})
    hsk = next(item for item in gap["items"] if item["key"] == "hsk")
    assert hsk["state"] == match.GAP_MISSING
    assert "HSK 4" in hsk["detail"]
    assert gap["can_apply"] is False
    assert "hsk" not in [item["key"] for item in gap["items"] if item["state"] == match.GAP_OK]


def test_hsk_at_the_bar_closes_the_requirement():
    gap = match.gaps(_university(), {"answers": {"level": "HSK 5"}})
    hsk = next(item for item in gap["items"] if item["key"] == "hsk")
    assert hsk["state"] == match.GAP_OK
    assert gap["can_apply"] is True


def test_a_university_without_hsk_needs_no_hsk():
    gap = match.gaps(_university(hsk_required=False), {"answers": {"level": "HSK 3"}})
    hsk = next(item for item in gap["items"] if item["key"] == "hsk")
    assert hsk["state"] == match.GAP_OK


def test_no_hsk_answer_is_unknown_not_a_refusal():
    gap = match.gaps(_university(), {})
    hsk = next(item for item in gap["items"] if item["key"] == "hsk")
    assert hsk["state"] == match.GAP_UNKNOWN
    # Уровень не указан — значит «спросить себя», а не «вы не проходите».
    assert gap["can_apply"] is True


def test_a_tight_budget_flags_only_expensive_universities():
    profile = {"answers": {"budget": "денег нет, только стипендия"}}
    cheap = match.gaps(_university(cost_per_year="¥8,000"), profile, median=15_000)
    dear = match.gaps(_university(cost_per_year="¥40,000"), profile, median=15_000)
    assert next(i for i in cheap["items"] if i["key"] == "cost")["state"] == match.GAP_OK
    assert next(i for i in dear["items"] if i["key"] == "cost")["state"] == match.GAP_MISSING
    assert dear["can_apply"] is False


def test_a_missing_price_is_unknown_never_free():
    gap = match.gaps(_university(cost_per_year=""), {"answers": {"budget": "нет денег"}}, median=15_000)
    cost = next(item for item in gap["items"] if item["key"] == "cost")
    assert cost["state"] == match.GAP_UNKNOWN
    assert "не указана" in cost["detail"]
    assert "стоимость" in gap["unknown"]


def test_english_only_matters_when_the_student_asked_for_english():
    wants_en = {"answers": {"languages": "хочу программу на английском"}}
    gap = match.gaps(_university(), wants_en)
    english = next(item for item in gap["items"] if item["key"] == "english")
    assert english["state"] == match.GAP_MISSING

    gap_cn = match.gaps(_university(), {"answers": {"languages": "только китайский"}})
    assert "english" not in [item["key"] for item in gap_cn["items"]]


def test_the_subjects_line_names_the_subjects_once():
    # HSK и стоимость закрыты, чтобы «следующий шаг» указывал именно на предметы.
    gap = match.gaps(_university(csca_requirements=["Mathematics", "Physics"]), {"answers": {"level": "HSK 5"}})
    subjects = next(item for item in gap["items"] if item["key"] == "subjects")
    assert subjects["detail"] == "Mathematics, Physics"
    # Заголовок «предметы CSCA» уже даёт label, в detail он повторяться не должен.
    assert gap["next"].count("предметы CSCA") == 1
    assert "сверить список предметов" in gap["next"]


def test_median_cost_is_the_median_of_known_prices_only():
    rows = [
        {"cost_per_year": "¥10,000"},
        {"cost_per_year": ""},
        {"cost_per_year": "¥30,000"},
        {"cost_per_year": "¥20,000 - ¥40,000"},
        {"cost_per_year": None},
    ]
    assert match.median_cost(rows) == 20_000
    assert match.median_cost([{"cost_per_year": ""}]) is None


def test_the_short_line_says_what_to_close_or_what_is_missing(catalog):
    blocked = match.gaps(_university(cost_per_year="¥40,000"), {"answers": {"budget": "нет денег"}}, median=10_000)
    line = match.gap_line(blocked)
    assert line.startswith("Закрыть: ")
    assert "стоимость" in line

    unknown = match.gaps(_university(cost_per_year=""), {"answers": {"level": "HSK 5"}})
    assert match.gap_line(unknown) == "Нет данных в каталоге: стоимость"

    closed = match.gaps(
        _university(hsk_required=False, cost_per_year="¥10,000", csca_requirements=[]),
        {},
    )
    assert match.gap_line(closed) == "Требования закрыты"


# ------------------------------------------------------ 2. сетка и сравнение


def test_the_grid_reports_how_much_of_the_catalogue_is_filled(client):
    body = client.get("/api/admissions/requirements", params={"track": "china", "limit": 20}).json()
    cover = body["coverage"]
    assert cover["total"] == body["total"] == 310
    assert body["shown"] == 20
    # Пустые поля считаются, а не прячутся: иначе «—» читалось бы как «нет требований».
    assert 0 < cover["cost_per_year"] < cover["total"]
    assert 0 < cover["programs_count"] < cover["total"]


def test_the_grid_lists_the_columns_the_screen_draws(client):
    body = client.get("/api/admissions/requirements", params={"track": "china", "limit": 1}).json()
    keys = [column["key"] for column in body["columns"]]
    assert keys[0] == "name_en"
    assert "hsk_required" in keys
    assert "cost_per_year" in keys
    # Каждая колонка двуязычна, иначе английский интерфейс показывает русский заголовок.
    assert all(column.get("label") and column.get("label_en") for column in body["columns"])


def test_a_row_marks_the_fields_the_catalogue_does_not_have(client):
    body = client.get("/api/admissions/requirements", params={"track": "china", "limit": 40}).json()
    empty = next(row for row in body["rows"] if not row.get("cost_per_year"))
    assert "cost_per_year" in empty["missing"]
    # Поля в ответе нет вовсе — это и есть честное «в каталоге пусто».
    assert "cost_per_year" not in empty


def test_comparing_two_universities_returns_exactly_those_two(client):
    first = client.get("/api/admissions/requirements", params={"track": "china", "limit": 2}).json()["rows"]
    ids = [row["id"] for row in first]
    body = client.get(
        "/api/admissions/requirements",
        params={"track": "china", "ids": ",".join(str(value) for value in ids)},
    ).json()
    assert body["compared"] is True
    assert [row["id"] for row in body["rows"]] == ids
    assert body["not_found"] == []
    # Население для счётчиков покрытия — весь трек, а не только выбранные два.
    assert body["coverage"]["total"] == 310


def test_ids_are_cleaned_up_and_capped(client):
    body = client.get(
        "/api/admissions/requirements",
        params={"track": "china", "ids": "1, 1 ,abc, 2;3,999999"},
    ).json()
    assert [row["id"] for row in body["rows"]] == [1, 2, 3]
    assert body["not_found"] == [999999]

    many = ",".join(str(value) for value in range(1, 20))
    capped = client.get("/api/admissions/requirements", params={"track": "china", "ids": many}).json()
    assert len(capped["rows"]) <= admissions_router.MAX_COMPARE


def test_an_empty_ids_parameter_is_not_a_comparison(client):
    body = client.get("/api/admissions/requirements", params={"track": "china", "ids": ""}).json()
    assert body["compared"] is False
    assert body["rows"]


# ----------------------------------------------------- 3. «что осталось закрыть»


def test_the_gaps_endpoint_answers_for_every_visible_university(client):
    listed = client.get("/api/admissions/universities", params={"track": "china", "limit": 5}).json()
    ids = [item["id"] for item in listed["universities"]]
    body = client.post(
        "/api/admissions/gaps",
        json={"ids": ids, "track": "china", "hsk": 3, "languages": "английский", "budget": "нет денег"},
    ).json()
    assert body["median_cost"] > 0
    assert [row["id"] for row in body["results"]] == ids
    for row in body["results"]:
        assert row["gaps"]["total"] == 4
        assert row["gaps"]["next"]


def test_gaps_are_accounted_from_a_grill_profile_too(client):
    listed = client.get("/api/admissions/universities", params={"track": "china", "limit": 1}).json()
    ids = [item["id"] for item in listed["universities"]]
    body = client.post(
        "/api/admissions/gaps",
        json={"ids": ids, "answers": {"level": "HSK 5", "budget": "нет денег"}},
    ).json()
    gaps = body["results"][0]["gaps"]
    states = {item["key"]: item["state"] for item in gaps["items"]}
    assert states["hsk"] in (match.GAP_OK, match.GAP_UNKNOWN)


def test_unknown_university_in_gaps_is_reported_not_invented(client):
    body = client.post("/api/admissions/gaps", json={"ids": [999999]}).json()
    assert body["results"] == []
    assert body["not_found"] == [999999]


# ------------------------------------------------------------- 4. сортировка


def test_sorting_by_cost_puts_the_cheapest_first_and_the_unknown_last(client):
    body = client.get(
        "/api/admissions/universities", params={"track": "china", "sort": "cost", "limit": 200}
    ).json()
    assert body["sort"] == "cost"
    prices = [universities._cost_number(item.get("cost_per_year")) for item in body["universities"]]
    known = [price for price in prices if price]
    assert known == sorted(known)
    # Записи без цены — в конце, а не в начале списка «сначала дешёвые».
    first_unknown = prices.index(None) if None in prices else len(prices)
    assert all(price is not None for price in prices[:first_unknown])


def test_sorting_by_programmes_is_descending(client):
    body = client.get(
        "/api/admissions/universities", params={"track": "china", "sort": "programs", "limit": 30}
    ).json()
    counts = [int(item.get("programs_count") or 0) for item in body["universities"]]
    assert counts == sorted(counts, reverse=True)


def test_an_unknown_sort_is_ignored_instead_of_breaking_the_catalogue(client):
    body = client.get(
        "/api/admissions/universities", params={"track": "china", "sort": "по-алфавиту"}
    ).json()
    assert body["sort"] == ""
    assert body["universities"]


def test_the_grid_keeps_the_same_sort_order(client):
    body = client.get(
        "/api/admissions/requirements", params={"track": "china", "sort": "cost", "limit": 30}
    ).json()
    assert body["sort"] == "cost"
    prices = [universities._cost_number(row["cost_per_year"]) for row in body["rows"]]
    known = [price for price in prices if price]
    assert known == sorted(known)


# ------------------------------------------- 5. западный трек и честные числа


def _west_university(**overrides):
    base = {
        "id": 1001,
        "name_en": "University of Oxford",
        "country": "GB",
        "hsk_required": False,
        "english_programs_available": True,
        "english_programs_count": 40,
        "cost_per_year": "£33,050 - £48,620",
        "csca_requirements": [],
        "special_requirement": "IELTS 7.0 или TOEFL iBT 110",
    }
    base.update(overrides)
    return base


def test_the_price_keeps_its_own_currency():
    gap = match.gaps(_west_university(), {})
    cost = next(item for item in gap["items"] if item["key"] == "cost")
    assert cost["detail"] == "£33,050 в год"
    # Юань в строке про оксфордские фунты — это не мелочь, а неверная цена.
    assert "¥" not in cost["detail"]


def test_a_western_university_has_no_hsk_and_no_csca_lines():
    profile = {"answers": {"level": "HSK 3", "languages": "английский"}}
    gap = match.gaps(_west_university(), profile)
    keys = [item["key"] for item in gap["items"]]
    assert "hsk" not in keys
    assert "subjects" not in keys
    # Западный вуз судит по IELTS / TOEFL — этот порог и называется.
    assert "tests" in keys
    # Нет порога в карточке — нет и пункта: выдумывать требование нельзя.
    empty = match.gaps(_west_university(special_requirement=""), profile)
    assert "tests" not in [item["key"] for item in empty["items"]]


def test_a_catalogue_placeholder_is_not_a_subject():
    gap = match.gaps(
        _university(csca_requirements=["Mathematics", "Requirements to be specified"]),
        {"answers": {"level": "HSK 5"}},
    )
    subjects = next(item for item in gap["items"] if item["key"] == "subjects")
    assert subjects["detail"] == "Mathematics"
    only_placeholder = match.gaps(
        _university(csca_requirements=["Requirements to be specified"]),
        {"answers": {"level": "HSK 5"}},
    )
    assert (
        next(item for item in only_placeholder["items"] if item["key"] == "subjects")["detail"]
        == "предметные требования в карточке не заполнены"
    )


def test_the_expensive_line_is_judged_in_the_same_currency():
    rows = [
        {"cost_per_year": "¥10,000"},
        {"cost_per_year": "¥30,000"},
        {"cost_per_year": "AUD 40,000 - 52,000"},
        {"cost_per_year": "AUD 50,000 - 60,000"},
    ]
    medians = match.medians_by_currency(rows)
    assert medians["¥"] == 30_000
    assert medians["AUD"] == 50_000

    budget = {"answers": {"budget": "нет денег"}}
    cheap = match.gaps(
        _west_university(country="AU", cost_per_year="AUD 43,000 - 52,000"), budget, median=medians
    )
    assert next(i for i in cheap["items"] if i["key"] == "cost")["state"] == match.GAP_OK
    dear = match.gaps(
        _west_university(country="AU", cost_per_year="AUD 60,000 - 70,000"), budget, median=medians
    )
    assert next(i for i in dear["items"] if i["key"] == "cost")["state"] == match.GAP_MISSING


def test_a_number_median_never_judges_another_currency():
    budget = {"answers": {"budget": "нет денег"}}
    gap = match.gaps(_west_university(), budget, median=15_000)
    cost = next(item for item in gap["items"] if item["key"] == "cost")
    assert cost["state"] == match.GAP_OK
    assert "средней" not in cost["detail"]


def test_the_catalogue_never_serves_a_placeholder_as_a_subject(client):
    """Заглушка файла («Requirements to be specified») — не предмет CSCA.

    Живой прогон нашёл её в карточке Zhengzhou University: студент читал
    требование, которого вуз не выдвигал. Выбрасывается в каталоге, поэтому
    её не увидят ни карточка, ни сетка, ни строка «что осталось закрыть».
    """
    body = client.get("/api/admissions/universities", params={"track": "china", "limit": 200}).json()
    seen = [value for university in body["universities"] for value in university.get("csca_requirements") or []]
    assert not [value for value in seen if universities.is_placeholder(value)]


def test_the_west_track_gaps_are_in_pounds_and_dollars(client):
    listed = client.get("/api/admissions/universities", params={"track": "west", "limit": 6}).json()
    ids = [item["id"] for item in listed["universities"]]
    body = client.post(
        "/api/admissions/gaps",
        json={"ids": ids, "track": "west", "budget": "нет денег"},
    ).json()
    assert body["median_by_currency"]
    assert not {"CNY"} >= set(body["median_by_currency"])
    for row in body["results"]:
        keys = [item["key"] for item in row["gaps"]["items"]]
        assert "hsk" not in keys
        assert "subjects" not in keys
        cost = next(item for item in row["gaps"]["items"] if item["key"] == "cost")
        assert "¥" not in cost["detail"]


# ------------------------------------------------ 6. таблица сравнения на экране


def test_the_compare_table_names_a_university_once():
    """Название вуза — только в шапке столбца, без второй строки «Вуз».

    Живой прогон показал дубль: шапка печатала «Zhengzhou University», а следом
    строка «Вуз» печатала то же самое — на телефоне это съедало ширину, которой
    и так мало. Колонка `name_en` остаётся в ответе сетки (по ней строится
    таблица целиком), но таблица сравнения её строку не рисует.
    """
    page = (_ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")
    start = page.index("function admCompareTable(")
    body = page[start : page.index("async function admScoutLoad(", start)]
    assert "column.key !== 'name_en'" in body
    assert "name_en" in body  # имя всё ещё берётся — но для шапки столбца
