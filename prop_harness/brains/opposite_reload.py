"""Reload latch after opposite-harvest / family_flip WIN bank.

Doctrine (§0.A6 / §0.C reload): after a criteria-bank of a winner, deny
same (asset, side) re-fire until cheaper mark ± ATR and coh/structure pass.
Normal TP wins do NOT arm this latch — only harvest closes with
``opposite_reload_arm`` stamp.

Kill: PROP_OPPOSITE_RELOAD=0 → always allow (legacy).
Pure verdict; fail-OPEN on dark.
"""

from __future__ import annotations

from typing import Any

from prop_harness.brains.reentry_latch import norm_asset

OPPOSITE_RELOAD_BLOCK = "opposite_reload_block"

DEFAULT_MIN_AGE_S = 300.0
DEFAULT_ATR_MULT = 0.25
DEFAULT_COH_MIN = 3.5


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


def arm_stamp(
        *,
        exit_mark: float | None,
        exit_ts: float | None,
        exit_mfe: float | None = None,
        reason: str = "family_flip_long_harvested",
) -> dict[str, Any]:
    """Fields to merge onto a closed registry row after T2 harvest."""
    return {
        "opposite_reload_armed": True,
        "opposite_reload_exit_mark": _f(exit_mark),
        "opposite_reload_exit_ts": _f(exit_ts),
        "opposite_reload_exit_mfe": _f(exit_mfe),
        "opposite_reload_reason": reason,
    }


def cheaper_ok(
        side: str,
        exit_mark: float,
        mark: float,
        atr: float | None,
        atr_mult: float,
) -> bool:
    """Buy must be ≤ exit − d; sell ≥ exit + d. d = atr_mult×ATR (0 if dark)."""
    d = 0.0
    a = _f(atr)
    if a is not None and a > 0:
        d = max(0.0, float(atr_mult) * a)
    if side == "buy":
        return mark <= (exit_mark - d)
    if side == "sell":
        return mark >= (exit_mark + d)
    return False


def opposite_reload_verdict(
        enabled: bool,
        rows: list[dict] | None,
        symbol: str,
        side: str | None,
        now: float,
        *,
        mark: float | None = None,
        atr: float | None = None,
        coherence: float | None = None,
        min_age_s: float = DEFAULT_MIN_AGE_S,
        atr_mult: float = DEFAULT_ATR_MULT,
        coh_min: float = DEFAULT_COH_MIN,
) -> tuple[str | None, dict[str, Any]]:
    """Refuse same (asset,side) until age + cheaper + coh gates clear.

    Returns (reason_or_None, detail). Kill off / no armed row → allow.
    """
    detail: dict[str, Any] = {}
    if not enabled:
        return None, detail
    if not isinstance(rows, list) or not rows:
        return None, detail
    want_sym = norm_asset(symbol)
    want_side = _norm_side(side)
    if want_side not in ("buy", "sell"):
        return None, detail

    best: dict | None = None
    best_ts = -1.0
    for row in rows:
        if not isinstance(row, dict):
            continue
        if not row.get("opposite_reload_armed"):
            continue
        if norm_asset(row.get("asset") or row.get("symbol")) != want_sym:
            continue
        if _norm_side(row.get("side")) != want_side:
            continue
        ets = _f(row.get("opposite_reload_exit_ts") or row.get("closed_ts"))
        if ets is None:
            continue
        if ets >= best_ts:
            best_ts = ets
            best = row
    if best is None:
        return None, detail

    exit_mark = _f(best.get("opposite_reload_exit_mark"))
    age = float(now) - best_ts
    detail = {
        "reason": OPPOSITE_RELOAD_BLOCK,
        "asset": symbol,
        "side": want_side,
        "exit_ts": best_ts,
        "exit_mark": exit_mark,
        "age_s": age,
        "min_age_s": float(min_age_s),
        "harvest_reason": best.get("opposite_reload_reason"),
    }
    if age < float(min_age_s or 0):
        detail["block"] = "age"
        return OPPOSITE_RELOAD_BLOCK, detail

    coh = _f(coherence)
    if coh is None or coh < float(coh_min):
        detail["block"] = "coh"
        detail["coherence"] = coh
        detail["coh_min"] = float(coh_min)
        return OPPOSITE_RELOAD_BLOCK, detail

    mk = _f(mark)
    if exit_mark is None or mk is None:
        detail["block"] = "mark_dark"
        return OPPOSITE_RELOAD_BLOCK, detail
    if not cheaper_ok(want_side, exit_mark, mk, atr, atr_mult):
        detail["block"] = "not_cheaper"
        detail["mark"] = mk
        detail["atr"] = _f(atr)
        detail["atr_mult"] = float(atr_mult)
        return OPPOSITE_RELOAD_BLOCK, detail

    return None, {**detail, "allow": True, "block": None}
