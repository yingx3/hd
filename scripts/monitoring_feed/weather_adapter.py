"""SenseCAP CHGS01 adapter that emits platform-ready weather JSON."""
from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common import (
    cst_display_from_ms,
    log,
    safe_float,
    utc_iso_from_ms,
    utc_now_iso,
    write_json,
)
from config import SourceConfig

DEFAULT_API_BASE = "https://sensecap.seeed.cn/openapi"

# measurement_id -> (friendly name, platform field, unit, decimals)
METRIC_META: Dict[str, Dict[str, Any]] = {
    "4097": {"name": "airTemp", "field": "temperature_c", "unit": "℃", "digits": 1},
    "4098": {"name": "humidity", "field": "humidity_pct", "unit": "%", "digits": 1},
    "4099": {"name": "light", "field": "light_lux", "unit": "Lux", "digits": 0},
    "4101": {"name": "pressure", "field": "pressure_hpa", "unit": "hPa", "digits": 1},
    "4104": {"name": "windDir", "field": "wind_direction_deg", "unit": "°", "digits": 1},
    "4105": {"name": "windSpeed", "field": "wind_speed_ms", "unit": "m/s", "digits": 1},
    "4113": {"name": "rainHourly", "field": "rain_hourly_mm", "unit": "mm/h", "digits": 2},
    "4213": {"name": "rainTotal", "field": "rain_total_mm", "unit": "mm", "digits": 2},
}


def parse_iso_to_ms(value: str) -> int:
    text = str(value).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def normalize_metric_value(measurement_id: str, raw_value: Any) -> Optional[float]:
    value = safe_float(raw_value)
    if value is None:
        return None
    meta = METRIC_META.get(str(measurement_id), {})
    digits = int(meta.get("digits", 2))
    # SenseCAP S700 pressure arrives in Pa (~78540); platform expects hPa.
    if str(measurement_id) == "4101" and value > 2000:
        value /= 100.0
    rounded = round(value, digits)
    return int(rounded) if digits == 0 else rounded


def parse_latest_response(raw_json: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Return {measurement_id: {value, timestampMs}} from view_latest_telemetry_data."""
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(raw_json, dict) or str(raw_json.get("code")) != "0":
        return out
    channels = raw_json.get("data")
    if not isinstance(channels, list):
        return out
    for channel in channels:
        if not isinstance(channel, dict):
            continue
        points = channel.get("points")
        if not isinstance(points, list):
            continue
        for point in points:
            if not isinstance(point, dict):
                continue
            mid = str(point.get("measurement_id", "")).strip()
            value = normalize_metric_value(mid, point.get("measurement_value"))
            ts_raw = point.get("time")
            if not mid or value is None or not ts_raw:
                continue
            ts_ms = parse_iso_to_ms(str(ts_raw))
            prev = out.get(mid)
            if prev is None or ts_ms >= prev["timestampMs"]:
                out[mid] = {"value": value, "timestampMs": ts_ms}
    return out


def parse_history_response(raw_json: Dict[str, Any]) -> Dict[str, List[List[Any]]]:
    """Parse list_telemetry_data into {measurement_id: [[ts_ms, value], ...]}."""
    out: Dict[str, Dict[int, float]] = {}
    if not isinstance(raw_json, dict) or str(raw_json.get("code")) != "0":
        return {}
    data = raw_json.get("data")
    if isinstance(data, dict):
        rows = data.get("list")
        if isinstance(rows, list) and len(rows) >= 2:
            headers, series_list = rows[0], rows[1]
            if isinstance(headers, list) and isinstance(series_list, list):
                for header, points in zip(headers, series_list):
                    if not isinstance(header, (list, tuple)) or len(header) < 2:
                        continue
                    mid = str(header[1]).strip()
                    if not mid or not isinstance(points, list):
                        continue
                    bucket = out.setdefault(mid, {})
                    for point in points:
                        if not isinstance(point, (list, tuple)) or len(point) < 2:
                            continue
                        value = normalize_metric_value(mid, point[0])
                        if value is None or not point[1]:
                            continue
                        ts_ms = parse_iso_to_ms(str(point[1]))
                        bucket[ts_ms] = value
    elif isinstance(data, list):
        # Some SenseCAP deployments return a flat point list; accept it too.
        for point in data:
            if not isinstance(point, dict):
                continue
            mid = str(point.get("measurement_id", "")).strip()
            value = normalize_metric_value(mid, point.get("measurement_value"))
            ts_raw = point.get("time")
            if not mid or value is None or not ts_raw:
                continue
            out.setdefault(mid, {})[parse_iso_to_ms(str(ts_raw))] = value

    return {
        mid: [[ts, mapping[ts]] for ts in sorted(mapping)]
        for mid, mapping in out.items()
        if mapping
    }


def merge_series(
    existing: Dict[str, List[List[Any]]],
    incoming: Dict[str, List[List[Any]]],
    min_ts_ms: Optional[int] = None,
) -> Dict[str, List[List[Any]]]:
    by_metric: Dict[str, Dict[int, float]] = {}
    for source in (existing, incoming):
        for mid, points in (source or {}).items():
            bucket = by_metric.setdefault(mid, {})
            for ts, value in points:
                if min_ts_ms is not None and int(ts) < min_ts_ms:
                    continue
                bucket[int(ts)] = float(value)
    return {
        mid: [[ts, values[ts]] for ts in sorted(values)]
        for mid, values in by_metric.items()
        if values
    }


class SenseCAPClient:
    """Synchronous SenseCAP OpenAPI client using Basic Auth."""

    def __init__(self, config: Dict[str, Any]) -> None:
        self.config = config
        self._direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._default_opener = urllib.request.build_opener()

    def _request_json(self, endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
        access_id = str(self.config.get("accessId", "")).strip()
        access_key = str(self.config.get("accessKey", "")).strip()
        if not access_id or not access_key:
            raise RuntimeError("Missing SenseCAP Access ID or Access Key")
        base = str(self.config.get("apiBase") or DEFAULT_API_BASE).rstrip("/")
        query = urllib.parse.urlencode(
            {key: value for key, value in params.items() if value is not None and value != ""}
        )
        url = f"{base}/{endpoint.lstrip('/')}?{query}"
        token = base64.b64encode(f"{access_id}:{access_key}".encode("utf-8")).decode("ascii")
        request = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Basic {token}",
                "Accept": "application/json",
                "User-Agent": "zhltx-monitoring-feed/1.0",
            },
        )

        last_error: Optional[Exception] = None
        for opener in (self._direct_opener, self._default_opener):
            try:
                with opener.open(request, timeout=15.0) as response:
                    payload = response.read().decode("utf-8", errors="replace")
                parsed = json.loads(payload)
                if str(parsed.get("code")) != "0":
                    raise RuntimeError(
                        f"SenseCAP API error code={parsed.get('code')} msg={parsed.get('msg')}"
                    )
                return parsed
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"HTTP {exc.code}: {body[:200]}") from exc
            except Exception as exc:  # try proxy fallback, then surface last error
                last_error = exc
        raise RuntimeError(f"SenseCAP request failed: {last_error}")

    def fetch_latest(self) -> Dict[str, Dict[str, Any]]:
        raw = self._request_json(
            "view_latest_telemetry_data",
            {
                "device_eui": self.config["deviceEui"],
                "channel_index": self.config.get("channelIndex", "20"),
            },
        )
        return parse_latest_response(raw)

    def fetch_history(
        self,
        hours: int = 24,
        now_ms: Optional[int] = None,
    ) -> Dict[str, List[List[Any]]]:
        end_ms = int(now_ms if now_ms is not None else time.time() * 1000)
        start_ms = end_ms - max(1, int(hours)) * 3600 * 1000
        cursor_end_ms = end_ms
        merged: Dict[str, List[List[Any]]] = {}
        for _ in range(8):
            if cursor_end_ms <= start_ms:
                break
            raw = self._request_json(
                "list_telemetry_data",
                {
                    "device_eui": self.config["deviceEui"],
                    "channel_index": self.config.get("channelIndex", "20"),
                    "time_start": start_ms,
                    "time_end": cursor_end_ms,
                    "limit": 2000,
                },
            )
            page = parse_history_response(raw)
            if not page:
                break
            merged = merge_series(merged, page, min_ts_ms=start_ms)
            max_len = max((len(points) for points in page.values()), default=0)
            earliest_page_ts = min(
                (points[0][0] for points in page.values() if points),
                default=cursor_end_ms,
            )
            if max_len < 245 or earliest_page_ts <= start_ms + 300_000:
                break
            if earliest_page_ts >= cursor_end_ms:
                break
            cursor_end_ms = earliest_page_ts - 1
        return merged


def _merge_history_with_latest(
    history: Dict[str, List[List[Any]]],
    latest: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[int, float]]:
    by_metric: Dict[str, Dict[int, float]] = {}
    for mid, points in history.items():
        bucket = by_metric.setdefault(mid, {})
        for ts, value in points:
            bucket[int(ts)] = float(value)
    for mid, entry in latest.items():
        by_metric.setdefault(mid, {})[int(entry["timestampMs"])] = float(entry["value"])
    return by_metric


def build_platform_observations(
    history: Dict[str, List[List[Any]]],
    latest: Dict[str, Dict[str, Any]],
    weather_config: Dict[str, Any],
    station_id: str,
    bucket_ms: int = 300_000,
) -> Tuple[List[Dict[str, Any]], int]:
    """Build observations accepted by POST /weather/ingest.

    Points are grouped into 5-minute buckets so all SenseCAP metrics from one
    upload become one weather_obs row.
    """
    by_metric = _merge_history_with_latest(history, latest)
    buckets: Dict[int, Dict[str, Tuple[int, float]]] = {}
    for mid, points in by_metric.items():
        for ts, value in points.items():
            key = (ts // bucket_ms) * bucket_ms
            values = buckets.setdefault(key, {})
            prev = values.get(mid)
            if prev is None or ts >= prev[0]:
                values[mid] = (ts, value)

    observations: List[Dict[str, Any]] = []
    latest_obs_ms = 0
    for key in sorted(buckets):
        values = buckets[key]
        obs_ms = max(ts for ts, _ in values.values())
        latest_obs_ms = max(latest_obs_ms, obs_ms)
        metric_values = {mid: value for mid, (_, value) in values.items()}

        def pick(*ids: str) -> Optional[float]:
            for mid in ids:
                if mid in metric_values:
                    return round(float(metric_values[mid]), 2)
            return None

        precipitation = pick("4113")
        if precipitation is None:
            precipitation = pick("4213")

        raw = {
            "deviceEui": weather_config.get("deviceEui"),
            "deviceName": weather_config.get("deviceName"),
            "channelIndex": str(weather_config.get("channelIndex", "20")),
            "measurements": {
                mid: {
                    "name": METRIC_META.get(mid, {}).get("name", mid),
                    "value": value,
                    "unit": METRIC_META.get(mid, {}).get("unit"),
                }
                for mid, value in sorted(metric_values.items())
            },
        }
        observations.append(
            {
                "station_id": station_id,
                "obs_time": utc_iso_from_ms(obs_ms),
                "temperature_c": pick("4097"),
                "precipitation_mm": precipitation,
                "wind_speed_ms": pick("4105"),
                "wind_direction_deg": pick("4104"),
                "humidity_pct": pick("4098"),
                "weather_code": None,
                "source": "sensecap-chgs01",
                "raw": raw,
            }
        )
    return observations, latest_obs_ms


def collect_weather(
    cfg: SourceConfig,
    output_dir: Path,
    hours: int = 24,
    station_id: Optional[str] = None,
) -> Dict[str, Any]:
    weather_dir = output_dir / "weather"
    weather_dir.mkdir(parents=True, exist_ok=True)
    station = (
        station_id
        or str(cfg.weather.get("deviceName") or "").strip()
        or "CHGS01"
    )
    hours = max(1, min(int(hours), 24))

    client = SenseCAPClient(cfg.weather)
    log(f"气象: 获取 CHGS01 最新值与近 {hours}h 历史...")
    latest = client.fetch_latest()
    history = client.fetch_history(hours)
    if not latest and not history:
        raise RuntimeError("SenseCAP 未返回任何气象数据")

    observations, latest_obs_ms = build_platform_observations(
        history, latest, cfg.weather, station
    )
    if not observations:
        raise RuntimeError("SenseCAP 数据无法转换成平台格式")

    ingest_payload = {
        "source": "sensecap-chgs01",
        "station_id": station,
        "generated_at": utc_now_iso(),
        "observations": observations,
    }
    write_json(weather_dir / "weather_ingest.json", ingest_payload)

    latest_obs = observations[-1]
    obs_time = latest_obs["obs_time"]
    latest_obs_ms = int(parse_iso_to_ms(obs_time))
    realtime_observation = {
        "station_id": latest_obs["station_id"],
        "obs_time_display": cst_display_from_ms(latest_obs_ms),
        "temperature_c": latest_obs["temperature_c"],
        "precipitation_mm": latest_obs["precipitation_mm"],
        "wind_speed_ms": latest_obs["wind_speed_ms"],
        "wind_direction_deg": latest_obs["wind_direction_deg"],
        "humidity_pct": latest_obs["humidity_pct"],
        "weather_code": latest_obs["weather_code"],
        "source": latest_obs["source"],
        "collected_at": utc_now_iso(),
    }
    write_json(
        weather_dir / "weather_realtime.json",
        {"found": True, "observation": realtime_observation},
    )

    full_metrics: Dict[str, Any] = {}
    latest_ts_by_mid: Dict[str, int] = {}
    for mid, entry in latest.items():
        latest_ts_by_mid[mid] = int(entry["timestampMs"])
    for mid, points in history.items():
        if points:
            ts, value = points[-1]
            if mid not in latest_ts_by_mid or int(ts) > latest_ts_by_mid[mid]:
                latest_ts_by_mid[mid] = int(ts)
                latest[mid] = {"value": value, "timestampMs": int(ts)}
    for mid, meta in METRIC_META.items():
        if mid in latest:
            full_metrics[meta["field"]] = latest[mid]["value"]
    write_json(
        weather_dir / "weather_latest_full.json",
        {
            "deviceName": cfg.weather.get("deviceName"),
            "deviceEui": cfg.weather.get("deviceEui"),
            "channelIndex": str(cfg.weather.get("channelIndex", "20")),
            "latitude": cfg.weather.get("latitude"),
            "longitude": cfg.weather.get("longitude"),
            "observedAt": utc_iso_from_ms(max(latest_ts_by_mid.values()))
            if latest_ts_by_mid
            else None,
            "metrics": full_metrics,
            "metricUnits": {
                meta["field"]: meta["unit"] for meta in METRIC_META.values()
            },
        },
    )
    write_json(
        weather_dir / "weather_station.json",
        {
            "ID": station,
            "NAME": station,
            "COUNTYNAME": "",
            "LON": cfg.weather.get("longitude"),
            "LAT": cfg.weather.get("latitude"),
            "deviceEui": cfg.weather.get("deviceEui"),
            "deviceName": cfg.weather.get("deviceName"),
        },
    )

    log(
        f"气象: 完成，平台观测 {len(observations)} 条，最新 {realtime_observation['obs_time_display']}"
    )
    return {
        "ok": True,
        "stationId": station,
        "observations": len(observations),
        "historyMetrics": len(history),
        "latestObservedAt": obs_time,
        "latestObservedAtCst": realtime_observation["obs_time_display"],
        "latestValues": {
            key: realtime_observation[key]
            for key in (
                "temperature_c",
                "humidity_pct",
                "precipitation_mm",
                "wind_speed_ms",
                "wind_direction_deg",
            )
        },
        "files": {
            "platformIngestBody": "weather/weather_ingest.json",
            "platformRealtimeShape": "weather/weather_realtime.json",
            "latestFull": "weather/weather_latest_full.json",
            "stationMetadata": "weather/weather_station.json",
        },
    }