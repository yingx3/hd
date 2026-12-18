#!/usr/bin/env python3
"""Generate a terrain-constrained notched-dam kuijue scenario.

The original ``suanfa/kuijue`` frames stay untouched.  The first 1/3/5/7/10 s
frames are copied from the original scenario; later frames are advanced with a
local-inertial shallow-water approximation on the SeDongPu 30 m DEM.  A short,
smooth notch is cut at the natural outlet; water then follows the DEM valley
instead of a fixed-width synthetic corridor.  The 20 m solver result is mapped
back to the original 5 m grid while preserving the original frame time axis.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import xml.parsers.expat  # load pyexpat before GDAL/rasterio to avoid Windows DLL conflict
from PIL import Image
from pyproj import Transformer
from scipy.ndimage import distance_transform_edt, gaussian_filter, map_coordinates

try:
    import rasterio
except Exception:
    rasterio = None

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_DIR = ROOT / "suanfa" / "kuijue"
DEFAULT_OUTPUT_DIR = ROOT.parent.parent / "算法" / "kuijue_notched"
DEFAULT_DEM_PATH = ROOT.parent.parent / "算法" / "案例" / "色东普" / "SeDongPu_DEM_30m.tif"
EARLY_TIMES = (1, 3, 5, 7, 10)
SIM_FACTOR = 4          # 20 m simulation cells for a 5 m output grid
DX_SIM = 5.0 * SIM_FACTOR
MANNING_N = 0.020
FROUDE_LIMIT = 1.0
CFL_FACTOR = 0.22
H_DRY = 0.03
GRAVITY = 9.81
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
    nodata = header.get("nodata_value", -9999.0)
    grid[grid == nodata] = np.nan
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


def block_average(values: np.ndarray, factor: int) -> np.ndarray:
    rows, cols = values.shape
    grown_r, grown_c = (rows + factor - 1) // factor, (cols + factor - 1) // factor
    padded = np.pad(values, ((0, grown_r * factor - rows), (0, grown_c * factor - cols)), mode="constant")
    return padded.reshape(grown_r, factor, grown_c, factor).mean(axis=(1, 3))


def read_dem(dem_path: Path) -> Tuple[np.ndarray, Any]:
    if rasterio is not None:
        try:
            with rasterio.open(dem_path) as source:
                data = source.read(1).astype(np.float32)
                transform = source.transform
                crs = source.crs
                nodata = source.nodata
            valid = np.isfinite(data) & (data > 0)
            if nodata is not None:
                valid &= data != nodata
            return data, {"transform": transform, "crs": crs, "valid": valid, "source": "rasterio"}
        except Exception as exc:
            print(f"rasterio 读取 DEM 失败，改用 PIL: {exc}", flush=True)
    image = Image.open(dem_path)
    data = np.asarray(image, dtype=np.float32)
    # Known GeoTIFF tags for SeDongPu_DEM_30m.tif (fallback only).
    tags = image.tag_v2
    tie = tags.get(33922, (0, 0, 0, 94.88419255901081, 29.815263942983744, 0))
    scale = tags.get(33550, (0.00026949458523585647, 0.00026949458523585647, 0))
    from rasterio.transform import Affine
    transform = Affine(scale[0], 0.0, tie[3], 0.0, -scale[1], tie[4])
    from rasterio.crs import CRS
    crs = CRS.from_epsg(4326)
    valid = np.isfinite(data) & (data > 0)
    return data, {"transform": transform, "crs": crs, "valid": valid, "source": "PIL"}


def prepare_output(output_dir: Path, force: bool) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    existing = list(output_dir.glob("Depth*.txt")) + [
        output_dir / name for name in (
            "frames_meta.json", "generation_report.json", "notched_diagnostics.json",
            "README.md", "preview_contact_sheet.jpg", "generate_kuijue_notched.py",
            "generate_kuijue_notched_flow.py",
        )
    ]
    if any(p.exists() for p in existing) and not force:
        raise FileExistsError(f"输出目录已有数据: {output_dir}，请使用 --force 覆盖")
    if force:
        for path in output_dir.glob("Depth*.txt"):
            if path.is_file():
                path.unlink()
        for path in existing:
            if path.is_file():
                path.unlink()


def downsample_max(grid: np.ndarray, factor: int = 4) -> np.ndarray:
    h, w = grid.shape
    oh, ow = (h + factor - 1) // factor, (w + factor - 1) // factor
    padded = np.pad(np.nan_to_num(grid, nan=0.0), ((0, oh * factor - h), (0, ow * factor - w)), constant_values=0.0)
    return padded.reshape(oh, factor, ow, factor).max(axis=(1, 3))


def build_simulation_grid(source_meta: Dict[str, Any], d10: np.ndarray, dem_data: np.ndarray, dem_meta: Dict[str, Any], notch_row: int, notch_col: int, notch_depth: float):
    nrows, ncols = int(source_meta["nrows"]), int(source_meta["ncols"])
    base_cs = float(source_meta["cellsize"])
    full_r = (nrows + SIM_FACTOR - 1) // SIM_FACTOR
    full_c = (ncols + SIM_FACTOR - 1) // SIM_FACTOR
    wet = np.isfinite(d10) & (d10 > 0.05)
    rr, cc = np.nonzero(wet)
    if not len(rr):
        raise RuntimeError("Depth10 没有有效水体")
    sim_r0 = max(0, int(np.floor(rr.min() / SIM_FACTOR)) - 30)
    sim_c0 = max(0, int(np.floor(cc.min() / SIM_FACTOR)) - 40)
    sim_r1, sim_c1 = full_r, full_c
    th, tw = sim_r1 - sim_r0, sim_c1 - sim_c0
    xll = float(source_meta["xllcorner"]) + float(source_meta.get("offsetEastM", 0.0))
    yll = float(source_meta["yllcorner"]) + float(source_meta.get("offsetNorthM", 0.0))
    grid_crs = str(source_meta.get("crs", "EPSG:32646"))

    rr20, cc20 = np.mgrid[sim_r0:sim_r1, sim_c0:sim_c1]
    x = xll + (cc20 + 0.5) * DX_SIM
    y = yll + nrows * base_cs - (rr20 + 0.5) * DX_SIM
    transformer = Transformer.from_crs(grid_crs, dem_meta["crs"], always_xy=True)
    dem_x, dem_y = transformer.transform(x, y)
    inv = ~dem_meta["transform"]
    dem_cols = inv.a * dem_x + inv.b * dem_y + inv.c
    dem_rows = inv.d * dem_x + inv.e * dem_y + inv.f
    inside = (dem_rows >= -0.5) & (dem_rows <= dem_data.shape[0] - 0.5) & (dem_cols >= -0.5) & (dem_cols <= dem_data.shape[1] - 0.5)

    valid = dem_meta["valid"]
    if not np.any(valid):
        raise RuntimeError("DEM 没有有效高程")
    nearest_idx = distance_transform_edt(~valid, return_distances=False, return_indices=True)
    dem_nearest = dem_data[tuple(nearest_idx)]
    dem_smooth = gaussian_filter(dem_nearest.astype(np.float64), 1.0)
    z = map_coordinates(dem_smooth, [dem_rows, dem_cols], order=1, mode="nearest").astype(np.float64)

    # Conservative 20 m initial depth from the original 5 m frame.
    pad_r = full_r * SIM_FACTOR - nrows
    pad_c = full_c * SIM_FACTOR - ncols
    d10_pad = np.pad(np.nan_to_num(d10, nan=0.0), ((0, pad_r), (0, pad_c)))
    h20_full = d10_pad.reshape(full_r, SIM_FACTOR, full_c, SIM_FACTOR).sum(axis=(1, 3)) / float(SIM_FACTOR * SIM_FACTOR)
    h0 = h20_full[sim_r0:sim_r1, sim_c0:sim_c1].astype(np.float32)
    h_init = gaussian_filter(h0.astype(np.float64), 0.5)
    h_init = np.maximum(h_init, 0.0)
    h_init *= float(h0.sum()) / max(float(h_init.sum()), 1e-9)

    # Extend the DEM valley a short distance beyond the eastern DEM edge.
    inside_cols = np.any(inside, axis=0)
    inside_indices = np.nonzero(inside_cols)[0]
    if not len(inside_indices):
        raise RuntimeError("DEM 与目标网格没有重叠")
    last_in = int(inside_indices.max())
    edge_z = z[:, last_in]
    valley_rows = edge_z < (float(np.min(edge_z)) + 350.0)
    for c in range(last_in + 1, tw):
        z[:, c] = np.where(valley_rows, edge_z - 0.003 * (c - last_in) * DX_SIM, 1e5)
    active_outside = inside | (h0 > 0.02)
    active_outside[:, last_in + 1:] = valley_rows[:, None]
    z = np.where(active_outside, z, 1e5)

    # Smooth notch cut at the natural outlet (grid coordinates converted to sim grid).
    notch_i = int(round(notch_row / SIM_FACTOR - sim_r0))
    notch_j = int(round(notch_col / SIM_FACTOR - sim_c0))
    if not (0 <= notch_i < th and 0 <= notch_j < tw):
        raise ValueError("开槽位置超出模拟区域")
    yi, xi = np.mgrid[0:th, 0:tw]
    notch = notch_depth * np.exp(-(((yi - notch_i) / 1.6) ** 2 + ((xi - notch_j) / 3.0) ** 2))
    z = z - notch
    z = np.maximum(z, 0.0)
    gy, gx = np.gradient(z, DX_SIM, DX_SIM)
    return {
        "z": z, "h_init": h_init, "h0": h0, "inside": inside,
        "bbox": (sim_r0, sim_c0, sim_r1, sim_c1),
        "full_shape": (full_r, full_c), "notch_sim": (notch_i, notch_j),
        "edge_z": edge_z, "valley_rows": valley_rows, "last_in": last_in,
        "sym_slope": float(np.median(np.hypot(gx, gy))),
    }


def make_frame_solver(grid: Dict[str, Any], source_meta: Dict[str, Any], target_times: List[int], notch_label: str):
    z = grid["z"]
    h = grid["h_init"].astype(np.float64).copy()
    th, tw = z.shape
    qx = np.zeros((th, tw - 1), dtype=np.float64)
    qy = np.zeros((th - 1, tw), dtype=np.float64)
    qout = np.zeros(th, dtype=np.float64)
    out_rows = z[:, -1] < 3000.0

    def step(dt: float):
        nonlocal qx, qy, qout, h
        eta = np.where(h > H_DRY, z + h, z)
        # X faces
        eta_l, eta_r = eta[:, :-1], eta[:, 1:]
        z_l, z_r = z[:, :-1], z[:, 1:]
        hf = np.maximum(np.maximum(eta_l, eta_r) - np.maximum(z_l, z_r), 0.0)
        deta = eta_r - eta_l
        qx_new = qx - GRAVITY * hf * dt / DX_SIM * deta
        denom = 1.0 + GRAVITY * dt * MANNING_N * MANNING_N * np.abs(qx) / np.maximum(hf ** (7.0 / 3.0), 1e-12)
        qx_new = qx_new / np.maximum(denom, 1.0)
        qlim = FROUDE_LIMIT * hf * np.sqrt(GRAVITY * np.maximum(hf, 1e-9))
        qx_new = np.where(hf > H_DRY, np.clip(qx_new, -qlim, qlim), 0.0)
        qcap_x = np.where(qx_new >= 0.0, h[:, :-1], h[:, 1:]) * DX_SIM / np.maximum(4.0 * dt, 1e-9)
        qx_new = np.clip(qx_new, -qcap_x, qcap_x)
        # Y faces
        eta_u, eta_d = eta[:-1, :], eta[1:, :]
        z_u, z_d = z[:-1, :], z[1:, :]
        hfy = np.maximum(np.maximum(eta_u, eta_d) - np.maximum(z_u, z_d), 0.0)
        detay = eta_d - eta_u
        qy_new = qy - GRAVITY * hfy * dt / DX_SIM * detay
        denomy = 1.0 + GRAVITY * dt * MANNING_N * MANNING_N * np.abs(qy) / np.maximum(hfy ** (7.0 / 3.0), 1e-12)
        qy_new = qy_new / np.maximum(denomy, 1.0)
        qlimy = FROUDE_LIMIT * hfy * np.sqrt(GRAVITY * np.maximum(hfy, 1e-9))
        qy_new = np.where(hfy > H_DRY, np.clip(qy_new, -qlimy, qlimy), 0.0)
        qcap_y = np.where(qy_new >= 0.0, h[:-1, :], h[1:, :]) * DX_SIM / np.maximum(4.0 * dt, 1e-9)
        qy_new = np.clip(qy_new, -qcap_y, qcap_y)
        # East open boundary: dry ghost cell outside the valley continuation.
        eta_l = eta[:, -1]
        z_l = z[:, -1]
        z_g = z_l - 0.05
        eta_g = z_g
        hf_o = np.maximum(np.maximum(eta_l, eta_g) - np.maximum(z_l, z_g), 0.0)
        qo = qout - GRAVITY * hf_o * dt / DX_SIM * (eta_g - eta_l)
        denom_o = 1.0 + GRAVITY * dt * MANNING_N * MANNING_N * np.abs(qout) / np.maximum(hf_o ** (7.0 / 3.0), 1e-12)
        qo = qo / np.maximum(denom_o, 1.0)
        qlim_o = FROUDE_LIMIT * hf_o * np.sqrt(GRAVITY * np.maximum(hf_o, 1e-9))
        qo = np.where(out_rows & (hf_o > H_DRY), np.clip(qo, 0.0, qlim_o), 0.0)
        qcap_o = h[:, -1] * DX_SIM / np.maximum(4.0 * dt, 1e-9)
        qo = np.minimum(qo, qcap_o)
        # Continuity
        dh = np.zeros_like(h)
        dh[:, :-1] -= qx_new
        dh[:, 1:] += qx_new
        dh[:-1, :] -= qy_new
        dh[1:, :] += qy_new
        h_new = h + dt / DX_SIM * dh
        h_new[:, -1] -= dt / DX_SIM * qo
        h_new = np.maximum(h_new, 0.0)
        h_new[h_new < 1e-6] = 0.0
        qx, qy, qout, h = qx_new, qy_new, qo, h_new

    t = 10.0
    out: Dict[int, np.ndarray] = {}
    outflow = 0.0
    steps = 0
    started = time.time()
    for target in target_times:
        if target <= 10:
            continue
        while t < target - 1e-9:
            hmax = float(h.max())
            dt = min(0.45, CFL_FACTOR * DX_SIM / max(math.sqrt(GRAVITY * max(hmax, 1e-3)), 1.0))
            if t + dt > target:
                dt = target - t
            step(dt)
            outflow += float(qout.sum()) * DX_SIM * dt
            t += dt
            steps += 1
        out[int(target)] = h.astype(np.float32).copy()
        wet = h > 0.05
        rr, cc = np.nonzero(wet)
        if len(rr):
            print(f"[{target:3d}s] wet={int(wet.sum()):6d} max={h.max():6.2f}m bbox_c={int(cc.min())}..{int(cc.max())} steps={steps}", flush=True)
    info = {
        "steps": steps,
        "elapsedSeconds": round(time.time() - started, 2),
        "outflowM3": round(outflow, 1),
        "initialVolumeM3": round(float(grid["h_init"].sum()) * DX_SIM * DX_SIM, 1),
        "finalVolumeM3": round(float(h.sum()) * DX_SIM * DX_SIM, 1),
    }
    info["relativeMassError"] = round((info["finalVolumeM3"] + info["outflowM3"] - info["initialVolumeM3"]) / max(info["initialVolumeM3"], 1e-9), 8)
    return out, info


def fine_delta(delta20: np.ndarray, sim_bbox: Tuple[int, int, int, int], full_shape: Tuple[int, int], nrows: int, ncols: int) -> np.ndarray:
    """Upsample the 20 m water change to the original 5 m cell centres."""
    full = np.zeros(full_shape, dtype=np.float64)
    r0, c0, r1, c1 = sim_bbox
    full[r0:r1, c0:c1] = delta20
    rows = np.arange(nrows, dtype=np.float64)
    cols = np.arange(ncols, dtype=np.float64)
    r_idx = (rows + 0.5) / SIM_FACTOR - 0.5
    c_idx = (cols + 0.5) / SIM_FACTOR - 0.5
    rr, cc = np.meshgrid(r_idx, c_idx, indexing="ij")
    return map_coordinates(full, [rr, cc], order=1, mode="constant", cval=0.0)


def reconstruct_5m(h20: np.ndarray, grid: Dict[str, Any], d10: np.ndarray, nrows: int, ncols: int) -> np.ndarray:
    """Add the coarse 20 m evolution to the original 5 m initial state.

    The negative (drainage) part is applied first; the positive part is scaled
    so that the total water volume on the 5 m grid matches the solver exactly.
    """
    delta20 = h20.astype(np.float64) - grid["h_init"]
    delta5 = fine_delta(delta20, grid["bbox"], grid["full_shape"], nrows, ncols)
    d10_5 = np.nan_to_num(d10, nan=0.0).astype(np.float64)
    base = np.maximum(d10_5 + np.minimum(delta5, 0.0), 0.0)
    positive = np.maximum(delta5, 0.0)
    target_sum = float(d10_5.sum()) + float(delta20.sum()) * float(SIM_FACTOR * SIM_FACTOR)
    alpha = (target_sum - float(base.sum())) / max(float(positive.sum()), 1e-9)
    alpha = float(np.clip(alpha, 0.0, 1.5))
    out = base + alpha * positive
    out[out < 0.002] = 0.0
    if target_sum > 0.0 and out.sum() > 0.0:
        out *= target_sum / float(out.sum())
    out = np.maximum(out, 0.0)
    return out.astype(np.float32)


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


def make_contact_sheet(path: Path, preview_arrays: Dict[int, np.ndarray], times: List[int], global_max: float, crop: Tuple[int, int, int, int]) -> None:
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
    fig.suptitle("堰塞坝开槽泄流情景（地形约束二维水动力简化模拟）", color="#eaf6ff", fontsize=17, **title_kw)
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    fig.savefig(path, dpi=130, facecolor=fig.get_facecolor())
    plt.close(fig)


def generate(source_dir: Path, output_dir: Path, dem_path: Path, force: bool, make_preview: bool,
             notch_row: int, notch_col: int, notch_depth: float) -> Dict[str, Any]:
    source_dir = source_dir.resolve()
    output_dir = output_dir.resolve()
    if not (source_dir / "frames_meta.json").is_file():
        raise FileNotFoundError(source_dir / "frames_meta.json")
    if not (source_dir / "Depth10.txt").is_file():
        raise FileNotFoundError(source_dir / "Depth10.txt")
    if not dem_path.is_file():
        raise FileNotFoundError(f"DEM 文件不存在: {dem_path}")
    source_meta = json.loads((source_dir / "frames_meta.json").read_text(encoding="utf-8"))
    files = list(source_meta.get("frameFiles") or [])
    times = [int(v) for v in (source_meta.get("frameTimes") or [])]
    if not files or len(files) != len(times):
        raise ValueError("源 frames_meta.json 的 frameFiles 与 frameTimes 不一致")
    pairs = sorted(zip(times, files))
    if not set(EARLY_TIMES).issubset({t for t, _ in pairs}):
        raise ValueError("源数据缺少 1/3/5/7/10 秒帧")
    prepare_output(output_dir, force)

    _, d10 = read_asc(source_dir / "Depth10.txt")
    dem_data, dem_meta = read_dem(dem_path)
    grid = build_simulation_grid(source_meta, d10, dem_data, dem_meta, notch_row, notch_col, notch_depth)
    target_times = [t for t, _ in pairs if t > 10]
    solver_frames, solver_info = make_frame_solver(grid, source_meta, target_times, "notch")
    print(f"求解完成: {solver_info}", flush=True)

    nrows, ncols = int(source_meta["nrows"]), int(source_meta["ncols"])
    cellsize = float(source_meta["cellsize"])
    header, _ = read_asc(source_dir / "Depth10.txt")
    frame_metrics: List[Dict[str, Any]] = []
    preview_times = [1, 5, 10, 15, 25, 40, 60, 90, 120, 150, 180, 200, 240, 255, 270, 300]
    preview_arrays: Dict[int, np.ndarray] = {}
    crop = (500, nrows, 700, ncols)
    small_crop = (crop[0] // 4, min((nrows + 3) // 4, crop[1] // 4 + 1), crop[2] // 4, min((ncols + 3) // 4, crop[3] // 4 + 1))
    global_max = 0.0
    t0 = time.time()
    for index, (t, name) in enumerate(pairs):
        out_path = output_dir / name
        if t in EARLY_TIMES:
            source_path = source_dir / name
            shutil.copy2(source_path, out_path)
            frame = read_asc(source_path)[1]
            kind = "copied"
        else:
            frame = reconstruct_5m(solver_frames[int(t)], grid, d10, nrows, ncols)
            write_asc(out_path, header, frame)
            kind = "simulated"
        metric = metrics(frame, cellsize)
        metric.update({"file": name, "time": int(t), "kind": kind})
        frame_metrics.append(metric)
        global_max = max(global_max, float(metric["maxDepth"]))
        if t in preview_times:
            small = downsample_max(np.nan_to_num(frame, nan=0.0), 4)
            preview_arrays[int(t)] = small[small_crop[0]:small_crop[1], small_crop[2]:small_crop[3]]
        if (index + 1) % 5 == 0 or index == len(pairs) - 1:
            print(f"[{index + 1:02d}/{len(pairs)}] {name} max={metric['maxDepth']:.2f}m vol={metric['volumeM3'] / 1e6:.3f}Mm3", flush=True)
    # Copy source terrain and input DEM reference
    for name in ("terrain.asc", "terrain_input.tif"):
        source_path = source_dir / name
        if source_path.is_file():
            shutil.copy2(source_path, output_dir / name)
    generated_at = datetime.now(CST).isoformat(timespec="seconds")
    phase_ranges = [
        {"key": "debris_flow", "label": "前期泥石流过程", "start": 1, "end": 10},
        {"key": "notch_transition", "label": "到达坝址并开槽泄流", "start": 11, "end": 25},
        {"key": "channel_flow", "label": "沿真实河道向下游传播", "start": 30, "end": 180},
        {"key": "downstream_attenuation", "label": "下游衰减与退水", "start": 190, "end": 300},
    ]
    scenario_generation = {
        "method": "terrain_constrained_local_inertial_2d",
        "solverName": "local_inertial_shallow_water_2d",
        "sourceScenario": "suanfa/kuijue",
        "terrainDem": str(dem_path),
        "terrainDemName": dem_path.name,
        "description": "以源场景第10秒水体为初值，在30m DEM上建立20m局部惯性浅水模型；在天然出水口短距离开槽，水流沿DEM低洼河谷向下游演进，再映射回5m输出网格。",
        "initialFrameTime": 10,
        "simulationCellMeters": DX_SIM,
        "outputCellMeters": cellsize,
        "simulationGridBBox": list(grid["bbox"]),
        "manningN": MANNING_N,
        "froudeLimit": FROUDE_LIMIT,
        "cflFactor": CFL_FACTOR,
        "notchCenterRowCol": [int(notch_row), int(notch_col)],
        "notchDepthMeters": float(notch_depth),
        "notchSigmaCells": {"alongFlow": 3.0, "crossFlow": 1.6},
        "solverInfo": {
            "steps": solver_info["steps"],
            "elapsedSeconds": solver_info["elapsedSeconds"],
            "initialVolumeM3": solver_info["initialVolumeM3"],
            "finalVolumeM3": solver_info["finalVolumeM3"],
            "outflowM3": solver_info["outflowM3"],
            "relativeMassError": solver_info["relativeMassError"],
        },
        "generatedAt": generated_at,
        "note": "基于DEM的简化二维水动力模拟，未经过实测流量、糙率与开槽尺寸率定，不作为工程设计成果。",
    }
    new_meta = dict(source_meta)
    new_meta.update({
        "model": "kuijue",
        "scenarioId": "notched_open_channel",
        "scenarioName": "堰塞坝开槽泄流情景（地形约束二维水动力模拟）",
        "scenarioType": "terrain_constrained_local_inertial_2d",
        "basedOn": "suanfa/kuijue",
        "physicalSimulation": True,
        "simplifiedPhysics": True,
        "calibrated": False,
        "staticDemo": True,
        "syntheticDemo": False,
        "field": source_meta.get("field", "water"),
        "globalMax": round(float(global_max), 4),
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
    for t in (25, 60, 120, 180, 300):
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
        "copiedFrames": [name for t, name in pairs if t in EARLY_TIMES],
        "generatedFrames": [name for t, name in pairs if t not in EARLY_TIMES],
        "scenarioGeneration": scenario_generation,
        "comparison": comparison,
        "frames": frame_metrics,
        "limitations": [
            "本数据使用简化局部惯性浅水方程在30m DEM上计算，未进行实测流量和糙率率定。",
            "水流路径由DEM地形与初始水体共同决定，未把红线硬编码成直线通道。",
            "前期1/3/5/7/10秒帧沿用原始kuijue数据，后续帧从第10秒水体连续演进。",
        ],
    }
    (output_dir / "generation_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    diagnostics = {
        "scenarioId": "notched_open_channel",
        "method": scenario_generation["method"],
        "notch": {"centerRowCol": [int(notch_row), int(notch_col)], "depthMeters": float(notch_depth), "simCellMeters": DX_SIM},
        "solverName": scenario_generation["solverName"],
        "solverInfo": scenario_generation["solverInfo"],
        "massBalance": solver_info,
        "frames": frame_metrics,
    }
    (output_dir / "notched_diagnostics.json").write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if make_preview:
        make_contact_sheet(output_dir / "preview_contact_sheet.jpg", preview_arrays, preview_times, global_max, small_crop)
    readme = f"""# 堰塞坝开槽泄流情景（地形约束二维水动力简化模拟）

本目录基于 `suanfa/kuijue` 现有静态帧独立生成，**不修改原始目录**。

## 生成方法

- 保留原始 `Depth1/3/5/7/10` 前期泥石流过程；
- 从第 10 秒的真实水体继续计算，不清空后重新画水体；
- 使用 `SeDongPu_DEM_30m.tif` 作为下游河谷地形，在天然出水口进行短距离平滑开槽；
- 使用 20 m 网格局部惯性浅水方程（质量守恒 + Manning 阻力 + Froude 限制），水流沿 DEM 低洼河谷自然转弯、展宽和衰减；
- 计算结果通过变化量映射回原始 5 m 网格，保持 74 帧时间轴和 ASC 格式。

## 帧阶段

| 时间范围 | 含义 |
|---|---|
| 1～10 | 前期泥石流过程（原始帧） |
| 11～25 | 到达坝址并开槽泄流 |
| 30～180 | 沿真实河谷向下游传播 |
| 190～300 | 下游衰减与退水 |

## 限制

这是简化二维水动力模拟，不是经过实测校准的工程设计模型。正式工程分析仍需结合实测地形、流量、糙率和开槽尺寸进行率定。

生成时间：{generated_at}
"""
    (output_dir / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    shutil.copy2(Path(__file__).resolve(), output_dir / "generate_kuijue_notched_flow.py")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="生成地形约束的 kuijue 开槽泄流数据进行历史回放")
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--dem", type=Path, default=DEFAULT_DEM_PATH)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--no-preview", action="store_true")
    parser.add_argument("--notch-row", type=int, default=2017)
    parser.add_argument("--notch-col", type=int, default=1638)
    parser.add_argument("--notch-depth", type=float, default=6.0)
    args = parser.parse_args()
    try:
        report = generate(
            args.source_dir, args.output_dir, args.dem, args.force,
            not args.no_preview, args.notch_row, args.notch_col, args.notch_depth,
        )
    except Exception as exc:
        print(f"生成失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"生成完成: {args.output_dir}")
    print(f"帧数={report['frameCount']} 全局最大水深={report['globalMax']}m")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())