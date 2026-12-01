"""Course merging, history retention, snapshot serialization, and ICS generation."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .client import ScheduleError, UCASClient

DEFAULT_CALENDAR_NAME = "UCAS 课表"
DEFAULT_REFRESH_TTL = "PT1H"


@dataclass
class CourseEvent:
    name: str
    teacher: str
    classroom: str
    start: datetime
    end: datetime
    source_index: int = 0

    def canonical_tuple(self) -> tuple[str, str, str, str, str]:
        return (
            self.start.strftime("%Y-%m-%d %H:%M:%S"),
            self.end.strftime("%Y-%m-%d %H:%M:%S"),
            self.name,
            self.teacher,
            self.classroom,
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "teacher": self.teacher,
            "classroom": self.classroom,
            "start": self.start.strftime("%Y-%m-%d %H:%M:%S"),
            "end": self.end.strftime("%Y-%m-%d %H:%M:%S"),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], index: int = 0) -> CourseEvent:
        return cls(
            name=str(data["name"]),
            teacher=str(data.get("teacher") or ""),
            classroom=str(data.get("classroom") or ""),
            start=datetime.strptime(str(data["start"]), "%Y-%m-%d %H:%M:%S"),
            end=datetime.strptime(str(data["end"]), "%Y-%m-%d %H:%M:%S"),
            source_index=index,
        )


def fetch_courses(client: UCASClient, start: date, end: date) -> list[CourseEvent]:
    if end < start:
        raise ScheduleError("结束日期不能早于开始日期")
    first_monday = start - timedelta(days=start.weekday())
    last_monday = end - timedelta(days=end.weekday())
    courses: list[CourseEvent] = []
    monday = first_monday
    while monday <= last_monday:
        days = client.fetch_week_schedule(monday.strftime("%Y%m%d"))
        for day in days:
            try:
                day_date = datetime.strptime(str(day["dateStr"]), "%Y%m%d").date()
            except (KeyError, TypeError, ValueError) as exc:
                raise ScheduleError(f"周课表包含无效日期（查询周 {monday}）") from exc
            if not start <= day_date <= end:
                continue
            for item in day["schedData"]:
                if not isinstance(item, dict):
                    raise ScheduleError(f"{day_date} 的课程记录无效")
                name = item.get("courseName")
                if not isinstance(name, str) or not name.strip():
                    raise ScheduleError(f"{day_date} 的课程缺少 courseName")
                try:
                    begin = datetime.strptime(str(item["classBeginTime"]), "%Y-%m-%d %H:%M:%S")
                    finish = datetime.strptime(str(item["classEndTime"]), "%Y-%m-%d %H:%M:%S")
                except (KeyError, TypeError, ValueError) as exc:
                    raise ScheduleError(f"{day_date} 的课程“{name}”时间无效") from exc
                if begin.date() != day_date or finish <= begin or finish.date() != day_date:
                    raise ScheduleError(f"{day_date} 的课程“{name}”时间无效")
                courses.append(
                    CourseEvent(
                        name=name.strip(),
                        teacher=str(item.get("teacherName") or "").strip(),
                        classroom=str(item.get("classroomName") or "").strip(),
                        start=begin,
                        end=finish,
                        source_index=len(courses),
                    )
                )
        monday += timedelta(days=7)
    return courses


def merge_courses(courses: list[CourseEvent]) -> list[CourseEvent]:
    groups: dict[tuple[date, str], list[CourseEvent]] = defaultdict(list)
    for course in courses:
        groups[(course.start.date(), course.name)].append(course)
    merged: list[CourseEvent] = []
    for group in groups.values():
        group.sort(key=lambda item: (item.start, item.source_index))
        current = CourseEvent(
            name=group[0].name,
            teacher=group[0].teacher,
            classroom=group[0].classroom,
            start=group[0].start,
            end=group[0].end,
            source_index=group[0].source_index,
        )
        for item in group[1:]:
            if item.start <= current.end:
                if item.source_index < current.source_index:
                    current.teacher = item.teacher
                    current.classroom = item.classroom
                    current.source_index = item.source_index
                current.end = max(current.end, item.end)
            else:
                merged.append(current)
                current = CourseEvent(
                    name=item.name,
                    teacher=item.teacher,
                    classroom=item.classroom,
                    start=item.start,
                    end=item.end,
                    source_index=item.source_index,
                )
        merged.append(current)
    return sorted(merged, key=lambda item: (item.start, item.end, item.name, item.classroom, item.teacher))


def merge_with_history(
    previous_events: list[CourseEvent],
    current_events: list[CourseEvent],
    *,
    window_start: date,
    retention_cutoff: date | None = None,
) -> tuple[list[CourseEvent], int]:
    """Preserve historical events strictly before `window_start` and combine with fresh events."""
    preserved: list[CourseEvent] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for event in previous_events:
        ev_date = event.start.date()
        if ev_date >= window_start:
            continue
        if retention_cutoff is not None and ev_date < retention_cutoff:
            continue
        key = event.canonical_tuple()
        if key not in seen:
            seen.add(key)
            preserved.append(event)

    combined = list(preserved)
    for event in current_events:
        key = event.canonical_tuple()
        if key not in seen:
            seen.add(key)
            combined.append(event)

    combined.sort(key=lambda item: (item.start, item.end, item.name, item.classroom, item.teacher))
    return combined, len(preserved)


def escape_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\n")
    )


def fold_line(line: str) -> list[str]:
    result: list[str] = []
    piece = ""
    length = 0
    for char in line:
        size = len(char.encode("utf-8"))
        if length + size > 75:
            result.append(piece)
            piece = " " + char
            length = 1 + size
        else:
            piece += char
            length += size
    result.append(piece)
    return result


def render_ics(
    events: list[CourseEvent],
    *,
    calendar_name: str = DEFAULT_CALENDAR_NAME,
    alarm_minutes: int | None = None,
    refresh_ttl: str = DEFAULT_REFRESH_TTL,
    dtstamp: datetime | None = None,
) -> str:
    """Render merged courses into an RFC 5545 / Apple Calendar subscription ICS string."""
    stamp_dt = dtstamp or datetime.now(timezone.utc)
    if stamp_dt.tzinfo is None:
        stamp_dt = stamp_dt.replace(tzinfo=timezone.utc)
    now_str = stamp_dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    cal_name = escape_text(calendar_name.strip() or DEFAULT_CALENDAR_NAME)

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//UCAS-Course-Schedule//Course Schedule//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"NAME:{cal_name}",
        f"X-WR-CALNAME:{cal_name}",
        "X-WR-TIMEZONE:Asia/Shanghai",
        f"REFRESH-INTERVAL;VALUE=DURATION:{refresh_ttl}",
        f"X-PUBLISHED-TTL:{refresh_ttl}",
        "BEGIN:VTIMEZONE",
        "TZID:Asia/Shanghai",
        "BEGIN:STANDARD",
        "DTSTART:19700101T000000",
        "TZOFFSETFROM:+0800",
        "TZOFFSETTO:+0800",
        "TZNAME:CST",
        "END:STANDARD",
        "END:VTIMEZONE",
    ]
    for event in events:
        identity = f"{event.start.isoformat()}|{event.end.isoformat()}|{event.name}"
        uid = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32] + "@ucas-schedule"
        lines.extend(
            (
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTAMP:{now_str}",
                f"DTSTART;TZID=Asia/Shanghai:{event.start.strftime('%Y%m%dT%H%M%S')}",
                f"DTEND;TZID=Asia/Shanghai:{event.end.strftime('%Y%m%dT%H%M%S')}",
                f"SUMMARY:{escape_text(event.name)}",
                f"DESCRIPTION:{escape_text(event.teacher)}",
                f"LOCATION:{escape_text(event.classroom)}",
            )
        )
        if alarm_minutes is not None and alarm_minutes > 0:
            lines.extend(
                (
                    "BEGIN:VALARM",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:{escape_text(event.name)}",
                    f"TRIGGER:-PT{alarm_minutes}M",
                    "END:VALARM",
                )
            )
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(folded for line in lines for folded in fold_line(line)) + "\r\n"


def events_to_snapshot(
    events: list[CourseEvent],
    *,
    start: date,
    end: date,
    calendar_name: str = DEFAULT_CALENDAR_NAME,
    alarm_minutes: int | None = None,
    preserve_history: bool = True,
    history_retention_days: int = 0,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "window": {
            "start": start.isoformat(),
            "end": end.isoformat(),
        },
        "settings": {
            "calendar_name": calendar_name,
            "alarm_minutes": alarm_minutes or 0,
            "preserve_history": preserve_history,
            "history_retention_days": history_retention_days,
        },
        "events": [event.to_dict() for event in events],
    }


def dump_snapshot_json(snapshot: dict[str, Any]) -> str:
    return json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n"


def events_from_snapshot(snapshot: dict[str, Any]) -> list[CourseEvent]:
    raw_events = snapshot.get("events")
    if not isinstance(raw_events, list):
        raise ScheduleError("历史快照格式无效：缺少 events 列表")
    return [CourseEvent.from_dict(item, idx) for idx, item in enumerate(raw_events)]
