"""MyFundedPerps REST client — same duck-typed surface as ProprClient.

Verified against docs.myfundedperpetuals.com OpenAPI 3.1 (2026-11-28):
- auth: Authorization Bearer fp_live_... key; base https://developers.myfundedperpetuals.com
- createOrder: market/limit/stop_market/take_limit + attached stop_loss_price/
  take_profit_price + client_order_id (unique, searchable) + Idempotency-Key
- position close: POST /v1/positions/{id}/close, partial `size` = sized reduce
- realized PnL: closed positions carry realized_pnl/fees (fills don't)
- rate limits: >=0.5s between writes, 30 orders/min, 250/hr; 429 + Retry-After
- min notional $10; eval accounts exempt from news/earnings blackouts

Translation strategy: harness keeps its internal asset names (xyz:CRWV, BTC);
this client maps to MFP market_ids via an explicit verified dict — unknown
asset hard-refuses, never guesses. Bracket batches translate per-leg: entry
(market/limit) + reduce_only conditional legs with target_position_id resolved
post-fill (netting venue, one position per market — matches harness law).
"""

from __future__ import annotations

import time
from decimal import Decimal
from typing import Any

import requests

BASE_URL = "https://developers.myfundedperpetuals.com"

# Verified live catalog GET /v1/markets 2026-11-28. Internal name → market_id.
# Stocks the Governor incorporated route binance|{T}USDT; AAPL/AMZN/MSFT are
# Hyperliquid-sourced on MFP (xyz: prefix on BOTH sides of the map).
_STOCK_BINANCE = (
    "AMD AVGO BABA BMNR COIN CRCL CRWV DRAM GOOGL HOOD INTC META MRVL MSTR "
    "MU NBIS NVDA ORCL PLTR SAMSUNG SKHYNIX SNDK SOXL SPCX TSLA TSM VVV WDC"
).split()
_STOCK_HL = ("AAPL", "AMZN", "MSFT")
_CRYPTO_BINANCE = (
    "AAVE ADA AVAX BTC DOGE ENA ETH FARTCOIN HYPE LINK LIT NEAR ONDO PUMP "
    "SOL SUI TAO UNI WLD XMR XPL XRP ZEC AERO APT ARB ASTER ATOM BCH BNB "
    "CRV DOT ETHFI FIL HBAR ICP INJ JUP LDO LTC OP PENGU POL SEI TRUMP TRX "
    "WIF WLFI XLM DASH ETC FET GRASS JTO MON PENDLE PYTH RENDER"
).split()
_SPECIAL: dict[str, str] = {
    "kBONK": "binance|1000BONKUSDT",
    "kPEPE": "binance|1000PEPEUSDT",
    "1000SHIB": "binance|1000SHIBUSDT",
    # Index perps (catalog 2026-11-28 / 2026-12-02): XYZ100 = composite feed,
    # JP225 = Hyperliquid xyz. SP500 (hyperliquid|xyz:SP500) is catalog-live
    # but deliberately UNMAPPED — no ARIA emit path consumes it (LEAVE ruling
    # 2026-11-28; ARIA SPCX-USD = SpaceX ~136.7 = binance|SPCXUSDT).
    "xyz:XYZ100": "composite|XYZ100",
    "xyz:JP225": "hyperliquid|xyz:JP225",
    # Commodities / metals (verified live /v1/markets 2026-12-02).
    # Metals (GOLD/COPPER/PLATINUM/PALLADIUM) trade on 5k mfp_crypto (coh 2.8);
    # SILVER remains upstream entry_blocked_symbols in ARIA.
    "xyz:GOLD": "binance|XAUUSDT",
    "xyz:SILVER": "binance|XAGUSDT",
    "xyz:COPPER": "binance|COPPERUSDT",
    "xyz:PLATINUM": "binance|XPTUSDT",
    "xyz:PALLADIUM": "binance|XPDUSDT",
    "xyz:CL": "binance|CLUSDT",
    "xyz:BRENTOIL": "hyperliquid|xyz:BRENTOIL",
    "xyz:NATGAS": "binance|NATGASUSDT",
    # FX (base/USD quote-aligned; JPY-USD stays unmapped pending USDJPY inversion check)
    "xyz:EUR": "veranta|EURUSD",
    "xyz:GBP": "veranta|GBPUSD",
}
_ASSET_ALIASES: dict[str, str] = {
    "xyz:SMSN": "xyz:SAMSUNG",
    "xyz:SKHX": "xyz:SKHYNIX",
}

ASSET_TO_MARKET: dict[str, str] = {
    **{f"xyz:{t}": f"binance|{t}USDT" for t in _STOCK_BINANCE},
    **{f"xyz:{t}": f"hyperliquid|xyz:{t}" for t in _STOCK_HL},
    **{t: f"binance|{t}USDT" for t in _CRYPTO_BINANCE},
    **_SPECIAL,
}
MARKET_TO_ASSET: dict[str, str] = {v: k for k, v in ASSET_TO_MARKET.items()}

# Conservative per-order leverage CEILINGS (we never exceed these); the venue
# per-market max_leverage (catalog 2026-11-28: most markets 2x, some 3x,
# SOL 5, ETH 8, BTC 10) clamps lower at translation time.
LEVERAGE: dict[str, float] = {"stock": 5.0, "crypto": 3.0, "index": 5.0,
                              "commodity": 5.0, "fx": 5.0}
# Dark-catalog fallback = the venue's most common max (64/91 mapped markets).
_DEFAULT_MAX_LEV = 2.0

# propr type -> mfp type.
# Docs 2026-12-01 (trading-with-api): protective TP is type=take_profit
# with reduce_only:true. take_limit is an OPENING conditional (trigger+
# limit) — mapping take_profit_limit→take_limit stripped reduce_only
# (venue rejects RO on take_limit) and let "TP" legs fill as openers
# (CRWV Sell Take Limit on a short; COIN/MSTR System Close class).
# Kill: MyFundedPerpsClient(protective_tp=False) restores take_limit.
_TYPE_MAP = {
    "market": "market",
    "limit": "limit",
    "stop_market": "stop_market",
    "take_profit_limit": "take_profit",  # protective (was take_limit)
    "take_profit": "take_profit",
}
_TYPE_MAP_LEGACY_TP = {
    **_TYPE_MAP,
    "take_profit_limit": "take_limit",  # pre-2026-12-01 bare-leg mapping
}
_TYPE_RMAP = {
    "take_limit": "take_profit_limit",
    "take_profit": "take_profit_limit",  # round-trip protective TP
}

_WRITE_GAP_S = 0.55      # venue rule: orders >=0.5s apart
_QUOTE_STALE_S = 30.0    # mark guard: reference_time older than this -> None


class MfpAPIError(Exception):
    def __init__(self, status_code: int, code: Any, message: str,
                 rule_id: Any = None, raw_body: Any = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.rule_id = rule_id  # venue trading-rules id (2026-11-28 census: was dropped before journal)
        self.raw_body = raw_body  # full 4xx body (PIN-RULE-ID-JOURNAL)
        suffix = f" rule_id={rule_id}" if rule_id else ""
        super().__init__(f"[{status_code}] {code}: {message}{suffix}")


class MfpUnknownState(Exception):
    """5xx/timeout: the order may or may not exist. Reconcile by intent."""


def is_supported_asset(asset: str) -> bool:
    """True iff `asset` resolves to a verified MFP /v1/markets entry."""
    resolved = _ASSET_ALIASES.get(asset, asset)
    return resolved in ASSET_TO_MARKET


def market_id_for(asset: str) -> str:
    resolved = _ASSET_ALIASES.get(asset, asset)
    mid = ASSET_TO_MARKET.get(resolved)
    if not mid:
        raise KeyError(f"no MFP market mapping for {asset!r} — hard refuse")
    return mid


def _asset_class(asset: str) -> str:
    if asset.startswith("xyz:"):
        t = asset.split(":", 1)[1]
        if t in ("QQQ", "SP500", "JP225", "XYZ100"):
            return "index"
        if t in ("GOLD", "SILVER", "COPPER", "PLATINUM", "PALLADIUM",
                 "CL", "BRENTOIL", "NATGAS"):
            return "commodity"
        if t in ("EUR", "GBP", "JPY"):
            return "fx"
        return "stock"
    if asset in ("CL", "NATGAS", "COPPER", "XAG", "XAU", "XPD", "XPT", "DJI"):
        return "commodity" if asset != "DJI" else "index"
    return "crypto"


class MyFundedPerpsClient:
    def __init__(self, api_key: str, base_url: str = BASE_URL, timeout: int = 30,
                 flatten_at_birth: bool = True, protective_tp: bool = True):
        if not api_key:
            raise ValueError("PROP_API_KEY required (MFP fp_live_ key)")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.account_id: str = ""
        # Gate-0 bare-leg law (2026-11-28 wave-3 naked-longs incident): when
        # any post-entry leg rejects, flatten the entry rather than leave a
        # naked position at the venue. False → legacy (raise, entry sticks).
        self.flatten_at_birth = flatten_at_birth
        # Docs-correct protective TP (take_profit+reduce_only). False →
        # legacy take_limit bare legs (exit-allocation / opener class).
        self.protective_tp = bool(protective_tp)
        # Same breaker contract as ProprClient: while this climbs the
        # harness must not add risk.
        self.consecutive_failures = 0
        self._last_write_ts = 0.0
        # market_id -> venue max_leverage, loaded at setup; dark = _DEFAULT_MAX_LEV
        self._max_leverage: dict[str, float] = {}
        # internal asset -> (min_size str, size_decimals), loaded at setup
        # from the same catalog; dark = {} and bracket.SPECS statics rule.
        self._qty_specs: dict[str, tuple[str, int]] = {}
        # Which plane produced the last get_equity() value (F5 auditability).
        self.last_equity_source: str | None = None
        self._session = requests.Session()
        self._session.headers.update({
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        })

    # ── transport ──

    def _pace_write(self) -> None:
        wait = _WRITE_GAP_S - (time.time() - self._last_write_ts)
        if wait > 0:
            time.sleep(wait)
        self._last_write_ts = time.time()

    def _request(self, method: str, path: str, params: dict | None = None,
                 payload: dict | None = None,
                 idempotency_key: str | None = None) -> Any:
        url = f"{self.base_url}{path}"
        headers = {}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if method in ("POST", "PATCH", "PUT", "DELETE"):
            self._pace_write()
        try:
            resp = self._session.request(method, url, params=params,
                                         json=payload, timeout=self.timeout,
                                         headers=headers)
        except requests.RequestException as exc:
            self.consecutive_failures += 1
            raise MfpUnknownState(str(exc)) from exc
        if resp.status_code == 429:
            retry = float(resp.headers.get("Retry-After", "2") or 2)
            time.sleep(min(retry, 30.0))
            resp = self._session.request(method, url, params=params,
                                         json=payload, timeout=self.timeout,
                                         headers=headers)
        if resp.status_code >= 500:
            self.consecutive_failures += 1
            raise MfpUnknownState(f"{resp.status_code} {resp.text[:200]}")
        if resp.status_code in (401, 403):
            self.consecutive_failures += 1
        else:
            self.consecutive_failures = 0
        if resp.status_code >= 400:
            try:
                body = resp.json()
                err = body.get("error") or {}
                code = err.get("code") or body.get("code")
                message = err.get("message") or body.get("message", "unknown_error")
                rule_id = err.get("rule_id") or body.get("rule_id")
            except ValueError:
                body = resp.text[:300]
                code, message, rule_id = None, resp.text[:200] or "unknown_error", None
            raise MfpAPIError(resp.status_code, code, message,
                              rule_id=rule_id, raw_body=body)
        if resp.status_code == 204 or not resp.content:
            return {}
        return resp.json()

    def _get(self, path: str, params: dict | None = None) -> Any:
        return self._request("GET", path, params=params)

    def _post(self, path: str, payload: dict | None = None,
              idempotency_key: str | None = None) -> Any:
        return self._request("POST", path, payload=payload,
                             idempotency_key=idempotency_key)

    # ── discovery / account ──

    def setup(self, account_id: str | None = None) -> str:
        if account_id:
            self.account_id = account_id
        else:
            accounts = self._get("/v1/accounts").get("data", [])
            active = [a for a in accounts if a.get("status") == "active"]
            if not active:
                raise ValueError("no active MFP account on this key")
            self.account_id = active[0]["id"]
        try:
            rows = self._get("/v1/markets").get("data", [])
            self._max_leverage = {
                r["market_id"]: float(r["max_leverage"])
                for r in rows
                if r.get("market_id") and r.get("max_leverage")}
            # F4 (2026-11-29): per-market size truth. Static bracket.SPECS
            # are Propr-derived and UNDERCOVER stops venue-side (ETH venue
            # 3dp vs static 2dp; xyz:XYZ100 venue 4dp vs xyz default 2dp —
            # 0.0564 position rounded to a 0.05 stop left ~11% naked).
            # Venue positions are always multiples of size_step, so
            # rounding at venue decimals is exact coverage, never over
            # (exit-allocation forbids reduce_only > position).
            specs: dict[str, tuple[str, int]] = {}
            for r in rows:
                asset = MARKET_TO_ASSET.get(r.get("market_id", ""))
                if not asset:
                    continue
                if r.get("min_size") is None or r.get("size_decimals") is None:
                    continue
                specs[asset] = (str(r["min_size"]), int(r["size_decimals"]))
            self._qty_specs = specs
        except Exception:
            self._max_leverage = {}  # dark catalog -> _DEFAULT_MAX_LEV
            self._qty_specs = {}     # dark catalog -> bracket.SPECS statics
        return self.account_id

    def qty_specs(self) -> dict[str, tuple[str, int]]:
        """internal asset -> (min_size str, size_decimals) from the venue
        catalog; empty when the catalog was dark at setup."""
        return dict(self._qty_specs)

    def get_account(self) -> dict:
        return self._get(f"/v1/accounts/{self.account_id}").get("data", {})

    def get_equity(self) -> Decimal:
        """Account detail carries a venue-marked risk snapshot (probe
        2026-11-28: risk.equity includes unrealized, marked from book mids) —
        prefer it. F5 (2026-11-29): when risk.equity is absent but
        risk.unrealized_pnl is present, balance + venue-marked uPnL beats
        re-summing per-position uPnL (stale/dark marks on weekends skewed
        the heartbeat ~$40 vs the firm dashboard). last_equity_source
        records which plane produced the number."""
        acct = self.get_account()
        risk = acct.get("risk") or {}
        if risk.get("equity") is not None:
            self.last_equity_source = "risk.equity"
            return Decimal(str(risk["equity"]))
        equity = Decimal(str(acct.get("balance", "0")))
        if risk.get("unrealized_pnl") is not None:
            self.last_equity_source = "balance+risk_unrealized"
            return equity + Decimal(str(risk["unrealized_pnl"]))
        self.last_equity_source = "balance+positions_unrealized"
        try:
            for pos in self._get("/v1/positions", params={
                    "account_id": self.account_id}).get("data", []):
                upnl = pos.get("unrealized_pnl")
                if upnl is not None:
                    equity += Decimal(str(upnl))
        except Exception:
            self.last_equity_source = "balance_only"
        return equity

    # ── normalization ──

    @staticmethod
    def _asset_of(row: dict) -> str:
        return MARKET_TO_ASSET.get(row.get("market_id", ""), row.get("coin", ""))

    @classmethod
    def _norm_order(cls, o: dict) -> dict:
        status = str(o.get("status", ""))
        if status in ("working", "resting"):
            status = "open"
        elif status in ("armed", "pending_trigger"):
            status = "pending"
        return {
            "orderId": o.get("id"),
            "intentId": o.get("client_order_id"),
            "asset": cls._asset_of(o),
            "base": cls._asset_of(o),
            "type": _TYPE_RMAP.get(str(o.get("type", "")), o.get("type")),
            "side": o.get("side"),
            "status": status,
            "quantity": str(o.get("size", "0")),
            "price": o.get("limit_price"),
            "triggerPrice": o.get("trigger_price"),
            "positionId": o.get("target_position_id"),
            "reduceOnly": bool(o.get("reduce_only")),
            "raw": o,
        }

    @classmethod
    def _norm_position(cls, p: dict) -> dict:
        return {
            "positionId": p.get("id"),
            "id": p.get("id"),
            "asset": cls._asset_of(p),
            "base": cls._asset_of(p),
            "positionSide": p.get("side"),
            "quantity": str(abs(float(p.get("size", 0) or 0))),
            "entryPrice": p.get("entry_price"),
            "unrealizedPnl": p.get("unrealized_pnl", "0"),
            "realizedPnl": p.get("realized_pnl", "0"),
            "raw": p,
        }

    # ── orders ──

    def get_orders(self, status: str | None = None, base: str | None = None,
                   limit: int = 100) -> list[dict]:
        params: dict[str, Any] = {"account_id": self.account_id,
                                  "limit": min(limit, 100)}
        if status == "open" or status == "working":
            params["status"] = "working"
        rows = self._get("/v1/orders", params=params).get("data", [])
        out = [self._norm_order(o) for o in rows]
        if base:
            out = [o for o in out if o["base"] == base]
        return out

    def get_open_orders(self, base: str | None = None) -> list[dict]:
        orders = self.get_orders(status="working", base=base, limit=100)
        return [o for o in orders if o.get("status") in ("open", "pending")]

    def _translate_leg(self, o: dict) -> dict:
        asset = o.get("asset") or o.get("base")
        mid = market_id_for(asset)
        type_map = _TYPE_MAP if self.protective_tp else _TYPE_MAP_LEGACY_TP
        ptype = type_map.get(str(o.get("type")))
        if not ptype:
            raise MfpAPIError(400, "untranslatable_type",
                              f"no MFP mapping for order type {o.get('type')!r}")
        body: dict[str, Any] = {
            "account_id": self.account_id,
            "market_id": mid,
            "side": o["side"],
            "size": float(o["quantity"]),
            "leverage": min(LEVERAGE[_asset_class(asset)],
                            self._max_leverage.get(mid, _DEFAULT_MAX_LEV)),
            "margin_mode": ("isolated" if asset.startswith("xyz:")
                            else "cross"),
        }
        # Venue schema quirks (live-probed 2026-11-28 + docs 2026-12-01):
        # target_position_id REJECTED on stop_market; reduce_only REJECTED
        # on take_limit (opening conditional). stop_market + take_profit
        # ACCEPT reduce_only — required for protective exits.
        if ptype in ("stop_market", "take_profit"):
            # take_profit docs: reduce_only:true required. Prefer the
            # bracket flag; default True for protective_tp path.
            if ptype == "take_profit":
                body["reduce_only"] = True if self.protective_tp \
                    else bool(o.get("reduceOnly"))
            else:
                body["reduce_only"] = bool(o.get("reduceOnly"))
        if o.get("intentId"):
            body["client_order_id"] = o["intentId"]
        body["type"] = ptype
        if ptype == "limit":
            body["limit_price"] = float(o["price"])
            body["time_in_force"] = "gtd"
            # Venue probe 2026-11-28: gtd_expires_at is epoch MS — seconds
            # are 422 invalid_time_in_force (killed every maker entry).
            body["gtd_expires_at"] = (int(time.time()) + 7 * 86400) * 1000
        if ptype in ("stop_market", "take_limit", "take_profit"):
            body["trigger_price"] = float(o.get("triggerPrice") or
                                          o.get("price"))
            if ptype == "take_limit":
                body["limit_price"] = float(o.get("price") or
                                            o.get("triggerPrice"))
        if ptype == "market":
            # MFP requires expected_price on market orders (probe 2026-11-28).
            # Bracket market entries carry no price (bracket.py) — resolve
            # from a fresh quote; dark/stale book = clean refusal, no send.
            px = o.get("price")
            if not px:
                px = self.mark(asset)
                if px is None:
                    raise MfpAPIError(400, "no_fresh_mark",
                                      f"market entry for {asset} refused — "
                                      "quote stale/unfillable")
            body["expected_price"] = float(px)
        return body

    def replace_exit_orders(
            self, position_id: str, *, expected_position_size: float,
            expected_orders: list[dict], operations: list[dict]) -> dict:
        """Atomic TP/SL batch — PUT /v1/positions/{id}/exit-orders.

        Docs 2026-12-01: stale-snapshot-guarded place/modify/cancel for
        position exits. Preferred over cancel+re-place for SL resize
        (avoids exit-allocation + naked window)."""
        payload = {
            "expected_position_size": float(expected_position_size),
            "expected_orders": list(expected_orders),
            "operations": list(operations),
        }
        return self._request(
            "PUT", f"/v1/positions/{position_id}/exit-orders",
            payload=payload,
            idempotency_key=f"exit_{position_id}_{int(time.time() * 1000)}")

    def place_orders(self, body: dict) -> list[dict]:
        """Translate a propr-shaped batch. Entry legs (reduceOnly False) go
        first so protection legs land against an open position.

        Flatten-at-birth (Gate-0 bare-leg law, 2026-11-28): the venue
        executes orders sequentially, so a leg rejection AFTER the entry
        filled (e.g. 422 max-resting-orders) used to leave a naked position.
        When flatten_at_birth and the batch had an entry, best-effort cancel
        the bracket's survivors and close the position, then re-raise the
        original error. Abort errors are swallowed — the original rejection
        is the actionable signal."""
        orders = body.get("orders", [])
        placed: list[dict] = []
        entries = [o for o in orders if not o.get("reduceOnly")]
        legs = [o for o in orders if o.get("reduceOnly")]
        try:
            for o in entries + legs:
                req = self._translate_leg(o)
                resp = self._post("/v1/orders", payload=req,
                                  idempotency_key=o.get("intentId"))
                placed.append(self._norm_order(resp.get("data", {})))
        except Exception as exc:
            if self.flatten_at_birth and entries and placed:
                asset = str(entries[0].get("asset") or "")
                try:
                    self.cancel_all_open(base=asset or None)
                    if asset:
                        self.close_position(asset)
                    # Fee-bleed honesty (2026-11-28 autopsy): the abort DID
                    # round-trip the entry at the venue — the caller must
                    # treat this reject as a capital event, not a free skip.
                    exc.flattened = True  # type: ignore[attr-defined]
                    exc.flatten_asset = asset  # type: ignore[attr-defined]
                except Exception:
                    pass
            raise
        return placed

    def cancel_order(self, order_id: str) -> dict | None:
        try:
            return self._request("DELETE", f"/v1/orders/{order_id}")
        except MfpAPIError as exc:
            if exc.status_code in (400, 404):
                return None
            raise

    def cancel_all_open(self, base: str | None = None) -> int:
        n = 0
        for order in self.get_open_orders(base=base):
            self.cancel_order(order["orderId"])
            n += 1
        return n

    def find_by_intent(self, intent_id: str) -> dict | None:
        for order in self.get_orders(limit=100):
            if order.get("intentId") == intent_id:
                return order
        return None

    # ── positions / trades ──

    def get_positions(self, status: str | None = "open",
                      base: str | None = None) -> list[dict]:
        params: dict[str, Any] = {"account_id": self.account_id}
        rows = self._get("/v1/positions", params=params).get("data", [])
        if status == "open":
            rows = [p for p in rows if p.get("status") == "open"]
        out = [self._norm_position(p) for p in rows]
        out = [p for p in out if Decimal(str(p.get("quantity", "0"))) > 0]
        if base:
            out = [p for p in out if p["base"] == base]
        return out

    def recent_closed_realized(self, asset: str, since_ts: float) -> float | None:
        """Net realized (realized_pnl − fees) of the newest close for asset
        at/after since_ts, else None. Fee-bleed honesty (2026-11-28 autopsy):
        a flattened-at-birth abort round-trips the entry at the venue — the
        day budget must book the scratch, not show realized=0 while equity
        stairsteps. Closed rows carry `fees` separately from `realized_pnl`.
        """
        rows = self._get("/v1/positions", params={
            "account_id": self.account_id, "status": "closed",
            "limit": 20}).get("data", [])
        best = None
        for p in rows:
            if p.get("status") != "closed":
                continue
            if self._asset_of(p) != asset:
                continue
            closed_at = float(p.get("closed_at") or 0)
            if closed_at > 1e12:  # epoch ms
                closed_at /= 1000.0
            if closed_at < since_ts:
                continue
            if best is None or closed_at > best[0]:
                best = (closed_at, p)
        if best is None:
            return None
        p = best[1]
        try:
            pnl = float(p.get("realized_pnl") or 0.0)
            fees = float(p.get("fees") or 0.0)
        except (TypeError, ValueError):
            return None
        return pnl - fees

    def _close(self, asset: str, quantity: Decimal | None) -> list[dict]:
        positions = self.get_positions(status="open", base=asset)
        if not positions:
            return []
        pos = positions[0]
        # ClosePositionRequest has additionalProperties:false and NO
        # account_id (position id implies it — probe 2026-11-28 400).
        # expected_price is REQUIRED for market closes (same probe): fresh
        # quote mid preferred, position-row mark fallback — a dark quote must
        # never block a close (exit path fail-open by doctrine).
        payload: dict[str, Any] = {}
        px = self.mark(asset)
        if px is None:
            raw = pos.get("raw") or {}
            px = raw.get("mark_price") or raw.get("entry_price")
        if px is not None:
            payload["expected_price"] = float(px)
        if quantity is not None:
            qty = min(Decimal(str(quantity)),
                      Decimal(str(pos["quantity"])))
            if qty <= 0:
                return []
            payload["size"] = float(qty)
        # Idempotency-Key required on ALL writes incl. close (probe 2026-11-28);
        # one key per call so the 429-retry inside _request stays idempotent.
        idem = f"close_{pos['positionId']}_{int(time.time() * 1000)}"
        self._post(f"/v1/positions/{pos['positionId']}/close", payload=payload,
                   idempotency_key=idem)
        return [pos]

    def close_position(self, asset: str) -> list[dict]:
        return self._close(asset, None)

    def reduce_position(self, asset: str, quantity) -> list[dict]:
        """Sized partial close — campaign hard-flats and R-rung partials."""
        return self._close(asset, Decimal(str(quantity)))

    def get_trades(self, base: str | None = None, limit: int = 100) -> list[dict]:
        """Closing-leg rows synthesized from closed positions (MFP fills carry
        no realizedPnl; the venue says use closed positions for per-trade PnL).
        Shape pinned to what loss_stats.close_pnl_* parses."""
        params: dict[str, Any] = {"account_id": self.account_id,
                                  "status": "closed",  # default is open-only
                                  "limit": min(limit, 100)}
        rows = self._get("/v1/positions", params=params).get("data", [])
        trades: list[dict] = []
        for p in rows:
            if p.get("status") != "closed":
                continue
            asset = self._asset_of(p)
            if base and asset != base:
                continue
            closed_at = p.get("closed_at") or 0
            try:
                ts = float(closed_at)
                if ts > 1e12:  # epoch ms
                    ts /= 1000.0
                iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))
            except (TypeError, ValueError, OverflowError, OSError):
                iso = ""
            trades.append({
                "type": "close",
                "orderId": p.get("id"),
                "asset": asset,
                "base": asset,
                "price": p.get("exit_price"),
                "realizedPnl": str(p.get("realized_pnl", "0")),
                "fee": str(p.get("fees", "0")),
                "executedAt": iso,
            })
        return trades[-limit:]

    # ── marks ──

    def quote(self, asset: str) -> dict:
        return self._get(
            f"/v1/markets/{market_id_for(asset)}/quote").get("data", {})

    def mark(self, asset: str) -> float | None:
        """mark_fn for the executor/brains: fresh quote mid or None (fail
        closed — gates abstain on stale/empty books)."""
        try:
            q = self.quote(asset)
        except Exception:
            return None
        mid = q.get("mid") or q.get("reference_price")
        ref_ts = q.get("reference_time") or q.get("time") or 0
        try:
            ts = float(ref_ts)
            if ts > 1e12:  # venue sends epoch ms (probe 2026-11-28)
                ts /= 1000.0
            if mid is None or (time.time() - ts) > _QUOTE_STALE_S:
                return None
            return float(mid)
        except (TypeError, ValueError):
            return None

    # ── leverage (per-order on MFP — provisioning is a no-op) ──

    def leverage_limits(self) -> dict:
        return {}

    def set_leverage(self, asset: str, leverage: int,
                     margin_mode: str | None = None) -> dict:
        return {"asset": asset, "leverage": leverage, "mfp": "per-order"}
