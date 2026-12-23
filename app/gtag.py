"""Google Analytics for the single-page UI.

The tag is attached to the page only when ``GA_MEASUREMENT_ID`` holds a
well-formed stream ID. Two reasons to be strict about this:

* a copy of the app that is not meant to be measured must not send its visitors
  to ``googletagmanager.com`` at all — the page stays offline until somebody
  gives it an ID;
* a typo in the ID would otherwise produce a tag that loads and then reports
  nothing, which is worse than no tag, because the dashboard looks fine while
  staying empty. A malformed value is ignored and reported once.

Two kinds of page wear this tag. The single-page app reports every screen itself
through its own bridge (``window.__screenBridge`` in ``web/index.html``), so the
bridge owns ``page_view`` there. The standalone pages — exams, HSKK, admissions —
have no bridge and get one ``page_view`` per hash route from here instead.

Counting both was the bug worth naming: over 24.09–23.12.2026 the property
recorded 1492 ``page_view`` against 672 ``screen_view``, because every hash
change on the app page was counted a second time by the snippet below.
"""

from __future__ import annotations

import os
import re
import warnings

ENV_VAR = "GA_MEASUREMENT_ID"

# A GA4 stream hands out ``G-ABC123XYZ4``; Universal Analytics property IDs look
# like ``UA-123456-1`` and are still accepted, because an account created back
# then may still be the one in use.
ID_PATTERN = re.compile(r"^(G-[A-Z0-9]{4,}|UA-\d{4,}-\d{1,4})$", re.IGNORECASE)

HEAD_CLOSE = "</head>"


def accepted(raw: str | None) -> str:
    """``raw`` when it is a plausible stream ID, ``""`` otherwise.

    Every path into the tag goes through here, so a malformed ID cannot slip in
    by being passed to :func:`snippet` directly instead of read from the
    environment.
    """
    value = (raw or "").strip()
    if not value:
        return ""
    if not ID_PATTERN.match(value):
        warnings.warn(
            f"{value!r} is not a Google Analytics stream ID "
            "(expected G-XXXXXXXXXX), so no analytics tag is attached",
            RuntimeWarning,
            stacklevel=2,
        )
        return ""
    return value


def measurement_id() -> str:
    """The configured stream ID, or ``""`` when analytics is switched off."""
    return accepted(os.environ.get(ENV_VAR))


def snippet(stream_id: str | None = None) -> str:
    """The ``<script>`` block for ``stream_id``, or ``""`` when there is none."""
    stream_id = measurement_id() if stream_id is None else accepted(stream_id)
    if not stream_id:
        return ""
    return f"""<script async src="https://www.googletagmanager.com/gtag/js?id={stream_id}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag() {{ dataLayer.push(arguments); }}
  // Internal traffic — the developer's own clicks must not land in the report,
  // where they read as a separate audience with a 9% engagement rate (GA4,
  // 17.11–14.12.2026). Two cases: local runs (checked here, every time) and the
  // author's own visits to the live site. The second is a GA4 admin setting
  // ("internal traffic rules"), which no API exposes and which is easy to get
  // wrong, so the device opts out itself instead: open the site once with
  // ?internal=1 and this browser stays silent from then on, locally and in
  // production alike. ``ga-disable-<id>`` is the official switch: gtag.js stops
  // sending while the rest of the code keeps calling it as usual.
  let internal = /^(localhost|127\\.\\d+\\.\\d+\\.\\d+|0\\.0\\.0\\.0|\\[::1\\])$/i.test(window.location.hostname);
  try {{
    if (/(^|[?&])internal=1(&|$)/.test(window.location.search)) {{
      localStorage.setItem('ga_internal', '1');
    }}
    if (localStorage.getItem('ga_internal') === '1') internal = true;
  }} catch (e) {{}}
  if (internal) {{
    window['ga-disable-{stream_id}'] = true;
    window.gtag = function () {{}};
  }}
  gtag('js', new Date());
  // The automatic page_view is off: the UI reports every screen itself (see the
  // analytics bridge in web/index.html), so counting one here as well would
  // double the first screen and flatten the depth the screenshots are about.
  gtag('config', '{stream_id}', {{ send_page_view: false }});
  // Screens are hash routes: the document never reloads, so a visit has to be
  // reported by hand or the dashboard only ever sees the landing screen.
  // ``page_location`` and not ``page_path``: GA4 ignores a hand-written page_path
  // in an event, so the screen name has to ride inside a parameter it reads.
  //
  // Only for pages that have no bridge of their own. The single-page app sets
  // ``window.__screenBridge`` in its <script>, which runs before ``load`` — so
  // it reports every screen itself and this must stay quiet, or each screen is
  // counted twice (1492 page_view against 672 screen_view in 90 days).
  window.addEventListener('load', () => {{
    if (window.__screenBridge) return;
    const report = () => gtag('event', 'page_view', {{
      page_location: window.location.href,
      page_title: document.title,
    }});
    report();
    window.addEventListener('hashchange', report);
  }});
  // The product is bilingual and remembers the choice in localStorage, so the
  // language cannot be read from the URL: it is read from the document, once on
  // load and again whenever the switcher changes it. Assigning the attribute
  // fires the observer even when the value is the same, so repeats are dropped.
  let reportedLanguage = null;
  const reportLanguage = () => {{
    const language = document.documentElement.lang || 'unknown';
    if (language === reportedLanguage) return;
    reportedLanguage = language;
    gtag('event', 'app_language', {{ language }});
  }};
  window.addEventListener('load', reportLanguage);
  new MutationObserver(reportLanguage).observe(document.documentElement, {{
    attributes: true,
    attributeFilter: ['lang'],
  }});
</script>"""


def with_analytics(html: str, stream_id: str | None = None) -> str:
    """``html`` with the analytics tag inserted, or unchanged when switched off."""
    tag = snippet(stream_id)
    if not tag or HEAD_CLOSE not in html:
        return html
    return html.replace(HEAD_CLOSE, tag + "\n" + HEAD_CLOSE, 1)
