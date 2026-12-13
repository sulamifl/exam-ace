"""Живой браузер без Playwright: системный Chrome через DevTools-протокол.

Зачем свой драйвер, если есть `PlaywrightDriver`: Playwright тянет ~100 МБ
(пакет + node-драйвер) и на машине студента может просто не встать. Chrome уже
стоит у всех, а его DevTools-протокол даёт ровно то, что нужно исполнителю:
открыть страницу, прочитать разметку, заполнить поля, приложить файлы и
нажать кнопку.

Драйвер тонкий, как и `PlaywrightDriver`: умеет только то, что просит
исполнитель, координат не хранит, отправку сам не инициирует — её разрешает
либо человек (одноразовый токен), либо его согласие (`user_consent`).

Два режима:
* ``open(url)`` — свой headless Chrome (профиль во временной папке);
* ``ISSUT_CDP_URL`` — подключение к уже запущенному браузеру. Это путь для
  настоящего портала вуза: человек входит в свой аккаунт, проходит капчу, а
  агент заполняет уже открытую страницу.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from typing import Any, Dict, Iterable, List, Optional

from . import perception
from .executor import ExecutorError

#: Где macOS держит Chrome. Путь можно переопределить: `ISSUT_CHROME`.
CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)


def chrome_binary() -> str:
    """Путь к системному браузеру: Chrome, Chromium или Edge."""
    custom = str(os.getenv("ISSUT_CHROME", "")).strip()
    if custom:
        return custom
    found = shutil.which("google-chrome") or shutil.which("chromium") or ""
    if found:
        return found
    for path in CHROME_PATHS:
        if os.path.exists(path):
            return path
    return ""


def available() -> bool:
    """Есть ли чем открыть живой браузер: свой Chrome или чужой по CDP."""
    return bool(str(os.getenv("ISSUT_CDP_URL", "")).strip() or chrome_binary())


#: Разметка узлов — та же, что читает `PlaywrightDriver`: одно восприятие на
#: оба драйвера, иначе план по живому экрану зависел бы от драйвера.
_NODES_JS = """(() => {
  const out = [];
  for (const el of document.querySelectorAll('input, select, textarea, button, a, [role]')) {
    // Многошаговые анкеты держат остальные шаги в DOM, но прячут их: без этой
    // проверки агент «видел» поля чужого экрана и заполнял их вслепую.
    const visible = (el.offsetWidth || el.offsetHeight || el.getClientRects().length)
      && getComputedStyle(el).visibility !== 'hidden';
    if (!visible) continue;
    const type = (el.getAttribute('type') || '').toLowerCase();
    const labels = el.labels && el.labels[0] ? el.labels[0].innerText : '';
    out.push({
      id: el.getAttribute('id') || '',
      role: el.getAttribute('role') || el.tagName.toLowerCase(),
      label: labels || el.getAttribute('aria-label') || el.innerText
        || el.getAttribute('placeholder') || el.getAttribute('name') || '',
      // Технические приметы поля: портал вуза часто не даёт подписи, но
      // name/autocomplete/type остаются — восприятие опознаёт поле по ним.
      name: el.getAttribute('name') || '',
      autocomplete: el.getAttribute('autocomplete') || '',
      placeholder: el.getAttribute('placeholder') || '',
      aria_label: el.getAttribute('aria-label') || '',
      required: el.hasAttribute('required'),
      value: (type === 'checkbox' || type === 'radio')
        ? '' : (typeof el.value === 'string' ? el.value : ''),
      tag: el.tagName.toLowerCase(),
      type: type
    });
  }
  return out;
})()"""


def _hit_js(intent: str, node_id: str, label: str, role: str) -> str:
    """Отметить нужный элемент атрибутом `data-issut-hit`.

    Реальные сайты вузов не размечены `data-issut-intent`, поэтому ищем по
    намерению, затем по id, затем по подписи и роли — как Playwright-драйвер.
    """
    return """(() => {
  const intent = %s, nodeId = %s, label = %s, role = %s;
  // Метка одна на всю страницу: иначе поиск узла для загрузки файла находил
  // поле, обработанное на предыдущем шаге.
  document.querySelectorAll('[data-issut-hit]')
    .forEach((item) => item.removeAttribute('data-issut-hit'));
  let el = document.querySelector(`[data-issut-intent="${intent}"]`);
  if (!el && nodeId) el = document.getElementById(nodeId);
  if (!el && label) {
    const wanted = label.trim().toLowerCase();
    const pool = Array.from(document.querySelectorAll('input, select, textarea, button, a, [role]'));
    el = pool.find((item) => {
      const text = ((item.labels && item.labels[0] && item.labels[0].innerText)
        || item.getAttribute('aria-label') || item.innerText
        || item.getAttribute('placeholder') || item.getAttribute('name') || '').trim().toLowerCase();
      const roleOk = !role || (item.getAttribute('role') || item.tagName.toLowerCase()) === role;
      return roleOk && text === wanted;
    }) || pool.find((item) => {
      const text = ((item.labels && item.labels[0] && item.labels[0].innerText)
        || item.getAttribute('aria-label') || item.innerText
        || item.getAttribute('placeholder') || item.getAttribute('name') || '').trim().toLowerCase();
      return roleOk && text.includes(wanted);
    });
  }
  if (!el) return false;
  // Отметка постоянная: значение атрибута не подставляем, иначе намерение с
  // двоеточием ломает шаблонную строку в следующем запросе.
  el.setAttribute('data-issut-hit', '1');
  // Указатель живёт в самой странице: поиск и действие — один и тот же объект.
  window.__issutHit = el;
  el.scrollIntoView({block: 'center'});
  return true;
})()""" % (
        json.dumps(intent),
        json.dumps(node_id),
        json.dumps(label),
        json.dumps(role),
    )


class ChromeDriver:
    """Драйвер на DevTools-протоколе: тот же протокол, что у исполнителя."""

    #: Настоящий браузер: только он нажимает «Отправить» по согласию человека.
    live = True

    def __init__(self, *, headless: bool = True, timeout: float = 15000.0) -> None:
        self.headless = bool(headless)
        self.timeout = float(timeout) / 1000.0
        self._process: Optional[subprocess.Popen] = None
        self._profile = ""
        self._socket: Any = None
        self._session = ""
        self._next_id = 0
        self._events: List[Dict[str, Any]] = []
        self._by_intent: Dict[str, Dict[str, Any]] = {}

    # --- жизненный цикл --------------------------------------------------
    def open(self, url: str = "") -> "ChromeDriver":
        self.close()
        self._connect(url)
        return self

    def _connect(self, url: str) -> None:
        from websockets.sync.client import connect  # noqa: PLC0415 - ленивый

        external = str(os.getenv("ISSUT_CDP_URL", "")).strip()
        if external:
            ws_url = external
        else:
            ws_url = self._launch()
        try:
            self._socket = connect(ws_url, max_size=None, open_timeout=20)
        except Exception as error:  # noqa: BLE001 - браузер мог не ответить
            raise ExecutorError(f"Chrome не отвечает по DevTools: {error}") from error
        self._session = self._attach()
        for domain in ("Page", "Runtime", "DOM"):
            self._send(f"{domain}.enable")
        if url:
            self.navigate(url)

    def _launch(self) -> str:
        """Поднять headless Chrome и вернуть адрес его DevTools-сокета."""
        binary = chrome_binary()
        if not binary:
            raise ExecutorError(
                "живой браузер не найден: поставьте Google Chrome, задайте "
                "ISSUT_CHROME или подключитесь к уже открытому браузеру через ISSUT_CDP_URL"
            )
        try:
            self._profile = tempfile.mkdtemp(prefix="issut-chrome-")
        except OSError as error:
            # Профиль браузера — единственное, что нужно на диске: без места
            # Chrome не поднимется, и «браузер не готов» скрыло бы причину.
            raise ExecutorError(
                f"не хватает места на диске для профиля браузера: {error}"
            ) from error
        args = [
            binary,
            f"--user-data-dir={self._profile}",
            "--remote-debugging-port=0",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            # Кэш браузера — мусор: анкета читается один раз, а профиль без
            # ограничения растёт на сотни мегабайт и забивает диск машины.
            "--disk-cache-size=1048576",
            "--media-cache-size=1",
            "--disable-features=Translate",
            "about:blank",
        ]
        if self.headless:
            args.insert(1, "--headless=new")
        try:
            self._process = subprocess.Popen(  # noqa: S603 - путь свой, аргументы фиксированы
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as error:
            raise ExecutorError(f"Chrome не запустился: {error}") from error
        port_file = os.path.join(self._profile, "DevToolsActivePort")
        deadline = time.time() + self.timeout + 10
        while time.time() < deadline:
            if os.path.exists(port_file):
                content = ""
                try:
                    with open(port_file, encoding="utf-8") as handle:
                        content = handle.read()
                except OSError:
                    content = ""
                lines = [line.strip() for line in content.splitlines() if line.strip()]
                if len(lines) >= 2:
                    return f"ws://127.0.0.1:{lines[0]}{lines[1]}"
            if self._process.poll() is not None:
                raise ExecutorError("Chrome закрылся сразу после запуска")
            time.sleep(0.2)
        raise ExecutorError("Chrome не открыл порт DevTools: браузер не готов")

    def _attach(self) -> str:
        """Сессия первой вкладки: с ней дальше идут все команды."""
        targets = self._send("Target.getTargets").get("targetInfos") or []
        pages = [item for item in targets if item.get("type") == "page"]
        if not pages:
            created = self._send("Target.createTarget", {"url": "about:blank"})
            target_id = str(created.get("targetId") or "")
        else:
            target_id = str(pages[0].get("targetId") or "")
        attached = self._send("Target.attachToTarget", {"targetId": target_id, "flatten": True})
        return str(attached.get("sessionId") or "")

    def close(self) -> None:
        socket, self._socket = self._socket, None
        if socket is not None:
            try:
                socket.close()
            except Exception:  # noqa: BLE001 - закрытие не должно падать
                pass
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except Exception:  # noqa: BLE001 - браузер мог не ответить
                process.kill()
        if self._profile:
            shutil.rmtree(self._profile, ignore_errors=True)
            self._profile = ""

    def __enter__(self) -> "ChromeDriver":
        return self.open()

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # --- протокол --------------------------------------------------------
    def _send(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Команда с ответом: события по пути складываем в `_events`."""
        if self._socket is None:
            raise ExecutorError("браузер не открыт: сначала open()")
        self._next_id += 1
        request: Dict[str, Any] = {"id": self._next_id, "method": method, "params": params or {}}
        if self._session:
            request["sessionId"] = self._session
        try:
            self._socket.send(json.dumps(request))
        except Exception as error:  # noqa: BLE001 - сокет мог закрыться
            raise ExecutorError(f"Chrome: {method} не отправлен: {error}") from error
        deadline = time.time() + self.timeout + 10
        while time.time() < deadline:
            raw = self._socket.recv(timeout=max(1.0, deadline - time.time()))
            message = json.loads(raw)
            if message.get("id") == self._next_id:
                if "error" in message:
                    raise ExecutorError(f"Chrome: {method}: {message['error'].get('message')}")
                return dict(message.get("result") or {})
            if message.get("method"):
                self._events.append(message)
        raise ExecutorError(f"Chrome: {method} не ответил за отведённое время")

    def _evaluate(self, expression: str) -> Any:
        result = self._send(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
        )
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"]
            text = (detail.get("exception") or {}).get("description") or detail.get("text") or "ошибка JS"
            raise ExecutorError(str(text))
        return (result.get("result") or {}).get("value")

    def navigate(self, url: str) -> None:
        self._send("Page.navigate", {"url": url})
        deadline = time.time() + self.timeout + 10
        while time.time() < deadline:
            state = self._evaluate("document.readyState")
            if state == "complete":
                return
            time.sleep(0.2)
        raise ExecutorError(f"страница не догрузилась: {url}")

    def graph(self) -> Dict[str, Any]:
        nodes = self._evaluate(_NODES_JS) or []
        if not isinstance(nodes, list):
            raise ExecutorError("браузер: разметка страницы не прочиталась")
        url = str(self._evaluate("document.location.href") or "")
        title = str(self._evaluate("document.title") or "")
        graph = perception.build_graph(nodes, url=url, title=title)
        self._by_intent = {}
        for node in graph.get("nodes") or []:
            intent = node.get("intent")
            if intent and intent not in self._by_intent:
                self._by_intent[str(intent)] = node
        return graph

    def _hit(self, intent: str) -> None:
        node = self._by_intent.get(str(intent)) or {}
        found = self._evaluate(
            _hit_js(
                str(intent),
                str(node.get("id") or ""),
                str(node.get("label") or ""),
                str(node.get("role") or ""),
            )
        )
        if not found:
            raise ExecutorError(f"элемент {intent} не найден ни по намерению, ни по подписи")

    def fill(self, intent: str, value: str) -> None:
        self._hit(intent)
        script = """(() => {
  const el = window.__issutHit;
  if (!el) return false;
  const type = (el.getAttribute('type') || '').toLowerCase();
  const value = __VALUE__;
  if (type === 'checkbox' || type === 'radio') {
    // Значение из профиля («да») — это отметка, а не текст в чекбоксе.
    el.checked = true;
  } else if (el.tagName.toLowerCase() === 'select') {
    el.value = value;
    if (el.value !== value) {
      const wanted = String(value).trim().toLowerCase();
      const option = Array.from(el.options).find((item) => item.text.trim().toLowerCase() === wanted);
      if (option) el.value = option.value;
    }
  } else {
    el.focus();
    el.value = value;
  }
  el.dispatchEvent(new Event('input', {bubbles: true}));
  el.dispatchEvent(new Event('change', {bubbles: true}));
  el.blur();
  return true;
})()""".replace("__VALUE__", json.dumps(str(value)))
        if not self._evaluate(script):
            raise ExecutorError(f"поле {intent} исчезло между поиском и вводом")

    def upload(self, intent: str, path: str) -> None:
        """Приложить файл: тот же путь, что человек выбрал бы в диалоге."""
        self._hit(intent)
        root = self._send("DOM.getDocument", {"depth": 1}).get("root") or {}
        found = self._send(
            "DOM.querySelector",
            {"nodeId": root.get("nodeId"), "selector": "[data-issut-hit='1']"},
        )
        node_id = found.get("nodeId")
        if not node_id:
            raise ExecutorError(f"поле загрузки {intent} не найдено в разметке")
        self._send("DOM.setFileInputFiles", {"files": [str(path)], "nodeId": node_id})

    def click(self, intent: str) -> None:
        self._hit(intent)
        clicked = self._evaluate(
            """(() => {
  const el = window.__issutHit;
  if (!el) return false;
  el.focus();
  el.click();
  return true;
})()"""
        )
        if not clicked:
            raise ExecutorError(f"кнопка {intent} исчезла между поиском и нажатием")
        time.sleep(0.3)

    def screenshot(self) -> str:
        try:
            shot = self._send("Page.captureScreenshot", {"format": "png"})
        except Exception:  # noqa: BLE001 - снимок не должен ломать шаг
            return ""
        data = str(shot.get("data") or "")
        return f"screenshot:png:{len(data)}b" if data else ""

    def selector(self, intent: Optional[str]) -> str:
        if not intent:
            return ""
        return f"[data-issut-intent='{intent}']"


def intents(graph: Dict[str, Any]) -> Iterable[str]:
    """Намерения из графа — для журнала и отладки."""
    for node in graph.get("nodes") or []:
        intent = node.get("intent")
        if intent:
            yield str(intent)


__all__ = ["ChromeDriver", "available", "chrome_binary", "intents"]
