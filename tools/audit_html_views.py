import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def audit_html():
    html_text = (ROOT / 'app/web/index.html').read_text(encoding='utf-8')
    
    # Let's inspect each function in index.html
    # Find all function declarations
    functions = re.findall(r'function\s+([a-zA-Z0-9_]+)\s*\([^)]*\)\s*\{', html_text)
    print(f"Total functions: {len(functions)}")

    # Check for hardcoded English texts in render functions
    # For example, look for card headers, buttons, labels that don't have isRu or t(...)
    # Let's check specific functions:
    view_functions = [
        'showLanding', 'showOnboarding', 'showAuth', 'showAccount',
        'renderDiagnosticQuestion', 'submitDiagnostic', 'showResults', 'showDiagnosticReview',
        'showPlanGate', 'loadHome', 'completeBlock', 'missedDay',
        'renderQuestion', 'solutionBlock', 'showCorrect', 'showFeedback', 'showLesson', 'showTwinResult',
        'showTopics', 'showTopicSetup', 'startDrill', 'renderSessionQuestion', 'showDrillSummary',
        'showMocks', 'startMock', 'renderMockQuestion', 'submitMock', 'showMockResult', 'showMockReview',
        'showProgress', 'showRoadmap'
    ]

    for vf in view_functions:
        idx = html_text.find(f'function {vf}')
        if idx == -1:
            print(f"WARNING: function {vf} not found!")
            continue
        # Find next function or end
        next_idx = len(html_text)
        for other in view_functions:
            if other != vf:
                pos = html_text.find(f'function {other}', idx + len(vf))
                if pos != -1 and pos < next_idx:
                    next_idx = pos
        fn_code = html_text[idx:next_idx]
        
        has_isRu = 'isRu' in fn_code or 't(' in fn_code
        print(f"Function {vf:25s}: len={len(fn_code):5d}, has isRu/t={has_isRu}")

if __name__ == '__main__':
    audit_html()
