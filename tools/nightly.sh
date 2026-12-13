#!/bin/sh
# Ночной прогон: банк цел → карантин посчитан по свежим сессиям → видно,
# сколько ревью нужно до полного плана моков. Человек здесь не нужен: всё,
# что делает скрипт, — читает данные и пишет отчёт в лог.
#
# Cron (раз в сутки, 03:15 по местному времени сервера):
#     15 3 * * * cd /path/to/exam-ace && ./tools/nightly.sh
#
# Переменные: PYTHON (по умолчанию .venv/bin/python), MIN_ATTEMPTS (10).
set -eu

cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-.venv/bin/python}"
if [ ! -x "$PYTHON" ]; then
    PYTHON=python3
fi
MIN_ATTEMPTS="${MIN_ATTEMPTS:-10}"
LOG="factory/work/nightly.log"
mkdir -p factory/work

stamp() {
    date "+%Y-%m-%d %H:%M:%S"
}

# Первый красный шаг останавливает ночь: недоделанный прогон хуже пропущенного,
# потому что карантин, посчитанный по битому банку, выглядит как настоящий.
run() {
    echo "== $(stamp) · $*" >>"$LOG"
    if ! "$@" >>"$LOG" 2>&1; then
        echo "!! $(stamp) · шаг упал: $*" >>"$LOG"
        echo "ночь остановлена на шаге: $*"
        tail -n 20 "$LOG"
        exit 1
    fi
}

run "$PYTHON" tools/validate_content.py
run "$PYTHON" -m factory calibrate --min-attempts "$MIN_ATTEMPTS" --apply
run "$PYTHON" tools/whatif.py --min-items

# Напоминания считаются, но не отправляются: ночной прогон не пишет людям.
# `--send` — решение человека, а не расписания. Сбой этого шага не останавливает
# ночь: письма — не то, ради чего стоит терять калибровку.
"$PYTHON" tools/send_reminders.py >>"$LOG" 2>&1 ||
    echo "!! $(stamp) · напоминания не посчитались (данные и рассылка не затронуты)" >>"$LOG"

echo "== $(stamp) · ночь закрыта" >>"$LOG"
# Хвост лога печатается целиком: иначе успешный прогон выглядит так, будто
# калибровка ничего не нашла, хотя её вывод просто остался в файле.
tail -n 12 "$LOG"
