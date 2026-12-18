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

/** Copies a terrain source only when the published target is missing or stale. */
final class TerrainFilePublisher {
    private static final String VERSION = "1";

    private TerrainFilePublisher() {
    }

    static void publishIfChanged(File source, File target) throws IOException {
        if (source == null || !source.isFile()) {
            return;
        }
        File canonicalSource = source.getCanonicalFile();
        File canonicalTarget = target.getCanonicalFile();
        if (canonicalSource.equals(canonicalTarget)) {
            return;
        }
        File marker = markerFile(canonicalTarget);
        if (isFresh(marker, canonicalSource, canonicalTarget)) {
            return;
        }
        Files.createDirectories(canonicalTarget.getParentFile().toPath());
        Files.copy(canonicalSource.toPath(), canonicalTarget.toPath(), StandardCopyOption.REPLACE_EXISTING);
        writeMarker(marker, canonicalSource, canonicalTarget);
    }

    private static File markerFile(File target) {
        return new File(target.getParentFile(), "." + target.getName() + ".source.properties");
    }

    private static boolean isFresh(File marker, File source, File target) {
        if (!marker.isFile() || !target.isFile()) {
            return false;
        }
        Properties properties = new Properties();
        try (InputStream input = Files.newInputStream(marker.toPath())) {
            properties.load(input);
        } catch (IOException e) {
            return false;
        }
        try {
            return VERSION.equals(properties.getProperty("version"))
                    && source.getCanonicalPath().equals(properties.getProperty("source"))
                    && Long.parseLong(properties.getProperty("sourceLength")) == source.length()
                    && Long.parseLong(properties.getProperty("sourceLastModified")) == source.lastModified()
                    && Long.parseLong(properties.getProperty("targetLength")) == target.length()
                    && Long.parseLong(properties.getProperty("targetLastModified")) == target.lastModified();
        } catch (IOException | RuntimeException e) {
            return false;
        }
    }

    private static void writeMarker(File marker, File source, File target) {
        Path temp = null;
        try {
            Files.createDirectories(marker.getParentFile().toPath());
            temp = Files.createTempFile(marker.getParentFile().toPath(), ".terrain-source-", ".tmp");
            Properties properties = new Properties();
            properties.setProperty("version", VERSION);
            properties.setProperty("source", source.getCanonicalPath());
            properties.setProperty("sourceLength", String.valueOf(source.length()));
            properties.setProperty("sourceLastModified", String.valueOf(source.lastModified()));
            properties.setProperty("targetLength", String.valueOf(target.length()));
            properties.setProperty("targetLastModified", String.valueOf(target.lastModified()));
            try (OutputStream output = Files.newOutputStream(temp)) {
                properties.store(output, "Terrain publication source " + VERSION);
            }
            moveReplacing(temp, marker.toPath());
        } catch (IOException ignored) {
            // A missing marker only means the file may be copied again on the next read.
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