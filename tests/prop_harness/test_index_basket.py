"""Pins: founding §12.1 index OR tech-individuals LIVE mutual exclusion.

Sleeve-local gate reads open registry brackets (status=open, buy/sell).
Company gate reads book_view via build_sleeve_entry / merge_sleeve.
Exact refuse: "index_basket: {held} vs {candidate}".
"""

from __future__ import annotations

from prop_harness.brains import book_view as bv
from prop_harness.brains import index_basket as ib
from prop_harness.families import _FAMILIES, family_of

NOW = 1_800_000_000.0
EQUITY = 5000.0


def _reg(asset: str, side: str, risk_usd: float = 10.0, *,
         opened_ts: float = NOW - 600.0, mfe_peak_r: float = 0.0,
         status: str = "open") -> dict:
    assert asset in _FAMILIES, asset
    return {
        "status": status,
        "asset": asset,
        "side": side,
        "risk_usd": risk_usd,
        "family": family_of(asset),
        "opened_ts": opened_ts,
        "mfe_peak_r": mfe_peak_r,
    }


def _sleeve(rows: list, *, ts: float = NOW - 5.0) -> dict:
    return bv.build_sleeve_entry(
        rows, now=ts, equity=EQUITY, day_realized=0.0)


def _view(mapping: dict[str, list], *, ts: float = NOW - 5.0) -> dict:
    view: dict = {}
    for name, rows in mapping.items():
        view = bv.merge_sleeve(view, name, _sleeve(rows, ts=ts))
    return view


class TestBasketOf:
    def test_index_and_tech(self):
        assert ib.basket_of("xyz:XYZ100") == "index"
        assert ib.basket_of("XYZ100") == "index"
        assert ib.basket_of("xyz:SP500") == "index"
        assert ib.basket_of("xyz:NVDA") == "tech"
        assert ib.basket_of("NVDA") == "tech"
        assert ib.basket_of("xyz:MSFT") == "tech"
        assert ib.basket_of("xyz:PLTR") == "tech"
        assert ib.basket_of("xyz:CRWD") == "tech"
        assert ib.basket_of("xyz:GOLD") is None
        assert ib.basket_of("BTC") is None
        assert ib.basket_of("xyz:TSLA") is None
        assert ib.basket_of("xyz:EWJ") is None
        assert family_of("xyz:NVDA") in ib.TECH_FAMILIES
        assert family_of("xyz:XYZ100") == "index"


class TestSleeveVerdict:
    def test_xyz100_blocks_nvda_same_side(self):
        open_ = [_reg("xyz:XYZ100", "buy")]
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "buy", open_
        ) == "index_basket: xyz:XYZ100 vs xyz:NVDA"

    def test_nvda_blocks_xyz100(self):
        open_ = [_reg("xyz:NVDA", "buy")]
        assert ib.index_basket_verdict(
            True, "xyz:XYZ100", "buy", open_
        ) == "index_basket: xyz:NVDA vs xyz:XYZ100"

    def test_opposite_side_allowed(self):
        open_ = [_reg("xyz:XYZ100", "buy")]
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "sell", open_) is None

    def test_same_basket_not_this_gate(self):
        # family_cap owns same-family index vs index
        open_ = [_reg("xyz:XYZ100", "buy")]
        assert ib.index_basket_verdict(
            True, "xyz:SP500", "buy", open_) is None
        # family_cap owns same-family semis vs semis (both tech basket)
        open_ = [_reg("xyz:NVDA", "buy")]
        assert ib.index_basket_verdict(
            True, "xyz:SMCI", "buy", open_) is None

    def test_metal_does_not_bind_tech(self):
        open_ = [_reg("xyz:GOLD", "buy")]
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "buy", open_) is None

    def test_kill_switch(self):
        open_ = [_reg("xyz:XYZ100", "buy")]
        assert ib.index_basket_verdict(
            False, "xyz:NVDA", "buy", open_) is None

    def test_closed_status_ignored(self):
        open_ = [_reg("xyz:XYZ100", "buy", status="closed")]
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "buy", open_) is None

    def test_missing_status_treated_open(self):
        open_ = [{"asset": "xyz:XYZ100", "side": "buy",
                  "risk_usd": 10.0, "family": "index"}]
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "buy", open_
        ) == "index_basket: xyz:XYZ100 vs xyz:NVDA"

    def test_long_alias_same_as_buy(self):
        open_ = [_reg("xyz:XYZ100", "long")]
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "buy", open_
        ) == "index_basket: xyz:XYZ100 vs xyz:NVDA"

    def test_garbage_fails_open(self):
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "buy", None) is None
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "buy", "x") is None
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "buy", [None, "x", 1]) is None


class TestCompanyVerdict:
    def test_peer_blocks(self):
        view = _view({
            "mfp_stock": [],
            "mfp_free": [_reg("xyz:XYZ100", "buy")],
        })
        reason = ib.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", view, "mfp_stock", now=NOW)
        assert reason == "index_basket: XYZ100 vs xyz:NVDA"

    def test_stale_peer_ignored(self):
        view = bv.merge_sleeve(
            {}, "mfp_stock", _sleeve([]))
        view = bv.merge_sleeve(
            view, "mfp_free",
            _sleeve([_reg("xyz:XYZ100", "buy")], ts=NOW - 500.0))
        assert ib.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", view, "mfp_stock", now=NOW) is None

    def test_intent_row_skipped(self):
        view = _view({"mfp_stock": [], "mfp_free": []})
        view = bv.stamp_intent(
            view, "mfp_free", "xyz:XYZ100", "buy", now=NOW - 1.0)
        assert ib.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", view, "mfp_stock", now=NOW) is None

    def test_own_sleeve_blocks(self):
        view = _view({
            "mfp_stock": [_reg("xyz:NVDA", "buy")],
            "mfp_free": [],
        })
        assert ib.company_index_basket_verdict(
            True, "xyz:XYZ100", "buy", view, "mfp_stock", now=NOW
        ) == "index_basket: NVDA vs xyz:XYZ100"

    def test_kill_switch(self):
        view = _view({
            "mfp_stock": [],
            "mfp_free": [_reg("xyz:XYZ100", "buy")],
        })
        assert ib.company_index_basket_verdict(
            False, "xyz:NVDA", "buy", view, "mfp_stock", now=NOW) is None

    def test_opposite_side_allowed(self):
        view = _view({
            "mfp_stock": [],
            "mfp_free": [_reg("xyz:XYZ100", "sell")],
        })
        assert ib.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", view, "mfp_stock", now=NOW) is None

    def test_garbage_fail_open(self):
        assert ib.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", None, "mfp_stock", now=NOW) is None
        assert ib.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", {"sleeves": []}, "mfp_stock",
            now=NOW) is None


class TestGoldenFormation20261122:
    def test_xyz100_on_crypto_peer_blocks_nvda_buy(self):
        view = _view({
            "mfp_stock": [_reg("xyz:NVDA", "buy", 12.0)],
            "mfp_free": [_reg("xyz:GOLD", "buy", 9.0)],
            "mfp_crypto": [
                _reg("BTC", "buy", 15.0),
                _reg("xyz:XYZ100", "buy", 11.0),
            ],
        })
        assert ib.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", view, "mfp_stock", now=NOW
        ) == "index_basket: XYZ100 vs xyz:NVDA"
        # GOLD is metal — not a basket conflict
        gold_only = _view({
            "mfp_stock": [],
            "mfp_free": [_reg("xyz:GOLD", "buy", 9.0)],
            "mfp_crypto": [_reg("BTC", "buy", 15.0)],
        })
        assert ib.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", gold_only, "mfp_stock",
            now=NOW) is None


class TestDoublePolicyVsFamilyCap:
    def test_index_vs_index_is_family_cap_not_basket(self):
        assert family_of("xyz:XYZ100") == family_of("xyz:SP500") == "index"
        open_ = [_reg("xyz:XYZ100", "buy")]
        assert ib.index_basket_verdict(
            True, "xyz:SP500", "buy", open_) is None

    def test_nvda_vs_smci_is_family_cap_not_basket(self):
        assert family_of("xyz:NVDA") == family_of("xyz:SMCI") == "equity_semis"
        open_ = [_reg("xyz:NVDA", "buy")]
        assert ib.index_basket_verdict(
            True, "xyz:SMCI", "buy", open_) is None

    def test_nvda_vs_xyz100_is_basket_not_family_cap(self):
        assert family_of("xyz:NVDA") != family_of("xyz:XYZ100")
        open_ = [_reg("xyz:XYZ100", "buy")]
        assert ib.index_basket_verdict(
            True, "xyz:NVDA", "buy", open_
        ) == "index_basket: xyz:XYZ100 vs xyz:NVDA"
