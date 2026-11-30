"""Cluster weak-side harvest — retreat the cancel dead leg (M3).

When a family is MIXED (κ_struct high = equal opposite risk) and one leg
never proved while a peer on the opposite side did, market-close the weak
leg. Strong leg untouched. Cleans legacy MIXED books that family_opposite
admission no longer admits (INTC/AMD 2026-11-30: AMD mfe 0.05R sat to
full stop while INTC climbed).

Policy (doctrine):
  κ_struct ≥ κ_min AND opposite legs open
  AND (mfe_peak_r < mfe_weak_max AND age ≥ age_min_s
       OR mae_trough_r ≤ mae_deep_r)
  AND peer opposite-side max mfe ≥ peer_min_mfe_r
  → harvest THIS leg only

Kill: PROP_CLUSTER_WEAK_HARVEST=0 at call site → legacy (no harvest).
Pure verdict; IO in caller. Fail-OPEN on missing evidence.
"""

from __future__ import annotations

from typing import Any

from prop_harness.brains import family_opposite as fopp
from prop_harness.families import family_of

CLUSTER_WEAK_HARVEST = "cluster_weak_harvest"

DEFAULT_KAPPA_MIN = 0.70
DEFAULT_MFE_WEAK_MAX = 0.15
DEFAULT_AGE_MIN_S = 600.0
DEFAULT_MAE_DEEP_R = -0.40
DEFAULT_PEER_MIN_MFE_R = 0.25


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def _norm_side(side: Any) -> str | None:
    return fopp._norm_side(side)


def _family_legs(fam: str, open_brackets: list | None) -> list[dict]:
    out: list[dict] = []
    for held in open_brackets or []:
        if held.get("status") and held.get("status") != "open":
            continue
        asset = held.get("asset")
        if not asset or family_of(str(asset)) != fam:
            continue
        if _norm_side(held.get("side")) is None:
            continue
        out.append(held)
    return out


def _peer_max_mfe(legs: list[dict], peer_side: str) -> float:
    peak = 0.0
    for leg in legs:
        if _norm_side(leg.get("side")) != peer_side:
            continue
        m = _f(leg.get("mfe_peak_r"))
        if m is not None and m > peak:
            peak = m
    return peak


def weak_harvest_verdict(
        enabled: bool,
        bracket: dict | None,
        open_brackets: list | None,
        *,
        now: float | None = None,
        kappa_min: float = DEFAULT_KAPPA_MIN,
        mfe_weak_max: float = DEFAULT_MFE_WEAK_MAX,
        age_min_s: float = DEFAULT_AGE_MIN_S,
        mae_deep_r: float = DEFAULT_MAE_DEEP_R,
        peer_min_mfe_r: float = DEFAULT_PEER_MIN_MFE_R,
) -> dict[str, Any] | None:
    """Return harvest detail for THIS weak leg, else None (keep).

    Fail-OPEN: disabled, solo family, no opposite, κ below min, missing
    age/mfe evidence for the age path, no proven peer.
    """
    if not enabled or not isinstance(bracket, dict):
        return None
    if bracket.get("status") and bracket.get("status") != "open":
        return None
    asset = bracket.get("asset")
    if not asset:
        return None
    fam = family_of(str(asset))
    if str(fam).startswith("solo:"):
        return None
    side = _norm_side(bracket.get("side"))
    if side is None:
        return None
    opp = "sell" if side == "buy" else "buy"

    legs = _family_legs(fam, open_brackets)
    opp_legs = [x for x in legs if _norm_side(x.get("side")) == opp]
    if not opp_legs:
        return None

    r_buy, r_sell = fopp.family_signed_risk(fam, open_brackets)
    ks = fopp.kappa_struct(r_buy, r_sell)
    if ks + 1e-12 < float(kappa_min):
        return None

    peer_mfe = _peer_max_mfe(legs, opp)
    if peer_mfe + 1e-12 < float(peer_min_mfe_r):
        return None  # no proven opposite peer — not AMD-vs-INTC class

    import time as _time
    ts = _f(now)
    if ts is None:
        ts = _time.time()
    opened = _f(bracket.get("opened_ts"))
    age = (ts - opened) if opened is not None and opened > 0 else None
    mfe = _f(bracket.get("mfe_peak_r"))
    mae = _f(bracket.get("mae_trough_r"))

    weak_by_age = (
        age is not None
        and age >= float(age_min_s)
        and mfe is not None
        and mfe < float(mfe_weak_max)
    )
    weak_by_mae = (
        mae is not None
        and mae <= float(mae_deep_r)
        and (mfe is None or mfe < float(mfe_weak_max))
    )
    if not (weak_by_age or weak_by_mae):
        return None

    reason = "mae_deep" if weak_by_mae and not weak_by_age else "stale_weak_mfe"
    if weak_by_mae and weak_by_age:
        reason = "stale_weak_mfe_and_mae"

    return {
        "event": CLUSTER_WEAK_HARVEST,
        "asset": asset,
        "side": side,
        "family": fam,
        "kappa_struct": ks,
        "r_buy": r_buy,
        "r_sell": r_sell,
        "peer_side": opp,
        "peer_max_mfe_r": peer_mfe,
        "age_s": age,
        "mfe_peak_r": mfe,
        "mae_trough_r": mae,
        "reason": reason,
        "kappa_min": float(kappa_min),
        "mfe_weak_max": float(mfe_weak_max),
        "age_min_s": float(age_min_s),
        "mae_deep_r": float(mae_deep_r),
        "peer_min_mfe_r": float(peer_min_mfe_r),
    }
