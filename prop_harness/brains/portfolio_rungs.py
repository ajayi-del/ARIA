"""Portfolio rungs — company + intraday green-lock (2026-12-01).

R_GREEN_LOCK: when day peak PnL clears 1.5× day_budget and the live book
(realized + open uPnL) retraces below 0.60× that peak, arm day_budget_latch
(probe-only new admits). Pure verdict; latch IO lives in the harness.

Company rung: Σ fresh-sleeve day_realized steps risk down before the hard
G3 breaker (−$250). Fail-OPEN on dark book_view.
"""

from __future__ import annotations

from typing import Any

R_GREEN_LOCK = "R_GREEN_LOCK"
COMPANY_RUNG = "company_portfolio_rung"

DEFAULT_PEAK_ARM_MULT = 1.5
DEFAULT_GIVEBACK_FRAC = 0.60
DEFAULT_G3_BREAKER_USD = -250.0
# Soft company steps (above hard breaker): (Σrealized ≤ threshold) → mult
COMPANY_RUNG_STEPS: tuple[tuple[float, float], ...] = (
    (-80.0, 0.85),
    (-140.0, 0.70),
    (-180.0, 0.50),
)


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:
        return None
    return v


def ratchet_day_peak(state: dict, day_pnl: float) -> float:
    """Raise-only day peak inside a mutable state dict."""
    prev = _f(state.get("day_peak_pnl")) or 0.0
    if day_pnl > prev:
        state["day_peak_pnl"] = float(day_pnl)
        return float(day_pnl)
    return prev


def r_green_lock_verdict(
        *,
        enabled: bool = True,
        day_budget: Any,
        day_realized: Any,
        open_upnl: Any = 0.0,
        state: dict | None = None,
        peak_arm_mult: float = DEFAULT_PEAK_ARM_MULT,
        giveback_frac: float = DEFAULT_GIVEBACK_FRAC,
) -> dict[str, Any] | None:
    """Arm R_GREEN_LOCK when green day round-trips past giveback rail.

    Returns detail dict with reason=R_GREEN_LOCK, or None (no arm).
    """
    if not enabled:
        return None
    bud = _f(day_budget)
    realized = _f(day_realized)
    upnl = _f(open_upnl) or 0.0
    if bud is None or bud <= 0 or realized is None:
        return None
    live = float(realized) + float(upnl)
    st = state if isinstance(state, dict) else {}
    peak = ratchet_day_peak(st, live)
    arm_line = float(peak_arm_mult) * float(bud)
    if peak + 1e-12 < arm_line:
        return None
    floor = float(giveback_frac) * float(peak)
    if live + 1e-12 >= floor:
        return None
    return {
        "reason": R_GREEN_LOCK,
        "day_budget": float(bud),
        "day_peak_pnl": float(peak),
        "live_pnl": float(live),
        "giveback_frac": float(giveback_frac),
        "threshold": float(floor),
        "arm_line": float(arm_line),
    }


def company_day_realized(view: dict | None, *, now: float | None = None,
                         stale_s: float = 180.0) -> float | None:
    """Σ day_realized across fresh sleeves in book_view. None if dark."""
    if not isinstance(view, dict):
        return None
    sleeves = view.get("sleeves")
    if not isinstance(sleeves, dict) or not sleeves:
        return None
    import time as _time
    ts = float(now if now is not None else _time.time())
    total = 0.0
    n = 0
    for row in sleeves.values():
        if not isinstance(row, dict):
            continue
        rts = _f(row.get("ts"))
        if rts is None or (ts - rts) > float(stale_s):
            continue
        r = _f(row.get("day_realized"))
        if r is None:
            bud = row.get("budget") if isinstance(row.get("budget"), dict) else {}
            r = _f(bud.get("realized"))
        if r is None:
            continue
        total += float(r)
        n += 1
    if n <= 0:
        return None
    return total


def company_portfolio_rung_verdict(
        *,
        enabled: bool = True,
        company_realized: Any,
        g3_breaker_usd: float = DEFAULT_G3_BREAKER_USD,
        steps: tuple[tuple[float, float], ...] = COMPANY_RUNG_STEPS,
        coh_big: float = 7.0,
) -> dict[str, Any] | None:
    """Soft company risk haircut before hard G3 breaker.

    Returns {size_mult, require_coh_big, company_realized, rung} or None
    when flat / above all soft steps. Hard breaker itself is NOT armed
    here (formation G3 owns −$250 halt).
    """
    if not enabled:
        return None
    cr = _f(company_realized)
    if cr is None:
        return None
    if cr <= float(g3_breaker_usd) + 1e-12:
        # At/through hard breaker — caller already has formation halt;
        # still surface 0× for honesty.
        return {
            "event": COMPANY_RUNG,
            "size_mult": 0.0,
            "require_coh_big": True,
            "coh_big": float(coh_big),
            "company_realized": float(cr),
            "rung": "G3",
            "g3_breaker": True,
        }
    mult = 1.0
    rung = "R0"
    # Most-negative threshold that still binds wins (tightest haircut).
    for thr, m in sorted(steps, key=lambda x: x[0]):  # -180, -140, -80
        if cr <= float(thr) + 1e-12:
            mult = float(m)
            rung = f"C{thr:.0f}"
            break
    if mult >= 1.0 - 1e-12:
        return None
    return {
        "event": COMPANY_RUNG,
        "size_mult": float(mult),
        "require_coh_big": float(mult) <= 0.50 + 1e-12,
        "coh_big": float(coh_big),
        "company_realized": float(cr),
        "rung": rung,
        "g3_breaker": False,
    }
