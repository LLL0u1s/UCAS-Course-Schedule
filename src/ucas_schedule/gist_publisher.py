"""Publish generated ICS content to a GitHub Secret Gist."""

from __future__ import annotations

import re
from typing import Any

import requests

from .client import ScheduleError

DEFAULT_GIST_FILENAME = "course.ics"
SAFE_GIST_ID_RE = re.compile(r"^[A-Za-z0-9]{8,64}$")
SAFE_GIST_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def sanitize_gist_filename(filename: str | None) -> str:
    cleaned = (filename or "").strip() or DEFAULT_GIST_FILENAME
    if not SAFE_GIST_FILENAME_RE.match(cleaned) or cleaned in {".", ".."}:
        raise ScheduleError("GIST_FILENAME 格式无效（仅允许字母、数字、点、下划线和连字符）")
    return cleaned


def publish_to_gist(
    gist_id: str,
    gist_token: str,
    ics_content: str,
    *,
    filename: str = DEFAULT_GIST_FILENAME,
    session: Any | None = None,
    timeout: float = 20.0,
) -> str:
    """Update an existing GitHub Gist with the latest ICS content.

    Returns the permanent unversioned raw URL that always serves the latest revision.
    """
    cleaned_id = gist_id.strip()
    cleaned_token = gist_token.strip()
    if not SAFE_GIST_ID_RE.match(cleaned_id):
        raise ScheduleError("GIST_ID 格式无效（请填入 Gist 链接末尾的 20–32 位 ID）")
    if not cleaned_token:
        raise ScheduleError("使用 Secret Gist 发布模式时必须设置 GIST_TOKEN（需具备 gist 权限）")
    safe_filename = sanitize_gist_filename(filename)

    client = session or requests
    url = f"https://api.github.com/gists/{cleaned_id}"
    try:
        response = client.patch(
            url,
            headers={
                "Authorization": f"Bearer {cleaned_token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            json={"files": {safe_filename: {"content": ics_content}}},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise ScheduleError(f"更新 Secret Gist 失败：{exc}") from exc

    if getattr(response, "status_code", 0) != 200:
        raise ScheduleError(
            f"更新 Secret Gist 失败：HTTP {response.status_code}（请检查 GIST_ID 是否正确及 GIST_TOKEN 是否拥有 gist 权限）"
        )

    try:
        payload = response.json()
    except (ValueError, requests.JSONDecodeError):
        payload = {}

    owner = payload.get("owner", {}).get("login") if isinstance(payload, dict) else None
    if isinstance(owner, str) and owner.strip():
        return f"https://gist.githubusercontent.com/{owner.strip()}/{cleaned_id}/raw/{safe_filename}"
    return f"https://gist.githubusercontent.com/raw/{cleaned_id}/{safe_filename}"
