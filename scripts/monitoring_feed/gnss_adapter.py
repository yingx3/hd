"""GNSS/NTRIP adapter that runs RTKLIB and emits platform-ready displacement data."""
from __future__ import annotations

import concurrent.futures
import csv
import io
import math
import os
import shutil
import socket
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from common import (
    log,
    redact_text,
    safe_float,
    utc_minute_from_ms,
    utc_now_iso,
    write_json,
    write_text,
)
from config import SourceConfig

GPS_UTC_LEAP_SECONDS = 18
UTC = timezone.utc
Q_LABELS = {1: "FIX", 2: "FLOAT", 4: "DGPS", 5: "SINGLE"}


def ecef_to_enu(
    x: float,
    y: float,
    z: float,
    ref_xyz: List[float],
    lat_deg: float,
    lon_deg: float,
) -> Tuple[float, float, float]:
    dx = x - ref_xyz[0]
    dy = y - ref_xyz[1]
    dz = z - ref_xyz[2]
    phi = math.radians(lat_deg)
    lam = math.radians(lon_deg)
    sin_phi, cos_phi = math.sin(phi), math.cos(phi)
    sin_lam, cos_lam = math.sin(lam), math.cos(lam)
    east = -sin_lam * dx + cos_lam * dy
    north = -sin_phi * cos_lam * dx - sin_phi * sin_lam * dy + cos_phi * dz
    up = cos_phi * cos_lam * dx + cos_phi * sin_lam * dy + sin_phi * dz
    return round(east * 1000.0, 2), round(north * 1000.0, 2), round(up * 1000.0, 2)


def ecef_cov_to_enu(
    sdx: float,
    sdy: float,
    sdz: float,
    sdxy: float,
    sdyz: float,
    sdzx: float,
    lat_deg: float,
    lon_deg: float,
) -> Tuple[float, float]:
    phi = math.radians(lat_deg)
    lam = math.radians(lon_deg)
    cov_xy = math.copysign(sdxy ** 2, sdxy)
    cov_yz = math.copysign(sdyz ** 2, sdyz)
    cov_zx = math.copysign(sdzx ** 2, sdzx)
    pxx, pyy, pzz = sdx ** 2, sdy ** 2, sdz ** 2
    pxy, pyz, pzx = cov_xy, cov_yz, cov_zx
    s_l, c_l = math.sin(lam), math.cos(lam)
    s_p, c_p = math.sin(phi), math.cos(phi)
    var_e = s_l ** 2 * pxx + c_l ** 2 * pyy - 2 * s_l * c_l * pxy
    var_n = (
        (s_p * c_l) ** 2 * pxx
        + (s_p * s_l) ** 2 * pyy
        + c_p ** 2 * pzz
        + 2 * (s_p ** 2 * c_l * s_l * pxy - s_p * c_p * c_l * pzx - s_p * c_p * s_l * pyz)
    )
    var_u = (
        (c_p * c_l) ** 2 * pxx
        + (c_p * s_l) ** 2 * pyy
        + s_p ** 2 * pzz
        + 2 * (c_p ** 2 * c_l * s_l * pxy + c_p * s_p * c_l * pzx + c_p * s_p * s_l * pyz)
    )
    sigma_e = math.sqrt(max(0.0, var_e))
    sigma_n = math.sqrt(max(0.0, var_n))
    sigma_u = math.sqrt(max(0.0, var_u))
    return round(math.hypot(sigma_e, sigma_n) * 1000.0, 2), round(sigma_u * 1000.0, 2)


def _parse_gpst_to_utc(date_str: str, time_str: str) -> datetime:
    text = f"{date_str} {time_str}"
    for fmt in ("%Y/%m/%d %H:%M:%S.%f", "%Y/%m/%d %H:%M:%S"):
        try:
            gpst = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    else:
        raise ValueError(f"Unsupported GPST timestamp: {text}")
    return gpst.replace(tzinfo=UTC) - timedelta(seconds=GPS_UTC_LEAP_SECONDS)


def parse_monitor_line(line: str, station: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Parse one RTKLIB monitor/.pos line into a normalized GNSS epoch."""
    text = line.strip()
    if not text or text.startswith("%"):
        return None
    tokens = text.split()
    if len(tokens) < 18:
        return None
    try:
        date_str, time_str = tokens[0], tokens[1]
        utc_dt = _parse_gpst_to_utc(date_str, time_str)
        x, y, z = float(tokens[2]), float(tokens[3]), float(tokens[4])
        q = int(tokens[5])
        ns = int(tokens[6])
        sdx, sdy, sdz = float(tokens[7]), float(tokens[8]), float(tokens[9])
        sdxy, sdyz, sdzx = float(tokens[10]), float(tokens[11]), float(tokens[12])
        age, ratio = float(tokens[13]), float(tokens[14])
        lat, lon, height = float(tokens[15]), float(tokens[16]), float(tokens[17])
    except (TypeError, ValueError):
        return None

    station_id = str(station.get("id") or "")
    ref_baseline = station.get("ref_baseline")
    if abs(x) < 50000 and abs(y) < 50000:
        # This RTKLIB EX configuration emits baseline E/N/U for small values.
        base = ref_baseline if isinstance(ref_baseline, (list, tuple)) and len(ref_baseline) >= 3 else [0.0, 0.0, 0.0]
        de = round((x - float(base[0])) * 1000.0, 2)
        dn = round((y - float(base[1])) * 1000.0, 2)
        du = round((z - float(base[2])) * 1000.0, 2)
        sigma_2d = round(math.hypot(sdx, sdy) * 1000.0, 2)
        sigma_u = round(sdz * 1000.0, 2)
    else:
        ref_xyz = station.get("ref_xyz") or ref_baseline or [x, y, z]
        ref_llh = station.get("ref_llh") or [lat, lon, height]
        ref_lat = float(ref_llh[0]) if safe_float(ref_llh[0]) is not None else lat
        ref_lon = float(ref_llh[1]) if safe_float(ref_llh[1]) is not None else lon
        de, dn, du = ecef_to_enu(x, y, z, [float(v) for v in ref_xyz], ref_lat, ref_lon)
        sigma_2d, sigma_u = ecef_cov_to_enu(
            sdx, sdy, sdz, sdxy, sdyz, sdzx, ref_lat, ref_lon
        )

    horizontal_mm = round(math.hypot(de, dn), 2)
    utc_ms = int(utc_dt.timestamp() * 1000)
    return {
        "station_id": station_id,
        "station_name": station.get("name"),
        "time_gpst": f"{date_str} {time_str}",
        "timestamp_utc": utc_dt.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "timestamp_utc_ms": utc_ms,
        "q": q,
        "q_label": Q_LABELS.get(q, "SINGLE"),
        "ns": ns,
        "ratio": ratio,
        "age": age,
        "x": x,
        "y": y,
        "z": z,
        "lat": lat,
        "lon": lon,
        "height": height,
        "de_mm": de,
        "dn_mm": dn,
        "du_mm": du,
        "horizontal_displacement_mm": horizontal_mm,
        "displacement": horizontal_mm,
        "sigma_2d_mm": sigma_2d,
        "sigma_u_mm": sigma_u,
    }


def _port_open(host: str, port: int, timeout: float = 0.3) -> bool:
    if not port:
        return False
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        return sock.connect_ex((host, port)) == 0
    except OSError:
        return False
    finally:
        sock.close()


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def _safe_rmtree(path: Path, allowed_root: Path) -> None:
    try:
        resolved = path.resolve()
        root = allowed_root.resolve()
        if resolved == root or not resolved.is_relative_to(root):
            return
        shutil.rmtree(resolved, ignore_errors=True)
    except OSError:
        return


def _read_monitor_epochs(
    station: Dict[str, Any],
    host: str,
    port: int,
    duration_seconds: float,
) -> List[Dict[str, Any]]:
    epochs: List[Dict[str, Any]] = []
    seen = set()
    deadline = time.monotonic() + duration_seconds
    sock = socket.create_connection((host, port), timeout=5.0)
    sock.settimeout(2.0)
    buffer = b""
    try:
        while time.monotonic() < deadline:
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
                if epoch is None or epoch["time_gpst"] in seen:
                    continue
                seen.add(epoch["time_gpst"])
                epochs.append(epoch)
        return epochs
    finally:
        sock.close()


def _run_station(
    cfg: SourceConfig,
    station_id: str,
    station: Dict[str, Any],
    duration_seconds: int,
    runtime_root: Path,
) -> Dict[str, Any]:
    monitor_port = int(station.get("moni_port") or 0)
    if monitor_port and _port_open("127.0.0.1", monitor_port):
        try:
            epochs = _read_monitor_epochs(station, "127.0.0.1", monitor_port, duration_seconds)
            return {
                "station_id": station_id,
                "ok": bool(epochs),
                "source": "existing_monitor",
                "monitor_port": monitor_port,
                "epochs": epochs,
                "error": None if epochs else "现有 monitor 端口未返回有效历元",
            }
        except Exception as exc:
            return {
                "station_id": station_id,
                "ok": False,
                "source": "existing_monitor",
                "monitor_port": monitor_port,
                "epochs": [],
                "error": redact_text(f"{type(exc).__name__}: {exc}"),
            }

    if not cfg.rtkrcv_exe.is_file():
        return {
            "station_id": station_id,
            "ok": False,
            "source": "rtkrcv",
            "epochs": [],
            "error": f"未找到 rtkrcv.exe: {cfg.rtkrcv_exe}",
        }

    run_dir = runtime_root / f"{station_id}_{uuid.uuid4().hex[:8]}"
    proc: Optional[subprocess.Popen[bytes]] = None
    try:
        (run_dir / "logs" / "pos").mkdir(parents=True, exist_ok=True)
        (run_dir / "logs" / "rtcm").mkdir(parents=True, exist_ok=True)
        conf_path = cfg.source_dir / "rtk_live" / str(station["conf_file"])
        if not conf_path.is_file():
            raise FileNotFoundError(f"未找到 GNSS 配置: {conf_path}")
        # Keep the credential-bearing conf only in the temporary runtime directory.
        run_conf = run_dir / "rtk.conf"
        run_conf.write_text(conf_path.read_text(encoding="utf-8-sig"), encoding="utf-8")

        cmd_port = _free_port()
        moni_port = _free_port()
        while moni_port == cmd_port:
            moni_port = _free_port()
        cmd = [
            str(cfg.rtkrcv_exe),
            "-o",
            str(run_conf),
            "-nc",
            "-s",
            "-p",
            str(cmd_port),
            "-m",
            str(moni_port),
            "-w",
            uuid.uuid4().hex,
        ]
        proc = subprocess.Popen(
            cmd,
            cwd=str(run_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        wait_deadline = time.monotonic() + 15.0
        while time.monotonic() < wait_deadline and not _port_open("127.0.0.1", moni_port):
            if proc.poll() is not None:
                raise RuntimeError(f"rtkrcv 提前退出，退出码 {proc.returncode}")
            time.sleep(0.2)
        if not _port_open("127.0.0.1", moni_port):
            raise TimeoutError("等待 rtkrcv monitor 端口超时")

        epochs = _read_monitor_epochs(station, "127.0.0.1", moni_port, duration_seconds)
        return {
            "station_id": station_id,
            "ok": bool(epochs),
            "source": "rtkrcv",
            "monitor_port": moni_port,
            "epochs": epochs,
            "error": None if epochs else "rtkrcv 已启动，但未收到有效解算历元",
        }
    except Exception as exc:
        return {
            "station_id": station_id,
            "ok": False,
            "source": "rtkrcv",
            "epochs": [],
            "error": redact_text(f"{type(exc).__name__}: {exc}"),
        }
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        _safe_rmtree(run_dir, runtime_root)


def _write_station_outputs(
    output_dir: Path,
    station_id: str,
    epochs: List[Dict[str, Any]],
) -> Dict[str, str]:
    disp_dir = output_dir / "gnss" / "displacements"
    disp_dir.mkdir(parents=True, exist_ok=True)

    platform_rows = [
        {
            "record_time": epoch["timestamp_utc"],
            "displacement": epoch["horizontal_displacement_mm"],
            "de_mm": epoch["de_mm"],
            "dn_mm": epoch["dn_mm"],
            "du_mm": epoch["du_mm"],
            "q": epoch["q"],
            "q_label": epoch["q_label"],
            "sigma_2d_mm": epoch["sigma_2d_mm"],
            "sigma_u_mm": epoch["sigma_u_mm"],
        }
        for epoch in epochs
    ]
    platform_payload = {
        "success": bool(platform_rows),
        "message": "数据获取成功" if platform_rows else "未获取到有效位移数据",
        "station_id": station_id,
        "generated_at": utc_now_iso(),
        "data": platform_rows,
        "total": len(platform_rows),
    }
    platform_path = disp_dir / f"{station_id}_platform.json"
    write_json(platform_path, platform_payload)

    # Platform upload/model format: timestamp (UTC, minute precision) + displ.
    # Use the last valid epoch in each minute to keep the file compact.
    by_minute: Dict[str, Dict[str, Any]] = {}
    for epoch in epochs:
        key = utc_minute_from_ms(int(epoch["timestamp_utc_ms"]))
        by_minute[key] = epoch
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["timestamp", "displ"])
    for minute in sorted(by_minute):
        writer.writerow([minute, f"{by_minute[minute]['horizontal_displacement_mm']:.2f}"])
    upload_path = disp_dir / f"{station_id}_displ.csv"
    write_text(upload_path, buffer.getvalue())

    return {
        "platformJson": str(platform_path.relative_to(output_dir)).replace("\\", "/"),
        "uploadCsv": str(upload_path.relative_to(output_dir)).replace("\\", "/"),
    }


def collect_gnss(
    cfg: SourceConfig,
    output_dir: Path,
    duration_seconds: int = 60,
    station_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    gnss_dir = output_dir / "gnss"
    gnss_dir.mkdir(parents=True, exist_ok=True)
    stations = cfg.stations
    selected = station_ids or list(stations.keys())
    missing = [sid for sid in selected if sid not in stations]
    if missing:
        raise ValueError(f"未知 GNSS 测站: {', '.join(missing)}")
    duration_seconds = max(5, int(duration_seconds))

    runtime_root = output_dir / ".rtk_runtime"
    runtime_root.mkdir(parents=True, exist_ok=True)
    log(
        f"GNSS: 启动/读取 {len(selected)} 个测站 ({', '.join(selected)})，采集 {duration_seconds}s ..."
    )

    results: Dict[str, Dict[str, Any]] = {}
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(4, len(selected)))) as pool:
            futures = {
                pool.submit(
                    _run_station,
                    cfg,
                    sid,
                    stations[sid],
                    duration_seconds,
                    runtime_root,
                ): sid
                for sid in selected
            }
            for future in concurrent.futures.as_completed(futures):
                sid = futures[future]
                try:
                    results[sid] = future.result()
                except Exception as exc:
                    results[sid] = {
                        "station_id": sid,
                        "ok": False,
                        "source": "rtkrcv",
                        "epochs": [],
                        "error": redact_text(f"{type(exc).__name__}: {exc}"),
                    }
    finally:
        if runtime_root.is_dir():
            try:
                if not any(runtime_root.iterdir()):
                    runtime_root.rmdir()
            except OSError:
                pass

    ordered_results = {sid: results[sid] for sid in selected if sid in results}
    all_epochs: List[Dict[str, Any]] = []
    station_history: Dict[str, List[Dict[str, Any]]] = {}
    station_latest: Dict[str, Optional[Dict[str, Any]]] = {}
    station_errors: Dict[str, str] = {}
    station_outputs: Dict[str, Dict[str, str]] = {}
    station_summary: Dict[str, Any] = {}

    for sid, result in ordered_results.items():
        epochs = sorted(
            result.get("epochs") or [],
            key=lambda item: (item["timestamp_utc_ms"], item["time_gpst"]),
        )
        station_history[sid] = epochs
        station_latest[sid] = epochs[-1] if epochs else None
        if result.get("error"):
            station_errors[sid] = result["error"]
        station_outputs[sid] = _write_station_outputs(output_dir, sid, epochs)
        all_epochs.extend(epochs)
        fix_count = sum(1 for epoch in epochs if epoch["q"] == 1)
        float_count = sum(1 for epoch in epochs if epoch["q"] == 2)
        station_summary[sid] = {
            "ok": bool(epochs) and not result.get("error"),
            "source": result.get("source"),
            "epochs": len(epochs),
            "fix": fix_count,
            "float": float_count,
            "latestQ": epochs[-1]["q_label"] if epochs else None,
            "latestTimeUtc": epochs[-1]["timestamp_utc"] if epochs else None,
            "latestDisplacementMm": epochs[-1]["horizontal_displacement_mm"] if epochs else None,
            "error": result.get("error"),
            "outputs": station_outputs[sid],
        }
        if epochs:
            log(
                f"GNSS {sid}: {len(epochs)} 个历元，最新 {epochs[-1]['q_label']}，"
                f"水平位移 {epochs[-1]['horizontal_displacement_mm']} mm"
            )
        else:
            log(f"GNSS {sid}: 未取得历元 ({result.get('error') or '无数据'})")

    all_epochs.sort(key=lambda item: (item["station_id"], item["timestamp_utc_ms"]))
    history_payload = {
        "generatedAt": utc_now_iso(),
        "stations": station_history,
        "stationErrors": station_errors,
    }
    write_json(gnss_dir / "gnss_history.json", history_payload)
    write_json(
        gnss_dir / "latest.json",
        {"generatedAt": utc_now_iso(), "stations": station_latest},
    )

    station_metadata = {}
    for sid in ordered_results:
        st = stations[sid]
        ref_llh = st.get("ref_llh") if isinstance(st.get("ref_llh"), (list, tuple)) else [None, None, None]
        station_metadata[sid] = {
            "id": sid,
            "name": st.get("name"),
            "lng": ref_llh[1] if len(ref_llh) > 1 else None,
            "lat": ref_llh[0] if len(ref_llh) > 0 else None,
            "height": ref_llh[2] if len(ref_llh) > 2 else None,
            "ref_baseline": st.get("ref_baseline"),
        }
    write_json(
        gnss_dir / "stations.json",
        {"generatedAt": utc_now_iso(), "stations": station_metadata},
    )

    csv_buffer = io.StringIO()
    writer = csv.writer(csv_buffer, lineterminator="\n")
    writer.writerow(
        [
            "station_id",
            "timestamp_utc",
            "time_gpst",
            "q",
            "q_label",
            "ns",
            "ratio",
            "age",
            "de_mm",
            "dn_mm",
            "du_mm",
            "horizontal_displacement_mm",
            "sigma_2d_mm",
            "sigma_u_mm",
            "lat",
            "lon",
            "height",
            "x",
            "y",
            "z",
        ]
    )
    for epoch in all_epochs:
        writer.writerow(
            [
                epoch["station_id"],
                epoch["timestamp_utc"],
                epoch["time_gpst"],
                epoch["q"],
                epoch["q_label"],
                epoch["ns"],
                epoch["ratio"],
                epoch["age"],
                epoch["de_mm"],
                epoch["dn_mm"],
                epoch["du_mm"],
                epoch["horizontal_displacement_mm"],
                epoch["sigma_2d_mm"],
                epoch["sigma_u_mm"],
                epoch["lat"],
                epoch["lon"],
                epoch["height"],
                epoch["x"],
                epoch["y"],
                epoch["z"],
            ]
        )
    write_text(gnss_dir / "epochs.csv", csv_buffer.getvalue())

    overall_ok = bool(all_epochs) and not station_errors
    return {
        "ok": overall_ok,
        "stations": station_summary,
        "totalEpochs": len(all_epochs),
        "stationErrors": station_errors,
        "files": {
            "history": "gnss/gnss_history.json",
            "latest": "gnss/latest.json",
            "stations": "gnss/stations.json",
            "epochsCsv": "gnss/epochs.csv",
            "platformPayloads": {
                sid: station_outputs[sid]["platformJson"] for sid in ordered_results
            },
            "platformUploadCsv": {
                sid: station_outputs[sid]["uploadCsv"] for sid in ordered_results
            },
        },
    }