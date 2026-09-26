#!/usr/bin/env python3
"""Patch showMocks, renderMockQuestion, showMockResult, showMockReview, showProgress, and showRoadmap."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
INDEX_FILE = ROOT / "app" / "web" / "index.html"
src = INDEX_FILE.read_text(encoding="utf-8")

def replace_function(src_text: str, fn_signature: str, next_signature: str, new_code: str) -> str:
    start = src_text.find(fn_signature)
    assert start != -1, f"Signature '{fn_signature}' not found"
    end = src_text.find(next_signature, start)
    assert end != -1, f"Next signature '{next_signature}' not found after '{fn_signature}'"
    return src_text[:start] + new_code + "\n\n" + src_text[end:]

mocks_and_progress_code = """async function showMocks() {
  state.currentView = 'mocks';
  setActiveNav('mocks');
  state.retry = showMocks;
  stopMockTimer();
  const data = await api('/api/mocks');
  remember(data);
  const history = (data.mocks.history || []).slice().reverse();
  const isRu = state.lang === 'ru';
  headerMeta.textContent = isRu ? 'Пробные экзамены' : 'Mock tests';
  app.innerHTML = html`
    <div class="card">
      <h2>${isRu ? 'Пробные экзамены' : 'Mock tests'}</h2>
      <p class="muted">${isRu ? 'Полная симуляция экзамена: таймер, без подсказок, расчет баллов и подробный разбор.' : 'Full exam simulation: a timer, no hints, a score and a full review afterwards.'}
        ${data.mocks.attempts ? (isRu ? `Лучший результат: ${data.mocks.bestScore}%.` : `Best score so far: ${data.mocks.bestScore}%.`) : (isRu ? 'Ошибки из пробного экзамена сразу попадают в ваш ежедневный план.' : 'Your mistakes from a mock go straight into the next daily plan.')}</p>
      <p class="muted">${data.papers.length} ${isRu ? 'тестов доступно — вся библиотека открыта.' : 'papers available — the whole library is open.'}</p>
      ${data.papers.map((paper) => html`
        <div class="block">
          <div class="row">
            <b>${paper.title}</b>
            <span class="muted">${paper.questionCount} ${isRu ? 'вопр.' : 'q'} · ${paper.durationMinutes} ${isRu ? 'мин' : 'min'}</span>
          </div>
          <div class="meta muted">${paper.description}</div>
          <div class="meta muted">${paper.attempts
            ? (isRu ? `Пройден ${paper.attempts} раз · лучший ${paper.bestScore}/${paper.totalScore} · последний ${paper.lastScore}/${paper.totalScore}` : `Taken ${paper.attempts}× · best ${paper.bestScore}/${paper.totalScore} · last ${paper.lastScore}/${paper.totalScore}`)
            : (isRu ? 'Еще не пройден' : 'Not taken yet')}</div>
          ${paper.draft ? `<div class="meta note-${paper.draft.expired ? 'error' : 'ok'}">${isRu ? 'Незавершенная попытка' : 'Unfinished run'} ·
            ${paper.draft.answered} ${isRu ? 'из' : 'of'} ${paper.draft.total} ${isRu ? 'отвечено' : 'answered'} ·
            ${paper.draft.expired ? (isRu ? 'время истекло' : 'time ran out') : (isRu ? `осталось ${clockLabel(paper.draft.secondsLeft)}` : `${clockLabel(paper.draft.secondsLeft)} left`)}</div>` : ''}
          <button class="ghost" style="margin-top:8px" onclick="startMock('${paper.id}')">
            ${paper.draft ? (isRu ? 'Продолжить' : 'Resume') : paper.attempts ? (isRu ? 'Пересдать' : 'Retake') : (isRu ? 'Начать' : 'Start')} · ${paper.durationMinutes} ${isRu ? 'мин' : 'min'}
          </button>${paper.draft ? `
            <button class="ghost" style="margin-top:8px" onclick="discardMockDraft('${paper.id}', showMocks)">${isRu ? 'Удалить черновик' : 'Discard draft'}</button>
            <button class="ghost" style="margin-top:8px" onclick="restartMock('${paper.id}')">${isRu ? 'Начать заново' : 'Start over'}</button>` : ''}
        </div>`).join('')}
    </div>
    ${history.length ? html`
      <div class="card">
        <h2>${isRu ? 'История пробных экзаменов' : 'Your mock scores'}</h2>
        ${history.map((item) => html`
          <div class="block">
            <div class="row">
              <b>${item.score} / ${item.maxScore}</b>
              <span class="muted">${new Date(item.submittedAt * 1000).toLocaleDateString(isRu ? 'ru-RU' : 'en-US')}</span>
            </div>
            <div class="meta muted">${item.correct} ${isRu ? 'из' : 'of'} ${item.total} ${isRu ? 'верно' : 'correct'}</div>
            <button class="ghost" style="margin-top:8px" onclick="showMockReview('${item.id}')">${isRu ? 'Посмотреть разбор' : 'Review answers'}</button>
          </div>`).join('')}
      </div>` : ''}`;
  setActions([{ label: isRu ? 'Назад к плану' : 'Back to plan', variant: 'primary', onClick: loadHome }]);
}"""

src = replace_function(src, "async function showMocks() {", "/* An interrupted mock lives on the server (PRD §30), so the run screen restores", mocks_and_progress_code)
print("Updated showMocks")

# Update renderMockQuestion & submitMock
mock_q_code = """function mockProgressLabel() {
  const mock = state.mock;
  const isRu = state.lang === 'ru';
  const answered = Object.keys(mock.choice).length;
  return `${mock.paper.title} · ${answered} ${isRu ? 'из' : 'of'} ${mock.questions.length} ${isRu ? 'отвечено' : 'answered'}`;
}

function renderMockQuestion() {
  state.currentView = 'mockQuestion';
  const mock = state.mock;
  const rawQ = mock.questions[mock.cursor];
  const question = tQ(rawQ);
  const chosen = mock.choice[rawQ.id];
  const resumed = Boolean(mock.resumed);
  const isRu = state.lang === 'ru';
  mock.resumed = false;
  mock.questionStartedAt = Date.now();
  headerMeta.textContent = mock.paper.title;
  app.innerHTML = html`
    <div class="card">
      <div class="row">
        <h2>${isRu ? `Вопрос ${mock.cursor + 1} / ${mock.questions.length}` : `Question ${mock.cursor + 1} / ${mock.questions.length}`}</h2>
        <span class="timer" id="clock">${clockLabel(mock.left)}</span>
      </div>
      <div class="bar"><i style="width:${((mock.cursor + 1) / mock.questions.length) * 100}%"></i></div>
      <p class="qtext">${question.question}</p>
      <div id="options" class="option-card-list">
        ${optionButtons(rawQ.options, { selected: chosen, displayOptions: question.options })}
      </div>
      <p class="muted" id="mockMeta">${mockProgressLabel()}</p>
      <div class="label">${isRu ? 'Перейти к вопросу' : 'Jump to a question'}</div>
      <div class="jump">
        ${mock.questions.map((item, index) => `<button
          class="cell ${index === mock.cursor ? 'current' : ''} ${mock.choice[item.id] ? 'answered' : ''}"
          onclick="mockGoTo(${index})">${index + 1}</button>`).join('')}
      </div>
      <p class="muted">${resumed ? (isRu ? 'Восстановлено из сохраненных ответов — таймер продолжал идти. ' : 'Resumed from your saved answers — the clock kept running. ') : ''}${isRu ? 'Условия экзамена: таймер идет непрерывно во время перемещения по вопросам' : 'Exam conditions: the timer keeps running while you navigate'}${chosen ? (isRu ? ' · нажмите другой вариант, чтобы изменить ответ' : ' · tap another option to change your answer') : ''}.</p>
    </div>`;
  const container = document.getElementById('options');
  const optionNodes = container.querySelectorAll('.option-btn, button[data-value]');
  optionNodes.forEach((button) => {
    button.onclick = () => {
      mock.choice[rawQ.id] = button.dataset.value;
      optionNodes.forEach((other) => other.classList.remove('selected'));
      button.classList.add('selected');
      const cell = document.querySelectorAll('.jump .cell')[mock.cursor];
      if (cell) cell.classList.add('answered');
      document.getElementById('mockMeta').textContent = mockProgressLabel();
      scheduleMockDraftSave(300);  // PRD §30: an interrupted mock is never lost
    };
  });
  const buttons = [
    { label: isRu ? 'Назад' : 'Previous', onClick: () => mockGoTo(mock.cursor - 1), disabled: mock.cursor === 0 },
  ];
  if (mock.cursor + 1 < mock.questions.length) {
    buttons.push({ label: isRu ? 'Далее' : 'Next', variant: 'primary', onClick: () => mockGoTo(mock.cursor + 1) });
  }
  buttons.push({
    label: isRu ? 'Завершить экзамен' : 'Submit test',
    variant: mock.cursor + 1 === mock.questions.length ? 'primary' : undefined,
    onClick: () => submitMock(false),
  });
  setActions(buttons);
}

function mockGoTo(index) {
  const mock = state.mock;
  if (!mock || index < 0 || index >= mock.questions.length) return;
  flushCurrentQuestion();
  mock.cursor = index;
  renderMockQuestion();
  scheduleMockDraftSave(300);
}

async function submitMock(auto) {
  const mock = state.mock;
  if (!mock) return;
  const isRu = state.lang === 'ru';
  const unanswered = mock.questions.length - Object.keys(mock.choice).length;
  if (!auto) {
    const prompt = unanswered
      ? (isRu
        ? `Завершить экзамен? У вас осталось ${unanswered} неотвеченных вопросов — они будут засчитаны как ошибки.`
        : `Submit with ${unanswered} question${unanswered === 1 ? '' : 's'} unanswered? They count as mistakes.`)
      : (isRu ? 'Завершить экзамен и проверить результаты?' : 'Submit the test?');
    if (!window.confirm(prompt)) return;
  }
  stopMockTimer();
  if (state.mockSave) {
    clearTimeout(state.mockSave);
    state.mockSave = null;
  }
  flushCurrentQuestion();
  const elapsed = Math.max(1, Math.round((Date.now() - mock.startedAt) / 1000));
  const answers = mock.questions.map((question) => ({
    questionId: question.id,
    chosen: mock.choice[question.id] ?? null,
    elapsed: Math.max(0, Math.round(mock.spent[question.id] || 0)),
  }));
  app.innerHTML = `<p class="muted">${isRu ? 'Оценка результатов экзамена…' : 'Scoring your mock…'}</p>`;
  setActions([]);
  const data = await api(`/api/mocks/${mock.paper.id}/submit`, {
    method: 'POST',
    body: JSON.stringify({ answers, elapsed }),
  });
  state.mock = null;
  showMockResult(data);
}"""

src = replace_function(src, "function mockProgressLabel() {", "function showMockResult(data) {", mock_q_code)
print("Updated renderMockQuestion and submitMock")

# Update showMockResult and showMockReview
mock_result_code = """function showMockResult(data) {
  state.currentView = 'mockResult';
  state.lastMockResultData = data;
  stopMockTimer();
  const result = data.result;
  const target = result.vsTarget;
  const gap = target ? Math.abs(target.difference) : 0;
  const isRu = state.lang === 'ru';
  headerMeta.textContent = `${result.score} / ${result.maxScore}`;
  app.innerHTML = html`
    <div class="card">
      <div class="row">
        <div><div class="label">${isRu ? 'Балл за экзамен' : 'Mock score'}</div><div class="big">${result.score}</div></div>
        <div style="text-align:right"><div class="label">${isRu ? 'Из возможных' : 'Out of'}</div><div class="big">${result.maxScore}</div></div>
      </div>
      <p class="muted">${result.correct} ${isRu ? 'из' : 'of'} ${result.total} ${isRu ? 'верно' : 'correct'} (${pct(result.percentage)}) ·
        ${Math.round(result.elapsed / 60)} ${isRu ? 'из' : 'of'} ${result.durationMinutes} ${isRu ? 'мин использовано' : 'min used'}${result.timedOut ? (isRu ? ' · время истекло' : ' · time ran out') : ''}</p>
      ${target ? `<p class="muted">${target.onTarget
        ? (isRu ? `В графике — ваша цель: ${target.target}.` : `On target — your target is ${target.target}.`)
        : (isRu ? `На ${gap} баллов ниже цели (${target.target}).` : `${gap} point${gap === 1 ? '' : 's'} below your target of ${target.target}.`)}</p>` : ''}
      ${result.improvement === undefined ? '' : `<p class="muted">${result.improvement > 0
        ? (isRu ? `На ${result.improvement} баллов выше лучшего результата (${result.previousBest}).` : `Up ${result.improvement} point${result.improvement === 1 ? '' : 's'} from your best mock (${result.previousBest}).`)
        : result.improvement === 0
          ? (isRu ? `На уровне лучшего результата (${result.previousBest}).` : `Same as your best mock (${result.previousBest}).`)
          : (isRu ? `На ${Math.abs(result.improvement)} ниже лучшего результата (${result.previousBest}).` : `${Math.abs(result.improvement)} below your best mock (${result.previousBest}).`)}</p>`}
      ${result.unanswered ? `<p class="muted">${result.unanswered} ${isRu ? 'без ответа — они засчитаны как ошибки.' : 'unanswered — those are counted as mistakes.'}</p>` : ''}
    </div>
    <div class="card">
      <h2>${isRu ? 'Результаты по темам' : 'Topic breakdown'}</h2>
      ${result.perTopic.map((topic) => html`
        <div class="block">
          <div class="row"><b>${isRu ? tTopic(topic.topic) : topic.topic}</b>${statusPill(topic.status, isRu ? tStatus(topic.status) : topic.statusLabel)}</div>
          <div class="meta muted">${topic.correct} / ${topic.total} ${isRu ? 'верно' : 'correct'} · ${pct(topic.accuracy)}</div>
        </div>`).join('')}
    </div>
    <div class="card">
      <h2>${isRu ? 'Что дальше' : 'What now'}</h2>
      <p>${data.nextTask.title}</p>
      <p class="muted">${data.nextTask.reason}</p>
      <p class="muted">${isRu ? 'Каждая ошибка из пробного теста уже проанализирована и добавлена в план занятий на сегодня.' : "Every mock mistake is already classified and waiting in today's plan."}</p>
    </div>`;
  setActions([
    { label: isRu ? 'Разобрать ответы' : 'Review answers', variant: 'primary', onClick: () => showMockReview(result.attemptId) },
    { label: isRu ? 'Назад к плану' : 'Back to plan', onClick: loadHome },
  ]);
}

async function showMockReview(attemptId, onlyMistakes = true) {
  state.currentView = 'mockReview';
  state.lastMockReviewAttempt = attemptId;
  state.lastMockReviewOnlyMistakes = onlyMistakes;
  stopMockTimer();
  const isRu = state.lang === 'ru';
  const data = await api(`/api/mocks/attempts/${attemptId}`);
  const entries = onlyMistakes ? data.mistakes : data.questions;
  headerMeta.textContent = `${data.score} / ${data.maxScore}`;
  app.innerHTML = html`
    <div class="card">
      <h2>${isRu ? 'Разбор' : 'Review'} · ${data.title}</h2>
      <p class="muted">${data.correct} ${isRu ? 'из' : 'of'} ${data.total} ${isRu ? 'верно' : 'correct'} · ${pct(data.correct / data.total)}</p>
      ${data.perTopic.map((topic) => html`
        <div class="meta muted">${isRu ? tTopic(topic.topic) : topic.topic}: ${topic.correct} / ${topic.total} · ${isRu ? tStatus(topic.status) : topic.statusLabel}</div>`).join('')}
    </div>
    ${entries.length === 0 ? `<div class="card"><p class="muted">${isRu ? 'В этом тесте нет ошибок.' : 'No mistakes in this mock.'}</p></div>` : ''}
    ${entries.map((entry) => {
      const qRu = tQ(entry);
      const isCorrect = entry.correct;
      return html`
      <div class="card">
        <div class="row">
          <h2>${isCorrect ? (isRu ? 'Верно' : 'Correct') : (isRu ? 'Ошибка' : 'Mistake')} · ${isRu ? tTopic(entry.topic) : entry.topic}</h2>
          <span class="muted">${isRu ? tDifficulty(entry.difficulty) : entry.difficulty} · ${entry.elapsed}${isRu ? ' сек' : 's'}</span>
        </div>
        <p class="qtext">${qRu.question}</p>
        <div class="option-card-list">
          ${optionButtons(entry.options, { states: { correct: entry.correctAnswer, chosen: entry.chosen }, displayOptions: qRu.options })}
        </div>
        <p class="muted">${entry.chosen ? (isRu ? `Ваш ответ: ${entry.chosen}` : `You chose: ${entry.chosen}`) : (isRu ? 'Вы оставили вопрос без ответа' : 'You left this unanswered')} ·
          ${isRu ? 'правильный ответ:' : 'correct answer:'} <b>${entry.correctAnswer}</b></p>
        <div class="label">${isRu ? 'Объяснение' : 'Why'}</div><p>${isRu && qRu.explanation ? qRu.explanation : entry.explanation}</p>
        ${entry.feedback ? html`
          <div class="label">${isRu ? 'Почему ваш ответ неверен' : 'Why your answer was wrong'}</div><p>${(isRu && qRu.commonMistake) ? `Ваш ответ: ${entry.chosen}. ${qRu.commonMistake}` : entry.feedback.whyYourAnswerIsWrong}</p>
          <div class="label">${isRu ? 'Тип ошибки' : 'Mistake type'}</div>
          <p>${statusPill('developing', isRu ? tMistakeType(entry.mistakeType.type) : entry.mistakeType.label)}
            <span class="muted">${entry.mistakeType.reason}</span></p>
          ${entry.mistakeType.designedTrap ? `<div class="label">${isRu ? 'Типичная ловушка' : 'Common trap'}</div><p>${isRu && qRu.commonMistake ? qRu.commonMistake : entry.mistakeType.designedTrap}</p>` : ''}
          <div class="label">${isRu ? 'Как избежать ошибки' : 'How to avoid it'}</div><p>${entry.feedback.howToAvoid}</p>` : ''}
      </div>`;
    }).join('')}`;
  setActions([
    { label: onlyMistakes ? (isRu ? 'Показать все вопросы' : 'Show all questions') : (isRu ? 'Показать только ошибки' : 'Show only mistakes'), variant: 'primary', onClick: () => showMockReview(attemptId, !onlyMistakes) },
    { label: isRu ? 'Назад к плану' : 'Back to plan', onClick: loadHome },
  ]);
}"""

src = replace_function(src, "function showMockResult(data) {", "/* ------------------------------------------------------------- progress */", mock_result_code)
print("Updated showMockResult and showMockReview")

# Update showProgress and showRoadmap
progress_and_roadmap_code = """const clip = (value, limit) => {
  const text = value || '';
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
};

const trendBadge = (trend, isRu = false) => {
  const points = Math.abs(Math.round((trend.delta || 0) * 100));
  if (trend.direction === 'up') return `<span class="pill strong">${isRu ? `+${points} п.` : `up ${points} pts`}</span>`;
  if (trend.direction === 'down') return `<span class="pill weak">${isRu ? `-${points} п.` : `down ${points} pts`}</span>`;
  return `<span class="pill">${isRu ? 'стабильно' : 'steady'}</span>`;
};

const scorePercent = (item) => (item && item.maxScore ? Math.round((item.score / item.maxScore) * 100) : 0);

async function showProgress() {
  state.currentView = 'progress';
  setActiveNav('progress');
  const isRu = state.lang === 'ru';
  const data = await api('/api/analytics');
  remember(data);
  const trend = data.trend || { points: [], direction: 'flat', delta: 0, headline: '' };
  const history = (data.mocks && data.mocks.history) || [];
  const depth = data.depth || { mistakeTypes: [], difficulty: [], mistakes: 0 };
  const best = history.slice().sort((a, b) => b.score / (b.maxScore || 1) - a.score / (a.maxScore || 1))[0];
  const last = history[history.length - 1];
  const weak = (data.weakTopics || [])[0] || (data.topics || [])[0];
  const peak = 52;

  app.innerHTML = html`
    <div class="card">
      <div class="row"><h2>${isRu ? 'Растет ли мой результат?' : 'Am I improving?'}</h2><div>${trendBadge(trend, isRu)}</div></div>
      <div class="row">
        <div><div class="label">${isRu ? 'Точность' : 'Accuracy'}</div><div class="big">${pct(data.accuracy)}</div></div>
        <div style="text-align:right">
          <div class="label">${isRu ? 'Экзамен через' : 'Exam in'}</div>
          <div class="big">${data.daysLeft != null ? `${data.daysLeft}${isRu ? ' дн.' : 'd'}` : '—'}</div>
        </div>
      </div>
      <p class="muted">${data.correct} / ${data.answered} ${isRu ? 'верно' : 'correct'} · ${data.mistakes} ${isRu ? 'ошибок' : 'mistakes'} ·
        ${isRu ? 'цель' : 'target'} ${data.targetScore ?? '—'}${data.examDate ? ` · ${data.examDate}` : ''}</p>
      ${trend.points.length ? html`
        <div class="spark">
          ${trend.points.map((point, index) => `<i class="${index === trend.points.length - 1 ? 'now' : ''}"
            style="height:${Math.max(6, Math.round(point.accuracy * peak))}px"></i>`).join('')}
        </div>
        <div class="spark-axis">${trend.points.map((point) => `<span>${point.label}</span>`).join('')}</div>` : ''}
      <p class="muted">${trend.headline}</p>
    </div>

    <div class="card">
      <h2>${isRu ? 'Баллы за пробные экзамены' : 'Mock scores'}</h2>
      ${history.length ? html`
        <div class="row">
          <div><div class="label">${isRu ? 'Лучший' : 'Best'}</div><div class="big">${scorePercent(best)}%</div></div>
          <div style="text-align:right"><div class="label">${isRu ? 'Последний' : 'Last'}</div><div class="big">${scorePercent(last)}%</div></div>
        </div>
        <p class="muted">${history.length} ${isRu ? 'из' : 'of'} ${data.mocks.available} ${isRu ? 'тестов пройдено' : 'papers taken'} ·
          ${isRu ? 'лучший результат' : 'best run'} ${best.score}/${best.maxScore} ${isRu ? 'баллов' : 'points'}</p>
        ${history.slice(-3).reverse().map((item) => html`
          <div class="block">
            <div class="row"><b>${item.paperId}</b><span class="muted">${item.score} / ${item.maxScore}</span></div>
            <div class="meta muted">${new Date((item.submittedAt || 0) * 1000).toLocaleDateString(isRu ? 'ru-RU' : 'en-US')} ·
              ${item.correct}/${item.total} ${isRu ? 'верно' : 'correct'}</div>
          </div>`).join('')}` : html`
        <p class="muted">${isRu ? 'Пробных тестов пока нет. Полный экзамен на время — самая надежная проверка вашей готовности.' : 'No mock test yet. A full paper with a timer is the honest check of where you stand.'}</p>
        <button class="ghost" id="open-mocks">${isRu ? 'Открыть библиотеку тестов' : 'Open the mock library'}</button>`}
    </div>

    <div class="card">
      <h2>${isRu ? 'Над чем поработать дальше' : 'What to work on next'}</h2>
      ${(data.weakTopics || []).length ? data.weakTopics.map((item) => html`
        <div class="block">
          <div class="row"><b>${isRu ? tTopic(item.key) : item.key}</b>
            <span class="muted">${pct(item.score)} ${statusPill(item.status, isRu ? tStatus(item.status) : item.label)}</span></div>
          <div class="meta muted">${item.attempts} ${isRu ? 'ответов' : 'answered'} · ${item.repeatedMistakes || 0} ${isRu ? 'повторных ошибок' : 'repeated misses'}</div>
          <button class="chip" style="margin-top:8px" data-topic="${item.key}">${isRu ? `Тренировать ${tTopic(item.key)}` : 'Drill this topic'}</button>
        </div>`).join('') : `<p class="muted">${isRu ? 'Слабых тем не обнаружено — придерживайтесь ежедневного плана и проходите пробные экзамены.' : 'Nothing looks weak right now — keep to the plan and the mock tests.'}</p>`}
      ${(data.weakSkills || []).length ? html`
        <div class="label">${isRu ? 'Слабые навыки' : 'Weakest skills'}</div>
        <table>
          ${data.weakSkills.map((item) => html`
            <tr><td>${isRu ? tSkill(item.key) : item.key.replace(/_/g, ' ')}</td>
              <td>${pct(item.score)} ${statusPill(item.status, isRu ? tStatus(item.status) : item.statusLabel)}</td></tr>`).join('')}
        </table>` : ''}
      ${(data.repeatedConcepts || []).length ? html`
        <div class="label">${isRu ? 'Повторяющиеся ошибки' : 'Repeated mistakes'}</div>
        <ul>${data.repeatedConcepts.map((concept) => `<li>${concept}</li>`).join('')}</ul>` : ''}
    </div>

    <div class="card">
      <h2>${isRu ? 'Освоение тем силлабуса' : 'Topic mastery'}</h2>
      ${(data.topics || []).length ? html`
        ${data.topics.map((t) => html`
          <div class="block">
            <div class="row">
              <b>${isRu ? tTopic(t.topic) : t.topic}</b>
              ${statusPill(t.status, isRu ? tStatus(t.status) : t.statusLabel)}
            </div>
            <div class="bar" style="margin:6px 0;"><i style="width:${Math.round(t.score * 100)}%;"></i></div>
            <div class="meta muted">${pct(t.score)} ${isRu ? 'освоение' : 'mastery'} · ${t.attempts} ${isRu ? 'ответов' : 'answered'} (${t.correct} ${isRu ? 'верно' : 'correct'})</div>
          </div>
        `).join('')}
      ` : `<p class="muted">${isRu ? 'Нет данных' : 'No data'}</p>`}
    </div>

    <div class="card">
      <h2>${isRu ? 'Недавние ошибки' : 'Recent mistakes'}</h2>
      ${(data.recentMistakes || []).length ? data.recentMistakes.map((item) => html`
        <div class="block">
          <div class="row"><b>${isRu ? tSkill(item.skill) : item.skill.replace(/_/g, ' ')}</b>
            <span class="muted">${new Date((item.at || 0) * 1000).toLocaleDateString(isRu ? 'ru-RU' : 'en-US')}</span></div>
          <div class="meta muted">${clip(item.question, 110)}</div>
          <div class="meta muted">${isRu ? `Ваш ответ: ${item.chosen ?? 'нет'} · верно: ${item.correctAnswer ?? '—'}` : `You chose ${item.chosen ?? 'nothing'} · correct: ${item.correctAnswer ?? '—'}`}</div>
        </div>`).join('') : `<p class="muted">${isRu ? 'Ошибок пока не зафиксировано.' : 'No mistakes recorded yet.'}</p>`}
    </div>`;

  app.querySelectorAll('[data-topic]').forEach((button) => {
    button.onclick = () => showTopicSetup(button.dataset.topic);
  });
  const openMocks = document.getElementById('open-mocks');
  if (openMocks) openMocks.onclick = showMocks;
  const buttons = [];
  if (weak) buttons.push({ label: isRu ? `Тренировать ${tTopic(weak.key)}` : `Drill ${weak.key}`, variant: 'primary', onClick: () => showTopicSetup(weak.key) });
  else buttons.push({ label: isRu ? 'Назад к плану' : 'Back to plan', variant: 'primary', onClick: loadHome });
  buttons.push(history.length
    ? { label: isRu ? 'Назад к плану' : 'Back to plan', onClick: loadHome }
    : { label: isRu ? 'Пройти пробный экзамен' : 'Take a mock test', onClick: showMocks });
  setActions(buttons);
}

async function showRoadmap() {
  setActiveNav('roadmap');
  const isRu = state.lang === 'ru';
  headerMeta.textContent = isRu ? 'Роадмап' : 'Roadmap';
  let data;
  try {
    data = await api('/api/roadmap');
  } catch (error) {
    // §7.5: the roadmap is a registered-student page in both gate cases.
    if (error.status === 403) return showPlanGate('registration');
    if (error.status === 409) return showPlanGate('no_data');
    throw error;
  }

  app.innerHTML = html`
    <!-- ROADMAP HERO HEADER -->
    <div style="margin-bottom: 16px;">
      <div class="row" style="align-items:flex-start;">
        <div>
          <h1 style="font-size:24px; font-weight:800; letter-spacing:-0.03em; color:var(--ink); margin:0 0 4px;">${isRu ? 'Персональный роадмап' : 'Personalized Roadmap'}</h1>
          <p class="muted" style="margin:0;">${isRu ? `Динамический маршрут подготовки к целевому баллу к дате ${data.examDate || 'экзамена'}.` : `Dynamic preparation path to your target score by ${data.examDate || 'exam day'}.`}</p>
        </div>
        <span class="pill free">${data.daysLeft}${isRu ? ' дн. до экзамена' : 'd to exam'}</span>
      </div>
    </div>

    <!-- RATIONALE CARD -->
    <div class="card" style="border-color: rgba(99, 102, 241, 0.3); background: linear-gradient(135deg, rgba(99, 102, 241, 0.12) 0%, rgba(139, 92, 246, 0.06) 100%);">
      <div class="row" style="margin-bottom: 6px;">
        <span class="label" style="margin:0; color:#A5B4FC;">${isRu ? 'Адаптивная стратегия' : 'Adaptive Strategy'}</span>
        <span class="muted" style="font-size:12.5px;">${data.dailyMinutes} ${isRu ? 'мин / день' : 'min / day'}</span>
      </div>
      <p style="color: #F9FAFB; font-size:14.5px; margin:0 0 8px; line-height:1.5; font-weight:500;">
        ${data.rationale}
      </p>
      <p class="muted" style="font-size:12.5px; margin:0;">
        ${isRu ? 'Автоматически перестраивается на основе последних ответов. Пропущенные дни корректируют будущие недели, исключая перегрузку.' : 'Rebuilt automatically from your latest attempts. Missed days adjust future weeks so you never get overwhelmed.'}
      </p>
    </div>

    <!-- WHY EVERY MODULE GETS ITS WEEKS (ТЗ §7.3) -->
    ${(data.topicPlan || []).length ? html`
      <div class="card">
        <h2 style="font-size:16px; font-weight:700; margin:0 0 10px;">${isRu ? 'Распределение недель по темам' : 'Where the weeks go'}</h2>
        <p class="muted" style="margin-bottom:14px; font-size:13px;">${isRu ? 'Сначала вес темы на экзамене, затем текущая точность решения — каждая тема обоснована:' : 'Exam weight first, then how far your own accuracy still is from the target — every module explains its slot:'}</p>
        ${data.topicPlan.map((row) => {
          const sharePct = Math.max(6, Math.round(row.examShare));
          const topicName = isRu ? tTopic(row.topic) : row.topic;
          const statusLabel = isRu ? tStatus(row.status) : row.statusLabel;
          return html`
            <div class="block" style="border-top:1px solid var(--line); padding-top:10px; margin-top:10px;">
              <div class="row">
                <b>${row.rank}. ${topicName}</b>
                ${statusPill(row.status, statusLabel)}
              </div>
              <div class="bar" style="margin:6px 0 4px;"><i style="width:${sharePct}%;"></i></div>
              <div class="meta muted" style="line-height:1.5;">${row.reason}</div>
              <div class="meta muted" style="display:flex; justify-content:space-between; font-size:12px;">
                <span>${isRu ? 'Вес темы (Exam weight):' : 'Exam weight:'} <b>~${Math.round(row.examShare)}% ${isRu ? 'экзамена' : 'of the paper'}</b></span>
                <span>${row.weeks ? `${Number(row.studyHours)} ${isRu ? 'ч запланировано' : 'h planned'}` : (isRu ? 'только повторение' : 'support only')}</span>
              </div>
            </div>`;
        }).join('')}
      </div>` : ''}

    <!-- WEEKLY TIMELINE SCHEDULE -->
    <div class="card">
      <h2 style="font-size:18px; font-weight:700; margin:0 0 14px;">${isRu ? 'Понедельный график' : 'Weekly Schedule'}</h2>
      ${(data.weeks || []).map((week, index) => {
        const isCurrent = index === 0;
        const focusTopic = isRu ? tTopic(week.focus) : week.focus;
        const supportTopics = (week.support || []).map(s => isRu ? tTopic(s) : s);
        return html`
          <div class="block" style="background:${isCurrent ? 'rgba(99, 102, 241, 0.08)' : 'transparent'}; border:${isCurrent ? '1px solid rgba(99, 102, 241, 0.3)' : 'none'}; border-radius:${isCurrent ? 'var(--radius)' : '0'}; padding:${isCurrent ? '14px' : '12px 0'}; margin-top:${isCurrent ? '12px' : '10px'};">
            <div class="row" style="margin-bottom:6px;">
              <div style="display:flex; align-items:center; gap:8px;">
                <b>${week.label}</b>
                ${isCurrent ? `<span class="pill free" style="font-size:11px; padding:2px 8px;">${isRu ? 'ТЕКУЩАЯ НЕДЕЛЯ' : 'CURRENT WEEK'}</span>` : ''}
              </div>
              <span class="muted" style="font-size:12.5px; font-weight:500;">${week.start} → ${week.end}</span>
            </div>

            <div style="font-size:15px; font-weight:700; color:var(--ink); margin-bottom:6px;">
              ${isRu ? 'Основной фокус:' : 'Primary Focus:'} <span style="color:#818CF8;">${focusTopic}</span>
            </div>

            <div class="meta muted" style="margin-bottom:4px;">
              🎯 ${isRu ? 'Цель недели:' : 'Target Goal:'} <b style="color:var(--ink);">${week.target}</b>
            </div>

            ${supportTopics.length ? html`
              <div class="meta muted">
                🔄 ${isRu ? 'Повторение:' : 'Supporting Review:'} ${supportTopics.join(', ')}
              </div>` : ''}

            <div class="meta muted" style="margin-top:6px; font-size:12px; color:var(--muted);">
              ⏱ ${isRu ? 'Нагрузка:' : 'Allocation:'} ${week.minutesPerDay} ${isRu ? 'мин/день' : 'min/day'} · ${week.minutesPerDay * 7} ${isRu ? 'мин всего' : 'min total'}
            </div>
          </div>`;
      }).join('')}
    </div>`;

  setActions([{ label: isRu ? 'Назад к плану' : 'Back to plan', variant: 'primary', onClick: loadHome }]);
}"""

src = replace_function(src, "const clip = (value, limit) => {", "/* ------------------------------------------------------------- boot */", progress_and_roadmap_code)
print("Updated showProgress and showRoadmap")

INDEX_FILE.write_text(src, encoding="utf-8")
print("Saved checkpoint 5 - All views fully bilingual!")
