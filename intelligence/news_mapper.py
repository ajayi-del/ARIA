"""intelligence/news_mapper.py — deterministic news-narrative mapper.

S4 intelligence (docs/DEPARTMENT_TEMPLATE.md): the SoSoValue news plane
(data/sosovalue_planes.py, Lane A cron) atomically writes
``logs/news_shock.json`` ~4x/day. This module is the REDUCER over that
register: per-symbol ``news_state`` verdicts for the narrative_compass
``news_state`` slot (weak lean, weight 0.6 — the SSI-class slot) plus
catalyst-register row dicts for the opportunity plane.

Deterministic only: no LLM, no network. The verdict logic is a zero-I/O
pure brain (register injected per call); NewsShockStore is the mtime-
cached fail-open reader, same doctrine as CalibrationStore.

────────────────────────────────────────────────────────────────────────────
SCHEMA — logs/news_shock.json (writer contract, v1)
────────────────────────────────────────────────────────────────────────────
Top level:
  generated_ts   : epoch seconds (float/int) — when the writer published
                   this snapshot. Drives the store's freshness verdict.
  stale_after_s  : seconds (default 21600 = 6h). Register older than
                   generated_ts + stale_after_s is STALE -> every symbol
                   verdict is "dark". A writer polling 4x/day (every 6h)
                   leaves zero coverage gap when its own poll cadence is
                   the stale bound.
  items          : list of news items (see below). Empty list is a valid
                   FRESH register (the feed answered; nothing happened).

Item:
  symbol         : primary symbol tag, ARIA base form ("BTC", "ETH",
                   "SOL", ...). May be null when "symbols" carries the
                   multi-tag form. "-USD" suffix tolerated (normalized).
  symbols        : optional list of symbol tags for multi-asset items
                   ("BTC and ETH rally..."). Union of symbol + symbols is
                   the item's coverage. When BOTH are absent, the mapper
                   falls back to alias extraction from the headline
                   (documented below) — never an error.
  headline       : string. The only text the taxonomy scans (plus
                   optional "summary" when present — documented extension).
  source         : publisher string ("CoinDesk", ...) — evidence field.
  published_ts   : epoch seconds of the story. Drives recency decay.
  url            : string, evidence only.
  sentiment_hint : "pos" | "neg" | "neu" | null — the FEED's own
                   classifier. Used ONLY when the keyword audit is
                   inconclusive, at HALF strength (feed labels are weaker
                   evidence than our own auditable keyword sets).
  id             : optional stable writer id — catalyst dedup anchor.

One-bad-line doctrine: a malformed item is skipped (counted in the
verdict's "items_bad" evidence), never an exception.

────────────────────────────────────────────────────────────────────────────
VERDICT CONTRACT (feeds narrative_compass news_state slot)
────────────────────────────────────────────────────────────────────────────
  news_state ∈ {"supportive_long", "supportive_short", "shock_risk",
                "neutral", "dark"}
  lean       ∈ {"long", "short", None} — the direct compass feed:
               supportive_long -> "long", supportive_short -> "short",
               everything else -> None (shock is risk-off, NOT a lean).
  shock_flag : True on shock_risk (hack/exploit/SEC/ETF-decision class —
               severity outranks any lean the same items carry).
  lean_weight: capped at NEWS_LEAN_WEIGHT (0.6) — the compass's own
               SSI_LEAN_WEIGHT slot; the splice never amplifies past it.

Scoring (deterministic, auditable):
  fresh window   : item age = now - published_ts; age > ITEM_MAX_AGE_S
                   (12h) contributes NOTHING.
  recency weight : age <= FRESH_FULL_S (2h) -> 1.0; else 0.5.
  direction      : keyword audit of the headline — bull hits > bear hits
                   -> +1.0; bear > bull -> -1.0; tie/none -> hint
                   fallback ("pos" -> +0.5, "neg" -> -0.5, else 0).
  score          : Σ direction × recency_weight over the symbol's fresh
                   items. |score| >= SCORE_THRESHOLD (1.0) -> supportive
                   lean; else "neutral". No fresh items -> "dark".

Kill switch: NEWS_COMPASS_ENABLED=false -> every verdict is "neutral"
with reason "kill_switch" (bit-for-bit pre-module: the compass slot
receives no lean). Catalyst rows are still produced (the opportunity
plane is independent of the lean slot).

Taxonomy is versioned: TAXONOMY_VERSION bumps on ANY keyword/alias
change so shadow-journal cohorts can be sliced by taxonomy era.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

# ── taxonomy ─────────────────────────────────────────────────────────────
# WHY versioned: the shadow journal scores gates counterfactually; a
# silent keyword change would silently shift the cohort definition.
TAXONOMY_VERSION = "1.0.0"

# Base-form aliases. The writer tags symbols API-side; aliases are the
# FALLBACK extractor for untagged items and the audit trail for why an
# item maps to a symbol. Word-boundary matched (case-insensitive).
SYMBOL_ALIASES: Dict[str, Tuple[str, ...]] = {
    "BTC": ("btc", "bitcoin", "xbt"),
    "ETH": ("eth", "ethereum", "ether"),
    "SOL": ("sol", "solana"),
    "XRP": ("xrp", "ripple"),
    "DOGE": ("doge", "dogecoin"),
    "BNB": ("bnb", "binance coin"),
    "ADA": ("ada", "cardano"),
    "AVAX": ("avax", "avalanche"),
    "LINK": ("link", "chainlink"),
    "LTC": ("ltc", "litecoin"),
    "BCH": ("bch", "bitcoin cash"),
    "DOT": ("dot", "polkadot"),
    "NEAR": ("near", "near protocol"),
    "ARB": ("arb", "arbitrum"),
    "OP": ("op", "optimism"),
    "SUI": ("sui",),
    "HYPE": ("hype", "hyperliquid"),
    "UNI": ("uni", "uniswap"),
    "AAVE": ("aave",),
    "TAO": ("tao", "bittensor"),
    "XMR": ("xmr", "monero"),
    "ENA": ("ena", "ethena"),
    "PAXG": ("paxg", "pax gold"),
    "TRX": ("trx", "tron"),
    "XLM": ("xlm", "stellar"),
    "APT": ("apt", "aptos"),
    "INJ": ("inj", "injective"),
    "TIA": ("tia", "celestia"),
    "SEI": ("sei",),
    "WLD": ("wld", "worldcoin"),
    "ONDO": ("ondo",),
    "PENGU": ("pengu", "pudgy penguins"),
    "FARTCOIN": ("fartcoin",),
    "TRUMP": ("trump", "official trump"),
    "VIRTUAL": ("virtual", "virtuals protocol"),
    "WIF": ("wif", "dogwifhat"),
    "LIT": ("lit", "lighter"),
    "ICP": ("icp", "internet computer"),
    "WLFI": ("wlfi", "world liberty"),
    "ASTER": ("aster", "asterdex"),
}

BULLISH_KEYWORDS: Tuple[str, ...] = (
    "rally", "rallies", "surge", "surges", "soar", "soars", "jump",
    "jumps", "gain", "gains", "breakout", "record high", "all-time high",
    "ath", "bull", "bullish", "upgrade", "upgrades", "approves",
    "approval", "adopt", "adopts", "adoption", "inflow", "inflows",
    "accumulation", "accumulate", "outperform", "outperforms", "beats",
    "partnership", "partners", "launch", "launches", "listing", "listed",
    "rebound", "recovers", "recovery", "bounce", "bounces", "climbs",
    "tops", "hits high", "green",
)

BEARISH_KEYWORDS: Tuple[str, ...] = (
    "crash", "crashes", "plunge", "plunges", "dump", "dumps", "drop",
    "drops", "falls", "fell", "selloff", "sell-off", "sell off", "bear",
    "bearish", "downgrade", "downgrades", "reject", "rejects",
    "rejection", "outflow", "outflows", "distribution", "miss",
    "misses", "underperform", "underperforms", "tumbles", "slides",
    "slumps", "sinks", "red", "hits low", "correction", "pullback",
)

# Shock class — severity outranks lean. hack/exploit/SEC/ETF-decision
# per the Governor contract; extended to the same event family
# (enforcement, insolvency, halt, delisting, fraud, sanctions).
SHOCK_KEYWORDS: Tuple[str, ...] = (
    "hack", "hacked", "exploit", "exploited", "breach", "breached",
    "stolen", "theft", "drained", "sec", "sues", "lawsuit", "suit",
    "enforcement", "indictment", "indicted", "arrest", "arrested",
    "fraud", "ponzi", "ban", "banned", "sanction", "sanctions",
    "etf decision", "etf approval", "etf rejection", "etf approved",
    "etf rejected", "etf deadline", "insolvency", "insolvent",
    "bankrupt", "bankruptcy", "collapse", "collapsed", "halt",
    "halted", "suspend", "suspended", "delist", "delisting",
    "delisted", "investigation", "probe", "liquidation cascade",
    "depeg", "de-pegged", "freeze", "frozen withdrawals",
)

# ── scoring constants ────────────────────────────────────────────────────
ITEM_MAX_AGE_S = 43200.0     # 12h — older items contribute nothing
FRESH_FULL_S = 7200.0        # 0-2h full weight, 2-12h half
HALF_WEIGHT = 0.5
HINT_STRENGTH = 0.5          # feed hint = weaker evidence than keywords
SCORE_THRESHOLD = 1.0        # |score| >= 1.0 -> supportive lean
NEWS_LEAN_WEIGHT = 0.6       # the compass SSI-class slot ceiling

_DEFAULT_STALE_AFTER_S = 21600.0
_DEDUP_WINDOW_S = 43200.0    # catalyst dedup: symbol + event_ts ± 12h

_WORD_RE_CACHE: Dict[str, re.Pattern] = {}


def news_compass_enabled() -> bool:
    """NEWS_COMPASS_ENABLED=false -> pre-module bit-for-bit (no lean)."""
    return os.environ.get("NEWS_COMPASS_ENABLED", "true").strip().lower() \
        not in ("0", "false", "no", "off")


def _word_pat(term: str) -> re.Pattern:
    pat = _WORD_RE_CACHE.get(term)
    if pat is None:
        pat = re.compile(r"(?<![a-z0-9])" + re.escape(term)
                         + r"(?![a-z0-9])")
        _WORD_RE_CACHE[term] = pat
    return pat


def _count_hits(text: str, terms: Iterable[str]) -> int:
    return sum(1 for t in terms if _word_pat(t).search(text))


def norm_symbol(raw: Any) -> Optional[str]:
    """"BTC-USD" / "btc" -> "BTC"; empty -> None."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip().upper()
    if s.endswith("-USD"):
        s = s[:-4]
    return s or None


def item_symbols(item: dict) -> List[str]:
    """Coverage union: writer tags first; alias extraction from the
    headline ONLY when untagged (the writer has API-side symbol context
    the text lacks). Deterministic output order (sorted)."""
    tagged = set()
    sym = norm_symbol(item.get("symbol"))
    if sym:
        tagged.add(sym)
    syms = item.get("symbols")
    if isinstance(syms, (list, tuple)):
        for s in syms:
            n = norm_symbol(s)
            if n:
                tagged.add(n)
    if tagged:
        return sorted(tagged)
    headline = str(item.get("headline") or "").lower()
    if not headline:
        return []
    out = set()
    for base, aliases in SYMBOL_ALIASES.items():
        if any(_word_pat(a).search(headline) for a in aliases):
            out.add(base)
    return sorted(out)


def _parse_ts(raw: Any) -> Optional[float]:
    if isinstance(raw, bool):
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v <= 0:
        return None
    return v


def recency_weight(age_s: float) -> float:
    """0-2h -> 1.0, 2-12h -> 0.5, older -> 0.0 (contributes nothing)."""
    if age_s < 0:
        age_s = 0.0
    if age_s <= FRESH_FULL_S:
        return 1.0
    if age_s <= ITEM_MAX_AGE_S:
        return HALF_WEIGHT
    return 0.0


def classify_item(item: dict) -> Tuple[float, bool]:
    """(direction_strength, shock). direction in {+1, -1, +0.5, -0.5, 0}.

    Keyword audit is primary; the feed's sentiment_hint is the HALF-
    strength fallback when the audit is inconclusive. Shock outranks:
    a hacked-exchange headline is risk-off even when it says "price
    recovered"."""
    text = (str(item.get("headline") or "") + " "
            + str(item.get("summary") or "")).lower()
    shock = _count_hits(text, SHOCK_KEYWORDS) > 0
    bull = _count_hits(text, BULLISH_KEYWORDS)
    bear = _count_hits(text, BEARISH_KEYWORDS)
    if bull > bear:
        return 1.0, shock
    if bear > bull:
        return -1.0, shock
    hint = str(item.get("sentiment_hint") or "").strip().lower()
    if hint == "pos":
        return HINT_STRENGTH, shock
    if hint == "neg":
        return -HINT_STRENGTH, shock
    return 0.0, shock


def _fresh_items(register: dict, symbol: str, now_ts: float
                 ) -> Tuple[List[Tuple[dict, float, float, bool]], int]:
    """[(item, weight, direction, shock)] for the symbol's fresh items +
    count of malformed rows skipped. Deterministic: sorted by
    (published_ts, headline) before scoring."""
    sym = norm_symbol(symbol)
    if not sym:
        return [], 0
    raw_items = register.get("items")
    if not isinstance(raw_items, list):
        return [], 0
    parsed = []
    bad = 0
    for it in raw_items:
        if not isinstance(it, dict):
            bad += 1
            continue
        ts = _parse_ts(it.get("published_ts"))
        if ts is None:
            bad += 1
            continue
        parsed.append((ts, str(it.get("headline") or ""), it))
    parsed.sort(key=lambda t: (t[0], t[1]))
    out = []
    for ts, _, it in parsed:
        if sym not in item_symbols(it):
            continue
        w = recency_weight(now_ts - ts)
        if w <= 0.0:
            continue
        direction, shock = classify_item(it)
        out.append((it, w, direction, shock))
    return out, bad


def _verdict_dict(symbol: str, news_state: str, score: float, *,
                  shock: bool = False, n_fresh: int = 0, n_bad: int = 0,
                  reason: str = "") -> dict:
    lean = None
    if news_state == "supportive_long":
        lean = "long"
    elif news_state == "supportive_short":
        lean = "short"
    return {
        "symbol": symbol,
        "news_state": news_state,
        "lean": lean,
        "shock_flag": bool(shock),
        "score": round(float(score), 4),
        "lean_weight": NEWS_LEAN_WEIGHT if lean else 0.0,
        "n_fresh": n_fresh,
        "items_bad": n_bad,
        "taxonomy_version": TAXONOMY_VERSION,
        "reason": reason,
    }


def symbol_verdict(register: Optional[dict], symbol: str,
                   now_ts: Optional[float] = None) -> dict:
    """Pure per-symbol verdict over an injected register. Never raises;
    dark is the fail-open verdict."""
    try:
        now = float(now_ts if now_ts is not None else time.time())
        if not isinstance(register, dict):
            return _verdict_dict(symbol, "dark", 0.0, reason="no_register")
        fresh, bad = _fresh_items(register, symbol, now)
        if not fresh:
            return _verdict_dict(symbol, "dark", 0.0, n_bad=bad,
                                 reason="no_fresh_items")
        if any(shock for _, _, _, shock in fresh):
            return _verdict_dict(symbol, "shock_risk", 0.0, shock=True,
                                 n_fresh=len(fresh), n_bad=bad,
                                 reason="shock_keyword")
        score = sum(w * d for _, w, d, _ in fresh)
        if score >= SCORE_THRESHOLD:
            return _verdict_dict(symbol, "supportive_long", score,
                                 n_fresh=len(fresh), n_bad=bad,
                                 reason="bullish_score")
        if score <= -SCORE_THRESHOLD:
            return _verdict_dict(symbol, "supportive_short", score,
                                 n_fresh=len(fresh), n_bad=bad,
                                 reason="bearish_score")
        return _verdict_dict(symbol, "neutral", score,
                             n_fresh=len(fresh), n_bad=bad,
                             reason="indecisive")
    except Exception:
        return _verdict_dict(symbol, "dark", 0.0, reason="exception")


def catalyst_rows(register: Optional[dict],
                  now_ts: Optional[float] = None,
                  emitted: Optional[Dict[str, List[float]]] = None
                  ) -> List[dict]:
    """Catalyst-register row dicts (the main.py splice appends them).

    kind "news_shock" for shock items, "news_lean" for direction-bearing
    items. Dedup: a row is suppressed when the injected `emitted` map
    (symbol -> published event_ts list) or an earlier row in THIS batch
    carries an event_ts within ±12h for the same symbol. One-bad-line
    tolerant; never raises."""
    try:
        now = float(now_ts if now_ts is not None else time.time())
        if not isinstance(register, dict):
            return []
        raw_items = register.get("items")
        if not isinstance(raw_items, list):
            return []
        parsed = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            ts = _parse_ts(it.get("published_ts"))
            if ts is None:
                continue
            parsed.append((ts, str(it.get("headline") or ""), it))
        parsed.sort(key=lambda t: (t[0], t[1]))
        seen: Dict[str, List[float]] = {}
        if emitted:
            for k, v in emitted.items():
                if isinstance(v, list):
                    seen[str(k)] = [x for x in v
                                    if isinstance(x, (int, float))]
        rows = []
        for ts, _, it in parsed:
            w = recency_weight(now - ts)
            if w <= 0.0:
                continue
            direction, shock = classify_item(it)
            if not shock and direction == 0.0:
                continue                     # nothing to register
            kind = "news_shock" if shock else "news_lean"
            for sym in item_symbols(it):
                prior = seen.setdefault(sym, [])
                if any(abs(ts - p) <= _DEDUP_WINDOW_S for p in prior):
                    continue
                rows.append({
                    "source": "ai_news",
                    "symbol": sym,
                    "event_ts": ts,
                    "kind": kind,
                    "direction": direction,
                    "headline": str(it.get("headline") or "")[:200],
                    "news_id": it.get("id"),
                    "url": it.get("url"),
                    "taxonomy_version": TAXONOMY_VERSION,
                })
                prior.append(ts)
        return rows
    except Exception:
        return []


class NewsShockStore:
    """Mtime/size/inode-cached fail-open reader of logs/news_shock.json.

    read() -> (register, status); status ∈ {"ok", "stale", "dark"}.
    STALE when now > generated_ts + stale_after_s — a 4x/day writer's
    own poll cadence bounds the serve window; dark = never serve stale
    narrative as fact (same doctrine as CalibrationStore F02).
    """

    def __init__(self, log_dir, time_fn: Callable[[], float] = time.time
                 ) -> None:
        self._path = Path(log_dir) / "news_shock.json"
        self._stat_key: Optional[tuple] = None
        self._cache: Optional[dict] = None
        self._time = time_fn

    def read(self, now_ts: Optional[float] = None
             ) -> Tuple[Optional[dict], str]:
        try:
            st = self._path.stat()
        except OSError:
            return self._cache, ("dark" if self._cache is None else "stale")
        try:
            key = (st.st_mtime_ns, st.st_size, st.st_ino)
            if self._stat_key is None or key != self._stat_key:
                with open(self._path, "r") as fh:
                    data = json.load(fh)
                if not isinstance(data, dict) \
                        or not isinstance(data.get("items"), list):
                    return self._cache, ("dark" if self._cache is None
                                         else "stale")
                self._stat_key = key
                self._cache = data
        except (OSError, json.JSONDecodeError):
            return self._cache, ("dark" if self._cache is None else "stale")
        reg = self._cache
        if reg is None:
            return None, "dark"
        gen = _parse_ts(reg.get("generated_ts"))
        if gen is None:
            return reg, "stale"
        try:
            stale_after = float(reg.get("stale_after_s")
                                or _DEFAULT_STALE_AFTER_S)
        except (TypeError, ValueError):
            stale_after = _DEFAULT_STALE_AFTER_S
        now = float(now_ts if now_ts is not None else self._time())
        if now - gen > stale_after:
            return reg, "stale"
        return reg, "ok"


class NewsMapper:
    """One verdict per symbol per call. Never raises.

    register_fn -> (register, status) is the ONLY I/O-adjacent seam —
    injected so the brain is testable without disk (department template).
    """

    def __init__(self,
                 register_fn: Optional[Callable[[], Tuple[Optional[dict],
                                                          str]]] = None,
                 time_fn: Callable[[], float] = time.time,
                 enabled_fn: Callable[[], bool] = news_compass_enabled
                 ) -> None:
        self._register_fn = register_fn or (lambda: (None, "dark"))
        self._time = time_fn
        self._enabled = enabled_fn

    def verdict(self, symbol: str,
                now_ts: Optional[float] = None) -> dict:
        try:
            now = float(now_ts if now_ts is not None else self._time())
            if not self._enabled():
                return _verdict_dict(symbol, "neutral", 0.0,
                                     reason="kill_switch")
            reg, status = self._register_fn()
            if status != "ok" or not isinstance(reg, dict):
                return _verdict_dict(symbol, "dark", 0.0,
                                     reason=f"register_{status}")
            return symbol_verdict(reg, symbol, now)
        except Exception:
            return _verdict_dict(symbol, "dark", 0.0, reason="exception")

    def verdicts(self, symbols: Iterable[str],
                 now_ts: Optional[float] = None
                 ) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        try:
            for s in symbols or ():
                if isinstance(s, str) and s:
                    out[s] = self.verdict(s, now_ts)
        except Exception:
            pass
        return out

    def catalyst_rows(self, now_ts: Optional[float] = None,
                      emitted: Optional[Dict[str, List[float]]] = None
                      ) -> List[dict]:
        """Rows flow even when the lean slot is killed — the opportunity
        plane (catalyst register) is independent of the compass lean."""
        try:
            now = float(now_ts if now_ts is not None else self._time())
            reg, status = self._register_fn()
            if status != "ok" or not isinstance(reg, dict):
                return []
            return catalyst_rows(reg, now, emitted)
        except Exception:
            return []
