"""Formation guardrails (2026-11-22 — cross-sleeve $75/day risk plan,
Governor GO "ship all live"). Three company-level binds consulted at
admission on the shared book_view plane:

G1 portfolio risk cap — per-trade risk ≤ frac × Σ fresh sleeve equity.
   Own equity is LOCAL (always fresh); stale/dark peers exclude
   themselves, which only shrinks the cap — structurally fail-closed
   (missing data tightens, never loosens).
G2 cluster cap — one family×side cluster company-wide ≤ max_seats
   sleeves AND ≤ max_risk_usd aggregate open risk. The twin gate owns
   exact asset+side; this owns the correlated fan-out (2026-11-22:
   one ANT tap hit ARIA + ns_stock together).
G3 circuit breaker — Σ fresh day_realized ≤ threshold → admission
   stand-down until the UTC day rolls (peer rows reset on their own
   budget roll — no manual clear). Management/exits untouched.

Kill: PROP_PORTFOLIO_RISK_GATE=0 / PROP_FORMATION_CLUSTER_CAP=0 /
PROP_FORMATION_BREAKER=0. G2/G3 fail-OPEN on missing/garbage view
(book_view doctrine); G1 never invents equity.
"""

from __future__ import annotations

import time
from typing import Any

STALE_S = 120.0          # matches book_view peer freshness
DEFAULT_RISK_FRAC = 0.01
DEFAULT_CLUSTER_MAX_RISK_USD = 100.0
DEFAULT_CLUSTER_MAX_SEATS = 2
DEFAULT_BREAKER_THRESHOLD_USD = -250.0

_SIDES = {"buy", "sell", "long", "short"}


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
    if s == "long":
        return "buy"
    if s == "short":
        return "sell"
    return s if s in ("buy", "sell") else None


def fresh_sleeves(view: dict | None, own_sleeve: str,
                  now: float | None = None,
                  stale_s: float = STALE_S) -> list[tuple[str, dict]]:
    """[(sleeve, entry)] whose ts is within stale_s. Own included."""
    ts = float(now if now is not None else time.time())
    if not isinstance(view, dict):
        return []
    sleeves = view.get("sleeves")
    if not isinstance(sleeves, dict):
        return []
    out = []
    for name, entry in sleeves.items():
        if not isinstance(entry, dict):
            continue
        ets = _f(entry.get("ts"))
        if ets is None or (ts - ets) > stale_s:
            continue
        out.append((str(name), entry))
    return out


def portfolio_cap_usd(view: dict | None, own_sleeve: str,
                      own_equity: Any,
                      frac: float = DEFAULT_RISK_FRAC,
                      now: float | None = None,
                      stale_s: float = STALE_S
                      ) -> tuple[float | None, dict[str, Any]]:
    """G1: cap = frac × (own + Σ fresh peer equity).

    None only when NOTHING readable exists (no own equity AND no fresh
    peer equity) — callers treat None as "no bind" (upstream drawdown
    dark guard already stands admission down). Peers without an equity
    key (pre-G1 code) are excluded — the cap tightens, never loosens."""
    frac_f = _f(frac) or 0.0
    detail: dict[str, Any] = {"frac": frac_f, "own_equity": _f(own_equity),
                              "peers_counted": 0, "peers_fresh": 0}
    if frac_f <= 0:
        return None, detail
    total = 0.0
    counted = False
    own = _f(own_equity)
    if own is not None and own > 0:
        total += own
        counted = True
    for name, entry in fresh_sleeves(view, own_sleeve, now, stale_s):
        if name == str(own_sleeve):
            continue  # own equity comes from the local drawdown brain
        detail["peers_fresh"] += 1
        eq = _f(entry.get("equity"))
        if eq is None or eq <= 0:
            continue
        total += eq
        detail["peers_counted"] += 1
        counted = True
    detail["sum_equity"] = round(total, 2)
    if not counted:
        return None, detail
    detail["cap_usd"] = round(frac_f * total, 2)
    return frac_f * total, detail


def breaker_active(view: dict | None, own_sleeve: str,
                   own_day_realized: Any,
                   threshold: float = DEFAULT_BREAKER_THRESHOLD_USD,
                   now: float | None = None,
                   stale_s: float = STALE_S
                   ) -> tuple[bool, dict[str, Any]]:
    """G3: Σ fresh day_realized (own + reporting peers) ≤ threshold.

    Sleeves without the key (pre-G3 code) are skipped — the visible sum
    fires the breaker regardless of coverage. Missing view → 0.0 sum →
    inactive (fail-OPEN: a broken plane must not stand the company down
    on phantom red)."""
    thr = _f(threshold)
    detail: dict[str, Any] = {"threshold": thr, "reporting": 0}
    if thr is None:
        return False, detail
    total = 0.0
    own = _f(own_day_realized)
    if own is not None:
        total += own
        detail["reporting"] += 1
    for name, entry in fresh_sleeves(view, own_sleeve, now, stale_s):
        if name == str(own_sleeve):
            continue
        dr = _f(entry.get("day_realized"))
        if dr is None:
            continue
        total += dr
        detail["reporting"] += 1
    detail["sum_day_realized"] = round(total, 2)
    active = detail["reporting"] > 0 and total <= thr
    return active, detail


def cluster_verdict(view: dict | None, own_sleeve: str,
                    family: Any, side: Any, new_risk: Any,
                    max_risk_usd: float = DEFAULT_CLUSTER_MAX_RISK_USD,
                    max_seats: int = DEFAULT_CLUSTER_MAX_SEATS,
                    now: float | None = None,
                    stale_s: float = STALE_S
                    ) -> dict[str, Any] | None:
    """G2: refusal dict when this entry would break the family×side
    cluster caps, else None. Intent rows and rows without family/risk
    are skipped (fail-OPEN per book_view doctrine)."""
    fam = str(family or "").strip()
    sd = _norm_side(side)
    risk = _f(new_risk)
    if not fam or sd is None or risk is None or risk <= 0:
        return None
    seats: set[str] = set()
    cluster_risk = 0.0
    for name, entry in fresh_sleeves(view, own_sleeve, now, stale_s):
        exposure = entry.get("exposure")
        if not isinstance(exposure, list):
            continue
        for row in exposure:
            if not isinstance(row, dict) or row.get("intent"):
                continue
            if str(row.get("family") or "").strip() != fam:
                continue
            if _norm_side(row.get("side")) != sd:
                continue
            seats.add(str(name))
            cluster_risk += _f(row.get("risk_usd")) or 0.0
    own_in = str(own_sleeve) in seats
    detail = {"family": fam, "side": sd, "seats": sorted(seats),
              "cluster_risk_usd": round(cluster_risk, 2),
              "new_risk_usd": risk, "max_seats": int(max_seats),
              "max_risk_usd": float(max_risk_usd)}
    if not own_in and len(seats) >= int(max_seats):
        detail["reason"] = "cluster_seats"
        return detail
    if cluster_risk + risk > float(max_risk_usd):
        detail["reason"] = "cluster_risk"
        return detail
    return None
