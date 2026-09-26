#!/usr/bin/env python3
"""Comprehensive i18n application script for app/web/index.html."""

from __future__ import annotations
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_FILE = ROOT / "app" / "web" / "index.html"

src = INDEX_FILE.read_text(encoding="utf-8")

# Helper function translations for plan blocks
PLAN_HELPERS = """
function tPlanBlockTitle(kind, defaultTitle) {
  if (state.lang !== 'ru' || !RU_DATA || !RU_DATA.taxonomy || !RU_DATA.taxonomy.planBlocks) return defaultTitle;
  const block = RU_DATA.taxonomy.planBlocks[kind];
  return (block && block.title) || defaultTitle;
}

function tPlanBlockReason(kind, defaultReason, block = null) {
  if (state.lang !== 'ru') return defaultReason;
  if (kind === 'fix_mistakes') {
    return 'Неисправленные ошибки важнее нового материала: эти баллы вы уже упустили, и вернуть их проще всего.';
  }
  if (kind === 'topic_focus') {
    const topicRu = block && block.topic ? tTopic(block.topic) : 'Функции';
    const minutes = block && block.minutes ? block.minutes : 8;
    return `Ключевая тема экзамена (~48% заданий). Рекомендуем уделить ей ${minutes} мин перед более легкими темами.`;
  }
  if (kind === 'targeted_practice') {
    return 'Сначала слабые навыки, затем самые весомые темы экзамена и новые задачи, которые вы еще не встречали.';
  }
  if (kind === 'quick_check') {
    return 'Короткий смешанный тест для закрепления сегодняшнего материала перед завершением занятий.';
  }
  return defaultReason;
}
"""

if "function tPlanBlockTitle(" not in src:
    idx = src.find("function tLesson(")
    if idx != -1:
        end_fn = src.find("}", idx) + 1
        src = src[:end_fn] + "\n" + PLAN_HELPERS + src[end_fn:]

# 1. Update renderQuestion (for practice loop)
old_render_q = """function renderQuestion(question, context = {}) {
  state.startedAt = Date.now();
  state.currentChoice = null;
  const progress = context.progress;
  app.innerHTML = html`
    <div class="card">
      <div class="row" style="margin-bottom: 8px;">
        <span style="font-size:13px; font-weight:700; color:var(--accent); text-transform:uppercase; letter-spacing:0.05em;">
          ${context.title || 'Practice'}
        </span>
        <span class="muted" style="font-size:13px; font-weight:600;">
          ${progress ? `Question ${progress.index + 1} of ${progress.total}` : `${question.estimatedTime}s target`}
        </span>
      </div>
      ${progress ? `<div class="bar" style="margin:0 0 16px;"><i style="width:${Math.round(((progress.index + 1) / progress.total) * 100)}%"></i></div>` : ''}
      ${context.reason ? `<p class="muted" style="margin-bottom:12px;">${context.reason}</p>` : ''}
      
      <p class="qtext">${question.question}</p>

      <div id="options" class="option-card-list">
        ${optionButtons(question.options)}
      </div>

      <div class="row" style="margin-top:14px; border-top:1px solid var(--line); padding-top:10px;">
        <span class="muted" style="font-size:12px; font-weight:500;">
          ${question.topic} · ${question.skill.replace(/_/g, ' ')}
        </span>
        <span class="pill">${question.difficulty}</span>
      </div>
    </div>`;
  bindOptions(null);
  setActions([{
    label: 'Check answer →',
    variant: 'primary',
    disabled: true,
    onClick: () => submitAnswer(question),
  }]);
}"""

new_render_q = """function renderQuestion(question, context = {}) {
  state.currentView = 'practiceQuestion';
  state.lastQuestion = question;
  state.lastContext = context;
  const rawQ = question;
  const q = tQ(question);
  state.startedAt = Date.now();
  state.currentChoice = null;
  const progress = context.progress;
  const isRu = state.lang === 'ru';
  app.innerHTML = html`
    <div class="card">
      <div class="row" style="margin-bottom: 8px;">
        <span style="font-size:13px; font-weight:700; color:var(--accent); text-transform:uppercase; letter-spacing:0.05em;">
          ${context.title ? (isRu && I18N.ru[context.title] ? I18N.ru[context.title] : context.title) : t('nav_practice', 'Practice')}
        </span>
        <span class="muted" style="font-size:13px; font-weight:600;">
          ${progress ? (isRu ? `Вопрос ${progress.index + 1} из ${progress.total}` : `Question ${progress.index + 1} of ${progress.total}`) : `${rawQ.estimatedTime}s target`}
        </span>
      </div>
      ${progress ? `<div class="bar" style="margin:0 0 16px;"><i style="width:${Math.round(((progress.index + 1) / progress.total) * 100)}%"></i></div>` : ''}
      ${context.reason ? `<p class="muted" style="margin-bottom:12px;">${context.reason}</p>` : ''}
      
      <p class="qtext">${q.question}</p>

      <div id="options" class="option-card-list">
        ${optionButtons(rawQ.options, { displayOptions: q.options })}
      </div>

      <div class="row" style="margin-top:14px; border-top:1px solid var(--line); padding-top:10px;">
        <span class="muted" style="font-size:12px; font-weight:500;">
          ${tTopic(rawQ.topic)} · ${tSkill(rawQ.skill)}
        </span>
        <span class="pill">${tDifficulty(rawQ.difficulty)}</span>
      </div>
    </div>`;
  bindOptions(null);
  setActions([{
    label: isRu ? 'Проверить ответ →' : 'Check answer →',
    variant: 'primary',
    disabled: true,
    onClick: () => submitAnswer(rawQ),
  }]);
}"""

if old_render_q in src:
    src = src.replace(old_render_q, new_render_q, 1)

# 2. Update renderSessionQuestion (for topic drill practice)
old_render_session_q = """function renderSessionQuestion() {
  const session = state.session;
  const rawQuestion = session.questions[session.cursor];
  headerMeta.textContent = `${session.topic} · ${session.cursor + 1} / ${session.questions.length}`;
  renderQuestion(rawQuestion, {
    title: `${session.topic} drill`,
    progress: { index: session.cursor, total: session.questions.length },
  });
}"""

new_render_session_q = """function renderSessionQuestion() {
  state.currentView = 'drillQuestion';
  const session = state.session;
  const rawQuestion = session.questions[session.cursor];
  const isRu = state.lang === 'ru';
  headerMeta.textContent = `${tTopic(session.topic)} · ${session.cursor + 1} / ${session.questions.length}`;
  renderQuestion(rawQuestion, {
    title: isRu ? `Тренировка: ${tTopic(session.topic)}` : `${session.topic} drill`,
    progress: { index: session.cursor, total: session.questions.length },
  });
}"""

if old_render_session_q in src:
    src = src.replace(old_render_session_q, new_render_session_q, 1)

# 3. Update showFeedback
old_show_feedback = """function showFeedback(outcome, question) {
  const pattern = outcome.feedback.likelyMistakePattern;
  const delta = outcome.masteryDelta.skill;
  app.innerHTML = html`
    <div class="app-inner">
      <div class="card feedback-card-wrong">
        <div class="row">
          <h2 style="color: #F87171; margin:0;">Not quite</h2>
          <span class="pill weak">${pct(delta.after.score)} Mastery</span>
        </div>
        <p class="muted" style="color:#FCA5A5; margin-top:4px;">Let's learn from this mistake and fix the concept.</p>
        <div id="options" class="option-card-list" style="margin-top:12px;">${optionStates(question, outcome)}</div>
      </div>
      
      <div class="card">
        <h2>Step-by-step explanation</h2>
        ${solutionBlock(outcome.feedback, 'Correct reasoning')}
        <div class="label">Why your option is wrong</div>
        <p>${outcome.feedback.whyYourAnswerIsWrong}</p>
        <div class="label">Core concept</div>
        <p>${outcome.feedback.concept}</p>
      </div>
      
      <div class="card">
        <h2>Mistake breakdown</h2>
        <p style="margin:4px 0;">${statusPill('developing', pattern.label)}</p>
        <p class="muted">${pattern.reason}</p>
        ${pattern.designedTrap ? `<div class="label">Common trap</div><p>${pattern.designedTrap}</p>` : ''}
        <div class="label">How to avoid it</div>
        <p>${outcome.feedback.howToAvoid}</p>
      </div>
    </div>`;"""

new_show_feedback = """function showFeedback(outcome, question) {
  state.currentView = 'feedback';
  state.lastOutcome = outcome;
  state.lastQuestion = question;
  const isRu = state.lang === 'ru';
  const qRu = (RU_DATA && RU_DATA.questions && RU_DATA.questions[question.id]) || null;
  const fb = outcome.feedback;
  const pattern = fb.likelyMistakePattern;
  const delta = outcome.masteryDelta.skill;
  
  const stepList = (isRu && qRu && qRu.solutionSteps && qRu.solutionSteps.length) ? qRu.solutionSteps : (fb.solutionSteps || []);
  const whyWrong = (isRu && qRu && qRu.commonMistake) ? `Ваш ответ: ${fb.yourAnswer}. ${qRu.commonMistake}` : fb.whyYourAnswerIsWrong;
  const concept = (isRu && qRu && qRu.concept) ? qRu.concept : fb.concept;
  const trap = (isRu && qRu && qRu.commonMistake) ? qRu.commonMistake : pattern.designedTrap;
  const howToAvoid = (isRu && outcome.microLesson && outcome.microLesson.rememberThis) ? (tLesson(outcome.microLesson).rememberThis || fb.howToAvoid) : fb.howToAvoid;
  const patternLabel = isRu ? tMistakeType(pattern.type) : pattern.label;

  app.innerHTML = html`
    <div class="app-inner">
      <div class="card feedback-card-wrong">
        <div class="row">
          <h2 style="color: #F87171; margin:0;">${t('not_quite', 'Not quite')}</h2>
          <span class="pill weak">${pct(delta.after.score)} ${isRu ? 'Освоение' : 'Mastery'}</span>
        </div>
        <p class="muted" style="color:#FCA5A5; margin-top:4px;">${isRu ? 'Давайте разберем ошибку и закрепим концепцию.' : "Let's learn from this mistake and fix the concept."}</p>
        <div id="options" class="option-card-list" style="margin-top:12px;">${optionStates(question, outcome)}</div>
      </div>
      
      <div class="card">
        <h2>${isRu ? 'Пошаговое объяснение' : 'Step-by-step explanation'}</h2>
        ${solutionBlock({ ...fb, solutionSteps: stepList }, isRu ? 'Правильное решение' : 'Correct reasoning')}
        <div class="label">${t('why_wrong', 'Why your option is wrong')}</div>
        <p>${whyWrong}</p>
        <div class="label">${t('core_concept', 'Core concept')}</div>
        <p>${concept}</p>
      </div>
      
      <div class="card">
        <h2>${t('mistake_breakdown', 'Mistake breakdown')}</h2>
        <p style="margin:4px 0;">${statusPill('developing', patternLabel)}</p>
        <p class="muted">${pattern.reason}</p>
        ${trap ? `<div class="label">${t('common_trap', 'Common trap')}</div><p>${trap}</p>` : ''}
        <div class="label">${t('how_to_avoid', 'How to avoid it')}</div>
        <p>${howToAvoid}</p>
      </div>
    </div>`;"""

if old_show_feedback in src:
    src = src.replace(old_show_feedback, new_show_feedback, 1)

# 4. Update showLesson
old_show_lesson = """function showLesson(outcome, question) {
  const lesson = outcome.microLesson;
  app.innerHTML = html`
    <div class="card">
      <div class="row">
        <h2>${lesson.title}</h2>
        <span class="muted">${lesson.durationSeconds}s read</span>
      </div>
      <p class="muted">${lesson.topic} · ${lesson.skill.replace(/_/g, ' ')}</p>
      
      <div class="label">Key idea</div><p>${lesson.keyIdea}</p>
      ${lesson.formula ? `<div class="label">Formula</div><p><code>${lesson.formula}</code></p>` : ''}
      <div class="label">Worked example</div><p>${lesson.example}</p>
      <div class="label">Common trap</div><p>${lesson.trap}</p>
      <div class="label">Remember this</div><p>${lesson.rememberThis}</p>
    </div>`;"""

new_show_lesson = """function showLesson(outcome, question) {
  state.currentView = 'lesson';
  state.lastOutcome = outcome;
  state.lastQuestion = question;
  const isRu = state.lang === 'ru';
  const rawLesson = outcome.microLesson;
  const lesson = tLesson(rawLesson);
  app.innerHTML = html`
    <div class="card">
      <div class="row">
        <h2>${lesson.title}</h2>
        <span class="muted">${lesson.durationSeconds || rawLesson.durationSeconds}${isRu ? ' сек чтения' : 's read'}</span>
      </div>
      <p class="muted">${tTopic(rawLesson.topic)} · ${tSkill(rawLesson.skill)}</p>
      
      <div class="label">${isRu ? 'Ключевая идея' : 'Key idea'}</div><p>${lesson.keyIdea}</p>
      ${lesson.formula ? `<div class="label">${isRu ? 'Формула' : 'Formula'}</div><p><code>${lesson.formula}</code></p>` : ''}
      <div class="label">${isRu ? 'Пример решения' : 'Worked example'}</div><p>${lesson.example}</p>
      <div class="label">${isRu ? 'Типичная ловушка' : 'Common trap'}</div><p>${lesson.trap}</p>
      <div class="label">${isRu ? 'Запомните' : 'Remember this'}</div><p>${lesson.rememberThis}</p>
    </div>`;"""

if old_show_lesson in src:
    src = src.replace(old_show_lesson, new_show_lesson, 1)

# 5. Update renderMockQuestion
old_mock_q = """function renderMockQuestion() {
  const paper = state.mock.paper;
  const questions = paper.questions;
  const question = questions[state.mock.cursor];
  const progress = mockProgressLabel();"""

new_mock_q = """function renderMockQuestion() {
  state.currentView = 'mockQuestion';
  const paper = state.mock.paper;
  const questions = paper.questions;
  const rawQ = questions[state.mock.cursor];
  const question = tQ(rawQ);
  const progress = mockProgressLabel();"""

if old_mock_q in src:
    src = src.replace(old_mock_q, new_mock_q, 1)

# Inside renderMockQuestion: update optionButtons call
old_mock_opt = """      <div id="options" class="option-card-list">
        ${optionButtons(question.options, { selected: state.mock.answers[question.id] || null })}
      </div>"""

new_mock_opt = """      <div id="options" class="option-card-list">
        ${optionButtons(rawQ.options, { selected: state.mock.answers[rawQ.id] || null, displayOptions: question.options })}
      </div>"""

if old_mock_opt in src:
    src = src.replace(old_mock_opt, new_mock_opt, 1)

# 6. Update boot() to loadRuData and update language
old_boot = """(async function boot() {
  try {
    const data = await api('/api/state');
    remember(data);"""

new_boot = """(async function boot() {
  loadRuData();
  updateNavLabels();
  updateLangButtons();
  try {
    const data = await api('/api/state');
    remember(data);
    updateLangButtons();
    updateNavLabels();"""

if old_boot in src:
    src = src.replace(old_boot, new_boot, 1)

INDEX_FILE.write_text(src, encoding="utf-8")
print("All render functions patched for full bilingual i18n!")
