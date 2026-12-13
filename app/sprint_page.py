"""Страница спринта: один экран, без сборки, без регистрации.

Работает, если поднят только сервер: ни роутера, ни бандла. Тот же приём, что у
`/api/grill/page` и `/api/exams/page`.

Что здесь честно: после прогона показывается разбор по вопросам и вердикт
«идти на диагностику или вернуться к практике». Балла ЦТ нет и не обещано —
двенадцать вопросов на время его не измеряют.
"""

PAGE_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>exam-ace · спринт</title>
<style>
  :root { --bg:#0B1020; --card:#111827; --line:#273044; --text:#fff;
          --muted:#A3AAB8; --accent:#6366F1; --ok:#22C55E; --bad:#EF4444; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text); font:15px/1.55
         -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }
  main { max-width:720px; margin:0 auto; padding:28px 18px 64px; }
  h1 { font-size:20px; margin:0 0 4px; }
  .lead { color:var(--muted); font-size:14px; margin:0 0 18px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:14px;
          padding:18px; margin-bottom:14px; }
  .hide { display:none; }
  .row { display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
  .row.spread { justify-content:space-between; }
  button { font:inherit; padding:11px 16px; border-radius:10px; cursor:pointer;
           border:1px solid var(--line); background:#1a2130; color:var(--text); }
  button.primary { background:var(--accent); border-color:var(--accent); font-weight:600; }
  button:disabled { opacity:.6; cursor:default; }
  .opt { display:block; width:100%; text-align:left; margin-bottom:8px; }
  .opt.right { border-color:var(--ok); }
  .opt.wrong { border-color:var(--bad); }
  .meter { font-variant-numeric:tabular-nums; color:var(--muted); }
  .timer { font-size:26px; font-variant-numeric:tabular-nums; font-weight:600; }
  .combo { color:var(--accent); font-weight:600; }
  .q { font-size:17px; margin:0 0 14px; white-space:pre-wrap; }
  .ctx { color:var(--muted); font-size:14px; white-space:pre-wrap; margin:0 0 12px; }
  .big { font-size:34px; font-weight:700; font-variant-numeric:tabular-nums; }
  .stat { color:var(--muted); font-size:13px; }
  .verdict { margin:12px 0 0; }
  .review { border-top:1px solid var(--line); padding-top:12px; margin-top:12px; }
  .review h3 { font-size:14px; margin:0 0 6px; }
  .tag { font-size:12px; color:var(--muted); }
  .share { font-family:ui-monospace,Menlo,monospace; font-size:13px; background:#0d1526;
           border:1px dashed var(--line); border-radius:8px; padding:9px 11px;
           margin-top:12px; word-break:break-word; }
  .note { color:var(--muted); font-size:12.5px; margin-top:10px; }
</style>
</head>
<body>
<main>
  <div class="row spread">
    <div>
      <h1>Спринт ЦТ</h1>
      <p class="lead">90 секунд, 12 вопросов из того же банка, что в моке. Без регистрации.</p>
    </div>
    <a class="tag" href="/" style="color:var(--muted)">← к плану</a>
  </div>

  <section id="start" class="card">
    <p style="margin-top:0">Что будет: вопросы идут подряд, серия верных ответов даёт
      больше очков, в конце — разбор каждой ошибки с решением.</p>
    <div class="row">
      <button class="primary" id="go">Начать спринт</button>
      <span class="stat">Балл ЦТ здесь не считается: 12 вопросов его не измеряют.</span>
    </div>
  </section>

  <section id="play" class="card hide">
    <div class="row spread">
      <div class="timer" id="clock">1:30</div>
      <span class="stat" id="progress">1 / 12</span>
    </div>
    <p class="ctx hide" id="ctx"></p>
    <p class="q" id="text"></p>
    <div id="opts"></div>
  </section>

  <section id="result" class="card hide">
    <div class="row spread">
      <div>
        <div class="big" id="score">0</div>
        <div class="stat">очков</div>
      </div>
      <div>
        <div class="big" id="hits">0/0</div>
        <div class="stat">верных</div>
      </div>
      <div>
        <div class="big" id="streak">0</div>
        <div class="stat">лучшее комбо</div>
      </div>
    </div>
    <p class="verdict" id="verdict"></p>
    <div class="share" id="share"></div>
    <div class="row" style="margin-top:12px">
      <button class="primary" id="again">Ещё раз</button>
      <button id="copy">Скопировать результат</button>
    </div>
    <div class="note">Разбор ниже — из банка вопросов, а не из модели: решение
      то же, что увидит репетитор.</div>
    <div id="review"></div>
  </section>
</main>
<script>
(function () {
  var API = "/api/sprint";
  var run = null, index = 0, answers = [];
  var timer = null, left = 0, startedAt = 0;

  var $ = function (id) { return document.getElementById(id); };
  var show = function (id) { ["start", "play", "result"].forEach(function (name) {
    $(name).classList.toggle("hide", name !== id); }); };

  function clock(seconds) {
    var m = Math.floor(seconds / 60), s = seconds % 60;
    return m + ":" + (s < 10 ? "0" : "") + s;
  }

  function tick() {
    left -= 1;
    $("clock").textContent = clock(Math.max(0, left));
    if (left <= 0) { finish(); }
  }

  function start() {
    answers = []; index = 0;
    fetch(API + "/start?seed=" + (Math.floor(Math.random() * 1000000)))
      .then(function (response) { return response.json().then(function (body) {
        return { ok: response.ok, body: body }; }); })
      .then(function (out) {
        if (!out.ok) { alert(out.body.detail || "спринт не собрался"); return; }
        run = out.body;
        left = run.seconds;
        $("clock").textContent = clock(left);
        show("play");
        render();
        startedAt = Date.now();
        clearInterval(timer);
        timer = setInterval(tick, 1000);
      });
  }

  function render() {
    var question = run.questions[index];
    $("progress").textContent = (index + 1) + " / " + run.total;
    $("text").textContent = question.question;
    var ctx = $("ctx");
    if (question.context) { ctx.textContent = question.context; ctx.classList.remove("hide"); }
    else { ctx.classList.add("hide"); }
    var box = $("opts");
    box.textContent = "";
    question.options.forEach(function (option) {
      var button = document.createElement("button");
      button.className = "opt";
      button.textContent = option;
      button.addEventListener("click", function () {
        answers.push(option);
        index += 1;
        if (index >= run.total) { finish(); } else { render(); }
      });
      box.appendChild(button);
    });
  }

  function finish() {
    clearInterval(timer);
    var used = Math.round((Date.now() - startedAt) / 1000);
    fetch(API + "/finish", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        seed: run.seed, count: run.total, seconds: run.seconds,
        answers: answers, seconds_used: used
      })
    }).then(function (response) { return response.json(); }).then(function (body) {
      if (!body.result) { alert(body.detail || "проверка не удалась"); return; }
      var result = body.result;
      $("score").textContent = result.score;
      $("hits").textContent = result.correct + "/" + result.total;
      $("streak").textContent = result.bestStreak;
      $("verdict").textContent = result.verdict;
      $("share").textContent = body.share;
      $("copy").onclick = function () {
        navigator.clipboard.writeText(body.share).then(function () {
          $("copy").textContent = "Скопировано"; });
      };
      var review = $("review");
      review.textContent = "";
      result.review.forEach(function (item) {
        var block = document.createElement("div");
        block.className = "review";
        var title = document.createElement("h3");
        title.textContent = (item.right ? "✓ " : "✗ ") + item.skill;
        var line = document.createElement("div");
        line.className = "stat";
        line.textContent = item.right
          ? "Ваш ответ: " + item.chosen
          : "Ваш ответ: " + (item.chosen || "—") + " · верный: " + item.answer;
        var why = document.createElement("div");
        why.style.marginTop = "6px";
        why.textContent = item.explanation;
        block.appendChild(title); block.appendChild(line); block.appendChild(why);
        (item.steps || []).forEach(function (step) {
          var li = document.createElement("div");
          li.className = "stat"; li.textContent = "· " + step;
          block.appendChild(li);
        });
        review.appendChild(block);
      });
      show("result");
      window.scrollTo(0, 0);
    });
  }

  $("go").addEventListener("click", start);
  $("again").addEventListener("click", start);
})();
</script>
</body>
</html>
"""
