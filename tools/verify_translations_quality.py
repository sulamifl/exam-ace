import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding='utf-8')

data = json.loads(Path('app/web/translations_ru.json').read_text(encoding='utf-8'))
questions = data.get('questions', {})
lessons = data.get('microLessons', {})
taxonomy = data.get('taxonomy', {})

print(f"Total translated questions: {len(questions)}")
print(f"Total translated micro-lessons: {len(lessons)}")

empty_q = [qid for qid, q in questions.items() if not q.get('question') or not q.get('options')]
print(f"Questions with empty fields: {len(empty_q)}")

empty_l = [lid for lid, l in lessons.items() if not l.get('title') or not l.get('keyIdea')]
print(f"Lessons with empty fields: {len(empty_l)}")

mismatched_options = []
from csca_engine.content import ContentBank
bank = ContentBank.load()
raw_questions = bank.questions
for qid, q in questions.items():
    raw = raw_questions.get(qid)
    if raw and len(raw.options) != len(q.get('options', [])):
        mismatched_options.append((qid, len(raw.options), len(q.get('options', []))))

print(f"Mismatched options counts: {len(mismatched_options)}")

# Let's sample 5 questions
print("\n--- SAMPLE QUESTIONS ---")
for qid in list(questions.keys())[:5]:
    q = questions[qid]
    print(f"\n[{qid}] {q['question']}")
    for i, opt in enumerate(q['options']):
        print(f"  ({chr(65+i)}) {opt}")
    if q.get('solutionSteps'):
        print("  Шаги решения:")
        for s in q['solutionSteps']:
            print(f"    - {s}")

# Let's sample 3 micro-lessons
print("\n--- SAMPLE MICRO-LESSONS ---")
for lid in list(lessons.keys())[:3]:
    l = lessons[lid]
    print(f"\n[{lid}] {l['title']}")
    print(f"  Ключевая идея: {l['keyIdea']}")
    print(f"  Пример: {l['example']}")
    print(f"  Ловушка: {l['trap']}")
    print(f"  Запомните: {l['rememberThis']}")
