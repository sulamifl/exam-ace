import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')

content = Path("app/web/index.html").read_text(encoding="utf-8")

# Let's search for English strings inside template literals `...` in view functions
patterns = [
    r'>\s*[A-Z][a-z]+ [a-z]+[^<]*<',
    r'label:\s*\'[A-Z][a-z]+',
]

print("Searching for potential unhandled English labels...")
for m in re.finditer(r'label:\s*\'([^\']+)\'', content):
    line_no = content[:m.start()].count('\n') + 1
    val = m.group(1)
    if not val.startswith('/') and not val.startswith('http') and len(val) > 2:
        # Check if it has isRu nearby
        chunk = content[max(0, m.start()-100):min(len(content), m.end()+100)]
        if 'isRu' not in chunk and 'state.lang' not in chunk:
            print(f"Line {line_no}: {val}")
