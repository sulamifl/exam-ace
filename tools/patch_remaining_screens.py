#!/usr/bin/env python3
"""Patch all remaining screens to be completely bilingual (Russian/English)."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_FILE = ROOT / "app" / "web" / "index.html"
src = INDEX_FILE.read_text(encoding="utf-8")

def replace_function(src_text: str, fn_signature: str, next_signature: str, new_code: str) -> str:
    start = src_text.find(fn_signature)
    assert start != -1, f"Signature '{fn_signature}' not found"
    end = src_text.find(next_signature, start)
    assert end != -1, f"Next signature '{next_signature}' not found after '{fn_signature}'"
    return src_text[:start] + new_code + "\n\n" + src_text[end:]

# ------------------------------------------------------------------------------
# 5. showResults
# ------------------------------------------------------------------------------
results_code = """function showResults(data) {
  state.currentView = 'results';
  state.lastResults = data;
  const result = data.result;
  const isRu = state.lang === 'ru';
  headerMeta.textContent = `${result.daysLeft} ${isRu ? 'дней до экзамена' : 'days to exam'}`;
  app.innerHTML = html`
    <div class="card">
      <div class="row">
        <div><div class="label">${isRu ? 'Ориентировочный балл' : 'Estimated score'}</div><div class="big">${result.estimatedScore}</div></div>
        <div style="text-align:right"><div class="label">${isRu ? 'Целевой балл' : 'Target'}</div><div class="big">${result.targetScore}</div></div>
      </div>
      <p class="muted">${isRu ? 'Отставание от цели:' : 'Gap to target:'} <b>${result.gap > 0 ? result.gap : (isRu ? 'в графике' : 'on target')}</b> ·
        ${result.levelDescription}</p>
    </div>
    <div class="card">
      <h2>${isRu ? 'Интенсивность занятий' : 'Study intensity'}</h2>
      <p>${result.recommendedIntensity}</p>
      <p class="muted">${result.recommendedMinutes} ${isRu ? 'мин в день для достижения цели.' : 'min per day keeps you on track.'}</p>
    </div>
    <div class="card">
      <h2>${isRu ? 'Что исправить в первую очередь' : 'What to fix first'}</h2>
      ${result.weakTopics.map((topic) => html`
        <div class="block">
          <div class="row"><b>${isRu ? tTopic(topic.topic) : topic.topic}</b>${statusPill(topic.status, isRu ? tStatus(topic.status) : topic.statusLabel)}</div>
          <div class="meta muted">${pct(topic.score)} ${isRu ? 'точность' : 'weighted accuracy'} · ${topic.attempts} ${isRu ? 'вопросов в диагностике' : 'questions in the diagnostic'}</div>
        </div>`).join('')}
    </div>
    ${data.plan ? html`
    <div class="card">
      <h2>${isRu ? 'План подготовки (превью)' : 'Roadmap preview'}</h2>
      ${(result.roadmapPreview || []).map((week) => html`
        <div class="block">
          <div class="row"><b>${week.label}</b><span class="muted">${week.start} → ${week.end}</span></div>
          <div class="meta muted">${isRu ? 'Фокус:' : 'Focus:'} ${isRu ? tTopic(week.focus) : week.focus} · ${isRu ? 'Цель:' : 'Target:'} ${week.target}</div>
        </div>`).join('')}
    </div>
    <div class="card">
      <h2>${isRu ? `План на сегодня — ${data.plan.totalMinutes} мин` : `Today's plan — ${data.plan.totalMinutes} min`}</h2>
      ${data.plan.blocks.map((block) => html`
        <div class="block">
          <div class="row"><b>${tPlanBlockTitle(block.kind, block.title)}</b><span class="muted">${block.minutes} ${isRu ? 'мин' : 'min'}</span></div>
          <div class="meta muted">${tPlanBlockReason(block.kind, block.reason, block)}</div>
        </div>`).join('')}
    </div>`
    : html`
    <div class="card" style="border-color: rgba(99, 102, 241, 0.35);">
      <div class="row" style="margin-bottom:6px;">
        <span class="label" style="margin:0; color:#A5B4FC;">${isRu ? 'Ваш текущий результат сохранен' : 'Your score above is yours either way'}</span>
      </div>
      <h2>${isRu ? 'Сохранить роадмап' : 'Keep the roadmap'}</h2>
      <p class="muted" style="margin:0 0 12px;">
        ${isRu
          ? `Понедельный роадмап и план на сегодня формируются для учеников с бесплатным аккаунтом. Зарегистрируйтесь, и мы распишем оставшиеся ${result.daysLeft} дней до экзамена по темам.`
          : `The week-by-week roadmap and today's plan are built for students with a free account. Sign up and we lay out the ${result.daysLeft} days left before the exam, module by module.`}
      </p>
      <button class="primary" style="width:auto; margin:0;" onclick="showAuth('signup')">${isRu ? 'Создать бесплатный аккаунт' : 'Create a free account'}</button>
    </div>`}`;
  setActions([data.plan
    ? { label: isRu ? 'Начать план на сегодня' : 'Start today’s plan', variant: 'primary', onClick: loadHome }
    : { label: isRu ? 'Тренироваться без аккаунта' : 'Practise without an account', variant: 'primary', onClick: showTopics }]);
}"""

src = replace_function(src, "function showResults(data) {", "function showPlanGate(gate) {", results_code)
print("Updated showResults")

# ------------------------------------------------------------------------------
# 6. showPlanGate
# ------------------------------------------------------------------------------
plan_gate_code = """function showPlanGate(gate) {
  state.currentView = 'planGate';
  state.lastGate = gate;
  const isRu = state.lang === 'ru';
  // §7.5: the diagnostic, practice and mocks stay open; personalisation does not.
  const registration = gate === 'registration';
  setActiveNav('home');
  headerMeta.textContent = registration ? (isRu ? 'Ваш план' : 'Your plan') : (isRu ? 'Почти готово' : 'Almost there');
  app.innerHTML = html`
    <div class="card" style="border-color: rgba(99, 102, 241, 0.35); background: linear-gradient(135deg, rgba(99, 102, 241, 0.12) 0%, rgba(139, 92, 246, 0.06) 100%);">
      <div style="font-size:26px; margin-bottom:6px;">${registration ? '🗺️' : '🎯'}</div>
      <h1 style="font-size:22px; font-weight:800; margin:0 0 8px; color:var(--ink);">
        ${registration
          ? (isRu ? 'Персональный план доступен с бесплатным аккаунтом' : 'Your study plan starts with a free account')
          : (isRu ? 'Ответьте на один вопрос, и план готов' : 'One answer and your plan is ready')}
      </h1>
      <p class="muted" style="margin:0 0 14px; line-height:1.55;">
        ${registration
          ? (isRu
            ? 'Роадмап и план на сегодня подстраиваются под ваши ответы — они персональные, поэтому требуют аккаунта. Всё остальное доступно сразу: диагностика, практика и оба пробных экзамена.'
            : 'The roadmap and today’s plan follow your own answers — they are personal, so they need a student account to follow. Everything else works right now: the diagnostic, practice and both mock papers.')
          : (isRu
            ? 'Роадмап и план на сегодня строятся на истории ответов, но вы пока не ответили ни на один вопрос. Решите первую задачу (~1 мин), и обе страницы откроются.'
            : 'The roadmap and today’s plan are built from your answer history, and there is nothing in it yet. Answer the first question — about a minute — and both pages appear.')}
      </p>
      <div class="block" style="border-top:1px solid var(--line); padding-top:12px;">
        <div class="meta muted" style="margin-bottom:6px;"><b>${isRu ? 'Что открывает аккаунт' : 'What opens up'}</b></div>
        <div class="meta muted">· ${isRu ? 'Понедельный роадмап с учетом веса каждого модуля' : 'Week-by-week roadmap with the exam weight of every module'}</div>
        <div class="meta muted">· ${registration
          ? (isRu ? 'План на сегодня: фиксированный объем задач по времени' : 'Today’s plan: a fixed daily budget of tasks you can finish')
          : (isRu ? 'План на сегодня: разбит на задачи под выбранное время' : 'Today’s plan: broken into tasks that fit your daily minutes')}</div>
        <div class="meta muted">· ${isRu ? 'Умный перенос пропущенных дней без накопления долгов' : 'Missed days that shift the rest of the plan instead of piling up'}</div>
      </div>
      <div class="row" style="margin-top:14px; gap:8px; flex-wrap:wrap;">
        <button class="primary" style="width:auto; margin:0;" onclick="${registration ? "showAuth('signup')" : 'showTopics()'}">
          ${registration ? (isRu ? 'Создать бесплатный аккаунт' : 'Create a free account') : (isRu ? 'Ответить на первый вопрос →' : 'Answer the first question →')}
        </button>
        ${registration ? html`
          <button class="ghost" style="width:auto; margin:0;" onclick="showAuth('login')">${isRu ? 'У меня уже есть аккаунт' : 'I already have an account'}</button>
          <button class="ghost" style="width:auto; margin:0;" onclick="showTopics()">${isRu ? 'Тренироваться без аккаунта' : 'Practise without an account'}</button>`
        : html`
          <button class="ghost" style="width:auto; margin:0;" onclick="showMocks()">${isRu ? 'Пройти полный пробный экзамен' : 'Take a full mock paper instead'}</button>`}
      </div>
    </div>`;
  setActions([{ label: isRu ? 'Вернуться в начало' : 'Back to the start', variant: 'ghost', onClick: showLanding }]);
}"""

src = replace_function(src, "function showPlanGate(gate) {", "function formatPlanDate(isoDateStr) {", plan_gate_code)
print("Updated showPlanGate")

# ------------------------------------------------------------------------------
# 7. loadHome helpers & loadHome
# ------------------------------------------------------------------------------
home_code = """function formatPlanDate(isoDateStr, isRu = false) {
  const locale = isRu ? 'ru-RU' : 'en-US';
  if (!isoDateStr) {
    return new Date().toLocaleDateString(locale, { month: 'long', day: 'numeric' });
  }
  const parts = isoDateStr.split('-').map(Number);
  if (parts.length === 3) {
    const d = new Date(parts[0], parts[1] - 1, parts[2]);
    return d.toLocaleDateString(locale, { month: 'long', day: 'numeric' });
  }
  return isoDateStr;
}

function taskTypeLabel(kind, isRu = false) {
  if (isRu) {
    switch (kind) {
      case 'fix_mistakes': return 'Разбор ошибок';
      case 'topic_focus': return 'Изучение темы';
      case 'targeted_practice': return 'Практика';
      case 'quick_check': return 'Быстрый тест';
      default: return 'Практика';
    }
  }
  switch (kind) {
    case 'fix_mistakes': return 'Review Mistakes';
    case 'topic_focus': return 'Topic Learn';
    case 'targeted_practice': return 'Practice';
    case 'quick_check': return 'Quick Check';
    default: return 'Practice';
  }
}

async function loadHome() {
  state.currentView = 'home';
  state.retry = loadHome;
  const data = await api('/api/state');
  remember(data);
  if (data.stage === 'landing') return showLanding();
  if (data.stage === 'onboarding') return showOnboarding();
  setActiveNav('home');
  const isRu = state.lang === 'ru';

  // §7.5: no account (403-shaped gate) or an account with no answers yet (409).
  if (data.planGate) return showPlanGate(data.planGate);

  const plan = data.plan;
  const mastery = data.mastery;
  const topics = Object.values(mastery.topics || {});
  const weakest = topics.filter((topic) => topic.attempts).sort((a, b) => a.score - b.score)[0];
  headerMeta.textContent = `${data.daysLeft} ${isRu ? 'дней до экзамена' : 'days to exam'}`;

  const draft = data.mockDraft;

  const totalTasks = plan.blocks.length;
  const completedTasks = plan.blocks.filter((b) => b.done).length;
  const nextTaskIndex = plan.blocks.findIndex((b) => !b.done);
  const isAllCompleted = completedTasks === totalTasks && totalTasks > 0;
  const completedMinutes = plan.blocks.filter((b) => b.done).reduce((acc, b) => acc + b.minutes, 0);
  const planDateFormatted = formatPlanDate(plan.date, isRu);
  const progressPct = totalTasks ? Math.round((completedTasks / totalTasks) * 100) : 0;

  let motivationQuote = isRu ? "Вы уверенно двигаетесь вперед. Сосредоточимся на целях сегодняшнего дня." : "You're making progress. Let's focus on today's goals.";
  if (isAllCompleted) {
    motivationQuote = isRu ? "План на сегодня выполнен! Отличная работа и регулярность." : "Today's plan is complete! Excellent work staying consistent.";
  } else if (completedTasks > 0) {
    motivationQuote = isRu ? "Отличный темп. Давайте закончим оставшиеся задачи на сегодня." : "Great momentum so far. Let's finish the remaining tasks for today.";
  } else {
    motivationQuote = isRu ? "Ваш персональный план на сегодня готов. Четкие структурированные цели." : "Your personalized daily plan is ready. Clear, structured goals for today.";
  }

  let primaryCtaLabel = isRu ? "Начать план на сегодня →" : "Start today's plan →";
  let primaryCtaAction = startNext;
  if (isAllCompleted) {
    primaryCtaLabel = isRu ? "Посмотреть прогресс →" : "Review today's progress →";
    primaryCtaAction = showProgress;
  } else if (completedTasks > 0) {
    primaryCtaLabel = isRu ? "Продолжить учебу →" : "Continue studying →";
    primaryCtaAction = startNext;
  }

  app.innerHTML = html`
    ${draft ? html`
      <div class="card feedback-card-warning" style="margin-bottom:16px;">
        <div class="row">
          <b style="color:var(--warning);">${isRu ? 'Экзамен не завершен' : 'Mock in progress'} · ${draft.title}</b>
          <span class="${draft.expired ? 'note-error' : 'muted'}">${draft.expired
            ? (isRu ? 'время истекло' : 'time ran out')
            : (isRu ? `осталось ${clockLabel(draft.secondsLeft)}` : `${clockLabel(draft.secondsLeft)} left`)}</span>
        </div>
        <div class="meta muted" style="color:#FBBF24;">${draft.answered} ${isRu ? 'из' : 'of'} ${draft.total} ${isRu ? 'отвечено' : 'answered'} · ${draft.expired
          ? (isRu ? 'время вышло — отправьте работу или сбросьте' : 'the hour is over — submit what you have or drop it')
          : (isRu ? 'таймер продолжал идти, пока вы отсутствовали' : 'the clock kept running while you were away')}</div>
        <div class="row" style="margin-top:10px; gap:8px;">
          <button class="primary" style="margin:0;" onclick="startMock('${draft.paperId}')">
            ${draft.expired ? (isRu ? 'Завершить сейчас' : 'Finish it now') : (isRu ? 'Продолжить тест' : 'Resume mock')}
          </button>
          <button class="ghost" style="margin:0; width:auto; border:1px solid rgba(245, 158, 11, 0.4);" onclick="discardMockDraft('${draft.paperId}', loadHome)">${isRu ? 'Сбросить' : 'Discard'}</button>
        </div>
      </div>` : ''}

    <!-- DAILY PLAN HEADER CONTEXT -->
    <div class="daily-plan-header">
      <div class="title-row">
        <div>
          <h1>${isRu ? 'План на сегодня' : "Today's Plan"}</h1>
          <div class="sub-context">${planDateFormatted} · ${plan.totalMinutes} ${isRu ? 'мин' : 'min'} · ${totalTasks} ${isRu ? 'задач' : 'tasks'}</div>
        </div>
        <span class="pill free">${data.daysLeft}${isRu ? ' дн. до экзамена' : 'd to exam'}</span>
      </div>

      <div class="motivation-quote">${motivationQuote}</div>

      <!-- PROGRESS BAR & TIME COMPLETED -->
      <div class="progress-summary">
        <div class="progress-labels">
          <span>${completedTasks} ${isRu ? 'из' : 'of'} ${totalTasks} ${isRu ? 'выполнено' : 'completed'}</span>
          <span>${completedMinutes} / ${plan.totalMinutes} ${isRu ? 'мин' : 'min'}</span>
        </div>
        <div class="bar" style="margin: 4px 0 0;"><i style="width: ${progressPct}%;"></i></div>
      </div>
    </div>

    <!-- MAIN TASK LIST -->
    <div class="task-list">
      ${isAllCompleted ? html`
        <div class="card" style="border-color: rgba(16, 185, 129, 0.4); background: rgba(16, 185, 129, 0.12); text-align: center; padding: 24px;">
          <div style="font-size: 28px; margin-bottom: 6px; color: #34D399;">✓</div>
          <h2 style="color: #34D399; font-size: 20px; font-weight: 800; margin: 0 0 4px;">${isRu ? 'План на сегодня выполнен!' : "Today's plan complete!"}</h2>
          <p class="muted" style="color: #A7F3D0; margin: 0 0 16px; font-size: 14px;">
            ${plan.totalMinutes} ${isRu ? 'минут занятий' : 'minutes studied'} · ${completedTasks} ${isRu ? 'задач выполнено сегодня' : 'tasks completed today'}
          </p>
          <div style="display: flex; gap: 8px; justify-content: center; flex-wrap: wrap;">
            <button class="primary" style="width: auto; margin: 0;" onclick="showProgress()">${isRu ? 'Посмотреть прогресс' : 'Review progress'}</button>
            <button class="ghost" style="width: auto; margin: 0; background: #131927; border-color: rgba(16, 185, 129, 0.4); color: #34D399;" onclick="showTopics()">${isRu ? 'Дополнительная тренировка' : 'Extra topic drill'}</button>
          </div>
        </div>
      ` : ''}

      ${plan.blocks.map((block, index) => {
        const isActive = !block.done && index === nextTaskIndex;
        const numStr = String(index + 1).padStart(2, '0');
        const cardClass = block.done ? 'task-card task-done' : (isActive ? 'task-card task-active' : 'task-card');
        const topicOrTitle = block.topic ? (isRu ? tTopic(block.topic) : block.topic) : tPlanBlockTitle(block.kind, block.title);
        return html`
          <div class="${cardClass}">
            <div class="task-card-header">
              <div style="display:flex; align-items:center; gap:8px;">
                <span class="task-num-badge">${numStr}</span>
                <span class="task-type-chip">${taskTypeLabel(block.kind, isRu)}</span>
              </div>
              <span class="muted" style="font-size:12.5px; font-weight:600;">${block.minutes} ${isRu ? 'мин' : 'min'}</span>
            </div>

            <div class="task-title">${topicOrTitle}</div>
            
            <div class="task-reason-box">${tPlanBlockReason(block.kind, block.reason, block)}</div>

            <div class="task-card-actions">
              ${block.done ? html`
                <span style="font-size:13px; font-weight:700; color:var(--strong); display:inline-flex; align-items:center; gap:4px;">
                  ${isRu ? '✓ Выполнено' : '✓ Completed'}
                </span>
                <button class="ghost" style="width:auto; margin:0; font-size:12px; padding:4px 10px;" onclick="completeBlock('${block.kind}')">${isRu ? 'Отменить' : 'Undo'}</button>
              ` : html`
                <button class="${isActive ? 'primary' : 'ghost'}" style="width:auto; margin:0; font-size:13.5px; padding:8px 18px;" onclick="startNext()">
                  ${isActive ? (isRu ? 'Начать задание →' : 'Start task →') : (isRu ? 'Начать' : 'Start')}
                </button>
                <button class="ghost" style="width:auto; margin:0; font-size:12px; padding:4px 10px;" onclick="completeBlock('${block.kind}')">${isRu ? 'Отметить выполненным' : 'Mark done'}</button>
              `}
            </div>
          </div>`;
      }).join('')}
    </div>

    <!-- PRIMARY ADAPTIVE CTA -->
    <div style="margin-bottom: 20px;">
      <button class="dash-cta-btn" id="main-plan-cta">
        ${primaryCtaLabel}
      </button>
    </div>

    <!-- CONTEXT & EXAM PREPARATION PROGRESS -->
    <div class="dash-grid">
      <div class="dash-stat-card">
        <div class="stat-label">${isRu ? 'До экзамена' : 'Exam Countdown'}</div>
        <div class="stat-value">${data.daysLeft}<span style="font-size:15px; font-weight:600; color:var(--muted);"> ${isRu ? 'дней' : 'days'}</span></div>
        <div class="stat-subtext">${data.profile ? `${isRu ? 'Экзамен:' : 'Target:'} ${data.profile.examDate}` : (isRu ? 'Экзамен назначен' : 'Exam set')}</div>
      </div>
      <div class="dash-stat-card">
        <div class="stat-label">${isRu ? 'Текущий результат / Цель' : 'Current vs Target'}</div>
        <div class="stat-value">${pct(mastery.overall.score)}</div>
        <div class="stat-subtext">${isRu ? 'Цель:' : 'Target:'} <b>${data.profile.targetScore}/100</b></div>
      </div>
    </div>

    <!-- WEAK TOPIC FOCUS -->
    ${weakest ? html`
      <div class="weak-card">
        <div class="row">
          <span class="label" style="margin:0; color:#FBBF24;">${isRu ? 'Приоритетная тема' : 'Priority Topic'}</span>
          ${statusPill(weakest.status, isRu ? tStatus(weakest.status) : weakest.statusLabel)}
        </div>
        <h3 style="font-size:16px; font-weight:700; margin:6px 0 4px; color:#F9FAFB;">${isRu ? tTopic(weakest.key) : weakest.key}</h3>
        <p class="muted" style="color:#FCD34D; margin:0 0 12px; font-size:13px;">
          ${isRu ? 'Освоение:' : 'Mastery score:'} <b>${pct(weakest.score)}</b> · ${weakest.attempts || 0} ${isRu ? 'заданий' : 'questions'}
        </p>
        <button class="ghost" style="background:#131927; border:1px solid rgba(245, 158, 11, 0.4); color:#FBBF24; margin:0; font-weight:600;" onclick="showTopicSetup('${weakest.key}')">
          ${isRu ? `Тренировать ${tTopic(weakest.key)} →` : `Drill ${weakest.key} →`}
        </button>
      </div>` : ''}

    <!-- PREPARATION SUMMARY & QUICK LINKS -->
    <div class="card">
      <h2>${isRu ? 'Сводка подготовки' : 'Preparation summary'}</h2>
      <p class="muted">${data.progress.answered} ${isRu ? 'ответов' : 'questions answered'} · ${data.progress.correct} ${isRu ? 'верно' : 'correct'} ·
        <b>${pct(data.progress.accuracy)} ${isRu ? 'общая точность' : 'overall accuracy'}</b></p>
      <p class="muted">${isRu ? 'Пробные тесты:' : 'Mock papers:'} ${data.mocks.available} ${isRu ? 'доступно' : 'available'}${
        data.mocks.attempts ? ` · ${isRu ? 'лучший балл' : 'best score'} ${data.mocks.bestScore}%` : ''}</p>

      <div class="label">${isRu ? 'Быстрые действия' : 'Quick actions'}</div>
      <div class="quick-links">
        <button class="quick-link-btn" onclick="showRoadmap()">${isRu ? 'Роадмап' : 'Roadmap'}</button>
        <button class="quick-link-btn" onclick="showProgress()">${isRu ? 'Прогресс' : 'Progress'}</button>
        <button class="quick-link-btn" onclick="showTopics()">${isRu ? 'Тренировки' : 'Topic drills'}</button>
        <button class="quick-link-btn" onclick="showMocks()">${isRu ? 'Пробные тесты' : 'Mock tests'}</button>
        <button class="quick-link-btn" onclick="showAccount()">${isRu ? 'Аккаунт' : 'Account'}</button>
        <button class="quick-link-btn" onclick="missedDay()">${isRu ? 'Пропустили день?' : 'Missed a day?'}</button>
      </div>
    </div>`;

  const mainCta = document.getElementById('main-plan-cta');
  if (mainCta) mainCta.onclick = primaryCtaAction;

  const primary = data.stage === 'diagnostic'
    ? { label: isRu ? 'Пройти диагностику' : 'Take the diagnostic', onClick: startDiagnostic }
    : { label: primaryCtaLabel.replace(' →', ''), onClick: primaryCtaAction };
  setActions([{ ...primary, variant: 'primary' }]);
}"""

src = replace_function(src, "function formatPlanDate(isoDateStr) {", "async function completeBlock(kind) {", home_code)
print("Updated loadHome")

INDEX_FILE.write_text(src, encoding="utf-8")
print("Saved checkpoint 3")
