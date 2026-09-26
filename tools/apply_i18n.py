#!/usr/bin/env python3
"""Apply comprehensive i18n support to app/web/index.html.

- Header language toggle button on every screen (desktop & mobile).
- Full Russian UI translation dictionary.
- Automatic integration with app/web/translations_ru.json for questions, solutions, and micro-lessons.
- Live language toggle without losing context.
"""

from __future__ import annotations
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_FILE = ROOT / "app" / "web" / "index.html"

src = INDEX_FILE.read_text(encoding="utf-8")

# Prepare the JS i18n script to inject
I18N_JS = """
/* ------------------------------------------------------------- i18n system */

let RU_DATA = null;

async function loadRuData() {
  if (RU_DATA) return RU_DATA;
  try {
    const res = await fetch('/translations_ru.json');
    if (res.ok) {
      RU_DATA = await res.json();
    }
  } catch (e) {
    console.warn('Failed to load Russian translations:', e);
  }
  return RU_DATA;
}

// Initial language preference
state.lang = localStorage.getItem('csca_lang') || 'ru';
state.currentView = 'landing';

const I18N = {
  en: {
    nav_home: "Home",
    nav_plan: "Today's Plan",
    nav_practice: "Practice",
    nav_mocks: "Mock Tests",
    nav_progress: "Progress",
    nav_roadmap: "Roadmap",
    nav_account: "Account",
    btn_todays_plan: "Today's Plan →",
    btn_login: "Log in",
    btn_start_free: "Start free →",
    hero_badge: "⚡ Intelligent CSCA Preparation",
    hero_title: "Never wonder what to study next for your CSCA exam.",
    hero_desc: "Master every exam topic with personalized daily plans, independent topic drills, and a mistake-to-learning loop that turns wrong answers into score improvements.",
    start_free_practice: "Start free practice →",
    take_free_diagnostic: "Take free diagnostic test",
    trust_no_card: "✓ No credit card required",
    trust_guest: "✓ Instant guest access",
    trust_syllabus: "✓ Full syllabus coverage",
    trust_guidance: "✓ Deterministic guidance",
    preview_drill: "Interactive Practice Drill",
    preview_module: "Module: Functions · Domain and range",
    preview_tap: "Tap an answer to see instant analysis",
    preview_open: "Open full drill →",
    features_title: "Everything You Need to Ace CSCA",
    features_subtitle: "No guesswork, no endless scrolling. A focused system designed around the exact exam syllabus and past paper blueprints.",
    how_title: "How the Preparation Loop Works",
    syllabus_title: "Full Coverage of the CSCA Syllabus",
    syllabus_subtitle: "All four official exam modules weighted according to real past papers and syllabus specifications.",
    methodology_title: "Methodology Backed by Cognitive Science",
    methodology_subtitle: "Built on retrieval practice, immediate error diagnosis, and adaptive spaced revision.",
    diagnostic_title: "Diagnostic",
    next: "Next",
    finish_diagnostic: "Finish diagnostic",
    scoring_diagnostic: "Scoring your diagnostic…",
    estimated_score: "Estimated score",
    target: "Target",
    gap_to_target: "Gap to target:",
    on_target: "on target",
    study_intensity: "Study intensity",
    min_per_day: "min per day keeps you on track.",
    weak_topics_intro: "Weak topics to focus on:",
    go_to_plan: "Go to Today's Plan →",
    focus_topic: "Focus topic:",
    planned_today: "min planned for today",
    remaining: "min remaining",
    done: "Done",
    mark_done: "Mark done",
    start_practice: "Start practice →",
    missed_days_btn: "I missed study days…",
    recalc_title: "Recalculate for missed days",
    recalc_desc: "How many days were missed? The engine shifts your future load without overloading you.",
    apply: "Apply",
    cancel: "Cancel",
    select_topic: "Select a topic to practice",
    drill_size: "Questions in session:",
    start_drill: "Start practice drill →",
    correct: "✓ Correct",
    not_quite: "Not quite",
    step_solution: "Step-by-step solution",
    why_wrong: "Why your option is wrong",
    core_concept: "Core concept",
    mistake_breakdown: "Mistake breakdown",
    common_trap: "Common trap",
    how_to_avoid: "How to avoid it",
    study_lesson: "Study micro-lesson (60s) →",
    solve_twin: "Solve twin question →",
    next_question: "Next question →",
    drill_complete: "Drill Complete",
    back_to_topics: "Back to topics",
    mocks_title: "Mock Examinations",
    mocks_subtitle: "Full 48-question timed exams matching official CSCA test structure.",
    start_exam: "Start exam",
    resume_exam: "Resume exam",
    time_left: "Time left:",
    finish_exam: "Finish exam",
    confirm_finish_title: "Finish exam?",
    confirm_finish_desc: "You have unanswered questions. Are you sure you want to finish and submit?",
    yes_finish: "Yes, finish exam",
    keep_working: "Keep working",
    mock_result: "Mock Exam Result",
    review_answers: "Review all 48 answers",
    progress_title: "Preparation Progress",
    progress_subtitle: "Topic mastery and skill analytics.",
    roadmap_title: "Personalized Roadmap",
    roadmap_subtitle: "Dynamic preparation path to your target score.",
    adaptive_strategy: "Adaptive Strategy",
    where_weeks_go: "Where the weeks go",
    where_weeks_desc: "Exam weight first, then how far your own accuracy still is from the target — every module explains its slot:",
    exam_weight: "Exam weight:",
    create_free_acc: "Create a free account",
    already_have_acc: "I already have an account",
    practise_guest: "Practise without an account",
    answer_first: "Answer the first question →",
    take_mock_guest: "Take a full mock paper",
    log_in: "Log in",
    sign_up: "Sign up",
    log_out: "Log out",
    email: "Email",
    password: "Password",
  },
  ru: {
    nav_home: "Главная",
    nav_plan: "План на сегодня",
    nav_practice: "Практика",
    nav_mocks: "Пробные тесты",
    nav_progress: "Прогресс",
    nav_roadmap: "Роадмап",
    nav_account: "Аккаунт",
    btn_todays_plan: "План на сегодня →",
    btn_login: "Войти",
    btn_start_free: "Начать бесплатно →",
    hero_badge: "⚡ Интеллектуальная подготовка к CSCA",
    hero_title: "Никаких сомнений, что учить дальше для экзамена CSCA.",
    hero_desc: "Освойте каждую тему экзамена с персональным ежедневным планом, тренировками по темам и алгоритмом разбора ошибок, превращающим неверные ответы в реальные баллы.",
    start_free_practice: "Начать практику бесплатно →",
    take_free_diagnostic: "Пройти бесплатную диагностику",
    trust_no_card: "✓ Без банковских карт",
    trust_guest: "✓ Мгновенный гостевой доступ",
    trust_syllabus: "✓ Полный силлабус экзамена",
    trust_guidance: "✓ Прозрачные алгоритмы",
    preview_drill: "Интерактивная тренировка",
    preview_module: "Модуль: Функции · Область определения",
    preview_tap: "Нажмите на вариант, чтобы увидеть мгновенный разбор",
    preview_open: "Открыть полный тест →",
    features_title: "Всё необходимое для высокого балла на CSCA",
    features_subtitle: "Без хаоса, зубрежки и бесконечной теории. Сфокусированная система, созданная строго по силлабусу и экзаменационным бланкам.",
    how_title: "Как работает система подготовки",
    syllabus_title: "Полный охват всех модулей силлабуса CSCA",
    syllabus_subtitle: "Все четыре официальных экзаменационных модуля распределены строго по весам реальных past papers.",
    methodology_title: "Методология, доказавшая эффективность",
    methodology_subtitle: "Основано на активном воспроизведении материала (Active Recall), разборе ловушек и интервальном повторении.",
    diagnostic_title: "Диагностика",
    next: "Следующий вопрос",
    finish_diagnostic: "Завершить диагностику",
    scoring_diagnostic: "Оценка результатов диагностики…",
    estimated_score: "Ориентировочный балл",
    target: "Целевой балл",
    gap_to_target: "Отставание от цели:",
    on_target: "в графике цели",
    study_intensity: "Интенсивность занятий",
    min_per_day: "мин в день для достижения цели.",
    weak_topics_intro: "Слабые темы, требующие внимания:",
    go_to_plan: "Перейти к плану на сегодня →",
    focus_topic: "Фокус дня:",
    planned_today: "мин запланировано на сегодня",
    remaining: "мин осталось",
    done: "Выполнено",
    mark_done: "Отметить выполненным",
    start_practice: "Начать практику →",
    missed_days_btn: "Я пропустил дни учебы…",
    recalc_title: "Пересчет при пропуске дней",
    recalc_desc: "Сколько дней было пропущено? Алгоритм скорректирует план без перегрузки.",
    apply: "Применить",
    cancel: "Отмена",
    select_topic: "Выберите тему для тренировки",
    drill_size: "Количество задач в сессии:",
    start_drill: "Начать тренировку →",
    correct: "✓ Верно!",
    not_quite: "Не совсем так",
    step_solution: "Пошаговое решение",
    why_wrong: "Почему ваш вариант неверен",
    core_concept: "Ключевая концепция",
    mistake_breakdown: "Анализ ошибки",
    common_trap: "Типичная ловушка",
    how_to_avoid: "Как избежать ошибки",
    study_lesson: "Изучить микроурок (60 сек) →",
    solve_twin: "Решить задачу-близнеца →",
    next_question: "Следующее задание →",
    drill_complete: "Тренировка завершена",
    back_to_topics: "К выбору тем",
    mocks_title: "Пробные экзамены (Mock Tests)",
    mocks_subtitle: "Полноформатные экзамены по 48 вопросов с таймером в точном формате CSCA.",
    start_exam: "Начать экзамен",
    resume_exam: "Продолжить экзамен",
    time_left: "Осталось времени:",
    finish_exam: "Завершить экзамен",
    confirm_finish_title: "Завершить экзамен?",
    confirm_finish_desc: "У вас остались неотвеченные вопросы. Завершить тест и рассчитать результат?",
    yes_finish: "Да, завершить",
    keep_working: "Продолжить решение",
    mock_result: "Результат экзамена",
    review_answers: "Посмотреть разбор всех 48 ответов",
    progress_title: "Ваш прогресс",
    progress_subtitle: "Уровень освоения силлабуса и динамика навыков.",
    roadmap_title: "Персональный роадмап",
    roadmap_subtitle: "Динамический маршрут подготовки к целевому баллу.",
    adaptive_strategy: "Адаптивная стратегия",
    where_weeks_go: "Распределение недель по темам",
    where_weeks_desc: "Сначала вес темы на экзамене, затем текущая точность решения — каждая тема обоснована:",
    exam_weight: "Exam weight:",
    create_free_acc: "Создать бесплатный аккаунт",
    already_have_acc: "У меня уже есть аккаунт",
    practise_guest: "Тренироваться без аккаунта",
    answer_first: "Ответить на первый вопрос →",
    take_mock_guest: "Пройти пробный экзамен",
    log_in: "Войти",
    sign_up: "Зарегистрироваться",
    log_out: "Выйти из аккаунта",
    email: "Электронная почта",
    password: "Пароль",
  }
};

function t(key, fallback) {
  const lang = state.lang || 'en';
  if (lang === 'ru' && I18N.ru && I18N.ru[key]) {
    return I18N.ru[key];
  }
  return fallback || (I18N.en && I18N.en[key]) || key;
}

function tTopic(topic) {
  if (state.lang !== 'ru' || !RU_DATA || !RU_DATA.taxonomy || !RU_DATA.taxonomy.topics) return topic;
  return RU_DATA.taxonomy.topics[topic] || topic;
}

function tSubtopic(subtopic) {
  if (state.lang !== 'ru' || !RU_DATA || !RU_DATA.taxonomy || !RU_DATA.taxonomy.subtopics) return subtopic;
  return RU_DATA.taxonomy.subtopics[subtopic] || subtopic;
}

function tSkill(skill) {
  if (state.lang !== 'ru' || !RU_DATA || !RU_DATA.skills) return (skill || '').replace(/_/g, ' ');
  return RU_DATA.skills[skill] || (skill || '').replace(/_/g, ' ');
}

function tStatus(status) {
  if (state.lang !== 'ru' || !RU_DATA || !RU_DATA.taxonomy || !RU_DATA.taxonomy.statusLabels) return status;
  return RU_DATA.taxonomy.statusLabels[status] || status;
}

function tDifficulty(diff) {
  if (state.lang !== 'ru') return diff;
  const map = { easy: 'Легкий', medium: 'Средний', hard: 'Сложный' };
  return map[diff] || diff;
}

function tQ(question) {
  if (!question) return question;
  if (state.lang !== 'ru' || !RU_DATA || !RU_DATA.questions || !RU_DATA.questions[question.id]) {
    return question;
  }
  const ru = RU_DATA.questions[question.id];
  return {
    ...question,
    question: ru.question || question.question,
    options: (ru.options && ru.options.length === question.options.length) ? ru.options : question.options,
    explanation: ru.explanation || question.explanation,
    solutionSteps: (ru.solutionSteps && ru.solutionSteps.length) ? ru.solutionSteps : question.solutionSteps,
    commonMistake: ru.commonMistake || question.commonMistake,
    concept: ru.concept || question.concept,
    optionRationales: ru.optionRationales || question.optionRationales,
  };
}

function tLesson(ml) {
  if (!ml) return ml;
  if (state.lang !== 'ru' || !RU_DATA || !RU_DATA.microLessons) return ml;
  const ru = RU_DATA.microLessons[ml.id] || (ml.skill && Object.values(RU_DATA.microLessons).find(l => l.skill === ml.skill));
  if (!ru) return ml;
  return {
    ...ml,
    title: ru.title || ml.title,
    concept: ru.concept || ml.concept,
    keyIdea: ru.keyIdea || ml.keyIdea,
    example: ru.example || ml.example,
    trap: ru.trap || ml.trap,
    rememberThis: ru.rememberThis || ml.rememberThis,
  };
}

function updateNavLabels() {
  const isRu = state.lang === 'ru';
  const navMap = {
    landing: isRu ? 'Главная' : 'Home',
    home: isRu ? 'План на сегодня' : "Today's Plan",
    practice: isRu ? 'Практика' : 'Practice',
    mocks: isRu ? 'Пробные тесты' : 'Mock Tests',
    progress: isRu ? 'Прогресс' : 'Progress',
    roadmap: isRu ? 'Роадмап' : 'Roadmap',
    account: isRu ? 'Аккаунт' : 'Account',
  };
  document.querySelectorAll('#mainNav .nav-item').forEach(el => {
    const key = el.dataset.nav;
    if (navMap[key]) el.textContent = navMap[key];
  });
  const mobMap = {
    landing: isRu ? 'Главная' : 'Home',
    home: isRu ? 'План' : 'Plan',
    practice: isRu ? 'Практика' : 'Practice',
    mocks: isRu ? 'Тесты' : 'Mocks',
    progress: isRu ? 'Прогресс' : 'Progress',
    account: isRu ? 'Аккаунт' : 'Account',
  };
  document.querySelectorAll('#mobileNav .mobile-nav-btn').forEach(btn => {
    const key = btn.dataset.nav;
    const span = btn.querySelectorAll('span')[1];
    if (span && mobMap[key]) span.textContent = mobMap[key];
  });
}

function updateLangButtons() {
  const isRu = state.lang === 'ru';
  const label = isRu ? 'EN' : 'RU';
  document.querySelectorAll('#headerLangText, #landingLangText, .lang-btn-text').forEach(el => {
    el.textContent = label;
  });
  document.querySelectorAll('#headerLangBtn, .lang-toggle-btn').forEach(el => {
    el.title = isRu ? 'Switch to English' : 'Переключить на русский язык';
    el.setAttribute('aria-label', isRu ? 'Switch to English' : 'Переключить на русский язык');
  });
  document.documentElement.lang = isRu ? 'ru' : 'en';
  updateNavLabels();
}

function toggleLanguage() {
  state.lang = (state.lang === 'ru' ? 'en' : 'ru');
  localStorage.setItem('csca_lang', state.lang);
  updateLangButtons();
  if (state.lang === 'ru' && !RU_DATA) {
    loadRuData().then(() => {
      refreshView();
    });
  } else {
    refreshView();
  }
}

function refreshView() {
  updateLangButtons();
  if (state.currentView === 'landing') showLanding();
  else if (state.currentView === 'home') loadHome();
  else if (state.currentView === 'topics') showTopics();
  else if (state.currentView === 'topicSetup') showTopicSetup(state.selectedTopic);
  else if (state.currentView === 'mocks') showMocks();
  else if (state.currentView === 'mockQuestion') renderMockQuestion();
  else if (state.currentView === 'mockReview') showMockReview(state.lastMockResult);
  else if (state.currentView === 'progress') showProgress();
  else if (state.currentView === 'roadmap') showRoadmap();
  else if (state.currentView === 'account') showAccount();
  else if (state.currentView === 'diagnostic') renderDiagnosticQuestion();
  else if (state.currentView === 'results') showResults(state.lastResults);
  else if (state.currentView === 'planGate') showPlanGate(state.lastPlanGate);
  else if (state.currentView === 'onboarding') showOnboarding();
  else if (state.currentView === 'drillQuestion') renderSessionQuestion();
  else if (state.currentView === 'drillSummary') showDrillSummary();
  else if (state.currentView === 'lesson') showLesson(state.lastOutcome);
  else if (state.currentView === 'correct') showCorrect(state.lastOutcome, state.lastQuestion);
  else if (state.currentView === 'feedback') showFeedback(state.lastOutcome, state.lastQuestion);
  else showLanding();
}
"""

# Let's insert I18N_JS right after const state = { ... };
state_end_pos = src.find("notice: '',\n};")
if state_end_pos != -1:
    insert_at = state_end_pos + len("notice: '',\n};")
    src = src[:insert_at] + "\n" + I18N_JS + src[insert_at:]
    print("Inserted I18N JavaScript engine successfully!")
else:
    print("Error: Could not find state object in index.html", file=sys.stderr)
    sys.exit(1)

INDEX_FILE.write_text(src, encoding="utf-8")
print("Saved index.html.")
