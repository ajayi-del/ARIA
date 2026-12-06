"""MAE-conditional de-risk brain — underwater-then-recovered bank (2026-12-06).

Governor directive (2026-12-06): "when a trade hits underwater we can sell
half way to TP of a few stops away." A bracket that traded ≤ −0.6 birth-R
was WRONG first — the market proved the entry early. When price then
recovers to HALFWAY to TP1, the trade has round-tripped through pain into
green; the quant-correct response is to cut the position's variance, not
to hope: bank HALF the position and pull the stop to fee-positive
breakeven. The residual runner keeps the birth TP ladder.

Geometry (long; shorts mirrored):
    w       = entry_ref − birth_stop          (birth width)
    tp1     = seed.tp1_price (fallback: entry + 2.0·w, ladder rung 1)
    halfway = entry + 0.5·(tp1 − entry)
    fire    = mae_trough_r ≤ −0.6 AND mark ≥ halfway AND not yet derisked

The fire rule needs BOTH legs: trough-without-recovery is a loser the stop
owns; recovery-without-trough is a clean winner the trail/offense partials
own. The class W3 banks is the deep-dip survivor — the one whose
conditional expectancy flipped sign at the trough and whose recovery is
the exit-liquidity window.

Pure module: verdict math only. IO + journaling live in the executor.
"""

from __future__ import annotations

from typing import Any, Optional

DEFAULT_MAE_ARM_R = -0.6        # trough must reach ≤ this (birth-R units)
DEFAULT_HALFWAY_FRAC = 0.5      # fraction of entry→TP1 that arms the bank
DEFAULT_REDUCE_FRAC = 0.5       # fraction of venue qty banked
DEFAULT_TP1_R = 2.0             # ladder rung 1 fallback (DEFAULT_LADDER)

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


def tp1_for(bracket: dict, *, fallback_r: float = DEFAULT_TP1_R
            ) -> Optional[float]:
    """TP1 from the birth seed; fallback = entry ± fallback_r × birth
    width (the DEFAULT_LADDER first rung). None on degenerate geometry."""
    if not isinstance(bracket, dict):
        return None
    seed = bracket.get("seed")
    if isinstance(seed, dict):
        t = _f(seed.get("tp1_price"))
        if t is not None and t > 0:
            return t
    side = _norm_side(bracket.get("side"))
    entry = _f(bracket.get("entry_ref"))
    stop = _f(bracket.get("stop_price"))
    if side is None or entry is None or stop is None:
        return None
    w = (entry - stop) if side == "buy" else (stop - entry)
    if w <= 0:
        return None
    r = float(fallback_r)
    return (entry + r * w) if side == "buy" else (entry - r * w)


def halfway_level(side: Any, entry_ref: Any, tp1: Any, *,
                  frac: float = DEFAULT_HALFWAY_FRAC) -> Optional[float]:
    s = _norm_side(side)
    e, t = _f(entry_ref), _f(tp1)
    if s is None or e is None or t is None:
        return None
    if (t - e) * (1 if s == "buy" else -1) <= 0:
        return None  # TP1 on the wrong side of entry → degenerate
    f = float(frac)
    return e + f * (t - e)


def derisk_verdict(bracket: dict, mark: Any, *,
                   mae_arm_r: float = DEFAULT_MAE_ARM_R,
                   halfway_frac: float = DEFAULT_HALFWAY_FRAC
                   ) -> Optional[dict]:
    """Fire the de-risk? Class IN: open bracket, deep trough (≤ mae_arm_r
    birth-R), mark recovered ≥ halfway to TP1, never derisked before.
    Fail-closed: any unparsable field abstains. Returns the fire payload
    or None."""
    if not isinstance(bracket, dict):
        return None
    if str(bracket.get("status") or "") != "open":
        return None
    if bracket.get("mae_derisked"):
        return None
    side = _norm_side(bracket.get("side"))
    entry = _f(bracket.get("entry_ref"))
    stop = _f(bracket.get("stop_price"))
    trough = _f(bracket.get("mae_trough_r"))
    m = _f(mark)
    if side is None or entry is None or stop is None or m is None:
        return None
    if trough is None or trough > float(mae_arm_r):
        return None
    tp1 = tp1_for(bracket)
    if tp1 is None:
        return None
    half = halfway_level(side, entry, tp1, frac=halfway_frac)
    if half is None:
        return None
    recovered = (m >= half) if side == "buy" else (m <= half)
    if not recovered:
        return None
    return {"side": side, "entry_ref": entry, "tp1": tp1,
            "halfway": half, "mae_trough_r": trough, "mark": m}
