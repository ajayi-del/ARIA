"""Pins: founding §12.1 Index OR individual never-both.

XYZ100 (index) and NVDA (tech) must never occupy the same side of one
book. Opposite side is legal. Kill switch and garbage fail-OPEN.
"""

from __future__ import annotations

from prop_harness.brains import index_basket as ibx
from prop_harness.families import family_of


def _leg(asset: str, side: str, status: str = "open") -> dict:
    return {"asset": asset, "side": side, "status": status}


# ── basket_of ────────────────────────────────────────────────────────

class TestBasketOf:
    def test_index_prefixed_and_bare(self):
        for a in ("xyz:XYZ100", "XYZ100", "xyz:SP500", "MAGS",
                  "xyz:JP225", "xyz:KR200", "xyz:NIFTY", "xyz:IBOV",
                  "xyz:KORU"):
            assert ibx.basket_of(a) == "index", a

    def test_tech_families(self):
        assert ibx.basket_of("xyz:NVDA") == "tech"
        assert ibx.basket_of("NVDA") == "tech"          # xyz: retry
        assert ibx.basket_of("xyz:MSFT") == "tech"      # megacap
        assert ibx.basket_of("xyz:PLTR") == "tech"      # equity_ai
        assert ibx.basket_of("xyz:CRWD") == "tech"      # equity_sw

    def test_unrelated_none(self):
        assert ibx.basket_of("xyz:GOLD") is None
        assert ibx.basket_of("BTC") is None
        assert ibx.basket_of("xyz:TSLA") is None        # equity_auto
        assert ibx.basket_of("xyz:EWJ") is None         # family index, not list
        assert ibx.basket_of("") is None
        assert ibx.basket_of(None) is None

    def test_index_assets_has_both_forms(self):
        assert "xyz:XYZ100" in ibx.INDEX_ASSETS
        assert "XYZ100" in ibx.INDEX_ASSETS
        assert family_of("xyz:NVDA") in ibx.TECH_FAMILIES


# ── sleeve verdict ───────────────────────────────────────────────────

class TestIndexBasketVerdict:
    def test_xyz100_open_buy_blocks_nvda_buy(self):
        book = [_leg("xyz:XYZ100", "buy")]
        assert ibx.index_basket_verdict(
            True, "xyz:NVDA", "buy", book
        ) == "index_basket: xyz:XYZ100 vs xyz:NVDA"

    def test_nvda_open_blocks_xyz100(self):
        book = [_leg("xyz:NVDA", "buy")]
        assert ibx.index_basket_verdict(
            True, "xyz:XYZ100", "buy", book
        ) == "index_basket: xyz:NVDA vs xyz:XYZ100"

    def test_opposite_side_allowed(self):
        book = [_leg("xyz:XYZ100", "buy")]
        assert ibx.index_basket_verdict(
            True, "xyz:NVDA", "sell", book) is None
        book = [_leg("xyz:NVDA", "sell")]
        assert ibx.index_basket_verdict(
            True, "xyz:XYZ100", "buy", book) is None

    def test_different_basket_none(self):
        # GOLD is metal — not index, not tech. Does not bind NVDA.
        book = [_leg("xyz:GOLD", "buy")]
        assert ibx.index_basket_verdict(
            True, "xyz:NVDA", "buy", book) is None
        # Same basket (two indexes) is family_cap's job, not this gate.
        book = [_leg("xyz:XYZ100", "buy")]
        assert ibx.index_basket_verdict(
            True, "xyz:SP500", "buy", book) is None
        # Candidate with no basket never binds.
        book = [_leg("xyz:XYZ100", "buy")]
        assert ibx.index_basket_verdict(
            True, "xyz:GOLD", "buy", book) is None

    def test_kill_switch(self):
        book = [_leg("xyz:XYZ100", "buy")]
        assert ibx.index_basket_verdict(
            False, "xyz:NVDA", "buy", book) is None

    def test_closed_status_ignored(self):
        book = [_leg("xyz:XYZ100", "buy", status="closed")]
        assert ibx.index_basket_verdict(
            True, "xyz:NVDA", "buy", book) is None

    def test_missing_status_treated_open(self):
        book = [{"asset": "xyz:XYZ100", "side": "buy"}]
        assert ibx.index_basket_verdict(
            True, "xyz:NVDA", "buy", book
        ) == "index_basket: xyz:XYZ100 vs xyz:NVDA"

    def test_bare_forms_bind(self):
        book = [_leg("XYZ100", "buy")]
        assert ibx.index_basket_verdict(
            True, "NVDA", "buy", book
        ) == "index_basket: XYZ100 vs NVDA"

    def test_long_alias_same_as_buy(self):
        book = [_leg("xyz:XYZ100", "long")]
        assert ibx.index_basket_verdict(
            True, "xyz:NVDA", "buy", book) is not None

    def test_garbage_fails_open(self):
        assert ibx.index_basket_verdict(True, "xyz:NVDA", "buy", None) is None
        assert ibx.index_basket_verdict(True, "xyz:NVDA", "buy", "x") is None
        assert ibx.index_basket_verdict(
            True, "xyz:NVDA", "buy", [None, "x", 1]) is None
        assert ibx.index_basket_verdict(
            True, "xyz:NVDA", "sideways", [_leg("xyz:XYZ100", "buy")]
        ) is None
        assert ibx.index_basket_verdict(True, None, "buy", []) is None


# ── company consult ──────────────────────────────────────────────────

def _view(now: float, peer_rows: list[dict], own_rows=None,
          peer_ts=None, own_ts=None) -> dict:
    return {"sleeves": {
        "peer": {"ts": now - 5.0 if peer_ts is None else peer_ts,
                 "exposure": peer_rows},
        "own": {"ts": now - 5.0 if own_ts is None else own_ts,
                "exposure": own_rows or []},
    }}


class TestCompanyIndexBasket:
    def test_company_peer_blocks(self):
        now = 10_000.0
        view = _view(now, [{"asset": "XYZ100", "side": "buy"}])
        assert ibx.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", view, "own", now
        ) == "index_basket: XYZ100 vs xyz:NVDA"

    def test_stale_peer_ignored(self):
        now = 10_000.0
        view = _view(now, [{"asset": "XYZ100", "side": "buy"}],
                     peer_ts=now - 121.0)
        assert ibx.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", view, "own", now) is None

    def test_intent_row_skipped(self):
        now = 10_000.0
        view = _view(now, [{"asset": "XYZ100", "side": "buy",
                            "intent": True, "ts": now - 1.0}])
        assert ibx.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", view, "own", now) is None

    def test_own_sleeve_blocks(self):
        now = 10_000.0
        view = _view(now, [], own_rows=[{"asset": "NVDA", "side": "buy"}])
        assert ibx.company_index_basket_verdict(
            True, "xyz:XYZ100", "buy", view, "own", now
        ) == "index_basket: NVDA vs xyz:XYZ100"

    def test_company_kill_switch(self):
        now = 10_000.0
        view = _view(now, [{"asset": "XYZ100", "side": "buy"}])
        assert ibx.company_index_basket_verdict(
            False, "xyz:NVDA", "buy", view, "own", now) is None

    def test_company_opposite_side_allowed(self):
        now = 10_000.0
        view = _view(now, [{"asset": "XYZ100", "side": "sell"}])
        assert ibx.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", view, "own", now) is None

    def test_company_garbage_fails_open(self):
        now = 10_000.0
        assert ibx.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", None, "own", now) is None
        assert ibx.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", {"sleeves": []}, "own", now) is None
        assert ibx.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", {}, "own", now) is None
