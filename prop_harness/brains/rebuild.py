"""BE-rebuild conveyor brains — pure, zero-I/O (department template).

Schema: docs/PROP_SCALE_REBUILD_SCHEMA_20261121 Part B + Part C.

A grown bracket that scratches at breakeven PROVED the level defends and
PROVED the signal had followers — dying there discards both. The conveyor
converts the scratch into a resting maker limit at the lineage's best add
level with the BIRTH stop: the market retraced to us once; if it offers
the better price again, the position re-forms at a better basis with the
same defended stop. Unfilled rebuilds are free options (maker-only,
cancel-on-stale, zero capital at rest).

Anti-martingale (schema B5): rebuild risk is a FRESH budget line admitted
by the full gate stack after a scratch that RELEASED everything — capital
commitment at any instant never exceeds one birth budget. Steamroller
backoff retires lineages exponentially; the conveyor buys the same thesis
at better prices a bounded number of times, then walks away.
"""

from __future__ import annotations

import time
from typing import Any, Optional


def _f(v: Any) -> Optional[float]:
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def scratch_verdict(bracket: dict, exit_px: Any,
                    band_pct: float) -> Optional[dict]:
    """B1: is this close a rebuild-eligible BE scratch?

    Class IN: |exit − entry_ref| ≤ band_pct AND the bracket grew
    (reloads ≥ 1 OR risk_released > 0). The exit REASON is unobservable
    at absence-based close detection — the band IS the classifier: a
    full-loss stop exits at the stop (far outside the band), a BE/bank/
    trail scratch exits at/near entry. Manual closes inside the band are
    indistinguishable and accepted (coherence gate + lineage guards bound
    the blast radius).

    Returns the classification payload or None (class OUT)."""
    entry = _f(bracket.get("entry_ref"))
    px = _f(exit_px)
    if entry is None or px is None or entry == 0:
        return None
    band = abs(px - entry) / abs(entry)
    if band > band_pct:
        return None
    grown = (int(bracket.get("reloads", 0) or 0) >= 1
             or (_f(bracket.get("risk_released")) or 0.0) > 0)
    if not grown:
        return None
    return {"band": round(band, 8)}


def scratch_class(bracket: dict) -> str:
    """C2 two-class scratch semantics.

    UNTESTED: blended-BE exit AND seed TP1 never reached AND seed MFE
    < 0.5R — adds were right, the thesis was never tested at seed scale.
    PRIMARY rebuild fuel.

    PROVEN: seed TP1 reached (or seed MFE ≥ 0.5R) — the thesis was tested
    and paid at seed scale; the giveback is real. Rebuild still legal but
    at full cooloff + half risk (it already had its chance).
    """
    if not isinstance(bracket.get("seed"), dict):
        return "untested"  # kill-off / legacy row — single-class legacy
    if bracket.get("seed_tp1_reached"):
        return "proven"
    if (_f(bracket.get("seed_mfe_r")) or 0.0) >= 0.5:
        return "proven"
    return "untested"


def rebuild_level(bracket: dict, exit_px: Any) -> Optional[float]:
    """B2: the re-arm price. SHORT: lineage's HIGHEST add fill (best
    basis); LONG: LOWEST. Never worse than the scratch exit (short: never
    lower; long: never higher) — a rebuild below the scratch re-sells the
    retreat the stop already refused.

    None when no fill ledger (seed tracker off / legacy bracket) — no arm.
    """
    fills = bracket.get("fill_prices")
    if not isinstance(fills, list) or not fills:
        return None
    parsed = [_f(x) for x in fills]
    parsed = [x for x in parsed if x is not None]
    if not parsed:
        return None
    px = _f(exit_px)
    side = bracket.get("side")
    if side == "sell":
        level = max(parsed)
        if px is not None:
            level = max(level, px)
    else:
        level = min(parsed)
        if px is not None:
            level = min(level, px)
    return level


def cooloff_s(base_s: float, consecutive_sub_floor_scratches: int) -> float:
    """B3 steamroller backoff: a rebuild that ALSO scratches sub-0.5R MFE
    doubles the cooloff per cycle (300 → 600 → 1200)."""
    n = max(0, int(consecutive_sub_floor_scratches))
    return float(base_s) * (2 ** n)


def lineage_retired(lineage: dict, now: float,
                    max_scratches_per_day: int) -> bool:
    """Cap scratches/lineage/UTC day → the level is exit liquidity for
    flow; stop feeding it."""
    if lineage.get("status") in ("retired", "cancelled", "filled"):
        return True
    if lineage.get("rebuilds_used", 0) >= 0 and lineage.get("status") == "retired":
        return True
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    scratches = [s for s in lineage.get("scratches", [])
                 if isinstance(s, dict) and s.get("day") == day]
    return len(scratches) >= max(1, int(max_scratches_per_day))


def max_rebuilds_reached(lineage: dict, max_per_lineage: int) -> bool:
    return int(lineage.get("rebuilds_used", 0) or 0) >= max(1, int(max_per_lineage))


def arm_fee_ok(scratch_notional: float, rebuild_notional: float,
               true_risk_usd: Any, fee_rate: float, kappa: float) -> bool:
    """R3 fee budget (Governor relay 2026-11-21): the flatten+rebuild
    round trip must cost ≤ kappa × TRUE stop risk, else the conveyor
    burns the tuition it exists to save. Unknown true risk → refuse
    (fail-closed)."""
    true_risk = _f(true_risk_usd)
    if true_risk is None or true_risk <= 0:
        return False
    est = 2.0 * float(fee_rate) * (float(scratch_notional)
                                   + float(rebuild_notional))
    return est <= float(kappa) * true_risk


def stale(mark: Any, level: Any, stale_pct: float) -> bool:
    """B3 level staleness: mark drifted > stale_pct from the resting
    level — the defended price is gone, cancel the free option."""
    m, lv = _f(mark), _f(level)
    if m is None or lv is None or lv == 0:
        return False  # unknown mark → hold (fail-open on the FREE leg)
    return abs(m - lv) / abs(lv) > float(stale_pct)


def level_crossed(side: str, mark: Any, level: Any) -> bool:
    """Knife guard: the defended level traded THROUGH while the resting
    order sat unfilled. A healthy retrace ASYMPTOTES to the level and
    fills us; a cross means the market blew through the defense (gap or
    thin book) — the free option is void. sell: mark > level. buy: mark
    < level. Unknown mark → hold (fail-open on the free leg)."""
    m, lv = _f(mark), _f(level)
    if m is None or lv is None:
        return False
    return m > lv if side == "sell" else m < lv


def better_than_level(side: str, candidate: Any, level: Any) -> bool:
    """Same-side fresh signal reprice test: the conveyor and the tap never
    fight — a strictly better signal level takes the slot."""
    c, lv = _f(candidate), _f(level)
    if c is None or lv is None:
        return False
    return c > lv if side == "sell" else c < lv


def lineage_id(asset: str, side: str, birth_ts: Any) -> str:
    return f"{asset}:{side}:{birth_ts}"


def new_lineage(bracket: dict, level: float, exit_px: Any,
                klass: str, cooloff_until: float, now: float) -> dict:
    """Birth the lineage row from the scratched bracket. Stop = BIRTH
    stop (the defended level), NEVER the BE current_stop — a rebuild born
    with its stop at entry is a self-scratch."""
    seed = bracket.get("seed") if isinstance(bracket.get("seed"), dict) else {}
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    return {
        "lineage_id": lineage_id(bracket.get("asset"), bracket.get("side"),
                                 bracket.get("opened_ts")),
        "asset": bracket.get("asset"),
        "side": bracket.get("side"),
        "family": bracket.get("family"),
        "birth_ts": bracket.get("opened_ts"),
        "birth_stop": seed.get("stop_price") or bracket.get("stop_price"),
        "birth_risk_usd": _f(seed.get("seed_r_usd"))
        or _f(bracket.get("risk_usd")) or 0.0,
        "true_risk_usd": _f(bracket.get("true_risk_usd")),
        "scratch_notional": (_f(bracket.get("quantity")) or 0.0)
        * (_f(exit_px) or 0.0),
        "level": level,
        "scratch_class": klass,
        "scratches": [{"ts": now, "day": day, "exit_px": _f(exit_px),
                       "class": klass,
                       "seed_mfe_r": _f(bracket.get("seed_mfe_r"))}],
        "consecutive_sub_floor": 0,
        "rebuilds_used": 0,
        "status": "cooloff",
        "cooloff_until": cooloff_until,
        "created_ts": now,
    }
