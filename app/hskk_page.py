"""Экран HSKK: `/api/hskk/speaking/page` — устная часть по-китайски.

Отдельная страница по тому же приёму, что `/api/exams/page`: один HTML, который
работает, если поднят только сервер.

Что здесь честно, а чего нет:

* 听后重复 читает браузер (`speechSynthesis`, `zh-CN`) — это не запись носителя,
  и подпись об этом стоит рядом с кнопкой;
* эталон сверки — пиньинь: иероглифы GOP-бэкенды не читают. Тоны меряются
  отдельно, по форме F0 на слогах, и страница пишет, что именно померила;
* из четырёх критериев код считает три — 语音语调 (слоги + тоны), 流利度
  (темп и паузы) и 内容完整 (озвученность слогов). 词汇语法 ставит модель по
  расшифровке или человек, а итог всё равно считает код: среднее, 60 分 合格.
"""
from __future__ import annotations

PAGE_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>exam-ace · HSKK 口语</title>
<style>
  body { margin:0; background:#0f1115; color:#e8eaf0;
         font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }
  main { max-width:820px; margin:0 auto; padding:26px 18px 64px; }
  h1 { font-size:20px; margin:0 0 4px; }
  .lead { color:#9aa3b2; margin:0 0 14px; font-size:14px; }
  .card { background:#171a21; border:1px solid #2a2f3a; border-radius:12px;
          padding:16px; margin-bottom:14px; }
  .row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
  button { font:inherit; padding:9px 14px; border-radius:10px; cursor:pointer;
           border:1px solid #2a2f3a; background:#1e232c; color:#e8eaf0; }
  button.primary { background:#f0a13c; border-color:#f0a13c; color:#1a1206; font-weight:600; }
  button.prompt { text-align:left; flex:1 1 220px; }
  button.prompt[aria-pressed="true"] { border-color:#f0a13c; background:#2b3340; }
  select, input[type=number] { padding:8px 12px; border-radius:10px; border:1px solid #2a2f3a;
           background:#101319; color:#e8eaf0; font:inherit; }
  select { max-width:100%; box-sizing:border-box; }
  input[type=number] { width:92px; }
  .hanzi { font-size:26px; line-height:1.5; margin:10px 0 2px; letter-spacing:1px; }
  .pinyin { color:#f0a13c; margin:0 0 6px; }
  .hint { color:#9aa3b2; font-size:13px; margin:6px 0 0; }
  .status { font-size:13px; color:#9aa3b2; min-height:18px; margin-top:8px; }
  .score { font-size:22px; font-weight:700; color:#f0a13c; }
  .tag { font-size:12px; border:1px solid #2a2f3a; border-radius:999px; padding:1px 8px; }
  .crit { display:flex; gap:10px; align-items:flex-start; padding:6px 0;
          border-bottom:1px solid #222834; }
  .crit:last-child { border-bottom:none; }
  .crit .name { flex:1 1 240px; font-size:13px; color:#9aa3b2; }
  .ok { color:#66d19e; } .bad { color:#f07a7a; }
</style>
</head>
<body>
<main>
  <h1>HSKK 口语 · устная часть по-китайски</h1>
  <p class="lead">Задания HSKK: 听后重复, 朗读, 回答问题. Скажите фразу — код посчитает
    слоги (GOP), тоны по контуру F0, темп с паузами и озвученность, а из этого сам
    выведет 语音语调, 流利度 и 内容完整. 词汇语法 ставит модель по расшифровке.
    Итог всё равно считает код.</p>

  <section class="card">
    <div class="row" id="filters"></div>
    <div class="status" id="list-status"></div>
    <div class="row" id="prompts" style="margin-top:10px"></div>
  </section>

  <section class="card" id="prompt-card" style="display:none">
    <div class="row">
      <span class="tag" id="task-label"></span>
      <span class="tag" id="level-label"></span>
    </div>
    <div id="question" style="display:none">
      <p class="hint">Вопрос</p>
      <p class="hanzi" id="question-hanzi" style="font-size:20px"></p>
      <p class="pinyin" id="question-pinyin"></p>
      <p class="hint" id="question-translation"></p>
    </div>
    <p class="hanzi" id="hanzi"></p>
    <p class="pinyin" id="pinyin"></p>
    <p class="hint" id="translation"></p>
    <p class="hint" id="focus"></p>
    <div class="row" style="margin-top:12px">
      <button id="speak" type="button">🔊 Прослушать</button>
      <button id="record" type="button">● Записать</button>
      <button id="stop" type="button" disabled>■ Стоп</button>
    </div>
    <p class="hint">Читает браузер, это не запись носителя. Сверка идёт по пиньиню:
      иероглифы сервис не читает. Тон меряется по высоте голоса (F0) на слоге —
      это не оценка интонации всей фразы, и порог здесь грубее экзаменационного.</p>
    <div class="status" id="gop-status"></div>
    <div id="gop-result"></div>
  </section>

  <section class="card" id="speech-card" style="display:none">
    <strong>Расшифровка и 词汇语法</strong>
    <p class="lead">В 回答问题 готового ответа нет: слова берутся из расшифровки
      записи (whisper), и 词汇语法 ставит модель. Критерии, которые посчитал код,
      модель не перетирает.</p>
    <div class="row">
      <button id="transcribe" type="button">Расшифровать речь</button>
      <button id="review" type="button">Оценить 词汇语法</button>
    </div>
    <textarea id="transcript" rows="3" placeholder="Что вы сказали — иероглифы можно поправить руками"
      style="width:100%;box-sizing:border-box;margin-top:10px;padding:9px 12px;
             border-radius:10px;border:1px solid #2a2f3a;background:#101319;
             color:#e8eaf0;font:inherit"></textarea>
    <div class="status" id="speech-status"></div>
  </section>

  <section class="card">
    <strong>Балл HSKK</strong>
    <p class="lead">语音语调, 流利度 и 内容完整 приходят из кода: GOP по слогам,
      F0 по тонам, темп с паузами и озвученность. 词汇语法 ставит модель или вы —
      как преподаватель на экзамене. Итог считает код: среднее по критериям,
      60 分 合格.</p>
    <div id="criteria"></div>
    <div class="row" style="margin-top:12px">
      <button class="primary" id="rubric-calc" type="button">Посчитать балл</button>
      <span class="score" id="rubric-score"></span>
    </div>
    <div class="status" id="rubric-status"></div>
  </section>
</main>
<script>
(function () {
  var state = { prompts: [], prompt: null, spec: null, accuracy: null,
                criteria: {}, audio: null };
  var el = function (id) { return document.getElementById(id); };
  function say(id, text) { el(id).textContent = text || ""; }

  function getJSON(path, body) {
    var init = { credentials: "same-origin" };
    if (body === undefined) { init.method = "GET"; }
    else { init.method = "POST"; init.headers = { "Content-Type": "application/json" };
           init.body = JSON.stringify(body); }
    return fetch(path, init).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        return { ok: response.ok, status: response.status, data: data };
      });
    });
  }

  function failText(data) {
    var code = data.code || "";
    if (code === "not_configured" || code === "backend" || code === "upstream_unreachable" ||
        code === "upstream_timeout") {
      return "Проверка произношения сейчас выключена. Остальные разделы HSKK работают.";
    }
    if (code === "no_accuracy") {
      return "В записи не нашлось ни одного слога — попробуйте записать ещё раз.";
    }
    return data.error || code || "сервис не ответил оценкой";
  }

  // -- задания -------------------------------------------------------------
  var list = { level: "", task: "", levels: [], tasks: [] };

  function loadPrompts() {
    say("list-status", "Загружаю задания…");
    var url = "/api/hskk/speaking?level=" + encodeURIComponent(list.level) +
      "&task=" + encodeURIComponent(list.task);
    getJSON(url).then(function (result) {
      if (!result.ok) { say("list-status", failText(result.data)); return; }
      state.prompts = result.data.prompts || [];
      list.levels = result.data.levels || [];
      list.tasks = result.data.tasks || [];
      renderFilters();
      renderPrompts();
      say("list-status", "Заданий: " + state.prompts.length);
    }).catch(function (error) { say("list-status", error.message); });
  }

  function renderFilters() {
    var box = el("filters");
    if (box.dataset.ready === "1") { return; }
    box.dataset.ready = "1";
    var level = document.createElement("select");
    var all = document.createElement("option");
    all.value = ""; all.textContent = "все уровни";
    level.appendChild(all);
    list.levels.forEach(function (item) {
      var option = document.createElement("option");
      option.value = item.code; option.textContent = item.label;
      level.appendChild(option);
    });
    level.addEventListener("change", function () {
      list.level = level.value; loadPrompts();
    });
    var task = document.createElement("select");
    var anyTask = document.createElement("option");
    anyTask.value = ""; anyTask.textContent = "все типы";
    task.appendChild(anyTask);
    list.tasks.forEach(function (code) {
      var option = document.createElement("option");
      option.value = code;
      option.textContent = code === "repeat" ? "听后重复" :
        code === "read" ? "朗读" : "回答问题";
      task.appendChild(option);
    });
    task.addEventListener("change", function () {
      list.task = task.value; loadPrompts();
    });
    box.appendChild(level); box.appendChild(task);
  }

  function renderPrompts() {
    var box = el("prompts");
    box.innerHTML = "";
    state.prompts.forEach(function (prompt) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = "prompt";
      button.textContent = prompt.hanzi;
      button.setAttribute("aria-pressed", state.prompt && state.prompt.id === prompt.id
        ? "true" : "false");
      button.addEventListener("click", function () { selectPrompt(prompt); });
      box.appendChild(button);
    });
  }

  function selectPrompt(prompt) {
    state.prompt = prompt;
    state.accuracy = null;
    el("prompt-card").style.display = "";
    el("task-label").textContent = prompt.task_label || prompt.task;
    el("level-label").textContent = prompt.level;
    el("hanzi").textContent = prompt.hanzi || "";
    el("pinyin").textContent = prompt.pinyin || "";
    el("translation").textContent = prompt.translation || "";
    el("focus").textContent = (prompt.focus || []).length
      ? "Смотрите на: " + prompt.focus.join(" · ") : "";
    var question = el("question");
    if (prompt.question_hanzi) {
      question.style.display = "";
      el("question-hanzi").textContent = prompt.question_hanzi;
      el("question-pinyin").textContent = prompt.question_pinyin || "";
      el("question-translation").textContent = prompt.question_translation || "";
    } else {
      question.style.display = "none";
    }
    say("gop-status", "Нажмите «Записать» и произнесите фразу.");
    el("gop-result").textContent = "";
    say("rubric-status", "");
    say("speech-status", "");
    el("rubric-score").textContent = "";
    el("transcript").value = "";
    state.criteria = {};
    state.audio = null;
    el("speech-card").style.display = prompt.task === "answer" ? "" : "none";
    renderPrompts();
    loadSpec(prompt.level);
  }

  // -- рубрика уровня ------------------------------------------------------
  function loadSpec(level) {
    getJSON("/api/hskk/speaking/rubric/" + encodeURIComponent(level)).then(function (result) {
      if (!result.ok) { say("rubric-status", failText(result.data)); return; }
      state.spec = result.data.spec;
      renderCriteria();
    }).catch(function (error) { say("rubric-status", error.message); });
  }

  function renderCriteria() {
    var box = el("criteria");
    box.innerHTML = "";
    ((state.spec && state.spec.criteria) || []).forEach(function (item) {
      var row = document.createElement("div");
      row.className = "crit";
      var name = document.createElement("div");
      name.className = "name";
      name.textContent = item.label + " — " + item.hint;
      var input = document.createElement("input");
      input.type = "number";
      input.id = "crit-" + item.id;
      input.min = "0";
      input.max = String(state.spec.max);
      input.step = String(state.spec.step);
      // Что посчитал код — то и стоит в поле, и человек его не переписывает.
      if (state.criteria[item.id] != null) {
        input.value = String(state.criteria[item.id]);
        input.readOnly = true;
        input.title = "Этот критерий посчитал код по вашей записи.";
      } else if (item.id === "pronunciation") {
        input.title = "Этот критерий считает GOP, а не человек.";
      }
      row.appendChild(name); row.appendChild(input);
      box.appendChild(row);
    });
  }

  el("rubric-calc").addEventListener("click", function () {
    if (!state.prompt || !state.spec) { say("rubric-status", "Сначала выберите задание."); return; }
    var criteria = {};
    (state.spec.criteria || []).forEach(function (item) {
      var input = el("crit-" + item.id);
      if (!input) { return; }
      var raw = String(input.value == null ? "" : input.value).trim();
      if (raw === "") { return; }
      criteria[item.id] = Number(raw);
    });
    say("rubric-status", "Считаю…");
    getJSON("/api/exams/hskk/" + encodeURIComponent(state.prompt.level) + "/rubric",
      { criteria: criteria, text: "" }).then(function (result) {
      var data = result.data || {};
      if (!result.ok) { say("rubric-status", data.detail || failText(data)); return; }
      el("rubric-score").textContent = data.display || String(data.overall);
      var verdict = data.passed === null || data.passed === undefined ? "" :
        (data.passed ? " · 合格" : " · 不合格");
      var missing = (data.missing || []).length
        ? " · без критериев: " + data.missing.join(", ") : "";
      say("rubric-status", "Итог посчитал код: среднее по критериям." + verdict + missing);
    }).catch(function (error) { say("rubric-status", error.message); });
  });

  // -- запись и разбор -----------------------------------------------------
  el("speak").addEventListener("click", function () {
    if (!state.prompt) { return; }
    if (!("speechSynthesis" in window)) {
      say("gop-status", "Браузер не умеет озвучивать текст.");
      return;
    }
    var utterance = new SpeechSynthesisUtterance(
      state.prompt.question_hanzi || state.prompt.hanzi || "");
    utterance.lang = "zh-CN";
    utterance.rate = 0.9;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    say("gop-status", "Читаю как умеет браузер — не эталонная запись носителя.");
  });

  var recorder = null;
  var chunks = [];

  el("record").addEventListener("click", function () {
    if (!state.prompt) { say("gop-status", "Сначала выберите задание."); return; }
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      say("gop-status", "Браузер не даёт записывать звук (нужен https или localhost).");
      return;
    }
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      recorder = new MediaRecorder(stream);
      chunks = [];
      recorder.addEventListener("dataavailable", function (event) {
        if (event.data && event.data.size) { chunks.push(event.data); }
      });
      recorder.addEventListener("stop", function () {
        stream.getTracks().forEach(function (track) { track.stop(); });
        sendAudio(new Blob(chunks, { type: recorder.mimeType || "audio/webm" }));
      });
      recorder.start();
      el("record").disabled = true;
      el("stop").disabled = false;
      say("gop-status", "Записываю… произнесите фразу и нажмите «Стоп».");
    }).catch(function (error) { say("gop-status", "Микрофон недоступен: " + error.message); });
  });

  el("stop").addEventListener("click", function () {
    if (recorder && recorder.state !== "inactive") { recorder.stop(); }
    el("record").disabled = false;
    el("stop").disabled = true;
  });

  function sendAudio(blob) {
    state.audio = blob;
    say("gop-status", "Считаю…");
    fetch("/api/hskk/speaking/score?prompt=" + encodeURIComponent(state.prompt.id), {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/octet-stream" },
      body: blob
    }).then(function (response) {
      return response.json().catch(function () { return {}; })
        .then(function (data) { return { ok: response.ok, data: data }; });
    }).then(function (result) {
      var data = result.data || {};
      if (!result.ok || data.ok === false) {
        say("gop-status", failText(data));
        el("gop-result").textContent = "";
        return;
      }
      state.accuracy = data.gop && data.gop.accuracy != null ? data.gop.accuracy : null;
      state.criteria = data.criteria || {};
      say("gop-status", scoreLine(data));
      renderWords(data.gop || {});
      renderCriteria();
      if (data.note) { say("rubric-status", data.note); }
    }).catch(function (error) { say("gop-status", error.message); });
  }

  function renderWords(gop) {
    var box = el("gop-result");
    box.innerHTML = "";
    (gop.words || []).slice().sort(function (a, b) {
      return (a.score || 0) - (b.score || 0);
    }).slice(0, 8).forEach(function (word) {
      var line = document.createElement("div");
      line.className = "hint";
      var score = Math.round(word.score || 0);
      line.textContent = (score >= 75 ? "✅ " : score >= 50 ? "⚠️ " : "❌ ") +
        word.word + " — " + score;
      box.appendChild(line);
    });
    (gop.weakest || []).slice(0, 5).forEach(function (phoneme) {
      var line = document.createElement("div");
      line.className = "hint";
      line.textContent = "слабый слог: " + phoneme.phoneme + " (" + phoneme.word + ") — " +
        Math.round(phoneme.score || 0);
      box.appendChild(line);
    });
  }

  function scoreLine(data) {
    var gop = data.gop || {};
    var tones = data.tones || {};
    var fluency = data.fluency || {};
    var parts = ["слогов: " + ((gop.words || []).length)];
    parts.push(gop.accuracy != null ? "слоги " + gop.accuracy : "слоги не оценены");
    parts.push(tones.score != null ? "тоны " + tones.score + " (" + tones.matched +
      "/" + tones.graded + ")" : "тоны не оценены");
    parts.push(fluency.score != null ? "темп " + fluency.score + " · " +
      fluency.units + " слог/с, паузы " + Number(fluency.longestPause || 0).toFixed(1) + " с"
      : "темп не оценён");
    return parts.join(" · ");
  }

  // -- расшифровка и 词汇语法 -----------------------------------------------
  el("transcribe").addEventListener("click", function () {
    if (!state.prompt) { return; }
    if (!state.audio) { say("speech-status", "Сначала запишите ответ."); return; }
    say("speech-status", "Расшифровываю…");
    fetch("/api/hskk/speaking/transcribe?prompt=" + encodeURIComponent(state.prompt.id), {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/octet-stream" }, body: state.audio
    }).then(function (response) {
      return response.json().catch(function () { return {}; })
        .then(function (data) { return { ok: response.ok, data: data }; });
    }).then(function (result) {
      var data = result.data || {};
      if (!result.ok || data.ok === false) {
        var code = data.code || "";
        if (code === "not_configured" || code === "asr") {
          say("speech-status", "Расшифровка сейчас выключена: на сервере нет whisper. " +
            "Скажите ответ в поле сами — 词汇语法 всё равно посчитаем.");
        } else if (code === "silence") {
          say("speech-status", "В записи не нашлось слов — перезапишите ответ.");
        } else {
          say("speech-status", data.error || code || "не удалось расшифровать");
        }
        return;
      }
      el("transcript").value = data.text || "";
      say("speech-status", "Расшифровка (" + (data.model || "whisper") +
        "). Поправьте иероглифы и нажмите «Оценить 词汇语法».");
    }).catch(function (error) { say("speech-status", error.message); });
  });

  el("review").addEventListener("click", function () {
    if (!state.prompt) { return; }
    var text = String(el("transcript").value || "").trim();
    if (text === "") {
      say("speech-status", "Сначала расшифруйте запись или впишите ответ руками.");
      return;
    }
    say("speech-status", "Спрашиваю модель…");
    getJSON("/api/hskk/speaking/review", {
      prompt: state.prompt.id, transcript: text, criteria: state.criteria
    }).then(function (result) {
      var data = result.data || {};
      if (!result.ok || data.ok === false) {
        say("speech-status", data.error || data.detail || "модель не ответила");
        return;
      }
      state.criteria = data.criteria || state.criteria;
      renderCriteria();
      el("rubric-score").textContent = (data.rubric && data.rubric.display) || "";
      var note = data.source === "model"
        ? "词汇语法 поставила модель, балл посчитал код."
        : "Модель не ответила (" + (data.error || "нет ключа") +
          ") — остальные критерии посчитаны.";
      say("speech-status", note + (data.why ? " " + data.why : ""));
      say("rubric-status", data.note || "");
    }).catch(function (error) { say("speech-status", error.message); });
  });

  loadPrompts();
})();
</script>
</body>
</html>
"""

__all__ = ["PAGE_HTML"]
