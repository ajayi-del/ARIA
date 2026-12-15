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

Gideon-QUANT review 2026-12-14 (verdict SHIP-WITH-FIXES) — shipped
hardening: F01 scan manifest (files/rows/reject/conflict counts; an
incomplete scan is NEVER published — register stays last-good), F02
freshness SLO (register older than CALIBRATION_MAX_AGE_S, default 2h,
falls back to the legacy default with a calibration_stale alert), F03
dedup hardening (normalized keys, ambiguous-key census, conflicting
duplicate outcomes fail the publish), F08 cache keyed on
(mtime_ns, size, inode), F09 temp cleanup + file/dir fsync, F10 NaN/
Infinity refused end-to-end.
"""
from __future__ import annotations

import json
import math
import os
import statistics
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import structlog

from memory.trade_journal import is_operator_record, is_phantom_record

logger = structlog.get_logger(__name__)

_SHRINK_K = 20.0            # same doctrine as the Skeptic base rate
_DEFAULT_DAYS = 0           # 0 = ALL journal history (Governor 2026-12-14:
                            # "remove the 60 day window"); CALIBRATION_DAYS>0
                            # bounds the scan to that many day files
_MFE_MIN_N = 5              # no medians on noise
_MAX_AGE_S = 7200.0         # Gideon F02: register older than 2h is stale —
                            # hist_wr falls back to the legacy default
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


def calibration_max_age_s() -> float:
    """Gideon F02 freshness SLO. <=0 disables the age check (legacy)."""
    try:
        return float(os.environ.get("CALIBRATION_MAX_AGE_S", str(_MAX_AGE_S)))
    except (TypeError, ValueError):
        return _MAX_AGE_S


def shrunk_wr(wins: float, n: float, prior: float = 0.5, k: float = _SHRINK_K) -> float:
    """Empirical-Bayes shrinkage toward the prior. n=0 → pure prior;
    n≈k → half weight; n>>k → the data speaks for itself."""
    n = max(0.0, float(n))
    prior = min(1.0, max(0.0, float(prior)))
    return (float(wins) + k * prior) / (n + k)


def _norm_ts(v: Any) -> Optional[int]:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _norm_id(e: Dict[str, Any]) -> Optional[str]:
    v = e.get("entry_id")
    s = str(v).strip() if v is not None else ""
    return s or None


def new_manifest() -> Dict[str, int]:
    """F01 scan manifest. complete == False ⇒ the scan must NOT be
    published; the register stays last-good (F02's age SLO bounds how long
    last-good may be served)."""
    return {"files_expected": 0, "files_read": 0, "files_failed": 0,
            "rows_read": 0, "rows_emitted": 0, "rows_rejected_outcome": 0,
            "rows_rejected_phantom_operator": 0, "dupes_skipped": 0,
            "ambiguous_keys": 0, "conflicts": 0, "exceptions": 0,
            "complete": 1}


def scan_journal_closes(log_dir, days: int = 0,
                        now: Optional[datetime] = None
                        ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Manifest-carrying scan of journal day files (F01/F03 hardening of
    the original iterator). Completeness rule: ANY file failure, internal
    exception, or conflicting duplicate outcome marks the scan incomplete —
    a partial scan never becomes live truth. Dedup: primary key
    (entry_id, closed_at_ms) with both parts normalized; rows missing
    either part fall back to a content fingerprint and are counted
    ambiguous (a (symbol, None) pair is never treated as uniqueness proof).
    A key reappearing with a DIFFERENT outcome is a conflict, not a dupe.
    """
    m = new_manifest()
    rows: List[Dict[str, Any]] = []
    try:
        base = Path(log_dir)
        if days and days > 0:
            today = (now or datetime.now(timezone.utc)).date()
            paths = [base / f"trade_journal_{(today - timedelta(days=i)).isoformat()}.json"
                     for i in range(0, int(days) + 1)]
        else:
            paths = sorted(base.glob("trade_journal_*.json"), reverse=True)
        m["files_expected"] = len(paths)
        seen: Dict[Tuple, str] = {}
        for fpath in paths:
            try:
                with open(fpath, "r") as fh:
                    data = json.load(fh)
                m["files_read"] += 1
            except (OSError, json.JSONDecodeError):
                m["files_failed"] += 1
                m["complete"] = 0
                continue
            if isinstance(data, dict):
                data = data.get("trades", [])
            if not isinstance(data, list):
                m["files_failed"] += 1
                m["complete"] = 0
                continue
            for e in data:
                if not isinstance(e, dict):
                    continue
                m["rows_read"] += 1
                if e.get("outcome") not in _CLOSED_OUTCOMES:
                    m["rows_rejected_outcome"] += 1
                    continue
                if is_phantom_record(e) or is_operator_record(e):
                    m["rows_rejected_phantom_operator"] += 1
                    continue
                eid, ts = _norm_id(e), _norm_ts(e.get("closed_at_ms"))
                if eid is None or ts is None:
                    m["ambiguous_keys"] += 1
                    try:
                        pnl = float(e.get("pnl_net_usd", e.get("pnl_usd")))
                    except (TypeError, ValueError):
                        pnl = None
                    key = ("fp", str(e.get("symbol")), ts,
                           str(e.get("outcome")),
                           round(pnl, 6) if pnl is not None else None)
                else:
                    key = (eid, ts)
                prev = seen.get(key)
                if prev is not None:
                    if prev != str(e.get("outcome")):
                        m["conflicts"] += 1
                        m["complete"] = 0
                    else:
                        m["dupes_skipped"] += 1
                    continue
                seen[key] = str(e.get("outcome"))
                m["rows_emitted"] += 1
                rows.append(e)
    except Exception:
        m["exceptions"] += 1
        m["complete"] = 0
    return rows, m


def iter_journal_closes(log_dir, days: int = 0,
                        now: Optional[datetime] = None) -> Iterator[Dict[str, Any]]:
    """Yield deduped, read-path-filtered REAL closes from journal day files.
    days <= 0 scans EVERY trade_journal_*.json present (no window — Governor
    2026-12-14); days > 0 bounds the scan to that many days back from `now`.
    Read-only (rule #14); one-bad-file skips one file, not the scan.
    Dedup key (entry_id, closed_at_ms) — rolling-window day-file overlap
    books the same close in two files (the 2026-08-24 class).
    NOTE: the iterator yields best-effort rows; the PUBLISH path uses
    scan_journal_closes and refuses incomplete scans (F01).
    """
    rows, _m = scan_journal_closes(log_dir, days=days, now=now)
    yield from rows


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
        if pnl_r is not None and not math.isfinite(pnl_r):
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
            if mfe_pct is not None and not math.isfinite(mfe_pct):
                mfe_pct = None
            if mae_pct is not None and not math.isfinite(mae_pct):
                mae_pct = None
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
    """Atomic tmp+replace write with fsync durability (F09). NaN/Infinity
    are refused (F10, allow_nan=False → ValueError → None, register stays
    last-good). Orphaned temp files are always cleaned up."""
    tmp = None
    try:
        path = Path(log_dir) / "calibration.json"
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".calibration_",
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(register, fh, allow_nan=False)
                fh.flush()
                os.fsync(fh.fileno())
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        os.replace(tmp, path)
        try:  # directory fsync — survive power loss across the rename
            dfd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
        return path
    except Exception as e:
        logger.warning("calibration_write_failed", error=str(e))
        return None


class CalibrationStore:
    """Mtime/size/inode-cached, fail-open reader of logs/calibration.json.

    A corrupt/missing register never reaches consumers: the last good
    register is served, or None when none was ever read. F02: a register
    older than CALIBRATION_MAX_AGE_S (default 2h) is stale — hist_wr falls
    back to the legacy default rather than serving last-stale forever.
    F08: the cache key is (st_mtime_ns, st_size, st_ino), so a same-mtime
    replacement is never mistaken for an unchanged file.
    """

    def __init__(self, log_dir) -> None:
        self._path = Path(log_dir) / "calibration.json"
        self._stat_key: Optional[tuple] = None
        self._cache: Optional[Dict[str, Any]] = None

    def register(self) -> Optional[Dict[str, Any]]:
        try:
            st = self._path.stat()
        except OSError:
            return self._cache
        try:
            key = (st.st_mtime_ns, st.st_size, st.st_ino)
            if self._stat_key is not None and key == self._stat_key:
                return self._cache
            with open(self._path, "r") as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or not isinstance(data.get("global"), dict):
                return self._cache
            self._stat_key = key
            self._cache = data
        except (OSError, json.JSONDecodeError):
            pass
        return self._cache

    def _age_s(self, reg: Dict[str, Any]) -> Optional[float]:
        try:
            ts = datetime.strptime(str(reg["generated_at"]),
                                   "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - ts).total_seconds()
        except (KeyError, TypeError, ValueError):
            return None

    def hist_wr(self, default: Optional[float] = 0.5) -> Optional[float]:
        """The dead-register value: shrinkage-blended global realized WR.
        Stale registers (F02) and out-of-range values return the default."""
        reg = self.register()
        if not reg:
            return default
        max_age = calibration_max_age_s()
        if max_age > 0:
            age = self._age_s(reg)
            if age is None or age > max_age:
                logger.warning("calibration_stale",
                               age_s=None if age is None else round(age, 1),
                               max_age_s=max_age)
                return default
        try:
            v = float(reg["global"]["shrunk_wr"])
            return v if 0.0 <= v <= 1.0 else default
        except (TypeError, ValueError, KeyError):
            return default
