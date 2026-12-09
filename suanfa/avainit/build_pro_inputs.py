# -*- coding: utf-8 -*-
"""把"源区厚度场 ASC"与"DEM"合成为冰岩崩动力学模型的三件套输入。

输出（与源区 ASC 完全同一网格/坐标系）：
  zl.asc  底床地形（DEM）
  zb.asc  灾前地形 = DEM + h
  hw.asc  初始水深（本流程恒为 0）

这样动力学内核里的 solid = max(zB - zL, 0) 恰好等于我们生成的源区厚度场。

用法：
    python build_pro_inputs.py --source-asc source.asc --dem dem.tif \
        --out-dir <proJob>/inputs --crs EPSG:32646
"""
import argparse
import json
import math
import os
import sys


def _resolve_proj_data():
    def has(d):
        return bool(d) and os.path.isfile(os.path.join(d, "proj.db"))
    for base in sys.path:
        for rel in ("rasterio/proj_data", "pyproj/proj_dir/share/proj", "rasterio/proj", "rasterio/data"):
            d = os.path.join(base, rel)
            if has(d):
                return d
    for key in ("CONDA_PREFIX", "VIRTUAL_ENV"):
        pfx = os.environ.get(key, "")
        if pfx:
            for rel in ("Library/share/proj", "share/proj"):
                d = os.path.join(pfx, rel)
                if has(d):
                    return d
    return None


_p = _resolve_proj_data()
if _p:
    os.environ["PROJ_DATA"] = _p
    os.environ["PROJ_LIB"] = _p

import numpy as np  # noqa: E402
import rasterio  # noqa: E402
from rasterio.crs import CRS  # noqa: E402
from rasterio.transform import Affine  # noqa: E402
from rasterio.warp import reproject, transform_bounds, Resampling  # noqa: E402
try:
    from .terrain_merge import merge_primary_with_fallback  # noqa: E402
except ImportError:
    from terrain_merge import merge_primary_with_fallback  # noqa: E402

HEADER_KEYS = {
    "ncols", "nrows", "xllcorner", "yllcorner",
    "xllcenter", "yllcenter", "cellsize", "nodata_value",
}


def read_asc(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        header = {}
        for _ in range(16):
            pos = f.tell()
            line = f.readline()
            if not line:
                break
            parts = line.strip().split()
            if not parts:
                continue
            key = parts[0].lower()
            if key not in HEADER_KEYS or len(parts) < 2:
                f.seek(pos)
                break
            header[key] = parts[1]
    data = np.loadtxt(path, skiprows=6, dtype=np.float64)
    ncols = int(float(header["ncols"]))
    nrows = int(float(header["nrows"]))
    cellsize = float(header["cellsize"])
    xll = float(header["xllcorner"]) if "xllcorner" in header else float(header["xllcenter"]) - cellsize / 2.0
    yll = float(header["yllcorner"]) if "yllcorner" in header else float(header["yllcenter"]) - cellsize / 2.0
    if data.ndim != 2 or data.shape != (nrows, ncols):
        raise ValueError("源区 ASC 尺寸与头部不一致: %s" % (data.shape,))
    return ncols, nrows, xll, yll, cellsize, data


def write_asc(path, values, ncols, nrows, xll, yll, cellsize, nodata=-9999, fmt="%.3f"):
    with open(path, "w", encoding="utf-8", newline="\n") as fp:
        fp.write("%-13s%d\n" % ("ncols", ncols))
        fp.write("%-13s%d\n" % ("nrows", nrows))
        fp.write("%-13s%.3f\n" % ("xllcorner", xll))
        fp.write("%-13s%.3f\n" % ("yllcorner", yll))
        fp.write("%-13s%.3f\n" % ("cellsize", cellsize))
        fp.write("%-13s%s\n" % ("NODATA_value", str(nodata)))
        for row in range(nrows):
            fp.write(" ".join(fmt % v for v in values[row]) + "\n")


def compute_directional_padding(span_max_m, flow_azimuth=None, downstream_extension_m=None):
    """按坡向计算四侧缓冲；下游更大，四周保留最小安全缓冲。"""
    span = max(float(span_max_m), 1.0)
    upstream = max(1000.0, 0.5 * span)
    lateral = max(3000.0, 1.0 * span)
    downstream = max(8000.0, 3.5 * span)
    if downstream_extension_m is not None:
        requested = float(downstream_extension_m)
        if requested > 0:
            downstream = requested

    if flow_azimuth is None or not math.isfinite(float(flow_azimuth)):
        fallback = max(5000.0, 1.6 * span)
        return {
            "east": fallback,
            "west": fallback,
            "north": fallback,
            "south": fallback,
            "downstream_m": downstream,
        }

    rad = math.radians(float(flow_azimuth) % 360.0)
    dx = math.sin(rad)
    dy = math.cos(rad)
    floor = 5000.0
    return {
        "east": max(floor, downstream * max(dx, 0.0) + upstream * max(-dx, 0.0) + lateral * abs(dy)),
        "west": max(floor, downstream * max(-dx, 0.0) + upstream * max(dx, 0.0) + lateral * abs(dy)),
        "north": max(floor, downstream * max(dy, 0.0) + upstream * max(-dy, 0.0) + lateral * abs(dx)),
        "south": max(floor, downstream * max(-dy, 0.0) + upstream * max(dy, 0.0) + lateral * abs(dx)),
        "downstream_m": downstream,
    }


def choose_domain_strategy(dem_cells, max_domain_cells):
    """DEM 网格可承受时直接用完整范围，否则用方向性缓冲。"""
    return "dem" if int(dem_cells) <= int(max_domain_cells) else "directional"


def place_source_on_grid(source, out_nrows, out_ncols, left_pad, bottom_pad):
    """按 ASC 北在上行序，把源区放到输出网格的正确位置。"""
    source = np.asarray(source, dtype=np.float64)
    top_pad = int(out_nrows) - int(bottom_pad) - source.shape[0]
    if top_pad < 0 or left_pad < 0 or left_pad + source.shape[1] > out_ncols:
        raise ValueError("源区无法放入目标计算域")
    placed = np.zeros((int(out_nrows), int(out_ncols)), dtype=np.float64)
    placed[top_pad:top_pad + source.shape[0], left_pad:left_pad + source.shape[1]] = source
    return placed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-asc", required=True, help="手绘源区厚度场（决定目标网格）")
    parser.add_argument("--dem", required=True, help="本地高精度地形栅格（tif/tiff/asc/txt）")
    parser.add_argument("--fallback-dem", default="", help="Cesium 外围补全地形（可选）")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--crs", default="EPSG:32646", help="目标坐标系（与源区 ASC 一致）")
    parser.add_argument("--flow-azimuth", type=float, default=None, help="下坡方向，正北顺时针角度（度）")
    parser.add_argument("--downstream-extension-m", type=float, default=None, help="手动指定下游扩展距离（m）")
    parser.add_argument("--max-domain-cells", type=int, default=150000, help="计算域最大像元数")
    args = parser.parse_args()

    ncols, nrows, xll, yll, cellsize, h = read_asc(args.source_asc)
    h = np.where(np.isfinite(h), np.maximum(h, 0.0), 0.0)

    if cellsize < 29.999:
        from scipy.ndimage import zoom
        factor = cellsize / 30.0
        h = np.maximum(zoom(h, factor, order=1), 0.0)
        cellsize = 30.0
        nrows, ncols = h.shape

    rows_src, cols_src = np.nonzero(h > 0)
    if rows_src.size == 0:
        raise ValueError("源区 ASC 没有有效厚度像元")
    span_x = float(cols_src.max() - cols_src.min() + 1) * cellsize
    span_y = float(rows_src.max() - rows_src.min() + 1) * cellsize
    span_max = max(span_x, span_y, cellsize)

    r0 = max(0, int(rows_src.min()) - 1)
    r1 = min(nrows, int(rows_src.max()) + 2)
    c0 = max(0, int(cols_src.min()) - 1)
    c1 = min(ncols, int(cols_src.max()) + 2)
    if (r0, r1, c0, c1) != (0, nrows, 0, ncols):
        h = h[r0:r1, c0:c1]
        xll = xll + c0 * cellsize
        yll = yll + (nrows - r1) * cellsize
        nrows, ncols = h.shape

    dst_crs = CRS.from_user_input(args.crs)
    source_x0 = xll
    source_y0 = yll
    source_x1 = xll + ncols * cellsize
    source_y1 = yll + nrows * cellsize

    def dem_bounds(path):
        with rasterio.open(path) as src_info:
            src_crs = src_info.crs or dst_crs
            return transform_bounds(src_crs, dst_crs, *src_info.bounds, densify_pts=21)

    primary_left, primary_bottom, primary_right, primary_top = dem_bounds(args.dem)
    fallback_bounds = dem_bounds(args.fallback_dem) if args.fallback_dem else None
    available_left = min(primary_left, fallback_bounds[0]) if fallback_bounds else primary_left
    available_bottom = min(primary_bottom, fallback_bounds[1]) if fallback_bounds else primary_bottom
    available_right = max(primary_right, fallback_bounds[2]) if fallback_bounds else primary_right
    available_top = max(primary_top, fallback_bounds[3]) if fallback_bounds else primary_top

    dem_est_cols = max(1, int(math.ceil((available_right - available_left) / cellsize)))
    dem_est_rows = max(1, int(math.ceil((available_top - available_bottom) / cellsize)))
    domain_strategy = choose_domain_strategy(
        dem_est_cols * dem_est_rows, args.max_domain_cells)

    def aligned_ceil(value, base, step):
        return base + math.ceil((value - base) / step - 1e-9) * step

    def aligned_floor(value, base, step):
        return base + math.floor((value - base) / step + 1e-9) * step

    pad_m = None
    requested_downstream_m = None
    if domain_strategy == "dem":
        requested_x0 = available_left
        requested_y0 = available_bottom
        requested_x1 = available_right
        requested_y1 = available_top
    else:
        pad_m = compute_directional_padding(
            span_max,
            flow_azimuth=args.flow_azimuth,
            downstream_extension_m=args.downstream_extension_m,
        )
        requested_downstream_m = float(pad_m["downstream_m"])
        pad_e = max(0, int(math.ceil(pad_m["east"] / cellsize)))
        pad_w = max(0, int(math.ceil(pad_m["west"] / cellsize)))
        pad_n = max(0, int(math.ceil(pad_m["north"] / cellsize)))
        pad_s = max(0, int(math.ceil(pad_m["south"] / cellsize)))
        requested_x0 = source_x0 - pad_w * cellsize
        requested_y0 = source_y0 - pad_s * cellsize
        requested_x1 = source_x1 + pad_e * cellsize
        requested_y1 = source_y1 + pad_n * cellsize

    out_x0 = max(requested_x0, aligned_ceil(available_left, xll, cellsize))
    out_y0 = max(requested_y0, aligned_ceil(available_bottom, yll, cellsize))
    out_x1 = min(requested_x1, aligned_floor(available_right, xll, cellsize))
    out_y1 = min(requested_y1, aligned_floor(available_top, yll, cellsize))

    if out_x1 <= out_x0 or out_y1 <= out_y0:
        raise ValueError("DEM 有效范围与源区计算域没有重叠")
    if source_x0 < out_x0 - 0.1 or source_x1 > out_x1 + 0.1 \
            or source_y0 < out_y0 - 0.1 or source_y1 > out_y1 + 0.1:
        raise ValueError("DEM 有效范围不足以覆盖源区本体")

    out_ncols = int(round((out_x1 - out_x0) / cellsize))
    out_nrows = int(round((out_y1 - out_y0) / cellsize))
    out_cells = int(out_ncols * out_nrows)
    if out_cells > int(args.max_domain_cells):
        raise ValueError(
            "计算域过大：%d 个像元，超过上限 %d；请增大网格或减小下游扩展距离"
            % (out_cells, int(args.max_domain_cells)))

    left_pad = int(round((source_x0 - out_x0) / cellsize))
    bottom_pad = int(round((source_y0 - out_y0) / cellsize))
    top_cells = int(out_nrows) - bottom_pad - nrows
    h_pad = place_source_on_grid(
        h, out_nrows, out_ncols, left_pad=left_pad, bottom_pad=bottom_pad)

    dst_transform = Affine(
        cellsize, 0.0, out_x0, 0.0, -cellsize, out_y0 + out_nrows * cellsize)

    def reproject_dem(path):
        with rasterio.open(path) as src:
            band = src.read(1).astype(np.float64)
            if src.nodata is not None:
                band = np.where(band == src.nodata, np.nan, band)
            band = np.where(np.isfinite(band), band, np.nan)
            output = np.full((out_nrows, out_ncols), np.nan, dtype=np.float64)
            reproject(
                source=band,
                destination=output,
                src_transform=src.transform,
                src_crs=src.crs or dst_crs,
                dst_transform=dst_transform,
                dst_crs=dst_crs,
                src_nodata=np.nan,
                dst_nodata=np.nan,
                resampling=Resampling.bilinear,
            )
            return output

    primary_dem = reproject_dem(args.dem)
    fallback_dem = reproject_dem(args.fallback_dem) if args.fallback_dem else None
    merge_stats = {
        "primaryUsedCells": int(np.count_nonzero(np.isfinite(primary_dem))),
        "fallbackUsedCells": 0,
        "filledCells": 0,
        "verticalOffsetM": 0.0,
        "featherCells": 0,
    }

    source_missing_primary = int(np.count_nonzero((h_pad > 0) & ~np.isfinite(primary_dem)))
    if source_missing_primary > 0:
        raise ValueError(
            "本地高精度 DEM 未覆盖源区本体：源区有 %d 个格点没有有效高程；请上传覆盖源区的 DEM"
            % source_missing_primary)

    if fallback_dem is not None:
        dem, merge_stats = merge_primary_with_fallback(
            primary_dem, fallback_dem, feather_cells=4)
        filled_cells = int(merge_stats.get("filledCells", 0))
    else:
        dem = primary_dem
        valid = dem[np.isfinite(dem)]
        if valid.size == 0:
            raise ValueError("DEM 与源区范围没有重叠，或 DEM 无有效高程")
        filled_cells = int(np.count_nonzero(~np.isfinite(dem)))
        if filled_cells > 0:
            from scipy.ndimage import distance_transform_edt
            nearest = distance_transform_edt(~np.isfinite(dem),
                                             return_distances=False, return_indices=True)
            dem = dem[tuple(nearest)]
        merge_stats["filledCells"] = filled_cells

    valid = dem[np.isfinite(dem)]
    if valid.size == 0:
        raise ValueError("DEM 合并后没有有效高程")
    max_filled = max(16, int(out_cells * 0.02))
    if filled_cells > max_filled:
        raise ValueError(
            "DEM 有效覆盖不足：计算域内 %d/%d 个像元为 NoData；请检查本地 DEM 与 Cesium 补全范围"
            % (filled_cells, out_cells))

    domain_clipped_by_dem = (
        abs(out_x0 - requested_x0) > 0.1 or abs(out_y0 - requested_y0) > 0.1
        or abs(out_x1 - requested_x1) > 0.1 or abs(out_y1 - requested_y1) > 0.1
    )

    applied_downstream_m = None
    if requested_downstream_m is not None and args.flow_azimuth is not None \
            and math.isfinite(float(args.flow_azimuth)):
        rad = math.radians(float(args.flow_azimuth) % 360.0)
        dx = math.sin(rad)
        dy = math.cos(rad)
        east_avail = max(0.0, out_x1 - source_x1)
        west_avail = max(0.0, source_x0 - out_x0)
        north_avail = max(0.0, out_y1 - source_y1)
        south_avail = max(0.0, source_y0 - out_y0)
        applied_downstream_m = min(
            requested_downstream_m,
            abs(dx) * (east_avail if dx >= 0 else west_avail)
            + abs(dy) * (north_avail if dy >= 0 else south_avail),
        )

    out_xll = out_x0
    out_yll = out_y0
    zl = dem
    zb = dem + h_pad
    hw = np.zeros_like(dem)

    os.makedirs(args.out_dir, exist_ok=True)
    write_asc(os.path.join(args.out_dir, "zl.asc"), zl, out_ncols, out_nrows, out_xll, out_yll, cellsize)
    write_asc(os.path.join(args.out_dir, "zb.asc"), zb, out_ncols, out_nrows, out_xll, out_yll, cellsize)
    write_asc(os.path.join(args.out_dir, "hw.asc"), hw, out_ncols, out_nrows, out_xll, out_yll, cellsize)

    pad_cells = {
        "east": int(round((out_x1 - source_x1) / cellsize)),
        "west": int(round((source_x0 - out_x0) / cellsize)),
        "north": int(round((out_y1 - source_y1) / cellsize)),
        "south": int(round((source_y0 - out_y0) / cellsize)),
    }
    out = {
        "ncols": out_ncols,
        "nrows": out_nrows,
        "cellsize": cellsize,
        "xllcorner": out_xll,
        "yllcorner": out_yll,
        "padCells": pad_cells,
        "domainStrategy": domain_strategy,
        "requestedDownstreamM": requested_downstream_m,
        "appliedDownstreamM": applied_downstream_m,
        "domainClippedByDem": bool(domain_clipped_by_dem),
        "fallbackProvided": bool(args.fallback_dem),
        "terrainMerge": merge_stats,
        "crs": str(dst_crs),
        "demMin": float(np.min(dem)),
        "demMax": float(np.max(dem)),
        "sourceMax": float(np.max(h)),
        "sourceVolume": float(np.sum(h) * cellsize * cellsize),
        "domainCells": int(out_ncols * out_nrows),
        "filledCells": filled_cells,
        "outputs": ["zb.asc", "zl.asc", "hw.asc"],
    }
    print("RESULT_JSON=" + json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
