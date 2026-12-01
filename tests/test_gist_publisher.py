from __future__ import annotations

import unittest
from typing import Any

from test_client import FakeResponse
from ucas_schedule.client import ScheduleError
from ucas_schedule.gist_publisher import publish_to_gist, sanitize_gist_filename


class FakeGistSession:
    def __init__(self, response: FakeResponse) -> None:
        self._response = response
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def patch(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((url, kwargs))
        return self._response


class GistPublisherTests(unittest.TestCase):
    def test_publish_to_gist_success(self) -> None:
        session = FakeGistSession(FakeResponse(status_code=200, payload={"owner": {"login": "alice"}}))
        raw_url = publish_to_gist(
            "a1b2c3d4e5f60718293a4b5c",
            "ghp_exampletoken",
            "BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n",
            filename="course.ics",
            session=session,
        )
        self.assertEqual(raw_url, "https://gist.githubusercontent.com/alice/a1b2c3d4e5f60718293a4b5c/raw/course.ics")
        self.assertEqual(len(session.calls), 1)
        url, kwargs = session.calls[0]
        self.assertEqual(url, "https://api.github.com/gists/a1b2c3d4e5f60718293a4b5c")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer ghp_exampletoken")
        self.assertIn("course.ics", kwargs["json"]["files"])

    def test_publish_to_gist_validation_and_http_error(self) -> None:
        with self.assertRaises(ScheduleError):
            publish_to_gist("bad/id", "token", "ics")
        with self.assertRaises(ScheduleError):
            publish_to_gist("a1b2c3d4e5f6", "", "ics")
        with self.assertRaises(ScheduleError):
            sanitize_gist_filename("../evil.ics")

        session = FakeGistSession(FakeResponse(status_code=404, payload={"message": "Not Found"}))
        with self.assertRaisesRegex(ScheduleError, "HTTP 404"):
            publish_to_gist("a1b2c3d4e5f60718", "token", "ics", session=session)


if __name__ == "__main__":
    unittest.main()
