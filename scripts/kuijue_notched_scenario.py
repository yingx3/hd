#!/usr/bin/env python3
"""Route B synthetic notched-dam open-channel scenario generator for kuijue."""
from __future__ import annotations

import argparse
import heapq
import json
import math
import os
import shutil
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from scipy.ndimage import binary_dilation
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_DIR = ROOT / "suanfa" / "kuijue"
DEFAULT_OUTPUT_DIR = ROOT.parent.parent / "算法" / "kuijue_notched"
WET_THRESHOLD = 0.05
EARLY_TIMES = (1, 3, 5, 7, 10)
CST = timezone(timedelta(hours=8))


def read_asc(path: Path):
    with Path(path).open("r", encoding="utf-8-sig") as handle:
        header = {}
        for _ in range(6):
            key, value = handle.readline().split()
            header[key.lower()] = float(value)
        values = np.fromstring(handle.read(), sep=" ", dtype=np.float32)
    nrows, ncols = int(header["nrows"]), int(header["ncols"])
    if values.size != nrows * ncols:
        raise ValueError(f"{path}: expected {nrows*ncols} values, got {values.size}")
    grid = values.reshape(nrows, ncols)
    grid[grid == header.get("nodata_value", -9999.0)] = np.nan
    return header, grid


def write_asc(path: Path, header: Dict[str, float], grid: np.ndarray):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(f"ncols         {int(header['ncols'])}\n")
        handle.write(f"nrows         {int(header['nrows'])}\n")
        handle.write(f"xllcorner     {header['xllcorner']}\n")
        handle.write(f"yllcorner     {header['yllcorner']}\n")
        handle.write(f"cellsize      {header['cellsize']:.4f}\n")
        handle.write(f"NODATA_value  {header.get('nodata_value', -9999.0)}\n")
        np.savetxt(handle, np.nan_to_num(grid, nan=0.0), fmt="%.4g", delimiter=" ")
    os.replace(temporary, path)


def metrics(grid: np.ndarray, cellsize: float):
    wet = np.isfinite(grid) & (grid > WET_THRESHOLD)
    values = grid[wet]
    if not values.size:
        return {"wetCells": 0, "maxDepth": 0.0, "volumeM3": 0.0, "bbox": None, "centroid": None}
    rows, cols = np.nonzero(wet)
    return {
        "wetCells": int(values.size),
        "maxDepth": round(float(values.max()), 4),
        "volumeM3": round(float(values.sum() * cellsize * cellsize), 1),
        "bbox": [int(rows.min()), int(cols.min()), int(rows.max()), int(cols.max())],
        "centroid": [round(float(rows.mean()), 2), round(float(cols.mean()), 2)],
    }


def smoothstep(value):
    x = np.clip(value, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def block_any(mask: np.ndarray, factor: int):
    h, w = mask.shape
    oh, ow = (h + factor - 1) // factor, (w + factor - 1) // factor
    padded = np.pad(mask, ((0, oh * factor - h), (0, ow * factor - w)))
    return padded.reshape(oh, factor, ow, factor).any(axis=(1, 3))


def block_mean(values: np.ndarray, factor: int):
    h, w = values.shape
    oh, ow = (h + factor - 1) // factor, (w + factor - 1) // factor
    padded = np.pad(np.nan_to_num(values, nan=0.0), ((0, oh * factor - h), (0, ow * factor - w)))
    return padded.reshape(oh, factor, ow, factor).mean(axis=(1, 3))


def dijkstra_path(cost: np.ndarray, start: Tuple[int, int], end: Tuple[int, int]):
    h, w = cost.shape
    dist = np.full((h, w), 1e30, dtype=np.float64)
    previous = np.full((h, w, 2), -1, dtype=np.int16)
    dist[start] = float(cost[start])
    heap = [(float(dist[start]), start[0], start[1])]
    neighbors = [(-1,-1,1.414),(-1,0,1.0),(-1,1,1.414),(0,-1,1.0),(0,1,1.0),(1,-1,1.414),(1,0,1.0),(1,1,1.414)]
    while heap:
        distance, row, col = heapq.heappop(heap)
        if distance > float(dist[row, col]) + 1e-9:
            continue
        if (row, col) == end:
            break
        for dr, dc, step in neighbors:
            nr, nc = row + dr, col + dc
            if nr < 0 or nc < 0 or nr >= h or nc >= w:
                continue
            nd = distance + step * float(cost[nr, nc])
            if nd < float(dist[nr, nc]) - 1e-9:
                dist[nr, nc] = nd
                previous[nr, nc] = (row, col)
                heapq.heappush(heap, (nd, nr, nc))
    if not np.isfinite(dist[end]):
        raise RuntimeError("无法在成本图上找到通道路径")
    path = []
    current = end
    while current[0] >= 0:
        path.append((int(current[0]), int(current[1])))
        pr, pc = previous[current[0], current[1]]
        if pr < 0:
            break
        current = (int(pr), int(pc))
    return path[::-1]


def smooth_grid_path(path: List[Tuple[int, int]], window: int = 9):
    values = np.asarray(path, dtype=np.float32)
    if len(values) <= window or window <= 1:
        return values
    pad = window // 2
    padded = np.pad(values, ((pad, pad), (0, 0)), mode="edge")
    kernel = np.ones(window, dtype=np.float32) / float(window)
    out = np.column_stack([
        np.convolve(padded[:, 0], kernel, mode="valid"),
        np.convolve(padded[:, 1], kernel, mode="valid"),
    ])
    out[0], out[-1] = values[0], values[-1]
    return out

def dense_polyline(points: np.ndarray, factor: int):
    full = np.column_stack([points[:, 0] * factor + factor / 2.0, points[:, 1] * factor + factor / 2.0])
    dense = []
    for index in range(len(full) - 1):
        start, end = full[index], full[index + 1]
        length = float(np.hypot(*(end - start)))
        for ratio in np.linspace(0.0, 1.0, max(1, int(round(length))), endpoint=False):
            dense.append(start * (1.0 - ratio) + end * ratio)
    dense.append(full[-1])
    points_out = np.asarray(dense, dtype=np.float32)
    distances = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(points_out, axis=0), axis=1))]
    return points_out, distances.astype(np.float32)


def build_path(terrain: np.ndarray, d10: np.ndarray, d25: np.ndarray, d255: np.ndarray, d300: np.ndarray, radius: int):
    wet10, wet25 = np.isfinite(d10) & (d10 > WET_THRESHOLD), np.isfinite(d25) & (d25 > WET_THRESHOLD)
    wet255, wet300 = np.isfinite(d255) & (d255 > WET_THRESHOLD), np.isfinite(d300) & (d300 > WET_THRESHOLD)
    if not wet10.any() or not wet25.any() or not wet300.any():
        raise RuntimeError("原始帧缺少必要湿区")
    rows25, cols25 = np.nonzero(wet25)
    centroid25 = (int(round(rows25.mean())), int(round(cols25.mean())))
    rows10, cols10 = np.nonzero(wet10)
    nearest10 = int(np.argmin((rows10 - centroid25[0]) ** 2 + (cols10 - centroid25[1]) ** 2))
    front10 = (int(rows10[nearest10]), int(cols10[nearest10]))
    rows255, cols255 = np.nonzero(wet255)
    lake_center = (float(rows255.mean()), float(cols255.mean()))
    rows300, cols300 = np.nonzero(wet300)
    far_index = int(np.argmax(np.hypot(rows300 - lake_center[0], cols300 - lake_center[1])))
    downstream_end = (int(rows300[far_index]), int(cols300[far_index]))
    new_flood = wet300 & ~wet255

    factor = 4
    height, width = (terrain.shape[0] + factor - 1) // factor, (terrain.shape[1] + factor - 1) // factor
    bm10, bm25 = block_any(wet10, factor), block_any(wet25, factor)
    bm255, bm300, bnew = block_any(wet255, factor), block_any(wet300, factor), block_any(new_flood, factor)
    filled = np.nan_to_num(terrain, nan=float(np.nanmedian(terrain)))
    gy, gx = np.gradient(filled)
    slope = block_mean(np.clip(np.hypot(gy, gx), 0.0, 10.0), factor)

    start_a, end_a = (front10[0] // factor, front10[1] // factor), (centroid25[0] // factor, centroid25[1] // factor)
    r0, r1 = max(0, min(start_a[0], end_a[0]) - 60), min(height, max(start_a[0], end_a[0]) + 61)
    c0, c1 = max(0, min(start_a[1], end_a[1]) - 60), min(width, max(start_a[1], end_a[1]) + 61)
    cost_a = np.full((r1 - r0, c1 - c0), 8.0, dtype=np.float32)
    cost_a[bm10[r0:r1, c0:c1]] = 1.0
    cost_a[bm25[r0:r1, c0:c1]] = 1.0
    cost_a += np.clip(slope[r0:r1, c0:c1], 0.0, 5.0) * 0.15
    local_a = dijkstra_path(cost_a, (start_a[0] - r0, start_a[1] - c0), (end_a[0] - r0, end_a[1] - c0))
    path_a = [(r + r0, c + c0) for r, c in local_a]

    cost_b = np.full((height, width), 200.0, dtype=np.float32)
    cost_b[bm300], cost_b[bm255], cost_b[bm25], cost_b[bnew] = 35.0, 22.0, 2.0, 1.0
    cost_b += np.clip(slope, 0.0, 5.0) * 0.05
    path_b = dijkstra_path(cost_b, end_a, (downstream_end[0] // factor, downstream_end[1] // factor))

    smooth = smooth_grid_path(path_a + path_b[1:], 9)
    dense, cumulative = dense_polyline(smooth, factor)
    length = float(cumulative[-1])
    if length <= 1.0:
        raise RuntimeError("生成通道路径长度无效")
    junction_index = int(np.argmin(np.sum((dense - np.asarray(centroid25, np.float32)) ** 2, axis=1)))
    junction_s = float(cumulative[junction_index])
    junction_rc = (int(round(float(dense[junction_index, 0]))), int(round(float(dense[junction_index, 1]))))

    line = np.zeros(terrain.shape, dtype=bool)
    for row, col in dense:
        rr, cc = int(round(float(row))), int(round(float(col)))
        if 0 <= rr < terrain.shape[0] and 0 <= cc < terrain.shape[1]:
            line[rr, cc] = True
    yy, xx = np.ogrid[-radius:radius + 1, -radius:radius + 1]
    corridor = binary_dilation(line, structure=(xx * xx + yy * yy) <= radius * radius)
    cr, cc = np.nonzero(corridor)
    tree = cKDTree(dense)
    transverse, nearest = tree.query(np.column_stack([cr, cc]))
    return {
        "front10": front10, "centroid25": centroid25, "end": downstream_end,
        "junction": junction_rc, "junction_s": junction_s, "length": length,
        "dense": dense, "cumulative": cumulative, "corridor_rows": cr,
        "corridor_cols": cc, "along": cumulative[nearest].astype(np.float32),
        "transverse": transverse.astype(np.float32), "corridor_cells": int(corridor.sum()),
        "corridor": corridor,
    }


def make_frame(t: float, shape, route, d10, radius=12):
    out = np.zeros(shape, dtype=np.float32)
    length = route["length"]
    along, transverse = route["along"], route["transverse"]
    speed = length / 120.0
    head = float(np.clip(speed * max(0.0, t - 10.0), 0.0, length))
    tail = float(np.clip(speed * max(0.0, t - 190.0), 0.0, length))
    front_width = max(12.0, length * 0.025)
    pulse = smoothstep((head - along) / front_width + 0.5) * smoothstep((along - tail) / front_width + 0.5)
    profile = 6.0 + 36.0 * np.exp(-along / (0.42 * length))
    trans_gate = np.clip(1.0 - (transverse / (radius + 0.5)) ** 2, 0.0, 1.0) ** 0.8
    out[route["corridor_rows"], route["corridor_cols"]] = (profile * pulse * trans_gate).astype(np.float32)

    pr, pc = route["junction"]
    pool_r = 34
    r0, r1 = max(0, pr - pool_r), min(shape[0], pr + pool_r + 1)
    c0, c1 = max(0, pc - pool_r), min(shape[1], pc + pool_r + 1)
    gy, gx = np.mgrid[r0:r1, c0:c1]
    dp = np.hypot(gy - pr, gx - pc)
    rise = smoothstep((t - 8.0) / 14.0)
    decay = math.exp(-max(0.0, t - 25.0) / 70.0)
    pool = 16.0 * rise * decay * np.clip(1.0 - (dp / pool_r) ** 2, 0.0, 1.0) ** 1.2
    out[r0:r1, c0:c1] = np.maximum(out[r0:r1, c0:c1], pool.astype(np.float32))

    if t < 25.0:
        alpha = float(np.clip((t - 10.0) / 15.0, 0.0, 1.0))
        out = np.maximum(out, (np.nan_to_num(d10, nan=0.0) * (1.0 - alpha) ** 2.2).astype(np.float32))
    out[out < 0.01] = 0.0
    return out

def downsample_max(grid: np.ndarray, factor: int = 4):
    h, w = grid.shape
    oh, ow = (h + factor - 1) // factor, (w + factor - 1) // factor
    padded = np.pad(grid, ((0, oh * factor - h), (0, ow * factor - w)), constant_values=0.0)
    return padded.reshape(oh, factor, ow, factor).max(axis=(1, 3))


def make_contact_sheet(path: Path, preview_arrays, times, global_max, crop):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.colors import LinearSegmentedColormap, PowerNorm
        from matplotlib.font_manager import FontProperties
    except Exception:
        return
    cmap = LinearSegmentedColormap.from_list("notched_water", ["#06111d", "#164e8a", "#23b5d3", "#f6e17a"])
    cmap.set_bad("#08131f")
    norm = PowerNorm(gamma=0.55, vmin=0.0, vmax=max(global_max, 1e-6), clip=True)
    r0, r1, c0, c1 = crop
    fig, axes = plt.subplots(4, 4, figsize=(18, 15), facecolor="#06111d")
    font_path = r"C:\Windows\Fonts\msyh.ttc"
    font = FontProperties(fname=font_path) if Path(font_path).is_file() else None
    title_kw = {"fontproperties": font} if font else {}
    for axis, t in zip(axes.ravel(), times):
        arr = preview_arrays.get(t)
        if arr is None:
            arr = np.zeros((max(1, r1 - r0), max(1, c1 - c0)), dtype=np.float32)
        axis.imshow(np.ma.masked_less_equal(arr, 0.01), cmap=cmap, norm=norm, interpolation="bilinear", aspect="auto")
        axis.set_title(f"t={t}  最大水深={float(arr.max()):.1f}m", color="#eaf6ff", fontsize=11, **title_kw)
        axis.set_xticks([]); axis.set_yticks([]); axis.set_facecolor("#08131f")
    fig.suptitle("堰塞坝开槽泄流情景（路线B合成版）", color="#eaf6ff", fontsize=17, **title_kw)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    fig.savefig(path, dpi=130, facecolor=fig.get_facecolor())
    plt.close(fig)


def prepare_output(output_dir: Path, force: bool):
    output_dir.mkdir(parents=True, exist_ok=True)
    existing = list(output_dir.glob("Depth*.txt")) + [output_dir / "frames_meta.json"]
    if any(item.exists() for item in existing) and not force:
        raise FileExistsError(f"输出目录已有数据: {output_dir}，请使用 --force 覆盖")
    if force:
        for item in output_dir.glob("Depth*.txt"):
            item.unlink()


def load_source_meta(source_dir: Path):
    meta_path = source_dir / "frames_meta.json"
    if not meta_path.is_file():
        raise FileNotFoundError(meta_path)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    files, times = list(meta.get("frameFiles") or []), [int(v) for v in (meta.get("frameTimes") or [])]
    if not files or len(files) != len(times):
        raise ValueError("源 frames_meta.json 帧列表无效")
    for name in files:
        if not (source_dir / name).is_file():
            raise FileNotFoundError(source_dir / name)
    return meta


def generate(source_dir: Path, output_dir: Path, force: bool = False, preview: bool = True):
    started = time.time()
    source_dir, output_dir = source_dir.resolve(), output_dir.resolve()
    source_meta = load_source_meta(source_dir)
    prepare_output(output_dir, force)
    pairs = sorted(zip([int(v) for v in source_meta["frameTimes"]], [str(v) for v in source_meta["frameFiles"]]))
    if not set(EARLY_TIMES).issubset({t for t, _ in pairs}):
        raise ValueError("源数据缺少 1/3/5/7/10 关键帧")
    _, terrain = read_asc(source_dir / "terrain.asc")
    header, d10 = read_asc(source_dir / "Depth10.txt")
    _, d25 = read_asc(source_dir / "Depth25.txt")
    _, d255 = read_asc(source_dir / "Depth255.txt")
    _, d300 = read_asc(source_dir / "Depth300.txt")
    route = build_path(terrain, d10, d25, d255, d300, radius=12)
    cellsize = float(source_meta["cellsize"])
    global_max = 0.0
    frame_metrics, copied, generated, preview_arrays = [], [], [], {}
    union = ((np.isfinite(d10) & (d10 > WET_THRESHOLD)) | route["corridor"] | (np.isfinite(d25) & (d25 > WET_THRESHOLD)))
    rows, cols = np.nonzero(union)
    pad = 30
    crop_full = (max(0, int(rows.min()) - pad), min(terrain.shape[0], int(rows.max()) + pad + 1),
                 max(0, int(cols.min()) - pad), min(terrain.shape[1], int(cols.max()) + pad + 1))
    crop_ds = (crop_full[0] // 4, min((terrain.shape[0] + 3) // 4, crop_full[1] // 4 + 1),
               crop_full[2] // 4, min((terrain.shape[1] + 3) // 4, crop_full[3] // 4 + 1))
    for t, name in pairs:
        out_path = output_dir / name
        if t in EARLY_TIMES:
            source_path = source_dir / name
            frame = d10 if t == 10 else read_asc(source_path)[1]
            shutil.copy2(source_path, out_path)
            copied.append(name)
            kind = "copied"
        else:
            frame = make_frame(t, terrain.shape, route, d10, radius=12)
            write_asc(out_path, header, frame)
            generated.append(name)
            kind = "generated"
        metric = metrics(frame, cellsize)
        metric.update({"file": name, "time": int(t), "kind": kind})
        frame_metrics.append(metric)
        global_max = max(global_max, float(metric["maxDepth"]))
        small = downsample_max(np.nan_to_num(frame, nan=0.0), 4)
        preview_arrays[int(t)] = small[crop_ds[0]:crop_ds[1], crop_ds[2]:crop_ds[3]]
        if len(frame_metrics) % 5 == 0 or t == pairs[-1][0]:
            print(f"[{len(frame_metrics):02d}/{len(pairs)}] {name} max={metric['maxDepth']:.2f}m vol={metric['volumeM3']/1e6:.3f}Mm3", flush=True)
    shutil.copy2(source_dir / "terrain.asc", output_dir / "terrain.asc")
    if (source_dir / "terrain_input.tif").is_file():
        shutil.copy2(source_dir / "terrain_input.tif", output_dir / "terrain_input.tif")
    return {
        "started": started, "source_meta": source_meta, "pairs": pairs, "frame_metrics": frame_metrics,
        "copied": copied, "generated": generated, "global_max": global_max, "route": route,
        "cellsize": cellsize, "preview_arrays": preview_arrays, "crop_ds": crop_ds,
    }

def finalize(source_dir: Path, output_dir: Path, data: Dict[str, Any], preview: bool = True):
    started = data["started"]
    source_meta, pairs, frame_metrics = data["source_meta"], data["pairs"], data["frame_metrics"]
    route, cellsize, global_max = data["route"], data["cellsize"], data["global_max"]
    source_dir, output_dir = source_dir.resolve(), output_dir.resolve()
    by_time = {int(item["time"]): item for item in frame_metrics}
    comparison = {}
    for t in (25, 90, 150, 200, 255, 266, 300):
        source_path = source_dir / f"Depth{t}.txt"
        if source_path.is_file():
            comparison[str(t)] = {"original": metrics(read_asc(source_path)[1], cellsize), "notched": by_time.get(t)}
    generated_at = datetime.now(CST).isoformat(timespec="seconds")
    generation = {
        "method": "route_b_terrain_and_flood_footprint_guided_open_channel",
        "sourceScenario": "suanfa/kuijue",
        "description": "保留前期泥石流过程，抑制大湖盆蓄水，沿地形和原下游洪水足迹生成窄槽泄流波。",
        "sourceEarlyFrames": [f"Depth{t}.txt" for t in EARLY_TIMES],
        "pathStartRowCol": list(route["front10"]),
        "pathJunctionRowCol": list(route["junction"]),
        "pathEndRowCol": list(route["end"]),
        "pathLengthCells": round(float(route["length"]), 2),
        "pathLengthMeters": round(float(route["length"]) * cellsize, 2),
        "corridorRadiusCells": 12,
        "corridorCells": int(route["corridor_cells"]),
        "waveStartTime": 10,
        "waveTravelTime": 120,
        "pulseDurationTime": 180,
        "waveSpeedCellsPerTime": round(float(route["length"]) / 120.0, 4),
        "nearDepthM": 42.0,
        "farDepthM": 6.0,
        "notchPoolRadiusCells": 34,
        "notchPoolDepthM": 16.0,
        "sourceFadeEndTime": 25,
        "generatedAt": generated_at,
        "note": "路线B合成演示数据，不等同于开槽工况的严格水动力重算结果。",
    }
    phase_ranges = [
        {"key": "debris_flow", "label": "前期泥石流过程", "start": 1, "end": 10},
        {"key": "notch_transition", "label": "到达坝址并开槽泄流", "start": 11, "end": 25},
        {"key": "channel_flow", "label": "沿河道向下游传播", "start": 30, "end": 180},
        {"key": "downstream_attenuation", "label": "下游衰减与退水", "start": 190, "end": 300},
    ]
    new_meta = {
        "model": "kuijue", "scenarioId": "notched_open_channel",
        "scenarioName": "堰塞坝开槽泄流情景（路线B合成版）", "scenarioType": "synthetic_route_b",
        "basedOn": "suanfa/kuijue", "physicalSimulation": False, "staticDemo": True, "syntheticDemo": True,
        "field": source_meta.get("field", "water"), "crs": source_meta.get("crs", "EPSG:32646"),
        "ncols": int(source_meta["ncols"]), "nrows": int(source_meta["nrows"]), "cellsize": cellsize,
        "xllcorner": float(source_meta["xllcorner"]), "yllcorner": float(source_meta["yllcorner"]),
        "offsetEastM": float(source_meta.get("offsetEastM", 0.0)),
        "offsetNorthM": float(source_meta.get("offsetNorthM", 0.0)),
        "globalMax": round(float(global_max), 4), "frameCount": len(pairs),
        "frameTimes": [int(t) for t, _ in pairs], "frameFiles": [str(n) for _, n in pairs],
        "phaseRanges": phase_ranges, "scenarioGeneration": generation,
        "terrainFile": "terrain.asc",
        "terrainInput": "terrain_input.tif" if (output_dir / "terrain_input.tif").is_file() else None,
        "registrationNote": source_meta.get("registrationNote", ""),
    }
    (output_dir / "frames_meta.json").write_text(json.dumps(new_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {
        "scenarioId": "notched_open_channel", "scenarioName": new_meta["scenarioName"],
        "generatedAt": generated_at, "sourceDir": str(source_dir), "outputDir": str(output_dir),
        "elapsedSeconds": round(time.time() - started, 2), "frameCount": len(pairs),
        "grid": {k: new_meta[k] for k in ("crs", "ncols", "nrows", "cellsize", "xllcorner", "yllcorner", "offsetEastM", "offsetNorthM")},
        "globalMax": new_meta["globalMax"], "copiedFrames": data["copied"], "generatedFrames": data["generated"],
        "scenarioGeneration": generation, "comparison": comparison, "frames": frame_metrics,
        "limitations": [
            "本数据集为路线B地形/洪水足迹引导的合成演示版，不是开槽工况的严格水动力求解结果。",
            "前期 1/3/5/7/10 帧沿用原始场景，后续帧为合成通道泄流波。",
            "接入平台时需增加场景选择及对应的阶段/配色定义；现有 kuijuePaletteForTime 仍按原堰塞湖情景时间阈值工作。",
        ],
    }
    (output_dir / "generation_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    diagnostics = {
        "scenarioId": "notched_open_channel", "method": generation["method"],
        "pathLengthCells": generation["pathLengthCells"], "pathLengthMeters": generation["pathLengthMeters"],
        "corridorRadiusCells": 12, "corridorCells": generation["corridorCells"], "frames": frame_metrics,
    }
    (output_dir / "notched_diagnostics.json").write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if preview:
        try:
            preview_times = [1, 5, 10, 15, 25, 40, 60, 90, 120, 150, 180, 200, 240, 255, 280, 300]
            make_contact_sheet(output_dir / "preview_contact_sheet.jpg", data["preview_arrays"], preview_times, global_max, data["crop_ds"])
        except Exception as exc:
            print(f"预览生成跳过: {type(exc).__name__}: {exc}", flush=True)
    readme = f"""# 堰塞坝开槽泄流情景（路线B合成版）

本目录基于 `suanfa/kuijue` 现有静态帧独立生成，**不修改原始目录**。

## 生成思路

- 保留原始 `Depth1/3/5/7/10` 前期泥石流过程；
- 从开槽/泄流阶段开始，不再扩张原有大湖盆；
- 沿地形和原下游洪水足迹构建窄槽通道，以移动水头方式沿下游传播；
- 坝址附近只保留小型临时回水，避免形成原场景的大规模堰塞湖。

## 帧阶段

| 时间范围 | 含义 |
|---|---|
| 1～10 | 前期泥石流过程 |
| 11～25 | 到达坝址并开槽泄流 |
| 30～180 | 水沿下游河道传播 |
| 190～300 | 下游衰减与退水 |

## 文件

- `Depth*.txt`：{len(pairs)} 帧 ASCII 水深栅格（网格、CRS、时间轴与原场景一致）
- `frames_meta.json`：场景元数据，`scenarioId=notched_open_channel`
- `terrain.asc` / `terrain_input.tif`：复制自源场景的同一地形
- `generation_report.json`：生成参数、逐帧指标和原场景对比
- `notched_diagnostics.json`：通道和逐帧诊断
- `preview_contact_sheet.jpg`：关键时刻预览
- `generate_kuijue_notched.py`：生成脚本副本

## 限制

这是路线B合成演示数据，不是真实开槽工况的水动力求解结果。正式分析时可将本目录的 `Depth*.txt` 替换为真实模型输出。

生成时间：{generated_at}
"""
    (output_dir / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    shutil.copy2(Path(__file__).resolve(), output_dir / "generate_kuijue_notched.py")
    return report


def main():
    parser = argparse.ArgumentParser(description="生成路线B堰塞坝开槽泄流合成情景")
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--no-preview", action="store_true")
    args = parser.parse_args()
    try:
        data = generate(args.source_dir, args.output_dir, force=args.force, preview=False)
        report = finalize(args.source_dir, args.output_dir, data, preview=not args.no_preview)
    except Exception as exc:
        print(f"生成失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"生成完成: {args.output_dir}")
    print(f"帧数={report['frameCount']} 全局最大水深={report['globalMax']}m 耗时={report['elapsedSeconds']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())