"""Pins: founding §12.2 cross-sleeve harvest LIVE admission.

cascade_scores match hl_cascade.asset_lookup payloads: {score: float}
only. dir is included solely when the squeeze invert path is under
test (harvest_bias reads row['dir']). No regime planes.
"""

from __future__ import annotations

from prop_harness.brains import cross_sleeve_harvest as csh
from prop_harness.families import _FAMILIES, family_of


def _scores(**pairs: float) -> dict[str, dict]:
    """HL cascade lookup plane: asset → {score}."""
    return {k: {"score": float(v)} for k, v in pairs.items()}


STRESS = _scores(BTC=0.9, ETH=0.8)


class TestBias:
    def test_stress_on_btc(self):
        b = csh.harvest_bias(_scores(BTC=0.9))
        assert b["crypto_stress"] is True
        assert b["prefer_sides"]["metal"] == "buy"
        assert b["prefer_sides"]["equity"] == "sell"
        assert b["major"] == "BTC"
        assert b["score"] == 0.9
        assert b["squeeze"] is False

    def test_below_floor_no_stress(self):
        b = csh.harvest_bias(_scores(BTC=0.2))
        assert b["crypto_stress"] is False
        assert b["prefer_sides"] == {}

    def test_garbage_fail_open(self):
        assert csh.harvest_bias(None)["crypto_stress"] is False
        assert csh.harvest_bias("nope")["crypto_stress"] is False
        assert csh.harvest_bias([0.9])["crypto_stress"] is False

    def test_sol_only_is_not_majors_stress(self):
        assert "SOL" in _FAMILIES
        b = csh.harvest_bias(_scores(SOL=0.99))
        assert b["crypto_stress"] is False


class TestAdmissionLive:
    def test_kill_switch(self):
        assert csh.harvest_admission_verdict(
            False, "xyz:NVDA", "buy", STRESS) is None

    def test_no_stress_allows(self):
        assert csh.harvest_admission_verdict(
            True, "xyz:NVDA", "buy", _scores(BTC=0.1)) is None

    def test_blocks_equity_long(self):
        assert family_of("xyz:NVDA") == "equity_semis"
        assert csh.harvest_admission_verdict(
            True, "xyz:NVDA", "buy", STRESS
        ) == "harvest_risk_off_equity_long"

    def test_allows_equity_short(self):
        assert csh.harvest_admission_verdict(
            True, "xyz:NVDA", "sell", STRESS) is None

    def test_blocks_metal_short(self):
        assert family_of("xyz:GOLD") == "metal"
        assert csh.harvest_admission_verdict(
            True, "xyz:GOLD", "sell", STRESS
        ) == "harvest_risk_off_metal_short"

    def test_allows_metal_long(self):
        assert csh.harvest_admission_verdict(
            True, "xyz:GOLD", "buy", STRESS) is None

    def test_crypto_untouched(self):
        assert family_of("BTC") == "majors"
        assert csh.harvest_admission_verdict(
            True, "BTC", "buy", STRESS) is None

    def test_family_arg_still_refuses(self):
        assert csh.harvest_admission_verdict(
            True, "xyz:NVDA", "buy", "equity_semis", STRESS
        ) == "harvest_risk_off_equity_long"
        assert csh.harvest_admission_verdict(
            True, "xyz:GOLD", "sell", "metal", STRESS
        ) == "harvest_risk_off_metal_short"

    def test_paxg_and_msft(self):
        assert family_of("PAXG") == "metal"
        assert family_of("xyz:MSFT") == "equity_megacap"
        assert csh.harvest_admission_verdict(
            True, "PAXG", "sell", STRESS
        ) == "harvest_risk_off_metal_short"
        assert csh.harvest_admission_verdict(
            True, "xyz:MSFT", "buy", STRESS
        ) == "harvest_risk_off_equity_long"

    def test_long_alias_equity(self):
        assert csh.harvest_admission_verdict(
            True, "xyz:NVDA", "long", STRESS
        ) == "harvest_risk_off_equity_long"


class TestGarbageFailOpen:
    def test_non_numeric_scores(self):
        garbage = {
            "BTC": "hot",
            "ETH": {"score": "x"},
            "BTC-USD": {"score": float("nan")},
        }
        assert csh.harvest_bias(garbage)["crypto_stress"] is False
        assert csh.harvest_admission_verdict(
            True, "xyz:NVDA", "buy", garbage) is None
        assert csh.harvest_admission_verdict(
            True, "xyz:GOLD", "sell", []) is None


class TestLongSqueezeInvert:
    def test_dir_positive_inverts_and_refuses_anti_thesis(self):
        # dir is a real cascade_score field harvest_bias reads
        scores = {"BTC": {"score": 0.9, "dir": 1},
                  "ETH": {"score": 0.8, "dir": 1}}
        b = csh.harvest_bias(scores)
        assert b["crypto_stress"] is True
        assert b["squeeze"] is True
        assert b["prefer_sides"] == {"metal": "sell", "equity": "buy"}
        assert csh.harvest_admission_verdict(
            True, "xyz:NVDA", "sell", scores
        ) == "harvest_risk_on_equity_short"
        assert csh.harvest_admission_verdict(
            True, "xyz:GOLD", "buy", scores
        ) == "harvest_risk_on_metal_long"
        assert csh.harvest_admission_verdict(
            True, "xyz:NVDA", "buy", scores) is None
        assert csh.harvest_admission_verdict(
            True, "xyz:GOLD", "sell", scores) is None
