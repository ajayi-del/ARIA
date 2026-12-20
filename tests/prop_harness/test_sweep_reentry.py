"""Pins for W2 sweep re-entry (2026-12-06).

Brain: quick-invalidation classifier, reclaim verdict, behind-entry level,
re-entry risk, watcher TTL. Executor: watcher arm/skip, reclaim → conveyor
seed (source="sweep_reentry"), signal-gate bypass at arm, ONE-SHOT terminal
semantics (stale/ttl/venue-reject → cancelled, never re-cooloff), tap-reowns
consume, one-shot dedupe, kill switch.
"""

from __future__ import annotations

import json
from pathlib import Path

from prop_harness.brains import sweep_reentry as swe
from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor
from prop_harness.io.propr_client import ProprAPIError


NOW = 1_800_000_000.0


def _closed_bracket(**over):
    row = {
        "semantic_id": "sid-parent-1",
        "asset": "BTC",
        "side": "buy",
        "status": "closed",
        "entry_ref": "100.0",
        "stop_price": "98.0",
        "risk_usd": 10.0,
        "opened_ts": NOW - 300.0,
        "closed_ts": NOW - 10.0,
        "realized_pnl_final": -8.0,
    }
    row.update(over)
    return row


# ---- brain ---------------------------------------------------------------


def test_arm_verdict_qualifying_loss_close():
    v = swe.arm_verdict(_closed_bracket(), now=NOW)
    assert v is not None
    assert v["asset"] == "BTC" and v["side"] == "buy"
    assert v["entry_ref"] == 100.0 and v["birth_stop"] == 98.0
    assert v["w"] == 2.0 and v["parent_risk_usd"] == 10.0
    assert v["hold_s"] == 290.0 and v["parent_pnl"] == -8.0


def test_arm_verdict_rejects_win_and_slow_and_open():
    assert swe.arm_verdict(_closed_bracket(realized_pnl_final=0.0),
                           now=NOW) is None
    assert swe.arm_verdict(_closed_bracket(realized_pnl_final=3.0),
                           now=NOW) is None
    slow = _closed_bracket(opened_ts=NOW - 5000.0, closed_ts=NOW - 10.0)
    assert swe.arm_verdict(slow, now=NOW) is None
    assert swe.arm_verdict(_closed_bracket(status="open"), now=NOW) is None


def test_arm_verdict_fail_closed_on_bad_geometry():
    assert swe.arm_verdict(_closed_bracket(stop_price="101.0"),
                           now=NOW) is None  # buy: w < 0
    assert swe.arm_verdict(_closed_bracket(risk_usd=0.0), now=NOW) is None
    assert swe.arm_verdict(_closed_bracket(side="flat"), now=NOW) is None
    assert swe.arm_verdict(_closed_bracket(entry_ref="abc"), now=NOW) is None
    assert swe.arm_verdict(_closed_bracket(closed_ts=None), now=NOW) is None
    assert swe.arm_verdict("nope", now=NOW) is None


def test_arm_verdict_short_side_mirrored():
    v = swe.arm_verdict(_closed_bracket(side="sell", entry_ref="100.0",
                                        stop_price="102.0"), now=NOW)
    assert v is not None and v["side"] == "sell" and v["w"] == 2.0


def test_arm_verdict_abort_scratch_never_recycles():
    # The 2026-12-20 hyro churn class: flattened at birth by the rebase
    # cap breach — 51s hold, same-price close, only fee drag (−0.11R).
    scratch = _closed_bracket(opened_ts=NOW - 61.0, closed_ts=NOW - 10.0,
                              realized_pnl_final=-1.1)  # hold 51s, −0.11R
    assert swe.arm_verdict(scratch, now=NOW) is None
    # Deep-enough loss inside the hold window IS a real invalidation.
    deep = _closed_bracket(opened_ts=NOW - 61.0, closed_ts=NOW - 10.0,
                           realized_pnl_final=-5.0)  # hold 51s, −0.5R
    assert swe.arm_verdict(deep, now=NOW) is not None
    # Kill switch off = legacy (the scratch arms again).
    assert swe.arm_verdict(scratch, now=NOW,
                           scratch_guard_enabled=False) is not None


def test_arm_verdict_scratch_boundaries():
    # Hold exactly AT the floor is not a scratch (guard is strict <).
    edge = _closed_bracket(opened_ts=NOW - 130.0, closed_ts=NOW - 10.0,
                           realized_pnl_final=-1.1)  # hold 120s
    assert swe.arm_verdict(edge, now=NOW) is not None
    # Loss exactly AT −0.20R is the floor, not a scratch (strict >).
    at_floor = _closed_bracket(opened_ts=NOW - 61.0, closed_ts=NOW - 10.0,
                               realized_pnl_final=-2.0)
    assert swe.arm_verdict(at_floor, now=NOW) is not None
    just_shy = _closed_bracket(opened_ts=NOW - 61.0, closed_ts=NOW - 10.0,
                               realized_pnl_final=-1.99)
    assert swe.arm_verdict(just_shy, now=NOW) is None


def test_arm_verdict_freshness_window():
    # 2026-12-20 live finding: 16-day-old closes re-armed every 3×TTL.
    ancient = _closed_bracket(opened_ts=NOW - 1_400_000.0 - 300.0,
                              closed_ts=NOW - 1_400_000.0)  # hold 300s
    assert swe.arm_verdict(ancient, now=NOW) is None
    # Just inside the window arms.
    recent = _closed_bracket(opened_ts=NOW - 7000.0, closed_ts=NOW - 6700.0)
    assert swe.arm_verdict(recent, now=NOW) is not None
    # None / ≤0 = legacy (no window).
    assert swe.arm_verdict(ancient, now=NOW,
                           max_close_age_s=None) is not None
    assert swe.arm_verdict(ancient, now=NOW,
                           max_close_age_s=0.0) is not None


def test_reclaim_verdict():
    assert swe.reclaim_verdict("buy", 100.0, 100.0) is True
    assert swe.reclaim_verdict("buy", 100.01, 100.0) is True
    assert swe.reclaim_verdict("buy", 99.99, 100.0) is False
    assert swe.reclaim_verdict("sell", 99.99, 100.0) is True
    assert swe.reclaim_verdict("sell", 100.01, 100.0) is False
    assert swe.reclaim_verdict("buy", None, 100.0) is False


def test_reentry_level_kappa_behind_entry():
    assert swe.reentry_level("buy", 100.0, 98.0) == 100.0 - 0.30 * 2.0
    assert swe.reentry_level("sell", 100.0, 102.0) == 100.0 + 0.30 * 2.0
    assert swe.reentry_level("buy", 100.0, 101.0) is None
    assert swe.reentry_level("buy", None, 98.0) is None


def test_reentry_risk_and_ttl():
    assert swe.reentry_risk(10.0) == 5.0
    assert swe.reentry_risk(0.0) is None
    assert swe.reentry_risk(None) is None
    w = {"armed_ts": NOW - 100.0}
    assert swe.watcher_expired(w, NOW) is False
    assert swe.watcher_expired({"armed_ts": NOW - 8000.0}, NOW) is True
    assert swe.watcher_expired({}, NOW) is True


# ---- executor ------------------------------------------------------------


class _FakeClient:
    account_id = "acct_test"

    def __init__(self, *, mark_px=None):
        self.mark_px = mark_px
        self.placed: list[dict] = []
        self.cancelled: list[str] = []
        self.orders: list[dict] = []
        self.positions: list[dict] = []
        self.reject: Exception | None = None

    def mark(self, asset):
        return self.mark_px

    def get_open_orders(self, base=None):
        return list(self.orders)

    def cancel_order(self, oid):
        self.cancelled.append(oid)

    def place_orders(self, body):
        if self.reject is not None:
            raise self.reject
        self.placed.append(body)
        return [{"orderId": f"o{len(self.placed)}"}]

    def get_positions(self, status="open", base=None):
        return list(self.positions)


def _make_exec(tmp_path: Path, client: _FakeClient, **over) -> ProprExecutor:
    cfg = PropConfig(**dict(enabled=True, state_root=tmp_path,
                            profile="evaluation", venue="propr", **over))
    (tmp_path / "journal").mkdir(exist_ok=True)
    dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0,
                       floor_usd=150.0)
    dd.update(5000.0)
    budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0,
                         divisor=10.0, floor_budget=40.0)
    budget.roll(150.0)
    ex = ProprExecutor(cfg, client, budget, dd)
    ex.mark_fn = client.mark
    return ex


def _events(tmp_path: Path) -> list[dict]:
    out = []
    for p in sorted((tmp_path / "journal").glob("*.jsonl")):
        for line in p.read_text().splitlines():
            if line.strip():
                out.append(json.loads(line))
    return out


def test_tick_arms_watcher_on_qualifying_close(tmp_path):
    ex = _make_exec(tmp_path, _FakeClient(mark_px=99.0))  # below entry: no reclaim
    ex.sweep_reentry_tick([_closed_bracket()], now=NOW)
    rows = ex._sweep_watchers().get("watchers", {})
    assert "sid-parent-1" in rows
    assert rows["sid-parent-1"]["status"] == "watching"
    types = [e["type"] for e in _events(tmp_path)]
    assert "sweep_reentry_armed" in types
    assert "sweep_reentry_triggered" not in types


def test_tick_ignores_non_qualifying(tmp_path):
    ex = _make_exec(tmp_path, _FakeClient(mark_px=101.0))
    ex.sweep_reentry_tick([_closed_bracket(realized_pnl_final=2.0)], now=NOW)
    assert ex._sweep_watchers().get("watchers", {}) == {}


def test_tick_skips_abort_scratch_close(tmp_path):
    # Wiring: the abort-scratch guard flows from config into the arm scan.
    ex = _make_exec(tmp_path, _FakeClient(mark_px=99.0))
    scratch = _closed_bracket(opened_ts=NOW - 61.0, closed_ts=NOW - 10.0,
                              realized_pnl_final=-1.1)  # hold 51s, −0.11R
    ex.sweep_reentry_tick([scratch], now=NOW)
    assert ex._sweep_watchers().get("watchers", {}) == {}
    types = [e["type"] for e in _events(tmp_path)]
    assert "sweep_reentry_armed" not in types


def test_tick_abort_guard_kill_switch_off_arms_legacy(tmp_path):
    ex = _make_exec(tmp_path, _FakeClient(mark_px=99.0),
                    sweep_reentry_abort_guard_enabled=False)
    scratch = _closed_bracket(opened_ts=NOW - 61.0, closed_ts=NOW - 10.0,
                              realized_pnl_final=-1.1)
    ex.sweep_reentry_tick([scratch], now=NOW)
    rows = ex._sweep_watchers().get("watchers", {})
    assert "sid-parent-1" in rows


def test_tick_skips_ancient_close(tmp_path):
    ex = _make_exec(tmp_path, _FakeClient(mark_px=99.0))
    ancient = _closed_bracket(opened_ts=NOW - 1_400_000.0 - 300.0,
                              closed_ts=NOW - 1_400_000.0)
    ex.sweep_reentry_tick([ancient], now=NOW)
    assert ex._sweep_watchers().get("watchers", {}) == {}
    types = [e["type"] for e in _events(tmp_path)]
    assert "sweep_reentry_armed" not in types


def test_tick_freshness_kill_switch_off_arms_legacy(tmp_path):
    ex = _make_exec(tmp_path, _FakeClient(mark_px=99.0),
                    sweep_reentry_freshness_s=0.0)
    ancient = _closed_bracket(opened_ts=NOW - 1_400_000.0 - 300.0,
                              closed_ts=NOW - 1_400_000.0)
    ex.sweep_reentry_tick([ancient], now=NOW)
    rows = ex._sweep_watchers().get("watchers", {})
    assert "sid-parent-1" in rows


def test_reclaim_seeds_conveyor_and_arms_without_fresh_signal(tmp_path):
    client = _FakeClient(mark_px=100.5)  # above entry 100 → reclaim
    ex = _make_exec(tmp_path, client)
    ex.sweep_reentry_tick([_closed_bracket()], now=NOW)
    w = ex._sweep_watchers()["watchers"]["sid-parent-1"]
    assert w["status"] == "seeded"
    lns = ex._lineages()["lineages"]
    assert len(lns) == 1
    ln = lns[0]
    assert ln["source"] == "sweep_reentry"
    assert ln["parent_sid"] == "sid-parent-1"
    assert ln["level"] == 100.0 - 0.30 * 2.0
    assert ln["birth_stop"] == 98.0
    assert ln["birth_risk_usd"] == 5.0 and ln["true_risk_usd"] == 5.0
    assert ln["scratch_notional"] == 0.0
    assert ln["status"] == "cooloff"
    # Conveyor tick arms it — signal cache is EMPTY; the bypass is the pin.
    assert ex._signal_cache.get(("BTC", "buy")) is None
    ex.tick_rebuilds(now=NOW + 1.0)
    ln = ex._lineages()["lineages"][0]
    assert ln["status"] == "armed"
    assert client.placed, "resting limit should be placed"
    order = client.placed[0]["orders"][0]
    assert order["type"] == "limit" and order["timeInForce"] == "GTC"
    assert float(order["price"]) == 99.4
    types = [e["type"] for e in _events(tmp_path)]
    assert "sweep_reentry_triggered" in types
    assert "rebuild_armed" in types


def test_one_shot_stale_cancel_is_terminal(tmp_path):
    client = _FakeClient(mark_px=100.5)
    ex = _make_exec(tmp_path, client)
    ex.sweep_reentry_tick([_closed_bracket()], now=NOW)
    ex.tick_rebuilds(now=NOW + 1.0)
    ln = ex._lineages()["lineages"][0]
    assert ln["status"] == "armed"
    oid = ln["order_id"]
    client.orders = [{"orderId": oid}]
    # Mark runs 2% above the resting level → stale (>1.5%).
    client.mark_px = 101.5
    ex.tick_rebuilds(now=NOW + 60.0)
    ln = ex._lineages()["lineages"][0]
    assert ln["status"] == "cancelled"
    assert "cooloff_until" not in ln or ln.get("cooloff_until", 0) <= NOW
    ev = [e for e in _events(tmp_path)
          if e["type"] == "rebuild_cancelled" and e.get("reason") == "stale"]
    assert ev and ev[-1].get("terminal") is True


def test_one_shot_venue_reject_is_terminal(tmp_path):
    client = _FakeClient(mark_px=100.5)
    client.reject = ProprAPIError(400, 10001, "bad price")
    ex = _make_exec(tmp_path, client)
    ex.sweep_reentry_tick([_closed_bracket()], now=NOW)
    ex.tick_rebuilds(now=NOW + 1.0)
    ln = ex._lineages()["lineages"][0]
    assert ln["status"] == "cancelled"
    # Birth cooloff_until (=seed now) untouched — no 300s re-arm push.
    assert ln["cooloff_until"] == NOW
    ev = [e for e in _events(tmp_path) if e["type"] == "rebuild_arm_failed"]
    assert ev and ev[-1].get("terminal") is True


def test_tap_reowns_consumes_watcher(tmp_path):
    client = _FakeClient(mark_px=99.0)  # no reclaim yet
    ex = _make_exec(tmp_path, client)
    ex.sweep_reentry_tick([_closed_bracket()], now=NOW - 100.0)
    assert (ex._sweep_watchers()["watchers"]["sid-parent-1"]["status"]
            == "watching")
    # Mark reclaims BUT the tap already re-entered the same asset+side.
    client.mark_px = 100.5
    open_row = _closed_bracket(semantic_id="sid-tap", status="open")
    ex.sweep_reentry_tick([_closed_bracket(), open_row], now=NOW)
    w = ex._sweep_watchers()["watchers"]["sid-parent-1"]
    assert w["status"] == "consumed"
    assert ex._lineages()["lineages"] == []
    types = [e["type"] for e in _events(tmp_path)]
    assert "sweep_reentry_consumed" in types


def test_one_shot_dedupe_never_re_seeds(tmp_path):
    client = _FakeClient(mark_px=100.5)
    ex = _make_exec(tmp_path, client)
    br = _closed_bracket()
    ex.sweep_reentry_tick([br], now=NOW)
    assert len(ex._lineages()["lineages"]) == 1
    # Same parent close scanned again (next reconcile): no second seed.
    ex.sweep_reentry_tick([br], now=NOW + 5.0)
    assert len(ex._lineages()["lineages"]) == 1
    rows = ex._sweep_watchers()["watchers"]
    assert rows["sid-parent-1"]["status"] == "seeded"


def test_watcher_ttl_expires(tmp_path):
    client = _FakeClient(mark_px=99.0)  # never reclaims
    ex = _make_exec(tmp_path, client)
    ex.sweep_reentry_tick([_closed_bracket()], now=NOW - 8000.0)
    w = ex._sweep_watchers()["watchers"]["sid-parent-1"]
    assert w["status"] == "watching"
    ex.sweep_reentry_tick([], now=NOW)
    w = ex._sweep_watchers()["watchers"]["sid-parent-1"]
    assert w["status"] == "expired"
    types = [e["type"] for e in _events(tmp_path)]
    assert "sweep_reentry_expired" in types


def test_kill_switch_off(tmp_path):
    ex = _make_exec(tmp_path, _FakeClient(mark_px=100.5),
                    sweep_reentry_enabled=False)
    ex.sweep_reentry_tick([_closed_bracket()], now=NOW)
    assert ex._sweep_watchers().get("watchers", {}) == {}
    assert ex._lineages()["lineages"] == []


def test_live_lineage_blocks_seed(tmp_path):
    client = _FakeClient(mark_px=100.5)
    ex = _make_exec(tmp_path, client)
    # Pre-existing live lineage covering BTC/buy.
    data = ex._lineages()
    data.setdefault("lineages", []).append({
        "lineage_id": "BTC:buy:123", "asset": "BTC", "side": "buy",
        "status": "armed", "level": 99.0, "birth_stop": 98.0,
        "birth_risk_usd": 5.0, "scratches": [], "rebuilds_used": 0})
    ex._save_lineages(data)
    ex.sweep_reentry_tick([_closed_bracket()], now=NOW)
    w = ex._sweep_watchers()["watchers"]["sid-parent-1"]
    assert w["status"] == "consumed"  # seed skipped → consumed, no new row
    assert len(ex._lineages()["lineages"]) == 1
    types = [e["type"] for e in _events(tmp_path)]
    assert "sweep_reentry_seed_skipped" in types


# ---- MFP 409-storm: venue-absent cancel reconciles the ledger ---------

class _Cancel409Client(_FakeClient):
    def cancel_order(self, oid):
        raise ProprAPIError(409, "not_resting",
                            "Only a working order can be canceled.")


class _Cancel500Client(_FakeClient):
    def cancel_order(self, oid):
        raise ProprAPIError(500, "boom", "gateway timeout")


def _seed_armed(ex, **over):
    row = {"lineage_id": "BTC:buy:99", "asset": "BTC", "side": "buy",
           "status": "armed", "level": 99.0, "birth_stop": 98.0,
           "birth_risk_usd": 5.0, "scratches": [], "rebuilds_used": 0,
           "order_id": "oX", "armed_ts": NOW}
    row.update(over)
    data = ex._lineages()
    data.setdefault("lineages", []).append(row)
    ex._save_lineages(data)
    return row


def test_409_absent_stale_cancel_terminal_no_storm(tmp_path):
    # The 2026-12-20 MFP storm: lineage armed in the ledger, venue says
    # not_resting → legacy retried the cancel every tick forever. Fixed:
    # the 409 class reconciles — terminal cancelled, absent event, and a
    # second tick is a no-op (lineage no longer armed).
    client = _Cancel409Client(mark_px=101.5)  # >1.5% from level 99 → stale
    ex = _make_exec(tmp_path, client)
    _seed_armed(ex)
    ex.tick_rebuilds(now=NOW + 60.0)
    ln = ex._lineages()["lineages"][0]
    assert ln["status"] == "cancelled"
    assert "_absent_terminal" not in ln
    evs = _events(tmp_path)
    absent = [e for e in evs if e["type"] == "rebuild_cancel_absent"]
    assert len(absent) == 1 and absent[0]["filled"] is False
    assert not [e for e in evs if e["type"] == "rebuild_cancel_failed"]
    # Second tick: nothing more happens (storm dead).
    ex.tick_rebuilds(now=NOW + 120.0)
    evs2 = _events(tmp_path)
    assert len([e for e in evs2
                if e["type"] == "rebuild_cancel_absent"]) == 1


def test_409_absent_filled_forces_terminal_non_sweep(tmp_path):
    # Non-sweep lineage would normally re-cooloff on a stale cancel, but
    # a suspected fill forces terminal — the adoption path owns the
    # position, never a double-entry re-arm.
    client = _Cancel409Client(mark_px=101.5)
    client.positions = [{"asset": "BTC", "side": "buy", "size": "1"}]
    ex = _make_exec(tmp_path, client)
    _seed_armed(ex)  # no source= → plain scratch lineage (re-cooloff class)
    ex.tick_rebuilds(now=NOW + 60.0)
    ln = ex._lineages()["lineages"][0]
    assert ln["status"] == "cancelled"
    assert "cooloff_until" not in ln
    evs = _events(tmp_path)
    absent = [e for e in evs if e["type"] == "rebuild_cancel_absent"]
    assert len(absent) == 1 and absent[0]["filled"] is True
    canc = [e for e in evs if e["type"] == "rebuild_cancelled"
            and e.get("reason") == "stale"]
    assert canc and canc[-1]["terminal"] is True


def test_409_kill_switch_off_restores_retry_storm(tmp_path):
    ex = _make_exec(tmp_path, _Cancel409Client(mark_px=101.5),
                    rebuild_cancel_absent_fix_enabled=False)
    _seed_armed(ex)
    ex.tick_rebuilds(now=NOW + 60.0)
    ln = ex._lineages()["lineages"][0]
    assert ln["status"] == "armed"  # legacy: never transitions
    evs = _events(tmp_path)
    assert [e for e in evs if e["type"] == "rebuild_cancel_failed"]
    assert not [e for e in evs if e["type"] == "rebuild_cancel_absent"]


def test_unknown_cancel_error_keeps_retrying(tmp_path):
    # A transient 500 is NOT the absent class — the order may still be
    # resting; legacy retry semantics hold.
    ex = _make_exec(tmp_path, _Cancel500Client(mark_px=101.5))
    _seed_armed(ex)
    ex.tick_rebuilds(now=NOW + 60.0)
    ln = ex._lineages()["lineages"][0]
    assert ln["status"] == "armed"
    evs = _events(tmp_path)
    assert [e for e in evs if e["type"] == "rebuild_cancel_failed"]
    assert not [e for e in evs if e["type"] == "rebuild_cancel_absent"]
