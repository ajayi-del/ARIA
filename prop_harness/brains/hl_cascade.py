"""HL1 cascade sensor (2026-11-20, Governor ship order).

Cascade signature on the HL observer plane (io/hl_plane.py): a violent
windowed move (z-score vs its own trailing distribution) WHILE open
interest falls — forced unwinds consume OI; new positioning builds it.
  dir  = sign of the move (down-cascade = longs liquidated)
  score = min(1, |z|/Z_REF) x min(1, |oi_chg|/OI_REF), gated on
          |z| >= Z_MIN and oi_chg < 0  (else 0 — trend, not cascade)

HL1 = neutral telemetry ONLY: would-veto / would-abort registers for the
48h bake. HL2 (admission veto score >= 0.75 opposing side) actuates only
after the bake. HL4 real liquidation prints = Phase 2 infra.

Pure, zero I/O, fail-OPEN: thin history / bad rows → None or score 0.0,
never a fabricated cascade. Kill PROP_HL_CASCADE=0 at the call sites.
"""

from __future__ import annotations

from statistics import mean, pstdev
from typing import Any

DEFAULT_WINDOW_N = 10       # polls per move leg (~5 min at 30s cadence)
DEFAULT_Z_MIN = 2.0         # activation floor on |z|
DEFAULT_Z_REF = 4.0         # |z| saturation point
DEFAULT_OI_REF = 0.02       # 2% OI collapse saturates the OI leg
DEFAULT_SIGMA_FLOOR = 1e-4  # 0.01%/window — flat-tape div guard
DEFAULT_VETO_SCORE = 0.75   # HL2 threshold; HL1 uses it for registers


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def windowed_moves(hist: list[tuple[float, float]],
                   window_n: int = DEFAULT_WINDOW_N) -> list[float]:
    """Trailing fractional moves p[i]/p[i-w] − 1 over (ts, price) history.

    Newest last. Empty when history is thinner than one full window."""
    w = max(1, int(window_n))
    pts = [_f(p) for _, p in hist]
    pts = [p for p in pts if p is not None and p > 0]
    if len(pts) <= w:
        return []
    out = []
    for i in range(w, len(pts)):
        base = pts[i - w]
        if base and base > 0:
            out.append(pts[i] / base - 1.0)
    return out


def cascade_score(mark_hist: list[tuple[float, float]] | None,
                  oi_hist: list[tuple[float, float]] | None, *,
                  window_n: int = DEFAULT_WINDOW_N,
                  z_min: float = DEFAULT_Z_MIN,
                  z_ref: float = DEFAULT_Z_REF,
                  oi_ref: float = DEFAULT_OI_REF,
                  sigma_floor: float = DEFAULT_SIGMA_FLOOR,
                  ) -> dict[str, Any] | None:
    """One symbol's cascade row, or None when history is too thin.

    The z distribution comes from the trailing moves EXCLUDING the
    current leg (a cascade must not raise its own baseline)."""
    w = max(1, int(window_n))
    moves = windowed_moves(mark_hist or [], w)
    if len(moves) < w + 1:
        return None
    oi = [_f(v) for _, v in (oi_hist or [])]
    oi = [v for v in oi if v is not None and v > 0]
    if len(oi) < w + 1:
        return None
    cur = moves[-1]
    sample = moves[-(w + 1):-1]
    sd = max(pstdev(sample), float(sigma_floor))
    z = (cur - mean(sample)) / sd
    oi_chg = oi[-1] / oi[-1 - w] - 1.0
    direction = -1 if cur < 0 else 1
    active = abs(z) >= float(z_min) and oi_chg < 0
    score = 0.0
    if active:
        s_move = min(1.0, abs(z) / max(float(z_ref), 1e-9))
        s_oi = min(1.0, abs(oi_chg) / max(float(oi_ref), 1e-9))
        score = s_move * s_oi
    return {"score": round(score, 4), "active": active, "dir": direction,
            "z": round(z, 3), "move": round(cur, 6),
            "oi_chg": round(oi_chg, 6), "n": len(moves)}


def opposing_side(direction: Any) -> str | None:
    """The admission side a cascade opposes (falling knife = no buys)."""
    d = _f(direction)
    if d is None or d == 0:
        return None
    return "buy" if d < 0 else "sell"


def veto_check(row: dict | None, side: Any,
               threshold: float = DEFAULT_VETO_SCORE) -> dict[str, Any] | None:
    """HL2 register: the veto detail when a hot cascade opposes `side`."""
    if not isinstance(row, dict) or not row.get("active"):
        return None
    if (_f(row.get("score")) or 0.0) < float(threshold):
        return None
    opp = opposing_side(row.get("dir"))
    if opp is None or side != opp:
        return None
    return {"score": row["score"], "dir": row["dir"], "z": row["z"],
            "oi_chg": row["oi_chg"], "threshold": float(threshold)}


def abort_check(row: dict | None, position_side: Any,
                threshold: float = DEFAULT_VETO_SCORE) -> dict[str, Any] | None:
    """HL3 register: would-abort detail for an OPEN position riding into
    a hot opposing cascade. long/buy opposed by dir=-1, short/sell by +1."""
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
            "oi_chg": row["oi_chg"], "threshold": float(threshold)}


def asset_lookup(scores: dict[str, dict] | None, asset: Any
                 ) -> dict[str, Any] | None:
    """Score row for a harness asset: exact HL name, then bare form."""
    if not isinstance(scores, dict) or not asset:
        return None
    name = str(asset)
    row = scores.get(name)
    if row is None and ":" in name:
        row = scores.get(name.split(":", 1)[1])
    return row


def hot_list(scores: dict[str, dict] | None, *,
             limit: int = 5, min_score: float = 0.25) -> list[dict]:
    """Top active cascades for the HB register (score desc)."""
    if not isinstance(scores, dict):
        return []
    rows = [{"asset": k, "score": v.get("score"), "dir": v.get("dir"),
             "z": v.get("z"), "oi_chg": v.get("oi_chg")}
            for k, v in scores.items()
            if isinstance(v, dict) and v.get("active")
            and (_f(v.get("score")) or 0.0) >= float(min_score)]
    rows.sort(key=lambda r: -(r["score"] or 0.0))
    return rows[:max(1, int(limit))]
