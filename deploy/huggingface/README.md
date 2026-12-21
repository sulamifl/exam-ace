---
title: CSCA Prep GOP
emoji: 🎤
colorFrom: indigo
colorTo: yellow
sdk: gradio
app_file: app.py
pinned: false
license: mit
short_description: Goodness of pronunciation for CSCA Prep (English + 中文)
---

# CSCA Prep · сайдкар произношения (GOP)

Бесплатный хостинг для сайдкара произношения CSCA Prep. Внутри — только
`pronunciation/`: один POST — один разбор.

## Почему Gradio SDK, а не Docker

Свой образ (`Dockerfile.gop`) на Hugging Face требует **платного** плана, а
Gradio SDK — нет: карта не нужна, GPU не нужен. В форме создания для Gradio
выбирается **ZeroGPU** (бесплатного «CPU basic» в этом списке может не быть) —
это тоже бесплатно, а квота тратится только на функции с `@spaces.GPU`, которых
в `app.py` нет: сервис считает на CPU. Свой образ здесь и не нужен — установку
делает сам Space:

| Файл | Что даёт |
|---|---|
| `packages.txt` | `ffmpeg` (webm/ogg → 16 кГц wav) и `espeak-ng` (фонемы английского) |
| `requirements.txt` | torch (CPU), torchaudio, transformers, phonemizer |
| `app.py` | те же обработчики `pronunciation/service.py` на порту 7860 + страница `/ui` |

Порт 7860 — единственный, который слушает Gradio-Space, поэтому он и здесь.
Тот же код в контейнере (`Dockerfile.gop`) живёт на 8099 — это разные хостинги,
и `app/pronunciation_router.py` их не различает: он просто ходит по URL.

## Что отдаёт

| Что | Как |
|---|---|
| `POST /score?text=…&backend=mms&lang=zh` | GOP по слогам пиньиня, тоны по F0, темп, озвученность |
| `POST /transcribe?lang=zh` | расшифровка записи (whisper), если задан `WHISPER_MODEL` |
| `GET /health` | какие бэкенды реально подняты |
| `GET /` | «жив ли контейнер», без подробностей и без токена |
| `GET /ui` | страница с микрофоном: проверить Space руками, без приложения |

Тело POST — байты аудио; можно и JSON `{"text": …, "audio_base64": …}`.

## Что задать в настройках Space

**Settings → Variables and secrets:**

| Ключ | Значение | Зачем |
|---|---|---|
| `PRONUNCIATION_TOKEN` | длинная случайная строка (**Secret**) | Space публичен: без токена кто угодно сожжёт ваш CPU. Тот же токен идёт в приложение |
| `WHISPER_MODEL` | `openai/whisper-small` | расшифровка для 词汇语法; без неё `/transcribe` честно отвечает `not_configured` |
| `HF_HOME` | `/tmp/huggingface` | веса грузятся на первый запрос; домашний каталог в Space не для записи — пусть пишет в `/tmp` |

Бесплатный Space всегда **публичный** (приватные — у платного PRO). Закрывает
его именно `PRONUNCIATION_TOKEN`: без заголовка `X-Gop-Token` (или `?token=`)
сервис отвечает `401`, и открытым остаётся только `GET /`.

**Hardware.** В `huggingface.co/new-space` при `SDK: Gradio` в списке железа
обычно только **ZeroGPU** — берите его, это бесплатно и без карты. GPU сервису не
нужен: `@spaces.GPU` в `app.py` не вызывается ни разу, поэтому квота ZeroGPU не
расходуется и запросы идут на CPU. Если хочется «чистый» CPU или ZeroGPU-квота
всё же мешает — `Settings → Hardware → CPU basic (2 vCPU · 16 ГБ · FREE)`,
код от этого не меняется. Платный апгрейд (CPU upgrade, L4 и т. п.) не нужен.

## Как залить файлы в Space

Space уже создан (SDK Gradio, например `gafuradm/csca-prep-gop`). Из корня
репозитория:

```sh
sh deploy/huggingface/push_space.sh
```

Скрипт клонирует Space в `/tmp/gop-space`, кладёт туда `app.py`,
`requirements.txt`, `packages.txt`, `README.md` и `pronunciation/`, сохраняет
`sdk_version` из карточки, которую сделал сам Space, коммитит и пушит. На
`git push` он спросит логин (имя пользователя Hugging Face) и пароль — **токен**
с правом записи (`huggingface.co/settings/tokens`). Токен нигде не сохраняется:
скрипт его не спрашивает и не печатает.

Руками то же самое:

```sh
git clone https://huggingface.co/spaces/gafuradm/csca-prep-gop /tmp/gop-space
cp deploy/huggingface/app.py deploy/huggingface/requirements.txt \
   deploy/huggingface/packages.txt deploy/huggingface/README.md /tmp/gop-space/
rm -rf /tmp/gop-space/pronunciation && cp -R pronunciation /tmp/gop-space/
cd /tmp/gop-space && git add -A && git commit -m "сайдкар произношения" && git push
```

Шаблонный `app.py` с `demo.launch()`, который предлагает Space, **не нужен**:
`app_file: app.py` — это наш файл, он сам поднимает сервер на 7860
(`main()` → `uvicorn.run`), а `demo` внутри — обычный Gradio-интерфейс,
смонтированный на `/ui`. `README.md` с YAML-заголовком обязателен в корне: по
нему Space узнаёт `sdk: gradio` и `app_file: app.py`. Строку `sdk_version: …`,
которую каркас Space уже положил в карточку, лучше сохранить — это и делает
`push_space.sh`. Первая сборка ставит torch CPU (~2 ГБ) — это минуты. Дальше
Space спит после 48 часов без запросов.

Проверить локально, без Space (из корня репозитория):

```sh
python deploy/huggingface/app.py --check      # бэкенды и ffmpeg, без сервера
uvicorn --app-dir . deploy.huggingface.app:app --port 7860   # API как в Space
```

## Что задать в приложении

На основном сервисе (Render → Environment):

```
PRONUNCIATION_URL        = https://<user>-csca-prep-gop.hf.space
PRONUNCIATION_TOKEN      = <та же строка, что в Secret Space>
PRONUNCIATION_TIMEOUT_MS = 300000
```

Схема `https://` обязательна: `http://` дописывается только когда её нет (это
путь для приватного сервиса Render). Таймаут поднят намеренно — после сна
Space тянет веса, и 45 секундами по умолчанию это не пережить.

## Проверка

```sh
curl -s https://<user>-csca-prep-gop.hf.space/                      # {"ok": true, "service": "gop"}
curl -s -o /dev/null -w "%{http_code}\n" \
     https://<user>-csca-prep-gop.hf.space/health                   # 401
curl -s -H "X-Gop-Token: <токен>" \
     https://<user>-csca-prep-gop.hf.space/health                   # backends: [...], ffmpeg: true
curl -s https://slayit.onrender.com/api/health | grep pronunciation  # "pronunciation": "on"
```

## Честно про холодный старт

Спящий Space просыпается 1–5 минут: контейнер поднимается, потом качаются
веса. Первый запрос ученика после долгой паузы, скорее всего, упадёт с
`upstream_timeout` — экран это и напишет, второй запрос пройдёт. Если это
мешает, Space можно «разбудить» перед занятием, открыв его адрес в браузере.
Это цена бесплатного хостинга, и она не спрятана.
