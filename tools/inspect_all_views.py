import re
import sys
from pathlib import Path

content = Path("app/web/index.html").read_text(encoding="utf-8")

# Let's inspect showLanding
idx_landing = content.find("function showLanding(")
idx_landing_end = content.find("function handleHeroPreviewPick(", idx_landing)
landing_code = content[idx_landing:idx_landing_end]

print("=== showLanding lines ===")
lines = landing_code.splitlines()
print(f"Total lines in showLanding: {len(lines)}")
for i, line in enumerate(lines):
    # show section tags and headers
    if any(k in line for k in ["<h1", "<h2", "<h3", "id=\"sec-", "class=\"landing-sec", "class=\"dash-cta-btn"]):
        print(f"{i}: {line.strip()[:100]}")
