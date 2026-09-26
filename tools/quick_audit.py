import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding='utf-8')

ru = json.loads((ROOT / 'app/web/translations_ru.json').read_text(encoding='utf-8'))
questions = ru.get('questions', {})
lessons = ru.get('microLessons', {})
taxonomy = ru.get('taxonomy', {})
ui = ru.get('ui', {})

print("==================================================")
print("1. TRANSLATION DATABASE COVERAGE & INTEGRITY")
print("==================================================")
print(f"UI dictionary terms: {len(ui)}")
print(f"Questions translated: {len(questions)} / 255")
print(f"Micro-lessons translated: {len(lessons)} / 66")
print(f"Syllabus modules translated: {len(taxonomy.get('modules', {}))}")
print(f"Syllabus skills translated: {len(taxonomy.get('skills', {}))}")

# Check Cyrillic presence
q_no_cyrillic = []
for qid, q in questions.items():
    text = q.get('question', '')
    cyrillic = len(re.findall(r'[а-яА-ЯёЁ]', text))
    if cyrillic == 0:
        q_no_cyrillic.append((qid, text[:80]))

print(f"\nQuestions with 0 Cyrillic characters: {len(q_no_cyrillic)}")
for item in q_no_cyrillic[:5]:
    print(f"  - {item[0]}: {item[1]}")

l_no_cyrillic = []
for lid, l in lessons.items():
    text = l.get('keyIdea', '')
    cyrillic = len(re.findall(r'[а-яА-ЯёЁ]', text))
    if cyrillic == 0:
        l_no_cyrillic.append((lid, text[:80]))

print(f"Micro-lessons with 0 Cyrillic characters: {len(l_no_cyrillic)}")
for item in l_no_cyrillic[:5]:
    print(f"  - {item[0]}: {item[1]}")

# Check Options integrity
empty_options = 0
options_with_no_cyr_and_many_words = []
for qid, q in questions.items():
    opts = q.get('options', [])
    for opt in opts:
        if not opt.strip():
            empty_options += 1
        # If option has >3 English words and 0 Russian words (excluding pure math formulas)
        words = opt.split()
        if len(words) >= 3 and not re.search(r'[а-яА-ЯёЁ]', opt) and re.search(r'[a-zA-Z]{3,}', opt):
            # check if it's not just a formula like "O(n log n)" or "f(x) = x^2"
            if any(w.lower() in ['the', 'is', 'are', 'which', 'that', 'only', 'all', 'none'] for w in words):
                options_with_no_cyr_and_many_words.append((qid, opt))

print(f"Empty option count: {empty_options}")
print(f"Suspicious English options in Russian translation: {len(options_with_no_cyr_and_many_words)}")
for item in options_with_no_cyr_and_many_words[:5]:
    print(f"  - {item[0]}: {item[1]}")

# Check Solution Steps & Traps
empty_steps = sum(1 for q in questions.values() if not q.get('solutionSteps'))
empty_traps = sum(1 for q in questions.values() if not q.get('trap'))
print(f"Questions missing solution steps: {empty_steps}")
print(f"Questions missing trap explanations: {empty_traps}")

print("\n==================================================")
print("2. SCREEN-BY-SCREEN CODE AUDIT (app/web/index.html)")
print("==================================================")
index_html = (ROOT / 'app/web/index.html').read_text(encoding='utf-8')

screens = [
    ("Landing Page (showLanding)", "showLanding"),
    ("Diagnostic Test (renderDiagnosticQuestion)", "renderDiagnosticQuestion"),
    ("Diagnostic Results (showResults)", "showResults"),
    ("Personalized Roadmap (showPlanGate / showHome)", "showPlanGate"),
    ("Daily Plan / Dashboard (loadHome)", "loadHome"),
    ("Targeted Practice / Question (renderQuestion)", "renderQuestion"),
    ("Answer Feedback / Mistakes (showFeedback, showCorrect)", "showFeedback"),
    ("60-Second Micro-Lessons (showLesson)", "showLesson"),
    ("Similar Question / Twin Flow (showTwinResult)", "showTwinResult"),
    ("Topic Mastery & Drills (showTopics, showTopicSetup)", "showTopics"),
    ("Practice Drill Session (renderSessionQuestion, showDrillSummary)", "renderSessionQuestion"),
    ("Mock Exams (showMocks, renderMockQuestion, showMockResult, showMockReview)", "showMocks"),
    ("Analytics & Progress (showProgress)", "showProgress"),
    ("Onboarding Setup (showOnboarding)", "showOnboarding"),
    ("Auth & Account (showAuth, showAccount)", "showAuth"),
]

for name, symbol in screens:
    present = symbol in index_html
    # Count occurrences of isRu in that function block
    pos = index_html.find(f"function {symbol}(")
    if pos == -1:
        pos = index_html.find(f"{symbol} =")
    
    is_ru_count = 0
    if pos != -1:
        # scan next 4000 characters
        snippet = index_html[pos:pos+4000]
        is_ru_count = snippet.count("isRu") + snippet.count("state.lang")
    print(f"- {name}: {'OK' if present and is_ru_count > 0 else 'CHECK'} (isRu checks: {is_ru_count})")

print("\n==================================================")
print("3. TERMINOLOGY & GRAMMAR CHECKS")
print("==================================================")
# Check for common translation artifacts or poor machine translation phrasing
bad_phrases = [
    ("бумага", "paper (should be тест/экзамен/вариант)"),
    ("фальшивый", "mock (should be пробный)"),
    ("практика вопрос", "unnatural practice questions"),
    ("выход", "exit/logout (should be Выйти)"),
    ("подписаться", "subscribe"),
    ("премиум", "premium"),
]
for phrase, note in bad_phrases:
    count_q = sum(1 for q in questions.values() if phrase in str(q).lower())
    count_l = sum(1 for l in lessons.values() if phrase in str(l).lower())
    count_ui = sum(1 for v in ui.values() if phrase in str(v).lower())
    print(f"- Checked '{phrase}' ({note}): questions={count_q}, lessons={count_l}, ui={count_ui}")

