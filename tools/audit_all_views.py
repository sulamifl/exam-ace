import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def audit_all_views_detailed():
    text = (ROOT / 'app/web/index.html').read_text(encoding='utf-8')

    views = [
        'showOnboarding', 'showAuth', 'showAccount', 'startDiagnostic',
        'renderDiagnosticQuestion', 'submitDiagnostic', 'showResults',
        'showDiagnosticReview', 'showPlanGate', 'loadHome',
        'renderQuestion', 'showCorrect', 'showFeedback', 'showLesson',
        'showTwinResult', 'showTopics', 'showTopicSetup', 'startDrill',
        'renderSessionQuestion', 'showDrillSummary', 'showMocks',
        'startMock', 'renderMockQuestion', 'submitMock', 'showMockResult',
        'showMockReview', 'showProgress', 'showRoadmap'
    ]

    for v in views:
        start = text.find(f'function {v}')
        if start == -1:
            continue
        next_fn = text.find('\nfunction ', start + len(v))
        if next_fn == -1:
            next_fn = len(text)
        fn_code = text[start:next_fn]

        # Find string literals in JS code like 'something' or "something"
        # We want to find strings that are displayed to users
        # For example, in html`...`
        html_blocks = re.findall(r'html`([\s\S]*?)`', fn_code)
        
        # Check all plain text inside >...< in html_blocks
        suspicious = []
        for hb in html_blocks:
            # remove expressions ${...}
            # Note: handle nested braces simply
            cleaned_hb = re.sub(r'\$\{[^{}]*\}', '', hb)
            # repeat once for 1-level nested
            cleaned_hb = re.sub(r'\$\{[^{}]*\}', '', cleaned_hb)
            tags = re.findall(r'>([^<]+)<', cleaned_hb)
            for t in tags:
                clean = t.strip()
                if clean and re.search(r'[a-zA-Z]{3,}', clean) and not re.search(r'[\u0400-\u04FF]', clean):
                    if clean not in ('·', '✓', '→', '⚡', 'CSS', 'HTML', 'min', 'sec', 'CSCA', 'JSON', 'OK', 'CSCA Prep', 'Exam Ace'):
                        # check if it looks like English text
                        if any(w in clean.lower() for w in ['the', 'and', 'for', 'with', 'you', 'your', 'question', 'exam', 'test', 'score', 'plan', 'week', 'target', 'topic', 'hint', 'step', 'why', 'how', 'avoid', 'review', 'back', 'start', 'next', 'cancel', 'save', 'discard', 'resume', 'finish', 'submit']):
                            suspicious.append(clean)
        
        if suspicious:
            print(f"\n[VIEW {v}] Suspicious English texts in HTML template:")
            for s in suspicious:
                print(f"  - '{s}'")

if __name__ == '__main__':
    audit_all_views_detailed()
