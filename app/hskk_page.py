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
  <h1 id="h1">HSKK 口语 · устная часть по-китайски</h1>
  <p class="lead" id="lead">Задания HSKK: 听后重复, 朗读, 回答问题. Скажите фразу — код посчитает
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
      <p class="hint" id="question-hint">Вопрос</p>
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
    <p class="hint" id="hint-read">Читает браузер, это не запись носителя. Сверка идёт по пиньиню:
      иероглифы сервис не читает. Тон меряется по высоте голоса (F0) на слоге —
      это не оценка интонации всей фразы, и порог здесь грубее экзаменационного.</p>
    <div class="status" id="gop-status"></div>
    <div id="gop-result"></div>
  </section>

  <section class="card" id="speech-card" style="display:none">
    <strong id="speech-title">Расшифровка и 词汇语法</strong>
    <p class="lead" id="speech-lead">В 回答问题 готового ответа нет: слова берутся из расшифровки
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
    <strong id="rubric-title">Балл HSKK</strong>
    <p class="lead" id="rubric-lead">语音语调, 流利度 и 内容完整 приходят из кода: GOP по слогам,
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

  // Язык страницы — из `?lang=en` (оболочка ставит его по своему переключателю).
  // Русский остаётся текстом разметки: без параметра страница ровно та же.
  var EN = String(
    new URLSearchParams(location.search).get("lang") ||
    document.documentElement.lang || "ru"
  ).toLowerCase().indexOf("en") === 0;
  function t(ru, en) { return EN ? en : ru; }

  function localize() {
    if (!EN) { return; }
    document.documentElement.lang = "en";
    var map = {
      "h1": "HSKK 口语 · Chinese speaking test",
      "lead": "HSKK tasks: 听后重复, 朗读, 回答问题. Say the phrase — the code scores " +
        "syllables (GOP), tones by the F0 shape, pace with pauses and how much was " +
        "actually voiced, and derives 语音语调, 流利度 and 内容完整 from them. " +
        "词汇语法 is graded by a model from the transcript. The final score is still " +
        "computed by code.",
      "question-hint": "Question",
      "speak": "🔊 Listen",
      "record": "● Record",
      "stop": "■ Stop",
      "hint-read": "The browser reads it — this is not a native recording. Comparison " +
        "goes against pinyin: the service does not read hanzi. Tone is measured by the " +
        "pitch shape (F0) of a syllable — that is not a grade of the whole intonation, " +
        "and the threshold here is coarser than the exam's.",
      "speech-title": "Transcript and 词汇语法",
      "speech-lead": "回答问题 has no fixed answer: the words come from the recording " +
        "(whisper) and 词汇语法 is graded by a model. Criteria measured by code are " +
        "never overwritten by the model.",
      "transcribe": "Transcribe speech",
      "review": "Grade 词汇语法",
      "rubric-title": "HSKK score",
      "rubric-lead": "语音语调, 流利度 and 内容完整 come from code: GOP per syllable, " +
        "F0 for tones, pace with pauses and how much was voiced. 词汇语法 is set by a " +
        "model or by you — like an examiner. The final score is computed by code: the " +
        "mean of the criteria, 60 分 passes.",
      "rubric-calc": "Compute the score"
    };
    Object.keys(map).forEach(function (id) {
      var node = el(id);
      if (node) { node.textContent = map[id]; }
    });
    el("transcript").placeholder = "What you said — hanzi can be corrected by hand";
  }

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
      return t("Проверка произношения сейчас выключена. Остальные разделы HSKK работают.",
        "Pronunciation scoring is switched off right now. The rest of HSKK works.");
    }
    if (code === "no_accuracy") {
      return t("В записи не нашлось ни одного слога — попробуйте записать ещё раз.",
        "No syllable was found in the recording — try recording again.");
    }
    return data.error || code || t("сервис не ответил оценкой", "the service gave no score");
  }

  // -- задания -------------------------------------------------------------
  var list = { level: "", task: "", levels: [], tasks: [] };

  function loadPrompts() {
    say("list-status", t("Загружаю задания…", "Loading the tasks…"));
    var url = "/api/hskk/speaking?level=" + encodeURIComponent(list.level) +
      "&task=" + encodeURIComponent(list.task);
    getJSON(url).then(function (result) {
      if (!result.ok) { say("list-status", failText(result.data)); return; }
      state.prompts = result.data.prompts || [];
      list.levels = result.data.levels || [];
      list.tasks = result.data.tasks || [];
      renderFilters();
      renderPrompts();
      say("list-status", t("Заданий: ", "Tasks: ") + state.prompts.length);
    }).catch(function (error) { say("list-status", error.message); });
  }

  function renderFilters() {
    var box = el("filters");
    if (box.dataset.ready === "1") { return; }
    box.dataset.ready = "1";
    var level = document.createElement("select");
    var all = document.createElement("option");
    all.value = ""; all.textContent = t("все уровни", "all levels");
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
    anyTask.value = ""; anyTask.textContent = t("все типы", "all task types");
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
      ? t("Смотрите на: ", "Watch: ") + prompt.focus.join(" · ") : "";
    var question = el("question");
    if (prompt.question_hanzi) {
      question.style.display = "";
      el("question-hanzi").textContent = prompt.question_hanzi;
      el("question-pinyin").textContent = prompt.question_pinyin || "";
      el("question-translation").textContent = prompt.question_translation || "";
    } else {
      question.style.display = "none";
    }
    say("gop-status", t("Нажмите «Записать» и произнесите фразу.",
      "Press Record and say the phrase."));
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
        input.title = t("Этот критерий посчитал код по вашей записи.",
          "This criterion was computed by code from your recording.");
      } else if (item.id === "pronunciation") {
        input.title = t("Этот критерий считает GOP, а не человек.",
          "This criterion is computed by GOP, not by a human.");
      }
      row.appendChild(name); row.appendChild(input);
      box.appendChild(row);
    });
  }

  el("rubric-calc").addEventListener("click", function () {
    if (!state.prompt || !state.spec) {
      say("rubric-status", t("Сначала выберите задание.", "Pick a task first."));
      return;
    }
    var criteria = {};
    (state.spec.criteria || []).forEach(function (item) {
      var input = el("crit-" + item.id);
      if (!input) { return; }
      var raw = String(input.value == null ? "" : input.value).trim();
      if (raw === "") { return; }
      criteria[item.id] = Number(raw);
    });
    say("rubric-status", t("Считаю…", "Scoring…"));
    getJSON("/api/exams/hskk/" + encodeURIComponent(state.prompt.level) + "/rubric",
      { criteria: criteria, text: "" }).then(function (result) {
      var data = result.data || {};
      if (!result.ok) { say("rubric-status", data.detail || failText(data)); return; }
      el("rubric-score").textContent = data.display || String(data.overall);
      var verdict = data.passed === null || data.passed === undefined ? "" :
        (data.passed ? " · 合格" : " · 不合格");
      var missing = (data.missing || []).length
        ? t(" · без критериев: ", " · missing criteria: ") + data.missing.join(", ") : "";
      say("rubric-status", t("Итог посчитал код: среднее по критериям.",
        "The final score is computed by code: the mean of the criteria.") + verdict + missing);
    }).catch(function (error) { say("rubric-status", error.message); });
  });

  // -- запись и разбор -----------------------------------------------------
  el("speak").addEventListener("click", function () {
    if (!state.prompt) { return; }
    if (!("speechSynthesis" in window)) {
      say("gop-status", t("Браузер не умеет озвучивать текст.", "This browser cannot speak text."));
      return;
    }
    var utterance = new SpeechSynthesisUtterance(
      state.prompt.question_hanzi || state.prompt.hanzi || "");
    utterance.lang = "zh-CN";
    utterance.rate = 0.9;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    say("gop-status", t("Читаю как умеет браузер — не эталонная запись носителя.",
      "Read by the browser — not a native recording."));
  });

  var recorder = null;
  var chunks = [];

  el("record").addEventListener("click", function () {
    if (!state.prompt) { say("gop-status", t("Сначала выберите задание.", "Pick a task first.")); return; }
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      say("gop-status", t("Браузер не даёт записывать звук (нужен https или localhost).",
        "This browser will not record audio (https or localhost is required)."));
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
      say("gop-status", t("Записываю… произнесите фразу и нажмите «Стоп».",
        "Recording… say the phrase and press Stop."));
    }).catch(function (error) {
      say("gop-status", t("Микрофон недоступен: ", "Microphone unavailable: ") + error.message);
    });
  });

  el("stop").addEventListener("click", function () {
    if (recorder && recorder.state !== "inactive") { recorder.stop(); }
    el("record").disabled = false;
    el("stop").disabled = true;
  });

  function sendAudio(blob) {
    state.audio = blob;
    say("gop-status", t("Считаю…", "Scoring…"));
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
      var line = scoreLine(data);
      if (data.progress && data.progress.id) {
        line += t(" · попытка записана в прогресс (+", " · attempt saved to progress (+") +
          (data.progress.xp || 0) + " XP)";
      }
      say("gop-status", line);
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
      line.textContent = t("слабый слог: ", "weak syllable: ") + phoneme.phoneme +
        " (" + phoneme.word + ") — " + Math.round(phoneme.score || 0);
      box.appendChild(line);
    });
  }

  function scoreLine(data) {
    var gop = data.gop || {};
    var tones = data.tones || {};
    var fluency = data.fluency || {};
    var parts = [t("слогов: ", "syllables: ") + ((gop.words || []).length)];
    parts.push(gop.accuracy != null
      ? t("слоги ", "syllables ") + gop.accuracy
      : t("слоги не оценены", "syllables not scored"));
    parts.push(tones.score != null
      ? t("тоны ", "tones ") + tones.score + " (" + tones.matched +
        "/" + tones.graded + ")"
      : t("тоны не оценены", "tones not scored"));
    parts.push(fluency.score != null
      ? t("темп ", "pace ") + fluency.score + " · " + fluency.units +
        t(" слог/с, паузы ", " syl/s, pauses ") +
        Number(fluency.longestPause || 0).toFixed(1) + t(" с", " s")
      : t("темп не оценён", "pace not scored"));
    return parts.join(" · ");
  }

  // -- расшифровка и 词汇语法 -----------------------------------------------
  el("transcribe").addEventListener("click", function () {
    if (!state.prompt) { return; }
    if (!state.audio) {
      say("speech-status", t("Сначала запишите ответ.", "Record the answer first."));
      return;
    }
    say("speech-status", t("Расшифровываю…", "Transcribing…"));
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
          say("speech-status", t(
            "Расшифровка сейчас выключена: на сервере нет whisper. " +
            "Скажите ответ в поле сами — 词汇语法 всё равно посчитаем.",
            "Transcription is switched off: the server has no whisper. " +
            "Type your answer into the field — 词汇语法 can still be graded."));
        } else if (code === "silence") {
          say("speech-status", t("В записи не нашлось слов — перезапишите ответ.",
            "No words were found in the recording — record the answer again."));
        } else {
          say("speech-status", data.error || code ||
            t("не удалось расшифровать", "transcription failed"));
        }
        return;
      }
      el("transcript").value = data.text || "";
      say("speech-status", t("Расшифровка (", "Transcript (") + (data.model || "whisper") +
        t("). Поправьте иероглифы и нажмите «Оценить 词汇语法».",
          "). Fix the hanzi and press Grade 词汇语法."));
    }).catch(function (error) { say("speech-status", error.message); });
  });

  el("review").addEventListener("click", function () {
    if (!state.prompt) { return; }
    var text = String(el("transcript").value || "").trim();
    if (text === "") {
      say("speech-status", t("Сначала расшифруйте запись или впишите ответ руками.",
        "Transcribe the recording first, or type the answer by hand."));
      return;
    }
    say("speech-status", t("Спрашиваю модель…", "Asking the model…"));
    getJSON("/api/hskk/speaking/review", {
      prompt: state.prompt.id, transcript: text, criteria: state.criteria
    }).then(function (result) {
      var data = result.data || {};
      if (!result.ok || data.ok === false) {
        say("speech-status", data.error || data.detail ||
          t("модель не ответила", "the model did not answer"));
        return;
      }
      state.criteria = data.criteria || state.criteria;
      renderCriteria();
      el("rubric-score").textContent = (data.rubric && data.rubric.display) || "";
      var note = data.source === "model"
        ? t("词汇语法 поставила модель, балл посчитал код.",
          "词汇语法 was graded by the model, the score was computed by code.")
        : t("Модель не ответила (", "The model did not answer (") +
          (data.error || t("нет ключа", "no API key")) +
          t(") — остальные критерии посчитаны.",
            ") — the other criteria were computed.");
      var saved = data.progress && data.progress.id
        ? t(" Итог записан в прогресс (+", " The score was saved to progress (+") +
          (data.progress.xp || 0) + " XP)."
        : "";
      say("speech-status", note + (data.why ? " " + data.why : "") + saved);
      say("rubric-status", data.note || "");
    }).catch(function (error) { say("speech-status", error.message); });
  });

  localize();
  loadPrompts();
})();
</script>
</body>
</html>
"""

__all__ = ["PAGE_HTML"]
