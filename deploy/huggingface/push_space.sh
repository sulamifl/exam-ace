#!/bin/sh
# Залить сайдкар произношения в уже созданный Gradio Space.
#
#   sh deploy/huggingface/push_space.sh [<адрес Space>] [<рабочий каталог>]
#
# По умолчанию — https://huggingface.co/spaces/gafuradm/csca-prep-gop и
# /tmp/gop-space. Первый `git push` спросит логин и пароль: логин — имя
# пользователя Hugging Face, пароль — токен с правом записи
# (https://huggingface.co/settings/tokens). Токен нигде не сохраняется:
# скрипт его не спрашивает, не печатает и не пишет в файлы.
set -e

SPACE="${1:-https://huggingface.co/spaces/gafuradm/csca-prep-gop}"
WORK="${2:-/tmp/gop-space}"
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SRC="$ROOT/deploy/huggingface"

if [ ! -d "$WORK/.git" ]; then
    rm -rf "$WORK"
    git clone "$SPACE" "$WORK"
else
    git -C "$WORK" pull --rebase --autostash || true
fi

cp "$SRC/app.py" "$SRC/requirements.txt" "$SRC/packages.txt" "$WORK/"
rm -rf "$WORK/pronunciation"
cp -R "$ROOT/pronunciation" "$WORK/"
find "$WORK/pronunciation" -name '__pycache__' -type d -exec rm -rf {} +

# Карточку берём свою, но версию SDK, которую поставил сам Space, не теряем:
# без `sdk_version` Hugging Face подставит последнюю доступную, а нам нужна та,
# что уже стоит на этом Space (каркас Space её и создаёт).
SDK_VERSION=$(git -C "$WORK" show HEAD:README.md 2>/dev/null |
    sed -n 's/^sdk_version: *//p' | head -1)
if [ -n "$SDK_VERSION" ]; then
    awk -v v="$SDK_VERSION" '{ print } /^app_file:/ { print "sdk_version: " v }' \
        "$SRC/README.md" > "$WORK/README.md"
    echo "sdk_version: $SDK_VERSION (из каркаса Space) — сохранён в карточке"
else
    cp "$SRC/README.md" "$WORK/README.md"
fi

cd "$WORK"
git add -A
if git diff --cached --quiet; then
    echo "в Space уже всё то же самое — коммитить нечего"
else
    git commit -m "сайдкар произношения: GOP для английского и HSKK"
fi
git push

cat <<'DONE'
Готово. Осталось в самом Space (в браузере):
  Settings → Variables and secrets:
    PRONUNCIATION_TOKEN = <длинная случайная строка>   (Secret)
    WHISPER_MODEL       = openai/whisper-small
    HF_HOME             = /tmp/huggingface
  Settings → Hardware: бесплатен только ZeroGPU (cpu-basic для Gradio — PRO);
  в app.py стоит пустышка @spaces.GPU, которую требует рантайм ZeroGPU, — она
  не вызывается, квота не тратится, сервис считает на CPU.
Проверка:
  curl -s https://<user>-csca-prep-gop.hf.space/
  curl -s -o /dev/null -w "%{http_code}\n" https://<user>-csca-prep-gop.hf.space/health  # 401
DONE
