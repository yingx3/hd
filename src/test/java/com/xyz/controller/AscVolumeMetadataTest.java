package com.xyz.controller;

import org.junit.jupiter.api.Test;

import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class AscVolumeMetadataTest {
    @Test
    void addsTerrainAndVolumeBoundsForMatchingGrids() throws Exception {
        AscGridMetadataReader.GridInfo terrain = grid(3, 2, 10, 1000, 1200);
        AscGridMetadataReader.GridInfo flow = grid(3, 2, 10, 0, 35);
        Map<String, Object> meta = new LinkedHashMap<>();

        AscVolumeMetadata.enrich(meta, terrain, flow, 35);

        assertEquals("terrain.asc", meta.get("terrainFile"));
        assertEquals(1000.0, meta.get("terrainMin"));
        assertEquals(1200.0, meta.get("terrainMax"));
        assertEquals(1000.0, meta.get("volumeMin"));
        assertEquals(1235.0, meta.get("volumeMax"));
    }

    @Test
    void rejectsMismatchedTerrainAndFlowGrids() {
        AscGridMetadataReader.GridInfo terrain = grid(3, 2, 10, 1000, 1200);
        AscGridMetadataReader.GridInfo flow = grid(4, 2, 10, 0, 35);

        assertThrows(
                IllegalArgumentException.class,
                () -> AscVolumeMetadata.enrich(new LinkedHashMap<>(), terrain, flow, 35)
        );
    }

    private static AscGridMetadataReader.GridInfo grid(
            int ncols,
            int nrows,
            double cellsize,
            double min,
            double max
    ) {
        AscGridMetadataReader.GridInfo info = new AscGridMetadataReader.GridInfo();
        info.ncols = ncols;
        info.nrows = nrows;
        info.cellSize = cellsize;
        info.minValue = min;
        info.maxValue = max;
        info.hasValue = true;
        return info;
    }
}