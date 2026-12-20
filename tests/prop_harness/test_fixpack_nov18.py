"""Pins: 2026-11-18 CEO fix window (items 2/3b/4b/6 + FX-NS-CONQUEST).

1. Veto materiality R-form (loss_stats): n=5/−$2 noise releases,
   n=5/−$91 bleed holds, kill switch = legacy bit-for-bit.
2. Slot-reserve per-class bar composition (executor call site):
   stock coh 4.5 allowed at tradfi bar 4.0, crypto coh 7.0 refused at 7.5.
3. F0b rebase idempotence: 5bps floor, one rebase per bracket (latch),
   never after first bank; signal_entry_ref preserved.
4. Company conflict block brain: fresh peer opposite refuses; stale
   peer fails open.
5. Peak-lock R-rungs: $7-risk bracket arms at 0.5R where USD rungs
   stayed dark.
"""

from __future__ import annotations

import json
import time
from decimal import Decimal
from pathlib import Path

from prop_harness.brains import book_view as bv
from prop_harness.brains import eval_profile as ep
from prop_harness.brains import loss_stats as ls
from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor


# ── 1. veto materiality ───────────────────────────────────────────────

def _closes(n: int, pnl_each: float, risk: float | None,
            family: str = "metal", side: str = "buy",
            now: float = 1_800_000_000.0) -> list[dict]:
    rows = []
    for k in range(n):
        row = {"family": family, "side": side,
               "realized_pnl_final": pnl_each,
               "closed_ts": now - 60.0 - k}
        if risk is not None:
            row["risk_usd"] = risk
        rows.append(row)
    return rows


class TestVetoMateriality:
    def test_noise_latch_released(self):
        # Live metal|buy shape: n=5, pnl −$2, shrunk_r ≈ −0.004 > −0.01.
        rows = _closes(5, -0.40, 18.0)
        stats = ls.CohortStats(min_n=5).build(
            rows, now=1_800_000_000.0, materiality=True)
        row = stats["metal|buy"]
        assert row["veto"] is False
        assert row["veto_suppressed_immaterial"] is True

    def test_real_bleed_holds_usd_leg(self):
        # Live equity_semis|buy shape: −$91.6 on n=5.
        rows = _closes(5, -18.3, 18.0, family="equity_semis")
        stats = ls.CohortStats(min_n=5).build(
            rows, now=1_800_000_000.0, materiality=True)
        assert stats["equity_semis|buy"]["veto"] is True

    def test_r_leg_holds_below_usd_floor(self):
        # |pnl| $8 < $10 but shrunk_r −0.064 ≤ −0.01 → veto holds.
        rows = _closes(5, -1.6, 5.0)
        stats = ls.CohortStats(min_n=5).build(
            rows, now=1_800_000_000.0, materiality=True)
        assert stats["metal|buy"]["veto"] is True

    def test_kill_switch_legacy(self):
        rows = _closes(5, -0.40, 18.0)
        stats = ls.CohortStats(min_n=5).build(
            rows, now=1_800_000_000.0, materiality=False)
        row = stats["metal|buy"]
        assert row["veto"] is True
        assert "veto_suppressed_immaterial" not in row

    def test_rows_without_risk_fall_to_usd_leg(self):
        rows = _closes(5, -0.40, None)
        stats = ls.CohortStats(min_n=5).build(
            rows, now=1_800_000_000.0, materiality=True)
        assert stats["metal|buy"]["veto"] is False


# ── 2. slot-reserve per-class bar ─────────────────────────────────────

class TestSlotReservePerClassBar:
    def test_stock_allowed_at_tradfi_bar(self):
        bar = ep.coh_big_for("xyz:TSLA", 1_800_000_000.0,
                             base=7.5, tradfi=4.0, tradfi_usopen=None)
        assert bar == 4.0
        reason = ep.slot_reserve_verdict(
            "evaluation", True, 4.5, 3, 4, 1, bar)
        assert reason is None

    def test_crypto_probe_refused_at_crypto_bar(self):
        bar = ep.coh_big_for("BTC", 1_800_000_000.0,
                             base=7.5, tradfi=4.0, tradfi_usopen=None)
        assert bar == 7.5
        reason = ep.slot_reserve_verdict(
            "evaluation", True, 7.0, 3, 4, 1, bar)
        assert reason == ep.SLOT_RESERVE_STANDDOWN

    def test_stock_below_tradfi_bar_refused(self):
        bar = ep.coh_big_for("xyz:TSLA", 1_800_000_000.0,
                             base=7.5, tradfi=4.0, tradfi_usopen=None)
        reason = ep.slot_reserve_verdict(
            "evaluation", True, 3.9, 3, 4, 1, bar)
        assert reason == ep.SLOT_RESERVE_STANDDOWN

    def test_geometry_helper_math(self):
        g = ep.slot_reserve_geometry(3.06, 3, 4, 1, 7.5)
        assert g == {"open_n": 3, "max_positions": 4, "free": 1,
                     "reserve": 1, "coh_big": 7.5, "coherence": 3.06}

    def test_geometry_helper_garbage_never_raises(self):
        g = ep.slot_reserve_geometry("junk", None, "x", None, 7.5)
        assert g["free"] == 0 and g["coherence"] is None

    def test_reject_payload_carries_geometry(self, tmp_path):
        # D3: the 07:41 ARB refuse had no open_n/free/reserve — "slots
        # free" was unenriched perception. Payload must carry geometry.
        ex = _exec(tmp_path, slot_reserve_enabled=True, max_positions=4)
        ex.open_brackets = lambda: [
            {"asset": a, "side": "buy"} for a in ("ETH", "SOL", "HYPE")]
        res = ex.place_bracket("ARB", "sell", 7.0, 100.0, 105.0,
                               coherence=3.06)
        assert not res.ok
        assert res.reason == ep.SLOT_RESERVE_STANDDOWN
        rej = [e for e in _events(ex.journal) if e["type"] == "kant_reject"]
        assert rej, "kant_reject missing"
        row = rej[-1]
        assert row["open_n"] == 3 and row["max_positions"] == 4
        assert row["free"] == 1 and row["reserve"] == 1
        assert row["coh_big"] == ex.config.eval_coh_big
        assert row["coherence"] == 3.06


# ── 3. F0b rebase idempotence ─────────────────────────────────────────

class TestRebaseIdempotence:
    def _bracket(self, **over) -> dict:
        b = {"semantic_id": "s1", "asset": "BTC", "side": "buy",
             "entry_ref": "100", "stop_price": "92", "risk_usd": 7.0}
        b.update(over)
        return b

    def test_first_rebase_fires_and_latches(self):
        b = self._bracket(mfe_peak_r=0.4)
        prev = ep.rebase_entry_from_venue(b, {"entryPrice": "101"})
        assert prev == "100"
        assert float(b["entry_ref"]) == 101.0
        assert b["entry_rebased"] is True
        assert b["signal_entry_ref"] == "100"
        assert b["mfe_peak_r"] == 0.0  # phantom signal-R dies at birth
        # Partial-close venue drift NEVER re-fires (the ft_crypto 4× bug).
        assert ep.rebase_entry_from_venue(b, {"entryPrice": "102"}) is None
        assert ep.rebase_entry_from_venue(b, {"entryPrice": "99"}) is None
        assert float(b["entry_ref"]) == 101.0

    def test_sub_5bps_drift_ignored(self):
        b = self._bracket()
        assert ep.rebase_entry_from_venue(
            b, {"entryPrice": "100.02"}) is None
        assert "entry_rebased" not in b

    def test_never_after_first_bank(self):
        b = self._bracket(realized_booked=5.0)
        assert ep.rebase_entry_from_venue(b, {"entryPrice": "110"}) is None
        assert b["entry_ref"] == "100"

    def test_never_after_risk_release(self):
        b = self._bracket(risk_released=3.0)
        assert ep.rebase_entry_from_venue(b, {"entryPrice": "110"}) is None

    def test_never_after_bank_protect(self):
        b = self._bracket(bank_protected=True)
        assert ep.rebase_entry_from_venue(b, {"entryPrice": "110"}) is None


# ── 4. company conflict block brain ───────────────────────────────────

class TestConflictForEntry:
    def _view(self, now: float) -> dict:
        return {"sleeves": {
            "turbo": {"ts": now - 5.0,
                      "exposure": [{"asset": "TRX", "side": "sell"}]},
            "ns_crypto": {"ts": now - 5.0,
                          "exposure": [{"asset": "TRX", "side": "buy"}]},
        }}

    def test_fresh_peer_opposite_conflicts(self):
        now = time.time()
        row = bv.conflict_for_entry(
            self._view(now), "ns_crypto", "TRX", "buy", now)
        assert row is not None
        assert row["other_sleeve"] == "turbo"
        assert row["other_side"] == "sell"

    def test_stale_peer_fails_open(self):
        now = time.time()
        view = self._view(now)
        view["sleeves"]["turbo"]["ts"] = now - 121.0
        assert bv.conflict_for_entry(
            view, "ns_crypto", "TRX", "buy", now) is None

    def test_same_side_no_conflict(self):
        now = time.time()
        assert bv.conflict_for_entry(
            self._view(now), "ns_crypto", "TRX", "sell", now) is None

    def test_xyz_prefix_normalized(self):
        now = time.time()
        view = {"sleeves": {
            "ns_stock": {"ts": now - 5.0,
                         "exposure": [{"asset": "xyz:GOLD",
                                       "side": "sell"}]},
        }}
        row = bv.conflict_for_entry(view, "ns_metal", "GOLD", "buy", now)
        assert row is not None and row["asset"] == "GOLD"

    def test_malformed_view_fails_open(self):
        assert bv.conflict_for_entry(None, "a", "BTC", "buy") is None
        assert bv.conflict_for_entry({"sleeves": []}, "a", "BTC",
                                     "buy") is None


# ── 5. peak-lock R-rungs ──────────────────────────────────────────────

class TestPeakLockRRungs:
    def _bracket(self, **over) -> dict:
        b = {"semantic_id": "s1", "asset": "GOLD", "side": "buy",
             "entry_ref": "100", "stop_price": "92",
             "current_stop": "92", "risk_usd": 7.0}
        b.update(over)
        return b
    def test_r_rungs_arm_where_usd_dark(self):
        # $7 risk, peak uPnL $4 = 0.57R: R-rungs arm (0.5 trigger →
        # $3.5), legacy USD rungs ($30) stay dark.
        b1, b2 = self._bracket(), self._bracket()
        tgt = ep.live_peak_lock_verdict(
            "evaluation", b1, 104, Decimal("1"), 4.0,
            enabled=True, min_floor_usd=0.0,
            rungs_r=ep.parse_rungs_r("0.5:0.5,1.0:0.75"))
        assert tgt is not None and tgt > 100  # lock above entry
        # ATS-201 armed R-rungs BY DEFAULT (prop.env RUNGS_R honored);
        # the USD-only dark case now requires explicit rungs_r=None.
        assert ep.live_peak_lock_verdict(
            "evaluation", b2, 104, Decimal("1"), 4.0,
            enabled=True, min_floor_usd=0.0, rungs_r=None) is None

    def test_r_rungs_tighten_only(self):
        # Stop already tighter than the computed floor → None.
        b = self._bracket(current_stop="103")
        assert ep.live_peak_lock_verdict(
            "evaluation", b, 104, Decimal("1"), 4.0,
            enabled=True, min_floor_usd=0.0,
            rungs_r=ep.parse_rungs_r("0.5:0.5,1.0:0.75")) is None

    def test_unparseable_risk_falls_back_to_usd_rungs(self):
        b = self._bracket(risk_usd=None)
        assert ep.live_peak_lock_verdict(
            "evaluation", b, 104, Decimal("1"), 4.0,
            enabled=True, min_floor_usd=0.0,
            rungs_r=ep.parse_rungs_r("0.5:0.5,1.0:0.75")) is None

    def test_parse_rungs_r(self):
        assert ep.parse_rungs_r("1.0:0.75,0.5:0.5") == ((0.5, 0.5),
                                                        (1.0, 0.75))
        assert ep.parse_rungs_r("") is None
        assert ep.parse_rungs_r("garbage") is None
        assert ep.parse_rungs_r("0.5:1.5") is None  # frac > 1 rejected


# ── 6. executor rebase wrapper: risk recommit / cap breach ───────────

class _FakeClient:
    account_id = "urn:prp-account:x"

    def __init__(self):
        self.cancelled_all: list = []
        self.closed: list = []

    def cancel_all_open(self, base=None):
        self.cancelled_all.append(base)
        return {}

    def close_position(self, asset):
        self.closed.append(asset)
        return {}


def _exec(tmp_path: Path, **kw) -> ProprExecutor:
    kw.setdefault("profile", "evaluation")
    cfg = PropConfig(enabled=True, state_root=tmp_path, **kw)
    dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0,
                       floor_usd=150.0)
    dd.update(5000.0)
    budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0,
                         divisor=10.0, floor_budget=40.0)
    budget.roll(150.0)
    return ProprExecutor(cfg, _FakeClient(), budget, dd)


def _events(path) -> list[dict]:
    return [json.loads(line)
            for line in Path(path).read_text().splitlines() if line.strip()]


class TestRebaseRiskWrapper:
    def _bracket(self, **over) -> dict:
        b = {"semantic_id": "s1", "asset": "BTC", "side": "buy",
             "entry_ref": "100", "stop_price": "95",
             "current_stop": "95", "quantity": "1.0", "risk_usd": 7.0}
        b.update(over)
        return b

    def test_recommit_journals_no_breach_under_cap(self, tmp_path):
        ex = _exec(tmp_path)  # eval ceiling ≈ min(150, 120, 50) = 50
        b = self._bracket()
        assert ex.rebase_entry_from_venue(b, {"entryPrice": "115"}) is True
        evs = _events(ex.journal)
        rec = [e for e in evs if e["type"] == "rebase_risk_recommitted"]
        assert len(rec) == 1
        assert rec[0]["old_risk"] == 7.0
        assert rec[0]["new_risk"] == 20.0  # 1.0 × |115 − 95|
        assert rec[0]["mult_at_rebase"] is not None
        assert not [e for e in evs if e["type"] == "rebase_risk_cap_breach"]
        assert ex.client.closed == []

    def test_small_delta_silences_recommit(self, tmp_path):
        ex = _exec(tmp_path)
        b = self._bracket(stop_price="94")  # new risk 1.0×|101−94| = 7 = old
        assert ex.rebase_entry_from_venue(b, {"entryPrice": "101"}) is True
        assert not [e for e in _events(ex.journal)
                    if e["type"] == "rebase_risk_recommitted"]

    def test_breach_flattens_and_journals(self, tmp_path):
        ex = _exec(tmp_path)
        b = self._bracket(quantity="10.0")
        assert ex.rebase_entry_from_venue(b, {"entryPrice": "200"}) is True
        evs = _events(ex.journal)
        breach = [e for e in evs if e["type"] == "rebase_risk_cap_breach"]
        assert len(breach) == 1
        assert breach[0]["new_risk"] == 1050.0  # 10 × |200 − 95|
        assert breach[0]["cap"] < 1050.0
        assert ex.client.cancelled_all == ["BTC"]
        assert ex.client.closed == ["BTC"]

    def test_phantom_own_commit_double_count_fixed(self, tmp_path):
        # The 2026-12-20 hyro phantom: bracket's own risk dominates the
        # day budget. budget=40; bracket risk 30 committed at placement.
        # Rebase grows risk to 35 (delta +5 → committed 35, remaining 5).
        # Legacy read new_risk 35 > cap(remaining=5) and flattened a
        # healthy bracket at birth. Fixed: own risk added back (35 ≤ 40).
        ex = _exec(tmp_path)
        ex.budget.commit(30.0)
        b = self._bracket(risk_usd=30.0)  # qty 1, stop 95
        assert ex.rebase_entry_from_venue(b, {"entryPrice": "130"}) is True
        assert b["risk_usd"] == 35.0  # 1 × |130 − 95|
        evs = _events(ex.journal)
        assert not [e for e in evs if e["type"] == "rebase_risk_cap_breach"]
        assert ex.client.closed == []

    def test_genuine_over_budget_still_breaches(self, tmp_path):
        # Fix must not whitewash a REAL overrun: delta pushes committed
        # past the day budget → breach + flatten, over_budget=true.
        ex = _exec(tmp_path)
        ex.budget.commit(30.0)
        b = self._bracket(quantity="2.0", risk_usd=30.0)
        assert ex.rebase_entry_from_venue(b, {"entryPrice": "200"}) is True
        assert b["risk_usd"] == 210.0  # 2 × |200 − 95|
        evs = _events(ex.journal)
        breach = [e for e in evs if e["type"] == "rebase_risk_cap_breach"]
        assert len(breach) == 1
        assert breach[0]["over_budget"] is True
        assert ex.client.cancelled_all == ["BTC"]
        assert ex.client.closed == ["BTC"]

    def test_phantom_kill_switch_off_restores_legacy(self, tmp_path):
        # Kill switch off = bit-for-bit legacy phantom (breach fires).
        ex = _exec(tmp_path, rebase_cap_own_commit_fix_enabled=False)
        ex.budget.commit(30.0)
        b = self._bracket(risk_usd=30.0)
        assert ex.rebase_entry_from_venue(b, {"entryPrice": "130"}) is True
        evs = _events(ex.journal)
        breach = [e for e in evs if e["type"] == "rebase_risk_cap_breach"]
        assert len(breach) == 1
        assert breach[0]["over_budget"] is False
        assert ex.client.closed == ["BTC"]
