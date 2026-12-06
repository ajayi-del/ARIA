"""Sleeve arbiter pins (Governor 2026-12-05 orders).

Rules under test: per-side crypto floors, anti-flip lock, peak clamp,
headroom floor, auto-gambit (arm/revive/risk override), state round-trip,
fail-open paths, master kill semantics.
"""

from __future__ import annotations

from prop_harness.brains import sleeve_arbiter as sar


NOW = 1_780_000_000.0


def _close(side, pnl, ts):
    return {"side": side, "pnl": pnl, "ts": ts}


# ── Rule 0: per-side crypto floors ──────────────────────────────────────

def test_side_floor_buy_denied_below_7():
    v = sar.side_floor_verdict("buy", True, 6.4,
                               buy_floor=7.0, sell_floor=6.5)
    assert v is not None and v["rule"] == "side_floor" and v["floor"] == 7.0


def test_side_floor_buy_admitted_at_7():
    assert sar.side_floor_verdict(
        "buy", True, 7.0, buy_floor=7.0, sell_floor=6.5) is None


def test_side_floor_sell_floor_is_6_5():
    assert sar.side_floor_verdict(
        "sell", True, 6.6, buy_floor=7.0, sell_floor=6.5) is None
    v = sar.side_floor_verdict("sell", True, 6.4,
                               buy_floor=7.0, sell_floor=6.5)
    assert v is not None and v["floor"] == 6.5


def test_side_floor_never_binds_tradfi():
    assert sar.side_floor_verdict(
        "buy", False, 1.0, buy_floor=7.0, sell_floor=6.5) is None


def test_side_floor_fail_open_on_dark_coh_and_zero_floor():
    assert sar.side_floor_verdict(
        "buy", True, None, buy_floor=7.0, sell_floor=6.5) is None
    assert sar.side_floor_verdict(
        "buy", True, 3.0, buy_floor=0.0, sell_floor=0.0) is None


# ── Rule 3: headroom-adaptive floor ─────────────────────────────────────

def test_headroom_floor_binds_only_below_trigger():
    v = sar.headroom_floor_verdict(39.9, True, 7.2,
                                   trigger_usd=40.0, target_floor=7.5)
    assert v is not None and v["floor"] == 7.5
    assert sar.headroom_floor_verdict(
        40.0, True, 7.2, trigger_usd=40.0, target_floor=7.5) is None
    assert sar.headroom_floor_verdict(
        39.9, True, 7.6, trigger_usd=40.0, target_floor=7.5) is None


def test_headroom_floor_never_binds_tradfi_or_disabled():
    assert sar.headroom_floor_verdict(
        10.0, False, 1.0, trigger_usd=40.0, target_floor=7.5) is None
    assert sar.headroom_floor_verdict(
        10.0, True, 1.0, trigger_usd=0.0, target_floor=7.5) is None


# ── Rule 1: anti-flip lock ──────────────────────────────────────────────

def _banked_buy_closes(n=5, pnl=12.0, ts=NOW - 600):
    return [_close("buy", pnl, ts + i) for i in range(n)]


def test_flip_lock_arms_at_bank_threshold_and_denies_opposite():
    state, changed, event = {}, False, None
    deny, event, state, changed = sar.flip_lock_verdict_fn(
        state, "sell", _banked_buy_closes(), NOW,
        window_s=14400.0, bank_usd=50.0, cooloff_s=10800.0)
    assert event is not None and event["deny_side"] == "sell"
    assert event["banked_side"] == "buy" and event["bank"] == 60.0
    assert deny is not None and deny["rule"] == "flip_lock"
    assert changed and state["flip_lock"]["deny_side"] == "sell"
    assert state["flip_lock"]["until"] == NOW + 10800.0


def test_flip_lock_banked_side_is_never_denied():
    deny, event, state, _ = sar.flip_lock_verdict_fn(
        {}, "buy", _banked_buy_closes(), NOW,
        window_s=14400.0, bank_usd=50.0, cooloff_s=10800.0)
    assert deny is None and event is not None


def test_flip_lock_expires_after_cooloff():
    deny, event, state, _ = sar.flip_lock_verdict_fn(
        {}, "sell", _banked_buy_closes(), NOW,
        window_s=14400.0, bank_usd=50.0, cooloff_s=10800.0)
    # Cooloff passed AND the banking evidence aged out of the window.
    later = NOW + 14400.0 + 10800.0 + 1.0
    deny2, event2, state2, changed2 = sar.flip_lock_verdict_fn(
        state, "sell", [], later,
        window_s=14400.0, bank_usd=50.0, cooloff_s=10800.0)
    assert deny2 is None and "flip_lock" not in state2 and changed2


def test_flip_lock_below_threshold_no_arm():
    deny, event, state, changed = sar.flip_lock_verdict_fn(
        {}, "sell", _banked_buy_closes(pnl=9.0), NOW,
        window_s=14400.0, bank_usd=50.0, cooloff_s=10800.0)
    assert deny is None and event is None and not changed


def test_flip_lock_ignores_rows_outside_window():
    stale = _banked_buy_closes(ts=NOW - 20000)
    deny, event, _, _ = sar.flip_lock_verdict_fn(
        {}, "sell", stale, NOW,
        window_s=14400.0, bank_usd=50.0, cooloff_s=10800.0)
    assert deny is None and event is None


def test_flip_lock_larger_bank_wins_and_lock_survives_roundtrip(tmp_path):
    # sell bank larger → lock denies buy
    closes = ([_close("buy", 60.0, NOW - 100)]
              + [_close("sell", 70.0, NOW - 90)])
    deny, event, state, _ = sar.flip_lock_verdict_fn(
        {}, "buy", closes, NOW,
        window_s=14400.0, bank_usd=50.0, cooloff_s=10800.0)
    assert state["flip_lock"]["deny_side"] == "buy"
    assert deny is not None
    arb = sar.SleeveArbiter(tmp_path / "sleeve_arbiter.json")
    arb.save(state)
    loaded = arb.load()
    assert loaded["flip_lock"]["deny_side"] == "buy"
    deny2, _, _, _ = sar.flip_lock_verdict_fn(
        loaded, "buy", [], NOW + 10,
        window_s=14400.0, bank_usd=50.0, cooloff_s=10800.0)
    # Lock persists even with the evidence aged out of a fresh read.
    assert deny2 is not None and deny2["rule"] == "flip_lock"


def test_flip_lock_corrupt_state_fail_open(tmp_path):
    p = tmp_path / "sleeve_arbiter.json"
    p.write_text("{not json")
    arb = sar.SleeveArbiter(p)
    assert arb.load() == {}


# ── Rule 2: peak clamp ──────────────────────────────────────────────────

def test_peak_clamp_binds_past_trigger_tighten_only():
    risk, ev = sar.peak_clamp_risk(
        44.0, 90.0, [10.0, 14.0, 20.0], clamp_usd=80.0, mult=1.5)
    assert ev is not None and ev["median_risk"] == 14.0
    assert risk == 21.0 and risk < 44.0


def test_peak_clamp_never_raises_and_needs_n2():
    risk, ev = sar.peak_clamp_risk(
        10.0, 90.0, [10.0, 14.0, 20.0], clamp_usd=80.0, mult=1.5)
    assert risk == 10.0 and ev is None
    risk, ev = sar.peak_clamp_risk(
        44.0, 90.0, [20.0], clamp_usd=80.0, mult=1.5)
    assert risk == 44.0 and ev is None


def test_peak_clamp_below_trigger_inert():
    risk, ev = sar.peak_clamp_risk(
        44.0, 79.99, [10.0, 14.0], clamp_usd=80.0, mult=1.5)
    assert risk == 44.0 and ev is None


# ── Rule 4: auto-gambit ─────────────────────────────────────────────────

def test_gambit_arms_at_trigger_but_never_when_locked():
    assert sar.gambit_should_arm(100.0, "CAUTIOUS", trigger_usd=100.0)
    assert sar.gambit_should_arm(45.65, "ACTIVE", trigger_usd=100.0)
    assert not sar.gambit_should_arm(100.01, "ACTIVE", trigger_usd=100.0)
    assert not sar.gambit_should_arm(50.0, "LOCKED", trigger_usd=100.0)
    assert not sar.gambit_should_arm(50.0, "BREACHED", trigger_usd=100.0)
    assert not sar.gambit_should_arm(0.0, "ACTIVE", trigger_usd=100.0)


def test_gambit_arm_then_revive_after_3_consecutive_wins():
    state, changed, event = sar.gambit_update(
        {}, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[], now=NOW)
    assert event is not None and event["kind"] == "gambit_armed"
    assert sar.gambit_active(state) is not None
    closes = [_close("buy", 30.0, NOW + 10), _close("buy", 20.0, NOW + 20)]
    state, _, event = sar.gambit_update(
        state, headroom=110.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=closes, now=NOW + 30)
    assert event is None  # 2 wins — still active
    assert sar.gambit_active(state)["wins"] == 2
    # A loss resets the streak.
    state, _, _ = sar.gambit_update(
        state, headroom=110.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", -35.0, NOW + 40)], now=NOW + 50)
    assert sar.gambit_active(state)["wins"] == 0
    # Three straight wins → revived, register cleared.
    wins3 = [_close("sell", 30.0, NOW + 60), _close("sell", 30.0, NOW + 70),
             _close("sell", 30.0, NOW + 80)]
    state, _, event = sar.gambit_update(
        state, headroom=110.0, band="ACTIVE", trigger_usd=100.0,
        revive_wins=3, closes=wins3, now=NOW + 90)
    assert event is not None and event["kind"] == "gambit_revived"
    assert sar.gambit_active(state) is None


def test_gambit_does_not_rearm_while_headroom_recovered():
    state, _, _ = sar.gambit_update(
        {}, headroom=150.0, band="ACTIVE", trigger_usd=100.0,
        revive_wins=3, closes=[], now=NOW)
    assert sar.gambit_active(state) is None


def test_gambit_scratch_band_holds_streak_both_signs():
    # Armed with 1 win; a fee-negative BE scratch (−$0.02) HOLDS the
    # streak (the G1 deadzone BE lock's whole job is producing these) and
    # a fee-positive scratch (+$0.02) does NOT count as a win.
    state, _, _ = sar.gambit_update(
        {}, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[], now=NOW)
    state, _, _ = sar.gambit_update(
        state, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", 25.0, NOW + 10)], now=NOW + 20)
    assert sar.gambit_active(state)["wins"] == 1
    state, _, _ = sar.gambit_update(
        state, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", -0.02, NOW + 30)],
        now=NOW + 40)
    assert sar.gambit_active(state)["wins"] == 1  # scratch holds, not reset
    state, _, event = sar.gambit_update(
        state, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3,
        closes=[_close("buy", 0.02, NOW + 50), _close("buy", 0.50, NOW + 60)],
        now=NOW + 70)
    assert event is None
    assert sar.gambit_active(state)["wins"] == 1  # scratches never inflate
    # Scratches still advance the cursor — re-feeding the same closes on
    # the next pass must not re-count them.
    state, _, _ = sar.gambit_update(
        state, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3,
        closes=[_close("buy", 0.02, NOW + 50), _close("buy", 0.50, NOW + 60)],
        now=NOW + 80)
    assert sar.gambit_active(state)["wins"] == 1


def test_gambit_scratch_band_real_win_and_loss_still_move_streak():
    state, _, _ = sar.gambit_update(
        {}, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[], now=NOW)
    # A real win beyond the band increments...
    state, _, _ = sar.gambit_update(
        state, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", 1.01, NOW + 10)], now=NOW + 20)
    assert sar.gambit_active(state)["wins"] == 1
    # ...a real loss beyond the band resets.
    state, _, _ = sar.gambit_update(
        state, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", -1.01, NOW + 30)], now=NOW + 40)
    assert sar.gambit_active(state)["wins"] == 0


def test_gambit_scratch_zero_is_legacy_bit_for_bit():
    state, _, _ = sar.gambit_update(
        {}, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[], now=NOW)
    state, _, _ = sar.gambit_update(
        state, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", 25.0, NOW + 10)], now=NOW + 20,
        scratch_usd=0.0)
    assert sar.gambit_active(state)["wins"] == 1
    # Legacy: pnl <= 0 resets — even a −$0.02 scratch.
    state, _, _ = sar.gambit_update(
        state, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", -0.02, NOW + 30)], now=NOW + 40,
        scratch_usd=0.0)
    assert sar.gambit_active(state)["wins"] == 0
    # Legacy: any pnl > 0 wins — even a +$0.02 scratch.
    state, _, _ = sar.gambit_update(
        state, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", 0.02, NOW + 50)], now=NOW + 60,
        scratch_usd=0.0)
    assert sar.gambit_active(state)["wins"] == 1


def test_gambit_revive_still_fires_through_scratches():
    # 3 real wins interleaved with scratches revive the seat.
    state, _, _ = sar.gambit_update(
        {}, headroom=80.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[], now=NOW)
    closes = [_close("buy", 30.0, NOW + 10), _close("buy", -0.50, NOW + 20),
              _close("buy", 30.0, NOW + 30), _close("buy", 0.20, NOW + 40),
              _close("buy", 30.0, NOW + 50)]
    state, _, event = sar.gambit_update(
        state, headroom=110.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=closes, now=NOW + 60)
    assert event is not None and event["kind"] == "gambit_revived"
    assert sar.gambit_active(state) is None


def test_gambit_risk_override_caps_by_executor_ceiling():
    # Cap = 0.98 × (headroom − hard_zero) — the executor's own ceiling.
    assert sar.gambit_risk_override(35.0, 100.0, 10.0) == 35.0
    assert sar.gambit_risk_override(35.0, 20.0, 10.0) == 0.98 * 10.0
    assert sar.gambit_risk_override(35.0, 0.0, 10.0) is None
    assert sar.gambit_risk_override(35.0, 10.0, 10.0) is None
    assert sar.gambit_risk_override(35.0, 9.0, 10.0) is None
    assert sar.gambit_risk_override(0.0, 100.0, 10.0) is None
    # hard_zero omitted → 0 (legacy-shaped callers).
    assert sar.gambit_risk_override(35.0, 20.0) == 0.98 * 20.0


def test_gambit_risk_override_dead_band_pin():
    # The 2026-12-05 dead band: 0.8×hr > hr−hz for all hr < 5×hz, so every
    # override was rejected downstream as "risk > cap" and zero gambit
    # brackets fired on the armed seats (mfp_10k hr 28.19 hz 10 → cap
    # 18.19). The override must now land strictly inside the cap.
    v = sar.gambit_risk_override(35.0, 28.19, 10.0)
    assert v is not None and v == 0.98 * (28.19 - 10.0) and v < 18.19
    # mfp_crypto's live numbers (hr 24.94): old form gave 19.95 > cap 14.94.
    v2 = sar.gambit_risk_override(35.0, 24.94, 10.0)
    assert v2 is not None and v2 == 0.98 * (24.94 - 10.0) and v2 < 14.94


def test_gambit_state_roundtrip(tmp_path):
    arb = sar.SleeveArbiter(tmp_path / "sleeve_arbiter.json")
    state, _, _ = sar.gambit_update(
        {}, headroom=90.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[], now=NOW)
    assert sar.gambit_active(state)["wins"] == 0
    state, _, _ = sar.gambit_update(
        state, headroom=90.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", 30.0, NOW + 5)], now=NOW + 6)
    assert sar.gambit_active(state)["wins"] == 1
    arb.save(state)
    loaded = arb.load()
    assert sar.gambit_active(loaded)["wins"] == 1
    # A restart must NOT recount already-consumed closes.
    state2, _, _ = sar.gambit_update(
        loaded, headroom=90.0, band="CAUTIOUS", trigger_usd=100.0,
        revive_wins=3, closes=[_close("buy", 30.0, NOW + 5)], now=NOW + 10)
    assert sar.gambit_active(state2)["wins"] == 1


# ── Journal tail coverage (CEO 2026-12-05 T5.3: fixed 512KB tail covered
#    <1h on a busy seat — the 4h flip bank could never accumulate) ───────

def test_tail_window_need_covers_flip_window_and_day():
    # now at 23:00 UTC: the peak clamp's day-median needs the whole day.
    import datetime as _dt
    now = _dt.datetime(2026, 12, 5, 23, 0,
                       tzinfo=_dt.timezone.utc).timestamp()
    need = sar.tail_window_need(now, 14400.0)
    assert need >= 23 * 3600 - 1 and need > 14400.0
    # Just after midnight: the flip window dominates.
    now2 = _dt.datetime(2026, 12, 5, 0, 0, 30,
                        tzinfo=_dt.timezone.utc).timestamp()
    assert sar.tail_window_need(now2, 14400.0) == 14400.0
    # Degenerate window → day elapsed, floored at 60s.
    assert sar.tail_window_need(now2, 0.0) >= 30.0
    early = _dt.datetime(2026, 12, 5, 0, 0, 5,
                         tzinfo=_dt.timezone.utc).timestamp()
    assert sar.tail_window_need(early, 0.0) == 60.0


def _tail_harness(tmp_path, journal, incremental=True, backfill=33554432):
    from types import SimpleNamespace
    from prop_harness.main import Harness
    fake = SimpleNamespace(
        config=SimpleNamespace(arb_tail_incremental=incremental,
                               arb_flip_window_s=14400.0,
                               arb_tail_backfill_bytes=backfill),
        journal=journal,
        _arb_tail_ts=0.0, _arb_tail_cache=[],
        _arb_tail_off=None, _arb_tail_short_ts=0.0)
    return Harness, fake


def _close_line(pnl, ts):
    import json as _json
    return _json.dumps({"type": "reconcile_closed_external",
                        "side": "buy", "realized_pnl_final": pnl,
                        "ts": ts})


def test_tail_cursor_sees_beyond_legacy_512k(tmp_path):
    # A close written >512KB back is invisible to the legacy tail but must
    # be visible to the cursor reader (the flip-lock evidence class).
    j = tmp_path / "events.jsonl"
    old_close_ts = NOW - 3600.0
    pad = '{"type":"noise","pad":"' + "x" * 90 + '"}\n'
    with open(j, "w") as fh:
        fh.write(_close_line(12.0, old_close_ts) + "\n")
        fh.write(pad * 8000)  # ~750KB of noise after the close
    assert j.stat().st_size > 600_000
    Harness, legacy = _tail_harness(tmp_path, j, incremental=False)
    assert [r for r in Harness._arb_journal_tail(legacy, NOW)
            if "pnl" in r] == []
    Harness, cur = _tail_harness(tmp_path, j, incremental=True)
    rows = Harness._arb_journal_tail(cur, NOW)
    closes = [r for r in rows if "pnl" in r]
    assert len(closes) == 1 and closes[0]["pnl"] == 12.0


def test_tail_cursor_incremental_appends_without_duplicates(tmp_path):
    j = tmp_path / "events.jsonl"
    j.write_text(_close_line(10.0, NOW - 100.0) + "\n")
    Harness, fake = _tail_harness(tmp_path, j)
    rows1 = Harness._arb_journal_tail(fake, NOW)
    assert len([r for r in rows1 if "pnl" in r]) == 1
    with open(j, "a") as fh:
        fh.write(_close_line(20.0, NOW - 50.0) + "\n")
    rows2 = Harness._arb_journal_tail(fake, NOW + 61.0)
    closes = [r for r in rows2 if "pnl" in r]
    assert len(closes) == 2 and [c["pnl"] for c in closes] == [10.0, 20.0]
    # Memo: a read inside 60s serves the cache unchanged.
    rows3 = Harness._arb_journal_tail(fake, NOW + 70.0)
    assert rows3 is rows2


def test_tail_short_coverage_telemetry(tmp_path):
    import json as _json
    j = tmp_path / "events.jsonl"
    pad = '{"type":"noise","pad":"' + "x" * 90 + '"}\n'
    j.write_text(_close_line(5.0, NOW - 100.0) + "\n" + pad * 200)
    Harness, fake = _tail_harness(tmp_path, j, backfill=1024)
    Harness._arb_journal_tail(fake, NOW)
    kinds = [_json.loads(l)["type"] for l in
             j.read_text().splitlines() if "sleeve_arbiter" in l]
    assert "sleeve_arbiter_tail_short" in kinds


# ── Governor 2026-12-05: stocks fire gambits on the tradfi coh scale ─────

def test_gambit_tradfi_floor_verdict():
    # Deny below the tradfi gambit floor (4.0), admit at/above.
    d = sar.gambit_tradfi_floor_verdict(3.9, 4.0)
    assert d is not None and d["rule"] == "gambit_coh_floor" \
        and d["floor"] == 4.0 and d["coh"] == 3.9
    assert sar.gambit_tradfi_floor_verdict(4.0, 4.0) is None
    assert sar.gambit_tradfi_floor_verdict(7.2, 4.0) is None
    # Fail-open on dark coh; floor <= 0 disables.
    assert sar.gambit_tradfi_floor_verdict(None, 4.0) is None
    assert sar.gambit_tradfi_floor_verdict("x", 4.0) is None
    assert sar.gambit_tradfi_floor_verdict(3.9, 0.0) is None
    assert sar.gambit_tradfi_floor_verdict(3.9, None) is None


def test_post_clip_floor_gambit_exemption():
    from types import SimpleNamespace
    from prop_harness.main import _post_clip_floor_usd
    cfg = SimpleNamespace(min_viable_risk_usd=7.0,
                          eval_tradfi_min_risk_enabled=True,
                          eval_tradfi_min_risk_usd=25.0)
    # Normal: tradfi maxes in the $25 policy floor; crypto stays at $7.
    assert _post_clip_floor_usd(cfg, "xyz:NVDA") == 25.0
    assert _post_clip_floor_usd(cfg, "SOL") == 7.0
    # Under the gambit the $25 tradfi max is exempted (gambit size IS the
    # max-safe risk); the $7 not-dust floor still binds.
    assert _post_clip_floor_usd(cfg, "xyz:NVDA", gambit_active=True) == 7.0
    assert _post_clip_floor_usd(cfg, "SOL", gambit_active=True) == 7.0
    # eval floor disabled → no max either way.
    cfg2 = SimpleNamespace(min_viable_risk_usd=7.0,
                           eval_tradfi_min_risk_enabled=False,
                           eval_tradfi_min_risk_usd=25.0)
    assert _post_clip_floor_usd(cfg2, "xyz:NVDA") == 7.0


# ── Gambit latch clear (CEO-4 HIGH #1, 2026-12-05) ──────────────────────

def _armed_state(now=NOW, wins=1):
    return {"gambit": {"active": True, "armed_at": now - 60.0,
                       "wins": wins, "last_close_ts": now - 10.0,
                       "headroom_at_arm": 45.0}}


def test_gambit_cleared_on_locked_latch():
    # An armed gambit must NOT survive a LOCKED transition — the
    # Governor's floor outranks the gambit at HOLD time, not just arm
    # time (gambit_should_arm already blocks arming under the latch).
    state, changed, event = sar.gambit_update(
        _armed_state(), headroom=9.44, band="LOCKED",
        trigger_usd=100.0, revive_wins=3, closes=[], now=NOW)
    assert changed and sar.gambit_active(state) is None
    assert event is not None and event["kind"] == "gambit_latch_cleared"
    assert event["band"] == "LOCKED" and event["wins"] == 1
    assert event["armed_at"] == NOW - 60.0


def test_gambit_cleared_on_breached_latch():
    state, changed, event = sar.gambit_update(
        _armed_state(wins=2), headroom=-3.0, band="BREACHED",
        trigger_usd=100.0, revive_wins=3, closes=[], now=NOW)
    assert changed and sar.gambit_active(state) is None
    assert event["kind"] == "gambit_latch_cleared" \
        and event["band"] == "BREACHED" and event["wins"] == 2


def test_gambit_latch_clear_disabled_is_legacy():
    # Kill switch OFF = pre-fix bit-for-bit: the armed gambit rides
    # through a LOCKED band (the defect this repair removes).
    state, changed, event = sar.gambit_update(
        _armed_state(), headroom=9.44, band="LOCKED",
        trigger_usd=100.0, revive_wins=3, closes=[], now=NOW,
        latch_clear=False)
    assert event is None and sar.gambit_active(state) is not None
    assert sar.gambit_active(state)["wins"] == 1


def test_gambit_no_clear_event_when_unarmed():
    # LOCKED band with no gambit register: no event, no state churn —
    # the clear must never fire from a cold state.
    state, changed, event = sar.gambit_update(
        {}, headroom=9.44, band="LOCKED",
        trigger_usd=100.0, revive_wins=3, closes=[], now=NOW)
    assert event is None and not changed and sar.gambit_active(state) is None


def test_gambit_clear_wins_over_win_counting():
    # A LOCKED band and a fresh winning close in the same tick: the
    # latch clear fires and the win is never counted.
    state, changed, event = sar.gambit_update(
        _armed_state(), headroom=9.44, band="LOCKED",
        trigger_usd=100.0, revive_wins=3,
        closes=[_close("buy", 30.0, NOW - 5.0)], now=NOW)
    assert event["kind"] == "gambit_latch_cleared"
    assert sar.gambit_active(state) is None


# ── side_banks clock-skew guard (the ts > now+60 filter) ─────────────────

def test_side_banks_future_skew_guard():
    # Closes stamped more than 60s in the FUTURE are excluded (clock
    # skew / corrupt ts must never arm the flip lock); within 60s is
    # admitted.
    closes = ([_close("buy", 40.0, NOW + 30.0)]       # inside guard
              + [_close("buy", 40.0, NOW + 120.0)]    # skewed — dropped
              + [_close("buy", 20.0, NOW - 100.0)])   # normal past
    banks = sar.side_banks(closes, NOW, 14400.0)
    assert banks["buy"] == 60.0 and banks["sell"] == 0.0
    # A skewed row alone can never reach the bank threshold.
    skewed = [_close("buy", 500.0, NOW + 3600.0)]
    assert sar.side_banks(skewed, NOW, 14400.0)["buy"] == 0.0


# ── Peak clamp as floor-of-floors (CEO-4 Option B, 2026-12-05) ───────────

def test_peak_clamp_composes_under_gambit_override():
    # Option B: the peak clamp evaluates on the gambit-overridden risk
    # and only ever TIGHTENS further (main.py enforces min semantics via
    # the `_new_risk < risk` guard; the pure function's contract is that
    # it tightens ANY input past the trigger, gambit override included).
    # Gambit override class ($17.83 = 0.98×(28.19−10)) on a +$100 day
    # with a $10 median → cap $15 binds BELOW the override.
    new_risk, ev = sar.peak_clamp_risk(
        17.83, 100.0, [10.0, 10.0, 12.0],
        clamp_usd=80.0, mult=1.5)
    assert ev is not None and ev["rule"] == "peak_clamp"
    assert new_risk == 15.0 and new_risk < 17.83
    # And when the gambit override is already under the cap, the clamp
    # passes it through untouched (never raises).
    new_risk2, ev2 = sar.peak_clamp_risk(
        10.0, 100.0, [10.0, 10.0, 12.0], clamp_usd=80.0, mult=1.5)
    assert ev2 is None and new_risk2 == 10.0

