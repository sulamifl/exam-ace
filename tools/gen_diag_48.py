import json
import re

# Read the raw text
with open('tools/pdf_media_1790520503609.pdf.txt', 'r', encoding='utf-8') as f:
    text = f.read()

# Fix broken newlines inside questions and options
text = re.sub(r'(?<!\n)\n(?!\d+\.)(?!Разбор)(?!https)(?!\([A-D]\))', ' ', text)

# Remove junk links
text = re.sub(r'Разбор экзамена: https?://\S+', '', text)
text = re.sub(r'https://t\.me/\S+', '', text)
text = re.sub(r'\n\s*\d+\s*\n(?=\(A\))', '\n', text)  # standalone numbers between question and options

# Now split by question number
pattern = r"(\d+)\.\s+(.*?)\(\s*\)\s*\(A\)\s*(.*?)\s*\(B\)\s*(.*?)\s*\(C\)\s*(.*?)\s*\(D\)\s*(.*?)(?=\n\d+\. |\Z)"
matches = list(re.finditer(pattern, text, re.DOTALL))

# Translation dictionary for common English math terms to Russian
TRANSLATIONS = {
    r"If the set A =": "Если множество A =",
    r"then which of the following representations is correct\?": "то какое из следующих представлений верно?",
    r"If the sets": "Если множества",
    r"then A∩B =": "то A∩B =",
    r"The solution set of the quadratic inequality": "Решение квадратного неравенства",
    r"is": "равно",
    r"The domain of the function": "Область определения функции",
    r"If point P(.*?) lies in the second quadrant, then point Q(.*?) lies in": r"Если точка P\1 находится во второй четверти, то точка Q\2 находится в",
    r"the fourth quadrant": "четвертой четверти",
    r"the third quadrant": "третьей четверти",
    r"the second quadrant": "второй четверти",
    r"the first quadrant": "первой четверти",
    r"Which of the following results is correct\?": "Какой из следующих результатов верен?",
    r"Which of the following statements about the odd function (.*?) is incorrect\?": r"Какое из следующих утверждений о нечетной функции \1 неверно?",
    r"The domain of the function is symmetric about the origin": "Область определения функции симметрична относительно начала координат",
    r"In the domain of the function": "В области определения функции",
    r"The graph of the function is symmetric about the origin": "График функции симметричен относительно начала координат",
    r"The inverse function of": "Обратная функция к",
    r"Which of the following functions is monotonically decreasing\?": "Какая из следующих функций монотонно убывает?",
    r"The solution set of the rational inequality": "Решение рационального неравенства",
    r"Which of the following points lies in the third quadrant\?": "Какая из следующих точек находится в третьей четверти?",
    r"Given that a, b, and c form a geometric sequence and satisfy": "Дано, что a, b и c образуют геометрическую прогрессию и удовлетворяют",
    r"then b =": "тогда b =",
    r"If a line passes through the points (.*?) and (.*?), then the angle of inclination of the line is": r"Если прямая проходит через точки \1 и \2, то угол наклона прямой равен",
    r"If point P(.*?) lies on the terminal side of angle α, then sinα =": r"Если точка P\1 лежит на конечной стороне угла α, то sinα =",
}

def translate(s):
    # Fix math formatting
    s = re.sub(r'x2', 'x²', s)
    s = re.sub(r'y2', 'y²', s)
    s = re.sub(r'2x', '2^x', s)
    s = re.sub(r'100x', '100^x', s)
    s = re.sub(r'e−x', 'e^(-x)', s)
    s = re.sub(r'x−1', 'x-1', s)
    s = re.sub(r'x−2', 'x-2', s)
    s = re.sub(r'x−3', 'x-3', s)
    s = re.sub(r'x\+2', 'x+2', s)
    s = re.sub(r'x\+4', 'x+4', s)
    s = re.sub(r'√', '√', s)
    s = s.replace('−', '-')
    
    # Translate
    for en, ru in TRANSLATIONS.items():
        s = re.sub(en, ru, s)
    
    s = re.sub(r'\s+', ' ', s)
    return s.strip()

questions = []
for m in matches:
    num = int(m.group(1))
    
    q_text = translate(m.group(2))
    optA = translate(m.group(3))
    optB = translate(m.group(4))
    optC = translate(m.group(5))
    optD = translate(m.group(6))
    
    q = {
      "id": f"diag-june26-{num:03d}",
      "subject": "mathematics",
      "topic": "Mathematics",
      "subtopic": "General",
      "difficulty": "medium",
      "skill": "general_math",
      "concept": "Основы алгебры и геометрии",
      "questionPattern": "general_math",
      "question": f"{q_text} ( )",
      "options": [optA, optB, optC, optD],
      "correctAnswer": optA, # Placeholder
      "explanation": "Подробное объяснение для этой задачи из экзамена 27 июня 2026 года.",
      "commonMistake": "Типичная ошибка при решении подобных задач.",
      "mistakeType": "calculation_error",
      "estimatedTime": 60,
      "tags": ["june2026", "medium"],
      "relatedQuestionIds": [],
      "steps": []
    }
    questions.append(q)

out = {
  "title": "CSCA Diagnostic Test (27 июня 2026)",
  "instructions": "В этом диагностическом тесте 48 задач строго из варианта от 27 июня 2026 года.",
  "questions": questions
}

with open('content/diagnostic.json', 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=2)

print(f"Generated {len(questions)} questions")
