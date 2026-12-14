#!/usr/bin/env python3
"""Generate physically smoother intermediate frames for the Sedongpu chain.

The source dataset has three stages:
  mudflow:       1, 3, 5, 7, 10
  barrier lake:  25, 90, 150, 200, 255
  breach flood:  256, 260, 270, 280, 290

The 10 -> 25 transition is not a pure temporal interpolation: the active flow
centroid jumps downstream by ~5 km while the visible volume drops sharply.
For that interval the flow field is advected toward the lake centroid and faded,
while the initial lake surface grows. Longer lake-formation gaps use linear
interpolation between bracketing frames.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
from scipy.ndimage import shift as nd_shift

CELL_AREA = 25.0
TRANSITION_TIMES = (12, 15, 18, 21, 24)
FORMATION_TIMES = (45, 65, 120, 175, 225)
FLOW_STAGE = '泥石流运动'
LAKE_STAGE = '堰塞湖形成'
FLOOD_STAGE = '溃决洪水传播'


def read_ascii(path: Path) -> tuple[dict, np.ndarray]:
    header = {}
    with path.open('r', encoding='utf-8', errors='ignore') as f:
        while True:
            pos = f.tell()
            line = f.readline()
            parts = line.split()
            if len(parts) >= 2 and parts[0].lower() not in {
                'ncols', 'nrows', 'xllcorner', 'yllcorner', 'cellsize', 'nodata_value'
            }:
                f.seek(pos)
                break
            header[parts[0]] = parts[1]
        values = np.fromstring(f.read(), sep=' ')
    arr = values.reshape(int(header['nrows']), int(header['ncols']))
    return header, arr


def write_ascii(path: Path, header: dict, arr: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='\n') as f:
        for key in ('ncols', 'nrows', 'xllcorner', 'yllcorner', 'cellsize', 'NODATA_value'):
            source_key = key if key in header else key.lower()
            f.write(f'{key} {header[source_key]}\n')
        np.savetxt(f, arr, fmt='%.6g')


def weighted_centroid(arr: np.ndarray) -> tuple[float, float]:
    wet = arr > 0.01
    idx = np.argwhere(wet)
    if not len(idx):
        return (0.0, 0.0)
    weights = arr[wet]
    return tuple(float(v) for v in (idx * weights[:, None]).sum(axis=0) / weights.sum())


def volume(arr: np.ndarray) -> float:
    return float(arr[arr > 0.01].sum() * CELL_AREA)


def scale_volume(arr: np.ndarray, target: float) -> np.ndarray:
    current = volume(arr)
    if current <= 0 or target <= 0:
        return np.zeros_like(arr)
    return arr * (target / current)


def transition_frame(t10: np.ndarray, t25: np.ndarray, alpha: float) -> tuple[np.ndarray, float, float]:
    cy10, cx10 = weighted_centroid(t10)
    cy25, cx25 = weighted_centroid(t25)
    dy = cy25 - cy10
    dx = cx25 - cx10
    moved = nd_shift(t10, shift=(alpha * dy, alpha * dx), order=1, mode='constant', cval=0.0)
    moved = np.clip(moved, 0.0, None)
    moving_target = volume(t10) * max(0.0, 1.0 - alpha) ** 1.35
    moved = scale_volume(moved, moving_target)
    lake = t25 * (alpha ** 2)
    return np.maximum(moved, lake), dy, dx


def linear_frame(a: np.ndarray, b: np.ndarray, alpha: float) -> np.ndarray:
    return np.clip((1.0 - alpha) * a + alpha * b, 0.0, None)


def find_brackets(frames: dict[int, np.ndarray], time: int) -> tuple[np.ndarray, np.ndarray, float]:
    lower = max(t for t in frames if t < time)
    upper = min(t for t in frames if t > time)
    alpha = (time - lower) / (upper - lower)
    return frames[lower], frames[upper], alpha


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--source-root', required=True)
    parser.add_argument('--output-root', required=True)
    args = parser.parse_args()

    root = Path(args.source_root)
    out = Path(args.output_root)
    depth_frames: dict[int, np.ndarray] = {}
    vel_frames: dict[int, np.ndarray] = {}
    headers: dict[str, dict] = {}

    for stage in (FLOW_STAGE, LAKE_STAGE, FLOOD_STAGE):
        for p in sorted((root / stage).glob('Depth*.txt'), key=lambda x: int(re.search(r'\d+', x.stem).group())):
            t = int(re.search(r'\d+', p.stem).group())
            h, d = read_ascii(p)
            _, v = read_ascii(p.with_name(f'Velocity{t}.txt'))
            depth_frames[t] = d
            vel_frames[t] = v
            headers['depth'] = h
            headers['velocity'] = h

    manifest = {'method': 'sedongpu_chain_gap_fill_v1', 'frames': []}

    for t in TRANSITION_TIMES:
        alpha = (t - 10) / 15.0
        d, dy, dx = transition_frame(depth_frames[10], depth_frames[25], alpha)
        v_moved = nd_shift(vel_frames[10], shift=(alpha * dy, alpha * dx), order=1, mode='constant', cval=0.0)
        v = np.maximum(np.clip(v_moved, 0.0, None) * max(0.0, 1.0 - alpha), vel_frames[25] * alpha ** 2)
        write_ascii(out / FLOW_STAGE / f'Depth{t}.txt', headers['depth'], d)
        write_ascii(out / FLOW_STAGE / f'Velocity{t}.txt', headers['velocity'], v)
        manifest['frames'].append({
            'time': t, 'stage': FLOW_STAGE, 'method': 'advect_decay_plus_lake_growth',
            'alpha': alpha, 'volume_m3': volume(d), 'max_depth_m': float(d.max()),
            'max_velocity_mps': float(v.max()),
        })

    for t in FORMATION_TIMES:
        d0, d1, alpha = find_brackets(depth_frames, t)
        v0, v1, _ = find_brackets(vel_frames, t)
        d = linear_frame(d0, d1, alpha)
        v = linear_frame(v0, v1, alpha)
        write_ascii(out / LAKE_STAGE / f'Depth{t}.txt', headers['depth'], d)
        write_ascii(out / LAKE_STAGE / f'Velocity{t}.txt', headers['velocity'], v)
        manifest['frames'].append({
            'time': t, 'stage': LAKE_STAGE, 'method': 'linear_bracket_interpolation',
            'alpha': alpha, 'volume_m3': volume(d), 'max_depth_m': float(d.max()),
            'max_velocity_mps': float(v.max()),
        })

    out.mkdir(parents=True, exist_ok=True)
    (out / 'gap_fill_meta.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()