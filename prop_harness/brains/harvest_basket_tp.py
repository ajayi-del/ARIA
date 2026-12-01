"""Cluster basket TP — harvest correlated same-side winners on giveback.

When ≥2 same-family same-side legs share a basket peak ≥ min_peak_r and
the basket mark plane retraces to ≤ giveback_frac × peak, close ALL legs
in the cluster. Singleton books never fire. Pure verdict; IO + act_backoff
live in the executor seams (basket_close_allowed / note_*).

Kill: PROP_HARVEST_BASKET_TP=0 at call site → legacy.
"""

from __future__ import annotations

from typing import Any

from prop_harness.families import family_of

HARVEST_BASKET_TP = "harvest_basket_tp"

DEFAULT_GIVEBACK_FRAC = 0.65
DEFAULT_MIN_PEAK_R = 1.0
DEFAULT_MIN_LEGS = 2


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:
        return None
    return v


def _side(s: Any) -> str | None:
    s = str(s or "").lower()
    if s in ("buy", "long"):
        return "buy"
    if s in ("sell", "short"):
        return "sell"
    return None


def basket_key(asset: Any, side: Any) -> str | None:
    a = str(asset or "").strip()
    sd = _side(side)
    if not a or sd is None:
        return None
    return f"{family_of(a)}|{sd}"


def cluster_legs(open_brackets: list | None, key: str) -> list[dict]:
    out: list[dict] = []
    for b in open_brackets or []:
        if b.get("status") and b.get("status") != "open":
            continue
        k = basket_key(b.get("asset"), b.get("side"))
        if k == key:
            out.append(b)
    return out


def basket_upnl_r(legs: list[dict]) -> float | None:
    """Σ last_upnl / Σ residual risk — None when either side dark."""
    upnl = 0.0
    risk = 0.0
    saw_upnl = False
    for b in legs:
        u = _f(b.get("last_upnl"))
        if u is None:
            # Fall back to mfe-scaled residual when last_upnl dark —
            # never invent a giveback from nothing; skip that leg.
            continue
        saw_upnl = True
        upnl += u
        r = _f(b.get("risk_usd")) or 0.0
        released = _f(b.get("risk_released")) or 0.0
        rem = max(0.0, r - released)
        if rem <= 0:
            rem = r
        risk += max(0.0, rem)
    if not saw_upnl or risk <= 0:
        return None
    return upnl / risk


def ratchet_basket_peak(state: dict, key: str, upnl_r: float) -> float:
    """Raise-only peak R for a basket key inside a mutable state dict."""
    peaks = state.setdefault("peaks", {})
    prev = _f(peaks.get(key)) or 0.0
    if upnl_r > prev:
        peaks[key] = float(upnl_r)
        return float(upnl_r)
    return prev


def harvest_basket_verdict(
        enabled: bool,
        open_brackets: list | None,
        *,
        state: dict | None = None,
        giveback_frac: float = DEFAULT_GIVEBACK_FRAC,
        min_peak_r: float = DEFAULT_MIN_PEAK_R,
        min_legs: int = DEFAULT_MIN_LEGS,
) -> list[dict]:
    """Return one verdict per basket that should harvest now.

    Each verdict: {event, basket_key, family, side, n_legs, peak_r,
    upnl_r, giveback_frac, semantic_ids, assets}. Empty list = no fire.
    Singleton (n_legs < min_legs) never fires.
    """
    if not enabled:
        return []
    st = state if isinstance(state, dict) else {}
    # Group open legs by basket key.
    groups: dict[str, list[dict]] = {}
    for b in open_brackets or []:
        if b.get("status") and b.get("status") != "open":
            continue
        k = basket_key(b.get("asset"), b.get("side"))
        if k is None:
            continue
        groups.setdefault(k, []).append(b)

    out: list[dict] = []
    for key, legs in groups.items():
        if len(legs) < int(min_legs):
            continue
        upnl_r = basket_upnl_r(legs)
        if upnl_r is None:
            continue
        peak = ratchet_basket_peak(st, key, float(upnl_r))
        if peak + 1e-12 < float(min_peak_r):
            continue
        threshold = float(giveback_frac) * float(peak)
        if float(upnl_r) > threshold + 1e-12:
            continue  # still above giveback rail
        fam, _, side = key.partition("|")
        out.append({
            "event": HARVEST_BASKET_TP,
            "basket_key": key,
            "family": fam,
            "side": side,
            "n_legs": len(legs),
            "peak_r": float(peak),
            "upnl_r": float(upnl_r),
            "giveback_frac": float(giveback_frac),
            "threshold_r": float(threshold),
            "semantic_ids": [b.get("semantic_id") for b in legs],
            "assets": [b.get("asset") for b in legs],
        })
    return out
