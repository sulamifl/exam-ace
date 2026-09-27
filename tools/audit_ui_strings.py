import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def audit():
    print("=== AUDITING TRANSLATIONS & TEXTS ===")
    
    # 1. Check translations_ru.json
    ru_path = ROOT / "app" / "web" / "translations_ru.json"
    ru_data = json.loads(ru_path.read_text(encoding="utf-8"))
    
    print(f"Loaded {ru_path.name}:")
    print(f"  - Questions: {len(ru_data.get('questions', {}))}")
    print(f"  - Skills: {len(ru_data.get('skills', {}))}")
    print(f"  - Taxonomy topics: {len(ru_data.get('taxonomy', {}).get('topics', {}))}")
    print(f"  - Taxonomy subtopics: {len(ru_data.get('taxonomy', {}).get('subtopics', {}))}")
    print(f"  - MicroLessons: {len(ru_data.get('microLessons', {}))}")

    # Check diagnostic questions in content/diagnostic.json
    diag_path = ROOT / "content" / "diagnostic.json"
    diag_raw = json.loads(diag_path.read_text(encoding="utf-8"))
    diag_data = diag_raw.get("questions", diag_raw) if isinstance(diag_raw, dict) else diag_raw
    
    untranslated_diag = []
    english_in_diag_ru = []
    
    # Common English words that shouldn't appear in Russian explanations/questions unless math formulas
    english_word_regex = re.compile(r'\b(which of the following|calculate|find the value|suppose that|given that|let|where|satisfies|is equal to|the correct answer is|because|therefore|notice that|we have|substituting)\b', re.IGNORECASE)

    for q in diag_data:
        qid = q["id"]
        if qid not in ru_data.get("questions", {}):
            untranslated_diag.append(qid)
        else:
            q_ru = ru_data["questions"][qid]
            # Check question text
            q_text = q_ru.get("question", "")
            matches = english_word_regex.findall(q_text)
            if matches:
                english_in_diag_ru.append((qid, "question", matches, q_text[:60]))
            
            exp_text = q_ru.get("explanation", "")
            exp_matches = english_word_regex.findall(exp_text)
            if exp_matches:
                english_in_diag_ru.append((qid, "explanation", exp_matches, exp_text[:60]))

    print(f"\nDiagnostic Questions ({len(diag_data)} total):")
    print(f"  - Untranslated: {len(untranslated_diag)}")
    if untranslated_diag:
        print(f"    IDs: {untranslated_diag[:5]}")
    print(f"  - English phrases detected in RU translations: {len(english_in_diag_ru)}")
    for item in english_in_diag_ru[:5]:
        print(f"    {item[0]} [{item[1]}]: found {item[2]} in '{item[3]}...'")

    # Check question bank content/bank/*.json
    bank_dir = ROOT / "content" / "bank"
    total_bank_q = 0
    untranslated_bank = []
    for f in bank_dir.glob("*.json"):
        qs = json.loads(f.read_text(encoding="utf-8"))
        for q in qs:
            total_bank_q += 1
            qid = q["id"]
            if qid not in ru_data.get("questions", {}):
                untranslated_bank.append((f.name, qid))
                
    print(f"\nBank Questions ({total_bank_q} total across bank/):")
    print(f"  - Untranslated: {len(untranslated_bank)}")
    if untranslated_bank:
        print(f"    First 5 missing: {untranslated_bank[:5]}")

    # Check HTML for untranslated dynamic variables
    html_path = ROOT / "app" / "web" / "index.html"
    html_text = html_path.read_text(encoding="utf-8")
    
    # Check for suspected unlocalized places
    patterns_to_check = [
        "result.levelDescription",
        "result.recommendedIntensity",
        "week.target",
        "week.label",
        "week.reason",
        "module.reason",
        "pattern.reason",
        "taskTypeLabel",
        "block.reason",
        "attempt.mistakeType",
    ]
    print("\nChecking dynamic string bindings in index.html:")
    for pat in patterns_to_check:
        count = html_text.count(pat)
        print(f"  - {pat}: found {count} times")

if __name__ == "__main__":
    audit()
