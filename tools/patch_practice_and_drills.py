#!/usr/bin/env python3
"""Patch practice, feedback, lesson, twin, topics, topic setup, and drill summary."""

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

# ------------------------------------------------------------------------------
# 8. showCorrect
# ------------------------------------------------------------------------------
correct_code = """function showCorrect(outcome, question) {
  state.currentView = 'correct';
  state.lastOutcome = outcome;
  state.lastQuestion = question;
  const isRu = state.lang === 'ru';
  const qRu = (RU_DATA && RU_DATA.questions && RU_DATA.questions[question.id]) || null;
  const skillName = isRu ? tSkill(outcome.masteryDelta.skill.key) : outcome.masteryDelta.skill.key.replace(/_/g, ' ');
  const fb = outcome.feedback;
  const stepList = (isRu && qRu && qRu.solutionSteps && qRu.solutionSteps.length) ? qRu.solutionSteps : (fb.solutionSteps || []);
  const concept = (isRu && qRu && qRu.concept) ? qRu.concept : fb.concept;

  app.innerHTML = html`
    <div class="app-inner">
      <div class="card feedback-card-correct">
        <div class="row">
          <h2 style="color: var(--success); margin:0;">${isRu ? '✓ Верно!' : '✓ Correct'}</h2>
          <span class="pill strong">${pct(outcome.masteryDelta.skill.after.score)} ${isRu ? 'Освоение' : 'Mastery'}</span>
        </div>
        <p class="muted" style="color:#A7F3D0; margin-top:4px;">${isRu ? `Отличная работа по теме «${skillName}».` : `Great job on “${outcome.masteryDelta.skill.key.replace(/_/g, ' ')}”.`}</p>
        <div id="options" class="option-card-list" style="margin-top:12px;">${optionStates(question, outcome)}</div>
        ${solutionBlock({ ...fb, solutionSteps: stepList }, isRu ? 'Пошаговое решение' : 'Step-by-step solution')}
        ${concept ? `<div class="label" style="color:var(--success);">${isRu ? 'Ключевая концепция' : 'Core concept'}</div>
        <p style="color:var(--ink); font-size:14.5px;">${concept}</p>` : ''}
      </div>
    </div>`;
  setActions([{ label: nextStepLabel(), variant: 'primary', onClick: nextPracticeStep }]);
}"""

src = replace_function(src, "function showCorrect(outcome, question) {", "function showFeedback(outcome, question) {", correct_code)
print("Updated showCorrect")

# ------------------------------------------------------------------------------
# 9. showLesson (inside buttons) & showTwinResult & nextStepLabel
# ------------------------------------------------------------------------------
lesson_twin_code = """function showLesson(outcome, question) {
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
    </div>`;

  const buttons = [];
  if (outcome.twinQuestion) {
    buttons.push({
      label: isRu ? 'Решить задачу-близнеца →' : 'Try a similar question →',
      variant: 'primary',
      onClick: () => {
        state.mode = 'twin';
        renderQuestion(outcome.twinQuestion, {
          title: isRu ? 'Задача-близнец' : 'Similar question',
          reason: isRu ? `Тот же навык: ${tSkill(rawLesson.skill)}. Закрепите концепцию еще раз.` : `Same skill: ${rawLesson.skill.replace(/_/g, ' ')}. Practice this concept again.`,
        });
      },
    });
  } else {
    buttons.push({ label: nextStepLabel(), variant: 'primary', onClick: nextPracticeStep });
  }
  setActions(buttons);
}

function showTwinResult(outcome) {
  state.currentView = 'twinResult';
  state.lastOutcome = outcome;
  const isRu = state.lang === 'ru';
  const result = outcome.twinResult;
  const delta = outcome.masteryDelta.skill;
  const cardClass = result.correct ? 'feedback-card-correct' : 'feedback-card-warning';
  const skillName = isRu ? tSkill(delta.key) : delta.key.replace(/_/g, ' ');
  const statusLabel = isRu ? tStatus(delta.after.status) : delta.after.statusLabel;

  app.innerHTML = html`
    <div class="app-inner">
      <div class="card ${cardClass}">
        <h2 style="color: ${result.correct ? 'var(--success)' : 'var(--warning)'}; margin:0 0 4px;">
          ${result.correct ? (isRu ? '✓ Тема усвоена!' : '✓ Concept fixed!') : (isRu ? 'Требует внимания' : 'Still shaky')}
        </h2>
        <p style="color: var(--ink); margin:0 0 12px;">${isRu ? (result.correct ? 'Вы успешно решили задачу-близнеца и закрыли ошибку!' : 'Решение пока дается неуверенно. Мы вернем эту тему в план повторения.') : result.message}</p>
        <div class="label">${isRu ? `Обновленное освоение: ${skillName}` : `Updated Mastery: ${delta.key.replace(/_/g, ' ')}`}</div>
        <p class="muted">${pct(delta.before.score)} → <b>${pct(delta.after.score)}</b> · ${statusLabel}</p>
        ${solutionBlock(outcome.feedback, isRu ? 'Решение' : 'Reasoning')}
      </div>
    </div>`;
  setActions([{
    label: isRu ? (state.session ? 'Продолжить тренировку →' : 'Следующее задание →') : (state.session ? 'Continue the drill →' : 'Next task →'),
    variant: 'primary',
    onClick: nextPracticeStep,
  }]);
}

function nextPracticeStep() {
  if (state.session) return advanceSession();
  return startNext();
}

function nextStepLabel() {
  const isRu = state.lang === 'ru';
  const session = state.session;
  if (!session) return isRu ? 'Следующее задание →' : 'Next question →';
  return session.index + 1 >= session.questions.length
    ? (isRu ? 'Завершить тренировку →' : 'Finish drill →')
    : (isRu ? 'Следующий вопрос →' : 'Next question →');
}"""

src = replace_function(src, "function showLesson(outcome, question) {", "const DRILL_SIZES_FALLBACK = [10, 15, 20, 25];", lesson_twin_code)
print("Updated showLesson, showTwinResult, and nextStepLabel")

# ------------------------------------------------------------------------------
# 10. showTopics, showTopicSetup, renderSessionQuestion, showDrillSummary
# ------------------------------------------------------------------------------
topics_code = """async function showTopics() {
  state.currentView = 'topics';
  setActiveNav('practice');
  const mastery = await api('/api/mastery');
  const practiceData = await api('/api/practice?count=0');
  state.topics = practiceData.topics || [];
  state.topicSkills = practiceData.topicSkills || {};
  state.examShares = practiceData.examShares || {};
  if (Array.isArray(practiceData.drillSizes) && practiceData.drillSizes.length) {
    drillSizes = practiceData.drillSizes;
  }
  if (Number.isFinite(practiceData.sessionMin)) sessionMin = practiceData.sessionMin;
  const shares = state.examShares;
  const isRu = state.lang === 'ru';
  
  const byKey = Object.fromEntries(Object.values(mastery.topics || {}).map((t) => [t.key, t]));
  const weakTopics = Object.values(mastery.topics || {})
    .filter((t) => t.attempts && t.score < 0.70)
    .sort((a, b) => a.score - b.score);

  headerMeta.textContent = isRu ? 'Практика по темам' : 'Topic Practice';

  const topicMetaEn = {
    'Sets and Inequalities': {
      desc: 'Set operations, roster form, intervals, quadratic and rational inequalities.',
      icon: '📐',
    },
    'Functions': {
      desc: 'Domain, range, parity, composition, inverse functions, sequences and trigonometry.',
      icon: '📈',
    },
    'Geometry and Algebra': {
      desc: 'Coordinate geometry, slope, distance formulas, lines, circles and vectors.',
      icon: '📏',
    },
    'Probability and Statistics': {
      desc: 'Classical probability, independent events, expected values, mean, variance.',
      icon: '📊',
    },
  };

  const topicMetaRu = {
    'Sets and Inequalities': {
      desc: 'Операции над множествами, перечисление элементов, интервалы, квадратные и дробно-рациональные неравенства.',
      icon: '📐',
    },
    'Functions': {
      desc: 'Область определения и значений, четность, композиция, обратные функции, прогрессии и тригонометрия.',
      icon: '📈',
    },
    'Geometry and Algebra': {
      desc: 'Координатная геометрия, угловой коэффициент, формулы расстояния, уравнения прямых, окружности и векторы.',
      icon: '📏',
    },
    'Probability and Statistics': {
      desc: 'Классическая вероятность, независимые события, математическое ожидание, среднее значение, дисперсия.',
      icon: '📊',
    },
  };

  const topicMeta = isRu ? topicMetaRu : topicMetaEn;

  app.innerHTML = html`
    <!-- TOP HEADER -->
    <div style="margin-bottom: 20px;">
      <div class="row" style="align-items:flex-start;">
        <div>
          <h1 style="font-size:24px; font-weight:800; letter-spacing:-0.03em; color:var(--ink); margin:0 0 4px;">${isRu ? 'Свободная практика' : 'Independent Practice'}</h1>
          <p class="muted" style="margin:0;">${isRu ? 'Тренируйте любой модуль или навык силлабуса независимо и без ограничений.' : 'Deliberately practice any syllabus topic or skill independently — without prerequisites.'}</p>
        </div>
        <span class="pill free">${isRu ? 'Весь силлабус' : 'Full Syllabus'}</span>
      </div>
    </div>

    <!-- QUICK PRACTICE HERO -->
    <div class="practice-hero">
      <div class="row" style="margin-bottom:6px;">
        <span class="pill free" style="background:rgba(99,102,241,0.2); color:#A5B4FC; border-color:rgba(99,102,241,0.35);">${isRu ? 'БЫСТРАЯ ПРАКТИКА' : 'QUICK PRACTICE'}</span>
        <span class="muted" style="font-size:12.5px;">${isRu ? '10 вопросов · ~12 мин' : '10 Questions · ~12 min'}</span>
      </div>
      <div class="practice-hero-title">${isRu ? 'Смешанная тренировка по всем темам' : 'Mixed Topic Practice Drill'}</div>
      <div class="practice-hero-meta">${isRu ? 'Быстрая сессия по всем темам CSCA. Сначала слабые места, затем вопросы распределяются по реальным весам экзамена: Функции и Геометрия занимают большую часть, и каждый модуль обязательно представлен.' : 'Start a mixed session across all CSCA topics immediately. Weak areas come first, then the questions are weighted the way the exam weights the modules — Functions and Geometry and Algebra take most of a mixed drill, and every module gets a look-in.'}</div>
      <button class="dash-cta-btn" onclick="startDrill('Mathematics', 10, 'any', '')">
        ${isRu ? 'Начать смешанную тренировку (10 вопросов) →' : 'Start mixed drill (10 questions) →'}
      </button>
    </div>

    <!-- FOCUS AREAS IF WEAK TOPICS EXIST -->
    ${weakTopics.length ? html`
      <div class="card feedback-card-warning" style="margin-bottom:20px;">
        <div class="row" style="margin-bottom:8px;">
          <h2 style="font-size:16px; font-weight:700; margin:0; color:#F59E0B;">${isRu ? 'Приоритетные темы' : 'Priority Focus Areas'}</h2>
          <span class="pill weak">${isRu ? 'Требует внимания' : 'Needs Attention'}</span>
        </div>
        <p class="muted" style="color:#FBBF24; margin:0 0 12px; font-size:13.5px;">
          ${isRu ? 'Темы, где точность ниже 70%. Их отработка дает самый быстрый прирост баллов:' : 'Topics where your current accuracy is below 70%. Drilling these yields the fastest score improvements:'}
        </p>
        ${weakTopics.slice(0, 3).map((item) => html`
          <div class="block" style="border-color:rgba(245, 158, 11, 0.25);">
            <div class="row">
              <b style="color:var(--ink);">${isRu ? tTopic(item.key) : item.key}</b>
              <span style="font-size:13.5px; font-weight:700; color:#FBBF24;">${pct(item.score)}</span>
            </div>
            <div class="meta muted" style="margin-top:2px;">${item.attempts} ${isRu ? 'ответов' : 'attempts'} · ${item.correct} ${isRu ? 'верно' : 'correct'}</div>
            <div style="margin-top:8px;">
              <button class="ghost" style="width:auto; margin:0; background:rgba(245, 158, 11, 0.15); border:1px solid rgba(245, 158, 11, 0.35); color:#FBBF24; font-weight:600; padding:6px 14px; font-size:13px;" onclick="showTopicSetup('${item.key}')">
                ${isRu ? `Тренировать ${tTopic(item.key)} →` : `Drill ${item.key} →`}
              </button>
            </div>
          </div>
        `).join('')}
      </div>
    ` : ''}

    <!-- ALL SYLLABUS TOPICS -->
    <div class="card" style="margin-bottom:20px;">
      <h2 style="font-size:18px; margin:0 0 6px;">${isRu ? 'Модули экзамена CSCA' : 'CSCA Exam Modules'}</h2>
      <p class="muted" style="margin-bottom:16px;">${isRu ? 'Расположены по весу на экзамене. Выберите модуль для тренировки или перейдите к конкретному навыку:' : 'Listed heaviest first, by how much each module is worth in the exam. Select a module to start a topic drill or focus on a specific skill:'}</p>

      <div class="syllabus-grid">
        ${state.topics.map((name) => {
          const stats = byKey[name];
          const scorePct = stats && stats.attempts ? Math.round(stats.score * 100) : 0;
          const statusTag = stats && stats.attempts
            ? statusPill(stats.status, isRu ? tStatus(stats.status) : stats.statusLabel)
            : `<span class="pill">${isRu ? 'Не начато' : 'Not started'}</span>`;
          const meta = topicMeta[name] || { desc: isRu ? 'Практические задания по силлабусу CSCA.' : 'Practice questions covering the competencies of this CSCA syllabus topic.', icon: '📚' };
          const skills = (state.topicSkills && state.topicSkills[name]) || [];
          const topicDisplayName = isRu ? tTopic(name) : name;

          return html`
            <div class="syllabus-card">
              <div>
                <div class="syllabus-card-header">
                  <div>
                    <span style="font-size:20px; margin-right:6px;">${meta.icon}</span>
                    <h3 class="syllabus-card-title" style="display:inline;">${topicDisplayName}</h3>
                  </div>
                  ${statusTag}
                </div>
                <p class="syllabus-card-desc">${meta.desc}</p>
                ${stats && stats.attempts ? html`
                  <div class="bar" style="margin:8px 0 6px;"><i style="width:${scorePct}%;"></i></div>
                  <div class="syllabus-card-meta">
                    <span>${scorePct}% ${isRu ? 'освоение' : 'mastery score'}</span>
                    <span>${stats.attempts} ${isRu ? 'ответов' : 'answered'} (${stats.correct} ${isRu ? 'верно' : 'correct'})</span>
                    <span>${isRu ? 'Вес на экзамене: ~' : 'Exam share: ~'}${shares[name] ?? 0}%</span>
                  </div>
                ` : html`
                  <div class="syllabus-card-meta">
                    <span>${skills.length ? (isRu ? `${skills.length} навыков в модуле` : `${skills.length} skills in module`) : (isRu ? 'Полный банк задач' : 'Full question bank')}</span>
                    <span>${isRu ? 'Вес на экзамене: ~' : 'Exam share: ~'}${shares[name] ?? 0}%</span>
                  </div>
                `}
              </div>

              <div class="syllabus-card-actions" style="margin-top:10px;">
                <button class="primary" style="flex:1;" onclick="showTopicSetup('${name}')">
                  ${isRu ? 'Тренировать тему →' : 'Practice Topic →'}
                </button>
              </div>
            </div>`;
        }).join('')}
      </div>
    </div>`;

  setActions([{ label: isRu ? 'Назад к плану' : 'Back to plan', variant: 'primary', onClick: loadHome }]);
}

function showTopicSetup(topic, size = sessionMin, difficulty = 'any', skill = '') {
  state.currentView = 'topicSetup';
  state.selectedTopic = topic;
  setActiveNav('practice');
  const estMinutes = Math.round(size * 1.2);
  const skills = (state.topicSkills && state.topicSkills[topic]) || [];
  const isRu = state.lang === 'ru';
  const topicTitle = isRu ? tTopic(topic) : topic;

  app.innerHTML = html`
    <div class="app-inner">
      <div class="card">
        <div class="row" style="margin-bottom:8px;">
          <div>
            <h2 style="font-size:22px; margin:0 0 4px;">${topicTitle}</h2>
            <div class="muted" style="font-size:13.5px;">${isRu ? 'Настройка индивидуальной тренировки.' : 'Configure your independent topic drill session.'}</div>
          </div>
          <span class="pill free">${isRu ? 'Тренировка темы' : 'Topic Drill'}</span>
        </div>

        <!-- SKILL SELECTION FILTER -->
        ${skills.length ? html`
          <div class="label">${isRu ? 'Конкретный навык / компетенция' : 'Specific Skill / Competency'}</div>
          <select id="drill-skill-select" style="margin-bottom:16px;">
            <option value="" ${skill === '' ? 'selected' : ''}>${isRu ? `Все навыки в «${topicTitle}» (${skills.length} навыков)` : `All skills in ${topic} (${skills.length} skills)`}</option>
            ${skills.map((s) => `
              <option value="${s}" ${skill === s ? 'selected' : ''}>${isRu ? tSkill(s) : s.replace(/_/g, ' ')}</option>
            `).join('')}
          </select>
        ` : ''}

        <!-- QUESTION COUNT -->
        <div class="label">${isRu ? 'Количество вопросов' : 'Question Count'}</div>
        <div class="chips" id="drill-size" style="margin-bottom:16px;">
          ${drillSizes.map((val) => `
            <button class="chip ${val === size ? 'on' : ''}" data-size="${val}">
              ${val} ${isRu ? 'вопросов' : 'questions'} (~${Math.round(val * 1.2)} ${isRu ? 'мин' : 'min'})
            </button>
          `).join('')}
        </div>

        <!-- DIFFICULTY LEVEL -->
        <div class="label">${isRu ? 'Сложность' : 'Difficulty'}</div>
        <div class="chips" id="drill-level" style="margin-bottom:20px;">
          ${DRILL_LEVELS.map((lvl) => {
            const lvlLabel = isRu ? (lvl.key === 'any' ? 'Любая' : lvl.key === 'easy' ? 'Легкая' : lvl.key === 'medium' ? 'Средняя' : 'Высокая') : lvl.label;
            return `
            <button class="chip ${lvl.key === difficulty ? 'on' : ''}" data-level="${lvl.key}">
              ${lvlLabel}
            </button>`;
          }).join('')}
        </div>

        <div style="background:var(--surface-raised); border:1px solid var(--line); border-radius:var(--radius-sm); padding:12px 16px; margin-bottom:8px;">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <span style="font-size:13px; color:var(--muted);">${isRu ? 'Примерная длительность:' : 'Estimated Duration:'}</span>
            <span style="font-size:14px; font-weight:700; color:var(--ink);">~${estMinutes} ${isRu ? 'минут' : 'minutes'}</span>
          </div>
          <div style="font-size:12px; color:var(--muted); margin-top:4px;">
            ${isRu
              ? `Темп: ~70–90 сек на задачу. Сессия не может содержать менее ${sessionMin} вопросов, чтобы охватить различные типы задач выбранной темы.`
              : `Target pace: ~70-90s per question. A session never drops below ${sessionMin} questions, so one broad module is practised through several sub-types, not through one lucky pattern.`}
          </div>
        </div>
      </div>
    </div>`;

  const skillSelect = document.getElementById('drill-skill-select');
  if (skillSelect) {
    skillSelect.onchange = () => {
      showTopicSetup(topic, size, difficulty, skillSelect.value);
    };
  }
  document.querySelectorAll('#drill-size .chip').forEach((chip) => {
    chip.onclick = () => showTopicSetup(topic, Number(chip.dataset.size), difficulty, skill);
  });
  document.querySelectorAll('#drill-level .chip').forEach((chip) => {
    chip.onclick = () => showTopicSetup(topic, size, chip.dataset.level, skill);
  });

  setActions([
    {
      label: isRu ? `Начать практику · ${size} вопросов →` : `Start practice · ${size} questions →`,
      variant: 'primary',
      onClick: () => startDrill(topic, size, difficulty, skill),
    },
    { label: isRu ? 'К выбору тем' : 'Back to topics', onClick: showTopics },
  ]);
}

function renderSessionQuestion() {
  state.currentView = 'drillQuestion';
  const session = state.session;
  const question = session.questions[session.index];
  const isRu = state.lang === 'ru';
  const note = isRu ? `${session.correct} верно` : `${session.correct} correct so far`;
  const diffLabel = session.difficulty === 'any' ? '' : ` · ${tDifficulty(session.difficulty)}`;
  const skillLabel = session.skill ? ` · ${tSkill(session.skill)}` : '';
  const drillTitle = session.mixed ? (isRu ? 'Смешанная тренировка' : 'Mixed drill') : (isRu ? `Тренировка: ${tTopic(session.topic)}` : `${session.topic} drill`);

  renderQuestion(question, {
    title: drillTitle,
    reason: `${drillTitle} · ${note}${diffLabel}${skillLabel}`,
    progress: { index: session.index, total: session.questions.length },
  });
}

function showDrillSummary() {
  state.currentView = 'drillSummary';
  setActiveNav('practice');
  const session = state.session;
  const answered = session.results.length;
  const total = session.questions.length;
  const accuracyPct = pct(answered ? session.correct / answered : 0);
  const isRu = state.lang === 'ru';
  const topicName = isRu ? tTopic(session.topic) : session.topic;

  headerMeta.textContent = isRu ? `${session.correct} из ${answered} верно` : `${session.correct} / ${answered} correct`;
  app.innerHTML = html`
    <div class="app-inner">
      <!-- CELEBRATORY SUMMARY CARD (DARK THEME) -->
      <div class="card feedback-card-correct" style="text-align:center; padding:28px 24px; margin-bottom:16px;">
        <div style="font-size:32px; margin-bottom:6px; color:var(--success);">✓</div>
        <h2 style="color:var(--ink); font-size:22px; font-weight:800; margin:0 0 4px;">${isRu ? 'Тренировка завершена!' : 'Practice session complete!'}</h2>
        <p class="muted" style="color:#A7F3D0; margin:0 0 16px; font-size:15px;">
          ${session.correct} ${isRu ? 'из' : 'of'} ${answered} ${isRu ? 'верно' : 'correct'} (<b>${accuracyPct} ${isRu ? 'точность' : 'accuracy'}</b>) · ${topicName}
        </p>

        <div style="display:flex; gap:10px; justify-content:center; flex-wrap:wrap;">
          <button class="primary" style="width:auto; margin:0; padding:10px 20px;" onclick="startDrill('${session.topic}', ${total}, '${session.difficulty}', '${session.skill || ''}')">
            ${isRu ? 'Повторить эту тему →' : 'Drill this topic again →'}
          </button>
          <button class="ghost" style="width:auto; margin:0; border:1px solid var(--line-light);" onclick="showTopics()">
            ${isRu ? 'Выбрать другую тему' : 'Choose another topic'}
          </button>
          <button class="ghost" style="width:auto; margin:0; border:1px solid var(--line-light);" onclick="showProgress()">
            ${isRu ? 'Посмотреть прогресс' : 'Review progress'}
          </button>
        </div>
      </div>

      <!-- QUESTION BY QUESTION BREAKDOWN -->
      <div class="card">
        <h2 style="font-size:18px; margin:0 0 12px;">${isRu ? 'Разбор заданий' : 'Question Breakdown'}</h2>
        ${session.results.length === 0
          ? `<p class="muted">${isRu ? 'Нет отвеченных заданий.' : 'No questions answered.'}</p>`
          : session.results.map((entry, index) => {
            const qRu = (RU_DATA && RU_DATA.questions && RU_DATA.questions[entry.id]) || null;
            const qText = (isRu && qRu && qRu.question) ? qRu.question : entry.question;
            const skillTitle = isRu ? tSkill(entry.skill) : entry.skill.replace(/_/g, ' ');
            return html`
            <div class="block" style="padding-top:12px; margin-top:12px;">
              <div class="row" style="margin-bottom:4px;">
                <b style="color:${entry.correct ? 'var(--success)' : 'var(--error)'}; font-size:14.5px;">
                  ${index + 1}. ${entry.correct ? (isRu ? '✓ Верно' : '✓ Correct') : (isRu ? '✕ Ошибка' : '✕ Mistake')}
                </b>
                <span class="muted" style="font-size:12px;">${skillTitle}</span>
              </div>
              <div style="font-size:13.5px; color:var(--ink); margin-bottom:4px;">
                ${qText.length > 110 ? `${qText.slice(0, 110)}…` : qText}
              </div>
              ${entry.correct ? '' : html`
                <div class="meta muted" style="color:#F87171; font-size:12.5px;">
                  ${isRu ? 'Ваш ответ:' : 'You chose:'} ${entry.chosen ?? (isRu ? 'Нет ответа' : 'Nothing')} · ${isRu ? 'Правильный ответ:' : 'Correct answer:'} <b>${entry.correctAnswer}</b>
                </div>
              `}
            </div>`;
          }).join('')}
      </div>
    </div>`;

  setActions([
    { label: isRu ? 'Повторить тему →' : 'Drill topic again →', variant: 'primary', onClick: () => startDrill(session.topic, total, session.difficulty, session.skill || '') },
    { label: isRu ? 'К выбору тем' : 'Back to topics', onClick: showTopics },
  ]);
  state.session = null;
}"""

src = replace_function(src, "async function showTopics() {", "/* ------------------------------------------------------------- mock tests */", topics_code)
print("Updated showTopics, showTopicSetup, renderSessionQuestion, and showDrillSummary")

INDEX_FILE.write_text(src, encoding="utf-8")
print("Saved checkpoint 4")
