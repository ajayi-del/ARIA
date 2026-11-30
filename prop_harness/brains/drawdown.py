"""Drawdown brain — the internal $150 floor.

The venue floor is $300 (6% static, equity-based). Ours is $150 — half.
headroom = equity - floor_line. Band ladder re-based from the founding
architecture doc to the $150 floor, merged with the quant's hard-zero
(headroom <= $30 -> no new risk):

  ACTIVE     used <  $50   mult 1.00
  CAUTIOUS   $50-75        mult 0.60
  DEFENSIVE  $75-100       mult 0.35   (A+ signals only — enforced upstream)
  SURVIVAL   $100-120      mult 0.15
  LOCKED     $120-150      mult 0.00   (headroom <= $30)
  BREACHED   equity <= floor_line
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..io.journal import atomic_write_json, read_json


def _utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")

BANDS: tuple[tuple[str, float, float, float], ...] = (
    ("ACTIVE", 0.0, 50.0, 1.0),
    ("CAUTIOUS", 50.0, 75.0, 0.6),
    ("DEFENSIVE", 75.0, 100.0, 0.35),
    ("SURVIVAL", 100.0, 120.0, 0.15),
    ("LOCKED", 120.0, 150.0, 0.0),
)


@dataclass
class DrawdownState:
    equity: float
    headroom: float
    used: float
    band: str
    breached: bool
    ts: float
    floor_eff: float | None = None


class DrawdownBrain:
    def __init__(self, register_path: Path, floor_line: float, floor_usd: float = 150.0,
                 latch_path: Path | None = None, latch_enabled: bool = True,
                 anchor_path: Path | None = None, anchor_buffer: float = 25.0,
                 anchor_enabled: bool = True):
        self.path = register_path
        self.floor_line = floor_line
        self.floor_usd = floor_usd
        # Algedonic latch (2026-11-17): equity_poll writes a LOCKED/BREACHED
        # latch; the fresh recompute after a restart must not self-heal past
        # the Governor's floor. latch_path=None or latch_enabled=False →
        # legacy recompute-only bit-for-bit.
        self.latch_path = latch_path
        self.latch_enabled = latch_enabled
        self.last_latch_enforcement: dict[str, Any] | None = None
        # Daily floor anchor (2026-11-24, FOCUS giveback audit): the firm's
        # 3% daily-loss line resets 00:00 UTC off DAY-START equity; the
        # static floor only coincides with it at the starting balance. On a
        # green day the firm line rises above the static floor and the
        # algedonic flatten fired AT the static line — after the firm had
        # already killed the account. Anchor: first equity of the UTC day,
        # eff_line = max(static, day_start − floor_usd + buffer) — the
        # buffer is the wick margin the static line never had (soft box
        # $150 == firm $150). anchor_path=None or anchor_enabled=False →
        # legacy static bit-for-bit.
        self.anchor_path = anchor_path
        self.anchor_buffer = anchor_buffer
        self.anchor_enabled = anchor_enabled
        self.last_anchor_roll: dict[str, Any] | None = None
        # Bands are calibrated in absolute $ against the $150 floor. Scale them
        # with the account's own floor (Governor 2026-11-07 sleeve split: the
        # Turbo's $75 floor halves every band) — at 150 this is bit-for-bit.
        s = floor_usd / 150.0
        self._bands = tuple((n, lo * s, hi * s, m) for n, lo, hi, m in BANDS)
        self.state = self._load()

    def _algedonic_latch_band(self) -> str | None:
        """Latched terminal band, else None. Fail-open on missing/corrupt.
        Clear procedure: the Governor deletes the latch file.

        Daily-anchor keying (2026-11-24): a latch written against the
        ANCHORED line (line="daily") trips $25 above the firm's daily
        window — that window rolled at 00:00 UTC, so a stale-day daily
        latch must not hold the sleeve down into the new window (the
        seat would perma-lock on a line the firm no longer enforces).
        line="absolute" (static floor — venue-kill territory) and legacy
        latches with no line/day stay Governor-only, bit-for-bit."""
        if not self.latch_enabled or self.latch_path is None:
            return None
        raw = read_json(self.latch_path)
        if not isinstance(raw, dict):
            return None
        if (self.anchor_enabled and self.anchor_path is not None
                and raw.get("line") == "daily" and raw.get("day")
                and raw.get("day") != _utc_day()):
            return None
        band = str(raw.get("band") or "").upper()
        return band if band in ("LOCKED", "BREACHED") else None

    def _anchored_floor(self, equity: float) -> float:
        """max(static, day_start_equity − floor_usd + buffer), fail-open
        to static on any anchor fault. Writes the day's anchor on first
        poll after 00:00 UTC and stamps last_anchor_roll for the caller
        to journal."""
        if not self.anchor_enabled or self.anchor_path is None:
            return self.floor_line
        try:
            day = _utc_day()
            anchor = read_json(self.anchor_path)
            if (not isinstance(anchor, dict) or anchor.get("day") != day
                    or not isinstance(anchor.get("equity"), (int, float))):
                anchor = {"day": day, "equity": equity, "ts": time.time()}
                atomic_write_json(self.anchor_path, anchor)
                self.last_anchor_roll = {"day": day, "equity": equity}
            anchored = (float(anchor["equity"]) - self.floor_usd
                        + float(self.anchor_buffer or 0.0))
            return max(self.floor_line, anchored)
        except Exception:
            return self.floor_line

    def _load(self) -> DrawdownState | None:
        raw = read_json(self.path)
        if raw:
            return DrawdownState(**{k: raw[k] for k in
                                    ("equity", "headroom", "used", "band", "breached", "ts")})
        return None

    def band_for(self, used: float) -> tuple[str, float]:
        # used < 0 = equity ABOVE the starting balance (green day) — that is
        # maximally ACTIVE, never LOCKED.
        if used < 0:
            return "ACTIVE", 1.0
        for name, lo, hi, mult in self._bands:
            if lo <= used < hi:
                return name, mult
        return "LOCKED", 0.0

    def update(self, equity: float) -> tuple[DrawdownState, str | None]:
        """Returns (state, transition) — transition is 'OLD->NEW' or None."""
        floor_line = self._anchored_floor(equity)
        headroom = equity - floor_line
        used = self.floor_usd - headroom
        breached = equity <= floor_line
        band, _ = self.band_for(used)
        if breached:
            band = "BREACHED"
        # Algedonic latch WINS the recompute: a LOCKED/BREACHED latch file
        # holds the sleeve at the latched band even when fresh equity reads
        # healthier (the Governor's floor survives restarts). Never
        # downgrades a computed terminal band — computed BREACHED stays.
        latched = self._algedonic_latch_band()
        self.last_latch_enforcement = None
        if latched and band not in ("LOCKED", "BREACHED"):
            self.last_latch_enforcement = {
                "computed_band": band, "latched_band": latched,
            }
            band = latched
            breached = breached or (latched == "BREACHED")
        prev = self.state.band if self.state else None
        self.state = DrawdownState(
            equity=equity, headroom=headroom, used=used,
            band=band, breached=breached, ts=time.time(),
            floor_eff=(floor_line
                       if (self.anchor_enabled and self.anchor_path is not None)
                       else None),
        )
        atomic_write_json(self.path, self.state.__dict__)
        transition = f"{prev}->{band}" if prev and prev != band else None
        return self.state, transition

    @property
    def mult(self) -> float:
        if not self.state:
            return 0.0  # ABSTAIN until first equity poll
        if self.state.breached:
            return 0.0
        # Algedonic latch: a latch-forced terminal band must hold the
        # multiplier too — recomputing band_for(used) from healthy equity
        # would silently re-arm full-size risk under a LOCKED latch.
        # Legacy rows are bit-for-bit: absent a latch, state.band is always
        # consistent with used/breached, so this branch never changes them.
        if self.state.band in ("LOCKED", "BREACHED"):
            return 0.0
        _, mult = self.band_for(self.state.used)
        return mult

    @property
    def headroom(self) -> float:
        return self.state.headroom if self.state else 0.0

    @property
    def snapshot(self) -> dict[str, Any]:
        return dict(self.state.__dict__) if self.state else {}
