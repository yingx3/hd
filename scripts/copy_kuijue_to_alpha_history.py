#!/usr/bin/env python3
"""Copy suanfa/kuijue static frames into the avaflow_alpha history playback store.

The source directory is read-only.  The copied history entry carries model=kuijue,
field=water and frameLabels so the frontend replays it through kuijueLayers rather
than the normal alpha solid-depth renderer.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_DIR = ROOT / "suanfa" / "kuijue"
DEFAULT_STATIC_DIR = Path("E:/softwares/nginx-1.26.2/nginx-1.26.2/html")
DEFAULT_SUBDIR = "avaflow_alpha"
DEFAULT_JOB_ID = "alpha_kuijue_static"
DEFAULT_NAME = "堵江溃决灾害链模型（历史回放）"


def read_meta(source_dir: Path):
    path = source_dir / "frames_meta.json"
    if not path.is_file():
        raise FileNotFoundError(f"未找到源元数据: {path}")
    meta = json.loads(path.read_text(encoding="utf-8"))
    files = list(meta.get("frameFiles") or [])
    times = [int(value) for value in (meta.get("frameTimes") or [])]
    if not files or len(files) != len(times):
        raise ValueError("frames_meta.json 中 frameFiles 与 frameTimes 数量不一致")
    pairs = sorted(zip(times, files))
    for _, name in pairs:
        if not (source_dir / name).is_file():
            raise FileNotFoundError(f"源帧不存在: {source_dir / name}")
    return meta, pairs


def compute_bbox(meta: Dict[str, Any]):
    try:
        from pyproj import Transformer
    except Exception as exc:
        raise RuntimeError("缺少 pyproj，无法计算经纬度范围") from exc
    ncols = int(meta["ncols"])
    nrows = int(meta["nrows"])
    cellsize = float(meta["cellsize"])
    offset_east = float(meta.get("offsetEastM", 0.0))
    offset_north = float(meta.get("offsetNorthM", 0.0))
    west = float(meta["xllcorner"]) + offset_east
    south = float(meta["yllcorner"]) + offset_north
    east = west + ncols * cellsize
    north = south + nrows * cellsize
    crs = str(meta.get("crs") or "EPSG:32646")
    transformer = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    corners = [transformer.transform(x, y) for x, y in ((west, south), (west, north), (east, south), (east, north))]
    lons = [point[0] for point in corners]
    lats = [point[1] for point in corners]
    bbox = [min(lons), min(lats), max(lons), max(lats)]
    center = [(bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0]
    return bbox, center, west, south, east, north


def copy_history(source_dir: Path, static_dir: Path, subdir: str, job_id: str, name: str, force: bool = False, scenario_id: str = "", render_mode: str = "", barrier_edited: bool = False, notch_edited: bool = False):
    source_dir = source_dir.resolve()
    meta, pairs = read_meta(source_dir)
    if not (source_dir / "terrain.asc").is_file():
        raise FileNotFoundError(f"未找到地形文件: {source_dir / 'terrain.asc'}")
    if not (source_dir / "Depth10.txt").is_file():
        raise FileNotFoundError("未找到 Depth10.txt")
    if not job_id or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-" for ch in job_id):
        raise ValueError("jobId 只允许字母、数字、下划线和短横线")
    root = (static_dir / subdir).resolve()
    job_dir = (root / job_id).resolve()
    if root != job_dir and root not in job_dir.parents:
        raise ValueError("jobId 目标路径超出静态历史目录")
    if job_dir.exists():
        if not force:
            raise FileExistsError(f"历史目录已存在: {job_dir}，如需覆盖请传入 --force")
        shutil.rmtree(job_dir)
    frames_dir = job_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    frame_times = []
    source_files = []
    source_map = {}
    for index, (frame_time, source_name) in enumerate(pairs):
        target_name = f"h_{index:06d}.asc"
        shutil.copy2(source_dir / source_name, frames_dir / target_name)
        frame_times.append(int(frame_time))
        source_files.append(source_name)
        source_map[target_name] = {"sourceFile": source_name, "frameTime": int(frame_time)}

    shutil.copy2(source_dir / "terrain.asc", frames_dir / "terrain.asc")
    for optional in (
        "frames_meta.json",
        "transition_diagnostics.json",
        "terrain_input.tif",
        "generation_report.json",
        "notched_diagnostics.json",
        "README.md",
    ):
        source_optional = source_dir / optional
        if source_optional.is_file():
            shutil.copy2(source_optional, job_dir / optional)
    (job_dir / "source_frame_map.json").write_text(json.dumps(source_map, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    bbox, center, west, south, _, _ = compute_bbox(meta)
    global_max = float(meta.get("globalMax") or 0.0)
    resolved_scenario = (scenario_id or str(meta.get("scenarioId") or "")).strip() or "kuijue_static"
    resolved_render_mode = (render_mode or "").strip() or (
        "kuijue_notched" if resolved_scenario == "notched_open_channel" else "kuijue"
    )
    created_ms = int(time.time() * 1000)
    render_meta = {
        "name": name,
        "model": "kuijue",
        "sourceModel": "kuijue",
        "field": "water",
        "scenarioId": resolved_scenario,
        "scenarioName": meta.get("scenarioName") or name,
        "scenarioType": meta.get("scenarioType") or "static",
        "renderMode": resolved_render_mode,
        "phaseRanges": meta.get("phaseRanges") or [],
        "syntheticDemo": bool(meta.get("syntheticDemo")),
        "staticDemo": True,
        "sourceCrs": meta.get("crs") or "EPSG:32646",
        "ncols": int(meta["ncols"]),
        "nrows": int(meta["nrows"]),
        "cellsize": float(meta["cellsize"]),
        "centerLon": center[0],
        "centerLat": center[1],
        "bbox": bbox,
        "globalMin": 0.0,
        "globalMax": global_max,
        "terrainFile": "terrain.asc",
        "frameLabels": frame_times,
        "sourceFrameFiles": source_files,
        "xllcorner": west,
        "yllcorner": south,
        "offsetEastM": float(meta.get("offsetEastM", 0.0)),
        "offsetNorthM": float(meta.get("offsetNorthM", 0.0)),
    }
    history = {
        "jobId": job_id,
        "name": name,
        "model": "kuijue",
        "sourceModel": "kuijue",
        "createdAtEpoch": created_ms,
        "frameCount": len(frame_times),
        "timeStep": 1.0,
        "duration": float(max(frame_times)) if frame_times else 0.0,
        "sourceThicknessRatio": None,
        "scenarioId": resolved_scenario,
        "barrierEdited": bool(barrier_edited),
        "notchEdited": bool(notch_edited),
        "meta": render_meta,
    }
    (job_dir / "history_meta.json").write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "jobId": job_id,
        "jobDir": str(job_dir),
        "frames": len(frame_times),
        "frameLabels": frame_times,
        "bbox": bbox,
        "centerLon": center[0],
        "centerLat": center[1],
        "globalMax": global_max,
        "scenarioId": resolved_scenario,
        "renderMode": resolved_render_mode,
        "barrierEdited": bool(barrier_edited),
        "notchEdited": bool(notch_edited),
    }


def main():
    parser = argparse.ArgumentParser(description="将 suanfa/kuijue 数据复制为冰川泥石流全过程历史回放记录")
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--static-dir", type=Path, default=DEFAULT_STATIC_DIR)
    parser.add_argument("--subdir", default=DEFAULT_SUBDIR)
    parser.add_argument("--job-id", default=DEFAULT_JOB_ID)
    parser.add_argument("--name", default=DEFAULT_NAME)
    parser.add_argument("--scenario-id", default="")
    parser.add_argument("--render-mode", default="")
    parser.add_argument("--barrier-edited", action="store_true")
    parser.add_argument("--notch-edited", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    try:
        result = copy_history(
            args.source_dir,
            args.static_dir,
            args.subdir,
            args.job_id,
            args.name,
            args.force,
            args.scenario_id,
            args.render_mode,
            args.barrier_edited,
            args.notch_edited,
        )
    except Exception as exc:
        print(f"复制失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())