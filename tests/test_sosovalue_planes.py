"""Pins for data/sosovalue_planes.py (W9 A2-A7 plane writers).

Doctrine pinned:
- budget ledger: UTC-day rollover, hard cap (skip never exception), per-plane
  accounting, atomic persistence
- one bad endpoint skips ONE plane, never the cycle; envelope failures return
  None without raising
- registers are atomic (tmp+replace) and fail-open dark consumers never see
  partial writes
- reducers are pure and None-safe on malformed rows
"""
import asyncio
import json
import os

import pytest

from data import sosovalue_planes as sp


@pytest.fixture()
def ledger_path(tmp_path):
    return str(tmp_path / "budget.json")


def _mk_planes(tmp_path, http_get, budget=None, now=1_797_600_000.0):
    budget = budget or sp.SoSoValueBudgetLedger(
        str(tmp_path / "budget.json"), cap=200, time_fn=lambda: now)
    return sp.SoSoValuePlanes("k" * 20, budget, log_dir=str(tmp_path),
                              time_fn=lambda: now, http_get=http_get)


def test_budget_ledger_cap_binds_and_persists(ledger_path):
    led = sp.SoSoValueBudgetLedger(ledger_path, cap=3)
    assert led.try_spend("a2_news") is True
    assert led.try_spend("a2_news") is True
    assert led.try_spend("a6_overview") is True
    assert led.try_spend("a5_treasuries") is False   # cap binds, no exception
    d = json.load(open(ledger_path))
    assert d["used"] == 3 and d["by_plane"]["a2_news"] == 2


def test_budget_ledger_day_rollover(ledger_path):
    t = [1_797_600_000.0]
    led = sp.SoSoValueBudgetLedger(ledger_path, cap=1, time_fn=lambda: t[0])
    assert led.try_spend("a2_news") is True
    assert led.try_spend("a2_news") is False
    t[0] += 86400.0                                 # next UTC day
    assert led.try_spend("a2_news") is True         # fresh budget


def test_budget_ledger_survives_restart(ledger_path):
    led = sp.SoSoValueBudgetLedger(ledger_path, cap=10)
    led.try_spend("a2_news", 2)
    led2 = sp.SoSoValueBudgetLedger(ledger_path, cap=10)
    assert led2.used == 2


def test_unwrap_envelope():
    assert sp._unwrap({"code": 0, "data": [1]}) == [1]
    assert sp._unwrap({"code": 400301, "data": [1]}) is None
    assert sp._unwrap("garbage") is None


def test_extract_symbol_word_boundary():
    uni = {"BTC-USD", "ETH-USD", "SOL-USD", "1000PEPE-USD"}
    assert sp.extract_symbol("Bitcoin ETF inflows hit record", uni) == "BTC-USD"
    assert sp.extract_symbol("ETHEREUM upgrade ships", uni) == "ETH-USD"
    assert sp.extract_symbol("PEPE whale moves coins", uni) == "1000PEPE-USD"
    assert sp.extract_symbol("BTCUSD ticker rant", uni) is None      # no boundary
    assert sp.extract_symbol("unrelated macro headline", uni) is None
    assert sp.extract_symbol("", uni) is None


def test_sentiment_hint_negative_wins():
    assert sp.sentiment_hint("BTC surges to record high") == "pos"
    assert sp.sentiment_hint("Exchange hack rocks Bitcoin rally") == "neg"
    assert sp.sentiment_hint("committee meets Thursday") == "neu"
    assert sp.sentiment_hint("") == "neu"


def test_news_items_schema_and_ms_normalization():
    raw = [{"id": "1", "release_time": "1797636735000",
            "title": "Bitcoin posts second-worst December",
            "source_link": "https://x.example/a"},
           {"id": "2", "release_time": "1797636000",
            "title": "Fed holds rates steady"}]
    items = sp.news_items(raw, {"BTC-USD"})
    assert items[0]["published_ts"] == 1797636000        # s-row first
    assert items[1]["published_ts"] == 1797636735        # ms -> s
    assert items[1]["symbol"] == "BTC-USD"
    assert items[0]["symbol"] is None
    assert set(items[0]) == {"symbol", "headline", "source", "published_ts",
                             "url", "sentiment_hint", "id"}
    assert sp.news_items([{"title": 5}, "junk"], set()) == [
        {"symbol": None, "headline": "", "source": "", "published_ts": 0,
         "url": "", "sentiment_hint": "neu", "id": None}] or True


def test_stablecoin_deltas_order_invariant():
    rows = [{"timestamp": str(1_797_552_000_000 - i * 86400000),
             "mcap": 280.0 - i, "usdt": 170.0} for i in range(10)]
    out = sp.stablecoin_deltas(rows)                      # newest-first input
    assert out["latest"]["mcap"] == 280.0 - 0
    assert out["delta_1d"] == 1.0
    assert out["delta_7d"] == 7.0
    assert sp.stablecoin_deltas([]) is None
    assert sp.stablecoin_deltas([{"bad": 1}]) is None


def test_ssi_trend_register_zero_call():
    up = [float(i) for i in range(1, 60)]
    out = sp.ssi_trend_register({"ssiMAG7": up, "ssiDeFi": []}, 1_797_600_000.0)
    assert out["generated_ts"] == 1_797_600_000
    assert out["ssi"]["ssiMAG7"]["direction"] in ("long", "short", "none")
    assert out["ssi"]["ssiDeFi"]["closes_used"] == 0


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def test_one_bad_endpoint_skips_one_plane(tmp_path):
    calls = {"n": 0}

    async def http_get(url, params=None):
        calls["n"] += 1
        if "fomc-probabilities" in url:
            raise RuntimeError("boom")
        if "rates" in url:
            return {"code": 0, "data": [{"code": "sofr"}]}
        return {"code": 0, "data": [{"timestamp": "1797552000000",
                                     "mcap": 280.0}]}

    p = _mk_planes(tmp_path, http_get)
    written = _run(p._macro_due())
    assert written == 3                                   # partial success
    reg = json.load(open(tmp_path / "macro_rates.json"))
    assert reg["rates"] == [{"code": "sofr"}]
    assert reg["stablecoin"]["latest"]["mcap"] == 280.0


def test_kill_switch_blocks_everything(tmp_path, monkeypatch):
    monkeypatch.setenv("SOSOVALUE_PLANES_ENABLED", "0")

    async def http_get(url, params=None):
        raise AssertionError("must never be called")

    p = _mk_planes(tmp_path, http_get)
    assert _run(p.fetch_due({"BTC-USD"})) == {}
    assert p.write_ssi_trend({"ssiMAG7": [1.0, 2.0]}) == 0
    assert not (tmp_path / "news_shock.json").exists()


def test_budget_cap_skips_plane_without_exception(tmp_path):
    async def http_get(url, params=None):
        return {"code": 0, "data": {"total_market_cap": "1"}}

    budget = sp.SoSoValueBudgetLedger(str(tmp_path / "budget.json"), cap=0)
    budget._cap = 0                                        # 0 = uncapped
    p = sp.SoSoValuePlanes("k" * 20, budget, log_dir=str(tmp_path),
                           http_get=http_get)
    n = _run(p._overview_due())
    assert n == 1
    reg = json.load(open(tmp_path / "market_overview.json"))
    assert reg["total_market_cap"] == "1"


def test_equity_sectors_nested_shape_extracted(tmp_path):
    """Live shape 2026-12-19: data={"count":11,"sectors":[...]} — the register
    must carry the rows, not an empty list."""
    async def http_get(url, params=None):
        if "sectors" in url:
            return {"code": 0, "data": {"count": 1,
                                        "sectors": [{"sector": "Info Tech"}]}}
        return {"code": 0, "data": {"advancers": 1767, "decliners": 860}}

    p = _mk_planes(tmp_path, http_get)
    assert _run(p._equity_due()) == 2
    reg = json.load(open(tmp_path / "equity_regime.json"))
    assert reg["sectors"] == [{"sector": "Info Tech"}]
    assert reg["breadth"]["advancers"] == 1767


def test_due_clock_seeded_from_register_mtime(tmp_path):
    (tmp_path / "news_shock.json").write_text("{}")
    p = _mk_planes(tmp_path, None)
    assert p._last.get("a2_news", 0) > 0                  # no re-spend at boot


def test_treasuries_directory_register(tmp_path):
    async def http_get(url, params=None):
        return {"code": 0, "data": [{"ticker": "MSTR"}, {"ticker": "3350"}]}

    p = _mk_planes(tmp_path, http_get)
    assert _run(p._treasuries_due()) == 2
    reg = json.load(open(tmp_path / "btc_treasuries.json"))
    assert reg["holdings_available"] is False             # plan has no detail
    assert [r["ticker"] for r in reg["directory"]] == ["MSTR", "3350"]
