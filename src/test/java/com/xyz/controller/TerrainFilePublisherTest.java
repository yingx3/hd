package com.xyz.controller;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.FileTime;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class TerrainFilePublisherTest {
    @TempDir
    Path tempDir;

    @Test
    void skipsUnchangedRepublishAndCopiesChangedSource() throws Exception {
        Path source = tempDir.resolve("input").resolve("zl.asc");
        Path target = tempDir.resolve("frames").resolve("terrain.asc");
        Files.createDirectories(source.getParent());
        Files.createDirectories(target.getParent());
        Files.writeString(source, "terrain-v1");
        Files.writeString(target, "stale-cache");

        TerrainFilePublisher.publishIfChanged(source.toFile(), target.toFile());
        assertEquals("terrain-v1", Files.readString(target));
        long firstTargetModified = target.toFile().lastModified();
        assertTrue(tempDir.resolve("frames").resolve(".terrain.asc.source.properties").toFile().isFile());

        Thread.sleep(40L);
        TerrainFilePublisher.publishIfChanged(source.toFile(), target.toFile());
        assertEquals(firstTargetModified, target.toFile().lastModified());

        Files.writeString(source, "terrain-v2-updated");
        Files.setLastModifiedTime(source, FileTime.fromMillis(System.currentTimeMillis() + 2000L));
        TerrainFilePublisher.publishIfChanged(source.toFile(), target.toFile());
        assertEquals("terrain-v2-updated", Files.readString(target));
        assertNotEquals(firstTargetModified, target.toFile().lastModified());
    }
}