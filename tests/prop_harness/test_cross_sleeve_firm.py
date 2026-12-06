"""GIDEON cross-sleeve firm policy pins (CEO-3 P3/P5/P6, 2026-12-06).

The module is pure and fail-open; these pins lock the verdict math:
concentration guard deny grid, flip/loss penalty stacking + cap +
peers-only, loss qualification, prune/dedup, publish shape, staleness.
"""

from prop_harness.brains import cross_sleeve_firm as csf

NOW = 1_800_000_000.0


def _row(ts=NOW, exposure=None, **kw):
    row = {"ts": ts, "exposure": exposure or []}
    row.update(kw)
    return row


def _exp(asset, side, intent=False):
    r = {"asset": asset, "side": side, "risk_usd": 10.0}
    if intent:
        r["intent"] = True
    return r


# ── qualifies_loss_broadcast ───────────────────────────────────────────

def test_loss_broadcast_qualifies_at_threshold():
    assert csf.qualifies_loss_broadcast(
        pnl=-7.5, risk_usd=10.0, hold_s=900.0) is True
    assert csf.qualifies_loss_broadcast(
        pnl=-8.0, risk_usd=10.0, hold_s=1200.0) is True


def test_loss_broadcast_rejects_small_loss_and_fast_flush():
    # -0.5R: below the min_r bar.
    assert csf.qualifies_loss_broadcast(
        pnl=-5.0, risk_usd=10.0, hold_s=2000.0) is False
    # -2R but held 60s: an immediate flush reaction, not a defeat.
    assert csf.qualifies_loss_broadcast(
        pnl=-20.0, risk_usd=10.0, hold_s=60.0) is False


def test_loss_broadcast_dark_inputs_never_qualify():
    assert csf.qualifies_loss_broadcast(
        pnl=None, risk_usd=10.0, hold_s=1000.0) is False
    assert csf.qualifies_loss_broadcast(
        pnl=-8.0, risk_usd=0.0, hold_s=1000.0) is False
    assert csf.qualifies_loss_broadcast(
        pnl=-8.0, risk_usd=10.0, hold_s=None) is False
    assert csf.qualifies_loss_broadcast(
        pnl=-8.0, risk_usd=10.0, hold_s=1000.0, min_r=0.0) is False


# ── prune_loss_events ──────────────────────────────────────────────────

def test_prune_drops_expired_and_keeps_latest_per_pair():
    events = [
        {"asset": "xyz:GOLD", "side": "buy", "until": NOW - 1},   # expired
        {"asset": "BTC", "side": "sell", "until": NOW + 100},
        {"asset": "BTC", "side": "sell", "until": NOW + 500},    # newer wins
        {"asset": "BTC", "side": "buy", "until": NOW + 300},
        "garbage",
        {"asset": "", "side": "buy", "until": NOW + 100},
    ]
    out = csf.prune_loss_events(events, NOW)
    assert out == [
        {"asset": "BTC", "side": "buy", "until": NOW + 300},
        {"asset": "BTC", "side": "sell", "until": NOW + 500},
    ]


def test_prune_keeps_r_when_present():
    out = csf.prune_loss_events(
        [{"asset": "ETH", "side": "buy", "until": NOW + 10, "r": -0.9}],
        NOW)
    assert out[0]["r"] == -0.9


# ── publish_fields ─────────────────────────────────────────────────────

def test_publish_fields_only_meaningful_keys():
    assert csf.publish_fields() == {}
    out = csf.publish_fields(headroom=22.5, gambit_active=True, now=NOW)
    assert out == {"headroom": 22.5, "gambit_active": True}


def test_publish_fields_flip_lock_shape_and_loss_pruning():
    out = csf.publish_fields(
        flip_lock={"deny_side": "SELL", "until": NOW + 100},
        loss_events=[{"asset": "BTC", "side": "buy", "until": NOW - 1},
                     {"asset": "BTC", "side": "buy", "until": NOW + 60}],
        now=NOW)
    assert out["flip_lock"] == {"deny_side": "sell", "until": NOW + 100}
    assert out["loss_events"] == [
        {"asset": "BTC", "side": "buy", "until": NOW + 60}]
    # Malformed flip lock → absent, never zero-ish.
    assert "flip_lock" not in csf.publish_fields(
        flip_lock={"deny_side": "", "until": NOW + 1})


# ── concentration_deny (CEO-P5) ────────────────────────────────────────

def _conc_view():
    return {"sleeves": {
        "own": _row(exposure=[_exp("BTC", "buy")]),
        "wounded": _row(exposure=[_exp("BTC", "buy")], headroom=10.0),
        "peer3": _row(exposure=[_exp("BTC", "buy")]),
    }}


def test_concentration_deny_fires_wounded_plus_three_firm_wide():
    deny = csf.concentration_deny(_conc_view(), "own", "BTC", "buy", NOW)
    assert deny is not None
    assert deny["rule"] == "concentration_guard"
    assert deny["wounded_id"] == "wounded"
    assert deny["firm_count"] == 3


def test_concentration_gambit_armed_is_wounded_without_headroom():
    view = {"sleeves": {
        "own": _row(exposure=[_exp("BTC", "buy")]),
        "gamb": _row(exposure=[_exp("BTC", "buy")], gambit_active=True),
        "peer3": _row(exposure=[_exp("BTC", "buy")]),
    }}
    deny = csf.concentration_deny(view, "own", "BTC", "buy", NOW)
    assert deny is not None and deny["wounded_id"] == "gamb"


def test_concentration_no_deny_when_healthy_or_below_count():
    # Nobody wounded.
    view = {"sleeves": {
        "own": _row(exposure=[_exp("BTC", "buy")]),
        "p2": _row(exposure=[_exp("BTC", "buy")], headroom=500.0),
        "p3": _row(exposure=[_exp("BTC", "buy")], headroom=500.0),
    }}
    assert csf.concentration_deny(view, "own", "BTC", "buy", NOW) is None
    # Wounded but only 2 firm-wide.
    view2 = {"sleeves": {
        "own": _row(exposure=[_exp("BTC", "buy")]),
        "w": _row(exposure=[_exp("BTC", "buy")], headroom=5.0),
    }}
    assert csf.concentration_deny(view2, "own", "BTC", "buy", NOW) is None


def test_concentration_ignores_opposite_side_stale_and_intents():
    view = {"sleeves": {
        "own": _row(),
        "w": _row(exposure=[_exp("BTC", "sell"),        # wrong side
                            _exp("BTC", "buy", intent=True)],  # intent
                  headroom=5.0),
        "stale": _row(ts=NOW - 500.0,
                      exposure=[_exp("BTC", "buy")], headroom=1.0),
    }}
    assert csf.concentration_deny(view, "own", "BTC", "buy", NOW) is None


def test_concentration_dark_inputs_fail_open():
    assert csf.concentration_deny(None, "own", "BTC", "buy", NOW) is None
    assert csf.concentration_deny({}, "own", "", "buy", NOW) is None
    assert csf.concentration_deny(
        _conc_view(), "own", "BTC", "sideways", NOW) is None
    assert csf.concentration_deny(
        _conc_view(), "own", "BTC", "buy", NOW,
        min_firm_count=0) is None


def test_concentration_asset_norm_xyz_prefix():
    view = {"sleeves": {
        "own": _row(),
        "w": _row(exposure=[_exp("xyz:GOLD", "buy")], headroom=5.0),
        "p3": _row(exposure=[_exp("GOLD", "buy")]),
        "p4": _row(exposure=[_exp("xyz:GOLD", "buy")]),
    }}
    deny = csf.concentration_deny(view, "own", "xyz:GOLD", "buy", NOW)
    assert deny is not None and deny["asset"] == "GOLD"


# ── firm_floor_penalty (CEO-P3 + P6) ───────────────────────────────────

def test_flip_lock_taxes_deny_side_peers_only():
    view = {"sleeves": {
        "own": _row(flip_lock={"deny_side": "sell", "until": NOW + 100}),
        "peer": _row(flip_lock={"deny_side": "sell", "until": NOW + 100}),
    }}
    # Peer's lock taxes the deny side.
    pen, detail = csf.firm_floor_penalty(view, "own", "BTC", "sell", NOW)
    assert pen == 0.5 and detail["flip"][0]["seat"] == "peer"
    # Own lock never taxes (R1 already denies absolutely).
    pen2, _ = csf.firm_floor_penalty(view, "peer", "BTC", "sell", NOW)
    assert pen2 == 0.5  # only the OTHER row ("own") counts
    # The non-deny side is untaxed.
    pen3, _ = csf.firm_floor_penalty(view, "own", "BTC", "buy", NOW)
    assert pen3 == 0.0


def test_loss_quarantine_taxes_exact_asset_side_only():
    view = {"sleeves": {
        "peer": _row(loss_events=[
            {"asset": "BTC", "side": "buy", "until": NOW + 500, "r": -0.9}]),
    }}
    pen, detail = csf.firm_floor_penalty(view, "own", "BTC", "buy", NOW)
    assert pen == 0.5 and detail["loss"][0]["r"] == -0.9
    assert csf.firm_floor_penalty(
        view, "own", "BTC", "sell", NOW)[0] == 0.0
    assert csf.firm_floor_penalty(
        view, "own", "ETH", "buy", NOW)[0] == 0.0
    # xyz: prefix normalizes.
    assert csf.firm_floor_penalty(
        view, "own", "xyz:BTC", "buy", NOW)[0] == 0.5


def test_penalties_stack_and_cap():
    view = {"sleeves": {
        "p1": _row(flip_lock={"deny_side": "buy", "until": NOW + 100}),
        "p2": _row(loss_events=[
            {"asset": "BTC", "side": "buy", "until": NOW + 100}]),
        "p3": _row(flip_lock={"deny_side": "buy", "until": NOW + 100}),
    }}
    pen, detail = csf.firm_floor_penalty(view, "own", "BTC", "buy", NOW)
    assert pen == 1.0  # 1.5 raw, capped
    assert detail["capped"] is True
    # One loss penalty per seat even with duplicate rows.
    view["sleeves"]["p2"]["loss_events"].append(
        {"asset": "BTC", "side": "buy", "until": NOW + 200})
    pen2, _ = csf.firm_floor_penalty(view, "own", "BTC", "buy", NOW)
    assert pen2 == 1.0


def test_expired_locks_and_events_never_tax():
    view = {"sleeves": {
        "p1": _row(flip_lock={"deny_side": "buy", "until": NOW - 1}),
        "p2": _row(loss_events=[
            {"asset": "BTC", "side": "buy", "until": NOW - 1}]),
    }}
    assert csf.firm_floor_penalty(view, "own", "BTC", "buy", NOW)[0] == 0.0


def test_kill_switches_and_dark_plane():
    view = {"sleeves": {
        "p1": _row(flip_lock={"deny_side": "buy", "until": NOW + 100}),
        "p2": _row(loss_events=[
            {"asset": "BTC", "side": "buy", "until": NOW + 100}]),
    }}
    assert csf.firm_floor_penalty(
        view, "own", "BTC", "buy", NOW, flip_enabled=False)[0] == 0.5
    assert csf.firm_floor_penalty(
        view, "own", "BTC", "buy", NOW, loss_enabled=False)[0] == 0.5
    assert csf.firm_floor_penalty(
        view, "own", "BTC", "buy", NOW,
        flip_enabled=False, loss_enabled=False)[0] == 0.0
    assert csf.firm_floor_penalty(None, "own", "BTC", "buy", NOW) == (0.0, {})
    assert csf.firm_floor_penalty(
        view, "own", "BTC", "buy", NOW, penalty_cap=0.0) == (0.0, {})


def test_stale_peers_never_tax():
    view = {"sleeves": {
        "old": _row(ts=NOW - 500.0,
                    flip_lock={"deny_side": "buy", "until": NOW + 1000}),
    }}
    assert csf.firm_floor_penalty(view, "own", "BTC", "buy", NOW)[0] == 0.0
