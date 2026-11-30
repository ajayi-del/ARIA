"""Venue-mark windowed trend z — MFP abort sense (2026-11-30).

HL cascade score is dark on MFP (hl_marks None; n_scored=0). Army design
reuses cascade z arithmetic WITHOUT the OI gate — trend, not forced unwind.

Pure functions over mark history ``list[(ts, mark)]`` newest-last.
Kill / actuation at call site (PROP_VENUE_TREND_Z / PROP_VENUE_TREND_ABORT).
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
