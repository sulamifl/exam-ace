import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding='utf-8')

html = (ROOT / 'app/web/index.html').read_text(encoding='utf-8')

# Find all setActions calls
action_matches = re.finditer(r'label:\s*([\'"`][^\'"`]+[\'"`])', html)
print("=== SETACTIONS LABELS ===")
for m in action_matches:
    line_no = html[:m.start()].count('\n') + 1
    val = m.group(1)
    # Check if ternary isRu or state.lang is used around it
    surrounding = html[max(0, m.start() - 100):min(len(html), m.end() + 100)]
    if 'isRu' not in surrounding and 'state.lang' not in surrounding and 't(' not in surrounding and not re.search(r'[а-яА-ЯёЁ]', surrounding):
        print(f"Line {line_no}: {val}")

# Find any alert(...) or error banner calls
alert_matches = re.finditer(r'alert\(([\'"`][^\'"`]+[\'"`])\)', html)
print("\n=== ALERT CALLS ===")
for m in alert_matches:
    line_no = html[:m.start()].count('\n') + 1
    val = m.group(1)
    surrounding = html[max(0, m.start() - 100):min(len(html), m.end() + 100)]
    if 'isRu' not in surrounding and 'state.lang' not in surrounding and not re.search(r'[а-яА-ЯёЁ]', surrounding):
        print(f"Line {line_no}: {val}")

