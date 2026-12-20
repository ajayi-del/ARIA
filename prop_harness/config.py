"""Configuration for the prop harness. All vars use the PROP_ env prefix.

Secrets live in $PROP_STATE_ROOT/prop.env (state root is OUTSIDE the repo —
issue #16 lesson). Env loader: full-line comments only, blank values stay
truly empty (dotenv inline-comment landmine), real environment wins.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_STATE_ROOT = "~/prop_harness_state"
DEFAULT_API_URL = "https://api.propr.xyz/v1"
BETA_API_URL = "https://api.beta.propr.xyz/v1"


def load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class PropConfig:
    enabled: bool = False
    api_key: str = ""
    api_secret: str = ""  # Hyro (Bybit V5 shape) HMAC secret; MFP/Propr leave blank
    # Per-seat leverage policy ceiling (Hyro 10x doctrine 2026-12-06): caps
    # boot provision pins and the Hyro order-time clamp. 0 = no cap.
    max_leverage_cap: float = 10.0
    api_url: str = DEFAULT_API_URL
    account_id: str = ""
    state_root: Path = field(default_factory=lambda: Path(DEFAULT_STATE_ROOT).expanduser())

    quote: str = "USDC"
    initial_balance: float = 5000.0
    internal_floor_usd: float = 150.0
    hard_zero_headroom_usd: float = 30.0
    # Daily floor anchor (2026-11-24): eff line = max(static, day-start
    # equity − floor + buffer); buffer = wick margin vs the firm's
    # equity-based daily kill. PROP_FLOOR_ANCHOR=0 → legacy static.
    floor_anchor_enabled: bool = True
    floor_anchor_buffer_usd: float = 25.0
    # Crumb miner (2026-11-24): deny final remaining-clamped risk below
    # this — dust tickets pay ~18% of risk in fees. 0/disabled → legacy.
    min_viable_deny_enabled: bool = True
    min_viable_risk_usd: float = 7.0
    # Phantom committed (2026-11-24): snap budget.committed to Σ open
    # bracket (risk − released) at boot and after day roll.
    committed_resync_enabled: bool = True
    # Auth circuit breaker (2026-11-24): halt NEW entries after N
    # consecutive 401/403/5xx — a blind management plane must not add
    # risk. 0 → off (legacy).
    auth_breaker_max_fails: int = 5

    r_base_usd: float = 5.0
    r_max_usd: float = 7.5
    budget_floor_usd: float = 5.0
    budget_divisor: float = 10.0

    max_positions: int = 5
    disable_flattens: bool = False

    # Risk profile (Governor doctrine 2026-11-08): "standard" (legacy
    # bit-for-bit) | "evaluation" (the $25-account option doctrine —
    # $40/day budget, coherence>7 big bets at 70-100% of remaining
    # budget, 1R/2.5R/5R ladder, +0.5R breakeven arm, harvested-risk
    # reloads, 30%-of-equity margin cap over the 2x/4x/10x venue ladder).
    profile: str = "standard"
    eval_daily_budget_usd: float = 40.0
    eval_trend_budget_usd: float = 50.0
    eval_coh_big: float = 7.0
    # Per-class big-bet split (Governor 2026-11-15): stocks never print
    # 7.5 (7,355 stock taps, one >=7.5 ever, p95 3.82); the only green
    # stock band is 4.x. None/0 -> eval_coh_big everywhere (legacy).
    eval_coh_big_tradfi: float | None = None
    # Optional US-session (13-20 UTC) relaxation of the tradfi bar —
    # lower wins. Demo measurement arm for the Governor's US-open gate.
    eval_coh_big_tradfi_usopen: float | None = None
    eval_coh_max: float = 8.5
    eval_risk_frac: float = 0.70
    eval_margin_cap_frac: float = 0.30
    eval_be_arm_r: float = 0.5
    # G1 Hot Gates (2026-12-02): dead-zone BE lock — arm fee-positive BE
    # from 0.25R instead of waiting for 0.5R (91.6% stopped-went-green).
    # Kill: PROP_DEADZONE_BE_LOCK=0.
    deadzone_be_lock_enabled: bool = True
    deadzone_be_lock_r: float = 0.25
    # G4 Cannae sweeper (2026-12-02): reconcile-time phantom-committed
    # sweep — committed > Σ live remaining risk by >$1 → release the drift.
    # Kill: PROP_HARVEST_BUDGET_RELEASE=0.
    harvest_budget_release_enabled: bool = True
    # DEFENSIVE band admits giant-class only (2026-12-04, Governor
    # chop-bleed order): probe-class entries (coh <= coh_big) denied while
    # the drawdown band reads DEFENSIVE — the BANDS docstring's
    # "A+ signals only" promise, never enforced until now. Kill:
    # PROP_DEFENSIVE_PROBE_DENY=0.
    defensive_probe_deny_enabled: bool = True
    eval_max_reloads: int = 1
    # Sleeve-aware coh size bump (ATS-96): slight 1.25–1.5× risk above
    # measured journal thresholds. Stocks xyz: ≥3.5 → 1.40× (n=14 edge);
    # crypto ≥7.5 → 1.25× (n=5 edge). Day budget / headroom / r_max still
    # clamp. PROP_COH_SIZE_BUMP=0 → legacy risk_for_signal bit-for-bit.
    coh_size_bump_enabled: bool = True
    coh_size_bump_tradfi_threshold: float = 3.5
    coh_size_bump_tradfi_mult: float = 1.40
    coh_size_bump_crypto_threshold: float = 7.5
    coh_size_bump_crypto_mult: float = 1.25
    # Slot reserve / probe squat (schema Phase 4, ATS-21): keep ≥1 owner
    # slot for coh>7. Default OFF → on after GO (PROP_SLOT_RESERVE=1).
    # False = legacy max_positions-only bit-for-bit.
    slot_reserve_enabled: bool = False
    slot_reserve_slots: int = 1
    # Eval tradfi/stocks probe floor (ATS-35 → ATS-103): $5 probes die when
    # round-trip taker exceeds 10% of risk. Floor was $7; ATS-103 doubles
    # the stock bet unit to $14 (2×). Cost-aware fee/risk allowance still
    # raises to eval_tradfi_cost_hard_cap. Day budget clamps. Kill
    # PROP_EVAL_TRADFI_MIN_RISK=0 → legacy $5 (pre-ATS-35).
    eval_tradfi_min_risk_enabled: bool = True
    eval_tradfi_min_risk_usd: float = 14.0
    eval_tradfi_cost_hard_cap: float = 0.30
    # ATS-103: stocks/turbo2 risk = 0.5% of live sleeve equity per trade
    # (raise-only vs probe floor). Crypto NEVER takes this path.
    # PROP_EVAL_TRADFI_ACCOUNT_RISK=0 → probe-floor-only bit-for-bit.
    eval_tradfi_account_risk_enabled: bool = True
    eval_tradfi_account_risk_frac: float = 0.005
    # Governor floor (2026-11-14): tradfi eval entries carry a minimum
    # notional — sub-floor sizes are bumped up to it (risk scales with the
    # stop distance and is committed honestly). 0 = off (legacy).
    eval_tradfi_min_notional_usd: float = 0.0
    # Ghost-150k instrument (2026-11-14, Governor ultrathink): ALL-asset
    # min-notional floor so the demo sleeve places real $10k+ fills at the
    # proven edge points — measures avg return at large capital before the
    # account purchase. Same honest-risk contract as the tradfi floor
    # (risk recomputed + recommitted + re-checked vs cap). Composes:
    # effective floor = max(tradfi floor, ghost floor). 0 = off (legacy).
    ghost_min_notional_usd: float = 0.0
    # Formation tagging (SLEEVE_FORMATION_20261114): pure-telemetry draft
    # board — every tap_signal / registry row / close carries its would-be
    # formation unit (giant/cavalry/archer/park) + edge point. Never gates,
    # never sizes. PROP_FORMATION_TAGGING=0 → pre-module bit-for-bit.
    formation_tagging_enabled: bool = True
    # Rule-1 tag flips giant→cavalry only once the Lucid purchase clears
    # Gate-0 (doc §5.6). Default False = cavalry-class signals tag giant.
    formation_cavalry_armed: bool = False
    # Draft-order priority (2026-11-14 Governor "priority decisions"):
    # each tap batch executes cavalry-class → giant → archer → park so when
    # slots/budget bind, the decisive soldiers arm first. Ordering only —
    # never refuses. PROP_FORMATION_PRIORITY=0 → arrival order (legacy).
    formation_priority_enabled: bool = True
    # Archer slot doctrine LIVE switch: archer-class signals stand down when
    # only reserve slot(s) remain. Default False = shadow-journal only
    # (formation_slot_standby census); True = live refusal. Reserve size
    # reuses slot_reserve_slots.
    formation_archer_slot_live: bool = False
    # Phase D — formation unit actuates R$ (2026-11-30). Default OFF =
    # telemetry-only bit-for-bit. PROP_FORMATION_SIZE=1 arms unit mults.
    formation_size_enabled: bool = False
    formation_size_mults: str = "cavalry:1.15,giant:1.0,archer:0.70,park:0.40"
    # Park → giant promote when coh ≥ floor. Default OFF (dust-probe stays).
    formation_park_promote_enabled: bool = False
    formation_park_promote_min_coh: float = 3.5
    # Venue adapter: "propr" | "mfp". MFP enables firm-plane quirks
    # (uPnL 0→None coerce, trigger preflight). PROP_VENUE=mfp on seats.
    venue: str = "propr"
    # MFP fee-plane knobs (2026-12-01 LIVE — CEO D2/D7). Defaults match
    # getattr fallbacks already used in executor so kills bind honestly.
    mfp_trigger_preflight: bool = True
    mfp_trigger_min_gap_bps: float = 20.0
    mfp_trigger_reject_cooloff_s: float = 600.0
    mfp_resize_mark_guard: bool = True
    mfp_flatten_at_birth: bool = True
    mfp_close_leg_sweep: bool = True
    mfp_flip_flatten_enabled: bool = True
    # Jellyfish (2026-12-01): 1 trade → 1 SL + ≤N TP. Was 3 (1+3=4 legs
    # × twins/orphans → 18 resting / 1 fill; max-resting-orders storms).
    # PROP_MFP_TP_RUNGS=3 → legacy ladder width.
    mfp_tp_rungs: int = 1
    # MFP exit-allocation (docs 2026-12-01): place-first stop resize 422s
    # when a resting SL already allocates the position. Cancel-first (or
    # PUT /exit-orders modify) is required. PROP_MFP_CANCEL_BEFORE_REPLACE=0
    # → legacy place-first (Propr-safe; storms on MFP).
    mfp_cancel_before_replace: bool = True
    # Brief settle after SL cancel before re-place (venue group release).
    # Test default / docs-aligned 2.0s; 0.0 OK in unit pins.
    mfp_resize_settle_s: float = 2.0
    # Prefer atomic PUT /v1/positions/{id}/exit-orders modify when the
    # client exposes it (docs: stale-snapshot-guarded batch). Kill →
    # cancel-first only.
    mfp_exit_orders_resize: bool = True
    # Map take_profit_limit → take_profit+reduce_only (docs). False →
    # legacy take_limit bare legs (CRWV opener / System Close class).
    mfp_protective_tp: bool = True
    # Vacuum bare take_limit (opening conditionals) + resting legs on
    # markets with no open position. The 13 orphan take_limits that
    # made mfp_free 19 working / 6 pos (2026-12-01). Kill → legacy.
    mfp_orphan_opener_sweep: bool = True
    # Jellyfish: when DD band is LOCKED/BREACHED, refuse NEW entries
    # (incl. capital_block surplus) — no thrash against a wall. Management
    # of open book untouched. Kill PROP_LOCKED_SURPLUS_MUTE=0 → legacy.
    locked_surplus_mute_enabled: bool = True
    # Trim protective take_profit count down to mfp_tp_rungs on reconcile
    # (grandfather 2–3 TP ladders → 1). Kill → leave excess TPs.
    mfp_tp_rung_trim_enabled: bool = True
    # Eval crypto probe floor (ATS-39): same wound on turbo capital_block
    # surplus after #24 coh fix — $5 probes still die fee%. Mirror ATS-35
    # for non-xyz: under evaluation. PROP_EVAL_CRYPTO_MIN_RISK=0 → legacy.
    # ATS-103: crypto keeps its own floor — do NOT inherit stock 0.5%.
    eval_crypto_min_risk_enabled: bool = True
    eval_crypto_min_risk_usd: float = 7.0
    eval_crypto_cost_hard_cap: float = 0.30
    # ATS-103: crypto fire floor — refuse non-xyz entries below min coh so
    # mainly high-quality crypto executes (and clears coh_big → good size).
    # xyz:/tradfi never takes this gate. PROP_CRYPTO_MIN_COH_FIRE=0 → legacy.
    crypto_min_coh_fire_enabled: bool = True
    crypto_min_coh_fire: float = 7.5
    # Tradfi fire floor (Governor 2026-11-15): refuse xyz: entries below
    # the stock band — the sub-4 stock churn loop was the turbo2 bleed.
    # 0.0 -> off (legacy admit any coh). Crypto never binds.
    tradfi_min_coh_fire_enabled: bool = True
    tradfi_min_coh_fire: float = 0.0
    # H1 BE/trail invariant (ATS-45): be_armed ↔ stop_locks_entry + mark-
    # implied BE when HL proves ≥arm_r and uPnL BE is dark (GOLD class).
    # Default ON; PROP_BE_TRAIL_INVARIANT=0 → legacy one-way trail stamp only.
    be_trail_invariant_enabled: bool = True
    # H2 coh stamp invariant (impl 1c): refuse place if coh ∉ honest 0–10
    # or unit-stain (0,1). PROP_COH_STAMP_INVARIANT=0 → legacy place.
    coh_stamp_invariant_enabled: bool = True
    # H4 day-budget latch (SOL stack): after fast big-bet ≤−0.7R or spent
    # fraction above threshold, force probe-only until UTC budget roll.
    # PROP_DAY_BUDGET_LATCH=0 → legacy risk_for_signal bit-for-bit.
    day_budget_latch_enabled: bool = True
    day_budget_latch_loss_r: float = -0.7
    day_budget_latch_t_fast_s: float = 300.0
    day_budget_latch_spent_threshold: float = 0.70
    # R_GREEN_LOCK (2026-12-01): day peak ≥1.5×budget then giveback <0.60×peak
    # → arm day_budget_latch (probe-only). PROP_R_GREEN_LOCK=0 → off.
    r_green_lock_enabled: bool = True
    r_green_lock_peak_mult: float = 1.5
    r_green_lock_giveback: float = 0.60
    # Company soft rung before G3 −$250. PROP_COMPANY_PORTFOLIO_RUNG=0 → off.
    company_portfolio_rung_enabled: bool = True
    company_g3_breaker_usd: float = -250.0
    # Basket TP cluster giveback. PROP_HARVEST_BASKET_TP=0 → off.
    harvest_basket_tp_enabled: bool = True
    harvest_basket_giveback: float = 0.65
    harvest_basket_min_peak_r: float = 1.0
    harvest_basket_min_legs: int = 2
    # Prop MFE sharpen — BTC peak→floor ratio (not hard TP / not ROE%).
    # peak_usd≥30 → floor max(20, frac×peak); banked uses denser frac.
    # PROP_MFE_SHARPEN=0 → H1 trail/BE path only. Min $20 = not dust.
    mfe_sharpen_enabled: bool = True
    mfe_sharpen_peak_usd: float = 30.0
    mfe_sharpen_floor_frac: float = 0.5
    mfe_sharpen_min_floor_usd: float = 20.0
    mfe_sharpen_banked_floor_frac: float = 0.75
    # Big-bet denser TP ladder (institutional scale-out). coh>7 or
    # risk≥min → EVAL_BIG_BET_LADDER; probes keep EVAL_LADDER.
    # PROP_BIG_BET_LADDER=0 → EVAL_LADDER for everyone.
    big_bet_ladder_enabled: bool = True
    big_bet_ladder_min_risk_usd: float = 20.0
    # Crypto-only slight TP tighten (0.8/2/4 probe, big mid/late cut).
    # xyz: tradfi never takes crypto ladders. PROP_CRYPTO_TP_TIGHTEN=0
    # → EVAL_LADDER / EVAL_BIG_BET_LADDER bit-for-bit on crypto too.
    crypto_tp_tighten_enabled: bool = True
    # Protect realized partial banks (Dayo 75% BTC @ ~$20–25): after
    # realized_booked≥$20, remainder stop → entry so the bank cannot
    # return. $15 was too soft. PROP_BANK_PROTECT=0 → legacy sync only.
    bank_protect_enabled: bool = True
    bank_protect_min_usd: float = 20.0
    # Pyramid/scalper runner harvest after bank (re-touch = harvest, not
    # re-risk). PROP_RUNNER_BANK_FLOOR=0 → bank_protect + trail only.
    runner_bank_floor_enabled: bool = True
    # Live-USD peak lock (Governor 2026-11-15 giveback repair): the
    # birth-R peak math is quantity-blind — tap_reload-grown runners
    # (LTC 10.9→152.17) showed peak_r 0.688 while the real peak was
    # ~$218; only breakeven armed, $72 of +$81 given back. This locks
    # rung-fractions of the VENUE uPnL peak instead. Default OFF =
    # pre-module bit-for-bit (no ratchet state, no tighten).
    live_peak_lock_enabled: bool = False
    live_peak_lock_min_floor_usd: float = 20.0
    # R-unit rung triggers (FX-NS-CONQUEST, quant audit 2026-11-18): the
    # USD rungs ($30+) are unreachable on $7-risk NS tickets — 0 arms
    # Progressive mid-hill (2026-11-30): close 0.5→1.0R 50%-lock scatter.
    # Empty → legacy USD rungs bit-for-bit.
    # Zone-1 Mid + Zone-2 right-tail (2026-12-01). Was denser 80%@1.0R.
    live_peak_lock_rungs_r: str = (
        "0.5:0.50,0.75:0.40,1.0:0.50,1.5:0.55,2.5:0.65,4.0:0.75")
    live_peak_atr_k: float = 1.25
    fee_be_mult: float = 2.2
    # ATS-251 waiver: R-path floor ≥ live uPnL after offense shrink used
    # to skip forever (giveback walked to 0). True → lock frac × live
    # uPnL instead of skipping. False → legacy skip (kill switch).
    live_peak_lock_upnl_waiver: bool = True
    # Residual-aware min floor (2026-11-30 quant seal; W2 2026-12-02 all-venue):
    # when peak$ cannot afford min_floor/frac, lock peak×frac instead of
    # max(min_floor, ·). Default True on ALL venues; PROP_*=0 restores legacy.
    live_peak_lock_residual_floor: bool = True
    # Loss-as-signal veto (Build C): the probe account publishes
    # loss_veto.json; every consuming account refuses vetoed cohorts.
    # Fail-OPEN on stale/missing artifact — a dead probe never freezes
    # the fleet.
    loss_veto_enabled: bool = True
    loss_veto_path: str = ""   # default: state_root/program/loss_veto.json
    loss_veto_min_n: int = 5
    # Veto materiality (CEO 2026-11-18 item 4b): a veto must be MATERIAL —
    # shrunk_expectancy_r ≤ −min_shrunk_r (n_r ≥ min_n) OR |pnl| ≥
    # min_abs_pnl_usd. Releases noise latches (metal|* on −$2/n=5); real
    # bleeds still veto. 0/OFF = legacy count-only predicate.
    loss_veto_materiality_enabled: bool = True
    loss_veto_min_shrunk_r: float = 0.01
    loss_veto_min_abs_pnl_usd: float = 10.0
    # partial TP fills shrink the venue position but not the resting stop —
    # resize protection on reconcile (False = legacy bit-for-bit).
    protection_resize_enabled: bool = True
    # Rotation policy (Governor paste 2026-11-08): one representative per
    # (theme family, direction); round-trip taker cost must stay under
    # cost_risk_max_frac of planned risk (rejects tight-stop oversizing).
    family_cap_enabled: bool = True
    # Family opposite earned-flip (2026-11-30): shared ARIA two-way spray
    # → β-cancel (INTC/AMD). Not blind refuse — allow iff
    # coh >= λ*book_coh + δ + κ*γ (κ = same-PnL/equal-risk alpha).
    # PROP_FAMILY_OPPOSITE=0 = legacy hedge-legal.
    family_opposite_enabled: bool = True
    family_opposite_coh_lambda: float = 1.15
    family_opposite_coh_delta: float = 0.50
    family_opposite_kappa_boost: float = 1.00
    family_opposite_coh_floor: float = 2.0
    family_opposite_upnl_min: float = 1.0
    # Cluster weak harvest (2026-11-30 M3): MIXED family κ high + weak
    # leg (low mfe aged OR deep mae) vs proven peer → market-close weak
    # only. Retreat when wrong; strong leg untouched. PROP_CLUSTER_WEAK_HARVEST=0
    # = legacy (no manage harvest).
    cluster_weak_harvest_enabled: bool = True
    cluster_weak_harvest_kappa_min: float = 0.70
    cluster_weak_harvest_mfe_weak_max: float = 0.15
    cluster_weak_harvest_age_min_s: float = 600.0
    cluster_weak_harvest_mae_deep_r: float = -0.40
    cluster_weak_harvest_peer_min_mfe_r: float = 0.25
    # Mixed-book arbiter (2026-11-30): κ-high family both sides → harvest
    # / tighten weak army by dominance (coh×mfe×age−mae). Admission freeze
    # refuses adds that deepen a mixed book. PROP_MIXED_BOOK_ARBITER=0 = off.
    mixed_book_arbiter_enabled: bool = True
    mixed_book_kappa_min: float = 0.50
    mixed_book_delta_min: float = 0.15
    mixed_book_d_floor: float = 0.20
    mixed_book_age_min_s: float = 300.0
    mixed_book_admission_freeze_enabled: bool = True
    # Empirical-Bayes self-improvement on (κ,Δ,D_floor,weights). Artifact
    # at state_root/mixed_book_learn.json. PROP_MIXED_BOOK_LEARN=0 = priors.
    mixed_book_learn_enabled: bool = True
    mixed_book_learn_min_n: int = 8
    mixed_book_learn_k: float = 20.0
    cost_risk_max_frac: float = 0.10
    # Crypto co-move / single-β gate (Dayo 2026-11-10): refuse opposite-
    # signed crypto adds vs the live book's dominant direction (net signed
    # risk, majority tiebreak). Alts co-move with majors — BTC/ETH/SOL-only
    # is insufficient. Default ON; PROP_CRYPTO_COMOVE_GATE=0 = legacy.
    crypto_comove_enabled: bool = True
    crypto_comove_min_legs: int = 1
    crypto_comove_min_dom_risk_usd: float = 0.0
    # Co-move underwater / MFE-decay flip (overflow audit §4). Shadow
    # journals crypto_comove_would_flip; live OFF by default. Prefer
    # flat-then-reverse over opposite hedges. PROP_CRYPTO_COMOVE_FLIP=0
    # disables shadow+live; PROP_CRYPTO_COMOVE_FLIP_LIVE=1 actuates.
    crypto_comove_flip_enabled: bool = True
    crypto_comove_flip_live: bool = False
    crypto_comove_flip_prefer_flat: bool = True
    crypto_comove_flip_underwater_s: float = 900.0
    crypto_comove_flip_giveback: float = 0.60
    # Post-win re-spend latch (nine-trade P0): after a large crypto win,
    # refuse β-proximate re-entries that re-spend the gain (SOL/NEAR class).
    # PROP_POST_WIN_RESPEND=0 → legacy.
    post_win_respend_enabled: bool = True
    post_win_respend_min_win_usd: float = 25.0
    post_win_respend_min_win_r: float = 0.70
    post_win_respend_min_risk_for_r: float = 20.0
    post_win_respend_ttl_s: float = 5400.0
    post_win_respend_max_usd: float = 15.0
    # Post-win same-direction cooloff (2026-11-15 cluster killer): after
    # ANY qualifying win (>= max($1.5, 0.20R)), same-(class, side) entries
    # are BLOCKED for the TTL — no respend budget. Direction scope, not
    # family: the fatal cluster crossed families (ETH/ONDO/ARB). Default
    # OFF (control sleeves bit-for-bit); arm per sleeve via prop.env.
    post_win_cooloff_enabled: bool = False
    post_win_cooloff_min_win_usd: float = 1.5
    post_win_cooloff_min_win_r: float = 0.20
    post_win_cooloff_ttl_s: float = 1800.0
    # M4' post-loss cooloff (2026-11-17, Governor order): ANY losing close
    # (pnl < 0) arms a (asset, side) latch — re-entering the same side of
    # the same asset inside the TTL is refused. xyz: prefix stripped so
    # GOLD/xyz:GOLD share one latch. Default ON;
    # PROP_POST_LOSS_COOLOFF=0 → legacy admit-all bit-for-bit.
    post_loss_cooloff_enabled: bool = True
    post_loss_cooloff_ttl_s: float = 1800.0
    # M8 rho-box clamp (2026-11-17, quant-confirmed on turbo2): eval-profile
    # risk is additionally clamped to rho × remaining headroom above the
    # kill floor so no single entry can strand the account below hard zero.
    # Below min-viable → DENY. rho <= 0 or PROP_RHO_BOX_ENABLED=0 → legacy
    # clamp chain bit-for-bit.
    rho_box_enabled: bool = True
    rho_box: float = 0.12
    rho_box_min_viable_usd: float = 7.0
    # Sleeve arbiter (Governor 2026-12-05, census-tailored). Master kill
    # PROP_SLEEVE_ARBITER=0 → every rule inert = pre-module bit-for-bit.
    # Rule 0 per-side crypto floors: buy 7.0 / sell 6.5 (buy 7.0 = +$149
    # class; sell 7.0 = −$26 drag). Rule 1 anti-flip lock: a side banking
    # ≥ +$50 over 4h locks the opposite side 3h (both Dec givebacks were
    # bank-then-flip erasures). Rule 2 peak clamp: day gain ≥ +$80 caps
    # new risk at 1.5× the day's median committed risk. Rule 3 headroom
    # floor: headroom < $40 admits crypto ≥ 7.5 only. Rule 4 auto-gambit:
    # headroom ≤ $100 (never under LOCKED/BREACHED) → fixed-risk revive-
    # or-breach mode, 3 consecutive wins → revived → normal sizing.
    sleeve_arbiter_enabled: bool = True
    arb_side_floor_enabled: bool = True
    arb_crypto_buy_floor: float = 7.0
    arb_crypto_sell_floor: float = 6.5
    arb_flip_lock_enabled: bool = True
    arb_flip_window_s: float = 14400.0
    arb_flip_bank_usd: float = 50.0
    arb_flip_cooloff_s: float = 10800.0
    arb_peak_clamp_enabled: bool = True
    arb_peak_clamp_usd: float = 80.0
    arb_peak_risk_mult: float = 1.5
    arb_headroom_floor_enabled: bool = True
    arb_headroom_floor_usd: float = 40.0
    arb_headroom_coh_target: float = 7.5
    arb_gambit_enabled: bool = True
    arb_gambit_trigger_usd: float = 100.0
    arb_gambit_risk_usd: float = 35.0
    arb_gambit_coh_floor: float = 7.0
    # Governor 2026-12-05: stocks fire gambits on their OWN coherence scale —
    # tradfi floor 4.0 (normal tradfi 3.7; crypto keeps 7.0).
    arb_gambit_tradfi_floor: float = 4.0
    arb_gambit_max_pos: int = 2
    arb_gambit_revive_wins: int = 3
    # Scratch band: |pnl| <= this on a gambit close = neutral (streak
    # holds; a fee-negative BE scratch is not a loss, a fee-positive one
    # is not a win). 0 = legacy bit-for-bit (pnl > 0 wins, else resets).
    arb_gambit_scratch_usd: float = 1.0
    # Clear an armed gambit when the band latches LOCKED/BREACHED (the
    # Governor's floor outranks the gambit at hold time, not just arm time).
    arb_gambit_latch_clear_enabled: bool = True
    # ── GIDEON cross-sleeve firm policies (CEO-3 P3/P5/P6, 2026-12-06) ──
    # Deny-only, ride the shared book_view plane, fail-open on dark peers.
    # Each kill switch OFF = that policy simply never binds (other rules
    # unaffected); penalties stack additively, capped at firm_penalty_cap.
    firm_flip_broadcast_enabled: bool = True
    firm_concentration_guard_enabled: bool = True
    firm_sibling_loss_quar_enabled: bool = True
    firm_penalty_cap: float = 1.0
    firm_flip_penalty: float = 0.5
    firm_loss_penalty: float = 0.5
    # P5: a wounded seat = gambit-armed OR headroom <= this; deny fires when
    # firm live same-(asset, side) count >= firm_conc_min_count.
    firm_wounded_headroom_usd: float = 40.0
    firm_conc_min_count: int = 3
    # P6: a healthy-seat close qualifies when pnl <= -min_r x risk AND
    # hold >= min_hold_s; quarantine lasts quar_s from the close.
    firm_loss_min_r: float = 0.75
    firm_loss_min_hold_s: float = 900.0
    firm_loss_quar_s: float = 3600.0
    # Journal-tail reader: incremental cursor (default) covers the full rule
    # window (max flip window / since-midnight); 0 = legacy fixed 512KB tail.
    arb_tail_incremental: bool = True
    arb_tail_backfill_bytes: int = 33554432
    # Re-entry close-epoch latch (2026-11-17): after a STOP-CLASS/external
    # close, same (symbol, side) re-entry is refused for the TTL. Registry
    # closed_ts is the epoch; rows without closed_ts are legacy-valid.
    # PROP_REENTRY_LATCH=0 → legacy re-entry flow.
    reentry_latch_enabled: bool = True
    reentry_latch_ttl_s: float = 1800.0
    # Signal-tap hole repairs (2026-11-17): (a) seen[id] marked only AFTER
    # the execution attempt resolves (not burned on failure-to-execute);
    # (b) TTL-aware prune replaces the flat cap evicting in-TTL ids;
    # (c) boot-replay cursor rewind defaults OFF. PROP_TAP_SEEN_CONFIRM=0 /
    # PROP_TAP_TTL_PRUNE=0 / PROP_ARM_BOOT_REPLAY=1 → legacy behavior.
    tap_seen_confirm_enabled: bool = True
    tap_ttl_prune_enabled: bool = True
    tap_mfp_market_filter_enabled: bool = True
    arm_boot_replay: bool = False
    # Per-symbol fire floor (2026-11-17, quant mandate XAUT 4.0): K:V map,
    # e.g. PROP_SYMBOL_MIN_COH_FIRE="XAUT:4.0,GOLD:4.0". Precedence:
    # symbol-specific > class floor (tradfi/crypto) > 0. ""/"0" disables.
    symbol_min_coh_fire: str = "XAUT:4.0,GOLD:4.0"
    # Cross-sleeve conflict TELEMETRY (2026-11-17): shared book_view.json —
    # each sleeve publishes its open (asset, side) exposure per reconcile
    # tick; opposite-side holdings across sleeves log
    # company_conflict_open once per pair per 300s. NEVER blocks.
    # PROP_BOOK_VIEW=0 → no writes, no reads (legacy).
    book_view_enabled: bool = True
    book_view_path: str = ""   # default: state_root/program/book_view.json
    # Cross-firm book_view isolation (2026-12-02 cybernetic B->A fix):
    # MFP seats carry PROP_BOOK_VIEW_FIRM=mfp while sharing book_view.json
    # with disabled Propr seats. Without firm filtering, a disabled Propr
    # wind-down holding poisons MFP anti_lock_block / company_twin_block /
    # company_portfolio_rung. Empty firm or kill=0 -> legacy unfiltered.
    book_view_firm: str = ""
    book_view_firm_filter_enabled: bool = True
    # Phase-2 admission consult (CEO 2026-11-18 item 3b, Governor: LIVE):
    # refuse a fresh entry when a fresh (≤120s) peer sleeve holds the
    # opposite side of the asset. Blocks entries only, never exits;
    # fail-OPEN on stale/unreadable view. PROP_COMPANY_CONFLICT_BLOCK=0
    # → telemetry-only legacy.
    company_conflict_block_enabled: bool = True
    # X1 twin refuse (D4 census 2026-11-18: 19 same-side duplicate pairs,
    # one signal burned twice on turbo+ns_crypto / ns_stock+ns_archer2):
    # refuse a fresh entry when a fresh peer sleeve holds the SAME
    # (asset, side) — position or ≤120s admission intent. Blocks entries
    # only; fail-OPEN on stale/unreadable view.
    # PROP_COMPANY_TWIN_BLOCK=0 → legacy (duplicates allowed).
    company_twin_block_enabled: bool = True
    company_twin_window_s: float = 120.0
    # Formation guardrails (2026-11-22 cross-sleeve $75/day plan,
    # Governor GO "ship all live"). All three read the shared book_view
    # plane; admission-only, management untouched.
    # G1: per-trade risk ≤ frac × Σ fresh sleeve equity. Dark peers
    # shrink the cap (structurally fail-closed). PROP_PORTFOLIO_RISK_GATE=0
    # → legacy.
    portfolio_risk_gate_enabled: bool = True
    portfolio_risk_frac: float = 0.01
    # G2: family×side cluster ≤ max_seats sleeves AND ≤ max_risk_usd
    # aggregate open risk (twin gate owns exact asset+side; this owns
    # correlated fan-out). Fail-OPEN on missing view.
    # PROP_FORMATION_CLUSTER_CAP=0 → legacy.
    formation_cluster_cap_enabled: bool = True
    formation_cluster_max_risk_usd: float = 100.0
    formation_cluster_max_seats: int = 2
    # G3: Σ fresh day_realized ≤ threshold → admission stand-down till
    # UTC day roll. Fail-OPEN on broken plane.
    # PROP_FORMATION_BREAKER=0 → legacy.
    formation_breaker_enabled: bool = True
    formation_breaker_threshold_usd: float = -250.0
    # Founding §12.3 anti-lock (2026-12-01 LIVE): ≥min fresh sleeves net
    # same side → refuse another same-side admit. PROP_ANTI_LOCK=0 kill.
    # PROP_ANTI_LOCK_BLOCK=0 → census/warn journal only (legacy soft).
    anti_lock_enabled: bool = True
    anti_lock_block_enabled: bool = True
    anti_lock_min_sleeves: int = 3
    # Founding §12.1 index OR tech-individuals never both same side.
    # Sleeve + company book_view. PROP_INDEX_BASKET_GATE=0 kill.
    index_basket_enabled: bool = True
    # Founding §12.2 harvest fascia LIVE on real signals: cascade stress
    # refuses equity longs + metal shorts. Never invents entries.
    # PROP_HARVEST_FASCIA=0 kill.
    harvest_fascia_enabled: bool = True
    harvest_fascia_floor: float = 0.75
    # Rung ladder (tighten-only): scrape day (realized ≤ −0.5×budget or
    # ≥2 loss latches) → 0.70×; CAUTIOUS band → 0.85× admitted risk.
    # R4/R5 are stamp-only (would_rung) — never raise risk without GO.
    # PROP_RUNG_TIGHTEN=0 → admitted risk unscaled (legacy).
    rung_tighten_enabled: bool = True
    # E4-W4 vetoed_ts honest aging (2026-11-19): re-stamp only on fresh
    # closes, carry-forwards expire after 7×edge_boost_veto_quarantine_s.
    # PROP_VETO_TTL_SWEEP=0 → legacy re-stamp-every-tick (infinite latch).
    veto_ttl_sweep_enabled: bool = True
    # X1-M7 (2026-11-19): MAX=0 wind-down seats (demo tuition) must not
    # publish cohort vetoes to planes that live seats read.
    # PROP_LOSS_VETO_WINDDOWN_GUARD=0 → legacy publish.
    loss_veto_winddown_guard_enabled: bool = True
    # E1-W1 (2026-11-19): stamp the twin intent at the pre-place
    # re-consult (after kant/comove/capital survive) instead of at the
    # early consult — doomed signals never cast phantom 120s blocks.
    # PROP_TWIN_STAMP_AFTER_VETO=0 → legacy stamp-at-consult.
    twin_stamp_after_veto_enabled: bool = True
    # E3-W3 time-stop (2026-11-19): age ≥ giveup AND mfe_peak_r < floor →
    # market close (dead holds squat slots and ride birth stops). Winners
    # (mfe ≥ floor) exempt. PROP_TIME_STOP=0 → legacy (no time-stop).
    time_stop_enabled: bool = True
    time_stop_min_hold_s: float = 1800.0
    time_stop_giveup_s: float = 14400.0
    time_stop_mfe_floor_r: float = 0.25
    # Park/archer Mid scrapes (mfe 0.25–0.35) must not get a 16h hall pass.
    # PROP_TIME_STOP_PARK_MFE_FLOOR_R=0.25 → legacy equal floors.
    time_stop_park_mfe_floor_r: float = 0.50
    # E2-W2 rebase downsize (2026-11-19): a soft rebase stretch (new_risk
    # ≤ cap) beyond (1+tolerance)×old downsizes back to committed risk.
    # Over-cap still flattens (precedence unchanged).
    # PROP_REBASE_DOWNSIZE_ENABLED=0 → legacy register-only.
    rebase_downsize_enabled: bool = True
    # After adverse fill rebase, re-apply widen-only stop floor vs NEW entry.
    # NVDA MFP 2026-11-30: fill walked into birth stop (0.50%→0.24%), −$15/50s.
    # PROP_REBASE_STOP_REFLOOR=0 → legacy (birth stop untouched).
    rebase_stop_refloor_enabled: bool = True
    rebase_tolerance_frac: float = 0.20
    # Floor-coh underwater retreat (2026-11-30): park/archer @ ≤3.6 coh +
    # mae≤−0.4R + never-proved → market close. PROP_COH_RETREAT=0 → off.
    coh_retreat_enabled: bool = True
    coh_retreat_coh_max: float = 3.60
    coh_retreat_mae_deep_r: float = -0.40
    coh_retreat_mfe_weak_max: float = 0.25
    coh_retreat_age_min_s: float = 600.0
    # Cross-family rotation harvest (2026-12-01 GO): §0/§0.D axioms —
    # giveback-gated CLOSE (Y=0.15) / MAE Z=−0.25; TRAIL lock_frac×peak at
    # mfe≥0.20 with ≥2 opp shorts + age≥300s. Never raw mfe-alone close.
    # PROP_FAMILY_FLIP_LONG_HARVEST=0 or PROP_MFP_CLOSE_LONG_FAMILY_FLIP=0 → off.
    family_flip_long_harvest_enabled: bool = True
    family_flip_long_trail_enabled: bool = True
    family_flip_mfe_close_min: float = 0.20
    family_flip_mae_fire: float = -0.25
    family_flip_mfe_mae_min: float = 0.10
    family_flip_mfe_trail_min: float = 0.20
    family_flip_min_opp_shorts: int = 2
    family_flip_giveback_min_r: float = 0.15
    family_flip_age_min_s: float = 300.0
    family_flip_trail_lock_frac: float = 0.50
    # Reload after family_flip T2 bank (§0.C). PROP_OPPOSITE_RELOAD=0 → off.
    opposite_reload_enabled: bool = True
    opposite_reload_min_age_s: float = 300.0
    opposite_reload_atr_mult: float = 0.25
    opposite_reload_coh_min: float = 3.5
    # Coh size bump edge gate: park/archer / untagged tradfi need coh≥4.5.
    # PROP_COH_SIZE_BUMP_EDGE_GATE=0 → legacy bump at sleeve thr (3.5/7.5).
    coh_size_bump_edge_gate_enabled: bool = True
    coh_size_bump_edge_min_coh: float = 4.5
    # Venue-mark trend z (MFP abort sense). HL cascade stays for Propr.
    # PROP_VENUE_TREND_Z=0 → dark. PROP_VENUE_TREND_ABORT=0 → journal only.
    venue_trend_z_enabled: bool = True
    venue_trend_abort_enabled: bool = True
    venue_trend_window_n: int = 10
    venue_trend_z_min: float = 2.0
    venue_trend_z_ref: float = 4.0
    venue_trend_abort_score: float = 0.75
    # Consciousness E0–E4 (2026-12-01). Governor OVERRIDE: ALL LIVE.
    # Fail-OPEN only when sensor dark. Kill any *_ACTUATE=0 → legacy.
    # E0: tap forwards dominant_tier/arbiter_rule/regime (stock often dark).
    tap_arbiter_meta_enabled: bool = True
    # E2: lifecycle LIVE — TRIGGER no abort; EXPANSION+ aborts; refractory
    # blocks serial re-entry. Thin hist → fail-OPEN (no invented phase).
    venue_trend_lifecycle_enabled: bool = True
    venue_trend_lifecycle_actuate: bool = True
    venue_trend_expansion_ticks: int = 2
    venue_trend_aftermath_s: float = 600.0
    venue_trend_family_refractory_s: float = 600.0
    # Lever 1 (2026-12-02): admission refractory+veto on ALL venues (not
    # mfp-only) so ns_stock/ft_crypto get the same refractory as manage-loop.
    venue_trend_admission_all_venues_enabled: bool = True
    # Lever 3 (2026-12-02): TRIGGER abort escalation on deep-MAE unproven legs
    # + same-dir TRIGGER→AFTERMATH re-heat escalation to EXPANSION.
    venue_trend_trigger_mae_abort_enabled: bool = True
    venue_trend_trigger_mae_r: float = -0.40
    venue_trend_trigger_mfe_weak_max: float = 0.25
    venue_trend_trigger_reheat_s: float = 180.0
    # E3: publish + admission veto LIVE (dark artifact → fail-OPEN).
    arbiter_edge_enabled: bool = True
    arbiter_edge_actuate: bool = True
    arbiter_edge_min_n: int = 5
    # Lever 2 (2026-12-02): H4 never vetoes QUIET dark default.
    arbiter_edge_h4_skip_quiet: bool = True
    # E4: MBA Schelling bump LIVE when dominant_tier stamped.
    mba_arbiter_prior_enabled: bool = True
    mba_arbiter_prior_actuate: bool = True
    mba_arbiter_prior_w: float = 0.10
    # Weak-stop BIRTH floor (2026-11-19): widen-ONLY at place_bracket.
    # Live hold<90s scrapes median birth_stop_pct≈0.35% (=3.9×RT) — fee-
    # tick death band. Crypto 0.75% (=8.3×RT) / tradfi 0.50% (=5.6×RT);
    # when ATR readable take max(pct×mark, atr_mult×ATR). Never tightens.
    # Fail-OPEN keep signal stop if inputs dark. PROP_STOP_FLOOR=0 → legacy.
    stop_floor_enabled: bool = True
    stop_floor_pct_crypto: float = 0.75
    stop_floor_pct_tradfi: float = 0.50
    stop_floor_atr_mult: float = 1.0
    # Weak-stop MANAGEMENT gate (2026-11-19): BTC trail/BE at 7s +
    # runner_harvest at 22s = synthetic tight stop. Raise only after
    # min_age_s (300s = bottom of 300–900 crypto band) AND stage R★
    # (0.5R BE/bank/trail; 1.0R harvest/live_peak/mfe_sharpen).
    # Fail-OPEN on missing opened_ts/mfe. PROP_EARLY_TIGHTEN_GATE=0 → legacy.
    early_tighten_gate_enabled: bool = True
    early_tighten_min_age_s: float = 300.0
    early_tighten_be_min_mfe_r: float = 0.5
    early_tighten_harvest_min_mfe_r: float = 1.0
    # NEAR 2026-12-01: 0.86R peak sat 5min under age gate → full −1R
    # giveback. Bypass BE/live_peak once Mid-proof (≥0.75R); trail/bank/
    # harvest stay age-bound (BTC 7s wound). 0 = kill bypass.
    early_tighten_age_bypass_mfe_r: float = 0.75
    early_tighten_age_bypass_stages: str = (
        "live_peak,breakeven,breakeven_mark")  # "" = kill bypass
    reload_min_mfe_r: float = 0.5   # SF-1 proof bar; 0 = legacy proven check
    # Right-tail unlock (2026-12-01): when live_peak_lock arms
    # mfe_floor_armed at 0.50R, reload still allowed if BE-locked and
    # mark has ≥ this many birth-R of cushion above the stop (or ≥1 ATR).
    reload_floor_cushion_r: float = 0.35

    # Weak-Mid scratch (2026-11-20, Governor LIVE order): the dead zone
    # between time-stop giveup and Mid proof (0.25–0.5R at hour+ age).
    # Aged + never-proved + never-threatened + at-entry + retested → vote
    # a scratch floor at entry∓eps; next pivot retest exits ~breakeven
    # and frees the slot. Tighten-only via arbiter. PROP_WEAK_MID=0 → off.
    weak_mid_enabled: bool = True
    weak_mid_age_s: float = 3600.0
    weak_mid_band_r: float = 0.3
    weak_mid_mae_bound_r: float = 1.0
    weak_mid_mfe_cap_r: float = 0.5
    weak_mid_rebound_min: int = 1
    weak_mid_scratch_eps: float = 0.0005

    # State-gated offense / capital scale (ATS-197/198, 2026-11-19).
    offense_state_enabled: bool = True
    offense_partial_enabled: bool = True
    offense_partial_rungs_r: str = "1.0:0.25,2.0:0.25"
    # 2026-11-24 winner-capture: peel fracs of BIRTH qty + runner floor.
    offense_runner_floor_frac: float = 0.5
    offense_partial_birth_frac_enabled: bool = True
    offense_trail_after_mfe_enabled: bool = True
    offense_sticky_apex_enabled: bool = True
    offense_scale_loosen_enabled: bool = False
    offense_apex_primary: bool = False
    offense_live_peak_measure_enabled: bool = True
    # Maker-first entries (2026-11-15 fee attack): two-phase — limit GTC
    # entry at entry_ref, fill-verify, then protection legs. Taker pays
    # 0.045%, resting maker 0.015% (tier proven on the Governor's tape).
    # Default OFF; PROP_MAKER_ENTRY=1 arms per sleeve. Fallback ON = an
    # unfilled limit retries once as the legacy full market bracket.
    maker_entry_enabled: bool = False
    maker_entry_timeout_s: float = 8.0
    maker_entry_taker_fallback: bool = True
    # Cost-to-expected-move gate (nine-trade P0/P1). Θ=0.25 shadow-from-
    # birth: live OFF so ATS-39 hard-cap 0.30 still clears ~0.35% ATR
    # probes; journals would-block for census before actuation.
    # PROP_COST_MOVE_GATE=0 → legacy; PROP_COST_MOVE_LIVE=1 → refuse at Θ.
    cost_move_gate_enabled: bool = True
    cost_move_gate_live: bool = False
    cost_move_theta: float = 0.25
    # Early stop-tighten telemetry (NEAR +2s class). Observability only.
    # PROP_STOP_RESIZE_TELEMETRY=0 → legacy protection_resized payload.
    stop_resize_telemetry_enabled: bool = True
    stop_resize_early_s: float = 30.0
    # Giveback P0 — act reliability under Propr 429 storms. When ON,
    # resize_protection (and future basket close) exp-backoffs per key
    # after rate limits so decided floors can settle. PROP_ACT_BACKOFF=0
    # → legacy retry-every-reconcile-tick (the storm).
    act_backoff_enabled: bool = True
    act_backoff_initial_s: float = 30.0
    act_backoff_max_s: float = 300.0
    act_backoff_latch_after: int = 3
    # Stop arbiter (2026-11-17 resize-storm kill): per-position per-tick
    # arbiter — every stage votes its floor, the tightest wins, AT MOST one
    # venue resize per position per tick fires, and only when the winning
    # floor moved past the dust epsilon vs the last issued floor. Size-sync
    # resizes (qty change) bypass dust. PROP_STOP_ARBITER=0 → legacy
    # uncoalesced per-stage resizes bit-for-bit.
    stop_arbiter_enabled: bool = True
    stop_arbiter_dust_frac: float = 0.0005
    # Dust epsilon per-R (audit 2026-11-17): the frac above is PRICE-
    # relative — a $20k-stop asset at 0.0005 swallows ~0.5R of the early
    # tighten band. When dust_r > 0 it REPLACES frac: epsilon =
    # dust_r × |entry − birth stop| (0.02 = 2% of 1R). 0.0 = legacy frac.
    stop_arbiter_dust_r: float = 0.02
    # Venue-reject storm guard (2026-11-22 turbo BTC / ns_metal GOLD):
    # an unchanged rejected target was retried every tick for 13h. After
    # a FAILED commit, the identical target waits this long before retry;
    # a fresh target always fires immediately (fail-open). 0 = legacy.
    stop_arbiter_fail_backoff_s: float = 300.0
    # ANT zombie (2026-11-22): venue position below the lot quantum is
    # unmanageable (amend rounds to zero → arbiter storm) and invisible
    # to the absence counter. True → reconcile releases the registry row
    # as closed_dust with close accounting. False → legacy (storm).
    dust_release_enabled: bool = True
    # Algedonic latch (2026-11-17): equity_poll writes algedonic.json on
    # LOCKED/BREACHED; without this read-back the drawdown recomputes fresh
    # after a restart and a locked sleeve self-heals past the Governor's
    # floor. Latch WINS the recompute; only the Governor clears (delete the
    # latch file). Fail-open on missing/corrupt. PROP_ALGEDONIC_LATCH=0 →
    # legacy recompute-only bit-for-bit.
    algedonic_latch_enabled: bool = True
    # Signed realized leg (2026-11-17): release() carried realized=0.0
    # structurally — the UTC-day budget never saw signed P&L. ON passes the
    # real signed close pnl (net of intra-day shrink releases).
    # PROP_BUDGET_REALIZED=0 → legacy constant-0.0 bit-for-bit.
    budget_realized_enabled: bool = True
    # MAE tracker (2026-11-17): symmetric lower-only trough beside the MFE
    # peak so the close journal carries mfe_peak_r + mae_trough_r (M3
    # shield-q measurement). PROP_MAE_TRACKER=0 → MFE-only legacy rows.
    mae_tracker_enabled: bool = True
    # Loss-veto grain (2026-11-17): cohort key moves (family, side) →
    # (asset, side) so one toxic name vetoes itself, not its whole family.
    # Versioned schema: publisher stamps schema=2, consumer fails closed to
    # EMPTY on old/absent schema. DEFAULT OFF (legacy family grain) — the
    # Governor arms per sleeve via PROP_LOSS_VETO_ASSET_GRAIN=1; OFF is the
    # legacy (family, side) flow bit-for-bit.
    loss_veto_asset_grain_enabled: bool = False
    # Edge boost (2026-11-17): the profit mirror of loss_veto. The SAME
    # artifact (loss_veto.json — cohort stats carry positive rows too) arms
    # a bounded size multiplier [1.0, cap] on cohorts with earned positive
    # shrunk expectancy. Reads whatever artifact loss_veto reads, at
    # whatever grain is armed; fail-OPEN to 1.0 on stale/missing/thin.
    # PROP_EDGE_BOOST=0 → legacy sizing bit-for-bit.
    edge_boost_enabled: bool = True
    edge_boost_min_n: int = 5
    edge_boost_min_expectancy: float = 0.5
    edge_boost_max_mult: float = 1.5
    # C12 amendments (2026-11-17): R-based gate (size-invariant — a 5-for-5
    # lucky streak at $5 risk can never hit the cap) with an evidence ramp
    # (full mult only at n ≥ full_n) and a veto→boost quarantine (a cohort
    # the artifact vetoed within quarantine_s may not be boosted).
    # PROP_EDGE_BOOST_R_BASED=0 → legacy $-threshold bit-for-bit.
    edge_boost_r_based_enabled: bool = True
    edge_boost_min_r: float = 0.10
    edge_boost_full_n: int = 20
    edge_boost_veto_quarantine_s: float = 21600.0
    # Boost/veto symmetry (audit): boost arms only when the veto consumer
    # is armed too — a seat that does not respect the loss side must not
    # size up on the profit side. PROP_EDGE_BOOST_REQUIRES_VETO=0 → legacy.
    edge_boost_requires_veto: bool = True
    # C10 account partition: one account = one evidence base. The publisher
    # stamps account_id on close rows and the cohort builder filters to it
    # (rows without account_id are excluded under an active filter).
    # PROP_COHORT_ACCOUNT_FILTER=0 → legacy unpartitioned build.
    cohort_account_filter_enabled: bool = True
    # C10 warm-start epoch: closes before this epoch never enter the
    # artifact (account switch / doctrine flip rebase without deleting
    # history). 0.0 = legacy.
    cohort_epoch_ts: float = 0.0
    # C4 venue-lag restamp: a close stamped within this window accepts a
    # fresher realized read (first-write-wins froze stale stamps).
    # 0.0 = legacy first-write-wins.
    close_restamp_window_s: float = 600.0
    # F0b rebase floor (opus CEO 2026-11-18): min relative |Δentry| that
    # triggers a venue rebase. Default 5e-4 (5bps ≈ venue tick); set
    # PROP_REBASE_MIN_REL_DIFF=1e-9 to restore the pre-fix legacy
    # fire-on-float-wiggle behavior without a redeploy.
    rebase_min_rel_diff: float = 5e-4
    # Rebound tracker (2026-11-17): underwater→breakeven cycle count per
    # bracket (the "coins go under water and come back several times"
    # signal). Close journal carries rebound_count; a rebound-qualified
    # bracket currently underwater may not be sharpened past entry into
    # the dip (decline-only, never loosens). Kill PROP_REBOUND_TRACKER=0 /
    # PROP_REBOUND_SHARPEN_GUARD=0 → legacy bit-for-bit.
    rebound_tracker_enabled: bool = True
    rebound_sharpen_guard_enabled: bool = True
    rebound_arm_r: float = 0.5
    rebound_recover_r: float = 0.0
    rebound_min_count: int = 2
    # Suppression-event throttle (audit 2026-11-17): the sharpen-guard
    # decline fires every tick while a qualified bracket is underwater —
    # one event per bracket per TTL is enough for the cohort planes.
    rebound_suppress_log_ttl_s: float = 300.0
    # measured 2026-11-07 on the demo fills: 0.045%/side taker. TP prices are
    # solved net of the round trip; 0.0 = legacy pure-geometry ladder.
    taker_fee_rate: float = 0.00045

    # 2026-11-21 scale-hardening (schema docs/PROP_SCALE_REBUILD_SCHEMA_20261121
    # Part A). Every kill switch OFF = legacy bit-for-bit.
    # A1: synchronous post-fill resize inside reload_bracket — closes the
    # fill→reconcile naked window (up to ~20s of under-protected add delta).
    reload_sync_resize_enabled: bool = True
    # A2: reload margin preflight — refuse reloads whose projected margin
    # (venue_qty + add_qty) × mark / leverage exceeds eval_margin_cap_frac.
    reload_margin_preflight_enabled: bool = True
    # A3: clip guard — split oversized reload adds into sequential IOC
    # children ≤ clip cap; abort on adverse drift. 0 = legacy single clip.
    reload_clip_max_usd: float = 0.0
    reload_abort_bps: float = 25.0
    # A4: twin-stop sweeper — reconcile cancels duplicate stop_market twins,
    # keeping the one whose trigger == bracket.current_stop.
    stop_twin_sweep_enabled: bool = True

    # Part C — seed-geometry tracker: birth-stamped seed block
    # {qty, entry_ref, stop_price, tp1_price, seed_r_usd} never rebased;
    # seed_tp1_reached is the UNTESTED/PROVEN scratch classifier input.
    seed_tracker_enabled: bool = True

    # Part B — BE-rebuild conveyor: a grown bracket that scratches at
    # breakeven arms a resting maker limit at the lineage's best add level
    # with the BIRTH stop. Unfilled = free option. OFF = zero arms, zero
    # orders, legacy bit-for-bit (resting orders cancelled at boot).
    rebuild_enabled: bool = True
    rebuild_be_band_pct: float = 0.002      # |exit − entry_ref| band
    rebuild_signal_ttl_s: float = 900.0     # coherence cache freshness
    rebuild_max_per_lineage: int = 2
    rebuild_cooloff_s: float = 300.0
    rebuild_stale_pct: float = 0.015        # cancel when mark drifts this far
    rebuild_ttl_s: float = 14400.0          # 4h resting-order lifetime
    rebuild_max_scratches_per_day: int = 3  # per lineage per UTC day
    rebuild_proven_risk_frac: float = 0.5   # PROVEN giveback risk haircut
    rebuild_fee_budget_frac: float = 0.25   # κ: round-trip fees ≤ κ × true stop risk

    # W2 sweep re-entry (Governor 2026-12-06): a bracket stopped out
    # within tau of birth (quick invalidation = swept level) arms a
    # reclaim watch; when the mark reclaims the birth entry, a
    # source="sweep_reentry" lineage seeds the rebuild conveyor at κ of
    # the birth width BEHIND the birth entry, birth stop, risk_frac ×
    # birth risk. One shot per idea (1.5R cap). OFF = zero watchers,
    # zero seeds, legacy bit-for-bit.
    sweep_reentry_enabled: bool = True
    sweep_reentry_tau_inval_s: float = 1200.0  # hold ≤ this = quick invalidation
    sweep_reentry_kappa: float = 0.30          # behind-entry fraction of width
    sweep_reentry_risk_frac: float = 0.50      # × parent birth risk
    sweep_reentry_ttl_s: float = 7200.0        # reclaim watch lifetime
    # Abort-scratch guard (2026-12-20 hyro churn class, Gideon F1): a
    # bracket flattened at birth by the rebase cap closes at ~entry in
    # <120s with only fee drag lost (~0.07-0.15R) — that is an abort, not
    # a sweep, and the reclaim is born true (mark == entry_ref) so the
    # recycler fired instantly and burned the day budget in fees. Closes
    # faster than scratch_hold_s with a loss shallower than
    # scratch_r_frac × birth risk never arm a watcher. OFF = legacy.
    sweep_reentry_abort_guard_enabled: bool = True
    sweep_reentry_scratch_hold_s: float = 120.0
    sweep_reentry_scratch_r_frac: float = 0.20
    # Freshness window (2026-12-20 live finding): the arm scan spans the
    # whole registry — 16-day-old closes re-armed watchers every time
    # their 3×TTL tombstone expired (hyro_core + MFP seats, batched
    # re-arms). Arm only on closes ≤ this many seconds old. ≤0 = legacy
    # (no window).
    sweep_reentry_freshness_s: float = 7200.0
    # F3 phantom fix (2026-12-20): the rebase path committed the risk
    # delta BEFORE the cap read, so remaining excluded the bracket's own
    # risk and new_risk > remaining fired by construction once the day
    # budget sat mostly in that bracket (12 same-price aborts). ON =
    # compare against placement-time semantics (own risk added back) and
    # keep genuine overruns (committed > budget) as real breaches.
    # OFF = legacy phantom bit-for-bit.
    rebase_cap_own_commit_fix_enabled: bool = True

    # MFP 409-storm fix (2026-12-20): a lineage "armed" in the ledger whose
    # venue order is not working (filled / externally cancelled / never
    # placed — MFP answers 409 not_resting) had its cancel retried every
    # tick forever (2,470/2,181/1,450 of the last 4,000 events on the
    # locked-band seats). ON = the not-working class reconciles the ledger
    # (cancel goal state already holds); a suspected fill forces the
    # lineage terminal so the adoption path owns the position. Unknown
    # errors keep retrying (the order may still be resting). OFF = legacy
    # retry storm bit-for-bit.
    rebuild_cancel_absent_fix_enabled: bool = True

    # W3 MAE-conditional de-risk (Governor 2026-12-06): a bracket that
    # traded ≤ mae_arm_r birth-R (deep underwater) and then recovered to
    # halfway to TP1 banks reduce_frac of the venue qty and pulls the stop
    # to fee-positive breakeven. One shot per bracket. OFF = legacy
    # bit-for-bit (the trail/BE/offense stack owns the trade untouched).
    mae_derisk_enabled: bool = True
    mae_derisk_arm_r: float = -0.6         # trough must reach ≤ this (R)
    mae_derisk_halfway_frac: float = 0.5   # × (TP1 − entry) recovery arm
    mae_derisk_reduce_frac: float = 0.5    # fraction of venue qty banked
    mae_derisk_min_residual_usd: float = 12.0  # dust guard on the runner

    # Overflow topology (Governor 2026-11-08): an overflow-only account
    # takes a fresh signal ONLY when every peer covering that signal's
    # class is at max positions (peer = another account's published
    # prop_positions.json). Fail-closed on stale/missing peer snapshots.
    overflow_only: bool = False
    overflow_peers: str = ""   # comma-separated prop_positions.json paths
    overflow_stale_s: float = 90.0

    # KingdomView Phase 1 (harness-wiring Law 2): shared kingdom memory.
    # Writer merges ArmyStates + heartbeats + loss_veto + thesis slots →
    # ~/kingdom/prop_kingdom_view.json. Overflow reads view OR legacy
    # peers. PROP_KINGDOM_VIEW=0 → peer-file envy bit-for-bit.
    kingdom_view_enabled: bool = True
    kingdom_view_path: str = ""          # default ~/kingdom/prop_kingdom_view.json
    kingdom_view_peers: str = ""         # state roots or prop_positions paths
    kingdom_view_write: bool = True      # fail-open publish on heartbeat

    # HL reference mark plane (spec §3, GO 2026-11-08): keyless public-info
    # poller, REFERENCE-ONLY (triggers/telemetry, never risk math), staleness
    # abstain, fail-open = pre-plane behavior bit-for-bit.
    hl_marks_enabled: bool = True
    hl_marks_poll_s: float = 10.0
    hl_marks_stale_s: float = 60.0

    equity_poll_s: float = 30.0
    reconcile_s: float = 15.0
    budget_roll_s: float = 60.0
    heartbeat_s: float = 60.0
    signal_tap_s: float = 2.0

    outbox_enabled: bool = False
    outbox_path: str = ""
    outbox_transport: str = "local"  # "local" file | "ssh" pull from the ARIA VM
    outbox_host: str = "aria-prod-v2"
    outbox_zone: str = "europe-west3-c"
    # §7 S3: actionable aria_capital_block rows. PROP_CAPITAL_SURPLUS=0 →
    # standby (census only); risk_block always dropped regardless.
    capital_surplus_enabled: bool = True
    signal_ttl_s: float = 300.0
    # Graph 7 / Monday RTH: xyz: rows keep a longer TTL so turbo2 equity
    # alpha does not die as tap_expired under the shared 300s cursor.
    # <=0 = legacy (crypto TTL for all classes).
    tradfi_signal_ttl_s: float = 3600.0
    # Hot-cursor at boot for the tradfi owner: rewind offset→0 once so
    # in-TTL equity rows are rescanned. Dedup + TTL still bind. False =
    # legacy cold cursor (EOF stays EOF).
    tap_boot_replay: bool = True
    # sleeve split (Governor 2026-11-07): "crypto" | "tradfi" | "all".
    # xyz:-mapped assets are tradfi; "all" = pre-split bit-for-bit.
    asset_class: str = "all"
    # Sleeve side gate (2026-11-30 army): "buy" = longs-only (hold 10k),
    # "sell" = shorts-only (archer), "buy,sell"/empty = both (legacy).
    # Routes archer shorts onto mfp_free; mfp_stock stops short-churn.
    allow_sides: str = ""
    # family partition (Governor 2026-11-08 two-turbo split): comma list of
    # theme families this account trades (prop_harness/families.py). Each
    # family lives on exactly ONE turbo account so the per-account family
    # cap doubles effective same-direction capacity. Empty = no partition.
    families: str = ""
    # Turbo crypto toxic-cohort denylist (ATS-102). Tap-only when
    # asset_class=="crypto". PROP_CRYPTO_DENY=0 → legacy pass-through.
    # PROP_CRYPTO_DENY_SYMBOLS empty → DEFAULT_CRYPTO_DENY_SYMBOLS.
    crypto_deny_enabled: bool = True
    crypto_deny_symbols: str = ""
    # Class-override allowlist (2026-12-06 Hyro equity-perp carve-out):
    # csv of OUTBOX symbols ("ANT-USD,CBRS-USD") exempt from the
    # asset_class crypto/tradfi drop. Hyro lists ANT/CBRS as plain 24/7
    # linear perps so the crypto seat may take them. Empty = legacy.
    tap_class_allow: str = ""
    # L8/L10 latch persistence (CEO audit S4, 2026-11-17): persist the
    # ActBackoff 429 latch into the sleeve state dir; PROP_ACT_BACKOFF_PERSIST=0
    # → legacy memory-only bit-for-bit.
    act_backoff_persist_enabled: bool = True
    # Reader-side TTL prune for post_win_respend / post_win_cooloff latches:
    # expired entries are dropped on read so stale respend_committed values
    # never cap fresh budgets. PROP_STATE_TTL_PRUNE=0 → legacy raw reads.
    state_ttl_prune_enabled: bool = True
    # L7 clock-skew freshness guard (signal_tap): a signal is stale only when
    # BOTH the wall clock and the emit-ts envelope agree. PROP_TAP_SKEW_GUARD=0
    # → legacy wall-clock-only.
    tap_skew_guard_enabled: bool = True
    # HL first-party observer plane (task #37, 2026-11-17): keyless public
    # /info oracle — allMids marks + clearinghouseState per-seat equity/uPnL
    # + metaAndAssetCtxs funding/OI. OBSERVER-CLASS: cross-checks the Propr
    # API mirrors and warms the HL adapter; never sizes, never gates, never
    # orders. Default ON but INERT until the harness wires the tick cadence.
    # PROP_HL_PLANE=0 → dead plane (nothing reads it). Empty wallets =
    # marks-only mode. PROP_HL_PLANE_WALLETS is a csv of seat addresses.
    hl_plane_enabled: bool = True
    hl_plane_wallets: str = ""
    hl_plane_poll_s: float = 30.0
    hl_plane_diverge_bps: float = 50.0
    # Per-poll jump guard (A9, 2026-11-17): a mark jumping > this fraction
    # vs the symbol's last accepted print is quarantined (last good print
    # survives) so a venue cross-scale print can never inflate a raise-only
    # mfe_peak_r ratchet. 0.0 disables (legacy). Forward-wired: consumed at
    # the HLDataPlane construction site when the tick cadence lands.
    hl_plane_jump_frac: float = 0.15

    # HL1 cascade sensor (2026-11-20, Governor ship order): z-score x
    # OI-delta cascade detector over the HLDataPlane. NEUTRAL TELEMETRY
    # ONLY — would-veto / would-abort registers feed the 48h bake; HL2
    # actuation (admission veto >= veto_score opposing side) waits for
    # the bake. Kill PROP_HL_CASCADE=0 → no tick, no registers, legacy.
    hl_cascade_enabled: bool = True
    hl_cascade_window_n: int = 10
    hl_cascade_z_min: float = 2.0
    hl_cascade_z_ref: float = 4.0
    hl_cascade_oi_ref: float = 0.02
    hl_cascade_veto_score: float = 0.75
    hl_cascade_abort_score: float = 0.75
    hl_cascade_stamp_floor: float = 0.25

    # Sweep weakness intent fixes (W1–W5, 2026-12-02). All default ON (LIVE);
    # 0 / False restores pre-fix legacy behavior bit-for-bit.
    # W1: bank profit-lock sign + bank missing-MFE fail-closed + Propr mark guard
    bank_require_profit_lock_enabled: bool = True
    early_tighten_bank_fail_closed: bool = True
    propr_resize_mark_guard: bool = True
    # W2: rebase before sync + birth seed sync + offense partial truth/dust guards
    rebase_before_sync_enabled: bool = True
    rebase_sync_seed_enabled: bool = True
    offense_partial_upnl_guard_enabled: bool = True
    offense_partial_min_residual_usd: float = 12.0
    # W3: scale-invariant relative tolerance for sub-$1 stop_equals_entry & rebase
    close_snapshot_rel_tol_enabled: bool = True
    # W4: cross-side asset cooloff TTL after a losing close (0 = legacy side-only)
    post_loss_cooloff_asset_ttl_s: float = 900.0
    # W5: allow offense_partial peel on MFP seats with single resting TP (rungs<=1)
    mfp_offense_partial_single_rung_enabled: bool = True

    @property
    def floor_line(self) -> float:
        return self.initial_balance - self.internal_floor_usd

    @property
    def disabled_file(self) -> Path:
        return self.state_root / "DISABLED"

    @property
    def loss_veto_artifact(self) -> Path:
        """READ path: the shared artifact when PROP_LOSS_VETO_PATH is set
        (consumer seat), else this seat's own."""
        if self.loss_veto_path:
            return Path(self.loss_veto_path).expanduser()
        return self.state_root / "program" / "loss_veto.json"

    @property
    def loss_veto_write_artifact(self) -> Path:
        """C9 (2026-11-17): the WRITE path is ALWAYS this seat's own state
        root. A consumer seat with PROP_LOSS_VETO_PATH set used to write
        the SHARED path too — polluting the probe's evidence base with the
        consumer's closes. Publishers that should feed the shared artifact
        get it via prop.env pointing their own root (single writer per
        surface, A2)."""
        return self.state_root / "program" / "loss_veto.json"

    @property
    def book_view_artifact(self) -> Path:
        if self.book_view_path:
            return Path(self.book_view_path).expanduser()
        return self.state_root / "program" / "book_view.json"

    @property
    def kingdom_view_artifact(self) -> Path:
        if self.kingdom_view_path:
            return Path(self.kingdom_view_path).expanduser()
        from .brains.kingdom_view import DEFAULT_VIEW_PATH
        return Path(DEFAULT_VIEW_PATH).expanduser()

    @property
    def journal_path(self) -> Path:
        return self.state_root / "journal" / "events.jsonl"

    @property
    def arbiter_edge_artifact(self) -> Path:
        """E3/H1–H2 belief artifact — seat-local; never events.jsonl."""
        return self.state_root / "program" / "arbiter_edge.json"

    @property
    def trend_phase_stats_artifact(self) -> Path:
        """H4 phase×side expectancy — Case A serial-abort learning."""
        return self.state_root / "program" / "trend_phase_stats.json"

    @property
    def venue_trend_state_path(self) -> Path:
        """E2 persist — mark hist + phases across boot (no amnesia)."""
        return self.state_root / "venue_trend_state.json"

    @classmethod
    def from_env(cls) -> "PropConfig":
        state_root = Path(os.environ.get("PROP_STATE_ROOT", DEFAULT_STATE_ROOT)).expanduser()
        load_env_file(state_root / "prop.env")
        # state_root may itself be set by the env file just loaded
        state_root = Path(os.environ.get("PROP_STATE_ROOT", str(state_root))).expanduser()

        def f(name: str, default: float) -> float:
            raw = os.environ.get(f"PROP_{name}", "")
            return float(raw) if raw else default

        def i(name: str, default: int) -> int:
            raw = os.environ.get(f"PROP_{name}", "")
            return int(raw) if raw else default

        def b(name: str, default: bool) -> bool:
            raw = os.environ.get(f"PROP_{name}", "")
            return raw.lower() in ("1", "true", "yes") if raw else default

        return cls(
            enabled=b("ENABLED", False),
            api_key=os.environ.get("PROP_API_KEY") or os.environ.get("PROPR_API_KEY", ""),
            api_secret=os.environ.get("PROP_API_SECRET", ""),
            max_leverage_cap=f("MAX_LEVERAGE_CAP", 10.0),
            api_url=os.environ.get("PROP_API_URL", DEFAULT_API_URL),
            account_id=os.environ.get("PROP_ACCOUNT_ID", ""),
            state_root=state_root,
            initial_balance=f("INITIAL_BALANCE", 5000.0),
            internal_floor_usd=f("INTERNAL_FLOOR_USD", 150.0),
            floor_anchor_enabled=b("FLOOR_ANCHOR", True),
            floor_anchor_buffer_usd=f("FLOOR_ANCHOR_BUFFER_USD", 25.0),
            min_viable_deny_enabled=b("MIN_VIABLE_DENY", True),
            min_viable_risk_usd=f("MIN_VIABLE_RISK_USD", 7.0),
            committed_resync_enabled=b("COMMITTED_RESYNC", True),
            auth_breaker_max_fails=i("AUTH_BREAKER_N", 5),
            hard_zero_headroom_usd=f("HARD_ZERO_HEADROOM_USD", 30.0),
            r_base_usd=f("R_BASE_USD", 5.0),
            r_max_usd=f("R_MAX_USD", 7.5),
            budget_floor_usd=f("BUDGET_FLOOR_USD", 5.0),
            budget_divisor=f("BUDGET_DIVISOR", 10.0),
            max_positions=i("MAX_POSITIONS", 3),
            disable_flattens=b("DISABLE_FLATTENS", False),
            profile=os.environ.get("PROP_PROFILE", "standard"),
            eval_daily_budget_usd=f("EVAL_DAILY_BUDGET_USD", 40.0),
            eval_trend_budget_usd=f("EVAL_TREND_BUDGET_USD", 50.0),
            eval_coh_big=f("EVAL_COH_BIG", 7.0),
            eval_coh_big_tradfi=(f("EVAL_COH_BIG_TRADFI", 0.0) or None),
            eval_coh_big_tradfi_usopen=(
                f("EVAL_COH_BIG_TRADFI_USOPEN", 0.0) or None),
            eval_coh_max=f("EVAL_COH_MAX", 8.5),
            eval_risk_frac=f("EVAL_RISK_FRAC", 0.70),
            eval_margin_cap_frac=f("EVAL_MARGIN_CAP_FRAC", 0.30),
            eval_be_arm_r=f("EVAL_BE_ARM_R", 0.5),
            deadzone_be_lock_enabled=b("DEADZONE_BE_LOCK", True),
            deadzone_be_lock_r=f("DEADZONE_BE_LOCK_R", 0.25),
            harvest_budget_release_enabled=b("HARVEST_BUDGET_RELEASE", True),
            defensive_probe_deny_enabled=b("DEFENSIVE_PROBE_DENY", True),
            eval_max_reloads=i("EVAL_MAX_RELOADS", 1),
            coh_size_bump_enabled=b("COH_SIZE_BUMP", True),
            coh_size_bump_tradfi_threshold=f(
                "COH_SIZE_BUMP_TRADFI_THR", 3.5),
            coh_size_bump_tradfi_mult=f(
                "COH_SIZE_BUMP_TRADFI_MULT", 1.40),
            coh_size_bump_crypto_threshold=f(
                "COH_SIZE_BUMP_CRYPTO_THR", 7.5),
            coh_size_bump_crypto_mult=f(
                "COH_SIZE_BUMP_CRYPTO_MULT", 1.25),
            slot_reserve_enabled=b("SLOT_RESERVE", False),
            slot_reserve_slots=i("SLOT_RESERVE_SLOTS", 1),
            eval_tradfi_min_risk_enabled=b("EVAL_TRADFI_MIN_RISK", True),
            eval_tradfi_min_risk_usd=f("EVAL_TRADFI_MIN_RISK_USD", 14.0),
            eval_tradfi_cost_hard_cap=f("EVAL_TRADFI_COST_HARD_CAP", 0.30),
            eval_tradfi_account_risk_enabled=b(
                "EVAL_TRADFI_ACCOUNT_RISK", True),
            eval_tradfi_account_risk_frac=f(
                "EVAL_TRADFI_ACCOUNT_RISK_FRAC", 0.005),
            eval_tradfi_min_notional_usd=f(
                "EVAL_TRADFI_MIN_NOTIONAL_USD", 0.0),
            ghost_min_notional_usd=f("GHOST_MIN_NOTIONAL_USD", 0.0),
            formation_tagging_enabled=b("FORMATION_TAGGING", True),
            formation_cavalry_armed=b("FORMATION_CAVALRY_ARMED", False),
            formation_priority_enabled=b("FORMATION_PRIORITY", True),
            formation_archer_slot_live=b("FORMATION_ARCHER_SLOT_LIVE", False),
            formation_size_enabled=b("FORMATION_SIZE", False),
            formation_size_mults=os.environ.get(
                "PROP_FORMATION_SIZE_MULTS",
                "cavalry:1.15,giant:1.0,archer:0.70,park:0.40"),
            formation_park_promote_enabled=b("FORMATION_PARK_PROMOTE", False),
            formation_park_promote_min_coh=f(
                "FORMATION_PARK_PROMOTE_COH", 3.5),
            venue=os.environ.get("PROP_VENUE", "propr").strip().lower()
            or "propr",
            mfp_trigger_preflight=b("MFP_TRIGGER_PREFLIGHT", True),
            mfp_trigger_min_gap_bps=f("MFP_TRIGGER_MIN_GAP_BPS", 20.0),
            mfp_trigger_reject_cooloff_s=f(
                "MFP_TRIGGER_REJECT_COOLOFF_S", 600.0),
            mfp_resize_mark_guard=b("MFP_RESIZE_MARK_GUARD", True),
            mfp_flatten_at_birth=b("MFP_FLATTEN_AT_BIRTH", True),
            mfp_close_leg_sweep=b("MFP_CLOSE_LEG_SWEEP", True),
            mfp_flip_flatten_enabled=b("MFP_FLIP_FLATTEN", True),
            mfp_tp_rungs=i("MFP_TP_RUNGS", 1),
            mfp_cancel_before_replace=b(
                "MFP_CANCEL_BEFORE_REPLACE", True),
            mfp_resize_settle_s=f("MFP_RESIZE_SETTLE_S", 2.0),
            mfp_exit_orders_resize=b("MFP_EXIT_ORDERS_RESIZE", True),
            mfp_protective_tp=b("MFP_PROTECTIVE_TP", True),
            mfp_orphan_opener_sweep=b("MFP_ORPHAN_OPENER_SWEEP", True),
            locked_surplus_mute_enabled=b("LOCKED_SURPLUS_MUTE", True),
            mfp_tp_rung_trim_enabled=b("MFP_TP_RUNG_TRIM", True),
            eval_crypto_min_risk_enabled=b("EVAL_CRYPTO_MIN_RISK", True),
            eval_crypto_min_risk_usd=f("EVAL_CRYPTO_MIN_RISK_USD", 7.0),
            eval_crypto_cost_hard_cap=f("EVAL_CRYPTO_COST_HARD_CAP", 0.30),
            # Kill: PROP_CRYPTO_MIN_COH_FIRE=0 (legacy admit any coh).
            crypto_min_coh_fire_enabled=(
                False if os.environ.get("PROP_CRYPTO_MIN_COH_FIRE", "")
                .strip() in ("0", "0.0") else True
            ) if "PROP_CRYPTO_MIN_COH_FIRE" in os.environ else True,
            crypto_min_coh_fire=f("CRYPTO_MIN_COH_FIRE", 7.5),
            # Kill: PROP_TRADFI_MIN_COH_FIRE=0 or unset (legacy).
            tradfi_min_coh_fire_enabled=(
                False if os.environ.get("PROP_TRADFI_MIN_COH_FIRE", "")
                .strip() in ("0", "0.0") else True
            ) if "PROP_TRADFI_MIN_COH_FIRE" in os.environ else True,
            tradfi_min_coh_fire=f("TRADFI_MIN_COH_FIRE", 0.0),
            be_trail_invariant_enabled=b("BE_TRAIL_INVARIANT", True),
            coh_stamp_invariant_enabled=b("COH_STAMP_INVARIANT", True),
            day_budget_latch_enabled=b("DAY_BUDGET_LATCH", True),
            day_budget_latch_loss_r=f("DAY_BUDGET_LATCH_LOSS_R", -0.7),
            day_budget_latch_t_fast_s=f("DAY_BUDGET_LATCH_T_FAST_S", 300.0),
            day_budget_latch_spent_threshold=f(
                "DAY_BUDGET_LATCH_SPENT", 0.70),
            r_green_lock_enabled=b("R_GREEN_LOCK", True),
            r_green_lock_peak_mult=f("R_GREEN_LOCK_PEAK_MULT", 1.5),
            r_green_lock_giveback=f("R_GREEN_LOCK_GIVEBACK", 0.60),
            company_portfolio_rung_enabled=b("COMPANY_PORTFOLIO_RUNG", True),
            company_g3_breaker_usd=f("COMPANY_G3_BREAKER_USD", -250.0),
            harvest_basket_tp_enabled=b("HARVEST_BASKET_TP", True),
            harvest_basket_giveback=f("HARVEST_BASKET_GIVEBACK", 0.65),
            harvest_basket_min_peak_r=f("HARVEST_BASKET_MIN_PEAK_R", 1.0),
            harvest_basket_min_legs=i("HARVEST_BASKET_MIN_LEGS", 2),
            mfe_sharpen_enabled=b("MFE_SHARPEN", True),
            mfe_sharpen_peak_usd=f("MFE_SHARPEN_PEAK_USD", 30.0),
            mfe_sharpen_floor_frac=f("MFE_SHARPEN_FLOOR_FRAC", 0.5),
            mfe_sharpen_min_floor_usd=f("MFE_SHARPEN_MIN_FLOOR_USD", 20.0),
            mfe_sharpen_banked_floor_frac=f(
                "MFE_SHARPEN_BANKED_FLOOR_FRAC", 0.75),
            big_bet_ladder_enabled=b("BIG_BET_LADDER", True),
            big_bet_ladder_min_risk_usd=f("BIG_BET_LADDER_MIN_RISK", 20.0),
            crypto_tp_tighten_enabled=b("CRYPTO_TP_TIGHTEN", True),
            bank_protect_enabled=b("BANK_PROTECT", True),
            bank_protect_min_usd=f("BANK_PROTECT_MIN_USD", 20.0),
            runner_bank_floor_enabled=b("RUNNER_BANK_FLOOR", True),
            live_peak_lock_enabled=b("LIVE_PEAK_LOCK", False),
            live_peak_lock_min_floor_usd=f(
                "LIVE_PEAK_LOCK_MIN_FLOOR_USD", 20.0),
            live_peak_lock_rungs_r=os.environ.get(
                "PROP_LIVE_PEAK_LOCK_RUNGS_R",
                "0.5:0.50,0.75:0.40,1.0:0.50,1.5:0.55,2.5:0.65,4.0:0.75"),
            live_peak_atr_k=f("LIVE_PEAK_ATR_K", 1.25),
            fee_be_mult=f("FEE_BE_MULT", 2.2),
            live_peak_lock_upnl_waiver=b("LIVE_PEAK_LOCK_UPNL_WAIVER", True),
            # W2 (2026-12-02): default-on across ALL venues so small/Mid Propr
            # tickets lock honest peak*frac instead of FTM; PROP_*=0 kills.
            live_peak_lock_residual_floor=b("LIVE_PEAK_LOCK_RESIDUAL_FLOOR", True),
            loss_veto_enabled=b("LOSS_VETO_ENABLED", True),
            loss_veto_path=os.environ.get("PROP_LOSS_VETO_PATH", ""),
            loss_veto_min_n=i("LOSS_VETO_MIN_N", 5),
            loss_veto_materiality_enabled=b("LOSS_VETO_MATERIALITY", True),
            loss_veto_min_shrunk_r=f("LOSS_VETO_MIN_SHRUNK_R", 0.01),
            loss_veto_min_abs_pnl_usd=f(
                "LOSS_VETO_MIN_ABS_PNL_USD", 10.0),
            protection_resize_enabled=b("PROTECTION_RESIZE_ENABLED", True),
            family_cap_enabled=b("FAMILY_CAP_ENABLED", True),
            family_opposite_enabled=b("FAMILY_OPPOSITE", True),
            family_opposite_coh_lambda=f("FAMILY_OPP_COH_LAMBDA", 1.15),
            family_opposite_coh_delta=f("FAMILY_OPP_COH_DELTA", 0.50),
            family_opposite_kappa_boost=f("FAMILY_OPP_KAPPA_BOOST", 1.00),
            family_opposite_coh_floor=f("FAMILY_OPP_COH_FLOOR", 2.0),
            family_opposite_upnl_min=f("FAMILY_OPP_UPNL_MIN", 1.0),
            cluster_weak_harvest_enabled=b("CLUSTER_WEAK_HARVEST", True),
            cluster_weak_harvest_kappa_min=f(
                "CLUSTER_WEAK_HARVEST_KAPPA_MIN", 0.70),
            cluster_weak_harvest_mfe_weak_max=f(
                "CLUSTER_WEAK_HARVEST_MFE_WEAK_MAX", 0.15),
            cluster_weak_harvest_age_min_s=f(
                "CLUSTER_WEAK_HARVEST_AGE_MIN_S", 600.0),
            cluster_weak_harvest_mae_deep_r=f(
                "CLUSTER_WEAK_HARVEST_MAE_DEEP_R", -0.40),
            cluster_weak_harvest_peer_min_mfe_r=f(
                "CLUSTER_WEAK_HARVEST_PEER_MIN_MFE_R", 0.25),
            mixed_book_arbiter_enabled=b("MIXED_BOOK_ARBITER", True),
            mixed_book_kappa_min=f("MIXED_BOOK_KAPPA_MIN", 0.50),
            mixed_book_delta_min=f("MIXED_BOOK_DELTA_MIN", 0.15),
            mixed_book_d_floor=f("MIXED_BOOK_D_FLOOR", 0.20),
            mixed_book_age_min_s=f("MIXED_BOOK_AGE_MIN_S", 300.0),
            mixed_book_admission_freeze_enabled=b(
                "MIXED_BOOK_ADMISSION_FREEZE", True),
            mixed_book_learn_enabled=b("MIXED_BOOK_LEARN", True),
            mixed_book_learn_min_n=i("MIXED_BOOK_LEARN_MIN_N", 8),
            mixed_book_learn_k=f("MIXED_BOOK_LEARN_K", 20.0),
            cost_risk_max_frac=f("COST_RISK_MAX_FRAC", 0.10),
            crypto_comove_enabled=b("CRYPTO_COMOVE_GATE", True),
            crypto_comove_min_legs=i("CRYPTO_COMOVE_MIN_LEGS", 1),
            crypto_comove_min_dom_risk_usd=f(
                "CRYPTO_COMOVE_MIN_DOM_RISK", 0.0),
            crypto_comove_flip_enabled=b("CRYPTO_COMOVE_FLIP", True),
            crypto_comove_flip_live=b("CRYPTO_COMOVE_FLIP_LIVE", False),
            crypto_comove_flip_prefer_flat=b(
                "CRYPTO_COMOVE_FLIP_PREFER_FLAT", True),
            crypto_comove_flip_underwater_s=f(
                "CRYPTO_COMOVE_FLIP_UNDERWATER_S", 900.0),
            crypto_comove_flip_giveback=f(
                "CRYPTO_COMOVE_FLIP_GIVEBACK", 0.60),
            post_win_respend_enabled=b("POST_WIN_RESPEND", True),
            post_win_respend_min_win_usd=f("POST_WIN_RESPEND_MIN_USD", 25.0),
            post_win_respend_min_win_r=f("POST_WIN_RESPEND_MIN_R", 0.70),
            post_win_respend_min_risk_for_r=f(
                "POST_WIN_RESPEND_MIN_RISK", 20.0),
            post_win_respend_ttl_s=f("POST_WIN_RESPEND_TTL_S", 5400.0),
            post_win_respend_max_usd=f("POST_WIN_RESPEND_MAX_USD", 15.0),
            post_win_cooloff_enabled=b("POST_WIN_COOLOFF", False),
            post_win_cooloff_min_win_usd=f("POST_WIN_COOLOFF_MIN_USD", 1.5),
            post_win_cooloff_min_win_r=f("POST_WIN_COOLOFF_MIN_R", 0.20),
            post_win_cooloff_ttl_s=f("POST_WIN_COOLOFF_TTL_S", 1800.0),
            post_loss_cooloff_enabled=b("POST_LOSS_COOLOFF", True),
            post_loss_cooloff_ttl_s=f("POST_LOSS_COOLOFF_TTL_S", 1800.0),
            rho_box_enabled=b("RHO_BOX_ENABLED", True),
            rho_box=f("RHO_BOX", 0.12),
            rho_box_min_viable_usd=f("RHO_BOX_MIN_VIABLE_USD", 7.0),
            sleeve_arbiter_enabled=b("SLEEVE_ARBITER", True),
            arb_side_floor_enabled=b("ARB_SIDE_FLOOR", True),
            arb_crypto_buy_floor=f("ARB_CRYPTO_BUY_FLOOR", 7.0),
            arb_crypto_sell_floor=f("ARB_CRYPTO_SELL_FLOOR", 6.5),
            arb_flip_lock_enabled=b("ARB_FLIP_LOCK", True),
            arb_flip_window_s=f("ARB_FLIP_WINDOW_S", 14400.0),
            arb_flip_bank_usd=f("ARB_FLIP_BANK_USD", 50.0),
            arb_flip_cooloff_s=f("ARB_FLIP_COOLOFF_S", 10800.0),
            arb_peak_clamp_enabled=b("ARB_PEAK_CLAMP", True),
            arb_peak_clamp_usd=f("ARB_PEAK_CLAMP_USD", 80.0),
            arb_peak_risk_mult=f("ARB_PEAK_RISK_MULT", 1.5),
            arb_headroom_floor_enabled=b("ARB_HEADROOM_FLOOR", True),
            arb_headroom_floor_usd=f("ARB_HEADROOM_FLOOR_USD", 40.0),
            arb_headroom_coh_target=f("ARB_HEADROOM_COH_TARGET", 7.5),
            arb_gambit_enabled=b("ARB_GAMBIT", True),
            arb_gambit_trigger_usd=f("ARB_GAMBIT_TRIGGER_USD", 100.0),
            arb_gambit_risk_usd=f("ARB_GAMBIT_RISK_USD", 35.0),
            arb_gambit_coh_floor=f("ARB_GAMBIT_COH_FLOOR", 7.0),
            arb_gambit_tradfi_floor=f("ARB_GAMBIT_TRADFI_FLOOR", 4.0),
            arb_gambit_max_pos=i("ARB_GAMBIT_MAX_POS", 2),
            arb_gambit_revive_wins=i("ARB_GAMBIT_REVIVE_WINS", 3),
            arb_gambit_scratch_usd=f("ARB_GAMBIT_SCRATCH_USD", 1.0),
            arb_gambit_latch_clear_enabled=b(
                "ARB_GAMBIT_LATCH_CLEAR_ENABLED", True),
            firm_flip_broadcast_enabled=b("PROP_FLIP_BROADCAST", True),
            firm_concentration_guard_enabled=b(
                "PROP_CONCENTRATION_GUARD", True),
            firm_sibling_loss_quar_enabled=b(
                "PROP_SIBLING_LOSS_QUAR", True),
            firm_penalty_cap=f("PROP_FIRM_PENALTY_CAP", 1.0),
            firm_flip_penalty=f("PROP_FIRM_FLIP_PENALTY", 0.5),
            firm_loss_penalty=f("PROP_FIRM_LOSS_PENALTY", 0.5),
            firm_wounded_headroom_usd=f("PROP_FIRM_WOUNDED_HEADROOM", 40.0),
            firm_conc_min_count=i("PROP_FIRM_CONC_MIN_COUNT", 3),
            firm_loss_min_r=f("PROP_FIRM_LOSS_MIN_R", 0.75),
            firm_loss_min_hold_s=f("PROP_FIRM_LOSS_MIN_HOLD_S", 900.0),
            firm_loss_quar_s=f("PROP_FIRM_LOSS_QUAR_S", 3600.0),
            arb_tail_incremental=b("ARB_TAIL_INCREMENTAL", True),
            arb_tail_backfill_bytes=i("ARB_TAIL_BACKFILL_BYTES", 33554432),
            reentry_latch_enabled=b("REENTRY_LATCH", True),
            reentry_latch_ttl_s=f("REENTRY_LATCH_TTL_S", 1800.0),
            tap_seen_confirm_enabled=b("TAP_SEEN_CONFIRM", True),
            tap_ttl_prune_enabled=b("TAP_TTL_PRUNE", True),
            tap_mfp_market_filter_enabled=b("TAP_MFP_MARKET_FILTER", True),
            arm_boot_replay=b("ARM_BOOT_REPLAY", False),
            symbol_min_coh_fire=os.environ.get(
                "PROP_SYMBOL_MIN_COH_FIRE", "XAUT:4.0,GOLD:4.0"),
            book_view_enabled=b("BOOK_VIEW", True),
            book_view_firm=os.environ.get(
                "PROP_BOOK_VIEW_FIRM", "").strip().lower(),
            book_view_firm_filter_enabled=b("BOOK_VIEW_FIRM_FILTER", True),
            company_conflict_block_enabled=b(
                "COMPANY_CONFLICT_BLOCK", True),
            company_twin_block_enabled=b("COMPANY_TWIN_BLOCK", True),
            company_twin_window_s=f("COMPANY_TWIN_WINDOW_S", 120.0),
            portfolio_risk_gate_enabled=b("PORTFOLIO_RISK_GATE", True),
            portfolio_risk_frac=f("PORTFOLIO_RISK_FRAC", 0.01),
            formation_cluster_cap_enabled=b("FORMATION_CLUSTER_CAP", True),
            formation_cluster_max_risk_usd=f(
                "FORMATION_CLUSTER_MAX_RISK_USD", 100.0),
            formation_cluster_max_seats=i("FORMATION_CLUSTER_MAX_SEATS", 2),
            formation_breaker_enabled=b("FORMATION_BREAKER", True),
            formation_breaker_threshold_usd=f(
                "FORMATION_BREAKER_THRESHOLD_USD", -250.0),
            anti_lock_enabled=b("ANTI_LOCK", True),
            anti_lock_block_enabled=b("ANTI_LOCK_BLOCK", True),
            anti_lock_min_sleeves=i("ANTI_LOCK_MIN_SLEEVES", 3),
            index_basket_enabled=b("INDEX_BASKET_GATE", True),
            harvest_fascia_enabled=b("HARVEST_FASCIA", True),
            harvest_fascia_floor=f("HARVEST_FASCIA_FLOOR", 0.75),
            rung_tighten_enabled=b("RUNG_TIGHTEN", True),
            veto_ttl_sweep_enabled=b("VETO_TTL_SWEEP", True),
            loss_veto_winddown_guard_enabled=b("LOSS_VETO_WINDDOWN_GUARD",
                                               True),
            twin_stamp_after_veto_enabled=b("TWIN_STAMP_AFTER_VETO", True),
            time_stop_enabled=b("TIME_STOP", True),
            time_stop_min_hold_s=f("TIME_STOP_MIN_HOLD_S", 1800.0),
            time_stop_giveup_s=f("TIME_STOP_GIVEUP_S", 14400.0),
            time_stop_mfe_floor_r=f("TIME_STOP_MFE_FLOOR_R", 0.25),
            time_stop_park_mfe_floor_r=f(
                "TIME_STOP_PARK_MFE_FLOOR_R", 0.50),
            rebase_downsize_enabled=b("REBASE_DOWNSIZE_ENABLED", True),
            rebase_stop_refloor_enabled=b("REBASE_STOP_REFLOOR", True),
            rebase_tolerance_frac=f("REBASE_TOLERANCE_FRAC", 0.20),
            coh_retreat_enabled=b("COH_RETREAT", True),
            coh_retreat_coh_max=f("COH_RETREAT_COH_MAX", 3.60),
            coh_retreat_mae_deep_r=f("COH_RETREAT_MAE_DEEP_R", -0.40),
            coh_retreat_mfe_weak_max=f("COH_RETREAT_MFE_WEAK_MAX", 0.25),
            coh_retreat_age_min_s=f("COH_RETREAT_AGE_MIN_S", 600.0),
            family_flip_long_harvest_enabled=(
                b("FAMILY_FLIP_LONG_HARVEST", True)
                and b("MFP_CLOSE_LONG_FAMILY_FLIP", True)),
            family_flip_long_trail_enabled=b(
                "FAMILY_FLIP_LONG_TRAIL", True),
            family_flip_mfe_close_min=f(
                "FAMILY_FLIP_MFE_CLOSE_MIN", 0.20),
            family_flip_mae_fire=f("FAMILY_FLIP_MAE_FIRE", -0.25),
            family_flip_mfe_mae_min=f("FAMILY_FLIP_MFE_MAE_MIN", 0.10),
            family_flip_mfe_trail_min=f(
                "FAMILY_FLIP_MFE_TRAIL_MIN", 0.20),
            family_flip_min_opp_shorts=i(
                "FAMILY_FLIP_MIN_OPP_SHORTS", 2),
            family_flip_giveback_min_r=f(
                "FAMILY_FLIP_GIVEBACK_MIN_R", 0.15),
            family_flip_age_min_s=f("FAMILY_FLIP_AGE_MIN_S", 300.0),
            family_flip_trail_lock_frac=f(
                "FAMILY_FLIP_TRAIL_LOCK_FRAC", 0.50),
            opposite_reload_enabled=b("OPPOSITE_RELOAD", True),
            opposite_reload_min_age_s=f("OPPOSITE_RELOAD_MIN_AGE_S", 300.0),
            opposite_reload_atr_mult=f("OPPOSITE_RELOAD_ATR_MULT", 0.25),
            opposite_reload_coh_min=f("OPPOSITE_RELOAD_COH_MIN", 3.5),
            coh_size_bump_edge_gate_enabled=b(
                "COH_SIZE_BUMP_EDGE_GATE", True),
            coh_size_bump_edge_min_coh=f(
                "COH_SIZE_BUMP_EDGE_MIN_COH", 4.5),
            venue_trend_z_enabled=b("VENUE_TREND_Z", True),
            venue_trend_abort_enabled=b("VENUE_TREND_ABORT", True),
            venue_trend_window_n=int(f("VENUE_TREND_WINDOW_N", 10)),
            venue_trend_z_min=f("VENUE_TREND_Z_MIN", 2.0),
            venue_trend_z_ref=f("VENUE_TREND_Z_REF", 4.0),
            venue_trend_abort_score=f("VENUE_TREND_ABORT_SCORE", 0.75),
            tap_arbiter_meta_enabled=b("TAP_ARBITER_META", True),
            venue_trend_lifecycle_enabled=b("VENUE_TREND_LIFECYCLE", True),
            venue_trend_lifecycle_actuate=b(
                "VENUE_TREND_LIFECYCLE_ACTUATE", True),
            venue_trend_expansion_ticks=i("VENUE_TREND_EXPANSION_TICKS", 2),
            venue_trend_aftermath_s=f("VENUE_TREND_AFTERMATH_S", 600.0),
            venue_trend_family_refractory_s=f(
                "VENUE_TREND_FAMILY_REFRACTORY_S", 600.0),
            venue_trend_admission_all_venues_enabled=b(
                "VENUE_TREND_ADMISSION_ALL_VENUES", True),
            venue_trend_trigger_mae_abort_enabled=b(
                "VENUE_TREND_TRIGGER_MAE_ABORT", True),
            venue_trend_trigger_mae_r=f("VENUE_TREND_TRIGGER_MAE_R", -0.40),
            venue_trend_trigger_mfe_weak_max=f(
                "VENUE_TREND_TRIGGER_MFE_WEAK_MAX", 0.25),
            venue_trend_trigger_reheat_s=f(
                "VENUE_TREND_TRIGGER_REHEAT_S", 180.0),
            arbiter_edge_enabled=b("ARBITER_EDGE", True),
            arbiter_edge_actuate=b("ARBITER_EDGE_ACTUATE", True),
            arbiter_edge_min_n=i("ARBITER_EDGE_MIN_N", 5),
            arbiter_edge_h4_skip_quiet=b("ARBITER_EDGE_H4_SKIP_QUIET", True),
            mba_arbiter_prior_enabled=b("MBA_ARBITER_PRIOR", True),
            mba_arbiter_prior_actuate=b("MBA_ARBITER_PRIOR_ACTUATE", True),
            mba_arbiter_prior_w=f("MBA_ARBITER_PRIOR_W", 0.10),
            stop_floor_enabled=b("STOP_FLOOR", True),
            stop_floor_pct_crypto=f("STOP_FLOOR_PCT_CRYPTO", 0.75),
            stop_floor_pct_tradfi=f("STOP_FLOOR_PCT_TRADFI", 0.50),
            stop_floor_atr_mult=f("STOP_FLOOR_ATR_MULT", 1.0),
            early_tighten_gate_enabled=b("EARLY_TIGHTEN_GATE", True),
            early_tighten_min_age_s=f("EARLY_TIGHTEN_MIN_AGE_S", 300.0),
            early_tighten_be_min_mfe_r=f("EARLY_TIGHTEN_BE_MIN_MFE_R", 0.5),
            early_tighten_harvest_min_mfe_r=f(
                "EARLY_TIGHTEN_HARVEST_MIN_MFE_R", 1.0),
            early_tighten_age_bypass_mfe_r=f(
                "EARLY_TIGHTEN_AGE_BYPASS_MFE_R", 0.75),
            early_tighten_age_bypass_stages=os.environ.get(
                "PROP_EARLY_TIGHTEN_AGE_BYPASS_STAGES",
                "live_peak,breakeven,breakeven_mark"),
            reload_min_mfe_r=f("RELOAD_MIN_MFE_R", 0.5),
            reload_floor_cushion_r=f("RELOAD_FLOOR_CUSHION_R", 0.35),

            weak_mid_enabled=b("WEAK_MID", True),
            weak_mid_age_s=f("WEAK_MID_AGE_S", 3600.0),
            weak_mid_band_r=f("WEAK_MID_BAND_R", 0.3),
            weak_mid_mae_bound_r=f("WEAK_MID_MAE_BOUND_R", 1.0),
            weak_mid_mfe_cap_r=f("WEAK_MID_MFE_CAP_R", 0.5),
            weak_mid_rebound_min=i("WEAK_MID_REBOUND_MIN", 1),
            weak_mid_scratch_eps=f("WEAK_MID_SCRATCH_EPS", 0.0005),

            offense_state_enabled=b("OFFENSE_STATE", True),
            offense_partial_enabled=b("OFFENSE_PARTIAL", True),
            offense_partial_rungs_r=os.environ.get(
                "PROP_OFFENSE_PARTIAL_RUNGS_R",
                "1.0:0.25,2.0:0.25"),
            offense_runner_floor_frac=f("OFFENSE_RUNNER_FLOOR", 0.5),
            offense_partial_birth_frac_enabled=b(
                "OFFENSE_BIRTH_FRAC", True),
            offense_trail_after_mfe_enabled=b(
                "OFFENSE_TRAIL_AFTER_MFE", True),
            offense_sticky_apex_enabled=b("OFFENSE_STICKY_APEX", True),
            offense_scale_loosen_enabled=b("OFFENSE_SCALE_LOOSEN", False),
            offense_apex_primary=b(
                "OFFENSE_APEX_PRIMARY",
                str(state_root).rstrip("/").endswith("_turbo")
                or str(state_root).rstrip("/").endswith(
                    "/prop_harness_state_turbo")),
            offense_live_peak_measure_enabled=b(
                "OFFENSE_LIVE_PEAK_MEASURE", True),
            book_view_path=os.environ.get("PROP_BOOK_VIEW_PATH", ""),
            maker_entry_enabled=b("MAKER_ENTRY", False),
            maker_entry_timeout_s=f("MAKER_ENTRY_TIMEOUT_S", 8.0),
            maker_entry_taker_fallback=b("MAKER_ENTRY_TAKER_FALLBACK", True),
            cost_move_gate_enabled=b("COST_MOVE_GATE", True),
            cost_move_gate_live=b("COST_MOVE_LIVE", False),
            cost_move_theta=f("COST_MOVE_THETA", 0.25),
            stop_resize_telemetry_enabled=b("STOP_RESIZE_TELEMETRY", True),
            stop_resize_early_s=f("STOP_RESIZE_EARLY_S", 30.0),
            act_backoff_enabled=b("ACT_BACKOFF", True),
            act_backoff_initial_s=f("ACT_BACKOFF_INITIAL_S", 30.0),
            act_backoff_max_s=f("ACT_BACKOFF_MAX_S", 300.0),
            act_backoff_latch_after=i("ACT_BACKOFF_LATCH_AFTER", 3),
            stop_arbiter_enabled=b("STOP_ARBITER", True),
            stop_arbiter_dust_frac=f("STOP_ARBITER_DUST_FRAC", 0.0005),
            stop_arbiter_dust_r=f("STOP_ARBITER_DUST_R", 0.02),
            stop_arbiter_fail_backoff_s=f("STOP_ARBITER_FAIL_BACKOFF_S", 300.0),
            dust_release_enabled=b("DUST_RELEASE", True),
            algedonic_latch_enabled=b("ALGEDONIC_LATCH", True),
            budget_realized_enabled=b("BUDGET_REALIZED", True),
            mae_tracker_enabled=b("MAE_TRACKER", True),
            loss_veto_asset_grain_enabled=b("LOSS_VETO_ASSET_GRAIN", False),
            edge_boost_enabled=b("EDGE_BOOST", True),
            edge_boost_min_n=i("EDGE_BOOST_MIN_N", 5),
            edge_boost_min_expectancy=f("EDGE_BOOST_MIN_EXPECTANCY", 0.5),
            edge_boost_max_mult=f("EDGE_BOOST_MAX_MULT", 1.5),
            edge_boost_r_based_enabled=b("EDGE_BOOST_R_BASED", True),
            edge_boost_min_r=f("EDGE_BOOST_MIN_R", 0.10),
            edge_boost_full_n=i("EDGE_BOOST_FULL_N", 20),
            edge_boost_veto_quarantine_s=f(
                "EDGE_BOOST_VETO_QUARANTINE_S", 21600.0),
            edge_boost_requires_veto=b("EDGE_BOOST_REQUIRES_VETO", True),
            cohort_account_filter_enabled=b("COHORT_ACCOUNT_FILTER", True),
            cohort_epoch_ts=f("COHORT_EPOCH_TS", 0.0),
            close_restamp_window_s=f("CLOSE_RESTAMP_WINDOW_S", 600.0),
            rebase_min_rel_diff=f("REBASE_MIN_REL_DIFF", 5e-4),
            rebound_tracker_enabled=b("REBOUND_TRACKER", True),
            rebound_sharpen_guard_enabled=b("REBOUND_SHARPEN_GUARD", True),
            rebound_arm_r=f("REBOUND_ARM_R", 0.5),
            rebound_recover_r=f("REBOUND_RECOVER_R", 0.0),
            rebound_min_count=i("REBOUND_MIN_COUNT", 2),
            rebound_suppress_log_ttl_s=f("REBOUND_SUPPRESS_LOG_TTL_S", 300.0),
            taker_fee_rate=f("TAKER_FEE_RATE", 0.00045),
            outbox_enabled=b("OUTBOX_ENABLED", False),
            outbox_path=os.environ.get("PROP_OUTBOX_PATH", ""),
            outbox_transport=os.environ.get("PROP_OUTBOX_TRANSPORT", "local"),
            outbox_host=os.environ.get("PROP_OUTBOX_HOST", "aria-prod-v2"),
            outbox_zone=os.environ.get("PROP_OUTBOX_ZONE", "europe-west3-c"),
            # ATS-59: overflow sleeves (demo) must not scoop capital_block
            # surplus from funded turbos. Explicit PROP_CAPITAL_SURPLUS wins;
            # when unset, overflow_only defaults surplus OFF (standby / observe).
            capital_surplus_enabled=(
                b("CAPITAL_SURPLUS", True)
                if "PROP_CAPITAL_SURPLUS" in os.environ
                else (not b("OVERFLOW_ONLY", False))
            ),
            signal_ttl_s=f("SIGNAL_TTL_S", 300.0),
            tradfi_signal_ttl_s=f("TRADFI_SIGNAL_TTL_S", 3600.0),
            tap_boot_replay=b("TAP_BOOT_REPLAY", True),
            asset_class=os.environ.get("PROP_ASSET_CLASS", "all"),
            allow_sides=os.environ.get("PROP_ALLOW_SIDES", ""),
            families=os.environ.get("PROP_FAMILIES", ""),
            crypto_deny_enabled=b("CRYPTO_DENY", True),
            crypto_deny_symbols=os.environ.get("PROP_CRYPTO_DENY_SYMBOLS", ""),
            tap_class_allow=os.environ.get("PROP_TAP_CLASS_ALLOW", ""),
            act_backoff_persist_enabled=b("ACT_BACKOFF_PERSIST", True),
            state_ttl_prune_enabled=b("STATE_TTL_PRUNE", True),
            tap_skew_guard_enabled=b("TAP_SKEW_GUARD", True),
            overflow_only=b("OVERFLOW_ONLY", False),
            overflow_peers=os.environ.get("PROP_OVERFLOW_PEERS", ""),
            overflow_stale_s=f("OVERFLOW_STALE_S", 90.0),
            kingdom_view_enabled=b("KINGDOM_VIEW", True),
            kingdom_view_path=os.environ.get("PROP_KINGDOM_VIEW_PATH", ""),
            kingdom_view_peers=os.environ.get("PROP_KINGDOM_VIEW_PEERS", ""),
            kingdom_view_write=b("KINGDOM_VIEW_WRITE", True),
            hl_marks_enabled=b("HL_MARKS_ENABLED", True),
            hl_marks_poll_s=f("HL_MARKS_POLL_S", 10.0),
            hl_marks_stale_s=f("HL_MARKS_STALE_S", 60.0),
            hl_plane_enabled=b("HL_PLANE", True),
            hl_plane_wallets=os.environ.get("PROP_HL_PLANE_WALLETS", ""),
            hl_plane_poll_s=f("HL_PLANE_POLL_S", 30.0),
            hl_plane_diverge_bps=f("HL_PLANE_DIVERGE_BPS", 50.0),
            hl_plane_jump_frac=f("HL_PLANE_JUMP_FRAC", 0.15),
            hl_cascade_enabled=b("HL_CASCADE", True),
            hl_cascade_window_n=int(f("HL_CASCADE_WINDOW_N", 10)),
            hl_cascade_z_min=f("HL_CASCADE_Z_MIN", 2.0),
            hl_cascade_z_ref=f("HL_CASCADE_Z_REF", 4.0),
            hl_cascade_oi_ref=f("HL_CASCADE_OI_REF", 0.02),
            hl_cascade_veto_score=f("HL_CASCADE_VETO_SCORE", 0.75),
            hl_cascade_abort_score=f("HL_CASCADE_ABORT_SCORE", 0.75),
            hl_cascade_stamp_floor=f("HL_CASCADE_STAMP_FLOOR", 0.25),
            reload_sync_resize_enabled=b("RELOAD_SYNC_RESIZE", True),
            reload_margin_preflight_enabled=b("RELOAD_MARGIN_PREFLIGHT", True),
            reload_clip_max_usd=f("RELOAD_CLIP_MAX_USD", 0.0),
            reload_abort_bps=f("RELOAD_ABORT_BPS", 25.0),
            stop_twin_sweep_enabled=b("STOP_TWIN_SWEEP", True),
            seed_tracker_enabled=b("SEED_TRACKER", True),
            rebuild_enabled=b("REBUILD_ENABLED", True),
            rebuild_be_band_pct=f("REBUILD_BE_BAND_PCT", 0.002),
            rebuild_signal_ttl_s=f("REBUILD_SIGNAL_TTL_S", 900.0),
            rebuild_max_per_lineage=i("REBUILD_MAX_PER_LINEAGE", 2),
            rebuild_cooloff_s=f("REBUILD_COOLOFF_S", 300.0),
            rebuild_stale_pct=f("REBUILD_STALE_PCT", 0.015),
            rebuild_ttl_s=f("REBUILD_TTL_S", 14400.0),
            rebuild_max_scratches_per_day=i("REBUILD_MAX_SCRATCHES_PER_DAY", 3),
            rebuild_proven_risk_frac=f("REBUILD_PROVEN_RISK_FRAC", 0.5),
            rebuild_fee_budget_frac=f("REBUILD_FEE_BUDGET_FRAC", 0.25),
            sweep_reentry_enabled=b("SWEEP_REENTRY_ENABLED", True),
            sweep_reentry_tau_inval_s=f("SWEEP_REENTRY_TAU_INVAL_S", 1200.0),
            sweep_reentry_kappa=f("SWEEP_REENTRY_KAPPA", 0.30),
            sweep_reentry_risk_frac=f("SWEEP_REENTRY_RISK_FRAC", 0.50),
            sweep_reentry_ttl_s=f("SWEEP_REENTRY_TTL_S", 7200.0),
            sweep_reentry_abort_guard_enabled=b(
                "SWEEP_REENTRY_ABORT_GUARD_ENABLED", True),
            sweep_reentry_scratch_hold_s=f(
                "SWEEP_REENTRY_SCRATCH_HOLD_S", 120.0),
            sweep_reentry_scratch_r_frac=f(
                "SWEEP_REENTRY_SCRATCH_R_FRAC", 0.20),
            sweep_reentry_freshness_s=f("SWEEP_REENTRY_FRESHNESS_S", 7200.0),
            rebase_cap_own_commit_fix_enabled=b(
                "REBASE_CAP_OWN_COMMIT_FIX_ENABLED", True),
            rebuild_cancel_absent_fix_enabled=b(
                "REBUILD_CANCEL_ABSENT_FIX_ENABLED", True),
            mae_derisk_enabled=b("MAE_DERISK_ENABLED", True),
            mae_derisk_arm_r=f("MAE_DERISK_ARM_R", -0.6),
            mae_derisk_halfway_frac=f("MAE_DERISK_HALFWAY_FRAC", 0.5),
            mae_derisk_reduce_frac=f("MAE_DERISK_REDUCE_FRAC", 0.5),
            mae_derisk_min_residual_usd=f("MAE_DERISK_MIN_RESIDUAL_USD",
                                          12.0),
            bank_require_profit_lock_enabled=b(
                "BANK_REQUIRE_PROFIT_LOCK", True),
            early_tighten_bank_fail_closed=b(
                "EARLY_TIGHTEN_BANK_FAIL_CLOSED", True),
            propr_resize_mark_guard=b("PROPR_RESIZE_MARK_GUARD", True),
            rebase_before_sync_enabled=b("REBASE_BEFORE_SYNC", True),
            rebase_sync_seed_enabled=b("REBASE_SYNC_SEED", True),
            offense_partial_upnl_guard_enabled=b(
                "OFFENSE_PARTIAL_UPNL_GUARD", True),
            offense_partial_min_residual_usd=f(
                "OFFENSE_PARTIAL_MIN_RESIDUAL_USD", 12.0),
            close_snapshot_rel_tol_enabled=b("CLOSE_SNAPSHOT_REL_TOL", True),
            post_loss_cooloff_asset_ttl_s=f(
                "POST_LOSS_COOLOFF_ASSET_TTL_S", 900.0),
            mfp_offense_partial_single_rung_enabled=b(
                "MFP_OFFENSE_PARTIAL_SINGLE_RUNG", True),
        )
