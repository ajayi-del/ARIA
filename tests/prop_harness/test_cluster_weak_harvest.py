"""Cluster weak harvest — retreat AMD-class cancel dead legs."""

from __future__ import annotations

from prop_harness.brains import cluster_weak_harvest as cwh


def _leg(asset: str, side: str, *, risk: float = 42.84,
         mfe: float = 0.0, mae: float | None = None,
         opened_ts: float = 1000.0) -> dict:
    row = {
        "semantic_id": f"seed-{asset}-{side}",
        "status": "open",
        "asset": asset,
        "side": side,
        "risk_usd": risk,
        "mfe_peak_r": mfe,
        "opened_ts": opened_ts,
        "entry_ref": "100",
        "stop_price": "99" if side == "buy" else "101",
    }
    if mae is not None:
        row["mae_trough_r"] = mae
    return row


class TestWeakHarvest:
    def test_kill_off_keeps(self):
        book = [
            _leg("xyz:INTC", "buy", mfe=0.50),
            _leg("xyz:AMD", "sell", mfe=0.05, opened_ts=100.0),
        ]
        assert cwh.weak_harvest_verdict(
            False, book[1], book, now=800.0) is None

    def test_amd_stale_weak_vs_intc_harvests(self):
        book = [
            _leg("xyz:INTC", "buy", mfe=0.50),
            _leg("xyz:AMD", "sell", mfe=0.05, opened_ts=100.0),
        ]
        v = cwh.weak_harvest_verdict(
            True, book[1], book, now=800.0)  # age 700s
        assert v is not None
        assert v["asset"] == "xyz:AMD"
        assert v["family"] == "equity_semis"
        assert v["kappa_struct"] >= 0.7
        assert v["reason"] == "stale_weak_mfe"

    def test_strong_peer_untouched(self):
        book = [
            _leg("xyz:INTC", "buy", mfe=0.50),
            _leg("xyz:AMD", "sell", mfe=0.05, opened_ts=100.0),
        ]
        assert cwh.weak_harvest_verdict(
            True, book[0], book, now=800.0) is None

    def test_young_weak_kept(self):
        book = [
            _leg("xyz:INTC", "buy", mfe=0.50),
            _leg("xyz:AMD", "sell", mfe=0.05, opened_ts=700.0),
        ]
        assert cwh.weak_harvest_verdict(
            True, book[1], book, now=800.0) is None  # age 100s

    def test_mae_deep_harvests_early(self):
        book = [
            _leg("xyz:INTC", "buy", mfe=0.50),
            _leg("xyz:AMD", "sell", mfe=0.05, mae=-0.45, opened_ts=750.0),
        ]
        v = cwh.weak_harvest_verdict(
            True, book[1], book, now=800.0)  # age 50s but mae deep
        assert v is not None
        assert "mae" in v["reason"]

    def test_one_way_no_opposite_keeps(self):
        book = [
            _leg("xyz:INTC", "buy", mfe=0.50),
            _leg("xyz:AMD", "buy", mfe=0.05, opened_ts=100.0),
        ]
        assert cwh.weak_harvest_verdict(
            True, book[1], book, now=800.0) is None

    def test_low_kappa_keeps(self):
        book = [
            _leg("xyz:INTC", "buy", risk=90.0, mfe=0.50),
            _leg("xyz:AMD", "sell", risk=10.0, mfe=0.05, opened_ts=100.0),
        ]
        # κ = 2*10/100 = 0.2 < 0.7
        assert cwh.weak_harvest_verdict(
            True, book[1], book, now=800.0) is None

    def test_no_proven_peer_keeps(self):
        book = [
            _leg("xyz:INTC", "buy", mfe=0.10),  # peer below 0.25
            _leg("xyz:AMD", "sell", mfe=0.05, opened_ts=100.0),
        ]
        assert cwh.weak_harvest_verdict(
            True, book[1], book, now=800.0) is None

    def test_solo_family_keeps(self):
        leg = _leg("UNKNOWNCOIN", "sell", mfe=0.05, opened_ts=100.0)
        peer = _leg("OTHERCOIN", "buy", mfe=0.50)
        assert cwh.weak_harvest_verdict(
            True, leg, [leg, peer], now=800.0) is None
