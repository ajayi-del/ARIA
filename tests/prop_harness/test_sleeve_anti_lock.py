"""Pins: founding §12.3 sleeve anti-lock (book_view net-side census).

Fail-OPEN, kill-switchable. Warn when ≥min_sleeves fresh sleeves all
net the same side; block a matching candidate only when block_enabled.
"""

from __future__ import annotations

from prop_harness.brains import sleeve_anti_lock as sal


NOW = 1_800_000_000.0


def _view(rows: dict) -> dict:
    return {"schema": 2, "sleeves": rows}


def _sleeve(ts, exposure=None):
    return {"ts": ts, "exposure": exposure or []}


def _exp(side, risk=None, **extra):
    row = {"asset": extra.pop("asset", "xyz:NVDA"), "side": side}
    if risk is not None:
        row["risk_usd"] = risk
    row.update(extra)
    return row


def _three_buy(risk=10.0):
    return _view({
        "me": _sleeve(NOW - 5, [_exp("buy", risk)]),
        "peer_a": _sleeve(NOW - 5, [_exp("buy", risk, asset="xyz:AAPL")]),
        "peer_b": _sleeve(NOW - 5, [_exp("buy", risk, asset="xyz:MSFT")]),
    })


class TestCensus:
    def test_warn_when_three_sleeves_all_buy(self):
        c = sal.anti_lock_census(_three_buy(), "me", now=NOW)
        assert c["fresh_n"] == 3
        assert c["net_sides"] == {
            "me": "buy", "peer_a": "buy", "peer_b": "buy"}
        assert c["unanimous_side"] == "buy"
        assert c["warn"] is True

    def test_no_warn_if_one_flat(self):
        v = _view({
            "me": _sleeve(NOW - 5, []),
            "peer_a": _sleeve(NOW - 5, [_exp("buy", 10.0)]),
            "peer_b": _sleeve(NOW - 5, [_exp("buy", 10.0)]),
        })
        c = sal.anti_lock_census(v, "me", now=NOW)
        assert c["fresh_n"] == 3
        assert c["net_sides"]["me"] == "flat"
        assert c["unanimous_side"] == "buy"
        assert c["warn"] is False

    def test_stale_peer_excluded(self):
        v = _view({
            "me": _sleeve(NOW - 5, [_exp("buy", 10.0)]),
            "peer_a": _sleeve(NOW - 5, [_exp("buy", 10.0)]),
            "peer_b": _sleeve(NOW - 500, [_exp("buy", 10.0)]),
        })
        c = sal.anti_lock_census(v, "me", now=NOW)
        assert c["fresh_n"] == 2
        assert "peer_b" not in c["net_sides"]
        assert c["warn"] is False

    def test_min_sleeves_2_fires_with_2(self):
        v = _view({
            "me": _sleeve(NOW - 5, [_exp("sell", 8.0)]),
            "peer": _sleeve(NOW - 5, [_exp("sell", 8.0)]),
        })
        c = sal.anti_lock_census(v, "me", now=NOW, min_sleeves=2)
        assert c["fresh_n"] == 2
        assert c["unanimous_side"] == "sell"
        assert c["warn"] is True

    def test_fail_open_none_view(self):
        c = sal.anti_lock_census(None, "me", now=NOW)
        assert c["warn"] is False
        assert c["fresh_n"] == 0
        assert c["unanimous_side"] is None
        assert c["net_sides"] == {}

    def test_garbage_view_fail_open(self):
        c = sal.anti_lock_census({"junk": 1}, "me", now=NOW)
        assert c["warn"] is False
        c2 = sal.anti_lock_census("nope", "me", now=NOW)
        assert c2["warn"] is False

    def test_own_empty_still_counts_peers(self):
        v = _view({
            "me": _sleeve(NOW - 5, []),
            "a": _sleeve(NOW - 5, [_exp("buy", 10.0)]),
            "b": _sleeve(NOW - 5, [_exp("buy", 10.0)]),
            "c": _sleeve(NOW - 5, [_exp("buy", 10.0)]),
        })
        c = sal.anti_lock_census(v, "me", now=NOW)
        assert c["net_sides"]["me"] == "flat"
        assert c["warn"] is True
        assert c["unanimous_side"] == "buy"

    def test_own_absent_still_counts_peers(self):
        v = _view({
            "a": _sleeve(NOW - 5, [_exp("sell", 4.0)]),
            "b": _sleeve(NOW - 5, [_exp("sell", 4.0)]),
            "c": _sleeve(NOW - 5, [_exp("sell", 4.0)]),
        })
        c = sal.anti_lock_census(v, "me", now=NOW)
        assert "me" not in c["net_sides"]
        assert c["warn"] is True
        assert c["unanimous_side"] == "sell"

    def test_normalize_long_short(self):
        v = _view({
            "a": _sleeve(NOW - 5, [_exp("long", 10.0)]),
            "b": _sleeve(NOW - 5, [_exp("LONG", 10.0)]),
            "c": _sleeve(NOW - 5, [_exp("short", 1.0), _exp("long", 20.0)]),
        })
        c = sal.anti_lock_census(v, "a", now=NOW)
        assert c["net_sides"] == {"a": "buy", "b": "buy", "c": "buy"}
        assert c["warn"] is True

    def test_count_fallback_when_risk_missing(self):
        v = _view({
            "a": _sleeve(NOW - 5, [_exp("buy"), _exp("buy", asset="xyz:A")]),
            "b": _sleeve(NOW - 5, [_exp("buy")]),
            "c": _sleeve(NOW - 5, [_exp("buy")]),
        })
        c = sal.anti_lock_census(v, "a", now=NOW)
        assert c["warn"] is True
        assert c["unanimous_side"] == "buy"

    def test_risk_weighted_beats_count(self):
        # two buy names vs one fat short → net sell
        entry = _sleeve(NOW - 5, [
            _exp("buy", 5.0, asset="xyz:A"),
            _exp("buy", 5.0, asset="xyz:B"),
            _exp("sell", 40.0, asset="xyz:C"),
        ])
        assert sal.sleeve_net_side(entry) == "sell"

    def test_mixed_company_not_unanimous(self):
        v = _view({
            "a": _sleeve(NOW - 5, [_exp("buy", 10.0)]),
            "b": _sleeve(NOW - 5, [_exp("buy", 10.0)]),
            "c": _sleeve(NOW - 5, [_exp("sell", 10.0)]),
        })
        c = sal.anti_lock_census(v, "a", now=NOW)
        assert c["unanimous_side"] is None
        assert c["warn"] is False


class TestVerdict:
    def test_disabled_no_warn_no_block(self):
        reason, d = sal.anti_lock_verdict(
            False, True, _three_buy(), "me", "buy", now=NOW)
        assert reason is None
        assert d == {"disabled": True}

    def test_no_block_when_block_enabled_false(self):
        reason, d = sal.anti_lock_verdict(
            True, False, _three_buy(), "me", "buy", now=NOW)
        assert reason is None
        assert d["warn"] is True
        assert d["unanimous_side"] == "buy"
        assert d["block_enabled"] is False

    def test_block_when_enabled(self):
        reason, d = sal.anti_lock_verdict(
            True, True, _three_buy(), "me", "buy", now=NOW)
        assert reason == "anti_lock_same_side"
        assert d["warn"] is True
        assert d["unanimous_side"] == "buy"
        assert d["candidate_side"] == "buy"

    def test_block_normalizes_candidate_long(self):
        reason, d = sal.anti_lock_verdict(
            True, True, _three_buy(), "me", "long", now=NOW)
        assert reason == "anti_lock_same_side"
        assert d["candidate_side"] == "buy"

    def test_opposite_candidate_not_blocked(self):
        reason, d = sal.anti_lock_verdict(
            True, True, _three_buy(), "me", "sell", now=NOW)
        assert reason is None
        assert d["warn"] is True  # company still locked; this side breaks it

    def test_fail_open_on_none_view(self):
        reason, d = sal.anti_lock_verdict(
            True, True, None, "me", "buy", now=NOW)
        assert reason is None
        assert d["warn"] is False

    def test_census_fields_on_detail(self):
        _, d = sal.anti_lock_verdict(
            True, False, _three_buy(), "me", "buy", now=NOW)
        for k in ("fresh_n", "net_sides", "unanimous_side", "warn"):
            assert k in d
