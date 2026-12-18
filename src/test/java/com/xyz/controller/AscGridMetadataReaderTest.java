package com.xyz.controller;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class AscGridMetadataReaderTest {
    @TempDir
    Path tempDir;

    @Test
    void readHeaderSkipsValuesWhileFullReadKeepsStatistics() throws Exception {
        Path file = tempDir.resolve("grid.asc");
        Files.writeString(file, ""
                + "ncols 2\n"
                + "nrows 2\n"
                + "xllcorner 100\n"
                + "yllcorner 200\n"
                + "cellsize 5\n"
                + "NODATA_value -9999\n"
                + "1 2\n"
                + "3 -9999\n");

        AscGridMetadataReader.GridInfo header = AscGridMetadataReader.readHeader(file.toFile());
        assertEquals(2, header.ncols);
        assertEquals(2, header.nrows);
        assertEquals(100.0, header.xllCorner);
        assertEquals(200.0, header.yllCorner);
        assertEquals(5.0, header.cellSize);
        assertFalse(header.hasValue);

        AscGridMetadataReader.GridInfo full = AscGridMetadataReader.read(file.toFile());
        assertEquals(2, full.ncols);
        assertTrue(full.hasValue);
        assertEquals(1.0, full.minValue);
        assertEquals(3.0, full.maxValue);
        assertEquals(6.0, full.sumValue);
        assertEquals(3L, full.valueCells);
    }
}