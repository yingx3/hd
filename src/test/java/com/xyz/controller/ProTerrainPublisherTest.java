package com.xyz.controller;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ProTerrainPublisherTest {
    @TempDir
    Path tempDir;

    @Test
    void publishesProBedTerrainIntoStaticFrames() throws Exception {
        Path jobDir = Files.createDirectory(tempDir.resolve("job"));
        Path inputDir = Files.createDirectory(jobDir.resolve("inputs"));
        Path framesDir = Files.createDirectory(tempDir.resolve("frames"));
        Path bedAsc = inputDir.resolve("zb.asc");
        Files.writeString(bedAsc, "test-terrain");

        var result = ProTerrainPublisher.publish(framesDir.toFile(), jobDir.toFile());

        assertTrue(result.isFile());
        assertEquals("test-terrain", Files.readString(result.toPath()));
    }
}