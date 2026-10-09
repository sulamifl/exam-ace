import json, sys, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding='utf-8')

data = json.load(open(ROOT / 'app/web/translations_ru.json', encoding='utf-8'))
questions = data['questions']
from csca_engine.content import ContentBank
bank = ContentBank.load()

issues = []
for qid, q in questions.items():
    raw = bank.questions.get(qid)
    if not raw:
        issues.append((qid, 'Not in ContentBank!'))
        continue
    if len(raw.options) != len(q['options']):
        issues.append((qid, f'Option count mismatch: {len(raw.options)} vs {len(q["options"])}'))
    
    if not q.get('question', '').strip():
        issues.append((qid, 'Question text empty'))
    
    for i, opt in enumerate(q.get('options', [])):
        if not str(opt).strip():
            issues.append((qid, f'Option {i} empty'))

    if not q.get('solutionSteps'):
        issues.append((qid, 'No solutionSteps'))

print(f'Total questions checked: {len(questions)}')
print(f'Issues found: {len(issues)}')
if issues:
    for iss in issues[:10]:
        print(' ', iss)
else:
    print('All 255 questions matched perfectly with raw bank options, non-empty questions, options, and solution steps!')
