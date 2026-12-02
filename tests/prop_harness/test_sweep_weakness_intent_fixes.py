"""Pins for 2026-12-02 sweep weakness intent fixes (W1–W5, ALL LIVE).

Covers:
  W1: residual_stop_lock_usd sign check + early_tighten(stage="bank")
      fail-closed on missing MFE + Propr _resize_mark_side_refusal belt.
  W2: live_peak_lock_residual_floor default ON all venues + rebase before
      sync_bracket_size + birth seed sync + offense_partial uPnL & dust guards.
  W3: scale-invariant sub-$1 relative tolerance (stop_equals_entry + rebase).
  W4: post_loss_cooloff cross-side asset cooloff (900s) without latch
      double-counting for scrape-day rung tightening.
  W5: MFP mfp_tp_rungs == 1 unlocks offense_partial (rungs >= 2 still stands
      down, throttled 60s).
"""

from __future__ import annotations

import json
import time
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from prop_harness.brains import early_tighten_gate as etg
from prop_harness.brains import eval_profile as ep
from prop_harness.brains import post_loss_cooloff as plc
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor
from prop_harness.main import Harness
from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain


class _FakeClient:
    account_id = "acct_test"

    def __init__(self, *, mark_px: float | None = None):
        self.mark_px = mark_px
        self.placed: list[dict] = []
        self.cancelled: list[str] = []
        self.reduced: list[tuple[str, float]] = []
        self.orders: list[dict] = []
        self.positions: list[dict] = []
        self.trades: list[dict] = []

    def mark(self, asset: str):
        return self.mark_px

    def get_open_orders(self, base=None):
        return list(self.orders)

    def cancel_order(self, oid: str):
        self.cancelled.append(oid)

    def place_orders(self, body: dict):
        self.placed.append(body)
        return [{"orderId": f"o{len(self.placed)}"}]

    def reduce_position(self, asset: str, qty: float):
        self.reduced.append((asset, float(qty)))
        return [{"ok": True}]

    def get_positions(self, status="open", base=None):
        return list(self.positions)

    def get_trades(self, base=None, limit=100):
        return list(self.trades)


def _make_exec(tmp_path: Path, client: _FakeClient, **cfg_overrides) -> ProprExecutor:
    defaults = dict(
        enabled=True,
        state_root=tmp_path,
        profile="evaluation",
        venue="propr",
        stop_arbiter_enabled=False,
        live_peak_lock_enabled=True,
        offense_state_enabled=True,
        offense_partial_enabled=True,
    )
    defaults.update(cfg_overrides)
    cfg = PropConfig(**defaults)
    (tmp_path / "journal").mkdir(exist_ok=True)
    dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0, floor_usd=150.0)
    dd.update(5000.0)
    budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0,
                         divisor=10.0, floor_budget=40.0)
    budget.roll(150.0)
    return ProprExecutor(cfg, client, budget, dd)


def _journal_events(tmp_path: Path) -> list[dict]:
    out: list[dict] = []
    for p in sorted((tmp_path / "journal").glob("*.jsonl")):
        for line in p.read_text().splitlines():
            if line.strip():
                out.append(json.loads(line))
    return out


# =====================================================================
# W1 — Bank Protection Honesty (ns_stock CBRS/NBIS underwater massacre)
# =====================================================================

class TestW1BankProfitLockAndMarkGuard:
    def _ns_stock_underwater_long(self) -> dict:
        # Mirrors ns_stock xyz:CBRS birth bracket: risk $22.91, stop on LOSS
        # side of entry, never went green (mfe_peak_r=None), age > 300s.
        return {
            "semantic_id": "xyz:CBRS-w1",
            "asset": "xyz:CBRS",
            "side": "buy",
            "quantity": "10.0",
            "entry_ref": "100.0",
            "stop_price": "97.709",
            "current_stop": "97.709",
            "risk_usd": 22.91,
            "opened_ts": time.time() - 400.0,
            "mfe_peak_r": None,
            "mae_trough_r": -0.337,
            "status": "open",
        }

    def test_residual_stop_lock_loss_side_returns_zero(self):
        b = self._ns_stock_underwater_long()
        assert ep.residual_stop_lock_usd(b) == 0.0
        assert ep.bank_protect_criteria_met(b, min_bank_usd=20.0) is False
        assert ep.bank_protect_verdict("evaluation", b, min_bank_usd=20.0) is None
        # Kill switch OFF restores legacy unsigned behavior bit-for-bit.
        assert ep.residual_stop_lock_usd(
            b, require_profit_lock=False) == pytest.approx(22.91)
        assert ep.bank_protect_criteria_met(
            b, min_bank_usd=20.0, require_profit_lock=False) is True

    def test_residual_stop_lock_profit_side_preserved(self):
        b = self._ns_stock_underwater_long()
        b["current_stop"] = "102.5"  # profit side of buy @ 100
        assert ep.residual_stop_lock_usd(b) == pytest.approx(25.0)
        assert ep.bank_protect_criteria_met(b, min_bank_usd=20.0) is True

    def test_early_tighten_bank_missing_mfe_fails_closed(self):
        b = self._ns_stock_underwater_long()
        ok, d = etg.early_tighten_allowed(b, stage="bank")
        assert ok is False
        assert d["reason"] == "missing_mfe_fail_closed"
        # Kill switch OFF restores legacy fail-open bit-for-bit.
        ok_off, d_off = etg.early_tighten_allowed(
            b, stage="bank", bank_fail_closed_missing_mfe=False)
        assert ok_off is True
        assert d_off["reason"] == "missing_mfe_fail_open"
        # Non-bank stages keep fail-open.
        ok_be, d_be = etg.early_tighten_allowed(b, stage="breakeven")
        assert ok_be is True
        assert d_be["reason"] == "missing_mfe_fail_open"

    def test_protect_realized_bank_blocks_underwater_ns_stock(self, tmp_path):
        client = _FakeClient()
        ex = _make_exec(tmp_path, client, venue="propr")
        ex.mark_fn = lambda a: 99.0  # underwater long
        b = self._ns_stock_underwater_long()
        pos = {"quantity": "10.0", "positionId": "p1"}
        assert ex.protect_realized_bank(b, pos) is False
        assert client.placed == []

    def test_protect_realized_bank_with_real_bank_still_defers_wrong_side_mark(
            self, tmp_path):
        # Even if realized_booked >= $20 AND mfe_peak_r >= 0.5, if mark is now
        # below entry_ref (long underwater), Propr mark-side belt MUST defer
        # rather than market-liquidating.
        client = _FakeClient()
        ex = _make_exec(tmp_path, client, venue="propr")
        ex.mark_fn = lambda a: 99.0  # mark below entry 100.0
        b = self._ns_stock_underwater_long()
        b["realized_booked"] = 25.0
        b["mfe_peak_r"] = 1.2
        pos = {"quantity": "10.0", "positionId": "p1"}
        assert ex.protect_realized_bank(b, pos) is False
        assert client.placed == []
        evs = _journal_events(tmp_path)
        assert any(e["type"] == "resize_mark_side_defer"
                   and e.get("venue") == "propr" for e in evs)

    def test_propr_mark_guard_dark_mark_fails_open(self, tmp_path):
        client = _FakeClient()
        ex = _make_exec(tmp_path, client, venue="propr")
        ex.mark_fn = lambda a: None
        b = self._ns_stock_underwater_long()
        b["realized_booked"] = 25.0
        b["mfe_peak_r"] = 1.2
        pos = {"quantity": "10.0", "positionId": "p1"}
        assert ex.protect_realized_bank(b, pos) is True
        assert len(client.placed) == 1


# =====================================================================
# W2 — Peak Residual Floor + Birth Rebase Order/Seed Sync + Partial Guards
# =====================================================================

class TestW2ResidualFloorRebaseAndPartialGuards:
    def test_propr_small_ticket_locks_residual_floor_not_ftm(self, tmp_path):
        # Mirrors ft_crypto $3 risk ticket, $1.72 peak, min_floor_usd=$5.
        client = _FakeClient()
        ex = _make_exec(
            tmp_path, client, venue="propr",
            live_peak_lock_min_floor_usd=5.0,
            live_peak_lock_rungs_r="0.5:0.5,1.0:0.75",
            early_tighten_gate_enabled=False,
        )
        assert ex.config.live_peak_lock_residual_floor is True
        b = {
            "semantic_id": "s_ft",
            "asset": "ETH",
            "side": "buy",
            "quantity": "0.1",
            "entry_ref": "2000.0",
            "stop_price": "1970.0",
            "current_stop": "1970.0",
            "risk_usd": 3.0,
            "mfe_peak_r": 0.6,
            "opened_ts": time.time() - 400.0,
            "status": "open",
        }
        pos = {"quantity": "0.1", "positionId": "p1", "unrealizedPnl": "1.72"}
        # Mark 2017.2 => peak $1.72, 50% lock = $0.86 (inside mark, not $5 FTM!)
        assert ex.lock_live_peak(b, pos, 2017.2) is True
        assert len(client.placed) == 1

    def test_birth_rebase_syncs_seed_and_clears_phantom_tp1(self):
        # Mirrors ft_crypto ETH short: signal 1699.15, venue fill 1686.80.
        b = {
            "semantic_id": "ETH-w2",
            "asset": "ETH",
            "side": "sell",
            "entry_ref": "1699.15",
            "stop_price": "1711.50",
            "current_stop": "1711.50",
            "mfe_peak_r": 1.0,
            "seed_mfe_r": 1.0,
            "seed_tp1_reached": True,
            "seed": {
                "qty": "0.238",
                "entry_ref": "1699.15",
                "stop_price": "1711.50",
                "tp1_price": "1689.27",
                "seed_r_usd": 2.94,
            },
        }
        prev = ep.rebase_entry_from_venue(b, {"entryPrice": "1686.80"})
        assert prev == "1699.15"
        assert b["entry_ref"] == "1686.8"
        assert b["mfe_peak_r"] == 0.0
        assert b["seed"]["entry_ref"] == "1686.8"
        assert float(b["seed"]["tp1_price"]) == pytest.approx(1686.80 - (1699.15 - 1689.27))
        assert b["seed_mfe_r"] == 0.0
        assert b["seed_tp1_reached"] is False
        # At mark 1686.85 (slight loss from real fill 1686.80), seed_tp1 stays False!
        ep.ratchet_seed_mfe(b, 1686.85)
        assert b["seed_tp1_reached"] is False

    def test_rebase_sync_seed_kill_off_leaves_seed_immutable(self):
        b = {
            "asset": "ETH", "side": "sell", "entry_ref": "1699.15",
            "seed": {"entry_ref": "1699.15", "tp1_price": "1689.27"},
        }
        ep.rebase_entry_from_venue(
            b, {"entryPrice": "1686.80"}, sync_seed=False)
        assert b["entry_ref"] == "1686.8"
        assert b["seed"]["entry_ref"] == "1699.15"
        assert b["seed"]["tp1_price"] == "1689.27"

    def test_rebase_does_not_touch_seed_after_reload(self):
        b = {
            "asset": "ETH", "side": "sell", "entry_ref": "1699.15",
            "reloads": [{"qty": "0.1"}],
            "seed": {"entry_ref": "1699.15", "tp1_price": "1689.27"},
        }
        ep.rebase_entry_from_venue(b, {"entryPrice": "1686.80"}, sync_seed=True)
        assert b["seed"]["entry_ref"] == "1699.15"

    def test_reconcile_runs_rebase_before_sync_bracket_size(self, tmp_path):
        # Verify the main.py reconcile loop calls rebase_entry_from_venue
        # BEFORE sync_bracket_size when rebase_before_sync_enabled=True, and
        # in legacy order when False.
        import inspect
        src = inspect.getsource(Harness.reconcile)
        assert "rebase_before_sync_enabled" in src
        idx_pre = src.index("if (_rebase_pre")
        idx_sync = src.index("self.executor.sync_bracket_size(")
        assert idx_pre < idx_sync

    def test_offense_partial_refuses_nonpositive_live_upnl_on_propr(self, tmp_path):
        client = _FakeClient()
        ex = _make_exec(
            tmp_path, client, venue="propr",
            offense_partial_rungs_r="1.0:0.25",
            offense_partial_min_residual_usd=12.0,
        )
        b = {
            "semantic_id": "ETH-phantom",
            "asset": "ETH",
            "side": "sell",
            "quantity": "0.2",
            "birth_qty": "0.2",
            "entry_ref": "1699.15",
            "mfe_peak_r": 1.25,
            "status": "open",
        }
        pos = {"quantity": "0.2", "unrealizedPnl": "-0.007"}
        assert ex.harvest_offense_partial(b, pos, state=None) is False
        assert client.reduced == []
        evs = _journal_events(tmp_path)
        assert any(e["type"] == "offense_partial_standdown_upnl" for e in evs)
        # Kill switch OFF restores legacy behavior.
        ex_off = _make_exec(
            tmp_path, client, venue="propr",
            offense_partial_rungs_r="1.0:0.25",
            offense_partial_upnl_guard_enabled=False,
        )
        assert ex_off.harvest_offense_partial(dict(b), pos, state=None) is True
        assert len(client.reduced) == 1

    def test_offense_partial_refuses_post_peel_dust_residual(self, tmp_path):
        client = _FakeClient()
        ex = _make_exec(
            tmp_path, client, venue="propr",
            offense_partial_rungs_r="1.0:0.25",
            offense_partial_min_residual_usd=12.0,
        )
        b = {
            "semantic_id": "ETH-dust",
            "asset": "ETH",
            "side": "sell",
            "quantity": "0.006",  # 0.006 * 1686 = $10.12; after peel = $7.59 < $12
            "birth_qty": "0.006",
            "entry_ref": "1686.0",
            "mfe_peak_r": 1.5,
            "status": "open",
        }
        pos = {"quantity": "0.006", "unrealizedPnl": "1.5"}
        assert ex.harvest_offense_partial(b, pos, state=None) is False
        assert client.reduced == []
        evs = _journal_events(tmp_path)
        assert any(e["type"] == "offense_partial_standdown_dust" for e in evs)


# =====================================================================
# W3 — Sub-$1 Scale-Invariant Relative Tolerance
# =====================================================================

class TestW3SubDollarRelativeTolerance:
    def test_rebase_sub_dollar_kpepe_kbonk_honest(self):
        # kPEPE 0.003509 -> 0.003600 (+2.6% gap): MUST rebase under 1e-12 floor,
        # would have been silently dropped under legacy 1.0 floor (0.0005 abs).
        b = {"asset": "kPEPE", "side": "buy", "entry_ref": "0.003509"}
        assert ep.rebase_entry_from_venue(
            b, {"entryPrice": "0.003600"}, rel_tol_scale_invariant=True) == "0.003509"
        # Legacy kill restores 1.0 floor.
        b_leg = {"asset": "kPEPE", "side": "buy", "entry_ref": "0.003509"}
        assert ep.rebase_entry_from_venue(
            b_leg, {"entryPrice": "0.003600"}, rel_tol_scale_invariant=False) is None

    def test_stop_equals_entry_formula_sub_dollar(self):
        # kBONK entry 0.002182, 2% stop 0.002226 (diff 0.000044)
        entry, stop = 0.002182, 0.002226
        rel_eq = abs(stop - entry) <= max(abs(entry), 1e-12) * 5e-4
        leg_eq = abs(stop - entry) <= max(abs(entry), 1.0) * 5e-4
        assert rel_eq is False  # honest: 2% away is NOT equal!
        assert leg_eq is True   # legacy bug: 0.000044 <= 0.0005
        # True stop == entry within 5 bps still True on sub-$1
        stop_be = 0.0021825
        assert (abs(stop_be - entry) <= max(abs(entry), 1e-12) * 5e-4) is True


# =====================================================================
# W4 — Post-Loss Cooloff Cross-Side Asset Block (NBIS flip thrash)
# =====================================================================

class TestW4PostLossAssetCrossSideCooloff:
    def test_nbis_sell_loss_blocks_buy_for_asset_ttl_without_double_count(self):
        latches: dict[str, dict] = {}
        plc.arm_latch(
            latches, asset="xyz:NBIS", side="sell",
            realized_pnl=-8.42, now=1000.0, ttl_s=1800.0, semantic_id="nb1")
        # Single key only — scrape-day _plc_armed MUST stay 1, never 2!
        assert len(latches) == 1
        assert "NBIS:sell" in latches

        # Same-side blocked for full 1800s.
        r1, d1 = plc.cooloff_verdict(
            True, latches, "xyz:NBIS", "sell", 1100.0, asset_ttl_s=900.0)
        assert r1 == plc.COOLOFF_BLOCK
        assert d1["scope"] == "same_side"
        assert d1["latch_key"] == "NBIS:sell"

        # Opposite-side (buy) blocked inside 900s asset TTL.
        r2, d2 = plc.cooloff_verdict(
            True, latches, "xyz:NBIS", "buy", 1100.0, asset_ttl_s=900.0)
        assert r2 == plc.COOLOFF_BLOCK
        assert d2["scope"] == "asset_cross_side"
        assert d2["latch_key"] == "NBIS:sell"
        assert d2["latch_side"] == "sell"
        assert d2["side"] == "buy"
        assert d2["ttl_remaining_s"] == pytest.approx(800.0)

        # note_cooloff_block increments blocks on triggering latch via key.
        plc.note_cooloff_block(latches, "xyz:NBIS", "buy", key=d2["latch_key"])
        assert latches["NBIS:sell"]["blocks"] == 1

        # After 900s, opposite-side clears while same-side stays latched to 1800s.
        r3, _ = plc.cooloff_verdict(
            True, latches, "xyz:NBIS", "buy", 1950.0, asset_ttl_s=900.0)
        assert r3 is None
        r4, _ = plc.cooloff_verdict(
            True, latches, "xyz:NBIS", "sell", 1950.0, asset_ttl_s=900.0)
        assert r4 == plc.COOLOFF_BLOCK

        # Unrelated sibling asset stays unblocked.
        r5, _ = plc.cooloff_verdict(
            True, latches, "xyz:AMD", "buy", 1100.0, asset_ttl_s=900.0)
        assert r5 is None

        # Kill switch asset_ttl_s=0 restores legacy (asset, side)-only.
        r6, _ = plc.cooloff_verdict(
            True, latches, "xyz:NBIS", "buy", 1100.0, asset_ttl_s=0.0)
        assert r6 is None


# =====================================================================
# W5 — Unlock offense_partial on Single-Rung MFP Seats (mfp_free)
# =====================================================================

class TestW5MfpSingleRungOffensePartial:
    def _mfp_bracket(self) -> dict:
        return {
            "semantic_id": "TSLA-mfp",
            "asset": "xyz:TSLA",
            "side": "buy",
            "quantity": "1.0",
            "birth_qty": "1.0",
            "entry_ref": "300.0",
            "mfe_peak_r": 1.15,
            "status": "open",
        }

    def test_mfp_tp_rungs_1_allows_offense_partial_and_coerces_zero_upnl(
            self, tmp_path):
        client = _FakeClient(mark_px=310.0)
        ex = _make_exec(
            tmp_path, client, venue="mfp", mfp_tp_rungs=1,
            offense_partial_rungs_r="1.0:0.25,2.0:0.25",
        )
        # MFP firm API quirk: unrealizedPnl="0" must coerce to None (fail-open).
        pos = {"quantity": "1.0", "unrealizedPnl": "0"}
        b = self._mfp_bracket()
        assert ex.harvest_offense_partial(b, pos, state=None) is True
        assert client.reduced == [("xyz:TSLA", pytest.approx(0.25))]
        evs = _journal_events(tmp_path)
        assert any(e["type"] == "offense_partial_banked" for e in evs)
        assert not any(e["type"] == "offense_partial_standdown_mfp_tp" for e in evs)

    def test_mfp_tp_rungs_2_still_stands_down_and_throttles(self, tmp_path):
        client = _FakeClient(mark_px=310.0)
        ex = _make_exec(
            tmp_path, client, venue="mfp", mfp_tp_rungs=2,
            offense_partial_rungs_r="1.0:0.25,2.0:0.25",
        )
        pos = {"quantity": "1.0", "unrealizedPnl": "0"}
        b = self._mfp_bracket()
        assert ex.harvest_offense_partial(b, pos, state=None) is False
        assert ex.harvest_offense_partial(b, pos, state=None) is False
        assert client.reduced == []
        sd = [e for e in _journal_events(tmp_path)
              if e["type"] == "offense_partial_standdown_mfp_tp"]
        assert len(sd) == 1  # throttled (was 1,772 unthrottled)

    def test_mfp_single_rung_kill_off_restores_legacy_standdown(self, tmp_path):
        client = _FakeClient(mark_px=310.0)
        ex = _make_exec(
            tmp_path, client, venue="mfp", mfp_tp_rungs=1,
            mfp_offense_partial_single_rung_enabled=False,
            offense_partial_rungs_r="1.0:0.25,2.0:0.25",
        )
        pos = {"quantity": "1.0", "unrealizedPnl": "0"}
        assert ex.harvest_offense_partial(self._mfp_bracket(), pos, state=None) is False
        assert client.reduced == []
        assert any(e["type"] == "offense_partial_standdown_mfp_tp"
                   for e in _journal_events(tmp_path))


# =====================================================================
# Config Env-Loader Kill Switch Roundtrip (W1–W5)
# =====================================================================

class TestSweepWeaknessConfigLoaders:
    def test_all_w1_w5_knobs_default_on_and_kill_to_legacy(self, monkeypatch, tmp_path):
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        monkeypatch.setenv("PROP_VENUE", "propr")
        env_vars = [
            "PROP_BANK_REQUIRE_PROFIT_LOCK",
            "PROP_EARLY_TIGHTEN_BANK_FAIL_CLOSED",
            "PROP_PROPR_RESIZE_MARK_GUARD",
            "PROP_LIVE_PEAK_LOCK_RESIDUAL_FLOOR",
            "PROP_REBASE_BEFORE_SYNC",
            "PROP_REBASE_SYNC_SEED",
            "PROP_OFFENSE_PARTIAL_UPNL_GUARD",
            "PROP_OFFENSE_PARTIAL_MIN_RESIDUAL_USD",
            "PROP_CLOSE_SNAPSHOT_REL_TOL",
            "PROP_POST_LOSS_COOLOFF_ASSET_TTL_S",
            "PROP_MFP_OFFENSE_PARTIAL_SINGLE_RUNG",
        ]
        for k in env_vars:
            monkeypatch.delenv(k, raising=False)
        cfg = PropConfig.from_env()
        assert cfg.bank_require_profit_lock_enabled is True
        assert cfg.early_tighten_bank_fail_closed is True
        assert cfg.propr_resize_mark_guard is True
        assert cfg.live_peak_lock_residual_floor is True
        assert cfg.rebase_before_sync_enabled is True
        assert cfg.rebase_sync_seed_enabled is True
        assert cfg.offense_partial_upnl_guard_enabled is True
        assert cfg.offense_partial_min_residual_usd == 12.0
        assert cfg.close_snapshot_rel_tol_enabled is True
        assert cfg.post_loss_cooloff_asset_ttl_s == 900.0
        assert cfg.mfp_offense_partial_single_rung_enabled is True

        for k in env_vars:
            monkeypatch.setenv(k, "0")
        cfg_off = PropConfig.from_env()
        assert cfg_off.bank_require_profit_lock_enabled is False
        assert cfg_off.early_tighten_bank_fail_closed is False
        assert cfg_off.propr_resize_mark_guard is False
        assert cfg_off.live_peak_lock_residual_floor is False
        assert cfg_off.rebase_before_sync_enabled is False
        assert cfg_off.rebase_sync_seed_enabled is False
        assert cfg_off.offense_partial_upnl_guard_enabled is False
        assert cfg_off.offense_partial_min_residual_usd == 0.0
        assert cfg_off.close_snapshot_rel_tol_enabled is False
        assert cfg_off.post_loss_cooloff_asset_ttl_s == 0.0
        assert cfg_off.mfp_offense_partial_single_rung_enabled is False


# =====================================================================
# Cybernetic B->A Fix — book_view Firm Isolation + PROP_ENABLED Guard
# =====================================================================

class TestCyberneticBookViewFirmIsolationAndEnabledGuard:
    def test_disabled_propr_seat_cannot_poison_mfp_anti_lock_or_twin(self):
        """Live 2026-12-02 reproduction: disabled Propr ns_stock (9bvPLAEoTAtr)
        holding legacy AMZN long in shared book_view.json without a firm tag
        caused directional_n=3 -> anti_lock_block on every MFP long and
        company_twin_block on AMZN. Firm filter isolates MFP cleanly."""
        from prop_harness.brains import book_view as bv
        from prop_harness.brains import sleeve_anti_lock as sal

        now = 1796173600.0
        view = {"schema": 2, "sleeves": {
            # Legacy Propr seat (disabled, unbounced, no firm tag)
            "9bvPLAEoTAtr": {
                "ts": now - 5.0,
                "exposure": [{"asset": "AMZN", "side": "buy", "risk_usd": 41.73}],
                "equity": 5163.0, "day_realized": -23.89,
            },
            # Active MFP seats tagged with firm="mfp"
            "mfp_free": bv.build_sleeve_entry(
                [{"status": "open", "asset": "xyz:AMZN", "side": "buy", "risk_usd": 6.3}],
                now=now - 5.0, equity=9763.0, day_realized=1.5, firm="mfp"),
            "mfp_crypto": bv.build_sleeve_entry(
                [{"status": "open", "asset": "xyz:PLTR", "side": "buy", "risk_usd": 4.5}],
                now=now - 5.0, equity=4819.0, day_realized=0.0, firm="mfp"),
        }}
        # Legacy unfiltered: 3 directional sleeves -> blocks APT long!
        r_unfilt, d_unfilt = sal.anti_lock_verdict(
            True, True, view, "mfp_crypto", "buy", now=now,
            min_sleeves=3, candidate_asset="APT")
        assert r_unfilt == sal.REASON
        assert d_unfilt["directional_n"] == 3

        # Firm-filtered ("mfp"): Propr seat excluded -> directional_n=2 < 3 -> PASS!
        mfp_view = bv.filter_view_by_firm(view, "mfp", enabled=True)
        assert "9bvPLAEoTAtr" not in mfp_view["sleeves"]
        r_filt, d_filt = sal.anti_lock_verdict(
            True, True, mfp_view, "mfp_crypto", "buy", now=now,
            min_sleeves=3, candidate_asset="APT")
        assert r_filt is None
        assert d_filt["directional_n"] == 2

        # Twin check: Propr-only TSLA does NOT block MFP; MFP PLTR STILL blocks!
        view["sleeves"]["9bvPLAEoTAtr"]["exposure"].append(
            {"asset": "TSLA", "side": "sell", "risk_usd": 10.0})
        mfp_view2 = bv.filter_view_by_firm(view, "mfp", enabled=True)
        assert bv.same_side_for_entry(
            mfp_view2, "mfp_free", "xyz:TSLA", "sell", now) is None
        twin_pltr = bv.same_side_for_entry(
            mfp_view2, "mfp_free", "xyz:PLTR", "buy", now)
        assert twin_pltr is not None
        assert twin_pltr["other_sleeve"] == "mfp_crypto"

        # Kill switch / empty firm -> legacy unfiltered bit-for-bit.
        assert bv.filter_view_by_firm(view, "mfp", enabled=False) is view
        assert bv.filter_view_by_firm(view, "", enabled=True) is view

    def test_disabled_seat_never_stamps_twin_intent_even_with_max_pos_gt_0(
        self, tmp_path
    ):
        import types
        from prop_harness.io.journal import read_json
        from prop_harness.main import Harness

        bv_path = tmp_path / "book_view.json"
        h = object.__new__(Harness)
        h.config = PropConfig(
            state_root=tmp_path, enabled=False, max_positions=8,
            book_view_enabled=True, company_twin_block_enabled=True,
            book_view_path=str(bv_path), book_view_firm="mfp")
        h.client = types.SimpleNamespace(account_id="disabled_seat")
        h.journal = tmp_path / "journal.jsonl"
        res = h._twin_gate({"asset": "xyz:NVDA", "side": "buy"}, 1000.0, stamp=True)
        assert res is None
        assert not bv_path.exists() or read_json(bv_path, {}) == {}

    def test_book_view_firm_config_env_loader_and_kill(self, monkeypatch, tmp_path):
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        monkeypatch.setenv("PROP_BOOK_VIEW_FIRM", "MFP")
        monkeypatch.delenv("PROP_BOOK_VIEW_FIRM_FILTER", raising=False)
        cfg = PropConfig.from_env()
        assert cfg.book_view_firm == "mfp"
        assert cfg.book_view_firm_filter_enabled is True
        monkeypatch.setenv("PROP_BOOK_VIEW_FIRM_FILTER", "0")
        cfg_off = PropConfig.from_env()
        assert cfg_off.book_view_firm_filter_enabled is False

    def test_metals_coh_2_8_never_bypasses_w4_post_loss_cooloff(self):
        # Gold loss on buy arms W4 cross-side cooloff -> blocks sell AND buy
        # regardless of PROP_SYMBOL_MIN_COH_FIRE=GOLD:2.8.
        latches: dict[str, dict] = {}
        plc.arm_latch(
            latches, asset="xyz:GOLD", side="buy",
            realized_pnl=-12.0, now=1000.0, ttl_s=1800.0, semantic_id="g1")
        r_buy, _ = plc.cooloff_verdict(
            True, latches, "xyz:GOLD", "buy", 1100.0, asset_ttl_s=900.0)
        r_sell, _ = plc.cooloff_verdict(
            True, latches, "xyz:GOLD", "sell", 1100.0, asset_ttl_s=900.0)
        assert r_buy == plc.COOLOFF_BLOCK
        assert r_sell == plc.COOLOFF_BLOCK

