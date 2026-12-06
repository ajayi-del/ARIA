"""Sweep re-entry brain — quick-invalidation reclaim mechanic (2026-12-06).

Governor directive (2026-12-06): "if we invalidate quick and enter behind
our entries we boost the right tail." A bracket stopped out within τ of
birth was invalidated FAST — the level was swept, not debated. When the
mark then RECLAIMS the birth entry, the sweep is complete and the defense
has re-asserted: rest a maker limit κ of the birth width BEHIND the birth
entry (better basis), same birth stop, half the birth risk.

Geometry (long; shorts mirrored):
    w      = entry_ref − birth_stop          (birth width)
    entry′ = entry_ref − κ·w                 (κ behind the birth entry)
    dist   = entry′ − birth_stop = (1−κ)·w
    qty    = (risk_frac · R_parent) / dist   (conveyor computes this)

One shot per idea: total idea risk is capped at (1 + risk_frac)·R — the
loss is already booked; the re-entry is the only new spend.

Mechanics: this brain only VERDICTS. The executor watches the registry
for qualifying loss closes, waits for the reclaim, and seeds a
source="sweep_reentry" row into the rebuild-lineage conveyor — the proven
resting-limit lifecycle (cancel-on-stale, knife guard, TTL,
adoption-with-protection, fill-pays-admission) owns the order. The
conveyor's fresh-signal arm gate is bypassed for sweep rows: the reclaim
IS the admission signal.

Pure module: verdict math only. IO + journaling live in the executor.
"""

from __future__ import annotations

from typing import Any, Optional

DEFAULT_TAU_INVAL_S = 1200.0   # hold ≤ this = "quick invalidation"
DEFAULT_KAPPA = 0.30           # fraction of birth width behind the entry
DEFAULT_RISK_FRAC = 0.50       # re-entry risk = frac × parent birth risk
DEFAULT_TTL_S = 7200.0         # reclaim watch lifetime

_CLOSED = ("closed", "closed_external")
_SIDES = ("buy", "sell", "long", "short")


def _f(v: Any) -> Optional[float]:
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def _norm_side(side: Any) -> Optional[str]:
    s = str(side or "").lower()
    if s in ("buy", "long"):
        return "buy"
    if s in ("sell", "short"):
        return "sell"
    return None


def arm_verdict(bracket: dict, *, now: float,
                tau_inval_s: float = DEFAULT_TAU_INVAL_S
                ) -> Optional[dict]:
    """Is this registry row a qualifying quick-invalidation LOSS close?

    Class IN: closed with realized loss AND hold ≤ τ AND parseable birth
    geometry (entry_ref, birth stop, side) with positive width AND
    positive birth risk. The exit reason is unobservable at absence-based
    close detection — hold-time + loss IS the classifier (a BE scratch is
    ~0 pnl; a time-stop loss outlives τ).

    Returns the watcher payload or None (class OUT). Fail-closed: any
    unparsable field abstains.
    """
    if not isinstance(bracket, dict):
        return None
    if str(bracket.get("status") or "") not in _CLOSED:
        return None
    side = _norm_side(bracket.get("side"))
    if side is None:
        return None
    entry = _f(bracket.get("entry_ref"))
    stop = _f(bracket.get("stop_price"))       # BIRTH stop — never mutated
    risk = _f(bracket.get("risk_usd"))
    opened = _f(bracket.get("opened_ts"))
    closed = _f(bracket.get("closed_ts"))
    pnl = _f(bracket.get("realized_pnl_final"))
    if None in (entry, stop, risk, opened, closed, pnl):
        return None
    hold_s = closed - opened
    if hold_s <= 0 or hold_s > float(tau_inval_s):
        return None
    if pnl >= 0:
        return None
    w = (entry - stop) if side == "buy" else (stop - entry)
    if w <= 0:
        return None
    if risk <= 0:
        return None
    asset = bracket.get("asset")
    if not asset:
        return None
    return {"asset": asset, "side": side, "entry_ref": entry,
            "birth_stop": stop, "w": w, "parent_risk_usd": risk,
            "hold_s": round(hold_s, 1), "parent_pnl": pnl}


def reclaim_verdict(side: Any, mark: Any, entry_ref: Any) -> bool:
    """The sweep is complete: mark has RECLAIMED the birth entry.
    buy: mark ≥ entry_ref; sell mirrored. Unknown mark → False."""
    s = _norm_side(side)
    m, e = _f(mark), _f(entry_ref)
    if s is None or m is None or e is None:
        return False
    return m >= e if s == "buy" else m <= e


def reentry_level(side: Any, entry_ref: Any, birth_stop: Any, *,
                  kappa: float = DEFAULT_KAPPA) -> Optional[float]:
    """The resting-limit level κ of the birth width BEHIND the birth
    entry (buy: below; sell: above). None on degenerate geometry."""
    s = _norm_side(side)
    e, st = _f(entry_ref), _f(birth_stop)
    if s is None or e is None or st is None:
        return None
    w = (e - st) if s == "buy" else (st - e)
    if w <= 0:
        return None
    k = float(kappa)
    return (e - k * w) if s == "buy" else (e + k * w)


def reentry_risk(parent_risk_usd: Any, *,
                 risk_frac: float = DEFAULT_RISK_FRAC) -> Optional[float]:
    r = _f(parent_risk_usd)
    if r is None or r <= 0:
        return None
    return r * float(risk_frac)


def watcher_expired(watcher: dict, now: float, *,
                    ttl_s: float = DEFAULT_TTL_S) -> bool:
    armed = _f(watcher.get("armed_ts")) if isinstance(watcher, dict) else None
    if armed is None:
        return True
    return (float(now) - armed) > float(ttl_s)
