#!/usr/bin/env python3
"""Generate a terrain-constrained notched-dam kuijue scenario.

The first 30 frames (Depth1 .. Depth120) are copied byte-for-byte from the
un-notched ``suanfa/kuijue`` scenario.  Starting from the frame-30 water body,
the reservoir is drawn down isovolumetrically and the released water is routed
through a local-inertial shallow-water solver on the SeDongPu 30 m DEM.  The
solver runs on a 20 m valley corridor following the DEM's natural curved
channel and is mapped back to the original 5 m grid.  Frames 36-74 therefore
show a continuous, curved, terrain-following notch release.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import xml.parsers.expat  # load pyexpat before rasterio/GDAL on Windows
from pyproj import Transformer
from scipy.ndimage import binary_dilation, distance_transform_edt, gaussian_filter, label, map_coordinates

import rasterio

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_DIR = ROOT / "suanfa" / "kuijue"
DEFAULT_OUTPUT_DIR = ROOT.parent.parent / "算法" / "kuijue_notched"
DEFAULT_DEM_PATH = ROOT.parent.parent / "算法" / "案例" / "色东普" / "SeDongPu_DEM_30m.tif"
DEFAULT_COPY_FRAMES = 30

SIM_FACTOR = 4
DX_SIM = 5.0 * SIM_FACTOR
MANNING_N = 0.015
FROUDE_LIMIT = 1.5
CFL_FACTOR = 0.22
H_DRY = 0.03
GRAVITY = 9.81
RELEASE_FRACTION = 0.55
CORRIDOR_RADIUS_CELLS = 6
CHANNEL_ELEVATION_BASE = 2600.0
CHANNEL_ELEVATION_WEIGHT = 0.08
NOTCH_DEPTH = 6.0
CST = timezone(timedelta(hours=8))


def read_asc(path: Path) -> Tuple[Dict[str, float], np.ndarray]:
    with Path(path).open("r", encoding="utf-8-sig") as handle:
        header: Dict[str, float] = {}
        for _ in range(6):
            key, value = handle.readline().split()
            header[key.lower()] = float(value)
        values = np.fromstring(handle.read(), sep=" ", dtype=np.float32)
    nrows, ncols = int(header["nrows"]), int(header["ncols"])
    if values.size != nrows * ncols:
        raise ValueError(f"{path}: expected {nrows * ncols} values, got {values.size}")
    grid = values.reshape(nrows, ncols)
    grid[grid == header.get("nodata_value", -9999.0)] = np.nan
    return header, grid


def write_asc(path: Path, header: Dict[str, float], grid: np.ndarray) -> None:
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
    temporary.replace(path)


def downsample_max(grid: np.ndarray, factor: int = 4) -> np.ndarray:
    h, w = grid.shape
    oh, ow = (h + factor - 1) // factor, (w + factor - 1) // factor
    padded = np.pad(np.nan_to_num(grid, nan=0.0), ((0, oh * factor - h), (0, ow * factor - w)), constant_values=0.0)
    return padded.reshape(oh, factor, ow, factor).max(axis=(1, 3))


def prepare_output(output_dir: Path, force: bool) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    known_names = (
        "frames_meta.json", "generation_report.json", "notched_diagnostics.json",
        "README.md", "preview_contact_sheet.jpg", "generate_kuijue_notched.py",
        "generate_kuijue_notched_flow.py",
    )
    existing = list(output_dir.glob("Depth*.txt")) + [output_dir / name for name in known_names]
    if any(path.exists() for path in existing) and not force:
        raise FileExistsError(f"输出目录已有数据: {output_dir}，请使用 --force 覆盖")
    if force:
        for path in output_dir.glob("Depth*.txt"):
            if path.is_file():
                path.unlink()
        for path in existing:
            if path.is_file():
                path.unlink()
def read_dem(dem_path: Path):
    with rasterio.open(dem_path) as source:
        data = source.read(1).astype(np.float32)
        transform = source.transform
        crs = source.crs
        nodata = source.nodata
    valid = np.isfinite(data) & (data > 0)
    if nodata is not None:
        valid &= data != nodata
    if not np.any(valid):
        raise RuntimeError("DEM 没有有效高程像元")
    nearest_idx = distance_transform_edt(~valid, return_distances=False, return_indices=True)
    dem_nearest = data[tuple(nearest_idx)]
    dem_smooth = gaussian_filter(dem_nearest.astype(np.float64), 1.0)
    return data, {"transform": transform, "crs": crs, "valid": valid, "smooth": dem_smooth}


def build_base_grid(source_meta: Dict[str, Any], initial_depth: np.ndarray, dem_data: np.ndarray, dem_meta: Dict[str, Any]):
    nrows, ncols = int(source_meta["nrows"]), int(source_meta["ncols"])
    cellsize = float(source_meta["cellsize"])
    full_r = (nrows + SIM_FACTOR - 1) // SIM_FACTOR
    full_c = (ncols + SIM_FACTOR - 1) // SIM_FACTOR
    wet = np.isfinite(initial_depth) & (initial_depth > 0.05)
    rr, cc = np.nonzero(wet)
    if not len(rr):
        raise RuntimeError("开槽初始帧没有有效水体")
    sim_r0 = max(0, int(np.floor(rr.min() / SIM_FACTOR)) - 100)
    sim_c0 = max(0, int(np.floor(cc.min() / SIM_FACTOR)) - 100)
    sim_r1, sim_c1 = full_r, full_c
    th, tw = sim_r1 - sim_r0, sim_c1 - sim_c0
    xll = float(source_meta["xllcorner"]) + float(source_meta.get("offsetEastM", 0.0))
    yll = float(source_meta["yllcorner"]) + float(source_meta.get("offsetNorthM", 0.0))
    grid_crs = str(source_meta.get("crs", "EPSG:32646"))
    rr20, cc20 = np.mgrid[sim_r0:sim_r1, sim_c0:sim_c1]
    x = xll + (cc20 + 0.5) * DX_SIM
    y = yll + nrows * cellsize - (rr20 + 0.5) * DX_SIM
    transformer = Transformer.from_crs(grid_crs, dem_meta["crs"], always_xy=True)
    dem_x, dem_y = transformer.transform(x, y)
    inv = ~dem_meta["transform"]
    dem_cols = inv.a * dem_x + inv.b * dem_y + inv.c
    dem_rows = inv.d * dem_x + inv.e * dem_y + inv.f
    inside = (dem_rows >= -0.5) & (dem_rows <= dem_data.shape[0] - 0.5) & (dem_cols >= -0.5) & (dem_cols <= dem_data.shape[1] - 0.5)
    z = map_coordinates(dem_meta["smooth"], [dem_rows, dem_cols], order=1, mode="nearest").astype(np.float64)
    pad_r = full_r * SIM_FACTOR - nrows
    pad_c = full_c * SIM_FACTOR - ncols
    d_pad = np.pad(np.nan_to_num(initial_depth, nan=0.0), ((0, pad_r), (0, pad_c)))
    h20_full = d_pad.reshape(full_r, SIM_FACTOR, full_c, SIM_FACTOR).sum(axis=(1, 3)) / float(SIM_FACTOR * SIM_FACTOR)
    h_raw = h20_full[sim_r0:sim_r1, sim_c0:sim_c1].astype(np.float64)

    inside_cols = np.any(inside, axis=0)
    inside_indices = np.nonzero(inside_cols)[0]
    if not len(inside_indices):
        raise RuntimeError("DEM 与模拟网格没有重叠")
    last_in = int(inside_indices.max())
    edge_z = z[:, last_in]
    valley_rows = edge_z < (float(np.min(edge_z)) + 350.0)
    for c in range(last_in + 1, tw):
        z[:, c] = np.where(valley_rows, edge_z - 0.003 * (c - last_in) * DX_SIM, 1e5)
    active_outside = inside | (h_raw > 0.02)
    active_outside[:, last_in + 1:] = valley_rows[:, None]
    z = np.where(active_outside, z, 1e5)
    return {
        "z": z, "h_raw": h_raw, "bbox": (sim_r0, sim_c0, sim_r1, sim_c1),
        "full_shape": (full_r, full_c), "last_in": last_in, "valley_rows": valley_rows,
        "cellsize": cellsize, "nrows": nrows, "ncols": ncols,
    }


def _downsample_mask(mask: np.ndarray, factor: int = SIM_FACTOR) -> np.ndarray:
    height, width = mask.shape
    out_h = (height + factor - 1) // factor
    out_w = (width + factor - 1) // factor
    padded = np.pad(mask, ((0, out_h * factor - height), (0, out_w * factor - width)))
    return padded.reshape(out_h, factor, out_w, factor).any(axis=(1, 3))


def _low_cost_channel_path(
        cost: np.ndarray,
        domain: np.ndarray,
        start: Tuple[int, int],
        goal_mask: np.ndarray,
):
    height, width = cost.shape
    best = np.full((height, width), np.inf)
    previous = np.full((height, width, 2), -1, dtype=np.int16)
    best[start] = 0.0
    heap = [(0.0, start[0], start[1])]
    neighbors = [
        (-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
        (-1, -1, 2.0 ** 0.5), (-1, 1, 2.0 ** 0.5),
        (1, -1, 2.0 ** 0.5), (1, 1, 2.0 ** 0.5),
    ]
    goal = None
    while heap:
        current, row, col = heapq.heappop(heap)
        if current > float(best[row, col]) + 1e-9:
            continue
        if goal_mask[row, col]:
            goal = (row, col)
            break
        for dr, dc, step in neighbors:
            nr, nc = row + dr, col + dc
            if nr < 0 or nc < 0 or nr >= height or nc >= width or not domain[nr, nc]:
                continue
            elevation_cost = 1.0 + CHANNEL_ELEVATION_WEIGHT * max(
                0.0, float(cost[nr, nc]) - CHANNEL_ELEVATION_BASE
            )
            nxt = current + step * elevation_cost
            if nxt < float(best[nr, nc]) - 1e-9:
                best[nr, nc] = nxt
                previous[nr, nc] = (row, col)
                heapq.heappush(heap, (nxt, nr, nc))
    if goal is None:
        raise RuntimeError("无法在原始下游河道范围内找到湖口路径")
    path = []
    current = goal
    while current[0] >= 0:
        path.append((int(current[0]), int(current[1])))
        pr, pc = previous[current[0], current[1]]
        if pr < 0:
            break
        current = (int(pr), int(pc))
    # goal 是最终湖岸，start 是最下游目标；此顺序即“湖岸 -> 湖口 -> 下游”。
    return path

def _pick_downstream_target(main_mask: np.ndarray) -> Tuple[int, int]:
    rr, cc = np.nonzero(main_mask)
    if not len(rr):
        raise RuntimeError("原始下游帧没有可用河道像元")
    order = np.argsort(cc - 0.8 * rr)[::-1]
    for idx in order[:min(200, len(order))]:
        row, col = int(rr[idx]), int(cc[idx])
        rs, re = max(0, row - 2), min(main_mask.shape[0], row + 3)
        cs, ce = max(0, col - 2), min(main_mask.shape[1], col + 3)
        if int(main_mask[rs:re, cs:ce].sum()) >= 8:
            return row, col
    return int(rr[order[0]]), int(cc[order[0]])


def build_hybrid_domain(
        base: Dict[str, Any],
        notch_depth: float,
        guide_wet: np.ndarray,
        lake_drawdown: float = 0.0,
) -> Dict[str, Any]:
    z0 = base["z"].astype(np.float64)
    h_raw = base["h_raw"].astype(np.float64)
    if guide_wet is None or guide_wet.shape != z0.shape:
        raise ValueError("缺少与模拟网格一致的原始下游河道范围")
    th, tw = z0.shape
    r0, c0, _, _ = base["bbox"]
    wet = h_raw > 0.05
    components, count = label(wet, structure=np.ones((3, 3)))
    if count == 0:
        raise RuntimeError("初始湖体帧没有可用湖体")
    sizes = np.bincount(components.ravel())
    lake = components == (int(np.argmax(sizes[1:])) + 1)

    valid = z0 < 5000
    guide = guide_wet & valid
    downstream_component = guide & ~binary_dilation(lake, iterations=1)
    channel_labels, channel_count = label(downstream_component, structure=np.ones((3, 3)))
    if channel_count == 0:
        raise RuntimeError("原始下游帧没有可用河道范围")
    channel_sizes = np.bincount(channel_labels.ravel())
    main_channel = channel_labels == (int(np.argmax(channel_sizes[1:])) + 1)
    if int(main_channel.sum()) < 100:
        raise RuntimeError("原始下游淹没范围过小，无法约束河道")

    target = _pick_downstream_target(main_channel)
    guide_domain = binary_dilation(guide, iterations=2) & valid
    domain_labels, _ = label(guide_domain, structure=np.ones((3, 3)))
    domain = domain_labels == domain_labels[target]
    deep_lake = lake & (h_raw > max(0.5, float(lake_drawdown) + 0.5))
    if not np.any(deep_lake):
        deep_lake = lake & (h_raw > max(0.5, float(lake_drawdown) * 0.5))
    goal_mask = (deep_lake if np.any(deep_lake) else lake) & domain
    if not np.any(goal_mask):
        raise RuntimeError("无法确定初始湖体与下游河道的连接口")

    path = _low_cost_channel_path(z0, domain, target, goal_mask)
    if len(path) < 4:
        raise RuntimeError("下游河道路径过短")
    outlet_index = next((i for i, (row, col) in enumerate(path) if not lake[row, col]), len(path) - 1)
    outlet_index = max(1, min(len(path) - 1, outlet_index))

    path_mask = np.zeros((th, tw), dtype=bool)
    for row, col in path:
        path_mask[row, col] = True
    path_dist = distance_transform_edt(~path_mask)
    corridor = (path_dist <= CORRIDOR_RADIUS_CELLS) & valid
    for row, col in path:
        corridor[row, col] = True

    z = z0.copy()
    z[~corridor] = 1e5
    notch_i, notch_j = path[outlet_index]
    yi, xi = np.mgrid[0:th, 0:tw]
    notch = notch_depth * np.exp(-(((yi - notch_i) / 2.5) ** 2 + ((xi - notch_j) / 1.6) ** 2))
    z = np.maximum(z - notch, 0.0)

    connector_end = min(len(path), outlet_index + 8)
    connector_seed = np.zeros((th, tw), dtype=bool)
    for row, col in path[:connector_end]:
        connector_seed[row, col] = True
    connector_dist = distance_transform_edt(~connector_seed)
    inject_mask = np.zeros((th, tw), dtype=bool)
    for row, col in path[:connector_end]:
        inject_mask[max(0, row - 5):min(th, row + 6), max(0, col - 5):min(tw, col + 6)] = True
    inject_mask &= corridor & (z < 5000)
    inject_i, inject_j = path[min(len(path) - 1, outlet_index + 1)]
    weights = np.exp(-((connector_dist / 3.0) ** 2)) * inject_mask
    if weights.sum() <= 0:
        raise RuntimeError("开槽注入区域无效")
    weights /= float(weights.sum())

    outlet_seed = np.zeros((th, tw), dtype=bool)
    for row, col in path[-min(4, len(path)):]:
        outlet_seed[row, col] = True
    outlet_mask = binary_dilation(outlet_seed, iterations=1) & corridor

    path_points = np.asarray(path, dtype=np.float64) * DX_SIM
    path_length = float(np.linalg.norm(np.diff(path_points, axis=0), axis=1).sum()) if len(path) > 1 else 0.0
    return {
        "z": z, "corridor": corridor, "weights": weights, "lake": lake,
        "path": path, "outlet_mask": outlet_mask, "outlet_index": outlet_index,
        "notch_row": int((notch_i + r0) * SIM_FACTOR),
        "notch_col": int((notch_j + c0) * SIM_FACTOR),
        "notch_depth": float(notch_depth),
        "inject_row": int((inject_i + r0) * SIM_FACTOR),
        "inject_col": int((inject_j + c0) * SIM_FACTOR),
        "target_row": int((target[0] + r0) * SIM_FACTOR),
        "target_col": int((target[1] + c0) * SIM_FACTOR),
        "path_length_m": path_length,
    }

def release_factor(t: float, start_time: float, end_time: float, release_fraction: float) -> float:
    s = (float(t) - start_time) / max(end_time - start_time, 1e-9)
    s = min(1.0, max(0.0, s))
    return float(release_fraction) * (s * s * (3.0 - 2.0 * s))
def run_downstream_solver(domain: Dict[str, Any], start_time: int, end_time: int, target_times: List[int], initial_volume_m3: float, release_fraction: float):
    z = domain["z"]
    weights = domain["weights"]
    th, tw = z.shape
    qx = np.zeros((th, tw - 1), dtype=np.float64)
    qy = np.zeros((th - 1, tw), dtype=np.float64)
    qout = np.zeros((th, tw), dtype=np.float64)
    outlet_mask = domain.get("outlet_mask")
    if outlet_mask is None:
        outlet_mask = np.zeros((th, tw), dtype=bool)
        outlet_mask[:, -1] = z[:, -1] < 3000.0
    h = np.zeros((th, tw), dtype=np.float64)
    outflow = 0.0
    injected = 0.0
    steps = 0
    started = time.time()
    frames: Dict[int, np.ndarray] = {}
    t = float(start_time)
    for target in target_times:
        if target <= start_time:
            continue
        while t < target - 1e-9:
            hmax = float(h.max())
            dt = min(0.45, CFL_FACTOR * DX_SIM / max(math.sqrt(GRAVITY * max(hmax, 1e-3)), 1.0))
            if t + dt > target:
                dt = target - t
            delta_f = release_factor(t + dt, start_time, end_time, release_fraction) - release_factor(t, start_time, end_time, release_fraction)
            dV = initial_volume_m3 * delta_f
            h += dV * weights / (DX_SIM * DX_SIM)
            injected += dV
            eta = np.where(h > H_DRY, z + h, z)
            eta_l, eta_r = eta[:, :-1], eta[:, 1:]
            z_l, z_r = z[:, :-1], z[:, 1:]
            hf = np.maximum(np.maximum(eta_l, eta_r) - np.maximum(z_l, z_r), 0.0)
            qx_new = qx - GRAVITY * hf * dt / DX_SIM * (eta_r - eta_l)
            denom = 1.0 + GRAVITY * dt * MANNING_N * MANNING_N * np.abs(qx) / np.maximum(hf ** (7.0 / 3.0), 1e-12)
            qx_new /= np.maximum(denom, 1.0)
            qlim = FROUDE_LIMIT * hf * np.sqrt(GRAVITY * np.maximum(hf, 1e-9))
            qx_new = np.where(hf > H_DRY, np.clip(qx_new, -qlim, qlim), 0.0)
            cap_x = np.where(qx_new >= 0.0, h[:, :-1], h[:, 1:]) * DX_SIM / np.maximum(4.0 * dt, 1e-9)
            qx_new = np.clip(qx_new, -cap_x, cap_x)

            eta_u, eta_d = eta[:-1, :], eta[1:, :]
            z_u, z_d = z[:-1, :], z[1:, :]
            hfy = np.maximum(np.maximum(eta_u, eta_d) - np.maximum(z_u, z_d), 0.0)
            qy_new = qy - GRAVITY * hfy * dt / DX_SIM * (eta_d - eta_u)
            denom = 1.0 + GRAVITY * dt * MANNING_N * MANNING_N * np.abs(qy) / np.maximum(hfy ** (7.0 / 3.0), 1e-12)
            qy_new /= np.maximum(denom, 1.0)
            qlim = FROUDE_LIMIT * hfy * np.sqrt(GRAVITY * np.maximum(hfy, 1e-9))
            qy_new = np.where(hfy > H_DRY, np.clip(qy_new, -qlim, qlim), 0.0)
            cap_y = np.where(qy_new >= 0.0, h[:-1, :], h[1:, :]) * DX_SIM / np.maximum(4.0 * dt, 1e-9)
            qy_new = np.clip(qy_new, -cap_y, cap_y)

            eta_g = z - 0.05
            hf_o = np.maximum(eta - z, 0.0)
            qo = qout - GRAVITY * hf_o * dt / DX_SIM * (eta_g - eta)
            denom_o = 1.0 + GRAVITY * dt * MANNING_N * MANNING_N * np.abs(qout) / np.maximum(hf_o ** (7.0 / 3.0), 1e-12)
            qo /= np.maximum(denom_o, 1.0)
            qlim_o = FROUDE_LIMIT * hf_o * np.sqrt(GRAVITY * np.maximum(hf_o, 1e-9))
            qo = np.where(outlet_mask & (hf_o > H_DRY), np.clip(qo, 0.0, qlim_o), 0.0)
            qo = np.minimum(qo, h * DX_SIM / np.maximum(4.0 * dt, 1e-9))

            dh = np.zeros_like(h)
            dh[:, :-1] -= qx_new
            dh[:, 1:] += qx_new
            dh[:-1, :] -= qy_new
            dh[1:, :] += qy_new
            h_new = h + dt / DX_SIM * dh
            h_new -= dt / DX_SIM * qo
            h = np.maximum(h_new, 0.0)
            qx, qy, qout = qx_new, qy_new, qo
            outflow += float(qo.sum()) * DX_SIM * dt
            t += dt
            steps += 1
        frames[int(target)] = h.astype(np.float32).copy()
        wet = h > 0.05
        if np.any(wet):
            print(f"[{int(target):3d}s] downstream wet={int(wet.sum()):6d} max={h.max():6.2f}m steps={steps}", flush=True)
    remaining = float(h.sum()) * DX_SIM * DX_SIM
    info = {
        "steps": steps,
        "elapsedSeconds": round(time.time() - started, 2),
        "initialLakeVolumeM3": round(initial_volume_m3, 1),
        "injectedVolumeM3": round(injected, 1),
        "outflowVolumeM3": round(outflow, 1),
        "downstreamRemainingVolumeM3": round(remaining, 1),
        "relativeMassError": round((remaining + outflow - injected) / max(injected, 1e-9), 8),
    }
    return frames, info
def lake_drawdown_for_fraction(h_pos: np.ndarray, remaining_fraction: float, max_depth: float) -> float:
    target = float(h_pos.sum()) * max(0.0, min(1.0, remaining_fraction))
    lo, hi = 0.0, float(max_depth)
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if float(np.maximum(h_pos - mid, 0.0).sum()) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def upsample_downstream_5m(h20: np.ndarray, bbox: Tuple[int, int, int, int], full_shape: Tuple[int, int], rr: np.ndarray, cc: np.ndarray) -> np.ndarray:
    full = np.zeros(full_shape, dtype=np.float64)
    r0, c0, r1, c1 = bbox
    full[r0:r1, c0:c1] = h20
    mapped = map_coordinates(full, [rr, cc], order=1, mode="constant", cval=0.0)
    return np.maximum(mapped, 0.0)


def metrics(grid: np.ndarray, cellsize: float, wet_threshold: float = 0.05) -> Dict[str, Any]:
    wet = np.isfinite(grid) & (grid > wet_threshold)
    values = grid[wet]
    if not values.size:
        return {"wetCells": 0, "maxDepth": 0.0, "volumeM3": 0.0, "bbox": None, "centroid": None}
    rr, cc = np.nonzero(wet)
    return {
        "wetCells": int(values.size),
        "maxDepth": round(float(values.max()), 4),
        "volumeM3": round(float(np.nan_to_num(grid, nan=0.0).sum() * cellsize * cellsize), 1),
        "bbox": [int(rr.min()), int(cc.min()), int(rr.max()), int(cc.max())],
        "centroid": [round(float(rr.mean()), 2), round(float(cc.mean()), 2)],
    }


def make_contact_sheet(path: Path, preview_arrays: Dict[int, np.ndarray], times: List[int], global_max: float, crop: Tuple[int, int, int, int], copy_frames: int) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.colors import LinearSegmentedColormap, PowerNorm
        from matplotlib.font_manager import FontProperties
    except Exception as exc:
        print(f"预览图生成跳过: {type(exc).__name__}: {exc}", flush=True)
        return
    cmap = LinearSegmentedColormap.from_list("notched_water", ["#06111d", "#164e8a", "#23b5d3", "#f6e17a"])
    cmap.set_bad("#08131f")
    norm = PowerNorm(gamma=0.6, vmin=0.0, vmax=max(global_max, 1e-6))
    r0, r1, c0, c1 = crop
    font_path = r"C:\Windows\Fonts\msyh.ttc"
    font = FontProperties(fname=font_path) if Path(font_path).is_file() else None
    title_kw = {"fontproperties": font} if font else {}
    fig, axes = plt.subplots(4, 4, figsize=(18, 15), facecolor="#06111d")
    for axis, t in zip(axes.ravel(), times):
        arr = preview_arrays.get(t, np.zeros((max(1, r1 - r0), max(1, c1 - c0)), dtype=np.float32))
        axis.imshow(np.ma.masked_less_equal(arr, 0.05), cmap=cmap, norm=norm, interpolation="bilinear", aspect="auto")
        axis.set_title(f"t={t}s  最大水深={float(arr.max()):.1f}m", color="#eaf6ff", fontsize=11, **title_kw)
        axis.set_xticks([])
        axis.set_yticks([])
        axis.set_facecolor("#08131f")
    fig.suptitle(f"堰塞坝开槽泄流情景（第{copy_frames}帧后开槽 · 地形约束二维水动力简化模拟）", color="#eaf6ff", fontsize=17, **title_kw)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    fig.savefig(path, dpi=130, facecolor=fig.get_facecolor())
    plt.close(fig)
def generate(source_dir: Path, output_dir: Path, dem_path: Path, force: bool, make_preview: bool,
             copy_frames: int, release_fraction: float, notch_depth: float) -> Dict[str, Any]:
    source_dir = source_dir.resolve()
    output_dir = output_dir.resolve()
    if not (source_dir / "frames_meta.json").is_file():
        raise FileNotFoundError(source_dir / "frames_meta.json")
    if not dem_path.is_file():
        raise FileNotFoundError(f"DEM 文件不存在: {dem_path}")
    source_meta = json.loads((source_dir / "frames_meta.json").read_text(encoding="utf-8"))
    files = list(source_meta.get("frameFiles") or [])
    times = [int(v) for v in (source_meta.get("frameTimes") or [])]
    if not files or len(files) != len(times):
        raise ValueError("源 frames_meta.json 的 frameFiles 与 frameTimes 不一致")
    pairs = sorted(zip(times, files))
    if copy_frames < 1 or copy_frames >= len(pairs):
        raise ValueError(f"copy_frames 必须在 1 到 {len(pairs) - 1} 之间")
    initial_time, initial_name = pairs[copy_frames - 1]
    first_generated_time, _ = pairs[copy_frames]
    final_time, final_name = pairs[-1]
    prepare_output(output_dir, force)

    nrows, ncols = int(source_meta["nrows"]), int(source_meta["ncols"])
    cellsize = float(source_meta["cellsize"])
    header, initial_depth = read_asc(source_dir / initial_name)
    _, final_depth = read_asc(source_dir / final_name)
    initial_5 = np.nan_to_num(initial_depth, nan=0.0).astype(np.float64)
    h_pos = initial_5[initial_5 > 0.0].astype(np.float64)
    initial_volume_m3 = float(h_pos.sum() * cellsize * cellsize)
    max_depth_initial = float(h_pos.max()) if h_pos.size else 0.0
    final_release = release_factor(int(final_time), int(initial_time), int(final_time), release_fraction)
    final_drawdown = lake_drawdown_for_fraction(h_pos, 1.0 - final_release, max_depth_initial)

    dem_data, dem_meta = read_dem(dem_path)
    base = build_base_grid(source_meta, initial_depth, dem_data, dem_meta)
    guide_full = _downsample_mask(np.isfinite(final_depth) & (final_depth > 0.05), SIM_FACTOR)
    guide_r0, guide_c0, guide_r1, guide_c1 = base["bbox"]
    guide_wet = guide_full[guide_r0:guide_r1, guide_c0:guide_c1]
    domain = build_hybrid_domain(base, notch_depth, guide_wet, final_drawdown)
    target_times = [int(t) for t, _ in pairs[copy_frames:]]
    downstream_frames, solver_info = run_downstream_solver(
        domain, int(initial_time), int(final_time), target_times, initial_volume_m3, release_fraction,
    )
    print(f"第1～{copy_frames}帧（1～{initial_time}s）直接复制未开槽数据；第{copy_frames + 1}帧（{first_generated_time}s）起开始开槽泄流", flush=True)
    print(f"下游求解完成: {solver_info}", flush=True)

    full_r, full_c = int(base["full_shape"][0]), int(base["full_shape"][1])
    sim_bbox = tuple(int(v) for v in base["bbox"])
    rows_idx = (np.arange(nrows, dtype=np.float64) + 0.5) / SIM_FACTOR - 0.5
    cols_idx = (np.arange(ncols, dtype=np.float64) + 0.5) / SIM_FACTOR - 0.5
    rr5, cc5 = np.meshgrid(rows_idx, cols_idx, indexing="ij")

    preview_times = [1, 10, 50, 100, 120, 130, 140, 150, 180, 200, 220, 240, 255, 280, 290, 300]
    preview_arrays: Dict[int, np.ndarray] = {}
    crop = (500, nrows, 700, ncols)
    small_crop = (crop[0] // 4, min((nrows + 3) // 4, crop[1] // 4 + 1), crop[2] // 4, min((ncols + 3) // 4, crop[3] // 4 + 1))
    computed_max_depth = 0.0
    frame_metrics: List[Dict[str, Any]] = []
    frame_aux: List[Dict[str, Any]] = []
    t0 = time.time()

    for index, (t, name) in enumerate(pairs):
        out_path = output_dir / name
        if index < copy_frames:
            source_path = source_dir / name
            shutil.copy2(source_path, out_path)
            frame = read_asc(source_path)[1]
            kind = "copied"
            debug = {"lakeDrawdownM": 0.0, "lakeVolumeM3": None, "downstreamVolumeM3": 0.0}
        else:
            downstream20 = downstream_frames[int(t)]
            down5 = upsample_downstream_5m(downstream20, sim_bbox, (full_r, full_c), rr5, cc5)
            target_down_sum = float(downstream20.sum()) * float(SIM_FACTOR * SIM_FACTOR)
            if down5.sum() > 0.0 and target_down_sum > 0.0:
                down5 *= target_down_sum / float(down5.sum())
            frac = release_factor(t, int(initial_time), int(final_time), release_fraction)
            drawdown = lake_drawdown_for_fraction(h_pos, 1.0 - frac, max_depth_initial)
            lake5 = np.maximum(initial_5 - drawdown, 0.0)
            frame = (lake5 + down5).astype(np.float32)
            write_asc(out_path, header, frame)
            kind = "simulated"
            debug = {
                "lakeDrawdownM": round(float(drawdown), 4),
                "lakeVolumeM3": round(float(lake5.sum() * cellsize * cellsize), 1),
                "downstreamVolumeM3": round(float(down5.sum() * cellsize * cellsize), 1),
                "releaseFraction": round(float(frac), 6),
            }
        metric = metrics(frame, cellsize)
        metric.update({"file": name, "time": int(t), "kind": kind})
        frame_metrics.append(metric)
        frame_aux.append({"time": int(t), **debug, "volumeM3": metric["volumeM3"], "maxDepth": metric["maxDepth"]})
        computed_max_depth = max(computed_max_depth, float(metric["maxDepth"]))
        if t in preview_times:
            small = downsample_max(np.nan_to_num(frame, nan=0.0), 4)
            preview_arrays[int(t)] = small[small_crop[0]:small_crop[1], small_crop[2]:small_crop[3]]
        if (index + 1) % 5 == 0 or index == len(pairs) - 1:
            print(f"[{index + 1:02d}/{len(pairs)}] {name} max={metric['maxDepth']:.2f}m vol={metric['volumeM3'] / 1e6:.3f}Mm3", flush=True)

    for name in ("terrain.asc", "terrain_input.tif"):
        src_path = source_dir / name
        if src_path.is_file():
            shutil.copy2(src_path, output_dir / name)
    generated_at = datetime.now(CST).isoformat(timespec="seconds")
    display_global_max = max(float(source_meta.get("globalMax") or 0.0), computed_max_depth)
    generated_times = [int(t) for t, _ in pairs[copy_frames:]]
    # 与既有阶段定义一致：开槽后前两个时间点作为过渡，再进入沿河道传播阶段。
    channel_start_candidates = [t for t in generated_times if t >= int(first_generated_time) + 20]
    channel_start_time = channel_start_candidates[0] if channel_start_candidates else int(first_generated_time)
    transition_end_time = max(
        (t for t in generated_times if t < channel_start_time),
        default=int(first_generated_time),
    )
    phase_ranges = [
        {"key": "lake_filling", "label": "堰塞湖形成过程（与未开槽一致）", "start": 1, "end": int(initial_time)},
        {"key": "notch_transition", "label": "开槽泄流过渡", "start": int(first_generated_time), "end": int(transition_end_time)},
        {"key": "channel_flow", "label": "沿真实河道向下游传播", "start": int(channel_start_time), "end": 255},
        {"key": "downstream_attenuation", "label": "下游衰减与退水", "start": 256, "end": int(final_time)},
    ]
    final_aux = next((item for item in frame_aux if item["time"] == final_time), {})
    scenario_generation = {
        "method": "hybrid_reservoir_drawdown_downstream_local_inertial_2d",
        "solverName": "hybrid_reservoir_drawdown_downstream_local_inertial_2d",
        "sourceScenario": "suanfa/kuijue",
        "terrainDem": str(dem_path),
        "terrainDemName": dem_path.name,
        "description": f"前{copy_frames}帧（1～{int(initial_time)}s）与未开槽原始数据逐字节一致；从第{copy_frames + 1}帧（{int(first_generated_time)}s）起，以第{copy_frames}帧（{int(initial_time)}s）湖体为初值，按体积守恒连续降低湖面；下游路径由原始未开槽最终帧淹没范围和DEM河谷共同约束，从真实湖口注入并沿河道用局部惯性浅水模型演进。",
        "initialFrameIndex": int(copy_frames),
        "initialFrameFile": initial_name,
        "initialFrameTime": int(initial_time),
        "firstGeneratedTime": int(first_generated_time),
        "copiedPrefixFrames": int(copy_frames),
        "simulationCellMeters": DX_SIM,
        "outputCellMeters": cellsize,
        "simulationGridBBox": list(sim_bbox),
        "releaseFraction": float(release_fraction),
        "manningN": MANNING_N,
        "froudeLimit": FROUDE_LIMIT,
        "cflFactor": CFL_FACTOR,
        "corridorRadiusCells": CORRIDOR_RADIUS_CELLS,
        "valleyPathCells": len(domain["path"]),
        "valleyPathLengthMeters": round(float(domain["path_length_m"]), 1),
        "channelGuideFrame": final_name,
        "outletPathIndex": int(domain["outlet_index"]),
        "outletRowCol": [domain["notch_row"], domain["notch_col"]],
        "targetRowCol": [domain["target_row"], domain["target_col"]],
        "notchCenterRowCol": [domain["notch_row"], domain["notch_col"]],
        "notchDepthMeters": float(notch_depth),
        "injectionCenterRowCol": [domain["inject_row"], domain["inject_col"]],
        "solverInfo": {
            **solver_info,
            "lakeDrawdownAtEndMeters": round(float(final_aux.get("lakeDrawdownM", 0.0)), 3),
            "finalLakeVolumeM3": final_aux.get("lakeVolumeM3"),
        },
        "generatedAt": generated_at,
        "note": "基于 DEM 的简化二维水动力模拟，未经过实测流量、糙率与开槽尺寸率定，不作为工程设计成果。",
    }
    new_meta = dict(source_meta)
    new_meta.update({
        "model": "kuijue",
        "scenarioId": "notched_open_channel",
        "scenarioName": f"堰塞坝开槽泄流情景（第{copy_frames}帧后开槽）",
        "scenarioType": "hybrid_reservoir_drawdown_local_inertial_2d",
        "basedOn": "suanfa/kuijue",
        "physicalSimulation": True,
        "simplifiedPhysics": True,
        "calibrated": False,
        "staticDemo": True,
        "syntheticDemo": False,
        "field": source_meta.get("field", "water"),
        "globalMax": round(float(display_global_max), 4),
        "sourceGlobalMax": round(float(source_meta.get("globalMax") or 0.0), 4),
        "computedMaxDepth": round(float(computed_max_depth), 4),
        "frameCount": len(pairs),
        "frameTimes": [int(t) for t, _ in pairs],
        "frameFiles": [name for _, name in pairs],
        "phaseRanges": phase_ranges,
        "scenarioGeneration": scenario_generation,
        "terrainFile": "terrain.asc",
        "terrainInput": "terrain_input.tif" if (source_dir / "terrain_input.tif").is_file() else None,
    })
    (output_dir / "frames_meta.json").write_text(json.dumps(new_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    comparison = {}
    for t in sorted(set(int(v) for v in (first_generated_time, channel_start_time, 180, 240, 300))):
        source_path = source_dir / f"Depth{t}.txt"
        if source_path.is_file():
            source_metric = metrics(read_asc(source_path)[1], cellsize)
            comparison[str(t)] = {"original": source_metric, "notched": next((m for m in frame_metrics if m["time"] == t), None)}
    report = {
        "scenarioId": "notched_open_channel",
        "scenarioName": new_meta["scenarioName"],
        "generatedAt": generated_at,
        "sourceDir": str(source_dir),
        "outputDir": str(output_dir),
        "elapsedSeconds": round(time.time() - t0, 2),
        "frameCount": len(pairs),
        "globalMax": new_meta["globalMax"],
        "computedMaxDepth": new_meta["computedMaxDepth"],
        "sourceGlobalMax": new_meta["sourceGlobalMax"],
        "copiedFrames": [name for _, name in pairs[:copy_frames]],
        "generatedFrames": [name for _, name in pairs[copy_frames:]],
        "firstNPrefixFramesIdentical": int(copy_frames),
        "scenarioGeneration": scenario_generation,
        "comparison": comparison,
        "frames": frame_metrics,
        "frameDetails": frame_aux,
        "limitations": [
            "本数据使用湖体连续降水位 + 下游局部惯性浅水模型，未进行实测流量、糙率和开槽尺寸率定。",
            f"前{copy_frames}帧与未开槽原始数据逐字节一致；从第{copy_frames + 1}帧（{int(first_generated_time)}s）起体现开槽泄流。",
            "下游路径由原始未开槽下游淹没范围约束的真实河谷确定，再由局部惯性模型计算演进，未使用固定宽度直线通道。",
        ],
    }
    (output_dir / "generation_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    diagnostics = {
        "scenarioId": "notched_open_channel",
        "method": scenario_generation["method"],
        "firstNPrefixFramesIdentical": int(copy_frames),
        "notch": {
            "centerRowCol": [domain["notch_row"], domain["notch_col"]],
            "depthMeters": float(notch_depth),
            "simCellMeters": DX_SIM,
        },
        "valleyPath": {
            "cells": len(domain["path"]),
            "lengthMeters": round(float(domain["path_length_m"]), 1),
            "corridorRadiusCells": CORRIDOR_RADIUS_CELLS,
            "outletPathIndex": int(domain["outlet_index"]),
            "outletRowCol": [domain["notch_row"], domain["notch_col"]],
            "targetRowCol": [domain["target_row"], domain["target_col"]],
        },
        "solverInfo": scenario_generation["solverInfo"],
        "frameDetails": frame_aux,
        "frames": frame_metrics,
    }
    (output_dir / "notched_diagnostics.json").write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if make_preview:
        make_contact_sheet(output_dir / "preview_contact_sheet.jpg", preview_arrays, preview_times, display_global_max, small_crop, copy_frames)
    readme = f"""# 堰塞坝开槽泄流情景（第{copy_frames}帧后开槽）

本目录基于 `suanfa/kuijue` 现有静态帧独立生成，**不修改原始目录**。

## 生成方法

- **前 {copy_frames} 帧（1～{int(initial_time)} 秒）与未开槽原始数据逐字节完全一致**；
- 从第 {copy_frames} 帧（{int(initial_time)} 秒）的堰塞湖水体继续计算，从第 {copy_frames + 1} 帧（{int(first_generated_time)} 秒）开始体现开槽泄流；
- 湖体按体积守恒连续降低水位，释放比例 {release_fraction:.0%}；
- 下游路径由原始未开槽最终帧淹没范围和 DEM 河谷共同约束，从初始湖体真实湖口注入；
- 使用 20 m 网格局部惯性浅水模型，在河道中心线两侧约 {CORRIDOR_RADIUS_CELLS} 个模拟像元（总宽约 240 m）的走廊内演进；
- 水流沿真实弯曲沟道转弯、展宽和衰减，不采用固定宽度直线水带；
- 计算结果映射回原始 5 m 网格，保持 74 帧时间轴和 ASC 格式；
- `globalMax` 沿用未开槽场景的色标上限，确保共同帧使用同一套渲染比例。

## 帧阶段

| 时间范围 | 含义 |
|---|---|
| 1～{int(initial_time)} | 与未开槽工况逐字节一致 |
| {int(first_generated_time)}～{int(transition_end_time)} | 开槽泄流过渡 |
| {int(channel_start_time)}～255 | 沿真实河谷向下游传播 |
| 256～{int(final_time)} | 下游衰减与退水 |

## 限制

这是简化二维水动力模拟，不是经过实测校准的工程设计模型。正式工程分析仍需结合实测地形、流量、糙率和开槽尺寸进行率定。

生成时间：{generated_at}
"""
    (output_dir / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    shutil.copy2(Path(__file__).resolve(), output_dir / "generate_kuijue_notched_flow.py")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=f"生成第{DEFAULT_COPY_FRAMES}帧后开槽的地形约束 kuijue 历史回放数据")
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--dem", type=Path, default=DEFAULT_DEM_PATH)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--no-preview", action="store_true")
    parser.add_argument("--copy-frames", type=int, default=DEFAULT_COPY_FRAMES)
    parser.add_argument("--release-fraction", type=float, default=RELEASE_FRACTION)
    parser.add_argument("--notch-depth", type=float, default=NOTCH_DEPTH)
    args = parser.parse_args()
    try:
        report = generate(
            args.source_dir, args.output_dir, args.dem, args.force,
            not args.no_preview, args.copy_frames, args.release_fraction, args.notch_depth,
        )
    except Exception as exc:
        print(f"生成失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"生成完成: {args.output_dir}")
    print(f"帧数={report['frameCount']} 前{report['firstNPrefixFramesIdentical']}帧与未开槽一致 色标上限={report['globalMax']}m")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())