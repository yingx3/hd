package com.xyz.controller;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class AvainitProHistoryOriginTest {
    @TempDir
    Path tempDir;

    @Test
    void explicitChainMarkerOverridesLegacyDemHeuristic() throws Exception {
        Path staticJob = Files.createDirectory(tempDir.resolve("static-job"));
        Path proJob = Files.createDirectory(tempDir.resolve("pro-job"));
        Files.writeString(staticJob.resolve("origin.txt"), "chain");
        Files.writeString(proJob.resolve("dem.txt"), "legacy-dem");

        assertFalse(AdminUserController.isAvainitProJobByFiles(staticJob.toFile(), proJob.toFile()));
    }

    @Test
    void explicitAvainitMarkerStillExcludesTask() throws Exception {
        Path staticJob = Files.createDirectory(tempDir.resolve("static-avainit"));
        Path proJob = Files.createDirectory(tempDir.resolve("pro-avainit"));
        Files.writeString(staticJob.resolve("origin.txt"), "avainit");

        assertTrue(AdminUserController.isAvainitProJobByFiles(staticJob.toFile(), proJob.toFile()));
    }

    @Test
    void legacyDemWithoutMarkerIsStillExcluded() throws Exception {
        Path staticJob = Files.createDirectory(tempDir.resolve("static-legacy"));
        Path proJob = Files.createDirectory(tempDir.resolve("pro-legacy"));
        Files.writeString(proJob.resolve("dem.txt"), "legacy-dem");

        assertTrue(AdminUserController.isAvainitProJobByFiles(staticJob.toFile(), proJob.toFile()));
    }
}
