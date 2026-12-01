"""Pins: algedonic flatten polarity (S0 2026-12-01).

disable_flattens=False (default) MUST flatten on LOCKED/BREACHED.
disable_flattens=True MUST skip flatten while still latching.
"""

from __future__ import annotations

import inspect
from pathlib import Path

from prop_harness import main as ph_main
from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor


class _FakeClient:
    account_id = "acct1"

    def __init__(self):
        self.closed: list[str] = []
        self.positions: list[dict] = [
            {"asset": "BTC", "quantity": "0.1", "positionId": "p1",
             "unrealizedPnl": "0", "realizedPnl": "0",
             "entryPrice": "100", "markPrice": "100"},
        ]

    def get_equity(self):
        return 100.0  # below typical floor → BREACHED

    def get_positions(self, status="open"):
        return list(self.positions)

    def close_position(self, asset):
        self.closed.append(asset)

    def get_open_orders(self, base=None):
        return []

    def place_orders(self, body):
        return []

    def cancel_order(self, order_id):
        return {}

    def cancel_all_open(self, base=None):
        return {}


def _harness(tmp_path: Path, *, disable_flattens: bool) -> ph_main.Harness:
    cfg = PropConfig(
        enabled=True, state_root=tmp_path, venue="propr",
        disable_flattens=disable_flattens,
        initial_balance=5000.0, internal_floor_usd=150.0,
        hl_plane_enabled=False, hl_cascade_enabled=False,
        crypto_min_coh_fire_enabled=False,
    )
    (tmp_path / "journal").mkdir(exist_ok=True)
    client = _FakeClient()
    budget = BudgetBrain(tmp_path / "budget.json")
    budget.roll(headroom=150.0)
    dd = DrawdownBrain(tmp_path / "dd.json", floor_line=cfg.floor_line,
                       floor_usd=cfg.internal_floor_usd)
    # Seed an open bracket so flatten_all has work.
    ex = ProprExecutor(cfg, client, budget, dd)
    reg = ex._registry()
    reg["brackets"].append({
        "semantic_id": "prop-acct1-BTC-1", "asset": "BTC", "side": "buy",
        "quantity": "0.1", "risk_usd": 5.0, "entry_ref": "100",
        "stop_price": "95", "status": "open", "absence_count": 0,
    })
    ex._save_registry(reg)
    h = ph_main.Harness.__new__(ph_main.Harness)
    h.config = cfg
    h.client = client
    h.budget = budget
    h.drawdown = dd
    h.executor = ex
    h.journal = tmp_path / "journal" / "events.jsonl"
    h.algedonic_path = tmp_path / "algedonic.json"
    h.hl_marks = None
    h.hl_plane = None
    h._algedonic_enforce_logged = set()
    return h


def test_source_polarity_is_not_disable_flattens():
    src = inspect.getsource(ph_main.Harness.equity_poll)
    assert "if not self.config.disable_flattens:" in src
    assert "if self.config.disable_flattens:\n" not in src.replace(
        "if not self.config.disable_flattens:\n", "")


def test_algedonic_flattens_when_disable_flattens_false(tmp_path):
    h = _harness(tmp_path, disable_flattens=False)
    h.equity_poll()
    assert h.client.closed, "default must flatten on BREACHED"
    assert h.algedonic_path.exists()


def test_algedonic_skips_flatten_when_disable_flattens_true(tmp_path):
    h = _harness(tmp_path, disable_flattens=True)
    h.equity_poll()
    assert h.client.closed == []
    assert h.algedonic_path.exists()
