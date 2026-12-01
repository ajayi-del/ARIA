"""Pin: MFP harvest score plane is not force-zeroed (CEO P0 2026-12-01)."""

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
