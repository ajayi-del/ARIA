"""tests/test_vwap_mr_wiring.py — pins for the E3 VWAP mean-reversion
splice (2026-12-23, F-B): main.py wiring of intelligence/vwap_reversion.py
(brain) + data/session_vwap.py (data plane). The loops are main() closures
and cannot be booted without main(), so the pins are source-level on the
wiring plus import-level on the already-tested brains (their behavioral
coverage lives in tests/test_vwap_reversion.py /
tests/test_session_vwap.py — not duplicated here).

Doctrine pins:
  - kill switch vwap_mr_enabled=False = pre-module bit-for-bit (both
    loops return before any state touch);
  - own margin sizing — the loop must NOT route through
    FastCycleEngine.entry_verdict (cage_min 3.0 momentum doctrine stands
    down every MR geometry at ~0.6 cage);
  - W3 halt doctrine — _trading_halted gates ENTRIES only (exits and
    TTL cancels run while halted);
  - journal intent contract — strategy_tag="vwap_reversion",
    personality="CAMPAIGN", clOrdID "vwap-" prefix (the reconciliation
    adoption recovery key), plus _latefill_evictions provenance so a
    cancel-race fill is re-armed with bracket geometry;
  - leverage set → place → restore, and the restore target honors an
    active campaign leverage hold (_fc_lev_state) — never tear it down.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main as m  # noqa: E402,F401
from core.config import Settings  # noqa: E402
from data.session_vwap import SessionVwapStore, session_vwap_enabled  # noqa: E402
from intelligence.vwap_reversion import (  # noqa: E402
    core_hours_active, fade_signal, exit_verdict)

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MAIN_SRC = os.path.join(_REPO, "main.py")


def _src() -> str:
    with open(_MAIN_SRC) as fh:
        return fh.read()


def _vwap_mr_body() -> str:
    src = _src()
    start = src.index("async def _vwap_mr_loop")
    end = src.index("# ── Campaign family-hedge loop", start)
    return src[start:end]


def _session_vwap_body() -> str:
    src = _src()
    start = src.index("async def _session_vwap_loop")
    end = src.index("async def _vwap_mr_loop", start)
    return src[start:end]


class TestConfigKnobs:
    def test_knobs_exist_with_doctrine_defaults(self):
        cfg = Settings()
        assert cfg.vwap_mr_enabled is True
        assert cfg.vwap_mr_symbols == "AMD-USD"
        assert cfg.vwap_mr_margin_usd == 20.0
        assert cfg.vwap_mr_margin_budget_usd == 60.0
        assert cfg.vwap_mr_entry_ttl_s == 120.0
        assert cfg.vwap_mr_tick_s == 30.0
        assert cfg.vwap_mr_min_bars == 15
        assert cfg.vwap_mr_max_deviation_pct == 8.0
        assert cfg.vwap_mr_reject_cooloff_s == 300.0
        assert cfg.vwap_mr_unit_volume_bars is True


class TestSpawnWiring:
    def test_both_loops_defined(self):
        src = _src()
        assert "async def _session_vwap_loop" in src
        assert "async def _vwap_mr_loop" in src

    def test_shared_store_holder_declared_before_loops(self):
        src = _src()
        holder_at = src.index("_session_vwap_holder: list = [None]")
        loop_at = src.index("async def _session_vwap_loop")
        assert holder_at < loop_at

    def test_both_loops_scheduled_via_supervise(self):
        src = _src()
        assert '_supervise(_session_vwap_loop, "session_vwap")' in src
        assert '_supervise(_vwap_mr_loop, "vwap_mr")' in src

    def test_loops_scheduled_inside_gather_block(self):
        src = _src()
        gather_at = src.index("await asyncio.gather(*_gather_coros")
        for needle in ('_supervise(_session_vwap_loop, "session_vwap")',
                       '_supervise(_vwap_mr_loop, "vwap_mr")'):
            assert src.index(needle) < gather_at


class TestKillSwitchDoctrine:
    def test_mr_loop_self_gates_on_enabled(self):
        body = _vwap_mr_body()
        assert 'getattr(config, "vwap_mr_enabled", False)' in body
        assert '"vwap_mr_disabled"' in body

    def test_session_loop_self_gates_on_enabled(self):
        body = _session_vwap_body()
        assert 'getattr(config, "vwap_mr_enabled", False)' in body
        assert "session_vwap_enabled()" in body

    def test_session_loop_off_state_touches_no_state(self):
        body = _session_vwap_body()
        gate_at = body.index('getattr(config, "vwap_mr_enabled", False)')
        return_at = body.index("return", gate_at)
        # between the kill-switch read and the early return there is no
        # store construction (zero state touched when off)
        assert "SessionVwapStore(" not in body[gate_at:return_at]


class TestSizingDoctrine:
    def test_loop_never_routes_through_entry_verdict(self):
        body = _vwap_mr_body()
        assert "entry_verdict" not in body

    def test_own_margin_knobs_read(self):
        body = _vwap_mr_body()
        assert "vwap_mr_margin_usd" in body
        assert "vwap_mr_margin_budget_usd" in body

    def test_leverage_capped_by_asset_config(self):
        body = _vwap_mr_body()
        assert 'max_leverage' in body


class TestHaltDoctrine:
    def test_halt_gates_entries_not_exits(self):
        body = _vwap_mr_body()
        # halt check appears exactly once — in the entry-eligibility
        # section, AFTER the working-row exit pass
        exit_pass_at = body.index("_verdict = exit_verdict")
        halt_at = body.index("_trading_halted[0]")
        assert halt_at > exit_pass_at


class TestJournalContract:
    def test_strategy_tag_and_personality(self):
        body = _vwap_mr_body()
        assert 'strategy_tag="vwap_reversion"' in body
        assert 'personality="CAMPAIGN"' in body

    def test_clordid_prefix(self):
        body = _vwap_mr_body()
        assert 'f"vwap-{' in body

    def test_provenance_registry_written(self):
        body = _vwap_mr_body()
        assert "_latefill_evictions[_sym]" in body
        assert '"reason": "vwap_mr"' in body

    def test_ttl_cancel_journals_rejected(self):
        body = _vwap_mr_body()
        assert 'exit_reason="vwap_ttl_cancel"' in body
        assert 'outcome="rejected"' in body


class TestLeverageDoctrine:
    def test_restore_honors_campaign_hold(self):
        body = _vwap_mr_body()
        assert "_fc_lev_state.get(_sym" in body

    def test_set_place_restore_idiom(self):
        body = _vwap_mr_body()
        assert body.count("update_leverage_with_fallback") == 2


class TestBrainImports:
    def test_brains_importable_and_doctrine_intact(self):
        # AMD doctrine: trigger 1.5%, stop 2.75% (2.0 + 0.75 wider),
        # tp = 0.8 x |dev| + 0.75 — pinned here so a brain edit cannot
        # silently drift the wired geometry.
        now = 13 * 3600 + 45 * 60   # 13:45 UTC (epoch secs, inside core)
        sig = fade_signal("AMD-USD", 100.0, -1.6, now, 0, False)
        assert sig is not None
        assert sig.direction == "long"
        assert abs(sig.stop - 100.0 * (1 - 2.75 / 100)) < 1e-9
        expected_tp = 100.0 * (1 + (0.8 * 1.6 + 0.75) / 100)
        assert abs(sig.tp - expected_tp) < 1e-9
        assert sig.max_hold_s == 3600.0
        assert sig.min_hold_s == 900.0

    def test_core_hours_gate_hard(self):
        assert core_hours_active(13 * 3600 + 30 * 60) is True
        assert core_hours_active(13 * 3600 + 29 * 60) is False
        assert core_hours_active(20 * 3600) is False

    def test_exit_verdict_priority_stop_first(self):
        sig = fade_signal("AMD-USD", 100.0, -1.6, 13 * 3600 + 45 * 60,
                          0, False)
        out = exit_verdict(sig, sig.stop - 0.01, 101.0, 120.0)
        assert out is not None and out[0] == "stop"


class TestSessionVwapIntegration:
    def test_store_roundtrip_with_unit_volume(self, tmp_path):
        # The caller-side unit-volume doctrine: zero-volume bars fed as
        # v=1.0 accumulate (time-weighted anchor) instead of going dark.
        store = SessionVwapStore(["AMD-USD"], log_dir=str(tmp_path),
                                 time_fn=lambda: 0.0)
        # 14:00 UTC on 2026-12-23 = epoch for the session anchor day
        import datetime as _dt
        bar_ts = _dt.datetime(2026, 12, 23, 14, 0, 0,
                              tzinfo=_dt.timezone.utc).timestamp()
        assert store.update("AMD-USD", bar_ts, 101.0, 99.0, 100.0, 1.0)
        acc = store.get("AMD-USD")
        assert acc is not None
        assert acc.vwap() == 100.0   # typical (101+99+100)/3 = 100
        assert acc.bars_seen() == 1
        dev = acc.deviation_pct(100.0)
        assert dev is not None and abs(dev) < 1e-9
