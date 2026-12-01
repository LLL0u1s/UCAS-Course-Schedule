"""Minimal UCAS iClass client for login and weekly schedule queries."""

from __future__ import annotations

import os
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import quote, urlencode

import requests

VERIFICATION_URL = (
    "http://iclass.ucas.edu.cn:88/ve/webservices/mobileCheck.shtml?"
    "method=mobileLogin&username=${0}&password=${1}&lx=${2}"
)

DEFAULT_CORE_BASE_URL = "https://iclass.ucas.edu.cn:8181"
DEFAULT_APP_USER_AGENT = "student_iphone/5.37 (iPhone; iOS 26.6.1; Scale/3.00)"
DEFAULT_ACCEPT_LANGUAGE = "zh-Hans-HK;q=1, yue-Hant-HK;q=0.9, en-HK;q=0.8"
DEFAULT_TIMEOUT_SECONDS = 20.0
DEFAULT_MAX_RETRIES = 3


class ScheduleError(RuntimeError):
    """A user-facing schedule fetch or export error."""


@dataclass(frozen=True)
class UCASConfig:
    username: str
    password: str
    core_base_url: str = DEFAULT_CORE_BASE_URL
    app_user_agent: str = DEFAULT_APP_USER_AGENT
    accept_language: str = DEFAULT_ACCEPT_LANGUAGE
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_retries: int = DEFAULT_MAX_RETRIES


def _clean_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _parse_positive_float(value: Any, name: str, default: float) -> float:
    if value is None or value == "":
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ScheduleError(f"配置项无效（需为正数）：{name}") from exc
    if parsed <= 0:
        raise ScheduleError(f"配置项无效（需为正数）：{name}")
    return parsed


def _parse_non_negative_int(value: Any, name: str, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ScheduleError(f"配置项无效（需为非负整数）：{name}") from exc
    if parsed < 0:
        raise ScheduleError(f"配置项无效（需为非负整数）：{name}")
    return parsed


def load_config(
    path: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> UCASConfig:
    """Load UCAS credentials and network settings from optional TOML + environment overrides."""
    environ = os.environ if env is None else env
    raw: dict[str, Any] = {}
    if path is not None:
        try:
            with path.open("rb") as fh:
                raw = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ScheduleError(f"无法读取配置文件 {path}: {exc}") from exc

    account = raw.get("account") if isinstance(raw.get("account"), Mapping) else {}
    device = raw.get("device") if isinstance(raw.get("device"), Mapping) else {}
    network = raw.get("network") if isinstance(raw.get("network"), Mapping) else {}

    username = _clean_str(environ.get("UCAS_USERNAME")) or _clean_str(account.get("username"))
    password = _clean_str(environ.get("UCAS_PASSWORD")) or _clean_str(account.get("password"))
    if not username or not password:
        raise ScheduleError("缺少 UCAS 学号或密码（请设置 UCAS_USERNAME / UCAS_PASSWORD 或提供 --config）")

    core_base_url = (
        _clean_str(environ.get("UCAS_CORE_BASE_URL"))
        or _clean_str(network.get("core_base_url"))
        or DEFAULT_CORE_BASE_URL
    ).rstrip("/")
    app_user_agent = (
        _clean_str(environ.get("UCAS_APP_USER_AGENT"))
        or _clean_str(device.get("app_user_agent"))
        or DEFAULT_APP_USER_AGENT
    )
    accept_language = (
        _clean_str(environ.get("UCAS_ACCEPT_LANGUAGE"))
        or _clean_str(device.get("accept_language"))
        or DEFAULT_ACCEPT_LANGUAGE
    )
    timeout_seconds = _parse_positive_float(
        environ.get("UCAS_TIMEOUT_SECONDS") or network.get("timeout_seconds"),
        "timeout_seconds",
        DEFAULT_TIMEOUT_SECONDS,
    )
    max_retries = _parse_non_negative_int(
        environ.get("UCAS_MAX_RETRIES") or network.get("max_retries"),
        "max_retries",
        DEFAULT_MAX_RETRIES,
    )

    return UCASConfig(
        username=username,
        password=password,
        core_base_url=core_base_url,
        app_user_agent=app_user_agent,
        accept_language=accept_language,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
    )


def _form_body(fields: Iterable[tuple[str, Any]]) -> str:
    # Keep '/' and '?' unescaped inside verificationUrl to match the iOS client.
    return urlencode(list(fields), quote_via=quote, safe="/?")


def _json_object(response: Any, label: str) -> dict[str, Any]:
    try:
        payload = response.json()
    except (ValueError, requests.JSONDecodeError) as exc:
        raise ScheduleError(f"{label}返回的不是有效 JSON") from exc
    if not isinstance(payload, dict):
        raise ScheduleError(f"{label}返回结构无效")
    return payload


class UCASClient:
    def __init__(
        self,
        config: UCASConfig,
        session: requests.Session | Any | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.config = config
        self.session = session or requests.Session()
        self.sleep_fn = sleep_fn or time.sleep
        self.user_id: str | None = None
        self.session_id: str | None = None

    def _headers(self, *, authenticated: bool = True) -> dict[str, str]:
        headers: dict[str, str] = {}
        if authenticated:
            if not self.session_id:
                raise ScheduleError("尚未登录，无法生成认证请求")
            headers["sessionId"] = self.session_id
        headers.update(
            {
                "Content-Type": "application/x-www-form-urlencoded",
                "Connection": "keep-alive",
                "Accept": "*/*",
                "User-Agent": self.config.app_user_agent,
                "Accept-Language": self.config.accept_language,
                "Accept-Encoding": "gzip, deflate, br",
            }
        )
        return headers

    def _request(self, method: str, url: str, **kwargs: Any) -> Any:
        kwargs.setdefault("timeout", self.config.timeout_seconds)
        attempts = self.config.max_retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                response = self.session.request(method, url, **kwargs)
            except requests.RequestException as exc:
                last_error = exc
                if attempt < attempts - 1:
                    self.sleep_fn(min(2.0**attempt, 8.0))
                    continue
                raise ScheduleError(f"网络请求失败：{method} {url}: {exc}") from exc

            if getattr(response, "status_code", 0) >= 500 and attempt < attempts - 1:
                self.sleep_fn(min(2.0**attempt, 8.0))
                continue
            return response

        raise ScheduleError(f"网络请求失败：{method} {url}: {last_error}")

    def login(self) -> dict[str, Any]:
        url = f"{self.config.core_base_url}/app/user/login.action"
        body = _form_body(
            (
                ("password", self.config.password),
                ("phone", self.config.username),
                ("userLevel", "1"),
                ("verificationType", "1"),
                ("verificationUrl", VERIFICATION_URL),
            )
        )
        response = self._request(
            "POST",
            url,
            headers=self._headers(authenticated=False),
            data=body,
        )
        if response.status_code != 200:
            raise ScheduleError(f"登录请求失败：HTTP {response.status_code}")
        payload = _json_object(response, "登录接口")
        result = payload.get("result")
        if payload.get("STATUS") != "0" or not isinstance(result, dict):
            raise ScheduleError(f"登录失败：{payload.get('INFO') or payload.get('msg') or '未知错误'}")
        user_id = result.get("id")
        session_id = result.get("sessionId")
        if not user_id or not session_id:
            raise ScheduleError("登录响应缺少 id 或 sessionId")
        self.user_id = str(user_id)
        self.session_id = str(session_id)
        return payload

    def fetch_week_schedule(self, monday: str) -> list[dict[str, Any]]:
        """Fetch the seven daily schedule containers for a Monday (YYYYMMDD)."""
        if not self.user_id:
            raise ScheduleError("尚未登录")
        response = self._request(
            "POST",
            f"{self.config.core_base_url}//app/course/get_stu_course_sched_week.action",
            headers=self._headers(authenticated=True),
            data=_form_body((("dateStr", monday), ("id", self.user_id))),
        )
        if response.status_code != 200:
            raise ScheduleError(f"周课表查询失败（{monday}）：HTTP {response.status_code}")
        payload = _json_object(response, "周课表接口")
        result = payload.get("result")
        if payload.get("STATUS") != "0" or not isinstance(result, list):
            raise ScheduleError(
                f"周课表查询失败（{monday}）：{payload.get('INFO') or payload.get('msg') or '返回结构无效'}"
            )
        if any(not isinstance(day, dict) or not isinstance(day.get("schedData"), list) for day in result):
            raise ScheduleError(f"周课表返回结构无效（{monday}）")
        return result
