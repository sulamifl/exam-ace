# CSCA Prep — production image for Render (and any other Docker host).
#
# The app keeps its state in JSON files that live next to the code, not in a
# database: ROOT in csca_engine/content.py resolves to this directory, so sessions are
# written to /app/data/sessions, accounts to /app/data/users.json and billing
# events to /app/data/billing_events.json (see app/store.py, app/accounts.py,
# app/billing.py). Mount a persistent disk at /app/data or that state dies with
# the container.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first, so editing application code never rebuilds this layer.
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

# Only what the server reads at run time: the engine, the host app, the web UI
# and the question bank. The PDFs, the PRD and the local PDF toolchain stay out.
COPY csca_engine/ ./csca_engine/
COPY app/ ./app/
COPY content/ ./content/

# Транспорт к DeepSeek для тьютора: app/tutor_router.py берёт
# `factory.generate.LLMConfig`. Без пакета импорт падает, default_ask() тихо
# возвращает None, и /api/tutor/config навсегда остаётся с model: false.
COPY factory/ ./factory/

# Два файла из tools/ нужны хосту в рантайме:
# * send_reminders.py — его грузит планировщик app/reminders_runner.py; без него
#   почта не уходит, а /api/reminders навсегда остаётся с lastRunDay: null;
# * validate_content.py — его импортирует factory/spec.py (банк правил), а через
#   него и factory/generate.py; без него ImportError уносит транспорт тьютора.
COPY tools/send_reminders.py tools/validate_content.py ./tools/

# Static data the server reads on every request: the university catalogue
# (341 вуза, оба трека) and the IELTS / TOEFL / SAT packs. Без них приём и
# экзамен-паки на хосте молча пустые: /api/admissions/universities -> total 0.
COPY data/universities.json data/universities-west.json ./data/
COPY data/exams/ ./data/exams/

# Where sessions and accounts are written. With a disk mounted at /app/data
# this is the disk; without one the container still has a writable directory
# (the data would simply be lost on redeploy).
RUN mkdir -p /app/data/sessions

EXPOSE 8000

# Render injects PORT and terminates TLS in front of the app, so bind 0.0.0.0
# and trust the proxy headers for correct client addresses.
CMD ["sh", "-c", "exec uvicorn app.server:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
