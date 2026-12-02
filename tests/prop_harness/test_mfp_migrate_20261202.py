"""Unit pins for the 2026-12-02 10k MFP formation & Propr→MFP symbol migration."""

import pytest

from prop_harness.brains import eval_profile as ep
from prop_harness.families import family_of
from prop_harness.io.mfp_client import (
    ASSET_TO_MARKET,
    LEVERAGE,
    MARKET_TO_ASSET,
    _asset_class,
    market_id_for,
)
from prop_harness.io.signal_tap import REFUSE_SYMBOLS, SYMBOL_MAP


class TestMfpMigratedMappings:
    def test_signal_tap_fixes(self):
        assert SYMBOL_MAP["SPCX-USD"] == "xyz:SPCX"
        assert SYMBOL_MAP["SAMSUNG-USD"] == "xyz:SAMSUNG"
        assert SYMBOL_MAP["SKHX-USD"] == "xyz:SKHYNIX"
        assert SYMBOL_MAP["WIF-USD"] == "WIF"
        assert "WIF-USD" not in REFUSE_SYMBOLS

    @pytest.mark.parametrize(
        ("asset", "expected_mid", "expected_cls"),
        [
            ("xyz:SPCX", "binance|SPCXUSDT", "stock"),
            ("xyz:SOXL", "binance|SOXLUSDT", "stock"),
            ("xyz:SAMSUNG", "binance|SAMSUNGUSDT", "stock"),
            ("xyz:SKHYNIX", "binance|SKHYNIXUSDT", "stock"),
            ("xyz:JP225", "hyperliquid|xyz:JP225", "index"),
            ("xyz:GOLD", "binance|XAUUSDT", "commodity"),
            ("xyz:SILVER", "binance|XAGUSDT", "commodity"),
            ("xyz:COPPER", "binance|COPPERUSDT", "commodity"),
            ("xyz:PLATINUM", "binance|XPTUSDT", "commodity"),
            ("xyz:PALLADIUM", "binance|XPDUSDT", "commodity"),
            ("xyz:CL", "binance|CLUSDT", "commodity"),
            ("xyz:BRENTOIL", "hyperliquid|xyz:BRENTOIL", "commodity"),
            ("xyz:NATGAS", "binance|NATGASUSDT", "commodity"),
            ("xyz:EUR", "veranta|EURUSD", "fx"),
            ("xyz:GBP", "veranta|GBPUSD", "fx"),
            ("WIF", "binance|WIFUSDT", "crypto"),
        ],
    )
    def test_verified_live_markets(self, asset: str, expected_mid: str, expected_cls: str):
        assert ASSET_TO_MARKET[asset] == expected_mid
        assert market_id_for(asset) == expected_mid
        assert MARKET_TO_ASSET[expected_mid] == asset
        assert _asset_class(asset) == expected_cls
        assert expected_cls in LEVERAGE

    def test_legacy_aliases_translate_without_breaking_reverse_map(self):
        assert market_id_for("xyz:SMSN") == "binance|SAMSUNGUSDT"
        assert market_id_for("xyz:SKHX") == "binance|SKHYNIXUSDT"
        assert MARKET_TO_ASSET["binance|SAMSUNGUSDT"] == "xyz:SAMSUNG"
        assert MARKET_TO_ASSET["binance|SKHYNIXUSDT"] == "xyz:SKHYNIX"

    @pytest.mark.parametrize("unmapped", ["xyz:SP500", "xyz:JPY", "xyz:CBRS"])
    def test_deliberately_unmapped_hard_refuses(self, unmapped: str):
        with pytest.raises(KeyError):
            market_id_for(unmapped)

    def test_families_cover_migrated_assets(self):
        assert family_of("xyz:SPCX") == "equity_other"
        assert family_of("xyz:SAMSUNG") == "equity_semis"
        assert family_of("xyz:SKHYNIX") == "equity_semis"
        assert family_of("WIF") == "meme"
        assert family_of("xyz:GOLD") == "metal"
        assert family_of("xyz:PLATINUM") == "metal"
        assert family_of("xyz:PALLADIUM") == "metal"


class TestFormationMetalsAndSeats:
    def test_5k_metals_ownership_at_coh_2_8(self):
        fmap = ep.parse_symbol_min_coh_map(
            "XAUT:2.8,GOLD:2.8,COPPER:2.8,PLATINUM:2.8,PALLADIUM:2.8,SILVER:99.0"
        )
        for metal in ("xyz:GOLD", "xyz:COPPER", "xyz:PLATINUM", "xyz:PALLADIUM"):
            assert ep.symbol_min_coh_fire_verdict(2.8, metal, metal, floor_map=fmap) == (None, 2.8)
            assert ep.tradfi_min_coh_fire_verdict(2.8, metal, enabled=True, min_coh=2.7) is None
            reason, floor = ep.symbol_min_coh_fire_verdict(2.79, metal, metal, floor_map=fmap)
            assert reason == ep.SYMBOL_MIN_COH_FIRE_STANDDOWN
            assert floor == pytest.approx(2.8)
        reason, floor = ep.symbol_min_coh_fire_verdict(9.0, "xyz:SILVER", "SILVER-USD", floor_map=fmap)
        assert reason == ep.SYMBOL_MIN_COH_FIRE_STANDDOWN
        assert floor == pytest.approx(99.0)

    def test_10k_excludes_metals_and_admits_tradfi_at_2_7(self):
        fmap = ep.parse_symbol_min_coh_map(
            "XAUT:99.0,GOLD:99.0,COPPER:99.0,PLATINUM:99.0,PALLADIUM:99.0,SILVER:99.0,ORCL:99.0"
        )
        for metal in ("xyz:GOLD", "xyz:COPPER", "xyz:PLATINUM", "xyz:PALLADIUM", "xyz:SILVER"):
            reason, _ = ep.symbol_min_coh_fire_verdict(9.0, metal, metal, floor_map=fmap)
            assert reason == ep.SYMBOL_MIN_COH_FIRE_STANDDOWN
        for sym in ("xyz:SPCX", "xyz:SAMSUNG", "xyz:SKHYNIX", "xyz:CL", "xyz:EUR"):
            assert ep.symbol_min_coh_fire_verdict(2.7, sym, sym, floor_map=fmap) == (None, None)
            assert ep.tradfi_min_coh_fire_verdict(2.7, sym, enabled=True, min_coh=2.7) is None
        assert ep.crypto_min_coh_fire_verdict(7.5, "WIF", enabled=True, min_coh=7.5) is None
        assert ep.crypto_min_coh_fire_verdict(
            7.4, "WIF", enabled=True, min_coh=7.5
        ) == ep.CRYPTO_MIN_COH_FIRE_STANDDOWN


class TestCrossAgentCyberneticInvariants:
    def test_c_to_a_5k_families_partition_admits_crypto_and_metals_blocks_nonmetal_xyz(
            self, tmp_path):
        import json
        import time
        from prop_harness.io.signal_tap import SignalTap

        fams_5k = frozenset({
            "ai", "defi", "exchange", "l1_alt", "large_alt",
            "majors", "meme", "privacy", "metal",
        })
        now_ms = int(time.time() * 1000)
        outbox = tmp_path / "outbox.jsonl"
        rows = [
            {"id": "sig_wif", "symbol": "WIF-USD", "side": "long",
             "entry_ref": 0.137, "stop_price": 0.130, "ts_ms": now_ms, "coherence": 7.8},
            {"id": "sig_gold", "symbol": "XAUT-USD", "side": "long",
             "entry_ref": 3590.0, "stop_price": 3550.0, "ts_ms": now_ms, "coherence": 2.85},
            {"id": "sig_pt", "symbol": "PLATINUM-USD", "side": "long",
             "entry_ref": 1300.0, "stop_price": 1270.0, "ts_ms": now_ms, "coherence": 2.9},
            {"id": "sig_pltr", "symbol": "PLTR-USD", "side": "long",
             "entry_ref": 120.0, "stop_price": 115.0, "ts_ms": now_ms, "coherence": 3.2},
            {"id": "sig_spcx", "symbol": "SPCX-USD", "side": "long",
             "entry_ref": 136.7, "stop_price": 132.0, "ts_ms": now_ms, "coherence": 3.5},
        ]
        chunk = "\n".join(json.dumps(r) for r in rows) + "\n"
        tap = SignalTap(
            tmp_path / "cursor.json",
            asset_class="all",
            families=fams_5k,
            capital_surplus_enabled=True,
        )
        sigs, evs = tap.consume(len(chunk.encode("utf-8")), chunk, now_ms=now_ms)
        got_assets = [s["asset"] for s in sigs]
        assert got_assets == ["WIF", "xyz:GOLD", "xyz:PLATINUM"]
        filtered = {e["symbol"]: e["reason"] for e in evs if e.get("type") == "tap_filtered"}
        assert filtered["PLTR-USD"] == "family_subset"
        assert filtered["SPCX-USD"] == "family_subset"

    def test_c_to_b_w3_w4_w5_compatible_with_migrated_symbols_and_10k(self, monkeypatch, tmp_path):
        from prop_harness.brains import post_loss_cooloff as plc
        from prop_harness.config import PropConfig

        # W3: sub-$1 WIF rebases honestly (>5bps move rebases instead of masked by 1.0 floor)
        bracket = {
            "asset": "WIF",
            "side": "buy",
            "entry_ref": "0.1367",
            "stop_price": "0.1300",
            "current_stop": "0.1300",
            "quantity": "500",
        }
        old = ep.rebase_entry_from_venue(
            bracket, {"entryPrice": "0.1371"}, rel_tol_scale_invariant=True)
        assert old == "0.1367"
        assert bracket["entry_ref"] == "0.1371"

        # W4: cross-side cooloff normalizes xyz: prefix for migrated SPCX without polluting GOLD
        latches = {}
        plc.arm_latch(latches, asset="xyz:SPCX", side="buy", realized_pnl=-15.0, now=1000.0)
        reason_opp, detail = plc.cooloff_verdict(
            True, latches, "xyz:SPCX", "sell", 1100.0, asset_ttl_s=900.0)
        assert reason_opp == plc.COOLOFF_BLOCK
        assert detail["scope"] == "asset_cross_side"
        assert plc.cooloff_verdict(True, latches, "xyz:GOLD", "sell", 1100.0, asset_ttl_s=900.0)[0] is None

        # W2/W5 defaults when inherited via PropConfig.from_env on mfp_10k
        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        monkeypatch.setenv("PROP_VENUE", "mfp")
        monkeypatch.setenv("PROP_MFP_TP_RUNGS", "1")
        monkeypatch.delenv("PROP_LIVE_PEAK_LOCK_RESIDUAL_FLOOR", raising=False)
        monkeypatch.delenv("PROP_MFP_OFFENSE_PARTIAL_SINGLE_RUNG", raising=False)
        cfg = PropConfig.from_env()
        assert cfg.live_peak_lock_residual_floor is True
        assert cfg.mfp_offense_partial_single_rung_enabled is True
        assert cfg.mfp_tp_rungs == 1
        assert cfg.post_loss_cooloff_asset_ttl_s == pytest.approx(900.0)


class TestMfpTapMarketPreFilter:
    @pytest.mark.parametrize(
        "unmapped_symbol",
        [
            "LITE-USD", "CBRS-USD", "ANT-USD", "ARM-USD", "ASML-USD",
            "NFLX-USD", "SMCI-USD", "ALUMINIUM-USD", "PAXG-USD",
            "JPY-USD", "HOOD-USD",
        ],
    )
    def test_unmapped_symbol_map_entries_fail_closed_in_is_supported_asset(
            self, unmapped_symbol: str):
        from prop_harness.io.mfp_client import is_supported_asset

        if unmapped_symbol == "HOOD-USD":
            assert is_supported_asset(SYMBOL_MAP[unmapped_symbol]) is True
        else:
            assert is_supported_asset(SYMBOL_MAP[unmapped_symbol]) is False

    def test_tap_prefilter_blocks_80plus_unmapped_without_loop_error(self, tmp_path):
        import json
        import time
        from prop_harness.io.mfp_client import is_supported_asset
        from prop_harness.io.signal_tap import SignalTap

        unmapped_syms = [
            sym for sym, asset in SYMBOL_MAP.items()
            if not is_supported_asset(asset)
        ]
        # Census check: all Propr-only SYMBOL_MAP assets (~83) are pre-filtered.
        assert len(unmapped_syms) >= 75
        for expected in (
            "LITE-USD", "CBRS-USD", "ANT-USD", "ARM-USD", "ASML-USD",
            "NFLX-USD", "SMCI-USD", "ALUMINIUM-USD", "PAXG-USD",
        ):
            assert expected in unmapped_syms

        now_ms = int(time.time() * 1000)
        rows = [
            {"id": f"sig_{i}", "symbol": sym, "side": "buy",
             "entry_ref": 100.0, "stop_price": 95.0, "ts_ms": now_ms, "coherence": 4.0}
            for i, sym in enumerate(
                ["LITE-USD", "CBRS-USD", "ANT-USD", "ARM-USD", "ASML-USD",
                 "NFLX-USD", "SMCI-USD", "ALUMINIUM-USD", "PAXG-USD",
                 "SPCX-USD", "WIF-USD", "XAUT-USD"]
            )
        ]
        chunk = "\n".join(json.dumps(r) for r in rows) + "\n"
        tap = SignalTap(
            tmp_path / "cursor.json",
            asset_class="all",
            supported_asset_fn=is_supported_asset,
        )
        sigs, evs = tap.consume(len(chunk.encode("utf-8")), chunk, now_ms=now_ms)
        assert [s["asset"] for s in sigs] == ["xyz:SPCX", "WIF", "xyz:GOLD"]
        filtered = {
            e["symbol"]: e["reason"]
            for e in evs if e.get("type") == "tap_filtered"
        }
        for sym in (
            "LITE-USD", "CBRS-USD", "ANT-USD", "ARM-USD", "ASML-USD",
            "NFLX-USD", "SMCI-USD", "ALUMINIUM-USD", "PAXG-USD",
        ):
            assert filtered[sym] == "no_mfp_market"
        assert len(tap._pending) == 3

    def test_config_and_propr_vs_mfp_kill_switch(self, monkeypatch, tmp_path):
        from prop_harness.config import PropConfig
        from prop_harness.io.mfp_client import is_supported_asset
        from prop_harness.io.signal_tap import SignalTap

        monkeypatch.setenv("PROP_STATE_ROOT", str(tmp_path))
        monkeypatch.delenv("PROP_TAP_MFP_MARKET_FILTER", raising=False)
        cfg_default = PropConfig.from_env()
        assert cfg_default.tap_mfp_market_filter_enabled is True

        monkeypatch.setenv("PROP_TAP_MFP_MARKET_FILTER", "0")
        cfg_off = PropConfig.from_env()
        assert cfg_off.tap_mfp_market_filter_enabled is False

        # Legacy/Propr (supported_asset_fn=None) leaves SMCI/ALUMINIUM/PAXG in signals.
        now_ms = 1_700_000_000_000
        import json
        chunk = "\n".join(json.dumps({
            "id": f"p_{s}", "symbol": s, "side": "buy",
            "entry_ref": 100.0, "stop_price": 95.0, "ts_ms": now_ms,
        }) for s in ("SMCI-USD", "ALUMINIUM-USD", "PAXG-USD")) + "\n"
        tap_legacy = SignalTap(tmp_path / "c2.json", supported_asset_fn=None)
        sigs_legacy, evs_legacy = tap_legacy.consume(
            len(chunk.encode("utf-8")), chunk, now_ms=now_ms)
        assert [s["asset"] for s in sigs_legacy] == [
            "xyz:SMCI", "xyz:ALUMINIUM", "PAXG",
        ]
        assert not any(e.get("reason") == "no_mfp_market" for e in evs_legacy)

        # Harness boot wiring check via PropHarness.tap constructor contract
        tap_mfp = SignalTap(tmp_path / "c3.json", supported_asset_fn=is_supported_asset)
        sigs_mfp, evs_mfp = tap_mfp.consume(
            len(chunk.encode("utf-8")), chunk, now_ms=now_ms)
        assert sigs_mfp == []
        assert all(e.get("reason") == "no_mfp_market" for e in evs_mfp)

    def test_harness_boot_wires_mfp_filter_only_when_mfp_and_enabled(
            self, monkeypatch, tmp_path):
        from unittest.mock import MagicMock, patch
        import prop_harness.main as main_mod
        from prop_harness.config import PropConfig
        from prop_harness.io.mfp_client import is_supported_asset

        def _boot_tap(venue: str, filter_on: bool):
            d = tmp_path / f"{venue}_{filter_on}"
            d.mkdir(parents=True, exist_ok=True)
            monkeypatch.setenv("PROP_STATE_ROOT", str(d))
            monkeypatch.setenv("PROP_VENUE", venue)
            monkeypatch.setenv("PROP_API_KEY", "test_key")
            monkeypatch.setenv("PROP_OUTBOX_ENABLED", "1")
            monkeypatch.setenv("PROP_TAP_MFP_MARKET_FILTER", "1" if filter_on else "0")
            monkeypatch.setenv("PROP_HL_PLANE", "0")
            monkeypatch.setenv("PROP_HL_MARKS", "0")
            cfg = PropConfig.from_env()
            mock_client = MagicMock()
            with patch("prop_harness.io.mfp_client.MyFundedPerpsClient", return_value=mock_client), \
                 patch.object(main_mod, "ProprClient", return_value=mock_client), \
                 patch.object(main_mod.Harness, "_resync_committed", return_value=None):
                h = main_mod.Harness(cfg)
            return h.tap

        assert _boot_tap("mfp", True).supported_asset_fn is is_supported_asset
        assert _boot_tap("mfp", False).supported_asset_fn is None
        assert _boot_tap("propr", True).supported_asset_fn is None



