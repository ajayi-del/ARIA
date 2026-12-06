"""Pin for the W1 hyro leverage-cap provision path (2026-12-06).

The NameError at main.py provision_leverage (bare `config` vs
`self.config`) killed the hyro seat at boot on the first W1 deploy —
this smoke test executes the provision loop on the hyro venue so the
cap path can never again ship un-run.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import prop_harness.main as main_mod
from prop_harness.config import PropConfig


def _boot(tmp_path, monkeypatch, venue="hyro", cap="10"):
    monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
    monkeypatch.setenv("PROP_VENUE", venue)
    monkeypatch.setenv("PROP_PROFILE", "evaluation")
    monkeypatch.setenv("PROP_API_KEY", "k")
    monkeypatch.setenv("PROP_API_SECRET", "s")
    monkeypatch.setenv("PROP_MAX_LEVERAGE_CAP", cap)
    monkeypatch.setenv("PROP_OUTBOX_ENABLED", "0")
    monkeypatch.setenv("PROP_HL_PLANE", "0")
    monkeypatch.setenv("PROP_HL_MARKS", "0")
    cfg = PropConfig.from_env()
    assert cfg.max_leverage_cap == float(cap)
    client = MagicMock()
    client.account_id = "acct"
    client.leverage_limits.return_value = {"BTC": 150, "ETH": 150}
    return cfg, client


def test_hyro_provision_caps_at_policy_ceiling(tmp_path, monkeypatch):
    cfg, client = _boot(tmp_path, monkeypatch)
    with patch("prop_harness.io.hyro_client.HyroClient",
               return_value=client), \
         patch.object(main_mod.Harness, "_resync_committed",
                      return_value=None):
        h = main_mod.Harness(cfg)
    h.provision_leverage()
    assert client.set_leverage.called
    for (_asset, lev), _kw in client.set_leverage.call_args_list:
        assert lev <= 10, f"{_asset} provisioned above the 10x policy cap"


def test_non_hyro_venue_uncapped_by_policy(tmp_path, monkeypatch):
    cfg, client = _boot(tmp_path, monkeypatch, venue="mfp")
    with patch("prop_harness.io.mfp_client.MyFundedPerpsClient",
               return_value=client), \
         patch.object(main_mod, "ProprClient", return_value=client), \
         patch.object(main_mod.Harness, "_resync_committed",
                      return_value=None):
        h = main_mod.Harness(cfg)
    h.provision_leverage()
    # Cap branch is hyro-only; MFP provisions venue truth verbatim.
    for (_asset, lev), _kw in client.set_leverage.call_args_list:
        assert isinstance(lev, int)
