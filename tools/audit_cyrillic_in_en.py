import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def check_cyrillic_leaks():
    text = (ROOT / 'app/web/index.html').read_text(encoding='utf-8')
    
    # We want to ensure no Cyrillic text is unconditional in HTML templates
    # Split text into lines
    lines = text.splitlines()
    cyrillic_re = re.compile(r'[\u0400-\u04FF]')
    
    unconditional_cyrillic = []
    
    for i, line in enumerate(lines, 1):
        if not cyrillic_re.search(line):
            continue
        # Allow comments
        stripped = line.strip()
        if stripped.startswith('//') or stripped.startswith('/*') or stripped.startswith('*') or stripped.startswith('<!--'):
            continue
        # Allow I18N.ru object definition
        if 710 <= i <= 950:
            continue
        # Allow topicMetaRu
        if 'topicMetaRu' in line or (2640 <= i <= 2675):
            continue
        # Check if line contains isRu or ? or case 'ru' or state.lang
        has_guard = any(k in line for k in ['isRu', 'state.lang', '?', 'case ', 'locale', 'tMistakeType', 'tDifficulty', 'tStatus', 'tPlanBlock', 'RU_DATA'])
        if not has_guard:
            # Let's check context (lines before)
            context = "\n".join(lines[max(0, i-4):i])
            if not any(k in context for k in ['isRu', 'state.lang ===', 'if (isRu', 'case ']):
                unconditional_cyrillic.append((i, stripped))

    print(f"Total lines with Cyrillic: {sum(1 for l in lines if cyrillic_re.search(l))}")
    print(f"Potentially unguarded Cyrillic lines: {len(unconditional_cyrillic)}")
    for line_num, l in unconditional_cyrillic[:15]:
        print(f"  Line {line_num}: {l[:90]}")

if __name__ == '__main__':
    check_cyrillic_leaks()
