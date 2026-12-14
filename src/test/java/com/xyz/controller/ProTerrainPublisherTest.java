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
    void publishesProBedTerrainAndReplacesWrongCachedTerrain() throws Exception {
        Path jobDir = Files.createDirectory(tempDir.resolve("job"));
        Path inputDir = Files.createDirectory(jobDir.resolve("inputs"));
        Path framesDir = Files.createDirectory(tempDir.resolve("frames"));
        Files.writeString(inputDir.resolve("zb.asc"), "flow-top-terrain");
        Files.writeString(inputDir.resolve("zl.asc"), "bed-terrain");
        Files.writeString(framesDir.resolve("terrain.asc"), "stale-terrain");

        var result = ProTerrainPublisher.publish(framesDir.toFile(), jobDir.toFile());

        assertTrue(result.isFile());
        assertEquals("bed-terrain", Files.readString(result.toPath()));
    }

    @Test
    void publishesLegacyTxtBedTerrainForRegulationJobs() throws Exception {
        Path jobDir = Files.createDirectory(tempDir.resolve("legacy-job"));
        Path inputDir = Files.createDirectory(jobDir.resolve("inputs"));
        Path framesDir = Files.createDirectory(tempDir.resolve("legacy-frames"));
        Files.writeString(inputDir.resolve("zl.txt"), "legacy-bed-terrain");

        var result = ProTerrainPublisher.publish(framesDir.toFile(), jobDir.toFile());

        assertTrue(result.isFile());
        assertEquals("legacy-bed-terrain", Files.readString(result.toPath()));
    }
}
