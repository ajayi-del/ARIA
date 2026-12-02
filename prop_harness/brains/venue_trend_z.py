"""Venue-mark windowed trend z — MFP abort sense (2026-11-30).

HL cascade score is dark on MFP (hl_marks None; n_scored=0). Army design
reuses cascade z arithmetic WITHOUT the OI gate — trend, not forced unwind.

Pure functions over mark history ``list[(ts, mark)]`` newest-last.
Kill / actuation at call site (PROP_VENUE_TREND_Z / PROP_VENUE_TREND_ABORT).

E2 lifecycle (2026-12-01 consciousness): QUIET→TRIGGER→EXPANSION→COMMITTED
→EXHAUSTION→AFTERMATH. Kill PROP_VENUE_TREND_LIFECYCLE=0 → raw hot threshold.
"""

from __future__ import annotations

from statistics import mean, pstdev
from typing import Any

from prop_harness.brains.hl_cascade import (
    DEFAULT_SIGMA_FLOOR,
    DEFAULT_WINDOW_N,
    DEFAULT_Z_MIN,
    DEFAULT_Z_REF,
    opposing_side,
    windowed_moves,
)

DEFAULT_ABORT_SCORE = 0.75

PHASE_QUIET = "QUIET"
PHASE_TRIGGER = "TRIGGER"
PHASE_EXPANSION = "EXPANSION"
PHASE_COMMITTED = "COMMITTED"
PHASE_EXHAUSTION = "EXHAUSTION"
PHASE_AFTERMATH = "AFTERMATH"

ABORT_PHASES = frozenset({PHASE_EXPANSION, PHASE_COMMITTED})
# Case A OPTIMIZE: 2 consecutive hot ticks → EXPANSION. Tick-1 = TRIGGER
# shadow only (stops first-tick massacre). Tick-2+ keeps honest aborts.
DEFAULT_EXPANSION_TICKS = 2
# Refractory after fear-act / cool — long enough to break serial megacap
# short re-entry (Case A bleed) without forever muting the sleeve.
DEFAULT_AFTERMATH_S = 600.0
DEFAULT_EXHAUSTION_DZ = 0.35
# Family×dir cooloff after COMMITTED abort (cross-asset serial shorts).
DEFAULT_FAMILY_REFRACTORY_S = 600.0


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:
        return None
    return v


def trend_z(mark_hist: list[tuple[float, float]] | None, *,
            window_n: int = DEFAULT_WINDOW_N,
            z_min: float = DEFAULT_Z_MIN,
            z_ref: float = DEFAULT_Z_REF,
            sigma_floor: float = DEFAULT_SIGMA_FLOOR,
            ) -> dict[str, Any] | None:
    """Trend row (no OI). None when history too thin — fail-OPEN."""
    w = max(1, int(window_n))
    moves = windowed_moves(mark_hist or [], w)
    if len(moves) < w + 1:
        return None
    cur = moves[-1]
    sample = moves[-(w + 1):-1]
    sd = max(pstdev(sample), float(sigma_floor))
    z = (cur - mean(sample)) / sd
    direction = -1 if cur < 0 else 1
    hot = abs(z) >= float(z_min)
    score = min(1.0, abs(z) / max(float(z_ref), 1e-9)) if hot else 0.0
    return {
        "score": round(score, 4),
        "active": hot,
        "dir": direction,
        "z": round(z, 3),
        "move": round(cur, 6),
        "n": len(moves),
        "hot": hot,
    }


def abort_check(row: dict | None, position_side: Any,
                threshold: float = DEFAULT_ABORT_SCORE) -> dict[str, Any] | None:
    """Would-abort when hot trend opposes the open leg (same geometry as HL3)."""
    if not isinstance(row, dict) or not row.get("active"):
        return None
    if (_f(row.get("score")) or 0.0) < float(threshold):
        return None
    d = _f(row.get("dir"))
    side = str(position_side or "").lower()
    longish = side in ("buy", "long")
    shortish = side in ("sell", "short")
    if not (longish or shortish):
        return None
    if (longish and d != -1) or (shortish and d != 1):
        return None
    return {"score": row["score"], "dir": row["dir"], "z": row["z"],
            "move": row.get("move"), "threshold": float(threshold),
            "reason": "venue_trend_abort"}


def veto_check(row: dict | None, side: Any,
               threshold: float = DEFAULT_ABORT_SCORE) -> dict[str, Any] | None:
    """Admission veto register when hot trend opposes candidate side."""
    if not isinstance(row, dict) or not row.get("active"):
        return None
    if (_f(row.get("score")) or 0.0) < float(threshold):
        return None
    opp = opposing_side(row.get("dir"))
    if opp is None or side != opp:
        return None
    return {"score": row["score"], "dir": row["dir"], "z": row["z"],
            "threshold": float(threshold), "reason": "venue_trend_veto"}


def lifecycle_step(
        prev: dict | None,
        row: dict | None,
        now: float,
        *,
        expansion_ticks: int = DEFAULT_EXPANSION_TICKS,
        aftermath_s: float = DEFAULT_AFTERMATH_S,
        exhaustion_dz_frac: float = DEFAULT_EXHAUSTION_DZ,
        committed: bool = False,
) -> dict[str, Any]:
    """Advance per-asset affect phase. Fail-OPEN → QUIET when row dark.

    TRIGGER = first hot tick (shadow only). EXPANSION = sustained hot.
    COMMITTED latches after an abort/veto act. EXHAUSTION when |z| still
    hot but falling. AFTERMATH after cool under z_min for aftermath_s.
    """
    st: dict[str, Any] = dict(prev) if isinstance(prev, dict) else {}
    phase = str(st.get("phase") or PHASE_QUIET)
    hot_ticks = int(st.get("hot_ticks") or 0)
    last_abs_z = _f(st.get("last_abs_z")) or 0.0
    phase_ts = _f(st.get("phase_ts")) or float(now)
    direction = st.get("dir")

    hot = bool(isinstance(row, dict) and row.get("hot"))
    z = _f(row.get("z")) if isinstance(row, dict) else None
    score = _f(row.get("score")) if isinstance(row, dict) else None
    d = row.get("dir") if isinstance(row, dict) else None
    abs_z = abs(z) if z is not None else 0.0

    # Fear enacted → numbness immediately (Case A: don't wait for Δz fall
    # while serial megacap shorts keep re-firing into the same hot tape).
    if committed:
        phase = PHASE_EXHAUSTION
        phase_ts = float(now)
        direction = d if d is not None else direction
        hot_ticks = 0
        return {
            "phase": phase,
            "dir": direction,
            "z": z,
            "score": score,
            "hot": hot,
            "hot_ticks": hot_ticks,
            "last_abs_z": abs_z,
            "phase_ts": phase_ts,
            "ts": float(now),
            "committed": True,
        }

    if not hot:
        if phase in (PHASE_TRIGGER, PHASE_EXPANSION, PHASE_COMMITTED,
                     PHASE_EXHAUSTION):
            phase = PHASE_AFTERMATH
            phase_ts = float(now)
            hot_ticks = 0
        elif phase == PHASE_AFTERMATH:
            if (float(now) - phase_ts) >= float(aftermath_s):
                phase = PHASE_QUIET
                phase_ts = float(now)
                direction = None
        else:
            phase = PHASE_QUIET
            hot_ticks = 0
    else:
        # Hot path.
        if phase in (PHASE_QUIET, PHASE_AFTERMATH):
            phase = PHASE_TRIGGER
            phase_ts = float(now)
            hot_ticks = 1
            direction = d
        elif phase == PHASE_TRIGGER:
            hot_ticks += 1
            direction = d if d is not None else direction
            if hot_ticks >= max(1, int(expansion_ticks)):
                phase = PHASE_EXPANSION
                phase_ts = float(now)
        elif phase == PHASE_EXPANSION:
            hot_ticks += 1
            direction = d if d is not None else direction
            # Falling arousal → exhaustion (numbness).
            if last_abs_z > 0 and abs_z < last_abs_z * (
                    1.0 - float(exhaustion_dz_frac)):
                phase = PHASE_EXHAUSTION
                phase_ts = float(now)
        elif phase == PHASE_COMMITTED:
            direction = d if d is not None else direction
            if last_abs_z > 0 and abs_z < last_abs_z * (
                    1.0 - float(exhaustion_dz_frac)):
                phase = PHASE_EXHAUSTION
                phase_ts = float(now)
        elif phase == PHASE_EXHAUSTION:
            direction = d if d is not None else direction

    return {
        "phase": phase,
        "dir": direction,
        "z": z,
        "score": score,
        "hot": hot,
        "hot_ticks": hot_ticks,
        "last_abs_z": abs_z,
        "phase_ts": phase_ts,
        "ts": float(now),
    }


def abort_armed(phase_state: dict | None, lifecycle_enabled: bool) -> bool:
    """True when lifecycle allows real abort (or lifecycle off)."""
    if not lifecycle_enabled:
        return True
    if not isinstance(phase_state, dict):
        return False
    return str(phase_state.get("phase") or "") in ABORT_PHASES


def exhaustion_reentry_block(
        phase_state: dict | None,
        side: Any,
) -> dict[str, Any] | None:
    """Block same-dir re-entry during EXHAUSTION/AFTERMATH/COMMITTED.

    Tape emotion refractory — NOT book retreat (coh_retreat / family_flip).
    """
    if not isinstance(phase_state, dict):
        return None
    phase = str(phase_state.get("phase") or "")
    if phase not in (PHASE_EXHAUSTION, PHASE_AFTERMATH, PHASE_COMMITTED):
        return None
    d = _f(phase_state.get("dir"))
    sd = str(side or "").lower()
    # dir=+1 up-move (hurts shorts) → block re-short. dir=-1 → block re-long.
    if d == 1 and sd in ("sell", "short"):
        return {"phase": phase, "dir": d, "reason": "trend_exhaustion_block"}
    if d == -1 and sd in ("buy", "long"):
        return {"phase": phase, "dir": d, "reason": "trend_exhaustion_block"}
    return None


def family_refractory_key(family: Any, direction: Any) -> str | None:
    fam = str(family or "").strip()
    d = _f(direction)
    if not fam or d is None:
        return None
    return f"{fam}|{int(d)}"


def family_refractory_arm(
        cooloffs: dict[str, float] | None,
        family: Any,
        direction: Any,
        now: float,
        *,
        ttl_s: float = DEFAULT_FAMILY_REFRACTORY_S,
) -> dict[str, float]:
    """Arm family×dir cooloff after a COMMITTED abort (cross-asset serial)."""
    out = dict(cooloffs) if isinstance(cooloffs, dict) else {}
    key = family_refractory_key(family, direction)
    if key is None:
        return out
    out[key] = float(now) + max(0.0, float(ttl_s))
    return out


def family_refractory_block(
        cooloffs: dict[str, float] | None,
        family: Any,
        side: Any,
        now: float,
) -> dict[str, Any] | None:
    """Refuse candidate when family×opposing-dir cooloff still live."""
    if not isinstance(cooloffs, dict) or not cooloffs:
        return None
    fam = str(family or "").strip()
    sd = str(side or "").lower()
    if not fam:
        return None
    # Shorts hurt by up-move (dir=+1); longs by down-move (dir=-1).
    want_dir = 1 if sd in ("sell", "short") else (
        -1 if sd in ("buy", "long") else None)
    if want_dir is None:
        return None
    key = family_refractory_key(fam, want_dir)
    if key is None:
        return None
    until = _f(cooloffs.get(key))
    if until is None or float(now) >= until:
        return None
    return {
        "family": fam,
        "dir": want_dir,
        "until": until,
        "remaining_s": until - float(now),
        "reason": "trend_family_refractory",
    }


def dump_persist(mark_hist: dict[str, list],
                 phases: dict[str, dict],
                 family_cooloffs: dict[str, float] | None = None,
                 *, now: float | None = None) -> dict[str, Any]:
    """Serialize hist+phases+family cooloffs → venue_trend_state.json."""
    hist_out: dict[str, list] = {}
    for asset, pts in (mark_hist or {}).items():
        if not pts:
            continue
        tail = list(pts)[-64:]
        hist_out[str(asset)] = [[float(t), float(m)] for t, m in tail]
    cool = {}
    for k, until in (family_cooloffs or {}).items():
        u = _f(until)
        if u is not None and u > 0:
            cool[str(k)] = u
    return {
        "ts": float(now) if now is not None else 0.0,
        "hist": hist_out,
        "phases": {k: dict(v) for k, v in (phases or {}).items()
                   if isinstance(v, dict)},
        "family_cooloffs": cool,
    }


def load_persist(
        blob: dict | None,
) -> tuple[dict[str, list], dict[str, dict], dict[str, float]]:
    """Restore mark hist + phases + family cooloffs. Fail-OPEN empty."""
    hist: dict[str, list] = {}
    phases: dict[str, dict] = {}
    cooloffs: dict[str, float] = {}
    if not isinstance(blob, dict):
        return hist, phases, cooloffs
    raw_h = blob.get("hist") or {}
    if isinstance(raw_h, dict):
        for asset, pts in raw_h.items():
            if not isinstance(pts, list):
                continue
            cleaned = []
            for p in pts:
                try:
                    cleaned.append((float(p[0]), float(p[1])))
                except (TypeError, ValueError, IndexError):
                    continue
            if cleaned:
                hist[str(asset)] = cleaned
    raw_p = blob.get("phases") or {}
    if isinstance(raw_p, dict):
        for asset, st in raw_p.items():
            if isinstance(st, dict) and st.get("phase"):
                phases[str(asset)] = dict(st)
    raw_c = blob.get("family_cooloffs") or {}
    if isinstance(raw_c, dict):
        for k, until in raw_c.items():
            u = _f(until)
            if u is not None:
                cooloffs[str(k)] = u
    return hist, phases, cooloffs
