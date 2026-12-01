"""Pins for basket TP / R_GREEN_LOCK / MBA strong_legs / TP oversize helpers."""

from __future__ import annotations

from decimal import Decimal

import pytest

from prop_harness.brains import harvest_basket_tp as hbt
from prop_harness.brains import mixed_book_arbiter as mba
from prop_harness.brains import mixed_book_learn as mbl
from prop_harness.brains import portfolio_rungs as prung
from prop_harness.brains.mixed_book_arbiter import HARVEST_WEAK, HOLD


NOW = 1_800_000_000.0


def test_harvest_basket_tp_triggers_on_cluster_giveback_not_singleton():
    legs = [
        {"asset": "xyz:NVDA", "side": "buy", "status": "open",
         "risk_usd": 20.0, "risk_released": 0.0, "last_upnl": 18.0,
         "semantic_id": "nvda"},
        {"asset": "xyz:AVGO", "side": "buy", "status": "open",
         "risk_usd": 20.0, "risk_released": 0.0, "last_upnl": 18.0,
         "semantic_id": "avgo"},
    ]
    st: dict = {}
    # First tick: peak 18/20 = 0.9R — below min_peak 1.0 → no fire
    assert hbt.harvest_basket_verdict(True, legs, state=st, min_peak_r=1.0) == []
    # Raise peak to 1.5R
    for leg in legs:
        leg["last_upnl"] = 30.0  # 30/20 = 1.5R each → basket 1.5
    hbt.harvest_basket_verdict(True, legs, state=st, min_peak_r=1.0)
    assert st["peaks"]["equity_semis|buy"] == pytest.approx(1.5)
    # Giveback to 0.90R (<= 0.65*1.5=0.975)
    for leg in legs:
        leg["last_upnl"] = 18.0
    out = hbt.harvest_basket_verdict(
        True, legs, state=st, giveback_frac=0.65, min_peak_r=1.0)
    assert len(out) == 1
    assert out[0]["n_legs"] == 2
    assert out[0]["upnl_r"] == pytest.approx(0.9)
    # Singleton ignored
    solo = [legs[0]]
    assert hbt.harvest_basket_verdict(True, solo, state={}, min_peak_r=0.1) == []


def test_r_green_lock_intraday_giveback_rail():
    st: dict = {}
    # Peak to +65 (>= 1.5*40=60)
    assert prung.r_green_lock_verdict(
        day_budget=40.0, day_realized=65.0, open_upnl=0.0, state=st) is None
    assert st["day_peak_pnl"] == pytest.approx(65.0)
    # Drop to +35 (< 0.60*65=39)
    v = prung.r_green_lock_verdict(
        day_budget=40.0, day_realized=35.0, open_upnl=0.0, state=st)
    assert v is not None
    assert v["reason"] == prung.R_GREEN_LOCK


def test_company_portfolio_rung_steps_down_before_g3_breaker():
    v = prung.company_portfolio_rung_verdict(company_realized=-180.0)
    assert v is not None
    assert v["size_mult"] == pytest.approx(0.50)
    assert v["require_coh_big"] is True
    assert v["g3_breaker"] is False


def test_mba_strong_legs_and_hold_win_not_whipsaw():
    buy = {"asset": "xyz:INTC", "side": "buy", "coherence_at_entry": 6.0,
           "mfe_peak_r": 1.2, "mae_trough_r": -0.05, "risk_usd": 10.0,
           "opened_ts": NOW - 1200, "status": "open", "semantic_id": "b1"}
    sell = {"asset": "xyz:AMD", "side": "sell", "coherence_at_entry": 3.0,
            "mfe_peak_r": 0.05, "mae_trough_r": -0.2, "risk_usd": 10.0,
            "opened_ts": NOW - 1100, "status": "open", "semantic_id": "s1"}
    vs = mba.mixed_book_verdict(True, [buy, sell], now=NOW, delta_min=0.05)
    assert len(vs) == 1
    assert "strong_legs" in vs[0]
    assert vs[0]["strong_legs"]
    g = mbl.grade_episode(
        {"verdict": HOLD, "strong_rung_tier": 2, "weak_rung_tier": 0},
        strong_pnl=10.0, whipsaw_cost=None)
    assert g["label"] == "hold_win"
    g2 = mbl.grade_episode(
        {"verdict": HARVEST_WEAK, "strong_rung_tier": 2, "weak_rung_tier": 0},
        strong_pnl=5.0, weak_pnl=-1.0)
    assert g2["label"] == "harvest_correct"


def test_resolve_params_needs_harvest_and_hold_evidence():
    art = {"n": 25, "n_harvest": 2, "n_hold": 10, "delta_min": 0.05}
    p = mbl.resolve_params(art, min_n=20, min_harvest_n=5, min_hold_n=5)
    assert p["_meta"]["learned"] is False
    art2 = {"n": 25, "n_harvest": 6, "n_hold": 6, "delta_min": 0.05}
    p2 = mbl.resolve_params(art2, min_n=20, min_harvest_n=5, min_hold_n=5)
    assert p2["_meta"]["learned"] is True
