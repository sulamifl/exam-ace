"""Экран экзаменов и прокси произношения — проверка по тексту, без fastapi.

Тесты читают модули как текст: в этом окружении нет fastapi, а поведение
страницы и честность кодов ошибок проверить нужно. Полноценные запросы к
эндпоинтам живут в `tests/test_exams_api.py` (нужны установленные зависимости).
"""
import re
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


class TestExamsPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = (_ROOT / "app" / "exams_page.py").read_text(encoding="utf-8")

    def test_page_asks_real_endpoints(self):
        self.assertIn('api("/api/exams")', self.page)
        self.assertIn('"/api/exams/" + state.exam + "/" + state.section + "/grade"', self.page)

    def test_listening_is_not_silent(self):
        # Текст читает браузер, и рядом честная подпись, что это не запись носителя.
        self.assertIn("speechSynthesis", self.page)
        self.assertIn("не замена записи носителя", self.page)

    def test_recording_button_posts_audio(self):
        self.assertIn('id="record"', self.page)
        self.assertIn("MediaRecorder", self.page)
        self.assertIn('"/api/pronunciation/score?text="', self.page)
        self.assertIn('"Content-Type": "application/octet-stream"', self.page)

    def test_speaking_without_keys_says_so(self):
        self.assertIn("балл ставит рубрика", self.page)

    def test_honest_failure_text(self):
        # The status line used to instruct the student to "задайте PRONUNCIATION_URL и
        # запустите python -m pronunciation.service" — a developer note on a public page.
        self.assertIn("Проверка произношения сейчас выключена", self.page)
        self.assertNotIn("PRONUNCIATION_URL", self.page)
        self.assertIn("Микрофон недоступен", self.page)

    def test_rubric_card_counts_score_in_code(self):
        self.assertIn('id="rubric-kind"', self.page)
        self.assertIn('"/rubric"', self.page)
        self.assertIn("итоговый балл посчитает код", self.page)

    def test_progress_card_and_pdf_link(self):
        self.assertIn('id="subject"', self.page)
        self.assertIn('"/api/progress?subject="', self.page)
        self.assertIn('"/api/progress/attempt"', self.page)
        self.assertIn('"/api/progress/report?subject="', self.page)

    def test_grading_records_progress(self):
        # Проверка набора обязана попадать в историю, иначе XP не растёт.
        self.assertIn("recordProgress(graded)", self.page)

    def test_section_change_reloads_sets(self):
        # Раздел менялся без перечитывания наборов: список оставался от прошлого
        # раздела, и «Открыть набор» уходил за id, которого там нет.
        self.assertIn('el("section").addEventListener("change"', self.page)
        self.assertIn("state.set = null;", self.page)

    def test_page_is_bilingual(self):
        # Русский остаётся текстом разметки, английский подставляется по `?lang=en`:
        # без этого переключатель EN в оболочке открывал русский экран.
        self.assertIn('get("lang")', self.page)
        self.assertIn("function t(ru, en)", self.page)
        self.assertIn('"Open the set"', self.page)
        self.assertIn('"Проверка произношения сейчас выключена', self.page)
        self.assertIn("open the HSKK screen", self.page)


class TestShellSpeaksToBothPages(unittest.TestCase):
    """Отдельные экраны открываются на языке оболочки, а не всегда по-русски."""

    @classmethod
    def setUpClass(cls):
        cls.shell = (_ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")

    def test_exams_page_gets_the_shell_language(self):
        self.assertIn("'/api/exams/page' + (state.lang === 'ru' ? '' : '?lang=en')", self.shell)
        self.assertIn('href="/api/exams/page${isRu ? \'\' : \'?lang=en\'}"', self.shell)

    def test_hskk_page_gets_the_shell_language(self):
        self.assertIn('href="/api/hskk/speaking/page${isRu ? \'\' : \'?lang=en\'}"', self.shell)


class TestPronunciationRouter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (_ROOT / "app" / "pronunciation_router.py").read_text(encoding="utf-8")

    def test_env_driven(self):
        self.assertIn("PRONUNCIATION_URL", self.source)
        self.assertIn("PRONUNCIATION_TIMEOUT_MS", self.source)

    def test_status_is_200_when_unconfigured(self):
        # Экономика отчёта: экран должен уметь отличить «нет сервиса» от «плохо».
        self.assertIn('"configured": False', self.source)
        self.assertIn("not_configured", self.source)

    def test_size_limit_matches_service(self):
        self.assertIn("MAX_BODY = 25 * 1024 * 1024", self.source)

    def test_backends_whitelisted(self):
        self.assertIn('BACKENDS = ("espeak", "mms")', self.source)
        self.assertIn("if wanted in BACKENDS else DEFAULT_BACKEND", self.source)

    def test_upstream_errors_are_named(self):
        for code in ("upstream_timeout", "upstream_unreachable", "upstream_bad_response"):
            self.assertIn(code, self.source)


class TestPortPreserved(unittest.TestCase):
    """Пакет перенесён из leadai целиком: GOP-математика не переписана руками."""

    def test_package_files_present(self):
        for name in ("__init__.py", "gop.py", "aligners.py", "service.py", "test_gop.py"):
            self.assertTrue((_ROOT / "pronunciation" / name).exists(), name)

    def test_gop_exports_score_segments(self):
        source = (_ROOT / "pronunciation" / "gop.py").read_text(encoding="utf-8")
        self.assertIn("def score_segments", source)

    def test_service_has_http_entrypoint(self):
        source = (_ROOT / "pronunciation" / "service.py").read_text(encoding="utf-8")
        self.assertIn("class Handler(BaseHTTPRequestHandler)", source)
        self.assertIn("def handle_score", source)
        self.assertRegex(source, re.compile(r"def main\(\)"))


if __name__ == "__main__":
    unittest.main()
