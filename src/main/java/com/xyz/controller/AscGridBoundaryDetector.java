package com.xyz.controller;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileReader;
import java.io.IOException;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

final class AscGridBoundaryDetector {
    private AscGridBoundaryDetector() {
    }

    static final class BoundaryContact {
        private final boolean north;
        private final boolean south;
        private final boolean east;
        private final boolean west;

        BoundaryContact(boolean north, boolean south, boolean east, boolean west) {
            this.north = north;
            this.south = south;
            this.east = east;
            this.west = west;
        }

        boolean hit() {
            return north || south || east || west;
        }

        boolean north() {
            return north;
        }

        boolean south() {
            return south;
        }

        boolean east() {
            return east;
        }

        boolean west() {
            return west;
        }
    }

    static BoundaryContact detect(File ascFile, double wetThreshold) throws IOException {
        if (ascFile == null || !ascFile.isFile()) {
            return new BoundaryContact(false, false, false, false);
        }
        Map<String, Double> header = new HashMap<>();
        try (BufferedReader reader = new BufferedReader(new FileReader(ascFile))) {
            for (int i = 0; i < 6; i++) {
                String line = reader.readLine();
                if (line == null) {
                    break;
                }
                String[] parts = line.trim().split("\\s+");
                if (parts.length >= 2) {
                    header.put(parts[0].toLowerCase(Locale.ROOT), Double.parseDouble(parts[1]));
                }
            }
            int nrows = header.getOrDefault("nrows", 0.0).intValue();
            int ncols = header.getOrDefault("ncols", 0.0).intValue();
            double nodata = header.getOrDefault("nodata_value", -9999.0);
            boolean north = false;
            boolean south = false;
            boolean east = false;
            boolean west = false;

            for (int row = 0; row < nrows; row++) {
                String line = reader.readLine();
                if (line == null) {
                    break;
                }
                String[] parts = line.trim().isEmpty() ? new String[0] : line.trim().split("\\s+");
                for (int col = 0; col < Math.min(ncols, parts.length); col++) {
                    double value = Double.parseDouble(parts[col]);
                    if (value == nodata || !(value > wetThreshold)) {
                        continue;
                    }
                    if (row == 0) north = true;
                    if (row == nrows - 1) south = true;
                    if (col == 0) west = true;
                    if (col == ncols - 1) east = true;
                }
            }
            return new BoundaryContact(north, south, east, west);
        }
    }
}
