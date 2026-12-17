"""Shared helpers for the standalone monitoring data collector."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE_DIR = Path(
    os.environ.get(
        "MONITOR_SOURCE_DIR",
        r"E:\Projects\ZHLXT\算法\seismic-weather-monitor",
    )
)
DEFAULT_OUTPUT_DIR = Path(
    os.environ.get("MONITOR_OUTPUT_DIR", str(REPO_ROOT / "data" / "monitoring_feed"))
)
DEFAULT_PLATFORM_DIR = Path(
    os.environ.get("ZHLXT_PLATFORM_DIR", r"E:\Projects\ZHLXT\demo")
)

CST = timezone(timedelta(hours=8))
UTC = timezone.utc

_NTRIP_CRED_RE = re.compile(r"(://[^:\s/]+:)[^@\s]+@")
_NTRIP_PATH_CRED_RE = re.compile(r"([\w.-]+):([^@\s/]+)@([\w.-]+:\d+/)")
_ACCESS_KEY_RE = re.compile(r'("accessKey"\s*:\s*")[^"]+(")')
_ACCESS_ID_RE = re.compile(r'("accessId"\s*:\s*")[^"]+(")')
_SEISMIC_KEY_RE = re.compile(r'("key"\s*:\s*")[^"]+(")')


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    os.replace(str(tmp), str(path))


def write_json(path: Path, obj: Any) -> None:
    write_text(
        path,
        json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
    )


def utc_iso_from_ms(ms: int, timespec: str = "milliseconds") -> str:
    dt = datetime.fromtimestamp(ms / 1000.0, tz=UTC)
    return dt.isoformat(timespec=timespec).replace("+00:00", "Z")


def utc_minute_from_ms(ms: int) -> str:
    dt = datetime.fromtimestamp(ms / 1000.0, tz=UTC)
    return dt.strftime("%Y-%m-%d %H:%M")


def cst_display_from_ms(ms: int) -> str:
    dt = datetime.fromtimestamp(ms / 1000.0, tz=CST)
    return dt.strftime("%Y-%m-%d %H:%M")


def utc_now_iso() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def redact_text(text: str) -> str:
    text = _NTRIP_CRED_RE.sub(r"\1***@", text)
    text = _NTRIP_PATH_CRED_RE.sub(r"\1:***@\3", text)
    text = _ACCESS_KEY_RE.sub(r"\1***\2", text)
    text = _ACCESS_ID_RE.sub(r"\1***\2", text)
    text = _SEISMIC_KEY_RE.sub(r"\1***\2", text)
    return text


def redact_obj(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if str(key).lower() in {
                "key",
                "password",
                "passwd",
                "accesskey",
                "accessid",
                "token",
            }:
                out[key] = "***"
            else:
                out[key] = redact_obj(item)
        return out
    if isinstance(value, list):
        return [redact_obj(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def log(message: str) -> None:
    print(f"[monitoring-feed] {message}", flush=True)