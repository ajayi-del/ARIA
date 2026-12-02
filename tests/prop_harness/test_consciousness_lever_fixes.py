"""Pins for the 3 post-consciousness forensic levers (2026-12-02).

Source forensic: docs/last-7h-execution-post-consciousness.md.
ALL LIVE by default; every kill restores pre-fix behavior bit-for-bit.

Lever 1 — Refractory off-mfp:
  Admission E2 refractory/veto runs on ALL venues (ns_stock/ft_crypto/mfp),
  not mfp-only. Stale mark buffers fail-OPEN so closed assets never wedge
  in EXHAUSTION past aftermath_s.

Lever 2 — H4 must not veto phase QUIET:
  QUIET is the dark default (PHASE_DARK). H4 (trend_phase_stats) suppresses
  QUIET|* vetoes both at publish and at admission (even against pre-existing
  disk artifacts). EXPANSION/COMMITTED/EXHAUSTION H4 vetoes and H0/H1/H2
  remain intact.

Lever 3 — One-tick TRIGGER then late coh_retreat (NBIS class):
  - trigger_mae_abort_armed escalates TRIGGER → real abort when leg is
    already past mae_floor_r (-0.40R) and never proved (mfe < 0.25R), so E2
    owns the close and arms EXHAUSTION + family refractory before coh_retreat.
  - Healthy/shallow-MAE/proved legs still withhold on tick-1 TRIGGER
    (preserving Case A TSM/TSLA winners).
  - Uncommitted TRIGGER → cool (AFTERMATH) → same-dir hot within
    trigger_reheat_s (180s) escalates directly to EXPANSION instead of
    looping in TRIGGER forever.
  - coh_retreat remains intact for non-TRIGGER floor-coh slow bleeds.
"""

from __future__ import annotations

import json
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

from prop_harness.brains import arbiter_edge as aedge
from prop_harness.brains import coh_retreat as cr
from prop_harness.brains import venue_trend_z as vtz
from prop_harness.config import PropConfig
from prop_harness.io.journal import atomic_write_json
from prop_harness.main import Harness


NOW = 1_700_000_000.0


def _hot_up(score: float = 0.9, z: float = 3.0):
    return {"active": True, "hot": True, "score": score, "dir": 1,
            "z": z, "move": 0.02}


def _hot_down(score: float = 0.9, z: float = -3.0):
    return {"active": True, "hot": True, "score": score, "dir": -1,
            "z": z, "move": -0.02}


def _cool(z: float = 0.4, d: int = 1):
    return {"active": False, "hot": False, "score": 0.0, "dir": d,
            "z": z, "move": 0.001}


def _hot_up_hist(now: float, n: int = 25, base: float = 100.0, step: float = 1.0):
    pts = []
    p = base
    t0 = now - n
    for i in range(n):
        if i >= n - 2:
            p += step * 3.0
        else:
            p += (0.01 if i % 2 == 0 else -0.01)
        pts.append((t0 + float(i), p))
    return pts


def _read_journal(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _make_admit_harness(tmp_path: Path, *, venue: str = "propr", **cfg_kw):
    """Minimal Harness wired for process_signal admission tests."""
    cfg = PropConfig(
        enabled=True,
        state_root=tmp_path,
        venue=venue,
        asset_class="tradfi" if venue == "propr" else "all",
        book_view_enabled=False,
        company_conflict_block_enabled=False,
        twin_stamp_after_veto_enabled=False,
        post_loss_cooloff_enabled=False,
        post_win_cooloff_enabled=False,
        opposite_reload_enabled=False,
        **cfg_kw,
    )
    h = Harness.__new__(Harness)
    h.config = cfg
    h.journal = tmp_path / "journal" / "events.jsonl"
    h._post_loss_latches = {}
    h._post_loss_path = tmp_path / "post_loss_cooloff.json"
    h._post_win_latches = {}
    h._post_win_path = tmp_path / "post_win_cooloff.json"
    h._reentry_latches = {}
    h._reentry_path = tmp_path / "reentry_latch.json"
    h._opposite_reload_latches = {}
    h._venue_mark_hist = {}
    h._venue_trend_phases = {}
    h._venue_family_cooloffs = {}
    h._venue_trend_abort_ts = {}
    h._venue_trend_persist_ts = 0.0
    h.hl_marks = None
    h.hl_plane = None
    h.client = SimpleNamespace(account_id="ns_stock_test")
    h.drawdown = SimpleNamespace(state=None)
    h.executor = SimpleNamespace(
        rebuild_on_signal=lambda *a, **k: None,
        open_brackets=lambda: [],
        _registry=lambda: {"brackets": []},
    )
    # Stop cleanly after E2/E3 if candidate passes both gates.
    h._twin_gate = lambda *a, **k: {"reason": "test_passed_e2_e3"}
    return h


# ───────────────────────────────────────────────────────────────────────────
# Lever 1: Refractory off-mfp (ns_stock / ft / all venues)
# ───────────────────────────────────────────────────────────────────────────

class TestLever1RefractoryOffMfp:
    def test_predicate_allows_all_venues_when_live(self):
        assert vtz.admission_refractory_allowed("propr", all_venues=True) is True
        assert vtz.admission_refractory_allowed("mfp", all_venues=True) is True
        assert vtz.admission_refractory_allowed("ns_stock", all_venues=True) is True
        assert vtz.admission_refractory_allowed("", all_venues=True) is True

    def test_predicate_kill_restores_mfp_only_legacy(self):
        assert vtz.admission_refractory_allowed("mfp", all_venues=False) is True
        assert vtz.admission_refractory_allowed("MFP", all_venues=False) is True
        assert vtz.admission_refractory_allowed("propr", all_venues=False) is False
        assert vtz.admission_refractory_allowed("ns_stock", all_venues=False) is False

    def test_propr_ns_stock_gets_exhaustion_refractory_block(self, tmp_path):
        """ns_stock (venue=propr) blocks serial NBIS re-short after abort."""
        h = _make_admit_harness(tmp_path, venue="propr")
        now = time.time()
        h._venue_trend_phases["xyz:NBIS"] = {
            "phase": vtz.PHASE_EXHAUSTION,
            "dir": 1,
            "phase_ts": now - 15.0,
            "committed": True,
        }
        sig = {
            "id": "sig-nbis-1", "asset": "xyz:NBIS", "side": "sell",
            "coherence": 4.2, "entry_ref": 102.0, "stop_price": 104.0,
        }
        out = Harness._execute_signal(h, sig)
        assert out == "resolved"
        evs = _read_journal(h.journal)
        blocks = [e for e in evs if e.get("type") == "venue_trend_refractory_block"]
        assert len(blocks) == 1
        assert blocks[0]["asset"] == "xyz:NBIS"
        assert blocks[0]["reason"] == "trend_exhaustion_block"

    def test_propr_ns_stock_gets_family_refractory_block(self, tmp_path):
        """Cross-asset same-family re-entry blocked on venue=propr."""
        h = _make_admit_harness(tmp_path, venue="propr")
        now = time.time()
        h._venue_family_cooloffs = vtz.family_refractory_arm(
            {}, "equity_semis", 1, now, ttl_s=600.0)
        sig = {
            "id": "sig-nvda-1", "asset": "xyz:NVDA", "side": "sell",
            "coherence": 4.5, "entry_ref": 140.0, "stop_price": 143.0,
        }
        out = Harness._execute_signal(h, sig)
        assert out == "resolved"
        evs = _read_journal(h.journal)
        blocks = [e for e in evs if e.get("type") == "venue_trend_refractory_block"]
        assert len(blocks) == 1
        assert blocks[0]["reason"] == "trend_family_refractory"

    def test_propr_ft_gets_expansion_veto(self, tmp_path):
        """ft_crypto/ns_stock (venue=propr) gets EXPANSION admission veto."""
        h = _make_admit_harness(tmp_path, venue="propr", venue_trend_window_n=5,
                                venue_trend_z_min=1.5, venue_trend_z_ref=3.0)
        now = time.time()
        h._venue_mark_hist["ETH"] = deque(_hot_up_hist(now), maxlen=64)
        h._venue_trend_phases["ETH"] = {
            "phase": vtz.PHASE_TRIGGER, "dir": 1, "hot_ticks": 1,
            "phase_ts": now - 5.0,
        }
        sig = {
            "id": "sig-eth-1", "asset": "ETH", "side": "sell",
            "coherence": 5.0, "entry_ref": 110.0, "stop_price": 112.0,
        }
        out = Harness._execute_signal(h, sig)
        assert out == "resolved"
        evs = _read_journal(h.journal)
        vetoes = [e for e in evs if e.get("type") == "venue_trend_veto"]
        assert len(vetoes) == 1
        assert vetoes[0]["asset"] == "ETH"

    def test_propr_kill_switch_restores_legacy_skip(self, tmp_path):
        """PROP_VENUE_TREND_ADMISSION_ALL_VENUES=0 skips propr at admission."""
        h = _make_admit_harness(
            tmp_path, venue="propr",
            venue_trend_admission_all_venues_enabled=False)
        now = time.time()
        h._venue_trend_phases["xyz:NBIS"] = {
            "phase": vtz.PHASE_EXHAUSTION, "dir": 1,
            "phase_ts": now - 15.0, "committed": True,
        }
        sig = {
            "id": "sig-nbis-kill", "asset": "xyz:NBIS", "side": "sell",
            "coherence": 4.2, "entry_ref": 102.0, "stop_price": 104.0,
        }
        Harness._execute_signal(h, sig)
        evs = _read_journal(h.journal)
        assert not any(
            e.get("type") == "venue_trend_refractory_block" for e in evs)
        assert any(e.get("type") == "company_twin_block" for e in evs)

    def test_exhaustion_expires_after_aftermath_when_marks_go_stale(self, tmp_path):
        """Closed asset with frozen mark hist must NOT wedge in EXHAUSTION forever."""
        h = _make_admit_harness(
            tmp_path, venue="propr",
            venue_trend_window_n=5, venue_trend_z_min=1.5,
            venue_trend_z_ref=3.0, venue_trend_aftermath_s=600.0)
        t0 = NOW - 700.0  # committed 700s ago (> 600s aftermath)
        h._venue_mark_hist["xyz:NBIS"] = deque(_hot_up_hist(t0), maxlen=64)
        h._venue_trend_phases["xyz:NBIS"] = {
            "phase": vtz.PHASE_EXHAUSTION, "dir": 1,
            "phase_ts": t0, "committed": True,
        }
        # Stale mark hist (>120s old) → row is None → EXHAUSTION cleanly decays to QUIET.
        st = h._trend_phase_for("xyz:NBIS", now=NOW)
        assert st is not None
        assert st["phase"] == vtz.PHASE_QUIET
        assert vtz.exhaustion_reentry_block(st, "sell") is None

    def test_exhaustion_still_blocks_within_aftermath_when_marks_go_stale(self, tmp_path):
        """Within aftermath_s (e.g. 200s after commit), stale marks still hold AFTERMATH block."""
        h = _make_admit_harness(
            tmp_path, venue="propr",
            venue_trend_window_n=5, venue_trend_z_min=1.5,
            venue_trend_z_ref=3.0, venue_trend_aftermath_s=600.0)
        t0 = NOW - 200.0  # committed 200s ago (< 600s aftermath, > 120s stale)
        h._venue_mark_hist["xyz:NBIS"] = deque(_hot_up_hist(t0), maxlen=64)
        h._venue_trend_phases["xyz:NBIS"] = {
            "phase": vtz.PHASE_EXHAUSTION, "dir": 1,
            "phase_ts": t0, "committed": True,
        }
        st = h._trend_phase_for("xyz:NBIS", now=NOW)
        assert st is not None
        assert st["phase"] == vtz.PHASE_AFTERMATH
        assert st["phase_ts"] == t0  # preserved from commit, not doubled
        blk = vtz.exhaustion_reentry_block(st, "sell")
        assert blk is not None and blk["reason"] == "trend_exhaustion_block"
        # At t0 + 601s, cleanly expires to QUIET.
        st2 = h._trend_phase_for("xyz:NBIS", now=t0 + 601.0)
        assert st2["phase"] == vtz.PHASE_QUIET


# ───────────────────────────────────────────────────────────────────────────
# Lever 2: H4 must not veto phase QUIET
# ───────────────────────────────────────────────────────────────────────────

class TestLever2H4NoQuietVeto:
    def _close(self, fam, side, pnl, phase=None, **kw):
        row = {
            "family": fam, "side": side,
            "realized_pnl_final": pnl,
            "closed_ts": NOW - 100,
            "risk_usd": 6.0,
        }
        if phase is not None:
            row["trend_phase_at_entry"] = phase
        row.update(kw)
        return row

    def test_build_phase_stats_suppresses_quiet_veto_by_default(self):
        rows = [self._close("equity_semis", "sell", -10.0, phase="QUIET")
                for _ in range(8)]
        pstats = aedge.build_phase_stats(rows, now=NOW, min_n=5)
        assert "QUIET|sell" in pstats
        assert pstats["QUIET|sell"]["n"] == 8
        assert pstats["QUIET|sell"]["veto"] is False
        assert pstats["QUIET|sell"].get("veto_suppressed_quiet") is True

    def test_veto_for_candidate_skips_h4_quiet_even_on_preexisting_artifact(self):
        """Even a pre-bounce disk artifact with QUIET|sell veto=True cannot veto."""
        legacy_part = aedge.make_artifact({
            "QUIET|sell": {"veto": True, "n": 25, "pnl": -80.0, "posterior": 0.99},
            "QUIET|buy": {"veto": True, "n": 20, "pnl": -50.0, "posterior": 0.95},
        }, now=NOW, grain="phase_side")
        assert aedge.veto_for_candidate(
            None, family="equity_semis", side="sell",
            trend_phase="QUIET", now=NOW,
            phase_stats_artifact=legacy_part) is None
        assert aedge.veto_for_candidate(
            None, family="equity_semis", side="buy",
            trend_phase=None, now=NOW,
            phase_stats_artifact=legacy_part) is None
        assert aedge.veto_for_candidate(
            None, family="equity_semis", side="sell",
            trend_phase="", now=NOW,
            phase_stats_artifact=legacy_part) is None

    def test_h4_expansion_committed_exhaustion_still_veto(self):
        for phase in (vtz.PHASE_EXPANSION, vtz.PHASE_COMMITTED,
                      vtz.PHASE_EXHAUSTION):
            rows = [self._close("equity_megacap", "sell", -12.0, phase=phase)
                    for _ in range(6)]
            pstats = aedge.build_phase_stats(rows, now=NOW, min_n=5)
            pk = f"{phase}|sell"
            assert pstats[pk]["veto"] is True
            part = aedge.make_artifact(pstats, now=NOW, grain="phase_side")
            v = aedge.veto_for_candidate(
                None, family="equity_megacap", side="sell",
                trend_phase=phase, now=NOW,
                phase_stats_artifact=part)
            assert v is not None
            assert v["hierarchy"] == "H4_phase"
            assert v["key"] == pk

    def test_h4_skip_quiet_kill_switch_restores_legacy(self):
        rows = [self._close("equity_semis", "sell", -10.0, phase="QUIET")
                for _ in range(8)]
        pstats = aedge.build_phase_stats(
            rows, now=NOW, min_n=5, skip_quiet=False)
        assert pstats["QUIET|sell"]["veto"] is True
        part = aedge.make_artifact(pstats, now=NOW, grain="phase_side")
        v = aedge.veto_for_candidate(
            None, family="equity_semis", side="sell",
            trend_phase="QUIET", now=NOW,
            phase_stats_artifact=part, h4_skip_quiet=False)
        assert v is not None and v["hierarchy"] == "H4_phase"

    def test_h1_seat_grain_still_intact_on_quiet(self):
        """Only H4 skips QUIET; family-scoped H1 seat grain stays intact."""
        rows = [self._close("equity_semis", "sell", -10.0, phase="QUIET")
                for _ in range(6)]
        stats = aedge.build_edge_stats(rows, now=NOW, min_n=5)
        art = aedge.make_artifact(stats, now=NOW)
        v = aedge.veto_for_candidate(
            art, family="equity_semis", side="sell",
            trend_phase="QUIET", now=NOW)
        assert v is not None
        assert v["hierarchy"] == "H1_seat"

    def test_host_admission_does_not_fire_h4_quiet_block(self, tmp_path):
        """End-to-end admission ignores legacy QUIET|sell veto in trend_phase_stats.json."""
        h = _make_admit_harness(tmp_path, venue="propr")
        now = time.time()
        atomic_write_json(h.config.trend_phase_stats_artifact, aedge.make_artifact({
            "QUIET|sell": {"veto": True, "n": 30, "pnl": -90.0, "posterior": 0.99},
        }, now=now, grain="phase_side"))
        sig = {
            "id": "sig-quiet-ok", "asset": "xyz:NBIS", "side": "sell",
            "coherence": 4.2, "entry_ref": 102.0, "stop_price": 104.0,
        }
        Harness._execute_signal(h, sig)
        evs = _read_journal(h.journal)
        assert not any(e.get("type") == aedge.ARBITER_EDGE_BLOCK for e in evs)
        assert any(e.get("type") == "company_twin_block" for e in evs)


# ───────────────────────────────────────────────────────────────────────────
# Lever 3: One-tick TRIGGER then late coh_retreat (NBIS class)
# ───────────────────────────────────────────────────────────────────────────

class TestLever3TriggerMaeAndReheat:
    def test_trigger_mae_escalates_on_deep_mae_unproven_leg(self):
        st = vtz.lifecycle_step(None, _hot_up(), NOW, expansion_ticks=2)
        assert st["phase"] == vtz.PHASE_TRIGGER
        assert vtz.abort_armed(st, True) is False
        # NBIS / HOOD class: mae <= -0.40R and never proved (mfe < 0.25R)
        br = {"mae_trough_r": -0.42, "mfe_peak_r": 0.05}
        assert vtz.trigger_mae_abort_armed(st, br) is True

    def test_trigger_mae_preserves_case_a_healthy_and_proved_legs(self):
        st = vtz.lifecycle_step(None, _hot_up(), NOW, expansion_ticks=2)
        # TSM/TSLA Case A winners: shallow MAE → keep withholding!
        assert vtz.trigger_mae_abort_armed(
            st, {"mae_trough_r": -0.15, "mfe_peak_r": 0.10}) is False
        # Already proved >= 0.25R → keep withholding!
        assert vtz.trigger_mae_abort_armed(
            st, {"mae_trough_r": -0.45, "mfe_peak_r": 0.30}) is False
        # Dark excursion → fail-OPEN (keep withholding)!
        assert vtz.trigger_mae_abort_armed(st, {}) is False
        assert vtz.trigger_mae_abort_armed(st, {"mae_trough_r": None}) is False

    def test_trigger_mae_kill_switch_off(self):
        st = vtz.lifecycle_step(None, _hot_up(), NOW, expansion_ticks=2)
        br = {"mae_trough_r": -0.50, "mfe_peak_r": 0.0}
        assert vtz.trigger_mae_abort_armed(st, br, enabled=False) is False

    def test_trigger_mae_ignores_non_trigger_phases(self):
        st_q = {"phase": vtz.PHASE_QUIET, "dir": 1}
        st_a = {"phase": vtz.PHASE_AFTERMATH, "dir": 1}
        br = {"mae_trough_r": -0.50, "mfe_peak_r": 0.0}
        assert vtz.trigger_mae_abort_armed(st_q, br) is False
        assert vtz.trigger_mae_abort_armed(st_a, br) is False

    def test_flicker_reheat_same_dir_escalates_to_expansion(self):
        """TRIGGER → brief cool (AFTERMATH) → same-dir hot escalates to EXPANSION."""
        s1 = vtz.lifecycle_step(None, _hot_up(), NOW, expansion_ticks=2)
        assert s1["phase"] == vtz.PHASE_TRIGGER
        s2 = vtz.lifecycle_step(s1, _cool(), NOW + 10, expansion_ticks=2)
        assert s2["phase"] == vtz.PHASE_AFTERMATH
        assert s2.get("from_trigger") is True
        s3 = vtz.lifecycle_step(s2, _hot_up(), NOW + 40, expansion_ticks=2,
                                trigger_reheat_s=180.0)
        assert s3["phase"] == vtz.PHASE_EXPANSION
        assert vtz.abort_armed(s3, True) is True

    def test_flicker_reheat_opposite_dir_or_expired_starts_fresh_trigger(self):
        s1 = vtz.lifecycle_step(None, _hot_up(), NOW, expansion_ticks=2)
        s2 = vtz.lifecycle_step(s1, _cool(), NOW + 10, expansion_ticks=2)
        # Opposite direction starts fresh at TRIGGER
        s_opp = vtz.lifecycle_step(s2, _hot_down(), NOW + 40,
                                   expansion_ticks=2, trigger_reheat_s=180.0)
        assert s_opp["phase"] == vtz.PHASE_TRIGGER
        # Past trigger_reheat_s (250s > 180s) starts fresh at TRIGGER
        s_late = vtz.lifecycle_step(s2, _hot_up(), NOW + 260,
                                    expansion_ticks=2, trigger_reheat_s=180.0)
        assert s_late["phase"] == vtz.PHASE_TRIGGER
        # Kill switch trigger_reheat_s=0 → legacy TRIGGER bit-for-bit
        s_kill = vtz.lifecycle_step(s2, _hot_up(), NOW + 40,
                                    expansion_ticks=2, trigger_reheat_s=0.0)
        assert s_kill["phase"] == vtz.PHASE_TRIGGER

    def test_coh_retreat_still_intact_without_trigger(self):
        """coh_retreat is NOT gutted — still closes floor-coh slow bleeds."""
        br = {
            "status": "open", "asset": "xyz:NBIS", "side": "sell",
            "opened_ts": NOW - 900.0, "mae_trough_r": -0.42,
            "mfe_peak_r": 0.05, "coherence_at_entry": 3.5,
            "formation_unit": "park",
        }
        out = cr.coh_retreat_verdict(True, br, now=NOW)
        assert out is not None
        assert out["reason"] == "coh_retreat_floor_mae"


class TestLever3HostReconcile:
    def _make_reconcile_harness(self, tmp_path: Path, bracket: dict,
                                closed_calls: list[str], mark_val: float):
        cfg = PropConfig(
            enabled=True,
            state_root=tmp_path,
            venue="propr",
            asset_class="tradfi",
            harvest_basket_tp_enabled=False,
            book_view_enabled=False,
            day_budget_latch_enabled=False,
            protection_resize_enabled=False,
            venue_trend_window_n=5,
            venue_trend_z_min=1.5,
            venue_trend_z_ref=3.0,
            venue_trend_abort_score=0.5,
        )
        reg_path = tmp_path / "brackets.json"
        atomic_write_json(reg_path, {"brackets": [bracket]})
        h = Harness.__new__(Harness)
        h.config = cfg
        h.journal = tmp_path / "journal" / "events.jsonl"
        h._venue_mark_hist = {}
        h._venue_trend_phases = {}
        h._venue_family_cooloffs = {}
        h._venue_trend_abort_ts = {}
        h._venue_trend_persist_ts = 0.0
        h._mark_fn = lambda a: mark_val
        h.hl_marks = None
        h.hl_plane = None
        h.drawdown = SimpleNamespace(state=None)
        h.client = SimpleNamespace(
            account_id="ns_stock_test",
            get_positions=lambda status="open": [
                {"asset": bracket["asset"], "positionSide": bracket["side"],
                 "markPrice": mark_val, "quantity": "1.0"}
            ],
            close_position=lambda asset: closed_calls.append(asset),
        )
        h.executor = SimpleNamespace(
            registry_path=reg_path,
            mark_fn=lambda a: mark_val,
            is_dust_qty=lambda *a, **k: False,
            sweep_mfp_orphan_openers=lambda *a, **k: None,
            rebase_entry_from_venue=lambda *a, **k: False,
            begin_stop_tick=lambda *a, **k: None,
            protect_realized_bank=lambda *a, **k: False,
            arm_breakeven=lambda *a, **k: False,
            track_excursions=lambda *a, **k: False,
            track_rebound=lambda *a, **k: False,
            arm_breakeven_from_mark=lambda *a, **k: False,
            trail_bracket=lambda *a, **k: False,
            harvest_offense_partial=lambda *a, **k: False,
            sharpen_mfe_bracket=lambda *a, **k: False,
            lock_live_peak=lambda *a, **k: False,
            harvest_runner_bank_floor=lambda *a, **k: False,
            weak_mid_scratch=lambda *a, **k: False,
            flush_stop_arbiter=lambda *a, **k: False,
            adopt_rebuild_fills=lambda *a, **k: None,
            tick_rebuilds=lambda *a, **k: None,
        )
        h._offense_state_now = lambda: None
        h._maybe_arm_spent_latch = lambda: None
        h.publish_loss_veto = lambda: None
        h.publish_positions = lambda: None
        h.publish_book_view = lambda: None
        return h

    def test_trigger_deep_mae_escalates_and_arms_refractory_before_coh_retreat(
            self, tmp_path):
        now = time.time()
        closed: list[str] = []
        br = {
            "semantic_id": "sem-nbis-1",
            "status": "open",
            "asset": "xyz:NBIS",
            "side": "sell",
            "entry_price": 100.0,
            "stop_price": 105.0,
            "opened_ts": now - 400.0,
            "mae_trough_r": -0.45,
            "mfe_peak_r": 0.05,
            "coherence_at_entry": 3.5,
            "formation_unit": "park",
        }
        pts = _hot_up_hist(now - 1.0)
        mark_val = pts[-1][1] + 2.0
        h = self._make_reconcile_harness(tmp_path, br, closed, mark_val)
        h._venue_mark_hist["xyz:NBIS"] = deque(pts, maxlen=64)
        # Starts in QUIET → first hot tick enters TRIGGER; deep MAE escalates!
        Harness.reconcile(h)
        assert closed == ["xyz:NBIS"]
        evs = _read_journal(h.journal)
        aborts = [e for e in evs if e.get("type") == "venue_trend_aborted"]
        assert len(aborts) == 1
        assert aborts[0]["arm_phase"] == vtz.PHASE_TRIGGER
        assert aborts[0]["trigger_mae_escalated"] is True
        assert aborts[0]["phase"] == vtz.PHASE_EXHAUSTION
        assert not any(e.get("type") == "coh_retreat_closed" for e in evs)
        # Committed EXHAUSTION + family refractory both armed immediately.
        assert h._venue_trend_phases["xyz:NBIS"]["phase"] == vtz.PHASE_EXHAUSTION
        assert h._venue_family_cooloffs != {}

    def test_trigger_shallow_mae_still_withholds_case_a(self, tmp_path):
        now = time.time()
        closed: list[str] = []
        br = {
            "semantic_id": "sem-tsm-1",
            "status": "open",
            "asset": "xyz:TSM",
            "side": "sell",
            "entry_price": 100.0,
            "stop_price": 105.0,
            "opened_ts": now - 400.0,
            "mae_trough_r": -0.15,
            "mfe_peak_r": 0.10,
            "coherence_at_entry": 4.8,
            "formation_unit": "giant",
        }
        pts = _hot_up_hist(now - 1.0)
        mark_val = pts[-1][1] + 2.0
        h = self._make_reconcile_harness(tmp_path, br, closed, mark_val)
        h._venue_mark_hist["xyz:TSM"] = deque(pts, maxlen=64)
        Harness.reconcile(h)
        assert closed == []
        evs = _read_journal(h.journal)
        assert not any(e.get("type") == "venue_trend_aborted" for e in evs)
        assert any(e.get("type") == "venue_trend_would_abort" for e in evs)
        assert h._venue_trend_phases["xyz:TSM"]["phase"] == vtz.PHASE_TRIGGER


# ───────────────────────────────────────────────────────────────────────────
# Config defaults & env kills (ALL LIVE ON)
# ───────────────────────────────────────────────────────────────────────────

class TestLeverConfigDefaultsAndKills:
    def test_all_three_levers_default_live_on(self):
        c = PropConfig()
        assert c.venue_trend_admission_all_venues_enabled is True
        assert c.arbiter_edge_h4_skip_quiet is True
        assert c.venue_trend_trigger_mae_abort_enabled is True
        assert c.venue_trend_trigger_mae_r == -0.40
        assert c.venue_trend_trigger_mfe_weak_max == 0.25
        assert c.venue_trend_trigger_reheat_s == 180.0

    def test_env_kills_disable_cleanly(self, monkeypatch):
        monkeypatch.setenv("PROP_ENABLED", "0")
        monkeypatch.setenv("PROP_VENUE_TREND_ADMISSION_ALL_VENUES", "0")
        monkeypatch.setenv("PROP_ARBITER_EDGE_H4_SKIP_QUIET", "0")
        monkeypatch.setenv("PROP_VENUE_TREND_TRIGGER_MAE_ABORT", "0")
        monkeypatch.setenv("PROP_VENUE_TREND_TRIGGER_REHEAT_S", "0")
        c = PropConfig.from_env()
        assert c.venue_trend_admission_all_venues_enabled is False
        assert c.arbiter_edge_h4_skip_quiet is False
        assert c.venue_trend_trigger_mae_abort_enabled is False
        assert c.venue_trend_trigger_reheat_s == 0.0
