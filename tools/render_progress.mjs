// Рендер экрана прогресса без браузера: берём настоящий index.html, подсовываем
// живой payload /api/analytics и перехватываем вызовы gtag.
//
//   node tools/render_progress.mjs /tmp/analytics.json [lang]
//
// Зачем: экран прогресса — это шаблонные строки внутри 7000-строчного скрипта,
// и «поле называется не так» ловится только исполнением. Плюс видно, какие
// события Google Analytics экран реально отправляет.

import fs from 'node:fs';
import vm from 'node:vm';

const [, , analyticsPath, lang = 'en'] = process.argv;
const analytics = JSON.parse(fs.readFileSync(analyticsPath, 'utf8'));
const html = fs.readFileSync('app/web/index.html', 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]).join('\n');

const elements = new Map();
function makeEl(id) {
  const el = {
    id,
    innerHTML: '',
    textContent: '',
    value: '',
    style: {},
    dataset: {},
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    addEventListener() {},
    removeEventListener() {},
    appendChild() {},
    remove() {},
    setAttribute() {},
    getAttribute: () => null,
    focus() {},
    blur() {},
    querySelector: () => makeEl(`${id}-q`),
    querySelectorAll: () => [],
    // syncFooterSpace() читает actions.children.length и footer.offsetHeight —
    // без этих полей рендер падает раньше, чем печатает разметку.
    children: [],
    className: '',
    onclick: null,
    disabled: false,
    offsetHeight: 0,
    offsetWidth: 0,
  };
  return el;
}
function byId(id) {
  if (!elements.has(id)) elements.set(id, makeEl(id));
  return elements.get(id);
}

const events = [];
// Настоящий словарь переводов, иначе русский экран покажет английские ключи и
// проверка «переводится ли тема» станет проверкой самой заглушки.
const ruTranslations = JSON.parse(fs.readFileSync('app/web/translations_ru.json', 'utf8'));
const payloads = {
  '/api/state': {
    stage: 'studying',
    profile: { targetScore: 75, examDate: '2027-06-01', dailyMinutes: 30 },
    account: null,
    content: { topics: analytics.topics.map((t) => t.key) },
  },
  '/api/analytics': analytics,
  '/translations_ru.json': ruTranslations,
};
const requested = [];

const noHeaders = { get: () => null, has: () => false };
const window = {
  location: {
    hash: '',
    href: 'https://slayit.onrender.com/',
    origin: 'https://slayit.onrender.com',
    pathname: '/',
    search: '',
    protocol: 'https:',
    host: 'slayit.onrender.com',
  },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
  addEventListener() {},
  removeEventListener() {},
  history: { replaceState() {}, pushState() {} },
  navigator: { language: 'en-US', languages: ['en-US'], clipboard: { writeText: async () => {} } },
  gtag: (...args) => events.push(args),
  dataLayer: [],
  setTimeout,
  clearTimeout,
  setInterval: () => 0,
  requestAnimationFrame: (fn) => fn(0),
  innerWidth: 1200,
  innerHeight: 800,
  scrollTo() {},
};
window.window = window;

const document = {
  getElementById: byId,
  querySelector: () => makeEl('q'),
  querySelectorAll: () => [],
  createElement: (tag) => makeEl(tag),
  addEventListener() {},
  documentElement: makeEl('html'),
  body: makeEl('body'),
  cookie: '',
  title: 'CSCA Prep',
};
document.documentElement.lang = lang === 'ru' ? 'ru' : 'en';

async function fetchStub(url) {
  const path = String(url).split('?')[0];
  requested.push(String(url));
  if (!(path in payloads)) {
    return { ok: false, status: 404, headers: noHeaders, json: async () => ({}), text: async () => '' };
  }
  return {
    ok: true,
    status: 200,
    headers: noHeaders,
    json: async () => payloads[path],
    text: async () => JSON.stringify(payloads[path]),
  };
}

const context = vm.createContext({
  window,
  document,
  navigator: window.navigator,
  localStorage: window.localStorage,
  fetch: fetchStub,
  gtag: window.gtag,
  dataLayer: window.dataLayer,
  location: window.location,
  history: window.history,
  setTimeout,
  clearTimeout,
  setInterval: () => 0,
  clearInterval() {},
  requestAnimationFrame: window.requestAnimationFrame,
  console,
  URL,
  URLSearchParams,
  Intl,
  Math,
  JSON,
  Date,
  Promise,
});
context.globalThis = context;

vm.runInContext(script, context, { filename: 'index.html' });

// boot() асинхронный: ждём, пока он дорисует экран прогресса.
await new Promise((resolve) => setTimeout(resolve, 1200));

// События первого входа (лендинг → прогресс) и есть то, что реально уходит в GA4.
const bootEvents = [...events];
console.log('== первый вход ==', context.location.hash || '(корень)', '| lang:', vm.runInContext('state.lang', context));
// state.lang берётся из localStorage.getItem('csca_lang') || 'ru' — переключаем на нужный.
vm.runInContext(`state.lang = ${JSON.stringify(lang)};`, context);
window.location.hash = '#progress';
byId('app').innerHTML = '';
events.length = 0;
try {
  await vm.runInContext('showProgress()', context);
} catch (error) {
  console.log('== showProgress() упал ==', error && error.stack);
}
console.log('== события GA4 при первом входе ==');
for (const entry of bootEvents) console.log('  ', JSON.stringify(entry));

const markup = byId('app').innerHTML || '';
const text = markup
  .replace(/<style[\s\S]*?<\/style>/g, ' ')
  .replace(/<[^>]+>/g, ' ')
  .replace(/\s+/g, ' ')
  .trim();

console.log('== запросы к API ==', requested.join(' | ') || '(нет)');
console.log('== undefined в разметке:', (markup.match(/undefined/g) || []).length, '==');
console.log('== события GA4 при входе на экран прогресса ==');
for (const entry of events) console.log('  ', JSON.stringify(entry));
console.log('== текст экрана прогресса ==');
console.log(text.slice(0, 2600));
console.log('== хвост ==');
console.log(text.slice(2600, 4000));
