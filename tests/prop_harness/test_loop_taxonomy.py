"""D1 pins: loop_error taxonomy + venue backoff + book_view single-writer.

Live wounds (2026-11-18, three-census-defects-schema.md):
- 403 HTML burst x20-22/seat, 07:43-07:47 Berlin, one undifferentiated
  loop_error row each — no class, no op, no backoff.
- book_view.json.tmp Errno-2: N seats renaming one fixed tmp path.
"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest
import requests

from prop_harness.io.journal import atomic_write_json, read_json
from prop_harness.io.propr_client import ProprAPIError, ProprUnknownState
from prop_harness.main import Harness, LoopBackoff, classify_loop_error


# ── classification ────────────────────────────────────────────────────

class TestClassifyLoopError:
    def test_propr_api_error_statuses(self):
        assert classify_loop_error(
            ProprAPIError(403, None, "<html>403 Forbidden</html>")
        ) == "http_403"
        assert classify_loop_error(
            ProprAPIError(429, None, "rate limited")) == "http_429"
        assert classify_loop_error(
            ProprAPIError(503, None, "down")) == "http_5xx"
        assert classify_loop_error(
            ProprAPIError(400, 1001, "bad request")) == "http_4xx"

    def test_unknown_state_conn_vs_5xx(self):
        conn = ProprUnknownState("connection reset")
        conn.__cause__ = requests.exceptions.ConnectionError("reset")
        assert classify_loop_error(conn) == "conn"
        assert classify_loop_error(
            ProprUnknownState("503 <html>nginx</html>")) == "http_5xx"

    def test_fs_and_unknown(self):
        assert classify_loop_error(
            FileNotFoundError("book_view.json.tmp")) == "fs_local"
        assert classify_loop_error(RuntimeError("bug")) == "unknown"


# ── backoff ───────────────────────────────────────────────────────────

class TestLoopBackoff:
    def test_exponential_then_capped(self):
        b = LoopBackoff()
        now = 1000.0
        delays = [b.note_error("http_403", "equity", now) for _ in range(8)]
        assert delays == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0, 60.0]
        assert b.streak == 8

    def test_venue_ops_only(self):
        b = LoopBackoff()
        assert b.note_error("http_403", "signal_tap", 1000.0) == 0.0
        assert b.streak == 0  # non-venue phase never throttles the venue
        assert b.note_error("fs_local", "reconcile", 1000.0) == 0.0
        assert b.streak == 0  # local FS race must not defer venue polls

    def test_allow_gates_venue_phases_only(self):
        b = LoopBackoff()
        now = 1000.0
        b.note_error("http_403", "reconcile", now)
        assert not b.allow("reconcile", now + 1.0)
        assert not b.allow("equity", now + 1.0)
        assert b.allow("heartbeat", now + 1.0)   # HB must stay fresh
        assert b.allow("signal_tap", now + 1.0)
        assert b.allow("budget", now + 1.0)
        assert b.allow("reconcile", now + 2.1)

    def test_success_resets(self):
        b = LoopBackoff()
        b.note_error("http_403", "equity", 1000.0)
        b.note_success()
        assert b.streak == 0 and b.until == 0.0
        assert b.allow("equity", 1000.5)


# ── atomic_write_json unique tmp ──────────────────────────────────────

class TestAtomicWriteUniqueTmp:
    def test_concurrent_writers_no_errno2(self, tmp_path):
        path = tmp_path / "shared.json"
        errors: list[Exception] = []

        def writer(n: int) -> None:
            try:
                for k in range(200):
                    atomic_write_json(path, {"w": n, "k": k})
            except Exception as exc:  # pragma: no cover - failure path
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(n,))
                   for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        assert isinstance(read_json(path), dict)
        # no orphaned tmp files from any writer
        assert list(tmp_path.glob("*.tmp")) == []


# ── publish_book_view under concurrency ───────────────────────────────

def _fake_harness(tmp_path, account: str) -> Harness:
    h = Harness.__new__(Harness)
    h.config = SimpleNamespace(
        book_view_enabled=True,
        book_view_artifact=tmp_path / "book_view.json")
    h.client = SimpleNamespace(account_id=account)
    h.executor = SimpleNamespace(_registry=lambda: {"brackets": []})
    h._book_view_last = {}
    h.journal = tmp_path / f"journal-{account}.jsonl"
    return h


class TestPublishBookViewSingleWriter:
    def test_concurrent_publishers_both_sleeves_land(self, tmp_path):
        sleeves = [f"seat{i}" for i in range(6)]
        harnesses = [_fake_harness(tmp_path, s) for s in sleeves]
        errors: list[Exception] = []

        def pub(h: Harness) -> None:
            try:
                for _ in range(30):
                    h.publish_book_view()
            except Exception as exc:  # pragma: no cover - failure path
                errors.append(exc)

        threads = [threading.Thread(target=pub, args=(h,))
                   for h in harnesses]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        view = read_json(tmp_path / "book_view.json")
        assert set(view.get("sleeves", {})) == set(sleeves)

    def test_lock_file_is_sidecar_not_artifact(self, tmp_path):
        _fake_harness(tmp_path, "s1").publish_book_view()
        assert (tmp_path / "book_view.json").exists()
        assert (tmp_path / "book_view.json.lock").exists()
        assert list(tmp_path.glob("*.tmp")) == []
