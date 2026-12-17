"""Live seismic TCP collector that writes platform-ready wave CSV/config files."""
from __future__ import annotations

import copy
import json
import math
import socket
import struct
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common import load_json, log, safe_float, utc_iso_from_ms, utc_now_iso, write_json
from config import SourceConfig

SCALE = 0.000298023259
CHANNEL_MAP = {0: "Z", 1: "X", 2: "Y"}
CHANNEL_ORDER = ("X", "Y", "Z")
GPS_EPOCH_OFFSET_MS = (315964800 - 18) * 1000
MS_PER_WEEK = 604800000
MAX_FRAME_LEN = 65536
SAMPLE_RATE = 250
SAMPLE_INTERVAL_MS = 4
DEFAULT_MAX_POINTS_PER_FILE = 30000
DEFAULT_DEVICE_ID = 5200369
DEFAULT_DEVICE_FALLBACK = {
    "deviceId": DEFAULT_DEVICE_ID,
    "name": "地震动监测站-69",
    "lng": 94.9278,
    "lat": 29.7499,
    "height": 0,
    "directions": ["X", "Y", "Z"],
}


def gps_to_unix_ms(weeks: int, ms: int) -> int:
    return int(weeks) * MS_PER_WEEK + int(ms) + GPS_EPOCH_OFFSET_MS


def decode_24bit_samples(payload: bytes) -> List[float]:
    usable = (len(payload) // 3) * 3
    out: List[float] = []
    for offset in range(0, usable, 3):
        raw = (payload[offset] << 16) | (payload[offset + 1] << 8) | payload[offset + 2]
        if raw & 0x800000:
            raw -= 0x1000000
        out.append(raw * SCALE)
    return out


def build_registration_packet(
    key: str,
    project: str,
    harvest_id: int,
    reg_type: int = 1,
) -> bytes:
    """Build the 324-byte type-201 registration packet used by the source device."""
    head = bytearray(32)
    struct.pack_into("<I", head, 0, 201)
    struct.pack_into("<I", head, 12, 32)
    struct.pack_into("<I", head, 16, 292)

    body = bytearray(292)
    struct.pack_into("<I", body, 0, int(reg_type) & 0xFFFFFFFF)
    key_bytes = str(key).encode("utf-8")[:64]
    project_bytes = str(project).encode("utf-8")[:128]
    body[4 : 4 + len(key_bytes)] = key_bytes
    body[68 : 68 + len(project_bytes)] = project_bytes
    struct.pack_into("<I", body, 196, int(harvest_id) & 0xFFFFFFFF)
    return bytes(head) + bytes(body)


class FrameParser:
    """Length-safe binary frame parser matching the monitoring protocol."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self.resync_count = 0

    def feed(self, chunk: bytes) -> List[Dict[str, Any]]:
        if not chunk:
            return []
        self._buffer.extend(chunk)
        events: List[Dict[str, Any]] = []
        while len(self._buffer) >= 32:
            (
                dtype,
                dev_id,
                ch_or_type,
                hlen,
                flen,
                field20,
                weeks,
                ms,
            ) = struct.unpack_from("<IIIIIIII", self._buffer, 0)
            if hlen != 32 or dtype == 0 or dtype > 999 or flen > MAX_FRAME_LEN:
                del self._buffer[0]
                self.resync_count += 1
                continue
            total_len = 32 + flen
            if len(self._buffer) < total_len:
                break
            payload = bytes(self._buffer[32:total_len])
            del self._buffer[:total_len]
            event = self._decode_frame(
                dtype, dev_id, ch_or_type, field20, weeks, ms, payload
            )
            if event is not None:
                events.append(event)
        return events

    def _decode_frame(
        self,
        dtype: int,
        dev_id: int,
        ch_or_type: int,
        field20: int,
        weeks: int,
        ms: int,
        payload: bytes,
    ) -> Optional[Dict[str, Any]]:
        if dtype == 280:
            channel = CHANNEL_MAP.get(ch_or_type, f"CH{ch_or_type}")
            samples = decode_24bit_samples(payload)
            return {
                "type": "waveform",
                "dtype": 280,
                "deviceId": int(dev_id),
                "channel": channel,
                "channelCode": int(ch_or_type),
                "timestampMs": gps_to_unix_ms(weeks, ms),
                "field20": int(field20),
                "nSamples": len(samples),
                "samples": samples,
            }

        if dtype == 250:
            if len(payload) < 96:
                return None
            sdev = struct.unpack_from("<I", payload, 64)[0]
            tilt = struct.unpack_from("<f", payload, 72)[0]
            battery = struct.unpack_from("<f", payload, 80)[0]
            latitude = struct.unpack_from("<f", payload, 88)[0]
            longitude = struct.unpack_from("<f", payload, 92)[0]
            return {
                "type": "status",
                "dtype": 250,
                "sourceType": 250,
                "deviceId": int(sdev or dev_id),
                "tilt": round(float(tilt), 3) if math.isfinite(tilt) else None,
                "battery": round(float(battery), 3) if math.isfinite(battery) else None,
                "latitude": round(float(latitude), 7) if math.isfinite(latitude) else None,
                "longitude": round(float(longitude), 7) if math.isfinite(longitude) else None,
            }

        if dtype == 503:
            text = payload.rstrip(b"\x00").decode("utf-8", errors="replace").strip()
            if not text:
                return None
            try:
                raw = json.loads(text)
            except json.JSONDecodeError:
                return None
            if not isinstance(raw, dict):
                return None

            def num(value: Any, scale: float = 1.0, digits: int = 3) -> Optional[float]:
                number = safe_float(value)
                if number is None:
                    return None
                number *= scale
                if not math.isfinite(number):
                    return None
                return round(number, digits)

            return {
                "type": "status",
                "dtype": 503,
                "sourceType": 503,
                "deviceId": int(dev_id),
                "battery": num(raw.get("battery"), scale=0.001, digits=3),
                "tilt": num(raw.get("tilt"), digits=2),
                "latitude": num(raw.get("latitude"), digits=7),
                "longitude": num(raw.get("longitude"), digits=7),
                "height": num(raw.get("height"), digits=2),
                "signalIntensity": num(raw.get("signalintensity"), digits=1),
                "sinr": num(raw.get("sinr"), digits=1),
                "gpsIntensity": num(raw.get("gspintensity"), digits=1),
                "memory": num(raw.get("memory"), digits=1),
                "chargingStatus": raw.get("chargingstatus"),
                "chargingValue": raw.get("chargingvalue"),
            }

        if dtype == 256:
            device_ids: List[int] = []
            for offset in range(0, len(payload) - 3, 4):
                value = struct.unpack_from("<I", payload, offset)[0]
                if 1000 <= value <= 999_999_999:
                    device_ids.append(int(value))
            return {"type": "devices", "dtype": 256, "deviceIds": device_ids}

        if dtype == 227:
            raw_str = payload[:32].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
            return {"type": "heartbeat", "dtype": 227, "serverTime": raw_str or None}

        if dtype == 201:
            return {"type": "regAck", "dtype": 201}

        return {
            "type": "other",
            "dtype": int(dtype),
            "deviceId": int(dev_id),
            "flen": len(payload),
        }


def _utc_file_stamp(ms: int) -> str:
    dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
    return dt.strftime("%Y%m%d_%H%M%S")


def _next_wave_path(dzd_dir: Path, direction: str, start_ms: int) -> Path:
    base = f"wave_{direction}_{_utc_file_stamp(start_ms)}"
    target = dzd_dir / f"{base}.csv"
    suffix = 1
    while target.exists():
        target = dzd_dir / f"{base}_{suffix}.csv"
        suffix += 1
    return target


def _write_wave_file(
    dzd_dir: Path,
    direction: str,
    points: List[Tuple[int, float]],
) -> Optional[Dict[str, Any]]:
    if not points:
        return None
    start_ms = int(points[0][0])
    end_ms = int(points[-1][0])
    path = _next_wave_path(dzd_dir, direction, start_ms)
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write("Timestamp,Direction,Voltage_mV\n")
        for ts_ms, voltage in points:
            handle.write(f"{int(ts_ms)},{direction},{float(voltage):.6f}\n")
    stat = path.stat()
    header = ["Timestamp", "Direction", "Voltage_mV"]
    return {
        "name": path.name,
        "direction": direction,
        "sizeBytes": stat.st_size,
        "mtime": int(stat.st_mtime * 1000),
        "fileTimeUtc": _utc_file_stamp(start_ms),
        "header": header,
        "points": len(points),
        "startTime": start_ms,
        "endTime": end_ms,
    }


def _merge_telemetry(
    telemetry_store: Dict[int, Dict[str, Any]],
    event: Dict[str, Any],
) -> None:
    device_id = int(event.get("deviceId") or 0)
    if device_id <= 0:
        return
    target = telemetry_store.setdefault(device_id, {})
    for key, value in event.items():
        if key in {"type", "dtype", "sourceType", "deviceId"}:
            continue
        if value is not None and value != "":
            target[key] = value
    target["lastStatusDtype"] = int(event.get("dtype") or 0)


def _valid_coord(lat: Any, lon: Any) -> bool:
    lat_f, lon_f = safe_float(lat), safe_float(lon)
    if lat_f is None or lon_f is None:
        return False
    if lat_f == 0.0 and lon_f == 0.0:
        return False
    return -90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0


def _build_dzd_devices(
    cfg: SourceConfig,
    primary_device_id: int,
    telemetry: Dict[str, Any],
    channel_files: Dict[str, List[str]],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    source_devices_path = cfg.platform_dir / "src" / "node" / "dzd-devices.json"
    existing = load_json(source_devices_path, {}) or {}
    devices = copy.deepcopy(existing.get("devices")) if isinstance(existing, dict) else []
    if not isinstance(devices, list):
        devices = []

    entry = None
    entry_index = None
    for idx, item in enumerate(devices):
        if isinstance(item, dict) and int(item.get("deviceId") or 0) == primary_device_id:
            entry = copy.deepcopy(item)
            entry_index = idx
            break
    if entry is None:
        entry = copy.deepcopy(DEFAULT_DEVICE_FALLBACK)
        entry["deviceId"] = primary_device_id

    if _valid_coord(telemetry.get("latitude"), telemetry.get("longitude")):
        entry["lng"] = float(telemetry["longitude"])
        entry["lat"] = float(telemetry["latitude"])
        if safe_float(telemetry.get("height")) is not None:
            entry["height"] = safe_float(telemetry.get("height"))
    entry.setdefault("lng", DEFAULT_DEVICE_FALLBACK["lng"])
    entry.setdefault("lat", DEFAULT_DEVICE_FALLBACK["lat"])
    entry.setdefault("height", 0)

    available_directions = [ch for ch in CHANNEL_ORDER if channel_files.get(ch)]
    if available_directions:
        entry["directions"] = available_directions
    else:
        entry.setdefault("directions", ["X", "Y", "Z"])
    latest_z = channel_files.get("Z", [])
    latest_any = [name for ch in CHANNEL_ORDER for name in channel_files.get(ch, [])]
    if latest_z:
        entry["waveFile"] = latest_z[-1]
    elif latest_any:
        entry["waveFile"] = latest_any[-1]

    if entry_index is None:
        devices.append(entry)
    else:
        devices[entry_index] = entry

    merged = {
        "_comment": existing.get(
            "_comment",
            "地震动设备配置：waveFile 由 monitoring_feed 自动生成，可直接替换平台 src/node/dzd-devices.json。",
        ),
        "devices": devices,
    }
    return entry, merged


def collect_seismic(
    cfg: SourceConfig,
    output_dir: Path,
    duration_seconds: int = 125,
    max_points_per_file: int = DEFAULT_MAX_POINTS_PER_FILE,
) -> Dict[str, Any]:
    seismic_dir = output_dir / "seismic"
    dzd_dir = seismic_dir / "dzd"
    dzd_dir.mkdir(parents=True, exist_ok=True)
    duration_seconds = max(2, int(duration_seconds))
    max_points_per_file = max(1, int(max_points_per_file))

    host = str(cfg.seismic["host"])
    port = int(cfg.seismic["port"])
    key = str(cfg.seismic["key"])
    project = str(cfg.seismic["project"])
    harvest_id = int(cfg.seismic["harvestId"])

    log(f"地震动: 连接 {host}:{port}，采集 {duration_seconds}s ...")
    packet_counts: Counter[int] = Counter()
    telemetry: Dict[int, Dict[str, Any]] = {}
    device_ids: set[int] = set()
    channel_pending: Dict[str, List[Tuple[int, float]]] = {ch: [] for ch in CHANNEL_ORDER}
    channel_total: Dict[str, int] = {ch: 0 for ch in CHANNEL_ORDER}
    channel_frames: Counter[str] = Counter()
    channel_files: Dict[str, List[str]] = {ch: [] for ch in CHANNEL_ORDER}
    file_metadata: List[Dict[str, Any]] = []
    device_wave_counts: Counter[int] = Counter()
    channel_bounds: Dict[str, List[int]] = {}
    channel_minmax: Dict[str, List[float]] = {}

    parser = FrameParser()
    connected = False
    error: Optional[str] = None
    sock: Optional[socket.socket] = None

    def flush_channel(channel: str, limit: Optional[int] = None) -> None:
        pending = channel_pending[channel]
        if not pending:
            return
        count = len(pending) if limit is None else min(limit, len(pending))
        chunk = pending[:count]
        del pending[:count]
        meta = _write_wave_file(dzd_dir, channel, chunk)
        if meta is not None:
            file_metadata.append(meta)
            channel_files[channel].append(meta["name"])

    try:
        sock = socket.create_connection((host, port), timeout=8.0)
        connected = True
        sock.settimeout(2.0)
        sock.sendall(
            build_registration_packet(
                key=key,
                project=project,
                harvest_id=harvest_id,
                reg_type=int(cfg.seismic.get("regType", 1)),
            )
        )
        deadline = time.monotonic() + duration_seconds
        while time.monotonic() < deadline:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                raise ConnectionError("seismic TCP server closed connection")
            for event in parser.feed(chunk):
                dtype = int(event.get("dtype", 0))
                packet_counts[dtype] += 1
                etype = event.get("type")
                if etype == "waveform":
                    device_id = int(event["deviceId"])
                    device_ids.add(device_id)
                    device_wave_counts[device_id] += 1
                    channel = str(event["channel"])
                    if channel not in channel_pending:
                        channel_pending[channel] = []
                        channel_total[channel] = 0
                        channel_frames[channel] = 0
                        channel_files[channel] = []
                    samples = event.get("samples") or []
                    base_ts = int(event["timestampMs"])
                    channel_frames[channel] += 1
                    channel_total[channel] += len(samples)
                    for index, voltage in enumerate(samples):
                        sample_ts = base_ts + index * SAMPLE_INTERVAL_MS
                        voltage_f = float(voltage)
                        channel_pending[channel].append((sample_ts, voltage_f))
                        if channel not in channel_bounds:
                            channel_bounds[channel] = [sample_ts, sample_ts]
                        else:
                            if sample_ts < channel_bounds[channel][0]:
                                channel_bounds[channel][0] = sample_ts
                            if sample_ts > channel_bounds[channel][1]:
                                channel_bounds[channel][1] = sample_ts
                        if channel not in channel_minmax:
                            channel_minmax[channel] = [voltage_f, voltage_f]
                        else:
                            channel_minmax[channel][0] = min(channel_minmax[channel][0], voltage_f)
                            channel_minmax[channel][1] = max(channel_minmax[channel][1], voltage_f)
                    while len(channel_pending[channel]) >= max_points_per_file:
                        flush_channel(channel, max_points_per_file)
                elif etype == "status":
                    telemetry_id = int(event.get("deviceId") or 0)
                    device_ids.add(telemetry_id)
                    _merge_telemetry(telemetry, event)
                elif etype == "devices":
                    for device_id in event.get("deviceIds") or []:
                        device_ids.add(int(device_id))
    except Exception as exc:  # keep partial files, surface status in manifest
        error = f"{type(exc).__name__}: {exc}"
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        for channel in list(channel_pending):
            while len(channel_pending[channel]) >= max_points_per_file:
                flush_channel(channel, max_points_per_file)
            flush_channel(channel)

    if not packet_counts and error:
        raise RuntimeError(f"地震动采集失败: {error}")

    primary_device_id = (
        device_wave_counts.most_common(1)[0][0]
        if device_wave_counts
        else (sorted(telemetry)[0] if telemetry else (sorted(device_ids)[0] if device_ids else DEFAULT_DEVICE_ID))
    )
    primary_telemetry = telemetry.get(primary_device_id, {})

    # Keep files sorted newest first, like /dzd/files and /dzd/status.
    file_metadata.sort(key=lambda item: (item.get("mtime", 0), item.get("name", "")), reverse=True)
    preferred_channel_files: Dict[str, List[str]] = {ch: [] for ch in CHANNEL_ORDER}
    for channel in CHANNEL_ORDER:
        channel_items = [meta for meta in file_metadata if meta["direction"] == channel]
        if not channel_items:
            continue
        full_items = [
            meta for meta in channel_items if int(meta.get("points") or 0) >= max_points_per_file
        ]
        chosen = full_items[0] if full_items else channel_items[0]
        preferred_channel_files[channel] = [chosen["name"]]
    entry, merged_devices = _build_dzd_devices(
        cfg, primary_device_id, primary_telemetry, preferred_channel_files
    )
    preferred_wave_files = {
        channel: names[0] for channel, names in preferred_channel_files.items() if names
    }

    channels_status = {}
    for channel in CHANNEL_ORDER:
        if channel_total.get(channel, 0) <= 0:
            continue
        bounds = channel_bounds.get(channel, [None, None])
        minmax = channel_minmax.get(channel, [None, None])
        channels_status[channel] = {
            "frames": channel_frames.get(channel, 0),
            "samples": channel_total.get(channel, 0),
            "firstSampleMs": bounds[0],
            "lastSampleMs": bounds[1],
            "minMv": round(minmax[0], 6) if minmax[0] is not None else None,
            "maxMv": round(minmax[1], 6) if minmax[1] is not None else None,
            "files": sorted(
                [meta["name"] for meta in file_metadata if meta["direction"] == channel]
            ),
        }

    dzd_manifest = {
        "generatedAt": utc_now_iso(),
        "waveDir": str(dzd_dir.resolve()),
        "count": len(file_metadata),
        "total": len(file_metadata),
        "data": file_metadata,
    }
    write_json(seismic_dir / "dzd_files_manifest.json", dzd_manifest)

    status = {
        "ok": error is None,
        "generatedAt": utc_now_iso(),
        "connected": connected,
        "host": host,
        "port": port,
        "durationSeconds": duration_seconds,
        "error": error,
        "sampleRate": SAMPLE_RATE,
        "packetCounts": {str(key_): int(value) for key_, value in sorted(packet_counts.items())},
        "resyncCount": parser.resync_count,
        "deviceIds": sorted(device_ids),
        "primaryDeviceId": primary_device_id,
        "telemetry": {
            str(device_id): values for device_id, values in sorted(telemetry.items())
        },
        "channels": channels_status,
        "files": [meta["name"] for meta in file_metadata],
        "preferredFiles": preferred_wave_files,
    }
    write_json(seismic_dir / "seismic_status.json", status)
    write_json(seismic_dir / "dzd-device.json", entry)
    write_json(seismic_dir / "dzd-devices.json", merged_devices)

    log(
        f"地震动: 完成，{dict(packet_counts)}，写出 {len(file_metadata)} 个波形文件，设备 {primary_device_id}"
    )
    return {
        "ok": error is None,
        "error": error,
        "deviceId": primary_device_id,
        "packetCounts": status["packetCounts"],
        "channels": {
            channel: {
                "frames": info["frames"],
                "samples": info["samples"],
                "files": info["files"],
            }
            for channel, info in channels_status.items()
        },
        "files": status["files"],
        "preferredFiles": preferred_wave_files,
        "outputs": {
            "waveDir": "seismic/dzd",
            "status": "seismic/seismic_status.json",
            "filesManifest": "seismic/dzd_files_manifest.json",
            "singleDevice": "seismic/dzd-device.json",
            "mergedDevices": "seismic/dzd-devices.json",
        },
    }