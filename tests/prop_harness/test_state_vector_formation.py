"""Pins: heartbeat formation register (2026-11-22 $75-plan telemetry).

The _state_vector "formation" key publishes true_risk_open_usd (stamped
true_risk preferred, qty×|entry−stop| fallback, risk_usd last), rho_cap_usd
(ρ × headroom above the hard-zero floor), would_seat_day_cap_usd (nested
min of day budget / rho cap / headroom-above-floor), and the G1 portfolio
cap off the shared book_view plane. Publish-only; fail-open to Nones.
"""

from __future__ import annotations

from types import SimpleNamespace

from prop_harness.main import Harness

NOW = 1_800_000_000.0


def _harness(brackets, *, equity=5000.0, headroom=200.0, budget=75.0,
             committed=20.0, realized=-10.0, view=None):
    cfg = SimpleNamespace(
        book_view_enabled=view is not None,
        book_view_artifact=(True if view is not None else None),
        hard_zero_headroom_usd=30.0,
        rho_box=0.12,
        portfolio_risk_frac=0.01,
    )
    h = SimpleNamespace(
        config=cfg,
        drawdown=SimpleNamespace(
            snapshot={"headroom": headroom, "equity": equity,
                      "band": "ACTIVE", "breached": False},
            floor_usd=150.0),
        budget=SimpleNamespace(state=SimpleNamespace(
            realized=realized, budget=budget, committed=committed)),
        executor=SimpleNamespace(
            open_brackets=lambda: brackets,
            _cooloff_latches=lambda: {}),
        client=SimpleNamespace(account_id="me"),
        _post_loss_latches={},
        journal=None,
    )
    return h


def _state(h):
    return Harness._state_vector(h, NOW)


class TestFormationRegister:
    def test_true_risk_prefers_stamp_then_geometry(self):
        h = _harness([
            {"asset": "A", "side": "buy", "risk_usd": 10.0,
             "true_risk_usd": 25.0, "quantity": 99.0,
             "entry_ref": 1.0, "current_stop": 1.0},
            {"asset": "B", "side": "buy", "risk_usd": 999.0,
             "quantity": 2.0, "entry_ref": 100.0, "current_stop": 95.0},
        ])
        f = _state(h)["formation"]
        # 25.0 stamp + |2×(100−95)| = 10 → 35; risk_usd never consulted
        assert f["true_risk_open_usd"] == 35.0

    def test_true_risk_falls_back_to_risk_usd(self):
        h = _harness([{"asset": "A", "side": "buy", "risk_usd": 12.5}])
        assert _state(h)["formation"]["true_risk_open_usd"] == 12.5

    def test_true_risk_none_when_no_open(self):
        h = _harness([])
        assert _state(h)["formation"]["true_risk_open_usd"] is None

    def test_rho_cap_uses_headroom_above_hard_zero(self):
        h = _harness([])
        f = _state(h)["formation"]
        # 0.12 × (200 − 30)
        assert f["rho_cap_usd"] == 20.4

    def test_would_seat_day_cap_is_nested_min(self):
        h = _harness([])
        f = _state(h)["formation"]
        # min(day_budget 75, rho_cap 20.4, headroom-above-floor 170)
        assert f["would_seat_day_cap_usd"] == 20.4

    def test_rho_cap_binds_under_day_budget(self):
        h = _harness([], budget=10.0)
        f = _state(h)["formation"]
        assert f["would_seat_day_cap_usd"] == 10.0

    def test_portfolio_cap_from_own_equity_when_plane_dark(self):
        h = _harness([], view=None)
        f = _state(h)["formation"]
        assert f["portfolio_cap_usd"] == 50.0      # 1% × 5000 own only
        assert f["peers_counted"] == 0

    def test_fail_open_when_nothing_readable(self):
        h = _harness([], equity=None, headroom=None, budget=None,
                     committed=None, realized=None)
        f = _state(h)["formation"]
        assert f["true_risk_open_usd"] is None
        assert f["rho_cap_usd"] is None
        assert f["portfolio_cap_usd"] is None
