"""Floor-coh underwater retreat pins (2026-11-30)."""

from __future__ import annotations

from prop_harness.brains import coh_retreat as cr
from prop_harness.config import PropConfig


NOW = 100_000.0


def _open(**kw):
    b = {
        "status": "open",
        "asset": "xyz:NVDA",
        "side": "buy",
        "opened_ts": NOW - 900.0,
        "mae_trough_r": -0.50,
        "mfe_peak_r": 0.10,
        "coherence_at_entry": 3.5,
        "formation_unit": "park",
    }
    b.update(kw)
    return b


class TestCohRetreatVerdict:
    def test_park_deep_mae_harvests(self):
        out = cr.coh_retreat_verdict(True, _open(), now=NOW)
        assert out is not None
        assert out["reason"] == "coh_retreat_floor_mae"
        assert out["formation_unit"] == "park"

    def test_archer_same(self):
        out = cr.coh_retreat_verdict(
            True, _open(formation_unit="archer", side="sell"), now=NOW)
        assert out is not None

    def test_floor_coh_without_unit(self):
        out = cr.coh_retreat_verdict(
            True, _open(formation_unit="", coherence_at_entry=3.5), now=NOW)
        assert out is not None

    def test_giant_high_coh_kept(self):
        assert cr.coh_retreat_verdict(
            True, _open(formation_unit="giant", coherence_at_entry=7.0),
            now=NOW) is None

    def test_mae_not_deep_kept(self):
        assert cr.coh_retreat_verdict(
            True, _open(mae_trough_r=-0.20), now=NOW) is None

    def test_proved_mfe_kept(self):
        assert cr.coh_retreat_verdict(
            True, _open(mfe_peak_r=0.40), now=NOW) is None

    def test_young_kept(self):
        assert cr.coh_retreat_verdict(
            True, _open(opened_ts=NOW - 100.0), now=NOW) is None

    def test_kill_off(self):
        assert cr.coh_retreat_verdict(False, _open(), now=NOW) is None

    def test_fail_open_missing(self):
        assert cr.coh_retreat_verdict(True, None, now=NOW) is None
        b = _open()
        del b["mae_trough_r"]
        assert cr.coh_retreat_verdict(True, b, now=NOW) is None
        b2 = _open()
        del b2["mfe_peak_r"]
        assert cr.coh_retreat_verdict(True, b2, now=NOW) is None


class TestCohRetreatConfig:
    def test_defaults(self):
        c = PropConfig()
        assert c.coh_retreat_enabled is True
        assert c.coh_retreat_coh_max == 3.60
        assert c.coh_retreat_mae_deep_r == -0.40
        assert c.coh_retreat_mfe_weak_max == 0.25
        assert c.coh_retreat_age_min_s == 600.0

    def test_env_kill(self, monkeypatch):
        monkeypatch.setenv("PROP_ENABLED", "0")
        monkeypatch.setenv("PROP_COH_RETREAT", "0")
        c = PropConfig.from_env()
        assert c.coh_retreat_enabled is False
