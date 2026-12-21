"""Образ обязан содержать всё, что хост импортирует в рантайме.

Дважды подряд одна и та же ошибка стоила живому сервису молчаливой деградации:
Dockerfile копировал только `csca_engine/`, `app/` и `content/`, поэтому
`tools/send_reminders.py` (планировщик писем) и пакет `factory/` (транспорт
тьютора) в образ не попадали. Импорт падал, исключение глотал `except`, и
`/api/reminders` навсегда оставался с `lastRunDay: null`, а `/api/tutor/config`
— с `model: false`, ровно как при отсутствующем ключе.

Тест собирает «образ» по строкам COPY из Dockerfile и проверяет импорты в нём,
а не на машине разработчика, где лежит весь репозиторий.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = ROOT / "Dockerfile"

#: Что заведомо тяжёлое и для проверки импортов не нужно.
SKIP_SOURCES = {"content/", "data/universities.json", "data/universities-west.json", "data/exams/"}


def declared_copies() -> dict[str, str]:
    """Пары «источник → место в образе» из всех строк COPY."""
    pairs: dict[str, str] = {}
    for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text.upper().startswith("COPY "):
            continue
        tokens = text.split()[1:]
        tokens = [token for token in tokens if not token.startswith("--")]
        if len(tokens) < 2:
            continue
        *sources, destination = tokens
        for source in sources:
            pairs[source] = destination
    return pairs


def build_image_tree(target: Path) -> None:
    """Скопировать в ``target`` ровно то, что копирует Dockerfile."""
    for source, destination in declared_copies().items():
        if source in SKIP_SOURCES:
            continue
        origin = ROOT / source
        if not origin.exists():
            pytest.fail(f"Dockerfile копирует несуществующий {source}")
        if origin.is_dir():
            # Каталог всегда кладут на то же место: `COPY factory/ ./factory/`.
            place = target / source.rstrip("/")
            shutil.copytree(
                origin, place, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "work")
            )
            continue
        # Файл с назначением-каталогом (`./tools/`) сохраняет своё имя.
        place = target / destination / origin.name if destination.endswith("/") else target / destination
        place.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, place)


def run_in_image(tree: Path, code: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=tree,
        capture_output=True,
        text=True,
        timeout=120,
        env={"PYTHONPATH": str(tree), "PATH": "/usr/bin:/bin"},
    )


def test_the_image_ships_the_tutor_transport(tmp_path):
    build_image_tree(tmp_path)
    result = run_in_image(
        tmp_path,
        "from factory.generate import LLMConfig, http_fetch;"
        "cfg = LLMConfig.from_env({'DEEPSEEK_API_KEY': 'x'});"
        "assert cfg.enabled, 'ключ из окружения не подхватился';"
        "assert callable(http_fetch(cfg))",
    )
    assert result.returncode == 0, result.stderr


def test_the_image_ships_the_reminder_runner(tmp_path):
    build_image_tree(tmp_path)
    assert (tmp_path / "tools" / "send_reminders.py").is_file()


SIDECAR_DOCKERFILE = ROOT / "Dockerfile.gop"
RENDER = ROOT / "render.yaml"


def test_the_sidecar_image_carries_the_pronunciation_package():
    """Сайдкар собирается своим образом: torch и веса в основной не влезают."""
    text = SIDECAR_DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY pronunciation/" in text
    assert "requirements-gop.txt" in text
    # ffmpeg превращает webm/ogg в 16 кГц wav, espeak-ng даёт фонемы.
    assert "ffmpeg" in text and "espeak-ng" in text


def test_the_blueprint_declares_the_sidecar_and_its_address():
    """Без адреса сайдкара на проде все критерии записи были бы выключены."""
    text = RENDER.read_text(encoding="utf-8")
    assert "dockerfilePath: ./Dockerfile.gop" in text
    assert "type: pserv" in text          # приватный сервис, наружу не выставлен
    assert "- key: PRONUNCIATION_URL" in text
    assert "fromService" in text          # адрес берётся у сервиса, а не руками


SPACE = ROOT / "deploy" / "huggingface"


def test_the_free_space_runs_on_the_gradio_sdk_not_on_our_image():
    """Docker SDK на Hugging Face платный, поэтому Space берётся на Gradio SDK.

    Своего образа у него нет вовсе: установку делают `packages.txt` и
    `requirements.txt`, а порт — 7860, единственный, который слушает
    Gradio-Space. Docker-образ (`Dockerfile.gop`) остаётся для Render.
    """
    card = (SPACE / "README.md").read_text(encoding="utf-8")
    assert card.startswith("---"), "карточка Space начинается с YAML-заголовка"
    assert "sdk: gradio" in card and "app_file: app.py" in card
    assert "sdk: docker" not in card, "Docker SDK на HF требует платного плана"

    packages = (SPACE / "packages.txt").read_text(encoding="utf-8").split()
    # ffmpeg превращает webm/ogg в 16 кГц wav, espeak-ng даёт фонемы.
    assert "ffmpeg" in packages and "espeak-ng" in packages

    requirements = (SPACE / "requirements.txt").read_text(encoding="utf-8")
    for line in ("torch>=2.2", "torchaudio>=2.2", "transformers>=4.40", "phonemizer>=3.3"):
        assert line in requirements, f"в requirements.txt Space нет {line}"
    # torch — CPU: GPU на бесплатном Space нет, CUDA-колесо в разы тяжелее.
    assert "download.pytorch.org/whl/cpu" in requirements

    entry = (SPACE / "app.py").read_text(encoding="utf-8")
    # 7860 — единственный порт, который слушает Gradio-Space.
    assert "7860" in entry and 'os.getenv("PORT")' in entry
    assert 'os.getenv("GRADIO_SERVER_PORT")' in entry
    # Считает тот же код, что и сайдкар: своей арифметики у Space нет.
    assert "service.handle_score" in entry and "service.handle_transcribe" in entry
    assert "service.token_ok" in entry
    # Единственное бесплатное железо для Gradio Space — ZeroGPU, и его рантайм
    # на старте требует хотя бы одну функцию с @spaces.GPU, иначе Space падает с
    # «No @spaces.GPU function detected during startup». GPU сервису не нужен,
    # поэтому декоратор стоит на пустышке, которую никто не вызывает: квота
    # ZeroGPU тратится только на настоящие вызовы. Импорт — под try, чтобы
    # локальный запуск и Dockerfile.gop жили без пакета `spaces`.
    assert "@spaces.GPU" in entry and "import spaces" in entry
    assert "def zero_gpu_keepalive" in entry, "заглушка должна быть, но не вызываться"
    assert "except ImportError" in entry
    # Space выставляет GRADIO_SSR_MODE=True, и gradio 6 поднимает перед
    # приложением Node-прокси, который занимает 7860 раньше нас: было
    # «[Errno 98] address already in use» и Space падал на старте.
    assert 'path="/ui", ssr_mode=False' in entry
    assert "except TypeError" in entry, "старый gradio без ssr_mode не должен падать"
    # В карточке честно: бесплатен только ZeroGPU, cpu-basic для Gradio — PRO.
    assert "ZeroGPU" in card and "Settings → Hardware" in card and "cpu-basic" in card

    # Заливка в Space — скриптом: он же не теряет sdk_version из карточки Space.
    script = (SPACE / "push_space.sh").read_text(encoding="utf-8")
    assert 'cp -R "$ROOT/pronunciation" "$WORK/"' in script
    assert "sdk_version" in script and "git push" in script
    assert "push_space.sh" in card


def test_the_counselor_imports_without_the_repository(tmp_path):
    build_image_tree(tmp_path)
    result = run_in_image(
        tmp_path,
        "from app.issut import counselor;"
        "assert counselor.settings()['configured'] is False",
    )
    assert result.returncode == 0, result.stderr
