package com.xyz.controller;

import java.util.Map;

/**
 * Adds the terrain and vertical volume bounds required by the 3D ASC renderer.
 */
final class AscVolumeMetadata {
    private AscVolumeMetadata() {
    }

    static void enrich(
            Map<String, Object> meta,
            AscGridMetadataReader.GridInfo terrain,
            AscGridMetadataReader.GridInfo flow,
            double globalMax
    ) {
        if (terrain == null) {
            throw new IllegalArgumentException("terrain grid is required");
        }
        if (flow != null && !sameGrid(terrain, flow)) {
            throw new IllegalArgumentException("terrain and flow grids do not match");
        }

        double terrainMin = terrain.hasValue ? terrain.minValue : 0.0;
        double terrainMax = terrain.hasValue ? terrain.maxValue : 0.0;
        double flowMax = Double.isFinite(globalMax) ? Math.max(0.0, globalMax) : 0.0;

        meta.put("terrainFile", "terrain.asc");
        meta.put("terrainMin", terrainMin);
        meta.put("terrainMax", terrainMax);
        meta.put("volumeMin", terrainMin);
        meta.put("volumeMax", terrainMax + flowMax);
    }

    private static boolean sameGrid(
            AscGridMetadataReader.GridInfo first,
            AscGridMetadataReader.GridInfo second
    ) {
        return first.ncols == second.ncols
                && first.nrows == second.nrows
                && Double.compare(first.cellSize, second.cellSize) == 0;
    }
}