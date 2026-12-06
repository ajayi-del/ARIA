"""Pins for W3 MAE-conditional de-risk (2026-12-06).

Brain: TP1 resolution (seed → 2R fallback), halfway geometry, the two-leg
fire rule (deep trough AND halfway recovery, one shot). Executor: bank 50%
of venue qty + fee-positive BE stop resize on the residual, dust guards,
kill switch, one-shot stamp.
"""

from __future__ import annotations

import json
from pathlib import Path

from prop_harness.brains import mae_derisk as mae
from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor


def _open_bracket(**over):
    row = {
        "semantic_id": "sid-w3",
        "asset": "BTC",
        "side": "buy",
        "status": "open",
        "entry_ref": "100.0",
        "stop_price": "98.0",
        "risk_usd": 10.0,
        "quantity": "1.0",
        "seed": {"qty": "1.0", "entry_ref": "100.0", "stop_price": "98.0",
                 "tp1_price": "104.0", "seed_r_usd": 10.0},
        "mae_trough_r": -0.7,
    }
    row.update(over)
    return row


# ---- brain ---------------------------------------------------------------


def test_tp1_seed_preferred_then_2r_fallback():
    assert mae.tp1_for(_open_bracket()) == 104.0
    no_seed = _open_bracket(seed={})
    assert mae.tp1_for(no_seed) == 100.0 + 2.0 * 2.0
    sell = _open_bracket(side="sell", stop_price="102.0", seed={})
    assert mae.tp1_for(sell) == 100.0 - 2.0 * 2.0
    assert mae.tp1_for(_open_bracket(seed={}, stop_price="101.0")) is None


def test_halfway_level():
    assert mae.halfway_level("buy", 100.0, 104.0) == 102.0
    assert mae.halfway_level("sell", 100.0, 96.0) == 98.0
    assert mae.halfway_level("buy", 100.0, 99.0) is None  # TP1 wrong side
    assert mae.halfway_level("buy", None, 104.0) is None


def test_verdict_fires_on_trough_plus_halfway_recovery():
    v = mae.derisk_verdict(_open_bracket(), 102.0)
    assert v is not None
    assert v["halfway"] == 102.0 and v["tp1"] == 104.0
    assert v["mae_trough_r"] == -0.7


def test_verdict_needs_both_legs():
    # Shallow trough: recovery alone never fires (clean winner — trail owns).
    assert mae.derisk_verdict(
        _open_bracket(mae_trough_r=-0.3), 103.0) is None
    # Deep trough but mark short of halfway.
    assert mae.derisk_verdict(_open_bracket(), 101.9) is None
    # No trough reading → abstain.
    assert mae.derisk_verdict(_open_bracket(mae_trough_r=None), 103.0) is None
    # Already derisked → one shot.
    assert mae.derisk_verdict(
        _open_bracket(mae_derisked=True), 103.0) is None
    # Not open / bad mark → abstain.
    assert mae.derisk_verdict(_open_bracket(status="closed"), 103.0) is None
    assert mae.derisk_verdict(_open_bracket(), None) is None


def test_verdict_short_mirrored():
    b = _open_bracket(side="sell", stop_price="102.0",
                      seed={"tp1_price": "96.0"})
    assert mae.derisk_verdict(b, 98.0) is not None   # halfway = 98
    assert mae.derisk_verdict(b, 98.1) is None


# ---- executor ------------------------------------------------------------


class _FakeClient:
    account_id = "acct_test"

    def __init__(self, *, mark_px=None, qty="1.0"):
        self.mark_px = mark_px
        self.qty = qty
        self.reduced: list[tuple[str, float]] = []
        self.placed: list[dict] = []
        self.orders: list[dict] = []

    def mark(self, asset):
        return self.mark_px

    def reduce_position(self, asset, qty):
        self.reduced.append((asset, float(qty)))
        return [{"ok": True}]

    def place_orders(self, body):
        self.placed.append(body)
        return [{"orderId": f"o{len(self.placed)}"}]

    def get_open_orders(self, base=None):
        return list(self.orders)

    def cancel_order(self, oid):
        return None

    def get_positions(self, status="open", base=None):
        return []


def _make_exec(tmp_path: Path, client: _FakeClient, **over) -> ProprExecutor:
    cfg = PropConfig(**dict(enabled=True, state_root=tmp_path,
                            profile="evaluation", venue="propr",
                            stop_arbiter_enabled=False, **over))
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


def _pos(qty="1.0"):
    return {"quantity": qty, "positionId": "p1", "unrealizedPnl": "3.0"}


def test_derisk_banks_half_and_stamps(tmp_path):
    client = _FakeClient(mark_px=102.5, qty="1.0")
    ex = _make_exec(tmp_path, client)
    b = _open_bracket()
    assert ex.mae_derisk_bracket(b, _pos(), 102.5) is True
    assert client.reduced == [("BTC", 0.5)]
    assert b["mae_derisked"] is True
    ev = [e for e in _events(tmp_path) if e["type"] == "mae_derisk_banked"]
    assert ev and float(ev[-1]["qty_after"]) == 0.5
    assert ev[-1]["mae_trough_r"] == -0.7


def test_derisk_one_shot(tmp_path):
    client = _FakeClient(mark_px=102.5)
    ex = _make_exec(tmp_path, client)
    b = _open_bracket()
    assert ex.mae_derisk_bracket(b, _pos(), 102.5) is True
    assert ex.mae_derisk_bracket(b, _pos(qty="0.5"), 102.6) is False
    assert len(client.reduced) == 1


def test_derisk_no_fire_without_recovery(tmp_path):
    client = _FakeClient(mark_px=100.5)  # below halfway 102
    ex = _make_exec(tmp_path, client)
    b = _open_bracket()
    assert ex.mae_derisk_bracket(b, _pos(), 100.5) is False
    assert client.reduced == []
    assert "mae_derisked" not in b


def test_derisk_dust_guard(tmp_path):
    # qty_after notional 0.25 × 102.5 ≈ $25.6 ≥ 12 — passes. Now 0.02:
    client = _FakeClient(mark_px=102.5, qty="0.02")
    ex = _make_exec(tmp_path, client)
    b = _open_bracket()
    assert ex.mae_derisk_bracket(b, _pos(qty="0.02"), 102.5) is False
    assert client.reduced == []


def test_derisk_kill_switch(tmp_path):
    client = _FakeClient(mark_px=102.5)
    ex = _make_exec(tmp_path, client, mae_derisk_enabled=False)
    b = _open_bracket()
    assert ex.mae_derisk_bracket(b, _pos(), 102.5) is False
    assert client.reduced == []
    assert "mae_derisked" not in b


def test_derisk_reduce_failure_no_stamp(tmp_path):
    class _Boom(_FakeClient):
        def reduce_position(self, asset, qty):
            raise RuntimeError("venue down")

    client = _Boom(mark_px=102.5)
    ex = _make_exec(tmp_path, client)
    b = _open_bracket()
    assert ex.mae_derisk_bracket(b, _pos(), 102.5) is False
    assert "mae_derisked" not in b
    types = [e["type"] for e in _events(tmp_path)]
    assert "mae_derisk_failed" in types
