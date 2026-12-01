"""Sleeve anti-lock — founding §12.3 direction diversity (2026-12-01).

WHY: if every live sleeve is net the same side, the company is an echo
chamber — one gap hits every army at once (constitution §3.1.3 / §12.3).
book_view already telemeters per-asset twins/opposites; it does not
census *net side per sleeve*. This brain does.

Census the shared book_view plane: a sleeve is fresh when its ts is
within stale_s (default 120s, book_view peer freshness). Per sleeve,
net_side = sign of Σ buy/long risk_usd − Σ sell/short risk_usd; when
every row lacks risk_usd, fall back to counts. long→buy, short→sell.
flat sleeves are ignored for unanimity (empty own book still lets
peers count).

If ≥ min_sleeves (default 3) directional fresh sleeves all net the same
side → warn. If warn AND block_enabled AND the candidate matches that
side → refuse anti_lock_same_side. Opposite candidates are legal
(they *break* the lock).

Fail-OPEN: missing/garbage view, stale peers, all-flat books never
bind. Crisis override is OFF (no harness risk_off plane yet).

Kill (caller-wired, this module has no I/O):
  PROP_ANTI_LOCK=0       → enabled=False → no warn, no block
  PROP_ANTI_LOCK_BLOCK=0 → block_enabled=False → warn-only
"""

from __future__ import annotations

import time
from typing import Any

STALE_S = 120.0
DEFAULT_MIN_SLEEVES = 3

REASON = "anti_lock_same_side"
WARN_EVENT = "anti_lock_warn"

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


def _empty_census(own_sleeve: str, min_sleeves: int) -> dict[str, Any]:
    return {
        "fresh_n": 0,
        "net_sides": {},
        "unanimous_side": None,
        "warn": False,
        "own_sleeve": str(own_sleeve or ""),
        "min_sleeves": int(min_sleeves),
        "directional_n": 0,
    }


def sleeve_net_side(entry: dict | None) -> str:
    """Net side of one sleeve entry: buy | sell | flat.

    Risk-weighted when any row carries risk_usd; otherwise buy-count
    minus sell-count. Intent rows and unknown sides are skipped.
    """
    if not isinstance(entry, dict):
        return "flat"
    exposure = entry.get("exposure")
    if not isinstance(exposure, list):
        return "flat"
    buy_risk = 0.0
    sell_risk = 0.0
    buy_n = 0
    sell_n = 0
    any_risk = False
    for row in exposure:
        if not isinstance(row, dict) or row.get("intent"):
            continue
        side = _norm_side(row.get("side"))
        if side is None:
            continue
        if side == "buy":
            buy_n += 1
        else:
            sell_n += 1
        risk = _f(row.get("risk_usd"))
        if risk is None:
            continue
        any_risk = True
        mag = abs(risk)
        if side == "buy":
            buy_risk += mag
        else:
            sell_risk += mag
    if any_risk:
        net = buy_risk - sell_risk
    else:
        net = float(buy_n - sell_n)
    if net > 0:
        return "buy"
    if net < 0:
        return "sell"
    return "flat"


def _fresh_entries(view: dict | None, now: float,
                   stale_s: float) -> list[tuple[str, dict]]:
    if not isinstance(view, dict):
        return []
    sleeves = view.get("sleeves")
    if not isinstance(sleeves, dict):
        return []
    out: list[tuple[str, dict]] = []
    for name, entry in sleeves.items():
        if not isinstance(entry, dict):
            continue
        ets = _f(entry.get("ts"))
        if ets is None or (now - ets) > stale_s:
            continue
        out.append((str(name), entry))
    return out


def anti_lock_census(view: dict | None,
                     own_sleeve: str,
                     now: float | None = None,
                     stale_s: float = STALE_S,
                     min_sleeves: int = DEFAULT_MIN_SLEEVES
                     ) -> dict[str, Any]:
    """Company net-side census. Fail-OPEN on missing/garbage view.

    Keys: fresh_n, net_sides {sleeve: side}, unanimous_side (buy|sell|None),
    warn. Flat sleeves sit in net_sides but do not vote.
    Own sleeve with no exposure still lets peers count — we never
    require own to hold risk before reading the rest of the company.
    """
    ts = float(now if now is not None else time.time())
    try:
        min_n = int(min_sleeves)
    except (TypeError, ValueError):
        min_n = DEFAULT_MIN_SLEEVES
    census = _empty_census(own_sleeve, min_n)
    if not isinstance(view, dict):
        return census
    try:
        stale = float(stale_s)
    except (TypeError, ValueError):
        stale = STALE_S
    if stale != stale or stale < 0:
        stale = STALE_S

    net_sides: dict[str, str] = {}
    for name, entry in _fresh_entries(view, ts, stale):
        net_sides[name] = sleeve_net_side(entry)
    census["fresh_n"] = len(net_sides)
    census["net_sides"] = net_sides

    directional = [s for s in net_sides.values() if s in ("buy", "sell")]
    census["directional_n"] = len(directional)
    unanimous: str | None = None
    if directional and all(s == directional[0] for s in directional):
        unanimous = directional[0]
    census["unanimous_side"] = unanimous
    census["warn"] = bool(unanimous is not None
                          and len(directional) >= min_n)
    return census


def anti_lock_verdict(enabled: bool,
                      block_enabled: bool,
                      view: dict | None,
                      own_sleeve: str,
                      candidate_side: Any,
                      now: float | None = None,
                      stale_s: float = STALE_S,
                      min_sleeves: int = DEFAULT_MIN_SLEEVES
                      ) -> tuple[str | None, dict[str, Any]]:
    """Admission consult. (reason|None, detail).

    enabled=False → (None, {disabled: True}). Otherwise detail carries
    the census fields + warn. reason is anti_lock_same_side only when
    warn AND block_enabled AND candidate_side matches unanimous_side.
    """
    if not enabled:
        return None, {"disabled": True}
    census = anti_lock_census(view, own_sleeve, now=now,
                              stale_s=stale_s, min_sleeves=min_sleeves)
    cand = _norm_side(candidate_side)
    detail = dict(census)
    detail["candidate_side"] = cand
    detail["block_enabled"] = bool(block_enabled)
    if (census["warn"] and block_enabled and cand is not None
            and cand == census["unanimous_side"]):
        return REASON, detail
    return None, detail
