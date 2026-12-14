package com.xyz.controller;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;

/**
 * Publishes the Pro bed terrain into the static frame directory used by the renderer.
 */
final class ProTerrainPublisher {
    private ProTerrainPublisher() {
    }

    static File publish(File framesDir, File jobDir) throws IOException {
        File target = new File(framesDir, "terrain.asc");
        File inputsDir = new File(jobDir, "inputs");
        File source = firstExisting(
                new File(inputsDir, "zl.asc"),
                new File(jobDir, "zl.asc"),
                new File(inputsDir, "zl.txt"),
                new File(jobDir, "zl.txt"),
                new File(inputsDir, "zb.asc"),
                new File(jobDir, "zb.asc"),
                new File(inputsDir, "zb.txt"),
                new File(jobDir, "zb.txt"));
        if (source.isFile()) {
            Files.createDirectories(framesDir.toPath());
            Files.copy(source.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING);
        }
        return target;
    }

    private static File firstExisting(File... candidates) {
        for (File candidate : candidates) {
            if (candidate.isFile()) {
                return candidate;
            }
        }
        return candidates[0];
    }
}
