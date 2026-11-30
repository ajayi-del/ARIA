"""Pins for the 2026-11-24 giveback batch (FOCUS 7h dig + quant/battle
audits):

  Fix 1  drawdown daily floor anchor — eff line = max(static,
         day-start equity − floor + buffer); daily latches expire with
         the firm's 00:00 UTC window; absolute latches stay Governor-only.
  Fix 3  risk_for_signal min-viable deny — remaining-clamped dust risk
         (0 < out < min_viable, clamp-shrunk) → 0.0, never a crumb ticket.
  Fix 4  committed resync — budget.committed snaps to Σ open-bracket
         (risk − released) at boot / post-roll (phantom-committed leak).
  Fix 5  auth circuit breaker — ProprClient counts consecutive
         401/403/5xx/transport failures, resets on any definitive
         non-auth response.
"""

from __future__ import annotations

import time
from decimal import Decimal
from types import SimpleNamespace

import pytest

from prop_harness.brains import drawdown as dd_mod
from prop_harness.brains import eval_profile as ep
from prop_harness.brains.drawdown import DrawdownBrain
from prop_harness.io.propr_client import ProprClient


# ── Fix 1: daily floor anchor ────────────────────────────────────────

class TestFloorAnchor:
    def _brain(self, tmp_path, **kw):
        return DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0,
                             floor_usd=150.0,
                             anchor_path=tmp_path / "floor_anchor.json",
                             **kw)

    def test_anchor_raises_floor_on_green_day(self, tmp_path):
        b = self._brain(tmp_path)
        # Day starts at 5060 (green vs 5000 start) — firm line resets to
        # 4910; ours anchors at 5060 − 150 + 25 = 4935 (buffer inside).
        st, _ = b.update(5060.0)
        assert st.floor_eff == pytest.approx(4935.0)
        assert st.headroom == pytest.approx(125.0)
        # Wick to 4936: headroom 1 — still alive, LOCKED-side.
        st, _ = b.update(4936.0)
        assert st.breached is False
        # At the anchored line: BREACHED — $25 above the firm's 4910.
        st, _ = b.update(4935.0)
        assert st.band == "BREACHED"
        # The static floor would still have thought $86 of headroom.
        assert 4935.0 - 4850.0 == 85.0

    def test_static_floor_wins_on_red_day(self, tmp_path):
        b = self._brain(tmp_path)
        st, _ = b.update(4900.0)   # day start red → anchor below static
        assert st.floor_eff == pytest.approx(4850.0)
        st, _ = b.update(4850.0)
        assert st.band == "BREACHED"

    def test_anchor_disabled_is_legacy(self, tmp_path):
        b = self._brain(tmp_path, anchor_enabled=False)
        st, _ = b.update(5060.0)
        assert st.floor_eff is None
        assert st.headroom == pytest.approx(210.0)

    def test_anchor_persists_across_restarts(self, tmp_path):
        b1 = self._brain(tmp_path)
        b1.update(5060.0)
        b2 = self._brain(tmp_path)   # fresh process, same anchor file
        st, _ = b2.update(5000.0)
        assert st.floor_eff == pytest.approx(4935.0)
        assert st.headroom == pytest.approx(65.0)

    def test_anchor_roll_stamped_once_per_day(self, tmp_path):
        b = self._brain(tmp_path)
        assert b.last_anchor_roll is None
        b.update(5060.0)
        assert b.last_anchor_roll is not None
        b.last_anchor_roll = None
        b.update(5055.0)             # same day — no re-roll
        assert b.last_anchor_roll is None

    def test_daily_latch_expires_with_window(self, tmp_path):
        latch = tmp_path / "algedonic.json"
        latch.write_text(
            '{"band": "LOCKED", "line": "daily", "day": "1999-01-01"}')
        b = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0,
                          latch_path=latch, anchor_path=tmp_path / "fa.json")
        st, _ = b.update(5000.0)
        assert st.band != "LOCKED"   # stale daily latch ignored

    def test_absolute_latch_is_forever(self, tmp_path):
        latch = tmp_path / "algedonic.json"
        latch.write_text(
            '{"band": "BREACHED", "line": "absolute", "day": "1999-01-01"}')
        b = DrawdownBrain(tmp_path / "dd.json", floor_line=4850.0,
                          latch_path=latch, anchor_path=tmp_path / "fa.json")
        st, _ = b.update(6000.0)
        assert st.band == "BREACHED"
        assert st.breached is True


# ── Fix 3: min-viable deny ───────────────────────────────────────────

EVAL = "evaluation"


class TestMinViableDeny:
    def test_clamp_residue_denied(self):
        # remaining is cents — the old crumb miner path.
        assert ep.risk_for_signal(
            EVAL, 9.0, 0.175, 133.0, 30.0, 1.0, 15.0, 150.0) == 0.0

    def test_probe_sized_risk_untouched(self):
        # probe = r_base × mult = $15 with full remaining → passes.
        out = ep.risk_for_signal(EVAL, 6.9, 100.0, 200.0, 30.0, 1.0,
                                 15.0, 150.0)
        assert out == pytest.approx(15.0)

    def test_big_bet_clamps_to_budget_not_dust(self):
        # coh>7 big bet at 70% of remaining $100 = $70 — viable, passes.
        out = ep.risk_for_signal(EVAL, 8.0, 100.0, 200.0, 30.0, 1.0,
                                 15.0, 150.0)
        assert out == pytest.approx(70.0)

    def test_kill_switch_restores_crumbs(self):
        out = ep.risk_for_signal(EVAL, 9.0, 0.175, 133.0, 30.0, 1.0,
                                 15.0, 150.0, min_viable_enabled=False)
        assert out == pytest.approx(0.175)

    def test_zero_remaining_stays_zero(self):
        assert ep.risk_for_signal(
            EVAL, 9.0, 0.0, 200.0, 30.0, 1.0, 15.0, 150.0) == 0.0


# ── Fix 4: committed resync ──────────────────────────────────────────

class TestCommittedResync:
    def _harness(self, tmp_path, committed, enabled=True):
        import json
        from prop_harness.main import Harness
        from prop_harness.brains.budget import BudgetBrain, BudgetState
        reg = tmp_path / "registry.json"
        reg.write_text(json.dumps({"brackets": [
            {"status": "open", "risk_usd": 20.0, "risk_released": 5.0},
            {"status": "closed", "risk_usd": 99.0, "risk_released": 0.0},
            {"status": "open", "risk_usd": 10.0},   # never released
        ]}))
        budget = BudgetBrain(tmp_path / "budget_day.json")
        budget.state = BudgetState(day="2026-11-24", headroom=100.0,
                                   budget=200.0, committed=committed,
                                   realized=0.0, ts=time.time())
        h = SimpleNamespace(
            config=SimpleNamespace(committed_resync_enabled=enabled),
            budget=budget,
            executor=SimpleNamespace(registry_path=reg),
            journal=tmp_path / "events.jsonl")
        return h, budget

    def test_phantom_snaps_to_registry_truth(self, tmp_path):
        from prop_harness.main import Harness
        h, budget = self._harness(tmp_path, committed=49.82)
        Harness._resync_committed(h, "boot")
        # open: max(0, 20−5) + max(0, 10−0) = 25; closed row excluded.
        assert budget.state.committed == pytest.approx(25.0)
        log = (tmp_path / "events.jsonl").read_text()
        assert '"committed_resync"' in log
        assert '"drift":24.82' in log

    def test_in_drift_tolerance_noop(self, tmp_path):
        from prop_harness.main import Harness
        h, budget = self._harness(tmp_path, committed=25.005)
        Harness._resync_committed(h, "budget_roll")
        assert budget.state.committed == pytest.approx(25.005)
        assert not (tmp_path / "events.jsonl").exists()

    def test_kill_switch_preserves_drift(self, tmp_path):
        from prop_harness.main import Harness
        h, budget = self._harness(tmp_path, committed=49.82, enabled=False)
        Harness._resync_committed(h, "boot")
        assert budget.state.committed == pytest.approx(49.82)


# ── Fix 5: auth circuit breaker counter ──────────────────────────────

class _Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class TestAuthBreakerCounter:
    def _client(self, monkeypatch, statuses):
        c = ProprClient(api_key="k", base_url="http://x")
        seq = list(statuses)

        def fake_request(method, url, params=None, json=None, timeout=None):
            st = seq.pop(0)
            if st == "raise":
                import requests
                raise requests.RequestException("boom")
            if st == 500:
                return _Resp(500, None, "err")
            return _Resp(st, {"ok": True})

        monkeypatch.setattr(c._session, "request", fake_request)
        c.account_id = "acct"
        return c

    def test_401_403_5xx_transport_count(self, monkeypatch):
        from prop_harness.io.propr_client import (
            ProprAPIError, ProprUnknownState)
        c = self._client(monkeypatch, [401, 403, 500, "raise"])
        for exc in (ProprAPIError, ProprAPIError,
                    ProprUnknownState, ProprUnknownState):
            with pytest.raises(exc):
                c._get("/health")
        assert c.consecutive_failures == 4

    def test_success_resets(self, monkeypatch):
        from prop_harness.io.propr_client import ProprAPIError
        c = self._client(monkeypatch, [401, 401, 200])
        for _ in range(2):
            with pytest.raises(ProprAPIError):
                c._get("/health")
        assert c.consecutive_failures == 2
        c._get("/health")
        assert c.consecutive_failures == 0

    def test_400_resets_auth_was_fine(self, monkeypatch):
        from prop_harness.io.propr_client import ProprAPIError
        c = self._client(monkeypatch, [403, 400])
        with pytest.raises(ProprAPIError):
            c._get("/health")
        assert c.consecutive_failures == 1
        with pytest.raises(ProprAPIError):
            c._get("/health")
        assert c.consecutive_failures == 0
