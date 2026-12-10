import numpy as np


def _nearest_fill(values, valid):
    """Fill invalid cells using the nearest valid cell (Euclidean, pixel units)."""
    output = np.array(values, dtype=np.float64, copy=True)
    if np.all(valid):
        return output
    if not np.any(valid):
        raise ValueError('terrain grid has no valid elevation')
    from scipy.ndimage import distance_transform_edt
    indices = distance_transform_edt(~valid, return_distances=False, return_indices=True)
    return output[tuple(indices)]


def merge_primary_with_fallback(primary, fallback=None, feather_cells=4):
    """
    Merge a high-resolution local DEM with a wider Cesium fallback DEM.

    Rules:
    - Keep the primary DEM in its valid interior.
    - Correct the fallback by the robust median offset in the overlap.
    - Feather the transition over several cells to avoid a terrain cliff.
    - Use the fallback outside primary coverage and nearest-fill any residual gap.
    """
    primary = np.asarray(primary, dtype=np.float64)
    if primary.ndim != 2:
        raise ValueError('primary terrain must be a 2D array')
    primary_valid = np.isfinite(primary)
    feather = max(1.0, float(feather_cells or 1))

    if fallback is None:
        merged = _nearest_fill(primary, primary_valid)
        return merged, {
            'primaryUsedCells': int(np.count_nonzero(primary_valid)),
            'fallbackUsedCells': 0,
            'filledCells': int(merged.size - np.count_nonzero(primary_valid)),
            'verticalOffsetM': 0.0,
            'featherCells': 0,
        }

    fallback = np.asarray(fallback, dtype=np.float64)
    if fallback.shape != primary.shape:
        raise ValueError('primary and fallback terrain grids must have the same shape')
    fallback_valid = np.isfinite(fallback)
    if not np.any(fallback_valid):
        raise ValueError('fallback terrain grid has no valid elevation')

    overlap = primary_valid & fallback_valid
    offset = 0.0
    if np.any(overlap):
        offset = float(np.median(primary[overlap] - fallback[overlap]))
    fallback_adjusted = fallback + offset
    fallback_used = fallback_valid & ~primary_valid

    both_valid = primary_valid & fallback_valid
    weight = primary_valid.astype(np.float64)
    if np.any(both_valid) and np.any(primary_valid):
        from scipy.ndimage import distance_transform_edt
        distance = distance_transform_edt(primary_valid)
        weight = np.clip((distance - 1.0) / feather, 0.0, 1.0)
        weight = np.where(primary_valid, weight, 0.0)

    merged = np.full(primary.shape, np.nan, dtype=np.float64)
    merged[both_valid] = (
        primary[both_valid] * weight[both_valid]
        + fallback_adjusted[both_valid] * (1.0 - weight[both_valid])
    )
    primary_only = primary_valid & ~fallback_valid
    merged[primary_only] = primary[primary_only]
    fallback_only = fallback_valid & ~primary_valid
    merged[fallback_only] = fallback_adjusted[fallback_only]

    valid_union = np.isfinite(merged)
    filled = int(merged.size - np.count_nonzero(valid_union))
    merged = _nearest_fill(merged, valid_union)
    return merged, {
        'primaryUsedCells': int(np.count_nonzero(primary_valid)),
        'fallbackUsedCells': int(np.count_nonzero(fallback_used)),
        'fallbackOverlapCells': int(np.count_nonzero(overlap)),
        'filledCells': filled,
        'verticalOffsetM': offset,
        'featherCells': int(round(feather)),
    }

def resolve_terrain_bounds(primary_bounds, fallback_bounds=None):
    """Use fallback bounds as the authoritative expanded domain when present."""
    if fallback_bounds is not None:
        return tuple(fallback_bounds)
    return tuple(primary_bounds)
