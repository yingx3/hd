package com.xyz.controller;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.FileTime;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class AscTerrainStatsCacheTest {
    @TempDir
    Path tempDir;

    @Test
    void cachesStatsAndRecomputesAfterTerrainChanges() throws Exception {
        Path terrain = tempDir.resolve("terrain.asc");
        Files.writeString(terrain, ascii("10 20\n30 -9999\n"));

        AscGridMetadataReader.GridInfo first = AscTerrainStatsCache.read(terrain.toFile());
        assertEquals(10.0, first.minValue);
        assertEquals(30.0, first.maxValue);
        assertEquals(60.0, first.sumValue);
        assertEquals(3L, first.valueCells);
        assertTrue(tempDir.resolve(AscTerrainStatsCache.CACHE_FILE_NAME).toFile().isFile());

        Files.writeString(terrain, ascii("1 2\n3 4\n"));
        Files.setLastModifiedTime(terrain, FileTime.fromMillis(System.currentTimeMillis() + 2000L));

        AscGridMetadataReader.GridInfo refreshed = AscTerrainStatsCache.read(terrain.toFile());
        assertEquals(1.0, refreshed.minValue);
        assertEquals(4.0, refreshed.maxValue);
        assertEquals(10.0, refreshed.sumValue);
        assertEquals(4L, refreshed.valueCells);
    }

    private static String ascii(String body) {
        return "ncols 2\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 10\nNODATA_value -9999\n" + body;
    }
}