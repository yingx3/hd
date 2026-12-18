package com.xyz.controller;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.Properties;

/** Persists exact ASC terrain statistics so history reads do not rescan large grids. */
final class AscTerrainStatsCache {
    static final String CACHE_FILE_NAME = ".terrain_stats_cache.properties";
    private static final String VERSION = "1";

    private AscTerrainStatsCache() {
    }

    static AscGridMetadataReader.GridInfo read(File terrainFile) throws IOException {
        AscGridMetadataReader.GridInfo header = AscGridMetadataReader.readHeader(terrainFile);
        File parent = terrainFile.getParentFile();
        File cacheFile = parent == null ? null : new File(parent, CACHE_FILE_NAME);
        if (cacheFile != null && applyCachedStats(cacheFile, terrainFile, header)) {
            return header;
        }
        AscGridMetadataReader.GridInfo full = AscGridMetadataReader.read(terrainFile);
        if (cacheFile != null) {
            writeCache(cacheFile, terrainFile, full);
        }
        return full;
    }

    private static boolean applyCachedStats(
            File cacheFile,
            File terrainFile,
            AscGridMetadataReader.GridInfo target
    ) {
        if (!cacheFile.isFile()) {
            return false;
        }
        Properties properties = new Properties();
        try (InputStream input = Files.newInputStream(cacheFile.toPath())) {
            properties.load(input);
        } catch (IOException e) {
            return false;
        }
        try {
            if (!VERSION.equals(properties.getProperty("version"))) {
                return false;
            }
            if (Long.parseLong(properties.getProperty("length")) != terrainFile.length()) {
                return false;
            }
            if (Long.parseLong(properties.getProperty("lastModified")) != terrainFile.lastModified()) {
                return false;
            }
            target.minValue = Double.parseDouble(properties.getProperty("minValue"));
            target.maxValue = Double.parseDouble(properties.getProperty("maxValue"));
            target.sumValue = Double.parseDouble(properties.getProperty("sumValue"));
            target.valueCells = Long.parseLong(properties.getProperty("valueCells"));
            target.hasValue = Boolean.parseBoolean(properties.getProperty("hasValue"));
            return true;
        } catch (RuntimeException e) {
            return false;
        }
    }

    private static void writeCache(
            File cacheFile,
            File terrainFile,
            AscGridMetadataReader.GridInfo info
    ) {
        Path temp = null;
        try {
            Files.createDirectories(cacheFile.getParentFile().toPath());
            temp = Files.createTempFile(cacheFile.getParentFile().toPath(), ".terrain-stats-", ".tmp");
            Properties properties = new Properties();
            properties.setProperty("version", VERSION);
            properties.setProperty("length", String.valueOf(terrainFile.length()));
            properties.setProperty("lastModified", String.valueOf(terrainFile.lastModified()));
            properties.setProperty("minValue", String.valueOf(info.minValue));
            properties.setProperty("maxValue", String.valueOf(info.maxValue));
            properties.setProperty("sumValue", String.valueOf(info.sumValue));
            properties.setProperty("valueCells", String.valueOf(info.valueCells));
            properties.setProperty("hasValue", String.valueOf(info.hasValue));
            try (OutputStream output = Files.newOutputStream(temp)) {
                properties.store(output, "ASC terrain stats cache " + VERSION);
            }
            moveReplacing(temp, cacheFile.toPath());
        } catch (IOException ignored) {
            // Cache writes are best-effort; a read failure simply falls back to scanning again.
        } finally {
            if (temp != null) {
                try {
                    Files.deleteIfExists(temp);
                } catch (IOException ignored) {
                }
            }
        }
    }

    private static void moveReplacing(Path source, Path target) throws IOException {
        try {
            Files.move(source, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (AtomicMoveNotSupportedException e) {
            Files.move(source, target, StandardCopyOption.REPLACE_EXISTING);
        }
    }
}