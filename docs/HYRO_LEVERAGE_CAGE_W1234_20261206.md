# Hyro Leverage Cage — W1/W2/W3/W4 Spec (2026-12-06)

Governor directive: "giant leverage is possible — ultrathink how our harness can help
us safely use leverage mechanically… if we invalidate quick and re-enter behind our
entries we boost the right tail" + "use mathematics and physics to develop formulas
for this cage" + "GO SHIP".

Deployed: ad4b8c8 + 0dbf4db, hyro_5k seat only. Kill switches per workstream below.

## The formula frame

Risk-anchored sizing: N = R/s, M = R/(s·L) where R = risk USD, s = stop distance,
L = leverage, N = notional, M = margin. On the 5k seat: R = $40, margin cap m̄ = $1,479
(30% of equity). L = 10 makes stops as tight as s_min = R/(m̄·L) = 0.27% expressible
at full risk — higher leverage does not add risk, it makes TIGHTER stops expressible
under the margin cap. The cage uses leverage for capital efficiency, never for size.

## W1 — Leverage venue-truth + policy cap

- provision_leverage queries the venue's own leverage_limits (Hyro raw ceilings:
  BTC/ETH/XAU/XAG 150x, most alts 25x) and clamps hyro-only at
  `max_leverage_cap` (env PROP_MAX_LEVERAGE_CAP, default 10).
- 10x is a POLICY cap (Hyro platform guidance), not API-enforced on sim.
- Open item: order-time `_LEVERAGE_CAP = 5.0` (hyro_client.py:65) still clamps new
  orders to 5x; provision pins 10x. Governor decision pending.

## W2 — Sweep re-entry (quick-invalidation recycler)

Doctrine: a fast invalidation is information, not just a loss — the level was probed
and rejected. Re-enter BEHIND the old entry, smaller, once, mechanically.

- Arm condition: bracket closed with realized_pnl < 0, hold time ≤ τ (1200s),
  parseable birth geometry (entry_ref, stop_price, risk > 0).
- Trigger: mark reclaims entry_ref (buy: mark ≥ entry_ref; sell mirrored).
- Geometry: w = entry_ref − birth_stop; re-entry level = entry_ref − κ·w (κ=0.30);
  stop = birth stop; distance = (1−κ)·w; qty from risk = 0.5 × R_parent.
  Total idea risk ≤ 1.5R (parent 1R + re-entry 0.5R).
- Carrier: seeds `source="sweep_reentry"` rows into the EXISTING rebuild conveyor
  (brains/rebuild.py + executor lineage machinery) — the conveyor already owns the
  proven resting-limit lifecycle (cooloff → arm ONE GTC maker limit → knife guard →
  fill-adopt with protection legs → failure flattens). W2 avoids the 09-28 late-fill
  orphan class by never owning orders itself.
- Conveyor adaptations for sweep rows: bypass fresh-signal/coh arm gate (the reclaim
  IS the admission signal); scratch_notional 0; true_risk = 0.5×R_parent;
  scratch_class "untested"; ONE-SHOT terminal semantics (stale/TTL/venue-reject →
  cancelled, never re-cooloff); parent_sid dedupe; skip seed if a live lineage covers
  (asset, side); consume watcher if a tap re-owns the idea.
- Watcher store: sweep_reentry.json, TTL 7200s, terminal rows pruned after 3×TTL.
- Kill: PROP_SWEEP_REENTRY_ENABLED=0. Knobs: _TAU_INVAL_S, _KAPPA, _RISK_FRAC, _TTL_S.

## W3 — MAE-conditional de-risk

Doctrine: a trade that went deep underwater (trough ≤ −0.6 birth-R) and recovered to
halfway-to-TP1 is a damaged trade the market repaired — bank half, stop the rest at
fee-positive breakeven. Distinct class from the trail (owns clean winners) and the
stop (owns unrecovered losers).

- Fire rule (BOTH legs, one shot): mae_trough_r ≤ arm_r (−0.6) AND mark crosses
  halfway = entry ± 0.5×(TP1 − entry). TP1 resolution: seed.tp1_price preferred,
  else 2R fallback (entry ± 2.0×w).
- Action: reduce_position 50% of venue qty + _stop_resize residual to fee-positive
  BE (ep.fee_positive_be, mult 2.2). One-shot `mae_derisked` stamp.
- Guards: kill switch (PROP_MAE_DERISK_ENABLED=0 = legacy bit-for-bit), evaluation
  profile only, qty_after > 0, residual notional ≥ $12, reduce failure → no stamp +
  mae_derisk_failed event.
- Splice order (load-bearing): BEFORE the BE/trail writers in the mark loop so the
  resized residual is what they guard that tick.
- Knobs: PROP_MAE_DERISK_ARM_R, _HALFWAY_FRAC, _REDUCE_FRAC, _MIN_RESIDUAL_USD.

## W4 — Hyro venue-contract fixes

- Tick-size snap in `_translate_leg` via `_round_price` (Decimal ROUND_HALF_UP to
  priceFilter.tickSize) — was rejecting every hyro entry with retCode 10001.
- GET sign-ordering fix: signed the sorted query string but sent raw params → 10004;
  now sends the same sorted dict that was signed.

## Composition with floor 3.6

Coh floor 3.6 (all THREE envs: CRYPTO_MIN_COH_FIRE + ARB_CRYPTO_BUY_FLOOR +
ARB_CRYPTO_SELL_FLOOR — the arb floors bind independently) admits more taps →
W2 recycles the quick invalidations at half risk → W3 monetizes deep recoveries →
rebound brain counts defended-level cycles into cohort evidence. Entries cheaper,
invalidations recycled, recoveries banked, right tail kept by the trail.

## Incident class recorded

provision_leverage NameError (bare `config` vs `self.config`) killed the seat at
first W1 boot — the cap path had never executed in tests. Rule: any boot-called code
path gets an EXECUTION pin (tests/prop_harness/test_provision_leverage_cap.py runs
the real provision loop), not just unit pins of its helpers.

## Verification evidence

- 120 leverage_provisioned at exactly 10x post-boot; 0 tracebacks.
- First W2 cycle live same-day: ARB −2.60 quick invalidation → armed (393.9s) →
  reclaim trigger → resting limit 0.3w behind entry at $20 risk, venue-confirmed.
- First Giant win same-day: BTC +48.22, venue trade record matches journal exactly.
