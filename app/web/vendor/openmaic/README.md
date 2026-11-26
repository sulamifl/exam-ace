# OpenMAIC player (vendored)

Исходники: <https://github.com/THU-MAIC/OpenMAIC> (MIT, см. `LICENSE`).
Версия: **1.5.0**. Собрано из `lib/standalone-player` + `@openmaic/renderer`,
без отдельного сервиса: плеер читает манифест урока из `#openmaic-classroom`
и рисует слайды/квизы в том же документе.

## Файлы

| Файл | Что это |
|---|---|
| `player.min.js` | IIFE-бандл плеера (React + renderer + ECharts) |
| `player.min.css` | Tailwind-выход для плеера и renderer |
| `katex.min.css` + `fonts/*.woff2` | формулы KaTeX |
| `LICENSE` | MIT OpenMAIC |

## Как пересобрать

```bash
# Node >= 22.19, отдельный каталог сборки вне репозитория
mkdir -p /tmp/maic-player && cd /tmp/maic-player
npm init -y
npm i @openmaic/renderer@0.2.4 @openmaic/dsl@0.13.0 react@19.2.3 react-dom@19.2.3 \
      echarts@6.0.0 lucide-react@0.562.0 motion@12.27.5 katex@0.16.38 \
      clsx@2.1.1 tailwind-merge@3.4.0 tinycolor2@1.6.0 \
      html-to-image@1.11.13 html2canvas-pro@2.0.4
npm i -D esbuild@0.27.7 tailwindcss@4.1.18 @tailwindcss/cli@4.1.18

# esbuild: entry /tmp/openmaic/lib/standalone-player/main.tsx, format=iife,
# tsconfig paths { "@/*": ["tmp/openmaic/*"] }, nodePaths=[/tmp/maic-player/node_modules],
# shiki-stub, define NODE_ENV=production -> player.min.js
# tailwind: player.css (@import 'tailwindcss' source(none) + @source renderer/dist
# + @source standalone-player) -> player.min.css
```

Готовые файлы копируются во все пять продуктов и сверяются тестом паритета
(`eduos/tests/test_openmaic_classroom_parity.py`): расхождение хотя бы в одном
байте — красный тест, а не «у кого-то другого работает».

## Что плеер умеет без сервиса

- слайды (текст, LaTeX, графики — ECharts внутри бандла) и квизы;
- **озвучку**: `actions: [{type:"speech", text, audioRef}]` + запись в таблице
  `#openmaic-media` с `src` на mp3 (файл рядом со страницей);
- **видео**: элемент слайда `{type:"video", mediaRef, poster?}` + запись
  `mediaRef` в той же таблице с `src` на mp4;
- **интерактив**: сцена `content.type="interactive"` с `html` — рендерится в
  iframe `sandbox="allow-scripts allow-forms allow-popups"` (без
  `allow-same-origin`, поэтому страница не достаёт документ плеера).

## Чего здесь нет

`player-charts.min.js` и `katex-fonts.min.css` из оригинального экспорта: наш
бандл включает ECharts целиком, а KaTeX-шрифты лежат рядом (`fonts/`), а не
инлайном. Полный экспорт OpenMAIC (PPTX/HTML/ZIP, PBL, генерация изображений и
видео моделью) не вендорен — это его собственные возможности, а не плеера.
