"""Pins for intelligence/unlock_dilution_gate.py (W9-A1 re-scope, LIVE).

Doctrine pinned: longs into an imminent dilution cliff are suppressed;
shorts pass; missing/malformed/stale evidence fails OPEN; thresholds bind
inclusively at the window edge and pct floor.
"""
from intelligence.unlock_dilution_gate import unlock_dilution_verdict


def _up(days=1.0, pct=1.2):
    return {"unlock_ts": 1_797_600_000 + days * 86400,
            "days_to_unlock": days, "pct_supply": pct,
            "amount_usd": 10_000_000.0, "unlock_type": "cliff"}


def test_long_inside_window_above_floor_suppressed():
    v = unlock_dilution_verdict(_up(days=1.0, pct=1.2), "long")
    assert v["suppress"] is True and v["reason"] == "dilution_cliff"
    assert v["days_to_unlock"] == 1.0 and v["pct_supply"] == 1.2


def test_short_never_suppressed():
    v = unlock_dilution_verdict(_up(days=0.1, pct=50.0), "short")
    assert v["suppress"] is False and v["reason"] == "not_long"


def test_outside_window_passes():
    v = unlock_dilution_verdict(_up(days=4.0, pct=5.0), "long",
                                window_hours=72.0)
    assert v["suppress"] is False and v["reason"] == "outside_window"


def test_below_materiality_passes():
    v = unlock_dilution_verdict(_up(days=1.0, pct=0.3), "long",
                                min_pct_supply=0.5)
    assert v["suppress"] is False and v["reason"] == "below_materiality"


def test_passed_unlock_fails_open():
    v = unlock_dilution_verdict(_up(days=-0.5, pct=9.0), "long")
    assert v["suppress"] is False and v["reason"] == "unlock_passed"


def test_missing_or_malformed_fails_open():
    assert unlock_dilution_verdict(None, "long")["suppress"] is False
    assert unlock_dilution_verdict({}, "long")["suppress"] is False
    assert unlock_dilution_verdict({"days_to_unlock": "x"}, "long")[
        "suppress"] is False


def test_window_and_floor_are_inclusive():
    assert unlock_dilution_verdict(_up(days=3.0, pct=0.5), "long",
                                   window_hours=72.0,
                                   min_pct_supply=0.5)["suppress"] is True
