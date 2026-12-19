"""Pins for the mid-session untracked-adoption native stop (2026-12-19).

Doctrine pinned: every position adopted by the untracked-position
reconciliation loop gets a native exchange-side protective stop unless the
latefill repair already scheduled one (boot-parity — the software guardian
alone left the book naked on a dead process: LINK short 37.1 @ 7.869,
2026-12-19). Kill switch untracked_native_stop_enabled=False restores the
pre-fix path bit-for-bit.
"""
import os
import re


def test_kill_switch_default_true():
    from core.config import Settings
    assert Settings().untracked_native_stop_enabled is True


def test_kill_switch_env_override(monkeypatch):
    monkeypatch.setenv("UNTRACKED_NATIVE_STOP_ENABLED", "false")
    from core.config import Settings
    assert Settings().untracked_native_stop_enabled is False


def test_splice_flag_flow_and_ordering():
    """The flag initialises before the latefill branch, is set inside its
    native-placement guard, and the fallback placement block sits after the
    latefill except and before the untracked_position_synced warning."""
    src = open(
        os.path.join(os.path.dirname(__file__), "..", "main.py"),
        encoding="utf-8").read()
    i_init = src.index("_native_stop_scheduled = False")
    i_latefill = src.index('if (_lf_prov is not None\n'
                           '                                    and getattr('
                           'synced, "pool", "") != "fast_cycle"):')
    i_set = src.index("_native_stop_scheduled = True")
    i_guard = src.index('if (not _native_stop_scheduled\n'
                        '                                    and getattr(config,')
    i_placed = src.index('"untracked_native_stop_placed"')
    i_synced_log = src.index('logger.warning("untracked_position_synced",\n'
                             '                                           symbol=sym')
    assert i_init < i_latefill < i_set < i_guard < i_placed < i_synced_log


def test_splice_uses_latefill_call_shape():
    """The fallback task mirrors the latefill replace_stop_order call —
    same executor dispatch, old_order_id=None, mark from the mark store."""
    src = open(
        os.path.join(os.path.dirname(__file__), "..", "main.py"),
        encoding="utf-8").read()
    block = src[src.index("async def _place_untracked_stop("):
                src.index('logger.warning("untracked_position_synced",')]
    assert "venue.executor_for(" in block
    assert "replace_stop_order(" in block
    assert "old_stop_order_id=None" in block
    assert 'NUMERIC_ACCOUNT_ID' in block
    assert re.search(r'order_ids\["stop"\] = ', block)
    assert '"untracked_native_stop_failed"' in block
    assert '"untracked_native_stop_exception"' in block
