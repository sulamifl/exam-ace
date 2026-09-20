"""Free vs Premium access rules (PRD §12, §22, §23).

One file, plain rules, no feature flags service. The PRD is explicit about the
split, and equally explicit that the free tier must be genuinely useful: the
whole practice loop, the mistake system, micro-lessons, twin questions, the
diagnostic, the roadmap and basic analytics stay free for everyone.

What Premium adds here:

* the complete mock library — free gets the first :data:`FREE_MOCK_PAPERS`
  papers of the ordered library, which matches "approximately 2–3 meaningful
  full mock tests" from PRD §12,
* the full mistake history — free keeps the last :data:`FREE_MISTAKE_HISTORY`
  mistakes,
* deeper analytics: what kind of mistakes are being made and how accuracy splits
  across difficulty, instead of only the headline numbers.

Nothing else is rationed. A locked item always says why, so the paywall reads as
"more of the same system", not as a crippled product.
"""

from __future__ import annotations

FREE = "free"
PREMIUM = "premium"
PLANS = (FREE, PREMIUM)

FREE_MOCK_PAPERS = 2
FREE_MISTAKE_HISTORY = 8
MONTHLY_PRICE = 9.99

MOCK_LOCK_REASON = "The complete mock library is part of Premium."
ANALYTICS_LOCK_REASON = "Deeper mistake analytics is part of Premium."

#: The paywall copy. Only lists what this build actually gates — the roadmap,
#: daily plan and twin questions stay free, so they are not advertised here.
PREMIUM_BENEFITS = (
    "The complete mock library — every paper, not just the first two",
    f"Full mistake history — free keeps the last {FREE_MISTAKE_HISTORY}",
    "Deeper analytics: mistakes by type, accuracy by difficulty",
)


class PremiumRequired(PermissionError):
    """Raised when a free account asks for something only Premium unlocks."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def normalise(plan: str | None) -> str:
    return plan if plan in PLANS else FREE


def label(plan: str | None) -> str:
    return "Premium" if normalise(plan) == PREMIUM else "Free"


def is_premium(plan: str | None) -> bool:
    return normalise(plan) == PREMIUM


def entitlements(plan: str | None) -> dict:
    """What this plan unlocks, in the shape the UI consumes."""
    plan = normalise(plan)
    premium = plan == PREMIUM
    return {
        "plan": plan,
        "label": label(plan),
        "premium": premium,
        "mockPapers": None if premium else FREE_MOCK_PAPERS,
        "mistakeHistory": None if premium else FREE_MISTAKE_HISTORY,
        "deepAnalytics": premium,
        "price": MONTHLY_PRICE,
        "benefits": list(PREMIUM_BENEFITS),
    }


# --------------------------------------------------------------- mock library


def ordered_mock_ids(paper_ids) -> list[str]:
    """The library in a stable order, so "the first two" always means the same."""
    return sorted(paper_ids)


def mock_is_locked(plan: str | None, paper_id: str, paper_ids) -> bool:
    if is_premium(plan):
        return False
    order = ordered_mock_ids(paper_ids)
    if paper_id not in order:
        return False
    return order.index(paper_id) >= FREE_MOCK_PAPERS


def require_mock(plan: str | None, paper_id: str, paper_ids) -> None:
    if mock_is_locked(plan, paper_id, paper_ids):
        raise PremiumRequired(MOCK_LOCK_REASON)


def mock_access(plan: str | None, paper_ids) -> dict:
    """Counters for the mock library screen."""
    order = ordered_mock_ids(paper_ids)
    unlocked = order if is_premium(plan) else order[:FREE_MOCK_PAPERS]
    return {
        "available": len(order),
        "unlocked": len(unlocked),
        "locked": [paper for paper in order if paper not in unlocked],
    }


# ------------------------------------------------------------- mistake history


def mistake_limit(plan: str | None) -> int | None:
    """How many recent mistakes this plan keeps on the Progress screen."""
    return None if is_premium(plan) else FREE_MISTAKE_HISTORY


def deep_analytics(plan: str | None) -> bool:
    return is_premium(plan)
