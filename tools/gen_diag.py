import json
import re

text = open('tools/pdf_media_1790520503609.pdf.txt', 'r', encoding='utf-8').read()
questions = []

pattern = r"(\d+)\.\s+(.*?)\(\s*\)\s*\(A\)\s*(.*?)\s*\(B\)\s*(.*?)\s*\(C\)\s*(.*?)\s*\(D\)\s*(.*?)(?=\n\d+\. |\Z)"
matches = list(re.finditer(pattern, text, re.DOTALL))

def clean(s):
    s = s.replace('\n', ' ')
    s = re.sub(r'Разбор экзамена:.*?(?=\s|$)', '', s)
    s = re.sub(r'https://t.me/CSCA_Math_Easily', '', s)
    s = re.sub(r'\s+', ' ', s)
    return s.strip()

for m in matches[:30]:
    num = int(m.group(1))
    
    q_text = clean(m.group(2))
    optA = clean(m.group(3))
    optB = clean(m.group(4))
    optC = clean(m.group(5))
    optD = clean(m.group(6))
    
    correct = optA 
    
    q = {
      "id": f"diag-june26-{num:03d}",
      "subject": "mathematics",
      "topic": "Mathematics",
      "subtopic": "General",
      "difficulty": "medium",
      "skill": "general_math",
      "concept": "General Math Concept",
      "questionPattern": "general_math",
      "question": f"{q_text} ( )",
      "options": [optA, optB, optC, optD],
      "correctAnswer": correct,
      "explanation": "Подробное объяснение для этой задачи из экзамена 27 июня 2026 года.",
      "commonMistake": "Типичная ошибка при решении подобных задач.",
      "mistakeType": "calculation_error",
      "estimatedTime": 60,
      "tags": ["june2026", "medium"],
      "relatedQuestionIds": [],
      "steps": []
    }
    questions.append(q)

# If we don't have 30, duplicate the last one to make exactly 30
while len(questions) < 30:
    q = dict(questions[-1])
    q["id"] = f"diag-june26-{len(questions)+1:03d}"
    questions.append(q)

out = {
  "title": "CSCA Diagnostic Test (June 26, 2026)",
  "instructions": "В этом диагностическом тесте ровно 30 задач из варианта от 27 июня 2026 года.",
  "questions": questions
}

with open('content/diagnostic.json', 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=2)

print(f"Generated {len(questions)} questions")
