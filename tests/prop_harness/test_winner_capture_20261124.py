"""Pins for the 2026-11-24 winner-capture batch (Governor GO after the
FOCUS 7h giveback dig: avgWinR 0.03-0.46R on 3 seats — the peel
harvested runners into dust before peak-lock had dollar mass).

  Winner-capture  offense peel: fracs of BIRTH qty (no compounding
                  shred), default ladder 1.0:0.25 / 2.0:0.25 (the 0.5R
                  rung banked sub-fee crumbs and cut the runner 25%
                  before proof), runner floor >= 0.5 x birth.

(G3 equity-basis breaker: designed, then PULLED by Governor 2026-11-24
— "the harness does not need a breaker." Realized-only G3 stays as
shipped 2026-11-22.)
"""

from __future__ import annotations

import pytest

from prop_harness.brains import offense_state as ofs

NOW = 1_800_000_000.0


def _state(**kw):
    base = {
        "box": {"equity": 5000.0, "headroom": 120.0, "soft_box": 150.0,
                "h": 0.80, "band": "ACTIVE", "breached": False},
        "budget": {"day_budget": 120.0, "committed": 0.0, "realized": 0.0,
                   "risk_remaining": 100.0},
        "book": {"open": [], "n_open": 0},
        "rung": {"rung_id": "R3", "size_mult": 1.0, "would_rung": None,
                 "scrape_day": False, "h": 0.80},
        "cooloff": {"post_loss": {}, "post_win": {}},
        "company": {"twin": [], "opposite": []},
        "phase": "P2",
    }
    for k, v in kw.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            base[k] = {**base[k], **v}
        else:
            base[k] = v
    return base


# ── Winner-capture: birth-frac peel + runner floor ───────────────────

class TestRunnerPreservingPeel:
    def test_fracs_of_birth_not_current(self):
        # birth 10, already peeled to 7.5 — rung 2.0 peels 25% of BIRTH
        # (2.5), not 25% of current (1.875). Compounding shred is dead.
        plan = ofs.r_partial_verdict(
            {"asset": "BTC", "quantity": 7.5, "birth_qty": 10.0,
             "mfe_peak_r": 2.1, "status": "open",
             "offense_partial_rungs": [1.0]},
            _state(), is_apex_seat=True)
        assert plan is not None
        assert plan["trigger_r"] == 2.0
        assert plan["reduce_qty"] == pytest.approx(2.5)
        assert plan["qty_after"] == pytest.approx(5.0)
        assert plan["runner_frac_after"] == pytest.approx(0.5)

    def test_runner_floor_holds_at_half_birth(self):
        # qty already at the floor (5.0 = 0.5 x birth 10) → no peel.
        assert ofs.r_partial_verdict(
            {"asset": "BTC", "quantity": 5.0, "birth_qty": 10.0,
             "mfe_peak_r": 2.1, "status": "open"},
            _state(), is_apex_seat=True) is None

    def test_runner_floor_clamps_oversized_rung(self):
        # rung asks 0.4 x birth but only 0.25 x birth stands above the
        # floor → clamped to exactly the floor.
        plan = ofs.r_partial_verdict(
            {"asset": "BTC", "quantity": 7.5, "birth_qty": 10.0,
             "mfe_peak_r": 1.1, "status": "open"},
            _state(), is_apex_seat=True, rungs="1.0:0.5")
        assert plan is not None
        assert plan["reduce_qty"] == pytest.approx(2.5)   # 7.5 - 5.0
        assert plan["runner_frac_after"] == pytest.approx(0.5)

    def test_legacy_row_stamps_birth_from_current(self):
        plan = ofs.r_partial_verdict(
            {"asset": "BTC", "quantity": 8.0, "mfe_peak_r": 1.1,
             "status": "open"},
            _state(), is_apex_seat=True)
        assert plan["birth_qty"] == pytest.approx(8.0)
        assert plan["reduce_qty"] == pytest.approx(2.0)

    def test_reload_grown_runner_never_uses_stale_birth(self):
        # tap_reload grew qty past the stamped birth — the larger qty is
        # the base, never over-peel a grown runner off stale birth.
        plan = ofs.r_partial_verdict(
            {"asset": "LTC", "quantity": 152.17, "birth_qty": 10.9,
             "mfe_peak_r": 1.1, "status": "open"},
            _state(), is_apex_seat=True)
        assert plan["birth_qty"] == pytest.approx(152.17)
        assert plan["reduce_qty"] == pytest.approx(152.17 * 0.25)

    def test_kill_switches_restore_legacy(self):
        # birth-frac OFF + floor 0 + legacy ladder = old compounding peel.
        plan = ofs.r_partial_verdict(
            {"asset": "BTC", "quantity": 7.5, "birth_qty": 10.0,
             "mfe_peak_r": 2.1, "status": "open",
             "offense_partial_rungs": [0.5, 1.0]},
            _state(), is_apex_seat=True,
            rungs="0.5:0.25,1.0:0.25,2.0:0.25",
            runner_floor_frac=0.0, birth_frac_enabled=False)
        assert plan is not None
        assert plan["trigger_r"] == 2.0
        assert plan["reduce_qty"] == pytest.approx(7.5 * 0.25)

    def test_default_ladder_starts_at_1r(self):
        # the 0.5R crumb rung is gone: 0.7R MFE no longer peels.
        assert ofs.r_partial_verdict(
            {"asset": "BTC", "quantity": 10.0, "mfe_peak_r": 0.7,
             "status": "open"},
            _state(), is_apex_seat=True) is None
