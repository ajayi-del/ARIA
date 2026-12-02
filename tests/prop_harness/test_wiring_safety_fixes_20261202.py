"""Pins: 2026-12-02 forensic wiring-safety fixes (#2-#6).

Covers:
  #2 coherence=None fail-closed on arcus_below_min_notional (tap + 4 verdicts)
     while preserving legacy fail-open for normal/missing-coh signals
  #3 family_flip_long_harvested releases budget.committed immediately and defers
     close accounting to reconcile_closed_external (zero double-release)
  #4 rebase_entry_from_venue updates bracket risk_usd/quantity + budget.commit
     (and release on shrink) on both recommit and downsize
  #5 day_latch clears spent_threshold when committed_resync or intraday budget
     growth resolves spent_frac < threshold (keeps fast_big_bet_loss/r_green_lock sticky)
  #6 mfe=None straight-red seeding (0.0 on first valid mark) + live_r-gated
     0.25R-0.50R blind-spot retreat in coh_retreat and trigger_mae_abort_armed
"""

from __future__ import annotations

import json
import time
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from prop_harness.brains import coh_retreat as cr
from prop_harness.brains import eval_profile as ep
from prop_harness.brains import venue_trend_z as vtz
from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor
from prop_harness.io.journal import atomic_write_json, read_json
from prop_harness.io.signal_tap import SignalTap
from prop_harness.main import Harness


def _events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


# ── #2: coherence=None fail-closed for arcus_below_min_notional ───────────────


class TestCoherenceNoneFailClosed:
    def test_tap_rejects_arcus_below_min_notional_none_coh(self, tmp_path):
        now_ms = int(time.time() * 1000)
        outbox = tmp_path / "outbox.jsonl"
        rows = [
            {
                "id": "sig-arcus-none",
                "symbol": "COIN-USD",
                "side": "buy",
                "entry_ref": 200.0,
                "stop_price": 196.0,
                "coherence": None,
                "ts_ms": now_ms,
                "block_class": "aria_capital_block",
                "capital_reason": "notional_floor",
                "src": "arcus_below_min_notional",
            },
            {
                "id": "sig-arcus-coh",
                "symbol": "NVDA-USD",
                "side": "buy",
                "entry_ref": 130.0,
                "stop_price": 127.0,
                "coherence": 4.2,
                "ts_ms": now_ms,
                "block_class": "aria_capital_block",
                "capital_reason": "notional_floor",
                "src": "arcus_below_min_notional",
            },
            {
                "id": "sig-normal-none",
                "symbol": "BTC-USD",
                "side": "buy",
                "entry_ref": 90000.0,
                "stop_price": 89000.0,
                "coherence": None,
                "ts_ms": now_ms,
                "block_class": "aria_exec",
            },
        ]
        chunk = "\n".join(json.dumps(r) for r in rows) + "\n"
        tap = SignalTap(
            tmp_path / "cursor.json",
            asset_class="all",
            capital_surplus_enabled=True,
        )
        sigs, evs = tap.consume(len(chunk.encode("utf-8")), chunk, now_ms=now_ms)
        ids = [s["id"] for s in sigs]
        assert "sig-arcus-none" not in ids
        assert "sig-arcus-coh" in ids
        assert "sig-normal-none" in ids
        sig_by_id = {s["id"]: s for s in sigs}
        assert sig_by_id["sig-arcus-coh"]["src"] == "arcus_below_min_notional"
        assert any(
            e.get("type") == "tap_filtered"
            and e.get("reason") == "arcus_none_coherence"
            and e.get("id") == "sig-arcus-none"
            for e in evs
        )

    def test_tap_kill_switch_allows_legacy(self, tmp_path):
        now_ms = int(time.time() * 1000)
        outbox = tmp_path / "outbox.jsonl"
        chunk = json.dumps({
            "id": "sig-arcus-none",
            "symbol": "COIN-USD",
            "side": "buy",
            "entry_ref": 200.0,
            "stop_price": 196.0,
            "coherence": None,
            "ts_ms": now_ms,
            "block_class": "aria_capital_block",
            "src": "arcus_below_min_notional",
        }) + "\n"
        tap = SignalTap(
            tmp_path / "cursor.json",
            asset_class="all",
            capital_surplus_enabled=True,
            reject_arcus_none_coh_enabled=False,
        )
        sigs, _ = tap.consume(len(chunk.encode("utf-8")), chunk, now_ms=now_ms)
        assert len(sigs) == 1
        assert sigs[0]["src"] == "arcus_below_min_notional"

    def test_all_four_eval_profile_verdicts_fail_closed_only_when_requested(self):
        # Legacy fail-open preserved
        assert ep.coh_stamp_verdict(None) is None
        assert ep.tradfi_min_coh_fire_verdict(None, "xyz:COIN", min_coh=2.7) is None
        assert ep.crypto_min_coh_fire_verdict(None, "BTC", min_coh=7.5) is None
        assert ep.symbol_min_coh_fire_verdict(
            None, "xyz:GOLD", "GOLD-USD", floor_map={"GOLD": 4.0}) == (None, 4.0)

        # Fail-closed when fail_closed_none=True
        assert ep.coh_stamp_verdict(None, fail_closed_none=True) == ep.COH_STAMP_REFUSED
        assert ep.tradfi_min_coh_fire_verdict(
            None, "xyz:COIN", min_coh=2.7,
            fail_closed_none=True) == ep.TRADFI_MIN_COH_FIRE_STANDDOWN
        assert ep.crypto_min_coh_fire_verdict(
            None, "BTC", min_coh=7.5,
            fail_closed_none=True) == ep.CRYPTO_MIN_COH_FIRE_STANDDOWN
        assert ep.symbol_min_coh_fire_verdict(
            None, "xyz:GOLD", "GOLD-USD",
            floor_map={"GOLD": 4.0},
            fail_closed_none=True) == (ep.SYMBOL_MIN_COH_FIRE_STANDDOWN, 4.0)

    def test_executor_blocks_arcus_none_coh_and_allows_normal_none_coh(self, tmp_path):
        cfg = PropConfig(
            enabled=True, state_root=tmp_path, profile="evaluation",
            tradfi_min_coh_fire=2.7,
            cost_move_gate_enabled=False,
        )
        dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0, floor_usd=150.0)
        dd.update(5000.0)
        budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0, divisor=10.0, floor_budget=40.0)
        budget.roll(150.0)
        client = SimpleNamespace(
            account_id="acct1",
            place_orders=lambda body: [{"orderId": "ord-1"}],
            get_open_orders=lambda base=None: [],
        )
        ex = ProprExecutor(cfg, client, budget, dd)
        r_arcus = ex.place_bracket(
            asset="xyz:COIN", side="buy", risk_usd=10.0,
            entry_ref=200.0, stop_price=195.0, coherence=None,
            signal_meta={"src": "arcus_below_min_notional"},
        )
        assert not r_arcus.ok
        assert r_arcus.reason == ep.COH_STAMP_REFUSED

        r_normal = ex.place_bracket(
            asset="xyz:COIN", side="buy", risk_usd=10.0,
            entry_ref=200.0, stop_price=195.0, coherence=None,
            signal_meta=None,
        )
        assert r_normal.ok


# ── #3: family_flip_long_harvested releases budget.committed ─────────────────


class TestFamilyFlipBudgetRelease:
    def _make_harness(self, tmp_path: Path, brackets: list[dict], *, release_on: bool = True):
        cfg = PropConfig(
            enabled=True,
            state_root=tmp_path,
            profile="evaluation",
            venue="mfp",
            asset_class="all",
            book_view_enabled=False,
            harvest_basket_tp_enabled=False,
            coh_retreat_enabled=False,
            mixed_book_arbiter_enabled=False,
            venue_trend_z_enabled=False,
            hl_marks_enabled=False,
            family_flip_long_harvest_enabled=True,
            family_flip_release_on_harvest_enabled=release_on,
            protection_resize_enabled=False,
        )
        reg_path = tmp_path / "brackets.json"
        atomic_write_json(reg_path, {"brackets": brackets})
        dd = DrawdownBrain(tmp_path / "dd.json", floor_line=9750.0, floor_usd=250.0)
        dd.update(10000.0)
        budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0, divisor=10.0, floor_budget=100.0)
        budget.roll(250.0)
        total_risk = sum(float(b["risk_usd"]) for b in brackets)
        budget.commit(total_risk)

        h = Harness.__new__(Harness)
        h.config = cfg
        h.journal = tmp_path / "journal" / "events.jsonl"
        h.budget = budget
        h.drawdown = dd
        h.hl_marks = None
        h.hl_plane = None
        h._mark_fn = lambda a: 98.0 if a == "DOGE" else 100.0
        h._offense_state_now = lambda: None
        h._maybe_arm_spent_latch = lambda: None
        h._arm_post_loss_cooloff = lambda b: None
        h.publish_loss_veto = lambda: None
        h.publish_positions = lambda: None
        h.publish_book_view = lambda: None
        h._day_latched = lambda: False
        h._maybe_clear_spent_latch = lambda why: False
        h._day_latch = {}
        h.day_latch_path = tmp_path / "day_latch.json"

        closed_calls: list[str] = []
        open_positions = [
            {"asset": b["asset"], "positionSide": b["side"], "markPrice": 98.0 if b["asset"] == "DOGE" else 100.0, "quantity": b["quantity"]}
            for b in brackets
        ]
        h.client = SimpleNamespace(
            account_id="mfp_10k_test",
            get_positions=lambda status="open": list(open_positions),
            close_position=lambda asset: (
                closed_calls.append(asset),
                open_positions[:] and open_positions.__setitem__(
                    slice(None), [p for p in open_positions if p["asset"] != asset]
                ),
            ),
            get_trades=lambda base=None, limit=50: [],
            get_open_orders=lambda base=None: [],
        )
        h.executor = SimpleNamespace(
            registry_path=reg_path,
            mark_fn=h._mark_fn,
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
            heal_be_armed_stamp=lambda *a, **k: False,
            trim_mfp_tp_rungs=lambda *a, **k: False,
            sync_bracket_size=lambda *a, **k: False,
            sweep_stop_twins=lambda *a, **k: None,
            harvest_offense_partial=lambda *a, **k: False,
            sharpen_mfe_bracket=lambda *a, **k: False,
            lock_live_peak=lambda *a, **k: False,
            harvest_runner_bank_floor=lambda *a, **k: False,
            weak_mid_scratch=lambda *a, **k: False,
            flush_stop_arbiter=lambda *a, **k: False,
            note_bracket_scratch=lambda *a, **k: None,
            adopt_rebuild_fills=lambda *a, **k: None,
            tick_rebuilds=lambda *a, **k: None,
            arm_post_win_respend=lambda *a, **k: None,
            arm_post_win_cooloff=lambda *a, **k: None,
            cancel_all_open=lambda *a, **k: None,
            open_brackets=lambda: [b for b in (read_json(reg_path, {"brackets": []}) or {}).get("brackets", []) if b.get("status") == "open"],
        )
        return h, reg_path, closed_calls

    def test_harvest_releases_committed_immediately_and_reconcile_does_not_double_release(self, tmp_path):
        now = time.time()
        brackets = [
            {
                "semantic_id": "doge-long-1",
                "asset": "DOGE",
                "side": "buy",
                "status": "open",
                "opened_ts": now - 600.0,
                "entry_ref": "100.0",
                "stop_price": "95.0",
                "quantity": "4.76",
                "risk_usd": 23.80,
                "mfe_peak_r": 0.283,
                "mae_trough_r": -0.334,
            },
            # Two rotation shorts so family_flip triggers on DOGE
            {
                "semantic_id": "nvda-short-1",
                "asset": "xyz:NVDA",
                "side": "sell",
                "status": "open",
                "opened_ts": now - 600.0,
                "entry_ref": "100.0",
                "stop_price": "102.0",
                "quantity": "5.0",
                "risk_usd": 10.0,
            },
            {
                "semantic_id": "meta-short-1",
                "asset": "xyz:META",
                "side": "sell",
                "status": "open",
                "opened_ts": now - 600.0,
                "entry_ref": "100.0",
                "stop_price": "102.0",
                "quantity": "5.0",
                "risk_usd": 10.0,
            },
        ]
        h, reg_path, closed_calls = self._make_harness(tmp_path, brackets, release_on=True)
        assert h.budget.state.committed == pytest.approx(43.80)

        # Tick 1: family_flip harvests DOGE and releases $23.80 immediately
        h.reconcile()
        assert "DOGE" in closed_calls
        assert h.budget.state.committed == pytest.approx(20.0)
        reg = read_json(reg_path)
        doge = next(b for b in reg["brackets"] if b["semantic_id"] == "doge-long-1")
        assert doge["opposite_reload_armed"] is True
        assert doge["risk_released"] == pytest.approx(23.80)
        assert doge["status"] == "open"  # waiting on 3-absence reconcile_closed_external

        # _resync_committed right after harvest sees zero drift
        h._resync_committed("mid")
        assert h.budget.state.committed == pytest.approx(20.0)

        # Ticks 2, 3, 4: absence_count reaches 3 -> reconcile_closed_external closes cleanly
        for _ in range(3):
            h.reconcile()
        reg2 = read_json(reg_path)
        doge2 = next(b for b in reg2["brackets"] if b["semantic_id"] == "doge-long-1")
        assert doge2["status"] == "closed_external"
        # Committed remains exactly 20.0 (no double-release eating NVDA/META committed!)
        assert h.budget.state.committed == pytest.approx(20.0)
        evs = _events(h.journal)
        assert any(e.get("type") == "family_flip_long_harvested" and e.get("risk_released_now") == pytest.approx(23.80) for e in evs)
        assert any(e.get("type") == "reconcile_closed_external" and e.get("semantic_id") == "doge-long-1" for e in evs)


# ── #4: rebase_entry_from_venue risk_usd/quantity & budget.commit sync ───────


class _ReduceClient:
    account_id = "acct1"

    def __init__(self):
        self.reduced: list[tuple[str, float]] = []
        self.cancelled_all: list = []
        self.closed: list = []

    def reduce_position(self, asset, qty):
        self.reduced.append((asset, float(qty)))
        return {}

    def cancel_all_open(self, base=None):
        self.cancelled_all.append(base)
        return {}

    def close_position(self, asset):
        self.closed.append(asset)
        return {}


class TestRebaseBudgetAndQuantitySync:
    def _exec(self, tmp_path: Path, **kw) -> tuple[ProprExecutor, BudgetBrain]:
        cfg = PropConfig(enabled=True, state_root=tmp_path, profile="evaluation", **kw)
        dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0, floor_usd=150.0)
        dd.update(5000.0)
        budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0, divisor=10.0, floor_budget=100.0)
        budget.roll(150.0)
        return ProprExecutor(cfg, _ReduceClient(), budget, dd), budget

    def test_soft_recommit_within_tolerance_updates_risk_and_commits_delta(self, tmp_path):
        ex, budget = self._exec(tmp_path)
        # Entry 100, stop 90, qty 2.0 -> old_risk 20.0. Rebase entry to 101 -> new_risk 22.0 (+10% <= 20%)
        budget.commit(20.0)
        b = {
            "semantic_id": "meta-1", "asset": "xyz:META", "side": "buy",
            "entry_ref": "100.0", "stop_price": "90.0", "current_stop": "90.0",
            "quantity": "2.0", "risk_usd": 20.0,
        }
        assert ex.rebase_entry_from_venue(b, {"entryPrice": "101.0"}) is True
        assert b["risk_usd"] == pytest.approx(22.0)
        assert budget.state.committed == pytest.approx(22.0)
        assert ex.client.reduced == []

    def test_shrink_releases_budget_delta(self, tmp_path):
        ex, budget = self._exec(tmp_path)
        # Entry 100, stop 90, qty 2.0 -> old_risk 20.0. Rebase entry to 95 -> new_risk 10.0
        budget.commit(20.0)
        b = {
            "semantic_id": "meta-2", "asset": "xyz:META", "side": "buy",
            "entry_ref": "100.0", "stop_price": "90.0", "current_stop": "90.0",
            "quantity": "2.0", "risk_usd": 20.0,
        }
        assert ex.rebase_entry_from_venue(b, {"entryPrice": "95.0"}) is True
        assert b["risk_usd"] == pytest.approx(10.0)
        assert budget.state.committed == pytest.approx(10.0)

    def test_downsize_updates_quantity_and_keeps_committed_consistent(self, tmp_path):
        ex, budget = self._exec(tmp_path)
        # Entry 100, stop 95, qty 2.0 -> old_risk 10.0. Rebase entry 110 -> new_risk 30.0 (> 12.0 tol)
        budget.commit(10.0)
        b = {
            "semantic_id": "coin-1", "asset": "xyz:COIN", "side": "buy",
            "entry_ref": "100.0", "stop_price": "95.0", "current_stop": "95.0",
            "quantity": "2.0", "risk_usd": 10.0,
        }
        assert ex.rebase_entry_from_venue(b, {"entryPrice": "110.0"}) is True
        assert len(ex.client.reduced) == 1
        assert float(b["quantity"]) == pytest.approx(10.0 / 15.0, abs=1e-6)
        assert b["risk_usd"] == pytest.approx(10.0)
        assert budget.state.committed == pytest.approx(10.0)


# ── #5: day_latch clears on committed_resync / intraday budget growth ────────


class TestDayLatchResyncClear:
    def _make_latch_harness(self, tmp_path: Path, *, reason: str, committed: float,
                            reg_open_risk: float, budget_usd: float = 100.0,
                            clear_on: bool = True,
                            eval_daily_budget_usd: float = 100.0,
                            eval_trend_budget_usd: float = 100.0):
        cfg = PropConfig(
            enabled=True, state_root=tmp_path, profile="evaluation",
            day_budget_latch_enabled=True,
            day_budget_latch_spent_threshold=0.70,
            day_latch_resync_clear_enabled=clear_on,
            committed_resync_enabled=True,
            eval_daily_budget_usd=eval_daily_budget_usd,
            eval_trend_budget_usd=eval_trend_budget_usd,
        )
        reg_path = tmp_path / "brackets.json"
        atomic_write_json(reg_path, {
            "brackets": [{"status": "open", "risk_usd": reg_open_risk, "risk_released": 0.0}]
            if reg_open_risk > 0 else []
        })
        budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0, divisor=10.0, floor_budget=budget_usd)
        budget.roll(150.0)
        budget.state.budget = budget_usd
        budget.state.committed = committed
        atomic_write_json(budget.path, {
            "day": budget.state.day, "headroom": 150.0, "budget": budget_usd,
            "committed": committed, "realized": 0.0, "ts": time.time(),
        })
        dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0, floor_usd=150.0)
        dd.update(5000.0)

        h = Harness.__new__(Harness)
        h.config = cfg
        h.journal = tmp_path / "journal" / "events.jsonl"
        h.budget = budget
        h.drawdown = dd
        h.executor = SimpleNamespace(registry_path=reg_path)
        h.day_latch_path = tmp_path / "day_latch.json"
        h._day_latch = {"latched": True, "day": budget.state.day, "reason": reason}
        atomic_write_json(h.day_latch_path, h._day_latch)
        return h

    def test_resync_clears_spent_threshold_latch(self, tmp_path):
        # Phantom committed $85 (spent_frac 0.85 > 0.70) corrected down to $20 -> clears
        h = self._make_latch_harness(
            tmp_path, reason=ep.DAY_LATCH_SPENT, committed=85.0, reg_open_risk=20.0)
        assert h._day_latched() is True
        h._resync_committed("test")
        assert h.budget.state.committed == pytest.approx(20.0)
        assert h._day_latched() is False
        assert any(e.get("type") == "day_budget_latch_cleared" for e in _events(h.journal))

    def test_resync_keeps_fast_big_bet_loss_sticky(self, tmp_path):
        h = self._make_latch_harness(
            tmp_path, reason=ep.DAY_LATCH_FAST_LOSS, committed=85.0, reg_open_risk=20.0)
        h._resync_committed("test")
        assert h.budget.state.committed == pytest.approx(20.0)
        assert h._day_latched() is True

    def test_budget_roll_intraday_growth_clears_spent_threshold(self, tmp_path):
        # Committed = $75 on $100 budget (spent 0.75 > 0.70); realized > 0 lifts floor to $150 (spent 0.50 < 0.70)
        h = self._make_latch_harness(
            tmp_path, reason=ep.DAY_LATCH_SPENT, committed=75.0, reg_open_risk=75.0,
            budget_usd=100.0, eval_daily_budget_usd=100.0, eval_trend_budget_usd=150.0)
        h.budget.state.realized = 10.0
        h.budget_roll()
        assert h.budget.state.budget == pytest.approx(150.0)
        assert h._day_latched() is False

    def test_kill_switch_off_keeps_latch(self, tmp_path):
        h = self._make_latch_harness(
            tmp_path, reason=ep.DAY_LATCH_SPENT, committed=85.0, reg_open_risk=20.0, clear_on=False)
        h._resync_committed("test")
        assert h._day_latched() is True


# ── #6: straight-red MFE=0.0 seed + 0.25R-0.50R blind-spot live_r retreat ────


class TestBlindSpotAndMfeSeed:
    def test_straight_red_first_mark_seeds_zero_mfe(self):
        b = {"side": "buy", "entry_ref": "100.0", "stop_price": "90.0", "status": "open"}
        # First tick is underwater (-0.2R at 98.0): seeds 0.0 instead of leaving None
        assert ep.ratchet_mfe_peak_r(b, 98.0, seed_zero=True) == 0.0
        assert b["mfe_peak_r"] == 0.0
        # Legacy seed_zero=False leaves None
        b2 = {"side": "buy", "entry_ref": "100.0", "stop_price": "90.0", "status": "open"}
        assert ep.ratchet_mfe_peak_r(b2, 98.0, seed_zero=False) is None
        assert "mfe_peak_r" not in b2

    def test_coh_retreat_blind_spot_harvests_only_on_live_r_giveback(self):
        now = 100_000.0
        # xyz:META class: peaked +0.391R, currently underwater live_r=-0.45R
        b = {
            "status": "open", "asset": "xyz:META", "side": "buy",
            "opened_ts": now - 900.0, "mae_trough_r": -0.54,
            "mfe_peak_r": 0.391, "coherence_at_entry": 3.5,
            "formation_unit": "park",
        }
        # Legacy (no live_r / blind_spot_mfe_max): stays None
        assert cr.coh_retreat_verdict(True, b, now=now) is None
        # With blind spot + live_r=-0.45: harvests
        out = cr.coh_retreat_verdict(
            True, b, now=now, live_r=-0.45, blind_spot_mfe_max=0.50)
        assert out is not None
        assert out["reason"] == "coh_retreat_blind_spot_giveback"
        # Recovered green trade (mae=-0.54 earlier, now live_r=+0.25): preserved!
        assert cr.coh_retreat_verdict(
            True, b, now=now, live_r=0.25, blind_spot_mfe_max=0.50) is None
        # Above 0.50R (live_peak_lock territory): preserved
        b_hi = dict(b, mfe_peak_r=0.55)
        assert cr.coh_retreat_verdict(
            True, b_hi, now=now, live_r=-0.45, blind_spot_mfe_max=0.50) is None

    def test_trigger_mae_abort_blind_spot_live_r(self):
        st = {"phase": vtz.PHASE_TRIGGER, "dir": -1}
        br = {"mae_trough_r": -0.54, "mfe_peak_r": 0.391}
        assert vtz.trigger_mae_abort_armed(st, br) is False
        assert vtz.trigger_mae_abort_armed(
            st, br, live_r=-0.45, blind_spot_mfe_max=0.50) is True
        # Recovered green leg preserved!
        assert vtz.trigger_mae_abort_armed(
            st, br, live_r=0.20, blind_spot_mfe_max=0.50) is False

    def test_config_kill_switches_default_on_and_env_override(self, monkeypatch):
        c = PropConfig()
        assert c.tap_reject_arcus_none_coh_enabled is True
        assert c.fail_closed_none_coh_enabled is True
        assert c.family_flip_release_on_harvest_enabled is True
        assert c.rebase_risk_sync_enabled is True
        assert c.day_latch_resync_clear_enabled is True
        assert c.mfe_seed_zero_enabled is True
        assert c.blind_spot_live_retreat_enabled is True
        assert c.blind_spot_mfe_max == 0.50

        monkeypatch.setenv("PROP_TAP_REJECT_ARCUS_NONE_COH", "0")
        monkeypatch.setenv("PROP_FAIL_CLOSED_NONE_COH", "0")
        monkeypatch.setenv("PROP_FAMILY_FLIP_RELEASE_ON_HARVEST", "0")
        monkeypatch.setenv("PROP_REBASE_RISK_SYNC_ENABLED", "0")
        monkeypatch.setenv("PROP_DAY_LATCH_RESYNC_CLEAR", "0")
        monkeypatch.setenv("PROP_MFE_SEED_ZERO", "0")
        monkeypatch.setenv("PROP_BLIND_SPOT_LIVE_RETREAT", "0")
        c2 = PropConfig.from_env()
        assert c2.tap_reject_arcus_none_coh_enabled is False
        assert c2.fail_closed_none_coh_enabled is False
        assert c2.family_flip_release_on_harvest_enabled is False
        assert c2.rebase_risk_sync_enabled is False
        assert c2.day_latch_resync_clear_enabled is False
        assert c2.mfe_seed_zero_enabled is False
        assert c2.blind_spot_live_retreat_enabled is False
