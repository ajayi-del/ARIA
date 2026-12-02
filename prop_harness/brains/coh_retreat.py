"""Floor-coh underwater retreat — management cybernetics (2026-11-30).

Coherence was admission/sizing only; park @ 3.5 rode birth stops to −1R
(SPCX/NBIS/TSLA class). When a floor-coh / park/archer leg never proved
and MAE is deep, market-close — do not wait for the 4h time-stop.

Policy:
  enabled
  AND (formation_unit ∈ {park, archer} OR coherence_at_entry ≤ coh_max)
  AND mae_trough_r ≤ mae_deep_r
  AND mfe_peak_r < mfe_weak_max
  AND age ≥ age_min_s
  → harvest THIS leg

Kill: PROP_COH_RETREAT=0 at call site. Pure verdict; fail-OPEN on dark.
"""

from __future__ import annotations

from typing import Any

COH_RETREAT = "coh_retreat"

DEFAULT_COH_MAX = 3.60          # culture floor band (3.5) + epsilon
DEFAULT_MAE_DEEP_R = -0.40
DEFAULT_MFE_WEAK_MAX = 0.25     # never-proved / sub time-stop floor
DEFAULT_AGE_MIN_S = 600.0
FLOOR_UNITS = frozenset({"park", "archer"})


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:
        return None
    return v


def coh_retreat_verdict(
        enabled: bool,
        bracket: dict | None,
        *,
        now: float | None = None,
        coh_max: float = DEFAULT_COH_MAX,
        mae_deep_r: float = DEFAULT_MAE_DEEP_R,
        mfe_weak_max: float = DEFAULT_MFE_WEAK_MAX,
        age_min_s: float = DEFAULT_AGE_MIN_S,
        live_r: Any = None,
        blind_spot_mfe_max: float | None = None,
) -> dict[str, Any] | None:
    """Return harvest detail or None (keep). Fail-OPEN on missing evidence."""
    if not enabled or not isinstance(bracket, dict):
        return None
    if bracket.get("status") and bracket.get("status") != "open":
        return None
    import time as _time
    ts = _f(now)
    if ts is None:
        ts = _time.time()
    opened = _f(bracket.get("opened_ts"))
    if opened is None or opened <= 0:
        return None
    age = ts - opened
    if age < float(age_min_s):
        return None
    mae = _f(bracket.get("mae_trough_r"))
    if mae is None or mae > float(mae_deep_r):
        return None
    mfe = _f(bracket.get("mfe_peak_r"))
    if mfe is None:
        return None
    lr = _f(live_r)
    blind_max = _f(blind_spot_mfe_max)
    in_blind_giveback = (
        blind_max is not None
        and float(mfe_weak_max) <= mfe < float(blind_max)
        and lr is not None
        and lr <= float(mae_deep_r)
    )
    if mfe >= float(mfe_weak_max) and not in_blind_giveback:
        return None
    unit = str(bracket.get("formation_unit") or "").strip().lower()
    coh = _f(bracket.get("coherence_at_entry"))
    if coh is None:
        coh = _f(bracket.get("coherence"))
    floor_unit = unit in FLOOR_UNITS
    floor_coh = coh is not None and coh <= float(coh_max)
    if not floor_unit and not floor_coh:
        return None
    return {
        "asset": bracket.get("asset"),
        "side": bracket.get("side"),
        "age_s": age,
        "mae_trough_r": mae,
        "mfe_peak_r": mfe,
        "live_r": lr,
        "coherence_at_entry": coh,
        "formation_unit": unit or None,
        "reason": ("coh_retreat_blind_spot_giveback" if in_blind_giveback
                   else "coh_retreat_floor_mae"),
    }
