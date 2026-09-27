import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def check():
    ru_data = json.load(open(ROOT / 'app/web/translations_ru.json', encoding='utf-8'))

    print("=== 1. CHECKING SKILLS ===")
    for k, v in ru_data.get('skills', {}).items():
        latin_words = [w for w in re.findall(r'[a-zA-Z]{3,}', v) if w.lower() not in ('sin', 'cos', 'tan', 'cot', 'log', 'mod', 'min', 'max', 'deg', 'rad', 'lim', 'det')]
        if latin_words:
            print(f"Skill '{k}': '{v}' -> unexpected latin words: {latin_words}")

    print("\n=== 2. CHECKING QUESTIONS FOR ENGLISH SENTENCES ===")
    english_words = re.compile(r'\b(the|which|following|suppose|given|calculate|find|value|answer|correct|option|because|solution|concept|trap|where|satisfies|is equal to)\b', re.IGNORECASE)

    flagged = 0
    for qid, q in ru_data.get('questions', {}).items():
        qtext = q.get('question', '')
        exp = q.get('explanation', '')
        m_q = english_words.findall(qtext)
        m_exp = english_words.findall(exp)
        if len(m_q) >= 2 or len(m_exp) >= 2:
            flagged += 1
            print(f"Question {qid}:")
            if len(m_q) >= 2:
                print(f"   qtext ({len(m_q)} matches: {m_q[:5]}): {qtext[:100]}")
            if len(m_exp) >= 2:
                print(f"   exp ({len(m_exp)} matches: {m_exp[:5]}): {exp[:100]}")

    print(f"\nTotal flagged questions with English text: {flagged}")

    print("\n=== 3. CHECKING TAXONOMY ===")
    tax = ru_data.get('taxonomy', {})
    for cat, items in tax.items():
        for k, v in items.items():
            if isinstance(v, str):
                latin = [w for w in re.findall(r'[a-zA-Z]{3,}', v) if w.lower() not in ('csca',)]
                if latin:
                    print(f"Taxonomy {cat}.{k}: '{v}' -> latin: {latin}")

if __name__ == '__main__':
    check()
