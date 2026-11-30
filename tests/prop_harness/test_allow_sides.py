"""Sleeve side gate — route shorts to archer seat (PROP_ALLOW_SIDES)."""

from __future__ import annotations

import json
from pathlib import Path

from prop_harness.io.signal_tap import SignalTap, parse_allow_sides


def test_parse_allow_sides():
    assert parse_allow_sides("") is None
    assert parse_allow_sides("buy") == frozenset({"buy"})
    assert parse_allow_sides("sell,buy") == frozenset({"buy", "sell"})
    assert parse_allow_sides("long") == frozenset({"buy"})
    assert parse_allow_sides("short") == frozenset({"sell"})
    assert parse_allow_sides("nope") is None  # fail-OPEN


def _write_outbox(path: Path, rows: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def test_longs_only_filters_sell(tmp_path: Path):
    cursor = tmp_path / "cursor.json"
    cursor.write_text("{}")
    base = {
        "id": "s1", "symbol": "NVDA-USD", "entry_ref": 150.0,
        "stop_price": 152.0, "ts_ms": 1_700_000_000_000,
        "coherence": 3.5,
    }
    chunk = "\n".join(json.dumps(r) for r in [
        {**base, "id": "sell1", "side": "sell"},
        {**base, "id": "buy1", "side": "buy", "stop_price": 148.0},
    ]) + "\n"
    tap = SignalTap(cursor, allow_sides=frozenset({"buy"}))
    signals, events = tap.consume(
        len(chunk.encode()), chunk, now_ms=1_700_000_000_000 + 1000)
    sides = [s["side"] for s in signals]
    assert sides == ["buy"]
    reasons = [e.get("reason") for e in events if e.get("type") == "tap_filtered"]
    assert "side_not_allowed" in reasons


def test_empty_allow_sides_passes_both(tmp_path: Path):
    cursor = tmp_path / "cursor.json"
    cursor.write_text("{}")
    base = {
        "symbol": "NVDA-USD", "entry_ref": 150.0, "ts_ms": 1_700_000_000_000,
        "coherence": 3.5,
    }
    chunk = "\n".join(json.dumps(r) for r in [
        {**base, "id": "sell1", "side": "sell", "stop_price": 152.0},
        {**base, "id": "buy1", "side": "buy", "stop_price": 148.0},
    ]) + "\n"
    tap = SignalTap(cursor, allow_sides=None)
    signals, _ = tap.consume(
        len(chunk.encode()), chunk, now_ms=1_700_000_000_000 + 1000)
    assert {s["side"] for s in signals} == {"buy", "sell"}
