#!/usr/bin/env python3
"""Surgically update index.html render functions for full bilingual English <-> Russian support."""

from __future__ import annotations
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_FILE = ROOT / "app" / "web" / "index.html"

src = INDEX_FILE.read_text(encoding="utf-8")

# 1. Update landing-nav in showLanding to include language button and translated nav items
old_landing_nav = """      <div class="nav-actions">
        ${state.account || (state.session && state.profile) ? `
          <button class="primary" style="width:auto; margin:0; padding:7px 18px; font-size:13.5px;" onclick="loadHome()">Today's Plan →</button>
        ` : `
          <button class="ghost" style="width:auto; margin:0; padding:7px 14px; font-size:13.5px;" onclick="showAuth('login')">Log in</button>
          <button class="primary" style="width:auto; margin:0; padding:7px 18px; font-size:13.5px;" onclick="startFreeDiagnosticLanding()">Start free →</button>
        `}
      </div>"""

new_landing_nav = """      <div class="nav-actions">
        <button type="button" class="lang-toggle-btn" onclick="toggleLanguage()" title="Switch language">
          <span class="lang-globe">🌐</span> <span class="lang-btn-text">${state.lang === 'ru' ? 'EN' : 'RU'}</span>
        </button>
        ${state.account || (state.session && state.profile) ? `
          <button class="primary" style="width:auto; margin:0; padding:7px 18px; font-size:13.5px;" onclick="loadHome()">${t('btn_todays_plan', "Today's Plan →")}</button>
        ` : `
          <button class="ghost" style="width:auto; margin:0; padding:7px 14px; font-size:13.5px;" onclick="showAuth('login')">${t('btn_login', 'Log in')}</button>
          <button class="primary" style="width:auto; margin:0; padding:7px 18px; font-size:13.5px;" onclick="startFreeDiagnosticLanding()">${t('btn_start_free', 'Start free →')}</button>
        `}
      </div>"""

if old_landing_nav in src:
    src = src.replace(old_landing_nav, new_landing_nav, 1)

# 2. Update landing hero text to use t()
src = src.replace(
    '<div class="landing-hero-badge">⚡ Intelligent CSCA Preparation</div>',
    '<div class="landing-hero-badge">${t(\'hero_badge\', \'⚡ Intelligent CSCA Preparation\')}</div>',
    1
)
src = src.replace(
    '<h1>Never wonder what to study next for your CSCA exam.</h1>',
    '<h1>${t(\'hero_title\', \'Never wonder what to study next for your CSCA exam.\')}</h1>',
    1
)
src = src.replace(
    '<p>Master every exam topic with personalized daily plans, independent topic drills, and a mistake-to-learning loop that turns wrong answers into score improvements.</p>',
    '<p>${t(\'hero_desc\', \'Master every exam topic with personalized daily plans, independent topic drills, and a mistake-to-learning loop that turns wrong answers into score improvements.\')}</p>',
    1
)
src = src.replace(
    'Start free practice →\n          </button>',
    '${t(\'start_free_practice\', \'Start free practice →\')}\n          </button>',
    1
)
src = src.replace(
    'Take free diagnostic test\n          </button>',
    '${t(\'take_free_diagnostic\', \'Take free diagnostic test\')}\n          </button>',
    1
)
src = src.replace('<span>✓ No credit card required</span>', '<span>${t(\'trust_no_card\', \'✓ No credit card required\')}</span>', 1)
src = src.replace('<span>✓ Instant guest access</span>', '<span>${t(\'trust_guest\', \'✓ Instant guest access\')}</span>', 1)
src = src.replace('<span>✓ Full syllabus coverage</span>', '<span>${t(\'trust_syllabus\', \'✓ Full syllabus coverage\')}</span>', 1)
src = src.replace('<span>✓ Deterministic guidance</span>', '<span>${t(\'trust_guidance\', \'✓ Deterministic guidance\')}</span>', 1)

# 3. Update hero preview card in showLanding
src = src.replace(
    '<span style="font-size:12px; font-weight:700; color:#A5B4FC; text-transform:uppercase; letter-spacing:0.04em;">Interactive Practice Drill</span>',
    '<span style="font-size:12px; font-weight:700; color:#A5B4FC; text-transform:uppercase; letter-spacing:0.04em;">${t(\'preview_drill\', \'Interactive Practice Drill\')}</span>',
    1
)
src = src.replace(
    'Module: Functions · Domain and range',
    '${t(\'preview_module\', \'Module: Functions · Domain and range\')}',
    1
)
src = src.replace(
    'The domain of the function f(x) = √(9 − x²) / (x + 2) is ( ).',
    '${state.lang === \'ru\' ? \'Область определения функции f(x) = √(9 − x²) / (x + 2) равна ( ).\' : \'The domain of the function f(x) = √(9 − x²) / (x + 2) is ( ).\'}',
    1
)
src = src.replace(
    'Tap an answer to see instant analysis',
    '${t(\'preview_tap\', \'Tap an answer to see instant analysis\')}',
    1
)
src = src.replace(
    'Open full drill →\n          </button>',
    '${t(\'preview_open\', \'Open full drill →\')}\n          </button>',
    1
)

# 4. Update handleHeroPreviewPick feedback
old_hero_pick = """  if (isCorrect) {
    button.classList.add('correct');
    feedback.style.display = 'block';
    feedback.innerHTML = `
      <div style="color:var(--success); font-weight:700; margin-bottom:4px;">✓ Correct! Option B</div>
      <div style="color:var(--muted); font-size:12.5px;">
        The square root needs 9 − x² ≥ 0, so −3 ≤ x ≤ 3. The denominator forbids x = −2, so −2 is removed: [−3, −2) ∪ (−2, 3].
      </div>`;
  } else {
    button.classList.add('wrong');
    if (correctOption) correctOption.classList.add('correct');
    feedback.style.display = 'block';
    feedback.innerHTML = `
      <div style="color:#F87171; font-weight:700; margin-bottom:4px;">✕ Incorrect (Option ${option})</div>
      <div style="color:var(--muted); font-size:12.5px;">
        Common trap: using only 9 − x² ≥ 0 and keeping x = −2, which would make the denominator zero. Remove it: <b>B ([−3, −2) ∪ (−2, 3])</b>. In Exam Ace, this unlocks a 60s micro-lesson and a twin question on the same pattern.
      </div>`;
  }"""

new_hero_pick = """  const isRu = state.lang === 'ru';
  if (isCorrect) {
    button.classList.add('correct');
    feedback.style.display = 'block';
    feedback.innerHTML = `
      <div style="color:var(--success); font-weight:700; margin-bottom:4px;">${isRu ? '✓ Верно! Вариант B' : '✓ Correct! Option B'}</div>
      <div style="color:var(--muted); font-size:12.5px;">
        ${isRu ? 'Подкоренное выражение требует 9 − x² ≥ 0, поэтому −3 ≤ x ≤ 3. Знаменатель запрещает x = −2, поэтому −2 исключается: [−3, −2) ∪ (−2, 3].' : 'The square root needs 9 − x² ≥ 0, so −3 ≤ x ≤ 3. The denominator forbids x = −2, so −2 is removed: [−3, −2) ∪ (−2, 3].'}
      </div>`;
  } else {
    button.classList.add('wrong');
    if (correctOption) correctOption.classList.add('correct');
    feedback.style.display = 'block';
    feedback.innerHTML = `
      <div style="color:#F87171; font-weight:700; margin-bottom:4px;">${isRu ? `✕ Неверно (Вариант ${option})` : `✕ Incorrect (Option ${option})`}</div>
      <div style="color:var(--muted); font-size:12.5px;">
        ${isRu ? 'Типичная ловушка: учесть только 9 − x² ≥ 0 и забыть про знаменатель при x = −2, что обращает знаменатель в ноль. Исключаем его: <b>B ([−3, −2) ∪ (−2, 3])</b>. В Exam Ace после этого открывается 60-секундный микроурок и похожая задача-близнец.' : 'Common trap: using only 9 − x² ≥ 0 and keeping x = −2, which would make the denominator zero. Remove it: <b>B ([−3, −2) ∪ (−2, 3])</b>. In Exam Ace, this unlocks a 60s micro-lesson and a twin question on the same pattern.'}
      </div>`;
  }"""

if old_hero_pick in src:
    src = src.replace(old_hero_pick, new_hero_pick, 1)

# 5. Update optionButtons signature to accept displayOptions
old_opt_btn = "function optionButtons(options, { states = null, selected = null } = {}) {"
new_opt_btn = """function optionButtons(options, { states = null, selected = null, displayOptions = null } = {}) {
  return options.map((option, index) => {
    const classes = ['option-btn'];
    if (states) {
      if (option === states.correct) classes.push('correct');
      else if (option === states.chosen) classes.push('wrong');
    } else if (option === selected) {
      classes.push('selected');
    }
    const off = states ? ' disabled' : '';
    const label = (displayOptions && displayOptions[index]) ? displayOptions[index] : option;
    return `<button class="${classes.join(' ')}" data-value="${option}"${off}>
      <span class="option-badge">${String.fromCharCode(65 + index)}</span>
      <span>${label}</span>
    </button>`;
  }).join('');
}"""

# Find optionButtons declaration
start = src.find("function optionButtons(")
if start != -1:
    end = src.find("function bindOptions(", start)
    src = src[:start] + new_opt_btn + "\n\n" + src[end:]

# 6. Update optionStates helper
old_option_states = """function optionStates(question, outcome) {
  return optionButtons(question.options, {
    states: { correct: outcome.correctAnswer, chosen: outcome.chosen },
  });
}"""

new_option_states = """function optionStates(question, outcome) {
  const trans = tQ(question);
  return optionButtons(question.options, {
    states: { correct: outcome.correctAnswer, chosen: outcome.chosen },
    displayOptions: trans ? trans.options : null,
  });
}"""

if old_option_states in src:
    src = src.replace(old_option_states, new_option_states, 1)

# 7. Update renderDiagnosticQuestion to translate question and options
old_diag_render = """function renderDiagnosticQuestion() {
  const questions = state.diagnostic.questions;
  const question = questions[state.cursor];
  state.startedAt = Date.now();
  state.currentChoice = null;
  const progress = (state.cursor / questions.length) * 100;
  app.innerHTML = html`
    <div class="card">
      <div class="row"><h2>Diagnostic</h2><span class="muted">${state.cursor + 1} / ${questions.length}</span></div>
      <div class="bar"><i style="width:${progress}%"></i></div>
      <p class="qtext">${question.question}</p>
      <div id="options" class="option-card-list">
        ${optionButtons(question.options)}
      </div>
      <p class="muted">${question.topic} · ${question.skill.replace(/_/g, ' ')} · ${question.difficulty}</p>
    </div>`;
  bindOptions();
  setActions([{ label: state.cursor + 1 === questions.length ? 'Finish diagnostic' : 'Next', variant: 'primary', disabled: true, onClick: nextDiagnosticQuestion }]);
}"""

new_diag_render = """function renderDiagnosticQuestion() {
  state.currentView = 'diagnostic';
  const questions = state.diagnostic.questions;
  const rawQ = questions[state.cursor];
  const question = tQ(rawQ);
  state.startedAt = Date.now();
  state.currentChoice = null;
  const progress = (state.cursor / questions.length) * 100;
  app.innerHTML = html`
    <div class="card">
      <div class="row"><h2>${t('diagnostic_title', 'Diagnostic')}</h2><span class="muted">${state.cursor + 1} / ${questions.length}</span></div>
      <div class="bar"><i style="width:${progress}%"></i></div>
      <p class="qtext">${question.question}</p>
      <div id="options" class="option-card-list">
        ${optionButtons(rawQ.options, { displayOptions: question.options })}
      </div>
      <p class="muted">${tTopic(rawQ.topic)} · ${tSkill(rawQ.skill)} · ${tDifficulty(rawQ.difficulty)}</p>
    </div>`;
  bindOptions();
  setActions([{ label: state.cursor + 1 === questions.length ? t('finish_diagnostic', 'Finish diagnostic') : t('next', 'Next'), variant: 'primary', disabled: true, onClick: nextDiagnosticQuestion }]);
}"""

if old_diag_render in src:
    src = src.replace(old_diag_render, new_diag_render, 1)

INDEX_FILE.write_text(src, encoding="utf-8")
print("Functions patched successfully.")
