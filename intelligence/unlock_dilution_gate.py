"""Unlock-dilution gate (intelligence department, 2026-12-19, W9-A1 re-scope).

A1 was re-scoped on live probe evidence: SoSoValue token-economics carries
NO dated unlock events on this plan (token_unlock null, timeline undated —
TIA 1016 identical rows). The gate therefore rides the EXISTING DeFiLlama
unlock plane (data/unlock_feed.py → logs/unlock_schedule.json: dated
unlock_ts + pct_supply, verified live 2026-12-19 — AVAX 0.38% 2026-01,
SUI/ENA/ONDO rows fresh). One register, one reader; no duplicate plane.

Doctrine (Governor 2026-12-19, "all live in max 24 hours — we lose too
much to shadow builds"): LIVE entry refusal for LONGS into an imminent
dilution cliff — the unlock dumps new supply on the bid; longing the cliff
is buying the sell wall. Shorts pass (dilution is their friend; refusing
them would suppress evidence in the RIGHT direction). The refusal is
logged signal_rejected_unlock_dilution → shadow gate "unlock_dilution"
scores the veto counterfactually from birth (Aronson: the data argues for
keeping or killing it, not the narrative).

Kill switch: unlock_dilution_gate_enabled=False = pre-module bit-for-bit
(zero refusals, zero events).
"""
from __future__ import annotations


def unlock_dilution_verdict(upcoming, side: str,
                            window_hours: float = 72.0,
                            min_pct_supply: float = 0.5) -> dict:
    """Pure brain. `upcoming` = data/unlock_feed.UnlockFeed.upcoming() row
    ({unlock_ts, days_to_unlock, pct_supply, amount_usd, unlock_type}) or
    None. Suppresses LONGS when the unlock lands inside the forward window
    with pct_supply at/above the materiality floor. All other cases pass —
    including shorts (dilution favors them), missing data, and stale rows
    (days_to_unlock negative = the cliff already printed; the initial dump
    is in the tape, the forward risk has cleared).

    Returns {"suppress": bool, "reason": str, "days_to_unlock": float|None,
    "pct_supply": float|None}. Never raises on malformed input — a gate
    that cannot read its evidence MUST fail open (missing register =
    abstain, same as every ARIA plane)."""
    out = {"suppress": False, "reason": "no_unlock",
           "days_to_unlock": None, "pct_supply": None}
    if str(side).lower() not in ("long", "buy"):
        out["reason"] = "not_long"
        return out
    if not isinstance(upcoming, dict):
        return out
    try:
        days = float(upcoming.get("days_to_unlock"))
        pct = float(upcoming.get("pct_supply"))
    except (TypeError, ValueError):
        return out
    out["days_to_unlock"] = days
    out["pct_supply"] = pct
    if days < 0:
        out["reason"] = "unlock_passed"
        return out
    if days * 24.0 > float(window_hours):
        out["reason"] = "outside_window"
        return out
    if pct < float(min_pct_supply):
        out["reason"] = "below_materiality"
        return out
    out["suppress"] = True
    out["reason"] = "dilution_cliff"
    return out
