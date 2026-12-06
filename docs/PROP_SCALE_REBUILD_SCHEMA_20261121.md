# Prop Harness — Scale-Hardening + BE-Rebuild Schema (2026-11-21)

Driver: Governor order after the TRX turbo-seat audit ("fix all edge cases
systematically with structural engineering ... produce schema with offensive
bonus — close at break even and rebuild at lower price so signal is not lost").

Evidence base: prop_harness_state_turbo TRX short (26,638.65 qty, entry
0.30173, stop 0.305122, risk $7.33, coh 8.0): 7 reload_placed (better-price,
~$2.42 each from harvested risk), 8 protection_resized (invariant trigger,
place-first verified), 1 bracket_size_synced trim (+$0.19), early_tighten
MFE floor refusing correctly (peak 0.093R < 0.5R).

Doctrine binds: no-shadow-only law (fixes ship LIVE, kill switch, fail-open);
structural-book no-touch (reload funding invariant is PROVEN — pinned, never
widened); one bracket per asset per seat (main.py:535-555).

---

## PART A — SCALE HARDENING (fixes; ship LIVE, kill-switched, fail-open)

### A1 — Reload naked window (fill→resize gap)

Wound: reload_bracket (executor.py:1196-1234) fires a MARKET IOC add; the
venue stop still covers the OLD qty until the next reconcile growth branch
(sync_bracket_size :883-903). Reconcile cadence 15s (config.reconcile_s:300)
+ loop sleeps → the add delta rides under-protected up to ~20s. At 10x size
the delta is ~$7k notional naked per add.

Fix: synchronous post-fill resize INSIDE reload_bracket. After place_orders
succeeds: one position read (confirm filled qty), then resize_protection at
(venue qty) immediately. Window: ≤20s → sub-second. Read failure → journal
reload_sync_resize_deferred, reconcile growth branch is the backstop
(existing, untouched). resize is place-first — a duplicate reconcile resize
seconds later is a safe no-op (same trigger, twin-cancelled).

| field | value |
|---|---|
| Owner | ProprExecutor.reload_bracket |
| Trigger | reload place_orders success |
| Action | position read → resize_protection(grown qty, current stop) |
| Backstop | reconcile growth branch (sync_bracket_size) retries forever |
| Telemetry | reload_sync_resized / reload_sync_resize_deferred / _failed |
| Kill | PROP_RELOAD_SYNC_RESIZE_ENABLED=0 → legacy (reconcile-only) |
| Splice | prop_harness/executor.py reload_bracket, post :1233 |
| Pins | fill→resize same call; read-fail → defer event + reconcile catches |

### A2 — Reload margin preflight

Wound: eval_margin_cap_frac (0.30) binds place_bracket (:708) but NOT
reload_bracket. Reload qty = risk/stop_dist — tight stops mint huge qty;
at scale the add either venue-rejects (wasted 429-eligible act call, signal
lost) or eats the margin the next fresh entry needs.

Fix: reload_bracket gains the same margin verdict before budget.commit:
projected_margin = (venue_qty + add_qty) × mark / asset_leverage;
refuse when projected > eval_margin_cap_frac × equity OR > available.
Fail-closed refuse: bracket untouched, signal consumed honestly.

| field | value |
|---|---|
| Owner | ProprExecutor.reload_bracket (pre-commit gate) |
| Trigger | every reload attempt |
| Action | refuse → reload_margin_refused {projected, cap, equity} |
| Backstop | venue reject + budget.release (existing fail-closed) |
| Kill | PROP_RELOAD_MARGIN_PREFLIGHT_ENABLED=0 → legacy |
| Splice | executor.py reload_bracket between :1194 and :1211 |
| Pins | over-cap refuse; at-cap pass; unknown equity/leverage → refuse |

### A3 — Reload clip guard (size-class hygiene)

Wound: single MARKET IOC add; at bigger clips the add self-impacts and
"better price" degrades up the ladder.

Fix: PROP_RELOAD_CLIP_MAX_USD (notional per child; 0 = legacy single clip).
Add notional > cap → sequential IOC children ≤ cap; mark re-read before
each child; abort remaining children when mark moves against side >
PROP_RELOAD_ABORT_BPS (default 25) from first child fill. Per-child
budget commit/release; A1 resize after the LAST child (children are
atomic-fast; reconcile backstops any mid-ladder crash).

| field | value |
|---|---|
| Kill | PROP_RELOAD_CLIP_MAX_USD=0 (default) → legacy bit-for-bit |
| Telemetry | reload_clip_split {children, aborted, slippage_bps} |
| Splice | executor.py reload_bracket order-placement block |
| Pins | split math; abort on adverse drift; 0-cap = single clip identical |

### A4 — Twin-stop sweeper

Wound: resize cancel-scan failure leaves an oversized twin stop
(protection_resized cancel_scan_error). Benign today (reduceOnly clips),
untidy at size: twins double the trigger-rate surface on partial fills.

Fix: reconcile pass — per asset with a live bracket, >1 stop_market open →
cancel all but the stop whose trigger == bracket.current_stop (fall back:
newest). Ambiguous trigger parse → skip (fail-closed, never cancel the
wrong leg).

| field | value |
|---|---|
| Owner | HarnessEngine.reconcile (post sync_bracket_size) |
| Kill | PROP_STOP_TWIN_SWEEP_ENABLED=0 |
| Telemetry | stop_twin_swept {asset, cancelled} |
| Splice | prop_harness/main.py reconcile loop after :291 |
| Pins | twin cancelled; singleton untouched; parse-fail skip |

### A5 — Risk-invariant pins (tests only, no code)

The proven invariant: venue-facing risk_usd ≤ birth risk + realized_booked,
because reload_size = risk_released × frac (eval_profile.py:1199) and
risk_released only grows on trims/rebases. Pin as property tests:
arbitrary interleavings of reload/trim/rebase/BE-arm never breach the
birth budget line; reload_size ≤ risk_released always; tightened_stop is
monotone tighten-only across any sequence.

---

## PART B — OFFENSIVE BONUS: BE-REBUILD CONVEYOR

The Governor's mechanism: a grown bracket that scratches at breakeven has
PROVEN the level defends and PROVEN the signal had followers — dying there
discards both. Convert the scratch into a resting limit at the lineage's
best entry-side level: the market retraced to us once; if it offers the
better price again, the position re-forms at a better basis with the same
defended stop. A free option — unfilled rebuilds cost nothing.

TRX instantiation: avg entry 0.30173, adds filled higher (better for
shorts). Price retraces to 0.30173 → BE scratch (defense worked, $0 lost).
Conveyor arms a resting SELL limit at the lineage's best add level
(~0.302-0.303) with the BIRTH stop 0.305122. Price rallies back → short
re-born at a better average than the original, full risk line restored
from the released budget.

### B1 — Scratch classification (the gate that decides rebuild eligibility)

| field | value |
|---|---|
| Owner | brains/rebuild.py `scratch_verdict(bracket, exit_px) -> dict|None` (pure) |
| Trigger | reconcile close detection (main.py:345 closed_external stamp) |
| Class IN | exit reason ∈ {stop, breakeven, bank_protected, trail} AND |exit − entry_ref| ≤ PROP_REBUILD_BE_BAND_PCT (0.20%) AND (reloads ≥ 1 OR risk_released > 0) |
| Class OUT | full-loss stop (exit beyond entry away from BE band — thesis damage; fresh-signal path owns re-entry), manual/external closes, TP-ladder completions (money already banked — reload path owns continuation) |
| Telemetry | rebuild_scratch_classified {in/out, reason} |

### B2 — Rebuild arm

| field | value |
|---|---|
| Owner | brains/rebuild.py `rebuild_level(lineage)` + executor arm path |
| Level | SHORT: lineage's HIGHEST add fill (best basis); LONG: LOWEST. Never worse than the scratch exit. Lineage fills recorded per bracket from birth (add `fill_prices` list on bracket registry rows — additive field). |
| Stop | lineage BIRTH stop_price (the defended level), NEVER the BE current_stop — a rebuild born with its stop at entry is a self-scratch |
| Risk | birth risk_usd, drawn from the post-scratch released budget via the normal place_bracket cap chain — no special money |
| Coherence gate | last tap signal for asset+side ≥ eval_coh_big within PROP_REBUILD_SIGNAL_TTL_S (900s); harness keeps a last-coherence cache per asset written at every _execute_signal. No live signal → no arm (the Governor's condition: rebuild exists to not LOSE a live signal, not to resurrect dead ones) |
| Order | maker limit (GTX post-only via _place_maker_entry :197 machinery), GTC, reduceOnly False |
| Registry | rebuild lineages live in prop_positions.json sibling register (survives restarts) keyed {asset}:{side}:{birth_ts} |

### B3 — Rebuild lifecycle guards

| guard | rule |
|---|---|
| max rebuilds | PROP_REBUILD_MAX_PER_LINEAGE (default 2) |
| cooloff | PROP_REBUILD_COOLOFF_S (default 300) between scratch and arm |
| steamroller backoff | a rebuild that ALSO scratches sub-0.5R MFE doubles the cooloff per cycle (300→600→1200), cap 3 scratches/lineage/UTC day → lineage retired (the level is exit liquidity for flow — stop feeding it) |
| level staleness | unfilled resting rebuild cancelled when mark moves > PROP_REBUILD_STALE_PCT (1.5%) from level, or TTL 4h, whichever first |
| fresh same-side signal while resting | RE-PRICE the rebuild to the signal level when better (cancel/replace; entry orders carry no protection race) — the conveyor and the tap never fight |
| fresh OPPOSITE-side signal | cancel rebuild immediately (thesis flip), lineage closed |
| seat guards | all existing place_bracket gates bind the FILL birth (drawdown band, max_positions, slot reserve, capital_block) — the resting order is free, the fill pays full admission |

### B4 — Rebuild fill adoption

Wound class avoided: the fill lands with NO open bracket (the old one is
closed_external). Reconcile gains a branch before absence-classification:
venue position present + no open bracket + matching resting rebuild lineage
→ birth the bracket from the lineage register (entry=fill px, stop=birth
stop, risk=armed risk, reloads=0, lineage_id carried, rebuilds_used
incremented), resize_protection places the birth stop at venue size in the
same pass. No lineage match → legacy orphan handling untouched.

| field | value |
|---|---|
| Owner | HarnessEngine.reconcile (new branch pre-:345) |
| Telemetry | rebuild_armed / rebuild_repriced / rebuild_cancelled {reason} / rebuild_filled / rebuild_adopted / lineage_retired {scratches} |
| Kill | PROP_REBUILD_ENABLED=0 → zero arms, zero orders, legacy bit-for-bit (resting orders of a killed flag are cancelled at boot — never orphan a resting entry across a flag flip) |
| Splice | brains/rebuild.py (pure, zero-I/O, department template) + executor.py (arm/reprice/adopt) + main.py (reconcile branch + coherence cache write at :531) |

### B5 — Doctrine notes (why this is not martingale)

- Rebuild risk is a FRESH budget line admitted by the full gate stack after
  a scratch that RELEASED everything — capital commitment at any instant
  never exceeds one birth budget. The reload invariant (A5) is untouched:
  reloads fund from harvested risk inside a LIVING bracket; rebuilds are
  new brackets born from dead ones.
- Steamroller backoff is the anti-martingale: repeated scratches retire the
  lineage exponentially. The conveyor buys the same thesis at better prices
  a bounded number of times, then walks away.
- Unfilled rebuilds are free options: maker-only, cancel-on-stale, zero
  capital at rest.

---

## PART C — SEED-GEOMETRY TRACKER (Governor 2026-11-21 addendum)

Observation (Governor, live on the TRX trade at −2): "for trades with adds,
if the first stoploss was used the BE tracker should also track the first
take profit at seed size — the current size of trades moves with the BE."

Mechanics of the distortion (short frame): adds fill at BETTER prices →
blended entry rises toward price → blended BE sits closer to the tape than
the seed entry. The grown bracket scratches at blended BE at levels where
the SEED was still red and its TP1 never tested. Size drags the BE toward
price; the thesis dies untested exactly when the adds were most right.

Existing plane to extend (NOT reinvent): mfe_peak_r is already birth-R
quantity-blind (config.py:188). What does NOT exist: the seed's TP1 LEVEL
as a tracked threshold. r_moved measures travel in R; nothing records
"price reached the first rung the seed was born with."

### C1 — Seed ledger (stamped at birth, never rebased)

| field | value |
|---|---|
| Owner | place_bracket birth path — writes `seed` block onto the bracket registry row: {qty, entry_ref, stop_price, tp1_price, seed_r_usd} |
| Invariant | adds/rebases/trims NEVER touch the seed block; entry_ref keeps rebasing for blended math (both planes coexist — blended = capital protection, seed = thesis proof) |
| Tracker | seed_tp1_reached (bool, first touch of seed.tp1_price by mark), seed_mfe_r (quantity-blind, seed stop distance denominator — equals mfe_peak_r while adds haven't moved birth geometry; kept distinct so a future seed-specific ruler never forks the meaning of mfe_peak_r) |
| Telemetry | seed_tp1_reached {semantic_id, asset, age_s, seed_mfe_r} once per bracket |

### C2 — Two-class scratch semantics (feeds B1 directly)

A blended-BE scratch is no longer one class:

| class | condition | meaning | handler |
|---|---|---|---|
| UNTESTED scratch | blended-BE exit AND NOT seed_tp1_reached AND seed_mfe_r < 0.5 | adds were right, thesis never tested — price came back to offer better levels | B2 rebuild conveyor — PRIMARY fuel |
| PROVEN giveback | blended-BE exit AND seed_tp1_reached (or seed_mfe_r ≥ 0.5) | thesis was tested and paid at seed scale; the giveback is real | bank/trail doctrine owns; rebuild still legal but at FULL cooloff, half risk (it already had its chance) |

### C3 — What the seed tracker must NEVER do

Never move the grown bracket's stop. Seed geometry judges PROOF; blended
geometry protects CAPITAL. A seed-TP1 reach arms nothing by itself — it
reclassifies the scratch and feeds the reload/rebuild verdicts. Stops stay
tighten-only on the blended plane (A-parts untouched).

| field | value |
|---|---|
| Kill | PROP_SEED_TRACKER_ENABLED=0 → no seed block written, B1 classification falls back to single-class (legacy semantics) |
| Splice | executor.py place_bracket (birth stamp) + brains/eval_profile.py (seed_mfe_r pure helper beside ratchet_mfe_peak_r) + reconcile mark pass (first-touch setter) |
| Pins | seed block frozen across 7-add simulated ladder; blended BE moves, seed block doesn't; UNTESTED vs PROVEN classification matrix; kill-off = no seed fields anywhere |

---

## Verification plan (on ratification, before any deploy)

1. Unit pins: A1 same-call resize + defer path; A2 refuse/at-cap/unknown
   legs; A3 split/abort/legacy; A4 sweep/skip; A5 property invariant;
   B1 class in/out matrix; B2 level selection (short-best/long-best,
   never-worse-than-scratch); B3 backoff ladder + stale cancel + reprice +
   flip-cancel; B4 adopt vs orphan fallthrough; C1 seed-block freeze across
   adds; C2 UNTESTED/PROVEN classification matrix; C3 kill-off bit-for-bit.
2. Host suite: `.venv/bin/python -m pytest -p no:pytest_ethereum -q
   --ignore=tests/test_basket_tp.py` green on both sides of scp (md5).
3. Deploy: harness seat restarts (prop_harness.main per state dir), NOT the
   ARIA main process. Open-book seat restarts are the designed adoption
   path (2026-11-14 precedent: turbo2 re-adopted 6 xyz: cleanly).
4. Post-restart watch 30 min: next reload on any seat shows
   reload_sync_resized; first scratch shows rebuild_scratch_classified;
   zero reload_margin_refused on current-size clips (preflight must be
   silent at today's scale — it binds only at 10x).

## Decision points for the Governor (not assumed)

1. B-part default: LIVE-on-ship per the no-shadow-only law, or shadow-arm
   (rebuild_scratch_classified + would-be levels journaled, zero orders)
   for one week first? My recommendation: shadow-arm ONE week — B is a new
   trade class, not a fix; A-parts ship LIVE immediately.
2. PROP_REBUILD_MAX_PER_LINEAGE default 2 and band 0.20% — sized for the
   $5k eval box; the 150k Giant box re-derives both from its own DD.
3. A3 clip cap stays 0 (legacy) until a seat trades >$25k clips — the
   machinery ships inert.

## DO-NOT-TOUCH

reload funding invariant (harvested-risk-only). MFE floor gates
(0.5R/1.0R). place-first resize ordering. CBRS-USD routing. turbo2 seat
(Governor decision pending). ARIA main.py — this schema is harness-side
only.
