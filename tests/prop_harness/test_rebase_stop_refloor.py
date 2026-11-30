"""Adverse-fill rebase must re-widen the stop floor (NVDA MFP 2026-11-30)."""

from __future__ import annotations

from prop_harness.brains import stop_floor as sf


def test_nvda_class_adverse_sell_refloor():
    """Signal entry 148.56 / stop 149.3 (0.5% floor); fill 148.94 collapses
    effective dist to ~0.24% — floor must widen stop above fill."""
    entry_fill = 148.94074487
    birth_stop = 149.3
    new_stop, floored, detail = sf.stop_floor_verdict(
        birth_stop, entry_fill, "sell",
        mark=entry_fill, asset_class="tradfi", tradfi_pct=0.50,
    )
    assert floored is True
    assert new_stop > birth_stop
    assert abs(new_stop - entry_fill) >= 0.50 / 100.0 * entry_fill * 0.99
    assert detail["birth_dist"] < detail["floor_dist"]


def test_favorable_rebase_no_tighten():
    """Long fill better than signal — stop already wider than floor → no-op."""
    # entry 100, stop 99 (1%) — floor 0.5% already cleared
    new_stop, floored, _ = sf.stop_floor_verdict(
        99.0, 100.5, "buy", mark=100.5, asset_class="tradfi", tradfi_pct=0.50,
    )
    assert floored is False
    assert new_stop == 99.0


def test_kill_shape_via_zero_pct():
    new_stop, floored, _ = sf.stop_floor_verdict(
        149.3, 148.94, "sell", floor_pct=0.0,
    )
    assert floored is False
    assert new_stop == 149.3
