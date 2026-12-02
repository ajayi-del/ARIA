"""Pins: 2026-12-02 live-audit fixes N1 (silent remainder clip) + N2
(family-flip trail equal-stop replace storm)."""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from prop_harness import main as ph_main
from prop_harness.brains import offense_state as ofs
from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor


class TestRemClipMinViableVerdict:
    def test_sui_giant_remainder_dust_denied(self):
        # SUI coh 7.62 giant: $16.80 ticket, remaining 4.94 × 0.5 → $2.47.
        act, r = ofs.rem_clip_min_viable_verdict(16.8, 2.47, 4.94, 7.0)
        assert (act, r) == ("deny", 0.0)

    def test_floor_when_remaining_funds_min_viable(self):
        act, r = ofs.rem_clip_min_viable_verdict(16.8, 5.0, 10.0, 7.0)
        assert act == "floor"
        assert r == pytest.approx(7.0)

    def test_floor_never_exceeds_pre_clip_risk(self):
        act, r = ofs.rem_clip_min_viable_verdict(7.5, 3.0, 20.0, 7.0)
        assert act == "floor" and r <= 7.5

    def test_viable_clip_kept(self):
        assert ofs.rem_clip_min_viable_verdict(
            16.8, 8.0, 16.0, 7.0) == ("keep", 8.0)

    def test_pre_clip_dust_untouched(self):
        assert ofs.rem_clip_min_viable_verdict(
            4.0, 2.0, 10.0, 7.0) == ("keep", 2.0)

    def test_intentional_zero_standdown_untouched(self):
        assert ofs.rem_clip_min_viable_verdict(
            16.8, 0.0, 0.0, 7.0) == ("keep", 0.0)

    def test_bad_input_fail_open(self):
        assert ofs.rem_clip_min_viable_verdict(
            "x", 1.0, None, 7.0) == ("keep", 1.0)


class TestRemClipWiring:
    def test_main_splice_logs_and_guards(self):
        src = inspect.getsource(ph_main.Harness)
        assert '"offense_rem_clip"' in src
        assert "rem_clip_observe_enabled" in src
        assert "rem_clip_min_viable_enabled" in src
        assert "rem_clip_min_viable_verdict" in src
        assert '"offense_rem_clip_deny"' in src

    def test_kill_switches_default_on(self, monkeypatch):
        cfg = PropConfig()
        assert cfg.rem_clip_observe_enabled is True
        assert cfg.rem_clip_min_viable_enabled is True
        assert cfg.family_flip_trail_skip_equal_enabled is True
        assert cfg.family_flip_trail_cooldown_s == 60.0
        monkeypatch.setenv("PROP_REM_CLIP_MIN_VIABLE", "0")
        monkeypatch.setenv("PROP_FAMILY_FLIP_TRAIL_SKIP_EQUAL", "0")
        off = PropConfig.from_env()
        assert off.rem_clip_min_viable_enabled is False
        assert off.family_flip_trail_skip_equal_enabled is False


class _Client:
    pass


def _ex(tmp_path: Path, **kw) -> ProprExecutor:
    cfg = PropConfig(enabled=True, state_root=tmp_path,
                     profile="evaluation", **kw)
    dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0,
                       floor_usd=150.0)
    dd.update(5000.0)
    budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0,
                         divisor=10.0, floor_budget=100.0)
    budget.roll(150.0)
    ex = ProprExecutor(cfg, _Client(), budget, dd)
    ex.calls = []

    def _fake(bracket, qty, pid, trigger, *, stage):
        ex.calls.append(trigger)
        return True

    ex._stop_resize = _fake
    return ex


def _bracket(stop="0.667725"):
    return {"semantic_id": "sui-1", "asset": "SUI-USD", "side": "buy",
            "current_stop": stop, "stop_price": "0.60"}


POS = {"quantity": "100", "positionId": "p1"}


class TestFamilyFlipTrailEqualStop:
    def test_equal_stop_skipped(self, tmp_path):
        ex = _ex(tmp_path)
        b = _bracket()
        assert ex.arm_family_flip_trail(b, POS, 0.667725) is False
        assert ex.calls == []

    def test_within_tick_skipped(self, tmp_path):
        ex = _ex(tmp_path)
        b = _bracket()
        assert ex.arm_family_flip_trail(b, POS, 0.6677254) is False
        assert ex.calls == []

    def test_tighter_stop_replaces_once_then_cooldown(self, tmp_path):
        ex = _ex(tmp_path)
        b = _bracket()
        assert ex.arm_family_flip_trail(b, POS, 0.6700) is True
        assert len(ex.calls) == 1
        assert b["current_stop"] == "0.67"
        # Even a strictly tighter follow-up waits out the cooldown.
        assert ex.arm_family_flip_trail(b, POS, 0.6720) is False
        assert len(ex.calls) == 1

    def test_same_trigger_after_registry_reload_skipped(self, tmp_path):
        ex = _ex(tmp_path, family_flip_trail_cooldown_s=0.0)
        assert ex.arm_family_flip_trail(_bracket(), POS, 0.67) is True
        # Registry re-read: bracket current_stop stale (older), trigger
        # equals what we already issued → no venue replace.
        assert ex.arm_family_flip_trail(_bracket(), POS, 0.67) is False
        assert len(ex.calls) == 1

    def test_skip_journals_throttled(self, tmp_path):
        ex = _ex(tmp_path)
        b = _bracket()
        for _ in range(3):
            ex.arm_family_flip_trail(b, POS, 0.667725)
        rows = [json.loads(x) for x in
                ex.journal.read_text().splitlines() if x.strip()] \
            if Path(str(ex.journal)).exists() else []
        skipped = [r for r in rows if r["type"] == "family_flip_trail_skipped"]
        assert len(skipped) == 1 and skipped[0]["reason"] == "equal_stop"

    def test_kill_switch_restores_legacy_replace(self, tmp_path):
        ex = _ex(tmp_path, family_flip_trail_skip_equal_enabled=False)
        b = _bracket()
        assert ex.arm_family_flip_trail(b, POS, 0.667725) is True
        assert ex.arm_family_flip_trail(b, POS, 0.667725) is True
        assert len(ex.calls) == 2

    def test_looser_trigger_still_rejected(self, tmp_path):
        ex = _ex(tmp_path)
        assert ex.arm_family_flip_trail(_bracket(), POS, 0.65) is False
        assert ex.calls == []
