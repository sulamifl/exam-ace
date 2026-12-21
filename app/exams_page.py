"""Страница экзаменов: `/api/exams/page` — наборы, проверка, произношение.

Почему отдельная страница, а не SPA: экзамен-паки — это 232 вопроса с ключами,
и странице нужен ровно один экран без сборки и роутера. Тот же приём, что у
`/api/grill/page` и `/api/admissions/page`: один HTML, который работает, если
поднят только сервер.

Что здесь честно, а чего нет:

* listening-наборы имеют текст вместо аудиофайла. Файлов нет, поэтому текст
  читает браузер (`speechSynthesis`) — это лучше, чем «транскрипт под спойлером»,
  но это не замена записи носителя, и подпись об этом стоит рядом с кнопкой;
* письмо и устная часть не оцениваются кодом: балл ставит рубрика. Пока рубрики
  нет, страница показывает задание и не выдумывает балл;
* произношение требует sidecar GOP. Если он не настроен, кнопка записи пишет
  «сервиса нет», а не показывает ноль.
"""
from __future__ import annotations

PAGE_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>exam-ace · экзамены</title>
<style>
  body { margin:0; background:#0f1115; color:#e8eaf0;
         font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }
  main { max-width:820px; margin:0 auto; padding:26px 18px 64px; }
  h1 { font-size:20px; margin:0 0 4px; }
  .lead { color:#9aa3b2; margin:0 0 16px; font-size:14px; }
  .card { background:#171a21; border:1px solid #2a2f3a; border-radius:12px;
          padding:16px; margin-bottom:14px; }
  .row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
  button, a.btn { font:inherit; padding:9px 14px; border-radius:10px; cursor:pointer;
          border:1px solid #2a2f3a; background:#1e232c; color:#e8eaf0;
          text-decoration:none; display:inline-block; }
  button.primary { background:#f0a13c; border-color:#f0a13c; color:#1a1206; font-weight:600; }
  button.tab { padding:7px 12px; font-size:14px; }
  button.tab[aria-pressed="true"] { background:#2b3340; border-color:#f0a13c; }
  select, input[type=text] { padding:8px 12px; border-radius:10px; border:1px solid #2a2f3a;
          background:#101319; color:#e8eaf0; font:inherit; }
  /* A <select> is as wide as its longest option, so a long paper title pushed the page
     to 442px on a 390px phone. The control now shrinks to the card. */
  select { max-width:100%; box-sizing:border-box; }
  input[type=text] { width:100%; }
  .material { background:#101319; border:1px solid #2a2f3a; border-radius:10px;
          padding:12px 14px; font-size:14px; max-height:320px; overflow:auto; }
  .material p { margin:0 0 10px; }
  .q { padding:12px 0; border-bottom:1px solid #222834; }
  .q:last-child { border-bottom:none; }
  .q .prompt { margin-bottom:8px; }
  .opt { display:flex; gap:8px; align-items:flex-start; padding:5px 0; cursor:pointer; }
  .opt input { margin-top:3px; }
  .ok { color:#66d19e; font-weight:600; }
  .bad { color:#f07a7a; font-weight:600; }
  .hint { color:#9aa3b2; font-size:13px; margin-top:6px; }
  .status { font-size:13px; color:#9aa3b2; min-height:18px; margin-top:8px; }
  .score { font-size:22px; font-weight:700; color:#f0a13c; }
  .tag { font-size:12px; border:1px solid #2a2f3a; border-radius:999px; padding:1px 8px; }
</style>
</head>
<body>
<main>
  <h1 id="h1">Экзамены</h1>
  <p class="lead" id="lead">Наборы IELTS / TOEFL / SAT с ключами ответов. Балл считает код по
    официальным таблицам — одинаковые ответы всегда дают одинаковый результат.</p>

  <section class="card">
    <div class="row" id="exams"></div>
    <div class="row" style="margin-top:12px">
      <select id="section"></select>
      <select id="set"></select>
      <button class="primary" id="load" type="button">Открыть набор</button>
    </div>
    <div class="status" id="status"></div>
  </section>

  <section class="card" id="set-card" style="display:none">
    <strong id="set-title"></strong>
    <div class="row" style="margin:10px 0">
      <button id="speak" type="button">🔊 Прослушать</button>
      <span class="tag" id="set-meta"></span>
    </div>
    <p class="hint" id="audio-note" style="display:none">Аудиозаписи нет: текст читает
      браузер. Транскрипт скрыт до проверки — иначе это не тренировка понимания на слух.</p>
    <div class="material" id="material" style="display:none"></div>
    <div id="quiz"></div>
    <div class="row" style="margin-top:14px">
      <button class="primary" id="grade" type="button">Проверить</button>
      <span class="score" id="score"></span>
    </div>
    <div class="status" id="grade-status"></div>
  </section>

  <section class="card">
    <strong id="gop-title">🗣️ Произношение (GOP)</strong>
    <p class="lead" id="gop-lead" style="margin:6px 0 0">Скажите фразу — сервис сравнит звуки
      с эталоном и покажет самые слабые места. Нужен микрофон и разрешение браузера.</p>
    <p class="hint" id="hskk-hint">HSKK 口语 — та же проверка по-китайски, эталоном служит
      пиньинь:
      <a href="/api/hskk/speaking/page" style="color:#f0a13c">открыть экран HSKK →</a></p>
    <label id="target-label" for="target" style="font-size:13px;color:#9aa3b2">Фраза</label>
    <input id="target" type="text" value="The teacher asked us to describe the picture in detail.">
    <div class="row" style="margin-top:10px">
      <button id="record" type="button">● Записать</button>
      <button id="stop" type="button" disabled>■ Стоп</button>
      <select id="backend">
        <option value="espeak">espeak</option>
        <option value="mms">mms</option>
      </select>
    </div>
    <div class="status" id="gop-status"></div>
    <div id="gop-result"></div>
  </section>

  <section class="card">
    <strong id="rubric-card-title">📝 Рубрика: письмо и устная часть</strong>
    <p class="lead" id="rubric-card-lead" style="margin:6px 0 0">У эссе и устного ответа
      ключей нет. Оценки по критериям ставьте сами или возьмите у модели —
      <b>итоговый балл посчитает код</b> по официальному правилу округления, поэтому
      одинаковые критерии всегда дают одинаковый балл.</p>
    <div class="row" style="margin-top:10px">
      <select id="rubric-kind"></select>
    </div>
    <div id="criteria" style="margin-top:10px"></div>
    <label id="essay-label" for="essay"
      style="display:block;font-size:13px;color:#9aa3b2;margin:10px 0 4px">Работа (текст)</label>
    <textarea id="essay" rows="6"
      style="width:100%;padding:9px 12px;border-radius:10px;border:1px solid #2a2f3a;
             background:#101319;color:#e8eaf0;font:inherit"></textarea>
    <div class="row" style="margin-top:10px">
      <button class="primary" id="rubric-calc" type="button">Посчитать балл</button>
      <span class="score" id="rubric-score"></span>
    </div>
    <div class="status" id="rubric-status"></div>
  </section>

  <section class="card">
    <strong id="progress-title">🏆 Активность за экзамен-паки</strong>
    <p class="lead" id="progress-lead" style="margin:6px 0 0">Это отдельный счётчик
      активности, а не освоение тем: XP начисляется за факты — 10 за верный ответ, +25 за
      набор без ошибок, +5 за саму попытку. Освоение навыков и план живут в основном
      приложении; уровень здесь — мотивация, а не оценка готовности.</p>
    <div class="row" style="margin-top:10px">
      <input id="subject" type="text" readonly placeholder="ключ прогресса из сессии"
             style="flex:1 1 220px">
      <button class="primary" id="progress-load" type="button">Показать</button>
      <a class="btn" id="progress-pdf" href="/api/progress/report"
         target="_blank" rel="noopener">📄 PDF</a>
    </div>
    <div class="row" style="margin-top:10px">
      <span class="score" id="progress-xp"></span>
      <span class="tag" id="progress-level"></span>
    </div>
    <div class="status" id="progress-status"></div>
    <ul id="progress-list" style="padding-left:18px"></ul>
  </section>
</main>
<script>
(function () {
  var state = { exam: "ielts", section: "", sets: [], set: null, spoken: "" };
  var el = function (id) { return document.getElementById(id); };
  function say(id, text) { el(id).textContent = text || ""; }

  // Язык страницы — из `?lang=en` (оболочка ставит его по своему переключателю).
  // Русский остаётся текстом разметки: без параметра страница ровно та же.
  var EN = String(
    new URLSearchParams(location.search).get("lang") ||
    document.documentElement.lang || "ru"
  ).toLowerCase().indexOf("en") === 0;
  function t(ru, en) { return EN ? en : ru; }

  // Тексты разметки: словарь «id → английский». Русский уже в HTML, поэтому
  // подменяем только когда язык английский.
  function localize() {
    if (!EN) { return; }
    document.documentElement.lang = "en";
    document.title = "exam-ace · exams";
    var map = {
      "h1": "Exams",
      "lead": "IELTS / TOEFL / SAT sets with answer keys. The score is computed in code from the official tables — the same answers always give the same result.",
      "load": "Open the set",
      "speak": "🔊 Play aloud",
      "grade": "Check",
      "audio-note": "There is no recording: the browser reads the text. The transcript is hidden until you check your answers — otherwise it is not a listening exercise.",
      "gop-title": "🗣️ Pronunciation (GOP)",
      "gop-lead": "Say the phrase — the service compares the sounds against the reference and shows the weakest spots. Needs a microphone and browser permission.",
      "essay-label": "Work (text)",
      "rubric-card-title": "📝 Rubric: writing and speaking",
      "rubric-calc": "Compute the score",
      "progress-title": "🏆 Activity on exam packs",
      "progress-lead": "This is a separate activity counter, not topic mastery: XP is paid for facts — 10 per correct answer, +25 for a set without mistakes, +5 for the attempt itself. Skill mastery and the plan live in the main app; the level here is motivation, not a readiness grade.",
      "progress-load": "Show",
      "target-label": "Phrase",
      "record": "● Record",
      "stop": "■ Stop"
    };
    Object.keys(map).forEach(function (id) {
      var node = el(id);
      if (node) { node.textContent = map[id]; }
    });
    // Два абзаца содержат разметку (`<a>`, `<b>`): им нужен innerHTML, а не текст.
    var markup = {
      "hskk-hint": "HSKK 口语 — the same check in Chinese, pinyin is the reference: " +
        '<a href="/api/hskk/speaking/page?lang=en" style="color:#f0a13c">open the HSKK screen →</a>',
      "rubric-card-lead": "Essays and spoken answers have no answer key. Score the criteria " +
        "yourself or take them from a model — <b>the final score is computed in code</b> " +
        "with the official rounding rule, so the same criteria always give the same score."
    };
    Object.keys(markup).forEach(function (id) {
      var node = el(id);
      if (node) { node.innerHTML = markup[id]; }
    });
    el("subject").placeholder = "progress key from the session";
  }
  localize();
  function api(path, body) {
    var init = { credentials: "same-origin" };
    if (body === undefined) { init.method = "GET"; }
    else { init.method = "POST"; init.headers = { "Content-Type": "application/json" };
           init.body = JSON.stringify(body); }
    return fetch(path, init).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) { throw new Error(data.detail || data.error || ("HTTP " + response.status)); }
        return data;
      });
    });
  }
  function scoreLabel(scale, value) {
    if (value === null || value === undefined) { return ""; }
    if (scale === "band") { return "Band " + value; }
    if (scale === "toefl") { return value + " / 30"; }
    if (scale === "sat") { return value + " / 800"; }
    if (scale === "hskk") { return value + " / 100"; }
    return String(value);
  }
  function option(text, value, selected) {
    var node = document.createElement("option");
    node.value = value; node.textContent = text;
    if (selected) { node.selected = true; }
    return node;
  }

  function renderExams(exams) {
    var box = el("exams");
    box.innerHTML = "";
    exams.forEach(function (item) {
      var button = document.createElement("button");
      button.type = "button"; button.className = "tab";
      button.textContent = item.exam.toUpperCase();
      button.setAttribute("aria-pressed", String(item.exam === state.exam));
      button.addEventListener("click", function () {
        state.exam = item.exam;
        renderExams(exams);
        renderSections(item);
      });
      box.appendChild(button);
    });
  }

  function renderSections(exam) {
    var box = el("section");
    box.innerHTML = "";
    exam.sections.forEach(function (item) {
      var label = item.section + (item.graded ? "" : t(" · по рубрике", " · by rubric"));
      box.appendChild(option(label, item.section, item.section === state.section));
    });
    state.section = box.value;
    loadSets();
    // Рубрики привязаны к экзамену: у SAT их нет, у IELTS и TOEFL есть.
    fillRubricKinds();
  }

  // Смена раздела обязана перечитать наборы: раньше список оставался от прошлого
  // раздела, и «Открыть набор» просил у сервера id, которого в этом разделе нет.
  el("section").addEventListener("change", function () {
    state.section = el("section").value;
    state.set = null;
    el("set-card").style.display = "none";
    loadSets();
  });

  function loadSets() {
    say("status", t("Загружаю…", "Loading…"));
    api("/api/exams/" + state.exam + "/" + state.section).then(function (data) {
      state.sets = data.sets || [];
      var box = el("set");
      box.innerHTML = "";
      state.sets.forEach(function (item) {
        box.appendChild(option(item.title || item.id, item.id));
      });
      say("status", t("Наборов: ", "Sets: ") + state.sets.length);
    }).catch(function (error) { say("status", error.message); });
  }

  function renderMaterial(set) {
    var material = el("material");
    material.innerHTML = "";
    var text = "";
    // A listening set ships its "audio" as a transcript. Printing it above the
    // questions hands the student the answers, so the transcript stays hidden
    // until the set is graded (it is revealed by showGraded).
    state.transcript = set.audioText || "";
    if (set.passage) {
      (set.passage.paragraphs || []).forEach(function (paragraph) {
        var node = document.createElement("p");
        node.textContent = paragraph;
        material.appendChild(node);
      });
      text = (set.passage.paragraphs || []).join(" ");
    } else if (set.audioText) {
      text = "";
    } else if (set.prompt || set.guidance) {
      var guide = document.createElement("p");
      guide.textContent = (set.prompt || "") + (set.guidance ? " " + set.guidance : "");
      material.appendChild(guide);
      text = guide.textContent;
    }
    state.spoken = text || state.transcript;
    var hasText = !!text;
    material.style.display = hasText ? "block" : "none";
    el("speak").style.display = (hasText || state.transcript) ? "inline-block" : "none";
    el("audio-note").style.display = set.audioText ? "block" : "none";
    var minutes = set.minutes ? " · " + set.minutes + t(" мин", " min") : "";
    var count = (set.questions || []).length;
    el("set-meta").textContent = (count
      ? count + t(" вопросов", " questions")
      : t("задание без ключей", "task without keys")) + minutes;
  }

  function renderQuestions(set) {
    var quiz = el("quiz");
    quiz.innerHTML = "";
    (set.questions || []).forEach(function (question, index) {
      var block = document.createElement("div");
      block.className = "q";
      var prompt = document.createElement("div");
      prompt.className = "prompt";
      prompt.textContent = (index + 1) + ". " + (question.prompt || "");
      block.appendChild(prompt);
      if (question.options) {
        var multi = question.type === "multiple_answer";
        question.options.forEach(function (text, optionIndex) {
          var label = document.createElement("label");
          label.className = "opt";
          var input = document.createElement("input");
          input.type = multi ? "checkbox" : "radio";
          input.name = question.id;
          input.value = String(optionIndex);
          input.setAttribute("data-qid", question.id);
          label.appendChild(input);
          label.appendChild(document.createTextNode(text));
          block.appendChild(label);
        });
      } else {
        var field = document.createElement("input");
        field.type = "text";
        field.placeholder = question.type === "numeric" ? t("число", "number") : t("ответ", "answer");
        field.setAttribute("data-qid", question.id);
        block.appendChild(field);
      }
      var mark = document.createElement("div");
      mark.className = "hint";
      mark.setAttribute("data-mark", question.id);
      block.appendChild(mark);
      quiz.appendChild(block);
    });
  }

  function collectAnswers() {
    var answers = {};
    Array.prototype.forEach.call(document.querySelectorAll("[data-qid]"), function (input) {
      var qid = input.getAttribute("data-qid");
      if (input.type === "checkbox") {
        if (input.checked) { (answers[qid] = answers[qid] || []).push(Number(input.value)); }
      } else if (input.type === "radio") {
        if (input.checked) { answers[qid] = Number(input.value); }
      } else {
        answers[qid] = input.value;
      }
    });
    return answers;
  }

  function showGraded(graded) {
    el("score").textContent = graded.total
      ? scoreLabel(graded.scale, graded.score) + "  (" + graded.correct + "/" + graded.total + ")"
      : t("балл ставит рубрика", "the rubric sets the score");
    (graded.questions || []).forEach(function (item) {
      var mark = document.querySelector('[data-mark="' + item.id + '"]');
      if (!mark) { return; }
      mark.innerHTML = "";
      var verdict = document.createElement("span");
      verdict.className = item.correct ? "ok" : "bad";
      verdict.textContent = item.correct ? t("верно", "correct") : t("неверно", "wrong");
      mark.appendChild(verdict);
      if (!item.correct && item.answer !== null && item.answer !== undefined) {
        mark.appendChild(document.createTextNode(
          t(" · ключ: ", " · key: ") +
            (Array.isArray(item.answer) ? item.answer.join(", ") : item.answer)
        ));
      }
      if (item.explanation) {
        mark.appendChild(document.createTextNode(" · " + item.explanation));
      }
    });
    if (state.transcript) {
      var material = el("material");
      material.innerHTML = "";
      var caption = document.createElement("p");
      caption.className = "hint";
      caption.textContent = t("Транскрипт записи — сверьте, что услышали:",
        "Transcript of the recording — check what you heard:");
      material.appendChild(caption);
      var transcript = document.createElement("p");
      transcript.textContent = state.transcript;
      material.appendChild(transcript);
      material.style.display = "block";
    }
    say("grade-status", t("Проверено. Объяснения — под каждым вопросом.",
      "Checked. The explanation is under each question."));
  }

  el("load").addEventListener("click", function () {
    var set = state.sets.filter(function (item) {
      return String(item.id) === el("set").value;
    })[0];
    if (!set) { say("status", t("Выберите набор", "Choose a set")); return; }
    state.set = set;
    el("set-card").style.display = "block";
    el("set-title").textContent = set.title || set.id;
    el("score").textContent = "";
    say("grade-status", "");
    renderMaterial(set);
    renderQuestions(set);
    say("status", t("Набор: ", "Set: ") + (set.title || set.id));
  });

  el("grade").addEventListener("click", function () {
    if (!state.set) { return; }
    if (!(state.set.questions || []).length) {
      say("grade-status", t(
        "У этого набора нет ключей: письмо и устную часть оценивает рубрика.",
        "This set has no keys: writing and speaking are graded by the rubric."));
      return;
    }
    api("/api/exams/" + state.exam + "/" + state.section + "/grade", {
      set_id: state.set.id,
      answers: collectAnswers()
    }).then(function (graded) {
      showGraded(graded);
      recordProgress(graded);
    }).catch(function (error) { say("grade-status", error.message); });
  });

  el("speak").addEventListener("click", function () {
    var text = state.spoken || "";
    if (!text) { return; }
    if (!("speechSynthesis" in window)) {
      say("grade-status", t("Браузер не умеет озвучивать текст.",
        "This browser cannot read the text aloud."));
      return;
    }
    var utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "en-US";
    utterance.rate = 0.95;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    say("grade-status", t("Читаю текст как умеет браузер — не эталонная запись.",
      "The browser reads the text — this is not a studio recording."));
  });

  var recorder = null;
  var chunks = [];
  el("record").addEventListener("click", function () {
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      say("gop-status", t("Браузер не даёт записывать звук (нужен https или localhost).",
        "This browser does not allow recording (https or localhost is required)."));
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
      say("gop-status", t("Записываю… скажите фразу и нажмите «Стоп».",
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
    var target = (el("target").value || "").trim();
    if (!target) { say("gop-status", t("Нужна фраза-эталон.", "A reference phrase is required.")); return; }
    say("gop-status", t("Считаю…", "Scoring…"));
    var url = "/api/pronunciation/score?text=" + encodeURIComponent(target) +
      "&backend=" + encodeURIComponent(el("backend").value);
    fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/octet-stream" },
      body: blob
    }).then(function (response) {
      return response.json().then(function (data) { return { ok: response.ok, data: data }; });
    }).then(function (result) {
      var data = result.data || {};
      if (!result.ok || data.ok === false) {
        say("gop-status", t("Сервис не ответил оценкой: ", "The service returned no score: ") +
          (data.error || data.code || t("ошибка", "error")));
        el("gop-result").textContent = "";
        return;
      }
      say("gop-status", t("Точность: ", "Accuracy: ") + Math.round(data.accuracy) + " / 100 · " +
        t("слов: ", "words: ") + (data.words || []).length);
      renderWords(data);
    }).catch(function (error) { say("gop-status", error.message); });
  }

  function renderWords(data) {
    var box = el("gop-result");
    box.innerHTML = "";
    (data.words || []).slice().sort(function (a, b) {
      return (a.score || 0) - (b.score || 0);
    }).slice(0, 8).forEach(function (word) {
      var line = document.createElement("div");
      line.className = "hint";
      var score = Math.round(word.score || 0);
      line.textContent = (score >= 75 ? "✅ " : score >= 50 ? "⚠️ " : "❌ ") +
        word.word + " — " + score;
      box.appendChild(line);
    });
    if (data.weakest) {
      var note = document.createElement("div");
      note.className = "hint";
      note.textContent = t("Слабее всего: ", "Weakest: ") + data.weakest;
      box.appendChild(note);
    }
  }

  var RUBRICS = [];
  function fillRubricKinds() {
    var box = el("rubric-kind");
    box.innerHTML = "";
    RUBRICS.filter(function (item) { return item.exam === state.exam; })
      .forEach(function (item) {
        box.appendChild(option(item.section + " · " + item.label, item.section));
      });
    if (box.value) { loadRubricDefinition(); }
    else { el("criteria").innerHTML = ""; }
  }
  var rubricRequest = 0;
  function loadRubricDefinition() {
    var section = el("rubric-kind").value;
    // Filling the <select> programmatically changes its value, which also fires
    // "change": two requests painted the same four criteria twice (eight fields).
    // Only the newest request is allowed to render.
    var ticket = ++rubricRequest;
    el("criteria").innerHTML = "";
    el("rubric-score").textContent = "";
    if (!section) { return; }
    api("/api/exams/" + state.exam + "/" + section + "/rubric").then(function (spec) {
      if (ticket !== rubricRequest) { return; }
      el("criteria").innerHTML = "";
      spec.criteria.forEach(function (criterion) {
        var row = document.createElement("div");
        row.className = "row";
        var label = document.createElement("label");
        label.textContent = criterion.label;
        label.style.cssText = "flex:1 1 240px;font-size:13px;color:#9aa3b2";
        label.setAttribute("for", "crit-" + criterion.id);
        var input = document.createElement("input");
        input.type = "number";
        input.id = "crit-" + criterion.id;
        input.setAttribute("data-criterion", criterion.id);
        input.min = "0"; input.max = String(spec.max);
        input.step = String(spec.step);
        input.value = String(Number(spec.max) * 0.7);
        input.style.cssText = "width:96px";
        row.appendChild(label);
        row.appendChild(input);
        el("criteria").appendChild(row);
        if (criterion.hint) {
          var hint = document.createElement("div");
          hint.className = "hint";
          hint.textContent = criterion.hint;
          el("criteria").appendChild(hint);
        }
      });
      say("rubric-status", t("Шкала 0–", "Scale 0–") + spec.max + t(", шаг ", ", step ") +
        spec.step + t(". Итог считает код.", ". The final score is computed in code."));
    }).catch(function (error) { say("rubric-status", error.message); });
  }
  el("rubric-kind").addEventListener("change", loadRubricDefinition);
  el("rubric-calc").addEventListener("click", function () {
    var section = el("rubric-kind").value;
    if (!section) {
      say("rubric-status", t("Рубрики для этого экзамена нет.", "This exam has no rubric."));
      return;
    }
    var criteria = {};
    Array.prototype.forEach.call(document.querySelectorAll("[data-criterion]"), function (input) {
      criteria[input.getAttribute("data-criterion")] = Number(input.value);
    });
    api("/api/exams/" + state.exam + "/" + section + "/rubric", {
      criteria: criteria,
      text: el("essay").value || ""
    }).then(function (data) {
      el("rubric-score").textContent = data.display;
      var stats = data.text_stats || {};
      say("rubric-status", t("Среднее критериев: ", "Criteria mean: ") + data.mean +
        (data.missing && data.missing.length
          ? t(" · без критериев: ", " · missing criteria: ") + data.missing.join(", ") : "") +
        t(" · слов: ", " · words: ") + (stats.words || 0) +
        t(", абзацев: ", ", paragraphs: ") + (stats.paragraphs || 0) +
        (stats.repeated && stats.repeated.length
          ? t(" · частые слова: ", " · frequent words: ") + stats.repeated.join(", ") : ""));
    }).catch(function (error) { say("rubric-status", error.message); });
  });
  api("/api/exams/rubrics").then(function (data) {
    RUBRICS = data.rubrics || [];
    fillRubricKinds();
  }).catch(function (error) { say("rubric-status", error.message); });

  var SUBJECT_KEY = "exam-ace.exam-subject";
  // Ключ журнала выдаёт сервер: у аккаунта это почта, у гостя — id его сессии.
  // Раньше ключ вводили руками, и любой мог открыть (и дописать) чужой журнал.
  var ownerSubject = null;
  function subject() {
    return ownerSubject || (el("subject").value || "").trim() || "anon";
  }
  function renderSummary(summary) {
    el("progress-xp").textContent = (summary.xp || 0) + " XP";
    var next = summary.next_level_at;
    el("progress-level").textContent = t("уровень ", "level ") + summary.level +
      (next ? t(" · до следующего ", " · next in ") + summary.to_next + " XP"
            : t(" · максимум", " · top level")) +
      t(" · попыток: ", " · attempts: ") + summary.attempts +
      t(" · стрик: ", " · streak: ") + summary.streak + t(" дн.", " d.");
    var list = el("progress-list");
    list.innerHTML = "";
    (summary.achievements || []).forEach(function (item) {
      var line = document.createElement("li");
      line.textContent = item.icon + " " + item.title + " — " + item.condition;
      list.appendChild(line);
    });
    var best = summary.best_by_section || {};
    Object.keys(best).forEach(function (name) {
      var line = document.createElement("li");
      line.className = "hint";
      var item = best[name];
      line.textContent = name + ": " +
        (item.scale === "band" ? "Band " + item.score
          : (item.score === null ? t("нет балла", "no score") : item.score)) +
        " (" + item.correct + "/" + item.total + ")";
      list.appendChild(line);
    });
    say("progress-status", summary.attempts
      ? t("История загружена.", "History loaded.")
      : t("Попыток пока нет: проверьте любой набор.", "No attempts yet: check any set."));
  }
  function loadProgress() {
    var who = encodeURIComponent(subject());
    el("progress-pdf").href = "/api/progress/report?subject=" + who;
    api("/api/progress?subject=" + who)
      .then(renderSummary)
      .catch(function (error) { say("progress-status", error.message); });
  }
  function recordProgress(graded) {
    if (!graded || !graded.total) { return; }
    api("/api/progress/attempt", {
      subject: subject(),
      exam: state.exam,
      section: state.section,
      correct: graded.correct,
      total: graded.total,
      score: graded.score,
      scale: graded.scale || "",
      set_id: graded.set_id || ""
    }).then(function (data) {
      renderSummary(data.summary);
      say("progress-status", t("Записано: +", "Saved: +") + data.attempt.xp + " XP.");
    }).catch(function (error) { say("progress-status", error.message); });
  }
  el("progress-load").addEventListener("click", loadProgress);
  el("subject").addEventListener("change", loadProgress);
  // The report endpoint needs fpdf2 on the server. Without it the button opened a raw 503
  // JSON page with a pip instruction — the student saw a dead end where a report should be.
  // Fetch first, hand the browser a file only when the report really exists.
  el("progress-pdf").addEventListener("click", function (event) {
    event.preventDefault();
    fetch("/api/progress/report?subject=" + encodeURIComponent(subject()),
          { credentials: "same-origin" }).then(function (response) {
      if (!response.ok) { throw new Error("unavailable"); }
      return response.blob();
    }).then(function (blob) {
      var href = URL.createObjectURL(blob);
      var tab = window.open(href, "_blank", "noopener");
      if (!tab) {
        say("progress-status", t("Разрешите всплывающие окна, чтобы открыть PDF.",
          "Allow pop-ups to open the PDF."));
      }
      setTimeout(function () { URL.revokeObjectURL(href); }, 60000);
    }).catch(function () {
      say("progress-status", t("PDF-отчёт сейчас недоступен — данные остаются на экране ниже.",
        "The PDF report is unavailable right now — the data stays on the screen below."));
    });
  });
  // Спрашиваем сервер, под каким ключом он пишет прогресс: клиентский ключ
  // больше не принимается (403), иначе журнал был бы открыт всем.
  api("/api/progress/me")
    .then(function (data) {
      ownerSubject = data.subject;
      el("subject").value = data.subject;
      localStorage.setItem(SUBJECT_KEY, data.subject);
      loadProgress();
    })
    .catch(function () { loadProgress(); });

  api("/api/exams").then(function (data) {
    var exams = data.exams || [];
    if (!exams.length) { say("status", t("Паков нет в data/exams.", "No packs in data/exams.")); return; }
    state.exam = exams[0].exam;
    renderExams(exams);
    renderSections(exams[0]);
  }).catch(function (error) { say("status", error.message); });

  api("/api/pronunciation").then(function (data) {
    if (data.configured && data.ready) {
      say("gop-status", t("Сервис произношения готов · backend: ",
        "The pronunciation service is ready · backend: ") + data.backend);
    } else if (data.configured) {
      say("gop-status", t("Сервис настроен, но не отвечает. Проверьте sidecar.",
        "The service is configured but not answering. Check the sidecar."));
    } else {
      say("gop-status", t("Проверка произношения сейчас выключена. Остальные разделы работают.",
        "Pronunciation scoring is off right now. The other sections still work."));
    }
  }).catch(function () {
    say("gop-status", t("Статус произношения недоступен.", "Pronunciation status is unavailable."));
  });
})();
</script>
</body>
</html>
"""


def page_html() -> str:
    return PAGE_HTML


__all__ = ["PAGE_HTML", "page_html"]
