"""Pins: formation guardrails (2026-11-22 cross-sleeve $75/day plan).

G1 portfolio cap — per-trade risk ≤ frac × Σ fresh sleeve equity; dark
peers tighten, never loosen. G2 cluster cap — family×side ≤ 2 seats AND
≤ $100 aggregate open risk. G3 breaker — Σ fresh day_realized ≤ −250 →
admission stand-down. Kills: PROP_PORTFOLIO_RISK_GATE /
PROP_FORMATION_CLUSTER_CAP / PROP_FORMATION_BREAKER.
"""

from __future__ import annotations

from prop_harness.brains import formation_guard as fg
from prop_harness.config import PropConfig

NOW = 1_800_000_000.0


def _view(rows: dict) -> dict:
    return {"schema": 2, "sleeves": rows}


def _sleeve(ts, equity=None, realized=None, exposure=None):
    e = {"ts": ts, "exposure": exposure or []}
    if equity is not None:
        e["equity"] = equity
    if realized is not None:
        e["day_realized"] = realized
    return e


class TestPortfolioCap:
    def test_sums_fresh_peer_equity(self):
        v = _view({
            "me": _sleeve(NOW - 5, equity=5000.0),
            "peer": _sleeve(NOW - 5, equity=5000.0)})
        cap, d = fg.portfolio_cap_usd(v, "me", 5000.0, now=NOW)
        # own counted once (local), peer once → 1% × 10000
        assert cap == 100.0
        assert d["peers_counted"] == 1
        assert d["sum_equity"] == 10000.0

    def test_stale_peer_excluded_tightens(self):
        v = _view({
            "me": _sleeve(NOW - 5, equity=5000.0),
            "peer": _sleeve(NOW - 500, equity=90000.0)})
        cap, d = fg.portfolio_cap_usd(v, "me", 5000.0, now=NOW)
        assert cap == 50.0            # fail-closed direction
        assert d["peers_counted"] == 0
        assert d["peers_fresh"] == 0

    def test_peer_without_equity_key_skipped(self):
        # pre-G1 peer code publishes no equity → not counted, not dark
        v = _view({
            "me": _sleeve(NOW - 5, equity=5000.0),
            "peer": _sleeve(NOW - 5)})
        cap, d = fg.portfolio_cap_usd(v, "me", 5000.0, now=NOW)
        assert cap == 50.0
        assert d["peers_fresh"] == 1
        assert d["peers_counted"] == 0

    def test_garbage_view_own_equity_only(self):
        cap, d = fg.portfolio_cap_usd(None, "me", 5000.0, now=NOW)
        assert cap == 50.0
        cap2, _ = fg.portfolio_cap_usd({"junk": 1}, "me", 5000.0, now=NOW)
        assert cap2 == 50.0

    def test_nothing_readable_returns_none(self):
        cap, _ = fg.portfolio_cap_usd(None, "me", None, now=NOW)
        assert cap is None

    def test_frac_zero_unbinds(self):
        cap, _ = fg.portfolio_cap_usd(None, "me", 5000.0, frac=0.0,
                                      now=NOW)
        assert cap is None


class TestBreaker:
    def test_fires_at_threshold(self):
        v = _view({
            "me": _sleeve(NOW - 5, realized=-200.0),
            "peer": _sleeve(NOW - 5, realized=-60.0)})
        active, d = fg.breaker_active(v, "me", -200.0, now=NOW)
        assert active is True
        assert d["sum_day_realized"] == -260.0
        assert d["reporting"] == 2

    def test_quiet_above_threshold(self):
        v = _view({
            "me": _sleeve(NOW - 5, realized=-200.0),
            "peer": _sleeve(NOW - 5, realized=-40.0)})
        active, _ = fg.breaker_active(v, "me", -200.0, now=NOW)
        assert active is False

    def test_stale_peer_excluded(self):
        v = _view({"peer": _sleeve(NOW - 500, realized=-999.0)})
        active, d = fg.breaker_active(v, "me", -10.0, now=NOW)
        assert active is False
        assert d["sum_day_realized"] == -10.0

    def test_peer_without_key_skipped(self):
        v = _view({"peer": _sleeve(NOW - 5)})
        active, d = fg.breaker_active(v, "me", -100.0, now=NOW)
        assert active is False
        assert d["reporting"] == 1

    def test_broken_plane_fails_open(self):
        active, d = fg.breaker_active(None, "me", None, now=NOW)
        assert active is False
        assert d["reporting"] == 0

    def test_own_alone_can_fire(self):
        active, _ = fg.breaker_active(None, "me", -300.0, now=NOW)
        assert active is True


class TestClusterCap:
    def _exp(self, family, side, risk):
        return [{"family": family, "side": side, "risk_usd": risk}]

    def test_clear_when_alone(self):
        v = _view({"peer": _sleeve(NOW - 5, exposure=self._exp(
            "large_alt", "sell", 30.0))})
        assert fg.cluster_verdict(v, "me", "large_alt", "sell", 20.0,
                                  now=NOW) is None

    def test_third_seat_refused(self):
        v = _view({
            "p1": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "sell", 10.0)),
            "p2": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "sell", 10.0))})
        d = fg.cluster_verdict(v, "me", "large_alt", "sell", 10.0, now=NOW)
        assert d is not None and d["reason"] == "cluster_seats"
        assert d["seats"] == ["p1", "p2"]

    def test_own_seat_reentry_not_a_new_seat(self):
        v = _view({
            "me": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "sell", 10.0)),
            "p1": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "sell", 10.0))})
        assert fg.cluster_verdict(v, "me", "large_alt", "sell", 10.0,
                                  now=NOW) is None

    def test_risk_cap_refused(self):
        v = _view({
            "me": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "sell", 60.0)),
            "p1": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "sell", 30.0))})
        d = fg.cluster_verdict(v, "me", "large_alt", "sell", 15.0,
                               now=NOW)
        assert d is not None and d["reason"] == "cluster_risk"
        assert d["cluster_risk_usd"] == 90.0

    def test_opposite_side_not_a_cluster(self):
        v = _view({
            "p1": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "buy", 90.0)),
            "p2": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "buy", 90.0))})
        assert fg.cluster_verdict(v, "me", "large_alt", "sell", 50.0,
                                  now=NOW) is None

    def test_other_family_not_a_cluster(self):
        v = _view({
            "p1": _sleeve(NOW - 5, exposure=self._exp(
                "index", "sell", 90.0)),
            "p2": _sleeve(NOW - 5, exposure=self._exp(
                "index", "sell", 90.0))})
        assert fg.cluster_verdict(v, "me", "large_alt", "sell", 50.0,
                                  now=NOW) is None

    def test_stale_rows_ignored(self):
        v = _view({
            "p1": _sleeve(NOW - 500, exposure=self._exp(
                "large_alt", "sell", 90.0)),
            "p2": _sleeve(NOW - 500, exposure=self._exp(
                "large_alt", "sell", 90.0))})
        assert fg.cluster_verdict(v, "me", "large_alt", "sell", 50.0,
                                  now=NOW) is None

    def test_intent_rows_ignored(self):
        v = _view({
            "p1": _sleeve(NOW - 5, exposure=[
                {"asset": "ANT", "side": "sell", "intent": True,
                 "ts": NOW - 5}]),
            "p2": _sleeve(NOW - 5, exposure=[
                {"asset": "ANT", "side": "sell", "intent": True,
                 "ts": NOW - 5}])})
        assert fg.cluster_verdict(v, "me", "equity_auto", "sell", 50.0,
                                  now=NOW) is None

    def test_fail_open_on_garbage(self):
        assert fg.cluster_verdict(None, "me", "large_alt", "sell", 50.0,
                                  now=NOW) is None
        assert fg.cluster_verdict(_view({}), "me", None, "sell", 50.0,
                                  now=NOW) is None
        assert fg.cluster_verdict(_view({}), "me", "large_alt", "hold",
                                  50.0, now=NOW) is None
        assert fg.cluster_verdict(_view({}), "me", "large_alt", "sell",
                                  0.0, now=NOW) is None

    def test_long_short_spellings_normalized(self):
        v = _view({
            "p1": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "long", 10.0)),
            "p2": _sleeve(NOW - 5, exposure=self._exp(
                "large_alt", "long", 10.0))})
        d = fg.cluster_verdict(v, "me", "large_alt", "buy", 10.0,
                               now=NOW)
        assert d is not None and d["reason"] == "cluster_seats"


class TestConfigBinds:
    def test_defaults(self):
        cfg = PropConfig()
        assert cfg.portfolio_risk_gate_enabled is True
        assert cfg.portfolio_risk_frac == 0.01
        assert cfg.formation_cluster_cap_enabled is True
        assert cfg.formation_cluster_max_risk_usd == 100.0
        assert cfg.formation_cluster_max_seats == 2
        assert cfg.formation_breaker_enabled is True
        assert cfg.formation_breaker_threshold_usd == -250.0

    def test_env_binds(self, monkeypatch, tmp_path):
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        monkeypatch.setenv("PROP_PORTFOLIO_RISK_FRAC", "0.02")
        monkeypatch.setenv("PROP_FORMATION_CLUSTER_MAX_RISK_USD", "150")
        monkeypatch.setenv("PROP_FORMATION_BREAKER_THRESHOLD_USD", "-300")
        cfg = PropConfig.from_env()
        assert cfg.portfolio_risk_frac == 0.02
        assert cfg.formation_cluster_max_risk_usd == 150.0
        assert cfg.formation_breaker_threshold_usd == -300.0
        monkeypatch.setenv("PROP_PORTFOLIO_RISK_GATE", "0")
        monkeypatch.setenv("PROP_FORMATION_CLUSTER_CAP", "0")
        monkeypatch.setenv("PROP_FORMATION_BREAKER", "0")
        cfg = PropConfig.from_env()
        assert cfg.portfolio_risk_gate_enabled is False
        assert cfg.formation_cluster_cap_enabled is False
        assert cfg.formation_breaker_enabled is False
