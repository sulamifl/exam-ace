import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def audit_landing():
    text = (ROOT / 'app/web/index.html').read_text(encoding='utf-8')
    start = text.find('function showLanding')
    end = text.find('function f(', start)
    landing_code = text[start:end]

    print("=== AUDITING SHOWLANDING FOR HARDCODED TEXTS ===")
    matches = re.findall(r'>([^<>${}]+)<', landing_code)
    suspicious = []
    for m in matches:
        clean = m.strip()
        if clean and re.search(r'[a-zA-Z]{3,}', clean) and not re.search(r'[\u0400-\u04FF]', clean):
            if clean not in ('·', '✓', '→', '⚡', 'CSS', 'HTML', 'min', 'sec', 'CSCA', 'JSON', 'OK'):
                suspicious.append(clean)
    
    print(f"Suspicious plain tags in showLanding: {len(suspicious)}")
    for s in suspicious:
        print("  -", s)

if __name__ == '__main__':
    audit_landing()
