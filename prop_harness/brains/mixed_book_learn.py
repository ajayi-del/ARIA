"""Mixed-book arbiter — learning / self-improvement (2026-11-30).

Wires empirical-Bayes self-improvement into the quant schema of
``mixed_book_arbiter`` (loss_stats idiom: pure verdict, IO in caller).

§ Why learn
—————————
Fixed (κ_min, Δ_min, D_floor) are a prior over regimes. The wound modes:
  HOLD→whipsaw   = Δ_min too high (hesitated)
  HARVEST→regret = Δ_min too low / wrong D weights (killed the winner)
  TIGHTEN→bleed  = D_floor too low (weak kept bleeding past BE)

Learning closes the cybernetic loop:
  decide → act → grade horizon outcome → shrink-update thresholds → decide.

§ Quant schema (learning layer)
—————————————————————————————
Episode e stamped at decision:
  {family, verdict, kappa, delta, d_buy, d_sell, weak_side, strong_side, ts}

Grade after horizon (or when both sides settle):
  HARVEST_WEAK:  S = pnl_strong − pnl_weak     # >0 = correct collapse
  TIGHTEN_WEAK:  S = −min(pnl_weak, 0)         # >0 = stopped a bleed
  HOLD:          S = −whipsaw_cost_realized    # <0 = should have harvested
  ADD_FREEZE:    S = −fee_drag_avoided + 0     # graded soft (no counterfactual)

Threshold update (empirical Bayes, k-shrinkage to prior):
  θ_hat from graded episodes (see ``propose_thresholds``)
  θ' = (n/(n+k))·θ_hat + (k/(n+k))·θ_prior
  Bind only when n ≥ min_n; else prior (fail-closed).

Bounds keep the state machine Kantian (never learn into chaos):
  κ_min ∈ [0.30, 0.80], Δ_min ∈ [0.05, 0.40], D_floor ∈ [0.05, 0.40]

Kill: PROP_MIXED_BOOK_LEARN=0 → priors only (legacy arbiter bit-for-bit).
Pure module — artifact read/write lives in the harness caller.
"""

from __future__ import annotations

from typing import Any

from prop_harness.brains.mixed_book_arbiter import (
    DEFAULT_AGE_MIN_S,
    DEFAULT_DELTA_MIN,
    DEFAULT_D_FLOOR,
    DEFAULT_KAPPA_MIN,
    HARVEST_WEAK,
    HOLD,
    TIGHTEN_WEAK,
    W_AGE,
    W_COH,
    W_MAE,
    W_MFE,
    W_RUNG,
)

K_SHRINKAGE = 20.0
# 2026-12-01: raise bar — need harvest AND hold evidence before learning
# mutates thresholds (was n≥8 only → underpowered HOLD grades polluted Δ).
DEFAULT_MIN_N = 20
DEFAULT_MIN_HARVEST_N = 5
DEFAULT_MIN_HOLD_N = 5
DEFAULT_WINDOW_S = 14 * 86400.0

# Hard rails — learning may not leave the Kantian envelope.
BOUNDS = {
    "kappa_min": (0.30, 0.80),
    "delta_min": (0.05, 0.40),
    "d_floor": (0.05, 0.40),
    "age_min_s": (60.0, 1800.0),
    "w_coh": (0.15, 0.55),
    "w_mfe": (0.10, 0.45),
    "w_rung": (0.05, 0.30),
    "w_age": (0.00, 0.25),
    "w_mae": (0.05, 0.35),
}

PRIORS: dict[str, float] = {
    "kappa_min": DEFAULT_KAPPA_MIN,
    "delta_min": DEFAULT_DELTA_MIN,
    "d_floor": DEFAULT_D_FLOOR,
    "age_min_s": DEFAULT_AGE_MIN_S,
    "w_coh": W_COH,
    "w_mfe": W_MFE,
    "w_rung": W_RUNG,
    "w_age": W_AGE,
    "w_mae": W_MAE,
}


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:
        return None
    return v


def _clamp(key: str, val: float) -> float:
    lo, hi = BOUNDS[key]
    return max(lo, min(hi, float(val)))


def shrink(hat: float, prior: float, n: int, k: float = K_SHRINKAGE) -> float:
    """Empirical-Bayes shrink toward prior. n=0 → prior."""
    nn = max(0, int(n))
    kk = max(0.0, float(k))
    if nn <= 0:
        return float(prior)
    return (nn / (nn + kk)) * float(hat) + (kk / (nn + kk)) * float(prior)


def grade_episode(
        episode: dict,
        *,
        strong_pnl: Any = None,
        weak_pnl: Any = None,
        whipsaw_cost: Any = None,
) -> dict[str, Any]:
    """Score one decided episode after the horizon settles.

    Rung-aware: harvest of Runner+ strong vs pre-Mid weak that later
    prints positive S is weighted ×1.25 (Schelling focal confirmed);
    harvest of pre-Mid strong that regrets is weighted ×1.25 (false
    focal). HOLD while strong was Runner+ / weak pre-Mid and whipsawed
    is a high-regret miss (×1.5).

    Returns {score, label, verdict, delta, kappa, ...}. Missing PnL →
    score=None (episode does not vote — fail-closed).
    """
    verdict = str(episode.get("verdict") or "")
    delta = _f(episode.get("delta"))
    kappa = _f(episode.get("kappa"))
    sp = _f(strong_pnl)
    wp = _f(weak_pnl)
    wc = _f(whipsaw_cost)
    st = int(_f(episode.get("strong_rung_tier")) or 0)
    wt = int(_f(episode.get("weak_rung_tier")) or 0)
    schelling = st >= 2 and wt == 0  # Runner+ vs unproven

    score: float | None = None
    label = "ungraded"
    if verdict == HARVEST_WEAK:
        if sp is not None and wp is not None:
            score = sp - wp
            label = "harvest_correct" if score > 0 else "harvest_regret"
            if schelling and score > 0:
                score *= 1.25
            elif st == 0 and score < 0:
                score *= 1.25  # harvested unproven "strong" — heavier regret
        elif sp is not None:
            score = sp
            label = "harvest_strong_only"
    elif verdict == TIGHTEN_WEAK:
        if wp is not None:
            # Reward stopping a bleed; neutral/positive weak → small regret.
            score = -min(wp, 0.0) if wp < 0 else -0.25 * wp
            label = "tighten_stopped_bleed" if wp < 0 else "tighten_soft"
    elif verdict == HOLD:
        # Wins on HOLD are not whipsaws (2026-12-01): a +realized settle
        # of the strong (or book) must never vote hold_whipsaw — that
        # poisoned Δ learning toward over-harvest.
        if sp is not None and sp > 0 and (wc is None or float(wc) <= 0):
            score = float(sp)
            label = "hold_win"
        elif wc is not None and float(wc) > 0:
            score = -abs(float(wc))
            label = "hold_whipsaw"
            if schelling:
                score *= 1.5  # held a clear Schelling mismatch into whipsaw
        elif wc is not None:
            score = 0.0
            label = "hold_quiet"
        elif sp is not None and wp is not None:
            # Large dominance after HOLD = missed harvest.
            gap = abs(sp - wp)
            score = -gap if gap > 1.0 else 0.0
            label = "hold_missed_harvest" if gap > 1.0 else "hold_balanced"
            if schelling and score < 0:
                score *= 1.5

    return {
        "verdict": verdict,
        "score": score,
        "label": label,
        "delta": delta,
        "kappa": kappa,
        "d_buy": _f(episode.get("d_buy")),
        "d_sell": _f(episode.get("d_sell")),
        "family": episode.get("family"),
        "strong_pnl": sp,
        "weak_pnl": wp,
        "whipsaw_cost": wc,
        "strong_rung_tier": st,
        "weak_rung_tier": wt,
        "schelling": schelling,
    }


def propose_thresholds(grades: list[dict]) -> tuple[dict[str, float], int]:
    """Propose θ_hat from graded episodes. Returns (hat, n_voting)."""
    voting = [g for g in grades if _f(g.get("score")) is not None]
    n = len(voting)
    if n == 0:
        return dict(PRIORS), 0

    # Δ_min: midpoint of (mean Δ on correct harvests, mean Δ on HOLD regrets)
    harv_ok = [
        _f(g["delta"]) for g in voting
        if g.get("verdict") == HARVEST_WEAK
        and g.get("label") == "harvest_correct"
        and _f(g.get("delta")) is not None]
    hold_miss = [
        _f(g["delta"]) for g in voting
        if g.get("verdict") == HOLD
        and g.get("label") in ("hold_whipsaw", "hold_missed_harvest")
        and _f(g.get("delta")) is not None]
    harv_regret = [
        _f(g["delta"]) for g in voting
        if g.get("verdict") == HARVEST_WEAK
        and g.get("label") == "harvest_regret"
        and _f(g.get("delta")) is not None]

    delta_hat = PRIORS["delta_min"]
    samples: list[float] = []
    if harv_ok:
        samples.append(sum(harv_ok) / len(harv_ok))  # type: ignore[arg-type]
    if hold_miss:
        # Missed harvests sat BELOW the bar — pull Δ_min down toward them.
        samples.append(sum(hold_miss) / len(hold_miss))  # type: ignore[arg-type]
    if harv_regret:
        # False harvests sat at too-low Δ — push bar up toward them.
        samples.append(sum(harv_regret) / len(harv_regret))  # type: ignore[arg-type]
    if samples:
        delta_hat = sum(samples) / len(samples)

    # κ_min: if HOLD whipsaws at high κ → already mixed enough; if low-κ
    # harvests regret → raise floor. Default: mean κ of voting mixed eps.
    kappas = [_f(g.get("kappa")) for g in voting if _f(g.get("kappa")) is not None]
    kappa_hat = (
        sum(kappas) / len(kappas) if kappas else PRIORS["kappa_min"])  # type: ignore[arg-type]
    # Soft: whipsaw HOLDs argue for treating lower κ as mixed → pull down.
    if hold_miss and kappas:
        kappa_hat = 0.5 * kappa_hat + 0.5 * (
            sum(_f(g["kappa"]) for g in voting  # type: ignore[misc]
                if g.get("label") in ("hold_whipsaw", "hold_missed_harvest")
                and _f(g.get("kappa")) is not None)
            / max(1, len(hold_miss)))

    # D_floor: mean weak-side D on successful TIGHTEN vs HOLD-balanced.
    # Approximate with |d_buy−d_sell| residual when TIGHTEN helped.
    d_floor_hat = PRIORS["d_floor"]
    tight_ok = [
        min(_f(g.get("d_buy")) or 0.0, _f(g.get("d_sell")) or 0.0)
        for g in voting
        if g.get("verdict") == TIGHTEN_WEAK
        and g.get("label") == "tighten_stopped_bleed"]
    if tight_ok:
        d_floor_hat = sum(tight_ok) / len(tight_ok)

    # Weight tilt: regret → trust rung/MFE over coh; correct Schelling
    # harvests → bump w_rung (discrete proof is the focal).
    w = {
        "w_coh": PRIORS["w_coh"],
        "w_mfe": PRIORS["w_mfe"],
        "w_rung": PRIORS["w_rung"],
        "w_age": PRIORS["w_age"],
        "w_mae": PRIORS["w_mae"],
    }
    n_regret = sum(1 for g in voting if g.get("label") == "harvest_regret")
    n_correct = sum(1 for g in voting if g.get("label") == "harvest_correct")
    n_schelling_ok = sum(
        1 for g in voting
        if g.get("label") == "harvest_correct" and g.get("schelling"))
    if n_regret + n_correct >= 4 and n_regret > n_correct:
        w["w_coh"] = PRIORS["w_coh"] - 0.05
        w["w_mfe"] = PRIORS["w_mfe"] + 0.03
        w["w_rung"] = PRIORS["w_rung"] + 0.02
    elif n_schelling_ok >= 3:
        w["w_rung"] = PRIORS["w_rung"] + 0.04
        w["w_coh"] = PRIORS["w_coh"] - 0.02
        w["w_mfe"] = PRIORS["w_mfe"] - 0.02
    elif n_correct > n_regret + 2:
        w["w_coh"] = PRIORS["w_coh"] + 0.02
        w["w_mfe"] = PRIORS["w_mfe"] - 0.02

    hat = {
        "kappa_min": float(kappa_hat),
        "delta_min": float(delta_hat),
        "d_floor": float(d_floor_hat),
        "age_min_s": PRIORS["age_min_s"],
        **w,
    }
    return hat, n


def resolve_params(
        artifact: dict | None,
        *,
        priors: dict[str, float] | None = None,
        min_n: int = DEFAULT_MIN_N,
        min_harvest_n: int = DEFAULT_MIN_HARVEST_N,
        min_hold_n: int = DEFAULT_MIN_HOLD_N,
        k: float = K_SHRINKAGE,
        enabled: bool = True,
) -> dict[str, Any]:
    """Merge artifact → clamped params. Kill/dark/low-n → priors.

    Requires n ≥ min_n AND enough harvest/hold grades so one mode cannot
    drag thresholds alone. Returns kappa_min/delta_min/d_floor/age_min_s/
    weights + meta {learned, n, source}.
    """
    base = dict(priors or PRIORS)
    meta = {"learned": False, "n": 0, "source": "prior",
            "n_harvest": 0, "n_hold": 0}
    if not enabled or not isinstance(artifact, dict):
        return {**{kk: _clamp(kk, float(base[kk])) for kk in PRIORS}, **{"_meta": meta}}

    n = int(_f(artifact.get("n")) or 0)
    n_harvest = int(_f(artifact.get("n_harvest")) or 0)
    if n_harvest <= 0:
        n_harvest = (int(_f(artifact.get("n_harvest_correct")) or 0)
                     + int(_f(artifact.get("n_harvest_regret")) or 0))
    n_hold = int(_f(artifact.get("n_hold")) or 0)
    if n_hold <= 0:
        n_hold = (int(_f(artifact.get("n_hold_whipsaw")) or 0)
                  + int(_f(artifact.get("n_hold_win")) or 0)
                  + int(_f(artifact.get("n_hold_quiet")) or 0)
                  + int(_f(artifact.get("n_hold_missed_harvest")) or 0)
                  + int(_f(artifact.get("n_hold_balanced")) or 0))
    meta["n"] = n
    meta["n_harvest"] = n_harvest
    meta["n_hold"] = n_hold
    if (n < int(min_n)
            or n_harvest < int(min_harvest_n)
            or n_hold < int(min_hold_n)):
        return {**{kk: _clamp(kk, float(base[kk])) for kk in PRIORS}, **{"_meta": meta}}

    out: dict[str, Any] = {}
    for key in PRIORS:
        prior_v = float(base[key])
        hat_v = _f(artifact.get(key))
        if hat_v is None:
            out[key] = _clamp(key, prior_v)
            continue
        out[key] = _clamp(key, shrink(hat_v, prior_v, n, k=k))
    meta["learned"] = True
    meta["source"] = "artifact"
    out["_meta"] = meta
    return out


def build_artifact(
        grades: list[dict],
        *,
        prior: dict[str, float] | None = None,
        k: float = K_SHRINKAGE,
        window_s: float = DEFAULT_WINDOW_S,
        now: float | None = None,
) -> dict[str, Any]:
    """Fold grades → publishable artifact (caller writes JSON)."""
    import time as _time
    ts = float(now if now is not None else _time.time())
    # Window filter when grades carry ts
    windowed = []
    for g in grades or []:
        gts = _f(g.get("ts"))
        if gts is not None and (ts - gts) > float(window_s):
            continue
        windowed.append(g)
    hat, n = propose_thresholds(windowed)
    base = dict(prior or PRIORS)
    params = {
        key: _clamp(key, shrink(hat[key], float(base[key]), n, k=k))
        for key in PRIORS
    }
    scores = [_f(g.get("score")) for g in windowed]
    scores_f = [s for s in scores if s is not None]
    return {
        "ts": ts,
        "n": n,
        "k": float(k),
        "window_s": float(window_s),
        "mean_score": (sum(scores_f) / len(scores_f)) if scores_f else None,
        "n_harvest_correct": sum(
            1 for g in windowed if g.get("label") == "harvest_correct"),
        "n_harvest_regret": sum(
            1 for g in windowed if g.get("label") == "harvest_regret"),
        "n_harvest": sum(
            1 for g in windowed
            if str(g.get("verdict") or "") == HARVEST_WEAK
            or str(g.get("label") or "").startswith("harvest_")),
        "n_hold_whipsaw": sum(
            1 for g in windowed if g.get("label") in (
                "hold_whipsaw", "hold_missed_harvest")),
        "n_hold_win": sum(
            1 for g in windowed if g.get("label") == "hold_win"),
        "n_hold": sum(
            1 for g in windowed
            if str(g.get("verdict") or "") == HOLD
            or str(g.get("label") or "").startswith("hold_")),
        **params,
        "hat": hat,
    }
