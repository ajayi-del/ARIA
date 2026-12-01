"""Pins: founding §12.3 sleeve anti-lock.

Fixtures are live registry brackets published through
book_view.build_sleeve_entry / merge_sleeve — same shape as
program/book_view.json. Sides are buy/sell (long/short only as a
normalization pin). Assets are in families._FAMILIES.
"""

from __future__ import annotations

from prop_harness.brains import book_view as bv
from prop_harness.brains import index_basket as ib
from prop_harness.brains import sleeve_anti_lock as sal
from prop_harness.families import _FAMILIES, family_of

NOW = 1_800_000_000.0
EQUITY = 5000.0


def _reg(asset: str, side: str, risk_usd: float = 10.0, *,
         opened_ts: float = NOW - 600.0, mfe_peak_r: float = 0.0,
         status: str = "open") -> dict:
    """Open registry bracket — the rows publish_book_view feeds in."""
    assert asset in _FAMILIES, asset
    row = {
        "status": status,
        "asset": asset,
        "side": side,
        "risk_usd": risk_usd,
        "family": family_of(asset),
        "opened_ts": opened_ts,
        "mfe_peak_r": mfe_peak_r,
    }
    return row


def _sleeve(rows: list, *, ts: float = NOW - 5.0,
            equity: float = EQUITY, day_realized: float = 0.0) -> dict:
    return bv.build_sleeve_entry(
        rows, now=ts, equity=equity, day_realized=day_realized)


def _view(mapping: dict[str, list], *, ts: float = NOW - 5.0) -> dict:
    view: dict = {}
    for name, rows in mapping.items():
        view = bv.merge_sleeve(view, name, _sleeve(rows, ts=ts))
    return view


def _golden_20261122() -> dict:
    """Past-trade mixed book (2026-11-22 formation idiom): three sleeves
    all net buy — NVDA / AAPL / BTC — plus XYZ100 on the crypto peer so
    the company index-basket gate has a live opposite-basket hold.

    GOLD is metal-exempt from anti_lock voting (audit 2026-12-01); the
    risk-on unanimous fixture must use a third equity/crypto sleeve."""
    return _view({
        "mfp_stock": [_reg("xyz:NVDA", "buy", 12.0, mfe_peak_r=0.4)],
        "mfp_free": [_reg("xyz:AAPL", "buy", 9.0, mfe_peak_r=0.2)],
        "mfp_crypto": [
            _reg("BTC", "buy", 15.0, mfe_peak_r=0.8),
            _reg("xyz:XYZ100", "buy", 11.0, mfe_peak_r=0.1),
        ],
    })


class TestCensus:
    def test_warn_when_three_sleeves_all_buy(self):
        v = _view({
            "mfp_stock": [_reg("xyz:NVDA", "buy", 12.0)],
            "mfp_free": [_reg("xyz:AAPL", "buy", 10.0)],
            "mfp_crypto": [_reg("BTC", "buy", 15.0)],
        })
        c = sal.anti_lock_census(v, "mfp_stock", now=NOW)
        assert c["fresh_n"] == 3
        assert c["net_sides"] == {
            "mfp_stock": "buy", "mfp_free": "buy", "mfp_crypto": "buy"}
        assert c["unanimous_side"] == "buy"
        assert c["warn"] is True
        assert c["directional_n"] == 3

    def test_no_warn_if_one_flat(self):
        v = _view({
            "mfp_stock": [],
            "mfp_free": [_reg("xyz:AAPL", "buy", 10.0)],
            "mfp_crypto": [_reg("BTC", "buy", 10.0)],
        })
        c = sal.anti_lock_census(v, "mfp_stock", now=NOW)
        assert c["fresh_n"] == 3
        assert c["net_sides"]["mfp_stock"] == "flat"
        assert c["unanimous_side"] == "buy"
        assert c["warn"] is False
        assert c["directional_n"] == 2

    def test_metal_only_sleeve_is_flat_for_census(self):
        """GOLD alone must not vote a sleeve into risk-on buy unanimity."""
        v = _view({
            "mfp_stock": [_reg("xyz:NVDA", "buy", 12.0)],
            "mfp_free": [_reg("xyz:GOLD", "buy", 10.0)],
            "mfp_crypto": [_reg("BTC", "buy", 15.0)],
        })
        c = sal.anti_lock_census(v, "mfp_stock", now=NOW)
        assert c["net_sides"]["mfp_free"] == "flat"
        assert c["directional_n"] == 2
        assert c["warn"] is False

    def test_stale_peer_excluded(self):
        view = bv.merge_sleeve(
            {}, "mfp_stock", _sleeve([_reg("xyz:NVDA", "buy", 12.0)]))
        view = bv.merge_sleeve(
            view, "mfp_free", _sleeve([_reg("xyz:AAPL", "buy", 9.0)]))
        view = bv.merge_sleeve(
            view, "mfp_crypto",
            _sleeve([_reg("BTC", "buy", 15.0)], ts=NOW - 500.0))
        c = sal.anti_lock_census(view, "mfp_stock", now=NOW)
        assert c["fresh_n"] == 2
        assert "mfp_crypto" not in c["net_sides"]
        assert c["warn"] is False

    def test_min_sleeves_2_fires_with_2(self):
        v = _view({
            "mfp_stock": [_reg("xyz:NVDA", "sell", 8.0)],
            "mfp_free": [_reg("xyz:AAPL", "sell", 8.0)],
        })
        c = sal.anti_lock_census(v, "mfp_stock", now=NOW, min_sleeves=2)
        assert c["fresh_n"] == 2
        assert c["unanimous_side"] == "sell"
        assert c["warn"] is True

    def test_fail_open_none_view(self):
        c = sal.anti_lock_census(None, "mfp_stock", now=NOW)
        assert c["warn"] is False
        assert c["fresh_n"] == 0
        assert c["unanimous_side"] is None
        assert c["net_sides"] == {}
        assert c["directional_n"] == 0
        assert c["own_sleeve"] == "mfp_stock"
        assert c["min_sleeves"] == 3

    def test_garbage_view_fail_open(self):
        c = sal.anti_lock_census({"junk": 1}, "mfp_stock", now=NOW)
        assert c["warn"] is False
        c2 = sal.anti_lock_census("nope", "mfp_stock", now=NOW)
        assert c2["warn"] is False

    def test_own_empty_still_counts_peers(self):
        v = _view({
            "mfp_stock": [],
            "mfp_free": [_reg("xyz:MSFT", "buy", 10.0)],
            "mfp_crypto": [_reg("BTC", "buy", 10.0)],
            "mfp_index": [_reg("xyz:XYZ100", "buy", 10.0)],
        })
        c = sal.anti_lock_census(v, "mfp_stock", now=NOW)
        assert c["net_sides"]["mfp_stock"] == "flat"
        assert c["warn"] is True
        assert c["unanimous_side"] == "buy"

    def test_own_absent_still_counts_peers(self):
        v = _view({
            "mfp_free": [_reg("xyz:AAPL", "sell", 4.0)],
            "mfp_crypto": [_reg("ETH", "sell", 4.0)],
            "mfp_stock": [_reg("xyz:NVDA", "sell", 4.0)],
        })
        c = sal.anti_lock_census(v, "absent", now=NOW)
        assert "absent" not in c["net_sides"]
        assert c["warn"] is True
        assert c["unanimous_side"] == "sell"

    def test_normalize_long_short(self):
        # live registry is buy/sell; long/short is the alias pin only
        v = _view({
            "a": [_reg("xyz:NVDA", "long", 10.0)],
            "b": [_reg("xyz:MSFT", "LONG", 10.0)],
            "c": [_reg("xyz:TSLA", "short", 1.0),
                  _reg("BTC", "long", 20.0)],
        })
        c = sal.anti_lock_census(v, "a", now=NOW)
        assert c["net_sides"] == {"a": "buy", "b": "buy", "c": "buy"}
        assert c["warn"] is True

    def test_count_fallback_when_risk_missing(self):
        rows_a = [_reg("xyz:NVDA", "buy"), _reg("xyz:AAPL", "buy")]
        rows_b = [_reg("xyz:MSFT", "buy")]
        rows_c = [_reg("BTC", "buy")]
        for rows in (rows_a, rows_b, rows_c):
            for r in rows:
                r.pop("risk_usd")
        v = _view({"a": rows_a, "b": rows_b, "c": rows_c})
        c = sal.anti_lock_census(v, "a", now=NOW)
        assert c["warn"] is True
        assert c["unanimous_side"] == "buy"

    def test_risk_weighted_beats_count(self):
        entry = _sleeve([
            _reg("xyz:NVDA", "buy", 5.0),
            _reg("xyz:AAPL", "buy", 5.0),
            _reg("xyz:TSLA", "sell", 40.0),
        ])
        assert sal.sleeve_net_side(entry) == "sell"

    def test_metal_risk_ignored_in_net_side(self):
        entry = _sleeve([
            _reg("xyz:NVDA", "buy", 5.0),
            _reg("xyz:GOLD", "sell", 40.0),
        ])
        assert sal.sleeve_net_side(entry) == "buy"

    def test_mixed_company_not_unanimous(self):
        v = _view({
            "mfp_stock": [_reg("xyz:NVDA", "buy", 10.0)],
            "mfp_free": [_reg("xyz:GOLD", "buy", 10.0)],
            "mfp_crypto": [_reg("BTC", "sell", 10.0)],
        })
        c = sal.anti_lock_census(v, "mfp_stock", now=NOW)
        assert c["unanimous_side"] is None
        assert c["warn"] is False


class TestVerdict:
    def test_disabled_no_warn_no_block(self):
        reason, d = sal.anti_lock_verdict(
            False, True, _golden_20261122(), "mfp_stock", "buy", now=NOW)
        assert reason is None
        assert d == {"disabled": True}

    def test_no_block_when_block_enabled_false(self):
        reason, d = sal.anti_lock_verdict(
            True, False, _golden_20261122(), "mfp_stock", "buy", now=NOW)
        assert reason is None
        assert d["warn"] is True
        assert d["unanimous_side"] == "buy"
        assert d["block_enabled"] is False

    def test_block_when_enabled(self):
        reason, d = sal.anti_lock_verdict(
            True, True, _golden_20261122(), "mfp_stock", "buy", now=NOW)
        assert reason == "anti_lock_same_side"
        assert d["warn"] is True
        assert d["unanimous_side"] == "buy"
        assert d["candidate_side"] == "buy"

    def test_block_normalizes_candidate_long(self):
        reason, d = sal.anti_lock_verdict(
            True, True, _golden_20261122(), "mfp_stock", "long", now=NOW)
        assert reason == "anti_lock_same_side"
        assert d["candidate_side"] == "buy"

    def test_metal_candidate_never_blocked(self):
        reason, d = sal.anti_lock_verdict(
            True, True, _golden_20261122(), "mfp_stock", "buy",
            now=NOW, candidate_asset="xyz:GOLD")
        assert reason is None
        assert d["metal_exempt"] is True
        assert d["warn"] is True  # company still risk-on; GOLD hedge ok

    def test_opposite_candidate_not_blocked(self):
        reason, d = sal.anti_lock_verdict(
            True, True, _golden_20261122(), "mfp_stock", "sell", now=NOW)
        assert reason is None
        assert d["warn"] is True

    def test_fail_open_on_none_view(self):
        reason, d = sal.anti_lock_verdict(
            True, True, None, "mfp_stock", "buy", now=NOW)
        assert reason is None
        assert d["warn"] is False

    def test_census_fields_on_detail(self):
        _, d = sal.anti_lock_verdict(
            True, False, _golden_20261122(), "mfp_stock", "buy", now=NOW)
        for k in ("fresh_n", "net_sides", "unanimous_side", "warn",
                  "directional_n"):
            assert k in d


class TestGoldenFormation20261122:
    """Replay of the 2026-11-22 mixed book: mfp_stock NVDA, mfp_free
    GOLD, mfp_crypto BTC — all buy. Anti-lock refuses another buy.
    XYZ100 on the crypto peer blocks a company NVDA buy."""

    def test_anti_lock_refuses_another_buy(self):
        v = _golden_20261122()
        reason, d = sal.anti_lock_verdict(
            True, True, v, "mfp_stock", "buy", now=NOW)
        assert reason == "anti_lock_same_side"
        assert d["unanimous_side"] == "buy"
        assert d["net_sides"] == {
            "mfp_stock": "buy", "mfp_free": "buy", "mfp_crypto": "buy"}
        # sell is the lock-break
        allow, d2 = sal.anti_lock_verdict(
            True, True, v, "mfp_stock", "sell", now=NOW)
        assert allow is None
        assert d2["warn"] is True

    def test_company_index_basket_xyz100_blocks_nvda(self):
        v = _golden_20261122()
        # publish plane strips xyz: → held asset is XYZ100
        reason = ib.company_index_basket_verdict(
            True, "xyz:NVDA", "buy", v, "mfp_stock", now=NOW)
        assert reason == "index_basket: XYZ100 vs xyz:NVDA"
        assert ib.company_index_basket_verdict(
            True, "xyz:NVDA", "sell", v, "mfp_stock", now=NOW) is None
