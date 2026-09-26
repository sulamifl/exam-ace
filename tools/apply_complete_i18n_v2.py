#!/usr/bin/env python3
"""Comprehensive, error-free bilingual i18n implementation for CSCA Prep."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_FILE = ROOT / "app" / "web" / "index.html"
src = INDEX_FILE.read_text(encoding="utf-8")

print(f"Original index.html lines: {len(src.splitlines())}")

# ==============================================================================
# 1. Update handleHeroPreviewPick
# ==============================================================================
old_hero_pick = """function handleHeroPreviewPick(button, option) {
  const container = document.getElementById('heroPreviewOptions');
  const feedback = document.getElementById('heroPreviewFeedback');
  if (!container || !feedback) return;
  const isCorrect = button.dataset.correct === 'true';
  const correctOption = container.querySelector('.hero-preview-opt[data-correct="true"]');
  container.querySelectorAll('.hero-preview-opt').forEach(btn => {
    btn.classList.remove('correct', 'wrong');
  });
  const isRu = state.lang === 'ru';
  if (isCorrect) {
    button.classList.add('correct');
    feedback.style.display = 'block';
    feedback.style.borderColor = 'rgba(34, 197, 94, 0.4)';
    feedback.style.background = 'rgba(34, 197, 94, 0.08)';
    feedback.innerHTML = '<span style="color:#34D399; font-weight:700;">✓ Correct!</span> Radicand requires 9 − x² ≥ 0 ⇒ x ∈ [−3, 3]. Denominator requires x + 2 ≠ 0 ⇒ x ≠ −2. Combined domain: [−3, −2) ∪ (−2, 3].';
  } else {
    button.classList.add('wrong');
    if (correctOption) correctOption.classList.add('correct');
    feedback.style.display = 'block';
    feedback.style.borderColor = 'rgba(239, 68, 68, 0.4)';
    feedback.style.background = 'rgba(239, 68, 68, 0.08)';
    const msgs = {
      A: 'Not quite. [−3, 3] fails to exclude x = −2 where the denominator (x + 2) becomes 0. The correct choice is B.',
      C: 'Not quite. (−3, 3) mistakenly excludes endpoints −3 and 3 where the square root equals 0 (allowed). The correct choice is B.',
      D: 'Not quite. Square brackets include −2, causing division by zero. The correct choice is B.',
    };
    feedback.innerHTML = `<span style="color:#F87171; font-weight:700;">✕ Incorrect.</span> ${msgs[option] || msgs.A}`;
  }
}"""

new_hero_pick = """function handleHeroPreviewPick(button, option) {
  const container = document.getElementById('heroPreviewOptions');
  const feedback = document.getElementById('heroPreviewFeedback');
  if (!container || !feedback) return;
  const isCorrect = button.dataset.correct === 'true';
  const correctOption = container.querySelector('.hero-preview-opt[data-correct="true"]');
  container.querySelectorAll('.hero-preview-opt').forEach(btn => {
    btn.classList.remove('correct', 'wrong');
  });
  const isRu = state.lang === 'ru';
  if (isCorrect) {
    button.classList.add('correct');
    feedback.style.display = 'block';
    feedback.style.borderColor = 'rgba(34, 197, 94, 0.4)';
    feedback.style.background = 'rgba(34, 197, 94, 0.08)';
    feedback.innerHTML = isRu
      ? '<span style="color:#34D399; font-weight:700;">✓ Верно!</span> Область определения под корнем: 9 − x² ≥ 0 ⇒ x ∈ [−3, 3]. Знаменатель x + 2 ≠ 0 ⇒ x ≠ −2. Итого: [−3, −2) ∪ (−2, 3].'
      : '<span style="color:#34D399; font-weight:700;">✓ Correct!</span> Radicand requires 9 − x² ≥ 0 ⇒ x ∈ [−3, 3]. Denominator requires x + 2 ≠ 0 ⇒ x ≠ −2. Combined domain: [−3, −2) ∪ (−2, 3].';
  } else {
    button.classList.add('wrong');
    if (correctOption) correctOption.classList.add('correct');
    feedback.style.display = 'block';
    feedback.style.borderColor = 'rgba(239, 68, 68, 0.4)';
    feedback.style.background = 'rgba(239, 68, 68, 0.08)';
    const msgsRu = {
      A: 'Не совсем так. Вариант [−3, 3] не исключает точку x = −2, в которой знаменатель (x + 2) обращается в 0. Правильный ответ — B.',
      C: 'Не совсем так. Интервал (−3, 3) ошибочно исключает граничные точки x = −3 и x = 3, где корень равен 0 (что допустимо). Правильный ответ — B.',
      D: 'Не совсем так. Квадратные скобки включают точку x = −2, что приводит к делению на 0. Правильный ответ — B.',
    };
    const msgsEn = {
      A: 'Not quite. [−3, 3] fails to exclude x = −2 where the denominator (x + 2) becomes 0. The correct choice is B.',
      C: 'Not quite. (−3, 3) mistakenly excludes endpoints −3 and 3 where the square root equals 0 (allowed). The correct choice is B.',
      D: 'Not quite. Square brackets include −2, causing division by zero. The correct choice is B.',
    };
    const msg = isRu ? (msgsRu[option] || msgsRu.A) : (msgsEn[option] || msgsEn.A);
    feedback.innerHTML = `<span style="color:#F87171; font-weight:700;">${isRu ? '✕ Неверно.' : '✕ Incorrect.'}</span> ${msg}`;
  }
}"""

assert old_hero_pick in src, "old_hero_pick not found"
src = src.replace(old_hero_pick, new_hero_pick, 1)
print("Updated handleHeroPreviewPick")

# ==============================================================================
# 2. Update showLanding completely
# ==============================================================================
# Let's locate showLanding
idx_start = src.find("function showLanding() {")
idx_end = src.find("function showOnboarding(error) {", idx_start)
assert idx_start != -1 and idx_end != -1, "showLanding bounds not found"

new_show_landing = """function showLanding() {
  state.currentView = 'landing';
  setActiveNav('landing');
  headerMeta.textContent = '';
  const isRu = state.lang === 'ru';
  
  app.innerHTML = html`
    <!-- LANDING HEADER / NAVIGATION -->
    <header class="landing-nav">
      <a href="#" onclick="showLanding(); return false;" class="brand">
        CSCA Prep
      </a>
      <div class="nav-links">
        <a class="nav-link" onclick="document.getElementById('sec-practice').scrollIntoView({behavior:'smooth'})">${isRu ? 'Практика' : 'Practice'}</a>
        <a class="nav-link" onclick="document.getElementById('sec-diagnostic').scrollIntoView({behavior:'smooth'})">${isRu ? 'Диагностика' : 'Diagnostic'}</a>
        <a class="nav-link" onclick="document.getElementById('sec-how').scrollIntoView({behavior:'smooth'})">${isRu ? 'Как это работает' : 'How It Works'}</a>
        <a class="nav-link" onclick="document.getElementById('sec-mistakes').scrollIntoView({behavior:'smooth'})">${isRu ? 'Методология' : 'Methodology'}</a>
      </div>
      <div class="nav-actions">
        <button type="button" class="lang-toggle-btn" onclick="toggleLanguage()" title="${isRu ? 'Switch to English' : 'Переключить на русский язык'}">
          <span class="lang-globe">🌐</span> <span class="lang-btn-text">${isRu ? 'EN' : 'RU'}</span>
        </button>
        ${state.account || (state.session && state.profile) ? `
          <button class="primary" style="width:auto; margin:0; padding:7px 18px; font-size:13.5px;" onclick="loadHome()">${isRu ? 'План на сегодня →' : "Today's Plan →"}</button>
        ` : `
          <button class="ghost" style="width:auto; margin:0; padding:7px 14px; font-size:13.5px;" onclick="showAuth('login')">${isRu ? 'Войти' : 'Log in'}</button>
          <button class="primary" style="width:auto; margin:0; padding:7px 18px; font-size:13.5px;" onclick="startFreeDiagnosticLanding()">${isRu ? 'Начать бесплатно →' : 'Start free →'}</button>
        `}
      </div>
    </header>

    <!-- 4.1 HERO SECTION WITH BALANCED 2-COLUMN WIDE LAYOUT -->
    <div class="landing-hero-grid">
      <div class="landing-hero-left">
        <div class="landing-hero-badge">${isRu ? '⚡ Интеллектуальная подготовка к CSCA' : '⚡ Intelligent CSCA Preparation'}</div>
        <h1>${isRu ? 'Никаких сомнений, что учить дальше для экзамена CSCA.' : 'Never wonder what to study next for your CSCA exam.'}</h1>
        <p>${isRu ? 'Освойте каждую тему экзамена с персональным ежедневным планом, тренировками по темам и алгоритмом разбора ошибок, превращающим неверные ответы в реальные баллы.' : 'Master every exam topic with personalized daily plans, independent topic drills, and a mistake-to-learning loop that turns wrong answers into score improvements.'}</p>
        
        <div class="landing-hero-ctas">
          <button class="dash-cta-btn" onclick="startFreePracticeLanding('Sets and Inequalities')">
            ${isRu ? 'Начать практику бесплатно →' : 'Start free practice →'}
          </button>
          <button class="ghost" style="border: 1px solid var(--line-light); text-align:center; font-weight:600; justify-content:center;" onclick="startFreeDiagnosticLanding()">
            ${isRu ? 'Пройти бесплатную диагностику' : 'Take free diagnostic test'}
          </button>
        </div>

        <div class="landing-hero-trust">
          <span>${isRu ? '✓ Без банковских карт' : '✓ No credit card required'}</span>
          <span>${isRu ? '✓ Мгновенный гостевой доступ' : '✓ Instant guest access'}</span>
          <span>${isRu ? '✓ Полный силлабус экзамена' : '✓ Full syllabus coverage'}</span>
          <span>${isRu ? '✓ Прозрачные алгоритмы' : '✓ Deterministic guidance'}</span>
        </div>
      </div>

      <!-- RIGHT COLUMN: INTERACTIVE PRODUCT PREVIEW CARD -->
      <div class="hero-preview-card">
        <div class="hero-preview-header">
          <div style="display:flex; align-items:center; gap:8px;">
            <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background:var(--success);"></span>
            <span style="font-size:12px; font-weight:700; color:#A5B4FC; text-transform:uppercase; letter-spacing:0.04em;">${isRu ? 'Интерактивная тренировка' : 'Interactive Practice Drill'}</span>
          </div>
          <span class="pill" style="font-size:11px; padding:2px 8px;">${isRu ? 'Функции' : 'Functions'}</span>
        </div>
        
        <div style="font-size:12px; color:var(--muted); margin-top:4px;">
          ${isRu ? 'Модуль: Функции · Область определения и область значений' : 'Module: Functions · Domain and range'}
        </div>
        
        <p class="hero-preview-q">
          ${isRu ? 'Область определения функции f(x) = √(9 − x²) / (x + 2) равна ( ).' : 'The domain of the function f(x) = √(9 − x²) / (x + 2) is ( ).'}
        </p>

        <div class="hero-preview-options" id="heroPreviewOptions">
          <button class="hero-preview-opt" onclick="handleHeroPreviewPick(this, 'A')">
            <span class="option-badge">A</span> <span>[−3, 3]</span>
          </button>
          <button class="hero-preview-opt" data-correct="true" onclick="handleHeroPreviewPick(this, 'B')">
            <span class="option-badge">B</span> <span>[−3, −2) ∪ (−2, 3]</span>
          </button>
          <button class="hero-preview-opt" onclick="handleHeroPreviewPick(this, 'C')">
            <span class="option-badge">C</span> <span>(−3, 3)</span>
          </button>
          <button class="hero-preview-opt" onclick="handleHeroPreviewPick(this, 'D')">
            <span class="option-badge">D</span> <span>[−3, −2] ∪ [−2, 3]</span>
          </button>
        </div>

        <div class="hero-preview-feedback" id="heroPreviewFeedback" style="display:none;"></div>

        <div style="display:flex; justify-content:space-between; align-items:center; margin-top:8px; padding-top:10px; border-top:1px solid var(--line);">
          <span style="font-size:11.5px; color:var(--muted);">${isRu ? 'Нажмите на вариант, чтобы увидеть мгновенный разбор' : 'Tap an answer to see instant analysis'}</span>
          <button class="ghost" style="width:auto; margin:0; padding:4px 10px; font-size:12px; color:#818CF8;" onclick="startFreePracticeLanding('Functions')">
            ${isRu ? 'Открыть полный тест →' : 'Open full drill →'}
          </button>
        </div>
      </div>
    </div>

    <!-- 4.2 PRACTICE PREVIEW & INDEPENDENT TOPIC PRACTICE -->
    <div id="sec-practice" style="margin-bottom:40px;">
      <div class="section-header">
        <div class="row" style="margin-bottom:6px;">
          <span class="pill free">${isRu ? 'СВОБОДНАЯ ПРАКТИКА' : 'INDEPENDENT TOPIC PRACTICE'}</span>
          <span class="muted" style="font-size:12.5px;">${isRu ? 'Без обязательной диагностики' : 'No Diagnostic Required'}</span>
        </div>
        <h2 class="section-title">${isRu ? 'Тренируйте любую тему CSCA в любой момент' : 'Practice every CSCA topic on demand'}</h2>
        <p class="section-subtitle">${isRu ? 'Целенаправленно отрабатывайте экзаменационные модули или отдельные навыки.' : 'Deliberately target any exam module or individual skill.'}</p>
      </div>

      <div class="syllabus-grid">
        <div class="syllabus-card">
          <div>
            <div class="syllabus-card-header">
              <h3 class="syllabus-card-title">${isRu ? 'Множества и неравенства' : 'Sets and Inequalities'}</h3>
              <span class="pill" style="font-size:11px;">${isRu ? '8 ключевых навыков' : '8 Core Skills'}</span>
            </div>
            <p class="syllabus-card-desc">${isRu ? 'Способы задания множеств, перечисление элементов, пересечения, объединения, интервалы, квадратные и дробно-рациональные неравенства.' : 'Set representation, roster form, intersections, unions, intervals, quadratic and rational inequalities.'}</p>
          </div>
          <div>
            <div class="syllabus-card-meta">
              <span>${isRu ? 'Вес на экзамене: ~12.5%' : 'Exam share: ~12.5%'}</span>
              <span>${isRu ? 'Банк задач: Доступен' : 'Practice Bank: Available'}</span>
            </div>
            <div class="syllabus-card-actions">
              <button class="primary" onclick="startFreePracticeLanding('Sets and Inequalities')">${isRu ? 'Тренировать тему →' : 'Practice Topic →'}</button>
            </div>
          </div>
        </div>

        <div class="syllabus-card">
          <div>
            <div class="syllabus-card-header">
              <h3 class="syllabus-card-title">${isRu ? 'Функции' : 'Functions'}</h3>
              <span class="pill" style="font-size:11px;">${isRu ? '24 ключевых навыка' : '24 Core Skills'}</span>
            </div>
            <p class="syllabus-card-desc">${isRu ? 'Область определения и область значений, четность, монотонность, обратные функции, прогрессии, тригонометрия.' : 'Domain & range, parity, monotonicity, inverse functions, arithmetic & geometric sequences, trigonometry.'}</p>
          </div>
          <div>
            <div class="syllabus-card-meta">
              <span>${isRu ? 'Вес на экзамене: ~48%' : 'Exam share: ~48%'}</span>
              <span>${isRu ? 'Банк задач: Доступен' : 'Practice Bank: Available'}</span>
            </div>
            <div class="syllabus-card-actions">
              <button class="primary" onclick="startFreePracticeLanding('Functions')">${isRu ? 'Тренировать тему →' : 'Practice Topic →'}</button>
            </div>
          </div>
        </div>

        <div class="syllabus-card">
          <div>
            <div class="syllabus-card-header">
              <h3 class="syllabus-card-title">${isRu ? 'Геометрия и алгебра' : 'Geometry and Algebra'}</h3>
              <span class="pill" style="font-size:11px;">${isRu ? '25 ключевых навыков' : '25 Core Skills'}</span>
            </div>
            <p class="syllabus-card-desc">${isRu ? 'Координатная геометрия, формулы расстояния, угловой коэффициент, уравнения прямых и окружностей, векторы.' : 'Coordinate geometry, distance formulas, slopes, angles of inclination, equations of lines & circles, vectors.'}</p>
          </div>
          <div>
            <div class="syllabus-card-meta">
              <span>${isRu ? 'Вес на экзамене: ~35.5%' : 'Exam share: ~35.5%'}</span>
              <span>${isRu ? 'Банк задач: Доступен' : 'Practice Bank: Available'}</span>
            </div>
            <div class="syllabus-card-actions">
              <button class="primary" onclick="startFreePracticeLanding('Geometry and Algebra')">${isRu ? 'Тренировать тему →' : 'Practice Topic →'}</button>
            </div>
          </div>
        </div>

        <div class="syllabus-card">
          <div>
            <div class="syllabus-card-header">
              <h3 class="syllabus-card-title">${isRu ? 'Теория вероятностей и статистика' : 'Probability and Statistics'}</h3>
              <span class="pill" style="font-size:11px;">${isRu ? '9 ключевых навыков' : '9 Core Skills'}</span>
            </div>
            <p class="syllabus-card-desc">${isRu ? 'Классическая вероятность, независимые события, правило дополнения, среднее арифметическое, медиана, дисперсия.' : 'Classical probability, independent events, complement rule, mean, median, variance, and standard deviation.'}</p>
          </div>
          <div>
            <div class="syllabus-card-meta">
              <span>${isRu ? 'Вес на экзамене: ~4%' : 'Exam share: ~4%'}</span>
              <span>${isRu ? 'Банк задач: Доступен' : 'Practice Bank: Available'}</span>
            </div>
            <div class="syllabus-card-actions">
              <button class="primary" onclick="startFreePracticeLanding('Probability and Statistics')">${isRu ? 'Тренировать тему →' : 'Practice Topic →'}</button>
            </div>
          </div>
        </div>
      </div>

      <div style="margin-top:16px; text-align:center;">
        <button class="ghost" style="width:auto; margin:0 auto; font-size:13.5px; border:1px solid var(--line-light); padding:10px 20px;" onclick="startFreePracticeLanding('Mathematics', 10)">
          ${isRu ? 'Или запустите смешанную тренировку из 10 вопросов по всем темам →' : 'Or launch a mixed 10-question practice drill across all topics →'}
        </button>
      </div>
    </div>

    <!-- HOW IT WORKS & DIAGNOSTIC (HORIZONTAL BALANCED SECTIONS) -->
    <div class="landing-row-2" id="sec-how" style="margin-bottom:40px;">
      <div class="card" style="margin-bottom:0;">
        <div class="row" style="margin-bottom:8px;">
          <span class="pill free">${isRu ? 'ПОШАГОВЫЙ ПЛАН' : 'METHODICAL ROADMAP'}</span>
        </div>
        <h2 class="section-title">${isRu ? 'Как работает Exam Ace' : 'How Exam Ace works'}</h2>
        <p class="section-subtitle" style="margin-bottom:16px;">${isRu ? 'Пять детерминированных шагов от текущего уровня к целевому баллу:' : 'Five deterministic steps from your baseline to your target score:'}</p>

        <div class="step-list" style="grid-template-columns:1fr;">
          <div class="step-item">
            <span class="step-num">01</span>
            <div class="step-content">
              <div class="step-title">${isRu ? 'Диагностический тест' : 'Diagnostic Test'}</div>
              <div class="step-desc">${isRu ? 'Определите текущий балл по всем модулям силлабуса с помощью теста из 28 вопросов.' : 'Establish your current score across all syllabus topics with a 28-question diagnostic.'}</div>
            </div>
          </div>
          <div class="step-item">
            <span class="step-num">02</span>
            <div class="step-content">
              <div class="step-title">${isRu ? 'Персональный роадмап' : 'Personalized Roadmap'}</div>
              <div class="step-desc">${isRu ? 'Рассчитывает отставание от цели и строит реалистичные понедельные ориентиры до дня экзамена.' : 'Calculates your target gap and maps realistic weekly milestones to exam day.'}</div>
            </div>
          </div>
          <div class="step-item">
            <span class="step-num">03</span>
            <div class="step-content">
              <div class="step-title">${isRu ? 'Ежедневный структурированный план' : 'Daily Structured Plan'}</div>
              <div class="step-desc">${isRu ? 'Показывает, что именно учить сегодня, распределяя задачи под выбранное вами время занятий.' : 'Tells you exactly what to study today, split into focused blocks for the study time you choose.'}</div>
            </div>
          </div>
          <div class="step-item">
            <span class="step-num">04</span>
            <div class="step-content">
              <div class="step-title">${isRu ? 'Отработка ошибок' : 'Mistake Remediation'}</div>
              <div class="step-desc">${isRu ? 'Каждый неверный ответ открывает 30–90 секундный микроурок и задачу-близнеца.' : 'Every wrong answer unlocks a 30–90 second micro-lesson and a twin question.'}</div>
            </div>
          </div>
          <div class="step-item">
            <span class="step-num">05</span>
            <div class="step-content">
              <div class="step-title">${isRu ? 'Полная симуляция экзамена' : 'Full Mock Simulation'}</div>
              <div class="step-desc">${isRu ? 'Экзамены на время в точном формате CSCA проверяют готовность в боевых условиях.' : 'Timed mock papers measure true readiness under real exam pressure.'}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- DIAGNOSTIC EVALUATION PREVIEW -->
      <div class="card" id="sec-diagnostic" style="margin-bottom:0; background: linear-gradient(135deg, rgba(99, 102, 241, 0.12) 0%, rgba(139, 92, 246, 0.06) 100%); border-color: rgba(99, 102, 241, 0.35);">
        <div class="row" style="margin-bottom:8px;">
          <span class="pill free">${isRu ? 'ОЦЕНКА ИЗ 28 ВОПРОСОВ' : '28-QUESTION EVALUATION'}</span>
          <span class="muted" style="font-size:12px;">${isRu ? 'Диагностический тест' : 'Diagnostic Test'}</span>
        </div>
        <h2 class="section-title">${isRu ? 'Узнайте свой стартовый балл' : 'Measure your starting score'}</h2>
        <p class="section-subtitle" style="margin-bottom:16px;">${isRu ? 'Пройдите бесплатную диагностику, чтобы точно определить сильные стороны и разрыв до цели.' : 'Take a free diagnostic test to pinpoint your exact strengths and target gap.'}</p>

        <div class="dash-grid" style="margin: 16px 0 20px;">
          <div class="dash-stat-card">
            <div class="stat-label">${isRu ? 'Разрыв до цели' : 'Target Score Gap'}</div>
            <div class="stat-value" style="color:#818CF8;">${isRu ? 'Рассчитан' : 'Calculated'}</div>
            <div class="stat-subtext">${isRu ? 'Баллы между текущим и целью' : 'Points between now and goal'}</div>
          </div>
          <div class="dash-stat-card">
            <div class="stat-label">${isRu ? 'Слабые темы' : 'Weak Topics'}</div>
            <div class="stat-value" style="color:#34D399;">${isRu ? 'Определены' : 'Identified'}</div>
            <div class="stat-subtext">${isRu ? 'По всем 4 модулям силлабуса' : 'Across 4 syllabus modules'}</div>
          </div>
        </div>

        <div style="background:var(--card); border:1px solid var(--line); border-radius:var(--radius); padding:16px; margin-bottom:18px;">
          <div style="font-size:13.5px; font-weight:700; color:var(--ink); margin-bottom:4px;">${isRu ? 'Никаких догадок' : 'No Guesswork'}</div>
          <div style="font-size:13px; color:var(--muted); line-height:1.45;">${isRu ? 'Диагностика строит адаптивный роадмап. Пропущенные дни или новые результаты пробников пересчитывают план автоматически.' : 'The diagnostic builds an initial adaptive roadmap. Missed days or new mock scores recalculate future tasks automatically.'}</div>
        </div>

        <button class="dash-cta-btn" onclick="startFreeDiagnosticLanding()">
          ${isRu ? 'Начать бесплатную диагностику →' : 'Start free diagnostic test →'}
        </button>
      </div>
    </div>

    <!-- MISTAKES-TO-LEARNING SECTION (4.2 & 4.3) -->
    <div id="sec-mistakes" class="card" style="border-color: rgba(99, 102, 241, 0.3); margin-bottom:40px;">
      <div class="section-header">
        <div class="row" style="margin-bottom:6px;">
          <span class="pill strong">${isRu ? 'МЕТОДОЛОГИЯ ОБУЧЕНИЯ' : 'LEARNING METHODOLOGY'}</span>
        </div>
        <h2 class="section-title">${isRu ? 'Алгоритм разбора ошибок' : 'The Mistake-to-Learning Loop'}</h2>
        <p class="section-subtitle">${isRu ? 'Мы не просто говорим, где вы ошиблись. Мы устраняем пробел в понимании с помощью микроуроков и задач-близнецов.' : "We don't just tell you that you were wrong. We cure the misunderstanding with micro-lessons and twin questions."}</p>
      </div>

      <div class="landing-grid-2" style="margin-bottom:0;">
        <div class="landing-feature-card">
          <div class="landing-feature-icon" style="color:#EF4444; background:rgba(239, 68, 68, 0.15); border-color:rgba(239, 68, 68, 0.3);">✕</div>
          <div class="landing-feature-title">${isRu ? '1. Понять ошибку' : '1. Understand the Mistake'}</div>
          <div class="landing-feature-desc">${isRu ? 'Объяснения показывают, почему именно ваш вариант неверен, и разбирают скрытую ловушку в концепции.' : 'Explanations diagnose why your specific option was incorrect and highlight the underlying concept trap.'}</div>
        </div>

        <div class="landing-feature-card">
          <div class="landing-feature-icon" style="color:#818CF8; background:rgba(99, 102, 241, 0.15); border-color:rgba(99, 102, 241, 0.3);">📖</div>
          <div class="landing-feature-title">${isRu ? '2. Микроурок на 60 секунд' : '2. 60-Second Micro-Lesson'}</div>
          <div class="landing-feature-desc">${isRu ? 'Лаконичная карточка теории: ключевая формула, пример решения, распространенная ловушка и главное правило.' : 'Bite-sized theory card with the essential formula, a worked example, the common trap, and what to remember.'}</div>
        </div>

        <div class="landing-feature-card">
          <div class="landing-feature-icon" style="color:#22C55E; background:rgba(34, 197, 94, 0.15); border-color:rgba(34, 197, 94, 0.3);">✓</div>
          <div class="landing-feature-title">${isRu ? '3. Задача-близнец' : '3. Twin Question Practice'}</div>
          <div class="landing-feature-desc">${isRu ? 'Сразу решите похожую задачу на тот же навык, чтобы закрепить понимание и повысить уровень освоения.' : 'Immediately solve a twin question testing the exact same skill to lock in the learning and increase your mastery.'}</div>
        </div>
      </div>
    </div>

    <!-- FINAL CALL TO ACTION -->
    <div class="card" style="text-align:center; padding:44px 24px; background: linear-gradient(135deg, rgba(99, 102, 241, 0.16) 0%, rgba(139, 92, 246, 0.1) 100%); border-color: rgba(99, 102, 241, 0.35);">
      <h2 style="font-size:28px; font-weight:800; color:var(--ink); margin:0 0 8px; letter-spacing:-0.025em;">${isRu ? 'Начните подготовку к CSCA уже сегодня' : 'Start preparing for your CSCA exam today'}</h2>
      <p class="muted" style="margin:0 auto 24px; max-width:520px; font-size:15px;">${isRu ? 'Почувствуйте преимущества системного подхода. Попробуйте свободную практику или пройдите диагностику прямо сейчас без регистрации.' : 'Experience the difference of structured preparation. Try independent topic practice or take the diagnostic test right now without signing up.'}</p>

      <div style="display:flex; flex-direction:column; gap:12px; max-width:440px; margin:0 auto;">
        <button class="dash-cta-btn" onclick="startFreePracticeLanding('Mathematics')">
          ${isRu ? 'Попробовать практику бесплатно →' : 'Try free practice now →'}
        </button>
        <button class="ghost" style="border:1px solid var(--line-light); text-align:center; font-weight:600;" onclick="startFreeDiagnosticLanding()">
          ${isRu ? 'Пройти бесплатную диагностику' : 'Take free diagnostic test'}
        </button>
      </div>
    </div>

    <!-- LANDING FOOTER -->
    <footer class="landing-footer">
      <div>${isRu ? 'CSCA Prep © 2026 · Платформа подготовки Exam Ace' : 'CSCA Prep © 2026 · Exam Ace Preparation Platform'}</div>
      <div style="display:flex; gap:20px; flex-wrap:wrap;">
        <a style="color:var(--muted); text-decoration:none;" onclick="startFreePracticeLanding('Mathematics')" href="#">${isRu ? 'Практика' : 'Practice'}</a>
        <a style="color:var(--muted); text-decoration:none;" onclick="startFreeDiagnosticLanding()" href="#">${isRu ? 'Диагностика' : 'Diagnostic'}</a>
        <a style="color:var(--muted); text-decoration:none;" onclick="showAuth('login')" href="#">${isRu ? 'Войти' : 'Log in'}</a>
        <a style="color:var(--muted); text-decoration:none;" onclick="showAuth('signup')" href="#">${isRu ? 'Создать аккаунт' : 'Create account'}</a>
      </div>
    </footer>`;

  setActions([]);
}

"""

src = src[:idx_start] + new_show_landing + src[idx_end:]
print("Updated showLanding")

INDEX_FILE.write_text(src, encoding="utf-8")
print("Saved checkpoint 1")
