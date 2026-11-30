"""Time-stop (E3-W3, 2026-11-19): dead-position reaper.

A bracket older than giveup_s that never reached mfe_floor_r is a dead
hold: it squats a concurrent slot and rides its birth stop indefinitely
(TRX 2026-11-18/19: 7h50m at mfe_peak_r=0.099R). The verdict names those
for market close. Winners (mfe ≥ floor) and young brackets are exempt.
Pure function, zero I/O; malformed rows fail OPEN (keep the position).

Kill switch PROP_TIME_STOP_ENABLED=0 at the call site → legacy (no
time-stop exists at all).
"""

from __future__ import annotations

from typing import Any

DEFAULT_MIN_HOLD_S = 1800.0    # never reap a bracket younger than this
DEFAULT_GIVEUP_S = 14400.0     # 4h: after this, dead brackets are reaped
DEFAULT_MFE_FLOOR_R = 0.25     # below this peak the trade never worked
# Park/archer 0.25–0.35R was a 16h hall pass (SPCX sell 2026-11-30).
# Higher floor for floor units so soft Mid scrapes still reap at giveup.
DEFAULT_PARK_MFE_FLOOR_R = 0.50
PARK_UNITS = frozenset({"park", "archer"})


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def effective_mfe_floor(
        bracket: dict | None,
        mfe_floor_r: float = DEFAULT_MFE_FLOOR_R,
        park_mfe_floor_r: float = DEFAULT_PARK_MFE_FLOOR_R,
        park_units: frozenset | set | None = None,
) -> float:
    """Park/archer use the stricter floor; others the base floor."""
    units = park_units if park_units is not None else PARK_UNITS
    base = float(mfe_floor_r)
    park = float(park_mfe_floor_r) if park_mfe_floor_r is not None else base
    if not isinstance(bracket, dict):
        return base
    unit = str(bracket.get("formation_unit") or "").strip().lower()
    if unit in set(units):
        return max(base, park)
    return base


def time_stop_verdict(bracket: dict | None,
                      now: float | None = None,
                      min_hold_s: float = DEFAULT_MIN_HOLD_S,
                      giveup_s: float = DEFAULT_GIVEUP_S,
                      mfe_floor_r: float = DEFAULT_MFE_FLOOR_R,
                      park_mfe_floor_r: float = DEFAULT_PARK_MFE_FLOOR_R,
                      ) -> dict[str, Any] | None:
    """The reap row when the bracket is a dead hold, else None (keep).

    Fail-OPEN directions: missing opened_ts → None (cannot age it);
    missing mfe_peak_r → None (cannot prove it never worked); age below
    giveup → None; mfe at/above floor → None (winner or working)."""
    if not isinstance(bracket, dict):
        return None
    if bracket.get("status") != "open":
        return None
    import time as _time
    ts = _f(now)
    if ts is None:
        ts = _time.time()
    opened = _f(bracket.get("opened_ts"))
    if opened is None or opened <= 0:
        return None
    age = ts - opened
    if age < float(min_hold_s) or age < float(giveup_s):
        return None
    mfe = _f(bracket.get("mfe_peak_r"))
    if mfe is None:
        return None
    floor = effective_mfe_floor(bracket, mfe_floor_r, park_mfe_floor_r)
    if mfe >= floor:
        return None
    return {"asset": bracket.get("asset"), "side": bracket.get("side"),
            "age_s": age, "mfe_peak_r": mfe, "mfe_floor_r": floor,
            "formation_unit": bracket.get("formation_unit"),
            "reason": "time_stop_dead_hold"}
