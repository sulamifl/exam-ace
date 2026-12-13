#!/usr/bin/env python3
"""Офлайн-пакет ревью: один HTML-файл, который можно отправить человеку.

Зачем отдельный пакет. 97 items должен оценить человек, который находится
в другом месте и не имеет доступа к репозиторию. Дать ему репозиторий — это
просить поставить Python, создать venv и разобраться с CLI. Дать `queue.md` —
это 147 КБ текста, где оценки вписываются в 194 команды руками. Пакет решает
обе задачи: страница открывается двойным щелчком, ничего не устанавливает
и не ходит в сеть, а в конце сама собирает файл с оценками, который принимает
`python -m factory review --from-file`.

Пакет не второй источник правды: он читает `queue.json` и ничего в нём
не меняет. Оценки возвращаются файлом, а очередь обновляет CLI.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory import review as review_stage  # noqa: E402


def pack_items(queue: Mapping[str, Any], status: str = "machine_ok") -> List[Dict[str, Any]]:
    """Карточки для ревьюера: всё, что нужно, чтобы поставить оценку.

    Берём ровно то, что печатает `review --list`, но структурой: у item без
    тела в очереди нет вопроса, и ревьюеру нечего оценивать — такую карточку
    лучше не показывать, чем показать пустую (её видно в сводке пакета).
    """
    rows: List[Dict[str, Any]] = []
    for entry in review_stage.awaiting(queue, status):
        body = entry.get("item")
        if not isinstance(body, Mapping) or not body:
            continue
        rows.append({
            "id": str(entry.get("id") or ""),
            "skill": str(entry.get("skill") or ""),
            "topic": str(body.get("topic") or ""),
            "subtopic": str(body.get("subtopic") or ""),
            "difficulty": str(body.get("difficulty") or ""),
            "estimatedTime": body.get("estimatedTime") or 0,
            "question": str(body.get("question") or entry.get("question") or ""),
            "options": [str(option) for option in (body.get("options") or ())],
            "correctAnswer": str(body.get("correctAnswer") or ""),
            "optionRationales": {
                str(key): str(value) for key, value in (body.get("optionRationales") or {}).items()
            },
            "steps": [str(step) for step in (body.get("steps") or ())],
            "explanation": str(body.get("explanation") or ""),
            "commonMistake": str(body.get("commonMistake") or ""),
            "mistakeType": str(body.get("mistakeType") or ""),
        })
    return rows


#: Сущности собираются из кодов: литеральные `&` в исходнике слишком легко
#: перепутать с самим символом при правке файла.
_AMP = chr(38) + "amp;"
_LT = chr(38) + "lt;"
_GT = chr(38) + "gt;"
_QUOT = chr(38) + "quot;"

_ESCAPES = {ord("&"): _AMP, ord("<"): _LT, ord(">"): _GT, ord('"'): _QUOT}


def _escape(value: Any) -> str:
    return str(value or "").translate(_ESCAPES)


def _card_html(index: int, row: Mapping[str, Any]) -> List[str]:
    """Одна карточка: вопрос целиком плюс пять оценок.

    Ответ помечен, а не спрятан: ревьюер проверяет именно ключ, и «угадать,
    что имел в виду автор» — не та работа, за которую он отвечает.
    """
    correct = str(row.get("correctAnswer") or "")
    rationales = row.get("optionRationales") or {}
    meta = " · ".join(
        part for part in (
            str(row.get("topic") or ""),
            str(row.get("subtopic") or ""),
            str(row.get("difficulty") or ""),
            f"{row.get('estimatedTime')} с" if row.get("estimatedTime") else "",
        ) if part
    )
    lines = [
        f'<section class="card" data-id="{_escape(row.get("id"))}">',
        f'  <div class="card-head"><span class="num">{index}</span>'
        f'<code>{_escape(row.get("id"))}</code>'
        f'<span class="skill">{_escape(row.get("skill") or "—")}</span></div>',
    ]
    if meta:
        lines.append(f'  <div class="meta">{_escape(meta)}</div>')
    lines.append(f'  <p class="q">{_escape(row.get("question"))}</p>')

    options = row.get("options") or []
    if options:
        lines.append('  <ol class="opts">')
        for letter, option in zip("ABCDE", options):
            right = str(option) == correct
            cls = "opt right" if right else "opt"
            mark = '<span class="key">верный ответ</span>' if right else ""
            lines.append(f'    <li class="{cls}"><b>{letter})</b> {_escape(option)} {mark}</li>')
            note = rationales.get(str(option))
            if note:
                lines.append(f'    <div class="why"><b>{letter}:</b> {_escape(note)}</div>')
        lines.append("  </ol>")
    else:
        lines.append(f'  <p class="q">ответ: {_escape(correct or "—")}</p>')

    if row.get("steps"):
        lines.append('  <div class="note-line"><b>Шаги:</b> '
                     + _escape(" / ".join(row["steps"])) + "</div>")
    if row.get("explanation"):
        lines.append(f'  <div class="note-line"><b>Объяснение:</b> {_escape(row["explanation"])}</div>')
    if row.get("commonMistake"):
        kind = f' (<code>{_escape(row["mistakeType"])}</code>)' if row.get("mistakeType") else ""
        lines.append(f'  <div class="note-line"><b>Типичная ошибка:</b> {_escape(row["commonMistake"])}{kind}</div>')

    lines.append('  <table class="scores">')
    for code, label in review_stage.CRITERIA:
        cells = "".join(
            f'<td><label><input type="radio" name="s-{_escape(row.get("id"))}-{code}" '
            f'data-code="{code}" value="{value}"><span>{value}</span></label></td>'
            for value in range(review_stage.MAX_PER_CRITERION + 1)
        )
        lines.append(f'    <tr><th title="{_escape(label)}">{code}</th>{cells}<td class="hint">{_escape(label)}</td></tr>')
    lines.append("  </table>")
    lines.append('  <textarea class="note" rows="2" placeholder="замечание (необязательно)"></textarea>')
    lines.append("</section>")
    return lines


_CSS = """
:root { --ink:#14181f; --muted:#5b6572; --line:#dfe4ea; --ok:#0f7b3f; --okbg:#eaf6ee; --accent:#1a4fa0; }
* { box-sizing:border-box; }
body { margin:0; font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif; color:var(--ink); background:#f6f7f9; }
header.top { position:sticky; top:0; z-index:5; background:#fff; border-bottom:1px solid var(--line); padding:14px 22px; }
header.top h1 { margin:0 0 6px; font-size:19px; }
header.top .sub { color:var(--muted); font-size:13px; }
.toolbar { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-top:10px; }
.toolbar input[type=text] { padding:7px 9px; border:1px solid var(--line); border-radius:6px; min-width:220px; font:inherit; }
.toolbar button { padding:8px 13px; border:1px solid var(--accent); background:var(--accent); color:#fff; border-radius:6px; font:inherit; cursor:pointer; }
.toolbar button.ghost { background:#fff; color:var(--accent); }
#progress { font-weight:600; }
#warn { display:none; margin-top:8px; padding:8px 10px; background:#fff5e5; border:1px solid #f0c36d; border-radius:6px; font-size:13px; }
main { max-width:960px; margin:0 auto; padding:18px 22px 80px; }
.intro { background:#fff; border:1px solid var(--line); border-radius:10px; padding:16px 18px; margin-bottom:16px; }
.intro h2 { margin:0 0 8px; font-size:16px; }
.intro ul { margin:6px 0 0; padding-left:20px; }
.intro code { background:#f1f3f6; padding:1px 5px; border-radius:4px; }
.card { background:#fff; border:1px solid var(--line); border-radius:10px; padding:16px 18px; margin-bottom:14px; }
.card.done { border-color:var(--ok); box-shadow:0 0 0 2px var(--okbg); }
.card-head { display:flex; gap:10px; align-items:center; font-size:13px; color:var(--muted); }
.card-head .num { font-weight:700; color:var(--ink); }
.card-head code { background:#f1f3f6; padding:1px 6px; border-radius:4px; color:var(--ink); }
.card-head .skill { margin-left:auto; }
.meta { color:var(--muted); font-size:13px; margin:6px 0 2px; }
.q { font-size:16px; font-weight:600; margin:8px 0 10px; }
.opts { margin:0 0 10px; padding-left:0; list-style:none; }
.opts .opt { padding:5px 8px; border-radius:6px; }
.opts .right { background:var(--okbg); }
.opts .key { color:var(--ok); font-size:12px; font-weight:700; margin-left:6px; }
.why { color:var(--muted); font-size:13px; padding:2px 8px 6px; }
.note-line { font-size:13.5px; margin:4px 0; }
.scores { width:100%; border-collapse:collapse; margin-top:12px; }
.scores th { text-align:left; font-weight:600; font-size:13px; width:110px; padding:3px 0; }
.scores td { padding:3px 4px; }
.scores td.hint { color:var(--muted); font-size:12.5px; padding-left:12px; }
.scores label { display:inline-flex; align-items:center; gap:4px; cursor:pointer; padding:3px 9px; border:1px solid var(--line); border-radius:6px; }
.scores input:checked + span { font-weight:700; }
.scores label:has(input:checked) { border-color:var(--accent); background:#eef3fb; }
textarea.note { width:100%; margin-top:10px; padding:8px; border:1px solid var(--line); border-radius:6px; font:inherit; resize:vertical; }
#out { width:100%; height:180px; font:12px/1.4 ui-monospace,Menlo,monospace; }
@media print {
  header.top, .toolbar, #out { display:none; }
  body { background:#fff; }
  main { max-width:none; padding:0; }
  .card { break-inside:avoid; page-break-inside:avoid; border-color:#bbb; }
}
"""

_JS = """
(function () {
  var KEY = 'csca-review-pack-v1';
  var MAX = CRITERIA.length;
  var CARDS = Array.prototype.slice.call(document.querySelectorAll('.card'));
  var state = {};
  var storageOk = true;
  try { state = JSON.parse(localStorage.getItem(KEY) || '{}') || {}; }
  catch (e) { storageOk = false; }
  if (!storageOk) { document.getElementById('warn').style.display = 'block'; }

  function persist() {
    if (!storageOk) { return; }
    try { localStorage.setItem(KEY, JSON.stringify(state)); }
    catch (e) { storageOk = false; document.getElementById('warn').style.display = 'block'; }
  }

  function rowState(card) {
    var id = card.getAttribute('data-id');
    var entry = state[id] || { scores: {}, note: '' };
    entry.scores = entry.scores || {};
    entry.note = entry.note || '';
    state[id] = entry;
    return entry;
  }

  function restore() {
    CARDS.forEach(function (card) {
      var entry = rowState(card);
      card.querySelectorAll('input[type=radio]').forEach(function (input) {
        if (entry.scores[input.getAttribute('data-code')] === Number(input.value)) {
          input.checked = true;
        }
      });
      var note = card.querySelector('textarea.note');
      if (note && entry.note) { note.value = entry.note; }
    });
    refresh();
  }

  function collect() {
    var items = [];
    var partial = 0;
    CARDS.forEach(function (card) {
      var id = card.getAttribute('data-id');
      var entry = rowState(card);
      var filled = 0;
      entry.scores = {};
      card.querySelectorAll('input[type=radio]:checked').forEach(function (input) {
        entry.scores[input.getAttribute('data-code')] = Number(input.value);
        filled += 1;
      });
      if (filled === MAX) {
        items.push({ id: id, scores: entry.scores, note: entry.note || '' });
      } else if (filled > 0) {
        partial += 1;
      }
    });
    return { items: items, partial: partial };
  }

  function refresh() {
    var result = collect();
    CARDS.forEach(function (card) {
      var entry = rowState(card);
      var full = Object.keys(entry.scores).length === MAX;
      card.classList.toggle('done', full);
    });
    document.getElementById('progress').textContent =
      'оценено ' + result.items.length + ' из ' + CARDS.length +
      (result.partial ? ' · недозаполнено ' + result.partial : '');
    return result;
  }

  CARDS.forEach(function (card) {
    card.querySelectorAll('input[type=radio]').forEach(function (input) {
      input.addEventListener('change', function () {
        var entry = rowState(card);
        entry.scores[input.getAttribute('data-code')] = Number(input.value);
        persist();
        refresh();
      });
    });
    var note = card.querySelector('textarea.note');
    if (note) {
      note.addEventListener('input', function () {
        rowState(card).note = note.value;
        persist();
      });
    }
  });

  function payload() {
    var reviewer = (document.getElementById('who').value || '').trim();
    var result = refresh();
    return { reviewer: reviewer, items: result.items, partial: result.partial };
  }

  window.downloadScores = function () {
    var data = payload();
    if (!data.reviewer) { alert('Напишите своё имя в поле «кто ревьюит» — оценки подписываются.'); return; }
    if (!data.items.length) { alert('Пока ни одна карточка не оценена полностью по пяти критериям.'); return; }
    if (data.partial) {
      if (!confirm('Недозаполненных карточек: ' + data.partial + '. Они не попадут в файл. Продолжить?')) { return; }
    }
    var name = 'review-' + data.reviewer.toLowerCase().replace(/[^a-z0-9а-яё]+/gi, '-') + '.json';
    var blob = new Blob([JSON.stringify({ reviewer: data.reviewer, items: data.items }, null, 2)],
                        { type: 'application/json' });
    var link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = name;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  window.showScores = function () {
    var data = payload();
    var text = JSON.stringify({ reviewer: data.reviewer, items: data.items }, null, 2);
    var out = document.getElementById('out');
    out.value = text;
    out.style.display = 'block';
    out.select();
    try { document.execCommand('copy'); } catch (e) { /* старый браузер — копируем вручную */ }
  };

  restore();
})();
"""


def render_pack(
    queue: Mapping[str, Any],
    *,
    status: str = "machine_ok",
    source: str = "",
) -> str:
    """Собрать страницу целиком: без внешних файлов, шрифтов и запросов."""
    rows = pack_items(queue, status)
    info = review_stage.summary(queue)
    data = json.dumps(rows, ensure_ascii=False).replace("</", "<\\/")
    lines: List[str] = [
        "<!DOCTYPE html>",
        '<html lang="ru">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Ревью контента CSCA Prep · {len(rows)} вопросов</title>",
        f"<style>{_CSS}</style>",
        "</head>",
        "<body>",
        '<header class="top">',
        f"<h1>Ревью контента CSCA Prep · {len(rows)} вопросов</h1>",
        '<div class="sub">Пять критериев по 0–2. Для публикации нужны два независимых '
        f"ревьюера, у каждого не меньше {review_stage.PASS_SCORE}/{review_stage.MAX_TOTAL}. "
        "Оценки сохраняются в этом браузере, в сеть ничего не уходит.</div>",
        '<div class="toolbar">',
        '<input id="who" type="text" placeholder="кто ревьюит (имя)">',
        '<span id="progress">оценено 0 из ' + str(len(rows)) + "</span>",
        '<button onclick="downloadScores()">Скачать файл с оценками</button>',
        '<button class="ghost" onclick="showScores()">Показать JSON для копирования</button>',
        '<button class="ghost" onclick="window.print()">Печать / PDF</button>',
        "</div>",
        '<div id="warn">Этот браузер не даёт сохранять прогресс между открытиями '
        "(localStorage закрыт для локальных файлов). Оценки не потеряются, пока вкладка "
        "открыта — но не закрывайте её до выгрузки файла.</div>",
        "</header>",
        "<main>",
        '<div class="intro">',
        "<h2>Как оценивать</h2>",
        "<ul>",
    ]
    for code, label in review_stage.CRITERIA:
        lines.append(f"<li><code>{code}</code> — {_escape(label)}</li>")
    lines += [
        "</ul>",
        "<p>0 — брак: публиковать нельзя. 1 — поправимо: вопрос хорош, но текст или "
        "дистрактор надо переписать. 2 — чисто. Если ставите 0 или 1, напишите "
        "в замечании, что именно не так: по замечанию item перегенерируется, "
        "а по одной цифре — нет.</p>",
        "<p>Верный ответ помечен зелёным: проверяйте именно его. "
        "В конце нажмите «Скачать файл с оценками» и пришлите файл обратно.</p>",
    ]
    if source:
        lines.append(f'<p class="meta">Источник: <code>{_escape(source)}</code> · '
                     f"в очереди {info['items']} items</p>")
    lines += ["</div>"]
    for index, row in enumerate(rows, start=1):
        lines += _card_html(index, row)
    lines += [
        "<h2>Готово</h2>",
        "<p>Нажмите «Скачать файл с оценками» и пришлите полученный JSON. "
        "Оценки подписываются именем из поля вверху.</p>",
        '<textarea id="out" style="display:none" spellcheck="false"></textarea>',
        "</main>",
        "<script>",
        f"var ITEMS = {data};",
        "var CRITERIA = " + json.dumps([code for code, _ in review_stage.CRITERIA]) + ";",
        _JS,
        "</script>",
        "</body>",
        "</html>",
    ]
    return "\n".join(lines) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Собрать офлайн-пакет ревью: один HTML для человека в другом месте",
    )
    parser.add_argument("--work-dir", default=str(review_stage.WORK_DIR), help="где лежит очередь")
    parser.add_argument("--status", default="machine_ok", help="какие items включать")
    parser.add_argument(
        "--out",
        default="",
        help="куда записать (по умолчанию factory/work/review/pack.html)",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parser().parse_args(argv)
    queue = review_stage.load(Path(args.work_dir))
    html = render_pack(queue, status=str(args.status), source=str(review_stage.queue_path(args.work_dir)))
    target = Path(args.out) if args.out else Path(args.work_dir) / "review" / "pack.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    rows = len(pack_items(queue, str(args.status)))
    print(f"пакет: {target} · {rows} карточек · {len(html.encode()) // 1024} КБ")
    print("передайте файл ревьюеру; назад он пришлёт JSON, его принимает:")
    print("  python -m factory review --from-file <файл>.json --reviewer <кто>")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI
    raise SystemExit(main())
