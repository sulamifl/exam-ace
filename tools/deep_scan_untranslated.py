import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding='utf-8')

html = (ROOT / 'app/web/index.html').read_text(encoding='utf-8')

# Search for template literal strings in JavaScript that have English text but no isRu or t() call
# E.g. `<button class="btn" ...>Some English Text</button>`
# or `<h2>Some English Title</h2>`
# or `<span class="badge">Some English Badge</span>`

# Let's find all HTML tags with text content inside the script tag
script_start = html.find('<script>')
script_end = html.rfind('</script>')
script_content = html[script_start:script_end]

# Regex for HTML tag contents inside template literals
tag_text_matches = re.finditer(r'>\s*([A-Z][a-zA-Z0-9,\'’\-\?\!\. ]{3,})\s*<', script_content)

potential_untranslated = []
for m in tag_text_matches:
    text = m.group(1).strip()
    # Filter out common JS/CSS/HTML artifacts
    if any(text.startswith(p) for p in ['http', 'JSON', 'NaN', 'MathJax', 'UTF', 'ID']):
        continue
    if any(text == p for p in ['A', 'B', 'C', 'D', 'Easy', 'Medium', 'Hard', 'OK', 'Cancel']):
        continue
    
    # Check context around the match (preceding 200 chars and following 200 chars)
    start = max(0, m.start() - 250)
    end = min(len(script_content), m.end() + 250)
    context = script_content[start:end]
    
    # If the context already contains isRu, state.lang, t(, or Russian characters, it is handled
    has_ru = bool(re.search(r'[а-яА-ЯёЁ]', context)) or 'isRu' in context or 'state.lang' in context or 't(' in context
    
    line_no = script_content[:m.start()].count('\n') + html[:script_start].count('\n') + 1
    if not has_ru:
        potential_untranslated.append((line_no, text, context[:100].replace('\n', ' ')))

print(f"Total potentially unhandled English strings: {len(potential_untranslated)}")
for line, txt, ctx in potential_untranslated[:30]:
    print(f"Line {line}: '{txt}'")
