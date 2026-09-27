import json

with open("content/diagnostic.json", encoding="utf-8") as f:
    diag = json.load(f)

with open("content/mock-test-1.json", encoding="utf-8") as f:
    mock = json.load(f)

# The first 10 are already there. We need 18 more to reach 28.
# We will just pick 18 questions from mock-test-1.json that cover different topics.
existing_topics = [q["topic"] for q in diag["questions"]]
additional_questions = mock["questions"][:18]

# Change IDs to diag-real-XXX to avoid duplicates if they were to be loaded in the same session
for i, q in enumerate(additional_questions):
    q["id"] = f"diag-real-0{11 + i}"

diag["questions"].extend(additional_questions)
diag["questionCount"] = len(diag["questions"])

# Update module distribution
dist = {}
for q in diag["questions"]:
    dist[q["topic"]] = dist.get(q["topic"], 0) + 1
diag["moduleDistribution"] = dist

# Update duration (approx 90 seconds per question)
diag["durationMinutes"] = round(len(diag["questions"]) * 1.5)

with open("content/diagnostic.json", "w", encoding="utf-8") as f:
    json.dump(diag, f, indent=2, ensure_ascii=False)

print(f"Diagnostic test now has {diag['questionCount']} questions.")
