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
  D(i) = w_coh × coh(i)/10
       + w_mfe × min(mfe_r(i), 2)/2
       + w_rung × tier(mfe_r(i))/3          # Mid/Runner/Extended proof
       + w_age × min(age(i), 3600)/3600
       − w_mae × min(|mae_r(i)|, 1)

  where the weights encode the multi-criteria hierarchy:
    w_coh  = 0.35  # coherence is the edge
    w_mfe  = 0.25  # continuous proved momentum
    w_rung = 0.15  # discrete MFE ladder (bank_mfe Mid@0.5 / Runner@1.0)
    w_age  = 0.10  # tenure = earned stay
    w_mae  = 0.15  # adverse excursion = vulnerability

  Position-rung tier (same triggers as bank_mfe / offense partials):
    tier 0: mfe < 0.5R   (unproven — tributary)
    tier 1: mfe ≥ 0.5R   (Mid proof — bankable)
    tier 2: mfe ≥ 1.0R   (Runner proof — Schelling focal)
    tier 3: mfe ≥ 2.0R   (Extended — full force)

Aggregate side dominance:
  D_buy  = Σ risk(i) × D(i) for i ∈ B⁺  / Σ risk(i) for i ∈ B⁺
  D_sell = Σ risk(i) × D(i) for i ∈ B⁻  / Σ risk(i) for i ∈ B⁻

Account/HB rung (offense_state R0–R5) modulates RESOLUTION thresholds —
not D itself (D is thesis quality; account rung is risk budget posture):
  R0/R1 scrape/locked → Δ_min × 0.70, κ_min × 0.90  (harvest sooner; free risk)
  R2 cautious         → 1.00× (prior)
  R3+ / would R4–R5   → Δ_min × 1.15, κ_min × 1.05  (patience for genuine hedge)

Resolution:
  κ = kappa_struct(R_buy, R_sell)      # equal-risk identity [0, 1]
  Δ = |D_buy − D_sell|                 # dominance gap

  HARVEST_WEAK iff κ ≥ κ_min AND Δ ≥ Δ_min
  → Close ALL legs on the weaker side (the surrendering army)
  → The dominant side keeps its position and receives full force
  → Quant focal: Runner-proven strong vs pre-Mid weak = pure Schelling point

  TIGHTEN_WEAK iff κ ≥ κ_min AND Δ < Δ_min but weak_D < D_floor
  → Move weak legs to breakeven (stop the bleeding, free the slot)
  → Do NOT add more to either side (Kant forbids re-spending the cancel)

  HOLD iff κ < κ_min OR both sides proving (D_buy ≈ D_sell, Δ < Δ_min)
  → This is a genuine hedge (regime uncertainty); hold but DO NOT add.
  → Both sides Mid+ = HOLD is rational; one Mid+ / one unproven is NOT

Learning (mixed_book_learn): empirical-Bayes shrink of (κ_min, Δ_min,
D_floor, weights) from graded episodes; bind only at n≥min_n. Kill
PROP_MIXED_BOOK_LEARN=0 → priors only.

The key insight: when the system whipsaws, it is because we HOLD when we
should HARVEST, or we ADD when we should HOLD. Rungs make the evidence
legible — Mid/Runner is proof, account R0 is urgency.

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
W_COH = 0.35
W_MFE = 0.25
W_RUNG = 0.15
W_AGE = 0.10
W_MAE = 0.15

# Position MFE rungs — aligned with bank_mfe_policy / offense partials.
MFE_MID_R = 0.50
MFE_RUNNER_R = 1.00
MFE_EXTENDED_R = 2.00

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


def mfe_rung_tier(mfe_r: Any) -> int:
    """Discrete proof tier from mfe_peak_r. 0=unproven … 3=extended."""
    m = _f(mfe_r)
    if m is None or m < MFE_MID_R:
        return 0
    if m < MFE_RUNNER_R:
        return 1
    if m < MFE_EXTENDED_R:
        return 2
    return 3


def account_rung_threshold_mult(account_rung: Any) -> tuple[float, float]:
    """(delta_mult, kappa_mult) from HB/offense rung posture.

    Scrape/locked → harvest sooner (free risk). Headroom → patience.
    Unknown/None → (1, 1) fail-OPEN to prior thresholds.
    """
    rid = str(account_rung or "").strip().upper()
    if rid in ("R0", "R1"):
        return 0.70, 0.90
    if rid == "R2":
        return 1.00, 1.00
    if rid in ("R3", "R4", "R5"):
        return 1.15, 1.05
    return 1.00, 1.00


# E4 cortex soft prior (consciousness). Default weight small; 0 = off path.
W_TIER_PRIOR = 0.10


def dominance_score(
        leg: dict,
        *,
        now: float | None = None,
        w_coh: float = W_COH,
        w_mfe: float = W_MFE,
        w_rung: float = W_RUNG,
        w_age: float = W_AGE,
        w_mae: float = W_MAE,
        w_tier: float = 0.0,
) -> float:
    """Multi-criteria dominance score.

    Higher = stronger thesis (signal, continuous MFE, discrete rung proof,
    tenure, less adverse excursion). Missing evidence → 0 for that
    component (fail-closed: absence ≠ strength).

    E4: when ``w_tier>0`` and leg carries ``dominant_tier`` birth stamp,
    add a small Schelling bump (cortex-backed thesis). Dark stamp (stock
    common) → no bump / fail-OPEN bit-for-bit with pre-E4.
    """
    coh = _f(leg.get("coherence_at_entry"))
    if coh is None:
        coh = _f(leg.get("coherence"))
    coh_term = w_coh * (min(max(float(coh or 0), 0), 10.0) / 10.0)

    mfe = _f(leg.get("mfe_peak_r"))
    mfe_term = w_mfe * (min(max(float(mfe or 0), 0), 2.0) / 2.0)
    rung_term = w_rung * (mfe_rung_tier(mfe) / 3.0)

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

    tier_term = 0.0
    try:
        wt = float(w_tier or 0.0)
    except (TypeError, ValueError):
        wt = 0.0
    if wt > 0 and str(leg.get("dominant_tier") or "").strip():
        tier_term = wt

    return coh_term + mfe_term + rung_term + age_term - mae_term + tier_term


def side_dominance(
        brackets: list[dict],
        side: str,
        *,
        now: float | None = None,
        w_coh: float = W_COH,
        w_mfe: float = W_MFE,
        w_rung: float = W_RUNG,
        w_age: float = W_AGE,
        w_mae: float = W_MAE,
        w_tier: float = 0.0,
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
        d = dominance_score(
            leg, now=now,
            w_coh=w_coh, w_mfe=w_mfe, w_rung=w_rung,
            w_age=w_age, w_mae=w_mae, w_tier=w_tier)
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
        account_rung: Any = None,
        w_coh: float = W_COH,
        w_mfe: float = W_MFE,
        w_rung: float = W_RUNG,
        w_age: float = W_AGE,
        w_mae: float = W_MAE,
        w_tier: float = 0.0,
) -> list[dict[str, Any]]:
    """Per-family mixed-book verdicts across the open book.

    Returns a list of verdict dicts, each carrying:
      family, verdict, weak_side, strong_side, kappa, delta,
      d_buy, d_sell, weak_legs (semantic_ids), rung fields, ...

    Empty list = no mixed books or all below threshold (legacy behavior).
    Kill: enabled=False → [].
    w_tier>0 (E4): cortex-stamped legs get Schelling bump.
    """
    if not enabled or not open_brackets:
        return []

    d_mult, k_mult = account_rung_threshold_mult(account_rung)
    kappa_eff = float(kappa_min) * float(k_mult)
    delta_eff = float(delta_min) * float(d_mult)
    w_kwargs = dict(
        w_coh=w_coh, w_mfe=w_mfe, w_rung=w_rung, w_age=w_age, w_mae=w_mae,
        w_tier=w_tier)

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
        if kappa + 1e-12 < kappa_eff:
            continue  # one side dominates by size — not a true mixed book

        d_buy, risk_buy, n_buy = side_dominance(
            legs, "buy", now=now, **w_kwargs)
        d_sell, risk_sell, n_sell = side_dominance(
            legs, "sell", now=now, **w_kwargs)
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
        strong_legs_data = sell_legs if weak_side == "buy" else buy_legs
        weak_sids = [x.get("semantic_id") for x in weak_legs_data]
        strong_sids = [x.get("semantic_id") for x in strong_legs_data]

        # Side rung proof = max tier on that side (Schelling focal).
        strong_tier = max(
            (mfe_rung_tier(x.get("mfe_peak_r")) for x in strong_legs_data),
            default=0)
        weak_tier = max(
            (mfe_rung_tier(x.get("mfe_peak_r")) for x in weak_legs_data),
            default=0)

        if delta >= delta_eff:
            verdict = HARVEST_WEAK
        elif (d_buy if weak_side == "buy" else d_sell) < float(d_floor):
            verdict = TIGHTEN_WEAK
        else:
            verdict = HOLD
        # Rung override: Runner+ strong vs pre-Mid weak → harvest even if
        # Δ soft / weak merely under D_floor (Schelling: proved army vs
        # unproven tributary — TIGHTEN under-acts). κ gate already passed.
        # R3+ patience may keep HOLD/TIGHTEN when both Mid+; here weak is
        # pre-Mid so override still fires unless account is R3+.
        if (verdict in (HOLD, TIGHTEN_WEAK)
                and strong_tier >= 2 and weak_tier == 0
                and str(account_rung or "").upper() not in ("R3", "R4", "R5")):
            verdict = HARVEST_WEAK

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
            "strong_legs": strong_sids,
            "strong_rung_tier": strong_tier,
            "weak_rung_tier": weak_tier,
            "account_rung": str(account_rung or "") or None,
            "kappa_eff": round(kappa_eff, 4),
            "delta_eff": round(delta_eff, 4),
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
