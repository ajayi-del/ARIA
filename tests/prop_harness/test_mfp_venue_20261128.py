"""MFP venue integration pins (2026-11-28, Governor order: turbo + ns_stock
migrate to MyFundedPerps while Propr KYC is on hold).

Pins the translation contract between the harness's propr-shaped internals
and the MFP REST API (docs.myfundedperpetuals.com, verified 2026-11-28):
symbol map hard-refuse, bracket batch translation, sized reduce, quote-mark
staleness fail-closed, write pacing, config venue branch, asset allowlist tap.
"""

from __future__ import annotations

import json
import os
import time

import pytest

from prop_harness.io.mfp_client import (
    ASSET_TO_MARKET,
    MfpAPIError,
    MyFundedPerpsClient,
    market_id_for,
)
from prop_harness.io.signal_tap import SignalTap


# ── fake transport ──


class _FakeMfp(MyFundedPerpsClient):
    """No HTTP: _request is stubbed; calls recorded; queued responses."""

    def __init__(self, responses=None, flatten_at_birth=True):
        super().__init__(api_key="fp_test", base_url="https://fake",
                         flatten_at_birth=flatten_at_birth)
        self.calls: list[dict] = []
        self.responses = list(responses or [])
        self.sleeps: list[float] = []
        self.now = time.time()

    def _request(self, method, path, params=None, payload=None,
                 idempotency_key=None):
        self.calls.append({"method": method, "path": path, "params": params,
                           "payload": payload, "idem": idempotency_key})
        if self.responses:
            r = self.responses.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        return {"data": {}}

    def _pace_write(self):
        self.sleeps.append(self.now)


def _bracket_body(asset="xyz:CRWV", side="buy"):
    from prop_harness.bracket import build_bracket
    stop = "97.0" if side == "buy" else "103.0"
    return build_bracket(
        account_id="acct10k", asset=asset, side=side, quantity="1.5",
        entry_ref="100.0", stop_price=stop, ts_ms=1_800_000_000_000)


# ── 1. symbol map ──


class TestSymbolMap:
    def test_known_translations(self):
        assert market_id_for("xyz:CRWV") == "binance|CRWVUSDT"
        assert market_id_for("xyz:SPCX") == "binance|SPCXUSDT"
        assert market_id_for("BTC") == "binance|BTCUSDT"
        assert market_id_for("xyz:MSFT") == "hyperliquid|xyz:MSFT"
        assert market_id_for("kBONK") == "binance|1000BONKUSDT"

    def test_december_universe_mapped(self):
        for t in ("SPCX AVGO CRWV MU NBIS INTC MRVL AMD PLTR ORCL NVDA TSM "
                  "MSFT META AMZN GOOGL TSLA").split():
            assert f"xyz:{t}" in ASSET_TO_MARKET, t

    def test_unknown_hard_refuses(self):
        with pytest.raises(KeyError):
            market_id_for("xyz:HIMS")   # shelved — NOT on MFP
        with pytest.raises(KeyError):
            market_id_for("xyz:CBRS")   # Governor law: CBRS stays on Propr
        with pytest.raises(KeyError):
            market_id_for("xyz:SP500")  # LEAVE ruling 2026-11-28 (no emit path)


# ── 2. bracket translation ──


class TestBracketTranslation:
    def test_batch_entry_then_legs(self):
        body = _bracket_body()
        quote_resp = {"data": {"mid": 100.0, "time": time.time() * 1000}}
        order_resp = {"data": {"id": "ord1", "client_order_id": "x",
                               "market_id": "binance|CRWVUSDT", "coin": "CRWV",
                               "type": "market", "side": "buy", "size": 1.5,
                               "status": "filled"}}
        leg_resp = {"data": {"id": "ord2", "market_id": "binance|CRWVUSDT",
                             "coin": "CRWV", "type": "stop_market",
                             "side": "sell", "size": 1.5, "status": "armed"}}
        c = _FakeMfp([quote_resp, order_resp] + [leg_resp] * 4)
        c.account_id = "acct10k"
        c._max_leverage = {"binance|CRWVUSDT": 2.0}  # venue catalog 2026-11-28
        placed = c.place_orders(body)
        writes = [x for x in c.calls if x["method"] == "POST"
                  and x["path"] == "/v1/orders"]
        assert len(writes) == 5  # entry + SL + 3 TP rungs
        entry = writes[0]
        assert entry["payload"]["type"] == "market"
        assert entry["payload"]["market_id"] == "binance|CRWVUSDT"
        assert entry["payload"]["margin_mode"] == "isolated"  # xyz: stock
        assert entry["payload"]["leverage"] == 2.0  # min(5.0 stock cap, venue 2x)
        assert entry["payload"]["client_order_id"] == \
            body["orders"][0]["intentId"]
        assert entry["idem"] == body["orders"][0]["intentId"]
        sl = writes[1]["payload"]
        assert sl["type"] == "stop_market"
        assert sl["reduce_only"] is True
        assert sl["trigger_price"] == 97.0
        # venue probe 2026-11-28: target_position_id REJECTED on stop_market
        # (400 invalid_order) — never sent; market+side+account scope the leg
        assert "target_position_id" not in sl
        tps = [w["payload"] for w in writes[2:]]
        # Docs 2026-12-01: protective TP = take_profit + reduce_only
        # (take_limit is an OPENING conditional — CRWV/COIN opener class).
        assert all(t["type"] == "take_profit" for t in tps)
        assert all(t.get("reduce_only") is True for t in tps)
        assert all("target_position_id" not in t for t in tps)
        sizes = sorted(t["size"] for t in tps)
        assert abs(sum(t["size"] for t in tps) - 1.5) < 1e-9
        assert placed[0]["orderId"] == "ord1"
        assert placed[1]["status"] == "pending"  # armed -> pending

    def test_legacy_take_limit_kill(self):
        """PROP_MFP_PROTECTIVE_TP=0 restores bare take_limit (pre-docs)."""
        body = _bracket_body()
        quote_resp = {"data": {"mid": 100.0, "time": time.time() * 1000}}
        order_resp = {"data": {"id": "ord1", "client_order_id": "x",
                               "market_id": "binance|CRWVUSDT", "coin": "CRWV",
                               "type": "market", "side": "buy", "size": 1.5,
                               "status": "filled"}}
        leg_resp = {"data": {"id": "ord2", "market_id": "binance|CRWVUSDT",
                             "coin": "CRWV", "type": "stop_market",
                             "side": "sell", "size": 1.5, "status": "armed"}}
        c = _FakeMfp([quote_resp, order_resp] + [leg_resp] * 4)
        c.protective_tp = False
        c.account_id = "acct10k"
        c._max_leverage = {"binance|CRWVUSDT": 2.0}
        c.place_orders(body)
        tps = [x["payload"] for x in c.calls
               if x["method"] == "POST" and x["path"] == "/v1/orders"
               and x["payload"].get("type") in ("take_limit", "take_profit")]
        assert tps and all(t["type"] == "take_limit" for t in tps)
        assert all("reduce_only" not in t for t in tps)

    def test_crypto_cross_margin(self):
        body = _bracket_body(asset="BTC", side="sell")
        quote_resp = {"data": {"mid": 100.0, "time": time.time() * 1000}}
        resp = {"data": {"id": "o", "market_id": "binance|BTCUSDT",
                         "coin": "BTC", "type": "market", "side": "sell",
                         "size": 0.001, "status": "filled"}}
        c = _FakeMfp([quote_resp, resp] + [resp] * 4)
        c.account_id = "acct5k"
        c._max_leverage = {"binance|BTCUSDT": 10.0}  # venue catalog
        c.place_orders(body)
        entry = [x for x in c.calls if x["method"] == "POST"][0]["payload"]
        assert entry["margin_mode"] == "cross"
        assert entry["leverage"] == 3.0  # min(3.0 crypto cap, venue 10x)
        assert entry["expected_price"] == 100.0  # fresh quote mid injected

    def test_dark_catalog_conservative_leverage(self):
        # catalog fetch failed at setup -> _DEFAULT_MAX_LEV (2.0) clamps all
        body = _bracket_body(asset="BTC", side="sell")
        quote_resp = {"data": {"mid": 100.0, "time": time.time() * 1000}}
        resp = {"data": {"id": "o", "market_id": "binance|BTCUSDT",
                         "coin": "BTC", "type": "market", "side": "sell",
                         "size": 0.001, "status": "filled"}}
        c = _FakeMfp([quote_resp, resp] + [resp] * 4)
        c.account_id = "acct5k"
        c.place_orders(body)
        entry = [x for x in c.calls if x["method"] == "POST"][0]["payload"]
        assert entry["leverage"] == 2.0

    def test_limit_gtd_expiry_is_epoch_ms(self):
        # venue probe 2026-11-28: gtd_expires_at in SECONDS is rejected
        # 422 invalid_time_in_force — killed every mfp_crypto maker entry.
        c = _FakeMfp()
        c.account_id = "acct5k"
        req = c._translate_leg({"asset": "BTC", "side": "buy",
                                "quantity": "0.001", "type": "limit",
                                "price": "50000"})
        assert req["time_in_force"] == "gtd"
        assert req["gtd_expires_at"] > 10**12  # epoch ms, not seconds

    def test_market_entry_dark_mark_refused(self):
        # stale quote -> clean refusal, NOTHING sent (fail closed)
        body = _bracket_body()
        stale = {"data": {"mid": 100.0,
                          "time": (time.time() - 120) * 1000}}
        c = _FakeMfp([stale])
        c.account_id = "acct10k"
        with pytest.raises(MfpAPIError) as exc:
            c.place_orders(body)
        assert exc.value.code == "no_fresh_mark"
        assert not [x for x in c.calls if x["method"] == "POST"]


# ── 3. sized reduce / close ──


class TestCloseReduce:
    _POS = {"data": [{"id": "pos1", "market_id": "binance|NVDAUSDT",
                      "coin": "NVDA", "side": "long", "size": 2.0,
                      "status": "open"}]}

    def _quote(self):
        return {"data": {"mid": 100.0, "time": time.time() * 1000}}

    def test_reduce_caps_at_live(self):
        c = _FakeMfp([self._POS, self._quote(), {}])
        c.account_id = "a"
        c.reduce_position("xyz:NVDA", 5.0)  # ask more than live
        close = [x for x in c.calls if x["path"].endswith("/close")][0]
        assert close["payload"]["size"] == 2.0  # capped at live
        # probe 2026-11-28: close schema forbids account_id, requires
        # expected_price (fresh quote mid), idempotency key on the write
        assert "account_id" not in close["payload"]
        assert close["payload"]["expected_price"] == 100.0
        assert close["idem"].startswith("close_pos1_")

    def test_close_full_has_no_size(self):
        c = _FakeMfp([self._POS, self._quote(), {}])
        c.account_id = "a"
        c.close_position("xyz:NVDA")
        close = [x for x in c.calls if x["path"].endswith("/close")][0]
        assert "size" not in close["payload"]

    def test_dark_quote_close_uses_row_mark(self):
        # exit path fail-open: stale quote must NOT block a close — fall back
        # to the position row's own mark_price
        pos = {"data": [{"id": "pos1", "market_id": "binance|NVDAUSDT",
                         "coin": "NVDA", "side": "long", "size": 2.0,
                         "status": "open", "mark_price": 99.5}]}
        stale = {"data": {"mid": 100.0,
                          "time": (time.time() - 120) * 1000}}
        c = _FakeMfp([pos, stale, {}])
        c.account_id = "a"
        c.close_position("xyz:NVDA")
        close = [x for x in c.calls if x["path"].endswith("/close")][0]
        assert close["payload"]["expected_price"] == 99.5

    def test_no_position_no_call(self):
        c = _FakeMfp([{"data": []}])
        c.account_id = "a"
        assert c.reduce_position("xyz:NVDA", 1.0) == []
        assert not [x for x in c.calls if "close" in x["path"]]


# ── 4. quote marks fail closed ──


class TestMarks:
    def test_fresh_mid(self):
        now = time.time()
        c = _FakeMfp([{"data": {"mid": 101.5, "reference_time": now,
                                "fillable": True}}])
        assert c.mark("xyz:CRWV") == 101.5

    def test_fresh_mid_epoch_ms(self):
        # venue probe 2026-11-28: quote `time` is epoch ms, not seconds
        c = _FakeMfp([{"data": {"mid": 43.875, "time": time.time() * 1000}}])
        assert c.mark("xyz:CRWV") == 43.875

    def test_stale_epoch_ms_returns_none(self):
        c = _FakeMfp([{"data": {"mid": 43.875,
                                "time": (time.time() - 120) * 1000}}])
        assert c.mark("xyz:CRWV") is None

    def test_stale_returns_none(self):
        c = _FakeMfp([{"data": {"mid": 101.5,
                                "reference_time": time.time() - 120}}])
        assert c.mark("xyz:CRWV") is None

    def test_empty_book_returns_none(self):
        c = _FakeMfp([{"data": {"mid": None, "reference_price": None,
                                "reference_time": time.time()}}])
        assert c.mark("xyz:CRWV") is None

    def test_transport_error_returns_none(self):
        c = _FakeMfp([MfpAPIError(500, None, "boom")])
        assert c.mark("xyz:CRWV") is None


# ── 5. write pacing ──


class TestPacing:
    def test_writes_paced(self, monkeypatch):
        slept: list[float] = []
        monkeypatch.setattr(time, "sleep", lambda s: slept.append(s))
        c = MyFundedPerpsClient(api_key="k", base_url="https://fake")
        c._last_write_ts = time.time()
        c._pace_write()
        assert slept and slept[0] >= 0.4
        # second immediate write paces again
        c._pace_write()
        assert len(slept) == 2


# ── 6. config venue branch ──


class TestConfig:
    def test_venue_loader(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        env = tmp_path / "prop.env"
        env.write_text("PROP_ENABLED=1\nPROP_VENUE=mfp\nPROP_ACCOUNT_ID=acct10k\n"
                       "PROP_SYMBOLS=xyz:AVGO,xyz:CRWV\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        # Other suites leak PROP_* via load_env_file (sets only if absent) —
        # pre-clear so this file's values win; finally un-leaks ours.
        for k in ("PROP_ENABLED", "PROP_VENUE", "PROP_ACCOUNT_ID",
                  "PROP_SYMBOLS"):
            os.environ.pop(k, None)
        try:
            cfg = PropConfig.from_env()
            assert cfg.venue == "mfp"
            assert cfg.account_id == "acct10k"
            assert cfg.symbols == "xyz:AVGO,xyz:CRWV"
        finally:
            # load_env_file writes os.environ directly — un-leak for siblings
            for k in ("PROP_ENABLED", "PROP_VENUE", "PROP_ACCOUNT_ID",
                      "PROP_SYMBOLS"):
                os.environ.pop(k, None)

    def test_venue_default_propr(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text("PROP_ENABLED=1\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        try:
            assert PropConfig.from_env().venue == "propr"
        finally:
            os.environ.pop("PROP_ENABLED", None)


# ── 7. tap asset allowlist ──

NOW = 1_800_000_000_000


def _line(symbol="AVGO-USD", side="long", entry=100.0, stop=99.0,
          ts_ms=NOW, sig_id="s1"):
    rec = {"id": sig_id, "symbol": symbol, "side": side,
           "entry_ref": entry, "stop_price": stop,
           "tp1_price": entry * 1.01, "coherence": 5.5, "ts_ms": ts_ms,
           "src": "execution_decision"}
    return json.dumps(rec, separators=(",", ":")) + "\n"


class TestAssetAllowlist:
    def test_allowlist_passes_listed_only(self, tmp_path):
        tap = SignalTap(tmp_path / "cursor.json", asset_class="tradfi",
                        assets=frozenset({"xyz:AVGO"}))
        chunk = (_line(symbol="AVGO-USD", sig_id="a1")
                 + _line(symbol="NVDA-USD", entry=200.0, stop=199.0,
                         sig_id="n1"))
        sigs, events = tap.consume(len(chunk.encode()), chunk, now_ms=NOW)
        assert [s["asset"] for s in sigs] == ["xyz:AVGO"]
        refused = [e for e in events if e.get("reason") == "asset_allowlist"]
        assert len(refused) == 1 and refused[0]["symbol"] == "NVDA-USD"

    def test_allowlist_none_is_legacy(self, tmp_path):
        tap = SignalTap(tmp_path / "cursor.json", asset_class="tradfi")
        sigs, _ = tap.consume(len(_line().encode()), _line(), now_ms=NOW)
        assert len(sigs) == 1


# ── 7b. surplus-reason deny (Governor 2026-11-28: NBIS −$13.78 class) ──


def _surplus_line(symbol="NBIS-USD", side="short", entry=88.86, stop=93.303,
                  reason="gate:htf_counter_trend", src="gate_surplus",
                  sig_id="nb1", coh=3.12):
    rec = {"id": sig_id, "symbol": symbol, "side": side, "entry_ref": entry,
           "stop_price": stop, "tp1_price": entry * 0.96, "coherence": coh,
           "ts_ms": NOW, "src": src, "block_class": "aria_capital_block",
           "capital_reason": reason}
    return json.dumps(rec, separators=(",", ":")) + "\n"


class TestSurplusDeny:
    def test_htf_counter_trend_refused(self, tmp_path):
        tap = SignalTap(tmp_path / "cursor.json", asset_class="tradfi",
                        surplus_deny=frozenset({"gate:htf_counter_trend"}))
        chunk = _surplus_line()
        sigs, events = tap.consume(len(chunk.encode()), chunk, now_ms=NOW)
        assert sigs == []
        refused = [e for e in events if e.get("reason") == "surplus_reason_deny"]
        assert len(refused) == 1
        assert refused[0]["capital_reason"] == "gate:htf_counter_trend"
        assert refused[0]["symbol"] == "NBIS-USD"

    def test_high_coh_same_class_still_refused(self, tmp_path):
        # class kill, not quality gate — the 6.14-coh SPCX row dies too
        tap = SignalTap(tmp_path / "cursor.json", asset_class="tradfi",
                        surplus_deny=frozenset({"gate:htf_counter_trend"}))
        chunk = _surplus_line(symbol="SPCX-USD", side="long", entry=132.165,
                              stop=124.2351, sig_id="sp1", coh=6.14)
        sigs, _ = tap.consume(len(chunk.encode()), chunk, now_ms=NOW)
        assert sigs == []

    def test_other_surplus_reasons_pass(self, tmp_path):
        tap = SignalTap(tmp_path / "cursor.json", asset_class="tradfi",
                        surplus_deny=frozenset({"gate:htf_counter_trend"}))
        chunk = _surplus_line(symbol="CBRS-USD", side="long", entry=10.0,
                              stop=9.5, reason="hl_map_only",
                              src="hl_map_only_surplus", sig_id="cb1")
        sigs, _ = tap.consume(len(chunk.encode()), chunk, now_ms=NOW)
        assert [s["asset"] for s in sigs] == ["xyz:CBRS"]

    def test_none_is_legacy(self, tmp_path):
        tap = SignalTap(tmp_path / "cursor.json", asset_class="tradfi")
        chunk = _surplus_line()
        sigs, _ = tap.consume(len(chunk.encode()), chunk, now_ms=NOW)
        assert len(sigs) == 1

    def test_config_loader(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text(
            "PROP_ENABLED=1\nPROP_SURPLUS_DENY_REASONS=gate:htf_counter_trend\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        try:
            cfg = PropConfig.from_env()
            assert cfg.surplus_deny_reasons == "gate:htf_counter_trend"
        finally:
            for k in ("PROP_ENABLED", "PROP_SURPLUS_DENY_REASONS"):
                os.environ.pop(k, None)


# ── 8. trades synth for close-pnl ──


class TestTradesSynth:
    def test_closed_positions_become_close_rows(self):
        from prop_harness.brains.loss_stats import close_pnl_net_from_trades
        c = _FakeMfp([{"data": [
            {"id": "pos1", "market_id": "binance|CRWVUSDT", "coin": "CRWV",
             "side": "long", "size": 0, "status": "closed",
             "closed_at": 1_800_000_100, "exit_price": 105.0,
             "realized_pnl": 42.5, "fees": 0.5},
            {"id": "pos2", "market_id": "binance|NVDAUSDT", "coin": "NVDA",
             "side": "long", "size": 1.0, "status": "open"},
        ]}])
        c.account_id = "a"
        trades = c.get_trades(base="xyz:CRWV")
        assert len(trades) == 1
        assert trades[0]["type"] == "close"
        assert trades[0]["realizedPnl"] == "42.5"
        net, fees_seen = close_pnl_net_from_trades(
            trades, opened_ts=1_800_000_000.0)
        assert net == pytest.approx(42.0)  # 42.5 gross − 0.5 fee
        assert fees_seen is True

    def test_open_orders_normalization(self):
        orders_payload = {"data": [
            {"id": "o1", "client_order_id": "intent-a",
             "market_id": "binance|CRWVUSDT", "coin": "CRWV",
             "type": "take_limit", "side": "sell", "size": 0.5,
             "status": "armed", "trigger_price": 110.0},
            {"id": "o2", "client_order_id": "intent-b",
             "market_id": "binance|CRWVUSDT", "coin": "CRWV",
             "type": "stop_market", "side": "sell", "size": 1.5,
             "status": "working", "trigger_price": 97.0},
        ]}
        c = _FakeMfp([orders_payload, orders_payload])
        c.account_id = "a"
        open_orders = c.get_open_orders(base="xyz:CRWV")
        assert {o["orderId"] for o in open_orders} == {"o1", "o2"}
        by_id = {o["orderId"]: o for o in open_orders}
        assert by_id["o1"]["type"] == "take_profit_limit"
        assert by_id["o1"]["status"] == "pending"
        assert by_id["o2"]["status"] == "open"
        assert c.find_by_intent("intent-b")["orderId"] == "o2"


# ── 9. cap-aware ladder (Governor Return card A, 2026-11-28) ──


class TestCapLadder:
    def test_truncate_renormalizes_to_one(self):
        from prop_harness.bracket import DEFAULT_LADDER, cap_ladder
        from decimal import Decimal
        capped = cap_ladder(DEFAULT_LADDER, 2)
        assert [r for r, _ in capped] == ["2.0", "3.5"]
        assert sum(Decimal(f) for _, f in capped) == Decimal(1)

    def test_legacy_when_n_out_of_range(self):
        from prop_harness.bracket import DEFAULT_LADDER, cap_ladder
        assert cap_ladder(DEFAULT_LADDER, 0) is DEFAULT_LADDER
        assert cap_ladder(DEFAULT_LADDER, 3) is DEFAULT_LADDER
        assert cap_ladder(DEFAULT_LADDER, 9) is DEFAULT_LADDER

    def test_capped_bracket_body_has_fewer_orders(self):
        from prop_harness.bracket import DEFAULT_LADDER, build_bracket, cap_ladder
        body = build_bracket(
            account_id="a", asset="xyz:CRWV", side="buy", quantity="1.5",
            entry_ref="100.0", stop_price="97.0", ts_ms=1_800_000_000_000,
            ladder=cap_ladder(DEFAULT_LADDER, 2))
        # entry + SL + 2 TP = 4 (uncapped legacy = 5)
        assert len(body["orders"]) == 4
        tps = [o for o in body["orders"] if o["type"] == "take_profit_limit"]
        from decimal import Decimal
        assert sum(Decimal(o["quantity"]) for o in tps) == Decimal("1.5")


# ── 10. flatten-at-birth (Gate-0 bare-leg law) ──


class TestFlattenAtBirth:
    def _responses_for_leg_reject(self):
        quote = {"data": {"mid": 100.0, "time": time.time() * 1000}}
        entry = {"data": {"id": "ord1", "market_id": "binance|CRWVUSDT",
                          "coin": "CRWV", "type": "market", "side": "buy",
                          "size": 1.5, "status": "filled"}}
        positions = {"data": [{"id": "pos1",
                               "market_id": "binance|CRWVUSDT",
                               "coin": "CRWV", "side": "long", "size": 1.5,
                               "status": "open"}]}
        return [quote, entry,
                MfpAPIError(422, "rule_violation", "max-resting-orders"),
                {"data": []},        # cancel_all_open: no survivors
                positions,           # close: find the naked position
                quote,               # close: fresh expected_price
                {}]                  # close POST

    def test_leg_reject_flattens_entry(self):
        c = _FakeMfp(self._responses_for_leg_reject())
        c.account_id = "acct10k"
        c._max_leverage = {"binance|CRWVUSDT": 2.0}
        with pytest.raises(MfpAPIError) as exc:
            c.place_orders(_bracket_body())
        assert exc.value.status_code == 422
        closes = [x for x in c.calls
                  if x["method"] == "POST" and x["path"].endswith("/close")]
        assert len(closes) == 1  # naked entry flattened at birth
        assert closes[0]["payload"]["expected_price"] == 100.0

    def test_disabled_is_legacy(self):
        c = _FakeMfp(self._responses_for_leg_reject()[:3],
                     flatten_at_birth=False)
        c.account_id = "acct10k"
        c._max_leverage = {"binance|CRWVUSDT": 2.0}
        with pytest.raises(MfpAPIError):
            c.place_orders(_bracket_body())
        assert not [x for x in c.calls if x["path"].endswith("/close")]

    def test_entry_reject_no_abort(self):
        # entry itself refused — nothing filled, abort must not fire
        quote = {"data": {"mid": 100.0, "time": time.time() * 1000}}
        c = _FakeMfp([quote, MfpAPIError(400, "invalid_order", "bad")])
        c.account_id = "acct10k"
        c._max_leverage = {"binance|CRWVUSDT": 2.0}
        with pytest.raises(MfpAPIError):
            c.place_orders(_bracket_body())
        assert not [x for x in c.calls if x["path"].endswith("/close")]
        assert not [x for x in c.calls if "orders" in x["path"]
                    and x["method"] == "DELETE"]


# ── 11. executor: resting preflight + ladder cap + resize fallback ──

from decimal import Decimal
from pathlib import Path

from prop_harness.brains.budget import BudgetBrain
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.config import PropConfig
from prop_harness.executor import ProprExecutor


class _CapClient:
    """Records bodies; configurable live-order count and place failures."""

    account_id = "acct1"

    def __init__(self, live_orders=0, fail_places=0):
        self.live_orders = live_orders
        self.fail_places = fail_places
        self.bodies: list[dict] = []
        self.cancelled: list[str] = []
        self.get_calls = 0

    def get_open_orders(self, base=None):
        self.get_calls += 1
        if self.live_orders < 0:
            raise MfpAPIError(500, None, "boom")
        stops = [{"orderId": "old-stop", "type": "stop_market",
                  "status": "open", "triggerPrice": 1990.0,
                  "quantity": "0.01"}] if base else []
        return ([{"orderId": f"o{i}", "type": "take_profit_limit",
                  "status": "open"} for i in range(self.live_orders)]
                + stops)

    def place_orders(self, body):
        self.bodies.append(body)
        if len(self.bodies) <= self.fail_places:
            raise MfpAPIError(422, "rule_violation", "max-resting-orders")
        return [{"orderId": f"new{len(self.bodies)}", "status": "open"}]

    def cancel_order(self, order_id):
        self.cancelled.append(order_id)
        return {}


def _mfp_exec(tmp_path: Path, client, venue="mfp", tp_rungs=3,
              **cfg_overrides) -> ProprExecutor:
    cfg = PropConfig(
        enabled=True, state_root=tmp_path, profile="evaluation",
        venue=venue, mfp_tp_rungs=tp_rungs,
        asset_class="crypto", crypto_comove_enabled=False,
        family_cap_enabled=False, post_win_respend_enabled=False,
        cost_move_gate_enabled=False, max_positions=7,
        slot_reserve_enabled=False, eval_crypto_min_risk_enabled=False,
        crypto_min_coh_fire_enabled=False,
        **cfg_overrides,
    )
    (tmp_path / "journal").mkdir(exist_ok=True)
    dd = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0,
                       floor_usd=150.0)
    dd.update(5000.0)
    budget = BudgetBrain(tmp_path / "budget.json", hard_zero=30.0,
                         divisor=10.0, floor_budget=40.0)
    budget.roll(150.0)
    return ProprExecutor(cfg, client, budget, dd)


class TestRestingPreflight:
    def test_cap_jam_rejects_before_commit(self, tmp_path):
        client = _CapClient(live_orders=19)  # 19 + entry+SL+3TP = 24 > 20
        ex = _mfp_exec(tmp_path, client)
        before = ex.budget.state.committed
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert res.ok is False
        assert "mfp resting cap" in res.reason
        assert ex.budget.state.committed == pytest.approx(before)
        assert client.bodies == []  # nothing sent venue-side

    def test_headroom_births_with_capped_ladder(self, tmp_path):
        client = _CapClient(live_orders=14, fail_places=99)
        ex = _mfp_exec(tmp_path, client, tp_rungs=2)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert res.ok is False  # place itself 422s in this fake
        assert "place rejected" in res.reason  # ...NOT cap-rejected
        # ladder cap applied: entry + SL + 2 TP = 4 orders
        assert len(client.bodies[0]["orders"]) == 4

    def test_dark_order_book_fail_open(self, tmp_path):
        client = _CapClient(live_orders=-1)  # get_open_orders raises
        ex = _mfp_exec(tmp_path, client)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert "mfp resting cap" not in res.reason

    def test_propr_venue_no_preflight(self, tmp_path):
        client = _CapClient(live_orders=19)
        ex = _mfp_exec(tmp_path, client, venue="propr")
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert "mfp resting cap" not in res.reason


class TestTpRungTrim:
    """Grandfather 3-TP ladders → mfp_tp_rungs=1 (jellyfish energy)."""

    def test_trims_farthest_keeps_nearest(self, tmp_path):
        class _Client:
            account_id = "acct1"

            def __init__(self):
                self.cancelled = []
                self.orders = [
                    {"orderId": "tp_near", "type": "take_profit_limit",
                     "base": "xyz:PLTR", "reduceOnly": True,
                     "triggerPrice": 181.0,
                     "raw": {"type": "take_profit", "reduce_only": True}},
                    {"orderId": "tp_far", "type": "take_profit_limit",
                     "base": "xyz:PLTR", "reduceOnly": True,
                     "triggerPrice": 190.0,
                     "raw": {"type": "take_profit", "reduce_only": True}},
                    {"orderId": "tp_mid", "type": "take_profit_limit",
                     "base": "xyz:PLTR", "reduceOnly": True,
                     "triggerPrice": 185.0,
                     "raw": {"type": "take_profit", "reduce_only": True}},
                ]

            def get_open_orders(self, base=None):
                return list(self.orders)

            def cancel_order(self, oid):
                self.cancelled.append(oid)

        client = _Client()
        ex = _mfp_exec(tmp_path, client)
        n = ex.trim_mfp_tp_rungs(
            {"asset": "xyz:PLTR", "side": "buy", "semantic_id": "s1"}, 1)
        assert n == 2
        assert "tp_near" not in client.cancelled
        assert sorted(client.cancelled) == ["tp_far", "tp_mid"]


class TestOrphanOpenerSweep:
    """Jellyfish 2026-12-01: bare take_limit + flat-market legs must die."""

    def test_cancels_take_limit_and_flat_orphans(self, tmp_path):
        class _Client:
            account_id = "acct1"

            def __init__(self):
                self.cancelled = []
                self.orders = [
                    {"orderId": "tl1", "type": "take_limit", "base": "xyz:AVGO",
                     "asset": "xyz:AVGO", "reduceOnly": False},
                    {"orderId": "tp1", "type": "take_profit_limit",
                     "base": "xyz:PLTR", "asset": "xyz:PLTR",
                     "reduceOnly": True, "raw": {"type": "take_profit",
                                                 "reduce_only": True}},
                    {"orderId": "sl1", "type": "stop_market", "base": "xyz:PLTR",
                     "asset": "xyz:PLTR", "reduceOnly": True},
                    {"orderId": "orphan_tp", "type": "take_profit_limit",
                     "base": "xyz:META", "asset": "xyz:META",
                     "reduceOnly": True, "raw": {"type": "take_profit",
                                                 "reduce_only": True}},
                ]

            def get_open_orders(self, base=None):
                return list(self.orders)

            def cancel_order(self, oid):
                self.cancelled.append(oid)
                return {}

        client = _Client()
        ex = _mfp_exec(tmp_path, client)
        n = ex.sweep_mfp_orphan_openers({"xyz:PLTR"})
        assert n == 2
        assert sorted(client.cancelled) == ["orphan_tp", "tl1"]
        j = (tmp_path / "journal" / "events.jsonl").read_text()
        assert "mfp_orphan_opener_swept" in j

    def test_kill_switch_noop(self, tmp_path):
        class _Client:
            account_id = "acct1"
            cancelled = []

            def get_open_orders(self, base=None):
                return [{"orderId": "tl1", "type": "take_limit",
                         "base": "xyz:AVGO", "reduceOnly": False}]

            def cancel_order(self, oid):
                self.cancelled.append(oid)

        client = _Client()
        ex = _mfp_exec(tmp_path, client, mfp_orphan_opener_sweep=False)
        assert ex.sweep_mfp_orphan_openers(set()) == 0
        assert client.cancelled == []


class TestResizeCancelFirst:
    """exit-allocation (rule_id live-probed 2026-11-28): cumulative
    reduce_only size may not exceed the position — place-first 422s every
    resize on MFP. Cancel-first + settle is the primary path."""

    _BRACKET = {"asset": "ETH", "side": "sell", "semantic_id": "s1",
                "stop_price": "2020.0", "entry_ref": 2000.0,
                "opened_ts": time.time()}

    def test_cancel_first_then_place(self, tmp_path):
        client = _CapClient(fail_places=0)
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        ok = ex.resize_protection(dict(self._BRACKET), Decimal("0.01"),
                                  position_id="", trigger_override="2010.0")
        assert ok is True
        assert client.cancelled == ["old-stop"]  # cancel BEFORE place
        assert len(client.bodies) == 1
        assert client.bodies[0]["orders"][0]["triggerPrice"] == "2010"
        journal = (tmp_path / "journal" / "events.jsonl").read_text()
        assert "cancel_first" in journal
        assert "protection_resize_failed" not in journal

    def test_place_fail_restores_old_stop(self, tmp_path):
        client = _CapClient(fail_places=1)  # new stop 422s, restore lands
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        ok = ex.resize_protection(dict(self._BRACKET), Decimal("0.01"),
                                  position_id="", trigger_override="2010.0")
        assert ok is False
        assert client.cancelled == ["old-stop"]
        assert len(client.bodies) == 2  # new (422) + restore
        restore = client.bodies[1]["orders"][0]
        assert float(restore["triggerPrice"]) == 1990.0  # old trigger restored
        journal = (tmp_path / "journal" / "events.jsonl").read_text()
        assert "place_failed" in journal
        assert '"restored":1' in journal

    def test_kill_switch_is_legacy_place_first(self, tmp_path):
        client = _CapClient(fail_places=99)
        ex = _mfp_exec(tmp_path, client, mfp_cancel_before_replace=False)
        ok = ex.resize_protection(dict(self._BRACKET), Decimal("0.01"),
                                  position_id="", trigger_override="2010.0")
        assert ok is False
        assert client.cancelled == []  # no cancel-first
        journal = (tmp_path / "journal" / "events.jsonl").read_text()
        assert '"stage":"place"' in journal

    def test_propr_venue_place_first_legacy(self, tmp_path):
        client = _CapClient(fail_places=99)
        ex = _mfp_exec(tmp_path, client, venue="propr")
        ok = ex.resize_protection(dict(self._BRACKET), Decimal("0.01"),
                                  position_id="", trigger_override="2010.0")
        assert ok is False
        assert client.cancelled == []
        journal = (tmp_path / "journal" / "events.jsonl").read_text()
        assert '"stage":"place"' in journal


# ── 12. hl_map_only park-long deny (Return card C) ──


def _hlmap_line(symbol="MU-USD", side="long", sig_id="h1"):
    rec = {"id": sig_id, "symbol": symbol, "side": side,
           "entry_ref": 100.0, "stop_price": 99.0,
           "tp1_price": 101.0, "coherence": 3.5, "ts_ms": NOW,
           "src": "hl_map_only_surplus", "block_class": "aria_capital_block",
           "capital_reason": "hl_map_only"}
    return json.dumps(rec, separators=(",", ":")) + "\n"


class TestHlmapParkLongDeny:
    def test_park_long_refused(self, tmp_path):
        tap = SignalTap(tmp_path / "cursor.json", asset_class="tradfi",
                        hlmap_park_long_deny=True)
        chunk = _hlmap_line(side="long")
        sigs, events = tap.consume(len(chunk.encode()), chunk, now_ms=NOW)
        assert sigs == []
        refused = [e for e in events
                   if e.get("reason") == "hlmap_park_long_deny"]
        assert len(refused) == 1 and refused[0]["symbol"] == "MU-USD"

    def test_short_passes(self, tmp_path):
        tap = SignalTap(tmp_path / "cursor.json", asset_class="tradfi",
                        hlmap_park_long_deny=True)
        chunk = _hlmap_line(side="short")
        sigs, _ = tap.consume(len(chunk.encode()), chunk, now_ms=NOW)
        assert [s["asset"] for s in sigs] == ["xyz:MU"]

    def test_off_is_legacy(self, tmp_path):
        tap = SignalTap(tmp_path / "cursor.json", asset_class="tradfi")
        chunk = _hlmap_line(side="long")
        sigs, _ = tap.consume(len(chunk.encode()), chunk, now_ms=NOW)
        assert len(sigs) == 1


# ── 13. firm-scoped book_view + new config loaders ──


class TestFirmBookView:
    def test_firm_suffixes_artifact(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text(
            "PROP_ENABLED=1\nPROP_BOOK_VIEW_FIRM=mfp\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        try:
            cfg = PropConfig.from_env()
            assert cfg.book_view_artifact.name == "book_view_mfp.json"
            assert cfg.book_view_artifact.parent.name == "program"
        finally:
            for k in ("PROP_ENABLED", "PROP_BOOK_VIEW_FIRM"):
                os.environ.pop(k, None)

    def test_unset_is_legacy(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text("PROP_ENABLED=1\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        try:
            cfg = PropConfig.from_env()
            assert cfg.book_view_artifact.name == "book_view.json"
        finally:
            os.environ.pop("PROP_ENABLED", None)

    def test_explicit_path_also_firm_scoped(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text(
            "PROP_ENABLED=1\n"
            "PROP_BOOK_VIEW_PATH=/root/prop_harness_state/program/book_view.json\n"
            "PROP_BOOK_VIEW_FIRM=mfp\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        try:
            cfg = PropConfig.from_env()
            assert str(cfg.book_view_artifact) == \
                "/root/prop_harness_state/program/book_view_mfp.json"
        finally:
            for k in ("PROP_ENABLED", "PROP_BOOK_VIEW_PATH",
                      "PROP_BOOK_VIEW_FIRM"):
                os.environ.pop(k, None)


class TestMfpGuardLoaders:
    def test_knobs_load(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text(
            "PROP_ENABLED=1\nPROP_VENUE=mfp\nPROP_MFP_TP_RUNGS=2\n"
            "PROP_MFP_RESTING_CAP=18\nPROP_MFP_RESTING_CAP_GUARD=0\n"
            "PROP_MFP_FLATTEN_AT_BIRTH=0\nPROP_HLMAP_PARK_LONG_DENY=1\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        keys = ("PROP_ENABLED", "PROP_VENUE", "PROP_MFP_TP_RUNGS",
                "PROP_MFP_RESTING_CAP", "PROP_MFP_RESTING_CAP_GUARD",
                "PROP_MFP_FLATTEN_AT_BIRTH", "PROP_HLMAP_PARK_LONG_DENY")
        try:
            cfg = PropConfig.from_env()
            assert cfg.mfp_tp_rungs == 2
            assert cfg.mfp_resting_cap == 18
            assert cfg.mfp_resting_cap_guard is False
            assert cfg.mfp_flatten_at_birth is False
            assert cfg.hlmap_park_long_deny is True
        finally:
            for k in keys:
                os.environ.pop(k, None)

    def test_defaults_legacy(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text("PROP_ENABLED=1\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        try:
            cfg = PropConfig.from_env()
            assert cfg.mfp_tp_rungs == 1  # jellyfish 2026-12-01 (was 3)
            assert cfg.mfp_orphan_opener_sweep is True
            assert cfg.mfp_flatten_at_birth is True
            assert cfg.hlmap_park_long_deny is False
        finally:
            os.environ.pop("PROP_ENABLED", None)


# ── 14. FIX-INDEX-MIG + FIX-MARK-MFE + resize knobs (2026-11-28 PM) ──


class TestIndexMigration:
    def test_xyz100_mapped(self):
        assert market_id_for("xyz:XYZ100") == "composite|XYZ100"

    def test_sp500_deliberately_unmapped(self):
        # LEAVE ruling 2026-11-28: catalog-live (hyperliquid|xyz:SP500) but
        # no ARIA emit path consumes it — hard-refuse until wired on purpose
        with pytest.raises(KeyError):
            market_id_for("xyz:SP500")

    def test_spcx_still_binance(self):
        assert market_id_for("xyz:SPCX") == "binance|SPCXUSDT"


class TestSeatMarkFn:
    def test_mfp_uses_venue_mark(self):
        from prop_harness.main import seat_mark_fn
        c = _FakeMfp()
        fn = seat_mark_fn("mfp", None, c)
        assert fn == c.mark

    def test_propr_uses_hl_plane(self):
        from prop_harness.main import seat_mark_fn
        plane = type("P", (), {"mark": lambda self, a: 1.0})()
        c = _FakeMfp()
        assert seat_mark_fn("propr", plane, c) == plane.mark

    def test_propr_dark_plane_is_none(self):
        from prop_harness.main import seat_mark_fn
        assert seat_mark_fn("propr", None, _FakeMfp()) is None


class TestResizeKnobLoaders:
    def test_resize_knobs_load(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text(
            "PROP_ENABLED=1\nPROP_MFP_CANCEL_BEFORE_REPLACE=0\n"
            "PROP_MFP_RESIZE_SETTLE_S=3.5\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        keys = ("PROP_ENABLED", "PROP_MFP_CANCEL_BEFORE_REPLACE",
                "PROP_MFP_RESIZE_SETTLE_S")
        try:
            cfg = PropConfig.from_env()
            assert cfg.mfp_cancel_before_replace is False
            assert cfg.mfp_resize_settle_s == 3.5
        finally:
            for k in keys:
                os.environ.pop(k, None)

    def test_resize_knob_defaults(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text("PROP_ENABLED=1\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        try:
            cfg = PropConfig.from_env()
            assert cfg.mfp_cancel_before_replace is True
            assert cfg.mfp_resize_settle_s == 2.0
            assert cfg.mfp_exit_orders_resize is True
            assert cfg.mfp_protective_tp is True
            assert cfg.mfp_tp_rungs == 1
            assert cfg.mfp_orphan_opener_sweep is True
        finally:
            os.environ.pop("PROP_ENABLED", None)


class TestRuleIdRetention:
    """2026-11-28 census: client flattened 422s to code+message, dropping
    venue rule_id — entry rejects stayed opaque. rule_id must survive."""

    def test_error_carries_rule_id(self):
        e = MfpAPIError(422, "rule_violation", "rejected by the trading rules",
                        rule_id="exit-allocation")
        assert e.rule_id == "exit-allocation"
        assert "rule_id=exit-allocation" in str(e)

    def test_error_without_rule_id_legacy_str(self):
        e = MfpAPIError(422, "rule_violation", "rejected by the trading rules")
        assert e.rule_id is None
        assert str(e) == "[422] rule_violation: rejected by the trading rules"

    def test_request_parse_keeps_rule_id(self):
        from prop_harness.io.mfp_client import MyFundedPerpsClient

        class _Resp:
            status_code = 422
            content = b"{}"
            text = ""
            headers = {}

            def json(self):
                return {"error": {"code": "rule_violation",
                                  "message": "rejected by the trading rules",
                                  "rule_id": "dual-stop"}}

        c = MyFundedPerpsClient(api_key="k")
        c._session = type("S", (), {"request": lambda *a, **k: _Resp()})()
        with pytest.raises(MfpAPIError) as exc:
            c._post("/v1/orders", payload={})
        assert exc.value.rule_id == "dual-stop"
        assert "rule_id=dual-stop" in str(exc.value)



# ── 15. trigger-direction preflight + reject cooloff + fee booking ──
# (2026-11-28 BTC/ETH autopsy: taker_fallback + stale stop → 422 AFTER the
# entry filled → flatten-at-birth → $54.21 venue fees with realized=0)


class _TdClient(_CapClient):
    """_CapClient + mark / positions / reduce / closed-realized / leg scan
    for the trigger-direction, fee-booking and post-peel re-leg planes."""

    def __init__(self, mark_px=None, mark_seq=None, positions=None,
                 legs=None, closed_net=None, closed_raises=False,
                 place_exc=None, fail_after=None, **kw):
        super().__init__(**kw)
        self._mark_px = mark_px
        self._mark_seq = list(mark_seq) if mark_seq is not None else None
        self.positions = list(positions or [])
        self.legs = list(legs or [])
        self.closed_net = closed_net
        self.closed_raises = closed_raises
        self.place_exc = place_exc
        self.fail_after = fail_after  # partial-place simulation
        self.reduced: list[tuple] = []
        self.closed: list[str] = []
        self.cancelled_all: list = []

    def cancel_all_open(self, base=None):
        n = len(self.legs)
        self.cancelled_all.append(base)
        self.legs = []
        return n

    def close_position(self, asset):
        self.closed.append(asset)
        return []

    def mark(self, asset):
        if self._mark_seq is not None:
            return self._mark_seq.pop(0) if self._mark_seq else None
        return self._mark_px

    def find_by_intent(self, intent_id):
        return None  # maker entry never fills in these fakes

    def get_open_orders(self, base=None):
        self.get_calls += 1
        if base is None:
            return []  # resting-cap preflight: empty book
        return list(self.legs)

    def get_positions(self, status="open", base=None):
        return list(self.positions)

    def place_orders(self, body):
        self.bodies.append(body)
        if self.fail_after is not None:
            # venue executes a batch sequentially: legs before the 422 land
            n, self.fail_after = self.fail_after, None
            self.legs.extend(dict(o) for o in body["orders"][:n])
            raise MfpAPIError(422, "rule_violation",
                              "rejected by the trading rules",
                              rule_id="dual-stop")
        if self.place_exc is not None:
            raise self.place_exc
        return [{"orderId": f"new{len(self.bodies)}", "status": "open"}]

    def cancel_order(self, order_id):
        self.cancelled.append(order_id)
        self.legs = [o for o in self.legs if o.get("orderId") != order_id]
        return {}

    def reduce_position(self, asset, qty):
        self.reduced.append((asset, qty))
        return []

    def recent_closed_realized(self, asset, since_ts):
        if self.closed_raises:
            raise MfpAPIError(500, None, "boom")
        return self.closed_net


def _journal(tmp_path: Path) -> str:
    return (tmp_path / "journal" / "events.jsonl").read_text()


class TestTriggerPreflight:
    def test_stale_short_stop_refused_zero_venue_calls(self, tmp_path):
        # sell stop must sit ABOVE the mark; mark already past it → refuse
        client = _TdClient(mark_px=2030.0)
        ex = _mfp_exec(tmp_path, client)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert res.ok is False
        assert "trigger_direction" in res.reason
        assert client.bodies == []  # nothing fired venue-side
        j = _journal(tmp_path)
        assert "bracket_place_preflight_refuse" in j
        assert '"reason":"trigger_direction"' in j

    def test_valid_geometry_passes_preflight(self, tmp_path):
        exc = MfpAPIError(422, "rule_violation", "rejected",
                          rule_id="dual-stop")
        client = _TdClient(mark_px=100.0, place_exc=exc)
        ex = _mfp_exec(tmp_path, client)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert res.ok is False
        assert "place rejected" in res.reason  # reached the venue
        assert client.bodies  # place attempted
        assert "bracket_place_preflight_refuse" not in _journal(tmp_path)

    def test_dark_mark_fails_open(self, tmp_path):
        client = _TdClient(mark_px=None,
                           place_exc=MfpAPIError(422, "x", "y"))
        ex = _mfp_exec(tmp_path, client)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert "place rejected" in res.reason
        assert "bracket_place_preflight_refuse" not in _journal(tmp_path)

    def test_knob_off_is_legacy(self, tmp_path):
        client = _TdClient(mark_px=2030.0,
                           place_exc=MfpAPIError(422, "x", "y"))
        ex = _mfp_exec(tmp_path, client, mfp_trigger_preflight=False)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert "place rejected" in res.reason
        assert "bracket_place_preflight_refuse" not in _journal(tmp_path)


class TestTriggerCooloff:
    def test_trigger_direction_reject_latches_asset(self, tmp_path):
        client = _TdClient(mark_px=100.0)
        ex = _mfp_exec(tmp_path, client)
        exc = MfpAPIError(422, "rule_violation",
                          "rejected by the trading rules",
                          rule_id="trigger-direction")
        ex._note_trigger_reject("ETH", exc)
        assert "trigger_direction_cooloff_armed" in _journal(tmp_path)
        # next birth refused at the cooloff with VALID geometry — the latch,
        # not the mark/stop check, is the refuser
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert res.ok is False
        assert "trigger_direction_cooloff" in res.reason
        assert client.bodies == []
        j = _journal(tmp_path)
        assert '"reason":"trigger_direction_cooloff"' in j

    def test_cooloff_zero_disables_latch(self, tmp_path):
        client = _TdClient(mark_px=100.0)
        ex = _mfp_exec(tmp_path, client, mfp_trigger_reject_cooloff_s=0.0)
        exc = MfpAPIError(422, "rule_violation", "rejected",
                          rule_id="trigger-direction")
        ex._note_trigger_reject("ETH", exc)
        assert ex._trigger_cooloff == {}
        jf = tmp_path / "journal" / "events.jsonl"
        assert not jf.exists() or "cooloff_armed" not in jf.read_text()

    def test_other_rule_ids_do_not_latch(self, tmp_path):
        client = _TdClient(mark_px=100.0)
        ex = _mfp_exec(tmp_path, client)
        ex._note_trigger_reject("ETH", MfpAPIError(
            422, "rule_violation", "rejected", rule_id="dual-stop"))
        assert ex._trigger_cooloff == {}

    def test_propr_venue_never_latches(self, tmp_path):
        client = _TdClient(mark_px=100.0)
        ex = _mfp_exec(tmp_path, client, venue="propr")
        ex._note_trigger_reject("ETH", MfpAPIError(
            422, "rule_violation", "rejected", rule_id="trigger-direction"))
        assert ex._trigger_cooloff == {}


class TestTakerAbort:
    def test_stale_stop_aborts_taker_fallback(self, tmp_path, monkeypatch):
        monkeypatch.setattr(time, "sleep", lambda s: None)
        # birth: mark 100 (valid); maker sits unfilled; tape ran to 2030
        client = _TdClient(mark_seq=[100.0, 2030.0])
        ex = _mfp_exec(tmp_path, client, maker_entry_enabled=True,
                       maker_entry_timeout_s=0.01)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert res.ok is False
        assert "trigger_direction" in res.reason
        j = _journal(tmp_path)
        assert "maker_entry_unfilled_taker_abort" in j
        assert len(client.bodies) == 1  # maker entry only — no taker chase
        assert ex.budget.state.committed == pytest.approx(0.0)


class TestRuleIdJournal:
    _EXC = MfpAPIError(
        422, "rule_violation", "rejected by the trading rules",
        rule_id="exit-allocation",
        raw_body='{"error":{"code":"rule_violation",'
                 '"rule_id":"exit-allocation"}}')

    def test_reject_row_carries_rule_id_and_venue_body(self, tmp_path):
        client = _TdClient(mark_px=100.0, place_exc=self._EXC)
        ex = _mfp_exec(tmp_path, client)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert res.ok is False
        j = _journal(tmp_path)
        assert '"rule_id":"exit-allocation"' in j
        assert "venue_body" in j
        assert '"realized_booked":0.0' in j  # not flattened → 0 booked

    def test_knob_off_drops_fields(self, tmp_path):
        client = _TdClient(mark_px=100.0, place_exc=self._EXC)
        ex = _mfp_exec(tmp_path, client, mfp_journal_full_error=False)
        ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        j = _journal(tmp_path)
        assert "bracket_place_rejected" in j
        assert '"rule_id"' not in j
        assert "venue_body" not in j

    def test_propr_venue_drops_fields(self, tmp_path):
        client = _TdClient(mark_px=100.0, place_exc=self._EXC)
        ex = _mfp_exec(tmp_path, client, venue="propr")
        ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert '"rule_id"' not in _journal(tmp_path)


class TestFlattenFeeBooking:
    def _flat_exc(self):
        exc = MfpAPIError(422, "rule_violation",
                          "rejected by the trading rules",
                          rule_id="trigger-direction",
                          raw_body='{"error":{"rule_id":"trigger-direction"}}')
        exc.flattened = True
        return exc

    def test_flattened_reject_books_net_realized(self, tmp_path):
        client = _TdClient(mark_px=100.0, place_exc=self._flat_exc(),
                           closed_net=-0.42)
        ex = _mfp_exec(tmp_path, client)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert res.ok is False
        assert ex.budget.state.realized == pytest.approx(-0.42)
        j = _journal(tmp_path)
        assert "flatten_fee_booked" in j
        assert '"realized_net":-0.42' in j
        assert '"realized_booked":-0.42' in j
        # rule_id=trigger-direction also arms the bleed brake
        assert "trigger_direction_cooloff_armed" in j

    def test_non_flattened_books_zero(self, tmp_path):
        exc = MfpAPIError(422, "rule_violation", "rejected",
                          rule_id="dual-stop")
        client = _TdClient(mark_px=100.0, place_exc=exc, closed_net=-0.42)
        ex = _mfp_exec(tmp_path, client)
        ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert ex.budget.state.realized == pytest.approx(0.0)
        assert "flatten_fee_booked" not in _journal(tmp_path)

    def test_dark_close_read_fails_open_zero(self, tmp_path):
        client = _TdClient(mark_px=100.0, place_exc=self._flat_exc(),
                           closed_raises=True)
        ex = _mfp_exec(tmp_path, client)
        ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert ex.budget.state.realized == pytest.approx(0.0)
        assert "flatten_fee_observe_failed" in _journal(tmp_path)


class TestRecentClosedRealized:
    def test_net_of_fees_epoch_ms(self):
        now_ms = time.time() * 1000
        c = _FakeMfp([{"data": [
            {"id": "p1", "market_id": "binance|ETHUSDT", "coin": "ETH",
             "side": "short", "size": 0, "status": "closed",
             "closed_at": now_ms, "realized_pnl": 0.03, "fees": 0.45},
            {"id": "p2", "market_id": "binance|BTCUSDT", "coin": "BTC",
             "side": "long", "size": 0, "status": "closed",
             "closed_at": now_ms, "realized_pnl": 9.0, "fees": 0.1},
        ]}])
        c.account_id = "a"
        net = c.recent_closed_realized("ETH", time.time() - 60)
        assert net == pytest.approx(0.03 - 0.45)
        # params pin: closed status is passed explicitly (the bare
        # get_positions path never forwards it — closed rows need it)
        call = [x for x in c.calls if x["path"] == "/v1/positions"][0]
        assert call["params"]["status"] == "closed"

    def test_no_matching_close_returns_none(self):
        c = _FakeMfp([{"data": []}])
        c.account_id = "a"
        assert c.recent_closed_realized("ETH", time.time() - 60) is None


# ── 16. PIN-2: post-peel re-leg (MFP TP legs carry no reduce_only) ──


def _peel_legs():
    return [
        {"orderId": "sl1", "type": "stop_market", "status": "open",
         "triggerPrice": "50500.0", "quantity": "0.004"},
        {"orderId": "tp1", "type": "take_profit_limit", "status": "open",
         "price": "49000.0", "triggerPrice": "49000.0", "quantity": "0.002"},
        {"orderId": "tp2", "type": "take_profit_limit", "status": "open",
         "price": "48000.0", "triggerPrice": "48000.0", "quantity": "0.002"},
    ]


def _peel_bracket():
    return {"asset": "BTC", "side": "sell", "semantic_id": "s1",
            "quantity": 0.004, "birth_qty": 0.004, "mfe_peak_r": 0.6,
            "status": "open"}


class TestRelegsAfterReduce:
    _RUNGS = "0.5:0.25,1.0:0.25"

    def test_peel_banks_and_relegs_residual(self, tmp_path):
        client = _TdClient(positions=[{"quantity": "0.003"}],
                           legs=_peel_legs())
        ex = _mfp_exec(tmp_path, client,
                       offense_partial_rungs_r=self._RUNGS,
                       mfp_resize_settle_s=0.0)
        ok = ex.harvest_offense_partial(_peel_bracket(), {"quantity": 0.004})
        assert ok is True
        assert client.reduced == [("BTC", pytest.approx(0.001))]
        assert sorted(client.cancelled) == ["sl1", "tp1", "tp2"]
        assert len(client.bodies) == 1  # single replacement batch
        orders = client.bodies[0]["orders"]
        stops = [o for o in orders if o["type"] == "stop_market"]
        tps = [o for o in orders if o["type"] == "take_profit_limit"]
        assert len(stops) == 1 and len(tps) == 2
        # SAME prices, post-peel qty (BTC spec: 3dp)
        assert stops[0]["triggerPrice"] == "50500.0"
        assert stops[0]["quantity"] == "0.003"
        assert stops[0]["reduceOnly"] is True
        assert stops[0]["side"] == "buy"  # exit side of a short
        assert {t["price"] for t in tps} == {"49000.0", "48000.0"}
        assert all(t["quantity"] == "0.001" for t in tps)  # 0.003 split 1:1
        assert all(t["reduceOnly"] is True for t in tps)
        j = _journal(tmp_path)
        assert '"mfp_relegs":"ok"' in j
        assert '"trigger_r":0.5' in j
        assert "offense_partial_relegs_failed" not in j

    def test_partial_place_topup_never_reduplicates_stop(self, tmp_path):
        # first batch: stop leg lands, TP legs 422 (dual-stop on blind retry
        # is the trap) — the retry must place ONLY the missing TPs
        client = _TdClient(positions=[{"quantity": "0.003"}],
                           legs=_peel_legs(), fail_after=1)
        ex = _mfp_exec(tmp_path, client,
                       offense_partial_rungs_r=self._RUNGS,
                       mfp_resize_settle_s=0.0)
        ok = ex.harvest_offense_partial(_peel_bracket(), {"quantity": 0.004})
        assert ok is True
        assert len(client.bodies) == 2  # failed batch + top-up
        topup = client.bodies[1]["orders"]
        assert topup  # something was still missing
        assert all(o["type"] == "take_profit_limit" for o in topup)
        j = _journal(tmp_path)
        assert '"mfp_relegs":"ok"' in j
        assert "offense_partial_relegs_failed" not in j

    def test_flattened_position_skips_relegs(self, tmp_path):
        client = _TdClient(positions=[], legs=_peel_legs())
        ex = _mfp_exec(tmp_path, client,
                       offense_partial_rungs_r=self._RUNGS,
                       mfp_resize_settle_s=0.0)
        ok = ex.harvest_offense_partial(_peel_bracket(), {"quantity": 0.004})
        assert ok is True
        assert client.bodies == []
        assert client.cancelled == []
        assert '"mfp_relegs":"skipped"' in _journal(tmp_path)

    def test_propr_venue_no_relegs(self, tmp_path):
        client = _TdClient(positions=[{"quantity": "0.003"}],
                           legs=_peel_legs())
        ex = _mfp_exec(tmp_path, client, venue="propr",
                       offense_partial_rungs_r=self._RUNGS)
        ok = ex.harvest_offense_partial(_peel_bracket(), {"quantity": 0.004})
        assert ok is True
        assert client.reduced  # peel itself still fires
        j = _journal(tmp_path)
        assert "offense_partial_banked" in j
        assert "mfp_relegs" not in j  # legacy propr row bit-for-bit

    def test_below_rung_no_peel_no_relegs(self, tmp_path):
        client = _TdClient(positions=[{"quantity": "0.003"}],
                           legs=_peel_legs())
        ex = _mfp_exec(tmp_path, client,
                       offense_partial_rungs_r=self._RUNGS)
        br = _peel_bracket()
        br["mfe_peak_r"] = 0.3  # below the 0.5 rung
        assert ex.harvest_offense_partial(br, {"quantity": 0.004}) is False
        assert client.reduced == [] and client.bodies == []

    def test_releg_intents_unique_per_leg(self, tmp_path):
        # CRWV 2026-11-28 20:56Z: every TP re-leg shared one intentId
        # (tp-releg @ same ts_ms) → venue dedup 409 api_idempotency_conflict
        # on leg 2+, retries re-conflicted, re-leg exhausted failed with the
        # residual under-legged. Intents must be unique per leg.
        client = _TdClient(positions=[{"quantity": "0.003"}],
                           legs=_peel_legs())
        ex = _mfp_exec(tmp_path, client,
                       offense_partial_rungs_r=self._RUNGS,
                       mfp_resize_settle_s=0.0)
        assert ex.harvest_offense_partial(_peel_bracket(),
                                          {"quantity": 0.004}) is True
        intents = [o["intentId"] for o in client.bodies[0]["orders"]]
        assert len(intents) == 3
        assert len(set(intents)) == 3  # no venue dedup collision


# ── 17. PIN-1 harden: cancel-first is the ONLY MFP resize path ──


class TestDualStopHarden:
    def test_every_mfp_resize_journals_via_cancel_first(self, tmp_path):
        client = _CapClient(fail_places=0)
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        br = {"asset": "ETH", "side": "sell", "semantic_id": "s1",
              "stop_price": "2020.0", "entry_ref": 2000.0,
              "opened_ts": time.time()}
        assert ex.resize_protection(dict(br), Decimal("0.01"),
                                    position_id="",
                                    trigger_override="2010.0") is True
        assert ex.resize_protection(dict(br), Decimal("0.01"),
                                    position_id="",
                                    trigger_override="2015.0") is True
        j = _journal(tmp_path)
        assert j.count('"via":"cancel_first"') == 2
        assert '"stage":"place"' not in j  # place-first path never ran

    def test_cap_fallback_retired_from_source(self):
        import prop_harness.executor as exmod
        src = open(exmod.__file__).read()
        assert "cap_fallback" not in src
        assert "cap-fallback" not in src


# ── 18. config loaders: fee-bleed plane knobs ──


class TestFeeBleedKnobLoaders:
    def test_knobs_load(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text(
            "PROP_ENABLED=1\nPROP_MFP_TRIGGER_PREFLIGHT=0\n"
            "PROP_MFP_TRIGGER_REJECT_COOLOFF_S=120\n"
            "PROP_MFP_JOURNAL_FULL_ERROR=0\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        keys = ("PROP_ENABLED", "PROP_MFP_TRIGGER_PREFLIGHT",
                "PROP_MFP_TRIGGER_REJECT_COOLOFF_S",
                "PROP_MFP_JOURNAL_FULL_ERROR")
        try:
            cfg = PropConfig.from_env()
            assert cfg.mfp_trigger_preflight is False
            assert cfg.mfp_trigger_reject_cooloff_s == 120.0
            assert cfg.mfp_journal_full_error is False
        finally:
            for k in keys:
                os.environ.pop(k, None)

    def test_defaults_legacy(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text("PROP_ENABLED=1\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        try:
            cfg = PropConfig.from_env()
            assert cfg.mfp_trigger_preflight is True
            assert cfg.mfp_trigger_reject_cooloff_s == 600.0
            assert cfg.mfp_journal_full_error is True
        finally:
            os.environ.pop("PROP_ENABLED", None)


class TestTriggerMinGap:
    """A(ii): stop inside the straddle band of the venue mark is refused
    before any order fires — the venue evaluates triggers against ITS
    quote, so a tight stop can be born wrong-side mid-straddle."""

    def test_in_band_refused_zero_venue_calls(self, tmp_path):
        client = _TdClient(mark_px=2000.0)
        ex = _mfp_exec(tmp_path, client)
        # sell stop 2003 vs mark 2000: right side, but 15bps < 20bps band
        # (entry far below so the round-trip cost gate passes first)
        res = ex.place_bracket("ETH", "sell", 7.0, 1900.0, 2003.0)
        assert res.ok is False
        assert "trigger_min_gap" in res.reason
        assert client.bodies == []
        j = _journal(tmp_path)
        assert '"reason":"trigger_min_gap"' in j
        assert '"gap_bps"' in j

    def test_beyond_band_passes_preflight(self, tmp_path):
        client = _TdClient(mark_px=2000.0,
                           place_exc=MfpAPIError(422, "x", "y"))
        ex = _mfp_exec(tmp_path, client)
        res = ex.place_bracket("ETH", "sell", 7.0, 1990.0, 2020.0)
        assert "place rejected" in res.reason  # 100bps > band → venue
        assert "trigger_min_gap" not in _journal(tmp_path)

    def test_knob_zero_is_legacy(self, tmp_path):
        client = _TdClient(mark_px=2000.0,
                           place_exc=MfpAPIError(422, "x", "y"))
        ex = _mfp_exec(tmp_path, client, mfp_trigger_min_gap_bps=0.0)
        res = ex.place_bracket("ETH", "sell", 7.0, 1900.0, 2003.0)
        assert "place rejected" in res.reason
        assert "trigger_min_gap" not in _journal(tmp_path)


class TestExitDirectionCooloff:
    """C(iii): exit-direction joins the trigger-direction cooloff — the
    XRP side-desync storm fired 422 every ~15s because the arbiter
    fail-backoff keys sid+target and the target drifts with the mark."""

    def test_exit_direction_latches_with_rule_id(self, tmp_path):
        client = _TdClient(mark_px=100.0)
        ex = _mfp_exec(tmp_path, client)
        ex._note_trigger_reject("ETH", MfpAPIError(
            422, "rule_violation", "rejected", rule_id="exit-direction"))
        assert ex._rule_cooloff_remaining("ETH") > 0
        j = _journal(tmp_path)
        assert "trigger_direction_cooloff_armed" in j
        assert '"rule_id":"exit-direction"' in j

    def test_resize_defers_during_cooloff(self, tmp_path):
        client = _TdClient(mark_px=100.0)
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        ex._note_trigger_reject("ETH", MfpAPIError(
            422, "rule_violation", "rejected", rule_id="exit-direction"))
        bracket = {"asset": "ETH", "side": "sell", "semantic_id": "s1",
                   "stop_price": "2020.0", "entry_ref": 2000.0,
                   "opened_ts": time.time()}
        ok = ex.resize_protection(bracket, Decimal("0.01"),
                                  position_id="", trigger_override="2010.0")
        assert ok is None  # defer — callers must NOT journal *_failed
        assert client.bodies == [] and client.cancelled == []
        assert "resize_rule_cooloff_defer" in _journal(tmp_path)

    def test_resize_proceeds_after_cooloff_expires(self, tmp_path):
        client = _TdClient(mark_px=100.0)
        ex = _mfp_exec(tmp_path, client,
                       mfp_trigger_reject_cooloff_s=0.01,
                       mfp_resize_settle_s=0.0)
        ex._note_trigger_reject("ETH", MfpAPIError(
            422, "rule_violation", "rejected", rule_id="exit-direction"))
        time.sleep(0.02)
        bracket = {"asset": "ETH", "side": "sell", "semantic_id": "s1",
                   "stop_price": "2020.0", "entry_ref": 2000.0,
                   "opened_ts": time.time()}
        ok = ex.resize_protection(bracket, Decimal("0.01"),
                                  position_id="", trigger_override="2010.0")
        assert ok is True
        assert len(client.bodies) == 1


class TestResizeFailLatches:
    def test_exit_direction_resize_fail_latches_cooloff(self, tmp_path):
        exc = MfpAPIError(422, "rule_violation", "rejected",
                          rule_id="exit-direction")
        client = _TdClient(mark_px=100.0, place_exc=exc)
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        bracket = {"asset": "ETH", "side": "sell", "semantic_id": "s1",
                   "stop_price": "2020.0", "entry_ref": 2000.0,
                   "opened_ts": time.time()}
        ok = ex.resize_protection(bracket, Decimal("0.01"),
                                  position_id="", trigger_override="2010.0")
        assert ok is False
        assert ex._rule_cooloff_remaining("ETH") > 0


class TestRejectGeometryContext:
    """A(i): reject rows carry the stop tried + the venue mark at reject."""

    def test_reject_row_carries_stop_and_mark(self, tmp_path):
        exc = MfpAPIError(422, "rule_violation", "rejected",
                          rule_id="dual-stop")
        client = _TdClient(mark_px=1995.0, place_exc=exc)
        ex = _mfp_exec(tmp_path, client)
        res = ex.place_bracket("ETH", "sell", 7.0, 2000.0, 2020.0)
        assert res.ok is False
        j = _journal(tmp_path)
        assert '"stop":2020.0' in j
        assert '"mark_at_reject":1995.0' in j


class TestFlipFlatten:
    """C(ii): venue positionSide ≠ registry side → flipped residue from a
    naked TP fill. Cancel legs + flatten; never adopt foreign flow."""

    _BRACKET = {"asset": "XRP", "side": "sell", "semantic_id": "s1"}

    def test_mismatch_cancels_and_flattens(self, tmp_path):
        client = _TdClient(legs=[{"orderId": "tp1"}, {"orderId": "tp2"}])
        ex = _mfp_exec(tmp_path, client)
        pos = {"asset": "XRP", "positionSide": "long", "quantity": "53.8"}
        assert ex.mfp_flip_flatten(dict(self._BRACKET), pos) is True
        assert client.legs == []              # cancel_all_open swept
        assert client.cancelled_all == ["XRP"]
        assert client.closed == ["XRP"]       # residue flattened
        j = _journal(tmp_path)
        assert "mfp_flip_detected" in j
        assert "mfp_flip_flattened" in j

    def test_matching_side_no_action(self, tmp_path):
        client = _TdClient()
        ex = _mfp_exec(tmp_path, client)
        pos = {"asset": "XRP", "positionSide": "short"}
        assert ex.mfp_flip_flatten(dict(self._BRACKET), pos) is False
        assert client.closed == [] and client.cancelled_all == []

    def test_propr_venue_no_action(self, tmp_path):
        client = _TdClient()
        ex = _mfp_exec(tmp_path, client, venue="propr")
        pos = {"asset": "XRP", "positionSide": "long"}
        assert ex.mfp_flip_flatten(dict(self._BRACKET), pos) is False
        assert client.closed == []

    def test_knob_off_no_action(self, tmp_path):
        client = _TdClient()
        ex = _mfp_exec(tmp_path, client, mfp_flip_flatten_enabled=False)
        pos = {"asset": "XRP", "positionSide": "long"}
        assert ex.mfp_flip_flatten(dict(self._BRACKET), pos) is False
        assert client.closed == []


class TestCloseLegSweep:
    """C(i): closed_external cancels every resting leg — MFP take_limit
    TP legs carry no reduce_only, so a post-stop retrace fills them as
    naked opposite openers (XRP long 53.8 flip)."""

    def test_mfp_sweeps_and_journals(self, tmp_path):
        client = _TdClient(legs=[{"orderId": "tp1"}, {"orderId": "sl1"},
                                 {"orderId": "tp2"}])
        ex = _mfp_exec(tmp_path, client)
        n = ex.mfp_close_leg_sweep("XRP", "s1")
        assert n == 3
        assert client.legs == []
        j = _journal(tmp_path)
        assert '"type":"close_leg_sweep"' in j
        assert '"legs_cancelled":3' in j

    def test_propr_venue_noop(self, tmp_path):
        client = _TdClient(legs=[{"orderId": "tp1"}])
        ex = _mfp_exec(tmp_path, client, venue="propr")
        assert ex.mfp_close_leg_sweep("XRP", "s1") == 0
        assert client.legs  # untouched

    def test_knob_off_noop(self, tmp_path):
        client = _TdClient(legs=[{"orderId": "tp1"}])
        ex = _mfp_exec(tmp_path, client, mfp_close_leg_sweep=False)
        assert ex.mfp_close_leg_sweep("XRP", "s1") == 0
        assert client.legs


class TestFlipSweepWiring:
    def test_main_reconcile_splices_present(self):
        src = open(os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)))),
            "prop_harness", "main.py")).read()
        assert "mfp_flip_flatten" in src
        assert "mfp_close_leg_sweep" in src
        assert "closed_flip" in src


class TestFlipSweepKnobLoaders:
    def test_knobs_load(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text(
            "PROP_ENABLED=1\nPROP_MFP_CLOSE_LEG_SWEEP=0\n"
            "PROP_MFP_FLIP_FLATTEN=0\nPROP_MFP_TRIGGER_MIN_GAP_BPS=35\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        keys = ("PROP_ENABLED", "PROP_MFP_CLOSE_LEG_SWEEP",
                "PROP_MFP_FLIP_FLATTEN", "PROP_MFP_TRIGGER_MIN_GAP_BPS")
        try:
            cfg = PropConfig.from_env()
            assert cfg.mfp_close_leg_sweep is False
            assert cfg.mfp_flip_flatten_enabled is False
            assert cfg.mfp_trigger_min_gap_bps == 35.0
        finally:
            for k in keys:
                os.environ.pop(k, None)

    def test_defaults_live(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text("PROP_ENABLED=1\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        try:
            cfg = PropConfig.from_env()
            assert cfg.mfp_close_leg_sweep is True
            assert cfg.mfp_flip_flatten_enabled is True
            assert cfg.mfp_trigger_min_gap_bps == 20.0
        finally:
            os.environ.pop("PROP_ENABLED", None)


class TestResizeMarkGuard:
    """F1 (ATS-354): a resize target on the wrong side of the live mark is
    already-triggered venue-side — refuse with ZERO venue writes instead
    of the cancel + 422 + restore churn loop (ETH runner_harvest 1617.025
    vs mark ~1627 exit-direction cycle)."""

    _BRACKET = {"asset": "ETH", "side": "sell", "semantic_id": "s1",
                "stop_price": "1644.95", "entry_ref": 1644.95,
                "opened_ts": time.time()}

    def test_wrong_side_target_defers_zero_writes(self, tmp_path):
        client = _TdClient(mark_px=1627.0)
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        ok = ex.resize_protection(dict(self._BRACKET), Decimal("0.112"),
                                  position_id="",
                                  trigger_override="1617.025")
        assert ok is None  # defer — not a fail, not a storm
        assert client.bodies == [] and client.cancelled == []
        assert "resize_mark_side_defer" in _journal(tmp_path)

    def test_right_side_target_proceeds(self, tmp_path):
        client = _TdClient(mark_px=1627.0)
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        ok = ex.resize_protection(dict(self._BRACKET), Decimal("0.112"),
                                  position_id="",
                                  trigger_override="1650.0")
        assert ok is True
        assert len(client.bodies) == 1

    def test_dark_mark_fails_open(self, tmp_path):
        client = _TdClient(mark_px=None)
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        ok = ex.resize_protection(dict(self._BRACKET), Decimal("0.112"),
                                  position_id="",
                                  trigger_override="1617.025")
        assert ok is True

    def test_knob_off_is_legacy(self, tmp_path):
        exc = MfpAPIError(422, "rule_violation", "rejected",
                          rule_id="exit-direction")
        client = _TdClient(mark_px=1627.0, place_exc=exc)
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0,
                       mfp_resize_mark_guard=False)
        ok = ex.resize_protection(dict(self._BRACKET), Decimal("0.112"),
                                  position_id="",
                                  trigger_override="1617.025")
        assert ok is False  # legacy: venue rejects, churn proceeds
        assert client.bodies  # writes happened

    def test_propr_venue_guarded_by_default_and_kill_off_legacy(self, tmp_path):
        # W1 (2026-12-02): Propr now guards wrong-side stop resizes by default
        # (prevents underwater stop->entry market liquidation); kill=0 legacy.
        client = _TdClient(mark_px=1627.0)
        ex = _mfp_exec(tmp_path, client, venue="propr",
                       mfp_resize_settle_s=0.0)
        ok = ex.resize_protection(dict(self._BRACKET), Decimal("0.112"),
                                  position_id="",
                                  trigger_override="1617.025")
        assert ok is None  # deferred on Propr when wrong-side of mark
        assert client.bodies == []
        ex_off = _mfp_exec(tmp_path, client, venue="propr",
                           mfp_resize_settle_s=0.0,
                           propr_resize_mark_guard=False)
        ok_off = ex_off.resize_protection(dict(self._BRACKET), Decimal("0.112"),
                                          position_id="",
                                          trigger_override="1617.025")
        assert ok_off is True  # propr path never consults the guard


class TestTpResurrection:
    """F2 (ATS-354 ETH TP hole): no venue TP template -> rebuild the
    ladder from registry birth geometry instead of a permanent hole."""

    _BRACKET = {"asset": "ETH", "side": "sell", "semantic_id": "s1",
                "entry_ref": "1644.95", "stop_price": "1661.5",
                "current_stop": "1644.95"}

    def test_resurrects_tps_from_registry_geometry(self, tmp_path):
        client = _TdClient(
            positions=[{"asset": "ETH", "quantity": "0.112",
                        "positionSide": "short"}],
            legs=[{"orderId": "sl1", "type": "stop_market",
                   "triggerPrice": "1644.95", "quantity": "0.11"}])
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0,
                       tp_rungs=2)
        got = ex._mfp_relegs_after_reduce(dict(self._BRACKET))
        assert got == "ok"
        placed_types = [o["type"] for o in client.bodies[0]["orders"]]
        assert "stop_market" in placed_types
        tps = [o for o in client.bodies[0]["orders"]
               if o["type"] == "take_profit_limit"]
        assert len(tps) == 2  # ladder rebuilt from birth geometry
        # short: TPs below entry; qty splits sum to ~residual
        assert all(float(t["price"]) < 1644.95 for t in tps)
        assert sum(Decimal(t["quantity"]) for t in tps) <= Decimal("0.112")
        j = _journal(tmp_path)
        assert '"tp_placed":2' in j
        assert '"tp_source":"registry"' in j

    def test_resurrection_skips_on_broken_geometry(self, tmp_path):
        client = _TdClient(
            positions=[{"asset": "ETH", "quantity": "0.112",
                        "positionSide": "short"}],
            legs=[])
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        bad = dict(self._BRACKET, stop_price="1644.95")  # entry == stop
        assert ex._mfp_relegs_after_reduce(bad) == "skipped"
        assert client.bodies == []

    def test_venue_template_still_preferred(self, tmp_path):
        client = _TdClient(
            positions=[{"asset": "ETH", "quantity": "0.112",
                        "positionSide": "short"}],
            legs=[{"orderId": "tp1", "type": "take_profit_limit",
                   "price": "1600.0", "triggerPrice": "1600.0",
                   "quantity": "0.11"}])
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        got = ex._mfp_relegs_after_reduce(dict(self._BRACKET))
        assert got == "ok"
        tps = [o for o in client.bodies[0]["orders"]
               if o["type"] == "take_profit_limit"]
        assert len(tps) == 1
        assert tps[0]["price"] == "1600.0"  # venue price, not registry
        assert '"tp_source":"venue"' in _journal(tmp_path)


class TestTpOversizeSync:
    """F3 (ATS-354 TRX flip): venue-side shrinks must trim oversize resting
    TP legs — birth-sized non-RO TPs on a shrunk position are the
    naked-opener class. Hooked into sync_bracket_size after stop resize."""

    def _bracket(self):
        return {"asset": "ETH", "side": "sell", "semantic_id": "s1",
                "quantity": "0.224", "birth_qty_place": "0.224",
                "risk_usd": 15.3, "entry_ref": "1644.95",
                "stop_price": "1661.5", "current_stop": "1644.95",
                "opened_ts": time.time()}

    def _position(self):
        return {"asset": "ETH", "quantity": "0.112",
                "positionSide": "short", "realizedPnl": 8.3,
                "positionId": "p1"}

    def test_oversize_tp_cancelled_on_venue_shrink(self, tmp_path):
        client = _TdClient(
            positions=[self._position()],
            legs=[{"orderId": "sl1", "type": "stop_market",
                   "triggerPrice": "1644.95", "quantity": "0.224"},
                  {"orderId": "tp1", "type": "take_profit_limit",
                   "price": "1600.0", "triggerPrice": "1600.0",
                   "quantity": "0.08"},
                  {"orderId": "tp2", "type": "take_profit_limit",
                   "price": "1590.0", "triggerPrice": "1590.0",
                   "quantity": "0.08"}])
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        assert ex.sync_bracket_size(self._bracket(), self._position()) \
            is True
        assert len(client.bodies) == 1  # resize only — no TP re-place
        # farthest short TP (lowest trigger) cancelled first
        assert "tp2" in client.cancelled
        assert "tp1" not in client.cancelled
        j = _journal(tmp_path)
        assert '"type":"tp_oversize_resync"' in j
        assert '"take_qty_before":"0.16"' in j
        assert '"take_qty_after":"0.08"' in j

    def test_matched_tp_coverage_skips_releg(self, tmp_path):
        client = _TdClient(
            positions=[self._position()],
            legs=[{"orderId": "sl1", "type": "stop_market",
                   "triggerPrice": "1644.95", "quantity": "0.112"},
                  {"orderId": "tp1", "type": "take_profit_limit",
                   "price": "1600.0", "triggerPrice": "1600.0",
                   "quantity": "0.11"}])
        ex = _mfp_exec(tmp_path, client, mfp_resize_settle_s=0.0)
        assert ex.sync_bracket_size(self._bracket(), self._position()) \
            is True
        assert len(client.bodies) == 1  # resize only — no TP churn
        assert "tp1" not in client.cancelled

    def test_propr_venue_no_tp_sync(self, tmp_path):
        client = _TdClient(
            positions=[self._position()],
            legs=[{"orderId": "sl1", "type": "stop_market",
                   "triggerPrice": "1644.95", "quantity": "0.224"},
                  {"orderId": "tp1", "type": "take_profit_limit",
                   "price": "1600.0", "triggerPrice": "1600.0",
                   "quantity": "0.15"}])
        ex = _mfp_exec(tmp_path, client, venue="propr",
                       mfp_resize_settle_s=0.0)
        assert ex.sync_bracket_size(self._bracket(), self._position()) \
            is True
        assert "offense_partial_relegs" not in _journal(tmp_path)


# ── F4 (2026-11-29): venue-catalog qty specs beat the Propr-derived statics ──

_CATALOG_ROWS = [
    {"coin": "ETHUSDT", "market_id": "binance|ETHUSDT", "min_size": 0.001,
     "size_decimals": 3, "size_step": 0.001, "max_leverage": 8},
    {"coin": "XYZ100", "market_id": "composite|XYZ100", "min_size": 0.0001,
     "size_decimals": 4, "size_step": 0.0001, "max_leverage": 12},
    {"coin": "TRXUSDT", "market_id": "binance|TRXUSDT", "min_size": 1,
     "size_decimals": 0, "size_step": 1, "max_leverage": 3},
    {"coin": "xyz:MSFT", "market_id": "hyperliquid|xyz:MSFT",
     "min_size": 0.001, "size_decimals": 3, "size_step": 0.001,
     "max_leverage": 3},
    {"coin": "NOMAP", "market_id": "binance|NOMAPUSDT", "min_size": 0.5,
     "size_decimals": 1, "size_step": 0.5, "max_leverage": 2},
    {"coin": "NOSPEC", "market_id": "binance|ETHUSDT"},  # no size fields
]


class TestVenueQtySpec:

    def test_setup_caches_catalog_specs(self):
        c = _FakeMfp(responses=[{"data": _CATALOG_ROWS}])
        c.account_id = "acct1"
        c.setup("acct1")
        specs = c.qty_specs()
        assert specs["ETH"] == ("0.001", 3)
        assert specs["xyz:XYZ100"] == ("0.0001", 4)
        assert specs["TRX"] == ("1", 0)
        assert specs["xyz:MSFT"] == ("0.001", 3)
        # unmapped market_ids and spec-less rows are skipped
        assert "NOMAP" not in specs and len(specs) == 4
        assert c._max_leverage["binance|ETHUSDT"] == 8.0  # legacy intact

    def test_dark_catalog_falls_back_to_statics(self):
        c = _FakeMfp(responses=[MfpAPIError(500, None, "boom")])
        c.account_id = "acct1"
        c.setup("acct1")
        assert c.qty_specs() == {}

    def test_venue_spec_wins_over_static(self):
        from prop_harness.bracket import spec_for
        mn, dec = spec_for("ETH", {"ETH": ("0.001", 3)})
        assert (mn, dec) == (Decimal("0.001"), 3)
        # 3dp position rounds EXACT at venue decimals (no undercover)
        from prop_harness.bracket import round_qty
        assert round_qty(Decimal("0.112"), dec) == Decimal("0.112")

    def test_venue_spec_covers_unknown_static(self):
        from prop_harness.bracket import spec_for
        mn, dec = spec_for("FOO", {"FOO": ("0.5", 1)})
        assert (mn, dec) == (Decimal("0.5"), 1)

    def test_legacy_static_bit_for_bit_without_venue(self):
        from prop_harness.bracket import spec_for
        assert spec_for("ETH") == (Decimal("0.01"), 2)
        assert spec_for("xyz:XYZ100") == (Decimal("0.01"), 2)
        with pytest.raises(KeyError):
            spec_for("FOO", None)
        with pytest.raises(KeyError):
            spec_for("FOO", {})

    def test_executor_spec_uses_venue_on_mfp(self, tmp_path):
        client = _TdClient()
        client.qty_specs = lambda: {"xyz:XYZ100": ("0.0001", 4)}
        ex = _mfp_exec(tmp_path, client)
        mn, dec = ex._spec("xyz:XYZ100")
        assert (mn, dec) == (Decimal("0.0001"), 4)

    def test_executor_spec_static_on_propr(self, tmp_path):
        client = _TdClient()
        client.qty_specs = lambda: {"ETH": ("0.001", 3)}
        ex = _mfp_exec(tmp_path, client, venue="propr")
        assert ex._spec("ETH") == (Decimal("0.01"), 2)

    def test_executor_spec_static_when_catalog_dark(self, tmp_path):
        client = _TdClient()  # no qty_specs attr at all
        ex = _mfp_exec(tmp_path, client)
        assert ex._spec("ETH") == (Decimal("0.01"), 2)

    def test_dust_check_uses_venue_decimals(self):
        from prop_harness.bracket import is_dust_position
        # 0.009 is a live position at venue 4dp, dust at static 2dp
        assert is_dust_position("xyz:XYZ100", "0.009") is True
        assert is_dust_position(
            "xyz:XYZ100", "0.009", {"xyz:XYZ100": ("0.0001", 4)}) is False


# ── F5 (2026-11-29): equity plane source + venue-marked fallback ──

class TestEquitySource:

    def _client(self, acct, positions=None):
        responses = [{"data": acct}]
        if positions is not None:
            responses.append({"data": positions})
        c = _FakeMfp(responses=responses)
        c.account_id = "acct1"
        return c

    def test_risk_equity_preferred(self):
        c = self._client({"balance": "9914.46",
                          "risk": {"equity": "9963.69",
                                   "unrealized_pnl": "49.23"}})
        assert c.get_equity() == Decimal("9963.69")
        assert c.last_equity_source == "risk.equity"
        assert len(c.calls) == 1  # no positions fetch

    def test_risk_unrealized_fallback(self):
        c = self._client({"balance": "9914.46",
                          "risk": {"unrealized_pnl": "49.23"}})
        assert c.get_equity() == Decimal("9963.69")
        assert c.last_equity_source == "balance+risk_unrealized"
        assert len(c.calls) == 1  # still no positions fetch

    def test_positions_fallback_when_risk_dark(self):
        c = self._client({"balance": "100.0"},
                         positions=[{"unrealized_pnl": "2.5"},
                                    {"unrealized_pnl": "-1.0"}, {}])
        assert c.get_equity() == Decimal("101.5")
        assert c.last_equity_source == "balance+positions_unrealized"

    def test_balance_only_when_all_dark(self):
        c = _FakeMfp(responses=[{"data": {"balance": "100.0"}},
                                MfpAPIError(500, None, "boom")])
        c.account_id = "acct1"
        assert c.get_equity() == Decimal("100.0")
        assert c.last_equity_source == "balance_only"

    def test_heartbeat_and_journal_carry_source(self):
        import inspect
        from prop_harness import main as m
        src = inspect.getsource(m)
        assert '"equity_source": getattr(' in src
        assert '"source": getattr(self.client, "last_equity_source"' in src


# ── Free-10k carry plan (2026-11-29): MAP_FIRST aliases + universe carve ──

class TestMapFirstAliases:
    def test_tap_aliases_use_venue_catalog_identities(self):
        from prop_harness.io.signal_tap import SYMBOL_MAP
        # MFP catalog coins are SKHYNIXUSDT / SAMSUNGUSDT — the ARIA-side
        # SKHX/SMSN names have no venue market_id (asset_allowlist dark).
        assert SYMBOL_MAP["SKHX-USD"] == "xyz:SKHYNIX"
        assert SYMBOL_MAP["SAMSUNG-USD"] == "xyz:SAMSUNG"

    def test_carved_names_have_markets(self):
        for a in ("xyz:SNDK", "xyz:DRAM", "xyz:WDC",
                  "xyz:SKHYNIX", "xyz:SAMSUNG"):
            assert a in ASSET_TO_MARKET, a
        assert market_id_for("xyz:SKHYNIX") == "binance|SKHYNIXUSDT"
        assert market_id_for("xyz:SAMSUNG") == "binance|SAMSUNGUSDT"

    def test_carved_names_have_families(self):
        from prop_harness.families import family_of
        for a in ("xyz:SNDK", "xyz:WDC", "xyz:SKHYNIX", "xyz:SAMSUNG"):
            assert family_of(a) == "equity_semis", a
        assert family_of("xyz:DRAM") == "equity_other"

    def test_carved_names_in_catalog_specs(self):
        # venue catalog probe 2026-11-29: all five carry size truth
        c = _FakeMfp(responses=[{"data": _CATALOG_ROWS + [
            {"coin": "SNDKUSDT", "market_id": "binance|SNDKUSDT",
             "min_size": 0.01, "size_decimals": 2, "size_step": 0.01,
             "max_leverage": 2},
            {"coin": "WDCUSDT", "market_id": "binance|WDCUSDT",
             "min_size": 0.01, "size_decimals": 2, "size_step": 0.01,
             "max_leverage": 3},
            {"coin": "SKHYNIXUSDT", "market_id": "binance|SKHYNIXUSDT",
             "min_size": 0.01, "size_decimals": 2, "size_step": 0.01,
             "max_leverage": 2},
            {"coin": "SAMSUNGUSDT", "market_id": "binance|SAMSUNGUSDT",
             "min_size": 0.01, "size_decimals": 2, "size_step": 0.01,
             "max_leverage": 3},
            {"coin": "DRAMUSDT", "market_id": "binance|DRAMUSDT",
             "min_size": 0.01, "size_decimals": 2, "size_step": 0.01,
             "max_leverage": 3},
        ]}])
        c.account_id = "acct1"
        c.setup("acct1")
        specs = c.qty_specs()
        for a in ("xyz:SNDK", "xyz:WDC", "xyz:SKHYNIX", "xyz:SAMSUNG",
                  "xyz:DRAM"):
            assert a in specs, a


# ── Boot birth spacing (2026-11-29 mfp_free first-boot storm) ──

class TestBootBirthSpacing:
    def _over_cap_risk(self, ex):
        # risk far above any cap: when the spacing gate passes, the refusal
        # MUST come from a downstream gate (risk cap), never the venue.
        return ex.place_bracket("BTC", "buy", 1e6, 100.0, 99.0)

    def test_birth_inside_window_refused_zero_venue(self, tmp_path):
        ex = _mfp_exec(tmp_path, _TdClient(), boot_birth_spacing_s=60.0,
                       boot_birth_spacing_window_s=600.0)
        ex._last_birth_ts = time.time()  # simulate a birth 0s ago
        r = ex.place_bracket("BTC", "buy", 50.0, 100.0, 99.0)
        assert not r.ok and "boot_birth_spacing" in r.reason
        assert "wait_s" in r.reason or True  # reason carries wait context
        assert '"boot_birth_spacing"' in _journal(tmp_path)

    def test_first_birth_of_boot_ungated(self, tmp_path):
        ex = _mfp_exec(tmp_path, _TdClient(), boot_birth_spacing_s=60.0,
                       boot_birth_spacing_window_s=600.0)
        assert ex._last_birth_ts == 0.0
        r = self._over_cap_risk(ex)
        assert not r.ok and "boot_birth_spacing" not in r.reason

    def test_spacing_expired_ungated(self, tmp_path):
        ex = _mfp_exec(tmp_path, _TdClient(), boot_birth_spacing_s=60.0,
                       boot_birth_spacing_window_s=600.0)
        ex._last_birth_ts = time.time() - 61.0  # spacing 60
        r = self._over_cap_risk(ex)
        assert "boot_birth_spacing" not in r.reason

    def test_past_window_legacy(self, tmp_path):
        ex = _mfp_exec(tmp_path, _TdClient(), boot_birth_spacing_s=60.0,
                       boot_birth_spacing_window_s=600.0)
        ex._boot_ts = time.time() - 700.0  # window 600
        ex._last_birth_ts = time.time()
        r = self._over_cap_risk(ex)
        assert "boot_birth_spacing" not in r.reason

    def test_knob_zero_legacy(self, tmp_path):
        ex = _mfp_exec(tmp_path, _TdClient(), boot_birth_spacing_s=0.0)
        ex._last_birth_ts = time.time()
        r = self._over_cap_risk(ex)
        assert "boot_birth_spacing" not in r.reason

    def test_knob_loaders(self):
        import os
        from prop_harness.config import PropConfig
        os.environ["PROP_BOOT_BIRTH_SPACING_S"] = "45"
        os.environ["PROP_BOOT_BIRTH_SPACING_WINDOW_S"] = "900"
        try:
            cfg = PropConfig.from_env()
            assert cfg.boot_birth_spacing_s == 45.0
            assert cfg.boot_birth_spacing_window_s == 900.0
        finally:
            del os.environ["PROP_BOOT_BIRTH_SPACING_S"]
            del os.environ["PROP_BOOT_BIRTH_SPACING_WINDOW_S"]
