"""Разведчик каталога: приносит кандидатов, следит за изменениями, не врёт.

Проверяем четыре обещания из [`app/scout.py`](app/scout.py:1):

1. находка всегда с источником — `source_url` и кусок страницы `source_text`;
2. разведчик не пишет в каталог: `catalog.total()` не сдвигается ни на одну
   запись, пока человек не согласился;
3. второй обход замечает, что на странице что-то поменялось (`changed`);
4. без сети он честно говорит «офлайн», а не выдумывает вузы.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import admissions as adm  # noqa: E402
from app import admissions_router, scout, universities  # noqa: E402

PAGE = """<html><head><style>.x{color:red}</style><script>var a = 1;</script></head>
<body>
<h1>Partner universities</h1>
<div>Peking University Health Science Center — Beijing. Tuition ¥26,000 per year. HSK level 5 required. 45 programs.</div>
<div>Northwestern Polytechnical University — Xi'an. Tuition RMB 18,000 per year. English-taught programs available. Deadline 2026-06-30.</div>
<p>浙江大学 学费 ¥20,000 每年，英语授课，30 programs。</p>
</body></html>
"""


@pytest.fixture(scope="module")
def catalog():
    return universities.UniversityCatalog()


def fake_fetcher(html: str = PAGE, *, status: int = 200):
    def _fetch(url: str, **_: object) -> dict:
        return {"url": url, "status": status, "text": html, "hash": str(abs(hash(html)))[:16], "error": ""}

    return _fetch


# ------------------------------------------------------------------- разбор


def test_the_scout_reads_universities_out_of_a_page():
    cards = scout.extract(scout.page_text(PAGE), url="https://example.edu/list")
    names = [card["name_en"] or card["name_cn"] for card in cards]
    assert "Peking University Health Science Center" in names
    assert any("浙江大学" in name for name in names)


def test_every_field_carries_the_text_it_came_from():
    cards = scout.extract(scout.page_text(PAGE), url="https://example.edu/list")
    peking = next(card for card in cards if card["name_en"].startswith("Peking University"))
    assert peking["source_url"] == "https://example.edu/list"
    assert "HSK level 5" in peking["source_text"]
    assert peking["cost_per_year"] == "¥26,000"
    assert peking["hsk_required"] is True
    assert peking["programs_count"] == 45


def test_an_english_programme_and_a_deadline_are_picked_up():
    cards = scout.extract(scout.page_text(PAGE))
    nwpu = next(card for card in cards if card["name_en"].startswith("Northwestern"))
    assert nwpu["english_programs_available"] is True
    assert nwpu["cost_per_year"] == "¥18,000"
    assert nwpu["deadline"] == "2026-06-30"


def test_a_page_without_universities_yields_nothing():
    assert scout.extract(scout.page_text("<html><body><p>Hello world</p></body></html>")) == []


def test_the_chinese_name_is_kept_for_a_chinese_page():
    cards = scout.extract(scout.page_text(PAGE))
    zhejiang = next(card for card in cards if card["name_cn"])
    assert zhejiang["name_en"] == ""
    assert zhejiang["name_cn"] == "浙江大学"
    assert zhejiang["cost_per_year"] == "¥20,000"
    assert zhejiang["english_programs_available"] is True


def test_scripts_and_styles_never_reach_the_extractor():
    text = scout.page_text(PAGE)
    assert "var a = 1" not in text
    assert "color:red" not in text


# --------------------------------------------------- сравнение с каталогом


def test_a_university_already_in_the_catalogue_is_marked_known(catalog):
    index = scout.index_catalogue(catalog.all())
    known = catalog.all()[0]
    cards = scout.classify([{"name_en": known["name_en"].upper()}], index)
    assert cards[0]["state"] == "known"
    assert cards[0]["university_id"] == known["id"]


def test_a_stranger_is_marked_new(catalog):
    index = scout.index_catalogue(catalog.all())
    cards = scout.classify([{"name_en": "Totally Different University"}], index)
    assert cards[0]["state"] == "new"
    assert cards[0]["university_id"] is None


# ----------------------------------------------------------- обход целиком


def test_a_run_writes_candidates_and_never_touches_the_catalogue(tmp_path, catalog):
    before = catalog.total()
    result = scout.run(
        [{"id": "example", "url": "https://example.edu/list", "track": "china"}],
        catalogue=catalog,
        fetcher=fake_fetcher(),
        scout_dir=tmp_path,
    )
    assert result["counts"]["candidates"] == len(result["candidates"])
    assert (tmp_path / "candidates.json").exists()
    assert (tmp_path / "state.json").exists()
    saved = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))
    assert saved["counts"]["candidates"] == result["counts"]["candidates"]
    # Каталог, который видят студенты, не изменился: разведчик только приносит.
    assert catalog.total() == before == 334
    assert not list(tmp_path.glob("universities*"))


def test_the_second_run_notices_a_changed_price(tmp_path, catalog):
    source = [{"id": "example", "url": "https://example.edu/list", "track": "china"}]
    first = scout.run(source, catalogue=catalog, fetcher=fake_fetcher(), scout_dir=tmp_path)
    assert [event["event"] for event in first["events"]] == ["new"] * len(first["candidates"])

    cheaper = PAGE.replace("¥26,000", "¥21,000")
    second = scout.run(source, catalogue=catalog, fetcher=fake_fetcher(cheaper), scout_dir=tmp_path)
    changed = [event for event in second["events"] if event["event"] == "changed"]
    assert len(changed) == 1
    fields = changed[0]["fields"]
    assert fields["cost_per_year"] == {"was": "¥26,000", "now": "¥21,000"}

    log = (tmp_path / "changes.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert json.loads(log[-1])["event"] == "changed"


def test_a_vanished_university_is_logged_as_gone(tmp_path, catalog):
    source = [{"id": "example", "url": "https://example.edu/list", "track": "china"}]
    scout.run(source, catalogue=catalog, fetcher=fake_fetcher(), scout_dir=tmp_path)
    shrunk = PAGE.replace(
        "Northwestern Polytechnical University — Xi'an. Tuition RMB 18,000 per year. "
        "English-taught programs available. Deadline 2026-06-30.",
        "",
    )
    second = scout.run(source, catalogue=catalog, fetcher=fake_fetcher(shrunk), scout_dir=tmp_path)
    gone = [event for event in second["events"] if event["event"] == "gone"]
    assert [event["key"] for event in gone] == ["northwestern polytechnical university"]


def test_an_offline_run_reports_an_error_instead_of_inventing_universities(tmp_path, catalog, monkeypatch):
    monkeypatch.setenv("SCOUT_ONLINE", "0")
    result = scout.run(
        [{"id": "example", "url": "https://example.edu/list", "track": "china"}],
        catalogue=catalog,
        scout_dir=tmp_path,
    )
    assert result["candidates"] == []
    assert result["errors"] and "офлайн" in result["errors"][0]["error"]
    assert result["checked"][0]["ok"] is False


def test_a_dry_run_writes_nothing(tmp_path, catalog):
    scout.run(
        [{"id": "example", "url": "https://example.edu/list", "track": "china"}],
        catalogue=catalog,
        fetcher=fake_fetcher(),
        scout_dir=tmp_path,
        dry_run=True,
    )
    assert not (tmp_path / "candidates.json").exists()
    assert not (tmp_path / "state.json").exists()


def test_the_source_list_is_created_from_the_defaults(tmp_path):
    created = scout.load_sources(tmp_path / "sources.json")
    assert created and all(item.get("url") for item in created)
    # Файл — белый список: разведчик не дописывает туда адреса сам.
    saved = json.loads((tmp_path / "sources.json").read_text(encoding="utf-8"))
    assert len(saved["sources"]) == len(scout.DEFAULT_SOURCES)


def test_the_report_says_it_publishes_nothing(tmp_path, catalog):
    scout.run(
        [{"id": "example", "url": "https://example.edu/list", "track": "china"}],
        catalogue=catalog,
        fetcher=fake_fetcher(),
        scout_dir=tmp_path,
    )
    payload = scout.report(tmp_path)
    assert payload["publishes"] is False
    assert payload["counts"]["candidates"] > 0
    assert payload["changes"]


# --------------------------------------------------------------------- API


def test_the_scout_endpoint_is_read_only(tmp_path, catalog):
    scout.run(
        [{"id": "example", "url": "https://example.edu/list", "track": "china"}],
        catalogue=catalog,
        fetcher=fake_fetcher(),
        scout_dir=tmp_path,
    )
    store = adm.AdmissionStore(tmp_path / "admissions.json")
    app = FastAPI()
    app.include_router(admissions_router.create_router(store, catalog=catalog, scout_dir=tmp_path))
    client = TestClient(app)

    body = client.get("/api/admissions/scout").json()
    assert body["publishes"] is False
    assert body["catalog_total"] == 334
    assert body["counts"]["candidates"] > 0
    # Никакого POST: занести кандидата в каталог может только человек.
    assert client.post("/api/admissions/scout").status_code == 405


# ------------------------------------------------------- шум и каталог по умолчанию


def test_menu_headings_and_cut_names_are_not_universities():
    """Кнопки сайта и обрывки фраз — не вузы: лучше ноль, чем мусор в каталоге."""
    page = "\n".join(
        [
            "University",
            "University colleges",
            "Find the Best University for You",
            "China University of Science and",
            "University Levels",
            "Beijing Foreign Studies University",
        ]
    )
    found = [card["name_en"] for card in scout.extract(page, url="https://example.edu/")]
    assert found == ["Beijing Foreign Studies University"]


def test_the_scout_reads_the_real_catalogue_when_none_is_given(tmp_path, catalog):
    """Без явного каталога агент всё равно отличает «уже есть» от «нового»."""
    known = next(item["name_en"] for item in catalog.all() if item.get("name_en"))
    page = f"<div>{known}</div><div>¥26,000</div><div>HSK 5</div>"
    payload = scout.run(
        [{"id": "example", "url": "https://example.edu/list", "track": "china"}],
        fetcher=lambda url, **_: {"url": url, "status": 200, "text": page, "hash": "h", "error": ""},
        scout_dir=tmp_path,
    )
    card = payload["candidates"][0]
    assert card["state"] == "known"
    assert card["university_id"]
    assert payload["counts"]["new"] == 0


def test_a_footnote_is_not_part_of_the_name():
    """Сноска энциклопедии не должна делать знакомый вуз «новым»."""
    page = "Nanjing Medical University [ a ]\n¥26,000\nHSK 5"
    card = scout.extract(page)[0]
    assert card["name_en"] == "Nanjing Medical University"
    assert card["cost_per_year"] == "¥26,000"
