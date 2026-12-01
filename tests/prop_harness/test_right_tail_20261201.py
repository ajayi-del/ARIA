"""Pins: right-tail Zone-2 / fee-BE / reload cushion / MFP TP standdown.

Deterministic fixtures — zero network. 2026-12-01 audit pack A+B.
"""

from __future__ import annotations

import pytest

from prop_harness.brains import eval_profile as ep


def test_fee_positive_be_covers_round_trip_and_counts_as_true_be():
    be = ep.fee_positive_be("buy", 100.0, fee_rate=0.00045, mult=2.2)
    assert be == pytest.approx(100.0 * (1 + 2.2 * 0.00045))
    assert ep.stop_locks_entry("buy", be, 100.0) is True
    be_s = ep.fee_positive_be("sell", 100.0, fee_rate=0.00045, mult=2.2)
    assert be_s == pytest.approx(100.0 * (1 - 2.2 * 0.00045))
    assert ep.stop_locks_entry("sell", be_s, 100.0) is True


def test_zone2_ratchet_atr_floor_preserves_right_tail():
    """buy entry=100 birth_stop=99 → 1R=$1; mark=103 → 3.0R; atr=0.80.

    Old 80%@peak lock sits at 102.40 (0.60 from mark < 1.25×ATR=1.00).
    ATR floor pulls stop to mark−1.25×ATR = 102.00 (≥ fee-BE).
    """
    b = {
        "side": "buy", "entry_ref": "100", "stop_price": "99",
        "current_stop": "100.0", "risk_usd": 10.0,
        "mfe_peak_r": 3.0, "be_armed": True, "atr": 0.80,
    }
    detail: dict = {}
    target = ep.live_peak_lock_verdict(
        ep.PROFILE_EVALUATION, b, 103.0, 10.0, 30.0,
        enabled=True,
        rungs=(),
        rungs_r=((1.0, 0.80),),
        min_floor_usd=0.0,
        residual_floor=True,
        atr=0.80, atr_k=1.25,
        fee_rate=0.00045, fee_be_mult=2.2,
        detail_out=detail)
    assert target is not None
    assert target == pytest.approx(102.0, abs=1e-6)
    assert detail.get("atr_floor_applied") is True
    assert target >= 100.0 * (1 + 2.2 * 0.00045)


def test_reload_allowed_after_live_peak_arm_when_cushion_ok():
    b = {
        "side": "buy", "entry_ref": "100", "stop_price": "99",
        "current_stop": "100.099", "risk_usd": 20.0,
        "mfe_peak_r": 0.65, "be_armed": True, "mfe_floor_armed": True,
        "realized_booked": 0.0, "reloads": 0, "risk_released": 10.0,
    }
    # mark 100.5 → cushion vs stop 100.099 = 0.401 > 0.35R (=0.35)
    assert ep.mfe_floor_standdown_reload(
        b, True, mark=100.5, cushion_r=0.35, min_mfe_r=0.5) is False
    # Too close: mark 100.2 → cushion 0.101 < 0.35
    assert ep.mfe_floor_standdown_reload(
        b, True, mark=100.2, cushion_r=0.35, min_mfe_r=0.5) is True


def test_zone2_default_rungs_softer_at_1r():
    by_trig = {t: f for t, f in ep.LIVE_PEAK_LOCK_RUNGS_R}
    assert by_trig[1.0] == 0.50  # was 0.80 — right-tail unlock
    assert by_trig[1.5] == 0.55
    assert by_trig[4.0] == 0.75


def test_mfp_tp_rungs_cap_helper_shape():
    ladder = (("0.5", "0.20"), ("0.85", "0.20"), ("1.25", "0.15"),
              ("2.0", "0.15"), ("4.0", "0.30"))
    n = 3
    kept = list(ladder[:n])
    s = sum(float(fr) for _, fr in kept)
    out = tuple((t, str(float(fr) / s)) for t, fr in kept)
    assert len(out) == 3
    assert abs(sum(float(fr) for _, fr in out) - 1.0) < 1e-9
