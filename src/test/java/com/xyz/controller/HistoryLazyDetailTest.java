package com.xyz.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.http.ResponseEntity;

import java.lang.reflect.Field;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class HistoryLazyDetailTest {
    private static final ObjectMapper MAPPER = new ObjectMapper();

    @TempDir
    Path tempDir;

    @Test
    void proSummarySkipsTerrainStatsUntilDetailIsRequested() throws Exception {
        Path staticRoot = Files.createDirectories(tempDir.resolve("static"));
        String jobId = "pro_1797592146197_abcd1234";
        Path framesDir = Files.createDirectories(staticRoot.resolve("pro").resolve(jobId).resolve("frames"));
        Path jobInputs = Files.createDirectories(tempDir.resolve("suanfa/Pro/jobs").resolve(jobId).resolve("inputs"));

        String firstFrame = jobId + "_hflow0001.asc";
        Files.writeString(framesDir.resolve(firstFrame), ascii("0 5\n0 0\n"));
        Files.writeString(framesDir.resolve("terrain.asc"), ascii("100 110\n120 130\n"));

        Map<String, Object> frameMeta = new LinkedHashMap<>();
        frameMeta.put("model", "pro");
        frameMeta.put("field", "solid");
        frameMeta.put("globalMax", 5.0);
        frameMeta.put("sourceCrs", "EPSG:32647");
        MAPPER.writeValue(framesDir.resolve("frames_meta.json").toFile(), frameMeta);

        Field staticDirField = AdminUserController.class.getDeclaredField("staticDir");
        staticDirField.setAccessible(true);
        Object oldStaticDir = staticDirField.get(null);
        AdminUserController controller = new AdminUserController();
        setField(controller, "projectRoot", tempDir.toString());
        setField(controller, "proStaticSubdir", "pro");
        setField(controller, "proSourceCrs", "EPSG:32647");
        controller.setStaticDir(staticRoot.toString());
        try {
            ResponseEntity<?> summaryResponse = controller.proHistory(50, true);
            assertEquals(200, summaryResponse.getStatusCodeValue());
            List<Map<String, Object>> items = (List<Map<String, Object>>) ((Map<?, ?>) summaryResponse.getBody()).get("items");
            assertEquals(1, items.size());
            Map<String, Object> summary = items.get(0);
            Map<String, Object> summaryMeta = (Map<String, Object>) ((Map<?, ?>) summary.get("result")).get("meta");
            assertEquals(2, ((Number) summaryMeta.get("ncols")).intValue());
            assertNotNull(summaryMeta.get("centerLon"));
            assertFalse(summaryMeta.containsKey("terrainMin"));

            ResponseEntity<?> detailResponse = controller.proHistoryDetail(jobId);
            assertEquals(200, detailResponse.getStatusCodeValue());
            Map<String, Object> detail = (Map<String, Object>) detailResponse.getBody();
            Map<String, Object> detailMeta = (Map<String, Object>) ((Map<?, ?>) detail.get("result")).get("meta");
            assertEquals(100.0, ((Number) detailMeta.get("terrainMin")).doubleValue());
            assertEquals(130.0, ((Number) detailMeta.get("terrainMax")).doubleValue());

            ResponseEntity<?> fullResponse = controller.proHistory(50, false);
            List<Map<String, Object>> fullItems = (List<Map<String, Object>>) ((Map<?, ?>) fullResponse.getBody()).get("items");
            Map<String, Object> fullMeta = (Map<String, Object>) ((Map<?, ?>) fullItems.get(0).get("result")).get("meta");
            assertTrue(fullMeta.containsKey("terrainMin"));
        } finally {
            staticDirField.set(null, oldStaticDir);
            setField(controller, "projectRoot", null);
        }
    }

    @Test
    void proHistoryFiltersRegulationAndSimulationRuns() throws Exception {
        Path staticRoot = Files.createDirectories(tempDir.resolve("static-filter"));
        String simulationJobId = "pro_1797592146197_sim00001";
        String regulationJobId = "pro_1797592146198_reg00001";
        writeProHistoryJob(staticRoot, simulationJobId, false);
        writeProHistoryJob(staticRoot, regulationJobId, true);

        Field staticDirField = AdminUserController.class.getDeclaredField("staticDir");
        staticDirField.setAccessible(true);
        Object oldStaticDir = staticDirField.get(null);
        AdminUserController controller = new AdminUserController();
        setField(controller, "projectRoot", tempDir.toString());
        setField(controller, "proStaticSubdir", "pro");
        setField(controller, "proSourceCrs", "EPSG:32647");
        controller.setStaticDir(staticRoot.toString());
        try {
            ResponseEntity<?> regulationResponse = controller.proHistory(50, true, "regulation");
            assertEquals(200, regulationResponse.getStatusCodeValue());
            List<Map<String, Object>> regulationItems =
                    (List<Map<String, Object>>) ((Map<?, ?>) regulationResponse.getBody()).get("items");
            assertEquals(1, regulationItems.size());
            assertEquals(regulationJobId, regulationItems.get(0).get("jobId"));
            assertTrue(Boolean.TRUE.equals(regulationItems.get(0).get("terrainEdited")));

            ResponseEntity<?> simulationResponse = controller.proHistory(50, true, "simulation");
            assertEquals(200, simulationResponse.getStatusCodeValue());
            List<Map<String, Object>> simulationItems =
                    (List<Map<String, Object>>) ((Map<?, ?>) simulationResponse.getBody()).get("items");
            assertEquals(1, simulationItems.size());
            assertEquals(simulationJobId, simulationItems.get(0).get("jobId"));
            assertFalse(Boolean.TRUE.equals(simulationItems.get(0).get("terrainEdited")));

            ResponseEntity<?> allResponse = controller.proHistory(50, true);
            List<Map<String, Object>> allItems =
                    (List<Map<String, Object>>) ((Map<?, ?>) allResponse.getBody()).get("items");
            assertEquals(2, allItems.size());
        } finally {
            staticDirField.set(null, oldStaticDir);
            setField(controller, "projectRoot", null);
        }
    }

    @Test
    void alphaSummarySkipsTerrainEnrichmentUntilDetailIsRequested() throws Exception {
        Path staticRoot = Files.createDirectories(tempDir.resolve("alpha-static"));
        String jobId = "alpha_1797592146197_abcd5678";
        Path jobDir = Files.createDirectories(staticRoot.resolve("avaflow_alpha").resolve(jobId));
        Path framesDir = Files.createDirectories(jobDir.resolve("frames"));
        Files.writeString(framesDir.resolve("h_000000.asc"), ascii("0 1\n2 3\n"));
        Files.writeString(framesDir.resolve("terrain.asc"), ascii("100 110\n120 130\n"));

        Map<String, Object> meta = new LinkedHashMap<>();
        meta.put("sourceCrs", "EPSG:32646");
        meta.put("field", "solid");
        meta.put("model", "single-phase");
        meta.put("ncols", 2);
        meta.put("nrows", 2);
        meta.put("cellsize", 10.0);
        meta.put("centerLon", 94.9);
        meta.put("centerLat", 29.7);
        meta.put("bbox", List.of(94.8, 29.6, 95.0, 29.8));
        meta.put("globalMin", 0.0);
        meta.put("globalMax", 3.0);
        Map<String, Object> history = new LinkedHashMap<>();
        history.put("jobId", jobId);
        history.put("name", "alpha-demo");
        history.put("model", "avaflow_alpha");
        history.put("createdAtEpoch", 1797592146197L);
        history.put("frameCount", 1);
        history.put("barrierEdited", false);
        history.put("notchEdited", false);
        history.put("meta", meta);
        MAPPER.writeValue(jobDir.resolve("history_meta.json").toFile(), history);

        AvaflowAlphaController controller = new AvaflowAlphaController();
        setField(controller, "alphaStaticDir", staticRoot.toString());
        setField(controller, "alphaStaticSubdir", "avaflow_alpha");
        setField(controller, "alphaSourceCrs", "EPSG:32646");
        setField(controller, "alphaModel", "single-phase");
        setField(controller, "projectRoot", tempDir.toString());

        ResponseEntity<?> summaryResponse = controller.alphaHistory(50, "alpha", true);
        assertEquals(200, summaryResponse.getStatusCodeValue());
        List<Map<String, Object>> items = (List<Map<String, Object>>) ((Map<?, ?>) summaryResponse.getBody()).get("items");
        Map<String, Object> summaryMeta = (Map<String, Object>) ((Map<?, ?>) items.get(0).get("result")).get("meta");
        assertNull(summaryMeta.get("terrainMin"));

        ResponseEntity<?> detailResponse = controller.alphaHistoryDetail(jobId);
        assertEquals(200, detailResponse.getStatusCodeValue());
        Map<String, Object> detail = (Map<String, Object>) detailResponse.getBody();
        Map<String, Object> detailMeta = (Map<String, Object>) ((Map<?, ?>) detail.get("result")).get("meta");
        assertEquals(100.0, ((Number) detailMeta.get("terrainMin")).doubleValue());
        assertEquals(130.0, ((Number) detailMeta.get("terrainMax")).doubleValue());
        assertEquals(100.0, ((Number) detailMeta.get("volumeMin")).doubleValue());
    }

    private static void writeProHistoryJob(Path staticRoot, String jobId, boolean regulation) throws Exception {
        Path framesDir = Files.createDirectories(staticRoot.resolve("pro").resolve(jobId).resolve("frames"));
        Files.writeString(framesDir.resolve(jobId + "_hflow0001.asc"), ascii("0 5\n0 0\n"));
        Files.writeString(framesDir.resolve("terrain.asc"), ascii("100 110\n120 130\n"));

        Map<String, Object> frameMeta = new LinkedHashMap<>();
        frameMeta.put("model", "pro");
        frameMeta.put("field", "solid");
        frameMeta.put("globalMax", 5.0);
        frameMeta.put("sourceCrs", "EPSG:32647");
        frameMeta.put("terrainEdits", regulation
                ? List.of(Map.of("type", "barrier", "height", 5))
                : List.of());
        MAPPER.writeValue(framesDir.resolve("frames_meta.json").toFile(), frameMeta);
    }

    private static String ascii(String body) {
        return "ncols 2\nnrows 2\nxllcorner 680000\nyllcorner 3290000\ncellsize 10\nNODATA_value -9999\n" + body;
    }

    private static void setField(Object target, String name, Object value) throws Exception {
        Field field = target.getClass().getDeclaredField(name);
        field.setAccessible(true);
        field.set(target, value);
    }
}