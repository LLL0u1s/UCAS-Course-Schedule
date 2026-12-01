"""Optional push notifications (Bark, ntfy, generic Webhook) on schedule changes."""

from __future__ import annotations

import os
import sys
from typing import Any, Mapping
from urllib.parse import urlparse

import requests

from .diff import ScheduleDiff, format_diff_text

DEFAULT_NOTIFY_TIMEOUT = 15.0


def send_bark(
    bark_url: str,
    title: str,
    body: str,
    *,
    session: Any | None = None,
    timeout: float = DEFAULT_NOTIFY_TIMEOUT,
) -> None:
    """Send a push notification via Bark (supports official api.day.app and self-hosted)."""
    url = bark_url.strip().rstrip("/")
    if not url:
        return
    client = session or requests
    response = client.post(
        url,
        json={
            "title": title,
            "body": body,
            "group": "UCAS课表",
        },
        timeout=timeout,
    )
    if getattr(response, "status_code", 0) >= 400:
        raise RuntimeError(f"Bark 返回 HTTP {response.status_code}")


def send_ntfy(
    ntfy_url: str,
    title: str,
    body: str,
    *,
    token: str = "",
    session: Any | None = None,
    timeout: float = DEFAULT_NOTIFY_TIMEOUT,
) -> None:
    """Send a push notification via ntfy (supports UTF-8 titles via JSON publish)."""
    url = ntfy_url.strip().rstrip("/")
    if not url:
        return
    headers: dict[str, str] = {}
    if token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"

    client = session or requests
    parsed = urlparse(url)
    path_segments = [seg for seg in parsed.path.split("/") if seg]
    if len(path_segments) == 1:
        root_url = f"{parsed.scheme}://{parsed.netloc}/"
        response = client.post(
            root_url,
            json={
                "topic": path_segments[0],
                "title": title,
                "message": body,
                "tags": ["calendar"],
            },
            headers=headers,
            timeout=timeout,
        )
    else:
        headers["Title"] = "UCAS Course Schedule Update"
        headers["Tags"] = "calendar"
        response = client.post(
            url,
            data=f"{title}\n{body}".encode("utf-8"),
            headers=headers,
            timeout=timeout,
        )

    if getattr(response, "status_code", 0) >= 400:
        raise RuntimeError(f"ntfy 返回 HTTP {response.status_code}")


def send_webhook(
    webhook_url: str,
    title: str,
    body: str,
    *,
    diff: ScheduleDiff,
    markdown: str,
    session: Any | None = None,
    timeout: float = DEFAULT_NOTIFY_TIMEOUT,
) -> None:
    """Send a JSON payload to a generic webhook endpoint."""
    url = webhook_url.strip()
    if not url:
        return
    client = session or requests
    response = client.post(
        url,
        json={
            "title": title,
            "body": body,
            "markdown": markdown,
            "stats": {
                "unchanged": diff.unchanged_count,
                "updated": len(diff.updates),
                "added": len(diff.additions),
                "removed": len(diff.removals),
            },
        },
        timeout=timeout,
    )
    if getattr(response, "status_code", 0) >= 400:
        raise RuntimeError(f"Webhook 返回 HTTP {response.status_code}")


def dispatch_notifications(
    diff: ScheduleDiff,
    *,
    markdown: str,
    env: Mapping[str, str] | None = None,
    session: Any | None = None,
) -> list[str]:
    """Send configured notifications when schedule changes occur. Never raises on failure."""
    if not diff.has_changes:
        return []

    environ = os.environ if env is None else env
    title = f"UCAS 课表变动（{diff.change_count} 项）"
    body = format_diff_text(diff, max_lines=5, redact=False)
    sent: list[str] = []

    bark_url = environ.get("BARK_URL", "").strip()
    if bark_url:
        try:
            send_bark(bark_url, title, body, session=session)
            sent.append("bark")
        except Exception as exc:  # noqa: BLE001
            print(f"警告：Bark 推送失败（不影响课表发布）：{exc}", file=sys.stderr)

    ntfy_url = environ.get("NTFY_URL", "").strip()
    if ntfy_url:
        try:
            send_ntfy(
                ntfy_url,
                title,
                body,
                token=environ.get("NTFY_TOKEN", ""),
                session=session,
            )
            sent.append("ntfy")
        except Exception as exc:  # noqa: BLE001
            print(f"警告：ntfy 推送失败（不影响课表发布）：{exc}", file=sys.stderr)

    webhook_url = environ.get("WEBHOOK_URL", "").strip()
    if webhook_url:
        try:
            send_webhook(
                webhook_url,
                title,
                body,
                diff=diff,
                markdown=markdown,
                session=session,
            )
            sent.append("webhook")
        except Exception as exc:  # noqa: BLE001
            print(f"警告：Webhook 推送失败（不影响课表发布）：{exc}", file=sys.stderr)

    return sent
