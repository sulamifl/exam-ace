"""Search-engine and link-preview metadata for the public pages.

Why this exists. Over 24.09–23.12.2026 GA4 counted 850 sessions on
slayit.onrender.com and **not one** of them came from Organic Search: 757 were
Direct, 47 Referral, 38 Organic Social, 4 AI Assistant. The shell shipped a
``<title>`` and nothing else — no description, no canonical link, no preview
card — and both ``/robots.txt`` and ``/sitemap.xml`` answered 404, so a crawler
had neither a reason to index the page nor a list of pages to walk. On top of
that the whole UI is one inline script: what a crawler sees without executing
it is an empty ``<body>``.

The rules stay static on purpose — no template engine, no build step. The
server calls :func:`with_meta` for the app shell and serves :func:`robots_txt`
and :func:`sitemap_xml` as their own routes.
"""

from __future__ import annotations

import os
from html import escape

#: Set on Render to the public origin; without it the request's own origin is
#: used, so a local run advertises localhost and never a hard-coded stand.
BASE_ENV = "PUBLIC_BASE_URL"

SITE_NAME = "CSCA Prep"

TITLE = "CSCA Prep — a study plan built around your exam date"

#: One sentence a student would recognise: what the product does, not what it
#: hopes to be. Both languages are advertised, the English one is what a crawler
#: reads because the shell ships ``<html lang="en">``.
DESCRIPTION = (
    "Free exam preparation: a diagnostic test, a study plan built around your "
    "exam date and target score, and targeted practice on your weakest topics. "
    "CSCA, HSKK, SAT, IELTS and TOEFL."
)

DESCRIPTION_RU = (
    "Бесплатная подготовка к экзамену: диагностика, план занятий под дату "
    "экзамена и целевой балл и отработка самых слабых тем. CSCA, HSKK, SAT, "
    "IELTS и TOEFL."
)

HEAD_CLOSE = "</head>"

#: Pages a guest may open without an account (ТЗ §4) — the same list the sitemap
#: hands to a crawler. Every one of them is a public screen, not an API endpoint:
#: the JSON routes stay out.
PUBLIC_PAGES: tuple[str, ...] = (
    "/",
    "/api/exams/page",
    "/api/hskk/speaking/page",
    "/api/admissions/page",
    "/api/sprint/page",
    "/api/grill/page",
)


def base_url(configured: str | None = None, fallback: str = "") -> str:
    """The origin to advertise: ``PUBLIC_BASE_URL``, else the request's own.

    Returns ``""`` when neither is known, and every caller then omits the
    absolute-URL bits — a relative ``canonical`` or ``Sitemap:`` line is worse
    than no line at all.
    """
    value = (configured or os.getenv(BASE_ENV) or fallback or "").strip()
    return value.rstrip("/")


def _esc(text: str) -> str:
    return escape(text, quote=True)


def meta(base: str = "") -> str:
    """The tags the shell was missing: description, robots, preview card."""
    lines = [
        f'<meta name="description" content="{_esc(DESCRIPTION)}" />',
        '<meta name="robots" content="index,follow" />',
        f'<meta property="og:site_name" content="{_esc(SITE_NAME)}" />',
        f'<meta property="og:title" content="{_esc(TITLE)}" />',
        f'<meta property="og:description" content="{_esc(DESCRIPTION)}" />',
        '<meta property="og:type" content="website" />',
        '<meta property="og:locale" content="en_US" />',
        '<meta property="og:locale:alternate" content="ru_RU" />',
        '<meta name="twitter:card" content="summary" />',
    ]
    if base:
        lines.append(f'<link rel="canonical" href="{_esc(base)}/" />')
        lines.append(f'<meta property="og:url" content="{_esc(base)}/" />')
    return "\n".join(lines)


def with_meta(html: str, base: str = "") -> str:
    """``html`` with :func:`meta` inserted before ``</head>``.

    Inserting before the closing tag (rather than replacing a placeholder) keeps
    the function honest for any page that has a ``<head>``, and a page without
    one is returned untouched.
    """
    if HEAD_CLOSE not in html:
        return html
    return html.replace(HEAD_CLOSE, meta(base) + "\n" + HEAD_CLOSE, 1)


def robots_txt(base: str = "") -> str:
    """``robots.txt``: everything public is allowed.

    No ``Disallow: /api/`` on purpose — the public screens live under ``/api/``
    (``/api/exams/page``, ``/api/hskk/speaking/page``), and a blanket rule would
    hide exactly the pages the sitemap advertises.
    """
    lines = [
        "# CSCA Prep — everything a guest can open is meant to be found.",
        "User-agent: *",
        "Allow: /",
    ]
    if base:
        lines += ["", f"Sitemap: {base}/sitemap.xml"]
    return "\n".join(lines) + "\n"


def sitemap_xml(base: str = "") -> str:
    """``sitemap.xml`` over :data:`PUBLIC_PAGES`.

    Without a known origin the document would need relative URLs, which the
    sitemap protocol does not allow, so the caller gets an empty ``<urlset/>``
    instead of six URLs a crawler would reject.
    """
    head = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    )
    if not base:
        return head + "</urlset>\n"
    body = "".join(
        f"  <url><loc>{_esc(base + page)}</loc></url>\n" for page in PUBLIC_PAGES
    )
    return head + body + "</urlset>\n"
