"""Park/archer stricter time-stop MFE floor (2026-11-30)."""

from __future__ import annotations

from prop_harness.brains.time_stop import (
    effective_mfe_floor, time_stop_verdict)
from prop_harness.config import PropConfig


NOW = 50_000.0


def _open(unit, mfe, age=20_000.0):
    return {
        "status": "open",
        "asset": "xyz:SPCX",
        "side": "sell",
        "opened_ts": NOW - age,
        "mfe_peak_r": mfe,
        "formation_unit": unit,
    }


class TestParkMfeFloor:
    def test_effective_floor_park_stricter(self):
        assert effective_mfe_floor(
            {"formation_unit": "park"}, 0.25, 0.50) == 0.50
        assert effective_mfe_floor(
            {"formation_unit": "archer"}, 0.25, 0.50) == 0.50
        assert effective_mfe_floor(
            {"formation_unit": "giant"}, 0.25, 0.50) == 0.25
        assert effective_mfe_floor({}, 0.25, 0.50) == 0.25

    def test_park_0_33_reaped_not_hall_pass(self):
        # SPCX class: mfe 0.33 exempt under 0.25 floor → 16h hall pass.
        out = time_stop_verdict(
            _open("park", 0.33), now=NOW,
            mfe_floor_r=0.25, park_mfe_floor_r=0.50)
        assert out is not None
        assert out["mfe_floor_r"] == 0.50
        assert out["reason"] == "time_stop_dead_hold"

    def test_park_above_park_floor_exempt(self):
        assert time_stop_verdict(
            _open("park", 0.55), now=NOW,
            mfe_floor_r=0.25, park_mfe_floor_r=0.50) is None

    def test_giant_legacy_0_25_exempt(self):
        assert time_stop_verdict(
            _open("giant", 0.30), now=NOW,
            mfe_floor_r=0.25, park_mfe_floor_r=0.50) is None

    def test_config_default(self):
        c = PropConfig()
        assert c.time_stop_park_mfe_floor_r == 0.50

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv("PROP_ENABLED", "0")
        monkeypatch.setenv("PROP_TIME_STOP_PARK_MFE_FLOOR_R", "0.40")
        c = PropConfig.from_env()
        assert c.time_stop_park_mfe_floor_r == 0.40
