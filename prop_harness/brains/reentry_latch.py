"""Re-entry close-epoch latch (prop harness only).

After a LOSS close (stop-class / external), the registry row carries
closed_ts; re-entering the same (symbol, side) within the TTL is
refused. This is the machine forgetting how recently the venue proved
the entry wrong — the turbo-class wound where a stopped bracket is
re-fired seconds later against the same level.

S1 2026-12-01: wins (realized_pnl_final > 0) NEVER latch — TP
continuation / re-entry after a clean bank must stay legal. Only
losses (pnl <= 0) or opaque closes (pnl missing) arm the TTL.
post_loss_cooloff still owns the loss cooloff surface; this latch is
the close-epoch twin for same (asset, side).

Pure verdict over registry rows (zero I/O — the harness passes the row
list in). Rows without closed_ts are legacy-valid and never latch.
Kill switch PROP_REENTRY_LATCH=0 → legacy re-entry flow bit-for-bit.
"""

from __future__ import annotations

from typing import Any

REENTRY_BLOCK = "reentry_latch_block"

DEFAULT_TTL_S = 1800.0


def norm_asset(asset: str | None) -> str:
    """WHY: xyz: prefix must not fork the (symbol, side) latch keyspace."""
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


def _is_loss_close(row: dict) -> bool:
    """True when the close is a loss or PnL-opaque (fail-closed).

    Wins (pnl > 0) return False — re-entry after a TP bank is legal.
    """
    pnl = _f(row.get("realized_pnl_final"))
    if pnl is None:
        # Opaque closed_external without stamp — treat as loss so a
        # stop without PnL stamp cannot re-fire into the same wound.
        return True
    return pnl <= 0.0


def reentry_verdict(
        enabled: bool,
        rows: list[dict] | None,
        symbol: str,
        side: str | None,
        now: float,
        *,
        ttl_s: float = DEFAULT_TTL_S,
) -> tuple[str | None, dict[str, Any]]:
    """Refuse same (symbol, side) re-entry after a LOSS inside the TTL.

    Returns (reason_or_None, detail). Kill off / no matching loss close /
    win close / latch expired / legacy rows (no closed_ts) → allow.
    """
    detail: dict[str, Any] = {}
    if not enabled:
        return None, detail
    if not isinstance(rows, list) or not rows:
        return None, detail
    try:
        ttl = float(ttl_s or 0.0)
    except (TypeError, ValueError):
        ttl = DEFAULT_TTL_S
    if ttl <= 0:
        return None, detail
    want_sym = norm_asset(symbol)
    want_side = (side or "").lower()
    best_ts: float | None = None
    best_pnl: float | None = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        # Registry stop-class/external closes stamp closed_ts; the live
        # status vocab is "closed_external" (legacy "closed" accepted).
        if row.get("status") not in ("closed", "closed_external"):
            continue
        if norm_asset(row.get("asset") or row.get("symbol")) != want_sym:
            continue
        if str(row.get("side") or "").lower() != want_side:
            continue
        closed_ts = _f(row.get("closed_ts"))
        if closed_ts is None:
            continue  # legacy row — never latches
        if not _is_loss_close(row):
            continue  # TP win — do not arm reentry latch
        if best_ts is None or closed_ts > best_ts:
            best_ts = closed_ts
            best_pnl = _f(row.get("realized_pnl_final"))
    if best_ts is None:
        return None, detail
    age = float(now) - best_ts
    if age >= ttl or age < 0:
        return None, detail
    detail = {
        "reason": REENTRY_BLOCK,
        "asset": symbol,
        "side": want_side,
        "last_close_ts": best_ts,
        "age_s": age,
        "ttl_remaining_s": ttl - age,
        "realized_pnl_final": best_pnl,
    }
    return REENTRY_BLOCK, detail
