"""
intelligence/relative_strength.py — Market Regime Classifier v2.0

Rank-based regime detection using 48-period relative momentum, cross-asset
dispersion, funding bias, and commodity subcategory flows.

WHY v1.2 WAS BROKEN
───────────────────
v1.2 used 24h category-average returns. When BTC and ETH both moved flat,
cat_scores["large_cap"] == 0.0. max() and min() on identical values both
returned "large_cap", producing leading == lagging == "large_cap" — a logical
contradiction falsely labelled "confused" by the fallback regime.

v2.0 FIX
────────
Rank all assets individually by 48-period relative momentum on 1m candles.
A rank spread of < 2 (truly identical movement) is the ONLY valid "confused"
state. Everything else produces a meaningful regime. Default fallback is
"transitioning" — which correctly communicates uncertainty without asserting
a contradiction.

Architecture:
  1. Compute 48-period relative momentum per symbol (1m candles)
  2. Rank all assets 1..n by momentum (1 = fastest)
  3. Compute cross-sectional dispersion (std of momentum values)
  4. Get funding bias from FundingRadar carry_score average (optional)
  5. Compute commodity subcategory rank averages
  6. Classify regime via ordered conditions (do not reorder)
  7. Fallback: "transitioning" (rank spread exists, no clear pattern)
"""

from __future__ import annotations

import json
import pathlib
import time
import structlog
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field

logger = structlog.get_logger(__name__)

_REGIME_STATE_PATH    = "logs/regime_state.json"
_REGIME_STATE_MAX_AGE = 1800   # 30 min — older bootstrap state discarded


# ── Asset taxonomy ─────────────────────────────────────────────────────────────

ASSET_CATEGORIES: Dict[str, str] = {
    # Large cap crypto
    "BTC-USD":       "large_cap",
    "ETH-USD":       "large_cap",
    "XRP-USD":       "large_cap",
    "LTC-USD":       "large_cap",
    # Alt L1
    "SOL-USD":       "alt_l1",
    "AVAX-USD":      "alt_l1",
    "NEAR-USD":      "alt_l1",
    "ARB-USD":       "alt_l1",
    "OP-USD":        "alt_l1",
    "SUI-USD":       "alt_l1",
    "HBAR-USD":      "alt_l1",
    # DeFi infrastructure (tradeable perps)
    "LINK-USD":      "defi_infra",
    "AAVE-USD":      "defi_infra",
    # CEX ecosystem
    "BNB-USD":       "cex_ecosystem",
    "HYPE-USD":      "cex_ecosystem",
    # Commodities — real world assets (three subcategories)
    "XAUT-USD":      "commodity_precious",
    "SILVER-USD":    "commodity_precious",
    "COPPER-USD":    "commodity_industrial",   # Live on SoDEX
    "WTI-USD":       "commodity_energy",
    # BRENT-USD renamed BRENTOIL-USD 2026-11-20 (venue symbol; old name dark)
    "BRENTOIL-USD":  "commodity_energy",
    "CL-USD":        "commodity_energy",       # Live on SoDEX (crude oil)
    # Equity indices and MAG7 proxies (tradeable perps)
    "USTECH-USD":    "index_tech",
    "SPX-USD":       "index_broad",
    "SPCX-USD":      "index_broad",
    "MAG7-USD":      "index_tech",
    "USTECH100-USD": "index_tech",
    "TSM-USD":       "index_tech",
    "ORCL-USD":      "index_tech",
    "NVDA-USD":      "index_tech",
    "MSFT-USD":      "index_tech",
    "AAPL-USD":      "index_tech",
    "AMZN-USD":      "index_tech",
    "GOOGL-USD":     "index_tech",
    "META-USD":      "index_tech",
    "TSLA-USD":      "index_tech",
    # Crypto-adjacent equities
    "COIN-USD":      "index_tech",
    "CRCL-USD":      "index_tech",
    # 2026-09-11 equity-perp expansion (Governor "add a few more coins")
    "HOOD-USD":      "index_tech",     # Robinhood — retail flow / crypto proxy
    "LITE-USD":      "index_tech",     # Lumentum — optical/AI infra
    "SMCI-USD":      "index_tech",     # Super Micro — AI servers
    "SAMSUNG-USD":   "index_tech",     # Samsung — memory/HBM cycle
    "SKHX-USD":      "index_tech",     # SK Hynix — HBM leader
    "UNITREE-USD":   "index_tech",     # Unitree — humanoid robotics
    "AMD-USD":       "index_tech",     # AMD — AI semis second horse
    "DRAM-USD":      "index_tech",     # DRAM/memory basket — HBM cycle
    "MSTR-USD":      "index_tech",     # MicroStrategy — leveraged BTC proxy
    "SNDK-USD":      "index_tech",     # Sandisk — memory / AI storage
    "MU-USD":        "index_tech",     # Micron — DRAM/HBM
    "INTC-USD":      "index_tech",     # Intel — semis
    "NBIS-USD":      "index_tech",     # Nebius — AI datacenter
    "MRVL-USD":      "index_tech",     # Marvell — AI networking
    "ZHIPU-USD":     "index_tech",     # Zhipu AI — pre-IPO token
    "KORU-USD":      "index_tech",     # KORU ETF (2026-11-20 Governor add)
    "ANT-USD":       "index_tech",     # Anthropic — pre-IPO token (2026-11-20)
    # SSI signal tokens (spot price feeds — regime classification only, not tradeable)
    "MAG7SSI-USD":   "index_tech",     # MAG7 basket — institutional tech inflow signal
    "DEFISSI-USD":   "index_defi",     # DeFi basket — defi flow direction
    "MEMESSI-USD":   "index_meme",     # Meme basket — retail euphoria indicator
    "USSI-USD":      "index_equity",   # Universal SSI — TradFi vs crypto rotation
    # Meme / narrative
    "TRUMP-USD":     "meme",
    "DOGE-USD":      "meme",
    "PEPE-USD":      "meme",
    "1000PEPE-USD":  "meme",
    "BASED-USD":     "meme",
    "WIF-USD":       "meme",
    "1000BONK-USD":  "meme",
    "PENGU-USD":     "meme",
    # Bybit-venue universe (routed via execution/venue.py)
    "ADA-USD":       "alt_l1",
    "TAO-USD":       "alt_l1",
    "SEI-USD":       "alt_l1",
    "INJ-USD":       "alt_l1",
    "TIA-USD":       "alt_l1",
    "APT-USD":       "alt_l1",
    "UNI-USD":       "defi_infra",
    "ONDO-USD":      "defi_infra",
    "ENA-USD":       "defi_infra",
    "KAITO-USD":     "defi_infra",
    "ZEC-USD":       "alt_l1",
    "VIRTUAL-USD":   "defi_infra",
    # Aster-expansion incubation universe (2026-08-15)
    "TRX-USD":       "large_cap",
    "BCH-USD":       "large_cap",
    "QNT-USD":       "large_cap",   # 2026-09-30 Governor add (SoDEX)
    "XLM-USD":       "large_cap",
    "FARTCOIN-USD":  "meme",
    "VELVET-USD":    "defi_infra",
    "AKE-USD":       "meme",
    "CYS-USD":       "defi_infra",
    "ASTER-USD":     "cex_ecosystem",
    "ACE-USD":       "meme",
    "MUBARAK-USD":   "meme",
    "DOS-USD":       "meme",
    "SNXX-USD":      "meme",
    # 2026-08-16 operator adds
    "HEMI-USD":      "defi_infra",
    "AIO-USD":       "meme",
    "ARIA-USD":      "meme",
    # 45-symbol expansion (2026-08-21) — family-diverse per cluster doctrine
    "WLD-USD":       "alt_l1",
    "BOME-USD":      "meme",
    "ICP-USD":       "alt_l1",
    "XMR-USD":       "alt_l1",
    "ORDI-USD":      "meme",
    "WLFI-USD":      "defi_infra",
    "LIT-USD":       "cex_ecosystem",
    "PAXG-USD":      "commodity_precious",
    # 2026-09-05 Saturday-mover expansion (operator + CEO staged endorsement)
    "FLOCK-USD":     "defi_infra",
    "FF-USD":        "meme",
    "TRIA-USD":      "meme",
    "NOM-USD":       "meme",
    "ZEN-USD":       "alt_l1",
    "ICX-USD":       "alt_l1",
}


# ── External macro context ─────────────────────────────────────────────────────
# These assets are NOT in the trading universe but feed the regime classifier
# as non-tradeable context signals. When CL-USD / COPPER-USD are unavailable
# as live SoDEX perps, Yahoo Finance data fills the gap.

EXTERNAL_MACRO_SOURCES: Dict[str, Dict[str, Any]] = {
    "copper_usd": {
        "source":        "yahoo_finance",
        "ticker":        "HG=F",
        "category":      "commodity_industrial",
        "regime_weight": 0.3,
        "tradeable":     False,
    },
    "wti_crude": {
        "source":        "yahoo_finance",
        "ticker":        "CL=F",
        "category":      "commodity_energy",
        "regime_weight": 0.3,
        "tradeable":     False,
    },
    "us_10yr_yield": {
        "source":        "yahoo_finance",
        "ticker":        "^TNX",
        "category":      "rates",
        "regime_weight": 0.4,
        "tradeable":     False,
    },
}


# ── Regime → allowed symbols gate ──────────────────────────────────────────────
# Imported by risk_engine.py for the symbol restriction gate.
# None = all symbols allowed. List = whitelist.

# SSI signal tokens must NEVER appear in REGIME_ALLOWED_SYMBOLS lists — they are not tradeable.
_SSI_SIGNAL_ASSETS = frozenset({"MAG7SSI-USD", "DEFISSI-USD", "MEMESSI-USD", "USSI-USD"})

# Dynamic collections for regime gating — computed from ASSET_CATEGORIES so
# adding a new asset never requires editing hardcoded lists.
_TECH_EQUITIES  = [s for s, c in ASSET_CATEGORIES.items() if c == "index_tech" and s not in _SSI_SIGNAL_ASSETS]
_BROAD_EQUITIES = [s for s, c in ASSET_CATEGORIES.items() if c == "index_broad" and s not in _SSI_SIGNAL_ASSETS]
_ALL_EQUITIES   = [s for s in _TECH_EQUITIES + _BROAD_EQUITIES]
_METALS         = [s for s, c in ASSET_CATEGORIES.items() if c in ("commodity_precious", "commodity_industrial") and s not in _SSI_SIGNAL_ASSETS]
_ENERGY         = [s for s, c in ASSET_CATEGORIES.items() if c == "commodity_energy" and s not in _SSI_SIGNAL_ASSETS]
_TRANSITIONING_ALLOWED = [
    s for s, c in ASSET_CATEGORIES.items()
    if c not in ("index_meme", "index_defi", "index_equity", "rates")
    and s not in _SSI_SIGNAL_ASSETS
]

REGIME_ALLOWED_SYMBOLS: Dict[str, Optional[List[str]]] = {
    "risk_on":             None,
    "btc_dominance":       ["BTC-USD", "ETH-USD"],
    "alt_season":          None,
    "risk_off":            ["XAUT-USD", "SILVER-USD"],
    "tech_led":            _TECH_EQUITIES + ["BTC-USD", "ETH-USD"],
    "mag7_led":            _TECH_EQUITIES + ["BTC-USD", "ETH-USD"],
    "defi_stress":         ["BTC-USD", "ETH-USD"] + _METALS,
    "defi_active":         ["LINK-USD", "BTC-USD"],
    "cex_flow":            ["BNB-USD", "BTC-USD"],
    "meme_euphoria":       ["BTC-USD"],
    "equity_led":          _ALL_EQUITIES + _METALS,
    "transitioning":       _TRANSITIONING_ALLOWED,
    "confused":            ["BTC-USD", "ETH-USD"],
    "geopolitical_stress": ["BTC-USD"] + _METALS + _ENERGY,
    "stagflation_fear":    _METALS + _ENERGY,
    "growth_expansion":    ["BTC-USD", "ETH-USD", "SOL-USD", "AVAX-USD"],
}


# ── RegimeState ────────────────────────────────────────────────────────────────

@dataclass
class RegimeState:
    """
    Output of the regime classifier.

    Fields
    ──────
    regime           One of: risk_on, risk_off, btc_dominance, alt_season,
                     tech_led, mag7_led, defi_stress, cex_flow, transitioning,
                     geopolitical_stress, stagflation_fear, growth_expansion,
                     confused
    leading_category Category outperforming. "none" in genuine confused state.
    lagging_category Category underperforming. "none" in genuine confused state.
    dispersion       Cross-sectional std of 48-period momentum values.
    confidence       0.0–1.0 classifier confidence estimate.
    category_scores  Per-category momentum averages (backward compat for
                     market_context.py confidence estimation).
    asset_scores     Per-asset momentum scores.
    """
    regime:           str
    leading_category: str
    lagging_category: str
    dispersion:       float
    confidence:       float = 0.5
    category_scores:  Dict[str, float] = field(default_factory=dict)
    asset_scores:     Dict[str, float] = field(default_factory=dict)


# Backward-compat alias — market_context.py and older code imports this name.
RegimeMatrix = RegimeState

# All valid regime strings — useful for validation / tests.
ALL_REGIMES = frozenset({
    "risk_on", "risk_off", "btc_dominance", "alt_season",
    "tech_led", "mag7_led", "defi_stress", "defi_active",
    "cex_flow", "meme_euphoria", "equity_led",
    "transitioning", "confused",
    "geopolitical_stress", "stagflation_fear", "growth_expansion",
})


# ── Engine ─────────────────────────────────────────────────────────────────────

class RelativeStrengthEngine:
    """
    v2.0 Relative Strength & Regime Classifier.

    Rank-based cross-asset momentum with dispersion and funding layers.
    Eliminates the v1.2 bug where leading==lagging==large_cap on every tick
    because 24h category averages were identical when all assets moved together.

    Parameters
    ──────────
    config          Settings — provides config.assets
    funding_radar   Optional FundingRadar — adds carry_score bias layer.
                    Safe to wire in post-construction via set_funding_radar().
    ssi_engine      Optional SSI engine — provides mag7_ssi_score for MAG7_LED.
                    Safe to wire in post-construction via set_ssi_engine().
    """

    def __init__(
        self,
        config,
        funding_radar: Optional[Any] = None,
        ssi_engine:    Optional[Any] = None,
    ) -> None:
        self.config        = config
        self.funding_radar = funding_radar
        self.ssi_engine    = ssi_engine
        self._last_state: Optional[RegimeState] = None
        # Include signal_assets (SSI spot tokens) in regime universe if present.
        # They participate in ranking but never appear in REGIME_ALLOWED_SYMBOLS.
        _signal = list(getattr(config, "signal_assets", []))
        self.symbols: List[str] = list(config.assets) + [
            s for s in _signal if s not in config.assets
        ]
        
        # Invariant check: Ensure all tradeable config assets are categorized
        missing = [s for s in config.assets if s not in ASSET_CATEGORIES and s not in _SSI_SIGNAL_ASSETS]
        if missing:
            logger.error("FATAL_CONFIG_ERROR: Assets missing from ASSET_CATEGORIES", missing=missing)

        # Bootstrap from last persisted state so gates aren't dormant post-restart.
        self._load_state(_REGIME_STATE_PATH)

    def set_funding_radar(self, funding_radar: Any) -> None:
        """Wire in FundingRadar after construction (avoids circular imports)."""
        self.funding_radar = funding_radar

    def set_ssi_engine(self, ssi_engine: Any) -> None:
        """Wire in SSI engine after construction."""
        self.ssi_engine = ssi_engine

    # ── Step 1: Momentum ────────────────────────────────────────────────────────

    def _compute_momentum(
        self,
        symbol:         str,
        candle_buffers: Dict[str, Any],
    ) -> float:
        """
        48-period relative return on 1m candles.

        Returns 0.0 when:
          - symbol not in candle_buffers
          - no 1m buffer available
          - fewer than 10 candles (insufficient history)
          - start_price is zero (data error guard)
        """
        sym_bufs = candle_buffers.get(symbol)
        if sym_bufs is None:
            return 0.0
        buf_1m = sym_bufs.get("1m")
        if buf_1m is None:
            return 0.0
        candles = buf_1m.latest(50)
        if len(candles) < 10:
            return 0.0
        lookback    = min(48, len(candles) - 1)
        start_price = candles[-lookback].close
        end_price   = candles[-1].close
        if start_price == 0:
            return 0.0
        return (end_price - start_price) / start_price

    # ── Public interface ────────────────────────────────────────────────────────

    def compute_regime(self, candle_buffers: Dict[str, Any]) -> RegimeState:
        """
        Full rank-based regime classifier.

        Steps 1-5 as documented in module docstring.
        Returns a RegimeState with leading != lagging (except genuine confused).
        """
        # ── Step 1+2 — Momentum + Ranks ─────────────────────────────────────────
        momentum_scores: Dict[str, float] = {
            s: self._compute_momentum(s, candle_buffers)
            for s in self.symbols
        }

        if not momentum_scores:
            return RegimeState(
                regime="confused", leading_category="none",
                lagging_category="none", dispersion=0.0, confidence=0.1,
            )

        sorted_assets = sorted(
            momentum_scores.items(), key=lambda x: x[1], reverse=True
        )
        ranks: Dict[str, int] = {
            asset: rank + 1
            for rank, (asset, _) in enumerate(sorted_assets)
        }

        # ── Step 3 — Dispersion ──────────────────────────────────────────────────
        values   = list(momentum_scores.values())
        mean_m   = sum(values) / len(values)
        variance = (
            sum((v - mean_m) ** 2 for v in values) / len(values)
            if len(values) >= 2 else 0.0
        )
        dispersion = variance ** 0.5

        # ── Step 4 — Funding bias ────────────────────────────────────────────────
        funding_bias = 0.0
        if self.funding_radar is not None:
            funding_scores: Dict[str, float] = {}
            for s in self.symbols:
                try:
                    snap = self.funding_radar.build_snapshot(s)
                    if snap is not None:
                        funding_scores[s] = snap.carry_score
                except Exception:
                    pass
            if funding_scores:
                funding_bias = sum(funding_scores.values()) / len(funding_scores)

        # ── Step 5 — Classify ────────────────────────────────────────────────────
        regime_state = self._classify_regime(
            ranks=ranks,
            momentum_scores=momentum_scores,
            dispersion=dispersion,
            funding_bias=funding_bias,
        )

        # Populate backward-compat fields
        regime_state.asset_scores    = momentum_scores
        regime_state.category_scores = self._compute_category_scores(momentum_scores)

        self._last_state = regime_state
        self._save_state(_REGIME_STATE_PATH)
        logger.info(
            "regime_calculated",
            regime=regime_state.regime,
            leading=regime_state.leading_category,
            lagging=regime_state.lagging_category,
            dispersion=round(dispersion, 6),
            confidence=round(regime_state.confidence, 3),
            funding_bias=round(funding_bias, 4),
            n_assets=len(ranks),
        )
        return regime_state

    def last_state(self) -> Optional[RegimeState]:
        """Most recently computed RegimeState. None before first compute_regime() call."""
        return self._last_state

    def get_regime(self, candle_buffers: Dict[str, Any]) -> RegimeState:
        """Public alias — identical to compute_regime()."""
        return self.compute_regime(candle_buffers)

    def _save_state(self, path: str) -> None:
        """Persist current RegimeState to JSON so the next restart bootstraps immediately."""
        try:
            rs = self._last_state
            if rs is None:
                return
            pathlib.Path(path).write_text(json.dumps({
                "saved_at":        time.time(),
                "regime":          rs.regime,
                "leading_category":rs.leading_category,
                "lagging_category":rs.lagging_category,
                "dispersion":      rs.dispersion,
                "confidence":      rs.confidence,
            }))
        except Exception as _e:
            logger.debug("regime_save_state_failed", error=str(_e))

    def _load_state(self, path: str) -> None:
        """Restore RegimeState from disk. Skips if missing or older than _REGIME_STATE_MAX_AGE."""
        try:
            data = json.loads(pathlib.Path(path).read_text())
            age  = time.time() - data.get("saved_at", 0)
            if age > _REGIME_STATE_MAX_AGE:
                logger.debug("regime_state_stale", age_s=round(age, 0), path=path)
                return
            self._last_state = RegimeState(
                regime           = data["regime"],
                leading_category = data["leading_category"],
                lagging_category = data["lagging_category"],
                dispersion       = float(data["dispersion"]),
                confidence       = float(data["confidence"]),
            )
            logger.info("regime_state_restored",
                        regime=self._last_state.regime,
                        confidence=round(self._last_state.confidence, 3),
                        age_s=round(age, 1))
        except FileNotFoundError:
            pass
        except Exception as _e:
            logger.debug("regime_load_state_failed", error=str(_e))

    # ── Internal classifier ─────────────────────────────────────────────────────

    def _classify_regime(
        self,
        ranks:           Dict[str, int],
        momentum_scores: Dict[str, float],
        dispersion:      float,
        funding_bias:    float,
    ) -> RegimeState:
        """
        Classify market regime from rank structure.
        Conditions are evaluated in strict priority order — do NOT reorder.
        """
        n   = len(ranks)
        mid = max(1, n // 2)

        # ── Safe rank lookups ────────────────────────────────────────────────────
        btc_rank    = ranks.get("BTC-USD", 4)
        eth_rank    = ranks.get("ETH-USD", 4)
        xaut_rank   = ranks.get("XAUT-USD", 4)
        # High default (8) prevents tech_led / mag7_led from firing when
        # USTECH is not in the universe.
        ustech_rank = ranks.get("USTECH-USD", 8)
        bnb_rank    = ranks.get("BNB-USD", 4)
        link_rank   = ranks.get("LINK-USD", 4)

        sol_rank  = ranks.get("SOL-USD",  mid)
        avax_rank = ranks.get("AVAX-USD", mid)
        arb_rank  = ranks.get("ARB-USD",  mid)
        near_rank = ranks.get("NEAR-USD", mid)

        alt_rank_values = [r for r in [sol_rank, avax_rank, arb_rank, near_rank] if r]
        avg_alt_rank = (
            sum(alt_rank_values) / len(alt_rank_values)
            if alt_rank_values else float(mid)
        )

        btc_mom  = momentum_scores.get("BTC-USD",  0.0)

        # ── Derive leading/lagging category labels ───────────────────────────────
        top_assets    = [a for a, r in ranks.items() if r <= 3]
        bottom_assets = [a for a, r in ranks.items() if r >= n - 2]

        def most_common_cat(assets: List[str]) -> str:
            cats = [ASSET_CATEGORIES.get(a, "unknown") for a in assets]
            if not cats:
                return "unknown"
            return max(set(cats), key=cats.count)

        leading_cat = most_common_cat(top_assets)
        lagging_cat = most_common_cat(bottom_assets)

        # ── Commodity subcategory rank averages ──────────────────────────────────
        # Defaults to mid when the asset is absent — conditions won't fire falsely.
        precious_ranks   = [ranks.get(s, mid) for s in self.symbols
                            if ASSET_CATEGORIES.get(s) == "commodity_precious"]
        industrial_ranks = [ranks.get(s, mid) for s in self.symbols
                            if ASSET_CATEGORIES.get(s) == "commodity_industrial"]
        energy_ranks     = [ranks.get(s, mid) for s in self.symbols
                            if ASSET_CATEGORIES.get(s) == "commodity_energy"]

        # Default n+1 when category absent from universe: makes "must-lead" checks
        # (avg <= threshold) safely FALSE — prevents phantom regime classification
        # when there are no commodity assets to observe.
        precious_avg   = sum(precious_ranks)   / len(precious_ranks)   if precious_ranks   else float(n + 1)
        industrial_avg = sum(industrial_ranks) / len(industrial_ranks) if industrial_ranks else float(n + 1)
        energy_avg     = sum(energy_ranks)     / len(energy_ranks)     if energy_ranks     else float(n + 1)

        # ── MAG7 SSI score ───────────────────────────────────────────────────────
        mag7_ssi_score = 0.0
        if self.ssi_engine is not None:
            try:
                mag7_ssi_score = float(self.ssi_engine.get_latest_score())
            except Exception:
                mag7_ssi_score = 0.0

        # ── Guard: rank spread < 2 → genuinely confused ──────────────────────────
        # Exclude SSI signal assets — they have momentum=0 when no candles are
        # available, which would inflate n and suppress the confused guard in small
        # tradeable universes (e.g. 2 assets + 4 SSI = 6 total, spread always 5).
        _tradeable_ranks = {s: r for s, r in ranks.items()
                            if s not in _SSI_SIGNAL_ASSETS}
        _spread_source   = _tradeable_ranks if _tradeable_ranks else ranks
        rank_spread = max(_spread_source.values()) - min(_spread_source.values())
        if rank_spread < 2:
            return RegimeState(
                regime="confused",
                leading_category="none",
                lagging_category="none",
                dispersion=dispersion,
                confidence=0.1,
            )

        # ════════════════════════════════════════════════════════════════════════
        # ORDERED CONDITIONS — do NOT reorder
        # New macro regimes (geopolitical/stagflation/growth) placed first so
        # commodity leadership is identified before crypto-internal regimes.
        # ════════════════════════════════════════════════════════════════════════

        # ── GEOPOLITICAL_STRESS ──────────────────────────────────────────────────
        # Energy + precious both leading while crypto lags.
        # Requires BOTH energy and precious assets in universe — won't fire on
        # absent categories (energy/precious default to n+1, safely above threshold).
        # Trade implication: reduce crypto longs, XAUT arb opportunity.
        if (energy_ranks and precious_ranks
                and energy_avg <= 3 and precious_avg <= 3 and btc_rank >= mid):
            return RegimeState(
                regime="geopolitical_stress",
                leading_category="commodity_energy",
                lagging_category="large_cap",
                dispersion=dispersion,
                confidence=0.75,
            )

        # ── STAGFLATION_FEAR ─────────────────────────────────────────────────────
        # Gold leads (inflation hedge) while industrial metals lag (demand fear).
        # Requires precious AND industrial in universe — the lagging check
        # (industrial_avg >= n-2) would spuriously fire on n+1 sentinel otherwise.
        # Trade implication: XAUT long setup, avoid alts entirely.
        if (precious_ranks and industrial_ranks
                and precious_avg <= 3 and industrial_avg >= n - 2 and energy_avg <= mid):
            return RegimeState(
                regime="stagflation_fear",
                leading_category="commodity_precious",
                lagging_category="commodity_industrial",
                dispersion=dispersion,
                confidence=0.70,
            )

        # ── GROWTH_EXPANSION ─────────────────────────────────────────────────────
        # Industrial metals lead (demand signal), gold lags, BTC in top half.
        # Requires industrial assets in universe (industrial_avg default n+1 already
        # prevents firing, but explicit guard makes intent clear).
        # Trade implication: risk-on, alts valid, BTC long bias.
        if (industrial_ranks
                and industrial_avg <= 3 and precious_avg >= mid and btc_rank <= 4):
            return RegimeState(
                regime="growth_expansion",
                leading_category="commodity_industrial",
                lagging_category="commodity_precious",
                dispersion=dispersion,
                confidence=0.70,
            )

        # ── RISK_ON ──────────────────────────────────────────────────────────────
        # BTC leading, gold lagging, funding net positive, dispersion elevated.
        if (btc_rank <= 3
                and xaut_rank > mid
                and dispersion > 0.002
                and funding_bias > 0.5):
            return RegimeState(
                regime="risk_on",
                leading_category="large_cap",
                lagging_category=lagging_cat,
                dispersion=dispersion,
                confidence=min(1.0, dispersion * 200 + funding_bias * 0.2),
            )

        # ── RISK_OFF ─────────────────────────────────────────────────────────────
        # Gold top-2, BTC past midpoint, funding net negative.
        if (xaut_rank <= 2
                and btc_rank > mid
                and funding_bias < -0.5):
            return RegimeState(
                regime="risk_off",
                leading_category="commodity_precious",
                lagging_category="large_cap",
                dispersion=dispersion,
                confidence=0.8,
            )

        # ── BTC_DOMINANCE ────────────────────────────────────────────────────────
        # BTC top-2, ETH struggling past midpoint, BTC actively moving up.
        if (btc_rank <= 2
                and eth_rank >= mid
                and btc_mom > 0.003):
            return RegimeState(
                regime="btc_dominance",
                leading_category="large_cap",
                lagging_category="alt_l1",
                dispersion=dispersion,
                confidence=0.7,
            )

        # ── ALT_SEASON ───────────────────────────────────────────────────────────
        # Alt basket outpacing BTC, dispersion elevated, BTC momentum flat.
        if (avg_alt_rank < btc_rank
                and dispersion > 0.004
                and btc_mom < 0.002):
            return RegimeState(
                regime="alt_season",
                leading_category="alt_l1",
                lagging_category="large_cap",
                dispersion=dispersion,
                confidence=min(1.0, dispersion * 150),
            )

        # ── TECH_LED ─────────────────────────────────────────────────────────────
        # Equity tech index top-3, BTC also in top-4, funding positive.
        if (ustech_rank <= 3
                and btc_rank <= 4
                and funding_bias > 0):
            return RegimeState(
                regime="tech_led",
                leading_category="index_tech",
                lagging_category="commodity_precious",
                dispersion=dispersion,
                confidence=0.65,
            )

        # ── MAG7_LED ─────────────────────────────────────────────────────────────
        # v2.1: reads MAG7SSI price momentum directly (no longer depends solely on
        # SSI engine score). MAG7SSI leading + USSI positive + BTC in top half →
        # institutional inflow into tech, BTC follows with 15-45 min lag.
        mag7ssi_mom = momentum_scores.get("MAG7SSI-USD", 0.0)
        ussi_mom    = momentum_scores.get("USSI-USD",    0.0)

        if (mag7ssi_mom > 0.008
                and ussi_mom > 0.003
                and btc_rank <= 4
                and funding_bias > 0):
            return RegimeState(
                regime="mag7_led",
                leading_category="index_tech",
                lagging_category="commodity_precious",
                dispersion=dispersion,
                confidence=min(1.0, mag7ssi_mom * 80),
            )

        # Fallback MAG7_LED path: if SSI engine available (legacy)
        if (ustech_rank <= 2
                and mag7_ssi_score > 0.6
                and btc_rank <= 5):
            return RegimeState(
                regime="mag7_led",
                leading_category="index_tech",
                lagging_category="commodity_precious",
                dispersion=dispersion,
                confidence=0.70,
            )

        # ── DEFI_ACTIVE ───────────────────────────────────────────────────────────
        # DEFIssi outperforming (vs defi_stress which is LINK lagging = bad).
        # Positive DeFi flow → BTC and LINK both valid.
        defissi_mom = momentum_scores.get("DEFISSI-USD", 0.0)
        if defissi_mom > 0.010 and btc_rank <= 5:
            return RegimeState(
                regime="defi_active",
                leading_category="index_defi",
                lagging_category="commodity_precious",
                dispersion=dispersion,
                confidence=min(1.0, defissi_mom * 60),
            )

        # ── MEME_EUPHORIA ─────────────────────────────────────────────────────────
        # MEMEssi outperforming BTC by 2× → retail at peak = late cycle fade signal.
        memessi_mom = momentum_scores.get("MEMESSI-USD", 0.0)
        if (memessi_mom > 0.015
                and btc_mom > 0.0
                and memessi_mom > btc_mom * 2):
            return RegimeState(
                regime="meme_euphoria",
                leading_category="index_meme",
                lagging_category="large_cap",
                dispersion=dispersion,
                confidence=min(1.0, memessi_mom * 40),
            )

        # ── EQUITY_LED ───────────────────────────────────────────────────────────
        # USSI (broad equities) outperforming while crypto is flat + low dispersion
        # → institutional rotation into TradFi, crypto neutral to bearish.
        if (ussi_mom > 0.005
                and btc_mom < 0.002
                and dispersion < 0.003):
            return RegimeState(
                regime="equity_led",
                leading_category="index_equity",
                lagging_category="large_cap",
                dispersion=dispersion,
                confidence=0.6,
            )

        # ── DEFI_STRESS ──────────────────────────────────────────────────────────
        # DeFi infra (LINK) in the bottom-1 slot while BTC holds the mid-pack.
        if (link_rank >= n - 1
                and btc_rank <= mid):
            return RegimeState(
                regime="defi_stress",
                leading_category="large_cap",
                lagging_category="defi_infra",
                dispersion=dispersion,
                confidence=0.6,
            )

        # ── CEX_FLOW ─────────────────────────────────────────────────────────────
        # BNB top-2 → exchange volume rotation signal.
        if bnb_rank <= 2:
            return RegimeState(
                regime="cex_flow",
                leading_category="cex_ecosystem",
                lagging_category="alt_l1",
                dispersion=dispersion,
                confidence=0.6,
            )

        # ── TRANSITIONING ────────────────────────────────────────────────────────
        # Rank spread exists but no clear macro pattern.
        # Dynamic confidence: more spread + more dispersion = more structure = higher confidence.
        # Penalty when leading == lagging (no sector rotation — just internal volatility).
        _trans_base = 0.30
        _trans_spread = min(0.35, (rank_spread / max(n, 1)) * 0.50)
        _trans_disp   = min(0.25, dispersion * 100)
        _trans_penalty = 0.15 if leading_cat == lagging_cat else 0.0
        _trans_conf = min(0.85, _trans_base + _trans_spread + _trans_disp - _trans_penalty)
        return RegimeState(
            regime="transitioning",
            leading_category=leading_cat,
            lagging_category=lagging_cat,
            dispersion=dispersion,
            confidence=round(_trans_conf, 3),
        )

    # ── Helpers ─────────────────────────────────────────────────────────────────

    def _compute_category_scores(
        self, momentum_scores: Dict[str, float]
    ) -> Dict[str, float]:
        """
        Category-level momentum averages for backward compatibility with
        market_context.py's spread-based confidence estimation.
        """
        totals: Dict[str, List[float]] = {}
        for symbol, score in momentum_scores.items():
            cat = ASSET_CATEGORIES.get(symbol, "unknown")
            totals.setdefault(cat, []).append(score)
        return {
            cat: sum(scores) / len(scores)
            for cat, scores in totals.items()
        }
