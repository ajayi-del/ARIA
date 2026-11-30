"""Weak-Mid scratch (prop harness, 2026-11-20, Governor ship order: LIVE).

The dead zone: 0.25R ≤ mfe_peak < 0.5R at hour+ age — too hot for the
time-stop reaper, too cold for BE/trail/live_peak (Mid never proved).
CBRS archetype: 4.5h old, mfe 0.447R, mae −0.94R, uPnL oscillating
around entry, slot + $20 risk resting while both-direction signals
regenerate around the same pivot (range-confirmed).

Sweeney read: the birth stop sits inside the noise cone; the trade is a
one-legged straddle — full risk, zero drift, slot occupied. The bleed is
opportunity cost + fee drag, not the uPnL. The scratch vote converts the
stall into a ~breakeven exit on the next pivot retest and frees the
slot for a fresh, better-timed entry.

Doctrine:
  ALL legs must hold — age, never-proved (mfe < cap), never-threatened
  (mae > −bound), at-entry (|upnl_r| ≤ band), retest evidence
  (rebound_count ≥ min). Tighten-only via the arbiter hard guard;
  fail-OPEN (None) on any missing/NaN input.
  Stage name stays OUT of early_tighten_gate's BE/HARVEST sets: the gate
  protects young trades from premature raises on noise peaks; this
  verdict fires only on AGED stalls (age ≥ 3600s ≫ gate's 300s).
  Kill PROP_WEAK_MID=0 at the call site.
"""

from __future__ import annotations

from typing import Any

DEFAULT_AGE_S = 3600.0          # 1h — stall, not noise
DEFAULT_BAND_R = 0.3            # |uPnL| at entry = ranging around pivot
DEFAULT_MAE_BOUND_R = 1.0       # never threatened the birth stop
DEFAULT_MFE_CAP_R = 0.5         # below the BE arm — Mid never proved
DEFAULT_REBOUND_MIN = 1         # at least one defended-level retest
DEFAULT_SCRATCH_EPS = 0.0005    # 0.05% past entry, adverse side

STAGE = "weak_mid_scratch"


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def weak_mid_scratch_verdict(
        *, side: Any, entry_ref: Any, birth_stop: Any, mark: Any,
        age_s: Any, mfe_peak_r: Any, mae_trough_r: Any,
        rebound_count: Any,
        age_min: float = DEFAULT_AGE_S,
        band_r: float = DEFAULT_BAND_R,
        mae_bound_r: float = DEFAULT_MAE_BOUND_R,
        mfe_cap_r: float = DEFAULT_MFE_CAP_R,
        rebound_min: int = DEFAULT_REBOUND_MIN,
        scratch_eps: float = DEFAULT_SCRATCH_EPS,
        ) -> dict[str, Any] | None:
    """Scratch-floor vote for an aged, never-proved, range-bound stall.

    Returns {"stage", "target", evidence...} or None. The target is the
    entry nudged to the ADVERSE side by scratch_eps (sell → just above
    entry, buy → just below): the next pivot retest scratches the trade
    at ~breakeven.
    """
    side_s = str(side or "").lower()
    if side_s not in ("buy", "sell"):
        return None
    entry = _f(entry_ref)
    stop0 = _f(birth_stop)
    px = _f(mark)
    age = _f(age_s)
    mfe = _f(mfe_peak_r)
    mae = _f(mae_trough_r)
    reb = _f(rebound_count)
    if None in (entry, stop0, px, age) or entry <= 0 or px <= 0:
        return None
    stop_dist = abs(entry - stop0)
    if stop_dist <= 0:
        return None
    if age < float(age_min):
        return None
    # Never proved Mid (missing mfe = unproven — counts as below cap).
    if mfe is not None and mfe >= float(mfe_cap_r):
        return None
    # Never threatened: a deep MAE means the stop was earned, not noise.
    if mae is None or mae <= -abs(float(mae_bound_r)):
        return None
    upnl_r = ((px - entry) if side_s == "buy" else (entry - px)) / stop_dist
    if abs(upnl_r) > float(band_r):
        return None
    if reb is None or reb < int(rebound_min):
        return None
    eps = max(0.0, float(scratch_eps))
    target = entry * (1.0 + eps) if side_s == "sell" else entry * (1.0 - eps)
    return {"stage": STAGE, "target": round(target, 10),
            "age_s": round(age, 1), "upnl_r": round(upnl_r, 4),
            "mfe_peak_r": mfe, "mae_trough_r": mae,
            "rebound_count": int(reb)}
