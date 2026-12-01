from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from typing import Any

from test_client import FakeResponse, FakeSession
from test_exporter import entry, week
from test_gist_publisher import FakeGistSession
from ucas_schedule.cli import build_parser, resolve_window, run_cli, sanitize_ics_filename
from ucas_schedule.client import ScheduleError, UCASClient, UCASConfig
from ucas_schedule.diff import diff_schedules
from ucas_schedule.exporter import CourseEvent
from ucas_schedule.notifier import dispatch_notifications


class FakeNotifySession:
    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code
        self.posts: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.posts.append((url, kwargs))
        return FakeResponse(status_code=self.status_code)


class NotifierAndCliTests(unittest.TestCase):
    def test_dispatch_notifications_bark_ntfy_webhook(self) -> None:
        old = [CourseEvent("NLP", "王老师", "教一楼107", datetime(2026, 10, 12, 13, 30), datetime(2026, 10, 12, 16, 10))]
        new = [CourseEvent("NLP", "王老师", "教一楼203", datetime(2026, 10, 12, 13, 30), datetime(2026, 10, 12, 16, 10))]
        diff = diff_schedules(old, new)
        session = FakeNotifySession()
        sent = dispatch_notifications(
            diff,
            markdown="# md",
            env={
                "BARK_URL": "https://api.day.app/testkey/",
                "NTFY_URL": "https://ntfy.sh/my-secret-topic",
                "NTFY_TOKEN": "tk_123",
                "WEBHOOK_URL": "https://hooks.example.com/ucas",
            },
            session=session,
        )
        self.assertEqual(sent, ["bark", "ntfy", "webhook"])
        self.assertEqual(session.posts[0][0], "https://api.day.app/testkey")
        self.assertEqual(session.posts[1][0], "https://ntfy.sh/")
        self.assertEqual(session.posts[1][1]["json"]["topic"], "my-secret-topic")
        self.assertEqual(session.posts[2][0], "https://hooks.example.com/ucas")

    def test_resolve_window_rolling_and_override(self) -> None:
        s, e = resolve_window(start_str="", end_str="", today=date(2026, 12, 1))
        self.assertEqual(s, date(2026, 11, 1))
        self.assertEqual(e, date(2027, 5, 30))

    def test_sanitize_ics_filename(self) -> None:
        self.assertEqual(sanitize_ics_filename("abcd1234efgh5678"), "abcd1234efgh5678.ics")
        with self.assertRaises(ScheduleError):
            sanitize_ics_filename("../bad")

    def test_cli_gist_only_and_redacted_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snap_path = root / "schedule.json"
            summary_path = root / "summary.md"
            gh_out = root / "gh_out.txt"
            login = FakeResponse(payload={"STATUS": "0", "result": {"id": "ID1", "sessionId": "S1"}})

            # First run: publish to Secret Gist only (no ICS_SECRET_PATH -> deploy_pages must be false)
            wk1 = week(("20261012", [entry("隐私课程A", "2026-10-12 10:25:00", "2026-10-12 12:00:00", "甲老师", "教一101")]))
            c1 = UCASClient(UCASConfig("u", "p", max_retries=0), session=FakeSession([login, wk1]), sleep_fn=lambda _: None)
            c1.login()
            gist_session = FakeGistSession(FakeResponse(status_code=200, payload={"owner": {"login": "bob"}}))
            parser = build_parser()
            args1 = parser.parse_args(
                [
                    "--start", "2026-10-12",
                    "--end", "2026-10-12",
                    "--site-dir", str(root / "_site"),
                    "--snapshot-out", str(snap_path),
                    "--summary-out", str(summary_path),
                    "--github-output", str(gh_out),
                    "--redact-logs",
                    "--no-notify",
                ]
            )
            env = {"GIST_ID": "a1b2c3d4e5f60718", "GIST_TOKEN": "ghp_test"}
            self.assertEqual(run_cli(args1, env=env, client=c1, gist_session=gist_session), 0)
            out1 = gh_out.read_text(encoding="utf-8")
            self.assertIn("deploy_pages=false", out1)
            self.assertIn("gist_published=true", out1)
            self.assertEqual(len(gist_session.calls), 1)
            self.assertFalse((root / "_site").exists())

            # Second run: room changed, redacted summary hides course name/room
            summary_path2 = root / "summary2.md"
            wk2 = week(("20261012", [entry("隐私课程A", "2026-10-12 10:25:00", "2026-10-12 12:00:00", "甲老师", "教一209")]))
            c2 = UCASClient(UCASConfig("u", "p", max_retries=0), session=FakeSession([login, wk2]), sleep_fn=lambda _: None)
            c2.login()
            args2 = parser.parse_args(
                [
                    "--start", "2026-10-12",
                    "--end", "2026-10-12",
                    "--previous-snapshot", str(snap_path),
                    "--snapshot-out", str(snap_path),
                    "--summary-out", str(summary_path2),
                    "--redact-logs",
                    "--no-notify",
                ]
            )
            self.assertEqual(run_cli(args2, env=env, client=c2, gist_session=gist_session), 0)
            md2 = summary_path2.read_text(encoding="utf-8")
            self.assertIn("变更 `1` 项", md2)
            self.assertNotIn("隐私课程A", md2)
            self.assertNotIn("教一209", md2)

    def test_cli_preserves_history_and_empty_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site_dir = root / "_site"
            snap_path = root / "schedule.json"
            gh_out = root / "gh_output.txt"
            login = FakeResponse(payload={"STATUS": "0", "result": {"id": "ID1", "sessionId": "S1"}})
            parser = build_parser()

            wk_sep = week(("20260908", [entry("历史课", "2026-09-08 08:30:00", "2026-09-08 10:05:00")]))
            wk_nov = week(("20261110", [entry("近期课", "2026-11-10 13:30:00", "2026-11-10 16:10:00")]))
            empty_wk = week(("20260914", []))
            c1 = UCASClient(
                UCASConfig("u", "p", max_retries=0),
                session=FakeSession([login, wk_sep] + [empty_wk] * 8 + [wk_nov]),
                sleep_fn=lambda _: None,
            )
            c1.login()
            args1 = parser.parse_args(
                [
                    "--start", "2026-09-08",
                    "--end", "2026-11-10",
                    "--site-dir", str(site_dir),
                    "--secret-path", "a1b2c3d4e5f6g7h8",
                    "--snapshot-out", str(snap_path),
                    "--no-notify",
                ]
            )
            self.assertEqual(run_cli(args1, env={}, client=c1, today=date(2026, 12, 1)), 0)

            c2 = UCASClient(UCASConfig("u", "p", max_retries=0), session=FakeSession([login, wk_nov]), sleep_fn=lambda _: None)
            c2.login()
            args2 = parser.parse_args(
                [
                    "--start", "2026-11-10",
                    "--end", "2026-11-10",
                    "--site-dir", str(site_dir),
                    "--secret-path", "a1b2c3d4e5f6g7h8",
                    "--previous-snapshot", str(snap_path),
                    "--snapshot-out", str(snap_path),
                    "--github-output", str(gh_out),
                    "--no-notify",
                ]
            )
            self.assertEqual(run_cli(args2, env={}, client=c2, today=date(2026, 12, 1)), 0)
            out2 = gh_out.read_text(encoding="utf-8")
            self.assertIn("event_count=2", out2)
            self.assertIn("preserved_history_count=1", out2)
            self.assertIn("deploy_pages=false", out2)

            c_empty = UCASClient(
                UCASConfig("u", "p", max_retries=0),
                session=FakeSession([login, week(("20261110", []))]),
                sleep_fn=lambda _: None,
            )
            c_empty.login()
            args_empty = parser.parse_args(
                [
                    "--start", "2026-11-10",
                    "--end", "2026-11-10",
                    "--site-dir", str(site_dir),
                    "--secret-path", "a1b2c3d4e5f6g7h8",
                    "--previous-snapshot", str(snap_path),
                    "--no-notify",
                ]
            )
            with self.assertRaisesRegex(ScheduleError, "防清空保护"):
                run_cli(args_empty, env={}, client=c_empty, today=date(2026, 12, 1))

    def test_openssl_state_encryption_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain = root / "schedule.json"
            enc = root / "schedule.json.enc"
            dec = root / "schedule_dec.json"
            sample = json.dumps({"events": [{"name": "示例课程"}]}, ensure_ascii=False)
            plain.write_text(sample, encoding="utf-8")
            env = {"STATE_PASS": "test-passphrase-123456"}
            subprocess.run(
                [
                    "openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-salt",
                    "-in", str(plain), "-out", str(enc), "-pass", "env:STATE_PASS",
                ],
                check=True,
                env=env,
            )
            self.assertNotIn(b"events", enc.read_bytes())
            subprocess.run(
                [
                    "openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "100000",
                    "-in", str(enc), "-out", str(dec), "-pass", "env:STATE_PASS",
                ],
                check=True,
                env=env,
            )
            self.assertEqual(dec.read_text(encoding="utf-8"), sample)


if __name__ == "__main__":
    unittest.main()
