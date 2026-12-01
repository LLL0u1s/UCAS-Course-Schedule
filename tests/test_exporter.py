from __future__ import annotations

import unittest
from datetime import date, datetime, timezone

from test_client import FakeResponse, FakeSession
from ucas_schedule.client import ScheduleError, UCASClient, UCASConfig
from ucas_schedule.exporter import (
    CourseEvent,
    events_from_snapshot,
    events_to_snapshot,
    fetch_courses,
    merge_courses,
    merge_with_history,
    render_ics,
)


def entry(name: str, begin: str, end: str, teacher: str = "甲", room: str = "教一楼101") -> dict[str, str]:
    return {
        "courseName": name,
        "teacherName": teacher,
        "classroomName": room,
        "classBeginTime": begin,
        "classEndTime": end,
    }


def week(*days: tuple[str, list[dict[str, str]]]) -> FakeResponse:
    return FakeResponse(
        payload={"STATUS": "0", "result": [{"dateStr": day, "schedData": items} for day, items in days]}
    )


class ExporterTests(unittest.TestCase):
    def _client(self, responses: list[FakeResponse]) -> tuple[UCASClient, FakeSession]:
        login = FakeResponse(payload={"STATUS": "0", "result": {"id": "ID1", "sessionId": "SESS1"}})
        session = FakeSession([login, *responses])
        client = UCASClient(UCASConfig("u", "p", max_retries=0), session=session, sleep_fn=lambda _: None)
        client.login()
        return client, session

    def test_fetch_courses_inclusive_filter(self) -> None:
        client, _ = self._client(
            [
                week(
                    ("20261005", [entry("早课", "2026-10-05 08:30:00", "2026-10-05 10:00:00")]),
                    ("20261007", [entry("范围内", "2026-10-07 08:30:00", "2026-10-07 10:00:00")]),
                ),
                week(
                    ("20261012", [entry("结束日", "2026-10-12 08:30:00", "2026-10-12 10:00:00")]),
                    ("20261013", [entry("晚课", "2026-10-13 08:30:00", "2026-10-13 10:00:00")]),
                ),
            ]
        )
        items = fetch_courses(client, date(2026, 10, 7), date(2026, 10, 12))
        self.assertEqual([item.name for item in items], ["范围内", "结束日"])

    def test_merge_contiguous_and_overlapping_courses(self) -> None:
        def make(name: str, begin: str, end: str, idx: int, teacher: str) -> CourseEvent:
            return CourseEvent(name, teacher, f"教室{teacher}", datetime.fromisoformat(begin), datetime.fromisoformat(end), idx)

        items = [
            make("A", "2026-10-12 09:00:00", "2026-10-12 10:00:00", 0, "首位"),
            make("A", "2026-10-12 09:00:00", "2026-10-12 10:00:00", 1, "重复"),
            make("A", "2026-10-12 10:00:00", "2026-10-12 11:00:00", 2, "相接"),
            make("A", "2026-10-12 10:30:00", "2026-10-12 11:30:00", 3, "重叠"),
            make("A", "2026-10-12 12:00:00", "2026-10-12 13:00:00", 4, "间隔"),
            make("A", "2026-10-13 09:00:00", "2026-10-13 10:00:00", 5, "次日"),
        ]
        result = merge_courses(items)
        self.assertEqual(len(result), 3)
        self.assertEqual((result[0].teacher, result[0].classroom), ("首位", "教室首位"))
        self.assertEqual(result[0].end, datetime(2026, 10, 12, 11, 30))

    def test_render_ics_headers_valarm_and_folding(self) -> None:
        event = CourseEvent("自然语言,处理", "老;师", "教一\\101", datetime(2026, 10, 12, 13, 30), datetime(2026, 10, 12, 16, 10), 0)
        fixed_now = datetime(2026, 12, 1, 14, 0, tzinfo=timezone.utc)
        ics_no_alarm = render_ics([event], calendar_name="我的课表", alarm_minutes=None, dtstamp=fixed_now)
        unfolded = ics_no_alarm.replace("\r\n ", "")
        self.assertIn("METHOD:PUBLISH", unfolded)
        self.assertIn("X-WR-CALNAME:我的课表", unfolded)
        self.assertIn("REFRESH-INTERVAL;VALUE=DURATION:PT1H", unfolded)
        self.assertIn("X-PUBLISHED-TTL:PT1H", unfolded)
        self.assertIn("DTSTART;TZID=Asia/Shanghai:20261012T133000", unfolded)
        self.assertIn("SUMMARY:自然语言\\,处理", unfolded)
        self.assertIn("DESCRIPTION:老\\;师", unfolded)
        self.assertIn("LOCATION:教一\\\\101", unfolded)
        self.assertNotIn("BEGIN:VALARM", unfolded)
        self.assertTrue(all(len(line.encode("utf-8")) <= 75 for line in ics_no_alarm.split("\r\n") if line))

        ics_alarm = render_ics([event], alarm_minutes=15, dtstamp=fixed_now)
        self.assertIn("BEGIN:VALARM", ics_alarm)
        self.assertIn("TRIGGER:-PT15M", ics_alarm)

    def test_snapshot_roundtrip(self) -> None:
        events = [CourseEvent("示例课程", "王老师", "教一楼101", datetime(2026, 9, 8, 10, 25), datetime(2026, 9, 8, 12, 0))]
        snap = events_to_snapshot(events, start=date(2026, 9, 1), end=date(2027, 1, 31), alarm_minutes=15)
        restored = events_from_snapshot(snap)
        self.assertEqual([e.canonical_tuple() for e in restored], [e.canonical_tuple() for e in events])

    def test_merge_with_history_preserves_past_and_prunes_cutoff(self) -> None:
        old_sept = CourseEvent("旧课", "甲", "教一101", datetime(2026, 9, 8, 8, 30), datetime(2026, 9, 8, 10, 5))
        old_oct = CourseEvent("十月课", "甲", "教一101", datetime(2026, 10, 15, 8, 30), datetime(2026, 10, 15, 10, 5))
        old_nov = CourseEvent("十一月课", "甲", "教一101", datetime(2026, 11, 5, 8, 30), datetime(2026, 11, 5, 10, 5))
        fresh_nov = CourseEvent("十一月课", "甲", "教一203", datetime(2026, 11, 5, 8, 30), datetime(2026, 11, 5, 10, 5))

        combined, preserved = merge_with_history(
            [old_sept, old_oct, old_nov],
            [fresh_nov],
            window_start=date(2026, 11, 1),
        )
        self.assertEqual(preserved, 2)
        self.assertEqual([e.name for e in combined], ["旧课", "十月课", "十一月课"])
        self.assertEqual(combined[-1].classroom, "教一203")

        pruned, preserved_pruned = merge_with_history(
            [old_sept, old_oct, old_nov],
            [fresh_nov],
            window_start=date(2026, 11, 1),
            retention_cutoff=date(2026, 10, 1),
        )
        self.assertEqual(preserved_pruned, 1)
        self.assertEqual([e.name for e in pruned], ["十月课", "十一月课"])

    def test_invalid_date_range_raises(self) -> None:
        client, _ = self._client([])
        with self.assertRaises(ScheduleError):
            fetch_courses(client, date(2026, 10, 12), date(2026, 10, 1))


if __name__ == "__main__":
    unittest.main()
