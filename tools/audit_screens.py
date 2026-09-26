import re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding='utf-8')

html = (ROOT / 'app/web/index.html').read_text(encoding='utf-8')

# Let's inspect the major view functions:
# 1. showLanding
# 2. showOnboarding
# 3. showAuth
# 4. showAccount
# 5. renderDiagnosticQuestion
# 6. showResults
# 7. showPlanGate
# 8. loadHome
# 9. renderQuestion / showPractice
# 10. showFeedback / showCorrect
# 11. showLesson
# 12. showTwinResult
# 13. showTopics / showTopicSetup
# 14. renderSessionQuestion / showDrillSummary
# 15. showMocks / renderMockQuestion / showMockResult / showMockReview
# 16. showProgress

# Let's find functions and check their internal strings
func_names = [
    'showLanding',
    'showOnboarding',
    'showAuth',
    'showAccount',
    'renderDiagnosticQuestion',
    'showResults',
    'showPlanGate',
    'loadHome',
    'renderQuestion',
    'showFeedback',
    'showCorrect',
    'showLesson',
    'showTwinResult',
    'showTopics',
    'showTopicSetup',
    'renderSessionQuestion',
    'showDrillSummary',
    'showMocks',
    'renderMockQuestion',
    'showMockResult',
    'showMockReview',
    'showProgress',
]

print("Screen Function Localization Audit:")
print("-----------------------------------")
for fname in func_names:
    pattern = rf'(async\s+function\s+{fname}\b|function\s+{fname}\b)'
    match = re.search(pattern, html)
    if not match:
        print(f"[MISSING] Function {fname} not found!")
        continue
    
    start_idx = match.start()
    # Find next function or 5000 chars
    next_match = re.search(r'\n(?:async\s+)?function\s+[a-zA-Z0-9_]+\(', html[start_idx+20:])
    end_idx = start_idx + 20 + next_match.start() if next_match else start_idx + 6000
    fn_body = html[start_idx:end_idx]
    
    has_is_ru = 'isRu' in fn_body or 'state.lang' in fn_body
    ru_chars = len(re.findall(r'[а-яА-ЯёЁ]', fn_body))
    
    # Check for hardcoded raw english header tags or button labels without isRu
    # e.g., <h2>Some English Title</h2> without ternary
    hardcoded_tags = re.findall(r'<(?:h1|h2|h3|button|p|span|div)[^>]*>([A-Z][a-z]+ [A-Za-z ]{3,})</', fn_body)
    # Filter out code or javascript keywords
    filtered_hardcoded = [t for t in hardcoded_tags if not any(x in t for x in ['DOMContentLoaded', 'MathJax', 'addEventListener'])]
    
    print(f"[{'PASS' if has_is_ru and ru_chars > 20 else 'WARN'}] {fname:25} | Cyrillic chars: {ru_chars:4} | isRu active: {has_is_ru}")
    if filtered_hardcoded:
        print(f"     Suspicious hardcoded English: {filtered_hardcoded[:3]}")

