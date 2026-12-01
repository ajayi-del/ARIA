"""Index OR individuals never-both (founding §12.1).

Basket A = listed index products (XYZ100 / SP500 / MAGS / …).
Basket B = tech names (megacap + semis + equity_ai + equity_sw).

Same-side open in A blocks B (and vice versa) inside one sleeve.
Company consult reads book_view peer/own exposures (skip intent,
skip stale). Kill: enabled=False → None. Fail-OPEN on garbage.

No shadow path — Governor 2026-12-01: LIVE refuse/allow.
"""

from __future__ import annotations

import time
from typing import Any

from prop_harness.brains.book_view import norm_asset
from prop_harness.families import family_of

INDEX_BASKET = "index_basket"
STALE_S = 120.0

_INDEX_BARE = (
    "XYZ100", "SP500", "MAGS", "JP225", "KR200", "NIFTY", "IBOV", "KORU",
)
INDEX_ASSETS = frozenset(
    {f"xyz:{a}" for a in _INDEX_BARE} | set(_INDEX_BARE)
)
TECH_FAMILIES = frozenset({
    "equity_megacap", "equity_semis", "equity_ai", "equity_sw",
})

_BUY = frozenset({"buy", "long"})
_SELL = frozenset({"sell", "short"})


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def _norm_side(side: Any) -> str | None:
    s = str(side or "").strip().lower()
    if s in _BUY:
        return "buy"
    if s in _SELL:
        return "sell"
    return None


def basket_of(asset: Any) -> str | None:
    """Return 'index' | 'tech' | None. Index membership is the founding
    list (both xyz: and bare); tech is family_of ∈ TECH_FAMILIES, with
    a xyz: prefix retry so NVDA and xyz:NVDA land in the same basket."""
    try:
        raw = str(asset or "").strip()
    except Exception:
        return None
    if not raw:
        return None
    bare = norm_asset(raw)
    if raw in INDEX_ASSETS or bare in INDEX_ASSETS:
        return "index"
    fam = family_of(raw)
    if fam in TECH_FAMILIES:
        return "tech"
    if bare and not raw.startswith("xyz:"):
        fam = family_of(f"xyz:{bare}")
        if fam in TECH_FAMILIES:
            return "tech"
    return None


def _refuse(held_asset: Any, asset: Any) -> str:
    return f"index_basket: {held_asset} vs {asset}"


def _held_conflicts(held: dict, cand_side: str, cand_b: str) -> Any:
    """Return held asset string when it is same-side opposite-basket."""
    if held.get("status") and held.get("status") != "open":
        return None
    held_asset = held.get("asset")
    if not held_asset:
        return None
    if _norm_side(held.get("side")) != cand_side:
        return None
    held_b = basket_of(held_asset)
    if held_b is None or held_b == cand_b:
        return None
    return held_asset


def index_basket_verdict(
        enabled: bool,
        asset: Any,
        side: Any,
        open_brackets: list | None,
) -> str | None:
    """Refuse same-side opposite-basket add. None = allow.

    status is honoured only when present (missing → treat as open).
    """
    if not enabled:
        return None
    try:
        cand_b = basket_of(asset)
        if cand_b is None:
            return None
        cand_side = _norm_side(side)
        if cand_side is None:
            return None
        if open_brackets is None:
            return None
        if not isinstance(open_brackets, (list, tuple)):
            return None
        for held in open_brackets:
            if not isinstance(held, dict):
                continue
            conflict = _held_conflicts(held, cand_side, cand_b)
            if conflict is not None:
                return _refuse(conflict, asset)
        return None
    except (TypeError, ValueError, AttributeError, KeyError):
        return None


def company_index_basket_verdict(
        enabled: bool,
        asset: Any,
        side: Any,
        view: dict | None,
        own_sleeve: Any,
        now: float | None,
        stale_s: float = STALE_S,
) -> str | None:
    """Refuse when a fresh peer/own book_view sleeve already holds the
    opposite basket on the same side. Skip intent rows and stale sleeves.
    own_sleeve is accepted for the splice API; all fresh sleeves including
    own are scanned (founding: peer/own).
    """
    if not enabled:
        return None
    try:
        cand_b = basket_of(asset)
        if cand_b is None:
            return None
        cand_side = _norm_side(side)
        if cand_side is None:
            return None
        if not isinstance(view, dict):
            return None
        sleeves = view.get("sleeves")
        if not isinstance(sleeves, dict):
            return None
        ts = float(now if now is not None else time.time())
        try:
            stale = float(stale_s)
        except (TypeError, ValueError):
            stale = STALE_S
        if stale != stale or stale < 0:
            stale = STALE_S
        # own_sleeve is the splice API slot; founding scans peer AND own
        # so we do not skip it. Name kept so callers pass it positionally.
        for _name, entry in sleeves.items():
            if not isinstance(entry, dict):
                continue
            ets = _f(entry.get("ts"))
            if ets is None or (ts - ets) > stale:
                continue
            exposure = entry.get("exposure")
            if not isinstance(exposure, list):
                continue
            for row in exposure:
                if not isinstance(row, dict) or row.get("intent"):
                    continue
                conflict = _held_conflicts(row, cand_side, cand_b)
                if conflict is not None:
                    return _refuse(conflict, asset)
        return None
    except (TypeError, ValueError, AttributeError, KeyError):
        return None
