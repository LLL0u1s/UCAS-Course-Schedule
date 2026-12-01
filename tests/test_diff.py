from __future__ import annotations

import unittest
from datetime import date, datetime

from ucas_schedule.diff import diff_schedules, format_diff_markdown, format_diff_text
from ucas_schedule.exporter import CourseEvent


def ev(name: str, start: str, end: str, teacher: str = "张老师", room: str = "教一楼101") -> CourseEvent:
    return CourseEvent(
        name=name,
        teacher=teacher,
        classroom=room,
        start=datetime.fromisoformat(start),
        end=datetime.fromisoformat(end),
    )


class DiffTests(unittest.TestCase):
    def test_classroom_and_teacher_update_same_slot(self) -> None:
        old = [ev("自然语言处理基础", "2026-10-12 13:30:00", "2026-10-12 16:10:00", "张老师", "教一楼107")]
        new = [ev("自然语言处理基础", "2026-10-12 13:30:00", "2026-10-12 16:10:00", "李老师", "教一楼203")]
        diff = diff_schedules(old, new)
        self.assertEqual(diff.unchanged_count, 0)
        self.assertEqual(len(diff.updates), 1)
        text = format_diff_text(diff)
        self.assertIn("变更（2026-10-12 13:30–16:10 自然语言处理基础）：教室 教一楼107 → 教一楼203、教师 张老师 → 李老师", text)

        redacted = format_diff_text(diff, redact=True)
        self.assertIn("变更 1 项", redacted)
        self.assertNotIn("自然语言处理基础", redacted)
        self.assertNotIn("教一楼203", redacted)
        self.assertNotIn("李老师", redacted)

    def test_same_day_time_and_room_update(self) -> None:
        old = [ev("编译原理", "2026-10-12 13:30:00", "2026-10-12 16:10:00", "张老师", "教一楼107")]
        new = [ev("编译原理", "2026-10-12 14:00:00", "2026-10-12 16:40:00", "张老师", "教一楼203")]
        diff = diff_schedules(old, new)
        self.assertEqual(len(diff.updates), 1)
        text = format_diff_text(diff)
        self.assertIn("变更（2026-10-12 编译原理）：时间 13:30–16:10 → 14:00–16:40、教室 教一楼107 → 教一楼203", text)

    def test_cross_day_pairing_within_7_days_and_cutoff(self) -> None:
        old = [
            ev("算法", "2026-10-13 13:30:00", "2026-10-13 16:10:00"),
            ev("密码学", "2026-10-01 08:30:00", "2026-10-01 10:05:00"),
        ]
        new = [
            ev("算法", "2026-10-15 13:30:00", "2026-10-15 16:10:00"),
            ev("密码学", "2026-10-10 08:30:00", "2026-10-10 10:05:00"),
        ]
        diff = diff_schedules(old, new)
        self.assertEqual(len(diff.updates), 1)
        self.assertEqual(len(diff.additions), 1)
        self.assertEqual(len(diff.removals), 1)
        text = format_diff_text(diff)
        self.assertIn("变更（算法）：时间 2026-10-13 13:30–16:10 → 2026-10-15 13:30–16:10", text)
        self.assertIn("新增：2026-10-10 08:30–10:05 | 密码学", text)
        self.assertIn("移除：2026-10-01 08:30–10:05 | 密码学", text)

    def test_markdown_summary_redacted_mode(self) -> None:
        diff = diff_schedules([], [ev("机密选修课", "2026-10-12 08:30:00", "2026-10-12 10:05:00", "陈老师", "教二楼305")])
        full_md = format_diff_markdown(diff, start=date(2026, 10, 1), end=date(2026, 10, 31), total_events=1)
        self.assertIn("机密选修课", full_md)

        redacted_md = format_diff_markdown(
            diff, start=date(2026, 10, 1), end=date(2026, 10, 31), total_events=1, redact=True
        )
        self.assertIn("脱敏", redacted_md)
        self.assertNotIn("机密选修课", redacted_md)
        self.assertNotIn("陈老师", redacted_md)
        self.assertNotIn("教二楼305", redacted_md)


if __name__ == "__main__":
    unittest.main()
