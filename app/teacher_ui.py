# ai_core/teacher_ui.py
"""
Страница «ИИ-учитель» без терминала: создать урок, озвучить, скачать офлайн,
разобрать задачу по фото.

Почему отдельный модуль, а не шаблон в роутере. Разметка и сценарий одинаковы
для всех продуктов, различаются только адреса API. Поэтому `page_html()`
принимает шаблоны URL, а продукт подставляет свои — так копия страницы не
расходится с копией контракта.

Страница ничего не хранит и не знает про модели: все действия — вызовы уже
существующих дверей (`…/lessons`, `…/voice`, `…/offline`, `…/export`,
`/ai/photo-solve`). Авторизация — обычная сессия продукта (cookie).
"""
from __future__ import annotations

import html
from typing import Mapping, Optional

#: Шаблоны адресов. `{id}` подставляется в браузере.
DEFAULT_ENDPOINTS: Mapping[str, str] = {
    "topics": "/api/openmaic",
    "create": "/openmaic/lessons",
    "page": "/openmaic/lessons/{id}",
    "voice": "/openmaic/lessons/{id}/voice",
    "offline": "/openmaic/lessons/{id}/offline",
    "export": "/openmaic/lessons/{id}/export",
    "photo": "/ai/photo-solve",
}

_STRINGS = {
    "ru": {
        "title": "ИИ-учитель",
        "lead": "Урок по теме — по шагам, с голосом и офлайн-файлом. "
                "Задача по фото — разбор с формулами и наводящими вопросами.",
        "lesson": "Урок по теме",
        "topic": "Тема из банка программы",
        "topics_hint": "Урок собирается из готовых материалов программы. "
                       "Начните вводить тему — подскажем, что есть в банке.",
        "topics_ready": "Тем в банке: {count}",
        "topic_missing": "В банке программы нет темы «{topic}». Доступно: {topics}",
        "create": "Собрать урок",
        "voice": "Озвучить",
        "room": "Открыть комнату",
        "live_class": "Класс OpenMAIC",
        "admissions": "Приём в вузы",
        "offline": "Скачать офлайн",
        "export": "Собрать MP4",
        "photo": "Задача по фото",
        "upload": "Фото условия",
        "solve": "Разобрать",
        "steps": "Шаги",
        "answer": "Ответ",
        "hint": "Подсказка",
        "recognized": "Распознанное условие",
        "empty": "Сначала введите тему или выберите фото.",
        "working": "Работаю…",
        "no_ai": "ИИ недоступен: проверьте ключ и DEEPSEEK_ENABLED.",
    },
    "en": {
        "title": "AI teacher",
        "lead": "A lesson by topic — step by step, with voice and an offline file. "
                "A photo of a problem — steps, formulas and guiding questions.",
        "lesson": "Lesson by topic",
        "topic": "Topic from the product's content bank",
        "topics_hint": "A lesson is assembled from the product's own materials. "
                       "Start typing to see which topics exist.",
        "topics_ready": "Topics in the bank: {count}",
        "topic_missing": "The product has no content for “{topic}”. Available: {topics}",
        "create": "Build lesson",
        "voice": "Narrate",
        "room": "Open room",
        "live_class": "OpenMAIC class",
        "admissions": "Admissions",
        "offline": "Download offline",
        "export": "Build MP4",
        "photo": "Problem photo",
        "upload": "Photo of the problem",
        "solve": "Explain",
        "steps": "Steps",
        "answer": "Answer",
        "hint": "Hint",
        "recognized": "Recognized problem",
        "empty": "Enter a topic or choose a photo first.",
        "working": "Working…",
        "no_ai": "AI is unavailable: check the key and DEEPSEEK_ENABLED.",
    },
}


def page_html(
    *,
    title: str = "",
    language: str = "ru",
    endpoints: Optional[Mapping[str, str]] = None,
    show_photo: bool = True,
) -> str:
    """Страница целиком (HTML + CSS + JS). Адреса — из `endpoints`."""
    lang = "en" if (language or "").lower().startswith("en") else "ru"
    strings = _STRINGS[lang]
    urls = dict(DEFAULT_ENDPOINTS)
    if endpoints:
        urls.update(endpoints)
    page_title = html.escape(title or strings["title"])
    json_urls = {key: str(value) for key, value in urls.items()}
    import json

    # Плейсхолдеры без `{}` и `$`: в JS и CSS их слишком много, а `.format`
    # превратил бы любой объектный литерал в поле подстановки.
    page = _TEMPLATE
    page = page.replace("__LANG__", lang)
    page = page.replace("__TITLE__", page_title)
    page = page.replace("__STRINGS_JSON__", json.dumps(strings, ensure_ascii=False))
    page = page.replace("__URLS_JSON__", json.dumps(json_urls, ensure_ascii=False))
    if not show_photo:
        page = page.replace("</head>",
                            "<style>#photo-card{display:none}</style></head>")
    return page.replace("{{", "{").replace("}}", "}")


_TEMPLATE = """<!doctype html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {{ --ink:#0f172a; --muted:#64748b; --line:#e2e8f0; --accent:#6d28d9; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font:15px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;
         color:var(--ink); background:#f8fafc; }}
  main {{ max-width:900px; margin:0 auto; padding:28px 18px 60px; }}
  h1 {{ font-size:24px; margin:0 0 6px; }}
  .lead {{ color:var(--muted); margin:0 0 24px; }}
  .card {{ background:#fff; border:1px solid var(--line); border-radius:14px;
           padding:18px; margin-bottom:18px; }}
  h2 {{ font-size:17px; margin:0 0 12px; }}
  label {{ display:block; font-size:13px; color:var(--muted); margin:10px 0 4px; }}
  input[type=text], input[type=file], select {{
    width:100%; padding:10px 12px; border:1px solid var(--line);
    border-radius:10px; background:#fff; font:inherit; }}
  .row {{ display:flex; gap:10px; flex-wrap:wrap; margin-top:12px; }}
  button {{ border:0; border-radius:10px; padding:10px 16px; font:inherit;
            cursor:pointer; background:var(--accent); color:#fff; }}
  button.secondary {{ background:#eef2ff; color:#3730a3; }}
  button:disabled {{ opacity:.5; cursor:not-allowed; }}
  .status {{ margin-top:12px; font-size:13px; color:var(--muted); white-space:pre-wrap; }}
  .link a {{ color:var(--accent); }}
  .step {{ border-top:1px solid var(--line); padding-top:12px; margin-top:12px; }}
  .step h3 {{ font-size:15px; margin:0 0 6px; }}
  .formula {{ font-family:ui-monospace,SFMono-Regular,Menlo,monospace;
              background:#f1f5f9; border-radius:8px; padding:6px 8px;
              display:inline-block; margin:6px 0; }}
  .question {{ color:#6d28d9; margin-top:6px; }}
  .answer {{ margin-top:12px; padding:10px 12px; border-left:3px solid var(--accent);
             background:#faf5ff; border-radius:0 8px 8px 0; }}
  .muted {{ color:var(--muted); font-size:13px; }}
</style>
</head>
<body>
<main>
  <h1 id="page-title"></h1>
  <p class="lead" id="lead"></p>

  <section class="card">
    <h2 id="lesson-title"></h2>
    <label for="topic" id="topic-label"></label>
    <input id="topic" type="text" autocomplete="off" list="topic-options">
    <datalist id="topic-options"></datalist>
    <p class="muted" id="topic-hint"></p>
    <div class="row">
      <button id="create" type="button"></button>
    </div>
    <div class="status" id="lesson-status"></div>
    <div class="row" id="lesson-actions" hidden>
      <button class="secondary" id="voice" type="button"></button>
      <button class="secondary" id="room" type="button">Открыть комнату</button>
      <button class="secondary" id="live-class" type="button">Класс OpenMAIC</button>
      <a class="secondary" id="grill" href="/api/grill/page" target="_blank"
         rel="noopener" style="text-decoration:none;padding:10px 16px;
         border-radius:10px;background:#eef2ff;color:#3730a3;">🍖 Grill Me</a>
      <a class="secondary" id="admissions" href="/api/admissions/page"
         target="_blank" rel="noopener" style="text-decoration:none;
         padding:10px 16px;border-radius:10px;background:#eef2ff;
         color:#3730a3;">🎓 Приём в вузы</a>
      <button class="secondary" id="export" type="button"></button>
      <a class="secondary" id="offline" href="#" style="padding:10px 16px;
         border-radius:10px; background:#eef2ff; color:#3730a3; text-decoration:none;
         display:inline-block;"></a>
    </div>
  </section>

  <section class="card" id="photo-card">
    <h2 id="photo-title"></h2>
    <label for="photo" id="upload-label"></label>
    <input id="photo" type="file" accept="image/png,image/jpeg,image/webp">
    <div class="row">
      <button id="solve" type="button"></button>
    </div>
    <div class="status" id="photo-status"></div>
    <div id="photo-result"></div>
  </section>
</main>
<script>
const S = __STRINGS_JSON__;
const U = __URLS_JSON__;
const $ = (id) => document.getElementById(id);
const setText = () => {
  $("page-title").textContent = S.title;
  $("lead").textContent = S.lead;
  $("lesson-title").textContent = S.lesson;
  $("topic-label").textContent = S.topic;
  $("create").textContent = S.create;
  $("voice").textContent = S.voice;
  $("room").textContent = S.room;
  $("live-class").textContent = S.live_class;
  $("admissions").textContent = "🎓 " + S.admissions;
  $("offline").textContent = S.offline;
  $("export").textContent = S.export;
  $("photo-title").textContent = S.photo;
  $("upload-label").textContent = S.upload;
  $("solve").textContent = S.solve;
};
setText();
$("topic-hint").textContent = S.topics_hint;

// The lesson is assembled from the product's own bank, not generated for any
// string the user types: the datalist shows what actually exists.
let bankTopics = [];
const fillTopics = async () => {{
  try {{
    const response = await fetch(U.topics, {{ credentials: "same-origin" }});
    const data = await response.json();
    bankTopics = data.topics || [];
    const list = $("topic-options");
    list.innerHTML = "";
    bankTopics.forEach((topic) => {{
      const item = document.createElement("option");
      item.value = topic;
      list.appendChild(item);
    }});
    $("topic-hint").textContent =
      S.topics_ready.replace("{count}", bankTopics.length) + " · " + S.topics_hint;
  }} catch (error) {{ /* keep the generic hint */ }}
}};
fillTopics();

let current = null;
const withId = (template, id) => template.replace("{id}", encodeURIComponent(id));
const post = async (url, body, isJson = true) => {{
  const options = {{ method: "POST", credentials: "same-origin" }};
  if (isJson) {{ options.headers = {{"Content-Type": "application/json"}};
                 options.body = JSON.stringify(body || {{}}); }}
  else {{ options.body = body; }}
  const response = await fetch(url, options);
  const text = await response.text();
  let data = null;
  try {{ data = text ? JSON.parse(text) : null; }} catch (e) {{ data = {{ detail: text }}; }}
  if (!response.ok || (data && data.ok === false)) {{
    throw new Error((data && (data.detail || data.error || data.reason)) || ("HTTP " + response.status));
  }}
  return data || {{}};
}};

$("create").addEventListener("click", async () => {{
  const topic = $("topic").value.trim();
  $("lesson-status").textContent = "";
  if (!topic) {{ $("lesson-status").textContent = S.empty; return; }}
  $("create").disabled = true;
  $("lesson-status").textContent = S.working;
  try {{
    const data = await post(U.create, {{ topic }});
    const id = data.id || (data.url || "").split("/").filter(Boolean).pop();
    if (!id) throw new Error("no lesson id");
    const pageUrl = data.url || withId(U.page, id);
    current = {{ id, pageUrl }};
    $("offline").href = withId(U.offline, id);
    $("lesson-actions").hidden = false;
    $("lesson-status").innerHTML = "Готово: <a href=\\"" + pageUrl +
      "\\" target=\\"_blank\\" rel=\\"noopener\\">открыть урок</a>" +
      (data.scenes ? " · сцен: " + data.scenes : "");
  }} catch (error) {{
    const message = String(error.message || error);
    $("lesson-status").textContent = /no content for topic/i.test(message) && bankTopics.length
      ? S.topic_missing.replace("{topic}", topic)
                      .replace("{topics}", bankTopics.slice(0, 12).join(", "))
      : message;
  }} finally {{
    $("create").disabled = false;
  }}
}});

$("live-class").addEventListener("click", async () => {{
  if (!current) return;
  setStatus("Открываю classroom…");
  try {{
    const data = await post("/api/rooms/live/classroom", {{ classroom_id: current.id }});
    if (!data.enter_url) throw new Error("classroom не создан");
    window.open(data.enter_url, "_blank", "noopener");
    setStatus("Classroom открыт (SSO)");
  }} catch (error) {{ setStatus("Classroom: " + String(error.message || error)); }}
}});

$("room").addEventListener("click", async () => {{
  if (!current) return;
  $("lesson-status").textContent = S.working;
  try {{
    const data = await post("/api/rooms", {{ lesson_id: current.id }});
    const roomId = (data.room || {{}}).room_id;
    const key = data.host_key ? ("?host=" + encodeURIComponent(data.host_key)) : "";
    $("lesson-status").innerHTML = "Комната: <a href=\\"/room/" + roomId + key +
      "\\" target=\\"_blank\\" rel=\\"noopener\\">войти как ведущий</a>" +
      " · ученикам: /room/" + roomId;
  }} catch (error) {{
    $("lesson-status").textContent = String(error.message || error);
  }}
}});

$("voice").addEventListener("click", async () => {{
  if (!current) return;
  $("lesson-status").textContent = S.working;
  try {{
    const data = await post(withId(U.voice, current.id), {{}});
    $("lesson-status").textContent = "Озвучено сцен: " +
      ((data.voiced_scenes || []).length || (data.media ? Object.keys(data.media).length : 0));
  }} catch (error) {{
    $("lesson-status").textContent = String(error.message || error);
  }}
}});

$("export").addEventListener("click", async () => {{
  if (!current) return;
  $("lesson-status").textContent = S.working;
  try {{
    const data = await post(withId(U.export, current.id), {{}});
    $("lesson-status").textContent = "MP4: " + (data.src || data.file || "готово");
  }} catch (error) {{
    $("lesson-status").textContent = String(error.message || error);
  }}
}});

const escapeHtml = (value) => String(value)
  .replace(/&/g, "&").replace(/</g, "<").replace(/>/g, ">");

$("solve").addEventListener("click", async () => {{
  const file = $("photo").files[0];
  $("photo-result").innerHTML = "";
  $("photo-status").textContent = "";
  if (!file) {{ $("photo-status").textContent = S.empty; return; }}
  const form = new FormData();
  form.append("file", file);
  form.append("language", document.documentElement.lang || "ru");
  $("solve").disabled = true;
  $("photo-status").textContent = S.working;
  try {{
    const data = await post(U.photo, form, false);
    const parts = [];
    if (data.recognized_text) {{
      parts.push('<p class="muted">' + S.recognized + ": " +
        escapeHtml(data.recognized_text) + "</p>");
    }}
    parts.push("<h3>" + S.steps + "</h3>");
    (data.steps || []).forEach((step, index) => {{
      let block = '<div class="step"><h3>' + (index + 1) + ". " +
        escapeHtml(step.title) + "</h3>";
      if (step.explanation) block += "<p>" + escapeHtml(step.explanation) + "</p>";
      if (step.formula) block += '<div class="formula">' +
        escapeHtml(step.formula) + "</div>";
      if (step.question) block += '<div class="question">' +
        escapeHtml(step.question) + "</div>";
      parts.push(block + "</div>");
    }});
    if (data.answer) parts.push('<div class="answer"><b>' + S.answer +
      ":</b> " + escapeHtml(data.answer) + "</div>");
    if (data.hint) parts.push('<p class="muted">' + S.hint + ": " +
      escapeHtml(data.hint) + "</p>");
    $("photo-result").innerHTML = parts.join("");
    $("photo-status").textContent = "движок: " + (data.engine || "—");
  }} catch (error) {{
    $("photo-status").textContent = String(error.message || error);
  }} finally {{
    $("solve").disabled = false;
  }}
}});
</script>
</body>
</html>
"""


_ROOM_PAGE = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  background:#0b1220; color:#e5e7eb; }}
main {{ display:grid; grid-template-columns: minmax(0,2fr) minmax(280px,1fr); gap:14px; padding:14px; }}
.card {{ background:#111a2e; border:1px solid #1e2a44; border-radius:14px; padding:12px; }}
#stage {{ position:relative; min-height:360px; background:#fff; border-radius:10px; overflow:hidden; }}
#stage iframe {{ width:100%; height:420px; border:0; }}
#board {{ position:absolute; inset:0; pointer-events:none; }}
.board-on #board {{ pointer-events:auto; cursor:crosshair; }}
#chat {{ height:240px; overflow:auto; font-size:14px; }}
textarea {{ width:100%; min-height:52px; border-radius:10px; border:1px solid #24365c; background:#0e1729;
  color:#e5e7eb; font:inherit; padding:8px; }}
button {{ border:0; border-radius:10px; padding:8px 12px; font:inherit; cursor:pointer;
  background:#6d28d9; color:#fff; margin:6px 6px 0 0; }}
button.ghost {{ background:#1e2a44; color:#c7d2fe; }}
#status {{ color:#94a3b8; font-size:12px; margin-top:8px; }}
@media (max-width: 860px) {{ main {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<main>
  <section class="card">
    <div id="stage"><canvas id="board"></canvas></div>
    <button id="board-toggle" class="ghost">🖊 Доска</button>
    <button id="board-clear" class="ghost">Очистить</button>
    <button id="slide-prev" class="ghost">◀</button>
    <button id="slide-next" class="ghost">▶</button>
    <span id="status">Подключение…</span>
  </section>
  <aside class="card">
    <h3 style="margin:0 0 8px;font-size:15px">Участники</h3>
    <div id="people">—</div>
    <h3 style="margin:14px 0 8px;font-size:15px">Чат</h3>
    <div id="chat"></div>
    <textarea id="msg" placeholder="Сообщение…"></textarea>
    <button id="send">Отправить</button>
    <button id="hand" class="ghost">✋ Рука</button>
  </aside>
</main>
<script>
const ROOM_ID = {room_id!r};
const HOST_KEY = new URLSearchParams(location.search).get('host') || '';
let ws = null, role = 'student', boardOn = false;
const statusEl = document.getElementById('status');
const chatEl = document.getElementById('chat');
const peopleEl = document.getElementById('people');
const stage = document.getElementById('stage');
const canvas = document.getElementById('board');

function wsUrl() {{
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const params = new URLSearchParams();
  if (HOST_KEY) params.set('host', HOST_KEY);
  const q = params.toString();
  return proto + '//' + location.host + '/api/rooms/ws/' + ROOM_ID + (q ? '?' + q : '');
}}
function connect() {{
  ws = new WebSocket(wsUrl());
  ws.onopen = () => {{ statusEl.textContent = 'В комнате'; }};
  ws.onclose = () => {{ statusEl.textContent = 'Отключено'; setTimeout(connect, 3000); }};
  ws.onmessage = (event) => {{
    let frame; try {{ frame = JSON.parse(event.data); }} catch (e) {{ return; }}
    handle(frame);
  }};
}}
function send(payload) {{
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(payload));
}}
function handle(frame) {{
  if (frame.type === 'hello') {{
    role = frame.role || 'student';
    if (frame.lesson && frame.lesson.page) {{
      if (!stage.querySelector('iframe')) {{
        const iframe = document.createElement('iframe');
        iframe.src = frame.lesson.page;
        stage.insertBefore(iframe, canvas);
      }}
    }}
    if (frame.room) renderRoom(frame.room);
  }} else if (frame.type === 'state' && frame.room) {{
    renderRoom(frame.room);
  }} else if (frame.type === 'chat' || frame.type === 'danmaku') {{
    const text = (frame.event && frame.event.payload && frame.event.payload.text) || frame.text || '';
    addChat(frame.actor_id, text);
  }} else if (frame.type === 'board') {{
    drawOps(frame.ops || []);
  }} else if (frame.type === 'speech') {{
    speak(frame.text);
  }} else if (frame.type === 'error') {{
    statusEl.textContent = frame.detail || 'Ошибка';
  }}
}}
function renderRoom(room) {{
  const people = room.participants || [];
  peopleEl.textContent = (room.present || 0) + ' на месте: ' +
    people.filter(p => p.present).map(p => p.display_name).join(', ');
}}
function addChat(actor, text) {{
  if (!text) return;
  const div = document.createElement('div');
  div.textContent = (actor == null ? '—' : String(actor)) + ': ' + text;
  chatEl.appendChild(div); chatEl.scrollTop = chatEl.scrollHeight;
}}
let ctx = null;
function context() {{
  const rect = stage.getBoundingClientRect();
  if (canvas.width !== Math.round(rect.width) || canvas.height !== Math.round(rect.height)) {{
    canvas.width = Math.max(1, Math.round(rect.width));
    canvas.height = Math.max(1, Math.round(rect.height));
  }}
  ctx = canvas.getContext('2d');
  ctx.lineWidth = 2; ctx.lineCap = 'round'; ctx.strokeStyle = '#f472b6'; ctx.fillStyle = '#111827';
  return ctx;
}}
function drawOps(ops) {{
  const c = context(); if (!c) return;
  const sx = canvas.width / 1000, sy = canvas.height / 600;
  (ops || []).forEach(op => {{
    if (op.op === 'line' || op.op === 'arrow') {{
      c.beginPath(); c.moveTo(op.x1 * sx, op.y1 * sy); c.lineTo(op.x2 * sx, op.y2 * sy); c.stroke();
    }} else if (op.op === 'rect') {{
      c.strokeRect(op.x * sx, op.y * sy, op.w * sx, op.h * sy);
    }} else if (op.op === 'circle') {{
      c.beginPath(); c.arc(op.cx * sx, op.cy * sy, op.r * sx, 0, Math.PI * 2); c.stroke();
    }} else if (op.op === 'erase') {{
      c.clearRect(op.x * sx, op.y * sy, op.w * sx, op.h * sy);
    }} else if (op.op === 'text' || op.op === 'formula') {{
      c.font = (op.size || 20) * sy + 'px system-ui, sans-serif';
      c.fillText(op.text || '', op.x * sx, op.y * sy);
    }}
  }});
}}
function clearBoard() {{ const c = context(); if (c) c.clearRect(0, 0, canvas.width, canvas.height); }}
function speak(text) {{
  if (!text || !window.speechSynthesis) return;
  const utter = new SpeechSynthesisUtterance(text);
  utter.lang = 'ru-RU';
  speechSynthesis.cancel(); speechSynthesis.speak(utter);
}}
document.getElementById('board-toggle').addEventListener('click', () => {{
  boardOn = !boardOn; stage.classList.toggle('board-on', boardOn);
}});
document.getElementById('board-clear').addEventListener('click', () => {{
  clearBoard();
  send({{ type: 'board', ops: [{{ op: 'erase', x: 0, y: 0, w: 1000, h: 600 }}] }});
}});
document.getElementById('slide-prev').addEventListener('click', () => send({{ type: 'slide_delta', delta: -1 }}));
document.getElementById('slide-next').addEventListener('click', () => send({{ type: 'slide_delta', delta: 1 }}));
document.getElementById('send').addEventListener('click', () => {{
  const input = document.getElementById('msg');
  const text = input.value.trim(); if (!text) return;
  send({{ type: 'chat', text }}); input.value = '';
}});
document.getElementById('hand').addEventListener('click', () => send({{ type: 'hand', raised: true }}));
let stroke = null;
function pt(event) {{
  const rect = canvas.getBoundingClientRect();
  return {{ x: ((event.clientX - rect.left) / rect.width) * 1000,
           y: ((event.clientY - rect.top) / rect.height) * 600 }};
}}
canvas.addEventListener('pointerdown', (e) => {{
  if (!boardOn) return; canvas.setPointerCapture(e.pointerId); stroke = {{ last: pt(e), ops: [] }};
}});
canvas.addEventListener('pointermove', (e) => {{
  if (!boardOn || !stroke) return;
  const p = pt(e);
  const op = {{ op: 'line', x1: stroke.last.x, y1: stroke.last.y, x2: p.x, y2: p.y }};
  stroke.ops.push(op); stroke.last = p; drawOps([op]);
}});
['pointerup', 'pointerleave'].forEach(name => canvas.addEventListener(name, () => {{
  if (!stroke) return; const ops = stroke.ops; stroke = null;
  if (ops.length) send({{ type: 'board', ops }});
}}));
connect();
</script>
</body>
</html>
"""


def room_page(room_id: str, *, title: str = "Комната") -> str:
    """Страница живой комнаты exam-ace (плеер + участники + чат + доска)."""
    return _ROOM_PAGE.format(room_id=html.escape(str(room_id)), title=html.escape(title))


__all__ = ["DEFAULT_ENDPOINTS", "page_html", "room_page"]
