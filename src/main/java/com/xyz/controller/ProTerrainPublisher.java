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
        File source = new File(new File(jobDir, "inputs"), "zl.asc");
        if (!source.isFile()) {
            source = new File(jobDir, "zl.asc");
        }
        if (!source.isFile()) {
            source = new File(new File(jobDir, "inputs"), "zb.asc");
        }
        if (!source.isFile()) {
            source = new File(jobDir, "zb.asc");
        }
        if (source.isFile()) {
            Files.createDirectories(framesDir.toPath());
            Files.copy(source.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING);
        }
        return target;
    }
}