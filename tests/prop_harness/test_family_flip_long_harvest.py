"""Pins: family_flip §0.D + opposite_reload (real Vultr rows 2026-12-01).

Sources: Battle A (TSLA giveback→stopish mfe≈0.20; live specimen
mfe=0.32 / r_moved≈0.118 / MU+NBIS+META shorts) + Battle B trail
lock_frac=0.50. Never close on raw mfe alone.
"""

from __future__ import annotations

from prop_harness.brains import family_flip_long_harvest as fflh
from prop_harness.brains import opposite_reload as opreload
from prop_harness.config import PropConfig


NOW = 1_000_000.0


def _tsla_long(**kw):
    """Live specimen geometry (battle A/B open book)."""
    b = {
        "status": "open",
        "asset": "xyz:TSLA",
        "side": "buy",
        "opened_ts": NOW - 3069.0,
        "mfe_peak_r": 0.320,
        "mae_trough_r": -0.101,
        "entry_ref": "425.0",
        "stop_price": "414.148",
        "semantic_id": "prop-acct1-xyz:TSLA-1796142089368",
    }
    b.update(kw)
    return b


def _rotation_shorts(n: int = 3):
    """MU/NBIS/META — live concurrent rotation shorts (battle A §0)."""
    legs = [
        {"status": "open", "asset": "xyz:MU", "side": "sell"},
        {"status": "open", "asset": "xyz:NBIS", "side": "sell"},
        {"status": "open", "asset": "xyz:META", "side": "sell"},
    ]
    return legs[:max(0, n)]


class TestFamilyFlipLiveSpecimen:
    def test_giveback_close_live_tsla(self):
        # Heartbeat: mfe 0.320 − r_moved 0.118 = giveback 0.202 ≥ Y=0.15
        out = fflh.family_flip_long_verdict(
            True, _tsla_long(), _rotation_shorts(),
            live_r=0.118, now=NOW)
        assert out is not None
        assert out["action"] == fflh.ACTION_CLOSE
        assert out["reason"] == "family_flip_giveback_close"
        assert abs(out["giveback_r"] - 0.202) < 1e-9
        assert out["n_opp_shorts"] == 3
        sb = out["rotation_scoreboard"]
        assert sb["X_mfe"] == 0.20
        assert sb["Y_giveback"] == 0.15
        assert sb["Z_mae"] == -0.25
        assert sb["n_opp_min"] == 2
        assert sb["lock_frac"] == 0.50

    def test_historical_tsla_giveback_stopish(self):
        # Battle A: TSLA 2026-11-30 mfe≈0.1998 → close_r≈−0.151 while
        # NVDA/AMD shorts (n≥2) — giveback ≥0.15 → CLOSE.
        out = fflh.family_flip_long_verdict(
            True,
            _tsla_long(mfe_peak_r=0.200, mae_trough_r=-0.831,
                       opened_ts=NOW - 4000.0),
            [
                {"status": "open", "asset": "xyz:NVDA", "side": "sell"},
                {"status": "open", "asset": "xyz:AMD", "side": "sell"},
            ],
            live_r=-0.151, now=NOW)
        assert out is not None
        assert out["action"] == fflh.ACTION_CLOSE
        assert out["reason"] == "family_flip_giveback_close"

    def test_no_panic_mfe_alone_trails(self):
        # Proved hill, still near peak — TRAIL not CLOSE (A4 / CF bar).
        out = fflh.family_flip_long_verdict(
            True, _tsla_long(), _rotation_shorts(),
            live_r=0.300, now=NOW)
        assert out is not None
        assert out["action"] == fflh.ACTION_TRAIL
        assert out["reason"] == "family_flip_trail_lock"
        # lock 0.50 × 0.320 R; 1R = |425 − 414.148|
        assert out["trail_trigger"] is not None
        r_dist = abs(425.0 - 414.148)
        expect = 425.0 + 0.50 * 0.320 * r_dist
        assert abs(out["trail_trigger"] - expect) < 1e-6

    def test_single_opp_short_holds(self):
        # A2: n_opp < 2 → HOLD (no one-fire).
        assert fflh.family_flip_long_verdict(
            True, _tsla_long(), _rotation_shorts(1),
            live_r=0.118, now=NOW) is None

    def test_sub_hill_holds(self):
        assert fflh.family_flip_long_verdict(
            True, _tsla_long(mfe_peak_r=0.15), _rotation_shorts(),
            live_r=0.0, now=NOW) is None

    def test_young_holds(self):
        assert fflh.family_flip_long_verdict(
            True, _tsla_long(opened_ts=NOW - 100.0), _rotation_shorts(),
            live_r=0.0, now=NOW) is None

    def test_mae_backstop_close(self):
        # Z: mae ≤ −0.25 with mfe ≥ 0.10 even without giveback live_r.
        out = fflh.family_flip_long_verdict(
            True,
            _tsla_long(mfe_peak_r=0.12, mae_trough_r=-0.30),
            _rotation_shorts(),
            live_r=0.12, now=NOW)
        assert out is not None
        assert out["action"] == fflh.ACTION_CLOSE
        assert out["reason"] == "family_flip_mae_close"

    def test_kill_off(self):
        assert fflh.family_flip_long_verdict(
            False, _tsla_long(), _rotation_shorts(),
            live_r=0.0, now=NOW) is None

    def test_trail_kill_falls_to_hold_without_giveback(self):
        # Trail OFF + no giveback/MAE → HOLD (never blind close).
        assert fflh.family_flip_long_verdict(
            True, _tsla_long(), _rotation_shorts(),
            trail_enabled=False, live_r=0.300, now=NOW) is None

    def test_short_leg_never_fires(self):
        assert fflh.family_flip_long_verdict(
            True, _tsla_long(side="sell"), _rotation_shorts(),
            live_r=0.0, now=NOW) is None


class TestTrailLockTrigger:
    def test_long_lock_frac(self):
        trig = fflh.trail_lock_trigger("buy", 100.0, 90.0, 0.40, 0.50)
        # 1R=10; lock 0.20R → 102
        assert trig == 102.0

    def test_degenerate_none(self):
        assert fflh.trail_lock_trigger("buy", 100.0, 100.0, 0.4) is None
        assert fflh.trail_lock_trigger("buy", 100.0, 90.0, 0.0) is None


class TestOppositeReload:
    def _armed(self, **kw):
        row = {
            "asset": "xyz:TSLA",
            "side": "buy",
            "status": "closed_external",
            "closed_ts": NOW - 400.0,
            **opreload.arm_stamp(
                exit_mark=420.0, exit_ts=NOW - 400.0, exit_mfe=0.32,
                reason="family_flip_giveback_close"),
        }
        row.update(kw)
        return row

    def test_allows_after_gates(self):
        reason, detail = opreload.opposite_reload_verdict(
            True, [self._armed()], "TSLA", "buy", NOW,
            mark=410.0, atr=2.0, coherence=5.0, min_age_s=300.0)
        # age 400 ≥ 300; cheaper ok; coh ok → allow
        assert reason is None
        assert detail.get("allow") is True

    def test_blocks_until_age(self):
        row = self._armed()
        row.update(opreload.arm_stamp(
            exit_mark=420.0, exit_ts=NOW - 100.0, exit_mfe=0.32))
        row["closed_ts"] = NOW - 100.0
        reason, detail = opreload.opposite_reload_verdict(
            True, [row], "xyz:TSLA", "buy", NOW,
            mark=400.0, atr=2.0, coherence=5.0, min_age_s=300.0)
        assert reason == opreload.OPPOSITE_RELOAD_BLOCK
        assert detail["block"] == "age"

    def test_blocks_not_cheaper(self):
        reason, detail = opreload.opposite_reload_verdict(
            True, [self._armed()], "xyz:TSLA", "buy", NOW,
            mark=421.0, atr=2.0, coherence=5.0)
        assert reason == opreload.OPPOSITE_RELOAD_BLOCK
        assert detail["block"] == "not_cheaper"

    def test_blocks_low_coh(self):
        reason, detail = opreload.opposite_reload_verdict(
            True, [self._armed()], "xyz:TSLA", "buy", NOW,
            mark=400.0, atr=2.0, coherence=2.0, coh_min=3.5)
        assert reason == opreload.OPPOSITE_RELOAD_BLOCK
        assert detail["block"] == "coh"

    def test_kill_off_allows(self):
        assert opreload.opposite_reload_verdict(
            False, [self._armed()], "TSLA", "buy", NOW,
            mark=421.0, atr=2.0, coherence=2.0)[0] is None

    def test_normal_tp_without_arm_allows(self):
        row = {
            "asset": "xyz:TSLA", "side": "buy",
            "status": "closed_external", "closed_ts": NOW - 10.0,
            "realized_pnl_final": 12.0,
        }
        assert opreload.opposite_reload_verdict(
            True, [row], "TSLA", "buy", NOW,
            mark=421.0, atr=2.0, coherence=5.0)[0] is None


class TestConfigDefaultsOn:
    def test_family_flip_defaults(self):
        c = PropConfig()
        assert c.family_flip_long_harvest_enabled is True
        assert c.family_flip_long_trail_enabled is True
        assert c.family_flip_mfe_trail_min == 0.20
        assert c.family_flip_giveback_min_r == 0.15
        assert c.family_flip_mae_fire == -0.25
        assert c.family_flip_min_opp_shorts == 2
        assert c.family_flip_trail_lock_frac == 0.50
        assert c.opposite_reload_enabled is True

    def test_env_kills(self, monkeypatch):
        monkeypatch.setenv("PROP_ENABLED", "0")
        monkeypatch.setenv("PROP_FAMILY_FLIP_LONG_HARVEST", "0")
        monkeypatch.setenv("PROP_OPPOSITE_RELOAD", "0")
        c = PropConfig.from_env()
        assert c.family_flip_long_harvest_enabled is False
        assert c.opposite_reload_enabled is False

    def test_alias_kill_mfp_close_long(self, monkeypatch):
        monkeypatch.setenv("PROP_ENABLED", "0")
        monkeypatch.setenv("PROP_MFP_CLOSE_LONG_FAMILY_FLIP", "0")
        c = PropConfig.from_env()
        assert c.family_flip_long_harvest_enabled is False
