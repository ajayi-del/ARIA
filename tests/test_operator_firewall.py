"""Operator crypto firewall pins (Governor 2026-09-26; same-day shorts
amendment — "firewall manual shorts too": his 40x short scalps were being
adopted and software-stop-managed on a live book).

A crypto position (long OR short) carrying no ARIA journal intent
(approved+open entry in the last 7 day-files) and no in-flight ARIA entry
is the OPERATOR's manual trade: telemetry plane only, NEVER PositionManager.
_operator_long_firewall_verdict is the pure classification predicate; the
journal scan + pending-entry check live at the call sites (boot sync, 5s
untracked loop). Fail-safe direction is ADOPT: managing his trade by
accident beats a naked ARIA orphan.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402


def _v(side="long", category="crypto", intent=False, pending=False, enabled=True):
    return main._operator_long_firewall_verdict(side, category, intent, pending, enabled)


class TestOperatorLongFirewallVerdict:
    def test_operator_crypto_long_classified(self):
        # The directive class: his manual BTC/ETH/etc long, no ARIA intent.
        assert _v() is True

    def test_kill_switch_off_adopts(self):
        assert _v(enabled=False) is False

    def test_short_also_operator(self):
        # Same-day amendment: the directive was extended to his manual
        # shorts (40x scalps were adopted + software-stop-managed).
        assert _v(side="short") is True

    def test_equity_long_never_operator(self):
        assert _v(category="equity") is False

    def test_commodity_long_never_operator(self):
        assert _v(category="commodity") is False

    def test_journal_intent_adopts(self):
        # ARIA's own prior-process trade (journal carries the approved+open
        # entry) — adopt with stops at every boot.
        assert _v(intent=True) is False

    def test_pending_entry_adopts(self):
        # ARIA is filling this symbol right now — never release mid-fill.
        assert _v(pending=True) is False

    def test_fail_safe_combination(self):
        # Doubt on any leg = adopt. intent=True is the journal-error path.
        assert _v(intent=True, pending=True) is False
        assert _v(side="short", intent=True) is False

    def test_every_leg_required(self):
        # Flipping exactly one leg away from the operator class must adopt.
        # side is NOT a distinguishing leg post-amendment (both sides
        # firewall); category/intent/pending/enabled still are.
        base = dict(side="long", category="crypto", intent=False,
                    pending=False, enabled=True)
        assert _v(**base) is True
        assert _v(**dict(base, side="short")) is True
        for key, bad in (("category", "equity"),
                         ("intent", True), ("pending", True),
                         ("enabled", False)):
            alt = dict(base)
            alt[key] = bad
            assert _v(**alt) is False, key


class TestFirewallKnob:
    def test_knob_default_on(self):
        from core.config import Settings
        assert Settings().operator_long_firewall_enabled is True

    def test_floor_knob_untouched(self):
        # W1 and W2 are independent workstreams riding one deploy.
        # Re-encoded 2026-12-19: the floor moved 100→250 (12-18 fee-drag
        # directive) →400 (12-19 $50-margin directive); the firewall's W2
        # contract is that W1 moves do NOT touch firewall semantics — the
        # pin now asserts the CURRENT floor and the enforcement switch.
        from core.config import Settings
        assert Settings().min_trade_notional_usd == 400.0
        assert Settings().final_floor_enforcement_enabled is True

    def test_kant_release_covers_notional_floor(self):
        # Bug-hunt P1-4: a standard-path floor rejection must release the
        # Kant daily-cap reservation or the dust class burns the 120/day
        # budget by midday.
        assert "notional_floor" in main._KANT_PRE_VENUE_REJECTIONS


def _p(ex, aria, residual=0.0, recent=False):
    return main._operator_overlap_partition(ex, aria, residual, recent)


class TestOperatorOverlapPartition:
    def test_unexplained_excess_registers(self):
        # His manual add: no recent ARIA order → partition, residual = excess.
        assert _p(1.5, 1.0) == ("partition", 0.5)

    def test_recent_aria_order_preserves_grow_heal(self):
        # Bug-hunt P1-5: ARIA's own late fill (entry/pyramid/swing order just
        # fired) must read as legacy grow, never as operator.
        assert _p(1.5, 1.0, recent=True) == ("none", 0.0)

    def test_parity_no_overlap_is_legacy(self):
        assert _p(1.0, 1.0) == ("none", 0.0)

    def test_shrink_without_overlap_is_legacy(self):
        # No registered overlap: honest native fills book via shrink_book.
        assert _p(0.7, 1.0) == ("none", 0.0)

    def test_registered_excess_updates_residual(self):
        # Residual already registered; excess grew 0.5 → 0.8: replace with the
        # full observed operator leg (ex - aria), never accumulate.
        assert _p(1.8, 1.0, residual=0.5) == ("partition", 0.8)

    def test_p0_ambiguous_shrink_defers_never_books(self):
        # Bug-hunt P0-1: aria 1.0 + his 0.2 registered; native TP takes the
        # exchange qty to 0.7 (< tracked 1.0). Legacy would shrink_book 0.3
        # (true fill 0.5) and absorb his 0.2 into pos.size. Must DEFER.
        assert _p(0.7, 1.0, residual=0.2) == ("defer", 0.2)

    def test_his_full_trim_also_defers(self):
        # He trims his whole leg: ex = true aria, but tracked aria is stale
        # if a fill went unbooked — indistinguishable, so still defer.
        assert _p(0.8, 1.0, residual=0.2) == ("defer", 0.2)

    def test_parity_resolves(self):
        # ex == tracked aria: his leg is gone, book untouched → pop.
        action, r = _p(1.0, 1.0, residual=0.2)
        assert action == "resolve"
        assert r == 0.0

    def test_degenerate_inputs_fail_to_legacy(self):
        assert _p("bad", 1.0) == ("none", 0.0)
        assert _p(1.0, None) == ("none", 0.0)

    def test_within_tolerance_is_parity(self):
        # Float-noise equality resolves, never defers.
        assert _p(1.0 + 1e-9, 1.0, residual=0.2)[0] == "resolve"


# ── Venue-mismatch firewall (Governor 2026-09-29: "ensure aria does not
# think aster has trades — the trades there are operator routed") ────────────
# Venue truth outranks the symbol-scoped journal-intent probe: his TRX/BTC
# Aster manuals carried same-symbol SoDEX campaign intent, were adopted,
# time-stopped via the SoDEX executor ("position not found"), and phantom-
# journaled external_close while still open on his UI. TRX/BTC/OP are NOT in
# aster_assets → sodex-routed; only the Aster client stamps venue="aster".

def _vm(symbol, position_venue, enabled=True):
    return main._venue_mismatch_operator(symbol, position_venue, enabled)


class TestVenueMismatchFirewall:
    def test_aster_position_on_sodex_symbol_is_operator(self):
        # The directive class: his TRX-USD 16x / BTC-USD 27x Aster manuals.
        assert _vm("TRX-USD", "aster") is True
        assert _vm("BTC-USD", "aster") is True

    def test_sodex_position_on_sodex_symbol_adopts(self):
        # ARIA's own campaign position — untagged or explicit sodex.
        assert _vm("TRX-USD", "sodex") is False
        assert _vm("BTC-USD", "") is False       # SoDEX dicts are untagged
        assert _vm("BTC-USD", None) is False     # unknown fails safe sodex

    def test_kill_switch_off_adopts(self):
        assert _vm("TRX-USD", "aster", enabled=False) is False

    def test_aster_position_on_aster_symbol_adopts(self):
        # ARIA's own aster-sleeve trade — same venue, no mismatch.
        from execution import venue
        venue.register_executor("aster", object())
        venue.assign_symbols(["KAITO-USD"], "aster")
        try:
            assert _vm("KAITO-USD", "aster") is False
            # Migration edge (accepted per the directive): a sodex-tagged
            # position on an aster-routed symbol also reads as operator.
            assert _vm("KAITO-USD", "sodex") is True
        finally:
            venue._venue_by_symbol.pop("KAITO-USD", None)
            venue._executors.pop("aster", None)

    def test_knob_default_on(self):
        from core.config import Settings
        assert Settings().venue_mismatch_firewall_enabled is True

    def test_boot_splice_present(self):
        src = open(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "main.py")).read()
        assert src.count('_venue_mismatch_operator(sym, _pos_venue, _vmfw_on)') == 2
        assert "venue mismatch — operator's trade on the non-routed venue" in src
