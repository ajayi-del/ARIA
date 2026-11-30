"""Venue-mark windowed trend z pins (MFP abort sense, 2026-11-30)."""

from __future__ import annotations

from prop_harness.brains import venue_trend_z as vtz
from prop_harness.config import PropConfig


def _hist_down(n: int = 25, base: float = 100.0, step: float = 0.5):
    """Newest-last mark hist with a late down move (opposes longs)."""
    pts = []
    p = base
    for i in range(n):
        # Quiet then crash on the last windows.
        if i > n - 6:
            p -= step * 3
        else:
            p += (0.05 if i % 2 == 0 else -0.04)
        pts.append((float(i), p))
    return pts


def _hist_up(n: int = 25, base: float = 100.0, step: float = 0.5):
    pts = []
    p = base
    for i in range(n):
        if i > n - 6:
            p += step * 3
        else:
            p += (0.05 if i % 2 == 0 else -0.04)
        pts.append((float(i), p))
    return pts


class TestTrendZ:
    def test_thin_hist_fail_open(self):
        assert vtz.trend_z([(0.0, 100.0)] * 5, window_n=10) is None
        assert vtz.trend_z(None, window_n=10) is None

    def test_hot_down_move(self):
        row = vtz.trend_z(_hist_down(), window_n=5, z_min=1.5, z_ref=3.0)
        assert row is not None
        assert row["dir"] == -1
        assert row["hot"] is True
        assert row["score"] > 0

    def test_hot_up_move(self):
        row = vtz.trend_z(_hist_up(), window_n=5, z_min=1.5, z_ref=3.0)
        assert row is not None
        assert row["dir"] == 1
        assert row["hot"] is True


class TestAbortVeto:
    def test_abort_opposes_long(self):
        row = {"active": True, "score": 0.9, "dir": -1, "z": -3.0,
               "move": -0.02}
        out = vtz.abort_check(row, "buy", threshold=0.75)
        assert out is not None and out["reason"] == "venue_trend_abort"

    def test_abort_same_dir_kept(self):
        row = {"active": True, "score": 0.9, "dir": 1, "z": 3.0}
        assert vtz.abort_check(row, "buy", threshold=0.75) is None

    def test_abort_below_threshold(self):
        row = {"active": True, "score": 0.5, "dir": -1, "z": -2.0}
        assert vtz.abort_check(row, "long", threshold=0.75) is None

    def test_abort_inactive(self):
        assert vtz.abort_check(
            {"active": False, "score": 0.9, "dir": -1}, "buy") is None
        assert vtz.abort_check(None, "buy") is None

    def test_veto_opposes_buy(self):
        row = {"active": True, "score": 0.9, "dir": -1, "z": -3.0}
        out = vtz.veto_check(row, "buy", threshold=0.75)
        assert out is not None and out["reason"] == "venue_trend_veto"

    def test_veto_agree_kept(self):
        row = {"active": True, "score": 0.9, "dir": -1, "z": -3.0}
        assert vtz.veto_check(row, "sell", threshold=0.75) is None


class TestVenueTrendConfig:
    def test_defaults(self):
        c = PropConfig()
        assert c.venue_trend_z_enabled is True
        assert c.venue_trend_abort_enabled is True
        assert c.venue_trend_window_n == 10
        assert c.venue_trend_abort_score == 0.75

    def test_env_kill(self, monkeypatch):
        monkeypatch.setenv("PROP_ENABLED", "0")
        monkeypatch.setenv("PROP_VENUE_TREND_Z", "0")
        monkeypatch.setenv("PROP_VENUE_TREND_ABORT", "0")
        c = PropConfig.from_env()
        assert c.venue_trend_z_enabled is False
        assert c.venue_trend_abort_enabled is False
