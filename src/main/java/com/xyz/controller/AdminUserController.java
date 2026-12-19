package com.xyz.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.xyz.service.GullyDammingService;
import com.fasterxml.jackson.core.type.TypeReference;
import lombok.Data;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.ResponseEntity;
import org.springframework.http.MediaType;


import javax.imageio.ImageIO;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.*;
import java.nio.charset.Charset;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.nio.charset.StandardCharsets;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.geotools.referencing.CRS;
import org.geotools.data.FileDataStore;
import org.geotools.data.FileDataStoreFinder;
import org.geotools.data.shapefile.ShapefileDataStore;
import org.geotools.data.simple.SimpleFeatureSource;
import org.geotools.data.simple.SimpleFeatureCollection;
import org.geotools.data.simple.SimpleFeatureIterator;
import org.geotools.data.store.ReprojectingFeatureCollection;
import org.geotools.feature.DefaultFeatureCollection;
import org.geotools.feature.simple.SimpleFeatureBuilder;
import org.geotools.geojson.feature.FeatureJSON;
import org.opengis.referencing.crs.CoordinateReferenceSystem;
import org.opengis.referencing.operation.MathTransform;
import org.opengis.feature.simple.SimpleFeature;
import org.opengis.feature.simple.SimpleFeatureType;

//import static jdk.jfr.internal.SecuritySupport.getAbsolutePath;

@RestController
@RequestMapping("/admin/user")
public class AdminUserController {

    private static String staticDir = "E:\\softwares\\nginx-1.26.2\\nginx-1.26.2\\html";

    @Value("${app.static-dir:E:\\softwares\\nginx-1.26.2\\nginx-1.26.2\\html}")
    public void setStaticDir(String dir) {
        staticDir = dir;
    }

    // ---- Python 脚本路径配置（开发环境用绝对路径，部署时在 application.yml 中覆盖）----
    @Value("${app.project-root:E:/Projects/ZHLXT/backend/hd-mao_0322}")
    private String projectRoot;

    @Value("${app.python-exe:E:/Projects/ZHLXT/backend/hd-mao_0322/scripts/python/python.exe}")
    private String pythonExe;

    @Value("${app.conda-python-exe:D:/application/miniconda3/envs/geocompy/python.exe}")
    private String condaPythonExe;

    @Value("${app.inference-script:E:/Projects/ZHLXT/demo/src/assets/src/inference.py}")
    private String inferenceScript;

    @Value("${app.gbm-single-script:E:/Projects/ZHLXT/demo/src/assets/src/single_inference.py}")
    private String gbmSingleScript;

    @Value("${app.kuijue-terrain-script:E:/Projects/ZHLXT/backend/hd-mao_0322/scripts/kuijue_prepare_terrain.py}")
    private String kuijueTerrainScript;

    @Value("${app.transformer-script:E:/Projects/ZHLXT/算法/dzd/scripts/transformer1d.py}")
    private String transformerScript;

    private static final ObjectMapper OBJECT_MAPPER = new ObjectMapper();

    @Autowired
    private GullyDammingService gullyDammingService;

    /** 冰川泥石流动力学模型（DepthAveraged2D）网格坐标系，用于把 SDP 结果重投影对齐。 */
    @Value("${app.avaflow-alpha.source-crs:EPSG:32646}")
    private String alphaSourceCrs = "EPSG:32646";

    /** 冰川泥石流动力学模型任务根目录（默认 <projectRoot>/suanfa/avaflow_alpha/jobs）。 */
    @Value("${app.avaflow-alpha.jobs-root:}")
    private String alphaJobsRoot;

    /** SDP 启动物源计算结果根目录（默认 <projectRoot>/data/SDP_Results）。 */
    private File sdpResultsRootDir() {
        return new File(projectRoot, "data/SDP_Results");
    }
    /** 统一启动物源目录：冰岩崩启动的手绘源区 + 泥石流启动物源计算结果。 */
    private File initSourcesRootDir() {
        return new File(staticDir, "init_sources");
    }

    private File unifiedInitDir(String id) {
        return new File(initSourcesRootDir(), id);
    }

    private static String avainitModeLabel(Object mode) {
        int m = (int) numOr(mode, 1.0);
        if (m == 2) {
            return "反倾";
        }
        if (m == 3) {
            return "楔形";
        }
        return "顺层滑移";
    }

    private Map<String, Object> readJsonOrNull(File file) {
        if (file == null || !file.isFile()) {
            return null;
        }
        try {
            return OBJECT_MAPPER.readValue(file, new TypeReference<Map<String, Object>>() {});
        } catch (Exception e) {
            return null;
        }
    }

    /** 把一次启动物源写入统一目录（source.asc + meta.json）。 */
    private void saveUnifiedInitSource(String model, String id, File sourceFile, File previewFile,
                                       Map<String, Object> extra, String name) {
        if (sourceFile == null || !sourceFile.isFile()) {
            return;
        }
        try {
            File dir = unifiedInitDir(id);
            Files.createDirectories(dir.toPath());
            File target = new File(dir, "source.asc");
            if (!sourceFile.getCanonicalPath().equals(target.getCanonicalPath())) {
                Files.copy(sourceFile.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING);
            }
            if (previewFile != null && previewFile.isFile()) {
                Files.copy(previewFile.toPath(), new File(dir, "preview.png").toPath(),
                        StandardCopyOption.REPLACE_EXISTING);
            }
            Map<String, Object> meta = new LinkedHashMap<>();
            meta.put("id", id);
            meta.put("model", model);
            meta.put("modelLabel", "sdp".equals(model) ? "泥石流启动物源计算模型" : "冰岩崩启动模型");
            meta.put("sourceType", "asc");
            meta.put("file", "source.asc");
            meta.put("name", name == null ? "" : name);
            long created = extra == null ? 0L : epochOf(extra.get("createdAt"));
            if (created <= 0L) {
                created = System.currentTimeMillis();
            }
            meta.put("createdAt", created);
            meta.put("createdAtText", new java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss")
                    .format(new java.util.Date(created)));
            if (extra != null) {
                for (String key : Arrays.asList("maxValue", "meanValue", "volume", "cells", "area",
                        "bbox", "centerLon", "centerLat", "renderBbox", "padCells",
                        "renderNcols", "renderNrows")) {
                    if (extra.get(key) != null) {
                        meta.put(key, extra.get(key));
                    }
                }
            }
            OBJECT_MAPPER.writerWithDefaultPrettyPrinter()
                    .writeValue(new File(dir, "meta.json"), meta);
        } catch (Exception e) {
            System.err.println("统一启动物源写入失败 " + id + ": " + e.getMessage());
        }
    }

    @Value("${app.process-timeout:600}")
    private long processTimeoutSeconds;

    // ---- 冰岩崩动力学模型（Pro / python_port 数值内核）----
    @Value("${app.pro.jobs-root:}")
    private String proJobsRoot;

    @Value("${app.pro.script:}")
    private String proScript;

    @Value("${app.pro.static-subdir:pro}")
    private String proStaticSubdir;

    @Value("${app.pro.timeout:7200}")
    private long proTimeoutSeconds;

    @Value("${app.pro.default-max-frames:40}")
    private int proDefaultMaxFrames;

    @Value("${app.pro.default-input-dir:}")
    private String proDefaultInputDir;

    @Value("${app.pro.source-crs:EPSG:32647}")
    private String proSourceCrs;

    private static final Object TRIGRS_RUN_LOCK = new Object();

    @PostMapping("/fx")
    public String fxmodelparam(@RequestBody FormData formData) throws Exception {
        if (formData == null) {
            return "ERROR:请求参数为空";
        }
        List<String> times = formData.getTime();
        if (times == null || times.isEmpty()) {
            return "ERROR:请至少选择一个预测时间";
        }
        String color = formData.getColor();
        if (color == null || color.trim().isEmpty()) {
            color = "dangerLevel";
        }
        String rsl = formData.getRsl();
        String depth = formData.getDepth();
        String zmax = formData.getZmax();
        String diffus = formData.getDiffus();
        String ksat = formData.getKsat();
        System.out.println("接收数据成功！");

        List<String> images = new ArrayList<>();
        synchronized (TRIGRS_RUN_LOCK) {
            for (String slotTime : times) {
                if (slotTime == null || slotTime.trim().isEmpty()) {
                    continue;
                }
                try {
                    TRIGRS(projectRoot, slotTime, rsl, depth, diffus, ksat, zmax, color,
                            times.size(), processTimeoutSeconds);
                    String imageName = GrayscaleImageGenerator(projectRoot, color, slotTime);
                    if (imageName != null && !imageName.trim().isEmpty()) {
                        images.add(imageName);
                        System.out.println("[风险源模型] 时段 " + slotTime + " 结果图生成成功: " + imageName);
                    } else {
                        System.out.println("[风险源模型] 结果图生成失败（时段 " + slotTime + "）");
                    }
                } catch (Exception e) {
                    System.out.println("[风险源模型] 时段 " + slotTime + " 执行失败: " + e);
                    e.printStackTrace();
                }
                System.out.println("completed for time: " + slotTime);
            }
        }

        System.out.println("模型执行完毕");
        if (images.isEmpty()) {
            System.out.println("[风险源模型] 未生成任何结果图，请查看上方异常堆栈");
            return "ERROR:结果图生成失败，请查看后端日志";
        }

        StringBuilder resp = new StringBuilder();
        resp.append("左下经度:97.50895326289057,左下纬度:31.04328676214011,右上经度:97.6075307037595,右上纬度:31.17971326461056");
        for (int idx = 0; idx < images.size(); idx++) {
            resp.append(",图片名称").append(idx + 1).append(":").append(images.get(idx));
        }
        return resp.toString();
    }
    // }
//自定义formdata类型
    @Data
    public static class  FormData {
    private String name;
    private String rsl;
    private String color;
    private List<String> time; // 使用 List 接收 JSON 数组
    private String depth;
    private String zmax;
    private String diffus;
    private String Ksat;
}
    @Data
    public static class FormData1{
        private String phases;
        private String cf;
        private String bf;
        private String ff;
    }

    // 检查 PID 并在少一个时执行代码
    public static boolean checkAndExecute(String projectRoot, List<String> pids, String color, Map<String, String> pidTimeMap, Set<String> processedPids, Set<String> p_name) throws Exception {
        boolean anyPidStopped = false;
        for (String pid : pids) {
            if (!isPidRunning(pid) && !processedPids.contains(pid)) {
                // 如果有 PID 不在运行，则执行代码
                processedPids.add(pid); // 标记该 PID 已处理
                // 用该进程自己的时段命名结果图，多时段并行时不会互相串名
                String slotTime = pidTimeMap.get(pid);
                String z = null;
                try {
                    z = GrayscaleImageGenerator(projectRoot, color, slotTime);
                } catch (Exception e) {
                    System.out.println("[风险源模型] 结果图生成异常（时段 " + slotTime + "）: " + e);
                    e.printStackTrace();
                }
                if (z == null || z.trim().isEmpty()) {
                    System.out.println("[风险源模型] 结果图生成失败（时段 " + slotTime + "），详见上方异常堆栈");
                } else {
                    p_name.add(z);
                }
                anyPidStopped = true; // 标记至少有一个 PID 已停止
            }
        }
        return anyPidStopped; // 返回是否有 PID 停止运行
    }

    // 检查单个 PID 是否正在运行
    public static boolean isPidRunning(String pid) {
        Process process = null;
        try {
            process = Runtime.getRuntime().exec("tasklist /FI \"PID eq " + pid + "\"");
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(process.getInputStream(), Charset.forName("GBK")))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    if (line.contains(pid)) {
                        return true;
                    }
                }
            }
        } catch (Exception e) {
            System.err.println("检查 PID 失败: " + e.getMessage());
        } finally {
            if (process != null) {
                try {
                    process.destroy();
                } catch (Exception ignored) {
                }
            }
        }
        return false;
    }

    //生成风险txt文件
    public static String TRIGRS(String projectRoot, String time, String rsl, String depth,
                                String diffus, String ksat, String zmax, String color,
                                int nums, long timeoutSeconds) throws IOException, InterruptedException {
        Path projectDir = Paths.get(projectRoot);
        Path basePath = resolveTrigrsBaseline(projectDir);
        Path inputPath = projectDir.resolve("tr_in.txt");
        Path resultPath = projectDir.resolve("data/result/TRfs_min_tutorial_1.txt");
        Files.createDirectories(resultPath.getParent());
        prepareTrigrsInput(basePath, inputPath, time, rsl, depth, diffus, ksat, zmax);
        Files.deleteIfExists(resultPath);

        Process process = null;
        Thread logPump = null;
        try {
            ProcessBuilder builder = new ProcessBuilder(
                    projectDir.resolve("TRIGRS.exe").toAbsolutePath().toString());
            builder.directory(projectDir.toFile());
            builder.redirectErrorStream(true);
            process = builder.start();
            String pid = String.valueOf(process.pid());
            System.out.println("[风险源模型] TRIGRS.exe 已启动，PID=" + pid + "，时段=" + time);
            try {
                process.getOutputStream().close();
            } catch (IOException ignored) {
            }
            final Process runningProcess = process;
            logPump = new Thread(() -> {
                try (BufferedReader br = new BufferedReader(
                        new InputStreamReader(runningProcess.getInputStream(), Charset.forName("GBK")))) {
                    String outLine;
                    while ((outLine = br.readLine()) != null) {
                        System.out.println("[风险源模型] " + outLine);
                    }
                } catch (Exception ex) {
                    System.out.println("[风险源模型] 输出读取结束: " + ex.getMessage());
                }
            }, "trigrs-console");
            logPump.setDaemon(true);
            logPump.start();

            boolean finished = process.waitFor(Math.max(1L, timeoutSeconds), TimeUnit.SECONDS);
            if (!finished) {
                process.destroyForcibly();
                process.waitFor(5, TimeUnit.SECONDS);
                throw new IOException("TRIGRS 计算超时（" + timeoutSeconds + "s，时段 " + time + "）");
            }
            try {
                logPump.join(1000L);
            } catch (InterruptedException ie) {
                Thread.currentThread().interrupt();
            }
            int exitCode = process.exitValue();
            if (exitCode != 0) {
                throw new IOException("TRIGRS 退出码 " + exitCode + "（时段 " + time + "）");
            }
            System.out.println("[风险源模型] TRIGRS 执行成功，时段=" + time + "，PID=" + pid);
            return pid;
        } finally {
            try {
                Files.copy(basePath, inputPath, StandardCopyOption.REPLACE_EXISTING);
            } catch (IOException restoreError) {
                System.err.println("[风险源模型] tr_in.txt 模板恢复失败: " + restoreError.getMessage());
            }
        }
    }

    private static Path resolveTrigrsBaseline(Path projectDir) throws IOException {
        Path trackedBaseline = projectDir.resolve("tr_in_base.txt");
        if (Files.isRegularFile(trackedBaseline)) {
            return trackedBaseline;
        }
        Path legacyBackup = projectDir.resolve("tr_in_b.txt");
        if (Files.isRegularFile(legacyBackup) && !isLegacyPlaceholderTemplate(legacyBackup)) {
            Files.copy(legacyBackup, trackedBaseline, StandardCopyOption.REPLACE_EXISTING);
            return trackedBaseline;
        }
        Path current = projectDir.resolve("tr_in.txt");
        if (Files.isRegularFile(current) && !isLegacyPlaceholderTemplate(current)) {
            Files.copy(current, trackedBaseline, StandardCopyOption.REPLACE_EXISTING);
            return trackedBaseline;
        }
        throw new IOException("TRIGRS 数值模板不存在：tr_in_base.txt / tr_in_b.txt");
    }

    private static boolean isLegacyPlaceholderTemplate(Path path) throws IOException {
        String text = Files.readString(path, StandardCharsets.UTF_8);
        return text.contains("xygs,") || text.contains(",  time,") || text.contains("zm,  de,  rsl");
    }

    private static void prepareTrigrsInput(Path basePath, Path inputPath, String time, String rsl,
                                           String depth, String diffus, String ksat, String zmax) throws IOException {
        List<String> lines = Files.readAllLines(basePath, StandardCharsets.UTF_8);
        boolean updatedTime = false;
        boolean updatedSurface = false;
        boolean updatedHydraulic = false;
        for (int i = 0; i < lines.size() - 1; i++) {
            String header = lines.get(i).trim().toLowerCase(Locale.ROOT);
            if (header.startsWith("nzs, mmax")) {
                lines.set(i + 1, replaceCsvField(lines.get(i + 1), 5, time));
                updatedTime = true;
            } else if (header.startsWith("zmax,")) {
                String value = replaceCsvField(lines.get(i + 1), 0, zmax);
                value = replaceCsvField(value, 1, depth);
                value = replaceCsvField(value, 2, rsl);
                lines.set(i + 1, value);
                updatedSurface = true;
            } else if (header.startsWith("cohesion,phi")) {
                String value = replaceCsvField(lines.get(i + 1), 3, diffus);
                value = replaceCsvField(value, 4, ksat);
                lines.set(i + 1, value);
                updatedHydraulic = true;
            }
        }
        if (!updatedTime || !updatedSurface || !updatedHydraulic) {
            throw new IOException("TRIGRS 输入模板格式不完整");
        }
        Files.write(inputPath, lines, StandardCharsets.UTF_8);
    }

    private static String replaceCsvField(String line, int index, String value) {
        if (line == null) {
            return "";
        }
        String[] parts = line.split(",", -1);
        if (index < 0 || index >= parts.length) {
            return line;
        }
        String original = parts[index];
        int firstNonSpace = 0;
        while (firstNonSpace < original.length()
                && Character.isWhitespace(original.charAt(firstNonSpace))) {
            firstNonSpace++;
        }
        String prefix = firstNonSpace > 0 ? original.substring(0, firstNonSpace) : " ";
        parts[index] = prefix + (value == null ? "" : value.trim());
        return String.join(",", parts);
    }
    //替换tr_in.txt的内容
    public static void change(String filePath, String oldStr, String newStr) {
        try {
            RandomAccessFile raf = new RandomAccessFile(filePath, "rw");
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = raf.readLine()) != null) {
                sb.append(line).append(System.lineSeparator());
            }

            String content = sb.toString();
            String replacement = newStr == null ? "" : newStr;
            content = Pattern.compile("(?i)\\b" + Pattern.quote(oldStr) + "\\b")
                    .matcher(content)
                    .replaceAll(Matcher.quoteReplacement(replacement));

            raf.setLength(0); // 清空文件内容
            raf.writeBytes(content); // 写入替换后的内容

            raf.close();
        } catch (IOException e) {
            e.printStackTrace();
        }
    }
    //备份文件
    public static void backupFile(String origFilePath, String backupFilePath) throws IOException {
        Path origPath = Paths.get(origFilePath);
        Path backupPath = Paths.get(backupFilePath);
        Files.copy(origPath, backupPath, StandardCopyOption.REPLACE_EXISTING);
    }
    //恢复文件
    public static void restoreFile(String origFilePath, String backupFilePath) throws IOException {
        Path origPath = Paths.get(origFilePath);
        Path backupPath = Paths.get(backupFilePath);

        // 如果目标文件被占用，尝试先删除再复制
        try {
            // 强制删除旧文件（如果存在）
            if (Files.exists(origPath)) {
                try {
                    Files.delete(origPath);
                } catch (IOException e) {
                    System.err.println("文件删除失败（可能被占用）: " + origPath);
                }
            }

            // 再复制新文件
            try (InputStream in = Files.newInputStream(backupPath)) {
                Files.copy(in, origPath, StandardCopyOption.REPLACE_EXISTING);
            }

        } catch (IOException e) {
            throw new IOException("文件恢复失败，可能被占用: " + origPath.toAbsolutePath(), e);
        }
    }

    // 文件名与图名匹配统一使用的安全时段标记
    private static String safeName(String time) {
        return (time == null) ? "" : time.trim().replaceAll("[^0-9A-Za-z._-]", "");
    }

    /**
     * 「灾害危险区划」静态图层列表：扫描静态目录里风险源模型输出的 dangerLevel_*.png，
     * 返回文件名、时间、降雨历时与地理范围（供前端按矩形贴图）。
     */
    @GetMapping("/danger_level_list")
    public ResponseEntity<?> dangerLevelList(@RequestParam(value = "limit", required = false) Integer limit) {
        int max = (limit == null || limit <= 0) ? 40 : Math.min(200, limit);
        File dir = new File(staticDir);
        List<Map<String, Object>> items = new ArrayList<>();
        int total = 0;
        File[] files = dir.listFiles((d, name) ->
                name.matches("dangerLevel_\\d{8}_\\d{6}_\\d{3}_\\d+\\.png"));
        if (files != null) {
            Arrays.sort(files, Comparator.comparing(File::getName).reversed());
            Pattern p = Pattern.compile("dangerLevel_(\\d{8})_(\\d{6})_(\\d{3})_(\\d+)\\.png");
            for (File f : files) {
                Matcher m = p.matcher(f.getName());
                if (!m.matches()) {
                    continue;
                }
                long duration = 0L;
                try {
                    duration = Long.parseLong(m.group(4));
                } catch (NumberFormatException ignored) {
                }
                double[] bbox = readDangerLevelBbox(f);
                if (bbox == null) {
                    continue;
                }
                String ymd = m.group(1);
                String hms = m.group(2);
                Map<String, Object> item = new LinkedHashMap<>();
                item.put("file", f.getName());
                item.put("url", "/ng/" + f.getName());
                item.put("timestamp", ymd + "_" + hms + "_" + m.group(3));
                item.put("timeText", ymd.substring(0, 4) + "-" + ymd.substring(4, 6) + "-" + ymd.substring(6, 8)
                        + " " + hms.substring(0, 2) + ":" + hms.substring(2, 4) + ":" + hms.substring(4, 6));
                item.put("durationSeconds", duration);
                item.put("durationText", duration > 0 && duration % 3600 == 0
                        ? (duration / 3600) + "h" : (duration > 0 ? duration + "s" : ""));
                item.put("bbox", Arrays.asList(bbox[0], bbox[1], bbox[2], bbox[3]));
                total++;
                if (items.size() < max) {
                    items.add(item);
                }
            }
        }
        // 固定危险区划（灾害链风险源数据 → 灾害数据 → 灾害危险区划 的默认展示）：
        // 由「风险源定量识别与表征模型」的一次结果快照而来，见 <staticDir>/danger_zone/
        try {
            File fixedDir = new File(staticDir, "danger_zone");
            File fixedPng = new File(fixedDir, "hazard_zone.png");
            if (fixedPng.isFile()) {
                double[] bb = readDangerLevelBbox(fixedPng);
                if (bb != null) {
                    String srcName = "";
                    String timeText = "";
                    String durationText = "";
                    int fixedW = 0;
                    int fixedH = 0;
                    File fixedMeta = new File(fixedDir, "hazard_zone.png.json");
                    if (fixedMeta.isFile()) {
                        try {
                            Map<String, Object> fm = OBJECT_MAPPER.readValue(fixedMeta,
                                    new TypeReference<Map<String, Object>>() {
                                    });
                            srcName = fm.get("sourceFile") == null ? "" : String.valueOf(fm.get("sourceFile"));
                            timeText = fm.get("timeText") == null ? "" : String.valueOf(fm.get("timeText"));
                            durationText = fm.get("durationText") == null ? "" : String.valueOf(fm.get("durationText"));
                            if (fm.get("ncols") instanceof Number) {
                                fixedW = ((Number) fm.get("ncols")).intValue();
                            }
                            if (fm.get("nrows") instanceof Number) {
                                fixedH = ((Number) fm.get("nrows")).intValue();
                            }
                        } catch (Exception ignored) {
                        }
                        if (fixedW <= 0 || fixedH <= 0) {
                            // 边车里没有尺寸时直接读 PNG 头
                            try {
                                java.awt.image.BufferedImage img = javax.imageio.ImageIO.read(fixedPng);
                                if (img != null) {
                                    fixedW = img.getWidth();
                                    fixedH = img.getHeight();
                                }
                            } catch (Exception ignored) {
                            }
                        }
                    }
                    Map<String, Object> fixed = new LinkedHashMap<>();
                    fixed.put("file", "hazard_zone");
                    fixed.put("url", "/ng/danger_zone/hazard_zone.png");
                    fixed.put("fixed", true);
                    fixed.put("timestamp", "");
                    fixed.put("durationSeconds", 0);
                    fixed.put("durationText", durationText);
                    fixed.put("timeText", "固定危险区划"
                            + (timeText.isEmpty() ? "" : "（" + timeText
                            + (durationText.isEmpty() ? "" : " · " + durationText) + "）"));
                    fixed.put("sourceFile", srcName);
                    fixed.put("width", fixedW > 0 ? fixedW : 879);
                    fixed.put("height", fixedH > 0 ? fixedH : 1553);
                    fixed.put("bbox", Arrays.asList(bb[0], bb[1], bb[2], bb[3]));
                    items.add(0, fixed);
                    total++;
                }
            }
        } catch (Exception e) {
            System.err.println("固定危险区划读取失败: " + e.getMessage());
        }

        Map<String, Object> resp = new LinkedHashMap<>();
        resp.put("status", "ok");
        resp.put("total", total);
        resp.put("items", items);
        return ResponseEntity.ok(resp);
    }

    /**
     * 危险区划 PNG 的地理范围：优先读同名 .json 边车；
     * 旧图（风险源模型早期版本没有边车）回落到 TRIGRS 教程网格的范围：
     * data/tutorial/dem.asc，879 x 1553 @10m，EPSG:32646 (930466.85, 3443145.16)-(939256.85, 3458675.16)
     * 换算到 WGS84 即下方常量（与前端原有的 leftlong/rightlong 默认取景一致）。
     */
    private double[] readDangerLevelBbox(File png) {
        File sidecar = new File(png.getAbsolutePath() + ".json");
        if (sidecar.isFile()) {
            try {
                Map<String, Object> m = OBJECT_MAPPER.readValue(sidecar,
                        new TypeReference<Map<String, Object>>() {
                        });
                Object w = m.get("west");
                Object s = m.get("south");
                Object e = m.get("east");
                Object n = m.get("north");
                if (w instanceof Number && s instanceof Number && e instanceof Number && n instanceof Number) {
                    double ww = ((Number) w).doubleValue();
                    double ss = ((Number) s).doubleValue();
                    double ee = ((Number) e).doubleValue();
                    double nn = ((Number) n).doubleValue();
                    // 历史数据：早期版本经纬度写反（west 里是纬度、south 里是经度），这里自动纠正
                    if (Math.abs(ww) <= 90 && Math.abs(ss) > 90) {
                        double tmp = ww;
                        ww = ss;
                        ss = tmp;
                        tmp = ee;
                        ee = nn;
                        nn = tmp;
                    }
                    return new double[] { ww, ss, ee, nn };
                }
            } catch (Exception ignored) {
                // 边车损坏时回落默认范围
            }
        }
        return new double[] { 97.508953, 31.040039, 97.607531, 31.182979 };
    }

    //风险txt文件转为png
    public static String GrayscaleImageGenerator(String projectRoot, String color, String time) throws Exception {
        System.out.println("开始生成图-----");
        File sourceFile = new File(projectRoot, "data/result/TRfs_min_tutorial_1.txt");
        File outDir = new File(staticDir);
        if (!outDir.exists()) {
            outDir.mkdirs();
        }
        String safeTime = safeName(time);
        String colorScheme = (color == null || color.trim().isEmpty()) ? "dangerLevel" : color;

        long deadline = System.currentTimeMillis() + 15000L;
        long lastSize = -1L;
        while (System.currentTimeMillis() < deadline) {
            if (sourceFile.isFile() && sourceFile.length() > 0L) {
                long size = sourceFile.length();
                if (size == lastSize) {
                    break;
                }
                lastSize = size;
            }
            try {
                Thread.sleep(250L);
            } catch (InterruptedException ie) {
                Thread.currentThread().interrupt();
                break;
            }
        }
        if (!sourceFile.isFile() || sourceFile.length() == 0L) {
            System.out.println("[风险源模型] 结果文件读取失败: " + sourceFile.getAbsolutePath());
            return null;
        }

        Path inputFile = null;
        String imageName = null;
        try {
            inputFile = Files.createTempFile("temp_", ".txt");
            IOException copyError = null;
            for (int attempt = 1; attempt <= 5; attempt++) {
                try {
                    Files.copy(sourceFile.toPath(), inputFile, StandardCopyOption.REPLACE_EXISTING);
                    copyError = null;
                    break;
                } catch (IOException e) {
                    copyError = e;
                    try {
                        Thread.sleep(500L * attempt);
                    } catch (InterruptedException ie) {
                        Thread.currentThread().interrupt();
                        break;
                    }
                }
            }
            if (copyError != null) {
                System.out.println("[风险源模型] 结果文件读取失败: " + copyError);
                return null;
            }

            try (BufferedReader br = Files.newBufferedReader(inputFile, StandardCharsets.UTF_8)) {
                int width = Integer.parseInt(requireAscValue(br.readLine(), "ncols"));
                int height = Integer.parseInt(requireAscValue(br.readLine(), "nrows"));
                double x1 = Double.parseDouble(requireAscValue(br.readLine(), "xllcorner"));
                double y1 = Double.parseDouble(requireAscValue(br.readLine(), "yllcorner"));
                double cellSize = Double.parseDouble(requireAscValue(br.readLine(), "cellsize"));
                double noFillValue = Double.parseDouble(requireAscValue(br.readLine(), "NODATA_value"));
                if (!(width > 0) || !(height > 0)) {
                    throw new IOException("结果文件行列数无效: " + width + " x " + height);
                }

                double x2 = x1;
                double x3 = x1 + width * cellSize;
                double x4 = x3;
                double y2 = y1 + height * cellSize;
                double y3 = y2;
                double y4 = y1;

                CoordinateReferenceSystem sourceCRS = CRS.decode("EPSG:32646", true);
                CoordinateReferenceSystem targetCRS = CRS.decode("EPSG:4326", true);
                MathTransform transformToWGS84 = CRS.findMathTransform(sourceCRS, targetCRS);
                double[] srcPts = {x1, y1, x2, y2, x3, y3, x4, y4};
                double[] destPts = new double[8];
                transformToWGS84.transform(srcPts, 0, destPts, 0, 4);

                BufferedImage image = new BufferedImage(width, height, BufferedImage.TYPE_INT_ARGB);
                Graphics2D g2d = image.createGraphics();
                try {
                    for (int row = 0; row < height; row++) {
                        String dataLine = br.readLine();
                        if (dataLine == null) {
                            throw new IOException("结果文件行数不足: expected " + height + ", got " + row);
                        }
                        String[] values = dataLine.trim().split("\\s+");
                        if (values.length < width) {
                            throw new IOException("结果文件列数不足: row " + (row + 1) + ", expected " + width + ", got " + values.length);
                        }
                        for (int col = 0; col < width; col++) {
                            String valueStr = values[col].trim();
                            try {
                                double value = Double.parseDouble(valueStr);
                                g2d.setColor(value == noFillValue
                                        ? new Color(0, 0, 0, 0)
                                        : getColorFromValue(value, colorScheme));
                                g2d.fillRect(col, row, 1, 1);
                            } catch (NumberFormatException e) {
                                System.err.println("无效的数字: " + valueStr);
                            }
                        }
                    }
                } finally {
                    g2d.dispose();
                }

                String timestamp = LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMdd_HHmmss_SSS"));
                if ("gray".equals(colorScheme)) {
                    imageName = "gray_" + timestamp + ".png";
                } else if ("rgb".equals(colorScheme)) {
                    imageName = "rgb_" + timestamp + ".png";
                } else if ("dangerLevel".equals(colorScheme)) {
                    imageName = "dangerLevel_" + timestamp + "_" + safeTime + ".png";
                } else {
                    imageName = "redGradient_" + timestamp + ".png";
                }

                File outputFile = new File(outDir, imageName);
                ByteArrayOutputStream pngBuffer = new ByteArrayOutputStream();
                boolean written = ImageIO.write(image, "png", pngBuffer);
                if (!written || pngBuffer.size() == 0) {
                    throw new IOException("PNG 编码失败");
                }
                writePngBytes(outputFile.toPath(), pngBuffer.toByteArray());
                if (!outputFile.isFile() || outputFile.length() == 0L) {
                    throw new IOException("PNG 写入失败: " + outputFile.getAbsolutePath());
                }
                System.out.println("图像生成为:" + imageName);

                try {
                    Map<String, Object> sidecar = new LinkedHashMap<>();
                    sidecar.put("file", imageName);
                    sidecar.put("color", colorScheme);
                    sidecar.put("time", safeTime);
                    sidecar.put("west", destPts[0]);
                    sidecar.put("south", destPts[1]);
                    sidecar.put("east", destPts[4]);
                    sidecar.put("north", destPts[5]);
                    sidecar.put("ncols", width);
                    sidecar.put("nrows", height);
                    OBJECT_MAPPER.writeValue(new File(outDir, imageName + ".json"), sidecar);
                } catch (Exception ignored) {
                }
            }
        } catch (Exception e) {
            System.out.println("[风险源模型] 结果图生成失败: " + e);
            e.printStackTrace();
            imageName = null;
        } finally {
            if (inputFile != null) {
                try {
                    Files.deleteIfExists(inputFile);
                } catch (IOException ignored) {
                }
            }
        }
        return imageName;
    }

    private static String requireAscValue(String line, String key) throws IOException {
        if (line == null) {
            throw new IOException("ASC 头部缺少 " + key);
        }
        String[] parts = line.trim().split("\\s+");
        if (parts.length < 2) {
            throw new IOException("ASC 头部格式错误: " + line);
        }
        return parts[1];
    }
    private static void writePngBytes(Path target, byte[] bytes) throws IOException {
        IOException lastError = null;
        for (int attempt = 1; attempt <= 3; attempt++) {
            try {
                Files.write(target, bytes);
                return;
            } catch (IOException e) {
                lastError = e;
                try {
                    Thread.sleep(300L * attempt);
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                    throw new IOException("PNG 写入被中断: " + target, e);
                }
            }
        }
        throw new IOException("PNG 写入失败: " + target + " (" + (lastError == null ? "unknown" : lastError.getMessage()) + ")", lastError);
    }

    //调整png色带显示
    private static Color getColorFromValue(double value, String colorScheme) {
        int grayValue;
        switch (colorScheme) {
            case "gray":
                grayValue = (int) Math.max(0, Math.min(10, value));
                grayValue = (int) (grayValue * 25.5);
                return new Color(grayValue, grayValue, grayValue, 255);

            case "rgb":
                if (value <= 3) {
                    int red = (int) (value / 3 * 255);
                    return new Color(red, 0, 0, 255);
                } else if (value <= 6) {
                    int green = (int) ((value - 3) / 3 * 255);
                    return new Color(255 - green, green, 0, 255);
                } else {
                    int blue = (int) ((value - 6) / 4 * 255);
                    return new Color(0, 255 - blue, blue, 255);
                }
            case "dangerLevel":
                if (value <= 1) {
                    // Red: Extreme risk
                    return new Color(212, 48, 48, 255);//212, 48, 48
                } else if (value <= 3.4) {
                    // Yellow: High risk
                    return new Color(230, 141, 26, 255);
                } else if (value <= 6.7) {
                    // Orange: Medium risk
                    return new Color(230, 195, 0, 220);//255, 195, 0
                } else {
                    // Blue: Low risk
                    return new Color(42, 130, 228, 255);//42, 130, 228
                }
            case "redGradient":
                int redIntensity = (int) Math.max(0, Math.min(10, value));
                redIntensity = (int) (redIntensity * 25.5);
                return new Color(redIntensity, 0, 0, 255);

            default:
                grayValue = (int) Math.max(0, Math.min(10, value));
                grayValue = (int) (grayValue * 25.5);
                return new Color(grayValue, grayValue, grayValue, 255);
        }
    }
    /**
     * 冰川泥石流易发性预测模型：调用 Python 推理脚本，返回 GeoJSON。
     * <p>
     * 说明：推理脚本的输出 shapefile 路径固定（waternet_results1.shp，先删后写），
     * 因此这里必须串行执行，避免多个请求同时读写同一份输出文件。
     */
    private static final Object GBM_INFERENCE_LOCK = new Object();

    @PostMapping("/GBM")
    public ResponseEntity<?> runInference(@RequestBody Map<String, Object> body) {
        try {
            @SuppressWarnings("unchecked")
            List<Map<String, Object>> files = (List<Map<String, Object>>) body.get("files");
            @SuppressWarnings("unchecked")
            Map<String, Object> form = body.get("form") instanceof Map
                    ? (Map<String, Object>) body.get("form")
                    : new HashMap<>();
            String jsonStr = OBJECT_MAPPER.writeValueAsString(form);

            if (files == null || files.isEmpty()) {
                return ResponseEntity.badRequest().body("Missing 'files'");
            }

            // shp / dbf / shx / prj 一起上传时，以 .shp 作为入口；同名附属文件由脚本按同名规则读取
            Map<String, Object> shpEntry = null;
            for (Map<String, Object> f : files) {
                Object p = f == null ? null : f.get("savedPath");
                if (p != null && p.toString().toLowerCase().endsWith(".shp")) {
                    shpEntry = f;
                    break;
                }
            }
            if (shpEntry == null) {
                shpEntry = files.get(0);
            }

            String firstPath = shpEntry == null ? null : (String) shpEntry.get("savedPath");
            if (firstPath == null || firstPath.trim().isEmpty()) {
                return ResponseEntity.badRequest().body("Invalid file path");
            }
            File firstFile = new File(firstPath);
            String folder = firstFile.getParent();
            String shpfile = firstFile.getName();

            synchronized (GBM_INFERENCE_LOCK) {
                ProcessResult pr = runProcess(
                        Arrays.asList(pythonExe, inferenceScript, shpfile, jsonStr),
                        null, processTimeoutSeconds, "[Python] ", StandardCharsets.UTF_8);

                String outputShpPath = extractSentinel(pr.output, "OUTPUT_PATH=");
                // 推理脚本内部异常时仍可能以 0 退出，因此以「是否拿到输出路径」为准
                if (pr.exitCode != 0 || outputShpPath.isEmpty()) {
                    return ResponseEntity.internalServerError()
                            .body("推理失败：" + tailOf(pr.output, 800));
                }

                File shpFile = new File(outputShpPath);
                if (!shpFile.exists()) {
                    return ResponseEntity.internalServerError()
                            .body("推理输出文件不存在：" + outputShpPath);
                }

                //  Shapefile to GeoJSON
                System.setProperty("org.geotools.shapefile.charset", "GBK");
                ShapefileDataStore store = new ShapefileDataStore(shpFile.toURI().toURL());
                store.setCharset(Charset.forName("GBK"));
                SimpleFeatureSource featureSource = store.getFeatureSource();
                SimpleFeatureCollection collection = featureSource.getFeatures();

                CoordinateReferenceSystem sourceCRS = featureSource.getSchema().getCoordinateReferenceSystem();
                if (sourceCRS == null) {
                    sourceCRS = CRS.decode("EPSG:32646", true);
                }
                CoordinateReferenceSystem targetCRS = CRS.decode("EPSG:4326", true);
                if (!CRS.equalsIgnoreMetadata(sourceCRS, targetCRS)) {
                    collection = new ReprojectingFeatureCollection(collection, targetCRS);
                }

                FeatureJSON fjson = new FeatureJSON();
                ByteArrayOutputStream os = new ByteArrayOutputStream();
                fjson.writeFeatureCollection(collection, os);
                String geojson = os.toString();

                Map<String, Object> resp = new HashMap<>();
                resp.put("status", "ok");
                resp.put("geojson", geojson);
                resp.put("folder", folder);
                String breaksJson = extractSentinel(pr.output, "BREAKS_JSON=");
                if (!breaksJson.isEmpty()) {
                    resp.put("breaks", OBJECT_MAPPER.readValue(breaksJson, new TypeReference<List<Double>>() {}));
                }
                return ResponseEntity.ok(resp);
            }

        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("Error: " + e.getMessage());
        }
    }


    @PostMapping("/gbm_single")
    public ResponseEntity<?> predictSingleBasin(@RequestBody Map<String, Object> body) {
        try {
            if (!(body.get("features") instanceof Map)) {
                return ResponseEntity.badRequest().body("缺少单流域特征参数");
            }
            String payload = "base64:" + Base64.getEncoder().encodeToString(OBJECT_MAPPER.writeValueAsBytes(body));
            synchronized (GBM_INFERENCE_LOCK) {
                ProcessResult pr = runProcess(
                        Arrays.asList(pythonExe, gbmSingleScript, payload),
                        null, processTimeoutSeconds, "[GBM-single] ", StandardCharsets.UTF_8);
                String json = extractSentinel(pr.output, "SINGLE_RESULT_JSON=");
                if (pr.exitCode != 0 || json.isEmpty()) {
                    return ResponseEntity.internalServerError()
                            .body("单流域推理失败：" + tailOf(pr.output, 800));
                }
                return ResponseEntity.ok(OBJECT_MAPPER.readValue(
                        json, new TypeReference<Map<String, Object>>() {}));
            }
        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("Error: " + e.getMessage());
        }
    }
    @PostMapping(value = "/gully_damming", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<?> runGullyDamming(
            @RequestParam("files") MultipartFile[] files,
            @RequestParam(value = "cfThreshold", defaultValue = "-8.572") double cfThreshold,
            @RequestParam(value = "gammaB", defaultValue = "2.1") double gammaB,
            @RequestParam(value = "gammaM", defaultValue = "1.0") double gammaM,
            @RequestParam(value = "basinALevels", required = false) String basinALevelsJson) {
        try {
            Map<String, String> basinALevels = new HashMap<>();
            if (basinALevelsJson != null && !basinALevelsJson.trim().isEmpty()) {
                basinALevels = OBJECT_MAPPER.readValue(
                        basinALevelsJson, new TypeReference<Map<String, String>>() {});
            }
            Map<String, Object> result = gullyDammingService.run(
                    files, cfThreshold, gammaB, gammaM, basinALevels, new File(projectRoot));
            return ResponseEntity.ok(result);
        } catch (IllegalArgumentException e) {
            Map<String, Object> error = new LinkedHashMap<>();
            error.put("status", "error");
            error.put("message", e.getMessage());
            return ResponseEntity.badRequest().body(error);
        } catch (Exception e) {
            e.printStackTrace();
            Map<String, Object> error = new LinkedHashMap<>();
            error.put("status", "error");
            error.put("message", "沟谷堵江计算失败：" + e.getMessage());
            return ResponseEntity.internalServerError().body(error);
        }
    }
    @PostMapping("/seismic")
    public ResponseEntity<?> processSeismic(@RequestBody Map<String, Object> body) {
        try {
            @SuppressWarnings("unchecked")
            Map<String, String> fileInfo = (Map<String, String>) body.get("file");
            if (fileInfo == null || fileInfo.get("savedPath") == null) {
                return ResponseEntity.badRequest().body("Missing 'file.savedPath'");
            }
            String excelPath = fileInfo.get("savedPath");
            File excelFile = new File(excelPath);
            if (!excelFile.exists()) {
                return ResponseEntity.badRequest().body("Excel file not found: " + excelPath);
            }

            @SuppressWarnings("unchecked")
            Map<String, Object> params = (Map<String, Object>) body.get("params");
            if (params == null) {
                params = new HashMap<>();
            }

            double threshold = params.containsKey("threshold") ? Double.parseDouble(params.get("threshold").toString()) : 2.5;
            int short_window = params.containsKey("short_window") ? Integer.parseInt(params.get("short_window").toString()) : 30;
            int long_window = params.containsKey("long_window") ? Integer.parseInt(params.get("long_window").toString()) : 240;
            int segment_duration = params.containsKey("segment_duration") ? Integer.parseInt(params.get("segment_duration").toString()) : 10;
            int total_duration = params.containsKey("total_duration") ? Integer.parseInt(params.get("total_duration").toString()) : 60;
            int sampling_rate = params.containsKey("sampling_rate") ? Integer.parseInt(params.get("sampling_rate").toString()) : 100;

            String pythonSeismicScript = projectRoot + "/suanfa/seismic/seismic.py";
            ProcessResult pr = runProcess(
                    Arrays.asList(pythonExe, pythonSeismicScript, excelPath,
                            String.valueOf(threshold),
                            String.valueOf(short_window),
                            String.valueOf(long_window),
                            String.valueOf(segment_duration),
                            String.valueOf(total_duration),
                            String.valueOf(sampling_rate)),
                    null, processTimeoutSeconds, "[Python] ", StandardCharsets.UTF_8);
            if (pr.exitCode != 0) {
                // 带上 Python 侧日志尾部，便于定位（此前只有一句 Python script failed）
                return ResponseEntity.internalServerError()
                        .body("Python script failed: " + tail(pr.output, 800));
            }

            String outputJson = extractSentinel(pr.output, "RESULT_JSON=");
            // echarts 数据优先从文件读取（脚本会输出 echarts_file=...），
            // 兼容旧脚本直接把整段 JSON 打到 stdout 的 echarts= 写法
            String echarts_data = "";
            String echartsFile = extractSentinel(pr.output, "echarts_file=");
            if (!echartsFile.isEmpty()) {
                try {
                    File ef = new File(echartsFile.trim());
                    echarts_data = new String(Files.readAllBytes(ef.toPath()), StandardCharsets.UTF_8);
                    ef.delete(); // 读取后清理临时文件
                } catch (Exception e) {
                    System.err.println("[seismic] 读取 echarts 文件失败: " + e.getMessage());
                }
            }
            if (echarts_data.isEmpty()) {
                echarts_data = extractSentinel(pr.output, "echarts=");
            }
            if (outputJson.isEmpty()) {
                return ResponseEntity.internalServerError()
                        .body("No result from Python: " + tail(pr.output, 800));
            }

            boolean detected = outputJson.contains("\"detected\": true");
            Map<String, Object> resp = new HashMap<>();
            resp.put("detected", detected);
            resp.put("echarts_data", echarts_data);
            return ResponseEntity.ok(resp);

        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("Error: " + e.getMessage());
        }
    }    @PostMapping("/SDP_Start")
    public ResponseEntity<?> processSDPStart(@RequestBody Map<String, Object> body) {
        String pythonScript = projectRoot + "/suanfa/SDP_Start/python/run.py";
        String convertScript = projectRoot + "/suanfa/SDP_Start/python/tif_to_json.py";

        String rainPath = body.containsKey("rain_path") ? body.get("rain_path").toString() : projectRoot + "/suanfa/SDP_Start/rainfall_tif";
        String tempPath = body.containsKey("temp_path") ? body.get("temp_path").toString() : projectRoot + "/suanfa/SDP_Start/tem_tif";
        double iceContent = body.containsKey("ice_content") ? Double.parseDouble(body.get("ice_content").toString()) : 0.2;
        double zmaxBoost = body.containsKey("zmax_boost") ? Double.parseDouble(body.get("zmax_boost").toString()) : 0.0;
        String tempPattern = body.containsKey("temp_pattern") ? body.get("temp_pattern").toString() : "temp_%d.tif";
        String sdpName = str(body, "name");
        if (sdpName.length() > 60) {
            sdpName = sdpName.substring(0, 60);
        }

        // 每次运行独立目录，完整保留历史结果
        String runId = newSdpRunId();
        File outputDir = new File(sdpResultsRootDir(), runId);
        try {
            Files.createDirectories(outputDir.toPath());
        } catch (IOException e) {
            return ResponseEntity.internalServerError().body("创建 SDP 结果目录失败: " + e.getMessage());
        }

        try {
            ProcessResult pr = runProcess(
                    Arrays.asList(pythonExe, pythonScript,
                            "--rain_path", rainPath,
                            "--temp_path", tempPath,
                            "--output_dir", outputDir.getAbsolutePath(),
                            "--ice_content", String.valueOf(iceContent),
                            "--temp_pattern", tempPattern,
                            "--zmax_boost", String.valueOf(zmaxBoost)),
                    new File(projectRoot), processTimeoutSeconds, "SDP Python: ", Charset.forName("GBK"));
            if (pr.exitCode != 0) {
                return ResponseEntity.internalServerError().body("run.py 执行失败，退出码：" + pr.exitCode);
            }

            String tifPath = pickSdpZmaxFile(outputDir);
            if (tifPath == null) {
                return ResponseEntity.internalServerError().body("未找到 ZMAX 结果栅格: " + outputDir.getAbsolutePath());
            }

            // 单次进程转换最终 tif（tif_to_json.py 内部统一转为 WGS84 边界 + PNG 预览）
            List<String> cmd = new ArrayList<>();
            cmd.add(pythonExe);
            cmd.add(convertScript);
            cmd.add(tifPath);
            ProcessResult pr2 = runProcess(cmd, new File(projectRoot), processTimeoutSeconds, "Convert: ", StandardCharsets.UTF_8);
            if (pr2.exitCode != 0) {
                return ResponseEntity.internalServerError().body("tif_to_json.py 执行失败");
            }
            String jsonResult = extractSentinel(pr2.output, "RESULT_JSON=");
            if (jsonResult.isEmpty()) {
                return ResponseEntity.internalServerError().body("tif_to_json.py 未返回结果");
            }
            List<Map<String, Object>> rawFrames = parseFrameList(jsonResult);
            if (rawFrames.isEmpty()) {
                return ResponseEntity.internalServerError().body("tif_to_json.py 未返回有效帧");
            }

            Map<String, Object> rawFrame = rawFrames.get(rawFrames.size() - 1);
            Map<String, Object> frame = buildFrame(rawFrame);
            frame.put("runId", runId);
            frame.put("name", sdpName);

            // 落盘元数据：供 SDP 历史列表与动力学模型串联使用
            writeSdpResultMeta(runId, outputDir, sdpName, frame, rawFrame, tifPath, body);
            return ResponseEntity.ok(frame);

        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("Error: " + e.getMessage());
        }
    }


    @PostMapping("/avainit")
    public ResponseEntity<?> runAvainit(@RequestBody Map<String, Object> body) {
        return runAvainitScript("bedding.py", Arrays.asList(
                strOr(body, "melt_duration", "240"), strOr(body, "slope_angle", "60"),
                strOr(body, "slide_angle", "15"), strOr(body, "ice_thickness", "4"),
                strOr(body, "fissure_height", "10"), strOr(body, "slide_length", "20"),
                strOr(body, "cohesion", "15"), strOr(body, "friction_angle", "20"),
                strOr(body, "rock_density", "20"), strOr(body, "permeability", "0.0001"),
                strOr(body, "rock_bridge_length", "0"),
                strOr(body, "plane_normal_depth", "1")));
    }

    @PostMapping("/bedding_inverse")
    public ResponseEntity<?> runBeddingInverse(@RequestBody Map<String, Object> body) {
        return runAvainitScript("bedding_inverse.py", Arrays.asList(
                strOr(body, "melt_duration", "240"), strOr(body, "slope_angle", "30"),
                strOr(body, "inverse_angle", "70"), strOr(body, "ice_thickness", "5"),
                strOr(body, "slope_height", "10"), strOr(body, "bedding_space", "20"),
                strOr(body, "fracture_tensile_strength", strOr(body, "friction_angle", "20")),
                strOr(body, "rock_tensile_strength", strOr(body, "cohesion", "15")),
                strOr(body, "rock_density", "20"), strOr(body, "permeability", "0.0001"),
                strOr(body, "rock_bridge_length", "0"),
                strOr(body, "plane_normal_depth", "1")));
    }

    @PostMapping("/bedding_wedge")
    public ResponseEntity<?> runBeddingWedge(@RequestBody Map<String, Object> body) {
        return runAvainitScript("bedding_wedget.py", Arrays.asList(
                strOr(body, "melt_duration", "240"), strOr(body, "slope_angle", "55"),
                strOr(body, "normal_vector", "1,1,1"), strOr(body, "ice_thickness", "5"),
                strOr(body, "square", "200"), strOr(body, "slope_height", "10"),
                strOr(body, "fracture", "0.5"), strOr(body, "cohesion", "15"),
                strOr(body, "friction_angle", "20"), strOr(body, "rock_density", "20"),
                strOr(body, "permeability", "0.0001"),
                strOr(body, "rock_bridge_length", "0")));
    }
    private String str(Map<String, Object> body, String key) {
        Object v = body.get(key);
        return v == null ? "" : v.toString();
    }

    /** 统一调用冰岩崩启动模型 Python 脚本，解析 stdout 的 RESULT_JSON 并回传。 */
    private ResponseEntity<?> runAvainitScript(String scriptName, List<String> args) {
        try {
            String scriptPath = projectRoot + "/suanfa/avainit/" + scriptName;
            List<String> cmd = new ArrayList<>();
            cmd.add(pythonExe);
            cmd.add(scriptPath);
            cmd.addAll(args);
            ProcessResult pr = runProcess(cmd, new File(projectRoot), processTimeoutSeconds, "[avainit] ", StandardCharsets.UTF_8);
            if (pr.exitCode != 0) {
                return ResponseEntity.internalServerError().body("脚本执行失败，退出码：" + pr.exitCode);
            }
            String jsonResult = extractSentinel(pr.output, "RESULT_JSON=");
            if (jsonResult.isEmpty()) {
                return ResponseEntity.internalServerError().body("脚本未返回结果");
            }
            Map<String, Object> result = OBJECT_MAPPER.readValue(jsonResult, new TypeReference<Map<String, Object>>() {});
            if (result != null && result.containsKey("error")) {
                return ResponseEntity.badRequest().body(String.valueOf(result.get("error")));
            }
            return ResponseEntity.ok(result);
        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("Error: " + e.getMessage());
        }
    }

    // ===================================================================== //
    // ==================== 溃决洪水计算模型（静态示例帧渲染） ====================

    @PostMapping(value = "/kuijue_start", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<?> runKuijue(
            @RequestParam(value = "breach_lon", required = false) String breachLonText,
            @RequestParam(value = "breach_lat", required = false) String breachLatText,
            @RequestParam(value = "total_volume", required = false) String totalVolumeText,
            @RequestParam(value = "initial_depth", required = false) String initialDepthText,
            @RequestParam(value = "manning", required = false) String manningText,
            @RequestParam(value = "grid_resolution", required = false) String gridResolutionText,
            @RequestParam(value = "duration", required = false) String durationText,
            @RequestParam(value = "dem", required = false) MultipartFile dem) {
        try {
            if (dem == null || dem.isEmpty()) {
                return ResponseEntity.badRequest().body("请上传地形高程数据 DEM（.tif/.tiff）");
            }
            String demName = dem.getOriginalFilename() == null ? "" : dem.getOriginalFilename().toLowerCase(Locale.ROOT);
            if (!(demName.endsWith(".tif") || demName.endsWith(".tiff"))) {
                return ResponseEntity.badRequest().body("DEM 仅支持 .tif / .tiff 文件");
            }

            double breachLon = numOr(breachLonText, Double.NaN);
            double breachLat = numOr(breachLatText, Double.NaN);
            if (!Double.isFinite(breachLon) || !Double.isFinite(breachLat)) {
                return ResponseEntity.badRequest().body("请在地图上选取溃口位置");
            }
            double totalVolume = numOr(totalVolumeText, Double.NaN);
            double initialDepth = numOr(initialDepthText, 0.0);
            double manning = numOr(manningText, 0.035);
            double gridResolution = numOr(gridResolutionText, 10.0);
            double duration = numOr(durationText, 3600.0);
            if (!(totalVolume > 0)) return ResponseEntity.badRequest().body("溃决洪水总水量必须大于 0");
            if (initialDepth < 0) return ResponseEntity.badRequest().body("初始水深不能小于 0");
            if (!(manning > 0)) return ResponseEntity.badRequest().body("曼宁糙率系数必须大于 0");
            if (!(gridResolution > 0)) return ResponseEntity.badRequest().body("计算网格分辨率必须大于 0");
            if (!(duration > 0)) return ResponseEntity.badRequest().body("模拟总时长必须大于 0");

            File dir = new File(projectRoot, "suanfa/kuijue");
            File metaFile = new File(dir, "frames_meta.json");
            if (!metaFile.isFile()) {
                return ResponseEntity.internalServerError().body("溃决洪水示例帧元数据不存在");
            }
            Map<String, Object> frameMeta = OBJECT_MAPPER.readValue(
                    metaFile, new TypeReference<Map<String, Object>>() {});
            List<String> frameFiles = new ArrayList<>();
            Object rawFiles = frameMeta.get("frameFiles");
            if (rawFiles instanceof List) {
                for (Object value : (List<?>) rawFiles) {
                    String name = value == null ? "" : String.valueOf(value);
                    if (!name.matches("Depth\\d+\\.txt")) {
                        return ResponseEntity.internalServerError().body("溃决洪水帧文件名不合法: " + name);
                    }
                    if (!new File(dir, name).isFile()) {
                        return ResponseEntity.internalServerError().body("溃决洪水帧文件缺失: " + name);
                    }
                    frameFiles.add(name);
                }
            }
            if (frameFiles.isEmpty()) {
                return ResponseEntity.internalServerError().body("溃决洪水示例帧为空");
            }

            double west = numOr(frameMeta.get("xllcorner"), Double.NaN);
            double south = numOr(frameMeta.get("yllcorner"), Double.NaN);
            double cellsize = numOr(frameMeta.get("cellsize"), Double.NaN);
            double ncols = numOr(frameMeta.get("ncols"), Double.NaN);
            double nrows = numOr(frameMeta.get("nrows"), Double.NaN);
            if (!Double.isFinite(west) || !Double.isFinite(south)
                    || !(cellsize > 0) || !(ncols > 0) || !(nrows > 0)) {
                return ResponseEntity.internalServerError().body("溃决洪水示例帧网格信息不完整");
            }
            double offsetEast = numOr(frameMeta.get("offsetEastM"), 0.0);
            double offsetNorth = numOr(frameMeta.get("offsetNorthM"), 0.0);
            west += offsetEast;
            south += offsetNorth;
            double east = west + ncols * cellsize;
            double north = south + nrows * cellsize;
            String sourceCrs = strOr(frameMeta, "crs", "EPSG:32646");

            CoordinateReferenceSystem utm = CRS.decode(sourceCrs, true);
            CoordinateReferenceSystem wgs = CRS.decode("EPSG:4326", true);
            MathTransform toWgs = CRS.findMathTransform(utm, wgs, true);
            double[][] corners = {
                    {west, south}, {west, north}, {east, south}, {east, north}
            };
            double minLon = Double.POSITIVE_INFINITY;
            double minLat = Double.POSITIVE_INFINITY;
            double maxLon = Double.NEGATIVE_INFINITY;
            double maxLat = Double.NEGATIVE_INFINITY;
            for (double[] corner : corners) {
                double[] dst = new double[2];
                toWgs.transform(corner, 0, dst, 0, 1);
                minLon = Math.min(minLon, dst[0]);
                minLat = Math.min(minLat, dst[1]);
                maxLon = Math.max(maxLon, dst[0]);
                maxLat = Math.max(maxLat, dst[1]);
            }

            File terrainInput = new File(dir, "terrain_input.tif");
            try (InputStream input = dem.getInputStream()) {
                Files.copy(input, terrainInput.toPath(), StandardCopyOption.REPLACE_EXISTING);
            }
            File terrainAsc = new File(dir, "terrain.asc");
            ProcessResult terrainRun = runProcess(
                    Arrays.asList(pythonExe, kuijueTerrainScript,
                            "--dem", terrainInput.getAbsolutePath(),
                            "--frames-meta", metaFile.getAbsolutePath(),
                            "--output", terrainAsc.getAbsolutePath()),
                    new File(projectRoot), processTimeoutSeconds, "[kuijue-terrain] ", StandardCharsets.UTF_8);
            String terrainJson = extractSentinel(terrainRun.output, "TERRAIN_JSON=");
            if (terrainRun.exitCode != 0 || terrainJson.isEmpty() || !terrainAsc.isFile()) {
                return ResponseEntity.internalServerError().body(
                        "溃决洪水地形栅格准备失败：" + tailOf(terrainRun.output, 800));
            }
            Map<String, Object> terrainInfo = OBJECT_MAPPER.readValue(
                    terrainJson, new TypeReference<Map<String, Object>>() {});
            double terrainMin = numOr(terrainInfo.get("terrainMin"), Double.NaN);
            double terrainMax = numOr(terrainInfo.get("terrainMax"), Double.NaN);
            if (!Double.isFinite(terrainMin) || !Double.isFinite(terrainMax)) {
                return ResponseEntity.internalServerError().body("溃决洪水地形高程范围计算失败");
            }
            Map<String, Object> params = new LinkedHashMap<>();
            params.put("demName", dem.getOriginalFilename());
            params.put("demSize", dem.getSize());
            params.put("breachLon", breachLon);
            params.put("breachLat", breachLat);
            params.put("totalVolume", totalVolume);
            params.put("initialDepth", initialDepth);
            params.put("manning", manning);
            params.put("gridResolution", gridResolution);
            params.put("duration", duration);

            Map<String, Object> meta = new LinkedHashMap<>();
            meta.put("model", "kuijue");
            meta.put("field", "water");
            meta.put("sourceCrs", sourceCrs);
            meta.put("ncols", (int) ncols);
            meta.put("nrows", (int) nrows);
            meta.put("cellsize", cellsize);
            meta.put("xllcorner", west);
            meta.put("yllcorner", south);
            meta.put("offsetEastM", offsetEast);
            meta.put("offsetNorthM", offsetNorth);
            meta.put("globalMax", numOr(frameMeta.get("globalMax"), 1.0));
            meta.put("terrainMin", terrainMin);
            meta.put("terrainMax", terrainMax);
            meta.put("terrainFile", "terrain.asc");
            meta.put("volumeMin", terrainMin);
            meta.put("volumeMax", terrainMax + numOr(frameMeta.get("globalMax"), 1.0));
            meta.put("centerLon", (minLon + maxLon) / 2.0);
            meta.put("centerLat", (minLat + maxLat) / 2.0);
            meta.put("frameLabels", frameMeta.get("frameTimes"));
            meta.put("staticDemo", true);

            Map<String, Object> response = new LinkedHashMap<>();
            response.put("status", "ok");
            response.put("model", "kuijue");
            response.put("params", params);
            response.put("ascBase", "/testapi/admin/user/kuijue_frames");
            response.put("terrainAsc", "/testapi/admin/user/kuijue_frames/terrain.asc");
            response.put("frameFiles", frameFiles);
            response.put("frameCount", frameFiles.size());
            response.put("bbox", Arrays.asList(minLon, minLat, maxLon, maxLat));
            response.put("meta", meta);
            return ResponseEntity.ok(response);
        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("溃决洪水模型启动失败: " + e.getMessage());
        }
    }

    @GetMapping("/kuijue_frames/{fileName:.+}")
    public ResponseEntity<?> getKuijueFrame(@PathVariable String fileName) {
        if (fileName == null || !fileName.matches("(Depth\\d+\\.txt|terrain\\.asc)")) {
            return ResponseEntity.badRequest().body("非法帧文件名");
        }
        try {
            File dir = new File(projectRoot, "suanfa/kuijue").getCanonicalFile();
            File file = new File(dir, fileName).getCanonicalFile();
            if (!file.getPath().startsWith(dir.getPath() + File.separator) || !file.isFile()) {
                return ResponseEntity.notFound().build();
            }
            return ResponseEntity.ok()
                    .contentType(MediaType.TEXT_PLAIN)
                    .contentLength(file.length())
                    .body(new FileSystemResource(file));
        } catch (Exception e) {
            return ResponseEntity.internalServerError().body("读取溃决洪水帧失败: " + e.getMessage());
        }
    }
    // 冰岩崩动力学模型（Pro）：调用 suanfa/Pro/python_port 数值内核
    // ===================================================================== //

    /** jobId -> 任务状态，供 /pro_start_status 轮询 */
    private static final java.util.concurrent.ConcurrentHashMap<String, Map<String, Object>> proJobs =
            new java.util.concurrent.ConcurrentHashMap<>();

    /** Pro 任务根目录（默认 <projectRoot>/suanfa/Pro/jobs）。 */
    private File proJobsRootDir() {
        String root = (proJobsRoot == null || proJobsRoot.trim().isEmpty())
                ? projectRoot + "/suanfa/Pro/jobs"
                : proJobsRoot.trim();
        return new File(root);
    }

    /** Pro 数值内核包装脚本路径（默认 <projectRoot>/suanfa/Pro/run_pro.py）。 */
    private String proScriptPath() {
        return (proScript == null || proScript.trim().isEmpty())
                ? projectRoot + "/suanfa/Pro/run_pro.py"
                : proScript.trim();
    }

    /**
     * Pro 输入数据目录：请求传入优先，其次取配置，都缺省时用
     * suanfa/Pro/user1/task；必须位于 projectRoot 之下，避免任意路径读取。
     */
    private File resolveProInputDir(String requested) {
        String raw = (requested == null || requested.trim().isEmpty()) ? proDefaultInputDir : requested;
        if (raw == null || raw.trim().isEmpty()) {
            raw = "suanfa/Pro/user1/task";
        }
        raw = raw.trim();
        File base = new File(projectRoot).getAbsoluteFile();
        File dir = new File(raw);
        if (!dir.isAbsolute()) {
            dir = new File(base, raw);
        }
        dir = dir.getAbsoluteFile();
        String basePath = base.getPath();
        String dirPath = dir.getPath();
        if (!dirPath.equals(basePath) && !dirPath.startsWith(basePath + File.separator)) {
            throw new IllegalArgumentException("\u8f93\u5165\u76ee\u5f55\u5fc5\u987b\u4f4d\u4e8e\u9879\u76ee\u6839\u76ee\u5f55\u5185: " + raw);
        }
        if (!dir.isDirectory()) {
            throw new IllegalArgumentException("\u8f93\u5165\u76ee\u5f55\u4e0d\u5b58\u5728: " + dir.getAbsolutePath());
        }
        return dir;
    }

    /** Pro 模型输入允许的扩展名：tif/tiff 走 GDAL，asc/txt 走 ESRI ASCII 头部。 */
    private static final List<String> PRO_INPUT_EXTS = Arrays.asList("tif", "tiff", "asc", "txt");

    /** 取上传文件名的扩展名；不在白名单内时按 tif 处理。 */
    private static String proInputExt(String originalName) {
        if (originalName != null) {
            int dot = originalName.lastIndexOf('.');
            if (dot >= 0 && dot < originalName.length() - 1) {
                String ext = originalName.substring(dot + 1).toLowerCase(Locale.ROOT);
                if (PRO_INPUT_EXTS.contains(ext)) {
                    return ext;
                }
            }
        }
        return "tif";
    }

    /** 上传落盘文件名：保留原扩展名，形如 zb.txt / hw.asc / zl.tif。 */
    private static String proInputFileName(String key, String originalName) {
        return key + "." + proInputExt(originalName);
    }

    /** 删除同名的其它扩展名残留，避免重复上传时新旧格式同时存在。 */
    private static void removeOtherProInputs(File inputDir, String key, String keepName) {
        for (String ext : PRO_INPUT_EXTS) {
            File stale = new File(inputDir, key + "." + ext);
            if (!stale.getName().equals(keepName) && stale.isFile() && !stale.delete()) {
                System.err.println("[pro_upload] 旧输入清理失败: " + stale.getAbsolutePath());
            }
        }
    }

    /** 是否已上传 zb/zl/hw 三幅输入（tif/tiff/asc/txt 任一格式）到 <jobDir>/inputs。 */
    private static boolean hasUploadedProInputs(File inputDir) {
        if (inputDir == null || !inputDir.isDirectory()) {
            return false;
        }
        for (String key : Arrays.asList("zb", "zl", "hw")) {
            boolean found = false;
            for (String ext : PRO_INPUT_EXTS) {
                File f = new File(inputDir, key + "." + ext);
                if (f.isFile() && f.length() > 0) {
                    found = true;
                    break;
                }
            }
            if (!found) {
                return false;
            }
        }
        return true;
    }

    private static String proFrameName(String prefix, int index) {
        return String.format(Locale.ROOT, "%s_hflow%04d.asc", prefix, index);
    }

    private static double numOf(Map<String, Object> map, String key, double fallback) {
        Object v = map == null ? null : map.get(key);
        if (v == null) {
            return fallback;
        }
        try {
            return Double.parseDouble(String.valueOf(v).trim());
        } catch (NumberFormatException e) {
            return fallback;
        }
    }

    /** 先查 params，再查 body 顶层的可选数值；用于无头部 txt 的网格中心经纬度锚点。 */
    private static Double optNum(Map<String, Object> map, String key, Map<String, Object> fallbackMap) {
        Object v = map == null ? null : map.get(key);
        if (v == null && fallbackMap != null) {
            v = fallbackMap.get(key);
        }
        if (v == null) {
            return null;
        }
        try {
            return Double.parseDouble(String.valueOf(v).trim());
        } catch (NumberFormatException e) {
            return null;
        }
    }

    /** 依据文件名猜测输入栅格类型：zb(灾前地形) / zl(灾后地形) / hw(初始水深)。 */
    private static String classifyProInput(String name) {
        if (name == null) {
            return null;
        }
        String n = name.toLowerCase(Locale.ROOT);
        if (n.contains("zl") || n.contains("post") || n.contains("\u540e")) {
            return "zl";
        }
        if (n.contains("hw") || n.contains("water") || n.contains("\u6c34\u6df1")) {
            return "hw";
        }
        if (n.contains("zb") || n.contains("elev") || n.contains("dem")) {
            return "zb";
        }
        return null;
    }

    /**
     * 上传 Pro 模型的三幅输入栅格（灾前地形 / 灾后地形 / 初始水深），并立即探测网格信息。
     * 支持命名部件 zb/zl/hw，也支持 files[] 按文件名自动识别。
     * 输入格式支持 GeoTIFF（tif/tiff）与带 ESRI ASCII 头部的文本（asc/txt），落盘时保留原扩展名。
     */
    @PostMapping("/pro_upload")
    public ResponseEntity<?> uploadProInputs(
            @RequestParam(value = "zb", required = false) MultipartFile zb,
            @RequestParam(value = "zl", required = false) MultipartFile zl,
            @RequestParam(value = "hw", required = false) MultipartFile hw,
            @RequestParam(value = "files", required = false) MultipartFile[] files,
            @RequestParam(value = "jobId", required = false) String requestedJobId,
            @RequestParam(value = "sourceCrs", required = false) String sourceCrs,
            @RequestParam(value = "anchorLon", required = false) String anchorLon,
            @RequestParam(value = "anchorLat", required = false) String anchorLat) {
        try {
            String jobId = (requestedJobId == null || requestedJobId.trim().isEmpty())
                    ? "pro_" + System.currentTimeMillis() + "_"
                        + UUID.randomUUID().toString().replace("-", "").substring(0, 8)
                    : requireAvaflowJobId(requestedJobId);
            File jobDir = new File(proJobsRootDir(), jobId);
            File inputDir = new File(jobDir, "inputs");
            Files.createDirectories(inputDir.toPath());

            Map<String, MultipartFile> picked = new LinkedHashMap<>();
            if (zb != null && !zb.isEmpty()) {
                picked.put("zb", zb);
            }
            if (zl != null && !zl.isEmpty()) {
                picked.put("zl", zl);
            }
            if (hw != null && !hw.isEmpty()) {
                picked.put("hw", hw);
            }
            if (files != null) {
                for (MultipartFile f : files) {
                    if (f == null || f.isEmpty()) {
                        continue;
                    }
                    String key = classifyProInput(f.getOriginalFilename());
                    if (key != null) {
                        picked.putIfAbsent(key, f);
                    }
                }
                // 文件名无法识别时按 zb / zl / hw 顺序补齐空位
                for (MultipartFile f : files) {
                    if (f == null || f.isEmpty()) {
                        continue;
                    }
                    for (String key : Arrays.asList("zb", "zl", "hw")) {
                        if (!picked.containsKey(key)) {
                            picked.put(key, f);
                            break;
                        }
                    }
                }
            }
            // 动力学模型输入统一限定为 ESRI ASCII（.asc / .txt）
            for (Map.Entry<String, MultipartFile> e : picked.entrySet()) {
                String original = e.getValue().getOriginalFilename();
                String lower = original == null ? "" : original.toLowerCase(Locale.ROOT);
                if (!lower.endsWith(".asc") && !lower.endsWith(".txt")) {
                    return ResponseEntity.badRequest()
                            .body("仅支持 .asc / .txt 输入格式: " + original);
                }
            }
            for (String key : Arrays.asList("zb", "zl", "hw")) {
                if (!picked.containsKey(key)) {
                    return ResponseEntity.badRequest().body("\u7f3a\u5c11\u8f93\u5165\u6587\u4ef6: " + key);
                }
            }

            Map<String, String> savedInputs = new LinkedHashMap<>();
            for (Map.Entry<String, MultipartFile> e : picked.entrySet()) {
                // 保留原始扩展名：txt/asc（ESRI ASCII）不再被强行改名成 .tif
                String fileName = proInputFileName(e.getKey(), e.getValue().getOriginalFilename());
                removeOtherProInputs(inputDir, e.getKey(), fileName);
                File target = new File(inputDir, fileName);
                e.getValue().transferTo(target);
                savedInputs.put(e.getKey(), fileName);
            }

            Map<String, Object> resp = new LinkedHashMap<>();
            resp.put("status", "ok");
            resp.put("jobId", jobId);
            resp.put("inputs", savedInputs);

            String probeCrs = (sourceCrs == null || sourceCrs.trim().isEmpty()) ? proSourceCrs : sourceCrs.trim();
            List<String> probeCmd = new ArrayList<>(Arrays.asList(
                    pythonExe, proScriptPath(), "--probe", "--job-dir", jobDir.getAbsolutePath(),
                    "--source-crs", probeCrs));
            if (anchorLon != null && !anchorLon.trim().isEmpty()
                    && anchorLat != null && !anchorLat.trim().isEmpty()) {
                probeCmd.add("--anchor-lon");
                probeCmd.add(anchorLon.trim());
                probeCmd.add("--anchor-lat");
                probeCmd.add(anchorLat.trim());
            }
            ProcessResult pr = runProcess(
                    probeCmd,
                    new File(projectRoot), 300, "[pro_probe] ", StandardCharsets.UTF_8);
            String probeJson = extractSentinel(pr.output, "PROBE_JSON=");
            if (probeJson.isEmpty()) {
                resp.put("status", "error");
                resp.put("message", "\u8f93\u5165\u6805\u683c\u63a2\u6d4b\u5931\u8d25: " + tail(pr.output, 500));
                return ResponseEntity.badRequest().body(resp);
            }
            Map<String, Object> probe = OBJECT_MAPPER.readValue(probeJson, new TypeReference<Map<String, Object>>() {
            });
            resp.put("probe", probe);
            if (!"ok".equals(String.valueOf(probe.get("status")))) {
                resp.put("status", "error");
                resp.put("message", String.valueOf(probe.get("message")));
                return ResponseEntity.badRequest().body(resp);
            }
            return ResponseEntity.ok(resp);
        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("\u4e0a\u4f20\u5931\u8d25: " + e.getMessage());
        }
    }

    /**
     * 启动 Pro 模型：后端调用 suanfa/Pro/run_pro.py（python_port 数值内核），
     * 结果直接写成 ASC 帧，前端复用 DebrisFlow 渲染 + 时间轴。
     */
    @PostMapping("/pro_start")
    public ResponseEntity<?> startProModel(@RequestBody Map<String, Object> body) {
        String requestedJobId = str(body, "jobId");
        final String jobId;
        if (requestedJobId == null || requestedJobId.trim().isEmpty()) {
            // 前端只回传参数时（无上传文件）由后端生成任务号
            jobId = "pro_" + System.currentTimeMillis() + "_"
                    + UUID.randomUUID().toString().replace("-", "").substring(0, 8);
        } else {
            try {
                jobId = requireAvaflowJobId(requestedJobId);
            } catch (IllegalArgumentException e) {
                return ResponseEntity.badRequest().body(e.getMessage());
            }
        }

        File jobDir = new File(proJobsRootDir(), jobId);
        try {
            Files.createDirectories(jobDir.toPath());
        } catch (IOException e) {
            return ResponseEntity.internalServerError()
                    .body("\u65e0\u6cd5\u521b\u5efa\u4efb\u52a1\u76ee\u5f55: " + e.getMessage());
        }

        // 输入来源：优先用上传到 <jobDir>/inputs 的输入文件（tif/tiff/asc/txt），
        // 否则用请求指定 / 配置默认的任务数据目录（zB/zL/hW.txt 等）
        final File inputDir;
        File uploadedInputs = new File(jobDir, "inputs");
        if (hasUploadedProInputs(uploadedInputs)) {
            inputDir = uploadedInputs;
        } else {
            try {
                inputDir = resolveProInputDir(str(body, "inputDir"));
            } catch (IllegalArgumentException e) {
                return ResponseEntity.badRequest().body(e.getMessage());
            }
        }
        String requestedCrs = str(body, "sourceCrs");
        final String inputSourceCrs = requestedCrs.isEmpty() ? proSourceCrs : requestedCrs;
        String requestedName = str(body, "name");
        final String simulationName = requestedName.length() > 60
                ? requestedName.substring(0, 60) : requestedName;

        @SuppressWarnings("unchecked")
        Map<String, Object> params = (body.get("params") instanceof Map)
                ? (Map<String, Object>) body.get("params")
                : Collections.<String, Object>emptyMap();

        final double bed = numOf(params, "bed", 0.2);
        final double nn = numOf(params, "nn", 0.0125);
        final double dx = Math.max(0.0, numOf(params, "dx", 0.0));
        final double dy = Math.max(0.0, numOf(params, "dy", 0.0));
        final double rous = numOf(params, "rous", 2700.0);
        final double rouf = numOf(params, "rouf", 1000.0);
        final double interval = Math.max(1e-6, numOf(params, "interval", 10.0));
        final double tmax = Math.max(1e-6, numOf(params, "tmax", 100.0));
        // 物源层厚度比例（0-1）：1.0 = 不削薄；<1 时把 zB-zL 按该比例削薄后再算
        final double depthScale = Math.min(1.0, Math.max(0.0, numOf(params, "depthScale", 1.0)));
        // 物源层厚度上限（米）：<=0 表示不限
        final double depthCap = Math.max(0.0, numOf(params, "depthCap", 0.0));

        // 长时段模拟（如 Tmax=1000s）墙钟可达 1 小时以上，固定超时会在中途杀掉进程
        // （前端表现为「pro 模型执行失败, 退出码: 1」）。实测节拍随水流
        // 扩展而逐渐变慢（帧间隔从约 40s 增至约 350s），故按 Tmax 线性放大 12 倍并留
        // 300s 余量；最少沿用配置值，最多 8 小时。
        final long jobTimeoutSeconds = Math.max(proTimeoutSeconds,
                Math.min(28800L, (long) Math.ceil(tmax * 12.0) + 300L));
        final int maxFrames = (int) Math.max(1, Math.min(300, numOf(params, "maxFrames", proDefaultMaxFrames)));
        String field = str(params, "field");
        if (!Arrays.asList("total", "water", "solid", "speed").contains(field)) {
            field = "total";
        }
        final String fieldArg = field;
        final String targetCrs = str(params, "targetCrs");
        final Double anchorLon = optNum(params, "anchorLon", body);
        final Double anchorLat = optNum(params, "anchorLat", body);

        // Terrain regulation: painted polygons + raise value submitted by the frontend.
        Object terrainEditsRaw = body.get("terrainEdits");
        if (terrainEditsRaw == null) {
            terrainEditsRaw = params.get("terrainEdits");
        }
        final boolean hasTerrainEdits = (terrainEditsRaw instanceof Collection)
                && !((Collection<?>) terrainEditsRaw).isEmpty();
        final File terrainEditsFile = new File(jobDir, "terrain_edits.json");
        if (hasTerrainEdits) {
            try {
                OBJECT_MAPPER.writeValue(terrainEditsFile, terrainEditsRaw);
            } catch (IOException e) {
                return ResponseEntity.badRequest().body("\u5730\u5f62\u8c03\u63a7\u53c2\u6570\u5199\u5165\u5931\u8d25: " + e.getMessage());
            }
        }

        File outDir = new File(new File(staticDir, proStaticSubdir), jobId);
        final File framesDir = new File(outDir, "frames");
        if (!framesDir.isDirectory() && !framesDir.mkdirs()) {
            return ResponseEntity.internalServerError().body("\u65e0\u6cd5\u521b\u5efa\u8f93\u51fa\u76ee\u5f55");
        }
        final String prefix = jobId.startsWith("pro_") ? jobId : "pro_" + jobId;
        final String outBase = "/ng/" + proStaticSubdir + "/" + jobId;

        Map<String, Object> job = new java.util.concurrent.ConcurrentHashMap<>();
        job.put("jobId", jobId);
        job.put("name", simulationName);
        job.put("prefix", prefix);
        job.put("status", "running");
        job.put("phase", "simulation");
        job.put("progress", 0);
        job.put("frames", 0);
        job.put("maxFrames", maxFrames);
        job.put("field", fieldArg);
        job.put("tmax", tmax);
        job.put("interval", interval);
        job.put("message", "\u6570\u503c\u8ba1\u7b97\u4e2d...");
        job.put("startedAt", System.currentTimeMillis());
        proJobs.put(jobId, job);

        new Thread(() -> {
            try {
                List<String> cmd = new ArrayList<>(Arrays.asList(
                        pythonExe, proScriptPath(),
                        "--job-dir", jobDir.getAbsolutePath(),
                        "--input-dir", inputDir.getAbsolutePath(),
                        "--source-crs", inputSourceCrs,
                        "--static-dir", staticDir,
                        "--out-subdir", proStaticSubdir,
                        "--frames-dir", framesDir.getAbsolutePath(),
                        "--out-base", outBase,
                        "--prefix", prefix,
                        "--bed", String.valueOf(bed),
                        "--nn", String.valueOf(nn),
                        "--dx", String.valueOf(dx),
                        "--dy", String.valueOf(dy),
                        "--rous", String.valueOf(rous),
                        "--rouf", String.valueOf(rouf),
                        "--interval", String.valueOf(interval),
                        "--tmax", String.valueOf(tmax),
                        "--depth-scale", String.valueOf(depthScale),
                        "--depth-cap", String.valueOf(depthCap),
                        "--max-frames", String.valueOf(maxFrames),
                        "--field", fieldArg));
                if (!simulationName.trim().isEmpty()) {
                    cmd.add("--name");
                    cmd.add(simulationName.trim());
                }
                if (!targetCrs.isEmpty()) {
                    cmd.add("--target-crs");
                    cmd.add(targetCrs);
                }
                if (anchorLon != null && anchorLat != null) {
                    cmd.add("--anchor-lon");
                    cmd.add(String.valueOf(anchorLon));
                    cmd.add("--anchor-lat");
                    cmd.add(String.valueOf(anchorLat));
                }
                if (hasTerrainEdits) {
                    cmd.add("--terrain-edits");
                    cmd.add(terrainEditsFile.getAbsolutePath());
                }

                ProcessResult pr = runProcess(cmd, new File(projectRoot), jobTimeoutSeconds, "[pro] ", StandardCharsets.UTF_8);
                String resultJson = extractSentinel(pr.output, "PRO_RESULT_JSON=");
                Map<String, Object> result = resultJson.isEmpty() ? null
                        : OBJECT_MAPPER.readValue(resultJson, new TypeReference<Map<String, Object>>() {
                        });
                if (pr.exitCode != 0 || result == null || !"ok".equals(String.valueOf(result.get("status")))) {
                    job.put("status", "error");
                    job.put("phase", "error");
                    String msg = (result != null && result.get("message") != null)
                            ? String.valueOf(result.get("message"))
                            : ("pro \u6a21\u578b\u6267\u884c\u5931\u8d25, \u9000\u51fa\u7801: " + pr.exitCode);
                    if (pr.output != null && pr.output.contains("[timeout]")) {
                        // 区分「超时被杀」与「算法自身报错」，给出可操作提示
                        msg = "\u8ba1\u7b97\u8d85\u65f6\uff1a\u6a21\u62df " + (long) tmax
                                + "s \u8d85\u8fc7\u540e\u7aef\u7b49\u5f85\u4e0a\u9650\uff08" + jobTimeoutSeconds
                                + "s\uff09\u5df2\u88ab\u7ec8\u6b62\uff0c\u8bf7\u8c03\u5c0f\u300c\u8ba1\u7b97\u65f6\u95f4\u300d"
                                + "\u6216\u589e\u5927 app.pro.timeout";
                    }
                    job.put("message", msg);
                    job.put("log", tail(pr.output, 2000));
                    return;
                }

                job.put("phase", "converting");
                job.put("progress", 97);
                job.put("message", "\u7ed3\u679c\u6574\u7406\u4e2d...");

                @SuppressWarnings("unchecked")
                Map<String, Object> meta = (result.get("meta") instanceof Map)
                        ? (Map<String, Object>) result.get("meta")
                        : Collections.<String, Object>emptyMap();
                String sourceCrs = (meta.get("sourceCrs") == null)
                        ? ""
                        : String.valueOf(meta.get("sourceCrs")).trim();
                if (sourceCrs.isEmpty()) {
                    job.put("status", "error");
                    job.put("phase", "error");
                    job.put("message", "\u8f93\u51fa\u6805\u683c\u7f3a\u5c11\u5750\u6807\u7cfb\uff1a\u65e0\u5934\u90e8 txt \u5fc5\u987b\u5728\u754c\u9762\u586b\u5199\u7f51\u683c\u4e2d\u5fc3\u7ecf\u7eac\u5ea6\u4e0e\u6570\u636e\u5750\u6807\u7cfb\uff08\u5982 EPSG:32646\uff09\u540e\u518d\u8fd0\u884c");
                    return;
                }

                Map<String, Object> conv = prepareProFrames(framesDir, prefix, jobId, sourceCrs);
                int frameCount = ((Number) conv.get("frameCount")).intValue();
                if (frameCount <= 0) {
                    job.put("status", "error");
                    job.put("phase", "error");
                    job.put("message", "\u672a\u627e\u5230\u8f93\u51fa\u5e27(" + prefix + "_hflowNNNN.asc)");
                    return;
                }
                job.put("status", "done");
                job.put("phase", "done");
                job.put("progress", 100);
                job.put("outputBase", conv.get("outputBase"));
                job.put("ascBase", conv.get("ascBase"));
                job.put("terrainAsc", conv.get("terrainAsc"));
                job.put("frameFiles", conv.get("frameFiles"));
                job.put("frameCount", frameCount);
                job.put("bbox", conv.get("bbox"));
                job.put("meta", conv.get("meta"));
                job.put("message", "\u5b8c\u6210, \u8f93\u51fa " + frameCount + " \u5e27");
            } catch (Exception e) {
                job.put("status", "error");
                job.put("phase", "error");
                job.put("message", "Error: " + e.getMessage());
            }
        }, "pro-" + jobId).start();

        Map<String, Object> resp = new HashMap<>();
        resp.put("status", "accepted");
        resp.put("jobId", jobId);
        resp.put("message", "\u5df2\u542f\u52a8, \u8bf7\u8f6e\u8be2\u72b6\u6001\u83b7\u53d6\u7ed3\u679c");
        return ResponseEntity.ok(resp);
    }

    /** Pro 模型运行状态（含 python 侧 progress.json 中的实时进度）。 */
    @GetMapping("/pro_start_status")
    public ResponseEntity<?> proStartStatus(@RequestParam("jobId") String jobId) {
        Map<String, Object> job = proJobs.get(jobId);
        if (job == null) {
            return ResponseEntity.status(404).body("\u672a\u77e5\u4efb\u52a1: " + jobId);
        }
        Object startedAt = job.get("startedAt");
        if (startedAt instanceof Number) {
            job.put("elapsedSeconds", (System.currentTimeMillis() - ((Number) startedAt).longValue()) / 1000);
        }
        if ("running".equals(job.get("status"))) {
            File progressFile = new File(new File(proJobsRootDir(), jobId), "progress.json");
            if (progressFile.isFile()) {
                try {
                    Map<String, Object> progress = OBJECT_MAPPER.readValue(progressFile,
                            new TypeReference<Map<String, Object>>() {
                            });
                    if (progress.get("percent") != null) {
                        job.put("progress", progress.get("percent"));
                    }
                    if (progress.get("frame") != null) {
                        job.put("frames", progress.get("frame"));
                    }
                    String stage = progress.get("stage") == null ? "" : String.valueOf(progress.get("stage"));
                    if (!stage.isEmpty() && !"done".equals(stage) && !"error".equals(stage)) {
                        job.put("phase", stage);
                    }
                    if (progress.get("message") != null) {
                        job.put("progressMessage", progress.get("message"));
                    }
                } catch (Exception ignored) {
                    // progress.json 可能正在写入，忽略本次读取
                }
            }
        }
        return ResponseEntity.ok(job);
    }

    /**
     * 历史模拟记录：扫描静态目录 <staticDir>/<proStaticSubdir>/ 下的历史任务目录。
     * summary=true 只返回列表展示与回放判定所需的轻量信息，点击“加载”后再读取完整渲染元数据。
     */
    @GetMapping("/pro_history")
    public ResponseEntity<?> proHistory(
            @RequestParam(value = "limit", required = false) Integer limit,
            @RequestParam(value = "summary", defaultValue = "false") boolean summary,
            @RequestParam(value = "kind", required = false) String kind) {
        int max = (limit == null || limit <= 0) ? 30 : Math.min(200, limit);
        String filter = kind == null ? "" : kind.trim().toLowerCase(Locale.ROOT);
        File root = new File(staticDir, proStaticSubdir);
        List<Map<String, Object>> items = new ArrayList<>();
        int total = 0;
        File[] dirs = root.listFiles(File::isDirectory);
        if (dirs != null) {
            Arrays.sort(dirs, Comparator.comparing(File::getName).reversed());
            for (File dir : dirs) {
                Map<String, Object> item = buildProHistoryItem(dir, dir.getName(), !summary);
                if (item == null) {
                    continue;
                }
                boolean regulation = isProRegulationHistoryItem(item);
                if ("regulation".equals(filter) && !regulation) {
                    continue;
                }
                if ("simulation".equals(filter) && regulation) {
                    continue;
                }
                total++;
                if (items.size() < max) {
                    items.add(item);
                }
            }
        }
        Map<String, Object> resp = new LinkedHashMap<>();
        resp.put("status", "ok");
        resp.put("total", total);
        resp.put("items", items);
        return ResponseEntity.ok(resp);
    }

    public ResponseEntity<?> proHistory(Integer limit, boolean summary) {
        return proHistory(limit, summary, null);
    }

    /** 单条历史记录的完整渲染元数据，供点击“加载”时按需读取。 */
    @GetMapping("/pro_history_detail")
    public ResponseEntity<?> proHistoryDetail(@RequestParam("jobId") String jobId) {
        try {
            String safeJobId = requireAvaflowJobId(jobId);
            File root = new File(staticDir, proStaticSubdir);
            File dir = new File(root, safeJobId);
            if (!dir.isDirectory()) {
                return ResponseEntity.status(404).body(Collections.singletonMap("message", "历史任务不存在"));
            }
            Map<String, Object> item = buildProHistoryItem(dir, safeJobId, true);
            if (item == null) {
                return ResponseEntity.status(404).body(Collections.singletonMap("message", "历史记录缺少可回放帧"));
            }
            return ResponseEntity.ok(item);
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(Collections.singletonMap("message", e.getMessage()));
        } catch (Exception e) {
            System.err.println("Pro 历史记录详情读取失败 " + jobId + ": " + e.getMessage());
            return ResponseEntity.internalServerError().body(Collections.singletonMap("message", "历史记录详情读取失败"));
        }
    }

    private Map<String, Object> buildProHistoryItem(File dir, String jobId, boolean includeRenderMetadata) {
        File framesDir = new File(dir, "frames");
        if (!framesDir.isDirectory() || jobId == null || !jobId.matches("[A-Za-z0-9_-]{1,96}")) {
            return null;
        }
        // 跳过冰岩崩启动模型触发的动画任务（含改版前的历史任务）
        if (isAvainitProJob(jobId, dir)) {
            return null;
        }
        Map<String, Object> pythonMeta = new LinkedHashMap<>();
        File metaFile = new File(framesDir, "frames_meta.json");
        if (metaFile.isFile()) {
            try {
                pythonMeta = OBJECT_MAPPER.readValue(metaFile,
                        new TypeReference<Map<String, Object>>() {
                        });
            } catch (Exception ignored) {
                // 元数据损坏时仍尝试按帧文件名回放
            }
        }
        String sourceCrs = (pythonMeta.get("sourceCrs") == null)
                ? ""
                : String.valueOf(pythonMeta.get("sourceCrs")).trim();

        Map<String, Object> item = new LinkedHashMap<>();
        item.put("jobId", jobId);
        long createdEpoch = 0L;
        String[] idParts = jobId.split("_");
        if (idParts.length >= 2) {
            try {
                createdEpoch = Long.parseLong(idParts[1]);
            } catch (NumberFormatException ignored) {
                createdEpoch = 0L;
            }
        }
        if (createdEpoch <= 0L) {
            createdEpoch = dir.lastModified();
        }
        item.put("createdAtEpoch", createdEpoch);
        item.put("createdAtText", new java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss")
                .format(new java.util.Date(createdEpoch)));
        item.put("field", pythonMeta.get("field"));
        item.put("name", pythonMeta.get("name"));
        item.put("tmax", pythonMeta.get("tmax"));
        item.put("interval", pythonMeta.get("interval"));
        item.put("globalMax", pythonMeta.get("globalMax"));
        Double depthScale = null;
        Object thinning = pythonMeta.get("depthThinning");
        if (thinning instanceof Map) {
            Object scale = ((Map<?, ?>) thinning).get("scale");
            if (scale instanceof Number) {
                depthScale = ((Number) scale).doubleValue();
            }
        }
        item.put("depthScale", depthScale);
        Object edits = pythonMeta.get("terrainEdits");
        item.put("terrainEdited", (edits instanceof Collection) && !((Collection<?>) edits).isEmpty());

        try {
            Map<String, Object> conv = prepareProFrames(
                    framesDir, jobId, jobId, sourceCrs, includeRenderMetadata, pythonMeta);
            int frameCount = ((Number) conv.get("frameCount")).intValue();
            if (frameCount <= 0) {
                return null;
            }
            item.put("frameCount", frameCount);
            item.put("bbox", conv.get("bbox"));
            item.put("meta", conv.get("meta"));
            item.put("result", conv);
        } catch (Exception e) {
            System.err.println("Pro 历史记录读取失败 " + jobId + ": " + e.getMessage());
            return null;
        }
        return item;
    }

    /** 判断一条 Pro 历史记录是否属于灾害链断链调控工况。 */
    private boolean isProRegulationHistoryItem(Map<String, Object> item) {
        if (item == null) {
            return false;
        }
        if (Boolean.TRUE.equals(item.get("terrainEdited"))
                || Boolean.TRUE.equals(item.get("barrierEdited"))
                || Boolean.TRUE.equals(item.get("notchEdited"))) {
            return true;
        }
        if (isNotchedOpenChannelScenario(item.get("scenarioId"))) {
            return true;
        }
        Object meta = item.get("meta");
        if (meta instanceof Map && isNotchedOpenChannelScenario(((Map<?, ?>) meta).get("scenarioId"))) {
            return true;
        }
        Object result = item.get("result");
        if (result instanceof Map) {
            Object resultMeta = ((Map<?, ?>) result).get("meta");
            if (resultMeta instanceof Map
                    && isNotchedOpenChannelScenario(((Map<?, ?>) resultMeta).get("scenarioId"))) {
                return true;
            }
        }
        return false;
    }

    private boolean isNotchedOpenChannelScenario(Object value) {
        return value != null
                && "notched_open_channel".equalsIgnoreCase(String.valueOf(value).trim());
    }

    /** 汇总 Pro 输出帧的网格元数据（供前端 DebrisFlow 渲染与相机定位）。 */
    /** 是否为冰岩崩启动模型触发的动力学任务（不进入动力学模型历史记录）。 */
    /** 冰岩崩启动模型的历史源区（供动力学模型选择调用）。 */
    @GetMapping("/avainit_sources")
    public ResponseEntity<?> avainitSources(
            @RequestParam(value = "limit", defaultValue = "50") int limit) {
        List<Map<String, Object>> items = new ArrayList<>();
        File root = new File(staticDir, "avainit");
        File[] dirs = root.listFiles(File::isDirectory);
        if (dirs != null) {
            for (File dir : dirs) {
                String jobId = dir.getName();
                if (!jobId.matches("[A-Za-z0-9_-]{1,96}")) {
                    continue;
                }
                File metaFile = new File(dir, "source_meta.json");
                File ascFile = new File(dir, "source.asc");
                if (!ascFile.isFile()) {
                    continue;
                }
                Map<String, Object> meta = new LinkedHashMap<>();
                if (metaFile.isFile()) {
                    try {
                        meta = OBJECT_MAPPER.readValue(metaFile,
                                new TypeReference<Map<String, Object>>() {});
                    } catch (Exception e) {
                        System.err.println("启动源区元数据读取失败 " + jobId + ": " + e.getMessage());
                    }
                }
                meta.putIfAbsent("jobId", jobId);
                if (meta.get("createdAt") == null) {
                    meta.put("createdAt", dir.lastModified());
                }
                Object createdText = meta.get("createdAtText");
                if (createdText == null || String.valueOf(createdText).trim().isEmpty()) {
                    meta.put("createdAtText", new java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss")
                            .format(new java.util.Date(epochOf(meta.get("createdAt")))));
                }
                if (meta.get("bbox") == null || meta.get("maxValue") == null) {
                    try {
                        AscGridMetadataReader.GridInfo info = AscGridMetadataReader.read(ascFile);
                        double[] bbox = AscGridMetadataReader.transformBbox(info, alphaSourceCrs);
                        double[] center = AscGridMetadataReader.transformCenter(info, alphaSourceCrs);
                        meta.putIfAbsent("bbox", Arrays.asList(bbox[0], bbox[1], bbox[2], bbox[3]));
                        meta.putIfAbsent("centerLon", center[0]);
                        meta.putIfAbsent("centerLat", center[1]);
                        meta.putIfAbsent("ncols", info.ncols);
                        meta.putIfAbsent("nrows", info.nrows);
                        meta.putIfAbsent("cellsize", info.cellSize);
                        if (info.hasValue) {
                            meta.putIfAbsent("maxValue", info.maxValue);
                            double cellArea = info.cellSize * info.cellSize;
                            meta.putIfAbsent("volume", info.sumValue * cellArea);
                            meta.putIfAbsent("cells", info.valueCells);
                            meta.putIfAbsent("area", info.valueCells * cellArea);
                        }
                    } catch (Exception e) {
                        System.err.println("启动源区栅格读取失败 " + jobId + ": " + e.getMessage());
                    }
                }
                meta.put("url", "/ng/avainit/" + jobId + "/source.asc");
                items.add(meta);
            }
        }
        items.sort((a, b) -> Long.compare(epochOf(b.get("createdAt")), epochOf(a.get("createdAt"))));
        int max = limit <= 0 ? 50 : Math.min(limit, 200);
        if (items.size() > max) {
            items = new ArrayList<>(items.subList(0, max));
        }
        Map<String, Object> resp = new LinkedHashMap<>();
        resp.put("status", "ok");
        resp.put("total", items.size());
        resp.put("items", items);
        return ResponseEntity.ok(resp);
    }

    private boolean isAvainitProJob(String jobId, File staticJobDir) {
        return isAvainitProJobByFiles(staticJobDir, new File(proJobsRootDir(), jobId));
    }

    /**
     * 显式 origin.txt 优先于旧版 dem.* 兼容判断。
     * chain 表示全过程模拟任务，需要进入历史；avainit 表示启动模型内部动画，仍需过滤。
     */
    static boolean isAvainitProJobByFiles(File staticJobDir, File proJobDir) {
        File marker = new File(staticJobDir, "origin.txt");
        if (!marker.isFile() && proJobDir != null) {
            marker = new File(proJobDir, "origin.txt");
        }
        if (marker.isFile()) {
            try {
                String text = new String(Files.readAllBytes(marker.toPath()),
                        StandardCharsets.UTF_8).trim();
                if (!text.isEmpty()) {
                    return "avainit".equalsIgnoreCase(text);
                }
            } catch (IOException ignored) {
                // 标记不可读时继续使用旧版兼容判断
            }
        }
        File[] legacy = proJobDir == null ? null : proJobDir.listFiles((d, n) ->
                n.toLowerCase(Locale.ROOT).matches("dem\\.(tif|tiff|asc|txt)"));
        return legacy != null && legacy.length > 0;
    }
    private Map<String, Object> prepareProFrames(File framesDir, String prefix, String jobId, String sourceCrs)
            throws Exception {
        return prepareProFrames(framesDir, prefix, jobId, sourceCrs, true, null);
    }

    private Map<String, Object> prepareProFrames(
            File framesDir,
            String prefix,
            String jobId,
            String sourceCrs,
            boolean includeRenderMetadata,
            Map<String, Object> preloadedPythonMeta
    ) throws Exception {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("outputBase", "/ng/" + proStaticSubdir + "/" + jobId);
        out.put("ascBase", "/ng/" + proStaticSubdir + "/" + jobId + "/frames");

        File[] files = framesDir.listFiles((d, name) ->
                name.matches(Pattern.quote(prefix) + "_hflow\\d{4}\\.asc"));
        List<String> frameFiles = new ArrayList<>();
        if (files != null) {
            Arrays.sort(files, Comparator.comparing(File::getName));
            for (File f : files) {
                frameFiles.add(f.getName());
            }
        }
        out.put("frameFiles", frameFiles);
        out.put("frameCount", frameFiles.size());

        Map<String, Object> meta = new LinkedHashMap<>();
        meta.put("sourceCrs", sourceCrs);
        meta.put("frameCount", frameFiles.size());
        meta.put("prefix", prefix);

        Map<String, Object> pythonMeta = preloadedPythonMeta;
        if (pythonMeta == null) {
            pythonMeta = new LinkedHashMap<>();
            File metaFile = new File(framesDir, "frames_meta.json");
            if (metaFile.isFile()) {
                try {
                    pythonMeta = OBJECT_MAPPER.readValue(metaFile,
                            new TypeReference<Map<String, Object>>() {
                            });
                } catch (Exception e) {
                    System.err.println("frames_meta.json 解析失败: " + e.getMessage());
                }
            }
        }
        // terrainEdits / depthThinning 一并透传给前端：前者用于确认「拦挡范围是否真的生效」，
        // 后者用于说明本次物源削薄比例。
        for (String key : Arrays.asList("field", "globalMax", "globalMin", "dx", "dy",
                "interval", "tmax", "ncols", "nrows", "cellsize",
                "terrainEdits", "depthThinning")) {
            if (pythonMeta.get(key) != null) {
                meta.put(key, pythonMeta.get(key));
            }
        }

        File terrainAsc = new File(framesDir, "terrain.asc");
        if (includeRenderMetadata) {
            terrainAsc = ProTerrainPublisher.publish(framesDir, new File(proJobsRootDir(), jobId));
        }
        if (!frameFiles.isEmpty()) {
            File first = new File(framesDir, frameFiles.get(0));
            boolean needsFlowStats = includeRenderMetadata
                    && (!(meta.get("globalMax") instanceof Number)
                    || !(meta.get("globalMin") instanceof Number));
            AscGridMetadataReader.GridInfo info = needsFlowStats
                    ? AscGridMetadataReader.read(first)
                    : AscGridMetadataReader.readHeader(first);
            meta.putIfAbsent("ncols", info.ncols);
            meta.putIfAbsent("nrows", info.nrows);
            meta.putIfAbsent("cellsize", info.cellSize);
            if (info.hasValue) {
                meta.putIfAbsent("globalMax", info.maxValue);
                meta.putIfAbsent("globalMin", info.minValue);
            }
            try {
                double[] center = AscGridMetadataReader.transformCenter(info, sourceCrs);
                double[] bbox = AscGridMetadataReader.transformBbox(info, sourceCrs);
                meta.put("centerLon", center[0]);
                meta.put("centerLat", center[1]);
                meta.put("bbox", Arrays.asList(bbox[0], bbox[1], bbox[2], bbox[3]));
            } catch (Exception e) {
                meta.put("centerLon", null);
                meta.put("centerLat", null);
                meta.put("bbox", null);
                System.err.println("Pro 坐标转换失败: " + e.getMessage());
            }

            if (includeRenderMetadata && terrainAsc.isFile()) {
                try {
                    AscGridMetadataReader.GridInfo terrainInfo = AscTerrainStatsCache.read(terrainAsc);
                    Object maxValue = meta.get("globalMax");
                    double depthMax = maxValue instanceof Number ? ((Number) maxValue).doubleValue() : 0.0;
                    AscVolumeMetadata.enrich(meta, terrainInfo, info, depthMax);
                } catch (Exception e) {
                    System.err.println("Pro 地形三维元数据生成失败: " + e.getMessage());
                }
            }
        }

        out.put("meta", meta);
        out.put("bbox", meta.get("bbox"));
        out.put("terrainAsc", terrainAsc.isFile() ? out.get("ascBase") + "/terrain.asc" : null);

        return out;
    }
    private String requireAvaflowJobId(String value) {
        String jobId = value == null ? "" : value.trim();
        if (!jobId.matches("[A-Za-z0-9_-]{1,96}")) {
            throw new IllegalArgumentException("\u65e0\u6548\u7684\u4efb\u52a1ID");
        }
        return jobId;
    }
    // ==================== SDP 启动物源结果：历史列表与动力学模型串联 ====================

    /** 从 SDP 结果目录挑选代表性 ZMAX 栅格（优先最终状态）。 */
    private static String pickSdpZmaxFile(File dir) {
        File finalTif = new File(dir, "ZMAX_final.tif");
        if (finalTif.isFile() && finalTif.length() > 0) {
            return finalTif.getAbsolutePath();
        }
        File[] tifs = dir.listFiles((d, n) -> n.matches("ZMAX_t\\d+\\.tif"));
        if (tifs == null || tifs.length == 0) {
            return null;
        }
        Arrays.sort(tifs, Comparator.comparingLong(File::lastModified));
        return tifs[tifs.length - 1].getAbsolutePath();
    }

    private static String newSdpRunId() {
        return "sdp_" + System.currentTimeMillis() + "_"
                + UUID.randomUUID().toString().replace("-", "").substring(0, 8);
    }

    private static String newAlphaJobIdForSdp() {
        return "alpha_" + System.currentTimeMillis() + "_"
                + UUID.randomUUID().toString().replace("-", "").substring(0, 8);
    }

    private static String requireRunId(String value, String label) {
        String runId = value == null ? "" : value.trim();
        if (!runId.matches("[A-Za-z0-9_-]{1,96}")) {
            throw new IllegalArgumentException("无效的" + label);
        }
        return runId;
    }

    private static long epochOf(Object value) {
        if (value instanceof Number) {
            return ((Number) value).longValue();
        }
        try {
            return Long.parseLong(String.valueOf(value));
        } catch (Exception e) {
            return 0L;
        }
    }

    /** 冰川泥石流动力学模型任务目录，与 AvaflowAlphaController 保持一致。 */
    private File alphaJobDir(String jobId) {
        File root = alphaJobsRoot == null || alphaJobsRoot.trim().isEmpty()
                ? new File(projectRoot, "suanfa/avaflow_alpha/jobs")
                : new File(alphaJobsRoot.trim());
        return new File(root, jobId);
    }

    /** 把 base64 预览图落盘为 PNG（兼容 data URL 前缀）。 */
    private static void writeBase64Png(String base64, File out) throws IOException {
        String data = base64 == null ? "" : base64;
        int comma = data.indexOf(',');
        if (comma >= 0) {
            data = data.substring(comma + 1);
        }
        byte[] bytes = Base64.getDecoder().decode(data.trim());
        Files.write(out.toPath(), bytes);
    }

    /** SDP 运行完成后写入 result_meta.json，作为历史列表与动力学模型串联的索引。 */
    private void writeSdpResultMeta(String runId, File outputDir, String sdpName,
                                    Map<String, Object> frame, Map<String, Object> rawFrame,
                                    String zmaxPath, Map<String, Object> body) {
        try {
            Map<String, Object> meta = new LinkedHashMap<>();
            meta.put("runId", runId);
            meta.put("name", sdpName);
            meta.put("createdAt", System.currentTimeMillis());
            meta.put("createdAtText", LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")));
            meta.put("zmaxFile", new File(zmaxPath).getName());
            if (body.containsKey("ice_content")) {
                meta.put("iceContent", body.get("ice_content"));
            }
            if (body.containsKey("zmax_boost")) {
                meta.put("zmaxBoost", body.get("zmax_boost"));
            }
            meta.put("stats", rawFrame.get("stats"));
            meta.put("valueRange", frame.get("valueRange"));
            meta.put("width", frame.get("width"));
            meta.put("height", frame.get("height"));
            meta.put("minLng", frame.get("minLng"));
            meta.put("minLat", frame.get("minLat"));
            meta.put("maxLng", frame.get("maxLng"));
            meta.put("maxLat", frame.get("maxLat"));
            meta.put("targetCrs", alphaSourceCrs);
            Object preview = frame.get("imageBase64");
            if (preview != null) {
                writeBase64Png(preview.toString(), new File(outputDir, "preview.png"));
                meta.put("preview", "preview.png");
            }
            // 记录本次 SDP 内部使用的 DEM，仅供追溯；动力学模型 z.asc 由用户上传
            File dem = new File(projectRoot, "suanfa/SDP_Start/dem.tif");
            if (dem.isFile()) {
                Files.copy(dem.toPath(), new File(outputDir, "dem_used.tif").toPath(),
                        StandardCopyOption.REPLACE_EXISTING);
                meta.put("demFile", "dem_used.tif");
            }
            OBJECT_MAPPER.writerWithDefaultPrettyPrinter()
                    .writeValue(new File(outputDir, "result_meta.json"), meta);

            // 同步到统一启动物源目录：ZMAX 栅格转成 source.asc
            File initDir = unifiedInitDir(runId);
            Files.createDirectories(initDir.toPath());
            File ascOut = new File(initDir, "source.asc");
            ProcessResult conv = runProcess(Arrays.asList(
                    pythonExe, projectRoot + "/suanfa/SDP_Start/python/raster_to_asc.py",
                    "--input", zmaxPath,
                    "--out", ascOut.getAbsolutePath()),
                    new File(projectRoot), processTimeoutSeconds,
                    "[sdp-asc] ", StandardCharsets.UTF_8);
            if (conv.exitCode == 0) {
                Map<String, Object> extra = new LinkedHashMap<>();
                String statJson = extractSentinel(conv.output, "RESULT_JSON=");
                if (!statJson.isEmpty()) {
                    Map<String, Object> st = OBJECT_MAPPER.readValue(statJson,
                            new TypeReference<Map<String, Object>>() {});
                    extra.put("maxValue", st.get("maxValue"));
                    extra.put("volume", st.get("volume"));
                    extra.put("cells", st.get("cells"));
                    extra.put("area", st.get("area"));
                }
                extra.put("createdAt", meta.get("createdAt"));
                try {
                    AscGridMetadataReader.GridInfo info = AscGridMetadataReader.read(ascOut);
                    double[] bbox = AscGridMetadataReader.transformBbox(info, alphaSourceCrs);
                    double[] center = AscGridMetadataReader.transformCenter(info, alphaSourceCrs);
                    extra.put("bbox", Arrays.asList(bbox[0], bbox[1], bbox[2], bbox[3]));
                    extra.put("centerLon", center[0]);
                    extra.put("centerLat", center[1]);
                } catch (Exception ignored) {
                }
                saveUnifiedInitSource("sdp", runId, ascOut, new File(outputDir, "preview.png"),
                        extra, sdpName);
            } else {
                System.err.println("SDP 结果转 ASC 失败: " + tail(conv.output, 400));
            }
        } catch (Exception e) {
            System.err.println("SDP 结果元数据写入失败 " + runId + ": " + e.getMessage());
        }
    }

    /** 把改造前已有的启动物源补录到统一目录（幂等）。 */
    private void backfillUnifiedInitSources() {
        File[] avDirs = new File(staticDir, "avainit").listFiles(File::isDirectory);
        if (avDirs != null) {
            for (File d : avDirs) {
                String id = d.getName();
                if (!id.matches("[A-Za-z0-9_-]{1,96}")) {
                    continue;
                }
                if (new File(unifiedInitDir(id), "meta.json").isFile()) {
                    continue;
                }
                File asc = new File(d, "source.asc");
                if (!asc.isFile()) {
                    continue;
                }
                Map<String, Object> extra = readJsonOrNull(new File(d, "source_meta.json"));
                if (extra == null) {
                    extra = new LinkedHashMap<>();
                    try {
                        AscGridMetadataReader.GridInfo info = AscGridMetadataReader.read(asc);
                        double cellArea = info.cellSize * info.cellSize;
                        extra.put("maxValue", info.maxValue);
                        extra.put("volume", info.sumValue * cellArea);
                        extra.put("cells", info.valueCells);
                        extra.put("area", info.valueCells * cellArea);
                        double[] bbox = AscGridMetadataReader.transformBbox(info, alphaSourceCrs);
                        double[] center = AscGridMetadataReader.transformCenter(info, alphaSourceCrs);
                        extra.put("bbox", Arrays.asList(bbox[0], bbox[1], bbox[2], bbox[3]));
                        extra.put("centerLon", center[0]);
                        extra.put("centerLat", center[1]);
                    } catch (Exception ignored) {
                    }
                    extra.put("createdAt", d.lastModified());
                }
                saveUnifiedInitSource("avainit", id, asc, null, extra,
                        avainitModeLabel(extra.get("mode")));
            }
        }

        File[] sdpDirs = sdpResultsRootDir().listFiles(File::isDirectory);
        if (sdpDirs != null) {
            for (File d : sdpDirs) {
                String id = d.getName();
                if (!id.matches("[A-Za-z0-9_-]{1,96}")) {
                    continue;
                }
                if (new File(unifiedInitDir(id), "meta.json").isFile()) {
                    continue;
                }
                File zmax = new File(d, "ZMAX_final.tif");
                if (!zmax.isFile()) {
                    continue;
                }
                File ascOut = new File(unifiedInitDir(id), "source.asc");
                try {
                    Files.createDirectories(unifiedInitDir(id).toPath());
                    ProcessResult conv = runProcess(Arrays.asList(
                            pythonExe, projectRoot + "/suanfa/SDP_Start/python/raster_to_asc.py",
                            "--input", zmax.getAbsolutePath(),
                            "--out", ascOut.getAbsolutePath()),
                            new File(projectRoot), processTimeoutSeconds,
                            "[sdp-asc] ", StandardCharsets.UTF_8);
                    if (conv.exitCode != 0) {
                        continue;
                    }
                    Map<String, Object> extra = new LinkedHashMap<>();
                    String json = extractSentinel(conv.output, "RESULT_JSON=");
                    if (!json.isEmpty()) {
                        Map<String, Object> st = OBJECT_MAPPER.readValue(json,
                                new TypeReference<Map<String, Object>>() {});
                        extra.put("maxValue", st.get("maxValue"));
                        extra.put("volume", st.get("volume"));
                        extra.put("cells", st.get("cells"));
                        extra.put("area", st.get("area"));
                    }
                    AscGridMetadataReader.GridInfo info = AscGridMetadataReader.read(ascOut);
                    double[] bbox = AscGridMetadataReader.transformBbox(info, alphaSourceCrs);
                    double[] center = AscGridMetadataReader.transformCenter(info, alphaSourceCrs);
                    extra.put("bbox", Arrays.asList(bbox[0], bbox[1], bbox[2], bbox[3]));
                    extra.put("centerLon", center[0]);
                    extra.put("centerLat", center[1]);
                    String sdpName = "";
                    Map<String, Object> old = readJsonOrNull(new File(d, "result_meta.json"));
                    if (old != null) {
                        if (old.get("name") != null) {
                            sdpName = String.valueOf(old.get("name"));
                        }
                        if (old.get("createdAt") != null) {
                            extra.put("createdAt", old.get("createdAt"));
                        }
                    }
                    if (epochOf(extra.get("createdAt")) <= 0L) {
                        extra.put("createdAt", d.lastModified());
                    }
                    saveUnifiedInitSource("sdp", id, ascOut, new File(d, "preview.png"),
                            extra, sdpName);
                } catch (Exception e) {
                    System.err.println("SDP 启动物源回填失败 " + id + ": " + e.getMessage());
                }
            }
        }
    }

    /** 统一启动物源列表（冰岩崩启动 + 泥石流启动物源）。 */
    @GetMapping("/init_sources")
    public ResponseEntity<?> initSources(
            @RequestParam(value = "limit", defaultValue = "100") int limit,
            @RequestParam(value = "model", required = false) String model) {
        backfillUnifiedInitSources();
        List<Map<String, Object>> items = new ArrayList<>();
        File[] dirs = initSourcesRootDir().listFiles(File::isDirectory);
        if (dirs != null) {
            for (File dir : dirs) {
                File metaFile = new File(dir, "meta.json");
                if (!metaFile.isFile()) {
                    continue;
                }
                try {
                    Map<String, Object> meta = OBJECT_MAPPER.readValue(metaFile,
                            new TypeReference<Map<String, Object>>() {});
                    String m = String.valueOf(meta.getOrDefault("model", "")).trim();
                    if (model != null && !model.trim().isEmpty() && !model.trim().equalsIgnoreCase(m)) {
                        continue;
                    }
                    meta.putIfAbsent("id", dir.getName());
                    meta.put("ascUrl", "/ng/init_sources/" + dir.getName() + "/source.asc");
                    meta.put("previewUrl", new File(dir, "preview.png").isFile()
                            ? "/ng/init_sources/" + dir.getName() + "/preview.png" : null);
                    items.add(meta);
                } catch (Exception e) {
                    System.err.println("启动物源读取失败 " + dir.getName() + ": " + e.getMessage());
                }
            }
        }
        items.sort((a, b) -> Long.compare(epochOf(b.get("createdAt")), epochOf(a.get("createdAt"))));
        int max = limit <= 0 ? 100 : Math.min(limit, 300);
        if (items.size() > max) {
            items = new ArrayList<>(items.subList(0, max));
        }
        Map<String, Object> resp = new LinkedHashMap<>();
        resp.put("status", "ok");
        resp.put("total", items.size());
        resp.put("items", items);
        return ResponseEntity.ok(resp);
    }

    /** SDP 历史结果列表。 */

    @GetMapping("/sdp_history")
    public ResponseEntity<?> sdpHistory(@RequestParam(value = "limit", defaultValue = "50") int limit) {
        List<Map<String, Object>> items = new ArrayList<>();
        File[] dirs = sdpResultsRootDir().listFiles(File::isDirectory);
        if (dirs != null) {
            for (File dir : dirs) {
                File metaFile = new File(dir, "result_meta.json");
                if (!metaFile.isFile()) {
                    continue;
                }
                try {
                    Map<String, Object> meta = OBJECT_MAPPER.readValue(metaFile,
                            new TypeReference<Map<String, Object>>() {});
                    String runId = meta.get("runId") == null ? dir.getName() : meta.get("runId").toString();
                    meta.put("runId", runId);
                    meta.put("previewUrl", "/testapi/admin/user/sdp_preview?runId=" + runId);
                    if (meta.get("createdAt") == null) {
                        meta.put("createdAt", dir.lastModified());
                    }
                    items.add(meta);
                } catch (Exception e) {
                    System.err.println("SDP 历史记录读取失败 " + dir.getName() + ": " + e.getMessage());
                }
            }
        }
        items.sort((a, b) -> Long.compare(epochOf(b.get("createdAt")), epochOf(a.get("createdAt"))));
        int max = limit <= 0 ? 50 : Math.min(limit, 200);
        if (items.size() > max) {
            items = new ArrayList<>(items.subList(0, max));
        }
        Map<String, Object> resp = new LinkedHashMap<>();
        resp.put("status", "ok");
        resp.put("total", items.size());
        resp.put("items", items);
        return ResponseEntity.ok(resp);
    }

    /** SDP 结果预览图。 */
    @GetMapping("/sdp_preview")
    public ResponseEntity<?> sdpPreview(@RequestParam("runId") String runId) {
        String id;
        try {
            id = requireRunId(runId, "SDP 结果 ID");
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(e.getMessage());
        }
        File png = new File(new File(sdpResultsRootDir(), id), "preview.png");
        if (!png.isFile()) {
            return ResponseEntity.notFound().build();
        }
        try {
            byte[] bytes = Files.readAllBytes(png.toPath());
            return ResponseEntity.ok().contentType(MediaType.IMAGE_PNG).body(bytes);
        } catch (IOException e) {
            return ResponseEntity.internalServerError().body("预览图读取失败: " + e.getMessage());
        }
    }
    /** 读取 SDP 历史结果，重建可直接渲染的帧（含 base64 预览图）。 */
    @GetMapping("/sdp_result")
    public ResponseEntity<?> sdpResult(@RequestParam("runId") String runId) {
        String id;
        try {
            id = requireRunId(runId, "SDP 结果 ID");
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(e.getMessage());
        }
        File dir = new File(sdpResultsRootDir(), id);
        File metaFile = new File(dir, "result_meta.json");
        File png = new File(dir, "preview.png");
        if (!metaFile.isFile() || !png.isFile()) {
            return ResponseEntity.notFound().build();
        }
        try {
            Map<String, Object> meta = OBJECT_MAPPER.readValue(metaFile,
                    new TypeReference<Map<String, Object>>() {});
            Map<String, Object> frame = new LinkedHashMap<>();
            frame.put("runId", id);
            frame.put("name", meta.get("name"));
            frame.put("minLng", meta.get("minLng"));
            frame.put("minLat", meta.get("minLat"));
            frame.put("maxLng", meta.get("maxLng"));
            frame.put("maxLat", meta.get("maxLat"));
            frame.put("width", meta.get("width"));
            frame.put("height", meta.get("height"));
            frame.put("valueRange", meta.get("valueRange"));
            frame.put("stats", meta.get("stats"));
            frame.put("imageBase64", Base64.getEncoder().encodeToString(Files.readAllBytes(png.toPath())));
            return ResponseEntity.ok(frame);
        } catch (Exception e) {
            return ResponseEntity.internalServerError().body("SDP 结果读取失败: " + e.getMessage());
        }
    }


    /**
     * 用 SDP 启动物源结果准备冰川泥石流动力学模型输入：
     * 用户上传的 z.asc 决定计算网格，SDP 的 ZMAX 栅格重投影到动力学模型坐标系后生成 h.asc。
     */
    @PostMapping("/prepare_alpha_from_sdp")
    public ResponseEntity<?> prepareAlphaFromSdp(
            @RequestParam("zFile") MultipartFile zFile,
            @RequestParam("sdpRunId") String sdpRunId,
            @RequestParam(value = "name", required = false) String name) {
        if (zFile == null || zFile.isEmpty()) {
            return ResponseEntity.badRequest().body("请上传 z.asc（地形高程）");
        }
        String runId;
        try {
            runId = requireRunId(sdpRunId, "SDP 结果 ID");
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(e.getMessage());
        }
        File sdpDir = new File(sdpResultsRootDir(), runId);
        File unifiedAsc = new File(unifiedInitDir(runId), "source.asc");
        File zmax = unifiedAsc.isFile() ? unifiedAsc : new File(sdpDir, "ZMAX_final.tif");
        if (!zmax.isFile()) {
            String picked = pickSdpZmaxFile(sdpDir);
            if (picked == null) {
                return ResponseEntity.badRequest().body("SDP 结果缺少 ZMAX 栅格: " + runId);
            }
            zmax = new File(picked);
        }

        String jobId = newAlphaJobIdForSdp();
        File inputDir = new File(alphaJobDir(jobId), "input");
        try {
            Files.createDirectories(inputDir.toPath());
            File zAsc = new File(inputDir, "z.asc");
            zFile.transferTo(zAsc);

            String script = projectRoot + "/suanfa/SDP_Start/python/sdp_to_alpha.py";
            if (!new File(script).isFile()) {
                return ResponseEntity.internalServerError().body("缺少转换脚本: " + script);
            }
            List<String> cmd = new ArrayList<>();
            cmd.add(pythonExe);
            cmd.add(script);
            cmd.add("--z-asc");
            cmd.add(zAsc.getAbsolutePath());
            cmd.add("--zmax-tif");
            cmd.add(zmax.getAbsolutePath());
            cmd.add("--out-h");
            cmd.add(new File(inputDir, "h.asc").getAbsolutePath());
            cmd.add("--target-crs");
            cmd.add(alphaSourceCrs);
            ProcessResult pr = runProcess(cmd, new File(projectRoot), processTimeoutSeconds,
                    "[sdp->alpha] ", StandardCharsets.UTF_8);
            if (pr.exitCode != 0) {
                return ResponseEntity.internalServerError()
                        .body("SDP 结果转 h.asc 失败: " + tail(pr.output, 800));
            }
            String statsJson = extractSentinel(pr.output, "RESULT_JSON=");
            Map<String, Object> stats = new LinkedHashMap<>();
            if (!statsJson.isEmpty()) {
                stats = OBJECT_MAPPER.readValue(statsJson, new TypeReference<Map<String, Object>>() {});
            }
            Map<String, Object> resp = new LinkedHashMap<>();
            resp.put("status", "ok");
            resp.put("jobId", jobId);
            resp.put("sdpRunId", runId);
            resp.put("name", name == null ? "" : name);
            resp.put("sourceCrs", alphaSourceCrs);
            resp.put("stats", stats);
            return ResponseEntity.ok(resp);
        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("Error: " + e.getMessage());
        }
    }


    // ==================== 冰岩崩启动模型：手绘源区 + 稳定性判别 + 启动动画 ====================

    private static double numOr(Object value, double fallback) {
        if (value == null) {
            return fallback;
        }
        try {
            double v = Double.parseDouble(String.valueOf(value).trim());
            return Double.isFinite(v) ? v : fallback;
        } catch (Exception e) {
            return fallback;
        }
    }

    private static String strOr(Map<String, Object> body, String key, String fallback) {
        Object value = body == null ? null : body.get(key);
        if (value == null) {
            return fallback;
        }
        String text = String.valueOf(value).trim();
        return text.isEmpty() ? fallback : text;
    }

    /**
     * 冰岩崩启动模型：手绘源区多边形 + 冰层厚度 + 物源比例。
     * 先用既有稳定性模型判别源区，minFos &lt; 1 时生成与冰川泥石流动力学模型同格式的 ASC 动画帧。
     */
    @PostMapping("/avainit_region")
    public ResponseEntity<?> runAvainitRegion(@RequestBody Map<String, Object> body) {
        Object rawPolygon = body.get("polygon");
        if (!(rawPolygon instanceof List) || ((List<?>) rawPolygon).size() < 3) {
            return ResponseEntity.badRequest().body("请先在地图上绘制源区（至少 3 个顶点）");
        }
        try {
            List<double[]> ring = new ArrayList<>();
            for (Object item : (List<?>) rawPolygon) {
                if (!(item instanceof List) || ((List<?>) item).size() < 2) {
                    continue;
                }
                List<?> p = (List<?>) item;
                double lon = numOr(p.get(0), Double.NaN);
                double lat = numOr(p.get(1), Double.NaN);
                if (Double.isFinite(lon) && Double.isFinite(lat)) {
                    ring.add(new double[]{lon, lat});
                }
            }
            if (ring.size() < 3) {
                return ResponseEntity.badRequest().body("源区多边形至少需要 3 个有效顶点");
            }

            CoordinateReferenceSystem wgs = CRS.decode("EPSG:4326", true);
            CoordinateReferenceSystem modelCrs = CRS.decode(alphaSourceCrs, true);
            MathTransform toModel = CRS.findMathTransform(wgs, modelCrs, true);
            MathTransform toWgs = CRS.findMathTransform(modelCrs, wgs, true);

            int n = ring.size();
            double[] xs = new double[n];
            double[] ys = new double[n];
            double[] src = new double[2];
            double[] dst = new double[2];
            for (int i = 0; i < n; i++) {
                src[0] = ring.get(i)[0];
                src[1] = ring.get(i)[1];
                toModel.transform(src, 0, dst, 0, 1);
                xs[i] = dst[0];
                ys[i] = dst[1];
            }
            // 鞋带公式：源区面积与形心（投影坐标下）
            double area2 = 0.0;
            double cx = 0.0;
            double cy = 0.0;
            for (int i = 0; i < n; i++) {
                int j = (i + 1) % n;
                double cross = xs[i] * ys[j] - xs[j] * ys[i];
                area2 += cross;
                cx += (xs[i] + xs[j]) * cross;
                cy += (ys[i] + ys[j]) * cross;
            }
            if (Math.abs(area2) < 1e-6) {
                return ResponseEntity.badRequest().body("源区多边形面积过小，请重新绘制");
            }
            double area = Math.abs(area2) / 2.0;
            cx /= (3.0 * area2);
            cy /= (3.0 * area2);
            double[] centerWgs = new double[]{cx, cy};
            toWgs.transform(centerWgs, 0, centerWgs, 0, 1);

            double iceThickness = Math.max(0.0, numOr(body.get("ice_thickness"), 4.0));
            double sourceRatio = numOr(body.get("source_ratio"), 100.0);
            sourceRatio = Math.max(0.0, Math.min(100.0, sourceRatio));
            double slideLength = numOr(body.get("slide_length"), 0.0);
            if (!(slideLength > 0)) {
                slideLength = Math.sqrt(area);
            }

            int mode = (int) numOr(body.get("mode"), 1);
            String scriptName;
            List<String> args = new ArrayList<>();
            if (mode == 2) {
                // 反倾：坡度角 + 反倾角 + 边坡高度 + 层面间隔 + 岩桥长度 + 两类抗拉强度
                scriptName = "bedding_inverse.py";
                args.add(strOr(body, "melt_duration", "240"));
                args.add(strOr(body, "slope_angle", "30"));
                args.add(strOr(body, "inverse_angle", "70"));
                args.add(String.valueOf(iceThickness));
                args.add(strOr(body, "slope_height", "10"));
                args.add(strOr(body, "bedding_space", "20"));
                args.add(strOr(body, "fracture_tensile_strength", strOr(body, "friction_angle", "20")));
                args.add(strOr(body, "rock_tensile_strength", strOr(body, "cohesion", "15")));
                args.add(strOr(body, "rock_density", "20"));
                args.add(strOr(body, "permeability", "0.0001"));
                args.add(strOr(body, "rock_bridge_length", "5"));
                args.add(strOr(body, "plane_normal_depth", "1"));
            } else if (mode == 3) {
                // 楔形：法向量 + 滑面面积（缺省用源区面积）+ 边坡高度 + 岩桥与两类强度参数
                scriptName = "bedding_wedget.py";
                double square = numOr(body.get("square"), 0.0);
                if (!(square > 0)) {
                    square = area;
                }
                args.add(strOr(body, "melt_duration", "240"));
                args.add(strOr(body, "slope_angle", "55"));
                args.add(strOr(body, "normal_vector", "1,1,1"));
                args.add(String.valueOf(iceThickness));
                args.add(String.valueOf(square));
                args.add(strOr(body, "slope_height", "10"));
                args.add(strOr(body, "fracture", "0.5"));
                args.add(strOr(body, "cohesion", "15"));
                args.add(strOr(body, "friction_angle", "20"));
                args.add(strOr(body, "rock_density", "20"));
                args.add(strOr(body, "permeability", "0.0001"));
                args.add(strOr(body, "rock_bridge_length", "5"));
            } else {
                // 顺层：坡度角 + 滑面角 + 滑面长度（缺省用 sqrt(面积)）+ 岩桥与两类强度参数
                scriptName = "bedding.py";
                args.add(strOr(body, "melt_duration", "240"));
                args.add(strOr(body, "slope_angle", "60"));
                args.add(strOr(body, "slide_angle", "15"));
                args.add(String.valueOf(iceThickness));
                args.add(strOr(body, "fissure_height", "10"));
                args.add(String.valueOf(slideLength));
                args.add(strOr(body, "cohesion", "15"));
                args.add(strOr(body, "friction_angle", "20"));
                args.add(strOr(body, "rock_density", "20"));
                args.add(strOr(body, "permeability", "0.0001"));
                args.add(strOr(body, "rock_bridge_length", "5"));
                args.add(strOr(body, "plane_normal_depth", "1"));
            }
            List<String> cmd = new ArrayList<>();
            cmd.add(pythonExe);
            cmd.add(projectRoot + "/suanfa/avainit/" + scriptName);
            cmd.addAll(args);
            ProcessResult pr = runProcess(cmd, new File(projectRoot), processTimeoutSeconds,
                    "[avainit] ", StandardCharsets.UTF_8);
            if (pr.exitCode != 0) {
                return ResponseEntity.internalServerError()
                        .body("冰岩崩启动模型计算失败: " + tail(pr.output, 800));
            }
            String json = extractSentinel(pr.output, "RESULT_JSON=");
            if (json.isEmpty()) {
                return ResponseEntity.internalServerError().body("冰岩崩启动模型未返回结果");
            }
            Map<String, Object> modelResult = OBJECT_MAPPER.readValue(json,
                    new TypeReference<Map<String, Object>>() {});

            Object modelError = modelResult.get("error");
            if (modelError != null && !String.valueOf(modelError).trim().isEmpty()) {
                return ResponseEntity.badRequest().body(String.valueOf(modelError));
            }
            // 脚本按原始时间分辨率算出的最小值；fos 数组已降采样，优先用它
            Double reportedMin = numOr(modelResult.get("minFos"), Double.NaN);
            double minFos;
            if (Double.isFinite(reportedMin)) {
                minFos = reportedMin;
            } else {
                minFos = 1.0;
                boolean firstFos = true;
                Object fosRaw = modelResult.get("fos");
                if (fosRaw instanceof List) {
                    for (Object v : (List<?>) fosRaw) {
                        double f = numOr(v, Double.NaN);
                        if (!Double.isFinite(f) || f <= 0) {
                            continue;
                        }
                        minFos = firstFos ? f : Math.min(minFos, f);
                        firstFos = false;
                    }
                }
            }
            boolean stable = !(minFos < 1.0);

            Map<String, Object> resp = new LinkedHashMap<>();
            resp.put("status", "ok");
            resp.put("mode", body.get("mode"));
            resp.put("minFos", minFos);
            resp.put("stable", stable);
            resp.put("slideLength", slideLength);
            resp.put("iceVolume", area * iceThickness);
            resp.put("sourceVolume", area * iceThickness * sourceRatio / 100.0);

            List<List<Double>> ringOut = new ArrayList<>();
            double minLon = Double.POSITIVE_INFINITY;
            double minLat = Double.POSITIVE_INFINITY;
            double maxLon = Double.NEGATIVE_INFINITY;
            double maxLat = Double.NEGATIVE_INFINITY;
            for (double[] p : ring) {
                ringOut.add(Arrays.asList(p[0], p[1]));
                minLon = Math.min(minLon, p[0]);
                minLat = Math.min(minLat, p[1]);
                maxLon = Math.max(maxLon, p[0]);
                maxLat = Math.max(maxLat, p[1]);
            }
            Map<String, Object> region = new LinkedHashMap<>();
            region.put("area", area);
            region.put("centroidLon", centerWgs[0]);
            region.put("centroidLat", centerWgs[1]);
            region.put("vertexCount", n);
            region.put("polygon", ringOut);
            region.put("bbox", Arrays.asList(minLon, minLat, maxLon, maxLat));
            // 前端 Cesium 地形采样得到的真实坡向/坡度（可选，仅用于追溯）
            Object flowAzimuthRaw = body.get("flow_azimuth");
            if (flowAzimuthRaw != null && Double.isFinite(numOr(flowAzimuthRaw, Double.NaN))) {
                region.put("flowAzimuth", numOr(flowAzimuthRaw, 0));
            }
            Object demSlopeRaw = body.get("dem_slope");
            if (demSlopeRaw != null && Double.isFinite(numOr(demSlopeRaw, Double.NaN))) {
                region.put("demSlope", numOr(demSlopeRaw, 0));
            }
            resp.put("region", region);

            // 按手绘范围 + 冰层厚度生成源区厚度场（ASC），由前端据此合成启动动画
            String jobId = "avainit_" + System.currentTimeMillis() + "_"
                    + UUID.randomUUID().toString().replace("-", "").substring(0, 8);
            File jobDir = new File(new File(staticDir, "avainit"), jobId);
            File ascFile = new File(jobDir, "source.asc");
            Files.createDirectories(jobDir.toPath());

            List<List<Double>> projected = new ArrayList<>();
            for (int i = 0; i < n; i++) {
                projected.add(Arrays.asList(xs[i], ys[i]));
            }
            File ringFile = new File(jobDir, "ring.json");
            OBJECT_MAPPER.writeValue(ringFile, projected);

            List<String> fieldCmd = new ArrayList<>(Arrays.asList(
                    pythonExe,
                    projectRoot + "/suanfa/avainit/source_field.py",
                    "--polygon-json", ringFile.getAbsolutePath(),
                    "--ice-thickness", String.valueOf(iceThickness),
                    "--cellsize", "30",
                    "--out-asc", ascFile.getAbsolutePath()));
            ProcessResult fieldRun = runProcess(fieldCmd, new File(projectRoot),
                    processTimeoutSeconds, "[avainit-field] ", StandardCharsets.UTF_8);
            if (fieldRun.exitCode != 0) {
                return ResponseEntity.internalServerError()
                        .body("源区厚度场生成失败: " + tail(fieldRun.output, 800));
            }
            String fieldJson = extractSentinel(fieldRun.output, "RESULT_JSON=");
            if (fieldJson.isEmpty()) {
                return ResponseEntity.internalServerError().body("源区厚度场未返回结果");
            }
            Map<String, Object> fieldStats = OBJECT_MAPPER.readValue(fieldJson,
                    new TypeReference<Map<String, Object>>() {});

            Map<String, Object> sourceField = new LinkedHashMap<>();
            sourceField.put("ascText",
                    new String(Files.readAllBytes(ascFile.toPath()), StandardCharsets.UTF_8));
            sourceField.put("url", "/ng/avainit/" + jobId + "/source.asc");
            sourceField.put("crs", alphaSourceCrs);
            sourceField.put("ncols", fieldStats.get("ncols"));
            sourceField.put("nrows", fieldStats.get("nrows"));
            sourceField.put("cellsize", fieldStats.get("cellsize"));
            sourceField.put("xllcorner", fieldStats.get("xllcorner"));
            sourceField.put("yllcorner", fieldStats.get("yllcorner"));
            sourceField.put("maxValue", fieldStats.get("maxValue"));
            sourceField.put("meanValue", fieldStats.get("meanValue"));
            sourceField.put("volume", fieldStats.get("volume"));
            sourceField.put("cells", fieldStats.get("cells"));
            sourceField.put("area", fieldStats.get("area"));
            try {
                AscGridMetadataReader.GridInfo fieldInfo = AscGridMetadataReader.read(ascFile);
                double[] fieldBbox = AscGridMetadataReader.transformBbox(fieldInfo, alphaSourceCrs);
                double[] fieldCenter = AscGridMetadataReader.transformCenter(fieldInfo, alphaSourceCrs);
                sourceField.put("bbox", Arrays.asList(fieldBbox[0], fieldBbox[1], fieldBbox[2], fieldBbox[3]));
                sourceField.put("centerLon", fieldCenter[0]);
                sourceField.put("centerLat", fieldCenter[1]);
            } catch (Exception ex) {
                sourceField.put("bbox", null);
                sourceField.put("centerLon", null);
                sourceField.put("centerLat", null);
            }

            // 崩落体会推进到源区之外，给出外扩后的渲染网格与 WGS84 包围盒
            double fieldCell = numOr(fieldStats.get("cellsize"), 30.0);
            int fieldNcols = (int) numOr(fieldStats.get("ncols"), 0);
            int fieldNrows = (int) numOr(fieldStats.get("nrows"), 0);
            double fieldXll = numOr(fieldStats.get("xllcorner"), 0.0);
            double fieldYll = numOr(fieldStats.get("yllcorner"), 0.0);
            int padCells = (int) Math.ceil(
                    numOr(fieldStats.get("padMeters"), 0.0) / Math.max(fieldCell, 1e-6));
            sourceField.put("padCells", padCells);
            sourceField.put("renderNcols", fieldNcols + 2 * padCells);
            sourceField.put("renderNrows", fieldNrows + 2 * padCells);
            try {
                double ex0 = fieldXll - padCells * fieldCell;
                double ey0 = fieldYll - padCells * fieldCell;
                double ex1 = fieldXll + (fieldNcols + padCells) * fieldCell;
                double ey1 = fieldYll + (fieldNrows + padCells) * fieldCell;
                double[][] corners = {{ex0, ey0}, {ex1, ey0}, {ex1, ey1}, {ex0, ey1}};
                double rMinLon = Double.POSITIVE_INFINITY;
                double rMinLat = Double.POSITIVE_INFINITY;
                double rMaxLon = Double.NEGATIVE_INFINITY;
                double rMaxLat = Double.NEGATIVE_INFINITY;
                for (double[] corner : corners) {
                    double[] p = new double[]{corner[0], corner[1]};
                    toWgs.transform(p, 0, p, 0, 1);
                    rMinLon = Math.min(rMinLon, p[0]);
                    rMinLat = Math.min(rMinLat, p[1]);
                    rMaxLon = Math.max(rMaxLon, p[0]);
                    rMaxLat = Math.max(rMaxLat, p[1]);
                }
                sourceField.put("renderBbox",
                        Arrays.asList(rMinLon, rMinLat, rMaxLon, rMaxLat));
            } catch (Exception ex) {
                sourceField.put("renderBbox", sourceField.get("bbox"));
            }
            // 落盘索引：供"冰岩崩动力学模型"选择启动模型源区
            Map<String, Object> sourceMeta = new LinkedHashMap<>(sourceField);
            sourceMeta.remove("ascText");
            sourceMeta.put("jobId", jobId);
            sourceMeta.put("mode", body.get("mode"));
            sourceMeta.put("createdAt", System.currentTimeMillis());
            sourceMeta.put("createdAtText", LocalDateTime.now().format(
                    DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")));
            OBJECT_MAPPER.writerWithDefaultPrettyPrinter()
                    .writeValue(new File(jobDir, "source_meta.json"), sourceMeta);
            saveUnifiedInitSource("avainit", jobId, ascFile, null, sourceMeta,
                    avainitModeLabel(body.get("mode")));

            resp.put("jobId", jobId);
            resp.put("frameCount", 10);
            resp.put("sourceField", sourceField);

            return ResponseEntity.ok(resp);
        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("Error: " + e.getMessage());
        }
    }

    /** 把启动动画帧装配成与冰川泥石流动力学模型一致的渲染契约。 */
    private Map<String, Object> buildAvainitFrameResult(String jobId, File framesDir) throws IOException {
        List<String> frameFiles = new ArrayList<>();
        AscGridMetadataReader.GridInfo first = null;
        double globalMax = Double.NEGATIVE_INFINITY;
        boolean hasValue = false;
        File[] files = framesDir.listFiles((d, name) -> name.matches("h_\\d{6}\\.asc"));
        if (files != null && files.length > 0) {
            Arrays.sort(files, Comparator.comparing(File::getName));
            for (File file : files) {
                AscGridMetadataReader.GridInfo info = AscGridMetadataReader.read(file);
                if (first == null) {
                    first = info;
                }
                if (info.hasValue) {
                    globalMax = Math.max(globalMax, info.maxValue);
                    hasValue = true;
                }
                frameFiles.add(file.getName());
            }
        }
        Map<String, Object> meta = new LinkedHashMap<>();
        meta.put("sourceCrs", alphaSourceCrs);
        meta.put("field", "solid");
        meta.put("model", "avainit");
        if (first != null) {
            meta.put("ncols", first.ncols);
            meta.put("nrows", first.nrows);
            meta.put("cellsize", first.cellSize);
            try {
                double[] center = AscGridMetadataReader.transformCenter(first, alphaSourceCrs);
                double[] bbox = AscGridMetadataReader.transformBbox(first, alphaSourceCrs);
                meta.put("centerLon", center[0]);
                meta.put("centerLat", center[1]);
                meta.put("bbox", Arrays.asList(bbox[0], bbox[1], bbox[2], bbox[3]));
            } catch (Exception e) {
                meta.put("centerLon", null);
                meta.put("centerLat", null);
                meta.put("bbox", null);
            }
        }
        meta.put("globalMin", 0.0);
        meta.put("globalMax", hasValue ? globalMax : 0.0);

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("status", "ok");
        out.put("jobId", jobId);
        out.put("frameCount", frameFiles.size());
        out.put("ascBase", "/ng/avainit/" + jobId + "/frames");
        out.put("frameFiles", frameFiles);
        out.put("meta", meta);
        out.put("bbox", meta.get("bbox"));
        return out;
    }


    /** 在动力学模型任务的 inputs 目录里按键名查找输入栅格。 */
    private File findProInputByKey(File dir, String key) {
        if (dir == null || !dir.isDirectory()) {
            return null;
        }
        for (String ext : PRO_INPUT_EXTS) {
            File f = new File(dir, key + "." + ext);
            if (f.isFile()) {
                return f;
            }
        }
        File[] files = dir.listFiles();
        if (files != null) {
            for (File f : files) {
                String name = f.getName().toLowerCase(Locale.ROOT);
                if (name.matches(key + "\\.(tif|tiff|asc|txt)")) {
                    return f;
                }
            }
        }
        return null;
    }

    /**
     * 用"源区厚度场 + DEM"准备冰岩崩动力学模型的输入：
     * zl = DEM，zb = DEM + h，hw = 0，随后交给 /pro_start 跑真实地形上的流动。
     */
    @PostMapping("/avainit_prepare_pro")
    public ResponseEntity<?> prepareAvainitPro(
            @RequestParam("avainitJobId") String avainitJobId,
            @RequestParam(value = "dem", required = false) MultipartFile dem,
            @RequestParam(value = "terrainFallback", required = false) MultipartFile terrainFallback,
            @RequestParam(value = "reuseProJobId", required = false) String reuseProJobId,
            @RequestParam(value = "sourceCrs", required = false) String sourceCrs,
            @RequestParam(value = "flowAzimuth", required = false) String flowAzimuthText,
            @RequestParam(value = "downstreamExtensionM", required = false) String downstreamExtensionText,
            @RequestParam(value = "maxDomainCells", required = false) String maxDomainCellsText,
            @RequestParam(value = "record", required = false, defaultValue = "0") String record) {
        // 源区来源：冰岩崩启动模型保存的手绘源区 ASC
        String sourceId;
        try {
            sourceId = requireRunId(avainitJobId, "源区任务 ID");
        } catch (IllegalArgumentException e) {
            return ResponseEntity.badRequest().body(e.getMessage());
        }
        File unifiedAsc = new File(unifiedInitDir(sourceId), "source.asc");
        File sourceAsc = unifiedAsc.isFile() ? unifiedAsc
                : new File(new File(new File(staticDir, "avainit"), sourceId), "source.asc");
        if (!sourceAsc.isFile()) {
            return ResponseEntity.badRequest().body("源区 ASC 不存在，请重新运行冰岩崩启动模型");
        }

        try {
            String proJobId = "pro_" + System.currentTimeMillis() + "_"
                    + UUID.randomUUID().toString().replace("-", "").substring(0, 8);
            File proJobDir = new File(proJobsRootDir(), proJobId);
            File inputsDir = new File(proJobDir, "inputs");
            Files.createDirectories(inputsDir.toPath());

            // 启动模型自己的动画任务不进动力学模型历史；从动力学模型主动调用时登记为普通任务
            boolean recordInHistory = "1".equals(record) || "true".equalsIgnoreCase(record);
            File staticJobDir = new File(new File(staticDir, proStaticSubdir), proJobId);
            Files.createDirectories(new File(staticJobDir, "frames").toPath());
            String origin = recordInHistory ? "chain" : "avainit";
            Files.write(new File(proJobDir, "origin.txt").toPath(),
                    Arrays.asList(origin), StandardCharsets.UTF_8);
            Files.write(new File(staticJobDir, "origin.txt").toPath(),
                    Arrays.asList(origin), StandardCharsets.UTF_8);

            File demFile = null;
            if (dem != null && !dem.isEmpty()) {
                String original = dem.getOriginalFilename() == null ? "" : dem.getOriginalFilename();
                String lower = original.toLowerCase(Locale.ROOT);
                String ext = ".tif";
                for (String candidate : Arrays.asList(".tif", ".tiff", ".asc", ".txt")) {
                    if (lower.endsWith(candidate)) {
                        ext = candidate;
                        break;
                    }
                }
                demFile = new File(proJobDir, "dem" + ext);
                dem.transferTo(demFile);
            } else if (reuseProJobId != null && !reuseProJobId.trim().isEmpty()) {
                String reuseId;
                try {
                    reuseId = requireRunId(reuseProJobId.trim(), "动力学模型任务 ID");
                } catch (IllegalArgumentException e) {
                    return ResponseEntity.badRequest().body(e.getMessage());
                }
                File reuseInputs = new File(new File(proJobsRootDir(), reuseId), "inputs");
                demFile = findProInputByKey(reuseInputs, "zl");
                if (demFile == null) {
                    return ResponseEntity.badRequest()
                            .body("该动力学模型任务没有可复用的灾后地形 zl，请直接上传 DEM");
                }
            } else {
                return ResponseEntity.badRequest()
                        .body("请上传地形 DEM，或先运行冰岩崩动力学模型以复用其灾后地形");
            }

            File fallbackFile = null;
            if (terrainFallback != null && !terrainFallback.isEmpty()) {
                String original = terrainFallback.getOriginalFilename() == null
                        ? "" : terrainFallback.getOriginalFilename();
                String lower = original.toLowerCase(Locale.ROOT);
                String ext = ".asc";
                for (String candidate : Arrays.asList(".tif", ".tiff", ".asc", ".txt")) {
                    if (lower.endsWith(candidate)) {
                        ext = candidate;
                        break;
                    }
                }
                fallbackFile = new File(proJobDir, "cesium_fallback" + ext);
                terrainFallback.transferTo(fallbackFile);
            }

            String crs = (sourceCrs == null || sourceCrs.trim().isEmpty())
                    ? alphaSourceCrs : sourceCrs.trim();
            List<String> cmd = new ArrayList<>(Arrays.asList(
                    pythonExe,
                    projectRoot + "/suanfa/avainit/build_pro_inputs.py",
                    "--source-asc", sourceAsc.getAbsolutePath(),
                    "--dem", demFile.getAbsolutePath(),
                    "--out-dir", inputsDir.getAbsolutePath(),
                    "--crs", crs));
            if (fallbackFile != null) {
                cmd.add("--fallback-dem");
                cmd.add(fallbackFile.getAbsolutePath());
            }
            double flowAzimuth = numOr(flowAzimuthText, Double.NaN);
            if (Double.isFinite(flowAzimuth)) {
                cmd.add("--flow-azimuth");
                cmd.add(String.valueOf(flowAzimuth));
            }
            double downstreamExtension = numOr(downstreamExtensionText, Double.NaN);
            if (Double.isFinite(downstreamExtension) && downstreamExtension > 0) {
                cmd.add("--downstream-extension-m");
                cmd.add(String.valueOf(downstreamExtension));
            }
            double maxDomainCells = numOr(maxDomainCellsText, 150000);
            if (Double.isFinite(maxDomainCells) && maxDomainCells >= 10000) {
                cmd.add("--max-domain-cells");
                cmd.add(String.valueOf((long) maxDomainCells));
            }
            ProcessResult pr = runProcess(cmd, new File(projectRoot), processTimeoutSeconds,
                    "[avainit-pro-inputs] ", StandardCharsets.UTF_8);
            if (pr.exitCode != 0) {
                return ResponseEntity.internalServerError()
                        .body("动力学模型输入生成失败: " + tail(pr.output, 800));
            }
            String json = extractSentinel(pr.output, "RESULT_JSON=");
            Map<String, Object> stats = new LinkedHashMap<>();
            if (!json.isEmpty()) {
                stats = OBJECT_MAPPER.readValue(json, new TypeReference<Map<String, Object>>() {});
            }
            Map<String, Object> resp = new LinkedHashMap<>();
            resp.put("status", "ok");
            resp.put("proJobId", proJobId);
            resp.put("sourceCrs", crs);
            resp.put("inputs", Arrays.asList("zb.asc", "zl.asc", "hw.asc"));
            resp.put("stats", stats);
            return ResponseEntity.ok(resp);
        } catch (Exception e) {
            e.printStackTrace();
            return ResponseEntity.internalServerError().body("Error: " + e.getMessage());
        }
    }


    private List<Map<String, Object>> parseFrameList(String json) throws Exception {
        Object parsed = OBJECT_MAPPER.readValue(json, Object.class);
        List<Map<String, Object>> list = new ArrayList<>();
        if (parsed instanceof List) {
            for (Object o : (List<?>) parsed) {
                if (o instanceof Map) {
                    @SuppressWarnings("unchecked")
                    Map<String, Object> m = (Map<String, Object>) o;
                    list.add(m);
                }
            }
        } else if (parsed instanceof Map) {
            @SuppressWarnings("unchecked")
            Map<String, Object> m = (Map<String, Object>) parsed;
            list.add(m);
        }
        return list;
    }

    /** 将 tif_to_json.py 的 RESULT_JSON 转为前端帧（WGS84 边界，兼容投影情况）。 */
    private Map<String, Object> buildFrame(Map<String, Object> rawResult) throws Exception {
        boolean isProjected = Boolean.TRUE.equals(rawResult.get("isProjected"));
        double west  = Double.parseDouble(rawResult.get("west").toString());
        double south = Double.parseDouble(rawResult.get("south").toString());
        double east  = Double.parseDouble(rawResult.get("east").toString());
        double north = Double.parseDouble(rawResult.get("north").toString());

        double minLng, minLat, maxLng, maxLat;
        if (isProjected && rawResult.get("crsWkt") != null && !rawResult.get("crsWkt").toString().isEmpty()) {
            String crsWkt = rawResult.get("crsWkt").toString();
            CoordinateReferenceSystem sourceCRS = CRS.parseWKT(crsWkt);
            CoordinateReferenceSystem targetCRS = CRS.decode("EPSG:4326", true);
            MathTransform transform = CRS.findMathTransform(sourceCRS, targetCRS);
            double[] sw = new double[]{west, south};
            double[] ne = new double[]{east, north};
            transform.transform(sw, 0, sw, 0, 1);
            transform.transform(ne, 0, ne, 0, 1);
            minLng = sw[0];
            minLat = sw[1];
            maxLng = ne[0];
            maxLat = ne[1];
        } else {
            minLng = west;
            minLat = south;
            maxLng = east;
            maxLat = north;
        }

        Map<String, Object> frame = new HashMap<>();
        frame.put("minLng", Math.round(minLng * 1000000.0) / 1000000.0);
        frame.put("minLat", Math.round(minLat * 1000000.0) / 1000000.0);
        frame.put("maxLng", Math.round(maxLng * 1000000.0) / 1000000.0);
        frame.put("maxLat", Math.round(maxLat * 1000000.0) / 1000000.0);
        frame.put("imageBase64", rawResult.get("imageBase64"));
        frame.put("width", rawResult.get("width"));
        frame.put("height", rawResult.get("height"));
        frame.put("valueRange", rawResult.get("valueRange"));
        return frame;
    }



    @PostMapping("/seismic_dl")
    public ResponseEntity<?> processSeismicDL(@RequestBody Map<String, Object> body) {
        try {
            @SuppressWarnings("unchecked")
            Map<String, String> fileInfo = (Map<String, String>) body.get("file");
            if (fileInfo == null || fileInfo.get("savedPath") == null) {
                return ResponseEntity.badRequest().body("Missing 'file.savedPath'");
            }
            String csvPath = fileInfo.get("savedPath");
            if (!new java.io.File(csvPath).exists()) {
                return ResponseEntity.badRequest().body("CSV not found: " + csvPath);
            }

            ProcessResult pr = runProcess(
                    Arrays.asList(condaPythonExe, transformerScript, csvPath),
                    null, processTimeoutSeconds, "[DL] ", StandardCharsets.UTF_8);
            if (pr.exitCode != 0) {
                return ResponseEntity.internalServerError().body("DL Python failed, exit: " + pr.exitCode);
            }
            String outputJson = extractSentinel(pr.output, "RESULT_JSON=");
            if (outputJson.isEmpty()) {
                return ResponseEntity.internalServerError().body("DL Python 未返回 RESULT_JSON");
            }
            return ResponseEntity.ok(
                    OBJECT_MAPPER.readValue(outputJson, new TypeReference<Map<String, Object>>() {})
            );
        } catch (Exception e) {
            return ResponseEntity.internalServerError().body("Error: " + e.getMessage());
        }
    }



    private static final class ProcessResult {
        final int exitCode;
        final String output;

        ProcessResult(int exitCode, String output) {
            this.exitCode = exitCode;
            this.output = output;
        }
    }

    /**
     * 执行外部进程：合并 stdout/stderr，带超时控制，避免模型进程挂起阻塞请求。
     */
    private ProcessResult runProcess(List<String> command, File workDir, long timeoutSeconds,
                                     String logPrefix, Charset charset)
            throws IOException, InterruptedException {
        ProcessBuilder pb = new ProcessBuilder(command);
        if (workDir != null) {
            pb.directory(workDir);
        }
        pb.redirectErrorStream(true);
        Process process = pb.start();

        StringBuilder out = new StringBuilder();
        String prefix = logPrefix == null ? "" : logPrefix;
        Thread reader = new Thread(() -> {
            try (BufferedReader r = new BufferedReader(
                    new InputStreamReader(process.getInputStream(), charset))) {
                String line;
                while ((line = r.readLine()) != null) {
                    out.append(line).append(System.lineSeparator());
                    if (!prefix.isEmpty()) {
                        System.out.println(prefix + line);
                    }
                }
            } catch (IOException e) {
                System.err.println("读取进程输出失败: " + e.getMessage());
            }
        });
        reader.setDaemon(true);
        reader.start();

        boolean finished = process.waitFor(timeoutSeconds, TimeUnit.SECONDS);
        if (!finished) {
            System.err.println("进程超时(" + timeoutSeconds + "s)，强制终止: " + command);
            process.destroyForcibly();
            process.waitFor();
        }
        reader.join(2000);
        String output = out.toString();
        if (!finished) {
            // 在输出里留标记，便于上层把「超时被杀」与「算法自身报错」区分开
            output = "[timeout] \u8fdb\u7a0b\u8fd0\u884c\u8d85\u8fc7 " + timeoutSeconds
                    + " \u79d2\uff0c\u5df2\u88ab\u5f3a\u5236\u7ec8\u6b62" + System.lineSeparator() + output;
        }
        return new ProcessResult(process.exitValue(), output);
    }

    /** 截取外部进程输出的尾部，便于把算法真实报错带回前端 */
    /** 外部进程输出截断，供既有算法错误回传复用。 */
    private static String tail(String text, int maxChars) {
        return tailOf(text, maxChars);
    }

    private static String tailOf(String text, int maxChars) {
        if (text == null) {
            return "";
        }
        String trimmed = text.trim();
        if (trimmed.length() <= maxChars) {
            return trimmed;
        }
        return "..." + trimmed.substring(trimmed.length() - maxChars);
    }

    private static String extractSentinel(String output, String prefix) {
        for (String line : output.split("\\R")) {
            if (line.startsWith(prefix)) {
                return line.substring(prefix.length()).trim();
            }
        }
        return "";
    }

}
