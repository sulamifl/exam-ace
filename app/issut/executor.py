"""Исполнитель: выполняет план шаг за шагом и **останавливается перед отправкой**.

Элемент ищется по намерению (`field:snils`), а не по координатам — поэтому
косметический редизайн сайта не ломает прогон. Координаты, если драйвер их и
знает, остаются внутри драйвера и в контракт не попадают.

Драйвер — узкий протокол, чтобы исполнитель можно было проверить без браузера:

    graph() -> screen_graph.v1
    fill(intent, value)
    upload(intent, path)
    click(intent)
    screenshot() -> str
    selector(intent) -> str   (необязательно)

`action:submit` не нажимается никогда сам: нужен одноразовый токен, который
выдаёт человек в UI и который исполнитель только гасит.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, Optional, Protocol

from . import guardrails, memory as memory_seam, perception, strategy

#: Версия отчёта о прогоне.
SCHEMA = "issut_run.v1"

#: Прогон закончился — план выполнен, отправка на совести человека.
STATUS_SUBMITTED = "submitted"

#: Всё заполнено, ждём подтверждения отправки.
STATUS_AWAITING = "awaiting_confirmation"

#: Что-то пошло не так: отказ, промах по селектору, лимит попыток.
STATUS_FAILED = "failed"

#: План не запускался вовсе.
STATUS_SKIPPED = "skipped"

#: Сколько экранов многошаговой анкеты агент проходит за один прогон.
#: Больше — это уже сайт, а не анкета: там человек нужен рядом.
MAX_SCREENS = 5


class ExecutorError(ValueError):
    """Прогон невозможен: нет драйвера, сломан план."""


class Driver(Protocol):
    """Минимальный браузер, которого хватает исполнителю."""

    def graph(self) -> Dict[str, Any]: ...
    def fill(self, intent: str, value: str) -> None: ...
    def upload(self, intent: str, path: str) -> None: ...
    def click(self, intent: str) -> None: ...
    def screenshot(self) -> str: ...


def _selector(driver: Any, node: Mapping[str, Any]) -> str:
    """Селектор для памяти: спрашиваем драйвер, иначе — идентификатор узла."""
    getter = getattr(driver, "selector", None)
    if callable(getter):
        try:
            found = getter(node.get("intent"))
        except Exception:  # noqa: BLE001 - память не должна ломать прогон
            found = ""
        if found:
            return str(found)
    return str(node.get("id") or "")


def _snapshot(driver: Any) -> str:
    """Скриншот для журнала. Не сделался — не беда, шаг важнее."""
    getter = getattr(driver, "screenshot", None)
    if not callable(getter):
        return ""
    try:
        return str(getter() or "")
    except Exception:  # noqa: BLE001 - журнал не должен ронять прогон
        return ""


def run(
    plan_value: Mapping[str, Any],
    driver: Any,
    *,
    guard: Optional[guardrails.Guard] = None,
    memory: Optional[memory_seam.Memory] = None,
    url: str = "",
    confirmation: Optional[Callable[[Mapping[str, Any]], Optional[str]]] = None,
    consent: bool = False,
) -> Dict[str, Any]:
    """Выполнить план. Возвращает отчёт; ничего не глотает молча.

    ``consent=True`` — человек уже разрешил отправить без него, и тогда клик
    делает агент. Это не отмена ограничителей: согласие одноразовое
    (``Guard.consume_consent``), лимит отправок в час тот же, а неживой драйвер
    (``ReplayDriver``) не кликает даже с согласием — иначе агент «отправил бы»
    в снимок экрана.
    """
    if not isinstance(plan_value, Mapping):
        raise ExecutorError("план: ожидался объект")
    if driver is None:
        raise ExecutorError("план: нет драйвера браузера")
    guard = guard if guard is not None else guardrails.Guard()

    application_id = str(plan_value.get("application_id") or "")
    tasks = [task.get("title") for task in plan_value.get("tasks") or []]
    if plan_value.get("status") == strategy.STATUS_BLOCKED:
        return {
            "schema": SCHEMA,
            "status": STATUS_SKIPPED,
            "application_id": application_id,
            "tasks": tasks,
            "journal": guard.journal,
            "summary": guard.summary(),
            "error": "план заблокирован: нет кнопки отправки",
        }

    graph = driver.graph()
    host = memory_seam.domain_of(url) or memory_seam.domain_of(graph.get("url") or "")
    error = ""
    status = STATUS_AWAITING
    screens = 1
    current = plan_value

    while True:
        for step in strategy.fills(current):
            intent = str(step.get("intent") or "")
            try:
                guard.before_step(intent)
            except guardrails.Refused as refusal:
                guard.record("step", intent=intent, status="refused")
                error = str(refusal)
                status = STATUS_FAILED
                break

            node = perception.one(graph, intent)
            if node is None:
                guard.record("missing", intent=intent, status="missing")
                if memory is not None and host:
                    memory.invalidate(host, intent)
                continue

            action = str(step.get("action") or "")
            try:
                if action == "upload":
                    guardrails.check_value(intent, step.get("source"), node.get("value_hint"))
                    driver.upload(intent, str(step.get("source") or ""))
                else:
                    guardrails.check_value(intent, step.get("value"), node.get("value_hint"))
                    driver.fill(intent, str(step.get("value") or ""))
            except guardrails.Refused as refusal:
                guard.record(action, intent=intent, status="refused",
                             screenshot=_snapshot(driver))
                error = str(refusal)
                status = STATUS_FAILED
                break
            except Exception as failure:  # noqa: BLE001 - сбой сайта, а не логики
                guard.record(action, intent=intent, status="error", screenshot=_snapshot(driver))
                if memory is not None and host:
                    memory.fail(host, intent)
                error = f"{type(failure).__name__}: {failure}"
                status = STATUS_FAILED
                break

            guard.record(action, intent=intent, status="ok",
                         value=step.get("value") or step.get("source") or "")
            if memory is not None and host:
                memory.remember(host, intent, _selector(driver, node),
                                role=str(node.get("role") or ""))

        if status == STATUS_FAILED or strategy.submit_step(current) is not None:
            break
        # Портал вуза режет анкету на экраны: без перехода агент вставал бы на
        # первом же «Далее» и отчёт говорил бы «нет кнопки отправки». Идём
        # дальше только в живом браузере: снимок экрана переходить не может.
        nxt = perception.find(graph, "action:next")
        if not nxt or screens >= MAX_SCREENS or not bool(getattr(driver, "live", False)):
            break
        try:
            driver.click("action:next")
        except Exception as failure:  # noqa: BLE001 - сайт не пустил дальше
            guard.record("next", intent="action:next", status="error",
                         screenshot=_snapshot(driver))
            error = f"{type(failure).__name__}: {failure}"
            status = STATUS_FAILED
            break
        guard.record("next", intent="action:next", status="ok", value=f"экран {screens + 1}")
        screens += 1
        graph = driver.graph()
        # Новый экран — новый план: поля другие, значения те же (профиль из плана).
        current = strategy.plan(
            {"id": application_id, "profile": current.get("profile") or {}},
            graph,
            profile=current.get("profile") or {},
            assets=current.get("assets") or {},
        )
    report_screens = screens

    submit = strategy.submit_step(current)
    if status == STATUS_FAILED:
        pass
    elif submit is None:
        error = "в плане нет шага отправки"
        status = STATUS_FAILED
    elif consent:
        # Единственный путь, где клик делает агент. Условия те же, что у
        # токена подтверждения: одноразовость, лимит отправок, журнал.
        if not bool(getattr(driver, "live", False)):
            guard.record("submit", intent="action:submit", status="refused")
            error = (
                "согласие есть, но браузер не живой: replay — снимок экрана и он "
                "не кликает. Нужен живой браузер (ISSUT_LIVE_BROWSER=1)"
            )
            status = STATUS_FAILED
        else:
            try:
                guard.consume_consent(application_id)
                guard.record("consent", intent="action:submit", status="ok",
                             value="человек разрешил отправку без подтверждения")
                driver.click("action:submit")
            except guardrails.Refused as refusal:
                guard.record("submit", intent="action:submit", status="refused")
                error = str(refusal)
                status = STATUS_FAILED
            except Exception as failure:  # noqa: BLE001 - сбой сайта
                guard.record("submit", intent="action:submit", status="error",
                             screenshot=_snapshot(driver))
                error = f"{type(failure).__name__}: {failure}"
                status = STATUS_FAILED
            else:
                guard.record("submit", intent="action:submit", status="ok",
                             screenshot=_snapshot(driver))
                status = STATUS_SUBMITTED
    else:
        token = confirmation(plan_value) if callable(confirmation) else None
        if not token:
            guard.record("submit", intent="action:submit", status="awaiting",
                         screenshot=_snapshot(driver))
            status = STATUS_AWAITING
        else:
            try:
                guard.consume(token, application_id)
                driver.click("action:submit")
            except guardrails.Refused as refusal:
                guard.record("submit", intent="action:submit", status="refused")
                error = str(refusal)
                status = STATUS_FAILED
            except Exception as failure:  # noqa: BLE001 - сбой сайта
                guard.record("submit", intent="action:submit", status="error",
                             screenshot=_snapshot(driver))
                error = f"{type(failure).__name__}: {failure}"
                status = STATUS_FAILED
            else:
                guard.record("submit", intent="action:submit", status="ok",
                             screenshot=_snapshot(driver))
                status = STATUS_SUBMITTED

    report: Dict[str, Any] = {
        "schema": SCHEMA,
        "application_id": application_id,
        "status": status,
        "tasks": tasks,
        "journal": guard.journal,
        "summary": guard.summary(),
        "error": error,
        "screens": report_screens,
    }
    if memory is not None:
        report["memory"] = memory.summary()
    return report


class ReplayDriver:
    """Снимок экрана вместо браузера: проверяет план, но ничего не отправляет.

    Нужен там, где живого браузера нет (сервер API, тесты, демо): исполнитель
    проходит по плану, сверяет значения с профилем и пишет журнал — видно, что
    именно агент сделал бы. Отправка остаётся человеку: `click` не срабатывает.

    ``live = False`` — не украшение: исполнитель спрашивает этот признак, прежде
    чем кликнуть по «Отправить» по согласию человека. Снимок экрана не может
    отправить заявку, и притворяться, что отправил, нельзя.
    """

    live = False

    def __init__(self, graph: Mapping[str, Any]) -> None:
        if not isinstance(graph, Mapping) or not isinstance(graph.get("nodes"), list):
            raise ExecutorError("снимок: ожидался screen_graph.v1 с узлами")
        self._graph = dict(graph)
        self.fills: List[Dict[str, str]] = []
        self.uploads: List[Dict[str, str]] = []
        self.clicks: List[str] = []

    def graph(self) -> Dict[str, Any]:
        return self._graph

    def fill(self, intent: str, value: str) -> None:
        self.fills.append({"intent": intent, "value": guardrails.redact(intent, value)})

    def upload(self, intent: str, path: str) -> None:
        self.uploads.append({"intent": intent, "source": str(path)})

    def click(self, intent: str) -> None:
        if intent == "action:submit":
            raise ExecutorError("снимок экрана: кнопку отправки нажимает человек")
        self.clicks.append(intent)

    def screenshot(self) -> str:
        return ""

    def selector(self, intent: Optional[str]) -> str:
        """Селектор по намерению — из самого снимка, без координат."""
        for node in self._graph.get("nodes") or []:
            if node.get("intent") == intent:
                return f"[data-issut-intent='{intent}']#{node.get('id')}"
        return ""


class PlaywrightDriver:
    """Браузер через Playwright. Импорт ленивый: без него всё остальное работает.

    Драйвер намеренно тонкий: он умеет только то, что просит исполнитель, и не
    хранит координат. Поиск узла — по `semantic_intent`, дальше по роли и
    подписи (фолбэк), как и описано в контракте восприятия.
    """

    #: Настоящий браузер: только он умеет нажать «Отправить» по согласию человека.
    live = True

    def __init__(
        self,
        *,
        headless: bool = True,
        timeout: float = 15000.0,
        channel: str = "",
    ) -> None:
        self.headless = bool(headless)
        self.timeout = float(timeout)
        #: `chrome` / `msedge` — браузер из системы. Нужен там, где сборка
        #: Playwright не поддерживает macOS (встроенный chromium не скачивается).
        self.channel = str(channel or "")
        self._playwright = None
        self._browser = None
        self._page = None
        #: намерение → узел, снятый с самой страницы (id и подпись годятся в селектор)
        self._by_intent: Dict[str, Dict[str, Any]] = {}
        #: собственный поток браузера: Playwright sync привязывает loop к потоку
        self._pool: Any = None

    # --- жизненный цикл --------------------------------------------------
    def open(self, url: str = "") -> "PlaywrightDriver":
        # Playwright sync API привязывает event loop к потоку. Если открыть
        # браузер в воркере uvicorn, в этом потоке остаётся запущенный loop, и
        # **следующий** запрос падает с «Sync API inside the asyncio loop».
        # Поэтому браузер живёт в своём потоке, а вызывающий только ждёт ответ.
        from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415 - ленивый

        self.close()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="issut-browser")
        self._call(self._open_sync, url)
        return self

    def _open_sync(self, url: str) -> None:
        try:
            from playwright.sync_api import sync_playwright  # noqa: PLC0415 - ленивый
        except ImportError as error:  # pragma: no cover - зависит от окружения
            raise ExecutorError(
                "Playwright не установлен: pip install playwright && playwright install chromium "
                "(или задайте ISSUT_BROWSER_CHANNEL=chrome для браузера из системы)"
            ) from error
        self._playwright = sync_playwright().start()
        launch: Dict[str, Any] = {"headless": self.headless}
        if self.channel:
            launch["channel"] = self.channel
        self._browser = self._playwright.chromium.launch(**launch)
        self._page = self._browser.new_page()
        self._page.set_default_timeout(self.timeout)
        if url:
            self._page.goto(url)

    def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool is None:
            return
        try:
            pool.submit(self._close_sync).result()
        except Exception:  # noqa: BLE001 - закрытие не должно падать
            pass
        finally:
            pool.shutdown(wait=False)
        self._page = self._browser = self._playwright = None

    def _close_sync(self) -> None:
        for closer in (getattr(self._browser, "close", None), getattr(self._playwright, "stop", None)):
            if callable(closer):
                try:
                    closer()
                except Exception:  # noqa: BLE001 - закрытие не должно падать
                    pass

    def _call(self, func: Any, *args: Any) -> Any:
        """Шаг драйвера — в его собственном потоке, с пробросом ошибки наружу."""
        if self._pool is None:
            raise ExecutorError("браузер не открыт: сначала open()")
        return self._pool.submit(func, *args).result()

    def __enter__(self) -> "PlaywrightDriver":
        return self.open()

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # --- протокол драйвера ----------------------------------------------
    #: Один запрос на узел: `input_value()` на кнопке падает, и кнопка отправки
    #: терялась из графа — план объявлял «нет кнопки отправки». Свойства читаем
    #: терпимо: чего нет, то пусто.
    _NODE_JS = """el => ({
        id: el.getAttribute('id') || '',
        role: el.getAttribute('role') || el.tagName.toLowerCase(),
        label: (el.labels && el.labels[0] && el.labels[0].innerText)
            || el.getAttribute('aria-label') || el.innerText
            || el.getAttribute('placeholder') || el.getAttribute('name') || '',
        required: el.hasAttribute ? el.hasAttribute('required') : false,
        // У отметки нет текстового значения: «on» — это не ввод пользователя,
        // иначе защита от подмены считает чекбокс уже заполненным.
        value: ((el.type === 'checkbox' || el.type === 'radio')
            ? ''
            : (typeof el.value === 'string' ? el.value : '')),
        tag: el.tagName.toLowerCase(),
        type: (el.getAttribute('type') || '').toLowerCase()
    })"""

    def graph(self) -> Dict[str, Any]:  # pragma: no cover - требует браузера
        return self._call(self._graph_sync)

    def _graph_sync(self) -> Dict[str, Any]:  # pragma: no cover - требует браузера
        page = self._require_page()
        tree: List[Dict[str, Any]] = []
        for handle in page.locator("input, select, textarea, button, a, [role]").all():
            try:
                info = handle.evaluate(self._NODE_JS) or {}
            except Exception:  # noqa: BLE001 - узел мог исчезнуть
                continue
            tree.append({
                "id": str(info.get("id") or ""),
                "role": str(info.get("role") or ""),
                "label": str(info.get("label") or ""),
                "required": bool(info.get("required")),
                "value": str(info.get("value") or ""),
                "tag": str(info.get("tag") or ""),
                "type": str(info.get("type") or ""),
            })
        graph = perception.build_graph(tree, url=page.url, title=page.title())
        self._by_intent = {}
        for node in graph.get("nodes") or []:
            intent = node.get("intent")
            if intent and intent not in self._by_intent:
                self._by_intent[str(intent)] = node
        return graph

    def fill(self, intent: str, value: str) -> None:  # pragma: no cover
        self._call(self._fill_sync, intent, value)

    def _fill_sync(self, intent: str, value: str) -> None:  # pragma: no cover
        locator = self._locator(intent)
        kind = ""
        try:
            kind = str(locator.get_attribute("type") or "").lower()
        except Exception:  # noqa: BLE001 - узел мог исчезнуть
            kind = ""
        if kind in ("checkbox", "radio"):
            # Значение из профиля («да») — это отметка, а не текст в чекбоксе.
            if not locator.is_checked():
                locator.check()
            return
        try:
            tag = str(locator.evaluate("el => el.tagName.toLowerCase()")).lower()
        except Exception:  # noqa: BLE001 - узел мог исчезнуть
            tag = ""
        if tag == "select":
            try:
                locator.select_option(value=value)
            except Exception:  # noqa: BLE001 - вариант мог быть подписью
                locator.select_option(label=value)
            return
        locator.fill(value)

    def upload(self, intent: str, path: str) -> None:  # pragma: no cover
        self._call(lambda: self._locator(intent).set_input_files(path))

    def click(self, intent: str) -> None:  # pragma: no cover
        self._call(lambda: self._locator(intent).click())

    def screenshot(self) -> str:  # pragma: no cover
        return self._call(self._screenshot_sync)

    def _screenshot_sync(self) -> str:  # pragma: no cover
        page = self._require_page()
        return f"screenshot:{page.url}:{int(getattr(page, 'clock', None) and 0 or 0)}"

    def selector(self, intent: Optional[str]) -> str:  # pragma: no cover
        if not intent:
            return ""
        return f"[data-issut-intent='{intent}']"

    # --- внутреннее ------------------------------------------------------
    def _require_page(self) -> Any:  # pragma: no cover
        if self._page is None:
            raise ExecutorError("браузер не открыт: сначала open()")
        return self._page

    def _locator(self, intent: str) -> Any:  # pragma: no cover
        """Элемент по намерению, а если разметки нет — по id, подписи и роли.

        Реальные сайты вузов не размечены `data-issut-intent`, поэтому одного
        атрибута мало: узел, снятый `graph()`, даёт id и подпись, и по ним
        элемент находится без координат.
        """
        page = self._require_page()
        found = page.locator(f"[data-issut-intent='{intent}']")
        if found.count():
            return found.first
        node = self._by_intent.get(str(intent)) or {}
        node_id = str(node.get("id") or "")
        if node_id:
            by_id = page.locator(f"#{node_id}")
            if by_id.count():
                return by_id.first
        label = str(node.get("label") or "")
        if label:
            by_label = page.get_by_label(label, exact=False)
            if by_label.count():
                return by_label.first
            by_role = page.get_by_role(str(node.get("role") or "textbox"), name=label, exact=False)
            if by_role.count():
                return by_role.first
        raise ExecutorError(f"элемент {intent} не найден ни по намерению, ни по подписи")


def describe(report: Mapping[str, Any]) -> str:
    """Строка для журнала: что закончилось и почему."""
    return (
        f"прогон {report.get('application_id') or '—'}: {report.get('status')}"
        f", шагов {len(report.get('journal') or [])}"
        + (f", ошибка: {report.get('error')}" if report.get("error") else "")
    )


__all__ = [
    "Driver",
    "ExecutorError",
    "PlaywrightDriver",
    "ReplayDriver",
    "SCHEMA",
    "STATUS_AWAITING",
    "STATUS_FAILED",
    "STATUS_SKIPPED",
    "STATUS_SUBMITTED",
    "describe",
    "run",
]
