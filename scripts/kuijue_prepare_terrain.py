#!/usr/bin/env python3
"""Resample an uploaded DEM onto the static kuijue depth grid and write terrain.asc."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def resolve_proj_data():
    for base in sys.path:
        for rel in ("rasterio/proj_data", "pyproj/proj_dir/share/proj", "rasterio/proj", "rasterio/data"):
            d = os.path.join(base, rel)
            if os.path.isfile(os.path.join(d, "proj.db")):
                return d
    prefix = os.environ.get("CONDA_PREFIX", "")
    if prefix:
        for rel in ("Library/share/proj", "share/proj"):
            d = os.path.join(prefix, rel)
            if os.path.isfile(os.path.join(d, "proj.db")):
                return d
    return None


def resolve_gdal_data():
    for base in sys.path:
        for rel in ("rasterio/gdal_data", "rasterio/data"):
            d = os.path.join(base, rel)
            if os.path.isdir(d):
                return d
    prefix = os.environ.get("CONDA_PREFIX", "")
    if prefix:
        d = os.path.join(prefix, "Library/share/gdal")
        if os.path.isdir(d):
            return d
    return None


proj_data = resolve_proj_data()
if proj_data:
    os.environ["PROJ_DATA"] = proj_data
    os.environ["PROJ_LIB"] = proj_data
gdal_data = resolve_gdal_data()
if gdal_data:
    os.environ["GDAL_DATA"] = gdal_data

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.warp import reproject


def write_ascii(path: Path, meta: dict, grid: np.ndarray, nodata: float = -9999.0) -> None:
    nrows, ncols = grid.shape
    with path.open('w', encoding='utf-8', newline='\n') as f:
        f.write(f'ncols {ncols}\n')
        f.write(f'nrows {nrows}\n')
        f.write(f'xllcorner {meta["xllcorner"]}\n')
        f.write(f'yllcorner {meta["yllcorner"]}\n')
        f.write(f'cellsize {meta["cellsize"]}\n')
        f.write(f'NODATA_value {nodata}\n')
        np.savetxt(f, grid, fmt='%.6f')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--dem', required=True)
    parser.add_argument('--frames-meta', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()

    dem_path = Path(args.dem)
    meta_path = Path(args.frames_meta)
    output = Path(args.output)
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    ncols = int(meta['ncols'])
    nrows = int(meta['nrows'])
    cellsize = float(meta['cellsize'])
    xll = float(meta['xllcorner']) + float(meta.get('offsetEastM', 0.0))
    yll = float(meta['yllcorner']) + float(meta.get('offsetNorthM', 0.0))
    dst_transform = from_origin(xll, yll + nrows * cellsize, cellsize, cellsize)
    dst_crs = meta.get('crs', 'EPSG:32646')

    destination = np.full((nrows, ncols), np.nan, dtype='float32')
    with rasterio.open(dem_path) as src:
        source_nodata = src.nodata
        reproject(
            source=rasterio.band(src, 1),
            destination=destination,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=source_nodata,
            dst_transform=dst_transform,
            dst_crs=dst_crs,
            dst_nodata=np.nan,
            resampling=Resampling.bilinear,
        )

    finite = destination[np.isfinite(destination)]
    if finite.size == 0:
        raise RuntimeError('DEM 重采样后没有有效高程像元')
    terrain_min = float(finite.min())
    terrain_max = float(finite.max())
    grid = np.where(np.isfinite(destination), destination, -9999.0).astype('float32')
    output.parent.mkdir(parents=True, exist_ok=True)
    write_ascii(output, meta, grid)
    print('TERRAIN_JSON=' + json.dumps({
        'status': 'ok',
        'output': str(output),
        'terrainMin': terrain_min,
        'terrainMax': terrain_max,
        'ncols': ncols,
        'nrows': nrows,
        'cellsize': cellsize,
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()