"""Prop harness main loop — single-thread scheduler.

Loops (architect spec): equity poll 30s / reconciler 15s (absence x3) /
budget roll 60s (UTC day = venue reset window) / heartbeat 60s /
signal tap 2s (M4 — reads ARIA's prop_outbox.jsonl, pull-only).

Algedonic halt: LOCKED/BREACHED latch algedonic.json (Governor-clears-only)
and stop new risk. Flatten on halt requires PROP_DISABLE_FLATTENS=true —
default is observe-and-latch, never auto-flatten.
"""

from __future__ import annotations

import fcntl
import json
import sys
import time
from collections import deque
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import requests

from .bracket import DEFAULT_LADDER
from . import bracket as bk
from .brains import book_view as bv
from .brains import cross_sleeve_firm as csf
from .brains import cross_sleeve_harvest as csh
from .brains import edge_boost as eb
from .brains import eval_profile as ep
from .brains import formation as fm
from .brains import formation_guard as fg
from .brains import index_basket as ib
from .brains import kingdom_view as kv
from .brains import loss_stats as ls
from .brains import post_loss_cooloff as plc
from .brains import reentry_latch as rl
from .brains import sleeve_anti_lock as sal
from .brains import time_stop as ts_mod
from .brains import cluster_weak_harvest as cwh
from .brains import coh_retreat as cr
from .brains import venue_trend_z as vtz
from .brains import arbiter_edge as aedge
from .brains import mixed_book_arbiter as mba
from .brains import mixed_book_learn as mbl
from .brains import harvest_basket_tp as hbt
from .brains import family_flip_long_harvest as fflh
from .brains import opposite_reload as opreload
from .brains import portfolio_rungs as prung
from .brains import offense_state as ofs
from .brains import sleeve_arbiter as sar
from .brains.budget import BudgetBrain
from .brains.drawdown import DrawdownBrain
from .config import DEFAULT_API_URL, PropConfig
from .executor import ProprExecutor
from .families import family_of
from .io.journal import append_event, atomic_write_json, read_json
from .io.hl_marks import HLMarkPlane
from .io.hl_plane import HLDataPlane
from .brains import hl_cascade as hlc
from .io.hyro_client import (HyroAPIError, HyroUnknownState,
                             is_supported_asset as hyro_is_supported_asset)
from .io.mfp_client import (MfpAPIError, MfpUnknownState,
                            is_supported_asset as mfp_is_supported_asset)
from .io.propr_client import ProprAPIError, ProprClient, ProprUnknownState
from .io.signal_tap import (DEFAULT_REMOTE_OUTBOX, SignalTap,
                            fetch_local, fetch_ssh,
                            parse_allow_sides,
                            parse_crypto_deny_symbols)


def _f_safe(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None
    return v


def classify_loop_error(exc: Exception) -> str:
    """D1 taxonomy: one class per loop_error so venue outages, WAF
    throttles, and local FS races stop sharing an undifferentiated row."""
    if isinstance(exc, (ProprAPIError, MfpAPIError, HyroAPIError)):
        code = getattr(exc, "status_code", None)
        if code == 403:
            return "http_403"
        if code == 429:
            return "http_429"
        if isinstance(code, int) and code >= 500:
            return "http_5xx"
        return "http_4xx"
    if isinstance(exc, (ProprUnknownState, MfpUnknownState, HyroUnknownState)):
        if isinstance(exc.__cause__, requests.RequestException):
            return "conn"
        # venue 5xx arrives wrapped as "503 <body>" (client line ~52)
        head = str(exc)[:4]
        if len(head) >= 3 and head[:3].isdigit() and head[:3].startswith("5"):
            return "http_5xx"
        return "conn"
    if isinstance(exc, OSError):
        return "fs_local"
    return "unknown"


def seat_mark_fn(venue: str, hl_marks, client):
    """One mark plane per seat (FIX-MARK-MFE 2026-11-28): MFP seats mark
    from venue quotes (hl_marks is None there — gating the tick block on
    hl_marks left mfe_peak_r/BE/trail dark on every MFP bracket). Propr
    seats keep the HL reference plane; dark plane → None → legacy skip."""
    if venue in ("mfp", "hyro"):
        return getattr(client, "mark", None)
    return hl_marks.mark if hl_marks is not None else None


class LoopBackoff:
    """Venue-phase throttle behind the loop catch-all.

    A venue-dark streak (403/429/5xx/conn raised by equity/reconcile)
    defers ONLY those venue-touching phases with exponential backoff —
    heartbeat/tap/hl/budget keep cadence so ops never go blind and HB
    stays fresh through a 403 storm. Streak resets only when a venue
    phase actually ran clean (skipped ticks never reset it).
    """

    BASE_S = 2.0
    CAP_S = 60.0
    VENUE_OPS = frozenset({"equity", "reconcile"})
    BACKOFF_CLASSES = frozenset({"http_403", "http_429", "http_5xx",
                                 "conn"})

    def __init__(self) -> None:
        self.streak = 0
        self.until = 0.0

    def allow(self, op: str, now: float) -> bool:
        return op not in self.VENUE_OPS or now >= self.until

    def note_error(self, cls: str, op: str | None, now: float) -> float:
        if cls in self.BACKOFF_CLASSES and op in self.VENUE_OPS:
            self.streak += 1
            delay = min(self.CAP_S,
                        self.BASE_S * 2 ** min(self.streak - 1, 5))
            self.until = now + delay
            return delay
        return 0.0

    def note_success(self) -> None:
        self.streak = 0
        self.until = 0.0


def _snapshot_r_moved(side: str, entry: float, stop: float,
                      mark: float | None) -> float | None:
    """Birth-geometry R vs an optional reference mark (HL ref plane only).

    Never enters equity/headroom/risk math — telemetry for ARIA's sniper
    signal layer. ARIA recomputes confirmation from its OWN marks.
    """
    if mark is None or entry <= 0 or stop <= 0 or entry == stop:
        return None
    risk_px = abs(entry - stop)
    if risk_px <= 0:
        return None
    if side == "sell":
        return (entry - mark) / risk_px
    if side == "buy":
        return (mark - entry) / risk_px
    return None


def _post_clip_floor_usd(config, asset, gambit_active=False) -> float:
    """Final min-viable floor at the point where size is final.

    The risk_for_signal floor runs BEFORE the shrink chain (rung tighten,
    rem clip, company rung, G1 cap) — re-check after all layers. Reuses the
    existing knobs; tradfi (xyz:) maxes in the eval tradfi floor — EXCEPT
    under the auto-gambit (Governor 2026-12-05): the gambit size IS the
    seat's maximum safe risk (0.98×(headroom−hard_zero)), so the $25-class
    tradfi policy floor would arithmetically ban every stock gambit near
    the wall (live: 6 gambit_size overrides at $17.83 all denied
    post_clip). The base $7 not-dust floor still binds under gambit.
    """
    floor = float(getattr(config, "min_viable_risk_usd", 7.0) or 7.0)
    if (not gambit_active
            and str(asset or "").startswith("xyz:")
            and bool(getattr(config, "eval_tradfi_min_risk_enabled", False))):
        floor = max(floor, float(getattr(
            config, "eval_tradfi_min_risk_usd", 14.0) or 14.0))
    return floor


def _harvest_budget_release(config, budget, bracket: dict,
                            exit_mark) -> tuple[float, float]:
    """Release committed risk + realized leg after a harvest close.

    Mirrors the reconcile close-path release semantics. Single-release
    holds: venue sync skips brackets with closed_ts set.
    """
    remaining_risk = float(bracket.get("risk_usd") or 0.0) - float(
        bracket.get("risk_released", 0.0) or 0.0)
    realized_leg = 0.0
    if bool(getattr(config, "budget_realized_enabled", False)) and exit_mark:
        try:
            qty = float(bracket.get("quantity") or 0.0)
            entry = float(bracket.get("entry_ref") or 0.0)
            sgn = (1.0 if str(bracket.get("side") or "").lower()
                   in ("buy", "long") else -1.0)
            realized_leg = qty * (float(exit_mark) - entry) * sgn
            realized_leg -= float(bracket.get(
                "budget_realized_released", 0.0) or 0.0)
        except (TypeError, ValueError):
            realized_leg = 0.0
    budget.release(max(0.0, remaining_risk), realized_leg)
    return max(0.0, remaining_risk), realized_leg


def build_positions_snapshot(brackets: list[dict], account_id: str,
                             sleeve: str, now: float,
                             max_positions: int = 3,
                             mark_fn=None) -> dict:
    """Geometry-only position snapshot for the ARIA prop-trend bridge.

    Contract fields per leg: side, entry, stop, be_armed, r_moved
    (optional — None when no mark). ARIA confirms ≥+1R from its OWN
    mark stores; published r_moved is reference telemetry only (HL may
    feed mark_fn — NEVER into propr equity). Empty positions list is
    meaningful: ARIA disarms when a leg vanishes. max_positions rides
    the snapshot so overflow accounts can verdict peer fullness without
    sharing config. Read-only fascia — never mutates harness policy.
    """
    positions = []
    for b in brackets:
        entry = float(b["entry_ref"])
        stop = float(b["stop_price"])
        side = b["side"]
        mark = None
        if mark_fn is not None:
            try:
                mark = mark_fn(b["asset"])
            except Exception:
                mark = None
            try:
                mark = float(mark) if mark is not None else None
            except (TypeError, ValueError):
                mark = None
            if mark is not None and (mark != mark or mark <= 0):
                mark = None
        coh = b.get("coherence_at_entry", b.get("coherence"))
        try:
            coh_f = float(coh) if coh is not None else None
            if coh_f is not None and coh_f != coh_f:
                coh_f = None
        except (TypeError, ValueError):
            coh_f = None
        positions.append({
            "asset": b["asset"],
            "side": side,
            "entry_ref": entry,
            "stop_price": stop,
            "quantity": float(b["quantity"]),
            "risk_usd": b["risk_usd"],
            "opened_ts": b["opened_ts"],
            "be_armed": bool(b.get("be_armed")),
            "r_moved": _snapshot_r_moved(side, entry, stop, mark),
            # Evidence for PropTrendBridge big-bet gate (probe squat class).
            "coherence_at_entry": coh_f,
        })
    return {
        "ts": now,
        "account_id": account_id,
        "sleeve": sleeve,
        "max_positions": max_positions,
        "positions": positions,
    }


class Harness:
    def __init__(self, config: PropConfig):
        self.config = config
        root = config.state_root
        root.mkdir(parents=True, exist_ok=True)
        (root / "journal").mkdir(exist_ok=True)
        (root / "accounts" / "acct1").mkdir(parents=True, exist_ok=True)

        if getattr(config, "venue", "propr") == "mfp":
            # MFP venue seat — duck-typed surface; marks from venue quotes.
            # (Lost when capitalize-retreat rsync overwrote Propr-only main;
            # restores fp_live_ keys onto developers.myfundedperpetuals.com.)
            from .io.mfp_client import BASE_URL as _MFP_URL, MyFundedPerpsClient
            _mfp_url = (config.api_url if config.api_url != DEFAULT_API_URL
                        else _MFP_URL)
            self.client = MyFundedPerpsClient(
                api_key=config.api_key, base_url=_mfp_url,
                flatten_at_birth=bool(getattr(
                    config, "mfp_flatten_at_birth", True)),
                protective_tp=bool(getattr(
                    config, "mfp_protective_tp", True)))
        elif getattr(config, "venue", "propr") == "hyro":
            # Hyro venue seat (Bybit V5 wire on sim-bybit.hyro.trade) —
            # HMAC key+secret auth, duck-typed surface, venue-quote marks.
            from .io.hyro_client import BASE_URL as _HYRO_URL, HyroClient
            _hyro_url = (config.api_url if config.api_url != DEFAULT_API_URL
                         else _HYRO_URL)
            _lev_cap = float(getattr(config, "max_leverage_cap", 10.0))
            self.client = HyroClient(
                api_key=config.api_key, api_secret=config.api_secret,
                base_url=_hyro_url,
                leverage_cap=_lev_cap if _lev_cap > 0 else 10_000.0)
        else:
            self.client = ProprClient(api_key=config.api_key,
                                     base_url=config.api_url)
        self.client.setup(config.account_id or None)
        # Algedonic latch path lives BEFORE the drawdown brain — the brain
        # reads it at every update() so a LOCKED latch survives restarts.
        self.algedonic_path = root / "program" / "algedonic.json"
        self.drawdown = DrawdownBrain(
            root / "accounts" / "acct1" / "dd.json",
            floor_line=config.floor_line,
            floor_usd=config.internal_floor_usd,
            latch_path=self.algedonic_path,
            latch_enabled=config.algedonic_latch_enabled,
            anchor_path=(root / "accounts" / "acct1" / "floor_anchor.json"),
            anchor_buffer=float(getattr(
                config, "floor_anchor_buffer_usd", 25.0) or 0.0),
            anchor_enabled=bool(getattr(config, "floor_anchor_enabled", True)),
        )
        is_eval = config.profile == "evaluation"
        self.budget = BudgetBrain(
            root / "accounts" / "acct1" / "budget_day.json",
            hard_zero=config.hard_zero_headroom_usd,
            divisor=config.budget_divisor,
            floor_budget=(config.eval_daily_budget_usd if is_eval
                          else config.budget_floor_usd),
            r_base=config.r_base_usd,
            r_max=config.r_max_usd,
        )
        self.executor = ProprExecutor(config, self.client, self.budget, self.drawdown)
        self.journal = config.journal_path
        # Sleeve arbiter register (Governor 2026-12-05): flip lock + gambit
        # streak survive restarts; journal-tail memo feeds Rules 1/2/4.
        self.sleeve_arbiter = sar.SleeveArbiter(
            root / "program" / "sleeve_arbiter.json")
        # GIDEON P6 register (CEO-3 2026-12-06): own qualifying-loss
        # broadcasts, persisted so a 60-min quarantine survives restarts.
        # Peers read them off the shared book_view row at publish time.
        self._firm_loss_path = root / "program" / "firm_losses.json"
        _fl_raw = read_json(self._firm_loss_path, {})
        self._firm_loss_events: list[dict] = (
            [e for e in _fl_raw.get("events") if isinstance(e, dict)]
            if isinstance(_fl_raw, dict)
            and isinstance(_fl_raw.get("events"), list) else [])
        self._arb_tail_ts = 0.0
        self._arb_tail_cache: list[dict] = []
        self._arb_tail_off: int | None = None
        self._arb_tail_short_ts = 0.0
        self._resync_committed("boot")
        # H4 day-budget latch (SOL stack) — persists across ticks; clears
        # on UTC budget.roll. Kill OFF → path never arms.
        self.day_latch_path = root / "accounts" / "acct1" / "day_latch.json"
        self._day_latch = read_json(self.day_latch_path, {}) or {}
        _is_mfp = getattr(config, "venue", "propr") == "mfp"
        _tap_filter_fn = None
        if bool(getattr(config, "tap_mfp_market_filter_enabled", True)):
            if _is_mfp:
                _tap_filter_fn = mfp_is_supported_asset
            elif getattr(config, "venue", "propr") == "hyro":
                _tap_filter_fn = hyro_is_supported_asset
        _mfp_tap_filter = _tap_filter_fn
        self.tap = (SignalTap(root / "cursor.json", ttl_s=config.signal_ttl_s,
                              asset_class=config.asset_class,
                              families=(frozenset(f.strip() for f in
                                                  config.families.split(",")
                                                  if f.strip())
                                        or None),
                              # §7 S3: capital_block actionable when surplus
                              # on; risk_block always dropped. Unlabeled
                              # omit = legacy aria_exec (fail-open). v1 does
                              # NOT wait on KingdomView thesis_reserve.
                              capital_surplus_enabled=config.capital_surplus_enabled,
                              # Graph 7: sleeve-aware equity TTL (Monday RTH).
                              tradfi_ttl_s=config.tradfi_signal_ttl_s,
                              # ATS-102: turbo crypto toxic cohort only.
                              crypto_deny_enabled=config.crypto_deny_enabled,
                              crypto_deny_symbols=parse_crypto_deny_symbols(
                                  config.crypto_deny_symbols
                                  if config.crypto_deny_symbols else None),
                              # WS-A tap holes (a)/(b): deferred seen +
                              # TTL-aware prune; kills -> legacy inside tap.
                              seen_confirm_enabled=config.tap_seen_confirm_enabled,
                              ttl_prune_enabled=config.tap_ttl_prune_enabled,
                              # Army: longs-only hold seat / shorts on archer.
                              allow_sides=parse_allow_sides(
                                  getattr(self.config, "allow_sides", "")
                                  or ""),
                              # E0: forward arbiter meta when outbox has it.
                              tap_arbiter_meta_enabled=bool(getattr(
                                  config, "tap_arbiter_meta_enabled", True)),
                              # Hyro equity-perp carve-out (2026-12-06):
                              # outbox symbols exempt from the class drop.
                              class_allow=(frozenset(
                                  s.strip() for s in getattr(
                                      config, "tap_class_allow", ""
                                  ).split(",") if s.strip()) or None),
                              supported_asset_fn=_mfp_tap_filter)
                    if config.outbox_enabled else None)
        self.hl_marks = (None if _is_mfp else
                         HLMarkPlane(stale_s=config.hl_marks_stale_s)
                         if config.hl_marks_enabled else None)
        # Conveyor/A3 mark plane. MFP seats mark from venue quotes;
        # propr seats keep the HL reference plane.
        self.executor.mark_fn = seat_mark_fn(
            getattr(config, "venue", "propr"), self.hl_marks, self.client)
        self._mark_fn = self.executor.mark_fn
        # Harvest place-path scores (CEO P0): same cache as admission.
        self.executor._cascade_scores_fn = self._hl_cascade_scores
        # HL1 cascade sensor (2026-11-20): the dormant #37 observer plane
        # gains its tick cadence. Neutral telemetry only — would-veto /
        # would-abort registers for the 48h bake; zero actuation.
        self.hl_plane = (HLDataPlane(
            poll_s=config.hl_plane_poll_s,
            jump_frac=config.hl_plane_jump_frac)
            if (config.hl_plane_enabled
                and bool(getattr(config, "hl_cascade_enabled", True)))
            else None)
        self._hl_plane_ts = 0.0
        self._hl_scores: dict[str, dict] = {}
        self._hl_abort_ts: dict[str, float] = {}
        self._hl_err_ts = 0.0
        self._hl_live_logged = False
        # Venue-mark windowed z (MFP abort sense). Cap ≈ 3× window so
        # trend_z has sample room; oldest dropped. Fail-OPEN when thin.
        # E2: persist hist+phases+family cooloffs across boot (no amnesia).
        self._venue_mark_hist: dict[str, deque] = {}
        self._venue_trend_phases: dict[str, dict] = {}
        self._venue_family_cooloffs: dict[str, float] = {}
        self._venue_trend_abort_ts: dict[str, float] = {}
        self._venue_trend_persist_ts = 0.0
        self._mba_hold_ts: dict[str, float] = {}
        self._boot_venue_trend_state()
        self._next: dict[str, float] = {}
        self._boot_replay_event: dict | None = None
        # Tradfi owner hot-cursor (Graph 7): rewind once at construct so the
        # first poll rescans in-TTL xyz: rows. Crypto/all sleeves leave the
        # cursor alone (PROP_TAP_BOOT_REPLAY=0 kills even tradfi).
        # WS-A hole (c): PROP_ARM_BOOT_REPLAY defaults 0 — no cursor rewind
        # unless explicitly armed (rewind re-fires pending-unresolved rows).
        if (self.tap is not None and config.tap_boot_replay
                and bool(getattr(config, "arm_boot_replay", False))
                and config.asset_class == "tradfi"):
            self._boot_replay_event = self.tap.arm_boot_replay()
        # M4' post-loss cooloff state (harness-owned; executor untouched —
        # WS-B boundary). Latches armed at reconcile close accounting,
        # consulted at admission.
        self._post_loss_path = (root / "accounts" / "acct1"
                                / "post_loss_cooloff.json")
        self._post_loss_latches = read_json(self._post_loss_path, {}) or {}
        # Cross-sleeve conflict telemetry throttle map (book_view).
        self._book_view_last: dict[str, float] = {}
        # Veto-materiality suppression transition set (journal on change
        # only — the artifact is rebuilt every tick).
        self._veto_suppressed_last: set[str] = set()
        # Algedonic latch enforcement: one journal line per distinct
        # suppressed computed-band per boot (the latch holds every tick;
        # the journal should not).
        self._algedonic_enforce_logged: set[str] = set()
        self._m8_unknown_ts = 0.0
        self._formation_brake_ts = 0.0
        self._anti_lock_warn_ts = 0.0

    def _due(self, name: str, every: float) -> bool:
        now = time.time()
        if now >= self._next.get(name, 0.0):
            self._next[name] = now + every
            return True
        return False


    def _offense_state_now(self) -> dict:
        """HB-shaped state for offense gates (no I/O beyond in-memory).

        Prefer published heartbeat state when present; else build from
        drawdown/budget/cooloff planes. Fail-open empty dict on fault.
        """
        try:
            hb = read_json(self.config.state_root / "heartbeat.json", {}) or {}
            st = hb.get("state")
            if isinstance(st, dict) and not st.get("error"):
                return st
        except Exception:
            pass
        try:
            dd = self.drawdown.snapshot or {}
            bs = self.budget.state.__dict__ if self.budget.state else {}
            soft = getattr(self.drawdown, "floor_usd", None)
            if soft is None:
                soft = getattr(self.config, "internal_floor_usd", 150.0)
            now = time.time()
            plc_n = sum(
                1 for v in (self._post_loss_latches or {}).values()
                if isinstance(v, dict) and v.get("armed")
                and float(v.get("expires_at") or 0) > now)
            twin_assets = []
            if (bool(getattr(self.config, "book_view_enabled", True))
                    and getattr(self.config, "book_view_artifact", None)):
                try:
                    view = self._filter_book_view(
                        read_json(self.config.book_view_artifact, {}) or {})
                    if hasattr(bv, "company_overlap"):
                        company = bv.company_overlap(
                            view, str(self.client.account_id or "acct1"), now)
                        twin_assets = [
                            r.get("asset") for r in (company.get("twin") or [])
                            if isinstance(r, dict)]
                except Exception:
                    twin_assets = []
            return ofs.build_hb_state(
                band=dd.get("band"),
                headroom=dd.get("headroom") if dd.get("headroom") is not None
                else getattr(self.drawdown, "headroom", None),
                soft_box=soft,
                day_realized=bs.get("realized"),
                day_budget=bs.get("budget"),
                committed=bs.get("committed"),
                loss_latches_armed=plc_n,
                twin_assets=twin_assets,
                cooloff_post_loss={
                    k: True for k, v in (self._post_loss_latches or {}).items()
                    if isinstance(v, dict) and v.get("armed")
                    and float(v.get("expires_at") or 0) > now},
                equity=dd.get("equity"),
            )
        except Exception:
            return {}

    def _mba_learn_enabled(self) -> bool:
        return bool(getattr(self.config, "mixed_book_learn_enabled", True))

    def _mba_learn_stamp(self, mv: dict) -> None:
        """Decide→journal episode for the learn loop. Fail-OPEN; never blocks."""
        if not self._mba_learn_enabled() or not isinstance(mv, dict):
            return
        try:
            ep = {
                "ts": time.time(),
                "family": mv.get("family"),
                "verdict": mv.get("verdict"),
                "kappa": mv.get("kappa"),
                "delta": mv.get("delta"),
                "d_buy": mv.get("d_buy"),
                "d_sell": mv.get("d_sell"),
                "weak_side": mv.get("weak_side"),
                "strong_side": mv.get("strong_side"),
                "weak_legs": list(mv.get("weak_legs") or []),
                "strong_legs": list(mv.get("strong_legs") or []),
                "strong_rung_tier": mv.get("strong_rung_tier"),
                "weak_rung_tier": mv.get("weak_rung_tier"),
                "account_rung": mv.get("account_rung"),
                "pending": True,
            }
            path = self.config.state_root / "mixed_book_learn_episodes.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a") as fh:
                fh.write(json.dumps(ep, default=str) + "\n")
            append_event(self.journal, {
                "type": "mixed_book_learn_episode", **{
                    k: ep[k] for k in (
                        "family", "verdict", "kappa", "delta",
                        "strong_rung_tier", "weak_rung_tier")
                    if ep.get(k) is not None}})
        except Exception as exc:
            append_event(self.journal, {
                "type": "mixed_book_learn_stamp_error",
                "error": str(exc)[:160]})

    def _mba_learn_on_close(self, bracket: dict) -> None:
        """Grade pending episodes when a weak/strong leg settles. Fail-OPEN."""
        if not self._mba_learn_enabled() or not isinstance(bracket, dict):
            return
        try:
            closed_sid = bracket.get("semantic_id")
            closed_asset = str(bracket.get("asset") or "")
            fam = bracket.get("family") or (
                family_of(closed_asset) if closed_asset else None)
            realized = bracket.get("realized_pnl_final")
            if fam is None or realized is None:
                return
            ep_path = self.config.state_root / "mixed_book_learn_episodes.jsonl"
            if not ep_path.is_file():
                return
            grades_path = self.config.state_root / "mixed_book_learn_grades.jsonl"
            art_path = self.config.state_root / "mixed_book_learn.json"
            open_legs = []
            try:
                reg = read_json(
                    self.config.state_root / "accounts" / "acct1"
                    / "registry.json", {}) or {}
                open_legs = [
                    b for b in (reg.get("brackets") or [])
                    if b.get("status") == "open"]
            except Exception:
                open_legs = []
            # Map open semantic_id → rough mark PnL proxy (uPnL) for strong.
            upnl = {}
            for b in open_legs:
                sid = b.get("semantic_id")
                if not sid:
                    continue
                u = b.get("unrealized_pnl")
                if u is None:
                    u = b.get("upnl")
                try:
                    upnl[sid] = float(u)
                except (TypeError, ValueError):
                    pass
            kept: list[str] = []
            graded_n = 0
            for line in open(ep_path, errors="ignore"):
                line = line.strip()
                if not line:
                    continue
                try:
                    ep = json.loads(line)
                except Exception:
                    kept.append(line)
                    continue
                if not ep.get("pending"):
                    kept.append(line)
                    continue
                if str(ep.get("family") or "") != str(fam):
                    kept.append(line)
                    continue
                weak_legs = list(ep.get("weak_legs") or [])
                strong_legs = list(ep.get("strong_legs") or [])
                is_weak = closed_sid in weak_legs
                is_strong = closed_sid in strong_legs
                if not is_weak and not is_strong:
                    kept.append(line)
                    continue
                weak_pnl = float(realized) if is_weak else None
                strong_pnl = float(realized) if is_strong else None
                if weak_pnl is None and strong_legs:
                    # Prefer open strong uPnL sum when weak just closed.
                    sp = 0.0
                    n_sp = 0
                    for sid in strong_legs:
                        if sid in upnl:
                            sp += upnl[sid]
                            n_sp += 1
                    if n_sp:
                        strong_pnl = sp
                if strong_pnl is None and weak_legs and is_strong:
                    # Strong closed first — leave pending for weak settle.
                    kept.append(line)
                    continue
                # HOLD +positive realized is a win, not a whipsaw
                # (2026-12-01). Only adverse closes feed whipsaw_cost.
                _wc = None
                if ep.get("verdict") == mba.HOLD:
                    try:
                        _r = float(realized)
                    except (TypeError, ValueError):
                        _r = 0.0
                    if _r < 0:
                        _wc = abs(_r)
                g = mbl.grade_episode(
                    ep, strong_pnl=strong_pnl, weak_pnl=weak_pnl,
                    whipsaw_cost=_wc)
                g["ts"] = time.time()
                g["family"] = fam
                g["closed_sid"] = closed_sid
                with open(grades_path, "a") as fh:
                    fh.write(json.dumps(g, default=str) + "\n")
                graded_n += 1
                ep["pending"] = False
                ep["graded_ts"] = g["ts"]
                kept.append(json.dumps(ep, default=str))
                append_event(self.journal, {
                    "type": "mixed_book_learn_graded",
                    "family": fam, "label": g.get("label"),
                    "score": g.get("score"), "verdict": g.get("verdict")})
            if graded_n:
                ep_path.write_text(
                    "\n".join(kept) + ("\n" if kept else ""))
                grades: list[dict] = []
                if grades_path.is_file():
                    for line in open(grades_path, errors="ignore"):
                        try:
                            grades.append(json.loads(line))
                        except Exception:
                            continue
                art = mbl.build_artifact(
                    grades,
                    k=float(getattr(
                        self.config, "mixed_book_learn_k", 20.0) or 20.0))
                atomic_write_json(art_path, art)
                append_event(self.journal, {
                    "type": "mixed_book_learn_artifact",
                    "n": art.get("n"),
                    "delta_min": art.get("delta_min"),
                    "kappa_min": art.get("kappa_min")})
        except Exception as exc:
            append_event(self.journal, {
                "type": "mixed_book_learn_close_error",
                "error": str(exc)[:160]})

    def _day_latched(self) -> bool:
        if not bool(getattr(self.config, "day_budget_latch_enabled", True)):
            return False
        latch = self._day_latch or {}
        if not latch.get("latched"):
            return False
        day = latch.get("day")
        if self.budget.state and day and day != self.budget.state.day:
            return False  # stale pre-roll residue; clear path owns write
        return True

    def _arm_day_latch(self, reason: str, **extra) -> bool:
        """Persist H4 latch for the current UTC day. True if newly armed."""
        if not bool(getattr(self.config, "day_budget_latch_enabled", True)):
            return False
        day = (self.budget.state.day if self.budget.state
               else self.budget.utc_day())
        if self._day_latch.get("latched") and self._day_latch.get("day") == day:
            return False
        self._day_latch = {
            "latched": True, "day": day, "reason": reason,
            "armed_at": time.time(), **extra,
        }
        atomic_write_json(self.day_latch_path, self._day_latch)
        append_event(self.journal, {
            "type": "day_budget_latched", "day": day, "reason": reason,
            **{k: v for k, v in extra.items() if v is not None},
        })
        return True

    def _clear_day_latch(self, why: str = "budget_roll") -> None:
        if not self._day_latch.get("latched"):
            self._day_latch = {}
            return
        prev = dict(self._day_latch)
        self._day_latch = {}
        atomic_write_json(self.day_latch_path, self._day_latch)
        append_event(self.journal, {
            "type": "day_budget_latch_cleared", "why": why,
            "prev_reason": prev.get("reason"), "prev_day": prev.get("day"),
        })

    def _resync_committed(self, why: str) -> None:
        """Snap budget.committed to Σ open-bracket (risk − released).

        Phantom-committed leak (2026-11-24 quant audit): intraday release
        paths drift (reload re-commits while decrementing risk_released —
        close then under-releases), pinning remaining at ~0 with ZERO open
        brackets (stock committed=$200=$budget; archer2 $150=$150). The
        day roll has the mirror-image leak: roll() zeroes committed while
        open brackets survive midnight, inflating remaining. Both fixed by
        re-deriving from the registry at boot and post-roll — both are
        quiescent points in the tick loop (no in-flight placement).
        Fail-open: any fault journals committed_resync_failed, no raise.
        Kill PROP_COMMITTED_RESYNC=0 → legacy drift bit-for-bit."""
        if not bool(getattr(self.config, "committed_resync_enabled", True)):
            return
        if self.budget.state is None:
            return
        try:
            reg = read_json(self.executor.registry_path,
                            {"brackets": []}) or {}
            total = 0.0
            for b in reg.get("brackets") or []:
                if not isinstance(b, dict) or b.get("status") != "open":
                    continue
                total += max(0.0, float(b.get("risk_usd") or 0.0)
                             - float(b.get("risk_released") or 0.0))
            drift = float(self.budget.state.committed) - total
            if abs(drift) <= 0.01:
                return
            before = float(self.budget.state.committed)
            self.budget.state.committed = total
            self.budget.state.ts = time.time()
            atomic_write_json(self.budget.path, asdict(self.budget.state))
            append_event(self.journal, {
                "type": "committed_resync", "why": why,
                "committed_before": round(before, 2),
                "committed_after": round(total, 2),
                "drift": round(drift, 2),
            })
        except Exception as exc:
            append_event(self.journal, {
                "type": "committed_resync_failed", "why": why,
                "error": str(exc)[:200]})

    def equity_poll(self) -> None:
        equity = float(self.client.get_equity())
        state, transition = self.drawdown.update(equity)
        # Daily floor anchor roll (2026-11-24): first poll of the UTC day
        # pinned the day-start equity the firm's 3% line resets off.
        anch = self.drawdown.last_anchor_roll
        if anch is not None:
            self.drawdown.last_anchor_roll = None
            append_event(self.journal, {
                "type": "floor_anchor_rolled", "day": anch["day"],
                "anchor_equity": anch["equity"],
                "floor_eff": getattr(state, "floor_eff", None),
                "floor_static": self.config.floor_line,
            })
        # Algedonic latch enforcement telemetry: the latch held the sleeve at
        # a terminal band against a healthier fresh recompute — one line per
        # distinct computed band per boot.
        enf = self.drawdown.last_latch_enforcement
        if enf and enf["computed_band"] not in self._algedonic_enforce_logged:
            self._algedonic_enforce_logged.add(enf["computed_band"])
            append_event(self.journal, {
                "type": "algedonic_latch_enforced",
                "computed_band": enf["computed_band"],
                "latched_band": enf["latched_band"],
                "equity": equity,
            })
        append_event(self.journal, {
            "type": "equity", "equity": equity, "headroom": state.headroom,
            "band": state.band, "transition": transition,
        })
        # R_GREEN_LOCK (2026-12-01): green-day giveback → probe-only latch.
        try:
            if (bool(getattr(self.config, "r_green_lock_enabled", True))
                    and self.budget.state is not None
                    and not self._day_latched()):
                open_upnl = 0.0
                for b in self.executor.open_brackets():
                    u = b.get("last_upnl")
                    try:
                        if u is not None:
                            open_upnl += float(u)
                    except (TypeError, ValueError):
                        pass
                st = getattr(self, "_r_green_state", None)
                if not isinstance(st, dict):
                    st = {}
                    self._r_green_state = st
                _rg = prung.r_green_lock_verdict(
                    enabled=True,
                    day_budget=self.budget.state.budget,
                    day_realized=self.budget.state.realized,
                    open_upnl=open_upnl,
                    state=st,
                    peak_arm_mult=float(getattr(
                        self.config, "r_green_lock_peak_mult", 1.5) or 1.5),
                    giveback_frac=float(getattr(
                        self.config, "r_green_lock_giveback", 0.60) or 0.60))
                if _rg is not None:
                    self._arm_day_latch(
                        prung.R_GREEN_LOCK,
                        day_peak_pnl=_rg.get("day_peak_pnl"),
                        live_pnl=_rg.get("live_pnl"),
                        giveback_frac=_rg.get("giveback_frac"))
                    append_event(self.journal, {
                        "type": "r_green_lock_armed", **_rg})
        except Exception as _rg_exc:
            append_event(self.journal, {
                "type": "r_green_lock_error",
                "error": str(_rg_exc)[:160]})
        if state.band in ("LOCKED", "BREACHED") or state.breached:
            if not read_json(self.algedonic_path):
                _feff = getattr(state, "floor_eff", None)
                atomic_write_json(self.algedonic_path, {
                    "latched_at": time.time(), "band": state.band,
                    "equity": equity, "clears": "governor-only",
                    # Daily-anchor keying (2026-11-24): a latch tripped on
                    # the anchored (daily) line expires with the firm's
                    # 00:00 UTC window; the absolute static floor stays
                    # Governor-only. Legacy latches (no line/day) honor
                    # forever, bit-for-bit.
                    "day": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    "line": ("daily" if (_feff is not None
                                         and _feff > self.config.floor_line)
                             else "absolute"),
                })
                append_event(self.journal, {
                    "type": "algedonic_latch", "band": state.band, "equity": equity,
                })
                # S0 2026-12-01: polarity was inverted — default
                # disable_flattens=False never flattened LOCKED/BREACHED;
                # PROP_DISABLE_FLATTENS=1 wrongly *enabled* flatten.
                if not self.config.disable_flattens:
                    self.executor.flatten_all(f"algedonic {state.band}")

    def reconcile(self) -> None:
        positions_list = self.client.get_positions(status="open")
        positions = {p["asset"] for p in positions_list}
        by_asset = {p["asset"]: p for p in positions_list}
        reg_path = self.executor.registry_path
        reg = read_json(reg_path, {"brackets": []})
        changed = False
        # Jellyfish vacuum (2026-12-01): bare take_limit + flat-market
        # resting legs ate the max-resting-orders budget (19/6 → storms).
        try:
            self.executor.sweep_mfp_orphan_openers(positions)
        except Exception as _sw_exc:
            append_event(self.journal, {
                "type": "mfp_orphan_opener_sweep_error",
                "error": str(_sw_exc)[:160]})
        # Trim grandfather TP ladders down to mfp_tp_rungs (1 SL + ≤N TP).
        if (str(getattr(self.config, "venue", "propr") or "").lower() == "mfp"
                and bool(getattr(self.config, "mfp_tp_rung_trim_enabled",
                                 True))):
            _max_tp = int(getattr(self.config, "mfp_tp_rungs", 1) or 0)
            if _max_tp > 0:
                for _asset in list(positions):
                    _br = next(
                        (b for b in reg.get("brackets", [])
                         if b.get("status") == "open"
                         and b.get("asset") == _asset),
                        {"asset": _asset, "side": (
                            by_asset.get(_asset) or {}).get(
                            "positionSide") or "buy",
                         "semantic_id": f"trim-{_asset}"})
                    try:
                        self.executor.trim_mfp_tp_rungs(_br, _max_tp)
                    except Exception as _tr_exc:
                        append_event(self.journal, {
                            "type": "mfp_tp_rung_trim_error",
                            "asset": _asset,
                            "error": str(_tr_exc)[:160]})
        # Basket TP (2026-12-01): correlated same-side cluster giveback
        # → close all legs via act_backoff seam. Once per reconcile.
        if bool(getattr(self.config, "harvest_basket_tp_enabled", True)):
            try:
                _open_now = [
                    b for b in reg.get("brackets", [])
                    if b.get("status") == "open"]
                _bst = getattr(self, "_basket_tp_state", None)
                if not isinstance(_bst, dict):
                    _bst = {}
                    self._basket_tp_state = _bst
                for _bv in hbt.harvest_basket_verdict(
                        True, _open_now, state=_bst,
                        giveback_frac=float(getattr(
                            self.config, "harvest_basket_giveback", 0.65)
                            or 0.65),
                        min_peak_r=float(getattr(
                            self.config, "harvest_basket_min_peak_r", 1.0)
                            or 1.0),
                        min_legs=int(getattr(
                            self.config, "harvest_basket_min_legs", 2) or 2)):
                    for _sid, _asset in zip(
                            _bv.get("semantic_ids") or [],
                            _bv.get("assets") or []):
                        if not self.executor.basket_close_allowed(_sid):
                            continue
                        try:
                            self.client.close_position(_asset)
                            self.executor.note_basket_close_success(_sid)
                            append_event(self.journal, {
                                "type": "harvest_basket_tp",
                                "semantic_id": _sid, "asset": _asset,
                                **{k: _bv[k] for k in (
                                    "basket_key", "family", "side",
                                    "n_legs", "peak_r", "upnl_r",
                                    "giveback_frac", "threshold_r")
                                   if k in _bv}})
                            changed = True
                        except Exception as _bexc:
                            self.executor.note_basket_close_error(
                                _bexc, _sid)
                            append_event(self.journal, {
                                "type": "harvest_basket_tp_error",
                                "semantic_id": _sid, "asset": _asset,
                                "error": str(_bexc)[:160]})
            except Exception as _basket_exc:
                append_event(self.journal, {
                    "type": "harvest_basket_tp_loop_error",
                    "error": str(_basket_exc)[:160]})
        for bracket in reg["brackets"]:
            if bracket.get("status") != "open":
                continue
            if bracket["asset"] in positions:
                if bracket.get("absence_count"):
                    bracket["absence_count"] = 0
                    changed = True
                pos = by_asset.get(bracket["asset"])
                # Dust release (2026-11-22 ANT zombie): venue position
                # present but below the lot quantum — the amend loop can
                # never resize it (round_qty → 0 → stop_arbiter_failed
                # storm every tick) and the absence counter never fires
                # because the position still exists. Release the row with
                # close accounting; the dust stays at the venue. Kill
                # PROP_DUST_RELEASE=0 → legacy (storm returns).
                if (isinstance(pos, dict)
                        and bool(getattr(
                            self.config, "dust_release_enabled", True))
                        and bk.is_dust_position(
                            bracket["asset"], pos.get("quantity"))):
                    bracket["status"] = "closed_dust"
                    bracket["closed_ts"] = time.time()
                    final_pnl = None
                    fees_seen = False
                    try:
                        close_trades = self.client.get_trades(
                            base=bracket["asset"])
                        final_pnl, fees_seen = ls.close_pnl_net_from_trades(
                            close_trades,
                            float(bracket.get("opened_ts", 0.0)))
                    except Exception:
                        pass
                    ls.stamp_close_outcome(
                        bracket,
                        family=(None if bracket.get("family")
                                else family_of(bracket["asset"])),
                        realized_pnl_final=final_pnl,
                        coherence_at_entry=bracket.get(
                            "coherence_at_entry", bracket.get("coherence")),
                        realized_pnl_source=(
                            ("trades_net" if fees_seen else "trades_gross")
                            if final_pnl is not None else None),
                        account_id=str(getattr(
                            self.client, "account_id", "") or "") or None,
                    )
                    append_event(self.journal, {
                        "type": "reconcile_closed_dust",
                        "semantic_id": bracket["semantic_id"],
                        "asset": bracket.get("asset"),
                        "venue_qty": str(pos.get("quantity")),
                        "realized_pnl_final": final_pnl,
                    })
                    changed = True
                    continue
                # Stamp uPnL for co-move underwater-flip shadow (book truth).
                # MFP often posts unrealizedPnl="0" — derive from mark×qty
                # so flip_predicate / mixed_book kappa_pnl stay alive.
                if isinstance(pos, dict):
                    try:
                        upnl = float(pos.get("unrealizedPnl"))
                    except (TypeError, ValueError):
                        upnl = None
                    if (str(getattr(self.config, "venue", "propr")
                            or "").lower() == "mfp"
                            and (upnl is None or upnl == 0.0)):
                        try:
                            _mfn = getattr(self, "_mark_fn", None) or getattr(
                                self.executor, "mark_fn", None)
                            _mk = _mfn(bracket["asset"]) if callable(_mfn) else None
                            _en = float(bracket.get("entry_ref"))
                            _qty = float(pos.get("quantity") or 0)
                            if (_mk is not None and _en > 0 and _qty > 0
                                    and bracket.get("side") in (
                                        "buy", "long", "sell", "short")):
                                if bracket.get("side") in ("buy", "long"):
                                    upnl = (_mk - _en) * _qty
                                else:
                                    upnl = (_en - _mk) * _qty
                        except Exception:
                            pass
                    if upnl is not None and upnl == upnl:
                        prev = bracket.get("last_upnl")
                        bracket["last_upnl"] = upnl
                        if upnl < 0:
                            if not bracket.get("upnl_negative_since"):
                                bracket["upnl_negative_since"] = time.time()
                                changed = True
                        elif bracket.get("upnl_negative_since") is not None:
                            bracket.pop("upnl_negative_since", None)
                            changed = True
                        if prev != upnl:
                            changed = True
                # W2a (2026-12-02): rebase entry_ref from venue BEFORE
                # sync_bracket_size so tick-1 partial/TP1 fills cannot stamp
                # risk_released > 0 and starve birth rebase (ft_crypto ETH
                # phantom-MFE cascade). Kill PROP_REBASE_BEFORE_SYNC=0 → legacy.
                _rebase_pre = bool(getattr(
                    self.config, "rebase_before_sync_enabled", True))
                if (_rebase_pre and self.config.profile == "evaluation"
                        and isinstance(pos, dict)
                        and self.executor.rebase_entry_from_venue(
                            bracket, pos)):
                    changed = True
                trades_realized = None
                if self.config.protection_resize_enabled and isinstance(pos, dict):
                    # TP partial PnL often lives on trades, not open
                    # position.realizedPnl — feed bank_protect honestly.
                    try:
                        trades_realized = ls.close_pnl_from_trades(
                            self.client.get_trades(base=bracket["asset"]),
                            float(bracket.get("opened_ts", 0.0) or 0.0))
                    except Exception:
                        trades_realized = None
                    if self.executor.sync_bracket_size(
                            bracket, pos, trades_realized=trades_realized):
                        changed = True
                    # A4: one position = one stop — cancel stale stop twins.
                    self.executor.sweep_stop_twins(bracket)
                if self.config.profile == "evaluation":
                    # Venue fill owns R math — rebase signal entry_ref
                    # before BE/trail/MFE (BTC #2: 74507 signal vs 75190
                    # fill → false +2.6R birth trail → −$4.21).
                    if (not _rebase_pre and isinstance(pos, dict)
                            and self.executor.rebase_entry_from_venue(
                                bracket, pos)):
                        changed = True
                    # Stop arbiter (Build 1): the six stop writers below
                    # VOTE their floors inside this window; the flush after
                    # the last stage fires at most ONE venue resize per
                    # position per tick. Kill OFF → writers resize inline,
                    # legacy bit-for-bit.
                    self.executor.begin_stop_tick(bracket)
                    # Bank protect first when partials OR residual/MFE
                    # criteria met (Dayo 75% @ ~$20 — bank never returns;
                    # GOLD 4.62R latch-only when already past entry).
                    if self.executor.protect_realized_bank(bracket, pos):
                        changed = True
                    if self.executor.arm_breakeven(bracket, pos):
                        changed = True
                    # FIX-MARK-MFE: MFP seats set hl_marks=None and mark
                    # via executor.mark_fn (venue quotes). Gating the whole
                    # peel/lock/retreat plane on hl_marks left every MFP
                    # open with mfe_peak_r=None (polymath 2026-12-01).
                    if isinstance(pos, dict):
                        mark = None
                        _mfn = getattr(self, "_mark_fn", None) or getattr(
                            self.executor, "mark_fn", None)
                        if callable(_mfn):
                            try:
                                mark = _mfn(bracket["asset"])
                            except Exception:
                                mark = None
                        if mark is None and self.hl_marks is not None:
                            try:
                                mark = self.hl_marks.mark(bracket["asset"])
                            except Exception:
                                mark = None
                    else:
                        mark = None
                    if mark is not None and isinstance(pos, dict):
                        # Excursion trackers first: peak + trough accrue on
                        # every mark so the close journal is never blind.
                        if self.executor.track_excursions(bracket, mark):
                            changed = True
                        # Rebound cycles accrue beside the excursions so
                        # the close journal sees defended-level evidence.
                        if self.executor.track_rebound(bracket, mark):
                            changed = True
                        # W3 MAE de-risk: deep-underwater then recovered to
                        # halfway-to-TP1 → bank half, stop to fee+BE. One
                        # shot; before the BE/trail writers so the resized
                        # residual is what they guard this tick.
                        if self.executor.mae_derisk_bracket(
                                bracket, pos, mark):
                            changed = True
                        # H1: mark-plane BE before trail (GOLD/uPnL-dark).
                        # Shared mfe_peak_r ≥ eval_be_arm_r (~0.5) floor.
                        if self.executor.arm_breakeven_from_mark(
                                bracket, pos, mark):
                            changed = True
                        _ofs_state = self._offense_state_now()
                        if self.executor.trail_bracket(
                                bracket, pos, mark, state=_ofs_state):
                            changed = True
                        elif self.executor.heal_be_armed_stamp(bracket):
                            changed = True
                        # Offense R-rung qty partial (ATS-197) — banks Mid
                        # before giveback; sticky-apex gated. Does not edit
                        # Bank-MFE peak/partial stop writers.
                        if self.executor.harvest_offense_partial(
                                bracket, pos, state=_ofs_state):
                            changed = True
                        # Prop MFE sharpen AFTER trail/BE (peak→floor stop).
                        peak_before = bracket.get("mfe_peak_r")
                        if self.executor.sharpen_mfe_bracket(
                                bracket, pos, mark):
                            changed = True
                        elif bracket.get("mfe_peak_r") != peak_before:
                            changed = True  # peak ratchet only
                        # Live-USD peak lock AFTER trail/BE/sharpen —
                        # birth-R peak is quantity-blind; the venue uPnL
                        # plane catches reload-grown runners (LTC class).
                        if self.executor.lock_live_peak(
                                bracket, pos, mark):
                            changed = True
                        # C2: seed-plane MFE ratchet + TP1 first-touch —
                        # thesis-proof telemetry, NEVER moves a stop.
                        _seed_was = bracket.get("seed_tp1_reached")
                        if ep.ratchet_seed_mfe(bracket, mark):
                            changed = True
                        if not _seed_was and bracket.get("seed_tp1_reached"):
                            append_event(self.journal, {
                                "type": "seed_tp1_reached",
                                "semantic_id": bracket["semantic_id"],
                                "asset": bracket["asset"],
                                "seed_mfe_r": bracket.get("seed_mfe_r")})
                        # Pyramid/scalper harvest on banked runner (retouch).
                        if self.executor.harvest_runner_bank_floor(
                                bracket, pos, mark):
                            changed = True
                        # Weak-Mid scratch LAST of the floor voters: aged
                        # never-proved stalls exit ~breakeven on the next
                        # pivot retest (CBRS dead-zone class, LIVE).
                        if self.executor.weak_mid_scratch(
                                bracket, pos, mark):
                            changed = True
                    # Arbiter flush: tightest voted floor wins; dust epsilon
                    # vs the last issued floor gates the single venue call.
                    if self.executor.flush_stop_arbiter(bracket, pos):
                        changed = True
                # HL3 would-abort register — LIVE on all venues when the
                # cascade plane is up (2026-12-01 cascade-live-on-MFP).
                # xyz: assets miss the lookup → None (fail-OPEN); crypto
                # on mfp_crypto gets the same abort sense as Propr.
                # Venue-mark trend z still runs below as MFP add-on.
                if self.hl_plane is not None:
                    _hlab = hlc.abort_check(
                        hlc.asset_lookup(self._hl_cascade_scores(),
                                         bracket.get("asset")),
                        bracket.get("side"),
                        threshold=float(getattr(
                            self.config, "hl_cascade_abort_score", 0.75)
                            or 0.75))
                    if _hlab is not None:
                        _ab_key = f"{bracket.get('asset')}:{_hlab['dir']}"
                        _ab_now = time.time()
                        if (_ab_now - self._hl_abort_ts.get(_ab_key, 0.0)
                                >= 300.0):
                            self._hl_abort_ts[_ab_key] = _ab_now
                            append_event(self.journal, {
                                "type": "hl_would_abort",
                                "semantic_id": bracket.get("semantic_id"),
                                "asset": bracket.get("asset"),
                                "side": bracket.get("side"),
                                "mfe_peak_r": bracket.get("mfe_peak_r"),
                                "risk_usd": bracket.get("risk_usd"),
                                **_hlab})
                # Venue-mark windowed trend z (MFP abort/retreat sense).
                # Kill PROP_VENUE_TREND_Z=0 → dark. PROP_VENUE_TREND_ABORT=0
                # → journal would-abort only (HL1 bake idiom).
                if bool(getattr(
                        self.config, "venue_trend_z_enabled", True)):
                    try:
                        _vmark = None
                        _vmfn = getattr(self, "_mark_fn", None) or getattr(
                            self.executor, "mark_fn", None)
                        if callable(_vmfn):
                            try:
                                _vmark = _vmfn(bracket["asset"])
                            except Exception:
                                _vmark = None
                        if _vmark is None and self.hl_marks is not None:
                            _vmark = self.hl_marks.mark(bracket["asset"])
                        if _vmark is None and isinstance(pos, dict):
                            _vmark = self._venue_mark_from_pos(pos)
                        if _vmark is not None:
                            self._push_venue_mark(
                                bracket["asset"], _vmark)
                        _v_now = time.time()
                        _v_aft = float(getattr(
                            self.config, "venue_trend_aftermath_s", 600.0)
                            or 600.0)
                        _v_stale = min(120.0, _v_aft) if _v_aft > 0 else 120.0
                        _vrow = self._venue_trend_row(
                            bracket["asset"], now=_v_now, max_age_s=_v_stale)
                        _vph = self._trend_phase_for(
                            bracket["asset"], now=_v_now)
                        _vab = vtz.abort_check(
                            _vrow, bracket.get("side"),
                            threshold=float(getattr(
                                self.config, "venue_trend_abort_score",
                                0.75) or 0.75))
                        # E2: TRIGGER = would_* only (Case A first-tick);
                        # EXPANSION+ arms real abort. Lifecycle OFF = legacy.
                        # Lever 3: TRIGGER escalates to real abort when leg is
                        # already deep underwater (mae <= floor) and unproven,
                        # so E2 owns the close + arms EXHAUSTION/refractory
                        # instead of withholding into a late coh_retreat cut.
                        _life_on = bool(getattr(
                            self.config,
                            "venue_trend_lifecycle_enabled", True))
                        _life_act = _life_on and bool(getattr(
                            self.config,
                            "venue_trend_lifecycle_actuate", True))
                        if (_vab is not None and _life_act
                                and not vtz.abort_armed(_vph, _life_on)):
                            _t_mae_raw = getattr(
                                self.config, "venue_trend_trigger_mae_r",
                                vtz.DEFAULT_TRIGGER_MAE_R)
                            _t_mfe_raw = getattr(
                                self.config,
                                "venue_trend_trigger_mfe_weak_max",
                                vtz.DEFAULT_TRIGGER_MFE_WEAK_MAX)
                            if vtz.trigger_mae_abort_armed(
                                    _vph, bracket,
                                    enabled=bool(getattr(
                                        self.config,
                                        "venue_trend_trigger_mae_abort_enabled",
                                        True)),
                                    mae_floor_r=(
                                        vtz.DEFAULT_TRIGGER_MAE_R
                                        if _t_mae_raw is None
                                        else float(_t_mae_raw)),
                                    mfe_weak_max=(
                                        vtz.DEFAULT_TRIGGER_MFE_WEAK_MAX
                                        if _t_mfe_raw is None
                                        else float(_t_mfe_raw))):
                                _vab = {
                                    **_vab,
                                    "arm_phase": vtz.PHASE_TRIGGER,
                                    "trigger_mae_escalated": True,
                                    "mae_trough_r": bracket.get(
                                        "mae_trough_r"),
                                    "mfe_peak_r": bracket.get("mfe_peak_r"),
                                }
                                _vab_shadow = None
                            else:
                                _vab_shadow = dict(_vab)
                                _vab_shadow["phase"] = (
                                    (_vph or {}).get("phase")
                                    or vtz.PHASE_TRIGGER)
                                _vab = None  # TRIGGER: no act
                        else:
                            _vab_shadow = None
                    except Exception:
                        _vab = None
                        _vab_shadow = None
                        _vph = None
                    _vab_journal = _vab or _vab_shadow
                    if _vab_journal is not None:
                        _vab_key = (
                            f"{bracket.get('asset')}:"
                            f"{_vab_journal['dir']}")
                        _vab_now = time.time()
                        if (_vab_now - self._venue_trend_abort_ts.get(
                                _vab_key, 0.0) >= 300.0):
                            self._venue_trend_abort_ts[_vab_key] = _vab_now
                            append_event(self.journal, {
                                "type": "venue_trend_would_abort",
                                "semantic_id": bracket.get(
                                    "semantic_id"),
                                "asset": bracket.get("asset"),
                                "side": bracket.get("side"),
                                "mfe_peak_r": bracket.get("mfe_peak_r"),
                                "risk_usd": bracket.get("risk_usd"),
                                "phase": ((_vph or {}).get("phase")
                                          if _vph else None),
                                **_vab_journal})
                        if (_vab is not None and bool(getattr(
                                self.config,
                                "venue_trend_abort_enabled", True))):
                            try:
                                self.client.close_position(
                                    bracket["asset"])
                                # Fear enacted → EXHAUSTION + family cooloff
                                _post = self._trend_phase_for(
                                    bracket["asset"], committed=True,
                                    now=_vab_now)
                                self._venue_family_cooloffs = (
                                    vtz.family_refractory_arm(
                                        self._venue_family_cooloffs,
                                        bracket.get("family")
                                        or family_of(bracket["asset"]),
                                        (_post or {}).get("dir")
                                        or _vab.get("dir"),
                                        _vab_now,
                                        ttl_s=float(getattr(
                                            self.config,
                                            "venue_trend_family_refractory_s",
                                            600.0) or 600.0)))
                                self._stamp_trend_phase_exit(bracket)
                                changed = True
                                self._persist_venue_trend_state(_vab_now)
                                append_event(self.journal, {
                                    "type": "venue_trend_aborted",
                                    "semantic_id": bracket.get(
                                        "semantic_id"),
                                    "phase": (_post or {}).get("phase"),
                                    "arm_phase": ((_vph or {}).get("phase")
                                                  if _vph else None),
                                    **_vab})
                                continue
                            except Exception as _vab_exc:
                                append_event(self.journal, {
                                    "type": "venue_trend_abort_error",
                                    "semantic_id": bracket.get(
                                        "semantic_id"),
                                    "error": str(_vab_exc)})
                # Floor-coh underwater retreat (2026-11-30): park/archer
                # or coh≤3.6 + mae≤−0.4R + never-proved → market close
                # before the 4h time-stop. Kill PROP_COH_RETREAT=0.
                # BOOK emotion (MAE/coh) — separate from tape abort above.
                if bool(getattr(
                        self.config, "coh_retreat_enabled", True)):
                    try:
                        _crv = cr.coh_retreat_verdict(
                            True, bracket, now=time.time(),
                            coh_max=float(getattr(
                                self.config, "coh_retreat_coh_max", 3.60)
                                or 3.60),
                            mae_deep_r=float(getattr(
                                self.config, "coh_retreat_mae_deep_r",
                                -0.40) or -0.40),
                            mfe_weak_max=float(getattr(
                                self.config, "coh_retreat_mfe_weak_max",
                                0.25) or 0.25),
                            age_min_s=float(getattr(
                                self.config, "coh_retreat_age_min_s",
                                600.0) or 600.0))
                    except Exception:
                        _crv = None
                    if _crv is not None:
                        try:
                            self.client.close_position(bracket["asset"])
                            append_event(self.journal, {
                                "type": "coh_retreat_harvested",
                                "semantic_id": bracket.get("semantic_id"),
                                **_crv})
                            continue
                        except Exception as _cr_exc:
                            append_event(self.journal, {
                                "type": "coh_retreat_error",
                                "semantic_id": bracket.get("semantic_id"),
                                "error": str(_cr_exc)})
                # Cross-family rotation harvest (2026-12-01 GO §0/§0.D):
                # lagging LONG vs ≥2 megacap/semi/ai shorts — giveback/
                # MAE CLOSE; else TRAIL lock_frac×peak. Kill
                # PROP_FAMILY_FLIP_LONG_HARVEST=0 (or MFP_CLOSE_LONG_FAMILY_FLIP=0).
                if bool(getattr(
                        self.config,
                        "family_flip_long_harvest_enabled", True)):
                    try:
                        _open_ff = [
                            b for b in reg.get("brackets", [])
                            if b.get("status") == "open"]
                        # live_r: brackets do not stamp r_moved; derive
                        # from the mark plane already peeled this tick
                        # (§0.D Y giveback = mfe − live_r).
                        _live_r = None
                        try:
                            if bracket.get("r_moved") is not None:
                                _live_r = float(bracket.get("r_moved"))
                        except (TypeError, ValueError):
                            _live_r = None
                        if _live_r is None:
                            _ff_mark = None
                            if isinstance(pos, dict):
                                _ff_mark = self._venue_mark_from_pos(pos)
                            if _ff_mark is None:
                                _mfn2 = getattr(self, "_mark_fn", None) or (
                                    getattr(self.executor, "mark_fn", None))
                                if callable(_mfn2):
                                    try:
                                        _ff_mark = _mfn2(bracket["asset"])
                                    except Exception:
                                        _ff_mark = None
                            try:
                                _live_r = _snapshot_r_moved(
                                    str(bracket.get("side") or ""),
                                    float(bracket.get("entry_ref") or 0),
                                    float(bracket.get("stop_price") or 0),
                                    (float(_ff_mark)
                                     if _ff_mark is not None else None))
                            except (TypeError, ValueError):
                                _live_r = None
                        _ffv = fflh.family_flip_long_verdict(
                            True, bracket, _open_ff,
                            mfe_close_min=float(getattr(
                                self.config, "family_flip_mfe_close_min",
                                0.20) or 0.20),
                            mae_fire=float(getattr(
                                self.config, "family_flip_mae_fire",
                                -0.25) or -0.25),
                            mfe_mae_min=float(getattr(
                                self.config, "family_flip_mfe_mae_min",
                                0.10) or 0.10),
                            mfe_trail_min=float(getattr(
                                self.config, "family_flip_mfe_trail_min",
                                0.20) or 0.20),
                            min_opp_shorts=int(getattr(
                                self.config, "family_flip_min_opp_shorts",
                                2) or 2),
                            trail_enabled=bool(getattr(
                                self.config,
                                "family_flip_long_trail_enabled", True)),
                            live_r=_live_r,
                            giveback_min_r=float(getattr(
                                self.config, "family_flip_giveback_min_r",
                                0.15) or 0.15),
                            age_min_s=float(getattr(
                                self.config, "family_flip_age_min_s",
                                300.0) or 300.0),
                            lock_frac=float(getattr(
                                self.config, "family_flip_trail_lock_frac",
                                0.50) or 0.50),
                            now=time.time())
                    except Exception:
                        _ffv = None
                    if isinstance(_ffv, dict):
                        _ffa = _ffv.get("action")
                        if _ffa == fflh.ACTION_CLOSE:
                            try:
                                _exit_mark = None
                                if isinstance(pos, dict):
                                    try:
                                        _exit_mark = float(
                                            pos.get("markPrice")
                                            or pos.get("mark")
                                            or 0) or None
                                    except (TypeError, ValueError):
                                        _exit_mark = None
                                self.client.close_position(
                                    bracket["asset"])
                                _arm = opreload.arm_stamp(
                                    exit_mark=_exit_mark,
                                    exit_ts=time.time(),
                                    exit_mfe=_ffv.get("mfe_peak_r"),
                                    reason=str(
                                        _ffv.get("reason")
                                        or "family_flip_long_harvested"))
                                bracket.update(_arm)
                                bracket["status"] = "closed_external"
                                bracket["closed_ts"] = _arm[
                                    "opposite_reload_exit_ts"]
                                changed = True
                                append_event(self.journal, {
                                    "type": "family_flip_long_harvested",
                                    **_ffv})
                                # Cannae release (2026-12-02): the harvest
                                # closed the position — release the committed
                                # risk + the realized leg, same semantics as
                                # the reconcile close path. Single-release
                                # holds: venue sync skips closed_ts brackets.
                                _harvest_budget_release(
                                    self.config, self.budget, bracket,
                                    _exit_mark)
                                continue
                            except Exception as _ff_exc:
                                append_event(self.journal, {
                                    "type": "family_flip_long_harvest_error",
                                    "semantic_id": bracket.get(
                                        "semantic_id"),
                                    "error": str(_ff_exc)[:160]})
                        elif _ffa == fflh.ACTION_TRAIL:
                            try:
                                _trig = _ffv.get("trail_trigger")
                                if (isinstance(pos, dict)
                                        and _trig is not None
                                        and self.executor.arm_family_flip_trail(
                                            bracket, pos, float(_trig))):
                                    changed = True
                                    append_event(self.journal, {
                                        "type": "family_flip_long_trailed",
                                        **_ffv})
                                else:
                                    append_event(self.journal, {
                                        "type": "family_flip_long_trail_would",
                                        **_ffv})
                            except Exception as _ff_t_exc:
                                append_event(self.journal, {
                                    "type": "family_flip_long_trail_error",
                                    "semantic_id": bracket.get(
                                        "semantic_id"),
                                    "error": str(_ff_t_exc)[:160]})
                # Mixed-book arbiter (2026-11-30): κ-high family both
                # sides → harvest/tighten WEAK army by dominance score.
                # Account rung modulates Δ/κ; learn artifact may retune
                # priors (n≥min_n). Kill PROP_MIXED_BOOK_ARBITER=0 → off.
                if bool(getattr(
                        self.config, "mixed_book_arbiter_enabled", True)):
                    try:
                        _open_legs = [
                            b for b in reg.get("brackets", [])
                            if b.get("status") == "open"]
                        _mba_lp = mbl.resolve_params(
                            read_json(
                                self.config.state_root
                                / "mixed_book_learn.json", None),
                            enabled=bool(getattr(
                                self.config, "mixed_book_learn_enabled",
                                True)),
                            min_n=int(getattr(
                                self.config, "mixed_book_learn_min_n", 8)
                                or 8),
                            k=float(getattr(
                                self.config, "mixed_book_learn_k", 20.0)
                                or 20.0),
                            priors={
                                "kappa_min": float(getattr(
                                    self.config, "mixed_book_kappa_min",
                                    0.50) or 0.50),
                                "delta_min": float(getattr(
                                    self.config, "mixed_book_delta_min",
                                    0.15) or 0.15),
                                "d_floor": float(getattr(
                                    self.config, "mixed_book_d_floor",
                                    0.20) or 0.20),
                                "age_min_s": float(getattr(
                                    self.config, "mixed_book_age_min_s",
                                    300.0) or 300.0),
                                "w_coh": mba.W_COH,
                                "w_mfe": mba.W_MFE,
                                "w_rung": mba.W_RUNG,
                                "w_age": mba.W_AGE,
                                "w_mae": mba.W_MAE,
                            })
                        _arung = None
                        try:
                            _arung = (ofs.normalize_state(
                                self._offense_state_now()) or {}).get(
                                "rung_id")
                        except Exception:
                            _arung = None
                        _w_tier = (
                            float(getattr(
                                self.config, "mba_arbiter_prior_w", 0.10)
                                or 0.10)
                            if (bool(getattr(
                                    self.config,
                                    "mba_arbiter_prior_enabled", True))
                                and bool(getattr(
                                    self.config,
                                    "mba_arbiter_prior_actuate", True)))
                            else 0.0)
                        _mba_vs = mba.mixed_book_verdict(
                            True, _open_legs, now=time.time(),
                            kappa_min=float(_mba_lp["kappa_min"]),
                            delta_min=float(_mba_lp["delta_min"]),
                            d_floor=float(_mba_lp["d_floor"]),
                            age_min_s=float(_mba_lp["age_min_s"]),
                            account_rung=_arung,
                            w_coh=float(_mba_lp["w_coh"]),
                            w_mfe=float(_mba_lp["w_mfe"]),
                            w_rung=float(_mba_lp["w_rung"]),
                            w_age=float(_mba_lp["w_age"]),
                            w_mae=float(_mba_lp["w_mae"]),
                            w_tier=_w_tier)
                    except Exception:
                        _mba_vs = []
                    _sid = bracket.get("semantic_id")
                    _mba_closed = False
                    for _mv in (_mba_vs or []):
                        if _sid not in (_mv.get("weak_legs") or []):
                            continue
                        _v = _mv.get("verdict")
                        if _v == mba.HARVEST_WEAK:
                            try:
                                self.client.close_position(
                                    bracket["asset"])
                                append_event(self.journal, {
                                    "type": "mixed_book_harvested",
                                    "semantic_id": _sid,
                                    **_mv})
                                self._mba_learn_stamp(_mv)
                                _mba_closed = True
                                break
                            except Exception as _mba_exc:
                                append_event(self.journal, {
                                    "type": "mixed_book_harvest_error",
                                    "semantic_id": _sid,
                                    "error": str(_mba_exc)})
                        elif _v == mba.TIGHTEN_WEAK:
                            # Prefer BE lock on weak army; fail-OPEN keep.
                            try:
                                if (isinstance(pos, dict)
                                        and self.executor.arm_breakeven(
                                            bracket, pos)):
                                    changed = True
                                    append_event(self.journal, {
                                        "type": "mixed_book_tightened",
                                        "semantic_id": _sid,
                                        **_mv})
                                    self._mba_learn_stamp(_mv)
                                else:
                                    append_event(self.journal, {
                                        "type": "mixed_book_tighten_would",
                                        "semantic_id": _sid,
                                        **_mv})
                            except Exception as _mba_t_exc:
                                append_event(self.journal, {
                                    "type": "mixed_book_tighten_error",
                                    "semantic_id": _sid,
                                    "error": str(_mba_t_exc)})
                        elif _v == mba.HOLD:
                            _hk = str(_mv.get("family") or "")
                            _hn = time.time()
                            if (_hn - self._mba_hold_ts.get(_hk, 0.0)
                                    >= 300.0):
                                self._mba_hold_ts[_hk] = _hn
                                append_event(self.journal, {
                                    "type": "mixed_book_hold",
                                    "semantic_id": _sid,
                                    **_mv})
                                self._mba_learn_stamp(_mv)
                    if _mba_closed:
                        continue
                # Cluster weak harvest (M3, 2026-11-30): MIXED family with
                # high κ + weak leg vs proven peer → market-close weak only
                # (AMD-class). Strong leg untouched. Fail-OPEN on fault.
                # Kill PROP_CLUSTER_WEAK_HARVEST=0 → legacy.
                if bool(getattr(
                        self.config, "cluster_weak_harvest_enabled", True)):
                    try:
                        _open_legs = [
                            b for b in reg.get("brackets", [])
                            if b.get("status") == "open"]
                        _cwh = cwh.weak_harvest_verdict(
                            True, bracket, _open_legs,
                            now=time.time(),
                            kappa_min=float(getattr(
                                self.config,
                                "cluster_weak_harvest_kappa_min", 0.70)
                                or 0.70),
                            mfe_weak_max=float(getattr(
                                self.config,
                                "cluster_weak_harvest_mfe_weak_max", 0.15)
                                or 0.15),
                            age_min_s=float(getattr(
                                self.config,
                                "cluster_weak_harvest_age_min_s", 600.0)
                                or 600.0),
                            mae_deep_r=float(getattr(
                                self.config,
                                "cluster_weak_harvest_mae_deep_r", -0.40)
                                or -0.40),
                            peer_min_mfe_r=float(getattr(
                                self.config,
                                "cluster_weak_harvest_peer_min_mfe_r", 0.25)
                                or 0.25))
                    except Exception:
                        _cwh = None
                    if _cwh is not None:
                        try:
                            self.client.close_position(bracket["asset"])
                            append_event(self.journal, {
                                "type": "cluster_weak_harvested",
                                "semantic_id": bracket.get("semantic_id"),
                                **_cwh})
                            # S5 2026-12-01: skip sibling reapers on this
                            # tick (time_stop must not double-close).
                            continue
                        except Exception as _cwh_exc:
                            append_event(self.journal, {
                                "type": "cluster_weak_harvest_error",
                                "semantic_id": bracket.get("semantic_id"),
                                "error": str(_cwh_exc)})
                # Time-stop (E3-W3, 2026-11-19): a bracket older than
                # giveup_s that never reached mfe_floor_r is a dead hold
                # (TRX 7h50m at 0.099R) — close at market; the absence
                # path does the close accounting next tick. Winners and
                # young brackets exempt; any fault → keep (fail-OPEN).
                # Park/archer use stricter park_mfe_floor_r (0.50 default).
                # Kill PROP_TIME_STOP=0 → legacy (no time-stop at all).
                if bool(getattr(self.config, "time_stop_enabled", True)):
                    try:
                        _tsv = ts_mod.time_stop_verdict(
                            bracket, time.time(),
                            min_hold_s=float(getattr(
                                self.config, "time_stop_min_hold_s", 1800.0)
                                or 1800.0),
                            giveup_s=float(getattr(
                                self.config, "time_stop_giveup_s", 14400.0)
                                or 14400.0),
                            mfe_floor_r=float(getattr(
                                self.config, "time_stop_mfe_floor_r", 0.25)
                                or 0.25),
                            park_mfe_floor_r=float(getattr(
                                self.config, "time_stop_park_mfe_floor_r",
                                0.50) or 0.50))
                    except Exception:
                        _tsv = None
                    if _tsv is not None:
                        try:
                            self.client.close_position(bracket["asset"])
                            append_event(self.journal, {
                                "type": "time_stop_fired",
                                "semantic_id": bracket.get("semantic_id"),
                                **_tsv})
                        except Exception as _ts_exc:
                            append_event(self.journal, {
                                "type": "time_stop_error",
                                "semantic_id": bracket.get("semantic_id"),
                                "error": str(_ts_exc)})
                continue
            bracket["absence_count"] = bracket.get("absence_count", 0) + 1
            changed = True
            append_event(self.journal, {
                "type": "reconcile_absence",
                "semantic_id": bracket["semantic_id"],
                "count": bracket["absence_count"],
            })
            if bracket["absence_count"] >= 3:
                bracket["status"] = "closed_external"
                bracket["closed_ts"] = time.time()
                # P0 outcome stamp: CohortStats skips rows without family
                # or realized_pnl_final (loss_stats.py). Place stamps
                # family; legacy/adopted closes backfill from asset so
                # demo→turbo veto can bind once PnL lands. C4 (2026-11-17):
                # the stamp is NET of fees/funding when the venue rows
                # carry them (fees_seen=False → gross == legacy bit-for-bit
                # and the source stamp says so).
                final_pnl = None
                fees_seen = False
                close_trades = None
                try:
                    close_trades = self.client.get_trades(
                        base=bracket["asset"])
                    final_pnl, fees_seen = ls.close_pnl_net_from_trades(
                        close_trades,
                        float(bracket.get("opened_ts", 0.0)))
                except Exception:
                    pass
                # F0a register (CEO 2026-11-18 item 6): one snapshot per
                # venue-side close so the next ~50s close self-classifies
                # from a single journal row — our-stop misfire (closer
                # orderId present, stop == entry) vs venue force-close
                # (no closer) vs mark-plane divergence (entry gap).
                closer = None
                try:
                    _opened = float(bracket.get("opened_ts", 0.0))
                    for _t in reversed(close_trades or []):
                        if not isinstance(_t, dict):
                            continue
                        if str(_t.get("type") or "") not in ("reduce",
                                                             "close"):
                            continue
                        _tts = ls.parse_executed_at(_t.get("executedAt"))
                        if _tts is not None and _tts < _opened - 1.0:
                            continue
                        closer = _t
                        break
                    _entry = ls._f(bracket.get("entry_ref"))
                    _stop = ls._f(bracket.get("current_stop"))
                    append_event(self.journal, {
                        "type": "close_fill_snapshot",
                        "semantic_id": bracket.get("semantic_id"),
                        "asset": bracket.get("asset"),
                        "closer_order_id": (closer or {}).get("orderId"),
                        "close_fill_price": (closer or {}).get("price"),
                        "close_fill_type": (closer or {}).get("type"),
                        "venue_entry": bracket.get("entry_ref"),
                        "signal_entry_ref": bracket.get(
                            "signal_entry_ref", bracket.get("entry_ref")),
                        "current_stop_at_close": bracket.get(
                            "current_stop"),
                        "stop_equals_entry": (
                            _entry is not None and _stop is not None
                            and abs(_stop - _entry)
                            <= (max(abs(_entry), 1e-12)
                                if bool(getattr(
                                    self.config,
                                    "close_snapshot_rel_tol_enabled", True))
                                else max(abs(_entry), 1.0)) * 5e-4),
                        "plane_gap_bps": None,
                        "signal_age_s": (round(time.time() - _opened, 1)
                                         if _opened > 0 else None),
                    })
                except Exception:
                    pass
                ls.stamp_close_outcome(
                    bracket,
                    family=(None if bracket.get("family")
                            else family_of(bracket["asset"])),
                    realized_pnl_final=final_pnl,
                    coherence_at_entry=bracket.get(
                        "coherence_at_entry", bracket.get("coherence")),
                    restamp_window_s=(float(getattr(
                        self.config, "close_restamp_window_s", 0.0) or 0.0)
                        or None),
                    realized_pnl_source=(
                        ("trades_net" if fees_seen else "trades_gross")
                        if final_pnl is not None else None),
                    account_id=str(getattr(
                        self.client, "account_id", "") or "") or None,
                )
                # B1: classify the close for the BE-rebuild conveyor.
                # Exit proxy preference (P0 2026-12-01 MFP): close fill →
                # seat mark_fn (venue quotes) → HL mark. hl_marks is None
                # on MFP; using it alone left exit_px=None forever and
                # killed the BE conveyor (scratch_verdict always None).
                _scratch_px = None
                try:
                    _raw = (closer or {}).get("price")
                    if _raw is not None and _raw != "":
                        _scratch_px = float(_raw)
                except (TypeError, ValueError):
                    _scratch_px = None
                if _scratch_px is None:
                    _mfn = getattr(self, "_mark_fn", None) or getattr(
                        self.executor, "mark_fn", None)
                    if callable(_mfn):
                        try:
                            _scratch_px = _mfn(bracket["asset"])
                        except Exception:
                            _scratch_px = None
                if (_scratch_px is None
                        and self.hl_marks is not None):
                    try:
                        _scratch_px = self.hl_marks.mark(
                            bracket["asset"])
                    except Exception:
                        _scratch_px = None
                self.executor.note_bracket_scratch(
                    bracket, _scratch_px, time.time())
                remaining_risk = bracket["risk_usd"] - float(
                    bracket.get("risk_released", 0.0))
                # Signed realized leg (Build 3): pass the real close pnl,
                # net of positive partials the sync-shrink path already
                # released today. OFF → legacy constant 0.0.
                realized_leg = 0.0
                if self.config.budget_realized_enabled:
                    _fp = bracket.get("realized_pnl_final")
                    try:
                        realized_leg = (float(_fp) if _fp is not None
                                        else float(bracket.get(
                                            "realized_booked", 0.0) or 0.0))
                    except (TypeError, ValueError):
                        realized_leg = 0.0
                    realized_leg -= float(bracket.get(
                        "budget_realized_released", 0.0) or 0.0)
                self.budget.release(max(0.0, remaining_risk), realized_leg)
                # H4: arm day latch on fast big-bet cold loss (SOL class).
                hold_s = None
                try:
                    hold_s = float(bracket["closed_ts"]) - float(
                        bracket.get("opened_ts", 0.0) or 0.0)
                except (TypeError, ValueError):
                    hold_s = None
                latch_reason = ep.day_budget_latch_arm_verdict(
                    self.config.profile,
                    bool(getattr(self.config, "day_budget_latch_enabled",
                                 True)),
                    coherence_at_entry=bracket.get("coherence_at_entry",
                                                   bracket.get("coherence")),
                    risk_usd=bracket.get("risk_usd"),
                    realized_pnl=bracket.get("realized_pnl_final"),
                    hold_s=hold_s,
                    coh_big=ep.coh_big_for(
                        bracket.get("asset"), bracket.get("opened_ts"),
                        base=float(getattr(
                            self.config, "eval_coh_big", 7.0) or 7.0),
                        tradfi=getattr(
                            self.config, "eval_coh_big_tradfi", None),
                        tradfi_usopen=getattr(
                            self.config, "eval_coh_big_tradfi_usopen",
                            None)),
                    loss_r=float(getattr(
                        self.config, "day_budget_latch_loss_r", -0.7)
                        or -0.7),
                    t_fast_s=float(getattr(
                        self.config, "day_budget_latch_t_fast_s", 300.0)
                        or 300.0),
                    spent_threshold=float(getattr(
                        self.config, "day_budget_latch_spent_threshold", 0.70)
                        or 0.70),
                )
                if latch_reason:
                    self._arm_day_latch(
                        latch_reason,
                        semantic_id=bracket.get("semantic_id"),
                        asset=bracket.get("asset"),
                        hold_s=hold_s,
                        realized_pnl_final=bracket.get("realized_pnl_final"),
                        risk_usd=bracket.get("risk_usd"),
                        coherence_at_entry=bracket.get("coherence_at_entry"),
                    )
                # Post-win re-spend latch (BTC right-tail → SOL/NEAR class).
                self.executor.arm_post_win_respend(bracket)
                # Post-win same-direction cooloff (2026-11-15 salvo class).
                self.executor.arm_post_win_cooloff(bracket)
                # M4' post-loss cooloff (additive): any losing close arms
                # the (asset, side) latch consulted at admission.
                self._arm_post_loss_cooloff(bracket)
                # X5 capture stamp (2026-11-19 state window): α =
                # realized / (peak-R × risk) — null when m̂ or risk is
                # unreadable/zero. Register only; feeds E-B2.
                _cap_ratio = None
                try:
                    _mfe_c = float(bracket.get("mfe_peak_r"))
                    _risk_c = float(bracket.get("risk_usd"))
                    if _mfe_c > 0 and _risk_c > 0:
                        _cap = float(bracket.get("realized_pnl_final"))
                        _cap_ratio = _cap / (_mfe_c * _risk_c)
                except (TypeError, ValueError, ZeroDivisionError):
                    _cap_ratio = None
                append_event(self.journal, {
                    "type": "reconcile_closed_external",
                    "semantic_id": bracket["semantic_id"],
                    "family": bracket.get("family"),
                    "side": bracket.get("side"),
                    "realized_pnl_final": bracket.get("realized_pnl_final"),
                    "realized_pnl_source": bracket.get(
                        "realized_pnl_source"),
                    "risk_usd": bracket.get("risk_usd"),
                    "coherence_at_entry": bracket.get("coherence_at_entry"),
                    # WHY knob-gated spread: OFF keeps the legacy journal
                    # row bit-for-bit (no new keys materialize). band_label
                    # stamps the drawdown band the close landed in (Build 4).
                    **(({
                        "mfe_peak_r": bracket.get("mfe_peak_r"),
                        "mae_trough_r": bracket.get("mae_trough_r"),
                        "band_label": (self.drawdown.state.band
                                       if self.drawdown.state else None),
                        "capture_ratio_full": _cap_ratio,
                    }) if self.config.mae_tracker_enabled else {}),
                    **(({"rebound_count": bracket.get("rebound_count")}
                        ) if self.config.rebound_tracker_enabled else {}),
                    **({
                        "formation_unit": bracket.get("formation_unit"),
                        "edge_point": bracket.get("edge_point"),
                    } if bracket.get("formation_unit") else {}),
                })
                # GIDEON CEO-P6 sibling loss quarantine: a HEALTHY seat's
                # qualifying loss (R <= -min_r, hold >= min_hold_s) taxes
                # every OTHER seat's floor on the exact (asset, side) for
                # quar_s. A gambit-armed seat never broadcasts — a wounded
                # seat's loss is its own data, not the firm's signal.
                try:
                    if bool(getattr(self.config,
                                    "firm_sibling_loss_quar_enabled", True)):
                        _g_on = sar.gambit_active(
                            self.sleeve_arbiter.load()) is not None
                        if (not _g_on) and csf.qualifies_loss_broadcast(
                                pnl=bracket.get("realized_pnl_final"),
                                risk_usd=bracket.get("risk_usd"),
                                hold_s=hold_s,
                                min_r=float(getattr(
                                    self.config, "firm_loss_min_r", 0.75)
                                    or 0.0),
                                min_hold_s=float(getattr(
                                    self.config, "firm_loss_min_hold_s",
                                    900.0) or 0.0)):
                            _quar_s = float(getattr(
                                self.config, "firm_loss_quar_s", 3600.0)
                                or 0.0)
                            _until = time.time() + _quar_s
                            _pnl_q = float(bracket["realized_pnl_final"])
                            _risk_q = float(bracket["risk_usd"])
                            self._firm_loss_events.append({
                                "asset": bracket.get("asset"),
                                "side": bracket.get("side"),
                                "until": _until,
                                "r": _pnl_q / _risk_q if _risk_q else None})
                            atomic_write_json(self._firm_loss_path,
                                              {"events":
                                               self._firm_loss_events})
                            append_event(self.journal, {
                                "type": "sibling_loss_quarantine_armed",
                                "semantic_id": bracket.get("semantic_id"),
                                "asset": bracket.get("asset"),
                                "side": bracket.get("side"),
                                "pnl": _pnl_q, "risk_usd": _risk_q,
                                "hold_s": hold_s, "until": _until})
                except Exception as _fl_exc:
                    append_event(self.journal, {
                        "type": "sleeve_arbiter_error",
                        "stage": "firm_loss_broadcast",
                        "error": str(_fl_exc)[:200]})
                # Learn loop grade (fail-OPEN) — never blocks reconcile.
                self._mba_learn_on_close(bracket)
        if changed:
            atomic_write_json(reg_path, reg)
        self._cannae_sweep(reg)
        # W2 sweep re-entry: watch for quick-invalidation loss closes, seed
        # a conveyor row on the reclaim. Runs BEFORE the conveyor tick so a
        # fresh seed (cooloff_until=now) arms this same reconcile.
        try:
            self.executor.sweep_reentry_tick(reg.get("brackets") or [])
        except Exception as _sweep_exc:
            append_event(self.journal, {"type": "sweep_reentry_tick_error",
                                        "error": str(_sweep_exc)[:160]})
        # B4 adoption + conveyor tick AFTER the registry write — adopt does
        # its own read-modify-write and must not be stomped by the loop's
        # stale `reg`. tick runs even with the kill switch OFF (armed venue
        # orders get cancelled honestly).
        self.executor.adopt_rebuild_fills(positions_list)
        self.executor.tick_rebuilds()
        # H4 spent latch while big-bets are open (SOL stack prevention):
        # commit fraction can cross the threshold without a new signal.
        self._maybe_arm_spent_latch()
        self.publish_loss_veto()
        self.publish_positions()
        self.publish_book_view()

    def _cannae_sweep(self, reg: dict) -> None:
        """G4 Cannae sweeper (2026-12-03): harvest/external-close paths can
        leave budget.committed above Σ live remaining risk (the $64.4
        phantom-drift class). Release the excess once per reconcile tick.
        Kill PROP_HARVEST_BUDGET_RELEASE=0. Fail-open: errors journal."""
        if not bool(getattr(self.config, "harvest_budget_release_enabled",
                            True)):
            return
        try:
            live_risk = sum(
                max(0.0, float(b.get("risk_usd") or 0.0)
                    - float(b.get("risk_released") or 0.0))
                for b in reg["brackets"] if b.get("status") == "open")
            phantom = float(self.budget.state.committed) - live_risk
            if phantom > 1.0:
                self.budget.release(phantom, 0.0)
                append_event(self.journal, {
                    "type": "cannae_swept", "phantom": phantom,
                    "live_risk": live_risk,
                    "committed_after": self.budget.state.committed})
        except Exception as exc:
            append_event(self.journal, {
                "type": "cannae_sweep_error", "error": str(exc)})

    def _maybe_arm_spent_latch(self) -> None:
        if not bool(getattr(self.config, "day_budget_latch_enabled", True)):
            return
        if self.config.profile != "evaluation" or not self.budget.state:
            return
        if self._day_latched():
            # Recovery clear (2026-12-02): the spent latch armed with frozen
            # remaining=0.0 never cleared intraday even after budget
            # recovered (harvest release / rebase release). Hysteresis 0.05.
            if self._day_latch.get("reason") == "spent_threshold":
                spent = ep.day_budget_spent_frac(
                    self.budget.state.budget, self.budget.remaining)
                _thr = float(getattr(
                    self.config, "day_budget_latch_spent_threshold", 0.70)
                    or 0.70)
                if spent < _thr - 0.05:
                    self._clear_day_latch("spent_recovered")
                    return
            return
        spent = ep.day_budget_spent_frac(
            self.budget.state.budget, self.budget.remaining)
        reason = ep.day_budget_latch_arm_verdict(
            self.config.profile, True, spent_frac=spent,
            spent_threshold=float(getattr(
                self.config, "day_budget_latch_spent_threshold", 0.70)
                or 0.70))
        if reason:
            self._arm_day_latch(
                reason, spent_frac=spent,
                budget=self.budget.state.budget,
                remaining=self.budget.remaining)

    def publish_loss_veto(self) -> None:
        """Publisher side of Build C: cohort stats from this account's
        closed brackets -> this seat's OWN loss_veto.json (C9, 2026-11-17:
        the write path is always the own root — a consumer seat with
        PROP_LOSS_VETO_PATH set still reads the shared artifact but never
        writes it, so its closes can never pollute the probe's evidence).

        Heals legacy closed_external rows missing family / final PnL so a
        cold registry lights the artifact on the next publish cycle
        without waiting for a fresh close. Rows inside the
        close_restamp_window_s get a FRESH trades read each publish so a
        venue-lag first stamp (trailing fills still landing) upgrades to
        the net venue number (C4 venue-lag re-stamp).

        vetoed_ts (C12 quarantine): the payload carries the latest veto ts
        per cohort key, carried forward across publishes; edge_boost reads
        it so a cohort vetoed within the quarantine window cannot be
        boosted on the same evidence that just punished it.
        """
        if not self.config.loss_veto_enabled:
            return
        # X1-M7 (2026-11-19): a wind-down seat (MAX=0 — the demo tuition
        # publisher) cannot place; its closes must not publish cohort
        # vetoes that live seats read (equity_semis latch on the stock
        # seats). The shared artifact freezes and ages out of freshness →
        # consumers fail OPEN. Kill PROP_LOSS_VETO_WINDDOWN_GUARD=0 →
        # legacy publish.
        if (bool(getattr(self.config, "loss_veto_winddown_guard_enabled",
                         True))
                and int(getattr(self.config, "max_positions", 0) or 0) <= 0):
            if not getattr(self, "_lv_winddown_journaled", False):
                self._lv_winddown_journaled = True
                try:
                    append_event(self.journal, {
                        "type": "loss_veto_publisher_wind_down",
                        "max_positions": int(getattr(
                            self.config, "max_positions", 0) or 0)})
                except Exception:
                    pass
            return
        reg = self.executor._registry()
        closed: list[dict] = []
        healed = False
        now = time.time()
        restamp_s = (float(getattr(
            self.config, "close_restamp_window_s", 0.0) or 0.0) or None)
        client = getattr(self, "client", None)
        account_id = (str(getattr(client, "account_id", "") or "")
                      or None)
        for b in reg.get("brackets") or []:
            if b.get("status") != "closed_external":
                continue
            fresh_pnl = None
            fees_seen = False
            if restamp_s and client is not None and b.get("asset"):
                try:
                    cts = float(b.get("closed_ts") or 0.0)
                except (TypeError, ValueError):
                    cts = 0.0
                if cts > 0 and (now - cts) <= restamp_s:
                    try:
                        fresh_pnl, fees_seen = ls.close_pnl_net_from_trades(
                            client.get_trades(base=b["asset"]),
                            float(b.get("opened_ts", 0.0)))
                    except Exception:
                        fresh_pnl = None
            if ls.stamp_close_outcome(
                    b,
                    family=(None if b.get("family")
                            else family_of(b["asset"]) if b.get("asset")
                            else None),
                    realized_pnl_final=fresh_pnl,
                    coherence_at_entry=b.get(
                        "coherence_at_entry", b.get("coherence")),
                    restamp_window_s=restamp_s,
                    realized_pnl_source=(
                        ("trades_net" if fees_seen else "trades_gross")
                        if fresh_pnl is not None else None),
                    account_id=account_id,
                    now=now,
            ):
                healed = True
            closed.append(b)
        if healed:
            self.executor._save_registry(reg)
        stats = ls.CohortStats(min_n=self.config.loss_veto_min_n).build(
            closed,
            grain=("asset" if self.config.loss_veto_asset_grain_enabled
                   else "family"),
            account_id=(account_id if bool(getattr(
                self.config, "cohort_account_filter_enabled", True))
                else None),
            epoch_ts=float(getattr(self.config, "cohort_epoch_ts", 0.0)
                           or 0.0),
            materiality=bool(getattr(
                self.config, "loss_veto_materiality_enabled", True)),
            min_shrunk_r=float(getattr(
                self.config, "loss_veto_min_shrunk_r", 0.01) or 0.01),
            min_abs_pnl_usd=float(getattr(
                self.config, "loss_veto_min_abs_pnl_usd", 10.0) or 10.0))
        # Materiality suppression telemetry: journal on TRANSITION only —
        # the artifact rebuilds every tick, so per-tick rows would spam.
        suppressed_now = {k for k, r in stats.items()
                          if isinstance(r, dict)
                          and r.get("veto_suppressed_immaterial")}
        _vs_last = getattr(self, "_veto_suppressed_last", None) or set()
        for key in sorted(suppressed_now - _vs_last):
            row = stats[key]
            append_event(self.journal, {
                "type": "veto_suppressed_immaterial", "key": key,
                "n": row.get("n"), "pnl": row.get("pnl"),
                "shrunk_r": row.get("shrunk_expectancy_r")})
        self._veto_suppressed_last = suppressed_now
        # vetoed_ts carry-forward: the prior artifact is read BEFORE the
        # overwrite; a key currently vetoed stamps now (latest veto), a
        # key that left veto keeps its last ts so the quarantine extends
        # past the final veto observation.
        vetoed_ts: dict[str, float] = {}
        prior = read_json(self.config.loss_veto_write_artifact)
        if isinstance(prior, dict):
            pv = prior.get("vetoed_ts")
            if isinstance(pv, dict):
                for k, v in pv.items():
                    try:
                        fv = float(v)
                    except (TypeError, ValueError):
                        continue
                    if fv == fv:
                        vetoed_ts[str(k)] = fv
        # E4-W4 (2026-11-19): legacy re-stamped `now` every tick while a
        # cohort stayed vetoed → the quarantine never aged (demo's
        # equity_semis latch). Re-stamp only on FRESH evidence (a close
        # newer than the prior stamp) and expire carry-forwards after
        # 7×quarantine. Kill PROP_VETO_TTL_SWEEP=0 → legacy bit-for-bit.
        if bool(getattr(self.config, "veto_ttl_sweep_enabled", True)):
            _qmax = 7.0 * float(getattr(
                self.config, "edge_boost_veto_quarantine_s", 21600.0)
                or 21600.0)
            vetoed_ts = {k: v for k, v in vetoed_ts.items()
                         if (now - v) <= _qmax}
            for key, row in stats.items():
                if not (isinstance(row, dict) and row.get("veto")):
                    continue
                _prior_ts = vetoed_ts.get(key)
                _lc = _f_safe(row.get("last_close_ts")) or 0.0
                if _prior_ts is None or _lc > _prior_ts:
                    vetoed_ts[key] = now
        else:
            for key, row in stats.items():
                if isinstance(row, dict) and row.get("veto"):
                    vetoed_ts[key] = now
        # schema=2 marks asset-grain stats; consumers fail closed to EMPTY
        # on a missing/old schema so a legacy (family, side) artifact never
        # vetoes under asset keys. Kill OFF → legacy payload bit-for-bit.
        payload: dict = {"ts": now, "stats": stats,
                         "vetoed_ts": vetoed_ts}
        if self.config.loss_veto_asset_grain_enabled:
            payload["schema"] = 2
        atomic_write_json(self.config.loss_veto_write_artifact, payload)
        # E3: publish harness-local arbiter_edge (seat phase + optional
        # cortex). Stock SoT = stamped fills; ARIA outbox not required.
        self.publish_arbiter_edge(closed)

    def publish_arbiter_edge(self, closed: list[dict] | None = None) -> None:
        """E3/H1–H2 + H4 belief artifacts from stamped registry closes.

        Never events.jsonl. Seat grain works when ARIA stock cortex dark.
        Rows carry shrunk_net_r · n_eff · posterior (ATS-379).
        """
        if not bool(getattr(self.config, "arbiter_edge_enabled", True)):
            return
        try:
            rows = closed
            if rows is None:
                reg = self.executor._registry() or {}
                rows = [b for b in (reg.get("brackets") or [])
                        if b.get("status") == "closed_external"]
            for b in rows or []:
                if not b.get("trend_phase_at_exit"):
                    self._stamp_trend_phase_exit(b)
            _min_n = int(getattr(self.config, "arbiter_edge_min_n", 5) or 5)
            _epoch = float(getattr(
                self.config, "cohort_epoch_ts", 0.0) or 0.0)
            stats = aedge.build_edge_stats(
                rows, min_n=_min_n, epoch_ts=_epoch)
            art = aedge.make_artifact(stats)
            atomic_write_json(self.config.arbiter_edge_artifact, art)
            # H4 dedicated phase×side rollup (Case A serial abort learning).
            _h4_skip_quiet = bool(getattr(
                self.config, "arbiter_edge_h4_skip_quiet", True))
            pstats = aedge.build_phase_stats(
                rows, min_n=_min_n, epoch_ts=_epoch,
                skip_quiet=_h4_skip_quiet)
            atomic_write_json(
                self.config.trend_phase_stats_artifact,
                aedge.make_artifact(pstats, grain="phase_side"))
        except Exception as _ae_exc:
            try:
                append_event(self.journal, {
                    "type": "arbiter_edge_publish_error",
                    "error": str(_ae_exc)[:160]})
            except Exception:
                return

    def publish_positions(self) -> None:
        mark_fn = getattr(self, "_mark_fn", None)
        if mark_fn is None and self.hl_marks is not None:
            mark_fn = self.hl_marks.mark
        snap = build_positions_snapshot(
            self.executor.open_brackets(), self.client.account_id,
            self.config.asset_class, time.time(), self.config.max_positions,
            mark_fn=mark_fn)
        atomic_write_json(self.config.state_root / "prop_positions.json", snap)

    def _arm_post_loss_cooloff(self, bracket: dict) -> None:
        """M4' arm site (additive): ANY losing close latches (asset, side).

        Harness-owned state file — the executor keeps its WS-B boundary.
        Kill OFF / non-loss / missing fields → no-op (legacy bit-for-bit).
        """
        if not bool(getattr(self.config, "post_loss_cooloff_enabled", True)):
            return
        if not plc.loss_qualifies(bracket.get("realized_pnl_final")):
            return
        now = time.time()
        self._post_loss_latches = plc.arm_latch(
            self._post_loss_latches,
            asset=str(bracket.get("asset") or ""),
            side=bracket.get("side"),
            realized_pnl=float(bracket.get("realized_pnl_final")),
            now=now,
            ttl_s=float(getattr(self.config, "post_loss_cooloff_ttl_s",
                                1800.0) or 1800.0),
            semantic_id=bracket.get("semantic_id"))
        self._post_loss_latches = plc.prune_expired(
            self._post_loss_latches, now)
        atomic_write_json(self._post_loss_path, self._post_loss_latches)

    def _book_view_firm(self) -> str:
        return str(getattr(self.config, "book_view_firm", "") or "").strip().lower()

    def _book_view_tag(self) -> str:
        return (self._book_view_firm()
                or str(getattr(self.config, "venue", "") or "").strip().lower())

    def _filter_book_view(self, view: dict | None) -> dict:
        return bv.filter_view_by_firm(
            view,
            self._book_view_firm(),
            enabled=bool(getattr(
                self.config, "book_view_firm_filter_enabled", True)))

    def publish_book_view(self) -> None:
        """Cross-sleeve conflict TELEMETRY (WS-A build 6) — never blocks.

        Merge own open (asset, side) exposure into the shared artifact,
        then log company_conflict_open (300s throttle per pair) for every
        opposite-side holding another live sleeve carries. The artifact is
        shared by all seats: read-merge-write runs under an flock so a
        peer's publish can neither lose our merge nor race our tmp rename
        (D1 — Errno-2 loop_error class died here).
        """
        if not bool(getattr(self.config, "enabled", True)):
            # Disabled seats (PROP_ENABLED=false) must not publish — a
            # disabled seat's fresh day_realized poisons the shared plane
            # (C-80 haircuts computed over a company the seat isn't part of).
            return
        if not bool(getattr(self.config, "book_view_enabled", True)):
            return
        now = time.time()
        sleeve = str(self.client.account_id or "acct1")
        reg = self.executor._registry()
        rows = (reg or {}).get("brackets") or []
        path = self.config.book_view_artifact
        _dd_snap = getattr(getattr(self, "drawdown", None), "snapshot",
                           None) or {}
        _bs = getattr(getattr(self, "budget", None), "state", None)
        entry = bv.build_sleeve_entry(
            rows, now,
            equity=_dd_snap.get("equity") if isinstance(
                _dd_snap, dict) else None,
            day_realized=getattr(_bs, "realized", None) if _bs else None,
            firm=self._book_view_tag())
        # GIDEON firm policies (CEO-3 P3/P5/P6, 2026-12-06): additive row
        # fields — peers on old code lack the keys and read as
        # not-reporting (fail-open), never as zero.
        try:
            _arb_state = self.sleeve_arbiter.load()
            entry.update(csf.publish_fields(
                headroom=(self.drawdown.headroom
                          if self.drawdown.state else None),
                gambit_active=sar.gambit_active(_arb_state) is not None,
                flip_lock=_arb_state.get("flip_lock"),
                loss_events=self._firm_loss_events, now=now))
        except Exception:
            pass  # the firm plane never blocks a publish
        lock_path = path.with_name(path.name + ".lock")
        with open(lock_path, "a") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            view = read_json(path, {}) or {}
            view = bv.merge_sleeve(view, sleeve, entry)
            atomic_write_json(path, view)
        for conflict in bv.conflicts(self._filter_book_view(view), sleeve, now):
            key = "%s:%s:%s" % (conflict["other_sleeve"],
                                conflict["asset"], conflict["own_side"])
            if not bv.throttle_allows(self._book_view_last, key, now):
                continue
            bv.note_throttle(self._book_view_last, key, now)
            append_event(self.journal, {"type": bv.EVENT, **conflict})

    def signal_tap(self) -> None:
        assert self.tap is not None
        if self.config.outbox_transport == "ssh":
            size, chunk = fetch_ssh(
                self.config.outbox_host, self.config.outbox_zone,
                self.config.outbox_path or DEFAULT_REMOTE_OUTBOX,
                self.tap.offset)
        else:
            fetched = fetch_local(Path(self.config.outbox_path), self.tap.offset)
            if fetched is None:
                return
            size, chunk = fetched
        signals, events = self.tap.consume(size, chunk)
        for ev in events:
            append_event(self.journal, ev)
        # Draft order (SLEEVE_FORMATION_20261114): when slots/budget bind,
        # the decisive soldiers arm first — cavalry-class macro strikes,
        # then giant longs, archer probes/shorts last. Ordering only.
        if (signals
                and bool(getattr(self.config, "formation_priority_enabled",
                                 True))
                and bool(getattr(self.config, "formation_tagging_enabled",
                                 True))):
            _armed = bool(getattr(self.config, "formation_cavalry_armed",
                                  False))
            signals = sorted(
                signals,
                key=lambda s: fm.draft_sort_key(fm.formation_tag_for_signal(
                    s, enabled=True, cavalry_armed=_armed)))
        for sig in signals:
            # Tap hole (a): confirm AFTER the execution attempt resolves;
            # an exception leaves the id un-burned (re-firable on rewind).
            try:
                outcome = self._execute_signal(sig)
            except Exception:
                self.tap.confirm(sig, resolved=False)
                raise
            self.tap.confirm(sig, resolved=(outcome != "unresolved"))

    def _twin_gate(self, sig: dict, now: float,
                   stamp: bool) -> dict | None:
        """Twin consult under the book_view flock (E1-W1 seam). Returns
        the blocking twin row or None. When clear and stamp=True, writes
        own admission intent in the same critical section. No-op when
        twin block / book_view disabled or MAX=0 (wind-down seats never
        place — their intents would phantom-block peers). Fail-OPEN on
        any fault: journal throttled company_twin_error, return None."""
        if not (bool(getattr(self.config, "company_twin_block_enabled",
                             True))
                and bool(getattr(self.config, "book_view_enabled", True))
                and bool(getattr(self.config, "enabled", True))
                and int(getattr(self.config, "max_positions", 0) or 0) > 0):
            return None
        twin = None
        try:
            lock_path = self.config.book_view_artifact.with_name(
                self.config.book_view_artifact.name + ".lock")
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with open(lock_path, "a") as lf:
                fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
                view = read_json(self.config.book_view_artifact, {}) or {}
                twin = bv.same_side_for_entry(
                    self._filter_book_view(view),
                    str(self.client.account_id or "acct1"),
                    sig["asset"], sig["side"], now,
                    window_s=float(getattr(
                        self.config, "company_twin_window_s", 120.0)
                        or 120.0))
                if twin is None and stamp:
                    atomic_write_json(
                        self.config.book_view_artifact,
                        bv.stamp_intent(
                            view, str(self.client.account_id or "acct1"),
                            sig["asset"], sig["side"], now,
                            firm=self._book_view_tag()))
        except Exception as exc:
            if now - getattr(self, "_twin_err_ts", 0.0) >= 300.0:
                self._twin_err_ts = now
                append_event(self.journal, {
                    "type": "company_twin_error", "error": str(exc)})
            twin = None
        return twin

    def _arb_journal_tail(self, now: float) -> list[dict]:
        """Journal scan of the seat's own journal (60s memo) for the sleeve
        arbiter: close rows carry ts/side/pnl; placement rows carry ts/risk.

        Default path = incremental cursor: boot backfills up to
        arb_tail_backfill_bytes, later polls read only bytes appended since
        the last offset, and the row window is pruned to
        sar.tail_window_need (the 512KB fixed tail covered <1h on a busy
        seat — the flip-lock 4h bank could never accumulate). Kill switch
        PROP_ARB_TAIL_INCREMENTAL=0 = legacy fixed 512KB tail bit-for-bit.
        Fail-open: any fault serves the last good cache (or [])."""
        if now - self._arb_tail_ts < 60.0:
            return self._arb_tail_cache

        def _parse(data: str) -> list[dict]:
            out: list[dict] = []
            for line in data.splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                t = row.get("type")
                if t == "reconcile_closed_external":
                    out.append({"ts": row.get("ts"), "side": row.get("side"),
                                "pnl": row.get("realized_pnl_final")})
                elif t == "bracket_placed":
                    out.append({"ts": row.get("ts"), "placed": True,
                                "risk": row.get("risk_usd")})
            return out

        if not bool(getattr(self.config, "arb_tail_incremental", True)):
            rows: list[dict] = []
            try:
                size = self.journal.stat().st_size
                with open(self.journal, "rb") as fh:
                    fh.seek(max(0, size - 524288))
                    data = fh.read().decode("utf-8", "replace")
                rows = _parse(data)
            except Exception:
                return self._arb_tail_cache
            self._arb_tail_ts = now
            self._arb_tail_cache = rows
            return rows
        try:
            need = sar.tail_window_need(now, getattr(
                self.config, "arb_flip_window_s", 14400.0))
            cutoff = now - need
            size = self.journal.stat().st_size
            off = self._arb_tail_off
            backfilled = False
            backfill = int(getattr(
                self.config, "arb_tail_backfill_bytes", 33554432) or 0)
            if off is None or off > size or backfill <= 0:
                off = max(0, size - backfill)
                self._arb_tail_cache = []
                backfilled = True
            with open(self.journal, "rb") as fh:
                fh.seek(off)
                data = fh.read().decode("utf-8", "replace")
            new_rows = _parse(data)
            rows = [r for r in (self._arb_tail_cache + new_rows)
                    if isinstance(r.get("ts"), (int, float))
                    and r["ts"] >= cutoff]
            if backfilled and size > backfill:
                oldest = new_rows[0]["ts"] if new_rows else None
                if (oldest is None or oldest > cutoff) and now - \
                        self._arb_tail_short_ts >= 600.0:
                    self._arb_tail_short_ts = now
                    append_event(self.journal, {
                        "type": "sleeve_arbiter_tail_short",
                        "cutoff": cutoff, "oldest": oldest,
                        "backfill_bytes": backfill})
        except Exception:
            return self._arb_tail_cache
        self._arb_tail_off = size
        self._arb_tail_ts = now
        self._arb_tail_cache = rows
        return rows

    def _sleeve_arbiter_admission(self, sig: dict, now: float
                                  ) -> dict | None:
        """Deny verdict for Rules 0/1/3/4, else None. Tighten-only vs the
        configured class floors (the executor's uniform floor still binds
        above these); the arbiter can never admit what config denies."""
        asset = sig.get("asset")
        is_crypto = not ep.is_tradfi_asset(asset)
        side = str(sig.get("side") or "").lower()
        coh = sig.get("coherence")
        closes = [r for r in self._arb_journal_tail(now) if "pnl" in r]
        band = (self.drawdown.state.band if self.drawdown.state else None)
        headroom = (self.drawdown.headroom if self.drawdown.state else None)
        state = self.sleeve_arbiter.load()
        # floor_seen tracks the TRUE admission floor (symbol floor + class
        # floor bind downstream; each arbiter rule raises it below) so the
        # GIDEON firm penalty (P3/P6) stacks on top of the real bar.
        floor_seen = 0.0
        _sym_map = ep.parse_symbol_min_coh_map(
            getattr(self.config, "symbol_min_coh_fire", ""))
        if _sym_map:
            _, _sf = ep.symbol_min_coh_fire_verdict(
                coh, asset, sig.get("symbol"), floor_map=_sym_map)
            if _sf is not None and _sf > 0:
                floor_seen = max(floor_seen, float(_sf))
        if is_crypto:
            if bool(getattr(
                    self.config, "crypto_min_coh_fire_enabled", True)):
                floor_seen = max(floor_seen, float(getattr(
                    self.config, "crypto_min_coh_fire", 7.5) or 0.0))
        elif bool(getattr(
                self.config, "tradfi_min_coh_fire_enabled", True)):
            floor_seen = max(floor_seen, float(getattr(
                self.config, "tradfi_min_coh_fire", 0.0) or 0.0))
        # Rule 4 — auto-gambit register advance (arm/revive events ride
        # the journal from here; the register must move even when no
        # deny fires).
        if bool(getattr(self.config, "arb_gambit_enabled", True)):
            state, changed, event = sar.gambit_update(
                state, headroom=headroom, band=band,
                trigger_usd=float(getattr(
                    self.config, "arb_gambit_trigger_usd", 100.0) or 0.0),
                revive_wins=int(getattr(
                    self.config, "arb_gambit_revive_wins", 3) or 0),
                closes=closes, now=now,
                latch_clear=bool(getattr(
                    self.config, "arb_gambit_latch_clear_enabled", True)),
                scratch_usd=float(getattr(
                    self.config, "arb_gambit_scratch_usd", 1.0) or 0.0))
            if changed:
                self.sleeve_arbiter.save(state)
            if event:
                append_event(self.journal, {
                    "type": "sleeve_arbiter_gambit",
                    "asset": asset, "side": side, **event})
        gambit = sar.gambit_active(state)
        if gambit is not None:
            # Gambit admission: max-N concurrent + crypto at the gambit
            # floor (tradfi keeps its configured floor — the sleeve's
            # identity is untouched).
            max_pos = int(getattr(self.config, "arb_gambit_max_pos", 2) or 0)
            if max_pos > 0 and len(self.executor.open_brackets()) >= max_pos:
                return {"rule": "gambit_max_pos", "side": side,
                        "max_pos": max_pos}
            g_floor = float(getattr(
                self.config, "arb_gambit_coh_floor", 7.0) or 0.0)
            v = sar.side_floor_verdict(side, is_crypto, coh,
                                       buy_floor=g_floor,
                                       sell_floor=g_floor)
            if v is not None:
                v["rule"] = "gambit_coh_floor"
                return v
            # Governor 2026-12-05: stock signals fire gambits too, on the
            # tradfi coherence scale (4.0, not the crypto 7.0).
            if not is_crypto:
                _gtf = float(getattr(
                    self.config, "arb_gambit_tradfi_floor", 4.0) or 0.0)
                v = sar.gambit_tradfi_floor_verdict(coh, _gtf)
                if v is not None:
                    return v
                # Firm policies bind wounded seats too (P3/P6 tax them).
                return self._firm_policies_verdict(
                    sig, now, max(floor_seen, _gtf))
            # Firm policies bind wounded seats too (P3/P6 tax them).
            return self._firm_policies_verdict(
                sig, now, max(floor_seen, g_floor))
        # Rule 0 — per-side crypto floors (census: buy 7.0 / sell 6.5).
        if bool(getattr(self.config, "arb_side_floor_enabled", True)):
            _bf = float(getattr(
                self.config, "arb_crypto_buy_floor", 7.0) or 0.0)
            _sf0 = float(getattr(
                self.config, "arb_crypto_sell_floor", 6.5) or 0.0)
            v = sar.side_floor_verdict(
                side, is_crypto, coh, buy_floor=_bf, sell_floor=_sf0)
            if v is not None:
                return v
            if is_crypto:
                floor_seen = max(floor_seen, _bf if side == "buy" else _sf0)
        # Rule 3 — headroom-adaptive floor (near the wall, paying cohort
        # only). Dark equity plane → skip (fail-open).
        if (bool(getattr(self.config, "arb_headroom_floor_enabled", True))
                and headroom is not None):
            _trig3 = float(getattr(
                self.config, "arb_headroom_floor_usd", 40.0) or 0.0)
            _tgt3 = float(getattr(
                self.config, "arb_headroom_coh_target", 7.5) or 0.0)
            v = sar.headroom_floor_verdict(
                headroom, is_crypto, coh,
                trigger_usd=_trig3, target_floor=_tgt3)
            if v is not None:
                return v
            try:
                if _trig3 > 0 and float(headroom) < _trig3:
                    floor_seen = max(floor_seen, _tgt3)
            except (TypeError, ValueError):
                pass
        # Rule 1 — anti-flip lock (the giveback killer: a +$50 banked
        # side locks the opposite side for the cooloff).
        if bool(getattr(self.config, "arb_flip_lock_enabled", True)):
            deny, event, state, changed = sar.flip_lock_verdict_fn(
                state, side, closes, now,
                window_s=float(getattr(
                    self.config, "arb_flip_window_s", 14400.0) or 0.0),
                bank_usd=float(getattr(
                    self.config, "arb_flip_bank_usd", 50.0) or 0.0),
                cooloff_s=float(getattr(
                    self.config, "arb_flip_cooloff_s", 10800.0) or 0.0))
            if changed:
                self.sleeve_arbiter.save(state)
            if event:
                append_event(self.journal, {
                    "type": "sleeve_arbiter_flip_lock", **event})
            if deny is not None:
                return deny
        return self._firm_policies_verdict(sig, now, floor_seen)

    def _firm_policies_verdict(self, sig: dict, now: float,
                               floor_seen: float) -> dict | None:
        """GIDEON deny-only firm floor (CEO-3 P3/P5/P6, 2026-12-06) over the
        firm-filtered book_view plane. Peers only — the own flip lock
        denies absolutely via R1 and own losses cool off via M4'. P5
        concentration guard denies outright; P3/P6 penalties deny only
        when decisive (floor_seen <= coh < floor_seen + penalty) so a
        sub-floor signal keeps its own deny attribution. Fail-open: dark
        coh / dark plane / no fresh peers → admit."""
        cfg = self.config
        if not (bool(getattr(cfg, "firm_flip_broadcast_enabled", True))
                or bool(getattr(
                    cfg, "firm_concentration_guard_enabled", True))
                or bool(getattr(
                    cfg, "firm_sibling_loss_quar_enabled", True))):
            return None
        if not bool(getattr(cfg, "book_view_enabled", True)):
            return None
        asset = sig.get("asset")
        side = str(sig.get("side") or "").lower()
        view = self._filter_book_view(
            read_json(cfg.book_view_artifact, {}) or {})
        own = str(self.client.account_id or "acct1")
        if bool(getattr(cfg, "firm_concentration_guard_enabled", True)):
            deny = csf.concentration_deny(
                view, own, asset, side, now,
                wounded_headroom_usd=float(getattr(
                    cfg, "firm_wounded_headroom_usd", 40.0) or 0.0),
                min_firm_count=int(getattr(
                    cfg, "firm_conc_min_count", 3) or 0))
            if deny is not None:
                return deny
        pen, detail = csf.firm_floor_penalty(
            view, own, asset, side, now,
            flip_penalty=float(getattr(cfg, "firm_flip_penalty", 0.5) or 0.0),
            loss_penalty=float(getattr(cfg, "firm_loss_penalty", 0.5) or 0.0),
            penalty_cap=float(getattr(cfg, "firm_penalty_cap", 1.0) or 0.0),
            flip_enabled=bool(getattr(
                cfg, "firm_flip_broadcast_enabled", True)),
            loss_enabled=bool(getattr(
                cfg, "firm_sibling_loss_quar_enabled", True)))
        if pen <= 0:
            return None
        coh = None
        try:
            coh = float(sig.get("coherence"))
            if coh != coh:
                coh = None
        except (TypeError, ValueError):
            coh = None
        if coh is None:
            return None
        floor = max(0.0, float(floor_seen or 0.0))
        if floor <= coh < floor + pen:
            return {"rule": "firm_floor_penalty", "penalty": pen,
                    "floor": floor, "coh": coh, **detail}
        return None

    def _execute_signal(self, sig: dict) -> str:
        """Returns "resolved" (terminal — id burned) or "unresolved"
        (the attempt never happened — e.g. dark drawdown plane; the id
        stays re-firable)."""
        # Auth circuit breaker (2026-11-24): venue auth/5xx failures mean
        # the management plane is blind (the 9h dead-key outage ran live
        # brackets unwatched). Adding NEW risk while blind is the silent
        # breach template — stand down and leave the id re-firable.
        # PROP_AUTH_BREAKER_N=0 → off (legacy bit-for-bit).
        _brk_n = int(getattr(self.config, "auth_breaker_max_fails", 5) or 0)
        if _brk_n > 0:
            _fails = int(getattr(self.client, "consecutive_failures", 0) or 0)
            if _fails >= _brk_n:
                _now0 = time.time()
                if _now0 - getattr(self, "_auth_breaker_log_ts", 0.0) >= 300.0:
                    self._auth_breaker_log_ts = _now0
                    append_event(self.journal, {
                        "type": "auth_breaker_standdown",
                        "consecutive_failures": _fails,
                        "threshold": _brk_n,
                        "asset": sig.get("asset"), "side": sig.get("side")})
                return "unresolved"
        # Rebuild conveyor signal splice: refresh the coherence cache on
        # EVERY tapped signal + reprice/flip armed lineages (no-op when
        # rebuild_enabled is off or no lineage covers the asset).
        self.executor.rebuild_on_signal(
            sig["asset"], sig["side"], sig.get("coherence"),
            sig.get("entry_ref"))
        held = next((b for b in self.executor.open_brackets()
                     if b["asset"] == sig["asset"]), None)
        if held is not None:
            # The reload graph edge: fresh same-direction signal on a HELD
            # bracket. Live evidence 2026-11-08: skipped signals were never
            # better-priced — the money class is the matured high-coherence
            # reload into a PROVEN trade, funded from harvested risk only.
            if (held["side"] == sig["side"]
                    and self.config.profile == "evaluation"):
                # G1 on reloads (2026-11-22): a runner whose TRUE stop
                # risk already eats the company 1% bind must not pyramid
                # further (TRX specimen: $7.33 stamp vs ~$90 true).
                # Missing true_risk → fail-open (never reloaded yet).
                if bool(getattr(self.config, "portfolio_risk_gate_enabled",
                                True)) and bool(getattr(
                        self.config, "book_view_enabled", True)):
                    _tr = None
                    try:
                        _tr = float(held.get("true_risk_usd"))
                    except (TypeError, ValueError):
                        _tr = None
                    if _tr is not None:
                        _cap, _cap_d = fg.portfolio_cap_usd(
                            self._filter_book_view(
                                read_json(self.config.book_view_artifact, {})
                                or {}),
                            str(self.client.account_id or "acct1"),
                            getattr(self.drawdown.state, "equity", None)
                            if self.drawdown.state else None,
                            frac=float(getattr(
                                self.config, "portfolio_risk_frac", 0.01)
                                or 0.0))
                        if _cap is not None and _tr >= _cap:
                            append_event(self.journal, {
                                "type": "reload_refused_portfolio_cap",
                                "id": sig["id"],
                                "semantic_id": held.get("semantic_id"),
                                "asset": held.get("asset"),
                                "true_risk_usd": _tr, **_cap_d})
                            return "resolved"
                res = self.executor.reload_bracket(
                    held, sig.get("coherence"), sig["entry_ref"],
                    fresh_stop=sig.get("stop_price"))
                append_event(self.journal, {
                    "type": "tap_reload", "id": sig["id"],
                    "asset": sig["asset"], "side": sig["side"],
                    "coherence": sig.get("coherence"),
                    "ok": res.ok, "reason": res.reason})
                return "resolved"
            append_event(self.journal, {
                "type": "tap_skip_open", "asset": sig["asset"], "id": sig["id"]})
            return "resolved"
        # M4' post-loss cooloff consult (admission path): refuse same
        # (asset, side) for full TTL AND opposite-side on same asset for
        # asset_ttl_s (W4: stops NBIS buy<->sell flip thrash).
        _now = time.time()
        _pl_reason, _pl_detail = plc.cooloff_verdict(
            bool(getattr(self.config, "post_loss_cooloff_enabled", True)),
            self._post_loss_latches, sig["asset"], sig["side"], _now,
            asset_ttl_s=float(getattr(
                self.config, "post_loss_cooloff_asset_ttl_s", 900.0) or 0.0))
        if _pl_reason:
            self._post_loss_latches = plc.note_cooloff_block(
                self._post_loss_latches, sig["asset"], sig["side"],
                key=_pl_detail.get("latch_key"))
            atomic_write_json(self._post_loss_path, self._post_loss_latches)
            append_event(self.journal, {
                "type": plc.COOLOFF_BLOCK, "id": sig["id"],
                "coherence": sig.get("coherence"), **_pl_detail})
            return "resolved"
        # Re-entry close-epoch latch (WS-A build 3): a fresh stop-class /
        # external close refuses the same (symbol, side) inside the TTL.
        _rl_reason, _rl_detail = rl.reentry_verdict(
            bool(getattr(self.config, "reentry_latch_enabled", True)),
            (self.executor._registry() or {}).get("brackets"),
            sig["asset"], sig["side"], _now,
            ttl_s=float(getattr(self.config, "reentry_latch_ttl_s", 1800.0)
                        or 1800.0))
        if _rl_reason:
            append_event(self.journal, {
                "type": rl.REENTRY_BLOCK, "id": sig["id"],
                "coherence": sig.get("coherence"), **_rl_detail})
            return "resolved"
        # Opposite-reload latch (§0.C): after family_flip T2 bank, deny
        # same (asset,side) until age + cheaper mark + coh. Kill
        # PROP_OPPOSITE_RELOAD=0.
        _or_reason, _or_detail = opreload.opposite_reload_verdict(
            bool(getattr(self.config, "opposite_reload_enabled", True)),
            (self.executor._registry() or {}).get("brackets"),
            sig["asset"], sig["side"], _now,
            mark=(sig.get("mark") or sig.get("price")),
            atr=sig.get("atr"),
            coherence=sig.get("coherence"),
            min_age_s=float(getattr(
                self.config, "opposite_reload_min_age_s", 300.0) or 300.0),
            atr_mult=float(getattr(
                self.config, "opposite_reload_atr_mult", 0.25) or 0.25),
            coh_min=float(getattr(
                self.config, "opposite_reload_coh_min", 3.5) or 3.5))
        if _or_reason:
            append_event(self.journal, {
                "type": opreload.OPPOSITE_RELOAD_BLOCK, "id": sig["id"],
                "coherence": sig.get("coherence"), **_or_detail})
            return "resolved"
        # E2 tape-emotion admission LIVE: EXPANSION veto + EXHAUSTION /
        # family refractory. TRIGGER no act. Fail-OPEN when hist dark.
        # Lever 1: all venues (ns_stock/ft/mfp) when all_venues=True.
        # Separate from BOOK retreat (coh_retreat / family_flip).
        if (bool(getattr(self.config, "venue_trend_z_enabled", True))
                and vtz.admission_refractory_allowed(
                    getattr(self.config, "venue", ""),
                    all_venues=bool(getattr(
                        self.config,
                        "venue_trend_admission_all_venues_enabled", True)))
                and bool(getattr(
                    self.config, "venue_trend_lifecycle_actuate", True))):
            try:
                _adm_ph = self._trend_phase_for(sig["asset"], now=_now)
                _life_on = bool(getattr(
                    self.config, "venue_trend_lifecycle_enabled", True))
                _exh = (vtz.exhaustion_reentry_block(_adm_ph, sig["side"])
                        if _life_on else None)
                if _exh is None:
                    _exh = vtz.family_refractory_block(
                        self._venue_family_cooloffs,
                        family_of(sig["asset"]), sig["side"], _now)
                if _exh is not None:
                    append_event(self.journal, {
                        "type": "venue_trend_refractory_block",
                        "id": sig["id"], "asset": sig["asset"],
                        "side": sig["side"],
                        "coherence": sig.get("coherence"), **_exh})
                    return "resolved"
                _aft_s = float(getattr(
                    self.config, "venue_trend_aftermath_s", 600.0) or 600.0)
                _adm_vt = vtz.veto_check(
                    self._venue_trend_row(
                        sig["asset"], now=_now,
                        max_age_s=min(120.0, _aft_s) if _aft_s > 0 else 120.0),
                    sig["side"],
                    threshold=float(getattr(
                        self.config, "venue_trend_abort_score", 0.75)
                        or 0.75))
                if (_adm_vt is not None
                        and vtz.abort_armed(_adm_ph, _life_on)):
                    append_event(self.journal, {
                        "type": "venue_trend_veto",
                        "id": sig["id"], "asset": sig["asset"],
                        "side": sig["side"],
                        "phase": (_adm_ph or {}).get("phase"),
                        "coherence": sig.get("coherence"), **_adm_vt})
                    return "resolved"
            except Exception:
                pass
        # E3 H0→H1→H2→H4 belief veto LIVE. Fail-OPEN dark. Never events.jsonl.
        if (bool(getattr(self.config, "arbiter_edge_enabled", True))
                and bool(getattr(
                    self.config, "arbiter_edge_actuate", True))):
            try:
                _ae = aedge.veto_for_candidate(
                    read_json(self.config.arbiter_edge_artifact, None),
                    family=family_of(sig["asset"]),
                    side=sig["side"],
                    trend_phase=(
                        (self._venue_trend_phases.get(sig["asset"])
                         or {}).get("phase")),
                    dominant_tier=sig.get("dominant_tier"),
                    regime=sig.get("regime"),
                    now=_now,
                    loss_veto_artifact=read_json(
                        self.config.loss_veto_artifact, None),
                    phase_stats_artifact=read_json(
                        self.config.trend_phase_stats_artifact, None),
                    h4_skip_quiet=bool(getattr(
                        self.config, "arbiter_edge_h4_skip_quiet", True)))
                if _ae is not None:
                    append_event(self.journal, {
                        "type": aedge.ARBITER_EDGE_BLOCK,
                        "id": sig["id"], "asset": sig["asset"],
                        "side": sig["side"],
                        "coherence": sig.get("coherence"), **_ae})
                    return "resolved"
            except Exception:
                pass
        # Company conflict block (Phase-2, CEO 2026-11-18 item 3b — LIVE,
        # Governor 2026-11-18): refuse a fresh entry when a peer sleeve
        # holds the OPPOSITE side of this asset. Fail-OPEN on stale peer
        # (>120s) or unreadable view — conflict cost is fee drag, not
        # ruin. Blocks entries only; never touches exits.
        if (bool(getattr(self.config, "company_conflict_block_enabled",
                         True))
                and bool(getattr(self.config, "book_view_enabled", True))):
            _cc_view = self._filter_book_view(
                read_json(self.config.book_view_artifact, {}) or {})
            _cc = bv.conflict_for_entry(
                _cc_view, str(self.client.account_id or "acct1"),
                sig["asset"], sig["side"], _now)
            if _cc is not None:
                append_event(self.journal, {
                    "type": "company_conflict_block", "id": sig["id"],
                    "coherence": sig.get("coherence"), **_cc})
                return "resolved"
        # X1 twin refuse (D4, 2026-11-18 census: 19 same-side duplicate
        # pairs — turbo+ns_crypto TRX/BTC, ns_stock+ns_archer2 XYZ100,
        # fired ≤1s apart). One thesis → one risk across the company.
        # Under the D1 flock: consult same-side (position OR ≤120s
        # intent), else stamp own intent BEFORE placing — closes the
        # sub-publish-cadence race. Blocks entries only; fail-OPEN on
        # stale peers / unreadable view / any fault.
        # WHY max_positions>0: wind-down seats (MAX=0: demo, ft_crypto)
        # never place — their stamped intents would twin-block peers for
        # up to 120s for a trade that will never exist.
        # E1-W1 (2026-11-19): the consult refuses early and cheap; the
        # intent stamp is deferred to the pre-place gate below so a signal
        # doomed by kant/comove/capital never casts a phantom 120s block
        # on peers. Kill PROP_TWIN_STAMP_AFTER_VETO=0 → legacy
        # stamp-at-consult.
        _tw = self._twin_gate(sig, _now, stamp=not bool(getattr(
            self.config, "twin_stamp_after_veto_enabled", True)))
        if _tw is not None:
            append_event(self.journal, {
                "type": "company_twin_block", "id": sig["id"],
                "coherence": sig.get("coherence"), **_tw})
            return "resolved"
        # Per-symbol fire floor (WS-A build 5): symbol-specific > class
        # floor. Consulted here (admission ownership) — the executor's
        # class-floor consult site is WS-B-owned.
        _sym_reason, _sym_floor = ep.symbol_min_coh_fire_verdict(
            sig.get("coherence"), sig.get("asset"), sig.get("symbol"),
            floor_map=ep.parse_symbol_min_coh_map(
                getattr(self.config, "symbol_min_coh_fire", "")))
        if _sym_reason:
            append_event(self.journal, {
                "type": "tap_signal", "id": sig["id"], "asset": sig["asset"],
                "side": sig["side"], "risk_usd": 0.0,
                "coherence": sig.get("coherence"),
                "symbol_floor": _sym_floor,
                "ok": False, "reason": _sym_reason})
            return "resolved"
        # Sleeve arbiter (Governor 2026-12-05): tighten-only deny verdicts
        # AFTER the configured floors, BEFORE budget commit — per-side
        # crypto floors (census buy 7.0 / sell 6.5), anti-flip lock, the
        # headroom-adaptive floor, and the auto-gambit admission mode.
        # Kill PROP_SLEEVE_ARBITER=0 → pre-module bit-for-bit; any fault
        # journals sleeve_arbiter_error and ADMITS (fail-open).
        if bool(getattr(self.config, "sleeve_arbiter_enabled", True)):
            try:
                _arb = self._sleeve_arbiter_admission(sig, _now)
            except Exception as _arb_exc:
                append_event(self.journal, {
                    "type": "sleeve_arbiter_error", "id": sig["id"],
                    "error": str(_arb_exc)[:200]})
                _arb = None
            if _arb is not None:
                append_event(self.journal, {
                    "type": f"sleeve_arbiter_{_arb.get('rule')}_deny",
                    "id": sig["id"], "asset": sig["asset"],
                    "side": sig["side"],
                    "coherence": sig.get("coherence"), **_arb})
                return "resolved"
        if self.config.overflow_only:
            # Overflow account (Governor 2026-11-08): a fresh signal is
            # ours ONLY when every peer covering its class is at max
            # positions. Reloads on brackets we already hold are exempt
            # (the held branch above returned first). KingdomView Phase 1:
            # read shared view OR legacy peer files; stale view → standby.
            now = time.time()
            legacy = [read_json(Path(p.strip()))
                      for p in self.config.overflow_peers.split(",")
                      if p.strip()]
            view = None
            if self.config.kingdom_view_enabled:
                view = kv.read_kingdom_view(
                    self.config.kingdom_view_artifact, read_json=read_json)
            snaps = kv.resolve_overflow_snaps(
                view_enabled=self.config.kingdom_view_enabled,
                view=view, legacy_snaps=legacy, now=now,
                stale_s=self.config.overflow_stale_s,
                own_account_id=str(self.client.account_id or ""))
            if not ep.overflow_verdict(
                    snaps, sig["asset"].startswith("xyz:"), now,
                    self.config.overflow_stale_s):
                append_event(self.journal, {
                    "type": "tap_overflow_standby", "id": sig["id"],
                    "asset": sig["asset"], "side": sig["side"],
                    "coherence": sig.get("coherence")})
                return "resolved"
        if self.drawdown.state is None:
            # Dark equity plane — the attempt never happened; the tap id
            # must NOT be burned (re-firable after the plane lights).
            return "unresolved"
        # Jellyfish LOCKED mute (2026-12-01): LOCKED/BREACHED seats do not
        # spend surplus/capital_block energy — journal standby, no place.
        # Open-book management continues in equity_poll/reconcile.
        if (bool(getattr(self.config, "locked_surplus_mute_enabled", True))
                and getattr(self.drawdown.state, "band", None)
                in ("LOCKED", "BREACHED")):
            append_event(self.journal, {
                "type": "locked_surplus_mute",
                "id": sig["id"], "asset": sig["asset"],
                "side": sig["side"],
                "coherence": sig.get("coherence"),
                "band": self.drawdown.state.band,
                "block_class": sig.get("block_class"),
            })
            return "resolved"
        # G3 formation circuit breaker (2026-11-22 $75 plan): Σ fresh
        # day_realized across the company ≤ threshold → admission
        # stand-down until the UTC day rolls (peer rows reset on their
        # own budget roll). Management/exits untouched. Fail-OPEN on a
        # broken plane; kill PROP_FORMATION_BREAKER=0.
        if (bool(getattr(self.config, "formation_breaker_enabled", True))
                and bool(getattr(self.config, "book_view_enabled", True))):
            _brk, _brk_d = fg.breaker_active(
                self._filter_book_view(
                    read_json(self.config.book_view_artifact, {}) or {}),
                str(self.client.account_id or "acct1"),
                getattr(self.budget.state, "realized", None)
                if self.budget.state else None,
                threshold=float(getattr(
                    self.config, "formation_breaker_threshold_usd",
                    -250.0)),
                now=_now)
            if _brk:
                if _now - self._formation_brake_ts >= 300.0:
                    self._formation_brake_ts = _now
                    append_event(self.journal, {
                        "type": "formation_breaker_block", "id": sig["id"],
                        "asset": sig["asset"], "side": sig["side"],
                        "coherence": sig.get("coherence"), **_brk_d})
                return "resolved"
        # Founding §12.2 → §12.3 → §12.1 LIVE company fascia (2026-12-01):
        # crisis-first order — harvest_fascia BEFORE anti_lock so metal
        # risk-off hedges under BTC/ETH cascade are not killed by
        # same-side lock (audit polymath). Then anti-lock, then index
        # basket. Kills: PROP_HARVEST_FASCIA / PROP_ANTI_LOCK /
        # PROP_INDEX_BASKET_GATE. Fail-OPEN on dark book_view / cascade.
        if bool(getattr(self.config, "harvest_fascia_enabled", True)):
            _harv = csh.harvest_admission_verdict(
                True, sig.get("asset") or "", sig.get("side"),
                str(getattr(self.config, "asset_class", "all") or "all"),
                self._hl_cascade_scores() if hasattr(
                    self, "_hl_cascade_scores") else None,
                float(getattr(
                    self.config, "harvest_fascia_floor", 0.75) or 0.75))
            if _harv:
                append_event(self.journal, {
                    "type": "harvest_fascia_block", "id": sig["id"],
                    "asset": sig.get("asset"), "side": sig.get("side"),
                    "coherence": sig.get("coherence"), "reason": _harv})
                return "resolved"
        if bool(getattr(self.config, "book_view_enabled", True)):
            _hv_view = self._filter_book_view(
                read_json(self.config.book_view_artifact, {}) or {})
            _hv_sleeve = str(self.client.account_id or "acct1")
            if bool(getattr(self.config, "anti_lock_enabled", True)):
                _al_reason, _al_d = sal.anti_lock_verdict(
                    True,
                    bool(getattr(
                        self.config, "anti_lock_block_enabled", True)),
                    _hv_view, _hv_sleeve, sig.get("side"),
                    now=_now,
                    min_sleeves=int(getattr(
                        self.config, "anti_lock_min_sleeves", 3) or 3),
                    candidate_asset=sig.get("asset"))
                if _al_d.get("warn") and (_now - self._anti_lock_warn_ts
                                          >= 300.0):
                    self._anti_lock_warn_ts = _now
                    append_event(self.journal, {
                        "type": "anti_lock_warn", "id": sig["id"],
                        "asset": sig.get("asset"), "side": sig.get("side"),
                        "coherence": sig.get("coherence"), **_al_d})
                if _al_reason:
                    append_event(self.journal, {
                        "type": "anti_lock_block", "id": sig["id"],
                        "asset": sig.get("asset"), "side": sig.get("side"),
                        "coherence": sig.get("coherence"),
                        "reason": _al_reason, **_al_d})
                    return "resolved"
            if bool(getattr(self.config, "index_basket_enabled", True)):
                _ibc = ib.company_index_basket_verdict(
                    True, sig.get("asset") or "", sig.get("side"),
                    _hv_view, _hv_sleeve, now=_now)
                if _ibc:
                    append_event(self.journal, {
                        "type": "index_basket_company_block",
                        "id": sig["id"], "asset": sig.get("asset"),
                        "side": sig.get("side"),
                        "coherence": sig.get("coherence"),
                        "reason": _ibc})
                    return "resolved"
        # Formation tag (draft board, telemetry): would-be unit + edge point
        # ride the tap/registry/close events so the war council can grade
        # each rank before new money moves. Never gates, never sizes.
        _fm_tag = fm.formation_tag_for_signal(
            sig,
            enabled=bool(getattr(self.config, "formation_tagging_enabled",
                                 True)),
            cavalry_armed=bool(getattr(self.config, "formation_cavalry_armed",
                                       False)))
        # Phase D2: park → giant promote (kill OFF = bit-for-bit park).
        if _fm_tag and bool(getattr(
                self.config, "formation_park_promote_enabled", False)):
            _fm_tag = fm.park_promote_verdict(
                _fm_tag, sig.get("coherence"),
                enabled=True,
                min_coh=float(getattr(
                    self.config, "formation_park_promote_min_coh", 3.5)
                    or 3.5))
        _fm_fields = ({
            "formation_unit": _fm_tag.get("unit"),
            "edge_point": _fm_tag.get("edge_point"),
            **({"park_promoted": True} if _fm_tag.get("park_promoted")
               else {}),
        } if _fm_tag else {})
        # Archer slot doctrine: expendable probes/shorts never squat the
        # reserve slot(s) a Giant/Cavalry needs. Shadow-first: default
        # journals formation_slot_standby; LIVE via PROP_FORMATION_ARCHER_SLOT_LIVE=1.
        if _fm_tag:
            _slot_reason = fm.archer_slot_verdict(
                _fm_tag, len(self.executor.open_brackets()),
                self.config.max_positions,
                int(getattr(self.config, "slot_reserve_slots", 1) or 1))
            if _slot_reason:
                append_event(self.journal, {
                    "type": "formation_slot_standby", "id": sig["id"],
                    "asset": sig["asset"], "side": sig["side"],
                    "coherence": sig.get("coherence"), **_fm_fields})
                if bool(getattr(self.config, "formation_archer_slot_live",
                                False)):
                    return "resolved"
        ladder = DEFAULT_LADDER
        risk = self.budget.risk_cap(self.drawdown.mult)
        # Sleeve-arbiter sizing snapshot (bound HERE at function level so
        # splice B and the post-clip floor below can read it regardless of
        # profile — the gambit pre-check inside the evaluation branch fills
        # it; one disk read per admission).
        _arb_state = None
        _gambit_on = None
        if self.config.profile == "evaluation":
            # H4 spent-threshold arm (pre-place): concentration latch when
            # day budget already mostly consumed — probe-only thereafter.
            if (bool(getattr(self.config, "day_budget_latch_enabled", True))
                    and self.budget.state and not self._day_latched()):
                spent = ep.day_budget_spent_frac(
                    self.budget.state.budget, self.budget.remaining)
                spent_reason = ep.day_budget_latch_arm_verdict(
                    self.config.profile, True, spent_frac=spent,
                    spent_threshold=float(getattr(
                        self.config, "day_budget_latch_spent_threshold", 0.70)
                        or 0.70))
                if spent_reason:
                    self._arm_day_latch(
                        spent_reason, spent_frac=spent,
                        budget=self.budget.state.budget,
                        remaining=self.budget.remaining)
            _eq = None
            if self.drawdown.state is not None:
                try:
                    _eq = float(self.drawdown.state.equity)
                except (TypeError, ValueError):
                    _eq = None
            # Per-class big-bet bar (Governor 2026-11-15): stocks never
            # print crypto-scale coherence; xyz: resolves to its own bar.
            _sig_ts = None
            try:
                _sig_ts = float(sig.get("ts_ms")) / 1000.0
            except (TypeError, ValueError):
                _sig_ts = None
            _coh_big = ep.coh_big_for(
                sig.get("asset"), _sig_ts, base=self.config.eval_coh_big,
                tradfi=getattr(self.config, "eval_coh_big_tradfi", None),
                tradfi_usopen=getattr(
                    self.config, "eval_coh_big_tradfi_usopen", None))
            # DEFENSIVE band admits giant-class only (2026-12-04, Governor
            # chop-bleed order): probe-class entries in chop were the Dec-3
            # bleed (5 stock probes ≈ −$80 at the tradfi floor while the
            # band read DEFENSIVE). Kill PROP_DEFENSIVE_PROBE_DENY=0.
            _band_now = getattr(self.drawdown.state, "band", None)
            if ep.defensive_probe_deny_verdict(
                    _band_now, sig.get("coherence"), _coh_big,
                    enabled=bool(getattr(
                        self.config, "defensive_probe_deny_enabled", True))):
                append_event(self.journal, {
                    "type": "defensive_probe_deny", "id": sig["id"],
                    "asset": sig.get("asset"), "side": sig.get("side"),
                    "coherence": sig.get("coherence"),
                    "coh_big": _coh_big, "band": _band_now})
                return "resolved"
            eval_risk = ep.risk_for_signal(
                self.config.profile, sig.get("coherence"),
                self.budget.remaining, self.drawdown.headroom,
                self.config.hard_zero_headroom_usd, self.drawdown.mult,
                self.config.r_base_usd, self.config.eval_trend_budget_usd,
                _coh_big, self.config.eval_coh_max,
                self.config.eval_risk_frac,
                asset=sig.get("asset"),
                tradfi_min_enabled=bool(getattr(
                    self.config, "eval_tradfi_min_risk_enabled", False)),
                tradfi_min_risk=float(getattr(
                    self.config, "eval_tradfi_min_risk_usd", 14.0) or 14.0),
                crypto_min_enabled=bool(getattr(
                    self.config, "eval_crypto_min_risk_enabled", False)),
                crypto_min_risk=float(getattr(
                    self.config, "eval_crypto_min_risk_usd", 7.0) or 7.0),
                day_latched=self._day_latched(),
                equity=_eq,
                tradfi_account_risk_enabled=bool(getattr(
                    self.config, "eval_tradfi_account_risk_enabled", True)),
                tradfi_account_risk_frac=float(getattr(
                    self.config, "eval_tradfi_account_risk_frac", 0.005)
                    or 0.005),
                min_viable_enabled=bool(getattr(
                    self.config, "min_viable_deny_enabled", True)),
                min_viable_usd=float(getattr(
                    self.config, "min_viable_risk_usd", 7.0) or 7.0))
            if eval_risk is not None:
                # Crumb miner register (2026-11-24): the min-viable deny
                # zeroed a remaining-clamped dust risk — journal once per
                # signal so crumb denial is distinguishable from a hard
                # zero / empty budget standdown.
                if (eval_risk == 0.0 and self.budget.state is not None
                        and self.budget.remaining > 0.0
                        and bool(getattr(
                            self.config, "min_viable_deny_enabled", True))):
                    append_event(self.journal, {
                        "type": "min_viable_deny", "id": sig["id"],
                        "asset": sig["asset"], "side": sig["side"],
                        "coherence": sig.get("coherence"),
                        "remaining": self.budget.remaining,
                        "headroom": self.drawdown.headroom,
                    })
                risk = eval_risk
            # ATS-96 sleeve coh size bump — slight 1.25–1.5× above measured
            # journal thresholds; day budget / headroom / trend ceiling clamp.
            # Kill PROP_COH_SIZE_BUMP=0 → skip (risk_for_signal bit-for-bit).
            if (bool(getattr(self.config, "coh_size_bump_enabled", True))
                    and risk > 0):
                _pre_bump = float(risk)
                risk, _bump_mult = ep.apply_coherence_size_bump(
                    risk, sig.get("coherence"),
                    enabled=True,
                    asset=sig.get("asset"),
                    tradfi_threshold=float(getattr(
                        self.config, "coh_size_bump_tradfi_threshold", 3.5)
                        or 3.5),
                    tradfi_mult=float(getattr(
                        self.config, "coh_size_bump_tradfi_mult", 1.40)
                        or 1.40),
                    crypto_threshold=float(getattr(
                        self.config, "coh_size_bump_crypto_threshold", 7.5)
                        or 7.5),
                    crypto_mult=float(getattr(
                        self.config, "coh_size_bump_crypto_mult", 1.25)
                        or 1.25),
                    day_latched=self._day_latched(),
                    remaining=self.budget.remaining,
                    headroom=self.drawdown.headroom,
                    hard_zero=self.config.hard_zero_headroom_usd,
                    r_max=self.config.eval_trend_budget_usd,
                    formation_unit=(_fm_tag or {}).get("unit"),
                    edge_gate_enabled=bool(getattr(
                        self.config, "coh_size_bump_edge_gate_enabled",
                        True)),
                    edge_min_coh=float(getattr(
                        self.config, "coh_size_bump_edge_min_coh", 4.5)
                        or 4.5))
                if _bump_mult > 1.0 and risk > _pre_bump:
                    append_event(self.journal, {
                        "type": "coherence_size_bumped",
                        "id": sig["id"],
                        "asset": sig["asset"],
                        "side": sig["side"],
                        "coherence": sig.get("coherence"),
                        "risk_pre": _pre_bump,
                        "risk_usd": risk,
                        "bump_mult": _bump_mult,
                        "formation_unit": (_fm_tag or {}).get("unit"),
                        "sleeve": ("tradfi" if str(
                            sig.get("asset") or "").startswith("xyz:")
                            else "crypto"),
                    })
            # Edge boost (2026-11-17) — profit mirror of loss_veto: the
            # same cohort artifact arms a bounded size multiplier on
            # proven-positive cohorts. Spliced BEFORE the rho box so the
            # headroom clamp still binds — a boost can never exceed
            # headroom. Kill PROP_EDGE_BOOST=0 → legacy sizing bit-for-bit.
            # C12 symmetry: edge_boost_requires_veto (default on) stands
            # the boost down when the loss-veto side is disabled — the
            # artifact's negative side must be armed for its positive side
            # to be trusted. vetoed_recently quarantine: a cohort vetoed
            # within edge_boost_veto_quarantine_s cannot be boosted on the
            # evidence that just punished it.
            if (bool(getattr(self.config, "edge_boost_enabled", True))
                    and risk > 0
                    and (not bool(getattr(
                        self.config, "edge_boost_requires_veto", True))
                         or bool(getattr(
                             self.config, "loss_veto_enabled", True)))):
                _eb_art = read_json(self.config.loss_veto_artifact)
                if ls.artifact_fresh(_eb_art):
                    _eb_key = eb.key_for(
                        _eb_art, asset=sig.get("asset"),
                        side=sig.get("side"),
                        family=family_of(sig["asset"]) if sig.get("asset")
                        else None,
                        asset_grain=bool(getattr(
                            self.config, "loss_veto_asset_grain_enabled",
                            True)))
                    if _eb_key is not None and not eb.vetoed_recently(
                            _eb_art, _eb_key, now=_now,
                            quarantine_s=float(getattr(
                                self.config, "edge_boost_veto_quarantine_s",
                                0.0) or 0.0)):
                        if bool(getattr(
                                self.config, "edge_boost_r_based_enabled",
                                True)):
                            _eb_mult, _eb_row = eb.boost_for_r(
                                (_eb_art.get("stats") or {}), _eb_key,
                                min_n=int(getattr(
                                    self.config, "edge_boost_min_n", 5)
                                    or 5),
                                min_r=float(getattr(
                                    self.config, "edge_boost_min_r", 0.10)
                                    or 0.10),
                                cap=float(getattr(
                                    self.config, "edge_boost_max_mult", 1.5)
                                    or 1.5),
                                full_n=int(getattr(
                                    self.config, "edge_boost_full_n", 20)
                                    or 20))
                        else:
                            _eb_mult, _eb_row = eb.boost_for(
                                (_eb_art.get("stats") or {}), _eb_key,
                                min_n=int(getattr(
                                    self.config, "edge_boost_min_n", 5)
                                    or 5),
                                min_expectancy=float(getattr(
                                    self.config, "edge_boost_min_expectancy",
                                    0.5) or 0.5),
                                cap=float(getattr(
                                    self.config, "edge_boost_max_mult", 1.5)
                                    or 1.5))
                        if _eb_mult > 1.0:
                            _eb_pre = float(risk)
                            risk = risk * _eb_mult
                            append_event(self.journal, {
                                "type": "edge_boost_applied",
                                "id": sig["id"], "asset": sig["asset"],
                                "side": sig["side"],
                                "coherence": sig.get("coherence"),
                                "cohort": _eb_key,
                                "cohort_n": _eb_row.get("n"),
                                "cohort_n_r": _eb_row.get("n_r"),
                                "shrunk_expectancy": _eb_row.get(
                                    "shrunk_expectancy"),
                                "shrunk_expectancy_r": _eb_row.get(
                                    "shrunk_expectancy_r"),
                                "risk_pre": _eb_pre, "risk_usd": risk,
                                "boost_mult": _eb_mult})
            # Phase D1: formation unit → R$ mult (archer/park haircut).
            # Kill PROP_FORMATION_SIZE=0 → risk bit-for-bit. Spliced BEFORE
            # rho so the box still binds the scaled ticket.
            if (bool(getattr(self.config, "formation_size_enabled", False))
                    and risk > 0 and _fm_tag):
                _fm_pre = float(risk)
                _fm_mults = fm.parse_unit_risk_mults(getattr(
                    self.config, "formation_size_mults", "") or "")
                risk, _fm_m = fm.apply_formation_risk(
                    risk, _fm_tag, enabled=True, mults=_fm_mults)
                if _fm_m != 1.0 and risk != _fm_pre:
                    append_event(self.journal, {
                        "type": "formation_size_applied",
                        "id": sig["id"], "asset": sig["asset"],
                        "side": sig["side"],
                        "coherence": sig.get("coherence"),
                        **_fm_fields,
                        "risk_pre": _fm_pre, "risk_usd": risk,
                        "unit_mult": _fm_m})
            # Gambit pre-check (2026-12-05 dead-band fix): while the
            # auto-gambit is armed it IS the sizing policy (the Governor's
            # $35 breach-or-revive ruling) — the M8 rho clamp below would
            # deny/resize the pre-gambit risk before splice B can apply
            # the override (live: mfp_crypto 50 m8_rho_deny, zero
            # gambit_size events). Fail-open on any fault. The state load
            # fills the function-level _arb_state cache so splice B reuses
            # this snapshot (one disk read per admission; kill-switch off
            # → no load, rho-box runs bit-for-bit).
            if bool(getattr(self.config, "sleeve_arbiter_enabled", True)):
                try:
                    _arb_state = self.sleeve_arbiter.load()
                    if bool(getattr(
                            self.config, "arb_gambit_enabled", True)):
                        _gambit_on = sar.gambit_active(_arb_state)
                except Exception:
                    _arb_state = None
                    _gambit_on = None
            # M8 rho-box clamp (quant-confirmed turbo2): risk ≤ rho ×
            # remaining headroom above the kill floor; sub-min-viable →
            # DENY. Kill/rho<=0 → legacy chain bit-for-bit. Suppressed
            # while the gambit is armed (splice B owns risk then).
            if (bool(getattr(self.config, "rho_box_enabled", True))
                    and risk > 0 and _gambit_on is None):
                _hr = (self.drawdown.headroom
                       if self.drawdown.state is not None else None)
                _risk_pre = float(risk)
                risk, _rho_v = ep.rho_box_clamp(
                    risk, _hr,
                    rho=float(getattr(self.config, "rho_box", 0.12) or 0.0),
                    min_viable=float(getattr(
                        self.config, "rho_box_min_viable_usd", 7.0) or 7.0),
                    enabled=True)
                if _rho_v == "deny":
                    append_event(self.journal, {
                        "type": "m8_rho_deny", "id": sig["id"],
                        "asset": sig["asset"], "side": sig["side"],
                        "coherence": sig.get("coherence"),
                        "risk_before": _risk_pre, "headroom": _hr})
                    return "resolved"
                if _rho_v == "resize":
                    append_event(self.journal, {
                        "type": "m8_rho_resize", "id": sig["id"],
                        "asset": sig["asset"], "side": sig["side"],
                        "coherence": sig.get("coherence"),
                        "risk_before": _risk_pre, "risk_after": risk,
                        "headroom": _hr})
                elif _rho_v == "unknown":
                    # Dark drawdown plane — throttled note, legacy result.
                    if _now - self._m8_unknown_ts >= 300.0:
                        self._m8_unknown_ts = _now
                        append_event(self.journal, {
                            "type": "m8_headroom_unknown",
                            "asset": sig["asset"]})
            # Big-bet denser TP ladder (institutional scale-out); probes
            # keep EVAL_LADDER. Crypto + PROP_CRYPTO_TP_TIGHTEN → slight
            # tighter EVAL_*_CRYPTO (turbo rotation). xyz:/kill OFF keep
            # legacy EVAL_LADDER bit-for-bit (turbo2 stocks untouched).
            ladder = ep.ladder_for_signal(
                self.config.profile, sig.get("coherence"),
                big_bet_ladder_enabled=bool(getattr(
                    self.config, "big_bet_ladder_enabled", True)),
                coh_big=_coh_big,
                risk_usd=risk,
                min_risk_usd=float(getattr(
                    self.config, "big_bet_ladder_min_risk_usd", 20.0)
                    or 20.0),
                asset=sig.get("asset"),
                crypto_tp_tighten_enabled=bool(getattr(
                    self.config, "crypto_tp_tighten_enabled", True)))
            # MFP resting-order cap (2026-12-01): wire dead mfp_tp_rungs —
            # truncate + renormalize fracs so take_limit count ≤ N.
            if (str(getattr(self.config, "venue", "propr") or "").lower()
                    == "mfp"):
                _n_tp = int(getattr(self.config, "mfp_tp_rungs", 3) or 0)
                if _n_tp > 0 and len(ladder) > _n_tp:
                    _kept = list(ladder[:_n_tp])
                    try:
                        _sum = sum(float(fr) for _, fr in _kept)
                    except (TypeError, ValueError):
                        _sum = 0.0
                    if _sum > 0:
                        ladder = tuple(
                            (trig, str(float(fr) / _sum))
                            for trig, fr in _kept)
                    else:
                        ladder = tuple(_kept)
        # Rung ladder (2026-11-19 state window, tighten-only): scrape day
        # (realized ≤ −0.5×budget or ≥2 loss latches) → 0.70×, CAUTIOUS
        # band → 0.85× admitted risk. R4/R5 are would-stamps only — never
        # raise without Governor GO. Kill PROP_RUNG_TIGHTEN=0 → legacy
        # risk bit-for-bit. Twin refused upstream ⇒ twin_hot=False here.
        _plc_armed = sum(
            1 for _v in (self._post_loss_latches or {}).values()
            if isinstance(_v, dict) and _v.get("armed")
            and float(_v.get("expires_at") or 0) > _now)
        _rung = ep.rung_verdict(
            getattr(self.drawdown.state, "band", None),
            self.drawdown.headroom,
            getattr(self.drawdown, "floor_usd", None),
            getattr(self.budget.state, "realized", None)
            if self.budget.state else None,
            getattr(self.budget.state, "budget", None)
            if self.budget.state else None,
            _plc_armed)
        if (bool(getattr(self.config, "rung_tighten_enabled", True))
                and risk > 0 and _rung["size_mult"] < 1.0):
            _risk_pre_rung = float(risk)
            risk = risk * _rung["size_mult"]
            append_event(self.journal, {
                "type": "rung_tightened", "id": sig["id"],
                "asset": sig["asset"], "side": sig["side"],
                "coherence": sig.get("coherence"),
                "rung_id": _rung["rung_id"],
                "size_mult": _rung["size_mult"],
                "scrape_day": _rung["scrape_day"],
                "h": _rung["h"],
                "risk_before": _risk_pre_rung, "risk_after": risk})
        # Offense capital scale (ATS-198): size_mult / rem clip = f(state).
        # R4/R5 stamp-only unless PROP_OFFENSE_SCALE_LOOSEN=1. Kill OFF →
        # legacy risk bit-for-bit. Fail-open on dark state.
        # ladder_applied: rung_tighten above owns the R0–R3 tighten — this
        # layer adds rem clip / twin cap / would_rung stamps only, so a
        # scrape day never double-shrinks (0.70×0.70).
        if (bool(getattr(self.config, "offense_state_enabled", True))
                and risk > 0):
            _st = self._offense_state_now()
            _risk_pre = float(risk)
            risk, _sc = ofs.apply_rem_clip(
                risk, _st,
                enabled=True,
                loosen_enabled=bool(getattr(
                    self.config, "offense_scale_loosen_enabled", False)),
                ladder_applied=bool(getattr(
                    self.config, "rung_tighten_enabled", True)))
            if _sc.get("scaled") or (_sc.get("size_mult") or 1.0) < 1.0:
                append_event(self.journal, {
                    "type": "offense_scale_applied", "id": sig["id"],
                    "asset": sig["asset"], "side": sig["side"],
                    "risk_before": _risk_pre, "risk_after": risk,
                    "rung_id": _sc.get("rung_id"),
                    "size_mult": _sc.get("size_mult"),
                    "would_rung": _sc.get("would_rung"),
                    "scrape_day": _sc.get("scrape_day"),
                    "phase": _sc.get("phase"),
                    "reason": _sc.get("reason"),
                    "rem_clipped": bool(_sc.get("rem_clipped")),
                })
        # Company portfolio rung (2026-12-01): soft haircut on Σ sleeve
        # day_realized before hard G3 −$250 breaker. Require coh≥coh_big
        # at the 0.50× step.
        if (bool(getattr(self.config, "company_portfolio_rung_enabled", True))
                and bool(getattr(self.config, "book_view_enabled", True))
                and risk > 0):
            try:
                _cr_view = self._filter_book_view(
                    read_json(self.config.book_view_artifact, {}) or {})
                _cr_sum = prung.company_day_realized(_cr_view, now=_now)
                _cr_v = prung.company_portfolio_rung_verdict(
                    enabled=True,
                    company_realized=_cr_sum,
                    g3_breaker_usd=float(getattr(
                        self.config, "company_g3_breaker_usd", -250.0)
                        or -250.0),
                    coh_big=float(getattr(
                        self.config, "eval_coh_big", 7.0) or 7.0))
                if _cr_v is not None:
                    _cm = float(_cr_v.get("size_mult") or 1.0)
                    if _cm <= 0:
                        append_event(self.journal, {
                            "type": "company_portfolio_rung_deny",
                            "id": sig["id"], "asset": sig["asset"],
                            **{k: _cr_v[k] for k in _cr_v
                               if k != "event"}})
                        return "resolved"
                    if (_cr_v.get("require_coh_big")
                            and float(sig.get("coherence") or 0)
                            < float(_cr_v.get("coh_big") or 7.0)):
                        append_event(self.journal, {
                            "type": "company_portfolio_rung_coh_deny",
                            "id": sig["id"], "asset": sig["asset"],
                            "coherence": sig.get("coherence"),
                            **{k: _cr_v[k] for k in _cr_v
                               if k != "event"}})
                        return "resolved"
                    if _cm < 1.0 - 1e-12:
                        _pre = float(risk)
                        risk = risk * _cm
                        append_event(self.journal, {
                            "type": "company_portfolio_rung",
                            "id": sig["id"], "asset": sig["asset"],
                            "risk_before": _pre, "risk_after": risk,
                            **{k: _cr_v[k] for k in _cr_v
                               if k != "event"}})
            except Exception as _cr_exc:
                append_event(self.journal, {
                    "type": "company_portfolio_rung_error",
                    "error": str(_cr_exc)[:160]})
        # Formation guardrails G1/G2 (2026-11-22 $75 plan, Governor GO):
        # consulted AFTER the full sizing chain so no bump/boost can
        # re-inflate past the company bind. G1 clamps final risk to
        # frac × Σ fresh sleeve equity (structurally fail-closed: dark
        # peers shrink the cap); G2 refuses family×side fan-out beyond
        # 2 seats / $100. Kills: PROP_PORTFOLIO_RISK_GATE=0 /
        # PROP_FORMATION_CLUSTER_CAP=0.
        if ((bool(getattr(self.config, "portfolio_risk_gate_enabled", True))
                or bool(getattr(
                    self.config, "formation_cluster_cap_enabled", True)))
                and bool(getattr(self.config, "book_view_enabled", True))
                and risk > 0):
            _fg_view = self._filter_book_view(
                read_json(self.config.book_view_artifact, {}) or {})
            _fg_sleeve = str(self.client.account_id or "acct1")
            if bool(getattr(self.config, "portfolio_risk_gate_enabled",
                            True)):
                _cap, _cap_d = fg.portfolio_cap_usd(
                    _fg_view, _fg_sleeve,
                    getattr(self.drawdown.state, "equity", None)
                    if self.drawdown.state else None,
                    frac=float(getattr(
                        self.config, "portfolio_risk_frac", 0.01) or 0.0),
                    now=_now)
                if _cap is not None and risk > _cap:
                    _risk_pre_cap = float(risk)
                    risk = _cap
                    append_event(self.journal, {
                        "type": "portfolio_cap_clamped", "id": sig["id"],
                        "asset": sig["asset"], "side": sig["side"],
                        "coherence": sig.get("coherence"),
                        "risk_before": _risk_pre_cap, "risk_after": risk,
                        **_cap_d})
            if bool(getattr(self.config, "formation_cluster_cap_enabled",
                            True)):
                _cl = fg.cluster_verdict(
                    _fg_view, _fg_sleeve,
                    family_of(sig["asset"]) if sig.get("asset") else None,
                    sig.get("side"), risk,
                    max_risk_usd=float(getattr(
                        self.config, "formation_cluster_max_risk_usd",
                        100.0) or 100.0),
                    max_seats=int(getattr(
                        self.config, "formation_cluster_max_seats", 2)
                        or 2),
                    now=_now)
                if _cl is not None:
                    append_event(self.journal, {
                        "type": "formation_cluster_block", "id": sig["id"],
                        "asset": sig["asset"],
                        "coherence": sig.get("coherence"), **_cl})
                    return "resolved"
        if risk <= 0:
            append_event(self.journal, {
                "type": "tap_signal", "id": sig["id"], "asset": sig["asset"],
                "side": sig["side"], "risk_usd": 0.0,
                "coherence": sig.get("coherence"),
                **_fm_fields,
                "ok": False, "reason": "risk cap zero"})
            return "resolved"
        # E1-W1 pre-place twin gate (2026-11-19): admission survived every
        # veto — re-consult under the flock (a peer may have stamped since
        # the early consult) and stamp own intent ONLY now, immediately
        # before the order. Fail-OPEN on any fault (place anyway).
        if bool(getattr(self.config, "twin_stamp_after_veto_enabled", True)):
            _tw2 = self._twin_gate(sig, _now, stamp=True)
            if _tw2 is not None:
                append_event(self.journal, {
                    "type": "company_twin_block", "id": sig["id"],
                    "coherence": sig.get("coherence"), "late": True,
                    **_tw2})
                return "resolved"
        # E1: birth trend phase stamp (QUIET if dark / lifecycle off).
        _birth_phase = vtz.PHASE_QUIET
        try:
            _bps = self._trend_phase_for(sig["asset"], now=_now)
            if isinstance(_bps, dict) and _bps.get("phase"):
                _birth_phase = str(_bps["phase"])
        except Exception:
            _birth_phase = vtz.PHASE_QUIET
        _sig_meta = {k: sig[k] for k in
                     ("signal_id", "signal_ts", "epoch",
                      "atr", "atr_abs", "atr_pct",
                      "dominant_tier", "arbiter_rule", "suppressed_n",
                      "cascade_z")
                     if sig.get(k) is not None}
        if sig.get("regime") is not None:
            _sig_meta["regime_at_entry"] = sig.get("regime")
        _sig_meta["trend_phase_at_entry"] = _birth_phase
        # Sleeve arbiter sizing (Governor 2026-12-05): auto-gambit risk
        # override at the wall (min(gambit_risk, 0.98×(headroom−hard_zero))
        # — the Governor's $35 revive-or-breach ruling generalized; this is
        # an explicit Governor-ordered RAISE over the shrink chain,
        # journaled loudly). The peak clamp ALWAYS evaluates (day gain ≥
        # +$80 → risk ≤ 1.5× the day's median committed risk) as a
        # tighten-only floor-of-floors — the `_new_risk < risk` guard makes
        # the effective result min(gambit, peak_clamp), never a raise.
        # Sub-floor results die at the min-viable re-check below
        # (self-muting).
        if bool(getattr(self.config, "sleeve_arbiter_enabled", True)):
            try:
                if _arb_state is None:
                    _arb_state = self.sleeve_arbiter.load()
                _gambit = sar.gambit_active(_arb_state) if bool(getattr(
                    self.config, "arb_gambit_enabled", True)) else None
                if _gambit is not None:
                    _gr = sar.gambit_risk_override(
                        float(getattr(
                            self.config, "arb_gambit_risk_usd", 35.0)
                            or 0.0),
                        self.drawdown.headroom
                        if self.drawdown.state else None,
                        hard_zero=float(getattr(
                            self.config, "hard_zero_headroom_usd", 30.0)
                            or 0.0))
                    if _gr is not None and _gr != float(risk):
                        append_event(self.journal, {
                            "type": "sleeve_arbiter_gambit_size",
                            "id": sig["id"], "asset": sig["asset"],
                            "side": sig["side"],
                            "coherence": sig.get("coherence"),
                            "risk_before": float(risk),
                            "risk_after": float(_gr),
                            "headroom": self.drawdown.headroom
                            if self.drawdown.state else None,
                            "wins": _gambit.get("wins")})
                        risk = _gr
                if bool(getattr(
                        self.config, "arb_peak_clamp_enabled", True)):
                    _today = sar.utc_day(_now)
                    _risks = [r["risk"] for r in
                              self._arb_journal_tail(_now)
                              if r.get("placed")
                              and sar.utc_day(float(r.get("ts") or 0.0))
                              == _today]
                    _gain = (self.budget.state.realized
                             if self.budget.state else None)
                    _new_risk, _pc = sar.peak_clamp_risk(
                        risk, _gain, _risks,
                        clamp_usd=float(getattr(
                            self.config, "arb_peak_clamp_usd", 80.0)
                            or 0.0),
                        mult=float(getattr(
                            self.config, "arb_peak_risk_mult", 1.5)
                            or 0.0))
                    if _pc is not None and _new_risk is not None \
                            and _new_risk < float(risk):
                        append_event(self.journal, {
                            "type": "sleeve_arbiter_peak_clamp",
                            "id": sig["id"], "asset": sig["asset"],
                            "side": sig["side"],
                            "coherence": sig.get("coherence"),
                            "risk_before": float(risk),
                            "risk_after": float(_new_risk),
                            "under_gambit": _gambit is not None, **_pc})
                        risk = _new_risk
            except Exception as _arb_exc:
                append_event(self.journal, {
                    "type": "sleeve_arbiter_error", "id": sig["id"],
                    "stage": "sizing", "error": str(_arb_exc)[:200]})
        # Final min-viable floor re-check (2026-12-02): the $7/tradfi floor
        # runs in risk_for_signal BEFORE the shrink chain (rung tighten, rem
        # clip, company rung, G1 cap) — a $16.80 signal can exit the chain at
        # $2.10 and still place. Re-check the floor where size is final.
        # Reuses existing knobs; no new policy.
        if bool(getattr(self.config, "min_viable_deny_enabled", True)):
            _floor = _post_clip_floor_usd(
                self.config, sig.get("asset"),
                gambit_active=_gambit_on is not None)
            if 0 < float(risk) < _floor:
                append_event(self.journal, {
                    "type": "min_viable_deny", "id": sig["id"],
                    "asset": sig["asset"], "side": sig["side"],
                    "coherence": sig.get("coherence"),
                    "stage": "post_clip",
                    "risk_usd": float(risk), "floor": _floor,
                    "remaining": self.budget.remaining,
                    "headroom": self.drawdown.headroom,
                })
                return "resolved"
        res = self.executor.place_bracket(
            asset=sig["asset"], side=sig["side"], risk_usd=risk,
            entry_ref=sig["entry_ref"], stop_price=sig["stop_price"],
            ladder=ladder, coherence=sig.get("coherence"),
            formation=_fm_tag,
            # Envelope v2 ids + E1 consciousness stamps ride the row.
            signal_meta=(_sig_meta or None))
        _bc = sig.get("block_class") or "aria_exec"
        # HL1 would-veto + MFP venue-trend would-veto — BOTH LIVE on MFP
        # (cascade plane + venue z). xyz: HL lookup fails open; crypto hits.
        _hl_wv = None
        _vt_wv = None
        _venue_place = str(getattr(self.config, "venue", "propr")
                           or "propr").lower()
        if self.hl_plane is not None:
            _hl_wv = hlc.veto_check(
                hlc.asset_lookup(self._hl_cascade_scores(), sig["asset"]),
                sig["side"],
                threshold=float(getattr(
                    self.config, "hl_cascade_veto_score", 0.75) or 0.75))
        if (bool(getattr(self.config, "venue_trend_z_enabled", True))
                and vtz.admission_refractory_allowed(
                    _venue_place,
                    all_venues=bool(getattr(
                        self.config,
                        "venue_trend_admission_all_venues_enabled", True)))):
            try:
                _aft_pl = float(getattr(
                    self.config, "venue_trend_aftermath_s", 600.0) or 600.0)
                _vt_row = self._venue_trend_row(
                    sig["asset"], now=_now,
                    max_age_s=min(120.0, _aft_pl) if _aft_pl > 0 else 120.0)
                _vt_ph = self._trend_phase_for(sig["asset"], now=_now)
                _vt_wv = vtz.veto_check(
                    _vt_row, sig["side"],
                    threshold=float(getattr(
                        self.config, "venue_trend_abort_score", 0.75)
                        or 0.75))
                # LIVE: TRIGGER journals would_*; EXPANSION+ may veto.
                # ACTUATE=0 → always arm (legacy hot abort at place).
                _life_on = bool(getattr(
                    self.config, "venue_trend_lifecycle_enabled", True))
                _life_act = _life_on and bool(getattr(
                    self.config, "venue_trend_lifecycle_actuate", True))
                if (_vt_wv is not None and _life_act
                        and not vtz.abort_armed(_vt_ph, _life_on)):
                    _vt_wv = {**_vt_wv,
                              "phase": (_vt_ph or {}).get("phase"),
                              "shadow": True}
            except Exception:
                _vt_wv = None
        append_event(self.journal, {
            "type": "tap_signal", "id": sig["id"], "asset": sig["asset"],
            "side": sig["side"], "risk_usd": risk, "coherence": sig["coherence"],
            "block_class": _bc,
            "capital_reason": sig.get("capital_reason"),
            "rung_id": _rung["rung_id"], "size_mult": _rung["size_mult"],
            "would_rung": _rung["would_rung"],
            **({"hl_would_veto": _hl_wv} if _hl_wv else {}),
            **({"venue_trend_would_veto": _vt_wv} if _vt_wv else {}),
            **_fm_fields,
            "ok": res.ok, "reason": res.reason})
        # §7 census — surplus route journaled before KingdomView (v1).
        if _bc == "aria_capital_block":
            append_event(self.journal, {
                "type": "capital_block_routed", "id": sig["id"],
                "asset": sig["asset"], "side": sig["side"],
                "capital_reason": sig.get("capital_reason"),
                "ok": res.ok, "reason": res.reason})
        return "resolved"

    def budget_roll(self) -> None:
        if self.drawdown.state is None:
            return
        # Build 3 telemetry: capture the outgoing day's signed realized
        # BEFORE roll() zeroes it (None state = pre-first-roll, no row).
        _prev_day = self.budget.state.day if self.budget.state else None
        _prev_realized = (self.budget.state.realized
                          if self.budget.state else None)
        rolled = self.budget.roll(self.drawdown.headroom)
        # Eval trend-day floor: the day is paying us (realized > 0) -> the
        # $50 ceiling; otherwise $40. Raise-only intraday, never shrinks.
        if self.config.profile == "evaluation" and self.budget.state:
            floor = ep.daily_floor(
                self.config.profile, self.budget.state.realized,
                self.config.eval_daily_budget_usd,
                self.config.eval_trend_budget_usd,
                self.budget.state.budget)
            if floor > self.budget.state.budget:
                self.budget.state.budget = floor
                atomic_write_json(self.budget.path, asdict(self.budget.state))
        if rolled:
            self._clear_day_latch("budget_roll")
            self._resync_committed("budget_roll")
            append_event(self.journal, {
                "type": "budget_roll", "day": self.budget.state.day,
                "budget": self.budget.state.budget,
                "headroom": self.budget.state.headroom,
            })
            if self.config.budget_realized_enabled and _prev_day is not None:
                append_event(self.journal, {
                    "type": "budget_realized_tracking",
                    "day": _prev_day,
                    "realized_usd": _prev_realized,
                })

    def _hl_plane_tick(self) -> None:
        """Tick HL cascade OI/mark plane + refresh scores.

        WHY (2026-12-01): MFP seats set hl_marks=None so hl_poll never
        ran — cascade scores stayed empty and harvest fascia was dark
        despite LIVE knobs. Plane tick is venue-agnostic; place veto
        journals still use the score cache on every venue.
        """
        if self.hl_plane is None:
            return
        _now = time.time()
        if _now - self._hl_plane_ts < float(getattr(
                self.config, "hl_plane_poll_s", 30.0) or 30.0):
            return
        self._hl_plane_ts = _now
        try:
            self.hl_plane.tick(_now)  # never raises
        except Exception as exc:
            if _now - getattr(self, "_hl_plane_err_ts", 0.0) > 300:
                self._hl_plane_err_ts = _now
                append_event(self.journal, {
                    "type": "hl_plane_error", "error": str(exc)})
        self._hl_cascade_refresh()

    def hl_poll(self) -> None:
        """Refresh the HL reference plane. Fail-OPEN: errors keep the last
        marks (staleness gate abstains consumers) and journal throttled —
        a dead HL must never become a harness incident."""
        assert self.hl_marks is not None
        try:
            n = self.hl_marks.poll()
            if not self._hl_live_logged:
                self._hl_live_logged = True
                append_event(self.journal, {"type": "hl_marks_live", "n": n})
        except Exception as exc:
            if time.time() - self._hl_err_ts > 300:
                self._hl_err_ts = time.time()
                append_event(self.journal, {
                    "type": "hl_marks_error", "error": str(exc)})
        self._hl_plane_tick()

    def _hl_cascade_refresh(self) -> None:
        """Recompute cascade scores from the plane's mark/OI histories.

        Pure read of in-memory deques; fail-OPEN keeps the last cache.
        Place veto/abort + harvest_fascia all read this cache on every
        venue (2026-12-01 cascade-live-on-MFP). xyz: lookups miss →
        fail-OPEN; crypto on mfp_crypto gets the same sense as Propr.
        (CEO P0 2026-12-01 — zeroing the cache made the LIVE knob a
        dead wire on the executing army)."""
        if self.hl_plane is None:
            return
        try:
            cfg = self.config
            out: dict[str, dict] = {}
            for sym in self.hl_plane.oi_symbols():
                row = hlc.cascade_score(
                    self.hl_plane.history(sym),
                    self.hl_plane.oi_history(sym),
                    window_n=int(getattr(cfg, "hl_cascade_window_n", 10) or 10),
                    z_min=float(getattr(cfg, "hl_cascade_z_min", 2.0) or 2.0),
                    z_ref=float(getattr(cfg, "hl_cascade_z_ref", 4.0) or 4.0),
                    oi_ref=float(getattr(cfg, "hl_cascade_oi_ref", 0.02)
                                 or 0.02))
                if row is not None:
                    fund = self.hl_plane.funding(sym)
                    if fund and fund.get("funding") is not None:
                        row["funding"] = fund["funding"]
                    out[sym] = row
            self._hl_scores = out
        except Exception:
            pass

    def _hl_cascade_scores(self) -> dict[str, dict]:
        return self._hl_scores or {}

    @staticmethod
    def _venue_mark_from_pos(pos: dict | None) -> float | None:
        """Best-effort venue mark from a position row. Fail-OPEN → None."""
        if not isinstance(pos, dict):
            return None
        for key in ("markPrice", "mark", "currentPrice", "lastPrice",
                    "midPrice", "indexPrice"):
            raw = pos.get(key)
            if raw is None or raw == "":
                continue
            try:
                v = float(raw)
            except (TypeError, ValueError):
                continue
            if v == v and v > 0:
                return v
        return None

    def _push_venue_mark(self, asset: str, mark: float,
                         now: float | None = None) -> None:
        """Append (ts, mark) for trend_z. Cap keeps ~3× window samples."""
        if not asset or mark is None:
            return
        try:
            m = float(mark)
        except (TypeError, ValueError):
            return
        if not (m == m and m > 0):
            return
        ts = time.time() if now is None else float(now)
        w = int(getattr(self.config, "venue_trend_window_n", 10) or 10)
        cap = max(32, 3 * max(1, w) + 4)
        hist = self._venue_mark_hist.get(asset)
        if hist is None:
            hist = deque(maxlen=cap)
            self._venue_mark_hist[asset] = hist
        elif hist.maxlen != cap:
            hist = deque(hist, maxlen=cap)
            self._venue_mark_hist[asset] = hist
        # Skip exact duplicate prints (same mark, <1s) — avoid flat σ.
        if hist:
            last_ts, last_m = hist[-1]
            if abs(m - last_m) < 1e-12 and (ts - last_ts) < 1.0:
                return
        hist.append((ts, m))

    def _venue_trend_row(self, asset: str, *,
                         now: float | None = None,
                         max_age_s: float | None = None) -> dict | None:
        """Trend-z row for asset, or None when hist thin / stale / kill / fault."""
        if not bool(getattr(self.config, "venue_trend_z_enabled", True)):
            return None
        hist = self._venue_mark_hist.get(asset)
        if not hist:
            return None
        if now is not None and max_age_s is not None and float(max_age_s) > 0:
            try:
                last_ts = float(hist[-1][0])
                if float(now) - last_ts > float(max_age_s):
                    return None
            except (TypeError, ValueError, IndexError):
                return None
        try:
            return vtz.trend_z(
                list(hist),
                window_n=int(getattr(
                    self.config, "venue_trend_window_n", 10) or 10),
                z_min=float(getattr(
                    self.config, "venue_trend_z_min", 2.0) or 2.0),
                z_ref=float(getattr(
                    self.config, "venue_trend_z_ref", 4.0) or 4.0))
        except Exception:
            return None

    def _boot_venue_trend_state(self) -> None:
        """E2: restore mark hist + phases from disk (Case A: no amnesia)."""
        if not bool(getattr(self.config, "venue_trend_lifecycle_enabled", True)):
            return
        try:
            blob = read_json(self.config.venue_trend_state_path, None)
            hist, phases, cool = vtz.load_persist(blob)
        except Exception:
            return
        w = int(getattr(self.config, "venue_trend_window_n", 10) or 10)
        cap = max(32, 3 * max(1, w) + 4)
        for asset, pts in hist.items():
            self._venue_mark_hist[asset] = deque(pts, maxlen=cap)
        self._venue_trend_phases = phases
        self._venue_family_cooloffs = cool
        if hist or phases or cool:
            append_event(self.journal, {
                "type": "venue_trend_state_restored",
                "n_assets": len(hist),
                "n_phases": len(phases),
                "n_family_cooloffs": len(cool),
            })

    def _persist_venue_trend_state(self, now: float | None = None) -> None:
        if not bool(getattr(self.config, "venue_trend_lifecycle_enabled", True)):
            return
        ts = time.time() if now is None else float(now)
        if ts - self._venue_trend_persist_ts < 30.0:
            return
        self._venue_trend_persist_ts = ts
        try:
            hist = {a: list(dq) for a, dq in self._venue_mark_hist.items()}
            blob = vtz.dump_persist(
                hist, self._venue_trend_phases,
                self._venue_family_cooloffs, now=ts)
            atomic_write_json(self.config.venue_trend_state_path, blob)
        except Exception:
            return

    def _trend_phase_for(self, asset: str, *, committed: bool = False,
                         now: float | None = None) -> dict | None:
        """Advance lifecycle for asset; return phase state (or None if off)."""
        if not bool(getattr(self.config, "venue_trend_lifecycle_enabled", True)):
            return None
        ts = time.time() if now is None else float(now)
        _aftermath_s = float(getattr(
            self.config, "venue_trend_aftermath_s", 600.0) or 600.0)
        _stale_s = min(120.0, _aftermath_s) if _aftermath_s > 0 else 120.0
        row = self._venue_trend_row(asset, now=ts, max_age_s=_stale_s)
        prev = self._venue_trend_phases.get(asset)
        _reheat_raw = getattr(
            self.config, "venue_trend_trigger_reheat_s",
            vtz.DEFAULT_TRIGGER_REHEAT_S)
        _reheat_s = (vtz.DEFAULT_TRIGGER_REHEAT_S
                     if _reheat_raw is None else float(_reheat_raw))
        st = vtz.lifecycle_step(
            prev, row, ts,
            expansion_ticks=int(getattr(
                self.config, "venue_trend_expansion_ticks", 2) or 2),
            aftermath_s=_aftermath_s,
            committed=committed,
            trigger_reheat_s=_reheat_s)
        self._venue_trend_phases[asset] = st
        return st

    def _stamp_trend_phase_exit(self, bracket: dict) -> None:
        """Join tape emotion phase onto close for arbiter_edge grain."""
        try:
            asset = str(bracket.get("asset") or "")
            st = self._venue_trend_phases.get(asset) or {}
            phase = st.get("phase") or vtz.PHASE_QUIET
            bracket["trend_phase_at_exit"] = phase
        except Exception:
            return

    def heartbeat(self) -> None:
        _now = time.time()
        self._persist_venue_trend_state(_now)
        atomic_write_json(self.config.state_root / "heartbeat.json", {
            "ts": _now,
            "account_id": self.client.account_id,
            "enabled": self.config.enabled,
            "dd": self.drawdown.snapshot,
            "budget": self.budget.state.__dict__ if self.budget.state else None,
            "open_brackets": len(self.executor.open_brackets()),
            "tap_offset": self.tap.offset if self.tap else None,
            "hl_marks": (self.hl_marks.snapshot()
                         if self.hl_marks else None),
            "hl_cascade": self._hl_cascade_register(_now),
            "state": self._state_vector(_now),
        })
        self.publish_kingdom_view()

    def _hl_cascade_register(self, now: float) -> dict | None:
        """HL1 HB register: hot cascades + plane freshness. None when the
        plane is dark (kill OFF or never ticked) — additive key."""
        if self.hl_plane is None:
            return None
        scores = self._hl_cascade_scores()
        return {
            "ts": self._hl_plane_ts or None,
            "age_s": (round(now - self._hl_plane_ts, 1)
                      if self._hl_plane_ts else None),
            "n_scored": len(scores),
            "hot": hlc.hot_list(
                scores, min_score=float(getattr(
                    self.config, "hl_cascade_stamp_floor", 0.25) or 0.25)),
        }

    def _state_vector(self, now: float) -> dict:
        """Card-A sensors (2026-11-19 state window): the fused register the
        governance predicates read — box / budget / book / rung / cooloff /
        company / phase. Minute-grain (HB cadence); publish-only, never
        actuates. Fail-open: any unreadable plane degrades to None fields,
        never raises into the loop."""
        try:
            dd = self.drawdown.snapshot or {}
            bs = self.budget.state.__dict__ if self.budget.state else {}
            box = _f_safe(dd.get("headroom"))
            soft = _f_safe(getattr(self.drawdown, "floor_usd", None))
            h = (box / soft) if (box is not None and soft and soft > 0) else None
            realized = _f_safe(bs.get("realized"))
            budget_v = _f_safe(bs.get("budget"))
            committed = _f_safe(bs.get("committed"))
            risk_remaining = None
            if budget_v is not None and committed is not None:
                risk_remaining = budget_v - committed - max(
                    0.0, -(realized or 0.0))
            plc_armed = {
                k: round(float(v.get("expires_at") or 0) - now, 1)
                for k, v in (self._post_loss_latches or {}).items()
                if isinstance(v, dict) and v.get("armed")
                and float(v.get("expires_at") or 0) > now}
            pwc_armed = {
                k: round(float(v.get("expires_at") or 0) - now, 1)
                for k, v in (self.executor._cooloff_latches() or {}).items()
                if isinstance(v, dict) and v.get("armed")
                and float(v.get("expires_at") or 0) > now}
            _open = self.executor.open_brackets()
            open_rows = []
            true_risk_open = 0.0
            true_risk_known = False
            for b in _open:
                _tr = _f_safe(b.get("true_risk_usd"))
                if _tr is None:
                    _q = _f_safe(b.get("quantity"))
                    _e = _f_safe(b.get("entry_ref"))
                    _s = _f_safe(b.get("current_stop") or b.get("stop_price"))
                    if _q is not None and _e is not None and _s is not None:
                        _tr = abs(_q * (_e - _s))
                if _tr is None:
                    _tr = _f_safe(b.get("risk_usd"))
                if _tr is not None:
                    true_risk_open += _tr
                    true_risk_known = True
                open_rows.append({
                    "asset": b.get("asset"), "side": b.get("side"),
                    "risk_usd": _f_safe(b.get("risk_usd")),
                    "mfe_peak_r": _f_safe(b.get("mfe_peak_r")),
                    "be_armed": bool(b.get("be_armed")),
                    "opened_ts": _f_safe(b.get("opened_ts"))})
            company = {"twin_hot": [], "opposite": []}
            twin_hot = False
            _view = None
            if (bool(getattr(self.config, "book_view_enabled", True))
                    and self.config.book_view_artifact):
                _view = self._filter_book_view(
                    read_json(self.config.book_view_artifact, {}) or {})
                company = bv.company_overlap(
                    _view, str(self.client.account_id or "acct1"), now)
                twin_hot = bool(company["twin"])
            rung = ep.rung_verdict(
                dd.get("band"), box, soft, realized, budget_v,
                len(plc_armed), twin_hot=twin_hot)
            if rung["rung_id"] in ("R0", "R1"):
                phase = "P0"
            elif rung["rung_id"] == "R2":
                phase = "P1"
            elif rung["would_rung"] == "R5":
                phase = "P4-eligible"
            else:
                phase = "P2" if (realized or 0.0) >= 0 else "P1"
            # $75-plan measurement plane (2026-11-22, task A1 telemetry):
            # the numbers the company guardrails audit against — true open
            # risk at stop, rho cap, this seat's nested-min day cap, and the
            # G1 portfolio cap off the shared plane. Publish-only, never
            # actuates; None when a plane is unreadable.
            hz = (_f_safe(getattr(self.config, "hard_zero_headroom_usd",
                                  30.0)) or 0.0)
            hr_above_floor = (box - hz) if box is not None else None
            rho = _f_safe(getattr(self.config, "rho_box", 0.12)) or 0.0
            rho_cap = (round(rho * hr_above_floor, 2)
                       if (rho > 0 and hr_above_floor is not None
                           and hr_above_floor > 0) else None)
            seat_cap_cands = [c for c in (budget_v, rho_cap, hr_above_floor)
                              if c is not None]
            pcap, pcap_d = fg.portfolio_cap_usd(
                _view, str(self.client.account_id or "acct1"),
                _f_safe(dd.get("equity")),
                frac=float(getattr(self.config, "portfolio_risk_frac",
                                   0.01) or 0.0),
                now=now)
            formation = {
                "true_risk_open_usd": (round(true_risk_open, 2)
                                       if true_risk_known else None),
                "rho_cap_usd": rho_cap,
                "would_seat_day_cap_usd": (
                    round(max(0.0, min(seat_cap_cands)), 2)
                    if seat_cap_cands else None),
                "portfolio_cap_usd": (round(pcap, 2)
                                      if pcap is not None else None),
                "peers_counted": pcap_d.get("peers_counted"),
            }
            return {
                "box": {"equity": _f_safe(dd.get("equity")),
                        "headroom": box, "soft_box": soft, "h": h,
                        "band": dd.get("band"),
                        "breached": bool(dd.get("breached"))},
                "budget": {"day_budget": budget_v, "committed": committed,
                           "realized": realized,
                           "risk_remaining": risk_remaining},
                "book": {"open": open_rows, "n_open": len(open_rows)},
                "rung": rung,
                "cooloff": {"post_loss": plc_armed, "post_win": pwc_armed},
                "company": company,
                "phase": phase,
                "formation": formation,
            }
        except Exception as exc:
            if now - getattr(self, "_state_err_ts", 0.0) >= 300.0:
                self._state_err_ts = now
                append_event(self.journal, {
                    "type": "state_vector_error", "error": str(exc)})
            return {"error": str(exc)[:120]}


    def publish_kingdom_view(self) -> None:
        """Fascia Law 2: merge ArmyStates + veto + thesis slots → shared JSON.

        Fail-open: write faults journal once and never block the loop.
        Kill: kingdom_view_enabled / kingdom_view_write False.
        """
        if not (self.config.kingdom_view_enabled
                and self.config.kingdom_view_write):
            return
        try:
            paths = kv.peer_paths_for(
                state_root=self.config.state_root,
                kingdom_view_peers=self.config.kingdom_view_peers,
                overflow_peers=self.config.overflow_peers)
            armies, expected = kv.collect_armies(paths, read_json=read_json)
            veto = read_json(self.config.loss_veto_artifact)
            # Same fail-open law as the admission consumer: a dead/wound-
            # down publisher freezes the artifact; the view must not show
            # (or act on) vetoes whose evidence is stale.
            if not ls.artifact_fresh(veto):
                veto = None
            now = time.time()
            view = kv.build_kingdom_view(
                armies, now=now, loss_veto=veto, expected_ids=expected)
            ok = kv.publish_kingdom_view(
                self.config.kingdom_view_artifact, view,
                write_json=atomic_write_json)
            if not ok:
                append_event(self.journal, {
                    "type": "kingdom_view_publish_failed",
                    "path": str(self.config.kingdom_view_artifact)})
        except Exception as exc:
            append_event(self.journal, {
                "type": "kingdom_view_publish_failed", "error": str(exc)})

    def provision_leverage(self) -> None:
        """Eval-profile boot: pin venue leverage for sleeve-eligible
        family-map assets. `_LEV_OVERRIDES` (~27) are raise-above-default
        pins only — unpinned names correctly use venue defaults (crypto
        2 / xyz 4) matching limits (Governor 2026-11-08). Prefer
        /leverage-limits/effective as venue truth (`target_leverage`);
        static ladder is fail-closed fallback when limits are dark.
        Sleeve filter keeps tradfi off crypto pins and vice versa. Skip
        open brackets + `_PROVISION_REFUSED`; best-effort.
        """
        if self.config.profile != "evaluation":
            return
        from .families import family_assets
        open_assets = {b["asset"] for b in self.executor.open_brackets()}
        limits: dict | None = None
        try:
            limits = self.client.leverage_limits()
        except Exception as exc:
            append_event(self.journal, {
                "type": "leverage_limits_fetch_failed", "error": str(exc)})
        assets = ep.provision_assets_for(
            self.config.asset_class, family_assets())
        append_event(self.journal, {
            "type": "leverage_provision_plan", "sleeve": self.config.asset_class,
            "n": len(assets), "limits_known": limits is not None})
        for asset in assets:
            if asset in open_assets:
                continue
            static = ep.leverage_for(asset)
            target = ep.target_leverage(asset, limits)
            # Per-seat policy ceiling (Hyro 10x doctrine): caps the venue
            # max the provisioner would otherwise pin verbatim. 0 = no cap.
            # Hyro-only — MFP/Propr provision their venue truth unchanged.
            _cap = float(getattr(self.config, "max_leverage_cap", 0.0) or 0.0)
            if _cap > 0 and getattr(self.config, "venue", "propr") == "hyro":
                target = min(target, int(_cap))
            try:
                self.client.set_leverage(asset, target)
                row = {"type": "leverage_provisioned", "asset": asset,
                       "leverage": target}
                if target != static:
                    row["static"] = static
                    row["venue_truth"] = True
                append_event(self.journal, row)
            except Exception as exc:
                append_event(self.journal, {
                    "type": "leverage_provision_failed", "asset": asset,
                    "leverage": target, "static": static, "error": str(exc)})

    def run(self) -> None:
        append_event(self.journal, {
            "type": "boot", "account_id": self.client.account_id,
            "api_url": self.config.api_url, "enabled": self.config.enabled,
            "profile": self.config.profile,
            "asset_class": self.config.asset_class,
            "tradfi_signal_ttl_s": self.config.tradfi_signal_ttl_s,
            "tap_boot_replay": self.config.tap_boot_replay,
            "arm_boot_replay": bool(getattr(self.config, "arm_boot_replay",
                                            False)),
        })
        if self._boot_replay_event is not None:
            append_event(self.journal, self._boot_replay_event)
            self._boot_replay_event = None
        self.provision_leverage()
        backoff = LoopBackoff()
        while True:
            if self.config.disabled_file.exists():
                time.sleep(5)
                continue
            now = time.time()
            phase: str | None = None
            venue_ran = False
            try:
                if (backoff.allow("equity", now)
                        and self._due("equity", self.config.equity_poll_s)):
                    phase = "equity"
                    venue_ran = True
                    self.equity_poll()
                if (backoff.allow("reconcile", now)
                        and self._due("reconcile", self.config.reconcile_s)):
                    phase = "reconcile"
                    venue_ran = True
                    self.reconcile()
                if self._due("budget", self.config.budget_roll_s):
                    phase = "budget"
                    self.budget_roll()
                if self.tap and self._due("signal_tap",
                                          self.config.signal_tap_s):
                    phase = "signal_tap"
                    self.signal_tap()
                if (self.hl_marks is not None
                        and self._due("hl_marks", self.config.hl_marks_poll_s)):
                    phase = "hl_marks"
                    self.hl_poll()
                elif (self.hl_plane is not None
                        and self.hl_marks is None
                        and self._due("hl_plane",
                                      float(getattr(self.config,
                                                    "hl_plane_poll_s", 30.0)
                                            or 30.0))):
                    # MFP: no HL marks plane, but cascade OI must still tick
                    # so harvest_fascia + crypto veto see live scores.
                    phase = "hl_plane"
                    self._hl_plane_tick()
                if self._due("heartbeat", self.config.heartbeat_s):
                    phase = "heartbeat"
                    self.heartbeat()
                if venue_ran:
                    backoff.note_success()
            except Exception as exc:
                cls = classify_loop_error(exc)
                row: dict = {"type": "loop_error", "error": str(exc),
                             "error_class": cls, "op": phase}
                delay = backoff.note_error(cls, phase, now)
                if delay:
                    row["streak"] = backoff.streak
                    row["backoff_s"] = delay
                append_event(self.journal, row)
            time.sleep(1)


def main() -> int:
    config = PropConfig.from_env()
    if not config.api_key:
        print("PROP_API_KEY missing — drop it in "
              f"{config.state_root}/prop.env", file=sys.stderr)
        return 2
    harness = Harness(config)
    print(f"prop harness up — account {harness.client.account_id} "
          f"via {config.api_url} (enabled={config.enabled})")
    harness.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
