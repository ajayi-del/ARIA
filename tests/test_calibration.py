"""tests/test_calibration.py — pins for the journal→state calibration plane."""
import json
import os

from intelligence import calibration as calib


def _close(entry_id, symbol="ETH-USD", outcome="win", pnl=1.0,
           closed_at_ms=1000, coherence=5.0, personality="APEX",
           strategy="momentum_cont", **kw):
    e = {"entry_id": entry_id, "symbol": symbol, "outcome": outcome,
         "pnl_usd": pnl, "pnl_net_usd": pnl, "closed_at_ms": closed_at_ms,
         "coherence_score": coherence, "personality": personality,
         "strategy_tag": strategy}
    e.update(kw)
    return e


def _write_day(d, rows, tmp_path):
    (tmp_path / f"trade_journal_{d}.json").write_text(json.dumps(rows))


class TestShrinkage:
    def test_zero_n_is_pure_prior(self):
        assert calib.shrunk_wr(0, 0) == 0.5

    def test_n_equal_k_is_half_weight(self):
        # 20/20 wins, k=20, prior 0.5 → (20 + 10) / 40 = 0.75
        assert calib.shrunk_wr(20, 20) == 0.75

    def test_large_n_data_speaks(self):
        # (180 + 20×0.5) / 220 = 0.8636 — near raw 0.9, prior mostly drowned
        assert abs(calib.shrunk_wr(180, 200) - 190 / 220) < 1e-9

    def test_prior_clamped(self):
        assert 0.0 <= calib.shrunk_wr(0, 5, prior=9.9) <= 1.0


class TestIterJournalCloses:
    def test_dedupes_rolling_window_overlap(self, tmp_path):
        row = _close("a", closed_at_ms=5000)
        _write_day("2026-12-13", [row], tmp_path)
        _write_day("2026-12-14", [row], tmp_path)  # same close in both files
        from datetime import datetime, timezone
        now = datetime(2026, 12, 14, tzinfo=timezone.utc)
        got = list(calib.iter_journal_closes(tmp_path, days=2, now=now))
        assert len(got) == 1

    def test_filters_phantom_operator_and_nonclosed(self, tmp_path):
        phantom = _close("p", symbol="SPCX-USD", pnl=500.0)          # scale ghost
        operator = _close("o", orphan_close=True,
                          closed_at_ms=1790380800001)                # post-epoch orphan
        rejected = _close("r", outcome="rejected")
        open_row = _close("op", outcome=None)
        real = _close("real", outcome="loss", pnl=-2.0)
        _write_day("2026-12-14", [phantom, operator, rejected, open_row, real],
                   tmp_path)
        from datetime import datetime, timezone
        now = datetime(2026, 12, 14, tzinfo=timezone.utc)
        got = list(calib.iter_journal_closes(tmp_path, days=1, now=now))
        assert [e["entry_id"] for e in got] == ["real"]

    def test_one_bad_file_skips_one_file(self, tmp_path):
        (tmp_path / "trade_journal_2026-12-13.json").write_text("{corrupt")
        _write_day("2026-12-14", [_close("ok")], tmp_path)
        from datetime import datetime, timezone
        now = datetime(2026, 12, 14, tzinfo=timezone.utc)
        got = list(calib.iter_journal_closes(tmp_path, days=2, now=now))
        assert [e["entry_id"] for e in got] == ["ok"]

    def test_dict_with_trades_shape(self, tmp_path):
        (tmp_path / "trade_journal_2026-12-14.json").write_text(
            json.dumps({"trades": [_close("t1")]}))
        from datetime import datetime, timezone
        now = datetime(2026, 12, 14, tzinfo=timezone.utc)
        assert len(list(calib.iter_journal_closes(tmp_path, days=1, now=now))) == 1


class TestComputeCalibration:
    def test_global_and_tables(self):
        rows = [_close("a", outcome="win"), _close("b", outcome="win"),
                _close("c", outcome="loss", personality="FLOW",
                       strategy="cascade_momentum", coherence=2.5)]
        reg = calib.compute_calibration(rows)
        assert reg["global"]["n"] == 3 and reg["global"]["wins"] == 2
        assert abs(reg["global"]["wr"] - 2 / 3) < 1e-9
        assert 0.5 < reg["global"]["shrunk_wr"] < 2 / 3  # shrunk toward prior
        assert reg["by_personality"]["APEX"]["n"] == 2
        assert reg["by_personality"]["FLOW"]["wr"] == 0.0
        # FLOW shrunk toward the GLOBAL shrunk rate (0.5217), landing
        # between its raw 0.0 and the prior — pulled up, not to 0.5
        assert 0.0 < reg["by_personality"]["FLOW"]["shrunk_wr"] < 0.5218
        assert reg["coherence_buckets"]["5-6"]["n"] == 2   # coherence=5.0 default
        assert reg["coherence_buckets"]["2-3"]["wins"] == 0

    def test_empty_records(self):
        reg = calib.compute_calibration([])
        assert reg["global"]["n"] == 0
        assert reg["global"]["wr"] is None
        assert reg["global"]["shrunk_wr"] == 0.5

    def test_mfe_medians_need_min_n(self):
        rows = [_close(f"m{i}", strategy="sweep", mfe_pct=0.01 * i,
                       mae_pct=-0.005 * i) for i in range(1, 6)]
        reg = calib.compute_calibration(rows)
        assert reg["mfe"]["sweep"]["n"] == 5
        assert abs(reg["mfe"]["sweep"]["median_mfe_pct"] - 0.03) < 1e-9
        # one row without mfe fields → below min n → absent
        reg2 = calib.compute_calibration([_close("x", strategy="lonely")])
        assert "lonely" not in reg2["mfe"]


class TestStore:
    def test_missing_file_returns_default(self, tmp_path):
        store = calib.CalibrationStore(tmp_path)
        assert store.register() is None
        assert store.hist_wr() == 0.5

    def test_reads_and_caches(self, tmp_path):
        reg = calib.compute_calibration([_close("a")])
        assert calib.write_calibration(tmp_path, reg) is not None
        store = calib.CalibrationStore(tmp_path)
        assert store.hist_wr() == calib.shrunk_wr(1, 1)
        # corrupt the file → last-good cache survives
        (tmp_path / "calibration.json").write_text("{bad")
        assert store.hist_wr() == calib.shrunk_wr(1, 1)

    def test_corrupt_first_read_fails_open(self, tmp_path):
        (tmp_path / "calibration.json").write_text("[1,2,3]")
        store = calib.CalibrationStore(tmp_path)
        assert store.hist_wr(default=None) is None

    def test_out_of_range_wr_rejected(self, tmp_path):
        (tmp_path / "calibration.json").write_text(json.dumps(
            {"global": {"shrunk_wr": 4.2}}))
        store = calib.CalibrationStore(tmp_path)
        assert store.hist_wr() == 0.5


class TestKillSwitch:
    def test_enabled_default_true(self, monkeypatch):
        monkeypatch.delenv("CALIBRATION_ENABLED", raising=False)
        assert calib.calibration_enabled() is True

    def test_disabled(self, monkeypatch):
        monkeypatch.setenv("CALIBRATION_ENABLED", "false")
        assert calib.calibration_enabled() is False


class TestScanManifest:
    def test_clean_scan_complete(self, tmp_path):
        _write_day("2026-12-14", [_close("a"), _close("b", outcome="loss")],
                   tmp_path)
        rows, m = calib.scan_journal_closes(tmp_path)
        assert m["complete"] == 1 and m["rows_emitted"] == 2
        assert m["files_expected"] == m["files_read"] == 1
        assert m["files_failed"] == m["conflicts"] == 0

    def test_corrupt_file_marks_incomplete(self, tmp_path):
        (tmp_path / "trade_journal_2026-12-13.json").write_text("{corrupt")
        _write_day("2026-12-14", [_close("ok")], tmp_path)
        rows, m = calib.scan_journal_closes(tmp_path)
        assert [e["entry_id"] for e in rows] == ["ok"]  # rows still usable
        assert m["complete"] == 0 and m["files_failed"] == 1

    def test_conflicting_duplicate_fails_publish(self, tmp_path):
        a = _close("x", outcome="win")
        b = _close("x", outcome="loss")          # same key, new verdict
        _write_day("2026-12-13", [a], tmp_path)
        _write_day("2026-12-14", [b], tmp_path)
        rows, m = calib.scan_journal_closes(tmp_path)
        assert m["conflicts"] == 1 and m["complete"] == 0

    def test_missing_key_parts_counted_ambiguous(self, tmp_path):
        row = _close("amb")
        del row["closed_at_ms"]
        _write_day("2026-12-14", [row], tmp_path)
        rows, m = calib.scan_journal_closes(tmp_path)
        assert m["ambiguous_keys"] == 1 and m["rows_emitted"] == 1
        # two same-fingerprint rows still dedupe, never double-count
        _write_day("2026-12-13", [dict(row)], tmp_path)
        rows2, m2 = calib.scan_journal_closes(tmp_path)
        assert m2["rows_emitted"] == 1 and m2["dupes_skipped"] == 1

    def test_ts_normalization_dedupes_string_and_int(self, tmp_path):
        a = _close("t", closed_at_ms=1000)
        b = _close("t", closed_at_ms="1000")
        _write_day("2026-12-13", [a], tmp_path)
        _write_day("2026-12-14", [b], tmp_path)
        rows, m = calib.scan_journal_closes(tmp_path)
        assert m["rows_emitted"] == 1 and m["dupes_skipped"] == 1


class TestFreshnessSLO:
    def _register_at(self, ts_iso):
        return {"generated_at": ts_iso,
                "global": {"n": 1, "wins": 1, "shrunk_wr": 0.6}}

    def test_fresh_register_served(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CALIBRATION_MAX_AGE_S", "7200")
        from datetime import datetime, timezone
        reg = self._register_at(
            datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        (tmp_path / "calibration.json").write_text(json.dumps(reg))
        assert calib.CalibrationStore(tmp_path).hist_wr() == 0.6

    def test_stale_register_falls_back(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CALIBRATION_MAX_AGE_S", "7200")
        (tmp_path / "calibration.json").write_text(json.dumps(
            self._register_at("2020-01-01T00:00:00Z")))
        assert calib.CalibrationStore(tmp_path).hist_wr() == 0.5

    def test_age_check_disabled_by_zero(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CALIBRATION_MAX_AGE_S", "0")
        (tmp_path / "calibration.json").write_text(json.dumps(
            self._register_at("2020-01-01T00:00:00Z")))
        assert calib.CalibrationStore(tmp_path).hist_wr() == 0.6

    def test_missing_generated_at_is_stale(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CALIBRATION_MAX_AGE_S", "7200")
        (tmp_path / "calibration.json").write_text(json.dumps(
            {"global": {"shrunk_wr": 0.6}}))
        assert calib.CalibrationStore(tmp_path).hist_wr() == 0.5


class TestWriteHardening:
    def test_nan_refused_and_no_temp_leak(self, tmp_path):
        reg = calib.compute_calibration([_close("a")])
        reg["global"]["shrunk_wr"] = float("nan")
        assert calib.write_calibration(tmp_path, reg) is None
        assert not (tmp_path / "calibration.json").exists()
        assert [p for p in tmp_path.iterdir()
                if p.name.startswith(".calibration_")] == []

    def test_inf_pnl_r_ignored(self):
        reg = calib.compute_calibration([_close("a", pnl_r=float("inf"))])
        assert reg["by_personality"]["APEX"]["avg_pnl_r"] is None

    def test_same_mtime_replacement_reloads(self, tmp_path):
        p = tmp_path / "calibration.json"
        reg1 = calib.compute_calibration([_close("a")])
        assert calib.write_calibration(tmp_path, reg1) is not None
        store = calib.CalibrationStore(tmp_path)
        assert store.register()["global"]["n"] == 1
        # same mtime_ns, different content+size → must reload (F08)
        st = p.stat()
        reg2 = calib.compute_calibration([_close("a"), _close("b")])
        p.write_text(json.dumps(reg2))
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        assert store.register()["global"]["n"] == 2
