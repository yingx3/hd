package com.xyz.controller;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class AscGridBoundaryDetectorTest {
    @TempDir
    Path tempDir;

    @Test
    void detectsWetCellsOnSouthAndWestBoundaries() throws Exception {
        Path asc = tempDir.resolve("frame.asc");
        Files.writeString(asc, ascText(new double[][]{
                {0, 0, 0},
                {0, 1, 0},
                {1, 2, 0},
        }));

        AscGridBoundaryDetector.BoundaryContact contact =
                AscGridBoundaryDetector.detect(asc.toFile(), 0.01);

        assertTrue(contact.hit());
        assertTrue(contact.south());
        assertTrue(contact.west());
        assertFalse(contact.north());
        assertFalse(contact.east());
    }

    @Test
    void ignoresInteriorWetCells() throws Exception {
        Path asc = tempDir.resolve("frame.asc");
        Files.writeString(asc, ascText(new double[][]{
                {0, 0, 0},
                {0, 1, 0},
                {0, 0, 0},
        }));

        AscGridBoundaryDetector.BoundaryContact contact =
                AscGridBoundaryDetector.detect(asc.toFile(), 0.01);

        assertFalse(contact.hit());
    }

    private static String ascText(double[][] values) {
        StringBuilder text = new StringBuilder();
        text.append("ncols ").append(values[0].length).append('\n');
        text.append("nrows ").append(values.length).append('\n');
        text.append("xllcorner 0\n");
        text.append("yllcorner 0\n");
        text.append("cellsize 30\n");
        text.append("NODATA_value -9999\n");
        for (double[] row : values) {
            for (int i = 0; i < row.length; i++) {
                if (i > 0) text.append(' ');
                text.append(row[i]);
            }
            text.append('\n');
        }
        return text.toString();
    }
}
