#!/bin/sh
# Ежедневная рассылка напоминаний (PRD §28, §30) для локального/VPS-хоста.
#
# На Render это не нужно: там расписание живёт внутри веб-процесса
# (app/reminders_runner.py), потому что диск с аккаунтами смонтирован только в
# веб-сервис. Здесь — для машины, где сервер не держит процесс сутками:
#
#     crontab -e
#     0 9 * * * cd /path/to/exam-ace && ./tools/reminders_cron.sh
#
# Скрипт намеренно повторяет запуск в тот же день безопасно: ledger помнит дату,
# а `reminders.due` не выдаёт второе письмо за сутки. Поэтому пропущенная ночь
# стоит одного письма, а не сломанной лестницы 1/3/7.
#
# Переменные: PYTHON (по умолчанию .venv/bin/python), REMINDERS_LOG.
# Письма уходят только на подтверждённые живые адреса: `--send` без
# `--allow-example` отбрасывает example.com/test/localhost.
set -eu

cd "$(dirname "$0")/.."

# Cron не читает .env: без этих строк рассылка молча уходит в sandbox-аутбокс.
if [ -f .env ]; then
    set -a
    . ./.env
    set +a
fi

PYTHON="${PYTHON:-.venv/bin/python}"
if [ ! -x "$PYTHON" ]; then
    PYTHON=python3
fi

LOG="${REMINDERS_LOG:-factory/work/reminders.log}"
mkdir -p "$(dirname "$LOG")"

stamp() {
    date "+%Y-%m-%d %H:%M:%S"
}

echo "== $(stamp) · reminders --send" >>"$LOG"
if "$PYTHON" tools/send_reminders.py --send "$@" >>"$LOG" 2>&1; then
    echo "== $(stamp) · ok" >>"$LOG"
else
    status=$?
    echo "!! $(stamp) · рассылка упала (код $status): письма не отправлены" >>"$LOG"
    tail -n 15 "$LOG"
    exit "$status"
fi

tail -n 12 "$LOG"
