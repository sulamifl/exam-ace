/**
 * Отправка писем CSCA Prep через сам Gmail — по HTTPS (порт 443).
 *
 * Зачем: с этой машины провайдер периодически режет исходящий SMTP
 * (smtp.gmail.com:587/465 → TimeoutError), а HTTPS проходит всегда.
 * Скрипт живёт в Google и отправляет письма из вашего же ящика — сторонний
 * сервис и ключи не нужны, отправитель остаётся тем же (SMTP_FROM).
 *
 * Как подключить (3 минуты, один раз):
 *   1. Откройте https://script.google.com → «Новый проект».
 *   2. Удалите заготовку и вставьте весь этот файл.
 *   3. В строке SHARED_SECRET ниже замените значение на свой длинный пароль.
 *   4. «Развернуть» → «Новое развёртывание» → тип «Веб-приложение»:
 *        Запуск от имени: «Я»
 *        Доступ: «Все» (ссылка не секретна — запросы фильтрует SHARED_SECRET).
 *   5. Скопируйте URL вида https://script.google.com/macros/s/AKfy…/exec
 *      и положите в exam-ace/.env:
 *        GMAIL_WEBHOOK_URL=<URL>?token=<тот же SHARED_SECRET>
 *   6. Перезапустите сервер. mailer сам выберет webhook: он идёт по 443.
 *
 * Состояние этого проекта: веб-приложение уже развёрнуто (запуск «Я», доступ
 * «Все»), URL и токен лежат в exam-ace/.env. Проверено: POST .../exec?token=…
 * отвечает {"ok": true}. Если машина выходит в сеть только через локальный
 * VPN-прокси, в .env нужен ещё HTTPS_PROXY — иначе Python не достанет
 * script.google.com, хотя Chrome открывает его свободно.
 *
 * Проверка (печатает ответ скрипта и приходит письмо):
 *   curl -sS -X POST "$GMAIL_WEBHOOK_URL" -H 'Content-Type: application/json' \
 *        -d '{"to":"gafur.adm.main@gmail.com","subject":"test","text":"ok","html":"<b>ok</b>"}'
 *
 * Лимит Gmail — около 100 писем в сутки на обычный аккаунт; для рассылок
 * нужен Brevo/Resend (mailer.py поддерживает их тем же способом).
 */

var SHARED_SECRET = 'CHANGE_ME_LONG_RANDOM_STRING';

function doPost(e) {
  try {
    var body = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    var token = (e && e.parameter && e.parameter.token) || body.token || '';
    if (SHARED_SECRET === 'CHANGE_ME_LONG_RANDOM_STRING' || token !== SHARED_SECRET) {
      return _json(403, { ok: false, error: 'bad token' });
    }

    var to = String(body.to || '').trim();
    var subject = String(body.subject || '').trim();
    if (!to || !subject) {
      return _json(400, { ok: false, error: 'to and subject are required' });
    }

    GmailApp.sendEmail(to, subject, String(body.text || ''), {
      htmlBody: String(body.html || body.text || ''),
      name: 'CSCA Prep'
    });
    return _json(200, { ok: true, to: to });
  } catch (err) {
    return _json(500, { ok: false, error: String(err) });
  }
}

function doGet() {
  // Открытие URL в браузере не должно ничего отправлять.
  return _json(200, { ok: true, service: 'csca-mail-webhook' });
}

function _json(code, payload) {
  return ContentService
    .createTextOutput(JSON.stringify(payload))
    .setMimeType(ContentService.MimeType.JSON);
}
