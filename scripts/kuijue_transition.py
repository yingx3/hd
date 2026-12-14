#!/usr/bin/env python3
"""Build terrain-guided transition frames between debris-flow and lake stages."""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy.ndimage import binary_dilation, distance_transform_edt
from skimage.graph import route_through_array


WET_THRESHOLD = 0.05
SOURCE_TIME = 10
TARGET_TIME = 25


def smoothstep(value):
    value = np.clip(value, 0.0, 1.0)
    return value * value * (3.0 - 2.0 * value)


def transition_alpha(frame_time, source_time=SOURCE_TIME, target_time=TARGET_TIME):
    if target_time <= source_time:
        raise ValueError('target_time must be greater than source_time')
    return float(np.clip((float(frame_time) - source_time) / (target_time - source_time), 0.0, 1.0))


def build_transition_grid(
    source,
    target,
    corridor,
    along_distance,
    path_length,
    alpha,
    source_fade_power=2.8,
    area_retention_power=2.4,
    target_distance=None,
):
    """Blend a draining source field, an advancing surge and a growing lake field."""
    source = np.asarray(source, dtype=np.float32)
    target = np.asarray(target, dtype=np.float32)
    corridor = np.asarray(corridor, dtype=bool)
    along_distance = np.asarray(along_distance, dtype=np.float32)
    if source.shape != target.shape or source.shape != corridor.shape or source.shape != along_distance.shape:
        raise ValueError('all transition grids must have the same shape')
    if not 0.0 <= alpha <= 1.0:
        raise ValueError('alpha must be between 0 and 1')
    if alpha == 0.0:
        return source.copy()
    if alpha == 1.0:
        return target.copy()

    if target_distance is not None and alpha > 0.60:
        target_distance = np.asarray(target_distance, dtype=np.float32)
        if target_distance.shape != source.shape:
            raise ValueError('target_distance must match the transition grids')
        late_stage = smoothstep((alpha - 0.60) / 0.40)
        keep_radius = 30.0 + (1.0 - late_stage) * 1000.0
        source = np.where(target_distance <= keep_radius, source, 0.0).astype(np.float32)

    # Remove shallow source margins first. This gives a gradual wet-area
    # contraction instead of retaining a large low-depth footprint until the
    # final frame and then dropping it abruptly.
    source_wet = source[source > WET_THRESHOLD]
    target_wet_count = int(np.count_nonzero(target > WET_THRESHOLD))
    source_wet_count = int(source_wet.size)
    retained_count = target_wet_count + round(
        (source_wet_count - target_wet_count) * ((1.0 - alpha) ** area_retention_power)
    )
    retained_count = int(np.clip(retained_count, target_wet_count, source_wet_count))
    if retained_count < source_wet_count:
        cutoff_index = source_wet_count - retained_count
        cutoff = np.partition(source_wet, cutoff_index)[cutoff_index]
        source = np.where(source >= cutoff, source, 0.0).astype(np.float32)

    # Drain the previous stage faster as the retaining lake becomes established.
    source_fade = (1.0 - alpha) ** source_fade_power
    residual = source * source_fade

    retained_wet = source[source > WET_THRESHOLD]
    source_scale = float(np.percentile(retained_wet, 55)) if retained_wet.size else 1.0
    wave_amplitude = max(0.8, source_scale * 0.55)
    front_progress = smoothstep(min(1.0, alpha / 0.42))
    front_position = front_progress * float(path_length)
    front_width = max(15.0, float(path_length) * 0.035)
    trail_scale = max(40.0, float(path_length) * 0.20)

    front_gate = smoothstep((front_position - along_distance) / front_width + 0.5)
    trail_weight = 0.35 + 0.65 * np.exp(-np.maximum(front_position - along_distance, 0.0) / trail_scale)
    wave_fade = (1.0 - alpha) ** 2.4
    surge = corridor.astype(np.float32) * front_gate * trail_weight * wave_amplitude * wave_fade

    lake_gain = smoothstep((alpha - 0.50) / 0.50)
    lake = target * lake_gain

    result = np.maximum.reduce((residual, surge, lake)).astype(np.float32)
    result[result < 0.01] = 0.0
    return result


def _nearest_wet_pair(source_mask, target_mask):
    if not source_mask.any():
        raise ValueError('source frame contains no wet cells')
    if not target_mask.any():
        raise ValueError('target frame contains no wet cells')
    distance, nearest_indices = distance_transform_edt(~target_mask, return_indices=True)
    source_cells = np.argwhere(source_mask)
    source_distances = distance[source_mask]
    source_row, source_col = source_cells[int(np.argmin(source_distances))]
    target_row = int(nearest_indices[0, source_row, source_col])
    target_col = int(nearest_indices[1, source_row, source_col])
    return (int(source_row), int(source_col)), (target_row, target_col)


def build_flow_corridor(terrain, source, target, corridor_radius=18):
    """Return a terrain-aware corridor and its along-path distance in grid cells."""
    source_mask = source > WET_THRESHOLD
    target_mask = target > WET_THRESHOLD
    start, end = _nearest_wet_pair(source_mask, target_mask)

    margin = max(100, corridor_radius * 5)
    row0 = max(0, min(start[0], end[0]) - margin)
    row1 = min(terrain.shape[0], max(start[0], end[0]) + margin + 1)
    col0 = max(0, min(start[1], end[1]) - margin)
    col1 = min(terrain.shape[1], max(start[1], end[1]) + margin + 1)
    roi = np.asarray(terrain[row0:row1, col0:col1], dtype=np.float64)
    valid = np.isfinite(roi) & (roi > -9000)

    filled = roi.copy()
    fill_value = float(np.nanmedian(filled[valid])) if valid.any() else 0.0
    filled[~valid] = fill_value
    grad_row, grad_col = np.gradient(filled)
    slope = np.hypot(grad_row, grad_col)
    if valid.any():
        elevation = (filled - float(filled[valid].min())) / max(1.0, float(filled[valid].ptp()))
    else:
        elevation = np.zeros_like(filled)
    cost = 1.0 + 6.0 * np.clip(slope, 0.0, 0.75) + 0.35 * elevation
    # The uploaded DEM currently covers only the upper source area. Outside it,
    # keep the route permissive so the wet-front geometry can carry continuity.
    cost[~valid] += 0.3

    path, _ = route_through_array(
        cost,
        (start[0] - row0, start[1] - col0),
        (end[0] - row0, end[1] - col0),
        fully_connected=True,
        geometric=True,
    )
    path_mask = np.zeros_like(valid, dtype=bool)
    for row, col in path:
        path_mask[int(row), int(col)] = True
    corridor_crop = binary_dilation(path_mask, iterations=int(corridor_radius))

    path_index_crop = np.full(path_mask.shape, -1, dtype=np.int32)
    for index, (row, col) in enumerate(path):
        path_index_crop[int(row), int(col)] = index
    _, nearest_path = distance_transform_edt(~path_mask, return_indices=True)
    nearest_index = path_index_crop[nearest_path[0], nearest_path[1]]
    along_crop = nearest_index.astype(np.float32)

    corridor = np.zeros_like(source_mask, dtype=bool)
    along_distance = np.full(source.shape, np.inf, dtype=np.float32)
    corridor[row0:row1, col0:col1] = corridor_crop
    along_distance[row0:row1, col0:col1] = np.where(corridor_crop, along_crop, np.inf)
    return corridor, along_distance, float(max(1, len(path) - 1)), path


def merge_transition_metadata(meta, transition_files, generated_at=None):
    merged = dict(meta)
    transition_times = {int(re.search(r'Depth(\d+)\.txt$', name).group(1)) for name in transition_files}
    original_files = list(meta.get('frameFiles', []))
    original_times = list(meta.get('frameTimes', []))
    if len(original_files) != len(original_times):
        raise ValueError('frameFiles and frameTimes must have the same length')

    entries = []
    for name, frame_time in zip(original_files, original_times):
        file_time = int(re.search(r'Depth(\d+)\.txt$', name).group(1))
        if file_time not in transition_times:
            entries.append((int(frame_time), name))
    entries.extend((int(re.search(r'Depth(\d+)\.txt$', name).group(1)), name) for name in transition_files)
    entries.sort(key=lambda item: (item[0], item[1]))

    merged['frameTimes'] = [item[0] for item in entries]
    merged['frameFiles'] = [item[1] for item in entries]
    merged['frameCount'] = len(entries)
    merged['transitionReconstruction'] = {
        'method': 'terrain-guided-front-and-ponding',
        'sourceFrame': 'Depth10.txt',
        'targetFrame': 'Depth25.txt',
        'generatedFrames': list(transition_files),
        'generatedAt': generated_at or datetime.now().isoformat(timespec='seconds'),
        'note': 'Generated transition frames preserve terrain routing and connect the debris-flow front to the initial dammed lake.',
    }
    return merged


def read_ascii_grid(path):
    with Path(path).open('r', encoding='utf-8') as handle:
        header = {}
        for _ in range(6):
            key, value = handle.readline().split()
            header[key.lower()] = value
        rows = int(header['nrows'])
        cols = int(header['ncols'])
        values = np.fromstring(handle.read(), sep=' ', dtype=np.float32)
    if values.size != rows * cols:
        raise ValueError(f'{path}: expected {rows * cols} values, got {values.size}')
    return header, values.reshape(rows, cols)


def write_ascii_grid(path, header, grid):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8', newline='\n') as handle:
        handle.write(f"ncols         {header['ncols']}\n")
        handle.write(f"nrows         {header['nrows']}\n")
        handle.write(f"xllcorner     {header['xllcorner']}\n")
        handle.write(f"yllcorner     {header['yllcorner']}\n")
        handle.write(f"cellsize      {header['cellsize']}\n")
        handle.write(f"NODATA_value  {header.get('nodata_value', '-9999')}\n")
        np.savetxt(handle, grid, fmt='%.4g', delimiter=' ')
    os.replace(temporary, path)


def grid_metrics(grid, cellsize):
    wet = grid > WET_THRESHOLD
    values = grid[wet]
    rows, cols = np.nonzero(wet)
    return {
        'wetCells': int(values.size),
        'maxDepth': float(values.max()) if values.size else 0.0,
        'volumeM3': float(values.sum() * cellsize * cellsize) if values.size else 0.0,
        'bbox': [int(rows.min()), int(cols.min()), int(rows.max()), int(cols.max())] if values.size else None,
        'centroid': [float(rows.mean()), float(cols.mean())] if values.size else None,
    }


def build_transition(workdir, dry_run=False, force=False, corridor_radius=18):
    workdir = Path(workdir)
    meta_path = workdir / 'frames_meta.json'
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    _, terrain = read_ascii_grid(workdir / 'terrain.asc')
    source_header, source = read_ascii_grid(workdir / 'Depth10.txt')
    _, target = read_ascii_grid(workdir / 'Depth25.txt')
    target_distance = distance_transform_edt(~(target > WET_THRESHOLD)).astype(np.float32)
    corridor, along_distance, path_length, path = build_flow_corridor(
        terrain,
        source,
        target,
        corridor_radius=corridor_radius,
    )
    cellsize = float(meta['cellsize'])
    generated = []
    metrics = []
    for frame_time in range(SOURCE_TIME + 1, TARGET_TIME):
        file_name = f'Depth{frame_time}.txt'
        output_path = workdir / file_name
        if output_path.exists() and not force and not dry_run:
            raise FileExistsError(f'{output_path} already exists; pass --force to replace generated frames')
        alpha = transition_alpha(frame_time)
        grid = build_transition_grid(
            source,
            target,
            corridor,
            along_distance,
            path_length,
            alpha,
            target_distance=target_distance,
        )
        metric = {'frame': file_name, 'time': frame_time, 'alpha': alpha, **grid_metrics(grid, cellsize)}
        metrics.append(metric)
        print(json.dumps(metric, ensure_ascii=False), flush=True)
        if not dry_run:
            write_ascii_grid(output_path, source_header, grid)
        generated.append(file_name)

    if not dry_run:
        merged = merge_transition_metadata(meta, generated)
        temporary_meta = meta_path.with_suffix('.json.tmp')
        temporary_meta.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(temporary_meta, meta_path)
        diagnostics = {
            'pathCells': len(path),
            'pathLengthM': float(path_length * cellsize),
            'corridorRadiusCells': corridor_radius,
            'frames': metrics,
        }
        (workdir / 'transition_diagnostics.json').write_text(
            json.dumps(diagnostics, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
    return metrics


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workdir', default=str(Path(__file__).resolve().parents[1] / 'suanfa' / 'kuijue'))
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--corridor-radius', type=int, default=18)
    args = parser.parse_args()
    build_transition(args.workdir, dry_run=args.dry_run, force=args.force, corridor_radius=args.corridor_radius)


if __name__ == '__main__':
    main()
