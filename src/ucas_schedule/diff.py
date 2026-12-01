"""Three-pass course schedule diffing and human-readable change reporting."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime

from .exporter import CourseEvent

CROSS_DAY_MAX_DAYS = 7


@dataclass(frozen=True)
class CourseUpdate:
    old: CourseEvent
    new: CourseEvent


@dataclass(frozen=True)
class ScheduleDiff:
    unchanged_count: int
    updates: list[CourseUpdate]
    additions: list[CourseEvent]
    removals: list[CourseEvent]

    @property
    def has_changes(self) -> bool:
        return bool(self.updates or self.additions or self.removals)

    @property
    def change_count(self) -> int:
        return len(self.updates) + len(self.additions) + len(self.removals)


def _sort_key(event: CourseEvent) -> tuple[datetime, datetime, str, str, str]:
    return (event.start, event.end, event.name, event.classroom, event.teacher)


def diff_schedules(
    old_events: list[CourseEvent],
    new_events: list[CourseEvent],
    *,
    max_cross_day_days: int = CROSS_DAY_MAX_DAYS,
    compare_start: date | None = None,
    compare_end: date | None = None,
) -> ScheduleDiff:
    """Compare previous and current schedules and pair course updates."""
    filtered_old = [
        ev
        for ev in old_events
        if (compare_start is None or ev.start.date() >= compare_start)
        and (compare_end is None or ev.start.date() <= compare_end)
    ]
    filtered_new = [
        ev
        for ev in new_events
        if (compare_start is None or ev.start.date() >= compare_start)
        and (compare_end is None or ev.start.date() <= compare_end)
    ]

    old_buckets: dict[tuple[str, str, str, str, str], list[CourseEvent]] = defaultdict(list)
    for event in sorted(filtered_old, key=_sort_key):
        old_buckets[event.canonical_tuple()].append(event)

    unmatched_new: list[CourseEvent] = []
    unchanged_count = 0
    for event in sorted(filtered_new, key=_sort_key):
        bucket = old_buckets.get(event.canonical_tuple())
        if bucket:
            bucket.pop(0)
            unchanged_count += 1
        else:
            unmatched_new.append(event)

    unmatched_old: list[CourseEvent] = []
    for bucket in old_buckets.values():
        unmatched_old.extend(bucket)

    old_by_name: dict[str, list[CourseEvent]] = defaultdict(list)
    new_by_name: dict[str, list[CourseEvent]] = defaultdict(list)
    for ev in unmatched_old:
        old_by_name[ev.name].append(ev)
    for ev in unmatched_new:
        new_by_name[ev.name].append(ev)

    updates: list[CourseUpdate] = []
    additions: list[CourseEvent] = []
    removals: list[CourseEvent] = []

    for name in sorted(set(old_by_name) | set(new_by_name)):
        olds = sorted(old_by_name.get(name, []), key=_sort_key)
        news = sorted(new_by_name.get(name, []), key=_sort_key)
        used_old: set[int] = set()
        used_new: set[int] = set()

        # Pass 2a: exact same start & end time (classroom/teacher change)
        exact_pairs: list[tuple[int, int, int]] = []
        for oi, o_ev in enumerate(olds):
            for ni, n_ev in enumerate(news):
                if o_ev.start == n_ev.start and o_ev.end == n_ev.end:
                    field_diffs = int(o_ev.classroom != n_ev.classroom) + int(o_ev.teacher != n_ev.teacher)
                    exact_pairs.append((field_diffs, oi, ni))
        exact_pairs.sort()
        for _, oi, ni in exact_pairs:
            if oi in used_old or ni in used_new:
                continue
            used_old.add(oi)
            used_new.add(ni)
            updates.append(CourseUpdate(old=olds[oi], new=news[ni]))

        # Pass 2b: same calendar day
        same_day_pairs: list[tuple[float, float, int, int]] = []
        for oi, o_ev in enumerate(olds):
            if oi in used_old:
                continue
            for ni, n_ev in enumerate(news):
                if ni in used_new:
                    continue
                if o_ev.start.date() == n_ev.start.date():
                    start_gap = abs((n_ev.start - o_ev.start).total_seconds())
                    end_gap = abs((n_ev.end - o_ev.end).total_seconds())
                    same_day_pairs.append((start_gap, end_gap, oi, ni))
        same_day_pairs.sort()
        for _, _, oi, ni in same_day_pairs:
            if oi in used_old or ni in used_new:
                continue
            used_old.add(oi)
            used_new.add(ni)
            updates.append(CourseUpdate(old=olds[oi], new=news[ni]))

        # Pass 3: cross-day rescheduling within ±max_cross_day_days
        cross_day_pairs: list[tuple[int, float, int, int]] = []
        for oi, o_ev in enumerate(olds):
            if oi in used_old:
                continue
            for ni, n_ev in enumerate(news):
                if ni in used_new:
                    continue
                day_gap = abs((n_ev.start.date() - o_ev.start.date()).days)
                if 0 < day_gap <= max_cross_day_days:
                    sec_gap = abs((n_ev.start - o_ev.start).total_seconds())
                    cross_day_pairs.append((day_gap, sec_gap, oi, ni))
        cross_day_pairs.sort()
        for _, _, oi, ni in cross_day_pairs:
            if oi in used_old or ni in used_new:
                continue
            used_old.add(oi)
            used_new.add(ni)
            updates.append(CourseUpdate(old=olds[oi], new=news[ni]))

        for oi, o_ev in enumerate(olds):
            if oi not in used_old:
                removals.append(o_ev)
        for ni, n_ev in enumerate(news):
            if ni not in used_new:
                additions.append(n_ev)

    updates.sort(key=lambda u: (_sort_key(u.new), _sort_key(u.old)))
    additions.sort(key=_sort_key)
    removals.sort(key=_sort_key)

    return ScheduleDiff(
        unchanged_count=unchanged_count,
        updates=updates,
        additions=additions,
        removals=removals,
    )


def _fmt_hm(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def _fmt_slot(start: datetime, end: datetime) -> str:
    return f"{start.strftime('%Y-%m-%d')} {_fmt_hm(start)}–{_fmt_hm(end)}"


def format_update_line(update: CourseUpdate) -> str:
    old, new = update.old, update.new
    same_day = old.start.date() == new.start.date()
    time_changed = old.start != new.start or old.end != new.end

    changes: list[str] = []
    if time_changed:
        if same_day:
            changes.append(f"时间 {_fmt_hm(old.start)}–{_fmt_hm(old.end)} → {_fmt_hm(new.start)}–{_fmt_hm(new.end)}")
        else:
            changes.append(f"时间 {_fmt_slot(old.start, old.end)} → {_fmt_slot(new.start, new.end)}")
    if old.classroom != new.classroom:
        changes.append(f"教室 {old.classroom or '空'} → {new.classroom or '空'}")
    if old.teacher != new.teacher:
        changes.append(f"教师 {old.teacher or '空'} → {new.teacher or '空'}")

    if not time_changed:
        header = f"变更（{_fmt_slot(new.start, new.end)} {new.name}）"
    elif same_day:
        header = f"变更（{new.start.strftime('%Y-%m-%d')} {new.name}）"
    else:
        header = f"变更（{new.name}）"
    return f"{header}：{'、'.join(changes)}"


def format_addition_line(event: CourseEvent) -> str:
    details = " | ".join(part for part in (event.teacher, event.classroom) if part)
    suffix = f" | {details}" if details else ""
    return f"新增：{_fmt_slot(event.start, event.end)} | {event.name}{suffix}"


def format_removal_line(event: CourseEvent) -> str:
    details = " | ".join(part for part in (event.teacher, event.classroom) if part)
    suffix = f" | {details}" if details else ""
    return f"移除：{_fmt_slot(event.start, event.end)} | {event.name}{suffix}"


def diff_detail_lines(diff: ScheduleDiff) -> list[str]:
    lines: list[str] = []
    lines.extend(format_update_line(item) for item in diff.updates)
    lines.extend(format_addition_line(item) for item in diff.additions)
    lines.extend(format_removal_line(item) for item in diff.removals)
    return lines


def format_diff_text(diff: ScheduleDiff, *, max_lines: int | None = None, redact: bool = False) -> str:
    summary = (
        f"保留 {diff.unchanged_count} 项，"
        f"变更 {len(diff.updates)} 项，"
        f"新增 {len(diff.additions)} 项，"
        f"移除 {len(diff.removals)} 项"
    )
    if redact:
        return summary
    details = diff_detail_lines(diff)
    if not details:
        return summary
    if max_lines is not None and len(details) > max_lines:
        shown = details[:max_lines]
        shown.append(f"…另有 {len(details) - max_lines} 条变动，详见 GitHub Actions 摘要")
        details = shown
    return "\n".join([summary, *details])


def format_diff_markdown(
    diff: ScheduleDiff,
    *,
    start: date,
    end: date,
    total_events: int,
    preserved_history_count: int = 0,
    first_run: bool = False,
    redact: bool = False,
) -> str:
    lines = [
        "## UCAS 课表同步摘要",
        "",
        f"- **查询窗口**：`{start.isoformat()}` 至 `{end.isoformat()}`",
        f"- **课程总数**：`{total_events}`（其中保留历史课程 `{preserved_history_count}` 门）",
    ]
    if first_run:
        lines.append("- **变更状态**：首次同步，已建立初始课表快照")
        return "\n".join(lines) + "\n"

    lines.append(
        f"- **变更统计**：保留 `{diff.unchanged_count}` 项 · "
        f"变更 `{len(diff.updates)}` 项 · "
        f"新增 `{len(diff.additions)}` 项 · "
        f"移除 `{len(diff.removals)}` 项"
    )
    if redact:
        lines.append("")
        lines.append("公开仓库已自动启用日志脱敏；完整课程变更明细仅通过已配置的 Bark / ntfy / Webhook 私密推送。")
        return "\n".join(lines) + "\n"

    details = diff_detail_lines(diff)
    if not details:
        lines.append("")
        lines.append("本次同步未检测到课程变化。")
    else:
        lines.append("")
        lines.append("### 变更明细")
        lines.append("")
        for item in details:
            lines.append(f"- {item}")
    return "\n".join(lines) + "\n"
