"""Pins: weak_mid scratch (2026-11-20, Governor LIVE order).

Dead-zone verdict (age≥1h, mfe<0.5R, mae>−1R, |uPnL|≤0.3R, rebound≥1)
votes a scratch floor at entry∓eps into the stop arbiter. Tighten-only,
fail-open, kill PROP_WEAK_MID=0. CBRS archetype row is the live case.
"""

from __future__ import annotations

from prop_harness.brains import weak_mid as wm
from prop_harness.brains import early_tighten_gate as etg

# Live CBRS row 2026-11-20: sell 85.396, birth stop 86.9295, 4.5h old,
# mfe 0.447R, mae −0.94R, rebound 1, mark 85.144 (uPnL +0.15R).
CBRS = dict(side="sell", entry_ref=85.396, birth_stop=86.9295,
            mark=85.144, age_s=4.5 * 3600, mfe_peak_r=0.447,
            mae_trough_r=-0.9413, rebound_count=1)


class TestVerdict:
    def test_cbrs_archetype_fires(self):
        v = wm.weak_mid_scratch_verdict(**CBRS)
        assert v is not None and v["stage"] == "weak_mid_scratch"
        # sell scratch = entry nudged adverse (up): just above 85.396
        assert 85.396 < v["target"] < 85.396 * 1.001
        assert v["upnl_r"] > 0 and v["rebound_count"] == 1

    def test_buy_side_target_below_entry(self):
        v = wm.weak_mid_scratch_verdict(
            side="buy", entry_ref=100.0, birth_stop=99.0, mark=100.1,
            age_s=4000, mfe_peak_r=0.3, mae_trough_r=-0.5,
            rebound_count=2)
        assert v is not None and 99.9 < v["target"] < 100.0

    def test_young_trade_abstains(self):
        assert wm.weak_mid_scratch_verdict(**{**CBRS, "age_s": 3599}) is None

    def test_proved_mid_abstains(self):
        assert wm.weak_mid_scratch_verdict(
            **{**CBRS, "mfe_peak_r": 0.5}) is None

    def test_deep_mae_abstains(self):
        # stop was earned by a real threat — not a noise-cone stall
        assert wm.weak_mid_scratch_verdict(
            **{**CBRS, "mae_trough_r": -1.01}) is None
        assert wm.weak_mid_scratch_verdict(
            **{**CBRS, "mae_trough_r": None}) is None

    def test_away_from_entry_abstains(self):
        assert wm.weak_mid_scratch_verdict(
            **{**CBRS, "mark": 84.0}) is None    # uPnL +0.9R: runner now

    def test_no_retest_abstains(self):
        assert wm.weak_mid_scratch_verdict(
            **{**CBRS, "rebound_count": 0}) is None

    def test_fail_open_garbage(self):
        assert wm.weak_mid_scratch_verdict(
            side=None, entry_ref=None, birth_stop=None, mark=None,
            age_s=None, mfe_peak_r=None, mae_trough_r=None,
            rebound_count=None) is None
        assert wm.weak_mid_scratch_verdict(
            **{**CBRS, "birth_stop": 85.396}) is None   # zero stop dist

    def test_missing_mfe_counts_unproven(self):
        # never-tracked mfe = never proved Mid → still eligible
        v = wm.weak_mid_scratch_verdict(**{**CBRS, "mfe_peak_r": None})
        assert v is not None

    def test_stage_outside_early_tighten_sets(self):
        # doctrine: the gate guards YOUNG trades; this stage is aged-only
        assert wm.STAGE not in etg.TIGHTEN_STAGES
        assert etg.min_mfe_for_stage(wm.STAGE) == 0.0


class TestExecutorWiring:
    def _exec(self, tmp_path, **over):
        from prop_harness.brains.budget import BudgetBrain
        from prop_harness.brains.drawdown import DrawdownBrain
        from prop_harness.config import PropConfig
        from prop_harness.executor import ProprExecutor

        class _Client:
            account_id = "acct1"

        knobs = dict(enabled=True, state_root=tmp_path,
                     profile="evaluation")
        knobs.update(over)
        cfg = PropConfig(**knobs)
        (tmp_path / "journal").mkdir(exist_ok=True)
        dd = DrawdownBrain(tmp_path / "dd.json", floor_line=1000.0,
                           floor_usd=150.0)
        dd.update(5000.0)
        budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0,
                             divisor=10.0, floor_budget=40.0)
        budget.roll(10_000.0)
        return ProprExecutor(cfg, _Client(), budget, dd)

    def _bracket(self, **over):
        b = {"semantic_id": "s1", "asset": "xyz:CBRS", "side": "sell",
             "entry_ref": "85.396", "stop_price": "86.9295",
             "opened_ts": 1000.0, "mfe_peak_r": 0.447,
             "mae_trough_r": -0.9413, "rebound_count": 1,
             "risk_usd": 20.31}
        b.update(over)
        return b

    def test_votes_into_open_arbiter_window(self, tmp_path, monkeypatch):
        ex = self._exec(tmp_path)
        b = self._bracket()
        monkeypatch.setattr("time.time", lambda: 1000.0 + 4.5 * 3600)
        ex.begin_stop_tick(b)
        assert ex.weak_mid_scratch(b, {"quantity": "11.9",
                                       "positionId": "p1"}, 85.144) is False
        ballot = ex._stop_ballots.get("s1")
        assert ballot and ballot[0]["stage"] == "weak_mid_scratch"
        assert 85.396 < float(ballot[0]["target"]) < 85.44

    def test_kill_switch_silent(self, tmp_path, monkeypatch):
        ex = self._exec(tmp_path, weak_mid_enabled=False)
        b = self._bracket()
        monkeypatch.setattr("time.time", lambda: 1000.0 + 4.5 * 3600)
        ex.begin_stop_tick(b)
        assert ex.weak_mid_scratch(b, {"quantity": "11.9",
                                       "positionId": "p1"}, 85.144) is False
        assert ex._stop_ballots.get("s1") is None

    def test_be_armed_row_skipped(self, tmp_path, monkeypatch):
        ex = self._exec(tmp_path)
        b = self._bracket(be_armed=True)
        monkeypatch.setattr("time.time", lambda: 1000.0 + 4.5 * 3600)
        ex.begin_stop_tick(b)
        assert ex.weak_mid_scratch(b, {"quantity": "11.9",
                                       "positionId": "p1"}, 85.144) is False
        assert ex._stop_ballots.get("s1") is None
