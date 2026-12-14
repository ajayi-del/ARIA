"""
intelligence/calibration.py — the slow loop: journal → state

The fast loop acts; the slow loop learns. ARIA writes a permanent journal
of real closes (memory/trade_journal.py day files) but key registers that
should be FED by it are dead: MarketState never defines historical_wr, so
the classify_signal read site (main.py on_signal_ready) gets the getattr
default 0.5 forever — the signal-tier classifier's evidence leg is a
constant, and the system's central scoring inputs are never re-calibrated
against outcomes.

This module is the reducer and the reader:

  day files → compute_calibration → logs/calibration.json (atomic, all
            history, phantom/operator-filtered, (entry_id, closed_at_ms)-
            deduped) → CalibrationStore (mtime-cached, fail-open) → consumers

Register contents (all derived from REAL closes only — never shadow
records; shadow scored_records count gate refusals, and starved symbols
carry thousands of them, the 2026-10-19 dead-register finding):

  global            — n / wins / wr / shrunk_wr (k=20 toward 0.5)
  by_personality    — SCOUT/APEX/FLOW/CAMPAIGN posteriors
  by_strategy       — strategy_tag posteriors
  coherence_buckets — the coherence → outcome calibration curve (the
                      table that should SET coh floors; today floors move
                      only by Governor order on unreduced data)
  mfe               — per-strategy median MFE/MAE pct where the post-
                      2026-10-31 schema fields exist (absent gracefully)

Live consumer v1: classify_signal hist_wr (dead-register repair).
Everything else is the audit plane for watchdog/CEO/digest — produced
hourly, consumed by nothing live until a Governor order wires it.

Doctrine: additive register, fail-open everywhere (None → caller keeps
the legacy constant), journals never mutated (rule #14 — read-path
filters only). Kill switch CALIBRATION_ENABLED=false = pre-module system
bit-for-bit.
"""
from __future__ import annotations

import json
import os
import statistics
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import structlog

from memory.trade_journal import is_operator_record, is_phantom_record

logger = structlog.get_logger(__name__)

_SHRINK_K = 20.0            # same doctrine as the Skeptic base rate
_DEFAULT_DAYS = 0           # 0 = ALL journal history (Governor 2026-12-14:
                            # "remove the 60 day window"); CALIBRATION_DAYS>0
                            # bounds the scan to that many day files
_MFE_MIN_N = 5              # no medians on noise
_COHERENCE_BUCKETS = ((0.0, 2.0), (2.0, 3.0), (3.0, 4.0), (4.0, 5.0),
                      (5.0, 6.0), (6.0, 8.0), (8.0, 99.0))
_CLOSED_OUTCOMES = frozenset({"win", "loss"})


def calibration_enabled() -> bool:
    return os.environ.get("CALIBRATION_ENABLED", "true").strip().lower() != "false"


def calibration_days() -> int:
    try:
        return max(0, int(os.environ.get("CALIBRATION_DAYS", str(_DEFAULT_DAYS))))
    except (TypeError, ValueError):
        return _DEFAULT_DAYS


def shrunk_wr(wins: float, n: float, prior: float = 0.5, k: float = _SHRINK_K) -> float:
    """Empirical-Bayes shrinkage toward the prior. n=0 → pure prior;
    n≈k → half weight; n>>k → the data speaks for itself."""
    n = max(0.0, float(n))
    prior = min(1.0, max(0.0, float(prior)))
    return (float(wins) + k * prior) / (n + k)


def iter_journal_closes(log_dir, days: int = 0,
                        now: Optional[datetime] = None) -> Iterator[Dict[str, Any]]:
    """Yield deduped, read-path-filtered REAL closes from journal day files.
    days <= 0 scans EVERY trade_journal_*.json present (no window — Governor
    2026-12-14); days > 0 bounds the scan to that many days back from `now`.
    Read-only (rule #14); one-bad-file skips one file, not the scan.
    Dedup key (entry_id, closed_at_ms) — rolling-window day-file overlap
    books the same close in two files (the 2026-08-24 class).
    """
    try:
        base = Path(log_dir)
        seen = set()
        if days and days > 0:
            today = (now or datetime.now(timezone.utc)).date()
            paths = [base / f"trade_journal_{(today - timedelta(days=i)).isoformat()}.json"
                     for i in range(0, int(days) + 1)]
        else:
            paths = sorted(base.glob("trade_journal_*.json"), reverse=True)
        for fpath in paths:
            try:
                with open(fpath, "r") as fh:
                    data = json.load(fh)
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict):
                data = data.get("trades", [])
            if not isinstance(data, list):
                continue
            for e in data:
                if not isinstance(e, dict):
                    continue
                if e.get("outcome") not in _CLOSED_OUTCOMES:
                    continue
                if is_phantom_record(e) or is_operator_record(e):
                    continue
                key = (e.get("entry_id") or e.get("symbol"),
                       e.get("closed_at_ms"))
                if key in seen:
                    continue
                seen.add(key)
                yield e
    except Exception:
        return


def _bucket_of(coherence: Optional[float]) -> Optional[str]:
    try:
        c = float(coherence)
    except (TypeError, ValueError):
        return None
    for lo, hi in _COHERENCE_BUCKETS:
        if lo <= c < hi:
            return f"{lo:g}-{hi:g}"
    return None


def compute_calibration(records: List[Dict[str, Any]],
                        now: Optional[datetime] = None) -> Dict[str, Any]:
    """Pure reducer: filtered closes → the calibration register."""
    now = now or datetime.now(timezone.utc)
    n = 0
    wins = 0
    by_personality: Dict[str, Dict[str, float]] = {}
    by_strategy: Dict[str, Dict[str, float]] = {}
    buckets: Dict[str, Dict[str, float]] = {}
    mfe_rows: Dict[str, Dict[str, List[float]]] = {}

    for e in records:
        if e.get("outcome") not in _CLOSED_OUTCOMES:
            continue
        won = e.get("outcome") == "win"
        n += 1
        wins += 1 if won else 0
        pnl_r = e.get("pnl_r")
        try:
            pnl_r = float(pnl_r) if pnl_r is not None else None
        except (TypeError, ValueError):
            pnl_r = None

        for table, key in ((by_personality, e.get("personality")),
                           (by_strategy, e.get("strategy_tag"))):
            key = str(key or "").strip()
            if not key:
                continue
            cell = table.setdefault(key, {"n": 0, "wins": 0, "pnl_r_sum": 0.0,
                                          "pnl_r_n": 0})
            cell["n"] += 1
            cell["wins"] += 1 if won else 0
            if pnl_r is not None:
                cell["pnl_r_sum"] += pnl_r
                cell["pnl_r_n"] += 1

        b = _bucket_of(e.get("coherence_score"))
        if b is not None:
            cell = buckets.setdefault(b, {"n": 0, "wins": 0, "pnl_r_sum": 0.0,
                                          "pnl_r_n": 0})
            cell["n"] += 1
            cell["wins"] += 1 if won else 0
            if pnl_r is not None:
                cell["pnl_r_sum"] += pnl_r
                cell["pnl_r_n"] += 1

        strat = str(e.get("strategy_tag") or "").strip()
        if strat:
            try:
                mfe_pct = float(e.get("mfe_pct"))
                mae_pct = float(e.get("mae_pct"))
            except (TypeError, ValueError):
                mfe_pct = mae_pct = None
            if mfe_pct is not None and mae_pct is not None:
                row = mfe_rows.setdefault(strat, {"mfe": [], "mae": []})
                row["mfe"].append(mfe_pct)
                row["mae"].append(mae_pct)

    gshrunk = shrunk_wr(wins, n)

    def _finish(table):
        out = {}
        for key, c in table.items():
            cn = int(c["n"])
            out[key] = {
                "n": cn,
                "wins": int(c["wins"]),
                "wr": (c["wins"] / cn) if cn else None,
                "shrunk_wr": shrunk_wr(c["wins"], cn, prior=gshrunk),
                "avg_pnl_r": (c["pnl_r_sum"] / c["pnl_r_n"]) if c["pnl_r_n"] else None,
            }
        return out

    mfe_out = {}
    for strat, row in mfe_rows.items():
        if len(row["mfe"]) >= _MFE_MIN_N:
            mfe_out[strat] = {
                "n": len(row["mfe"]),
                "median_mfe_pct": statistics.median(row["mfe"]),
                "median_mae_pct": statistics.median(row["mae"]),
            }

    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": calibration_days(),
        "global": {"n": n, "wins": wins,
                   "wr": (wins / n) if n else None,
                   "shrunk_wr": gshrunk},
        "by_personality": _finish(by_personality),
        "by_strategy": _finish(by_strategy),
        "coherence_buckets": _finish(buckets),
        "mfe": mfe_out,
    }


def write_calibration(log_dir, register: Dict[str, Any]) -> Optional[Path]:
    """Atomic tmp+replace write. None on failure (register stays last-good)."""
    try:
        path = Path(log_dir) / "calibration.json"
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".calibration_",
                                   suffix=".tmp")
        with os.fdopen(fd, "w") as fh:
            json.dump(register, fh)
        os.replace(tmp, path)
        return path
    except Exception as e:
        logger.warning("calibration_write_failed", error=str(e))
        return None


class CalibrationStore:
    """Mtime-cached, fail-open reader of logs/calibration.json.

    A corrupt/missing register never reaches consumers: the last good
    register is served, or None when none was ever read.
    """

    def __init__(self, log_dir) -> None:
        self._path = Path(log_dir) / "calibration.json"
        self._mtime: Optional[float] = None
        self._cache: Optional[Dict[str, Any]] = None

    def register(self) -> Optional[Dict[str, Any]]:
        try:
            st = self._path.stat()
        except OSError:
            return self._cache
        try:
            if self._mtime is not None and st.st_mtime == self._mtime:
                return self._cache
            with open(self._path, "r") as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or not isinstance(data.get("global"), dict):
                return self._cache
            self._mtime = st.st_mtime
            self._cache = data
        except (OSError, json.JSONDecodeError):
            pass
        return self._cache

    def hist_wr(self, default: Optional[float] = 0.5) -> Optional[float]:
        """The dead-register value: shrinkage-blended global realized WR."""
        reg = self.register()
        if not reg:
            return default
        try:
            v = float(reg["global"]["shrunk_wr"])
            return v if 0.0 <= v <= 1.0 else default
        except (TypeError, ValueError, KeyError):
            return default
