"""Страница 🍖 Grill Me: диалог допроса без сборки фронтенда.

Один самодостаточный HTML (стили и скрипт внутри), который говорит с
транспортом `/grill/*` того продукта, где он поднят. Движок и правила
живут на сервере — страница только показывает вопрос, отправляет ответ и
рисует профиль, поэтому расхождения в правилах между продуктами нет.

Эталон лежит здесь, в EduOS; в остальных продуктах — побайтовые копии
(паритет проверяется тестом, как у `classroom_contract.py`).

    page_html(endpoint="/ai/grill", product="eduos")
"""

from __future__ import annotations

import html
from collections.abc import Mapping
from typing import Any, Optional

#: Названия продуктов для заголовка — чтобы страница не выглядела «чужой».
_TITLES = {
    "eduos": "EduOS · приёмная кампания",
    "saiyan": "Saiyan · поступление за рубеж",
    "exam-ace": "exam-ace · подбор программы",
    "shunyi-pro": "Shunyi Pro · выбор программы",
    "leadai": "LeadAI · рекомендации",
}

_TEMPLATE = """<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ --bg:#0f1115; --card:#171a21; --line:#2a2f3a; --text:#e8eaf0;
           --muted:#9aa3b2; --accent:#f0a13c; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--text);
          font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }}
  main {{ max-width:720px; margin:0 auto; padding:28px 18px 64px; }}
  h1 {{ font-size:20px; margin:0 0 4px; }}
  .lead {{ color:var(--muted); margin:0 0 20px; font-size:14px; }}
  .card {{ background:var(--card); border:1px solid var(--line);
           border-radius:12px; padding:18px; margin-bottom:14px; }}
  .badge {{ display:inline-block; font-size:12px; color:var(--muted);
            border:1px solid var(--line); border-radius:999px;
            padding:2px 10px; margin-bottom:10px; }}
  .q {{ font-size:17px; font-weight:600; margin:0 0 6px; }}
  .why {{ color:var(--muted); font-size:13px; margin:0 0 14px; }}
  textarea {{ width:100%; min-height:84px; resize:vertical; padding:10px 12px;
              border-radius:10px; border:1px solid var(--line);
              background:#101319; color:var(--text); font:inherit; }}
  .row {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }}
  button {{ font:inherit; padding:9px 14px; border-radius:10px;
            border:1px solid var(--line); background:#1e232c; color:var(--text);
            cursor:pointer; }}
  /* Цвет текста на акценте — тоже токен: оранжевый требует тёмного текста,
     индиго продукта — белого. */
  button.primary {{ background:var(--accent); border-color:var(--accent);
                    color:var(--accent-ink,#1a1206); font-weight:600; }}
  button:disabled {{ opacity:.5; cursor:default; }}
  .bar {{ height:6px; background:#101319; border-radius:999px; overflow:hidden;
          margin-bottom:14px; }}
  .bar > i {{ display:block; height:100%; width:0; background:var(--accent);
              transition:width .2s; }}
  .hidden {{ display:none !important; }}
  dl {{ display:grid; grid-template-columns:auto 1fr; gap:6px 14px; margin:0; }}
  dt {{ color:var(--muted); }}
  dd {{ margin:0; }}
  .tag {{ display:inline-block; font-size:12px; padding:1px 8px;
          border-radius:999px; border:1px solid var(--line); margin:0 6px 6px 0; }}
  .tag.warn {{ border-color:#6b4a1c; color:#f0c38a; }}
  .err {{ color:#ff9a9a; font-size:13px; min-height:18px; margin-top:10px; }}
  code {{ background:#101319; padding:1px 6px; border-radius:6px; font-size:13px; }}
  /* Шапка продукта: появляется только когда продукт передал, куда возвращаться. */
  .topbar {{ display:flex; align-items:center; gap:12px; padding:10px 16px;
             background:var(--card); border-bottom:1px solid var(--line); }}
  .topbar .brand {{ display:inline-flex; align-items:center; gap:8px;
                    color:var(--text); text-decoration:none; font-weight:600; font-size:14px; }}
  .topbar .dot {{ width:8px; height:8px; border-radius:50%; background:var(--accent); }}
  .topbar .back {{ margin-left:auto; font-size:13px; color:var(--muted);
                   text-decoration:none; border:1px solid var(--line);
                   border-radius:8px; padding:6px 10px; white-space:nowrap; }}
  .topbar .back:hover {{ color:var(--text); border-color:var(--accent); }}
</style>
{theme_css}
</head>
<body>
{topbar}<main>
  <h1>🍖 Grill Me</h1>
  <p class="lead" data-schema="{schema}">{product_title} · сначала уточняем задачу, потом делаем. Профиль ответов собирается по ходу диалога.</p>

  <div class="card" id="stage">
    <div class="badge" id="counter">Вопрос …</div>
    <div class="bar"><i id="progress"></i></div>
    <p class="q" id="question">Готовим первый вопрос…</p>
    <p class="why" id="why"></p>
    <textarea id="answer" placeholder="Ответ своими словами. Если не знаете — скажите «не знаю», это допустимо."></textarea>
    <div class="row">
      <button class="primary" id="send" type="button">Ответить</button>
      <button id="dunno" type="button">Не знаю</button>
      <button id="stop" type="button">Хватит вопросов</button>
    </div>
    <div class="err" id="err"></div>
  </div>

  <div class="card hidden" id="result">
    <div class="badge" id="status"></div>
    <p class="q">Что я понял</p>
    <p class="why" id="summary"></p>
    <dl id="profile"></dl>
    <div class="row"><button id="restart" type="button">Начать заново</button></div>
  </div>
</main>
<script>
(function () {{
  var ENDPOINT = {endpoint!r};
  var state = null;
  var currentKey = null;
  var el = function (id) {{ return document.getElementById(id); }};

  function post(path, body) {{
    return fetch(ENDPOINT + path, {{
      method: "POST",
      headers: {{ "Content-Type": "application/json" }},
      body: JSON.stringify(body || {{}}),
      credentials: "same-origin"
    }}).then(function (response) {{
      return response.json().then(function (data) {{
        if (!response.ok) {{ throw new Error(data.error || data.detail || "HTTP " + response.status); }}
        return data;
      }});
    }});
  }}

  function show(payload) {{
    state = payload.state;
    var question = payload.question;
    currentKey = question ? question.key : null;
    if (!question) {{ return finish(); }}
    el("counter").textContent = "Вопрос " + question.index + " из " + payload.max_questions;
    el("progress").style.width = Math.round((question.index - 1) * 100 / payload.max_questions) + "%";
    el("question").textContent = question.question;
    el("why").textContent = question.why || "";
    el("answer").value = "";
    el("answer").focus();
  }}

  function fail(error) {{ el("err").textContent = String(error.message || error); }}

  function finish() {{
    return post("/finish", {{ state: state }}).then(function (data) {{
      var profile = data.profile;
      el("stage").classList.add("hidden");
      el("result").classList.remove("hidden");
      el("status").textContent = profile.status === "ready" ? "профиль готов" : "профиль неполный";
      el("summary").textContent = data.summary;
      var rows = [];
      Object.keys(profile.answers || {{}}).forEach(function (key) {{
        rows.push("<dt>" + key + "</dt><dd>" + String(profile.answers[key]) + "</dd>");
      }});
      Object.keys(profile.assumptions || {{}}).forEach(function (key) {{
        rows.push("<dt>" + key + "</dt><dd><span class='tag warn'>допущение</span>" +
                  String(profile.assumptions[key]) + "</dd>");
      }});
      (profile.strategy || []).forEach(function (item) {{
        rows.push("<dt>" + item.bucket + "</dt><dd>" + Math.round(item.share * 100) + "%</dd>");
      }});
      rows.push("<dt>дальше</dt><dd><code>" + profile.next + "</code></dd>");
      el("profile").innerHTML = rows.join("");
    }}).catch(fail);
  }}

  function send(key, value) {{
    el("err").textContent = "";
    if (!state) {{ return; }}
    var body = {{ state: state, key: key, value: value }};
    post("/answer", body).then(show).catch(fail);
  }}

  el("send").addEventListener("click", function () {{
    if (!currentKey) {{ return; }}
    send(currentKey, el("answer").value);
  }});
  el("answer").addEventListener("keydown", function (event) {{
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {{ el("send").click(); }}
  }});
  el("dunno").addEventListener("click", function () {{
    if (currentKey) {{ send(currentKey, "не знаю"); }}
  }});
  // "Хватит вопросов" means the interview ends here: mark the open slot and go
  // straight to the result instead of showing one more question.
  el("stop").addEventListener("click", function () {{
    if (!state) {{ return; }}
    el("err").textContent = "";
    if (!currentKey) {{ return finish(); }}
    post("/answer", {{ state: state, key: currentKey, value: "хватит" }}).then(function (payload) {{
      state = payload.state;
      return finish();
    }}).catch(fail);
  }});
  el("restart").addEventListener("click", function () {{ location.reload(); }});

  post("/session", {{ module: {module!r} }}).then(show).catch(fail);
}})();
</script>
</body>
</html>
"""


def _theme_css(theme: Optional[Mapping[str, str]]) -> str:
    """Перекрыть палитру страницы токенами продукта.

    Принимаются только переменные (`--bg`, `--accent`, …): ключ иначе выглядел
    бы как обычное CSS-свойство, и «тема» тихо ломала бы вёрстку. Ничего не
    передано — страница остаётся на своей палитре, как в остальных продуктах.
    """
    pairs = [
        f"{key}:{value};"
        for key, value in dict(theme or {}).items()
        if str(key).startswith("--") and str(value).strip()
    ]
    if not pairs:
        return ""
    return f"<style>:root{{{''.join(pairs)}}}</style>"


def _topbar(brand: str, back_href: str, back_label: str) -> str:
    """Шапка: имя продукта и возврат туда, откуда пришли."""
    href = html.escape(str(back_href or ""), quote=True)
    if not href:
        return ""
    name = html.escape(str(brand or "Grill Me"))
    label = html.escape(str(back_label or "← Назад"))
    return (
        f'<div class="topbar">'
        f'<a class="brand" href="{href}"><span class="dot"></span>{name}</a>'
        f'<a class="back" href="{href}">{label}</a>'
        f'</div>'
    )


def page_html(
    *,
    endpoint: str = "/ai/grill",
    product: str = "eduos",
    schema: str = "grill_profile.v1",
    lang: str = "ru",
    title: Any = None,
    brand: str = "",
    back_href: str = "",
    back_label: str = "",
    theme: Optional[Mapping[str, str]] = None,
) -> str:
    """Собрать страницу допроса для продукта.

    ``endpoint`` — префикс транспорта (`/ai/grill`, `/api/grill`,
    `/api/v1/learning/grill`), ``product`` — модуль, который попадёт в
    профиль (`next` выбирается движком по этому имени).

    ``brand``/``back_href``/``back_label`` и ``theme`` делают страницу частью
    продукта: та же палитра и видимый путь назад. Без них страница остаётся
    самостоятельной, как раньше.
    """
    product_key = str(product or "eduos").strip()
    heading = title or "🍖 Grill Me — " + _TITLES.get(product_key, product_key)
    return _TEMPLATE.format(
        lang=str(lang or "ru"),
        title=heading,
        product_title=_TITLES.get(product_key, product_key),
        schema=schema,
        endpoint=endpoint,
        module=product_key,
        theme_css=_theme_css(theme),
        topbar=_topbar(brand, back_href, back_label),
    )


__all__ = ["page_html"]
