import json
import glob
import sys

with open("tools/validate_output.txt", "w", encoding="utf-8") as out_file:
    def check_file(filepath):
        with open(filepath, encoding='utf-8') as f:
            data = json.load(f)
        
        questions = data.get("questions", [])
        issues = []
        
        for i, q in enumerate(questions):
            question_text = q.get("question", "")
            options = q.get("options", [])
            
            if not question_text.strip().endswith("( )") and not question_text.strip().endswith("()"):
                issues.append(f"Q{i+1} ({q['id']}): Does not end with '( )'. Text: {question_text}")
            
            if len(options) != 4:
                issues.append(f"Q{i+1} ({q['id']}): Has {len(options)} options instead of 4.")
                
            if "\n" in question_text:
                issues.append(f"Q{i+1} ({q['id']}): Contains newlines.")
                
        out_file.write(f"--- {filepath} ---\n")
        out_file.write(f"Total questions: {len(questions)}\n")
        out_file.write(f"Formatting issues found: {len(issues)}\n")
        for issue in issues[:5]:
            out_file.write(f"  - {issue}\n")
        if len(issues) > 5:
            out_file.write(f"  ... and {len(issues)-5} more.\n")
        out_file.write("\n")

    for file in glob.glob("content/*.json"):
        check_file(file)
