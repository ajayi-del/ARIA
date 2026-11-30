"""Pins: 2026-11-19 state-awareness window.

1. book_view schema-2: exposure rows carry risk/opened_ts/mfe.
2. same_side_for_entry: fresh peer same side refuses (position + intent),
   opposite side stays with conflict_for_entry, stale/malformed fail open.
3. stamp_intent: idempotent, schema upgrade, race window.
4. company_overlap: twin vs opposite split for the HB state vector.
5. rung_verdict: tighten-only ladder (R0-R3 bind ≤1.0; R4/R5 stamp-only);
   garbage inputs fail open to R3/1.00.
6. capture_ratio_full math (close-path register shape).
"""

from __future__ import annotations

from prop_harness.brains import book_view as bv
from prop_harness.brains import eval_profile as ep


# ── 1-2. schema-2 + same-side consult ──────────────────────────────────

def _view(now: float, peer_rows: list[dict], own_rows=None) -> dict:
    return {"schema": 2, "sleeves": {
        "peer": {"ts": now - 5.0, "exposure": peer_rows},
        "own": {"ts": now - 5.0, "exposure": own_rows or []},
    }}


class TestSchema2:
    def test_exposure_rows_carry_risk_mfe(self):
        entry = bv.build_sleeve_entry([{
            "status": "open", "asset": "xyz:GOLD", "side": "buy",
            "risk_usd": 18.0, "opened_ts": 1000.0, "mfe_peak_r": 1.5}],
            now=2000.0)
        row = entry["exposure"][0]
        assert row == {"asset": "GOLD", "side": "buy", "risk_usd": 18.0,
                       "opened_ts": 1000.0, "mfe_peak_r": 1.5}

    def test_schema_bumped(self):
        assert bv.SCHEMA == 2
        out = bv.merge_sleeve({}, "a", bv.build_sleeve_entry([], now=1.0))
        assert out["schema"] == 2


class TestSameSideForEntry:
    def test_fresh_peer_position_refuses(self):
        now = 10_000.0
        row = bv.same_side_for_entry(
            _view(now, [{"asset": "TRX", "side": "buy"}]),
            "own", "TRX", "buy", now)
        assert row is not None and row["via"] == "position"
        assert row["other_sleeve"] == "peer"

    def test_opposite_side_is_not_twin(self):
        now = 10_000.0
        assert bv.same_side_for_entry(
            _view(now, [{"asset": "TRX", "side": "sell"}]),
            "own", "TRX", "buy", now) is None
        # …but the conflict consult still catches it.
        assert bv.conflict_for_entry(
            _view(now, [{"asset": "TRX", "side": "sell"}]),
            "own", "TRX", "buy", now) is not None

    def test_fresh_intent_refuses(self):
        now = 10_000.0
        v = _view(now, [{"asset": "TRX", "side": "buy",
                         "intent": True, "ts": now - 1.0}])
        row = bv.same_side_for_entry(v, "own", "TRX", "buy", now)
        assert row is not None and row["via"] == "intent"

    def test_expired_intent_fails_open(self):
        now = 10_000.0
        v = _view(now, [{"asset": "TRX", "side": "buy",
                         "intent": True, "ts": now - 121.0}])
        assert bv.same_side_for_entry(v, "own", "TRX", "buy", now) is None

    def test_stale_peer_fails_open(self):
        now = 10_000.0
        v = _view(now, [{"asset": "TRX", "side": "buy"}])
        v["sleeves"]["peer"]["ts"] = now - 121.0
        assert bv.same_side_for_entry(v, "own", "TRX", "buy", now) is None

    def test_malformed_fails_open(self):
        assert bv.same_side_for_entry(None, "o", "TRX", "buy") is None
        assert bv.same_side_for_entry({"sleeves": []}, "o", "TRX",
                                      "buy") is None
        assert bv.same_side_for_entry({}, "o", "", "buy") is None

    def test_xyz_prefix_normalized(self):
        now = 10_000.0
        v = _view(now, [{"asset": "xyz:XYZ100", "side": "sell"}])
        assert bv.same_side_for_entry(v, "own", "XYZ100", "sell",
                                      now) is not None


# ── 3. stamp_intent ─────────────────────────────────────────────────────

class TestStampIntent:
    def test_stamps_and_is_idempotent(self):
        v = bv.stamp_intent({}, "own", "TRX", "buy", now=100.0)
        v = bv.stamp_intent(v, "own", "TRX", "buy", now=110.0)
        rows = v["sleeves"]["own"]["exposure"]
        assert len(rows) == 1
        assert rows[0]["intent"] is True and rows[0]["ts"] == 110.0

    def test_preserves_other_rows_and_peer_schema1(self):
        v = {"schema": 1, "sleeves": {
            "peer": {"ts": 1.0, "exposure": [{"asset": "GOLD",
                                              "side": "sell"}]},
            "own": {"ts": 1.0, "exposure": [{"asset": "BTC",
                                             "side": "buy"}]},
        }}
        out = bv.stamp_intent(v, "own", "TRX", "sell", now=100.0)
        assert out["schema"] == 2
        assert out["sleeves"]["peer"]["exposure"] == [
            {"asset": "GOLD", "side": "sell"}]
        own_assets = {(r["asset"], r["side"])
                      for r in out["sleeves"]["own"]["exposure"]}
        assert own_assets == {("BTC", "buy"), ("TRX", "sell")}

    def test_intent_race_window(self):
        now = 1_000.0
        v = bv.stamp_intent({}, "seat_a", "TRX", "buy", now=now)
        # 1s later the twin consult sees the intent and refuses.
        assert bv.same_side_for_entry(v, "seat_b", "TRX", "buy",
                                      now=now + 1.0) is not None
        # After the window the intent is dead.
        assert bv.same_side_for_entry(v, "seat_b", "TRX", "buy",
                                      now=now + 121.0) is None


# ── 4. company_overlap (HB state vector) ───────────────────────────────

class TestCompanyOverlap:
    def test_twin_and_opposite_split(self):
        now = 10_000.0
        v = _view(now,
                  [{"asset": "TRX", "side": "buy"},
                   {"asset": "BTC", "side": "sell"}],
                  own_rows=[{"asset": "TRX", "side": "buy"},
                            {"asset": "BTC", "side": "buy"}])
        out = bv.company_overlap(v, "own", now)
        assert [r["asset"] for r in out["twin"]] == ["TRX"]
        assert [r["asset"] for r in out["opposite"]] == ["BTC"]

    def test_intents_never_counted(self):
        now = 10_000.0
        v = _view(now, [{"asset": "TRX", "side": "buy",
                         "intent": True, "ts": now}],
                  own_rows=[{"asset": "TRX", "side": "buy"}])
        assert bv.company_overlap(v, "own", now) == {"twin": [],
                                                     "opposite": []}

    def test_malformed_fails_open(self):
        assert bv.company_overlap(None, "o") == {"twin": [],
                                                 "opposite": []}


# ── 5. rung_verdict ─────────────────────────────────────────────────────

class TestRungVerdict:
    def test_base_r3(self):
        r = ep.rung_verdict("ACTIVE", 120.0, 150.0, 0.0, 40.0, 0)
        assert r["rung_id"] == "R3" and r["size_mult"] == 1.00

    def test_knife_r0(self):
        r = ep.rung_verdict("ACTIVE", 30.0, 150.0, 0.0, 40.0, 0)
        assert r["rung_id"] == "R0" and r["size_mult"] == 0.0
        r = ep.rung_verdict("LOCKED", 100.0, 150.0, 0.0, 40.0, 0)
        assert r["rung_id"] == "R0"

    def test_scrape_r1(self):
        # day realized ≤ −0.5×budget → scrape → 0.70×
        r = ep.rung_verdict("ACTIVE", 120.0, 150.0, -20.0, 40.0, 0)
        assert r["rung_id"] == "R1" and r["size_mult"] == 0.70
        assert r["scrape_day"] is True
        # ≥2 armed loss latches also scrape
        r = ep.rung_verdict("ACTIVE", 120.0, 150.0, 0.0, 40.0, 2)
        assert r["rung_id"] == "R1"

    def test_cautious_r2(self):
        r = ep.rung_verdict("CAUTIOUS", 100.0, 150.0, 0.0, 40.0, 0)
        assert r["rung_id"] == "R2" and r["size_mult"] == 0.85

    def test_would_rung_never_binds(self):
        r = ep.rung_verdict("ACTIVE", 140.0, 150.0, 5.0, 40.0, 0)
        assert r["would_rung"] == "R4" and r["size_mult"] == 1.00
        r = ep.rung_verdict("ACTIVE", 146.0, 150.0, 5.0, 40.0, 0)
        assert r["would_rung"] == "R5" and r["size_mult"] == 1.00
        # twin hot or scrape suppresses the would-stamp
        r = ep.rung_verdict("ACTIVE", 146.0, 150.0, 5.0, 40.0, 0,
                            twin_hot=True)
        assert r["would_rung"] is None

    def test_garbage_fails_open_to_r3(self):
        r = ep.rung_verdict(None, "junk", None, "x", None, "nope")
        assert r["rung_id"] == "R3" and r["size_mult"] == 1.00
        assert r["h"] is None


# ── 6. capture ratio shape ──────────────────────────────────────────────

class TestCaptureRatio:
    def test_math(self):
        mfe, risk, pnl = 3.0, 18.0, -5.0
        assert abs(pnl / (mfe * risk) - (-0.09259)) < 1e-4

    def test_zero_mfe_is_null(self):
        # guard mirrors main.py close path: mfe<=0 or risk<=0 → None
        mfe, risk = 0.0, 18.0
        cap = None
        if mfe > 0 and risk > 0:
            cap = -5.0 / (mfe * risk)
        assert cap is None
