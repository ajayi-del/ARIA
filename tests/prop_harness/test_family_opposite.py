"""Family opposite earned-flip — coh × same-PnL kappa (not blind refuse).

Live specimen 2026-11-30: INTC buy + AMD sell @ coh 3.5 / $42.84 → AMD
stop, INTC +$20 class. Gate must refuse that weak opposite.
"""

from __future__ import annotations

from pathlib import Path

from prop_harness.brains import family_opposite as fopp
from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor


class _FakeClient:
    def __init__(self):
        self.account_id = "acct1"
        self.placed: list = []

    def get_open_orders(self, base=None):
        return []

    def place_orders(self, body):
        self.placed.append(body)
        return [{"orderId": "urn:prp-order:new", **body["orders"][0]}]

    def cancel_order(self, order_id):
        return {}


def _exec(tmp_path: Path, **kw):
    kw.setdefault("profile", "evaluation")
    kw.setdefault("eval_trend_budget_usd", 200.0)
    kw.setdefault("family_opposite_enabled", True)
    kw.setdefault("crypto_comove_enabled", False)
    kw.setdefault("crypto_min_coh_fire_enabled", False)
    kw.setdefault("tradfi_min_coh_fire_enabled", False)
    kw.setdefault("cost_risk_max_frac", 1.0)
    kw.setdefault("max_positions", 7)
    kw.setdefault("slot_reserve_enabled", False)
    cfg = PropConfig(enabled=True, state_root=tmp_path, **kw)
    (tmp_path / "journal").mkdir(parents=True, exist_ok=True)
    dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0,
                       floor_usd=150.0)
    dd.update(5000.0)
    budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0,
                         divisor=10.0, floor_budget=40.0)
    budget.roll(150.0)
    return ProprExecutor(cfg, _FakeClient(), budget, dd)


def _seed(ex: ProprExecutor, legs: list[dict]) -> None:
    reg = ex._registry()
    reg["brackets"].extend(legs)
    ex._save_registry(reg)


def _leg(asset: str, side: str, risk: float = 42.84, coh: float = 3.5) -> dict:
    return {
        "semantic_id": f"seed-{asset}-{side}",
        "status": "open",
        "asset": asset,
        "side": side,
        "family": "equity_semis",
        "quantity": "1",
        "risk_usd": risk,
        "coherence_at_entry": coh,
        "last_upnl": 0.0,
        "entry_ref": "100",
        "stop_price": "99" if side == "buy" else "101",
        "current_stop": "99" if side == "buy" else "101",
        "opened_ts": 1.0,
        "be_armed": False,
    }


class TestKappaAndNeed:
    def test_intc_amd_equal_risk_kappa_one(self):
        assert fopp.kappa_struct(42.84, 42.84) == 1.0

    def test_one_sided_kappa_zero(self):
        assert fopp.kappa_struct(40.0, 0.0) == 0.0

    def test_need_intc_amd_live(self):
        need = fopp.flip_need(3.5, 1.0)
        assert abs(need - 5.525) < 1e-6

    def test_kappa_pnl_cancel(self):
        legs = [
            _leg("xyz:INTC", "buy"),
            {**_leg("xyz:AMD", "sell"), "last_upnl": -10.0},
        ]
        legs[0] = {**legs[0], "last_upnl": 10.0}
        assert fopp.kappa_pnl("equity_semis", legs) == 1.0

    def test_kappa_pnl_dark_none(self):
        legs = [_leg("xyz:INTC", "buy"), _leg("xyz:AMD", "sell")]
        assert fopp.kappa_pnl("equity_semis", legs) is None


class TestVerdict:
    def test_weak_opposite_refused(self):
        legs = [_leg("xyz:INTC", "buy"), _leg("xyz:AMD", "sell")]
        reason, d = fopp.family_opposite_verdict(
            True, "xyz:NVDA", "sell", legs, coherence=3.5)
        assert reason is not None
        assert "family opposite" in reason
        assert d["kappa"] == 1.0
        assert abs(d["need"] - 5.525) < 1e-6
        assert d["allow"] is False

    def test_high_coh_earned_flip_allowed(self):
        legs = [_leg("xyz:INTC", "buy")]
        reason, d = fopp.family_opposite_verdict(
            True, "xyz:AMD", "sell", legs, coherence=7.0)
        assert reason is None
        assert d["allow"] is True
        assert d["reason_code"] == "earned_flip"

    def test_kill_switch_allows(self):
        legs = [_leg("xyz:INTC", "buy")]
        reason, _ = fopp.family_opposite_verdict(
            False, "xyz:AMD", "sell", legs, coherence=3.5)
        assert reason is None

    def test_no_opposite_silent(self):
        legs = [_leg("xyz:INTC", "buy")]
        reason, d = fopp.family_opposite_verdict(
            True, "xyz:NVDA", "buy", legs, coherence=3.5)
        assert reason is None
        assert d.get("book_coh") is None


class TestExecutorWire:
    def test_blocks_weak_amd_short_into_intc(self, tmp_path):
        ex = _exec(tmp_path)
        _seed(ex, [_leg("xyz:INTC", "buy")])
        res = ex.place_bracket(
            "xyz:AMD", "sell", 7.0, 150.0, 153.0, coherence=3.5)
        assert not res.ok, res.reason
        assert "family opposite" in res.reason

    def test_earned_flip_passes(self, tmp_path):
        ex = _exec(tmp_path)
        _seed(ex, [_leg("xyz:INTC", "buy")])
        res = ex.place_bracket(
            "xyz:AMD", "sell", 7.0, 150.0, 153.0, coherence=7.0)
        assert res.ok, res.reason
