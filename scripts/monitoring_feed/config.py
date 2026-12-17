"""Configuration loading for the standalone monitoring collector.

Secrets stay in the source package configuration files and are never copied
into generated output or printed in logs.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from common import DEFAULT_PLATFORM_DIR, DEFAULT_SOURCE_DIR, load_json


@dataclass
class SourceConfig:
    source_dir: Path
    platform_dir: Path
    weather: Dict[str, Any]
    seismic: Dict[str, Any]
    stations_config: Dict[str, Any]
    rtkrcv_exe: Path

    @property
    def stations(self) -> Dict[str, Dict[str, Any]]:
        stations = self.stations_config.get("stations")
        return stations if isinstance(stations, dict) else {}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def load_source_config(
    source_dir: Optional[Path] = None,
    platform_dir: Optional[Path] = None,
) -> SourceConfig:
    src = Path(source_dir) if source_dir else DEFAULT_SOURCE_DIR
    src = src.resolve()
    if not src.is_dir():
        raise FileNotFoundError(f"监测源目录不存在: {src}")

    weather = load_json(src / "weather_config.json")
    if not isinstance(weather, dict):
        raise FileNotFoundError(
            f"未找到气象配置: {src / 'weather_config.json'}"
        )

    seismic_file = load_json(src / "seismic_config.json", {}) or {}
    if not isinstance(seismic_file, dict):
        seismic_file = {}

    seismic: Dict[str, Any] = {
        "host": os.environ.get("MONITOR_SEISMIC_HOST")
        or os.environ.get("TCP_SENSOR_HOST")
        or "61.160.105.26",
        "port": _env_int(
            "MONITOR_SEISMIC_PORT",
            _env_int("TCP_SENSOR_PORT", 19091),
        ),
        "key": os.environ.get("SEISMIC_REG_KEY")
        or os.environ.get("MONITOR_SEISMIC_KEY")
        or str(seismic_file.get("key", "")).strip(),
        "project": os.environ.get("MONITOR_SEISMIC_PROJECT")
        or os.environ.get("TCP_SENSOR_PROJECT_NAME")
        or "yuxiao:20250313",
        "harvestId": _env_int(
            "MONITOR_SEISMIC_HARVEST_ID",
            _env_int("TCP_SENSOR_HARVEST_ID", 955555),
        ),
        "regType": 1,
    }
    if not seismic["key"]:
        raise ValueError(
            "未找到地震动注册 Key，请检查 seismic_config.json 或 SEISMIC_REG_KEY"
        )

    stations_path = src / "rtk_live" / "stations.json"
    stations_config = load_json(stations_path, {}) or {}
    if not isinstance(stations_config, dict) or not stations_config.get("stations"):
        raise FileNotFoundError(f"未找到有效 GNSS 测站配置: {stations_path}")

    rtkrcv = Path(
        os.environ.get(
            "MONITOR_RTKRCV_EXE",
            str(src / "rtk_live" / "rtkrcv" / "bin" / "rtkrcv.exe"),
        )
    )
    platform = Path(platform_dir) if platform_dir else DEFAULT_PLATFORM_DIR

    return SourceConfig(
        source_dir=src,
        platform_dir=platform.resolve(),
        weather=weather,
        seismic=seismic,
        stations_config=stations_config,
        rtkrcv_exe=rtkrcv,
    )