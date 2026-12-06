"""Sleeve arbiter (Governor orders 2026-12-05, census-tailored).

Five tighten-at-the-wall rules over the admission/placement path:

  Rule 0  per-side crypto floors — census (era-clean Dec 3+, n=207):
          buy floor 7.0 = +$149 expectancy class; sell floor 7.0 HURTS
          (−$26) → sells keep 6.5. Tighten-only vs the configured class
          floor: the executor's uniform floor still binds above these.
  Rule 1  anti-flip lock — both Dec givebacks were: side D banks
          ≥ +$50 over a trailing window, then ¬D flip entries erase it at
          escalated size. Banked side D → deny ¬D for the cooloff.
  Rule 2  size-at-peak clamp — the giveback amplifier was median risk
          $14.9 → peak-day tickets $44. Day gain ≥ +$80 → new risk ≤
          1.5× the day's median committed risk.
  Rule 3  headroom-adaptive floor — near the wall (headroom < $40) the
          seat admits only the paying cohort (crypto coh ≥ 7.5).
  Rule 4  auto-gambit (Governor 2026-12-05 evening: "make the gambits
          automatic — the moment an account has 100 usd left, gambits
          fire with high coherence to revive or breach; revive confirms
          after 3 wins and normal sizing continues"). Headroom ≤ trigger
          (and NOT latched LOCKED/BREACHED — the Governor's floor is
          never overridden) → gambit mode: fixed $35-class risk override
          (min(gambit_risk, 0.8×headroom)), crypto coh floor 7.0, max 2
          concurrent. 3 consecutive gambit wins → REVIVED → normal
          sizing resumes. Breach is the designed failure mode — the
          drawdown brain + algedonic latch own that terminal state.

Department template: verdict math is pure; the small SleeveArbiter class
owns ONLY the state register (program/sleeve_arbiter.json — the flip
lock and the gambit win streak MUST survive restarts, that is their
whole job). Fail-open everywhere: any fault → admit/normal size +
sleeve_arbiter_error at the call site.
"""

from __future__ import annotations

import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..io.journal import atomic_write_json, read_json


def _f(x: Any) -> float | None:
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def utc_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


# ── Journal tail coverage ────────────────────────────────────────────────

def tail_window_need(now: Any, flip_window_s: Any) -> float:
    """Seconds of journal history the arbiter must see at `now`: the wider
    of the flip-lock trailing window and the elapsed UTC day (the peak
    clamp's day-median input reaches back to 00:00 UTC). Floor 60s so a
    degenerate window never yields a zero-byte read."""
    now_f = _f(now)
    win = _f(flip_window_s) or 0.0
    if now_f is None:
        return max(win, 60.0)
    midnight = datetime.fromtimestamp(now_f, timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0).timestamp()
    return max(win, now_f - midnight, 60.0)


# ── Rule 0: per-side crypto floors ─────────────────────────────────────

def side_floor_verdict(side: Any, asset_is_crypto: bool, coherence: Any,
                       *, buy_floor: Any, sell_floor: Any
                       ) -> dict[str, Any] | None:
    """Deny crypto entries under the side-signed floor. xyz: never binds.
    Dark coh / zero-or-negative floor → admit (fail-open)."""
    if not asset_is_crypto:
        return None
    coh = _f(coherence)
    if coh is None:
        return None
    s = str(side or "").lower()
    floor = _f(buy_floor if s == "buy" else sell_floor)
    if floor is None or floor <= 0:
        return None
    if coh < floor:
        return {"rule": "side_floor", "side": s, "floor": floor,
                "coh": coh}
    return None


# ── Rule 3: headroom-adaptive floor ────────────────────────────────────

def headroom_floor_verdict(headroom: Any, asset_is_crypto: bool,
                           coherence: Any, *, trigger_usd: Any,
                           target_floor: Any) -> dict[str, Any] | None:
    """Near the wall, admit only the paying cohort. Raise-only: never
    lowers a floor, never binds tradfi, trigger<=0 disables."""
    trig = _f(trigger_usd)
    if trig is None or trig <= 0:
        return None
    if not asset_is_crypto:
        return None
    hr, coh, tgt = _f(headroom), _f(coherence), _f(target_floor)
    if hr is None or coh is None or tgt is None or tgt <= 0:
        return None
    if hr >= trig:
        return None
    if coh < tgt:
        return {"rule": "headroom_floor", "headroom": hr, "floor": tgt,
                "coh": coh}
    return None


# ── Rule 1: anti-flip lock ─────────────────────────────────────────────

def side_banks(closes: list[dict], now: float, window_s: float
               ) -> dict[str, float]:
    """Realized PnL summed by side over the trailing window."""
    banks = {"buy": 0.0, "sell": 0.0}
    for c in closes or []:
        ts, pnl = _f(c.get("ts")), _f(c.get("pnl"))
        s = str(c.get("side") or "").lower()
        if ts is None or pnl is None or s not in banks:
            continue
        if ts > now + 60.0 or now - ts > window_s:
            continue
        banks[s] += pnl
    return banks


def flip_lock_verdict_fn(state: dict, side: Any, closes: list[dict],
                         now: float, *, window_s: Any, bank_usd: Any,
                         cooloff_s: Any
                         ) -> tuple[dict | None, dict | None, dict, bool]:
    """Returns (deny|None, arm_event|None, new_state, state_changed).

    A side that banked ≥ bank_usd over the window locks the OPPOSITE
    side out for cooloff_s; re-qualifying extends the lock (the giveback
    regime persists while the bank persists). Expired locks clear. The
    banked side itself is never denied by this rule."""
    win, bank_thr, cool = _f(window_s), _f(bank_usd), _f(cooloff_s)
    if not win or win <= 0 or not bank_thr or bank_thr <= 0 or not cool \
            or cool <= 0:
        return None, None, state, False
    state = dict(state) if isinstance(state, dict) else {}
    lock = state.get("flip_lock")
    lock = dict(lock) if isinstance(lock, dict) else None
    changed = False
    if lock is not None:
        until = _f(lock.get("until"))
        if until is None or now >= until:
            lock = None
            state.pop("flip_lock", None)
            changed = True
    banks = side_banks(closes, now, win)
    # The larger qualifying bank owns the lock (deterministic on ties:
    # sell bank checked last wins only when strictly larger).
    banked = None
    if banks["buy"] >= bank_thr:
        banked = "buy"
    if banks["sell"] >= bank_thr and (
            banked is None or banks["sell"] > banks["buy"]):
        banked = "sell"
    event = None
    if banked is not None:
        deny_side = "sell" if banked == "buy" else "buy"
        new_until = now + cool
        if lock is None or lock.get("deny_side") != deny_side:
            event = {"banked_side": banked, "bank": banks[banked],
                     "deny_side": deny_side, "until": new_until,
                     "window_s": win, "cooloff_s": cool}
        if lock is None or lock.get("deny_side") != deny_side \
                or (_f(lock.get("until")) or 0.0) < new_until:
            lock = {"deny_side": deny_side, "until": new_until,
                    "armed_at": (lock or {}).get("armed_at", now),
                    "bank": banks[banked], "banked_side": banked}
            state["flip_lock"] = lock
            changed = True
    if lock is not None and str(side or "").lower() == str(
            lock.get("deny_side") or ""):
        return ({"rule": "flip_lock", "side": str(side or "").lower(),
                 "deny_side": lock.get("deny_side"),
                 "bank": lock.get("bank"), "until": lock.get("until")},
                event, state, changed)
    return None, event, state, changed


# ── Rule 2: size-at-peak clamp ─────────────────────────────────────────

def peak_clamp_risk(risk: Any, day_gain: Any, day_risks: list[Any],
                    *, clamp_usd: Any, mult: Any
                    ) -> tuple[float | None, dict | None]:
    """Tighten-only: returns (risk, clamp_event|None). Never raises
    risk; needs n≥2 honest median; day_gain below the trigger → pass."""
    r, gain = _f(risk), _f(day_gain)
    trig, m = _f(clamp_usd), _f(mult)
    if r is None or r <= 0 or gain is None:
        return r, None
    if trig is None or trig <= 0 or m is None or m <= 0:
        return r, None
    if gain < trig:
        return r, None
    rs = sorted(x for x in (_f(v) for v in day_risks or [])
                if x is not None and x > 0)
    if len(rs) < 2:
        return r, None
    cap = m * statistics.median(rs)
    if r > cap:
        return cap, {"rule": "peak_clamp", "cap": cap,
                     "median_risk": statistics.median(rs),
                     "day_gain": gain, "n": len(rs)}
    return r, None


# ── Rule 4: auto-gambit (revive-or-breach) ─────────────────────────────

def gambit_should_arm(headroom: Any, band: Any, *, trigger_usd: Any
                      ) -> bool:
    """Arms at headroom ≤ trigger. NEVER arms under a LOCKED/BREACHED
    band — the Governor's floor outranks the gambit (the mfp_free REST
    ruling: the last dollars above the firm wall are not re-gambled
    under a latch)."""
    trig = _f(trigger_usd)
    hr = _f(headroom)
    if trig is None or trig <= 0 or hr is None:
        return False
    if str(band or "").upper() in ("LOCKED", "BREACHED"):
        return False
    return 0.0 < hr <= trig


def gambit_update(state: dict, *, headroom: Any, band: Any,
                  trigger_usd: Any, revive_wins: Any,
                  closes: list[dict], now: float,
                  latch_clear: bool = True,
                  scratch_usd: Any = 1.0
                  ) -> tuple[dict, bool, dict | None]:
    """Advance the gambit register from fresh closes. Returns
    (new_state, changed, event|None) — event is gambit_armed /
    gambit_revived / gambit_latch_cleared. Win counting is lazy (closes
    with ts > last_close_ts since arming); consecutive wins reach
    revive_wins → mode exits. latch_clear: an armed gambit must not
    survive a LOCKED/BREACHED transition — the Governor's floor outranks
    the gambit at ARM time (gambit_should_arm) and at HOLD time alike.
    scratch_usd: a close with |pnl| <= scratch is a SCRATCH — neutral,
    the streak holds (the G1 deadzone BE lock's entire job is producing
    ≈−fees scratches; treating −$0.02 as a loss erased revive progress
    and treating +$0.02 as a win inflated it — both misread a breakeven
    defense as an outcome). pnl > scratch = win; pnl < −scratch =
    streak reset. scratch_usd <= 0 = legacy bit-for-bit (pnl > 0 wins,
    else resets)."""
    state = dict(state) if isinstance(state, dict) else {}
    g = state.get("gambit")
    g = dict(g) if isinstance(g, dict) else None
    changed = False
    event = None
    if g is None:
        if gambit_should_arm(headroom, band, trigger_usd=trigger_usd):
            g = {"active": True, "armed_at": now, "wins": 0,
                 "last_close_ts": now, "headroom_at_arm": _f(headroom)}
            state["gambit"] = g
            event = {"kind": "gambit_armed",
                     "headroom": _f(headroom), "band": band}
            changed = True
        return state, changed, event
    if latch_clear and str(band or "").upper() in ("LOCKED", "BREACHED"):
        state.pop("gambit", None)
        return state, True, {"kind": "gambit_latch_cleared",
                             "band": band,
                             "wins": int(g.get("wins") or 0),
                             "armed_at": g.get("armed_at")}
    # Active: consume fresh closes (consecutive wins; a real loss resets;
    # a scratch inside the band holds the streak).
    eps = _f(scratch_usd)
    eps = eps if eps is not None and eps > 0 else 0.0
    last = _f(g.get("last_close_ts")) or _f(g.get("armed_at")) or now
    newest = last
    for c in closes or []:
        ts, pnl = _f(c.get("ts")), _f(c.get("pnl"))
        if ts is None or pnl is None or ts <= last:
            continue
        newest = max(newest, ts)
        if eps <= 0:
            g["wins"] = int(g.get("wins") or 0) + 1 if pnl > 0 else 0
        elif pnl > eps:
            g["wins"] = int(g.get("wins") or 0) + 1
        elif pnl < -eps:
            g["wins"] = 0
        # else: scratch — streak holds unchanged
    if newest != last:
        g["last_close_ts"] = newest
        changed = True
    rw = _f(revive_wins)
    if rw and rw > 0 and int(g.get("wins") or 0) >= rw:
        event = {"kind": "gambit_revived",
                 "wins": int(g.get("wins") or 0),
                 "armed_at": g.get("armed_at")}
        state.pop("gambit", None)
        changed = True
        return state, changed, event
    state["gambit"] = g
    return state, changed, event


def gambit_tradfi_floor_verdict(coh: Any, floor: Any) -> dict | None:
    """Governor 2026-12-05: stocks fire gambits on their OWN coherence
    scale — the tradfi gambit floor (4.0) sits above the normal tradfi
    floor (3.7) and far below the crypto gambit floor (7.0); the classes
    are different instruments and one floor cannot serve both. Fail-open
    on dark coh; floor <= 0 disables."""
    f = _f(floor)
    if f is None or f <= 0:
        return None
    c = _f(coh)
    if c is None:
        return None
    if c < f:
        return {"rule": "gambit_coh_floor", "floor": f, "coh": c}
    return None


def gambit_active(state: dict) -> dict | None:
    g = (state or {}).get("gambit")
    return g if isinstance(g, dict) and g.get("active") else None


def gambit_risk_override(gambit_risk_usd: Any, headroom: Any,
                         hard_zero: Any = 0.0) -> float | None:
    """min(gambit_risk, 0.98 × (headroom − hard_zero)) — the Governor's
    $35 ruling generalized, capped at the EXECUTOR's own ceiling
    (risk_ceiling = headroom − hard_zero, executor.py place_bracket).
    The 0.8×headroom form dead-banded below ~$50 headroom
    (0.8×hr > hr−hz for all hr < 5×hz → every override rejected
    downstream as "risk > cap"; live 2026-12-05: zero gambit brackets
    on both armed seats). The 0.98 guards splice-vs-executor read
    staleness; a full −1R stop leaves exactly hard_zero → the LOCKED
    latch fires = the designed breach-or-revive endgame. None when
    headroom ≤ hard_zero."""
    r, hr, hz = _f(gambit_risk_usd), _f(headroom), _f(hard_zero)
    if r is None or r <= 0 or hr is None or hr <= 0:
        return None
    cap = 0.98 * max(0.0, hr - (hz if hz is not None and hz > 0 else 0.0))
    if cap <= 0:
        return None
    return min(r, cap)


# ── State register ─────────────────────────────────────────────────────

class SleeveArbiter:
    """Owns program/sleeve_arbiter.json (flip lock + gambit streak).
    Fail-open: missing/corrupt state reads as {} (no lock, no gambit)."""

    def __init__(self, state_path: Path):
        self.path = state_path

    def load(self) -> dict[str, Any]:
        raw = read_json(self.path)
        return raw if isinstance(raw, dict) else {}

    def save(self, state: dict[str, Any]) -> None:
        atomic_write_json(self.path, state)
