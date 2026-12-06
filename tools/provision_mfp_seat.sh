#!/bin/bash
# provision_mfp_seat.sh — new MFP seat provision kit (GOV-T3-2, 2026-12-06).
#
# Creates the state root + prop.env for a new MyFundedPerps seat from the
# universal echo-receiver template (CEO-3 B.5) hardened by the new-10k
# provisioning law:
#   PROP_RHO_BOX=0.25, PROP_EVAL_TRADFI_MIN_RISK_USD=14,
#   PROP_MAX_POSITIONS>=4, PROP_CAPITAL_SURPLUS=1 — at birth, not after
#   the first wound (the mfp_stock2 floor/rho lock is the counterexample).
#
# "Echo receiver" is not a flag — PROP_ECHO_RECEIVER does not exist in
# code and never should (dead-wire class). The seat receives the firm's
# echoes through the shared book_view plane (GIDEON P3 flip broadcast,
# P5 concentration guard, P6 sibling loss quarantine) the moment
# PROP_BOOK_VIEW_PATH + PROP_BOOK_VIEW_FIRM point at the company plane.
#
# Governor-only steps (this script refuses to do them):
#   1. PURCHASING the account (money moves are Governor-lane).
#   2. Filling PROP_ACCOUNT_ID / PROP_API_KEY (credentials).
#   3. Setting PROP_INITIAL_BALANCE / PROP_INTERNAL_FLOOR_USD from the
#      real equity line (internal floor = $25 above the firm breach).
#   4. Launching: /root/restart_seat.sh <STATE_ROOT>   (full path —
#      the script is not on PATH).
#
# Usage: provision_mfp_seat.sh <seat_name>   (e.g. mfp_10k2)
set -eu

NAME="${1:-}"
[ -n "$NAME" ] || { echo "usage: $0 <seat_name>"; exit 2; }
case "$NAME" in
  *[!a-z0-9_-]*) echo "bad seat name: $NAME"; exit 2 ;;
esac

ROOT="/root/prop_harness_state_${NAME}"
ENV="$ROOT/prop.env"

if [ -e "$ENV" ]; then
  echo "REFUSE: $ENV already exists — never overwrite a seat's env."
  exit 1
fi

mkdir -p "$ROOT/program" "$ROOT/accounts/acct1"

cat > "$ENV" <<'EOF'
# ── __NAME__: MyFundedPerps universal echo-receiver (GOV-T3-2 2026-12-06) ──
# Template: CEO-3 B.5 + new-10k provisioning law (rho 0.25 + floor 14 +
# MAX_POSITIONS>=4 + SURPLUS=1 at birth). Buy-side only — the book has no
# attacker problem this seat needs to solve; it listens (book_view firm
# plane: P3 flip broadcast / P5 concentration / P6 loss quarantine) and
# harvests the cleanest cohort on both classes.
#
# GOVERNOR-ONLY before launch:
#   [ ] purchase complete (Governor-lane, money moves)
#   [ ] PROP_ACCOUNT_ID + PROP_API_KEY filled from the MFP dashboard
#   [ ] PROP_INITIAL_BALANCE = first equity read
#   [ ] PROP_INTERNAL_FLOOR_USD = equity - line, $25 ABOVE the firm breach
#       (10k Select: breach $9,700 -> internal $9,725 -> floor = eq - 9725)
# Launch: /root/restart_seat.sh __ROOT__

PROP_ENABLED=true
PROP_VENUE=mfp
PROP_ACCOUNT_ID=__FILL_ME__
PROP_API_KEY=__FILL_ME__
PROP_OUTBOX_ENABLED=true
PROP_OUTBOX_TRANSPORT=local
PROP_OUTBOX_PATH=/root/ARIA/signals/prop_outbox.jsonl
PROP_PROFILE=evaluation
PROP_OVERFLOW_ONLY=0
PROP_CAPITAL_SURPLUS=1

# Shared firm plane (the echo receiver's ears — GIDEON P3/P5/P6).
PROP_LOSS_VETO_PATH=/root/prop_harness_state/program/loss_veto.json
PROP_BOOK_VIEW_PATH=/root/prop_harness_state/program/book_view.json
PROP_BOOK_VIEW_FIRM=mfp

# Floor: FILL AT BIRTH from the real equity read (see header).
PROP_INITIAL_BALANCE=__FILL_ME__
PROP_INTERNAL_FLOOR_USD=__FILL_ME__

# Sizing (provisioning law): rho 0.25 + tradfi min risk 14 at birth.
PROP_R_BASE_USD=40
PROP_R_MAX_USD=45
PROP_EVAL_DAILY_BUDGET_USD=150
PROP_EVAL_TREND_BUDGET_USD=150
PROP_EVAL_TRADFI_ACCOUNT_RISK=0
PROP_EVAL_TRADFI_MIN_RISK_USD=14
PROP_RHO_BOX=0.25

# Universe & floors (B.5 receiver): mixed book, buy-side only, both class
# floors at the paying cohort, slot reserve 2 so the book always has room
# for a fresh echo.
PROP_ASSET_CLASS=mixed
PROP_ALLOW_SIDES=buy
PROP_CRYPTO_DENY_SYMBOLS=
PROP_MAX_POSITIONS=4
PROP_SLOT_RESERVE=2
PROP_TRADFI_MIN_COH_FIRE=3.7
PROP_CRYPTO_MIN_COH_FIRE=5.2
PROP_EVAL_COH_BIG=7.5
PROP_EVAL_COH_BIG_TRADFI=3.5
PROP_SYMBOL_MIN_COH_FIRE=

# Execution & protection rails (same PR #68/#69 stack as the live seats).
PROP_MAKER_ENTRY=0
PROP_MFP_TP_RUNGS=1
PROP_MFP_PROTECTIVE_TP=1
PROP_MFP_ORPHAN_OPENER_SWEEP=1
PROP_MFP_CANCEL_BEFORE_REPLACE=1
PROP_MFP_TP_RUNG_TRIM=1
PROP_LOCKED_SURPLUS_MUTE=1
PROP_POST_WIN_COOLOFF=1
PROP_LIVE_PEAK_LOCK=1
PROP_LIVE_PEAK_LOCK_RUNGS_R=0.5:0.5,0.65:0.60,0.85:0.70,1.0:0.80
PROP_LIVE_PEAK_LOCK_MIN_FLOOR_USD=5
PROP_LIVE_PEAK_LOCK_RESIDUAL_FLOOR=1
PROP_OFFENSE_PARTIAL_RUNGS_R=1.0:0.25,2.0:0.25
PROP_EARLY_TIGHTEN_AGE_BYPASS_MFE_R=0.5
PROP_EARLY_TIGHTEN_AGE_BYPASS_STAGES=live_peak
PROP_FAMILY_OPPOSITE=1
PROP_FAMILY_OPP_COH_LAMBDA=1.15
PROP_FAMILY_OPP_COH_DELTA=0.50
PROP_FAMILY_OPP_KAPPA_BOOST=1.00
PROP_BANK_REQUIRE_PROFIT_LOCK=1
PROP_EARLY_TIGHTEN_BANK_FAIL_CLOSED=1
PROP_REBASE_BEFORE_SYNC=1
PROP_REBASE_SYNC_SEED=1
PROP_OFFENSE_PARTIAL_UPNL_GUARD=1
PROP_OFFENSE_PARTIAL_MIN_RESIDUAL_USD=12
PROP_CLOSE_SNAPSHOT_REL_TOL=1
PROP_POST_LOSS_COOLOFF_ASSET_TTL_S=900
PROP_MFP_OFFENSE_PARTIAL_SINGLE_RUNG=1
PROP_SURPLUS_DENY_REASONS=gate:htf_counter_trend
PROP_BOOT_BIRTH_SPACING_S=60
PROP_BOOT_BIRTH_SPACING_WINDOW_S=600
PROP_TAP_MFP_MARKET_FILTER=1
PROP_VENUE_TREND_ABORT=0
PROP_FLOOR_ANCHOR_BUFFER_USD=5
PROP_HARD_ZERO_HEADROOM_USD=10
EOF

sed -i '' "s|__NAME__|$NAME|g; s|__ROOT__|$ROOT|g" "$ENV" 2>/dev/null \
  || sed -i "s|__NAME__|$NAME|g; s|__ROOT__|$ROOT|g" "$ENV"

chmod 600 "$ENV"
echo "PROVISIONED $ROOT"
echo "  env: $ENV (chmod 600, placeholders __FILL_ME__)"
echo "Governor-only remaining: purchase -> credentials -> balance/floor ->"
echo "  /root/restart_seat.sh $ROOT"
