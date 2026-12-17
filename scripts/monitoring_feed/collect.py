"""Standalone collector for GNSS/NTRIP, CHGS01 weather and seismic data.

It reads the already-working source credentials/configuration from the
monitoring package, fetches live data, normalizes it, and writes files in the
formats consumed by the ZHLXT platform. Nothing is written back to the
platform itself.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

# When executed as a script, ensure sibling modules are importable.
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (  # noqa: E402
    DEFAULT_OUTPUT_DIR,
    REPO_ROOT,
    log,
    redact_text,
    utc_now_iso,
    write_json,
)
from config import SourceConfig, load_source_config  # noqa: E402
from gnss_adapter import collect_gnss  # noqa: E402
from seismic_adapter import collect_seismic  # noqa: E402
from weather_adapter import collect_weather  # noqa: E402

ALL_MODULES = ("weather", "seismic", "gnss")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="采集 GNSS、CHGS01 气象和地震动数据，并输出平台可直接消费的格式"
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="含 weather_config.json / seismic_config.json / rtk_live 的源目录",
    )
    parser.add_argument(
        "--platform-dir",
        type=Path,
        default=None,
        help="平台前端目录（用于读取现有 dzd-devices.json，仅作参考，不会修改平台）",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"输出目录，默认 {DEFAULT_OUTPUT_DIR}",
    )
    parser.add_argument(
        "--modules",
        default="all",
        help="逗号分隔的模块: weather,seismic,gnss 或 all",
    )
    parser.add_argument("--weather-hours", type=int, default=24, help="气象历史窗口（1-24h）")
    parser.add_argument(
        "--weather-station-id",
        default=None,
        help="写入平台 weather_obs 的 station_id，默认取设备名 CHGS01",
    )
    parser.add_argument(
        "--seismic-seconds",
        type=int,
        default=125,
        help="地震动采集时长，125s 约可产生每通道 30000 点",
    )
    parser.add_argument(
        "--max-points-per-file",
        type=int,
        default=30000,
        help="地震动单个 wave CSV 的最大点数，与平台默认值一致",
    )
    parser.add_argument(
        "--gnss-seconds",
        type=int,
        default=60,
        help="每个 GNSS 测站的解算观察时长",
    )
    parser.add_argument(
        "--stations",
        default="all",
        help="GNSS 测站 ID，逗号分隔，默认 all",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=1,
        help="采集轮数；默认 1 轮",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=60,
        help="多轮采集之间的等待秒数",
    )
    parser.add_argument(
        "--sync-db",
        action="store_true",
        help="每轮采集结束后调用 Node 同步脚本，将结果写入 PostgreSQL 的 monitoring_feed_* 历史表",
    )
    parser.add_argument(
        "--sync-skip-samples",
        action="store_true",
        help="同步数据库时跳过逐采样点波形，只记录波形文件元数据",
    )
    return parser.parse_args()


def resolve_modules(value: str) -> List[str]:
    raw = [item.strip().lower() for item in str(value or "").split(",") if item.strip()]
    if not raw or raw == ["all"] or "all" in raw:
        return list(ALL_MODULES)
    invalid = [item for item in raw if item not in ALL_MODULES]
    if invalid:
        raise ValueError(f"不支持的模块: {', '.join(invalid)}")
    return list(dict.fromkeys(raw))


def resolve_station_ids(value: str, cfg: SourceConfig) -> Optional[List[str]]:
    text = str(value or "").strip()
    if not text or text.lower() == "all":
        return list(cfg.stations.keys())
    ids = [item.strip() for item in text.split(",") if item.strip()]
    return ids or None


def run_module(
    module: str,
    cfg: SourceConfig,
    output_dir: Path,
    args: argparse.Namespace,
    station_ids: Optional[List[str]],
) -> Dict[str, Any]:
    if module == "weather":
        return collect_weather(
            cfg,
            output_dir,
            hours=args.weather_hours,
            station_id=args.weather_station_id,
        )
    if module == "seismic":
        return collect_seismic(
            cfg,
            output_dir,
            duration_seconds=args.seismic_seconds,
            max_points_per_file=args.max_points_per_file,
        )
    if module == "gnss":
        return collect_gnss(
            cfg,
            output_dir,
            duration_seconds=args.gnss_seconds,
            station_ids=station_ids,
        )
    raise ValueError(f"未知模块: {module}")


def sync_to_database(cfg: SourceConfig, output_dir: Path, skip_samples: bool = False) -> bool:
    sync_script = (
        cfg.platform_dir / "src" / "node" / "scripts" / "syncMonitoringFeedToDb.js"
    )
    if not sync_script.is_file():
        log(f"数据库同步脚本不存在: {sync_script}")
        return False
    cmd = ["node", str(sync_script)]
    if skip_samples:
        cmd.append("--skip-samples")
    env = os.environ.copy()
    env["MONITORING_FEED_DIR"] = str(output_dir.resolve())
    log("正在将本轮采集结果同步到 PostgreSQL 历史表 ...")
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cfg.platform_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
    except Exception as exc:
        log(f"数据库同步启动失败: {redact_text(f'{type(exc).__name__}: {exc}')}")
        return False
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        log(f"数据库同步失败: {redact_text(detail[-500:])}")
        return False
    log("数据库历史表同步完成")
    return True

def collect_iteration(
    cfg: SourceConfig,
    output_dir: Path,
    modules: List[str],
    args: argparse.Namespace,
    station_ids: Optional[List[str]],
    iteration: int,
) -> Dict[str, Any]:
    started = time.time()
    module_results: Dict[str, Any] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(modules)) as pool:
        futures = {
            pool.submit(run_module, module, cfg, output_dir, args, station_ids): module
            for module in modules
        }
        for future in concurrent.futures.as_completed(futures):
            module = futures[future]
            try:
                module_results[module] = future.result()
            except Exception as exc:
                message = redact_text(f"{type(exc).__name__}: {exc}")
                log(f"模块 {module} 失败: {message}")
                module_results[module] = {"ok": False, "error": message}

    manifest = {
        "generatedAt": utc_now_iso(),
        "iteration": iteration,
        "elapsedSeconds": round(time.time() - started, 2),
        "sourceDir": str(cfg.source_dir),
        "outputDir": str(output_dir.resolve()),
        "modules": module_results,
        "platformReady": {
            "weather": {
                "ingestBody": "weather/weather_ingest.json",
                "targetEndpoint": "POST /weather/ingest (请求头 x-ingest-token)",
                "realtimePreview": "weather/weather_realtime.json",
                "latestFull": "weather/weather_latest_full.json",
            },
            "seismic": {
                "waveDirectory": "seismic/dzd",
                "deviceConfig": "seismic/dzd-devices.json",
                "singleDevice": "seismic/dzd-device.json",
                "filesManifest": "seismic/dzd_files_manifest.json",
                "status": "seismic/seismic_status.json",
                "platformTarget": "DZD_WAVE_DIR 指向 seismic/dzd；后续可将 dzd-devices.json 替换平台配置",
            },
            "gnss": {
                "history": "gnss/gnss_history.json",
                "latest": "gnss/latest.json",
                "epochsCsv": "gnss/epochs.csv",
                "platformPayloads": "gnss/displacements/<station>_platform.json",
                "uploadCsv": "gnss/displacements/<station>_displ.csv",
                "note": "platform JSON 对应 GET /search_displ 结构；upload CSV 为 timestamp,displ（UTC 分钟级，水平位移 mm）",
            },
        },
    }
    write_json(output_dir / "manifest.json", manifest)
    return manifest


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    modules = resolve_modules(args.modules)
    cfg = load_source_config(args.source_dir, args.platform_dir)
    station_ids = resolve_station_ids(args.stations, cfg) if "gnss" in modules else None

    log(f"源目录: {cfg.source_dir}")
    log(f"输出目录: {output_dir}")
    log(f"本次模块: {', '.join(modules)}")

    last_manifest: Optional[Dict[str, Any]] = None
    last_db_ok = True
    iterations = max(1, int(args.iterations))
    for iteration in range(1, iterations + 1):
        if iteration > 1:
            log(f"等待 {max(1, int(args.interval))}s 后开始第 {iteration} 轮 ...")
            time.sleep(max(1, int(args.interval)))
        log(f"开始第 {iteration}/{iterations} 轮采集")
        last_manifest = collect_iteration(
            cfg, output_dir, modules, args, station_ids, iteration
        )
        modules_result = last_manifest.get("modules", {})
        ok_count = sum(1 for item in modules_result.values() if item.get("ok"))
        log(
            f"第 {iteration} 轮完成: {ok_count}/{len(modules_result)} 个模块成功，"
            f"耗时 {last_manifest.get('elapsedSeconds')}s"
        )
        if args.sync_db:
            last_db_ok = sync_to_database(
                cfg, output_dir, skip_samples=args.sync_skip_samples
            )

    if not last_manifest:
        return 1
    all_ok = all(
        bool(result.get("ok")) for result in last_manifest.get("modules", {}).values()
    )
    return 0 if all_ok and last_db_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())