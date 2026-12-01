"""UCAS Course Schedule fetcher, ICS exporter, diff engine, Gist publisher, and notifier."""

from .client import ScheduleError, UCASClient, UCASConfig
from .diff import CourseUpdate, ScheduleDiff, diff_schedules, format_diff_markdown, format_diff_text
from .exporter import (
    CourseEvent,
    events_from_snapshot,
    events_to_snapshot,
    fetch_courses,
    merge_courses,
    merge_with_history,
    render_ics,
)
from .gist_publisher import DEFAULT_GIST_FILENAME, publish_to_gist

__all__ = [
    "CourseEvent",
    "CourseUpdate",
    "DEFAULT_GIST_FILENAME",
    "ScheduleDiff",
    "ScheduleError",
    "UCASClient",
    "UCASConfig",
    "diff_schedules",
    "events_from_snapshot",
    "events_to_snapshot",
    "fetch_courses",
    "format_diff_markdown",
    "format_diff_text",
    "merge_courses",
    "merge_with_history",
    "publish_to_gist",
    "render_ics",
]
