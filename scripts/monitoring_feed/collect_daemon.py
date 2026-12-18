"""Long-running monitoring collector daemon.

Keeps Weather/SenseCAP polling, seismic TCP streaming and GNSS rtkrcv processes
alive continuously. Live files stay compatible with the existing frontend;
append-only JSONL spool files are consumed by the Node maintenance worker for
PostgreSQL history and 7-day retention.

The original one-shot collect.py mode is intentionally kept unchanged.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    DEFAULT_OUTPUT_DIR,
    load_json,
    log,
    safe_float,
    utc_now_iso,
    write_json,
)
from config import SourceConfig, load_source_config  # noqa: E402
from gnss_adapter import (  # noqa: E402
    _free_port,
    _port_open,
    _safe_rmtree,
    parse_monitor_line,
)
from seismic_adapter import (  # noqa: E402
    CHANNEL_ORDER,
    DEFAULT_DEVICE_FALLBACK,
    DEFAULT_DEVICE_ID,
    DEFAULT_MAX_POINTS_PER_FILE,
    SAMPLE_INTERVAL_MS,
    SAMPLE_RATE,
    FrameParser,
    _next_wave_path,
    _utc_file_stamp,
    _valid_coord,
    build_registration_packet,
)
from weather_adapter import collect_weather  # noqa: E402


def utc_now_precise() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def utc_date_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def acquire_single_instance_lock(lock_path: Path):
    """Acquire an OS-level lock so server.js and manual starts cannot duplicate the daemon."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    try:
        handle.seek(0)
        if handle.read(1) == b"":
            handle.seek(0)
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        try:
            handle.close()
        except OSError:
            pass
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()).encode("ascii"))
    handle.flush()
    return handle


class DailyJsonlWriter:
    """Thread-safe append-only JSONL writer rotating by UTC date."""

    def __init__(self, base_dir: Path, prefix: str) -> None:
        self.base_dir = base_dir
        self.prefix = prefix
        self._date: Optional[str] = None
        self._handle = None
        self._lock = threading.Lock()

    def _ensure_open(self) -> None:
        date = utc_date_stamp()
        if self._handle is not None and self._date == date:
            return
        if self._handle is not None:
            self._handle.close()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        path = self.base_dir / f"{self.prefix}_{date}.jsonl"
        self._handle = path.open("a", encoding="utf-8", newline="\n")
        self._date = date

    def write(self, obj: Dict[str, Any]) -> None:
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._ensure_open()
            self._handle.write(line + "\n")
            self._handle.flush()

    def close(self) -> None:
        with self._lock:
            if self._handle is not None:
                self._handle.close()
                self._handle = None
            self._date = None


class ContinuousWaveWriter:
    """Rolling CSV writer for seismic 250 Hz channels."""

    def __init__(
        self,
        dzd_dir: Path,
        seismic_dir: Path,
        device_id: int,
        max_points: int = DEFAULT_MAX_POINTS_PER_FILE,
    ) -> None:
        self.dzd_dir = dzd_dir
        self.seismic_dir = seismic_dir
        self.device_id = int(device_id)
        self.max_points = max(1, int(max_points))
        self.active: Dict[str, Dict[str, Any]] = {}
        self.recent_files: deque[Dict[str, Any]] = deque(maxlen=200)
        self.last_full: Dict[str, Dict[str, Any]] = {}
        self.last_any: Dict[str, Dict[str, Any]] = {}
        self.completed_writer = DailyJsonlWriter(seismic_dir, "waveforms")
        self._lock = threading.Lock()
        self.dzd_dir.mkdir(parents=True, exist_ok=True)
        self._load_manifest_history()

    def _load_manifest_history(self) -> None:
        manifest = load_json(self.seismic_dir / "dzd_files_manifest.json", {}) or {}
        files = manifest.get("data")
        if not isinstance(files, list):
            return
        for meta in files:
            if not isinstance(meta, dict) or not meta.get("name"):
                continue
            normalized = {
                **meta,
                "file_name": meta.get("name"),
                "device_id": str(meta.get("device_id") or self.device_id),
                "direction": str(meta.get("direction") or "").upper(),
                "start_time_ms": int(meta.get("startTime") or 0),
                "end_time_ms": int(meta.get("endTime") or 0),
                "point_count": int(meta.get("points") or 0),
                "file_mtime_ms": int(meta.get("mtime") or 0),
            }
            self._remember(normalized, persist=False)

    def _remember(self, meta: Dict[str, Any], persist: bool = True) -> None:
        direction = str(meta.get("direction") or "").upper()
        if not direction:
            return
        if persist:
            self.recent_files.appendleft(meta)
        else:
            self.recent_files.append(meta)
        current_any = self.last_any.get(direction)
        if current_any is None or int(meta.get("file_mtime_ms") or 0) >= int(
            current_any.get("file_mtime_ms") or 0
        ):
            self.last_any[direction] = meta
        if int(meta.get("point_count") or 0) >= self.max_points:
            current_full = self.last_full.get(direction)
            if current_full is None or int(meta.get("file_mtime_ms") or 0) >= int(
                current_full.get("file_mtime_ms") or 0
            ):
                self.last_full[direction] = meta

    def _open_channel(self, channel: str, start_ms: int) -> None:
        path = _next_wave_path(self.dzd_dir, channel, start_ms)
        handle = path.open("w", encoding="utf-8", newline="")
        handle.write("Timestamp,Direction,Voltage_mV\n")
        handle.flush()
        self.active[channel] = {
            "path": path,
            "handle": handle,
            "direction": channel,
            "start_ms": int(start_ms),
            "last_ms": int(start_ms),
            "points": 0,
            "min": None,
            "max": None,
            "sum": 0.0,
            "sum_sq": 0.0,
        }

    def write_frame(self, channel: str, start_ms: int, samples: List[float]) -> None:
        if not samples:
            return
        with self._lock:
            state = self.active.get(channel)
            if state is None:
                self._open_channel(channel, start_ms)
                state = self.active[channel]
            lines = []
            base = int(start_ms)
            for index, voltage in enumerate(samples):
                value = float(voltage)
                ts = base + index * SAMPLE_INTERVAL_MS
                lines.append(f"{ts},{channel},{value:.6f}\n")
                if state["min"] is None or value < state["min"]:
                    state["min"] = value
                if state["max"] is None or value > state["max"]:
                    state["max"] = value
                state["sum"] += value
                state["sum_sq"] += value * value
                state["last_ms"] = ts
            state["handle"].write("".join(lines))
            state["handle"].flush()
            state["points"] += len(samples)
            if state["points"] >= self.max_points:
                self._finish_channel(channel)

    def _metadata_from_state(self, state: Dict[str, Any]) -> Dict[str, Any]:
        points = max(1, int(state["points"]))
        try:
            stat = state["path"].stat()
            size_bytes = stat.st_size
            mtime_ms = int(stat.st_mtime * 1000)
        except OSError:
            size_bytes = 0
            mtime_ms = int(time.time() * 1000)
        mean_mv = state["sum"] / points
        rms_mv = math.sqrt(max(0.0, state["sum_sq"] / points))
        return {
            "device_id": str(self.device_id),
            "direction": state["direction"],
            "file_name": state["path"].name,
            "file_time_utc": _utc_file_stamp(int(state["start_ms"])),
            "start_time_ms": int(state["start_ms"]),
            "end_time_ms": int(state["last_ms"]),
            "sample_rate_hz": SAMPLE_RATE,
            "point_count": int(state["points"]),
            "min_mv": round(float(state["min"]), 6) if state["min"] is not None else None,
            "max_mv": round(float(state["max"]), 6) if state["max"] is not None else None,
            "mean_mv": round(mean_mv, 6),
            "rms_mv": round(rms_mv, 6),
            "file_size_bytes": int(size_bytes),
            "file_mtime_ms": int(mtime_ms),
            "metadata": {"header": ["Timestamp", "Direction", "Voltage_mV"]},
        }

    def _finish_channel(self, channel: str) -> None:
        state = self.active.pop(channel, None)
        if state is None:
            return
        try:
            state["handle"].close()
        except OSError:
            pass
        if int(state["points"]) <= 0:
            return
        meta = self._metadata_from_state(state)
        self._remember(meta, persist=True)
        self.completed_writer.write(meta)

    def snapshot(self) -> Tuple[List[Dict[str, Any]], Dict[str, str], Dict[str, Any]]:
        with self._lock:
            active_meta = [self._metadata_from_state(state) for state in self.active.values()]
            combined = active_meta + list(self.recent_files)
            seen = set()
            files: List[Dict[str, Any]] = []
            for meta in combined:
                name = meta.get("file_name") or meta.get("name")
                if not name or name in seen:
                    continue
                seen.add(name)
                files.append(meta)
            files.sort(key=lambda item: int(item.get("file_mtime_ms") or 0), reverse=True)
            preferred: Dict[str, str] = {}
            active_by_channel = {meta["direction"]: meta for meta in active_meta}
            for channel in CHANNEL_ORDER:
                candidate = (
                    self.last_full.get(channel)
                    or self.last_any.get(channel)
                    or active_by_channel.get(channel)
                )
                if candidate:
                    preferred[channel] = candidate.get("file_name") or candidate.get("name") or ""
            preferred = {channel: name for channel, name in preferred.items() if name}
            return files, preferred, {meta["direction"]: meta for meta in active_meta}

    def total_recent_count(self) -> int:
        with self._lock:
            return len(self.recent_files) + len(self.active)

    def channel_file_names(self, files: List[Dict[str, Any]]) -> Dict[str, List[str]]:
        result: Dict[str, List[str]] = {channel: [] for channel in CHANNEL_ORDER}
        for meta in files:
            direction = str(meta.get("direction") or "").upper()
            if direction in result:
                name = meta.get("file_name") or meta.get("name")
                if name:
                    result[direction].append(name)
        return result

    def close_all(self) -> None:
        with self._lock:
            channels = list(self.active.keys())
            for channel in channels:
                self._finish_channel(channel)
        self.completed_writer.close()

class WeatherLoop(threading.Thread):
    def __init__(
        self,
        cfg: SourceConfig,
        output_dir: Path,
        stop_event: threading.Event,
        interval: int,
    ) -> None:
        super().__init__(name="weather-loop", daemon=True)
        self.cfg = cfg
        self.output_dir = output_dir
        self.stop_event = stop_event
        self.interval = max(15, int(interval))

    def run(self) -> None:
        log(f"气象常驻循环已启动，轮询间隔 {self.interval}s")
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                collect_weather(self.cfg, self.output_dir, hours=24)
            except Exception as exc:
                log(f"气象采集异常: {type(exc).__name__}: {exc}")
            remaining = max(1.0, self.interval - (time.monotonic() - started))
            self.stop_event.wait(remaining)
        log("气象常驻循环已停止")


class SeismicLoop(threading.Thread):
    def __init__(
        self,
        cfg: SourceConfig,
        output_dir: Path,
        stop_event: threading.Event,
        max_points: int = DEFAULT_MAX_POINTS_PER_FILE,
    ) -> None:
        super().__init__(name="seismic-loop", daemon=True)
        self.cfg = cfg
        self.output_dir = output_dir
        self.stop_event = stop_event
        self.seismic_dir = output_dir / "seismic"
        self.dzd_dir = self.seismic_dir / "dzd"
        self.packet_counts: Counter[int] = Counter()
        self.resync_count = 0
        self.device_ids: set[int] = set()
        self.device_wave_counts: Counter[int] = Counter()
        self.telemetry: Dict[int, Dict[str, Any]] = {}
        self.channel_stats: Dict[str, Dict[str, Any]] = {
            channel: {
                "frames": 0,
                "samples": 0,
                "firstSampleMs": None,
                "lastSampleMs": None,
                "minMv": None,
                "maxMv": None,
            }
            for channel in CHANNEL_ORDER
        }
        self.connected = False
        self.error: Optional[str] = None
        self._last_telemetry_dt: Optional[datetime] = None
        self.telemetry_writer = DailyJsonlWriter(self.seismic_dir, "telemetry")
        self.writer = ContinuousWaveWriter(
            self.dzd_dir,
            self.seismic_dir,
            int(cfg.seismic.get("deviceId") or DEFAULT_DEVICE_ID),
            max_points=max_points,
        )
        self._last_manifest_publish = 0.0
        self._last_status_publish = 0.0
        self._last_device_publish = 0.0

    def _primary_device_id(self) -> int:
        if self.device_wave_counts:
            return int(self.device_wave_counts.most_common(1)[0][0])
        if self.telemetry:
            return int(sorted(self.telemetry)[0])
        if self.device_ids:
            return int(sorted(self.device_ids)[0])
        return DEFAULT_DEVICE_ID

    def _ingest_status(self, event: Dict[str, Any]) -> None:
        device_id = int(event.get("deviceId") or 0)
        if device_id <= 0:
            return
        self.device_ids.add(device_id)
        target = self.telemetry.setdefault(device_id, {})
        for key, value in event.items():
            if key in {"type", "dtype", "sourceType", "deviceId"}:
                continue
            if value is not None and value != "":
                target[key] = value
        target["lastStatusDtype"] = int(event.get("dtype") or 0)
        now_dt = datetime.now(timezone.utc)
        if self._last_telemetry_dt is not None and now_dt <= self._last_telemetry_dt:
            now_dt = self._last_telemetry_dt + timedelta(microseconds=1)
        self._last_telemetry_dt = now_dt
        recorded_at = now_dt.isoformat(timespec="microseconds").replace("+00:00", "Z")
        self.telemetry_writer.write(
            {
                "device_id": str(device_id),
                "recorded_at": recorded_at,
                "battery_v": safe_float(event.get("battery")),
                "tilt_deg": safe_float(event.get("tilt")),
                "latitude": safe_float(event.get("latitude")),
                "longitude": safe_float(event.get("longitude")),
                "height_m": safe_float(event.get("height")),
                "signal_intensity_dbm": safe_float(event.get("signalIntensity")),
                "sinr_db": safe_float(event.get("sinr")),
                "gps_intensity": safe_float(event.get("gpsIntensity")),
                "memory_value": safe_float(event.get("memory")),
                "charging_status": (
                    str(event.get("chargingStatus"))
                    if event.get("chargingStatus") is not None
                    else None
                ),
                "charging_value": safe_float(event.get("chargingValue")),
                "raw": {
                    key: value
                    for key, value in event.items()
                    if key not in {"type", "dtype", "sourceType", "deviceId"}
                },
            }
        )

    def _ingest_waveform(self, event: Dict[str, Any]) -> None:
        device_id = int(event.get("deviceId") or 0)
        channel = str(event.get("channel") or "")
        samples = event.get("samples") or []
        if device_id > 0:
            self.device_ids.add(device_id)
            self.device_wave_counts[device_id] += 1
        if channel not in self.channel_stats:
            return
        if samples:
            start_ms = int(event.get("timestampMs") or 0)
            if start_ms > 0:
                self.writer.write_frame(channel, start_ms, samples)
        stats = self.channel_stats[channel]
        stats["frames"] += 1
        stats["samples"] += len(samples)
        if samples:
            low, high = min(samples), max(samples)
            stats["minMv"] = low if stats["minMv"] is None else min(stats["minMv"], low)
            stats["maxMv"] = high if stats["maxMv"] is None else max(stats["maxMv"], high)
            start_ms = int(event.get("timestampMs") or 0)
            end_ms = start_ms + (len(samples) - 1) * SAMPLE_INTERVAL_MS
            if stats["firstSampleMs"] is None or start_ms < stats["firstSampleMs"]:
                stats["firstSampleMs"] = start_ms
            if stats["lastSampleMs"] is None or end_ms > stats["lastSampleMs"]:
                stats["lastSampleMs"] = end_ms

    def _publish_live_documents(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_status_publish < 5.0:
            return
        self._last_status_publish = now
        files, preferred, active_meta = self.writer.snapshot()
        channel_files = self.writer.channel_file_names(files)
        primary_id = self._primary_device_id()

        channels_payload: Dict[str, Any] = {}
        for channel in CHANNEL_ORDER:
            stats = self.channel_stats.get(channel, {})
            if not stats.get("samples") and not channel_files.get(channel):
                continue
            channels_payload[channel] = {
                "frames": int(stats.get("frames") or 0),
                "samples": int(stats.get("samples") or 0),
                "firstSampleMs": stats.get("firstSampleMs"),
                "lastSampleMs": stats.get("lastSampleMs"),
                "minMv": round(float(stats["minMv"]), 6)
                if stats.get("minMv") is not None
                else None,
                "maxMv": round(float(stats["maxMv"]), 6)
                if stats.get("maxMv") is not None
                else None,
                "files": channel_files.get(channel, [])[:20],
            }

        status = {
            "ok": self.connected or bool(self.packet_counts),
            "generatedAt": utc_now_iso(),
            "connected": self.connected,
            "host": str(self.cfg.seismic.get("host")),
            "port": int(self.cfg.seismic.get("port") or 0),
            "durationSeconds": None,
            "error": self.error,
            "sampleRate": SAMPLE_RATE,
            "packetCounts": {str(k): int(v) for k, v in sorted(self.packet_counts.items())},
            "resyncCount": int(self.resync_count),
            "deviceIds": sorted(self.device_ids),
            "primaryDeviceId": primary_id,
            "telemetry": {str(k): v for k, v in sorted(self.telemetry.items())},
            "channels": channels_payload,
            "files": [meta.get("file_name") or meta.get("name") for meta in files[:20]],
            "preferredFiles": preferred,
        }
        write_json(self.seismic_dir / "seismic_status.json", status)

        if force or now - self._last_manifest_publish >= 30.0:
            self._last_manifest_publish = now
            manifest_data = []
            for meta in files[:100]:
                manifest_data.append(
                    {
                        "name": meta.get("file_name") or meta.get("name"),
                        "direction": meta.get("direction"),
                        "sizeBytes": meta.get("file_size_bytes")
                        or meta.get("sizeBytes")
                        or 0,
                        "mtime": meta.get("file_mtime_ms") or meta.get("mtime") or 0,
                        "fileTimeUtc": meta.get("file_time_utc") or meta.get("fileTimeUtc"),
                        "header": ["Timestamp", "Direction", "Voltage_mV"],
                        "points": meta.get("point_count") or meta.get("points") or 0,
                        "startTime": meta.get("start_time_ms") or meta.get("startTime"),
                        "endTime": meta.get("end_time_ms") or meta.get("endTime"),
                    }
                )
            write_json(
                self.seismic_dir / "dzd_files_manifest.json",
                {
                    "generatedAt": utc_now_iso(),
                    "waveDir": str(self.dzd_dir.resolve()),
                    "count": len(manifest_data),
                    "total": self.writer.total_recent_count(),
                    "data": manifest_data,
                },
            )

        if force or now - self._last_device_publish >= 30.0:
            self._last_device_publish = now
            existing = load_json(self.seismic_dir / "dzd-device.json", {}) or {}
            entry = {**DEFAULT_DEVICE_FALLBACK, **existing}
            entry["deviceId"] = primary_id
            telemetry = self.telemetry.get(primary_id, {})
            if _valid_coord(telemetry.get("latitude"), telemetry.get("longitude")):
                entry["lng"] = float(telemetry["longitude"])
                entry["lat"] = float(telemetry["latitude"])
                if safe_float(telemetry.get("height")) is not None:
                    entry["height"] = safe_float(telemetry.get("height"))
            available = [ch for ch in CHANNEL_ORDER if preferred.get(ch)]
            if available:
                entry["directions"] = available
            if preferred.get("Z"):
                entry["waveFile"] = preferred["Z"]
            elif preferred.get("X"):
                entry["waveFile"] = preferred["X"]
            write_json(self.seismic_dir / "dzd-device.json", entry)

    def run(self) -> None:
        host = str(self.cfg.seismic.get("host"))
        port = int(self.cfg.seismic.get("port") or 0)
        key = str(self.cfg.seismic.get("key") or "")
        project = str(self.cfg.seismic.get("project") or "")
        harvest_id = int(self.cfg.seismic.get("harvestId") or 0)
        reg_type = int(self.cfg.seismic.get("regType") or 1)
        backoff = 1.0
        log(f"地震动常驻循环已启动，目标 {host}:{port}")
        try:
            while not self.stop_event.is_set():
                sock: Optional[socket.socket] = None
                try:
                    sock = socket.create_connection((host, port), timeout=8.0)
                    sock.settimeout(2.0)
                    sock.sendall(
                        build_registration_packet(
                            key=key,
                            project=project,
                            harvest_id=harvest_id,
                            reg_type=reg_type,
                        )
                    )
                    self.connected = True
                    self.error = None
                    backoff = 1.0
                    parser = FrameParser()
                    self._publish_live_documents(force=True)
                    while not self.stop_event.is_set():
                        try:
                            chunk = sock.recv(65536)
                        except socket.timeout:
                            self._publish_live_documents()
                            continue
                        if not chunk:
                            raise ConnectionError("seismic TCP server closed connection")
                        for event in parser.feed(chunk):
                            dtype = int(event.get("dtype") or 0)
                            self.packet_counts[dtype] += 1
                            etype = event.get("type")
                            if etype == "waveform":
                                self._ingest_waveform(event)
                            elif etype == "status":
                                self._ingest_status(event)
                            elif etype == "devices":
                                for device_id in event.get("deviceIds") or []:
                                    self.device_ids.add(int(device_id))
                        self.resync_count = max(self.resync_count, parser.resync_count)
                        self._publish_live_documents()
                except Exception as exc:
                    self.connected = False
                    self.error = f"{type(exc).__name__}: {exc}"
                    log(f"地震动连接异常: {self.error}")
                    self.writer.close_all()
                    self._publish_live_documents(force=True)
                    self.stop_event.wait(backoff)
                    backoff = min(10.0, backoff * 2.0)
                finally:
                    if sock is not None:
                        try:
                            sock.close()
                        except OSError:
                            pass
        finally:
            self.connected = False
            self.writer.close_all()
            self.telemetry_writer.close()
            self._publish_live_documents(force=True)
            log("地震动常驻循环已停止")

def _prepare_rtk_conf(conf_text: str) -> str:
    def disable(match: re.Match[str]) -> str:
        return match.group(0).split("=")[0] + "=off"

    text = re.sub(r"(?m)^\s*outstr\d+-type\s*=.*$", disable, conf_text)
    text = re.sub(r"(?m)^\s*logstr\d+-type\s*=.*$", disable, text)
    return text


class GnssLoop(threading.Thread):
    """Supervises persistent rtkrcv processes and appends GNSS epochs to spool."""

    def __init__(self, cfg: SourceConfig, output_dir: Path, stop_event: threading.Event) -> None:
        super().__init__(name="gnss-supervisor", daemon=True)
        self.cfg = cfg
        self.output_dir = output_dir
        self.stop_event = stop_event
        self.gnss_dir = output_dir / "gnss"
        self.gnss_dir.mkdir(parents=True, exist_ok=True)
        self.runtime_root = output_dir / ".rtk_runtime"
        self.lock = threading.Lock()
        self.latest: Dict[str, Dict[str, Any]] = {}
        self.recent: Dict[str, deque] = defaultdict(lambda: deque(maxlen=120))
        self.writer = DailyJsonlWriter(self.gnss_dir, "epochs")

    def _stations_metadata(self) -> Dict[str, Any]:
        result = {}
        for sid, st in self.cfg.stations.items():
            if sid == "ZMN00":
                continue
            ref_llh = st.get("ref_llh") if isinstance(st.get("ref_llh"), (list, tuple)) else []
            result[sid] = {
                "id": sid,
                "name": st.get("name"),
                "lng": ref_llh[1] if len(ref_llh) > 1 else None,
                "lat": ref_llh[0] if len(ref_llh) > 0 else None,
                "height": ref_llh[2] if len(ref_llh) > 2 else None,
                "ref_baseline": st.get("ref_baseline"),
            }
        return result

    def _record_epoch(self, epoch: Dict[str, Any]) -> None:
        sid = str(epoch.get("station_id") or "")
        if not sid:
            return
        with self.lock:
            self.latest[sid] = epoch
            self.recent[sid].append(epoch)
        self.writer.write(epoch)

    def _read_monitor(self, station: Dict[str, Any], monitor_port: int) -> None:
        sock = socket.create_connection(("127.0.0.1", monitor_port), timeout=5.0)
        sock.settimeout(1.5)
        buffer = b""
        try:
            while not self.stop_event.is_set():
                try:
                    chunk = sock.recv(8192)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                buffer += chunk
                while b"\n" in buffer:
                    raw_line, buffer = buffer.split(b"\n", 1)
                    line = raw_line.decode("utf-8", errors="ignore").strip()
                    epoch = parse_monitor_line(line, station)
                    if epoch is not None:
                        self._record_epoch(epoch)
        finally:
            sock.close()

    def _run_station(self, station_id: str, station: Dict[str, Any]) -> None:
        configured_monitor_port = int(station.get("moni_port") or 0)
        use_existing = bool(
            configured_monitor_port and _port_open("127.0.0.1", configured_monitor_port)
        )
        run_dir = self.runtime_root / f"{station_id}_daemon"
        proc: Optional[subprocess.Popen[bytes]] = None
        own_proc = False
        monitor_port = configured_monitor_port

        def stop_proc() -> None:
            nonlocal proc, own_proc
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                proc = None
            if own_proc:
                _safe_rmtree(run_dir, self.runtime_root)
            own_proc = False

        def start_proc() -> bool:
            nonlocal proc, own_proc, monitor_port
            if not self.cfg.rtkrcv_exe.is_file():
                log(f"GNSS {station_id}: 未找到 rtkrcv.exe")
                return False
            _safe_rmtree(run_dir, self.runtime_root)
            run_dir.mkdir(parents=True, exist_ok=True)
            conf_path = self.cfg.source_dir / "rtk_live" / str(station.get("conf_file"))
            if not conf_path.is_file():
                log(f"GNSS {station_id}: 未找到配置 {conf_path}")
                return False
            run_conf = run_dir / "rtk.conf"
            run_conf.write_text(
                _prepare_rtk_conf(conf_path.read_text(encoding="utf-8-sig")),
                encoding="utf-8",
            )
            cmd_port = _free_port()
            monitor_port = _free_port()
            while monitor_port == cmd_port:
                monitor_port = _free_port()
            proc = subprocess.Popen(
                [
                    str(self.cfg.rtkrcv_exe),
                    "-o",
                    str(run_conf),
                    "-nc",
                    "-s",
                    "-p",
                    str(cmd_port),
                    "-m",
                    str(monitor_port),
                    "-w",
                    uuid.uuid4().hex,
                ],
                cwd=str(run_dir),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            own_proc = True
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline and not self.stop_event.is_set():
                if proc.poll() is not None:
                    break
                if _port_open("127.0.0.1", monitor_port):
                    return True
                time.sleep(0.25)
            stop_proc()
            return False

        try:
            if not use_existing:
                if not start_proc():
                    self.stop_event.wait(2.0)
            while not self.stop_event.is_set():
                if use_existing:
                    if not configured_monitor_port or not _port_open(
                        "127.0.0.1", configured_monitor_port
                    ):
                        self.stop_event.wait(2.0)
                        continue
                    monitor_port = configured_monitor_port
                else:
                    if proc is None or proc.poll() is not None or not _port_open(
                        "127.0.0.1", monitor_port
                    ):
                        stop_proc()
                        if self.stop_event.is_set():
                            break
                        if not start_proc():
                            self.stop_event.wait(5.0)
                            continue
                try:
                    self._read_monitor(station, monitor_port)
                except Exception as exc:
                    log(f"GNSS {station_id}: monitor 断开 ({type(exc).__name__}: {exc})")
                    self.stop_event.wait(1.5)
        finally:
            stop_proc()

    def _publish_loop(self) -> None:
        last_history = 0.0
        while not self.stop_event.is_set():
            with self.lock:
                latest_snapshot = {sid: dict(epoch) for sid, epoch in self.latest.items()}
                history_snapshot = {
                    sid: list(epochs)[-60:] for sid, epochs in self.recent.items() if epochs
                }
            if latest_snapshot:
                write_json(
                    self.gnss_dir / "latest.json",
                    {"generatedAt": utc_now_iso(), "stations": latest_snapshot},
                )
            now = time.monotonic()
            if history_snapshot and now - last_history >= 60.0:
                last_history = now
                write_json(
                    self.gnss_dir / "gnss_history.json",
                    {
                        "generatedAt": utc_now_iso(),
                        "stations": history_snapshot,
                        "stationErrors": {},
                    },
                )
            self.stop_event.wait(2.0)

    def run(self) -> None:
        write_json(
            self.gnss_dir / "stations.json",
            {"generatedAt": utc_now_iso(), "stations": self._stations_metadata()},
        )
        log("GNSS 常驻循环已启动")
        station_threads = []
        for sid, station in self.cfg.stations.items():
            if sid == "ZMN00":
                continue
            thread = threading.Thread(
                target=self._run_station,
                args=(sid, station),
                name=f"gnss-{sid}",
                daemon=True,
            )
            thread.start()
            station_threads.append(thread)
        publisher = threading.Thread(
            target=self._publish_loop, name="gnss-publisher", daemon=True
        )
        publisher.start()
        try:
            while not self.stop_event.is_set():
                self.stop_event.wait(1.0)
        finally:
            for thread in station_threads:
                thread.join(timeout=8.0)
            publisher.join(timeout=3.0)
            self.writer.close()
            log("GNSS 常驻循环已停止")


def start_maintenance_worker(cfg: SourceConfig, output_dir: Path) -> Optional[subprocess.Popen[bytes]]:
    script = cfg.platform_dir / "src" / "node" / "scripts" / "monitoringFeedMaintenance.js"
    if not script.is_file():
        log(f"数据库维护脚本不存在: {script}")
        return None
    env = os.environ.copy()
    env["MONITORING_FEED_DIR"] = str(output_dir.resolve())
    try:
        proc = subprocess.Popen(
            ["node", str(script)],
            cwd=str(cfg.platform_dir),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=None,
            stderr=None,
        )
        log(f"数据库同步/清理后台任务已启动 (PID {proc.pid})")
        return proc
    except Exception as exc:
        log(f"数据库维护任务启动失败: {type(exc).__name__}: {exc}")
        return None

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="长期常驻采集服务：气象 CHGS01、地震 5200369、GNSS 四站"
    )
    parser.add_argument("--source-dir", type=Path, default=None)
    parser.add_argument("--platform-dir", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--weather-interval", type=int, default=60)
    parser.add_argument("--max-points-per-file", type=int, default=DEFAULT_MAX_POINTS_PER_FILE)
    parser.add_argument("--no-weather", action="store_true")
    parser.add_argument("--no-seismic", action="store_true")
    parser.add_argument("--no-gnss", action="store_true")
    parser.add_argument("--no-maintenance", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    lock_handle = acquire_single_instance_lock(output_dir / "collect_daemon.lock")
    if lock_handle is None:
        log("已有常驻采集服务在运行，本次启动跳过")
        return 0

    stop_file = output_dir / "collect_daemon.stop"
    try:
        stop_file.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass

    try:
        cfg = load_source_config(args.source_dir, args.platform_dir)
        stop_event = threading.Event()

        def request_stop(signum=None, frame=None):
            stop_event.set()

        for name in ("SIGINT", "SIGTERM"):
            if hasattr(signal, name):
                try:
                    signal.signal(getattr(signal, name), request_stop)
                except Exception:
                    pass

        maintenance_proc = None
        if not args.no_maintenance:
            maintenance_proc = start_maintenance_worker(cfg, output_dir)

        threads: List[threading.Thread] = []
        if not args.no_weather:
            threads.append(WeatherLoop(cfg, output_dir, stop_event, args.weather_interval))
        if not args.no_seismic:
            threads.append(
                SeismicLoop(cfg, output_dir, stop_event, max_points=args.max_points_per_file)
            )
        if not args.no_gnss:
            threads.append(GnssLoop(cfg, output_dir, stop_event))

        log(f"常驻采集服务启动，输出目录: {output_dir}")
        for thread in threads:
            thread.start()
        try:
            while not stop_event.is_set():
                if stop_file.exists():
                    try:
                        stop_file.unlink()
                    except OSError:
                        pass
                    log("收到服务停止请求")
                    stop_event.set()
                    break
                stop_event.wait(1.0)
        except KeyboardInterrupt:
            stop_event.set()
        finally:
            log("正在停止常驻采集服务 ...")
            stop_event.set()
            for thread in threads:
                thread.join(timeout=12.0)
            if maintenance_proc is not None:
                try:
                    maintenance_proc.terminate()
                    maintenance_proc.wait(timeout=5)
                except Exception:
                    try:
                        maintenance_proc.kill()
                    except Exception:
                        pass
            log("常驻采集服务已停止")
        return 0
    finally:
        try:
            stop_file.unlink()
        except OSError:
            pass
        try:
            lock_handle.close()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
