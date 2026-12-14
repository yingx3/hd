package com.xyz.controller;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;

class AvaflowAlphaTerrainMetadataTest {
    @TempDir
    Path tempDir;

    @Test
    void enrichesCachedAlphaHistoryMetaWithTerrainBounds() throws Exception {
        Path terrain = tempDir.resolve("terrain.asc");
        Path flow = tempDir.resolve("h_000000.asc");
        Files.writeString(terrain, ascii("100 110 120\n130 140 150\n"));
        Files.writeString(flow, ascii("0 1 2\n3 4 5\n"));
        Map<String, Object> meta = new LinkedHashMap<>();
        meta.put("globalMax", 35.0);

        AvaflowAlphaController.enrichAlphaTerrainMetadata(meta, terrain.toFile(), flow.toFile());

        assertEquals("terrain.asc", meta.get("terrainFile"));
        assertEquals(100.0, meta.get("terrainMin"));
        assertEquals(150.0, meta.get("terrainMax"));
        assertEquals(100.0, meta.get("volumeMin"));
        assertEquals(185.0, meta.get("volumeMax"));
    }

    private static String ascii(String body) {
        return "ncols 3\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 10\nNODATA_value -9999\n" + body;
    }
}
