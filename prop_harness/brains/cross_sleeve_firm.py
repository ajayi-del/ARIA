"""GIDEON cross-sleeve firm policies (CEO-3 P3/P5/P6, 2026-12-06).

Deny-only firm floor over the shared book_view plane (the same
PROP_BOOK_VIEW_PATH artifact the conflict plane uses, firm-filtered by
the caller). Three policies, all tighten-at-the-wall, all fail-OPEN on a
dark/malformed plane:

  CEO-P3  flip-lock broadcast — a peer seat's sleeve_arbiter R1 lock
          (side banked ≥+$50/4h) publishes {"flip_lock": {deny_side,
          until}} in its book_view row; every OTHER seat's admission
          floor on the deny side rises by flip_penalty until the lock
          expires. Own seat already denies absolutely via R1.
  CEO-P5  concentration guard — a WOUNDED seat (gambit-armed or
          headroom ≤ wounded_headroom_usd) holding (asset, side) while
          the firm runs ≥ min_firm_count live positions on the same
          (asset, side) → DENY new same-side entries firm-wide until the
          pile thins or the wounded seat exits/revives.
  CEO-P6  sibling loss quarantine — a HEALTHY seat's qualifying loss
          (R ≤ −min_r, hold ≥ min_hold_s) broadcasts {"loss_events":
          [...]} in its row; every other seat's floor on that exact
          (asset, side) rises by loss_penalty for quar_s. One seat's
          defeat is information, not noise.

Penalties stack additively, bounded at penalty_cap (default +1.0 coh).
Publishing is additive on the sleeve row — old peers simply lack the
keys and read as not-reporting (never as zero). Kill switches:
PROP_FLIP_BROADCAST=0, PROP_CONCENTRATION_GUARD=0, PROP_SIBLING_LOSS_QUAR=0.
"""

from __future__ import annotations

from typing import Any

from .book_view import norm_asset

STALE_S = 120.0          # book_view peer freshness
_OPPOSITE = {"buy": "sell", "sell": "buy", "long": "short", "short": "long"}


def _f(x: Any) -> float | None:
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _fresh_sleeves(view: Any, now: float, stale_s: float
                   ) -> list[tuple[str, dict]]:
    """(sleeve_id, row) pairs with ts within stale_s. Fail-open: a silent
    sleeve simply stops contributing (same doctrine as book_view)."""
    if not isinstance(view, dict):
        return []
    sleeves = view.get("sleeves")
    if not isinstance(sleeves, dict):
        return []
    out: list[tuple[str, dict]] = []
    for sid, row in sleeves.items():
        if not isinstance(row, dict):
            continue
        ts = _f(row.get("ts"))
        if ts is None or (now - ts) > stale_s:
            continue
        out.append((str(sid), row))
    return out


def _live_exposure(row: dict) -> list[dict]:
    exp = row.get("exposure")
    if not isinstance(exp, list):
        return []
    return [r for r in exp
            if isinstance(r, dict) and not r.get("intent")]


# ── Publish side ───────────────────────────────────────────────────────

def qualifies_loss_broadcast(*, pnl: Any, risk_usd: Any, hold_s: Any,
                             min_r: Any = 0.75, min_hold_s: Any = 900.0
                             ) -> bool:
    """CEO-P6 trigger: realized ≤ −min_r × risk AND held ≥ min_hold_s
    (filters immediate flush reactions). Dark inputs never qualify."""
    p, risk, h = _f(pnl), _f(risk_usd), _f(hold_s)
    mr, mh = _f(min_r), _f(min_hold_s)
    if p is None or risk is None or risk <= 0 or h is None:
        return False
    if mr is None or mr <= 0 or mh is None or mh < 0:
        return False
    return p <= -mr * risk and h >= mh


def prune_loss_events(events: Any, now: float) -> list[dict]:
    """Drop expired broadcasts; keep the latest (max until) per
    (asset, side) so one seat contributes at most one penalty per
    symbol+side."""
    out: dict[tuple[str, str], dict] = {}
    for e in (events or []):
        if not isinstance(e, dict):
            continue
        a = norm_asset(str(e.get("asset") or ""))
        s = str(e.get("side") or "").lower()
        u = _f(e.get("until"))
        if not a or s not in _OPPOSITE or u is None or u <= now:
            continue
        key = (a, s)
        cur = out.get(key)
        if cur is None or u > _f(cur.get("until")):
            row = {"asset": a, "side": s, "until": u}
            r = _f(e.get("r"))
            if r is not None:
                row["r"] = r
            out[key] = row
    return sorted(out.values(), key=lambda r: (r["asset"], r["side"]))


def publish_fields(*, headroom: Any = None, gambit_active: Any = None,
                   flip_lock: Any = None, loss_events: Any = None,
                   now: float | None = None) -> dict[str, Any]:
    """Additive sleeve-row fields for the firm policies. Only present
    when meaningful — peers on old code lack them and read as
    not-reporting (fail-open), never as zero."""
    out: dict[str, Any] = {}
    hr = _f(headroom)
    if hr is not None:
        out["headroom"] = hr
    if gambit_active is not None:
        out["gambit_active"] = bool(gambit_active)
    if isinstance(flip_lock, dict):
        ds = str(flip_lock.get("deny_side") or "").lower()
        until = _f(flip_lock.get("until"))
        if ds and until is not None:
            out["flip_lock"] = {"deny_side": ds, "until": until}
    if now is not None:
        evs = prune_loss_events(loss_events, now)
        if evs:
            out["loss_events"] = evs
    return out


# ── CEO-P5: concentration guard ────────────────────────────────────────

def concentration_deny(view: Any, own_sleeve: str, asset: Any, side: Any,
                       now: float, *, wounded_headroom_usd: Any = 40.0,
                       min_firm_count: Any = 3, stale_s: float = STALE_S
                       ) -> dict[str, Any] | None:
    """A wounded seat holding (asset, side) + firm-wide ≥ min_firm_count
    live same-(asset, side) positions → deny NEW same-side entries.
    Own sleeve counts toward the firm total (the pile is the pile)."""
    want_asset = norm_asset(str(asset or ""))
    want_side = str(side or "").lower()
    whr = _f(wounded_headroom_usd)
    mfc = _f(min_firm_count)
    if not want_asset or want_side not in _OPPOSITE:
        return None
    if whr is None or mfc is None or mfc <= 0:
        return None
    wounded: str | None = None
    firm_count = 0
    for sid, row in _fresh_sleeves(view, now, stale_s):
        rows = [r for r in _live_exposure(row)
                if norm_asset(str(r.get("asset") or "")) == want_asset
                and str(r.get("side") or "").lower() == want_side]
        if not rows:
            continue
        firm_count += len(rows)
        if wounded is None:
            hr = _f(row.get("headroom"))
            is_wounded = bool(row.get("gambit_active")) or (
                hr is not None and hr <= whr)
            if is_wounded:
                wounded = sid
    if wounded is not None and firm_count >= mfc:
        return {"rule": "concentration_guard", "wounded_id": wounded,
                "asset": want_asset, "side": want_side,
                "firm_count": firm_count}
    return None


# ── CEO-P3 + CEO-P6: floor penalties ───────────────────────────────────

def firm_floor_penalty(view: Any, own_sleeve: str, asset: Any, side: Any,
                       now: float, *, flip_penalty: Any = 0.5,
                       loss_penalty: Any = 0.5, penalty_cap: Any = 1.0,
                       flip_enabled: bool = True, loss_enabled: bool = True,
                       stale_s: float = STALE_S
                       ) -> tuple[float, dict[str, Any]]:
    """(penalty, details): peer flip locks tax the deny side, peer loss
    broadcasts tax the exact (asset, side). Peers only — own flip lock
    denies absolutely via R1 and own losses cool off locally (M4').
    Stacked, capped at penalty_cap."""
    fp, lp, cap = _f(flip_penalty), _f(loss_penalty), _f(penalty_cap)
    if cap is None or cap <= 0:
        return 0.0, {}
    want_asset = norm_asset(str(asset or ""))
    want_side = str(side or "").lower()
    pen = 0.0
    detail: dict[str, Any] = {}
    for sid, row in _fresh_sleeves(view, now, stale_s):
        if sid == str(own_sleeve):
            continue
        if flip_enabled and fp is not None and fp > 0:
            fl = row.get("flip_lock")
            if isinstance(fl, dict):
                until = _f(fl.get("until"))
                ds = str(fl.get("deny_side") or "").lower()
                if until is not None and until > now and ds == want_side:
                    pen += fp
                    detail.setdefault("flip", []).append(
                        {"seat": sid, "until": until})
        if loss_enabled and lp is not None and lp > 0 and want_asset \
                and want_side in _OPPOSITE:
            for e in (row.get("loss_events") or []):
                if not isinstance(e, dict):
                    continue
                until = _f(e.get("until"))
                if until is None or until <= now:
                    continue
                if (norm_asset(str(e.get("asset") or "")) == want_asset
                        and str(e.get("side") or "").lower() == want_side):
                    pen += lp
                    detail.setdefault("loss", []).append(
                        {"seat": sid, "until": until,
                         "r": _f(e.get("r"))})
                    break  # one penalty per seat per (asset, side)
    if pen > cap:
        pen = cap
        detail["capped"] = True
    return pen, detail
