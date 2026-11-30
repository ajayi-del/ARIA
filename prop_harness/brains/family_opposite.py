"""Family opposite gate — earned flip via coh × same-PnL kappa.

Shared ARIA fires both directions into one theme. Blind refuse kills
real regime changes; blind allow manufactures β-cancel (mfp_free
2026-11-30: INTC buy $42.84 + AMD sell $42.84 @ coh 3.5 → net ≈ 0).

Formula (see store ruling):
  book_coh = risk-weighted coherence_at_entry of opposite-side family legs
  kappa_struct = 2*min(R+,R-)/(R++R-)     # same-PnL / equal-risk alpha
  kappa_pnl    = 1 - |U++U-|/(|U+|+|U-|) # when uPnL plane alive
  kappa        = max(kappa_struct, kappa_pnl or 0)
  need         = lambda*book_coh + delta + kappa*gamma
  ALLOW opposite iff candidate_coh >= need

Kill: PROP_FAMILY_OPPOSITE=0 → legacy (hedges always legal).
Pure verdict; IO in caller.
"""

from __future__ import annotations

from typing import Any

from prop_harness.families import family_of

FAMILY_OPPOSITE = "family_opposite"

_BUY = frozenset({"buy", "long"})
_SELL = frozenset({"sell", "short"})

DEFAULT_LAMBDA = 1.15
DEFAULT_DELTA = 0.50
DEFAULT_KAPPA_BOOST = 1.00
DEFAULT_COH_FLOOR = 2.0
DEFAULT_UPNL_MIN = 1.0


def _norm_side(side: Any) -> str | None:
    s = str(side or "").strip().lower()
    if s in _BUY:
        return "buy"
    if s in _SELL:
        return "sell"
    return None


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def _leg_coh(leg: dict, coh_floor: float) -> float:
    c = _f(leg.get("coherence_at_entry"))
    if c is None:
        c = _f(leg.get("coherence"))
    if c is None or c <= 0:
        return max(0.0, float(coh_floor))
    return float(c)


def _leg_risk(leg: dict) -> float:
    r = _f(leg.get("risk_usd"))
    return abs(r) if r is not None else 0.0


def _leg_upnl(leg: dict) -> float | None:
    for k in ("last_upnl", "unrealized_pnl", "upnl"):
        v = _f(leg.get(k))
        if v is not None:
            return v
    return None


def book_coh_opposite(
        fam: str,
        opp_side: str,
        open_brackets: list | None,
        *,
        coh_floor: float = DEFAULT_COH_FLOOR,
) -> tuple[float | None, float, list[dict]]:
    """Risk-weighted coh of same-family legs on opp_side.

    Returns (book_coh or None if no legs, total_risk, legs_used).
    """
    legs: list[dict] = []
    for held in open_brackets or []:
        if held.get("status") and held.get("status") != "open":
            continue
        asset = held.get("asset")
        if not asset or family_of(str(asset)) != fam:
            continue
        if _norm_side(held.get("side")) != opp_side:
            continue
        legs.append(held)
    if not legs:
        return None, 0.0, []
    num = 0.0
    den = 0.0
    for leg in legs:
        r = _leg_risk(leg)
        if r <= 0:
            r = 1.0  # equal weight if risk missing
        num += r * _leg_coh(leg, coh_floor)
        den += r
    if den <= 0:
        return None, 0.0, legs
    return num / den, den, legs


def family_signed_risk(
        fam: str, open_brackets: list | None,
) -> tuple[float, float]:
    """(R_buy, R_sell) same-family open risk."""
    rb = 0.0
    rs = 0.0
    for held in open_brackets or []:
        if held.get("status") and held.get("status") != "open":
            continue
        asset = held.get("asset")
        if not asset or family_of(str(asset)) != fam:
            continue
        side = _norm_side(held.get("side"))
        r = _leg_risk(held)
        if side == "buy":
            rb += r
        elif side == "sell":
            rs += r
    return rb, rs


def kappa_struct(r_buy: float, r_sell: float) -> float:
    """Equal-risk / same-PnL structural identity in [0, 1]."""
    s = float(r_buy) + float(r_sell)
    if s <= 1e-12:
        return 0.0
    return max(0.0, min(1.0, 2.0 * min(r_buy, r_sell) / s))


def kappa_pnl(
        fam: str,
        open_brackets: list | None,
        *,
        upnl_min: float = DEFAULT_UPNL_MIN,
) -> float | None:
    """1 when opposite-family uPnL cancels; None if plane dark/noise."""
    u_buy = 0.0
    u_sell = 0.0
    n = 0
    for held in open_brackets or []:
        if held.get("status") and held.get("status") != "open":
            continue
        asset = held.get("asset")
        if not asset or family_of(str(asset)) != fam:
            continue
        side = _norm_side(held.get("side"))
        u = _leg_upnl(held)
        if u is None or side is None:
            continue
        n += 1
        if side == "buy":
            u_buy += u
        else:
            u_sell += u
    if n < 2:
        return None
    mag = abs(u_buy) + abs(u_sell)
    if mag < float(upnl_min):
        return None
    return max(0.0, min(1.0, 1.0 - abs(u_buy + u_sell) / mag))


def flip_need(
        book_coh: float,
        kappa: float,
        *,
        lam: float = DEFAULT_LAMBDA,
        delta: float = DEFAULT_DELTA,
        gamma: float = DEFAULT_KAPPA_BOOST,
) -> float:
    return float(lam) * float(book_coh) + float(delta) + float(kappa) * float(gamma)


def family_opposite_verdict(
        enabled: bool,
        asset: str,
        side: str,
        open_brackets: list | None,
        *,
        coherence: float | None = None,
        lam: float = DEFAULT_LAMBDA,
        delta: float = DEFAULT_DELTA,
        gamma: float = DEFAULT_KAPPA_BOOST,
        coh_floor: float = DEFAULT_COH_FLOOR,
        upnl_min: float = DEFAULT_UPNL_MIN,
) -> tuple[str | None, dict[str, Any]]:
    """Return (reject_reason, detail) or (None, detail).

    None reason = allow (no opposite conflict, or earned flip).
    """
    detail: dict[str, Any] = {"event": FAMILY_OPPOSITE}
    if not enabled:
        return None, detail
    fam = family_of(asset)
    if str(fam).startswith("solo:"):
        return None, detail
    cand = _norm_side(side)
    if cand is None:
        return None, detail
    opp = "sell" if cand == "buy" else "buy"

    book_coh, opp_risk, opp_legs = book_coh_opposite(
        fam, opp, open_brackets, coh_floor=coh_floor)
    if not opp_legs or book_coh is None:
        return None, detail  # no opposite family leg

    r_buy, r_sell = family_signed_risk(fam, open_brackets)
    ks = kappa_struct(r_buy, r_sell)
    kp = kappa_pnl(fam, open_brackets, upnl_min=upnl_min)
    kappa = max(ks, kp if kp is not None else 0.0)

    coh_c = _f(coherence)
    detail.update({
        "family": fam,
        "candidate_side": cand,
        "held_side": opp,
        "held_asset": opp_legs[0].get("asset"),
        "held_assets": [x.get("asset") for x in opp_legs],
        "book_coh": book_coh,
        "opp_risk": opp_risk,
        "r_buy": r_buy,
        "r_sell": r_sell,
        "kappa_struct": ks,
        "kappa_pnl": kp,
        "kappa": kappa,
        "lambda": lam,
        "delta": delta,
        "gamma": gamma,
        "candidate_coh": coh_c,
    })

    # Missing candidate coh → cannot prove earned flip → refuse
    if coh_c is None:
        need = flip_need(book_coh, kappa, lam=lam, delta=delta, gamma=gamma)
        detail["need"] = need
        detail["allow"] = False
        detail["reason_code"] = "missing_candidate_coh"
        reason = (
            f"family opposite: {fam} {opp} held by {opp_legs[0].get('asset')}"
            f" (need {need:.2f}, coh missing)"
        )
        return reason, detail

    need = flip_need(book_coh, kappa, lam=lam, delta=delta, gamma=gamma)
    detail["need"] = need
    if float(coh_c) + 1e-12 >= need:
        detail["allow"] = True
        detail["reason_code"] = "earned_flip"
        return None, detail  # allow — trend change earned

    detail["allow"] = False
    detail["reason_code"] = "coh_below_need"
    reason = (
        f"family opposite: {fam} {opp} held by {opp_legs[0].get('asset')}"
        f" (coh {coh_c:.2f} < need {need:.2f})"
    )
    return reason, detail
