from typing import Literal, Dict, Any, List
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator


# ── Per-symbol minimum order quantity (live API 2026-04-17) ───────────────────
# minQty == stepSize for all SoDEX symbols. Used to floor Nietzsche output.
SYMBOL_MIN_QUANTITY: Dict[str, float] = {
    "BTC-USD":       0.00001,
    "ETH-USD":       0.0001,
    "SOL-USD":       0.001,
    "LINK-USD":      0.1,
    "AVAX-USD":      1.0,
    "OP-USD":        0.1,
    "ARB-USD":       0.1,
    "SUI-USD":       0.1,
    "NEAR-USD":      0.1,
    "BNB-USD":       0.001,
    "1000PEPE-USD":  1.0,
    "XAUT-USD":      0.0001,
    # XRP-USD removed 2026-11-01 Governor order (campaign + full sleeve):
    # lifetime WR 14.3% on the 4,061-trade full-tape census.
    "DOGE-USD":      1.0,
    "HBAR-USD":      1.0,
    "TRUMP-USD":     0.01,
    "BASED-USD":     1.0,
    "LTC-USD":       0.01,
    "CL-USD":        0.001,
    "COPPER-USD":    0.01,
    # SILVER-USD removed 2026-10-10 Governor order: 0/9, −$39.18, p≈0.02
    "CRCL-USD":      0.001,
    "HOOD-USD":      0.001,
    "LITE-USD":      0.001,
    "SKHX-USD":      0.001,
    "SAMSUNG-USD":   0.001,
    "SMCI-USD":      0.001,
    "UNITREE-USD":   0.001,
    "AMD-USD":       0.001,
    "DRAM-USD":      0.001,
    # 2026-11-10 mover-universe surgical (SoDEX live TRADING probe)
    "SNDK-USD":      0.001,
    "MU-USD":        0.001,
    "INTC-USD":      0.001,
    "NBIS-USD":      0.01,
    "MRVL-USD":      0.01,
    "ZHIPU-USD":     0.001,
    "MSTR-USD":      0.001,
    "TSM-USD":       0.001,
    "ORCL-USD":      0.001,
    "NVDA-USD":      0.001,
    "MSFT-USD":      0.001,
    "AAPL-USD":      0.001,
    "AMZN-USD":      0.001,
    "GOOGL-USD":     0.001,
    "META-USD":      0.001,
    "TSLA-USD":      0.001,
    "USTECH100-USD": 0.0001,
    "SPCX-USD":      0.0001,
    # 2026-11-20 Governor adds — venue minQuantity (step sizes)
    "BRENTOIL-USD":  0.01,
    "KORU-USD":      0.1,
    "ANT-USD":       0.01,
}

# ── Per-symbol quantity precision (decimal places for formatting) ─────────────
SYMBOL_QTY_PRECISION: Dict[str, int] = {
    "BTC-USD":       5,
    "ETH-USD":       4,
    "SOL-USD":       3,
    "LINK-USD":      1,
    "AVAX-USD":      0,
    "OP-USD":        1,
    "ARB-USD":       1,
    "SUI-USD":       1,
    "NEAR-USD":      1,
    "BNB-USD":       3,
    "1000PEPE-USD":  0,
    "XAUT-USD":      4,
    "XRP-USD":       1,
    "DOGE-USD":      0,
    "HBAR-USD":      0,
    "TRUMP-USD":     2,
    "BASED-USD":     0,
    "CL-USD":        3,
    "COPPER-USD":    2,
    "CRCL-USD":      3,
    "HOOD-USD":      3,
    "LITE-USD":      3,
    "SKHX-USD":      3,
    "SAMSUNG-USD":   3,
    "SMCI-USD":      3,
    "UNITREE-USD":   3,
    "AMD-USD":       3,
    "DRAM-USD":      3,
    "SNDK-USD":      3,
    "MU-USD":        3,
    "INTC-USD":      3,
    "NBIS-USD":      2,
    "MRVL-USD":      2,
    "ZHIPU-USD":     3,
    "MSTR-USD":      3,
    "TSM-USD":       3,
    "ORCL-USD":      3,
    "NVDA-USD":      3,
    "MSFT-USD":      3,
    "AAPL-USD":      3,
    "AMZN-USD":      3,
    "GOOGL-USD":     3,
    "META-USD":      3,
    "TSLA-USD":      3,
    "USTECH100-USD": 4,
    "SPCX-USD":      4,
    # 2026-11-20 Governor adds — venue quantityPrecision (BRENTOIL 2, KORU 1, ANT 2)
    "BRENTOIL-USD":  2,
    "KORU-USD":      1,
    "ANT-USD":       2,
}


# ── Per-symbol minimum coherence floors (evidence-based, Apr-2026 audit) ─────
# Symbols with no demonstrated edge at low conviction — only trade on high
# certainty signals.  Falls back to global live_min_coherence when not listed.
SYMBOL_MIN_COHERENCE: Dict[str, float] = {
    "TRUMP-USD": 6.5,   # Meme volatility traps without strong directional signal
    "BASED-USD": 6.0,   # Meme — require conviction, not noise
    # Evidence-based floors from Jun 22-23 trade audit (0% WR symbols):
    # Governor 2026-10-17: equity floors reduced 6.0/5.5 -> 2.05 — measured
    # equity coherence tops at 3.96 (median 2.28), so the 6.0 floor sat
    # outside the input's support and blindly blocked 100% of the cohort
    # (threshold-outside-support defect class). 2.05 admission-matches the
    # equity cohort to crypto at the 3.0 global floor (66.3%).
    "AAPL-USD":  2.05,
    "GOOGL-USD": 2.05,
    "AMZN-USD":  2.05,
    "NVDA-USD":  2.05,
    "MSFT-USD":  2.05,
    "TSLA-USD":  2.05,
    "META-USD":  2.05,
    "BTC-USD":   4.5,   # 0W/1L, major symbol — weak signals = noise
    "SOL-USD":   4.0,   # 2W/7L (22% WR) — needs cleaner directional signal
}

# ── Per-symbol minimum stop distance (% from reference price) ────────────────
# SoDEX rejects stops placed too close to mark/entry ("stopPrice is invalid").
# Enforced in sodex_client before order submission.
MIN_STOP_DISTANCE_PCT: Dict[str, float] = {
    "BTC-USD":   0.5,
    "ETH-USD":   0.5,
    "SOL-USD":   0.5,
    "BNB-USD":   0.5,
    "LINK-USD":  0.5,
    "AVAX-USD":  0.5,
    "SUI-USD":   0.5,
    "NEAR-USD":  0.5,
    "ARB-USD":   0.5,
    "OP-USD":    0.5,
    "XRP-USD":   0.5,
    "DOGE-USD":  0.5,
    "HBAR-USD":  0.5,
    "COIN-USD":  0.5,
    "LTC-USD":   0.5,
    "XAUT-USD":  0.5,
    "CL-USD":    0.5,
    "COPPER-USD": 0.5,
    "CRCL-USD": 0.5,
    "USTECH100-USD": 0.5,
    "SPCX-USD": 0.5,
    # Equities: wider minimum (observed rejections at 1.5-1.6%)
    "NVDA-USD":  1.5,
    "MSFT-USD":  1.5,
    "AAPL-USD":  1.5,
    "AMZN-USD":  2.0,
    "GOOGL-USD": 1.5,
    "META-USD":  1.5,
    "TSLA-USD":  1.5,
    "TSM-USD":   1.5,
    "ORCL-USD":  1.5,
    "HOOD-USD":    1.5,
    "LITE-USD":    1.5,
    "SMCI-USD":    1.5,
    "SAMSUNG-USD": 1.5,
    "SKHX-USD":    1.5,
    # Thinnest book of the 2026-09-11 adds (~$450 depth at 10bps) — wider stop
    # floor so a stop-exit sweep doesn't gift the whole visible book.
    "UNITREE-USD": 2.0,
    "AMD-USD":    1.5,
    # DRAM basket perp — book unprobed at registration; thin-book guard
    # until the L4 probe says otherwise (UNITREE doctrine).
    "DRAM-USD":   2.0,
    "SNDK-USD":   1.5,
    "MU-USD":     1.5,
    "INTC-USD":   1.5,
    "NBIS-USD":   1.5,
    "MRVL-USD":   1.5,
    "ZHIPU-USD":  2.0,   # pre-IPO class — thin-book guard
    "MSTR-USD":   1.5,
    # 2026-11-20 Governor adds — BRENTOIL mirrors CL (commodity floor);
    # KORU equity-class; ANT pre-IPO class thin-book guard (ZHIPU doctrine).
    "BRENTOIL-USD": 0.5,
    "KORU-USD":   1.5,
    "ANT-USD":    2.0,
}
DEFAULT_MIN_STOP_DISTANCE_PCT: float = 1.0


class Settings(BaseSettings):
    # Mode — mainnet live only
    mode: Literal["live"] = "live"
    data_source: Literal["synthetic", "sodex", "bybit"] = "sodex"

    # ── Asset universe v2.0 — 14-coin, 6 market families ────────────────────────
    # Balanced across correlation clusters. Core 7 subscribe at startup;
    # watchlist 7 stagger in (3 per batch, 2s apart) to protect the display.
    assets: list[str] = [
        # ── Core (subscribed immediately) ──────────────────
        "BTC-USD",        # Large-cap crypto — price discovery anchor
        "ETH-USD",        # Large-cap crypto — smart contract benchmark
        "SOL-USD",        # Large-cap crypto — high-throughput L1
        "BNB-USD",        # Large-cap crypto — CEX ecosystem
        "XAUT-USD",       # Commodity / gold — uncorrelated to crypto
        "OP-USD",         # L2 ecosystem — Optimism
        "ARB-USD",        # L2 ecosystem — Arbitrum
        # ── Watchlist (staggered after startup) ────────────
        "AVAX-USD",       # Alt L1 — avalanche ecosystem
        "SUI-USD",        # Alt L1 — high-throughput Move chain
        "LINK-USD",       # DeFi infra — oracle network
        "NEAR-USD",       # Alt L1 — AI + chain abstraction narrative
        "DOGE-USD",       # Large-cap meme — retail sentiment + liquidity
        "HBAR-USD",       # Enterprise L1 — governing council narrative
        "1000PEPE-USD",   # Meme — high liquidity, strong momentum vol
        "XRP-USD",        # Large-cap alt — payments narrative, high liquidity
        "TRUMP-USD",      # Meme / political — high volatility event coin
        # ── Legacy L1 ───────────────────────────────────────
        "LTC-USD",        # Litecoin — legacy payment crypto, high liquidity
        # ── Binary event / macro (SoDEX-only) ─────────────
        "CL-USD",         # Crude Oil — binary event / geopolitical catalyst
        "BRENTOIL-USD",   # Brent crude — 2026-11-20 Governor add (20x venue);
                          # completes the stalled BRENT-USD shadow fix under
                          # the venue's real symbol name
        "COPPER-USD",     # Copper — macro/industrial demand signal
        # SILVER-USD removed 2026-10-10 Governor order: 30d 0/9, −$39.18, p≈0.02
        "TSM-USD",        # TSMC — AI chip / semiconductor momentum
        "USTECH100-USD",  # Nasdaq 100 — tech macro regime proxy
        # ── 2026-11-01 ARCUS STOCK MIGRATION (Governor order "add meta tsla
        # nvda amd to arcus orcl tsm" + "all stocks that have not executed in
        # the last 4 weeks should be added to arcus" + "arcus runs 24/7"):
        # CRCL/COIN/ORCL/NVDA/MSFT/AAPL/AMZN/GOOGL/META/TSLA/SPCX/HOOD/AMD/
        # MSTR moved to arcus_assets (venue-verified Arcus-listed). Removed
        # from config.assets so the execution/venue.py:76 net-new guard lets
        # them route to Arcus. NOT migrated (not Arcus-listed, stay SoDEX):
        # TSM (trades — 4-week-active), LITE, SMCI, SAMSUNG, UNITREE.
        # USTECH100/SKHX stay SoDEX (active: 492 + 40 trades/28d).
        # ── 2026-09-11 equity-perp expansion (Governor "add a few more coins")
        # SoDEX L4-probed: spreads 0.2-2.5bps, depth@10bps $0.4-11.6K; maker-
        # first single-name doctrine binds (TRADFI_SINGLE_NAMES). 24h turnover
        # is micro ($2-9K/day) but books are MM-quoted — depth, not turnover,
        # is the liquidity that matters at $80-750 notional.
        "LITE-USD",       # Lumentum — optical/AI infra; deepest book of the adds
        "SMCI-USD",       # Super Micro — AI server momentum
        "SAMSUNG-USD",    # Samsung (005930.KS) — memory cycle / HBM
        "SKHX-USD",       # SK Hynix (000660.KS) — HBM / AI memory leader
        "UNITREE-USD",    # Unitree — humanoid robotics; no Yahoo underlying
        # ── 2026-09-22 adds (Governor paste of the SoDEX markets page)
        "DRAM-USD",       # DRAM/memory basket perp (20x venue); no Yahoo underlying
        # ── 2026-11-10 mover-universe surgical (Governor FIX — prop turbo2
        # route). SoDEX live TRADING + prop SYMBOL_MAP xyz: already covered.
        # Peer pattern = DRAM/SKHX/LITE (config.assets SoDEX, NOT arcus).
        # AMD restored from Arcus-only (emit gap — Arcus path had 0 signal_ready).
        # CBRS-USD NOT SoDEX-listed — map-only (xyz:CBRS); HL marks handoff.
        "SNDK-USD",       # Sandisk — memory / AI storage
        "MU-USD",         # Micron — DRAM/HBM cycle
        "INTC-USD",       # Intel — semis
        "AMD-USD",        # AMD — restored SoDEX for prop surplus emit
        "NBIS-USD",       # Nebius — AI datacenter
        "MRVL-USD",       # Marvell — AI networking / semis
        "ZHIPU-USD",      # Zhipu AI — SoDEX-listed pre-IPO token
        # ── 2026-11-20 Governor adds (SoDEX venue probe: ids 100/101/106
        # TRADING, $10 minNotional). KORU = Korea 3x bull ETF perp (10x venue);
        # ANT = Anthropic pre-IPO perp (10x venue, no Yahoo underlying —
        # UNITREE/ZHIPU precedent); BRENTOIL lives in the macro block below.
        "KORU-USD",       # Direxion Korea Bull 3X — Korea equity beta
        "ANT-USD",        # Anthropic — pre-IPO AI token perp
        # ── Bybit venue (routed via execution/venue.py; candles/OI/funding ────
        # from data/bybit_feed.py — same deep-market signal source as crypto).
        "HYPE-USD",       # Perp DEX ecosystem — deepest Bybit-only book ($189M/24h)
        "ADA-USD",        # Large-cap alt L1
        "UNI-USD",        # DeFi blue chip
        "ONDO-USD",       # RWA narrative
        "TAO-USD",        # AI — deep perp liquidity
        "ENA-USD",        # DeFi infra / stablecoin adoption
        "KAITO-USD",      # AI data — price discovery phase
        "WIF-USD",        # High-beta meme — cascade material
        "ZEC-USD",        # Privacy — strong OI ($69M)
        "VIRTUAL-USD",    # AI agents infrastructure
        "AAVE-USD",       # DeFi lending blue chip
        "1000BONK-USD",   # Meme — 1000-denominated (like 1000PEPE)
        "SEI-USD",        # High-throughput L1
        "PENGU-USD",      # Meme / NFT ecosystem
        "INJ-USD",        # DeFi L1
        "TIA-USD",        # Modular L1
        "APT-USD",        # Alt L1 — Move ecosystem
        # ── Aster-expansion incubation universe (2026-08-15) ──────────────
        # In config.assets so signals + shadow-journal scoring run NOW;
        # execution is blocked at order_blocked_no_symbol_id (gate "no_venue")
        # until ASTER_ENABLED=true routes them. Dual-verified: Aster TRADING
        # + real quoteVolume + Bybit perp data path (BYBIT_SYMBOL_MAP).
        "TRX-USD",        # Legacy L1 — payments, deep liquidity
        "BCH-USD",        # Legacy L1 — payment crypto
        "XLM-USD",        # Legacy L1 — payments narrative
        "FARTCOIN-USD",   # Meme — high-beta Solana narrative
        "VELVET-USD",     # DeFi asset management ($1.9M/day Aster)
        "AKE-USD",        # Gaming/AI narrative ($25.6M/day Aster)
        "CYS-USD",        # ZK infra narrative ($12.8M/day Aster)
        "ASTER-USD",      # Aster DEX token — venue-native ($6.4M/day)
        "ACE-USD",        # Gaming L1 narrative ($6.1M/day Aster)
        "MUBARAK-USD",    # Meme — BNB-chain community narrative
        "DOS-USD",        # Small-cap narrative — explosive-alt watchlist
        "SNXX-USD",       # Small-cap narrative — explosive-alt watchlist
        "HEMI-USD",       # Modular BTC L2 (2026-08-16 operator add — Aster+Bybit verified)
        "AIO-USD",        # Small-cap narrative (2026-08-16 operator add — Aster+Bybit verified)
        "ARIA-USD",       # Small-cap narrative (2026-08-16 operator add — Aster+Bybit verified)
        # ── 2026-09-30 Governor add ───────────────────────────────────────
        # "QNT IS ALSO AVAILABLE ON SODEX AND HAS MADE GOOD MOVEMENTS".
        # Venue probe (GET /perps/markets/symbols): tick 0.01, step 0.01,
        # minNotional $10, maxLev 10. Bybit QNTUSDT Trading = data plane.
        # SoDEX-routed (NOT in aster_assets).
        "QNT-USD",        # Interop — Quant Overledger
        # ── 2026-08-21 expansion (operator: toward 70 aster symbols, tempered
        # by cluster families — quality bars: Aster vol ≥$300K/24h AND Bybit
        # perp data path AND family diversity). Volumes verified same-day.
        "WLD-USD",        # Worldcoin — AI/identity narrative (Aster $480K, Bybit $55M)
        "BOME-USD",       # Meme — Book of Meme (Aster $936K, Bybit $82.6M)
        "ICP-USD",        # Alt L1 — Internet Computer (Aster $555K, Bybit $10.7M)
        "XMR-USD",        # Privacy L1 — Monero (Aster $439K, Bybit $17M)
        "ORDI-USD",       # BTC-ecosystem narrative — BRC-20 (Aster $390K, Bybit $19M)
        "WLFI-USD",       # DeFi governance — World Liberty Fi (Aster $1.95M, Bybit $18M)
        "LIT-USD",        # CEX ecosystem — Lighter perp DEX (Aster $5.2M, Bybit $51.5M)
        "PAXG-USD",       # Commodity — PAX Gold token (Aster $529K, Bybit $5.7M)
        # ── 2026-09-05 expansion (operator directive + CEO staged endorsement,
        # proposals.jsonl universe-expansion-2026-09). Driver: 0/8 of the day's
        # top gainers were in-universe — the Saturday-mover class was invisible.
        # Staged: FLOCK/FF carry Aster execution NOW (aster_assets — both clear
        # the ≥$390K/24h bar); TRIA/NOM/ZEN/ICX are data-plane incubation
        # (bybit_assets — signals + shadow scoring under gate "no_venue",
        # execution deferred to the requalification loop). Volumes verified
        # live 2026-09-05 (Aster 24h quoteVolume / Bybit turnover24h).
        "FLOCK-USD",      # AI agents — Aster $5.5M, Bybit $58.4M (execution)
        "FF-USD",         # Small-cap — Aster $1.7M, Bybit $10.1M, OI $13.3M (execution)
        "TRIA-USD",       # Small-cap — Aster $332K, Bybit $11.3M; operator +177% manual trade (incubation)
        "NOM-USD",        # Small-cap — Aster $343K, Bybit $16.1M (incubation)
        "ZEN-USD",        # Privacy L1 — Aster $318K, Bybit $12.3M (incubation)
        "ICX-USD",        # Alt L1 — no Aster listing; Bybit $10.2M, data-plane only (incubation)
    ]

    # ── Core assets: subscribed at WS connect, before display starts ─────────────
    # All other assets stagger in (3/batch, 2s apart) to prevent the initial
    # data burst that corrupts the Rich terminal display.
    core_assets: list[str] = [
        "BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD",
        "XAUT-USD", "OP-USD", "ARB-USD",
        # SPCX-USD dropped 2026-11-01: Arcus-routed (stock migration) — no
        # SoDEX WS subscription anymore.
    ]

    # ── Signal-only assets: read-only price feeds for regime classification ────────
    # These are SPOT tokens on SoDEX — no perp contract exists.
    # NEVER added to config.assets (tradeable universe).
    # NEVER passed to fetch_symbol_ids() or the perp order path.
    # candle_buffers and signal_price_stores are built for these; execution layer skips them.
    signal_assets: list[str] = [
        "MAG7SSI-USD",   # MAG7 index SSI — index_tech regime; institutional inflow signal
        "DEFISSI-USD",   # DeFi SSI basket — index_defi regime; DeFi flow direction
        "MEMESSI-USD",   # Meme SSI basket — index_meme regime; retail euphoria indicator
        "USSI-USD",      # Universal SSI — index_equity regime; broad TradFi vs crypto
    ]

    @field_validator("assets", "core_assets", "signal_assets", "bybit_assets",
                     "aster_assets", "aster_shadow_assets", "aster_kline_assets",
                     "hl_kline_assets",
                     mode="before")
    @classmethod
    def _universe_is_code_only(cls, v, info):
        # .env is for secrets, not universe config (issue #17; regression
        # 2026-07-28 when a stale ASSETS= line resurrected delisted BASED-USD).
        # Any env-supplied universe is discarded — the code list is the only
        # source of truth.
        return cls.model_fields[info.field_name].default

    # ── Asset category classification ────────────────────────────────────────────
    MACRO_SYNTHETIC_ASSETS: List[str] = []  # Removed — no index products in universe
    COMMODITY_ASSETS: List[str] = [
        "XAUT-USD",    # Gold
        # SILVER-USD removed 2026-10-10 Governor order: 0/9, −$39.18, p≈0.02
        "BRENTOIL-USD",  # Brent crude — 2026-11-20 Governor add
    ]
    MAG7_STOCK_ASSETS: List[str] = []  # Removed — not listed on SoDEX perps

    # Assets that use their OWN price structure for HTF bias.
    # BTC HTF direction is irrelevant for gold/oil/equities — they move on different macro drivers.
    # The HTF counter-trend gate is skipped entirely for these symbols.
    TRADFI_ASSETS: List[str] = [
        "AMD-USD", "DRAM-USD",  # 2026-09-22 Governor adds
        "MSTR-USD",             # 2026-09-26 Governor add — BTC-proxy equity
        "XAUT-USD",       # Gold — inverse to BTC during risk-off
        "CL-USD",         # Crude Oil — geopolitical/supply driven
        "COPPER-USD",     # Copper — industrial demand signal
        "USTECH100-USD",  # Nasdaq 100 — tech macro regime proxy
        "TSM-USD",        # Taiwan Semi — AI chip cycle
        "ORCL-USD",       # Oracle — AI cloud
        "NVDA-USD",       # Nvidia — AI hardware
        "MSFT-USD",       # Microsoft — AI/cloud
        "AAPL-USD",       # Apple — consumer cycle
        "AMZN-USD",       # Amazon — cloud/consumer
        "GOOGL-USD",      # Google — AI/search
        "META-USD",       # Meta — digital advertising
        "TSLA-USD",       # Tesla — EV cycle
        "SPCX-USD",       # S&P 500 — broad market index
        "HOOD-USD", "LITE-USD", "SMCI-USD",
        "SAMSUNG-USD", "SKHX-USD", "UNITREE-USD",
        # 2026-11-10 mover-universe surgical
        "SNDK-USD", "MU-USD", "INTC-USD",
        "NBIS-USD", "MRVL-USD", "ZHIPU-USD",
        # 2026-11-20 Governor adds
        "BRENTOIL-USD", "KORU-USD", "ANT-USD",
    ]
    TIER_A_ASSETS: List[str] = [
        "BTC-USD", "ETH-USD", "SOL-USD", "BNB-USD",
    ]
    TIER_B_ASSETS: List[str] = [
        "XAUT-USD",
        "AVAX-USD", "LINK-USD", "SUI-USD",
        "ARB-USD", "OP-USD", "NEAR-USD",
        "1000PEPE-USD",
        "XRP-USD", "DOGE-USD", "HBAR-USD",
        "TRUMP-USD",
        "CRCL-USD", "COIN-USD",
        "LTC-USD",
        "CL-USD", "COPPER-USD", "TSM-USD", "ORCL-USD",
        "HOOD-USD", "LITE-USD", "SMCI-USD",
        "SAMSUNG-USD", "SKHX-USD", "UNITREE-USD",
        "AMD-USD", "DRAM-USD",
        "MSTR-USD",
        "SNDK-USD", "MU-USD", "INTC-USD",
        "NBIS-USD", "MRVL-USD", "ZHIPU-USD",
        # 2026-11-20 Governor adds
        "BRENTOIL-USD", "KORU-USD", "ANT-USD",
    ]

    def get_asset_category(self, symbol: str) -> str:
        if symbol in self.MACRO_SYNTHETIC_ASSETS:
            return "macro_synthetic"
        if symbol in self.COMMODITY_ASSETS:
            return "commodity"
        if symbol in self.MAG7_STOCK_ASSETS:
            return "mag7_stock"
        if symbol in self.TIER_A_ASSETS:
            return "crypto_large"
        if symbol in self.TIER_B_ASSETS:
            return "crypto_mid"
        return "crypto_mid"

    ASSET_CONFIG: Dict[str, Dict[str, Any]] = {
        # ── Crypto large-cap ──────────────────────────────────────────────────
        "BTC-USD":  {
            "tick_size": 1,
            "min_size": 0.00001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "large_cap",
            "market_hours": "24h"
        },
        "ETH-USD":  {
            "tick_size": 0.1,
            "min_size": 0.0001,
            "max_leverage": 8,
            "preferred_leverage": 7,
            "category": "large_cap",
            "market_hours": "24h"
        },
        "SOL-USD":  {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 8,
            "preferred_leverage": 7,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "BNB-USD":  {
            "tick_size": 0.1,
            "min_size": 0.001,
            "max_leverage": 8,
            "category": "cex_ecosystem",
            "market_hours": "24h"
        },
        # ── Crypto mid-cap ────────────────────────────────────────────────────
        "LINK-USD": {
            "tick_size": 0.001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "defi_infra",
            "market_hours": "24h"
        },
        "AVAX-USD": {
            "tick_size": 0.001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "SUI-USD":  {
            "tick_size": 0.0001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "ARB-USD":  {
            "tick_size": 0.00001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "l2",
            "market_hours": "24h"
        },
        "OP-USD":   {
            "tick_size": 0.00001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "l2",
            "market_hours": "24h"
        },
        "NEAR-USD": {
            "tick_size": 0.0001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        # ── Commodities ───────────────────────────────────────────────────────
        "XAUT-USD": {
            "tick_size": 0.1,
            "min_size": 0.0001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "commodity",
            "market_hours": "24h"
        },
        # ── Meme / high vol ───────────────────────────────────────────────────
        "1000PEPE-USD": {
            "tick_size": 0.000001,
            "min_size": 100,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        # ── Legacy L1 ─────────────────────────────────────────────────────────
        "LTC-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "crypto",
            "market_hours": "24h"
        },
        # ── High-vol alts / meme ──────────────────────────────────────────────
        "XRP-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "TRUMP-USD": {
            "tick_size": 0.0001,
            "min_size": 0.01,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "BASED-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "CRCL-USD": {
            "tick_size": 0.001,
            "min_size": 0.001,
            "max_leverage": 8,
            "preferred_leverage": 7,
            "category": "crypto",
            "market_hours": "24h"
        },
        "COIN-USD": {
            "tick_size": 0.001,
            "min_size": 0.001,
            "max_leverage": 8,
            "preferred_leverage": 7,
            "category": "crypto",
            "market_hours": "24h"
        },
        "HOOD-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "LITE-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "SMCI-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "SAMSUNG-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "SKHX-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "UNITREE-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "AMD-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "DRAM-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        # 2026-11-10 mover-universe surgical — live SoDEX tick/step; lev ≤8.
        "SNDK-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "MU-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "INTC-USD": {
            "tick_size": 0.001,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "NBIS-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "MRVL-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "ZHIPU-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        # 2026-09-26: MSTR — high-vol single-name (leveraged BTC proxy),
        # UNITREE/DRAM leverage class (5/5), NOT the 7/7 mega-cap class.
        "MSTR-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "DOGE-USD": {
            "tick_size": 1,
            "min_size": 1,
            "max_leverage": 8,
            "preferred_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "HBAR-USD": {
            "tick_size": 1,
            "min_size": 1,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        # ── Binary event / macro (SoDEX-only) ────────────────────────────────
        # Tick/step sizes are best-estimates — verify against SoDEX /markets/symbols on first run.
        "CL-USD": {
            "tick_size": 0.001,   # live API confirmed (sodex_client: 0.001)
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "commodity",
            "market_hours": "24h"
        },
        "COPPER-USD": {
            "tick_size": 0.0001,  # live API confirmed (sodex_client: 0.0001)
            "min_size": 0.01,
            "max_leverage": 7,
            "preferred_leverage": 5,
            "category": "commodity",
            "market_hours": "24h"
        },
        # SILVER-USD ASSET_CONFIG removed 2026-10-10 Governor order (0/9,
        # −$39.18, p≈0.02). No open position at removal — nothing to manage.
        # 2026-11-20 Governor adds — venue-verified (markets/symbols probe):
        # BRENTOIL id 100 (20x venue, capped 7 like CL), KORU id 101 (10x
        # venue, capped 7 equity class), ANT id 106 (10x venue, capped 5
        # pre-IPO thin-book class — ZHIPU doctrine).
        "BRENTOIL-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "commodity",
            "market_hours": "24h"
        },
        "KORU-USD": {
            "tick_size": 0.01,
            "min_size": 0.1,
            "max_leverage": 7,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "ANT-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "TSM-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "ORCL-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "NVDA-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "MSFT-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "AAPL-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "AMZN-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 7,
            "preferred_leverage": 7,
            "category": "equity",
            "market_hours": "24h"
        },
        "GOOGL-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "META-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "TSLA-USD": {
            "tick_size": 0.01,
            "min_size": 0.001,
            "max_leverage": 5,
            "preferred_leverage": 5,
            "category": "equity",
            "market_hours": "24h"
        },
        "USTECH100-USD": {
            "tick_size": 0.1,
            "min_size": 0.0001,
            "max_leverage": 8,
            "preferred_leverage": 5,
            "category": "equity_index",
            "market_hours": "24h"
        },
        "SPCX-USD": {
            "tick_size": 0.1,
            "min_size": 0.0001,
            "max_leverage": 8,
            "preferred_leverage": 8,
            "category": "equity_index",
            "market_hours": "24h"
        },
        # ── SSI signal tokens (read-only price feeds — no perp, not tradeable) ──
        "MAG7SSI-USD": {
            "tick_size": 0.0001,
            "min_size": 1.0,
            "max_leverage": 1,
            "category": "index_tech",
            "market_hours": "24h",
            "tradeable": False,         # ← execution layer skips this asset
            "spot_ws_symbol": "MAG7SSI_USDC",
        },
        "DEFISSI-USD": {
            "tick_size": 0.0001,
            "min_size": 1.0,
            "max_leverage": 1,
            "category": "index_defi",
            "market_hours": "24h",
            "tradeable": False,
            "spot_ws_symbol": "DEFISSI_USDC",
        },
        "MEMESSI-USD": {
            "tick_size": 0.0001,
            "min_size": 1.0,
            "max_leverage": 1,
            "category": "index_meme",
            "market_hours": "24h",
            "tradeable": False,
            "spot_ws_symbol": "MEMESSI_USDC",
        },
        "USSI-USD": {
            "tick_size": 0.0001,
            "min_size": 1.0,
            "max_leverage": 1,
            "category": "index_equity",
            "market_hours": "24h",
            "tradeable": False,
            "spot_ws_symbol": "USSI_USDC",
        },
        # ── Bybit-venue symbols (execution/venue.py routes these to BybitClient) ──
        # NOT in config.assets — activation happens by appending to bybit_assets
        # once keys are live. Registered here so category/risk classification works
        # from day 1. Trade only on Bybit (no SoDEX perp exists for these).
        # Seed set selected 2026-07-30 against live Bybit turnover/OI:
        # HYPE $189M, UNI $60M, ADA $54M, ONDO $41M, ENA $33M, KAITO $26M,
        # TAO $18M, WIF $13M 24h turnover — all deep enough for clean signals.
        "HYPE-USD": {
            "tick_size": 0.001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "cex_ecosystem",
            "market_hours": "24h"
        },
        "ADA-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "UNI-USD": {
            "tick_size": 0.001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "defi_infra",
            "market_hours": "24h"
        },
        "ONDO-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "defi_infra",
            "market_hours": "24h"
        },
        "TAO-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "ENA-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "defi_infra",
            "market_hours": "24h"
        },
        "KAITO-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "crypto",
            "market_hours": "24h"
        },
        "WIF-USD": {
            "tick_size": 0.00001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        # Extended bench (added 2026-07-30) — ZEC $48M turnover/$69M OI leads.
        "ZEC-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 5,
            "category": "crypto",
            "market_hours": "24h"
        },
        "VIRTUAL-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "crypto",
            "market_hours": "24h"
        },
        "AAVE-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 5,
            "category": "defi_infra",
            "market_hours": "24h"
        },
        "1000BONK-USD": {
            "tick_size": 0.000001,
            "min_size": 100,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "SEI-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "PENGU-USD": {
            "tick_size": 0.000001,
            "min_size": 10,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        # Operator list 2026-07-30 (TRIA/SPACE rejected: <$1M turnover).
        "INJ-USD": {
            "tick_size": 0.001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "TIA-USD": {
            "tick_size": 0.0001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "APT-USD": {
            "tick_size": 0.0001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        # ── Aster-expansion incubation universe (2026-08-15) ──────────────
        # Registered so category/risk classification works during incubation.
        # Authoritative specs come from Aster exchangeInfo at boot (spec
        # sync); these mirror the Bybit-entry pattern for signal-side math.
        "TRX-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "large_cap",
            "market_hours": "24h"
        },
        "BCH-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 5,
            "category": "large_cap",
            "market_hours": "24h"
        },
        # 2026-09-30 Governor add — SoDEX probe specs (tick/step 0.01,
        # venue maxLev 10); 5x mirrors the BCH/TRX incubation pattern.
        "QNT-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 5,
            "category": "large_cap",
            "market_hours": "24h"
        },
        "XLM-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "large_cap",
            "market_hours": "24h"
        },
        "FARTCOIN-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "VELVET-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "defi_infra",
            "market_hours": "24h"
        },
        "AKE-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "CYS-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "defi_infra",
            "market_hours": "24h"
        },
        "ASTER-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "cex_ecosystem",
            "market_hours": "24h"
        },
        "ACE-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "MUBARAK-USD": {
            "tick_size": 0.00001,
            "min_size": 10,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "DOS-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "SNXX-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "HEMI-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "defi",
            "market_hours": "24h"
        },
        "AIO-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "ARIA-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        # ── 2026-08-21 expansion (Aster + Bybit dual-verified) ──────────────
        "WLD-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "BOME-USD": {
            "tick_size": 0.000001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "ICP-USD": {
            "tick_size": 0.001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "XMR-USD": {
            "tick_size": 0.01,
            "min_size": 0.01,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "ORDI-USD": {
            "tick_size": 0.001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "WLFI-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "defi_infra",
            "market_hours": "24h"
        },
        "LIT-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "cex_ecosystem",
            "market_hours": "24h"
        },
        "PAXG-USD": {
            "tick_size": 0.1,
            "min_size": 0.001,
            "max_leverage": 5,
            "category": "commodity",
            "market_hours": "24h"
        },
        # 2026-09-05 Saturday-mover expansion (see config.assets comment)
        "FLOCK-USD": {
            "tick_size": 0.00001,
            "min_size": 10,
            "max_leverage": 5,
            "category": "defi_infra",
            "market_hours": "24h"
        },
        "FF-USD": {
            "tick_size": 0.0001,
            "min_size": 1,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "TRIA-USD": {
            "tick_size": 0.0000001,
            "min_size": 100,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "NOM-USD": {
            "tick_size": 0.000001,
            "min_size": 100,
            "max_leverage": 5,
            "category": "meme",
            "market_hours": "24h"
        },
        "ZEN-USD": {
            "tick_size": 0.001,
            "min_size": 0.1,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
        "ICX-USD": {
            "tick_size": 0.00001,
            "min_size": 10,
            "max_leverage": 5,
            "category": "alt_l1",
            "market_hours": "24h"
        },
    }

    # ── Bybit venue (execution/bybit_client.py + execution/venue.py) ──────────
    # Symbol-partition routing: bybit_assets trade on Bybit, everything else on
    # SoDEX. Defaults are INERT — enabled=False and empty bybit_assets mean the
    # dispatch resolves every call to the SoDEX client (zero behavior change).
    # Keys go in .env (secrets), never here. MAINNET ONLY — no testnet path.
    bybit_enabled: bool = False
    bybit_api_key: str = ""
    bybit_api_secret: str = ""
    # Endpoint switch — .env flips this one flag (BYBIT_TESTNET=true/false).
    # Keys must match the environment: testnet keys are created at
    # testnet.bybit.com, mainnet keys at bybit.com — they are NOT interchangeable.
    bybit_testnet: bool = False
    # Symbols routed to Bybit. Activation list — venue.py assigns these to the
    # BybitClient at boot; everything else stays on SoDEX. Env overrides are
    # NOT honored for universe config (issue #17) — code-only like config.assets.
    bybit_assets: list[str] = [
        # 2026-10-30 Governor order: HYPE moved BACK to SoDEX (venue lists it,
        # symbol ID 12, verified live in symbol_ids_loaded) — see
        # _SYMBOL_ID_FALLBACK in main.py for the cached ID.
        "ADA-USD", "UNI-USD", "ONDO-USD", "TAO-USD", "ENA-USD",
        "KAITO-USD", "WIF-USD", "ZEC-USD", "VIRTUAL-USD", "AAVE-USD",
        "1000BONK-USD", "SEI-USD", "PENGU-USD", "INJ-USD", "TIA-USD", "APT-USD",
        # 2026-09-05 DATA-PLANE INCUBATION (operator + CEO staged endorsement):
        # NOT a Bybit-execution add — bybit_enabled=False, so these resolve to
        # SoDEX, hold no SoDEX ID, and their approved signals die at
        # order_blocked_no_symbol_id while the shadow journal scores them
        # under gate "no_venue". WARNING: flipping bybit_enabled=true would
        # route these to LIVE Bybit execution — re-vet before any such flip.
        # Graduation path: the universe-requalification loop promotes to
        # aster_assets on liquidity evidence (TRIA/NOM/ZEN are Aster TRADING
        # below the volume bar; ICX has no Aster listing).
        "TRIA-USD", "NOM-USD", "ZEN-USD", "ICX-USD",
    ]
    # Live-day-1 sizing: pct-of-venue-equity so the chain works at $50 and
    # scales linearly as balance grows. margin = equity * bybit_margin_pct,
    # notional = margin * leverage (5x default; hard clamp 10x).
    # $100 equity → $10 margin → $50 notional per trade; 5 slots → ≤50%
    # margin utilization (operator-capped venue, withdrawals disabled).
    # Swing + scalp both supported: native position-level stops and GTC
    # reduce-only TPs persist across restarts (swing), taker entries and
    # software-stop/time-stop paths dispatch by symbol (scalp).
    bybit_margin_pct: float = 0.10
    bybit_leverage: int = 5
    bybit_max_leverage: int = 10
    bybit_max_positions: int = 5             # concurrent Bybit position cap
    # Chancellor venue partition: sleeve halts ITSELF at 30% sleeve drawdown
    # (≈5.6% of combined equity at $100/$533) so a Bybit bleed can never
    # reach the 8% kingdom veto. SoDEX operation unaffected. Session-scoped
    # (restart resets the baseline; top-ups lift equity back above the halt).
    bybit_sleeve_halt_dd_pct: float = 0.30
    # Bybit V5 linear taker/maker fee rates (fraction, not bps) — used for cost
    # accounting; SoDEX rates stay untouched.
    bybit_taker_fee: float = 0.00055
    bybit_maker_fee: float = 0.0002
    # ── Hedge mandate P1 (2026-09-19 Governor-approved hedge venue) ──────────
    # Hedge-mode order marking: when True, orders carry positionIdx 1 (Buy/long
    # position side) or 2 (Sell/short side) so the account can hold BOTH
    # directions on a symbol simultaneously — the precondition for the hedge
    # mandate. False = legacy one-way marking (positionIdx 0, byte-identical
    # payloads). The account itself must be in hedge mode — detect_position_mode
    # reads it via /v5/position/list and warns loud on mismatch; the client
    # never flips the account (mode flips are Governor-lane ops at a flat
    # book). The client remains INERT:
    # bybit_enabled stays False until the Governor arms the venue.
    bybit_hedge_mode: bool = False
    # Exchange-side trailing stop (POST /v5/position/trading-stop trailingStop,
    # ABSOLUTE price distance). Only meaningful when bybit_hedge_mode is on —
    # a hedge leg runs under a native trail that survives restarts while the
    # software stack manages the primary leg. Default True so arming the hedge
    # path is a one-flag flip; inert while bybit_enabled is False.
    bybit_native_trailing_enabled: bool = True
    # Hedge sub-account (2026-09-19 Governor directive): a dedicated Bybit
    # SUB-ACCOUNT carries the hedge book — isolated margin (a hedge
    # liquidation can never cascade), independent per-UID rate budget, and
    # the account balance IS the structural S_max backstop beneath the
    # brain's entry-gate S_max. Keys live in .env only (never git). Empty =
    # the hedge wrapper binds the legacy single client bit-for-bit.
    bybit_hedge_api_key: str = ""
    bybit_hedge_api_secret: str = ""
    hedge_account_low_margin_usd: float = 30.0   # alert floor; top-up is Governor-manual

    # ── Aster venue (execution/aster_client.py + data/aster_feed.py) ─────────
    # Second execution venue (Binance-protocol). Hooks SoDEX lacks: $1 min
    # notional (kills issue #14 dust class), maker fee 0% on ALL contracts,
    # native STOP_MARKET/TP_MARKET/TRAILING_STOP_MARKET on MARK_PRICE (issue
    # #10), hedge mode (dual positionSide), auto-cancel-all dead-man switch,
    # ADL quantile endpoint (issue #8). Defaults INERT: enabled=False + empty
    # aster_assets → every dispatch resolves exactly as before. Keys in .env
    # (ASTER_API_KEY / ASTER_API_SECRET), never here. MAINNET ONLY.
    aster_enabled: bool = False
    aster_api_key: str = ""
    aster_api_secret: str = ""
    # Third execution venue (Robinhood Chain mainnet beta, docs+live API
    # verified 2026-10-15). Hooks SoDEX lacks: maker fee 0% base tier (SoDEX
    # 0.012% — BTC churn $70.18/30d → $0; BETA taker 0.0225% is promo,
    # post-beta 0.045% > SoDEX 0.04% → maker-only thesis), $5 min notional,
    # 68 markets incl. 34 equity + 8 ETF perps trading 24/7 under the band
    # clock (no session force-close), 10 isolated subaccounts, dead man's
    # switch (scheduleCancel), batch orders 100/req. Enabled per Governor
    # 2026-10-16 ("ensure arcus enabled is true"); empty address/keys still
    # fail closed everywhere. Keys in .env
    # (ARCUS_API_KEY / ARCUS_SIGNING_KEY / ARCUS_ADDRESS), never here.
    arcus_enabled: bool = True
    arcus_api_key: str = ""
    arcus_signing_key: str = ""
    arcus_address: str = ""           # master ETH address (public, not secret)
    arcus_account_index: int = 0      # default subaccount; sleeves use others
    # NET-NEW Arcus RWA names (SoPoints doctrine; grep-verified absent from
    # config.assets 2026-10-15; NVDA/ENA/NEAR excluded — SoDEX/Aster
    # collision, Governor venue-dedup decision pending).
    # 2026-10-24 Governor order ("expand arcus list … arcus execution starts
    # today") reconciled against his same-day universe paste (16:11Z):
    # Arcus-only crypto joins the scalper universe ONLY where the paste keeps
    # an execution tier — PUMP (tier 3 hyro_zone, $1.04M) and W (tier 3
    # warning: −3.05e-5 funding, $44K vol). LIT was pulled at first boot:
    # it lives in config.assets (:293, Aster-cluster) so the NET-NEW guard
    # dropped it (arcus_symbols_existing_universe) — venue-dedup + fee-pause
    # keep it on the default route. Paste SKIP list (DYDX/CASHCAT/STRK/
    # USELESS/WLFI/PONS/KBONK-alias/FARTCOIN/PENGU — "too thin or no signal
    # structure") stays OUT; WLFI is ALSO a config.assets member (:292).
    # Fee regime: tier-0 maker 0.015%/taker 0.045% (beta promo ENDED).
    arcus_assets: list = ["SPY-USD", "GLD-USD", "USO-USD"] + [
        "PUMP-USD", "W-USD",
    ] + [
        # 2026-11-01 stock migration (Governor order — 24/7 venue, weekend
        # close must not bind): the SoDEX equity cohort moves to Arcus.
        # Arcus-listing-verified; TSM/LITE/SMCI/SAMSUNG/UNITREE stay SoDEX
        # (not Arcus-listed), USTECH100/SKHX stay SoDEX (active).
        # 2026-11-10: AMD restored to config.assets for prop surplus emit
        # (Arcus-only had 0 signal_ready/outbox); sibling owns Arcus-dark
        # → HL/Variational marks plane for remaining Arcus equities.
        "META-USD", "TSLA-USD", "NVDA-USD", "ORCL-USD",
        "MSFT-USD", "AAPL-USD", "AMZN-USD", "GOOGL-USD", "HOOD-USD",
        "COIN-USD", "CRCL-USD", "MSTR-USD", "SPCX-USD",
    ]
    arcus_margin_pct: float = 0.10    # sleeve margin ceiling per bracket
    arcus_max_leverage: int = 15      # Governor 2026-10-15 (was 10); venue 40-50x
    arcus_max_positions: int = 5      # sleeve-level concurrent cap
    arcus_sleeve_halt_dd_pct: float = 0.30  # Chancellor venue partition idiom
    arcus_deadman_enabled: bool = True    # DMS heartbeat loop (orders-only)
    arcus_deadman_seconds: float = 120.0  # deadline horizon (venue: 5s–5min)
    arcus_feed_enabled: bool = True     # Governor 2026-10-16; WS plane kill switch (data/arcus_feed)
    # Subaccount routing table (10 isolated subaccounts per wallet, gasless
    # internal transfers). Format "SA0:rwa,SA1:crypto,SA2:carry,SA3:sandbox" —
    # parsed by the arcus_subaccounts property into {label: account_index}.
    # Consumed by later sleeves (scalper/carry); default empty = inert.
    arcus_subaccount_map: str = ""
    # Arcus scalper (intelligence/arcus_scalper.py, Governor live-from-birth
    # order 2026-10-15). KILL LAYERING: this switch is the outermost gate, but
    # the loop is additionally inert while arcus_enabled/arcus_feed_enabled
    # stay False and while the client fails closed without keys — three
    # independent layers, any one of them standing the sleeve down. False =
    # pre-scalper system bit-for-bit (loop never constructs registry/brain).
    arcus_scalper_enabled: bool = True
    arcus_scalp_risk_usd: float = 2.0      # per-trade stop risk budget
    # Governor 2026-11-02: "arcus should be able to keep up to 13 concurrent
    # trades as its doing now" — was 3.
    arcus_scalp_max_concurrent: int = 13   # sleeve-level concurrent scalp cap
    # Fill-confirmed entry (2026-11-02 Leg A): a resting PostOnly is NOT a
    # position — the track opens when the venue shows the fill; the resting
    # order is cancelled at this age and whatever actually filled is adopted.
    arcus_scalp_entry_fill_timeout_s: float = 20.0
    # Fee-aware floor rungs (Leg D): post-promo tier-0 round-trip fee
    # (maker 1.5 + taker 4.5 bps, Arcus fee flip 2026-10-24) — raw-tick rungs
    # priced the floor BELOW the fee and manufactured sub-fee scratches.
    arcus_scalp_fee_roundtrip_bps: float = 6.0
    # Take-profit basket (Governor 2026-11-02: "the take profit basket and
    # harvest should be able to harvest with this kind of trades"): when the
    # aggregate scalp-book uPnL net of fees covers the book-ROE target and
    # clears the dust guard, bank the green legs at market.
    arcus_scalp_basket_enabled: bool = True
    arcus_scalp_basket_target_roe_pct: float = 6.0
    arcus_scalp_basket_min_profit_usd: float = 1.0
    arcus_scalp_basket_cooloff_s: float = 300.0
    # Pyramid adds (Governor 2026-11-02: "as well as the pyramid"): armed only
    # after the fee-adjusted first rung is proven, sized off the BASE qty,
    # joined at the touch as a maker, folded through the entry-pending plane.
    arcus_scalp_pyramid_enabled: bool = True
    arcus_scalp_pyramid_add_frac: float = 0.5
    arcus_scalp_pyramid_max_adds: int = 1
    # Profit-floor ladder (Governor 2026-10-29: SoDEX-style profit-taking
    # rungs on the scalp's peak_fav MFE plane). False = flat breakeven
    # floor only (rung zero), exits still at market.
    arcus_scalp_floor_rungs_enabled: bool = True
    # Native venue TPSL (Governor 2026-11-03 P0 — "trades are currently
    # naked"): after every confirmed fill the loop arms a positionTpsl pair
    # via batchPlaceOrders — SL MARKET/IOC + TP LIMIT/GTT at tp_r_mult × the
    # stop distance, quantity "0" (engine resizes to the FULL position at
    # trigger — pyramid adds are covered without re-sizing; zero position
    # self-cancels the legs). The venue, not the loop, owns protection from
    # here — book staleness can no longer freeze stops. False = pre-TPSL
    # bit-for-bit (software exits only, target stays None).
    arcus_native_tpsl_enabled: bool = True
    arcus_tpsl_tp_r_mult: float = 2.0       # TP distance = mult × |entry−stop|
    arcus_tpsl_adopt_stop_pct: float = 0.004  # synthesized stop, boot-adopted naked legs
    # Foreign-flow firewall (2026-11-01 PUMP/W spam class, Governor order
    # "fix and deploy"): netting heals park the symbol 1h and entries are
    # refused while the venue nets a position the scalp registry never
    # opened — operator manual flow shares this netting account, and
    # entering against it makes every reduce-only exit reject
    # (REDUCE_ONLY_WOULD_INCREASE, ~48k lines/8.7h on 2026-10-31→11-01).
    # False = pre-firewall bit-for-bit (heal books scratch, no entry guard).
    arcus_scalp_foreign_firewall_enabled: bool = True
    # Arcus positions are scalp-registry owned — the reconciler must never
    # adopt them into the netting PositionManager. False = legacy adopt.
    arcus_reconcile_handoff_enabled: bool = True
    # Churn guards (2026-11-04 PUMP census: 36 stop-losses/day, scratch/win
    # interleave reset the 5-consecutive-loss park so it never engaged;
    # stop→re-entry gaps of 2-8s machine-gunned the same noise band).
    # Rolling hourly loss budget + post-loss re-entry floor + flip-flop
    # block, all enforced inside ScalpRegistry.can_open (single entry
    # chokepoint). False = pre-guard bit-for-bit.
    arcus_scalp_churn_guards_enabled: bool = True
    arcus_scalp_hourly_loss_budget: int = 3     # 0 = budget leg off
    arcus_scalp_hourly_loss_window_s: float = 3600.0
    arcus_scalp_post_loss_reentry_s: float = 180.0   # 0 = floor off
    arcus_scalp_flip_block_s: float = 900.0     # 0 = flip guard off
    # Equity-cohort re-arm (Governor 2026-11-04: "trades are right for tsla
    # spcx and coin mostly"): symbol-scoped whitelist at the can_open
    # chokepoint — only the cohort trades; PUMP/USO/MSTR/HOOD/W and every
    # other Arcus symbol are refused (3d fills truth: SPCX only positive,
    # TSLA/COIN least-bad, PUMP/USO worst). Empty string = all symbols
    # (legacy bit-for-bit, the kill switch).
    arcus_scalp_whitelist: str = "TSLA-USD,SPCX-USD,COIN-USD,NVDA-USD,AMD-USD"
    # Stop floor beyond the fee-tick death band (2026-11-03 postmortem:
    # ~0.1% pads vs 6bps roundtrip fee → stop-outs 1-60s after entry, 467
    # stop exits in the census). Widen-only floor on the verdict stop
    # distance, applied before sizing — constant risk_usd means a wider
    # stop shrinks the notional, never the risk. 0.0 = legacy pads
    # bit-for-bit.
    arcus_scalp_stop_floor_pct: float = 0.30
    # TP1-as-signal brain (intelligence/tp1_signal.py, Governor axiom stack
    # 2026-10-24, spliced 2026-10-29). A confirmed TP1 fires the funding gate
    # (A1), computes retrace targets (A2), writes a landmark record (A7) and
    # drives the lifecycle state machine (A8). tp1_signal_enabled False =
    # pre-module bit-for-bit. tp1_pyramid_resting_enabled gates the LIVE
    # resting L1/L2 pyramid limits (verdict=pyramid only); False = observe-
    # only (verdict/targets/landmark still logged). The A6 lower-limit entry
    # ladder ships STAGED/dark by design — tp1_lower_limit_ladder_enabled
    # stays False until a Governor order arms it.
    tp1_signal_enabled: bool = True
    tp1_pyramid_resting_enabled: bool = True
    tp1_l1_ttl_s: float = 3600.0          # resting L1 older than this → cancel + EXHAUSTED
    tp1_lower_limit_ladder_enabled: bool = False
    # SoSoValue market-data API (2026-08-29) — institutional flow gauge.
    # Key from env (SOSOVALUE_API_KEY), demo plan 10k calls/mo 10rpm — the
    # feed spends ~6/day by design (ETF flows are daily-cadence data).
    sosovalue_api_key: str = ""
    sosovalue_enabled: bool = True
    sosovalue_symbols: list = ["BTC", "ETH", "SOL"]
    # 2026-10-10 upgrades (Governor order, data-plane wave 1). Premium/NAV:
    # the endpoint is NOT served on the demo plan (18 candidate paths 404,
    # probed live 2026-10-10) — the fetch is a daily single-call probe at
    # sosovalue_premium_path that skips gracefully on 404/403 and logs
    # sosovalue_etf_premium_unsupported; flip the path knob when the real
    # endpoint is confirmed. News: /news verified live on the demo plan,
    # 1 call/day, log-only digest.
    sosovalue_premium_enabled: bool = True
    sosovalue_premium_path: str = "/etfs/premium-discount"
    sosovalue_news_enabled: bool = True
    # TheBitGuard ETF snapshot (2026-10-17, Governor directive — SoSoValue
    # Cloudflare-dark since 2026-10-13): no key, Farside-sourced daily flows
    # for BTC+ETH, ~6h cadence. PRIMARY plane in the _etf_flow freshest-wins
    # fallback chain; SoSoValue stays as the fallback (auto-recovers if its
    # API heals). False = pre-module system bit-for-bit (SoSoValue only).
    bitguard_etf_enabled: bool = True
    bitguard_etf_url: str = "https://api.thebitguard.com/api/public/etf/snapshot"
    bitguard_etf_min_interval_s: float = 10800.0   # source refreshes ~6h
    # Token-unlock data plane (2026-10-10, Governor order): the writer for
    # logs/catalyst_events.json token_unlock rows (source DeFiLlama
    # emissionsIndex — free, no key, verified). Shadow tags only; ZERO live
    # gating. False = pre-module system bit-for-bit (store stays hand-seeded).
    unlock_feed_enabled: bool = True
    unlock_feed_horizon_days: float = 45.0   # rows written to the catalyst store
    unlock_shadow_horizon_days: float = 14.0 # shadow-tag look-ahead window
    unlock_shadow_min_pct_supply: float = 1.0  # % of circulating supply floor
    unlock_pressure_shadow_enabled: bool = True  # cohort tags only, never gates
    unlock_dilution_gate_enabled: bool = True  # False = pre-gate bit-for-bit
    unlock_dilution_window_hours: float = 72.0  # forward cliff window
    unlock_dilution_min_pct_supply: float = 0.5  # % circulating materiality floor
    # Consumer kill switches (2026-08-29). False = pre-SoSoValue system
    # bit-for-bit. Defaults ON per operator directive (sharper offense);
    # every consumer is bounded and shadow-scored from birth.
    etf_flow_sizing_enabled: bool = True      # ±10% size tilt, majors only
    etf_aftermath_haircut_enabled: bool = True  # opposed-tide ×0.5 on cascades
    etf_tide_veto_enabled: bool = True  # opposed-tide entries blocked (journal: WR 27%)
    # Symbols routed to Aster (canonical form). Code-only like config.assets
    # (issue #17 — env universe overrides are not honored).
    # Two groups (2026-08-15):
    #   1. Migration — the 17 bybit_assets. Bybit execution is 401-dead (IP
    #      whitelist); Aster revives them. Symbols present in BOTH lists route
    #      to Aster when active (registration order wins); bybit_assets stays
    #      intact for instant revert. Boot spec-sync gates: anything Aster
    #      doesn't list is skipped with a warning and keeps its old routing.
    #   2. Expansion — 12 symbols dual-verified 2026-08-15 (Aster TRADING
    #      status + Aster 24h quoteVolume + Bybit perp for the signal-data
    #      path): TRX/BCH/XLM/FARTCOIN/VELVET/AKE/CYS/ASTER/ACE/MUBARAK/
    #      DOS/SNXX. They sit in config.assets from the incubation commit —
    #      the fetch_symbol_ids exemption keeps them in the universe with no
    #      SoDEX ID, so approved signals die at order_blocked_no_symbol_id
    #      and the shadow journal scores their counterfactual edge under
    #      gate "no_venue" BEFORE capital commits. Rejected with data: ETC
    #      ($457/day Aster), 1000SHIB (no Bybit perp), SPACE ($6K/day),
    #      COOKIE (not Aster-listed), MOODENG ($6.6K OI).
    # SoDEX-listed symbols (BTC/ETH/SOL/majors) are NOT here on purpose:
    # campaigns + SoDEX-native funding edge keep them home until router v2.
    # 2026-09-16 Governor re-arm: sleeve re-funded (~$121, deposit 06:55Z)
    # after one day of the 09-15 $0-sleeve consolidation — full inventory
    # restored from git history (03c2692^). Data planes unchanged.
    # 2026-09-23 Governor directive ("migrate all coins on sodex present on
    # aster back to sodex, leave aster native on aster"): 44 → 21. Every
    # SoDEX-listed symbol routes back to SoDEX — intersection verified LIVE
    # same-day against two independent sources: (a) SoDEX public REST
    # GET /api/v1/perps/markets/symbols (98 markets, ts 1790205284934) and
    # (b) the live bot's exchange_info_fetched id map on aria-prod-v2
    # (2026-09-23 16:45 UTC boot) — identical 24-name intersection:
    # HYPE/ADA/UNI/ONDO/ENA/WIF/ZEC/VIRTUAL/AAVE/1000BONK/PENGU/APT/TRX/BCH/
    # XLM/FARTCOIN/ASTER/DOGE/LTC/WLD/XMR/WLFI/LIT (+TAO, see below).
    # TAO-USD stays: SoDEX lists it (id 77) but status=HALT — not tradable
    # there today. Flip it back to SoDEX when the venue re-opens the book.
    # Template: 2026-09-21 remigration (02f3e6d) — the config list IS the
    # kill switch; restoring the symbols here restores Aster routing exactly.
    # No kline-plane changes: crypto alts ride the Bybit candle plane on
    # both venues (XRP/1000PEPE/SUI/AVAX/LINK/NEAR precedent).
    aster_assets: list[str] = [
        "TAO-USD",
        "KAITO-USD", "SEI-USD", "INJ-USD", "TIA-USD",
        "VELVET-USD", "AKE-USD", "CYS-USD",
        "ACE-USD", "MUBARAK-USD", "DOS-USD", "SNXX-USD",
        "HEMI-USD", "AIO-USD", "ARIA-USD",
        "BOME-USD", "ICP-USD", "ORDI-USD",
        "PAXG-USD",
        "FLOCK-USD", "FF-USD",
    ]
    # Shadow-dual (2026-08-16): SoDEX keeps LIVE routing for these — this list
    # is NEVER passed to venue.assign_symbols. It only (a) unions into the
    # Aster WS feed symbols + spec sync so mark/book data flows, and (b) arms
    # fill-time venue snapshots (shadow_journal.record_venue_snapshot) and the
    # router v2 shadow scorer. Zero margin, zero routing change.
    aster_shadow_assets: list[str] = [
        "BTC-USD", "ETH-USD", "SOL-USD",
    ]
    # Aster-owned candles (2026-08-18): aster-routed TradFi symbols whose old
    # candle source (Yahoo GC=F/CL=F 1m) lags ~10 min overnight → the 90s
    # interpreter staleness guard vetoed every signal (23.7k signal_stale_data).
    # These symbols get kline_1m from the execution venue itself (AsterFeed
    # writes candle_buffers + CANDLE_CLOSED; tradfi_feed yields their candles).
    # 2026-09-21: EMPTY — XAUT/CL migrated back to SoDEX routing (Governor
    # directive: every SoDEX-tradable alt leaves Aster); their candles moved
    # to sodex_kline_assets. List kept (never delete) for the next Aster-only
    # TradFi listing.
    aster_kline_assets: list[str] = [
    ]
    # SoDEX-owned candles (2026-08-24): same Yahoo-futures ~10-min lag defect
    # as XAUT/CL, but SILVER/COPPER have no Aster listing — the execution
    # venue's own klines are the only timely source (verified fresh, ~1-3 min
    # bar closes with real volume). SoDEX kline_1m owns candle_buffers +
    # CANDLE_CLOSED; tradfi_feed keeps polling Yahoo for the basis-divergence
    # guard but never writes their candles. The list IS the kill switch.
    # 2026-09-11 (Governor directive "migrate tradfi to sedex klines
    # immediately"): ALL remaining Yahoo-owned tradfi perps migrate. The
    # wound (overnight census): Yahoo dies at US close → signal_stale_data
    # all night (ORCL ×3,193/7d, candles 5h old) while the perps trade 24/7 —
    # months of tradfi silence was a dark data plane, not gates. Post-
    # migration the 15m ATR measures the perp's true 24/7 vol (incl. the
    # overnight moves) instead of session-only underlying vol.
    sodex_kline_assets: list[str] = [
        # SILVER-USD removed 2026-10-10 Governor order (0/9, −$39.18, p≈0.02).
        "COPPER-USD",
        "TSM-USD",
        "USTECH100-USD",
        # 2026-09-11 equity-perp expansion (same directive session): the adds
        # are kline-owned from birth. ORCL/NVDA/MSFT/AAPL/AMZN/GOOGL/META/
        # TSLA/SPCX/HOOD/COIN/CRCL migrated to Arcus 2026-11-01 (Governor
        # stock-migration order) — no SoDEX kline ownership anymore.
        "LITE-USD", "SMCI-USD",
        "SAMSUNG-USD", "SKHX-USD", "UNITREE-USD",
        # 2026-09-22: DRAM kline-owned from birth. MSTR migrated to Arcus
        # 2026-11-01. 2026-11-10: AMD restored + mover cohort SoDEX-owned.
        "DRAM-USD", "AMD-USD",
        "SNDK-USD", "MU-USD", "INTC-USD",
        "NBIS-USD", "MRVL-USD", "ZHIPU-USD",
        # 2026-09-21: XAUT/CL migrated back to SoDEX routing (Governor
        # directive) — same perp-kline ownership as the equities above;
        # ex-aster_kline_assets, Yahoo GC=F/CL=F lag defect stays dead.
        "XAUT-USD", "CL-USD",
        # 2026-11-20 Governor adds — no Bybit perp exists for any of the
        # three, so the SoDEX kline plane owns candles from birth.
        "BRENTOIL-USD", "KORU-USD", "ANT-USD",
    ]

    # Hyperliquid-owned candles (2026-11-07): the HL xyz: HIP-3 dex lists 24/7
    # equity/commodity perps (xyz:TSM, xyz:XYZ100, xyz:GOLD, ...) with real
    # underlying-scale candles — a deeper 24/7 plane than the thin SoDEX perp
    # klines. HEALTH-GATED ownership (data/hyperliquid_feed.hl_owns): while
    # the HL feed is healthy it writes these symbols' 1m buffers; HL dark →
    # SoDEX kline resumes (the list alone never darkens the plane). Boot
    # self-verify (metaAndAssetCtxs dex="xyz") stands the feed down on
    # failure, so hl_feed_enabled defaults True safely.
    # SMCI-USD deliberately ABSENT: xyz:SMCI is not listed on the HL xyz dex
    # (2026-11-07 universe probe, 143 names) — stays SoDEX-kline-owned.
    # SILVER-USD absent: universe-removed 2026-10-10.
    # Arcus-routed names (NVDA/TSLA/... absent): no candle buffers exist for
    # them post-migration (arcus store-repair 2026-10-20 created stores only).
    hl_kline_assets: list[str] = [
        "TSM-USD",
        "USTECH100-USD",
        "LITE-USD",
        "SAMSUNG-USD", "SKHX-USD", "UNITREE-USD",
        "DRAM-USD", "AMD-USD",
        "SNDK-USD", "MU-USD", "INTC-USD",
        "NBIS-USD", "MRVL-USD", "ZHIPU-USD",
        "XAUT-USD", "CL-USD",
        "COPPER-USD",
        # 2026-11-20 Governor adds — xyz:BRENTOIL/xyz:KORU/xyz:ANT all listed
        # on the HL xyz dex (147-name probe same day).
        "BRENTOIL-USD", "KORU-USD", "ANT-USD",
    ]
    hl_feed_enabled: bool = True      # env HL_FEED_ENABLED; boot self-verify gates
    # ATS-72 — expand HL xyz: candle ownership to prop-mapped equities
    # (movers + Arcus cohort) via intelligence/hl_equity_plane.py. OFF /
    # HL_EQUITY_PLANE_ENABLED=0 = legacy hl_kline_assets bit-for-bit.
    # Never routes equities onto turbo crypto (prop map → xyz: → turbo2).
    hl_equity_plane_enabled: bool = True
    # Map-only equities: prop SYMBOL_MAP xyz: but NOT SoDEX/Arcus listed
    # (#32 CBRS). Plane creates candle+mark stores, writes HL mids into
    # mark_price_stores, and rate-limits capital_block surplus emits.
    hl_map_only_assets: list[str] = ["CBRS-USD"]
    hl_map_only_surplus_enabled: bool = True
    hl_map_only_surplus_rate_s: float = 300.0

    # ── Static entry block (Governor 2026-10-10 — SILVER retired) ─────────────
    # Evidence: 30d n=9, 0/9 wins, −$39.18, binomial p≈0.02 vs 35% base WR;
    # Governor exercised discretion and ordered removal. NEW ENTRIES ONLY.
    # 2026-10-10 (same-day Governor order, book verified SILVER-flat):
    # FULL UNIVERSE REMOVAL executed — SILVER struck from assets, step-sizes,
    # min-stop, COMMODITY/TRADFI lists, ASSET_CONFIG, sodex_kline_assets
    # (the earlier entry-guard-only stance was keyed on adoption safety with
    # a live position; uncontaminated removal is now safe). This list stays
    # as the belt: build_candidate refuses these symbols on every bracket
    # path (standard + both cascades share the builder), the fast-cycle
    # conveyor excludes SILVER via LEVERAGE_CAPS (symbol_ineligible), and
    # any non-assets entry path still dies here. A foreign/manual SILVER
    # position now falls to the operator firewall instead of adoption —
    # accepted by the removal order.
    entry_blocked_symbols: list[str] = ["SILVER-USD"]

    # Sizing mirrors the Bybit sleeve: margin = venue equity * aster_margin_pct,
    # notional = margin * leverage. Works at $50, scales linearly.
    # Operator directive 2026-08-20: 0.10 → 0.40 — Aster executions were the
    # day's only clean winners; size them up.
    # Operator directive 2026-08-21: 0.40 → 0.25 — ENA drawdown (-$5 on a
    # $203 sleeve) showed 40% per trade swings the sleeve too hard.
    # Operator directive 2026-08-24: 0.25 → 0.50 — 3× capital step-up with
    # base_trade_usd 200→600; ~15% book margin per trade, 3-loss streak ≈ −9%.
    # Operator directive 2026-08-26: 0.50 → 0.80 — with risk-parity sizing live
    # the stop distance (not the margin budget) is the risk governor; the
    # margin budget is a ceiling, and 80% of the sleeve lets high-conviction
    # tight-stop trades reach their risk-parity size (~$45 margin ≈ 0.7% sleeve
    # risk at a 1% stop on a $336 sleeve).
    # 2026-09-17 Governor order: "the money on aster can be used in full" —
    # 0.80 → 0.95; the retained 5% is purely a fee/funding buffer.
    aster_margin_pct: float = 0.95
    # Operator directive (2026-08-16): commodities/equities on Aster carry
    # HIGHER margin — their moves are slower and cleaner than alt-crypto.
    # 2026-08-20: raised 0.20 → 0.40 with the base so the tradfi tier never
    # sizes below crypto (the "tradfi ≥ base" ordering is deliberate).
    # 2026-08-24: 0.40 → 0.50 — ordering preserved at the new base.
    # 2026-08-26: 0.50 → 0.80 with the base — ordering preserved.
    aster_tradfi_margin_pct: float = 0.80
    # Fix B (2026-08-21): standard-path build_candidate sizes aster-routed
    # symbols off the sleeve's own equity (base = cap/2, cap = pct × equity
    # × lev, min = $1 exchange floor) instead of the SoDEX $200/$500/$80
    # chain. False restores the legacy SoDEX chain on Aster.
    aster_standard_path_fixed_fraction: bool = True
    # Operator directive 2026-08-29 ("9usd is not efficient margin use"):
    # 1.0-conviction base = cap × this fraction (was hardcoded cap/2). 0.75
    # lifts a standard aster trade +50% (HYPE-class fill $62.5 → ~$94
    # notional); 2.0 conviction still hits the cap, never exceeds (Vince).
    # 0.5 reproduces the legacy ladder bit-for-bit.
    aster_conviction_base_frac: float = 0.75
    aster_max_leverage: int = 15  # 2026-10-02 Governor: 8->15 for aster only — "aster can trade 10-15x on most pairs... especially on scalps" (low-margin sleeve); SoDEX stays 8x (2026-09-04 rule stands)
    # Aster leverage uplift (2026-10-02 Governor directive): aster-routed
    # candidates floor at 10x, cap 15x, applied after the legacy clamps in
    # build_candidate. Enabled=False = pre-uplift bit-for-bit.
    aster_leverage_uplift_enabled: bool = True
    aster_leverage_floor: int = 10
    aster_leverage_cap: int = 15
    aster_max_positions: int = 12   # 2026-09-18 Governor: 5->12 — cap blocked 3 UNI re-entries (8.74-8.76) + post-boot INJ 7.49
    # Chancellor venue partition — same invariant as Bybit: sleeve self-halts
    # at 30% sleeve drawdown so an Aster bleed never reaches the 8% kingdom veto.
    aster_sleeve_halt_dd_pct: float = 0.30
    # Dead-man switch: refresh countdown every N seconds (0 = off). When on,
    # a dead ARIA process means Aster auto-cancels all open orders — SoDEX has
    # no equivalent (its stale-order purges were manual, see 07-26).
    aster_deadman_seconds: int = 0
    # Fee schedule from docs (fraction): maker 0% everywhere; taker 0.04%
    # USDT-margined crypto, 0.009% stock perps, 0.005% USD1-margined.
    # 5% further discount paying fees in $ASTER (not wired — needs token ops).
    aster_taker_fee: float = 0.0004
    aster_maker_fee: float = 0.0

    # ── Hedge venue (P0 spine, 2026-09-19 Governor-approved) ─────────────────
    # WHY: a third venue (ByBit) will run intentional hedge SHORTS against
    # Aster/SoDEX longs. P0 builds the inert spine every later phase depends
    # on: role tagging on Position ("primary"|"hedge"), risk/hedge_registry.py
    # (hedge legs NEVER enter the PositionManager — it nets opposite sides by
    # symbol, so a hedge short would annihilate the long's record),
    # venue-grouped reconciliation, and role guards across the portfolio loops.
    # hedge_enabled=False is the MASTER kill switch: no hedge positions can
    # exist and the primary book behaves bit-for-bit as before. hedge_venue
    # names the venue whose exchange-position rows have no primary-book
    # meaning — they route to the (P0 no-op, P2-filled) hedge-reconcile hook
    # instead of primary matching.
    hedge_enabled: bool = False
    hedge_venue: str = "bybit"

    # ── Hedge P2 knobs (2026-09-19 evidence review, Governor-approved) ───────
    # WHY each knob exists is cited to the 2026-09-19 review of 1,035 closes:
    #  - Rescue mode was REFUTED by counterfactual economics (a naive
    #    −15%/100%/8%-trail rescue is negative-EV in 3 of 4 scenarios) → it is
    #    SHADOW ONLY: hedge_rescue_shadow_enabled measures, hedge_rescue_live
    #    stays False and no live rescue path exists in v1.
    #  - Leverage is DERIVED, never assumed (2026-09-19 Governor formula):
    #    min_clearance = 1.25 × stop_frac + mmr − free_equity/notional;
    #    ≤ 0 → hedge_leverage_max; else lev = int(1/min_clearance) clamped to
    #    [hedge_leverage_min, hedge_leverage_max], below the floor → the plan
    #    is skipped as unhedgeable. The cross buffer is what makes the 18%
    #    stop viable — and the pair is only safe because the exchange-side
    #    catastrophic stop survives restarts.
    #  - The basis gate (not stressed AND basis ≥ hedge_min_basis_bp) exists
    #    because a hedge short opened into a dislocated-down hedge-venue mark
    #    locks in cross-venue bleed instead of profit.
    # Profit-lock rungs: (house-ROE % on the roe_ratchet basis → hedge ratio
    # of the long qty). Highest rung wins; ratchets UP only.
    hedge_profit_lock_enabled: bool = True
    hedge_profit_lock_rungs: list = [(0.30, 0.03), (0.50, 0.06),
                                     (0.70, 0.10), (1.00, 0.15)]
    hedge_min_notional: float = 6.0       # ByBit min order ≈ 5 USDT + buffer
    hedge_min_basis_bp: float = -2.0      # basis floor for arming (bp)
    hedge_leverage_min: int = 5           # floor of the leverage derivation
    hedge_leverage_max: int = 15          # ceiling of the leverage derivation
                                          # (Governor 2026-09-20: 7 → 15 — the
                                          # 2% budget stop makes 15x honest:
                                          # liq clearance 1.25×0.02+mmr = 3.5%
                                          # → derived 28x clamps here)
    hedge_trail_pct: float = 0.08         # trailing stop distance × entry (abs)
    hedge_catastrophic_stop_pct: float = 0.18   # fixed stop at entry×1.18
    hedge_chase_max_steps: int = 3        # amends before one market conversion
    hedge_chase_reprice_pct: float = 0.0025   # reprice trigger floor (0.25%)
    hedge_chase_min_amend_s: float = 15.0 # min seconds between amends
    hedge_chase_abandon_atr_mult: float = 1.0  # mark < arm_mark − mult×arm_atr → abort
    hedge_slippage_cap: float = 0.001     # market-conversion abort cap (0.1%)
    hedge_tick_est_pct: float = 0.0005    # fallback tick estimate (fraction)
    hedge_spread_est_pct: float = 0.0005  # fallback spread estimate (fraction)
    hedge_whipsaw_cooloff_s: float = 7200.0   # per-symbol after a trail cover
    # D52 S3 (2026-09-19): consecutive protection rejections before the trail
    # latches unavailable (re-emit stops; a confirmed catastrophic stop still
    # completes protection). 0 = never latch (legacy re-emit forever).
    hedge_protection_fail_max: int = 3
    # Dynamic short limit: S_max = max(floor, frac × Σ max(0, upnl_long_i)) —
    # the hedge book is funded by open-long profits, never by margin hope.
    hedge_short_floor_usd: float = 20.0
    hedge_short_upnl_frac: float = 0.5
    # Rescue (SHADOW ONLY — refuted economics; see above).
    hedge_rescue_shadow_enabled: bool = True
    hedge_rescue_live: bool = False       # HARD False in v1 — zero live rescue
    hedge_rescue_min_time_s: float = 3600.0
    hedge_rescue_roe_trigger_pct: float = -10.0
    hedge_rescue_giveback_frac: float = 0.5   # de-hedge: 50% giveback from peak

    # ── Market-fork budget doctrine (Governor 2026-09-20) ────────────────────
    # "The same movement we suffer profits on the other end — we are forking
    # the market." Three modes on one spine (GREEN profit-lock / RED pain-
    # harvest / FORK-RIDE flush rider); every hedge is funded ONLY by a
    # budget the primary position's own stop geometry defines, never by
    # principal. False = legacy rung-ratio sizing bit-for-bit.
    hedge_budget_sizing_enabled: bool = True
    hedge_budget_stop_pct: float = 0.02   # hedge-leg stop: fill × 1.02
    hedge_budget_tp_pct: float = 0.015    # oscillation TP: fill × 0.985
    hedge_budget_haircut: float = 0.7     # budget = floor + 0.7×open profit
                                          # (GREEN) / 0.7×designed risk (RED)
    hedge_pain_mode_enabled: bool = True
    hedge_pain_trigger_frac: float = 0.5  # (entry−mark)/(entry−stop) arms RED
    hedge_pain_max_ratio: float = 1.0     # RED notional ≤ primary × this
    hedge_rearm_cooloff_s: float = 900.0  # budget cover → re-arm delay
    hedge_max_harvests_per_primary: int = 4   # bounded re-arm loop (FM-5)
    hedge_fork_ride_enabled: bool = True
    hedge_fork_ride_giveback_frac: float = 0.30  # FM-1: cover early
    hedge_max_hold_s: float = 172800.0    # FM-4: 48h force-cover (0 = never)
    hedge_budget_stop_atr_mult: float = 1.0   # vol-honest stop (Governor
                                          # 2026-09-20): stop_frac =
                                          # max(stop_pct, mult×ATR15/mark) —
                                          # a hardcoded 2% stop is inside one
                                          # violent-market wick and one stop-
                                          # out spends the whole budget;
                                          # notional+leverage shrink to match
    hedge_tp1_approach_frac: float = 0.9  # pre-TP1 GREEN trigger: arm when the
                                          # mark covers ≥90% of entry→TP1 (the
                                          # fork shorts the retrace the pyramid
                                          # add suffers); 0 = disabled

    # ── 2026-09-19 Governor build bundle (Agent-2 knobs) ─────────────────────
    # Every False/0 state reproduces the pre-build system bit-for-bit.
    # Cascade gross cap: total APEX+AFTERMATH notional ceiling (0 = legacy).
    cascade_max_gross_usd: float = 1800.0
    # Epistemic graduation gate: kline/mark-plane confidence floor at the
    # rally-graduation grant site (conf None = abstain → legacy grant).
    graduation_epistemic_gate_enabled: bool = True
    graduation_min_kline_confidence: float = 0.60
    # ENA fade-streak: graduation revokes only after N spaced decay/idle
    # reads; sub-interval reads are the same pullback; noise revokes cool
    # off 30min, streak revokes 1h; flips stay immediate 2h (legacy).
    rally_grad_fade_streak_enabled: bool = True
    rally_grad_fade_required: int = 3
    rally_grad_fade_interval_s: int = 300
    rally_grad_cooloff_noise_s: int = 1800
    rally_grad_cooloff_fade_s: int = 3600
    # Salvo retracement filter: post-boot window entries chasing >0.5 ATR
    # past the last-4-closed-5m-bar extreme are refused (missing data
    # abstains → legacy).
    salvo_retracement_filter_enabled: bool = True
    salvo_filter_window_s: int = 600
    salvo_retracement_atr_mult: float = 0.5
    # Symbol-evidence gate (2026-09-27): hard-block standard-path entries on
    # (symbol, direction) pairs whose journal-backed WR < floor over >=
    # min_trades closes. PARKED same-day (Governor: "aria has been trading
    # fine... rotation and structural trade logic booked in... do not cause
    # entropy") — the boot block list was the structural long book
    # (ETH/BTC/XAUT/SPCX/ONDO/FARTCOIN), which WR-edge gating must not tax.
    symbol_evidence_gate_enabled: bool = False
    symbol_evidence_min_trades: int = 20
    symbol_evidence_wr_floor: float = 0.35
    # Shadow registry capacity (2026-09-27 scored-plane starvation fix:
    # the 4,000-open cap evicted records at ~19h — before their 24h
    # finalization horizon — starving shadow_scored.jsonl for 7 days).
    shadow_max_open: int = 16000
    shadow_max_record_per_day: int = 16000
    # Post-TP trail tightening: after TP1/TP2 banks, the trail distance
    # ratchets tighter (tighten-only, mults < 1).
    trail_tp_tighten_enabled: bool = True
    trail_tp1_tighten_mult: float = 0.75
    trail_tp2_tighten_mult: float = 0.5
    # Win-streak size decay: consecutive wins on a symbol shrink the next
    # entry (1.0 / 0.8 / 0.6 / floor 0.40); a loss resets.
    win_streak_size_decay_enabled: bool = True
    # Dust enrichment: positions bearing value (active pyramid track) are
    # not actionable dust; fail-open to legacy on any lookup error.
    dust_value_bearing_exempt_enabled: bool = True
    # 2026-10-16 (Governor order "eliminate the fearful mode bot is not
    # trading"): the 30-min meta-cognition pulse's fearful mode wrote
    # meta_size_mult 0.5 on last-50 WR < 0.35 — the reflex halved the whole
    # book on evidence polluted by scalper $8 churn closes. Default False =
    # fearful never arms (overconfident/distracted modes unchanged);
    # True = legacy reflex bit-for-bit.
    meta_fearful_mode_enabled: bool = False
    # Spread-signal shadow plane (never blocks): 5s spread-z tracker,
    # z >= 2.0 logs + shadow-records gate spread_signal.
    spread_signal_shadow_enabled: bool = True
    # Book-exposure snapshot plane: 60s append-only JSONL row; velocity
    # shadow alerts when |Δnet| over 4h exceeds the alert fraction.
    exposure_snapshot_enabled: bool = True
    exposure_velocity_shadow_enabled: bool = True
    exposure_velocity_alert_pct: float = 0.15
    # Hedge boot rebuild: adopt orphaned hedge-account shorts into the
    # HedgeManager at boot; close unmatched; abstain on any fetch error.
    hedge_boot_rebuild_enabled: bool = True

    # ── 2026-09-20 Governor build bundle (Fix 2+4 knobs) ─────────────────────
    # Every False state reproduces the pre-build system bit-for-bit.
    # Aster leverage-set at entry: aster-routed symbols (SoDEX symbol_id 0)
    # were never told their leverage — SEI sat at exchange 20x all day while
    # the bot sized for 5x. Boot seeds the aster leverage cache from
    # positionRisk (open-position symbols only — no flat-symbol read path
    # exists; absent cache entries make the first update_leverage per symbol
    # always POST). A leverage-set rejection logs leverage_set_failed and
    # the entry proceeds — the set must never kill a valid entry.
    aster_leverage_set_enabled: bool = True
    # Post-boot entry-rate throttle: the restart-window salvo was the #1
    # census leak (11 entries / 10 losers in ≤10min, 9 in one burst). Caps
    # APPROVED entries inside the window; the salvo retracement filter owns
    # price geometry, this owns raw rate.
    post_boot_entry_throttle_enabled: bool = True
    post_boot_throttle_window_s: float = 900.0
    post_boot_max_entries: int = 3
    # Clamp write-back: when the aster bracket reports the post-clamp size,
    # the Position records it instead of the pre-clamp candidate size.
    aster_clamp_size_writeback_enabled: bool = True
    # ROE ratchet breakeven floor (consumed by intelligence/roe_ratchet.py).
    roe_ratchet_breakeven_floor_enabled: bool = True

    # Explosive breakout path (2026-08-16): Dreamer's ExplosiveScanner fires
    # live on aster-routed symbols when score >= explosive_min_score (of 4
    # precursors). Entry MARKET, native STOP_MARKET at trigger-candle low
    # (capped at -explosive_max_stop_pct — wick deeper than that is ignored),
    # TRAILING_STOP_MARKET (callback %, activates at +activation %) — the
    # trailing stop is the weapon SoDEX lacks for vertical alt moves.
    # Long-only live (shorts shadow-scored by the journal for calibration).
    # All guards fail-closed. Operator-set caps (2026-08-16): max 3 at a time,
    # up to 10/day — high enough that bugs surface early, capped enough that
    # a mistake is catchable.
    explosive_enabled: bool = True
    explosive_min_score: float = 3.0
    explosive_max_concurrent: int = 3
    explosive_daily_cap: int = 10
    explosive_trail_callback_pct: float = 5.0   # Aster venue max (10 rejected live 2026-08-16)
    explosive_trail_activation_pct: float = 15.0
    explosive_max_stop_pct: float = 5.0
    explosive_time_stop_hours: float = 4.0

    # S1 — ETH 4h OI-pullback swing (Governor 2026-09-15, BYBIT-MAP register).
    # Live gate: this flag OR env ARIA_S1_ETH_OI=1. The loop runs and
    # shadow-scores from birth regardless — the gate only controls whether
    # SIGNAL_READY is published. Spec constants pin in
    # intelligence/s1_oi_pullback.py (knob defaults; these are wiring only).
    s1_oi_pullback_enabled: bool = False
    s1_oi_pullback_loop_s: float = 300.0
    s1_oi_pullback_refire_s: float = 8 * 3600.0

    # ── Aster swing class + pyramid (2026-08-20, operator directive) ─────────
    # The pyramid carrier on Aster. Aftermath entries whose direction is
    # trend-day ALIGNED (the guard's verdict, not merely "not counter") tag
    # trade_type="aster_swing": no loser time-stop (breakout semantics — the
    # native trailing loop owns the exit), pyramid-eligible after TP1.
    # Anti-martingale only: adds require a banked TP1, are sized off the BASE
    # (never equity), one add ever, floor at combined VWAP breakeven - buffer.
    # aster_swing_enabled=False reproduces the pre-swing system exactly.
    aster_swing_enabled: bool = True
    aster_swing_pyramid_frac: float = 0.40     # add = frac x base size (coh-taper is majors-only)
    aster_swing_pyramid_window_s: float = 1800.0  # add within 30min of TP1 (alts move faster than majors' 15min window allows for)
    aster_swing_max_day_move_pct: float = 8.0   # no NEW swing entries into an exhausted day move (FOMO guard)
    aster_swing_add_max_day_move_pct: float = 10.0  # adds tolerate a slightly more extended day than fresh entries
    aster_swing_l4_spread_cap_bps: float = 25.0   # no add into a gapping book

    # Graduation registry (2026-08-16) — AUTONOMOUS privilege grant/lapse.
    # Operator directive: "stay outside the loop — the machine evolves
    # cybernetically, makes its own mistakes, recalibrates itself."
    # A shadow subsystem that accumulates enough live-forward evidence holds
    # a TTL'd privilege key (param_store grad_<name>), re-earned every
    # evaluation while criteria hold, lapsed automatically on decay. No
    # permanent grants; consumers act on is_graduated() without asking.
    # Chancellor/Kant/Nietzsche stay absolute — graduation can only relax
    # THIS table's knobs, never the risk engines.
    graduation_enabled: bool = True
    graduation_min_samples: int = 30
    graduation_min_span_days: float = 7.0
    graduation_min_shrunk_wr: float = 0.5   # shrinkage k=20 toward 0.5
    graduation_ttl_hours: int = 72
    # Explosive privileges while graduated: lower entry bar + wider caps.
    explosive_graduated_min_score: float = 2.5
    explosive_graduated_max_concurrent: int = 4
    explosive_graduated_daily_cap: int = 15
    # Leverage privilege (operator directive 2026-08-16): graduated symbols
    # (rally graduation or a graduated venue subsystem) earn +bonus leverage
    # up to the ceiling. Earned, TTL'd, lapses with the key.
    explosive_graduated_leverage: int = 7
    graduation_leverage_bonus: int = 2
    graduation_leverage_ceiling: int = 10

    # SoDEX WebSocket endpoints
    mainnet_ws_spot: str = "wss://mainnet-gw.sodex.dev/ws/spot"
    mainnet_ws_perps: str = "wss://mainnet-gw.sodex.dev/ws/perps"

    # Data settings
    orderbook_max_age_ms: int = 500
    candle_buffer_size: int = 200
    loop_interval_ms: int = 1000
    
    # REST Endpoint
    mainnet_rest_url: str = "https://mainnet-gw.sodex.dev/api/v1"

    # Logging & Monitoring
    log_level: str = "INFO"
    log_dir: str = "./logs"
    telegram_bot_token: str = Field(default="", description="Telegram Bot Token")
    telegram_chat_id: str = Field(default="", description="Telegram Chat ID")
    deepseek_api_key: str = Field(default="", description="DeepSeek API Key")
    debug: bool = False

    # SoDEX Credentials (v1.3 Primary)
    sodex_private_key: str = Field(default="", description="Private key for EIP-712 signing")
    sodex_account_id: str = Field(default="", description="SoDEX account ID")
    sodex_mainnet: bool = True

    # Execution layer settings (Legacy/Fallback)
    private_key: str = Field(default="", description="Private key for EIP-712 signing")
    account_id: str = Field(default="", description="SoDEX account ID")
    chain_id_mainnet: int = 286623

    # Set to a non-zero value to apply a manual balance adjustment on startup.
    # Negative for withdrawals, positive for deposits. Resets to 0 after application.
    # pydantic-settings reads MANUAL_BALANCE_ADJUSTMENT env var automatically.
    manual_balance_adjustment: float = 0.0

    live_risk_pct: float = 0.03  # 3% risk per trade
    live_min_coherence: float = 3.5  # lowered for small-account signal flow
    default_leverage: int = 5   # 5x: margin=$40 per $200 trade, liq ~20% away.
    arb_capital_pct: float = 0.2  # 20% of balance for arb capital
    live_mode_confirmed: bool = Field(default=False, description="Must be True for live mode")

    # Mainnet Limits
    balance_floor: float = 50.0          # Minimum account balance to permit trading
    # Shadow journal — counterfactual scoring of gate refusals (Nine Questions
    # + lucky-gate persistence test). Structlog processor only; never touches
    # the trade path. Set SHADOW_JOURNAL_ENABLED=false to disable.
    shadow_journal_enabled: bool = True
    daily_loss_limit_pct: float = 0.05   # Gate 8: 5% daily loss circuit breaker
    max_daily_loss_pct: float = 0.05     # Alias for risk_engine gate lookup
    # Mark/entry scale-split guard (SPCX phantom 2026-08-22): close triggers
    # skip any position whose mark diverges from its own entry by more than
    # this fraction — a persistent rebase scale split is not a tick jump, so
    # the discontinuity quarantine cannot catch it.
    mark_entry_scale_guard_pct: float = 0.30
    max_deployed_pct: float = 0.60   # Governor 2026-09-14 (was 0.40) — trades must fire pre-funding to surface bugs
    # Governor 2026-12-18 ("WE ARE SIZING TOO LOW"): 100→250. Dec 14-18 evidence:
    # 346 decisive closes, fees = 34.6% of gross — the ~$100 cohort cannot cover
    # fee drag. Ships with the min_notional shadow gate re-scored at the new
    # level + 7-day expectancy review (Gideon F02). The 2026-09-26 comment below
    # documents the prior 250→100 cut.
    # Governor 2026-12-19 ("SLIGHTLY INCREASE SIZING TO ATLEAST 50USD MARGIN
    # PER TRADE NOOT 30"): 250→400. At the 8x standard cap, 250 notional posts
    # $31.25 margin — the $30 clips he flagged. 400/8 = $50 margin per trade.
    min_trade_notional_usd: float = 400.0  # Governor 2026-09-26 ("reduce trade size to 100 usd so
    # more trades can fire"): 250→100. The 2026-09-26 dust-fill audit showed the 250 raise-to
    # floor died two ways — uncrowded book: affordability kill (signal_rejected_dust_notional);
    # crowded book: kelly_correlation ×0.2 × vol-stop ×0.75 crushed the raised $250 back to
    # ~0.15× dust fills ($2.7-43 on Aster). 100 is the new doctrine floor; post-crush
    # enforcement lives in _final_notional_floor_gate (final_floor_enforcement_enabled below),
    # which REJECTS any candidate whose final notional lands under this floor — sub-floor
    # brackets never reach the venue again. Original doctrine stands: kill the micro-scalp
    # churn class (86% of gross eaten by fees on ~$100 clips). SoDEX hard floor $10 unchanged.
    # Venue-aware dynamic floor (operator directive 2026-08-29: "that 80 usd
    # cap is a bug it should be dynamic and grow with account"). The $80
    # strategy floor is SoDEX-calibrated; applied to Aster (exchange min $1)
    # it rejected standard-path winners (UNI $69.06 → nietzsche_min_notional_
    # fail) while the aster ladder slipped sub-floor (HYPE $62.5 → $9 margin).
    # Floor = max(venue minimum, sleeve × dynamic_pct) — grows with the
    # account, never below the venue's own exchange floor.
    min_notional_dynamic_pct: float = 0.02
    aster_min_notional_usd: float = 3.0   # 3 bracket legs × $1 exchange min
    # Governor 2026-09-21 ("change sodex floor to 100"): the SoDEX gate floor decouples
    # from min_trade_notional_usd (250, the sizing TARGET floor) — SoDEX entries may
    # build down to $100 notional before nietzsche_min_notional_fail binds.
    # Governor 2026-12-18: re-raised 100→250 with min_trade_notional_usd (same
    # fee-drag evidence; the post-crush _final_notional_floor_gate stays the last word).
    # Governor 2026-12-19: 250→400 with min_trade_notional_usd (the $50-margin
    # directive — the SoDEX gate floor and the sizing floor move together).
    sodex_min_notional_usd: float = 400.0
    # Governor 2026-09-26 (dust-fill audit): post-crush admission gate at the 3
    # venue-equity-clamp bracket sites. The raise-to floor (above) runs BEFORE the
    # kelly_correlation/vol-stop crushers, so the FINAL notional can land under the
    # floor (0.15× observed). This gate rejects sub-floor FINAL notional outright —
    # dust never fills. False = legacy proceed-with-dust (the gate still shadow-
    # scores would-blocks so the counterfactual accrues). Campaign-path candidates
    # are EXEMPT (campaign book carries its own venue-aware floors).
    final_floor_enforcement_enabled: bool = True
    # Governor 2026-09-26 (FARTCOIN 91-second close): post-anchor TP invariant gate
    # at the 3 bracket sites. _clamp_tp_to_sodex_range validates TP1-vs-entry against
    # the CLAMP-TIME entry, but the final entry re-anchors afterward
    # (_anchor_aster_entry_price) and can drift past a clamped TP1 — a TP1 below the
    # fill on a long is a marketable adverse limit sell at birth (FARTCOIN 15:35 UTC:
    # instant adverse half-fill, breakeven stop, noise stop-out, net −$0.13 in 91s).
    # This gate is the LAST geometry word before placement: long requires
    # tp1 > final entry, short mirrored. False = legacy proceed (would-blocks still
    # shadow-scored under gate tp_invariant so the counterfactual accrues).
    tp_invariant_gate_enabled: bool = True
    # Governor 2026-09-27 ("aster did not loose — aster trades should not be
    # undersized"): WR-reason recovery skips aster-routed candidates through
    # the _recovery_params_for chokepoint (0.5x size cap + recovery coherence
    # floor + 0.8 TP factor waived on Aster; sleeve self-governs via the 30%
    # halt). Journal evidence: 7d Aster net -$0.84 vs SoDEX -$114.51.
    # False = 2026-08-27 behavior (WR recovery binds all venues) bit-for-bit.
    aster_wr_recovery_exempt_enabled: bool = True
    # Governor 2026-09-27: aster-routed candidates read the ASTER SLEEVE's own
    # drawdown (session peak of the aster equity cache) instead of the
    # combined-book DD multiplier — combined DD is ~95% SoDEX-driven
    # (7d: Aster -$0.84 vs SoDEX -$114.51) and taxed the venue that isn't
    # bleeding. Session scope matches the 30% sleeve halt. sizing_chain
    # carries dd_mult_combined + dd_mult_sleeve from birth (the combined value
    # IS the counterfactual). False = combined-book legacy bit-for-bit.
    aster_dd_decouple_enabled: bool = True
    # Staleness bound on the aster equity cache for the decouple read; older
    # = dark data = fail-closed to the combined multiplier.
    aster_dd_decouple_max_age_s: float = 180.0
    # Governor 2026-09-26 ("my crypto longs should not be managed by aria"):
    # operator crypto-long firewall. A crypto LONG with no ARIA journal intent
    # (approved+open entry in the last 7 day-files) and no in-flight ARIA entry
    # is the OPERATOR's manual trade — classified to the telemetry plane,
    # NEVER adopted into PositionManager (treasury/ratchet/stops/TP/pyramid
    # stay blind by construction). Driver: adopted-manual trades lost
    # −$66.92/4d and his manual risk management is not ARIA's thesis. ANY
    # doubt (journal read error, ambiguous evidence) fails SAFE → adopt with
    # stops. Overlap netting: on a tracked crypto long, exchange qty above
    # ARIA's fill-tracked size is the operator's leg — partitioned out of the
    # size sync so his adds never grow the book and his trims never book
    # phantom partial closes. False = legacy adopt-everything bit-for-bit.
    operator_long_firewall_enabled: bool = True

    # Governor 2026-09-29 ("ensure aria does not think aster has trades — the
    # trades there are operator routed"): position venue != routed venue →
    # operator plane, never adopted (his TRX/BTC Aster manuals were adopted,
    # time-stopped via the SoDEX executor, phantom-journaled external_close
    # while still open on his UI, 2026-09-29). False = legacy venue-blind
    # adoption bit-for-bit.
    venue_mismatch_firewall_enabled: bool = True

    # ── P4 Nietzsche conviction composite (Governor 2026-09-29: "PHILOSOPHY
    # CAN ALSO WORK HERE KANT AND NEITSCHE FOR BOTH SIZING AND STRUCTURE" +
    # "ALSO BUIILD P4"). N1-N6 external evidence (whale L/S 0.25, OI trend
    # 0.15, funding crowding 0.20, F&G 0.15, SoDEX macro 0.15, ETF flow
    # 0.10) → fixed-denominator score → size scalar ladder (<0.3 standdown,
    # 0.5/0.75/1.0/1.25). Missing inputs contribute ZERO (his ETH worked
    # example: 0.25+0.09+0+0.06 = 0.40 → half size). Majors-only scope:
    # data-poor alts pass through scalar 1.0 — the fixed denominator would
    # otherwise halve every alt's sizing. False = legacy sizing bit-for-bit.
    nietzsche_score_enabled: bool = True
    nietzsche_score_symbols: str = "BTC-USD,ETH-USD,SOL-USD,XAUT-USD"
    nietzsche_standdown_enabled: bool = True   # <0.3 veto; False = sizing-only,
                                               # standdown logged as shadow event
    nietzsche_standdown_lt: float = 0.3
    nietzsche_crowding_cap_enabled: bool = True  # N1+N3+N4 all agreeing ×0.75 —
                                               # one crowding read never triple-counted
    nietzsche_fng_stale_h: float = 48.0        # F&G abstains past this (1 fetch/UTC day)
    nietzsche_fleet_standdown_enabled: bool = True  # ant- fleet limits respect the veto

    # ── LIVE offense plane (Governor 2026-09-22: "remove the shadow doctrine
    # for new modules — live execution from day one with kill switches.
    # Implement like a quant."). Every module: bounded, deterministic, and
    # False = pre-module system bit-for-bit. All multipliers are SIZE-side
    # only — none feed coherence or bypass a gate.
    narrative_boost_enabled: bool = True   # propagation-node size boost (LONG only,
                                           # day<=3, decay-weighted; originators/retraced get nothing)
    narrative_size_boost: float = 0.25     # mult = 1 + boost x decay[rung], hard cap 1.25
    catalyst_calendar_enabled: bool = True # logs/catalyst_events.json opportunity windows
                                           # (additive plane — never weakens a BLOCK regime)
    catalyst_size_boost: float = 1.20      # bounded size mult inside an active window
    beta_sizing_enabled: bool = True       # low-beta anchor mult (Governor formula
                                           # 1+max(0,(0.70-beta)*2), cap 1.5, one-sided: no high-beta penalty)
    fear_greed_enabled: bool = True        # plane on: 1 fetch/UTC day, date-disciplined cache
    fear_greed_gate_enabled: bool = True   # red zone (>=85, hysteresis 2) blocks NEW LONGS
                                           # only — shorts exempt (Strategy-9 asymmetry);
                                           # stale >36h / dark plane abstains (fail-open)
    fear_greed_poll_s: float = 3600.0      # loop cadence (the fetch itself is 1/day-disciplined)
    offense_intel_cadence_s: float = 300.0 # beta-feed + catalyst-reload cadence (narrative feed 60s)

    # ── Equity session regime + colony (Governor equity-perp framework
    # 2026-09-22; ant-colony directive "subsystems connect like an internal
    # colony"). LIVE day one; False = pre-module sizing bit-for-bit.
    equity_session_sizing_enabled: bool = True # ET-clock session mult on equity perps
    equity_session_core_mult: float = 0.75     # CORE 09:30-16:00 ET = info disadvantage
    equity_session_premarket_mult: float = 0.90  # PRE_MARKET gap positioning
    equity_session_ah_open_mult: float = 1.0     # AH flat book: perp IS price discovery
    equity_session_ah_hold_mult: float = 0.60    # AH with book: thin-hours degradation
    equity_session_ah_event_mult: float = 0.40   # AH live catalyst: spread explosion
    equity_session_overnight_mult: float = 0.50  # 20:00-04:00 ET minimal new entries
    equity_off_hours_flow_enabled: bool = True   # 24/7 doctrine: session tiers price off-hours risk (False = legacy RTH hard block)
    # Governor 2026-10-17 ("redduce cooherence for stocks... admissioon
    # matched 2.05 =3.0 crypto"): equity-class symbols (category equity/
    # equity_index/index_equity — NOT commodity; SILVER/COPPER/CL/XAUT/PAXG
    # stay at 3.0) get their Kant coherence floor capped at this value.
    # Measured distributions: stocks median 2.28 / max 3.96 vs crypto
    # median 4.05 — a 3.0 floor admits 66.3% of crypto signals but 6.2% of
    # equity; 2.05 admission-matches the equity cohort to crypto's 3.0.
    # Supersedes the 2026-09-23 halving (1.5 — that floor admitted the
    # cohort unfairly through the relaxed path while SYMBOL_MIN_COHERENCE
    # 6.0 blindly blocked it downstream). Applied as min(computed_floor,
    # this) in KantGate.check AFTER caller relief — relieved, never waived.
    # Env STOCKS_COHERENCE_MIN overrides.
    stocks_coherence_min: float = 2.05
    equity_colony_enabled: bool = True         # leader->follower pheromone trails
    colony_leader_move_pct: float = 1.0        # |day move| that arms a leader's trails
    colony_boost_max: float = 0.25             # hard cap: mult <= 1.25
    colony_carry_threshold: float = 0.0001     # |funding| that arms the carry trail
    colony_carry_boost: float = 0.10           # carry base boost (weight-adjusted)
    colony_gap_min_pct: float = 1.0            # |overnight gap| that arms the fade trail
    colony_gap_boost_max: float = 0.20         # gap-fade cap (bucket-scaled 0.4/0.75/1.0)
    colony_gap_settle_min: int = 30            # post-open settle before the fade arms
    colony_pair_spread_pct: float = 2.0        # COIN/HOOD day-move spread that arms convergence
    colony_pair_boost: float = 0.12            # pair-convergence base boost
    colony_gap_settle_small_min: int = 5         # post-open settle, 1-3% gaps
    colony_gap_settle_mid_min: int = 15          # post-open settle, 3-7% gaps
    colony_trail_halflife_s: float = 1800.0      # rotation-signal recency half-life
    colony_trail_min_scale: float = 0.10         # below this decay the trail is dead

    # Clamp-RR gate (Governor 2026-09-18): _clamp_tp_to_sodex_range runs AFTER
    # the build_candidate min-RR gate, so entries at the 24h extreme reached
    # the exchange with inverted R:R (~0.02-0.07:1). The clamp now returns a
    # verdict and all 3 bracket call sites refuse the entry when the
    # post-clamp TP2/stop R:R is below the floor. False = pre-gate bit-for-bit.
    sodex_clamp_rr_gate_enabled: bool = True
    sodex_clamp_min_rr: float = 1.0   # post-clamp TP2/stop R:R floor
    # R:R construction rule (Governor 2026-09-24 forensic): TP2 is floored at
    # entry ± min_rr × actual risk BEFORE the verdict — the clamp can never
    # push a valid bracket below the floor, so clamp_rr_below_min is
    # unreachable-by-clamp (39 of 70 daily slots died there on 2026-09-23).
    # False = legacy reject-instead-of-repair bit-for-bit.
    clamp_rr_constructive_enabled: bool = True

    # Cooldown hardening (Governor 2026-09-18): loss_cut_cooloff armed only on
    # conviction-decay abandons + treasury loss-cuts — plain stop-loss closes
    # never armed it, and the strike streak reset after a hardcoded 2h gap, so
    # spaced-out losses each read as strike 1 = a 5-min cooldown.
    loss_cooloff_on_any_loss_enabled: bool = True   # False = legacy armers only
    direction_loss_strike_decay_s: float = 21600.0  # strike streak reset window (was 7200)

    # Cross-sleeve veto (Governor 2026-09-18): one process, one PositionManager —
    # never open against our own book on any venue (opposing fill nets away).
    cross_sleeve_veto_enabled: bool = True          # False = pre-gate bit-for-bit
    cross_sleeve_max_gross_usd_per_symbol: float = 0.0  # 0 = off; SHADOW-only when >0

    # SoDEX direction gate (Governor 2026-09-18 sleeve audit — ETH shorted
    # into a 7% bull day, OP shorted at 2.4:1 whale-long positioning).
    # Counter-trend + >=(min_agree-1) confirming extremes (funding carry,
    # whale L/S) = block. SHADOW-first: enabled accrues would-block evidence,
    # entries proceed until _live flips on shadow proof. enabled=False =
    # pass-through, zero code runs.
    sodex_direction_gate_enabled: bool = True
    sodex_direction_gate_live: bool = False   # promote only on shadow evidence
    sodex_gate_funding_extreme_bp: float = 8.0
    sodex_gate_whale_ratio: float = 2.0
    sodex_gate_min_agree: int = 2

    # Gate 1 — Portfolio VaR limit
    max_portfolio_var_pct: float = 0.40  # 40% — sized for leveraged crypto; updates dynamically with balance

    # Gate 2 — Symbol concentration cap
    max_symbol_concentration: float = 0.20  # 20% of balance per symbol

    # SoDEX mainnet thin-market thresholds (Gate B)
    # SoDEX books are thin — $100 depth / 50bps spread is CEX-calibrated and blocks all trades.
    # $25 depth = realistic for SoDEX; 150bps spread = 1.5% which is still tradeable at 10x.
    min_ob_depth_usd: float = 25.0     # Minimum USD depth within 0.5% of entry
    max_spread_bps: float = 150.0      # Maximum bid-ask spread in basis points (1.5%)

    # Confidence-based order-type override (Phase 1: 0.75 threshold, Phase 2: 0.60)
    # High-confidence signals prefer LIMIT/GTC (maker) to preserve edge.
    # Only applies when spread < 15 bps to avoid adverse selection in wide books.
    confidence_limit_threshold: float = 0.75
    confidence_limit_max_spread_bps: float = 15.0

    # Maker entries (GTX post-only at the touch). L4 "limit" verdicts are
    # converted to post-only orders with a short fill window + one taker
    # fallback (place_bracket). Kill-switch: set False to revert to GTC limits.
    maker_entries_enabled: bool = True

    # DrawdownManager thresholds (used by risk/drawdown_manager.py)
    max_weekly_drawdown: float = 0.15          # 15% weekly → reduce size
    max_total_drawdown: float = 0.25           # 25% total → halt directional
    drawdown_recovery_threshold: float = 0.10  # 10% gain from low watermark to resume

    # Balance-failure strictness. WHY (2026-09-18): SoDEX perps balance
    # endpoints went dark 08:06-10:36Z (1,337 balance_fetch_failed events);
    # get_account_balance swallowed the failure into 0.0, the venue guard
    # only treats EXCEPTIONS as leg failure, and the combined read collapsed
    # to the Aster-only sleeve — a phantom 61.15% session DD halted ALL
    # entries 08:10→13:40Z. True = raise on total fetch failure (venue marks
    # the leg FAILED, last-good substituted) + 0.0-leg belt-and-braces in the
    # balance loop. False = pre-change bit-for-bit (0.0 return, exception-only
    # substitution).
    balance_failure_strict_enabled: bool = True
    # Governor 2026-10-02: "my sodex balance cant all be traded with some is
    # staked, the machine should not trade using whole balance but perp
    # balance, so its not in a margin trap" — staked sSOSO ($163) is NOT
    # multi-asset margin, and MAM collateral legs (QQQ/XAUT) are not perp
    # balance. True: the SoDEX balance read is the USDC-only perp balance
    # (~$132.58 at directive time; combined sleeve ≈ $210 with Aster ~$73).
    # A perp-read fetch failure falls back to the legacy av read; an honest
    # 0.0 stands (fail-closed). False = legacy whole-account av bit-for-bit.
    sodex_perp_balance_only: bool = True

    # Fixed floor position sizing — replaces Kelly on small accounts
    # Set base_trade_usd > 0 to use conviction-scaled notional instead of risk_pct × balance.
    # Mainnet: $200 base, conviction × [1.0, 1.5, 2.0], capped at max_notional_usd.
    # Balance safety cap (50% of balance) applied before returning from build_candidate.
    # Temporal/DD multipliers applied AFTER build_candidate — min_trade_notional_usd is
    # the post-multiplier SoDEX floor (50).
    # Operator directive 2026-08-24: 200→600 base, 250→750 ceiling — 3× capital
    # step-up (with aster_margin_pct 0.25→0.50). ~$102 typical / $150 max margin
    # per trade ≈ 13-20% of a $763 book; Chancellor 60% total ceiling unchanged.
    # Operator directive 2026-09-17: 600→900 base, 750→1125 ceiling (+50%),
    # kingdom exposure ceiling 0.60→0.90 — deploy more of the book per
    # approved trade after the sizing-compression autopsy ($600→$4.21 margin).
    base_trade_usd: float = 900.0    # Base notional per trade
    min_trade_usd: float = 200.0     # Hard $200 minimum per trade — never build below this
    # Governor 2026-09-22 ("increase the max trade usd so it can accomodate 8 trades
    # and the pyramid"): ceiling = base × full staircase (1 + 0.405+0.25+0.20+0.145
    # = 2.0×) so a pyramiding winner is never clamped mid-add. 8 slots × 1800 is
    # unreachable — max_deployed_pct 0.60 / kingdom 0.90 / margin doctrines bind
    # far below; this cap is geometry headroom, not an allocation.
    max_trade_usd: float = 2500.0    # Governor 2026-09-22: 1125→1800→2500 same-session ("change
    max_notional_usd: float = 2500.0  # from 1800 ttp 2500"). Geometry headroom only — margin gates bind below.

    # Cascade intelligence thresholds
    cascade_min_coherence: float = 3.0        # Coherence floor for cascade-primed entries

    # Recovery-mode coherence floor (Governor 2026-09-23: 5.6 → 4.5 —
    # "reduce coherence score for trades to fire especially on sodex sleeve".
    # Binds SoDEX only in practice: Aster is DD-recovery-exempt via
    # _recovery_params_for. Env RECOVERY_COHERENCE_MIN=5.6 restores the
    # pre-change floor exactly; the 0.5x size cap + 0.8 TP factor still bind.
    recovery_coherence_min: float = 4.5
    momentum_velocity_threshold: float = 3.0  # Events/s² above which cascade is classified momentum
    momentum_notional_threshold: float = 50000.0  # Min notional (USD) for momentum cascade

    # Trade activity targets (informational — not enforced as a gate)
    max_daily_trades: int = 300                    # Governor 2026-11-03: 40→300
    target_daily_trades: int = 20

    # Capital efficiency — $300 / 5 trades / 30-min cycle
    # Per-asset minimum ATR-as-% of price required for entry.
    # Crypto stays at 1.0% (losers 0.7%, winners 1.4% — source: live trade analysis).
    # Equities/commodities have lower baseline vol so use lower thresholds.
    # CL-USD binary event gets 0.5% — pre-event entry before catalyst fires.
    atr_min_pct: Dict[str, float] = {
        "BTC-USD": 1.0, "ETH-USD": 1.0, "SOL-USD": 1.0, "BNB-USD": 1.0,
        "XAUT-USD": 0.8, "LINK-USD": 1.0, "AVAX-USD": 1.0, "SUI-USD": 1.0,
        "ARB-USD": 1.0, "OP-USD": 1.0, "NEAR-USD": 1.0,
        "1000PEPE-USD": 1.0,
        # Binary event / macro — lower threshold: move hasn't happened yet
        "CL-USD":     0.5,
        "COPPER-USD": 0.6,
        "TSM-USD":    0.7,
        "ORCL-USD":   0.7,
        # US equities — gate requires at least 0.3% 1m ATR (screens out dead oracle candles)
        "NVDA-USD":   0.3,
        "TSLA-USD":   0.3,
        "META-USD":   0.3,
        "AMZN-USD":   0.3,
        "MSFT-USD":   0.3,
        "AAPL-USD":   0.3,
        "GOOGL-USD":  0.3,
        "SPCX-USD":   0.3,
        "HOOD-USD":    0.3,
        "LITE-USD":    0.3,
        "SMCI-USD":    0.3,
        "SAMSUNG-USD": 0.3,
        "SKHX-USD":    0.3,
        "UNITREE-USD": 0.3,
        "AMD-USD":     0.3,
        "DRAM-USD":    0.3,
        "MSTR-USD":    0.3,
        "SNDK-USD":    0.3,
        "MU-USD":      0.3,
        "INTC-USD":    0.3,
        "NBIS-USD":    0.3,
        "MRVL-USD":    0.3,
        "ZHIPU-USD":   0.3,
    }

    stop_atr_mult: float = 1.5           # Stop buffer: 1.5×ATR. Floor: max(1.5×ATR, 0.8% of price).
                                         # 0.5% floor was too tight — AVAX/LINK/SOL noise hits it in seconds.
                                         # 0.8% gives ~60% more breathing room; at 6x = 4.8% margin loss max.
    max_hold_minutes: int = 30           # Time stop: exit flat/losing trades after 30 min
    max_concurrent_positions: int = 10   # Global position cap across all symbols (Governor 2026-09-23: 8→10, pairs with 120/day tier)
    # Operator directive 2026-08-25: 3 → 7 — the alt_season clamp was the
    # binding cap ("active 3, cap 3" in replacement-eviction events); the book
    # never held more than 3. Now matches max_concurrent_positions.
    alt_season_max_positions: int = 10  # Governor 2026-09-23: 8→10 — matches max_concurrent_positions
    max_margin_per_trade_pct: float = 0.20  # Cap single-trade margin at 20% of balance ($60 on $300)
    small_account_balance_threshold: float = 150.0  # Balance below this → small-account mode
    small_account_max_margin_pct: float = 0.90      # Governor 2026-09-20: 0.30→0.90 — Aster-parity
    # margin doctrine needs the affordability cap out of the way (the doctrine's own
    # stop-risk guard is the real governor; this cap was crushing every SoDEX entry to
    # 30% of sleeve BEFORE the sizing chain ran).
    # ── SoDEX margin doctrine (Governor 2026-09-20, Aster-parity build) ──────────
    # SoDEX standard-path entries size margin = sodex_margin_pct of the sleeve × the
    # Aster-style conviction ladder (base × {1.0, 1.5, 2.0} by coherence), RAISE-ONLY
    # vs the legacy Kelly size, with a stop-risk guard clamping one stop-out to
    # sodex_max_stop_risk_pct of the sleeve. Kill switch False = legacy bit-for-bit.
    sodex_margin_doctrine_enabled: bool = True
    sodex_margin_pct: float = 0.90
    sodex_margin_ladder_base: float = 0.75
    sodex_max_stop_risk_pct: float = 0.06
    # ── General-portfolio sizing + venue-equity final check (Governor ─────────
    # 2026-09-23: "SIZE FROM GENERAL PORTFOLIO AND ROUTE PER VENUE. ALSO CHECK
    # ACTUAL VENUE EQUITY BEFORE PLACING FOR FINAL SIZE"). Sizing intent and
    # the Kant balance tiers read the COMBINED book (SoDEX av + Aster equity);
    # routing stays per-venue; immediately before every bracket placement the
    # FINAL margin is clamped to what the executing venue can actually post
    # (SoDEX: available cross-margin av × sodex_margin_pct — per SoDEX margin
    # docs initialMargin = entry×size/leverage is locked in cross, av already
    # nets locked margin and counts uPnL as available; Aster: equity ×
    # aster_margin_pct). Oversized intent is resized down to the venue
    # minimum-notional floor; below the floor the entry is refused
    # (pre-venue rejection, Kant reservation released). Kill switches False =
    # pre-2026-09-23 per-venue sizing bit-for-bit.
    size_from_general_portfolio_enabled: bool = True
    venue_equity_check_enabled: bool = True
    # ── Prop surplus routing (§7 management-layer-schema) ─────────────────
    # S1: tag today's approved prop_outbox emit with block_class=aria_exec.
    # S2: at capital standdowns (venue_equity / notional_floor / margin_budget)
    # emit aria_capital_block so prop may take surplus. PROP_BLOCK_CLASS=0 /
    # PROP_CAPITAL_SURPLUS=0 restore pre-build bit-for-bit (env outranks).
    # Never enlarges ARIA gates from prop headroom. No Kant rewrite.
    prop_block_class_enabled: bool = True
    prop_capital_surplus_enabled: bool = True
    # Kant balance_floor_halt early-return → aria_capital_block surplus so
    # funded prop sleeves can take the thesis while SoDEX stays drained.
    # Default ON (matches other capital_block floors). Requires
    # prop_capital_surplus_enabled. PROP_BALANCE_FLOOR_SURPLUS=0 = legacy
    # silence (halt only, no outbox). No Kant formula change.
    prop_balance_floor_surplus_enabled: bool = True
    # Option B (live-signals-cybernetic-audit §2.2): capital_block coherence
    # in ARIA 0–10 units — prefer _last_signal_coh / candidate coh; else
    # strength*10. PROP_SURPLUS_COHERENCE_UNITS=0 = legacy strength-as-coh
    # (ant) / omit (xpr). No Kant rewrite.
    prop_surplus_coherence_units_enabled: bool = True
    # ATS-39 Arcus → turbo2 flood damp. Default ON emit + cost gate + 60s
    # per-symbol rate. PROP_OUTBOX_ARCUS_NOTIONAL_EMIT=0 = silence;
    # PROP_OUTBOX_ARCUS_COST_GATE=0 = emit without geometry prefilter;
    # PROP_OUTBOX_ARCUS_NOTIONAL_RATE_S=0 = no rate limit.
    prop_outbox_arcus_notional_emit_enabled: bool = True
    prop_outbox_arcus_cost_gate_enabled: bool = True
    prop_outbox_arcus_notional_rate_s: float = 60.0
    trail_activation_atr: float = 2.0   # Trail activates after 2.0×ATR favorable move
    trail_distance_atr: float = 1.0     # Trail distance: stop = best ± 1.0×ATR
    # 2026-08-18 Phase 2b: trend-day TP room (Livermore sitting organ). Digest
    # hold-asymmetry: winners cut at 6-38min, basket_harvest=0 all-time — the
    # 7% winner-escape valve clips trend-day runners. On trend day-types the
    # escape threshold is widened by this conservative multiplier; the
    # small-account basket TP caps are untouched.
    trend_day_tp_room_enabled: bool = True
    trend_day_winner_escape_mult: float = 1.5   # 7% → 10.5% on trend days
    # 2026-08-20 trend-day direction guard (operator directive, trend-day
    # autopsy): day_type=trend fired all through the 08-17→19 rally while
    # mean-reversion shorts entered into +8-20% moves — direction reached
    # exits, never entries. Locked trend + known direction → counter-trend
    # signals rejected (shadow gate "counter_trend" measures the refusals);
    # aligned signals get coherence relief. Fail-open on missing/conflicting
    # direction evidence; campaign + aftermath bypass.
    trend_day_direction_guard_enabled: bool = True
    trend_day_momentum_threshold_pct: float = 5.0   # |24h change| needed when ORB direction unknown
    # 2026-08-20 (7-book bundle, Link/Carver): third direction source — move
    # from today's 00:00 UTC open. Fresher than the 24h window (which still
    # carried overnight drift on 08-20: BTC +3.7% from midnight by 08:00 while
    # change_24h read <5% and breakout was ""). Lower threshold than the 24h
    # source: an intraday move is the stronger tell per percent.
    trend_day_move_threshold_pct: float = 3.0
    trend_day_aligned_coherence_boost: float = 0.5  # aligned-signal relief (graduation precedent)
    # ── regime-engine-v1 (Governor msg-186, filing regime-engine-v1 2026-09-10;
    # endorsed 2026-09-11 "make thus fix live and all fixes") ────────────────
    # Wounds repaired: HYPE shorted 40s after LOCKED trend/UP (conflict
    # fail-open abstained the veto); OP 4 longs into a -6.49% breakdown
    # (day_type != trend gated away ALL direction evidence); day classifier
    # anti-tape 98.3% trend rows at 42.4% accuracy; long share rose INTO the
    # 09-07/08 selldown. P0 EMA-slope regime + trend-alignment filter on BOTH
    # planes; P1 widen stops in trend + trend-hold mode. All refusals shadow-
    # scored from birth (gate counter_trend, event signal_rejected_counter_trend).
    trend_guard_locked_orb_wins: bool = True   # locked ORB breakout outranks stale 24h conflicts (HYPE fix)
    trend_guard_strong_move_mult: float = 2.0  # |day_move| >= mult x threshold votes even when day_type != trend (OP fix); 0 = off
    ema_regime_enabled: bool = True            # EMA-slope second plane (kill switch; False = ORB guard alone, bit-for-bit)
    ema_regime_fast: int = 8                   # 15m bars
    ema_regime_slow: int = 21
    ema_regime_slope_lookback: int = 3
    ema_regime_min_sep_atr: float = 0.15       # min |fast-slow| separation in ATR units for a directional read
    trend_veto_fastpath_enabled: bool = True   # bind the veto on explosive + whale probe guard chains (both planes)
    trend_stop_widen_enabled: bool = True      # P1: aligned entries on a locked trend day get wider stops
    trend_stop_widen_mult: float = 1.25        # storm-mode idiom (×1.25)
    trend_hold_mode_enabled: bool = True       # P1: aligned positions on a locked trend day are not abandoned by the conviction clock
    # 2026-09-11 — pair_meanrev SHADOW gate (queue #66, pair pipeline step 2).
    # Scores screened cointegrated pairs (logs/pair_screen.json) counter-
    # factually from birth into logs/pair_shadow.jsonl. SHADOW-ONLY: no live
    # orders until n>=50 AND EV>+0.15R AND CI>0 (whale_absorption doctrine).
    pair_meanrev_shadow_enabled: bool = True   # kill switch; False = loop stands down
    pair_z_entry: float = 2.0                  # |z| to open a shadow position
    pair_z_exit: float = 0.5                   # |z| to close as mean_reverted
    pair_z_stop: float = 3.5                   # adverse |z| excursion stop
    pair_max_open: int = 3                     # concurrent shadow slot budget
    pair_cost_bps_rt: float = 16.0             # round-trip taker cost, both legs
    # 2026-09-11 — canon execution-formula measurement plane (Governor
    # directive "tune this live" = instruments live as SHADOW telemetry only;
    # no live gate/sizing changes until >=200 counterfactuals + Bonferroni
    # alpha=0.01 screen). intelligence/exec_formulas.py -> logs/exec_formulas.jsonl.
    exec_formulas_enabled: bool = True    # kill switch; False = loop stands down
    exec_formulas_window: int = 60        # rolling 1m bars for the estimators
    exec_formulas_publish_s: int = 300    # per-symbol publish cadence
    # 2026-09-15 — Hurst/regime classification plane (Governor spec "no
    # strategy should fire until Hurst is computed", shipped SHADOW-from-birth:
    # classification + shadow scoring ON, live gating OFF). Brain:
    # intelligence/hurst_regime.py (raw-series R/S Hurst + realized-vol rank ->
    # chaotic/trending/mean_reverting/random/unknown). States mirror to
    # logs/regime_states.json + regime_states.jsonl; the shadow gate
    # "regime_gate" counterfactually scores would-have-blocked entries.
    regime_classify_enabled: bool = True    # kill switch; False = loop stands down
    regime_gate_live_enabled: bool = False  # MUST stay False until the shadow
                                            # census (n>=20/cell) argues otherwise
    regime_loop_interval_s: int = 300       # classification cadence
    regime_cache_ttl_s: int = 1800          # 4h bars move slowly — REST cache TTL
    regime_min_bars: int = 100              # Governor floor: Hurst abstains below
    # 2026-09-15 — stock-carry shadow plane (B4 register consumer, register
    # Stocks 1 & 2; closes audit P0-1/P0-2/P1-4). Runs the ORCL basis-episode
    # + META regime-shift brains (intelligence/stock_carry.py — SHADOW_ONLY
    # by declaration, evidence-thin) as paper shadows in
    # logs/stock_carry_shadow.json + lifecycle rows in
    # logs/stock_carry_shadow.jsonl. ZERO execution wiring.
    stock_carry_shadow_enabled: bool = True   # kill switch; False = loop stands down
    stock_carry_orcl_symbol: str = "ORCL-USD"
    stock_carry_meta_symbol: str = "META-USD"
    # 2026-09-19 — fee actuals at close (forensic audit: fee_usd was always
    # null in trade records and fee_est_usd was never subtracted, making
    # fee-drag audits impossible). On a SoDEX close the close path queries
    # GET /accounts/{addr}/trades (open→now) and books ADDITIVE fields
    # (fee_actual_usd / fee_maker_usd / fee_taker_usd / fee_fill_count) onto
    # the trade record — net_pnl / fee_est_usd semantics unchanged. One query
    # per close, fail-open (any error → null fields + fee_actuals_unavailable
    # event, close accounting never blocked). False = skip the query entirely
    # (pre-change behavior).
    fee_actuals_enabled: bool = True
    # 2026-09-15 — vol-stop cybernetics (Governor order, September exit
    # census: stops ~0.41% fire inside 1-sigma of 4h noise; 91.6% of stopped
    # trades went green first). ATR(14,4h) stop floor + R:R TP1 floor at
    # bracket creation, frozen at entry, widen-only. intelligence/vol_stop.py
    # is the zero-I/O brain; main.py splices fetch/cache + floors at the 3
    # place_bracket sites. Env kill switch VOL_STOP_ENABLED wins when
    # explicitly "false"; disabled = pre-module geometry bit-for-bit.
    vol_stop_enabled: bool = True
    vol_stop_atr_period: int = 14
    vol_stop_tp_rr: float = 2.5            # TP1 >= 2.5 x final stop distance
    vol_stop_cache_s: int = 300            # per-symbol 4h-plane cache TTL
    # P1b (Governor 2026-09-15, option B): the floor lands AFTER risk-parity
    # sizing, so a widened stop would silently multiply USD risk ~6.5x.
    # Re-size proportional to the widening (constant-risk), floored at the
    # venue min notional (bounded expansion, never abstains for size).
    vol_stop_resize_enabled: bool = True
    # FIX A (Governor 2026-09-18, UNI +9.88% runner autopsy): the constant-
    # risk resize amputated notional by the full floor ratio (median 4.8x
    # floor -> ~0.2x size -> dust entries; UNI paid $0.77 on a +9.88% run).
    # The shrink ratio is clamped at this floor so floored entries keep
    # meaningful size. Governor directive: 0.75 (75% of balance stays
    # deployable). Residual risk overshoot = ratio x floor_ratio (median
    # ~3.6x intended at 0.75) — bounded by the 5% daily-loss veto.
    # 0.0 = legacy constant-risk resize bit-for-bit.
    vol_stop_resize_min_ratio: float = 0.75
    # FIX C shadow gate (OFF): when > 0, a floored stop whose floor ratio
    # (floored_dist / orig_dist) exceeds this emits
    # signal_rejected_vol_stop_regime (shadow gate vol_stop_regime) — the
    # entry proceeds; the cohort answers whether rejecting extreme-floor
    # entries would pay. 0.0 = event never fires.
    vol_stop_max_floor_ratio: float = 0.0
    # Floor-tighten fallback (2026-09-19 OP/ARB audit): when the constant-risk
    # re-size target lands below the venue min-notional floor, the floored
    # size comes out >= the current size, the re-size guard `0 < new < orig`
    # fails, and the re-size SILENTLY skipped — the full position rode the
    # wide vol stop at 2.3-3.1x intended USD risk (OP 2026-09-19: 7.71% stop,
    # 2.27x; ARB 2026-09-17: 10.51% stop, 3.1x; both `resized=false` with zero
    # telemetry). Instead tighten the stop to the distance that holds the
    # intended constant-dollar risk at the CURRENT size (tighten-only, never
    # wider than the live stop) and emit vol_stop_floor_tightened /
    # vol_stop_resize_blocked. False = pre-fix bit-for-bit (silent skip).
    vol_stop_floor_tighten_enabled: bool = True

    # ── Pyramid layer (Governor directive 2026-09-18; spec /tmp/pyramid_spec.md) ──
    # Staircase adds into proven moves, legs as sub-allocations of ONE netted
    # exchange position (aster_swing precedent). LIVE from day one per Governor
    # order ("enabled all new builds from day one" — no shadow phase); the
    # TP1 parent gate (main.py aster_swing_add_gate family) binds every add.
    # Watchdog MUST-NOT tune any pyramid_* knob.
    pyramid_enabled: bool = True
    pyramid_shadow: bool = False
    pyramid_scalp_leg_weights: str = "0.5,0.5"
    pyramid_swing_leg_weights: str = "0.405,0.25,0.20,0.145"
    pyramid_scalp_trigger_atr: float = 0.3
    pyramid_swing_trigger_atr: float = 1.0
    pyramid_trigger_mode: str = "step"          # "step" | "cumulative" (shadow cohort)
    pyramid_max_concurrent: int = 2
    pyramid_max_exposure_pct: float = 0.30
    pyramid_funding_extreme_pct: float = 0.10
    pyramid_rv_rank_kill: float = 90.0          # IVR>=90 adaptation (rv_rank proxy)
    # Governor 2026-09-23 ("most trades on aster are getting stopped out
    # almost immediately"): the rv_rank kill was LEVEL-based while entries
    # are volatility-SEEKING — on a hot tape every fresh entry read rank
    # >=90 against the boot-seeded ring and HARD_EXITed in 4-27s (8 kills
    # in one day: TIA 6s, SOL 4s/5s/27s, AIO 19s, KAITO 6s, WLFI 23s).
    # Anchored semantics: kill only when the rank is extreme AND worse
    # than the rank stamped at registration (deterioration, not level).
    # Track anchor None (pillar dark at entry / boot-rebuilt) = legacy
    # level-based kill (fail-safe). False = legacy bit-for-bit.
    pyramid_rv_entry_anchor_enabled: bool = True
    pyramid_oi_delta_kill_pct: float = -2.0
    pyramid_add_coherence_min: float = 5.0
    pyramid_reentry_coherence_min: float = 6.5
    pyramid_reentry_window_s: int = 86400
    pyramid_reentry_retrace_min: float = 0.30
    pyramid_reentry_retrace_max: float = 0.65
    pyramid_be_buffer_pct: float = 0.004
    pyramid_max_add_attempts: int = 2
    pyramid_scalp_leg_window_s: int = 1800
    pyramid_swing_leg_window_s: int = 14400
    pyramid_atr_period: int = 14
    pyramid_atr_timeframe: str = "15m"
    # Restart orphan seam (2026-09-19): startup-sync-adopted positions get a
    # TERMINAL-state track (staircase complete at birth — adds never fire,
    # kill-switch HARD_EXIT still covers, no SCALE_OUT). False = legacy
    # bit-for-bit (restarts orphan pyramid coverage on the live book).
    pyramid_boot_rebuild_enabled: bool = True
    # Governor 2026-09-20 (market-fork build): the TP1 parent gate's proof
    # standard widens — a position whose stop has ratcheted to breakeven
    # (long: stop ≥ entry; short: stop ≤ entry) has banked the trade by
    # geometry, so adds may begin before TP1 fills. False = legacy
    # tp1_cleared-only bit-for-bit.
    pyramid_add_breakeven_gate_enabled: bool = True
    # 2026-09-19 naked-stop incident (ETH short + ARB long left UNPROTECTED on
    # SoDEX): pyramid SCALE_OUT halved both positions via _record_partial_close
    # but the resting native stops kept the OLD full size; the immune purge then
    # cancelled both live stops as orphan_reduce_only on the size mismatch while
    # the trail/roe-ratchet loops were paused (pyramid owns stops mid-build).
    # pyramid_scaleout_stop_resize_enabled: after a successful scale-out partial
    #   close, replace the native stop at the SAME price for the REMAINING size
    #   (tighten size only, never move the price; fail-open on error — the
    #   software stop guardian still covers the position).
    # orphan_purge_protective_exempt_enabled: a reduce-only order whose side
    #   OPPOSES a live tracked position's side is protective — never purge it
    #   for size mismatch alone (the exchange caps reduce-only fills at
    #   position size, so an oversize RO stop is still fully protective).
    # False on either = pre-fix behavior bit-for-bit.
    pyramid_scaleout_stop_resize_enabled: bool = True
    orphan_purge_protective_exempt_enabled: bool = True
    # 2026-12-19 naked-BCH incident: when a venue's position poll FAILS, that
    # venue's symbols are absent from exchange_open — the immune purge read a
    # failed SoDEX poll as "no position" and cancelled BCH's live protective
    # stop as orphan_reduce_only THREE times (02:39/03:12/05:51, each ~1s
    # after close_detection_degraded fired for the same symbol). Close
    # detection has failed-venue guard (2026-08-18); the purge never did.
    # orphan_purge_failed_venue_guard_enabled: skip orders on symbols whose
    # venue poll failed this cycle (fail-closed — a failed poll can prove
    # neither orphanhood nor debris). False = pre-fix behavior bit-for-bit.
    orphan_purge_failed_venue_guard_enabled: bool = True
    # F07 (2026-12-19 naked-BCH incident, Gideon-QUANT spec, Governor "BUILD
    # IT"): the immune purge cancels a live stop WITHOUT clearing
    # pos.order_ids["stop"], the trail loop re-places only on improvement
    # ticks, roe_ratchet stands down for VOLUME_MAKER, and the recon stop-sync
    # only ADOPTS tighter stops — so a purged stop stayed absent ~2h on BCH.
    # native_stop_absence_repair_enabled: in the recon loop, when the tracked
    # position has stop_price > 0, a stale stop order id, a SUCCEEDED
    # open-orders fetch, a healthy venue poll, no pyramid/mark-scale/treasury
    # ownership, and ZERO opposing-side reduce-only orders resting — re-place
    # the native stop at pos.stop_price (replace is place-first; the stale-ID
    # cancel is harmless). Throttled per symbol. False = pre-fix bit-for-bit
    # (no repair loop at all).
    native_stop_absence_repair_enabled: bool = True
    native_stop_absence_repair_throttle_s: float = 300.0
    # 2026-09-19 stuck-BUILDING incident: XMR/HYPE pyramid tracks sat in the
    # BUILDING phase all night, so owns_stop paused the roe_ratchet on both —
    # ~$1+ of locked profit forgone while ladder targets went unratcheted.
    # WHY safe: both systems are tighten-only (the ratchet caller is hardened
    # to be provably tighten-only — the 1bp mark-side cap is clamped against
    # the live stop), so the tighter stop always wins and they compose. True =
    # the roe_ratchet loop ignores pyramid stop-ownership (emits
    # roe_ratchet_pyramid_exempt per stop improvement on an owned symbol); the
    # trailing-stop loop stays paused (the trail can loosen). False =
    # pre-change skip bit-for-bit.
    pyramid_roe_ratchet_exempt_enabled: bool = True
    # 2026-09-19 stuck-pause incident (UNI/ETH/ARB scale-out'ed and stayed
    # paused FOREVER): SCALE_OUT set unwind_mode but never advanced the phase,
    # so the tracks sat in PAUSE_PHASES and trail/software_tp/time_stop never
    # resumed on the remaining position (the roe_ratchet exemption above
    # already shipped; the rest of the exit stack stayed paused all night).
    # pyramid_scaleout_unpause_enabled: after a successful scale-out, advance
    #   the phase to UNWINDING — pause_exits/owns_stop release, add-leg logic
    #   stays dead (an unwinding pyramid never re-adds), pyramid_closed
    #   journaling still fires at the final close.
    # pyramid_track_qty_sync_enabled: when a size sync adopts a new exchange
    #   size for a symbol with a pyramid track, re-anchor the track's
    #   current_qty (UNI tonight: track believed 5.5, book was 6.0 — future
    #   leg/unwind math read the ghost size). base_qty (the registration
    #   anchor for leg ratios) is never touched.
    # False on either = pre-fix behavior bit-for-bit.
    pyramid_scaleout_unpause_enabled: bool = True
    pyramid_track_qty_sync_enabled: bool = True
    # 2026-09-01 (watchdog proposal coherence-floor-trend-day-conditional,
    # operator-shipped): the Kant coherence floor + c_tier gate earn their
    # 86% accuracy on RANGE days but amputate the trend-day right tail
    # (coherence_floor x trend n=244 +992.8% 7d missed; c_tier x trend n=114
    # +423.1%). Aligned candidates on a locked trend day get a bounded Kant
    # floor relief (never below 2.5) and a c_tier bypass. Recovery suppresses
    # (capital preservation outranks); counter/unknown fail closed.
    trend_day_coherence_relief_enabled: bool = True
    trend_day_coherence_relief: float = 0.5   # Kant floor 3.0 - relief, clamped >= 2.5
    trend_day_c_tier_bypass_enabled: bool = True
    # 2026-09-03 (operator directive, the missed-rally autopsy): the locked
    # 3%-from-midnight verdict is structurally late in the first half of a
    # rally leg — SOL rallied +3.4% in 90min while every trend instrument
    # read 'unknown', the base-rate veto blocked ~46 aligned majors longs
    # 12:00-16:00 UTC, and two cascade shorts fired into the turn. The
    # EMERGING-trend predicate (symbol participates >= sym threshold AND BTC
    # confirms >= btc threshold, same direction) is the leading read:
    # 'aligned' releases the base-rate veto (tide-accel precedent), 'opposed'
    # blocks counter-direction cascade entries + denies the elite override.
    # Crypto-only; tradfi abstains neutral (BTC is the wrong plane).
    emerging_trend_sym_move_pct: float = 1.0
    emerging_trend_btc_move_pct: float = 1.5
    base_rate_veto_emerging_trend_exempt_enabled: bool = True
    emerging_trend_cascade_veto_enabled: bool = True
    # 2026-09-04 (operator directive — bull-run capital utilization): aligned
    # candidates earn a bounded size boost (same x1.25 class as the whale
    # single-direct boost); recovery suppresses. And the peak-ROE stop
    # ratchet (intelligence/roe_ratchet.py): >=3% peak ROE moves the stop to
    # breakeven+buffer, then locks 45/60/70% of peak at 6/9/15% — mechanical
    # give-back control, tighten-only, treasury/Hugo-owned positions skipped.
    emerging_trend_size_boost_enabled: bool = True
    emerging_trend_size_boost: float = 1.25
    roe_ratchet_be_rung_pct: float = 3.0
    roe_ratchet_be_buffer_pct: float = 0.15
    # 2026-09-06 (CEO spec D11): ATR floor on the ROE ratchet — a ratchet stop
    # may never sit closer than this × ATR from the mark. INHERITED from
    # trail_distance_atr (1.0). CLOSED to tuning until shadow gate
    # roe_ratchet_atr_floor has n≥30. Env kill switch ROE_RATCHET_ATR_FLOOR.
    roe_ratchet_min_stop_dist_atr: float = 1.0
    # MFE guardian (intelligence/mfe_guardian.py, census rec #2 2026-10-15 —
    # the "91.6% of stopped positions went green first" live fix): one-writer
    # tighten-only floor registry fed from every open/mark/close, composing
    # with the ROE ratchet (tighter floor wins; fast-cycle abstains —
    # RatchetCoordinator owns those stops). False = pre-module bit-for-bit
    # (tracker is None; every splice site guards on None).
    mfe_guardian_enabled: bool = True
    # 2026-09-15 (Governor directive, Bybit AI model part 5): time-stop loser
    # cutoff SKIPS positions whose symbol is in the _roe_ratchet_owned registry
    # (identity-keyed on opened_at_ms — the ratchet has locked a stop at/above
    # breakeven, so the loser clock is moot). Max-hold still binds. False =
    # pre-bypass system bit-for-bit.
    time_stop_ratchet_bypass_enabled: bool = True
    # 2026-09-04 (watchdog cycle-25 P0): the cascade fast paths bypass the
    # interpreter, so the Gate -1 macro-print calendar block never bound them —
    # three momentum entries fired INTO the NFP print (-$5.53 in 77s). Prints
    # CAUSE liquidation cascades; the fast paths must stand down on BLOCK.
    cascade_calendar_block_enabled: bool = True
    # 2026-09-16 (Governor-endorsed, cascade-post-print-settle-hole-0916):
    # BLOCK stands down DURING the print; the measured leak is the first 30
    # min AFTER — post-print cascade entries [0-30m) n=11 net -$7.57 avg
    # -$0.688 WR 27.3% vs no-event control n=188 avg -$0.149 WR 40.4%; the
    # [30-120m) and [2-12h) arms are POSITIVE, so the band is exactly 0.5h,
    # never wider. False = pre-change system bit-for-bit.
    cascade_settle_band_enabled: bool = True
    cascade_settle_band_hours: float = 0.5
    # 2026-09-17 Governor-approved Phase 1: 0-for-8, -$6.32 pooled post-print
    # T+0-3min census — calendar regime stays BLOCK until event_time + dwell.
    post_print_block_seconds: int = 180
    # 2026-08-22 Trend Offensive ("Hugo", intelligence/trend_offensive.py):
    # confirmed trend day (N>=entry_n of 6 evidences aligned, day_move required)
    # flips doctrine for the aligned direction — size up, base-rate veto
    # downgraded to a size discount, fixed TP ladder + treasury harvest
    # suspended (the trail owns the exit), eviction immunity, conviction grace
    # x grace_mult, pyramid on strength. trend_offensive_enabled=False = the
    # brain never leaves "off" = pre-module system bit-for-bit.
    trend_offensive_enabled: bool = True
    trend_offensive_entry_n: int = 4          # aligned evidences to arm
    trend_offensive_exit_n: int = 3           # hysteresis floor while active
    trend_offensive_confirm_evals: int = 2    # consecutive qualifying evals to arm
    trend_offensive_decay_s: float = 900.0    # evidence below exit_n this long → off
    trend_offensive_size_boost: float = 2.0   # same doctrine as rally graduation (max, never stacked)
    trend_offensive_veto_discount: float = 0.35  # base-rate veto → this size mult
    trend_offensive_grace_mult: float = 4.0   # conviction-review aligned grace
    trend_offensive_pyramid_min_roe: float = 2.0  # aligned runner ROE floor for pre-TP1 adds
    trend_offensive_trail_dist_mult: float = 2.0  # LeBeau Chandelier: aligned runners trail wide
    # 2026-08-27 alt-breadth day_move tiebreak: the majors EW vote reads 0 on
    # an alt-led day (BTC +1.7% while 5+ alts run +10%) and Hugo stays silent
    # because day_move is a required vote. When the majors vote is 0 and >=
    # _min crypto alts have same-direction day moves >= _move_pct, day_move
    # votes that direction. Never overrides a majors vote; both directions
    # qualifying = abstain (divergent tape). False = pre-extension bit-for-bit.
    trend_offensive_alt_breadth_enabled: bool = True
    trend_offensive_alt_breadth_min: int = 5
    trend_offensive_alt_breadth_move_pct: float = 5.0
    # 2026-08-19 Treasury (the accounting department): single owner of profit
    # realization — venue-aware ledger, correlated-cluster harvests, runaway
    # trims, margin recycling. treasury_enabled=False reverts profit-taking to
    # individual software TPs (treasury never activates, nothing suppressed).
    treasury_enabled: bool = True
    # 2026-10-16 (Governor-approved fix (b)): managed-cluster members KEEP
    # their native TP ladder at birth — the 15% ROE stack is unreachable at
    # this book's MFE distribution (TP1 touch 27.7%, median MFE 0.00%) and
    # the at-birth cancel left positions naked (UNI breakeven scratch).
    # True = legacy at-birth treasury_native_tp_cancelled behavior.
    treasury_native_tp_cancel_enabled: bool = False
    treasury_runaway_trim_ratio: float = 0.5   # bank half a runaway, rest runs
    treasury_recycle_enabled: bool = True
    treasury_recycle_margin_util: float = 0.75  # recycle only under margin pressure
    treasury_recycle_min_age_s: float = 2700.0  # 45min stale-flat threshold
    treasury_recycle_flat_roe_band: float = 1.5 # |ROE| <= band = dead capital
    # WHY (2026-09-19 22:03Z defect): the treasury ledger excluded pyramid-
    # paused symbols outright; with 6 of 7 open positions mid-staircase the
    # managed value fell below the activation floor and profit-taking stood
    # down book-wide (treasury_deactivated on a full book). True = the
    # ACTIVATION floor counts ALL open positions (paused included) while the
    # per-symbol MANAGEMENT skip is unchanged (treasury never trades/adjusts
    # a symbol mid-staircase — pyramid owns their exits). False restores the
    # pre-change behavior bit-for-bit.
    treasury_activation_ignores_pyramid_pause_enabled: bool = True
    # Fallback/Legacy Aliases (for Pydantic validation)
    risk_pct: float = 0.03              # 3% risk per trade
    min_coherence: float = 3.5  # Gate 5: lowered for small-account signal flow
    auto_adj_enabled: bool = False  # Enable auto-adjustment position closes (set True after validation)
    funding_carry_threshold: float = 1.5    # min |funding_rate|% to activate carry veto (Gap 4)
    regime_stability_window_s: float = 180.0  # seconds in transitioning before suppression (Gap 6)
    alpha_floor_min_trades: int = 10        # minimum trades before alpha floor applies (Gap 3)
    aftermath_session_bypass_min_coherence: float = 5.0  # min coherence for aftermath to bypass session exclusion
    # 2026-09-15 (Governor directive, Bybit AI structural model): the aftermath
    # two-condition entry gate (intelligence/aftermath_gate.py) — tier-scaled
    # minimum delay + L4 depth recovery + entry-side imbalance before a
    # post-cascade fade entry is eligible. Fail-open on dark data; exception
    # inside the gate = allow. False = pre-gate system bit-for-bit.
    aftermath_gate_enabled: bool = True
    aftermath_gate_imbalance_floor: float = 1.20  # entry-side top-5 ratio floor
    oracle_enabled: bool = True             # ORACLE pre-cascade smart money cluster detector
    oracle_min_subs: int = 3               # sub-signals required to fire oracle cluster signal
    oracle_coherence_boost_strong: float = 1.5   # boost when 4/4 subs align
    oracle_coherence_boost_moderate: float = 0.8  # boost when 3/4 subs align
    sovereign_capital_pct: float = 0.20  # fraction of perp balance allocated to Sovereign perp trades per session
    sovereign_enabled: bool = False      # DISABLED Jul-16: unvalidated 5-min divergence signal caused catastrophic equity losses

    # ── The Chancellor — final capital governance (risk/chancellor.py) ────────
    # Absolute last gate AFTER all sizing, BEFORE every order submission.
    # Nothing overrides a Chancellor veto — not campaign, rally, cascade, or APEX.
    # Drawdown here is PERCENT scale (8.0 = 8%) per Hard Rule 7.
    chancellor_emergency_halt_balance: float = 0.0    # REMOVED (Governor 2026-09-09): floor was
    # anchored to combined equity but balance is per-venue since 2026-08-16 — $150 floored the
    # $110 Aster sleeve into a total halt. 0.0 disables; dd/daily-loss/exposure guards still bind.
    chancellor_veto_drawdown_pct: float = 8.0         # session DD (percent) → VETO
    chancellor_max_daily_loss_pct: float = 0.05       # realized daily loss fraction → VETO
    chancellor_max_symbol_exposure_pct: float = 0.90  # margin per symbol / balance → clamp
    # Governor 2026-09-20: 0.15→0.90 — the 15% clamp vetoed/clamped every SoDEX entry
    # under the new margin doctrine ($82 margin cap on the $550 sleeve). The doctrine's
    # stop-risk guard is the real per-symbol governor; this stays as the hard ceiling.
    chancellor_max_kingdom_exposure_pct: float = 0.90 # total margin / balance → clamp (Governor 2026-09-17: 0.60→0.90)
    chancellor_min_margin_usd: float = 2.0            # post-clamp floor → VETO if below

    # ── Axiom stack (Governor doctrine 2026-09-26) — gate reads via getattr defaults;
    # these knobs give operator control. False on axiom_gate_enabled = legacy bit-for-bit.
    # Governor 2026-09-28: gate → SHADOW. Zero live census behind the reject/resize
    # paths (10th governor in front of execution_decision); evidence loop keeps
    # publishing axiom:* params for observability; graduate only after a 72h
    # shadow census proves the rejections save money.
    axiom_gate_enabled: bool = False
    axiom_sizing_enabled: bool = True
    axiom_symbol_exposure_cap: float = 0.30
    axiom_evidence_loop_s: float = 300.0

    # ── Per-symbol daily trade cap — prevents churn (ETH 35 trades in 5 days)
    max_trades_per_symbol_per_day: int = 4

    # ── Capacity governor (2026-08-23, HYPE/MUBARAK autopsies) ─────────────
    # The cap is a churn guard; these legs exempt evidence-gated TREND
    # participation (intelligence/capacity_governor.py — book grounding in
    # module docstring). All legs suppressed in recovery; all bounded by the
    # per-symbol daily risk budget (Carver: constrain risk, not count).
    daily_cap_day_move_exempt_enabled:  bool = True   # symbol day-move >= trend_day_move_threshold_pct in signal direction
    daily_cap_journal_evidence_enabled: bool = True   # shadow-journal measured cap accuracy per symbol
    daily_cap_journal_evidence_min_n:   int = 10      # Aronson: no verdict on noise
    daily_cap_journal_evidence_max_accuracy: float = 0.35  # relax when the cap is mostly WRONG here
    daily_symbol_risk_budget_pct: float = 1.0         # per-symbol daily stop-risk budget, % of combined balance
    rally_max_graduated_per_direction: int = 2        # HYPE: single slot was contended (slot_taken x141)
    # Mover radar: public-24h-move vs participation, feed-independent
    # (MUBARAK class = silent pipe, HYPE class = blocked pipe — one detector).
    mover_radar_enabled:       bool = True
    mover_radar_threshold_pct: float = 10.0           # |24h move| that names a big mover
    mover_radar_poll_s:        int = 300
    mover_relief_ttl_s:        int = 3600             # blocked-class relief param TTL

    # ── Whale mirror (Deploy 5, 2026-08-29) — fresh-flow detection, LIVE from
    # day one (operator directive): SIZE is the differentiator — the mirror
    # never creates or vetoes an entry, it boosts size on gated candidates
    # when fresh whale flow agrees. Gate deliberately NOT overfit: two fixed
    # boost steps, accuracy review at n≥10 (not 30) slicing boosted vs not.
    # Watched addresses. aster: leaderboard pnl-delta inference (campaign-
    # scoped — dark while the pro campaign is off; detected + abstained,
    # never traded). sodex: unsigned positions snapshots, direct diffs.
    whale_mirror_enabled:        bool = True          # master: polling loop
    whale_mirror_live_enabled:   bool = True          # the size boost alone
    whale_registry: List[Dict[str, str]] = [
        {"address": "0xb79C80a503bf3c62F90A06593fBD7cCefEAb5c8C",
         "venue": "aster", "label": "aster_pro_30"},
        {"address": "0xE1d71a56367736Caa42E3740f1C8a553458dDefd",
         "venue": "aster", "label": "aster_770k_btc_eth_50x"},
        {"address": "0xb79C809AaE7FE060a772C2d4D5a6303cC74D95E6",
         "venue": "aster", "label": "aster_86k_btc75x"},
        {"address": "0x4ea29DE91ac9fbDA5A52EaE81fbA1cbD246124dD",
         "venue": "aster", "label": "aster_146k_eth50x_fresh"},
        {"address": "0xc8F703e16515Dc5F626714ee8A1330DF12aCa38a",
         "venue": "aster", "label": "aster_118k_ena15x"},
        {"address": "0xefe1272b0A0B25f3e7Baa4B04e04b2E28E38a8fF",
         "venue": "sodex", "label": "sodex_whale_1"},
    ]
    whale_aster_poll_s:          int = 300            # leaderboard cadence
    whale_sodex_poll_s:          int = 60             # positions cadence
    whale_aster_symbols: List[str] = [  # leaderboard poll set (operator: DOGE/
        "BTCUSDT", "ETHUSDT", "SOLUSDT", "NEARUSDT", "DOGEUSDT", "TRUMPUSDT",
        "XRPUSDT", "SUIUSDT", "AVAXUSDT", "LINKUSDT", "WLDUSDT", "XMRUSDT",
        "TAOUSDT", "ENAUSDT", "AAVEUSDT", "ZECUSDT", "VIRTUALUSDT",
        "1000PEPEUSDT", "AKEUSDT"]      # TRUMP + alts with potential)
    whale_flow_min_pnl_delta_usd: float = 50.0        # noise floor for Δpnl legs
    whale_flow_min_price_move_pct: float = 0.05       # min |Δprice| for direction inference
    whale_consensus_window_s:    int = 1800           # ≥2 whales same sym+dir inside this
    whale_mirror_single_boost:    float = 1.25        # one DIRECT-leg whale agrees
    whale_mirror_consensus_boost: float = 1.5         # ≥2 independent whales agree
    # Tide-Aligned Consensus (2026-08-30 spec audit): bounded placeholder
    # ladder 1.00/1.05/1.15/1.25 over EFFECTIVE breadth (40% leviathan cap,
    # venue-cluster sqrt(n) deflation — correlated whales = one risk factor).
    # ETF tide amplifies strong consensus or abstains the boost when opposed
    # (never vetoes). tide_consensus_enabled=false = legacy fixed ladder
    # bit-for-bit. Rung economics learned from shadow before any rung moves.
    tide_consensus_enabled:        bool = True
    tac_strong_breadth_floor:      float = 2.0        # eff. breadth for "strong"
    # Whale Position Plane (2026-08-30): address-scoped position resolution
    # — Aster RPC aster_getBalance (tapi.asterdex.com) + Hyperliquid
    # clearinghouseState. Delta engine emits WhaleMirror-contract flows;
    # upgrades the dark Aster inferred leg to DIRECT. Data accrual default.
    whale_positions_enabled:       bool = True
    whale_positions_poll_s:        int = 60
    whale_min_notional_delta_usd:  float = 10_000.0   # WPP emission floor
    # Whale Absorption Signal (2026-08-30): SHADOW-ONLY — true/false
    # absorption discrimination (forced liq window × whale identity × L4
    # refill × stabilization). Emits shadow gate "whale_absorption"; ZERO
    # live orders until graduation (n≥50, EV>+0.15R, CI>0, PF>1.15, OOS).
    whale_absorption_enabled:      bool = True        # shadow accrual
    whale_absorption_min_forced_usd: float = 250_000.0
    whale_absorption_symbols: List[str] = []          # [] = probe symbols
    # Exit side (O'Hara PIN): a DIRECT-leg whale closing the side we hold ends
    # the mirrored thesis → greedy partial harvest while green (Freeman-Shor).
    whale_reversal_harvest_enabled: bool = True
    whale_reversal_harvest_min_roe_pct: float = 1.5   # harvest only while green
    whale_reversal_harvest_fraction: float = 0.5      # bank half, keep the runner
    # Conviction support: fresh DIRECT-leg whale agreement = an informed
    # same-direction signal (thesis ALIVE) for the conviction review — stops
    # the 30-min-clock abandons from churning whale-confirmed names.
    whale_conviction_support_enabled: bool = True
    # 50x consensus probe (Thorp/Vince: leverage ≠ risk — risk = notional ×
    # stop). Margin is equity-SCALED (5% floor $15 cap $50) so the class grows
    # with the book; on a $600 book = $30 margin, $1,500 notional, stop risk
    # ≈ $9+fees ≈ 1.6% — material enough that a runner matters (operator:
    # "$4.50 is too small"). n≥2 consensus only, Aster-routed only.
    whale_probe_enabled:           bool = True
    whale_probe_margin_pct:        float = 0.10       # of aster sleeve equity
    whale_probe_margin_floor_usd:  float = 15.0
    whale_probe_margin_cap_usd:    float = 50.0
    whale_probe_leverage:          float = 50.0
    whale_probe_stop_pct:          float = 0.6
    whale_probe_tp1_pct:           float = 0.8        # R 1.33 vs the stop
    whale_probe_tp2_pct:           float = 1.2
    whale_probe_time_stop_s:       int = 900          # Hasbrouck: ignition decays in minutes
    whale_probe_daily_cap:         int = 3
    whale_probe_max_concurrent:    int = 1
    whale_probe_symbols: List[str] = ["BTC-USD", "ETH-USD", "SOL-USD"]
    # Runner conversion (the 110% mechanism — operator 2026-08-29): at TP2, if
    # the whale consensus is still ALIVE (n≥2, no direct-leg exit), bank the
    # majority and convert the rest to a trailing runner with NO time-stop —
    # the whales hold for weeks at 20-75x; the runner exits on the trail or
    # on a direct-leg whale exit (O'Hara: thesis over).
    whale_probe_runner_enabled:    bool = True
    whale_probe_runner_bank_fraction: float = 0.5     # bank half at TP2, run the rest
    whale_probe_runner_trail_callback_pct: float = 2.5

    # ── SoDEX Campaign Mode ────────────────────────────────────────────────────
    # Activated for exchange trading tournaments / volume campaigns.
    # Prioritizes campaign_symbol with relaxed gates + larger size for volume
    # generation while keeping non-campaign assets on normal rules.
    #
    # CRITICAL: trades held < 1 minute are EXCLUDED from eligible volume.
    # Campaign tuning ensures minimum 2-minute holds + wider stops so
    # exchange bracket orders don't fire on noise in the first 60s.
    # Points = eligible_volume × SOSO_boost.  Maximize both.
    # 2026-09-02 (operator directive): campaign OFF — the relaxed-gate volume
    # path was the day's dominant bleed (SPCX heartbeat fills 23:29/07:07/13:29,
    # -$6.4 combined; conviction_decay cohort). All entries now flow the
    # standard path under Kant/Nietzsche/Chancellor. Re-enable is a one-line flip.
    campaign_mode_enabled: bool = True
    # 2026-11-01: SPCX migrated to Arcus (stock migration). The legacy
    # single-string fallback must NOT default to an Arcus-routed symbol —
    # the campaign bracket path is untested on the Arcus executor, and the
    # mark stores exist for arcus symbols so the fallback would FIRE.
    campaign_symbol: str = "ETH-USD"
    campaign_coherence_floor: float = 1.5       # was 2.5 — SPCX sparse candle data rarely hits 2.5;
                                                  # 1.5 lets any real directional signal through
    campaign_size_boost: float = 2.5             # 2.5× notional ($500/trade)
    campaign_leverage: int = 10                  # max allowed for SPCX
    campaign_signal_throttle_s: float = 30.0     # was 90s — match heartbeat interval for max throughput
    campaign_off_hours_allowed: bool = True      # bypass US-hours gate for volume
    campaign_tp_tighten: float = 1.0             # NO tighten — normal TPs
    campaign_max_hold_min: int = 10              # was 30m — faster turnover = more volume = more points
    campaign_min_hold_min: int = 2               # 2m minimum — volume eligibility
    campaign_stop_widen: float = 1.5             # 1.5× normal stop — survive noise
    # Governor 2026-10-02: "ensure no 250 blocks anywhere" — 250→100. At the
    # resized sleeve (~$132 SoDEX perp + ~$73 Aster = ~$210) a $250 notional
    # floor is structurally unreachable and the campaign balance precondition
    # (balance × margin_pct × lev < floor → skip) halted campaign builds at
    # a ~$248 balance. 100 aligns with the W1 min_trade_notional_usd floor.
    campaign_min_notional_usd: float = 100.0     # Governor 2026-10-02: 250→100
    # 2026-08-18 Phase 2a: conviction-proportional floor. The flat $250 floor
    # inverted sizing — SPCX coh 3.5 floored to $250 while ETH coh 9.69 was
    # crushed to $40 mid-chain. Scale the floor by the same coherence bands
    # that drive conv_mult (≥4.5 → 1.0×, ≥3.0 → 0.75×, else 0.5×) so a 3.5
    # never out-sizes a 9.7 on the same account state. False restores the
    # legacy flat floor.
    campaign_conviction_floor_enabled: bool = True
    # 2026-08-18 churn choke: heartbeat re-entered both directions within
    # seconds of every stop (70 trades/3d, 26% WR, -$2.23) — the directional
    # Livermore block is evaded by ping-pong. Any losing close on the symbol
    # suppresses heartbeat entries for this long.
    campaign_loss_cooloff_s: float = 7200.0

    # ── Campaign Pyramid Engine (SpaceX tournament) ───────────────────────────
    campaign_pyramid_enabled: bool = True          # MFE-based anti-martingale layers
    campaign_pyramid_max_layers: int = 3           # base + 2 adds = 3 total
    campaign_pyramid_min_layer_gap_s: float = 180.0  # 3 min min between layers
    campaign_pyramid_volatility_cap: float = 1.5   # no pyramid if atr/baseline > 1.5
    campaign_pyramid_l1_stop_buffer: float = 0.006  # 0.6% L1 stop (wider than normal)
    campaign_pyramid_breakeven_buffer: float = 0.002  # 0.2% below breakeven for L2/L3

    # ── Campaign Book (2026-09-23, Governor directive: SPCX + ETH/XRP/AMD/UNI) ─
    # Multi-symbol campaign: membership set + budgeted margin + family hedges
    # + self-portfolio handoff. Every False/empty state reproduces the
    # pre-2026-09-23 single-SPCX (or campaign-off) system bit-for-bit.
    # 2026-11-01: SPCX/AMD migrated to Arcus — campaign membership is the
    # SoDEX-routed remainder (ETH/XRP/UNI).
    campaign_symbols: list = ["ETH-USD", "XRP-USD", "UNI-USD"]
    campaign_multi_symbol_enabled: bool = True     # False → legacy single campaign_symbol
    campaign_venue_min_notional_aster: float = 3.0  # $250 SoDEX floor is a size inversion on Aster's $1-min venue
    campaign_margin_budget_enabled: bool = True    # False → no campaign budget (standdown, legacy sizing)
    campaign_margin_frac_base: float = 0.12        # per-position margin = 12% sleeve × conviction ladder
    campaign_book_margin_cap: float = 0.50         # ALL open campaign margin ≤ 50% combined sleeves
    campaign_symbol_margin_cap: float = 0.15       # per-symbol campaign margin ≤ 15% sleeve
    campaign_stop_risk_clamp_pct: float = 0.06     # stop-risk clamp: 6% sleeve ÷ stop distance
    campaign_daily_entries_max: int = 300          # shared UTC-day campaign entry counter (Governor 2026-11-03: 50→300, $200k/day volume target; inside Kant 350/day)
    campaign_hedge_reserve_frac: float = 0.20      # ring-fenced slice of the campaign pool funding family hedges
    campaign_family_hedge_enabled: bool = True     # GREEN/RED family hedge arms (False = standdown, legacy)
    campaign_family_hedge_map: dict = {}           # empty → DEFAULT_FAMILY_HEDGE_MAP in campaign_book
    campaign_hedge_max_harvests: int = 4
    campaign_hedge_cooloff_s: float = 900.0
    campaign_hedge_pain_frac: float = 0.5          # RED arm at bleeding ≥ 0.5 of designed risk
    campaign_self_portfolio_enabled: bool = True   # pyramid staircase complete / TP2 → treasury runner handoff
    campaign_heartbeat_interval_equity_s: float = 30.0   # SPCX/AMD venue cadence
    campaign_heartbeat_interval_crypto_s: float = 60.0   # ETH/XRP/UNI venue cadence
    # Governor 2026-12-18 (W2, Gideon F02-fold): campaign heartbeat fire floor.
    # Dec 14-18: CAMPAIGN = 84% of decisive closes at 16% WR (-$79.83 = 77% of
    # net losses). Heartbeat synth candidates carry fixed coh 3.5, so floor 5.0
    # stands the heartbeat DOWN (churn cohort killed); CAMPAIGN_MIN_COH_FIRE=3.5
    # restores legacy firing bit-for-bit. Refusals shadow-scored from birth
    # (gate campaign_coh_floor). 7-day expectancy review owed.
    campaign_min_coh_fire: float = 5.0

    # ── Execution Alpha Patch feature flags ───────────────────────────────────
    signal_tier_enabled:     bool = True   # SignalTier classification + C-tier skip + tier size mult
    trade_type_enabled:      bool = True   # TradeType tagging (drives time-stop and TP structure)
    dispersion_gate_enabled: bool = True   # DispersionGate: block alts in low-dispersion regimes
    regime_sizing_enabled:   bool = True   # Regime-aware size multiplier table
    streak_sizing_enabled:   bool = True   # Streak compounding: consecutive wins → 1.1x/1.2x/1.3x
    coherence_decay_enabled: bool = True   # CoherenceDecayMonitor: close/trim on signal evaporation
    # Conviction Review v2 (2026-08-22): thesis-tested, regime-conditional abandon.
    # False → v1 bit-for-bit (age>1800s AND ROE<-2% → close).
    conviction_review_v2_enabled:       bool = True
    conviction_decay_aligned_grace_mult: float = 4.0   # Lo: trend-aligned grace = 1800s × this
    conviction_atr_noise_mult:          float = 0.5    # Carver: bleeding = adverse ≥ max(0.4%, this×ATR15)
    conviction_inversion_enabled:       bool = True    # Raschke: counter-verdict + fresh opp signal = thesis dead
    conviction_winner_inversion_enabled: bool = True   # Frazzini mirror: green + inversion = bank the winner early
    conviction_mr_grace_mult:           float = 0.75   # Lo-MacKinlay: mean-reverting path → shorter grace
    volatility_estimators_enabled:      bool = True    # YZ noise band + VR path class in conviction review
    price_discovery_enabled:            bool = True    # Hasbrouck IS sampler on shadow-dual majors
    lppl_enabled:                       bool = True    # Sornette dragon-king boost in explosive readiness
    coherence_decay_trim_winner_enabled: bool = True   # Freeman-Shor: trim 50% of decaying winners (False = log-only)
    aster_book_anchor_enabled:          bool = True    # anchor aster entries to ≤250ms L4 mid, not the 1Hz mark
    aster_maker_first_enabled:          bool = True    # Aster entries attempt GTX at touch first (maker 0% vs taker 0.04%)
    sodex_maker_first_enabled:          bool = True    # SoDEX crypto entries attempt GTX at touch first (execution audit 2026-09-22: taker tax on ~every entry)
    aster_maker_timeout_s:              float = 8.0    # fill window before cancel + one taker retry
    maker_first_certainty_threshold:    float = 9.0    # coherence at/above which maker-first is skipped for market certainty (was hardcoded 7.5 — execution audit 2026-09-22)
    guardian_fill_hook_enabled:         bool = True    # register provisional Position at fill-confirm so the stop guardian covers the native-stop window (execution audit 2026-09-22)
    asymmetric_tps_enabled:  bool = True   # Asymmetric TP engine (Phase 2 — replaces fixed TPs)
    dynamic_stops_enabled:   bool = True   # Dynamic ATR stops per trade-type (Phase 2)

    # ── Campaign engine knobs (2026-09-26 unified campaign build) ──
    # Purely additive block. Field defaults mirror each brain's getattr/
    # constructor default EXCEPT master gates, which launch True per Governor
    # directive (each brain's internal False path remains the bit-for-bit
    # kill switch).

    # fast_cycle_engine.py
    fast_cycle_enabled: bool = True              # master gate (module default False; launch True)
    # Governor 2026-09-28: 7.00 → 50.00 — "fees should not halt trading
    # i can spend from 20 - 50 on fees". Top of his stated range; the
    # gauge still measures net drag, the standdown still exists, it just
    # binds at 50/100k (0.5bps net) instead of 7.
    # Governor 2026-10-10: 50.00 → 15.00 — fee doctrine "$15 per $100k
    # notional (NET)". Same net-of-PnL semantics (gauge = fees − realized
    # PnL per 100k windowed volume), same strictly-greater breach, same
    # $10k abstain floor; all volume still counts toward rebate.
    # Governor 2026-10-15: 15.00 → 50.00 + epoch re-anchor — the window
    # printed $55.5/100k NET (vol $14.9k, fees $4.66, pnl −$3.62) and caged
    # the fleet 2,145×/3h at $0 volume during the $500 scaling week; the
    # 10-13 $15 doctrine was strangling SoPoints accrual, so the budget
    # returns to the pre-10-13 $50 with a fresh evidence base.
    # Governor 2026-10-17: "increase the 15usd budjet to 80usd" — 50.00 →
    # 80.00. Binds only when fast_cycle_fee_governor_enabled is flipped True
    # (the cage is dead by default per the same-day RC1 ruling); the gauge
    # telemetry threshold follows.
    fast_cycle_fee_budget_per_100k: float = 80.00
    fast_cycle_cage_min: float = 3.0
    # Fee PLANNING rates — deliberately the paste's doc-headline numbers
    # (0.02%/0.05%), NOT the live quote. Governor directive 2026-09-26:
    # "calculate at higher fees so the bot is forced to trade cleaner" — every
    # candidate must clear EV and the 3x-roundtrip stop floor at the HIGHER
    # assumed cost; the live venue actually charges 0.012%/0.04% (probe
    # 2026-09-26, pre-staking-discount), so realized fees beat plan.
    fast_cycle_maker_fee_rate: float = 0.0002
    fast_cycle_taker_fee_rate: float = 0.0005
    fast_cycle_stop_fee_floor_mult: float = 3.0
    # Governor 2026-10-02 (pm): floor 1000 -> 10000. In the WINDOWED era the
    # window resets every epoch/7d and the fleet trades small — the $1k floor
    # (calibrated for the lifetime bucket) let a noise-grade sample lock the
    # fleet: window vol $1,598 (~8 round trips) + one losing session printed
    # 226/100k > budget 50 -> 532 fee_budget_breach standdowns, and standdowns
    # freeze volume so the ratio can never heal (7-day self-lock). At $10k
    # (~50 round trips) the ratio is a real sample before the governor binds.
    fast_cycle_fee_min_volume_usd: float = 10000.0
    # Governor 2026-10-02: "aria has been down becuase of capital constraint"
    # — root cause was the fee governor's LIFETIME net-cost ratchet: the
    # pre-09-28 conveyor fleet (2,032 evictions / 3 fills) churned −$21.44 of
    # realized PnL into the lifetime bucket, pinning net cost at $89/100k and
    # standing down all 8,027 candidates on 2026-10-01 with zero approvals.
    # The resized fleet can never earn its way back under a lifetime
    # denominator. Fix: rolling-window measurement + epoch anchor.
    # window_s = rolling window for the fee-governor measurement (7d).
    # window_s <= 0 = legacy lifetime-cumulative mode bit-for-bit.
    fast_cycle_fee_governor_window_s: float = 604800.0
    # Governor 2026-10-02: epoch anchor 2026-10-02T00:00:00Z — ledger rows at
    # or before this instant are excluded from the windowed measurement even
    # when they fall inside the rolling window (the dead fleet's record does
    # not carry into the resized fleet's evidence base). 0.0 = no epoch
    # floor (window alone).
    fast_cycle_fee_epoch_ts: float = 1792195200.0  # 2026-10-17T00:00:00Z (re-anchored from 2026-10-15, Governor 2026-10-17)
    # Governor RULING 2026-10-17 (RC1): the cumulative budget cage is DEAD —
    # drawdown is the only globally binding constraint. 204
    # fee_budget_breach standdowns / 0 approvals in the 3h post-boot window:
    # collective punishment of independent-EV trades. Default False = the
    # gate never fires; step-3b per-trade fee_floor (stop_frac < 3x
    # round-trip) survives as the marginal cost discipline and the gauge
    # keeps measuring (budget_ok telemetry) for the CEO's Q2 replacement
    # design. True = legacy cage bit-for-bit.
    fast_cycle_fee_governor_enabled: bool = False
    fast_cycle_max_concurrent: int = 6
    # Governor 2026-09-26: "margin per trade should be higher than 8" — set to
    # the ladder rung m=(P−reserve)/6 = (350−20)/6 = $55. NOTE: 6×$55=$330 =
    # free margin exactly — the 6th slot self-limits on any fee debit
    # (fail-safe); 5 slots is the steady-state top rung. Wave-2: dynamic rung
    # as the pool compounds/shrinks.
    # Governor 2026-09-27: "redduce margin to 250 usd this is my sodex
    # balance" (USDC $313.69) — pool 350→250 caps the filled book at
    # 250/55 = 4 concurrent; 6×$55=$330 exceeded the venue's real av
    # ($298.97) and was the 7.3k insufficient-margin reject class.
    # Governor 2026-10-01 critical resize: "work with a 150 usd budget...
    # balance is actually 200" — flat fallback margin 55→30, matching the
    # rescaled ladder rungs (25/25/25/25/20/20). Only read when the caller
    # passes no proposed margin (fleet specs arrive pre-scaled).
    fast_cycle_margin_per_trade: float = 30.0
    # Governor 2026-10-01: pool 300→150 — the filled-book envelope matches
    # the $150 campaign budget doctrine; binds at 150/30 = 5 concurrent at
    # full strength, and floats with the W1 equity mult underneath.
    fast_cycle_pool_usd: float = 150.0    # Governor 2026-10-01: 300→150
    # Governor 2026-09-27: "also reduce leverage to 15x max" — flat cap over
    # the cage ladder (was 15/20/28/38). 0 = legacy cage ladder bit-for-bit.
    # Governor 2026-09-28 reversal: "for btc you can increase to 20x same as
    # eth the doxs changed" — BTC campaign trades = 120 margin × 20x.
    fast_cycle_max_leverage: int = 20
    # Governor 2026-09-28: "eth has 40x available on sodex its a new
    # development" — per-symbol overrides over the flat cap ("ETH-USD:40").
    # Empty = flat cap for every symbol bit-for-bit.
    fast_cycle_max_leverage_by_symbol: str = "ETH-USD:40"
    fast_cycle_taker_exit_frac: float = 0.75

    # ── LANCER trade class (2026-10-04, Governor-approved SHADOW-ONLY) ──
    # The counterfactual instrument for the September census verdict (91.6%
    # of stopped trades went green first — exits amputate right tails):
    # wide stop + no TP1 + trail-only + venue-argmax leverage, measured on
    # the rotation + QNT-class structural signal stream. Cascade class is
    # hard-excluded (census: coin flip). Spec: memory
    # project_20261004_lancer_spec.md. Brain: intelligence/lancer.py.
    lancer_shadow_enabled: bool = True   # the measurement — safe from birth
    # LIVE path — FUTURE, DARK. Governor-gated at n=50 (EV > +0.15R, CI
    # excl 0). False from birth; flipping this without endorsement is a
    # hard-rule violation. The envelope below is pre-locked (Amendment 3)
    # and binds the SHADOW's admission too, so the cohort matches what the
    # live path could actually take.
    lancer_enabled: bool = False
    lancer_sleeve_max_margin_pct: float = 0.05   # <=5% of book margin (dark)
    lancer_max_concurrent: int = 1
    lancer_max_per_day: int = 3
    lancer_no_reload_same_day: bool = True       # after stop-out, same symbol
    # Shadow geometry: stop = max(atr_mult x ATR15/mark, floor); 20x +
    # 1.2% stop dies in noise, so the floor is 4% (effective ~10-12x on
    # majors; 15-20x only on tight-ATR 25x-tier symbols).
    lancer_stop_atr_mult: float = 1.0
    lancer_stop_floor_pct: float = 0.04          # FRACTION (0.04 = 4%)
    lancer_timeout_h: float = 72.0               # flat-close horizon

    # ── RUNNER eligibility — RES score (2026-10-10, Governor order "build
    # all paths live and in shadow") ──
    # The ex-ante runner classifier (wave-1 quant spec §1): RES =
    # 0.25·T + 0.20·R + 0.15·C + 0.15·W + 0.15·P + 0.10·F with hard vetoes
    # (tide opposed / whale crowding ≥90pct against). September census: the
    # right tail carries 92% of gross positive PnL and exits amputate it —
    # RES decides which positions earn the ROE-ratchet runner doctrine and
    # stamps the entry features outcomes.db lacks. Brain:
    # intelligence/runner_eligibility.py (zero-I/O, fail-closed).
    runner_eligibility_enabled: bool = True   # shadow tagging — safe from birth
    # LIVE exit-path effect (demote runner → standard exits on re-eval <
    # tight / abort floors) — DARK from birth, Governor-gated. Flipping
    # this without endorsement is a hard-rule violation.
    runner_demotion_enabled: bool = False
    runner_res_runner: float = 0.70           # RES ≥ this → RUNNER
    runner_res_tight: float = 0.45            # RES < this → standard+tight flag
    # Pyramid add-path counterfactual: the parallel runner plan (fixed-pct
    # +4.5/+9/+12% triggers at 0.30/0.20/0.10 base, tp1 shadow-override,
    # fr-only warmup, whale mult 1.0, 25% runner kept). Shadow-only —
    # extends pyramid_add_shadow; ZERO live add effect.
    runner_plan_shadow_enabled: bool = True

    # ── WAVE-2 SPLICE knobs (2026-10-10, splice-completion lane) ──
    # Router exempt-class loss leash (SOL 2026-10-10 incident — a VOLUME_MAKER
    # exempt-class short sat −3% of book into a recovering market while every
    # exit module stood down; Governor order "ensure this does not repeat at
    # larger size"). An exempt-class position whose loss breaches EITHER bound
    # LOSES its exit-module exemption until that position closes — the leash
    # adds no second exit doctrine, it flips the exemption read to False so
    # the standard doctrine resumes. Brain: intelligence/router.py
    # leash_verdict / LeashLatch. Event: router_exempt_leash_tripped (300s).
    router_exempt_leash_enabled: bool = True
    router_exempt_leash_book_pct: float = 0.015   # uPnL ≤ −1.5% of book
    router_exempt_leash_roe_pct: float = 0.25     # ROE ≤ −25% of margin
    # Rotation coherence scalar (wave-1 quant spec §2) — SHADOW-only compute
    # + hysteresis folded at the market_context_loop cadence; ZERO gate
    # consumption (logging only, graduated later on evidence). Brain:
    # intelligence/rotation.py rotation_scalar / RotationScalarHysteresis.
    rotation_scalar_enabled: bool = True
    rotation_scalar_sample_s: float = 60.0        # min seconds between samples
    rotation_scalar_state_path: str = "logs/rotation_scalar_state.json"

    # ── PARASITE SCALPER (Three-Layer Phase 1, 2026-10-10) — LIVE ──
    # Governor order 2026-10-10: "the scalper should begin working aside
    # campaign trades today live not shadow only". The brain
    # (intelligence/parasite_scalper.py) grades the fleet's wake every 240s
    # and journals every verdict (shadow plane, always on); the executor
    # (intelligence/scalper_executor.py) routes Grade-A grades to the venue
    # inside the sealed envelope below. Grade-B stays shadow-journaled.
    scalper_shadow_enabled: bool = True    # measurement plane; False = bit-for-bit no-op
    scalper_enabled: bool = True           # EXECUTION — Governor live order 2026-10-10
    scalper_min_score_live: int = 70       # Grade-A-only live floor
    scalper_max_concurrent: int = 7        # live + shadow admission ceiling — Governor 2026-10-15 ($500 scaling week; margin per scalp derives from max($2, budget/max_concurrent), so 7 heads split the 6%-balance budget ~$4.29 margin each at $500)
    scalper_min_notional_usd: float = 18.0  # per-scalp notional band …
    scalper_max_notional_usd: float = 90.0  # … clamped into [18, 90] (Governor 2026-10-17: "increase the 8usd for scalps too minimum 18 maximum 90")
    scalper_margin_budget_usd: float = 50.0 # hard total scalp margin clamp (2026-11-01 Governor agenda: 18→50 — at 1-3 concurrent heads the $15 margin intent now binds ($50/3=$16.67); 18/7=$2.57 was crushing every scalp to dust and polluting the loss-as-signal evidence base)
    scalper_max_leverage: int = 8          # class cap
    # Engine intent shaping (shadow cohort mirrors the live envelope):
    scalper_margin_usd: float = 15.0       # per-scalp intent margin (Governor msg-992 2026-10-22: "increase margin from 5usd to 15" — loss-as-signal scalps BCH/SUI/BONK all profitable at the small size; notional intent 15×8=120 → clamped at the 90 band ceiling)
    scalper_budget_usd: float = 50.0       # engine budget mirrors the live clamp (2026-11-01: 18→50 with scalper_margin_budget_usd)
    scalper_leverage: int = 8              # intent leverage (brain clamps ≤8)
    scalper_entry_ttl_s: float = 300.0     # janitor: cancel an unfilled entry after this

    # ── PROP→SoDEX SNIPER (SHIP-WITH-GATES, 2026-11-08) ────────────────
    # Brain: intelligence/prop_trend_bridge.py. Integrator:
    # intelligence/prop_sniper_integrator.py — BOOST never override into
    # the Grade-A / scalper path. Default OFF for live fire; shadow
    # journals when prop_sniper_enabled. Never writes harness state.
    # Env: PROP_SNIPER_ENABLED / PROP_SNIPER_LIVE_ENABLED /
    # PROP_SNIPER_SNAPSHOT_PATHS / PROP_SNIPER_BIG_BET_GATE_ENABLED /
    # PROP_SNIPER_COH_BIG.
    prop_sniper_enabled: bool = True           # shadow/brain path
    prop_sniper_live_enabled: bool = False     # LIVE boost/inject; Governor arm
    prop_sniper_snapshot_paths: str = ""       # comma paths to army snapshots
    prop_trend_bridge_enabled: bool = True     # brain kill (integrator owns live)
    # PropTrendBridge probe-class gate (ATS-21): when True, refuse to arm
    # on legs whose published coherence_at_entry ≤ coh_big (probe squat
    # evidence). Missing coherence fail-OPEN. Default OFF = pre-gate
    # bit-for-bit.
    prop_sniper_big_bet_gate_enabled: bool = False
    prop_sniper_coh_big: float = 7.0
    prop_sniper_leverage: int = 15
    prop_sniper_margin_cap_usd: float = 70.0

    # volume_engine.py (constructor-param knobs per module docstring)
    volume_engine_enabled: bool = True           # master gate (no getattr in module; constructor default True)
    volume_ledger_path: str = "logs/volume_ledger.jsonl"
    volume_snapshot_path: str = "logs/volume_gauge.json"
    volume_weekly_target_usd: float = 1400000.0    # Governor 2026-11-03: $200k/day × 7 (was $50k-80k/week band midpoint)

    # spread_oracle.py
    spread_oracle_enabled: bool = True           # master gate (module default False; launch True)
    spread_oracle_min_obs: int = 30
    spread_oracle_warn_multiple: float = 3.0

    # bybit_lens.py
    bybit_lens_enabled: bool = True              # master gate (module default False; launch True)
    bybit_lens_min_operator_notional: float = 50.0
    bybit_lens_funding_extreme: float = 0.0005
    bybit_lens_oi_spike_pct: float = 15.0
    bybit_lens_basis_note_pct: float = 0.0015

    # cross_side_scanner.py
    cross_side_scanner_enabled: bool = True      # master gate (module default False; launch True)
    cross_side_same_symbol_enabled: bool = True  # Governor ruling 2026-09-26: same-symbol probes at different levels = two trades; NEVER default False
    cross_side_budget_frac: float = 0.30
    cross_side_budget_floor_usd: float = 2.0
    cross_side_budget_cap_usd: float = 8.0
    cross_side_level_band_pct: float = 2.0

    # anticipator.py — master gate launch True per the Governor's GO-all-waves
    # directive (module getattr default is False; the brain's internal False
    # path remains the bit-for-bit kill switch).
    anticipator_enabled: bool = True
    # Governor 2026-09-28 evening (price-relationship audit): 0.5→0.3 — the
    # staggered-cascade tiers sit at 0.3/0.5/0.8/1.2% and the audit measured
    # the resting fleet 1.6-4.3% deep; 0.3% is the innermost cascade rung,
    # still outside the standard path's immediate-touch turf.
    anticipator_min_distance_pct: float = 0.3
    # Governor 2026-09-28 evening: 2.5→1.2 — the audit's prescription
    # ([0.3%, 1.2%] band + drift eviction, his AskUserQuestion ruling).
    # 1.2% is the outermost cascade tier; deeper levels locked margin with
    # zero intraday fill probability (the 1.6-4.3% drift class).
    anticipator_max_distance_pct: float = 1.2
    anticipator_stale_s: float = 2700.0          # 45 min — also spec ttl
    anticipator_max_age_s: float = 14400.0       # 4h absolute cap
    anticipator_max_per_symbol: int = 4
    anticipator_max_global: int = 12
    anticipator_cage_min: float = 3.0
    anticipator_stop_atr_frac: float = 1.0
    anticipator_margin_usd: float = 30.0   # Governor 2026-10-01 resize: 55→30, aligned to fast_cycle_margin_per_trade
    # Governor 2026-10-01 critical resize ("work with a 150 usd budget...
    # balance is actually 200"): the 6-row ladder rescales ~0.45× —
    # XRP/ETH/TRX/LINK:25, NEAR/SOL:20, Σ=140 ≤ the $150 budget so all six
    # slots still rest at full strength simultaneously (the ladder
    # doctrine). Full-strength rungs clear the $10 dust floor even at the
    # 0.6 W1 clamp (20×0.6=12); sub-full strength at low mult dies
    # unplaced (fail-safe, designed). W1 float scales every rung.
    anticipator_margin_usd_by_symbol: str = "XRP-USD:25,ETH-USD:25,TRX-USD:25,LINK-USD:25,NEAR-USD:20,SOL-USD:20"
    # Governor 2026-09-28 dust floor ("i saw a trade worth 2usd 15x that is
    # dustt we need volume the safest way possible"): fleet specs whose
    # strength-scaled margin lands below this die unplaced — a $2 margin at
    # 15x mints $30 notional the fee leg eats. 0.0 = legacy no-floor.
    anticipator_min_margin_usd: float = 10.0
    anticipator_entry_nudge_pct: float = 0.05
    anticipator_residual_complete_frac: float = 0.6
    anticipator_residual_chase_pct: float = 0.003  # FRACTION (0.003 = 0.3%), not percent

    # ── Anticipator resilience (2026-09-27, campaign-killer repair) ──────────
    # The fleet's first 3h: 0 fills (558 placed / 548 evicted / 705 rejected)
    # — resting orders were invisible to margin accounting, the capacity
    # conveyor evicted the median order 40-80s after placement, and the
    # leverage set/place/restore storm left fills at indeterminate leverage.
    # Every knob below is kill-switched: False/0.0 = pre-repair bit-for-bit.
    anticipator_level_coverage_enabled: bool = True    # C: level-coverage idempotency (keystone)
    anticipator_level_tolerance_pct: float = 0.1       # level bucket tolerance (PERCENT scale)
    anticipator_min_rest_s: float = 300.0              # D: eviction grace; 0.0 = legacy
    anticipator_margin_preflight_enabled: bool = True  # A: av check + reserved-this-tick
    anticipator_margin_buffer_usd: float = 5.0         # A: headroom below venue av
    # Governor 2026-09-27: TOTAL campaign margin ceiling — resting fleet
    # (ocm) + filled book (engine debited, cm) + the candidate's own margin
    # must fit inside $250. The av-preflight alone reads a 5s-stale cache
    # while a tick places ~6 orders; this budget is deterministic and needs
    # Governor 2026-10-01 critical resize: "work with a 150 usd budget...
    # balance is actually 200" — budget 300→150. The ceiling floats with
    # the W1 equity mult: 150×1.0 at the $200 book, [90, 195] across the
    # [0.6, 1.3] clamp. 0.0 = disabled (legacy av-only preflight).
    anticipator_margin_budget_usd: float = 150.0
    anticipator_min_order_notional_usd: float = 50.0   # A: venue shrink-dust floor
    anticipator_dust_sweep_enabled: bool = True        # A: cancel sub-floor resting fleet rows
    anticipator_leverage_hold_enabled: bool = True     # E: set-and-hold, idle-only restore
    # 2026-09-28 conveyor kill (Governor "ship l3"): same-bucket strength
    # re-reads NEVER evict a resting incumbent — measured 2,076 placed /
    # 2,032 evicted / 3 filled in 19h; the refresh's whole value is <= +$14
    # margin while the venue queue position resets every ~6min cycle.
    # True = legacy 0.15-delta in-place upgrade conveyor.
    anticipator_inplace_upgrade_enabled: bool = False

    # ── Fleet balance scaling (2026-09-30, Governor directive "reduce the
    # balance slightly per trade... allow it to scale as balance increases or
    # reduced", ultrathink + AskUserQuestion ruling: −10% now) ─────────────
    # The campaign fleet's fixed-USD sizing was an anti-martingale ratchet:
    # each $50 slot grew as a fraction of the shrinking sleeve (the 09-29
    # net-long cluster — 6 × $44-55 fixed margins, −$23.22 on ~$500). One
    # multiplier clamp(combined_equity / ref, min, max) floats the four
    # fixed-USD surfaces: fleet rung margins (plan_fleet), the flat fallback
    # margin + engine pool (entry_verdict), and the deterministic margin
    # budget (both placement preflights). Governor 2026-10-01 re-anchor
    # ("balance is actually 200... increase in capital scales the bots
    # margin"): ref=200 → mult = 1.0 at the current book, rising to the
    # 1.3 cap at $260 and floored at 0.6 at $120 — capital growth scales
    # every margin surface up, drawdown scales them down (fixed-fractional,
    # Vince). Anchor is the phantom-guarded combined equity cache (5s), NOT
    # av — av self-tightens as the fleet deploys (pro-cyclical). The
    # venue-level av preflight still binds as the reality ceiling
    # underneath. Dark/zero equity → sticky last-good mult (initial 1.0).
    # False = legacy fixed-USD bit-for-bit.
    fleet_balance_scaling_enabled: bool = True
    fleet_balance_ref_usd: float = 200.0
    fleet_balance_mult_min: float = 0.6
    fleet_balance_mult_max: float = 1.3

    # ── Fleet geometry repair (2026-09-28 evening, price-relationship audit) ──
    # Drift eviction: a resting fleet row whose distance from mark has grown
    # BEYOND the placement band (max_distance_pct) is evicted this tick
    # regardless of age — the audit measured the fleet resting 1.6-4.3% deep
    # while the stale-cancel needs 45min age AND a 0.5% away-move, so young
    # orders drifted for their whole TTL. Young orders inside min_rest_s
    # grace are exempt (the conveyor-killer protection stands). False =
    # legacy bit-for-bit.
    anticipator_drift_evict_enabled: bool = True
    # Fleet exclusions (Governor 2026-09-28 evening): comma-separated symbols
    # the campaign fleet never plans (DOGE removed from the volume campaign —
    # the audit's cascade tier map has no DOGE rung). Matches the full
    # ("DOGE-USD") or base ("DOGE") form. Empty = legacy.
    # ZEC-USD added 2026-09-29 (Governor order-audit directive "cancel or
    # reprice ZEC $1,400.70"): ZEC −9.33%/24h, −5.14% today — a resting long
    # bid 0.4% under price fills INTO the cascade. Excluded until the P3
    # knife filter (day-move guard on fleet entries) ships.
    anticipator_fleet_exclusions: str = "DOGE-USD,ZEC-USD"
    # Hourly funding clock gate (Governor 2026-09-28 cybernetic paste): SoDEX
    # funding settles HOURLY — positions must be open at :00 to collect/pay,
    # and the settlement window reprices the book. No NEW fleet placements
    # from :55 to :02; exits and cancel-side maintenance are never gated.
    # False = legacy bit-for-bit.
    anticipator_funding_clock_gate_enabled: bool = True

    # ── Coherence gate (2026-12-23, F-A — Governor "wire coherence into the
    # campaign logic for better efficiency") ─────────────────────────────
    # The fleet was coherence-blind: both-sides resting limits at cluster
    # levels filled adversely in trending markets (lifetime n=1313, WR 16%,
    # net −$91.66 = the book's dominant bleed). plan_fleet now takes the
    # direction-conditional measured coherence per side (the SCH-3
    # _fp_measured_coherence source):
    #   counter-side suppression — the OPPOSITE side measures ≥ floor while
    #     this side is blind/sub-floor → the level rests unplaced
    #     (SkipReason "coherence_counter_side"); both-sides-strong never
    #     suppresses (a two-sided measured market keeps both).
    #   margin scaling — aligned side (coh ≥ aligned_min) ×aligned_boost;
    #     blind side (unmeasurable) ×blind_mult (fail-safe: smaller, never
    #     bigger); measured sub-floor side unscaled.
    # False = legacy coherence-blind fleet bit-for-bit.
    anticipator_coherence_gate_enabled: bool = True
    anticipator_coherence_counter_floor: float = 4.0
    anticipator_coherence_aligned_min: float = 4.0
    anticipator_coherence_aligned_boost: float = 1.25
    anticipator_coherence_blind_mult: float = 0.75

    # ── Late-fill orphan repair (2026-09-28, L1+L2) ──────────────────────
    # The eviction conveyor's confirmed cancel can still race a fill: the
    # fleet row + OrderSpec geometry are destroyed, the intent is stamped
    # "rejected", and reconciliation adopted SIZE ONLY — naked, ownerless,
    # firewall-misclassified (live victim: ARB long −31% ROE, 2026-09-28).
    # L1: provenance registry + journal re-arm at the reconciliation
    # adoption site (ownership + ATR protective stop + intent with
    # provenance=anticipator_late_fill BEFORE the operator firewall reads).
    # L2: stop-less adopted positions get synthesized stop geometry
    # (max(2%, 1.0×ATR15/mark, venue min) from fill mark) so the fork/budget
    # RED pain-harvest can arm. Both False = pre-repair bit-for-bit.
    latefill_provenance_repair_enabled: bool = True   # L1 master
    latefill_stop_synth_enabled: bool = True          # L2 master
    latefill_eviction_ttl_s: float = 900.0            # provenance recency window

    # ── E3 VWAP mean-reversion loop (2026-12-23, F-B — Governor "we should
    # have mean reversion"; doctrine brain intelligence/vwap_reversion.py,
    # data plane data/session_vwap.py) ────────────────────────────────────
    # The equity-perp fade: price stretched >= trigger from the 13:30-20:00
    # UTC session VWAP → LIMIT entry at touch, fixed adverse stop, reversion
    # TP, hard 3600s time stop, vwap-cross early exit (900s min-hold guard).
    # v1 scope: SoDEX-routed eligible symbols only (AMD live; NVDA/COIN/
    # MSTR/HOOD Arcus-migrated 2026-11-01 — the Arcus venue contract is a
    # separate build). Own margin sizing — FastCycleEngine.entry_verdict is
    # REJECTED for this loop (cage_min 3.0 momentum doctrine kills MR
    # geometry at ~0.6 cage). False = pre-module bit-for-bit.
    vwap_mr_enabled: bool = True
    vwap_mr_symbols: str = "AMD-USD"          # SoDEX-routed slice of ELIGIBLE
    vwap_mr_margin_usd: float = 20.0          # margin per fade entry (lev 5)
    vwap_mr_margin_budget_usd: float = 60.0   # resting-fleet margin ceiling
    vwap_mr_entry_ttl_s: float = 120.0        # resting LIMIT cancel window
    vwap_mr_tick_s: float = 30.0              # loop cadence
    vwap_mr_min_bars: int = 15                # VWAP must see 15 bars min
    vwap_mr_max_deviation_pct: float = 8.0    # |dev| beyond = plane mismatch
    vwap_mr_reject_cooloff_s: float = 300.0   # per-symbol after a rejection
    # SoDEX equity perps are quote-driven micro-turnover planes ($2-9K/day):
    # real volume is often 0 on 1m bars and vwap_accumulate ignores v<=0 —
    # a strict volume feed leaves the VWAP dark forever. True feeds
    # volume=max(v,1.0) (time-weighted anchor; real volume used when >0).
    vwap_mr_unit_volume_bars: bool = True
    # Native protective stop at EVERY mid-session untracked adoption not
    # already covered by the latefill repair (boot-parity — the software
    # guardian alone left the book naked exchange-side on a dead process:
    # LINK short 37.1 @ 7.869, 2026-12-19). False = pre-fix bit-for-bit.
    untracked_native_stop_enabled: bool = True

    # ── Router R1 (2026-09-28, Governor one-class-one-doctrine) ──────────
    # intelligence/router.py assigns each symbol at most ONE strategy class
    # (VOLUME_MAKER / STRUCTURAL_HOLD / STRUCTURAL_SHORT) published to
    # router:class:{symbol} param keys; roe_ratchet / conviction_decay /
    # graduation-boost stand down for exempt-class symbols (the 2026-09-28
    # Aster churn class: 304 ratchet arms/19h, ENA/ZEC clock abandons,
    # VIRTUAL ×2.0 graduated re-entry → portfolio_loss_cut). All False =
    # pre-router system bit-for-bit.
    router_enabled: bool = True                 # master: no assignments published/read
    router_exit_exemptions_enabled: bool = True  # the three exemption splices
    router_class_ttl_s: float = 14400.0          # 4h param-key TTL (refresh re-publishes)

    # ratchet_coordinator.py
    ratchet_coordinator_enabled: bool = True     # master gate (module default False; launch True)
    ratchet_rungs: str = "10,20,30,50,80,100"
    ratchet_emit_tolerance_roe: float = 2.0
    ratchet_cross_side_budget_frac: float = 0.30
    ratchet_min_price_move_pct: float = 0.5

    # signal_synthesizer.py
    signal_synthesizer_enabled: bool = True      # master gate
    synth_compression_enabled: bool = True
    synth_compression_threshold_pct: float = 10.0
    synth_compression_bonus_mult: float = 1.25
    synth_composite_floor: float = 0.55
    synth_composite_cap: float = 1.40

    # market_families.py
    family_engine_enabled: bool = True           # master gate (module default False; launch True)
    family_map: dict | None = None               # None → built-in family map in market_families
    family_min_leader_move_pct: float = 0.4
    family_member_moved_frac: float = 0.5

    # funding_premium.py
    funding_premium_enabled: bool = True         # master gate (module default True)
    funding_premium_spike_bps: float = 5.0
    funding_extreme_hourly_rate: float = 0.0008
    funding_flip_min_samples: int = 2

    # adl_lens.py
    adl_lens_enabled: bool = True                # master gate (module default True)
    adl_upnl_ref_usd: float = 50.0
    adl_leverage_ref: float = 38.0
    adl_score_warn: float = 0.70
    adl_roe_warn: float = 80.0
    adl_partial_frac: float = 0.50
    adl_event_big_usd: float = 100000.0
    adl_staged_threshold_usd: float = 100000.0

    # obob_governor.py
    obob_governor_enabled: bool = True           # master gate (module default True)
    # Governor 2026-09-26 (evening): "daily loss should also be moved to 15%"
    # — the cap is 15% OF THE POOL, so it scales as winners grow the pool
    # ("every winning trade also increases the pool"). Launch pinning:
    # 0.15 × $350 = $52.50/day (supersedes the fixed-$50 reading of the
    # earlier "$50 for the $1M line" lock — same number to within a dollar;
    # the Cage Equation ceiling barely moves). Derivation rule for the
    # coordinator: loss_cap_usd = obob_daily_loss_cap_pct × fast_cycle_pool_usd,
    # recomputed whenever the pool ledger marks a new high. Survivorship:
    # 6.7 max-loss days on the $350 pool. NOTE: R9 still routes campaign PnL
    # into the main book's 5% daily-loss ledger — a $52 campaign loss day
    # trips the main veto (fail-closed by design; exemption needs a separate
    # Governor ruling).
    obob_daily_loss_cap_pct: float = 0.15
    obob_daily_loss_cap_usd: float = 52.5
    obob_pool_reserve_usd: float = 20.0
    obob_margin_per_trade_usd: float = 8.0
    obob_est_fill_rate: float = 0.35
    obob_daily_volume_target_usd: float = 200000.0  # Governor 2026-11-03: $200k/day (was 142857 = $1M/week floor)
    obob_enabled: bool = True                    # M2 master gate for the three obob budget gates in the anticipator loop (False = legacy placement flow bit-for-bit)

    # narrative_compass.py (M2, 2026-09-26) — narrative/rotation slot selection.
    # False = uniform weights, original symbol order, both sides (pre-module
    # lottery bit-for-bit). Alignment is a multiplier, NEVER a hard gate.
    narrative_compass_enabled: bool = True       # master gate

    # A3 (2026-12-19): streamed-SSI trend as the compass's weak sector plane
    # (SSI_LEAN_WEIGHT 0.6, never outranks rotation/trend-day). The register
    # is written by the planes loop from live WS buffers at zero API cost;
    # a stale/missing register abstains (fail-open — never a hard gate).
    # False = ssi_state never injected (pre-A3 bit-for-bit).
    ssi_compass_enabled: bool = True
    ssi_compass_max_age_s: float = 300.0         # register staleness SLO

    # Computed properties
    @property
    def arcus_subaccounts(self) -> dict:
        """Parsed arcus_subaccount_map → {label: account_index}.

        "SA0:rwa,SA1:crypto" → {"rwa": 0, "crypto": 1}. Malformed segments
        are skipped (fail-closed: a bad row never routes capital); empty
        string = inert default."""
        out: dict = {}
        for part in (self.arcus_subaccount_map or "").split(","):
            part = part.strip()
            if not part or ":" not in part:
                continue
            name, label = part.split(":", 1)
            name, label = name.strip().upper(), label.strip()
            if name.startswith("SA") and name[2:].isdigit() and label:
                out[label] = int(name[2:])
        return out

    @property
    def sodex_chain_id(self) -> int:
        return 286623 if self.sodex_mainnet else 138565

    @property
    def sodex_ws_perps(self) -> str:
        base = "mainnet-gw.sodex.dev" if self.sodex_mainnet else "testnet-gw.sodex.dev"
        return f"wss://{base}/ws/perps"

    @property
    def sodex_rest_perps(self) -> str:
        base = "mainnet-gw.sodex.dev" if self.sodex_mainnet else "testnet-gw.sodex.dev"
        return f"https://{base}/api/v1/perps"

    # WebSocket URL properties — always use mainnet (sodex_mainnet=True enforced by .env)
    @property
    def ws_spot_url(self) -> str:
        return self.mainnet_ws_spot

    @property
    def ws_perps_url(self) -> str:
        return self.mainnet_ws_perps

    def effective_base_trade(
        self,
        balance: float,
        drawdown_pct: float = 0.0,
        win_streak: int = 0,
        loss_streak: int = 0,
    ) -> float:
        """Dynamic base trade notional scaled to account size and performance.

        Small accounts (<$150) get proportionally scaled base trades so capital
        actually deploys. Large accounts keep the fixed $200 base. Drawdown and
        streak convexity prevent runaway risk.
        """
        if balance <= 0:
            return self.base_trade_usd

        # Start with the configured base trade ($200)
        base = self.base_trade_usd

        # Small-account override: if fixed base exceeds what balance can support,
        # scale down to margin-based capacity so trades remain executable.
        if balance < self.small_account_balance_threshold:
            _margin_pct = self.small_account_max_margin_pct
            raw = balance * _margin_pct * self.default_leverage
            base = min(base, max(self.min_trade_notional_usd, raw))

        # Drawdown penalty: deeper hole = smaller trades
        if drawdown_pct < 0.10:
            dd_penalty = 1.0
        elif drawdown_pct < 0.20:
            dd_penalty = 0.70
        elif drawdown_pct < 0.25:
            dd_penalty = 0.50
        else:
            dd_penalty = 0.35

        # Streak boost: winning streaks earn larger size; losing streaks suppressed
        streak_boost = 1.0 + (win_streak * 0.10) - (loss_streak * 0.05)
        streak_boost = max(0.5, min(1.5, streak_boost))

        effective = base * dd_penalty * streak_boost
        return max(self.min_trade_notional_usd, min(effective, self.max_trade_usd))

    def effective_max_margin_pct(self, balance: float) -> float:
        """Return max margin percentage for a given balance tier."""
        if balance < self.small_account_balance_threshold:
            return self.small_account_max_margin_pct
        return self.max_margin_per_trade_pct

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )
