---
title: CSCA Prep GOP
emoji: 🎤
colorFrom: indigo
colorTo: yellow
sdk: docker
app_port: 8099
pinned: false
license: mit
short_description: Goodness of pronunciation for CSCA Prep (English + 中文)
---

# CSCA Prep · сайдкар произношения (GOP)

Этот Space — бесплатный хостинг для сайдкара произношения CSCA Prep: тот же
образ [`Dockerfile.gop`](../../Dockerfile.gop), что и для приватного сервиса
Render. Нужен он потому, что Render Standard (2 ГБ) стоит $25/мес и требует
карту, а здесь free CPU даёт 2 vCPU и 16 ГБ RAM.

Внутри — только `pronunciation/`: один POST — один разбор.

| Что | Как |
|---|---|
| `POST /score?text=…&backend=mms&lang=zh` | GOP по слогам пиньиня, тоны по F0, темп, озвученность |
| `POST /transcribe?lang=zh` | расшифровка записи (whisper), если задан `WHISPER_MODEL` |
| `GET /health` | какие бэкенды реально подняты |
| `GET /` | «жив ли контейнер», без подробностей и без токена |

## Что задать в настройках Space

**Settings → Variables and secrets:**

| Ключ | Значение | Зачем |
|---|---|---|
| `PRONUNCIATION_TOKEN` | длинная случайная строка (**Secret**) | Space публичен: без токена кто угодно сожжёт ваш CPU. Тот же токен идёт в приложение |
| `WHISPER_MODEL` | `openai/whisper-small` | расшифровка для 词汇语法; без неё `/transcribe` честно отвечает `not_configured` |
| `HF_HOME` | `/tmp/huggingface` | веса грузятся в первой же запросе; `/app` в Space принадлежит root, писать туда нельзя |

Порт не настраивается: `app_port: 8099` в заголовке этого файла и
`ENV PORT=8099` в образе. `HF_HOME` из настроек Space перебивает
`ENV HF_HOME=/app/.cache/huggingface` из образа: процесс в Space идёт от uid
1000, а `/app` принадлежит root, поэтому качать веса туда он не сможет.
`app_port` — это то же число, что `ENV PORT` в `Dockerfile.gop`; тест
`test_the_free_space_card_reuses_the_sidecar_image` следит, чтобы они не
разъехались.

Бесплатный Space всегда **публичный** (приватные — у платного PRO). Закрывает
его именно `PRONUNCIATION_TOKEN`: без заголовка сервис отвечает `401`.

## Как залить файлы в Space

Space — отдельный git-репозиторий, поэтому в него едут только три пути:

```sh
# 1. создать Space: huggingface.co/new-space → SDK: Docker → Blank
git clone https://huggingface.co/spaces/<user>/csca-prep-gop /tmp/gop-space

# 2. положить в него образ и код сервиса
cp Dockerfile.gop /tmp/gop-space/Dockerfile        # именно Dockerfile!
cp requirements-gop.txt /tmp/gop-space/
rm -rf /tmp/gop-space/pronunciation && cp -R pronunciation /tmp/gop-space/
cp deploy/huggingface/README.md /tmp/gop-space/README.md

# 3. отправить
cd /tmp/gop-space && git add -A && git commit -m "сайдкар произношения" && git push
```

Имя `Dockerfile` в корне Space обязательно: в отличие от Render, где путь задаёт
`dockerfilePath`, Spaces ищет ровно `Dockerfile` и без него сборка падает с
«No Dockerfile found». Файл `README.md` с YAML-заголовком тоже нужен в корне —
по нему Space узнаёт `sdk: docker` и `app_port`.

Первый билд качает torch CPU (~2 ГБ) — это минуты. Дальше Space спит после
48 часов без запросов.

## Что задать в приложении

На основном сервисе (Render → Environment):

```
PRONUNCIATION_URL   = https://<user>-csca-prep-gop.hf.space
PRONUNCIATION_TOKEN = <та же строка, что в Secret Space>
PRONUNCIATION_TIMEOUT_MS = 300000
```

Адрес учитывается в `app/pronunciation_router.py`; токен уходит заголовком
`X-Gop-Token`. Таймаут поднят намеренно: после сна Space первый запрос тянет
веса, и 45 секундами по умолчанию это не пережить.

## Честно про холодный старт

Спящий Space просыпается 1–5 минут: контейнер поднимается, потом качаются
веса. Первый запрос ученика после долгой паузы, скорее всего, упадёт с
`upstream_timeout` — экран это и напишет, второй запрос пройдёт. Если это
мешает, Space можно «разбудить» перед занятием, открыв его адрес в браузере.
Это цена бесплатного хостинга, и она не спрятана.
