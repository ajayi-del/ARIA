"""Pins for the 2026-12-02 Franken-merge fix wave (merge base 8456225).

Live audit (2026-12-02, mfp seats) quantified the defects these pins lock:

- Fix 1: apply_rem_clip never set ``scaled`` — the offense_scale_applied
  register was dark while the clip collapsed concurrent signals to
  identical remainder sizes; and the min-viable floor ran BEFORE the
  shrink chain (23 sub-$7 tickets placed, SAMSUNG $0.30).
- Fix 2: arm_family_flip_trail re-armed on an EQUAL trigger → venue 409
  stale_snapshot storm (96 trails / 130 misses in 15 min on SUI).
- Fix 3: family_flip_long_harvested never released the budget → phantom
  committed drift ($64.4 and growing).
- Fix 4: rebase_entry_from_venue never wrote risk_usd at any delta and
  never moved the budget on |Δ|>$1 (PLTR booked 25.78 vs actual 27.65).
- Fix 5: spent day-latch armed with frozen remaining=0.0 never cleared
  intraday even after the budget recovered.
- Fix 6: PROP_ENABLED=false seats kept publishing fresh book_view rows —
  839 C-80 haircuts poisoned by a disabled seat's day_realized.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from prop_harness.brains import book_view as bv
from prop_harness.brains import eval_profile as ep
from prop_harness.brains import offense_state as ofs
from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor
from prop_harness.main import (
    Harness,
    _harvest_budget_release,
    _post_clip_floor_usd,
)


# ------------------------------------------------------------ Fix 1 (clip)


def _state_r3(risk_remaining: float) -> dict:
    """Base-rung state: size_mult 1.0, rem_cap_frac 1.0, rem bound live."""
    return {
        "rung": {"rung_id": "R3", "size_mult": 1.0,
                 "would_rung": None, "scrape_day": False, "h": 0.5},
        "box": {"band": "NEUTRAL", "h": 0.5},
        "budget": {"day_budget": 100.0, "committed": 0.0,
                   "realized": 0.0, "risk_remaining": risk_remaining},
        "company": {"twin": []},
        "cooloff": {"post_loss": {}},
        "phase": "P2",
    }


class TestRemClipAudible:
    def test_rem_clip_sets_scaled_and_rem_clipped(self):
        # size_mult == 1.0 (ladder already applied upstream) — the rem
        # bound alone cuts 16.8 → 5.0; the register must say so.
        risk, detail = ofs.apply_rem_clip(16.8, _state_r3(5.0))
        assert risk == 5.0
        assert detail["size_mult"] == 1.0
        assert detail["rem_clipped"] is True
        assert detail["scaled"] is True

    def test_unclipped_signal_stays_silent(self):
        risk, detail = ofs.apply_rem_clip(16.8, _state_r3(50.0))
        assert risk == 16.8
        assert not detail.get("rem_clipped")
        assert not detail.get("scaled")


# ------------------------------------------------------------ Fix 1 (floor)


class TestPostClipFloor:
    def test_crypto_floor_is_min_viable(self, tmp_path):
        cfg = PropConfig(enabled=True, state_root=tmp_path,
                         min_viable_risk_usd=7.0)
        assert _post_clip_floor_usd(cfg, "SUI") == 7.0

    def test_tradfi_floor_maxes_in_eval_tradfi_min(self, tmp_path):
        cfg = PropConfig(enabled=True, state_root=tmp_path,
                         min_viable_risk_usd=7.0,
                         eval_tradfi_min_risk_enabled=True,
                         eval_tradfi_min_risk_usd=14.0)
        assert _post_clip_floor_usd(cfg, "xyz:SAMSUNG") == 14.0

    def test_tradfi_floor_ignored_when_tradfi_min_disabled(self, tmp_path):
        cfg = PropConfig(enabled=True, state_root=tmp_path,
                         min_viable_risk_usd=7.0,
                         eval_tradfi_min_risk_enabled=False,
                         eval_tradfi_min_risk_usd=14.0)
        assert _post_clip_floor_usd(cfg, "xyz:SAMSUNG") == 7.0


# ------------------------------------------------------- shared executor fx


class _FakeClient:
    account_id = "urn:prp-account:x"

    def get_open_orders(self, base=None):
        return []


def _executor(tmp_path, **cfg_kw):
    cfg_kw.setdefault("profile", "evaluation")
    cfg = PropConfig(enabled=True, state_root=tmp_path, **cfg_kw)
    (tmp_path / "journal").mkdir(exist_ok=True)
    budget = BudgetBrain(tmp_path / "budget.json")
    budget.roll(headroom=150.0)
    dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0,
                       floor_usd=150.0)
    return ProprExecutor(cfg, _FakeClient(), budget, dd), budget


# ------------------------------------------------------------ Fix 2 (trail)


class TestFamilyFlipTrailEqualTrigger:
    def _bracket(self, side: str, cur: str) -> dict:
        return {"semantic_id": "prop-acct1-xyz:SUI-1", "asset": "xyz:SUI",
                "side": side, "current_stop": cur, "status": "open"}

    def test_equal_trigger_is_not_a_tighten_buy(self, tmp_path):
        ex, _ = _executor(tmp_path)
        calls = []
        ex._stop_resize = lambda *a, **k: (calls.append((a, k)) or True)
        ok = ex.arm_family_flip_trail(
            self._bracket("buy", "100.0"),
            {"quantity": "1.0", "positionId": "p1"}, 100.0)
        assert ok is False
        assert calls == []

    def test_equal_trigger_is_not_a_tighten_sell(self, tmp_path):
        ex, _ = _executor(tmp_path)
        calls = []
        ex._stop_resize = lambda *a, **k: (calls.append((a, k)) or True)
        ok = ex.arm_family_flip_trail(
            self._bracket("sell", "100.0"),
            {"quantity": "1.0", "positionId": "p1"}, 100.0)
        assert ok is False
        assert calls == []

    def test_real_tighten_still_arms(self, tmp_path):
        ex, _ = _executor(tmp_path)
        calls = []
        ex._stop_resize = lambda *a, **k: (calls.append((a, k)) or True)
        ok = ex.arm_family_flip_trail(
            self._bracket("buy", "100.0"),
            {"quantity": "1.0", "positionId": "p1"}, 100.5)
        assert ok is True
        assert len(calls) == 1

    def test_loosen_still_refused(self, tmp_path):
        ex, _ = _executor(tmp_path)
        calls = []
        ex._stop_resize = lambda *a, **k: (calls.append((a, k)) or True)
        ok = ex.arm_family_flip_trail(
            self._bracket("buy", "100.0"),
            {"quantity": "1.0", "positionId": "p1"}, 99.5)
        assert ok is False
        assert calls == []


# ---------------------------------------------------------- Fix 3 (harvest)


class TestHarvestBudgetRelease:
    def _budget(self, tmp_path, committed: float) -> BudgetBrain:
        budget = BudgetBrain(tmp_path / "budget.json")
        budget.roll(headroom=150.0)
        budget.state.budget = 100.0
        budget.commit(committed)
        return budget

    def test_release_drops_committed_and_books_realized(self, tmp_path):
        cfg = PropConfig(enabled=True, state_root=tmp_path,
                         budget_realized_enabled=True)
        budget = self._budget(tmp_path, 30.0)
        bracket = {"risk_usd": 25.0, "risk_released": 5.0,
                   "quantity": "2", "entry_ref": "100", "side": "buy",
                   "budget_realized_released": 0.0}
        rem, leg = _harvest_budget_release(cfg, budget, bracket, 106.0)
        assert rem == 20.0
        assert leg == 12.0
        assert budget.state.committed == 10.0
        assert budget.state.realized == 12.0

    def test_short_leg_sign(self, tmp_path):
        cfg = PropConfig(enabled=True, state_root=tmp_path,
                         budget_realized_enabled=True)
        budget = self._budget(tmp_path, 10.0)
        bracket = {"risk_usd": 10.0, "quantity": "2",
                   "entry_ref": "100", "side": "sell"}
        _, leg = _harvest_budget_release(cfg, budget, bracket, 106.0)
        assert leg == -12.0
        assert budget.state.committed == 0.0

    def test_realized_kill_switch_books_zero_leg(self, tmp_path):
        cfg = PropConfig(enabled=True, state_root=tmp_path,
                         budget_realized_enabled=False)
        budget = self._budget(tmp_path, 10.0)
        bracket = {"risk_usd": 10.0, "quantity": "2",
                   "entry_ref": "100", "side": "buy"}
        rem, leg = _harvest_budget_release(cfg, budget, bracket, 106.0)
        assert rem == 10.0
        assert leg == 0.0
        assert budget.state.committed == 0.0
        assert budget.state.realized == 0.0


# ----------------------------------------------------------- Fix 4 (rebase)


class TestRebaseRiskWriteBack:
    def _bracket(self, risk: float) -> dict:
        return {"semantic_id": "prop-acct1-BTC-1", "asset": "BTC",
                "side": "buy", "quantity": "2", "entry_ref": "99.0",
                "stop_price": "90.0", "current_stop": "90.0",
                "risk_usd": risk, "status": "open"}

    _POS = {"entryPrice": "100.0", "quantity": "2", "positionId": "p1"}

    def test_large_positive_delta_commits(self, tmp_path):
        # venue fill geometry implies $20 risk vs $10 booked → commit $10.
        ex, budget = _executor(tmp_path, rebase_downsize_enabled=False,
                               rebase_stop_refloor_enabled=False)
        budget.state.budget = 100.0
        budget.commit(10.0)
        bracket = self._bracket(10.0)
        assert ex.rebase_entry_from_venue(bracket, dict(self._POS)) is True
        assert bracket["risk_usd"] == 20.0
        assert budget.state.committed == 20.0

    def test_large_negative_delta_releases(self, tmp_path):
        ex, budget = _executor(tmp_path, rebase_downsize_enabled=False,
                               rebase_stop_refloor_enabled=False)
        budget.state.budget = 100.0
        budget.commit(30.0)
        bracket = self._bracket(30.0)
        assert ex.rebase_entry_from_venue(bracket, dict(self._POS)) is True
        assert bracket["risk_usd"] == 20.0
        assert budget.state.committed == 20.0

    def test_sub_dollar_drift_writes_book_without_budget_churn(self, tmp_path):
        ex, budget = _executor(tmp_path, rebase_downsize_enabled=False,
                               rebase_stop_refloor_enabled=False)
        budget.state.budget = 100.0
        budget.commit(19.5)
        bracket = self._bracket(19.5)
        assert ex.rebase_entry_from_venue(bracket, dict(self._POS)) is True
        assert bracket["risk_usd"] == 20.0
        assert budget.state.committed == 19.5


# ------------------------------------------------------------ Fix 5 (latch)


class TestSpentLatchRecovery:
    def _fake(self, tmp_path, committed: float):
        root = tmp_path / "seat"
        (root / "accounts" / "acct1").mkdir(parents=True)
        (root / "journal").mkdir(parents=True)
        cfg = PropConfig(enabled=True, state_root=root,
                         profile="evaluation")
        budget = BudgetBrain(root / "budget.json")
        budget.roll(headroom=150.0)
        budget.state.budget = 100.0
        if committed:
            budget.commit(committed)
        fake = SimpleNamespace(
            config=cfg, budget=budget,
            _day_latch={"latched": True, "day": budget.state.day,
                        "reason": "spent_threshold",
                        "armed_at": 1.0, "spent_frac": 1.0,
                        "remaining": 0.0},
            day_latch_path=root / "accounts" / "acct1" / "day_latch.json",
            journal=cfg.journal_path)
        fake._day_latched = lambda: Harness._day_latched(fake)
        fake._arm_day_latch = (
            lambda reason, **kw: Harness._arm_day_latch(fake, reason, **kw))
        fake._clear_day_latch = (
            lambda why="budget_roll": Harness._clear_day_latch(fake, why))
        return fake

    def test_latch_clears_when_spent_recovers(self, tmp_path):
        # committed 20 / budget 100 → spent 0.20 < 0.70 − 0.05 hysteresis.
        fake = self._fake(tmp_path, 20.0)
        Harness._maybe_arm_spent_latch(fake)
        assert fake._day_latch == {}

    def test_latch_holds_inside_hysteresis(self, tmp_path):
        # committed 80 / budget 100 → spent 0.80 ≥ 0.65 → stays armed.
        fake = self._fake(tmp_path, 80.0)
        Harness._maybe_arm_spent_latch(fake)
        assert fake._day_latch.get("latched") is True
        assert fake._day_latch.get("reason") == "spent_threshold"


# ---------------------------------------------------------- Fix 6 (publish)


class TestDisabledSeatPublishGate:
    def test_disabled_seat_never_publishes(self, tmp_path):
        # If the gate is absent this AttributeErrors on the missing
        # book_view_enabled / client attributes — the gate must return
        # before any other attribute is touched.
        cfg = PropConfig(enabled=False, state_root=tmp_path)
        fake = SimpleNamespace(config=cfg)
        assert Harness.publish_book_view(fake) is None

    def test_untagged_peers_excluded_when_firm_set(self):
        view = {"sleeves": {
            "mfp_10k": {"firm": "mfp"},
            "propr_demo": {"firm": "propr"},
            "legacy_peer": {},  # pre-firm row — dead wire, excluded
        }}
        out = bv.filter_view_by_firm(view, "mfp", enabled=True)
        assert set(out["sleeves"]) == {"mfp_10k"}

    def test_filter_off_is_legacy_bit_for_bit(self):
        view = {"sleeves": {"a": {"firm": "mfp"}, "b": {}}}
        assert bv.filter_view_by_firm(view, "mfp", enabled=False) is view


# ------------------------------------------------------- G1 (dead-zone BE)


class TestDeadzoneBELock:
    def _bracket(self) -> dict:
        # entry 100 / stop 90 → 1R = $10; mark 103 = +0.3R (dead zone),
        # mark 106 = +0.6R (legacy band), mark 101 = +0.1R (below both).
        return {"semantic_id": "prop-acct1-BTC-1", "asset": "BTC",
                "side": "buy", "entry_ref": "100", "stop_price": "90",
                "current_stop": "90", "status": "open"}

    def _arm(self, tmp_path, mark: float, **cfg_kw):
        ex, _ = _executor(tmp_path, **cfg_kw)
        calls = []
        ex._stop_resize = lambda *a, **k: (calls.append(k) or True)
        ex._early_tighten_ok = lambda *a, **k: True
        ok = ex.arm_breakeven_from_mark(
            self._bracket(), {"quantity": "1.0", "positionId": "p1"}, mark)
        return ok, calls

    def test_deadzone_band_locks_be(self, tmp_path):
        ok, calls = self._arm(tmp_path, 103.0)
        assert ok is True
        assert calls[0]["stage"] == "deadzone_be"

    def test_legacy_band_keeps_legacy_stage(self, tmp_path):
        ok, calls = self._arm(tmp_path, 106.0)
        assert ok is True
        assert calls[0]["stage"] == "breakeven_mark"

    def test_below_deadzone_stays_silent(self, tmp_path):
        ok, calls = self._arm(tmp_path, 101.0)
        assert ok is False
        assert calls == []

    def test_kill_switch_is_legacy(self, tmp_path):
        ok, calls = self._arm(tmp_path, 103.0, deadzone_be_lock_enabled=False)
        assert ok is False
        assert calls == []


# ------------------------------------------------------- G4 (cannae sweep)



class TestCannaeSweeper:
    def _fake(self, tmp_path, committed: float, **cfg_kw):
        root = tmp_path / "seat"
        (root / "journal").mkdir(parents=True)
        cfg = PropConfig(enabled=True, state_root=root,
                         profile="evaluation", **cfg_kw)
        budget = BudgetBrain(root / "budget.json")
        budget.roll(headroom=150.0)
        budget.state.budget = 100.0
        if committed:
            budget.commit(committed)
        return SimpleNamespace(config=cfg, budget=budget,
                               journal=cfg.journal_path), budget

    @staticmethod
    def _reg(*risks: float) -> dict:
        return {"brackets": [{"status": "open", "risk_usd": r}
                             for r in risks]}

    def test_phantom_released(self, tmp_path):
        fake, budget = self._fake(tmp_path, 64.4)
        Harness._cannae_sweep(fake, self._reg(10.0, 5.0))
        assert budget.state.committed == pytest.approx(15.0)

    def test_sub_dollar_phantom_ignored(self, tmp_path):
        fake, budget = self._fake(tmp_path, 15.5)
        Harness._cannae_sweep(fake, self._reg(15.0))
        assert budget.state.committed == pytest.approx(15.5)

    def test_risk_released_reduces_live_risk(self, tmp_path):
        fake, budget = self._fake(tmp_path, 30.0)
        reg = {"brackets": [{"status": "open", "risk_usd": 30.0,
                             "risk_released": 25.0}]}
        Harness._cannae_sweep(fake, reg)
        assert budget.state.committed == pytest.approx(5.0)

    def test_closed_brackets_not_live(self, tmp_path):
        fake, budget = self._fake(tmp_path, 30.0)
        reg = {"brackets": [{"status": "closed", "risk_usd": 30.0}]}
        Harness._cannae_sweep(fake, reg)
        assert budget.state.committed == pytest.approx(0.0)

    def test_kill_switch(self, tmp_path):
        fake, budget = self._fake(tmp_path, 64.4,
                                  harvest_budget_release_enabled=False)
        Harness._cannae_sweep(fake, self._reg())
        assert budget.state.committed == pytest.approx(64.4)


# ------------------------------------------- DEFENSIVE probe deny (12-04)


class TestDefensiveProbeDeny:
    """Dec-3 chop bleed: 5 coh-3.5 stock probes died at the tradfi floor
    (~-$80) while the band read DEFENSIVE. The BANDS docstring promised
    "A+ signals only" — this gate is the missing enforcement."""

    def test_probe_denied_in_defensive(self):
        assert ep.defensive_probe_deny_verdict("DEFENSIVE", 3.5, 7.5)

    def test_giant_admitted_in_defensive(self):
        assert not ep.defensive_probe_deny_verdict("DEFENSIVE", 8.9, 7.5)

    def test_other_bands_untouched(self):
        for band in ("ACTIVE", "CAUTIOUS", "SURVIVAL", "LOCKED", None, ""):
            assert not ep.defensive_probe_deny_verdict(band, 3.5, 7.5)

    def test_dark_coherence_fails_open(self):
        assert not ep.defensive_probe_deny_verdict("DEFENSIVE", None, 7.5)

    def test_kill_switch_is_legacy(self):
        assert not ep.defensive_probe_deny_verdict(
            "DEFENSIVE", 3.5, 7.5, enabled=False)

    def test_tradfi_coh_big_bar_respected(self):
        # xyz: runs its own lower coh_big (3.5) — a 3.5 is NOT above it.
        assert ep.defensive_probe_deny_verdict("DEFENSIVE", 3.5, 3.5)
        assert not ep.defensive_probe_deny_verdict("DEFENSIVE", 4.1, 3.5)
