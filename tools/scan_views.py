import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def scan_views_for_english():
    text = (ROOT / 'app/web/index.html').read_text(encoding='utf-8')

    # Look for functions where UI HTML is constructed
    # We want to check all html`...` or innerHTML = `...`
    # and find any hardcoded English text that is outside of `${isRu ? ... : ...}` or `${t(...) }`
    
    # Let's inspect specific views
    views = [
        'showAccount',
        'showResults',
        'showDiagnosticReview',
        'showPlanGate',
        'loadHome',
        'renderQuestion',
        'showCorrect',
        'showFeedback',
        'showLesson',
        'showTwinResult',
        'showTopics',
        'showTopicSetup',
        'startDrill',
        'renderSessionQuestion',
        'showDrillSummary',
        'showMocks',
        'startMock',
        'renderMockQuestion',
        'submitMock',
        'showMockResult',
        'showMockReview',
        'showProgress',
        'showRoadmap'
    ]

    print("=== SCANNING VIEWS FOR POTENTIAL UNTRANSLATED SECTIONS ===")
    for v in views:
        pattern = re.compile(rf'function\s+{v}\s*\([^)]*\)\s*\{{(.*?)\n\}}', re.DOTALL)
        m = pattern.search(text)
        if not m:
            # Maybe nested braces, let's find by slice
            start = text.find(f'function {v}')
            # find next function
            next_fn = text.find('\nfunction ', start + len(v))
            if next_fn == -1:
                next_fn = len(text)
            fn_code = text[start:next_fn]
        else:
            fn_code = m.group(1)

        # Check if isRu is defined
        has_isru = 'isRu' in fn_code or 'state.lang' in fn_code

        # Find raw english words inside html tags like >English Text<
        # Exclude code/variable bindings like >${...}<
        raw_tags = re.findall(r'>([^<>${}]+)<', fn_code)
        suspicious = []
        for tag in raw_tags:
            tag_clean = tag.strip()
            if not tag_clean:
                continue
            # If it contains ASCII letters and has at least one common English word
            if re.search(r'[a-zA-Z]{3,}', tag_clean) and not re.search(r'[\u0400-\u04FF]', tag_clean):
                # Filter out pure css, classes, numbers, svg, or common abbreviations
                if tag_clean not in ('·', '✓', '→', '⚡', 'CSS', 'HTML', 'min', 'sec', 'CSCA', 'JSON', 'OK'):
                    suspicious.append(tag_clean)

        print(f"View {v:22s} | isRu: {str(has_isru):5s} | Suspicious static text ({len(suspicious)}): {suspicious[:5]}")

if __name__ == '__main__':
    scan_views_for_english()
