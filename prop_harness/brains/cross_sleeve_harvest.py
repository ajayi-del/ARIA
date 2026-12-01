"""Cross-sleeve cascade harvest fascia (founding §12.2) — LIVE.

BTC/ETH cascade ≥ floor ⇒ crypto_stress. Risk-off thesis: prefer metal
buy / equity sell (gold inverse, equity lag). Long-squeeze (cascade
dir > 0) inverts prefer_sides. Admission REFUSES anti-thesis on a real
candidate; aligned thesis is allowed. Crypto never refused here (HL
cascade already owns that veto).

Kill: enabled=False → None. No cascade stress → None (fail-OPEN).
No would_* — Governor 2026-12-01: no shadow.

Splice (parent, after family_opposite / family_cap, before place):
  from prop_harness.brains import cross_sleeve_harvest as csh
  scores = self._hl_cascade_scores()
  bias = csh.harvest_bias(scores, floor=cfg.harvest_fascia_floor)
  # BOOST/ROUTE: if bias["crypto_stress"] and candidate side ==
  #   bias["prefer_sides"].get(bucket) → size/route preference (parent).
  reason = csh.harvest_admission_verdict(
      enabled, asset, side, family_of(asset), scores, floor)
  # 4-arg form also legal: verdict(enabled, asset, side, scores)
  if reason:
      return reject(reason)  # LIVE refuse
"""

from __future__ import annotations

from typing import Any

from prop_harness.brains.book_view import norm_asset
from prop_harness.families import family_of

DEFAULT_FLOOR = 0.75

HARVEST_RISK_OFF_EQUITY_LONG = "harvest_risk_off_equity_long"
HARVEST_RISK_OFF_METAL_SHORT = "harvest_risk_off_metal_short"
HARVEST_RISK_ON_EQUITY_SHORT = "harvest_risk_on_equity_short"
HARVEST_RISK_ON_METAL_LONG = "harvest_risk_on_metal_long"

RISK_OFF_SIDES: dict[str, str] = {"metal": "buy", "equity": "sell"}
RISK_ON_SIDES: dict[str, str] = {"metal": "sell", "equity": "buy"}

_MAJORS = frozenset({"BTC", "ETH"})
_INDEX_BARE = frozenset({
    "XYZ100", "SP500", "MAGS", "JP225", "KR200", "NIFTY", "IBOV", "KORU",
    "EWJ", "EWT", "EWY", "EWZ",
})
_METAL_BARE = frozenset({
    "GOLD", "SILVER", "PAXG", "PLATINUM", "PALLADIUM", "ALUMINIUM", "COPPER",
})
_EQUITY_BARE = frozenset({
    "NVDA", "MSFT", "GOOGL", "GOOG", "AAPL", "AMZN", "META", "AMD", "TSLA",
    "TSM", "AVGO", "INTC", "QCOM", "MU", "ORCL", "NFLX", "IBM", "PLTR",
    "SMCI", "ARM", "AMAT", "LRCX", "ASML", "NOW", "SNOW", "CRWD", "COIN",
    "HOOD", "MSTR", "NBIS",
})
_BUY = frozenset({"buy", "long"})
_SELL = frozenset({"sell", "short"})


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def _norm_side(side: Any) -> str | None:
    s = str(side or "").strip().lower()
    if s in _BUY:
        return "buy"
    if s in _SELL:
        return "sell"
    return None


def _bare(asset: Any) -> str:
    a = norm_asset(str(asset or "").strip())
    up = a.upper()
    for suf in ("-USDT", "-USD", "USDT", "USD"):
        if up.endswith(suf) and up != suf:
            a = a[: -len(suf)]
            break
    return a


def _score_of(row: Any) -> float | None:
    if isinstance(row, dict):
        return _f(row.get("score"))
    return _f(row)


def _floor_of(floor: Any) -> float:
    v = _f(floor)
    return DEFAULT_FLOOR if v is None else v


def harvest_bucket(
        asset: Any,
        asset_class_or_family: Any = None,
) -> str | None:
    """'metal' | 'equity' | None (crypto / other — never refused)."""
    a = str(asset or "").strip()
    bare = _bare(a).upper()
    fam = family_of(a) if a else ""
    if str(fam).startswith("solo:") and bare:
        for cand in (f"xyz:{bare}", bare, f"xyz:{_bare(a)}"):
            fam2 = family_of(cand)
            if not str(fam2).startswith("solo:"):
                fam = fam2
                break
    passed = str(asset_class_or_family or "").strip().lower()
    if fam == "metal":
        return "metal"
    if fam and (str(fam).startswith("equity_") or fam == "index"):
        return "equity"
    if passed == "metal" or passed.startswith("metal"):
        return "metal"
    if passed.startswith("equity") or passed in ("tech", "equity", "index"):
        return "equity"
    if bare in _METAL_BARE:
        return "metal"
    if bare in _EQUITY_BARE or bare in _INDEX_BARE:
        return "equity"
    return None


def _major_hits(cascade_scores: Any) -> list[tuple[str, dict, float]]:
    """Valid BTC/ETH rows with a numeric score (garbage skipped)."""
    if not isinstance(cascade_scores, dict):
        return []
    hits: list[tuple[str, dict, float]] = []
    for key, row in cascade_scores.items():
        if not isinstance(key, str):
            continue
        name = _bare(key).upper()
        if name not in _MAJORS:
            continue
        score = _score_of(row)
        if score is None:
            continue
        payload = row if isinstance(row, dict) else {}
        hits.append((name, payload, score))
    return hits


def harvest_bias(
        cascade_scores: dict | None,
        floor: float = DEFAULT_FLOOR,
) -> dict[str, Any]:
    """Stress + prefer_sides from the HL cascade plane.

    High BTC/ETH score ⇒ risk_off (metal buy, equity sell). Cascade
    dir > 0 on the hottest major = long-squeeze → invert prefer_sides.
    Garbage / missing / sub-floor → crypto_stress False (fail-OPEN).
    """
    out: dict[str, Any] = {
        "crypto_stress": False,
        "prefer_sides": {},
        "trigger": None,
        "max_score": None,
        "major": None,
        "score": None,
        "dir": None,
        "squeeze": False,
        "floor": _floor_of(floor),
    }
    try:
        thresh = _floor_of(floor)
        out["floor"] = thresh
        hot = [(n, row, s) for n, row, s in _major_hits(cascade_scores)
               if s + 1e-12 >= thresh]
        if not hot:
            return out
        hot.sort(key=lambda t: (-t[2], 0 if t[0] == "BTC" else 1))
        name, row, score = hot[0]
        direction = _f(row.get("dir")) if isinstance(row, dict) else None
        squeeze = direction is not None and direction > 0
        out.update({
            "crypto_stress": True,
            "prefer_sides": dict(RISK_ON_SIDES if squeeze else RISK_OFF_SIDES),
            "trigger": name,
            "max_score": score,
            "major": name,
            "score": score,
            "dir": direction,
            "squeeze": squeeze,
        })
        return out
    except (TypeError, ValueError, AttributeError, KeyError):
        return {
            "crypto_stress": False,
            "prefer_sides": {},
            "trigger": None,
            "max_score": None,
            "major": None,
            "score": None,
            "dir": None,
            "squeeze": False,
            "floor": DEFAULT_FLOOR,
        }


def _anti_thesis_reason(bucket: str, side: str, prefer: dict[str, str]
                        ) -> str | None:
    want = prefer.get(bucket)
    if want is None or side == want:
        return None
    if bucket == "equity" and side == "buy":
        return HARVEST_RISK_OFF_EQUITY_LONG
    if bucket == "metal" and side == "sell":
        return HARVEST_RISK_OFF_METAL_SHORT
    if bucket == "equity" and side == "sell":
        return HARVEST_RISK_ON_EQUITY_SHORT
    if bucket == "metal" and side == "buy":
        return HARVEST_RISK_ON_METAL_LONG
    return None


def _unpack_admission_args(
        asset_class_or_family: Any,
        cascade_scores: Any,
        floor: Any,
) -> tuple[Any, dict | None, float]:
    """Accept spec 5/6-arg and short 4-arg (enabled, asset, side, scores)."""
    family = asset_class_or_family
    scores = cascade_scores
    fl = floor
    if scores is None and isinstance(family, dict):
        scores = family
        family = None
    elif isinstance(family, dict) and isinstance(scores, (int, float)):
        fl = scores
        scores = family
        family = None
    return family, (scores if isinstance(scores, dict) else None), _floor_of(fl)


def harvest_admission_verdict(
        enabled: bool,
        asset: Any,
        side: Any,
        asset_class_or_family: Any = None,
        cascade_scores: dict | None = None,
        floor: float = DEFAULT_FLOOR,
) -> str | None:
    """LIVE refuse anti-thesis under BTC/ETH cascade stress, else None.

    enabled False → None (kill). No stress → None (fail-OPEN).
    Crypto / unclassified → None. Aligned harvest thesis → None.

    4th positional may be family (str) or cascade_scores (dict) so the
    short splice `verdict(enabled, asset, side, scores)` is legal.
    """
    if not enabled:
        return None
    try:
        family, scores, thresh = _unpack_admission_args(
            asset_class_or_family, cascade_scores, floor)
        bias = harvest_bias(scores, floor=thresh)
        if not bias.get("crypto_stress"):
            return None
        bucket = harvest_bucket(asset, family)
        if bucket is None:
            return None  # crypto and other families: cascade owns the veto
        cand = _norm_side(side)
        if cand is None:
            return None
        prefer = bias.get("prefer_sides") or RISK_OFF_SIDES
        if not isinstance(prefer, dict):
            return None
        return _anti_thesis_reason(bucket, cand, prefer)
    except (TypeError, ValueError, AttributeError, KeyError):
        return None
