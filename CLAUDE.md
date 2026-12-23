# ARIA — Claude Code Context

This file is loaded automatically when you run `claude` inside this project.
Extended architecture, AI Fund Manager spec, and agent details live in `~/kingdom_prompt.md`.

## This Project
- ARIA: autonomous perpetuals trading system on SoDEX mainnet
- Local path: /Users/dayodapper/CascadeProjects/ARIA/
- Server path: /home/dayodapper/ARIA/
- Git remote: https://github.com/ajayi-del/ARIA.git (branch: main)
- Server SSH: gcloud compute ssh aria-prod-v2 --zone=europe-west3-c
- Language: Python 3.12, tmux session: aria
- Test suite: python3 -m pytest tests/ -q (125 tests — all must pass before restart)
- Venv: .venv/bin/python -m pytest tests/ -v

## Who Is Dayo
Dayo Ajayi. Quant trader and builder. GitHub: @ajayi-del.
Expects senior-engineer-level output. Surgical changes only. No half-measures.
Communicates in terse command-style. ALL-CAPS means urgent.
Quant vocabulary: "gate" = risk filter, "coherence" = signal quality, "WTD" = spec.

## Key Files (ARIA)
  core/config.py              — all constants, thresholds, session params
  core/market_engine.py       — MicrostructureAnalyzer, signal computation
  core/risk_engine.py         — Kant gate, DrawdownGuard, recovery mode
  core/strategy_runner.py     — Nietzsche, signal→order pipeline
  core/chancellor.py          — Kingdom-level position governance
  execution/sodex_client.py   — EIP-712 signed order submission
  data/bybit_feed.py          — Bybit WS: candles, OB, liquidation
  data/ssi_feed.py            — SoSValue SSI WebSocket (MAG7/DEFI/MEME/US)
  display/terminal.py         — Live terminal UI
  vault/vault_manager.py      — Watermark, drawdown tracking
  agents/sovereign.py         — Yield-optimized spot agent (◆)
  monitoring/alerts.py        — Telegram alerts (not the Kimi bot)
  kingdom/chancellor.py       — Cross-agent Chancellor logic

## The Philosophy
### KANT — governs structure
Before any trade: "Is this structurally sound?"
Order type, market regime, liquidity, timing, capital structure.
If Kant says no: no trade. No exceptions.

### NIETZSCHE — governs conviction
After Kant approves: "How convicted am I?"
Formula: hist_wr x coherence x agent_alignment
Will states: AGGRESSIVE / CONVICTED / NEUTRAL / CAUTIOUS / ABSTAIN
Size follows conviction. Never full size without full conviction.

### THE CHANCELLOR — governs the kingdom
Constitution (drawdown stored as PERCENT e.g. 8.0 not 0.08):
  max_kingdom_exposure:    60%
  max_symbol_exposure:     15%
  max_daily_loss:           5%
  veto_drawdown:            8.0 (percent scale)
  emergency_halt_balance: REMOVED (0.0, Governor 2026-09-09 — floor was
    anchored to combined equity but balance is per-venue since 2026-08-16;
    the $150 floor halted the $110 Aster sleeve on every candidate)

Agreement → size modifier:
  COMPOUND_STRONG:   1.25x
  COMPOUND_WEAK:     1.00x
  CONFLICT:          0.20x (AUGUR stands down)
  SINGLE_ARIA_STRONG: 0.70x
  SINGLE_ARIA_WEAK:  0.40x
  VETO:              0x

## SoDEX Auth Rules
  GET  (balance, positions, orders): wallet 0xdb87899... in URL, NO X-API-Key
  POST/DELETE (orders, leverage):    X-API-Key = 0x36C54F... (signing key, not wallet)
  Min notional gate: $10 before exchange submission
  SOSO_STAKED=168 → 5% fee discount active

## Signal Architecture
  Tier 1: SoSValue SSI — sector rotation (MAG7SSI, DEFISSI, MEMESSI, USSI)
  Tier 2: Equity momentum / earnings
  Tier 3: Microstructure — sweep ratio, VPIN, stop cluster, order imbalance
  Tier 4: ValueChain cascade — eth_getLogs on-chain liquidation detection (THE EDGE)
  Tier 5: Funding rate regime
  Tier 6: SoDEX liquidation signal

  Signal flow: Raw → macro_applied → session_filter → quant_filter → Kant → Nietzsche → Chancellor → execution

## Regime & Sizing
  13-regime classifier — rank-based momentum, dispersion, coherence
  ATR: 5m for crypto (Bybit-seeded), 15m for equities
  Session multipliers: Asian=0.60x, London=0.85x, US=1.00x, Overlap=1.10x
  Recovery mode: 0.50x cap, floor raised to 5.6 coherence

## Bybit V5 TP/SL (for AUGUR — ARIA uses SoDEX)
  positionIdx: 0 (one-way mode)
  tpTriggerBy / slTriggerBy: "MarkPrice" — prevents wick fills
  Always: entry=mark_price passed to place_order

## Hard Rules For This Project
  1. Never touch tiers 1-6 signal logic without explicit instruction
  2. Never touch Kant, Nietzsche, or Chancellor engines without explicit instruction
  3. Never change leverage cap without explicit instruction
  4. Never restart with open positions — grep "open_positions" logs/aria.log | tail -3
  5. Always run tests before restart: python3 -m pytest tests/ -q
  6. Always show git diff before deploying to server
  7. Drawdown stored as PERCENT (8.0 = 8%) not decimal (0.08) — never mix scales
  8. Grep first, fix later. Never guess.
  9. ALWAYS check exchange API for open positions before restart — never rely on stale log files. The source of truth is the live API (SoDEX positions endpoint), not `logs/aria.log`.
  9. Surgical only. One file, one fix, git diff before deploy.
  10. Kingdom path = /home/dayodapper/kingdom/ (server) never Mac path.
  11. Leverage: 8x max regular trades (2026-09-04 directive — was 10x; +25% margin per notional, smaller ROE swings). Whale-probe 50x untouched.
  12. Chancellor is absolute. No agent overrides VETO.
  13. Verify within 60s after every deploy. Rollback if unexpected.
  14. Journal is permanent. Never delete hist_wr or journal entries.
  15. NEVER delete any file. Deletion requires 3x explicit written approval from Dayo.

## Deploy Flow
  1. Edit local /Users/dayodapper/CascadeProjects/ARIA/
  2. git add -p && git commit -m "fix: <description>"
  3. git push origin main
  4. gcloud compute ssh aria-prod-v2 --zone=europe-west3-c
  5. cd ~/ARIA && git pull && tmux attach -t aria
  6. Restart: Ctrl+C, python3 main.py (only after grep confirms no open positions)
  7. Watch logs for 60s for expected events

## Migration Runbook (if the VM is ever lost)
  ARIA is portable. Irreplaceable state, in order:
    1. GitHub repo (github.com/ajayi-del/ARIA, main) — all code. Safe by design.
    2. Server .env (~/ARIA/.env) — SoDEX wallet/API key, Bybit keys, Telegram token.
       NOT in git (issue #17). Local copy lives only on the server + /tmp/.env.bak-*.
       If VM is dying, scp .env off FIRST.
    3. logs/ runtime state — trade_journal_*.json (permanent, rule #14), journal_archive/,
       param_store.json (learned stop_mults/min_coherence), funding_history.json,
       calendar.db, vault.json. Losing these = losing ARIA's accumulated experience.
    4. ~/aria_watchdog/ (cron: `41 */3 * * * run_cycle.sh`) and ~/kingdom/kingdom_state.json.
  Fresh-host bring-up (~15 min):
    1. Ubuntu 24.04, 2 vCPU/4GB (Hetzner CX22 ~€4/mo is the standing recommendation;
       netcup/OVH acceptable; avoid free tiers for live capital).
    2. git clone → python3.12 venv → pip install -r requirements.txt
    3. Restore .env + logs/ + kingdom/ + watchdog, re-add crontab line.
    4. python3 -m pytest tests/ -q → expect 29F/1279P baseline (#12).
    5. Start via /tmp/aria_restart.sh pattern (setsid nohup). Verify 60s.
    6. Rebind exchange API keys to the new egress IP (Bybit 401 = IP whitelist).
  No inbound ports needed — ARIA is outbound-only. Latency is non-critical (5s cadence).

## Session Workflow
  Step 0: CHECK PRICE WEATHER FIRST (added 2026-07-27 per Dayo) — before touching ARIA,
          read the actual market so tuning matches the season:
          BTC/ETH/SOL/BNB 48h klines (Bybit public API), plus CL-USD and TSM-USD
          mark prices (SoDEX) before the US equity open. Note: leader/laggard
          structure, vol regime (ann. vol from hourly returns), day-type lean.
          A fix that fits a low-vol grind-up is wrong in a cascade season.
  Step 1: grep "open_positions" ~/ARIA/logs/aria.log | tail -3
          grep "AUGUR HEARTBEAT" ~/AUGUR/logs/augur.log | tail -3
          cat /home/dayodapper/kingdom/kingdom_state.json | python3 -m json.tool | head -50
          cat ~/aria_watchdog/report.md | head -40   (autonomous watchdog — see below)
          cat ~/aria_watchdog/proposals.jsonl   (watchdog→local shared memory — see below)
  Step 2: Identify precisely — exact log lines, file + line number, root cause
  Step 3: Propose — git diff format, risk level (low/medium/high)
  Step 4: Wait for approval on high risk
  Step 5: Apply → verify within 60s → rollback if unexpected

## Autonomous Watchdog (server crontab)
  Cron: `41 */3 * * * /home/dayodapper/aria_watchdog/run_cycle.sh` — every 3h (8x daily, 2026-09-04 directive; est. ~$120-160/month on k3, tracked against the fund P&L per docs/WATCHDOG_FUND.md).
  Cycle: health check (process, log freshness, exchange vs tracked positions, rejection storms) → writes ~/aria_watchdog/report.md + cycles.log.
  Before any manual restart, read report.md first — it may already have diagnosed the issue.

### Watchdog Operating Contract (the cron claude reads this file too)
  The watchdog is a junior engineer on call, not a strategist. It MAY: diagnose,
  apply minimal crash/typo fixes, commit+push (server-side commits — expect
  non-fast-forward on next local push, pull --rebase), restart a DEAD bot
  (positions live exchange-side; stops re-place at boot — verified pattern).
  It MUST NOT: touch Kant/Nietzsche/Chancellor, leverage caps, universe lists
  (assets/aster_assets/aster_shadow_assets/aster_kline_assets), explosive_* knobs,
  treasury_* / trend_day_* / campaign_* knobs, capacity-governor / mover-radar /
  aster-maker / rally-slot knobs (daily_cap_*, mover_*, aster_maker_*,
  rally_max_graduated_per_direction), or restart a HEALTHY bot with
  open positions. Hard rules #1-15 bind the watchdog too. Full operative
  contract: ~/aria_watchdog/prompt.md (server).

  **Treasury review (2026-08-19, operator directive)**: the watchdog observes
  the Treasury subsystem slowly, like a quant reviewing a new PM — per-cycle
  health (heartbeat presence with ≥2 positions, order_failed storms, zero
  portfolio_basket_tp_loop_error) plus a daily TREASURY REVIEW inside the EV
  scan: harvest census by reason, runaway-trim over-harvest counterfactuals
  (trim mark vs +4h kline, n≥10 before proposing), margin-recycle quality,
  cluster skew, trailing-lock behavior on reversal days, inert-zone regression
  (heartbeats crossing tp1 with zero orders = the old deadlock in new
  clothes), and the disposition-effect metric (winners should drift toward
  longer holds). All treasury tuning is MUST-NOT class — proposals only.

  **EV scan (2026-08-18, operator directive)**: first cycle after 00:00 UTC the
  watchdog runs a daily quant pass. STEP 0: run `.venv/bin/python
  tools/daily_digest.py` (deterministic precompute — works even when the bot is
  down) and read logs/daily_digest.json + daily_digest_history.jsonl; the
  digest computes gate accuracy/tail-cost, per-symbol expectancy + churn flags,
  size-chain chokepoint, silence census, phantom sweep, fee drag, exit-reason
  pareto, hold asymmetry, per-venue entry slippage vs public klines
  (Bybit/Aster/Yahoo), and ARIA-vs-hodl benchmark (weekly: coherence
  calibration + session attribution on Mondays). The watchdog interprets —
  materiality bar: propose leaks >$1/day or >2× size distortion; quiet book
  with accurate gates = healthy, no proposals.

  **Autonomous 24h fix tier (2026-08-18, operator directive)**: a proposal
  carrying auto_tier:true that ages 24h unvetoed may be implemented by the
  watchdog, ALL of: defect re-verified live; whitelist classes only (false-state
  guards, API contract/shape mismatches, crash/typo/dead-wiring, observability —
  always fail-CLOSED, never more permissive); ≤40 lines/≤2 files; MUST-NOT list
  outranks aging absolutely; suite holds 29F baseline; FLAT book on both venues
  via exchange APIs before restart; one auto-tier fix per 24h; commit "watchdog:
  <slug> (24h auto-tier)" + implemented status line + report.md diff.
  Designed events post-2026-08-16 (do NOT "fix" these): explosive_blocked =
  guards working; explosive_fired / explosive_time_stop / explosive_stop_to_breakeven
  / explosive_cleanup = the armed pilot trading on Aster; Aster positions
  coexisting with SoDEX positions; router_v2_heartbeat dual_listed=3 (BTC/ETH/SOL
  shadow-scored on both venues, SoDEX still owns routing); new report files
  logs/venue_snapshots.jsonl, logs/compression_watchlist.json,
  logs/venue_comparison.json; 32 Aster markPrice streams (29 live + 3 shadow).
  Designed events post-2026-08-19 (Treasury era, also do NOT "fix"):
  treasury_activated / treasury_deactivated (cluster ownership transitions),
  treasury_heartbeat every 60s while active, treasury_native_tp_cancelled
  (managed-cluster members only — inactive positions keeping native TPs is
  intended), treasury_ownership_released, treasury_age_expiry, treasury
  exits in position_closed reasons (treasury_tp1 / treasury_tp2 /
  treasury_trail_lock / treasury_runaway_trim / treasury_margin_recycle),
  treasury_exit_spread_blocked during cascades (L4 gate working).
  Autonomous graduation (2026-08-16, also designed — never "fix" these):
  graduation_eval (hourly evidence eval), subsystem_graduated /
  subsystem_lapsed (TTL privilege transitions), router_graduation_routing
  (graduated router_v2 migrating BTC/ETH/SOL routing to Aster while FLAT —
  lapse flips them back), explosive_blocked with graduated=true (wider caps
  are the earned privilege, not a bug).
  Resolved 2026-08-16: the watchdog's 2026-08-15 combined-equity sizing flag —
  sizing now reads the EXECUTING venue's collateral via venue.venue_balances()
  per-venue cache; kingdom/vault/drawdown keep combined.
  Cost guardrail: watchdog model = kimi-k3 by operator directive 2026-08-29
  (k3 since 08-24; a same-morning k2.6 trial was reversed — k3 quality was
  judged worth it, and the real cost lever is the operator's own Claude
  sessions, so autonomy shifts TO the watchdog for a one-week control
  trial as co-founder / quant / system-optimizer). The watchdog has
  writable cross-cycle memory (~/aria_watchdog/memory/) and Telegram
  reporting (@Portfolioriabot; token in server ~/aria_watchdog/telegram.env
  — secrets never in git). Cost doctrine: deterministic precompute (digest
  + snapshot tools) does the arithmetic, the model judges; plan before
  token spend.
  Mission (operator directive 2026-08-29): profitability is the highest
  priority — grow the fund toward $500k by 2026-12-20 on ~$500/month
  operator deposits + reinvested gains (ARIA pays itself). Mission file,
  milestone ladder, and fund-growth canon live in
  ~/aria_watchdog/memory/mission.md on the server.
  Kill switch: touch ~/aria_watchdog/DISABLED.

### CEO Node (server crontab, updated 2026-10-16)
  Cron: `55 4,12,20 * * * /home/dayodapper/aria_ceo/run_ceo.sh` — 3 sessions/day,
  claude-opus-5 via Anthropic-direct (Governor 2026-10-16: reverted from
  deepseek-flash; deepseek revert = run_ceo.sh.bak-20261016-deepseek),
  --max-turns 120, prompt via STDIN (never argv — 131KB ceiling). The fund's
  chief architect-engineer: god view over the graph (Dayo > contract > CEO >
  Cato). 2026-10-16 mandate (ceo_prompt.md, compacted 16.3KB→9.8KB — war-council
  ceremony stripped per Governor "remove unnecessary rungs and garbage"):
  P0 brain graph (memory/architecture_map.md — who reads/writes what, ownership
  overlaps), P1 exit coherence the cybernetic way (one stop-writer per MFE band
  per class, handoffs that capitalize), P2 management alpha (replay-gated:
  tools/guardian_replay.py CI-excludes-zero before spec), P3 SoDEX+Arcus
  execution alpha (fees, TP thresholds — TP1 touch rate 27.7%), P4 infra
  resilience math, P5 named systems (Arcus layering, loss-as-signal scalper,
  campaign fleet conveyor). Deliverable: memory/exit_coherence_schema.md —
  executable rows (class×band×regime: owner/triggers/handoff state/successor/
  backstop/telemetry/kill switch/replay evidence/splice file:line). Evidence
  pack auto-injected: memory/exit_forensics.md (census + replay table + Class A
  forensics + fanout-race P0). Vetoes/endorses proposals.jsonl, directs Cato
  via ceo_directives.md, persistence law: last_session.md + issues.md +
  proposals every session. MUST-NOT: no trade path/gates/leverage/universe,
  no deploys/restarts, no capital, no editing Cato's files.
  Key: ~/aria_ceo/anthropic.env (chmod 600, never git).
  Kill switch: touch ~/aria_ceo/DISABLED.

### Inter-Node Shared Memory (proposals.jsonl, 2026-08-16)
  ~/aria_watchdog/proposals.jsonl is the shared channel between the two LLM
  nodes (server watchdog cron + local Claude sessions). Append-only JSONL:
  {ts, id, title, rationale, evidence, risk, status, node}. Status flow:
  proposed → accepted/rejected → implemented. The watchdog proposes changes
  outside its fix authority; the local node reads the file at session start
  (Step 1), decides, implements, and appends status updates. Neither node
  edits the other's lines — status transitions are new lines, last wins.
  Since 2026-08-19, effect-claiming proposals also carry estimand,
  identification, n, effect_size, comparisons (see watchdog prompt — the
  causal bar alongside the materiality bar).

## Agent Safety Rails
### Pre-Action Checklist
  1. Have I read the relevant file? (not assumed its content)
  2. Have I grepped the logs for the exact error string?
  3. Is this the minimum change that solves the problem?
  4. Will this break any other module that imports the same function?
  5. Is there an open position that could be affected by a restart?
  6. Can this be rolled back in under 60 seconds?
  7. Is there a test I can run before deploying?

### Confidence Disclosure
  HIGH   — I have read the exact code and logs. Root cause confirmed.
  MEDIUM — I have partial evidence. This is my best hypothesis.
  LOW    — I am reasoning from general patterns. Verify before applying.

### Change Blast Radius
  CONTAINED — one function, one file, no shared state
  MODULE    — one module, may affect importers
  SYSTEM    — shared state (kingdom, chancellor, config), could affect both agents
  CRITICAL  — execution layer, risk gates, live order flow

### Rollback Protocol
  git stash — for local uncommitted changes
  git revert — for committed changes already pushed
  State rollback plan before every SYSTEM/CRITICAL change.

### Position Safety Gate
  Before any restart: grep "open_positions" /home/dayodapper/ARIA/logs/aria.log | tail -3
  Confirm positions=[] or positions={}. If positions exist: wait for close or ask Dayo.

## Prop Army Formation (set 2026-11-14, Governor ultrathink)
Full design: `docs/SLEEVE_FORMATION_20261114.md`. Doctrine: the code is
conquests; sleeves are soldiers. One signal engine (ARIA) drafts soldiers by
coherence; ranks, weapons, and rules of engagement below. Promotions are
earned in the journal, never granted by hope.

### The edge between the two systems (why two venues)
- Propr: crypto + STOCK perps (xyz:), 24/7, cheap ~$30-40 5k eval tickets.
  The golden window 23-02 UTC (turbo2 autopsy: +$70 of the +$47 long net)
  is PHYSICALLY Propr-only — Lucid forces flat by 16:45 ET.
- Lucid: CME futures only (MNQ/MGC/MBT/MET), Pro eval has NO consistency
  rule (grand-size sniper strikes legal; Flex eval 40% = illegal), EOD
  trailing DD locks at start+$100 (day 1: bank small green, widen day 2+),
  lower pass target → carries the BIGGER account attempt.

### Ranks (routing precedence, first match wins)
1. CAVALRY — Lucid Pro; coh ≥ 7.5 macro strikes (BTC/ETH/gold/index only),
   grand size inside DLL, flat by 16:40 ET, 1-2 strikes/day.
2. GIANT — Propr 150k; longs-only coh ≥ 6, 2% risk, $1k min notional,
   golden-window preferred; the treasury when passed. One Giant at a time.
3. KNIGHT — any PASSED/funded account; conservative 0.5-1% risk,
   consistency governor (best-day ≤ 35% of cycle), weekly payout harvest
   ($500 min, 90% split) → war chest buys next week's armies.
4. ARCHER — Propr 5k farm; shorts + 5.7-6.0 probes, $40/day, expendable;
   a passing Archer promotes (book converts longs-only or resets — a funded
   5k never keeps shorting).
5. SNIPER — 5-25k evals attempting pass in 5-7 grand-size trades
   (P ≈ 15-25% per ticket; cheap batches, never rent money). Same 1R/2.5R/5R
   exit ladder; only the size is grand. Retires pass-or-die.

### Evidence base (turbo2 autopsy n=124, 2026-11-14)
Longs PF 1.48 / payoff 2.23 = THE edge (expectancy +0.29R/trade); shorts
PF 0.91 / payoff 1.41 = the leak (38% WR needs ≥ 1.63). Golden hours
23-02 UTC; toxic 15-16 UTC. Realized giveback $58.57 off +$60.73 peak.

### Accounts to buy (month 1 = $350 total)
1. **Propr 150k eval → GIANT** (~$150) — VERIFY price/DD/consistency/payout
   at propr.xyz FIRST (search returned nothing; Governor-confirmed 9% target).
2. **Lucid Pro 50k or 100k → CAVALRY** (~$100-190) — GATE-0 BEFORE PURCHASE:
   (a) algo/API trading permission under Lucid ToS (Tradovate/NinjaTrader) —
   if banned, Cavalry runs manual-advisory (harness emits, Governor clicks);
   (b) Pro pricing + DLL option; (c) confirm EOD-trailing lock mechanics.
3. Month 2+ ($300/mo): weekly Archer/Sniper 5k tickets (~$30-40 ea) +
   one 50k class; payouts compound from month 3.
Existing re-roles (zero cost): turbo2 (tradfi 5k) → longs-only Giant-seed;
turbo (crypto 5k) → Archer (shorts/probes, $40/day).

### Wiring plan
Coin performance analyzed LIVE over the weekend; coin-into-sleeve split +
formation routing wired **Monday night 2026-11-16 (Berlin)**. Until then:
`formation_route` shadow logging only — no new money moves before Gate-0.

### Standing orders (management policy)
Risk scales to each account's DD box (never flat $/day across the formation);
formation-level correlation cap (BTC long Propr + MBT long Lucid = ONE risk);
weekly war council grades every soldier (PF/payoff/compliance/giveback) →
promote / re-role / execute; dead accounts recycled ≤48h; payouts to the war
chest, not the pocket, until $500k funded (6-month ladder: 3× 150k passes +
2× 50-100k Lucid passes — the ladder binds, not the star).

## Recent Deployments (update after every push)
  - **2026-12-23 (latest)** — F-A anticipator coherence wire + F-B VWAP mean-reversion LIVE (42d39a6, Governor "restartv with completed fixes" + "we blewed tooday we needd the strtategies up" + SoDEX-focus directive; scp-deployed to Vultr /root/ARIA, FLAT book pre-restart via exchange API (rule 9), issue-#11 kill -9 after SIGINT ignored, boot 16:17:32 UTC PID 791291)
    - **F-A**: coherence + compass bias wired into the anticipator conveyor sizing/placement (kill switch = legacy bit-for-bit).
    - **F-B vwap_mr (new strategy live)**: `_session_vwap_loop` (SessionVwapStore data plane, boot backfill + unit-volume doctrine for quote-driven micro-turnover) + `_vwap_mr_loop` (AMD-USD fade entries, 13:30-20:00 UTC core hours) — own margin sizing ($20/$60 budget; FastCycleEngine.entry_verdict REJECTED by design, cage_min 3.0 stands down ~0.6-cage MR geometry), LIMIT-at-passive-side placement, journal-intent adoption contract (strategy_tag=vwap_reversion, personality=CAMPAIGN, clOrdID "vwap-" prefix) + _latefill_evictions provenance, exit_verdict closes (stop/tp/time_stop/vwap_cross with 900s min-hold), TTL cancels journal outcome=rejected exit_reason=vwap_ttl_cancel, leverage set→place→restore honoring campaign _fc_lev_state holds, W3 halt doctrine (entries gated, exits/TTL run), |dev|>8% plane-mismatch guard. Kill switches vwap_mr_enabled + SESSION_VWAP_ENABLED.
    - **Venue scope**: SoDEX-only v1 (NVDA/COIN/MSTR/HOOD are Arcus-routed since 2026-11-01 — stand down with throttled vwap_mr_standdown reason=venue_not_sodex telemetry; Governor SoDEX-focus directive same session).
    - **Verified live (PID 791291, ~55 min window)**: session_vwap_started 16:19:11 (AMD-USD, restored=0), vwap_mr_started 16:19:12 (margin 20/budget 60), session_vwap_unit_volume 16:45:16 (unit-volume doctrine accruing bars), gather-loop flowing 17:12:24 (coherence_iv_scored, arcus_scalp_stop_floored COIN 97.15→96.96), F-A fleet_balance_scaling equity 244.37 size_mult 1.3 firing, single python process, 0 current-boot tracebacks (3 log tracebacks = Dec-17 arcus reconnect noise + old fetch_historical artifact). Zero vwap_mr orders = designed silence (no ≥1.5% deviation print since boot).
    - Suite: 197/197 scoped local (vwap_mr_wiring 22 pins incl. AMD doctrine geometry + halt-doctrine ordering + journal contract), 155/155 deployed files on server venv (--noconftest -p no:pytest_ethereum, documented conftest break). Full-suite arcus TestSpecSync failure proven co-run pollution (passes in isolation both trees, arcus untouched by bundle).
    - **Ops note**: server venv pytest needs `--noconftest -p no:pytest_ethereum` (eth_typing plugin break, documented since 2026-08-24). SIGINT ignored again by the old process (issue #11) — kill -9 doctrine applied; book was FLAT.
    - Designed events (do NOT "fix"): vwap_mr_standdown reason ∈ {venue_not_sodex, no_symbol_id, vwap_margin_budget, below_venue_floor}, vwap_mr_plane_guard (|dev|>8% scale-mismatch refusal), session_vwap_unit_volume, vwap_mr_ttl_cancel + journal outcome=rejected exit_reason=vwap_ttl_cancel, vwap_mr_closed_external (PM-absence drop), vwap_mr_fill_adopted.
  - **2026-12-20** — Prop-harness churn bundle: hyro F1/F1b/F3′ + MFP 409-storm (df4df71 + 939a6d3, Governor "SHIP FIXES. MFP HAS ALSO TOTALLY STOPPED TRADING"; scp-deployed to Vultr /root/ARIA, all 6 seats restarted ~14:55 UTC via /root/restart_seat.sh — hyro_core 730238, hyro_5k 730280, mfp_10k 730326, mfp_crypto 730368, mfp_free 730412, mfp_stock2 730454)
    - **F1 abort-scratch guard** (sweep_reentry.arm_verdict): closes with hold <120s AND loss shallower than 0.20R never arm a watcher — the rebase-cap-breach flatten-at-birth churn class (51s same-price closes, −0.11R fee drag) recycled as "quick invalidations" and re-entered INSTANTLY (mark == entry_ref at birth = born-reclaimed) → abort → recycle until day_budget_latched. Kill SWEEP_REENTRY_ABORT_GUARD_ENABLED + SCRATCH_HOLD_S/SCRATCH_R_FRAC (off = legacy).
    - **F1b close freshness window** (live finding same session): the arm scan spanned the whole registry — 16-day-old closes re-armed watchers every 3×TTL tombstone expiry (hyro_core SOL/NEAR, MFP seats). Arm only on closes ≤ SWEEP_REENTRY_FRESHNESS_S (default 7200 = watcher TTL; ≤0 = legacy). Live effect verified: mfp_free journaled sweep_reentry_expired on the ancient watchers post-boot.
    - **F3′ own-commit phantom**: rebase_entry_from_venue committed the risk delta BEFORE the cap read → remaining excluded the bracket's own new risk → rebase_risk_cap_breach fired by construction (12 measured same-price aborts on hyro seats). remaining_ex_own = remaining + new_risk; genuine overruns (committed > budget) still breach with over_budget=true in the event. Kill REBASE_CAP_OWN_COMMIT_FIX_ENABLED. Verified live: lifetime breach count frozen at 12 across restarts, 0 post-boot on all seats.
    - **MFP 409-storm fix** (executor._cancel_lineage_order): a lineage armed in the ledger whose venue order was not working (filled / externally cancelled / never placed — MFP 409 not_resting) had its cancel retried every tick FOREVER — 2,470/2,181/1,450 of the last 4,000 events on mfp_10k/mfp_free/mfp_crypto. _cancel_absent_verdict detects the not-working class (409 or not_resting/"not working"; unknown errors keep retrying). Absent is terminal (mirrors order_gone): suspected fill (positions probe, filled=true) → adoption owns the position; unfilled → never re-arm a ghost. Event rebuild_cancel_absent {filled}. Kill REBUILD_CANCEL_ABSENT_FIX_ENABLED. Verified live: mfp_10k dropped 5 ghost lineages + mfp_crypto 2 on first contact, 0 rebuild_cancel_failed post-boot anywhere.
    - **Verified live (~10 min window)**: 6 seats single-PID alive; post-boot sweep events armed=0 triggered=0 breach=0 on ALL seats; heartbeats fresh (hyro ~50s, MFP per LOCKED cadence); mfp_free harness.out ValueError tail + hyro_5k NameError tail adjudicated as old scrollback (Dec 17 / Dec 6 boot attempts — the provision_leverage NameError site is already fixed on server at main.py:4559; a same-session sed on the Harness.__init__ line-327 site was semantically a no-op, config parameter in scope).
    - Suite: 30 new pins (17 sweep + 3 rebase wrapper + 4 absent-cancel + re-encoded), full prop_harness 70F/1689P = pre-existing baseline stash-verified bit-identical.
    - Designed events (do NOT "fix"): rebuild_cancel_absent with filled=false on locked-band ghost lineages, sweep_reentry_expired on ancient watchers, sweep_reentry arm skips on hold_s<120 scratches (no event — the watcher simply never arms).
  - **2026-12-15** — Gideon F01–F10 hardening of the calibration plane (96f1d91, Gideon-QUANT hosted review verdict SHIP-WITH-FIXES 2026-12-14 — full report /tmp/gideon_calib_verdict.md; deployed to Vultr /root/ARIA via scp+exact-string splice, boot 08:38 UTC PID 562166)
    - **Gideon verdict**: SHIP-WITH-FIXES. RELEASE BOUNDARY: retain GLOBAL-only live consumption (classify_signal hist_wr leg); do NOT wire personality/strategy/coherence/MFE tables live — they stay the audit plane; F01/F02 were release-gating ("deploy F01–F02 immediately, otherwise CALIBRATION_ENABLED=false"). Kill gates K01–K09 defined (rollback triggers: e.g. stale register served past SLO silently, phantom/operator leak into the register, hist_wr leg measurably degrading tier accuracy vs the 0.5 constant).
    - **F01 scan manifest**: scan_journal_closes returns (rows, manifest) — files_expected/read/failed, rows_read/emitted/rejected (outcome, phantom_operator), dupes_skipped, ambiguous_keys, conflicts, exceptions, complete. ANY file failure, internal exception, or conflicting duplicate outcome sets complete=0 → the scan is NEVER published; register stays last-good; calibration_scan_incomplete warning carries the full manifest.
    - **F02 freshness SLO**: register older than CALIBRATION_MAX_AGE_S (default 7200s) is stale — hist_wr falls back to the legacy default + calibration_stale alert (age_s, max_age_s). <=0 disables (legacy). Missing generated_at = stale.
    - **F03 dedup hardening**: primary key (normalized entry_id, normalized closed_at_ms) — string/int ts dedupes; rows missing either part fall back to a content fingerprint (symbol/ts/outcome/pnl rounded) counted ambiguous_keys (never uniqueness proof); same key + DIFFERENT outcome = conflict → fails publish; same outcome = dupe.
    - **F07**: calibration_enabled() rechecked immediately before write_calibration — a mid-scan disable never publishes.
    - **F08**: CalibrationStore cache key (st_mtime_ns, st_size, st_ino) — a same-mtime replacement is never mistaken for unchanged.
    - **F09**: write_calibration — orphaned temp cleanup on every failure path, file fsync before os.replace, directory fsync after.
    - **F10**: NaN/Infinity refused end-to-end — allow_nan=False at json.dump (register stays last-good, no temp leak); pnl_r/mfe_pct/mae_pct isfinite-filtered in the reducer.
    - **Verified live (PID 562166, open-book restart — BTC-USD short re-adopted, startup_sync_complete synced=1)**: calibration_written 08:40:28Z carrying the new manifest fields (n_records=295, global_wr=0.5763, shrunk_wr=0.5714, files_read=18, dupes=1992, ambiguous=0 — dupes = rolling-window day-file overlap correctly skipped), 0 tracebacks ≥9min, 0 calibration_scan_incomplete/loop_error/stale. Suite: 29/29 pins green local + server venv.
    - **Fascia audit same window (proposal, NOT built — awaits Governor sequencing)**: harness seats read NONE of signals/company_wr.json, catalyst_register.json, options_gex.json, etf_flows.json directly (grep-verified) — company_wr consumed only by ARIA skeptic. G1 seats evidence-blind; G2 two half-memories (company_wr excludes ARIA's book; calibration excludes seats); G3 no seat-health bit (hyro_core 401 reconcile blindness poisons company_wr unflagged). R1 seat-health bit + k=20 shrink in tools/company_wr.py; R2 ARIA closes as seat="aria"; R3 harness-side register reader (coordinate with the harness W-work owner).
    - Designed events (do NOT "fix"): calibration_scan_incomplete (last-good kept by design), calibration_stale + hist_wr fallback (SLO working), dupes_skipped > 0 in calibration_written.
  - **2026-12-14** — Calibration plane: journal→state slow loop closes the dead historical_wr register (d5e1138, Governor "JUST SHIP IT… WE ALSO PRODUCE DATA THAT SHOULD DETERMINE STATE" + "REMOVE THE 60 DAY WINDOW"; deployed to Vultr /root/ARIA via rsync+patch onto the F-wave drift — server is rsync-deployed since the 11-09 VM migration, its .git is a dangling worktree file, NOT a repo: future deploys = patch/rsync, never git pull)
    - **The defect**: MarketState never defines historical_wr → classify_signal's evidence leg read the getattr default 0.5 forever (main.py:12550 region) — the signal-tier classifier's central input was a constant while 283 real closes sat in the journal unreduced.
    - **intelligence/calibration.py (NEW)**: iter_journal_closes (ALL trade_journal_*.json history — days=0 default per Governor, CALIBRATION_DAYS>0 bounds; outcome∈{win,loss}, phantom/operator read-path filters, (entry_id, closed_at_ms) dedup, one-bad-file skips one file) → compute_calibration (global n/wins/wr/shrunk_wr k=20→0.5; by_personality + by_strategy shrunk toward the global shrunk; coherence_buckets 0-2/2-3/3-4/4-5/5-6/6-8/8-99 with avg_pnl_r; per-strategy median MFE/MAE at n≥5) → write_calibration atomic tmp+replace logs/calibration.json → CalibrationStore (mtime-cached, fail-open last-good→None).
    - **main.py splices (3)**: _calibration_loop supervised (30s boot grace, hourly recompute via asyncio.to_thread) + _calibration_hist_wr closure (fail-open to the legacy default on kill-switch/None/exception) + the classify_signal read site now wraps the getattr in _calibration_hist_wr.
    - **Kill switch**: CALIBRATION_ENABLED=false = pre-module bit-for-bit.
    - **Verified live (boot 16:39 UTC, PID 540291, FLAT book pre-restart — pnl_attribution open_positions 0)**: calibration_written 16:41:39 (n=283, global_wr 0.5724, shrunk_wr 0.5677 — first non-constant hist_wr in system history), register shows CAMPAIGN 237 @ 56.2% / COIL 30 @ 53.3% / FLOW 6/6 shrunk to 0.6674 (shrinkage toward global working), 0 tracebacks ≥90s. Suite: 17/17 new pins green on server venv; sibling suites (skeptic/c_tier/plane_ledger 305) green locally; 2 scoped failures proven baseline-identical pre-existing.
    - **Same-window audit (the Governor's "ARIA WAS DECOUPLED" question)**: funds routing INTACT — ARIA emits aria_capital_block rows to signals/prop_outbox.jsonl (fresh 16:11), all 6 enabled seats pull local transport with PROP_CAPITAL_SURPLUS=1, hyro_core journal shows 512 capital_block / 256 capital_block_routed today. aria_exec rows silent since 2026-11-30 = ARIA's personal book balance-floor-halted (every signal becomes surplus for the seats — the designed decoupled lane, F18 plane_decoupled gives floor-blocked rows full 1.5R TP1 geometry). Two real wounds found: **hyro_core venue auth 401 storm since 2026-12-07** (56,982 non_json_response errors, equity/reconcile blind, heartbeat serving 7-day-stale equity 2422.23 — Hyro account key/IP is Governor-lane; seat still consumes the tap but cannot confirm its book) and **3 MFP seats in LOCKED band** at the breach floor (mfp_10k headroom $9.95, mfp_free $3.97 — arbiter parking by design; LOCKED heartbeat cadence is ~hourly, do NOT mistake for a hang).
    - Designed events (do NOT "fix"): calibration_written hourly with n_records/global_wr/shrunk_wr, calibration_loop_error (fail-open), coherence_calibrated/session_calibrated from the LEGACY memory.calibration_engine (30% param blend — separate register, coexists by design).
  - **2026-12-06** — Hyro 5k Giant seat W1-W4 leverage cage (ad4b8c8 + 0dbf4db, Governor "GO SHIP" + fold-fixes-into-one-deploy approval; Vultr restart 11:50 UTC via /root/restart_seat.sh, DEPLOYED_SHA=0dbf4db)
    - **W1 leverage venue-truth + policy cap**: provision_leverage queries HyroClient.leverage_limits (raw ceilings BTC/ETH/XAU/XAG 150x, most alts 25x) and caps hyro-only at max_leverage_cap (PROP_MAX_LEVERAGE_CAP=10). Verified live: 120 leverage_provisioned at exactly 10x. Order-time _LEVERAGE_CAP=5.0 (hyro_client.py:65) still clamps NEW orders to 5x — majors run 5x until revisited (open item).
    - **W4 venue-contract fixes**: tick-size snap in _translate_leg via _round_price (was rejecting EVERY hyro entry 10001 off-tick) + GET sign-ordering fix (signed sorted qs but sent raw params → 10004; now sends the signed dict).
    - **W2 sweep re-entry (quick-invalidation recycler)**: seeds source="sweep_reentry" rows into the EXISTING rebuild conveyor rather than a bespoke order path — conveyor owns cooloff/arm/TTL/fill-adopt/never-naked. Arm: closed loser, hold ≤1200s, parseable birth geometry. Trigger: mark reclaims entry_ref. Geometry: entry′ = entry_ref − 0.3×w BEHIND the old entry, birth stop kept, risk 0.5×R_parent (idea total ≤1.5R). Conveyor adaptations: bypass fresh-signal/coh arm gate (the reclaim IS the admission), one-shot terminal semantics (stale/TTL/venue-reject → cancelled, never re-cooloff), parent_sid dedupe, live-lineage seed block. Kill PROP_SWEEP_REENTRY_ENABLED=0. First live cycle verified same-day: ARB −2.60 quick invalidation → armed (393.9s hold) → triggered on reclaim → resting limit 0.3w behind entry at $20 risk venue-confirmed.
    - **W3 MAE de-risk**: trough ≤ −0.6 birth-R AND mark recovers to halfway(entry→TP1) → bank 50% of venue qty + stop to fee-positive BE (mult 2.2) on residual. One-shot mae_derisked stamp; dust guards (qty_after>0, residual ≥$12 notional); evaluation-profile only. Kill PROP_MAE_DERISK_ENABLED=0. Splices BEFORE the BE/trail writers in the mark loop so the resized residual is what they guard.
    - **Coherence floor 3.6 on hyro** (Governor directive): needs ALL THREE envs — PROP_CRYPTO_MIN_COH_FIRE + PROP_ARB_CRYPTO_BUY_FLOOR + PROP_ARB_CRYPTO_SELL_FLOOR; the arb floors bind INDEPENDENTLY (setting only the first leaves the seat denying at the old floor).
    - **provision_leverage NameError incident (0dbf4db)**: W1 cap branch used bare `config` vs `self.config` (main.py:4439-4440); the cap path had never executed in tests and killed the seat at boot on first deploy. Regression class pin: tests/prop_harness/test_provision_leverage_cap.py executes the real provision loop on the hyro venue (any boot-called path needs an execution pin, not just helper unit pins).
    - Verified live (PID 299220): single process, 0 tracebacks, leverage cap binding, first BTC giant win +48.22 venue-confirmed same day. Suite: 69F pre-existing baseline byte-identical (52 test_mfp_venue_20261128 + 14 test_fixpack_s5 + 3 test_eval_profile), 30 new pins green (17 sweep + 11 mae_derisk + 2 provision).
    - **Governor manual position**: naked 14.98 ETH long @ 1411.21 5x was on the hyro account at deploy — his trade, HANDS OFF by explicit order; harness entries failed 110007 while it held margin (expected). Flat by 11:47 UTC.
    - Designed events (do NOT "fix"): leverage_provision_failed with "no Hyro market mapping" (hard refuse on unmapped alts), sweep_reentry_* lifecycle events, mae_derisk_banked, loop_error 110007 while manual positions hold margin, venue_trend_would_abort (shadow advisory).
    - **Same-day follow-up (5104976)**: hyro orderLinkId defect — the venue hard-requires orderLinkId on EVERY /v5/order/create (10001); `_translate_leg` sets it from intentId but the two direct-post paths `close_position`/`reduce_position` never did → offense_partial_failed ×4 live at 12:31 (BTC + AVAX), and silently dead: W3 MAE bank, basket harvests, panic closes, flatten-at-birth aborts. Both paths now mint a unique synthetic link (close-/reduce- prefix + uuid16, 36-char cap). Deployed 13:42 UTC (PID 304067, book flat at restart); verified 40 leverage_provisioned at exactly 10x, 0 errors post-boot.
  - **2026-11-14** — Prop harness fix-all (61c69de, Governor "ultrathink and fix all" + min-$400-stock directive; Vultr boot ~15:10 UTC, open-book restart authorized — turbo2's 6 xyz: positions re-adopted cleanly, turbo/demo flat)
    - **429 phantom-latch fix**: place_bracket now catches ProprAPIError (4xx/429) after budget.commit → releases committed risk + journals bracket_place_rejected. The class that burned turbo on 2026-11-11; pin test was failing on clean HEAD (pre-existing gap PR #45 never covered the place path).
    - **R13 zombie-harvest killed**: harvest_runner_bank_floor returns silent on dust-qty positions (round_qty→0) — was 34 futile 429-eligible act calls 10:07–10:16Z against externally-closed brackets.
    - **Surplus routing RESTORED (the "no trades fired" root cause)**: launch env carried PROP_CAPITAL_SURPLUS=0 → 100% of ARIA's balance_floor/margin_preflight capital_block rows parked as capital_block_standby on ALL sleeves since the 10:07Z bounce. turbo + turbo2 prop.env now carry PROP_CAPITAL_SURPLUS=1 (demo stays 0, ATS-59); sleeves relaunched with env -i PROP_STATE_ROOT-only so prop.env is the single source. Verified live: capital_block_routed HBAR/PENGU/TAO/LINK (turbo) + xyz:COPPER (turbo2) within 2 min.
    - **Tradfi $400 min-notional floor** (Governor directive): eval_tradfi_min_notional_usd knob (PROP_EVAL_TRADFI_MIN_NOTIONAL_USD=400 on turbo2) — sub-floor stock sizes bump up, risk recomputed + committed honestly + re-checked vs cap, crypto sleeves never bump. 5 pins in test_tradfi_min_notional_floor.
    - Verified live: single PID per sleeve (env = PROP_STATE_ROOT only), heartbeats ≤26s, 0 loop_error/traceback, 0 post-boot harvest_failed, turbo2 book GOLD/CBRS/XYZ100/MU/DRAM/LITE intact, DEPLOYED_SHA=61c69de on host. Suite 444/444 prop_harness.
    - Designed events (do NOT "fix"): kant_reject crypto_min_coh_fire (coh 7.5 floor binding sub-floor signals), capital_block_standby on demo (ATS-59), tradfi_min_notional_bump on sub-$400 stock entries, kant_reject max_positions reached on turbo2 while book is full.
  - **2026-11-04** — Arcus scalp equity-cohort re-arm (6c003a2, Governor direct deploy order "resttart bot with new fixes / priority is fixes live oon server" — superseded ceo_review staging; boot 17:28 UTC, open-book restart under the directive — SoDEX LINK long 20.3 + SOL long 2.637 re-adopted, startup_sync_complete synced=2; Arcus 4 dust positions META/TSLA/MSFT/COIN carrying native TPSL from the 16:40 dust arm, ORCL's TP fired ~17:2x = native exits working).
    - **Whitelist** (arcus_scalp_whitelist="TSLA-USD,SPCX-USD,COIN-USD,NVDA-USD,AMD-USD", config.py): enforced at ScalpRegistry.can_open chokepoint — first leg, precedes cooloff/budget. Empty string = legacy bit-for-bit. Driver: 3-day fills truth (SPCX +$0.06 only positive; TSLA/COIN least-bad; PUMP/USO worst churners).
    - **Stop floor** (arcus_scalp_stop_floor_pct=0.30, intelligence/arcus_scalper.py stop_floor_verdict): widen-only — a stop tighter than 0.30% of mark is widened to the floor (grid-rounded, never tightens), arcus_scalp_stop_floored logged. 0.0 = legacy. Kills the fee-tick death band.
    - **Riding**: churn guards (3a1aefd) + native TPSL-from-birth (0cbcd6d) — every scalp entry arms positionTpsl quantity-"0" legs (engine resizes to full position at trigger) within seconds of entry_pending.
    - Verified live: single process 67425 (issue #11 kill -9 after shutdown-complete 17:26:02; tmux server orphaned + transient respawn died = the 10-17 class), 0 pane tracebacks ≥90s, USO standdown reason=not_whitelisted ×2, SPCX stop floored 137.85→138.12 then armed, AMD floored 486.54→485.57 + TPSL armed 17:31:06, NVDA TPSL armed 17:31:26, TSLA standdown reason=cooloff (churn guard binding). ARCUS_SCALPER_ENABLED flipped false→true in server .env (standdown was from the 16:17 boot). Suite: 122/122 scalper pins, 183/183 arcus isolation, full-suite = documented baseline.
    - Designed events (do NOT "fix"): arcus_scalp_standdown reason=not_whitelisted on non-cohort symbols, arcus_scalp_stop_floored, arcus_tpsl_armed / arcus_tpsl_exists_kept, arcus_scalp_standdown reason=cooloff (churn guards).
  - **2026-10-20** — SoDEX OB ownership swap LIVE + Arcus store repair (8559a1e, Governor live-by-order "i want the sodex swap done live not only on shadow ... bybit for comparison but sodex fills" + "pull and restart"; boot 23:44 UTC 10-19, open-book restart under the directive — startup_sync_complete synced=5 incl. pre-restart ARB/BCH/CL/SOL/LINK).
    - **The swap (SODEX_OB_SWAP_ENABLED, default true; OFF = legacy bit-for-bit)**: 43 SoDEX-routed crypto symbols' canonical OB stores moved from the Bybit feed to the SoDEX feed — Gate 5 spread/depth, cascade L4 confirm, and sweep/imbalance detectors now read the EXECUTION venue's per-block L4, not Bybit's 100ms signal-plane book (extends the 2026-08-20 Aster idiom 8ed4cde to the main venue). Zero subscription changes: both feeds already subscribed their full symbol lists; the stores are write targets looked up per message (sodex_feed.py:631 silent-drop without an entry). Bybit keeps writing per-symbol SHADOW stores — comparison plane, never read by gates. Candles/trade flow untouched (Bybit stays the signal plane; marks were already SoDEX-native). intelligence/sodex_ob_swap.py (pure brains: swapped_symbols / bybit_ob_view / sodex_ob_view / divergence+spread) + 4 main.py splices.
    - **Comparison measured, not stored**: _ob_swap_diff_loop (300s) logs sodex_bybit_ob_diff (execution spread + signed mid divergence vs Bybit shadow). First batches: majors agree sub-6bps (BCH −0.72, QNT 1.03, XMR 5.32); thin alts diverge hard (FARTCOIN +164bps, SoDEX spread 690bps vs Bybit 0.7; XLM −105/571; TRX +107/299) — the exact cohort where Gate 5 was approving entries against a book ARIA never filled on. 1,248 rows in the first hours.
    - **Arcus store repair (fold)**: arcus_assets (SPY/GLD/USO) are NOT in config.assets → no stores → arcus_mark_store_missing at every boot + ob_symbols=0 (blocked the Governor's funding plan). OB+mark stores now created at boot (no candle buffers — interpreter universe bit-for-bit). Verified: arcus_feed_connected ob_symbols=3 at 23:45:17, mark-missing warning GONE.
    - Verified live: data_architecture execution_ob="sodex_l4_per_block" ob_swapped=43, 0 pane tracebacks ≥90s, single process, treasury_heartbeat flowing (book −7.11% ROE 01:09, 2 managed), 0 ob_swap_diff_loop_error / l4book_parse_error. Suite: 21 new pins + 92 scoped green (full-suite local run hangs at Py_FinalizeEx — documented issue-#11-class artifact).
    - Designed events (do NOT "fix"): sodex_bybit_ob_diff rows every 300s per swapped symbol, data_architecture ob_swapped=43 at every boot, arcus_feed_connected ob_symbols=3.
  - **2026-10-19** — Gate bundle + cold-start evidence repair (66ba68d + 499dc6c, Governor "deploy to server immediately"; boot 23:03 UTC, PID 1818708, open-book restart under the deploy directive — startup_sync_complete synced=5 incl. 4 adopted_stamp_restored (ARB-S/BCH-L/BTC-L/SOL-S, all coherence_source=measured); pre-restart attribution tracked only SOL-S — the rest were untracked exchange-side, adopted at boot per fail-safe doctrine).
    - **BUILD 1 c_tier cold-start (equity)**: no-evidence abstain — real journal closes < VETO_MIN_N for an equity c_tier candidate → pass at 0.5x size haircut, shadow gate c_tier_coldstart; real negative evidence rejects bit-for-bit. **Repair (499dc6c)**: orchestrator review caught the builder keying evidence on skeptic shadow n (counts refusals — starved equities carry thousands → pass never fires); now counts REAL closes (outcome win/loss) from 30d of journal day files, phantom/operator read-path filters, memoized per (symbol, UTC day), fail-closed → legacy. intelligence/c_tier_coldstart.py + splice main.py:~10644.
    - **BUILD 2 crypto same-direction family cap** (intelligence/crypto_family_cap.py): 2nd concurrent same-direction in a family x0.5, 3rd+ rejected signal_rejected_crypto_family_cap (shadow gate crypto_family_cap). Verified LIVE 2 min post-boot: TIA/AVAX/NEAR alt_l1 shorts rejected (2 same-dir already open).
    - **BUILD 3 post-stop flip gate** (intelligence/post_stop_flip.py): stop-class exit whose mark recovers through the stop within 15 min blocks OPPOSITE-direction entries 60 min at all 3 entry paths (fakeout repair). Written from _record_close on software_stop/native_stop.
    - **FOLD A Arcus DMS budget** (execution/arcus_client.py): scheduleCancel daily budget 8/UTC day (venue cap 10), success+rejected both count, latched log once/day — kills the 2-min deadman spam class.
    - **FOLD B adopted-position neural stamp restore** (intelligence/plane_ledger.py adopted_stamp + main.py splice): startup sync re-stamps entry_plane/coherence (measured preferred over asserted) from the execution plane ledger — kills the unknown_adopted attribution void (96% of closes Oct 13-19). Verified LIVE: 4 stamps restored at boot.
    - Kill switches (env, default true; OFF = pre-build bit-for-bit): C_TIER_COLDSTART_PASS_ENABLED, CRYPTO_FAMILY_CAP_ENABLED, POST_STOP_FLIP_GATE_ENABLED, ARCUS_DMS_BUDGET_ENABLED, ADOPTED_STAMP_RESTORE_ENABLED.
    - Riders in 66ba68d: 4 verified earnings seeds (META/TSLA 2026-10-21, MSFT/GOOGL 2026-10-28) in risk_calendar/equity_events.py — META/TSLA in the earnings_watch window NOW.
    - Verified live: 0 pane tracebacks >=90s, single boot, treasury_heartbeat 23:05:12 (book +2.42% ROE), family cap binding. Watch oracles (designed silence until traffic): c_tier_coldstart_passed on equity c_tier candidates (US session), post_stop_flip armed after a recovering stop, arcus_deadman_budget_latched replacing deadman spam. Suite: 21 coldstart + 333 sibling + 43 arcus scoped green.
    - Designed events (do NOT "fix"): signal_rejected_crypto_family_cap, c_tier_coldstart_passed, adopted_stamp_restored at every boot with ledger history, arcus_deadman_budget_latched.
  - **2026-10-18** — Equity OI plane + BitGuard history bootstrap + ETF Tier-1 + Arcus balance fix (a9c4f02 + 5adba54, Governor 2026-10-18 dark-planes BUILD ORDER "build equity_oi_plane.py next"; boot 15:37 UTC, PID 1792226, Governor-approved open-book restart — 3 shorts ETH/LINK/NEAR + SOL dust adopted, startup_sync_complete synced=5). Server rebased onto Cato's 64e57d5 (anticipator clOrdID collision cap — USTECH100 fleet repair) before push; runtime-state stash→pull→pop on signals/aria_outbox.json.
    - **intelligence/equity_oi_plane.py**: SoDEX equity OI plane piggybacking the funding_loop's existing mark-prices poll (zero new API cost — the response already carries openInterest); 96-pt deque per symbol, <6pts or >48h stale abstains, atomic persist logs/equity_oi_history.json, env EQUITY_OI_PLANE_ENABLED. Feeds the two dark OI detectors (equity_outliers/equity_open_lead) via oi_series_fn. Verified live: equity_oi_polled 99 symbols ingested 64s post-boot, freshest_age 0.
    - **BitGuard**: _HISTORY_CAP 10→35 (the etf_flow_ratio percentile needs ≥20 daily points; cap 10 could NEVER self-heal — the Governor's Oct-22 timeline was impossible) + bootstrap_history() one-shot boot probe of {base}/history?days=30 (freshest-wins merge, never fabricates, BITGUARD_ETF_BOOTSTRAP_ENABLED default true). Live probe result: the /history endpoint EXISTS but answers HTTP 401 {"code":"NO_TOKEN"} — needs an auth token we don't have; bootstrap no-ops (debug log), passive accumulation continues. Free alternatives routed to the CEO consult lane per Governor.
    - **ETF Tier-1**: flow_direction_signal positive-flow-only additive bonus (ETF_FLOW_TIER1_BONUS=0.2) in intelligence/etf_flow_ratio.py.
    - **Arcus balance fix (5adba54)**: venue.combined_balance passes the wallet ADDRESS positionally into ArcusClient.get_account_balance(account_index) → int('0x...') ValueError every poll (venue_balance_failed spam, fail-closed into failed-venues). Client now coerces a non-numeric arg to the configured account index. Fresh Arcus credentials (sub-account 0) installed in server .env same window — loaded by this boot.
    - Verified live (boot 15:37:13 UTC): single process, 0 pane tracebacks ≥90s, treasury_heartbeat flowing (book +1.53% ROE, 3 managed crypto_beta), equity_oi_polled firing. Suite: 79/79 scoped (bitguard+arcus co-run event-loop pollution pre-exists on HEAD — isolation artifact, unchanged).
    - Known follow-ups (NOT defects, filed): **arcus_deadman_failed NOW = "schedule cancel trigger limit reached (10 per UTC day)"** — the old "Invalid API key" class is gone (fresh keys work), but the DMS arm loop exceeds Arcus's 10/day scheduleCancel budget on the SPY/GLD/USO legs; supervised warning, zero tracebacks. ETF bootstrap silent (401 expected — designed no-op). equity_detector bonuses still abstain-only on OI legs until the plane accrues ≥6 points (~30 min of polls).
    - Designed events (do NOT "fix"): equity_oi_polled at each funding-loop poll, bitguard_history_probe_* debug lines (401 no-op), arcus_deadman_failed trigger-limit warnings while the DMS budget is exhausted.
  - **2026-10-17** — Stock execution architecture LIVE (4344f25 + 8bc57c2, Governor order "build live and own shadow if wrong we tweak execution live from today" — shadow-first OVERRIDDEN for this build; boot 18:24 UTC, PID 1769716, FLAT book pre-restart — SoDEX REST positions open:0, no .env knob overrides).
    - Five zero-I/O detector brains (intelligence/equity_outliers.py, earnings_watch.py, equity_open_lead.py, etf_flow_ratio.py, mag7_pairs.py) spliced into the on_signal_ready score finalization (main.py:12015). Additive-ONLY, direction-agreement gated, fail-closed 0.0, raw score in the equity_detector_scored payload, adjusted coherence propagates to Gate 5.
    - Knobs (default ON, tweak = env change): EQUITY_OUTLIER_OI/ROT/FUND/EARN_BONUS=0.3, EQUITY_EARNINGS_BONUS=0.3, EQUITY_OPEN_LEAD_BONUS=0.4, ETF_FLOW_BONUS=0.4, MAG7_PAIR_BONUS=0.3, EQUITY_DETECTOR_BONUS_CAP=1.0 + 5 per-brain kill switches (off = legacy bit-for-bit).
    - Abstain-only planes: Bybit OI is crypto-only (both OI detectors dark until an equity OI plane lands); ETF percentile dark until 20-point history (BitGuard serves 10). Live planes: equity funding (SoDEX REST), USTECH100/BTC 1m, MAG7 15m, earnings calendar, residual ring (10-min warmup).
    - Verified live: single process, 0 tracebacks, equity_detector_scored firing on the equity cohort (AMD/SPCX 18:28Z, bonus 0.0 = correct abstains), tradfi shadow band [1.5, 2.05) scoring the just-excluded cohort ×7 in the first 5 min, 0 fee standdowns. 161 brain/splice/floor tests green.
    - Deploy note: kill -9 orphaned the tmux server again (issue-#11 class); a transient respawn PID appeared and died within seconds pre-restart — cause unknown, watch for a server-side supervisor; current boot is a fresh manual tmux session.
  - **2026-10-17** — Four-commit bundle (ecb361d, Governor order "restart boot so previous fixes land pull to server"; boot 17:14 UTC, PID 1768504, FLAT book pre-restart — SoDEX REST positions open:0). Server pulled 85f2df2→ecb361d; no .env overrides for any new knob (issue-#17 check clean).
    - **1a8824e** TheBitGuard ETF plane — SoSoValue replacement, freshest-wins fallback (data/bitguard_etf_feed.py).
    - **3ba771a** Fee cage DEAD (Governor RC1 ruling) + scalp budget 80 + scalp band 18-90.
    - **0f5190c** Equity coherence admission-matched: stocks floor 2.05 (was 1.5) at both the Kant cap and SYMBOL_MIN_COHERENCE; stocks median 2.28/max 3.96 vs crypto median 4.05 — 3.0 admitted 66.3% crypto vs 6.2% equity. TRADFI shadow default 2.5→1.5 reopens the [1.5, 2.05) counterfactual band; commodity keeps 3.0.
    - **ecb361d** Stock-line dead-market ATR gate reads underlying vol: `_stock_perp_reference_atr` (Yahoo % vol → entry plane, category floor fallback) repairs flat off-hours perp bars before the reject; loosen-only, env ATR_REFERENCE_FALLBACK_ENABLED (default true).
    - Verified live ≥90s: single python process, 0 tracebacks, treasury_heartbeat + bitguard_flow_poll firing, 0 fast_cycle_entry_standdown post-boot (fee cage confirmed dead), coherence_tier_reject ×8 on the new floors. tmux server died with the kill-9 (issue-#11 escalation after pane Ctrl+C + direct SIGINT both ignored) — fresh session recreated, same start pattern.
  - **2026-10-17** — Meta-cognition fearful mode ELIMINATED (85f2df2, Governor order "eliminate the fearful mode bot is not trading"; boot 14:42 UTC, PID 1761900, FLAT book pre-restart — pnl_attribution open_positions 0)
    - The 30-min pulse wrote meta_size_mult 0.5 on last-50 WR < 0.35; the WR window is polluted by scalper $8 churn closes, so the reflex halved the whole book on contaminated evidence. New knob `meta_fearful_mode_enabled` (config.py:1610, default False) gates the fearful branch — overconfident/distracted modes unchanged, True = legacy bit-for-bit. Rebased onto Cato's server commits 57ba1a9 (R4 identity guards) + b83c463 (scalp budget 18) before push.
    - Verified live: single python process, 0 pane tracebacks ≥90s, knob confirmed in deployed config. The stale fearful meta_size_mult 0.5 (last pulse 14:29:38Z pre-restart) lapses at TTL 14:59:38Z — fearful can never re-arm post-restart.
    - Suite: 4 new pins (test_meta_fearful_kill: knob default-off, branch gated, actuation untouched, other modes ungated) + 12 R1-R3 pins green.
    - Designed events (do NOT "fix"): meta_cognition_pulse mode=focused/overconfident/distracted at WR < 0.35 — fearful is dead by Governor order.
  - **2026-10-16** — Exit-coherence schema R1-R3 + treasury TP-cancel gate + Arcus enable (c76a00d, CEO exit_coherence_schema.md §2 mandate + Governor-approved fixes (a)/(b) + "ensure arcus enabled is true" + "deploy comit push"; boot 21:33 UTC, PID 1746410, open-book restart under the deploy directive — 5 positions adopted incl. the Cato c130 P0 orphan class UNI/AAVE/XAUT; CEO tool-only commit 35140c4 guardian_replay rode the pull)
    - **R1**: the 3 provisional-merge arms (cascade momentum :7177, cascade aftermath :8177, bracket merge :13895) now call `_mfe_on_open` — the merge arm is the NORMAL fill path; its absence left 73.4% of closes untracked. Duplicate-registration race is a safe no-op (mfe_guardian.on_open returns False on dup position_id).
    - **R2**: `_mfe_on_open` reads the real field `trade_type` (execution/schemas.py:47 — `trade_class` never existed, 100% "unknown", 2 of 3 rung tables unreachable), maps cascade_aftermath→scalp, takes day_type from the live classifier (is_ready guard, unknown on exception).
    - **R3**: `_mfe_tracker.on_mark` hoisted ABOVE the roe_ratchet loop's ownership skip-stack (router/pyramid/basket/hugo) — treasury/pyramid/router-exempt positions now accrue MFE (13/17 peaks were exactly 0.0). Mark validation (store/mark>0/quarantine) still precedes on_mark; skips below gate COMPOSITION only; proven pure bookkeeping: floor_for's only consumer (main.py:17861) sits below the skips and update_floor abstains on treasury_managed/roe_ratchet_active tracks.
    - **Fix (b)**: `treasury_native_tp_cancel_enabled` (default False) gates the at-birth native-TP cancel — managed members keep their native ladder (the realistic bank; TP1 touch 27.7%, median MFE 0.00%; UNI cancel-at-birth → breakeven scratch). Registry semantics preserved for handback + age-expiry.
    - **Arcus**: `arcus_enabled: bool = True` + `arcus_feed_enabled: bool = True`; keys installed in server .env (Ed25519 keypair verified — signing key derives pubkey == API key). Verified live: arcus_venue_registered 3/0 keys_ready=true, arcus_symbol_specs_synced 3, venue_symbols_assigned, arcus_feed_connected. Account UNFUNDED ("this account has no activity yet" — funding is Governor-lane): all failures are supervised loop warnings (arcus_scalp_loop_error + arcus_scalp_standdown reason=bad_equity_or_risk), zero tracebacks, and the balance leg lands in venue.py's failed-venues set (phantom-DD guard, contributes 0.0).
    - **Verified live (boot 21:33:54 UTC)**: single process (pgrep after issue #11 kill -9 of 1717438), 0 pane tracebacks in ≥90s window, startup_sync_complete synced=5 (SUI/AAVE/XAUT/ETH/UNI with protective stops), treasury_heartbeat post-boot 21:35:21 + 21:36:21 (gather-loop proof), **mfe_roundtrip firing with trade_class="momentum_cont"** (real field, R2 working — was "unknown" pre-fix), **mfe_floor_raised on adopted names SUI (rung 1.5) + UNI (rung 0.75)** (R3 working — these classes never accrued MFE before). Suite: 236 scoped tests + 12 new wiring pins (test_exit_coherence_r1_r3) — R1 arm counts, R2 label contract, R3 source-order, fix (b) gate, Arcus defaults.
    - Live oracles (review 2026-10-19, n ≥ 50 closes): mfe_roundtrip/position_closed ≥ 0.90; unknown share < 0.20; mfe==0.0 share < 0.40.
    - Known follow-ups (NOT defects, filed): venue_balance_failed arcus leg int() parse of the address every poll cycle (fail-closed into failed-venues, noisy), arcus_deadman_failed "Invalid API key" on /v1/scheduleCancel ×6 (DMS auth differs; supervised warning), arcus_mark_store_missing SPY/GLD/USO + feed ob_symbols=0 (routed symbols have no mark writer yet — scalper stands down anyway while unfunded), mfe_roundtrip day_type="unknown" on boot-adopted tracks (adoption path; fresh entries read the live classifier).
    - Designed events (do NOT "fix"): arcus_scalp_standdown reason=bad_equity_or_risk while the account is unfunded, arcus_deadman_failed warnings, venue_balance_failed venue=arcus, mfe_floor_raised on treasury/pyramid/adopted positions (R3 by design).
  - **2026-10-02** — Fee-governor window + perp-balance sizing + $250-block purge + DD reset (54278d3 + 1c70bd1 + 53af7bd, Governor directives "aria has been down becuase of capital constraint... no capital haercodedd blocks" + "ensure no 250 blocks anywher" + "the machine should not trade using whole balance but perp balance" + "reset our drawdoowns... new per venue peaks"; boot 00:57 UTC, PID 1416889, open-book restart Governor-approved)
    - **Root cause of the dead 10-01 trading day**: the fee governor's LIFETIME
      ratchet (net cost = (cum_fees − cum_pnl)/cum_volume) restored the dead
      conveyor fleet's record at every boot → $89/100k vs budget → 11,603
      fee_budget_breach standdowns / 13 approvals / 1 bracket on 10-01 while
      the brain computed 16,778 signal_ready + 5,838 shadow records.
    - **54278d3**: rolling 7d window (fast_cycle_fee_governor_window_s=604800)
      + epoch anchor (fast_cycle_fee_epoch_ts=2026-10-02T00:00Z — the dead
      fleet's record never enters the evidence base) + kill switch
      (window_s ≤ 0 = legacy bit-for-bit). pool_window_sums in volume_engine.
    - **1c70bd1**: parse_perp_usdc_balance — SoDEX sizes off USD-class coins
      ONLY (staked sSOSO is NOT MAM; QQQ/XAUT collateral legs excluded);
      None = fetch failure (legacy av fallback), honest 0.0 = fail-closed.
      campaign_min_notional_usd 250→100 + stale getattr defaults re-encoded
      (the watchdog's campaign_balance_precondition_failed ×2 at ~$247 book).
    - **53af7bd**: counters restore ungated from `_ant_boot_syms` — the 00:44
      boot (flat fleet) never seeded (verified live), silently reverting to
      the legacy lifetime ratchet. Flat-fleet boots now seed too.
    - **DD reset (his "new per venue peaks")**: combined anchors → 200.49
      (perp-only read: USDC ~132.6 + Aster ~68); aster sleeve peak re-seeded
      at boot (aster_session_start_equity 72.9); recovery deactivated,
      dd_mult 1.0 on every sizing chain post-reset. OPS SEAM: the flag
      touched pre-restart was consumed by the OLD process with the LEGACY
      whole-account read (peak 212.23) → phantom 5.7% DD / 0.8 mult until
      the flag was re-touched post-boot. When balance-read semantics change
      across a restart, touch reset flags AFTER the new boot.
    - **Verified live**: seed event carrying window_s=604800 + zeroed window
      sums (epoch floor working), budget_ok:true; zero fee_budget_breach
      post-boot; fast_cycle_entry_approved XAUT/BTC within 4 min; Governor's
      exchange paste confirms the fleet resting (BTC/SOL/XAUT/TRX limits);
      single process, 0 tracebacks/loop_errors; operator BTC long on Aster
      firewall-classified UNMANAGED. Watchdog 28288d0
      (calendar-block-log-collision-1001, the c182 P0) rode the pull.
    - Designed events (do NOT "fix"): fast_cycle_counters_restored with
      window_* fields at every boot, fast_cycle_entry_standdown
      reason=bad_geometry (placement geometry standdowns),
      signal_rejected_notional_floor (W1 floor working).
  - **2026-09-28** — Geometry bundle: axiom shadow gate + Router R1 + margin ladder/dust floor + leverage corrections (9d1ea4c, Governor directives "120 20x is the btc trades... eth has 40x available on sodex" → "cap to 80 so more margin is free" → "ensure usd500 and usd 100 are also used for volume" + "2usd 15x is dust"; boot 13:52:15 UTC, PID 1326718, open-book restart covered by Governor directive — synced=3 after 5 positions closed exchange-side in the dying window)
    - **Axiom gate → SHADOW** (axiom_gate_enabled=False, his Router-paste directive):
      gate-off computes the full would-be verdict (would_action/would_sized/
      would-be Kelly-tier geometry + reject reason) and logs it to
      logs/axiom_gate.jsonl for the 72h census; the candidate is NEVER
      mutated. Wrapper/verdict split: _axiom_gate_decision wraps
      _axiom_gate_verdict(sizing_mutate=not shadow); caller untouched.
    - **Router R1** (agent-built, audited): intelligence/router.py — one
      symbol = one class (VOLUME_MAKER/STRUCTURAL_HOLD/STRUCTURAL_SHORT),
      sticky TTL registry (param_store router:class:{symbol}, 14400s);
      graduation_boost/roe_ratchet/conviction_decay unsubscribe for classed
      symbols; boot assignment + 300s refresh loop.
    - **Margin ladder** anticipator_margin_usd_by_symbol: BTC:80 (his second
      thought — frees $40), ETH:55, SOL:35, XRP:20, TRX:20 (inert — not in
      LEVERAGE_CAPS), US500:20, USTECH100:25. Σ=235 ≤ 250 budget — all six
      active slots rest simultaneously. Equity perps join the volume campaign.
    - **Dust floor** anticipator_min_margin_usd=10.0: sub-floor strength-
      scaled fleet specs die unplaced ("2usd 15x is dust").
    - **Leverage corrections**: flat fast_cycle_max_leverage 15→20 +
      per-symbol override fast_cycle_max_leverage_by_symbol="ETH-USD:40"
      (new SoDEX tier, docs changed) via max_leverage_for; LEVERAGE_CAPS
      ETH 25→40. Placement band anticipator_min_distance_pct 0.8→0.5.
    - **Verified live**: startup_sync_complete 13:52:15 synced=3, single
      process, 0 tracebacks, fast_cycle_entry_approved SOL $55×20=$1,100
      (new geometry), Governor's exchange UI paste confirms fleet resting
      (LINK + 3× XAUT limits 16:00-16:01 Berlin). Suite 378/378 scoped.
    - **DD reset (his "check and ensure my trades did not trigger a
      drawdown")**: ARIA journaled −$10.21 today with +$3 open uPnL; the
      −$117.7 day drop (day_start 698.54 → 581.05) decomposes as ~−$10 ARIA
      + −$4 net external flows + ~−$104 exchange activity ARIA never
      journaled = his manual trading. DD tracker had latched 18.3%/0.75;
      reset_drawdown.flag consumed 14:10:16 UTC (peak 582.13, mult 1.0,
      no restart — the 09-26 operator-reset precedent).
    - Deploy ops note: ssh exit-255 flakiness (IAP) + a structlog crash
      (system python3 — the bot needs .venv/bin/python); the pidfile guard
      refused my first start because the ORIGINAL 09:45 pts/0 process
      (1321814) was still alive under the watchdog's replacement PIDs —
      verify the REAL bot PID with pgrep -f 'main[.]py' before restarting.
    - Designed events (do NOT "fix"): fast_cycle_entry_standdown reasons
      margin_budget/fee_budget_breach (governors binding), axiom shadow
      rows with shadow:true + would_action in logs/axiom_gate.jsonl,
      router_class_assigned / router_refresh_*, anticipator dust-floor
      spec skips (no event — the spec simply never appears).
  - **2026-09-28** — Conveyor kill + late-fill orphan repair + foreign-session build stack (3a351ca + d20ddae + bef5a58, Governor directives "ship l3... ship l2 and l1 with agents" + "commit everything several fixes are not live on aria ensure. nothing is left uncommitted"; boot 09:45:20 UTC, PID 1321814 — watchdog/open-session restart after orchestrator kill -9 of the a74f9d9 process per issue #11; open-book restart: 8 positions adopted, Governor directive covered it)
    - **L3 — in-place upgrade conveyor KILLED (3a351ca)**: the 0.15-strength-delta
      same-bucket refresh evicted resting incumbents every ~6min for ≤+$14 margin
      value (measured 2,076 placed / 2,032 evicted / 3 filled = 0.14% fill rate in
      19h). New knob anticipator_inplace_upgrade_enabled (default False) gates the
      refresh branch in plan_fleet — True = legacy conveyor bit-for-bit. Same-bucket
      candidates are now always "covered"; the incumbent rests its full TTL.
      tests/test_anticipator_resilience.py TestRefresh re-encoded (123/123 scoped
      green). Skill: .claude/skills/late-fill-orphan-class.md.
    - **L1+L2 — late-fill orphan provenance repair (bef5a58, +435 main.py)**:
      the eviction conveyor's confirmed cancel could race a fill → fleet row +
      OrderSpec geometry destroyed, intent stamped "rejected", reconciliation
      adopted SIZE ONLY — naked, ownerless, firewall-misclassified (live victim:
      ARB long −31% ROE 2026-09-28). L1: provenance registry (_latefill_evictions,
      900s TTL) + memoized journal-scan fallback re-arms ownership (pool fast_cycle,
      CAMPAIGN personality, provenance=anticipator_late_fill) + intent BEFORE the
      operator firewall reads (ordering load-bearing); skips the $100 adoption dust
      floor for proven late fills. L2: stop-less adopted positions get synthesized
      stop geometry (max(2%, 1.0×ATR15/mark, venue min) from fill mark) so the
      fork/budget RED pain-harvest can arm. Fail-closed: repair never blocks
      adoption. Knobs (both default True): latefill_provenance_repair_enabled,
      latefill_stop_synth_enabled, latefill_eviction_ttl_s=900.
      tests/test_latefill_orphan_repair.py 25 pins; 48/48 with resilience file.
    - **Foreign-session build stack committed wholesale (d20ddae, 58 files
      +12,808)**: intelligence/{axiom_stack, signal_synthesizer, pead_brain,
      vwap_reversion, maker_tp_shadow, whale_proxy, funding_premium, spread_oracle,
      cross_asset_lag, metals_anchor, overnight_shadow, pipeline_allocator,
      rebalance_frontrun, equity_flow_signals, market_families, bybit_lens}.py +
      data/{oi_history_feed, session_vwap, whale_ratio_feed}.py +
      risk_calendar/equity_events.py + execution/kant_gate.py stocks-floor splice +
      25 test files + MSTR-USD registration (10 maps) + aster_assets 44→21 +
      stocks_coherence_min=1.5. Wiring/verification of the individual modules is
      the synthesis-memo queue (task #3) — committed per the Governor's
      nothing-uncommitted directive, NOT individually live-verified.
    - **Verified live (boot 09:45:20 UTC, ~10 min window)**: single process,
      0 tracebacks/loop_errors, startup_sync_complete synced=8 (DRAM/LINK/ETH/
      USTECH100/TRX engine + US500 operator observatory "never managed" — correct),
      treasury_heartbeat 09:49:56 (book +1.47% ROE, 6 managed), pnl_attribution
      09:50:28, aster_venue_registered 21/0 (migration LIVE), **L2 firing from
      birth** (latefill_stop_synthesized ×5 — stop-less adoptions armed),
      **conveyor dead** (2 legal capacity evictions of >300s-old pre-boot orders
      in 10min vs ~18/10min baseline; anticipator_coverage covered=1 evicted=0 on
      SOL/XRP), margin_budget standdown binding as designed (fleet 165 + book 55
      + margin 55 > 250). L1 silent = designed (needs a real late fill).
    - Designed events (do NOT "fix"): latefill_orphan_repaired /
      latefill_stop_placed / latefill_stop_failed / latefill_stop_exception /
      latefill_stop_synthesized (startup_sync source = boot adoptions) /
      latefill_repair_failed, anticipator_place_standdown reason=margin_budget.
  - **2026-09-27** — Campaign margin $250 ceiling + 15x leverage cap + 2.5% placement band (a74f9d9, Governor directives "redduce margin to 250 usd this is my sodex balance USDC 313.69" + "also reduce leverage to 15x max" + "new orders are opened when price iss still far away from filling"; boot 11:40 UTC, PID 1292857)
    - **The wound (Cato c165)**: 7,343 insufficient-margin venue rejects/5.7h —
      the av preflight reads a 5s-stale balance cache and the engine pool only
      debits FILLS, so the resting fleet's ocm ($257.35) was invisible to both
      while 6×$55=$330 exceeded av $298.97.
    - **Leg 1 — pool cap**: fast_cycle_pool_usd 350→250 (filled book binds at
      250/55 = 4 concurrent).
    - **Leg 2 — deterministic margin ceiling (NEW knob
      anticipator_margin_budget_usd=250.0)**: resting-fleet margin (Σ
      _ant_fleet rows state=="resting") + engine debited + candidate margin +
      $5 buffer ≤ $250, enforced at BOTH placement preflights (ant- break,
      xpr- keep-for-next-tick), no venue read. 0.0 = legacy av-only preflight.
      Standdown event anticipator_place_standdown reason="margin_budget"
      (fleet_margin/book_margin/budget/margin fields).
    - **Leg 3 — 15x flat cap**: fast_cycle_max_leverage=15 via new
      max_leverage param on leverage_for_cage (0 = legacy 15/20/28/38 ladder
      bit-for-bit); entry_verdict is the single chokepoint (ant- + xpr- both
      flow through it).
    - **Leg 4 — distance band**: anticipator_max_distance_pct 6.0→2.5 (min
      stays 0.8 = standard path's turf) — 6% levels locked $55 margin up to
      45min stale TTL with zero intraday fill probability.
    - **Foreign-session collision**: the parallel symbol-evidence-gate session
      scp'd a stale-base config.py (f641545) that DROPPED the 0766664
      resilience knob block; resolved via rebase taking my side (whole block
      + new knob restored). main.py resilience code was never touched.
    - **Verified live (boot 11:40 UTC, ~9 min telemetry)**: single process,
      0 tracebacks, loop flowing; **0 post-boot venue rejects** (insufficient
      margin / place_rejected / leverage_set_failed / evict_cancel_failed all
      zero since 11:40 — was 7.3k/5.7h); **margin_budget standdown binding
      exactly as designed** (fleet 220 + margin 55 + buffer 5 = 280 > 250 →
      SOL/BTC/XAUT stood down 11:44-11:48); only post-boot approval lev=15
      (cap holds; 20/25/28 approvals in the log window all predate the boot);
      fleet coverage planning flowing (BTC covered 1/planned 3). Fills still
      pending at report time — fleet resting near the $250 ceiling by design.
    - Suite: 206/206 campaign pins green incl. new test_max_leverage_ceiling +
      test_margin_budget_standdowns + re-encoded pool pins (250.0).
    - Designed events (do NOT "fix"): anticipator_place_standdown with
      reason="margin_budget" (the ceiling working — placements resume when
      the fleet shrinks), fast_cycle_entry_approved leverage ≤15.
  - **2026-09-27** — Aster sizing decouple: WR-recovery exemption + sleeve-local dd_mult (211ecd7, Governor directive "aster did not loose, losses where majorly on sodex. aster trades shouldd not be undersized" + ruling "ultrathink and build with agents... ship 1+2, ship"; boot 2026-09-26 22:44 UTC)
    - **The verified claim**: 7d per-venue PnL attribution (symbol ∈ aster_assets
      classification, (entry_id, closed_at_ms) dedup, operator-epoch filter):
      Aster net −$0.84 (n=393, breakeven) vs SoDEX −$114.51 (n=250) — ~95% of
      losses SoDEX. The two LOSS-ATTRIBUTED crushers were taxing the venue that
      isn't bleeding: global WR-recovery (0.5× cap + coherence floor) and
      combined-book dd_mult (0.6× latched from SoDEX losses). Principled
      constant-risk crushers (risk_parity 0.25 floor, vol-stop ×0.75,
      kelly_correlation 0.2 floor) identified and deliberately LEFT INTACT —
      removing them raises per-trade $ risk, not just size.
    - **Mechanism 1 (WR-recovery exemption)**: `aster_recovery_exempt` gains a
      4th arm — reason=win_rate now skips aster-routed candidates when
      aster_wr_recovery_exempt_enabled (default True). Supersedes the
      2026-08-27 "WR stays global" clause; wr_enabled=False = 08-27 bit-for-bit.
      Unknown/empty reasons still fail closed. Single-chokepoint design:
      `_recovery_params_for` feeds all 7 consumption sites (size cap, coherence
      floor, TP factor, Hugo, trend-day Kant relief, aster_swing tagging,
      emerging-trend) — the exemption flows uniformly, incl. honest second-order
      release of Hugo/emerging/aster_swing on Aster during WR-recovery (30%
      sleeve halt + base_rate_veto still bind).
    - **Mechanism 2 (dd_mult venue decouple)**: aster-routed candidates read
      SLEEVE-LOCAL DD via `tier_multiplier_for_dd` (pure read of the
      DrawdownGuard ladder, no latch/restore dynamics — sleeve recovers
      instantly, the directive's intended direction) computed from
      aster_client._equity_cache with a session peak ratchet. Dark sleeve data
      (no client/zero equity/stale >aster_dd_decouple_max_age_s 180s) fails
      closed to the combined multiplier. Kill switch aster_dd_decouple_enabled.
      SoDEX candidates byte-for-bit unchanged (dd_sleeve None on every chain).
    - **Fresh-eyes finding A (fixed pre-ship)**: `_equity_cache` was written
      ONLY on bracket paths — the decouple would have gone dark ~3 min after
      the last aster trade. The 5s balance-monitor loop now warms the cache
      from the already-fetched `_vb.get("aster")` (zero extra API cost) and
      seeds `_session_start_equity` (the 30% halt anchor). Finding B (accepted,
      session-scoped, safe-side): the session-peak ratchet never adjusts for
      operator withdrawals → phantom sleeve DD possible (undersizing direction,
      same property as the existing 30% halt).
    - **Shadow from birth**: aster_recovery_exempted enriched with
      size_cap/coherence_min; sizing_chain gains dd_mult_combined +
      dd_mult_sleeve (combined IS the counterfactual on every aster chain);
      aster_dd_decoupled when |diff| > 0.01. Kill switches (config, default
      on): aster_wr_recovery_exempt_enabled, aster_dd_decouple_enabled,
      aster_dd_decouple_max_age_s=180.
    - **Verified live (boot 22:44 UTC, PID 1262543, Governor ship order covered
      the 1-position open-book restart — LIT-USD short re-adopted,
      startup_sync_complete synced=1)**: single process, 0 tracebacks/
      loop_errors, performance_restored operator_skipped=41 (filter holds),
      **aster_session_start_equity 342.19 fired** (finding-A splice live),
      sizing_chain carrying dd_mult_combined/dd_mult_sleeve (None on SoDEX
      candidates — correct). aster_recovery_exempted reason=win_rate +
      aster_dd_decoupled not yet fired = DESIGNED SILENCE (no aster-routed
      candidate post-boot; WR-recovery armed streak −2, fires organically).
      Suite: 28F/5516P baseline-identical dirty-tree classes + 27 new pins
      (test_aster_sizing_decouple) + re-encoded win_rate pin with justification.
      Surgical staging: 5 main.py hunks + 1 config hunk via git apply --cached,
      staged diff scanned 0 foreign markers (axiom/whale_proxy/pead/vwap class);
      server .env grep clean (no stale knob overrides, issue-#17 class).
    - Designed events (do NOT "fix"): aster_recovery_exempted with
      reason=win_rate, aster_dd_decoupled, sizing_chain dd_mult_sleeve
      non-None on aster candidates, aster_session_start_equity at every boot.
  - **2026-09-26** — Post-anchor TP invariant gate at the 3 bracket sites (5700949, Governor directive "FIX" after "THE TRADE CLOSED ALMOST IMMEDIATELY CHECK WHY" + exchange-tape paste "why are trades getting stopped out almost immediately"; boot 20:48 UTC)
    - **The defect (ordering hole)**: `_clamp_tp_to_sodex_range` guards
      "never clamp a TP past entry" against the CLAMP-TIME entry
      (main.py:26682, the 2026-07-26 fix), but all 3 bracket sites re-anchor
      the final entry AFTER the clamp (`_anchor_aster_entry_price` +
      `_vol_stop_splice`) — the entry drifts past a clamped TP1 in the gap.
      A TP1 below the final entry on a long is a marketable adverse limit
      sell at birth. Venue can't catch it: bracket TP1 legs are plain LIMIT
      orders (no trigger validation); only native TAKE_PROFIT_MARKET gets
      trigger-vs-mark checks exchange-side.
    - **Live evidence (4 instances, all Aster)**: FARTCOIN-USD 15:35 UTC
      (TP1 clamped 0.1989 = 24h high × 0.995, guard passed at pre-anchor
      entry <0.1989, final entry anchored 0.199 at placement 6.2s later →
      instant adverse half-fill, breakeven stop, noise stop-out, net −$0.13,
      hold 91s); VIRTUAL 21:23 (23s), LTC 00:13 (maker TP1 fill 16s UNDER
      the 71.90 buy at 71.84, rest stopped 71.80), VIRTUAL 00:15 (26s).
      Fingerprint: first sell within ~30s of the buy, below it, exactly half
      the quantity. KAITO 22:37 the healthy contrast (TP1 above fill, +$0.48).
    - **Fix**: `_final_tp_invariant_verdict` (pure geometry, never mutates,
      fail-OPEN on missing/degenerate) spliced post-anchor pre-venue-equity
      at all 3 sites — long requires tp1 > final entry, short mirrored.
      Violation → signal_rejected_tp_below_entry + shadow gate tp_invariant
      (counterfactual from birth) + _journal_rejected/_plane_emit; never
      places a self-fulfilling-loss bracket. Kill switch
      tp_invariant_gate_enabled (False = legacy proceed, would-blocks still
      shadow-scored). 16 pins (test_final_tp_invariant).
    - **Ops incidents in the deploy window**: (1) pane Ctrl+C does NOT kill
      the bot — issue #11 shutdown hang left the 15:24 boot (PID 1253998)
      ALIVE and trading pre-fix code through the Governor's 3 manual restart
      attempts (the "Another instance (PID )" block was the pidfile guard
      CORRECTLY refusing a duplicate; old bot kill -9'd at 20:52, 4-min
      double-run verified clean: zero bracket_placed in the overlap);
      (2) SOL-USD fresh-era long closed 20:46:05 by software_stop −$0.008
      pre-restart → FLAT book at boot (rule #9: journaled intent verified,
      close journaled order 25492912645).
    - **Verified live (boot 20:48 UTC, PID 1259603)**: single process,
      0 tracebacks/loop_errors post-boot, agent_winrates_loaded SCOUT
      275/479 (operator purge holds), performance_restored
      operator_skipped=41, pnl_attribution open_positions 0, 0 TP-gate
      events (correct — no defect geometry presented). Suite: 28F/5433P in
      the dirty tree = clean-HEAD baseline 17F + 11 foreign-tree artifacts
      (tradfi_shadow_floor ×5 from the uncommitted equity-stack edits,
      phantom-sentinel ×6 full-suite isolation class) — committed-state
      worktree check 70/70 green on the touched files. Surgical staging:
      hunk-level patch (main.py +102 / config.py +10 / test +99), staged
      diff scanned 0 foreign markers (axiom/whale_proxy/pead/vwap class).
    - **Recovery state note**: DD-recovery stays cleared (reset holds —
      last recovery_mode_applied 09:18 pre-reset, deactivated 14:56:46),
      but performance_restored shows recovery_mode:true at this boot —
      WR-triggered recovery re-armed organically on the evening's ~25 fresh
      post-reset trades (global_streak −1), several of which were the
      now-fixed defect class. Governor decision pending: whether to scope a
      second mini-reset to the defect cohort or let wins clear it.
    - Designed events (do NOT "fix"): signal_rejected_tp_below_entry,
      tp_invariant_would_block (kill-switch shadow mode), shadow records
      gate=tp_invariant.
  - **2026-09-26** — Operator-session reset: journal read-path filter + full DD/anchor/param repair (fbf6299 + 06c9ba1, Governor directives "reset every draw down from my operator trades today so aria can start fresh for the week... every part bad trades touch should be cleaned" + "also all peak reset to current balance"; boot 15:24 UTC)
    - **The pollutant**: the 2026-09-26 manual session left 41 adopted-position
      synthetic orphan closes (orphan_close:true, 9W/32L, net −$55.25, ALL in
      the SCOUT bucket) in the day-file — DD 22.3% had latched the 0.05
      survival sizing tier + recovery + loss_cut_cooloff ×4 + meta_size_mult 0.5.
    - **`is_operator_record` + JOURNAL_OPERATOR_FILTER_ENABLED** (default on):
      orphan_close:true AND closed_at ≥ 2026-09-26T00:00:00Z epoch. The epoch
      is load-bearing — an unscoped predicate swept 199 lifetime orphans, but
      158 pre-date the session and are adopted ARIA positions whose entries
      aged out (engine record, unsplittable provenance) — they STAY. Bound at
      get_closed() and restore_from_journal (performance_restored gains
      operator_skipped; verified =41 at boot). Journals never mutated (#14).
    - **Server repair sequence**: backups → reset_drawdown.flag consumed
      14:56:46Z (peak/low/week_start/day_start → 540.84 live combined equity,
      size_multiplier 1.0, drawdown_guard_peak_reset + recovery_mode_deactivated)
      → agent_winrates.json rebuilt by cohort subtraction + journal-tail streak
      (SCOUT 283W/510L −$257.75 → 274W/478L −$202.50, streak −1; backup
      .bak-operator-purge-20260926) → param_store cleared of the 5
      operator-armed keys (loss_cut_cooloff ETH/BTC/SOL/XAUT + meta_size_mult;
      market-state keys untouched) → restart (book flat per pnl_attribution
      open_positions 0; issue #11 kill -9 after shutdown-complete).
    - **Verified live (boot 15:24 UTC, PID 1253998)**: 0 tracebacks/loop_errors,
      zero recovery events post-boot, sizing_chain dd_mult_effective 1.0
      (AMD $195 notional), first fresh-era trade 11 min after boot:
      FARTCOIN-USD long approved all_gates_passed coh 5.175 → bracket_placed
      $104.66 (the $100 W1 floor holds the size honest). 13 pins
      (test_operator_journal_filter).
    - Designed events (do NOT "fix"): performance_restored operator_skipped ≥ 0,
      drawdown_manager_force_reset / drawdown_guard_peak_reset /
      recovery_mode_deactivated after a flag reset.
  - **2026-09-26** — Floor 250→100 + post-crush final-notional gate + operator crypto-long firewall (4b483ad, Governor directives "reduce trade size to 100 usd so more trades can fire" + "my crypto longs should not be managed by aria"; bot found dead 06:41Z by watchdog — manual Ctrl+C 04:22 UTC + empty-pidfile restart block — restarted 06:50 UTC on the new code)
    - **W1 (LIVE)**: min_trade_notional_usd 250→100; `_final_notional_floor_gate`
      rejects sub-floor FINAL notional at the 3 venue-equity-clamp bracket sites
      (kelly_correlation ×0.2 × vol-stop ×0.75 had crushed the raised $250 to
      ~0.15× dust fills — $2.7-43 on Aster); shadow-scored when off
      (final_floor_enforcement_enabled); campaign path EXEMPT (own venue
      floors); "notional_floor" in _KANT_PRE_VENUE_REJECTIONS releases the
      120/day Kant reservation on floor rejects.
    - **W2 (LIVE)**: `_operator_long_firewall_verdict` — crypto LONG + no
      journal intent (7 day-files) + no pending entry → telemetry plane, NEVER
      PositionManager; ANY doubt → adopt-with-stops (fail-safe). Boot
      classification + census Telegram; cached intent probe
      (_aria_journal_intent, 600s, error→intent=True); untracked-loop splice;
      one-way-netting `_operator_overlap_partition`: unexplained excess =
      operator (his adds never grow the book), ambiguous shrink DEFERS (never
      books phantom partials — the −$66.92 adopted-manual class), recent
      ARIA-order evidence gate (120s entry cooldown / 300s pyramid last_add_ts
      / 300s swing added_at) preserves the grow self-heal (2026-09-19 UNI
      desync class). Kill switch operator_long_firewall_enabled.
    - **Bug-hunt fixes folded in**: P0-1 (defer on ambiguous shrink), P1-2
      (_boot_operator_classified bound before `if address:` — boot fetch
      failure can never NameError the drain), P1-4 (Kant release), P1-5
      (recent-order evidence gate).
    - **Surgical staging**: foreign-session work deliberately EXCLUDED and left
      in the tree — MSTR-USD registration (would adopt the Governor's manual
      MSTR long: equity slips the crypto-only firewall — HOLD until his MSTR
      is verifiably flat or he signs off), aster 44→21 migration,
      stocks-coherence floor, equity-stack modules.
    - Verified live (7.5h on the new code): 0 tracebacks/loop_errors/
      NameErrors, signal_rejected_notional_floor firing (BCH $8.51 < $100 —
      the dust class killed pre-bracket), single process, pidfile restored.
      Zero crypto-long firewall classifications — the Governor traded SHORTS
      all session (BTC/ETH 40x, SOL 10x manual scalps): shorts/equity/
      commodity adopted per the directive's letter (fail-safe); US500 long
      12x non-universe = legacy observatory. Suite: clean-worktree 4b483ad vs
      parent 4272559 baseline-identical (26F/27F — stale pins from prior
      Governor-directed config: base_trade_usd 200→900, caps 7→10, Kant tier
      70→120, phantom-sentinel + calendar classes); zero new failures;
      test_mainnet_invariants::test_notional_guard_uses_config FIXED by this
      commit; 26 new pins green (test_final_floor_gate + test_operator_firewall,
      incl. the P0 defer pin).
    - Designed events (do NOT "fix"): signal_rejected_notional_floor,
      operator_position_classified, operator_positions_classified (boot
      census), operator_residual_synced, operator_overlap_shrink_deferred
      (defer = designed ambiguity standdown, NOT a stuck sync),
      operator_overlap_closed, operator_firewall_journal_error (fail-safe
      adopt path).
  - **2026-09-26** — Campaign book Phase 1+2 + weekly-caution removal (2c05bdb + 4272559, Governor directives 2026-09-23/24 "campaign mode for SPCX + ETH, XRP, AMD, UNI... hedges + momentum scalps + self-portfolio... at least 50k profitable volume daily" + 2026-09-26 "remove the weekly calender caution"; boot 02:07 UTC)
    - **Campaign book (LIVE, 5 members)**: intelligence/campaign_book.py
      (zero-I/O brain) — membership {SPCX,ETH,XRP,AMD,UNI} w/ legacy
      single-string fallback; venue-aware min-notional (aster $3/sodex $250);
      MarginBudget = 12% sleeve × conviction ladder (1.0/0.75/0.5 @ coh
      4.5/3.0), stop-risk clamp 6% sleeve ÷ stop_dist (unknown stop = max
      clamp, fail-closed), 15% symbol cap, 50% book cap, leverage ≤8,
      standdown below venue floor; shared UTC-day entry counter (max 50/day);
      ring-fenced HedgeReserve (20% of book pool); family hedge verdict
      (GREEN locked-floor + 0.7× open profit at ≥0.9 entry→TP1 / RED 0.7×
      designed risk at pain_frac 0.5; qty-aware real-USD sizing; notional =
      budget ÷ stop_frac; reserve-exhausted = fail-closed; hedge leverage
      15); self-portfolio handoff (staircase complete OR TP2 banked →
      treasury runner). DEFAULT_FAMILY_HEDGE_MAP: SPCX/AMD→USTECH100,
      ETH/XRP→BTC, UNI→ETH.
    - **Heartbeat (LIVE)**: per-symbol mark buffers at category cadence
      (equity 30s / crypto 60s), EMA3/EMA5+slope consensus, daily counter
      checked pre-publish (daily_count on every fired event), mark-scale
      quarantine / loss-cooloff / position-open / in-flight skips, synthetic
      APEX coh 3.5, base_rate_veto binds (no exemption).
    - **Hedge loop (LIVE)**: _campaign_hedge_loop 30s — COVER pass clamped
      to leg qty (same-side netting over-close guard), ARM pass with
      book-conflict guard, leverage 15→orders→8 restored in finally,
      stop-fail = immediate market close (never naked 15x); ledger
      logs/campaign_hedge_ledger.json atomic, boot rebuild re-registers
      legs + rebuilds reserve. P0 spine: hedge legs live in _hedge_registry
      ("camphedge-" prefix), NEVER PositionManager — guards at startup
      sync, mid-session reconciliation (registry-based skip), arm-time.
    - **Weekly caution REMOVED**: risk_calendar/time_regime.py sections 2-3
      (Sat/Sun 0.90×0.90, Sunday 20:00+ crypto 0.80, Monday <08 0.85, weekday
      confidence skew) neutralize to 1.00/1.00/1.0 by default — no journal
      evidence behind the tax; stocks paid 0.72-0.81 every weekend. Monthly
      cycle + macro-event override still bind. Kill switch
      TIME_REGIME_WEEKLY_CAUTION_ENABLED=true = legacy bit-for-bit.
    - Verified live (boot 02:07:30 UTC, PID 1237224, Governor-approved
      open-book restart — HYPE/ETH/KAITO adopted, all green): single
      process (issue #11 kill -9 workaround applied), 0 tracebacks,
      campaign_heartbeat_started members=5 (equity 30s/crypto 60s),
      campaign_hedge_ledger_loaded, AMD campaign signals firing from birth
      (daily_count 1..6), gates binding (personality_blacklisted COIL 20%
      WR n=15), campaign_hedge_standdown reason=no_stop on adopted ETH
      (no bracket geometry — fail-closed as designed), pnl_attribution
      post-boot. Suite: 4366P/14F clean-HEAD baseline + 11 weekly pins.
    - 4-day audit context (same session, 3 agents): zero commit drift
      (13/13 commits live; 2 watchdog server-only pulled: b4c72b1, 2ec76fb);
      251 closes −$113.22 (bot-opened −$46.30 / adopted-manual −$66.92);
      software_stop = 33% of exits, 66% of gross losses; stock funnel
      21,654 signal_ready → 0 entries (top killers: off-hours block —
      historical post-ba2b911, coherence floor 3.0 ×2,926 — stocks-floor
      1.5 fix uncommitted foreign-session work, size_zero_or_rr ×790);
      CEO node dark since 09-24 20:55Z (402 billing — Governor-only).
    - Designed events (do NOT "fix"): campaign_heartbeat_started /
      campaign_heartbeat_registered / campaign_heartbeat_signal_fired
      (per member, daily_count) / campaign_daily_entries_exhausted,
      campaign_hedge_armed / campaign_hedge_standdown (reason ∈
      family_hedge_disabled|no_family_instrument|harvest_cap|no_stop|
      bad_geometry|reserve_exhausted) / campaign_hedge_harvest_covered /
      campaign_hedge_cover_booked / campaign_hedge_arm_failed /
      campaign_hedge_stop_failed / campaign_hedge_ledger_loaded,
      startup_sync_hedge_leg_skipped, reconciliation_hedge_leg_skipped,
      campaign_self_portfolio_handoff, weekly_leg_disabled note in
      time_regime events.
  - **2026-09-24** — Combined-portfolio sizing + venue-equity clamp + constructive clamp_rr (b1b2600, Governor directives 2026-09-23/24 "SIZE FROM GENERAL PORTFOLIO... CHECK ACTUAL VENUE EQUITY BEFORE PLACING... ULTRATHINK AND IMPLEMENT" + clamp_rr forensic paste; boot 02:52 UTC)
    - **Combined-book sizing (LIVE)**: balance input at all 3 candidate call
      sites (standard + cascade momentum + aftermath) reads the guarded
      COMBINED equity (knob size_from_general_portfolio_enabled, False =
      per-venue legacy bit-for-bit). Kant BALANCE_TIERS[0] = (500.0,120,5) —
      the 120/day tier binds at ≥$500 combined (Governor correction: "binds
      at ≥$500, not ≥$200"); $700+ book → 120 trades/day.
    - **Venue-equity clamp (LIVE, all 3 bracket sites)**: final margin can
      never exceed what the EXECUTING venue posts — SoDEX av ×
      sodex_margin_pct, Aster equity × aster_margin_pct (tradfi variant for
      commodity/equity). Resize-down floored at venue min-notional;
      fail-closed refuse on unknown equity (venue_equity_unknown /
      venue_equity_insufficient; standard path releases the Kant
      reservation, cascade paths plane-emit site=venue_equity_gate). Kill
      switch venue_equity_check_enabled.
    - **Constructive clamp_rr (LIVE)**: the min-RR is a bracket CONSTRUCTION
      rule — TP2 floored at entry ± min_rr × actual risk BEFORE the verdict,
      so the 24h-range TP clamp can never kill a valid bracket (39 of 70
      daily slots died at clamp_rr_below_min on 2026-09-23). Ladder
      invariant preserved (TP2 never crosses TP1). Kill switch
      clamp_rr_constructive_enabled; False = legacy reject.
    - **SoPoints doctrine (Governor 2026-09-24)**: no SoDEX→Aster flips —
      SoDEX volume/OI earns SoPoints (organic trading bonus, weekly pool);
      aster trade count must not reduce; brackets add SoDEX order volume.
      The measured ASTER/WLD liquidity flip was CANCELLED — both stay SoDEX.
    - Verified live (boot 02:52 UTC, PID 1184858, book FLAT pre-restart —
      pnl_attribution open_positions 0; restart via setsid nohup after two
      SSH drops killed the tmux start attempts, old 10h PID 1171821
      confirmed dead): single process, 0 tracebacks in boot window,
      pnl_attribution flowing post-boot, balance_monitor_loop_error
      (2410 lifetime, last 2026-08-28) + calendar_loop_error (3 lifetime)
      both PRE-EXISTING, 0 venue_equity_check_error. Suite: 105 scoped pins
      (test_venue_equity NEW 9; test_sodex_clamp_rr re-encoded for the
      constructive rule + kill-switch legacy pins; test_equity_colony tier
      pin (500,120,5)).
    - Adopted-position note: ONDO-USD short (opened 02:53:10 by the dying
      process, adopted at boot) closed exchange-side 146s later +$0.0839
      net — exchange_close class, no new-gate involvement.
    - Designed events (do NOT "fix"): signal_rejected_venue_equity,
      venue_equity_clamped, clamp_rr_constructive_tp2, venue_equity_check_error
      (fail-open warning), kant_execution_released with reason
      venue_equity_insufficient.
  - **2026-09-20 (latest)** — Market-fork hedge doctrine + SoDEX margin doctrine + pyramid breakeven gate (491aa91, Governor directive "DDEPLOY" + open-book restart approval; boot 06:08 UTC)
    - **Fork doctrine (LIVE)**: three modes on one spine — GREEN profit-lock
      (budget = locked floor max(0,stop−entry)×qty + 0.7×open profit),
      RED pain-harvest (0.7×(entry−stop)×qty at pain_frac ≥0.5), FORK-RIDE
      (thesis break → breakeven stop, TP cancelled, 0.30 giveback cover).
      Budgets funded ONLY by the primary's own stop geometry — never
      principal; one full stop-out spends the ENTIRE remaining budget
      (notional = remaining/stop_frac ⇒ spend = remaining), which is why
      the stop is ATR-scaled: stop_frac = max(hedge_budget_stop_pct 0.02,
      hedge_budget_stop_atr_mult 1.0 × ATR15/mark); notional/leverage/TP
      (0.75R, vol-invariant) all derive from it — violent tapes self-deleverage
      (6% stop → 11x). TP1-approach trigger arms GREEN at ≥0.9 of the
      entry→TP1 distance (pre-pyramid top-catcher — the fork shorts the
      retrace the pyramid add is about to suffer). Harvest/re-arm loop:
      900s cooloff, max 4 harvests per primary, ledgers keyed
      {symbol}-{opened_at_ms}, pruned when the primary dies. Thesis =
      3 consecutive counter _trend_day_verdict reads; thesis_intact False
      blocks NEW arms absolutely (the fork only RIDES a hedge already on).
      FM-4: 48h max hold force-cover. Leverage cap 15x (locked, supersedes
      the 09-19 A1 7x — the 2% budget stop retires the 18%-tail the 7x
      guarded). hedge_budget_sizing_enabled=False = legacy bit-for-bit.
    - **SoDEX margin doctrine (LIVE)**: Aster-parity — margin = 0.90 sleeve ×
      conviction ladder (1.0/1.5/2.0 at coh 3.0/4.5, base 0.75), 6%-of-sleeve
      stop-risk clamp, RAISE-ONLY against legacy Kelly size (legacy Kelly was
      minting $30-50 dust notionals on the $550 sleeve). Unknown stop reads
      as 100% distance → max clamp (fail-closed, pinned). Campaign/Aster
      excluded (own ladders). Pure function _sodex_margin_doctrine_size.
    - **Pyramid breakeven gate (LIVE)**: adds may begin when the stop is
      AT/THROUGH entry (breakeven banked by geometry) — TP1-proof is no
      longer the only winner proof. Pure function _pyramid_breakeven_proof;
      knob pyramid_add_breakeven_gate_enabled, False = legacy.
    - Verified live (boot 06:08:51 UTC, PID 1053774, Governor-approved
      open-book restart — SOL-USD short 0.451 + XMR-USD short 0.286):
      startup_sync_complete synced=2, **2 pyramid_track_rebuilt (SOL/XMR
      PYRAMIDED)**, hedge_account_client_bound bound=true,
      hedge_symbol_specs_synced count=63, 0 current-boot pane tracebacks,
      single process, treasury_heartbeat post-boot 06:13:29 (book +2.05%
      ROE, 2 managed), 0 loop_error current boot. Suite: local 3934P/7F =
      clean-HEAD baseline (6 phantom-sentinel isolation artifacts + 1
      calendar pin, all pre-existing) + 44 new pins (30 fork + 14 doctrine).
    - Designed events (do NOT "fix"): hedge_budget_armed (mode green|pain,
      trigger rung_*|tp1_approach_*|pain_*, budget_total, stop_frac),
      hedge_budget_standdown (reason no_stop|budget_exhausted|harvest_cap),
      hedge_harvest_covered, hedge_fork_ride_armed / hedge_fork_ride_cover
      (reason fork_ride_giveback), hedge_hold_expired (reason
      max_hold_expired), hedge_basis_blocked, hedge_short_limit_blocked,
      sodex_margin_doctrine_applied (conv_mult, doctrine_notional,
      risk_clamped), leverage_set 15x on hedge plans.
  - **2026-09-20** — CEO pathology + missed-EV bundle: 12 Governor-locked builds, all LIVE (197a58b, Governor directive "no shadow mode all live" + restart approval "both sleeves are free"; boot 02:30 UTC)
    - **Builds** (every kill-switch off-state = pre-build bit-for-bit; pure
      verdict functions at module level pinned by 86 new tests): A1
      hedge_leverage_max 15→7 (NEW plans; live plans grandfathered) | A2
      cascade gross cap $1800 (APEX+AFTERMATH notional, pre-candidate in both
      guard loops, signal_rejected_cascade_gross_cap + shadow) | A3 epistemic
      graduation gate (kline_confidence ≥0.60 at the grant site; None=abstain)
      | B1 ENA fade-streak (graduation revokes only after 3 spaced 300s
      decay/idle reads; noise 1800s / fade 3600s / flip 7200s cooloffs) | B2
      salvo retracement filter (600s post-boot; longs refused >0.5×ATR past
      last-4-closed-5m lows, shorts mirrored) | B3 entry_class tagging
      (salvo/normal/cascade/restart on Position+TradeRecord) | B4 post-TP
      trail tighten (tp1 ×0.75 / tp2 ×0.5, tighten-only) | C1 win-streak size
      decay (max(0.40, 1−0.2×(wins−1)), loss resets) | C2 dust enrichment
      (pyramid-track positions exempt) | D1 spread-signal shadow (5s z-score
      loop, never blocks) | D2 exposure snapshotter (60s →
      logs/exposure_snapshots.jsonl + velocity shadow) | D3 hedge boot-rebuild
      (adopt matched orphan hedge shorts PROTECTED, close unmatched, ANY
      fetch/match error → abstain never close) | E venue_cap shadow gate.
    - **Governor overrides locked**: C1 + B2 LIVE (no shadow phase — both
      safe-direction: size reduction / entry refusal, shadow journal scores
      both from birth). Critique refuted with file:line: A2 binds pre-margin
      (guard loops pre-build_candidate); hedge legs have no Position to stamp
      (P0 spine); B1 (entry privilege) × roe_ratchet (exit stops) share no
      state; _cascade_gross_usd needs no state filter (get_all = live only,
      in-flight closes SHOULD count).
    - **Verified live (boot 02:30:44 UTC)**: book FLAT both venues
      pre-restart (Governor-confirmed "both sleeves are free"; last closes
      1000BONK +$1.09 pyramid_unwind 00:08Z, XRP −$0.06), RESTART_OK, single
      process, 0 current-boot pane tracebacks (4 scrollback = pre-restart
      KeyboardInterrupts + an ancient 7ddd65d-era merge artifact),
      hedge_symbol_specs_synced count=63, hedge_account_client_bound
      bound=true, pnl_attribution post-boot 02:45:07 (open_positions 0),
      treasury_heartbeat 60s cadence, **D1 firing from birth**
      (spread_signal_elevated ×22 in 15 min, shadow), **D2 writing**
      (exposure_snapshots.jsonl 60s rows), first post-boot entry ~02:46
      ($142 SoDEX notional in snapshot row 2), 0 loop_error. Flat book →
      startup sync / pyramid rebuild / D3 adoption correctly SILENT.
      Suite: local 3890P/7F = clean-HEAD baseline (6 phantom-sentinel
      isolation artifacts + 1 calendar pin, all pre-existing) + 86 new pins.
      Fresh-eyes verification: SHIP (7/7 doctrine checks).
    - **Forensic addendum (same session, 2 agents)**: the pasted "maker path
      died / churn loop / −15% live-price losses" analysis is FALSE/
      MISATTRIBUTED on all counts — 19th entries were standard-path
      maker-first (16 fallbacks = designed 8s GTX idiom, same rate as the
      18th), blended fee drag $1.34/day (0.020%), zero 429s, zero ENA order
      events (its churn is graduation-state churn — the B1 fix targets
      exactly this), all "loss" symbols actually closed small (−$4.9 total
      realized incl. 1000BONK +$1.09 win). Real residual: Bybit hedge sleeve
      718 bybit_trailing_stop_failed / 465 "Qty invalid" rejects on the 19th
      (hedge-account min-qty loop — separate queue item).
    - Designed events (do NOT "fix"): signal_rejected_cascade_gross_cap,
      rally_graduation_fade_accumulating, rally_graduation_epistemic_blocked,
      signal_rejected_salvo_retracement, spread_signal_elevated (shadow),
      exposure_snapshots.jsonl rows, exposure_velocity_would_tighten
      (shadow), hedge_plan_adopted_at_boot / hedge_orphan_unmatched /
      hedge_boot_rebuild_abstained (only when hedge legs exist at boot),
      entry_class on journal/trade_db rows, sizing_chain _win_streak_mult.
  - **2026-09-19** — Hedge repair bundle: P1 spec-sync + D52 S1/S2/S3 (38588d6, Governor directive "ultrathink and fix all" + open-book deploy approval; boot 18:06 UTC)
    - **P1 (Cato filing hedge-spec-sync-dead-wiring-0919)**: bybit hedge client
      sync_symbol_specs had ZERO call sites → _specs empty → get_spec step=0.0 →
      raw float qty → 352 lifetime "Qty invalid" rejects (ASTER 331/BCH 42/WLD 1;
      WLD/LIT filled on decimal luck), ASTER long unhedged 6.5h. Boot splice
      mirrors the aster sync; emits hedge_symbol_specs_synced count=N (Cato
      watches this line; verified count=63 at 18:06:55).
    - **D52 S1**: _BybitHedgeWrapper.set_trailing_stop emits active_price
      STRICTLY below entry by construction (round to real tick, one tick below
      on-tick fills; 5bp fallback when tick unknown) — Bybit requires a Sell
      trail activation below session_average_price (314 lifetime rejects).
    - **D52 S2**: retCode 34040 / "not modified" = idempotent SUCCESS on both
      trading-stop paths (_set_position_stop + set_trailing_stop) — 312 phantom
      failures; sibling of the 110043 update_leverage idiom.
    - **D52 S3**: protection failure latch — the _ok1 and _ok2 gate meant
      on_protection_ok never fired (hedge_protected 0 lifetime) and FILLED
      plans re-emitted set_protection every 20s forever. 3 consecutive rejects
      (knob hedge_protection_fail_max, 0=legacy) latch the trail unavailable
      (hedge_trail_unavailable, re-emit stops); latched trail + CONFIRMED
      catastrophic stop still completes hedge_protected.
    - Verified live (boot 18:06:38 UTC, PID 1028288, Governor-approved open-book
      restart — 7 open: TAO/WLD/1000BONK/BOME/FARTCOIN/WIF/XMR longs):
      startup_sync_complete synced=7, **7 pyramid_track_rebuilt (full coverage
      again)**, hedge_symbol_specs_synced count=63, hedge_account_client_bound
      bound=true, 0 pane tracebacks, single process, treasury_heartbeat
      post-boot 18:09:22, **0 loop_error and 0 hedge rejects (Qty invalid /
      TrailingProfit / not modified) since boot** (last two rejects 18:06:04 =
      old process pre-kill). Suite: local 3804P/7F = clean-HEAD 3790P/7F + 14
      new pins (sentinel 6F = pre-existing full-suite isolation artifact,
      passes in isolation on HEAD; cascade_settle calendar pin known).
    - Designed events (do NOT "fix"): hedge_symbol_specs_synced at every boot,
      hedge_trail_unavailable (the S3 latch working — trail rejected 3×, given
      up while the catastrophic stop still guards), bybit "not modified"
      absence from warnings (now a silent success path).
  - **2026-09-19** — Hedge venue P0-P5 + #45 pyramid boot rebuild + 09-19 fix bundle (7ad3cee, Governor directive "restart aria with new fixes"; boot 09:57 UTC)
    - **Hedge program (INERT — bybit_enabled stays False until the Governor arms it)**:
      P0 role-tag spine (Position role primary|hedge; risk/hedge_registry.py —
      hedge legs NEVER enter the netting PositionManager; concurrent caps count
      primary only); P1 client hedge-mode (positionIdx 1/2, detect_position_mode,
      native trailing, close mapping Buy+reduceOnly+idx2 on shorts — Q21-verified);
      P2 HedgeManager brain (profit-lock rungs live-ready, rescue SHADOW-only —
      refuted by the 1,035-close counterfactual review); P2.5 Governor spec
      (chase 15s/3×/1×ATR abandon; cross-buffer leverage — isolated 18% stop
      honestly unhedgeable; S_max entry-gate-only); P5 sub-account binding
      (BYBIT_HEDGE_API_KEY/SECRET in server .env, backup /tmp/.env.bak-20260919-
      hedge-keys; wrapper binds the hedge client ONLY when bybit_enabled AND
      keyed — boot read bound=false, correct; hedge_account_margin_low telemetry
      throttled 300s; transfers Governor-manual).
    - **#45 pyramid boot rebuild (LIVE — the restart orphan seam closed)**:
      adopted positions get terminal-state tracks at boot (PYRAMIDED,
      legs_done=full): adds doubly dead (phase gate + already-complete — a
      restarted position may already be pyramided), kill-switch HARD_EXIT still
      covers, no SCALE_OUT (leg geometry unknowable), exit stack unpaused
      (PYRAMIDED ∉ PAUSE_PHASES, verified at all 9 predicates). Splice post-seed
      pre-gather (the 15m ATR ruler is dark at the sync site). Knob
      pyramid_boot_rebuild_enabled; False = legacy orphan seam.
    - **09-19 fix bundle riding**: SCALE_OUT phase-advance + stop resize +
      orphan purge matcher + qty desync; roe_ratchet exemption from pyramid
      pause; fee actuals (per-fill execFee → journal, non-blocking);
      balance-failure strict mode (venue.py guarded_combined_balance — the
      2026-09-18 08:06-10:36Z gateway-outage phantom-DD class; SUPERSEDED the
      watchdog's uncommitted sodex_client sentinel, patch preserved server
      /tmp/watchdog_sodex_balance_sentinel.patch); exit_autopsy hardening.
    - Verified live (boot 09:57:39 UTC, PID 1014400): pre-restart book 8 open
      (exchange APIs, rule 9 — ETH short/ARB/OP SoDEX + HYPE/BCH/UNI/XMR Aster,
      Governor-ordered open-book restart), startup_sync_complete synced=8,
      **6 pyramid_track_rebuilt (ARB/OP/HYPE/BCH/UNI/XMR — first boot in
      pyramid history with zero coverage loss)**, hedge_account_client_bound
      bound=false (bybit_enabled False — inert as designed), 0 current-boot
      pane tracebacks (4 scrollback = prior-restart KeyboardInterrupts),
      single process, treasury_heartbeat post-boot (book +2.57% ROE, 4
      managed), 0 loop_error, 0 signal_rejected_clamp_rr (gate armed).
      Post-boot protective exits: ARB software_stop −0.45, OP software_stop
      −2.73 (guardian acting at pre-placed levels — NOT defects), UNI
      exchange_close +0.41. Suite: local 3790P/1F (pre-existing calendar pin);
      hedge triad 125/125, pyramid 220/220.
    - Designed events (do NOT "fix"): pyramid_track_rebuilt (one per adopted
      pyramid-eligible position at every boot), pyramid_boot_rebuild_abstained
      (atr_unknown during warmup), hedge_account_client_bound bound=false
      (until the Governor arms bybit_enabled), hedge_account_margin_low (only
      when the sub-account client is bound).
  - **2026-09-18 (latest)** — Capacity knobs: daily trade cap 50→70 + aster_max_positions 5→12 (47fce58, Governor directive "increase cap... and max trades a day to 70"; boot 20:03 UTC)
    - **Daily cap**: the 50 lived in `BALANCE_TIERS` ≥$200 tier
      (execution/kant_gate.py:39), NOT config.max_daily_trades=40. Tier now
      70/day at the ~$654 book; lower tiers (150/100/50) unchanged. Counter
      `_daily_global` is keyed by UTC day — resets daily AND on every restart
      (in-memory; the restart catch-up salvo is designed).
    - **Aster cap**: aster_max_positions 5→12 (core/config.py:1262) — the cap
      was the recapture blocker: 3 UNI re-entries at 8.74-8.76 (scores
      5.46/7.35) + post-boot INJ 7.49 all died 5>=5 while the 7.84 UNI runner
      played out. Tier-table max_pos element is vestigial (discarded at both
      _balance_tier call sites); config is the real cap.
    - Verified live (boot 20:03:39 UTC, PID 988205): 6 positions re-adopted
      (startup_sync_complete synced=6 — SOL SoDEX + SUI/BCH/BOME/AVAX/LINK
      Aster, Governor-approved open-book restart), 0 pane tracebacks, single
      process, treasury_heartbeat post-boot 20:05:03 (book +3.48% ROE, 6
      managed), 0 loop_error since boot, server-side config read confirms
      aster_max_positions=12 + tier(654)=70. Suite: scoped 146P/0F.
    - **Pyramid seam surfaced by this restart (designed, Governor-informed)**:
      _PYRAMID_STATE is memory-only; re-adopted positions do NOT rebuild
      tracks (registration is fresh-entry-path only). The 5 Aster positions
      lost pyramid coverage at this boot — they run the normal exit stack
      until their next fresh entry. First post-boot registrations: HYPE
      20:05:12 + XMR 20:08:08 (both blocked tp1_not_confirmed, warmup 0.25).
    - **Guard-stack ordering confirmed live (Governor audit)**: AVAX blocked
      tp1_not_confirmed every tick pre-restart (parent gate delegates FIRST —
      the funding kill switch at stack position 4 is never reached while TP1
      is unbanked; NOT a kill-switch bug). SUI blocked add_deferred_warmup
      (its 0.1-SUI remnant is post-TP1 dust, sub-$1 unclosable on Aster —
      issue #14 class). funding_extreme only appears for tracks past
      TP1+trigger+warmup.
  - **2026-09-18** — Pyramid layer LIVE day one + FIX A clamp + L2 pillar repairs (7446d68 on bcf6e8d + 3e0d4a7, Governor directives "ensure the pyramid can already fire... enabled all new builds from day one" + "TP1 guard is the PARENT gate — delegate, don't reimplement"; boot 18:06 UTC)
    - **Pyramid (7446d68, LIVE — no shadow phase)**: staircase adds into proven
      moves; legs = sub-allocations of ONE netted exchange position normalized
      w_i/w_0 to the ACTUAL filled base (scalp 2×0.5 @ 0.3 ATR, swing
      0.405/0.25/0.20/0.145 @ 1.0 ATR on the frozen 15m Wilder ATR-14).
      TP1 confirmation DELEGATED to the parent gate (Position.tp1_hit, written
      by reconciliation) — the brain never reimplements it. Guard stack order
      load-bearing: tp1_not_confirmed first, trigger early-exits, warmup
      deferrals while pillars seed (<0.80 of funding/rv_rank/OI/coherence),
      kill switches before coherence compute, account guards last and inert
      when their plane is None. Unwind: kill switches HARD_EXIT, thesis damage
      SCALE_OUT 50% once, staircase complete hands the runner back to the
      trail stack (tighten-only breakeven floor via the real
      aster_swing_floor_price). Exit-stack pauses while building (trail +
      roe_ratchet via owns_stop; software_tp/time_stop/coherence_decay/
      conviction_review/profit_cap via pause_exits; software stop guardian
      NEVER paused); treasury ledger skips building symbols; aster_swing loop
      subsumed (pyramid owns price-trigger ATR adds). 24h re-entry watch is
      signal-only. Watchdog MUST-NOT tune any pyramid_* knob.
    - **Riding the same restart**: FIX A vol-stop resize clamp (bcf6e8d,
      floor 0.75 + FIX C shadow gate OFF + decorrelation leg 8) and L2 pillar
      repairs (3e0d4a7, kline.15 subscription + Aster funding history).
    - Verified live (boot 18:06 UTC, PID 983485): book FLAT both venues
      pre-restart (exchange APIs, rule 9 — Cato cycle-121: SOL close +$1.71
      cured the phantom SessionDrawdownTracker halt organically, day +$6.47
      over 33 closes), shutdown-hang workaround applied (issue #11 kill -9
      after shutdown-complete), corrected verify protocol: ≥90s window, 0 pane
      tracebacks, single process, startup_sync_complete 18:06:49,
      pnl_attribution post-boot 18:10:20 (gather-loop proof), 0 loop_error.
      **Pyramid firing from birth**: 7 pyramid_registered as the post-boot
      entries landed (BOME/SOL/AVAX/SUI/LINK/OP/BCH) + 7 pyramid_add_blocked
      ALL reason=tp1_not_confirmed — the delegated parent gate binding every
      track until TP1 banks; warmup 0.25 reading the seeding pillars. ZERO
      pyramid_loop_error / pyramid_register_error. Suite: local 3518P/1F
      (test_cascade_settle calendar-guard pin fails identically on clean
      HEAD b9dc8b3 — pre-existing); server venv conftest eth_typing break
      stands (documented 2026-08-24).
    - Designed events (do NOT "fix"): pyramid_registered, pyramid_add_blocked
      with reason ∈ {tp1_not_confirmed, trigger_not_hit, in_warmup_window,
      add_deferred_warmup, funding_extreme, rv_rank_extreme, oi_delta_flush,
      coherence_below_threshold, retrace_too_deep, regime_changed,
      concurrency_cap, exposure_cap, below_min_size, below_min_notional},
      pyramid_add_filled (🔺 Telegram), pyramid_hard_exit, pyramid_scale_out,
      pyramid_complete, pyramid_closed, pyramid_reentry_watch,
      pyramid_add_fill_unconfirmed, pyramid_floor_replace_failed.
  - **2026-09-17** — Quant-filter mechanism repair set (Q1-Q6) + breakout coherence + squeeze scanner + capital knobs (273c723 + 3841720, Governor directive "build with specialized agents... it should work today with a killl switvh" — driver: UNI +17.49% foregone to a stale quiet_market_pause veto; boot 18:31 UTC)
    - **Q1 veto freshness (ARMED live — the direct UNI repair)**: quiet-market
      evidence stamped ONCE at first sight (collected_at = quiet start,
      collected_regime = live regime then); VetoRecord effective_weight = 0 if
      age>TTL or regime mismatch else weight×0.5^(age/(TTL/2)); fires at ≥0.40.
      A regime flip to BREAKOUT voids the quiet evidence — the UNI-class
      stale-veto can no longer block a fresh move. Legacy quant_filter_blocked
      path preserved when veto_freshness=false.
    - **Q2 LOO attribution (armed)**: leave-one-out reporter logs each actual
      block to logs/veto_loo_shadow.jsonl (candidate_id=symbol:side:ts).
    - **Breakout coherence (shadow, measuring from birth)**: 4-pillar 0-10
      composite (positioning / narrative / volatility / cross-asset) computed
      per signal; Parkinson HV on 15m bars (ppy=35040), rv_rank from rolling
      _BC_HV_HIST (900s prints, ≥10 needed), OI ring (6h to warm), funding
      ratio to classify_regime only when favg>0; narrative + whale_ls abstain
      (no data planes); renormalizes over present pillars. coherence_veto_override
      stays OFF pending shadow evidence — hard risk limits are NEVER in
      OVERRIDE_THRESHOLDS.
    - **Squeeze scanner (shadow)**: _squeeze_scan_loop 300s, crypto symbols
      only (BYBIT_SYMBOL_MAP), needs fr/favg/oi/rv_rank(4h, ≥50 bars) all
      non-None; logs squeeze_scan_watchlist; never gates entries.
    - **Mover relief v2 (shadow)**: detector fed per radar poll (price/volume
      delta/OI); relief arms mover_relief:{symbol} only when live flag flips;
      else mover_relief_v2_shadow.
    - **R:R shadow cohort (armed, measure-only)**: RrShadowCohort on_entry in
      _bracket_task (stop_pct/tp_pct from candidate geometry), on_price in
      _stop_guardian_loop, on_realized in _record_close →
      logs/rr_shadow_cohort.jsonl.
    - **Trim price confirm (shadow)**: TrimGate "coherence_structural_break"
      (0.15×ATR bar, DEFER 1800s→recheck); OFF = trim_price_confirm_shadow +
      legacy proceeds; ON = BLOCK/DEFER skip the trim; fail-open TRIM on error.
    - **Sizing decorrelation (shadow audit)**: 7 multipliers collected from
      the sizing chain (dd/risk_parity/whale_tac/etf/emerging/session/streak);
      log_audit to logs/sizing_decorrelation.jsonl only when neutralized
      non-empty; live sizing NEVER altered.
    - **Capital knobs (Governor directive "90% of account" + "+50%")**:
      base_trade_usd 600→900, max_trade_usd/max_notional_usd 750→1125,
      chancellor_max_kingdom_exposure_pct 0.60→0.90. Verified live:
      config_sizing_loaded base=900.0 max=1125.0.
    - **Kill switches (state/kill_switches.json)**: veto_freshness=true,
      veto_loo_report=true, rr_shadow_cohort=true, breakout_coherence_shadow=
      true, squeeze_scanner_shadow=true; mover_relief_v2/sizing_decorrelation/
      trim_price_confirm/coherence_veto_override=false (await shadow evidence).
    - **Warm-up caveat**: coherence scores currently renormalize over
      cross_asset alone (positioning/volatility pillars abstain until OI ring
      ~6h and rv_rank ~2.5h of HV prints accrue) — scores read
      BREAKOUT_IMMINENT at 8.0 on one pillar. Harmless while
      coherence_veto_override is OFF; the full composite lights up as history
      accrues.
    - Verified live (boot 18:31 UTC, PID 956306): RESTART_OK, 0 pane
      tracebacks, single process, SOL-USD long 0.992 @ 101.52 re-adopted with
      protective stop 99.9972 (order 23316059119), startup_sync_complete
      synced=1, 14 breakout_coherence_score events in first minute,
      treasury_heartbeat post-boot, 0 errors from any new module. Suite
      346/346 scoped. Governor explicitly approved restart with open book.
    - Designed events (do NOT "fix"): breakout_coherence_score (every signal),
      veto_freshness_shadow/override, coherence_veto_overridden,
      squeeze_scan_watchlist, mover_relief_v2_shadow/_armed, rr_shadow_paired,
      trim_price_confirm_shadow/_applied, logs/veto_loo_shadow.jsonl,
      logs/squeeze_watchlist.jsonl, logs/rr_shadow_cohort.jsonl,
      logs/sizing_decorrelation.jsonl.
  - **2026-09-17** — Phase 0-2: execution measurement plane + post-print dwell + Aster capacity clamp (dff348f, Governor directive "phase 0-2 approved, the money on aster can be used in full"; boot 09:00 UTC)
    - **Phase 0 (measure-only)**: trade_recorded cost plane (gross_pnl/
      fee_usd/fee_est_usd additive on TradeRecord); print-proximity stamps
      (secs_to_print/secs_since_print on execution_decision); calendar block
      lifecycle census (calendar_block_started/_cleared blocked_signals=n);
      ToB snapshot loop (5s, active T-5min to T+30min around prints,
      logs/tob_snapshots.jsonl); post-only shadow arm
      (intelligence/postonly_shadow.py — paper limit-at-touch per real
      bracket, 120s fill window, +10s/+60s direction-adjusted markouts,
      logs/postonly_shadow.jsonl).
    - **Phase 1**: post_print_block_seconds=180 dwell (calendar forced BLOCK,
      size 0.0, 0-180s post-print) + post_event alpha bonus REMOVED (the
      design contradiction — bonus paid to first post-print signal while the
      block expired AT the print; census: T+0-3min entries 0-for-8, -$6.32).
    - **Phase 2**: aster_margin_pct 0.80->0.95 (5% fee buffer, Governor
      order); Aster margin-resize leg (size against Aster free margin,
      margin_insufficient_resized instead of reject, $3 exchange min floor);
      notional_cap now CLAMPS (notional_cap_clamped telemetry = the
      counterfactual estimand population) instead of rejecting. SoDEX paths
      byte-for-bit unchanged.
    - Evidence base: post-print census (FOMC/NFP/CPI 0-for-8 real holds),
      Aster idleness autopsy (notional_cap:500 sized against combined book,
      11 high-coh victims, coh up to 9.68), maker counterfactual (~20bp
      adverse selection on would-fill cohort — post-only-first likely
      net-negative, shadow arm decides).
    - Verified live (boot 09:00 UTC, PID 941996): book FLAT both venues
      pre-restart (exchange APIs, rule 9 — OP short closed 07:24 by
      time_stop_loser_momentum_cont_120min -$2.09 pre-restart), 0 pane
      tracebacks, single process, treasury_heartbeat post-boot, postonly
      shadow RESOLVING within 4 min (HYPE filled 64.6s +2.24bp/60s, XLM
      filled 1.5s -2.35bp/60s), execution_decision print stamps live, BCH
      bracket with roe_ratchet native stop replace. Suite scoped 36P/0F.
    - Same-window measurement stack (already running): oracle freshness
      probe (f1a1a6d, weekend window 09-19/20 -> Kant-gate verdict ~09-21),
      NVDA feed repair (7cafd0a), entry markout watcher (af85ff4), funding
      dispersion collector (fea90ad).
    - Designed events (do NOT "fix"): shadow_resolved,
      logs/postonly_shadow.jsonl, calendar_block_started/_cleared,
      tob_snapshot_coverage (in-window only), secs_to_print on
      execution_decision, margin_insufficient_resized,
      notional_cap_clamped, post_print_dwell blocks.
  - **2026-09-16** — Vol-stop cybernetics + aftermath gate + regime/liq planes LIVE + Aster re-arm (03c2692 + 858c55d, Governor directives; boot 07:25 UTC)
    - **03c2692** (built 09-15, deployed this boot): P1b vol-stop constant-risk
      re-size (size ×= orig_stop/floored_stop, venue-min floor, knob
      vol_stop_resize_enabled); aftermath two-condition gate (tier delay ×
      session mult + depth recovery + imbalance ≥1.20, half-size band);
      cascade_aftermath loser cutoff 30→45min + ratchet bypass; Hurst/regime
      shadow plane (SHADOW-from-birth, regime_gate_live stays OFF);
      liq-cluster JSONL capture + crossover analyzer.
    - **858c55d — Aster re-arm**: Governor re-funded the sleeve ~$121 at
      06:55Z (one day after the 09-15 $0-sleeve consolidation); full
      54-symbol aster_assets restored from 03c2692^. Governor doctrine
      2026-09-16: Aster symbols stay on Aster (mechanical edge at our size:
      $1 min notional, 0% maker, native trailing, deeper alt books; SoDEX
      keeps majors + Tier-4 ValueChain lens).
    - **Ops in the same window**: DD anchor repair (week_start 58.38 →
      522.86, day_start → 522.86, peak 522.88 kept; both deposits confirmed
      real — +$349.13 SoDEX 09-15, +~$122 Aster 09-16; weekly survival
      branch reachable again, CEO weekly-dd-anchor-stale-0916 partially_
      implemented, code legs queued) + funding_history compaction
      (14,280 → 1,360 rows, same-hour keep-latest, 168 cap, backup first).
    - Verified live (boot 07:25 UTC): 0 pane tracebacks, single process,
      aster_venue_registered 54/0, 4 positions re-adopted with protective
      stops (BTC/OP SoDEX; AVAX/AAVE Aster — AAVE filled pre-restart on the
      fresh sleeve), startup_sync_complete, treasury_heartbeat post-boot,
      **P1b firing within 90s** (PENGU short floored 1.02→5.61%, size
      8578.6→1559.2 constant-risk + shadow counterfactual; ORDI same).
      Suite 225P/0F scoped (touched subsystems + universe pins).
    - Designed events (do NOT "fix"): vol_stop_floored with size_before/
      size_after/resized, vol_stop_shadow_committed, signal_rejected_
      aftermath_gate, time_stop_bypassed_ratchet, shadow records gate
      vol_stop, logs/liq_clusters.jsonl + liq_cluster_stats.json.
  - **2026-09-11** — Equity-perp universe expansion +6 + COIN/CRCL dark-wiring completion (f028d6b, Governor directive "add a few more coins"; boot ~23:37 UTC)
    - **Adds**: HOOD/LITE/SMCI/SAMSUNG/SKHX/UNITREE join the universe;
      COIN/CRCL were in-universe but DARK (registered in assets/TIER_B/
      ASSET_CONFIG but no kline seed, no ownership, no 24h override — the
      identical overnight wound as the 11, now completed). sodex_kline_assets
      13 → 21: all 8 are kline-owned from birth (perp's own 24/7 kline is
      the only honest candle plane; oracle-mark klines print fresh bars even
      at ~zero turnover).
    - **Registration template (10 maps, all wired)**: config step/precision/
      min-stop (1.5; UNITREE 2.0 — thinnest book)/assets/TRADFI_ASSETS/
      TIER_B/ASSET_CONFIG (equity: tick 0.01, min_size 0.001, lev 7/7,
      UNITREE 5/5, 24h)/sodex_kline_assets/ATR-0.3 map; core/asset_classes.py
      ASSET_CLASS (PRIMARY) +6 equity; tradfi_feed TRADFI_SYMBOLS +5
      (SAMSUNG→005930.KS, SKHX→000660.KS — KRX underlyings; **UNITREE
      deliberately UNMAPPED: no Yahoo equity underlying, 2026-09-11 probe —
      basis guard never fires, perp kline is the only plane**) +
      TRADFI_SINGLE_NAMES +6 (maker-only doctrine); market_hours
      _SODEX_24H_OVERRIDE + fallback ASSET_CLASS +8; SODEX_SUPPORTED +8
      (55-bar boot seed); relative_strength ASSET_CATEGORIES +6 index_tech.
    - **Liquidity truth (L4 probe, answers "volume is really low on
      sodex")**: 24h turnover is micro ($2-9K/day) but books are MM-quoted —
      depth@10bps and spread bind at ARIA's $80-750 notional, not turnover.
      LITE best ($8.7-11.6K depth, 1.1bps spread), UNITREE thinnest
      (~$0.4K, 1.4bps); SKHX/UNITREE stop-side slippage is the residual
      risk — maker-first binds entries (TRADFI_SINGLE_NAMES), exits cross.
    - Verified live (boot ~23:37 UTC): book FLAT both venues pre-restart
      (exchange APIs, rule 9 — SOL dust cleared), RESTART_OK, 0 post-boot
      pane tracebacks, single process, all 8 seeded 55 bars (23:39:19-26),
      0 symbol_not_found/historical_fetch_failed, **post-boot stale_data = 0
      for the 8 AND across all symbols** (the 38,603 whole-file count was
      historical COIN/CRCL Yahoo-era wound data). Suite 2637P/0F/28x/60xp
      (kline pin re-encoded 13→21 with justification).
    - Designed events (do NOT "fix"): sodex_historical_loaded for the 8 at
      every boot; UNITREE polling absent from tradfi_feed (deliberately
      unmapped — no underlying to poll).
  - **2026-09-11** — Tradfi→SoDEX kline migration: all 11 equity/index perps (382e9df, Governor directive "migrate tradfi to sedex klines immediately"; boot 14:49 UTC)
    - `sodex_kline_assets` 2 → 13: TSM/ORCL/NVDA/MSFT/AAPL/AMZN/GOOGL/META/
      TSLA/USTECH100/SPCX join SILVER/COPPER. The config list IS the kill
      switch (0e6b4cb pattern) — tradfi_feed yields candle WRITES, keeps
      polling Yahoo for the basis-divergence guard; `_SODEX_24H_OVERRIDE`
      already treats all 11 as 24/7 (no market-hours change); SODEX_SUPPORTED
      already seeds all at boot (55 bars).
    - **The wound**: overnight census — Yahoo dies at US close →
      signal_stale_data all night (ORCL ×3,193/7d, candles 5h old at 01:08Z)
      while the perps trade 24/7. Months of tradfi silence was a dark data
      plane, not gates. Post-migration the 15m ATR measures the perp's true
      24/7 vol incl. overnight moves — the TSM dead_market_atr_too_small
      reading (0.123% < 0.2% floor, fee coverage 1.26×) was a Yahoo-session
      artifact; ATR-floor verdict: NO change now, re-measure 48-72h
      post-migration via Cato's daily threshold review.
    - Verified live (boot 14:49 UTC): book FLAT both venues pre-restart
      (exchange APIs, rule 9 — SOL 0.001 dust = known structural, issue #14),
      0 post-boot pane tracebacks, single process, all 13 seeded (55 bars),
      ZERO signal_stale_data post-boot, signal_ready flowing from migrated
      symbols (GOOGL/SPCX) within 3 min of seed. Suite 2637P/0F (pin
      re-encoded for the 13-symbol list with justification).
    - Designed events (do NOT "fix"): sodex_historical_loaded for the 11
      equities at every boot; tradfi_feed still polling Yahoo for yielded
      symbols (basis guard, not candles).
  - **2026-09-11** — Canon execution-formula measurement plane (f205249, Governor directive "tune this live" = instruments live as SHADOW telemetry; boot 08:22 UTC)
    - `intelligence/exec_formulas.py` (zero-I/O): Kyle lambda (price impact
      per dollar), Amihud ILLIQ, Corwin-Schultz high-low spread, realized
      skew, Avellaneda-Stoikov reservation price. Rolling-window, fail-open
      None. `_exec_formulas_loop` (120s, supervised) → one compact row per
      symbol per 300s to logs/exec_formulas.jsonl; all-None rows skipped.
      3 knobs (exec_formulas_enabled/window/publish_s).
    - **NO live gate/sizing changes until ≥200 counterfactuals + Bonferroni
      α=0.01 screen** — the measurement plane precedes any tuning; the 4
      execution proposals (exec-kyle-lambda, exec-amihud-illiq,
      exec-avellaneda-stoikov, dust-notional-taker-floor) stay ceo_review
      until this data exists.
    - Verified live (boot 08:22 UTC): book FLAT both venues pre-restart
      (exchange APIs, rule 9), 0 pane tracebacks, single process,
      exec_formulas.jsonl writing BTC/ETH rows within 3 min of boot
      (amihud reads 0.0 at 8dp rounding — magnitude 1e-10, not a defect).
      Suite 2637P/0F (+23).
    - Same deploy window (no restart needed): pair_screen nightly cron
      added (00:07 UTC — the screen file was MISSING on the server, the
      shadow gate's only input; seeded manually) + Cato prompt amendments
      (DAILY THRESHOLD REVIEW with Governor-permission retune lane;
      WEEKLY SHADOW GRADUATION AUDIT Mondays — every strategy-class shadow
      gate reports distance-to-graduation; a gate with no written criteria
      = defect; criteria met → proposal, never self-promote).
    - Designed events (do NOT "fix"): logs/exec_formulas.jsonl rows,
      exec_formulas_published, exec_formulas_loop_error.
  - **2026-09-11** — pair_meanrev SHADOW gate (7c18c5e, pair pipeline step 2, queue #66; boot 08:04 UTC)
    - `intelligence/pair_spread.py` (zero-I/O brain): log-spread z scoring
      of screened pairs — spread = logPa − intercept − hedge·logPb, z =
      spread/spread_std; entry |z|≥2 (short_spread/long_spread); exits
      mean_reverted |z|≤0.5, z_stop |z|≥3.5 ADVERSE-only, time_stop 2×
      half-life, kill_cointegration (status "dead" outranks all — López de
      Prado); cost 16bps×(1+|hedge|); slots 3; one open per pair; append-
      only JSONL ledger with one-bad-line read. SHADOW-ONLY until n≥50 AND
      EV>+0.15R AND CI>0 (whale_absorption doctrine).
    - `tools/pair_screen.py`: screen_pair now emits intercept + spread_std
      (the gate's pricing inputs; 19/19 screen pins hold).
    - `_pair_shadow_loop` (120s, supervised): mtime-cached screen read;
      1m-candle prices with 180s freshness (sentinel idiom — 15m buffers
      are closed-bar aggregates and would abstain half of every bucket);
      MarketHoursGate plane integrity — a dark leg abstains ENTRY AND EXIT
      (exits book on the next priced tick; kill/time reasons persist).
      6 config knobs; pair_meanrev_shadow_enabled=False = stand down.
    - Verified live (boot 08:04 UTC, PID 775223): book FLAT both venues
      pre-restart (exchange APIs, rule 9), 0 post-boot pane tracebacks,
      single process, signal pipeline flowing post-boot, 0
      pair_shadow_loop_error. pair_shadow_opened ×0 = designed silence
      (pair_screen smoke run: 916 pairs, 0 candidates under the strict
      stack — the screen passes nothing until pairs truly cointegrate).
      Suite 2614P/0F (+44: 16 pair_spread + 1 wiring + 19 screen held + 8
      pre-existing delta). Review at n≥25 shadow closes or 2026-09-25.
    - Designed events (do NOT "fix"): pair_shadow_opened/_closed (ABSENT
      while zero screened candidates exist — the honest null),
      logs/pair_shadow.jsonl, pair_shadow_loop_error.
  - **2026-09-11** — regime-engine-v1: EMA-slope plane + trend-alignment filter both planes + trend-stop widen + trend-hold (fa3650b, Cato filing 2026-09-10 + Governor msg-186 "make thus fix live and all fixes"; boot 07:05 UTC)
    - **The wounds (filing, risk high)**: HYPE shorted 40s after a LOCKED
      trend/UP classification — a stale change_24h conflicted the fresh
      locked ORB read and the conflict fail-open abstained the veto; OP took
      4 longs into a −6.49% breakdown — `day_type != "trend"` gated away ALL
      direction evidence; the ORB classifier itself is anti-tape (98.3%
      trend rows at 42.4% accuracy). 09-07→09-10 selldown: long share rose
      77→85.9% INTO the flush (longs −22.75, shorts +0.57).
    - **`intelligence/ema_regime.py` (NEW, zero-I/O)**: the always-on second
      plane — EMA8/21 on 15m closes, direction only when separation ≥
      0.15×ATR (vol-normalized; relative fallback without ATR) AND fast-EMA
      slope over lookback 3 agrees. Needs no opening range, no midnight
      anchor, no 24h window. Fail-open "none"/"unknown".
    - **ORB guard repairs (default-off, legacy bit-for-bit when unset)**:
      `locked_orb_wins` — a LOCKED ORB direction outranks stale 24h sources
      (the ORB votes alone; HYPE wound); `strong_move_mult` — |day move| ≥
      2× threshold votes REGARDLESS of the ORB class (OP wound).
    - **Two-plane composition** in `_trend_day_verdict`: orb unknown → ema;
      ema unknown or agree → orb; disagree → "unknown" (08-20 "mixed
      evidence is no evidence" doctrine preserved across planes).
    - **Filter bound on BOTH planes (P0)**: gated sites (existing) +
      explosive + whale-probe fastpaths now refuse
      `signal_rejected_counter_trend` (shadow gate counter_trend — scored
      from birth). P1: aligned verdict widens stops ×1.25
      (`trend_verdict_fn` injected at 3 build_candidate call sites);
      trend-hold defers conviction-clock abandons while aligned
      (conviction_decay_deferred reason=hold_trend_locked).
    - 11 config knobs (all kill-switchable): trend_guard_locked_orb_wins,
      trend_guard_strong_move_mult=2.0, ema_regime_enabled, ema_regime_fast/
      slow/slope_lookback/min_sep_atr, trend_veto_fastpath_enabled,
      trend_stop_widen_enabled/_mult=1.25, trend_hold_mode_enabled.
    - Verified live (boot 07:05 UTC, PID 772345): book FLAT both venues
      (exchange APIs, rule 9 — NEAR long closed 02:27 UTC by
      portfolio_loss_cut under old code, journaled −0.49), 0 post-boot
      pane tracebacks, single process, gather-loop flowing,
      **14 signal_rejected_counter_trend in the first 10 min** (incl. LIT
      short refused at day_move +4.99% on a locked trend day — the OP-class
      repair binding). Suite: local 2570P/0F; server 24F/2561P =
      baseline-identical (documented 09-06 baseline: 22F pre-existing +
      2F Cato's untracked tide_print_calendar scratch file).
    - Review 2026-09-17: counter-trend cohort → zero, gate counter_trend
      shadow census + D13. Estimand from filing: counter vs aligned cohort
      expectancy; preopen sim +0.37 USD/trade.
    - Designed events (do NOT "fix"): signal_rejected_counter_trend with
      source ∈ {cascade_momentum, cascade_aftermath, standard, explosive,
      whale_probe}, conviction_decay_deferred reason=hold_trend_locked,
      stop widening on aligned verdicts.
  - **2026-09-11** — tools/pair_screen.py: nightly cointegration screen (77cbc7f, observer-class, pair pipeline step 1; no restart)
    - Engle-Granger ADF (p<0.05, hardcoded MacKinnon constant-only anchors)
      + OU half-life (<5d, θ>0.14) + z-score + funding-carry screen
      (differential × half-life vs 2× round-trip 16bps) across the
      Bybit-crypto and Yahoo-tradfi planes — NEVER mixed (plane integrity).
      Kill rule: p>0.25 or half-life >2× entry value. Atomic
      logs/pair_screen.json + pair_screen_history.jsonl, exit-0 best-effort.
    - 19 pure-math pins (seeded cointegrated RW pair passes, independent
      walks fail, hedge-ratio/OU recovery, kill legs, atomic write,
      one-bad-line). Smoke run: 916 pairs, 0 candidates under the strict
      stack (honest null — the screen passes nothing until pairs truly
      cointegrate). Feeds #66 intelligence/pair_spread.py shadow gate.
  - **2026-09-09** — Execution-plane ledger SCH-1/2/3 (b9d8527, CEO session-25 schemas, Governor directive "implement and redeploy immediately"; boot 10:32 UTC)
    - **SCH-1**: `intelligence/plane_ledger.py` (NEW, department template) +
      `logs/execution_plane_ledger.jsonl` — one row per ENTRY ATTEMPT at
      decision depth on BOTH planes. Schema 1: identity{ts_ms,symbol,side,
      attempt_id}, plane{plane,strategy_tag,executor,entry_path_site},
      gate_vector{coherence,base_rate,tide,quant_filters,kant_structure},
      sizing{notional,leverage,margin,size_mults}, outcome_key{entry_id_uuid,
      trade_id,filled,fill_ts_ms,reject_reason}. attempt_id == trade_id ==
      f"{symbol}_{opened_at_ms}" on fills (the trade_db join key);
      entry_id_uuid = journal UUID. Plane enum {gated, fastpath, explosive,
      whale_probe, unknown_adopted} — explosive/whale_probe forward-declared,
      unknown_adopted = startup-sync adopted positions (amendment flagged to
      CEO). Emit sites: fastpath 4×2 executors (world veto, chancellor veto,
      bracket_failed, post-fill) + gated 4 (base_rate pre-return,
      execution_decision rejected, bracket_task no-fill exits, post-fill).
      Upstream executor guard-loop returns NOT instrumented (v1 scope).
      ~250 rows/day budget.
    - **SCH-2**: fastpath gate vector — the BYPASSED gates computed and LOGGED
      (Skeptic base_rate parity by construction via import; ETF tide;
      measured-vs-asserted coherence floor 3.5; quant-filter predicates
      replicated). ENFORCES NOTHING on the fastpath — enforcement needs the
      Governor. Honest scope: quiet-market bypasses (aftermath/campaign/
      graduated) and dispersion bypasses (rally/Hugo/micro-mode) NOT
      replicated — raw flag is the counterfactual of interest; dispersion/atr
      caller-evaluated with reason riding the row.
    - **SCH-3**: asserted 8.0/9.0 fastpath coherence retired as record of
      truth — measured via `_measured_state_cache` (last real MarketState per
      symbol) + direction-conditional `score_coherence`. candidate/Position/
      journal/trade_db stamped coherence_measured/asserted/source. Same-pass
      defect fix (miss C): `_journal_fastpath_entry` read `candidate.coherence`
      (field is `coherence_score`) → journaled 0.0 on 100% of fastpath rows;
      now prefers coherence_measured → coherence_score. TradeRecord +5
      additive Optional fields (old rows valid).
    - Kill switches (env, default true; False = pre-module bit-for-bit):
      EXECUTION_PLANE_LEDGER_ENABLED, FASTPATH_GATE_VECTOR_ENABLED,
      FASTPATH_MEASURED_COHERENCE_ENABLED. tests/test_plane_ledger.py: 284
      pins (base_rate parity grid vs skeptic.base_rate_veto, predicate
      replication, append doctrine one-bad-line, join shape).
    - Verified live (boot 10:32 UTC, PID 682024): book FLAT both venues
      pre-restart (exchange APIs, rule 9), 0 pane tracebacks, single process,
      6 gated rows in first 10 min — 5× base_rate pre-return site (CEO defect
      (c): vetoes invisible to execution_decision now ledger-visible) +
      1 bracket_task row carrying entry_id_uuid join. Oracles pending traffic:
      first fastpath row (needs a cascade event); first fastpath trade_db
      close with coherence_source='measured' ≠ 9.0.
    - Designed events (do NOT "fix"): execution_plane_ledger.jsonl rows at
      sites {base_rate_veto, execution_decision, bracket_task, post_fill,
      world_veto, chancellor_veto, bracket_failed}; fastpath rows with
      gate_vector.populated but zero enforcement; trade_db rows carrying
      entry_plane / coherence_source; "unknown_adopted" plane on
      adopted-position closes.
  - **2026-09-09** — Chancellor emergency-balance halt REMOVED (e3e6621, Governor directive "remove the chancellor emergency halt — aria should not have sizing issues")
    - **Root cause of the trade drought**: post-03:48Z boot, EVERY approved
      candidate (15 risk gates passed, execution_decision approved:true)
      died at `chancellor_veto reason=emergency_halt_balance` — balance
      $110.43 (Aster sleeve) < floor $150. Zero brackets 03:48Z→05:48Z.
      The floor was anchored to COMBINED equity ($375.98 AUM) but balance
      has been per-venue at the gate since the 2026-08-16 venue-aware
      sizing change — a schema bug: the gate's input semantics changed
      under a static floor.
    - **Fix**: `chancellor_emergency_halt_balance` 150.0 → 0.0
      (core/config.py:1539) — halt never arms; hysteresis branch inert.
      Remaining Chancellor guards still bind: drawdown veto 8%,
      daily-loss 5%, symbol exposure 15%, kingdom exposure 60%,
      min margin $2. Proper per-venue floor design belongs to the CEO
      gate-schema-rebuild commission (filed 2026-09-09).
    - Verified live (boot 05:48:21 UTC, PID 672886): book FLAT both venues
      pre-restart (exchange APIs, rule 9), chancellor_initialized
      halt_floor=0.0, zero chancellor_veto post-boot, standard gate funnel
      flowing (signal_ready/sizing_chain normal rejects only). Kant
      balance_floor_halt ×11 in the first 70s = boot warmup (venue cache
      0), self-cleared — fail-closed by design.
    - Designed events (do NOT "fix"): balance_floor_halt with
      balance_below_floor_0.0 in the first ~90s after any boot.
  - **2026-09-06** — D11 capture-plane unit repair + phantom-open journal fix + CEO skill law (a206ff8 + e6e1503 + 8a70d19, one pull one restart, boot 01:41 UTC)
    - **D11 (a206ff8, CEO spec M9, VERIFIED by CEO s11)**: roe_ratchet ATR
      floor (MIN_STOP_DIST_ATR 1.0 after the ladder, before mark-side
      guards; atr=None = legacy bit-for-bit; kill ROE_RATCHET_ATR_FLOOR;
      knob roe_ratchet_min_stop_dist_atr CLOSED to tuning; shadow gate
      roe_ratchet_atr_floor) + treasury loss-cut ATR gate (book_roe < −3.0
      AND margin-weighted adverse move > 1.5× weighted ATR%; zero-ATR
      coverage fail-open; proportional cooloff 2h/15min; kill
      LOSS_CUT_ATR_GATE; shadow gate loss_cut_atr_suppressed). 576-cell
      legacy golden + pins A1-A4/B1-B4. CEO amendments binding: n counts
      DISTINCT entry_ids at grading; A5 pin (floor only when legacy stop
      live — 210/360 domain flip measured) still owed by local.
    - **Phantom-open journal fix (e6e1503)**: journal.log_decision writes at
      INTENT; five no-fill exits in _bracket_task never closed the row →
      approved intents read OPEN for days (AKE 941cfc48 Aster max-notional
      kill, 1df4be1c L4 spread-defer kill — the D13 root cause made
      journal-visible). outcome="rejected" stamped at all five exits (kill
      JOURNAL_REJECTED_OUTCOME_ENABLED); is_phantom_open_entry read-path
      filter for the two residual rows; Aster max-notional reject
      reclassified STRUCTURAL (no global circuit-breaker slots). 8 pins.
    - **CEO corrections → skill law (8a70d19, operator directive)**:
      .claude/skills/ceo-grading-law.md (verification contract, distinct-
      position n, domain-expansion pinning, NOT GRADABLE, headline self-
      control, 5KB write hygiene) + journal-integrity class 4.
    - Verified live (boot 01:41 UTC): book FLAT both venues pre-restart
      (exchange APIs, rule 9 — Governor closed ARB), 0 pane tracebacks,
      single process (589302), aster 54/0, shadow_journal_wired
      scored=20000, treasury_heartbeat 60s cadence, 73 signal_ready + 20
      sizing_chain in first minutes, zero roe_ratchet/treasury/loss_cut
      loop errors, journal_startup_cleanup silent (zero orphans). Suite
      2183P/0F/28x/60xp. CEO session 12 fired pre-deploy to verify
      e6e1503 (D14) + spec the Governor observability artifact (D15).
    - Designed events (do NOT "fix"): journal entries with
      outcome="rejected" + exit_reason ∈ {l4_fill_quality_defer,
      l4_spread_gate_deferred, portfolio_allocator_veto, bracket_failed,
      bracket_exception}, roe_ratchet_atr_floor_suppressed,
      portfolio_loss_cut_suppressed_by_atr.
  - **2026-09-05** — 7311ad5 bundle LIVE + Cato calendar auto-tier riding + exit_autopsy tool + CEO node built (operator directives; boot 01:00 UTC)
    - **Deploy verified (boot 01:00 UTC, HEAD fddc71d)**: flat book both
      venues pre-restart (exchange APIs, rule 9), suite 24F/2140P with 22F
      proven baseline-identical at ec98ffd (worktree diff) + 2F in Cato's
      UNTRACKED scratch pin file (tests/test_tide_print_calendar.py —
      outside the deploy, handed to the CEO/Cato channel). 0 post-boot
      errors, single process, pnl_attribution post-boot, sizing_chain
      carrying emerging_* fields, emerging_trend:tick publisher live,
      first fill of the era: ASTER-USD long 01:01. Cato's
      calendar-bls-dst-date-fix (fddc71d, BLS DST + CPI dates + stale-row
      purge) rode the deploy per its own no-restart note.
    - **tools/exit_autopsy.py (5960b4b, observer-class)**: exit-side
      counterfactual mirror of the shadow journal — every close scored
      hold-vs-close at 1h/4h/24h with real-stop path realism, plane-safe
      USD (journal-plane implied exit for cross-plane tradfi), (entry_id,
      closed_at_ms) dedup, n≥10 verdict bar, atomic logs/exit_autopsy.json
      + history jsonl. First census: software_stop exits_costly
      (exploratory), NFP forced exits $10.38 worse than resting stops,
      TPs/exchange closes justified.
    - **CEO node (operator directive "run like a company")**: claude-opus-5,
      2 sessions/day (cron 15 7,19 UTC), ~/aria_ceo/ (ceo_prompt.md,
      run_ceo.sh, anthropic.env chmod 600, DISABLED kill switch). God view;
      vetoes/endorses proposals (ceo_endorsed/ceo_vetoed/ceo_advised — veto
      kills auto-tier clocks); directs Cato via memory/ceo_directives.md
      (auto-injected into Cato cycles); commissions specs with measurement
      plans. MUST-NOT: no trade path/gates/knobs, no deploys/restarts/
      auto-tier, no capital, no editing Cato's files; deletion test binds.
      Persona: Solomon (polymath-judge), 3 books/week rent-or-delete canon,
      $500k-by-Dec held raw with ladder binding, live tape every session,
      self-developed persona.md. **BLOCKED at launch: Anthropic account
      suspended (insufficient balance, 429) — recharge is Governor-only.**
      Machinery verified end-to-end on the failed run (prompt assembly,
      injection, Telegram spine).
    - **Learning register (operator directive, pruned from 22-point
      review)**: proposals.jsonl is the learning engine — intervention
      proposals carry expected_effect/review_date/instrument + decision
      trace (alternatives/confidence/rollback, NOT chain-of-thought);
      verdict_improve/verdict_neutral/verdict_regress statuses grade
      implemented objects post-review_date (verdict_regress = negative-
      knowledge registry, citation mandatory on re-proposal); Cato grades
      Mondays, CEO in-session. Rejected: CoT firehose, event bus, living
      graph, dashboards, AUGUR activation.
    - Watchdog prompt amended (bak-20260905-ceo-channel,
      bak-20260905-learning-register): CEO CHANNEL section (CEO = superior
      below Governor; directive compliance reporting) + LEARNING REGISTER.
      run_cycle.sh injects ceo_directives.md.
    - Designed events (do NOT "fix"): ceo_endorsed/ceo_vetoed/ceo_advised
      and verdict_improve/verdict_neutral/verdict_regress lines in
      proposals.jsonl, ceo_directives.md in Cato's memory, ~/aria_ceo/
      sessions.log, learning-register fields on new proposals.
  - **2026-09-04** — Emerging-trend plane + peak-ROE ratchet + operator observatory + leverage 8 + cascade calendar block (7311ad5, operator directives; deployed 2026-09-05 01:00 UTC — see above)
    - **Emerging-trend plane** (intelligence/day_type_classifier.emerging_trend_verdict):
      leading read — symbol's OWN day move ≥1.0% in trend direction AND BTC
      day move ≥1.5% → aligned (releases base_rate_veto latch pre-veto +
      ×1.25 size boost in the sizing chain) / opposed (counter-direction
      cascade entries die at the lower threshold via the counter_trend
      shadow gate; elite override after 2-strike lockout DENIED) / neutral
      (abstain). Crypto-only; BTC is its own leadership; missing data
      abstains. Publisher loop `_emerging_trend_loop` writes
      `emerging_trend:{sym}` via param_store (set/clear + tick).
    - **Peak-ROE ratchet** (intelligence/roe_ratchet.py): mechanical
      chase-the-peak stops — house ROE ≥3% → breakeven+0.15% buffer; ≥6% →
      lock 45% of peak; ≥9% → lock 60%; ≥15% → 70% trailing. Tighten-only,
      live while the trade is on; skips treasury-managed, Hugo runners,
      mark-scale-quarantined; mark-crossed → software-stop guardian owns.
    - **Operator-trades observatory**: non-universe exchange positions
      (operator's manual TRIA long) observed via operator_position_observed/
      update/closed — NEVER adopted, managed, journaled, or touched by
      ROE/TP/basket logic. Kill switch OPERATOR_TRADES_TELEMETRY_ENABLED.
      Close-drain re-added after the untracked-position loop.
    - **Leverage cap 8** (was 10): aster_max_leverage + all ASSET_CONFIG
      max_leverage ≤8; SPCX preferred 8. Whale-probe 50x untouched.
    - **Cascade calendar block** (watchdog cycle-25 P0): both cascade fast
      paths bypassed Gate -1 — 3 momentum longs fired INTO the NFP print
      12:30-12:31 UTC (−$5.53 in 77s). `calendar_engine.get_state`
      regime==BLOCK → `signal_rejected_calendar_block` (shadow gate
      "calendar"), fail-open, knob cascade_calendar_block_enabled.
      Companion defect (hardcoded 13:30 UTC NFP/CPI hour vs 12:30 EDT) is
      the watchdog's own auto-tier fix tonight ~01:00 UTC.
    - **Digest observability**: elite_override census (override/denied
      events joined to next same-sym/dir close, pnl scored),
      operator_positions section, stop_autopsy (stop-class losing closes:
      post-stop breakeven recovery 1h/4h + MFE from klines; verdict
      stops_too_tight ≥0.4 / stops_justified ≤0.15), new_plane_events fire
      census.
    - **Watchdog upgrade**: prompt.md amended (12h auto-tier aging,
      accepted-12h implementation lane, gate-accuracy circularity BAN —
      "accurate" requires shadow-scored cohort n, missed-rally mandate,
      tight-stop study, elite-override census line); cron 4h → 3h.
    - Suite 2157P+28x+60xp (baseline 2108 + 49 pins: test_emerging_trend 19,
      test_roe_ratchet 14, test_operator_plane 5, test_leverage_cap 4,
      digest +~10). Financial-planning paper: docs/WATCHDOG_FUND.md.
    - Designed events (do NOT "fix"): emerging_trend_state/tick,
      base_rate_veto_emerging_trend_exempted, counter_trend blocks with
      reason=emerging_trend, direction_loss_block_elite_override_denied,
      emerging_trend_size_boost, sizing_chain emerging_* fields,
      roe_ratchet_stop_raised/_native_stop_replaced/_native_replace_failed,
      operator_position_observed/_update/_closed (any ARIA-side close/stop/
      TP on a non-universe symbol = P0 firewall breach),
      signal_rejected_calendar_block, leverage_set 8x.
  - **2026-09-02** — Campaign mode OFF + exit-counterfactual observability (533cb85, operator directive "for now turn off campaign symbols, all symbols the chancellor controls")
    - **Campaign off (core/config.py:1564)**: `campaign_mode_enabled=False` — one
      flag kills the whole relaxed-gate SPCX volume path (heartbeat loop checks
      it 3×; all 8+ standard-path bypasses key on `_is_campaign_sym`). Driver:
      the campaign heartbeat fills were the day's dominant bleed (23:29/07:07/
      13:29 SPCX, −$6.4 combined) and the path BYPASSED base_rate_veto — the
      negative-expectancy SPCX class entered through the relaxed pipe and
      conviction_decay cleaned up after it at a loss. All entries now flow the
      standard path under Kant/Nietzsche/Chancellor. Re-enable is a one-line
      flip — but if ever re-enabled, base_rate_veto MUST bind the campaign
      path or the same bleed returns (finding from the counterfactual audit).
    - **Exit-counterfactual observability (main.py:11636)**: the dead wire —
      102 conviction_decay closes since the 08-22 v2 deploy, ZERO shadow
      records ever landed (all 3 call sites + record_candidate silent).
      Method/pricing/direct-commit/call-site all proven working by probe —
      static analysis exhausted, so the swallow now LOGS:
      exit_counterfactual_committed on success, exit_counterfactual_failed
      with the error string on exception. The next conviction_decay close
      names the failure mode.
    - **Counterfactual audit verdict (same session, /tmp/cf_audit.py)**:
      107 raw closes → 21 unique after (entry_id, closed_at_ms) dedup —
      86 were rolling-window day-file overlap dupes (live confirmation of
      the journal-integrity skill class; an earlier un-deduped "+$15.95
      significant" read was a duplication artifact). Deduped: abandons
      SAVED $2.91 (actual −$12.16 vs hold −$15.07), bootstrap 95% CI
      [$−6.98, $0.54] INCLUDES zero, hold-wins 8/21, ZERO holds would have
      reached TP1 (14 terminal_4h / 7 stop_hit). **The exit brain is not
      the leak — the entries are.** The watchdog's "measure, don't touch"
      on the conviction_decay cohort is vindicated. Second connection:
      stocks get verdict "unknown" → flat 1800s grace because
      `_trend_day_verdict` is crypto-BTC-keyed — the v2 aligned-grace
      repair never reaches tradfi symbols (needs a stock trend-day source,
      e.g. SPY day move — proposal class).
    - Verified live (boot 16:07 UTC): 0 pane tracebacks, single process,
      book FLAT both venues pre-restart (exchange APIs), ZERO
      campaign_heartbeat events post-boot (designed silence), zero recovery
      re-arms, dd_mult_effective 1.0. Suite 2093P+28x+60xp held.
    - Designed events (do NOT "fix"): campaign_heartbeat ABSENT (campaign
      off is the designed state — the watchdog must not re-enable or
      "repair" it), exit_counterfactual_committed / _failed.
  - **2026-09-02** — External-flow DD repairs reach every tracker (f455ead, phantom-withdrawal class; operator directives: withdrawals explained the DD, "make the peak combined live equity", "check what you missed", "make it a skill")
    - **The phantom** (exchange-history reconciliation): combined-equity
      trackers read peak 862.77 → current 827.32 = 4.2% DD and re-armed
      recovery (floor 5.6 + 0.5× cap) at all three 09-01 boots. Truth from
      the operator's SoDEX/Aster histories: trading closes −$4.37 (+$0.72
      Aster), fees ~$2-3 → **~$31 of the $35.45 gap was withdrawals**, real
      trading DD ~0.5%. Only $11 was ever classified — the fail-closed
      withdrawal vetoes (open book / close-in-window) systematically miss
      withdrawals. 5th instance of the class since 08-18.
    - **Bonus defects found in the audit** (the "what you missed" pass):
      (1) calibrator recovery reads **DrawdownGuard**, whose sync_peak is
      ratchet-only BY DESIGN (lost manager state must never disarm it) — so
      the 23:05 operator reset flag cleared the manager but recovery stayed
      latched until restart; detected withdrawals had the same gap. (2) the
      reset flag never touched `_day_start_balance` and (3)
      `apply_balance_adjustment` never shifted it — daily DD kept the
      phantom. (4) SessionDrawdownTracker TP regime (caution 3%) was
      phantom-clipping TPs intra-process (clears at restart — no repair
      needed, noted).
    - **Fix**: `DrawdownGuard.adjust_peak/reset_peak` (explicit attested-
      flow repairs; ratchet preserved for organic peaks; adjust is
      read-only — size recovery stays earned-by-wins, fail-closed); reset
      flag + all three adjustment sites (flat-book withdrawal, deposit,
      open-book wb) propagate to the guard; day_start joins both repair
      paths. Kill switch DD_GUARD_SYNC_FIX_ENABLED (env, default true;
      false = legacy manager-only repairs bit-for-bit).
    - **Ops sequence (order is the doctrine)**: reset flag consumed 23:05
      UTC BEFORE any redeposit — a redeposit onto a missed-withdrawal
      ledger is classified as fresh capital and locks the phantom in
      permanently (peak → ~894 class). Peak post-reset 827.41 = live
      combined equity (SoDEX av 469.36 + Aster 358.08, exchange-API
      verified). Backup drawdown_state.json.bak-20260902-withdrawal-phantom.
    - **Skill**: .claude/skills/dd-ledger.md — the phantom-DD playbook
      (symptom → exchange-history reconciliation → three-tracker map →
      reset-BEFORE-redeposit → verify → bookkeeping), canon lens woven in.
    - Verified live (boot 23:25 UTC): 0 pane tracebacks, single process
      (PID 501354), BTC dust 0.00005 re-adopted with stop 75793.45 (order
      19573498714), treasury_heartbeat post-boot, **zero recovery events
      this boot** (every prior boot re-armed within seconds), sizing_chain
      dd_mult_effective 1.0 (ENA/TRX/TAO). Suite 2093P+28x+60xp (+12).
    - Designed events (do NOT "fix"): drawdown_manager_force_reset,
      drawdown_guard_peak_adjusted / drawdown_guard_peak_reset,
      recovery_mode_deactivated after a flag reset, day_start reset to
      balance by the flag.
  - **2026-09-01 (night)** — Venue-plane ATR repair: USTECH100 structural unblock (ee47951, operator directive "ultrathink and ship" after the stock census)
    - **The defect** (found by the operator stock census, US session): SPCX
      traded fine (3 fills) and single names died at the Kant floor
      (coherence 2.2–2.9 band = gates-working class), but USTECH100 was
      STRUCTURALLY blocked — `signal_rejected_atr_sanity` ×28/31: candidate.atr
      0.357 (Yahoo-QQQ-plane candles) vs entry 29112 (rebased synthetic) →
      ratio 1.2e-5 < 1e-4. Same cross-scale plane-mismatch class as the
      6d1a7c3 sentinel defect, one gate deeper. The gate was also CORRECT —
      stops sized off a $0.36 ATR against a 29,112 entry would be broken
      brackets.
    - **Fix**: `venue_plane_atr()` maps the same % vol onto the entry plane
      via the rebase factor (atr × entry / underlying_close), spliced BEFORE
      the atr_sanity gate (gate stays armed). Per-asset stop floors dominate
      stop_buffer either way → bit-for-bit stop geometry; the win is
      ATR-scaled downstream (trail-replace throttle 0.25×ATR, TP ATR legs)
      getting the right-scale number. Surgical bounds: pathological-ratio +
      Yahoo-owned only (gate's own detector + `_sentinel_venue_ref_symbol`)
      — SPCX-class healthy ratios never reach the repair; wrong-plane/missing
      close fails closed to the legacy reject. Kill switch
      ATR_VENUE_PLANE_FIX_ENABLED (env, default true). Telemetry
      atr_venue_plane_corrected (300s/symbol throttle).
    - Verified live (boot 16:52 UTC): 0 pane tracebacks, single process, BTC
      long 0.00227 re-adopted with protective stop (startup_stop_placed
      16:52:44), pnl_attribution post-boot. **Watchdog cycle-12 (20:45)
      independently verified**: ZERO atr_sanity since boot, USTECH100
      reaching sizing_chain ×7 (dies at recovery floor 5.6 — DD-recovery
      active = doctrine, not defect). Suite 2081P+28x+60xp (+11).
    - Designed events (do NOT "fix"): atr_venue_plane_corrected,
      USTECH100 candidates dying at recovery_mode_coherence_skip while
      DD-recovery is active.
  - **2026-09-01 (eve)** — Macro posture observer plane (95e8a80, operator directive "ultrathink and wire it", deterministic + cost-effective; NO restart — standalone tool)
    - **The question** (watchdog → operator): can the first daily cycle compare
      ValueChain-class macro info against ARIA's beliefs + execution? Answer:
      the comparison loop now exists, but ValueChain (rpc.valuechain.xyz) is
      the SoDEX chain RPC (Tier-4 liquidations) — it CANNOT serve ETF flows or
      stablecoin supply. Correct planes: the bot's SoSoValue caches (BTC/ETH/
      SOL only — XRP/HYPE probed 400101, NOT on the demo plan; breadth says so)
      + DefiLlama stablecoins (free, no key, circulatingPrevDay/Week/Month =
      1d/7d/30d deltas from ONE call — "fallback" became primary on probe).
    - **tools/macro_posture.py** (exit-0 best-effort doctrine, atomic
      logs/macro_posture.json + history jsonl): ETF breadth |sum_3d| shares +
      WoW SOL-share shift (calendar-adjusted ages); stablecoin USDT+USDC
      deltas, ±$500M/wk materiality → expanding/contracting/flat, date-
      disciplined cache (1 fetch/UTC-day), kill switch
      MACRO_POSTURE_DEFILLAMA_ENABLED; macro calendar cache; ARIA positioning
      (bounded aria.log tail parse → open positions + today's entries + tide
      vetoes crossed with tide state → deviation_table + opposed_count);
      deterministic structure verdicts (btc_outflow_eth_inflow divergence
      flag, persistence, liquidity×flows cross: supportive_expansion /
      liquidity_vs_flow_divergence / flow_rally_on_shrinking_liquidity).
      Observer-class: zero trade-path wiring, zero new gates — live use is a
      separate proposal requiring shadow evidence (López de Prado / Aronson:
      context is not signal until measured).
    - **Watchdog plane**: prompt.md amended (bak-20260901-macro-posture) —
      first daily cycle runs the tool (STEP 0 alongside the digest), writes
      MACRO POSTURE in report.md (institutional backdrop vs ARIA's book —
      agree/conflict named explicitly), MUST-NOT trade on it, and (operator
      directive) MAY propose observer-class extensions (standing candidate:
      SoSoValue news layer — Key Logic Shifts + SoDEX watchlist) with
      endpoint + probe evidence + ≤1-call/day budget + kill switch; never
      self-implements. handover.md + proposals.jsonl macro-posture-plane
      marked implemented.
    - Verified live (no restart): server run 16:08 UTC — BTC 3d +$257M /
      ETH +$424M streak +5 / SOL below materiality (breadth 33.8/55.7/10.5),
      DefiLlama fresh (7d −$193M flat, 30d +$1.34B), 4 open positions parsed
      (ETH long = tide-aligned), 28 entries + 4 tide vetoes today,
      opposed_count 0, liquidity_x_flows neutral. Suite 2070P+28x+60xp (+17).
    - Designed events (do NOT "fix"): logs/macro_posture.json +
      macro_posture_history.jsonl + stablecoin_liquidity.json cache files;
      report.md MACRO POSTURE section.
  - **2026-09-01 (pm)** — Trend-day coherence relief + c_tier bypass (86d4fbd, watchdog proposal coherence-floor-trend-day-conditional, operator-shipped pre-US-open)
    - **The evidence**: gate_economics flags both gates net-negative 3d AND 7d
      but regime-concentrated — coherence_floor × trend n=244 +992.8% missed
      (7d), c_tier × trend n=114 +423.1%, long-side dominated; global accuracy
      85.9-86.7% earned on RANGE days. Same leak class as the 862b251 recovery
      trend-day exemption (which flipped recovery_skip positive +32.7%).
    - **Relief** (aligned candidates on locked trend days ONLY; counter/
      unknown fail closed; recovery suppresses — capital preservation
      outranks): Kant coherence floor 3.0 − 0.5 clamped ≥ 2.5 via additive
      `coherence_minimum` param on KantGate.check / ExecutionGuardian.check
      (default None = legacy bit-for-bit; relieved, never waived — Kant still
      demands evidence), spliced at both guardian call sites; c_tier bypass
      elif before the rejection (mirrors the graduated bypass idiom).
      `_trend_day_offense_ok` shared predicate; throttled
      trend_day_coherence_relief telemetry (300s/sym:dir).
    - Kill switches (config, default true): trend_day_coherence_relief_enabled,
      trend_day_coherence_relief (0.5), trend_day_c_tier_bypass_enabled.
    - Verified live (boot 15:27 UTC): 0 pane tracebacks, firing within 90s —
      c_tier_trend_day_bypass NEAR/XMR, trend_day_coherence_relief CYS/XMR at
      kant_floor 2.5 (locked trend day active). Suite 2053P+28x+60xp (+8).
    - Watchdog measurement ask (handover.md): 3d/7d gate_economics on both
      gates — trend-day cohort recovery vs range-day accuracy hold; >2pt
      range-day degradation = propose tightening back.
    - Designed events (do NOT "fix"): trend_day_coherence_relief,
      c_tier_trend_day_bypass.
  - **2026-09-01** — Sentinel venue-reference repair + momentum inflight guard + ETF tide calendar age (one operator deploy, 3 defects)
    - **Defect 1 — sentinel reference plane (false quarantines)**: the
      mark-scale sentinel compared each symbol's mark against its candle_buffers
      1m close — but for the 17 tradfi_feed-owned symbols those candles are the
      YAHOO UNDERLYING's plane (SPCX→SPY ~767, USTECH100→QQQ ~716), cross-scale
      by construction against the rebased synthetic perp mark (~141/~29361).
      Yahoo is dark weekends (fail-open = silent) and prints at the US open →
      2026-08-31 13:32 UTC false-quarantined SPCX + USTECH100, blocking all
      stock entries while the venue's own planes agreed (live probe: mark
      142.64 vs venue kline 142.72). Worse, the same Yahoo reference would read
      the REAL 08-22 defect (mark 769 vs trade-plane 140, SPY ~765) as IN-BAND
      — broken in both directions. Fix: `_sentinel_venue_ref_symbol` (Yahoo-
      owned AND not in sodex/aster_kline_assets) routes the reference to
      `_venue_kline_1m_close` (SoDEX REST newest 1m close, fail-open None on
      any error); the existing 180s staleness guard binds both paths. The
      sentinel brain is untouched.
    - **Defect 2 — cascade momentum task race (first double-fill in 1,945
      emits)**: N symbol-level cascade events spawn N `_execute_cascade_momentum`
      tasks; all select the same preferred symbol (BTC→ETH→SOL) and the path
      never writes `_pending_entry_symbols` → 2× BTC long 12:41 UTC 2026-08-31
      ($247 vs $124). Fix: `_cascade_momentum_inflight` set keyed on DIRECTION
      (selection is symbol-agnostic until L4 rank), check-and-set at the head
      BEFORE the first await (asyncio-atomic), `discard` in finally on every
      path, `cascade_momentum_inflight_blocked` telemetry.
    - **Defect 3 — ETF tide weekend staleness (opposed-tide leak)**: SoSoValue
      flow rows stamp the trade date at 00:00 UTC, so Friday's print read 77h
      old Monday 05:24 UTC → spurious >72h abstain → tide veto went dark
      exactly when needed (opposed-tide ETH short leaked, the −$27.42 class).
      Fix: `etf_calendar_adjusted_age` subtracts 24h per non-trading date in
      (last_date, now_date] — weekends + NYSE holiday table 2025-2027; dates
      outside the table count weekdays as TRADING (fail-closed, veto stays
      armed); a week-dead feed still abstains. All consumers (flow_size_mult /
      tide_aligned / flow_poll) read the fixed producer. Kill switch
      ETF_TIDE_CALENDAR_AGE_ENABLED (env, default true; false = raw legacy).
    - Suite 2045P+28x+60xp (+10: 7 calendar-age pins incl. the 77h→29.4h
      Monday-morning pin + stale-feed/holiday/unknown-year fail-closed legs;
      1 momentum-guard wiring pin; 2 sentinel venue-reference pins + 3 kline
      parser tests). Verified live: see entry below post-restart.
    - Designed events (do NOT "fix"): cascade_momentum_inflight_blocked,
      sentinel observations reading venue-kline references for Yahoo-owned
      symbols, ETF tide veto ACTIVE on Monday mornings.
  - **2026-08-30 (latest)** — Mark-scale quarantine + phantom-close firewall (Workstream B) + WPP quantity-delta doctrine (d03b3c7, external audit P0s)
    - **The defect**: SoDEX markPrice served SPCX at pre-rebase scale (769.35)
      while klines/entries served ~140 — a persistent 5.48× split. The 08-28
      `_entry_scale_quarantined` registry compares mark vs the CANDIDATE's own
      price, so campaign-heartbeat candidates priced FROM the bad mark were
      invisible to it (3 unprotected brackets manufactured overnight); the
      mark also fed phantom PnL into close accounting.
    - **`intelligence/mark_scale.py`** (NEW, zero-I/O brain): MarkScaleSentinel
      compares each symbol's mark vs its OWN 1m kline close (the independent
      channel). Band [0.70, 1.43], PERSIST_N=3 consecutive 30s observations
      to arm, HEAL_N=3 to heal, counters reset on regime change, invalid
      inputs fail open without touching state. `_mark_scale_sentinel_loop`
      (30s, supervised) publishes `mark_scale_quarantined:{sym}` via
      param_store TTL 1800s (survives restarts; >900s refresh throttle ≤2
      writes/h/symbol). Stale mark (>90s) or stale/missing kline (>180s) =
      NO observation — off-hours equities and warmup never quarantine.
    - **Entry-side**: all 5 entry paths refuse quarantined symbols
      (entry_blocked_mark_scale, shadow gate mark_scale_quarantine —
      counterfactual unmeasurable on a split plane; records exist for the
      block census with a conservatively-biased read, documented in
      shadow_journal.py). Paths: standard, cascade_momentum,
      cascade_aftermath, campaign_heartbeat, explosive.
    - **Close-side firewall**: `_record_close` zeroes mark-derived PnL on
      quarantined symbols (phantom_close_suppressed with raw_pnl) — the
      close is real, the number is ghost; real PnL reconciles through the
      wallet-balance classifier when the venue heals. Skips: time_stop,
      trailing ratchet, pnl_attribution uPnL leg, ADL score. exchange_close
      path deliberately NOT skipped (position really vanished; firewall
      zeroes the number, tracking still drops).
    - **WPP quantity doctrine (audit P0)**: `_diff_one` classifies on
      QUANTITY delta, not notional — a constant-qty hold through a 10% pump
      emits NOTHING (before: ADDED → live ×1.25 consensus boost on zero
      behavior). Notional decomposes into estimated_trade_notional (|Δqty|×
      event px = behavior; the $10k floor applies here) and mtm_change_usd
      (prev qty × Δprice = revaluation). Events carry qty_delta /
      estimated_trade_notional / mtm_change_usd. Pre-boot journal confirmed
      the defect class: ±$12k notional "flows" on flat-quantity positions.
    - Kill switch MARK_SCALE_QUARANTINE_ENABLED (env, default true; false =
      pre-module bit-for-bit).
    - Verified live (boot 23:16 UTC): 0 pane tracebacks, single process,
      SPCX long 1.33 @ 140.88 + CYS long 47.0 @ 0.8453 re-adopted with
      protective stops, treasury_heartbeat post-boot, 0 loop errors incl.
      mark_scale_sentinel. Sentinel correctly SILENT — SPCX mark read
      ~140.6 = kline scale at boot (split healed/dormant exchange-side);
      organic proof pending the next live split (watchdog watches for
      mark_scale_quarantine_armed). Suite 2035P+28x+60xp (+17).
    - Ops note: operator withdrew $15 pre-restart; unclassified (no clean
      poll) → ~1.7% phantom DD read, below the 3% recovery trigger, washes
      out at next anchor adjust.
    - Designed events (do NOT "fix"): mark_scale_quarantine_armed/healed,
      entry_blocked_mark_scale (all 5 path= values),
      phantom_close_suppressed, mark_scale_sentinel_loop_error, whale
      flow events carrying qty_delta/estimated_trade_notional/mtm_change_usd.
  - **2026-08-30** — Whale evidence stack: WPP position plane + TAC ladder + WAS shadow (2b8508d, operator directive "build test and ship" + 10-point spec audit)
    - **WPP (data/whale_positions.py)** — the DaVinci bypass, live: Aster RPC
      `aster_getBalance` (tapi.asterdex.com) + Hyperliquid clearinghouseState
      polled for the whole registry (same EVM address space, both venues).
      Delta engine emits WhaleMirror-contract flows ingested via
      `WhaleMirror.ingest_flows` (dedup by contract key) — the dark Aster
      inferred leg upgrades to DIRECT without touching mirror doctrines.
      Aged bags silent (Hasbrouck); opened_at_confidence high only on
      observed 0→nonzero; margin/leverage native-only (never derived).
      Verified live: journal carries 0xE1d71a BTC long 44.835 @ $3.5M and
      0xb79C809 BTC long 15.36 @ $1.2M — real mainnet account data.
    - **TAC (intelligence/tide_consensus.py)** — the audit's core directive
      (evidence → distribution → EV → risk, NOT evidence → multiplier):
      bounded placeholder ladder 1.00/1.05/1.15/1.25 replaces the legacy
      ×1.25/×1.5 wallet-count boost, over EFFECTIVE breadth (40% leviathan
      cap + venue-cluster inverse-HHI √ deflation — correlated whales are
      one risk factor). ETF tide amplifies strong consensus or abstains the
      boost when opposed (never vetoes). tide_consensus_enabled=false =
      legacy ladder bit-for-bit. sizing_chain carries tac_rung/tac_breadth.
      Verified live: tide_consensus_verdict BTC short abstain_opposed_tide.
    - **WAS (intelligence/whale_absorption.py)** — SHADOW-ONLY: forced liq
      window (EXPANSION/EXHAUSTION + |z|≥2.5) × whale identity flows × L4
      wall refill × 5-min post-event stabilization (knife check 0.4%).
      TRUE (identity present) vs FOOTPRINT-ONLY classes; absorption_ratio
      and impact_efficiency are FEATURES (no hard thresholds); thesis
      half-life metadata (0-15m full / 15-60m decay / 60-180m reduced /
      >180m stale). Shadow gate "whale_absorption". ZERO live orders until
      graduation (n≥50 AND EV>+0.15R AND CI>0 AND PF>1.15 AND OOS).
    - **Evidence layer (intelligence/whale_evidence.py)** — SignalEvidence
      dataclass; four-confidence GEOMETRIC mean (one zero leg zeroes all);
      EV-from-samples with k=20 shrinkage → None before data (abstain, no
      fake precision). Whale score is a FEATURE VECTOR, not a confidence.
    - Kill switches: tide_consensus_enabled, whale_positions_enabled (data
      plane), whale_absorption_enabled (shadow accrual) — all default True.
    - Verified live (boot 07:29 UTC): 0 pane tracebacks, single process,
      SOL short 1.827 + UNI long 7.0 re-adopted with protective stops,
      treasury_heartbeat post-boot, 0 whale_positions/whale_absorption loop
      errors, whale_positions.jsonl writing real snapshots. Suite
      2013P+28x+60xp (+76).
    - Designed events (do NOT "fix"): tide_consensus_verdict,
      whale_positions_flows_ingested, whale_absorption_candidate,
      whale_mirror_candidate with venue=aster quality=direct (WPP leg),
      shadow records gate=whale_absorption.
  - **2026-08-30** — ETF tide veto on explosive + whale-probe entry paths (53f246c, operator directive "audit aster trade path and ensure it's correctly blocked")
    - **Audit matrix** (6 pre-existing sites OK): cascade momentum :2751
      STRICT, cascade aftermath :3319 STRICT + :3514 ×0.5 haircut, standard
      path :6778 post-Skeptic, aster_swing adds :11570 abstain, probe runner
      conversion :15406 abstain. **Two holes found and wired**: (1) explosive
      executor (long-only MARKET IOC — zero tide check before leverage set)
      → `explosive_blocked reason=etf_tide`; (2) whale probe ENTRY (50x on
      BTC/ETH/SOL only — exactly the symbols with tide data — while only the
      runner abstained) → `whale_probe_blocked reason=etf_tide` before the
      50x leverage set. Both use the established idiom (_etf_flow +
      tide_aligned == "opposed", etf_tide_veto_enabled kill switch, stale
      >72h abstains neutral); alts abstain neutral (no tide data).
    - Verified live (boot 06:17 UTC): 0 pane tracebacks, single process,
      SOL short 1.827 re-adopted with stop 106.849 (order 18953466781),
      pnl_attribution post-boot, SPCX long closed cleanly pre-restart
      (time_stop_loser_momentum_cont_120min −0.016R, journaled). Suite
      1937P+28x+60xp (+2 wiring pins: veto ordered before leverage set).
    - Designed events (do NOT "fix"): explosive_blocked with reason=etf_tide,
      whale_probe_blocked with reason=etf_tide.
  - **2026-08-30** — Size-sync booking: native-fill partial close + dust purge + stop resize (58676c0, operator directive "snip abc" after the SOL 0.11 autopsy)
    - **The incident**: SOL short 1.215 ($128, healthy sizing chain) — native
      merged-TP (TP2/TP3 dust-merged under the $80 floor into TP1) filled
      1.214 @ 105.13 at 01:08 (+$0.41 realized, exchange-verified). The
      reconciliation silent-adopt never journaled the win (beliefs layer
      blind), software-TP looped close failures on the unclosable 0.001
      ($0.11 — the number the operator saw on the UI) for 77min, and a
      1.215-sized native stop sat on the dust position.
    - **classify_size_sync** (pure, module-level): every tracked-vs-exchange
      divergence routes to none / grow (silent adopt, legacy bit-for-bit) /
      shrink_silent (no mark or entry=0 — legacy adopt) / shrink_book
      (_record_partial_close the closed fraction + resize the resting native
      stop to the synced size) / shrink_purge (sub-$10 SoDEX remnant —
      partial booked, _record_close purges dust AND cancels the oversize
      stop via _schedule_cancel_resting; Aster remnants stay book —
      closePosition has no notional floor).
    - **Ops folded in**: two stale SOL stops cancelled live pre-restart
      (18908233932 @1.215 + 18933186143 @0.913); the 0.001 dust was absorbed
      by the designed one-way-netting re-entry (03:34 cascade_momentum
      $192 → 1.827 tracked). SOL step is 0.001 (sodex_client:138) — the
      sub-STEP purge in the TP loop can never fire for SOL dust; the
      sub-NOTIONAL purge at the sync site is the catch.
    - **Leverage question answered with journal data** (operator: "all trades
      10x"): ladder intact — 08-29 SPCX 8x COIL (TREND base), HYPE 7x FLOW
      (SCALP 6 + personality 1); the 10x skew is cascade_momentum forcing
      TREND+2 by design, and momentum has been the dominant executor.
    - Verified live (boot 03:49 UTC): 0 pane tracebacks, single process,
      SPCX long 1.33 + SOL short 1.827 re-adopted with fresh stops
      (106.849 / 138.6018), treasury heartbeat managing both, 0 post-boot
      loop errors. Suite 1935P+28x+60xp (+10 test_size_sync_booking).
    - Designed events (do NOT "fix"): position_size_synced with verdict=,
      partial_close_recorded with reason exchange_fill_adopted,
      sync_dust_purged, sync_stop_resized / sync_stop_resize_failed.
  - **2026-08-29 (latest)** — Venue-aware dynamic floor + aster conviction base 0.75 (9aaf890, operator directive "9usd is not efficient margin use... that 80 usd cap is a bug it should be dynamic and grow with account")
    - **HYPE sizing-chain autopsy**: sizing_chain $421 → risk-parity $180 →
      Nietzsche basket cap 0.35 × aster ladder base (sleeve/2 = $179.66) =
      $62.88 BINDING → 0.75 HYPE @ 7x = **$9 margin (2.5% sleeve util)**.
      Two structural defects: (1) the $80 SoDEX floor sat mid-chain and was
      venue-wrong on Aster ($1 exchange min) — UNI long passed every gate,
      basket cap shrank it to $69.06, nietzsche_min_notional_fail killed it
      UNSCORED; (2) ladder 1.0-conviction base hardcoded cap/2.
    - **Floor**: `_venue_min_notional` = max(venue_min, sleeve × 2%) — aster
      min $3 (3 bracket legs × $1), SoDEX $80 unchanged at current book,
      grows past $4k ("grows with account"). Wired at all 4 consumers:
      Nietzsche call site, build_candidate SoDEX init, aster ladder,
      Kelly branch. Kill switch FLOOR_VENUE_AWARE_ENABLED (env, default
      true; false = flat $80 legacy bit-for-bit).
    - **Ladder**: `aster_conviction_base_frac` 0.75 (was cap/2) — +50%
      standard aster size (HYPE-class fill $62.5 → ~$94 notional); 2.0
      conviction still hits the cap, never exceeds (Vince). 0.5 = legacy.
    - **Observability** (kills the silent-multiplier gap): nietzsche_output
      gains notional_usd + floor_used; nietzsche_min_notional_fail gains
      direction + notional_usd + actual floor, shadow-registered as gate
      `min_notional` (counterfactually scored from birth); bracket_placed
      gains size + notional_usd.
    - Verified live (boot 17:50 UTC): 0 pane tracebacks, single process,
      both venues FLAT pre-restart (exchange APIs — HYPE closed ~breakeven
      pre-deploy), pnl_attribution post-boot, sizing_chains flowing (SPCX
      campaign path), 0 post-boot loop errors. Suite 1925P+28x+60xp (+19:
      18 test_venue_floor + legacy-ladder equivalence pin; the Fix B conv1
      pin re-encoded for the 0.75 doctrine with justification).
    - Designed events (do NOT "fix"): nietzsche_output with floor_used,
      bracket_placed with size/notional_usd, shadow records gate
      min_notional.
  - **2026-08-29** — Beliefs-layer repair: phantom filter + direction conditioning + skeptic decay (71c97ad + c375d42, operator directive "ultrathink and wire this in with proper engineering")
    - **The corruption (3 layers, proven from production data)**: (1) phantom
      SPCX closes — bimodal census: 561 real closes ALL <$5 pnl vs 4 unique
      ghosts ALL >$100 (+$1,576 fake, 807 cross-file dupes made it look like
      64); the 08-24 date-bound purge caught the personality stats but the
      journal read-path stayed exposed. (2) Direction blindness — ETH longs
      19 @ 100% WR pooled with shorts 86 @ 17% WR into ONE belief that
      throttled both (symbol_edge pooled ETH at 0.50×). (3) Regime-window
      contamination — rally-week shadow records voting at full weight weeks
      later in skeptic base rates.
    - **Repair**: `is_phantom_record` generalized to ANY-date SPCX |pnl|>$100
      (the $100 threshold separates the bimodal clusters exactly), moved to
      trade_journal, filtered at `get_closed()` read-path (journals permanent,
      rule #14); `get_symbol_edge(symbol, journal, direction=)` — fail-OPEN
      to 1.0 on thin same-direction sample, never falls back to the poisoned
      pool; `skeptic.base_rate(direction=)` + recency decay 0.5^(age/14d)
      with weighted shrinkage blend and effective-n for VETO_MIN_N. All 7
      call sites wired (5 symbol_edge incl. time-stop hold-bias via position
      side; 2 skeptic).
    - **Kill switches** (False = legacy bit-for-bit): JOURNAL_PHANTOM_FILTER_
      ENABLED, SYMBOL_EDGE_DIRECTION_ENABLED, SKEPTIC_DIRECTION_ENABLED,
      SKEPTIC_DECAY_HALFLIFE_DAYS (0 = decay off).
    - **tools/beliefs_audit.py** (verification-before-activation, run on
      server pre-restart): phantom census + non-SPCX large-pnl suspects,
      per-symbol pooled-vs-split edge diff, skeptic 4-config veto flips,
      agent winrates stored vs phantom-filtered recompute →
      logs/beliefs_audit.json. Live diff: ETH long freed 0.50×→1.00× (short
      stays 0.50×), BTC long 0.90→1.00, SPCX short freed (stocks covered),
      XAUT short freed, CL-USD short veto FLIPS off (0.29→0.37 dir+decay).
    - **Agent-drawdown sizing audit (operator question)**: `_win_rate_band`
      has a hard 25% floor — personality stats cap but never block; k=20
      shrinkage toward 0.5 protects small-n; only AFTERMATH was phantom-
      corrupted (repaired 08-24). Kingdom bets verified clean (live signal
      registrations, no phantom-driven chancellor blocks).
    - Verified live (boot 16:43 UTC): 0 pane tracebacks, single process,
      both venues FLAT pre-restart (exchange APIs), performance_restored
      phantoms_skipped=4 dupes_skipped=807, config_sizing 600/750, main loop
      processing signals post-boot, 0 post-boot loop errors. Suite
      1906P+28x+60xp (+17 new pins; 2 stale date-bound phantom pins
      re-encoded with justification).
    - Designed events (do NOT "fix"): symbol_edge_applied with dir= in
      reason, skeptic_base_rate with decay-shrunk n, performance_restored
      phantoms_skipped ≥ 0.
  - **2026-08-29** — Recovery trend-day exemption + gate-economics cadence (862b251 + gate tool, operator directives)
    - **Refused-trades audit** (14,075 shadow-scored refusals): gate stack net
      +3,205% (defense works) — but recovery_skip netted **-912%** (n=1321:
      avoided +305% over 1,121 saved losers ≈0.27%/trade vs missed +1,217%
      over 200 missed winners ≈6%/trade) and **199/200 missed winners were
      trend-day-aligned** (VELVET +84%, TRUMP +46%, ZEC +44%). Disposition-
      effect geometry: the 5.6 recovery floor sold the right tail to avoid
      the chop. Dollar estimate at current sizing: ~$200-400 over 3 weeks.
    - **Exemption (862b251)**: `recovery_trend_exempt` in day_type_classifier
      — aligned `_trend_day_verdict` waives the recovery coherence floor ONLY;
      the 0.5× size cap and 0.8 TP factor still bind (half-size participation,
      not offense). counter/unknown fail closed. Kill switch
      RECOVERY_TREND_DAY_EXEMPT_ENABLED (default true); throttled
      recovery_trend_day_exempted event (300s/symbol).
    - **Gate-economics cadence (operator directive)**: tools/gate_economics.py
      (stdlib, standalone) — 3d/7d/all gate-value rollups from
      shadow_scored.jsonl → logs/gate_economics_{window}.json + CSV
      spreadsheets + history jsonl; recalibration flags (n≥30 both windows,
      net<0 both, ≥2× tail asymmetry; disable_candidate on <60% accuracy).
      Watchdog runs it on a 3d/7d cadence; recalibration authority bounded
      per prompt.md (single bounded constant, one/gate/72h, MUST-NOT outranks).
    - Verified live (boot 11:37 UTC): 0 pane tracebacks, single process,
      both venues FLAT pre-restart (exchange APIs), pnl_attribution flowing,
      sizing 600/750, zero post-boot loop errors. Suite 1889P+28x+60xp (+17).
    - Designed events (do NOT "fix"): recovery_trend_day_exempted.
  - **2026-08-29 (late)** — ETF tide veto: opposed-tide entries blocked on journal evidence (85b81df, operator directive "finish this fix and redeploy")
    - **The evidence** (journal × SoSoValue backfill, 251 majors trades,
      07-30→08-28): aligned-tide entries 11/11 (+$8.52); neutral 47% WR
      (-$44.95); OPPOSED 27% WR / avg -$0.26 (n=110, -$28.36 — ETH
      momentum_cont shorts into +$488-607M 3d inflows were the leak).
      Counterfactual "skip opposed": +$28.36 (~4%/mo from one filter).
    - Chan/Thorp: a negative-expectancy class gets size ZERO (same doctrine
      as base_rate_veto). Standard path: veto post-Skeptic, Hugo-aligned
      trend days downgrade to the trend_offensive discount (daily-lagged
      tide is regime-stale — trend_offensive_tide_veto_downgraded).
      Cascade momentum + aftermath guard loops: STRICT veto, no overrides;
      the aftermath ×0.5 haircut stays as the degradation ladder when the
      veto is off. Shadow gate "etf_tide" — the veto's own cost is scored
      from birth. Kill switch etf_tide_veto_enabled (default true).
    - **Watchdog handover (operator directives)**: one-week control trial
      as co-founder/quant/optimizer via k3; writable memory
      (~/aria_watchdog/memory/: mission/canon/handover/economics +
      MEMORY.md); Telegram reporting @Portfolioriabot (token in server
      ~/aria_watchdog/telegram.env chmod 600 — reports + quick questions
      ONLY, never a control channel); mission = profitability first,
      $500k-by-2026-12-20 north star on $500/mo deposits (honest math in
      mission.md — the ladder binds, not the star); prop-firm purchase is
      OPERATOR-ONLY (watchdog prepares evidence, never buys); polymath
      canon weekly book loop. prompt.md amended (bak-20260829-handover).
    - Verified live (boot 10:35 UTC): 0 pane tracebacks, single process,
      both venues FLAT pre-restart (exchange APIs), pnl_attribution
      post-boot, tide tilt live (ETH short ×0.9 vs +$529M, age 32.9h),
      0 veto fires yet (correct — few post-boot majors signals). Suite
      1872P+28x+60xp (+2 wiring pins).
  - **2026-08-29 (eve)** — SoSoValue ETF-flow tide gauge: sizing tilt + duration-class gates + Chancellor poll (f12e853, operator directives: touches all points, sharper offense, watchdog first-class consumer)
    - **data/sosovalue_feed.py** (NEW, data department): supervised daily
      fetcher — `/etfs/summary-history` BTC/ETH/SOL in the 06/22 UTC windows
      (≤6 calls/day) + `/macro/events` once daily (1 call) ≈ 2.7% of the
      10k/mo demo budget with the 2-call/day LLM reserve. Atomic cache
      (logs/sosovalue_flows.json + sosovalue_macro.json) + append-only
      history; one-bad-line doctrine. Pure brains: flow_verdict (last/3d
      sum/signed streak/net assets), flow_size_mult (bounded ±10%,
      $150M 3d materiality, staleness decay 36h → abstain 72h — the
      professional dead-feed fallback), tide_aligned, flow_poll
      (flow×price divergence quadrants: accumulation/distribution/
      confirmed_risk_on/off), macro_due_today.
    - **Live consumers** (all bounded, all shadow-scored, kill switches
      sosovalue_enabled / etf_flow_sizing_enabled /
      etf_aftermath_haircut_enabled — false = pre-module bit-for-bit):
      sizing-chain ±10% tide tilt on the majors STACKING with the whale
      boost (etf_flow_size_tilt; sizing_chain carries etf_3d/streak/mult);
      cascade-aftermath opposed-tide ×0.5 haircut; whale-probe runner
      conversion abstains on opposed tide (long-duration margin is never
      committed against the institutional tide — the margin-efficiency
      doctrine); aster_swing pyramid adds same abstain; Chancellor
      veto/clamp events carry flow_posture (telemetry ONLY — engine
      untouched, rule #2).
    - **Shadow journal**: every record now carries etf_3d / etf_streak /
      etf_age_h / macro_today cohort context — gate accuracy slices by
      flow regime from birth (the self-tuning rail: cohort expectancy →
      digest → watchdog proposals with n + effect size; nothing
      auto-retunes).
    - **Watchdog plane**: tools/soso_snapshot.py (one fetcher, many
      readers — serves the cached snapshot every cycle, spends API only
      on >30h stale top-up when the bot is down); prompt.md amended
      (bak-20260829-sosovalue): deviation-detection mandate (ARIA acting
      against the tide without hedge reason = flag), feed-health watch,
      designed-events list.
    - Verified live (boot 08:31 UTC): 0 pane tracebacks, single process
      (PID 442811), both venues FLAT pre-restart (exchange APIs),
      pnl_attribution flowing, deploy seed (4 calls) confirmed live data:
      BTC 3d +$272.6M (last −$201.8M Friday), ETH 3d +$529.0M streak +5,
      SOL below materiality (neutral). First bot-owned fetch 22:00 UTC;
      macro calendar lands 06:00 UTC 08-30 — dark until then is the
      designed fail-closed abstain. Suite 1867P+28x+60xp (+23).
    - Not built (proposal class): market-overview endpoint (404 on this
      plan), crypto-stocks module (universe overlap research first),
      macro-calendar → calendar-gate enrichment (measure CPI-day trading
      first), eviction tie-break by tide (shadow first).
  - **2026-08-29 (pm)** — Aster-wiring audit fixes: leverage cache + probe fail-closed + aftermath quarantine (7fce3c0, 2-agent audit, operator directive)
    - **CRITICAL (never fired live)**: `_leverage_set` was membership-only —
      `update_leverage_with_fallback` short-circuited forever after first set.
      The whale probe would have sized for 50x while the exchange sat at 10x
      (5× margin usage), and the finally-restore was a no-op. Cache now maps
      symbol→confirmed value; short-circuit only when target == cached;
      fallback chain records the ACTUAL leverage. 2 pins in
      test_aster_client.TestLeverageCache.
    - **Probe stop fail-closed**: native stop rejection on a 50x probe now
      retries 3× then closes at market and stands down (the 60s monitor tick
      cannot guard that leverage class). whale_probe_stop_failed /
      whale_probe_emergency_close_failed (P0) events.
    - **Aftermath scale-quarantine asymmetry**: cascade aftermath symbol
      filter skipped `_entry_scale_quarantined` (momentum had it) — binds
      both executors now.
    - Cascade audit findings (reported, NOT changed — doctrine calls):
      soft WR-recovery does not gate the cascade fast paths (only the
      standard-path aftermath prime suppresses); risk-parity does not bind
      cascades (design); explosive path honors none of the 4 re-entry
      registries (Workstream C still unbuilt — unified reentry guard).
    - Watchdog prompt amended (bak-20260829-cascade): CASCADE-PATH CRITICAL
      AUDIT — guard-chain integrity, fastpath journaling, venue symmetry,
      sizing bounds, recovery doctrine census, leverage integrity.
    - **Aster leaderboard is now AUTH-GATED** (research): the public bapi
      campaign endpoint still answers but empty (deliberate darkening);
      `/bapi/futures/v1/private/campaign/trade/pro/leaderboard` exists and
      401s without a web-session JWT. fapi v3 EIP-712 signature does NOT
      unlock it. Options: operator manual relay (live), SIWE-login
      automation (untested), bridge-deposit on-chain leg (buildable).
    - Verified live (boot 07:44 UTC): 0 tracebacks, single process, flat
      book pre-restart, pnl_attribution flowing, sizing 600/750. Suite
      1844P+28x+60xp (+2).
  - **2026-08-29 (am)** — env-sizing-override cleanup + probe margin fix (2d4fd4e, watchdog proposal accepted)
    - Watchdog cycle-2 key finding: server `.env` (mtime 2026-08-15) carried
      BASE_TRADE_USD=200 / MIN_TRADE_USD=80 / MAX_TRADE_USD=300 /
      MIN_TRADE_NOTIONAL_USD=80 — pydantic env>code binding silently killed
      the 0e7e455 3× step-up on the SoDEX path since 08-24 (the "verified
      live" boot only exercised the Aster path). 4 lines commented out in
      server .env (backup /tmp/.env.bak-20260829-sizing); code values now
      bind: config_sizing_loaded base=600/max=750 verified post-boot.
      Issue #17 class — second occurrence (.env = secrets, not config).
    - whale_probe_margin_pct 0.05 → 0.10 (4277007 documented 10% of aster
      sleeve ≈ $30 on the $600 book; knob landed at 0.05 — one-line fix to
      the operator-approved value; floor $15/cap $50 unchanged).
    - Verified live (boot 06:27 UTC): 0 pane tracebacks, single process,
      both venues FLAT pre-restart (exchange APIs), config_sizing_loaded
      600/750, pnl_attribution flowing. Suite 1842P+28x+60xp.
  - **2026-08-29** — Deploy 5: whale-mirror subsystem LIVE (4277007, operator directives: live day one, size differentiator, 110% runner, pyramid+conviction wiring)
    - **data/whale_feed.py** (NEW): SoDEX positions poller (60s, DIRECT leg —
      signed-size diffs, direction certain) + Aster leaderboard poller (300s,
      INFERRED leg — sign(Δpnl) vs sign(Δprice), churn abstains below $50).
      Campaign-dark detection: the pro campaign went dark 2026-08-29 (empty
      all periods) → leg abstains + whale_feed_campaign_dark (never trade a
      dark data plane). Snapshots → logs/whale_snapshots.jsonl (append-only).
    - **intelligence/whale_mirror.py** (NEW, zero-I/O brain): snapshot-diff
      classifier (opened/added/trimmed/closed/flipped; aged bags silent —
      Hasbrouck), Grinold-Kahn consensus (distinct addresses, 30-min window),
      has_direct_flow (the single-boost gate), reversal_flows (O'Hara PIN:
      DIRECT-leg CLOSED/FLIPPED against the held side; FLIPPED carries the
      NEW side), whale_probe_bracket (Thorp/Vince: risk = notional × stop,
      INVARIANT under leverage).
    - **LIVE wires** (all bounded, all shadow-scored from birth): size boost
      ×1.25 single direct / ×1.5 consensus ≥2 AFTER risk-parity in the sizing
      chain (whale_mirror_size_boost, sizing_chain carries whale_n/whale_mult);
      aster_swing pyramid ADD boost (same steps — whale_mirror_pyramid_boost);
      conviction-review thesis support (fresh direct whale agreement = informed
      same-direction signal — kills the 30-min-clock abandons on whale-
      confirmed names; whale_conviction_support_enabled).
    - **50x consensus probe** (n≥2 only, BTC/ETH/SOL only, 1 concurrent, cap
      3/day): margin = 10% aster sleeve (floor $15 cap $50 → ~$30 on the $600
      book, stop risk ≈1.6%), leverage set→entry→RESTORED in finally
      (leverage-race guard — watchdog alerts on stray 50x), native stop 0.6%,
      TP1 0.8% banks half + stop→breakeven, TP2 1.2% → RUNNER conversion
      (bank half, trailing 2.5%, NO time-stop) while consensus alive —
      the 110% mechanism (whales hold weeks at 20-75x); 15-min time-stop
      pre-runner only (Hasbrouck: ignition decays). Runner exits: trail or
      direct-leg whale exit (whale_probe_runner_whale_exit).
    - **Reversal harvest** (exit side): direct-leg whale closing the side we
      hold + ROE ≥1.5% → bank 50% via _close_with_retry + _record_partial_close
      (whale_mirror_reversal_harvest), once per position, venue-aware dust floor.
    - Registry (5 whales, operator-supplied portfolios): 0xb79C80a5…,
      0xE1d71a…(770k BTC/ETH 50x), 0xb79C809…(86k BTC 75x),
      0x4ea29D…(146k ETH 50x — fresh entrant 2026-08-29),
      0xc8F703…(118k ENA 15x +486%) + SoDEX 0xefe127…. Poll set 19 symbols
      (majors + DOGE/TRUMP/NEAR/AKE + liquid alts).
    - Verified live (boot 01:11 UTC): 0 tracebacks, single process, book FLAT
      both venues pre-restart, sizing_chain whale_n/whale_mult live,
      whale_snapshots.jsonl writing, whale_feed_campaign_dark detected (correct
      abstain), 0 whale_mirror_loop_error. Suite 1842P+28x+60xp (+24).
    - Watchdog prompt amended (bak-20260829): whale health + comparative
      review (left-on-table metric, restrategize vs ARIA) + 4-day fix-audit
      settle-checks + silent-gate hunt.
    - Designed events (do NOT "fix"): whale_mirror_candidate, whale_mirror_
      size_boost, whale_mirror_pyramid_boost, whale_probe_fired/_blocked/_tp1/
      _runner_armed/_time_stop/_closed/_cleanup/_runner_whale_exit,
      whale_mirror_reversal_harvest, whale_feed_campaign_dark/_live,
      conviction_decay_deferred with whale_support=true.
    - **Forensic grounding (operator portfolios vs ARIA journal 08-25→29)**:
      whales long majors from 64k BTC/1.9k ETH held +230→+973% ROE through
      −3% days; ARIA same window: 60+ majors trades, median hold ~10 min, max
      win $2.44, shorts churned INTO whale accumulation. The edge gap is the
      HOLD, not the entry — hence runner/harvest/conviction-support wires.
    - Deferred: ValueChain whale leg (brain is venue-agnostic — flows carry
      venue tags; source identification pending); Aster DIRECT positions
      endpoint (operator's portfolio tool sees live positions — if it has an
      API, the Aster leg upgrades from inferred to direct, campaign-
      independent); margin-as-ALM (Aster Multi-Asset Mode BNB 95%/$ASTER 80%
      collateral + 5% fee token — treasury North Star, not built).
  - **2026-08-29** — Deploy 4: day-move provider extraction (6661490, pure refactor)
    - `data/day_move_provider.py` (NEW): ONE measurement plane for
      from-midnight moves — anchored day_move_elapsed, trend_day_move_pct,
      crypto_day_moves (60s memo), dg_symbol_evidence. Injected buffer
      accessors + clocks (zero I/O); owns the midnight-anchor cache (boot seed
      writes through). The 5 pure helpers (day_move_elapsed_anchored,
      sigma_from_closes, vol_ratio_from_volumes, rank_pctile,
      _alt_breadth_vote) moved with it; main re-exports for legacy importers.
      Doctrines/thresholds stay in their owning brains — this measures, never
      decides.
    - main() closures delegate; all ~15 call sites untouched. No kill switch
      (pure refactor) — 9 bit-for-bit pins in tests/test_day_move_provider.py.
    - Verified live (boot 00:09 UTC): 0 tracebacks, single process,
      midnight_anchor_seeded n=0 (correct — fresh day, buffers reach midnight),
      dispersion_hugo_aligned_exempt fired (NEAR long), counter-trend guard
      reading true day moves (-0.28% fresh day). Suite 1818P+28x+60xp (+9).
  - **2026-08-28** — Midnight-anchor day moves + Hugo dispersion exemption + frozen-mark park + zero-entry guard (0196fe3, ultrathink operator directive)
    - **Deploy 0 REFUTED by production data**: the 82.6% stop-rejection rate was
      stale — all 72 "stopPrice is invalid" rejections in the 35-day log occurred
      on 2026-07-25 only; zero since. stop_widened_min_distance (7-21×/day) is
      the prophylactic working. TP first-attempt enforcement stood down (would
      re-introduce the widening deliberately removed 08-22; retry has fired
      zero times in August).
    - **Day-move truncation (the systemic finding)**: CandleBuffer default
      maxlen=200 (data/candle_buffer.py:16) — after 03:20 UTC the true 00:00
      bar falls off and every from-midnight measurement silently read a
      trailing 3.33h window (live: TAO -0.15% measured at 21:46 UTC vs -6.71%
      true, Bybit daily kline). Blinded Hugo's trend-day lock, dispersion
      self-move legs, capacity day_move_aligned, swing FOMO guard. Module-level
      `day_move_elapsed_anchored` caches the true day-open while visible (≤30min
      tolerance) and serves it all UTC day; Bybit daily-kline boot seed
      (midnight_anchor_seeded, n=57 verified) repairs post-03:20 boots.
      Fail-open: no anchor → legacy truncated read.
    - **Hugo-aligned dispersion exemption** (:5046): on a locked trend day the
      beta trade IS the trade — TAO short (coh 5.9, aster-recovery-exempt) was
      vetoed by the range-day "low alt dispersion" doctrine while 496 aligned
      Hugo boosts fired with zero executions. Kill switch
      DISPERSION_HUGO_ALIGNED_EXEMPT_ENABLED; all other gates still apply.
    - **Frozen-mark protective park (operator root cause)**: equity marks freeze
      when the underlying closes; SoDEX validates TP distance against the frozen
      mark → permanent failure (SPCX weekend 07-25/26: 8 fails, TPs naked 15h).
      Failed retries park on a 900s cadence while mark age >15min and place on
      the first fresh mark (96-park ≈24h cap); software guardian owns the
      position meanwhile. Fresh-mark failures still critical-log instantly.
    - **Zero-entry guard** (sodex_client._place_native_stop_order): entry≤0 made
      the short-side stop sign check vacuously pass; place_protective_orders had
      no upstream guard.
    - **Signal-death funnel measured** (15:00-22:35 UTC): 3,565 signal_ready →
      throttle ×1,318 / coherence_tier ×903 / dispersion ×801 → 426 sizing_chain
      → 9 kant_frame → 0 execution_decision. Signal coherence tonight: n=1055,
      mean 3.73, only 9.8% ≥5.6 — the recovery floor blocks ~90% of production.
      Rally graduation = churn machine: 6,237 grants / 6,237 revocations (80%
      "noise"), privilege consumed 154× (2.5%).
    - Verified live (boot 23:37 UTC): 0 pane tracebacks, single process, book
      FLAT both venues (exchange API), midnight_anchor_seeded n=57, 0
      balance_monitor_loop_error post-boot, Hugo trend_day_aligned_boost ×10 in
      3 min, VIRTUAL long refused counter-trend at day_move_pct -4.84 (the
      repaired reading). Suite 1809P+28x+60xp (baseline 1801 + 8 new).
    - Designed events (do NOT "fix"): midnight_anchor_seeded,
      dispersion_hugo_aligned_exempt, protective_orders_parked_frozen_mark,
      protective_orders_park_succeeded / _park_released, zero_entry_guard
      rejections.
  - **2026-08-27** — Phantom-DD netting + venue-decoupled recovery + symbol-local mover doctrine (a9d85fb + 1424fde, operator directive)
    - **Root cause of the recurring "missing money"**: Dayo's repeated SoDEX
      withdrawals (API-credit funding) never classified as external flows — the
      flat-book branch was blocked by structurally-unclosable $0.25 ETH dust,
      and the open-book wb branch permanently missed any withdrawal sharing a
      30s poll window with a close (the wb anchor advanced every poll
      regardless of veto). Withdrawals booked as drawdown → DD latched ~10% →
      recovery (0.5× cap + 5.6 floor) suppressed the book overnight.
    - **Netted classification** (accounting identity Δwb = realized + funding +
      external): `_close_realized_pnl` accumulates alongside
      `_close_event_counter`; `classify_external_flow_netted(wb_delta,
      realized_in_window)` isolates the external leg — a pure-loss window nets
      to ~0 and stays fail-closed. Dust-aware flatness via
      `_has_actionable_position` (notional ≥ venue close min: aster $1 / else
      $10). DD reset consumed 16:40 UTC (peak 709.98, mult 1.0); post-restart
      recovery events: ZERO (was 251 applied + constant skips).
    - **Venue-decoupled recovery** ("a withdrawal on SoDEX should not affect
      trades on Aster"): DD-reason recovery exempt for aster-routed candidates
      (sleeve self-governs via 30% session halt); WR-reason stays global
      (strategy evidence). `_recovery_params_for(symbol)` closure; 4 swaps
      incl. `_hugo_sym_aligned`. Kill switch ASTER_RECOVERY_EXEMPT_ENABLED.
    - **Alt-rally blindness fixed (the systemic finding)**: every participation
      path was gated on market-WIDE conditions while opportunity was
      SYMBOL-LOCAL. Dispersion gate gains the self-move exemption — three
      vol-aware legs, first hit wins: Raschke fast (|1h ret| ≥ 2σ_1h ∧
      vol_ratio ≥ 2), Clenow/Carver vol-z (|day move| ≥ 1.75× elapsed-scaled
      daily σ, Brownian √t), Murphy rank (top decile of the crypto complex) —
      plus Steenbarger participation veto (vol_ratio ≥ 1.5 binds z/rank). All
      doctrine constants in the gate; call site gathers zero-I/O evidence
      (5m-buffer daily σ, 1m base-window σ_1h anti-contamination, 60s-memoized
      complex moves). Kill switch DISPERSION_SELF_MOVE_EXEMPT_ENABLED;
      rejection events carry the evidence bundle for shadow calibration.
      Hugo gains the alt-breadth day-move tiebreak (≥5 crypto alts ≥5%
      same-direction when majors EW reads 0 — BTC +1.7% on a +10% alt day);
      knobs trend_offensive_alt_breadth_enabled/_min/_move_pct.
    - **Fast-path gate hole (watchdog-found, 1424fde)**: direction-loss strike
      lockout never bound the cascade executors (ETH short re-entered 10s
      after direction_loss_block_armed). `_direction_loss_blocked` strict
      version (no overrides — standard path owns those) in both guard loops.
    - **Fast-path journaling**: momentum/aftermath fills journaled post-fill
      with entry_id registered — closes take the primary outcome path instead
      of synthetic orphans (all 6 closes in the window were synthetic).
    - Verified live (boot 17:48 UTC): 0 pane tracebacks, single process, 2
      positions re-adopted, treasury_heartbeat fresh, sizing_chain
      dd_mult_effective 1.0, ZERO recovery events post-boot. Suite
      1796P+28x+60xp (29F baseline cleared) + 75 new/touched.
    - Watchdog prompt amended (bak-20260827): SECOND-CYCLE CONFIRMATION TIER
      (2 consecutive confirmed cycles → autonomous fix, 24h-tier bounds
      unchanged), dust=flat deploy window, standing questions (aster
      participation, leverage-class presence, equity famine, Hugo silence).
    - Designed events (do NOT "fix"): dispersion_self_move_exempt,
      aster_recovery_exempted, trend_offensive_alt_breadth,
      direction_loss_block_active with source=, fastpath_entry_journaled,
      evidence fields on signal_rejected_dispersion_gate.
  - **2026-08-26** — Risk-parity sizing + journal orphan-close repair + Aster margin 80% (operator directive)
    - **Root causes**: (1) the sizing chain sized NOTIONAL — stop distance never
      entered the denominator, so a 0.4% stop and a 3% stop carried ~7x
      different risk at the same size ("all trades size the same"); (2) closes
      for cross-midnight positions vanished from the journal after every
      restart — `journal.load()` reads TODAY's file only, `_open_entry_ids` is
      memory-only, so entry_id pop + in-memory orphan scan both missed and
      `_record_close` logged position_closed but journaled NOTHING (08-26: 5
      log closes, 1 journaled) — Skeptic base rates, personality stats, churn
      flags, and capacity-governor journal_evidence all ate the bias.
    - **Risk-parity resize (Carver/Van Tharp/Thorp/Vince)**: new pure module
      `intelligence/risk_parity.py` — ratio = ref_stop(1%)/actual_stop,
      clamped [0.25, 3.0] (Aronson: bound every new degree of freedom),
      applied once after the correlation cap in the shared sizing chain (both
      venues). A stop at the reference distance is bit-for-bit unchanged;
      tight stops earn notional, wide stops lose it — risk per trade is
      equalized, not notional. Abstains on missing/degenerate stops. All
      existing governors (conviction stack, recovery 0.5x, session, dd, floor-
      resize, post-multiplier cap) still apply multiplicatively around it.
      sizing_chain event gains stop_dist_pct + risk_parity_ratio; resize logs
      risk_parity_resized. Kill switch RISK_PARITY_SIZING_ENABLED (env,
      default true per operator directive); RISK_PARITY_REF_STOP_PCT /
      _MIN_RATIO / _MAX_RATIO envs.
    - **Journal orphan-close repair**: TradeJournal gains
      find_open_entry_in_files (read-only scan of previous 4 day-files; rule
      #14 — source files never mutated), close_already_recorded (120s + pnl-
      matched dedup), record_cross_day_close (tier 1: migrated copy of the
      real entry with close_migrated_from — personality/margin/pnl_r survive;
      tier 2: synthetic orphan_close record from the Position object).
      `_record_close` falls through to it when entry_id + in-memory orphan
      scan both miss; perf/Chancellor/kant feeds run unchanged and now see
      the close. Kill switch JOURNAL_ORPHAN_CLOSE_ENABLED (default true).
    - **Aster margin 0.50 → 0.80** (both aster_margin_pct and
      aster_tradfi_margin_pct, ordering preserved): with stop distance as the
      risk governor, the margin budget is a ceiling — 80% lets tight-stop
      high-conviction trades reach risk-parity size (~$45 margin ≈ 0.7%
      sleeve risk at a 1% stop on the $336 sleeve).
    - Suite 1737P+28x+60xp (baseline + 23 new: test_risk_parity 11,
      test_journal_orphan_close 12).
    - Designed events (do NOT "fix"): risk_parity_resized, sizing_chain with
      stop_dist_pct/risk_parity_ratio, journal_orphan_close_recorded (with
      migrated_from date or null = synthetic), journal_orphan_close_deduped.
  - **2026-08-26 (am)** — FLOW payoff repair: personality TP floor + structure snap + treasury runner (38b2c5c)
    - **Root cause**: generic bracket ladder set TP1 at 1.0-1.5R while FLOW/
      SCOUT/APEX declare rr_min 2.0/2.5/2.0 — the right tail was amputated at
      birth (FLOW payoff 0.56, avg win ≈1.5R). Freeman-Shor: the fix is
      payoff, not win-rate.
    - `intelligence/tp_ladder.py` (pure): floor_ladder_to_rr_min (TP1 ≥ rr_min,
      ladder re-rung upward; None = bit-for-bit when already ≥) +
      swing_levels/structure_target (manual-trader "lines": TP1 snaps to the
      nearest 15m swing level within [rr_min, rr_min+1.5R], 0.1R buffer).
      Spliced post-personality-size in main.py; skips campaign/recovery/
      aftermath/non-directional. Kill switches PERSONALITY_TP_FLOOR_ENABLED,
      STRUCTURE_TP_SNAP_ENABLED (default true).
    - **Treasury runner (the 5R/7R/10R mechanism)**: TP2 banks 75%, 25%
      runner exits only on a 50%-of-peak-ROE trail (treasury_runner_trail);
      runners exempt from re-harvest/runaway/recycle/loss-cut; reconciled
      when the position disappears. Knobs treasury_runner_enabled/_ratio/
      _trail_giveback.
    - Verified live: personality_tp_floored firing (XAUT 4777→4847, TAO x2,
      TRUMP short). Suite 1715P+28x+60xp (+22).
    - Designed events: personality_tp_floored, personality_tp_structure_
      snapped, treasury_runner_trail, TP2 partial exits at 75%.
  - **2026-08-25** — 15% doctrine wiring: treasury-owned exits + alt_season cap 7 (f987ee0 + 0ccef19, operator directive)
    - **f987ee0** raised the treasury threshold stack to 15% (TP1/TP2 15/25,
      runaway 15, small-acct caps 15/25, trail giveback 60% of peak) — the
      4-6% first harvest was the disposition-effect class the Treasury exists
      to repair. **0ccef19** wires the ownership through: `_basket_managed_syms`
      registry written by the treasury loop each tick; `_software_tp_loop` and
      `_dynamic_profit_cap_loop` skip treasury-MANAGED symbols entirely (the
      1.5R software TP had clipped ETH at 4% ROE 07:49 — the early harvest one
      layer down; the BTC close the same morning was a stray pre-restart
      native TP — startup sync recovers stops only, native TPs stay live
      exchange-side. Seam flagged as watchdog proposal candidate).
      Trailing stops still protect independently; unmanaged symbols keep
      every safety-net behavior bit-for-bit.
    - **alt_season_max_positions 3 → 7**: the alt_season clamp was the binding
      cap ("active 3, cap 3" in replacement-eviction events) — the book never
      held more than 3. Now matches max_concurrent_positions.
    - Verified live (boot 15:14 UTC): 0 pane tracebacks, single process,
      SOL short 1.537 + BTC dust short re-adopted with protective stops,
      treasury_heartbeat crypto_beta n=2 tp1=15.0 tp2=22.5, no harvest at
      3-5% ROE (correct idle). Suite 1693P+28x+60xp (baseline restored after
      6 test_treasury pins re-encoded for the 15% stack).
    - Designed events (do NOT "fix"): treasury-managed symbols showing NO
      software_tp / dynamic_profit_cap closes below 15% ROE.
  - **2026-08-24 (pm)** — SoDEX kline ownership for SILVER/COPPER (0e6b4cb) + 3× capital step-up (0e7e455, operator directive)
    - **Metals unblocked (0e6b4cb)**: Yahoo futures 1m lags ~10 min structurally
      → the interpreter's 90s staleness guard vetoed every SILVER/COPPER signal
      (~60-70/hr all session; same defect class as the 08-18 XAUT/CL fix, but
      neither metal has an Aster listing). New `sodex_kline_assets` config list
      + `tradfi_owns()` redefined as candle WRITER (healthy AND not yielded) —
      the dark-plane pin: naive yield would have had every feed yielding and
      nobody writing. SoDEX gate also yields aster-kline symbols (no AsterFeed
      race). SoDEX REST seeds 55 bars at boot (zero effective warmup); tradfi
      keeps polling Yahoo for the basis-divergence guard (health unaffected).
      Verified live (boot 16:40 UTC): 0 tracebacks, SPCX re-adopted with
      protective stop, SILVER/COPPER seeded 55 each, zero stale_data for
      either since. Suite 1693P+28x+60xp (+9 test_sodex_kline_ownership).
    - **3× capital step-up (0e7e455)**: base_trade_usd 200→600, max_trade_usd/
      max_notional_usd 250→750, aster_margin_pct 0.25→0.50,
      aster_tradfi_margin_pct 0.40→0.50 (tradfi ≥ base ordering preserved).
      ~$102 typical / $150 max margin per trade ≈ 13-20% of a $763 book;
      Chancellor 60% total exposure ceiling unchanged; aftermath cascade cap
      (base × 1.5) auto-scales to $900; balance safety cap ($1,144) stays
      non-binding. Verified live: post-boot sizing_chain BCH $338.50 notional
      (old ceiling was $250), execution approved and filled.
    - Watchdog prompt.md gained WATCH ITEMS for both deploys (metals
      stale_data must stay zero; per-trade loss >$15 or book margin >40% =
      alert) + sodex_kline_assets added to the MUST-NOT universe list
      (backup prompt.md.bak-20260824).
    - Designed events (do NOT "fix"): sodex_historical_loaded for
      SILVER/COPPER at every boot; sizing_chain notional up to $750.
  - **2026-08-24** — Win-rate shrinkage on cascade caps + phantom-purge of personality stats (5dba8be)
    - **F1 — sizing integrity**: `_win_rate_band` gains optional `n_trades` with
      empirical-Bayes shrinkage (k=20, same doctrine as the Skeptic base rate).
      Root cause: APEX at 0W/1L (one −$0.44 loss) raw-banded at the 0.25 floor
      and capped every cascade entry at 25% of venue equity (BTC cascade
      executed $49 vs ~$200 uncapped). n=1 now shrinks to ≈0.476 → 0.75 band;
      large-n personalities barely move. Both cascade call sites (APEX momentum
      main.py:~2749, AFTERMATH ~3317) pass journal n + log `win_rate_n`.
      Standard path untouched — Skeptic base rate is already k=20-shrunk
      (n=None = legacy bit-for-bit). Venue-agnostic: personality stats are
      global and the cap wraps cascade entries on BOTH SoDEX and Aster.
    - **F2 — phantom purge**: `is_phantom_record` (SPCX-USD 2026-08-21/22,
      |pnl|>$100) filters the four scale-mismatch ghost closes (+$1,578 fake
      AFTERMATH pnl) out of derived stats; journals permanent (rule #14),
      eafedde already blocks new ghosts at the triggers. Purge ran live:
      AFTERMATH 17W/22L +$1,576.73 → 14W/21L −$1.07 (backup
      agent_winrates.json.bak-phantom-purge-20260824).
    - **Bonus defect killed**: `restore_from_journal` now dedups rolling-window
      day-files by (entry_id, closed_at_ms) — every trade was being counted
      2-4× (414 dupes skipped at first boot post-fix).
    - Verified live (boot 09:00 UTC): 0 pane tracebacks, single process,
      ETH+XAUT re-adopted with stops, `performance_restored` dupes_skipped=414
      phantoms_skipped=4, `agent_winrates_loaded` shows clean AFTERMATH 14/21.
      Suite 1684P+29x+59xp (baseline + 20 new test_winrate_shrinkage pins).
    - Note: VM pytest run blocked by pre-existing eth_typing/web3 import
      break in conftest on the 3.11 venv (unrelated test files fail
      identically) — fix in the evening session.
  - **2026-08-23 (am)** — Hugo trend-offensive engine + recovery gate (1d54680/6bfc6ec/6dbe271)
    - `intelligence/trend_offensive.py` (Hugo, pure brain): on a locked BTC
      trend day (day-move ≥3%), aligned symbols earn offensive modifiers
      (coherence boost, size, strike-gate relief) — the pyramid-into-strength
      doctrine. 7 consumer reads spliced in main.py.
    - Recovery gate (6dbe271): `_hugo_sym_aligned` returns False while
      `_adaptive_calibrator.get_recovery_params()` is truthy — capital
      preservation outranks graduation; fail-closed on calibrator error.
      All 8 Hugo consumers suppress in recovery via the single gate.
    - Verified live (boot 11:43 UTC): new PID, 0 tracebacks, 0
      trend_offensive_loop_error; 0 Hugo activations expected (BTC day moves
      <3% threshold). Designed events: trend_offensive_* loop telemetry.
  - **2026-08-23 (pm)** — Capacity governor + mover radar + Aster maker-first (ddf58e4, operator directive)
    - **HYPE/MUBARAK = one failure class, two pipes**: HYPE +41%/7d fired
      1011 signal_ready but the per-symbol daily cap (4/day, a churn guard
      from the ETH 35-trades-in-5-days episode) choked it by 02:54 UTC —
      403 blocks, none shadow-scored, invisible to every report. MUBARAK
      was the same miss one pipe upstream (silence). Root doctrine error:
      capacity was allocated by trade COUNT; risk doctrine allocates by RISK.
    - **`intelligence/capacity_governor.py`** (pure brain): evidence legs
      exempt trend participation from the count cap — graduated, Hugo-aligned,
      day_move_aligned (symbol's OWN day move ≥3% in signal direction; no BTC
      dependency, no graduation-slot contention — the legs that would NOT have
      saved HYPE are no longer the only legs), mover_relief (radar-armed
      TTL param), journal_evidence (the shadow journal's measured per-symbol
      cap accuracy, n≥10, accuracy ≤0.35 — the journal feeding the entry path
      LIVE, an engine not a library). Steenbarger churn signature: same-day
      direction flip kills the soft legs. Carver R-budget: ALL legs bounded
      by per-symbol daily stop-risk (1% of book, daily_symbol_risk_budget_pct).
      Recovery suppresses everything. 7-book grounding in module docstring
      (Livermore/Taleb/Carver/Thorp/Raschke/Steenbarger/Aronson).
    - **`intelligence/mover_radar.py`** + supervised loop: the cross-pipe
      missed-move detector — PUBLIC Bybit 24h ticker moves (feed-independent;
      a dead internal feed cannot blind it) crossed with participation
      (trades/signals today). blocked class arms mover_relief:{symbol} (TTL
      1h, R-budgeted); silent class warns only — fail-CLOSED, never
      auto-trades a dark data plane.
    - **Shadow journal**: daily_trade_cap_reached registered (gate daily_cap,
      counterfactually scored from birth — the 403 HYPE blocks would have
      indicted the cap within days); gate_symbol_verdict() live readout.
    - **Graduation slots 1→2 per direction** (rally_max_graduated_per_direction;
      slot_taken ×141 during HYPE). DailyTradeTracker: per-symbol direction
      mix + consumed 1R (risk_usd at record_open).
    - **Aster maker-first entries** (the −15.5bps systematic taker tax):
      GTX at the touch from the live L4 book, 8s fill window
      (aster_maker_timeout_s), cancel + fill-race adopt + ONE taker retry;
      no_taker_fallback fail-closed. Selector rule 4; coherence ≥7.5 stays
      market. Digest size_chain flag now per-venue (combined-balance
      reference false-alarmed $65 median on $754; Aster median ≈35% of its
      OWN $188 sleeve — Vince doctrine, healthy).
    - Verified live (boot 14:08 UTC): 0 pane tracebacks, single process,
      aster 52/0, ETH+SOL longs re-adopted with protective stops,
      treasury_heartbeat fresh, radar FIRED first pass (TRUMP +13.1% silent;
      AAVE/CYS/ZEC +11-12% blocked, relief armed). Suite 1664P+29x+59xp.
    - Kill switches: DAILY_CAP_DAY_MOVE_EXEMPT_ENABLED,
      DAILY_CAP_JOURNAL_EVIDENCE_ENABLED, MOVER_RADAR_ENABLED,
      ASTER_MAKER_FIRST_ENABLED, rally_max_graduated_per_direction=1.
    - Designed events (do NOT "fix"): daily_trade_cap_exempted (reason ∈
      graduated/hugo_aligned/day_move_aligned/mover_relief/journal_evidence),
      daily_trade_cap_reached with direction+reason (shadow gate daily_cap),
      mover_radar_blocked, mover_radar_silent,
      aster_maker_entry_unfilled_taker_fallback, aster_maker_entry_unfilled,
      rally_graduation_slot_taken with slots_used/max_slots.

  - **2026-08-22 (eve)** — Mark-entry scale guard + Kant Gate-8 daily-pnl feed (eafedde)
    - **SPCX phantom (+$792/+$799 journaled, balance untouched)**: SoDEX
      markPrice served the pre-rebase scale (765.72) while klines/entries
      served ~135 — a PERSISTENT 5.66x split, not a tick jump, so the
      discontinuity quarantine never armed. software_tp "won" instantly
      against the entry-scale ladder; phantom flowed into chancellor
      daily-realized (5% daily-loss gate disarmed until day roll).
    - `_mark_entry_scale_ok`: close triggers skip a position whose mark
      diverges >30% from its OWN entry (knob mark_entry_scale_guard_pct).
      Spliced at all 5 mark-driven close triggers: software stop, software
      TP, treasury ledger, conviction review, coherence decay. Fail-closed:
      position kept, mark_entry_scale_mismatch logged.
    - **Kant Gate-8 was blind since birth**: risk_engine.daily_pnl existed
      but was never fed (gate reason daily_pnl:0.00 all day) — 5% daily-loss
      breaker + 10%/48h weekly pause never could fire. record_close(pnl,
      day) with UTC day roll, wired in _record_close.
    - Verified live (boot 19:34 UTC): 0 tracebacks, single process, 3 shorts
      re-adopted (BTC 7x protective stop queued), treasury heartbeats fresh.
      Suite 1621P+29x+59xp. Restart also re-armed the chancellor gate
      (in-memory accumulator resets at boot).
    - Designed events (do NOT "fix"): mark_entry_scale_mismatch.
  - **2026-08-22 (morning)** — Distracted-mode deadlock fix + IS sampler cadence (f1833a0 + 4ebfb92)
    - **Root cause of the missed TRUMP/alt rally**: the meta-cognition dust
      census counted STRUCTURALLY UNCLOSABLE dust (close notional below the
      venue minimum — SoDEX $10 / Aster $1). BTC 1e-05 ($0.77) → dust_ratio
      0.5-1.0 → meta_block_entries re-armed every 30-min pulse from 05:26;
      291 TRUMP signal_ready blocked ×144. No purge exists in the pulse, and
      the block prevents the designed cure (same-symbol re-entry netting).
    - Fix: `_actionable_dust_ratio` counts only dust ARIA can close (notional
      ≥ venue close minimum). Census-only — zero sizing/routing impact.
    - Also in 4ebfb92: Hasbrouck IS sampler 5s→1s (5s cadence is
      unidentifiable — lead-lag is sub-5s, Cholesky bounds spanned [0,1]);
      deque 720→3600, estimate floor 900; lppl_conf row forwarded onto the
      compression watchlist.
    - Verified live (boot 09:04 UTC): 0 pane tracebacks, single process,
      meta_cognition_pulse mode=focused dust_ratio=0.0 WITH the BTC dust
      still on the book (the pin), 0 meta_reflex_entry_blocked post-boot,
      149 signal_ready, XAUT longs executing (09:24/09:36). Suite
      1613P+29x+59xp.
    - Designed events (do NOT "fix"): dust_ratio=0.0 while sub-$10 dust
      exists on the book.
  - **2026-08-22 (late night)** — Paper synthesis bundle: LPPL + Hasbrouck IS + YZ/VR + winner-side inversion + aster anchor (ee0686b)
    - **LPPL (Sornette 1996, `intelligence/lppl.py`)**: dragon-king confidence
      by grid (tc, m, ω) + linear lstsq with the Sornette filter conditions
      (B<0, damping ≥1). Wired as an ADDITIVE boost in explosive readiness
      (min(1, base+0.25×conf) at conf ≥0.5) — NOT a 5th precursor (would
      dilute 3/4 candidate scores). metrics["lppl_conf"] on the watchlist.
    - **Hasbrouck IS (1995, `intelligence/price_discovery.py`)**: VAR→VMA
      information share, Cholesky both orderings → bounds + midpoint. New
      `_price_discovery_loop` (5s paired SoDEX/Aster mark sampler on the
      shadow-dual majors, deque cap 720, hourly estimate) →
      `price_discovery_share` log + information_share section in
      venue_comparison.json. Answers "does Aster lead or follow?" with data.
    - **Yang-Zhang + Lo-MacKinlay (`intelligence/volatility.py`)**: the
      conviction-review noise band takes max(ATR15, YZ) — gap risk stops
      misreading as thesis failure; VR(8) path class (5-min memo from 15m
      closes) shortens grace ×0.75 when "mr" (recoveries come fast or not
      at all). path_class on both conviction telemetry events.
    - **Winner-side offensive mirror (Frazzini)**: green beyond the noise
      band + counter verdict + fresh opposite signal → `winner_inversion`
      banks early (the disposition effect cut in the opposite direction);
      hold_winner otherwise. Loser logic untouched.
    - **trim_winner dead wire CLOSED (Freeman-Shor)**: coherence-decay winner
      trim now executes a real 50% partial close (_close_with_retry +
      _record_partial_close, 30-min cooldown, dust-floor guard both halves)
      — was log-only "trailing_stop_will_protect" since 2026-08-16.
    - **Aster book anchor**: 1Hz mark seam closed — entries re-anchor to the
      ≤250ms depth20 L4 mid at all 3 bracket call sites
      (`aster_entry_anchored` with delta_bps). Fail-open to the mark; SoDEX
      untouched.
    - **Digest**: fundamental_law (Grinold-Kahn IC×√breadth, weekly, n≥10)
      + recheck_yield (deferred holds vs abandon pnl by reason, daily).
    - Kill switches (every False = pre-bundle bit-for-bit): LPPL_ENABLED,
      PRICE_DISCOVERY_ENABLED, VOLATILITY_ESTIMATORS_ENABLED,
      CONVICTION_WINNER_INVERSION_ENABLED,
      COHERENCE_DECAY_TRIM_WINNER_ENABLED, ASTER_BOOK_ANCHOR_ENABLED.
    - Verified live (boot 00:55 UTC): zero pane tracebacks, single process,
      aster 52/0, BTC+XAUT re-adopted with stops, startup_sync_complete,
      treasury_heartbeat fresh, zero price_discovery_error, digest writes
      recheck_yield (13 abandons −$9.56 read from history).
    - Suite 1609P+29x+59xp (1571 + 38: 23 synthesis, 10 volatility, 5 IS).
    - Designed events (do NOT "fix"): price_discovery_share,
      aster_entry_anchored, coherence_decay_trimmed, conviction_decay_closed
      with reason winner_inversion, lppl_conf in compression_watchlist.json.
  - **2026-08-22 (night)** — Conviction Review v2: thesis-tested, regime-conditional abandon brain (40b35d6)
    - **The audit that forced it** (12 v1 abandons, 2026-08-21): actual −$8.10
      vs hold-to-stop-or-4h counterfactual **+$2.77** — the exit class had
      ≈−$10.9/day negative expectancy. All 6 costly abandons were trend-aligned
      LONGS (TAO −2.18→+6.37, BTC −0.89→+4.09, XAUT ×2, SOL ×2); all 4 saves
      were shorts. The stops were never the problem (1 of 8 longs would have
      hit its stop in 4h) — the 30-min clock was early, and v2 addresses the
      clock, not the brackets.
    - **`intelligence/conviction_review.py`** (pure brain, zero-I/O, department
      template): (1) **Raschke** — same-direction guardian-passed signal inside
      the grace window = thesis ALIVE → hold (`_last_signal_dir` map written at
      all 3 guardian-passed sites; opposite-direction never counts as support);
      counter verdict + fresh opposite signal + bleeding + age ≥900s = thesis
      INVERSION → abandon early. The v1 "no supporting signal" log claim was
      never tested (`_last_signal_ts` read, never used) — now true telemetry.
      (2) **Lo** — grace = 1800s × `conviction_decay_aligned_grace_mult` (4.0)
      when `_trend_day_verdict` (the aster_swing helper, main.py:2396) returns
      aligned; counter/unknown keep base. SOL 22:31 case pinned in tests.
      (3) **Carver** — bleeding band = max(0.4%, `conviction_atr_noise_mult`
      ×ATR15) — no flat-price cliff at the boundary; ATR from interpreter cache
      → 15m buffer → flat-floor fallback. (4) **Chan** — the multiplier is a
      stand-in until gate_accuracy n≥30 measures recovery half-life. (5) **Van
      Tharp** — every abandon opens a "continue holding" counterfactual shadow
      record carrying the REAL bracket stop (`shadow_journal._commit`
      stop_override + `record_exit_counterfactual`, gate `conviction_decay`) —
      exit efficiency lands in the EXISTING gate_accuracy aggregation, zero new
      measurement machinery.
    - **Debt killed**: unreachable 60-min winner branch (ROE gate excluded all
      winners — removal is behavior-identical); false "no supporting signal"
      telemetry; aster_swing exemption wired (own 8h doctrine).
    - **Defers are observable** (Carver): `conviction_decay_deferred` (throttled
      5min/symbol+reason) only when v1 WOULD have fired (ROE ≤−2%, age >1800s).
    - Kill switches: `CONVICTION_REVIEW_V2_ENABLED=false` = v1 bit-for-bit;
      `CONVICTION_INVERSION_ENABLED=false` kills the accelerator alone.
    - Verified live (boot 23:52 UTC): zero tracebacks, single process, BTC+XAUT
      re-adopted with stops, treasury heartbeats fresh. Suite 1571P+29x+59xp
      (#12 + 32: 28 brain pins, 4 exit-counterfactual).
    - Designed events (do NOT "fix"): conviction_decay_deferred,
      conviction_decay_closed with reason ∈ {signal_absent, thesis_inversion,
      v1_abandon}, shadow records with gate=conviction_decay whose entry is the
      abandon mark (the "hold" counterfactual).
  - **2026-08-22** — ZEC autopsy: aster place_bracket size contract + base-rate expectancy veto (79ff55d)
    - **The ZEC kill shot (−$5.89, 22:11→22:17)**: entered the standard path
      at **10× intended size** with a KNOWN 18.7% base rate. Two stacked
      defects: (1) `aster_client.place_bracket` re-derived `notional =
      equity × margin_pct × lev` and IGNORED `candidate.size` — Fix B
      (8fa1855) laddered the candidate in build_candidate but the venue
      boundary never consumed it, so Kant/Nietzsche (0.124)/WillEngine
      (×0.475 → 0.062) were all discarded and the exchange filled 0.619.
      Every aster bracket entry since the 07:48 boot fired at the raw
      sleeve ceiling regardless of conviction (KAITO/XRP/APT losses same
      class). Fix: candidate size = intent, equity size = ceiling (min),
      floored to step (rounding can never exceed the cap), fail-closed
      `aster_candidate_size_missing`. bybit_client.py:399 carries the same
      pre-Fix-B pattern — venue inactive, flagged, not touched.
      (2) Nietzsche's basket cap shrank the 0.187-WR candidate to 25% and
      fired anyway. Chan/Thorp: negative-expectancy setup class gets size
      ZERO. New `base_rate_veto()` in skeptic.py — veto only when the
      k=20-shrunk blended WR < 60% of the candidate's breakeven WR (from
      its own rr_ratio, default 0.5) with n ≥ 10; spliced at the standard
      path (post-Skeptic, pre-Nietzsche) and the cascade-aftermath guard
      loop. Shadow-scored from birth: `signal_rejected_base_rate` → gate
      `base_rate_veto`. Kill switch BASE_RATE_VETO_ENABLED.
    - Exit fired through `portfolio_loss_cut` (armed by the day's
      conviction_decay losers) 6 min after entry, mark already through the
      bracket stop — the bracket never got to act at 10× size.
    - Verified live (boot 22:49 UTC): zero tracebacks, single process,
      3 positions re-adopted (incl. ETH aftermath long 2525.4),
      startup_sync_complete, heartbeats fresh. Suite 1539P+29x+59xp
      (#12 + 9: 3 bracket contract tests, 6 veto pins).
    - Designed events (do NOT "fix"): signal_rejected_base_rate,
      aster_candidate_size_missing.
  - **2026-08-21 (night)** — Cascade aftermath rotation filter: Murphy blocks, Chan ranks, Aronson measures (6f651b9)
    - **Murphy (weak form)**: in a confirmed rotation (confidence ≥0.6), a
      cascade-aftermath LONG into the LAGGING category is a knife (money is
      leaving it) → blocked `lagging_knife`; a SHORT into the LEADING category
      fades strength → blocked `leading_strength`. Neutral categories pass;
      unknown/low-confidence state abstains = pre-module behavior. Weak form
      only — the strong form (require aligned category) would starve the
      sample at ARIA's trade frequency.
    - **Chan (cross-sectional mean reversion)**: survivors ranked by RESIDUAL
      overshoot — per-symbol cascade move (pre-cascade snapshot → current
      mark) minus its category mean; singleton/uncategorized symbols fall back
      to the all-symbol mean. Ilmanen: beta-reversion (residual ≈ 0 in a
      market-wide cascade) is a valid trade, so Chan RANKS, never blocks.
    - **Aronson**: every block logs `signal_rejected_rotation_filter` → shadow
      gate `rotation_filter` scores it counterfactually from birth; the data
      argues for tightening, not the narrative.
    - Wiring: `aftermath_rotation_verdict` + `residual_overshoots` in
      intelligence/rotation.py (pure, zero-I/O); verdict gate inside the
      `_execute_cascade_aftermath` guard loop; residual re-sort of the
      L4-confirmed list (`cascade_aftermath_residual_ranked`). Kill switch
      CASCADE_ROTATION_FILTER_ENABLED=false = pre-module system bit-for-bit.
    - Verified live (boot 21:53 UTC): zero pane tracebacks, single process,
      BTC/XAUT re-adopted with stops + ETH stop placed, treasury_heartbeat +
      pnl_attribution fresh. Suite 1530P+29x+59xp (#12 + 13 new).
    - Designed events (do NOT "fix"): signal_rejected_rotation_filter,
      cascade_aftermath_residual_ranked.
    - Deferred: momentum-path rotation filter; tightening from weak to strong
      form until rotation_filter shadow data accrues.
  - **2026-08-21 (eve)** — Rotation laggard-catch-up modifier, LIVE sizing (ec641a6, operator directive)
    - Operator overrode the proposed 2-week shadow phase: wire to live sizing
      now. Modifier form only (not a standalone entry): a laggard inside the
      confirmed leading category earns up to **+0.5 coherence** (half the
      graduation privilege). Long-side only — bearish macro bias zeroes it.
    - Book grounding: Murphy (leaders first, same-sector laggards catch up),
      Chan (trade the residual category−asset, only while the sector factor is
      confirmed positive), Clenow (absolute-momentum floor −0.5% keeps falling
      knives out), Ilmanen (intraday reversal edge is small → cap 0.5),
      Aronson (measured from day one — rotation_boost_applied events feed the
      shadow journal counterfactually).
    - Wiring: `intelligence/rotation.py` (pure, zero-I/O) → `MarketContext.
      rotation_boosts` (built once per tick with the regime matrix) →
      coherence **Tier 10**. Fail-closed: confidence <0.6, no leader,
      cat_score ≤0, gap <0.5%, broken trend → no boost. Kill switch
      ROTATION_MODIFIER_ENABLED=false = pre-module system bit-for-bit.
    - Verified live (boot 21:11 UTC): zero tracebacks, 4 positions re-adopted
      with stops (ETH/BTC/SOL/XAUT), treasury heartbeat fresh, modifier firing
      within 4 min — regime alt_season, leading alt_l1, laggards boosted:
      SOL ×12 / AVAX ×11 / XMR ×12 (0.5 cap). Suite 1517P+29x+59xp (#12 + 15).
    - Designed events (do NOT "fix"): rotation_boost_applied.
    - Deferred: short mirror (unfallen leader inside a lagging category) until
      the long side shows journal evidence.
  - **2026-08-21 (pm)** — Silent-failure guards: close confirmation + rebase quarantine + close dedup (f7733d6)
    - **Three phantom-state defect classes** from the session audit: (1) XAUT
      ghost — a successful-but-partial aster position poll booked a phantom
      exchange_close on ONE sighting of absence; the phantom close cancelled
      the live stop and 0.059 XAUT ran naked 9h. `absence_confirmed()` now
      requires 3 straight 5s reconciliation passes of absence before booking;
      presence resets (close_absence_pending designed event). (2) SPCX 5.7x
      synthetic rebase — the rebased mark fired a software stop against the
      pre-rebase entry and journaled a phantom −$649.78 while the balance was
      untouched. `MarkPriceStore` quarantines trigger consumers 60s on a >15%
      single-tick jump (mark_discontinuity_quarantined); software stop AND
      software TP triggers skip quarantined symbols (software_stop_quarantined
      / software_tp_quarantined); reconciliation re-anchors entry/stop/TP1-3/
      size via `rebase_reanchor()` only when the exchange size moved by the
      INVERSE factor (mark_rebase_reanchored) — a real violent move fails the
      inverse-factor check and is never re-based. (3) SOL double-journal —
      exchange_close + external_close raced one fill and booked it twice in
      one second; `close_is_duplicate()` blocks a booking inside the 30s
      `_recently_closed` grace with no live tracked position
      (close_record_deduped); a fresh re-entry inside the window still books.
    - Error-cluster analysis (no fix needed — benign fail-closed races):
      software_stop_close_failed ×6 (ReduceOnly on already-closed), "position
      not found" ×11 (trailing cancel-after-close race), bracket_failed ×4
      (margin race).
    - XAUT ghost resolved: manual breakeven stop placed pre-deploy (aster
      order 658310786 @ 4594.0); at the 20:29 boot the position was ADOPTED
      (startup_position_synced XAUT-USD long + startup_stop_placed) — bot
      now owns it with a managed stop.
    - Verified live (boot 20:29:00 UTC): zero pane tracebacks, BTC long +
      XAUT long re-adopted with stops, startup_sync_complete, pnl_attribution
      + treasury_heartbeat fresh post-boot. Suite 1502P+29x+59xp (#12 + 17
      new test_silent_failure_guards).
    - Designed events (do NOT "fix"): mark_discontinuity_quarantined,
      mark_rebase_reanchored, software_stop_quarantined,
      software_tp_quarantined, close_absence_pending, close_record_deduped.
  - **2026-08-21 (am)** — Bull-run structural bundle (fixes A–E) + 52-symbol Aster universe (8fa1855)
    - **Fix A — close-verify**: `find_residual_qty` venue-shape matrix (normalized
      side, BUY/SELL, int 1/2, signed-size inference) + `_close_verify_flat` 8s
      post-close — flattens residual via `_close_with_retry` WITHOUT a second
      `_record_close` (no double journal entry).
    - **Fix B — aster fixed-fractional sizing** (Tharp/Vince): notional =
      sleeve_equity × aster_margin_pct × lev is the CEILING; conviction ladder
      scales down (1.0 = cap/2, 2.0 = cap). `balance_cap` neutralized for aster
      candidates so the SoDEX 20-30% margin cap cannot crush the 40% doctrine
      (regression pin: conv2 → $406 on $203 sleeve, not $203). Sleeve-equity
      integrity: combined-equity fallbacks at all 3 balance call sites gated
      SoDEX-only (Vince: fraction of the venue's OWN capital). Zero equity and
      sub-$1 base fail CLOSED. Kill switch `aster_standard_path_fixed_fraction`.
    - **Fix C — the MUBARAK-class silence solved**: AsterFeed markPrice
      write-through to shared `mark_price_stores` (aster-routed symbols had no
      store writer → mark_ok=False forever → symbol_ready unreachable, all
      aster symbols dead since launch) + 5000ms freshness margin for
      aster_assets (Horowitz: ≥5× the 1Hz signal; SoDEX keeps 500ms).
    - **Fix D — trend-aware eviction**: counter-trend candidate may not evict
      (`replacement_eviction_blocked_counter_trend`); offensive half (operator
      audit): counter-trend INCUMBENT scores 0.5× in the weakest-scan loop.
    - **Fix E — prune_age_expired contract**: expired symbols kept while HELD,
      dropped once flat (the clear() oscillation fired 8 cycles/60s on 08-20).
    - **Universe 37→52 aster_assets** (operator directive toward 70, tempered by
      cluster families): DOGE + 7 SoDEX→Aster migrations (XRP/1000PEPE/SUI/
      AVAX/LINK/LTC/NEAR — Aster book mechanically better: 0% maker, $1 min
      notional, native trailing) + 8 new (WLD/BOME/ICP/XMR/ORDI/WLFI/LIT/PAXG —
      dual-verified Aster TRADING + ≥$390K 24h vol + Bybit perp path; registered
      in config.assets + ASSET_CONFIG + BYBIT_SYMBOL_MAP + SUPPORTED_ASSETS +
      ASSET_CATEGORIES). Rejected with data: PUMP/NEIRO (no Bybit perp),
      ATOM ($83K/day Aster).
    - Verified live (boot 07:48 UTC): aster_venue_registered 52/0, feed 52,
      3 positions re-adopted (BTC/XAUT startup-sync + ENA via deferred
      protective retry — 2 ReduceOnly rejects raced adoption, retry landed the
      stop), treasury_heartbeat + pnl_attribution fresh, zero pane tracebacks,
      single process. Suite 1485P+29x+59xp (#12 + 23 test_bull_run_bundle).
    - Designed events (do NOT "fix"): close_residual_detected / flattened /
      flatten_failed / close_verify_error, replacement_eviction_blocked_
      counter_trend, build_candidate_aster_no_equity,
      build_candidate_aster_below_exchange_floor.
    - Deferred from the 7-book audit (proposals, NOT built): GTX post-only
      entries, triple-barrier shadow scoring, multi-asset margin (operator
      decision), treasury circuit breaker, staircase trailing widening.
  - **2026-08-21** — Aster swing class + pyramid add, Stage 1+2 (05fe743 + 702421d)
    - **The pyramid carrier on Aster** (operator directive: Aster swings AND
      scalps alts; two-hands doctrine — SoDEX carries majors/tradfi swings,
      Aster grinds alt scalps + runs pyramided swing runners). Zero new entry
      aggression: adds require a banked TP1, size off the BASE (never equity),
      one add ever, floor at combined VWAP breakeven ∓0.4% buffer — a
      pyramided trade cannot turn red beyond the buffer.
    - Stage 2: aftermath entries on aster symbols with trend-day verdict
      "aligned" (new `_trend_day_verdict` helper) tag `trade_type="aster_swing"`
      — no loser time-stop (_TT_CUTOFFS breakout semantics, 8h), native
      trailing loop owns the runner. Unknown verdict stays scalp (fail-safe).
      FOMO guard: no fresh swings at |day move| > 8%; adds tolerate 10%.
      Momentum path never tags — chasing is not swinging.
    - Stage 1: `_aster_swing_loop` (30s, position sub-gather) — post-TP1,
      30-min window, verdict re-check, execution-venue L4 not contradicting
      (depth-5 imbalance ±0.10, spread <25bps — the 8ed4cde book), not
      recovery → MARKET add 0.40×base, exchange-confirmed combined qty, VWAP
      re-anchor, native floor replace (tighten-only). Max 2 attempts;
      standard-path pyramid excluded on swing symbols; residual-order cleanup
      on close. Pure helpers (aster_swing_floor_price, aster_swing_add_gate)
      at module level. Kill switch ASTER_SWING_ENABLED=false.
    - **Ops incident folded in**: 83a84f2 put the bot in a NameError crash
      loop (closure def annotation `-> Optional[float]` evaluated at def
      execution; Optional never imported at module level). My 60s verify
      missed it — boot logs from pre-crash setup code looked healthy, and
      tracebacks go to the tmux pane, NOT aria.log. Watchdog auto-tier fixed
      it live (65c940f). **Corrected verify protocol (mandatory)**: (1) after
      RESTART_OK wait ≥90s (the script's pgrep check at 35s passes a
      deep-boot crasher), (2) `tmux capture-pane -t aria -p | grep -i
      traceback`, (3) confirm a GATHER-LOOP event (treasury_heartbeat /
      pnl_attribution) with a post-boot timestamp — only loop events prove
      main() survived its def section.
    - Coherence-8 review (operator question): kept for majors — boost stack
      (aligned +0.5, graduation +1.0) makes 8.0 reachable exactly on pyramid-
      appropriate days; alts use native evidence (alignment + TP1 + L4).
    - Verified live (boot 05:29 UTC): 36/0 aster, 2 positions re-adopted,
      treasury_heartbeat fresh at +47s/+107s, zero pane tracebacks, single
      process. Suite 1462P+29x+59xp (#12 + 16 new test_aster_swing pins).
    - Designed events (do NOT "fix"): aster_swing_registered,
      aster_swing_entry_stays_scalp, aster_swing_add_blocked (throttled 5min),
      aster_swing_pyramided, aster_swing_closed, aster_swing_cleanup.
  - **2026-08-20 (night)** — 7-book trend-guard bundle + Aster margin 40% (83a84f2)
    - **Autopsy**: -$12.06 day — 9 counter-trend BTC/ETH/SOL shorts 01:35–10:15
      into a locked trend-day rally (BTC 69.3k→72.9k). Cascade momentum/aftermath
      fast paths bypassed the quant filter's htf_counter_trend gate AND the
      trend-day guard (aftermath explicitly exempt); the guard itself was blind
      on majors (breakout="" all day, change_24h <5% threshold — BTC day move
      was +3.7% from midnight by 08:00 with no carrier); 12 losing
      conviction_decay abandons never armed the 2h cooloff portfolio_loss_cut
      arms → abandon/re-enter churn.
    - Fix 1 (Raschke/Link/Carver/Clenow): `_trend_day_veto` + `_loss_cooloff_blocked`
      helpers in main.py; both cascade executors drop vetoed/cooling candidates
      post-L4-rank. Refusals logged `signal_rejected_counter_trend` (exact name
      → shadow gate "counter_trend", counterfactually scored per Davey).
    - Fix 2: `trend_direction_guard` third direction source `day_move_pct`
      (move from 00:00 UTC open, own knob `trend_day_move_threshold_pct` 3.0%);
      any-source conflict fails open. Wired in standard path + both fast paths.
    - Fix 3 (Steenbarger/Van Tharp): losing conviction_decay closes arm
      `loss_cut_cooloff:{symbol}` (2h, direction-keyed); winners exempt.
    - Operator directive: `aster_margin_pct` 0.10→0.40, `aster_tradfi_margin_pct`
      0.20→0.40 (tradfi ≥ base ordering preserved) — size up the venue whose
      executions (XAUT +$0.58, XLM +$0.28 native brackets) were the day's only
      clean winners. Sleeve halt 30% DD unchanged.
    - Verified live (boot 23:40 UTC): 36/0 aster, 2 shorts re-adopted w/ TPs,
      0 post-boot errors, single process. Suite 1446P+29x+59xp (#12 + 7 new).
    - Designed events (do NOT "fix"): signal_rejected_counter_trend with
      source=cascade_momentum|cascade_aftermath; loss_cut_cooloff_blocked with
      source= on cascade paths; conviction_decay closes arming loss_cut_cooloff.
  - **2026-08-20 (eve)** — Aster L4 wire + dust-fix v2 + exit-mark throttle (8ed4cde, 92676b5)
    - AsterFeed depth20@100ms → orderbook_stores for aster-routed symbols —
      cascade/sweep/imbalance now read the book ARIA executes against (was
      Bybit's book for signal, Aster's for fills). Live-probed: Aster sends FULL
      top-20 per depthUpdate (no Binance partial-book semantics); reconciled via
      update_l4_diff so queue-age/cancel-velocity survive 10Hz; publishes
      ORDERBOOK_UPDATED (interpreter Tier-4 fast path is event-driven). Bybit
      yields those stores in main.py.
    - close_position_market v2: exchange-reported qty closes via place_order
      (Aster V3 rejects closePosition=true on MARKET — live-verified).
    - Verified: DEPTH_OK 20/20 levels 135ms fresh on VIRTUAL; 0 rejections.
  - **2026-08-19 (b)** — Open-book withdrawal detection (445d98c, operator directive)
    - Bug: flat-book-only withdrawal guard (`_open_pos == 0`) turned the 08-18
      operator withdrawal (~$21.5, book open) into a phantom 3.63% DD →
      recovery mode (floor 5.6, 0.5× size) suppressed ALL entries 28h.
    - Fix: `DrawdownManager.classify_external_flow` (pure, fail-closed: any
      close in the poll window disqualifies) keyed on wallet balance `wb`
      (excludes uPnL/MAM repricing) via new `sodex_client.get_wallet_balance`
      + `_close_event_counter` bumped in `_record_close/_record_partial_close`.
      Same-day ops: drawdown_state.json manually reset to current balance
      (backup: logs/drawdown_state.json.bak-withdrawal-20260819). Designed
      event: `withdrawal_anchors_adjusted` with note "open-book wb detection".
  - **2026-08-19** — Treasury (accounting department) + conviction floor + gate day-type accuracy (bcee090 + 48eb268 + 98ece5f)
    - **Autopsy evidence**: basket_harvest=0 all-time, 3 winner escapes, 95k/66k
      capped-threshold log lines. The basket loop disarmed books it could not
      act on (range day-type demanded 3 positions; modal book is 2), every
      close path gated on the SoDEX id map (Aster legs unharvestable yet
      counted toward activation), and the 7% escape valve clipped winners
      full-close while losers rode 2h to time_stop — machine-built
      disposition effect (winners cut 6-38min, per digest hold asymmetry).
    - `intelligence/treasury.py` (NEW, pure brain): venue-aware ledger
      (margin ghost-repair at default leverage), correlated clusters
      (crypto_beta/equity/commodity — Taleb book management), per-cluster
      threshold stack + depth EMA + 40%-giveback trailing lock, TP1 trim /
      TP2 full / runaway trim (banks 50% at 7% ROE, 10.5% trend — keeps the
      right tail), margin recycling (Goldratt: ≥75% margin util → oldest
      ≥45min stale-flat cut), loss-cut guard preserved. Cooldowns block
      re-firing, never ledger membership (B5). Native TPs cancelled ONLY
      for managed-cluster members (B1); per-symbol ownership handback;
      treasury_enabled kill switch reverts to individual TPs.
    - main.py: 646-line basket loop → 245-line thin executor; dust guard in
      _close_with_retry now venue-aware (Aster $1 spec vs SoDEX $10).
    - Phase 2a: campaign floor conviction-scaled (coh bands ×1.0/0.75/0.5)
      at all 3 floor sites — a 3.5 never out-sizes a 9.7 again.
    - Phase 1a/4: gate_accuracy_by_day_type in shadow aggregator (dispersion
      trend-day blind spot now measured, not argued); digest trend section
      (7d pnl, gate trajectory, chronic churners).
    - Verified live (boot 00:55:38 UTC): treasury_activated on the
      crypto_beta cluster (BTC short + ETH long re-adopted), heartbeats
      flowing (book ROE, cluster thresholds, peak trailing), aster 29/0,
      0 treasury errors; only the known transient startup stop rate-limit.
    - Suite 29F/1448P = baseline (#12) + 28 new (test_treasury 21,
      test_phase2_sizing 7). SSH dropped mid-restart leaving the bot dead —
      reconnected and started per the dead-bot playbook; verify process
      liveness after any restart-command ssh drop.
  - **2026-08-18 (night)** — False-state guards: phantom trough freeze + phantom closes (39136a5)
    - **Autopsy of the frozen day**: the 08-18 US session was lost to a phantom
      67.16% DD at 10:20 UTC — one Cloudflare HTML error zeroed the SoDEX leg of
      venue_balances, the degraded sum overwrote the equity cache, recovery mode
      activated and NEVER exited (recovery_mode_exited count was 0 in log history
      — a structural deadlock: the 5-win-streak/WR>50% exits are unreachable
      under recovery's own 0.5× size + 5.6 floor). 4 execution decisions all day,
      all before 08:52. The TradFi/XAUT/CL fixes from the morning WORKED (3 equity
      stale_data in-session vs thousands Monday; XAUT 0 stale post-boot, 341
      signal_ready) — 260 equity signals died at quality gates + recovery skips.
    - venue.py: per-venue poll failure tracking (positions_failed_venues /
      balance_failed_venues) — exceptions were silently merged as "no positions"
      / summed as 0.0 balance. Same swallow pattern, three functions.
    - main.py balance loop: substitute last-good equity for failed legs (a real
      wipe reports successfully and flows through; only exception-legs use cache).
    - main.py reconciliation: close detection skips symbols on venues whose
      position poll failed (close_detection_degraded) — 3 poll failures had
      booked 4 fake exchange_close PnL entries (journal corruption).
    - adaptive_calibrator: DD-triggered recovery exits when DD < 1.5% (half the
      3% trigger, hysteresis); win-rate-triggered recovery untouched. Calibrator
      now fed every balance update per its documented contract (was close-only,
      so recovery could never observe the DD clearing).
    - Restart verified: 0 recovery skips/applied post-boot, BTC short + ETH long
      re-adopted (software stops active; native stops hit a transient per-account
      rate limit at boot, retry via normal trail loop), aster 36/0, 0 errors.
    - Suite 29F/1420P = baseline (#12) + 7 new (test_false_state_guards.py).
    - Proposals: phantom-recovery-trough + false-position-close marked
      implemented; NEW silver-copper-underlying-source proposed (SILVER 1090 /
      COPPER 1479 stale post-boot — no Aster listing to migrate to).
  - **2026-08-18 (pm)** — Daily EV digest: deterministic precompute for the watchdog
    - `tools/daily_digest.py` (NEW, standalone — stdlib+httpx, repo imports lazy):
      runs even when the bot is DOWN. Writes logs/daily_digest.json (atomic
      tmp+replace) + one history line to logs/daily_digest_history.jsonl.
      Sections: per-symbol expectancy + churn_leak flags (n≥10, exp<-$0.02),
      size_chain (mean per multiplier field → chokepoint; size_leak flag at
      median notional <15% of a >$400 book), hold asymmetry, fee drag
      (gross vs net), exit-reason pareto (parses position_closed __main__),
      silence census (top veto, data-vs-gate kind), phantom sweep (peak ratio
      suspect >1.3×, recovery/deposit-veto/basket counts), gate accuracy +
      tail_cost_top5 missed wins from shadow_scored.jsonl, per-venue entry
      slippage in bps vs public klines (aster_assets→Aster, TRADFI→Yahoo v8,
      else Bybit; SSI skipped), benchmark = ARIA realized vs equal-weight
      BTC/ETH/SOL open→close OF THE DIGEST DAY (daily-bar date match — not
      prev-close→cur-close). Mondays add weekly coherence calibration +
      session attribution + venue_comparison.json. Best-effort doctrine:
      every section self-errors, exit code always 0.
    - Watchdog prompt.md EV SCAN rewritten: STEP 0 = run the digest, interpret
      its numbers instead of recomputing (cost guardrail — judgment, not
      arithmetic, is what the LLM is for).
    - Suite 29F/1413P = baseline (#12) + 24 new (tests/test_daily_digest.py).
    - No bot restart needed — standalone script, zero trade-path surface.
  - **2026-08-18** — Phantom-DD fix + campaign churn choke + TradFi signal unblock
    - **Two-day quant autopsy findings** (journal + 592 scored shadow verdicts):
      gates 85.6% accurate (dispersion 91.5% — NOT the blocker); real blockers
      were (1) phantom 42.6% drawdown taxing all sizing, (2) SPCX heartbeat
      churn, (3) structural staleness veto on every TradFi signal.
    - **Fix 1 — phantom DD (watchdog dd-peak-inflation-fix, ACCEPTED)**: balance
      monitor deposit branch (main.py) now requires flat book AND delta ≤50% of
      balance. Root cause: 08-17 08:15 a +$421 MAM/uPnL transient read as an
      external deposit → peak $1040.5 → fake 42.6% DD → 0.6× sizing + 2132
      recovery_mode_coherence_skips + 0.8 TP factor over 24h. Deposit branch had
      no position check (withdrawal branch had one) — asymmetric guard.
    - **Fix 2 — SPCX churn choke**: campaign heartbeat flipped direction to
      evade the per-direction Livermore block (70 trades/3d, 26% WR, -$2.23 =
      the entire book's net loss; ex-SPCX book was +$1.34, 12/12 wins).
      Symbol-level `_campaign_loss_cooloff` armed on any losing close
      (config campaign_loss_cooloff_s, default 2h), checked in the heartbeat.
    - **Fix 3 — TradFi signal unblock**: interpreter's 90s staleness guard
      measures from the tail candle's OPEN time; tradfi_feed wrote CLOSED bars
      only → tail always 60-120s+ old → every SoDEX equity signal vetoed all
      session (Mon: META 911, ORCL 1427, SILVER 878, TSLA 487 signal_stale_data;
      zero signal_ready from any equity). Now writes the FORMING bar too
      (buf.add in-place, Bybit contract); CANDLE_CLOSED still publishes only on
      newly-closed bars. XAUT/CL: Yahoo futures 1m lags ~10min even intra-
      session → new aster kline_1m ownership (config aster_kline_assets,
      AsterFeed kline_symbols + REST seed 200 bars + forming-bar writes,
      tradfi_feed set_candle_yield keeps Yahoo underlying for divergence but
      never writes their candles).
    - R:R autopsy: best signals got dust size (ETH coh 9.69 → $40 notional,
      +$0.17) while weakest got the floor (SPCX coh 3.5 → $250, -$2.23).
      $250 floor × 0.6 phantom × 0.5 recovery × ~0.5 conviction ≈ $40 — the
      phantom was ~⅓ of the size leak; TPs also cut 20% early (0.8 factor).
    - Suite 29F/1389P = baseline (#12) + 6 new. Watchdog proposals.jsonl:
      dd-peak-inflation-fix marked implemented; augur-restart remains open.
  - **2026-08-17 (am)** — Aster venue-contract triple fix (c8190f6 + fcb6436 + 1961db4)
    - First aster executions (aftermath fallback: UNI 23:52/00:19, ADA 00:22) exposed
      three contract breaks between the venue boundary and aster_client:
      (1) close_position_market took qty=/returned bool (boundary passes size=/reads
      .success) → qty 0.0 "Quantity less than zero" ×21,832 + AttributeError past the
      circuit breaker ×16,361 — an infinite ~1.2Hz close storm on ADA/UNI shorts;
      (2) _set_position_stop + replace_stop_order sent reduceOnly with closePosition
      → rejected "not required" → both shorts ran with NO exchange-side stop;
      (3) replace_stop_order swallowed new_stop_price= → stop 0.0 + None.success →
      startup_stop_exception, software-only protection after every restart.
    - Fixes: uniform venue contract (size/new_stop_price aliases, OrderResult
      returns), reduceOnly dropped from closePosition orders, explosive callers
      adapted. Watchdog 7ddd65d (partial close fix + startup-sync entry fields)
      absorbed via 9d0fd86; server reset --hard origin/main after content check.
    - Live consequences: ADA closed by software_stop 04:55 (−$1.83, fix working);
      UNI short native stop 3.3165 placed manually then re-placed by startup sync
      (order 1093155829, single stop exchange-side verified); storm = 0 post-boot;
      native aster trailing unlocked (order_ids["stop"] registered → 8724 loop).
    - Suite 29F/1383P = baseline (#12) + 7 new. LESSON: venue-boundary adapters
      need contract tests for BOTH axes (kwarg names AND return types) — all three
      bugs were the same shape.
  - **2026-08-17** — Shadow-journal restart-amnesia fix (7dbe303)
    - Root cause of "0 scored ghosts": `_scored` (finalized verdicts) was memory-only.
      The scorer worked perfectly (603/603 open records tracked live, 402 stops hit),
      but every restart wiped the verdict base; only records crossing their 24h
      birthday inside one process lifetime ever re-entered (registry load filter
      26h). At the 08-16 restart cadence (3 boots in 35 min), 1063 opened shadows
      produced ~5 retained verdicts → empty gate reports, graduation_eval n=0,
      Skeptic base rates starved.
    - Fix: finalize appends the full record to logs/shadow_scored.jsonl (append-only,
      one-bad-line doctrine); wire() loads it back (35d window, dedup by id
      last-wins, 20k cap). shadow_journal_wired now logs scored=N.
    - Verified live: first tick persisted 3 verdicts (OP/XLM/ARB), ETH short
      re-adopted, aster 36/0, zero scorer errors. Suite 29F/1380P = baseline (#12) + 4 new.
    - Consumers unstarved by this fix: Skeptic base rates (conviction layer),
      graduation explosive evidence (scored_records gate≈"explosive*"), nightly
      nine-questions + gate_accuracy reports, terminal dashboard gate card.
  - **2026-08-16** — Shadow-dual venue dataset + explosive breakout LIVE path (6607287)
    - **Shadow-dual (data-only)**: `aster_shadow_assets = [BTC, ETH, SOL]` — code-only
      list NEVER passed to `venue.assign_symbols` (routing isolation pinned by tests).
      Specs unioned into sync_symbol_specs (listed()=true → router shadow dual_listed=3),
      AsterFeed subscribes markPrice@1s + bookTicker for the 3 majors. Every SoDEX
      BTC/ETH/SOL fill snapshots both venues' books/marks/funding →
      logs/venue_snapshots.jsonl (append-only). Zero margin, zero routing change.
    - **3 reports**: gate_accuracy in nightly _aggregate (per-gate {gated, would_profit,
      would_profit_4h, accuracy, verdict} + _total "GATES CORRECT/TOO LOOSE");
      _compression_watch_loop (15min) → logs/compression_watchlist.json (score ≥0.5,
      days_compressed persisted, ARMED ≥0.75); _venue_report_loop →
      logs/venue_comparison.json (daily until ≥200 snapshots, then Monday-weekly).
    - **Explosive live path (the AKE catcher)**: ExplosiveScanner candidates (score ≥3/4,
      long-only, aster-routed symbols) → MARKET entry → STOP_MARKET at breakout-candle
      low (wick-capped at 5%) → NEW `place_trailing_stop` (TRAILING_STOP_MARKET,
      MARK_PRICE, callbackRate 10%, activation +15%, reduceOnly always). Actual filled
      qty polled from get_positions (partial-fill safe). Breakeven stop at +7% (hollow
      middle), 4h time-stop, residual-order cleanup on close. Guards all fail-closed
      with explosive_blocked reasons: kill switch, daily cap 10, 3 concurrent, 24h
      symbol dedup, sleeve halt 30% DD, fresh mark, $1 min notional.
      Caps per operator: 3 concurrent / 10 daily — first 30 trades are learning.
    - Verified live (boot 23:54:52 UTC): aster_venue_registered 29/0, dual_listed=3,
      startup_sync 3 positions (ETH long, SPCX short, BTC long), zero aster errors.
    - Suite 29F baseline (#12) + 18 new (test_shadow_dual.py 12, test_explosive.py 10).
    - Rollback: git revert + restart; EXPLOSIVE_ENABLED=false kills workstream C alone.
  - **2026-08-15 (night)** — Thinking Modes bundle + Aster FUNDED (e8041be + a258e10)
    - Phase B: Skeptic base-rate layer (intelligence/skeptic.py — shadow-journal
      scored records, dims coherence±0.5/regime/energy±10/category, shrinkage
      k=20, 60s memo) replaces _historical_wr at the conviction layer; Interpreter
      COMPRESSION switch (coherence.py structure tier reads Dreamer
      breakout-readiness: ≥0.75 → 2.0, ≥0.5 → 1.25, else 0.5).
    - Phase C: Router v2 SHADOW (execution/router_v2.py — score = −fee −carry
      −staleness-health; compare() logs router_v2_shadow on divergence +
      15-min heartbeat; log-only until shadow data proves it) + storm mode
      (market_energy>70: conviction coh 0.40→0.30 / cascade 0.15→0.25,
      stop_atr_mult ×1.25). market_energy=None default = calm bit-for-bit.
    - **ASTER FUNDED**: operator deposit confirmed via V3 accountWithJoinMargin —
      totalWalletBalance $202.95 (0.35 BNB joint-margin + dust), available $203.15,
      canTrade=true, hedge_mode=false, multiAssetsMargin=true, 0 positions.
      Sizing: $203 × aster_margin_pct 0.10 × 5x ≈ $101 notional — clears $1 min.
    - Live-verified (boot 22:42:50 UTC, single process): zero aster errors since
      boot (V1 -2015 spam ended with old process 22:29), aster_venue_registered
      29/0, aster_feed_connected 29, market_energy publishing, router_v2_heartbeat
      (dual_listed=0 — expected: aster_assets are aster-routed, majors stay SoDEX),
      shadow_journal_wired (375 open shadows), 3 SoDEX positions re-adopted w/ stops.
    - Suite 29F/1348P = baseline (#12) + 23 new. NOTE: VM is aria-prod-v2 (old
      aria-prod name deleted — gcloud ssh target updated).
  - **2026-08-15 (eve)** — Aster V3 auth adapter: the -2015 blocker SOLVED (d6bdf57)
    - Root cause was never IP binding: Aster's V1 (Binance-HMAC) protocol rejects
      ALL newly-issued API wallets from any IP (3 keys × 2 IPs tested). V3 auth:
      nonce (µs, monotonic) + signer (API wallet address) + EIP-712 signature
      (domain AsterSignTransaction v1, chainId 1666) over urlencoded params.
    - execution/aster_client.py: HMAC→EIP-712, all 15 paths v1/v2→v3 (account →
      accountWithJoinMargin). Live-verified on server with the real client class:
      hedge_mode=False, equity read, positions/orders/specs/health all 200,
      canTrade=true. NOTE: docs' fapi3.asterdex.com host is stale — v3 paths
      live on fapi.asterdex.com.
    - Keys: Aria2-final (Read+Perp Trade, to 2027-01-12) in server .env; Aria3
      (Read+Perp+Spot, to 2026-10-04) verified working as backup, not stored.
    - REMAINING: (1) Aster account equity ~$1.39 — operator must deposit before
      Aster trades; (2) running bot still on V1 code until next restart
      (fail-closed, harmless) — restart bundles with Phase B/C deploy.
    - Suite 29F/1326P = baseline (#12) + 1 new.
  - **2026-08-15 (pm)** — Aster ACTIVATED + incubation universe live (586b0ad + 9a82ea6)
    - Universe: 29 aster_assets (17 migration + 12 expansion: TRX/BCH/XLM/FARTCOIN/
      VELVET/AKE/CYS/ASTER/ACE/MUBARAK/DOS/SNXX — dual-verified Aster TRADING +
      quoteVolume + Bybit perp data path). Expansion joins config.assets immediately;
      fetch_symbol_ids aster exemption keeps them in the universe with no SoDEX ID;
      shadow journal scores stragglers under gate "no_venue". Rejected with data:
      ETC ($457/day), 1000SHIB (no Bybit perp), SPACE ($6K/day), COOKIE (not listed).
    - Verified live: aster_venue_registered symbols=29 skipped=0, specs synced,
      aster_feed_connected (29 markPrice + !forceOrder), aster_liq_tier6_wired,
      3 positions re-adopted with stops (ETH/BTC/LINK), no symbols_not_found,
      single process. Suite 29F/1314P = baseline (#12) + 35 new passing.
    - **BLOCKER — RESOLVED same-day (d6bdf57, see eve entry)**: the -2015 was
      protocol sunset (V1 HMAC dead for new API wallets), not IP binding.
      V3 EIP-712 adapter verified live; awaits bot restart + account funding.
    - Git hygiene: rescued 5 server-only watchdog commits via rebase (incl. SPCX
      phantom-basis hard-block fix, ssi_agent None-mark crash) — all now on GitHub.
      Server signals/aria_outbox.json keeps diverging pulls (runtime state, tracked —
      same bug class as #16; stash → pull → pop pattern used twice this deploy).
    - Margin research (docs): $ASTER IS margin-eligible — Multi-Asset Mode, BNB
      Chain, 80% collateral ratio (BTC/ETH/BNB 95%, USDT 99.99%). Toggle via
      GET/POST /fapi/v1/multiAssetsMargin (signed). Cross-margin only; auto-exchange
      at thresholds; negative USDT/USD1 to −1,000 USD interest-free. Phase 2 item.
  - **2026-08-15** — Aster venue Phase 1: second execution venue + 2nd cascade lens (133ce99)
    - PUSHED, NOT DEPLOYED (inert code — no restart needed; deploy happens when keys land).
    - `execution/aster_client.py` (NEW): Binance-protocol HMAC (docs test vector byte-exact).
      Hooks SoDEX lacks: $1 min notional (#14), maker 0% on ALL contracts (SoDEX 0.012%),
      native STOP_MARKET/TP_MARKET/TRAILING_STOP_MARKET on MARK_PRICE (#10), hedge mode
      (detected at boot, orders adapt positionSide; never changed by us), auto-cancel-all
      dead-man switch, ADL quantile (#8). 503 = status UNKNOWN → reconcile, never blind-retry.
    - `data/aster_feed.py` (NEW): !forceOrder@arr all-market liqs → Tier-6 liq_phase_engine
      as second confirmation venue (venue="aster" tag; breadth = deferred Bybit item 6c).
      markPrice@1s per tracked symbol for cross-venue basis. 4h silent-death watchdog.
    - Fee facts (docs): crypto taker 0.04%, stock-perp taker 0.009%, USD1-margined taker
      0.005%, maker 0% everywhere, 5% off paying in $ASTER. Stock perps trade near-24/7
      incl. weekends w/ EWMA-smoothed marks + ±5% aggression cap off-hours — reference
      design for the weekend-commodities question.
    - Activation: add ASTER_API_KEY/ASTER_API_SECRET to server .env, ASTER_ENABLED=true,
      populate aster_assets in config.py (code-only universe, issue #17) → restart.
      Enable hedge mode on the Aster account BEFORE keys if dual-side hedging is wanted.
  - **2026-08-14 (pm)** — Shadow journal Phase 1: counterfactual gate scoring (a7e88f6)
    - `intelligence/shadow_journal.py` (NEW): every gate refusal (14 rejection event types)
      opens a shadow position — entry from mark store, hypothetical stop (max 2×ATR15, 0.3%),
      scored at 1h/4h/24h with MFE/MAE + stop-hit. Dedup per (symbol,direction,gate)/30min.
    - Q10 lucky-gate census (Dayo's persistence test): gate value at refusal vs +30min;
      |Δ|>50% of threshold = TRANSIENT, <20% = PERSISTENT. Quadrants: PERSISTENT+saved=wise,
      PERSISTENT+cost=correct_unlucky, TRANSIENT+saved=**lucky** (most dangerous — gate
      learns "refusing works" on noise), TRANSIENT+cost=broken. luck_dominated flag >30%.
    - Nightly aggregator (after UTC midnight) → logs/gate_report.json + logs/shadow_report.md:
      Nine Questions (gate FNR w/ shrink k=20 + 14d half-life decay, anchoring, near-miss ≤10%,
      skew, GVR, fragility, silence gaps >4h, symbol edge, session map) + Q10.
    - Zero trade-path changes: single structlog processor (main.py:322) + 2 supervised loops
      (shadow_scorer 5min, shadow_aggregator). Storage JSONL append-only — chosen over SQLite
      per the 07-26 calendar.db "disk image malformed" precedent (one bad line kills one
      record, not the DB; journal permanence rule #14). SHADOW_JOURNAL_ENABLED=false kills.
    - Verified live: shadow_journal_wired at boot, registry created, BTC long re-adopted,
      single process. Tests 29F/1292P = 29F baseline (#12) + 13 new passing.
    - NOTE: full local pytest run hangs at Py_FinalizeEx on a non-daemon ThreadPoolExecutor
      worker (same class as issue #11) — results print only after kill. Suite itself = 19s.
  - **2026-08-14** — TradFi event starvation fix + per-symbol calendar regimes (b6059a7)
    - **Autopsy (13 silent days)**: ARIA traded zero times 08-02→08-14 while healthy. Chain:
      SoDEX v-token migration (08-01 ~06:31 UTC) emptied `/state.av` → Kant `balance_floor_halt`
      (correct gate — balance read $0.00). Funds were never lost: $480 vUSDC visible via
      `/balances.total` while `/state.av` read 0. Operator deposit 08-14 restored av.
      LESSON: when balance reads 0, query BOTH endpoints + spot before concluding blowup.
    - `data/tradfi_feed.py`: now publishes CANDLE_CLOSED per newly-closed 1m bar — the 07-29
      feed split took candle ownership but never published the event the interpreter's slow
      path runs on; equity/commodity signal generation collapsed ~99% (3333 → 15/day) for
      16 days. Off-hours the tail never advances → interpreter correctly silent.
    - `intelligence/interpreter.py` + `main.py`: calendar regime was ONE GLOBAL stamped by the
      last-ticked symbol — a single symbol's earnings BLOCK hard-blocked the whole book in
      the arbiter. Now per-symbol (`_calendar_regimes` dict), refreshed by calendar_loop
      (all symbols, 5min) + per-tick.
    - Verified: balance $480 read post-restart, 0 errors, signals flowing, single process.
  - **2026-07-30** — Bybit venue subsystem + Phase 3 liquidation lead
    - `execution/bybit_client.py` (full V5 client, mainnet-only): bracket (entry → position-confirm → MarkPrice trading-stop → TP reduce-only limits), atomic stop replace, pct-of-venue-equity sizing (`bybit_margin_pct` 10% × 5x → $50 notional at $100, scales linearly), 5-position venue cap, 10x leverage clamp, fail-closed on 0 equity.
    - **Chancellor venue partition**: sleeve self-halts at 30% sleeve drawdown (`bybit_sleeve_halt_dd_pct`) ≈5.6% of combined equity — a Bybit bleed can never reach the 8% kingdom veto. Session-scoped; top-ups lift equity above the halt.
    - `execution/venue.py` (NEW): symbol-partition dispatch — every symbol trades on exactly one venue; `bybit_enabled=False` resolves everything to SoDEX (zero behavior change). `all_positions()`/`combined_balance()` merge venues for the vault watermark.
    - Universe: 17 Bybit-only symbols (HYPE, ADA, UNI, ONDO, TAO, ENA, KAITO, WIF, ZEC, VIRTUAL, AAVE, 1000BONK, SEI, PENGU, INJ, TIA, APT) in `config.assets` + `bybit_assets` + `ASSET_CONFIG` + `ASSET_CATEGORIES` + bybit_feed maps. Selected against live Bybit turnover/OI; majors stay SoDEX (maker 0.012% < Bybit 0.02%).
    - `main.py`: ~30 call sites dispatched via `executor_for`; venue-aware symbol_id gates (entry/cascade/trailing-stop); `fetch_symbol_ids` keeps Bybit symbols in universe; leverage adapter (`venue.update_leverage`) bridges SoDEX-id vs Bybit-symbol signatures.
    - **Phase 3**: Bybit `liquidation.{symbol}` stream re-enabled (subscribed in SEPARATE frames — fixes the 2026-05-12 silent batch-drop) → Tier-6 `liq_phase_engine` as LEADING cascade indicator for SoDEX symbols. Notional-based z-score = natural venue weight; `venue` tag on LiquidationSignal/_EventRecord. Silent-death watchdog: `bybit_liq_stream_silent` warning after 4h without a liq push.
    - Tests: 17 bybit_client unit tests + suite at 29F/1277P = pre-existing baseline (#12).
  - **2026-07-29** — TradFi signal-source split + phantom-TP1/cancel-hole/.env root fixes (6463cb7 + cdaa7ae)
    - `data/tradfi_feed.py` (NEW): Yahoo v8 1m candles for 17 TradFi symbols (indices→SPY/QQQ, single-names→tickers, metals→GC=F/SI=F — v8 404s on `=X` forex). Owns candle buffers via `tradfi_owns()` (SoDEX feed yields). Signals from the deep market; execution stays on SoDEX marks.
    - Basis guard: scale-invariant 5-min RETURN divergence (SoDEX perps are rebased synthetics — level basis meaningless), 0.3% block / 0.2% unblock hysteresis. Convergence loop: divergence ≥15min → `personality="CONVERGENCE"` candidate, 0.5× size, stop = 2× divergence.
    - Single-names maker-only at the order-type selector (touch price + 120s timeout, taker fallback only at coherence ≥7.5). Turnover gate bypasses ADV floor when underlying feed is healthy.
    - Bug A (phantom TP1): same-side merge anchor `initial_size = total_size` (dust's stale initial_size inflated the anchor → TP1 fired on the entry itself → instant stop-outs). Plus price-confirm + 30s min-hold + through-mark stop rejection.
    - Bug B (cancel hole): `_schedule_cancel_verify` 60s post-cancel recheck (ghost → re-cancel, late fill → adopt); immune purge treats unknown-age orders as ancient; DCI purges non-RO orders opposed to tracked position side.
    - Bug C: `.env` was git-tracked — first `git reset --hard` after untracking DELETED server .env (bot aborted LIVE_MODE_CONFIRMED; restored from /tmp backup, ASSETS line commented). Config `field_validator` now hard-ignores env universe overrides. **API secrets are in git history — rotate.**
    - Deploy verified: 17/17 symbols seeded 200 candles, 0 poll errors, 0 boot errors, 3 positions carried, 6 open orders all reduce-only (zero ghosts).
  - **2026-07-28 (pm)** — Fill-gap deadlock surgery + phantom-uPnL flap fix (c2dd873 + 42229c0)
    - Probe of the A–E window (1568 signals → 3 fills) named the chokepoints; fixes wired:
    - **Var gate floor-honoring** (`risk/risk_engine.py`): candidate's post-floor size is now validated for margin/VaR instead of re-derived from the risk budget — `compute_size` was raising "below minimum $80" on re-derived sizes the strategy floor had already approved (24 SPCX rejects in 6h). Margin/VaR checks still run on the honored size.
    - **Dust netting-absorb** (`main.py` order placement): opposite-direction entries oversize by sub-$10 dust qty — one-way netting closes the unclosable leg and frees its margin ($72 was locked, blocking campaign trades by ~$23).
    - **Graduated throttle bypass** (`main.py:2948`): graduated symbols skip the 60s/+1.5 signal throttle — the rally confirmation signal itself poisoned the throttle for the entire median graduation lifespan (13 boosts → 0 reached sizing). `signal_throttled` raised debug→info (silent gate drops are unacceptable; 563 visible in first 3h).
    - **Phantom-uPnL flap root fix** (server watchdog 9e2dffb, rescued via format-patch): `Position` has no `mark_price` attr — the MAM uPnL lambda read `getattr(p,'mark_price',0)=0`, marking every position to zero (phantom -$131) and flapping the DD multiplier 1.0↔0.25 every ~30s. The "37% drawdown" was PHANTOM, not real. uPnL now computed from `mark_price_stores`; missing/stale mark → 0 for that leg. `size_multiplier_changed` now logs balance/peak/day_start (drawdown_manager).
    - Verified live 3.1h: **0 multiplier flaps** (was 366), **7/7 execution_decisions APPROVED** (was 3/30), 0 var rejects, 3 fills (ETH ×2, SPCX campaign — first campaign executions), 26 rally graduations. Boot 11:31 UTC, 0 errors.
  - **2026-07-28** — Surgery A–E: sizing integrity, TP basket, seed leg, staleness gates, rally graduation (3fb7309 + ea3b36d)
    - **A — sizing**: `min→max(dd_mult, dm_mult)` at main.py:4049 (both measure the SAME drawdown; min() double-penalised every losing streak). Terminal campaign floor before the Chancellor — post-floor multipliers (ECS/recovery/HTF/meta/vol) were crushing campaign trades $250→~$50; floor now re-applied once after every multiplier, affordability-checked. Dead guardian campaign floor removed.
    - **C — TP basket**: TP2 12→8%, trend TP2 20→12%, winner escape 12→7% (~1.3R), TP2 gets the small-account stack cap TP1 already had (was unbounded → 27% fantasy exits; observed portfolio ROE peak 6.3%).
    - **D1 — funding basis risk**: `position.funding_aligned` now prefers SoDEX-native rate (carry actually paid) with Bybit fallback. Arb-loop entry signal intentionally untouched (lead-lag IS the edge; exits/accrual already SoDEX).
    - **D2 — equity seed root cause**: `HybridFeed.fetch_historical` only called the Bybit leg — 16/33 SoDEX-only symbols (all equities/commodities) got NO seed and starved the interpreter's 50-candle minimum for hours after every off-hours boot (zero stock trades). SoDEX leg added (exceptions isolated per leg); SoDEXFeed skips symbols the Bybit leg owns. Verified live: all equities seeded 55 candles at boot.
    - **Bonus (timing audit)**: 60s mark-price staleness gate at the entry chokepoint + both cascade fast paths (a stalled WS could execute blind fills). meta_block_entries (distracted) now exempts a primed direction-matched aftermath probe (forced-flow physics, not churn).
    - **B — rally graduation**: CONFIRMED rally (≥3/5 pillars, either direction) graduates the symbol to campaign-lite privileges 4h (TTL'd param_store): +1.0 coherence boost (floor 1.5), c-tier bypass, quiet-filter bypass, 2.0× size, strike-gate override at coh≥6. Loop closes: TTL expiry / fade→2h cooloff / direction flip→2h cooloff / losing close→4h cooloff (privilege revoked, symbol NOT halted — one loss is noise). Guards: recovery suppresses, one per direction, 5-min boot grace revokes stale graduations without cooloff.
    - Deploy verified: 0 errors in boot window, ETH long re-adopted mid-restart, all seed legs loaded, single process. Tests 29F/1260P = pre-existing baseline (#12).
  - **2026-07-26** — Basket harvest unblock + ops recovery (2d70c71)
    - `main.py`: basket age-expiry made sticky (`_basket_age_expired`) — ejected symbols were re-absorbed every 5s tick by the already-active branch, producing 10k+ `basket_age_expiry` log lines/day and unstable time_stop ownership.
    - `main.py`: EMA-smoothed L4 avg depth ratio (α=0.2 per 5s tick, ~25s time constant) — raw depth flapped 0.03↔1.9 between ticks, oscillating eff_tp1 between 6% and 10%; portfolio ROE peaked 6.3% on 07-25 while threshold sat at 10%, blocking every basket harvest since 07-25.
    - Ops: rescued two unpushed server-only watchdog commits (14e10eb dust log-spam, 19fa464 TP-clamp) into main via format-patch — server v2 migration had dropped GitHub auth; restored `id_ed25519` on server.
    - Ops: rebuilt corrupt `logs/calendar.db` (SQLite "disk image malformed" — Gate -1 calendar was fail-stale on cached regime; corrupt file preserved as `calendar.db.corrupt-20260726`, engine re-seeded on boot).
    - SOL short closed +$0.40 by time_stop pre-restart; BTC/ETH dust re-adopted with protective stops.
  - **2026-06-19** — 5 Strategic Fixes + Position Cap Expansion
    - `intelligence/cascade_basket.py`: Fixed critical L4 imbalance bug where long cascade entries used inverted scoring (`-imb` instead of `+imb`), silently killing all long cascade confirmations since deployment.
    - `core/config.py`: Enabled `asymmetric_tps_enabled=True` and `dynamic_stops_enabled=True` (Phase 2 features now live).
    - `main.py`: HTF-aware basket TP — portfolio-weighted HTF bias adjusts harvest thresholds (aligned → let runners run; opposed → harvest faster).
    - `main.py`: Drawdown recovery agent bets — survival mode (0.05×) + high-confidence cross-agent bet (p_joint ≥ 0.75) triggers 3.0× amplification (0.15× effective) to accelerate equity rebuild.
    - `main.py` + `execution/schemas.py` + `risk/position_manager.py`: Calibrated pyramid policy v2 — regime-conditional gating (no pyramid in SCALP/MEAN_REVERSION/TRANSITIONING), coherence-tapered sizing (8.0→32%, 10.0→40%), time-decay since TP1 (15min max), combined-position breakeven stop with 0.4% noise buffer, pyramid layer excludes TP3.
    - `core/config.py` + `core/session_config.py`: max_concurrent_positions raised 5→7; max_daily_trades already at 40.
    - Philosophical note: "The pyramid is not a second bet — it is a tactical add to a proven winner. Size it like conviction decays: fast at first, then not at all."
  - **2026-05-10** — Phase 7: Dynamic Profit Caps + Scalp Leverage
    - `intelligence/trade_regime.py`: TradeRegimeClassifier (TREND/SCALP/DEFAULT)
    - `risk/dynamic_profit_cap.py`: should_cap() with regime-aware ROE caps
    - `core/config.py`: max_leverage raised 5→10 for BTC/ETH/SOL/BNB
    - `execution/sodex_client.py`: update_leverage_with_fallback(chain: 10→7→5→3→2)
    - `main.py`: _dynamic_profit_cap_loop (5s cadence), regime inference in build_candidate
    - Test suite: OrderResult, SignalDeduplicator, FundingHistory, AdaptiveCalibrator, DailyTradeTracker fixed
  - **2026-05-10** — HTF gate verified: TradFi assets skip BTC HTF bias (main.py:2863)
  - **2026-05-10** — Server restart completed; 1 open position (BTC-USD short)
  - **2026-05-20** — Basket TP v3 + threshold surgical fix
    - `main.py`: re-entry cooldown clearing + robust cancel tracking (basket TP v3)
    - `main.py`: basket TP1 threshold lowered 15% → 10% for faster harvest
    - Server restart with override (3 open positions: AAPL short, 2x BTC long)
    - Post-restart: 2 positions tracked, regime geopolitical_stress, all gates active

## Known Issues (update as fixed)
  1. aria_stale_bets_purged fires per-symbol — move outside for loop
  2. velocity_zscore filter bypassed at zscore=6.0 — bypass if velocity_zscore > 3.0
  3. Liquidation notional in tokens not USD — notional_usd = size * price
  4. Min liq threshold too low ($75 pollutes window) — skip if notional_usd < 1000
  5. **2026-05-10** — BTC "quantity is invalid" on time-stop close: position size ~0.00010 may be below SoDEX min notional ($10) at current price. Needs notional guard before close.
  6. **2026-05-10** — 1000PEPE TP orders rejected "notional is invalid": TP split sizes below $10 minimum. Bracket TP logic needs notional pre-check.
  7. **2026-05-10** — Order type selection is structure-based (Kant) not volatility-based. Missing: low-vol → Limit/GTC (maker), high-vol → Market/IOC (taker). Spread/ATR ratio not wired to order_type override.
  8. **2026-05-10** — ADL monitor is observational only; no automatic leverage reduction or position close at "critical" risk.
  9. **2026-05-10** — Trade journal records outcomes but has no cybernetic feedback loop (does not auto-adjust Kant thresholds, Nietzsche sizing, or order_type WR by regime).
  10. **2026-05-21** — Basket TP + time-stop collision causing bleeding. L4 layer is correct; leak is downstream plumbing.
       - SoDEX rejects native stops (stopPrice is invalid) → debug min stop distance / tick size per asset
       - Software stop guardian too tight → widen multiplier or add volatility-scaling
       - time_stop_loser_3h still killing positions before basket can harvest → basket mode now extends time-stop for green portfolio (fix applied)
       - Over-trading in transitioning regime → raise session coherence floor to 4.0+ when regime=transitioning, or blacklist equities during high flip frequency
       - Basket TP threshold too high for $380 NAV → lowered TP1 10%→4%, TP2 25%→12%, with $1 min harvest guard (fix applied)
  11. **2026-07-26** — Shutdown hang: process logs "ARIA shutdown complete" but never exits (non-daemon thread or pending task). Observed 2/2 restarts. Workaround: kill -9 after shutdown-complete line before starting new instance. Root cause unfixed — find the lingering thread.
  12. **2026-07-26** — Test gate broken: 32/1289 tests fail at baseline (DrawdownManager ×15, gainhunter sizing, XAUT thermometer, tradfi gates, pyramid). Pre-existing, NOT caused by 07-26 fixes. The "all tests pass before restart" rule is currently unenforceable — fix or prune stale tests.
  13. **2026-07-26** — Trend-day harvest unreachable: basket TP1 stack = 8% trend base × cascade (≤1.5) × depth (≤1.25) × HTF (≤1.2) → up to 18%. Observed portfolio ROE peak ~6.3%. **PARTIALLY RESOLVED 2026-07-28** — TP1 already had a 6% small-account cap; TP2 now capped too (12% small-account), base lowered 12→8%, trend base 20→12%. Remaining: trend-day TP1 base (8%) still exceeds observed peak — cap handles it below $1k.
  14. **2026-07-26** — Dust positions are structurally unclosable: sub-$10 notional and sub-step quantities rejected by exchange; only absorbed by same-direction re-entry (one-way netting). Currently carrying BTC 5e-05 (~$3.22) + ETH 0.0001 dust. Prevent at source: enforce min-notional AND step-multiple on entries so dust never forms.
  15. **2026-07-26** — SOL-USD 2.654 (~$200, entry 75.34) is an UNTRACKED position on the exchange — not in pnl_attribution. Likely filled from a stale GTC maker limit (maker-fallback cancel hole, fixed in 045c118). Needs adoption or manual close. **RESOLVED 2026-07-27** — adopted via untracked_position_synced, closed by software stop.
  16. **2026-07-27** — Live runtime state was git-tracked (logs/calendar.db, funding_history.json, vault.json force-added despite logs/ in .gitignore). Every deploy's `git reset --hard` stomped live state: re-delivered the corrupt calendar.db on 07-27 ("disk image malformed" storm), silently rewound vault watermark + funding history. **FIXED f1e4fe2** — untracked (files kept on disk). Never re-add files the engine rewrites at runtime; on future pulls after untracking, back up live files first — git removes them from the working tree once.
  17. **2026-07-27** — Dual source of truth for the trading universe: server `.env` had a stale `ASSETS=[...]` line that overrode `config.assets` (pydantic-settings) — kept BASED-USD (id 78, delisted) in the universe after code removed it → "symbol not active" leverage rejections every boot. **FIXED** — ASSETS line removed from server .env (backup /tmp/.env.bak-20260727); code is now the single source. Lesson: `.env` is for secrets, not universe config. Same bug class as #16. **ESCALATED 2026-07-29** — `.env` itself was git-tracked; every `git reset --hard` re-stomped it. Untracked in 6463cb7 + config validator hard-ignores env universe overrides. CAUTION: the first reset after untracking DELETED server .env (restored from /tmp backup). **API secrets live in git history — rotation still pending.**
  18. **2026-07-29** — SPCX carries duplicate reduce-only trailing stops (2× same stopPrice 118.8 + 1 stale 126.8). Harmless (first trigger wins, rest no-op) but trail-replace should cancel the old order every cycle — watch `native_trailing_stop_replaced` for missed cancels.

## Deferred — Aster Program (Phase 1 pushed 2026-08-15, inert until keyed)
  1. **Hedge triggers (Phase 2)** — (a) funding-spread arb: long negative-funding venue /
     short positive (Aster funding history endpoint vs funding_history.json); (b) cascade
     tail-hedge: offset on Aster instead of closing into thin SoDEX book at extreme z,
     unwind both at normalization; (c) mark-price basis convergence pair when
     |SoDEX−Aster mark| > fees+slippage. All need hedge-mode account + shadow-journal data.
  2. **Dead-man refresh loop** — aster_deadman_seconds > 0 needs a supervised loop calling
     set_deadman_switch per active symbol. Client method exists; loop unwired by design.
  3. **Aster stock perps** — near-24/7 incl. weekends, EWMA-smoothed marks, ±5% off-hours
     cap, taker 0.009%. Candidate hedge/execution venue for SoDEX equity legs — needs
     symbol universe research (which tickers overlap SoDEX's 17 TradFi symbols).
  4. **$ASTER fee token** — 5% fee discount paying in $ASTER; requires spot acquisition +
     perp-wallet transfer ops. Revisit when Aster notional > $5k/day.
  5. **Router v2 scoring** — today: static symbol partition (venue.py). Phase 2: dynamic
     score = fee + slippage_at_size + funding_carry + venue_health(ADL quantile, WS
     staleness) for dual-listed symbols; every routing decision shadow-journaled.
  6. **User data stream** — Aster account updates over WS (listenKey keepalive) replacing
     REST position polling for the Aster sleeve; latency + rate-limit relief.

## Deferred — Bybit Program (revisit at 2-week review 2026-08-13, or earlier if behavior demands)
  1. **Chancellor full venue partition** — interim fix live (sleeve self-halt at 30% sleeve DD). Full version: kingdom DD computed per-venue; revisit when Bybit equity > $200.
  2. **Rally graduation size expression on Bybit** — graduation's 2.0× size is currently clamped away by venue pct-sizing. Fix: graduated symbol → 2× `bybit_margin_pct`, hard ceiling 25% of venue equity per trade.
  3. **Position cap partition** — today 7 shared across venues (Bybit can take 5 of 7). At scale: 7 SoDEX + 5 Bybit, independent.
  4. **Campaign mode on Bybit** — if a Bybit tournament is entered: `campaign_min_notional_usd` ($250) conflicts with pct-sizing ($50 at $100) — resolve before activating any Bybit campaign symbol.
  5. **Phase 2 dynamic universe selector** — weekly re-rank of `bybit_assets` from journal per-symbol WR + turnover/OI-growth/liq-frequency (all collected from 2026-07-30). Discovery score = relative volume + OI growth + funding stability + ATR expansion (holder/TVL + social deliberately cut — no new feeds).
  6. **Phase 3.5 liquidation stream hardening** — (a) 250ms event batching per symbol (10-50× load cut, z-score preserved since notional-sums commute); (b) baseline contamination: replace rolling-deque z baseline with multi-day hourly percentile so sustained cascades don't blind the engine mid-event; (c) Binance `forceOrder` breadth: z × venues_confirming / venues_tracked.
  7. **Bench candidates** (liquidity-verified 2026-07-30, add on review): JUP, WLD. Rejected: TRIA/SPACE (<$1M turnover), FET/AI16Z (dead ticker data mid-migration).
  8. **Key hygiene** — Bybit API key pasted in chat 2026-07-30: IP-bind to the server IP on Bybit; withdrawals already disabled. SoDEX secrets still pending rotation (issue #17).

## Deferred — Other (from 2026-07 sessions)
  - SPCX pre-US sub-cap (proposed main.py:2837 07-30, never approved)
  - Darvas box detector, Simons pairs (Phase 4 strategy work)
  - Cascade ABI decode (replace 6/18-decimal notional guessing in valuechain_monitor)
  - Moonshot key recharge (watchdog LLM blind)

## Recent Deployments (continued)
  - **2026-07-27 (pm)** — Log-spam throttle + BASED prune (5447ae0 + server .env)
    - `intelligence/interpreter.py` (5447ae0): insufficient_candles throttled to 1 warning/symbol/5min (was every 5s tick per equity symbol — 10,211 warnings/90min burying real signal). Same rate-limiter idiom as _last_publish_ts.
    - Server `.env`: stale ASSETS override removed (known issue #17) — BASED-USD leverage rejections gone; 32 leverage_set at boot (BTC skipped: open position).
    - Post-restart verified: campaign heartbeat fired + boosted at 10:25:20 unblocked, 0 entry blocks, 0 errors, single process.
  - **2026-07-27** — Consciousness sobering + git state-stomp fix (bbfce92, f1e4fe2)
    - `memory/param_store.py` (bbfce92): clear_ai_param(key) — immediate delete + disk flush. Moods no longer have to wait out their TTL.
    - `main.py` (bbfce92): meta-cognition loop — boot sobering clears meta-cognition-owned params (meta_block_entries, meta_tp_tighten) persisted by a prior process; focused mode releases only keys the pulse itself wrote (_meta_owned set), so ADL's meta_size_mult contraction is never fought by the consciousness organ. Root symptom: stale meta_block_entries survived restart via logs/param_store.json and blocked ALL entries 30+ min — campaign heartbeat fired valid SPCX signals at coherence 3.5 into a wall.
    - Repo hygiene (f1e4fe2): untracked logs/calendar.db, logs/funding_history.json, logs/vault.json (known issue #16).
    - Post-deploy verified: 0 meta_reflex_entry_blocked since boot, campaign trades firing (SPCX short 115.21 → software stop), 0 calendar errors after re-seed, BTC short re-adopted (+$0.47 at check).
  - **2026-07-26 (eve)** — Spine live + cancel-chain root fixes (6a1b52a → 6126ea4)
    - `main.py` (6a1b52a): cybernetic spine — param_store TTL reflexes wire meta-cognition → entries/sizing/TPs (meta_block_entries, meta_size_mult, meta_tp_tighten), funding-carry → sizing (±15%), basket TP1 small-account cap 6%, portfolio trailing lock, trail native-replace throttle (0.25 ATR), XAUT two-tier thermometer.
    - `execution/sodex_client.py` (045c118): cancel chain — numeric orderID + symbolID in replace_stop_order, maker-fallback, _cleanup_orders (reverse symbol_id_map lookup).
    - `execution/sodex_client.py` (5fec167): get_open_orders was blind to the nested API shape ({"data":{"orders":[...]}}) — returned [] forever; every reconciliation loop believed zero open orders while 92 stale stops accumulated.
    - `execution/sodex_client.py` (67710f2): **root cause** — cancel_order JSON key order. Go gateway re-marshals in struct field order (symbolID, orderID); ARIA sent orderID first → signature recovered to garbage address → "API key not found". NO cancel had ever succeeded. Verified vs sodex-tech/sodex-go-sdk-public.
    - `main.py` (ede8a6f): stop-sync crashed on string sides ("SELL") once order visibility was restored; parse BUY/SELL, use stopPrice trigger.
    - `main.py` (6126ea4): stop-sync tighten-only — sync was nullifying the throttled internal trail every cycle by resetting to the lagging exchange stop.
    - Ops: purged 86 stale orders (92 → 6; kept newest 2 per symbol). Post-deploy verified: native_trailing_stop_replaced cancels the old order (first working cancel in ARIA history), meta_reflex_entry_blocked firing (TRUMP/BASED/NEAR), zero position_sync_error.

## Startup Optimizations (applied 2026-06-18)
These 5 fixes ensure every new Claude instance finds ARIA instantly:

1. **Shell alias `aria`** — in `~/.zshrc`: `alias aria='cd /Users/dayodapper/CascadeProjects/ARIA && claude'`
   Typing `aria` drops into project with CLAUDE.md auto-loaded.

2. **Self-contained CLAUDE.md** — Critical kingdom context (this file) is now inlined.
   Previously `CLAUDE.md` deferred to `~/kingdom_prompt.md` for core rules.
   Extended AI Fund Manager spec still lives in `~/kingdom_prompt.md`.

3. **SessionStart hook** — `.claude/settings.local.json` prints on launch:
   git branch, last 2 commits, open positions from logs/aria.log.
   No need to ask "what's the state?"

4. **Memory index trim** — `MEMORY.md` kept under 20 lines (was already lean).
   Only project-level pointers; no ephemeral state.

5. **Consolidated `CLAUDE.local.md`** — Operating procedures merged into this file.
   `CLAUDE.local.md` now points here to avoid duplicate context loading.

## Claude Code Operating Procedures
### Thinking Modes
- Say "ultrathink" in any prompt to trigger deep analysis mode
- Default thinking is enabled for all model calls
- Use "adaptive" for quick checks, "enabled" for complex architecture work

### Tool Concurrency
- Read-only tools (Read, Bash with ls/grep/cat/find) run in PARALLEL
- Mutating tools (Write, Edit, Bash with kill/rm/git push) run SERIAL
- Batch all reads together, then do writes separately

### Task System
- Use TaskCreate for multi-step work (3+ steps)
- Mark in_progress BEFORE starting, completed when done
- Use blockedBy dependencies when order matters
- Prefer TaskList to check status before claiming new work

### Error Handling
- Always check isAbortError before retrying — don't retry user-canceled ops
- Parse token counts from prompt-too-long errors to decide compact vs truncate
- Use TelemetrySafeError for logs that must not contain code/paths

### Agency / Coordinator Mode
- Research phase: spawn parallel agents for independent angles
- Synthesis phase: YOU read findings and write specific specs
- Implementation phase: one worker at a time per file set
- Verification phase: spawn fresh agent with clean eyes
- Never write "based on your findings" — synthesize yourself
- Continue vs Spawn Fresh: high context overlap -> continue, low overlap -> fresh

### Compact / Summarization
- When context window is full, preserve: user requests, file paths, code snippets, errors, pending tasks
- Strip <analysis> blocks after drafting — they are scratchpads
- Always include "Optional Next Step" with direct quotes from user

### Tri-Frame Thinking (Philosopher + Psychologist + Quant Engineer)
Every non-trivial task on ARIA runs through three frames. New Claude instances:
these are not optional garnish — they are how this project thinks. Live capital
is at stake; a frame you skip is the frame that bills you.

**🔍 PHILOSOPHER — "What is true, and why?"**
  - Root cause vs symptom. The empty-body 401 is never the disease — find whose
    IP whitelist, whose schema migration, whose missing event publish.
  - Second-order effects: what does this change break downstream? Who else reads
    this field, this event, this global?
  - Axioms: Chancellor is absolute. Journal is permanent. Fail closed, never open.
  - Grep first, fix later. A hypothesis without a log line is gossip.

**🧠 PSYCHOLOGIST — "Who is emotional, and how does that distort the system?"**
  - The MARKET: fear/greed, liquidation hunts, crowd positioning. Cascades are
    mass psychology made visible — Tier 4/6 exist to read them.
  - The OPERATOR (Dayo): ALL-CAPS = urgency, not precision. When the operator is
    scared (balance zeroed) or euphoric (winning streak), requests skew toward
    action. Your job is correct action, not fast action. Say the hard thing.
  - The SYSTEM: ARIA has moods — recovery mode, meta-cognition blocks, drawdown
    multipliers, conviction decay. A halted system is not a broken one; read its
    state before prescribing. Tilt exists in machines too: after losses the gates
    tighten; after wins the size grows. Know whether the system is thinking
    clearly before you let it trade.
  - Anticipate regret asymmetry: a missed trade is recoverable; a blown account
    is not. When in doubt, the gate stays shut.

**📊 QUANT ENGINEER — "What do the numbers say, at what scale, with what EV?"**
  - Probabilistic impact: WR × payoff, not win counts. Expectancy per trade,
    per gate, per symbol. BTC at 22.5% WR with 0.45 payoff is a bleed, not a
    strategy — the data decides, not the narrative.
  - Number scales: drawdown in PERCENT (8.0 not 0.08), sizes in USD notional,
    fees in bps. Mixing scales is the classic kill shot.
  - Statistical discipline: 3 trades is noise; 30 is a pattern; 300 is policy.
    Never tune a threshold on a sample that fits in one screenshot.
  - Test before deploy: baseline is 29F/1279P (#12). A fix that can't show its
    diff and its tests doesn't ship.

Execution Order:
  1. Philosopher — is my model of the problem true? Root cause proven from logs?
  2. Psychologist — what does this change do to a system/operator under stress?
     Is this request itself coming from fear or greed?
  3. Quant — does the EV survive fees, slippage, and the sample size?
  4. Fix only if all three pass — smallest change, comment the WHY, run tests.
  5. Verify within 60s — logs, not hope.

Output Format:
```
🔍 Philosopher: [assessment]
🧠 Psychologist: [market/operator/system state]
📊 Quant: [numerical impact]
🔧 Fix: [what changed]
✅ Verify: [test + log result]
```

## AI Model
  This project is powered by Kimi K2.6 via Claude Code.
  Base URL: https://api.moonshot.ai/anthropic
  Full kingdom context: ~/kingdom_prompt.md
  One operator. One server. Live capital. Build accordingly.

---

## North Star — The Small Autonomous Fund (set 2026-08-19)
The architecture is already organizational — what evolves is the staffing.
Build toward this SLOWLY, as data proves each step. Nothing here jumps the
queue ahead of positive-expectancy evidence in the journal.

1. **Treasury → ALM desk.** Funding-spread arb, cross-venue collateral
   optimization, Aster margin-eligibility — the accounting department becomes
   the treasurer that MAKES money on the balance sheet, not just protects it.
2. **Shadow journal → counterfactual engine → gate self-tuning.** The data is
   being collected; day-type slicing was the first consumer. Endpoint: gates
   that retune within shrinkage-bounded limits, watchdog as auditor.
3. **Watchdog + digest → research department.** Today it hunts leaks; the
   EV-scan discipline (materiality bars, n≥10 counterfactuals) is already the
   scientific method. Give it the mandate to propose NEW signals against
   shadow-journal evidence and it becomes an alpha researcher.
4. **Router v2 → best execution.** The shadow-dual dataset answers "which
   venue" with data; graduation flips routing when earned.
5. **The kingdom as a fund.** ARIA (execution + treasury), AUGUR (revived,
   strategy sleeve), AI FM (PM above them), Chancellor (risk committee).
   Departments: research, trading, accounting, risk, ops — each already has
   a seed in the codebase.

### Org chart and growth doctrine (set 2026-08-19 — VSM/Beer, Simon, Ashby)
  Kingdom map (Viable System Model): S1 operations = execution sleeves (SoDEX
  book, Aster sleeve, future AUGUR); S2 coordination = router, param store,
  cooldown registries; S3 control = Treasury; S3* audit = shadow journal +
  watchdog; S4 intelligence = EV scan / digest / future research dept; S5
  policy = Chancellor + these hard rules; algedonic channel = Chancellor veto
  + watchdog fix authority. One VSM function per department — if a module does
  two, split it. Every NEW department MUST follow
  `docs/DEPARTMENT_TEMPLATE.md`: zero-I/O brain module with injected callables,
  exactly one splice point in main.py, a kill switch whose False state
  reproduces the pre-module system exactly, own telemetry namespace, own test
  file — plus the variety budget (kill switch + telemetry + digest coverage +
  designed-events entry ship WITH the module; no unobserved degrees of
  freedom).

### The 90-day gate, statistically defined (set 2026-08-19 — Aronson)
  "Positive expectancy" is a test, not a phrase: a bootstrap 95% CI (≥10k
  resamples) over journal daily PnL must EXCLUDE zero before any North-Star
  step graduates from doctrine to trading behavior. Any retune/research
  proposal must carry n, effect size, and a multiple-comparison
  acknowledgment (how many slices were examined before this one looked
  significant). One good week proves nothing.

Full potential: strategies proposed by research, sized by conviction,
executed by venue-optimal routing, accounted by the treasury, vetoed by the
Chancellor, audited by the watchdog — Dayo as GP reading the digest over
coffee instead of grepping logs at 1am.

The honest gap between here and there isn't code. It's ~90 days of the
current machine proving, in the journal, that its expectancy is positive.
Plumbing is done. Now the numbers have to speak.

---

## AI Fund Manager — Implementation Roadmap (Next Build)
Full spec lives in `~/kingdom_prompt.md`. This is the summary.

An autonomous layer ABOVE the ARIA trading engine.
AI FM reads ARIA signals, manages a separate budget, and trades with context-awareness
that the rule-based engine cannot match: correlation, win streaks, budget state, world alignment.

### Core Rule
AI FM never touches execution. It writes to param_store. Engine reads param_store.
No USD amounts hardcoded anywhere. All sizing from will probability and param_store percentages.

### Build Order
  Phase 1: intelligence/world_model.py + intelligence/valuechain_intelligence.py
  Phase 2: intelligence/cascade_buildup.py (5-signal anticipation)
  Phase 3: intelligence/calendar_intelligence.py
  Phase 4: intelligence/will_engine.py (Kant x Nietzsche x World)
  Phase 5: intelligence/sector_rotation.py
  Phase 6: intelligence/ai_fund_manager.py (full integration)
  Phase 7: risk/param_store.py extended (AI-writable params with expiry)

### LLM Assignment
  Slow analysis (30min):    kimi-k2.6
  Fast signal eval (<3s):   deepseek-chat
  Kant/Nietzsche verdicts:  kimi-k2.6
  Calendar enrichment:      kimi-k2.6

### Absolute Safety Rules
  NEVER delete any file. Deletion requires 3x explicit written approval from Dayo.
  AI FM never calls execution functions directly -- param_store only.
  All param overrides expire. The AI cannot permanently alter system behaviour.
