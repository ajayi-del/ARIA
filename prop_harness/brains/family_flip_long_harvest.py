"""Cross-family rotation: harvest/trail lagging LONG when rotation shorts arm.

Wound (2026-12-01): TSLA long giveback walks to birth stop while MU/NBIS/META
shorts monetize the tape. MBA / family_opposite / cluster_weak are
same-family only — this brain is the cross-family management seam.

Policy (docs/opposite-harvest-reload-wiring.md §0 + §0.D / Governor GO):
  enabled AND side=buy AND age≥age_min_s AND ≥min_opp shorts (default 2)
  AND (
      giveback: mfe≥mfe_trail_min AND (mfe−live_r)≥giveback_min_r → CLOSE
   OR mae≤mae_fire AND mfe≥mfe_mae_min → CLOSE
   OR mfe≥mfe_trail_min without giveback → TRAIL lock_frac×peak R
  )
  NEVER close on raw mfe≥X alone (no one-shot / panic flatten).

Kill: PROP_FAMILY_FLIP_LONG_HARVEST=0.
Trail sub-kill: PROP_FAMILY_FLIP_LONG_TRAIL=0.
Alias kill: PROP_MFP_CLOSE_LONG_FAMILY_FLIP=0 (same harvest enable).
Pure verdict; fail-OPEN on dark evidence.
"""

from __future__ import annotations

import time as _time
from typing import Any

from prop_harness.families import family_of

FAMILY_FLIP_LONG = "family_flip_long"
ACTION_CLOSE = "close"
ACTION_TRAIL = "trail"

# Shorts that signal equity rotation away from a lagging long (TSLA/auto etc.).
ROTATION_SHORT_FAMILIES = frozenset({
    "equity_megacap",
    "equity_semis",
    "equity_ai",
    "equity_fintech",
})

# §0.D battle-calibrated defaults (Battle A close / Battle B trail).
DEFAULT_MFE_TRAIL_MIN = 0.20          # X — trail arm / giveback floor
DEFAULT_MFE_CLOSE_MIN = 0.20          # retained for journal/compat (= trail min)
DEFAULT_MAE_FIRE = -0.25              # Z
DEFAULT_MFE_MAE_MIN = 0.10
DEFAULT_MIN_OPP_SHORTS = 2            # A2 multi-leg confirm
DEFAULT_GIVEBACK_MIN_R = 0.15         # Y
DEFAULT_AGE_MIN_S = 300.0
DEFAULT_LOCK_FRAC = 0.50              # Battle B trail lock


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:
        return None
    return v


def _norm_side(side: Any) -> str:
    s = str(side or "").strip().lower()
    if s in ("buy", "long"):
        return "buy"
    if s in ("sell", "short"):
        return "sell"
    return s


def count_rotation_shorts(open_brackets: list[dict] | None) -> tuple[int, list[str]]:
    """Count open shorts in rotation families. Returns (n, asset list)."""
    assets: list[str] = []
    if not isinstance(open_brackets, list):
        return 0, assets
    for b in open_brackets:
        if not isinstance(b, dict):
            continue
        if b.get("status") and b.get("status") != "open":
            continue
        if _norm_side(b.get("side")) != "sell":
            continue
        asset = str(b.get("asset") or "")
        if not asset:
            continue
        fam = family_of(asset)
        if fam in ROTATION_SHORT_FAMILIES:
            assets.append(asset)
    return len(assets), assets


def trail_lock_trigger(
        side: Any,
        entry: Any,
        birth_stop: Any,
        mfe_peak_r: Any,
        lock_frac: float = DEFAULT_LOCK_FRAC,
) -> float | None:
    """Stop that locks ``lock_frac * mfe`` R of peak (profit side of entry).

    1R = |entry − birth_stop|. Fail-OPEN (None) on dark/degenerate geometry.
    """
    entry_f = _f(entry)
    stop_f = _f(birth_stop)
    mfe = _f(mfe_peak_r)
    if entry_f is None or stop_f is None or mfe is None or mfe <= 0:
        return None
    r_dist = abs(entry_f - stop_f)
    if r_dist <= 0:
        return None
    try:
        frac = float(lock_frac)
    except (TypeError, ValueError):
        frac = DEFAULT_LOCK_FRAC
    if frac <= 0:
        return None
    lock_r = frac * mfe
    ns = _norm_side(side)
    if ns == "buy":
        return entry_f + lock_r * r_dist
    if ns == "sell":
        return entry_f - lock_r * r_dist
    return None


def family_flip_long_verdict(
        enabled: bool,
        bracket: dict | None,
        open_brackets: list[dict] | None,
        *,
        mfe_close_min: float = DEFAULT_MFE_CLOSE_MIN,
        mae_fire: float = DEFAULT_MAE_FIRE,
        mfe_mae_min: float = DEFAULT_MFE_MAE_MIN,
        mfe_trail_min: float = DEFAULT_MFE_TRAIL_MIN,
        min_opp_shorts: int = DEFAULT_MIN_OPP_SHORTS,
        trail_enabled: bool = True,
        live_r: float | None = None,
        giveback_min_r: float = DEFAULT_GIVEBACK_MIN_R,
        age_min_s: float = DEFAULT_AGE_MIN_S,
        lock_frac: float = DEFAULT_LOCK_FRAC,
        now: float | None = None,
) -> dict[str, Any] | None:
    """Return close/trail detail or None (hold). Fail-OPEN on dark.

    CLOSE requires giveback or MAE backstop — never raw mfe alone (§0.C T2).
    TRAIL when mfe≥trail_min and giveback not yet firing (§0.C T1 / Battle B).
    """
    if not enabled or not isinstance(bracket, dict):
        return None
    if bracket.get("status") and bracket.get("status") != "open":
        return None
    if _norm_side(bracket.get("side")) != "buy":
        return None

    ts = _f(now)
    if ts is None:
        ts = _time.time()
    opened = _f(bracket.get("opened_ts"))
    if opened is None or opened <= 0:
        return None
    age = ts - opened
    if age < float(age_min_s or 0):
        return None

    mfe = _f(bracket.get("mfe_peak_r"))
    if mfe is None:
        return None
    mae = _f(bracket.get("mae_trough_r"))
    n_opp, opp_assets = count_rotation_shorts(open_brackets)
    try:
        min_opp = int(min_opp_shorts or 0)
    except (TypeError, ValueError):
        min_opp = DEFAULT_MIN_OPP_SHORTS
    if n_opp < max(1, min_opp):
        return None

    trail_min = float(mfe_trail_min)
    # Compat: close_min was the old blind close floor — now floor for trail/
    # giveback eligibility only (never sole CLOSE trigger).
    close_floor = max(float(mfe_close_min), trail_min)
    mae_gate = float(mae_fire)
    mfe_mae = float(mfe_mae_min)
    gb_min = float(giveback_min_r)

    reason = None
    action = None
    lr = _f(live_r)
    giveback = None if lr is None else (mfe - lr)

    # T2 CLOSE — giveback primary (Battle A Y) once hill proved (X).
    if (lr is not None and mfe >= trail_min
            and giveback is not None and giveback >= gb_min):
        action = ACTION_CLOSE
        reason = "family_flip_giveback_close"
    # T2 CLOSE — MAE backstop (Battle A Z).
    elif mae is not None and mae <= mae_gate and mfe >= mfe_mae:
        action = ACTION_CLOSE
        reason = "family_flip_mae_close"
    # T1 TRAIL — proved hill, no giveback yet (Battle B).
    elif trail_enabled and mfe >= close_floor:
        action = ACTION_TRAIL
        reason = "family_flip_trail_lock"

    if action is None:
        return None

    birth_stop = (
        bracket.get("birth_stop")
        or bracket.get("stop_price")
        or bracket.get("stop")
    )
    trail_trigger = None
    if action == ACTION_TRAIL:
        trail_trigger = trail_lock_trigger(
            bracket.get("side"),
            bracket.get("entry_ref") or bracket.get("entry"),
            birth_stop, mfe, lock_frac=lock_frac)

    return {
        "event": FAMILY_FLIP_LONG,
        "action": action,
        "reason": reason,
        "asset": bracket.get("asset"),
        "side": bracket.get("side"),
        "semantic_id": bracket.get("semantic_id"),
        "mfe_peak_r": mfe,
        "mae_trough_r": mae,
        "live_r": lr,
        "giveback_r": giveback,
        "age_s": age,
        "n_opp_shorts": n_opp,
        "opp_assets": list(opp_assets),
        "mfe_close_min": close_floor,
        "mfe_trail_min": trail_min,
        "giveback_min_r": gb_min,
        "lock_frac": float(lock_frac),
        "trail_trigger": trail_trigger,
        # ATS-372 rotation scoreboard fold (battle A/B thresholds).
        "rotation_scoreboard": {
            "X_mfe": trail_min,
            "Y_giveback": gb_min,
            "Z_mae": mae_gate,
            "n_opp_min": max(1, min_opp),
            "lock_frac": float(lock_frac),
            "n_opp": n_opp,
        },
    }
