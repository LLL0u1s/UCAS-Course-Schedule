from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import requests

from ucas_schedule.client import ScheduleError, UCASClient, UCASConfig, load_config


class FakeResponse:
    def __init__(self, status_code: int = 200, payload: Any = None, bad_json: bool = False) -> None:
        self.status_code = status_code
        self._payload = payload
        self._bad_json = bad_json

    def json(self) -> Any:
        if self._bad_json:
            raise ValueError("invalid json")
        return self._payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ClientTests(unittest.TestCase):
    def test_load_config_from_env_and_toml(self) -> None:
        cfg = load_config(env={"UCAS_USERNAME": "20260001", "UCAS_PASSWORD": "secret", "UCAS_TIMEOUT_SECONDS": "15"})
        self.assertEqual(cfg.username, "20260001")
        self.assertEqual(cfg.password, "secret")
        self.assertEqual(cfg.timeout_seconds, 15.0)

        with tempfile.TemporaryDirectory() as tmp:
            toml_path = Path(tmp) / "config.toml"
            toml_path.write_text(
                '[account]\nusername = "from_toml"\npassword = "pw"\n[network]\ntimeout_seconds = 12\n',
                encoding="utf-8",
            )
            cfg2 = load_config(toml_path, env={"UCAS_USERNAME": "override"})
            self.assertEqual(cfg2.username, "override")
            self.assertEqual(cfg2.password, "pw")
            self.assertEqual(cfg2.timeout_seconds, 12.0)

        with self.assertRaises(ScheduleError):
            load_config(env={})

    def test_login_and_fetch_week_schedule(self) -> None:
        session = FakeSession(
            [
                FakeResponse(payload={"STATUS": "0", "result": {"id": "U1", "sessionId": "S1"}}),
                FakeResponse(payload={"STATUS": "0", "result": [{"dateStr": "20261005", "schedData": []}]}),
            ]
        )
        client = UCASClient(UCASConfig("20260001", "pw", max_retries=0), session=session, sleep_fn=lambda _: None)
        client.login()
        days = client.fetch_week_schedule("20261005")
        self.assertEqual(len(days), 1)
        self.assertEqual(len(session.calls), 2)
        login_form = parse_qs(session.calls[0][2]["data"])
        self.assertEqual(login_form["phone"], ["20260001"])
        self.assertEqual(login_form["password"], ["pw"])
        week_call = session.calls[1]
        self.assertTrue(week_call[1].endswith("//app/course/get_stu_course_sched_week.action"))
        self.assertEqual(week_call[2]["headers"]["sessionId"], "S1")
        self.assertEqual(parse_qs(week_call[2]["data"])["dateStr"], ["20261005"])

    def test_retries_transient_network_and_5xx(self) -> None:
        sleeps: list[float] = []
        session = FakeSession(
            [
                requests.ConnectionError("reset"),
                FakeResponse(status_code=503),
                FakeResponse(payload={"STATUS": "0", "result": {"id": "U1", "sessionId": "S1"}}),
            ]
        )
        client = UCASClient(UCASConfig("u", "p", max_retries=2), session=session, sleep_fn=sleeps.append)
        client.login()
        self.assertEqual(client.user_id, "U1")
        self.assertEqual(sleeps, [1.0, 2.0])

    def test_login_failure_raises(self) -> None:
        session = FakeSession([FakeResponse(payload={"STATUS": "1", "INFO": "密码错误"})])
        client = UCASClient(UCASConfig("u", "p", max_retries=0), session=session, sleep_fn=lambda _: None)
        with self.assertRaisesRegex(ScheduleError, "密码错误"):
            client.login()


if __name__ == "__main__":
    unittest.main()
