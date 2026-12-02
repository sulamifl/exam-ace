# ai_core/openmaic_export.py
"""
Производные артефакты урока OpenMAIC: один MP4 и один автономный HTML.

Монтаж: слайды + озвучка + клипы.

Плеер показывает урок в браузере; экспорт нужен там, где браузера нет — вуз
просит файл для LMS, преподаватель скачивает лекцию, студент смотрит офлайн.
Поэтому урок собирается в один MP4 тем же содержанием, что видит плеер:

1. слайд → PNG (Pillow): фон, заголовок, пункты, акцентная линия;
2. длительность сцены — длина её озвучки (`ffprobe`), иначе `default_duration`;
3. если в слайде есть сгенерированный клип (`mediaRef`), он накладывается
   в правом нижнем углу (`overlay`), повторяясь/обрезаясь по длительности;
4. сцены склеиваются `concat`, звук — AAC.

Границы:

* зависимости (Pillow, ffmpeg, шрифт) проверяются **до** работы: нет ffmpeg —
  `no-ffmpeg`, нет шрифта — `no-font`. «Экспорт не сделался молча» — худший
  исход, чем честный отказ;
* `run` и `render_png` инъектируются: тест проверяет команды и порядок без
  ffmpeg и без диска;
* экспорт не меняет манифест: это производный артефакт, а не новая версия
  урока.

Автономный HTML (`offline_html`) — второй артефакт и ответ на вопрос «урок на
телефоне без сети». Формат взят у официального экспорта OpenMAIC: байты
медиа встраиваются base64-блоками `#openmaic-media-N`, а ключи `audioRef` и
`mediaRef` остаются прежними. Один файл — и урок играет без сервера.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from typing import Any, Callable, List, Mapping, Optional, Sequence, Tuple

from app import openmaic_classroom as oc

logger = logging.getLogger("eduos.openmaic_export")

WIDTH = 1280
HEIGHT = 720
DEFAULT_DURATION = 4.0
FPS = 25
OVERLAY_W = 360
OVERLAY_H = 202
MARGIN = 40

REASON_NO_FFMPEG = "no-ffmpeg"
REASON_NO_PILLOW = "no-pillow"
REASON_NO_FONT = "no-font"
REASON_NO_SCENES = "no-scenes"
REASON_FFMPEG_FAILED = "ffmpeg-failed"

#: (returncode, stdout, stderr)
Run = Callable[[Sequence[str]], Tuple[int, bytes, bytes]]
#: (slide, out_png, font_path, width, height) -> None
RenderPng = Callable[[Mapping[str, Any], str, str, int, int], None]


def _default_run(command: Sequence[str]) -> Tuple[int, bytes, bytes]:
    proc = subprocess.run(list(command), capture_output=True, timeout=600)
    return proc.returncode, proc.stdout, proc.stderr


def find_ffmpeg() -> str:
    """Путь к ffmpeg: env → PATH → pip-пакет `imageio-ffmpeg` → пусто.

    Третий источник — важный: `pip install imageio-ffmpeg` приносит статический
    бинарь, и серверу больше не нужен системный пакет. Так ffmpeg становится
    зависимостью Python-окружения, а не «администратор должен поставить».
    """
    explicit = (os.getenv("FFMPEG_BIN") or "").strip()
    if explicit:
        return explicit if os.path.isfile(explicit) else ""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        bundled = str(imageio_ffmpeg.get_ffmpeg_exe() or "")
    except Exception:  # noqa: BLE001 — пакета нет или он сломан
        return ""
    return bundled if bundled and os.path.isfile(bundled) else ""


def find_ffprobe() -> str:
    """Путь к ffprobe: env → PATH → пусто. Не обязателен, см. `_duration`."""
    explicit = (os.getenv("FFPROBE_BIN") or "").strip()
    if explicit:
        return explicit if os.path.isfile(explicit) else ""
    return shutil.which("ffprobe") or ""


def find_font() -> str:
    """Шрифт с кириллицей. Без него экспорт отказал бы на половине текста."""
    explicit = (os.getenv("OPENMAIC_EXPORT_FONT") or "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit
    candidates = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
    )
    for path in candidates:
        if os.path.isfile(path):
            return path
    # Шрифт лежит рядом с плеером: так экспорт не зависит от системы.
    base = os.path.dirname(os.path.abspath(__file__))
    anchors = (base, os.path.dirname(base), os.path.dirname(os.path.dirname(base)),
               os.path.dirname(os.path.dirname(os.path.dirname(base))))
    for anchor in anchors:
        for sub in ("static/vendor/openmaic", "app/web/vendor/openmaic", "vendor/openmaic"):
            candidate = os.path.join(anchor, *sub.split("/"), "DejaVuSans.ttf")
            if os.path.isfile(candidate):
                return candidate
    return ""


def _slide_lines(slide: Mapping[str, Any]) -> Tuple[str, List[str]]:
    """Заголовок и пункты из canvas — тот же текст, что в плеере."""
    title = ""
    bullets: List[str] = []
    for element in (slide.get("elements") or ()):
        if not isinstance(element, Mapping) or element.get("type") != "text":
            continue
        text = oc._element_text(element.get("content"))  # noqa: SLF001 — общий разбор HTML
        if not text:
            continue
        if element.get("textType") == "title" and not title:
            title = text
        elif element.get("textType") != "title":
            bullets.extend(line.strip("• ").strip() for line in text.split("\n") if line.strip("• ").strip())
    return title, bullets


def _has_images(slide: Mapping[str, Any]) -> bool:
    return any(
        isinstance(element, Mapping) and element.get("type") == "image"
        for element in (slide.get("elements") or ())
    )


def _compose_images_ffmpeg(
    slide: Mapping[str, Any],
    out_png: str,
    media_dir: str,
    *,
    ffmpeg: str,
    run: Run,
    width: int = WIDTH,
    height: int = HEIGHT,
) -> int:
    """То же, что `compose_images`, но без Pillow: `overlay` в ffmpeg.

    Pillow — удобство, а не требование: ffmpeg уже нужен для монтажа, и его
    `overlay` умеет ровно то же (вписать картинку в рамку, сохранив пропорции).
    Каждая картинка — отдельный проход; результат становится входом следующего.
    """
    scale_x = width / float(oc.SLIDE_WIDTH)
    scale_y = height / float(oc.SLIDE_WIDTH * oc.SLIDE_RATIO)
    pasted = 0
    current = out_png
    for index, element in enumerate(slide.get("elements") or ()):
        if not isinstance(element, Mapping) or element.get("type") != "image":
            continue
        picture = _local_media(media_dir, element.get("src"))
        if not picture:
            continue
        left = int(float(element.get("left") or 0) * scale_x)
        top = int(float(element.get("top") or 0) * scale_y)
        box_w = max(1, int(float(element.get("width") or 0) * scale_x))
        box_h = max(1, int(float(element.get("height") or 0) * scale_y))
        target = f"{out_png}.overlay-{index}.png"
        command = [
            ffmpeg, "-y", "-i", current, "-i", picture,
            "-filter_complex",
            (f"[1:v]scale={box_w}:{box_h}:force_original_aspect_ratio=decrease[s];"
             f"[0:v][s]overlay={left}+({box_w}-w)/2:{top}+({box_h}-h)/2"),
            "-frames:v", "1", target,
        ]
        code, _out, err = run(command)
        if code != 0 or not os.path.isfile(target):
            logger.warning("экспорт: картинка %s не вклеена: %s", picture,
                           err.decode("utf-8", "replace")[:200])
            continue
        current = target
        pasted += 1
    if pasted and current != out_png:
        os.replace(current, out_png)
    return pasted


def _canvas_box() -> Tuple[float, float]:
    """Масштаб холста PPTist (1000×562.5) к кадру экспорта."""
    return WIDTH / float(oc.SLIDE_WIDTH), HEIGHT / float(
        oc.SLIDE_WIDTH * oc.SLIDE_RATIO)


def compose_images(slide: Mapping[str, Any], out_png: str, media_dir: str,
                   width: int = WIDTH, height: int = HEIGHT) -> int:
    """Наложить картинки слайда поверх готового PNG. Возвращает число вставок.

    Плеер рисует `{type:"image"}` из `src`; в фильме эти элементы раньше
    просто исчезали. Здесь они вклеиваются в тех же координатах, что на
    холсте: элемент задан в единицах PPTist (1000×562.5), кадр — 1280×720.
    Пропорции сохраняются, картинка вписывается в рамку, а не растягивается.
    """
    elements = [
        element for element in (slide.get("elements") or ())
        if isinstance(element, Mapping) and element.get("type") == "image"
    ]
    if not elements:
        return 0
    from PIL import Image  # type: ignore

    scale_x, scale_y = _canvas_box()
    base = Image.open(out_png).convert("RGB")
    pasted = 0
    for element in elements:
        path = _local_media(media_dir, element.get("src"))
        if not path:
            continue
        try:
            with Image.open(path) as source:
                picture = source.convert("RGB")
        except OSError as error:
            logger.warning("экспорт: картинка %s не прочитана: %s", path, error)
            continue
        left = int(float(element.get("left") or 0) * scale_x)
        top = int(float(element.get("top") or 0) * scale_y)
        box_w = max(1, int(float(element.get("width") or 0) * scale_x))
        box_h = max(1, int(float(element.get("height") or 0) * scale_y))
        ratio = min(box_w / picture.width, box_h / picture.height)
        size = (max(1, int(picture.width * ratio)), max(1, int(picture.height * ratio)))
        picture = picture.resize(size)
        base.paste(picture, (left + (box_w - size[0]) // 2,
                             top + (box_h - size[1]) // 2))
        pasted += 1
    if pasted:
        base.save(out_png, "PNG")
    return pasted


def render_slide_png(slide: Mapping[str, Any], out_png: str, font_path: str,
                     width: int = WIDTH, height: int = HEIGHT) -> None:
    """Слайд → PNG. Раскладка простая и предсказуемая: заголовок + пункты.

    Сложный PPTist-холст сюда не переносится: экспорт — это «читаемая версия»
    урока, а не пиксельная копия редактора. Зато одна и та же для всех сцен.
    """
    from PIL import Image, ImageDraw, ImageFont  # type: ignore

    title, bullets = _slide_lines(slide)
    image = Image.new("RGB", (width, height), "#ffffff")
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, width, 8], fill="#4F8EF7")

    title_font = ImageFont.truetype(font_path, 44)
    body_font = ImageFont.truetype(font_path, 26)
    top = 70
    if title:
        for line in _wrap(draw, title, title_font, width - 2 * MARGIN):
            draw.text((MARGIN, top), line, font=title_font, fill="#111827")
            top += 54
        top += 20
        draw.line([MARGIN, top, width - MARGIN, top], fill="#E5E7EB", width=2)
        top += 28
    for bullet in bullets:
        for index, line in enumerate(_wrap(draw, f"• {bullet}", body_font, width - 2 * MARGIN)):
            if top > height - 60:
                break
            draw.text((MARGIN, top), line, font=body_font, fill="#374151")
            top += 34
        else:
            top += 6
    image.save(out_png, "PNG")


def render_slide_png_ffmpeg(
    slide: Mapping[str, Any],
    out_png: str,
    font_path: str,
    *,
    ffmpeg: str,
    run: Run,
    work_dir: str = "",
    width: int = WIDTH,
    height: int = HEIGHT,
) -> None:
    """Слайд → PNG средствами ffmpeg (`drawtext`), без Pillow.

    Текст пишется в файлы (`textfile=`) — так не нужно экранировать двоеточия,
    кавычки и проценты в `drawtext`. Раскладка та же, что у Pillow-версии:
    акцентная линия, заголовок, пункты.
    """
    title, bullets = _slide_lines(slide)
    directory = work_dir or tempfile.mkdtemp(prefix="openmaic-slide-")
    os.makedirs(directory, exist_ok=True)
    filters = []
    title_file = os.path.join(directory, "title.txt")
    body_file = os.path.join(directory, "body.txt")
    if title:
        with open(title_file, "w", encoding="utf-8") as handle:
            handle.write(title)
        filters.append(
            f"drawtext=fontfile='{font_path}':textfile='{title_file}'"
            f":fontcolor=0x111827:fontsize=44:x=60:y=70"
        )
    body = "\n".join(f"• {item}" for item in bullets) or ""
    if body:
        with open(body_file, "w", encoding="utf-8") as handle:
            handle.write(body)
        filters.append(
            f"drawtext=fontfile='{font_path}':textfile='{body_file}'"
            f":fontcolor=0x374151:fontsize=26:line_spacing=8:x=60:y=190"
        )
    accent = f"drawbox=x=0:y=0:w={width}:h=8:color=0x4F8EF7:t=fill"
    chain = ",".join([accent] + filters)
    command = [
        ffmpeg, "-y", "-f", "lavfi", "-i", f"color=c=white:s={width}x{height}:d=1",
        "-vf", chain, "-frames:v", "1", out_png,
    ]
    code, _out, err = run(command)
    if code != 0 or not os.path.isfile(out_png):
        raise OSError(err.decode("utf-8", "replace")[:300] or "ffmpeg drawtext failed")


def _wrap(draw: Any, text: str, font: Any, max_width: int) -> List[str]:
    words = str(text).split()
    if not words:
        return []
    lines: List[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


_DURATION_RE = __import__("re").compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def _duration(path: str, run: Run, ffmpeg: str = "") -> Optional[float]:
    """Длительность дорожки; `None` — не удалось прочитать.

    Сначала `ffprobe` (точнее), затем сам `ffmpeg`: он печатает
    `Duration: 00:00:07.50` в stderr. Второй путь важен, потому что
    `imageio-ffmpeg` приносит только ffmpeg, без ffprobe.
    """
    if not path or not os.path.isfile(path):
        return None
    probe = find_ffprobe()
    if probe:
        code, out, _err = run([
            probe, "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", path,
        ])
        if code == 0:
            try:
                value = float(out.decode("utf-8", "replace").strip())
                if value > 0:
                    return value
            except (TypeError, ValueError):
                pass
    binary = ffmpeg or find_ffmpeg()
    if not binary:
        return None
    _code, _out, err = run([binary, "-hide_banner", "-i", path])
    match = _DURATION_RE.search(err.decode("utf-8", "replace"))
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    value = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return value if value > 0 else None


def _local_media(media_dir: str, src: str) -> str:
    """`src` таблицы медиа → локальный файл. Внешние URL не скачиваем."""
    name = os.path.basename(str(src or "").split("?")[0])
    path = os.path.join(media_dir, name)
    return path if os.path.isfile(path) else ""


def _scene_parts(manifest: Mapping[str, Any], scene: Mapping[str, Any],
                 media_dir: str) -> Tuple[str, str]:
    """Аудио и клип сцены из таблицы медиа (локальные файлы)."""
    media = oc.manifest_media(manifest)
    audio = ""
    for action in scene.get("actions") or ():
        if isinstance(action, Mapping) and action.get("type") == "speech":
            entry = media.get(str(action.get("audioRef") or "")) or {}
            audio = _local_media(media_dir, entry.get("src", ""))
            if audio:
                break
    clip = ""
    content = scene.get("content") or {}
    canvas = content.get("canvas") if isinstance(content, Mapping) else None
    for element in (canvas or {}).get("elements") or ():
        if isinstance(element, Mapping) and element.get("type") == "video":
            entry = media.get(str(element.get("mediaRef") or "")) or {}
            clip = _local_media(media_dir, entry.get("src", ""))
            if clip:
                break
    return audio, clip


def _scene_command(*, png: str, audio: str, clip: str, duration: float,
                   out_mp4: str, ffmpeg: str) -> List[str]:
    """Команда на одну сцену: картинка на всю длительность, клип поверх."""
    command = [ffmpeg, "-y", "-loop", "1", "-t", f"{duration:.3f}", "-i", png]
    if audio:
        command += ["-i", audio]
    if clip:
        command += ["-stream_loop", "-1", "-i", clip]
    if clip:
        # Клип поверх слайда; выход фильтра надо явно смапить, иначе ffmpeg
        # путает потоки и падает на «Unable to find a suitable output format».
        clip_input = 2 if audio else 1
        command += [
            "-filter_complex",
            f"[0:v][{clip_input}:v]overlay=W-w-{MARGIN}:H-h-{MARGIN}:shortest=0[v]",
            "-map", "[v]",
        ]
        if audio:
            command += ["-map", "1:a"]
    command += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS)]
    if audio:
        command += ["-c:a", "aac", "-b:a", "128k", "-shortest"]
    # Клип повторяется (`-stream_loop -1`), поэтому длительность задаётся
    # явно: без `-t` фильм с клипом не заканчивался бы никогда.
    command += ["-t", f"{duration:.3f}", out_mp4]
    return command


def export_lesson(
    manifest: Mapping[str, Any],
    *,
    media_dir: str,
    out_path: str,
    run: Optional[Run] = None,
    render_png: Optional[RenderPng] = None,
    ffmpeg: Optional[str] = None,
    font_path: Optional[str] = None,
    default_duration: float = DEFAULT_DURATION,
    work_dir: Optional[str] = None,
) -> dict:
    """Собрать урок в один MP4. Всегда значение, не исключение."""
    scenes = list(manifest.get("scenes") or ())
    if not scenes:
        return {"ok": False, "reason": REASON_NO_SCENES, "detail": "в уроке нет сцен"}
    binary = ffmpeg if ffmpeg is not None else find_ffmpeg()
    if not binary:
        return {"ok": False, "reason": REASON_NO_FFMPEG,
                "detail": "ffmpeg не найден (FFMPEG_BIN/PATH)"}
    font = font_path if (font_path and os.path.isfile(font_path)) else find_font()
    painter = render_png
    if painter is None:
        try:
            import PIL  # noqa: F401
        except ImportError:
            # Pillow нет — текст нарисует ffmpeg (`drawtext`); шрифт обязателен.
            painter = None
        else:
            painter = render_slide_png
        if painter is None and not font:
            return {"ok": False, "reason": REASON_NO_FONT,
                    "detail": "нет шрифта с кириллицей (OPENMAIC_EXPORT_FONT)"}
    runner = run or _default_run

    total = 0.0
    segments: List[str] = []
    directory = work_dir or tempfile.mkdtemp(prefix="openmaic-export-")
    os.makedirs(directory, exist_ok=True)
    for index, scene in enumerate(scenes):
        png = os.path.join(directory, f"scene-{index}.png")
        content = scene.get("content") or {}
        canvas = None
        if scene.get("type") == "slide" and isinstance(content.get("canvas"), Mapping):
            canvas = content["canvas"]
        if canvas is not None:
            try:
                if painter is None:
                    render_slide_png_ffmpeg(
                        canvas, png, font or "", ffmpeg=binary, run=runner,
                        work_dir=directory,
                    )
                else:
                    painter(canvas, png, font or "", WIDTH, HEIGHT)
            except OSError as error:
                return {"ok": False, "reason": REASON_FFMPEG_FAILED,
                        "detail": str(error)[:300], "scene_index": index}
            try:
                if compose_images(canvas, png, media_dir, WIDTH, HEIGHT):
                    logger.info("сцена %s: картинки вклеены в кадр", index)
            except ImportError:
                # Pillow нет — вклеиваем тем же ffmpeg, которым монтируем.
                if _has_images(canvas):
                    pasted = _compose_images_ffmpeg(
                        canvas, png, media_dir, ffmpeg=binary, run=runner,
                    )
                    logger.info("сцена %s: картинки вклеены ffmpeg (%s)", index, pasted)
            except OSError as error:
                logger.warning("сцена %s: картинки не вклеены: %s", index, error)
        else:
            placeholder = {"elements": [{
                "type": "text", "textType": "title",
                "content": f"<p>{scene.get('title') or ''}</p>",
            }]}
            try:
                if painter is None:
                    render_slide_png_ffmpeg(
                        placeholder, png, font or "", ffmpeg=binary, run=runner,
                        work_dir=directory,
                    )
                else:
                    painter(placeholder, png, font or "", WIDTH, HEIGHT)
            except OSError as error:
                return {"ok": False, "reason": REASON_FFMPEG_FAILED,
                        "detail": str(error)[:300], "scene_index": index}
        audio, clip = _scene_parts(manifest, scene, media_dir)
        length = _duration(audio, runner, binary) or float(default_duration)
        total += length
        out_mp4 = os.path.join(directory, f"scene-{index}.mp4")
        command = _scene_command(png=png, audio=audio, clip=clip, duration=length,
                                 out_mp4=out_mp4, ffmpeg=binary)
        code, _out, err = runner(command)
        if code != 0:
            return {"ok": False, "reason": REASON_FFMPEG_FAILED,
                    "detail": err.decode("utf-8", "replace")[:500],
                    "scene_index": index}
        segments.append(out_mp4)

    concat_file = os.path.join(directory, "scenes.txt")
    with open(concat_file, "w", encoding="utf-8") as handle:
        for segment in segments:
            handle.write(f"file '{segment}'\n")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    code, _out, err = runner([
        binary, "-y", "-f", "concat", "-safe", "0", "-i", concat_file,
        "-c", "copy", out_path,
    ])
    if code != 0:
        return {"ok": False, "reason": REASON_FFMPEG_FAILED,
                "detail": err.decode("utf-8", "replace")[:500]}
    logger.info("OpenMAIC export: %s сцен, %.1f с → %s", len(segments), total, out_path)
    return {"ok": True, "scenes": len(segments), "duration": round(total, 3),
            "path": out_path, "work_dir": directory}


def _inline_assets(page: str, asset_dir: str, asset_base: str) -> str:
    """Встроить плеер и KaTeX в страницу: `<link>`/`<script>` → `<style>`/`<script>`.

    Шрифты KaTeX лежат рядом (`fonts/`) и упоминаются в CSS как `url(fonts/…)`;
    без них формулы выглядят сломанными, поэтому их байты тоже становятся
    `data:`-URI. Файлы читаются один раз и кэшируются на время сборки.
    """
    import base64 as _b64
    import re as _re

    asset = (asset_base or "").rstrip("/")

    def read(name: str) -> str:
        path = os.path.join(asset_dir, name)
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8", "replace")

    katex = read("katex.min.css")
    font_dir = os.path.join(asset_dir, "fonts")

    def font_data(match: "_re.Match") -> str:
        name = match.group(1).split("?")[0]
        path = os.path.join(font_dir, name)
        if not os.path.isfile(path):
            return match.group(0)
        with open(path, "rb") as handle:
            encoded = _b64.b64encode(handle.read()).decode("ascii")
        mime = "font/woff2" if name.endswith(".woff2") else "font/woff"
        return f"url(data:{mime};base64,{encoded})"

    katex = _re.sub(r"url\((?:\./)?fonts/([^)]+)\)", font_data, katex)
    player_css = read("player.min.css")
    player_js = read("player.min.js")

    page = page.replace(
        f'<link rel="stylesheet" href="{asset}/katex.min.css">',
        f"<style>{katex}</style>",
    )
    page = page.replace(
        f'<link rel="stylesheet" href="{asset}/player.min.css">',
        f"<style>{player_css}</style>",
    )
    return page.replace(f'<script src="{asset}/player.min.js"></script>',
                        f"<script>{player_js}</script>")


def _read_media_blobs(media: Mapping[str, Mapping[str, str]],
                      media_dir: str) -> tuple:
    """Байты медиа из каталога урока: `({key: bytes}, [пропущенные ключи])`."""
    blobs: dict = {}
    missing: List[str] = []
    for key, entry in media.items():
        source = str(entry.get("src") or "")
        name = os.path.basename(source.split("?")[0])
        path = os.path.join(media_dir, name) if name else ""
        if not name or not os.path.isfile(path):
            missing.append(key)
            continue
        try:
            with open(path, "rb") as handle:
                blobs[key] = handle.read()
        except OSError as error:
            logger.warning("media: %s не прочитан: %s", path, error)
            missing.append(key)
    return blobs, missing


def lesson_page(
    manifest: Mapping[str, Any],
    *,
    media_dir: str,
    asset_base: str = "/static/vendor/openmaic",
    title: str = "",
    language: str = "",
    strings: Optional[Mapping[str, str]] = None,
    chrome: Optional[Mapping[str, str]] = None,
) -> dict:
    """Страница урока с **встроенным** медиа, но внешним плеером.

    Плеер OpenMAIC проверяет связанные файлы пробным `<img>` и на относительных
    `src` показывает «Связанные файлы недоступны», хотя картинка рисуется.
    Встраивание (`embedded` + `octet-stream`) убирает ложную тревогу и лишний
    запрос; плеер и KaTeX остаются кэшируемой статикой.

    `chrome` — шапка продукта над плеером. По умолчанию она есть: урок
    открывается из темы, и вернуться должно туда же. Экспорт и автономный
    файл шапку не заказывают — им некуда возвращаться.
    """
    if chrome is None:
        chrome = {
            "product": "CSCA Prep",
            "back_href": "/#practice",
            "back_label": "← К практике",
            "title": title or str((manifest.get("stage") or {}).get("name") or ""),
        }
    media = oc.manifest_media(manifest)
    blobs, missing = _read_media_blobs(media, media_dir)
    page = oc.classroom_html(
        manifest,
        title=title or str((manifest.get("stage") or {}).get("name") or ""),
        asset_base=asset_base,
        language=language or str((manifest.get("stage") or {}).get("language") or "ru"),
        strings=strings,
        media=media,
        media_blobs=blobs,
        inline_media=True,
        chrome=chrome,
    )
    return {"html": page, "bytes": len(page.encode("utf-8")),
            "embedded": sorted(blobs), "missing": missing}


def offline_html(
    manifest: Mapping[str, Any],
    *,
    media_dir: str,
    asset_base: str = "/static/vendor/openmaic",
    asset_dir: Optional[str] = None,
    title: str = "",
    language: str = "",
    strings: Optional[Mapping[str, str]] = None,
) -> dict:
    """Собрать **один** HTML со встроенными байтами медиа.

    Плеер ищет байты по ключу в таблице медиа; поэтому встраивание — это
    замена записи `src` на `embedded: "<element-id>"` плюс base64-блок. Ключи
    (`audioRef`/`mediaRef`) не трогаются: подмена их на `data:` URI ломает
    воспроизведение (проверено в экспорте полного OpenMAIC).

    Файлы ищутся по имени из `src` в `media_dir`; чего нет — попадает в
    `missing`, но страница всё равно собирается: урок без озвучки существует.
    """
    media = oc.manifest_media(manifest)
    blobs, missing = _read_media_blobs(media, media_dir)
    stage = manifest.get("stage") or {}
    page = oc.classroom_html(
        manifest,
        title=title or str(stage.get("name") or ""),
        asset_base=asset_base,
        language=language or str(stage.get("language") or "ru"),
        strings=strings,
        media=media,
        media_blobs=blobs,
        inline_media=True,
    )
    inlined = False
    if asset_dir and os.path.isdir(asset_dir):
        try:
            page = _inline_assets(page, asset_dir, asset_base)
            inlined = True
        except OSError as error:
            logger.warning("offline: статика не встроена: %s", error)
    logger.info("OpenMAIC offline: встроено %s из %s файлов, статика: %s",
                len(blobs), len(media), "в файле" if inlined else "внешняя")
    return {
        "ok": True,
        "html": page,
        "bytes": len(page.encode("utf-8")),
        "embedded": sorted(blobs),
        "missing": sorted(missing),
        "assets_inlined": inlined,
    }


__all__ = [
    "DEFAULT_DURATION",
    "REASON_FFMPEG_FAILED",
    "REASON_NO_FFMPEG",
    "REASON_NO_FONT",
    "REASON_NO_PILLOW",
    "REASON_NO_SCENES",
    "compose_images",
    "export_lesson",
    "find_ffmpeg",
    "find_ffprobe",
    "find_font",
    "lesson_page",
    "offline_html",
    "render_slide_png",
    "render_slide_png_ffmpeg",
]
