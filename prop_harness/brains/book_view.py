"""Cross-sleeve book view — conflict TELEMETRY only (prop harness).

Shared program/book_view.json plane (same pattern as loss_veto.json):
each sleeve atomically writes its open (asset, side) exposure under its
own sleeve key every reconcile tick; all sleeves read all keys. On
detecting another sleeve holding the OPPOSITE side of the same asset
(xyz: prefix normalized) the harness logs company_conflict_open once per
pair per 300s. This plane NEVER blocks an entry — it is the evidence
register for the Governor's formation correlation cap.

Kill switch PROP_BOOK_VIEW=0 → no writes, no reads (legacy bit-for-bit).
"""

from __future__ import annotations

import time
from typing import Any

STALE_S = 120.0          # a silent sleeve's rows stop conflicting after 2 min
THROTTLE_S = 300.0       # one company_conflict_open per pair per window

EVENT = "company_conflict_open"
SCHEMA = 2
TWIN_WINDOW_S = 120.0    # an admission intent row stops twin-blocking after this

# WHY: registry rows carry buy/sell, external views may carry long/short —
# both spellings are the same exposure for conflict reads.
_OPPOSITE = {"buy": "sell", "sell": "buy", "long": "short", "short": "long"}


def norm_asset(asset: str | None) -> str:
    """WHY: xyz:GOLD and GOLD are the same exposure for conflict reads."""
    a = (asset or "").strip()
    return a.split(":", 1)[1] if a.startswith("xyz:") else a


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def build_sleeve_entry(rows: list[dict] | None,
                       now: float | None = None,
                       equity: Any = None,
                       day_realized: Any = None,
                       firm: str | None = None) -> dict[str, Any]:
    """Open (asset, side) exposure from this sleeve's registry rows.

    2026-11-22 ($75 plan): sleeve-level equity / day_realized + per-row
    family ride the same publish so the formation guardrails (G1 1% cap,
    G2 cluster cap, G3 breaker) can read the company plane. Additive —
    old readers ignore the keys; peers running old code simply lack them
    (guardrail consumers treat absence as non-reporting, never as 0)."""
    ts = float(now if now is not None else time.time())
    exposure: list[dict[str, str]] = []
    for row in (rows or []):
        if not isinstance(row, dict) or row.get("status") != "open":
            continue
        asset = norm_asset(row.get("asset") or row.get("symbol"))
        side = str(row.get("side") or "").lower()
        if not asset or side not in _OPPOSITE:
            continue
        row_out: dict[str, Any] = {
            "asset": asset, "side": side,
            "risk_usd": _f(row.get("risk_usd")),
            "opened_ts": _f(row.get("opened_ts")),
            "mfe_peak_r": _f(row.get("mfe_peak_r")),
        }
        if row.get("family"):
            row_out["family"] = str(row.get("family"))
        exposure.append(row_out)
    out: dict[str, Any] = {"ts": ts, "exposure": exposure}
    if _f(equity) is not None:
        out["equity"] = _f(equity)
    if _f(day_realized) is not None:
        out["day_realized"] = _f(day_realized)
    _firm = str(firm or "").strip().lower()
    if _firm:
        out["firm"] = _firm
    return out


def filter_view_by_firm(view: dict[str, Any] | None,
                        firm: str | None,
                        enabled: bool = True) -> dict[str, Any]:
    """Filter shared book_view to sleeves tagged with matching firm.

    Empty firm or enabled=False returns view unchanged (legacy bit-for-bit).
    """
    if not isinstance(view, dict):
        return {}
    want = str(firm or "").strip().lower()
    if not enabled or not want:
        return view
    sleeves = view.get("sleeves")
    if not isinstance(sleeves, dict):
        return {"schema": view.get("schema", SCHEMA), "sleeves": {}}
    kept = {
        str(k): v for k, v in sleeves.items()
        if isinstance(v, dict)
        and str(v.get("firm") or "").strip().lower() == want
    }
    return {"schema": view.get("schema", SCHEMA), "sleeves": kept}


def merge_sleeve(view: dict[str, Any] | None,
                 sleeve: str,
                 entry: dict[str, Any]) -> dict[str, Any]:
    out = dict(view or {})
    sleeves = dict(out.get("sleeves") or {})
    sleeves[str(sleeve)] = entry
    out["sleeves"] = sleeves
    out["schema"] = SCHEMA
    return out


def conflicts(view: dict[str, Any] | None,
              own_sleeve: str,
              now: float | None = None) -> list[dict[str, Any]]:
    """Opposite-side pairs between own sleeve and every other live sleeve."""
    ts = float(now if now is not None else time.time())
    if not isinstance(view, dict):
        return []
    sleeves = view.get("sleeves")
    if not isinstance(sleeves, dict):
        return []
    own = sleeves.get(str(own_sleeve))
    if not isinstance(own, dict):
        return []
    own_exposure = own.get("exposure")
    if not isinstance(own_exposure, list) or not own_exposure:
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for other_sleeve, other in sleeves.items():
        if str(other_sleeve) == str(own_sleeve):
            continue
        if not isinstance(other, dict):
            continue
        other_ts = _f(other.get("ts"))
        if other_ts is None or (ts - other_ts) > STALE_S:
            continue  # a silent sleeve stops conflicting (fail-open)
        other_exposure = other.get("exposure")
        if not isinstance(other_exposure, list):
            continue
        for mine in own_exposure:
            if mine.get("intent"):
                continue  # admission intents are not exposure
            for theirs in other_exposure:
                if theirs.get("intent"):
                    continue
                if (mine.get("asset") == theirs.get("asset")
                        and mine.get("side") in _OPPOSITE
                        and theirs.get("side") in _OPPOSITE
                        and _OPPOSITE[mine["side"]] == theirs["side"]):
                    key = (str(other_sleeve), mine["asset"], mine["side"])
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append({
                        "asset": mine["asset"],
                        "own_sleeve": str(own_sleeve),
                        "own_side": mine["side"],
                        "other_sleeve": str(other_sleeve),
                        "other_side": theirs["side"],
                        "other_ts": other_ts,
                    })
    return out


def conflict_for_entry(view: dict[str, Any] | None,
                       own_sleeve: str,
                       asset: Any,
                       side: Any,
                       now: float | None = None) -> dict[str, Any] | None:
    """Phase-2 admission consult (CEO 2026-11-18 item 3b): the conflict
    row when a FRESH peer sleeve holds the opposite side of this asset,
    else None. Fail-OPEN on stale peers (>STALE_S), missing/malformed
    view — conflict cost is fee drag, not ruin; availability wins."""
    ts = float(now if now is not None else time.time())
    if not isinstance(view, dict):
        return None
    sleeves = view.get("sleeves")
    if not isinstance(sleeves, dict):
        return None
    want_asset = norm_asset(str(asset or ""))
    want_side = str(side or "").lower()
    if not want_asset or want_side not in _OPPOSITE:
        return None
    for other_sleeve, other in sleeves.items():
        if str(other_sleeve) == str(own_sleeve):
            continue
        if not isinstance(other, dict):
            continue
        other_ts = _f(other.get("ts"))
        if other_ts is None or (ts - other_ts) > STALE_S:
            continue
        exposure = other.get("exposure")
        if not isinstance(exposure, list):
            continue
        for row in exposure:
            if not isinstance(row, dict):
                continue
            if (norm_asset(str(row.get("asset") or "")) == want_asset
                    and str(row.get("side") or "").lower()
                    == _OPPOSITE[want_side]):
                return {
                    "asset": want_asset,
                    "own_sleeve": str(own_sleeve),
                    "own_side": want_side,
                    "other_sleeve": str(other_sleeve),
                    "other_side": _OPPOSITE[want_side],
                    "other_ts": other_ts,
                }
    return None


def same_side_for_entry(view: dict[str, Any] | None,
                        own_sleeve: str,
                        asset: Any,
                        side: Any,
                        now: float | None = None,
                        window_s: float = TWIN_WINDOW_S
                        ) -> dict[str, Any] | None:
    """Twin consult (D4/X1, 2026-11-19): the row when a FRESH peer sleeve
    already holds the SAME (asset, side) — as a live position (any age;
    sleeve freshness gates dead peers) or as an admission intent younger
    than window_s. One thesis → one risk across the company. Fail-OPEN on
    stale peers, missing/malformed view — availability wins."""
    ts = float(now if now is not None else time.time())
    if not isinstance(view, dict):
        return None
    sleeves = view.get("sleeves")
    if not isinstance(sleeves, dict):
        return None
    want_asset = norm_asset(str(asset or ""))
    want_side = str(side or "").lower()
    if not want_asset or want_side not in _OPPOSITE:
        return None
    for other_sleeve, other in sleeves.items():
        if str(other_sleeve) == str(own_sleeve):
            continue
        if not isinstance(other, dict):
            continue
        other_ts = _f(other.get("ts"))
        if other_ts is None or (ts - other_ts) > STALE_S:
            continue
        exposure = other.get("exposure")
        if not isinstance(exposure, list):
            continue
        for row in exposure:
            if not isinstance(row, dict):
                continue
            if (norm_asset(str(row.get("asset") or "")) != want_asset
                    or str(row.get("side") or "").lower() != want_side):
                continue
            if row.get("intent"):
                row_ts = _f(row.get("ts"))
                if row_ts is None or (ts - row_ts) > float(window_s):
                    continue  # expired intent does not block
                via = "intent"
            else:
                via = "position"
            return {
                "asset": want_asset,
                "own_sleeve": str(own_sleeve),
                "own_side": want_side,
                "other_sleeve": str(other_sleeve),
                "other_side": want_side,
                "other_ts": other_ts,
                "via": via,
            }
    return None


def company_overlap(view: dict[str, Any] | None,
                    own_sleeve: str,
                    now: float | None = None) -> dict[str, list]:
    """HB state-vector read: own open exposure vs every FRESH peer —
    twin (same asset+side) and opposite pairs. Fail-open: empty lists."""
    out: dict[str, list] = {"twin": [], "opposite": []}
    ts = float(now if now is not None else time.time())
    if not isinstance(view, dict):
        return out
    sleeves = view.get("sleeves")
    if not isinstance(sleeves, dict):
        return out
    own = sleeves.get(str(own_sleeve))
    if not isinstance(own, dict):
        return out
    own_exposure = [r for r in (own.get("exposure") or [])
                    if isinstance(r, dict) and not r.get("intent")]
    if not own_exposure:
        return out
    for other_sleeve, other in sleeves.items():
        if str(other_sleeve) == str(own_sleeve) or not isinstance(other, dict):
            continue
        other_ts = _f(other.get("ts"))
        if other_ts is None or (ts - other_ts) > STALE_S:
            continue
        for mine in own_exposure:
            for theirs in (other.get("exposure") or []):
                if not isinstance(theirs, dict) or theirs.get("intent"):
                    continue
                if (mine.get("asset") != theirs.get("asset")
                        or mine.get("side") not in _OPPOSITE
                        or theirs.get("side") not in _OPPOSITE):
                    continue
                row = {"asset": mine["asset"], "own_side": mine["side"],
                       "other_sleeve": str(other_sleeve),
                       "other_side": theirs["side"]}
                if theirs["side"] == mine["side"]:
                    out["twin"].append(row)
                elif _OPPOSITE[mine["side"]] == theirs["side"]:
                    out["opposite"].append(row)
    return out


def stamp_intent(view: dict[str, Any] | None,
                 own_sleeve: str,
                 asset: Any,
                 side: Any,
                 now: float | None = None,
                 firm: str | None = None) -> dict[str, Any]:
    """Admission intent into own sleeve (caller holds the book_view flock):
    closes the sub-publish-cadence twin race — a peer consulting 1s later
    sees this row even though the registry publish lands ~60s out. The
    next build_sleeve_entry publish rebuilds own exposure from the
    registry, so intents are self-cleaning."""
    ts = float(now if now is not None else time.time())
    out = dict(view) if isinstance(view, dict) else {}
    sleeves = dict(out.get("sleeves") or {})
    own = sleeves.get(str(own_sleeve))
    own = dict(own) if isinstance(own, dict) else {}
    exposure = [r for r in (own.get("exposure") or []) if isinstance(r, dict)]
    row = {"asset": norm_asset(str(asset or "")), "side": str(side or "").lower(),
           "intent": True, "ts": ts}
    exposure = [r for r in exposure
                if not (r.get("intent")
                        and norm_asset(str(r.get("asset") or "")) == row["asset"]
                        and str(r.get("side") or "").lower() == row["side"])]
    exposure.append(row)
    own["exposure"] = exposure
    if _f(own.get("ts")) is None:
        own["ts"] = ts
    _firm = str(firm or "").strip().lower()
    if _firm:
        own["firm"] = _firm
    sleeves[str(own_sleeve)] = own
    out["sleeves"] = sleeves
    out["schema"] = SCHEMA
    return out


def throttle_allows(last_logged: dict[str, float] | None,
                    key: str,
                    now: float | None = None) -> bool:
    """One log per key per THROTTLE_S window."""
    ts = float(now if now is not None else time.time())
    if not isinstance(last_logged, dict):
        return True
    last = _f(last_logged.get(key))
    if last is None:
        return True
    return (ts - last) >= THROTTLE_S


def note_throttle(last_logged: dict[str, float],
                  key: str,
                  now: float | None = None) -> dict[str, float]:
    last_logged[str(key)] = float(now if now is not None else time.time())
    return last_logged
