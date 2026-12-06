"""Hyro venue integration pins (GOV-T3-4, 2026-12-06 — HyroTrader 5k
one-step swing seat, GIANT rank, sim-bybit.hyro.trade).

Pins the translation contract between the harness's propr-shaped internals
and the Bybit V5 wire protocol (verified live 2026-12-06): HMAC header
shape, symbol roster hard-refuse (stocks UNMAPPED at birth), leg
translation incl. the triggerDirection truth table, retCode->error
taxonomy, 36-char orderLinkId truncation, round-DOWN qty, order/position
normalization to harness shapes, closed-pnl synthesis, mark staleness
fail-closed, flatten-at-birth, and the main.py wiring (classifier +
mark plane + config secret loader).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time

import pytest

from prop_harness.io.hyro_client import (
    ASSET_TO_MARKET,
    HyroAPIError,
    HyroClient,
    HyroUnknownState,
    _fmt_num,
    _link_id,
    _step_decimals,
    is_supported_asset,
    market_id_for,
)


# ── fakes ──


class _Resp:
    def __init__(self, status_code=200, body=None, headers=None, text=None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self.text = text if text is not None else json.dumps(body or {})

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class _FakeSession:
    """Queued raw-transport responses; records every request."""

    def __init__(self, responses=()):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def request(self, method, url, timeout=None, headers=None, params=None,
                data=None):
        self.calls.append({"method": method, "url": url, "headers": headers,
                           "params": params,
                           "payload": json.loads(data) if data else None})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class _FakeHyro(HyroClient):
    """No HTTP above _request: calls recorded, responses queued."""

    def __init__(self, responses=None, **kw):
        kw.setdefault("api_key", "hyro_test")
        kw.setdefault("api_secret", "secret")
        kw.setdefault("base_url", "https://fake")
        super().__init__(**kw)
        self.calls: list[dict] = []
        self.responses = list(responses or [])

    def _request(self, method, path, params=None, payload=None):
        self.calls.append({"method": method, "path": path,
                           "params": params, "payload": payload})
        if self.responses:
            r = self.responses.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        return {}

    def _pace_write(self):
        pass


def _client(**kw) -> HyroClient:
    return HyroClient(api_key="hyro_key", api_secret="hyro_secret",
                      base_url="https://fake", **kw)


# ── 1. symbol roster ──


class TestSymbolMap:
    def test_known_translations(self):
        assert market_id_for("BTC") == "BTCUSDT"
        assert market_id_for("ETH") == "ETHUSDT"
        assert market_id_for("kBONK") == "1000BONKUSDT"
        assert market_id_for("1000SHIB") == "SHIB1000USDT"  # Bybit shape
        assert market_id_for("xyz:GOLD") == "XAUUSDT"
        assert market_id_for("xyz:SILVER") == "XAGUSDT"

    def test_crypto_complex_mapped(self):
        for t in ("BTC ETH SOL XRP DOGE LINK UNI AAVE NEAR TAO HYPE FARTCOIN "
                  "PENGU WIF XMR ZEC SUI SEI INJ APT ARB OP LTC BNB "
                  "QNT VIRTUAL PAXG TIA").split():
            assert t in ASSET_TO_MARKET, t

    def test_crypto_census_complete(self):
        # Every non-xyz SYMBOL_MAP asset must have a Hyro route — an
        # unmapped crypto name silently dies at the tap (QNT was
        # venue_unlisted while Hyro listed QNTUSDT). A failure here means
        # decide: roster it or consciously refuse it.
        from prop_harness.io.signal_tap import SYMBOL_MAP
        crypto = {a for a in SYMBOL_MAP.values() if not a.startswith("xyz:")}
        assert sorted(crypto - set(ASSET_TO_MARKET)) == []

    def test_equity_perp_carveout_20261206(self):
        # Governor order 2026-12-06: Hyro lists the Anthropic pre-IPO perp
        # (ANTUSDT $127.55 ≈ xyz:ANT $126.2) and the Cerebras perp
        # (CBRSUSDT $104.80 ≈ xyz:CBRS $104.2) as plain 24/7 linear perps,
        # no STOCK dual. On MFP, ANT = Aragon — never cross-apply.
        assert market_id_for("xyz:ANT") == "ANTUSDT"
        assert market_id_for("xyz:CBRS") == "CBRSUSDT"
        assert is_supported_asset("xyz:ANT")
        assert is_supported_asset("xyz:CBRS")

    def test_stocks_unmapped_at_birth(self):
        # Hyro catalog carries ambiguous duals (AMDUSDT vs AMDSTOCKUSDT) —
        # stocks hard-refuse until a dedicated probe resolves the shape.
        assert not is_supported_asset("xyz:AMD")
        with pytest.raises(KeyError):
            market_id_for("xyz:AMD")

    def test_unknown_hard_refuses(self):
        assert not is_supported_asset("NOPE")
        with pytest.raises(KeyError):
            market_id_for("NOPE")


# ── 2. link id / numeric formatting ──


class TestLinkId:
    def test_short_passthrough(self):
        assert _link_id("abc123") == "abc123"
        assert _link_id("x" * 36) == "x" * 36

    def test_long_truncates_to_36_deterministic(self):
        intent = "hyro-seat-intent-" + "a" * 60
        a, b = _link_id(intent), _link_id(intent)
        assert a == b
        assert len(a) == 36
        digest = hashlib.md5(intent.encode()).hexdigest()[:8]
        assert a == f"{intent[:27]}_{digest}"

    def test_distinct_intents_distinct_links(self):
        assert _link_id("i" * 40 + "1") != _link_id("i" * 40 + "2")


class TestFmtNum:
    def test_no_float_artifacts(self):
        assert _fmt_num(0.00100000) == "0.001"
        assert _fmt_num("1.50000000") == "1.5"
        assert _fmt_num(100) == "100"

    def test_no_sci_notation(self):
        assert _fmt_num(0.00000001) == "0.00000001"
        assert _fmt_num(123456789) == "123456789"


class TestStepDecimals:
    def test_decimals(self):
        assert _step_decimals("0.001") == 3
        assert _step_decimals("1") == 0
        assert _step_decimals("0.10") == 1


# ── 3. transport: signing + retCode taxonomy ──


class TestSigning:
    def test_get_signs_sorted_query(self):
        c = _client()
        sess = _FakeSession([_Resp(200, {"retCode": 0, "result": {"ok": 1}})])
        c._session = sess
        c._get("/v5/market/time", {"b": "2", "a": "1"})
        call = sess.calls[0]
        h = call["headers"]
        assert h["X-BAPI-API-KEY"] == "hyro_key"
        assert h["X-BAPI-SIGN-TYPE"] == "2"
        assert h["X-BAPI-RECV-WINDOW"] == "5000"
        pre = h["X-BAPI-TIMESTAMP"] + "hyro_key" + "5000" + "a=1&b=2"
        expect = hmac.new(b"hyro_secret", pre.encode(),
                          hashlib.sha256).hexdigest()
        assert h["X-BAPI-SIGN"] == expect

    def test_get_sends_params_in_signed_order(self):
        # WHY: the signed qs must byte-match what requests serializes;
        # signing a sorted qs while sending the raw dict was 10004 on
        # any non-alphabetical call (order/realtime, order/history).
        c = _client()
        sess = _FakeSession([_Resp(200, {"retCode": 0, "result": {}})])
        c._session = sess
        c._get("/v5/order/realtime",
               {"settleCoin": "USDT", "category": "linear", "limit": "50"})
        params = sess.calls[0]["params"]
        assert list(params.keys()) == ["category", "limit", "settleCoin"]

    def test_post_signs_compact_json(self, monkeypatch):
        monkeypatch.setattr(time, "sleep", lambda s: None)
        c = _client()
        sess = _FakeSession([_Resp(200, {"retCode": 0, "result": {}})])
        c._session = sess
        c._post("/v5/order/create", {"b": 1, "a": "x y"})
        call = sess.calls[0]
        assert call["payload"] == {"b": 1, "a": "x y"}
        body = json.dumps({"b": 1, "a": "x y"}, separators=(",", ":"))
        h = call["headers"]
        pre = h["X-BAPI-TIMESTAMP"] + "hyro_key" + "5000" + body
        expect = hmac.new(b"hyro_secret", pre.encode(),
                          hashlib.sha256).hexdigest()
        assert h["X-BAPI-SIGN"] == expect
        assert h["Content-Type"] == "application/json"


class TestRetCodeTaxonomy:
    def test_retcode_zero_returns_result(self):
        c = _client()
        c._session = _FakeSession(
            [_Resp(200, {"retCode": 0, "result": {"x": 1}})])
        assert c._get("/v5/x") == {"x": 1}
        assert c.consecutive_failures == 0

    def test_rate_limit_maps_429_and_counts(self):
        c = _client()
        c._session = _FakeSession(
            [_Resp(200, {"retCode": 10006, "retMsg": "too many"})])
        with pytest.raises(HyroAPIError) as exc:
            c._get("/v5/x")
        assert exc.value.status_code == 429
        assert exc.value.code == 10006
        assert c.consecutive_failures == 1

    def test_api_error_at_http_200_is_4xx_class(self):
        c = _client()
        c._session = _FakeSession(
            [_Resp(200, {"retCode": 110001, "retMsg": "order not exists"})])
        with pytest.raises(HyroAPIError) as exc:
            c._get("/v5/x")
        assert exc.value.status_code == 400
        assert exc.value.code == 110001
        # plain refusal is not a venue-health strike
        assert c.consecutive_failures == 0

    def test_5xx_unknown_state(self):
        c = _client()
        c._session = _FakeSession([_Resp(503, None, text="gateway")])
        with pytest.raises(HyroUnknownState):
            c._get("/v5/x")
        assert c.consecutive_failures == 1

    def test_network_error_unknown_state(self):
        import requests as _rq
        c = _client()
        c._session = _FakeSession([_rq.ConnectionError("boom")])
        with pytest.raises(HyroUnknownState):
            c._get("/v5/x")
        assert c.consecutive_failures == 1

    def test_429_retries_once_then_succeeds(self, monkeypatch):
        monkeypatch.setattr(time, "sleep", lambda s: None)
        c = _client()
        c._session = _FakeSession([
            _Resp(429, None, headers={"Retry-After": "1"}, text="rl"),
            _Resp(200, {"retCode": 0, "result": {"ok": True}}),
        ])
        assert c._get("/v5/x") == {"ok": True}
        assert len(c._session.calls) == 2
        assert c.consecutive_failures == 0

    def test_non_json_body_is_api_error(self):
        c = _client()
        c._session = _FakeSession([_Resp(200, None, text="<html>")])
        with pytest.raises(HyroAPIError):
            c._get("/v5/x")
        assert c.consecutive_failures == 1

    def test_keys_required(self):
        with pytest.raises(ValueError):
            HyroClient(api_key="", api_secret="s")
        with pytest.raises(ValueError):
            HyroClient(api_key="k", api_secret="")


# ── 4. setup / catalog ──


def _instrument(symbol, min_qty="0.001", step="0.001", max_lev="25",
                tick="0.1"):
    return {"symbol": symbol,
            "lotSizeFilter": {"minOrderQty": min_qty, "qtyStep": step},
            "priceFilter": {"tickSize": tick},
            "leverageFilter": {"maxLeverage": max_lev}}


class TestSetup:
    def test_paginates_and_loads_catalog(self):
        c = _FakeHyro(responses=[
            {"list": [_instrument("BTCUSDT", "0.001", "0.001", "100")],
             "nextPageCursor": "page2"},
            {"list": [_instrument("ETHUSDT", "0.01", "0.01", "50")],
             "nextPageCursor": ""},
        ])
        assert c.setup("hyro_5k_1") == "hyro_5k_1"
        assert c.account_id == "hyro_5k_1"
        assert c._lot["BTCUSDT"] == ("0.001", "0.001")
        assert c._lot["ETHUSDT"] == ("0.01", "0.01")
        assert c._max_leverage["BTCUSDT"] == 100.0
        assert c._max_leverage["ETHUSDT"] == 50.0
        assert c._tick["BTCUSDT"] == "0.1"
        assert c.calls[1]["params"]["cursor"] == "page2"

    def test_dark_catalog_empties_ticks(self):
        c = _FakeHyro(responses=[HyroUnknownState("down")])
        c.setup()
        assert c._tick == {}

    def test_dark_catalog_empties_statics(self):
        c = _FakeHyro(responses=[HyroUnknownState("down")])
        c.setup()
        assert c._lot == {} and c._max_leverage == {}
        # dark catalog -> harness statics rule (never refuse blind)
        assert c.catalog_live("BTC") is True
        assert c.qty_specs() == {}

    def test_qty_specs_from_catalog(self):
        c = _FakeHyro(responses=[
            {"list": [_instrument("BTCUSDT", "0.001", "0.001"),
                      _instrument("SOLUSDT", "0.1", "0.1")],
             "nextPageCursor": ""},
        ])
        c.setup()
        specs = c.qty_specs()
        assert specs["BTC"] == ("0.001", 3)
        assert specs["SOL"] == ("0.1", 1)
        assert "DOGE" not in specs  # absent from catalog drops out

    def test_catalog_live_false_when_symbol_delisted(self):
        c = _FakeHyro(responses=[
            {"list": [_instrument("BTCUSDT")], "nextPageCursor": ""}])
        c.setup()
        assert c.catalog_live("BTC") is True
        assert c.catalog_live("ETH") is False


# ── 5. equity ──


class TestEquity:
    def test_total_equity_primary(self):
        c = _FakeHyro(responses=[
            {"list": [{"totalEquity": "4929.844638104", "coin": []}]}])
        eq = c.get_equity()
        assert float(eq) == pytest.approx(4929.844638104)
        assert c.last_equity_source == "wallet.totalEquity"

    def test_coin_sum_fallback(self):
        c = _FakeHyro(responses=[
            {"list": [{"coin": [{"equity": "100.5"}, {"equity": "2.25"}]}]}])
        # totalEquity key absent -> degrade honestly to the coin sum
        assert float(c.get_equity()) == pytest.approx(102.75)
        assert c.last_equity_source == "wallet.coin_equity_sum"

    def test_dark_wallet_raises(self):
        c = _FakeHyro(responses=[{"list": []}])
        with pytest.raises(HyroAPIError):
            c.get_equity()
        assert c.last_equity_source == "dark"


# ── 6. normalization ──


class TestNormOrder:
    def test_status_map(self):
        n = HyroClient._norm_order
        assert n({"orderStatus": "New"})["status"] == "open"
        assert n({"orderStatus": "PartiallyFilled"})["status"] == "open"
        assert n({"orderStatus": "Untriggered"})["status"] == "pending"
        assert n({"orderStatus": "Filled"})["status"] == "Filled"

    def test_trigger_price_reclassifies_type(self):
        n = HyroClient._norm_order
        tp = n({"orderStatus": "Untriggered", "orderType": "Limit",
                "triggerPrice": "50000"})
        assert tp["type"] == "take_profit_limit"
        sl = n({"orderStatus": "Untriggered", "orderType": "Market",
                "triggerPrice": "40000"})
        assert sl["type"] == "stop_market"
        plain = n({"orderStatus": "New", "orderType": "Limit",
                   "price": "45000"})
        assert plain["type"] == "limit"

    def test_shape_contract(self):
        row = HyroClient._norm_order({
            "orderId": "o1", "orderLinkId": "intent-1",
            "symbol": "BTCUSDT", "orderType": "Market", "side": "Buy",
            "orderStatus": "New", "qty": "0.005", "reduceOnly": False})
        assert row["orderId"] == "o1"
        assert row["intentId"] == "intent-1"
        assert row["asset"] == "BTC" and row["base"] == "BTC"
        assert row["side"] == "buy"
        assert row["positionId"] == "BTCUSDT"
        assert row["quantity"] == "0.005"
        assert row["reduceOnly"] is False


class TestNormPosition:
    def test_long(self):
        p = HyroClient._norm_position({
            "symbol": "ETHUSDT", "side": "Buy", "size": "0.5",
            "avgPrice": "3000.5", "unrealisedPnl": "12.3",
            "cumRealisedPnl": "-1.2"})
        assert p["positionSide"] == "long"
        assert p["asset"] == "ETH"
        assert p["quantity"] == "0.5"
        assert p["entryPrice"] == "3000.5"
        assert p["unrealizedPnl"] == "12.3"
        assert p["realizedPnl"] == "-1.2"
        assert p["positionId"] == "ETHUSDT"

    def test_short_side(self):
        p = HyroClient._norm_position(
            {"symbol": "SOLUSDT", "side": "Sell", "size": "2"})
        assert p["positionSide"] == "short"


# ── 7. leg translation ──


class TestTranslateLeg:
    def setup_method(self):
        self.c = _FakeHyro()
        self.c._lot = {"BTCUSDT": ("0.001", "0.001")}

    def test_market_entry(self):
        body = self.c._translate_leg({
            "asset": "BTC", "type": "market", "side": "buy",
            "quantity": "0.005", "intentId": "i1"})
        assert body == {
            "category": "linear", "symbol": "BTCUSDT", "side": "Buy",
            "orderType": "Market", "qty": "0.005", "orderLinkId": "i1"}
        assert self.c._link_to_intent["i1"] == "i1"

    def test_limit_entry_gtc(self):
        body = self.c._translate_leg({
            "asset": "BTC", "type": "limit", "side": "buy",
            "quantity": "0.005", "price": "45000.5"})
        assert body["orderType"] == "Limit"
        assert body["price"] == "45000.5"
        assert body["timeInForce"] == "GTC"
        assert "triggerPrice" not in body

    def test_trigger_direction_truth_table(self):
        # Rise-trigger iff stop-on-Buy or TP-on-Sell.
        cases = [
            # (type, side, expected triggerDirection)
            ("stop_market", "sell", 2),        # long stop: trigger on fall
            ("stop_market", "buy", 1),         # short stop: trigger on rise
            ("take_profit_limit", "sell", 1),  # long TP: trigger on rise
            ("take_profit_limit", "buy", 2),   # short TP: trigger on fall
        ]
        for ptype, side, expect in cases:
            body = self.c._translate_leg({
                "asset": "BTC", "type": ptype, "side": side,
                "quantity": "0.005", "triggerPrice": "50000",
                "reduceOnly": True})
            assert body["triggerDirection"] == expect, (ptype, side)
            assert body["triggerBy"] == "MarkPrice"
            assert body["triggerPrice"] == "50000"
            assert body["reduceOnly"] is True

    def test_stop_market_is_conditional_market(self):
        body = self.c._translate_leg({
            "asset": "BTC", "type": "stop_market", "side": "sell",
            "quantity": "0.005", "triggerPrice": "44000",
            "reduceOnly": True})
        assert body["orderType"] == "Market"
        assert "price" not in body

    def test_tp_uses_price_or_trigger(self):
        body = self.c._translate_leg({
            "asset": "BTC", "type": "take_profit", "side": "sell",
            "quantity": "0.005", "triggerPrice": "51000",
            "reduceOnly": True})
        assert body["orderType"] == "Limit"
        assert body["price"] == "51000"

    def test_untranslatable_refuses(self):
        with pytest.raises(HyroAPIError):
            self.c._translate_leg({"asset": "BTC", "type": "trailing",
                                   "side": "buy", "quantity": "1"})
        with pytest.raises(HyroAPIError):
            self.c._translate_leg({"asset": "BTC", "type": "market",
                                   "side": "long", "quantity": "1"})
        with pytest.raises(KeyError):
            self.c._translate_leg({"asset": "NOPE", "type": "market",
                                   "side": "buy", "quantity": "1"})

    def test_qty_rounds_down_never_up(self):
        body = self.c._translate_leg({
            "asset": "BTC", "type": "market", "side": "buy",
            "quantity": "0.0059999"})
        assert body["qty"] == "0.005"

    def test_price_snaps_to_tick(self):
        # WHY: an off-tick price is a venue reject (10001), the defect that
        # blocked every hyro_5k entry on 2026-12-06.
        self.c._lot["ETHUSDT"] = ("0.01", "0.01")
        self.c._tick = {"ETHUSDT": "0.5"}
        body = self.c._translate_leg({
            "asset": "ETH", "type": "limit", "side": "buy",
            "quantity": "0.5", "price": "1400.7"})
        assert body["price"] == "1400.5"
        body = self.c._translate_leg({
            "asset": "ETH", "type": "stop_market", "side": "sell",
            "quantity": "0.5", "triggerPrice": "1390.24",
            "reduceOnly": True})
        assert body["triggerPrice"] == "1390"
        body = self.c._translate_leg({
            "asset": "ETH", "type": "take_profit_limit", "side": "sell",
            "quantity": "0.5", "triggerPrice": "1426.3",
            "reduceOnly": True})
        assert body["price"] == "1426.5"
        assert body["triggerPrice"] == "1426.5"

    def test_price_dark_catalog_passthrough(self):
        # no tick captured -> price passes through (statics doctrine)
        body = self.c._translate_leg({
            "asset": "BTC", "type": "limit", "side": "buy",
            "quantity": "0.005", "price": "45000.57"})
        assert body["price"] == "45000.57"


# ── 8. place_orders: ordering, leverage, flatten-at-birth ──


def _entry(asset="BTC", qty="0.005"):
    return {"asset": asset, "type": "market", "side": "buy",
            "quantity": qty, "intentId": f"entry-{asset}"}


def _stop(asset="BTC", qty="0.005"):
    return {"asset": asset, "type": "stop_market", "side": "sell",
            "quantity": qty, "triggerPrice": "44000", "reduceOnly": True,
            "intentId": f"stop-{asset}"}


def _tp(asset="BTC", qty="0.005"):
    return {"asset": asset, "type": "take_profit_limit", "side": "sell",
            "quantity": qty, "triggerPrice": "51000", "reduceOnly": True,
            "intentId": f"tp-{asset}"}


class TestPlaceOrders:
    def test_entries_first_then_legs(self):
        c = _FakeHyro(responses=[
            {},                                        # set-leverage
            {"orderId": "e1", "orderLinkId": "entry-BTC"},
            {"orderId": "s1", "orderLinkId": "stop-BTC"},
            {"orderId": "t1", "orderLinkId": "tp-BTC"},
        ])
        c._lot = {"BTCUSDT": ("0.001", "0.001")}
        placed = c.place_orders(
            {"orders": [_stop(), _tp(), _entry()]})  # legs listed first
        paths = [call["path"] for call in c.calls]
        assert paths == ["/v5/position/set-leverage",
                         "/v5/order/create", "/v5/order/create",
                         "/v5/order/create"]
        creates = [call["payload"] for call in c.calls
                   if call["path"] == "/v5/order/create"]
        assert creates[0]["orderLinkId"] == "entry-BTC"
        assert creates[0]["side"] == "Buy"
        assert creates[1]["reduceOnly"] is True
        assert [p["orderId"] for p in placed] == ["e1", "s1", "t1"]
        assert c._order_symbol["s1"] == "BTCUSDT"

    def test_leverage_clamped_by_venue_max(self):
        c = _FakeHyro(responses=[{}, {"orderId": "e1"}])
        c._lot = {"BTCUSDT": ("0.001", "0.001")}
        c._max_leverage = {"BTCUSDT": 3.0}
        c.place_orders({"orders": [_entry()]})
        lev = c.calls[0]
        assert lev["path"] == "/v5/position/set-leverage"
        assert lev["payload"]["buyLeverage"] == "3"

    def test_leverage_unchanged_is_idempotent(self):
        c = _FakeHyro(responses=[
            HyroAPIError(400, 110043, "leverage not modified"),
            {"orderId": "e1"},
        ])
        c._lot = {"BTCUSDT": ("0.001", "0.001")}
        placed = c.place_orders({"orders": [_entry()]})
        assert placed[0]["orderId"] == "e1"

    def test_flatten_at_birth_on_leg_reject(self):
        c = _FakeHyro(responses=[
            {},                                        # set-leverage
            {"orderId": "e1", "orderLinkId": "entry-BTC"},
            HyroAPIError(400, 10001, "leg rejected"),
        ])
        c._lot = {"BTCUSDT": ("0.001", "0.001")}
        flattened = {}
        c.cancel_all_open = lambda base=None: flattened.setdefault(
            "cancel", base) or 0
        c.close_position = lambda asset: flattened.setdefault(
            "close", asset) or []
        with pytest.raises(HyroAPIError) as exc:
            c.place_orders({"orders": [_entry(), _stop()]})
        assert exc.value.flattened is True
        assert exc.value.flatten_asset == "BTC"
        assert flattened == {"cancel": "BTC", "close": "BTC"}

    def test_no_flatten_when_disabled(self):
        c = _FakeHyro(flatten_at_birth=False, responses=[
            {}, {"orderId": "e1"},
            HyroAPIError(400, 10001, "leg rejected"),
        ])
        c._lot = {"BTCUSDT": ("0.001", "0.001")}
        c.close_position = lambda asset: pytest.fail("must not flatten")
        with pytest.raises(HyroAPIError) as exc:
            c.place_orders({"orders": [_entry(), _stop()]})
        assert not hasattr(exc.value, "flattened")


# ── 9. cancels / intent lookup ──


class TestCancel:
    def test_cancel_known_order(self):
        c = _FakeHyro(responses=[{"orderId": "s1"}])
        c._order_symbol["s1"] = "BTCUSDT"
        out = c.cancel_order("s1")
        assert out == {"orderId": "s1"}
        assert c.calls[0]["payload"] == {
            "category": "linear", "symbol": "BTCUSDT", "orderId": "s1"}

    def test_cancel_gone_order_is_none(self):
        c = _FakeHyro(responses=[
            HyroAPIError(400, 110001, "order does not exist")])
        c._order_symbol["s1"] = "BTCUSDT"
        assert c.cancel_order("s1") is None

    def test_cancel_unknown_id_scans_open_orders(self):
        c = _FakeHyro(responses=[
            {"list": [{"orderId": "x9", "symbol": "ETHUSDT",
                       "orderStatus": "New", "orderType": "Limit",
                       "side": "Sell", "qty": "1"}]},
            {"orderId": "x9"},
        ])
        out = c.cancel_order("x9")
        assert out == {"orderId": "x9"}
        assert c.calls[1]["payload"]["symbol"] == "ETHUSDT"

    def test_cancel_unfindable_is_none(self):
        c = _FakeHyro(responses=[{"list": []}])
        assert c.cancel_order("ghost") is None


class TestFindByIntent:
    def test_realtime_match(self):
        c = _FakeHyro(responses=[
            {"list": [{"orderId": "o1", "orderLinkId": "intent-7",
                       "symbol": "BTCUSDT", "orderStatus": "New",
                       "orderType": "Market", "side": "Buy", "qty": "1"}]},
        ])
        row = c.find_by_intent("intent-7")
        assert row["orderId"] == "o1"
        assert c.calls[0]["path"] == "/v5/order/realtime"

    def test_history_fallback(self):
        c = _FakeHyro(responses=[
            {"list": []},
            {"list": [{"orderId": "o2", "orderLinkId": "intent-8",
                       "symbol": "BTCUSDT", "orderStatus": "Filled",
                       "orderType": "Market", "side": "Buy", "qty": "1"}]},
        ])
        row = c.find_by_intent("intent-8")
        assert row["orderId"] == "o2"
        assert c.calls[1]["path"] == "/v5/order/history"
        assert c.calls[1]["params"]["orderLinkId"] == "intent-8"

    def test_long_intent_matches_via_truncated_link(self):
        intent = "i" * 50
        link = _link_id(intent)
        c = _FakeHyro(responses=[
            {"list": [{"orderId": "o3", "orderLinkId": link,
                       "symbol": "BTCUSDT", "orderStatus": "New",
                       "orderType": "Market", "side": "Buy", "qty": "1"}]},
        ])
        assert c.find_by_intent(intent)["orderId"] == "o3"

    def test_miss_returns_none(self):
        c = _FakeHyro(responses=[{"list": []}, {"list": []}])
        assert c.find_by_intent("nope") is None


# ── 10. positions / closes / trades ──


class TestPositions:
    def test_get_positions_filters_flat(self):
        c = _FakeHyro(responses=[
            {"list": [
                {"symbol": "BTCUSDT", "side": "Buy", "size": "0.5"},
                {"symbol": "ETHUSDT", "side": "Sell", "size": "0"},
            ]}])
        out = c.get_positions()
        assert [p["asset"] for p in out] == ["BTC"]
        assert c.calls[0]["params"]["settleCoin"] == "USDT"

    def test_close_position_market_reduce_only(self):
        c = _FakeHyro(responses=[
            {"list": [{"symbol": "BTCUSDT", "side": "Buy", "size": "0.5"}]},
            {"orderId": "c1"},
        ])
        c._lot = {"BTCUSDT": ("0.001", "0.001")}
        closed = c.close_position("BTC")
        assert closed[0]["asset"] == "BTC"
        leg = c.calls[1]["payload"]
        # orderLinkId is venue-mandatory (10001 without it) — the 2026-12-06
        # offense_partial_failed ×4 defect class. Assert presence + cap, then
        # compare the rest of the contract field-by-field.
        link = leg.pop("orderLinkId")
        assert link and len(link) <= 36
        assert leg == {"category": "linear", "symbol": "BTCUSDT",
                       "side": "Sell", "orderType": "Market",
                       "qty": "0.5", "reduceOnly": True}

    def test_close_flat_is_noop(self):
        c = _FakeHyro(responses=[{"list": []}])
        assert c.close_position("BTC") == []
        assert len(c.calls) == 1

    def test_reduce_position_clamps_to_position(self):
        c = _FakeHyro(responses=[
            {"list": [{"symbol": "BTCUSDT", "side": "Buy", "size": "0.5"}]},
            {"orderId": "r1"},
        ])
        c._lot = {"BTCUSDT": ("0.001", "0.001")}
        c.reduce_position("BTC", "0.9")  # ask more than held
        assert c.calls[1]["payload"]["qty"] == "0.5"
        link = c.calls[1]["payload"]["orderLinkId"]
        assert link and len(link) <= 36

    def test_reduce_links_unique_per_call(self):
        c = _FakeHyro(responses=[
            {"list": [{"symbol": "BTCUSDT", "side": "Buy", "size": "0.5"}]},
            {"orderId": "r1"},
            {"list": [{"symbol": "BTCUSDT", "side": "Buy", "size": "0.4"}]},
            {"orderId": "r2"},
        ])
        c._lot = {"BTCUSDT": ("0.001", "0.001")}
        c.reduce_position("BTC", "0.1")
        c.reduce_position("BTC", "0.1")
        links = [c.calls[1]["payload"]["orderLinkId"],
                 c.calls[3]["payload"]["orderLinkId"]]
        assert links[0] != links[1]  # idempotency handle must not collide

    def test_reduce_nonpositive_is_noop(self):
        c = _FakeHyro(responses=[
            {"list": [{"symbol": "BTCUSDT", "side": "Buy", "size": "0.5"}]},
        ])
        assert c.reduce_position("BTC", "0") == []
        assert len(c.calls) == 1


class TestClosedPnl:
    _ROWS = {"list": [
        {"symbol": "BTCUSDT", "orderId": "o1", "closedPnl": "12.50",
         "avgExitPrice": "45100", "updatedTime": "1800000100000"},
        {"symbol": "BTCUSDT", "orderId": "o2", "closedPnl": "-3.25",
         "avgExitPrice": "44900", "updatedTime": "1800000200000"},
    ]}

    def test_recent_closed_realized_newest_after_ts(self):
        c = _FakeHyro(responses=[dict(self._ROWS)])
        # since_ts between the two rows -> only the newer qualifies
        out = c.recent_closed_realized("BTC", 1800000150.0)
        assert out == pytest.approx(-3.25)

    def test_recent_closed_realized_none(self):
        c = _FakeHyro(responses=[dict(self._ROWS)])
        assert c.recent_closed_realized("BTC", 1800000300.0) is None

    def test_get_trades_shape(self):
        c = _FakeHyro(responses=[dict(self._ROWS)])
        trades = c.get_trades("BTC")
        assert len(trades) == 2
        t = trades[0]
        assert t["type"] == "close"
        assert t["asset"] == "BTC"
        assert t["realizedPnl"] == "12.50"
        assert t["fee"] == "0"  # closedPnl already net of fees
        assert t["executedAt"].endswith("Z")


# ── 11. marks ──


class TestMark:
    def test_fresh_mark(self):
        now_ms = int(time.time() * 1000)
        c = _FakeHyro(responses=[
            {"list": [{"markPrice": "45123.5"}], "time": str(now_ms)}])
        assert c.mark("BTC") == pytest.approx(45123.5)

    def test_stale_mark_fails_closed(self):
        old_ms = int((time.time() - 120) * 1000)
        c = _FakeHyro(responses=[
            {"list": [{"markPrice": "45123.5"}], "time": str(old_ms)}])
        assert c.mark("BTC") is None

    def test_empty_or_error_fails_closed(self):
        assert _FakeHyro(responses=[{"list": []}]).mark("BTC") is None
        assert _FakeHyro(responses=[HyroUnknownState("x")]).mark("BTC") is None


# ── 12. leverage surface ──


class TestLeverage:
    def test_set_leverage_capped(self):
        c = _FakeHyro(responses=[{}])
        c._max_leverage = {"BTCUSDT": 3.0}
        out = c.set_leverage("BTC", 10)
        assert out["leverage"] == 3.0  # venue maxLeverage binds
        assert c.calls[0]["payload"]["buyLeverage"] == "3"

    def test_set_leverage_unknown_venue_cap_uses_provision_ceiling(self):
        c = _FakeHyro(responses=[{}])
        # dark catalog -> _LEVERAGE_CAP (5) is the ceiling
        out = c.set_leverage("BTC", 10)
        assert out["leverage"] == 5.0
        assert c.calls[0]["payload"]["buyLeverage"] == "5"

    def test_set_leverage_unchanged_idempotent(self):
        c = _FakeHyro(responses=[
            HyroAPIError(400, 110043, "leverage not modified")])
        assert c.set_leverage("BTC", 5)["leverage"] == 5.0

    def test_leverage_limits_empty(self):
        assert _FakeHyro().leverage_limits() == {}

    def test_leverage_limits_surfaces_venue_truth(self):
        c = _FakeHyro()
        c._max_leverage = {"BTCUSDT": 150.0, "ARBUSDT": 75.0,
                           "NOPEUSDT": 25.0, "XRPUSDT": 0.0}
        out = c.leverage_limits()
        # asset-keyed, int, positive-only, unmapped symbols skipped
        assert out == {"overrides": {"BTC": 150, "ARB": 75}}

    def test_leverage_cap_constructor_param_binds_fallback(self):
        c = _FakeHyro(responses=[{}], leverage_cap=10.0)
        # dark catalog -> the seat's policy cap is the ceiling (was fixed 5.0)
        out = c.set_leverage("BTC", 10)
        assert out["leverage"] == 10.0
        assert c.calls[0]["payload"]["buyLeverage"] == "10"

    def test_ensure_leverage_uses_constructor_cap(self):
        c = _FakeHyro(responses=[{}], leverage_cap=10.0)
        c._max_leverage = {"BTCUSDT": 150.0}
        c._ensure_leverage("BTCUSDT")
        assert c.calls[0]["payload"]["buyLeverage"] == "10"

    def test_ensure_leverage_default_cap_unchanged(self):
        c = _FakeHyro(responses=[{}])
        c._max_leverage = {"BTCUSDT": 150.0}
        c._ensure_leverage("BTCUSDT")
        assert c.calls[0]["payload"]["buyLeverage"] == "5"


# ── 13. replace_exit_orders emulation ──


class TestReplaceExitOrders:
    def test_cancels_then_places(self):
        c = _FakeHyro(responses=[
            {"orderId": "ok"},                        # cancel
            {"orderId": "n1", "orderLinkId": "new-1"},  # place
        ])
        c._lot = {"BTCUSDT": ("0.001", "0.001")}
        c._order_symbol["old-1"] = "BTCUSDT"
        out = c.replace_exit_orders(
            "BTCUSDT", expected_position_size=0.5,
            expected_orders=[],
            operations=[
                {"action": "cancel", "order_id": "old-1"},
                {"action": "place", "order": {
                    "type": "stop_market", "side": "sell",
                    "quantity": "0.5", "triggerPrice": "44000",
                    "reduceOnly": True, "intentId": "new-1"}},
            ])
        assert out["placed"] == ["n1"]
        assert c.calls[0]["path"] == "/v5/order/cancel"
        assert c.calls[1]["path"] == "/v5/order/create"
        assert c.calls[1]["payload"]["symbol"] == "BTCUSDT"


# ── 14. main.py wiring ──


class TestMainWiring:
    def test_classifier_taxonomy(self):
        from prop_harness.main import classify_loop_error
        assert classify_loop_error(HyroAPIError(403, 1, "forbid")) == "http_403"
        assert classify_loop_error(HyroAPIError(429, 10006, "rl")) == "http_429"
        assert classify_loop_error(HyroAPIError(500, 1, "x")) == "http_5xx"
        assert classify_loop_error(HyroAPIError(400, 1, "x")) == "http_4xx"
        assert classify_loop_error(HyroUnknownState("503 down")) == "http_5xx"
        assert classify_loop_error(HyroUnknownState("timeout")) == "conn"

    def test_seat_mark_fn_hyro_uses_client_mark(self):
        from prop_harness.main import seat_mark_fn
        c = _FakeHyro()
        assert seat_mark_fn("hyro", None, c) == c.mark
        assert seat_mark_fn("mfp", None, c) == c.mark

    def test_seat_mark_fn_propr_uses_hl_plane(self):
        from prop_harness.main import seat_mark_fn
        hl = type("HL", (), {"mark": lambda self, a: 1.0})()
        assert seat_mark_fn("propr", hl, object()) is not None
        assert seat_mark_fn("propr", None, object()) is None


# ── 15. config: secret loader + venue ──


class TestConfig:
    def test_hyro_env_loads(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        (tmp_path / "prop.env").write_text(
            "PROP_ENABLED=1\nPROP_VENUE=hyro\nPROP_ACCOUNT_ID=hyro_5k_1\n"
            "PROP_API_KEY=hk\nPROP_API_SECRET=hs\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        for k in ("PROP_ENABLED", "PROP_VENUE", "PROP_ACCOUNT_ID",
                  "PROP_API_KEY", "PROP_API_SECRET"):
            os.environ.pop(k, None)
        try:
            cfg = PropConfig.from_env()
            assert cfg.venue == "hyro"
            assert cfg.api_key == "hk"
            assert cfg.api_secret == "hs"
            assert cfg.account_id == "hyro_5k_1"
        finally:
            for k in ("PROP_ENABLED", "PROP_VENUE", "PROP_ACCOUNT_ID",
                      "PROP_API_KEY", "PROP_API_SECRET"):
                os.environ.pop(k, None)

    def test_api_secret_defaults_blank(self):
        from prop_harness.config import PropConfig
        assert PropConfig().api_secret == ""

    def test_max_leverage_cap_default_and_env(self, tmp_path, monkeypatch):
        from prop_harness.config import PropConfig
        assert PropConfig().max_leverage_cap == 10.0
        (tmp_path / "prop.env").write_text(
            "PROP_ENABLED=1\nPROP_VENUE=hyro\nPROP_MAX_LEVERAGE_CAP=8\n")
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        os.environ.pop("PROP_MAX_LEVERAGE_CAP", None)
        try:
            assert PropConfig.from_env().max_leverage_cap == 8.0
        finally:
            os.environ.pop("PROP_MAX_LEVERAGE_CAP", None)
