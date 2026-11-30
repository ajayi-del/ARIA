"""Mixed-book arbiter — game-theoretic whipsaw killer (2026-11-30).

The wound: sleeves frequently hold BOTH sides of a family (INTC buy +
AMD sell) or even the same asset (long NVDA + short NVDA on twin seats).
Outcomes:
  1. Both hit breakeven stop → net ≈ $0, pay 2× round-trip fees ≈ −$2.
  2. One side profits $5–7, other side stops at BE → net +$3–5.
  3. Both go red → net −$10+.
  4. Winner goes to BE then reverses red → net −$8 (the WHIPSAW).

The system internally wars instead of defeating the enemy.

§ Philosophy (why this module exists)
—————————————————————————————
Kant:  "Would I universalize mixed books?" → NO. A mixed book that runs
       to full stop on both sides ALWAYS loses more than it gains because
       fees are asymmetric (taker > 0). The categorical imperative demands
       we resolve, not coexist.

Nash:  The mixed book is a negative-sum game between our own legs. In a
       Nash equilibrium, the "opponent" is the market. Two anti-correlated
       legs make our strategy β-neutral, which REMOVES our edge (coherence
       is directional by construction). Optimal play is to collapse to
       the dominant thesis.

Sun Tzu: "He who tries to defend everything defends nothing."
         Mixed books spread force; concentration wins campaigns.

Schelling: The focal point for the resolution is the STRONGER signal —
           higher coherence, better MFE, more R-proven. The weak leg is
           the tributary that must yield.

§ Quant Schema
—————————————
Given a mixed family book B = {legs}, partition into B⁺ (buy-side) and B⁻ (sell-side).

Dominance score per leg i:
  D(i) = w_coh × coh(i)/10 + w_mfe × min(mfe_r(i), 2)/2 + w_age × min(age(i), 3600)/3600 − w_mae × min(|mae_r(i)|, 1)

  where the weights encode the multi-criteria hierarchy:
    w_coh  = 0.40  # coherence is the edge
    w_mfe  = 0.30  # proved momentum
    w_age  = 0.10  # tenure = earned stay
    w_mae  = 0.20  # adverse excursion = vulnerability

Aggregate side dominance:
  D_buy  = Σ risk(i) × D(i) for i ∈ B⁺  / Σ risk(i) for i ∈ B⁺
  D_sell = Σ risk(i) × D(i) for i ∈ B⁻  / Σ risk(i) for i ∈ B⁻

Resolution:
  κ = kappa_struct(R_buy, R_sell)      # equal-risk identity [0, 1]
  Δ = |D_buy − D_sell|                 # dominance gap

  HARVEST_WEAK iff κ ≥ κ_min AND Δ ≥ Δ_min
  → Close ALL legs on the weaker side (the surrendering army)
  → The dominant side keeps its position and receives full force

  TIGHTEN_WEAK iff κ ≥ κ_min AND Δ < Δ_min but weak_D < D_floor
  → Move weak legs to breakeven (stop the bleeding, free the slot)
  → Do NOT add more to either side (Kant forbids re-spending the cancel)

  HOLD iff κ < κ_min OR both sides proving (D_buy ≈ D_sell, Δ < Δ_min)
  → This is a genuine hedge (regime uncertainty); hold but DO NOT add.

The key insight: when the system whipsaws, it is because we HOLD when we
should HARVEST, or we ADD when we should HOLD. The state machine below
ensures the transition is based on evidence (MFE/MAE/coh), never on hope.

Kill: PROP_MIXED_BOOK_ARBITER=0 → off (legacy). Pure verdict; IO in caller.
"""

from __future__ import annotations

from typing import Any

from prop_harness.brains.family_opposite import (
    kappa_struct,
    family_signed_risk,
    _norm_side,
)
from prop_harness.families import family_of


# ── Weights for the dominance scoring function ──────────────────────
W_COH = 0.40
W_MFE = 0.30
W_AGE = 0.10
W_MAE = 0.20

# ── Thresholds ──────────────────────────────────────────────────────
DEFAULT_KAPPA_MIN = 0.50       # κ ≥ 0.5 = meaningfully mixed
DEFAULT_DELTA_MIN = 0.15       # dominance gap to trigger harvest
DEFAULT_D_FLOOR = 0.20         # weak side below this → tighten to BE
DEFAULT_AGE_MIN_S = 300.0      # minimum age before resolution fires

# ── Verdicts ────────────────────────────────────────────────────────
HARVEST_WEAK = "harvest_weak"       # close the losing army
TIGHTEN_WEAK = "tighten_weak_be"    # move losing army to breakeven
ADD_FREEZE = "mixed_add_freeze"     # refuse new entries on mixed book
HOLD = "mixed_hold"                 # genuine hedge — hold but freeze


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def dominance_score(
        leg: dict,
        *,
        now: float | None = None,
        w_coh: float = W_COH,
        w_mfe: float = W_MFE,
        w_age: float = W_AGE,
        w_mae: float = W_MAE,
) -> float:
    """Multi-criteria dominance score ∈ [−w_mae, 1.0].

    Higher = stronger thesis (better signal, proved movement, earned stay,
    less adverse excursion). Missing evidence → 0 for that component
    (fail-closed: absence ≠ strength).
    """
    coh = _f(leg.get("coherence_at_entry"))
    if coh is None:
        coh = _f(leg.get("coherence"))
    coh_term = w_coh * (min(max(float(coh or 0), 0), 10.0) / 10.0)

    mfe = _f(leg.get("mfe_peak_r"))
    mfe_term = w_mfe * (min(max(float(mfe or 0), 0), 2.0) / 2.0)

    import time as _time
    ts = _f(now)
    if ts is None:
        ts = _time.time()
    opened = _f(leg.get("opened_ts"))
    age = max(0.0, ts - opened) if opened is not None and opened > 0 else 0.0
    age_term = w_age * (min(age, 3600.0) / 3600.0)

    mae = _f(leg.get("mae_trough_r"))
    mae_abs = min(abs(float(mae or 0)), 1.0)
    mae_term = w_mae * mae_abs

    return coh_term + mfe_term + age_term - mae_term


def side_dominance(
        brackets: list[dict],
        side: str,
        *,
        now: float | None = None,
) -> tuple[float, float, int]:
    """Risk-weighted dominance of one side. Returns (D, total_risk, n_legs)."""
    num = 0.0
    den = 0.0
    n = 0
    for leg in brackets:
        if _norm_side(leg.get("side")) != side:
            continue
        if leg.get("status") and leg.get("status") != "open":
            continue
        r = _f(leg.get("risk_usd"))
        if r is None or r <= 0:
            r = 1.0
        d = dominance_score(leg, now=now)
        num += r * d
        den += r
        n += 1
    if den <= 0 or n == 0:
        return 0.0, 0.0, 0
    return num / den, den, n


def mixed_book_verdict(
        enabled: bool,
        open_brackets: list[dict] | None,
        *,
        now: float | None = None,
        kappa_min: float = DEFAULT_KAPPA_MIN,
        delta_min: float = DEFAULT_DELTA_MIN,
        d_floor: float = DEFAULT_D_FLOOR,
        age_min_s: float = DEFAULT_AGE_MIN_S,
) -> list[dict[str, Any]]:
    """Per-family mixed-book verdicts across the open book.

    Returns a list of verdict dicts, each carrying:
      family, verdict, weak_side, strong_side, kappa, delta,
      d_buy, d_sell, weak_legs (semantic_ids), ...

    Empty list = no mixed books or all below threshold (legacy behavior).
    Kill: enabled=False → [].
    """
    if not enabled or not open_brackets:
        return []

    # Group by family
    families: dict[str, list[dict]] = {}
    for leg in open_brackets:
        if leg.get("status") and leg.get("status") != "open":
            continue
        asset = leg.get("asset")
        if not asset:
            continue
        fam = family_of(str(asset))
        if str(fam).startswith("solo:"):
            continue
        families.setdefault(fam, []).append(leg)

    results: list[dict[str, Any]] = []
    for fam, legs in families.items():
        buy_legs = [x for x in legs if _norm_side(x.get("side")) == "buy"]
        sell_legs = [x for x in legs if _norm_side(x.get("side")) == "sell"]
        if not buy_legs or not sell_legs:
            continue  # not mixed — single-sided family, no conflict

        r_buy, r_sell = family_signed_risk(fam, open_brackets)
        kappa = kappa_struct(r_buy, r_sell)
        if kappa + 1e-12 < float(kappa_min):
            continue  # one side dominates by size — not a true mixed book

        d_buy, risk_buy, n_buy = side_dominance(legs, "buy", now=now)
        d_sell, risk_sell, n_sell = side_dominance(legs, "sell", now=now)
        delta = abs(d_buy - d_sell)

        # Age gate: youngest leg must be old enough to have evidence
        import time as _time
        ts = _f(now)
        if ts is None:
            ts = _time.time()
        youngest_age = None
        for leg in legs:
            o = _f(leg.get("opened_ts"))
            if o is not None and o > 0:
                a = ts - o
                if youngest_age is None or a < youngest_age:
                    youngest_age = a
        if youngest_age is not None and youngest_age < float(age_min_s):
            continue  # too young — let both sides prove first

        strong_side = "buy" if d_buy >= d_sell else "sell"
        weak_side = "sell" if strong_side == "buy" else "buy"
        weak_legs_data = buy_legs if weak_side == "buy" else sell_legs
        weak_sids = [x.get("semantic_id") for x in weak_legs_data]

        if delta >= float(delta_min):
            verdict = HARVEST_WEAK
        elif (d_buy if weak_side == "buy" else d_sell) < float(d_floor):
            verdict = TIGHTEN_WEAK
        else:
            verdict = HOLD

        results.append({
            "family": fam,
            "verdict": verdict,
            "weak_side": weak_side,
            "strong_side": strong_side,
            "kappa": round(kappa, 4),
            "delta": round(delta, 4),
            "d_buy": round(d_buy, 4),
            "d_sell": round(d_sell, 4),
            "r_buy": r_buy,
            "r_sell": r_sell,
            "n_buy": n_buy,
            "n_sell": n_sell,
            "weak_legs": weak_sids,
        })

    return results


def admission_freeze_verdict(
        enabled: bool,
        asset: str,
        side: str,
        open_brackets: list[dict] | None,
        *,
        kappa_min: float = DEFAULT_KAPPA_MIN,
) -> str | None:
    """Refuse NEW entries that would create or deepen a mixed book.

    The Kantian test: "Would I universalize adding to a β-cancelling book?"
    → No. A new opposite entry into a family that is already mixed at
    κ ≥ κ_min is structurally a negative-EV play (pays fees for β-cancel).

    Returns ADD_FREEZE reason or None (allow).
    """
    if not enabled or not open_brackets:
        return None
    fam = family_of(asset)
    if str(fam).startswith("solo:"):
        return None
    cand = _norm_side(side)
    if cand is None:
        return None
    opp = "sell" if cand == "buy" else "buy"

    # Check if family already has legs on the opposite side
    has_opp = False
    for held in open_brackets:
        if held.get("status") and held.get("status") != "open":
            continue
        held_asset = held.get("asset")
        if not held_asset or family_of(str(held_asset)) != fam:
            continue
        if _norm_side(held.get("side")) == opp:
            has_opp = True
            break
    if not has_opp:
        return None

    # Already mixed — check κ
    r_buy, r_sell = family_signed_risk(fam, open_brackets)
    # Include the CANDIDATE's risk in the mix (simulate post-add)
    # For admission, the candidate hasn't committed — just check current κ
    kappa = kappa_struct(r_buy, r_sell)
    if kappa + 1e-12 < float(kappa_min):
        return None  # one side dominates — adding to the dominant is OK

    return ADD_FREEZE


def net_book_pnl_at_be(
        brackets: list[dict],
        fee_rate: float = 0.00045,
) -> dict[str, Any]:
    """The quant formula: what happens to PnL when both sides hit BE.

    This is the "whipsaw cost" — the guaranteed drag when mixed books
    resolve to breakeven on both sides:

      net_pnl = Σ realized_booked − Σ(2 × fee_rate × notional)

    Returns:
      best_case_pnl  = if only winner survives
      worst_case_pnl  = if both sides stop at BE
      whipsaw_cost    = best_case − worst_case  (the internal war tax)
    """
    total_upnl = 0.0
    total_notional = 0.0
    winner_upnl = 0.0

    for leg in brackets:
        if leg.get("status") and leg.get("status") != "open":
            continue
        entry = _f(leg.get("entry_ref"))
        qty = _f(leg.get("quantity"))
        upnl = _f(leg.get("last_upnl") or leg.get("unrealized_pnl"))
        if entry is not None and qty is not None:
            total_notional += abs(entry * qty)
        if upnl is not None:
            total_upnl += upnl
            if upnl > 0:
                winner_upnl += upnl

    rt_fees = 2.0 * float(fee_rate) * total_notional
    best_case = winner_upnl - rt_fees * 0.5  # only fee on winners
    worst_case = -rt_fees  # both sides flat, pay all fees

    return {
        "total_upnl": round(total_upnl, 2),
        "winner_upnl": round(winner_upnl, 2),
        "total_rt_fees": round(rt_fees, 2),
        "best_case_pnl": round(best_case, 2),
        "worst_case_pnl": round(worst_case, 2),
        "whipsaw_cost": round(best_case - worst_case, 2),
    }
