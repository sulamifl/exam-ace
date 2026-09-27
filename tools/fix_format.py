import json
import glob

def fix_file(filepath):
    with open(filepath, encoding='utf-8') as f:
        data = json.load(f)
    
    questions = data.get("questions", [])
    fixed = 0
    
    for q in questions:
        question_text = q.get("question", "")
        # Rule 1: Fix trailing periods after ( )
        if question_text.strip().endswith("( )."):
            q["question"] = question_text.strip()[:-1]
            fixed += 1
            
    if fixed > 0:
        with open(filepath, "w", encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print(f"Fixed {fixed} questions in {filepath}")
    else:
        print(f"No fixes needed in {filepath}")

for file in glob.glob("content/*.json"):
    fix_file(file)
