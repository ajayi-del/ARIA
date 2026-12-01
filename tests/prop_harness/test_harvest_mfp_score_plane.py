"""Pin: MFP harvest score plane is not force-zeroed (CEO P0 2026-12-01)
+ cascade plane ticks / veto+abort LIVE on MFP (2026-12-01)."""

from __future__ import annotations

import inspect
import re

from prop_harness import main as ph_main


def test_hl_cascade_refresh_does_not_zero_on_mfp():
    src = inspect.getsource(ph_main.Harness._hl_cascade_refresh)
    # Dead-wire class: early return that cleared scores for venue==mfp
    assert not re.search(
        r'venue[^\n]*==\s*["\']mfp["\'][^\n]*\n\s*self\._hl_scores\s*=\s*\{\}',
        src)
    assert "self._hl_scores = {}" not in src
    assert "hl_plane is None" in src


def test_harvest_executor_cascade_fn_bound_in_harness_init():
    src = inspect.getsource(ph_main.Harness.__init__)
    assert "executor._cascade_scores_fn" in src
    assert "_hl_cascade_scores" in src


def test_hl_plane_tick_refreshes_scores():
    src = inspect.getsource(ph_main.Harness._hl_plane_tick)
    assert "_hl_cascade_refresh" in src
    assert "hl_plane.tick" in src


def test_mfp_run_ticks_plane_without_hl_marks():
    """MFP seats set hl_marks=None — plane must still tick on its own due."""
    src = inspect.getsource(ph_main.Harness.run)
    assert "hl_marks is None" in src
    assert 'phase = "hl_plane"' in src
    assert "_hl_plane_tick" in src


def test_hl_abort_and_veto_not_gated_off_mfp():
    """Cascade would-abort / would-veto must not skip venue==mfp."""
    reconcile = inspect.getsource(ph_main.Harness.reconcile)
    execute = inspect.getsource(ph_main.Harness._execute_signal)
    assert "abort_check" in reconcile
    assert "veto_check" in execute
    # Old dead wire: `and _venue != "mfp"` / `and _venue_place != "mfp"`
    assert not re.search(r'_venue\s*!=\s*["\']mfp["\']', reconcile)
    assert not re.search(r'_venue_place\s*!=\s*["\']mfp["\']', execute)


def test_scratch_exit_px_uses_mark_fn_not_hl_only():
    """BE conveyor on MFP must not require hl_marks for exit_px."""
    src = inspect.getsource(ph_main.Harness.reconcile)
    assert "note_bracket_scratch" in src
    assert "_mark_fn" in src or "mark_fn" in src
    # Must not be the old sole `hl_marks.mark(...) if hl_marks is not None`
    # form as the only argument to note_bracket_scratch.
    assert "_scratch_px" in src


def test_harvest_runs_before_anti_lock_in_execute_signal():
    """Crisis-first: harvest_fascia before anti_lock in admission order."""
    src = inspect.getsource(ph_main.Harness._execute_signal)
    i_harv = src.find("harvest_fascia_enabled")
    i_anti = src.find("anti_lock_enabled")
    assert i_harv != -1 and i_anti != -1
    assert i_harv < i_anti
