#!/usr/bin/env python3
"""Surgical replacement script to update all screens with professional Russian translations."""

from pathlib import Path
import re
import sys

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
# 1. showLanding
# ------------------------------------------------------------------------------
landing_code = """function showLanding() {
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
}"""

src = replace_function(src, "function showLanding() {", "function showOnboarding(error) {", landing_code)
print("Updated showLanding successfully")

# ------------------------------------------------------------------------------
# 2. showOnboarding
# ------------------------------------------------------------------------------
onboarding_code = """function showOnboarding(error) {
  state.currentView = 'onboarding';
  headerMeta.textContent = '';
  const isRu = state.lang === 'ru';
  const today = new Date();
  const suggested = new Date(today.getTime() + 1000 * 60 * 60 * 24 * 90);
  app.innerHTML = html`
    <div class="card">
      <h2>${isRu ? 'Настройте ваш план подготовки' : 'Set up your preparation'}</h2>
      <p class="muted">${isRu ? 'Четыре параметра, затем короткая диагностика. Ничего лишнего.' : 'Four inputs, then a short diagnostic. Nothing else.'}</p>
      ${error ? `<p class="muted" style="color:var(--weak)">${error}</p>` : ''}
      <div class="label">${isRu ? 'Предмет' : 'Subject'}</div>
      <select id="f-subject" style="width:100%;padding:12px;border-radius:12px;border:1px solid var(--line)">
        <option value="mathematics">${isRu ? 'Математика' : 'Mathematics'}</option>
      </select>
      <div class="label">${isRu ? 'Дата экзамена' : 'Exam date'}</div>
      <input id="f-date" type="date" value="${suggested.toISOString().slice(0, 10)}"
        style="width:100%;padding:12px;border-radius:12px;border:1px solid var(--line)" />
      <div class="label">${isRu ? 'Целевой балл (из 100)' : 'Target score (out of 100)'}</div>
      <input id="f-target" type="number" min="1" max="100" value="75"
        style="width:100%;padding:12px;border-radius:12px;border:1px solid var(--line)" />
      <div class="label">${isRu ? 'Время занятий в день' : 'Study time per day'}</div>
      <select id="f-minutes" style="width:100%;padding:12px;border-radius:12px;border:1px solid var(--line)">
        <option value="15">${isRu ? '15 мин' : '15 min'}</option>
        <option value="30" selected>${isRu ? '30 мин' : '30 min'}</option>
        <option value="45">${isRu ? '45 мин' : '45 min'}</option>
        <option value="60">${isRu ? '60 мин' : '60 min'}</option>
        <option value="90">${isRu ? '90+ мин' : '90+ min'}</option>
      </select>
    </div>
    ${state.guest && !state.accountId ? html`
      <div class="card">
        <p class="muted">${isRu ? 'Вы вошли как гость: план и история тестов сохраняются в этом браузере.' : 'You are browsing as a guest: the plan and the mock history stay in this browser.'}
          <button class="chip" id="to-signup">${isRu ? 'Создать аккаунт' : 'Create an account'}</button></p>
      </div>` : ''}`;

  const buttons = [{
    label: isRu ? 'Перейти к диагностике' : 'Continue to diagnostic',
    variant: 'primary',
    onClick: async () => {
      try {
        await api('/api/onboarding', {
          method: 'POST',
          body: JSON.stringify({
            subject: document.getElementById('f-subject').value,
            examDate: document.getElementById('f-date').value,
            targetScore: Number(document.getElementById('f-target').value),
            dailyMinutes: Number(document.getElementById('f-minutes').value),
          }),
        });
        startDiagnostic();
      } catch (e) { showOnboarding(e.message); }
    },
  }];
  if (!state.guest && !state.accountId) {
    buttons.push({ label: isRu ? 'Продолжить как гость' : 'Continue as a guest', onClick: continueAsGuest });
  }
  if (!state.accountId) {
    buttons.push({ label: isRu ? 'У меня уже есть аккаунт' : 'I already have an account', onClick: () => showAuth('login') });
  }
  setActions(buttons);

  const toSignup = document.getElementById('to-signup');
  if (toSignup) toSignup.onclick = () => showAuth('signup');
}"""

src = replace_function(src, "function showOnboarding(error) {", "async function continueAsGuest() {", onboarding_code)
print("Updated showOnboarding successfully")

# ------------------------------------------------------------------------------
# 3. showAuth
# ------------------------------------------------------------------------------
auth_code = """function showAuth(mode = 'signup', error = '') {
  state.currentView = 'auth';
  state.lastAuthMode = mode;
  headerMeta.textContent = '';
  const signup = mode === 'signup';
  const isRu = state.lang === 'ru';
  app.innerHTML = html`
    <div class="card">
      <h2>${signup ? (isRu ? 'Создать аккаунт' : 'Create your account') : (isRu ? 'С возвращением' : 'Welcome back')}</h2>
      <p class="muted">${signup
        ? (isRu ? 'Аккаунт сохраняет ваш план, прогресс и историю пробных тестов.' : 'An account keeps your plan, your mastery and your mock history, and it is where the plan lives.')
        : (isRu ? 'Войдите, чтобы продолжить с того места, где остановились.' : 'Log in to pick up exactly where you left off.')}</p>
      ${error ? `<p class="muted note-error">${error}</p>` : ''}
      <div class="label">${isRu ? 'Email' : 'Email'}</div>
      <input id="a-email" type="email" autocomplete="email" placeholder="you@example.com"
        style="width:100%;padding:12px;border-radius:12px;border:1px solid var(--line)" />
      <div class="label">${isRu ? 'Пароль' : 'Password'}</div>
      <input id="a-password" type="password" autocomplete="${signup ? 'new-password' : 'current-password'}"
        placeholder="${isRu ? 'Не менее 8 символов' : 'At least 8 characters'}"
        style="width:100%;padding:12px;border-radius:12px;border:1px solid var(--line)" />
      <p class="muted">${signup
        ? (isRu ? 'Регистрация сохраняет все задания, выполненные вами ранее в этом браузере.' : 'Signing up never throws away work you have already done in this browser.')
        : (isRu ? 'Один аккаунт хранит прогресс везде, где бы вы ни открыли платформу.' : 'One account keeps one session, so opening the app elsewhere lands you in the same place.')}</p>
    </div>`;
  setActions([
    { label: signup ? (isRu ? 'Создать аккаунт' : 'Create account') : (isRu ? 'Войти' : 'Log in'), variant: 'primary', onClick: () => submitAuth(mode) },
    {
      label: signup ? (isRu ? 'У меня уже есть аккаунт' : 'I already have an account') : (isRu ? 'Создать аккаунт вместо входа' : 'Create an account instead'),
      onClick: () => showAuth(signup ? 'login' : 'signup'),
    },
    { label: isRu ? 'Назад' : 'Back', onClick: () => (state.guest || state.accountId ? loadHome() : showLanding()) },
  ]);
}"""

src = replace_function(src, "function showAuth(mode = 'signup', error = '') {", "async function submitAuth(mode) {", auth_code)
print("Updated showAuth successfully")

# ------------------------------------------------------------------------------
# 4. showAccount
# ------------------------------------------------------------------------------
account_code = """async function showAccount() {
  state.currentView = 'account';
  setActiveNav('account');
  const data = await api('/api/account');
  const account = data.account;
  remember({ guest: data.guest, account });
  const isRu = state.lang === 'ru';
  headerMeta.textContent = isRu ? 'Аккаунт' : 'Account';
  const since = account && account.memberSince
    ? new Date(account.memberSince * 1000).toLocaleDateString(isRu ? 'ru-RU' : 'en-US')
    : null;

  app.innerHTML = html`
    <div class="card">
      <div class="row"><h2>${account ? account.email : (isRu ? 'Гость' : 'Guest')}</h2></div>
      <p class="muted">${account
        ? (isRu ? `Вход выполнен${since ? ` с ${since}` : ''}. Ваш прогресс, история тестов и план сохранены в этом аккаунте.` : `Signed in${since ? ` since ${since}` : ''}. Your mastery, mock history and daily plan are saved to this account.`)
        : (isRu ? 'Аккаунт еще не создан. Все функции работают, но данные хранятся только в этом браузере — очистка кэша сбросит план.' : 'No account yet. Everything you do works, but it lives in this browser only — a cleared cache is a lost plan.')}</p>
      ${state.notice ? `<p class="muted note-ok">${state.notice}</p>` : ''}
    </div>

    <div class="card">
      <h2>${isRu ? 'Ваша статистика' : 'Your numbers'}</h2>
      <p class="muted">${data.progress.answered} ${isRu ? 'вопросов отвечено' : 'questions answered'} · ${data.progress.correct} ${isRu ? 'верно' : 'correct'} ·
        ${isRu ? 'точность' : 'accuracy'} ${pct(data.progress.accuracy)}</p>
      <p class="muted">${isRu ? 'Пробные тесты:' : 'Mock papers:'} ${data.mocks.attempts
        ? `${data.mocks.attempts} ${isRu ? 'пройдено' : 'taken'} · ${isRu ? 'лучший' : 'best'} ${data.mocks.bestScore}%`
        : (isRu ? 'пока нет' : 'none yet')} · ${data.mocks.available} ${isRu ? 'тестов доступно' : 'papers available'}</p>
      ${data.profile ? `<p class="muted">${isRu ? 'Цель' : 'Target'} ${data.profile.targetScore}/100 · ${isRu ? 'экзамен' : 'exam'} ${data.profile.examDate}</p>` : ''}
    </div>

    ${account
      ? `<div class="card"><button class="ghost" id="logout">${isRu ? 'Выйти на этом устройстве' : 'Log out on this device'}</button></div>`
      : html`
        <div class="card">
          <button class="primary" id="to-auth">${isRu ? 'Создать аккаунт' : 'Create an account'}</button>
          <button class="ghost" id="to-login">${isRu ? 'У меня уже есть аккаунт' : 'I already have an account'}</button>
        </div>`}`;

  const logoutButton = document.getElementById('logout');
  if (logoutButton) logoutButton.onclick = () => doLogout();
  const toAuth = document.getElementById('to-auth');
  if (toAuth) toAuth.onclick = () => showAuth('signup');
  const toLogin = document.getElementById('to-login');
  if (toLogin) toLogin.onclick = () => showAuth('login');
  setActions([]);
}"""

src = replace_function(src, "async function showAccount() {", "async function startDiagnostic() {", account_code)
print("Updated showAccount successfully")

INDEX_FILE.write_text(src, encoding="utf-8")
print("Saved checkpoint 2")
