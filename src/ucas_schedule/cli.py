"""CLI entry point for fetching UCAS schedules and publishing hosted ICS files."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from .client import ScheduleError, UCASClient, load_config
from .diff import ScheduleDiff, diff_schedules, format_diff_markdown, format_diff_text
from .exporter import (
    DEFAULT_CALENDAR_NAME,
    dump_snapshot_json,
    events_from_snapshot,
    events_to_snapshot,
    fetch_courses,
    merge_courses,
    merge_with_history,
    render_ics,
)
from .gist_publisher import DEFAULT_GIST_FILENAME, publish_to_gist
from .notifier import dispatch_notifications

BEIJING = ZoneInfo("Asia/Shanghai")
DEFAULT_LOOKBACK_DAYS = 30
DEFAULT_LOOKAHEAD_DAYS = 180
SAFE_SECRET_PATH_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")

BLANK_INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="robots" content="noindex, nofollow, noarchive">
  <title>404</title>
</head>
<body></body>
</html>
"""

ROBOTS_TXT = "User-agent: *\nDisallow: /\n"


def parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("日期必须采用 YYYY-MM-DD 格式") from exc


def resolve_window(
    *,
    start_str: str | None,
    end_str: str | None,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    lookahead_days: int = DEFAULT_LOOKAHEAD_DAYS,
    today: date | None = None,
) -> tuple[date, date]:
    base_today = today or datetime.now(BEIJING).date()
    start = parse_date(start_str) if start_str and start_str.strip() else base_today - timedelta(days=lookback_days)
    end = parse_date(end_str) if end_str and end_str.strip() else base_today + timedelta(days=lookahead_days)
    if end < start:
        raise ScheduleError(f"结束日期（{end}）不能早于开始日期（{start}）")
    return start, end


def parse_non_negative_int(raw: str | int | None, name: str) -> int:
    if raw is None or raw == "":
        return 0
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ScheduleError(f"{name} 必须是非负整数") from exc
    if value < 0:
        raise ScheduleError(f"{name} 不能为负数")
    return value


def parse_alarm_minutes(raw: str | int | None) -> int:
    return parse_non_negative_int(raw, "ALARM_MINUTES")


def parse_bool_flag(raw: str | None, *, default: bool = True) -> bool:
    if raw is None or raw.strip() == "":
        return default
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    return default


def sanitize_ics_filename(secret_path: str) -> str:
    cleaned = secret_path.strip()
    if cleaned.endswith(".ics"):
        cleaned = cleaned[:-4]
    if not SAFE_SECRET_PATH_RE.match(cleaned):
        raise ScheduleError("ICS_SECRET_PATH 格式无效（需为 8-128 位字母、数字、下划线或连字符）")
    return f"{cleaned}.ics"


def write_site_dir(site_dir: Path, ics_filename: str, ics_content: str) -> Path:
    site_dir.mkdir(parents=True, exist_ok=True)
    ics_path = site_dir / ics_filename
    ics_path.write_text(ics_content, encoding="utf-8", newline="")
    (site_dir / "index.html").write_text(BLANK_INDEX_HTML, encoding="utf-8")
    (site_dir / "robots.txt").write_text(ROBOTS_TXT, encoding="utf-8")
    (site_dir / ".nojekyll").write_text("", encoding="utf-8")
    return ics_path


def write_github_outputs(path: Path, values: Mapping[str, str]) -> None:
    with path.open("a", encoding="utf-8") as fh:
        for key, value in values.items():
            fh.write(f"{key}={value}\n")


def load_previous_snapshot(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ScheduleError(f"无法解析历史快照 {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ScheduleError(f"历史快照结构无效：{path}")
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="抓取 UCAS 课表、对比课程变化并发布托管 ICS")
    parser.add_argument("--config", type=Path, default=None, help="可选本地 TOML 配置文件路径")
    parser.add_argument("--start", default=None, help="开始日期 YYYY-MM-DD（默认：动态滚动窗口）")
    parser.add_argument("--end", default=None, help="结束日期 YYYY-MM-DD（默认：动态滚动窗口）")
    parser.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS, help="滚动窗口回溯天数（默认 30）")
    parser.add_argument("--lookahead-days", type=int, default=DEFAULT_LOOKAHEAD_DAYS, help="滚动窗口前瞻天数（默认 180）")
    parser.add_argument("--calendar-name", default=None, help="订阅日历显示名称（默认 UCAS 课表）")
    parser.add_argument("--alarm-minutes", default=None, help="课前提醒分钟数，0 表示不提醒")
    parser.add_argument("--ics-out", type=Path, default=None, help="单文件模式：直接导出 ICS 至指定路径")
    parser.add_argument("--site-dir", type=Path, default=None, help="Pages 模式：生成完整静态站点目录")
    parser.add_argument("--secret-path", default=None, help="Pages 模式下的随机 ICS 文件名（不含或含 .ics）")
    parser.add_argument("--gist-id", default=None, help="Secret Gist 模式：目标 Gist ID")
    parser.add_argument("--gist-token", default=None, help="Secret Gist 模式：拥有 gist 权限的 Token")
    parser.add_argument("--gist-filename", default=None, help="Secret Gist 模式：ICS 文件名（默认 course.ics）")
    parser.add_argument("--force-deploy", action="store_true", help="即使课表无变化也强制发布 Pages / Gist")
    parser.add_argument("--previous-snapshot", type=Path, default=None, help="上次运行的快照 JSON 路径（用于计算课程变更）")
    parser.add_argument("--snapshot-out", type=Path, default=None, help="输出本次规范化快照 JSON 路径")
    parser.add_argument("--summary-out", type=Path, default=None, help="追加写入 Markdown 摘要的路径（如 GITHUB_STEP_SUMMARY）")
    parser.add_argument("--github-output", type=Path, default=None, help="写入 GitHub Actions 输出变量的路径")
    parser.add_argument("--allow-empty", action="store_true", help="允许 0 条课程覆盖非空历史快照")
    parser.add_argument("--no-preserve-history", action="store_true", help="关闭历史保留（仅保留当前查询窗口内课程）")
    parser.add_argument(
        "--history-retention-days",
        default=None,
        help="历史课程保留天数（0 表示永久保留，大于 0 则自动清理早于 今天-N天 的历史）",
    )
    parser.add_argument("--redact-logs", action="store_true", help="脱敏模式：终端和 Summary 不打印具体课程详情")
    parser.add_argument("--no-notify", action="store_true", help="禁用 Bark/ntfy/Webhook 推送")
    return parser


def run_cli(
    args: argparse.Namespace,
    *,
    env: Mapping[str, str] | None = None,
    client: UCASClient | None = None,
    gist_session: Any | None = None,
    today: date | None = None,
) -> int:
    environ = os.environ if env is None else env

    secret_path = (args.secret_path if args.secret_path is not None else environ.get("ICS_SECRET_PATH", "")).strip()
    gist_id = (args.gist_id if args.gist_id is not None else environ.get("GIST_ID", "")).strip()
    gist_token = (args.gist_token if args.gist_token is not None else environ.get("GIST_TOKEN", "")).strip()
    gist_filename = (
        (args.gist_filename if args.gist_filename is not None else environ.get("GIST_FILENAME", "")).strip()
        or DEFAULT_GIST_FILENAME
    )

    pages_enabled = args.site_dir is not None and bool(secret_path)
    gist_enabled = bool(gist_id)
    if args.ics_out is None and not pages_enabled and not gist_enabled:
        raise ScheduleError(
            "未配置任何输出目标：请设置 ICS_SECRET_PATH（GitHub Pages 模式）、GIST_ID + GIST_TOKEN（Secret Gist 模式）或 --ics-out"
        )

    ics_filename = sanitize_ics_filename(secret_path) if pages_enabled else None

    base_today = today or datetime.now(BEIJING).date()
    start_str = args.start if args.start is not None else environ.get("SCHEDULE_START_DATE", "")
    end_str = args.end if args.end is not None else environ.get("SCHEDULE_END_DATE", "")
    start, end = resolve_window(
        start_str=start_str,
        end_str=end_str,
        lookback_days=args.lookback_days,
        lookahead_days=args.lookahead_days,
        today=base_today,
    )

    calendar_name = (
        (args.calendar_name if args.calendar_name is not None else environ.get("CALENDAR_NAME", "")).strip()
        or DEFAULT_CALENDAR_NAME
    )
    alarm_raw = args.alarm_minutes if args.alarm_minutes is not None else environ.get("ALARM_MINUTES", "")
    alarm_minutes = parse_alarm_minutes(alarm_raw)

    preserve_history = (
        False
        if args.no_preserve_history
        else parse_bool_flag(environ.get("PRESERVE_HISTORY"), default=True)
    )
    retention_raw = (
        args.history_retention_days
        if args.history_retention_days is not None
        else environ.get("HISTORY_RETENTION_DAYS", "")
    )
    history_retention_days = parse_non_negative_int(retention_raw, "HISTORY_RETENTION_DAYS")
    retention_cutoff = (
        base_today - timedelta(days=history_retention_days)
        if history_retention_days > 0
        else None
    )
    redact_logs = args.redact_logs or parse_bool_flag(environ.get("REDACT_LOGS"), default=False)

    active_client = client
    if active_client is None:
        config = load_config(args.config, env=environ)
        active_client = UCASClient(config)
        active_client.login()

    raw_courses = fetch_courses(active_client, start, end)
    fresh_events = merge_courses(raw_courses)

    prev_snapshot = load_previous_snapshot(args.previous_snapshot)
    first_run = prev_snapshot is None
    prev_events = events_from_snapshot(prev_snapshot) if prev_snapshot is not None else []
    prev_in_window = [ev for ev in prev_events if start <= ev.start.date() <= end]

    if prev_in_window and not fresh_events and not args.allow_empty:
        raise ScheduleError(
            "防清空保护触发：本次查询窗口返回 0 门课程，但上次快照在该窗口内非空。已中止发布（如需放行请加 --allow-empty）。"
        )

    if preserve_history and prev_events:
        events, preserved_history_count = merge_with_history(
            prev_events,
            fresh_events,
            window_start=start,
            retention_cutoff=retention_cutoff,
        )
    else:
        events = fresh_events
        preserved_history_count = 0

    compare_start: date | None = None
    compare_end: date | None = None
    if preserve_history:
        compare_start = retention_cutoff
    elif prev_snapshot is not None:
        prev_window = prev_snapshot.get("window", {})
        if isinstance(prev_window, dict) and prev_window.get("start") and prev_window.get("end"):
            prev_start = parse_date(str(prev_window["start"]))
            prev_end = parse_date(str(prev_window["end"]))
            compare_start = max(start, prev_start)
            compare_end = min(end, prev_end)
            if compare_end < compare_start:
                compare_start = None
                compare_end = None

    if first_run:
        diff = ScheduleDiff(unchanged_count=0, updates=[], additions=[], removals=[])
        settings_changed = True
    else:
        diff = diff_schedules(
            prev_events,
            events,
            compare_start=compare_start,
            compare_end=compare_end,
        )
        prev_settings = prev_snapshot.get("settings", {}) if isinstance(prev_snapshot, dict) else {}
        settings_changed = (
            prev_settings.get("calendar_name") != calendar_name
            or int(prev_settings.get("alarm_minutes") or 0) != alarm_minutes
        )

    exact_events_changed = first_run or (
        [e.canonical_tuple() for e in prev_events] != [e.canonical_tuple() for e in events]
    )
    should_deploy = first_run or exact_events_changed or settings_changed
    do_publish = should_deploy or args.force_deploy

    ics_content = render_ics(
        events,
        calendar_name=calendar_name,
        alarm_minutes=alarm_minutes if alarm_minutes > 0 else None,
    )

    if args.ics_out is not None:
        args.ics_out.parent.mkdir(parents=True, exist_ok=True)
        args.ics_out.write_text(ics_content, encoding="utf-8", newline="")

    if pages_enabled and args.site_dir is not None and ics_filename is not None:
        write_site_dir(args.site_dir, ics_filename, ics_content)

    gist_published = False
    if gist_enabled and do_publish:
        publish_to_gist(
            gist_id,
            gist_token,
            ics_content,
            filename=gist_filename,
            session=gist_session,
        )
        gist_published = True
        print("已同步更新 Secret Gist 订阅文件。")

    new_snapshot = events_to_snapshot(
        events,
        start=start,
        end=end,
        calendar_name=calendar_name,
        alarm_minutes=alarm_minutes,
        preserve_history=preserve_history,
        history_retention_days=history_retention_days,
    )
    if args.snapshot_out is not None:
        args.snapshot_out.parent.mkdir(parents=True, exist_ok=True)
        args.snapshot_out.write_text(dump_snapshot_json(new_snapshot), encoding="utf-8")

    # Summary written to Actions UI respects redact_logs; private push notifications always get full details
    public_markdown = format_diff_markdown(
        diff,
        start=start,
        end=end,
        total_events=len(events),
        preserved_history_count=preserved_history_count,
        first_run=first_run,
        redact=redact_logs,
    )
    full_markdown = format_diff_markdown(
        diff,
        start=start,
        end=end,
        total_events=len(events),
        preserved_history_count=preserved_history_count,
        first_run=first_run,
        redact=False,
    )
    if args.summary_out is not None:
        args.summary_out.parent.mkdir(parents=True, exist_ok=True)
        with args.summary_out.open("a", encoding="utf-8") as fh:
            fh.write(public_markdown)

    print(
        f"查询窗口：{start.isoformat()} 至 {end.isoformat()}，"
        f"共导出 {len(events)} 门课程（其中保留历史 {preserved_history_count} 门）"
    )
    if first_run:
        print("首次同步：已生成初始快照。")
    else:
        print(format_diff_text(diff, redact=redact_logs))

    notified: list[str] = []
    if not first_run and not args.no_notify and diff.has_changes:
        notified = dispatch_notifications(diff, markdown=full_markdown, env=environ)
        if notified:
            print(f"已发送变更通知：{', '.join(notified)}")

    if args.github_output is not None:
        write_github_outputs(
            args.github_output,
            {
                "changed": "true" if diff.has_changes else "false",
                "should_deploy": "true" if should_deploy else "false",
                "deploy_pages": "true" if (pages_enabled and do_publish) else "false",
                "gist_published": "true" if gist_published else "false",
                "save_state": "true" if do_publish else "false",
                "first_run": "true" if first_run else "false",
                "event_count": str(len(events)),
                "preserved_history_count": str(preserved_history_count),
                "notified": ",".join(notified),
            },
        )

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run_cli(args)
    except (ScheduleError, OSError, KeyboardInterrupt) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
