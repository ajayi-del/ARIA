"""Post-loss same-(asset, side) cooloff (prop harness only).

After ANY losing close (realized pnl < 0), refuse same-side re-entries on
the SAME asset for a short TTL. The 2026-11-17 quant finding: the lethal
loop is not symbol churn across families — it is the machine re-entering
the exact (asset, side) that just lost, paying full taker fees on the
revenge re-entry minutes later.

Keyed on (normalized asset, side) — xyz: prefix stripped so GOLD and
xyz:GOLD share one latch. Complements the post-win cooloff (which keys
on asset CLASS): this latch is the loss-side mirror at asset granularity.

Design: sliding latch (each losing close re-arms), lazy expiry,
persistent via the harness state root. Kill switch
PROP_POST_LOSS_COOLOFF=0 → legacy bit-for-bit. No Kant / Nietzsche /
Chancellor / tiers 1–6.
"""

from __future__ import annotations

from typing import Any

COOLOFF_BLOCK = "post_loss_cooloff_block"

DEFAULT_TTL_S = 1800.0


def norm_asset(asset: str | None) -> str:
    """WHY: the venue prefix (xyz:) must not fork the latch keyspace."""
    a = (asset or "").strip()
    return a.split(":", 1)[1] if a.startswith("xyz:") else a


def latch_key(asset: str | None, side: str | None) -> str:
    return "%s:%s" % (norm_asset(asset), (side or "").lower())


def _f(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def loss_qualifies(realized_pnl: Any) -> bool:
    """Arm on ANY losing close."""
    pnl = _f(realized_pnl)
    return pnl is not None and pnl < 0


def arm_latch(
        latches: dict[str, dict],
        *,
        asset: str,
        side: str | None,
        realized_pnl: float,
        now: float,
        ttl_s: float = DEFAULT_TTL_S,
        semantic_id: str | None = None,
) -> dict[str, dict]:
    """Sliding re-arm: a fresh losing close extends the latch."""
    try:
        ttl = float(ttl_s or 0.0)
    except (TypeError, ValueError):
        ttl = DEFAULT_TTL_S
    key = latch_key(asset, side)
    prior = latches.get(key) or {}
    latches[key] = {
        "armed": True,
        "asset": norm_asset(asset),
        "side": (side or "").lower(),
        "loss_usd": float(realized_pnl),
        "armed_at": float(now),
        "expires_at": float(now) + max(0.0, ttl),
        "ttl_s": max(0.0, ttl),
        "losses": int(prior.get("losses") or 0) + 1,
        "blocks": int(prior.get("blocks") or 0),
        "semantic_id": semantic_id,
    }
    return latches


def prune_expired(latches: dict[str, dict],
                  now: float) -> dict[str, dict]:
    return {k: v for k, v in latches.items() if latch_active(v, now)}


def latch_active(latch: dict | None, now: float) -> bool:
    if not isinstance(latch, dict) or not latch.get("armed"):
        return False
    exp = _f(latch.get("expires_at"))
    if exp is None:
        return False
    return float(now) < exp


def cooloff_verdict(
        enabled: bool,
        latches: dict[str, dict] | None,
        asset: str,
        side: str | None,
        now: float,
        *,
        asset_ttl_s: float = 0.0,
) -> tuple[str | None, dict[str, Any]]:
    """Block same-(asset, side) entries while the latch is hot, and (when
    ``asset_ttl_s > 0``) block opposite-side entries on the same normalized
    asset within ``asset_ttl_s`` of the loss (W4: stops NBIS buy<->sell flip
    thrash without adding duplicate latch keys).

    Returns (reason_or_None, detail). Kill off / no latch / latch
    expired → allow. Fail-closed ONLY on the enabled+latch-hot path.
    """
    detail: dict[str, Any] = {}
    if not enabled:
        return None, detail
    if not isinstance(latches, dict) or not latches:
        return None, detail
    key = latch_key(asset, side)
    latch = latches.get(key)
    if latch_active(latch, now):
        assert latch is not None
        detail = _block_detail(latch, asset, side, now,
                               scope="same_side", matched_key=key)
        return COOLOFF_BLOCK, detail
    try:
        a_ttl = float(asset_ttl_s or 0.0)
    except (TypeError, ValueError):
        a_ttl = 0.0
    if a_ttl > 0.0:
        want_asset = norm_asset(asset)
        want_side = (side or "").lower()
        best_exp = 0.0
        best_key: str | None = None
        best_latch: dict | None = None
        for k, v in latches.items():
            if not isinstance(v, dict) or not v.get("armed"):
                continue
            if norm_asset(v.get("asset")) != want_asset:
                continue
            if str(v.get("side") or "").lower() == want_side:
                continue
            armed_at = _f(v.get("armed_at"))
            exp = _f(v.get("expires_at"))
            if armed_at is not None and armed_at > 0:
                cross_exp = armed_at + a_ttl
                if exp is not None and exp > 0:
                    cross_exp = min(cross_exp, exp)
            elif exp is not None and exp > 0:
                cross_exp = exp
            else:
                continue
            if float(now) < cross_exp and cross_exp > best_exp:
                best_exp = cross_exp
                best_key = k
                best_latch = v
        if best_latch is not None and best_key is not None:
            detail = _block_detail(
                best_latch, asset, side, now,
                scope="asset_cross_side",
                matched_key=best_key,
                override_exp=best_exp,
            )
            return COOLOFF_BLOCK, detail
    return None, detail


def note_cooloff_block(latches: dict[str, dict],
                       asset: str,
                       side: str | None,
                       *,
                       key: str | None = None) -> dict[str, dict]:
    target_key = key if key is not None else latch_key(asset, side)
    latch = latches.get(target_key)
    if isinstance(latch, dict):
        latch["blocks"] = int(latch.get("blocks") or 0) + 1
    return latches


def _block_detail(latch: dict, asset: str,
                  side: str | None, now: float,
                  *,
                  scope: str = "same_side",
                  matched_key: str | None = None,
                  override_exp: float | None = None) -> dict[str, Any]:
    exp = float(override_exp) if override_exp is not None else (_f(latch.get("expires_at")) or 0.0)
    return {
        "reason": COOLOFF_BLOCK,
        "scope": scope,
        "latch_key": matched_key or latch_key(latch.get("asset"), latch.get("side")),
        "asset": asset,
        "side": (side or "").lower(),
        "latch_asset": latch.get("asset"),
        "latch_side": latch.get("side"),
        "loss_usd": latch.get("loss_usd"),
        "losses": latch.get("losses"),
        "ttl_remaining_s": max(0.0, exp - float(now)),
        "expires_at": exp,
        "semantic_id": latch.get("semantic_id"),
    }
