"""SoSoValue data-plane expansion (data department, 2026-12-18, W9).

Second SoSoValue module, deliberately separate from data/sosovalue_feed.py
(the live-critical ETF tide plane — never grow its blast radius). Serves the
A2-A7 plane table with ONE budget ledger shared across planes. Base URLs
verified live on the demo plan 2026-12-18:

  _BASE    = https://openapi.sosovalue.com/openapi/v1   (v1 envelope {code,data})
  _BASE_V3 = https://openapi.sosovalue.com/openapi/v3   (v3 equities plane)

Plane inventory (A1 DROPPED on probe evidence — see below):
  A2 news shock       /news/hot                       -> logs/news_shock.json
  A3 SSI trend        ZERO CALLS (live WS buffers)    -> logs/ssi_trend.json
  A4 macro trio       /macro/rates + /macro/fomc-probabilities
                      + /analyses/stablecoin_total_market_cap
                                                        -> logs/macro_rates.json
  A5 BTC treasuries   /btc-treasuries (DIRECTORY ONLY — no holdings on this
                      plan; the TAC consumer abstains fail-open)
                                                        -> logs/btc_treasuries.json
  A6 market overview  /market/overview (hourly)       -> logs/market_overview.json
  A7 v3 equity regime /market/sectors + /market/breadth (v3)
                                                        -> logs/equity_regime.json

A1 probe verdict (2026-12-18, live): /currencies/{id}/token-economics returns
token_allocation + an unlock_timeline whose entries carry NO timestamps
(TIA 1016 identical undated rows; SUI/ENA timestamp:null; token_unlock null
on all four probed). No dated unlock events exist on this plan — the A1
unlock-dilution gate consumes the EXISTING DeFiLlama plane
(logs/unlock_schedule.json, dated unlock_ts + pct_supply) instead. One
register, one reader; no duplicate plane built on a dead field.

Budget doctrine: 10k calls/month (~333/day); this module spends ~39/day
(news 4 + macro 6 + treasuries 1 + overview 24 + equity 4). The ledger
(logs/sosovalue_budget.json, atomic, UTC-day rollover, dir+file fsync per
the Gideon F09 durability standard) hard-caps at sosovalue_budget_cap
(default 200/day): a due plane that cannot spend is skipped in priority
order (A7 register-only first-skipped) and logged sosovalue_budget_capped
once per plane per day. Over-cap is a skip, never an exception.

Kill switch: SOSOVALUE_PLANES_ENABLED=0/false — fetch_due returns
immediately, zero calls, zero writes (bit-for-bit pre-module).

Consumers are all fail-open dark (missing/stale register = abstain), so a
dead plane never blocks a trade path. Storage doctrine: atomic tmp+replace
with fsync before replace + directory fsync after; one-bad-line history
files where kept.
"""
from __future__ import annotations

import json
import os
import re
import time

import httpx
import structlog

from intelligence.ema_regime import ema_slope_trend

logger = structlog.get_logger(__name__)

_BASE = "https://openapi.sosovalue.com/openapi/v1"
_BASE_V3 = "https://openapi.sosovalue.com/openapi/v3"

_BUDGET_CAP_DEFAULT = 200

# Cadences (seconds between fetches per plane).
_NEWS_INTERVAL_S = 21600          # 4/day
_MACRO_INTERVAL_S = 43200         # 2/day
_TREASURIES_INTERVAL_S = 86400    # 1/day
_OVERVIEW_INTERVAL_S = 3600       # 24/day
_EQUITY_INTERVAL_S = 43200        # 2/day

_NEWS_LIMIT = 30
_NEWS_STALE_AFTER_S = 21600

# Fetch priority when the budget ledger binds: earlier = served first.
_PRIORITY = ("a2_news", "a6_overview", "a4_macro", "a5_treasuries", "a7_equity")

# Word-boundary aliases for headline -> universe symbol extraction.
# Deterministic, headline-only, first sorted-match wins; null when none.
_TICKER_ALIASES = {
    "BTC": ("BITCOIN",),
    "ETH": ("ETHEREUM",),
    "SOL": ("SOLANA",),
    "XRP": ("RIPPLE",),
    "DOGE": ("DOGECOIN",),
    "1000PEPE": ("PEPE",),
    "1000BONK": ("BONK",),
}

_POS_WORDS = (
    "surge", "soars", "rally", "rallies", "record high", "approval",
    "approves", "approved", "launch", "partnership", "adopts", "adoption",
    "inflow", "inflows", "bullish", "upgrade", "all-time high", "ath",
)
_NEG_WORDS = (
    "plunge", "plunges", "crash", "hack", "hacked", "exploit", "lawsuit",
    "sues", "sued", "ban", "bans", "banned", "outflow", "outflows",
    "bearish", "downgrade", "fraud", "arrest", "bankruptcy", "liquidation",
)


def _enabled() -> bool:
    return os.environ.get("SOSOVALUE_PLANES_ENABLED", "true").strip().lower() not in (
        "0", "false", "off")


def _persist_atomic(path: str, payload) -> None:
    """Atomic tmp+replace with fsync before replace and directory fsync
    after (Gideon F09 durability standard for register writes)."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(payload, f, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        dfd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


class SoSoValueBudgetLedger:
    """Shared daily call budget across all planes (atomic, UTC-day rollover).

    Shape: {"day": "2026-12-19", "used": N, "by_plane": {"a2_news": k, ...}}
    try_spend() persists on every successful spend — a crash mid-cycle never
    under-counts the API bill. Cap <= 0 disables capping (ledger still kept).
    """

    def __init__(self, path: str, cap: int = _BUDGET_CAP_DEFAULT,
                 time_fn=time.time):
        self._path = path
        self._cap = int(cap)
        self._time = time_fn
        self._day = ""
        self._used = 0
        self._by_plane: dict = {}
        self._load()

    def _today(self) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime(self._time()))

    def _load(self) -> None:
        self._day = self._today()
        try:
            with open(self._path) as f:
                d = json.load(f)
            if isinstance(d, dict) and d.get("day") == self._day:
                self._used = int(d.get("used") or 0)
                bp = d.get("by_plane")
                if isinstance(bp, dict):
                    self._by_plane = {str(k): int(v) for k, v in bp.items()}
        except Exception:
            self._used = 0
            self._by_plane = {}

    def _persist(self) -> None:
        try:
            _persist_atomic(self._path, {
                "day": self._day, "used": self._used,
                "by_plane": dict(self._by_plane)})
        except Exception as e:
            logger.warning("sosovalue_budget_persist_failed", error=str(e)[:120])

    @property
    def used(self) -> int:
        return self._used

    def try_spend(self, plane: str, n: int = 1) -> bool:
        """True + persisted when the spend fits; False when the cap binds."""
        today = self._today()
        if today != self._day:
            self._day, self._used, self._by_plane = today, 0, {}
        if self._cap > 0 and self._used + n > self._cap:
            return False
        self._used += n
        self._by_plane[plane] = self._by_plane.get(plane, 0) + n
        self._persist()
        return True


def _unwrap(resp: dict):
    """v1/v3 envelope: {"code":0, "data":...} -> data, else None."""
    if not isinstance(resp, dict):
        return None
    if resp.get("code") != 0:
        return None
    return resp.get("data")


def extract_symbol(headline: str, universe: set):
    """First sorted universe ticker matching the headline (word boundary),
    else None. Deterministic; aliases resolved; headline-only."""
    if not headline:
        return None
    tickers = set()
    for sym in universe or set():
        t = str(sym).upper().replace("-USD", "").strip()
        if t:
            tickers.add(t)
    for ticker in sorted(tickers):
        terms = (ticker,) + _TICKER_ALIASES.get(ticker, ())
        for term in terms:
            if re.search(r"\b" + re.escape(term) + r"\b", headline, re.IGNORECASE):
                return ticker + "-USD"
    return None


def sentiment_hint(headline: str) -> str:
    """Tiny deterministic lexicon: "pos"/"neg"/"neu" — the contract
    intelligence/news_mapper.py consumes (feed labels are weaker evidence
    than its own keyword audit; used at HALF strength only when the audit
    is inconclusive). Headline-only; negative wins ties (fail-cautious —
    a shock register exists to warn)."""
    if not headline:
        return "neu"
    h = headline.lower()
    pos = any(w in h for w in _POS_WORDS)
    neg = any(w in h for w in _NEG_WORDS)
    if neg:
        return "neg"
    return "pos" if pos else "neu"


def news_items(raw_list, universe: set):
    """Pure reducer: raw /news/hot rows -> schema items.

    Contract (consumed by intelligence/news_mapper.py):
      {"symbol": "BTC-USD"|None, "headline": str, "source": str,
       "published_ts": int epoch s (0 when unparseable), "url": str,
       "sentiment_hint": "pos"|"neg"|"neu", "id": stable feed id}
    Sorted by (published_ts, headline) — stable output ordering."""
    items = []
    for it in raw_list or []:
        if not isinstance(it, dict):
            continue
        try:
            ts = int(float(str(it.get("release_time") or "0")))
            if ts > 10_000_000_000:      # ms -> s
                ts //= 1000
        except (TypeError, ValueError):
            ts = 0
        headline = str(it.get("title") or "")[:300]
        link = it.get("source_link")
        if isinstance(link, dict):
            url = str(link.get("url") or link.get("link") or "")
            source = str(link.get("source") or link.get("name") or "")
        else:
            url = str(link or "")
            source = str(it.get("source") or "")
        items.append({
            "symbol": extract_symbol(headline, universe),
            "headline": headline,
            "source": source[:80],
            "published_ts": ts,
            "url": url[:400],
            "sentiment_hint": sentiment_hint(headline),
            "id": str(it.get("id")) if it.get("id") is not None else None,
        })
    items.sort(key=lambda x: (x["published_ts"], x["headline"]))
    return items


def stablecoin_deltas(rows):
    """Pure: /analyses/stablecoin_total_market_cap series (oldest->newest or
    either order — sorted here) -> {latest, delta_1d, delta_7d, delta_30d}
    on mcap against the row closest to each lookback. None-safe."""
    pts = []
    for r in rows or []:
        try:
            ts = int(float(r.get("timestamp")))
            if ts > 10_000_000_000:      # ms -> s (live shape: ms strings)
                ts //= 1000
            mc = float(r.get("mcap"))
        except (TypeError, ValueError, AttributeError):
            continue
        pts.append((ts, mc, r))
    pts.sort(key=lambda t: t[0])
    if not pts:
        return None
    latest_ts, latest_mc, latest_row = pts[-1]

    def _delta(days: float):
        target = latest_ts - days * 86400.0
        best = min(pts, key=lambda t: abs(t[0] - target))
        if abs(best[0] - target) > 2.0 * 86400.0:
            return None
        return round(latest_mc - best[1], 2)

    keep = ("timestamp", "mcap", "usdt", "usdc", "usde", "usds", "dai")
    latest = {k: latest_row.get(k) for k in keep if k in latest_row}
    return {"latest": latest,
            "delta_1d": _delta(1), "delta_7d": _delta(7), "delta_30d": _delta(30)}


def ssi_trend_register(ssi_closes: dict, now_ts: float) -> dict:
    """A3 — ZERO API CALLS. Derive each streamed SSI index's trend from its
    live 1m closes (injected) via the shared EMA-slope brain. Register keeps
    the seat-transport contract for the harness (A8) without spending a
    single call. "none" = no directional opinion (abstain)."""
    out = {}
    for sym, closes in sorted((ssi_closes or {}).items()):
        try:
            direction, sep = ema_slope_trend(list(closes or []))
        except Exception:
            direction, sep = "none", 0.0
        out[sym] = {"direction": direction, "separation": sep,
                    "closes_used": len(closes or [])}
    return {"generated_ts": int(now_ts), "ssi": out}


def read_ssi_trend(path: str, now_ts: float,
                   max_age_s: float = 300.0) -> Optional[dict]:
    """A3 consumer read — {index: "long"|"short"|"none"} or None.

    Fail-open abstain on missing/malformed/stale register (the compass
    never hard-gates: a dark SSI plane reads as no plane). One-bad-line
    doctrine: any parse failure returns None, never raises."""
    try:
        if max_age_s is not None and max_age_s > 0:
            st = os.stat(path)
            if (now_ts - st.st_mtime) > max_age_s:
                return None
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, ValueError, TypeError):
        return None
    try:
        generated = int(payload.get("generated_ts", 0))
    except (TypeError, ValueError, AttributeError):
        return None
    if generated <= 0:
        return None
    if max_age_s is not None and max_age_s > 0:
        if (now_ts - generated) > max_age_s * 2:
            # Belt-and-braces: mtime lies (rsync preserve), the stamp
            # inside the payload is the register's own clock.
            return None
    out = {}
    for sym, row in (payload.get("ssi") or {}).items():
        direction = (row or {}).get("direction")
        if direction in ("long", "short", "none"):
            out[sym] = direction
    return out or None


class SoSoValuePlanes:
    """Supervised multi-plane fetcher. fetch_due() is the only I/O entry —
    the main loop calls it each cycle; per-plane cadence + budget gate
    inside. One bad endpoint skips one plane; last-good registers persist."""

    def __init__(self, api_key: str, budget: SoSoValueBudgetLedger,
                 log_dir: str = "logs", time_fn=time.time, http_get=None):
        self._key = api_key
        self._budget = budget
        self._log_dir = log_dir
        self._time = time_fn
        self._http_get = http_get or self._default_http_get
        self._last: dict = {}          # plane -> last fetch ts
        self._capped_logged: set = set()   # (plane, day) logged once
        self._seed_due_from_mtimes()

    def _path(self, name: str) -> str:
        return os.path.join(self._log_dir, name)

    def _seed_due_from_mtimes(self) -> None:
        """Survive restarts without re-spending: due clock starts at each
        register's mtime when present."""
        for plane, name in (("a2_news", "news_shock.json"),
                            ("a4_macro", "macro_rates.json"),
                            ("a5_treasuries", "btc_treasuries.json"),
                            ("a6_overview", "market_overview.json"),
                            ("a7_equity", "equity_regime.json")):
            try:
                self._last[plane] = os.path.getmtime(self._path(name))
            except OSError:
                pass

    async def _default_http_get(self, url: str, params: dict = None) -> dict:
        async with httpx.AsyncClient(timeout=15.0) as http:
            r = await http.get(url, params=params or {},
                               headers={"x-soso-api-key": self._key})
            if r.status_code != 200:
                return {"code": r.status_code}
            try:
                return r.json()
            except Exception:
                return {"code": -1}

    def _due(self, plane: str, interval_s: float) -> bool:
        return (self._time() - float(self._last.get(plane, 0.0))) >= interval_s

    def _log_capped_once(self, plane: str) -> None:
        key = (plane, time.strftime("%Y-%m-%d", time.gmtime(self._time())))
        if key not in self._capped_logged:
            self._capped_logged.add(key)
            logger.warning("sosovalue_budget_capped", plane=plane,
                           budget_used=self._budget.used)

    async def _fetch(self, plane: str, url: str, params: dict = None):
        """Budget-gated GET with envelope unwrap. None = skipped/failed."""
        if not self._budget.try_spend(plane):
            self._log_capped_once(plane)
            return None
        try:
            data = _unwrap(await self._http_get(url, params))
        except Exception as e:
            logger.warning("sosovalue_plane_fetch_failed", plane=plane,
                           error=str(e)[:120])
            return None
        if data is None:
            logger.warning("sosovalue_plane_fetch_failed", plane=plane,
                           error="envelope")
        return data

    async def fetch_due(self, universe: set) -> dict:
        """Run due planes in priority order. Returns {plane: n_written} for
        the loop's sosovalue_planes_written telemetry (empty when idle)."""
        if not _enabled() or not self._key:
            return {}
        written: dict = {}
        for plane in _PRIORITY:
            try:
                n = await self._run_plane(plane, universe)
            except Exception as e:
                logger.warning("sosovalue_plane_error", plane=plane,
                               error=str(e)[:120])
                continue
            if n:
                written[plane] = n
        return written

    async def _run_plane(self, plane: str, universe: set) -> int:
        if plane == "a2_news":
            return await self._news_due(universe)
        if plane == "a6_overview":
            return await self._overview_due()
        if plane == "a4_macro":
            return await self._macro_due()
        if plane == "a5_treasuries":
            return await self._treasuries_due()
        if plane == "a7_equity":
            return await self._equity_due()
        return 0

    # ── A2 news shock ───────────────────────────────────────────────────
    async def _news_due(self, universe: set) -> int:
        if not self._due("a2_news", _NEWS_INTERVAL_S):
            return 0
        data = await self._fetch("a2_news", f"{_BASE}/news/hot",
                                 {"limit": _NEWS_LIMIT})
        self._last["a2_news"] = self._time()
        if data is None:
            return 0
        raw = data.get("list") if isinstance(data, dict) else None
        items = news_items(raw, universe)
        payload = {"generated_ts": int(self._time()),
                   "stale_after_s": _NEWS_STALE_AFTER_S,
                   "items": items}
        _persist_atomic(self._path("news_shock.json"), payload)
        return len(items)

    # ── A4 macro trio ───────────────────────────────────────────────────
    async def _macro_due(self) -> int:
        if not self._due("a4_macro", _MACRO_INTERVAL_S):
            return 0
        rates = await self._fetch("a4_macro", f"{_BASE}/macro/rates")
        fomc = await self._fetch("a4_macro", f"{_BASE}/macro/fomc-probabilities")
        sc = await self._fetch("a4_macro",
                               f"{_BASE}/analyses/stablecoin_total_market_cap")
        self._last["a4_macro"] = self._time()
        if rates is None and fomc is None and sc is None:
            return 0
        payload = {"generated_ts": int(self._time()),
                   "rates": rates if isinstance(rates, list) else [],
                   "fomc_probabilities": fomc if isinstance(fomc, dict) else {},
                   "stablecoin": stablecoin_deltas(sc)}
        _persist_atomic(self._path("macro_rates.json"), payload)
        return 3

    # ── A5 BTC treasuries directory ─────────────────────────────────────
    async def _treasuries_due(self) -> int:
        if not self._due("a5_treasuries", _TREASURIES_INTERVAL_S):
            return 0
        data = await self._fetch("a5_treasuries", f"{_BASE}/btc-treasuries")
        self._last["a5_treasuries"] = self._time()
        if not isinstance(data, list):
            return 0
        rows = [r for r in data if isinstance(r, dict)]
        payload = {"generated_ts": int(self._time()),
                   "holdings_available": False,
                   "directory": rows}
        _persist_atomic(self._path("btc_treasuries.json"), payload)
        return len(rows)

    # ── A6 market overview ──────────────────────────────────────────────
    async def _overview_due(self) -> int:
        if not self._due("a6_overview", _OVERVIEW_INTERVAL_S):
            return 0
        data = await self._fetch("a6_overview", f"{_BASE}/market/overview")
        self._last["a6_overview"] = self._time()
        if not isinstance(data, dict):
            return 0
        payload = {"generated_ts": int(self._time()), **data}
        _persist_atomic(self._path("market_overview.json"), payload)
        return 1

    # ── A7 v3 equity regime (sectors + breadth; register-only) ──────────
    async def _equity_due(self) -> int:
        if not self._due("a7_equity", _EQUITY_INTERVAL_S):
            return 0
        sectors = await self._fetch("a7_equity", f"{_BASE_V3}/market/sectors")
        breadth = await self._fetch("a7_equity", f"{_BASE_V3}/market/breadth")
        self._last["a7_equity"] = self._time()
        if sectors is None and breadth is None:
            return 0
        sectors_rows = []
        if isinstance(sectors, list):
            sectors_rows = sectors
        elif isinstance(sectors, dict):
            # verified live shape 2026-12-19: {"count":N, "sectors":[...]}
            rows = sectors.get("sectors") or sectors.get("list")
            if isinstance(rows, list):
                sectors_rows = rows
        payload = {"generated_ts": int(self._time()),
                   "sectors": sectors_rows,
                   "breadth": breadth if isinstance(breadth, dict) else {}}
        _persist_atomic(self._path("equity_regime.json"), payload)
        return 2

    # ── A3 SSI trend (zero calls; live WS buffers injected) ─────────────
    def write_ssi_trend(self, ssi_closes: dict) -> int:
        """Derive + persist the SSI trend register from live buffer closes.
        Called every loop cycle by the splice — no budget spend."""
        if not _enabled():
            return 0
        payload = ssi_trend_register(ssi_closes, self._time())
        try:
            _persist_atomic(self._path("ssi_trend.json"), payload)
        except Exception as e:
            logger.warning("sosovalue_plane_error", plane="a3_ssi",
                           error=str(e)[:120])
            return 0
        return len(payload["ssi"])
