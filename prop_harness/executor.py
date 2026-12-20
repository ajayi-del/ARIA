"""ProprExecutor — the Kant gate before every order.

Preflight (all must pass, rejection journaled with reason):
  config.enabled, no DISABLED file, drawdown band permits (mult > 0),
  risk-at-stop <= risk ceiling (eval: remaining/trend-max; standard:
  budget.risk_cap), symbol spec known, position slot free.

Bracket shape: one batch, entry + full stop + TP ladder — the venue
structurally refuses conditionals without an entry or positionId, so a
naked position is unrepresentable (the 2026-11-03 Arcus P0 class, dead
at birth here).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from .bracket import DEFAULT_LADDER, build_bracket, fmt, round_qty, spec_for, tp_price
from .brains import act_backoff as ab
from .brains import cost_move_gate as cmg
from .brains import crypto_comove as ccm
from .brains import family_opposite as fopp
from .brains import cross_sleeve_harvest as csh
from .brains import index_basket as ib
from .brains import early_tighten_gate as etg
from .brains import offense_state as ofs
from .brains import eval_profile as ep
from .brains import loss_stats as ls
from .brains import mae_derisk as mae
from .brains import post_win_cooloff as pwc
from .brains import post_win_respend as pwr
from .brains import rebound as rb
from .brains import rebuild as rbd
from .brains import sweep_reentry as swe
from .brains import stop_arbiter as sa
from .brains import stop_floor as sf
from .brains import weak_mid as wm
from .brains.act_backoff import ActBackoff
from .brains.budget import BudgetBrain
from .brains.drawdown import DrawdownBrain
from .config import PropConfig
from .families import family_of
from .ids import intent_ulid, semantic_id
from .io.journal import append_event, atomic_write_json, read_json
from .io.mfp_client import MfpAPIError, MfpUnknownState
from .io.propr_client import ProprAPIError, ProprClient, ProprUnknownState

# Venue-error unions: MFP raises its own classes; every client-facing
# catch must see both or a venue reject escapes budget release / journal.
_VENUE_API_ERROR = (ProprAPIError, MfpAPIError)
_VENUE_UNKNOWN = (ProprUnknownState, MfpUnknownState)


@dataclass
class BracketResult:
    ok: bool
    semantic_id: str
    reason: str = ""
    group_id: str = ""
    orders: list[dict] | None = None


class ProprExecutor:
    def __init__(self, config: PropConfig, client: ProprClient,
                 budget: BudgetBrain, drawdown: DrawdownBrain):
        self.config = config
        self.client = client
        self.budget = budget
        self.drawdown = drawdown
        self.registry_path = config.state_root / "accounts" / "acct1" / "registry.json"
        self.journal = config.journal_path
        self.respend_path = config.state_root / "post_win_respend.json"
        self.cooloff_path = config.state_root / "post_win_cooloff.json"
        self.comove_flip_path = config.state_root / "comove_flip.json"
        self.act_backoff = ActBackoff(
            enabled=bool(getattr(config, "act_backoff_enabled", True)),
            initial_s=float(getattr(config, "act_backoff_initial_s", 30.0)
                            or 30.0),
            max_s=float(getattr(config, "act_backoff_max_s", 300.0) or 300.0),
            latch_after=int(getattr(config, "act_backoff_latch_after", 3)
                            or 3),
        )
        # L8/L10 latch persistence (CEO audit S4): reload the persisted
        # 429-latch state (future expiries only) and persist every mutation
        # via the injected hook. Kill PROP_ACT_BACKOFF_PERSIST=0 → legacy
        # memory-only bit-for-bit.
        self.act_backoff_path = config.state_root / "act_backoff.json"
        if bool(getattr(config, "act_backoff_persist_enabled", True)):
            _ab_boot = self.act_backoff.load_state(
                read_json(self.act_backoff_path, None))
            if _ab_boot.get("keys") or _ab_boot.get("account"):
                append_event(self.journal, _ab_boot)

            def _persist_act_backoff(state: dict) -> None:
                atomic_write_json(self.act_backoff_path, state)

            self.act_backoff.on_state_change = _persist_act_backoff
        # Stop arbiter (Build 1, 2026-11-17): per-position per-tick ballot.
        # The reconcile loop opens the window (begin_stop_tick) around the
        # six stop-writer stages and closes it with flush_stop_arbiter —
        # writers VOTE their floor inside the window, one venue resize
        # fires. Direct writer calls outside the window (tests, tools)
        # keep the legacy immediate-resize path. Kill PROP_STOP_ARBITER=0
        # → _stop_resize never holds a vote, legacy bit-for-bit.
        self._stop_ballots: dict[str, list[dict]] = {}
        self._arbiter_open = False
        self._last_resize_refusal: str | None = None
        # Fail-stamp map keyed by sid: the registry is re-read from disk
        # every tick (open_brackets → _registry), so stamps ON the bracket
        # dict die at tick end unless persisted. Process-local survives.
        self._arbiter_fails: dict[str, dict] = {}
        # MFP trigger-direction cooloff (fee-bleed brake). Process-local.
        self._trigger_cooloff: dict[str, float] = {}
        self._resize_cooloff_log_ts: dict[str, float] = {}
        self._resize_markside_log_ts: dict[str, float] = {}
        self.lineage_path = config.state_root / "rebuild_lineages.json"
        # W2 sweep re-entry watcher store (2026-12-06): pre-trigger armed
        # intents keyed by parent semantic_id; seeded lineages carry
        # parent_sid so a pruned watcher never re-arms.
        self.sweep_path = config.state_root / "sweep_reentry.json"
        # Injected by the Harness (HL mark plane) for the A3 clip-abort and
        # the B-part rebuild stale/reprice reads. None → those reads abstain.
        self.mark_fn: Any = None
        # Optional () -> cascade_scores dict for §12.2 harvest on the
        # place path (Harness binds _hl_cascade_scores). Absent → None.
        self._cascade_scores_fn: Any = None

        # B-part coherence cache: (asset, side) → freshest tapped signal.
        # The arm gate reads it; _execute_signal writes it on every signal.
        self._signal_cache: dict[tuple[str, str], dict[str, Any]] = {}

    def _arbiter_on(self) -> bool:
        return bool(getattr(self.config, "stop_arbiter_enabled", True))

    def _early_tighten_ok(self, bracket: dict, stage: str) -> bool:
        """Risk-decreasing age/MFE gate before management raises the stop.

        BTC 7s trail / 22s runner_harvest class. Kill OFF → always True.
        Fail-OPEN on missing opened_ts/mfe. Journal throttled per bracket.
        """
        bypass_stages_raw = str(getattr(
            self.config, "early_tighten_age_bypass_stages",
            "live_peak,breakeven,breakeven_mark")
            or "")
        bypass_stages = tuple(
            s.strip() for s in bypass_stages_raw.split(",") if s.strip())
        allowed, detail = etg.early_tighten_allowed(
            bracket,
            enabled=bool(getattr(
                self.config, "early_tighten_gate_enabled", True)),
            min_age_s=float(getattr(
                self.config, "early_tighten_min_age_s", 300.0) or 300.0),
            be_min_mfe_r=float(getattr(
                self.config, "early_tighten_be_min_mfe_r", 0.5) or 0.5),
            harvest_min_mfe_r=float(getattr(
                self.config, "early_tighten_harvest_min_mfe_r", 1.0)
                or 1.0),
            age_bypass_mfe_r=float(getattr(
                self.config, "early_tighten_age_bypass_mfe_r", 0.75)
                or 0.0),
            age_bypass_stages=bypass_stages,
            stage=stage,
            bank_fail_closed_missing_mfe=bool(getattr(
                self.config, "early_tighten_bank_fail_closed", True)),
        )
        if allowed:
            return True
        now = time.time()
        last = float(bracket.get("_early_tighten_log_ts") or 0.0)
        if now - last >= 60.0:
            bracket["_early_tighten_log_ts"] = now
            append_event(self.journal, {
                "type": "early_tighten_blocked",
                "semantic_id": bracket.get("semantic_id"),
                "asset": bracket.get("asset"),
                "side": bracket.get("side"),
                **{k: v for k, v in detail.items() if v is not None},
            })
        return False

    def _peer_mfe_r(self, asset: Any) -> float | None:
        """Max peer mfe_peak_r for the same asset from book_view (twins)."""
        if not bool(getattr(self.config, "book_view_enabled", True)):
            return None
        try:
            from .brains import book_view as bv
            from .io.journal import read_json
            view = read_json(self.config.book_view_artifact, {}) or {}
            view = bv.filter_view_by_firm(
                view,
                getattr(self.config, "book_view_firm", ""),
                enabled=bool(getattr(
                    self.config, "book_view_firm_filter_enabled", True)))
            own = str(self.client.account_id or "acct1")
            company = bv.company_overlap(view, own, time.time())
            want = str(asset or "").strip().upper()
            peer_best: float | None = None
            sleeves = (view.get("sleeves") or {}) if isinstance(view, dict) else {}
            for twin in (company.get("twin") or []):
                if not isinstance(twin, dict):
                    continue
                if str(twin.get("asset") or "").strip().upper() != want:
                    continue
                other = sleeves.get(str(twin.get("other_sleeve") or ""))
                if not isinstance(other, dict):
                    continue
                for row in (other.get("exposure") or []):
                    if not isinstance(row, dict) or row.get("intent"):
                        continue
                    if str(row.get("asset") or "").strip().upper() != want:
                        continue
                    try:
                        mfe = float(row.get("mfe_peak_r"))
                    except (TypeError, ValueError):
                        continue
                    if mfe != mfe:
                        continue
                    if peer_best is None or mfe > peer_best:
                        peer_best = mfe
            return peer_best
        except Exception:
            return None

    def _offense_apex(self, state: dict | None, bracket: dict) -> bool:
        """Sticky-apex ownership for this seat/asset under twin_hot."""
        if not bool(getattr(self.config, "offense_sticky_apex_enabled", True)):
            return True
        v = ofs.sticky_apex_verdict(
            state, asset=bracket.get("asset"),
            seat_is_primary=bool(getattr(
                self.config, "offense_apex_primary", False)),
            own_mfe_r=bracket.get("mfe_peak_r"),
            peer_mfe_r=self._peer_mfe_r(bracket.get("asset")),
            enabled=bool(getattr(self.config, "offense_state_enabled", True)))
        return bool(v.get("is_apex", True))


    def begin_stop_tick(self, bracket: dict) -> None:
        """Open the per-tick arbiter window for one bracket (reconcile
        owns the open/flush pair). A stale ballot from a crashed tick is
        dropped here so its targets never survive into a fresh vote."""
        if not self._arbiter_on():
            return
        self._arbiter_open = True
        self._stop_ballots.pop(str(bracket.get("semantic_id") or ""), None)

    def _stop_resize(self, bracket: dict, venue_qty, position_id: str,
                     trigger: str, *, stage: str):
        """The single seam every stop-writer's venue call flows through.

        Arbiter ON + window open → the stage's floor is VOTED, no venue
        call, returns "held" (the writer returns False immediately: no
        journal, no stamps, no current_stop write — the flush owns all
        three for the winning vote). Anything else → legacy direct
        resize_protection bit-for-bit."""
        if self._arbiter_on() and self._arbiter_open:
            sid = str(bracket.get("semantic_id") or "")
            ballot = self._stop_ballots.setdefault(sid, [])
            sa.propose(ballot, stage=stage, target=trigger)
            return "held"
        return self.resize_protection(bracket, venue_qty, position_id,
                                      trigger_override=trigger)

    def flush_stop_arbiter(self, bracket: dict, position: dict) -> bool:
        """Close the window: max-floor vote wins, dust epsilon vs the
        last issued floor gates the venue call, AT MOST one resize +
        one current_stop write. Returns True when the registry row
        mutated (the reconcile loop must flush). Kill OFF → clears any
        stray ballot, never touches the venue."""
        self._arbiter_open = False
        if not self._arbiter_on():
            self._stop_ballots.clear()
            return False
        sid = str(bracket.get("semantic_id") or "")
        ballot = self._stop_ballots.pop(sid, None)
        if not ballot:
            return False
        side = bracket.get("side")
        win = sa.winner(ballot, side)
        if win is None:
            return False
        stages = [p["stage"] for p in ballot]
        coalesced = [s for s in stages if s != win["stage"]]
        prev = bracket.get("current_stop") or bracket.get("stop_price")
        base = {"semantic_id": bracket.get("semantic_id"),
                "asset": bracket.get("asset"), "side": side,
                "winner_stage": win["stage"], "target": win["target"],
                "previous_stop": prev, "stages": stages,
                "coalesced": coalesced, "n": len(ballot)}
        # Hard guard: the arbiter NEVER loosens (verdicts are already
        # tighten-only; this is the belt to their suspenders).
        if prev is not None and not sa.is_tighter(side, win["target"], prev):
            append_event(self.journal, {
                "type": sa.SUPPRESSED, "reason": "not_tighter", **base})
            return False
        # Dust epsilon: sub-epsilon floor moves are not worth a venue
        # round-trip; writers re-vote next tick. stop_arbiter_dust_r > 0
        # overrides the legacy price-relative frac with a stop-distance-
        # relative epsilon (frac on a $20k-stop asset swallowed ~0.5R).
        dust = float(getattr(self.config, "stop_arbiter_dust_frac", 0.0005)
                     or 0.0)
        eps_abs: float | None = None
        dust_r = float(getattr(self.config, "stop_arbiter_dust_r", 0.0)
                       or 0.0)
        if dust_r > 0:
            try:
                entry = float(bracket.get("entry_ref") or 0)
                stop0 = float(bracket.get("stop_price") or 0)
                stop_dist = abs(entry - stop0)
                if stop_dist > 0:
                    eps_abs = dust_r * stop_dist
            except (TypeError, ValueError):
                eps_abs = None
        if prev is not None and not sa.past_dust(side, win["target"], prev,
                                                 dust, eps_abs=eps_abs):
            append_event(self.journal, {
                "type": sa.SUPPRESSED, "reason": "dust",
                "dust_frac": dust,
                "dust_r": dust_r or None, **base})
            return False
        if not isinstance(position, dict):
            return False
        try:
            venue_qty = Decimal(str(position.get("quantity") or "0"))
        except Exception:
            return False
        if venue_qty <= 0:
            return False
        # Failure backoff (2026-11-22 storm): a venue-rejected target was
        # re-attempted every tick for 13h on turbo BTC / ns_metal GOLD.
        # Same target + fresh failure → wait out the window; a DIFFERENT
        # (fresh protection) target always retries immediately. 0 = legacy.
        # Stamps live on self._arbiter_fails: the registry re-reads from
        # disk every tick, so bracket-dict stamps never survive the tick.
        backoff = float(getattr(
            self.config, "stop_arbiter_fail_backoff_s", 300.0) or 0.0)
        if backoff > 0:
            fail = self._arbiter_fails.get(sid) or {}
            now = time.time()
            if (fail.get("target") == str(win["target"])
                    and now - float(fail.get("ts") or 0.0) < backoff):
                if now - float(fail.get("log_ts") or 0.0) >= 60.0:
                    fail["log_ts"] = now
                    append_event(self.journal, {
                        "type": sa.SUPPRESSED, "reason": "fail_backoff",
                        "backoff_s": backoff, **base})
                return False
        ok = self.resize_protection(
            bracket, venue_qty, str(position.get("positionId") or ""),
            trigger_override=str(win["target"]))
        if ok is None:
            return False  # act-backoff defer — writers re-vote next tick
        refusal = None if ok else getattr(self, "_last_resize_refusal", None)
        append_event(self.journal, {
            "type": sa.COMMIT if ok else sa.FAILED,
            **({"refusal": refusal} if refusal else {}), **base})
        if ok:
            self._arbiter_fails.pop(sid, None)
        else:
            self._arbiter_fails[sid] = {
                "target": str(win["target"]), "ts": time.time(),
                "reason": refusal}
        if not ok:
            return False
        # Single write. Stamps follow the WINNING floor only (audit
        # 2026-11-17): a LOSING bank vote never sets bank_protected, and a
        # losing floor-stage vote never sets mfe_floor_armed — the phantom
        # flags made mfe_floor_standdown_reload refuse reloads against a
        # floor the venue never received. bank_protected is also earned
        # de facto when any winner locks the entry (be proof).
        bracket["current_stop"] = str(win["target"])
        locks_entry = ep.stop_locks_entry(side, win["target"],
                                          bracket.get("entry_ref"))
        if win["stage"] == "bank" or locks_entry:
            bracket["bank_protected"] = True
        if win["stage"] in ("mfe_sharpen", "live_peak", "runner_harvest"):
            bracket["mfe_floor_armed"] = True
        if not bracket.get("be_armed") and locks_entry:
            bracket["be_armed"] = True
        self.heal_be_armed_stamp(bracket)
        return True

    def _registry(self) -> dict[str, Any]:
        return read_json(self.registry_path, {"brackets": []})

    def _save_registry(self, reg: dict[str, Any]) -> None:
        atomic_write_json(self.registry_path, reg)

    def open_brackets(self) -> list[dict]:
        return [b for b in self._registry()["brackets"] if b.get("status") == "open"]

    def _respend_latch(self) -> dict[str, Any]:
        latch = read_json(self.respend_path, {})
        # Read-path TTL prune (2026-11-17): an expired latch must never cap
        # fresh budgets via a stale respend_committed. Kill
        # PROP_STATE_TTL_PRUNE=0 → legacy raw read bit-for-bit.
        if latch and bool(getattr(self.config, "state_ttl_prune_enabled", True)):
            if not pwr.latch_active(latch, time.time()):
                return {}
        return latch

    def _save_respend_latch(self, latch: dict[str, Any]) -> None:
        atomic_write_json(self.respend_path, latch)

    def _comove_flip_state(self) -> dict[str, Any]:
        return read_json(self.comove_flip_path, {})

    def _save_comove_flip_state(self, state: dict[str, Any]) -> None:
        atomic_write_json(self.comove_flip_path, state)

    def _cooloff_latches(self) -> dict[str, Any]:
        latches = read_json(self.cooloff_path, {})
        # Read-path TTL prune (2026-11-17): expired cooloff entries are
        # dropped on load. Kill PROP_STATE_TTL_PRUNE=0 → legacy raw read.
        if latches and bool(getattr(self.config, "state_ttl_prune_enabled", True)):
            return pwc.prune_expired(latches, time.time())
        return latches

    def _save_cooloff_latches(self, latches: dict[str, Any]) -> None:
        atomic_write_json(self.cooloff_path,
                          pwc.prune_expired(latches, time.time()))

    def _flip_used_today(self) -> bool:
        st = self._comove_flip_state()
        day = time.strftime("%Y-%m-%d", time.gmtime())
        return bool(st.get("used") and st.get("day") == day)

    def _mark_flip_used(self) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime())
        self._save_comove_flip_state({
            "used": True, "day": day, "used_at": time.time(),
        })

    def arm_post_win_respend(self, bracket: dict, *, now: float | None = None) -> bool:
        """Arm re-spend latch from a qualifying crypto win close. True if armed."""
        if not bool(getattr(self.config, "post_win_respend_enabled", True)):
            return False
        asset = str(bracket.get("asset") or "")
        if not ccm.is_crypto_asset(asset):
            return False
        sleeve = str(getattr(self.config, "asset_class", "all") or "all")
        if sleeve.lower() == "tradfi":
            return False
        fam = bracket.get("family") or family_of(asset)
        pnl = bracket.get("realized_pnl_final")
        risk = bracket.get("risk_usd")
        coh = bracket.get("coherence_at_entry", bracket.get("coherence"))
        if not pwr.win_qualifies(
                pnl, risk, coh,
                min_win_usd=float(getattr(
                    self.config, "post_win_respend_min_win_usd", 25.0) or 25.0),
                min_win_r=float(getattr(
                    self.config, "post_win_respend_min_win_r", 0.70) or 0.70),
                min_risk_for_r=float(getattr(
                    self.config, "post_win_respend_min_risk_for_r", 20.0)
                    or 20.0),
                coh_big=float(getattr(self.config, "eval_coh_big", 7.0)
                              or 7.0)):
            return False
        ts = float(now if now is not None else time.time())
        latch = pwr.build_latch(
            asset=asset, family=str(fam), side=bracket.get("side"),
            realized_pnl=float(pnl), risk_usd=risk, coherence=coh,
            now=ts,
            ttl_s=float(getattr(self.config, "post_win_respend_ttl_s", 5400.0)
                        or 5400.0),
            max_respend_usd=float(getattr(
                self.config, "post_win_respend_max_usd", 15.0) or 15.0),
            semantic_id=bracket.get("semantic_id"),
        )
        self._save_respend_latch(latch)
        append_event(self.journal, {
            "type": "post_win_respend_armed",
            "winner_asset": latch.get("winner_asset"),
            "winner_family": latch.get("winner_family"),
            "win_usd": latch.get("win_usd"),
            "max_respend_usd": latch.get("max_respend_usd"),
            "expires_at": latch.get("expires_at"),
            "ttl_s": latch.get("ttl_s"),
            "semantic_id": latch.get("semantic_id"),
        })
        return True

    def arm_post_win_cooloff(self, bracket: dict,
                             *, now: float | None = None) -> bool:
        """Arm/re-arm the (class, side) cooloff from a qualifying win close."""
        if not bool(getattr(self.config, "post_win_cooloff_enabled", False)):
            return False
        pnl = bracket.get("realized_pnl_final")
        risk = bracket.get("risk_usd")
        if not pwc.win_qualifies(
                pnl, risk,
                min_win_usd=float(getattr(
                    self.config, "post_win_cooloff_min_win_usd", 1.5) or 1.5),
                min_win_r=float(getattr(
                    self.config, "post_win_cooloff_min_win_r", 0.20) or 0.20)):
            return False
        ts = float(now if now is not None else time.time())
        cls = pwc.class_of(str(bracket.get("asset") or ""))
        latches = self._cooloff_latches()
        pwc.arm_latch(
            latches, asset_class=cls, side=bracket.get("side"),
            realized_pnl=float(pnl), risk_usd=risk, now=ts,
            ttl_s=float(getattr(
                self.config, "post_win_cooloff_ttl_s", 1800.0) or 1800.0),
            semantic_id=bracket.get("semantic_id"),
        )
        latch = latches[pwc.latch_key(cls, bracket.get("side"))]
        self._save_cooloff_latches(latches)
        append_event(self.journal, {
            "type": "post_win_cooloff_armed",
            "asset_class": cls,
            "side": latch.get("side"),
            "win_usd": latch.get("win_usd"),
            "expires_at": latch.get("expires_at"),
            "ttl_s": latch.get("ttl_s"),
            "wins": latch.get("wins"),
            "semantic_id": latch.get("semantic_id"),
        })
        return True

    def _place_maker_entry(self, body: dict, *, asset: str, side: str,
                           quantity: Decimal, entry: Decimal, stop: Decimal,
                           ts_ms: int, ladder, risk_usd: float,
                           sid: str) -> tuple[list[dict] | None, dict[str, Any]]:
        """Two-phase maker-first entry (2026-11-15 fee attack).

        Phase 1: entry-only limit GTC at entry_ref (maker 0.015% vs taker
        0.045% — the proven 3x tier cut). Poll the intent for a fill up to
        maker_entry_timeout_s. Phase 2: the protection legs ride a second
        batch against the now-live position (same intents = idempotent
        retry; the entry intent is the only one consumed by phase 1).

        Failure doctrine:
        - unfilled + fallback ON  -> full market bracket, FRESH ts_ms
          (the cancelled limit's intent is burnt venue-side).
        - unfilled + fallback OFF -> release risk, stand down.
        - phase-2 4xx after a fill -> naked position: close_position
          immediately, release risk, journal maker_entry_protection_failed.

        Returns (placed_or_None, meta). meta carries the final body
        (intents actually sent), group_id, entry_type, fill_s, reason.
        """
        timeout = float(getattr(self.config, "maker_entry_timeout_s", 8.0)
                        or 8.0)
        fallback = bool(getattr(self.config, "maker_entry_taker_fallback",
                                True))
        entry_order = body["orders"][0]
        entry_intent = entry_order["intentId"]
        group_id = body["orderGroupId"]
        self.budget.commit(risk_usd)
        t0 = time.time()

        def _find(intent: str) -> dict | None:
            try:
                return self.client.find_by_intent(intent)
            except Exception:
                return None

        try:
            p1 = self.client.place_orders(
                {"orders": [entry_order], "orderGroupId": group_id})
        except _VENUE_API_ERROR as exc:
            realized = self._mfp_flattened_realized(asset, t0, exc)
            self.budget.release(risk_usd, realized)
            self._note_trigger_reject(asset, exc)
            append_event(self.journal, {
                "type": "bracket_place_rejected", "semantic_id": sid,
                "asset": asset, "side": side, "phase": "maker_entry",
                "error": str(exc), "status_code": exc.status_code,
                "realized_booked": realized,
                **self._reject_geometry_context(asset, stop),
                **self._err_extra(exc),
            })
            return None, {"reason": f"place rejected: {exc}"}
        except _VENUE_UNKNOWN as exc:
            found = _find(entry_intent)
            append_event(self.journal, {
                "type": "bracket_unknown", "semantic_id": sid,
                "phase": "maker_entry",
                "error": str(exc), "reconciled": bool(found),
            })
            if not found:
                self.budget.release(risk_usd, 0.0)
                return None, {"reason": f"UNKNOWN then absent: {exc}"}
            p1 = [found]

        filled = _find(entry_intent)
        if not (filled and str(filled.get("status")) == "filled"):
            filled = None
            deadline = t0 + timeout
            while time.time() < deadline:
                o = _find(entry_intent)
                if o and str(o.get("status")) == "filled":
                    filled = o
                    break
                time.sleep(1.0)
        if filled is None:
            order_id = (p1[0] or {}).get("orderId")
            if order_id:
                try:
                    self.client.cancel_order(order_id)
                except Exception:
                    pass
            o = _find(entry_intent)  # cancel/fill race re-check
            if o and str(o.get("status")) == "filled":
                filled = o
        fill_s = time.time() - t0

        if filled is None:
            if not fallback:
                self.budget.release(risk_usd, 0.0)
                append_event(self.journal, {
                    "type": "maker_entry_unfilled_standdown",
                    "semantic_id": sid, "asset": asset, "side": side,
                    "wait_s": round(fill_s, 2),
                })
                return None, {"reason": "maker_entry_unfilled_standdown"}
            # Stale-geometry abort (fee-bleed): re-validate stop vs mark
            # before taker chase on MFP.
            if str(getattr(self.config, "venue", "propr") or "").lower() == "mfp":
                td_refuse = self._mfp_trigger_preflight(
                    asset, side, stop, sid, stage="taker_fallback")
                if td_refuse:
                    self.budget.release(risk_usd, 0.0)
                    append_event(self.journal, {
                        "type": "maker_entry_unfilled_taker_abort",
                        "semantic_id": sid, "asset": asset, "side": side,
                        "wait_s": round(fill_s, 2), "reason": td_refuse,
                    })
                    return None, {"reason": td_refuse}
            fb_ts = int(time.time() * 1000)
            fb_body = build_bracket(
                account_id=self.client.account_id, asset=asset, side=side,
                quantity=str(quantity), entry_ref=str(entry),
                stop_price=str(stop), ts_ms=fb_ts, quote=self.config.quote,
                entry_type="market", ladder=ladder,
                fee_rate=str(self.config.taker_fee_rate))
            try:
                placed = self.client.place_orders(fb_body)
            except _VENUE_API_ERROR as exc:
                realized = self._mfp_flattened_realized(asset, t0, exc)
                self.budget.release(risk_usd, realized)
                self._note_trigger_reject(asset, exc)
                append_event(self.journal, {
                    "type": "bracket_place_rejected", "semantic_id": sid,
                    "asset": asset, "side": side, "phase": "taker_fallback",
                    "error": str(exc), "status_code": exc.status_code,
                    "realized_booked": realized,
                    **self._reject_geometry_context(asset, stop),
                    **self._err_extra(exc),
                })
                return None, {"reason": f"place rejected: {exc}"}
            except _VENUE_UNKNOWN as exc:
                fb_intent = fb_body["orders"][0]["intentId"]
                found = _find(fb_intent)
                append_event(self.journal, {
                    "type": "bracket_unknown", "semantic_id": sid,
                    "phase": "taker_fallback",
                    "error": str(exc), "reconciled": bool(found),
                })
                if not found:
                    self.budget.release(risk_usd, 0.0)
                    return None, {"reason": f"UNKNOWN then absent: {exc}"}
                placed = [found]
            append_event(self.journal, {
                "type": "maker_entry_unfilled_taker_fallback",
                "semantic_id": sid, "asset": asset, "side": side,
                "wait_s": round(fill_s, 2),
            })
            return placed, {"body": fb_body,
                            "group_id": fb_body["orderGroupId"],
                            "entry_type": "market", "fill_s": fill_s}

        # Filled (maybe partially): size protection to the ACTUAL position.
        actual_qty: Decimal | None = None
        pos_pid = None
        try:
            pos = self.client.get_positions(status="open", base=asset)
            if pos:
                actual_qty = Decimal(str(pos[0].get("quantity")))
                pos_pid = pos[0].get("positionId") or pos[0].get("id")
        except Exception:
            actual_qty = None
        legs = body["orders"][1:]
        if actual_qty is not None and str(actual_qty) != str(
                entry_order["quantity"]):
            rebuilt = build_bracket(
                account_id=self.client.account_id, asset=asset, side=side,
                quantity=str(actual_qty), entry_ref=str(entry),
                stop_price=str(stop), ts_ms=ts_ms, quote=self.config.quote,
                entry_type="limit", ladder=ladder,
                fee_rate=str(self.config.taker_fee_rate))
            legs = rebuilt["orders"][1:]
        if pos_pid:
            for leg in legs:
                leg["positionId"] = pos_pid
        try:
            p2 = self.client.place_orders(
                {"orders": legs, "orderGroupId": group_id})
        except _VENUE_API_ERROR as exc:
            # Position is naked — fail CLOSED: flatten, release, journal.
            try:
                self.client.close_position(asset)
            except Exception:
                pass
            self.budget.release(risk_usd, 0.0)
            append_event(self.journal, {
                "type": "maker_entry_protection_failed", "semantic_id": sid,
                "asset": asset, "side": side,
                "error": str(exc), "status_code": exc.status_code,
            })
            return None, {
                "reason": f"maker_entry_protection_failed: {exc}"}
        except _VENUE_UNKNOWN as exc:
            sl_intent = legs[0]["intentId"]
            found = _find(sl_intent)
            if not found:
                try:
                    self.client.close_position(asset)
                except Exception:
                    pass
                self.budget.release(risk_usd, 0.0)
                append_event(self.journal, {
                    "type": "maker_entry_protection_failed",
                    "semantic_id": sid, "asset": asset, "side": side,
                    "error": f"UNKNOWN then absent: {exc}",
                })
                return None, {
                    "reason": f"maker_entry_protection_failed: {exc}"}
            p2 = [found]
        append_event(self.journal, {
            "type": "maker_entry_filled", "semantic_id": sid,
            "asset": asset, "side": side, "fill_s": round(fill_s, 2),
            "quantity": str(actual_qty or entry_order["quantity"]),
        })
        sent = dict(body)
        sent["orders"] = [entry_order] + legs
        return list(p1) + list(p2), {"body": sent, "group_id": group_id,
                                     "entry_type": "limit",
                                     "fill_s": fill_s}

    def _reject(self, sid: str, reason: str, **extra) -> BracketResult:
        payload = {
            "type": "kant_reject", "semantic_id": sid, "reason": reason,
        }
        payload.update({k: v for k, v in extra.items() if v is not None})
        append_event(self.journal, payload)
        return BracketResult(ok=False, semantic_id=sid, reason=reason)

    def _loss_veto(self, asset: str, family: str, side: str) -> dict | None:
        """Consume the probe's loss_veto artifact. Fail-OPEN on stale/
        missing/corrupt — a dead probe never freezes the fleet.

        Asset grain (Build 5): schema≠2 (old/absent) → fail CLOSED to
        EMPTY (no veto) — a legacy family-keyed artifact must never veto
        under asset keys. Kill OFF → legacy (family, side) bit-for-bit.

        Grain-miss telemetry (audit 2026-11-17): a fresh artifact whose
        schema does NOT match this consumer's grain silences veto AND
        boost with zero trace — emit a throttled loss_veto_grain_miss so
        the 4-cell publisher-schema × consumer-grain matrix is audible."""
        if not self.config.loss_veto_enabled:
            return None
        artifact = read_json(self.config.loss_veto_artifact)
        if not ls.artifact_fresh(artifact):
            return None
        if bool(getattr(self.config, "loss_veto_asset_grain_enabled", True)):
            if not isinstance(artifact, dict) or artifact.get("schema") != 2:
                self._grain_miss_event(artifact, want="asset")
                return None
            return ls.veto_for(artifact.get("stats") or {}, asset, side)
        if isinstance(artifact, dict) and artifact.get("schema") == 2:
            self._grain_miss_event(artifact, want="family")
            return None
        return ls.veto_for(artifact.get("stats") or {}, family, side)

    def _grain_miss_event(self, artifact: Any, *, want: str) -> None:
        """Throttled (300s) grain-mismatch telemetry — fires at most once
        per ttl across all entry attempts (the miss is a fleet-level
        wiring defect, not a per-candidate fact)."""
        try:
            now = time.time()
            last = getattr(self, "_grain_miss_log_ts", 0.0) or 0.0
            if now - last < 300.0:
                return
            self._grain_miss_log_ts = now
            append_event(self.journal, {
                "type": "loss_veto_grain_miss",
                "want_grain": want,
                "artifact_schema": (artifact or {}).get("schema")
                if isinstance(artifact, dict) else None,
                "asset_grain_enabled": bool(getattr(
                    self.config, "loss_veto_asset_grain_enabled", True)),
            })
        except Exception:
            return

    def place_bracket(self, asset: str, side: str, risk_usd: float,
                      entry_ref: float, stop_price: float,
                      ladder=DEFAULT_LADDER, entry_type: str = "market",
                      coherence: float | None = None,
                      formation: dict | None = None,
                      signal_meta: dict | None = None) -> BracketResult:
        ts_ms = int(time.time() * 1000)
        sid = semantic_id("acct1", asset, ts_ms)

        if not self.config.enabled:
            return self._reject(sid, "PROP_ENABLED=false")
        if self.config.disabled_file.exists():
            return self._reject(sid, "DISABLED touch-file present")
        if self.drawdown.state is None:
            return self._reject(sid, "no equity register — ABSTAIN")
        mult = self.drawdown.mult
        if mult <= 0:
            return self._reject(sid, f"drawdown band {self.drawdown.state.band} forbids new risk")
        # Evaluation: risk_for_signal already sized the big bet. Legacy
        # risk_cap clamps at r_max ($7.5) and would kant_reject every
        # coh>7 approval — live undershoot vs e9cc7f3 doctrine.
        cap = ep.risk_ceiling(
            self.config.profile, self.budget.remaining,
            self.drawdown.state.headroom, self.config.hard_zero_headroom_usd,
            self.config.eval_trend_budget_usd)
        if cap is None:
            cap = self.budget.risk_cap(mult)
        if risk_usd > cap:
            return self._reject(sid, f"risk ${risk_usd:.2f} > cap ${cap:.2f}")
        open_n = len(self.open_brackets())
        if open_n >= self.config.max_positions:
            return self._reject(sid, "max_positions reached")
        # Eval slot reserve: probes must not squat the last owner slot(s)
        # reserved for big bets. Per-class bar (CEO 2026-11-18 item 2):
        # flat eval_coh_big (7.5) would brick the reserve on tradfi seats
        # forever — stocks never print >4.24; the tradfi bar is 4.0/3.5.
        _coh_big = ep.coh_big_for(
            asset, ts_ms / 1000.0, base=self.config.eval_coh_big,
            tradfi=getattr(self.config, "eval_coh_big_tradfi", None),
            tradfi_usopen=getattr(
                self.config, "eval_coh_big_tradfi_usopen", None))
        reserve_reason = ep.slot_reserve_verdict(
            self.config.profile,
            bool(getattr(self.config, "slot_reserve_enabled", False)),
            coherence, open_n, self.config.max_positions,
            int(getattr(self.config, "slot_reserve_slots", 1) or 1),
            _coh_big)
        if reserve_reason:
            return self._reject(
                sid, reserve_reason,
                **ep.slot_reserve_geometry(
                    coherence, open_n, self.config.max_positions,
                    int(getattr(self.config, "slot_reserve_slots", 1) or 1),
                    _coh_big))
        fam = family_of(asset)
        open_now = self.open_brackets()
        if self.config.family_cap_enabled:
            for held in open_now:
                if (held["side"] == side and held["asset"] != asset
                        and family_of(held["asset"]) == fam):
                    return self._reject(
                        sid, f"family cap: {fam} {side} held by {held['asset']}")
        # Founding §12.1 index OR tech-individuals LIVE (2026-12-01).
        # Sleeve-local; company path lives in main on book_view.
        # PROP_INDEX_BASKET_GATE=0 kill.
        _ib_reason = ib.index_basket_verdict(
            bool(getattr(self.config, "index_basket_enabled", True)),
            asset, side, open_now)
        if _ib_reason:
            return self._reject(sid, _ib_reason)
        # §12.2 harvest fascia defense-in-depth (CEO 2026-12-01): main
        # admission already refuses; place_bracket path must too.
        # Scores injected via optional cascade_scores kw when wired;
        # without scores fail-OPEN (no invent). Kill PROP_HARVEST_FASCIA=0.
        _harv = csh.harvest_admission_verdict(
            bool(getattr(self.config, "harvest_fascia_enabled", True)),
            asset, side,
            str(getattr(self.config, "asset_class", "all") or "all"),
            getattr(self, "_cascade_scores_fn", lambda: None)()
            if callable(getattr(self, "_cascade_scores_fn", None))
            else None,
            float(getattr(self.config, "harvest_fascia_floor", 0.75)
                  or 0.75))
        if _harv:
            return self._reject(sid, _harv)
        # Family opposite earned-flip (2026-11-30): coh vs book_coh +
        # same-PnL kappa — not blind refuse (trend can change).
        opp_reason, opp_detail = fopp.family_opposite_verdict(
            bool(getattr(self.config, "family_opposite_enabled", True)),
            asset, side, open_now,
            coherence=coherence,
            lam=float(getattr(
                self.config, "family_opposite_coh_lambda", 1.15) or 1.15),
            delta=float(getattr(
                self.config, "family_opposite_coh_delta", 0.50) or 0.50),
            gamma=float(getattr(
                self.config, "family_opposite_kappa_boost", 1.00) or 1.00),
            coh_floor=float(getattr(
                self.config, "family_opposite_coh_floor", 2.0) or 2.0),
            upnl_min=float(getattr(
                self.config, "family_opposite_upnl_min", 1.0) or 1.0))
        if opp_detail.get("book_coh") is not None:
            append_event(self.journal, {
                "type": ("family_opposite_block" if opp_reason
                         else "family_opposite_allow"),
                "semantic_id": sid, "asset": asset, "side": side,
                **{k: v for k, v in opp_detail.items() if k != "event"},
            })
        if opp_reason:
            return self._reject(sid, opp_reason, **{
                k: v for k, v in opp_detail.items() if k != "event"})
        # Mixed-book admission freeze (2026-11-30): refuse adds that
        # deepen a κ-high β-cancel family. Kill via arbiter OFF or
        # PROP_MIXED_BOOK_ADMISSION_FREEZE=0.
        if (bool(getattr(self.config, "mixed_book_arbiter_enabled", True))
                and bool(getattr(
                    self.config, "mixed_book_admission_freeze_enabled",
                    True))):
            from .brains import mixed_book_arbiter as mba
            _freeze = mba.admission_freeze_verdict(
                True, asset, side, open_now,
                kappa_min=float(getattr(
                    self.config, "mixed_book_kappa_min", 0.50) or 0.50))
            if _freeze:
                append_event(self.journal, {
                    "type": "mixed_book_add_freeze",
                    "semantic_id": sid, "asset": asset, "side": side,
                    "reason": _freeze})
                return self._reject(sid, _freeze)
        # Crypto co-move: refuse opposite-signed adds vs dominant book β
        # (net signed risk / majority). Alts ride the same factor as
        # majors — BTC/ETH/SOL-only would miss AVAX/SOL/… hedges.
        comove = ccm.crypto_comove_verdict(
            bool(getattr(self.config, "crypto_comove_enabled", True)),
            asset, side, open_now,
            min_legs=int(getattr(self.config, "crypto_comove_min_legs", 1)
                         or 1),
            min_dom_risk_usd=float(getattr(
                self.config, "crypto_comove_min_dom_risk_usd", 0.0) or 0.0),
            asset_class=str(getattr(self.config, "asset_class", "all")
                            or "all"))
        if comove:
            # Underwater / MFE-decay flip shadow (or controlled live).
            # Default: journal would_flip, still refuse opposite hedges.
            flip_reason, flip_detail = ccm.flip_shadow_verdict(
                bool(getattr(self.config, "crypto_comove_flip_enabled", True)),
                comove, open_now,
                flip_live=bool(getattr(
                    self.config, "crypto_comove_flip_live", False)),
                prefer_flat=bool(getattr(
                    self.config, "crypto_comove_flip_prefer_flat", True)),
                min_dom_risk_usd=float(getattr(
                    self.config, "crypto_comove_min_dom_risk_usd", 0.0)
                    or 0.0),
                underwater_s=float(getattr(
                    self.config, "crypto_comove_flip_underwater_s", 900.0)
                    or 900.0),
                giveback_frac=float(getattr(
                    self.config, "crypto_comove_flip_giveback", 0.60)
                    or 0.60),
                flip_used_today=self._flip_used_today(),
            )
            if flip_detail:
                append_event(self.journal, {
                    "type": ccm.CRYPTO_COMOVE_WOULD_FLIP,
                    "semantic_id": sid, "asset": asset, "side": side,
                    **{k: v for k, v in flip_detail.items()
                       if k != "event"},
                })
            if flip_reason is None and flip_detail and flip_detail.get(
                    "allow_opposite"):
                self._mark_flip_used()
                # fall through — controlled live opposite allow
            else:
                detail = ccm.crypto_comove_detail(open_now)
                return self._reject(sid, flip_reason or comove, **{
                    k: v for k, v in detail.items() if k != "reason"})
        # Post-win re-spend latch: after a large crypto win, refuse
        # β-proximate tickets that would re-spend the gain (SOL/NEAR).
        respend_reason, respend_detail = pwr.respend_verdict(
            bool(getattr(self.config, "post_win_respend_enabled", True)),
            self._respend_latch(), asset, fam, risk_usd, time.time(),
            asset_class=str(getattr(self.config, "asset_class", "all")
                            or "all"))
        if respend_reason:
            latch = self._respend_latch()
            pwr.note_respend_block(latch)
            self._save_respend_latch(latch)
            append_event(self.journal, {
                "type": "post_win_respend_blocked", "semantic_id": sid,
                **respend_detail,
            })
            return self._reject(sid, respend_reason, **{
                k: v for k, v in respend_detail.items() if k != "reason"})
        # Post-win same-direction cooloff (2026-11-15 cluster killer):
        # a fresh qualifying win locks the (class, side) lane for the TTL.
        # Outright block — pwr's $15 respend cap still ALLOWED the $7-risk
        # salvo tickets this latch exists to kill.
        cool_reason, cool_detail = pwc.cooloff_verdict(
            bool(getattr(self.config, "post_win_cooloff_enabled", False)),
            self._cooloff_latches(), asset, side, time.time())
        if cool_reason:
            latches = self._cooloff_latches()
            pwc.note_cooloff_block(latches, asset, side)
            self._save_cooloff_latches(latches)
            append_event(self.journal, {
                "type": "post_win_cooloff_blocked", "semantic_id": sid,
                **cool_detail,
            })
            return self._reject(sid, cool_reason, **{
                k: v for k, v in cool_detail.items() if k != "reason"})
        # Pyramid law: banked runner → harvest/retouch, never second birth.
        rerisk = ep.runner_rerisk_standdown(
            self.open_brackets(), asset, side,
            enabled=bool(getattr(self.config, "bank_protect_enabled", True)),
            min_bank_usd=float(getattr(
                self.config, "bank_protect_min_usd", 20.0) or 20.0))
        if rerisk:
            return self._reject(sid, rerisk)
        veto = self._loss_veto(asset, fam, side)
        if veto:
            _vkey = (f"{asset}|{side}" if bool(getattr(
                self.config, "loss_veto_asset_grain_enabled", True))
                else f"{fam}|{side}")
            return self._reject(
                sid, f"loss veto {_vkey}: n={veto['n']} "
                     f"shrunk_exp=${veto['shrunk_expectancy']:.2f}")
        # H2 coh stamp invariant — refuse dishonest / unit-stain coh.
        coh_reason = ep.coh_stamp_verdict(
            coherence, bool(getattr(
                self.config, "coh_stamp_invariant_enabled", True)))
        if coh_reason:
            return self._reject(sid, coh_reason)
        # ATS-103: crypto fire floor — mainly high-coh crypto executes
        # (and then clears coh_big → good size). xyz: stocks never bind.
        fire_reason = ep.crypto_min_coh_fire_verdict(
            coherence, asset,
            enabled=bool(getattr(
                self.config, "crypto_min_coh_fire_enabled", True)),
            min_coh=float(getattr(
                self.config, "crypto_min_coh_fire", 7.5) or 0.0))
        if fire_reason:
            return self._reject(sid, fire_reason,
                                coherence=coherence,
                                min_coh=float(getattr(
                                    self.config, "crypto_min_coh_fire", 7.5)
                                    or 7.5))
        # Governor 2026-11-15: tradfi fire floor — the sub-4 stock churn
        # loop (GOLD x24 re-entries) was the turbo2 bleed. 0.0 -> legacy.
        tfire_reason = ep.tradfi_min_coh_fire_verdict(
            coherence, asset,
            enabled=bool(getattr(
                self.config, "tradfi_min_coh_fire_enabled", True)),
            min_coh=float(getattr(
                self.config, "tradfi_min_coh_fire", 0.0) or 0.0))
        if tfire_reason:
            return self._reject(sid, tfire_reason,
                                coherence=coherence,
                                min_coh=float(getattr(
                                    self.config, "tradfi_min_coh_fire", 0.0)
                                    or 0.0))

        entry = Decimal(str(entry_ref))
        stop = Decimal(str(stop_price))
        # Widen-only BIRTH stop floor (2026-11-19): max(pct×mark,
        # atr_mult×ATR). Crypto 0.75% / tradfi 0.50%; ATR dark → pct.
        # Constant risk_usd shrinks notional. Kill PROP_STOP_FLOOR=0.
        if bool(getattr(self.config, "stop_floor_enabled", True)):
            _atr = None
            if signal_meta:
                _atr = signal_meta.get("atr") or signal_meta.get("atr_abs")
            _new_stop, _floored, _sf_detail = sf.stop_floor_verdict(
                float(stop), float(entry), side,
                mark=float(entry),
                atr=_atr,
                atr_mult=float(getattr(
                    self.config, "stop_floor_atr_mult", 1.0) or 1.0),
                asset_class=str(getattr(
                    self.config, "asset_class", "all") or "all"),
                crypto_pct=float(getattr(
                    self.config, "stop_floor_pct_crypto", 0.75) or 0.75),
                tradfi_pct=float(getattr(
                    self.config, "stop_floor_pct_tradfi", 0.50) or 0.50),
            )
            if _floored:
                stop = Decimal(str(_new_stop))
                stop_price = float(stop)
                append_event(self.journal, {
                    "type": "stop_floored", "semantic_id": sid,
                    "asset": asset, "side": side, **{
                        k: v for k, v in _sf_detail.items()
                        if k not in ("floored",)},
                })
        stop_dist = abs(entry - stop)
        if stop_dist <= 0:
            return self._reject(sid, "zero stop distance")
        quantity = Decimal(str(risk_usd)) / stop_dist
        try:
            min_qty, decimals = spec_for(asset)
        except KeyError as exc:
            return self._reject(sid, str(exc))
        if quantity < min_qty:
            return self._reject(sid, f"qty {quantity} below venue min {min_qty} "
                                     f"(risk ${risk_usd:.2f} too small for stop distance)")
        # Governor floor (2026-11-14): tradfi eval entries carry a minimum
        # notional so the challenge book trades meaningful size. Sub-floor
        # sizes bump up; risk scales with stop distance and is committed
        # honestly below. Kill: PROP_EVAL_TRADFI_MIN_NOTIONAL_USD=0.
        min_notional = float(getattr(
            self.config, "eval_tradfi_min_notional_usd", 0.0) or 0.0)
        if (min_notional > 0
                and str(getattr(self.config, "asset_class", "all")
                        or "all") == "tradfi"):
            floor_qty = round_qty(Decimal(str(min_notional)) / entry, decimals)
            if quantity < floor_qty:
                if floor_qty < min_qty:
                    return self._reject(
                        sid, f"floor qty {floor_qty} below venue min {min_qty}")
                quantity = floor_qty
                risk_usd = float(quantity * stop_dist)
                if risk_usd > cap:
                    return self._reject(
                        sid, f"floor-bumped risk ${risk_usd:.2f} > cap ${cap:.2f}")
                append_event(self.journal, {
                    "type": "tradfi_min_notional_bump", "semantic_id": sid,
                    "asset": asset, "side": side,
                    "min_notional_usd": min_notional,
                    "risk_usd": round(risk_usd, 4),
                })
        # Ghost-150k instrument (2026-11-14): ALL-asset min-notional floor —
        # the demo sleeve places real $10k+ fills at the proven edge points
        # so the journal measures avg return at large capital BEFORE the
        # account purchase. Same honest-risk contract as the tradfi floor:
        # bumped risk is recomputed, committed below, re-checked vs cap.
        # Kill: PROP_GHOST_MIN_NOTIONAL_USD=0.
        ghost_floor = float(getattr(
            self.config, "ghost_min_notional_usd", 0.0) or 0.0)
        if ghost_floor > 0 and float(quantity * entry) < ghost_floor:
            ghost_qty = round_qty(Decimal(str(ghost_floor)) / entry, decimals)
            if ghost_qty < min_qty:
                return self._reject(
                    sid, f"ghost floor qty {ghost_qty} below venue min {min_qty}")
            quantity = ghost_qty
            risk_usd = float(quantity * stop_dist)
            if risk_usd > cap:
                return self._reject(
                    sid, f"ghost-bumped risk ${risk_usd:.2f} > cap ${cap:.2f}")
            append_event(self.journal, {
                "type": "ghost_min_notional_bump", "semantic_id": sid,
                "asset": asset, "side": side,
                "ghost_min_notional_usd": ghost_floor,
                "risk_usd": round(risk_usd, 4),
            })
        # Rotation-policy cost gate (§4): round-trip taker cost must stay
        # under cost_risk_max_frac of planned risk. notional = risk /
        # stop_dist_pct, so this binds exactly when the stop is tight
        # relative to fees — the dust-scalp class dies here.
        # ATS-35/39: eval sleeves use cost-aware max_frac (hard-capped) so
        # ATR stops that print ~$1.29 rt on a $5 probe are not auto-killed;
        # kill-switch-off stays at base frac per sleeve.
        notional = quantity * entry
        rt_cost = notional * Decimal(str(self.config.taker_fee_rate)) * 2
        cost_frac = ep.cost_aware_max_frac(
            self.config.profile, asset,
            bool(getattr(self.config, "eval_tradfi_min_risk_enabled", False)),
            float(self.config.cost_risk_max_frac),
            float(entry), float(stop),
            float(self.config.taker_fee_rate),
            float(getattr(self.config, "eval_tradfi_cost_hard_cap", 0.30)
                  or 0.30),
            crypto_enabled=bool(getattr(
                self.config, "eval_crypto_min_risk_enabled", False)),
            crypto_hard_cap=float(getattr(
                self.config, "eval_crypto_cost_hard_cap", 0.30) or 0.30))
        if rt_cost > Decimal(str(risk_usd)) * Decimal(str(cost_frac)):
            return self._reject(
                sid, f"round-trip cost ${rt_cost:.2f} > "
                     f"{cost_frac:.0%} of ${risk_usd:.2f} risk")
        # Cost-to-expected-move ceiling (Θ). Complements the hard-cap
        # allowance raise above: refuse fee-dominated geometry without
        # mutating cost_frac. Shadow journals when live=False.
        cm_reason, cm_detail = cmg.cost_move_verdict(
            bool(getattr(self.config, "cost_move_gate_enabled", True)),
            bool(getattr(self.config, "cost_move_gate_live", True)),
            notional=float(notional),
            taker_rate=float(self.config.taker_fee_rate),
            risk_usd=risk_usd,
            theta=float(getattr(self.config, "cost_move_theta", 0.25)
                        or 0.25),
            asset_class=str(getattr(self.config, "asset_class", "all")
                            or "all"),
            asset=asset,
        )
        if cm_detail.get("would_block") or cm_detail.get("shadow"):
            append_event(self.journal, {
                "type": ("cost_to_expected_move_blocked"
                         if cm_reason else "cost_to_expected_move_would_block"),
                "semantic_id": sid, "asset": asset, **cm_detail,
            })
        if cm_reason:
            return self._reject(sid, cm_reason, **{
                k: v for k, v in cm_detail.items() if k != "reason"})
        # Eval-profile margin cap: leverage is margin-efficiency only (risk
        # is stop-bounded), so big notional is reachable exactly on the
        # 10x/8x/25x venue classes; 2x alts size down to the cap.
        equity = self.drawdown.state.equity if self.drawdown.state else 0.0
        ok_margin = ep.margin_ok(self.config.profile, float(notional),
                                 asset, equity, self.config.eval_margin_cap_frac)
        if ok_margin is False:
            return self._reject(
                sid, f"margin ${float(notional) / ep.leverage_for(asset):.2f} "
                     f"> {self.config.eval_margin_cap_frac:.0%} of equity "
                     f"${equity:.2f} (lev {ep.leverage_for(asset)}x)")

        # MFP trigger-direction preflight — refuse before ANY order fires.
        if str(getattr(self.config, "venue", "propr") or "").lower() == "mfp":
            td_refuse = self._mfp_trigger_preflight(asset, side, stop, sid)
            if td_refuse:
                return self._reject(sid, td_refuse)

        maker_meta: dict[str, Any] = {}
        maker_used = (entry_type == "market" and bool(getattr(
            self.config, "maker_entry_enabled", False)))
        if maker_used:
            # Maker-first (fee attack): limit entry, fill-verify, then
            # protection. Single-batch limit WITHOUT fill-verify is the
            # 09-28 late-fill orphan class — resting conditionals on an
            # unfilled entry get reconciled closed, then fill naked.
            body = build_bracket(
                account_id=self.client.account_id, asset=asset, side=side,
                quantity=str(quantity), entry_ref=str(entry),
                stop_price=str(stop), ts_ms=ts_ms, quote=self.config.quote,
                entry_type="limit", ladder=ladder,
                fee_rate=str(self.config.taker_fee_rate),
            )
            placed, maker_meta = self._place_maker_entry(
                body, asset=asset, side=side, quantity=quantity,
                entry=entry, stop=stop, ts_ms=ts_ms, ladder=ladder,
                risk_usd=risk_usd, sid=sid)
            if placed is None:
                return BracketResult(ok=False, semantic_id=sid,
                                     reason=str(maker_meta.get(
                                         "reason", "maker_entry_failed")))
            body = maker_meta["body"]
        else:
            body = build_bracket(
                account_id=self.client.account_id, asset=asset, side=side,
                quantity=str(quantity), entry_ref=str(entry), stop_price=str(stop),
                ts_ms=ts_ms, quote=self.config.quote, entry_type=entry_type, ladder=ladder,
                fee_rate=str(self.config.taker_fee_rate),
            )

            self.budget.commit(risk_usd)
            try:
                placed = self.client.place_orders(body)
            except _VENUE_API_ERROR as exc:
                # 4xx reject (429/geometry): the batch does NOT exist venue-side
                # unless MFP flatten-at-birth already round-tripped the entry.
                realized = self._mfp_flattened_realized(
                    asset, ts_ms / 1000.0, exc)
                self.budget.release(risk_usd, realized)
                self._note_trigger_reject(asset, exc)
                append_event(self.journal, {
                    "type": "bracket_place_rejected", "semantic_id": sid,
                    "asset": asset, "side": side,
                    "error": str(exc), "status_code": exc.status_code,
                    "realized_booked": realized,
                    **self._reject_geometry_context(asset, stop),
                    **self._err_extra(exc),
                })
                return BracketResult(ok=False, semantic_id=sid,
                                     reason=f"place rejected: {exc}")
            except _VENUE_UNKNOWN as exc:
                # 5xx/timeout: the batch may exist venue-side. Reconcile by intentId.
                entry_intent = intent_ulid(self.client.account_id, f"{asset}-entry", ts_ms)
                found = None
                try:
                    found = self.client.find_by_intent(entry_intent)
                except Exception:
                    pass
                append_event(self.journal, {
                    "type": "bracket_unknown", "semantic_id": sid,
                    "error": str(exc), "reconciled": bool(found),
                })
                if not found:
                    self.budget.release(risk_usd, 0.0)
                    return BracketResult(ok=False, semantic_id=sid,
                                         reason=f"UNKNOWN then absent: {exc}")
                placed = [found]

        coh_entry = None
        try:
            if coherence is not None:
                coh_entry = float(coherence)
                if coh_entry != coh_entry:  # NaN
                    coh_entry = None
        except (TypeError, ValueError):
            coh_entry = None
        # C1 (2026-11-21): seed geometry — stamped at birth, NEVER rebased.
        # Adds move the blended entry toward the tape; the seed block is the
        # thesis-proof plane (seed TP1 reach = the trade was tested at the
        # size it was born with). Kill-off → no seed fields anywhere.
        seed_block: dict[str, Any] = {}
        if bool(getattr(self.config, "seed_tracker_enabled", True)):
            try:
                rr1 = Decimal(str(ladder[0][0]))
                tp1 = tp_price(Decimal(str(entry)), Decimal(str(stop)), rr1,
                               side, Decimal(str(self.config.taker_fee_rate)))
                seed_block = {
                    "seed": {
                        "qty": str(quantity),
                        "entry_ref": str(entry),
                        "stop_price": str(stop),
                        "tp1_price": fmt(tp1),
                        "seed_r_usd": risk_usd,
                    },
                    "seed_tp1_reached": False,
                    "fill_prices": [str(entry)],
                }
            except Exception:
                seed_block = {}
        reg = self._registry()
        reg["brackets"].append({
            "semantic_id": sid,
            "group_id": body["orderGroupId"],
            "asset": asset,
            "side": side,
            "family": fam,
            "quantity": str(quantity),
            "risk_usd": risk_usd,
            "entry_ref": str(entry),
            "stop_price": str(stop),
            "current_stop": str(stop),
            "be_armed": False,
            "reloads": 0,
            "coherence_at_entry": coh_entry,
            **({"formation_unit": formation.get("unit"),
                "edge_point": formation.get("edge_point")}
               if formation else {}),
            "order_ids": [o.get("orderId") for o in placed],
            "intents": [o["intentId"] for o in body["orders"]],
            "opened_ts": time.time(),
            "absence_count": 0,
            "status": "open",
            **seed_block,
            **({"entry_type": maker_meta.get("entry_type"),
                "entry_fill_s": round(float(maker_meta["fill_s"]), 2)}
               if maker_meta else {}),
            # WS-A additive stamp (hole d): envelope v2 ids ride the row
            # so journal joins and re-entry latches see the signal epoch.
            # Epoch-less legacy rows stay valid (keys absent).
            **({k: signal_meta[k]
                for k in ("signal_id", "signal_ts", "epoch")
                if signal_meta and signal_meta.get(k) is not None}),
            # E1 birth identity (consciousness) — cortex may be dark on
            # stock; QUIET/absent is honest fail-OPEN.
            **({k: signal_meta[k]
                for k in ("dominant_tier", "arbiter_rule", "suppressed_n",
                          "regime_at_entry", "trend_phase_at_entry",
                          "cascade_z")
                if signal_meta and signal_meta.get(k) is not None}),
        })
        self._save_registry(reg)
        # Accumulate proximate re-spend when a place cleared the latch budget.
        latch = self._respend_latch()
        if pwr.latch_active(latch, time.time()) and pwr.beta_proximate(
                latch.get("winner_family"), fam):
            pwr.note_respend_commit(latch, risk_usd)
            self._save_respend_latch(latch)
        append_event(self.journal, {
            "type": "bracket_placed", "semantic_id": sid,
            "asset": asset, "side": side, "quantity": str(quantity),
            "risk_usd": risk_usd, "stop": str(stop),
            "orders": len(placed),
            **({"entry_type": maker_meta.get("entry_type"),
                "entry_fill_s": round(float(maker_meta["fill_s"]), 2)}
               if maker_meta else {}),
            **({"formation_unit": formation.get("unit"),
                "edge_point": formation.get("edge_point")}
               if formation else {}),
        })
        return BracketResult(ok=True, semantic_id=sid,
                             group_id=body["orderGroupId"], orders=placed)

    @staticmethod
    def _best_realized(venue_realized: float,
                       trades_realized: float | None) -> float:
        """Prefer closing-leg trade sum when open-position realizedPnl is
        near-zero / stale (turbo BTC bank_protect blind — venue ~−$0.04
        while TP partials already banked)."""
        booked = float(venue_realized)
        if trades_realized is None:
            return booked
        try:
            tr = float(trades_realized)
        except (TypeError, ValueError):
            return booked
        if abs(tr) >= abs(booked) or (abs(booked) < 0.01 and abs(tr) > 0.0):
            return tr
        return booked

    def sync_bracket_size(self, bracket: dict, position: dict,
                          trades_realized: float | None = None) -> bool:
        """Reconcile registry truth against the venue position after fills.

        TP rung fills shrink the venue position but never the registry — the
        resting stop stays sized for the ORIGINAL quantity, and venue
        behavior on an oversized reduceOnly stop is untested (clamp vs
        reject vs flip: a reject leaves the runner naked). On shrink:
        release the harvested slice of committed risk, book the realized
        delta, re-place the stop at venue size, THEN update the registry
        (retry next tick if the venue work fails). Returns True when the
        registry row changed.

        trades_realized (optional): sum of reduce/close fill PnL since open
        — stamps realized_booked so bank_protect (≥$20) can arm even when
        position.realizedPnl stays near zero on the open runner."""
        if not isinstance(position, dict):
            return False
        sid = bracket.get("semantic_id", "")
        try:
            venue_qty = Decimal(str(position.get("quantity")))
            reg_qty = Decimal(str(bracket["quantity"]))
            venue_realized = float(position.get("realizedPnl", 0.0))
        except Exception:
            return False
        if venue_qty <= 0:
            return False
        booked_src = self._best_realized(venue_realized, trades_realized)
        prev_booked = float(bracket.get("realized_booked", 0.0) or 0.0)
        booked_changed = abs(booked_src - prev_booked) > 1e-9
        if venue_qty > reg_qty * Decimal("1.02"):
            # Reload fills GROW the venue position: re-place the stop at the
            # grown size (current_stop — tighten-only already enforced at
            # the reload site). Registry quantity stamped up so the next
            # reconcile sees parity. No budget touch — the reload already
            # committed its own risk line.
            ok = self.resize_protection(bracket, venue_qty,
                                        str(position.get("positionId") or ""))
            if ok is None:
                return False  # act-backoff defer — no size stamp
            append_event(self.journal, {
                "type": "bracket_size_grown", "semantic_id": sid,
                "asset": bracket.get("asset"), "registry_qty": str(reg_qty),
                "venue_qty": str(venue_qty), "protection_resized": ok,
            })
            if not ok:
                return False  # retried next reconcile
            bracket["quantity"] = str(venue_qty)
            if booked_changed:
                bracket["realized_booked"] = booked_src
            return True
        if venue_qty >= reg_qty * Decimal("0.98"):
            # Qty flat — still refresh realized_booked from trades so
            # bank_protect can arm after TP fills that left qty≈registry
            # (fee dust / rounding) or when a prior sync booked venue≈0.
            if not booked_changed:
                return False
            bracket["realized_booked"] = booked_src
            append_event(self.journal, {
                "type": "realized_booked_synced", "semantic_id": sid,
                "asset": bracket.get("asset"),
                "realized_booked": booked_src,
                "venue_realized": venue_realized,
                "trades_realized": trades_realized,
            })
            if self.protect_realized_bank(bracket, position,
                                          defer_to_arbiter=True):
                pass
            return True
        frac_remaining = float(venue_qty / reg_qty)
        already = float(bracket.get("risk_released", 0.0))
        release = bracket["risk_usd"] * (1.0 - frac_remaining) - already
        realized_delta = booked_src - prev_booked
        # P0 2026-12-01: budget.release + risk_released/realized stamps MUST
        # wait until resize_protection succeeds. A defer (None) or fail
        # (False) leaves registry unsaved → next reconcile recomputed the
        # same release and inflated budget.remaining / realized (false
        # trend_day ceiling). Venue work first; bookkeeping after.
        # Free oversize TP allocation BEFORE stop resize (exit-allocation
        # groups TP separately from SL, but oversized TPs still bind the
        # position and starve a cancel-first re-place on some tapes).
        self._resync_take_limits(bracket, venue_qty)
        ok = self.resize_protection(bracket, venue_qty,
                                    str(position.get("positionId") or ""))
        if ok is None:
            return False  # act-backoff / mark-side defer — no budget touch
        append_event(self.journal, {
            "type": "bracket_size_synced", "semantic_id": sid,
            "asset": bracket.get("asset"), "registry_qty": str(reg_qty),
            "venue_qty": str(venue_qty), "protection_resized": ok,
            "risk_released": round(release, 4),
            "realized_delta": round(realized_delta, 4),
            "realized_booked": booked_src,
            "trades_realized": trades_realized,
        })
        if not ok:
            return False  # registry stays stale -> retried next reconcile
        if release > 0 and self.budget.state is not None:
            self.budget.release(release, max(0.0, realized_delta))
            bracket["risk_released"] = already + release
            # WHY: this shrink path already releases positive partials — the
            # close site subtracts this accumulator so the signed realized
            # leg is never double-counted (2026-11-17 Build 3).
            if bool(getattr(self.config, "budget_realized_enabled", True)):
                prev_rel = float(bracket.get("budget_realized_released", 0.0)
                                 or 0.0)
                bracket["budget_realized_released"] = (
                    prev_rel + max(0.0, realized_delta))
        bracket["realized_booked"] = booked_src
        bracket["quantity"] = str(venue_qty)
        self._resync_take_limits(bracket, venue_qty)
        # Institutional MFE: once a partial bank lands, lock remainder so
        # the bank cannot return (Dayo 75% BTC @ ~$20). Tighten-only.
        if self.protect_realized_bank(bracket, position,
                                      defer_to_arbiter=True):
            pass  # registry already dirty; stop stamped inside
        return True

    def rebase_entry_from_venue(self, bracket: dict, position: dict) -> bool:
        """Rebase signal entry_ref → venue entryPrice (BTC #2 fill gap).

        Must run before BE/trail/MFE so R math sees the fill, not the
        signal. Journaled; resets phantom mfe_peak_r inside the brain.

        F0b risk re-commit (CEO 2026-11-18 item 6 / E2 gate): a real
        rebase changes the risk the fill geometry implies (qty × |new
        entry − birth stop|). |Δrisk| > $1 journals
        rebase_risk_recommitted; new risk above the place cap journals
        rebase_risk_cap_breach and flattens the bracket (registry close
        rides the normal absence path so the pnl stamp chain stays
        intact). Event spellings are E2 gate criteria — do not rename."""
        if not isinstance(position, dict):
            return False
        prev = ep.rebase_entry_from_venue(
            bracket, position,
            min_rel_diff=float(getattr(
                self.config, "rebase_min_rel_diff", 5e-4) or 5e-4),
            rel_tol_scale_invariant=bool(getattr(
                self.config, "close_snapshot_rel_tol_enabled", True)),
            sync_seed=bool(getattr(
                self.config, "rebase_sync_seed_enabled", True)))
        if prev is None:
            return False
        append_event(self.journal, {
            "type": "entry_rebased_from_venue",
            "semantic_id": bracket.get("semantic_id"),
            "asset": bracket.get("asset"),
            "previous_entry": prev,
            "entry_ref": bracket.get("entry_ref"),
            "venue_entry": position.get("entryPrice"),
        })
        sid = bracket.get("semantic_id")
        # NVDA MFP 2026-11-30: adverse fill walked into birth stop
        # (tradfi 0.50% floor → 0.24% effective) → −$15 in 50s. Widen-only
        # re-floor against the NEW entry before risk re-commit.
        if bool(getattr(self.config, "rebase_stop_refloor_enabled", True)):
            try:
                _en = float(bracket.get("entry_ref") or 0.0)
                _old_stop = float(bracket.get("current_stop")
                                  or bracket.get("stop_price") or 0.0)
                _side = str(bracket.get("side") or "")
                _ac = str(getattr(self.config, "asset_class", "all") or "all")
                if _en > 0 and _old_stop > 0 and _side in ("buy", "sell"):
                    _new_stop, _floored, _sf = sf.stop_floor_verdict(
                        _old_stop, _en, _side,
                        mark=_en,
                        asset_class=_ac,
                        atr_mult=float(getattr(
                            self.config, "stop_floor_atr_mult", 1.0) or 1.0),
                        crypto_pct=float(getattr(
                            self.config, "stop_floor_pct_crypto", 0.75)
                            or 0.75),
                        tradfi_pct=float(getattr(
                            self.config, "stop_floor_pct_tradfi", 0.50)
                            or 0.50),
                    )
                    if _floored and _new_stop is not None:
                        _prev_stop = bracket.get("current_stop") or bracket.get(
                            "stop_price")
                        bracket["stop_price"] = str(_new_stop)
                        bracket["current_stop"] = str(_new_stop)
                        append_event(self.journal, {
                            "type": "rebase_stop_refloored",
                            "semantic_id": sid,
                            "asset": bracket.get("asset"),
                            "side": _side,
                            "entry": _en,
                            "previous_stop": _prev_stop,
                            "new_stop": str(_new_stop),
                            "old_dist": round(abs(_en - _old_stop), 6),
                            "new_dist": round(abs(_en - float(_new_stop)), 6),
                            "floor_pct": _sf.get("floor_pct"),
                        })
                        # Push venue stop now — waiting for management tick
                        # leaves the death-band stop live.
                        try:
                            _vq = Decimal(str(
                                position.get("quantity")
                                or bracket.get("quantity") or "0"))
                            _pid = str(position.get("positionId") or "")
                            if _vq > 0:
                                self._stop_resize(
                                    bracket, _vq, _pid, str(_new_stop),
                                    stage="rebase_refloor")
                        except Exception as _exc:
                            append_event(self.journal, {
                                "type": "rebase_stop_refloor_resize_failed",
                                "semantic_id": sid,
                                "asset": bracket.get("asset"),
                                "error": str(_exc)[:160],
                            })
            except Exception as _exc:
                append_event(self.journal, {
                    "type": "rebase_stop_refloor_error",
                    "semantic_id": sid,
                    "asset": bracket.get("asset"),
                    "error": str(_exc)[:160],
                })
        try:
            qty = float(bracket.get("quantity") or 0.0)
            new_entry = float(bracket.get("entry_ref") or 0.0)
            stop = float(bracket.get("stop_price")
                         or bracket.get("current_stop") or 0.0)
            old_risk = float(bracket.get("risk_usd") or 0.0)
        except (TypeError, ValueError):
            return True
        if qty <= 0 or new_entry <= 0 or stop <= 0:
            return True
        new_risk = qty * abs(new_entry - stop)
        delta = new_risk - old_risk
        # Registry truth (2026-12-02): booked risk always reflects the venue
        # geometry; sub-$1 drift updates the book without budget churn.
        bracket["risk_usd"] = new_risk
        if abs(delta) <= 1.0:
            return True
        # |Δ| > $1: move the budget with the book so committed stays honest.
        if delta > 0:
            self.budget.commit(delta)
        else:
            self.budget.release(-delta, 0.0)
        _mult = (self.drawdown.mult
                 if self.drawdown.state is not None else None)
        append_event(self.journal, {
            "type": "rebase_risk_recommitted",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "old_risk": round(old_risk, 4),
            "new_risk": round(new_risk, 4),
            "mult_at_rebase": _mult,
        })
        cap = None
        _over_budget = False
        if self.drawdown.state is not None:
            _remaining = self.budget.remaining
            if bool(getattr(
                    self.config, "rebase_cap_own_commit_fix_enabled", True)):
                # F3 (2026-12-20 hyro phantom): the delta commit above
                # already moved this bracket's OWN risk into committed,
                # so remaining excluded it — new_risk > remaining was
                # then guaranteed once the day budget sat mostly in this
                # bracket itself (12 same-price aborts, cap $1-5).
                # Compare against placement-time semantics (own risk not
                # yet committed) and keep a genuine overrun
                # (committed > budget) as a real breach.
                _remaining = _remaining + new_risk
                _st = self.budget.state
                _over_budget = bool(
                    _st is not None
                    and float(_st.committed) > float(_st.budget))
            cap = ep.risk_ceiling(
                self.config.profile, _remaining,
                self.drawdown.state.headroom,
                self.config.hard_zero_headroom_usd,
                self.config.eval_trend_budget_usd)
            if cap is None:
                cap = self.budget.risk_cap(self.drawdown.mult)
        if _over_budget or (cap is not None and new_risk > cap):
            append_event(self.journal, {
                "type": "rebase_risk_cap_breach",
                "semantic_id": sid, "asset": bracket.get("asset"),
                "new_risk": round(new_risk, 4),
                "cap": round(float(cap), 4),
                "over_budget": _over_budget,
                "mult_at_rebase": _mult,
            })
            try:
                self.client.cancel_all_open(base=bracket["asset"])
                self.client.close_position(bracket["asset"])
            except Exception as exc:
                append_event(self.journal, {
                    "type": "flatten_error", "semantic_id": sid,
                    "error": str(exc)})
            return True
        # E2-W2 (2026-11-19): SOFT stretch (new_risk ≤ cap, so the flatten
        # above did not fire) beyond tolerance downsizes back to the
        # committed risk — a venue fill gap must not silently ride 2.83×
        # the budget (TRX $7→$19.84). Fail-OPEN: reduce error → stay at
        # new_risk (same as today). Kill PROP_REBASE_DOWNSIZE_ENABLED=0 →
        # legacy (register only, no actuator).
        if (bool(getattr(self.config, "rebase_downsize_enabled", True))
                and old_risk > 0
                and new_risk > old_risk * (1.0 + float(getattr(
                    self.config, "rebase_tolerance_frac", 0.20) or 0.20))):
            _denom = abs(new_entry - stop)
            _target = old_risk / _denom if _denom > 0 else 0.0
            _excess = qty - _target
            if _target > 0 and _excess > 0:
                try:
                    self.client.reduce_position(bracket["asset"], _excess)
                    append_event(self.journal, {
                        "type": "rebase_risk_downsized",
                        "semantic_id": sid, "asset": bracket.get("asset"),
                        "old_risk": round(old_risk, 4),
                        "new_risk": round(new_risk, 4),
                        "reduced_qty": round(_excess, 8),
                        "target_qty": round(_target, 8),
                    })
                except Exception as exc:
                    append_event(self.journal, {
                        "type": "rebase_downsize_error",
                        "semantic_id": sid, "error": str(exc)})
        return True

    def protect_realized_bank(self, bracket: dict, position: dict,
                              defer_to_arbiter: bool = False) -> bool:
        """After bank criteria met, lock remainder stop at entry.

        Criteria: realized_booked ≥ min OR residual/MFE latch (GOLD 4.62R
        class — floor armed + stop through entry + residual peak ≥ min).
        Already-tighter trail/MFE → latch-only stamp (no loosen). Kill OFF
        → False. Compose with trail/MFE (tighten-only)."""
        if not bool(getattr(self.config, "bank_protect_enabled", True)):
            return False
        if self.config.profile != "evaluation":
            return False
        if not isinstance(position, dict):
            return False
        if bracket.get("bank_protected"):
            return False
        min_bank = float(getattr(
            self.config, "bank_protect_min_usd", 20.0) or 20.0)
        req_profit = bool(getattr(
            self.config, "bank_require_profit_lock_enabled", True))
        if not ep.bank_protect_criteria_met(
                bracket, min_bank_usd=min_bank,
                require_profit_lock=req_profit):
            return False
        if not self._early_tighten_ok(bracket, "bank"):
            return False
        sid = bracket.get("semantic_id", "")
        target = ep.bank_protect_verdict(
            self.config.profile, bracket, enabled=True,
            min_bank_usd=min_bank, require_profit_lock=req_profit)
        if target is None:
            # Already tighter than entry (trail/MFE past BE) — stamp only.
            if not ep.stop_locks_entry(
                    bracket.get("side"), bracket.get("current_stop"),
                    bracket.get("entry_ref")):
                return False
            bracket["bank_protected"] = True
            bracket["be_armed"] = True
            append_event(self.journal, {
                "type": "bank_protected",
                "semantic_id": sid, "asset": bracket.get("asset"),
                "entry": bracket.get("entry_ref"),
                "target": bracket.get("entry_ref"),
                "previous_stop": bracket.get("current_stop"),
                "realized_booked": bracket.get("realized_booked"),
                "risk_released": bracket.get("risk_released"),
                "mfe_peak_r": bracket.get("mfe_peak_r"),
                "mfe_floor_armed": bool(bracket.get("mfe_floor_armed")),
                "min_bank_usd": min_bank,
                "latch_only": True,
            })
            return True
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        # Arbiter discipline (audit 2026-11-17): sync_bracket_size calls us
        # BEFORE the reconcile loop opens the arbiter window — a direct
        # resize here would be a SECOND venue call outside the one-resize-
        # per-tick rule. Callers inside that pre-window path pass
        # defer_to_arbiter=True: we skip the resize and the in-window
        # protect_realized_bank call later in the same reconcile iteration
        # votes the same floor (criteria are state-based and re-derive).
        # Standalone callers (tests, tools) keep the legacy direct path.
        if defer_to_arbiter and self._arbiter_on():
            return False
        ok = self._stop_resize(
            bracket, venue_qty, str(position.get("positionId") or ""),
            str(target), stage="bank")
        if ok is None or ok == "held":
            return False
        append_event(self.journal, {
            "type": "bank_protected" if ok else "bank_protect_failed",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "entry": bracket.get("entry_ref"),
            "target": str(target),
            "previous_stop": bracket.get("current_stop"),
            "realized_booked": bracket.get("realized_booked"),
            "risk_released": bracket.get("risk_released"),
            "mfe_peak_r": bracket.get("mfe_peak_r"),
            "mfe_floor_armed": bool(bracket.get("mfe_floor_armed")),
            "min_bank_usd": min_bank,
            "latch_only": False,
        })
        if not ok:
            return False
        bracket["current_stop"] = str(target)
        bracket["bank_protected"] = True
        bracket["be_armed"] = True  # entry lock = proven
        return True

    def arm_breakeven(self, bracket: dict, position: dict) -> bool:
        """+0.5R unrealized -> stop re-anchored to entry (the XRP +$2 ->
        -$5 give-back wound repair). The resize pass re-places the stop at
        venue size AND the new trigger atomically; stamps land only after
        the venue work succeeds (retry next tick on failure)."""
        if self.config.profile != "evaluation":
            return False
        if not isinstance(position, dict):
            return False
        sid = bracket.get("semantic_id", "")
        if not ep.should_arm_breakeven(
                self.config.profile, bracket,
                position.get("unrealizedPnl"), self.config.eval_be_arm_r):
            return False
        if not self._early_tighten_ok(bracket, "breakeven"):
            return False
        entry = bracket["entry_ref"]
        fee_be = ep.fee_positive_be(
            bracket.get("side"), entry,
            fee_rate=float(getattr(self.config, "taker_fee_rate", 0.00045)
                           or 0.00045),
            mult=float(getattr(self.config, "fee_be_mult", 2.2) or 2.2))
        trigger = str(fee_be if fee_be is not None else entry)
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        ok = self._stop_resize(
            bracket, venue_qty, str(position.get("positionId") or ""),
            trigger, stage="breakeven")
        if ok is None or ok == "held":
            return False
        append_event(self.journal, {
            "type": "breakeven_armed" if ok else "breakeven_arm_failed",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "entry": str(entry), "trigger": trigger, "fee_be": fee_be})
        if not ok:
            return False
        bracket["be_armed"] = True
        bracket["current_stop"] = trigger
        return True

    def arm_breakeven_from_mark(self, bracket: dict, position: dict,
                                mark: float | None) -> bool:
        """H1 mark-plane BE (GOLD class): mfe_peak_r ≥arm_r → lock at entry.

        Shared floor = eval_be_arm_r (~0.5). Kill OFF
        (be_trail_invariant_enabled=False) → always False (legacy).
        Exact-entry resize then stamps be_armed; fee-concession never proves.
        Call after rebase_entry_from_venue so fill geometry owns R."""
        if not bool(getattr(self.config, "be_trail_invariant_enabled", True)):
            return False
        if self.config.profile != "evaluation" or mark is None:
            return False
        if not isinstance(position, dict):
            return False
        stage = "breakeven_mark"
        if not ep.should_arm_breakeven_from_mark(
                self.config.profile, bracket, mark,
                self.config.eval_be_arm_r):
            # G1 Hot Gates (2026-12-02): the 0.25–0.50R dead zone locks
            # fee-positive BE instead of round-tripping to the full stop.
            if not bool(getattr(self.config, "deadzone_be_lock_enabled", True)):
                return False
            dz_r = float(getattr(self.config, "deadzone_be_lock_r", 0.25)
                         or 0.25)
            if dz_r >= float(self.config.eval_be_arm_r):
                return False
            if not ep.should_arm_breakeven_from_mark(
                    self.config.profile, bracket, mark, dz_r):
                return False
            stage = "deadzone_be"
        if not self._early_tighten_ok(bracket, stage):
            return False
        sid = bracket.get("semantic_id", "")
        entry = bracket["entry_ref"]
        # Fee-positive BE (2026-12-01): exact entry guarantees -2×fee on
        # hit. Lock on the profit side of entry by ~2.2× taker.
        fee_be = ep.fee_positive_be(
            bracket.get("side"), entry,
            fee_rate=float(getattr(self.config, "taker_fee_rate", 0.00045)
                           or 0.00045),
            mult=float(getattr(self.config, "fee_be_mult", 2.2) or 2.2))
        trigger = str(fee_be if fee_be is not None else entry)
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        ok = self._stop_resize(
            bracket, venue_qty, str(position.get("positionId") or ""),
            trigger, stage=stage)
        if ok is None or ok == "held":
            return False
        append_event(self.journal, {
            "type": "breakeven_armed_mark" if ok else "breakeven_arm_mark_failed",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "entry": str(entry), "trigger": trigger, "mark": mark,
            "fee_be": fee_be, "stage": stage})
        if not ok:
            return False
        bracket["be_armed"] = True
        bracket["current_stop"] = trigger
        return True

    def arm_family_flip_trail(self, bracket: dict, position: dict,
                              trigger: float) -> bool:
        """§0.C T1 / Battle B: lock stop at lock_frac×peak R trigger.

        Family-flip verdict already gated age≥300 + mfe≥0.20 + ≥2 opp
        shorts — skips early_tighten BE floor (0.5R) that would darken
        the 0.20–0.32R hill. Tighten-only vs current_stop.
        """
        if self.config.profile != "evaluation":
            return False
        if not isinstance(position, dict):
            return False
        try:
            trig_f = float(trigger)
        except (TypeError, ValueError):
            return False
        if trig_f <= 0 or trig_f != trig_f:
            return False
        sid = bracket.get("semantic_id", "")
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        try:
            cur = float(bracket.get("current_stop") or 0)
        except (TypeError, ValueError):
            cur = 0.0
        side = str(bracket.get("side") or "").lower()
        if cur > 0:
            # Equal trigger is NOT a tighten (2026-12-02): re-placing at the
            # same price storms the venue (409 stale_snapshot → cancel_first).
            if side in ("buy", "long") and trig_f <= cur:
                return False
            if side in ("sell", "short") and trig_f >= cur:
                return False
        ok = self._stop_resize(
            bracket, venue_qty, str(position.get("positionId") or ""),
            str(trig_f), stage="family_flip_trail")
        if ok is None or ok == "held":
            return False
        append_event(self.journal, {
            "type": ("family_flip_trail_armed" if ok
                     else "family_flip_trail_arm_failed"),
            "semantic_id": sid, "asset": bracket.get("asset"),
            "side": bracket.get("side"),
            "trigger": str(trig_f),
            "previous_stop": bracket.get("current_stop"),
        })
        if not ok:
            return False
        bracket["current_stop"] = str(trig_f)
        bracket["family_flip_trail_armed"] = True
        return True

    def weak_mid_scratch(self, bracket: dict, position: dict,
                         mark: float | None) -> bool:
        """Dead-zone scratch (2026-11-20, Governor LIVE order): aged,
        never-proved (mfe < cap), never-threatened (mae > −bound),
        at-entry (|uPnL| ≤ band) stalls vote a scratch floor at
        entry∓eps — the next pivot retest exits at ~breakeven and frees
        the slot (CBRS archetype: 4.5h, mfe 0.447R, $20 risk resting).

        Tighten-only via the arbiter; skipped once BE/partials own the
        row. Stage name stays out of early_tighten_gate's stage sets by
        design (aged stall ≫ the gate's 300s young-trade window).
        Kill PROP_WEAK_MID=0 → always False (legacy)."""
        if not bool(getattr(self.config, "weak_mid_enabled", True)):
            return False
        if self.config.profile != "evaluation" or mark is None:
            return False
        if not isinstance(position, dict):
            return False
        if bracket.get("be_armed") or bracket.get("bank_protected"):
            return False
        try:
            if float(bracket.get("realized_booked") or 0.0) > 0:
                return False
        except (TypeError, ValueError):
            return False
        cfg = self.config
        verdict = wm.weak_mid_scratch_verdict(
            side=bracket.get("side"), entry_ref=bracket.get("entry_ref"),
            birth_stop=bracket.get("stop_price"), mark=mark,
            age_s=time.time() - float(bracket.get("opened_ts") or 0.0),
            mfe_peak_r=bracket.get("mfe_peak_r"),
            mae_trough_r=bracket.get("mae_trough_r"),
            rebound_count=bracket.get("rebound_count"),
            age_min=float(getattr(cfg, "weak_mid_age_s", 3600.0) or 3600.0),
            band_r=float(getattr(cfg, "weak_mid_band_r", 0.3) or 0.3),
            mae_bound_r=float(getattr(cfg, "weak_mid_mae_bound_r", 1.0)
                              or 1.0),
            mfe_cap_r=float(getattr(cfg, "weak_mid_mfe_cap_r", 0.5) or 0.5),
            rebound_min=int(getattr(cfg, "weak_mid_rebound_min", 1) or 1),
            scratch_eps=float(getattr(cfg, "weak_mid_scratch_eps", 0.0005)
                              or 0.0005))
        if verdict is None:
            return False
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        sid = bracket.get("semantic_id", "")
        ok = self._stop_resize(
            bracket, venue_qty, str(position.get("positionId") or ""),
            str(verdict["target"]), stage=wm.STAGE)
        if ok is None or ok == "held":
            return False
        append_event(self.journal, {
            "type": "weak_mid_scratch" if ok else "weak_mid_scratch_failed",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "side": bracket.get("side"),
            "entry": str(bracket.get("entry_ref")), "mark": mark,
            **{k: v for k, v in verdict.items() if k != "stage"}})
        if not ok:
            return False
        bracket["current_stop"] = str(verdict["target"])
        return True

    def heal_be_armed_stamp(self, bracket: dict) -> bool:
        """Stamp be_armed when current_stop already locks entry (H1 heal)."""
        if not bool(getattr(self.config, "be_trail_invariant_enabled", True)):
            return False
        if not ep.be_armed_needs_heal(bracket):
            return False
        bracket["be_armed"] = True
        append_event(self.journal, {
            "type": "be_armed_healed",
            "semantic_id": bracket.get("semantic_id"),
            "asset": bracket.get("asset"),
            "current_stop": bracket.get("current_stop"),
            "entry_ref": bracket.get("entry_ref")})
        return True

    def reload_bracket(self, bracket: dict, coherence,
                       fresh_entry: float, fresh_stop=None) -> BracketResult:
        """Fresh same-direction signal on a HELD, PROVEN bracket: buy more
        out of HARVESTED risk only (risk_released), stop tighten-only
        against BOTH the held stop and the fresh signal's stop.
        Total symbol commitment never exceeds the original budget line —
        averaging into unproven risk is martingale and never reaches this
        function (reload_verdict refuses)."""
        sid = semantic_id("acct1", bracket["asset"], int(time.time() * 1000))
        if self.config.profile != "evaluation":
            return BracketResult(ok=False, semantic_id=sid,
                                 reason="reload is eval-profile only")
        # Mixed-book add freeze on reload (2026-11-30): HOLD/TIGHTEN
        # doctrine forbids re-spending into a κ-high β-cancel family.
        # Same chokepoint as place_bracket. Kill PROP_MIXED_BOOK_ARBITER=0
        # or PROP_MIXED_BOOK_ADMISSION_FREEZE=0.
        if (bool(getattr(self.config, "mixed_book_arbiter_enabled", True))
                and bool(getattr(
                    self.config, "mixed_book_admission_freeze_enabled",
                    True))):
            from .brains import mixed_book_arbiter as mba
            _freeze = mba.admission_freeze_verdict(
                True,
                str(bracket.get("asset") or ""),
                str(bracket.get("side") or ""),
                self.open_brackets(),
                kappa_min=float(getattr(
                    self.config, "mixed_book_kappa_min", 0.50) or 0.50))
            if _freeze:
                append_event(self.journal, {
                    "type": "mixed_book_add_freeze",
                    "semantic_id": bracket.get("semantic_id"),
                    "asset": bracket.get("asset"),
                    "side": bracket.get("side"),
                    "reason": _freeze,
                    "site": "reload"})
                return BracketResult(ok=False, semantic_id=sid,
                                     reason=_freeze)
        # Right-tail unlock (2026-12-01): mfe_floor_armed at 0.50R must
        # NOT permanently kill reload — that was the live_peak_lock
        # deadlock. Hard refuse only on bank_protected / ≥$min bank;
        # floor-armed winners reload when BE-locked + cushion holds.
        _mark = None
        if callable(getattr(self, "mark_fn", None)):
            try:
                _mark = self.mark_fn(bracket.get("asset"))
            except Exception:
                _mark = None
        if _mark is None:
            try:
                _mark = float(fresh_entry)
            except (TypeError, ValueError):
                _mark = None
        _atr = None
        for _ak in ("atr", "atr_abs"):
            try:
                _raw_a = bracket.get(_ak)
                if _raw_a is not None and _raw_a != "":
                    _atr = float(_raw_a)
                    break
            except (TypeError, ValueError):
                _atr = None
        if ep.mfe_floor_standdown_reload(
                bracket,
                bool(getattr(self.config, "mfe_sharpen_enabled", True)
                     or getattr(self.config, "bank_protect_enabled", True)),
                min_bank_usd=float(getattr(
                    self.config, "bank_protect_min_usd", 20.0) or 20.0),
                mark=_mark,
                atr=_atr,
                cushion_r=float(getattr(
                    self.config, "reload_floor_cushion_r", 0.35) or 0.35),
                min_mfe_r=float(getattr(
                    self.config, "reload_min_mfe_r", 0.5) or 0.5)):
            append_event(self.journal, {
                "type": "mfe_standdown_reload",
                "semantic_id": bracket.get("semantic_id"),
                "asset": bracket.get("asset"),
                "mfe_peak_r": bracket.get("mfe_peak_r"),
                "risk_usd": bracket.get("risk_usd"),
                "realized_booked": bracket.get("realized_booked"),
                "bank_protected": bool(bracket.get("bank_protected")),
                "mfe_floor_armed": bool(bracket.get("mfe_floor_armed")),
                "mark": _mark,
            })
            return BracketResult(ok=False, semantic_id=sid,
                                 reason="mfe floor standdown")
        sf1_detail: dict = {}
        verdict = ep.reload_verdict(
            self.config.profile, bracket, coherence, fresh_entry,
            self.config.eval_coh_big, self.config.eval_coh_max,
            self.config.eval_max_reloads,
            min_mfe_r=float(getattr(
                self.config, "reload_min_mfe_r", 0.5) or 0.0),
            detail_out=sf1_detail)
        if not verdict:
            if sf1_detail.get("reason") == "unproven":
                append_event(self.journal, {
                    "type": "reload_refused_unproven",
                    "semantic_id": bracket.get("semantic_id"),
                    "asset": bracket.get("asset"),
                    "side": bracket.get("side"),
                    "mfe_peak_r": sf1_detail.get("mfe_peak_r"),
                    "min_mfe_r": sf1_detail.get("min_mfe_r"),
                    "true_be": sf1_detail.get("true_be"),
                    "risk_usd": bracket.get("risk_usd"),
                    "true_risk_usd": bracket.get("true_risk_usd")})
            return BracketResult(ok=False, semantic_id=sid,
                                 reason="reload verdict refused")
        risk = ep.reload_size(bracket, float(verdict["frac"]))
        if risk <= 0:
            return BracketResult(ok=False, semantic_id=sid,
                                 reason="no harvested risk to reload")
        asset = bracket["asset"]
        side = bracket["side"]
        entry = Decimal(str(fresh_entry))
        stop = ep.tightened_stop(side, bracket.get("current_stop"),
                                 fresh_stop if fresh_stop is not None
                                 else bracket.get("stop_price"))
        if stop is None:
            stop = float(Decimal(str(bracket.get("current_stop")
                                             or bracket["stop_price"])))
        stop_d = Decimal(str(stop))
        stop_dist = abs(entry - stop_d)
        if stop_dist <= 0:
            return BracketResult(ok=False, semantic_id=sid,
                                 reason="reload zero stop distance")
        try:
            min_qty, _ = spec_for(asset)
        except KeyError as exc:
            return BracketResult(ok=False, semantic_id=sid, reason=str(exc))
        quantity = Decimal(str(risk)) / stop_dist
        if quantity < min_qty:
            return BracketResult(ok=False, semantic_id=sid,
                                 reason="reload below venue min qty")
        # A2 (2026-11-21): reload margin preflight — the same eval cap that
        # binds place_bracket. Tight stops mint huge qty; at scale the add
        # either venue-rejects or eats the margin fresh entries need.
        # Fail-closed: unknown equity/leverage (margin_ok → False) refuses.
        if bool(getattr(self.config, "reload_margin_preflight_enabled", True)):
            equity = (float(self.drawdown.state.equity)
                      if self.drawdown.state else 0.0)
            held_qty = Decimal(str(bracket.get("quantity") or "0"))
            projected_notional = float((held_qty + quantity) * entry)
            cap_frac = float(getattr(self.config, "eval_margin_cap_frac", 0.30)
                             or 0.30)
            ok_margin = ep.margin_ok(self.config.profile, projected_notional,
                                     asset, equity, cap_frac=cap_frac)
            if ok_margin is False:
                append_event(self.journal, {
                    "type": "reload_margin_refused", "semantic_id": sid,
                    "asset": asset,
                    "projected_notional": round(projected_notional, 4),
                    "cap_frac": cap_frac, "equity": equity})
                return BracketResult(ok=False, semantic_id=sid,
                                     reason="reload margin preflight refused")
        ts_ms = int(time.time() * 1000)
        order = {
            "accountId": self.client.account_id,
            "intentId": intent_ulid(self.client.account_id,
                                    f"{asset}-reload", ts_ms),
            "exchange": "hyperliquid",
            "positionSide": "long" if side == "buy" else "short",
            "productType": "perp",
            "asset": asset, "base": asset, "quote": self.config.quote,
            "type": "market",
            "side": side,
            "timeInForce": "IOC",
            "quantity": fmt(quantity),
            "reduceOnly": False,
            "closePosition": False,
        }
        # A3 (2026-11-21): clip guard — an oversized single MARKET IOC add
        # self-impacts up the ladder. Cap > 0 splits into sequential IOC
        # children ≤ cap, aborting the rest when mark drifts against the
        # side > abort_bps from the first child. Cap 0 = legacy single clip.
        clip_cap = float(getattr(self.config, "reload_clip_max_usd", 0.0) or 0.0)
        abort_bps = float(getattr(self.config, "reload_abort_bps", 25.0) or 25.0)
        children: list[Decimal] = [quantity]
        multi = False
        if clip_cap > 0.0 and float(quantity * entry) > clip_cap:
            try:
                _, decimals = spec_for(asset)
                child_cap_qty = Decimal(str(clip_cap)) / entry
                children = []
                remaining = quantity
                while remaining > 0:
                    q = round_qty(min(remaining, child_cap_qty), decimals)
                    if q <= 0:
                        if children:
                            children[-1] = round_qty(children[-1] + remaining,
                                                     decimals)
                        else:
                            children = [quantity]
                        break
                    children.append(q)
                    remaining -= q
                multi = len(children) > 1
            except Exception:
                children = [quantity]
                multi = False
        placed_all: list[dict] = []
        committed_risk = 0.0
        aborted = False
        for idx, q in enumerate(children):
            risk_i = risk * float(q / quantity) if multi else risk
            self.budget.commit(risk_i)
            child = dict(order)
            child["quantity"] = fmt(q)
            if multi:
                child["intentId"] = intent_ulid(
                    self.client.account_id, f"{asset}-reload", ts_ms + idx)
            try:
                placed = self.client.place_orders({"orders": [child]})
            except Exception as exc:
                self.budget.release(risk_i, 0.0)
                append_event(self.journal, {
                    "type": "reload_failed", "semantic_id": sid,
                    "asset": asset, "error": str(exc),
                    **({"clip": idx} if multi else {})})
                if idx == 0:
                    return BracketResult(ok=False, semantic_id=sid,
                                         reason=f"reload place failed: {exc}")
                aborted = True
                break
            placed_all.extend(placed)
            committed_risk += risk_i
            if multi and idx < len(children) - 1:
                mark = self._reload_mark(asset)
                if mark is not None:
                    base = float(entry)
                    drift = ((mark - base) / base if side == "buy"
                             else (base - mark) / base)
                    if drift > abort_bps / 1e4:
                        aborted = True
                        break
        if multi:
            append_event(self.journal, {
                "type": "reload_clip_split", "semantic_id": bracket.get(
                    "semantic_id"),
                "asset": asset, "children": len(children),
                "filled_clips": len(placed_all), "aborted": aborted})
        risk = committed_risk
        bracket["reloads"] = int(bracket.get("reloads", 0)) + 1
        bracket["risk_usd"] = float(bracket["risk_usd"]) + risk
        bracket["risk_released"] = max(
            0.0, float(bracket.get("risk_released", 0.0)) - risk)
        bracket["current_stop"] = str(stop_d)
        if isinstance(bracket.get("fill_prices"), list):
            bracket["fill_prices"].append(str(entry))
        # R2 (Governor relay 2026-11-21): stamped risk_usd is quantity-blind
        # after reloads; true stop risk = venue qty × |entry − current_stop|.
        # (TRX specimen: $7.33 stamped vs ~$90 true at the unmoved birth
        # stop.) Stamped BEFORE the reload_placed event so the journal
        # carries the fresh number.
        try:
            q_now = Decimal(str(bracket.get("quantity") or "0"))
            e_now = Decimal(str(bracket.get("entry_ref") or "0"))
            s_now = Decimal(str(bracket.get("current_stop") or "0"))
            bracket["true_risk_usd"] = round(float(q_now * abs(e_now - s_now)), 6)
        except Exception:
            pass
        append_event(self.journal, {
            "type": "reload_placed", "semantic_id": bracket.get(
                "semantic_id"),
            "reload_seq": int(bracket.get("reloads", 0)),
            "asset": asset, "side": side, "quantity": str(quantity),
            "risk_usd": risk, "stop": str(stop_d),
            "true_risk_usd": bracket.get("true_risk_usd"),
            "better_price": bool(verdict["better"]),
            "orders": len(placed_all)})
        # A1: synchronous post-fill resize — the venue stop still covers the
        # OLD qty until the next reconcile growth branch; close the window
        # here. Failure defers to that branch (existing backstop).
        self._reload_sync_resize(bracket, asset)
        # A0: reload bookkeeping must survive the loop — open_brackets()
        # re-reads the registry file every call, so mutate-without-save lost
        # reloads/risk lines across loops (TRX 2026-11-21: 7 reloads landed
        # past eval_max_reloads=1 because the counter never persisted).
        self._persist_bracket(bracket)
        return BracketResult(ok=True, semantic_id=sid, orders=placed_all)

    def _reload_mark(self, asset: str) -> float | None:
        fn = getattr(self, "mark_fn", None)
        if not callable(fn):
            return None
        try:
            m = fn(asset)
            return float(m) if m else None
        except Exception:
            return None

    def _reload_sync_resize(self, bracket: dict, asset: str) -> None:
        """A1: one position read + resize_protection at venue qty right
        after a reload fill. Read failure → defer event; the reconcile
        growth branch (sync_bracket_size) is the untouched backstop."""
        if not bool(getattr(self.config, "reload_sync_resize_enabled", True)):
            return
        sid = bracket.get("semantic_id", "")
        try:
            pos = self.client.get_positions(status="open", base=asset)
            if not pos:
                raise RuntimeError("no open position after reload fill")
            venue_qty = Decimal(str(pos[0].get("quantity") or "0"))
            pid = str(pos[0].get("positionId") or pos[0].get("id") or "")
        except Exception as exc:
            append_event(self.journal, {
                "type": "reload_sync_resize_deferred", "semantic_id": sid,
                "asset": asset, "error": str(exc)})
            return
        ok = self.resize_protection(bracket, venue_qty, pid)
        if ok is None:
            append_event(self.journal, {
                "type": "reload_sync_resize_deferred", "semantic_id": sid,
                "asset": asset, "reason": "act_backoff"})
            return
        if ok:
            bracket["quantity"] = str(venue_qty)
            append_event(self.journal, {
                "type": "reload_sync_resized", "semantic_id": sid,
                "asset": asset, "venue_qty": str(venue_qty)})
        else:
            append_event(self.journal, {
                "type": "reload_sync_resize_failed", "semantic_id": sid,
                "asset": asset})

    def _persist_bracket(self, bracket: dict) -> None:
        """Save one mutated bracket row back to the registry file.
        Reload/rebuild paths mutate the row mid-loop; without this the next
        open_brackets() re-read discards the mutation. The harness
        scheduler is single-threaded — read-modify-write here is
        race-free."""
        try:
            reg = self._registry()
            rows = reg.get("brackets", [])
            sid = bracket.get("semantic_id")
            for idx, row in enumerate(rows):
                if row.get("semantic_id") == sid:
                    rows[idx] = bracket
                    self._save_registry(reg)
                    return
        except Exception as exc:
            append_event(self.journal, {
                "type": "registry_persist_failed",
                "semantic_id": bracket.get("semantic_id"),
                "error": str(exc)})

    # ---- Part B: BE-rebuild conveyor -------------------------------------
    # The cybernetic loop: scratch (classify) → cooloff (backoff) → arm
    # (evidence-gated) → watch (stale/ttl/reprice/flip) → adopt (fill pays
    # admission) → scratch again. Every transition journals its reason so
    # the war council can grade conveyor EV per lineage. Feedback laws:
    # steamroller backoff doubles cooloff on consecutive sub-floor
    # re-scratches; PROVEN class halves risk; day-cap retires the level;
    # stale-cancel returns to sensing; a fresh better price takes the slot;
    # an opposite-side signal is a thesis flip — the lineage closes.

    def _lineages(self) -> dict[str, Any]:
        return read_json(self.lineage_path, {"lineages": []})

    def _save_lineages(self, data: dict[str, Any]) -> None:
        atomic_write_json(self.lineage_path, data)

    def _journal_wait(self, ln: dict, reason: str, now: float,
                      **extra) -> None:
        """Journal an arm-gate deferral only when the reason CHANGES —
        the 15s tick must not spam one line per poll while a lineage
        waits out a budget/coherence drought."""
        if ln.get("wait_reason") == reason:
            return
        ln["wait_reason"] = reason
        append_event(self.journal, {
            "type": "rebuild_arm_waiting", "lineage_id": ln.get("lineage_id"),
            "asset": ln.get("asset"), "side": ln.get("side"),
            "reason": reason, "ts": now, **extra})

    def note_bracket_scratch(self, bracket: dict, exit_px: Any,
                             now: float) -> None:
        """B1/C2: classify a closed_external bracket for the conveyor.

        Class IN (|exit − entry| ≤ band AND grown) births or re-feeds the
        lineage; class OUT is silent (a full-loss stop exits at the stop,
        far outside the band — the conveyor has no interest)."""
        if not bool(getattr(self.config, "rebuild_enabled", True)):
            return
        verdict = rbd.scratch_verdict(
            bracket, exit_px,
            float(getattr(self.config, "rebuild_be_band_pct", 0.002)))
        if verdict is None:
            return
        klass = rbd.scratch_class(bracket)
        level = rbd.rebuild_level(bracket, exit_px)
        sid = bracket.get("semantic_id")
        if level is None:
            append_event(self.journal, {
                "type": "rebuild_scratch_classified", "semantic_id": sid,
                "asset": bracket.get("asset"), "side": bracket.get("side"),
                "classed_in": True, "armed": False, "klass": klass,
                "reason": "no_fill_ledger", **verdict})
            return
        data = self._lineages()
        lid = (bracket.get("lineage_id")
               or rbd.lineage_id(bracket.get("asset"), bracket.get("side"),
                                bracket.get("opened_ts")))
        lineage = next((l for l in data.get("lineages", [])
                        if l.get("lineage_id") == lid), None)
        base = float(getattr(self.config, "rebuild_cooloff_s", 300.0))
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if lineage is None:
            lineage = rbd.new_lineage(bracket, level, exit_px, klass,
                                     now + base, now)
            lineage["lineage_id"] = lid
            data.setdefault("lineages", []).append(lineage)
        else:
            # Re-scratch of a rebuild-born bracket: steamroller backoff
            # counter — untested (sub-0.5R seed MFE) doubles the cooloff,
            # proven resets it (the level paid; give it the base retry).
            if lineage.get("status") == "armed":
                # Newest defended level takes the slot — never leave the
                # superseded resting order live on the venue.
                self._cancel_lineage_order(lineage, "rescratch_supersede")
            lineage.setdefault("scratches", []).append({
                "ts": now, "day": day, "exit_px": rbd._f(exit_px),
                "class": klass,
                "seed_mfe_r": rbd._f(bracket.get("seed_mfe_r"))})
            if klass == "untested":
                lineage["consecutive_sub_floor"] = int(
                    lineage.get("consecutive_sub_floor", 0) or 0) + 1
            else:
                lineage["consecutive_sub_floor"] = 0
            lineage["level"] = level
            lineage["scratch_class"] = klass
            lineage["true_risk_usd"] = rbd._f(bracket.get("true_risk_usd"))
            lineage["scratch_notional"] = (
                (rbd._f(bracket.get("quantity")) or 0.0)
                * (rbd._f(exit_px) or 0.0))
            cooloff = rbd.cooloff_s(
                base, int(lineage.get("consecutive_sub_floor", 0) or 0))
            lineage["cooloff_until"] = now + cooloff
            lineage["status"] = "cooloff"
            lineage.pop("wait_reason", None)
        retired = rbd.lineage_retired(
            lineage, now,
            int(getattr(self.config, "rebuild_max_scratches_per_day", 3)))
        maxed = rbd.max_rebuilds_reached(
            lineage, int(getattr(self.config, "rebuild_max_per_lineage", 2)))
        if retired or maxed:
            lineage["status"] = "retired"
            append_event(self.journal, {
                "type": "lineage_retired", "lineage_id": lid,
                "asset": lineage.get("asset"), "side": lineage.get("side"),
                "reason": ("day_scratch_cap" if retired
                           else "max_rebuilds"),
                "scratches_today": len([
                    s for s in lineage.get("scratches", [])
                    if isinstance(s, dict) and s.get("day") == day]),
                "rebuilds_used": lineage.get("rebuilds_used", 0)})
        self._save_lineages(data)
        append_event(self.journal, {
            "type": "rebuild_scratch_classified", "semantic_id": sid,
            "lineage_id": lid, "asset": bracket.get("asset"),
            "side": bracket.get("side"), "classed_in": True,
            "armed": lineage.get("status") != "retired",
            "klass": klass, "level": level,
            "cooloff_until": lineage.get("cooloff_until"),
            "consecutive_sub_floor": lineage.get("consecutive_sub_floor"),
            "scratches": len(lineage.get("scratches", [])),
            "rebuilds_used": lineage.get("rebuilds_used", 0), **verdict})

    def _arm_lineage(self, ln: dict, now: float) -> bool:
        """Arm gate: fresh coherent signal + fee budget + day budget +
        margin, then ONE resting GTC maker limit at the lineage level.
        Arm is FREE (no budget commit) — the fill pays admission."""
        asset, side = ln.get("asset"), ln.get("side")
        # W2 sweep rows (2026-12-06): the reclaim trigger WAS the admission
        # signal — the fresh-tap coherence gate would veto the mechanical
        # re-entry the mechanic exists to place. Budget/geometry/fee/margin
        # gates below still bind.
        _sweep = str(ln.get("source") or "") == "sweep_reentry"
        if rbd.lineage_retired(
                ln, now,
                int(getattr(self.config, "rebuild_max_scratches_per_day", 3))
                ) or rbd.max_rebuilds_reached(
                ln, int(getattr(self.config, "rebuild_max_per_lineage", 2))):
            ln["status"] = "retired"
            append_event(self.journal, {
                "type": "lineage_retired", "lineage_id": ln.get("lineage_id"),
                "asset": asset, "side": side, "reason": "cap_at_arm"})
            return True
        sig = self._signal_cache.get((asset, side))
        coh = sig.get("coh") if sig else None
        if not _sweep:
            ttl = float(getattr(self.config, "rebuild_signal_ttl_s", 900.0))
            if not sig or (now - float(sig.get("ts", 0.0))) > ttl:
                self._journal_wait(ln, "no_fresh_signal", now)
                return False
            coh_big = ep.coh_big_for(
                asset, now, base=float(getattr(self.config, "eval_coh_big", 7.0)
                                       or 7.0),
                tradfi=getattr(self.config, "eval_coh_big_tradfi", None),
                tradfi_usopen=getattr(
                    self.config, "eval_coh_big_tradfi_usopen", None))
            if coh is None or float(coh) < float(coh_big):
                self._journal_wait(ln, "coherence_below_big", now,
                                   coh=coh, coh_big=coh_big)
                return False
        risk = float(ln.get("birth_risk_usd") or 0.0)
        if ln.get("scratch_class") == "proven":
            risk *= float(getattr(self.config, "rebuild_proven_risk_frac",
                                  0.5))
        if risk <= 0:
            ln["status"] = "cancelled"
            append_event(self.journal, {
                "type": "rebuild_cancelled", "lineage_id": ln.get("lineage_id"),
                "asset": asset, "side": side, "reason": "zero_risk"})
            return True
        try:
            remaining = float(self.budget.remaining)
        except Exception:
            remaining = None
        if remaining is None or float(remaining) < risk:
            self._journal_wait(ln, "budget", now,
                               remaining=remaining, risk=risk)
            return False
        try:
            level_d = Decimal(str(ln["level"]))
            stop_d = Decimal(str(ln["birth_stop"]))
            dist = abs(level_d - stop_d)
            if dist <= 0:
                raise ValueError("degenerate level/stop")
            min_qty, decimals = spec_for(asset)
            qty = round_qty(Decimal(str(risk)) / dist, decimals)
            if qty < min_qty:
                raise ValueError(f"qty {qty} below min {min_qty}")
        except Exception as exc:
            ln["status"] = "cancelled"
            append_event(self.journal, {
                "type": "rebuild_cancelled", "lineage_id": ln.get("lineage_id"),
                "asset": asset, "side": side,
                "reason": "degenerate_geometry", "error": str(exc)})
            return True
        rebuild_notional = float(qty * level_d)
        if not rbd.arm_fee_ok(
                float(ln.get("scratch_notional") or 0.0), rebuild_notional,
                ln.get("true_risk_usd"),
                float(self.config.taker_fee_rate),
                float(getattr(self.config, "rebuild_fee_budget_frac", 0.25))):
            ln["status"] = "cancelled"
            append_event(self.journal, {
                "type": "rebuild_cancelled", "lineage_id": ln.get("lineage_id"),
                "asset": asset, "side": side, "reason": "fee_budget",
                "scratch_notional": ln.get("scratch_notional"),
                "rebuild_notional": round(rebuild_notional, 6),
                "true_risk_usd": ln.get("true_risk_usd")})
            return True
        equity = float(self.drawdown.state.equity) if self.drawdown.state else 0.0
        if ep.margin_ok(self.config.profile, rebuild_notional, asset, equity,
                        float(getattr(self.config, "eval_margin_cap_frac", 0.30)
                              or 0.30)) is False:
            self._journal_wait(ln, "margin", now,
                               notional=round(rebuild_notional, 6),
                               equity=equity)
            return False
        ts_ms = int(now * 1000)
        order = {
            "accountId": self.client.account_id,
            "intentId": intent_ulid(self.client.account_id,
                                    f"{asset}-rebuild", ts_ms),
            "exchange": "hyperliquid",
            "positionSide": "long" if side == "buy" else "short",
            "productType": "perp",
            "asset": asset, "base": asset, "quote": self.config.quote,
            "type": "limit", "side": side, "timeInForce": "GTC",
            "quantity": fmt(qty), "price": fmt(level_d),
            "reduceOnly": False, "closePosition": False,
        }
        try:
            placed = self.client.place_orders({"orders": [order]})
        except _VENUE_API_ERROR as exc:
            # Venue reject: push the cooloff — never retry-spam a 4xx.
            # Sweep rows are ONE-SHOT: a reject is terminal (the reclaim
            # window decays; churning the level is the jellyfish class).
            if _sweep:
                ln["status"] = "cancelled"
            else:
                ln["cooloff_until"] = now + float(
                    getattr(self.config, "rebuild_cooloff_s", 300.0))
            append_event(self.journal, {
                "type": "rebuild_arm_failed", "lineage_id": ln.get("lineage_id"),
                "asset": asset, "side": side, "error": str(exc),
                "status_code": exc.status_code,
                "terminal": bool(_sweep)})
            return True
        except _VENUE_UNKNOWN as exc:
            found = None
            try:
                found = self.client.find_by_intent(order["intentId"])
            except Exception:
                pass
            if not found:
                if _sweep:
                    ln["status"] = "cancelled"
                else:
                    ln["cooloff_until"] = now + float(
                        getattr(self.config, "rebuild_cooloff_s", 300.0))
                append_event(self.journal, {
                    "type": "rebuild_arm_failed",
                    "lineage_id": ln.get("lineage_id"), "asset": asset,
                    "side": side, "error": f"UNKNOWN then absent: {exc}",
                    "terminal": bool(_sweep)})
                return True
            placed = [found]
        ln["status"] = "armed"
        ln["armed_ts"] = now
        ln["order_id"] = (placed[0] or {}).get("orderId")
        ln["intent_id"] = order["intentId"]
        ln["qty"] = str(qty)
        ln["risk_usd"] = risk
        ln.pop("wait_reason", None)
        append_event(self.journal, {
            "type": "rebuild_armed", "lineage_id": ln.get("lineage_id"),
            "asset": asset, "side": side, "level": str(level_d),
            "birth_stop": str(stop_d), "quantity": str(qty),
            "risk_usd": risk, "klass": ln.get("scratch_class"),
            "coherence": coh, "rebuilds_used": ln.get("rebuilds_used", 0),
            "order_id": ln.get("order_id")})
        return True

    def _cancel_lineage_order(self, ln: dict, reason: str) -> bool:
        oid = ln.get("order_id")
        if oid:
            try:
                self.client.cancel_order(oid)
            except Exception as exc:
                # Venue says the order is not working (filled, externally
                # cancelled, or never placed). Retrying can never succeed —
                # the cancel's goal state already holds. Reconcile the
                # ledger instead of storming (2026-12-20 MFP 409-storm:
                # locked-band seats retried not_resting cancels ~2/sec
                # forever). A suspected fill forces the lineage terminal
                # so the reconcile adoption path owns the position.
                if self._cancel_absent_verdict(exc):
                    filled = False
                    try:
                        filled = bool(self.client.get_positions(
                            status="open", base=ln.get("asset")))
                    except Exception:
                        filled = False
                    # Absent is terminal either way (mirrors the
                    # order_gone path): filled → the adoption path owns
                    # the position; unfilled → the order died externally,
                    # never re-arm a ghost on a venue that dropped it.
                    ln["_absent_terminal"] = True
                    append_event(self.journal, {
                        "type": "rebuild_cancel_absent",
                        "lineage_id": ln.get("lineage_id"),
                        "asset": ln.get("asset"), "reason": reason,
                        "error": str(exc), "filled": filled})
                    return True
                append_event(self.journal, {
                    "type": "rebuild_cancel_failed",
                    "lineage_id": ln.get("lineage_id"),
                    "asset": ln.get("asset"), "reason": reason,
                    "error": str(exc)})
                return False
        return True

    def _cancel_absent_verdict(self, exc: Exception) -> bool:
        """Is this error the venue's 'order is not working' class (a
        deterministic state, not a transient failure)? Unknown errors
        keep the legacy retry — the order may still be resting."""
        if not bool(getattr(self.config,
                            "rebuild_cancel_absent_fix_enabled", True)):
            return False
        if int(getattr(exc, "status_code", 0) or 0) == 409:
            return True
        msg = str(exc).lower()
        return "not_resting" in msg or "not working" in msg

    def _tick_armed(self, ln: dict, now: float) -> bool:
        """Watch loop for a resting order: staleness → cancel + re-cooloff;
        TTL → cancel + re-cooloff; order gone with no position → cancel the
        lineage (a venue-side fill with a live position is the reconcile
        adoption path's job, which runs BEFORE this tick)."""
        asset = ln.get("asset")
        base = float(getattr(self.config, "rebuild_cooloff_s", 300.0))
        mark = self._reload_mark(asset)
        if mark is not None and rbd.level_crossed(
                str(ln.get("side") or ""), mark, ln.get("level")):
            # Knife guard: the level traded through unfilled — the defense
            # is disproven. Cancel; do NOT re-cooloff (no re-arm at a
            # broken level without a fresh scratch proving a new one).
            if self._cancel_lineage_order(ln, "level_crossed"):
                ln.pop("_absent_terminal", None)
                ln["status"] = "cancelled"
                append_event(self.journal, {
                    "type": "rebuild_cancelled",
                    "lineage_id": ln.get("lineage_id"), "asset": asset,
                    "side": ln.get("side"), "reason": "level_crossed",
                    "mark": mark, "level": ln.get("level")})
            return True
        if mark is not None and rbd.stale(
                mark, ln.get("level"),
                float(getattr(self.config, "rebuild_stale_pct", 0.015))):
            if self._cancel_lineage_order(ln, "stale"):
                # Sweep rows are ONE-SHOT: the reclaim level decays with
                # time; a stale cancel is terminal, never a re-cooloff
                # churn loop at a level the market has left behind.
                _sweep = str(ln.get("source") or "") == "sweep_reentry"
                _term = bool(ln.pop("_absent_terminal", False))
                ln["status"] = "cancelled" if (_sweep or _term
                                               ) else "cooloff"
                if not (_sweep or _term):
                    ln["cooloff_until"] = now + base
                append_event(self.journal, {
                    "type": "rebuild_cancelled",
                    "lineage_id": ln.get("lineage_id"), "asset": asset,
                    "side": ln.get("side"), "reason": "stale",
                    "mark": mark, "level": ln.get("level"),
                    "terminal": bool(_sweep or _term)})
            return True
        if now - float(ln.get("armed_ts") or now) > float(
                getattr(self.config, "rebuild_ttl_s", 14400.0)):
            if self._cancel_lineage_order(ln, "ttl"):
                _sweep = str(ln.get("source") or "") == "sweep_reentry"
                _term = bool(ln.pop("_absent_terminal", False))
                ln["status"] = "cancelled" if (_sweep or _term
                                               ) else "cooloff"
                if not (_sweep or _term):
                    ln["cooloff_until"] = now + base
                append_event(self.journal, {
                    "type": "rebuild_cancelled",
                    "lineage_id": ln.get("lineage_id"), "asset": asset,
                    "side": ln.get("side"), "reason": "ttl",
                    "terminal": bool(_sweep or _term)})
            return True
        try:
            orders = self.client.get_open_orders(base=asset)
        except Exception:
            return False  # read failure → hold the free leg
        oid = ln.get("order_id")
        if oid and any(o.get("orderId") == oid for o in orders):
            return False
        try:
            pos = self.client.get_positions(status="open", base=asset)
        except Exception:
            pos = None
        if pos:
            return False  # adoption path owns the fill this reconcile
        ln["status"] = "cancelled"
        append_event(self.journal, {
            "type": "rebuild_cancelled", "lineage_id": ln.get("lineage_id"),
            "asset": asset, "side": ln.get("side"), "reason": "order_gone"})
        return True

    def tick_rebuilds(self, now: float | None = None) -> None:
        """Conveyor tick (reconcile cadence). Runs even with the kill
        switch OFF so armed venue orders are cancelled honestly."""
        now = time.time() if now is None else now
        data = self._lineages()
        rows = data.get("lineages", [])
        if not rows:
            return
        enabled = bool(getattr(self.config, "rebuild_enabled", True))
        changed = False
        for ln in rows:
            status = ln.get("status")
            if not enabled:
                if status == "armed":
                    if self._cancel_lineage_order(ln, "kill_switch"):
                        ln.pop("_absent_terminal", None)
                        ln["status"] = "cancelled"
                        append_event(self.journal, {
                            "type": "rebuild_cancelled",
                            "lineage_id": ln.get("lineage_id"),
                            "asset": ln.get("asset"), "side": ln.get("side"),
                            "reason": "kill_switch"})
                    changed = True
                continue
            if status == "cooloff":
                if now < float(ln.get("cooloff_until") or 0.0):
                    continue
                if self._arm_lineage(ln, now):
                    changed = True
            elif status == "armed":
                if self._tick_armed(ln, now):
                    changed = True
        if changed:
            self._save_lineages(data)

    # ---- W2 sweep re-entry (2026-12-06) --------------------------------
    # Quick-invalidation reclaim mechanic. This executor only WATCHES the
    # registry for qualifying loss closes (brains/sweep_reentry.py owns the
    # verdicts), waits for the reclaim, and seeds source="sweep_reentry"
    # rows into the rebuild-lineage conveyor — the proven resting-limit
    # lifecycle owns the order. One shot per idea.

    def _sweep_watchers(self) -> dict[str, Any]:
        data = read_json(self.sweep_path)
        return data if isinstance(data, dict) else {}

    def _save_sweep_watchers(self, data: dict[str, Any]) -> None:
        atomic_write_json(self.sweep_path, data)

    def seed_sweep_lineage(self, watcher: dict, level: float,
                           risk_usd: float, now: float) -> Optional[str]:
        """Seed ONE sweep lineage into the conveyor. Skips when a live
        (cooloff/armed) lineage already covers (asset, side) — the existing
        conveyor row is the better-defended level. Returns the lineage_id
        or None."""
        asset, side = watcher.get("asset"), watcher.get("side")
        parent_sid = watcher.get("parent_sid")
        data = self._lineages()
        rows = data.setdefault("lineages", [])
        for ln in rows:
            if (ln.get("asset") == asset and ln.get("side") == side
                    and str(ln.get("status") or "") in ("cooloff", "armed")):
                append_event(self.journal, {
                    "type": "sweep_reentry_seed_skipped", "asset": asset,
                    "side": side, "parent_sid": parent_sid,
                    "reason": "live_lineage",
                    "lineage_id": ln.get("lineage_id")})
                return None
        lid = f"sweep:{asset}:{side}:{parent_sid}"
        rows.append({
            "lineage_id": lid,
            "source": "sweep_reentry",
            "parent_sid": parent_sid,
            "asset": asset, "side": side,
            "family": family_of(asset),
            "birth_ts": now,
            "birth_stop": watcher.get("birth_stop"),
            "birth_risk_usd": float(risk_usd),
            "true_risk_usd": float(risk_usd),
            "scratch_notional": 0.0,
            "level": float(level),
            # untested: never the proven halving — the 0.5× re-entry risk
            # IS the size; a second halving would double-count the haircut.
            "scratch_class": "untested",
            "scratches": [],
            "consecutive_sub_floor": 0,
            "rebuilds_used": 0,
            "status": "cooloff",
            "cooloff_until": now,  # arms on this same conveyor tick
            "created_ts": now,
        })
        self._save_lineages(data)
        return lid

    def sweep_reentry_tick(self, brackets: list,
                           now: float | None = None) -> None:
        """One pass per reconcile: prune expired watchers → arm new
        watchers off qualifying quick-invalidation loss closes → fire
        seeds on reclaim. The conveyor (tick_rebuilds, called after us)
        owns everything past the seed."""
        if not bool(getattr(self.config, "sweep_reentry_enabled", True)):
            return
        now = time.time() if now is None else now
        tau = float(getattr(self.config, "sweep_reentry_tau_inval_s", 1200.0))
        ttl = float(getattr(self.config, "sweep_reentry_ttl_s", 7200.0))
        kappa = float(getattr(self.config, "sweep_reentry_kappa", 0.30))
        risk_frac = float(getattr(self.config, "sweep_reentry_risk_frac", 0.50))
        scratch_on = bool(getattr(
            self.config, "sweep_reentry_abort_guard_enabled", True))
        scratch_hold = float(getattr(
            self.config, "sweep_reentry_scratch_hold_s", 120.0))
        scratch_frac = float(getattr(
            self.config, "sweep_reentry_scratch_r_frac", 0.20))
        max_close_age = float(getattr(
            self.config, "sweep_reentry_freshness_s", 7200.0))
        watchers = self._sweep_watchers()
        rows = watchers.setdefault("watchers", {})
        changed = False

        # 1. TTL prune: a reclaim that never came inside the window means
        # the sweep thesis aged out. Seeded/consumed rows linger as the
        # one-shot tombstone until 3× TTL (the lineage parent_sid is the
        # durable re-arm block across restarts).
        for psid, w in list(rows.items()):
            st = str(w.get("status") or "")
            age = now - float(w.get("armed_ts") or now)
            if st == "watching" and swe.watcher_expired(w, now, ttl_s=ttl):
                w["status"] = "expired"
                changed = True
                append_event(self.journal, {
                    "type": "sweep_reentry_expired", "parent_sid": psid,
                    "asset": w.get("asset"), "side": w.get("side")})
            elif st in ("seeded", "consumed", "expired") and age > 3.0 * ttl:
                del rows[psid]
                changed = True

        # Durable one-shot set: watcher keys ∪ lineage parent_sids.
        data = self._lineages()
        seeded_sids = {str(ln.get("parent_sid"))
                       for ln in data.get("lineages", []) if ln.get("parent_sid")}
        open_keys = set()
        for b in brackets or []:
            if str(b.get("status") or "") == "open":
                s = swe._norm_side(b.get("side"))
                if b.get("asset") and s:
                    open_keys.add((b.get("asset"), s))

        # 2. Arm scan: qualifying loss close, not yet watched/seeded.
        for b in brackets or []:
            sid = str(b.get("semantic_id") or "")
            if not sid or sid in rows or sid in seeded_sids:
                continue
            verdict = swe.arm_verdict(b, now=now, tau_inval_s=tau,
                                      scratch_guard_enabled=scratch_on,
                                      scratch_hold_s=scratch_hold,
                                      scratch_r_frac=scratch_frac,
                                      max_close_age_s=max_close_age)
            if verdict is None:
                continue
            rows[sid] = {**verdict, "parent_sid": sid, "armed_ts": now,
                         "status": "watching"}
            changed = True
            append_event(self.journal, {
                "type": "sweep_reentry_armed", "parent_sid": sid,
                "asset": verdict["asset"], "side": verdict["side"],
                "entry_ref": verdict["entry_ref"],
                "birth_stop": verdict["birth_stop"],
                "hold_s": verdict["hold_s"],
                "parent_pnl": verdict["parent_pnl"]})

        # 3. Trigger pass: reclaim of the birth entry → seed the conveyor.
        for psid, w in rows.items():
            if str(w.get("status") or "") != "watching":
                continue
            asset, side = w.get("asset"), w.get("side")
            if (asset, side) in open_keys:
                # The tap already re-owns the asset — the re-entry would
                # double the same idea. Consume, never seed.
                w["status"] = "consumed"
                changed = True
                append_event(self.journal, {
                    "type": "sweep_reentry_consumed", "parent_sid": psid,
                    "asset": asset, "side": side, "reason": "tap_reowns"})
                continue
            mark = self._reload_mark(asset)
            if not swe.reclaim_verdict(side, mark, w.get("entry_ref")):
                continue
            level = swe.reentry_level(side, w.get("entry_ref"),
                                      w.get("birth_stop"), kappa=kappa)
            risk = swe.reentry_risk(w.get("parent_risk_usd"),
                                    risk_frac=risk_frac)
            if level is None or risk is None:
                w["status"] = "consumed"
                changed = True
                continue
            lid = self.seed_sweep_lineage(w, level, risk, now)
            w["status"] = "seeded" if lid else "consumed"
            if lid:
                w["lineage_id"] = lid
            changed = True
            append_event(self.journal, {
                "type": "sweep_reentry_triggered", "parent_sid": psid,
                "asset": asset, "side": side, "mark": mark,
                "entry_ref": w.get("entry_ref"), "level": level,
                "risk_usd": risk, "lineage_id": lid})

        if changed:
            self._save_sweep_watchers(watchers)

    def adopt_rebuild_fills(self, positions_list: list[dict]) -> None:
        """B4: an armed lineage's resting limit filled venue-side. Adopt
        the position as a fresh bracket at the rebuild geometry — the FILL
        pays admission (budget commit happens here, never at arm) and
        never-naked outranks everything (protection legs ride the same
        pass; failure flattens)."""
        if not bool(getattr(self.config, "rebuild_enabled", True)):
            return
        data = self._lineages()
        armed = [l for l in data.get("lineages", [])
                 if l.get("status") == "armed"]
        if not armed:
            return
        open_assets = {b["asset"] for b in self.open_brackets()}
        changed = False
        now = time.time()
        for pos in positions_list:
            asset = pos.get("asset")
            if not asset or asset in open_assets:
                continue
            ln = next((l for l in armed if l.get("asset") == asset), None)
            if ln is None:
                continue
            pos_side = str(pos.get("positionSide") or pos.get("side")
                           or "").lower()
            want = "long" if ln.get("side") == "buy" else "short"
            if pos_side and pos_side not in (want, ln.get("side")):
                continue
            side = str(ln["side"])
            sid = semantic_id(str(self.client.account_id), asset,
                              int(now * 1000))
            try:
                level_d = Decimal(str(ln["level"]))
                stop_d = Decimal(str(ln["birth_stop"]))
                venue_qty = Decimal(str(pos.get("quantity") or "0"))
                if venue_qty <= 0:
                    raise ValueError("zero venue qty")
                pid = str(pos.get("positionId") or pos.get("id") or "")
            except Exception as exc:
                append_event(self.journal, {
                    "type": "rebuild_adopt_skipped",
                    "lineage_id": ln.get("lineage_id"), "asset": asset,
                    "reason": "bad_geometry", "error": str(exc)})
                continue
            risk = float(ln.get("risk_usd") or ln.get("birth_risk_usd")
                         or 0.0)
            self.budget.commit(risk)
            try:
                body = build_bracket(
                    account_id=self.client.account_id, asset=asset,
                    side=side, quantity=str(venue_qty), entry_ref=str(level_d),
                    stop_price=str(stop_d), ts_ms=int(now * 1000),
                    quote=self.config.quote, entry_type="limit",
                    ladder=DEFAULT_LADDER,
                    fee_rate=str(self.config.taker_fee_rate))
                legs = body["orders"][1:]
                if pid:
                    for leg in legs:
                        leg["positionId"] = pid
                placed = self.client.place_orders(
                    {"orders": legs, "orderGroupId": body["orderGroupId"]})
            except Exception as exc:
                try:
                    self.client.close_position(asset)
                except Exception:
                    pass
                self.budget.release(risk, 0.0)
                append_event(self.journal, {
                    "type": "rebuild_adopt_protection_failed",
                    "lineage_id": ln.get("lineage_id"), "asset": asset,
                    "side": side, "error": str(exc)})
                continue
            entry_ref = str(pos.get("entryPrice") or level_d)
            seed_block: dict[str, Any] = {}
            if bool(getattr(self.config, "seed_tracker_enabled", True)):
                try:
                    rr1 = Decimal(str(DEFAULT_LADDER[0][0]))
                    tp1 = tp_price(level_d, stop_d, rr1, side,
                                   Decimal(str(self.config.taker_fee_rate)))
                    seed_block = {
                        "seed": {"qty": str(venue_qty),
                                 "entry_ref": str(level_d),
                                 "stop_price": str(stop_d),
                                 "tp1_price": fmt(tp1),
                                 "seed_r_usd": risk},
                        "seed_tp1_reached": False,
                        "fill_prices": [str(level_d)],
                    }
                except Exception:
                    seed_block = {}
            reg = self._registry()
            reg["brackets"].append({
                "semantic_id": sid,
                "group_id": body["orderGroupId"],
                "asset": asset, "side": side, "family": ln.get("family"),
                "quantity": str(venue_qty), "risk_usd": risk,
                "entry_ref": entry_ref, "stop_price": str(stop_d),
                "current_stop": str(stop_d), "be_armed": False,
                "reloads": 0,
                "coherence_at_entry": (self._signal_cache.get(
                    (asset, side)) or {}).get("coh"),
                "lineage_id": ln.get("lineage_id"),
                "order_ids": [o.get("orderId") for o in placed],
                "intents": [o["intentId"] for o in body["orders"][1:]],
                "opened_ts": now, "absence_count": 0, "status": "open",
                **seed_block,
            })
            self._save_registry(reg)
            ln["status"] = "filled"
            ln["rebuilds_used"] = int(ln.get("rebuilds_used", 0) or 0) + 1
            ln["filled_ts"] = now
            changed = True
            append_event(self.journal, {
                "type": "rebuild_adopted", "semantic_id": sid,
                "lineage_id": ln.get("lineage_id"), "asset": asset,
                "side": side, "level": str(level_d),
                "birth_stop": str(stop_d), "quantity": str(venue_qty),
                "risk_usd": risk,
                "rebuilds_used": ln.get("rebuilds_used"),
                "scratches": len(ln.get("scratches", []))})
        if changed:
            self._save_lineages(data)

    def rebuild_on_signal(self, asset: str, side: str, coherence: Any,
                          entry_px: Any) -> None:
        """Signal-plane splice: (1) ALWAYS refresh the coherence cache —
        the arm gate's evidence feed; (2) an armed same-side lineage
        reprices to a strictly better fresh level (the tap and the
        conveyor never fight); (3) an opposite-side signal is a thesis
        flip — cancel + close the lineage."""
        if not bool(getattr(self.config, "rebuild_enabled", True)):
            return
        now = time.time()

        def _f(v):
            try:
                x = float(v)
                return x if x == x else None
            except (TypeError, ValueError):
                return None

        coh, px = _f(coherence), _f(entry_px)
        if px is not None:
            self._signal_cache[(asset, side)] = {
                "ts": now, "coh": coh, "entry_px": px}
        data = self._lineages()
        rows = [l for l in data.get("lineages", [])
                if l.get("asset") == asset
                and l.get("status") in ("armed", "cooloff")]
        if not rows:
            return
        changed = False
        for ln in rows:
            if ln.get("side") == side:
                if (ln.get("status") == "armed" and px is not None
                        and rbd.better_than_level(side, px, ln.get("level"))):
                    old = ln.get("level")
                    if self._cancel_lineage_order(ln, "reprice"):
                        ln["level"] = px
                        ln["status"] = "cooloff"
                        ln["cooloff_until"] = now
                        ln.pop("wait_reason", None)
                        append_event(self.journal, {
                            "type": "rebuild_repriced",
                            "lineage_id": ln.get("lineage_id"), "asset": asset,
                            "side": side, "old_level": old, "new_level": px,
                            "coherence": coh})
                        changed = True
            else:
                if ln.get("status") == "armed":
                    self._cancel_lineage_order(ln, "thesis_flip")
                ln["status"] = "cancelled"
                append_event(self.journal, {
                    "type": "rebuild_thesis_flip",
                    "lineage_id": ln.get("lineage_id"), "asset": asset,
                    "side": ln.get("side"), "flip_side": side,
                    "coherence": coh})
                changed = True
        if changed:
            self._save_lineages(data)

    def sweep_stop_twins(self, bracket: dict) -> None:
        """A4: one position = one stop. Cancel stop_market twins on the
        bracket's asset, keeping the trigger == current_stop (else the
        newest). Parse-ambiguous rows skip — never cancel blind."""
        if not bool(getattr(self.config, "stop_twin_sweep_enabled", True)):
            return
        asset = bracket.get("asset")
        try:
            orders = self.client.get_open_orders(base=asset)
        except Exception:
            return
        stops = [o for o in orders
                 if o.get("type") == "stop_market" and o.get("orderId")]
        if len(stops) <= 1:
            return
        cur = bracket.get("current_stop") or bracket.get("stop_price")
        if cur is None:
            return  # ambiguous keeper — skip
        cur = str(cur)
        exact = [o for o in stops if str(o.get("triggerPrice") or "") == cur]
        keeper = exact[0] if exact else stops[-1]
        cancelled: list[str] = []
        for o in stops:
            oid = o.get("orderId")
            if oid == keeper.get("orderId"):
                continue
            try:
                self.client.cancel_order(oid)
                cancelled.append(oid)
            except Exception:
                pass
        if cancelled:
            append_event(self.journal, {
                "type": "stop_twin_swept",
                "semantic_id": bracket.get("semantic_id"),
                "asset": asset, "kept": keeper.get("orderId"),
                "cancelled": cancelled})

    def trail_bracket(self, bracket: dict, position: dict,
                      mark: float | None,
                      state: dict | None = None) -> bool:
        """HL-mark trailing (spec §3.8 build 2): rungs breakeven+fees @1R,
        lock 1R @2R, tighten-only. Shared mfe_peak_r ≥ eval_be_arm_r floor
        before any rung (BTC #2 birth-trail class). mark=None (stale/
        absent HL) -> no-op, the uPnL breakeven arm stays the only trigger
        — fail-open bit-for-bit. The mark drives the trigger ONLY; risk
        math never sees it. Call after rebase_entry_from_venue.

        Offense compose (ATS-198): after early_tighten, optionally require
        Mid MFE proof via offense_state.trail_after_mfe_ok. Kill
        PROP_OFFENSE_TRAIL_AFTER_MFE=0 → legacy. Never edits early_tighten.
        """
        if self.config.profile != "evaluation" or mark is None:
            return False
        if not isinstance(position, dict):
            return False
        sid = bracket.get("semantic_id", "")
        target = ep.trail_verdict(
            self.config.profile, bracket, mark,
            self.config.taker_fee_rate,
            min_peak_r=float(getattr(self.config, "eval_be_arm_r", 0.5)
                             or 0.5))
        if target is None:
            return False
        if not self._early_tighten_ok(bracket, "trail"):
            return False
        if (bool(getattr(self.config, "offense_state_enabled", True))
                and bool(getattr(
                    self.config, "offense_trail_after_mfe_enabled", True))):
            _ok_t, _det = ofs.trail_after_mfe_ok(
                bracket, state,
                enabled=True,
                arm_r=float(getattr(self.config, "eval_be_arm_r", 0.5)
                            or 0.5))
            if not _ok_t:
                now = time.time()
                last = float(bracket.get("_offense_trail_log_ts") or 0.0)
                if now - last >= 60.0:
                    bracket["_offense_trail_log_ts"] = now
                    append_event(self.journal, {
                        "type": "offense_trail_blocked",
                        "semantic_id": sid,
                        "asset": bracket.get("asset"),
                        **{k: v for k, v in _det.items() if v is not None},
                    })
                return False
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        ok = self._stop_resize(
            bracket, venue_qty, str(position.get("positionId") or ""),
            str(target), stage="trail")
        if ok is None or ok == "held":
            return False  # backoff defer / arbiter hold — no spam
        append_event(self.journal, {
            "type": "trail_tightened" if ok else "trail_failed",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "mark": mark, "target": str(target),
            "previous_stop": bracket.get("current_stop")})
        if not ok:
            return False
        bracket["current_stop"] = str(target)
        # Proven stamp only when the trail locks at/through entry. Rung-1
        # fee-concession is looser than the uPnL exact-entry arm — stamping
        # be_armed there suppresses the tighter BE pass and lets HL unlock
        # the reload proven-gate before venue uPnL confirms (authority law:
        # marks trigger stops, not capital-state).
        if (not bracket.get("be_armed")
                and ep.stop_locks_entry(bracket["side"], target,
                                        bracket.get("entry_ref"))):
            bracket["be_armed"] = True
        # H1 heal: biconditional be_armed ↔ stop_locks_entry (false-neg).
        self.heal_be_armed_stamp(bracket)
        return True

    def track_excursions(self, bracket: dict, mark: float | None) -> bool:
        """Per-tick MFE peak + MAE trough ratchet (2026-11-17).

        WHY: the M3 shield-q measurement needs the close journal to carry
        mfe_peak_r AND mae_trough_r; the trough is lower-only, first mark
        seeds it. Kill OFF → False, bracket untouched (legacy bit-for-bit).
        True when the bracket mutated (registry must flush)."""
        if not bool(getattr(self.config, "mae_tracker_enabled", True)):
            return False
        if mark is None or bracket.get("status") != "open":
            return False
        prev_peak = bracket.get("mfe_peak_r")
        prev_trough = bracket.get("mae_trough_r")
        ep.ratchet_mfe_peak_r(bracket, mark)
        ep.ratchet_mae_trough_r(bracket, mark)
        return (bracket.get("mfe_peak_r") != prev_peak
                or bracket.get("mae_trough_r") != prev_trough)

    def track_rebound(self, bracket: dict, mark: float | None) -> bool:
        """Underwater-recovery cycle tracker (2026-11-17).

        WHY: coins that dip and recover repeatedly are showing defended
        levels; the cycle count rides the registry row into the close
        journal so the cohort planes (loss_veto / edge_boost) can price
        mean-reversion resilience. Kill OFF → False, bracket untouched.
        True when the bracket mutated (registry must flush)."""
        if not bool(getattr(self.config, "rebound_tracker_enabled", True)):
            return False
        if mark is None or bracket.get("status") != "open":
            return False
        mutated, recovered = rb.track_rebound(
            bracket, mark,
            arm_r=float(getattr(self.config, "rebound_arm_r", 0.5) or 0.5),
            recover_r=float(getattr(
                self.config, "rebound_recover_r", 0.0) or 0.0))
        if recovered:
            append_event(self.journal, {
                "type": "rebound_recovered",
                "semantic_id": bracket.get("semantic_id"),
                "asset": bracket.get("asset"),
                "side": bracket.get("side"),
                "rebound_count": bracket.get("rebound_count"),
                "mark": mark,
                "mfe_peak_r": bracket.get("mfe_peak_r"),
                "mae_trough_r": bracket.get("mae_trough_r"),
            })
        return mutated

    def mae_derisk_bracket(self, bracket: dict, position: dict,
                           mark: float | None) -> bool:
        """W3 MAE-conditional de-risk (2026-12-06): deep-underwater
        (trough ≤ arm_r) then recovered to halfway-to-TP1 → bank half the
        venue qty, stop to fee-positive BE. One shot per bracket
        (mae_derisked stamp). Kill OFF → False, legacy bit-for-bit."""
        if not bool(getattr(self.config, "mae_derisk_enabled", True)):
            return False
        if self.config.profile != "evaluation" or mark is None:
            return False
        if not isinstance(position, dict):
            return False
        verdict = mae.derisk_verdict(
            bracket, mark,
            mae_arm_r=float(getattr(self.config, "mae_derisk_arm_r", -0.6)
                            or -0.6),
            halfway_frac=float(getattr(
                self.config, "mae_derisk_halfway_frac", 0.5) or 0.5))
        if verdict is None:
            return False
        sid = bracket.get("semantic_id", "")
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        try:
            _, decimals = spec_for(bracket["asset"])
        except Exception:
            return False
        frac = float(getattr(self.config, "mae_derisk_reduce_frac", 0.5)
                     or 0.5)
        reduce_qty = round_qty(venue_qty * Decimal(str(frac)), decimals)
        qty_after = round_qty(venue_qty - reduce_qty, decimals)
        if reduce_qty <= 0 or qty_after <= 0:
            return False  # dust: a half-peel on a rounding-quantum is churn
        min_res = float(getattr(
            self.config, "mae_derisk_min_residual_usd", 12.0) or 0.0)
        if min_res > 0.0 and float(qty_after) * float(mark) < min_res:
            return False  # never strand a sub-viable runner
        try:
            self.client.reduce_position(bracket["asset"], float(reduce_qty))
        except Exception as exc:
            append_event(self.journal, {
                "type": "mae_derisk_failed", "semantic_id": sid,
                "asset": bracket.get("asset"), "reduce_qty": str(reduce_qty),
                "error": str(exc)[:160]})
            return False
        fee_be = ep.fee_positive_be(
            bracket.get("side"), verdict["entry_ref"],
            fee_rate=float(getattr(self.config, "taker_fee_rate", 0.00045)
                           or 0.00045),
            mult=float(getattr(self.config, "fee_be_mult", 2.2) or 2.2))
        trigger = str(fee_be if fee_be is not None
                      else verdict["entry_ref"])
        ok = self._stop_resize(
            bracket, qty_after, str(position.get("positionId") or ""),
            trigger, stage="mae_derisk")
        bracket["mae_derisked"] = True
        bracket["mae_derisk_ts"] = time.time()
        append_event(self.journal, {
            "type": "mae_derisk_banked", "semantic_id": sid,
            "asset": bracket.get("asset"), "side": bracket.get("side"),
            "reduce_qty": str(reduce_qty), "qty_after": str(qty_after),
            "mark": mark, "halfway": verdict["halfway"],
            "tp1": verdict["tp1"], "mae_trough_r": verdict["mae_trough_r"],
            "be_trigger": trigger, "stop_resized": bool(ok)})
        return True

    def sharpen_mfe_bracket(self, bracket: dict, position: dict,
                            mark: float | None) -> bool:
        """BTC-class peak→floor stop tighten (PROP_MFE_SHARPEN).

        Extends the trail/BE path — stop only, never TP. peak_usd≥trigger
        → lock max(min_floor, frac×peak). Kill OFF → always False."""
        if not bool(getattr(self.config, "mfe_sharpen_enabled", True)):
            return False
        if self.config.profile != "evaluation" or mark is None:
            return False
        if not isinstance(position, dict):
            return False
        min_floor = float(getattr(
            self.config, "mfe_sharpen_min_floor_usd", 20.0) or 20.0)
        min_bank = float(getattr(
            self.config, "bank_protect_min_usd", 20.0) or 20.0)
        base_frac = float(getattr(
            self.config, "mfe_sharpen_floor_frac", 0.5) or 0.5)
        banked_frac = float(getattr(
            self.config, "mfe_sharpen_banked_floor_frac", 0.75) or 0.75)
        target = ep.mfe_sharpen_verdict(
            self.config.profile, bracket, mark,
            enabled=True,
            peak_usd_trigger=float(getattr(
                self.config, "mfe_sharpen_peak_usd", 30.0) or 30.0),
            floor_frac=base_frac,
            min_floor_usd=min_floor,
            banked_floor_frac=banked_frac,
            min_bank_usd=min_bank)
        if target is None:
            ep.ratchet_mfe_peak_r(bracket, mark)
            return False
        if not self._early_tighten_ok(bracket, "mfe_sharpen"):
            return False
        # Rebound suppression (2026-11-17): a rebound-qualified bracket
        # currently UNDERWATER may not be sharpened past entry into the
        # dip it historically recovers from. Decline-only — never loosens.
        # Kill PROP_REBOUND_SHARPEN_GUARD=0 → legacy sharpen bit-for-bit.
        if (bool(getattr(self.config, "rebound_sharpen_guard_enabled", True))
                and rb.sharpen_suppressed(
                    bracket, mark, target,
                    min_count=int(getattr(
                        self.config, "rebound_min_count", 2) or 2))):
            # Throttled (audit 2026-11-17): this fires every tick while a
            # qualified bracket sits underwater with a past-entry target —
            # ~240 events/hr/bracket unthrottled.
            now = time.time()
            ttl = float(getattr(
                self.config, "rebound_suppress_log_ttl_s", 300.0) or 300.0)
            last = bracket.get("_rebound_suppress_log_ts") or 0.0
            if now - float(last) >= ttl:
                bracket["_rebound_suppress_log_ts"] = now
                append_event(self.journal, {
                    "type": "rebound_sharpen_suppressed",
                    "semantic_id": bracket.get("semantic_id"),
                    "asset": bracket.get("asset"),
                    "side": bracket.get("side"),
                    "mark": mark, "target": str(target),
                    "previous_stop": bracket.get("current_stop"),
                    "rebound_count": bracket.get("rebound_count"),
                })
            return False
        sid = bracket.get("semantic_id", "")
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        peak_usd = ep.mfe_peak_usd(bracket, residual=False)
        peak_usd_residual = ep.mfe_peak_usd(bracket, residual=True)
        banked = ep._banked(bracket, min_bank)
        frac = banked_frac if banked else base_frac
        floor_label, floor_residual = ep.mfe_floor_dollars(
            bracket, floor_frac=frac, min_floor_usd=min_floor)
        ok = self._stop_resize(
            bracket, venue_qty, str(position.get("positionId") or ""),
            str(target), stage="mfe_sharpen")
        if ok is None or ok == "held":
            return False  # backoff defer / arbiter hold — no failed spam
        append_event(self.journal, {
            "type": "mfe_sharpened" if ok else "mfe_sharpen_failed",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "mark": mark, "target": str(target),
            "previous_stop": bracket.get("current_stop"),
            "mfe_peak_r": bracket.get("mfe_peak_r"),
            "peak_usd": peak_usd,
            "peak_usd_residual": peak_usd_residual,
            "residual_risk_usd": ep.residual_risk_usd(bracket),
            "banked": banked,
            "floor_frac": frac,
            # floor_usd = residual (honest); label kept for phantom census.
            "floor_usd": floor_residual,
            "floor_usd_label": floor_label,
            "floor_usd_residual": floor_residual,
            "residual_stop_lock_usd": ep.residual_stop_lock_usd(bracket),
        })
        if not ok:
            return False
        bracket["current_stop"] = str(target)
        bracket["mfe_floor_armed"] = True
        if (not bracket.get("be_armed")
                and ep.stop_locks_entry(bracket["side"], target,
                                        bracket.get("entry_ref"))):
            bracket["be_armed"] = True
        self.heal_be_armed_stamp(bracket)
        return True

    def lock_live_peak(self, bracket: dict, position: dict,
                       mark: float | None) -> bool:
        """Live-USD + R-rung peak lock (PROP_LIVE_PEAK_LOCK).

        USD rungs catch reload-grown runners (LTC class). ATS-201 R-rungs
        (PROP_LIVE_PEAK_LOCK_RUNGS_R) awaken Mid tickets whose peak$ never
        cleared the $30 USD floor. Kill OFF → always False, zero state."""
        if not bool(getattr(self.config, "live_peak_lock_enabled", False)):
            return False
        if self.config.profile != "evaluation" or mark is None:
            return False
        if not isinstance(position, dict):
            return False
        sid = bracket.get("semantic_id", "")
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        try:
            _, _dec = spec_for(bracket["asset"])
            if round_qty(venue_qty, _dec) <= 0:
                return False  # dust qty — resize no-ops; stay silent
        except Exception:
            return False
        from .brains import bank_mfe_policy as bmp
        # MFP per-position unrealizedPnl plane is dark — literal "0" on
        # every leg. Exact-zero read floors every lock at
        # floor_through_mark (NBIS class). Pass None so mark-implied
        # fallback engages. Propr keeps bit-for-bit (0.0 is a real read).
        live_upnl_raw = position.get("unrealizedPnl")
        live_upnl = live_upnl_raw
        if str(getattr(self.config, "venue", "propr") or "").lower() == "mfp":
            try:
                if live_upnl is not None and float(live_upnl) == 0.0:
                    live_upnl = None
            except (TypeError, ValueError):
                pass
        rungs_r_raw = getattr(self.config, "live_peak_lock_rungs_r", "") or ""
        rungs_r = bmp.parse_rungs_r(rungs_r_raw) if str(rungs_r_raw).strip() else None
        # Quant seal (2026-11-30): residual_floor must reach the verdict
        # (was dead — always False → Mid/park peak$ < min_floor → FTM).
        detail: dict = {}
        target = ep.live_peak_lock_verdict(
            self.config.profile, bracket, mark, venue_qty,
            live_upnl,
            enabled=True,
            rungs_r=rungs_r,
            min_floor_usd=float(getattr(
                self.config, "live_peak_lock_min_floor_usd", 20.0) or 20.0),
            upnl_waiver_enabled=bool(getattr(
                self.config, "live_peak_lock_upnl_waiver", True)),
            residual_floor=bool(getattr(
                self.config, "live_peak_lock_residual_floor", True)),
            atr=bracket.get("atr") or bracket.get("atr_abs"),
            atr_k=float(getattr(self.config, "live_peak_atr_k", 1.25)
                        or 1.25),
            fee_rate=float(getattr(self.config, "taker_fee_rate", 0.00045)
                           or 0.00045),
            fee_be_mult=float(getattr(self.config, "fee_be_mult", 2.2)
                              or 2.2),
            detail_out=detail)
        if target is None:
            # Measure register: would-be R/USD arm blocked by through-mark
            # or below-rung — throttle so journals stay readable.
            if detail.get("lock_frac") is not None or detail.get("path"):
                now = time.time()
                last = float(bracket.get("_live_peak_would_log_ts") or 0.0)
                if now - last >= 60.0:
                    bracket["_live_peak_would_log_ts"] = now
                    append_event(self.journal, {
                        "type": "live_peak_would_lock",
                        "semantic_id": sid,
                        "asset": bracket.get("asset"),
                        "mark": mark,
                        "reason": detail.get("reason") or "no_target",
                        "path": detail.get("path"),
                        "lock_frac": detail.get("lock_frac"),
                        "mfe_peak_r": detail.get("mfe_peak_r") or bracket.get(
                            "mfe_peak_r"),
                        "peak_usd_r": detail.get("peak_usd_r"),
                        "peak_usd_live": detail.get("peak_usd_live")
                        or bracket.get("mfe_peak_usd_live"),
                        "floor_usd": detail.get("floor_usd"),
                        "live_upnl_raw": live_upnl_raw,
                        "live_upnl_used": live_upnl,
                        "live_upnl": live_upnl_raw,
                        "residual_floor": detail.get("residual_floor"),
                    })
            return False
        if not self._early_tighten_ok(bracket, "live_peak"):
            return False
        ok = self._stop_resize(
            bracket, venue_qty, str(position.get("positionId") or ""),
            str(target), stage="live_peak")
        if ok is None or ok == "held":
            return False  # backoff defer / arbiter hold — no failed spam
        append_event(self.journal, {
            "type": "live_peak_locked" if ok else "live_peak_lock_failed",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "mark": mark, "target": str(target),
            "previous_stop": bracket.get("current_stop"),
            "mfe_peak_usd_live": bracket.get("mfe_peak_usd_live"),
            "live_upnl_raw": live_upnl_raw,
            "live_upnl_used": live_upnl,
            "live_upnl": live_upnl_raw,
            "venue_qty": str(venue_qty),
            "path": detail.get("path"),
            "lock_frac": detail.get("lock_frac"),
            "mfe_peak_r": detail.get("mfe_peak_r") or bracket.get(
                "mfe_peak_r"),
            "peak_usd_r": detail.get("peak_usd_r"),
            "floor_usd": detail.get("floor_usd"),
            "floor_orig_usd": detail.get("floor_orig_usd"),
            "residual_floor": detail.get("residual_floor"),
            "waived": detail.get("reason") == "upnl_frac_waiver",
        })
        if not ok:
            return False
        bracket["current_stop"] = str(target)
        bracket["mfe_floor_armed"] = True
        if (not bracket.get("be_armed")
                and ep.stop_locks_entry(bracket["side"], target,
                                        bracket.get("entry_ref"))):
            bracket["be_armed"] = True
        self.heal_be_armed_stamp(bracket)
        return True

    def harvest_offense_partial(
            self, bracket: dict, position: dict,
            state: dict | None = None) -> bool:
        """State-gated R-rung qty partial (ATS-197 right-tail bank).

        Additive — does not edit Bank-MFE peak/partial stop writers.
        Kill PROP_OFFENSE_PARTIAL=0 / PROP_OFFENSE_STATE=0 → no-op.
        Sticky apex stands neighbour down under twin_hot.
        """
        if not (bool(getattr(self.config, "offense_state_enabled", True))
                and bool(getattr(self.config, "offense_partial_enabled", True))):
            return False
        if self.config.profile != "evaluation":
            return False
        if not isinstance(position, dict) or not isinstance(bracket, dict):
            return False
        # MFP single-owner TP (2026-12-01; W5 2026-12-02): multi-rung
        # resting take_limit ladders (mfp_tp_rungs >= 2) own the peel —
        # stand down market offense_partial to kill double-peel + taker fee
        # burn. A single resting TP (mfp_tp_rungs == 1) is a full-exit cap,
        # NOT a partial ladder, so offense_partial stays unlocked unless
        # kill PROP_MFP_OFFENSE_PARTIAL_SINGLE_RUNG=0.
        venue = str(getattr(self.config, "venue", "propr") or "").lower()
        n_tp = int(getattr(self.config, "mfp_tp_rungs", 0) or 0)
        min_standdown = (
            2 if bool(getattr(
                self.config, "mfp_offense_partial_single_rung_enabled", True))
            else 1)
        if venue == "mfp" and n_tp >= min_standdown:
            now = time.time()
            last = float(bracket.get("_offense_mfp_standdown_ts") or 0.0)
            if now - last >= 60.0:
                bracket["_offense_mfp_standdown_ts"] = now
                append_event(self.journal, {
                    "type": "offense_partial_standdown_mfp_tp",
                    "semantic_id": bracket.get("semantic_id"),
                    "asset": bracket.get("asset"),
                    "mfp_tp_rungs": n_tp,
                })
            return False
        # W2c: live uPnL sanity check — never peel on phantom MFE when known
        # venue uPnL is non-positive. Preserve MFP zero-string quirk ("0" →
        # None / mark-implied fail-open).
        if bool(getattr(self.config, "offense_partial_upnl_guard_enabled", True)):
            upnl_f: float | None = None
            raw_upnl = position.get("unrealizedPnl")
            if raw_upnl is not None and raw_upnl != "":
                try:
                    upnl_f = float(raw_upnl)
                except (TypeError, ValueError):
                    upnl_f = None
            if venue == "mfp" and upnl_f == 0.0:
                upnl_f = None
            if upnl_f is not None and upnl_f <= 0.0:
                now = time.time()
                last = float(bracket.get("_offense_upnl_standdown_ts") or 0.0)
                if now - last >= 60.0:
                    bracket["_offense_upnl_standdown_ts"] = now
                    append_event(self.journal, {
                        "type": "offense_partial_standdown_upnl",
                        "semantic_id": bracket.get("semantic_id"),
                        "asset": bracket.get("asset"),
                        "live_upnl": upnl_f,
                        "mfe_peak_r": bracket.get("mfe_peak_r"),
                    })
                return False
        is_apex = self._offense_apex(state, bracket)
        plan = ofs.r_partial_verdict(
            bracket, state,
            enabled=True,
            rungs=getattr(self.config, "offense_partial_rungs_r", ""),
            is_apex_seat=is_apex,
            sticky_apex_enabled=bool(getattr(
                self.config, "offense_sticky_apex_enabled", True)),
            runner_floor_frac=float(getattr(
                self.config, "offense_runner_floor_frac", 0.5)),
            birth_frac_enabled=bool(getattr(
                self.config, "offense_partial_birth_frac_enabled", True)))
        if plan is None:
            return False
        reduce_qty = float(plan["reduce_qty"])
        if reduce_qty <= 0:
            return False
        # W2c: post-peel residual dust guard — never strand a sub-viable
        # residual (ft_crypto ETH 0.005 dust close class). 0 = legacy off.
        min_res_usd = float(getattr(
            self.config, "offense_partial_min_residual_usd", 12.0) or 0.0)
        if min_res_usd > 0.0:
            qty_after = float(plan.get("qty_after") or 0.0)
            ref_px = None
            if callable(self.mark_fn):
                try:
                    ref_px = self.mark_fn(bracket["asset"])
                except Exception:
                    ref_px = None
            if ref_px is None and hasattr(self.client, "mark"):
                try:
                    ref_px = self.client.mark(bracket["asset"])
                except Exception:
                    ref_px = None
            if ref_px is None:
                try:
                    ref_px = float(bracket.get("entry_ref") or 0.0)
                except (TypeError, ValueError):
                    ref_px = None
            try:
                ref_px_f = float(ref_px) if ref_px is not None else None
            except (TypeError, ValueError):
                ref_px_f = None
            if ref_px_f is not None and ref_px_f > 0.0:
                res_usd = qty_after * ref_px_f
                if res_usd < min_res_usd:
                    now = time.time()
                    last = float(bracket.get("_offense_dust_standdown_ts") or 0.0)
                    if now - last >= 60.0:
                        bracket["_offense_dust_standdown_ts"] = now
                        append_event(self.journal, {
                            "type": "offense_partial_standdown_dust",
                            "semantic_id": bracket.get("semantic_id"),
                            "asset": bracket.get("asset"),
                            "qty_after": qty_after,
                            "ref_px": ref_px_f,
                            "residual_usd": round(res_usd, 4),
                            "min_residual_usd": min_res_usd,
                        })
                    return False
        sid = bracket.get("semantic_id", "")
        try:
            self.client.reduce_position(bracket["asset"], reduce_qty)
        except Exception as exc:
            append_event(self.journal, {
                "type": "offense_partial_failed",
                "semantic_id": sid, "asset": bracket.get("asset"),
                "trigger_r": plan["trigger_r"], "frac": plan["frac"],
                "reduce_qty": reduce_qty, "error": str(exc)[:160],
            })
            return False
        paid = list(bracket.get("offense_partial_rungs") or [])
        paid.append(float(plan["trigger_r"]))
        bracket["offense_partial_rungs"] = paid
        if plan.get("birth_qty"):
            bracket["birth_qty"] = plan["birth_qty"]
        append_event(self.journal, {
            "type": "offense_partial_banked",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "side": bracket.get("side"),
            "trigger_r": plan["trigger_r"], "frac": plan["frac"],
            "reduce_qty": reduce_qty,
            "mfe_peak_r": plan.get("mfe_peak_r"),
            "birth_qty": plan.get("birth_qty"),
            "qty_after": plan.get("qty_after"),
            "runner_frac_after": plan.get("runner_frac_after"),
            "rung_id": plan.get("rung_id"),
            "phase": plan.get("phase"),
            "scrape_day": plan.get("scrape_day"),
            "apex": is_apex,
        })
        return True


    def harvest_runner_bank_floor(self, bracket: dict, position: dict,
                                  mark: float | None) -> bool:
        """Scalper/pyramid harvest rungs on a banked runner (re-touch)."""
        if not bool(getattr(self.config, "runner_bank_floor_enabled", True)):
            return False
        if self.config.profile != "evaluation" or mark is None:
            return False
        if not isinstance(position, dict):
            return False
        target = ep.runner_bank_floor_verdict(
            self.config.profile, bracket, mark, enabled=True,
            min_bank_usd=float(getattr(
                self.config, "bank_protect_min_usd", 20.0) or 20.0))
        if target is None:
            return False
        if not self._early_tighten_ok(bracket, "runner_harvest"):
            return False
        sid = bracket.get("semantic_id", "")
        venue_qty = Decimal(str(position.get("quantity") or "0"))
        if venue_qty <= 0:
            return False
        try:
            _, _dec = spec_for(bracket["asset"])
            if round_qty(venue_qty, _dec) <= 0:
                return False  # dust qty — resize no-ops; stay silent
        except Exception:
            return False
        ok = self._stop_resize(
            bracket, venue_qty, str(position.get("positionId") or ""),
            str(target), stage="runner_harvest")
        if ok is None or ok == "held":
            return False  # backoff defer / arbiter hold — no failed spam
        append_event(self.journal, {
            "type": "runner_bank_harvested" if ok else "runner_bank_harvest_failed",
            "semantic_id": sid, "asset": bracket.get("asset"),
            "mark": mark, "target": str(target),
            "previous_stop": bracket.get("current_stop"),
            "mfe_peak_r": bracket.get("mfe_peak_r"),
            "realized_booked": bracket.get("realized_booked"),
        })
        if not ok:
            return False
        bracket["current_stop"] = str(target)
        bracket["mfe_floor_armed"] = True
        if ep.stop_locks_entry(bracket["side"], target,
                               bracket.get("entry_ref")):
            bracket["be_armed"] = True
        self.heal_be_armed_stamp(bracket)
        return True

    _TAKE_LEG_TYPES = frozenset({
        "take_profit_limit", "take_profit", "take_limit",
    })

    def sweep_mfp_orphan_openers(
            self, open_assets: set[str] | None = None) -> int:
        """Cancel bare take_limit openers + legs on flat markets (jellyfish).

        Live 2026-12-01 mfp_free: 6 pos / 19 working — 13 were take_limit
        reduce_only=false (AVGO/META with ZERO position). These count
        against max-resting-orders and can OPEN new exposure on fill.
        Returns cancel count. Kill PROP_MFP_ORPHAN_OPENER_SWEEP=0.
        """
        if str(getattr(self.config, "venue", "propr") or "").lower() != "mfp":
            return 0
        if not bool(getattr(self.config, "mfp_orphan_opener_sweep", True)):
            return 0
        try:
            open_orders = self.client.get_open_orders()
        except Exception as exc:
            append_event(self.journal, {
                "type": "mfp_orphan_opener_sweep_error",
                "error": str(exc)[:160]})
            return 0
        if open_assets is None:
            open_assets = set()
        cancelled: list[dict] = []
        for o in open_orders:
            typ = str(o.get("type") or "")
            raw_typ = str((o.get("raw") or {}).get("type") or typ)
            asset = str(o.get("base") or o.get("asset") or "")
            oid = o.get("orderId") or o.get("id")
            if not oid:
                continue
            # Bare take_limit = opening conditional (venue rejects RO).
            # Client _norm_order remaps take_limit→take_profit_limit, so
            # also treat take_* with reduceOnly=False as openers.
            ro = o.get("reduceOnly")
            if ro is None:
                ro = (o.get("raw") or {}).get("reduce_only")
            is_opener = (
                raw_typ == "take_limit"
                or (typ in self._TAKE_LEG_TYPES and ro is False)
            )
            orphan_market = bool(asset) and asset not in open_assets
            if not (is_opener or orphan_market):
                continue
            try:
                self.client.cancel_order(str(oid))
                cancelled.append({
                    "order_id": str(oid), "type": raw_typ or typ,
                    "asset": asset,
                    "reason": ("take_limit_opener" if is_opener
                               else "flat_market_orphan")})
            except Exception as exc:
                append_event(self.journal, {
                    "type": "mfp_orphan_opener_cancel_error",
                    "order_id": str(oid), "asset": asset,
                    "error": str(exc)[:160]})
        if cancelled:
            append_event(self.journal, {
                "type": "mfp_orphan_opener_swept",
                "n": len(cancelled),
                "cancelled": cancelled[:40],
            })
        return len(cancelled)

    @staticmethod
    def _take_leg_trigger_px(order: dict) -> float:
        for key in ("triggerPrice", "price"):
            raw = order.get(key)
            if raw is None or raw == "":
                continue
            try:
                return float(raw)
            except (TypeError, ValueError):
                continue
        return 0.0

    def trim_mfp_tp_rungs(self, bracket: dict, max_rungs: int) -> int:
        """Cancel farthest protective TPs until count ≤ max_rungs (jellyfish).

        Grandfather 2–3 rung ladders → 1 under mfp_tp_rungs=1. Keeps the
        nearest TP (closest to entry / least ambitious). Returns cancels.
        """
        if max_rungs <= 0:
            return 0
        if str(getattr(self.config, "venue", "propr") or "").lower() != "mfp":
            return 0
        asset = bracket.get("asset")
        side = str(bracket.get("side") or "")
        sid = bracket.get("semantic_id", "")
        try:
            open_orders = self.client.get_open_orders(base=asset)
        except Exception as exc:
            append_event(self.journal, {
                "type": "mfp_tp_rung_trim_scan_error",
                "semantic_id": sid, "asset": asset, "error": str(exc)[:160]})
            return 0
        take_legs = [
            o for o in open_orders
            if str(o.get("type") or "") in self._TAKE_LEG_TYPES
            and (o.get("reduceOnly") is not False)
        ]
        # Prefer raw take_profit RO; skip bare take_limit (orphan sweep owns)
        take_legs = [
            o for o in take_legs
            if str((o.get("raw") or {}).get("type") or o.get("type"))
            != "take_limit"
        ]
        if len(take_legs) <= max_rungs:
            return 0
        # Farthest first — cancel excess far TPs; keep nearest max_rungs.
        take_legs.sort(
            key=self._take_leg_trigger_px,
            reverse=(side in ("buy", "long")),
        )
        to_drop = take_legs[:-max_rungs]
        cancelled: list[str] = []
        for leg in to_drop:
            oid = leg.get("orderId") or leg.get("id")
            if not oid:
                continue
            try:
                self.client.cancel_order(str(oid))
                cancelled.append(str(oid))
            except Exception as exc:
                append_event(self.journal, {
                    "type": "mfp_tp_rung_trim_cancel_error",
                    "semantic_id": sid, "asset": asset,
                    "order_id": str(oid), "error": str(exc)[:160]})
        if cancelled:
            append_event(self.journal, {
                "type": "mfp_tp_rung_trimmed",
                "semantic_id": sid, "asset": asset,
                "max_rungs": max_rungs,
                "before": len(take_legs),
                "cancelled": cancelled,
            })
        return len(cancelled)

    def _resync_take_limits(self, bracket: dict, venue_qty: Decimal) -> None:
        """After a venue shrink, cancel farthest resting TP legs until total
        take qty <= venue position size. Fail-open on scan/cancel errors."""
        asset = bracket.get("asset")
        sid = bracket.get("semantic_id", "")
        side = str(bracket.get("side") or "")
        is_mfp = (
            str(getattr(self.config, "venue", "propr") or "").lower() == "mfp"
        )
        try:
            open_orders = self.client.get_open_orders(base=asset)
        except Exception as exc:
            if is_mfp:
                append_event(self.journal, {
                    "type": "tp_oversize_resync_scan_error",
                    "semantic_id": sid, "asset": asset, "error": str(exc),
                })
            return
        take_legs = [
            o for o in open_orders
            if str(o.get("type") or "") in self._TAKE_LEG_TYPES
        ]
        if not is_mfp and not take_legs:
            return
        if not take_legs:
            return
        try:
            qty_sum = sum(
                Decimal(str(o.get("quantity") or "0")) for o in take_legs)
        except Exception:
            return
        if qty_sum <= venue_qty:
            return
        before_sum = qty_sum
        # Long exit TPs are sells — farthest = highest trigger; short =
        # buys — farthest = lowest trigger.
        take_legs.sort(
            key=self._take_leg_trigger_px,
            reverse=(side == "buy"),
        )
        cancelled: list[str] = []
        for leg in take_legs:
            if qty_sum <= venue_qty:
                break
            oid = leg.get("orderId")
            if not oid:
                continue
            leg_qty: Decimal
            try:
                leg_qty = Decimal(str(leg.get("quantity") or "0"))
            except Exception:
                leg_qty = Decimal(0)
            try:
                self.client.cancel_order(oid)
                cancelled.append(str(oid))
                qty_sum -= leg_qty
            except Exception as exc:
                append_event(self.journal, {
                    "type": "tp_oversize_resync_cancel_error",
                    "semantic_id": sid, "asset": asset,
                    "order_id": oid, "error": str(exc),
                })
        append_event(self.journal, {
            "type": "tp_oversize_resync",
            "semantic_id": sid,
            "asset": asset,
            "venue_qty": str(venue_qty),
            "take_qty_before": str(before_sum),
            "take_qty_after": str(max(qty_sum, Decimal(0))),
            "cancelled": cancelled,
        })

    def resize_protection(self, bracket: dict, venue_qty: Decimal,
                          position_id: str, trigger_override: str | None = None
                          ) -> Optional[bool]:
        """Re-place the stop at post-fill size. Place FIRST, cancel the
        oversized stop second — the position is never without a stop.
        trigger_override lets the breakeven/reload paths re-anchor the
        stop in the same atomic pass (tighten-only is the caller's job).

        Returns True/False for success/hard-fail. Returns None when
        act-backoff defers (callers must NOT journal *_failed / stamp)."""
        asset = bracket["asset"]
        side = bracket["side"]
        sid = bracket.get("semantic_id", "")
        bkey = ab.resize_key(str(sid or ""))

        def _fail(stage: str, exc: Exception) -> bool:
            self._last_resize_refusal = f"{stage}:{exc}"
            if ab.is_rate_limited(exc) and bkey:
                payload = self.act_backoff.note_rate_limit(bkey)
                if payload:
                    append_event(self.journal, {
                        **payload, "semantic_id": sid, "asset": asset,
                        "stage": stage})
            append_event(self.journal, {
                "type": "protection_resize_failed", "semantic_id": sid,
                "asset": asset, "stage": stage, "error": str(exc)})
            return False

        self._last_resize_refusal = None
        # Flat / dust — nothing to protect (avoids qty≤0 venue rejects).
        try:
            if Decimal(str(venue_qty)) <= 0:
                self._last_resize_refusal = "venue_qty_zero"
                return False
        except Exception:
            self._last_resize_refusal = "venue_qty_parse"
            return False

        # 429 act-backoff: skip place while account/key cooling.
        # None = defer (Design A) so callers omit trail_failed spam.
        if not self.act_backoff.allow(bkey):
            if self.act_backoff.should_journal_deferred(bkey):
                append_event(self.journal, {
                    **self.act_backoff.deferred_payload(bkey),
                    "semantic_id": sid, "asset": asset,
                    "path": "resize_protection"})
            return None

        prev_stop = bracket.get("current_stop") or bracket.get("stop_price")
        early_detail: dict[str, Any] = {}
        try:
            _, decimals = spec_for(asset)
            qty = round_qty(Decimal(venue_qty), decimals)
            if qty <= 0:
                self._last_resize_refusal = (
                    f"round_qty_zero:{venue_qty}@{decimals}dp")
                return False
            stop_src = trigger_override or prev_stop or bracket["stop_price"]
            trigger = fmt(Decimal(str(stop_src)))
        except Exception as exc:
            return _fail("geometry", exc)
        # NEAR-class early tighten telemetry (observability only).
        if bool(getattr(self.config, "stop_resize_telemetry_enabled", True)):
            try:
                opened = float(bracket.get("opened_ts") or 0.0)
            except (TypeError, ValueError):
                opened = 0.0
            age_s = (time.time() - opened) if opened > 0 else None
            early_s = float(getattr(self.config, "stop_resize_early_s", 30.0)
                            or 30.0)
            try:
                prev_f = float(prev_stop) if prev_stop is not None else None
                new_f = float(trigger)
                entry_f = float(bracket.get("entry_ref") or 0.0)
                qty_f = float(qty)
            except (TypeError, ValueError):
                prev_f = new_f = entry_f = qty_f = None
            if (prev_f is not None and new_f is not None and entry_f
                    and qty_f and abs(new_f - prev_f) > 1e-12):
                reserved_before = abs(prev_f - entry_f) * qty_f
                reserved_after = abs(new_f - entry_f) * qty_f
                risk0 = float(bracket.get("risk_usd") or 0.0) or None
                delta_r = None
                if risk0 and risk0 > 0:
                    delta_r = (reserved_after - reserved_before) / risk0
                early_detail = {
                    "previous_trigger": str(prev_stop),
                    "new_trigger": trigger,
                    "age_s": age_s,
                    "reserved_before": round(reserved_before, 6),
                    "reserved_after": round(reserved_after, 6),
                    "stop_resize_delta_r": (
                        round(delta_r, 6) if delta_r is not None else None),
                    "trigger_override": trigger_override is not None,
                    "early": bool(age_s is not None and age_s <= early_s),
                }
                if early_detail["early"]:
                    append_event(self.journal, {
                        "type": "stop_resize_provenance",
                        "semantic_id": sid, "asset": asset,
                        **early_detail,
                    })
        # F1 ATS-354: refuse wrong-side-of-mark resize BEFORE any venue
        # write (SPCX exit-direction 422 storm class). Kill:
        # PROP_MFP_RESIZE_MARK_GUARD=0. Dark mark → fail-OPEN.
        if self._resize_mark_side_refusal(asset, side, trigger, sid):
            return None

        is_mfp = (
            str(getattr(self.config, "venue", "propr") or "").lower() == "mfp"
        )
        cancel_first = is_mfp and bool(
            getattr(self.config, "mfp_cancel_before_replace", True))

        # Docs-preferred path: atomic PUT /exit-orders modify when the
        # client exposes it and we have a position id + resting SL.
        if (cancel_first
                and position_id
                and bool(getattr(self.config, "mfp_exit_orders_resize", True))
                and callable(getattr(self.client, "replace_exit_orders", None))):
            try:
                ok_exit = self._resize_via_exit_orders(
                    bracket, qty, trigger, str(position_id),
                    sid=sid, early_detail=early_detail)
                if ok_exit is True:
                    if bkey:
                        self.act_backoff.note_success(bkey)
                    return True
                if ok_exit is None:
                    return None  # defer
                # False → fall through to cancel-first
            except Exception as exc:
                append_event(self.journal, {
                    "type": "protection_resize_exit_orders_fallback",
                    "semantic_id": sid, "asset": asset, "error": str(exc)})

        if cancel_first:
            return self._resize_protection_cancel_first(
                bracket, qty, trigger, position_id,
                sid=sid, asset=asset, side=side, bkey=bkey,
                early_detail=early_detail, _fail=_fail,
                prev_stop=prev_stop)

        # Legacy place-first (Propr / kill PROP_MFP_CANCEL_BEFORE_REPLACE=0)
        ts_ms = int(time.time() * 1000)
        order = {
            "accountId": self.client.account_id,
            "intentId": intent_ulid(self.client.account_id,
                                    f"{asset}-sl-resize", ts_ms),
            "exchange": "hyperliquid",
            "positionSide": "long" if side == "buy" else "short",
            "productType": "perp",
            "asset": asset, "base": asset, "quote": self.config.quote,
            "type": "stop_market",
            "side": "sell" if side == "buy" else "buy",
            "timeInForce": "GTC",
            "quantity": fmt(qty),
            "triggerPrice": trigger,
            "reduceOnly": True,
            "closePosition": False,
        }
        if position_id:
            order["positionId"] = position_id
        try:
            placed = self.client.place_orders({"orders": [order]})
        except Exception as exc:
            self._note_trigger_reject(asset, exc)
            return _fail("place", exc)
        if bkey:
            self.act_backoff.note_success(bkey)
        new_ids = {o.get("orderId") for o in placed}
        cancelled: list[str] = []
        try:
            open_orders = self.client.get_open_orders(base=asset)
        except Exception as exc:
            if ab.is_rate_limited(exc) and bkey:
                append_event(self.journal, {
                    "type": "act_backoff_scan_rate_limited",
                    "semantic_id": sid, "asset": asset,
                    "backoff_key": bkey, "error": str(exc)})
            append_event(self.journal, {
                "type": "protection_resized", "semantic_id": sid,
                "asset": asset, "quantity": fmt(qty), "trigger": trigger,
                "cancelled": cancelled, "cancel_scan_error": str(exc),
                **early_detail})
            return True
        for o in open_orders:
            if o.get("type") != "stop_market":
                continue
            oid = o.get("orderId")
            if not oid or oid in new_ids:
                continue
            try:
                self.client.cancel_order(oid)
                cancelled.append(oid)
            except Exception as exc:
                append_event(self.journal, {
                    "type": "protection_resize_failed", "semantic_id": sid,
                    "asset": asset, "stage": "cancel", "error": str(exc)})
        append_event(self.journal, {
            "type": "protection_resized", "semantic_id": sid,
            "asset": asset, "quantity": fmt(qty), "trigger": trigger,
            "cancelled": cancelled, **early_detail})
        return True

    def _resize_via_exit_orders(
            self, bracket: dict, qty: Decimal, trigger: str, position_id: str,
            *, sid: str, early_detail: dict) -> Optional[bool]:
        """Try atomic SL modify via PUT exit-orders. True/False/None."""
        asset = bracket.get("asset")
        try:
            open_orders = self.client.get_open_orders(base=asset)
        except Exception:
            return False
        stops = [o for o in open_orders
                 if str(o.get("type") or "") == "stop_market" and o.get("orderId")]
        if len(stops) != 1:
            return False  # twins / none → cancel-first
        sl = stops[0]
        try:
            old_px = float(sl.get("triggerPrice") or sl.get("price") or 0)
            old_sz = float(sl.get("quantity") or 0)
            new_sz = float(qty)
        except (TypeError, ValueError):
            return False
        if old_px <= 0 or old_sz <= 0 or new_sz <= 0:
            return False
        expected = [{
            "order_id": str(sl["orderId"]),
            "execution_type": "market",
            "price": old_px,
            "size": old_sz,
        }]
        ops = [{
            "kind": "modify",
            "order_id": str(sl["orderId"]),
            "price": float(trigger),
            "size": new_sz,
        }]
        try:
            self.client.replace_exit_orders(
                position_id,
                expected_position_size=new_sz,
                expected_orders=expected,
                operations=ops,
            )
        except Exception as exc:
            # 409 stale snapshot / 422 → caller falls back
            append_event(self.journal, {
                "type": "protection_resize_exit_orders_miss",
                "semantic_id": sid, "asset": asset, "error": str(exc)})
            return False
        append_event(self.journal, {
            "type": "protection_resized", "semantic_id": sid,
            "asset": asset, "quantity": fmt(qty), "trigger": trigger,
            "via": "exit_orders_modify", "cancelled": [],
            **early_detail})
        return True

    def _resize_protection_cancel_first(
            self, bracket: dict, qty: Decimal, trigger: str, position_id: str,
            *, sid: str, asset: str, side: str, bkey: str,
            early_detail: dict, _fail, prev_stop) -> Optional[bool]:
        """MFP exit-allocation safe resize: cancel resting SL, then place.

        Docs: cumulative reduce_only may not exceed position — place-first
        422s every tick when an SL already covers size (BTC/NVDA storms).
        On place fail, restore the prior SL trigger (best-effort)."""
        cancelled: list[str] = []
        old_stops: list[dict] = []
        try:
            open_orders = self.client.get_open_orders(base=asset)
        except Exception as exc:
            return _fail("cancel_scan", exc)
        for o in open_orders:
            if str(o.get("type") or "") != "stop_market":
                continue
            oid = o.get("orderId")
            if not oid:
                continue
            old_stops.append(dict(o))
            try:
                self.client.cancel_order(oid)
                cancelled.append(str(oid))
            except Exception as exc:
                return _fail("cancel", exc)

        settle = float(getattr(self.config, "mfp_resize_settle_s", 2.0) or 0.0)
        if settle > 0:
            time.sleep(settle)

        ts_ms = int(time.time() * 1000)
        order = {
            "accountId": self.client.account_id,
            "intentId": intent_ulid(self.client.account_id,
                                    f"{asset}-sl-resize", ts_ms),
            "exchange": "hyperliquid",
            "positionSide": "long" if side == "buy" else "short",
            "productType": "perp",
            "asset": asset, "base": asset, "quote": self.config.quote,
            "type": "stop_market",
            "side": "sell" if side == "buy" else "buy",
            "timeInForce": "GTC",
            "quantity": fmt(qty),
            "triggerPrice": trigger,
            "reduceOnly": True,
            "closePosition": False,
        }
        if position_id:
            order["positionId"] = position_id
        try:
            self.client.place_orders({"orders": [order]})
        except Exception as exc:
            self._note_trigger_reject(asset, exc)
            restored = 0
            # Best-effort restore prior SL so we don't leave the book naked.
            restore_trig = None
            if old_stops:
                restore_trig = (old_stops[0].get("triggerPrice")
                                or old_stops[0].get("price")
                                or prev_stop)
            elif prev_stop is not None:
                restore_trig = prev_stop
            if restore_trig is not None:
                try:
                    restore = dict(order)
                    restore["intentId"] = intent_ulid(
                        self.client.account_id,
                        f"{asset}-sl-restore", int(time.time() * 1000))
                    restore["triggerPrice"] = fmt(Decimal(str(restore_trig)))
                    # Prefer original qty if we snapshotted one.
                    if old_stops and old_stops[0].get("quantity"):
                        restore["quantity"] = str(old_stops[0]["quantity"])
                    self.client.place_orders({"orders": [restore]})
                    restored = 1
                except Exception:
                    restored = 0
            append_event(self.journal, {
                "type": "protection_resize_failed", "semantic_id": sid,
                "asset": asset, "stage": "place_failed",
                "error": str(exc), "restored": restored,
                "cancelled": cancelled})
            self._last_resize_refusal = f"place_failed:{exc}"
            return False

        if bkey:
            self.act_backoff.note_success(bkey)
        append_event(self.journal, {
            "type": "protection_resized", "semantic_id": sid,
            "asset": asset, "quantity": fmt(qty), "trigger": trigger,
            "cancelled": cancelled, "via": "cancel_first",
            **early_detail})
        return True

    def basket_close_allowed(self, semantic_id: str | None = None) -> bool:
        """FIX-6 seam: True when basket close may hit the venue.

        Call before close_position / cancel_all_open in harvest_basket_tp
        (when that module is present). Book-level key when sid is None.
        Kill OFF → always True.
        """
        key = ab.basket_key(semantic_id)
        if not self.act_backoff.allow(key):
            if self.act_backoff.should_journal_deferred(key):
                append_event(self.journal, {
                    **self.act_backoff.deferred_payload(key),
                    "semantic_id": semantic_id,
                    "path": "basket_close"})
            return False
        return True

    def note_basket_close_error(self, exc: BaseException,
                                semantic_id: str | None = None) -> None:
        """FIX-6 seam: arm backoff after a basket close 429."""
        if not ab.is_rate_limited(exc):
            return
        key = ab.basket_key(semantic_id)
        payload = self.act_backoff.note_rate_limit(key)
        # Also cool the book-level key so the next batch waits.
        if semantic_id:
            book = self.act_backoff.note_rate_limit(ab.basket_key(None))
            if book:
                append_event(self.journal, {
                    **book, "semantic_id": semantic_id, "path": "basket_close"})
        if payload:
            append_event(self.journal, {
                **payload, "semantic_id": semantic_id, "path": "basket_close"})

    def note_basket_close_success(self, semantic_id: str | None = None) -> None:
        """FIX-6 seam: clear per-leg backoff after a successful close."""
        self.act_backoff.note_success(ab.basket_key(semantic_id))

    def flatten_all(self, reason: str) -> None:
        for bracket in self.open_brackets():
            asset = bracket["asset"]
            try:
                self.client.cancel_all_open(base=asset)
                self.client.close_position(asset)
            except Exception as exc:
                append_event(self.journal, {
                    "type": "flatten_error", "semantic_id": bracket["semantic_id"],
                    "error": str(exc),
                })
        append_event(self.journal, {"type": "flatten_all", "reason": reason})

    def _err_extra(self, exc: Exception) -> dict:
        """rule_id + raw venue body on reject rows (MFP). Kill via
        PROP_MFP_JOURNAL_FULL_ERROR=0 → legacy string-only."""
        if (str(getattr(self.config, "venue", "propr") or "").lower() != "mfp"
                or not bool(getattr(self.config, "mfp_journal_full_error",
                                    True))):
            return {}
        out: dict[str, Any] = {}
        rid = getattr(exc, "rule_id", None)
        if rid:
            out["rule_id"] = str(rid)
        body = getattr(exc, "raw_body", None)
        if body:
            out["venue_body"] = str(body)[:300]
        return out

    def _reject_geometry_context(self, asset: str, stop) -> dict:
        """Reject rows carry stop + venue mark at reject time."""
        out: dict[str, Any] = {}
        try:
            out["stop"] = float(stop)
        except (TypeError, ValueError):
            pass
        try:
            mark = self.client.mark(asset)
            if mark is not None:
                out["mark_at_reject"] = float(mark)
        except Exception:
            pass
        return out

    def _resize_mark_side_refusal(self, asset: str, side: str,
                                  trigger: str, sid: str) -> bool:
        """True → defer resize (return None upstream). Wrong-side target
        vs live venue/reference mark would 422 exit-direction on MFP or
        market-liquidate underwater on Propr (W1 ns_stock class).
        Kill / dark mark → False (fail-OPEN / legacy)."""
        venue = str(getattr(self.config, "venue", "propr") or "").lower()
        if venue == "mfp":
            if not bool(getattr(self.config, "mfp_resize_mark_guard", True)):
                return False
            try:
                mark = self.client.mark(asset)
                mark_f = float(mark) if mark is not None else None
            except Exception:
                mark_f = None
        else:
            if not bool(getattr(self.config, "propr_resize_mark_guard", True)):
                return False
            mark_f = None
            if callable(self.mark_fn):
                try:
                    m = self.mark_fn(asset)
                    mark_f = float(m) if m is not None else None
                except Exception:
                    mark_f = None
            if mark_f is None and hasattr(self.client, "mark"):
                try:
                    m = self.client.mark(asset)
                    mark_f = float(m) if m is not None else None
                except Exception:
                    mark_f = None
        if mark_f is None or mark_f <= 0:
            return False
        try:
            stop_f = float(trigger)
        except (TypeError, ValueError):
            return False
        bad = ((side == "sell" and stop_f <= mark_f)
               or (side == "buy" and stop_f >= mark_f))
        if not bad:
            return False
        self._last_resize_refusal = (
            f"mark_side:{side} stop {stop_f} vs mark {mark_f}")
        now = time.time()
        last = float(self._resize_markside_log_ts.get(str(asset)) or 0.0)
        if now - last >= 30.0:
            self._resize_markside_log_ts[str(asset)] = now
            append_event(self.journal, {
                "type": "resize_mark_side_defer",
                "semantic_id": sid, "asset": asset, "side": side,
                "venue": venue, "trigger": stop_f, "mark": mark_f})
        return True

    def _note_trigger_reject(self, asset: str, exc: Exception) -> None:
        """Latch per-asset cooloff on trigger-direction / exit-direction."""
        if str(getattr(self.config, "venue", "propr") or "").lower() != "mfp":
            return
        rid = str(getattr(exc, "rule_id", "") or "")
        if rid not in ("trigger-direction", "exit-direction"):
            return
        cd = float(getattr(self.config, "mfp_trigger_reject_cooloff_s", 600.0)
                   or 0.0)
        if cd <= 0:
            return
        self._trigger_cooloff[str(asset)] = time.time() + cd
        append_event(self.journal, {
            "type": "trigger_direction_cooloff_armed",
            "asset": asset, "cooloff_s": cd, "rule_id": rid})

    def _mfp_trigger_preflight(self, asset: str, side: str, stop,
                               sid: str, *, stage: str = "birth"
                               ) -> str | None:
        """Refuse before any order when stop is wrong-side of venue mark
        (fee-bleed class). Dark mark fails open. Kill:
        PROP_MFP_TRIGGER_PREFLIGHT=0."""
        if str(getattr(self.config, "venue", "propr") or "").lower() != "mfp":
            return None
        if not bool(getattr(self.config, "mfp_trigger_preflight", True)):
            return None
        until = float(self._trigger_cooloff.get(str(asset)) or 0.0)
        if time.time() < until:
            append_event(self.journal, {
                "type": "bracket_place_preflight_refuse",
                "semantic_id": sid, "asset": asset, "side": side,
                "stage": stage, "reason": "trigger_direction_cooloff",
                "cooloff_remaining_s": round(until - time.time(), 1)})
            return (f"trigger_direction_cooloff {asset} "
                    f"({int(until - time.time())}s left)")
        try:
            mark = self.client.mark(asset)
            mark_f = float(mark) if mark is not None else None
        except Exception:
            mark_f = None
        if mark_f is None or mark_f <= 0:
            return None
        try:
            stop_f = float(stop)
        except (TypeError, ValueError):
            return None
        bad = ((side == "sell" and stop_f <= mark_f)
               or (side == "buy" and stop_f >= mark_f))
        if bad:
            append_event(self.journal, {
                "type": "bracket_place_preflight_refuse",
                "semantic_id": sid, "asset": asset, "side": side,
                "stage": stage, "reason": "trigger_direction",
                "mark": mark_f, "stop": stop_f})
            return (f"trigger_direction preflight: {side} stop {stop_f} "
                    f"vs mark {mark_f}")
        band_bps = float(getattr(self.config, "mfp_trigger_min_gap_bps",
                                 20.0) or 0.0)
        if band_bps > 0:
            gap_bps = abs(stop_f - mark_f) / mark_f * 10000.0
            if gap_bps < band_bps:
                append_event(self.journal, {
                    "type": "bracket_place_preflight_refuse",
                    "semantic_id": sid, "asset": asset, "side": side,
                    "stage": stage, "reason": "trigger_min_gap",
                    "mark": mark_f, "stop": stop_f,
                    "gap_bps": round(gap_bps, 2),
                    "min_gap_bps": band_bps})
                return (f"trigger_min_gap preflight: {side} stop {stop_f} "
                        f"vs mark {mark_f} gap {gap_bps:.1f}bps "
                        f"< {band_bps:.1f}bps")
        return None

    def _mfp_flattened_realized(self, asset: str, since_ts: float,
                                exc: Exception) -> float:
        """Fee-honest realized after flatten-at-birth reject."""
        if not getattr(exc, "flattened", False):
            return 0.0
        try:
            net = self.client.recent_closed_realized(asset, since_ts)
        except Exception:
            net = None
        if net is None:
            append_event(self.journal, {
                "type": "flatten_fee_observe_failed", "asset": asset})
            return 0.0
        append_event(self.journal, {
            "type": "flatten_fee_booked", "asset": asset,
            "realized_net": round(net, 6)})
        return net
