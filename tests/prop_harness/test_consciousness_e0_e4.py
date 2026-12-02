"""Consciousness E0–E4 + Case A OPTIMIZE + ATS-379 pins (2026-12-01).

Doctrine: trend=z weather; emotion=policy(z+risk→act+latch);
venue_trend_abort=fear; lifecycle=amygdala hysteresis.
Case A tape: first-tick massacre of megacap/semi shorts — TRIGGER journal,
EXPANSION aborts, EXHAUSTION+family refractory block serial re-shorts.

ATS-379: n_eff + posterior + materiality; H0→H1→H2→H4; trend_phase_stats.
ATS-380 ACCEPT LIVE: actuate defaults True (no shadow gate).
"""

from __future__ import annotations

from prop_harness.brains import arbiter_edge as aedge
from prop_harness.brains import mixed_book_arbiter as mba
from prop_harness.brains import venue_trend_z as vtz
from prop_harness.config import PropConfig


NOW = 1_000_000.0


def _hot_up(score: float = 0.9, z: float = 3.0):
    return {"active": True, "hot": True, "score": score, "dir": 1,
            "z": z, "move": 0.02}


def _hot_down(score: float = 0.9, z: float = -3.0):
    return {"active": True, "hot": True, "score": score, "dir": -1,
            "z": z, "move": -0.02}


class TestLifecycleCaseA:
    """Case A: stop first-tick massacre; keep honest EXPANSION aborts."""

    def test_tick1_trigger_not_armed(self):
        st = vtz.lifecycle_step(None, _hot_up(), NOW, expansion_ticks=2)
        assert st["phase"] == vtz.PHASE_TRIGGER
        assert vtz.abort_armed(st, True) is False

    def test_tick2_expansion_arms_abort(self):
        s1 = vtz.lifecycle_step(None, _hot_up(), NOW, expansion_ticks=2)
        s2 = vtz.lifecycle_step(s1, _hot_up(z=3.2), NOW + 5,
                                expansion_ticks=2)
        assert s2["phase"] == vtz.PHASE_EXPANSION
        assert vtz.abort_armed(s2, True) is True
        ab = vtz.abort_check(_hot_up(), "sell", threshold=0.75)
        assert ab is not None and ab["reason"] == "venue_trend_abort"

    def test_committed_jumps_exhaustion(self):
        s1 = vtz.lifecycle_step(None, _hot_up(), NOW, expansion_ticks=2)
        s2 = vtz.lifecycle_step(s1, _hot_up(), NOW + 5, expansion_ticks=2)
        s3 = vtz.lifecycle_step(s2, _hot_up(), NOW + 10, committed=True)
        assert s3["phase"] == vtz.PHASE_EXHAUSTION
        assert s3.get("committed") is True

    def test_exhaustion_blocks_serial_short_reentry(self):
        st = {"phase": vtz.PHASE_EXHAUSTION, "dir": 1}
        blk = vtz.exhaustion_reentry_block(st, "sell")
        assert blk is not None
        assert blk["reason"] == "trend_exhaustion_block"
        assert vtz.exhaustion_reentry_block(st, "buy") is None

    def test_family_refractory_blocks_cross_asset_megacap(self):
        cool = vtz.family_refractory_arm(
            None, "equity_megacap", 1, NOW, ttl_s=600.0)
        blk = vtz.family_refractory_block(
            cool, "equity_megacap", "sell", NOW + 10)
        assert blk is not None
        assert blk["reason"] == "trend_family_refractory"
        assert vtz.family_refractory_block(
            cool, "equity_megacap", "buy", NOW + 10) is None
        assert vtz.family_refractory_block(
            cool, "equity_megacap", "sell", NOW + 700) is None

    def test_lifecycle_off_always_armed(self):
        st = vtz.lifecycle_step(None, _hot_up(), NOW, expansion_ticks=2)
        assert vtz.abort_armed(st, False) is True

    def test_persist_roundtrip_no_amnesia(self):
        hist = {"xyz:META": [(NOW - 10, 100.0), (NOW, 101.0)]}
        phases = {"xyz:META": {"phase": vtz.PHASE_EXPANSION, "dir": 1}}
        cool = {"equity_megacap|1": NOW + 600}
        blob = vtz.dump_persist(hist, phases, cool, now=NOW)
        h2, p2, c2 = vtz.load_persist(blob)
        assert "xyz:META" in h2 and len(h2["xyz:META"]) == 2
        assert p2["xyz:META"]["phase"] == vtz.PHASE_EXPANSION
        assert c2["equity_megacap|1"] == NOW + 600


class TestArbiterEdgeSeatLocal:
    """Stock cortex dark — seat phase grain still learns from fills."""

    def _close(self, fam, side, pnl, phase="EXPANSION", **kw):
        row = {
            "family": fam, "side": side,
            "realized_pnl_final": pnl,
            "closed_ts": NOW - 100,
            "trend_phase_at_entry": phase,
            "risk_usd": 6.0,
        }
        row.update(kw)
        return row

    def test_seat_grain_vetoes_megacap_sell_expansion(self):
        rows = [self._close("equity_megacap", "sell", -10.0)
                for _ in range(6)]
        stats = aedge.build_edge_stats(rows, now=NOW, min_n=5)
        key = aedge.grain_key_seat(
            "equity_megacap", "sell", "EXPANSION")
        cell = stats[key]
        assert cell["veto"] is True
        assert cell["n_eff"] >= 5.0
        assert cell["posterior"] >= aedge.DEFAULT_POSTERIOR_MIN
        assert cell["shrunk_net_r"] is not None and cell["shrunk_net_r"] < 0
        art = aedge.make_artifact(stats, now=NOW)
        assert art["schema"] == aedge.SCHEMA == 2
        v = aedge.veto_for_candidate(
            art, family="equity_megacap", side="sell",
            trend_phase="EXPANSION", now=NOW)
        assert v is not None
        assert v["hierarchy"] == "H1_seat"

    def test_dark_cortex_no_tier_grain(self):
        rows = [self._close("equity_megacap", "sell", -5.0)
                for _ in range(6)]
        stats = aedge.build_edge_stats(rows, now=NOW, min_n=5)
        assert aedge.grain_key_cortex(None, None, "sell") is None
        assert not any(k.startswith("tier:") for k in stats)

    def test_cortex_grain_when_stamped(self):
        rows = [self._close(
            "equity_semis", "sell", -8.0,
            dominant_tier="microstructure", regime="TREND")
            for _ in range(6)]
        stats = aedge.build_edge_stats(rows, now=NOW, min_n=5)
        ck = aedge.grain_key_cortex(
            "microstructure", "TREND", "sell")
        assert ck in stats and stats[ck]["veto"] is True

    def test_fail_open_stale_artifact(self):
        art = aedge.make_artifact({"x": {"veto": True}}, now=NOW - 99999)
        assert aedge.veto_for_candidate(
            art, family="equity_megacap", side="sell",
            trend_phase="EXPANSION", now=NOW) is None

    def test_h0_parent_precedes_h1(self):
        rows = [self._close("equity_megacap", "sell", -10.0)
                for _ in range(6)]
        seat = aedge.make_artifact(
            aedge.build_edge_stats(rows, now=NOW, min_n=5), now=NOW)
        parent = {
            "ts": NOW,
            "stats": {
                "equity_megacap|sell": {
                    "veto": True, "n": 20, "expectancy": -2.0,
                },
            },
        }
        v = aedge.veto_for_candidate(
            seat, family="equity_megacap", side="sell",
            trend_phase="EXPANSION", now=NOW,
            loss_veto_artifact=parent)
        assert v is not None
        assert v["hierarchy"] == "H0_loss_veto"

    def test_phase_stats_h4_rollups(self):
        rows = [self._close("equity_megacap", "sell", -12.0)
                for _ in range(6)]
        pstats = aedge.build_phase_stats(rows, now=NOW, min_n=5)
        pk = aedge.grain_key_phase("sell", "EXPANSION")
        assert pk in pstats and pstats[pk]["veto"] is True
        part = aedge.make_artifact(pstats, now=NOW, grain="phase_side")
        v = aedge.veto_for_candidate(
            None, family="equity_megacap", side="sell",
            trend_phase="EXPANSION", now=NOW,
            phase_stats_artifact=part)
        assert v is not None
        assert v["hierarchy"] == "H4_phase"

    def test_immaterial_suppresses_veto(self):
        # Toxic R posterior but bars raised so materiality fails.
        rows = [self._close("equity_megacap", "sell", -10.0)
                for _ in range(6)]
        stats = aedge.build_edge_stats(
            rows, now=NOW, min_n=5,
            min_abs_pnl=1000.0, min_shrunk_r=1.0)
        key = aedge.grain_key_seat(
            "equity_megacap", "sell", "EXPANSION")
        cell = stats[key]
        assert cell["veto"] is False
        assert cell.get("veto_suppressed_immaterial") is True


class TestMbaArbiterPrior:
    def test_tier_stamp_boosts_d(self):
        leg = {
            "side": "sell", "status": "open",
            "coherence_at_entry": 5.0, "mfe_peak_r": 0.3,
            "opened_ts": NOW - 600, "mae_trough_r": -0.05,
            "dominant_tier": "microstructure",
        }
        d0 = mba.dominance_score(leg, now=NOW, w_tier=0.0)
        d1 = mba.dominance_score(leg, now=NOW, w_tier=0.10)
        assert d1 - d0 == 0.10

    def test_dark_tier_no_boost(self):
        leg = {
            "side": "buy", "status": "open",
            "coherence_at_entry": 5.0, "mfe_peak_r": 0.3,
            "opened_ts": NOW - 600, "mae_trough_r": -0.05,
        }
        assert (mba.dominance_score(leg, now=NOW, w_tier=0.10)
                == mba.dominance_score(leg, now=NOW, w_tier=0.0))


class TestConfigKillsOn:
    def test_defaults_all_live(self):
        c = PropConfig()
        assert c.tap_arbiter_meta_enabled is True
        assert c.venue_trend_lifecycle_enabled is True
        assert c.venue_trend_lifecycle_actuate is True
        assert c.venue_trend_expansion_ticks == 2
        assert c.venue_trend_aftermath_s == 600.0
        assert c.arbiter_edge_enabled is True
        assert c.arbiter_edge_actuate is True
        assert c.mba_arbiter_prior_enabled is True
        assert c.mba_arbiter_prior_actuate is True
        assert c.trend_phase_stats_artifact.name == "trend_phase_stats.json"

    def test_env_kills(self, monkeypatch):
        monkeypatch.setenv("PROP_ENABLED", "0")
        monkeypatch.setenv("PROP_TAP_ARBITER_META", "0")
        monkeypatch.setenv("PROP_VENUE_TREND_LIFECYCLE", "0")
        monkeypatch.setenv("PROP_VENUE_TREND_LIFECYCLE_ACTUATE", "0")
        monkeypatch.setenv("PROP_ARBITER_EDGE", "0")
        monkeypatch.setenv("PROP_ARBITER_EDGE_ACTUATE", "0")
        monkeypatch.setenv("PROP_MBA_ARBITER_PRIOR", "0")
        monkeypatch.setenv("PROP_MBA_ARBITER_PRIOR_ACTUATE", "0")
        c = PropConfig.from_env()
        assert c.tap_arbiter_meta_enabled is False
        assert c.venue_trend_lifecycle_enabled is False
        assert c.venue_trend_lifecycle_actuate is False
        assert c.arbiter_edge_enabled is False
        assert c.arbiter_edge_actuate is False
        assert c.mba_arbiter_prior_enabled is False
        assert c.mba_arbiter_prior_actuate is False
