"""Pins: HL1 cascade sensor (2026-11-20, Governor ship order).

z-score x OI-delta cascade detector — neutral telemetry only. HL2 veto
actuation gated on the 48h bake; HL4 real liq prints = Phase 2.
"""

from __future__ import annotations

from types import SimpleNamespace

from prop_harness.brains import hl_cascade as hlc
from prop_harness.config import PropConfig
from prop_harness.main import Harness


def _hist(prices, dt=30.0, t0=1_000.0):
    return [(t0 + i * dt, p) for i, p in enumerate(prices)]


def _cascade_legs():
    """Flat tape then a hard down-move; OI flat then collapsing."""
    marks = _hist([100.0] * 20 + [98.0])          # -2% on the last leg
    ois = _hist([1000.0] * 10 + [970.0])          # -3% over the window
    return marks, ois


class TestCascadeScore:
    def test_thin_history_abstains(self):
        assert hlc.cascade_score(_hist([1.0] * 5), _hist([1.0] * 5)) is None
        marks, _ = _cascade_legs()
        assert hlc.cascade_score(marks, []) is None

    def test_down_cascade_scores_hot(self):
        marks, ois = _cascade_legs()
        row = hlc.cascade_score(marks, ois)
        assert row is not None and row["active"] is True
        assert row["dir"] == -1
        assert row["score"] == 1.0   # both legs saturated
        assert row["z"] < -4 and row["oi_chg"] < -0.02

    def test_oi_rising_is_trend_not_cascade(self):
        marks, _ = _cascade_legs()
        ois = _hist([1000.0] * 10 + [1040.0])     # OI builds into the move
        row = hlc.cascade_score(marks, ois)
        assert row is not None
        assert row["active"] is False and row["score"] == 0.0

    def test_small_move_below_z_floor_inactive(self):
        # Period-3 wiggle (period must not divide the 10-poll window, else
        # windowed moves cancel to a flat zero-variance tape) then a
        # same-order -0.1% leg: z well under the 2.0 floor.
        amp = [0.001, -0.0005, -0.0005]
        px = [100.0 * (1 + amp[i % 3]) for i in range(20)]
        px.append(px[-1] * 0.999)
        ois = _hist([1000.0] * 10 + [980.0])
        row = hlc.cascade_score(_hist(px), ois)
        assert row is not None and row["active"] is False
        assert row["score"] == 0.0

    def test_up_cascade_dir_positive(self):
        marks = _hist([100.0] * 20 + [102.5])
        ois = _hist([1000.0] * 10 + [975.0])
        row = hlc.cascade_score(marks, ois)
        assert row["dir"] == 1 and row["active"] is True


class TestVetoAbortChecks:
    ROW_DOWN = {"score": 0.9, "active": True, "dir": -1,
                "z": -5.0, "oi_chg": -0.03}
    ROW_UP = {"score": 0.9, "active": True, "dir": 1,
              "z": 5.0, "oi_chg": -0.03}

    def test_down_cascade_vetoes_buys_only(self):
        assert hlc.veto_check(self.ROW_DOWN, "buy") is not None
        assert hlc.veto_check(self.ROW_DOWN, "sell") is None
        assert hlc.veto_check(self.ROW_UP, "sell") is not None
        assert hlc.veto_check(self.ROW_UP, "buy") is None

    def test_threshold_and_inactive(self):
        assert hlc.veto_check(self.ROW_DOWN, "buy", threshold=0.95) is None
        dead = {**self.ROW_DOWN, "active": False}
        assert hlc.veto_check(dead, "buy") is None
        assert hlc.veto_check(None, "buy") is None

    def test_abort_maps_position_side(self):
        assert hlc.abort_check(self.ROW_DOWN, "buy") is not None
        assert hlc.abort_check(self.ROW_DOWN, "long") is not None
        assert hlc.abort_check(self.ROW_DOWN, "sell") is None
        assert hlc.abort_check(self.ROW_UP, "short") is not None
        assert hlc.abort_check(None, "buy") is None


class TestRegisters:
    def test_asset_lookup_bare_and_prefixed(self):
        scores = {"BTC": {"score": 0.5}, "GOLD": {"score": 0.3}}
        assert hlc.asset_lookup(scores, "BTC")["score"] == 0.5
        assert hlc.asset_lookup(scores, "xyz:GOLD")["score"] == 0.3
        assert hlc.asset_lookup(scores, "DOGE") is None
        assert hlc.asset_lookup(None, "BTC") is None

    def test_hot_list_sorted_and_floored(self):
        scores = {
            "A": {"score": 0.9, "active": True, "dir": -1, "z": -5,
                  "oi_chg": -0.03},
            "B": {"score": 0.1, "active": True, "dir": 1, "z": 2.5,
                  "oi_chg": -0.005},
            "C": {"score": 0.6, "active": True, "dir": 1, "z": 3.5,
                  "oi_chg": -0.02},
            "D": {"score": 0.0, "active": False, "dir": 1, "z": 0.5,
                  "oi_chg": 0.01},
        }
        hot = hlc.hot_list(scores, min_score=0.25)
        assert [r["asset"] for r in hot] == ["A", "C"]
        assert hlc.hot_list(None) == []


class _PlaneStub:
    def __init__(self, marks, ois):
        self._m, self._o = marks, ois

    def oi_symbols(self):
        return list(self._m)

    def history(self, sym):
        return self._m[sym]

    def oi_history(self, sym):
        return self._o[sym]

    def funding(self, sym):
        return {"funding": 0.0001, "open_interest": self._o[sym][-1][1]}


class TestWiring:
    def _cfg(self, tmp_path, **over):
        knobs = dict(enabled=True, state_root=tmp_path)
        knobs.update(over)
        return PropConfig(**knobs)

    def test_refresh_fills_cache_with_funding(self, tmp_path):
        marks, ois = _cascade_legs()
        stub = _PlaneStub({"BTC": marks}, {"BTC": ois})
        fake = SimpleNamespace(config=self._cfg(tmp_path),
                               hl_plane=stub, _hl_scores={})
        Harness._hl_cascade_refresh(fake)
        row = fake._hl_scores["BTC"]
        assert row["active"] is True and row["funding"] == 0.0001

    def test_refresh_fault_keeps_last_cache(self, tmp_path):
        class _Boom:
            def oi_symbols(self):
                raise RuntimeError("plane on fire")
        fake = SimpleNamespace(config=self._cfg(tmp_path),
                               hl_plane=_Boom(),
                               _hl_scores={"BTC": {"score": 0.5}})
        Harness._hl_cascade_refresh(fake)
        assert fake._hl_scores["BTC"]["score"] == 0.5

    def test_hb_register_none_when_plane_dead(self, tmp_path):
        fake = SimpleNamespace(config=self._cfg(tmp_path), hl_plane=None)
        assert Harness._hl_cascade_register(fake, 1000.0) is None

    def test_hb_register_hot_rows(self, tmp_path):
        marks, ois = _cascade_legs()
        stub = _PlaneStub({"BTC": marks}, {"BTC": ois})
        fake = SimpleNamespace(config=self._cfg(tmp_path), hl_plane=stub,
                               _hl_scores={}, _hl_plane_ts=990.0)
        fake._hl_cascade_scores = lambda: fake._hl_scores
        Harness._hl_cascade_refresh(fake)
        reg = Harness._hl_cascade_register(fake, 1000.0)
        assert reg["n_scored"] == 1 and reg["age_s"] == 10.0
        assert reg["hot"][0]["asset"] == "BTC"

    def test_config_defaults_and_kill(self):
        cfg = PropConfig(enabled=True)
        assert cfg.hl_cascade_enabled is True
        assert cfg.hl_cascade_veto_score == 0.75
        assert cfg.hl_cascade_window_n == 10
