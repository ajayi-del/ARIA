"""HyroTrader challenge client — Bybit V5 wire protocol, same duck-typed
surface as MyFundedPerpsClient (GOV-T3-4, 2026-12-06).

Verified live against https://sim-bybit.hyro.trade (2026-12-06 probes):
- auth: V5 HMAC-SHA256, sign = ts + api_key + recv_window + query|body,
  headers X-BAPI-API-KEY / X-BAPI-SIGN / X-BAPI-TIMESTAMP /
  X-BAPI-RECV-WINDOW / X-BAPI-SIGN-TYPE=2 (retCode 0 on signed reads)
- account: UNIFIED wallet, totalEquity in USDT (equity includes uPnL)
- catalog: GET /v5/market/instruments-info category=linear — crypto +
  stocks + metals as {T}USDT; lotSizeFilter (minOrderQty/qtyStep) and
  leverageFilter (maxLeverage) are the per-market size truth
- errors: HTTP 200 + retCode != 0 for API errors; 10006 = rate limit;
  110001 = order does not exist; 110043 = leverage unchanged (idempotent)

Translation strategy: harness keeps internal asset names; this client maps
to Hyro linear symbols via an explicit roster verified against the live
catalog at setup — unknown asset hard-refuses, never guesses. Stocks
(xyz: namespace) stay UNMAPPED at birth: the catalog carries ambiguous
duals (AMDUSDT vs AMDSTOCKUSDT) that need a dedicated probe. Bracket
batches translate per-leg: entry (Market/Limit) + reduceOnly conditional
legs (stop = Market+trigger, TP = Limit+trigger), triggerBy MarkPrice.
Netting venue: one position per symbol, positionId = symbol.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import requests

BASE_URL = "https://sim-bybit.hyro.trade"

# Roster: internal crypto name -> Hyro linear symbol. Mirrors the proven MFP
# crypto complex; presence in the venue catalog is verified at setup (a
# delisted/absent symbol drops out of _qty_specs and is_supported_asset
# answers False — hard refuse, never guess).
_CRYPTO = (
    "AAVE ADA AVAX BTC DOGE ENA ETH FARTCOIN HYPE LINK LIT NEAR ONDO PUMP "
    "SOL SUI TAO UNI WLD XMR XPL XRP ZEC AERO APT ARB ASTER ATOM BCH BNB "
    "CRV DOT ETHFI FIL HBAR ICP INJ JUP LDO LTC OP PENGU POL SEI TRUMP TRX "
    "WIF WLFI XLM DASH ETC FET GRASS JTO MON PENDLE PYTH RENDER "
    "QNT VIRTUAL PAXG TIA"
).split()
_SPECIAL: dict[str, str] = {
    "kBONK": "1000BONKUSDT",
    "kPEPE": "1000PEPEUSDT",
    "1000SHIB": "SHIB1000USDT",   # Bybit-shape (MFP: 1000SHIBUSDT)
    # Metals — unambiguous on the Hyro catalog (XAUUSDT/XAGUSDT).
    "xyz:GOLD": "XAUUSDT",
    "xyz:SILVER": "XAGUSDT",
    # 2026-12-06 equity-perp carve-out (Governor order): Hyro lists the
    # Anthropic pre-IPO perp as ANTUSDT ($127.55 ≈ xyz:ANT $126.2) and the
    # Cerebras perp as CBRSUSDT ($104.80 ≈ xyz:CBRS $104.2), both as plain
    # 24/7 linear perps with no STOCK dual. Price-verified against the
    # outbox stream. NOTE: on MFP, ANT = Aragon — do NOT cross-apply.
    # Seats admit these rows via PROP_TAP_CLASS_ALLOW.
    "xyz:ANT": "ANTUSDT",
    "xyz:CBRS": "CBRSUSDT",
}

ASSET_TO_MARKET: dict[str, str] = {
    **{t: f"{t}USDT" for t in _CRYPTO},
    **_SPECIAL,
}
MARKET_TO_ASSET: dict[str, str] = {v: k for k, v in ASSET_TO_MARKET.items()}

# Per-symbol leverage CEILING we provision (never exceeded); the venue's
# leverageFilter.maxLeverage clamps lower at set_leverage time.
_LEVERAGE_CAP = 5.0

# propr type -> translation mode. Bybit V5 has no distinct TP order type:
# protective TP = conditional Limit reduceOnly, stop = conditional Market
# reduceOnly, both triggerBy=MarkPrice.
_ORDER_TYPE_MAP = {
    "market": "Market",
    "limit": "Limit",
    "stop_market": "Market",
    "take_profit_limit": "Limit",
    "take_profit": "Limit",
}

_WRITE_GAP_S = 0.55      # conservative write pacing (venue limits unknown)
_MARK_STALE_S = 30.0     # ticker older than this -> mark None (fail closed)
_LINK_ID_MAX = 36        # Bybit orderLinkId hard limit


class HyroAPIError(Exception):
    def __init__(self, status_code: int, code: Any, message: str,
                 raw_body: Any = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.raw_body = raw_body
        super().__init__(f"[{status_code}] {code}: {message}")


class HyroUnknownState(Exception):
    """5xx/timeout: the order may or may not exist. Reconcile by intent."""


def is_supported_asset(asset: str) -> bool:
    return asset in ASSET_TO_MARKET


def market_id_for(asset: str) -> str:
    sym = ASSET_TO_MARKET.get(asset)
    if not sym:
        raise KeyError(f"no Hyro market mapping for {asset!r} — hard refuse")
    return sym


def _link_id(intent_id: str) -> str:
    """Deterministic intentId -> orderLinkId (36-char venue cap)."""
    if len(intent_id) <= _LINK_ID_MAX:
        return intent_id
    digest = hashlib.md5(intent_id.encode()).hexdigest()[:8]
    return f"{intent_id[:_LINK_ID_MAX - 9]}_{digest}"


def _fmt_num(x: Any) -> str:
    """Venue-safe numeric string: no float artifacts, no sci notation."""
    return format(Decimal(str(x)).normalize(), "f")


def _step_decimals(step: str) -> int:
    d = Decimal(str(step)).normalize()
    return max(0, -d.as_tuple().exponent)


class HyroClient:
    def __init__(self, api_key: str, api_secret: str,
                 base_url: str = BASE_URL, timeout: int = 30,
                 flatten_at_birth: bool = True,
                 leverage_cap: float = _LEVERAGE_CAP):
        if not api_key or not api_secret:
            raise ValueError("PROP_API_KEY + PROP_API_SECRET required (Hyro)")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.account_id: str = ""
        # Per-seat leverage policy ceiling (Hyro 10x doctrine): order-time
        # _ensure_leverage and the set_leverage fallback both clamp here so
        # boot pins and first-order pins can never disagree (2026-12-06 —
        # the hardcoded 5.0 silently dragged 10x boot pins to 5x).
        self._lev_cap = float(leverage_cap)
        # Gate-0 bare-leg law (same as MFP): a leg rejection after the entry
        # filled flattens the entry rather than leave a naked position.
        self.flatten_at_birth = flatten_at_birth
        # Same breaker contract as the other venue clients.
        self.consecutive_failures = 0
        self._key = api_key
        self._secret = api_secret.encode()
        self._last_write_ts = 0.0
        # Catalog truth loaded at setup: symbol -> (min_qty str, qty_step str),
        # symbol -> venue max leverage. Dark catalog -> empty dicts and the
        # harness's static specs rule (same doctrine as MFP F4).
        self._lot: dict[str, tuple[str, str]] = {}
        self._tick: dict[str, str] = {}  # symbol -> priceFilter.tickSize
        self._max_leverage: dict[str, float] = {}
        self._link_to_intent: dict[str, str] = {}
        self._order_symbol: dict[str, str] = {}
        # Which plane produced the last get_equity() value (F5 auditability).
        self.last_equity_source: str | None = None
        self._session = requests.Session()

    # ── transport ──

    def _sign(self, payload: str) -> dict[str, str]:
        ts = str(int(time.time() * 1000))
        rw = "5000"
        pre = ts + self._key + rw + payload
        return {
            "X-BAPI-API-KEY": self._key,
            "X-BAPI-SIGN": hmac.new(self._secret, pre.encode(),
                                    hashlib.sha256).hexdigest(),
            "X-BAPI-TIMESTAMP": ts,
            "X-BAPI-RECV-WINDOW": rw,
            "X-BAPI-SIGN-TYPE": "2",
        }

    def _pace_write(self) -> None:
        wait = _WRITE_GAP_S - (time.time() - self._last_write_ts)
        if wait > 0:
            time.sleep(wait)
        self._last_write_ts = time.time()

    def _request(self, method: str, path: str, params: dict | None = None,
                 payload: dict | None = None) -> Any:
        url = f"{self.base_url}{path}"
        if method == "GET":
            # WHY sorted-and-sent: the signed qs must byte-match what
            # requests serializes, so the SAME sorted dict is sent.
            sparams = dict(sorted((params or {}).items()))
            qs = "&".join(f"{k}={v}" for k, v in sparams.items())
            headers = self._sign(qs)
            req_args: dict[str, Any] = {"params": sparams}
        else:
            self._pace_write()
            body = json.dumps(payload or {}, separators=(",", ":"))
            headers = self._sign(body)
            headers["Content-Type"] = "application/json"
            req_args = {"data": body}
        try:
            resp = self._session.request(method, url, timeout=self.timeout,
                                         headers=headers, **req_args)
        except requests.RequestException as exc:
            self.consecutive_failures += 1
            raise HyroUnknownState(str(exc)) from exc
        if resp.status_code == 429:
            retry = float(resp.headers.get("Retry-After", "2") or 2)
            time.sleep(min(retry, 30.0))
            try:
                resp = self._session.request(method, url, timeout=self.timeout,
                                             headers=headers, **req_args)
            except requests.RequestException as exc:
                self.consecutive_failures += 1
                raise HyroUnknownState(str(exc)) from exc
        if resp.status_code >= 500:
            self.consecutive_failures += 1
            raise HyroUnknownState(f"{resp.status_code} {resp.text[:200]}")
        try:
            body = resp.json()
        except ValueError:
            self.consecutive_failures += 1
            raise HyroAPIError(resp.status_code, None,
                               resp.text[:200] or "non_json_response")
        ret = body.get("retCode")
        if ret == 0:
            self.consecutive_failures = 0
            return body.get("result", {})
        # V5 API error at HTTP 200. Map the rate-limit class onto the
        # harness's 429 taxonomy; everything else is a 4xx-class refusal.
        status = 429 if ret in (10006, 10016) else max(resp.status_code, 400)
        if status in (401, 403, 429):
            self.consecutive_failures += 1
        else:
            self.consecutive_failures = 0
        raise HyroAPIError(status, ret,
                           str(body.get("retMsg", "unknown_error")),
                           raw_body=body)

    def _get(self, path: str, params: dict | None = None) -> Any:
        return self._request("GET", path, params=params)

    def _post(self, path: str, payload: dict | None = None) -> Any:
        return self._request("POST", path, payload=payload)

    # ── discovery / account ──

    def setup(self, account_id: str | None = None) -> str:
        self.account_id = account_id or "hyro"
        try:
            lot: dict[str, tuple[str, str]] = {}
            tick_m: dict[str, str] = {}
            lev: dict[str, float] = {}
            cursor = ""
            while True:
                params: dict[str, Any] = {"category": "linear",
                                          "limit": 1000}
                if cursor:
                    params["cursor"] = cursor
                res = self._get("/v5/market/instruments-info", params)
                for r in res.get("list", []):
                    sym = r.get("symbol")
                    if not sym:
                        continue
                    lot_f = r.get("lotSizeFilter") or {}
                    if lot_f.get("minOrderQty") and lot_f.get("qtyStep"):
                        lot[sym] = (str(lot_f["minOrderQty"]),
                                    str(lot_f["qtyStep"]))
                    tick = (r.get("priceFilter") or {}).get("tickSize")
                    if tick:
                        tick_m[sym] = str(tick)
                    lev_f = r.get("leverageFilter") or {}
                    if lev_f.get("maxLeverage"):
                        try:
                            lev[sym] = float(lev_f["maxLeverage"])
                        except (TypeError, ValueError):
                            pass
                cursor = res.get("nextPageCursor") or ""
                if not cursor:
                    break
            self._lot = lot
            self._tick = tick_m
            self._max_leverage = lev
        except Exception:
            self._lot = {}
            self._tick = {}
            self._max_leverage = {}
        return self.account_id

    def qty_specs(self) -> dict[str, tuple[str, int]]:
        """internal asset -> (min_size str, size_decimals) from the venue
        catalog; empty when the catalog was dark at setup."""
        out: dict[str, tuple[str, int]] = {}
        for asset, sym in ASSET_TO_MARKET.items():
            spec = self._lot.get(sym)
            if spec:
                out[asset] = (spec[0], _step_decimals(spec[1]))
        return out

    def catalog_live(self, asset: str) -> bool:
        """True when the mapped symbol was present in the venue catalog at
        setup. Dark catalog -> True (harness statics rule, venue rejects)."""
        if not self._lot:
            return True
        return ASSET_TO_MARKET.get(asset, "") in self._lot

    def get_equity(self) -> Decimal:
        """UNIFIED wallet totalEquity (includes uPnL — probe 2026-12-06)."""
        res = self._get("/v5/account/wallet-balance",
                        {"accountType": "UNIFIED"})
        rows = res.get("list", [])
        if rows and rows[0].get("totalEquity") is not None:
            self.last_equity_source = "wallet.totalEquity"
            return Decimal(str(rows[0]["totalEquity"]))
        # Fail-closed is the harness's job; here we degrade honestly.
        total = Decimal("0")
        found = False
        for coin in (rows[0].get("coin", []) if rows else []):
            if coin.get("equity") is not None:
                total += Decimal(str(coin["equity"]))
                found = True
        if found:
            self.last_equity_source = "wallet.coin_equity_sum"
            return total
        self.last_equity_source = "dark"
        raise HyroAPIError(200, None, "wallet-balance carried no equity")

    # ── normalization ──

    @staticmethod
    def _asset_of_symbol(symbol: str) -> str:
        return MARKET_TO_ASSET.get(symbol, symbol)

    @classmethod
    def _norm_order(cls, o: dict) -> dict:
        status = str(o.get("orderStatus", ""))
        if status in ("New", "PartiallyFilled", "PartiallyFilledCanceled"):
            status = "open"
        elif status == "Untriggered":
            status = "pending"
        ptype = str(o.get("orderType", ""))
        if o.get("triggerPrice") not in (None, "", "0", "0.0"):
            ptype = ("take_profit_limit" if ptype == "Limit"
                     else "stop_market")
        else:
            ptype = {"Market": "market", "Limit": "limit"}.get(ptype, ptype)
        return {
            "orderId": o.get("orderId"),
            "intentId": o.get("orderLinkId"),
            "asset": cls._asset_of_symbol(o.get("symbol", "")),
            "base": cls._asset_of_symbol(o.get("symbol", "")),
            "type": ptype,
            "side": str(o.get("side", "")).lower(),
            "status": status,
            "quantity": str(o.get("qty", "0")),
            "price": o.get("price") or None,
            "triggerPrice": o.get("triggerPrice") or None,
            "positionId": o.get("symbol"),
            "reduceOnly": bool(o.get("reduceOnly")),
            "raw": o,
        }

    @classmethod
    def _norm_position(cls, p: dict) -> dict:
        side = str(p.get("side", "")).lower()
        return {
            "positionId": p.get("symbol"),
            "id": p.get("symbol"),
            "asset": cls._asset_of_symbol(p.get("symbol", "")),
            "base": cls._asset_of_symbol(p.get("symbol", "")),
            "positionSide": "long" if side == "buy" else "short",
            "side": side,
            "quantity": str(abs(float(p.get("size", 0) or 0))),
            "entryPrice": p.get("avgPrice"),
            "unrealizedPnl": p.get("unrealisedPnl", "0"),
            "realizedPnl": p.get("cumRealisedPnl", "0"),
            "raw": p,
        }

    # ── orders ──

    def get_orders(self, status: str | None = None, base: str | None = None,
                   limit: int = 100) -> list[dict]:
        params: dict[str, Any] = {"category": "linear", "limit": min(limit, 100)}
        if base:
            params["symbol"] = market_id_for(base)
        else:
            params["settleCoin"] = "USDT"
        rows = self._get("/v5/order/realtime", params).get("list", [])
        out = [self._norm_order(o) for o in rows]
        if status in ("open", "working"):
            out = [o for o in out if o["status"] in ("open", "pending")]
        return out

    def get_open_orders(self, base: str | None = None) -> list[dict]:
        return self.get_orders(status="open", base=base)

    def _translate_leg(self, o: dict) -> dict:
        asset = o.get("asset") or o.get("base")
        sym = market_id_for(asset)
        ptype = str(o.get("type"))
        order_type = _ORDER_TYPE_MAP.get(ptype)
        if not order_type:
            raise HyroAPIError(400, "untranslatable_type",
                               f"no Hyro mapping for order type {ptype!r}")
        side = str(o.get("side", "")).lower()
        if side not in ("buy", "sell"):
            raise HyroAPIError(400, "untranslatable_side",
                               f"no Hyro mapping for side {o.get('side')!r}")
        qty = self._round_qty(sym, o.get("quantity"))
        body: dict[str, Any] = {
            "category": "linear",
            "symbol": sym,
            "side": side.capitalize(),
            "orderType": order_type,
            "qty": qty,
        }
        if o.get("reduceOnly"):
            body["reduceOnly"] = True
        intent = o.get("intentId")
        if intent:
            link = _link_id(str(intent))
            body["orderLinkId"] = link
            self._link_to_intent[link] = str(intent)
        if ptype in ("limit", "take_profit_limit", "take_profit"):
            body["price"] = self._round_price(
                sym, o.get("price") or o.get("triggerPrice"))
            body["timeInForce"] = "GTC"
        if ptype in ("stop_market", "take_profit_limit", "take_profit"):
            body["triggerPrice"] = self._round_price(
                sym, o.get("triggerPrice") or o.get("price"))
            body["triggerBy"] = "MarkPrice"
            # Rise-trigger iff (stop on a Buy) or (TP on a Sell).
            is_stop = ptype == "stop_market"
            body["triggerDirection"] = 1 if is_stop == (side == "buy") else 2
        return body

    def _round_qty(self, symbol: str, quantity: Any) -> str:
        qty = Decimal(str(quantity))
        spec = self._lot.get(symbol)
        if spec:
            step = Decimal(spec[1])
            if step > 0:
                qty = (qty // step) * step  # round DOWN: never over-position
        return _fmt_num(qty)

    def _round_price(self, symbol: str, price: Any) -> str:
        """Snap to the venue tick — an off-tick price is a venue reject
        (10001), not a rounding preference."""
        p = Decimal(str(price))
        tick = self._tick.get(symbol)
        if tick:
            t = Decimal(tick)
            if t > 0:
                p = (p / t).to_integral_value(rounding=ROUND_HALF_UP) * t
        return _fmt_num(p)

    def place_orders(self, body: dict) -> list[dict]:
        """Translate a propr-shaped batch. Entry legs (reduceOnly False) go
        first so protection legs land against an open position.

        Flatten-at-birth (Gate-0 bare-leg law): a leg rejection AFTER the
        entry filled cancels survivors and closes the position, then
        re-raises with exc.flattened set — the abort round-tripped real
        capital and must book as such."""
        orders = body.get("orders", [])
        placed: list[dict] = []
        entries = [o for o in orders if not o.get("reduceOnly")]
        legs = [o for o in orders if o.get("reduceOnly")]
        try:
            for o in entries + legs:
                req = self._translate_leg(o)
                if not o.get("reduceOnly"):
                    self._ensure_leverage(req["symbol"])
                resp = self._post("/v5/order/create", req)
                row = self._norm_order({
                    "orderId": resp.get("orderId"),
                    "orderLinkId": resp.get("orderLinkId"),
                    "symbol": req["symbol"],
                    "orderType": req["orderType"],
                    "side": req["side"],
                    "orderStatus": "New",
                    "qty": req["qty"],
                    "price": req.get("price"),
                    "triggerPrice": req.get("triggerPrice"),
                    "reduceOnly": req.get("reduceOnly", False),
                })
                if row["orderId"]:
                    self._order_symbol[str(row["orderId"])] = req["symbol"]
                placed.append(row)
        except Exception as exc:
            if self.flatten_at_birth and entries and placed:
                asset = str(entries[0].get("asset") or "")
                try:
                    self.cancel_all_open(base=asset or None)
                    if asset:
                        self.close_position(asset)
                    exc.flattened = True  # type: ignore[attr-defined]
                    exc.flatten_asset = asset  # type: ignore[attr-defined]
                except Exception:
                    pass
            raise
        return placed

    def _ensure_leverage(self, symbol: str) -> None:
        target = min(self._lev_cap,
                     self._max_leverage.get(symbol, self._lev_cap))
        try:
            self._post("/v5/position/set-leverage", {
                "category": "linear", "symbol": symbol,
                "buyLeverage": _fmt_num(target),
                "sellLeverage": _fmt_num(target)})
        except HyroAPIError as exc:
            if exc.code != 110043:  # leverage not modified = idempotent OK
                raise

    def cancel_order(self, order_id: str) -> dict | None:
        symbol = self._order_symbol.get(str(order_id))
        if not symbol:
            for o in self.get_open_orders():
                if str(o.get("orderId")) == str(order_id):
                    symbol = market_id_for(o["base"])
                    break
        if not symbol:
            return None
        try:
            return self._post("/v5/order/cancel", {
                "category": "linear", "symbol": symbol,
                "orderId": str(order_id)})
        except HyroAPIError as exc:
            if exc.code == 110001:  # order does not exist = already gone
                return None
            raise

    def cancel_all_open(self, base: str | None = None) -> int:
        n = 0
        for order in self.get_open_orders(base=base):
            self.cancel_order(str(order["orderId"]))
            n += 1
        return n

    def find_by_intent(self, intent_id: str) -> dict | None:
        link = _link_id(str(intent_id))
        for o in self.get_orders(limit=100):
            if o.get("intentId") == link or o.get("intentId") == intent_id:
                return o
        try:
            rows = self._get("/v5/order/history", {
                "category": "linear", "orderLinkId": link,
                "limit": 5}).get("list", [])
        except HyroAPIError:
            return None
        for o in rows:
            return self._norm_order(o)
        return None

    def replace_exit_orders(
            self, position_id: str, *, expected_position_size: float,
            expected_orders: list[dict], operations: list[dict]) -> dict:
        """V5 has no atomic exit-order batch — emulate: apply cancel ops,
        then place ops (same idiom the harness used pre-MFP-atomic)."""
        sym = position_id if position_id in self._lot \
            else market_id_for(position_id)
        placed: list[dict] = []
        for op in operations:
            action = str(op.get("action") or op.get("op") or "")
            if action == "cancel" and op.get("order_id"):
                self.cancel_order(str(op["order_id"]))
        for op in operations:
            action = str(op.get("action") or op.get("op") or "")
            if action in ("place", "create", "modify"):
                order = dict(op.get("order") or op)
                order.setdefault("asset",
                                 MARKET_TO_ASSET.get(sym, position_id))
                placed.extend(self.place_orders({"orders": [order]}))
        return {"placed": [p.get("orderId") for p in placed]}

    # ── positions / trades ──

    def get_positions(self, status: str | None = "open",
                      base: str | None = None) -> list[dict]:
        params: dict[str, Any] = {"category": "linear",
                                  "settleCoin": "USDT"}
        if base:
            params.pop("settleCoin")
            params["symbol"] = market_id_for(base)
        rows = self._get("/v5/position/list", params).get("list", [])
        out = [self._norm_position(p) for p in rows]
        out = [p for p in out if Decimal(str(p.get("quantity", "0"))) > 0]
        if base:
            out = [p for p in out if p["base"] == base]
        return out

    def _closed_pnl_rows(self, asset: str | None, limit: int = 50) -> list[dict]:
        params: dict[str, Any] = {"category": "linear",
                                  "limit": min(limit, 100)}
        if asset:
            params["symbol"] = market_id_for(asset)
        return self._get("/v5/position/closed-pnl", params).get("list", [])

    def recent_closed_realized(self, asset: str, since_ts: float) -> float | None:
        """closedPnl of the newest close for asset at/after since_ts.
        Bybit closedPnl is net of fees — the fee-bleed honesty the MFP
        client reconstructs as realized_pnl - fees."""
        best = None
        for p in self._closed_pnl_rows(asset):
            try:
                ts = float(p.get("updatedTime") or 0) / 1000.0
            except (TypeError, ValueError):
                continue
            if ts < since_ts:
                continue
            if best is None or ts > best[0]:
                best = (ts, p)
        if best is None:
            return None
        try:
            return float(best[1].get("closedPnl") or 0.0)
        except (TypeError, ValueError):
            return None

    def close_position(self, asset: str) -> list[dict]:
        positions = self.get_positions(status="open", base=asset)
        if not positions:
            return []
        pos = positions[0]
        side = "Sell" if pos["positionSide"] == "long" else "Buy"
        # Venue hard-requires orderLinkId on EVERY create (10001) — ad-hoc
        # closes carry no upstream intent, so mint a unique synthetic link.
        link = _link_id(f"close-{asset}-{uuid.uuid4().hex[:16]}")
        self._post("/v5/order/create", {
            "category": "linear", "symbol": market_id_for(asset),
            "side": side, "orderType": "Market",
            "qty": self._round_qty(market_id_for(asset), pos["quantity"]),
            "reduceOnly": True, "orderLinkId": link})
        return [pos]

    def reduce_position(self, asset: str, quantity) -> list[dict]:
        """Sized partial close — R-rung partials / campaign hard-flats."""
        positions = self.get_positions(status="open", base=asset)
        if not positions:
            return []
        pos = positions[0]
        sym = market_id_for(asset)
        qty = min(Decimal(str(quantity)), Decimal(str(pos["quantity"])))
        if qty <= 0:
            return []
        side = "Sell" if pos["positionSide"] == "long" else "Buy"
        link = _link_id(f"reduce-{asset}-{uuid.uuid4().hex[:16]}")
        self._post("/v5/order/create", {
            "category": "linear", "symbol": sym,
            "side": side, "orderType": "Market",
            "qty": self._round_qty(sym, qty),
            "reduceOnly": True, "orderLinkId": link})
        return [pos]

    def get_trades(self, base: str | None = None, limit: int = 100) -> list[dict]:
        """Closing-leg rows synthesized from closed-pnl (shape pinned to
        what loss_stats.close_pnl_* parses)."""
        trades: list[dict] = []
        for p in self._closed_pnl_rows(base, limit=limit):
            asset = self._asset_of_symbol(p.get("symbol", ""))
            if base and asset != base:
                continue
            try:
                ts = float(p.get("updatedTime") or 0) / 1000.0
                iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
            except (TypeError, ValueError, OverflowError, OSError):
                iso = ""
            trades.append({
                "type": "close",
                "orderId": p.get("orderId"),
                "asset": asset,
                "base": asset,
                "price": p.get("avgExitPrice"),
                "realizedPnl": str(p.get("closedPnl", "0")),
                "fee": "0",  # closedPnl is already net of fees
                "executedAt": iso,
            })
        return trades[-limit:]

    # ── marks ──

    def quote(self, asset: str) -> dict:
        return self._get("/v5/market/tickers", {
            "category": "linear",
            "symbol": market_id_for(asset)})

    def mark(self, asset: str) -> float | None:
        """mark_fn for the executor/brains: fresh markPrice or None (fail
        closed — gates abstain on stale/dark ticks)."""
        try:
            res = self.quote(asset)
            rows = res.get("list", [])
            if not rows:
                return None
            px = rows[0].get("markPrice")
            ts = float(res.get("time") or 0) / 1000.0
            if px is None or (ts and (time.time() - ts) > _MARK_STALE_S):
                return None
            return float(px)
        except Exception:
            return None

    # ── leverage ──

    def leverage_limits(self) -> dict:
        # Venue truth from the setup() catalog, in the eval_profile
        # /leverage-limits/effective shape so target_leverage() can read it.
        # Dark catalog -> {} (static ladder fallback, same as before).
        if not self._max_leverage:
            return {}
        out = {}
        for sym, vmax in self._max_leverage.items():
            asset = MARKET_TO_ASSET.get(sym)
            if asset is None:
                continue
            try:
                v = int(float(vmax))
            except (TypeError, ValueError):
                continue
            if v > 0:
                out[asset] = v
        return {"overrides": out} if out else {}

    def set_leverage(self, asset: str, leverage: int,
                     margin_mode: str | None = None) -> dict:
        sym = market_id_for(asset)
        target = min(float(leverage),
                     self._max_leverage.get(sym, self._lev_cap))
        try:
            self._post("/v5/position/set-leverage", {
                "category": "linear", "symbol": sym,
                "buyLeverage": _fmt_num(target),
                "sellLeverage": _fmt_num(target)})
        except HyroAPIError as exc:
            if exc.code != 110043:
                raise
        return {"asset": asset, "leverage": target}
