"""Harness-local belief artifacts (consciousness E3 + ATS-379).

Seat fills → stamped registry closes → ``arbiter_edge.json`` (+
``trend_phase_stats.json``) → admission veto. **Never** reads
``events.jsonl``.

Belief row contract (self-improvement map):
  shrunk_net_r · n_eff · posterior · n · n_r · last_close_ts

Hierarchy: H0 ``loss_veto`` (family|side) parent → H1 seat phase → H2 cortex.
Child may refuse alone when n_eff + posterior + materiality bind.

Governor 2026-12-01: ALL LIVE; fail-OPEN when artifact dark/stale.
Stock cortex often dark — seat grain is harness SoT.
Kill: PROP_ARBITER_EDGE=0 / PROP_ARBITER_EDGE_ACTUATE=0.
"""

from __future__ import annotations

import math
import time
from typing import Any

from prop_harness.brains.loss_stats import (
    K_SHRINKAGE,
    DEFAULT_MIN_N,
    DEFAULT_WINDOW_S,
    DEFAULT_MAX_AGE_S,
    _f,
    artifact_fresh,
    veto_for as loss_veto_for,
)

ARBITER_EDGE_BLOCK = "arbiter_edge_block"
TREND_PHASE_STATS_BLOCK = "trend_phase_stats_block"
SCHEMA = 2  # n_eff + posterior
PHASE_DARK = "QUIET"
DEFAULT_POSTERIOR_MIN = 0.60
DEFAULT_MIN_SHRUNK_R = 0.01
DEFAULT_MIN_ABS_PNL = 10.0


def _norm_side(side: Any) -> str:
    s = str(side or "").strip().lower()
    if s in ("buy", "long"):
        return "buy"
    if s in ("sell", "short"):
        return "sell"
    return s


def _phi(x: float) -> float:
    """Standard normal CDF."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def grain_key_seat(family: Any, side: Any, trend_phase: Any) -> str | None:
    """H1 primary stock/crypto seat grain — works with dark cortex."""
    fam = str(family or "").strip()
    sd = _norm_side(side)
    if not fam or sd not in ("buy", "sell"):
        return None
    phase = str(trend_phase or PHASE_DARK).strip() or PHASE_DARK
    return f"{fam}|{sd}|{phase}"


def grain_key_cortex(tier: Any, regime: Any, side: Any) -> str | None:
    """H2 optional cortex grain — None when ARIA stamps dark."""
    t = str(tier or "").strip()
    r = str(regime or "").strip()
    sd = _norm_side(side)
    if not t or not r or sd not in ("buy", "sell"):
        return None
    return f"tier:{t}|{r}|{sd}"


def _is_quiet_phase(trend_phase: Any) -> bool:
    """True when phase is missing/blank or equals the QUIET dark default."""
    phase = str(trend_phase or "").strip().upper()
    return not phase or phase == PHASE_DARK


def grain_key_phase(side: Any, trend_phase: Any) -> str | None:
    """H4 trend_phase_stats grain: phase|side."""
    sd = _norm_side(side)
    phase = str(trend_phase or PHASE_DARK).strip() or PHASE_DARK
    if sd not in ("buy", "sell"):
        return None
    return f"{phase}|{sd}"


def _finalize_cell(
        c: dict[str, Any],
        *,
        min_n: int,
        k: float,
        min_shrunk_r: float = DEFAULT_MIN_SHRUNK_R,
        min_abs_pnl: float = DEFAULT_MIN_ABS_PNL,
        posterior_min: float = DEFAULT_POSTERIOR_MIN,
) -> None:
    """Attach shrunk_net_r, n_eff, posterior; set veto with materiality."""
    n = int(c["n"])
    c["win_rate"] = c["wins"] / n if n else 0.0
    c["expectancy"] = c["pnl"] / n if n else 0.0
    c["shrunk_expectancy"] = c["pnl"] / (n + float(k)) if n else 0.0
    n_r = int(c.get("n_r") or 0)
    # Seat-local: no cross-account pool → n_eff ≈ n_r (R evidence) else
    # haircut raw n ($-only closes are weaker).
    if n_r > 0:
        c["n_eff"] = float(n_r)
        c["expectancy_r"] = c["pnl_r"] / n_r
        c["shrunk_net_r"] = c["pnl_r"] / (n_r + float(k))
        c["shrunk_expectancy_r"] = c["shrunk_net_r"]
        se = 1.0 / math.sqrt(n_r + float(k))
        c["posterior"] = float(_phi(-c["shrunk_net_r"] / max(se, 1e-9)))
    else:
        c["n_eff"] = 0.5 * float(n)
        c["shrunk_net_r"] = None
        # $ shrink as weak stand-in; wide SE → posterior toward 0.5.
        se = 1.0 / math.sqrt(max(c["n_eff"], 1e-9))
        # Map $ expectancy into rough R via mean |pnl| scale absense → 0.5
        c["posterior"] = 0.5
        if c["shrunk_expectancy"] < 0:
            c["posterior"] = float(min(0.99, 0.5 + 0.5 * _phi(
                -c["shrunk_expectancy"] / max(se * 10.0, 1e-9))))

    n_eff = float(c["n_eff"])
    post = float(c["posterior"])
    point_neg = (
        (c.get("shrunk_net_r") is not None and c["shrunk_net_r"] < 0)
        or (c.get("shrunk_net_r") is None and c["shrunk_expectancy"] < 0)
    )
    material = False
    if c.get("shrunk_net_r") is not None and n_r >= int(min_n):
        material = c["shrunk_net_r"] <= -abs(float(min_shrunk_r))
    if abs(c["pnl"]) >= float(min_abs_pnl):
        material = True
    c["veto"] = (
        n_eff >= float(min_n)
        and point_neg
        and post >= float(posterior_min)
        and material
    )
    if (n_eff >= float(min_n) and point_neg and post >= float(posterior_min)
            and not material):
        c["veto_suppressed_immaterial"] = True


def build_edge_stats(
        closed_brackets: list[dict] | None,
        *,
        now: float | None = None,
        min_n: int = DEFAULT_MIN_N,
        k: float = K_SHRINKAGE,
        window_s: float = DEFAULT_WINDOW_S,
        epoch_ts: float = 0.0,
        min_shrunk_r: float = DEFAULT_MIN_SHRUNK_R,
        min_abs_pnl: float = DEFAULT_MIN_ABS_PNL,
        posterior_min: float = DEFAULT_POSTERIOR_MIN,
) -> dict[str, dict[str, Any]]:
    """H1/H2 belief cells from stamped closes."""
    now_ts = time.time() if now is None else float(now)
    out: dict[str, dict[str, Any]] = {}
    for b in closed_brackets or []:
        if not isinstance(b, dict):
            continue
        pnl = _f(b.get("realized_pnl_final"))
        ts = _f(b.get("closed_ts"))
        if pnl is None or ts is None:
            continue
        if ts < float(epoch_ts or 0):
            continue
        if now_ts - ts > float(window_s):
            continue
        keys: list[str] = []
        sk = grain_key_seat(
            b.get("family"), b.get("side"),
            b.get("trend_phase_at_entry") or b.get("trend_phase_at_exit"))
        if sk:
            keys.append(sk)
        ck = grain_key_cortex(
            b.get("dominant_tier"),
            b.get("regime_at_entry") or b.get("regime"),
            b.get("side"))
        if ck:
            keys.append(ck)
        if not keys:
            continue
        risk = _f(b.get("risk_usd"))
        for key in keys:
            c = out.setdefault(key, {
                "n": 0, "wins": 0, "pnl": 0.0, "last_close_ts": 0.0,
                "n_r": 0, "pnl_r": 0.0,
            })
            c["n"] += 1
            c["pnl"] += pnl
            if pnl > 0:
                c["wins"] += 1
            c["last_close_ts"] = max(c["last_close_ts"], ts)
            if risk is not None and risk > 0:
                c["n_r"] += 1
                c["pnl_r"] += pnl / risk
    for c in out.values():
        _finalize_cell(
            c, min_n=min_n, k=k, min_shrunk_r=min_shrunk_r,
            min_abs_pnl=min_abs_pnl, posterior_min=posterior_min)
    return out


def build_phase_stats(
        closed_brackets: list[dict] | None,
        *,
        now: float | None = None,
        min_n: int = DEFAULT_MIN_N,
        k: float = K_SHRINKAGE,
        window_s: float = DEFAULT_WINDOW_S,
        epoch_ts: float = 0.0,
        min_shrunk_r: float = DEFAULT_MIN_SHRUNK_R,
        min_abs_pnl: float = DEFAULT_MIN_ABS_PNL,
        posterior_min: float = DEFAULT_POSTERIOR_MIN,
        skip_quiet: bool = True,
) -> dict[str, dict[str, Any]]:
    """H4 dedicated trend_phase_stats — phase|side rollups.

    Lever 2 (2026-12-02): QUIET is the dark default (PHASE_DARK), not a
    measured hot-tape phase. With skip_quiet=True (LIVE), QUIET|* rows still
    publish telemetry metrics but never set veto=True.
    """
    now_ts = time.time() if now is None else float(now)
    out: dict[str, dict[str, Any]] = {}
    for b in closed_brackets or []:
        if not isinstance(b, dict):
            continue
        pnl = _f(b.get("realized_pnl_final"))
        ts = _f(b.get("closed_ts"))
        if pnl is None or ts is None:
            continue
        if ts < float(epoch_ts or 0):
            continue
        if now_ts - ts > float(window_s):
            continue
        key = grain_key_phase(
            b.get("side"),
            b.get("trend_phase_at_entry") or b.get("trend_phase_at_exit"))
        if not key:
            continue
        risk = _f(b.get("risk_usd"))
        c = out.setdefault(key, {
            "n": 0, "wins": 0, "pnl": 0.0, "last_close_ts": 0.0,
            "n_r": 0, "pnl_r": 0.0,
        })
        c["n"] += 1
        c["pnl"] += pnl
        if pnl > 0:
            c["wins"] += 1
        c["last_close_ts"] = max(c["last_close_ts"], ts)
        if risk is not None and risk > 0:
            c["n_r"] += 1
            c["pnl_r"] += pnl / risk
    for key, c in out.items():
        _finalize_cell(
            c, min_n=min_n, k=k, min_shrunk_r=min_shrunk_r,
            min_abs_pnl=min_abs_pnl, posterior_min=posterior_min)
        if skip_quiet and key.upper().startswith(f"{PHASE_DARK}|"):
            if c.get("veto"):
                c["veto_suppressed_quiet"] = True
            c["veto"] = False
    return out


def make_artifact(stats: dict[str, dict[str, Any]],
                  *, now: float | None = None,
                  grain: str = "seat_phase+cortex") -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "ts": time.time() if now is None else float(now),
        "grain": grain,
        "stats": stats,
    }


def veto_for_candidate(
        artifact: dict | None,
        *,
        family: str,
        side: str,
        trend_phase: str | None = None,
        dominant_tier: str | None = None,
        regime: str | None = None,
        max_age_s: float = DEFAULT_MAX_AGE_S,
        now: float | None = None,
        loss_veto_artifact: dict | None = None,
        phase_stats_artifact: dict | None = None,
        h4_skip_quiet: bool = True,
) -> dict[str, Any] | None:
    """H0→H1→H2→H4 precedence. Fail-OPEN on stale/missing.

    Parent H0 (loss_veto) checked first when provided — refuse is
    redundant-safe if child also toxic. Child may refuse alone.
    H4 skips QUIET (dark default) when h4_skip_quiet=True so normal-tape
    entries are never blanket-vetoed by an unmeasured QUIET|side cell.
    """
    # H0 parent
    if loss_veto_artifact is not None and artifact_fresh(
            loss_veto_artifact, max_age_s=max_age_s, now=now):
        parent = loss_veto_for(
            (loss_veto_artifact or {}).get("stats") or {},
            family, side)
        if parent is not None:
            return {**parent, "key": f"{family}|{side}",
                    "hierarchy": "H0_loss_veto"}

    if not artifact_fresh(artifact, max_age_s=max_age_s, now=now):
        # Still allow H4 phase stats alone.
        artifact = None
    stats = (artifact or {}).get("stats") or {} if artifact else {}
    if not isinstance(stats, dict):
        stats = {}

    # H1 seat then H2 cortex (stock SoT precedes dark-prone cortex)
    for key, hier in (
        (grain_key_seat(family, side, trend_phase or PHASE_DARK), "H1_seat"),
        (grain_key_cortex(dominant_tier, regime, side), "H2_cortex"),
    ):
        if not key:
            continue
        row = stats.get(key)
        if isinstance(row, dict) and row.get("veto"):
            return {**row, "key": key, "hierarchy": hier}

    # H4 phase×side — never veto on QUIET dark default when h4_skip_quiet=True.
    if (phase_stats_artifact is not None
            and not (h4_skip_quiet and _is_quiet_phase(trend_phase))
            and artifact_fresh(
                phase_stats_artifact, max_age_s=max_age_s, now=now)):
        pk = grain_key_phase(side, trend_phase or PHASE_DARK)
        prow = ((phase_stats_artifact or {}).get("stats") or {}).get(pk or "")
        if isinstance(prow, dict) and prow.get("veto"):
            return {**prow, "key": pk, "hierarchy": "H4_phase"}
    return None
